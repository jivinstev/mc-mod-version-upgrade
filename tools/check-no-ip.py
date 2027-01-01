#!/usr/bin/env python3
"""Refuse to publish anyone else's work. Runs over the COMMITTED tree, not the diff.

WHY THIS EXISTS
    This repository is the public half of a two-repo split. The private half holds thousands of
    files of other people's mod source, and this tool's whole job is migrating such code -- so a
    working directory here routinely contains decompiled third-party Java. Exactly one mistake
    (a stray `git add -A`) turns that into a publication, and a publication cannot be recalled.

    So the gate is not a lint. It is the thing standing between a scratch directory and somebody
    else's copyrighted source appearing under an open-source licence with our name on it.

WHY IT SCANS THE TREE AND NOT THE DIFF
    A file added in an earlier commit and pushed later is still a publication. Diff-scoped checks
    pass on exactly that case, which is the one most likely to happen during a repo split.

EXIT CODES     0 clean    1 violation found    2 could not run
A "could not run" is a FAILURE, never a pass. A gate that quietly did not run reports identically
to one that passed, and this tool guards something unrecoverable.
"""
import argparse, hashlib, os, pathlib, re, subprocess, sys

# --- 1. binaries -------------------------------------------------------------------------------
# A jar IS the thing we must never ship. Class files are compiled third-party code. Minecraft
# structure/sound assets are Mojang's.
BINARY_SUFFIXES = {".jar", ".class", ".zip", ".nbt", ".ogg", ".mca", ".dat", ".war", ".aar", ".so",
                   ".dll", ".dylib", ".exe"}
# Allowlisted binaries, BY SHA1 AND NOT BY NAME. Naming a file `gradle-wrapper.jar` is one rename
# away from smuggling a mod jar through a filename check, which is why the allowlist is content.
ALLOWED_BINARY_SHA1 = {
    # Gradle's own wrapper (Apache-2.0), byte-identical in both scaffolds, so one entry covers both.
    "abf08035a417f807e3d91c559b793ad20f5638ab": "gradle-wrapper.jar (Gradle 9.3.1 wrapper)",
    # OUR OWN empty GameTest structure: gunzipped, it is byte-for-byte what
    # tools/gen-empty-structure.py builds for ("smokeharness", "smoke_test", size 9, DataVersion 3955)
    # -- a polished-andesite floor and nothing else. Verified by regenerating and comparing, not by
    # reading the name. (The .gz wrapper carries a timestamp, so the pin is on this exact file.)
    "9b0a35fe7e08df5ca82ef8610fb8eb770a2a0cf5": "smoke-harness empty GameTest structure (generated)",
}

# --- 2. third-party package roots --------------------------------------------------------------
# Allowed roots: Minecraft, the loaders, the build tooling, and our own. Anything else in an
# `import` or a path is somebody's mod until proven otherwise.
ALLOWED_PACKAGE_ROOTS = (
    "net.minecraft", "com.mojang", "net.neoforged", "net.minecraftforge", "net.fabricmc",
    "cpw.mods", "org.spongepowered",                      # loaders + mixin
    "java.", "javax.", "jdk.", "sun.", "org.jetbrains", "org.junit", "org.gradle",
    "com.google", "org.apache", "org.slf4j", "it.unimi", "org.lwjgl", "io.netty", "com.electronwill",
    "org.objectweb", "org.joml", "oshi",
    "mezz.jei",                                           # a published maven API (plan decision 6)
    "software.bernie.geckolib", "com.geckolib",           # GeckoLib's published API (MIT; 5.5+ uses com.geckolib):
                                                          # imports and calls only -- never its method bodies or source
    "com.example",                                        # the placeholder package the templates use
    "com.forgeupgrade",                                   # our own smoke-harness package
)
IMPORT_RE = re.compile(r'^\s*import\s+(?:static\s+)?([a-z][A-Za-z0-9_.]*)\.[A-Z][A-Za-z0-9_]*\s*;', re.M)

# --- 3. decompiler fingerprints ----------------------------------------------------------------
# Decompiled source is the highest-risk content there is, and it announces itself.
# NOTE ON THE ODD CONSTRUCTION BELOW. Each pattern is assembled from fragments so that the literal
# marker never appears in this file's own source. The first run of this gate FAILED ON ITSELF -- it
# found Vineflower's failure marker in its own pattern list -- and the tempting fix, exempting this
# file from the scan, is the wrong one: it would create the single blind spot in the repository,
# in the file most worth hiding something in. Assembling the strings keeps this file fully scanned by its own rules.
_D = "$"
DECOMPILER_MARKERS = [
    (re.compile(re.escape(_D) + r'VF\s*:'),        "Vineflower failure marker"),
    (re.compile(r'//\s*' + re.escape(_D) + r'FF:'), "FernFlower marker"),
    (re.compile(r'/\*\s*synthet' + r'ic\s*\*/'),   "compiler-generated member comment"),
    (re.compile(r'\bsynthet' + r'ic\s+class\b'),   "compiler-generated class declaration"),
    (re.compile(re.escape(_D) + r'SwitchMap' + re.escape(_D)), "compiler-generated switch map"),
    (re.compile(r'Decompiled' + r' with CFR'),     "CFR banner"),
    (re.compile(r'was decom' + r'piled', re.I),    "decompiler banner"),
]

SKIP_DIRS = {".git", "__pycache__", ".gradle", "build", "node_modules", ".venv"}
TEXT_SUFFIXES = {".py", ".sh", ".md", ".java", ".json", ".toml", ".gradle", ".tsv", ".txt", ".yml",
                 ".yaml", ".properties", ".kts", ".cfg", ".command", ".mcmeta", "",
                 # Templates hide Java behind a second suffix (`X.java.example`, `build.gradle.template`).
                 # Before these were listed, the import and decompiler checks skipped every one of them
                 # -- the files most likely to have been derived from a real port.
                 ".example", ".template", ".bat", ".pl", ".groovy", ".xml", ".html", ".css", ".js"}


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tracked_files(root):
    """Files git knows about. Falls back to a walk when git is unavailable -- but says so, because
    silently scanning a different set than intended is how a gate becomes theatre."""
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"],
                             capture_output=True, text=True, timeout=60, check=True, encoding="utf-8", errors="replace").stdout
        return [root / p for p in out.split("\0") if p], "git ls-files"
    except (OSError, subprocess.SubprocessError):
        files = [p for p in root.rglob("*")
                 if p.is_file() and not any(d in SKIP_DIRS for d in p.relative_to(root).parts)]
        return files, "filesystem walk (git unavailable)"


# A name this long is matched as a SUBSTRING, not a whole word. Word boundaries let a name through
# whenever it is glued to something else -- `-Dmymod.flag`, `mymodItems()`, `MYMOD_BOOT_TEST` -- and
# all three shapes were found in real template code. Shorter names keep word boundaries, because as
# substrings they would match inside ordinary words.
SUBSTRING_MIN_LEN = 6


def default_names(root):
    """(path, where) of the name list when --names is not given: FORBIDDEN_NAMES_FILE in the environment, else in
    <root>/.env.local -- where CLAUDE.md has every agent put it (tools/install-hooks.sh reads the same two). (None, None)
    when neither names one."""
    if os.environ.get("FORBIDDEN_NAMES_FILE"):
        return os.path.expanduser(os.environ["FORBIDDEN_NAMES_FILE"]), "FORBIDDEN_NAMES_FILE"
    env = root / ".env.local"
    try:
        hits = [l.split("=", 1)[1].strip() for l in env.read_text(encoding="utf-8").splitlines()
                if l.startswith("FORBIDDEN_NAMES_FILE=")]
    except OSError:
        hits = []
    return (os.path.expanduser(hits[-1]), f"{env}") if hits and hits[-1] else (None, None)


def load_names(path):
    """One name per line. `re:<regex>` lines are matched as regular expressions (case-insensitive),
    for a mod whose id is also an ordinary English word and can only be recognised in context."""
    if not path:
        return None
    p = pathlib.Path(path)
    if not p.is_file():
        return None
    return load_names_lines(p.read_text(errors="replace", encoding="utf-8").splitlines())


def load_names_lines(lines):
    """[(name, compiled pattern)] for a list's lines (tools/guard-names.py reads lists through this too)."""
    out = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("re:"):
            out.append((line, re.compile(line[3:], re.I)))
        elif len(line) >= SUBSTRING_MIN_LEN:
            out.append((line.lower(), re.compile(re.escape(line), re.I)))
        else:
            out.append((line.lower(), re.compile(r'(?<![a-z0-9])' + re.escape(line) + r'(?![a-z0-9])', re.I)))
    return out


NAMES_VAR = "FORBIDDEN_NAMES"


def env_names():
    """[(label, compiled pattern)] for the names in $FORBIDDEN_NAMES (comma or newline separated): a list kept in the
    machine's or cloud environment and never in a file, for names (people, places) that must not be written down
    anywhere a repository could pick them up. Each is a whole word in any case. The label is "$FORBIDDEN_NAMES #k",
    never the name, so a finding does not print what it guards. They add to a --names list and never stand in for
    one: --strict still needs the file."""
    raw = [n.strip() for n in re.split(r"[,\n]", os.environ.get(NAMES_VAR, "")) if n.strip()]
    return [(f"${NAMES_VAR} #{k}", re.compile(r"(?<![A-Za-z0-9])" + r"\s+".join(re.escape(w) for w in n.split())
                                              + r"(?![A-Za-z0-9])", re.I))
            for k, n in enumerate(raw, 1)]   # a two-word name matches across a line wrap too


def published_text(root, remote):
    """read(path) -> the file's text on `remote`'s main branch as it is now ("" when it is not there); None when it
    cannot be read. `remote` is the one being pushed to (the pre-push hook passes its URL), asked now: another remote's
    main, or this one's as last fetched (before a rewrite took the name out), is no evidence of what is public there."""
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    r = git("ls-remote", "--", remote, "refs/heads/main")
    tip = r.stdout.decode("utf-8", "replace").split("\t")[0].strip()
    if r.returncode or not re.fullmatch(r"[0-9a-f]{40,64}", tip):
        return None
    if git("cat-file", "-e", f"{tip}^{{commit}}").returncode:
        git("fetch", "-q", "--no-tags", "--no-write-fetch-head", "--", remote, "refs/heads/main")
        if git("cat-file", "-e", f"{tip}^{{commit}}").returncode:
            return None

    def read(path):
        r = git("show", f"{tip}:{path}")
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""
    return read


def staged_text(root):
    """The text a commit would record: the added lines (and paths) of the staged diff."""
    r = subprocess.run(["git", "-C", str(root), "diff", "--cached", "--no-renames", "-U0", "--no-color"],
                       capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("git diff --cached: " + r.stderr.decode("utf-8", "replace").strip())
    d = r.stdout.decode("utf-8", "replace")
    return "\n".join(l for l in d.splitlines()
                     if (l.startswith("+") and not l.startswith("+++")) or l.startswith("+++ b/"))


def message_text(path):
    """A commit message file as git will record it: comment lines (core.commentChar, default #) dropped, and nothing
    from the scissors line on (`commit -v` puts the staged diff, removed lines included, below it)."""
    text = pathlib.Path(path).read_text(errors="replace", encoding="utf-8")
    r = subprocess.run(["git", "config", "core.commentChar"], capture_output=True, text=True, encoding="utf-8")
    cc = (r.stdout.strip() if r.returncode == 0 else "") or "#"
    if cc == "auto":
        cc = "#"
    out = []
    for l in text.splitlines():
        if l.startswith(cc) and l.rstrip().endswith(">8 ------------------------"):
            break
        if not l.startswith(cc):
            out.append(l)
    return "\n".join(out)


def push_range_text(root, rev_args):
    """The text a push would publish: every commit message plus the added lines (and the paths) of the
    diff, for `git log`/`git diff` over REV_ARGS (e.g. ["old..new"] or ["new", "--not", "--remotes"])."""
    def git(*args):
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
        if r.returncode != 0:
            raise RuntimeError("git " + " ".join(args) + ": " + r.stderr.decode("utf-8", "replace").strip())
        return r.stdout.decode("utf-8", "replace")
    out = [git("log", "--format=%H%n%B", *rev_args)]
    for sha in git("rev-list", *rev_args).split():
        d = git("show", "--format=", "--no-renames", "-U0", sha)
        out.append("\n".join(l for l in d.splitlines()
                             if (l.startswith("+") and not l.startswith("+++")) or l.startswith("+++ b/")))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".")
    ap.add_argument("--names", default=None,
                    help="file of third-party mod names to forbid (lives in the PRIVATE repo). "
                         "Required when --strict is set.")
    ap.add_argument("--push-range", nargs=argparse.REMAINDER, metavar="REV", default=None,   # LAST: takes "--not --remotes" too
                    help="instead of the tree, name-check what a push would publish: the commit messages and "
                         "added lines of this git revision selection (e.g. NEW --not --remotes). Needs --names.")
    ap.add_argument("--staged", action="store_true",
                    help="instead of the tree, name-check the lines the staged commit adds (the pre-commit hook). "
                         "Uses the --names list and $FORBIDDEN_NAMES; quiet and 0 when neither names anything.")
    ap.add_argument("--message", metavar="FILE", default=None,
                    help="instead of the tree, name-check a commit message file (the commit-msg hook); as --staged.")
    ap.add_argument("--pushing-to", metavar="REMOTE", default=None,
                    help="the remote (URL) a push goes to (the pre-push hook passes it): a name from $FORBIDDEN_NAMES that "
                         "its main branch already holds as often in that file is a warning. Without it, a violation.")
    ap.add_argument("--strict", action="store_true",
                    help="fail if the name list is unavailable. Use on any push to main/CI.")
    a = ap.parse_args()

    root = pathlib.Path(a.root).resolve()
    if not root.is_dir():
        print(f"check-no-ip: no such directory: {root}", file=sys.stderr)
        return 2
    if a.names is None:
        # the list an agent configured (CLAUDE.md): a configured list that cannot be read is a failure, never a skip
        a.names, where = default_names(root)
        if a.names and not pathlib.Path(a.names).is_file():
            print(f"check-no-ip: FAIL -- {where} names {a.names}, which is not a readable file", file=sys.stderr)
            return 2
        if a.names:
            print(f"check-no-ip: names from {where}")

    extra = env_names()
    if a.staged or a.message:
        names = (load_names(a.names) or []) + extra
        if not names:
            return 0
        what = "the staged lines" if a.staged else "the commit message"
        try:
            text = staged_text(root) if a.staged else message_text(a.message)
        except (RuntimeError, OSError) as e:
            print(f"check-no-ip: FAIL -- could not read {what}: {e}", file=sys.stderr)
            return 2
        hits = sorted({n for n, rx in names if rx.search(text)})
        if hits:
            print(f"check-no-ip: FAIL -- {what} {'name' if a.staged else 'names'} a forbidden name: {hits}", file=sys.stderr)
            return 1
        return 0

    if a.push_range is not None:
        names = load_names(a.names)
        names = (names or []) + extra if (names or extra) else None
        if names is None:
            print("check-no-ip: FAIL -- --push-range needs a readable --names list or $FORBIDDEN_NAMES", file=sys.stderr)
            return 2
        try:
            text = push_range_text(root, a.push_range)
        except RuntimeError as e:
            print(f"check-no-ip: FAIL -- could not read the push range: {e}", file=sys.stderr)
            return 2
        hits = sorted({n for n, rx in names if rx.search(text)})
        print(f"check-no-ip: push range ({len(text)} chars of messages and added lines) checked against "
              f"{len(names)} forbidden name(s)")
        if hits:
            print(f"check-no-ip: FAIL -- the push names a forbidden name: {hits}", file=sys.stderr)
            return 1
        return 0

    files, how = tracked_files(root)
    files = [f for f in files if f.is_file()]
    print(f"check-no-ip: {len(files)} file(s) via {how}")

    violations = []

    # 1 -------------------------------------------------------------------------------------
    for f in files:
        if f.suffix.lower() in BINARY_SUFFIXES:
            digest = sha1(f)
            if digest not in ALLOWED_BINARY_SHA1:
                violations.append((f, f"binary artefact ({f.suffix}); sha1 {digest[:12]} not allowlisted"))

    # 2 + 3 --------------------------------------------------------------------------------
    for f in files:
        if f.suffix.lower() in BINARY_SUFFIXES or f.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = f.read_text(errors="replace", encoding="utf-8")
        except OSError:
            continue
        for pkg in set(IMPORT_RE.findall(text)):
            if not pkg.startswith(ALLOWED_PACKAGE_ROOTS):
                violations.append((f, f"import of a non-allowlisted package root: {pkg}"))
        for rx, why in DECOMPILER_MARKERS:
            if rx.search(text):
                violations.append((f, f"decompiler fingerprint: {why}"))
                break

    # 4 -------------------------------------------------------------------------------------
    for f in files:
        parts = {p.lower() for p in f.relative_to(root).parts}
        if parts & {"decompiled", "decompiled-raw", "original", "work", "workspace"}:
            violations.append((f, "path looks like a migration working directory"))

    # 5 -------------------------------------------------------------------------------------
    names = load_names(a.names)
    if names is None:
        msg = ("name check SKIPPED — no --names list available. Pass --names <file> "
               "(the list lives in the private repo).")
        if a.strict:
            print(f"check-no-ip: FAIL — {msg}", file=sys.stderr)
            print("             --strict is set, and a skipped check must never read as a pass.",
                  file=sys.stderr)
            return 2
        print(f"check-no-ip: WARNING — {msg}")
    if extra:
        names = (names or []) + extra
    if names:
        # a name kept in the environment can be one this repository published before it was guarded: refusing the tree
        # for it refuses every push, whatever the push holds, and protects nothing. Where the published file has the
        # name at least as often, on the remote this push goes to, it is listed, not refused; the push-range check still refuses every line that adds one
        published, already = (published_text(root, a.pushing_to) if extra and a.pushing_to else None), []
        for f in files:
            if f.suffix.lower() in BINARY_SUFFIXES:
                continue
            try:
                text = f.read_text(errors="replace", encoding="utf-8")
            except OSError:
                continue
            # The PATH is content too: a directory named after a mod publishes the name.
            rel = f.relative_to(root).as_posix()
            text = f"{rel}\n{text}"   # / on Windows too: re: entries use /
            for n, rx in names:
                if not rx.search(text):
                    continue
                if n.startswith("$" + NAMES_VAR):
                    old = published(rel) if published else ""
                    if old and len(rx.findall(f"{rel}\n{old}")) >= len(rx.findall(text)):
                        already.append(f"{'(a path holding the name)' if rx.search(rel) else rel} ({n})")
                        continue
                    violations.append((f, f"names a name kept in the environment: {n!r}"))
                else:
                    violations.append((f, f"names a third-party mod: {n!r}"))
        if already:
            print(f"check-no-ip: WARNING — {len(already)} place(s) already published on the remote's main branch hold a name kept in "
                  f"the environment; not refused, and still public: {', '.join(already[:6])}"
                  + (f" and {len(already) - 6} more" if len(already) > 6 else ""))
        print(f"check-no-ip: name check ran against {len(names)} forbidden name(s)")

    if violations:
        print(f"\ncheck-no-ip: FAIL — {len(violations)} violation(s):", file=sys.stderr)
        for f, why in violations[:40]:
            try:
                rel = f.relative_to(root)
            except ValueError:
                rel = f
            print(f"  {rel}: {why}", file=sys.stderr)
        if len(violations) > 40:
            print(f"  ... and {len(violations) - 40} more", file=sys.stderr)
        return 1

    print("check-no-ip: PASS — no third-party code, binaries, decompiler output or working dirs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
