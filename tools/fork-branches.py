#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Stacked version branches: a multi-version fork as one real branch per Minecraft version (the default).

    python3 tools/fork-branches.py cascade     --repo DIR FROM..TO [--gates none|compile|ab|full] [--dry-run]
    python3 tools/fork-branches.py cascade     --repo DIR FROM..TO --plan|--apply [--budget-lines N] [--out DIR]
    python3 tools/fork-branches.py cascade     --repo DIR PORT..TO --plan --head-merge REF [...]   # the head merge previewed
    python3 tools/fork-branches.py cascade     --repo DIR --apply-decisions FILE [--to V] [--gates ...] [--out DIR]
    python3 tools/fork-branches.py cascade     --repo DIR PORT..TO --port-ref REF [--upstream REMOTE/BRANCH] [...]
    python3 tools/fork-branches.py untaken     --repo DIR --upstream REF [--head B] [--json]
    python3 tools/fork-branches.py review-authors --repo DIR --range A..B --reviewer WHO [--note N] [--verdict ok|not-ok]
    python3 tools/fork-branches.py add-target  --repo DIR --target T [--parent V] [--allow-undone-parent]
    python3 tools/fork-branches.py check-done  --repo DIR --target T [--base REF]   # --base: a single-version fork
    python3 tools/fork-branches.py freeze      --repo DIR --target T [--upstream REMOTE/BRANCH] [--library owner/repo@TAG]
                                               [--accept-upstream-drift]
    python3 tools/fork-branches.py library-record --repo LIB --target T --dependent DIR [--slug owner/repo]
    python3 tools/fork-branches.py remake      --repo DIR --branch neoforge-<v>   # after a hand-made merge: the rows' step
    python3 tools/fork-branches.py cutout-check --repo DIR --branch neoforge-<v> [--fix]   # the 26.1.2 entityCutout swap
    python3 tools/fork-branches.py ci          --repo DIR (--target T | --all) --modid ID | --head [--modid ID]  [--run] [--kit-version N]
                                           # several mods: no --modid; each mod's port-ci-<NAME>.yml (ci_mods_args)
    python3 tools/fork-branches.py ci-check    --repo DIR [--target T ...] [--kit-version N]   # the head branch too
    python3 tools/fork-branches.py versions    [--refresh]   # the targeted lines (templates/fork-layer/versions.json)
    python3 tools/fork-branches.py sync-shared --repo DIR [--target T ...] [--check [--json FILE]]   # --check: read-only report
    python3 tools/fork-branches.py --self-check [--deep | --platform]   # --deep: before a release; --platform: an OS-only leg

THE SHAPE. The port branch `neoforge-1.21.1` stays exactly what it is (a single-version port). Each further Minecraft
version is a branch of its own, made from the one below it along the chain: `neoforge-1.21.3` from `neoforge-1.21.1`,
`neoforge-1.21.4` from `neoforge-1.21.3`, ... `neoforge-26.3`. Each version branch holds the FULL source for its version
(no overlay, no -Pmc): its own gradle.properties versions, so a plain `./gradlew build` builds it, its own gates, its
own CI (tools/port-ci.py run on the branch: the single-version workflow at that version) and its own release (Port CI's
tag `<mod>-<ver>-mc<version>`). A fix made at a lower version reaches the higher ones by `git merge <lower>` into each
higher branch in turn (`cascade`); the authors' new code arrives the same way, merged into the port branch first.

WHAT A VERSION BRANCH CARRIES beside the source (nothing of .multiversion/):
  build.gradle               + one line, `apply from: '.port/branch.gradle'` (templates/fork-branches/branch.gradle):
                             the Java toolchain, the NeoForm runtime, dependency swaps and the client's game directory
                             from branch.properties; without that file it does nothing
  .port/branch.gradle        the same on every version branch
  .port/INVENTORY.json       the base build's behaviour inventory (tools/layer-inventory.py), built from the port branch
  .port/<version>/           THIS version's records -- per version, so merging a lower branch upward never touches them:
     branch.properties       minecraft_version, branch, parent, parent_minecraft_version, port_branch,
                             base_minecraft_version, mv_package, the upstream freeze (upstream, upstream_commit), library
                             pins (library.<owner>/<repo>=<tag>), library=true for a library fork, and the build keys a
                             layer target had: prop.* (also written into gradle.properties), toml.*, java_version,
                             nfrt_version, substitute.* / exclude.* / port_jar.* (tools/layer-deps.py's block),
                             strip_onlyin, mixin_add.<cfg> / mixin_remove.<cfg> (this version's mixin changes over its parent)
     renames.tsv             this version's own rename rows (reviewed); moves.generated.tsv (class moves, generated);
     shared-renames.tsv      the shared library's tables this version applies (generated); drops.txt; shared-helpers.txt
     GATES.md REVIEW.md STUBS.json COST.md DEPS.md INVENTORY-CHECK.json TEST-ITEMS.md DRIFT.md RESIDUE.md BEHAVIOUR.json
     REMERGE.json DEPENDENTS.json MIGRATED.json  -- the same records a layer target had, keyed by this branch's commits
  .port/<lower version>/     the lower versions' records as of the last merge (read-only copies; their own branch rules)
A single-version fork never gets any of it: only this tool writes .port/, and only on a version branch.

RENAME ROWS ARE A TOOL. The rows are kept per version so that when code is merged into a branch, each file the merge
changed that the rows alone made (`mechanical`: the version's file equals the rows over the port branch's file) is
re-made from the port branch's new file through the version's rows (rows_tree); a file a person changed is merged by
git, and a conflict there stops the cascade for a person.

DONE (target_done): the layer's list, keyed by this branch's commits -- a green Gate C in .port/<t>/GATES.md at a
commit HEAD contains with no jar-relevant change since; no unreviewed STUBS.json entry; REVIEW.md complete from a fresh
reviewer for the commit it names, with a row for every file that differs from the parent branch (at their merge-base;
the files the rows alone made, derived build settings, added helpers and the records excepted; resources by group);
no unresolved merge or re-merge; TEST-ITEMS.md; every base behaviour item accounted for, with the committed
INVENTORY-CHECK.json equal to a fresh check; no dependency built against a library that is not done or against a
development-only checkout jar; for a library (library=true) at least one dependent recorded as Gate C green against
this library's jar (DEPENDENTS.json, `library-record`). A record naming a LAYER commit (a migrated target) counts when
.port/<t>/MIGRATED.json maps that commit to a prepared-tree digest equal to the branch's own.
A version branch of a repository of SEVERAL MODS (mod_dirs) needs the green Gate C per mod: .port/<t>/<mod>/GATES.md
(or that mod's own `<mod>-<digit>...-mc<t>` pre-release), every mod, none red (.port/<t>/<mod>/GATES-RED.md).
A SINGLE-VERSION fork (#161 U5, C2) has the same list in .port/<mc>/, judged by `check-done --base REF` against the
review base REVIEW.md records (the commit its change started from) instead of a parent branch: every file that differs
from the base is a row (no rows, parent or library record apply there), the base's behaviour inventory is the one to
account for, and DEPS.md's library pre-release mark (written by tools/round.py on a re-pin) keeps it not done.

A LAYER FORK IS REFUSED. The `.multiversion/` layer route (and `migrate`, which turned a layer into these branches)
was removed; a checkout with the layer at HEAD is refused (tools/fork-kind.py, which names the last commit that can
migrate one). A fork migrated earlier keeps its layer branches as history: they are ignored, and the records the
migration moved count through MIGRATED.json (above).

THE 26.1.2 ENTITYCUTOUT SWAP (CATALOG V60). From 26.1.2 vanilla's entityCutout does not cull (it is 1.21's
entityCutoutNoCull), entityCutoutCull does, and entityCutoutNoCullZOffset is entityCutoutZOffset. No rename row can carry
it (a swap applied twice swaps back; a file changed by hand is never re-made through the rows), so on a version branch at
26.1.2 or above whose parent builds below it each call is named by its PARENT's line: the call on the parent's same file
it pairs with decides -- 1.21's entityCutout -> entityCutoutCull, entityCutoutNoCull -> entityCutout. Only a SURE
pairing is renamed: a line the line diff finds equal (names masked), or a parent call with the same argument text; a
pairing by position only (a changed block line by line, the enclosing method in call order) is listed to decide, never
renamed. It runs by itself where code crosses that boundary (add-target, the rows' own output, the cascade's merge,
remake -- these two hold, as a decision, a line the version already had against a parent line the merge did not change:
a culling fix made on that version on purpose stays; fork-port.py's moves stage only lists) and on demand as
`cutout-check --branch neoforge-<v> [--fix]`, which lists every call to decide with its file:line, those with no parent
line (written on 26.x) included. A tree already right is left as it is. A single-version fork, or a version whose parent is already 26.1.2 or above, never takes it.

THE HEAD'S UNTAKEN CODE. `untaken` lists the authors' commits the port branch has that a version branch has not taken
(in that version's port_taken..head and reachable from their branch, or a merge of it). A cascade from a version branch
never carries them (each merge's port commit is its merge-base with the port branch); a fix at the port branch's own
version that must not carry them goes on a branch cut from the lowest version's port_taken and up with `--port-ref`,
which refuses a ref holding any. The weekly round uses both when its plan does not take the authors' code.

THE HEAD MERGE PREVIEWED. `cascade PORT..TO --plan --head-merge REF` (the weekly plan, when the authors have new
commits: the round merges them into the head before its cascade) first merges REF into the port branch on the plan's
throwaway clone only (git merge-tree and commit-tree: no checkout, no real branch, nothing pushed), then plans the
cascade from that simulated head, so the decisions the authors' code raises up the versions are in the plan. A file
that conflicts in the head merge itself takes the authors' side of each conflicting hunk for the preview and is listed
(`head_merge.conflicts`: the round's authors step ports it). REF already in the head: nothing to simulate. The
simulation failing: the plan of the head as it is, with `head_merge.error`. Without --head-merge the plan is as before.

Exit codes: 0 ok; 1 a red branch (cascade); 18 not done (check-done); 2 bad input.
Standard library only.
"""
import argparse, collections, collections.abc, datetime, hashlib, importlib.util, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time, urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
TPL = ROOT / "templates/fork-branches/branch.gradle"
PREPARE_SOURCES = ROOT / "templates/fork-layer/tools/prepare-sources.py"
SHARED_DEFAULT = ROOT / "templates/fork-layer/shared"


def shared_dir():
    """The shared library (templates/fork-layer/shared; MMVU_SHARED_DIR names another, for the self-check)."""
    return pathlib.Path(os.environ.get("MMVU_SHARED_DIR") or SHARED_DEFAULT)
REC = ".port"
BRANCH_PROPS = "branch.properties"
BRANCH_HOOK_LINE = "apply from: '.port/branch.gradle'"
BRANCH_HOOK = ("\n// Version branch (community fork only; not the authors' code): reads .port/<minecraft_version>/branch.properties\n"
               "// for what gradle.properties cannot say (Java toolchain, dependency swaps, the client's game directory).\n"
               + BRANCH_HOOK_LINE + "\n")
UNDONE_EXIT = 18
COMMIT_ID = re.compile(r"^[0-9a-f]{7,40}$")
# the keys of branch.properties that change what is built (gates and reviews go stale when one changes); the others
# (the upstream freeze, library pins, the parent's name) are bookkeeping (issue #133, gap 2)
BUILD_KEY = re.compile(r"^(?:prop\.|toml\.|java_version$|nfrt_version$|substitute\.|exclude\.|port_jar\.|port_jar_dev\.|"
                       r"strip_onlyin$)")
# files of .port/<t>/ a review judged (a change to one makes REVIEW.md stale); everything else there is a record
REVIEWED_INPUTS = ("renames.tsv", "STUBS.json", "REMERGE.json", "moves.generated.tsv", "shared-renames.tsv", "drops.txt",
                   "shared-helpers.txt")
GATES_DOC = re.compile(r"^((?!src/)[^\n]*\.md|LICENSE[^/]*|\.github/.*)$")     # port-publish.py's: nothing in a jar
LIBRARY_PENDING = "library: no dependent has passed Gate C against this library version's jar yet"
LIBRARY_PRERELEASE_MARK = "**Library pre-release (not done):**"      # tools/layer-deps.py render_md() writes it
DEV_JAR_MARK = "port_jar_dev."


def load(name, file):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


_MODS = {}


def _mod(key, file):
    if key not in _MODS:
        _MODS[key] = load(key, file)
    return _MODS[key]


def fp():
    return _mod("fork_port_fb", "fork-port.py")


def fork_kind():
    return _mod("fork_kind_fb", "fork-kind.py")


def _ps():
    if "ps" not in _MODS:
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location("prepare_sources_fb", PREPARE_SOURCES)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _MODS["ps"] = m
    return _MODS["ps"]


def git(repo, *args, input=None, env=None, check=False, binary=False):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, input=input,
                       env=env if env is not None else None, **({} if binary else {"text": True, "encoding": "utf-8",
                                                                                   "errors": "surrogateescape"}))
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:3])}: {(r.stderr or b'').strip()[-400:] if binary else r.stderr.strip()[-400:]}")
    return r


def mc_key(v):
    return tuple(int(x) if x.isdigit() else 0 for x in re.findall(r"\d+|[A-Za-z]+", v))


def branch_name(t):
    return f"neoforge-{t}"


def parse_props(text):
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip().replace("\\:", ":")] = v.strip()
    return out


def read_file(p):
    p = pathlib.Path(p)
    return p.read_text(encoding="utf-8", errors="surrogateescape") if p.is_file() else ""


def set_props_text(text, updates):
    """`text` (a .properties file) with each key of updates set, every other line kept as it is; new keys appended.
    A CRLF file stays CRLF."""
    crlf = "\r\n" in (text or "")
    if crlf:
        text = text.replace("\r\n", "\n")
    lines = text.split("\n") if text else []
    trail = bool(lines) and lines[-1] == ""
    if trail:
        lines = lines[:-1]
    left = dict(updates)
    for i, line in enumerate(lines):
        if "=" in line and not line.lstrip().startswith("#"):
            k = line.split("=", 1)[0].strip()
            if k in left:
                lines[i] = f"{k}={left.pop(k)}"
    lines += [f"{k}={v}" for k, v in left.items()]
    out = "\n".join(lines) + "\n"
    return out.replace("\n", "\r\n") if crlf else out


# ---------------------------------------------------------------- what a checkout / tree is


def rec_dir(root, t):
    return pathlib.Path(root) / REC / t


def checkout_version(root):
    """The Minecraft version of a version branch checked out (or exported) at `root`: gradle.properties'
    minecraft_version when .port/<it>/branch.properties exists there; else None (the port branch, a single-version fork,
    a layer branch). A repository of SEVERAL MODS (mod_dirs: no build at the root) names its version in each mod
    folder's gradle.properties: the one they all name."""
    mc = parse_props(read_file(pathlib.Path(root) / "gradle.properties")).get("minecraft_version")
    if not mc:
        by = {m: parse_props(read_file(pathlib.Path(root) / m / "gradle.properties")).get("minecraft_version")
              for m in mod_dirs(root)}
        mcs = set(by.values())
        if len(mcs) > 1 and any((rec_dir(root, x) / BRANCH_PROPS).is_file() for x in mcs if x):
            raise SystemExit(f"{root}: the mod folders name different Minecraft versions in their gradle.properties ("
                             + ", ".join(f"{m}: {x or 'none'}" for m, x in sorted(by.items()))
                             + "): a version branch builds every mod for its one version; set minecraft_version alike")
        mc = mcs.pop() if len(mcs) == 1 else None
    return mc if mc and (rec_dir(root, mc) / BRANCH_PROPS).is_file() else None


MOD_ID_LINE = re.compile(r"(?m)^\s*mod_id\s*[=:]\s*\S")


def mod_dirs(root, ref=None):
    """A repository of SEVERAL SEPARATE MODS (issue #274): its top-level folders whose own gradle.properties names a
    mod_id, sorted -- [] when the root gradle.properties names one (the one-mod layout every tool assumes) or no folder
    does. tools/fork-kind.py's mod_dirs rule; read from git at `ref` when given (`root` a clone), else from the tree at
    `root` (a checkout, or an export the done check judges)."""
    root = pathlib.Path(root)
    if ref:
        def text(rel):
            r = git(root, "show", f"{ref}:{rel}")
            return r.stdout if r.returncode == 0 else ""
        tops = git(root, "ls-tree", "-d", "--name-only", ref).stdout.split()
    else:
        def text(rel):
            return read_file(root / rel)
        tops = [x.name for x in root.iterdir() if x.is_dir()] if root.is_dir() else []
    if MOD_ID_LINE.search(text("gradle.properties")):
        return []
    return sorted(t for t in tops if not t.startswith(".") and MOD_ID_LINE.search(text(f"{t}/gradle.properties")))


def mod_records(root, t):
    """[(mod folder, its records dir .port/<t>/<mod>/)] of version t's tree at `root` when it is a version branch of a
    repository of several mods; [] otherwise (a one-mod version branch, a single-version fork: their records stay in
    .port/<t>/). Each mod's gate records (GATES.md, GATES-RED.md) live in its own dir; the other records are the
    version's."""
    if not (rec_dir(root, t) / BRANCH_PROPS).is_file():
        return []
    off = fork_kind().mods_off(root, t, None)        # a mod t leaves off (mods-off.txt) has no record to judge at t
    return [(m, rec_dir(root, t) / m) for m in mod_dirs(root) if m not in off]


def info(root, t):
    return parse_props(read_file(rec_dir(root, t) / BRANCH_PROPS))


def chain(root, t):
    """t, its parent version, theirs ..., down to (not including) the port branch: read from the branch.properties
    copies in this tree (a version branch carries its ancestors' records). Nearest first."""
    out, v = [], t
    while v and v not in out:
        out.append(v)
        p = info(root, v)
        v = p.get("parent_minecraft_version") if p.get("parent") != p.get("port_branch") else None
    return out


def resolve_branch(repo, name):
    """A commit for branch `name`: the local branch, else origin's. None when neither exists."""
    for ref in (f"refs/heads/{name}", f"refs/remotes/origin/{name}"):
        r = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        if r.returncode == 0:
            return r.stdout.strip()
    return None


def fresh_branch(repo, name):
    """A commit for branch `name`, the newer of the local branch and origin's: origin's when the local branch is behind
    it (a fetch after the parent's PR merged), the local one when it is ahead or has diverged (a merge not pushed yet).
    None when neither exists."""
    loc = git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}^{{commit}}").stdout.strip()
    org = git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{name}^{{commit}}").stdout.strip()
    if loc and org and loc != org and git(repo, "merge-base", "--is-ancestor", loc, org).returncode == 0:
        return org
    return loc or org or None


def origin_sync(repo, names, change=True, say=print):
    """Before a cascade reads its branches: are the local ones what origin has? tools/origin-sync.py (the one
    implementation; port-sync.py runs it too): fetch origin; a branch strictly behind is fast-forwarded (change), else
    origin's commit read in its place (the plan's throwaway clone); diverged, or behind with a dirty checkout, refused --
    except a divergence that is only the round's records (or the same tree): origin merged in (#418).
    -> ({name: origin's commit} for the branches to read at origin's commit, None) or (None, why refused)."""
    return load("origin_sync_fb", "origin-sync.py").origin_sync(repo, names, change=change, say=say, merge_records=True)


def is_branch_fork(repo, t):
    """Has the clone a version branch for t (local or origin) carrying .port/<t>/branch.properties?"""
    c = resolve_branch(repo, branch_name(t))
    return bool(c) and git(repo, "cat-file", "-e", f"{c}:{REC}/{t}/{BRANCH_PROPS}").returncode == 0


# ---------------------------------------------------------------- trees and blobs


def tree_entries(repo, ref, prefix=None):
    """{path: (mode, blob)} of commit `ref` (optionally under `prefix`)."""
    r = git(repo, "ls-tree", "-r", "-z", "--full-tree", ref, *([prefix] if prefix else []), check=True)
    out = {}
    for ent in r.stdout.split("\0"):
        if not ent:
            continue
        meta, path = ent.split("\t", 1)
        mode, typ, blob = meta.split()
        if typ == "blob":
            out[path] = (mode, blob)
    return out


def cat_blobs(repo, blobs):
    """{blob: bytes} for each blob id, through one `git cat-file --batch`."""
    blobs = list(dict.fromkeys(blobs))
    if not blobs:
        return {}
    r = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch"], input=("\n".join(blobs) + "\n").encode(),
                       capture_output=True, check=True)
    data, out, i = r.stdout, {}, 0
    for b in blobs:
        j = data.index(b"\n", i)
        head = data[i:j].split()
        size = int(head[2])
        out[b] = data[j + 1:j + 1 + size]
        i = j + 1 + size + 1
    return out


def ref_files(repo, ref, prefix=None):
    """{path: bytes} of commit `ref` (optionally under prefix)."""
    ents = tree_entries(repo, ref, prefix)
    data = cat_blobs(repo, [b for _m, b in ents.values()])
    return {p: data[b] for p, (_m, b) in ents.items()}


def hash_blobs(files):
    """{path: blob id} of {path: bytes}, the ids git would store (no repository needed)."""
    out = {}
    for p, data in files.items():
        out[p] = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    return out


def root_files(repo, root, work):
    """{path: bytes} of the tree at `root`: a work tree of `repo` (work=True: tracked and untracked-not-ignored files,
    each AS GIT WOULD STORE IT -- an unmodified file is its index blob, any other goes through git's clean filter, so a
    Windows checkout with core.autocrlf=true reads as the blobs do, never as CRLF bytes), or an exported directory
    (every file, the blobs' own bytes)."""
    root = pathlib.Path(root)
    if work:
        z = lambda *a: [x for x in git(root, *a, check=True).stdout.split("\0") if x]
        index = {}
        for ent in z("ls-files", "-z", "-s"):
            meta, path = ent.split("\t", 1)
            index[path] = meta.split()[1]
        dirty = set(z("ls-files", "-z", "-m")) | set(z("ls-files", "-z", "-o", "--exclude-standard"))
        blobs = {p: b for p, b in index.items() if p not in dirty and (root / p).is_file()}
        rest = sorted(p for p in dirty if (root / p).is_file())
        if rest:       # the clean form of an edited or new file: hash-object with the path's filters (written: catable)
            r = subprocess.run(["git", "-C", str(root), "hash-object", "-w", "--stdin-paths"], input="".join(f"{x}\n" for x in rest),
                               capture_output=True, text=True, encoding="utf-8", check=True)
            blobs.update(zip(rest, r.stdout.split()))
        data = cat_blobs(root, blobs.values())
        return {p: data[b] for p, b in sorted(blobs.items())}
    else:
        paths = [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts]
    out = {}
    for p in sorted(set(paths)):
        f = root / p
        if f.is_file():
            out[p] = f.read_bytes()
    return out


def root_modes(repo, root, ref, work):
    """{path: git mode} of the tree root_files reads: work=True, the index's modes, an edited or new file's from the
    file itself (its executable bit, where the file system has one); else commit `ref`'s."""
    if not work:
        return {p: m for p, (m, _b) in tree_entries(repo, ref).items()}
    root = pathlib.Path(root)
    z = lambda *a: [x for x in git(root, *a, check=True).stdout.split("\0") if x]
    out = {}
    for ent in z("ls-files", "-z", "-s"):
        meta, path = ent.split("\t", 1)
        out[path] = meta.split()[0]
    if os.name != "nt":
        for path in set(z("ls-files", "-z", "-m")) | set(z("ls-files", "-z", "-o", "--exclude-standard")):
            f = root / path
            if f.is_file() and not f.is_symlink():
                out[path] = "100755" if os.stat(f).st_mode & 0o111 else "100644"
    return out


def export(repo, ref, dest):
    """Write commit `ref`'s tree into `dest` (no worktree, no index of the clone's is touched)."""
    dest = pathlib.Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for p, data in ref_files(repo, ref).items():
        f = dest / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    return dest


# ---------------------------------------------------------------- rename rows as a tool

_RULES_CACHE = {}


def rules_of(table_text):
    """prepare-sources.py's rules for a table text: (regex rules, token pattern, token table). Cached by the text."""
    hit = _RULES_CACHE.get(table_text)
    if hit is None:
        hit = _RULES_CACHE[table_text] = _rules_of(table_text)
    return hit


def dedupe_table(table_text, warn=None):
    """A chain table with each repeated row kept once (#424 item 7): a chain table joins a version's own rows, its
    moves and the shared tables, and one row in two of them (a fork row the library later shipped) is a duplicate
    prepare-sources' loader refuses, so a sync stopped on it. The same `from` with the same `to` again is dropped. A
    TYPE row with a DIFFERENT `to` keeps the first (nearest) one and drops the other with a warning (`warn(msg)`,
    default stderr): the table is nearest first, so a version's own row wins over a shared one. A `member:` or `re:`
    row with a different `to` is kept, so the loader refuses the table as before: one member name may be two
    classes' methods, and no row can say which."""
    warn = warn or (lambda m: print(m, file=sys.stderr))
    seen, out = {}, []
    for line in table_text.split("\n"):
        body = line.strip()
        if body and not body.startswith("#") and "\t" in line:
            frm, to = (x.strip() for x in line.split("\t", 1))
            if frm in seen:
                if seen[frm] == to:
                    continue
                if not frm.startswith(("member:", "re:")):
                    warn(f"fork-branches: rename row {frm!r} -> {to!r} repeats an earlier row with a different target "
                         f"({seen[frm]!r}): the earlier (nearer) row is kept")
                    continue
            else:
                seen[frm] = to
        out.append(line)
    return "\n".join(out)


SECTION_RE = re.compile(r"^# ---- (?:moves |shared )?(\d[\w.-]*)")


def row_versions(table_text):
    """{row `from`: the Minecraft version of the chain table section it is in (`# ---- <v>`, `# ---- moves <v>
    (generated)`, `# ---- shared <v>`)}; a row before any section header is absent (its version unknown)."""
    out, cur = {}, None
    for line in table_text.split("\n"):
        m = SECTION_RE.match(line)
        if m:
            cur = m.group(1)
            continue
        body = line.strip()
        if cur and body and not body.startswith("#") and "\t" in line:
            out.setdefault(line.split("\t", 1)[0].strip(), cur)
    return out


def _rules_of(table_text):
    ps = _ps()
    table_text = dedupe_table(table_text)
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d) / "t.tsv"
        f.write_text(table_text, encoding="utf-8")
        rows = ps.load_renames(str(f))
    tokens, regexes = ps.split_rules(rows)
    vers = row_versions(table_text)
    pattern, table = ps.build_pattern(compose_type_rows(tokens, vers))
    return regexes, pattern, table


def compose_rows(rows):
    """[(from, to, version or None)] -> [(from, the end of its chain)] (#424 item 6). One version's rows are one pass
    (a swap A->B, B->A at one version stays a swap), and a version's rows rewrite the text the older versions' rows
    made: so a row's target follows a row of a strictly NEWER version only (A->B at 1.21.3, B->C at 1.21.5: A reaches
    C; W->X at 1.21.5, X->Y at 1.21.3: W stops at X, a name freed and reused). A row of no known version follows
    nothing and is followed by nothing: a table with no section headers is one pass, as prepare-sources makes it."""
    first = {}
    for frm, to, v in rows:
        first.setdefault(frm, (to, v))
    out = []
    for frm, to, v in rows:
        cur, cv, seen = to, v, {frm}
        while cv is not None and cur in first and cur not in seen:
            nxt, nv = first[cur]
            if nv is None or mc_key(nv) <= mc_key(cv):
                break
            seen.add(cur)
            cur, cv = nxt, nv
        out.append((frm, cur))
    return out


def compose_type_rows(tokens, versions=None):
    """The type rows of a chain table with each chain followed to its end (compose_rows, by each row's section version
    in `versions`): the type sweep is one pass over the text (a name it wrote is not read again), so a class renamed
    A->B at one version and B->C at a newer one stopped at its middle name B. [(from, to, exhaustive)] in, the same
    rows out, each `to` the end of its chain. Member and re: rows run in table order, as before: composing member rows
    the same way changes what the rows alone make of a file a cascade already made, so such a file of an existing fork
    would read as changed by hand (the fixture's 1.21.4 ExampleMod.java: x.newCall(), made by table order, where the
    composed rows make x.newerCall()); that needs a migration first."""
    versions = versions or {}
    ends = compose_rows([(frm, to, versions.get(frm)) for frm, to, _ex in tokens])
    return [(frm, end, ex) for (frm, end), (_f, _t, ex) in zip(ends, tokens)]


def apply_rules(text, rules, implied=None):
    """`text` rewritten exactly as prepare-sources.py rewrites an authors' file: regex/member rules first, in table
    order, then the type-token sweep (its chains composed: compose_type_rows), then the simple names that follow a renamed import (prepare-sources'
    implied_renames: `implied`, else read from this text); CRLF kept."""
    regexes, pattern, table = rules
    crlf = "\r\n" in text
    if crlf:
        text = text.replace("\r\n", "\n")
    ps = _ps()
    text = ps.guard_overloads(text)          # a surviving overload (mulPose with a matrix) no row may rename
    for rx, repl, _ex in regexes:
        text = rx.sub(repl, text)
    if pattern is not None:
        if implied is None:
            implied = ps.implied_renames(text, table)
        text = pattern.sub(lambda m: table[m.group(1)], text)
        text = ps.apply_implied(text, implied)[0]
    text = ps.unguard(text)
    return text.replace("\n", "\r\n") if crlf else text


ONLYIN = re.compile(r"\n[ \t]*@OnlyIn\([^)]*\)[ \t]*")


def strip_onlyin_text(text):
    """@OnlyIn removed -- it reads the file as text, so a CRLF file is stripped line
    for line and stays CRLF (the bare pattern on CRLF text would leave a stray \\r behind each removed annotation)."""
    if "\r\n" not in text:
        return ONLYIN.sub("", text)
    return ONLYIN.sub("", text.replace("\r\n", "\n")).replace("\n", "\r\n")


def apply_rules_to_files(paths, rules):
    """Apply `rules` to each file of `paths` in place, as bytes (line endings, and any byte that is not UTF-8, kept
    exactly). -> the number of files changed."""
    n = 0
    for f in paths:
        old = pathlib.Path(f).read_bytes()
        new = apply_rules(old.decode("utf-8", "surrogateescape"), rules).encode("utf-8", "surrogateescape")
        if new != old:
            pathlib.Path(f).write_bytes(new); n += 1
    return n


def java_segments(text):
    """`text` (Java source) cut into [(is_comment, piece)] that join back to it exactly: `//` comments (to the end of
    the line, the line break not included), `/* ... */` and `/** ... */` comments; everything else -- code, string
    and char literals, text blocks -- is code (a `//` inside a string is no comment)."""
    out, i, n, start = [], 0, len(text), 0
    while i < n:
        c = text[i]
        if text.startswith('"""', i):
            j = text.find('"""', i + 3)
            while j != -1 and text[j - 1] == "\\":
                j = text.find('"""', j + 1)
            i = n if j == -1 else j + 3
        elif c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            i = j + 1
        elif text.startswith("//", i) or text.startswith("/*", i):
            if i > start:
                out.append((False, text[start:i]))
            if text[i + 1] == "/":
                j = i
                while j < n and text[j] not in "\r\n":
                    j += 1
            else:
                j = text.find("*/", i + 2)
                j = n if j == -1 else j + 2
            out.append((True, text[i:j]))
            i = start = j
        else:
            i += 1
    if start < n:
        out.append((False, text[start:]))
    return out


def apply_rules_code(text, rules):
    """apply_rules() on the code of a Java file only: every comment kept byte for byte (a javadoc naming a class by
    its old package stays as written). String literals are code here, as for apply_rules()."""
    ps = _ps()
    text = ps.guard_overloads(text)          # the whole file's declarations decide (a piece may not hold them)
    # the whole file's imports decide which simple names follow a renamed class (a piece may not hold the import);
    # read after the regex rules, as apply_rules reads it
    regexes, pattern, table = rules
    pre = text
    for rx, repl, _ex in regexes:
        pre = rx.sub(repl, pre)
    implied = ps.implied_renames(pre, table) if pattern is not None else {}
    return ps.unguard("".join(piece if comment else apply_rules(piece, rules, implied) for comment, piece in java_segments(text)))


def apply_moves_to_files(paths, rules, mechanical=()):
    """The moves stage's rows over the branch's source: a file the rows alone made (`mechanical`, by path) is re-made
    whole, comments included -- it must stay exactly what the rows make of the port branch's file, which is what the
    cascade compares -- and every other file (changed by hand: a review row already) in its code only, its comments
    untouched. Bytes kept as apply_rules_to_files() keeps them. -> the number of files changed."""
    mech = {str(pathlib.Path(m)) for m in mechanical}
    n = 0
    for f in paths:
        old = pathlib.Path(f).read_bytes()
        text = old.decode("utf-8", "surrogateescape")
        new = (apply_rules(text, rules) if str(pathlib.Path(f)) in mech else apply_rules_code(text, rules)) \
            .encode("utf-8", "surrogateescape")
        if new != old:
            pathlib.Path(f).write_bytes(new); n += 1
    return n


def chain_table(read, t, chain_):
    """The table a layer's prepare builds for t (fork rows nearest first: renames.tsv, then moves.generated.tsv, of
    each chain version; then the shared tables), from the .port/<v>/ files `read(path)` returns ("" when absent).
    The shared tables are t's shared-renames.tsv, then every section a lower chain version's file holds and t's does
    not (nearest first): a version's file may hold only the sections above its parent (a branch that took the port
    branch's content by merge only), and each lower version's shared rows still apply to the code at t (#276)."""
    rows = []
    for v in chain_:
        r = read(f"{REC}/{v}/renames.tsv")
        if r:
            rows.append(f"# ---- {v}\n" + r)
        m = read(f"{REC}/{v}/moves.generated.tsv")
        if m:
            rows.append(f"# ---- moves {v} (generated)\n" + m)
    s = read(f"{REC}/{t}/shared-renames.tsv")
    if s:
        rows.append(s)
    rows += [sec.rstrip("\n") + "\n" for sec in chain_shared(read, [v for v in chain_ if v != t],
                                                              have=shared_sections(s)).values()]
    return "\n".join(rows) + "\n"


def chain_shared(read, chain_, have=None):
    """{'shared <v>': section text} of every shared-renames.tsv section the chain versions' files hold (nearest first,
    the first copy of a section kept), less the sections named in `have`."""
    out = {}
    for v in chain_:
        for k, sec in shared_sections(read(f"{REC}/{v}/shared-renames.tsv")).items():
            if k not in out and k not in (have or {}):
                out[k] = sec
    return out


def shared_sections(text):
    """{'shared <v>': section text} of a shared-renames.tsv (sections start `# ---- shared <v>`)."""
    out, cur = {}, None
    for line in (text or "").split("\n"):
        m = re.match(r"^# ---- (shared \S+)", line)
        if m:
            cur = m.group(1)
            out[cur] = line + "\n"
        elif cur:
            out[cur] += line + "\n"
    return out


def own_table(read, t, parent):
    """The rows t adds over its parent version: its renames.tsv and moves.generated.tsv, and the shared tables its
    parent does not apply. What converts the parent's text to t's when the chain table cannot be used."""
    rows = []
    r = read(f"{REC}/{t}/renames.tsv")
    if r:
        rows.append(f"# ---- {t}\n" + r)
    m = read(f"{REC}/{t}/moves.generated.tsv")
    if m:
        rows.append(f"# ---- moves {t} (generated)\n" + m)
    # the parent applies every section of its whole chain (chain_table), not only the ones its own file holds
    mine, theirs = shared_sections(read(f"{REC}/{t}/shared-renames.tsv")), \
        (chain_shared(read, chain_read(read, parent)) if parent else {})
    rows += [v for k, v in mine.items() if k not in theirs]
    return "\n".join(rows) + "\n"


def drops_of(read, chain_):
    out = set()
    for v in chain_:
        for line in read(f"{REC}/{v}/drops.txt").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                out.add(line)
    return out


# what the rows make of one port-branch file, by (table text, strip, swap, blob id): a blob id names its bytes, so the
# entry is right in any repository and for any port commit that holds the blob -- each file is converted once per run
# for each distinct table, however many versions, merges and port commits ask (#281: every file of the port branch
# was put through the rows again for every merge, minutes per version on a large fork)
_ROWS_FILE_CACHE = {}
_BLOB_CACHE = {}


class RowsTree(collections.abc.Mapping):
    """rows_tree()'s result: {path: bytes}, each value converted only when it is read (and kept in _ROWS_FILE_CACHE);
    the first read fetches the tree's blobs not converted yet in one `git cat-file --batch`."""

    def __init__(self, repo, blobs, key, convert):
        self._repo, self._blobs, self._key, self._convert = repo, blobs, key, convert

    def _fetch(self, blobs):
        missing = [b for b in dict.fromkeys(blobs) if b not in _BLOB_CACHE and (self._key, b) not in _ROWS_FILE_CACHE]
        if missing:
            _BLOB_CACHE.update(cat_blobs(self._repo, missing))

    def __getitem__(self, path):
        blob = self._blobs[path]
        hit = _ROWS_FILE_CACHE.get((self._key, blob))
        if hit is None:
            if blob not in _BLOB_CACHE:
                self._fetch(self._blobs.values())       # one `git cat-file --batch` for the tree, not one per file
            hit = _ROWS_FILE_CACHE[(self._key, blob)] = self._convert(_BLOB_CACHE[blob])
        return hit

    def __iter__(self):
        return iter(self._blobs)

    def __len__(self):
        return len(self._blobs)

    def items(self):
        self._fetch(self._blobs.values())
        return collections.abc.ItemsView(self)

    def values(self):
        self._fetch(self._blobs.values())
        return collections.abc.ValuesView(self)


def rows_tree(repo, port_ref, read, t, chain_=None, strip=None):
    """{src/<set>/java/<rel>: bytes} -- every .java file of the port branch at `port_ref`, through t's chain table
    (and @OnlyIn stripped when t has strip_onlyin=true), the drops left out: what the rows alone make of the authors'
    code at t. A version's file equal to this is mechanical (no review row; re-made on a merge). A RowsTree: a file is
    converted when it is read, once per run for each table (_ROWS_FILE_CACHE)."""
    chain_ = chain_ or [t]
    table = chain_table(read, t, chain_)
    rules = rules_of(table)
    drops = drops_of(read, chain_)
    tprops = parse_props(read(f"{REC}/{t}/{BRANCH_PROPS}"))
    strip = tprops.get("strip_onlyin") == "true" if strip is None else strip
    # a version at 26.1.2 or above over a port branch below it: the entityCutout family named for what the port
    # branch's call meant (CATALOG V60) -- from the port's own text, so it is right whatever the rows did to the names
    swap = cutout_crossing(t, tprops.get("base_minecraft_version"))

    def convert(data):
        port_text = data.decode("utf-8", "surrogateescape")
        text = apply_rules(port_text, rules)
        if swap:
            text = cutout_translate(port_text, text)
        if strip:
            text = strip_onlyin_text(text)
        return text.encode("utf-8", "surrogateescape")
    blobs = {}
    for path, (_mode, blob) in tree_entries(repo, port_ref, "src").items():
        m = re.match(r"^src/([^/]+)/java/(.+\.java)$", path)
        if not m or (m.group(1) == "main" and m.group(2) in drops):
            continue
        blobs[path] = blob
    return RowsTree(repo, blobs, (table, bool(strip), bool(swap)), convert)


def reader_of_root(root):
    root = pathlib.Path(root)
    return lambda p: read_file(root / p)


def reader_of_ref(repo, ref):
    def read(p):
        r = git(repo, "show", f"{ref}:{p}")
        return r.stdout if r.returncode == 0 else ""
    return read


# ---------------------------------------------------------------- derived files (no review row when exact)


def toml_rewrite(text, ranges):
    """A neoforge.mods.toml rewrite: versionRange of the [[dependencies.*]] block whose modId a key
    names ("minecraft", "neoforge") set to its range; every other line, and the line endings, kept."""
    out, mod = [], None
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        if body.strip().startswith("["):
            mod = None
        m = re.match(r'^\s*modId\s*=\s*"([^"]+)"', body)
        if m:
            mod = m.group(1)
        v = re.match(r'^(\s*versionRange\s*=\s*)"[^"]*"(.*)$', body)
        if mod is not None and mod in ranges and v:
            line = f'{v.group(1)}"{ranges[mod]}"{v.group(2)}' + line[len(body):]
        out.append(line)
    return "".join(out)


def mixin_spec(value):
    """`client:A,B;mixins:C` -> [(array, class)] (a `mixin_add.<config>` / `mixin_remove.<config>` value)."""
    out = []
    for spec in (value or "").split(";"):
        array, _, classes = spec.partition(":")
        out += [(array.strip(), c.strip()) for c in classes.split(",") if c.strip()]
    return out


def mixin_edit(obj, adds, removes):
    """A mixin config edit on the parsed config: each add appended to its array when absent, each
    remove taken out (ValueError when the config does not list it). Order kept."""
    obj = json.loads(json.dumps(obj))
    for array, c in adds:
        lst = list(obj.get(array) or [])
        if c not in lst:
            lst.append(c)
        obj[array] = lst
    for array, c in removes:
        lst = list(obj.get(array) or [])
        if c not in lst:
            raise ValueError(f"mixin remove names {array}:{c}, which the config does not list")
        obj[array] = [x for x in lst if x != c]
    return obj


def jload(x):
    """JSON from bytes or text that may start with a UTF-8 byte-order mark and need not be valid UTF-8 elsewhere."""
    if isinstance(x, bytes):
        x = x.decode("utf-8", "surrogateescape")
    return json.loads(x.lstrip("\ufeff"))


def json_like(obj, like):
    """`obj` as JSON in the indentation of `like` (the file it replaces), with its byte-order mark when it had one."""
    m = re.search(r"\n([ \t]+)\S", like or "")
    ind = m.group(1) if m else "  "
    ind = len(ind) if " " in ind else ind
    text = json.dumps(obj, indent=ind, ensure_ascii=False)
    if "\r\n" in (like or ""):
        text = text.replace("\n", "\r\n")
    nl = "\r\n" if "\r\n" in (like or "") else "\n"
    return ("\ufeff" if (like or "").startswith("\ufeff") else "") + text + (nl if (like or "\n").endswith("\n") else "")


def mixin_delta(base_obj, cur_obj):
    """(adds, removes) [(array, class)] that turn base_obj's arrays into cur_obj's."""
    adds, removes = [], []
    for array in sorted(set(base_obj) | set(cur_obj)):
        b, c = base_obj.get(array), cur_obj.get(array)
        if not (isinstance(b, list) or isinstance(c, list)):
            continue
        b, c = list(b or []), list(c or [])
        adds += [(array, x) for x in c if x not in b]
        removes += [(array, x) for x in b if x not in c]
    return adds, removes


def spec_text(pairs):
    by = {}
    for array, c in pairs:
        by.setdefault(array, []).append(c)
    return ";".join(f"{a}:{','.join(cs)}" for a, cs in by.items())


def derived_ok(path, base, cur, props):
    """Does `cur` (bytes) follow from the parent's `base` (bytes) through this version's build keys alone -- a file the
    tool writes, never a person's edit? gradle.properties (prop.*), neoforge.mods.toml (toml.*), a mixin config
    (mixin_add./mixin_remove.<file>), build.gradle (the hook line)."""
    if base is None or cur is None:
        return False
    name = path.rsplit("/", 1)[-1]
    b, c = base.decode("utf-8", "surrogateescape"), cur.decode("utf-8", "surrogateescape")
    if path == "gradle.properties":
        return set_props_text(b, {k[5:]: v for k, v in props.items() if k.startswith("prop.")}) == c
    if path == "build.gradle":
        return c in (b, b.rstrip("\n") + "\n" + BRANCH_HOOK)
    if name == "neoforge.mods.toml" and path.startswith("src/"):
        return toml_rewrite(b, {k[5:]: v for k, v in props.items() if k.startswith("toml.")}) == c
    if path.startswith("src/") and "/resources/" in path and name.endswith(".json") and \
            (f"mixin_add.{name}" in props or f"mixin_remove.{name}" in props):
        try:
            want = mixin_edit(jload(b), mixin_spec(props.get(f"mixin_add.{name}")),
                              mixin_spec(props.get(f"mixin_remove.{name}")))
            return jload(c) == want
        except ValueError:
            return False
    return False


# ---------------------------------------------------------------- what counts as a change


def jar_relevant(path, t):
    """Can a change to `path` change version t's jar? Everything but this branch's records (its branch.properties is
    judged by its build keys, other versions' record copies never), documents and CI files."""
    if path.startswith(REC + "/"):
        return path in (f"{REC}/branch.gradle", f"{REC}/{t}/{BRANCH_PROPS}")
    return not GATES_DOC.match(path)


def build_keys(props_text):
    return "\n".join(sorted(f"{k}={v}" for k, v in parse_props(props_text).items() if BUILD_KEY.match(k)))


def digests(files, t, modes=None):
    """(jar digest, review-inputs digest) of a version branch's tree {path: bytes}: what a gate run (the jar-relevant
    files and the build keys) and a review (also the reviewed inputs of .port/<t>/) judged. With `modes` ({path:
    mode}, a file without one 100644) a jar-relevant file's mode counts too, so an executable bit gained or lost
    stales the record (MIGRATED.json says "with_modes"; a record written without them is read as it was)."""
    blobs = hash_blobs(files)
    props = f"{REC}/{t}/{BRANCH_PROPS}"
    h = hashlib.sha256()
    for p in sorted(blobs):
        if jar_relevant(p, t) and p != props:
            mode = "" if modes is None else f"\0{modes.get(p, '100644')}"
            h.update(f"{p}\0{blobs[p]}{mode}\n".encode("utf-8", "surrogateescape"))
    h.update(build_keys(files.get(props, b"").decode("utf-8", "surrogateescape")).encode("utf-8"))
    r = hashlib.sha256()
    for name in REVIEWED_INPUTS:
        p = f"{REC}/{t}/{name}"
        if p in blobs:
            r.update(f"{p}\0{blobs[p]}\n".encode("utf-8"))
    return h.hexdigest(), r.hexdigest()


def changes_since(repo, root, t, c, ref, work):
    """Files that differ between commit c and the version branch at `root` (ref: its commit; work: root is the
    checkout, so edited and untracked files count too), with branch.properties counted only when its build keys
    changed. -> (jar-relevant, review-relevant) lists, or None when git cannot tell."""
    d = git(repo, "diff", "--name-only", c, ref)
    if d.returncode:
        return None
    names = {x for x in d.stdout.splitlines() if x}
    if work:
        w = git(root, "diff", "--name-only", "HEAD")
        u = git(root, "ls-files", "--others", "--exclude-standard", "--", "src", REC)
        if w.returncode or u.returncode:
            return None
        names |= {x for x in (w.stdout + "\n" + u.stdout).splitlines() if x}
    props = f"{REC}/{t}/{BRANCH_PROPS}"
    if props in names:
        old = git(repo, "show", f"{c}:{props}")
        if build_keys(old.stdout if old.returncode == 0 else "") == build_keys(read_file(pathlib.Path(root) / props)):
            names.discard(props)
    jar = sorted(n for n in names if jar_relevant(n, t))
    review = sorted(set(jar) | {n for n in names if n.startswith(f"{REC}/{t}/") and n.rsplit("/", 1)[-1] in REVIEWED_INPUTS})
    return jar, review


def migrated(root, t):
    try:
        return json.loads(read_file(rec_dir(root, t) / "MIGRATED.json") or "{}")
    except ValueError:
        return {}


def commit_current(repo, root, t, c, ref, work, kind, files=None, items=None):
    """(ok, why) for a record (kind "gates" or "review") naming commit c: c is ref or an ancestor of it with no
    jar-relevant (gates) / build-or-reviewed-input (review) change since; or c is a layer commit .port/<t>/MIGRATED.json
    maps to the digests the branch tree has now (an unchanged target that moved from the layer)."""
    if not COMMIT_ID.match(c or ""):
        return False, f"names {c!r}, which is not a commit id (7-40 hex digits)"
    known = git(repo, "rev-parse", "--verify", "--quiet", f"{c}^{{commit}}")
    if known.returncode == 0 and git(repo, "merge-base", "--is-ancestor", c, ref).returncode == 0:
        ch = changes_since(repo, root, t, c, ref, work)
        if ch is None:
            return False, f"cannot compare with {c} (git failed)"
        ch = ch[0] if kind == "gates" else ch[1]
        if ch and kind == "review" and items is not None and not set(ch) & {f for _k, f in items} \
                and not any(x.startswith(f"{REC}/{t}/") for x in ch):
            rng = authors_reviewed(repo, root, t, c, ref)      # the change is the authors' through the rows, reviewed once
            if rng:
                return True, f"current at {c}: the {len(ch)} file(s) changed since are the authors' change {rng} through " \
                             f"the rows, reviewed once for every version (AUTHORS-REVIEWS.md)"
        if ch and kind == "review":
            where = change_reviewed(repo, root, ch, c, ref, work)
            if where:
                return True, f"current at {c}: the {len(ch)} file(s) changed since are a change already reviewed " \
                             f"ok at {where}, file for file (CHANGE-REVIEWS.md)"
        if ch:
            return False, f"{len(ch)} file(s) changed since {c}, e.g. {ch[0]}"
        return True, f"current at {c}"
    rec = migrated(root, t).get("recorded") or {}
    hit = next((v for k, v in rec.items() if k.startswith(c) or c.startswith(k)), None)
    if hit is None:
        return False, (f"names {c}, which is not an ancestor of this branch" if known.returncode == 0
                       else f"names {c}, which is not a commit in this clone") + " (and MIGRATED.json does not map it)"
    if hit.get("error"):
        return False, f"names layer commit {c}, whose prepared tree could not be digested at migration: {hit['error']}"
    files = files if files is not None else root_files(repo, root, work)
    jar, inputs = digests(files, t, root_modes(repo, root, ref, work) if hit.get("with_modes") else None)
    if jar != hit.get("digest"):
        return False, f"names layer commit {c}: the branch's tree no longer equals what the layer prepared there (migrated)"
    if kind == "review" and inputs != hit.get("review_inputs"):
        return False, f"names layer commit {c}: a reviewed input of .port/{t}/ changed since it was migrated"
    return True, f"current at layer commit {c} (migrated: same prepared tree)"


# ---------------------------------------------------------------- review items: the files that differ from the parent


def first_difference(a, b, width=40):
    """repr of about `width` bytes around the first byte where a and b differ (a self-check's failure message)."""
    if a is None or b is None:
        return f"{'missing' if a is None else len(a)} vs {'missing' if b is None else len(b)} bytes"
    i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
    lo = max(0, i - width // 2)
    return f"at byte {i}: {a[lo:i + width // 2]!r} vs {b[lo:i + width // 2]!r}"


def explain_changed(repo, t, ref, path):
    """Why version t's `path` at commit `ref` reads as changed (a review row): its bytes against what the rows alone
    make of the port branch's file, and against the parent's file through the rows t adds (@OnlyIn stripped when t
    strips it) -- the first differing bytes of each, for a failure message."""
    with tempfile.TemporaryDirectory() as d:
        root = export(repo, ref, pathlib.Path(d) / "t")
        have = (root / path).read_bytes() if (root / path).is_file() else None
        read = reader_of_root(root)
        pr = port_ref_of(repo, root, t, ref)
        rows_f = rows_tree(repo, pr, read, t, chain(root, t)).get(path) if pr else None
        pv, mb = parent_base(repo, root, t, ref)
        par = blob_at(repo, mb, path) if mb else None
        if par is not None and pv:
            text = apply_rules(par.decode("utf-8", "surrogateescape"), rules_of(own_table(read, t, pv)))
            if cutout_crossing(t, cutout_below(info(root, t))):
                text = cutout_translate(par.decode("utf-8", "surrogateescape"), text)
            strip = info(root, t).get("strip_onlyin") == "true"
            par = (strip_onlyin_text(text) if strip else text).encode("utf-8", "surrogateescape")
        return (f"{path} at {t}: vs the rows' file {first_difference(have, rows_f)}; vs the parent's through the rows "
                f"{first_difference(have, par)}")


def parent_base(repo, root, t, ref):
    """(parent version or None, commit of the parent branch this branch was last merged with) -- the merge-base of
    `ref` and the parent's branch tip, or ref's first parent when the parent's branch is not in this clone."""
    p = info(root, t)
    parent = p.get("parent") or ""
    tip = fresh_branch(repo, parent) if parent else None      # a local parent left behind by a fetch is stale
    mb = git(repo, "merge-base", ref, tip).stdout.strip() if tip else ""
    if not mb:
        mb = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^1").stdout.strip()
    pv = p.get("parent_minecraft_version") if parent != p.get("port_branch") else None
    return pv, mb or None


def helper_map(text):
    out = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and not line.startswith("#"):
            out[parts[0]] = parts[1]
    return out


def helper_blobs(root, t):
    """{path: blob} of .port/<t>/shared-helpers.txt: the shared-library helpers this version carries, as installed."""
    return helper_map(read_file(rec_dir(root, t) / "shared-helpers.txt"))


def review_items(repo, root, t, ref, work, files=None, mechanical=None, sv=None):
    """[(kind, file)] a fresh reviewer must give a verdict on for version t: every STUBS.json entry; every file that
    differs from the parent branch at their merge-base (`git diff <parent>..<branch>`) as a `changed` row -- resources
    as one `resources` row per group (its first three directories, with the group's digest) -- except the files the
    rows alone made (mechanical), build settings the tool derived (derived_ok), a .java file added at this version (a
    helper: no counterpart to read it against), a shared-library helper as installed (shared-helpers.txt), deletions,
    the records under .port/ and documents; plus .port/<t>/renames.tsv as one `renames` row (its digest).
    sv: a single-version fork's review base (a commit, sv_base()): every file that differs from it, added .java files
    included (no rows, no parent, no port branch there to explain a difference away)."""
    f_ = fp()
    files = files if files is not None else root_files(repo, root, work)
    blobs = hash_blobs(files)
    pv, mb = (None, sv) if sv else parent_base(repo, root, t, ref)
    base = tree_entries(repo, mb) if mb else {}
    base_data = None
    props = info(root, t)
    helpers = helper_blobs(root, t)
    mech = mechanical if mechanical is not None else mechanical_files(repo, root, t, ref, files)
    own, strip = None, props.get("strip_onlyin") == "true"
    pr = port_ref_of(repo, root, t, ref)
    authors = set(tree_entries(repo, pr, "src")) if pr else set()
    items = set()
    groups = {}
    gone_ok = None
    for p in sorted(set(blobs) | set(base)):
        if p.startswith(REC + "/") or GATES_DOC.match(p):
            continue
        if p not in blobs:
            # a file the parent has and this version does not: a `deleted` row, unless drops.txt or the version's
            # mixin_remove. key accounts for it (review finding M1: the layer never let a target lose a file silently)
            if gone_ok is None:
                gone_ok = accounted_deletions(root, t, files, props)
            if p not in gone_ok:
                items.add(("deleted", p))
            continue
        if p in base and base[p][1] == blobs[p]:
            continue
        if not sv and p.endswith(".java") and p not in authors:
            continue        # a class the authors do not have (a helper, an overlay-only file): no counterpart to read
        if helpers.get(p) == blobs[p] or p in mech:
            continue
        if p in base:
            if base_data is None:
                base_data = {}
            if p not in base_data:
                base_data[p] = cat_blobs(repo, [base[p][1]])[base[p][1]]
            if derived_ok(p, base_data[p], files[p], props):
                continue
            if not sv and re.match(r"^src/[^/]+/java/.+\.java$", p):
                # the parent's file through the rows this version adds (and @OnlyIn stripped from 1.21.6): an inherited
                # overlay the version's rows renamed, never a change of its own -- the layer asked no row for it either
                if own is None:
                    own = rules_of(own_table(reader_of_root(root), t, pv))
                text = apply_rules(base_data[p].decode("utf-8", "surrogateescape"), own)
                if cutout_crossing(t, cutout_below(props)):
                    text = cutout_translate(base_data[p].decode("utf-8", "surrogateescape"), text)
                if (strip_onlyin_text(text) if strip else text).encode("utf-8", "surrogateescape") == files[p]:
                    continue
        m = re.match(r"^(src/[^/]+)/resources/(.+)$", p)
        if m:
            groups.setdefault(m.group(1), []).append(("resources/" + m.group(2), blobs[p]))
        else:
            items.add(("changed", p))
    for prefix, entries in groups.items():
        items |= f_.review_file_items(prefix, entries)
    rn = f"{REC}/{t}/renames.tsv"
    if rn in blobs:
        items |= f_.review_file_items(f"{REC}/{t}", [("renames.tsv", blobs[rn])])
    try:
        stubs = json.loads(files.get(f"{REC}/{t}/STUBS.json", b"[]").decode("utf-8") or "[]")
    except ValueError:
        stubs = []
    items |= {("stub", e["file"]) for e in stubs if isinstance(e, dict) and e.get("file")}
    return sorted(items)


def accounted_deletions(root, t, files, props):
    """The paths version t may lack although its parent has them, each with its reason on record: the chain's
    drops.txt (src/main/java/<rel>), and each class a `mixin_remove.<config>` key takes off (its package from the
    config, any source set)."""
    out = {f"src/main/java/{rel}" for rel in drops_of(reader_of_root(root), chain(root, t))}
    for k, v in props.items():
        if not k.startswith("mixin_remove."):
            continue
        cfg = k[len("mixin_remove."):]
        pkgs = set()
        for p, data in files.items():
            if p.startswith("src/") and p.endswith("/" + cfg):
                try:
                    pkgs.add(json.loads(data.decode("utf-8-sig")).get("package") or "")
                except (ValueError, AttributeError):
                    pass
        for _array, c in mixin_spec(v):
            for pkg in pkgs - {""}:
                rel = pkg.replace(".", "/") + "/" + c.replace(".", "/") + ".java"
                out |= {f"src/{d.split('/')[1]}/java/{rel}" for d in files if d.startswith("src/") and d.count("/") > 1}
    return out


def port_ref_of(repo, root, t, ref):
    """The port branch commit this version branch carries (the merge-base of `ref` and the port branch). None for a
    single-version tree (no .port/<t>/branch.properties): it is its own port branch, with nothing below it."""
    if not (rec_dir(root, t) / BRANCH_PROPS).is_file():
        return None
    pb = info(root, t).get("port_branch") or branch_name(info(root, t).get("base_minecraft_version", "1.21.1"))
    tip = resolve_branch(repo, pb)
    if not tip:
        return None
    return git(repo, "merge-base", ref, tip).stdout.strip() or None


def mechanical_files(repo, root, t, ref, files):
    """The .java files of the tree the rows alone made: equal to rows_tree() over the port branch commit it carries."""
    pr = port_ref_of(repo, root, t, ref)
    if not pr:
        return set()
    rt = rows_tree(repo, pr, reader_of_root(root), t, chain(root, t))
    return {p for p, data in rt.items() if files.get(p) == data}


REVIEW_HEAD = ("# Review: Minecraft {t} (version branch {b})\n\n"
               "An independent review by a FRESH agent that was given only this version's changes: every file that differs\n"
               "from the parent branch ({p}) at their merge-base (`git diff <merge-base>..{b}`), read against the parent's\n"
               "file, its STUBS.json and .port/{t}/renames.tsv. One row per STUBS.json entry, per `changed` file, per\n"
               "resource group (`resources`: a directory with the digest of its changed files -- an edit makes it a new\n"
               "row) and for renames.tsv (`renames`, with its digest); the files the rename rows alone made, the build\n"
               "settings tools/fork-branches.py derives and added helper classes need no row; a file deleted here is a `deleted`\n"
               "row unless drops.txt or a mixin_remove key accounts for it. Verdict `ok` (the change keeps\n"
               "the behaviour, or the difference is right and the note says why) or `not-ok`. A hook item of the behaviour\n"
               "inventory is accounted for only by a row whose note names its id, or by an `item` row for the id; a\n"
               "reviewer may add `missing` (a file that should exist) and `shared` (a shared helper) rows. `reviewer` names\n"
               "the reviewing agent, distinct from the fixer; `commit` is the commit reviewed (`git rev-parse --short HEAD`).\n"
               "tools/fork-port.py adds a `?` row for every item it finds unreviewed; it never changes a verdict.\n\n"
               "- reviewer: ?\n- date: ?\n- commit: ?\n\n| kind | file | verdict | note |\n|---|---|---|---|\n")


SV_REVIEW_HEAD = ("# Review: Minecraft {t} (single-version fork, branch {b})\n\n"
                  "An independent review by a FRESH agent that was given only this change: every file that differs from\n"
                  "the review base (`base`, the commit the change started from: `git diff {base}..HEAD`), read against the\n"
                  "base's file, with STUBS.json when the fork has one. One row per STUBS.json entry, per `changed` file\n"
                  "(an added file too), per resource group (`resources`: a directory with the digest of its changed files) and\n"
                  "per `deleted` file; the records under .port/ and documents need none. Verdict `ok` (the change keeps the\n"
                  "behaviour, or the difference is right and the note says why) or `not-ok`. A hook item of the base's\n"
                  "behaviour inventory that is gone is accounted for only by a row whose note names its id, or by an `item`\n"
                  "row for the id. `reviewer` names the reviewing agent, distinct from the fixer; `commit` is the commit\n"
                  "reviewed (`git rev-parse --short HEAD`). tools/fork-branches.py check-done adds a `?` row for every item\n"
                  "it finds unreviewed and starts this file afresh for a new base; it never changes a verdict.\n\n"
                  "- base: {base}\n- reviewer: ?\n- date: ?\n- commit: ?\n\n| kind | file | verdict | note |\n|---|---|---|---|\n")
SV_BASE = re.compile(r"(?m)^\s*-\s*base\s*:\s*`?([0-9a-f]{7,40})`?\s*$")


def sv_version(repo, root):
    """The Minecraft version of a SINGLE-VERSION fork's tree at `root` (gradle.properties' minecraft_version, with no
    .port/<it>/branch.properties there and no version branch in the clone: tools/fork-kind.py's rule), else None."""
    mc = parse_props(read_file(pathlib.Path(root) / "gradle.properties")).get("minecraft_version")
    return mc if mc and not (rec_dir(root, mc) / BRANCH_PROPS).is_file() and not version_branches(repo) else None


def sv_base(root, t):
    """The review base REVIEW.md records on a single-version fork (`- base: <sha>`), else None."""
    m = SV_BASE.search(read_file(rec_dir(root, t) / "REVIEW.md"))
    return m.group(1) if m else None


def review_skeleton(repo, root, t, ref, work, unaccounted=(), sv=None):
    """REVIEW.md with a `?` row for every item that has none (the header when new) and an `item` row for each
    unaccounted inventory id. Never changes a verdict. sv: a single-version fork's review base -- a REVIEW.md
    recorded for another base is a review of another change, and starts afresh. -> rows added."""
    f_ = fp()
    items = review_items(repo, root, t, ref, work, sv=sv)
    f = rec_dir(root, t) / "REVIEW.md"
    p = info(root, t)
    text = fresh = read_file(f)
    if sv and sv_base(root, t) != sv:
        text = SV_REVIEW_HEAD.format(t=t, b=git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or "?", base=sv)
    text = text or REVIEW_HEAD.format(t=t, b=p.get("branch", branch_name(t)), p=p.get("parent", "?"))
    _fields, rows = f_.parse_review(text)
    add = [(k, x) for k, x in items if (k, x) not in rows] + [("item", i) for i in sorted(unaccounted) if ("item", i) not in rows]
    if add or not f.is_file() or text != fresh:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text.rstrip("\n") + "\n" + "".join(f"| {k} | {x.replace('|', chr(92) + '|')} | ? | ? |\n" for k, x in add),
                     encoding="utf-8")
    return len(add)


def review_problems(repo, root, t, ref, work, files, items):
    f_ = fp()
    f = rec_dir(root, t) / "REVIEW.md"
    if not f.is_file():
        return [f"no REVIEW.md: {len(items)} item(s) need an independent reviewer's verdict (.port/{t}/REVIEW.md)"]
    fields, rows = f_.parse_review(read_file(f))
    if any(v[0] == "not-ok" for v in rows.values()):
        rows = accept_ledgered(rows, ledgered_minor(repo, t, root))
    out = [f"REVIEW.md has no {k}" for k in f_.REVIEW_FIELDS if fields.get(k, "?") in ("", "?")]
    if fields.get("date", "?") not in ("", "?") and not re.match(r"^\d{4}-\d\d-\d\d\b", fields["date"]):
        out.append(f"REVIEW.md date {fields['date']!r} is not YYYY-MM-DD")
    c = fields.get("commit", "?")
    if c not in ("", "?"):
        good, why = commit_current(repo, root, t, c, ref, work, "review", files, items)
        if not good:
            out.append(f"REVIEW.md {why}: re-review and name the new commit")
    for kind, file in items:
        v = rows.get((kind, file))
        if not v or v[0] not in f_.VERDICTS:
            out.append(f"no verdict: {kind} {file}")
        elif v[0] != "ok":
            out.append(f"reviewer says not-ok: {kind} {file} -- {v[1][:200]}")
        elif not v[1] or v[1] == "?":
            out.append(f"a verdict without a note: {kind} {file}")
    out += f_.extra_row_problems(rows, items)
    return out


def ledgered_minor(repo, t, root=None):
    """{issue id: its files} of the known-issues ledger's S3/S4 issues open at version t -- the head branch's ledger on
    a version-branch fork, the tree's own on a single-version one. A REVIEW.md not-ok row whose note names such an
    issue, on one of its files, is a ledgered finding: keep-current's rule ("an S3/S4 row is ledgered and does not
    block"), so it does not keep t from being done. {} when no ledger can be read."""
    ki = load("ki_fb", "known-issues.py")
    own = pathlib.Path(root) / ".port/KNOWN-ISSUES.json" if root is not None else None
    try:
        if own is not None and own.is_file():
            led = ki.read_ledger(path=own)
        else:
            ref = fresh_branch(repo, head_branch(repo))
            led = ki.read_ledger(repo=repo, ref=ref) if ref else {"issues": []}
    except Exception:                       # noqa: BLE001 -- an unreadable ledger excuses nothing
        return {}
    return {i["id"]: set(i.get("files") or []) for i in led.get("issues", [])
            if i.get("severity") in ("S3", "S4") and (i.get("status") or {}).get(t) == "open"}


def accept_ledgered(rows, minor):
    """REVIEW.md's rows with each not-ok row whose note names an S3/S4 issue open at the version (ledgered_minor) that
    lists that file read as accepted: a ledgered finding, not a reason the version is not done."""
    out = dict(rows)
    for (kind, file), (verdict, note) in rows.items():
        if verdict == "not-ok" and any(file in fs and re.search(rf"(?<![\w-]){re.escape(i)}(?!\d)", note)
                                       for i, fs in minor.items()):
            out[(kind, file)] = ("ok", f"ledgered: {note}")
    return out


# ci-gates.py's rows for the fork's own Gate C (.port/<mc>/gate-c.json, issue #308): PASS where it ran (the full
# environment, or Port CI's gate-c job: gates-gate-c.md), `full only` on the minimal one, which runs no client, and
# `own job` on a full leg whose workflow runs it in that job -- those two stand for a green Gate C only beside a
# summary of the same release whose fork's own Gate C is PASS (release_gate_record's fork_c)
FORK_GATEC_PASS = re.compile(r"^\|\s*Gate C -- fork's own \(.*\|\s*PASS\s*\|")
FORK_GATEC_FULL_ONLY = re.compile(r"^\|\s*Gate C -- fork's own \(.*\|\s*(?:full only|own job)\s*\|")


def gate_text_problems(text, t, what="GATES.md", tag_version=False, fork_c=False):
    """(commit, problems) of one gate summary -- the committed GATES.md, or a gates-<env>.md a Port CI pre-release
    carries (the same ci-gates.py summary): green Gate C for Minecraft t at a named commit. tag_version: the summary is
    a release asset whose tag already names Minecraft t (-mc<t>), so a header without `for Minecraft` (CI on a version
    branch writes none) is t's; one naming another version is still refused. fork_c: another summary of the same
    release has the fork's own Gate C PASS, so this one's `full only` row (the minimal environment's) is its Gate C."""
    if not text:
        return None, [f"no green Gate C recorded in {what}"]
    head = text.splitlines()[0]
    m = re.search(r"at `([^`]+)`", head)
    mm = re.search(r"for Minecraft (\S+)", head)
    if not m:
        return None, [f"{what} names no commit it tested"]
    if "uncommitted" in m.group(1):
        return None, [f"{what} certifies an edited tree ({m.group(1)[:120]}), not a commit: commit, then re-run the full gates"]
    if (not mm and not tag_version) or (mm and mm.group(1) != t):
        return None, [f"{what} is for Minecraft {mm.group(1) if mm else '?'}, not {t}"]
    rows = [ln for ln in text.splitlines() if ln.startswith("|")]
    if any(re.search(r"\|\s*FAIL\s*\|", ln) for ln in rows):
        return None, [f"{what} has a FAIL row"]
    if not any("Gate C" in ln and re.search(r"\|\s*PASS\s*\|", ln) for ln in rows) and \
            not (fork_c and any(FORK_GATEC_FULL_ONLY.search(ln) for ln in rows)):
        return None, [f"no green Gate C recorded in {what} (A/B green is not done)"]
    return m.group(1).split()[0], []


def mod_tag(name, tag):
    """Is `tag` one of mod `name`'s releases: `<name>-<digit>...` (tools/port-publish.py mod_tag, the same rule)?"""
    return re.match(re.escape(name) + r"-[0-9]", tag or "") is not None


GATE_ASSET = re.compile(r"gates-[\w.+-]+\.md")
RELEASES = {}            # slug -> the release list, read once per process (release_gate_record)


def gh_read(url, accept="application/vnd.github+json"):
    """GET url (api.github.com or a release download), with GITHUB_TOKEN / GH_TOKEN when set. -> bytes; raises OSError."""
    import urllib.request
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "mmvu-fork-branches"})
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok and url.startswith("https://api.github.com/"):
        req.add_unredirected_header("Authorization", f"Bearer {tok}")   # never sent on to a signed asset redirect
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def release_gate_record(repo, root, t, ref, work, files, read=None, mod=None, release=None):
    """The gate record of a Port CI pre-release: the newest release of this fork for Minecraft t that carries gate
    summaries (gates-<env>.md assets, attached by the release job from the run that built its jars), every one green
    with Gate C, for a commit this branch carries with nothing jar-relevant changed since. The release is built from
    the commit the gates certified, so no commit records it in the branch (no second commit after a PR's merge).
    mod: one mod of several -- only its own releases, `<mod>-<digit>...` (Port CI's per-mod tags; tools/port-publish.py
    mod_tag's rule, never a bare prefix: mod `a` must not take mod `a-b`'s release).
    release: (slug, tag) -- the release a caller asked about (layer-deps.py's library-first check of --port-release
    owner/repo@TAG): read from that repository, and when no release stands, the reason is TAG's own (what TAG's gate
    record lacks), never the last, oldest release the search happened to read (issue #305).
    -> (commit, where) or (None, why)."""
    read = read or gh_read
    want = release[1] if release else None
    slug = (release[0] if release else None) or origin_slug(repo)
    if not slug:
        return None, "no GitHub origin to read releases from"
    try:
        rels = RELEASES.get(slug)           # one read: another thread may empty the cache in between (round.py)
        if rels is None:
            rels = json.loads(read(f"https://api.github.com/repos/{slug}/releases?per_page=50").decode("utf-8"))
            RELEASES[slug] = rels
    except (OSError, ValueError) as e:
        return None, f"the releases of {slug} could not be read ({str(e)[:120]})"
    rx = re.compile(rf"-mc{re.escape(t)}(?:-r\d+)?$")
    rels = sorted((r for r in rels if rx.search(r.get("tag_name") or "") and (not mod or mod_tag(mod, r.get("tag_name")))),
                  key=lambda r: r.get("published_at") or r.get("created_at") or "", reverse=True)
    why = f"no {mod + ' ' if mod else ''}release of {slug} for {t} carries gate summaries"
    whys = {}                               # tag -> why that release's gate record does not stand
    for r in rels:
        assets = [a for a in r.get("assets") or [] if GATE_ASSET.fullmatch(a.get("name") or "")]
        if not assets:
            whys[r.get("tag_name")] = (f"release {r.get('tag_name')} carries no gate summaries (no gates-<env>.md "
                                       "asset: no gate record)")
            continue
        commits, bad, texts = set(), None, []
        for a in sorted(assets, key=lambda a: a["name"]):
            try:
                # the API asset URL carries the token (a private fork's release too); the download link if that fails
                try:
                    raw = read(a["url"], "application/octet-stream") if a.get("url") else None
                except OSError:
                    raw = None
                texts.append((a["name"], (raw if raw is not None else read(a["browser_download_url"],
                                                                           "application/octet-stream")).decode("utf-8", "replace")))
            except OSError as e:
                bad = f"{r['tag_name']}: {a['name']} could not be read ({str(e)[:80]})"
                break
        fork_c = any(FORK_GATEC_PASS.search(ln) for _n, text in texts for ln in text.splitlines())
        for name, text in ([] if bad else texts):
            c, probs = gate_text_problems(text, t, f"{r['tag_name']}'s {name}", tag_version=True, fork_c=fork_c)
            if probs:
                bad = probs[0]
                break
            commits.add(c)
        if bad or len(commits) != 1:
            why = whys[r["tag_name"]] = bad or f"{r['tag_name']}'s gate summaries name different commits"
            continue
        c = commits.pop()
        good, w = commit_current(repo, root, t, c, ref, work, "gates", files)
        if good:
            return c, f"release {r['tag_name']} ({len(assets)} gate summaries)"
        why = whys[r["tag_name"]] = f"release {r['tag_name']}'s gate record {w}"
    if want:
        return None, whys.get(want) or f"{slug} has no {mod + ' ' if mod else ''}release {want} for Minecraft {t}"
    return None, why


def gate_record(repo, root, t, ref, work, files, release=None):
    """(commit, problems): the Gate C record version t's done check accepts -- .port/<t>/GATES.md certifying a commit
    this branch carries with nothing jar-relevant changed since (a local full run), else a Port CI pre-release's gate
    summaries for such a commit (release_gate_record). A red local run (GATES-RED.md) counts against both.
    A version branch of a repository of SEVERAL MODS (mod_records): every mod's own record, .port/<t>/<mod>/GATES.md
    (or that mod's `<mod>-*-mc<t>` pre-release); a mod with none, or a red one, fails the version."""
    per = mod_records(root, t)
    if per:
        commits, probs = [], []
        for m, d in per:
            c, p = one_gate_record(repo, root, t, ref, work, files, d, f"{m}/", m, release)
            commits.append(c)
            probs += [f"mod {m}: {x}" for x in p]
        return (None if probs else commits[0]), probs
    return one_gate_record(repo, root, t, ref, work, files, rec_dir(root, t), release=release)


def one_gate_record(repo, root, t, ref, work, files, d, label="", mod=None, release=None):
    """gate_record for the records in `d` (label: how the problems name them; mod: only that mod's releases count)."""
    if (d / "GATES-RED.md").is_file():
        return None, [f"the last full gate run was red ({label}GATES-RED.md); {label}GATES.md's older green record does not "
                      "count until a full run is green again"]
    c, probs = gate_text_problems(read_file(d / "GATES.md"), t, f"{label}GATES.md")
    if not probs:
        good, why = commit_current(repo, root, t, c, ref, work, "gates", files)
        if good:
            return c, []
        probs = [f"{label}GATES.md {why}"]
    rc, where = release_gate_record(repo, root, t, ref, work, files, mod=mod, release=release)
    if rc:
        return rc, []
    return None, [f"{probs[0]}; and no release record either: {where}"]


def gates_problems(repo, root, t, ref, work, files, release=None):
    """[] when version t has a green Gate C record at a commit this branch carries with nothing jar-relevant changed
    since: .port/<t>/GATES.md, or the gate summaries of the Port CI pre-release built from it (gate_record; release:
    release_gate_record's)."""
    return gate_record(repo, root, t, ref, work, files, release)[1]


def remerge_problems(repo, root, t, work, files=None):
    out = []
    if work:
        u = git(root, "ls-files", "-u")
        if u.stdout.strip():
            out.append("an unresolved merge in the checkout (git ls-files -u lists conflicted files): resolve or abort it")
        if git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0:
            out.append("a merge is in progress (MERGE_HEAD): finish or abort it")
    out += remerge_open(root, t, files if files is not None else root_files(repo, root, work))
    return out


def remerge_open(root, t, files):
    """The open entries of .port/<t>/REMERGE.json: a file the authors changed that this version could not take by
    itself (the cascade, or the layer's re-merge before the migration), still with the bytes it had then -- judged on
    the blob form ({path: bytes}), so a CRLF checkout reads as git stores it. -> one reason each."""
    f = rec_dir(root, t) / "REMERGE.json"
    if not f.is_file():
        return []
    rel = f"{REC}/{t}/REMERGE.json"
    try:
        conflicts = jload(f.read_bytes()).get("conflicts", [])
        assert isinstance(conflicts, list)
    except (ValueError, AttributeError, AssertionError):
        return [f"{rel} is not readable: cannot tell which files the authors' change did not merge into"]
    out = []
    dropped = dropped_deps(read_file(rec_dir(root, t) / "DEPS.md"))
    rules, strip = version_rules(reader_of_root(root), t)
    for c in conflicts:
        path = str((c or {}).get("overlay", ""))
        if not path:
            continue
        st = entry_status(c, files.get(path), rules, strip, dropped)
        if st == "open":      # taken: the change is in the file; deferred: kept while its integration is dropped here
            out.append(f"the authors' change did not merge into {path} ({c.get('reason') or 'conflict'}, "
                       f"{c.get('since') or '?'}; {rel}): apply it through this version's rows (the diff is in {rel}; "
                       f"it counts as taken once its added lines are in the file) and re-review the file, or clear it "
                       f"explicitly (cascade --apply-decisions, or remove the entry)")
    return out


def inventory_problems(repo, root, t, ref, work, files, write, mechanical, sv=None):
    """The behaviour inventory on version t (tools/layer-inventory.py account_branch): [] when every base item is
    accounted for AND the committed INVENTORY-CHECK.json says exactly what a fresh check says (issue #133, gap 1: the
    release-side check reads the committed file). write: rewrite the file (a run that holds the checkout). sv: a
    single-version fork's review base, whose inventory is the base (no port branch below it)."""
    li = _mod("layer_inventory_fb", "layer-inventory.py")
    inv = li.inventory_of_commit(repo, sv) if sv else None
    code, rep, lines = li.check_branch(repo, root, t, mechanical=mechanical, files=files, ref=ref, inv=inv)   # the branch judged, not HEAD
    if rep is None:
        return [ln.replace("layer-inventory: ", "behaviour inventory: ") for ln in lines] if code else []
    want = li.check_text(rep)
    p = rec_dir(root, t) / li.CHECK_FILE
    if write and read_file(p) != want:
        p.write_text(want, encoding="utf-8")
    out = [f"behaviour inventory: unaccounted {r['id']} ({r['detail']})" for r in rep["items"] if r["status"] == "unaccounted"]
    committed = git(repo, "show", f"{ref}:{REC}/{t}/{li.CHECK_FILE}")
    if not out and (committed.returncode != 0 or committed.stdout != want):
        state = "is missing" if committed.returncode else "differs from a fresh check"
        if work and read_file(p) == want:
            # the work tree already holds the fresh account (this run rewrote it, or an earlier one did): the only step
            # left is the commit -- telling a person to re-run fork-port here sent them round in a loop (gap 4 after #147)
            out.append(f"behaviour inventory: the committed .port/{t}/{li.CHECK_FILE} {state}; the work tree's copy is "
                       "the fresh account -- a release reads the committed one: commit "
                       f".port/{t}/{li.CHECK_FILE} (no re-run needed)")
        else:
            out.append(f"behaviour inventory: the committed .port/{t}/{li.CHECK_FILE} {state}"
                       + (" -- a release reads the committed one: run tools/fork-branches.py check-done on the checkout "
                          "(it rewrites it) and commit it" if sv else
                          " -- a release reads the committed one: run tools/fork-port.py on the branch (it rewrites it) and commit it"))
    return out


def target_done(repo, t, root=None, ref=None, write=False, _seen=None, base=None, gates=True, release=None):
    """[] when version t is DONE (the list in this file's header); else every reason it is not. root: the tree to
    judge (default: the checkout when it is on t's branch, else an export of the branch); ref: its commit. A
    SINGLE-VERSION fork's tree at Minecraft t (sv_version) is judged by the same list (#161 U5, C2) -- its records in
    .port/<t>/ too -- against its review base (base, else the one REVIEW.md records) instead of a parent branch: the
    list's version-branch items (rows, the parent, the library's dependents' record) do not apply there.
    release: (slug, tag) when the tree is that release's (layer-deps.py library_done): its gate record is read from
    slug's releases and a refusal names tag (release_gate_record)."""
    repo = pathlib.Path(repo).resolve()
    tmp = None
    try:
        if root is None and sv_version(repo, repo) == t:
            return sv_done(repo, t, repo, ref or "HEAD", write, base, gates, release)
        if root is not None and sv_version(repo, root) == t:
            return sv_done(repo, t, pathlib.Path(root), ref or "HEAD", False, base, gates, release)
        if root is None:
            if checkout_version(repo) == t:
                root, ref = repo, ref or "HEAD"
            else:
                c = resolve_branch(repo, branch_name(t))
                if not c:
                    return [f"no branch {branch_name(t)} in this clone"]
                tmp = tempfile.TemporaryDirectory()
                root, ref = export(repo, c, pathlib.Path(tmp.name) / "tree"), c
                write = False
        root = pathlib.Path(root)
        work = root.resolve() == repo and (root / ".git").exists()
        ref = git(repo, "rev-parse", ref or "HEAD").stdout.strip()
        if not (rec_dir(root, t) / BRANCH_PROPS).is_file():
            return [f"{root} is not version branch {t} (no .port/{t}/{BRANCH_PROPS})"]
        files = root_files(repo, root, work)
        mech = mechanical_files(repo, root, t, ref, files)
        out = gates_problems(repo, root, t, ref, work, files, release) if gates else []
        n_open = len(fp().unreviewed_stubs(rec_dir(root, t)))
        if n_open:
            out.append(f"{n_open} unreviewed stub signal(s) in STUBS.json")
        items = review_items(repo, root, t, ref, work, files, mech)
        out += review_problems(repo, root, t, ref, work, files, items)
        out += remerge_problems(repo, root, t, work, files)
        if not (rec_dir(root, t) / "TEST-ITEMS.md").is_file():
            out.append(f"manual-test items not generated (TEST-ITEMS.md): python3 tools/fork-port.py --repo {repo} "
                       f"--target {t} --write-test-items")
        rv = read_file(rec_dir(root, t) / "REVIEW.md")
        out += fp().drop_reported_items(inventory_problems(repo, root, t, ref, work, files, write, mech),
                                        fp().not_ok_items(rv) if rv else {})
        deps = read_file(rec_dir(root, t) / "DEPS.md")
        if fp().UNDONE_LIBRARY_MARK in deps:
            out.append("built against a library version that is not done (--allow-undone-library, DEPS.md \"Development "
                       "only\"): re-resolve with --port-release once the library's version is done")
        if LIBRARY_PRERELEASE_MARK in deps or any(k.startswith("port_jar_prerelease.") for k in info(root, t)):
            out.append("built against a library pre-release whose version is not done (DEPS.md \"Library pre-release\"): "
                       "fine for this version's pre-release; done, a full Release and promotion wait until the library's "
                       "version is done -- then re-resolve with --port-release")
        p = info(root, t)
        dev = sorted(k[len(DEV_JAR_MARK):] for k in p if k.startswith(DEV_JAR_MARK))
        if dev:
            out.append(f"built against a library jar copied from a checkout ({', '.join(dev)}; --port-checkout is development "
                       "only): re-resolve with --port-release owner/repo@TAG")
        allowed = p.get("allowed_undone_parent", "")
        if allowed:
            pv = allowed.split()[0]
            seen = (_seen or set()) | {t}
            if pv not in seen and resolve_branch(repo, branch_name(pv)) and target_done(repo, pv, _seen=seen):
                out.append(f"its parent {pv} is still not done (added with --allow-undone-parent: {allowed})")
        if p.get("library") == "true":
            tested, stale = library_status(repo, root, t, ref, work, files)
            if not tested:
                out.append((f"library: the dependents' record is for {stale}, the branch is at {ref[:12]} with "
                            "jar-relevant changes since -- it counts for that commit's jar, not this one: release this "
                            "commit and record a dependent's Gate C against it" if stale else LIBRARY_PENDING)
                           + f" ({'' if stale else 'record one: '}python3 tools/fork-branches.py library-record --repo {repo} "
                             f"--target {t} --dependent DIR)")
        return out
    finally:
        if tmp is not None:
            tmp.cleanup()


SV_NO_BASE = "no review base: run tools/fork-branches.py check-done --base <the commit the change started from>"


def sv_done(repo, t, root, ref, write, base=None, gates=True, release=None):
    """target_done() for a single-version fork's tree: GATES.md certifying it, STUBS.json reviewed, REVIEW.md's rubric
    over every file changed since the review base, no merge left open, TEST-ITEMS.md, the base's behaviour inventory
    accounted for (INVENTORY-CHECK.json committed as a fresh check), and no pin to a library pre-release that is not
    done (DEPS.md's mark). -> [] or the reasons."""
    work = root.resolve() == repo and (root / ".git").exists()
    ref = git(repo, "rev-parse", ref).stdout.strip()
    base = base or sv_base(root, t)
    files = root_files(repo, root, work)
    out = gates_problems(repo, root, t, ref, work, files, release) if gates else []
    n_open = len(fp().unreviewed_stubs(rec_dir(root, t)))
    if n_open:
        out.append(f"{n_open} unreviewed stub signal(s) in STUBS.json")
    if not base or git(repo, "cat-file", "-e", f"{base}^{{commit}}").returncode:
        return out + [SV_NO_BASE if not base else f"the review base {base} is not a commit in this clone"]
    items = review_items(repo, root, t, ref, work, files, set(), sv=base)
    out += review_problems(repo, root, t, ref, work, files, items)
    out += remerge_problems(repo, root, t, work, files)
    if not (rec_dir(root, t) / "TEST-ITEMS.md").is_file():
        out.append(f"manual-test items not generated (TEST-ITEMS.md): python3 tools/fork-branches.py check-done --repo "
                   f"{repo} --target {t}")
    rv = read_file(rec_dir(root, t) / "REVIEW.md")
    out += fp().drop_reported_items(inventory_problems(repo, root, t, ref, work, files, write, set(), sv=base),
                                    fp().not_ok_items(rv) if rv else {})
    if LIBRARY_PRERELEASE_MARK in read_file(rec_dir(root, t) / "DEPS.md"):
        out.append(SV_PRERELEASE)
    return out


SV_PRERELEASE = ("built against a library pre-release whose version is not done (DEPS.md \"Library pre-release\"): fine "
                 "for this fork's pre-release; done, a full Release and promotion wait until the library's version is "
                 "done -- then re-pin to its done release and drop the mark")


def unaccounted_ids(why):
    """The behaviour-inventory ids a done list names unaccounted (inventory_problems' line: `unaccounted <id>
    (<detail>)`): an id may hold a space (an event item's key, `@SubscribeEvent <type>`), never ` (`."""
    return [m.group(1) for w in why for m in [re.match(r"behaviour inventory: unaccounted (.+?) \(", w)] if m]


def check_done(repo, t, who="fork-branches", say=print, base=None):
    """`check-done` (and fork-port.py --check-done on a version branch): the done list, and -- on the checkout of t's own
    branch -- a `?` row in REVIEW.md for every item without one and an `item` row for each unaccounted inventory id, for
    the fresh reviewer to fill (never a verdict). Off the branch it reads the branch's commit and writes nothing.
    -> 0 done, 18 not done."""
    repo = pathlib.Path(repo).resolve()
    if sv_version(repo, repo) == t:
        return sv_check_done(repo, t, who, say, base)
    if base:
        say(f"{who} {t}: --base is for a single-version fork's checkout at Minecraft {t}; this is not one")
        return 2
    why = target_done(repo, t)
    say(f"{who} {t}: " + ("done" if not why else f"NOT done ({len(why)} open):\n" + "\n".join(f"  - {w}" for w in why)))
    if checkout_version(repo) == t and (rec_dir(repo, t) / BRANCH_PROPS).is_file():
        unacc = unaccounted_ids(why)
        n = review_skeleton(repo, repo, t, "HEAD", True, unacc)
        if n:
            say(f"{who} {t}: added {n} `?` row(s) to .port/{t}/REVIEW.md for the fresh reviewer (no verdict written; "
                "commit it with the review)")
    elif why:
        say(f"{who} {t}: not on {branch_name(t)}'s checkout: nothing written (check it out for REVIEW.md's `?` rows)")
    return UNDONE_EXIT if why else 0


def sv_check_done(repo, t, who, say, base=None):
    """`check-done` on a single-version fork's checkout (#161 U5, C2): records the review base (--base, resolved to its
    commit; else the one REVIEW.md records), writes REVIEW.md's `?` rows (afresh for a new base), TEST-ITEMS.md and
    INVENTORY-CHECK.json (the records the done list reads, as fork-port.py writes them on a version branch), then the
    done list. -> 0 done, 18 not done, 2 bad input."""
    if base:
        r = git(repo, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
        if r.returncode:
            say(f"{who} {t}: --base {base} is not a commit in this clone")
            return 2
        base = r.stdout.strip()
    base, n = base or sv_base(repo, t), 0
    if base:
        rec_dir(repo, t).mkdir(parents=True, exist_ok=True)
        n = review_skeleton(repo, repo, t, "HEAD", True, sv=base)
        _n, err = write_test_items(repo, t, sv=base)
        if err:
            say(f"{who} {t}: TEST-ITEMS.md not written: {err}")
    why = target_done(repo, t, write=True, base=base)
    unacc = unaccounted_ids(why)
    if base and unacc:
        n += review_skeleton(repo, repo, t, "HEAD", True, unacc, sv=base)
    say(f"{who} {t} (single-version): " + ("done" if not why else f"NOT done ({len(why)} open):\n"
                                           + "\n".join(f"  - {w}" for w in why)))
    if base and n:
        say(f"{who} {t}: added {n} `?` row(s) to .port/{t}/REVIEW.md for the fresh reviewer (no verdict written; "
            "commit it with the review)")
    return UNDONE_EXIT if why else 0


def library_status(repo, root, t, ref, work, files):
    """(tested, stale) for library version t: tested when .port/<t>/DEPENDENTS.json names a dependent that passed Gate
    C against a jar built from a library commit this branch carries with nothing jar-relevant changed since (the same
    jar). A record counts for the commit (and tag) it names, never for a later one: when the branch moved on with
    jar-relevant changes, stale is "<tag> (<commit>)" of the last such record (for the done check to name), else "" (a
    record for a commit this branch does not carry is no record of it)."""
    try:
        deps = json.loads(read_file(rec_dir(root, t) / "DEPENDENTS.json") or "[]")
    except ValueError:
        return False, ""
    stale = ""
    for d in deps if isinstance(deps, list) else []:
        c = str((d or {}).get("library_commit", ""))
        if d.get("gate_c") != "PASS":
            continue
        if commit_current(repo, root, t, c, ref, work, "gates", files)[0]:
            return True, ""
        if COMMIT_ID.match(c) and git(repo, "merge-base", "--is-ancestor", c, ref).returncode == 0:
            stale = f"{d.get('library_tag') or 'its tag'} ({c[:12]})"      # the branch moved on from it
    return False, stale


# ---------------------------------------------------------------- commits made with git plumbing (no checkout)

AT_DEFAULT = "src/main/resources/META-INF/accesstransformer.cfg"


def commit_tree(repo, files, modes, parent, message, env_extra=None):
    """A commit of exactly `files` ({path: bytes}; modes {path: mode} for those that keep theirs) with `parent`,
    made with a scratch index (no worktree is touched). -> sha."""
    with tempfile.TemporaryDirectory() as d:
        env = dict(os.environ, GIT_INDEX_FILE=str(pathlib.Path(d) / "index"), **(env_extra or {}))
        blobs = hash_blobs(files)
        need = [p for p in files if git(repo, "cat-file", "-e", blobs[p], env=env).returncode != 0]
        for p in need:
            r = subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--stdin", "--no-filters"], input=files[p],
                               capture_output=True, env=env, check=True)
            assert r.stdout.decode().strip() == blobs[p]
        info_lines = "".join(f"{modes.get(p, '100644')} {blobs[p]}\t{p}\n" for p in sorted(files))
        r = subprocess.run(["git", "-C", str(repo), "update-index", "--add", "-z", "--index-info"],
                           input=info_lines.replace("\n", "\0").encode("utf-8", "surrogateescape"), capture_output=True,
                           env=env)
        if r.returncode:
            raise RuntimeError(f"update-index failed: {r.stderr.decode()[-300:]}")
        tree = git(repo, "write-tree", env=env, check=True).stdout.strip()
        c = git(repo, "commit-tree", tree, "-p", parent, "-m", message, env=env, check=True).stdout.strip()
        return c


TRAILER = "\n\nMade by tools/fork-branches.py (mc-mod-version-upgrade)."


# ---------------------------------------------------------------- cascade: merge a lower branch up the chain


def chain_read(read, t):
    """chain() through a reader (a tree that is not on disk)."""
    out, v = [], t
    while v and v not in out:
        out.append(v)
        p = parse_props(read(f"{REC}/{v}/{BRANCH_PROPS}"))
        v = p.get("parent_minecraft_version") if p.get("parent") != p.get("port_branch") else None
    return out


def versions_to(repo, to):
    """(port branch name, [versions oldest first]) of `to`'s chain, read from its branch tip."""
    c = resolve_branch(repo, branch_name(to))
    if not c:
        raise ValueError(f"no branch {branch_name(to)}")
    read = reader_of_ref(repo, c)
    ch = chain_read(read, to)
    if not ch or not read(f"{REC}/{to}/{BRANCH_PROPS}"):
        raise ValueError(f"{branch_name(to)} is not a version branch (no {REC}/{to}/{BRANCH_PROPS})")
    port = parse_props(read(f"{REC}/{ch[-1]}/{BRANCH_PROPS}")).get("port_branch")
    return port, ch[::-1]


def blob_at(repo, ref, path):
    r = git(repo, "show", f"{ref}:{path}", binary=True)
    return r.stdout if r.returncode == 0 else None


# generated per branch (tools/port-ci.py on that branch; the install manifest its promote job refreshes there)
BRANCH_OWNED = (".github/workflows/port-ci.yml", ".github/port-install.json")
# the known-issues ledger (tools/known-issues.py) lives on the head branch only; tools read it from there
# (`git show <head>:.port/KNOWN-ISSUES.json`), so a merge up the chain never carries a copy (issue #135, section 3)
LEDGER_PATH = re.compile(r"^\.port/(?:[^/]+/)?KNOWN-ISSUES\.json$")
# the weekly plan workflow and its config (tools/weekly-plan.py install) belong to the head branch alone, like the ledger
# and the keep-current round's saved state (tools/round.py ROUND_STATE_PATH, #357: written by its driver alone)
HEAD_ONLY = (".github/workflows/weekly-plan.yml", ".github/workflows/weekly-plan-promote.yml", ".github/weekly-plan.json",
             ".port/ROUND-STATE.json")


def branch_owned(repo, *refs):
    """The files a version branch owns (BRANCH_OWNED), and every Port CI workflow tools/fork-kind.py port_ci_workflows
    lists at any of `refs` (the version's commit, the parent merged into it): for a repository of several mods each
    mod's port-ci-<NAME>.yml, rendered per version by `ci` exactly as port-ci.yml is (issue #303) -- kept on a merge,
    never a cascade decision, re-rendered by ci --run."""
    fk = fork_kind()
    return set(BRANCH_OWNED) | {path for r in refs if r for _n, path in fk.port_ci_workflows(repo, r)}


def generated_paths(repo, ref, t, merge="own", parent_ref=None):
    """#368: the paths version t declares generated (.port/<t>/GENERATED.json, else .port/GENERATED.json: fork-port.py
    generated_spec's file) whose entry's "merge" is `merge`. "own" (the default) keeps t's own copy for the merge;
    "parent" takes the merged-in copy (a store whose ENTRIES come from the shared code and whose compiled form is the
    version's: the regenerate step then remakes it with t's build from the parent's entries, so entries the parent
    added are not lost to t's older copy). Either way the cascade then remakes them, so two versions' builds of the
    same store never conflict. t's own .port/<t>/GENERATED.json is read at `ref`; the shared one at `parent_ref` when
    given (the declaration the merge brings, which the regenerate step reads after it), else at `ref`. A missing or
    malformed file declares nothing (the regeneration step reports a malformed one)."""
    for f, at in ((f"{REC}/{t}/GENERATED.json", ref), (f"{REC}/GENERATED.json", parent_ref or ref)):
        text = blob_at(repo, at, f)
        if text is None and at != ref and f == f"{REC}/GENERATED.json":
            text = blob_at(repo, ref, f)
        if text is None:
            continue
        try:
            ents = json.loads(text).get("generated") or []
            return [p.replace("\\", "/") for e in ents if (e.get("merge") or "own") == merge
                    for p in (e.get("paths") or []) if isinstance(p, str) and p.strip()]
        except (ValueError, AttributeError):
            return []
    return []


def head_only(path):
    """A file of the head branch that no version branch carries: the known-issues ledger, the weekly plan's files."""
    return bool(LEDGER_PATH.match(path)) or path in HEAD_ONLY


UNION_FILES = (f"{REC}/DECISIONS.md", f"{REC}/AUTHORS-REVIEWS.md", f"{REC}/CHANGE-REVIEWS.md")      # append-only records: a conflict is a union
DEFAULT_BUDGET_LINES = 80
CLASS_ORDER = ("escalate", "port-change", "authors-fix", "optional-integration")


def merge_file(ours, base, theirs):
    """git merge-file on three byte strings -> (clean, merged bytes)."""
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        for n, data in (("o", ours), ("b", base), ("t", theirs)):
            (d / n).write_bytes(data)
        r = subprocess.run(["git", "merge-file", "-p", "-q", str(d / "o"), str(d / "b"), str(d / "t")], capture_output=True)
        return r.returncode == 0, r.stdout


def _side_lines(base, side):
    """(lines `side` added or rewrote against `base`, whether it only ADDED lines): difflib over the lines."""
    import difflib
    b, s = base.splitlines(), side.splitlines()
    ops = difflib.SequenceMatcher(None, b, s, autojunk=False).get_opcodes()
    return [ln for tag, _i1, _i2, j1, j2 in ops if tag != "equal" for ln in s[j1:j2]], \
        all(tag in ("equal", "insert") for tag, *_ in ops)


def _names_version(line, v):
    """Does `line` (bytes) name Minecraft version v as a whole version (1.21.8 not inside 1.21.80 or 11.21.8)?"""
    return re.search(rb"(?<![\d.])" + re.escape(v.encode()) + rb"(?![\d]|\.\d)", line) is not None


ROW_LIST_FILES = ("tools/leak-rules.txt",)    # rows of one rules list, one rule a line: a merge-up's conflict on
                                               # lines both sides only added is their union (#425 item 5)
_ROW_KEY = re.compile(rb"^\s*([^\s#=:\[][^=:]*?)\s*(?:=|:(?=\s|$))")


def _row_key(line):
    """The key a line sets (`k=v`, `k = v`, `k: v`, `k:`), or None: a row like `re:pattern` (no space after the
    colon) sets none."""
    m = _ROW_KEY.match(line)
    return m.group(1).strip() if m else None


def _row_like(line):
    """A line that is a row on its own (not blank, not indented, no header, no comment, opening no block): only such a
    line both sides added is kept once in a union."""
    k = line.rstrip(b"\r\n")
    return bool(k.strip()) and k[:1] not in (b" ", b"\t", b"#", b"[") and not k.rstrip().endswith((b":", b"{", b"[", b"("))


def resolve_side_conflict(ours, base, theirs, t, parent_version, union=False):
    """#425 item 5: a conflict of a merge-up that has one right answer. -> (how, bytes) or None. "own pin", whatever the
    file is called: every line each side changed names its own Minecraft version (t's side t, never the parent's;
    the parent's side the parent's, never t's): a per-version pin (a lock file, a pinned dependency line) made from
    the version's own branch.properties, so t keeps its own, never the parent's. "union", only for a declared row list
    (`union`: ROW_LIST_FILES): both sides only ADDED lines: git merge-file --union keeps both, and a row-like line both
    added is kept once; never when two added lines set one key (`k=`, `k:`: one would silently win). Any other
    conflict (a YAML block, a properties key both changed) stays a conflict."""
    if base is None or ours is None or theirs is None:
        return None
    o_lines, o_add = _side_lines(base, ours)
    p_lines, p_add = _side_lines(base, theirs)
    if parent_version and parent_version != t and o_lines and p_lines \
            and all(_names_version(ln, t) and not _names_version(ln, parent_version) for ln in o_lines) \
            and all(_names_version(ln, parent_version) and not _names_version(ln, t) for ln in p_lines):
        return "own pin", ours
    if not (union and o_add and p_add):
        return None
    keys = {}
    for ln in o_lines + p_lines:
        k = _row_key(ln)
        if k is not None and keys.setdefault(k, ln) != ln:
            return None                  # two alternatives for one key: a person's call
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        for n, data in (("o", ours), ("b", base), ("t", theirs)):
            (d / n).write_bytes(data)
        r = subprocess.run(["git", "merge-file", "-p", "-q", "--union", str(d / "o"), str(d / "b"), str(d / "t")],
                           capture_output=True)
    out, seen, have = [], set(), set(base.splitlines())
    for ln in r.stdout.splitlines(keepends=True):     # a row both sides added, in two places: kept once
        k = ln.rstrip(b"\r\n")
        if k in have or not _row_like(k) or k not in seen:
            out.append(ln)
        seen.add(k)
    return "union", b"".join(out)


def port_taken(read, t):
    """The port branch commit version t has fully taken (.port/<t>/branch.properties port_taken=): the next carry starts
    there, so an authors' change a run did not take is offered again. None on a branch written before the key."""
    return parse_props(read(f"{REC}/{t}/{BRANCH_PROPS}")).get("port_taken") or None


def taken_base(repo, t, head):
    """The port branch commit version t has taken, as an ancestor of `head`: its port_taken, else (a branch written
    before the key, or a port_taken the head does not contain) the merge-base of its tip and the head. None: no branch."""
    tip = resolve_branch(repo, branch_name(t))
    if not tip:
        return None
    pt = port_taken(reader_of_ref(repo, tip), t)
    if pt and git(repo, "merge-base", "--is-ancestor", pt, head).returncode == 0:
        return git(repo, "rev-parse", pt).stdout.strip() or None
    return git(repo, "merge-base", tip if not pt else pt, head).stdout.strip() or None


def authors_in(repo, ref, base, upstream):
    """The authors' code `ref` has over `base` (a commit it contains): each commit of base..ref reachable from the
    authors' branch `upstream`, and each merge in that range with a parent other than its first among them (the merge
    that brought them in). -> [{"sha", "subject", "merge"}], newest first. Deterministic: git only."""
    if not base or not upstream:
        return []
    theirs = set(git(repo, "rev-list", upstream, f"^{base}").stdout.split())
    out = []
    for ln in git(repo, "log", "--format=%H%x09%P%x09%s", ref, f"^{base}").stdout.splitlines():
        sha, parents, subject = (ln.split("\t", 2) + ["", ""])[:3]
        ps = parents.split()
        if sha in theirs:
            out.append({"sha": sha, "subject": subject, "merge": len(ps) > 1})
        elif len(ps) > 1 and any(p in theirs for p in ps[1:]):
            out.append({"sha": sha, "subject": subject, "merge": True})
    return out


def untaken_authors(repo, head, upstream, versions=None):
    """The authors' code the head already carries that a version branch has not taken (issue #135, the weekly round):
    per version, authors_in(head, its taken_base) -- so a version-branch fork whose head merged the authors' release
    earlier, with no cascade since, shows it although the head has nothing new from upstream. -> [{"sha", "subject",
    "merge", "versions": [the versions lacking it]}], newest first; [] for a fork with no version branches."""
    repo = pathlib.Path(repo)
    hc = git(repo, "rev-parse", "--verify", "--quiet", f"{head}^{{commit}}").stdout.strip()
    up = git(repo, "rev-parse", "--verify", "--quiet", f"{upstream}^{{commit}}").stdout.strip() if upstream else ""
    if not hc or not up:
        return []
    found = {}           # insertion order: the lowest version's list (newest first), then what only higher ones lack
    for t in sorted(versions if versions is not None else version_branches(repo), key=mc_key):
        for c in authors_in(repo, hc, taken_base(repo, t, hc), up):
            found.setdefault(c["sha"], dict(c, versions=[]))["versions"].append(t)
    return list(found.values())


def untaken_cmd(repo, upstream, head=None, as_json=False, say=print):
    """`untaken`: untaken_authors() of the head, printed (or JSON). Exit 0; 2 for a fork with no version branches or a
    ref this clone does not know."""
    repo = pathlib.Path(repo)
    vs = sorted(version_branches(repo), key=mc_key)
    if not vs:
        say("fork-branches: untaken: no version branches (a single-version fork): nothing to take"); return 2
    head = head or (info_ref(repo, vs[0]).get("port_branch") or "neoforge-1.21.1")
    hc = resolve_branch(repo, head) or git(repo, "rev-parse", "--verify", "--quiet", f"{head}^{{commit}}").stdout.strip()
    up = next((r for r in (f"refs/remotes/{upstream}", upstream)
               if git(repo, "rev-parse", "--verify", "--quiet", f"{r}^{{commit}}").returncode == 0), None)
    if not hc or not up:
        say(f"fork-branches: untaken: {'no ' + head if not hc else upstream + ' is not a branch this clone knows'}"); return 2
    got = untaken_authors(repo, hc, up, vs)
    if as_json:
        say(json.dumps(got, indent=1))
        return 0
    say(f"fork-branches: untaken: {len(got)} commit(s) of the authors' on {head} that a version branch has not taken"
        + (":" if got else ""))
    for c in got:
        say(f"  {c['sha'][:12]} {'(merge) ' if c['merge'] else ''}{c['subject']}  -- not in {', '.join(c['versions'])}")
    return 0


def info_ref(repo, t):
    """branch.properties of version t read from its branch tip (no checkout)."""
    tip = resolve_branch(repo, branch_name(t))
    return parse_props(reader_of_ref(repo, tip)(f"{REC}/{t}/{BRANCH_PROPS}")) if tip else {}


def upstream_of(repo, t):
    """The authors' branch version t's freeze names (`upstream=<remote>/<branch>` in its branch.properties), as a ref
    this clone resolves, or None."""
    tip = resolve_branch(repo, branch_name(t))
    up = info_ref(repo, t).get("upstream") if tip else None
    for ref in ([f"refs/remotes/{up}", up] if up else []):
        if git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode == 0:
            return ref
    return None


def remerge_entries(data):
    try:
        return [c for c in (jload(data).get("conflicts", []) if data else []) if isinstance(c, dict)]
    except (ValueError, AttributeError):
        return []


# ---- the one invariant: an authors' change counts as TAKEN at a version only when (a) the change itself is in the
# version's file (its added lines, through the version's rows, in order) or (b) an explicit clear names it
# (cascade --apply-decisions, or removing its REMERGE.json entry). Entries never close by a digest, and port_taken
# never moves past a change that is neither. Every path -- cascade, --apply, a deferred default, a conflict, a stop --
# goes through change_taken() / entry_status() / record_untaken().
TRIVIAL_LINE = re.compile(r"^[\s{}()\[\];,]*$")
TRACKED_CHANGE = re.compile(r"^src/[^/]+/(java/.+\.java|resources/.+)$")
DERIVED_FILE = re.compile(r"(^|/)(neoforge\.mods\.toml|mods\.toml|pack\.mcmeta|[^/]*mixins[^/]*\.json)$")


def tracked_change(f):
    """A file whose authors' changes a version must take or record (sources and resources; not the derived build
    files, which each version writes with its own keys)."""
    return bool(TRACKED_CHANGE.match(f)) and not DERIVED_FILE.search(f)


def diff_lines(diff):
    added, removed = [], []
    for ln in (diff or "").splitlines():
        if ln.startswith(("+++", "---")):
            continue
        if ln[:1] == "+":
            added.append(ln[1:])
        elif ln[:1] == "-":
            removed.append(ln[1:])
    return added, removed


def version_rules(read, t):
    """(the rename rules of t's chain, strip_onlyin) -- what turns an authors' line into the version's line. A version
    at 26.1.2 or above over a port branch below it also renames the entityCutout family by meaning (CATALOG V60): the
    authors' line is in the port branch's names, so change_taken() names each call of it by what the authors' call
    meant (cutout_translate over the rows' output: right whatever the rows did, a table carrying swap rows included)."""
    props = parse_props(read(f"{REC}/{t}/{BRANCH_PROPS}"))
    rules = Rules(rules_of(chain_table(read, t, chain_read(read, t))))
    rules.cutout = cutout_crossing(t, props.get("base_minecraft_version"))
    return rules, props.get("strip_onlyin") == "true"


class Rules(tuple):
    """A rules tuple (rules_of) that also says whether the version takes the entityCutout swap over the port branch."""
    cutout = False


def change_taken(data, diff, f, rules=None, strip=False):
    """(a): is the authors' change `diff` (in the port branch's names) in the version's file `data`? Its non-trivial
    added lines, through the version's rows, appear in the file in order; a change that adds nothing is taken when
    none of the lines it removes is left. A missing file has taken nothing."""
    if data is None:
        return False
    have = [x.strip() for x in data.decode("utf-8", "surrogateescape").replace("\r\n", "\n").split("\n")]
    added, removed = diff_lines(diff)
    if rules is not None and f.endswith(".java") and getattr(rules, "cutout", False):
        tr = lambda x: cutout_translate(x, apply_rules(x, rules)).strip()
    elif rules is not None and f.endswith(".java"):
        tr = lambda x: apply_rules(x, rules).strip()
    else:
        tr = lambda x: x.strip()
    want = [tr(x) for x in added if not (strip and "@OnlyIn(" in x)]
    want = [w for w in want if w and not TRIVIAL_LINE.match(w)]
    if want:
        i = 0
        for x in have:
            if i < len(want) and x == want[i]:
                i += 1
        return i == len(want)
    left = set(have)
    gone = [tr(x) for x in removed if x.strip() and not TRIVIAL_LINE.match(x)]
    return not any(g in left for g in gone)


def entry_status(c, data, rules, strip, dropped):
    """"taken" (the change is in the file: (a)), "deferred" (an absent integration's change, its dependency still
    dropped here) or "open". Never by a digest: an entry without its diff (carried from a layer) stays open until it
    is cleared explicitly."""
    f = str(c.get("overlay", ""))
    if c.get("diff") and change_taken(data, c["diff"], f, rules, strip):
        return "taken"
    if c.get("deferred") and c["deferred"] in dropped:
        return "deferred"
    return "open"


def write_remerge(work, t, new):
    """Replace the entries for the files in `new` (a list of entries) in work's .port/<t>/REMERGE.json, keep the rest."""
    rm = work / REC / t / "REMERGE.json"
    try:
        data = jload(rm.read_bytes()) if rm.is_file() else {}
    except ValueError:
        data = {}
    files = {c["overlay"] for c in new}
    data["conflicts"] = [c for c in data.get("conflicts", []) if c.get("overlay") not in files] + new
    rm.parent.mkdir(parents=True, exist_ok=True)
    rm.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    git(work, "add", "--", rm.relative_to(work).as_posix())


def append_decisions(work, rows):
    """Append rows to .port/DECISIONS.md (append-only: the decision log the cascade's defaults and the owner's answers
    go to), creating it with its header."""
    p = work / REC / "DECISIONS.md"
    text = read_file(p) or ("# Cascade decisions (append-only; tools/fork-branches.py cascade)\n\n"
                            "| date | decision | file | version | choice | by | reasoning |\n|---|---|---|---|---|---|---|\n")
    today = datetime.date.today().isoformat()
    for r in rows:
        cells = [today, r["id"], f"`{r['file']}`", r["version"], r["choice"], r.get("by", "?"),
                 str(r.get("reasoning", "")).replace("|", "/").replace("\n", " ")[:400]]
        text += "| " + " | ".join(cells) + " |\n"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    git(work, "add", "--", p.relative_to(work).as_posix())


def diff_size(diff):
    return sum(1 for ln in diff.splitlines() if ln[:1] in "+-" and not ln.startswith(("+++", "---")))


def dropped_deps(deps_text):
    """{group:module} of the dependencies a version's DEPS.md records as dropped (no build for that version)."""
    return {m.group(1) for m in re.finditer(r"(?m)^\|\s*`([^`]+:[^`]+)`\s*\|[^\n]*\|\s*dropped:", deps_text or "")}


def integration_dep(f, text, deps_text):
    """The dropped dependency (group:module) a file is the integration of: it names the mod -- its module as a word
    (an isLoaded("<id>") check, a class or package of that name) or its group as a package -- and DEPS.md records that
    dependency dropped. None when the file names no dropped dependency (an unrelated dropped row never counts)."""
    for dep in sorted(dropped_deps(deps_text)):
        group, _sep, module = dep.partition(":")
        mod = re.sub(r"[-_.]?(neoforge|forge|fabric|common|mod|api)$", "", module, flags=re.I) or module
        hay = f + "\n" + text
        if re.search(rf"(?i)(?<![A-Za-z0-9]){re.escape(mod)}(?![A-Za-z0-9])", hay) or (
                "." in group and re.search(rf"\b{re.escape(group)}\.", hay)):
            return dep
    return None


DEFERRED = "deferred:"          # the decision form "keep ours, deferred on <dependency>" (--apply-decisions, /decide)


def _tokens(s):
    return [x for x in re.split(r"[^a-z0-9]+", (s or "").lower()) if x]


def dep_named(name, dropped):
    """The dropped dependency (group:module, of `dropped`) that `name` stands for: the group:module, or a name whose
    words are exactly the module's words (the module without a CurseForge project id), apart or run together
    (`example_spells` and `examplespells` both name `curse.maven:example-spells-123`). Never a prefix or a subset of the
    words (`core` does not name `a.b:core-tweaks`). None when none, or more than one, matches."""
    if not name:
        return None
    if name in dropped:
        return name
    want = _tokens(name)
    hits = [ga for ga in sorted(dropped)
            if want and (want == _tokens(re.sub(r"-\d+$", "", ga.partition(":")[2]))
                         or "".join(want) == "".join(_tokens(re.sub(r"-\d+$", "", ga.partition(":")[2]))))]
    return hits[0] if len(hits) == 1 else None


def class_dep(path, deps_text):
    """The dropped dependency a class this version drops (drops.txt) is the integration of: its path names the mod
    (integration_dep), or it sits in an integration package (`compat/<name>/`, `integration/<name>/`) whose <name>
    names a dependency DEPS.md records dropped (dep_named). None otherwise."""
    dep = integration_dep(path, "", deps_text)
    if dep:
        return dep
    m = re.search(r"(?:^|/)(?:compat|integration|integrations)/([^/]+)/", path)
    return dep_named(m.group(1), dropped_deps(deps_text)) if m else None


def classify(f, t, t_pre, diff, read, budget):
    """The decision class of an authors' change version t could not take mechanically (the policy fork-versions states):
    -> (class, escalated, default text, recommended choice, reasoning, deferred dependency or None). Mechanical rules
    only: no model. A deferred dependency means the default is the tool's own: ours kept while that dependency is
    dropped at t, the authors' change a deferred REMERGE.json entry -- for a file of an integration of a dropped
    dependency, and for any file whose only obstacle is that it uses classes t drops as that dependency's integration."""
    stubs = read(f"{REC}/{t}/STUBS.json")
    deps = read(f"{REC}/{t}/DEPS.md")
    ours = (t_pre or b"").decode("utf-8", "replace")
    integ = "/compat/" in f or "/integration/" in f or "isLoaded(" in ours
    absent = integ and integration_dep(f, ours + "\n" + diff, deps)
    added = [ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    drops = drops_of(read, chain_read(read, t))
    gone = sorted({pathlib.PurePosixPath(x).stem for x in drops} - {pathlib.PurePosixPath(f).stem})
    uses = [n for n in gone if any(re.search(rf"\b{re.escape(n)}\b", ln) for ln in added)]
    size = diff_size(diff)
    if absent:
        return ("optional-integration", False, f"keep ours while {absent} is dropped at this version (DEPS.md), its "
                "calls stubbed so it just works when the integration returns; the authors' change is held as a deferred "
                "REMERGE.json entry", "keep",
                f"{t} has no build of {absent}; our file runs without it. The authors' change stays recorded (a deferred "
                f"entry, not counted against done) and becomes an open entry once {absent} is no longer dropped at {t}",
                absent)
    if uses:
        # the classes the change uses are dropped here as a dropped dependency's integration (weekly round 2026-10-21: a
        # factory outside the integration package, its new line naming the integration's item class): the deferred
        # default, as for the integration's own files -- one dependency for every class used, else the owner decides
        deps_ = {class_dep(p_, deps) for n in uses for p_ in drops if pathlib.PurePosixPath(p_).stem == n}
        dep = next(iter(deps_)) if len(deps_) == 1 and None not in deps_ else None
        # only when the WHOLE change is about those classes, and within the budget: a large change that also names one
        # (review S2-2: a 150-line fix with one line using a dropped class) carries real fixes a default must not drop
        names = lambda ln: any(re.search(rf"\b{re.escape(n)}\b", ln) for n in uses)
        plus = [ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")
                and not TRIVIAL_LINE.match(ln[1:])]
        minus = [ln[1:] for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")
                 and not TRIVIAL_LINE.match(ln[1:])]
        # (a multiset inclusion written out: Counter's own <= is Python 3.10+, and macOS ships 3.9)
        within = lambda small, big: all(big[k] >= n for k, n in small.items())
        kept = lambda r: any(within(collections.Counter(re.findall(r"\w+|[^\w\s]", r)),
                                    collections.Counter(re.findall(r"\w+|[^\w\s]", a))) for a in plus)
        # every added line names one of those classes, and every removed line is kept whole inside an added one: the
        # change only ADDS uses of the dropped integration
        only = bool(plus) and all(names(ln) for ln in plus) and all(kept(r) for r in minus)
        if dep and only and size <= budget:
            return ("optional-integration", False, f"keep ours while {dep} is dropped at this version (DEPS.md): the "
                    f"authors' change uses {', '.join(uses)}, {dep}'s integration, which {t} drops; the change is held as "
                    "a deferred REMERGE.json entry", "keep",
                    f"the authors' change uses {', '.join(uses)}, which {t} drops with {dep} (no build at {t}); ours "
                    f"stays. The change stays recorded (a deferred entry, not counted against done) and becomes an open "
                    f"entry once {dep} is no longer dropped at {t}", dep)
        return ("escalate", True, "", DEFERRED + dep if dep else "keep",
                f"the authors' change uses {', '.join(uses)}, which {t} drops (drops.txt)"
                + (f" with {dep}, and also changes other lines (or is over the budget of {budget}): `{DEFERRED}{dep}` "
                   "keeps ours and holds it all until the dependency returns, `patch` takes the rest now"
                   if dep else ": their intent cannot be kept here as is"), None)
    if size > budget:
        return ("escalate", True, "", "patch",
                f"the authors' change is {size} changed lines, over the budget of {budget} (--budget-lines): adapting it "
                "around our change costs more than a default decision may", None)
    if integ:
        return ("optional-integration", False, "keep the integration, apply the authors' change around it", "patch",
                "an optional integration: kept, with the authors' design", None)
    if f in stubs or pathlib.PurePosixPath(f).name in stubs:
        return ("port-change", False, "keep our deliberate change (STUBS.json), apply the authors' change around it", "patch",
                "a deliberate port change of ours (a stand-in, an API rewrite) is kept; the authors' change goes around it", None)
    return ("authors-fix", False, "take the authors' change through the rows, our change re-applied around it", "patch",
            "their fix, adapted through the rows (the authors' design intent)", None)


def kept_by_decision(decisions_text, f, v):
    """Does .port/DECISIONS.md (its text) log a `keep` answer for file f at version v (the authors' change left out)?"""
    for line in (decisions_text or "").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 5 and cells[2] == f"`{f}`" and cells[3] == v and cells[4].startswith("keep"):
            return True
    return False


def arrived_through_parent(repo, parent_ref, parent_version, port_new, f, body, conv):
    """#277: did the authors' change to f reach version t through its parent, so t needs no entry for it? Only when
    every one of these holds (else None -- the entry is opened, as before): t's file `body` is EXACTLY the parent's file
    put through the rows t adds over it (`conv`, own_conv; a non-Java file: the parent's bytes); the parent holds no
    entry for f that is not taken, and logs no `keep` answer for it (the change left out on purpose there is not in t
    either); and the parent's file is not what the parent had before it took port_new (the first commit of its
    first-parent line without port_new), so the parent changed it when it took the change -- a hand resolution in the
    parent's own API, which change_taken() cannot read in the authors' spelling. -> the reason, or None."""
    p_body = blob_at(repo, parent_ref, f)
    if p_body is None or body is None:
        return None
    if body != (conv(p_body) if f.endswith(".java") else p_body):
        return None
    rp = reader_of_ref(repo, parent_ref)
    rules_p, dropped_p = version_rules(rp, parent_version), dropped_deps(rp(f"{REC}/{parent_version}/DEPS.md"))
    if any(c.get("overlay") == f and entry_status(c, p_body, *rules_p, dropped_p) != "taken"
           for c in remerge_entries(blob_at(repo, parent_ref, f"{REC}/{parent_version}/REMERGE.json"))):
        return None
    if kept_by_decision(rp(f"{REC}/DECISIONS.md"), f, parent_version):
        return None
    # the parent's first-parent line, newest first, as far as it holds port_new (descendants are closed upward)
    holds = set(git(repo, "rev-list", "--ancestry-path", f"{port_new}..{parent_ref}").stdout.split())
    line = []
    for c in git(repo, "rev-list", "--first-parent", f"{port_new}..{parent_ref}").stdout.split():
        if c not in holds:
            break
        line.append(c)
    if not line:
        return None
    before = git(repo, "rev-parse", "--verify", "--quiet", f"{line[-1]}^1").stdout.strip()
    if not before or git(repo, "merge-base", "--is-ancestor", port_new, before).returncode == 0:
        return None
    if blob_at(repo, before, f) == p_body:
        return None
    return f"{f}: the authors' change reached it through {branch_name(parent_version)}'s file (equal to it through the rows)"


def merge_up(repo, work, t, parent_name, parent_ref, port_name, parent_version, say=print, resolve=None, port_tip=None):
    """Merge `parent_ref` into version t's branch checked out at `work` (a clean worktree), with the rows as a tool:
    every .java file the merge changed that both sides had from the rows alone (the parent's equal to its rows over
    the port branch it now carries, t's equal to t's rows over the port branch it carried) is re-made from the port
    branch's new file through t's rows; a file t dropped stays dropped; a conflicting derived file (gradle.properties,
    mods.toml, a mixin config) is the parent's with t's build keys applied; t's own generated workflows (port-ci.yml,
    or each mod's port-ci-<NAME>.yml: branch_owned) are kept; the append-only records (DECISIONS.md, AUTHORS-REVIEWS.md) are a union. A conflict resolve_side_conflict answers (a pin each
    side made at its own version: t's kept; lines both sides only added: their union) is resolved too. The authors' change to a file the parent does
    not carry is carried from port_taken (the port commit t fully took) up, so a change a run did not take is offered
    again; when the parent is already in t only that carry runs.
    resolve=None: any other conflict aborts the merge, and a carried file t changed by hand gets an open REMERGE.json
    entry. resolve={"budget": N} (cascade --plan / --apply): nothing aborts -- each such file is merged mechanically
    when git merge-file over t's rows resolves it, else kept as t had it and returned as a decision item (an open
    entry, or a default the tool carries out itself, logged in DECISIONS.md); the parent's open entries travel up.
    -> (ok, notes, unresolved files, pending {file: diff}, items, mechanical)."""
    notes, items, mech = [], [], []
    pre = git(work, "rev-parse", "HEAD", check=True).stdout.strip()
    port_tip = port_tip or resolve_branch(repo, port_name)     # cascade --port-ref: that commit, not the tip
    already = git(repo, "merge-base", "--is-ancestor", parent_ref, pre).returncode == 0
    port_new = parent_ref if parent_version is None else git(repo, "merge-base", parent_ref, port_tip).stdout.strip()
    port_mb = git(repo, "merge-base", pre, port_tip).stdout.strip()
    taken = port_taken(reader_of_ref(repo, pre), t)
    port_from = port_mb
    if taken and git(repo, "merge-base", "--is-ancestor", taken, port_new).returncode == 0 \
            and git(repo, "merge-base", "--is-ancestor", taken, port_mb).returncode == 0:
        port_from = taken
    if already:
        msg = (f"{branch_name(t)}: carry {port_name}'s change {port_from[:12]}..{port_new[:12]} (tools/fork-branches.py "
               f"cascade)\n\nThe authors' change to files {parent_name} does not carry." + TRAILER)
        conflicted, changed = set(), set()
    else:
        msg = (f"Merge {parent_name} into {branch_name(t)} (tools/fork-branches.py cascade)\n\n"
               f"Each file the rows alone made was re-made from {port_name}'s new code through {t}'s rows." + TRAILER)
        r = git(work, "merge", "--no-ff", "--no-commit", "-m", msg, parent_ref)
        if r.returncode not in (0, 1):
            return False, [f"git merge failed: {(r.stdout + r.stderr).strip()[-300:]}"], [], {}, [], []
        conflicted = {x for x in git(work, "diff", "--name-only", "--diff-filter=U").stdout.splitlines() if x}
        changed = {x for x in git(work, "diff", "--name-only", pre).stdout.splitlines() if x} | conflicted
    java = sorted(f for f in changed if re.match(r"^src/[^/]+/java/.+\.java$", f))
    # the authors' own change since t last took the port branch: a file the PARENT does not carry (it drops it, or
    # removes its mixin) never shows in the parent's merge, yet t has it and must take the change
    port_diff = [] if port_from == port_new else [
        f for f in git(repo, "diff", "--name-only", port_from, port_new).stdout.splitlines()
        if f not in changed and blob_at(repo, parent_ref, f) is None]
    port_java = sorted(f for f in port_diff if re.match(r"^src/[^/]+/java/.+\.java$", f))
    port_res = sorted(f for f in port_diff if re.match(r"^src/[^/]+/resources/", f))
    resolved, unmerged = set(), []
    for f in port_res:              # a resource the parent dropped and t keeps: no rows, so t's copy is the authors' or not
        t_pre, n = blob_at(repo, pre, f), blob_at(repo, port_new, f)
        if t_pre is None or t_pre == n:
            continue                                            # dropped on t (or new and dropped by the parent), or taken
        if t_pre in (blob_at(repo, port_mb, f), blob_at(repo, port_from, f)):
            if n is None:
                git(work, "rm", "-q", "-f", "--", f)
            else:
                (work / f).parent.mkdir(parents=True, exist_ok=True)
                (work / f).write_bytes(n)
                git(work, "add", "--", f)
            notes.append(f"{f}: the authors' change taken ({parent_name} does not carry the file)")
        else:
            unmerged.append(f)
    read_t = reader_of_ref(repo, pre)
    rows_cache = {}

    def rows(which):
        if which not in rows_cache:
            if which == "new":
                rn = reader_of_root(work) if not conflicted & {f for f in changed if f.startswith(REC + "/")} else read_t
                rows_cache[which] = rows_tree(repo, port_new, rn, t, chain_read(rn, t))
            elif which == "old":
                rows_cache[which] = rows_tree(repo, port_mb, read_t, t, chain_read(read_t, t))
            elif which == "from":
                rows_cache[which] = rows("old") if port_from == port_mb else rows_tree(repo, port_from, read_t, t, chain_read(read_t, t))
            else:                                               # the parent's rows over the port commit it carries
                rp = reader_of_ref(repo, parent_ref)
                rows_cache[which] = rows_tree(repo, port_new, rp, parent_version, chain_read(rp, parent_version))
        return rows_cache[which]
    remade = 0

    def remake(f):
        new = rows("new").get(f)
        if new is None:
            if (work / f).exists() or f in conflicted:
                git(work, "rm", "-q", "-f", "--", f)
        else:
            (work / f).parent.mkdir(parents=True, exist_ok=True)
            (work / f).write_bytes(new)
            git(work, "add", "--", f)
    # a shared helper both sides carry as installed: the parent's copy moved with ITS library (sync-shared), and t follows
    # its own -- never a 3-way merge of two versions' library copies (a conflict, or a hybrid of both that t's listing
    # then calls edited); t's sync-shared brings t's copy up
    if not already and java:
        t_listed = helper_map(read_t(f"{REC}/{t}/shared-helpers.txt"))
        p_listed = helper_map(reader_of_ref(repo, parent_ref)(f"{REC}/{parent_version}/shared-helpers.txt")) \
            if parent_version else {}
        own_copy = 0
        for f in java:
            t_pre, p_new = blob_at(repo, pre, f), blob_at(repo, parent_ref, f)
            if (t_pre is not None and p_new is not None and f in t_listed and f in p_listed
                    and hash_blobs({f: t_pre})[f] == t_listed[f] and hash_blobs({f: p_new})[f] == p_listed[f]):
                git(work, "checkout", pre, "--", f)
                resolved.add(f)
                own_copy += 1
        if own_copy:
            notes.append(f"{own_copy} shared helper(s) {t} carries as installed kept as {t}'s library copy ({parent_name}'s "
                         f"moved with its own library; sync-shared {t} brings {t}'s up)")
    for f in java:
        if f in resolved:
            continue
        t_pre, p_new = blob_at(repo, pre, f), blob_at(repo, parent_ref, f)
        if t_pre is None and blob_at(repo, port_mb, f) is not None:
            if (work / f).exists() or f in conflicted:
                git(work, "rm", "-q", "-f", "--", f)
            resolved.add(f)
            notes.append(f"{f}: dropped on {t} (absent there, present on {port_name}): kept dropped")
            continue
        p_mech = parent_version is None or p_new == rows("parent").get(f)
        t_mech = t_pre == rows("old").get(f)
        if p_mech and t_mech:
            remake(f)
            resolved.add(f)
            remade += 1
    # every other .java file the merge changed: git merged the parent's change in the PARENT's names, so the authors' new
    # lines it carried would reach t unconverted (weekly round 2026-10-21: 6-10 files per version fixed by hand). Merge it
    # again with the parent's two sides put through the rows t adds (own_conv; never t's own text) -- remake's step: taken
    # when that merge is clean, a conflict there resolved by it; otherwise git's result stands (a conflict goes on below)
    carried_rows = 0
    if not already and java:
        rn_c = reader_of_root(work) if not conflicted & {f for f in changed if f.startswith(REC + "/")} else read_t
        conv = own_conv(rn_c, t, parent_version, parse_props(rn_c(f"{REC}/{t}/{BRANCH_PROPS}")))
        mb_p = git(repo, "merge-base", pre, parent_ref).stdout.strip()
        for f in java:
            if f in resolved:
                continue
            t_pre, p_new = blob_at(repo, pre, f), blob_at(repo, parent_ref, f)
            pb = blob_at(repo, mb_p, f) if mb_p else None
            cur = wt_bytes(work, f) if (work / f).is_file() else None
            if t_pre is None and pb is None and p_new is not None and f not in conflicted and cur == p_new:
                new = conv(p_new)                       # a file the parent added, taken as it is: in t's names
            elif t_pre is not None and pb is not None and p_new is not None:
                clean, new = merge_file(t_pre, conv(pb), conv(p_new))
                if not clean:
                    continue
            else:
                continue
            if new != cur or f in conflicted:
                wt_put(work, f, new)
                resolved.add(f)
                if new != (merge_file(t_pre, pb, p_new)[1] if t_pre is not None and pb is not None else p_new) or f in conflicted:
                    carried_rows += 1
                    mech.append({"file": f, "version": t, "how": f"{parent_name}'s change merged through the rows {t} adds "
                                 f"over it ({t}'s own text untouched)"})
    if carried_rows:
        notes.append(f"{carried_rows} file(s) changed by hand: {parent_name}'s change put through the rows {t} adds")
    for f in port_java:
        t_pre = blob_at(repo, pre, f)
        if t_pre is None:
            if blob_at(repo, port_mb, f) is not None or blob_at(repo, port_from, f) is not None:
                continue                                        # dropped on t as well: stays dropped
            if f in rows("new"):                                # a new authors' file t's rows keep
                remake(f); remade += 1
            continue
        if t_pre == rows("new").get(f):
            continue                                            # taken already
        if t_pre in (rows("old").get(f), rows("from").get(f)):
            remake(f); remade += 1
        else:
            unmerged.append(f)        # t changed it by hand and the parent cannot carry the change
    if remade:
        notes.append(f"{remade} file(s) the rows alone make re-made from {port_name}'s code through {t}'s rows")
    if unmerged and resolve is None:
        notes.append(f"{len(unmerged)} file(s) the authors changed that {parent_name} does not carry and {t} changed by "
                     f"hand: {', '.join(unmerged[:4])}")
    props = parse_props(read_file(work / REC / t / BRANCH_PROPS))
    side_base = git(repo, "merge-base", pre, parent_ref).stdout.strip() if conflicted else ""
    side_skip = branch_owned(repo, pre, parent_ref) if conflicted else set()
    side_gen = (generated_paths(repo, pre, t, "own", parent_ref) + generated_paths(repo, pre, t, "parent", parent_ref)
                if conflicted else [])
    under_any = lambda x, gs: any(x == g_ or x.startswith(g_.rstrip("/") + "/") for g_ in gs)
    for f in sorted(conflicted - resolved):
        if f in UNION_FILES:
            ours, theirs = blob_at(repo, pre, f) or b"", blob_at(repo, parent_ref, f) or b""
            have = set(ours.splitlines())
            extra = [ln for ln in theirs.splitlines() if ln not in have]
            (work / f).write_bytes(ours + (b"" if ours.endswith(b"\n") or not ours else b"\n")
                                   + b"".join(ln + b"\n" for ln in extra))
            git(work, "add", "--", f)
            resolved.add(f)
            continue
        if re.match(r"^src/[^/]+/resources/", f) and blob_at(repo, pre, f) is None and blob_at(repo, port_mb, f) is not None:
            git(work, "rm", "-q", "-f", "--", f)                 # t dropped the resource, as for a .java file: stays dropped
            resolved.add(f)
            notes.append(f"{f}: dropped on {t} (the authors changed it): kept dropped")
            continue
        theirs = blob_at(repo, parent_ref, f)
        name = f.rsplit("/", 1)[-1]
        if theirs is None:
            continue
        text = theirs.decode("utf-8", "surrogateescape")
        new = None
        if f == "gradle.properties":
            new = set_props_text(text, {k[5:]: v for k, v in props.items() if k.startswith("prop.")})
        elif name == "neoforge.mods.toml" and f.startswith("src/"):
            new = toml_rewrite(text, {k[5:]: v for k, v in props.items() if k.startswith("toml.")})
        elif f.startswith("src/") and name.endswith(".json") and (f"mixin_add.{name}" in props or f"mixin_remove.{name}" in props):
            try:
                new = json_like(mixin_edit(jload(text), mixin_spec(props.get(f"mixin_add.{name}")),
                                           mixin_spec(props.get(f"mixin_remove.{name}"))), text)
            except ValueError:
                new = None
        if new is not None:
            (work / f).write_bytes(new.encode("utf-8", "surrogateescape"))      # bytes: no newline translation
            git(work, "add", "--", f)
            resolved.add(f)
            notes.append(f"{f}: {parent_name}'s, with {t}'s build keys")
            continue
        if f.endswith(".java") or head_only(f) or f in side_skip or under_any(f, side_gen):
            continue                     # the rows, the head's files, generated and branch-owned files: handled below
        side = resolve_side_conflict(blob_at(repo, pre, f), blob_at(repo, side_base, f) if side_base else None, theirs,
                                     t, parent_version, union=f in ROW_LIST_FILES)
        if side is not None:
            (work / f).write_bytes(side[1])
            git(work, "add", "--", f)
            resolved.add(f)
            notes.append(f"{f}: {t}'s own pin kept ({parent_name}'s names {parent_version}; regenerate it from {t}'s "
                         "branch.properties if it is made from it)" if side[0] == "own pin" else
                         f"{f}: both sides only added lines: the union kept")
    for f in sorted(x for x in changed if head_only(x)):
        if blob_at(repo, pre, f) is not None:
            git(work, "checkout", pre, "--", f)
        else:
            git(work, "rm", "-q", "-f", "--", f)
        resolved.add(f)
        notes.append(f"{f}: " + ("the known-issues ledger" if LEDGER_PATH.match(f) else "the weekly plan's")
                     + f" stays on the head branch, not carried to {t}")
    under = lambda x, gs: any(x == g_ or x.startswith(g_.rstrip("/") + "/") for g_ in gs)
    # #368: remade after the merge (fork-port.py regenerate_generated); "merge": "parent" takes the merged-in copy first
    for f in sorted(x for x in changed if x not in resolved and under(x, generated_paths(repo, pre, t, "parent", parent_ref))):
        if blob_at(repo, parent_ref, f) is not None:
            git(work, "checkout", parent_ref, "--", f)
        else:
            git(work, "rm", "-q", "-f", "--", f)
        resolved.add(f)
        notes.append(f"{f}: {parent_name}'s taken for the merge, then remade with {t}'s build (.port/GENERATED.json, merge parent)")
    gen = generated_paths(repo, pre, t, "own", parent_ref)
    for f in sorted(x for x in changed if x not in resolved and under(x, gen)):
        if blob_at(repo, pre, f) is not None:
            git(work, "checkout", pre, "--", f)
        else:
            git(work, "rm", "-q", "-f", "--", f)
        resolved.add(f)
        notes.append(f"{f}: {t}'s own kept for the merge, then remade from the merged code (.port/GENERATED.json)")
    for f in sorted(branch_owned(repo, pre, parent_ref)):
        if f in changed:
            if blob_at(repo, pre, f) is not None:
                git(work, "checkout", pre, "--", f)
            else:
                git(work, "rm", "-q", "-f", "--", f)
            resolved.add(f)
            notes.append(f"{f}: {t}'s own kept (regenerate it on {branch_name(t)} with tools/fork-branches.py ci if {parent_name} "
                         "changed it on purpose)")
    old_entries = {c.get("overlay"): c for c in remerge_entries(blob_at(repo, pre, f"{REC}/{t}/REMERGE.json"))}

    rules_pre = version_rules(read_t, t)
    dropped_pre = dropped_deps(read_t(f"{REC}/{t}/DEPS.md"))

    def span(f, frm):
        """(from commit, the authors' diff from it to port_new): an entry not taken for f keeps its earlier start."""
        c = old_entries.get(f)
        if c and c.get("from") and entry_status(c, blob_at(repo, pre, f), *rules_pre, dropped_pre) != "taken" \
                and git(repo, "merge-base", "--is-ancestor", c["from"], frm).returncode == 0:
            frm = c["from"]
        return frm, git(repo, "diff", frm, port_new, "--", f).stdout

    def entry(f, frm, diff, extra=None):
        body = git(work, "show", f":{f}", binary=True).stdout if (work / f).exists() else (blob_at(repo, pre, f) or b"")
        return {"overlay": f, "digest": hashlib.sha256(body).hexdigest(),
                "reason": f"the authors changed it; {parent_name} does not carry it and {t} changed it by hand",
                "since": f"{frm[:12]}..{port_new[:12]}", "from": frm, "to": port_new, "diff": diff, **(extra or {})}
    left = sorted(conflicted - resolved)
    pending = {}
    new_entries = []
    if resolve is None:
        if left:
            git(work, "merge", "--abort")         # nothing committed: port_taken stays, so the carry is offered again
            return False, notes, left, pending, [], []
    else:
        decided = []
        for f in sorted(set(left) | set(unmerged)):
            carried = f in unmerged
            t_pre = blob_at(repo, pre, f)
            java_f = f.endswith(".java")
            frm = port_from if carried else port_mb
            base = (rows("from" if carried else "old").get(f) if java_f else blob_at(repo, frm, f))
            theirs = rows("new").get(f) if java_f else blob_at(repo, port_new, f)
            p_ok = carried or parent_version is None or (
                blob_at(repo, parent_ref, f) == (rows("parent").get(f) if java_f else theirs))
            if t_pre is not None and base is not None and theirs is not None and p_ok:
                clean, merged_b = merge_file(t_pre, base, theirs)
                if clean:
                    (work / f).parent.mkdir(parents=True, exist_ok=True)
                    (work / f).write_bytes(merged_b)
                    git(work, "add", "--", f)
                    resolved.add(f)
                    mech.append({"file": f, "version": t, "how": "the authors' change merged into ours over the rows "
                                 "(line drift, or a difference only the rows make)"})
                    continue
            frm, diff = span(f, frm)
            source = "authors"
            if not diff.strip():
                mb_p = git(repo, "merge-base", pre, parent_ref).stdout.strip()
                diff, source = git(repo, "diff", mb_p, parent_ref, "--", f).stdout, "parent"
            klass, esc, default, choice, why, dep = classify(f, t, t_pre, diff, read_t,
                                                             resolve.get("budget", DEFAULT_BUDGET_LINES))
            did = hashlib.sha1(f"{f}\0{diff}".encode("utf-8", "surrogateescape")).hexdigest()[:12]
            if t_pre is None:
                git(work, "rm", "-q", "-f", "--", f)
            else:
                (work / f).parent.mkdir(parents=True, exist_ok=True)
                (work / f).write_bytes(t_pre)
                git(work, "add", "--", f)
            resolved.add(f)
            item = {"id": did, "file": f, "version": t, "class": klass, "escalate": esc, "default": default,
                    "choice": choice, "reasoning": why, "diff": diff, "source": source, "from": frm, "to": port_new,
                    "ours": (t_pre or b"").decode("utf-8", "replace")[:6000]}
            dep = dep if klass == "optional-integration" and choice == "keep" else None
            if dep:
                # a default the tool carries out itself: ours kept while the dependency is dropped here, logged, and the
                # authors' change held as a DEFERRED entry -- not counted against done until the dependency returns
                item["executed"] = True
                item["deferred"] = dep
                decided.append({"id": did, "file": f, "version": t, "choice": f"keep (deferred on {dep})", "by": "cascade default",
                                "reasoning": why})
                new_entries.append(entry(f, frm, diff, {"id": did, "class": klass, "escalate": False, "default": default,
                                                         "choice": "take", "reasoning": why, "source": source,
                                                         "deferred": dep,
                                                         "reason": f"deferred: {dep} is dropped at {t} (DEPS.md); ours "
                                                                   "kept, the authors' change waits for it"}))
            else:
                new_entries.append(entry(f, frm, diff, {"id": did, "class": klass, "escalate": esc,
                                                         "default": default, "choice": choice, "reasoning": why,
                                                         "source": source, **({} if carried else {
                                                             "reason": f"a conflict with {t}'s own change: kept as {t} "
                                                                       f"had it, a {'decision for the owner' if esc else 'default decision'}"})}))
            items.append(item)
        if decided:
            append_decisions(work, decided)
        left = []
    staged = lambda f: (git(work, "show", f":{f}", binary=True).stdout
                        if git(work, "ls-files", "--error-unmatch", "--", f).returncode == 0 else None)
    rn_ = reader_of_root(work)
    rules_now = version_rules(rn_, t)
    dropped_now = dropped_deps(rn_(f"{REC}/{t}/DEPS.md"))
    # the parent's entries not taken there travel up with their file: t carries the file without the change too
    if parent_version is not None:
        mine = {c["overlay"] for c in new_entries}
        rp_ = reader_of_ref(repo, parent_ref)
        rules_p, dropped_p = version_rules(rp_, parent_version), dropped_deps(rp_(f"{REC}/{parent_version}/DEPS.md"))
        for c in remerge_entries(blob_at(repo, parent_ref, f"{REC}/{parent_version}/REMERGE.json")):
            f = c.get("overlay", "")
            if not f or f in mine or not c.get("diff"):
                continue
            if entry_status(c, blob_at(repo, parent_ref, f), *rules_p, dropped_p) == "taken":
                continue
            body = staged(f)
            if body is None or change_taken(body, c["diff"], f, *rules_now):
                continue                                # t lacks the file, or has the authors' change after all
            old = old_entries.get(f)
            if old and old.get("diff") == c.get("diff"):
                continue                                # carried already
            inh = {k: v for k, v in c.items() if k not in ("digest",)}
            inh["inherited_from"] = parent_version
            inh["digest"] = hashlib.sha256(body).hexdigest()
            new_entries.append(inh)
            if resolve is not None:
                items.append({"id": c.get("id") or hashlib.sha1(f"{f}\0{c.get('diff', '')}".encode()).hexdigest()[:12],
                              "file": f, "version": t, "class": c.get("class", "escalate" if c.get("escalate") else "authors-fix"),
                              "escalate": bool(c.get("escalate")), "default": c.get("default", ""),
                              "choice": c.get("choice", "patch"), "reasoning": c.get("reasoning", c.get("reason", "")),
                              "diff": c.get("diff", ""), "source": c.get("source", "authors"), "inherited_from": parent_version,
                              "ours": body.decode("utf-8", "replace")[:6000]})
    # record_untaken: every authors' change from port_from to port_new to a file t has is taken (a) or recorded --
    # whatever path got here (a clean merge, a hand merge, a carry, a conflict kept as t had it, a default)
    mine = {c["overlay"] for c in new_entries}
    if port_from != port_new:
        for f in git(repo, "diff", "--name-only", port_from, port_new).stdout.splitlines():
            if not tracked_change(f) or f in mine:
                continue
            body = staged(f)
            if body is None or (f.endswith(".java") and body == rows("new").get(f)):
                continue                                # t does not have the file, or has exactly the rows' file
            if change_taken(body, git(repo, "diff", port_from, port_new, "--", f).stdout, f, *rules_now):
                continue
            if f.startswith("src/main/resources/data/") and f.endswith(".json") and blob_at(repo, port_new, f) and \
                    body.replace(b"\r\n", b"\n") in {fp().data_form_of(v, f[len("src/main/resources/"):], blob_at(repo, port_new, f))
                             for v in (t, parent_version) if v} - {None}:
                continue                                # the authors' file in t's (or its parent's) data forms
            old = old_entries.get(f)
            if old and old.get("from") and old.get("to") == port_new \
                    and entry_status(old, body, *rules_now, dropped_now) != "taken" \
                    and git(repo, "merge-base", "--is-ancestor", old["from"], port_from).returncode == 0:
                continue                                # recorded already, over this whole range
            if parent_version is not None:
                via = arrived_through_parent(repo, parent_ref, parent_version, port_new, f, body,
                                             own_conv(rn_, t, parent_version, props))
                if via:
                    notes.append(via)
                    continue                            # #277: taken by the parent (by hand, in its API), carried up
            frm, diff = span(f, port_from)
            extra = {"reason": f"the authors' change is not in {t}'s file (no merge brought it, or a merge kept {t}'s)"}
            if resolve is not None:
                klass, esc, default, choice, why, dep = classify(f, t, body, diff, rn_,
                                                                 resolve.get("budget", DEFAULT_BUDGET_LINES))
                did = hashlib.sha1(f"{f}\0{diff}".encode("utf-8", "surrogateescape")).hexdigest()[:12]
                dep = dep if klass == "optional-integration" and choice == "keep" else None
                extra.update({"id": did, "class": klass, "escalate": esc, "default": default,
                              "choice": "take" if dep else choice, "reasoning": why, "source": "authors"})
                item = {"id": did, "file": f, "version": t, "class": klass, "escalate": esc, "default": default,
                        "choice": choice, "reasoning": why, "diff": diff, "source": "authors", "from": frm,
                        "to": port_new, "ours": body.decode("utf-8", "replace")[:6000]}
                if dep:
                    # the deferred default, carried out: ours is the file already; the entry waits for the dependency
                    extra.update({"deferred": dep, "reason": f"deferred: {dep} is dropped at {t} (DEPS.md); ours kept, "
                                                            "the authors' change waits for it"})
                    item.update({"executed": True, "deferred": dep})
                    append_decisions(work, [{"id": did, "file": f, "version": t, "choice": f"keep (deferred on {dep})",
                                             "by": "cascade default", "reasoning": why}])
                items.append(item)
            else:
                pending[f] = diff
            new_entries.append(entry(f, frm, diff, extra))
            mine.add(f)
    if new_entries:
        write_remerge(work, t, new_entries)
        if pending:
            notes.append(f"{len(pending)} file(s) recorded in .port/{t}/REMERGE.json with the authors' diff: apply by hand")
    if cutout_crossing(t, parent_version or props.get("base_minecraft_version")):
        # the 26.1.2 boundary (CATALOG V60): each entityCutout-family call named for what its parent line meant --
        # the files git merged by hand-changed text as well, which no row re-makes; a call with no parent line is named
        mb_c = git(repo, "merge-base", pre, parent_ref).stdout.strip()
        cx = cutout_tree(work, parent_ref, fix=True, stage=True, since=(mb_c, pre) if mb_c else None)
        if cx["fixed"] or cx["fresh"] or cx["decide"]:
            notes.append(f"entityCutout swap (26.1.2): {len(cx['fixed'])} call(s) renamed for their parent line's meaning, "
                         f"{len(cx['decide']) + len(cx['fresh'])} to decide (fork-branches.py cutout-check --branch "
                         f"{branch_name(t)} lists them again)")
            notes += [f"entityCutout swap: {ln}" for ln in cutout_lines(cx, True)]
    # a row the merged code went through may name a shared helper this branch never carried (weekly round 2026-10-21: the
    # 1.21.5 getOwnerUUID row's Owners): each helper the tree now uses and lacks is installed, as add-target installs it
    if props.get("mv_package") and (shared_dir()).is_dir():
        span = helper_span(props, t)
        bfiles = {k: blob_at(repo, pre, k) or b"" for k in ("build.gradle", "gradle.properties")}
        toml = next((data for path_, data in ref_files(repo, pre, "src").items()
                     if path_.endswith("META-INF/neoforge.mods.toml")), b"")
        modid = (re.search(rb'(?m)^\s*modId\s*=\s*"([^"]+)"', toml) or [None, b""])[1].decode("utf-8", "replace")
        added = helper_pass(repo, work, t, span, props["mv_package"], modid, bfiles, say, "cascade", add_only=True,
                            pre=pre)
        if added:
            git(work, "add", "--", *added)
        if any(a.endswith(".java") for a in added):
            notes.append(f"shared helper(s) the merged code uses installed: "
                         + ", ".join(a.rsplit("/", 1)[-1] for a in added if a.endswith(".java")))
    # port_taken moves to port_new only here, after record_untaken: every change in the range is taken, or held by an
    # entry (whose removal, or --apply-decisions, is the explicit clear). A merge undone commits nothing, so it stays.
    new_taken = port_new
    bp = work / REC / t / BRANCH_PROPS
    if bp.is_file() and props.get("port_taken") != new_taken:
        bp.write_bytes(set_props_text(read_file(bp), {"port_taken": new_taken}).encode("utf-8", "surrogateescape"))
        git(work, "add", "--", bp.relative_to(work).as_posix())
    if already and git(work, "diff", "--cached", "--quiet").returncode == 0:
        return True, notes + ["nothing changed"], [], pending, items, mech
    r = git(work, "commit", "-q", "--no-edit", "-m", msg)
    if r.returncode:
        if "nothing to commit" in r.stdout + r.stderr:
            return True, notes + ["nothing changed"], [], pending, items, mech
        return False, notes + [f"commit failed: {(r.stdout + r.stderr).strip()[-200:]}"], [], pending, items, mech
    return True, notes, [], pending, items, mech


def merge_up_guarded(repo, work, t, parent_name, parent_ref, port_name, parent_version, say=print, resolve=None,
                     port_tip=None):
    """merge_up(), undone if it is interrupted (Ctrl-C, a time limit's signal, a fatal error) before its commit (#281: a
    killed --apply left the version's checkout in a conflicted merge): a merge it started is aborted (git merge --abort),
    so the branch stays where it was; anything else it staged is named with the command that drops it. Re-raised."""
    pre = git(work, "rev-parse", "HEAD").stdout.strip()
    try:
        return merge_up(repo, work, t, parent_name, parent_ref, port_name, parent_version, say, resolve, port_tip)
    except BaseException as e:
        head = git(work, "rev-parse", "HEAD").stdout.strip()
        if head == pre and git(work, "rev-parse", "-q", "--verify", "MERGE_HEAD").stdout.strip():
            r = git(work, "merge", "--abort")
            say(f"fork-branches: cascade INTERRUPTED at {t} ({type(e).__name__}) during its merge: "
                + (f"the merge was aborted, {branch_name(t)} is at {pre[:12]} as before" if r.returncode == 0 else
                   f"git merge --abort failed ({(r.stdout + r.stderr).strip()[-200:]}): recover with: "
                   f"git -C {pathlib.Path(work).as_posix()} merge --abort"))
        elif head == pre and git(work, "diff", "--cached", "--quiet").returncode:
            say(f"fork-branches: cascade INTERRUPTED at {t} ({type(e).__name__}) with changes staged and not committed: "
                f"{branch_name(t)} is at {pre[:12]} as before; drop them with: git -C {pathlib.Path(work).as_posix()} "
                f"reset --hard {pre[:12]}")
        else:
            say(f"fork-branches: cascade INTERRUPTED at {t} ({type(e).__name__}): {branch_name(t)} is at {head[:12]}")
        raise


def worktree_for(repo, t):
    """A clean checkout of version t's branch: the person's checkout when it is on that branch and clean, else a
    worktree under build/fork-branches/ (kept between runs, so its Gradle caches stay warm). -> (path, why not)."""
    repo = pathlib.Path(repo).resolve()
    b = branch_name(t)
    cur = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if cur == b:
        if git(repo, "status", "--porcelain", "--untracked-files=no").stdout.strip():
            return None, f"the checkout is on {b} with uncommitted changes: commit or stash them first"
        return repo, None
    w = repo / "build" / "fork-branches" / t
    if w.is_dir() and (w / ".git").exists():
        dirty = [ln[3:].strip().strip('"') for ln in git(w, "status", "--porcelain", "--untracked-files=no").stdout.splitlines()
                 if len(ln) > 3]
        # a run that stopped here (red gates, a stop before its cost stage) leaves its own records edited: the next run
        # reuses the worktree with them (they are what that run found); anything else is a person's edit and is refused
        left = [f for f in dirty if not run_output(f, t)]
        if left:
            return None, (f"the worktree {w} has uncommitted changes ({', '.join(left[:4])}): commit or discard them "
                          f"(git -C {w} checkout -- .), or remove the worktree (git worktree remove --force {w})")
        if dirty:
            print(f"fork-branches: reusing {w} as a stopped run left it, its own records uncommitted: {', '.join(dirty)}")
        if git(w, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != b:
            r = git(w, "checkout", "-q", b)
            if r.returncode:
                return None, f"cannot check out {b} in {w}: {r.stderr.strip()[-200:]}"
        return w, None
    if not git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{b}").stdout.strip():
        o = resolve_branch(repo, b)
        if not o:
            return None, f"no branch {b}"
        git(repo, "branch", b, o)
    w.parent.mkdir(parents=True, exist_ok=True)
    # a worktree whose directory is gone (removed by hand, a cleaned build/) stays registered and makes `worktree add`
    # fail: prune the stale registrations first
    git(repo, "worktree", "prune")
    r = git(repo, "worktree", "add", str(w), b)
    if r.returncode:
        return None, f"cannot make a worktree for {b}: {r.stderr.strip()[-300:]}"
    return w, None


CONFLICT_MARK = re.compile(rb"(?m)^(<{7}|>{7}) ")


# ---------------------------------------------------------------- 26.1.2's entityCutout swap (CATALOG V60)
#
# At 26.1.2 vanilla's RenderTypes.entityCutout stopped culling (it is what entityCutoutNoCull was: RenderPipelines.
# ENTITY_CUTOUT is withCull(false)); the culling one is entityCutoutCull, and entityCutoutNoCullZOffset became
# entityCutoutZOffset. A swap row cannot carry it (applied to a file twice it swaps back, and a file changed by hand is
# never re-made through the rows), so the meaning is decided by the PARENT's line: each call on a version branch at
# 26.1.2 or above whose parent is below it is paired with the call on the parent's same file it came from (the lines
# git's diff finds equal, or a call with the same argument text), and named by what the parent's name meant there; a
# pairing by position only is listed to decide, never renamed.
# A call with no parent line was written on 26.x and is reported for the agent. Deterministic, and idempotent: a
# tree already right is left as it is (the decision is read off the parent, never off the version's own name).
CUTOUT_AT = "26.1.2"
CUTOUT_MEANING = {"entityCutout": "entityCutoutCull", "entityCutoutNoCull": "entityCutout",
                  "entityCutoutNoCullZOffset": "entityCutoutZOffset"}         # below 26.1.2 -> 26.1.2 and above
CUTOUT_RE = re.compile(r"(?<![\w$])(entityCutoutNoCullZOffset|entityCutoutNoCull|entityCutoutZOffset|entityCutoutCull|"
                       r"entityCutout)(?![\w$])")
CUTOUT_DECL = re.compile(r"(?:^|[^\w.$])[A-Z][\w$]*(?:<[^<>;]*>)?(?:\[\])*\s+$")      # `RenderType entityCutout(`: a declaration
METHOD_DECL = re.compile(r"^\s*(?:@[\w.]+(?:\([^)]*\))?\s+)*(?:(?:public|protected|private|static|final|abstract|"
                         r"synchronized|native|default|strictfp)\s+)*(?:<[^>]*>\s+)?([\w$][\w$.<>\[\],? ]*?)\s+([\w$]+)\s*\(")
JAVA_CONTROL = {"if", "for", "while", "switch", "catch", "return", "new", "else", "throw", "do", "try", "synchronized",
                "case", "assert", "yield"}
CUTOUT_HINT = ("from 26.1.2 entityCutout does NOT cull (it is 1.21's entityCutoutNoCull) and entityCutoutCull does: "
               "keep it when the model's back faces must show, else entityCutoutCull (CATALOG V60)")


def cutout_crossing(t, below):
    """Does version t take the swap over `below` (its parent's Minecraft version, or the port branch's)?"""
    return bool(t and below) and mc_key(below) < mc_key(CUTOUT_AT) <= mc_key(t)


def cutout_below(props):
    """The Minecraft version a version branch's parent builds (the port branch's when the parent is the port branch)."""
    if props.get("parent") and props.get("parent") != props.get("port_branch"):
        return props.get("parent_minecraft_version")
    return props.get("base_minecraft_version") or props.get("parent_minecraft_version")


def cutout_calls(text):
    """[(offset, name, line index)] of every entityCutout-family call or method reference in the code of `text` (never in
    a comment; a declaration of a method of that name is not a call)."""
    out, pos = [], 0
    starts = [0] + [m.end() for m in re.finditer("\n", text)]
    import bisect
    for comment, piece in java_segments(text):
        if not comment:
            for m in CUTOUT_RE.finditer(piece):
                a, b = pos + m.start(), pos + m.end()
                ref = text[max(0, a - 2):a] == "::"
                if not ref and not re.match(r"\s*\(", text[b:b + 40]):
                    continue
                line_start = starts[bisect.bisect_right(starts, a) - 1]
                if not ref and CUTOUT_DECL.search(text[line_start:a]):
                    continue
                out.append((a, m.group(1), bisect.bisect_right(starts, a) - 1))
        pos += len(piece)
    return out


def _method_keys(lines):
    """Per line: the name of the method whose body it is in (the last method declaration above it), or None."""
    keys, cur = [], None
    for ln in lines:
        m = METHOD_DECL.match(ln)
        if m and m.group(2) not in JAVA_CONTROL and m.group(1).split()[0] not in JAVA_CONTROL \
                and not ln.rstrip().endswith(";"):
            cur = m.group(2)
        keys.append(cur)
    return keys


def _call_args(text, off, name):
    """The argument text of the call at `off` (whitespace collapsed), "::" for a method reference."""
    if text[max(0, off - 2):off] == "::":
        return "::"
    i = text.find("(", off + len(name))
    depth, j = 0, i
    while 0 <= j < len(text):
        c = text[j]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return " ".join(text[i + 1:j].split())
        elif c in "\"'":
            k = j + 1
            while k < len(text) and text[k] != c and text[k] != "\n":
                k += 2 if text[k] == "\\" else 1
            j = k
        j += 1
    return None


def cutout_align(parent, child):
    """For each call of `child` (cutout_calls order): (the parent call's index, sure) or None when no parent call
    pairs with it. SURE pairings only: the lines a line diff finds EQUAL (the names masked, so a renamed call still
    pairs) holding as many calls, or a parent call with the same argument text (unique in the enclosing method, else in
    the file). A pairing by position only -- a changed block of the same size line by line, or the same enclosing
    method in call order -- is a GUESS (sure False): it is never renamed by itself, it is listed to decide."""
    import difflib
    pc, cc = cutout_calls(parent or ""), cutout_calls(child)
    out = [None] * len(cc)
    if not pc or not cc:
        return out
    P, C = (parent or "").split("\n"), child.split("\n")
    norm = lambda l: CUTOUT_RE.sub("\0", l).strip()
    sm = difflib.SequenceMatcher(None, [norm(x) for x in P], [norm(x) for x in C], autojunk=False)
    eq, rep_, gone = {}, {}, set()
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "delete":
            gone.update(range(i1, i2))                 # the parent's lines this version no longer has
        if tag == "equal":
            eq.update({j1 + k: i1 + k for k in range(i2 - i1)})
        elif tag == "replace" and i2 - i1 == j2 - j1:
            rep_.update({j1 + k: i1 + k for k in range(i2 - i1)})
    on_p, on_c = {}, {}
    for i, c in enumerate(pc):
        on_p.setdefault(c[2], []).append(i)
    for j, c in enumerate(cc):
        on_c.setdefault(c[2], []).append(j)
    used = set()

    def by_line(m, sure):
        for line, js in on_c.items():
            ii = [i for i in on_p.get(m.get(line), []) if i not in used]
            js = [j for j in js if out[j] is None]
            if js and len(ii) == len(js) == len(on_p.get(m.get(line), [])):
                for j, i in zip(js, ii):
                    out[j] = (i, sure)
                    used.add(i)
    by_line(eq, True)
    kp, kc = _method_keys(P), _method_keys(C)
    ap = [_call_args(parent, c[0], c[1]) for c in pc]
    ac = [_call_args(child, c[0], c[1]) for c in cc]
    z = lambda name: "ZOffset" in name
    for j, c in enumerate(cc):
        # the same argument text is sure only when it is unique on BOTH sides within the same enclosing method, the
        # parent's call is still there (its line not deleted), and both are, or both are not, a ZOffset call
        k = kc[c[2]]
        if out[j] is not None or ac[j] in (None, "::", "") or not k:
            continue
        mine = [x for x in range(len(cc)) if out[x] is None and ac[x] == ac[j] and kc[cc[x][2]] == k]
        cands = [i for i in range(len(pc)) if i not in used and ap[i] == ac[j] and kp[pc[i][2]] == k]
        if len(mine) == 1 and len(cands) == 1 and pc[cands[0]][2] not in gone and z(pc[cands[0]][1]) == z(c[1]):
            out[j] = (cands[0], True)
            used.add(cands[0])
    by_line(rep_, False)
    left_p, left_c = {}, {}
    for i, c in enumerate(pc):
        if i not in used and kp[c[2]]:
            left_p.setdefault(kp[c[2]], []).append(i)
    for j, c in enumerate(cc):
        if out[j] is None and kc[c[2]]:
            left_c.setdefault(kc[c[2]], []).append(j)
    for k, js in left_c.items():
        ii = left_p.get(k, [])
        if len(ii) == len(js):
            for j, i in zip(js, ii):
                out[j] = (i, False)
    for j, pr in enumerate(out):                      # a ZOffset call never surely pairs with a plain one, nor back
        if pr and pr[1] and z(pc[pr[0]][1]) != z(cc[j][1]):
            out[j] = (pr[0], False)
    return out


def cutout_fix_text(parent, child, held=None):
    """(child with each SURELY paired call named for what its parent call meant, [(line, had, want)] renamed,
    [(line, name, why)] to decide -- a guessed pairing, or a sure one `held` keeps --, [(line, name)] with no parent
    call). held(child line text, parent line text) -> True keeps a sure rename as a decision (the cascade's: a line this
    version already had, against a parent line the merge did not change, is this version's own choice). parent None:
    the file is new on this version, every call is reported."""
    cc = cutout_calls(child)
    pc = cutout_calls(parent or "")
    pairs = cutout_align(parent, child) if parent is not None else [None] * len(cc)
    P, C = (parent or "").split("\n"), child.split("\n")
    fixes, decide, fresh, text = [], [], [], child
    for (off, name, line), pr in sorted(zip(cc, pairs), key=lambda x: -x[0][0]):
        if pr is None:
            fresh.append((line + 1, name))
            continue
        i, sure = pr
        pname = pc[i][1]
        want = CUTOUT_MEANING.get(pname, pname)
        if want == name:
            continue
        if not sure:
            decide.append((line + 1, name, f"paired by position only with the parent's {pname}( at line {pc[i][2] + 1} "
                                           f"(which means {want} here): rename it if that is its parent call"))
        elif held and held(C[line].strip(), P[pc[i][2]].strip()):
            decide.append((line + 1, name, f"its parent's {pname}( (which means {want} here) did not change, and this "
                                           f"version already had {name}( on this line: kept as this version's own choice "
                                           f"-- rename it with cutout-check --fix if it is not"))
        else:
            text = text[:off] + want + text[off + len(name):]
            fixes.append((line + 1, name, want))
    return text, fixes[::-1], decide[::-1], fresh[::-1]


def cutout_translate(below, above):
    """`above` -- a file made from `below` by rows alone (the same calls, in the same order) -- with each call named for
    what `below`'s meant. Rows never add, drop or reorder a call, so the calls pair in order; else as cutout_fix_text
    pairs them (sure pairings only)."""
    if "entityCutout" not in above:
        return above
    pc, cc = cutout_calls(below), cutout_calls(above)
    if len(pc) != len(cc):
        return cutout_fix_text(below, above)[0]
    text = above
    for (off, name, _l), (_o, pname, _pl) in sorted(zip(cc, pc), key=lambda x: -x[0][0]):
        want = CUTOUT_MEANING.get(pname, pname)
        if want != name:
            text = text[:off] + want + text[off + len(name):]
    return text


def cutout_tree(work, parent_ref, fix=False, stage=False, files=None, child_ref=None, since=None):
    """cutout_fix_text over every .java file under src/ of the checkout `work` (or of commit `child_ref`, read only) that
    names the family, against the same path at `parent_ref`. fix: written (bytes otherwise kept; staged with stage); a
    file still holding conflict markers is left for the person resolving it. since=(old parent commit, this version's
    commit before the merge) -- the cascade's and remake's: a sure rename of a line this version already had, against a
    parent line that commit already had, is held as a decision (a culling fix made on this version on purpose stays).
    -> {"files", "calls", "fixed": [(file, line, had, want)], "decide": [(file, line, name, why)], "fresh": [(file,
    line, name)], "skipped": [file]}"""
    work = pathlib.Path(work)
    if files is None:
        r = git(work, "grep", "-l", "-I", "-e", "entityCutout", *([child_ref] if child_ref else []), "--", "src")
        files = [ln.split(":", 1)[1] if child_ref else ln for ln in r.stdout.splitlines()]
    res = {"files": 0, "calls": 0, "fixed": [], "decide": [], "fresh": [], "skipped": []}
    lines_at = lambda ref, f: {x.strip() for x in (blob_at(work, ref, f) or b"").decode("utf-8", "surrogateescape").split("\n")}
    for f in sorted(x for x in files if re.match(r"^src/[^/]+/java/.+\.java$", x)):
        p = work / f
        raw = blob_at(work, child_ref, f) if child_ref else (p.read_bytes() if p.is_file() else None)
        if raw is None:
            continue
        if CONFLICT_MARK.search(raw):
            res["skipped"].append(f)
            continue
        child = raw.decode("utf-8", "surrogateescape")
        if "entityCutout" not in child:
            continue
        pb = blob_at(work, parent_ref, f) if parent_ref else None
        held = None
        if since:
            old_p, pre_c = lines_at(since[0], f), lines_at(since[1], f)
            held = lambda cl, pl, old_p=old_p, pre_c=pre_c: cl in pre_c and pl in old_p
        new, fixes, decide, fresh = cutout_fix_text(pb.decode("utf-8", "surrogateescape") if pb is not None else None,
                                                    child, held)
        res["files"] += 1
        res["calls"] += len(cutout_calls(child))
        res["fixed"] += [(f, *x) for x in fixes]
        res["decide"] += [(f, *x) for x in decide]
        res["fresh"] += [(f, *x) for x in fresh]
        if fix and not child_ref and new != child:
            p.write_bytes(new.encode("utf-8", "surrogateescape"))
            if stage:
                git(work, "add", "--", f)
    return res


def cutout_lines(res, fix):
    """One line per call a cutout check renamed (or would), per call to decide and per file it skipped."""
    out = [f"{f}:{line}: {had} -> {want} (the parent's call there {'culls' if want == 'entityCutoutCull' else 'does not cull'}"
           f"; from {CUTOUT_AT} that is {want})" + ("" if fix else " -- to fix") for f, line, had, want in res["fixed"]]
    out += [f"decide {f}:{line}: {name}( -- {why}" for f, line, name, why in res["decide"]]
    out += [f"decide {f}:{line}: {name}( has no parent line -- {CUTOUT_HINT}" for f, line, name in res["fresh"]]
    out += [f"{f} still holds conflict markers: resolve it, then run cutout-check again" for f in res["skipped"]]
    return out


def cutout_report(res, b, fix, say=print, where=""):
    """The lines a cutout check prints: the counts, each call it named (or would name), each call left to decide."""
    n_ok = res["calls"] - len(res["fixed"]) - len(res["fresh"]) - len(res["decide"])
    say(f"fork-branches: cutout-check {b}{where}: {res['calls']} entityCutout-family call(s) in {res['files']} file(s): "
        f"{n_ok} right, {len(res['fixed'])} " + ("fixed" if fix else "to fix (--fix)")
        + f", {len(res['decide'])} paired by position only or kept as this version's own (decide), {len(res['fresh'])} "
          "written on this version with no parent line (decide)")
    for ln in cutout_lines(res, fix):
        say(f"fork-branches: cutout-check: {ln}")


def cutout_check(repo, b, fix=False, say=print):
    """`cutout-check --repo DIR --branch neoforge-<v> [--fix]`: on version v's checkout (the branch checked out at DIR;
    without --fix a branch that is not checked out there is read from its commit), every entityCutout-family call
    paired with its parent version's line (the parent commit v carries: MERGE_HEAD during a merge, else v's merge-base
    with the parent branch). Not a version branch, or not across 26.1.2: nothing to check, exit 0. -> 0 nothing wrong
    (or all fixed), 1 calls to fix left (without --fix) or a file with conflict markers, 2 bad input."""
    repo = pathlib.Path(repo).resolve()
    t = b.split("neoforge-", 1)[1]
    cur = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    on = cur == b
    tip = "HEAD" if on else resolve_branch(repo, b)
    if not tip:
        say(f"fork-branches: cutout-check: no branch {b} in {repo}"); return 2
    if fix and not on:
        say(f"fork-branches: cutout-check --fix: {repo} is on {cur or '?'}, not {b}: run it in the checkout of {b}")
        return 2
    props = parse_props(reader_of_ref(repo, tip)(f"{REC}/{t}/{BRANCH_PROPS}"))
    if not props:
        say(f"fork-branches: cutout-check: {b} has no {REC}/{t}/{BRANCH_PROPS}: not a version branch, nothing to check "
            "(a single-version fork never takes the swap)")
        return 0
    below = cutout_below(props)
    if not cutout_crossing(t, below):
        say(f"fork-branches: cutout-check {b}: its parent builds {below or '?'}, so it does not cross into {CUTOUT_AT}: "
            "nothing to check")
        return 0
    pname = props.get("parent") or branch_name(below)
    mh = git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD").stdout.strip() if on else ""
    ptip = resolve_branch(repo, pname)
    if not mh and not ptip:
        say(f"fork-branches: cutout-check: no branch {pname} (the parent) in {repo}"); return 2
    pref = mh or git(repo, "merge-base", tip, ptip).stdout.strip() or ptip
    res = cutout_tree(repo, pref, fix=fix) if on else cutout_tree(repo, pref, child_ref=tip)
    cutout_report(res, b, fix, say, f" (parent {pname} at {pref[:12]})")
    return 1 if res["skipped"] or (res["fixed"] and not fix) else 0


def wt_bytes(work, f):
    """The work-tree file `f` of checkout `work` as git would store it (its clean conversion: core.autocrlf, eol and
    text attributes), so a CRLF checkout of an LF blob reads as that blob and a real CRLF edit does not."""
    sha = git(work, "hash-object", "-w", "--", f).stdout.strip()
    return git(work, "cat-file", "blob", sha, binary=True).stdout if sha else pathlib.Path(work, f).read_bytes()


def wt_put(work, f, data):
    """Stage `data` (blob bytes) as `f` and check the work-tree file out from the index again, so it takes the line
    endings this checkout's own config and attributes give it (LF under core.autocrlf=false, CRLF under true)."""
    p_ = pathlib.Path(work, f)
    p_.parent.mkdir(parents=True, exist_ok=True)
    p_.write_bytes(data)
    git(work, "add", "--", f)
    p_.unlink()                          # the index now matches the file's stat, so checkout would leave it as written
    git(work, "checkout", "--", f)


def own_conv(read, t, parent_version, props):
    """bytes -> bytes: the PARENT's text in t's names -- the rows t adds over its parent (own_table) over the code (comments
    kept), the 26.1.2 entityCutout swap by meaning (CATALOG V60) and @OnlyIn stripped as t does. Only ever applied to the
    parent's text, never to t's own: a swap row is not idempotent."""
    own = rules_of(own_table(read, t, parent_version))
    strip = props.get("strip_onlyin") == "true"
    swap = cutout_crossing(t, cutout_below(props))

    def conv(data):
        text = apply_rules_code(data.decode("utf-8", "surrogateescape"), own)
        if swap:                                   # the parent's names meant what they meant below 26.1.2 (CATALOG V60)
            text = cutout_translate(data.decode("utf-8", "surrogateescape"), text)
        return (strip_onlyin_text(text) if strip else text).encode("utf-8", "surrogateescape")
    return conv


def remake(work, t, say=print):
    """The cascade's rows-as-a-tool step for a merge a person makes by hand (`git merge <lower>` at a version boundary
    the cascade stopped at): on the checkout `work` of version t's branch, during the merge (MERGE_HEAD) or right after
    its merge commit, each .java file the merge changed is re-made as merge_up makes it -- a file both sides had from
    the rows alone (the parent's equal to its rows over the port branch it carries, t's equal to t's rows over the one
    it carried) is re-made from the port branch's new file through t's rows (a conflict there resolved); every other
    such file is merged again (git merge-file) with the parent's two sides put through the rows t adds over its parent
    (own_table, in their code, comments kept) -- written when that merge is clean, listed when it is not, and left
    alone once a person resolved it; a file t dropped stays dropped. Staged, never committed. Weekly round 2026-10-19: a hand-resolved 1.21.11 -> 26.1.2
    merge skipped this, and its fixer scripted own_table/apply_rules over 63 files. -> exit code (1: conflicts left)."""
    work = pathlib.Path(work).resolve()
    b = branch_name(t)
    cur = git(work, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if cur != b:
        say(f"fork-branches: remake: {work} is on {cur or '?'}, not {b}: run it in the checkout of {b} that holds the merge")
        return 2
    mh = git(work, "rev-parse", "-q", "--verify", "MERGE_HEAD").stdout.strip()
    if mh:
        pre, parent_ref, committed = git(work, "rev-parse", "HEAD").stdout.strip(), mh, False
    else:
        two = git(work, "rev-parse", "-q", "--verify", "HEAD^2").stdout.strip()
        if not two:
            say(f"fork-branches: remake: no merge on {b} (no MERGE_HEAD, and HEAD is not a merge commit): run it during "
                "the merge or right after its commit")
            return 2
        pre, parent_ref, committed = git(work, "rev-parse", "HEAD^1").stdout.strip(), two, True
    read_t = reader_of_ref(work, pre)
    props = parse_props(read_t(f"{REC}/{t}/{BRANCH_PROPS}"))
    if not props:
        say(f"fork-branches: remake: {b} has no {REC}/{t}/{BRANCH_PROPS}: not a version branch"); return 2
    port_name = props.get("port_branch") or branch_name(props.get("base_minecraft_version", "1.21.1"))
    port_tip = resolve_branch(work, port_name)
    if not port_tip:
        say(f"fork-branches: remake: no branch {port_name} (the port branch) in this clone"); return 2
    parent_version = props.get("parent_minecraft_version") if props.get("parent") != port_name else None
    port_new = parent_ref if parent_version is None else git(work, "merge-base", parent_ref, port_tip).stdout.strip()
    port_mb = git(work, "merge-base", pre, port_tip).stdout.strip()
    unmerged = {x for x in git(work, "diff", "--name-only", "--diff-filter=U").stdout.splitlines() if x}
    changed = {x for x in git(work, "diff", "--name-only", pre).stdout.splitlines() if x} | unmerged
    rn = read_t if any(f.startswith(REC + "/") for f in unmerged) else reader_of_root(work)
    rows_new = rows_tree(work, port_new, rn, t, chain_read(rn, t))
    rows_old = rows_tree(work, port_mb, read_t, t, chain_read(read_t, t))
    rp = reader_of_ref(work, parent_ref)
    rows_par = rows_tree(work, port_new, rp, parent_version, chain_read(rp, parent_version)) if parent_version else None
    mb_p = git(work, "merge-base", pre, parent_ref).stdout.strip()
    swap = cutout_crossing(t, cutout_below(props))
    conv = own_conv(rn, t, parent_version, props)
    remade, carried, dropped, left, kept = [], [], [], [], []
    for f in sorted(x for x in changed if re.match(r"^src/[^/]+/java/.+\.java$", x)):
        t_pre, p_new = blob_at(work, pre, f), blob_at(work, parent_ref, f)
        if t_pre is None and blob_at(work, port_mb, f) is not None:
            if (work / f).exists() or f in unmerged:
                git(work, "rm", "-q", "-f", "--", f)
            dropped.append(f)
            continue
        p_mech = parent_version is None or p_new == rows_par.get(f)
        if p_mech and t_pre == rows_old.get(f):
            new = rows_new.get(f)
            if new is None:
                if (work / f).exists() or f in unmerged:
                    git(work, "rm", "-q", "-f", "--", f)
            else:
                (work / f).parent.mkdir(parents=True, exist_ok=True)
                (work / f).write_bytes(new)
                git(work, "add", "--", f)
            remade.append(f)
            continue
        if not (work / f).is_file():
            continue
        cur = wt_bytes(work, f)
        pb = blob_at(work, mb_p, f) if mb_p else None
        if t_pre is None and pb is None and p_new is not None and cur == p_new:
            new = conv(p_new)                       # a file the parent added, taken as it is: in t's names
            if new != cur:
                wt_put(work, f, new)
                carried.append(f)
            continue
        if t_pre is None or pb is None or p_new is None:
            if CONFLICT_MARK.search(cur) or f in unmerged:
                left.append(f)
            continue
        # git merged the parent's change in the PARENT's names: merge it again with both of the parent's sides put
        # through the rows t adds (only ever applied to the parent's text, never to t's: a swap row is not idempotent),
        # unless a person already resolved the file (no markers, and not what git's own merge made)
        if not CONFLICT_MARK.search(cur) and cur != merge_file(t_pre, pb, p_new)[1]:
            kept.append(f)
            continue
        clean, merged = merge_file(t_pre, conv(pb), conv(p_new))
        if not clean:
            left.append(f)
            continue
        if merged != cur:
            wt_put(work, f, merged)
            carried.append(f)
    if swap:
        # the 26.1.2 boundary: every entityCutout-family call named for what its parent line meant (CATALOG V60) --
        # the files a person resolved too, which no row re-makes
        cutout_report(cutout_tree(work, parent_ref, fix=True, stage=True, since=(mb_p, pre) if mb_p else None), b, True, say)
    say(f"fork-branches: remake {b}: {len(remade)} file(s) the rows alone make re-made from {port_name}'s code through "
        f"{t}'s rows; {len(carried)} file(s) changed by hand carried through the rows {t} adds (code only, comments kept)"
        + (f"; {len(dropped)} dropped on {t}, kept dropped" if dropped else "")
        + (f"; {len(kept)} already resolved by hand, left as they are" if kept else "") + "; staged")
    for f in carried:
        say(f"fork-branches: remake: carried through {t}'s rows (a review row): {f}")
    # any path git still has unmerged (a modify/delete conflict has no markers; a resource or build file) is a person's
    still = sorted({x for x in git(work, "diff", "--name-only", "--diff-filter=U").stdout.splitlines() if x} - set(left))
    if still:
        say(f"fork-branches: remake: {len(still)} path(s) git still has unmerged -- resolve them (git add / git rm), then "
            f"run remake again: {', '.join(still[:6])}")
    if left or still:
        if not left:
            return 1
        say(f"fork-branches: remake: {len(left)} file(s) still hold conflict markers -- resolve them through {t}'s rows by "
            f"hand, then run remake again: {', '.join(left[:6])}")
        return 1
    say("fork-branches: remake: " + ("commit them (a follow-up commit, or git commit --amend on the merge)" if committed
                                     else "finish the merge: git commit") + f", then cascade --repo <clone> {t}..<newest>")
    return 0


def stage_checkout(repo, t, say=print, branch=None):
    """A clean tree of version t's branch to stage (createMinecraftArtifacts) and read, never committed to:
    worktree_for's checkout when it can make one; else -- the branch held by another worktree, a person's or this
    tool's own build/fork-branches/<t> of the main clone (weekly round 2026-10-19: fork-port.py's moves stage stopped on
    it) -- a DETACHED worktree at the branch's commit under build/fork-port/stage/<t>, which checks out no branch, so
    no worktree that holds one is touched (kept between runs, so its Gradle caches stay warm). -> (path, why not)."""
    repo = pathlib.Path(repo).resolve()
    if branch:          # a named branch (the port branch, which is no neoforge-<t>): always a detached stage worktree
        w, why = None, f"{branch} is the port branch"
    else:
        w, why = worktree_for(repo, t)
    if w is not None:
        return w, None
    c = resolve_branch(repo, branch or branch_name(t))
    if not c:
        return None, why
    d = repo / "build" / "fork-port" / "stage" / t
    git(repo, "worktree", "prune")
    listed = {pathlib.Path(ln[len("worktree "):]).resolve() for ln in git(repo, "worktree", "list", "--porcelain").stdout.splitlines()
              if ln.startswith("worktree ")}
    if d.is_dir() and d.resolve() not in listed:
        shutil.rmtree(d, ignore_errors=True)       # the tool's own stage dir, no longer a registered worktree: re-made
    if d.is_dir() and (d / ".git").exists():
        r = git(d, "checkout", "-q", "--detach", "--force", c)
        if r.returncode:
            return None, f"{why}; and cannot move the stage worktree {d} to {c[:12]}: {r.stderr.strip()[-200:]}"
    else:
        d.parent.mkdir(parents=True, exist_ok=True)
        git(repo, "worktree", "prune")
        r = git(repo, "worktree", "add", "--detach", str(d), c)
        if r.returncode:
            return None, f"{why}; and cannot make a detached stage worktree: {r.stderr.strip()[-300:]}"
    say(f"fork-branches: {branch or branch_name(t)} is not checked out here ({why}); staging a detached worktree at its commit "
        f"{c[:12]} instead: {d} (no branch checked out, nothing else touched)")
    return d, None


RUN_OUTPUT_NAMES = ("GATES.md", "GATES-RED.md", "RESIDUE.md", "COST.md", "TEST-ITEMS.md", "INVENTORY-CHECK.json",
                    "DRIFT.md", "DEPS.md", "REVIEW.md")


def run_output(path, t):
    """Is `path` one of the records a fork-port.py run writes into version t's .port/<t>/ (never jar content)?"""
    return path.replace("\\", "/").startswith(f"{REC}/{t}/") and path.rsplit("/", 1)[-1] in RUN_OUTPUT_NAMES \
        and path.count("/") == 2


def run_gates(work, t, gates, say=print, untaken_ok=None):
    """The no-model gates on version t's checkout: tools/fork-port.py from the measure stage with no budget.
    untaken_ok: a weekly round's frozen input, passed on (fork-port.py --untaken-ok: the authors' commits the plan does
    not take do not stop the gates at the upstream freeze)."""
    if gates == "none":
        return 0
    cmd = [sys.executable, str(ROOT / "tools/fork-port.py"), "--repo", str(work), "--target", t, "--from-stage", "measure",
           "--budget", "0", "--max-errors", "0"]
    cmd += ["--to-stage", "audit"] if gates == "compile" else ["--gates", gates]
    if untaken_ok:
        cmd += ["--untaken-ok", str(pathlib.Path(untaken_ok).resolve())]
    say(f"fork-branches: cascade: {t}: {' '.join(cmd[1:])}")
    return subprocess.run(cmd).returncode


# A merge the cascade made whose gates did not pass (red, or stopped for a hand re-apply) stays on the local branch and
# in its worktree. The next run used to see that branch already carrying its parent and report it "up to date" without
# gating it. The cascade records each such merge here (in the clone's git directory: shared by every worktree, never in
# a tree) and a later run gates it before it calls it up to date; a green gate run clears it.
UNGATED_FILE = "mmvu-cascade-ungated.json"


def _ungated_path(repo):
    d = git(repo, "rev-parse", "--git-common-dir").stdout.strip()
    p = pathlib.Path(d) if d else pathlib.Path(repo) / ".git"
    return p if p.is_absolute() else pathlib.Path(repo) / p


def ungated(repo):
    """{version: {"commit", "why"}} of the merges an earlier cascade made and did not gate green."""
    try:
        data = json.loads((_ungated_path(repo) / UNGATED_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def mark_ungated(repo, t, commit=None, why=None):
    """Record (commit given) or clear (commit None) version t's ungated merge."""
    data = ungated(repo)
    if commit:
        data[t] = {"commit": commit, "why": why or ""}
    elif t not in data:
        return
    else:
        data.pop(t)
    f = _ungated_path(repo) / UNGATED_FILE
    if data:
        f.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    else:
        f.unlink(missing_ok=True)


# On by default; MMVU_ROUND_REUSE=0 turns it off (then nothing below is read or written): a green A/B run's commit and what else its
# verdict depends on, kept beside UNGATED_FILE, so a round's resync after a records-only merge and its t_gates on a
# ci_record fork do not run Gate A/B again on a tree that run already passed (measured, round #129: ~12.5 min a
# carry-only version). Gate C and PR CI are never reused.
REUSE_ENV = "MMVU_ROUND_REUSE"
AB_GREEN_FILE = "mmvu-ab-green.json"
AB_ENV_KEYS = ("JAVA_HOME", "GRADLE_OPTS", "GRADLE_USER_HOME", "MMVU_SHARED_DIR")


def reuse_on():
    """The one reader of the flag, for this tool and round.py: on unless MMVU_ROUND_REUSE=0 (unset or 1: on)."""
    return os.environ.get(REUSE_ENV, "1") != "0"


def kit_id():
    """The migrator's committed tree (its tools are what ran the gates), or None when its checkout has changes."""
    if git(ROOT, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        return None
    return git(ROOT, "rev-parse", "--verify", "--quiet", "HEAD^{tree}").stdout.strip() or None


def ab_key(repo, t, untaken_ok):
    """What an A/B verdict depends on besides the tree: the round's frozen input by its bytes, the authors' branch tip
    the drift check reads, the migrator kit (its committed tree: the gate command's code and the one argument list both
    callers pass) and the environment the gates build with. -> a digest, or None when one of them cannot be read."""
    # Not covered, and constant within one round (the only span a record is reused across): the parent version's
    # build/mc<pv> harness logs lost_logs compares with, a parent's STUBS.json review inheritance, the Java found through
    # PATH, the contents of MMVU_SHARED_DIR (its path is in the key) and the migrator's untracked files.
    kit = kit_id()
    if not kit:
        return None
    try:
        frozen = hashlib.sha256(pathlib.Path(untaken_ok).read_bytes()).hexdigest() if untaken_ok else ""
    except OSError:
        return None
    up = upstream_of(repo, t)
    tip = git(repo, "rev-parse", "--verify", "--quiet", f"{up}^{{commit}}").stdout.strip() if up else ""
    k = {"frozen": frozen, "upstream": tip, "kit": kit,
         "env": {e: os.environ.get(e, "") for e in AB_ENV_KEYS}}
    return hashlib.sha256(json.dumps(k, sort_keys=True).encode("utf-8")).hexdigest()


def note_ab_green(repo, work, t, untaken_ok, rc):
    """After a green A/B run (fork-port.py exit rc) on version t's checkout `work`: its commit, key and exit recorded
    (not with MMVU_ROUND_REUSE=0)."""
    if not reuse_on():
        return
    key, c = ab_key(repo, t, untaken_ok), git(work, "rev-parse", "HEAD").stdout.strip()
    f = _ungated_path(repo) / AB_GREEN_FILE
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    if key and c:
        data[t] = {"commit": c, "key": key, "exit": rc}
    else:
        data.pop(t, None)
    f.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def drop_ab_green(repo, t):
    """After a red gate run at version t: its A/B green record removed, so a retry never reuses the older green."""
    f = _ungated_path(repo) / AB_GREEN_FILE
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(data, dict) and t in data:
        data.pop(t)
        f.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def records_only(path, t):
    """Can a change to `path` not change version t's A/B verdict? A file jar_relevant does not count, outside .github/
    (a CI change always runs CI) and outside .port/<t>/ but for that version's own run outputs (its other files --
    STUBS.json, logs-known-absent.txt, shipped-expect.txt -- are read by the gate run; of its outputs GATES.md and
    GATES-RED.md decide its exit, 0 or 17)."""
    return not jar_relevant(path, t) and not path.startswith(".github/") and \
        (not path.startswith(f"{REC}/{t}/") or run_output(path, t) and path.rsplit("/", 1)[-1] not in ("GATES.md", "GATES-RED.md"))


def remerge_cleared_only(repo, c, h, t):
    """Did .port/<t>/REMERGE.json between commits c and h only lose entries (a cascade decision cleared, the step
    after the merge-up's gates; measured, round #129: at 6 of 8 versions)? An entry decides only the done list
    (remerge_open: exit 18 or 0, both green to every reuse), never the build or the gates. Both forms must read."""
    p = f"{REC}/{t}/REMERGE.json"
    try:
        old, new = (jload(blob_at(repo, x, p) or b"{}").get("conflicts", []) for x in (c, h))
    except (ValueError, AttributeError):
        return False
    return isinstance(old, list) and isinstance(new, list) and all(e in old for e in new)


def ab_reusable(repo, work, t, untaken_ok, ok=(0, 17, UNDONE_EXIT)):
    """(record, None) when version t's A/B green record ({"commit", "key", "exit"}) still stands for `work`'s HEAD, else
    (None, why): MMVU_ROUND_REUSE not 0; a record for t whose exit the caller accepts (ok) with the same ab_key, the authors'
    branch fetched first (the gate run's drift check fetches it); its commit an ancestor of HEAD with only records_only
    files changed since (a merge since included; .port/<t>/REMERGE.json too when it only lost entries)."""
    if not reuse_on():
        return None, f"{REUSE_ENV}=0"
    try:
        rec = json.loads((_ungated_path(repo) / AB_GREEN_FILE).read_text(encoding="utf-8")).get(t)
    except (OSError, ValueError, AttributeError):
        rec = None
    if not isinstance(rec, dict) or not COMMIT_ID.match(str(rec.get("commit") or "")) or not rec.get("key"):
        return None, f"no A/B green record for {t}"
    if rec.get("exit") not in ok:
        return None, f"the record's exit {rec.get('exit')} is not one this step accepts ({', '.join(map(str, ok))})"
    up = info_ref(repo, t).get("upstream") or ""
    if "/" in up and git(repo, "fetch", "-q", *up.split("/", 1)).returncode:
        return None, f"cannot fetch the authors' {up}"
    key = ab_key(repo, t, untaken_ok)
    if not key or key != rec["key"]:
        return None, "the gate command, frozen input, authors' tip, migrator kit or environment differ from the record's"
    h = git(work, "rev-parse", "HEAD").stdout.strip()
    if not h or git(repo, "merge-base", "--is-ancestor", rec["commit"], h).returncode:
        return None, f"the record's commit {rec['commit'][:12]} is not an ancestor of HEAD"
    d = git(repo, "diff", "--name-only", rec["commit"], h)
    if d.returncode:
        return None, f"cannot compare with {rec['commit'][:12]}"
    bad = [f for f in d.stdout.splitlines() if f and not records_only(f, t)
           and not (f == f"{REC}/{t}/REMERGE.json" and remerge_cleared_only(repo, rec["commit"], h, t))]
    if bad:
        return None, f"{len(bad)} file(s) the gates read changed since the record, e.g. {bad[0]}"
    return rec, None


def cascade_nodes(repo, spec):
    """(port branch, [None, versions...] of TO's chain, start index, TO) for `FROM..TO`; ValueError for bad input."""
    frm, sep, to = spec.partition("..")
    if not sep or not frm or not to:
        raise ValueError(f"cascade wants FROM..TO (e.g. neoforge-1.21.1..26.3 or 1.21.3..1.21.5), not {spec!r}")
    to = to[len("neoforge-"):] if to.startswith("neoforge-") else to
    port, versions = versions_to(repo, to)
    nodes = [None] + versions
    if frm in ("port", port) or branch_name(frm) == port:      # a version-named port branch by its bare version too
        i = 0
    elif frm in versions:
        i = nodes.index(frm)
    elif frm.startswith("neoforge-") and frm[len("neoforge-"):] in versions:
        i = nodes.index(frm[len("neoforge-"):])
    else:
        raise ValueError(f"{frm} is not on {to}'s chain ({port} -> {' -> '.join(versions)})")
    return port, nodes, i, to


def needs_carry(repo, t, tref, pref, pv, port, port_tip=None):
    """Is t up to date with its parent but short of the port commit the parent carries (port_taken behind it)? Then
    the cascade still carries the authors' change to the files the parent does not carry."""
    taken = port_taken(reader_of_ref(repo, tref), t)
    if not taken:
        return False
    port_new = pref if pv is None else git(repo, "merge-base", pref, port_tip or resolve_branch(repo, port)).stdout.strip()
    return taken != port_new and git(repo, "merge-base", "--is-ancestor", taken, port_new).returncode == 0


def port_ref_refused(repo, tip, name, first, upstream=None):
    """cascade --port-ref REF: None, or why REF may not be carried. REF stands in for the port branch (a fix branch cut
    from what the lowest version took), so it must hold none of the authors' code that version has not taken -- the
    weekly round's rule when the plan does not take the authors' code. The authors' branch: --upstream, else the
    `upstream=` of that version's freeze."""
    up = None
    if upstream:
        up = next((r for r in (f"refs/remotes/{upstream}", upstream)
                   if git(repo, "rev-parse", "--verify", "--quiet", f"{r}^{{commit}}").returncode == 0), None)
        if not up:
            return f"--upstream {upstream} is not a branch this clone knows (git fetch {upstream.split('/', 1)[0]})"
    up = up or upstream_of(repo, first)
    if not up:
        return (f"cannot check that {name} carries none of the authors' code {first} has not taken: no authors' branch "
                f"(.port/{first}/{BRANCH_PROPS} upstream=, or --upstream REMOTE/BRANCH). Add it as a fetch-only remote: "
                "git remote add authors <the authors' repository URL> && git remote set-url --push authors DISABLED && "
                "git fetch authors")
    base = taken_base(repo, first, tip)
    hit = authors_in(repo, tip, base, up)
    if hit:
        return (f"{name} carries {len(hit)} commit(s) of the authors' that {first} has not taken (from "
                f"{(base or '?')[:12]}): " + ", ".join(f"{c['sha'][:12]} {c['subject'][:60]}" for c in hit[:5])
                + (" ..." if len(hit) > 5 else "") + f". Cut the fix branch from {first}'s port_taken instead "
                f"(git checkout -b fix/<id> {(base or '<port_taken>')[:12]}), or take the authors' code (the plan's box)")
    return None


def cascade(repo, spec, gates="ab", dry_run=False, say=print, runner=None, mode=None, budget=DEFAULT_BUDGET_LINES,
            out_dir=None, port_ref=None, upstream=None, _guarded=False, untaken_ok=None, head_merge=None, reuse_ab=False,
            defer_gates=None):
    """`FROM..TO`: merge FROM's branch into the next branch up TO's chain, then that one into the next, ... up to TO,
    running the no-model gates on each branch a merge changed. FROM is a version or the port branch (its name, or
    `port`). Pushes nothing.
    mode None: stop at the first conflict or red branch. mode "plan": every merge, port branch through TO, on a
    throwaway clone (no real branch changes), never stopping at a decision; the decisions grouped and classified into
    CASCADE-PLAN.json / CASCADE-PLAN.md / ISSUE.md under out_dir (default build/fork-branches/plan). mode "apply": the
    same merges on the real branches, each decision file merged without the authors' change and an open REMERGE.json
    entry (or a default the tool carries out, logged in .port/DECISIONS.md); everything else goes on, the versions
    above included; a red branch still stops. reuse_ab (round.py's resync, unless MMVU_ROUND_REUSE=0): a merge whose change
    is records-only on a tree with a standing A/B green record (ab_reusable) is not gated again. port_ref (FROM the port
    branch only): carry that commit in place of the
    port branch's tip -- a fix made on a branch cut from what the versions took, so none of the head's untaken authors'
    code goes with it (port_ref_refused). A cascade FROM a version branch carries only what that branch took (each
    merge's port commit is its merge-base with the port branch), never the head's untaken code.
    defer_gates (apply_decisions' first pass; text saying why): merge only. Nothing is regenerated or gated; each merge
    is recorded as ungated, so the pass after the decisions regenerates and gates it once, with the authors' code in.
    -> 0, 1 (stopped), 2 (bad input)."""
    repo = pathlib.Path(repo).resolve()
    try:
        port, nodes, i, to = cascade_nodes(repo, spec)
    except ValueError as e:
        say(f"fork-branches: {e}"); return 2
    port_tip = None
    if port_ref:
        if i != 0:
            say(f"fork-branches: --port-ref stands in for the port branch: the range starts at {port} (not {spec})"); return 2
        port_tip = git(repo, "rev-parse", "--verify", "--quiet", f"{port_ref}^{{commit}}").stdout.strip()
        if not port_tip:
            say(f"fork-branches: --port-ref {port_ref} is not a commit"); return 2
        why = None if _guarded else port_ref_refused(repo, port_tip, port_ref, nodes[1], upstream)
        if why:
            say(f"fork-branches: cascade --port-ref REFUSED: {why}"); return 2
    over = {}
    if not _guarded and mode != "plan-run":
        over, why = origin_sync(repo, ([port] if i == 0 and not port_tip else []) + [branch_name(t) for t in nodes[max(i, 1):]],
                                change=mode != "plan" and not dry_run, say=say)
        if why:
            say(f"fork-branches: cascade REFUSED: {why}"); return 2
    if mode == "plan":
        return cascade_plan(repo, spec, budget, out_dir, say, port_ref=port_tip, head_merge=head_merge, origin_refs=over)
    if runner is None:
        runner = (lambda w_, t_, g_, s_=print: run_gates(w_, t_, g_, s_, untaken_ok=untaken_ok)) if untaken_ok else run_gates
    rows, merged, items, mech = [], [], [], []
    resolve = {"budget": budget} if mode in ("apply", "plan-run") else None
    for k in range(i, len(nodes) - 1):
        pv, t = nodes[k], nodes[k + 1]
        pname = port if pv is None else branch_name(pv)
        pref, tref = resolve_branch(repo, pname), resolve_branch(repo, branch_name(t))
        if pv is None and port_tip:
            pname, pref = port_ref, port_tip
        if not pref or not tref:
            say(f"fork-branches: no branch {pname if not pref else branch_name(t)}"); return 2
        if git(repo, "merge-base", "--is-ancestor", pref, tref).returncode == 0 and not needs_carry(repo, t, tref, pref, pv, port, port_tip):
            earlier = ungated(repo).get(t) if mode not in ("plan", "plan-run") else None
            if earlier and git(repo, "merge-base", "--is-ancestor", earlier["commit"], tref).returncode != 0:
                mark_ungated(repo, t)        # the branch no longer carries that merge (reset by hand): nothing to gate
                earlier = None
            if not earlier:
                rows.append((t, "up to date", ""))
                continue
            what = f"merged by an earlier cascade at {earlier['commit'][:12]} and not gated green ({earlier['why']})"
            if dry_run:
                rows.append((t, f"would gate: {what}", "")); continue
            if gates == "none":
                rows.append((t, f"up to date, NOT gated: {what}", "run the cascade with --gates to gate it")); continue
            work, why = worktree_for(repo, t)
            if work is None:
                rows.append((t, "STOPPED", why)); break
            say(f"fork-branches: cascade: {t}: {what}: gating it now")
            # #368: the merge may have stopped before its remake (a red regenerate, a hand-diff stop), and a
            # "merge": "parent" path then still holds the parent's build output: remake before gating (a no-op when
            # current)
            _c, _commit, rwhy = fp().regenerate_generated(work, t, TRAILER, say=lambda x: say(f"fork-branches: cascade: {t}: {x}"))
            if rwhy:
                drop_ab_green(repo, t)
                rows.append((t, "merged earlier, RED (regenerate)", rwhy))
                say(f"fork-branches: cascade STOPPED at {t}: the generated files (.port/GENERATED.json) could not be "
                    f"remade: {rwhy} -- fix it on {branch_name(t)}, commit, then cascade {t}..{to}")
                break
            rc = runner(work, t, gates, say)          # the record stays until this run is green
            if rc not in (0, 17, UNDONE_EXIT):
                drop_ab_green(repo, t)
                rows.append((t, f"merged earlier, RED (fork-port exit {rc})", f".port/{t}/RESIDUE.md"))
                say(f"fork-branches: cascade STOPPED at {t}: still red -- start ONE fixer there (python3 tools/fork-port.py "
                    f"--repo {work} --target {t} --from-stage measure, with a budget), commit, then cascade {t}..{to}")
                break
            mark_ungated(repo, t)
            if gates == "ab":
                note_ab_green(repo, work, t, untaken_ok, rc)
            rows.append((t, f"merged earlier, gated now, gates exit {rc}", ""))
            continue
        if dry_run:
            n = git(repo, "rev-list", "--count", f"{tref}..{pref}").stdout.strip()
            rows.append((t, f"would merge {pname} ({n} commit(s))" if n != "0" else
                         "would carry the authors' change to files the parent does not carry", ""))
            continue
        work, why = worktree_for(repo, t)
        if work is None:
            rows.append((t, "STOPPED", why)); break
        ok, notes, left, pending, its, mm = merge_up_guarded(repo, work, t, pname, pref, port, pv, say, resolve,
                                                             port_tip=port_tip)
        items += its
        mech += mm
        if ok and not pending and not its and "nothing changed" in notes and \
                git(repo, "merge-base", "--is-ancestor", pref, tref).returncode == 0:
            rows.append((t, "up to date", ""))          # carried, nothing new: every untaken change already recorded
            continue
        for n in notes:
            say(f"fork-branches: cascade: {t}: {n}")

        def show_pending():
            for f, diff in pending.items():
                say(f"fork-branches: the authors' change to {f} ({pname} does not carry it, {t} changed it by hand) -- "
                    f"apply it by hand through {t}'s rows (the diff is in the port branch's names):")
                for ln in diff.splitlines():
                    say("    " + ln)
        if not ok:
            rows.append((t, "STOPPED: conflict", ", ".join((left or list(pending))[:6]) or "; ".join(notes[-1:])))
            say(f"fork-branches: cascade STOPPED at {t}: {pname} does not merge into {branch_name(t)} by itself -- "
                f"{', '.join(left[:6])}. Merge it by hand (git checkout {branch_name(t)} && git merge {pname}), resolve, "
                f"commit, put the merged data in {t}'s forms (python3 tools/port-sync.py --repo <its checkout> --data-forms), "
                f"then: python3 tools/fork-branches.py cascade --repo {repo} {t}..{to}"
                + (" -- the authors' change below reaches no merge: apply it too, or let the next cascade offer it again "
                   "(port_taken)" if pending else "") + " (or plan the whole chain first: cascade --plan, then --apply)")
            show_pending()
            break
        merged.append(t)
        if pending and resolve is None:
            rows.append((t, "STOPPED: merged, the authors' change to re-apply by hand", ", ".join(list(pending)[:6])))
            mark_ungated(repo, t, git(work, "rev-parse", "HEAD").stdout.strip(), "stopped for the authors' change by hand")
            say(f"fork-branches: cascade STOPPED at {t}: merged, but the authors' change to {', '.join(list(pending)[:6])} "
                f"reaches {t} through no merge and {t} changed the file by hand. On {branch_name(t)}: apply each diff "
                f"below through {t}'s rows, commit, remove its entry from .port/{t}/REMERGE.json (the done check lists it "
                f"until the file changes), commit, then: python3 tools/fork-branches.py cascade --repo {repo} {t}..{to}")
            show_pending()
            break
        # the authors' data files the merge brought up in the parent's forms (a 1.21.1 recipe, a 1.21 predicate): t's
        # forms, committed on their own before the gates (fork-port.py data_forms_after_merge; port-sync's step 2b)
        fp().data_forms_after_merge(work, t, TRAILER, say=lambda x: say(f"fork-branches: cascade: {t}: {x}"))
        # #368: the files the fork's build generates from its code (.port/GENERATED.json), remade from the merged tree
        # and committed on their own before the gates: a store kept from the version below is stale against this merge
        if defer_gates:
            mark_ungated(repo, t, git(work, "rev-parse", "HEAD").stdout.strip(), defer_gates)
            rows.append((t, "merged, not gated yet", defer_gates))
            continue
        if mode != "plan-run":
            _c, _commit, rwhy = fp().regenerate_generated(work, t, TRAILER, say=lambda x: say(f"fork-branches: cascade: {t}: {x}"))
            if rwhy:
                drop_ab_green(repo, t)
                rows.append((t, "merged, RED (regenerate)", rwhy))
                mark_ungated(repo, t, git(work, "rev-parse", "HEAD").stdout.strip(), f"red after the merge: regenerate: {rwhy}")
                say(f"fork-branches: cascade STOPPED at {t}: the generated files (.port/GENERATED.json) could not be "
                    f"remade: {rwhy} -- fix it on {branch_name(t)}, commit, then cascade {t}..{to}")
                break
        if gates != "none" and mode != "plan-run":
            # recorded BEFORE the gates run: a run that is killed or times out leaves the merge recorded as ungated
            mark_ungated(repo, t, git(work, "rev-parse", "HEAD").stdout.strip(),
                         "merged; its gates did not finish (killed, timed out, or still running)")
        reused = None
        if reuse_ab and gates == "ab" and mode is None and reuse_on():
            reused, why = ab_reusable(repo, work, t, untaken_ok)
            say(f"fork-branches: cascade: {t}: reused A/B from {AB_GREEN_FILE} (green at {reused['commit'][:12]}, exit "
                f"{reused['exit']}; the merge and everything since are records only)" if reused
                else f"fork-branches: cascade: {t}: A/B runs: {why}")
        rc = reused["exit"] if reused else runner(work, t, gates, say) if mode != "plan-run" else 0
        if rc not in (0, 17, UNDONE_EXIT):
            drop_ab_green(repo, t)
            rows.append((t, f"merged, RED (fork-port exit {rc})", f".port/{t}/RESIDUE.md"))
            mark_ungated(repo, t, git(work, "rev-parse", "HEAD").stdout.strip(), f"red after the merge, fork-port exit {rc}")
            say(f"fork-branches: cascade STOPPED at {t}: red after the merge -- start ONE fixer there (python3 tools/fork-port.py "
                f"--repo {work} --target {t} --from-stage measure, with a budget), commit, then cascade {t}..{to}")
            break
        if gates != "none" and mode != "plan-run":
            mark_ungated(repo, t)
            if gates == "ab" and not reused:
                note_ab_green(repo, work, t, untaken_ok, rc)
        n_open = sum(1 for x in its if not x.get("executed"))
        rows.append((t, "merged" + ("" if gates == "none" or mode == "plan-run" else f", gates exit {rc}")
                     + (f", {n_open} decision(s) open" if n_open else ""), ""))
    say("")
    say("| version | result | detail |")
    say("|---|---|---|")
    for t, res, det in rows:
        say(f"| {t} | {res} | {det or '-'} |")
    if mode in ("apply", "plan-run"):
        cascade_run_result.update(rows=rows, items=items, mech=mech, merged=merged)
    if mode == "apply":
        plan = plan_of(spec, rows, items, mech, 0.0, budget)
        write_plan(repo, plan, out_dir, say)
    if merged and mode != "plan-run":
        say(push_advice(merged, mode == "apply" or bool(untaken_ok) or ROUND_FROZEN.is_file()))
    return 1 if rows and rows[-1][1].startswith(("STOPPED", "merged, RED", "merged earlier, RED")) else 0


cascade_run_result = {}
# a weekly keep-current round's frozen input in the working directory (fork-port.py's FROZEN_DEFAULT): a round is running
ROUND_FROZEN = pathlib.Path("round/frozen.json")


def push_advice(merged, in_round):
    """The cascade's closing line for the versions it merged. Outside a round: push the branches. In a keep-current
    round (--apply, --untaken-ok, or round/frozen.json in the working directory) a version branch is never pushed
    directly: each goes up as its own work branch and PR, lowest first (keep-current, the cascade's step 3)."""
    names = [branch_name(t) for t in merged]
    if not in_round:
        return f"fork-branches: nothing was pushed: git push origin {' '.join(names)}"
    return ("fork-branches: nothing was pushed. In a keep-current round each version goes up as its own PR, lowest first, "
            "each only once the PR below it is merged and its push run green: git push origin "
            f"{names[0]}:keep-current/<date>-{merged[0]}, then open its PR into {names[0]}"
            + (f" (then {', '.join(names[1:])} the same way)" if len(names) > 1 else "")
            + "; never git push origin " + " ".join(names))


def plan_of(spec, rows, items, mech, elapsed, budget):
    """The decisions of a cascade, grouped: one per (file, authors' hunk) whatever versions it shows at."""
    groups = {}
    for it in items:
        g_ = groups.setdefault(it["id"], {"id": it["id"], "file": it["file"], "diff": it["diff"], "source": it["source"],
                                          "versions": [], "per_version": {}, "class": it["class"], "escalate": False,
                                          "default": it["default"], "choice": it["choice"], "reasoning": it["reasoning"],
                                          "executed": True})
        if it["version"] not in g_["versions"]:
            g_["versions"].append(it["version"])
        g_["per_version"][it["version"]] = {k: it.get(k) for k in ("class", "default", "choice", "reasoning", "ours",
                                                                     "inherited_from", "executed", "deferred")}
        if it.get("deferred"):
            g_["deferred"] = it["deferred"]
        g_["executed"] = g_["executed"] and bool(it.get("executed"))
        if it["escalate"]:
            g_["escalate"] = True
        if CLASS_ORDER.index(it["class"]) < CLASS_ORDER.index(g_["class"]) or (it["escalate"] and g_["class"] != "escalate"):
            g_.update({k: it[k] for k in ("class", "default", "choice", "reasoning")})
    decisions = sorted(groups.values(), key=lambda x: (not x["escalate"], x["file"]))
    for d in decisions:
        if d.get("deferred") and d.get("choice") == "keep" and not d["escalate"]:
            d["choice"] = DEFERRED + d["deferred"]        # the form --apply-decisions and /decide take back
        d["status"] = ("escalated: the owner decides (ISSUE.md)" if d["escalate"] else
                       (f"decided by the cascade: ours kept while {d['deferred']} is dropped, the authors' change a "
                        "deferred REMERGE.json entry (logged in DECISIONS.md)") if d["executed"] and d.get("deferred") else
                       "decided by the cascade (logged in DECISIONS.md)" if d["executed"] else
                       "default: the fixer agent carries it out (cascade --apply-decisions) and logs it")
    return {"tool": "tools/fork-branches.py cascade", "range": spec, "elapsed_s": round(elapsed, 3), "budget_lines": budget,
            "versions": [{"version": t, "result": res, "detail": det} for t, res, det in rows],
            "mechanical": mech, "decisions": decisions,
            "open": sum(1 for d in decisions if not d["executed"]),
            "escalated": sum(1 for d in decisions if d["escalate"])}


DECISIONS_BEGIN, DECISIONS_END = "<!-- cascade-decisions:begin -->", "<!-- cascade-decisions:end -->"


def write_plan(repo, plan, out_dir, say=print):
    """CASCADE-PLAN.json, CASCADE-PLAN.md and (with an escalated decision) ISSUE.md -- the one issue for the owner,
    with a machine-readable block --apply-decisions reads back."""
    out = pathlib.Path(out_dir) if out_dir else pathlib.Path(repo) / "build/fork-branches/plan"
    out.mkdir(parents=True, exist_ok=True)
    (out / "CASCADE-PLAN.json").write_text(json.dumps(plan, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    md = [f"# Cascade plan: {plan['range']}", "",
          f"{len(plan['mechanical'])} file(s) merged mechanically, {len(plan['decisions'])} decision(s): "
          f"{plan['escalated']} escalated to the owner, {plan['open']} open in all. Planned in {plan['elapsed_s']} s "
          "(git and the rows only, no model).", "", "| version | result |", "|---|---|"]
    md += [f"| {v['version']} | {v['result']} |" for v in plan["versions"]]
    hm = plan.get("head_merge")
    if hm:
        md += ["", (f"The head merge of {hm['ref']} could not be simulated ({hm['error']}): this is the plan of the head "
                    "as it is." if hm.get("error") else f"{hm['ref']} is in the head already." if hm.get("already") else
                    f"Planned from the head with {hm['ref']} merged into it on the throwaway clone; "
                    f"{len(hm['conflicts'])} file(s) conflict in that merge (the authors' side of each conflicting hunk "
                    "previewed; an agent ports them): " + (", ".join(f"`{c}`" for c in hm["conflicts"]) or "none") + ".")]
    for m in plan["mechanical"]:
        md.append(f"- mechanical: `{m['file']}` at {m['version']} -- {m['how']}")
    for d in plan["decisions"]:
        md += ["", f"## {d['id']}: `{d['file']}` ({d['class']}) -- {', '.join(d['versions'])}", "",
               f"- {d['status']}", f"- default: {d['default'] or '-'}; recommended choice: `{d['choice']}`",
               f"- reasoning: {d['reasoning']}", "", "The authors' change:" if d["source"] == "authors" else
               "The parent version's change:", "", "```diff", d["diff"].rstrip("\n"), "```"]
        for v, pv in d["per_version"].items():
            md += ["", f"Ours at {v}" + (f" (carried from {pv['inherited_from']})" if pv.get("inherited_from") else "") + ":",
                   "", "```java" if d["file"].endswith(".java") else "```", "\n".join((pv.get("ours") or "").splitlines()[:60]), "```"]
    (out / "CASCADE-PLAN.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    esc = [d for d in plan["decisions"] if d["escalate"]]
    issue = out / "ISSUE.md"
    if esc:
        body = [f"# Cascade {plan['range']}: {len(esc)} decision(s) for the owner", "",
                "The cascade carried the authors' new code up every version and decided everything it could (the "
                "fork-versions decision policy). These items need you: keeping the authors' design here is not feasible "
                "as is, or it costs more than the budget. Each affected file is merged without the authors' change and "
                "recorded open; every other file and version went on.", "",
                "Answer by editing `choice` in the block at the end (`take`: the authors' file through each version's "
                "rows, our change there dropped; `keep`: ours, the authors' change not taken; `patch`: a diff in the "
                "port branch's names applied at each version; `content`: the file text, per version or for all), then "
                "the agent runs `tools/fork-branches.py cascade --apply-decisions <the block saved to a file>`.", ""]
        for d in esc:
            body += [f"## {d['id']}: `{d['file']}` at {', '.join(d['versions'])}", "", f"Why it is yours: {d['reasoning']}", "",
                     "Options: `take` / `keep` / `patch` / `content`. Recommendation: " + f"`{d['choice']}`.", "",
                     "<details><summary>the authors' change</summary>", "", "```diff", d["diff"].rstrip("\n"), "```", "",
                     "</details>", ""]
            for v, pv in d["per_version"].items():
                body += [f"<details><summary>ours at {v}</summary>", "", "```", "\n".join((pv.get("ours") or "").splitlines()[:80]),
                         "```", "", "</details>", ""]
        block = {"range": plan["range"], "decisions": [{"id": d["id"], "file": d["file"], "versions": d["versions"],
                                                        "choice": d["choice"], "recommended": d["choice"], "by": "owner",
                                                        "reason": ""} for d in esc]}
        body += [DECISIONS_BEGIN, "```json", json.dumps(block, indent=1), "```", DECISIONS_END]
        issue.write_text("\n".join(body) + "\n", encoding="utf-8")
    elif issue.is_file():
        issue.unlink()
    say(f"fork-branches: cascade plan: {out / 'CASCADE-PLAN.json'} ({len(plan['decisions'])} decision(s), "
        f"{plan['escalated']} escalated" + (f"; the owner's issue body: {issue}" if esc else "") + ")")
    return out


def simulate_head_merge(clone, port, ref):
    """--head-merge: REF merged into the port branch on the throwaway clone's own ref (THE HEAD MERGE PREVIEWED): git
    merge-tree for the conflicts, again with -X theirs for the tree the preview carries, commit-tree, update-ref.
    -> {"ref", "commit", "merged", "already", "conflicts", "error"}."""
    out = {"ref": ref, "commit": None, "merged": False, "already": False, "conflicts": [], "error": None}
    head = resolve_branch(clone, port)
    up = git(clone, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").stdout.strip()
    if not head or not up:
        out["error"] = f"no commit {ref if not up else port} in the clone"
        return out
    out["commit"] = up
    if git(clone, "merge-base", "--is-ancestor", up, head).returncode == 0:
        out["already"] = True
        return out
    r = git(clone, "merge-tree", "--write-tree", "--name-only", "--no-messages", head, up)
    if r.returncode not in (0, 1) or not r.stdout.strip():
        out["error"] = f"git merge-tree: {(r.stderr or r.stdout).strip()[-200:]}"
        return out
    lines = r.stdout.splitlines()
    tree = lines[0].strip()
    out["conflicts"] = sorted({ln.strip() for ln in lines[1:] if ln.strip()})
    if r.returncode == 1:
        r = git(clone, "merge-tree", "--write-tree", "--no-messages", "-X", "theirs", head, up)
        if r.returncode not in (0, 1) or not r.stdout.strip():
            out["error"] = f"git merge-tree -X theirs: {(r.stderr or r.stdout).strip()[-200:]}"
            return out
        tree = r.stdout.splitlines()[0].strip()
    env = dict(os.environ, GIT_AUTHOR_NAME="cascade-plan", GIT_AUTHOR_EMAIL="cascade-plan@localhost",
               GIT_COMMITTER_NAME="cascade-plan", GIT_COMMITTER_EMAIL="cascade-plan@localhost")
    c = git(clone, "commit-tree", tree, "-p", head, "-p", up, "-m", f"Preview: merge {up[:12]} into {port}", env=env)
    if c.returncode or not c.stdout.strip():
        out["error"] = f"git commit-tree: {c.stderr.strip()[-200:]}"
        return out
    u = git(clone, "update-ref", f"refs/heads/{port}", c.stdout.strip())
    if u.returncode:
        out["error"] = f"git update-ref: {u.stderr.strip()[-200:]}"
        return out
    out["merged"] = True
    return out


def cascade_plan(repo, spec, budget, out_dir, say=print, port_ref=None, head_merge=None, origin_refs=None):
    """cascade --plan: the whole chain merged on a throwaway bare clone (its objects shared, its refs its own), no gates,
    nothing stopped by a decision; the real branches untouched. Writes the plan files. head_merge (a commit): merged into
    the port branch on the clone first (simulate_head_merge). origin_refs ({branch: commit}, origin_sync's): branches
    whose local ref is behind origin, read at origin's commit on the clone. -> 0, 1 (a merge could not run)."""
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="cascade-plan-") as d:
        clone = pathlib.Path(d) / "plan.git"
        r = git(repo, "clone", "-q", "--bare", "--shared", str(repo), str(clone))
        if r.returncode:
            say(f"fork-branches: cascade --plan: cannot make a throwaway clone: {r.stderr.strip()[-200:]}"); return 1
        git(clone, "fetch", "-q", str(repo), "+refs/remotes/*:refs/remotes/*")
        git(clone, "symbolic-ref", "HEAD", "refs/heads/__cascade-plan-none__")   # no branch "checked out" in the clone
        for name, c in (origin_refs or {}).items():
            git(clone, "update-ref", f"refs/heads/{name}", c)
        git(clone, "config", "user.name", git(repo, "config", "user.name").stdout.strip() or "cascade-plan")
        git(clone, "config", "user.email", git(repo, "config", "user.email").stdout.strip() or "cascade-plan@localhost")
        hm = None
        if head_merge:
            try:
                port_, _n, i0, _t = cascade_nodes(clone, spec)
                hm = simulate_head_merge(clone, port_, head_merge) if i0 == 0 else {
                    "ref": head_merge, "merged": False, "conflicts": [],
                    "error": f"{spec} does not start at the port branch {port_}"}
            except Exception as e:             # noqa: BLE001 -- fail soft: the plan of the head as it is, said
                hm = {"ref": head_merge, "merged": False, "conflicts": [], "error": f"{type(e).__name__}: {e}"[:300]}
            say(f"fork-branches: cascade --plan: the head merge of {str(hm.get('commit') or head_merge)[:12]} "
                + (f"could not be simulated ({hm['error']}): planning the head as it is" if hm.get("error") else
                   "is in the head already" if hm.get("already") else
                   f"simulated, {len(hm['conflicts'])} file(s) conflicting in it"))
        cascade_run_result.clear()
        lines = []
        rc = cascade(clone, spec, "none", say=lines.append, mode="plan-run", budget=budget, port_ref=port_ref,
                     _guarded=True)
        res = dict(cascade_run_result)
    plan = plan_of(spec, res.get("rows", []), res.get("items", []), res.get("mech", []), time.monotonic() - t0, budget)
    if hm is not None:
        plan["head_merge"] = hm
    for ln in lines:
        if ln.startswith("| ") or "STOPPED" in ln:
            say(ln.replace(str(clone), str(repo)))
    write_plan(repo, plan, out_dir, say)
    say(f"fork-branches: cascade --plan: {plan['elapsed_s']} s; no real branch changed")
    return 1 if rc == 1 else 0


def read_decisions(path):
    """The decisions JSON: a file holding it, or an issue body / comment with the cascade-decisions block."""
    text = pathlib.Path(path).read_text(encoding="utf-8")
    if DECISIONS_BEGIN in text:
        text = text.split(DECISIONS_BEGIN, 1)[1].split(DECISIONS_END, 1)[0]
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text.strip())
    data = json.loads(text)
    return data if isinstance(data, dict) else {"decisions": data}


def apply_decisions(repo, path, gates="ab", say=print, budget=DEFAULT_BUDGET_LINES, out_dir=None, runner=None,
                    untaken_ok=None, to=None):
    """cascade --apply-decisions FILE: each answer (by decision id) applied at every version whose REMERGE.json holds
    that decision, oldest first -- take (the authors' file through the version's rows), keep, patch (a diff in the port
    branch's names, through the version's rows) or content -- its entry cleared, the choice logged in that branch's
    .port/DECISIONS.md, one commit per version; then the cascade --apply over the range, which merges the commits up
    and writes the new plan (a new decision it raises goes into a follow-up ISSUE.md). Pushes nothing. -> exit code.
    Run straight after read-plan (no earlier --apply): an answer no REMERGE.json entry holds yet makes it run the
    cascade --apply first, so every decision has its entry; that first pass merges only, and the merge is regenerated and
    gated once, after the decisions are applied. A `patch` with no diff (read-plan's default for a decision
    the fixer has not written yet) is what --apply itself does with it: the file stays merged without the authors'
    change, its entry open, the version not done, until the fixer answers it with the diff (or take/keep/content).
    to: ONE hop of the block's range, the version below `to` into `to`, and only the answers `to` holds (the round's
    per-version cascade step: the versions below, merged and green by their own steps, are not touched -- their
    reviews and fixers may be working in them meanwhile)."""
    repo = pathlib.Path(repo).resolve()
    try:
        data = read_decisions(path)
    except (OSError, ValueError) as e:
        say(f"fork-branches: --apply-decisions {path}: {e}"); return 2
    spec = data.get("range") or ""
    if to:
        try:
            _p, full, _i, _t = cascade_nodes(repo, spec)
        except ValueError as e:
            say(f"fork-branches: --apply-decisions: {e}"); return 2
        to = to[len("neoforge-"):] if to.startswith("neoforge-") else to
        if to not in full[1:]:
            say(f"fork-branches: --apply-decisions --to {to}: not a version of the block's range {spec}"); return 2
        below = full[full.index(to) - 1]
        spec = f"{below or spec.partition('..')[0]}..{to}"
    else:
        below = None
    try:
        port, nodes, _i, _end = cascade_nodes(repo, spec)
    except ValueError as e:
        say(f"fork-branches: --apply-decisions: {e}"); return 2
    answers = {d["id"]: d for d in data.get("decisions", []) if d.get("id") and d.get("choice")}
    per_file = {}
    for d in answers.values():
        per_file.setdefault(d.get("file"), []).append(d)
    same = lambda ds: len({json.dumps({k: x.get(k) for k in ("choice", "patch", "content")}, sort_keys=True)
                           for x in ds}) == 1
    used = set()

    def answer_for(c, t=None):
        """The answer for a REMERGE.json entry at version t: by its id, else the one answer for its file -- an id is
        the file and the authors' diff hashed, and the plan's preview hashes before the head's own merge, so the head
        merge moves it (measured, weekly round 2026-10-30: 9 of 11 answers keyed by preview ids matched no entry).
        A file with several answers (one per group of versions) takes the one that names t: in its `versions`, or a
        key of its per-version `patch` (measured, same round: at 1.21.8 six files had two answers and none applied)."""
        a_ = answers.get(c.get("id"))
        if a_ is None:
            ds = [x for x in per_file.get(c.get("overlay"), []) if c.get("overlay")]
            if ds and not same(ds) and t:
                ds = [x for x in ds if t in (x.get("versions") or [])
                      or (isinstance(x.get("patch"), dict) and t in x["patch"])]
            a_ = ds[0] if ds and same(ds) else None
            if a_ is not None:
                say(f"fork-branches: --apply-decisions: {c.get('id')} ({c.get('overlay')}) answered by {a_['id']}, "
                    "the one answer for that file")
        if a_ is not None:
            used.add(a_["id"])
        return a_
    bad = [i for i, d in answers.items() if d["choice"] not in ("take", "keep", "patch", "content")
           and not (d["choice"].startswith(DEFERRED) and len(d["choice"]) > len(DEFERRED))]
    if bad:
        say(f"fork-branches: --apply-decisions: unknown choice for {', '.join(bad)} (take, keep, patch, content or "
            f"{DEFERRED}<dependency>)"); return 2
    _o, why = origin_sync(repo, [port] + [branch_name(t) for t in nodes[1:]], say=say)
    if why:
        say(f"fork-branches: --apply-decisions REFUSED: {why}"); return 2
    hops = [to] if to else nodes[1:]
    def held():
        return {c.get("id") for t in hops for c in remerge_entries(
            blob_at(repo, resolve_branch(repo, branch_name(t)) or "HEAD", f"{REC}/{t}/REMERGE.json"))}

    def held_files():
        return {c.get("overlay") for t in hops for c in remerge_entries(
            blob_at(repo, resolve_branch(repo, branch_name(t)) or "HEAD", f"{REC}/{t}/REMERGE.json"))}
    if to:                                  # one hop: its --apply first only while the hop is not merged yet
        lo, hi = resolve_branch(repo, branch_name(below) if below else port), resolve_branch(repo, branch_name(to))
        first = not (lo and hi and git(repo, "merge-base", "--is-ancestor", lo, hi).returncode == 0)
    else:
        first = bool(set(answers) - held() - {d["id"] for f_, ds in per_file.items() if f_ in held_files() for d in ds})
    if first:
        say(f"fork-branches: --apply-decisions: {len(set(answers) - held())} answer(s) with no REMERGE.json entry yet "
            "(no earlier --apply): running cascade --apply first")
        # merge only: until the decisions are in, a decided file is the version's own, without the authors' code that the
        # files merged around it call, so a build or gate run here is red for a reason the plan already answers (weekly
        # rounds 2026-12-23 and 2026-12-30: fixers rewrote by hand what the decisions held). The pass below gates it
        rc0 = cascade(repo, spec, gates, say=say, mode="apply", budget=budget, out_dir=out_dir, runner=runner,
                      untaken_ok=untaken_ok,
                      defer_gates="the plan's decisions are applied first" if gates != "none" else None)
        if rc0:
            say("fork-branches: --apply-decisions: the cascade --apply stopped; no decision applied"); return rc0
    done_ids, failed, waiting = set(), [], []
    for t in hops:
        tref = resolve_branch(repo, branch_name(t))
        ents = remerge_entries(blob_at(repo, tref, f"{REC}/{t}/REMERGE.json"))
        mine = [c for c in ents if answer_for(c, t) is not None]
        if not mine:
            continue
        work, why = worktree_for(repo, t)
        if work is None:
            say(f"fork-branches: --apply-decisions {t}: {why}"); return 2
        read = reader_of_root(work)
        pr = port_ref_of(repo, work, t, git(work, "rev-parse", "HEAD", check=True).stdout.strip())
        logged, cleared, deferred_ = [], [], {}
        for c in mine:
            a, f = answer_for(c, t), c["overlay"]
            choice = a["choice"]
            if choice.startswith(DEFERRED):
                # keep ours, deferred on a dependency this version drops: the entry stays, marked deferred (not counted
                # against done), and opens again when DEPS.md no longer drops the dependency
                dep = dep_named(choice[len(DEFERRED):], dropped_deps(read(f"{REC}/{t}/DEPS.md")))
                if not dep:
                    failed.append(f"{c['id']} at {t}: {choice[len(DEFERRED):]} is not a dependency {t}'s DEPS.md records "
                                  "dropped (deferred: needs one; else take, keep, patch or content)")
                    continue
                deferred_[c["id"]] = dep
                logged.append({"id": c["id"], "file": f, "version": t, "choice": f"keep (deferred on {dep})",
                               "by": a.get("by") or "?", "reasoning": a.get("reason") or c.get("reasoning", "")})
                done_ids.add(c["id"])
                continue
            if choice == "take":
                if f.endswith(".java"):
                    new = rows_tree(repo, pr, read, t, chain(work, t)).get(f)
                else:
                    new = blob_at(repo, pr, f)
                if new is None:
                    failed.append(f"{c['id']} at {t}: the authors' {f} is not on the port commit {t} carries")
                    continue
                (work / f).parent.mkdir(parents=True, exist_ok=True)
                (work / f).write_bytes(new)
            elif choice == "content":
                body = a.get("content")
                body = body.get(t) if isinstance(body, dict) else body
                if body is None:
                    failed.append(f"{c['id']} at {t}: no content for {t}"); continue
                (work / f).parent.mkdir(parents=True, exist_ok=True)
                (work / f).write_bytes(body.encode("utf-8", "surrogateescape"))
            elif choice == "patch":
                patch = a.get("patch") or ""
                patch = patch.get(t, "") if isinstance(patch, dict) else patch
                if not patch.strip():
                    waiting.append(f"{c['id']} at {t} ({f})"); done_ids.add(c["id"]); continue
                if f.endswith(".java"):
                    patch = apply_rules(patch, rules_of(chain_table(read, t, chain(work, t))))
                r = git(work, "apply", "--recount", "-", input=patch)
                if r.returncode:
                    # the change may be there already (a hand fix, an earlier run, a merge that carried it): the patch
                    # then reverse-applies cleanly, and the decision is carried, not failed
                    if git(work, "apply", "--recount", "--check", "-R", "-", input=patch).returncode:
                        failed.append(f"{c['id']} at {t}: the patch does not apply to {f}: {r.stderr.strip()[-200:]}")
                        continue
                    say(f"fork-branches: --apply-decisions {t}: {c['id']} ({f}): its patch is in the file already "
                        "(it reverse-applies): carried, the entry cleared")
                    choice = "patch (already carried)"
            git(work, "add", "-A", "--", f)
            cleared.append(c)
            logged.append({"id": c["id"], "file": f, "version": t, "choice": choice, "by": a.get("by") or "?",
                           "reasoning": a.get("reason") or c.get("reasoning", "")})
            done_ids.add(c["id"])
        if not cleared and not deferred_:
            continue
        rm = work / REC / t / "REMERGE.json"
        keep_ = [c for c in remerge_entries(rm.read_bytes() if rm.is_file() else b"") if c not in cleared]
        keep_ = [dict(c, deferred=deferred_[c["id"]], escalate=False, choice="take",
                      reason=f"deferred: {deferred_[c['id']]} is dropped at {t} (DEPS.md); ours kept, the authors' "
                             "change waits for it (an answer)") if c.get("id") in deferred_ else c for c in keep_]
        rm.write_text(json.dumps({"conflicts": keep_}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        git(work, "add", "--", rm.relative_to(work).as_posix())
        append_decisions(work, logged)
        r = git(work, "commit", "-q", "-m", f"{branch_name(t)}: cascade decisions {', '.join(sorted({x['id'] for x in logged}))}"
                f" applied\n\nLogged in .port/DECISIONS.md." + TRAILER)
        if r.returncode:
            say(f"fork-branches: --apply-decisions {t}: commit failed: {(r.stdout + r.stderr).strip()[-200:]}"); return 2
        say(f"fork-branches: --apply-decisions {t}: {len(logged)} decision(s) applied, their entries cleared")
    for x in failed:
        say(f"fork-branches: --apply-decisions: NOT applied: {x}")
    if waiting:
        say(f"fork-branches: --apply-decisions: left open, `patch` with no diff (the default's patch is the fixer's to "
            f"write: the authors' diff is in the entry and CASCADE-PLAN.md): {', '.join(waiting)}. Answer each with its "
            "`patch` (or take/keep/content) and run --apply-decisions again; until then that version is not done")
    missing = sorted(set(answers) - done_ids - used) if not to else []   # one hop: the other versions' answers are theirs
    if missing:
        say(f"fork-branches: --apply-decisions: no open entry holds {', '.join(missing)} (answered already, or a stale block)")
    say("fork-branches: --apply-decisions: merging the decisions up and re-planning (cascade --apply)")
    rc = cascade(repo, spec, gates, say=say, mode="apply", budget=budget, out_dir=out_dir, runner=runner,
                 untaken_ok=untaken_ok)
    return 1 if failed or rc else 0


def review_authors(repo, rng, reviewer, note, verdict="ok", say=print):
    """One review of the authors' change between two port branch commits (`A..B`), recorded as a row of
    .port/AUTHORS-REVIEWS.md on every version branch (one commit each): a version whose only reviewed-input change
    since its REVIEW.md commit is that change through its rows (no file of it a review row) stays reviewed by it."""
    repo = pathlib.Path(repo).resolve()
    a, sep, b = rng.partition("..")
    ca, cb = (git(repo, "rev-parse", "--verify", "--quiet", f"{x}^{{commit}}").stdout.strip() for x in (a, b))
    if not sep or not ca or not cb or verdict not in ("ok", "not-ok") or not reviewer.strip():
        say("fork-branches: review-authors wants --range A..B (two commits), --reviewer and --verdict ok|not-ok"); return 2
    dg = authors_digest(repo, ca, cb)
    row = f"| {dg} | {ca[:12]}..{cb[:12]} | {verdict} | {reviewer.replace('|', '/')} | {note.replace('|', '/')} |\n"
    for t in sorted(version_branches(repo), key=mc_key):
        work, why = worktree_for(repo, t)
        if work is None:
            say(f"fork-branches: review-authors {t}: {why}"); return 2
        p = work / REC / "AUTHORS-REVIEWS.md"
        text = read_file(p) or ("# Reviews of the authors' change (tools/fork-branches.py review-authors; append-only)\n\n"
                                "| digest | port range | verdict | reviewer | note |\n|---|---|---|---|---|\n")
        if dg in text:
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + row, encoding="utf-8")
        git(work, "add", "--", p.relative_to(work).as_posix())
        git(work, "commit", "-q", "-m", f"{branch_name(t)}: review of the authors' change {ca[:12]}..{cb[:12]}" + TRAILER)
    say(f"fork-branches: review-authors: {ca[:12]}..{cb[:12]} ({verdict}) recorded on every version branch")
    return 0


def authors_digest(repo, a, b):
    return hashlib.sha256(git(repo, "diff", a, b, "--", "src", binary=True).stdout).hexdigest()[:24]


CHANGE_REVIEWS = "CHANGE-REVIEWS.md"     # .port/CHANGE-REVIEWS.md: one reviewed change to one file, by content


def blob_id(repo, ref, path, root=None):
    """The blob id of `path` at `ref` (root: a checkout whose working file counts instead), "-" when absent."""
    if root is not None:
        f = pathlib.Path(root) / path
        if not f.is_file():
            return "-"
        return git(repo, "hash-object", "--", str(f)).stdout.strip() or "?"
    r = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}:{path}")
    return r.stdout.strip() if r.returncode == 0 else "-"


def change_reviews(root):
    """{(path, before, after): where} from .port/CHANGE-REVIEWS.md, its `ok` rows only."""
    out = {}
    for ln in read_file(pathlib.Path(root) / REC / CHANGE_REVIEWS).splitlines():
        cells = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(cells) >= 5 and cells[3] == "ok" and re.fullmatch(r"[0-9a-f]{40}|-", cells[1]) \
                and re.fullmatch(r"[0-9a-f]{40}|-", cells[2]):
            out[(cells[0].strip("`"), cells[1], cells[2])] = cells[4]
    return out


def change_reviewed(repo, root, ch, c, ref, work):
    """Is every file in `ch` changed from commit c to ref exactly as a change a fresh review passed on another version
    -- the same file before and the same file after (.port/CHANGE-REVIEWS.md)? The round's own fix carried up a
    ladder is then reviewed once, where it was made (measured, weekly round 2026-10-27: eight dependent versions each
    took a fresh review of the same file change). -> where it was reviewed, or None."""
    rows = change_reviews(root)
    if not rows:
        return None
    where = []
    for f in ch:
        key = (f, blob_id(repo, c, f), blob_id(repo, ref, f, root if work else None))
        if key not in rows:
            return None
        where.append(rows[key])
    return ", ".join(sorted(set(where)))


def add_change_reviews(repo, root, files, before, where):
    """Rows for `files` changed from `before` to the checkout at `root` (a review passed on them there), appended to
    .port/CHANGE-REVIEWS.md (a union record across the ladder). -> rows added."""
    f = pathlib.Path(root) / REC / CHANGE_REVIEWS
    have = read_file(f)
    rows = change_reviews(root)
    add = []
    for p in sorted(files):
        key = (p, blob_id(repo, before, p), blob_id(repo, "HEAD", p, root))
        if key not in rows and "?" not in key:
            add.append(f"| `{p}` | {key[1]} | {key[2]} | ok | {where} |")
    if not add:
        return 0
    head = "" if have.strip() else (
        "# Changes reviewed once\n\nA change to one file a fresh review passed: a version branch whose reviewed inputs "
        "changed only by these\nexact changes (the same file before, the same file after) keeps its REVIEW.md "
        "(tools/fork-branches.py\ncommit_current). Written by the keep-current round driver; a union record.\n\n"
        "| file | before | after | verdict | reviewed at |\n|---|---|---|---|---|\n")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text((have.rstrip("\n") + "\n" if have.strip() else head) + "\n".join(add) + "\n", encoding="utf-8")
    return len(add)


def authors_reviewed(repo, root, t, c, ref):
    """Is the change since commit c the authors' change through the rows only, with one review of it on record
    (AUTHORS-REVIEWS.md)? -> the range when so, else None."""
    pa, pb = port_ref_of(repo, root, t, c), port_ref_of(repo, root, t, ref)
    if not pa or not pb or pa == pb:
        return None
    dg = authors_digest(repo, pa, pb)
    for ln in read_file(pathlib.Path(root) / REC / "AUTHORS-REVIEWS.md").splitlines():
        cells = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(cells) >= 4 and cells[0] == dg and cells[2] == "ok" and cells[3]:
            return f"{pa[:12]}..{pb[:12]}"
    return None


def write_test_items(repo, t, sv=None):
    """.port/<t>/TEST-ITEMS.md on version t's checkout: what a person must look at on this version because no gate
    judges it (no model): each STUBS.json entry, each file changed from the parent branch (flagged mixin / client),
    each dependency DEPS.md says was dropped, a preview version, and each base behaviour item that is not the same
    here. Rewritten only when it changed. -> (count, None) or (None, why)."""
    repo = pathlib.Path(repo).resolve()
    try:
        files = root_files(repo, repo, True)
        items = review_items(repo, repo, t, "HEAD", True, files, set() if sv else None, sv=sv)
        lines = ([f"# Manual-test items: Minecraft {t}", "",
                  "Generated by tools/fork-branches.py check-done on the single-version fork (no model): what a person",
                  f"must look at in this change (since {sv[:12]}) because no gate judges it.", ""] if sv else
                 [f"# Manual-test items: Minecraft {t}", "",
                 "Generated by tools/fork-port.py on the version branch (no model): what a person must look at on this",
                 "version because no gate judges it. The fork-versions skill's step 11 turns them into the test plan.", ""])
        n = 0
        for kind, f in items:
            if kind == "renames":
                continue
            text = files.get(f, b"").decode("utf-8", "replace")
            flags = [x for x, hit in (("mixin", "@Mixin" in text), ("client", "/client/" in f or "net.minecraft.client" in text)) if hit]
            lines.append(f"- {'stub' if kind == 'stub' else 'changed' if kind == 'changed' else kind}: `{f}`"
                         + (f" ({', '.join(flags)})" if flags else ""))
            n += 1
        for row in read_file(rec_dir(repo, t) / "DEPS.md").splitlines():
            if row.startswith("|") and re.search(r"\|\s*(?:excluded|dropped)\b", row, re.I):
                lines.append(f"- dropped-dep: {row.strip()[:200]}"); n += 1
        if info(repo, t).get("preview") == "true":
            lines.append("- preview: this version is a preview (never published)"); n += 1
        li = _mod("layer_inventory_fb", "layer-inventory.py")
        _c, rep, _l = li.check_branch(repo, repo, t, set() if sv else None, files=files,
                                      inv=li.inventory_of_commit(repo, sv) if sv else None)
        for r in (rep or {}).get("items", []):
            if r.get("status") != "same":
                lines.append(f"- behaviour: `{r['id']}` ({r.get('status')}: {str(r.get('detail', ''))[:160]})"); n += 1
    except Exception as e:      # noqa: BLE001 -- a broken plan is a stop with its reason, never a silent pass
        return None, f"{type(e).__name__}: {e}"[:300]
    if not n:
        lines.append("- none: no stub, changed file, dropped integration or behaviour change applies to this version")
    text = "\n".join(lines) + "\n"
    f = rec_dir(repo, t) / "TEST-ITEMS.md"
    if read_file(f) != text:
        f.write_text(text, encoding="utf-8")
    return n, None


# ---------------------------------------------------------------- a new version branch


def post_merge_fill(pm, v):
    """#325: a post_merge entry's template filler at version v -- `{mc}` and the version's `values` -> fill(text);
    a `{key}` with no value raises ValueError naming it."""
    vals = {"mc": v, **((pm.get("values") or {}).get(v) or {})}

    def fill(c):
        def one(m):
            if m.group(1) not in vals:
                raise ValueError(f"the fork's post_merge command `{' '.join(pm['run'])}` names {{{m.group(1)}}}, which "
                                 f"has no value at {v} (its `values`)")
            return str(vals[m.group(1)])
        return re.sub(r"\{(\w+)\}", one, c)
    return fill


def parse_source(text):
    """A vendored component's source record (#325): a JSON object, or `key = value` / `key: value` lines -> {key: value}."""
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return {str(k): str(v) for k, v in obj.items()}
    except ValueError:
        pass
    out = {}
    for ln in text.splitlines():
        m = re.match(r"\s*([\w.-]+)\s*[=:]\s*(.*?)\s*$", ln)
        if m and not ln.lstrip().startswith("#"):
            out[m.group(1)] = m.group(2)
    return out


def source_moved(repo, ref_at, src, fill):
    """Has the upstream a post_merge command vendors from moved past the commit the version's source record names
    (#325)? `src`: {"file": the record's path, "repo_key", "commit_key": its keys, "ref": the upstream ref, templated by
    `fill`}; the record read at git ref `ref_at`. -> (moved?, why). An unreadable record or an unreachable upstream is
    not a move: it is said, and nothing runs for it. The round's mergeup and the Tuesday plan both ask this."""
    r = git(repo, "show", f"{ref_at}:{src['file']}")
    if r.returncode:
        return False, f"no {src['file']} on {ref_at}"
    rec = parse_source(r.stdout)
    url, have = rec.get(src["repo_key"]), rec.get(src["commit_key"])
    if not url or not have:
        return False, f"{src['file']} names no {src['repo_key'] if not url else src['commit_key']}"
    ref = fill(src["ref"])
    ls = git(repo, "ls-remote", url, ref)
    tip = (ls.stdout.split() or [""])[0] if not ls.returncode else ""
    if not tip:
        return False, f"{ref} not found at {url}"
    if tip.startswith(have) or have.startswith(tip):
        return False, f"{ref} is still at {have[:12]}"
    return True, f"{ref} moved {have[:12]} -> {tip[:12]}"


def version_branches(repo):
    """{version: commit} of every version branch in the clone (local first, then origin's)."""
    out = {}
    for pat in ("refs/heads/neoforge-*", "refs/remotes/origin/neoforge-*"):
        for line in git(repo, "for-each-ref", "--format=%(refname:short) %(objectname)", pat).stdout.splitlines():
            name, c = line.rsplit(" ", 1)
            v = name.split("neoforge-", 1)[1]
            if v not in out and git(repo, "cat-file", "-e", f"{c}:{REC}/{v}/{BRANCH_PROPS}").returncode == 0:
                out[v] = c
    return out


def shared_helpers_for(versions_, mv_pkg, modid, build_text):
    """{rel path under src/main/java: text} of the shared library's helper classes for `versions_` (nearest first:
    the nearest version's copy wins), placeholders filled; a helper whose `// REQUIRES: <token>` the build does not
    name is left out."""
    pool = {}
    for v in reversed(versions_):
        d = shared_dir() / v / "java"
        for f in sorted(d.glob("*.java")) if d.is_dir() else []:
            text = f.read_text(encoding="utf-8")
            if any(n not in build_text for n in re.findall(r"(?m)^// REQUIRES: (\S+)", text)):
                continue
            pool[f"{mv_pkg.replace('.', '/')}/{f.name}"] = text.replace("@MVPKG@", mv_pkg).replace("@MODID@", modid)
    return pool


def used_helpers(pool, java_texts):
    """The helpers of `pool` the tree uses, transitively."""
    text = "\n".join(java_texts)
    fqn = lambda rel: rel[:-5].replace("/", ".")
    added, changed = {}, True
    while changed:
        changed = False
        for rel, body in pool.items():
            if rel in added:
                continue
            name = rel.rsplit("/", 1)[-1][:-5]
            if fqn(rel) in text or (fqn(rel).rsplit(".", 1)[0] + ".*") in text or f"MV-REQUIRES: {name}" in text:
                added[rel] = body
                text += "\n" + body
                changed = True
    return added


def helper_plan(versions_, mv_pkg, modid, files, cur, listed, add_only=False, absent_before=None):
    """What the helper step does on a tree, written nowhere: each helper of `versions_`' library the tree `cur`
    ({path: bytes}) uses (transitively) is installed; one installed and unedited since (its blob in `listed`, the
    .port/<t>/shared-helpers.txt map) follows the library's copy (add_only: left as it is, and one `absent_before(dest)`
    says arrived as the library's copy -- carried in by a merge -- listed as installed); the fork's own class of that
    name, or an edited helper, is left alone. `files`: the build files ({path: bytes}, build.gradle/gradle.properties
    read for `// REQUIRES:`). -> ({dest: library bytes} to write, {dest: blob} the new listing,
    [(dest, "edited"|"own", library bytes)] left alone)."""
    build_text = files.get("build.gradle", b"").decode("utf-8", "replace") + files.get("gradle.properties", b"").decode("utf-8", "replace")
    pool = shared_helpers_for(sorted(set(versions_), key=mc_key, reverse=True), mv_pkg, modid, build_text)
    java = [d.decode("utf-8", "replace") for p, d in cur.items() if p.startswith("src/main/java/") and p.endswith(".java")]
    writes, lines, kept = {}, dict(listed), []
    for rel, body in used_helpers(pool, java).items():
        dest = f"src/main/java/{rel}"
        data = body.encode("utf-8")
        if dest in cur and (add_only or listed.get(dest) != hash_blobs({dest: cur[dest]})[dest]):
            if add_only and cur[dest] == data and dest not in listed and absent_before and absent_before(dest):
                lines[dest] = hash_blobs({dest: data})[dest]      # carried in by a merge, as installed: listed here too
            if cur[dest] != data and not add_only:   # the fork's own class of that name, or an edited helper: left alone, said
                kept.append((dest, "edited" if dest in listed else "own", data))
            continue
        if cur.get(dest) != data:
            writes[dest] = data
        lines[dest] = hash_blobs({dest: data})[dest]
    return writes, lines, kept


def helper_listing(lines):
    return ("# shared-library helpers as installed (path blob): tools/fork-branches.py\n"
            + "".join(f"{k} {v}\n" for k, v in sorted(lines.items()))).encode("utf-8")


def helper_pass(repo, work, t, versions_, mv_pkg, modid, files, say=print, who="sync-shared", add_only=False, pre=None):
    """The shared-library helpers on the checkout `work` of version t (helper_plan, carried out): each helper of
    `versions_`' library the tree uses (transitively) is installed; one installed and unedited since follows the
    library's copy (add_only: left as it is, and one the commit `pre` lacks that arrived as the library's copy --
    carried in by a merge -- listed as installed); the fork's own class of that name, or an edited helper, is left
    alone and said. .port/<t>/shared-helpers.txt kept in step. `files`: the tree's build files ({path: bytes},
    build.gradle/gradle.properties read for `// REQUIRES:`). -> the paths written (not staged)."""
    changed = []
    listed = helper_blobs(work, t)
    cur = root_files(repo, work, True)
    writes, lines, kept = helper_plan(versions_, mv_pkg, modid, files, cur, listed, add_only,
                                      (lambda dest: blob_at(repo, pre, dest) is None) if pre else None)
    for dest, kind, _data in kept:
        say(f"fork-branches: {who} {t}: {dest} "
            + ("was edited since it was installed" if kind == "edited" else "is the fork's own class, not the installed helper")
            + ": left alone (the library's copy differs; merge it by hand if wanted)")
    for dest, data in writes.items():
        (work / dest).parent.mkdir(parents=True, exist_ok=True)
        (work / dest).write_bytes(data); changed.append(dest)
    if lines != listed:
        (work / REC / t / "shared-helpers.txt").write_bytes(helper_listing(lines))
        changed.append(f"{REC}/{t}/shared-helpers.txt")
    return changed


# ---------------------------------------------------------------- which versions: templates/fork-layer/versions.json

VERSIONS = ROOT / "templates/fork-layer/versions.json"


def versions_table():
    """templates/fork-layer/versions.json: the base, and per Minecraft line its NeoForge, Java, GeckoLib and whether
    it is targeted (only lines with a STABLE NeoForge are; a beta-only line is skipped with the reason recorded)."""
    return json.loads(VERSIONS.read_text(encoding="utf-8"))


def version_line(mc):
    return next((l for l in versions_table()["lines"] if l["mc"] == mc), None)


# neo_line, neo_of and newest_stable live in tools/neoversion.py (the CI kit carries layer-deps.py, which needs them,
# but not this file); imported here so `fork-branches.py`'s callers keep reading them from this module.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from neoversion import neo_line, neo_of, newest_stable  # noqa: E402


def versions_cmd(refresh=False, say=print):
    """`versions`: the targeted lines; with --refresh, the newest stable NeoForge per line from the NeoForge maven,
    and any stable line versions.json lacks."""
    tbl = versions_table()
    if not refresh:
        for l in tbl["lines"]:
            say(f"{l['mc']:8} {l['neo'] or '-':10} {'target' if l['stable'] else 'skipped: ' + l['skip']}")
        return 0
    import urllib.request
    url = "https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml"
    newest = newest_stable(urllib.request.urlopen(url, timeout=30).read().decode("utf-8"))
    for l in tbl["lines"]:
        say(f"{l['mc']:8} recorded {l['neo'] or '-':10} newest stable on maven: {newest.get(l['mc'], 'none (beta only)')}"
            + (f"   skipped: {l['skip']}" if l.get("skip") else ""))
    known = {l["mc"] for l in tbl["lines"]}
    for mc in sorted(set(newest) - known, key=mc_key):
        if mc_key(mc) > mc_key(tbl["base"]):
            say(f"{mc:8} NOT IN versions.json: newest stable on maven {newest[mc]} -- add a line for it")
    return 0


def toml_ranges(target, neo):
    """(minecraft, neoforge) mods.toml version ranges for a version: one NeoForge line each.
    1.21.N: [1.21.N,1.21.N+1) and [21.N,21.N+1). 26.x: every Minecraft release is its own NeoForge line, so both
    ranges stop at the next patch release: [26.2,26.2.1) and [26.1.2,26.1.3)."""
    parts = [int(x) for x in target.split(".")]
    if parts[0] >= 26:
        nxt = ".".join(map(str, parts[:2] + [parts[2] + 1 if len(parts) > 2 else 1]))
        return f"[{target},{nxt})", f"[{target},{nxt})"
    nxt = ".".join(map(str, parts[:-1] + [parts[-1] + 1])) if len(parts) == 3 else f"{target}.1"
    major, minor = neo.split(".")[:2]
    return f"[{target},{nxt})", f"[{major}.{minor},{major}.{int(minor) + 1})"


def substitute_line(s):
    """`group:name=group:name:version` as a branch.properties line. The key's ':' is escaped: java.util.Properties
    (branch.gradle reads the file with it) ends a key at the first unescaped ':' as well as '=', so an unescaped
    `substitute.a:b=a:c:1` would load as key `substitute.a`."""
    k, _, v = s.partition("=")
    return f"{k.replace(':', chr(92) + ':')}={v}"


def helper_span(props, t):
    """The shared-library versions whose helpers a version branch at t may carry: above the port branch's own version
    (branch.properties' base_minecraft_version, #262) up to t -- a port branch made at 1.21.8 already has every lower
    version's API, so 1.21.2..1.21.8's helpers are not its."""
    base = props.get("base_minecraft_version") or "1.21.1"
    return sorted({v for v in os.listdir(shared_dir()) if (shared_dir() / v).is_dir() and re.match(r"^\d+(\.\d+)+$", v)
                   and mc_key(base) < mc_key(v) <= mc_key(t)}, key=mc_key)


def base_keys(pp, base_mc, port_mc, t):
    """branch.properties' base_minecraft_version and harness_base for a new version branch (#262): a child of a version
    branch inherits both; the first one from the port branch writes the port branch's own version as
    base_minecraft_version when it builds a later line than the table's base (below t), and then harness_base=<the
    table's base>, so Port CI keeps the gate harness it used before. -> [lines]."""
    if pp:
        out = [f"base_minecraft_version={pp.get('base_minecraft_version', base_mc)}"]
        return out + ([f"harness_base={pp['harness_base']}"] if pp.get("harness_base") else [])
    if version_line(port_mc) and mc_key(base_mc) < mc_key(port_mc) < mc_key(t):
        return [f"base_minecraft_version={port_mc}", f"harness_base={base_mc}"]
    return [f"base_minecraft_version={base_mc}"]


def add_target(repo, t, parent=None, allow_undone_parent=False, port_branch=None, say=print):
    """Make version branch neoforge-<t> from its parent's (the nearest lower version branch, or --parent, else the port
    branch): its versions from templates/fork-layer/versions.json written into gradle.properties, branch.properties
    and the mods.toml ranges; the shared library of every targeted version above the parent up to t applied -- its
    rows over the source (a file the rows alone made at the parent is re-made from the port branch through t's
    whole chain, any other through the rows t adds), its helper classes the tree uses, its access-transformer lines;
    @OnlyIn stripped from 1.21.6. Refused (exit 18, nothing written) while the parent version is not done, unless
    allow_undone_parent (recorded). Plumbing only: no checkout is touched. -> exit code."""
    repo = pathlib.Path(repo).resolve()
    ln = version_line(t)
    if ln is None or not ln.get("stable"):
        say(f"fork-branches: {t} is not a targeted line of templates/fork-layer/versions.json"
            + (f": {ln['skip']}" if ln and ln.get("skip") else "")); return 2
    if resolve_branch(repo, branch_name(t)):
        say(f"fork-branches: {branch_name(t)} exists already"); return 2
    have = version_branches(repo)
    base_mc = versions_table()["base"]
    pb = port_branch or (parse_props(reader_of_ref(repo, next(iter(have.values())))(f"{REC}/{next(iter(have))}/{BRANCH_PROPS}"))
                         .get("port_branch") if have else None) or branch_name(base_mc)
    if parent in ("port", pb):
        parent = None                                   # a jump from the port branch itself
    elif parent is None:
        lower = sorted((v for v in have if mc_key(v) < mc_key(t)), key=mc_key)
        parent = lower[-1] if lower else None
    elif parent not in have:
        say(f"fork-branches: --parent {parent}: no version branch {branch_name(parent)}"); return 2
    start = have.get(parent) if parent else resolve_branch(repo, pb)
    if not start:
        say(f"fork-branches: no branch {branch_name(parent) if parent else pb}"); return 2
    if parent and not resolve_branch(repo, pb):
        say(f"fork-branches: no port branch {pb} (no version branch's {BRANCH_PROPS} names port_branch=): "
            "pass --port-branch <the port branch>"); return 2
    allowed = ""
    if parent:
        why = target_done(repo, parent)
        if why and not allow_undone_parent:
            say(f"fork-branches: REFUSED {t}: the version it stands on, {parent}, is not done:")
            for w in why[:12]:
                say(f"  - {w}")
            say(f"fork-branches: finish {parent} first (python3 tools/fork-port.py --repo {repo} --target {parent} --check-done), "
                "or for development only pass --allow-undone-parent (recorded)")
            return UNDONE_EXIT
        if why:
            allowed = f"{parent} {datetime.date.today().isoformat()}: {why[0][:160]}"
    files = {p: d for p, d in ref_files(repo, start).items() if not head_only(p)}   # the head's ledger stays there
    modes = {p: m for p, (m, _b) in tree_entries(repo, start).items()}
    port_now = git(repo, "merge-base", start, resolve_branch(repo, pb)).stdout.strip() if parent else start
    pp = parse_props(files.get(f"{REC}/{parent}/{BRANCH_PROPS}", b"").decode("utf-8", "surrogateescape")) if parent else {}
    gp = parse_props(files.get("gradle.properties", b"").decode("utf-8", "surrogateescape"))      # often ISO-8859-1
    toml = next((files[p] for p in sorted(files) if p.endswith("META-INF/neoforge.mods.toml") and p.startswith("src/")), b"")
    modid = (re.search(rb'(?m)^\s*modId\s*=\s*"([^"]+)"', toml) or [None, gp.get("mod_id", "").encode("utf-8", "surrogateescape")])[1].decode("utf-8", "replace")
    first = next((files[p] for p in sorted(files) if p.startswith("src/main/java/") and p.endswith(".java")), b"")
    pkg = re.search(rb"(?m)^package\s+([\w.]+)\s*;", first)
    mv_pkg = pp.get("mv_package") or ".".join((pkg.group(1).decode("utf-8", "replace").split(".") if pkg else ["mv"])[:2]) + ".mv"
    order = [l["mc"] for l in versions_table()["lines"] if l.get("stable")]
    # A jump from the port branch starts at the Minecraft version the port branch itself builds: a port branch made
    # at a later line than the table's base already has every lower version's API, and applying those lower
    # libraries' rows over it rewrites code that is already right (getString(k).ifPresent ->
    # getStringOr(k, "").ifPresent, which does not compile).
    port_mc = gp.get("minecraft_version", "").strip()
    lo = parent or (port_mc if version_line(port_mc) and mc_key(base_mc) < mc_key(port_mc) < mc_key(t) else base_mc)
    new_versions = [v for v in order if mc_key(lo) < mc_key(v) <= mc_key(t)][::-1]        # nearest first
    neo = ln["neo"]
    mc_range, neo_range = toml_ranges(t, neo)
    props = {"prop.minecraft_version": t, "prop.neo_version": neo}
    if ln.get("geckolib") and "geckolib_version" in gp:
        props["prop.geckolib_version"] = ln["geckolib"]
    keys = [f"toml.minecraft={mc_range}", f"toml.neoforge={neo_range}", f"java_version={ln.get('java', 21)}"]
    if ln.get("nfrt"):
        keys.append(f"nfrt_version={ln['nfrt']}")
    if ln.get("geckolib_group") and "geckolib_version" in gp:
        old = f"software.bernie.geckolib:geckolib-neoforge-{t}"
        keys.append("substitute." + substitute_line(f"{old}={ln['geckolib_group']}:geckolib-neoforge-{t}:{ln['geckolib']}"))
    strip = mc_key(t) >= mc_key("1.21.6")
    if strip:
        keys.append("strip_onlyin=true")
    head = [f"# Version branch {branch_name(t)} (tools/fork-branches.py add-target): Minecraft {t} on NeoForge {neo}.",
            f"minecraft_version={t}", f"branch={branch_name(t)}", f"parent={branch_name(parent) if parent else pb}"]
    if parent:
        head.append(f"parent_minecraft_version={parent}")
    head += [f"port_branch={pb}", *base_keys(pp, base_mc, port_mc, t), f"mv_package={mv_pkg}", f"port_taken={port_now}"]
    for k in ("upstream", "upstream_commit", "library"):
        if pp.get(k):
            head.append(f"{k}={pp[k]}")
    head += [f"{k}={v}" for k, v in sorted(pp.items()) if k.startswith("library.")]
    head += [f"{k}={v}" for k, v in props.items()] + keys
    if allowed:
        head.append(f"allowed_undone_parent={allowed}")
    rd, rd_parent = f"{REC}/{t}", f"{REC}/{parent}"
    sub = lambda x: x.replace("@MVPKG@", mv_pkg).replace("@MODID@", modid)
    sections = [f"# ---- shared {v}\n" + sub((shared_dir() / v / "renames.tsv").read_text(encoding="utf-8"))
                for v in new_versions if (shared_dir() / v / "renames.tsv").is_file()]
    inherited = files.get(f"{REC}/{parent}/shared-renames.tsv", b"").decode("utf-8", "surrogateescape") if parent else ""
    files[f"{rd}/{BRANCH_PROPS}"] = ("\n".join(head) + "\n").encode("utf-8")
    files[f"{rd}/renames.tsv"] = f"# {t}: from<TAB>to (plain type, member:, re:) -- see prepare-sources.py\n".encode("utf-8")
    shared_text = "\n".join(sections + ([inherited.rstrip("\n")] if inherited.strip() else [])) + "\n"
    if shared_text.strip():
        files[f"{rd}/shared-renames.tsv"] = shared_text.encode("utf-8")
    read = lambda p: files[p].decode("utf-8", "surrogateescape") if p in files else ""
    ch = [t] + (chain_read(read, parent) if parent else [])
    rows_t = rows_tree(repo, port_now, read, t, ch, strip=strip)
    rows_p = rows_tree(repo, port_now, read, parent, chain_read(read, parent)) if parent else None
    own = rules_of(own_table(read, t, parent))
    remade = moved = 0
    for path in [p for p in files if re.match(r"^src/[^/]+/java/.+\.java$", p)]:
        mech = rows_p is None or files[path] == rows_p.get(path)
        if mech and path in rows_t:
            new = rows_t[path]; remade += 1
        else:
            text = apply_rules(files[path].decode("utf-8", "surrogateescape"), own)
            if cutout_crossing(t, parent or base_mc):     # CATALOG V60: named for what the parent's call meant
                text = cutout_translate(files[path].decode("utf-8", "surrogateescape"), text)
            new = (strip_onlyin_text(text) if strip else text).encode("utf-8", "surrogateescape"); moved += 1
        files[path] = new
    gp_text = files.get("gradle.properties", b"").decode("utf-8", "surrogateescape")
    files["gradle.properties"] = set_props_text(gp_text, {k[5:]: v for k, v in props.items()}).encode("utf-8", "surrogateescape")
    for p in [p for p in files if p.startswith("src/") and p.endswith("META-INF/neoforge.mods.toml")]:
        files[p] = toml_rewrite(files[p].decode("utf-8", "surrogateescape"), {"minecraft": mc_range, "neoforge": neo_range}).encode("utf-8", "surrogateescape")
    if not parent:
        bg = files.get("build.gradle", b"").decode("utf-8", "surrogateescape")
        if BRANCH_HOOK_LINE not in bg:
            files["build.gradle"] = (bg.rstrip("\n") + "\n" + BRANCH_HOOK).encode("utf-8")
        files[f"{REC}/branch.gradle"] = TPL.read_bytes()
    build_text = files.get("build.gradle", b"").decode("utf-8", "replace") + files["gradle.properties"].decode("utf-8", "replace")
    pool = shared_helpers_for(new_versions + [v for v in order if mc_key(v) <= mc_key(lo) and mc_key(v) > mc_key(base_mc)][::-1],
                              mv_pkg, modid, build_text)
    installed = helper_map(read(f"{rd_parent}/shared-helpers.txt")) if parent else {}
    java = [files[p].decode("utf-8", "replace") for p in files if p.startswith("src/main/java/") and p.endswith(".java")]
    helpers = []
    for rel, body in used_helpers(pool, java).items():
        dest = f"src/main/java/{rel}"
        if dest in files and installed.get(dest) != hash_blobs({dest: files[dest]})[dest]:
            continue                                    # the fork's own class of that name, or an edited helper, wins
        files[dest] = body.encode("utf-8")
        helpers.append(f"{dest} {hash_blobs({dest: files[dest]})[dest]}")
    if helpers:
        files[f"{rd}/shared-helpers.txt"] = ("# shared-library helpers as installed (path blob): tools/fork-branches.py\n"
                                             + "\n".join(sorted(helpers)) + "\n").encode("utf-8")
    at_lines = [l for v in new_versions if (shared_dir() / v / "accesstransformer.cfg").is_file()
                for l in sub((shared_dir() / v / "accesstransformer.cfg").read_text(encoding="utf-8")).splitlines()
                if l.strip() and not l.startswith("#")]
    if at_lines:
        cur = files.get(AT_DEFAULT, b"").decode("utf-8", "surrogateescape")
        add = [l for l in at_lines if l not in cur.splitlines()]
        if add:
            files[AT_DEFAULT] = (cur.rstrip("\n") + ("\n" if cur.strip() else "") + "\n".join(add) + "\n").encode("utf-8")
    if not parent and f"{REC}/INVENTORY.json" not in files:
        li = _mod("layer_inventory_fb", "layer-inventory.py")
        with tempfile.TemporaryDirectory() as d:
            base = export(repo, start, pathlib.Path(d) / "b")
            inv = li.build_inventory(base)
        inv["base"] = base_mc
        inv["src_tree"] = li.src_tree_of(repo, start)
        files[f"{REC}/INVENTORY.json"] = (json.dumps(inv, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    c = commit_tree(repo, files, modes, start,
                    f"Version branch {branch_name(t)}: Minecraft {t} from {branch_name(parent) if parent else pb}\n\n"
                    f"Versions from versions.json (NeoForge {neo}); the shared library of {', '.join(new_versions) or 'no version'}"
                    f" applied: {remade} file(s) re-made from {pb} through {t}'s rows, {moved} carried through the rows {t} adds,"
                    f" {len(helpers)} helper(s)." + TRAILER)
    git(repo, "branch", branch_name(t), c, check=True)
    say(f"fork-branches: made {branch_name(t)} at {c[:12]} from {branch_name(parent) if parent else pb}: NeoForge {neo}, shared "
        f"library {', '.join(new_versions) or '-'}, {len(helpers)} helper(s); next: git checkout {branch_name(t)} && python3 "
        f"tools/fork-port.py --repo {repo} --target {t}")
    return 0



SHARED_HEADER = b"shared fork-layer helper from mc-mod-version-upgrade"   # the first line of every shared helper
AHEAD_MARK = "MV-AHEAD-OF-TEMPLATE"     # a fork's code ahead of the shared library's: a lesson to harvest
_TEMPLATE_HISTORY = {}


def library_history_ok(d):
    """Has the repository holding the shared library its whole history? A shallow clone (the round clones this
    repository with --depth 1) is deepened once (`git fetch --unshallow`, reading the public repository); when that
    fails the history is unknown. Memoised per directory."""
    key = ("shallow", str(d))
    if key not in _TEMPLATE_HISTORY:
        ok = git(d, "rev-parse", "--git-dir").returncode == 0
        if ok and git(d, "rev-parse", "--is-shallow-repository").stdout.strip() == "true":
            git(d, "fetch", "-q", "--unshallow", env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
            ok = git(d, "rev-parse", "--is-shallow-repository").stdout.strip() == "false"
        _TEMPLATE_HISTORY[key] = ok
    return _TEMPLATE_HISTORY[key]


def template_history(rel):
    """Every text the shared library's file `rel` (under shared_dir(), e.g. `26.3/renames.tsv`) has had in the git
    history of the repository it is in, the current one included; empty when that is no git repository or its history
    cannot be had (a shallow clone that cannot be deepened): an edit cannot be told then, and nothing is called edited."""
    key = (str(shared_dir()), rel)
    if key not in _TEMPLATE_HISTORY:
        d, out = shared_dir(), set()
        if d.is_dir() and library_history_ok(d):
            r = git(d, "log", "--format=", "--raw", "--no-abbrev", "--no-renames", "--", rel)    # pathspec relative to d
            blobs = {b for ln in r.stdout.splitlines() if ln.startswith(":")
                     for b in ln.split("\t", 1)[0].split()[2:4] if b.strip("0")}
            if r.returncode == 0 and blobs:
                out = {x.decode("utf-8", "surrogateescape") for x in cat_blobs(d, sorted(blobs)).values()}
        if out and (d / rel).is_file():
            out.add((d / rel).read_text(encoding="utf-8", errors="surrogateescape"))
        _TEMPLATE_HISTORY[key] = out
    return _TEMPLATE_HISTORY[key]


def library_copies(name, versions_, sub):
    """Every text the shared library's helper `name` has had (any of `versions_`, any commit in its history, the current
    one), placeholders filled, as bytes: a fork file equal to one of them is a library copy nobody edited."""
    out = set()
    for v in versions_:
        f = shared_dir() / v / "java" / f"{name}.java"
        texts = set(template_history(f"{v}/java/{name}.java"))
        if f.is_file():
            texts.add(f.read_text(encoding="utf-8"))
        out |= {sub(x).encode("utf-8", "surrogateescape") for x in texts}
    return out


def section_edited(ver, section, sub):
    """Is a `# ---- shared <ver>` section of a version's shared-renames.tsv (its text, header line first) hand-edited:
    equal to no text the library's table has ever had (placeholders filled)? None when the history is unknown (a
    shallow clone that cannot be deepened, a library outside git): an edit cannot be told then, and the caller keeps the
    section as it is -- never rewritten on a guess."""
    hist = template_history(f"{ver}/renames.tsv")
    if not hist:
        return None
    norm = lambda x: x.replace("\r\n", "\n").strip("\n")
    body = section.split("\n", 1)[1] if "\n" in section else ""
    return norm(body) not in {norm(sub(h)) for h in hist}


def sync_plan(repo, t, work=None, ref=None, rows=True):
    """What sync-shared does on version t, written nowhere: from the checkout `work` (its files as git would store them)
    or, read-only, from the commit `ref`. -> {"writes": {path: bytes} (empty: current), "edited": [{path, what, kind,
    reconcile, library_blob}] (a hand-edited table section or helper, left alone; `reconcile` when the library's copy
    moved since it was installed), "own": [{path, ...}] (the fork's own class at a helper's path), "kept": [versions with
    no library table], "versions", and the tree it read (files, read, mv_pkg, modid, new_text, lines)}. rows=False
    (the read-only check): the files the rows alone made are not re-made -- each version's whole port branch through
    its table twice, minutes on a large fork -- a changed table already says the version changes."""
    repo = pathlib.Path(repo).resolve()
    if work is not None:
        files = root_files(repo, work, True)
        read = reader_of_root(work)
        head = git(work, "rev-parse", "HEAD", check=True).stdout.strip()      # work's HEAD, not the clone's
    else:
        files = ref_files(repo, ref)
        read = lambda p_: files[p_].decode("utf-8", "surrogateescape") if p_ in files else ""
        head = ref
    props = parse_props(read(f"{REC}/{t}/{BRANCH_PROPS}"))
    mv_pkg = props.get("mv_package") or "mv"
    toml = next((files[p_] for p_ in sorted(files) if p_.endswith("META-INF/neoforge.mods.toml") and p_.startswith("src/")), b"")
    modid = (re.search(rb'(?m)^\s*modId\s*=\s*"([^"]+)"', toml) or [None, b""])[1].decode("utf-8", "replace")
    sub = lambda x: x.replace("@MVPKG@", mv_pkg).replace("@MODID@", modid)
    sp = f"{REC}/{t}/shared-renames.tsv"
    old_text = read(sp)
    stable = [l["mc"] for l in versions_table()["lines"] if l.get("stable")]
    # every targeted version above the base up to t, nearest first (as add-target writes them): a version whose
    # library gained a table since gets its section, and its helpers count even with no table at all
    base_v = props.get("base_minecraft_version") or (stable[0] if stable else t)
    span = [v for v in stable if mc_key(base_v) < mc_key(v) <= mc_key(t)][::-1]
    old_secs = {k.split(" ", 1)[1]: b for k, b in shared_sections(old_text).items()}
    versions_ = span + [v for v in old_secs if v not in span]
    new_sections, kept, edited = [], [], []
    for ver in versions_:
        f = shared_dir() / ver / "renames.tsv"
        if f.is_file():
            fresh = f"# ---- shared {ver}\n" + sub(f.read_text(encoding="utf-8"))
            ed = section_edited(ver, old_secs[ver], sub) if ver in old_secs and \
                old_secs[ver].strip("\n") != fresh.strip("\n") else False
            if ed is not False:
                # hand-edited, or the history is unknown so an edit cannot be ruled out: left as it is, said (a reconcile)
                new_sections.append(old_secs[ver].rstrip("\n"))
                edited.append({"path": sp, "what": f"section `shared {ver}`" + (
                    "" if ed else ", the library's history unknown (cannot tell an edit from an older library text)"),
                    "kind": "section", "reconcile": True, "library_blob": None})
            else:
                new_sections.append(fresh)
        elif ver in old_secs:
            new_sections.append(old_secs[ver].rstrip("\n")); kept.append(ver)
    new_text = ("\n".join(x.rstrip("\n") for x in new_sections) + "\n") if new_sections else old_text
    writes = {}
    if new_text != old_text:
        writes[sp] = new_text.encode("utf-8", "surrogateescape")
        pb = props.get("port_branch") or branch_name(props.get("base_minecraft_version", "1.21.1"))
        tip = resolve_branch(repo, pb)
        pr = (git(repo, "merge-base", head, tip).stdout.strip() or None) if tip else None
        if pr and rows:
            # every .java file the rows alone made (equal to the old tables over the port branch) re-made through the new
            rows_old = rows_tree(repo, pr, read, t, chain_read(read, t))
            read2 = lambda p_: new_text if p_ == sp else read(p_)
            rows_new = rows_tree(repo, pr, read2, t, chain_read(read2, t))
            for p_, data in rows_old.items():
                if files.get(p_) == data and rows_new.get(p_) not in (None, data):
                    writes[p_] = rows_new[p_]
    # helpers: an installed, unedited one follows the library; a newly used one is added
    listed = helper_map(read(f"{REC}/{t}/shared-helpers.txt"))
    cur = dict(files)
    cur.update(writes)
    # an unlisted helper copy equal to a text the library itself once shipped is a library copy nobody edited (a
    # copy carried over from a layer -- a stand-in's `// MV-STAND-IN:` lines aside --, a merge, a version below): it
    # follows the library like an installed one (weekly
    # round 2026-10-21: a dependent's unlisted 26.3 LegacyGl kept a crash the library's template had fixed a week before)
    seen = dict(listed)
    mv_dir = "src/main/java/" + mv_pkg.replace(".", "/") + "/"
    # only an UNLISTED copy: a listed one that differs from its listing was changed on purpose (an edit, or a revert to
    # an older library text) and stays edited
    for p_ in [x for x in cur if x.startswith(mv_dir) and x.endswith(".java") and "/" not in x[len(mv_dir):]]:
        name = p_[len(mv_dir):-5]
        if p_ not in listed and any((shared_dir() / v / "java" / f"{name}.java").is_file() for v in versions_) \
                and re.sub(rb"(?m)^// MV-STAND-IN:.*\r?\n", b"", cur[p_]) in library_copies(name, versions_, sub):
            seen[p_] = hash_blobs({p_: cur[p_]})[p_]
    hw, lines, hkept = helper_plan(versions_, mv_pkg, modid, files, cur, seen)
    if not hw and lines == seen:
        lines = dict(listed)        # nothing to update: a listing-only commit would cost a release for no change
    writes.update(hw)
    if lines != listed:
        writes[f"{REC}/{t}/shared-helpers.txt"] = helper_listing(lines)
    own = []
    for dest, kind, data in hkept:
        lb = hash_blobs({dest: data})[dest]
        if kind == "edited":
            edited.append({"path": dest, "what": "helper", "kind": "helper", "library_blob": lb,
                           "reconcile": listed.get(dest) != lb})
        else:
            own.append({"path": dest, "library_blob": lb})
    return {"writes": writes, "edited": edited, "own": own, "kept": kept, "versions": versions_, "files": files,
            "read": read, "mv_pkg": mv_pkg, "modid": modid, "new_text": new_text, "lines": lines}


def adopt_candidates(t, plan):
    """The fork's hand-written copies of what the shared library now ships at version t: a .java file under the
    version's mv package (or carrying a shared helper's own header or `// REQUIRES:` line) named like a helper of t's
    library that is not installed as that helper; a row of .port/<t>/renames.tsv that a shared table of t already has.
    -> [{id, kind: helper|row, path, helper|row, library, same, marked_same}] (`id` is stable while the candidate is;
    `marked_same`: a helper copy equal to the library's apart from its MV-AHEAD-OF-TEMPLATE / MV-STAND-IN lines)."""
    files, read = plan["files"], plan["read"]
    build = files.get("build.gradle", b"").decode("utf-8", "replace") + files.get("gradle.properties", b"").decode("utf-8", "replace")
    nearest = {}
    for v in plan["versions"]:                  # nearest first: the copy a sync would install
        d = shared_dir() / v / "java"
        for f in sorted(d.glob("*.java")) if d.is_dir() else []:
            nearest.setdefault(f.stem, v)
    pool = shared_helpers_for(sorted(set(plan["versions"]), key=mc_key, reverse=True), plan["mv_pkg"], plan["modid"], build)
    lib = {rel.rsplit("/", 1)[-1][:-5]: body.encode("utf-8") for rel, body in pool.items()}
    mv_dir = "src/main/java/" + plan["mv_pkg"].replace(".", "/") + "/"
    ident = lambda key: "A" + hashlib.sha1(f"{t}\0{key}".encode("utf-8")).hexdigest()[:10]
    out = []
    for p_, data in sorted(files.items()):
        if not (p_.startswith("src/main/java/") and p_.endswith(".java")) or p_ in plan["lines"]:
            continue
        name = p_.rsplit("/", 1)[-1][:-5]
        if name not in lib:
            continue
        if not (p_.startswith(mv_dir) or SHARED_HEADER in data or re.search(rb"(?m)^// REQUIRES: ", data)):
            continue
        # equal apart from its marker comment lines (MV-AHEAD-OF-TEMPLATE, MV-STAND-IN): the library carries what the
        # fork marked ahead of it (harvested), so adopting it drops nothing but those lines
        bare = re.sub(rb"(?m)^// MV-(?:AHEAD-OF-TEMPLATE|STAND-IN):.*\r?\n", b"", data)
        out.append({"id": ident(p_), "kind": "helper", "path": p_, "helper": name, "library": nearest.get(name, "?"),
                    "same": data == lib[name], "marked_same": data != lib[name] and bare == lib[name]})
    norm = lambda ln: "\t".join(x.strip() for x in ln.split("\t"))
    shared_rows = {norm(ln) for ln in plan["new_text"].splitlines() if ln.strip() and not ln.lstrip().startswith("#")}
    for ln in read(f"{REC}/{t}/renames.tsv").splitlines():
        if ln.strip() and not ln.lstrip().startswith("#") and norm(ln) in shared_rows:
            out.append({"id": ident("row\0" + norm(ln)), "kind": "row", "path": f"{REC}/{t}/renames.tsv", "row": norm(ln),
                        "library": t, "same": True})
    return out


def ahead_marks(files):
    """The fork's code marked `MV-AHEAD-OF-TEMPLATE` (ahead of the shared library: a lesson to harvest) ->
    [{path, line, text}], one per file, its marker lines joined."""
    out = []
    mark = AHEAD_MARK.encode("utf-8")
    for p_, data in sorted(files.items()):
        if mark not in data or p_.startswith((REC + "/", ".github/")):
            continue
        hits = [(i + 1, ln) for i, ln in enumerate(data.decode("utf-8", "replace").splitlines()) if AHEAD_MARK in ln]
        text = " ".join(ln.split(AHEAD_MARK, 1)[1].lstrip(":").strip() for _i, ln in hits)
        out.append({"path": p_, "line": hits[0][0], "text": re.sub(r"\s+", " ", text)[:300]})
    return out


def shared_status(repo, targets=None):
    """sync-shared --check, read-only (no checkout touched): per version branch (its newest commit, local or origin's)
    -> {t: {"ref", "changes": [paths a sync would write], "edited": [...], "reconcile": [the edited ones whose library
    copy moved: an agent's job, never overwritten], "own": [...], "adopt": adopt_candidates, "ahead": ahead_marks,
    "harvested": the ahead_marks whose file the library now carries (marked_same: not ahead any more)}}
    ({"error": why} for a version that could not be read)."""
    repo = pathlib.Path(repo).resolve()
    have = version_branches(repo)
    out = {}
    for t in sorted(have, key=mc_key):
        if targets and t not in targets:
            continue
        ref = fresh_branch(repo, branch_name(t)) or have[t]
        try:
            plan = sync_plan(repo, t, ref=ref, rows=False)
            out[t] = {"ref": ref, "changes": sorted(plan["writes"]),
                      "edited": [{k: e[k] for k in ("path", "what", "reconcile", "library_blob")} for e in plan["edited"]],
                      "reconcile": [e["path"] for e in plan["edited"] if e["reconcile"]],
                      "own": [o["path"] for o in plan["own"]], "kept": plan["kept"],
                      "adopt": adopt_candidates(t, plan), "ahead": ahead_marks(plan["files"])}
            # a file marked ahead whose code the library now carries (equal apart from its marker lines) is harvested:
            # no longer ahead, and adopting it drops nothing
            done = {a["path"] for a in out[t]["adopt"] if a.get("marked_same")}
            out[t]["harvested"] = [a for a in out[t]["ahead"] if a["path"] in done]
            out[t]["ahead"] = [a for a in out[t]["ahead"] if a["path"] not in done]
            ahead = {a["path"] for a in out[t]["ahead"]}
            for a in out[t]["adopt"]:
                a["ahead"] = a["path"] in ahead       # adopting it would drop what the fork has and the library lacks
        except Exception as e:      # noqa: BLE001 -- one unreadable version is said, the others still reported
            out[t] = {"ref": ref, "error": f"{type(e).__name__}: {e}"[:300]}
    return out


def status_lines(st, who="sync-shared --check"):
    """The report of shared_status, one line per finding. -> (lines, anything to do)."""
    lines, todo = [], False
    for t, s in st.items():
        h = f"fork-branches: {who} {t}:"
        if s.get("error"):
            lines.append(f"{h} could not be read: {s['error']}"); todo = True
            continue
        rec = [e for e in s["edited"] if e["reconcile"]]
        todo = todo or bool(s["changes"] or rec)
        lines.append(f"{h} " + (f"would change {len(s['changes'])} file(s): {', '.join(s['changes'][:8])}"
                                + (" ..." if len(s["changes"]) > 8 else "")
                                + (" (a table moved: the sync also re-makes the files its rows alone made)"
                                   if f"{REC}/{t}/shared-renames.tsv" in s["changes"] else "")
                                if s["changes"] else "current"))
        for e in s["edited"]:
            lines.append(f"{h} EDITED {e['path']} ({e['what']}, edited by hand): left alone; "
                         + ("the library's copy moved since it was installed -- reconcile the fork's copy with it by hand"
                            if e["reconcile"] else "the library's copy has not moved since: nothing to reconcile"))
        for a in s["adopt"]:
            lines.append(f"{h} adopt: " + (f"{a['path']} is the fork's own copy of the shared helper {a['helper']} "
                                            f"(library {a['library']}{', byte-identical' if a['same'] else ''}"
                                            f"{', byte-identical apart from its marker lines: the library carries its fix' if a.get('marked_same') else ''})"
                                            + (" -- marked ahead of the library: harvest it first, adopting it would drop "
                                               "the fork's fix" if a.get("ahead") else "")
                                            if a["kind"] == "helper" else
                                            f"{a['path']} row `{a['row']}` duplicates a row of the shared tables"))
        for a in s["ahead"]:
            lines.append(f"{h} ahead of the library (harvest): {a['path']}:{a['line']}: {a['text']}")
    return lines, todo


def sync_shared(repo, targets=None, say=print, ci_modid=None, check=False, json_out=None):
    """Bring version branches up to the shared library's current tables and helpers 
    per version, oldest first, on a clean checkout of its branch -- each `# ---- shared <v>` section of
    .port/<t>/shared-renames.tsv rewritten from templates/fork-layer/shared/<v>/renames.tsv (a section edited by hand --
    equal to no text the library's table ever had -- is left alone and said); every .java file the rows alone made
    (equal to the old tables over the port branch) re-made through the new ones; each shared helper it carries as
    installed (unedited since) replaced by the library's copy, and a helper the tree now uses added; committed on the
    branch. The tables and shared-helpers.txt are reviewed inputs, so the version's review goes stale (re-review the
    change); the next cascade remakes mechanical files through the new rows. Pushes nothing.
    check=True: nothing written, no checkout touched -- per version what a sync would change, the hand-edited copies
    it would leave, the adopt candidates and the code marked ahead of the library (shared_status); exit 1 when a
    version would change or has a copy to reconcile, else 0; json_out: the status as JSON. -> exit code."""
    repo = pathlib.Path(repo).resolve()
    have = version_branches(repo)
    order = sorted(have, key=mc_key)
    todo = [t for t in order if not targets or t in targets]
    if targets and set(targets) - set(order):
        say(f"fork-branches: no version branch for {', '.join(sorted(set(targets) - set(order)))}"); return 2
    if check:
        st = shared_status(repo, todo)
        if json_out:
            pathlib.Path(json_out).write_text(json.dumps(st, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        lines, busy = status_lines(st)
        for ln in lines:
            say(ln)
        return 1 if busy else 0
    above = [t for t in order if t not in todo and todo and mc_key(t) > mc_key(todo[0])]
    if above:
        say(f"fork-branches: sync-shared: WARNING: {', '.join(above)} not synced -- each keeps its old copy of the shared "
            f"tables, so a cascade from below re-makes the synced files back through them; sync them too (run "
            f"sync-shared without --target, the default: every version)")
    for t in todo:
        work, why = worktree_for(repo, t)
        if work is None:
            say(f"fork-branches: sync-shared {t}: {why}"); return 2
        plan = sync_plan(repo, t, work=work)
        for e in plan["edited"]:
            if e["kind"] == "helper":
                say(f"fork-branches: sync-shared {t}: {e['path']} was edited since it was installed: left alone (the "
                    "library's copy differs; merge it by hand if wanted)")
            else:
                say(f"fork-branches: sync-shared {t}: {e['path']} {e['what']} was edited by hand: left alone (move the "
                    f"fork's own rows to {REC}/{t}/renames.tsv, then sync again)")
        for o in plan["own"]:
            say(f"fork-branches: sync-shared {t}: {o['path']} is the fork's own class, not the installed helper: left "
                "alone (the library's copy differs; merge it by hand if wanted)")
        changed = sorted(plan["writes"])
        if not changed:
            say(f"fork-branches: sync-shared {t}: current"); continue
        versions_, kept = plan["versions"], plan["kept"]
        old_secs = {k.split(" ", 1)[1] for k in shared_sections(plan["read"](f"{REC}/{t}/shared-renames.tsv"))}
        for p_, data in plan["writes"].items():
            (work / p_).parent.mkdir(parents=True, exist_ok=True)
            (work / p_).write_bytes(data)
        git(work, "add", "-A", "--", *changed, check=True)
        mm = git(ROOT, "rev-parse", "--short", "HEAD").stdout.strip() or "?"
        r = git(work, "commit", "-q", "-m", f"{branch_name(t)}: the shared library at mc-mod-version-upgrade {mm}\n\n"
                f"Tables {', '.join(v for v in versions_ if (shared_dir() / v / 'renames.tsv').is_file() or v in old_secs) or '-'} re-synced; the files the rows alone made re-made through them; the "
                f"shared helpers as installed updated." + TRAILER)
        if r.returncode:
            say(f"fork-branches: sync-shared {t}: commit failed: {(r.stdout + r.stderr).strip()[-200:]}"); return 2
        say(f"fork-branches: sync-shared {t}: {len(set(changed))} file(s) changed and committed on {branch_name(t)}"
            + (f" (no library copy of {', '.join(kept)}: kept as it was)" if kept else "")
            + "; its review is stale until a fresh reviewer reads the change")
    if ci_modid:
        # each synced version's workflow regenerated too (the variant shipped-jar job a shipped-expect-<v>.txt asks
        # for, the newest kit): a branch keeps its own port-ci.yml through every merge
        for t in todo:
            rc = ci(repo, t, ci_modid, run=True, say=say)
            if rc:
                return rc
    else:
        # the variants only (offline): a workflow that boots no jar its branch keeps expectations for
        for line in ci_check(repo, todo, kit_version=False):
            if "boots no" in line:
                say(line.replace("ci-check: WARNING ", "sync-shared: CI not current: ")
                    + f" -- regenerate: sync-shared --ci <modid>, or ci --repo {repo} --all{ci_modid_hint(repo, todo)} --run")
    return 0


# ---------------------------------------------------------------- freeze, library record, CI


def freeze(repo, t, upstream=None, libraries=(), accept_drift=False, say=print, untaken=None):
    """The upstream freeze of version t's branch (tools/fork-port.py freeze_upstream into .port/<t>/branch.properties):
    the checkout must be on that branch. A --library pin alone never re-checks the authors' branch (issue #133, gap 3).
    untaken: the round's frozen input (--untaken-ok; default round/frozen.json in the working directory): a plan that
    leaves the authors' code out freezes at the merge-base, its drift left for a later round."""
    repo = pathlib.Path(repo).resolve()
    if checkout_version(repo) != t:
        say(f"fork-branches: freeze writes .port/{t}/{BRANCH_PROPS}: check out {branch_name(t)} first"); return 2
    rec, why = fp().freeze_upstream(repo, upstream, libraries, accept_drift=accept_drift,
                                    props_file=rec_dir(repo, t) / BRANCH_PROPS, untaken=untaken)
    if not rec:
        say(f"fork-branches: freeze: {why}"); return 2
    say("fork-branches: freeze: " + ", ".join(f"{k}={v}" for k, v in rec.items()) + f" (.port/{t}/{BRANCH_PROPS}; commit it)")
    return 0


def origin_slug(repo):
    url = git(repo, "remote", "get-url", "origin").stdout.strip()
    m = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?$", url)
    return m.group(1) if m else None


def library_record(lib, t, dependent, slug=None, say=print):
    """Record in library version t's DEPENDENTS.json that a dependent's version t passed Gate C against this
    library's jar: the dependent's .port/<t>/GATES.md (green Gate C, current at its HEAD) and its pin of the
    library's release jar (port_jar.<g:a>=<url> <sha256>, the URL naming this library's repository) -> the release
    tag, the library commit it was built from, the jar's sha256. Both checkouts on their version-t branches. The
    library version is done (the library rule) only with such an entry for a commit whose jar is current."""
    lib, dep = pathlib.Path(lib).resolve(), pathlib.Path(dependent).resolve()
    for d, what in ((lib, "library"), (dep, "dependent")):
        if checkout_version(d) != t:
            say(f"fork-branches: the {what} checkout {d} is not on {branch_name(t)}"); return 2
    slug = slug or origin_slug(lib)
    if not slug:
        say("fork-branches: cannot read the library's GitHub repository from its origin: pass --slug owner/repo"); return 2
    files = root_files(dep, dep, True)
    head = git(dep, "rev-parse", "HEAD").stdout.strip()
    gates_commit, g = gate_record(dep, dep, t, head, True, files)
    if g:
        say(f"fork-branches: the dependent's Gate C is not green and current: {g[0]}"); return 2
    pins = [(k, v) for k, v in info(dep, t).items() if k.startswith("port_jar.")]
    hit = None
    for k, v in pins:
        url, _, sha = v.partition(" ")
        m = re.match(r"^https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/", url)
        if m and m.group(1).lower() == slug.lower():
            hit = (k[len("port_jar."):], url, sha.strip(), m.group(2))
    if not hit:
        say(f"fork-branches: the dependent pins no jar of {slug}'s releases (port_jar.* in .port/{t}/{BRANCH_PROPS}): it was not "
            "built against a release of this library"); return 2
    ga, url, sha, tag = hit
    git(lib, "fetch", "-q", "--tags", "origin", env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    lc = git(lib, "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}").stdout.strip()
    if not lc:
        say(f"fork-branches: the library clone has no tag {tag} (git fetch --tags)"); return 2
    f = rec_dir(lib, t) / "DEPENDENTS.json"
    try:
        data = json.loads(read_file(f) or "[]")
    except ValueError:
        data = []
    entry = {"dependent": origin_slug(dep) or str(dep), "dependent_commit": head, "gates_commit": gates_commit,
             "gate_c": "PASS", "library": ga, "library_tag": tag, "library_commit": lc, "jar_sha256": sha,
             "recorded": datetime.date.today().isoformat()}
    data = [e for e in data if not (e.get("dependent") == entry["dependent"] and e.get("library_commit") == lc)] + [entry]
    f.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    say(f"fork-branches: recorded in {f.relative_to(lib)}: {entry['dependent']} passed Gate C at {gates_commit} against "
        f"{tag} ({sha[:16]}...); commit it on {branch_name(t)}")
    return 0


def ci_args(repo, t, modid, kit_version=None, t_ref=None):
    """The tools/port-ci.py arguments that give version branch t the single-version workflow at its version: the port
    branch's installed workflow read back (port-ci.py recover_args), then remap_ci_args; `--branch neoforge-<t>`, so
    the triggers name the version branch whichever branch the checkout it runs on has (a keep-current/* work branch)."""
    # the newer of the local branch and origin's (fresh_branch, as ci-check reads): a local branch left behind a merged
    # re-pin (weekly round 2026-10-19) printed the older library release's tag
    t_ref = t_ref or fresh_branch(repo, branch_name(t))     # ci --here: the work branch checked out (HEAD)
    read = reader_of_ref(repo, t_ref)
    p = parse_props(read(f"{REC}/{t}/{BRANCH_PROPS}"))
    pc = load("port_ci_fb", "port-ci.py")
    # #328: the base version branch's branch.properties names no port_branch -- it IS where the workflow is read;
    # never an invented neoforge-1.21.1 (a branch that need not exist, whose failed read used to default the phases)
    port = p.get("port_branch") or branch_name(t)
    port_ref = fresh_branch(repo, port)
    if not port_ref:
        raise ValueError(f"{branch_name(t)}: its port branch {port} does not exist here or on origin: nothing is invented "
                         "in its place")
    wf = git(repo, "show", f"{port_ref}:{PORT_CI_PATH}")
    if wf.returncode == 0:
        args = pc.recover_args(wf.stdout)
        own = own_gatec(repo, t_ref, PORT_CI_PATH) if port != branch_name(t) else None
        if own is not None:
            args = with_gatec(args, own)
    else:
        # no workflow on the port branch: the version's own, read back whole; neither -> refused, never invented
        mine = git(repo, "show", f"{t_ref}:{PORT_CI_PATH}") if t_ref else None
        if mine is None or mine.returncode != 0:
            raise ValueError(f"{branch_name(t)}: neither it nor its port branch {port} has {PORT_CI_PATH} to read the "
                             "workflow's options back from (port-ci.py installs it); nothing is invented in its place")
        args = pc.recover_args(mine.stdout)
    return add_variant_jars(remap_ci_args(args, p, modid, kit_version), shipped_variants(repo, t_ref, t)) + [
        "--branch", branch_name(t)]


PORT_CI_PATH = ".github/workflows/port-ci.yml"


def own_gatec(repo, ref, path):
    """The --gatec of the Port CI workflow `path` at `ref` (a version branch's own workflow), or None when it has no such
    workflow or names none: a version's Gate C phases are its own decision (#328) -- regenerating it from the port
    branch's workflow must not replace them (a base branch regenerated first by `ci --all` then leaks its phases into
    every rung that reads it)."""
    if not ref:
        return None
    r = git(repo, "show", f"{ref}:{path}")
    if r.returncode != 0:
        return None
    try:
        rec = load("port_ci_fb", "port-ci.py").recover_args(r.stdout)
    except SystemExit:
        return None
    return rec[rec.index("--gatec") + 1] if "--gatec" in rec and rec.index("--gatec") + 1 < len(rec) else None


def with_gatec(args, gatec):
    """port-ci.py arguments with --gatec set to `gatec` (replaced, or added when absent)."""
    out = list(args)
    if "--gatec" in out and out.index("--gatec") + 1 < len(out):
        out[out.index("--gatec") + 1] = gatec
    else:
        out += ["--gatec", gatec]
    return out


def ci_mods_args(repo, t, kit_version=None, t_ref=None):
    """[(name, args)] -- version branch t of a repository of SEVERAL MODS (mod_dirs at the branch): one port-ci.py
    command per mod, each from that mod's workflow on the port branch (`port-ci-<NAME>.yml`, tools/fork-kind.py
    port_ci_workflows) read back (its --mod-dir, --tag-name, --also-path and pins), remapped by remap_ci_args with the
    mod_id of its folder's gradle.properties at the version branch, `--branch neoforge-<t>`. [] for a one-mod branch
    (ci_args is its command, as it always was). ValueError when the port branch has no workflow per mod, or a mod's
    workflow names no --mod-dir or its folder no mod_id. A mod version t leaves off (.port/<t>/mods-off.txt,
    tools/fork-kind.py mods_off) gets no command: its workflow is never rendered at t (`ci --run` removes one that is
    there) until the line goes (tools/rung-off.py on)."""
    t_ref = t_ref or fresh_branch(repo, branch_name(t))     # ci --here: the work branch checked out (HEAD)
    if not t_ref or not mod_dirs(repo, t_ref):
        return []
    read = reader_of_ref(repo, t_ref)
    p = parse_props(read(f"{REC}/{t}/{BRANCH_PROPS}"))
    port = p.get("port_branch") or branch_name(t)                   # #328: the base branch reads its own
    port_ref = fresh_branch(repo, port)
    fk, pc = fork_kind(), load("port_ci_fb", "port-ci.py")
    wfs = fk.port_ci_workflows(repo, port_ref) if port_ref else []
    if not wfs or wfs == [("", fk.PORT_CI_WF)]:
        raise ValueError(f"{branch_name(t)} holds several mods ({', '.join(mod_dirs(repo, t_ref))}), but the port branch "
                         f"{port} has no Port CI workflow per mod (port-ci.py --mod-dir DIR, once per mod, installs them)")
    out = []
    off = fk.mods_off(repo, t, t_ref)
    for name, path in wfs:
        if name in off:
            continue
        try:
            rec = pc.recover_args(fk.workflow_text(repo, path, port_ref))
        except SystemExit as e:
            raise ValueError(f"{port}'s {path} cannot be read back: {e}")
        md = rec[rec.index("--mod-dir") + 1] if "--mod-dir" in rec else None
        modid = parse_props(read(f"{md}/gradle.properties")).get("mod_id") if md else None
        if not modid:
            raise ValueError(f"{port}'s {path}: " + (f"{md}/gradle.properties at {branch_name(t)} names no mod_id" if md
                                                     else "it names no --mod-dir"))
        own = own_gatec(repo, t_ref, path) if port != branch_name(t) else None    # the mod's phases at t are t's (#328)
        if own is not None:
            rec = with_gatec(rec, own)
        out.append((name, remap_ci_args(rec, p, modid, kit_version) + ["--branch", branch_name(t)]))
    return out


def shipped_variants(repo, ref, t):
    """The variants version t's branch keeps shipped-jar expectations for: `cf` for .port/<t>/shipped-expect-cf.txt."""
    r = git(repo, "ls-tree", "--name-only", f"{ref}:{REC}/{t}/") if ref else None
    names = r.stdout.splitlines() if r is not None and r.returncode == 0 else []
    return sorted(m.group(1) for n in names for m in [re.fullmatch(r"shipped-expect-([A-Za-z0-9]+)\.txt", n)] if m)


def add_variant_jars(args, variants):
    """port-ci.py args with a `--variant-jar *_<v>.jar` for each variant that has expectations and no glob yet: the
    workflow's `shipped jars` job then boots that jar too (an old workflow booted only `_mr` while `_cf` was red)."""
    have = {args[i + 1] for i in range(len(args) - 1) if args[i] == "--variant-jar"}
    return list(args) + [x for v in variants if f"*_{v}.jar" not in have for x in ("--variant-jar", f"*_{v}.jar")]


def ci_check(repo, versions=None, kit_version=None):
    """Lines for the round (and sync-shared): each version branch whose .github/workflows/port-ci.yml is older than the
    Port CI kit (kit_version: the newest published when None, not compared when False) or lacks the shipped-jar glob of a
    variant its .port/<v>/shipped-expect-<variant>.txt names. Read from each branch's newest commit (origin's when the
    local branch is behind). -> [lines], the last one the summary."""
    repo = pathlib.Path(repo).resolve()
    have = version_branches(repo)
    todo = [t for t in sorted(have, key=mc_key) if not versions or t in versions]
    newest, out = None, []
    if kit_version is None:
        try:
            pc = load("port_ci_fb", "port-ci.py")
            # the floor of the download probe kit_pin falls back to when the release list is refused (a 403)
            fk_ = fork_kind()
            refs = [fresh_branch(repo, branch_name(t)) or have[t] for t in todo]
            newest = pc.newest_kit([fk_.workflow_text(repo, path, r_) for r_ in refs
                                    for _n, path in fk_.port_ci_workflows(repo, r_)]
                                   + [t_ for _p, t_ in head_workflows(repo, have)[1]], say=out.append)
        except (Exception, SystemExit) as e:    # noqa: BLE001 -- offline: say so, compare the variants only
            out.append(f"fork-branches: ci-check: cannot read the newest Port CI kit ({e}); pass --kit-version N")
    elif kit_version is not False:
        newest = int(kit_version)
    stale = 0
    fk = fork_kind()
    for t in todo:
        ref = fresh_branch(repo, branch_name(t)) or have[t]
        # every Port CI workflow of the branch: its port-ci.yml, or one per mod of a repository of several mods
        wfs = fk.port_ci_workflows(repo, ref)
        why = []
        if not wfs:
            why.append("no .github/workflows/port-ci.yml")
        for name, path in wfs:
            text = fk.workflow_text(repo, path, ref)
            w_ = []
            kits = [int(k) for k in re.findall(r"port-ci-kit-v(\d+)", text)]    # the kit's release the workflow downloads
            if newest is not None and (not kits or min(kits) < newest):
                w_.append(f"its workflow pins Port CI kit {min(kits) if kits else '?'}, older than kit {newest}")
            vj = (re.search(r'\n\s*VARIANT_JARS: "([^"]*)"', text) or [None, ""])[1].split()
            # a mod of several boots no variant jar (port-ci.py --mod-dir takes no --variant-jar yet)
            miss = [v for v in shipped_variants(repo, ref, t) if f"*_{v}.jar" not in vj] if not name else []
            if newest is not False and not ignores_records(text, version_records()):
                # a workflow port-ci.py rendered before a version branch's records were ignored: every push of only
                # GATES.md, COST.md, ... is a full Port CI run (review of the cost PR)
                w_.append("its push trigger ignores none of the round's records (" + ", ".join(version_records())
                          + "), so a records-only push runs the full Port CI")
            pc = load("port_ci_fb", "port-ci.py")
            gone = pc.missing_inputs(text)
            if newest is not False and gone:
                w_.append("it was rendered before the from_run/dep_override inputs (no " + ", ".join(gone)
                          + "): it can neither release an earlier run's jars nor run the dependent gate")
            elif newest is not False and pc.missing_digests(text):
                w_.append(pc.DIGESTS_STALE)
            if miss:
                w_.append("its workflow boots no " + ", ".join(f"*_{v}.jar" for v in miss) + " although .port/" + t
                          + "/" + ", ".join(f"shipped-expect-{v}.txt" for v in miss) + " expects it (CI green, that jar unchecked)")
            why += [f"{path}: {x}" for x in w_] if name else w_
        if wfs:
            why += workflows_not_own(repo, t, ref)       # the head's merged up, or a mod's missing: not t's own (#304)
        if why:
            stale += 1
            out.append(f"fork-branches: ci-check: WARNING {branch_name(t)}: " + "; ".join(why))
    head_lines = head_ci_lines(repo, have, newest) if not versions and have else []
    out += head_lines
    out.append(f"fork-branches: ci-check: {len(todo)} version branch(es)" + (" and the head branch" if not versions and have
                                                                              else "")
               + f", {stale + len(head_lines)} with an outdated workflow"
               + (f" -- regenerate: python3 tools/fork-branches.py ci --repo {repo} --all{ci_modid_hint(repo, todo, have)} "
                  "--run, then push" if stale else "")
               + (f"{';' if stale else ' --'} the head: python3 tools/fork-branches.py ci --repo {repo} --head --run, then "
                  "push it" if head_lines else ""))
    return out


PUSH_BRANCHES = re.compile(r"(?m)^\s+push:[ \t]*\n(?:[ \t]*#[^\n]*\n)*\s+branches:[ \t]*\[([^\]\n]*)\]")


def workflows_not_own(repo, t, ref=None):
    """Why version branch t's Port CI workflows are not the ones `ci` renders for it (issue #304): a workflow whose push
    trigger names other branches than neoforge-<t> (another branch's, merged up), or -- a version branch of several
    mods -- a mod's workflow the port branch has and t lacks. Read at `ref` (default t's newest commit). [] when every
    one is t's own."""
    ref = ref or fresh_branch(repo, branch_name(t))
    if not ref:
        return []
    fk, out = fork_kind(), []
    have = fk.port_ci_workflows(repo, ref)
    for _n, path in have:
        m = PUSH_BRANCHES.search(fk.workflow_text(repo, path, ref))
        names = re.findall(r"[^\s\"',]+", m.group(1)) if m else []
        if m and branch_name(t) not in names:
            out.append(f"{path}: its push trigger names {', '.join(names) or 'no branch'}, not {branch_name(t)} (another "
                       "branch's workflow, merged up)")
    if mod_dirs(repo, ref):
        port = parse_props(reader_of_ref(repo, ref)(f"{REC}/{t}/{BRANCH_PROPS}")).get("port_branch")
        port_ref = fresh_branch(repo, port) if port else None
        off = fk.mods_off(repo, t, ref)         # a mod t leaves off (mods-off.txt): no workflow at t is its own state
        want = {p for n, p in (fk.port_ci_workflows(repo, port_ref) if port_ref else []) if n and n not in off}
        out += [f"{p}: missing (the port branch {port} has it)" for p in sorted(want - {p for _n, p in have})]
        out += [f"{p}: {n} is off at {t} (.port/{t}/{fk.MODS_OFF}), but its workflow is still here (ci --run removes it)"
                for n, p in have if n in off]
    return out


def several_mods(repo, versions, have=None):
    """Does a version branch among `versions` hold several mods (mod_dirs at its newest commit)? Then `ci` takes no
    --modid: each mod's id comes from its folder (ci_mods_args, #296)."""
    have = have if have is not None else version_branches(repo)
    return any(mod_dirs(repo, fresh_branch(repo, branch_name(t)) or have.get(t)) for t in versions if t in have)


def ci_modid_hint(repo, versions, have=None):
    """The `ci --all` hint's --modid part: ` --modid <modid>` for a one-mod fork, nothing for a repository of several mods
    (it must not be given there: issue #305)."""
    return "" if several_mods(repo, versions, have) else " --modid <modid>"


def version_records():
    """The round records a version branch's push trigger ignores beyond the ledger and README (port-ci.py's own list)."""
    return tuple(load("port_ci_fb", "port-ci.py").VERSION_RECORDS_IGNORE)


def head_branch(repo, have=None):
    """The head (port) branch of a version-branch fork: `port_branch=` of its oldest version's branch.properties (read
    from that branch's newest commit), else neoforge-1.21.1."""
    have = have if have is not None else version_branches(repo)
    for t in sorted(have, key=mc_key):
        ref = fresh_branch(repo, branch_name(t)) or have[t]
        pb = parse_props(reader_of_ref(repo, ref)(f"{REC}/{t}/{BRANCH_PROPS}")).get("port_branch")
        if pb:
            return pb
    return "neoforge-1.21.1"


def head_workflow(repo, have=None):
    """(head branch, its Port CI workflow text or "" when it has none), read from the head's newest commit."""
    head = head_branch(repo, have)
    ref = fresh_branch(repo, head)
    r = git(repo, "show", f"{ref}:.github/workflows/port-ci.yml") if ref else None
    return head, (r.stdout if r is not None and r.returncode == 0 else "")


def head_workflows(repo, have=None):
    """(head branch, [(path, text)] of its Port CI workflows): its port-ci.yml, or for a repository of several mods each
    mod's port-ci-<NAME>.yml (tools/fork-kind.py port_ci_workflows), read from the head's newest commit."""
    head = head_branch(repo, have)
    ref = fresh_branch(repo, head)
    fk = fork_kind()
    return head, ([(path, fk.workflow_text(repo, path, ref)) for _n, path in fk.port_ci_workflows(repo, ref)] if ref else [])


def ignores_records(wf, need=None):
    """port-ci.py ignores_records: does the workflow's push trigger paths-ignore the head's round records (`need`:
    other paths, a version branch's records)?"""
    return load("port_ci_fb", "port-ci.py").ignores_records(wf, need)


def head_ci_lines(repo, have, newest):
    """ci-check's line for the head branch of a version-branch fork: the round commits its known-issues ledger and README
    Ports block there, alone, after every version -- with a workflow that ignores no records each one is a full Port CI
    run (weekly round 2026-10-19: nine 8-14 minute runs on the head for ledger and README commits; its workflow was still
    the kit-v23 one, re-pins having kept its kit, and ci-check read only the version branches). Nothing for a head
    without a workflow, or one current on both counts."""
    head, wfs = head_workflows(repo, have)
    pc, ref = load("port_ci_fb", "port-ci.py"), fresh_branch(repo, head)
    gate = fork_kind().workflow_text(repo, pc.RELEASE_GATE_FILE, ref) if ref else None   # the fork's release gate, "" none
    why = []
    for path, wf in wfs:            # one per mod of a repository of several mods, each named
        w_ = pc.stale_workflow(wf, newest, gate)   # the single-version check (port-ci.py check)
        why += [f"{path}: {x}" for x in w_] if len(wfs) > 1 or not path.endswith("/port-ci.yml") else w_
    if not why:
        return []
    return [f"fork-branches: ci-check: WARNING {head} (the head branch): " + "; ".join(why) + f" -- regenerate: python3 "
            f"tools/fork-branches.py ci --repo {repo} --head --run, then push {head}"]


def branch_holder(repo, b):
    """The worktree (not `repo`'s own checkout) that has branch `b` checked out: (path, None) when it is clean (no
    tracked change), (None, why) when it is dirty -- a person's edit or another run's, never touched -- and (None,
    None) when no other worktree holds it."""
    repo = pathlib.Path(repo).resolve()
    path = None
    for ln in git(repo, "worktree", "list", "--porcelain").stdout.splitlines():
        if ln.startswith("worktree "):
            path = pathlib.Path(ln[len("worktree "):])
        elif ln == f"branch refs/heads/{b}" and path is not None and path.is_dir() and path.resolve() != repo:
            dirty = [x[3:].strip() for x in git(path, "status", "--porcelain", "--untracked-files=no").stdout.splitlines()
                     if len(x) > 3]
            if dirty:
                return None, (f"{b} is checked out in the worktree {path} with uncommitted changes "
                              f"({', '.join(dirty[:4])}): commit or discard them there, or remove that worktree "
                              f"(git worktree remove {path}); nothing was written")
            return path.resolve(), None
    return None, None


def ci_head(repo, modid, run=False, say=print, kit_version=None, runner=None, trailers=()):
    """`ci --head`: the head branch's workflow regenerated from itself (port-ci.py recover_args: its modid, upstream, pins,
    variants, gates, tag suffix and layer branch as they are), only the Port CI kit moved to the newest published (or
    --kit-version), so it gets what port-ci.py renders today -- the records paths-ignore above all. Not read back by
    recover_args: the authors' branch (BASE), which port-ci.py takes from origin/HEAD -- so it is compared with the
    workflow's own `git fetch --no-tags origin "<base>"` and a difference refuses (fix origin/HEAD first); a --modid
    other than the workflow's refuses too. Only for a version-branch fork (its head is named by the versions'
    branch.properties); a single-version fork's workflow is never touched here. --run regenerates and commits in the
    worktree that already holds the head when it is clean (a tool's build/fork-branches/<x>), refuses when that one is
    dirty, else uses worktree_for()."""
    repo = pathlib.Path(repo).resolve()
    have = version_branches(repo)
    if not have:
        say("fork-branches: ci --head is for a fork with version branches (none here); a single-version fork's port branch "
            "is checked by port-ci.py check --repo DIR, which warns about an old kit or no records ignore and prints the "
            "command that regenerates its workflow at the newest kit"); return 2
    head, wfs = head_workflows(repo, have)
    if not wfs:
        say(f"fork-branches: {head} has no .github/workflows/port-ci.yml (the port-fork skill installs it)"); return 2
    pc = load("port_ci_fb", "port-ci.py")
    import shlex
    runs, ids = [], []
    for path, wf in wfs:        # a repository of several mods: each mod's workflow, from its own read-back options
        args, rec, i = [], pc.recover_args(wf), 0
        while i < len(rec):
            if rec[i] in ("--kit-version", "--kit-sha"):           # the kit moves; everything else is read back as it is
                i += 2; continue
            if rec[i] == "--modid":
                if modid and modid != rec[i + 1] and len(wfs) == 1:
                    say(f"fork-branches: --modid {modid} is not the head workflow's ({rec[i + 1]}): ci --head regenerates "
                        "the workflow as it is -- drop --modid, or install another with port-ci.py"); return 2
                ids.append(rec[i + 1])
                args += ["--modid", rec[i + 1]]; i += 2; continue
            args.append(rec[i]); i += 1
        had = re.search(r'git fetch --no-tags origin "([^"]+)"', wf)
        base = pc.default_branch(repo, say=lambda m_: None)
        if had and had.group(1) != base:
            say(f"fork-branches: the head workflow fetches the authors' branch {had.group(1)}, but port-ci.py would take "
                f"{base} (origin/HEAD): fix origin/HEAD first (git remote set-head origin {had.group(1)}), then run ci "
                "--head again"); return 2
        args += (["--kit-version", str(kit_version)] if kit_version else []) + ["--branch", head]
        runs.append(args)
        say(f"fork-branches: {head} (the head branch" + (f", {path}" if len(wfs) > 1 else "")
            + f"): python3 tools/port-ci.py --repo <its checkout> {shlex.join(args)}")
    if modid and len(wfs) > 1 and modid not in ids:
        say(f"fork-branches: --modid {modid} is none of the head workflows' ({', '.join(ids)}): drop --modid"); return 2
    if not run:
        say(f"fork-branches: run it on a checkout of {head} (or pass --run: a worktree under build/fork-branches/), then push")
        return 0
    m = re.fullmatch(r"neoforge-(\d+(?:\.\d+)+)", head)
    if not m:
        say(f"fork-branches: --run needs a head named neoforge-<version>, not {head}: run the command above on its checkout")
        return 2
    # a worktree that already holds the head (a tool's own build/fork-branches/<x>, e.g. the ledger's) is reused when
    # it is clean -- `git worktree add` refuses a branch checked out elsewhere -- and a dirty one refuses, untouched
    work, why = branch_holder(repo, head)
    if work is not None:
        say(f"fork-branches: {head} is checked out in the clean worktree {work}: regenerating it there")
    elif why is None:
        work, why = worktree_for(repo, m.group(1))
    if work is None:
        say(f"fork-branches: {why}"); return 2
    for args in runs:
        cmd = [sys.executable, str(ROOT / "tools/port-ci.py"), "--repo", str(work), *args, *trailer_args(trailers)]
        rc = (runner or (lambda c: subprocess.run(c).returncode))(cmd)
        if rc:
            return rc
    say(f"fork-branches: committed on {head} in {work}; nothing pushed: git push origin {head}")
    return 0


PIN_URL = re.compile(r"^https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/(.+)$")


def variant_asset(default, variant, pinned):
    """The alternate asset of the pinned release that `variant` is of `default` on the port branch's release: the part
    the variant's name has in place of the default's (lib-1.0_mr.jar / lib-1.0_cf.jar: `_mr` -> `_cf`), swapped in the
    pinned asset's name wherever it stands (a version branch's release lib-1.1_mr.jar -> lib-1.1_cf.jar; a layer
    release's lib-1.1_mr-mc1.21.4.jar -> lib-1.1_cf-mc1.21.4.jar). None when the pinned name does not hold that part
    exactly once, as a whole word."""
    a, b = default[:-4], variant[:-4]
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    j = 0
    while j < min(len(a), len(b)) - i and a[-1 - j] == b[-1 - j]:
        j += 1
    # widen the differing part to whole words (lib-1.0_m1 / lib-1.0_m2: `m1` / `m2`, not `1` / `2`)
    i = len(re.match(r"^(.*?)[A-Za-z0-9]*$", a[:i]).group(1))
    j = len(re.match(r"^[A-Za-z0-9]*(.*)$", a[len(a) - j:] if j else "").group(1))
    d, v = a[i:len(a) - j], b[i:len(b) - j]
    if not d or not pinned.endswith(".jar"):
        return None
    hits = [m for m in re.finditer(r"(?<![A-Za-z0-9])" + re.escape(d) + r"(?![A-Za-z0-9])", pinned[:-4])]
    if len(hits) != 1:
        return None
    return pinned[:hits[0].start()] + v + pinned[hits[0].end():]


def remap_ci_args(args, p, modid, kit_version=None):
    """The port branch's port-ci.py arguments `args` for the version branch whose branch.properties are `p`: without
    --layer-branch; each --dep-jar of a sibling library replaced by this version's pin (port_jar.<g:a>: the library's
    per-version release, installed under the coordinate substitute.<g:a> names), and each --dep-jar-variant of it
    moved to the same release and coordinates (variant_asset; ValueError when it cannot be); a library's Gate C
    without the spawn and battle phases; and the Port CI kit: --kit-version N when given, else no pin, so port-ci.py
    takes the newest published kit (the port branch's pin predates the version branches, and its kit may not know
    this Minecraft version)."""
    remap, out, i = {}, [], 0
    while i < len(args):
        if args[i] in ("--layer-branch", "--kit-version", "--kit-sha"):
            i += 2; continue
        if args[i] == "--modid":
            out += ["--modid", modid or args[i + 1]]; i += 2; continue
        if args[i] == "--dep-jar":
            spec = args[i + 1]
            ga = ":".join(spec.rsplit("=", 1)[1].split(":")[:2])
            pin = p.get(f"port_jar.{ga}")
            subst = p.get(f"substitute.{ga}")
            m = PIN_URL.match(pin.split()[0]) if pin and subst else None
            if m:
                head, coord = spec.rsplit("=", 1)
                name = urllib.parse.unquote(m.group(3))   # the API's download URL spells `+` as %2B; the asset is named `+`
                remap[(head.split("@", 1)[0], coord)] = (m.group(1), m.group(2), name, subst, head.rsplit("/", 1)[1])
                out += ["--dep-jar", f"{m.group(1)}@{m.group(2)}/{name}={subst}"]
            else:
                out += ["--dep-jar", spec]
            i += 2; continue
        if args[i] == "--gatec" and p.get("library") == "true":
            out += ["--gatec", ",".join(x for x in args[i + 1].split(",") if x not in ("spawn", "battle"))]; i += 2; continue
        out.append(args[i]); i += 1
    res, i = [], 0
    while i < len(out):
        if out[i] == "--dep-jar-variant":
            spec = out[i + 1]
            head, coord = spec.rsplit("=", 1)
            hit = remap.get((head.split("@", 1)[0], coord))
            if hit:
                repo_, tag, pinned, subst, default = hit
                asset = variant_asset(default, head.rsplit("/", 1)[1], pinned)
                if not asset:
                    raise ValueError(f"--dep-jar-variant {spec}: its --dep-jar is re-pinned to {repo_}@{tag}/{pinned}, and "
                                     f"which asset of that release stands for {head.rsplit('/', 1)[1]} (of {default}) cannot "
                                     "be told from the names; give the version branch's workflow its variant by hand")
                spec = f"{repo_}@{tag}/{asset}={subst}"
            res += ["--dep-jar-variant", spec]; i += 2; continue
        res.append(out[i]); i += 1
    if kit_version is not None:
        res += ["--kit-version", str(kit_version)]
    return res


def remote_tags(slug):
    """The tag names of GitHub repository `slug` (git ls-remote; $LAYER_DEPS_GIT_URL's {repo} format when set, as
    tools/layer-deps.py reads a library), or None when it cannot be read."""
    url = os.environ.get("LAYER_DEPS_GIT_URL", "https://github.com/{repo}.git").format(repo=slug)
    try:
        r = subprocess.run(["git", "ls-remote", "--tags", "--refs", url], capture_output=True, text=True, encoding="utf-8",
                           timeout=60, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode:
        return None
    return [ln.split("refs/tags/", 1)[1] for ln in r.stdout.splitlines() if "refs/tags/" in ln]


def newer_recuts(p, t, tags_of=remote_tags):
    """[(group:module, pinned tag, newest re-cut)] for each port_jar pin of branch.properties `p` whose library release
    has a newer re-cut of the same version (<tag>-r<N>, the plain tag being r1): the pin is what the workflow gets,
    so a re-cut published after it is a re-resolve away (layer-deps.py resolve --port-release owner/repo@<newest>)."""
    lr = load("layer_deps_fb", "layer-deps.py")
    out = []
    for k, v in sorted(p.items()):
        m = PIN_URL.match(v.split()[0]) if k.startswith("port_jar.") and v else None
        if not m or not lr.is_version_tag(m.group(2), t):
            continue
        base = re.sub(r"-r\d+$", "", m.group(2))
        tags = tags_of(m.group(1)) or []
        cuts = [x for x in tags if x == base or (x.startswith(base + "-r") and re.fullmatch(r"-r\d+", x[len(base):]))]
        best = max(cuts, key=lr.recut_number, default=None)
        if best and lr.recut_number(best) > lr.recut_number(m.group(2)):
            out.append((k[len("port_jar."):], m.group(2), best, m.group(1)))
    return out


def trailer_args(trailers):
    """--trailer "K: V" lines for port-ci.py's commit (an agent's attribution trailers), each as given."""
    return [x for t_ in trailers or () for x in ("--trailer", t_)]


def ci(repo, t, modid, run=False, say=print, kit_version=None, tags_of=remote_tags, runner=None, here=False, trailers=()):
    """`ci --target T` (None: --all): version branch T's Port CI workflow rendered from the port branch's (ci_args), or
    for a version branch of several mods each mod's (ci_mods_args); --run regenerates and commits it (port-ci.py, once
    per workflow) in a clean checkout of the branch (worktree_for). here (--here, implies --run): in the checkout at
    `repo` as it is -- a PR's work branch into neoforge-T, not neoforge-T itself -- which must be a clean checkout of a
    version-T tree (checkout_version). trailers: --trailer lines for each commit. runner(cmd) -> exit code: the
    self-check's stand-in for running port-ci.py."""
    repo = pathlib.Path(repo).resolve()
    if t is None:                       # --all: every version branch, oldest first
        if here:
            say("fork-branches: ci --here renders one version: name it with --target"); return 2
        for v in sorted(version_branches(repo), key=mc_key):
            rc = ci(repo, v, modid, run, say, kit_version, tags_of, runner, trailers=trailers)
            if rc:
                return rc
        return 0
    if here:
        run = True
        if checkout_version(repo) != t:
            say(f"fork-branches: ci --here: the checkout is not a {t} tree (.port/{t}/branch.properties and minecraft_version "
                f"{t}); check out the work branch for {branch_name(t)} first"); return 2
        if git(repo, "status", "--porcelain", "--untracked-files=no").stdout.strip():
            say("fork-branches: ci --here: the checkout has uncommitted changes: commit or stash them first"); return 2
    if not resolve_branch(repo, branch_name(t)):
        say(f"fork-branches: no branch {branch_name(t)}"); return 2
    try:
        # --here: the version's records (its pins, its own Gate C) are read from the work branch, so a re-pin or a fix
        # committed there is what the workflow renders, not neoforge-<t>'s older state
        here_ref = "HEAD" if here else None
        mods = ci_mods_args(repo, t, kit_version, t_ref=here_ref)      # several mods: one workflow per mod; one mod: []
        if not mods and not modid:
            say("fork-branches: ci --target/--all: --modid is required"); return 2
        args = None if mods else ci_args(repo, t, modid, kit_version, t_ref=here_ref)
    except ValueError as e:
        say(f"fork-branches: {e}"); return 2
    if kit_version is None:
        say("fork-branches: Port CI kit: the newest published (port-ci.py's default; the port branch's pin is not "
            "carried over); --kit-version N pins another")
    for name, margs in mods:
        say(f"fork-branches: {branch_name(t)} ({name}): python3 tools/port-ci.py --repo <its checkout> {' '.join(margs)}")
    if not mods:
        say(f"fork-branches: {branch_name(t)}: python3 tools/port-ci.py --repo <its checkout> {' '.join(args)}")
    props = parse_props(reader_of_ref(repo, "HEAD" if here else fresh_branch(repo, branch_name(t)))(f"{REC}/{t}/{BRANCH_PROPS}"))
    for ga, tag, best, slug in newer_recuts(props, t, tags_of):
        say(f"fork-branches: WARNING {branch_name(t)} pins {ga} to {slug}'s release {tag}, and {best} is a newer re-cut "
            f"of it: re-pin it first (python3 tools/layer-deps.py resolve --repo <checkout of {branch_name(t)}> --target "
            f"{t} --port-release {slug}@{best}, commit), then run ci again")
    if not run:
        say(f"fork-branches: run it on a checkout of {branch_name(t)} (or pass --run: a worktree under build/fork-branches/; "
            f"--here: the work branch for {branch_name(t)} checked out at --repo), then push")
        return 0
    work, why = (repo, None) if here else worktree_for(repo, t)
    if work is None:
        say(f"fork-branches: {why}"); return 2
    rc = 0
    for _name, margs in mods or [("", args)]:
        rc = (runner or (lambda c: subprocess.run(c).returncode))(
            [sys.executable, str(ROOT / "tools/port-ci.py"), "--repo", str(work), *margs, *trailer_args(trailers)])
        if rc:
            break
    fk = fork_kind()
    gone = [p_ for n_, p_ in fk.port_ci_workflows(work) if n_ and n_ in fk.mods_off(work, t, None)] if rc == 0 else []
    if gone:                            # a mod t leaves off: its workflow is not t's (mods-off.txt), removed and committed
        git(work, "rm", "-q", "--", *gone)
        git(work, "commit", "-q", "-m", f"Port CI: no workflow for {', '.join(gone)} at {t} (off: .port/{t}/{fk.MODS_OFF})")
        say(f"fork-branches: {branch_name(t)}: removed {', '.join(gone)} (off at {t}: .port/{t}/{fk.MODS_OFF})")
    if rc == 0:
        on = git(work, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() if here else branch_name(t)
        say(f"fork-branches: committed on {on} in {work}; nothing pushed: git push origin {on}")
    return rc


# ---------------------------------------------------------------- CLI


def main():
    if "--self-check" in sys.argv:
        return self_check()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    vs = sub.add_parser("versions", help="the targeted Minecraft lines (templates/fork-layer/versions.json)")
    vs.add_argument("--refresh", action="store_true", help="the newest stable NeoForge per line, from the NeoForge maven")
    c = sub.add_parser("check-done"); c.add_argument("--repo", required=True); c.add_argument("--target", required=True)
    c.add_argument("--base", help="a single-version fork: the commit the change started from (recorded in REVIEW.md)")
    k = sub.add_parser("cascade"); k.add_argument("--repo", required=True)
    k.add_argument("range", metavar="FROM..TO", nargs="?", help="(not with --apply-decisions: the block names its range)")
    k.add_argument("--gates", default="ab", choices=["none", "compile", "ab", "full"],
                   help="the no-model gates per merged branch (default ab: compile, audits, Gate A/B)")
    k.add_argument("--dry-run", action="store_true")
    km = k.add_mutually_exclusive_group()
    km.add_argument("--plan", action="store_true", help="every merge on a throwaway clone, every decision found, grouped and "
                    "classified into the plan files; no real branch changes")
    km.add_argument("--apply", action="store_true", help="every merge on the real branches: mechanical and default items "
                    "resolved, an escalated file merged without the authors' change (an open REMERGE.json entry); the "
                    "versions above go on")
    km.add_argument("--apply-decisions", metavar="FILE", help="the answers (the issue's cascade-decisions block, or JSON) "
                    "applied at every version holding them, then --apply")
    k.add_argument("--to", metavar="V", help="with --apply-decisions: stop at version V of the block's range (the "
                   "round's per-version cascade step)")
    k.add_argument("--budget-lines", type=int, default=DEFAULT_BUDGET_LINES,
                   help=f"an authors' change larger than this (changed lines) is escalated, not a default (default {DEFAULT_BUDGET_LINES})")
    k.add_argument("--out", help="where the plan files go (default build/fork-branches/plan)")
    k.add_argument("--head-merge", metavar="REF", help="with --plan from the port branch: merge REF (the authors' new "
                   "commit) into the port branch on the throwaway clone first, as the round's head merge will")
    k.add_argument("--port-ref", metavar="REF", help="FROM the port branch: carry REF (a fix branch cut from the lowest "
                   "version's port_taken) in place of the port branch's tip; refused when REF holds authors' code that "
                   "version has not taken")
    k.add_argument("--upstream", metavar="REMOTE/BRANCH", help="the authors' branch --port-ref is checked against "
                   "(default: the lowest version's upstream= in its branch.properties)")
    k.add_argument("--untaken-ok", metavar="FROZEN_JSON", help="a weekly round's frozen input (round/frozen.json), passed "
                   "to each version's gates (fork-port.py --untaken-ok): the authors' commits the plan does not take do "
                   "not stop them at the upstream freeze; recorded in that version's DRIFT.md")
    k.add_argument("--reuse-ab", action="store_true", help="tools/round.py's resync step (not with MMVU_ROUND_REUSE=0): a merge "
                   "that brings records only, on a tree whose A/B green record stands, is not gated again")
    un = sub.add_parser("untaken", help="the authors' code the head carries that a version branch has not taken")
    un.add_argument("--repo", required=True); un.add_argument("--upstream", required=True, metavar="REF",
                                                              help="the authors' branch (e.g. authors/main)")
    un.add_argument("--head", help="the port branch (default: the version branches' port_branch)")
    un.add_argument("--json", action="store_true")
    ra = sub.add_parser("review-authors"); ra.add_argument("--repo", required=True); ra.add_argument("--range", required=True)
    ra.add_argument("--reviewer", required=True); ra.add_argument("--note", default="")
    ra.add_argument("--verdict", default="ok", choices=["ok", "not-ok"])
    n = sub.add_parser("add-target"); n.add_argument("--repo", required=True); n.add_argument("--target", required=True)
    n.add_argument("--parent", help="the version it is made from, or `port` for the port branch (a jump; default: the "
                                    "nearest lower version branch, else the port branch)")
    n.add_argument("--port-branch"); n.add_argument("--allow-undone-parent", action="store_true")
    f = sub.add_parser("freeze"); f.add_argument("--repo", required=True); f.add_argument("--target", required=True)
    f.add_argument("--upstream"); f.add_argument("--library", action="append", default=[])
    f.add_argument("--accept-upstream-drift", action="store_true")
    f.add_argument("--untaken-ok", metavar="FROZEN_JSON",
                   help="the round's frozen input: the authors' commits it leaves out (take_authors false) do not refuse "
                        "the freeze (default: round/frozen.json in the working directory)")
    lr = sub.add_parser("library-record"); lr.add_argument("--repo", required=True); lr.add_argument("--target", required=True)
    lr.add_argument("--dependent", required=True); lr.add_argument("--slug")
    ss = sub.add_parser("sync-shared"); ss.add_argument("--repo", required=True)
    ss.add_argument("--target", action="append", default=[], help="a version to sync (repeat; default every version branch)")
    ss.add_argument("--ci", metavar="MODID", help="also regenerate each synced version branch's Port CI workflow "
                    "(ci --run: the variant shipped-jar jobs, the newest kit); without it, ci-check's warnings are printed")
    ss.add_argument("--check", action="store_true", help="write nothing, touch no checkout: per version what a sync "
                    "would change, each hand-edited copy it would leave (to reconcile by hand), the fork's own copies of "
                    "what the library ships (adopt candidates) and code marked MV-AHEAD-OF-TEMPLATE (to harvest); exit 1 "
                    "when a version would change or has a copy to reconcile")
    ss.add_argument("--json", metavar="FILE", help="with --check: the status per version as JSON")
    rm_ = sub.add_parser("remake", help="after a hand-made merge into a version branch: re-make its files through the "
                         "version's rows, as the cascade's merge does (staged, not committed)")
    rm_.add_argument("--repo", required=True, help="the checkout of the version branch that holds the merge")
    rm_.add_argument("--branch", required=True, metavar="neoforge-<v>")
    cu = sub.add_parser("cutout-check", help="a version branch crossing into 26.1.2: each entityCutout / entityCutoutNoCull "
                        "/ entityCutoutCull call named for what its parent version's line meant (CATALOG V60)")
    cu.add_argument("--repo", required=True, help="the checkout of the version branch (--fix needs it checked out there)")
    cu.add_argument("--branch", required=True, metavar="neoforge-<v>")
    cu.add_argument("--fix", action="store_true", help="rename the calls whose meaning was lost (never committed)")
    ci_ = sub.add_parser("ci"); ci_.add_argument("--repo", required=True)
    cit = ci_.add_mutually_exclusive_group(required=True)
    cit.add_argument("--target"); cit.add_argument("--all", action="store_true", help="every version branch")
    cit.add_argument("--head", action="store_true", help="the head (port) branch: its workflow regenerated from itself, "
                     "the kit moved to the newest (ci-check names it when it ignores no round records)")
    ci_.add_argument("--modid", help="required with --target/--all (not for a version branch of several mods: each mod's "
                     "is read from its folder); with --head the workflow's own (a different one refuses)")
    ci_.add_argument("--run", action="store_true")
    ci_.add_argument("--here", action="store_true", help="with --target: regenerate and commit in the checkout at --repo "
                     "(a PR's work branch into neoforge-<target>, a clean tree of that version), not in neoforge-<target>")
    ci_.add_argument("--trailer", action="append", default=[], metavar='"KEY: VALUE"',
                     help="a line added to the end of each commit message (an agent's attribution trailers)")
    cc = sub.add_parser("ci-check", help="warn about version branches whose Port CI workflow is older than the kit or "
                        "boots no jar of a variant they keep shipped-jar expectations for, and about a head branch whose "
                        "workflow is older than the kit or runs the full Port CI for a ledger or README commit")
    cc.add_argument("--repo", required=True); cc.add_argument("--target", action="append", default=[])
    cc.add_argument("--kit-version", type=int, help="the kit to compare with (default: the newest published)")
    ci_.add_argument("--kit-version", type=int, help="the Port CI kit to pin (default: the newest published, not the "
                     "port branch's pin)")
    a = ap.parse_args()
    if a.cmd == "versions":
        return versions_cmd(a.refresh)
    why = fork_kind().refuse_layer(getattr(a, "repo", None), "fork-branches")
    if why:
        print(why); return 2
    if a.cmd == "add-target":
        return add_target(a.repo, a.target, a.parent, a.allow_undone_parent, a.port_branch)
    if a.cmd == "freeze":
        return freeze(a.repo, a.target, a.upstream, a.library, a.accept_upstream_drift, untaken=a.untaken_ok)
    if a.cmd == "library-record":
        return library_record(a.repo, a.target, a.dependent, a.slug)
    if a.cmd == "remake":
        if not re.fullmatch(r"neoforge-\d+(?:\.\d+)+", a.branch):
            ap.error(f"--branch neoforge-<version>, got {a.branch!r}")
        return remake(a.repo, a.branch.split("neoforge-", 1)[1])
    if a.cmd == "cutout-check":
        if not re.fullmatch(r"neoforge-\d+(?:\.\d+)+", a.branch):
            ap.error(f"--branch neoforge-<version>, got {a.branch!r}")
        return cutout_check(a.repo, a.branch, a.fix)
    if a.cmd == "ci" and a.head:
        if a.here:
            ap.error("--here goes with --target (the head is regenerated in its own checkout or worktree)")
        return ci_head(a.repo, a.modid, a.run, kit_version=a.kit_version, trailers=a.trailer)
    if a.cmd == "ci":
        return ci(a.repo, None if a.all else a.target, a.modid, a.run, kit_version=a.kit_version, here=a.here,
                  trailers=a.trailer)
    if a.cmd == "ci-check":
        for line in ci_check(a.repo, a.target or None, a.kit_version):
            print(line)
        return 0
    if a.cmd == "sync-shared":
        if a.json and not a.check:
            ap.error("--json goes with --check")
        if a.check and a.ci:
            ap.error("--check writes nothing: not with --ci")
        return sync_shared(a.repo, a.target or None, ci_modid=a.ci, check=a.check, json_out=a.json)
    if a.cmd == "review-authors":
        return review_authors(a.repo, a.range, a.reviewer, a.note, a.verdict)
    if a.cmd == "untaken":
        return untaken_cmd(a.repo, a.upstream, a.head, a.json)
    if a.cmd == "cascade":
        if a.head_merge and (not a.plan or a.port_ref):
            ap.error("--head-merge goes with --plan from the port branch, not with --port-ref")
        if (a.port_ref or a.upstream) and (a.apply_decisions or a.dry_run):
            ap.error("--port-ref/--upstream go with a cascade FROM..TO (plain, --plan or --apply)")
        if a.upstream and not a.port_ref:
            ap.error("--upstream is what --port-ref is checked against: pass --port-ref too")
        if a.apply_decisions:
            return apply_decisions(a.repo, a.apply_decisions, a.gates, budget=a.budget_lines, out_dir=a.out,
                                   untaken_ok=a.untaken_ok, to=a.to)
        if a.to:
            ap.error("--to goes with --apply-decisions (a FROM..TO range names its own end)")
        if not a.range:
            ap.error("cascade needs FROM..TO")
        return cascade(a.repo, a.range, a.gates, a.dry_run, mode="plan" if a.plan else "apply" if a.apply else None,
                       budget=a.budget_lines, out_dir=a.out, port_ref=a.port_ref, upstream=a.upstream,
                       untaken_ok=a.untaken_ok, head_merge=a.head_merge, reuse_ab=a.reuse_ab)
    if a.cmd == "check-done":
        return check_done(a.repo, a.target, "fork-branches", base=a.base)
    ap.print_help()
    return 2


# ---------------------------------------------------------------- self-check


_FIXTURES = {}


def _fixture_copy(kind, build, d):
    """The fixture `kind`, built once per process by build(dir) -> repo and copied (git directory, work tree, build
    outputs, mtimes) into d/fork: the same repository each time, at a fraction of the cost of building it."""
    if kind not in _FIXTURES:
        shared = os.environ.get("FB_FIXTURE_CACHE")   # a directory several processes share (test-port-tools.sh's)
        done = pathlib.Path(shared) / kind / "fork" if shared else None
        if done is not None and (done / ".fixture-complete").is_file():
            _FIXTURES[kind] = done
        elif done is not None:
            if done.parent.exists():
                shutil.rmtree(done.parent, ignore_errors=True)
            built = build(done.parent / "build")
            shutil.copytree(built, done, symlinks=True)
            (done / ".fixture-complete").write_bytes(b"")
            shutil.rmtree(done.parent / "build", ignore_errors=True)
            _FIXTURES[kind] = done
        else:
            import atexit
            base = pathlib.Path(tempfile.mkdtemp(prefix=f"fb-fixture-{kind}-"))
            atexit.register(shutil.rmtree, base, True)
            _FIXTURES[kind] = build(base)
    r = pathlib.Path(d) / "fork"
    shutil.copytree(_FIXTURES[kind], r, symlinks=True, ignore=shutil.ignore_patterns(".fixture-complete"))
    def g(*a, cwd=r): return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
    return r, g, _fixture_run


def _fixture_run(*a):
    x = subprocess.run([sys.executable, *a], capture_output=True, text=True, encoding="utf-8")
    if x.returncode: raise RuntimeError(f"{a}: {x.stdout}{x.stderr}")
    return x.stdout


FIXTURE = ROOT / "tools/fixtures/version-branches.fi"


def _fixture_import(base):
    """The version-branch fixture: port branch neoforge-1.21.1 and version branches neoforge-1.21.3/.4/.5 stacked on it,
    each version done, with the records a migration from the removed layer left (.port/<v>/MIGRATED.json maps the layer
    commits their GATES.md and REVIEW.md name): the shape of a migrated fork. tools/fixtures/version-branches.fi is a
    `git fast-export` of it, frozen when the layer route was removed (the same commits every run); a legacy layer branch
    neoforge-1.21.x (history: ignored) is added beside it, and checked out (the tool's own calls never refuse it;
    only a command-line run on that checkout is refused)."""
    r = pathlib.Path(base) / "fork"; r.mkdir(parents=True)
    def g(*a): return subprocess.run(["git", "-C", str(r), *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
    g("init", "-q", "-b", "neoforge-1.21.1"); g("config", "user.email", "a@b"); g("config", "user.name", "a")
    with open(FIXTURE, "rb") as f:
        subprocess.run(["git", "-C", str(r), "fast-import", "--quiet"], stdin=f, capture_output=True, check=True)
    g("checkout", "-q", "-f", "neoforge-1.21.1")
    port = g("rev-parse", "HEAD")
    files = {".multiversion/base.properties": b"minecraft_version=1.21.1\n",
             ".multiversion/targets/1.21.3/target.properties": b"prop.minecraft_version=1.21.3\n"}
    files.update(ref_files(r, port))
    g("branch", "neoforge-1.21.x", commit_tree(r, files, {}, port, "layer: legacy, history only"))
    g("checkout", "-q", "neoforge-1.21.x")       # parked off the port branch (a version's worktree may take that)
    return r


def _migrated_fixture(d):
    """The version-branch fixture (_fixture_import), imported once per process, then copied."""
    return _fixture_copy("migrated", _fixture_import, pathlib.Path(d) / "a")


def _authors(r, g, edits, msg):
    """A commit on the port branch: {path: (old, new)} replacements or {path: text}."""
    g("checkout", "-q", "neoforge-1.21.1")
    for p_, e in edits.items():
        f = r / p_
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(e if isinstance(e, str) else f.read_text(encoding="utf-8").replace(*e), encoding="utf-8")
    g("add", "-A"); g("commit", "-qm", msg)
    g("checkout", "-q", "neoforge-1.21.x")


def _hand(w, edits, msg):
    for p_, e in edits.items():
        f = w / p_
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(e if isinstance(e, str) else f.read_text(encoding="utf-8").replace(*e), encoding="utf-8")
    git(w, "add", "-A", check=True); git(w, "commit", "-qm", msg, check=True)


def _check_port_taken(expect):
    """The review findings t6/t7: an authors' change no run took is offered again (port_taken), and an open entry
    spans from the earliest change it has not taken."""
    am = "src/main/java/com/example/mod/mixin/AMixin.java"
    em = "src/main/java/com/example/mod/ExampleMod.java"
    rm5 = lambda r: remerge_entries(ref_files(r, resolve_branch(r, "neoforge-1.21.5")).get(".port/1.21.5/REMERGE.json", b""))
    # t6: a second stop on the same file keeps the first change in the entry (HEAD->TAIL and tick->tock)
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        # #263: a port branch named for its version (the fixture's neoforge-1.21.1) is FROM by its bare version too
        port0 = cascade_nodes(r, "port..1.21.5")[0]
        spans = {sp: cascade_nodes(r, sp)[2] for sp in ("port..1.21.5", f"{port0}..1.21.5", f"{port0[len('neoforge-'):]}..1.21.5")}
        expect(port0.startswith("neoforge-") and set(spans.values()) == {0},
               f"cascade FROM: the version-named port branch {port0} by its name, `port` or its bare version starts the chain: {spans}")
        expect(cascade_nodes(r, "1.21.4..1.21.5")[2] == 2, "cascade FROM: a version branch's bare version still names that branch")
        w5, _w = worktree_for(r, "1.21.5")
        (w5 / am).write_bytes((w5 / am).read_bytes().replace(b"void h() {}", b"void h() { mine(); }").replace(b"\n", b"\r\n"))
        git(w5, "commit", "-qam", "1.21.5's own AMixin (CRLF)", check=True)
        _authors(r, g, {am: ('@At("HEAD")', '@At("TAIL")')}, "authors: HEAD->TAIL")
        rc1, _o = _quiet(cascade, r, "port..1.21.5", "none")
        _authors(r, g, {am: ('method = "tick"', 'method = "tock"')}, "authors: tick->tock")
        rc2, out = _quiet(cascade, r, "port..1.21.5", "none")
        ents = [c for c in rm5(r) if c.get("overlay") == am]
        expect(rc1 == 1 and rc2 == 1 and len(ents) == 1 and '-\x20@Inject(method = "tick", at = @At("HEAD"))' in ents[0].get("diff", "")
               and '+\x20@Inject(method = "tock", at = @At("TAIL"))' in ents[0].get("diff", ""),
               f"t6: a second stop on a still-open file keeps the first change in its entry (both diffs): "
               f"{[c.get('since') for c in ents]} {out[-300:]}")
        expect("nothing was pushed: git push origin neoforge-1.21.3 neoforge-1.21.4" in out and "keep-current/" not in out,
               f"t6: outside a round the cascade closes with the plain push, as before: {out[-300:]}")
    # t7: a real conflict in the same merge (merge undone): after the hand merge the next cascade offers the change again
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {am: ("void h() {}", "void h() { mine(); }"), em: ("Thing t;", "Thing t; int h5;")}, "hand 1.21.5")
        _authors(r, g, {am: ('@At("HEAD")', '@At("TAIL")'), em: ("Thing t;", "Thing t; int authors;")}, "authors")
        rc, out = _quiet(cascade, r, "port..1.21.5", "none")
        expect(rc == 1 and "STOPPED at 1.21.5" in out and em in out and not rm5(r),
               f"t7: a conflict and a carried file in one merge: the merge undone, nothing written yet: {out[-300:]}")
        git(w5, "merge", "--no-edit", "neoforge-1.21.4")
        (w5 / em).write_text("package com.example.mod;\nimport new.Thing;\npublic class ExampleMod { Thing t; int authors; int h5; "
                             "void a() { x.newCall(); } }\n", encoding="utf-8")
        git(w5, "add", "-A", check=True); git(w5, "commit", "-qm", "resolved by hand", check=True)
        rc, out = _quiet(cascade, r, "port..1.21.5", "none")
        ents = [c for c in rm5(r) if c.get("overlay") == am]
        why = target_done(r, "1.21.5")
        expect(rc == 1 and "STOPPED at 1.21.5" in out and len(ents) == 1 and '+\x20@Inject(method = "tick", at = @At("TAIL"))' in ents[0].get("diff", "")
               and any("did not merge into " + am in w for w in why),
               f"t7: after the hand merge the next cascade offers the authors' AMixin change again and records it open: "
               f"{out[-400:]} {why}")


def _check_regenerate(expect):
    """#368: a version's generated files (.port/GENERATED.json) are remade after each hop's merge, from the merged code,
    and committed on their own before the gates; a regeneration that fails stops the cascade red at that version.
    (Nothing declared runs nothing: fork-port.py self_check_regenerate.)"""
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        vs = [b[len("neoforge-"):] for b in git(r, "for-each-ref", "--format=%(refname:short)", "refs/heads/neoforge-*")
              .stdout.split() if b in ("neoforge-1.21.3", "neoforge-1.21.4", "neoforge-1.21.5")]
        spec = {"generated": [{"paths": ["gen/"], "gradle": ["remakeStore"]}]}
        for v in vs:
            w, _w = worktree_for(r, v)
            (w / ".port").mkdir(exist_ok=True)
            (w / ".port/GENERATED.json").write_text(json.dumps(spec) + "\n", encoding="utf-8")
            (w / "gen").mkdir(exist_ok=True)
            (w / "gen/store.txt").write_text("made from v = 1\n", encoding="utf-8")
            git(w, "add", "-A", check=True); git(w, "commit", "-qm", "the generated store", check=True)
        plain = "src/main/java/com/example/mod/Plain.java"
        _authors(r, g, {plain: ("int v = 1;", "int v = 2;")}, "authors: v = 2")
        red = set()

        def fake(w_, tasks, log_):
            t_ = next(x for x in vs if worktree_for(r, x)[0] and pathlib.Path(worktree_for(r, x)[0]).resolve()
                      == pathlib.Path(w_).resolve())
            if t_ in red:
                return 1
            v_ = re.search(r"int v = (\d+);", (pathlib.Path(w_) / plain).read_text(encoding="utf-8"))
            (pathlib.Path(w_) / "gen/store.txt").write_text(f"made from v = {v_[1] if v_ else '?'}\n", encoding="utf-8")
            return 0
        m = fp()
        real = m.regenerate_generated
        m.regenerate_generated = lambda *a_, **k_: real(*a_, **dict(k_, runner=fake, pins=False))
        try:
            rc, out = _quiet(cascade, r, "port..1.21.5", "none")
            got = {v: (git(r, "show", f"neoforge-{v}:gen/store.txt").stdout.strip(),
                       git(r, "log", "-1", "--format=%s", f"neoforge-{v}").stdout.strip()) for v in vs}
            expect(rc == 0 and vs and all(s_ == "made from v = 2" and m_.startswith(f"regenerate gen/ for {v}")
                                          for v, (s_, m_) in got.items()),
                   f"THE MEASURED CASE: each hop's generated store is remade from the merged code and committed on its "
                   f"own: {got} {out[-400:]}")
            _authors(r, g, {plain: ("int v = 2;", "int v = 3;")}, "authors: v = 3")
            red.add(vs[1])
            rc, out = _quiet(cascade, r, "port..1.21.5", "none")
            expect(rc == 1 and f"| {vs[1]} | merged, RED (regenerate) |" in out and f"STOPPED at {vs[1]}" in out
                   and git(r, "show", f"neoforge-{vs[0]}:gen/store.txt").stdout.strip() == "made from v = 3"
                   and vs[1] in ungated(r),
                   f"a regeneration that fails stops the cascade red there, the merge recorded ungated: {out[-500:]}")
            # the fix lands; the re-run gates the earlier merge -- and remakes first, or it gates the stale store
            red.discard(vs[1])
            rc, out = _quiet(cascade, r, "port..1.21.5", "ab", runner=lambda w_, t_, g_, s_=print: 0)
            got = {v: git(r, "show", f"neoforge-{v}:gen/store.txt").stdout.strip() for v in vs}
            expect(rc == 0 and all(s_ == "made from v = 3" for s_ in got.values()) and vs[1] not in ungated(r)
                   and "gating it now" in out,
                   f"a re-run that gates an earlier merge remakes its generated files first: {got} {out[-500:]}")
        finally:
            m.regenerate_generated = real


def _check_regenerate_parent(expect):
    """KI-51 (a fork's): a store whose ENTRIES come from the shared code and whose compiled form is each version's,
    declared "merge": "parent". The head adds an entry; each hop takes the merged-in store and remakes it with its own
    build, so the new entry reaches every version, compiled by that version. With the default ("own") the version
    keeps its older entries and a remake that only recompiles them never sees the new one."""
    for mode, want_entries in (("parent", "entries: a b"), ("own", "entries: a")):
        with tempfile.TemporaryDirectory() as d:
            r, g, _run = _migrated_fixture(d)
            vs = [b[len("neoforge-"):] for b in git(r, "for-each-ref", "--format=%(refname:short)", "refs/heads/neoforge-*")
                  .stdout.split() if b in ("neoforge-1.21.3", "neoforge-1.21.4", "neoforge-1.21.5")]
            spec = json.dumps({"generated": [{"paths": ["gen/"], "gradle": ["recompileStore"], "merge": mode}]}) + "\n"
            for v in vs:
                w, _w = worktree_for(r, v)
                (w / ".port").mkdir(exist_ok=True)
                (w / ".port/GENERATED.json").write_text(spec, encoding="utf-8")
                (w / "gen").mkdir(exist_ok=True)
                (w / "gen/store.txt").write_text(f"entries: a\nby: {v}\n", encoding="utf-8")
                git(w, "add", "-A", check=True); git(w, "commit", "-qm", "the generated store", check=True)
            _authors(r, g, {".port/GENERATED.json": spec, "gen/store.txt": "entries: a b\nby: head\n"}, "a new entry")

            def fake(w_, tasks, log_):      # recompiles what the store holds: keeps its entries, compiled by this version
                t_ = next(x for x in vs if pathlib.Path(worktree_for(r, x)[0]).resolve() == pathlib.Path(w_).resolve())
                f = pathlib.Path(w_) / "gen/store.txt"
                f.write_text(f.read_text(encoding="utf-8").splitlines()[0] + f"\nby: {t_}\n", encoding="utf-8")
                return 0
            m = fp()
            real = m.regenerate_generated
            m.regenerate_generated = lambda *a_, **k_: real(*a_, **dict(k_, runner=fake, pins=False))
            try:
                rc, out = _quiet(cascade, r, "port..1.21.5", "none")
                got = {v: git(r, "show", f"neoforge-{v}:gen/store.txt").stdout.strip() for v in vs}
                expect(rc == 0 and vs and all(s_ == f"{want_entries}\nby: {v}" for v, s_ in got.items()),
                       f"merge {mode}: each version's store is {want_entries!r}, compiled by that version: {got} {out[-400:]}")
            finally:
                m.regenerate_generated = real


def _check_decisions_before_gates(expect):
    """cascade --apply-decisions on a version not merged yet (the round's mergeup step): the plan's decisions are in
    before anything is regenerated or gated, and the one gate run's own uncommitted record blocks nothing after it
    (weekly round 2026-12-30: the build failed on the authors' code the plan held, then the remake refused the gate
    run's COST.md, twice, and the round blocked)."""
    em, pl = ("src/main/java/com/example/mod/ExampleMod.java", "src/main/java/com/example/mod/Plain.java")
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        vs = ("1.21.3", "1.21.4", "1.21.5")
        spec = {"generated": [{"paths": ["gen/"], "gradle": ["remakeStore"]}]}
        for v in vs:
            w, _w = worktree_for(r, v)
            (w / ".port").mkdir(exist_ok=True)
            (w / ".port/GENERATED.json").write_text(json.dumps(spec) + "\n", encoding="utf-8")
            (w / "gen").mkdir(exist_ok=True)
            (w / "gen/store.txt").write_text("v = 1\n", encoding="utf-8")
            (w / f".port/{v}/COST.md").write_text("# Cost\n", encoding="utf-8")
            git(w, "add", "-A", check=True); git(w, "commit", "-qm", "the generated store", check=True)
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {em: ("Thing t;", "Thing t; int h5;")}, "1.21.5 hand change")
        _authors(r, g, {em: ("Thing t;", "Thing t; int AUTHORS_FIX;"), pl: ("int v = 1;", "int v = 2;")}, "authors")
        pdir = pathlib.Path(d) / "plan"
        _quiet(cascade, r, "neoforge-1.21.1..1.21.5", mode="plan", out_dir=pdir)
        plan = json.loads((pdir / "CASCADE-PLAN.json").read_text(encoding="utf-8"))
        ids = [x["id"] for x in plan["decisions"] if x["file"] == em]
        dec = pathlib.Path(d) / "o__lib.decisions.json"
        dec.write_text(json.dumps({"range": "neoforge-1.21.1..1.21.5", "decisions": [
            {"id": i, "file": em, "choice": "take", "by": "plan", "reason": "theirs"} for i in ids]}), encoding="utf-8")
        builds, runs = [], []

        def compiles(w_):       # Plain's new code calls what ExampleMod's authors' change adds
            return b"AUTHORS_FIX" in (pathlib.Path(w_) / em).read_bytes()

        def fake(w_, tasks, log_):
            builds.append(compiles(w_))
            if not builds[-1]:
                return 1
            (pathlib.Path(w_) / "gen/store.txt").write_text("v = 2\n", encoding="utf-8")
            return 0

        def gates_(w_, t_, g_, s_=print):
            runs.append((t_, compiles(w_)))
            with open(pathlib.Path(w_) / f".port/{t_}/COST.md", "a", encoding="utf-8") as f_:
                f_.write("\n## fork-port.py run\n")          # fork-port.py's cost stage: appended, never committed
            return 17 if runs[-1][1] else 12
        m = fp()
        real = m.regenerate_generated
        m.regenerate_generated = lambda *a_, **k_: real(*a_, **dict(k_, runner=fake, pins=False))
        try:
            for v in vs:
                rc, out = _quiet(apply_decisions, r, dec, "ab", out_dir=pdir, runner=gates_, to=v)
                expect(rc == 0, f"THE MEASURED CASE: --apply-decisions --to {v} goes green in one command: {out[-900:]}")
            tip = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
            expect(len(ids) == 1 and runs == [(v, True) for v in vs] and all(builds) and not ungated(r)
                   and b"AUTHORS_FIX" in tip[em] and tip["gen/store.txt"] == b"v = 2\n",
                   f"each version is built and gated once, with the decisions in: {runs} {builds} {ungated(r)}")
            # the gate run's record is still uncommitted there; the next authors' change goes up over it
            expect(git(w5, "status", "--porcelain").stdout.split()[-1:] == [".port/1.21.5/COST.md"], "control: COST.md is dirty")
            _authors(r, g, {pl: ("int v = 2;", "int v = 3;")}, "authors: v = 3")
            rc, out = _quiet(cascade, r, "port..1.21.5", "ab", runner=gates_)
            files = git(r, "log", "-1", "--format=", "--name-only", "neoforge-1.21.5").stdout
            expect(rc == 0 and "uncommitted changes" not in out and "COST.md" not in files,
                   f"a later merge-up over that record: remade, and the record in no commit of it: {out[-600:]} {files}")
        finally:
            m.regenerate_generated = real


def _check_ungated_rerun(expect):
    """A cascade stopped red at a version leaves the merge on its branch; the next run gates it instead of calling it
    up to date, and once it is green the run after says up to date and gates nothing."""
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        _authors(r, g, {"src/main/java/com/example/mod/Plain.java": ("int v = 1;", "int v = 2;")}, "authors: v = 2")
        calls = []

        def runner(red):
            return lambda w, t, gates, say=print: (calls.append(t), 12 if t in red else 0)[1]

        def killed(w, t, gates, say=print):
            raise KeyboardInterrupt("killed")
        # a gates run that never returns (killed, timed out): the record is written before the gates, so it is there
        try:
            _quiet(cascade, r, "port..1.21.3", "ab", runner=killed)
            died = False
        except KeyboardInterrupt:
            died = True
        rec0 = dict(ungated(r))
        expect(died and "1.21.3" in rec0 and "did not finish" in rec0["1.21.3"]["why"],
               f"a killed gates run leaves the merge recorded as ungated: {rec0}")
        rc1, out1 = _quiet(cascade, r, "port..1.21.5", "ab", runner=runner({"1.21.4"}))
        first, calls[:] = list(calls), []
        marked = set(ungated(r))
        rc2, out2 = _quiet(cascade, r, "port..1.21.5", "ab", runner=runner(set()))
        second, calls[:] = list(calls), []
        rc3, out3 = _quiet(cascade, r, "port..1.21.5", "ab", runner=runner(set()))
        expect(rc1 == 1 and first == ["1.21.3", "1.21.4"] and marked == {"1.21.4"} and rc2 == 0
               and second == ["1.21.4", "1.21.5"] and "merged earlier, gated now" in out2 and rc3 == 0 and calls == []
               and not ungated(r) and "| 1.21.4 | up to date |" in out3,
               f"a re-run after a red stop gates the earlier merge, then says up to date: {first} {second} {calls} "
               f"{out2[-500:]} {out3[-300:]}")


def _check_ab_reuse(expect):
    """MMVU_ROUND_REUSE unset or 1 (the default): the resync's records-only merge reuses the A/B green record of the tree (no gate run, one
    "reused A/B" line); each precondition that fails runs the gates as before; with the flag off nothing is written."""
    global kit_id
    keep_kit, keep_env = kit_id, os.environ.get(REUSE_ENV)
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        frozen = pathlib.Path(d) / "frozen.json"
        frozen.write_text('{"plan": 1}\n', encoding="utf-8")
        calls = []
        green = lambda w, t, gates, say=print: (calls.append(t), 0)[1]
        rec_f = _ungated_path(r) / AB_GREEN_FILE
        w4, _w = worktree_for(r, "1.21.4")
        w5, _w = worktree_for(r, "1.21.5")
        h5 = lambda: git(w5, "rev-parse", "HEAD").stdout.strip()

        def resync(msg, edits=None, reuse=True):
            _hand(w4, edits or {".port/1.21.4/COST.md": msg + "\n"}, msg)
            calls[:] = []
            rc, out = _quiet(cascade, r, "1.21.4..1.21.5", "ab", runner=green, untaken_ok=frozen, reuse_ab=reuse)
            return rc, out, list(calls)
        try:
            kit_id = lambda: "kit-a"
            os.environ[REUSE_ENV] = "0"
            _authors(r, g, {"src/main/java/com/example/mod/Plain.java": ("int v = 1;", "int v = 2;")}, "authors: v = 2")
            rc0, out0 = _quiet(cascade, r, "port..1.21.5", "ab", runner=green, untaken_ok=frozen)
            rc, out, ran = resync("flag off", reuse=True)
            expect(rc0 == 0 and calls == ["1.21.5"] and not rec_f.exists() and "reused A/B" not in out + out0
                   and "A/B runs" not in out, f"flag off: the gates run, no record written, no reuse line: {ran} {out[-300:]}")
            os.environ[REUSE_ENV] = "1"
            rc, out, ran = resync("first green, recorded")
            rec = json.loads(rec_f.read_text(encoding="utf-8")).get("1.21.5", {})
            expect(rc == 0 and ran == ["1.21.5"] and rec.get("commit") == h5() and rec.get("exit") == 0
                   and "A/B runs: no A/B green record for 1.21.5" in out,
                   f"no record yet: the gates run, and the green run is recorded: {ran} {rec} {out[-300:]}")
            green_at = h5()
            os.environ.pop(REUSE_ENV)               # unset is the default: on
            rc, out, ran = resync("records only")
            expect(rc == 0 and ran == [] and f"reused A/B from {AB_GREEN_FILE} (green at {green_at[:12]}" in out
                   and not ungated(r) and json.loads(rec_f.read_text(encoding="utf-8"))["1.21.5"]["commit"] == green_at
                   and "| 1.21.5 | merged, gates exit 0 |" in out,
                   f"THE MEASURED CASE, the flag unset (the default): a records-only resync merge on a recorded green tree "
                   f"reuses it: {ran} {out[-400:]}")
            os.environ[REUSE_ENV] = "1"
            # the reused run's own exit is what the cascade reports (an 18: green, the done list open)
            d18 = json.loads(rec_f.read_text(encoding="utf-8"))
            d18["1.21.5"]["exit"] = 18
            rec_f.write_text(json.dumps(d18), encoding="utf-8")
            rc, out, ran = resync("records only, exit 18")
            expect(ran == [] and "| 1.21.5 | merged, gates exit 18 |" in out and "exit 18;" in out,
                   f"a reused record reports its own exit: {out[-300:]}")
            # a red run drops the record: the retry after it (records only since the old green) runs the gates
            red = lambda w, t, gates, say=print: (calls.append(t), 12)[1]
            _hand(w4, {".port/1.21.4/COST.md": "red\n"}, "red run")
            calls[:] = []
            rc_r, out_r = _quiet(cascade, r, "1.21.4..1.21.5", "ab", runner=red, untaken_ok=frozen, reuse_ab=False)
            gone = "1.21.5" not in json.loads(rec_f.read_text(encoding="utf-8"))
            _hand(w4, {".port/1.21.4/COST.md": "retry\n"}, "records only again")
            calls[:] = []
            rc2, out2 = _quiet(cascade, r, "1.21.4..1.21.5", "ab", runner=green, untaken_ok=frozen, reuse_ab=True)
            expect(rc_r == 1 and gone and calls == ["1.21.5"] and "reused" not in out2,
                   f"a red run drops the version's record; the retry runs the gates: {gone} {calls} {out2[-300:]}")
            mark_ungated(r, "1.21.5", h5(), "an earlier merge left ungated")
            _quiet(cascade, r, "1.21.4..1.21.5", "ab", runner=red, untaken_ok=frozen)
            expect("1.21.5" not in json.loads(rec_f.read_text(encoding="utf-8")),
                   "an earlier merge gated now and red: the record is dropped too")
            mark_ungated(r, "1.21.5")
            rc, out, ran = resync("green again after the red")
            rc, out, ran = resync("mergeup: never reused", reuse=False)
            expect(ran == ["1.21.5"] and "reused" not in out, f"the merge-up (no --reuse-ab) always runs: {ran}")
            _hand(w4, {".port/1.21.4/COST.md": "full\n"}, "full")
            calls[:] = []
            _quiet(cascade, r, "1.21.4..1.21.5", "full", runner=green, untaken_ok=frozen, reuse_ab=True)
            expect(calls == ["1.21.5"], f"--gates full (Gate C) is never reused: {calls}")
            rc, out, ran = resync("code", {"src/main/java/com/example/mod/Plain.java": ("int v = 2;", "int v = 3;")})
            expect(ran == ["1.21.5"] and "file(s) the gates read changed" in out, f"a code change merged: the gates run: {ran} {out[-300:]}")
            rc, out, ran = resync("ci", {".github/workflows/other.yml": "on: push\n"})
            expect(ran == ["1.21.5"] and ".github/workflows/other.yml" in out, f".github/ changed: the gates run: {ran} {out[-300:]}")
            kit_id = lambda: "kit-b"
            rc, out, ran = resync("another kit")
            expect(ran == ["1.21.5"] and "differ from the record's" in out, f"another migrator kit: the gates run: {ran}")
            frozen.write_text('{"plan": 2}\n', encoding="utf-8")
            rc, out, ran = resync("another frozen input")
            expect(ran == ["1.21.5"] and "differ from the record's" in out, f"another frozen input: the gates run: {ran}")
            os.environ["JAVA_HOME"], keep_jh = "/elsewhere", os.environ.get("JAVA_HOME")
            try:
                rc, out, ran = resync("another JAVA_HOME")
            finally:
                os.environ.pop("JAVA_HOME") if keep_jh is None else os.environ.__setitem__("JAVA_HOME", keep_jh)
            expect(ran == ["1.21.5"] and "differ from the record's" in out, f"another environment: the gates run: {ran}")
            # the direct checks: what is "records only" for 1.21.5, the record's exit, its ancestry, the merge's change
            rc, out, ran = resync("recorded again")
            expect(ran == ["1.21.5"], f"re-recorded under the restored environment: {ran}")
            at = h5()
            ok_ = lambda **k: (ab_reusable(r, w5, "1.21.5", frozen, **k)[0] or {}).get("commit")
            expect(ok_() == at and ok_(ok=(0, 18)) == at, "the record stands for its own commit")
            for p_, txt, why in ((".port/1.21.5/logs-known-absent.txt", "x.log\n", "an input of .port/1.21.5/"),
                                 (".port/1.21.5/GATES-RED.md", "red\n", "GATES-RED.md decides the exit"),
                                 (".port/branch.gradle", "// x\n", "the build script"),
                                 ("src/main/resources/x.json", "{}\n", "a resource")):
                _hand(w5, {p_: txt}, why)
                expect(ok_() is None, f"{p_} changed since the record ({why}): no reuse")
                git(w5, "reset", "-q", "--hard", at, check=True)
            # REMERGE.json (round #129: a cascade decision cleared after the merge-up's gates): entries only removed is
            # reused; an entry added or changed, or a file that does not read, is not
            ent = {"overlay": "src/main/java/com/example/mod/Plain.java", "reason": "conflict", "since": "abc1234"}
            rm_ = ".port/1.21.5/REMERGE.json"
            git(w5, "reset", "-q", "--hard", at, check=True)
            _hand(w5, {rm_: json.dumps({"conflicts": [ent, dict(ent, overlay="B.java")]})}, "two open entries")
            note_ab_green(r, w5, "1.21.5", frozen, 0)
            at2 = h5()
            _hand(w5, {rm_: json.dumps({"conflicts": [ent]})}, "a decision cleared")
            expect(ok_() == at2, "REMERGE.json lost an entry since the record (a decision cleared): reused")
            git(w5, "reset", "-q", "--hard", at2, check=True)
            for txt, why in ((json.dumps({"conflicts": [ent, dict(ent, overlay="C.java")]}), "an entry added"),
                             (json.dumps({"conflicts": [dict(ent, since="def5678"), dict(ent, overlay="B.java")]}), "an entry changed"),
                             ("{not json", "a file that does not read")):
                _hand(w5, {rm_: txt}, why)
                expect(ok_() is None, f"REMERGE.json: {why} since the record: no reuse")
                git(w5, "reset", "-q", "--hard", at2, check=True)
            git(w5, "reset", "-q", "--hard", at, check=True)
            note_ab_green(r, w5, "1.21.5", frozen, 0)
            _hand(w5, {".port/1.21.5/COST.md": "c\n", ".port/1.21.3/X.md": "x\n", "NOTES.md": "n\n"}, "records")
            expect(ok_() == at, "its own run outputs, another version's records and a document: still reused")
            git(w5, "reset", "-q", "--hard", at, check=True)
            data = json.loads(rec_f.read_text(encoding="utf-8"))
            rec_f.write_text(json.dumps(dict(data, **{"1.21.5": dict(data["1.21.5"], exit=17)})), encoding="utf-8")
            expect(ok_() == at and ok_(ok=(0, 18)) is None, "an exit-17 record: the resync takes it, t_gates (0, 18) does not")
            twin = git(w5, "commit-tree", f"{at}^{{tree}}", "-p", f"{at}~1", "-m", "same tree, off the branch").stdout.strip()
            rec_f.write_text(json.dumps(dict(data, **{"1.21.5": dict(data["1.21.5"], commit=twin)})), encoding="utf-8")
            expect(twin and ok_() is None, "a record whose commit (the same tree) is not an ancestor of HEAD: no reuse")
            rec_f.write_text(json.dumps(data), encoding="utf-8")
            # the authors' branch the drift check fetches: fetched first, its tip part of the key
            git(r, "remote", "add", "authors", str(r), check=True)
            bp = w5 / ".port/1.21.5/branch.properties"
            _hand(w5, {".port/1.21.5/branch.properties": bp.read_text(encoding="utf-8") + "upstream=authors/neoforge-1.21.1\n"},
                  "upstream")
            git(r, "fetch", "-q", "authors", check=True)
            note_ab_green(r, w5, "1.21.5", frozen, 0)
            expect(ok_() == h5(), "an authors' branch at the recorded tip: reused")
            _authors(r, g, {"src/main/java/com/example/mod/Plain.java": ("int v = 2;", "int v = 9;")}, "authors move")
            expect(ok_() is None, "the authors' branch moved since the record (fetched first): no reuse")
            note_ab_green(r, w5, "1.21.5", frozen, 0)
            git(r, "remote", "set-url", "authors", str(pathlib.Path(d) / "gone"), check=True)
            expect(ok_() is None and "cannot fetch" in ab_reusable(r, w5, "1.21.5", frozen)[1],
                   "the authors' branch cannot be fetched: no reuse")
            git(r, "remote", "set-url", "authors", str(r), check=True)
            note_ab_green(r, w5, "1.21.5", frozen, 0)
            expect(ok_() == h5(), "fetchable again: reused")
            os.environ[REUSE_ENV] = "0"
            expect(ok_() is None and not reuse_on(), "MMVU_ROUND_REUSE=0: never reused")
            os.environ.pop(REUSE_ENV)
            expect(ok_() == h5() and reuse_on(), "MMVU_ROUND_REUSE unset: on (the default)")
        finally:
            kit_id = keep_kit
            os.environ.pop(REUSE_ENV, None) if keep_env is None else os.environ.__setitem__(REUSE_ENV, keep_env)


def _check_check_done_rows(expect):
    """fork-port.py --check-done on a version branch's checkout writes REVIEW.md's `?` rows (the skill and the REVIEW.md
    header say so; reviewers called review_skeleton by hand); off the branch it writes nothing. And the parent is read
    from origin when the local parent branch is behind it (after a fetch), so the rows are not stale."""
    import contextlib, io
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w4, _w = worktree_for(r, "1.21.4")
        _hand(w4, {"src/main/java/com/example/mod/Plain.java": ("int v = 1;", "int v = 41;")}, "1.21.4: its own change")
        rv = w4 / ".port/1.21.4/REVIEW.md"
        before = rv.read_text(encoding="utf-8")
        w3, _w = worktree_for(r, "1.21.3")               # a checkout on another version branch: off 1.21.4's
        old = sys.argv
        try:
            sys.argv = ["fork-port.py", "--repo", str(w3), "--target", "1.21.4", "--check-done"]
            with contextlib.redirect_stdout(io.StringIO()) as off:
                rc_off = fp().main()
            sys.argv = ["fork-port.py", "--repo", str(w4), "--target", "1.21.4", "--check-done"]
            with contextlib.redirect_stdout(io.StringIO()) as on:
                rc_on = fp().main()
        finally:
            sys.argv = old
        after = rv.read_text(encoding="utf-8")
        expect(rc_off == UNDONE_EXIT and rc_on == UNDONE_EXIT and before != after
               and "| changed | src/main/java/com/example/mod/Plain.java | ? | ? |" in after
               and after.startswith(before.rstrip("\n")) and "nothing written" in off.getvalue(),
               f"--check-done on the branch's checkout adds the `?` row, off it nothing: {on.getvalue()[-300:]} {off.getvalue()[-200:]}")
        # a stale local parent: origin's neoforge-1.21.3 has a commit the local branch lacks, and 1.21.4 merged it
        _hand(w3, {"src/main/java/com/example/mod/Extra3.java": "package com.example.mod;\nclass Extra3 {}\n"}, "1.21.3: merged PR")
        x = git(w3, "rev-parse", "HEAD").stdout.strip()
        git(r, "update-ref", "refs/remotes/origin/neoforge-1.21.3", x, check=True)
        git(w3, "reset", "-q", "--hard", "HEAD~1", check=True)            # the local branch left behind by a fetch
        git(w4, "merge", "-q", "--no-edit", x, check=True)
        head4 = git(w4, "rev-parse", "HEAD").stdout.strip()
        expect(parent_base(r, w4, "1.21.4", head4)[1] == x and fresh_branch(r, "neoforge-1.21.3") == x,
               f"the parent is origin's when the local branch is behind it: {parent_base(r, w4, '1.21.4', head4)} {x}")
        git(w3, "reset", "-q", "--hard", x, check=True)
        _hand(w3, {"src/main/java/com/example/mod/Extra3.java": "package com.example.mod;\nclass Extra3 { int a; }\n"}, "local")
        expect(fresh_branch(r, "neoforge-1.21.3") == git(w3, "rev-parse", "HEAD").stdout.strip(),
               "the local parent when it is ahead of origin (a merge not pushed yet)")


def _check_inventory_settles(expect):
    """INVENTORY-CHECK.json: a done check that rewrites it says the commit is all that is left (not "run fork-port",
    which it just did); once committed the next check passes, from the branch's checkout and from another one."""
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        t = "1.21.4"
        w, _w = worktree_for(r, t)
        _hand(w, {f".port/{t}/INVENTORY-CHECK.json": "{}\n"}, "a stale account")
        first = [x for x in target_done(w, t, write=True) if "INVENTORY-CHECK" in x]
        expect(len(first) == 1 and "commit .port/1.21.4/INVENTORY-CHECK.json (no re-run needed)" in first[0]
               and "run tools/fork-port.py" not in first[0],
               f"the run that rewrote the account names the commit as the one step left: {first}")
        git(w, "add", "-A", check=True); git(w, "commit", "-qm", "the fresh account", check=True)
        second = [x for x in target_done(w, t, write=True) if "inventory" in x]
        other = [x for x in target_done(r, t) if "inventory" in x]
        expect(second == [] and other == [], f"committed, the account settles: {second} / {other}")
        _hand(w, {f".port/{t}/INVENTORY-CHECK.json": "{}\n"}, "stale again")
        ro = [x for x in target_done(r, t) if "INVENTORY-CHECK" in x]
        expect(len(ro) == 1 and "run tools/fork-port.py" in ro[0],
               f"a check that cannot rewrite it (another checkout) still names the run: {ro}")


def _check_push_advice(expect):
    """The cascade's closing advice: outside a round, push the branches (as before); in a round, the work-branch PR."""
    plain = push_advice(["1.21.3", "1.21.4"], False)
    expect(plain == "fork-branches: nothing was pushed: git push origin neoforge-1.21.3 neoforge-1.21.4", plain)
    rnd = push_advice(["1.21.3", "1.21.4"], True)
    expect("git push origin neoforge-1.21.3:keep-current/<date>-1.21.3" in rnd and "open its PR into neoforge-1.21.3" in rnd
           and "then neoforge-1.21.4 the same way" in rnd and "nothing was pushed: git push" not in rnd,
           f"in a round the advice is the keep-current PR, never a direct push: {rnd}")


def _check_mods_off(expect):
    """A mod a version branch leaves off (.port/<t>/mods-off.txt, #365): `ci` renders no workflow for it at t and --run
    removes the one there; ci-check neither calls it missing nor stays quiet about a leftover; its gate record is not
    asked for at t (mod_records); the line deleted, the next `ci --run` renders it again (tools/rung-off.py on)."""
    ld = load("layer_deps_fb", "layer-deps.py")
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d) / "multi"
        r.mkdir()
        g = lambda *a: git(r, *a, check=True)
        g("init", "-q", "-b", "neoforge-1.21.1"); g("config", "user.email", "t@example.invalid"); g("config", "user.name", "t")
        ld.several_mods_fixture(r, "1.21.1")
        g("add", "-A"); g("commit", "-qm", "two mods at 1.21.1")
        g("checkout", "-q", "-b", "neoforge-1.21.4")
        for n in ("alpha", "zeta"):
            f = r / n / "gradle.properties"
            f.write_text(f.read_text(encoding="utf-8").replace("minecraft_version=1.21.1", "minecraft_version=1.21.4"),
                         encoding="utf-8")
        (r / ".port/1.21.4").mkdir(parents=True)
        (r / f".port/1.21.4/{BRANCH_PROPS}").write_text("parent=neoforge-1.21.1\nport_branch=neoforge-1.21.1\n",
                                                         encoding="utf-8")
        (r / ".port/1.21.4/mods-off.txt").write_text("zeta until modrinth:some-pack@datapack  # no 1.21.4 build yet\n",
                                                     encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "1.21.4, zeta off")
        g("checkout", "-q", "neoforge-1.21.1")
        names = lambda: [n for n, _a in ci_mods_args(r, "1.21.4")]
        expect(names() == ["alpha"], f"ci: no command for the mod 1.21.4 leaves off: {names()}")
        nl = [l for l in ci_check(r, ["1.21.4"], kit_version=False) if "WARNING" in l]
        expect(len(nl) == 1 and "port-ci-zeta.yml: zeta is off at 1.21.4" in nl[0] and "missing" not in nl[0],
               f"ci-check: the off mod's leftover workflow named, never called missing: {nl}")
        said, ran = [], []
        rc = ci(r, "1.21.4", None, run=True, say=said.append, kit_version=7, tags_of=lambda s_: [],
                runner=lambda c: (ran.append(c), 0)[1])
        have = git(r, "ls-tree", "--name-only", "neoforge-1.21.4", ".github/workflows/").stdout.split()
        expect(rc == 0 and len(ran) == 1 and ".github/workflows/port-ci-zeta.yml" not in have
               and ".github/workflows/port-ci-alpha.yml" in have and any("removed" in l for l in said),
               f"ci --run: alpha rendered, zeta's workflow removed and committed at 1.21.4: {said} {have}")
        left = [l for l in ci_check(r, ["1.21.4"], kit_version=False) if "WARNING" in l and "zeta" in l]
        expect(not left, f"ci-check: nothing said of the off mod once it has no workflow at 1.21.4: {left}")
        expect(git(r, "ls-tree", "--name-only", "neoforge-1.21.1", ".github/workflows/").stdout.count("port-ci-") == 2,
               "the port branch keeps both workflows: off is 1.21.4's alone")
        work = r / "build/fork-branches/1.21.4"
        expect([m for m, _d in mod_records(work, "1.21.4")] == ["alpha"],
               f"the done check asks no gate record of the off mod at 1.21.4: {mod_records(work, '1.21.4')}")
        (work / ".port/1.21.4/mods-off.txt").write_text("# none\n", encoding="utf-8")
        git(work, "commit", "-qam", "zeta back on", check=True)
        nl = [l for l in ci_check(r, ["1.21.4"], kit_version=False) if "WARNING" in l]
        expect(len(nl) == 1 and "port-ci-zeta.yml: missing (the port branch" in nl[0] and names() == ["alpha", "zeta"],
               f"the line gone: zeta's workflow is missing again and ci renders it: {nl} {names()}")
        # #396 4-5: --here renders on the work branch checked out (a PR's, into neoforge-1.21.4), not on the version
        # branch, and --trailer reaches each port-ci.py commit; a checkout of another version is refused
        git(work, "checkout", "-q", "-b", "keep-current/fix-1.21.4", check=True)
        said, ran, seen = [], [], []
        G_, orig_ = globals(), globals()["ci_mods_args"]
        G_["ci_mods_args"] = lambda *a_, **k_: (seen.append(k_.get("t_ref")), orig_(*a_, **k_))[1]
        try:     # #401 review: --here reads the version's records (pins, own Gate C) from the work branch, not neoforge-<t>
            ci(work, "1.21.4", None, say=said.append, kit_version=7, tags_of=lambda s_: [], here=True,
               runner=lambda c: 0)
            ci(r, "1.21.4", None, say=said.append, kit_version=7, tags_of=lambda s_: [])
        finally:
            G_["ci_mods_args"] = orig_
        expect(seen == ["HEAD", None], f"ci --here reads the work branch (HEAD), plain ci neoforge-<t>: {seen}")
        said, ran = [], []
        rc = ci(work, "1.21.4", None, say=said.append, kit_version=7, tags_of=lambda s_: [], here=True,
                trailers=["Co-Authored-By: Some One <one@example.invalid>"], runner=lambda c: (ran.append(c), 0)[1])
        expect(rc == 0 and len(ran) == 2 and all(pathlib.Path(c[c.index("--repo") + 1]).resolve() == work.resolve()
                                                 and c[-2:] == ["--trailer", "Co-Authored-By: Some One <one@example.invalid>"]
                                                 for c in ran)
               and "committed on keep-current/fix-1.21.4" in said[-1],
               f"ci --here: port-ci.py on the work branch's checkout, with the trailers: {rc} {ran} {said}")
        said = []
        expect(ci(r, "1.21.4", None, say=said.append, kit_version=7, here=True) == 2 and "not a 1.21.4 tree" in said[-1]
               and ci(r, None, None, say=said.append, here=True) == 2,
               f"ci --here: a checkout of another version, or --all, is refused: {said}")
        git(work, "checkout", "-q", "neoforge-1.21.4", check=True)


def _check_ci_several_mods(expect):
    """ci on a version branch of SEVERAL MODS (#274 C2): each mod's workflow rendered from the port branch's
    port-ci-<NAME>.yml (its --mod-dir/--also-path read back, its --modid from its folder, its --dep-jar re-pinned to the
    branch's port_jar pin, the workflow-only one too), no --modid needed; ci-check and ci --head read every mod's
    workflow."""
    ld = load("layer_deps_fb", "layer-deps.py")
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d) / "multi"
        r.mkdir()
        g = lambda *a: git(r, *a, check=True)
        g("init", "-q", "-b", "neoforge-1.21.1"); g("config", "user.email", "t@example.invalid"); g("config", "user.name", "t")
        ld.several_mods_fixture(r, "1.21.1")
        g("add", "-A"); g("commit", "-qm", "two mods at 1.21.1")
        g("checkout", "-q", "-b", "neoforge-1.21.4")
        for n in ("alpha", "zeta"):
            f = r / n / "gradle.properties"
            f.write_text(f.read_text(encoding="utf-8").replace("minecraft_version=1.21.1", "minecraft_version=1.21.4"),
                         encoding="utf-8")
        rel = "https://github.com/owner/examplelib/releases/download/examplelib-1.1-mc1.21.4"
        (r / ".port/1.21.4").mkdir(parents=True)
        (r / f".port/1.21.4/{BRANCH_PROPS}").write_text(
            "parent=neoforge-1.21.1\nport_branch=neoforge-1.21.1\n"
            "substitute.com.example\\:examplelib=com.example:examplelib:1.0-mc1.21.4\n"
            f"port_jar.com.example\\:examplelib={rel}/examplelib-1.1.jar {'a' * 64}\n"
            "substitute.com.example\\:examplelib-core=com.example:examplelib-core:1.0-mc1.21.4\n"
            f"port_jar.com.example\\:examplelib-core={rel}/examplelib-core-1.1.jar {'b' * 64}\n", encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "1.21.4")
        said, ran = [], []
        rc = ci(r, "1.21.4", None, run=True, say=said.append, kit_version=7, tags_of=lambda s_: [],
                runner=lambda c: (ran.append(c), 0)[1])
        dep = lambda c: [c[i + 1] for i in range(len(c) - 1) if c[i] == "--dep-jar"]
        arg = lambda c, k: c[c.index(k) + 1]
        expect(rc == 0 and len(ran) == 2 and [arg(c, "--mod-dir") for c in ran] == ["alpha", "zeta"]
               and [arg(c, "--modid") for c in ran] == ["examplealpha", "examplezeta"]
               and dep(ran[0]) == ["owner/examplelib@examplelib-1.1-mc1.21.4/examplelib-1.1.jar="
                                   "com.example:examplelib:1.0-mc1.21.4"]
               and dep(ran[1]) == ["owner/examplelib@examplelib-1.1-mc1.21.4/examplelib-core-1.1.jar="
                                   "com.example:examplelib-core:1.0-mc1.21.4"]
               and all(arg(c, "--also-path") == "shared" and c[-4:] == ["--kit-version", "7", "--branch", "neoforge-1.21.4"]
                       for c in ran)
               and sum("python3 tools/port-ci.py" in l for l in said) == 2,
               f"ci --run on a version branch of several mods: each mod's workflow, no --modid: {said} {ran}")
        said.clear()
        expect(ci(r, "1.21.4", None, say=said.append, kit_version=7, tags_of=lambda s_: []) == 0 and len(ci_mods_args(r, "1.21.4")) == 2,
               f"ci without --run: the two commands printed: {said}")
        # the port branch with no workflow per mod: refused, saying how to install them
        g("checkout", "-q", "neoforge-1.21.1")
        g("rm", "-q", ".github/workflows/port-ci-alpha.yml", ".github/workflows/port-ci-zeta.yml"); g("commit", "-qm", "none")
        said.clear()
        expect(ci(r, "1.21.4", None, say=said.append, kit_version=7) == 2 and "--mod-dir" in said[-1],
               f"no workflow per mod on the port branch: refused: {said}")
        # ci-check: each mod's workflow of the version branch read, named in the warning; ci --head reads each of the
        # head's (here none: its workflows were removed), a one-mod branch as before (the other checks)
        lines = ci_check(r, kit_version=10)
        w14 = [l for l in lines if "WARNING neoforge-1.21.4" in l]
        expect(len(w14) == 1 and "port-ci-alpha.yml: its workflow pins Port CI kit 9, older than kit 10" in w14[0]
               and "port-ci-zeta.yml: " in w14[0] and "no .github/workflows/port-ci.yml" not in w14[0],
               f"ci-check: every mod's workflow of a version branch: {lines}")
        expect("ci --repo" in lines[-1] and "--all --run" in lines[-1] and "--modid" not in lines[-1],
               f"ci-check's fix hint for a repository of several mods: `ci --all` with no --modid (#305): {lines[-1]}")
        g("revert", "--no-edit", "HEAD")
        said.clear()
        rc = ci_head(r, None, run=False, say=said.append, kit_version=10)
        expect(rc == 0 and sum("python3 tools/port-ci.py" in l for l in said) == 2
               and any("port-ci-zeta.yml" in l and "--mod-dir zeta" in l and "--branch neoforge-1.21.1" in l for l in said),
               f"ci --head: each mod's head workflow regenerated from itself: {said}")
        hl = [l for l in ci_check(r, kit_version=10) if "(the head branch)" in l]
        expect(len(hl) == 1 and "port-ci-alpha.yml: " in hl[0] and "port-ci-zeta.yml: " in hl[0],
               f"ci-check: the head's every mod workflow: {hl}")


def _mod_workflow(n, branch, note):
    """A Port CI workflow of mod `n` of several (port-ci.py --mod-dir's shape, as tools/fork-kind.py port_ci_workflows
    takes one), triggered on `branch`, marked `note`."""
    return (f'name: Port CI {n}\non:\n  push:\n    branches: ["{branch}"]\njobs:\n  gates:\n    steps:\n'
            '      - run: curl -fsSL -o "$RUNNER_TEMP/kit.tar.gz" https://example.invalid/port-ci-kit-v9/port-ci-kit-v9.tar.gz\n'
            f'      - run: python3 .port-tools/tools/ci-gates.py --repo {n} --modid "example{n}" --gatec "launch"\n# {note}\n')


def _check_cascade_mod_workflows(expect):
    """The cascade on a version-branch fork of TWO MODS (issue #303): each version branch's own per-mod Port CI
    workflow (port-ci-<NAME>.yml, rendered by `ci`) is the version's, exactly as port-ci.yml is -- kept through the
    merge (an add/add with the head's, and a later change on the head), never a --plan decision; a version that has
    rendered none yet takes none of the head's (ci --run renders it)."""
    wfs = [f".github/workflows/port-ci-{n}.yml" for n in ("alpha", "zeta")]
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        mods = {f"{n}/gradle.properties": f"mod_id=example{n}\nminecraft_version=1.21.1\n" for n in ("alpha", "zeta")}
        _authors(r, g, dict(mods, **{".github/workflows/port-ci-alpha.yml": _mod_workflow("alpha", "neoforge-1.21.1", "head v1"),
                                     ".github/workflows/port-ci-zeta.yml": _mod_workflow("zeta", "neoforge-1.21.1", "head v1"),
                                     "gradle.properties": ("mod_id=examplemod\n", "")}), "two mods, a workflow each")
        expect(mod_dirs(r, "neoforge-1.21.1") == ["alpha", "zeta"]
               and [p for _n, p in fork_kind().port_ci_workflows(r, "neoforge-1.21.1")] == wfs,
               f"fixture: the head holds two mods, one Port CI workflow each: {mod_dirs(r, 'neoforge-1.21.1')}")
        # the round's ci-check fixer rendered 1.21.3's and 1.21.4's own before the cascade (an add/add with the head's);
        # 1.21.5 has rendered none yet
        own = {}
        for t in ("1.21.3", "1.21.4"):
            w, _w = worktree_for(r, t)
            own[t] = {p: _mod_workflow(n, branch_name(t), f"own {t}") for n, p in zip(("alpha", "zeta"), wfs)}
            _hand(w, own[t], f"{t}: its own Port CI workflows (ci --run)")
        wf_at = lambda t, p: blob_at(r, resolve_branch(r, branch_name(t)), p)
        head_tip = resolve_branch(r, "neoforge-1.21.1")
        refs = g("for-each-ref", "--format=%(refname) %(objectname)")
        pdir = pathlib.Path(d) / "plan"
        rc, out = _quiet(cascade, r, "port..1.21.5", mode="plan", out_dir=pdir)
        plan = json.loads((pdir / "CASCADE-PLAN.json").read_text(encoding="utf-8")) if (pdir / "CASCADE-PLAN.json").is_file() else {}
        raised = [x["file"] for x in plan.get("decisions", []) + plan.get("mechanical", []) if x.get("file", "").startswith(".github/")]
        expect(rc == 0 and plan and not raised and g("for-each-ref", "--format=%(refname) %(objectname)") == refs,
               f"cascade --plan: no per-mod workflow is a decision (the version's own, as port-ci.yml): {raised} {out[-600:]}")
        rc, out = _quiet(cascade, r, "port..1.21.5", "none", mode="apply", out_dir=pdir)
        got = {t: {p: (wf_at(t, p) or b"").decode("utf-8") for p in wfs} for t in ("1.21.3", "1.21.4", "1.21.5")}
        expect(rc == 0 and got["1.21.3"] == own["1.21.3"] and got["1.21.4"] == own["1.21.4"]
               and all(wf_at("1.21.5", p) is None for p in wfs)
               and all(mod_dirs(r, resolve_branch(r, branch_name(t))) == ["alpha", "zeta"] for t in got)
               and resolve_branch(r, "neoforge-1.21.1") == head_tip,
               f"cascade --apply: each version keeps its own per-mod workflows (none of the head's): {got} {out[-600:]}")
        # the head's workflows change (a new kit, a new pin): the versions keep theirs again, plan and apply
        _authors(r, g, {p: _mod_workflow(n, "neoforge-1.21.1", "head v2") for n, p in zip(("alpha", "zeta"), wfs)},
                 "the head's workflows re-rendered")
        rc, out = _quiet(cascade, r, "port..1.21.5", mode="plan", out_dir=pdir)
        plan = json.loads((pdir / "CASCADE-PLAN.json").read_text(encoding="utf-8")) if (pdir / "CASCADE-PLAN.json").is_file() else {}
        raised = [x["file"] for x in plan.get("decisions", []) + plan.get("mechanical", []) if x.get("file", "").startswith(".github/")]
        expect(rc == 0 and plan and not raised, f"--plan after the head's change: no workflow decision: {raised} {out[-600:]}")
        rc, out = _quiet(cascade, r, "port..1.21.5", "none", mode="apply", out_dir=pdir)
        got = {t: {p: (wf_at(t, p) or b"").decode("utf-8") for p in wfs} for t in ("1.21.3", "1.21.4")}
        expect(rc == 0 and got["1.21.3"] == own["1.21.3"] and got["1.21.4"] == own["1.21.4"]
               and all(wf_at("1.21.5", p) is None for p in wfs),
               f"--apply after the head's change: each version's own kept: {got} {out[-600:]}")
        # not the version's own (#304): a mod's workflow missing, or the head's carried up by hand; ci-check says so
        miss = workflows_not_own(r, "1.21.5")
        expect(workflows_not_own(r, "1.21.3") == [] and len(miss) == 2 and all("missing" in x for x in miss),
               f"workflows_not_own: 1.21.3's are its own; 1.21.5 lacks both mods' workflows: {miss}")
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {p: _mod_workflow(n, "neoforge-1.21.1", "head v2") for n, p in zip(("alpha", "zeta"), wfs)},
              "1.21.5: the head's workflows copied by hand")
        merged = workflows_not_own(r, "1.21.5")
        lines = ci_check(r, ["1.21.5"], kit_version=False)
        expect(len(merged) == 2 and all("names neoforge-1.21.1, not neoforge-1.21.5" in x for x in merged)
               and any("WARNING neoforge-1.21.5" in l and "not neoforge-1.21.5" in l for l in lines),
               f"the head's workflow on a version branch: not its own, and ci-check warns: {merged} {lines}")


def _check_ci_own_gatec(expect):
    """#328: `ci --all` regenerating a version branch keeps ITS Gate C phases. The base version branch (its
    branch.properties names no port_branch) reads its own workflow, never an invented neoforge-1.21.1 with the full
    phase set as a fallback; a rung whose port branch the run already re-rendered (locally, ahead of origin, as --all
    commits the base first) keeps its own --gatec; a rung at launch,spawn keeps exactly that; a missing port branch
    and a workflow on neither side are refused."""
    golden = (ROOT / "tools/golden/port-ci-single-nodeps.yml").read_text(encoding="utf-8")
    with_g = lambda g: golden.replace('--gatec "launch,spawn"', f'--gatec "{g}"')
    with tempfile.TemporaryDirectory() as td:
        r = pathlib.Path(td) / "r"
        r.mkdir()
        g = lambda *a: git(r, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a, check=True)
        g("init", "-q", "-b", "neoforge-1.21.8"); g("config", "core.autocrlf", "false")
        def put(files, msg):
            for k, v in files.items():
                (r / k).parent.mkdir(parents=True, exist_ok=True)
                (r / k).write_text(v, encoding="utf-8")
            g("add", "-A"); g("commit", "-qm", msg)
        put({".port/1.21.8/branch.properties": "minecraft_version=1.21.8\n", PORT_CI_PATH: with_g("none")}, "base")
        for v, gc in (("1.21.10", "none"), ("1.21.11", "launch,spawn")):
            g("checkout", "-q", "-b", f"neoforge-{v}", "neoforge-1.21.8")
            put({f".port/{v}/branch.properties": f"minecraft_version={v}\nport_branch=neoforge-1.21.8\n",
                 PORT_CI_PATH: with_g(gc)}, v)
        gcof = lambda a: a[a.index("--gatec") + 1] if "--gatec" in a else None
        expect(gcof(ci_args(r, "1.21.8", "examplemod", 9)) == "none",
               f"the base branch (no port_branch) reads its own workflow: {gcof(ci_args(r, '1.21.8', 'examplemod', 9))}")
        # ci --all commits the base first, locally: here with the full phase set it used to invent
        g("checkout", "-q", "neoforge-1.21.8")
        put({PORT_CI_PATH: with_g("launch,spawn,battle,gauntlet")}, "base re-rendered by --all")
        a10, a11 = ci_args(r, "1.21.10", "examplemod", 9), ci_args(r, "1.21.11", "examplemod", 9)
        expect(gcof(a10) == "none" and "--kit-version" in a10 and a10[a10.index("--kit-version") + 1] == "9",
               f"a rung at --gatec none keeps none after the base was re-rendered first; only the kit moves: {a10}")
        expect(gcof(a11) == "launch,spawn", f"a rung at launch,spawn keeps exactly that: {gcof(a11)}")
        g("checkout", "-q", "-b", "neoforge-1.21.4", "neoforge-1.21.8")
        put({".port/1.21.4/branch.properties": "minecraft_version=1.21.4\nport_branch=neoforge-9.9\n"}, "orphan")
        try:
            ci_args(r, "1.21.4", "examplemod", 9)
            expect(False, "a missing port branch was defaulted")
        except ValueError as e:
            expect("neoforge-9.9 does not exist" in str(e), f"a missing port branch is refused: {e}")


def _check_ci_check(expect):
    """ci-check warns about a version branch whose workflow pins an older kit or boots no `_cf` jar although the branch
    keeps .port/<v>/shipped-expect-cf.txt; ci_args adds that variant's --variant-jar."""
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w4, _w = worktree_for(r, "1.21.4")
        wf = (ROOT / "tools/golden/port-ci-single-deps.yml").read_text(encoding="utf-8")    # a real workflow: kit v7
        _hand(w4, {".github/workflows/port-ci.yml": wf, ".port/1.21.4/shipped-expect-cf.txt": "A.log:cf ran\n"}, "1.21.4: CI")
        lines = ci_check(r, kit_version=8)
        w14 = [l for l in lines if "neoforge-1.21.4" in l]
        same = [l for l in ci_check(r, ["1.21.4"], kit_version=7) if "kit" in l and "WARNING" in l]
        expect(not same, f"a workflow on the newest kit (the golden's v7) is not called old: {same}")
        expect(len(w14) == 1 and "kit 7, older than kit 8" in w14[0] and "*_cf.jar" in w14[0]
               and "neoforge-1.21.3: no .github/workflows/port-ci.yml" in "\n".join(lines)
               and "--all --modid <modid> --run" in lines[-1],
               f"ci-check names the outdated kit and the missing _cf job: {lines}")
        expect(not [l for l in lines if "from_run/dep_override" in l], f"today's workflow has the reuse inputs: {lines}")
        pre = wf[:wf.index("      from_run:\n")] + wf[wf.index("\npermissions:"):]   # rendered before from_run/dep_override
        _hand(w4, {".github/workflows/port-ci.yml": pre}, "1.21.4: CI before the reuse inputs")
        old = [l for l in ci_check(r, ["1.21.4"], kit_version=7) if "neoforge-1.21.4" in l and "WARNING" in l]
        expect(len(old) == 1 and "rendered before the from_run/dep_override inputs" in old[0] and "older than" not in old[0],
               f"ci-check names a version branch's workflow rendered before the reuse inputs, on the newest kit: {old}")
        nodig = wf[:wf.index("      - name: Jar digests")] + wf[wf.index("      - uses: actions/upload-artifact@v4\n        if: matrix.env == 'full'"):]
        _hand(w4, {".github/workflows/port-ci.yml": nodig}, "1.21.4: CI before the jar digests")
        old = [l for l in ci_check(r, ["1.21.4"], kit_version=7) if "neoforge-1.21.4" in l and "WARNING" in l]
        expect(len(old) == 1 and "annotates no jar sha256" in old[0] and "from_run/dep_override" not in old[0],
               f"ci-check names a version branch's workflow rendered before the jar digests: {old}")
        _hand(w4, {".github/workflows/port-ci.yml": wf}, "1.21.4: CI again")
        # the golden is the port branch's workflow (push: neoforge-1.21.1): on 1.21.4 it is not the version's own (#304)
        nown = workflows_not_own(r, "1.21.4")
        own4 = wf.replace('branches: ["neoforge-1.21.1"]', 'branches: ["neoforge-1.21.4"]')
        expect(len(nown) == 1 and "names neoforge-1.21.1, not neoforge-1.21.4" in nown[0]
               and any("not neoforge-1.21.4" in l for l in ci_check(r, ["1.21.4"], kit_version=False))
               and workflows_not_own(r, "1.21.4", ref=None) == nown,
               f"a one-mod version branch carrying the head's port-ci.yml: not its own, ci-check says so: {nown}")
        _hand(w4, {".github/workflows/port-ci.yml": own4}, "1.21.4: its own CI")
        expect(workflows_not_own(r, "1.21.4") == [], f"its own trigger: nothing said: {workflows_not_own(r, '1.21.4')}")
        _hand(w4, {".github/workflows/port-ci.yml": wf}, "1.21.4: CI again")
        # the release list refused (a 403 from api.github.com, downloads working; weekly round 2026-10-19): the newest kit
        # is probed from the highest one the branches pin (v7), and the fallback is said
        import urllib.error
        real_load = globals()["load"]

        def kit_get(url, accept=None):
            if "api.github.com" in url:
                raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)
            n = int(re.search(r"port-ci-kit-v(\d+)/SHA256SUMS$", url).group(1))
            if n not in (7, 8):
                raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
            return f"{'c' * 64}  port-ci-kit-v{n}.tar.gz\n"

        def fake_load(name, file):
            m = real_load(name, file)
            if file == "port-ci.py":
                m._get, m.migrator_repo = kit_get, lambda: "o/migrator"
            return m
        globals()["load"] = fake_load
        try:
            probed = ci_check(r, ["1.21.4"])
        finally:
            globals()["load"] = real_load
        expect(any("FALLBACK" in l and "kit v8" in l for l in probed) and any("older than kit 8" in l for l in probed),
               f"ci-check with the release list refused: the kit probed from the pinned v7 up, said: {probed}")
        args4 = ci_args(r, "1.21.4", "examplemod", 7)
        expect(args4[-2:] == ["--branch", "neoforge-1.21.4"] and args4.count("--branch") == 1,
               f"ci_args names the version branch for the workflow's triggers, not the checkout's HEAD: {args4}")
        expect(not [l for l in ci_check(r, ["1.21.4"], kit_version=False) if "WARNING" in l and "kit" in l]
               and shipped_variants(r, resolve_branch(r, "neoforge-1.21.4"), "1.21.4") == ["cf"],
               "kit_version=False compares the variants only")
        # weekly round 2026-10-19: ci printed the library's first cut although a re-cut (-r3) was pinned on origin's
        # branch (the local one behind it) and published. ci_args reads the newer of the two; ci warns of a newer re-cut
        old4 = git(w4, "rev-parse", "HEAD").stdout.strip()
        bp4 = w4 / ".port/1.21.4/branch.properties"
        pin_ = "https://github.com/owner/examplelib/releases/download/examplelib-1.2-mc1.21.4{}/examplelib-1.2.jar " + "a" * 64
        _hand(w4, {".port/1.21.4/branch.properties": bp4.read_text(encoding="utf-8") + "library=true\n"
                   + "port_jar.com.example\\:lib=" + pin_.format("-r2") + "\n"}, "1.21.4: re-pin")
        git(w4, "update-ref", "refs/remotes/origin/neoforge-1.21.4", "HEAD", check=True)
        git(w4, "reset", "-q", "--hard", old4, check=True)
        a_new = ci_args(r, "1.21.4", "examplemod", 7)
        gc_ = a_new[a_new.index("--gatec") + 1] if "--gatec" in a_new else ""
        expect("spawn" not in gc_ and "launch" in gc_,
               f"ci_args reads origin's branch.properties when the local branch is behind it: {a_new}")
        said = []
        tags = {"owner/examplelib": ["examplelib-1.2-mc1.21.4", "examplelib-1.2-mc1.21.4-r2", "examplelib-1.2-mc1.21.4-r3",
                                     "examplelib-1.2-mc1.21.4-r10x", "examplelib-1.3-mc1.21.4", "examplelib-1.2-mc1.21.5-r9"]}
        ci(r, "1.21.4", "examplemod", say=said.append, kit_version=7, tags_of=tags.get)
        warn = [l for l in said if "newer re-cut" in l]
        expect(len(warn) == 1 and "examplelib-1.2-mc1.21.4-r2, and examplelib-1.2-mc1.21.4-r3 is a newer re-cut" in warn[0]
               and "--port-release owner/examplelib@examplelib-1.2-mc1.21.4-r3" in warn[0],
               f"ci names the newest re-cut of the pinned release (highest N; plain tag = r1): {said}")
        said.clear()
        ci(r, "1.21.4", "examplemod", say=said.append, kit_version=7, tags_of=lambda s_: tags[s_][:2])
        expect(not [l for l in said if "re-cut" in l], f"the pinned re-cut is the newest: no warning: {said}")
        said.clear()
        ci(r, "1.21.4", "examplemod", say=said.append, kit_version=7, tags_of=lambda s_: None)
        expect(not [l for l in said if "re-cut" in l], f"tags that cannot be read: no warning, as before: {said}")
        said.clear()
        ci(r, "1.21.3", "examplemod", say=said.append, kit_version=7, tags_of=lambda s_: 1 / 0)
        expect(not [l for l in said if "re-cut" in l], f"a version with no library pin asks for no tags: {said}")
        # the head branch (weekly round 2026-10-19: nine full Port CI runs on the head for ledger and README commits, its
        # workflow the kit-v23 one with no paths-ignore; ci-check read only the version branches)
        expect(head_branch(r) == "neoforge-1.21.1" and head_workflow(r)[1] == "",
               f"the head is the versions' port_branch; no workflow there yet: {head_branch(r)}")
        expect(not [l for l in ci_check(r, kit_version=8) if "(the head branch)" in l], "a head with no workflow: no head line")
        w1, _w = worktree_for(r, "1.21.1")
        old_wf = re.sub(r"(?m)^    # the known-issues ledger.*\n    # those runs.*\n    paths-ignore: .*\n", "", wf)
        expect(old_wf != wf and "paths-ignore" not in old_wf and ignores_records(wf) and not ignores_records(old_wf),
               "the fixture: the golden workflow without its paths-ignore (port-ci.py before the ledger existed)")
        _hand(w1, {".github/workflows/port-ci.yml": old_wf}, "CI on the head (an old kit's workflow)")
        hl = [l for l in ci_check(r, kit_version=7) if "(the head branch)" in l]
        expect(len(hl) == 1 and "WARNING neoforge-1.21.1 (the head branch)" in hl[0] and "ignores no records" in hl[0]
               and "older than" not in hl[0] and "ci --repo" in hl[0] and "--head" in hl[0]
               and "and the head branch," in ci_check(r, kit_version=7)[-1] and "--head --run" in ci_check(r, kit_version=7)[-1],
               f"ci-check names a head whose push trigger ignores no records, with the ci --head command: {hl}")
        expect(not [l for l in ci_check(r, ["1.21.4"], kit_version=7) if "(the head branch)" in l],
               "ci-check --target: the named versions only, no head line")
        _hand(w1, {".github/workflows/port-ci.yml": wf}, "CI on the head (today's workflow)")
        expect(not [l for l in ci_check(r, kit_version=7) if "(the head branch)" in l], "a current head: no head line")
        hl = [l for l in ci_check(r, kit_version=8) if "(the head branch)" in l]
        expect(len(hl) == 1 and "kit 7, older than kit 8" in hl[0] and "ignores no records" not in hl[0],
               f"a head on an older kit is named like a version branch: {hl}")
        # a version branch whose workflow lacks the records ignore is named too (review of the cost PR), and the summary
        # counts the head; a workflow with it is not
        rl = ci_check(r, ["1.21.4"], kit_version=7)
        expect(any("neoforge-1.21.4" in l and "ignores none of the round's records" in l for l in rl)
               and "1 with an outdated workflow" in rl[-1] and "head" not in rl[-1],
               f"ci-check names a version branch whose push trigger ignores no round records: {rl}")
        pcm = load("port_ci_fbt", "port-ci.py")
        vwf = wf.replace('"README.md"]', '"README.md"' + "".join(f', "{x}"' for x in pcm.VERSION_RECORDS_IGNORE) + "]", 1)
        expect(vwf != wf and ignores_records(vwf, version_records()) and not ignores_records(wf, version_records()),
               "the fixture: a version branch's workflow as port-ci.py renders it now")
        _hand(w4, {".github/workflows/port-ci.yml": vwf}, "1.21.4: CI with the records ignore")
        rl = ci_check(r, ["1.21.4"], kit_version=7)
        expect(not any("round's records" in l for l in rl), f"a version branch with the records ignore is not named: {rl}")
        git(r, "update-ref", "refs/remotes/origin/master", "HEAD", check=True)
        git(r, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master", check=True)
        said.clear()
        expect(ci_head(r, "othermod", say=said.append) == 2 and "not the head workflow's" in said[-1],
               f"ci --head --modid other than the workflow's refuses: {said}")
        said.clear()
        git(r, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/neoforge-1.21.1", check=True)
        expect(ci_head(r, None, say=said.append) == 2 and "fetches the authors' branch master" in said[-1]
               and "set-head origin master" in said[-1], f"ci --head refuses when origin/HEAD is not the workflow's base: {said}")
        git(r, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master", check=True)
        said.clear()
        rc = ci_head(r, None, say=said.append)
        cmd = next((l for l in said if "tools/port-ci.py --repo" in l), "")
        expect(rc == 0 and "--kit-version" not in cmd and "--kit-sha" not in cmd and cmd.endswith("--branch neoforge-1.21.1")
               and "--modid examplemod" in cmd and "--dep-jar" in cmd and "--gatec" in cmd,
               f"ci --head: the head's own arguments read back, the kit left to the newest, the head named: {said}")
        said.clear()
        rc = ci_head(r, "examplemod", say=said.append, kit_version=9)
        expect(rc == 0 and any("--kit-version 9 --branch neoforge-1.21.1" in l for l in said), f"ci --head --kit-version: {said}")
        # --run with the head held by another clean tool worktree (build/fork-branches/ledger; weekly round: `worktree
        # add` refused the branch): reused, the workflow committed there; a dirty holder refuses, nothing written
        git(r, "worktree", "remove", "--force", str(w1), check=True)
        led = r / "build" / "fork-branches" / "ledger"
        git(r, "worktree", "add", "-q", str(led), "neoforge-1.21.1", check=True)
        ran = []

        def fake_ci(c):
            ran.append(c)
            w_ = pathlib.Path(c[c.index("--repo") + 1])
            (w_ / ".github/workflows/port-ci.yml").write_text(wf + "# regenerated\n", encoding="utf-8")
            git(w_, "commit", "-qam", "Port CI: regenerated", check=True)
            return 0
        said.clear()
        tip = resolve_branch(r, "neoforge-1.21.1")
        rc = ci_head(r, None, run=True, say=said.append, runner=fake_ci)
        expect(rc == 0 and len(ran) == 1 and pathlib.Path(ran[0][ran[0].index("--repo") + 1]) == led.resolve()
               and resolve_branch(r, "neoforge-1.21.1") != tip and "# regenerated" in git(r, "show", "neoforge-1.21.1:.github/workflows/port-ci.yml").stdout,
               f"ci --head --run: the clean worktree holding the head reused, committed there: {said} {ran}")
        (led / ".github/workflows/port-ci.yml").write_text("edited by hand\n", encoding="utf-8")
        said.clear()
        tip = resolve_branch(r, "neoforge-1.21.1")
        rc = ci_head(r, None, run=True, say=said.append, runner=fake_ci)
        expect(rc == 2 and len(ran) == 1 and "uncommitted changes" in said[-1] and str(led) in said[-1]
               and resolve_branch(r, "neoforge-1.21.1") == tip
               and (led / ".github/workflows/port-ci.yml").read_text(encoding="utf-8") == "edited by hand\n",
               f"ci --head --run: a dirty worktree holding the head refuses, nothing written: {said}")
        git(r, "worktree", "remove", "--force", str(led), check=True)
    # a single-version fork: no version branches, so ci-check names no head and ci --head refuses (its workflow is not
    # touched here; the default path stays as it was)
    with tempfile.TemporaryDirectory() as d:
        s = pathlib.Path(d) / "single"
        s.mkdir()
        sg = lambda *a: git(s, "-c", "gc.auto=0", *a, check=True)
        sg("init", "-q", "-b", "neoforge-1.21.1")
        (s / ".github/workflows").mkdir(parents=True)
        (s / ".github/workflows/port-ci.yml").write_text("name: Port CI\n  push:\n    branches: [\"neoforge-1.21.1\"]\n"
                                                         "  pull_request:\n# port-ci-kit-v3.tar.gz\n", encoding="utf-8")
        (s / ".port").mkdir()
        (s / ".port/KNOWN-ISSUES.json").write_text("{}\n", encoding="utf-8")
        sg("add", "-A"); sg("-c", "user.email=x@example.com", "-c", "user.name=x", "commit", "-qm", "x")
        sl, said = ci_check(s, kit_version=9), []
        expect(not [l for l in sl if "WARNING" in l] and sl[-1].startswith("fork-branches: ci-check: 0 version branch(es)"),
               f"a single-version fork: ci-check names nothing: {sl}")
        expect(ci_head(s, "examplemod", say=said.append) == 2 and "version branches" in said[0]
               and git(s, "status", "--porcelain").stdout == "", f"a single-version fork: ci --head refuses, writes nothing: {said}")
    expect(add_variant_jars(["--modid", "m", "--variant-jar", "*_mr.jar"], ["cf"]) == ["--modid", "m", "--variant-jar", "*_mr.jar",
                                                                                     "--variant-jar", "*_cf.jar"]
           and add_variant_jars(["--modid", "m", "--variant-jar", "*_cf.jar"], ["cf"]) == ["--modid", "m", "--variant-jar", "*_cf.jar"]
           and add_variant_jars(["--modid", "m"], []) == ["--modid", "m"],
           "add_variant_jars: a variant with expectations gets its glob once; none, nothing added")


def _check_stage_checkout(expect):
    """fork-port.py's moves stage stages the parent version from stage_checkout: a branch another worktree holds (this
    tool's own build/fork-branches/<v> of the main clone, as when fork-port runs in a version's worktree) is staged from
    a detached worktree at its commit, the holder untouched (weekly round 2026-10-19). Unheld: worktree_for's, as before."""
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w3, _w = worktree_for(r, "1.21.3")                       # the main clone's own worktree holds neoforge-1.21.3
        w4, _w = worktree_for(r, "1.21.4")
        held = git(w3, "rev-parse", "HEAD").stdout.strip()
        none_, why = worktree_for(w4, "1.21.3")
        expect(none_ is None and why, f"control: the held branch cannot be checked out from the version's worktree: {why}")
        (st, why), said = _quiet(lambda: stage_checkout(w4, "1.21.3"))
        expect(st is not None and st != w3 and git(st, "rev-parse", "HEAD").stdout.strip() == held
               and git(st, "symbolic-ref", "-q", "HEAD").returncode != 0 and "detached" in said,
               f"a held parent is staged from a detached worktree at its commit, said: {st} {why} {said}")
        expect(git(w3, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "neoforge-1.21.3"
               and git(w3, "rev-parse", "HEAD").stdout.strip() == held, "the worktree that holds it is untouched")
        _hand(w3, {"src/main/java/com/example/mod/Plain.java": "class Plain { int later; }\n"}, "1.21.3: later")
        (st2, why), _said = _quiet(lambda: stage_checkout(w4, "1.21.3"))
        expect(st2 == st and git(st, "rev-parse", "HEAD").stdout.strip() == git(w3, "rev-parse", "HEAD").stdout.strip(),
               f"the stage worktree is reused and moved to the branch's new commit: {why}")
        git(w4, "worktree", "remove", "--force", str(st), check=True)   # unregistered, its directory back (a restore)
        (st / ".git").parent.mkdir(parents=True, exist_ok=True); (st / ".git").write_text("gitdir: /nowhere\n", encoding="utf-8")
        (st3, why), _said = _quiet(lambda: stage_checkout(w4, "1.21.3"))
        expect(st3 == st and git(st, "rev-parse", "HEAD").stdout.strip() == git(w3, "rev-parse", "HEAD").stdout.strip(),
               f"a stage dir that is no longer a registered worktree is the tool's own: removed and re-made: {why}")
        (w5, why), said = _quiet(lambda: stage_checkout(r, "1.21.5"))
        # resolved: worktree_for resolves the repo, and a temp dir can sit behind a symlink (macOS: /var -> /private/var)
        expect(w5 is not None and w5.resolve() == (r / "build" / "fork-branches" / "1.21.5").resolve() and "detached" not in said
               and git(w5, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "neoforge-1.21.5",
               f"an unheld branch: worktree_for's checkout, as before: {w5} {why}")
        # a named branch (the port branch, which is no neoforge-<t>): always a detached stage worktree at its commit,
        # under the version it is staged as, even where worktree_for could check out neoforge-<t>
        pb = git(r, "rev-parse", "neoforge-1.21.5").stdout.strip()
        (w6, why), said = _quiet(lambda: stage_checkout(r, "1.21.8", branch="neoforge-1.21.5"))
        expect(w6 is not None and w6.name == "1.21.8" and git(w6, "rev-parse", "HEAD").stdout.strip() == pb
               and git(w6, "symbolic-ref", "-q", "HEAD").returncode != 0 and "neoforge-1.21.5" in said,
               f"a named branch is staged detached at its commit: {w6} {why} {said}")
        (w7, why), _said = _quiet(lambda: stage_checkout(r, "1.21.8", branch="no-such-branch"))
        expect(w7 is None and why, f"a named branch that does not resolve: none, with why: {why}")


def _check_remake_import(expect):
    """#261: a version's own row renaming a class by its fully qualified name (`com.example.lib.Clicks` ->
    `com.example.lib.Inputs`, as 26.x renamed ClickType to ContainerInput) reaches the class's simple-name uses after
    its import -- a static member, a type, a `new` -- when remake carries new code from the version below; a class of
    another name that merely ends the same, and a qualified `x.Clicks`, are left alone."""
    use = "src/main/java/com/example/mod/Uses.java"
    src = ("package com.example.mod;\nimport com.example.lib.Clicks;\nclass Uses {\n    Clicks c = Clicks.PICKUP;\n"
           "    Object o = new Clicks();\n    MyClicks m;\n    void f(x.Clicks q) { }\n}\n")
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        rc0, out0 = _quiet(cascade, r, "port..1.21.4", "none")
        w4, _w = worktree_for(r, "1.21.4")
        rn = w4 / REC / "1.21.4" / "renames.tsv"
        rn.write_text(rn.read_text(encoding="utf-8").rstrip("\n") + "\ncom.example.lib.Clicks\tcom.example.lib.Inputs\n",
                      encoding="utf-8")
        git(w4, "commit", "-qam", "1.21.4: Clicks is Inputs", check=True)
        w3, _w = worktree_for(r, "1.21.3")
        _hand(w3, {use: src}, "1.21.3: Uses")
        git(w4, "merge", "--no-ff", "--no-commit", "neoforge-1.21.3")
        before = (w4 / use).read_text(encoding="utf-8")
        rc, said = _quiet(remake, w4, "1.21.4")
        got = (w4 / use).read_text(encoding="utf-8")
        want = src.replace("import com.example.lib.Clicks;", "import com.example.lib.Inputs;").replace(
            "Clicks c = Clicks.PICKUP", "Inputs c = Inputs.PICKUP").replace("new Clicks()", "new Inputs()")
        expect(rc0 == 0 and "Clicks.PICKUP" in before and rc == 0 and got == want,
               f"remake: a renamed class's simple-name uses follow its import: {got!r} (before remake {before!r}) {said[-300:]}")
        git(w4, "merge", "--abort")


def _check_shared_chain(expect):
    """#276: a rung's shared-renames.tsv may hold only the sections above its parent (a branch that carried the port
    branch's content by merge only): a file the cascade re-makes there from the port branch still goes through every
    lower rung's shared rows, so it never undoes a lower rung's rename; the rows a rung adds over its parent stay its own
    sections only (a lower section is not applied twice)."""
    nf = "src/main/java/com/example/mod/NewShared.java"
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w5, _w = worktree_for(r, "1.21.5")
        sp = w5 / ".port/1.21.5/shared-renames.tsv"
        secs = shared_sections(sp.read_text(encoding="utf-8"))
        own5 = {k: v for k, v in secs.items() if k == "shared 1.21.5"}
        sp.write_text("".join(own5.values()), encoding="utf-8")
        git(w5, "commit", "-qam", "1.21.5: its shared table holds only its own section", check=True)
        read5 = reader_of_root(w5)
        own = own_table(read5, "1.21.5", "1.21.4")
        expect("shared 1.21.3" in secs and "shared 1.21.3" not in own5 and "old.Shared" in chain_table(read5, "1.21.5", chain(w5, "1.21.5"))
               and "old.Shared" not in own,
               f"the chain table takes a lower rung's shared section from that rung's own file; the rows 1.21.5 adds do "
               f"not: {sorted(secs)} {own[:300]!r}")
        _authors(r, g, {nf: "package com.example.mod;\nimport old.Shared;\nclass NewShared { Shared s; }\n"},
                 "authors: a new file on the 1.21.3 shared library's renamed class")
        rc, out = _quiet(cascade, r, "port..1.21.5", "none")
        got = {t: ref_files(r, resolve_branch(r, branch_name(t))).get(nf, b"") for t in ("1.21.3", "1.21.4", "1.21.5")}
        expect(rc == 0 and all(b"import new.Shared;" in v and b"old.Shared" not in v for v in got.values())
               and "re-made from" in out,
               f"#276: the new file re-made on every rung through every lower rung's shared rows: {got} {out[-400:]}")


def _check_rows_cache_and_interrupt(expect):
    """#281: rows_tree converts a file only when it is read, once per table (the same bytes, read lazily or all at once,
    with the cache cold or warm); an --apply interrupted during its merge leaves no merge behind (aborted, said)."""
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        tip = resolve_branch(r, "neoforge-1.21.1")
        w5, _w = worktree_for(r, "1.21.5")
        read5 = reader_of_root(w5)
        _ROWS_FILE_CACHE.clear()
        lazy = rows_tree(r, tip, read5, "1.21.5", chain(w5, "1.21.5"))
        one = sorted(lazy)[0]
        first, cached = lazy.get(one), len(_ROWS_FILE_CACHE)
        whole = dict(lazy.items())
        _ROWS_FILE_CACHE.clear()
        again = dict(rows_tree(r, tip, read5, "1.21.5", chain(w5, "1.21.5")).items())
        table = chain_table(read5, "1.21.5", chain(w5, "1.21.5"))
        eager = {p_: apply_rules(data.decode("utf-8", "surrogateescape"), rules_of(table)).encode("utf-8", "surrogateescape")
                 for p_, data in ref_files(r, tip, "src").items() if p_ in whole}
        eager = {p_: strip_onlyin_text(v.decode("utf-8", "surrogateescape")).encode("utf-8", "surrogateescape")
                 for p_, v in eager.items()}
        expect(cached == 1 and len(whole) > 1 and whole[one] == first and whole == again == eager
               and len(_ROWS_FILE_CACHE) == len(whole),
               f"rows_tree: one file read converts one file; every file, warm or cold, is what the rows make of it: "
               f"{cached} {sorted(whole)} {[p_ for p_ in whole if whole[p_] != eager.get(p_)]}")
        _authors(r, g, {"src/main/java/com/example/mod/Plain.java": "package com.example.mod;\nclass Plain { int a; }\n"},
                 "authors: Plain")
        pre = {t: resolve_branch(r, branch_name(t)) for t in ("1.21.3", "1.21.4", "1.21.5")}
        real = globals()["rows_tree"]

        def boom(*a, **k):
            raise KeyboardInterrupt
        globals()["rows_tree"] = boom
        out, hit = "", False
        try:
            import contextlib, io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cascade(r, "port..1.21.5", "none", mode="apply", out_dir=pathlib.Path(d) / "plan")
        except KeyboardInterrupt:
            hit = True
        finally:
            globals()["rows_tree"] = real
            out = buf.getvalue()
        w3, _w = worktree_for(r, "1.21.3")
        expect(hit and "cascade INTERRUPTED at 1.21.3" in out and "the merge was aborted" in out
               and not git(w3, "rev-parse", "-q", "--verify", "MERGE_HEAD").stdout.strip()
               and not git(w3, "status", "--porcelain", "--untracked-files=no").stdout.strip()
               and {t: resolve_branch(r, branch_name(t)) for t in pre} == pre,
               f"#281: an --apply interrupted during its merge: aborted, the branches where they were, said: {hit} {out[-500:]}")
        rc, out = _quiet(cascade, r, "port..1.21.5", "none")
        expect(rc == 0, f"after the interruption the cascade runs again as usual: {out[-300:]}")


def _check_remerge_through_parent(expect):
    """#277: a lower rung resolved a conflict by hand (the authors' change taken, spelled in its own API): a rung above
    whose file is exactly the parent's file put through the rows it adds over the parent got the change through the
    parent, so no REMERGE.json entry is opened there. A rung whose file really lacks the change (a merge kept its own)
    still gets its entry -- exact equality only."""
    def body(a):
        return ("package com.example.mod;\nclass Srv%s {\n    int top;\n    void a() { %s}\n    int p1;\n    int p2;\n"
                "    int p3;\n    int pad;\n}\n" % a)
    xs, ys = "src/main/java/com/example/mod/SrvX.java", "src/main/java/com/example/mod/SrvY.java"
    zs = "src/main/java/com/example/mod/SrvZ.java"
    ents = lambda r, t: {c.get("overlay"): c for c in remerge_entries(
        ref_files(r, resolve_branch(r, branch_name(t))).get(f".port/{t}/REMERGE.json", b""))}
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        _authors(r, g, {xs: body(("X", "")), ys: body(("Y", "")), zs: body(("Z", ""))}, "authors: SrvX, SrvY, SrvZ")
        rc0, out0 = _quiet(cascade, r, "port..1.21.5", "none")
        w3, _w = worktree_for(r, "1.21.3")
        _hand(w3, {f: ("void a() { }", "void a() { local(); }") for f in (xs, ys, zs)},
              "1.21.3: its own line in a()")
        rc1, out1 = _quiet(cascade, r, "1.21.3..1.21.5", "none")
        # the authors change the same line: a conflict at 1.21.3, resolved there by hand in 1.21.3's API
        _authors(r, g, {f: ("void a() { }", "void a() { int s = p.getServer(); x.oldCall(); }") for f in (xs, ys, zs)},
                 "authors: a() asks for the server")
        rc2, out2 = _quiet(cascade, r, "port..1.21.3", "none")
        w3, _w = worktree_for(r, "1.21.3")
        git(w3, "merge", "--no-ff", "--no-commit", "neoforge-1.21.1")
        for f, n in ((xs, "X"), (ys, "Y")):
            (w3 / f).write_text(body((n, "local(); int s = serverOf(p); x.newCall(); ")), encoding="utf-8")
        # (c): SrvZ kept as 1.21.3 had it (a `keep` answer there): the change is left out on purpose at 1.21.3
        (w3 / zs).write_text(body(("Z", "local(); ")), encoding="utf-8")
        append_decisions(w3, [{"id": "c0ffee000000", "file": zs, "version": "1.21.3", "choice": "keep", "by": "owner",
                               "reasoning": "ours stays"}])
        bp = w3 / ".port/1.21.3/branch.properties"
        bp.write_bytes(set_props_text(read_file(bp), {"port_taken": resolve_branch(r, "neoforge-1.21.1")}).encode("utf-8"))
        git(w3, "add", "-A", check=True); git(w3, "commit", "-qm", "1.21.3: the authors' change by hand", check=True)
        # (b): 1.21.4 takes 1.21.3 by a hand merge that keeps 1.21.4's SrvY (and is then put through the rows for SrvX)
        w4, _w = worktree_for(r, "1.21.4")
        git(w4, "merge", "--no-ff", "--no-commit", "neoforge-1.21.3")
        _quiet(remake, w4, "1.21.4")
        git(w4, "checkout", "HEAD", "--", ys, check=True)
        git(w4, "commit", "-qm", "1.21.4: merge 1.21.3, our SrvY kept", check=True)
        rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none", mode="apply", out_dir=pathlib.Path(d) / "plan")
        e3, e4, e5 = ents(r, "1.21.3"), ents(r, "1.21.4"), ents(r, "1.21.5")
        f4 = ref_files(r, resolve_branch(r, "neoforge-1.21.4"))
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        expect(rc0 == 0 and rc1 == 0 and rc2 == 1 and b"serverOf(p); x.newerCall();" in f4.get(xs, b"")
               and b"serverOf(p); x.newerCall();" in f5.get(xs, b""),
               f"control: the hand resolution reaches 1.21.4 and 1.21.5 through their rows: {f4.get(xs)!r} {f5.get(xs)!r} "
               f"{out0[-200:]} {out1[-200:]} {out2[-200:]}")
        expect(xs not in e3 and xs not in e4 and xs not in e5,
               f"#277 (a): the change arrived through the parent: no entry above the rung that resolved it: "
               f"{[(t, sorted(e)) for t, e in (('1.21.3', e3), ('1.21.4', e4), ('1.21.5', e5))]} {e5.get(xs, {}).get('reason')} {out[-3000:]}")
        expect(b"serverOf" not in f4.get(ys, b"") and ys in e4
               and "the authors' change is not in 1.21.4's file" in e4[ys].get("reason", ""),
               f"#277 (b): 1.21.4's SrvY really lacks the change (its merge kept its own): its entry is still opened: "
               f"{f4.get(ys)!r} {sorted(e4)} {e4.get(ys, {}).get('reason')}")
        expect(b"getServer" not in f4.get(zs, b"") and zs in e4 and zs in e5,
               f"#277 (c): SrvZ, kept without the change at 1.21.3 and carried up equal through the rows: still an entry "
               f"above (a change left out below is not taken by the parent): {f4.get(zs)!r} {sorted(e4)} {sorted(e5)}")


def _check_remake(expect):
    """remake: a merge into a version branch made by hand with plain `git merge` (a version-boundary conflict) gets the
    rows' step the cascade's merge applies -- the rows-only files re-made from the port branch through the version's
    rows, a hand-changed file carried through the rows the version adds -- staged, not committed (weekly round
    2026-10-19). Not on a version branch: refused, nothing written."""
    em, pl = "src/main/java/com/example/mod/ExampleMod.java", "src/main/java/com/example/mod/Plain.java"
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        _authors(r, g, {em: "package com.example.mod;\nimport old.Thing;\npublic class ExampleMod { Thing t; Thing u; void a() { x.oldCall(); } }\n"},
                 "authors: ExampleMod")
        rc, out = _quiet(cascade, r, "port..1.21.3", "none")
        w3, _w = worktree_for(r, "1.21.3")
        _hand(w3, {pl: "package com.example.mod;\n// calls newCall\npublic class Plain { void f() { x.newCall(); } }\n"},
              "fix at 1.21.3")
        w4, _w = worktree_for(r, "1.21.4")
        git(w4, "merge", "--no-ff", "--no-commit", "neoforge-1.21.3")
        before = (w4 / pl).read_bytes()
        # a boundary conflict git leaves in a rows-only file (the 1.21.11 -> 26.1.2 rename): conflict markers there
        before_em = b"<<<<<<< HEAD\nclass ExampleMod { ours }\n=======\nclass ExampleMod { theirs }\n>>>>>>> neoforge-1.21.3\n"
        (w4 / em).write_bytes(before_em)
        expect(rc == 0 and b"x.newCall()" in before,
               f"control: a plain git merge carries 1.21.3's name into 1.21.4 (its rows rename it): {before!r} {out[-300:]}")
        rc, said = _quiet(remake, w4, "1.21.4")
        want_em = rows_tree(w4, resolve_branch(w4, "neoforge-1.21.1"), reader_of_root(w4), "1.21.4", chain(w4, "1.21.4"))[em]
        staged = set(git(w4, "diff", "--cached", "--name-only").stdout.split())
        expect(rc == 0 and (w4 / em).read_bytes() == want_em and b"import new.Thing;" in want_em and em in staged,
               f"remake: the rows-only file re-made from the port branch through 1.21.4's rows, staged: {said} {(w4 / em).read_bytes()!r} "
               f"(after git merge alone: {before_em!r})")
        expect((w4 / pl).read_bytes() == before.replace(b"x.newCall()", b"x.newerCall()") and pl in staged
               and "carried through 1.21.4's rows (a review row)" in said and "finish the merge" in said,
               f"remake: the hand-changed file carried through the rows 1.21.4 adds, its comment kept: {(w4 / pl).read_bytes()!r} {said}")
        git(w4, "commit", "-qm", "merge 1.21.3", check=True)
        head = git(w4, "rev-parse", "HEAD").stdout.strip()
        rc, said = _quiet(remake, w4, "1.21.4")
        expect(rc == 0 and "0 file(s) changed by hand carried" in said and not git(w4, "status", "--porcelain",
               "--untracked-files=no").stdout.strip() and git(w4, "rev-parse", "HEAD").stdout.strip() == head,
               f"remake after the merge commit, nothing left to do: nothing changed, nothing committed: {said}")
        ov = "src/main/java/com/example/mod/Over.java"
        _hand(w4, {ov: "package com.example.mod;\nclass Over { int keep = 6; }\n"}, "1.21.4: Over")
        _hand(w3, {ov: "package com.example.mod;\nclass Over { int fixed = 3; }\n"}, "1.21.3: Over")
        git(w4, "merge", "--no-ff", "--no-commit", "neoforge-1.21.3")
        rc, said = _quiet(remake, w4, "1.21.4")
        expect(rc == 1 and "still hold conflict markers" in said and ov in said and b"<<<<<<<" in (w4 / ov).read_bytes(),
               f"a file both sides changed, in conflict through the rows too: left for a person, named, exit 1: {said}")
        (w4 / ov).write_bytes(b"package com.example.mod;\nclass Over { int keep = 6; int fixed = 3; }\n")
        rc, said = _quiet(remake, w4, "1.21.4")
        expect(rc == 1 and "git still has unmerged" in said and ov in said,
               f"resolved but not added: git still has it unmerged, so not done: {said}")
        git(w4, "add", "--", ov)
        rc, said = _quiet(remake, w4, "1.21.4")
        expect(rc == 0 and "1 already resolved by hand, left as they are" in said
               and (w4 / ov).read_bytes() == b"package com.example.mod;\nclass Over { int keep = 6; int fixed = 3; }\n",
               f"run again once a person resolved it: their file left as they wrote it: {said}")
        git(w4, "merge", "--abort")
        # the rows go over the PARENT's two sides only, never over t's own text: a line t wrote in its own names (here a
        # call spelled as the parent spells it, which the rows would rename) stays as t wrote it
        three = "package com.example.mod;\nclass Three {\n    void a() { x.newCall(); }\n\n\n    int pad;\n}\n"
        _hand(w3, {"src/main/java/com/example/mod/Three.java": three}, "1.21.3: Three")
        git(w4, "merge", "-q", "--no-ff", "-X", "ours", "-m", "merge", "neoforge-1.21.3", check=True)
        _quiet(remake, w4, "1.21.4")                     # right after the merge commit: its rows step, then committed
        git(w4, "commit", "-qm", "1.21.4: the merge through the rows", check=True)
        took = (w4 / "src/main/java/com/example/mod/Three.java").read_text(encoding="utf-8")
        expect(took == three.replace("x.newCall()", "x.newerCall()"), f"a file the parent added: in t's names: {took!r}")
        _hand(w4, {"src/main/java/com/example/mod/Three.java": took.replace("    int pad;\n", "    int pad;\n    void own() { y.newCall(); }\n")},
              "1.21.4: its own line")
        _hand(w3, {"src/main/java/com/example/mod/Three.java": three.replace("x.newCall();", "x.newCall(); x.newCall();")}, "1.21.3: fix")
        git(w4, "merge", "--no-ff", "--no-commit", "neoforge-1.21.3")
        rc, said = _quiet(remake, w4, "1.21.4")
        got3 = (w4 / "src/main/java/com/example/mod/Three.java").read_text(encoding="utf-8")
        expect(rc == 0 and "y.newCall();" in got3 and "x.newerCall(); x.newerCall();" in got3,
               f"the parent's change through the rows, t's own line untouched: {got3!r} {said}")
        git(w4, "merge", "--abort")
        # a modify/delete conflict has no markers (review of this change): still unmerged, so exit 1, never "git commit"
        _hand(w4, {pl: "package com.example.mod;\npublic class Plain { int handFix = 1; }\n"}, "1.21.4: hand fix")
        git(w3, "rm", "-q", pl, check=True); git(w3, "commit", "-qm", "1.21.3: delete Plain", check=True)
        git(w4, "merge", "--no-ff", "--no-commit", "neoforge-1.21.3")
        rc, said = _quiet(remake, w4, "1.21.4")
        expect(rc == 1 and pl in said and "finish the merge" not in said,
               f"a modify/delete conflict is left for a person, exit 1: {rc} {said}")
        git(w4, "merge", "--abort")
        rc, said = _quiet(remake, w3, "1.21.3")
        expect(rc == 2 and "no merge" in said, f"no merge in progress or just made: refused: {said}")
        rc, said = _quiet(remake, r, "1.21.4")
        expect(rc == 2 and "not neoforge-1.21.4" in said and not git(r, "status", "--porcelain", "--untracked-files=no").stdout.strip(),
               f"a checkout not on the version branch (a single-version fork, the layer branch): refused, nothing written: {said}")


def _check_rows_through_merge(expect):
    """The cascade puts the authors' new lines through each version's rows in a file git 3-way-merges (weekly round
    2026-10-21: 6-10 files per version were fixed by hand): a 3-version chain where the authors add a line using a 1.21.1
    API renamed at the middle version (and a swap row there) carries it converted at each version, mechanically, in a
    file every version changed by hand; the version's own text is never put through the rows again (a swap row is not
    idempotent); a helper the converted line names is installed; a real conflict still goes to a person (stops, or a
    decision in the plan). A matrix argument of mulPose is held out of every row. A single-version fork: refused."""
    h = "src/main/java/com/example/mod/H.java"
    body = ("package com.example.mod;\nclass H {\n    int top;\n    int p1;\n    int p2;\n    int p3;\n    void a() { }\n"
            "    int p4;\n    int p5;\n    int p6;\n    int mid;\n    int p7;\n    int p8;\n    int p9;\n    int pad;\n}\n")
    rules = rules_of("member:mulPose\trotate\n")
    m4 = "pose.mulPose(new Matrix4f(\n    a, b));\npose.mulPose(q);\nMatrix4f m = x;\npose.mulPose(m);\n"
    expect(apply_rules(m4, rules) == m4.replace("mulPose(q)", "rotate(q)") and apply_rules_code(m4, rules) == apply_rules(m4, rules),
           f"a member row renaming mulPose leaves the Matrix4f overload alone: {apply_rules(m4, rules)!r}")
    expect(_ps().guard_overloads(body) is body, "text without mulPose goes through the rows untouched by the guard")
    # a mod's own private-use glyph (U+E000, a custom font icon in a string) survives the guard, with and without a
    # mulPose call in the file; a file holding the guard's own mark (U+FDD0) is left unguarded, never altered by it
    for src in ('String s = "\ue000 Mana";\n', 'String s = "\ue000 Mana";\npose.mulPose(new Matrix4f());\n'):
        expect(apply_rules(src, rules) == src and apply_rules_code(src, rules) == src,
               f"a literal U+E000 stays byte-identical through the rows: {apply_rules(src, rules)!r}")
    own = 'String s = "\ufdd0";\npose.mulPose(new Matrix4f());\npose.mulPose(q);\n'
    expect(apply_rules(own, rules) == own.replace("mulPose", "rotate"),
           f"a file holding the mark itself: unguarded (the rows run as they did before the guard), its text kept: {apply_rules(own, rules)!r}")
    # wt_put: a file written back takes the line endings the checkout's own config gives it, not the old file's
    with tempfile.TemporaryDirectory() as d:
        for crlf in ("false", "true"):
            wr = pathlib.Path(d) / crlf
            wr.mkdir()
            git(wr, "init", "-q"); git(wr, "config", "core.autocrlf", crlf)
            (wr / "A.java").write_bytes(b"class A {}\n")
            git(wr, "add", "A.java"); git(wr, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "a")
            (wr / "A.java").write_bytes(b"class A {}\r\n")             # a CRLF work-tree file over an LF blob
            wt_put(wr, "A.java", b"class A { int x; }\n")
            want = b"class A { int x; }\r\n" if crlf == "true" else b"class A { int x; }\n"
            expect((wr / "A.java").read_bytes() == want and wt_bytes(wr, "A.java") == b"class A { int x; }\n",
                   f"core.autocrlf={crlf}: written back as the checkout writes it ({want!r}), read as its blob: "
                   f"{(wr / 'A.java').read_bytes()!r}")
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        lib = pathlib.Path(d) / "lib"
        (lib / "1.21.4/java").mkdir(parents=True)
        (lib / "1.21.4/java/Owners.java").write_text("package @MVPKG@;\npublic final class Owners {\n    public static Object "
                                                     "uuid(Object e) { return e; }\n}\n", encoding="utf-8")
        saved = os.environ.get("MMVU_SHARED_DIR")
        os.environ["MMVU_SHARED_DIR"] = str(lib)
        try:
            w4, _w = worktree_for(r, "1.21.4")
            rn4 = w4 / ".port/1.21.4/renames.tsv"
            # the middle version renames a 1.21.1 member, swaps two names (three rows: applied twice they swap back), and
            # routes a call through a shared helper
            _hand(w4, {".port/1.21.4/renames.tsv": rn4.read_text(encoding="utf-8") + "member:oldMid\tnewMid\n"
                       "re:\\bleftHand\\(\tmv$tmp(\nre:\\brightHand\\(\tleftHand(\nre:\\bmv\\$tmp\\(\trightHand(\n"
                       "re:(\\w+)\\.getOwnerUUID\\(\\)\tcom.example.mod.mv.Owners.uuid(\\1)\n"}, "1.21.4: rows")
            _authors(r, g, {h: body}, "authors: H")
            rc, out = _quiet(cascade, r, "port..1.21.5", "none")
            expect(rc == 0, f"control: H reaches every version through the rows: {out[-400:]}")
            for t, edit in (("1.21.3", ("    int top;\n", "    int top;\n    int own3;\n")),
                            ("1.21.4", ("    int pad;\n", "    int pad;\n    void own() { leftHand(); }\n")),
                            ("1.21.5", ("    int mid;\n", "    int mid;\n    int own5;\n"))):
                wt, _w = worktree_for(r, t)
                _hand(wt, {h: edit}, f"{t}: its own line in H")
            new_a = "    void a() { z.oldMid(); rightHand(); Object o = e.getOwnerUUID(); }\n"
            _authors(r, g, {h: ("    void a() { }\n", new_a)}, "authors: a() calls the 1.21.1 API")
            pdir = pathlib.Path(d) / "plan"
            rc, out = _quiet(cascade, r, "port..1.21.5", mode="plan", out_dir=pdir)
            plan = json.loads((pdir / "CASCADE-PLAN.json").read_text(encoding="utf-8")) if (pdir / "CASCADE-PLAN.json").is_file() else {}
            expect(rc == 0 and any(m["file"] == h and m["version"] == "1.21.4" for m in plan.get("mechanical", []))
                   and not any(x["file"] == h for x in plan.get("decisions", [])),
                   f"cascade --plan: H merged mechanically through 1.21.4's rows, no decision: {plan.get('mechanical')} "
                   f"{[x['file'] for x in plan.get('decisions', [])]} {out[-300:]}")
            rc, out = _quiet(cascade, r, "port..1.21.5", "none")
            got = {t: (ref_files(r, resolve_branch(r, branch_name(t))).get(h) or b"").decode("utf-8") for t in ("1.21.3", "1.21.4", "1.21.5")}
            conv_a = "    void a() { z.newMid(); leftHand(); Object o = com.example.mod.mv.Owners.uuid(e); }\n"
            expect(rc == 0 and new_a in got["1.21.3"] and "int own3;" in got["1.21.3"],
                   f"1.21.3 (no row for these names): the authors' line as written, its own line kept: {got['1.21.3']!r} {out[-400:]}")
            for t in ("1.21.4", "1.21.5"):
                expect(conv_a in got[t] and "void own() { leftHand(); }" in got[t] and "int own3;" in got[t],
                       f"{t}: the authors' new line in the version's names (renamed and swapped once), the version's own "
                       f"swap-spelled line untouched: {got[t]!r} {out[-400:]}")
            expect("int own5;" in got["1.21.5"], f"1.21.5 keeps its own line: {got['1.21.5']!r}")
            ents = {t: [c["overlay"] for c in remerge_entries(ref_files(r, resolve_branch(r, branch_name(t))).get(f".port/{t}/REMERGE.json", b""))]
                    for t in ("1.21.3", "1.21.4", "1.21.5")}
            expect(not any(h in v for v in ents.values()), f"the change counts as taken at every version (no entry): {ents}")
            f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
            f3 = ref_files(r, resolve_branch(r, "neoforge-1.21.3"))
            ow = "src/main/java/com/example/mod/mv/Owners.java"
            expect(b"package com.example.mod.mv;" in f5.get(ow, b"") and ow in f5.get(".port/1.21.5/shared-helpers.txt", b"").decode()
                   and ow not in f3, f"the helper the converted line names is installed where the row applies: {f5.get(ow)!r} "
                   f"{f5.get('.port/1.21.5/shared-helpers.txt')!r} {sorted(k for k in f3 if 'mv/' in k)}")
            # a real conflict (the authors and 1.21.4 change the same line) still goes to a person
            w4, _w = worktree_for(r, "1.21.4")
            _hand(w4, {h: ("    int p9;\n", "    int p9 = 4;\n")}, "1.21.4: p9")
            _authors(r, g, {h: ("    int p9;\n", "    int p9 = 1;\n")}, "authors: p9")
            rc, out = _quiet(cascade, r, "port..1.21.5", mode="plan", out_dir=pdir)
            plan = json.loads((pdir / "CASCADE-PLAN.json").read_text(encoding="utf-8"))
            expect(any(x["file"] == h and "1.21.4" in x["versions"] for x in plan.get("decisions", [])),
                   f"a conflict through the rows too: a decision in the plan: {plan.get('decisions')}")
            rc, out = _quiet(cascade, r, "port..1.21.5", "none")
            expect(rc == 1 and "STOPPED at 1.21.4" in out, f"a conflict through the rows too: the cascade stops there: {out[-400:]}")
        finally:
            os.environ.pop("MMVU_SHARED_DIR") if saved is None else os.environ.__setitem__("MMVU_SHARED_DIR", saved)
    # a single-version fork: no version branches, so nothing of this runs; refused, nothing written
    with tempfile.TemporaryDirectory() as d:
        sv = pathlib.Path(d)
        gs = lambda *a: subprocess.run(["git", "-C", str(sv), *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
        gs("init", "-q", "-b", "neoforge-1.21.1"); gs("config", "user.email", "a@b"); gs("config", "user.name", "a")
        (sv / "A.java").write_text("class A { void f() { pose.mulPose(new Matrix4f()); } }\n", encoding="utf-8")
        gs("add", "-A"); gs("commit", "-qm", "port")
        refs = gs("for-each-ref")
        rc, out = _quiet(cascade, sv, "port..1.21.4", "none")
        expect(rc == 2 and gs("for-each-ref") == refs and not gs("status", "--porcelain"),
               f"a single-version fork: the cascade refuses, nothing written: {out}")


def _check_cutout(expect):
    """The 26.1.2 entityCutout swap (CATALOG V60) on an invented two-branch fork (neoforge-1.21.11 the port branch,
    neoforge-26.1.2 made from it): a file already right, one git merged in the parent's names, one changed by hand, one
    written on 26.x; --fix twice changes nothing the second time; the rows' own output, the version's rows and remake
    take it; a single-version checkout and a version above 26.1.2 are left alone."""
    pkg = "src/main/java/com/example/mod/"
    par = {"Right.java": "class Right {\n    RenderType a(Identifier t) { return RenderTypes.entityCutout(t); }\n"
                         "    RenderType b(Identifier t) { return RenderTypes.entityCutoutNoCull(t, true); }\n}\n",
           "Merged.java": "class Merged {\n    void f() {\n        x(RenderTypes.entityCutout(T));\n        "
                          "y(RenderTypes.entityCutoutNoCull(U));\n        z(RenderTypes::entityCutoutNoCullZOffset);\n    }\n}\n",
           "Hand.java": "class Hand {\n    void g() {\n        draw(RenderTypes.entityCutoutNoCull(TEX));\n"
                        "        fill(RenderTypes.entityCutout(SKIN));\n    }\n    // entityCutout( in a comment is no call\n}\n",
           # review S1: calls already right on 26.x but reordered and edited in a changed block -- paired by argument
           # text, never by position, so neither is flipped; the same with an extra line (the method fallback)
           "Reorder.java": "class Reorder {\n    void r() {\n        a(RenderTypes.entityCutout(T1), 1);\n"
                           "        b(RenderTypes.entityCutoutNoCull(T2), 2);\n    }\n}\n",
           "Reorder2.java": "class Reorder2 {\n    void r() {\n        a(RenderTypes.entityCutout(T1), 1);\n"
                            "        b(RenderTypes.entityCutoutNoCull(T2), 2);\n    }\n}\n"}
    right = par["Right.java"].replace("entityCutout(", "entityCutoutCull(").replace("entityCutoutNoCull(", "entityCutout(")
    hand = ("class Hand {\n    void g() {\n        int k = 2;\n        draw(RenderTypes.entityCutoutNoCull(TEX, k > 1));\n"
            "        fill(RenderTypes.entityCutout(SKIN));\n    }\n"
            "    void own() { draw(RenderTypes.entityCutout(OTHER)); }\n    // entityCutout( in a comment is no call\n}\n")
    reorder = ("class Reorder {\n    void r() {\n        b(RenderTypes.entityCutout(T2), 3);\n"
               "        a(RenderTypes.entityCutoutCull(T1), 4);\n    }\n}\n")
    reorder2 = ("class Reorder2 {\n    void r() {\n        int n = 0;\n        b(RenderTypes.entityCutout(T2), 3);\n"
                "        a(RenderTypes.entityCutoutCull(T1), 4);\n    }\n}\n")
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d) / "fork"
        g = lambda *a: git(r, *a, check=True)
        r.mkdir()
        g("init", "-q", "-b", "neoforge-1.21.11"); g("config", "user.email", "t@example.invalid"); g("config", "user.name", "t")
        (r / "gradle.properties").write_text("minecraft_version=1.21.11\n", encoding="utf-8")
        for n, text in par.items():
            (r / pkg).mkdir(parents=True, exist_ok=True)
            (r / pkg / n).write_text(text, encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "port")
        rc, said = _quiet(cutout_check, r, "neoforge-1.21.11")
        expect(rc == 0 and "not a version branch" in said, f"a single-version checkout: nothing to check: {said}")
        g("checkout", "-q", "-b", "neoforge-26.1.2")
        (r / "gradle.properties").write_text("minecraft_version=26.1.2\n", encoding="utf-8")
        (r / ".port/26.1.2").mkdir(parents=True)
        (r / ".port/26.1.2" / BRANCH_PROPS).write_text(
            "minecraft_version=26.1.2\nbranch=neoforge-26.1.2\nparent=neoforge-1.21.11\nparent_minecraft_version=1.21.11\n"
            "port_branch=neoforge-1.21.11\nbase_minecraft_version=1.21.11\n", encoding="utf-8")
        (r / pkg / "Right.java").write_text(right, encoding="utf-8")
        (r / pkg / "Hand.java").write_text(hand, encoding="utf-8")
        (r / pkg / "Reorder.java").write_text(reorder, encoding="utf-8")
        (r / pkg / "Reorder2.java").write_text(reorder2, encoding="utf-8")
        (r / pkg / "Fresh.java").write_text("class Fresh { RenderType f(Identifier t) { return RenderTypes.entityCutout(t); } }\n",
                                           encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "26.1.2")
        before = {n: (r / pkg / n).read_bytes() for n in ("Right.java", "Merged.java", "Hand.java", "Fresh.java",
                                                           "Reorder.java", "Reorder2.java")}
        g("checkout", "-q", "neoforge-1.21.11")
        rc, said = _quiet(cutout_check, r, "neoforge-26.1.2")
        expect(rc == 1 and "4 to fix (--fix)" in said and "1 paired by position only" in said
               and "2 written on this version with no parent line" in said
               and not git(r, "status", "--porcelain").stdout.strip(),
               f"not checked out: read from the branch, the calls to fix and to decide named, nothing written: {said}")
        rc, said = _quiet(cutout_check, r, "neoforge-26.1.2", True)
        expect(rc == 2 and "not neoforge-26.1.2" in said, f"--fix needs the branch checked out: {said}")
        g("checkout", "-q", "neoforge-26.1.2")
        rc, said = _quiet(cutout_check, r, "neoforge-26.1.2", True)
        got = {n: (r / pkg / n).read_text(encoding="utf-8") for n in before}
        expect(rc == 0 and got["Right.java"].encode() == before["Right.java"] and got["Fresh.java"].encode() == before["Fresh.java"]
               and "x(RenderTypes.entityCutoutCull(T))" in got["Merged.java"] and "y(RenderTypes.entityCutout(U))" in got["Merged.java"]
               and "z(RenderTypes::entityCutoutZOffset)" in got["Merged.java"]
               and "draw(RenderTypes.entityCutoutNoCull(TEX, k > 1))" in got["Hand.java"]
               and "fill(RenderTypes.entityCutoutCull(SKIN))" in got["Hand.java"]
               and f"decide {pkg}Hand.java:4: entityCutoutNoCull( -- paired by position only" in said
               and got["Reorder.java"].encode() == before["Reorder.java"] and got["Reorder2.java"].encode() == before["Reorder2.java"]
               and "void own() { draw(RenderTypes.entityCutout(OTHER)); }" in got["Hand.java"] and "// entityCutout( in" in got["Hand.java"]
               and f"decide {pkg}Fresh.java:1: entityCutout( has no parent line" in said
               and f"decide {pkg}Hand.java:7: entityCutout(" in said,
               f"--fix: the merged calls and a hand-changed file's unchanged line named by the parent's meaning; a call "
               f"paired by position only, right, reordered, fresh and comments left; the guessed and fresh ones listed to "
               f"decide: {said} {got}")
        g("commit", "-qam", "26.1.2: the swap")
        rc, said = _quiet(cutout_check, r, "neoforge-26.1.2", True)
        expect(rc == 0 and " 0 fixed" in said and not git(r, "status", "--porcelain").stdout.strip(),
               f"--fix again on a right tree: nothing changes (idempotent): {said}")
        # the rows' own output and the version's rows over an authors' line (port branch below 26.1.2)
        tip = resolve_branch(r, "neoforge-1.21.11")
        rt = rows_tree(r, tip, reader_of_root(r), "26.1.2", ["26.1.2"])
        rules, _strip = version_rules(reader_of_root(r), "26.1.2")
        add = "@@ -1 +1 @@\n+a(RenderTypes.entityCutout(t)); b(RenderTypes.entityCutoutNoCull(t));\n"
        line = b"a(RenderTypes.entityCutoutCull(t)); b(RenderTypes.entityCutout(t));\n"
        expect(rt[pkg + "Merged.java"] == (r / pkg / "Merged.java").read_bytes() and change_taken(line, add, "A.java", rules)
               and not change_taken(line.replace(b"entityCutoutCull", b"entityCutout", 1), add, "A.java", rules),
               f"rows_tree and change_taken name the family for what the port branch's call meant: {rt[pkg + 'Merged.java']!r}")
        # re-review S2: an argument text unique on one side only, a deleted parent call, a ZOffset against a plain one --
        # never a sure pairing: listed to decide, nothing renamed
        pa = "class A {\n    void m() {\n        x(RenderTypes.entityCutout(T));\n    }\n}\n"
        ca = "class A {\n    void m() {\n        int q = 1;\n        y(RenderTypes.entityCutout(T));\n        x(RenderTypes.entityCutoutCull(T), 1);\n    }\n}\n"
        pb_ = "class B {\n    void m() {\n        x(RenderTypes.entityCutout(TEXTURE));\n    }\n    void n() {\n        k();\n    }\n}\n"
        cb = "class B {\n    void m() {\n    }\n    void n() {\n        k();\n        y(RenderTypes.entityCutout(TEXTURE));\n    }\n}\n"
        pz = "class Z {\n    void m() {\n        a(RenderTypes.entityCutout(TEX));\n    }\n}\n"
        cz = "class Z {\n    void m() {\n        a(RenderTypes.entityCutoutZOffset(TEX), 1);\n    }\n}\n"
        for name_, p_, c_ in (("one-side unique", pa, ca), ("deleted parent call", pb_, cb), ("ZOffset", pz, cz)):
            got_, fx_, dec_, fr_ = cutout_fix_text(p_, c_)
            expect(got_ == c_ and not fx_, f"{name_}: nothing renamed by a guess: {fx_} {dec_} {fr_}")
        # review S3: a table that already carries swap rows (an older hand table) is not swapped twice
        rd = lambda p_: ("re:\\bRenderTypes\\.entityCutoutNoCull\\(\tRenderTypes.entityCutout(\n" if p_.endswith("26.1.2/renames.tsv")
                         else reader_of_root(r)(p_))
        rules2, _s = version_rules(rd, "26.1.2")
        expect(change_taken(line, add, "A.java", rules2), "a version whose rows already swap: the authors' line still reads taken")
        # a hand merge of the parent's new call: remake names it as well (staged); a culling fix made on 26.1.2 on
        # purpose (x back to the non-culling entityCutout), its parent line unchanged, is held as a decision (review S3)
        (r / pkg / "Merged.java").write_text((r / pkg / "Merged.java").read_text(encoding="utf-8").replace(
            "x(RenderTypes.entityCutoutCull(T))", "x(RenderTypes.entityCutout(T))"), encoding="utf-8")
        g("commit", "-qam", "26.1.2: x must not cull")
        g("checkout", "-q", "neoforge-1.21.11")
        (r / pkg / "Merged.java").write_text(par["Merged.java"].replace("    }\n}", "        w(RenderTypes.entityCutout(V));\n    }\n}"),
                                             encoding="utf-8")
        g("commit", "-qam", "authors: one more call")
        g("checkout", "-q", "neoforge-26.1.2")
        git(r, "merge", "--no-ff", "--no-commit", "neoforge-1.21.11")
        rc, said = _quiet(remake, r, "26.1.2")
        m = (r / pkg / "Merged.java").read_text(encoding="utf-8")
        expect(rc == 0 and "w(RenderTypes.entityCutoutCull(V))" in m and "x(RenderTypes.entityCutout(T))" in m
               and pkg + "Merged.java" in git(r, "diff", "--cached", "--name-only").stdout
               and f"decide {pkg}Merged.java:3: entityCutout( -- its parent's entityCutout(" in said and "own choice" in said,
               f"remake after a hand merge: the parent's new call named for its meaning, staged; this version's own "
               f"culling fix held and listed: {said} {m!r}")
        git(r, "merge", "--abort")
        # a version above 26.1.2 over 26.1.2: its parent already speaks 26.x, nothing to check
        g("checkout", "-q", "-b", "neoforge-26.2")
        (r / ".port/26.2").mkdir()
        (r / ".port/26.2" / BRANCH_PROPS).write_text("minecraft_version=26.2\nparent=neoforge-26.1.2\n"
                                                     "parent_minecraft_version=26.1.2\nport_branch=neoforge-1.21.11\n"
                                                     "base_minecraft_version=1.21.11\n", encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "26.2")
        rc, said = _quiet(cutout_check, r, "neoforge-26.2", True)
        expect(rc == 0 and "does not cross" in said and not git(r, "status", "--porcelain").stdout.strip(),
               f"26.2 over 26.1.2: nothing to check: {said}")
        expect(cutout_crossing("26.1.2", "1.21.11") and cutout_crossing("26.3", "1.21.1") and not cutout_crossing("26.2", "26.1.2")
               and not cutout_crossing("1.21.11", "1.21.10"), "cutout_crossing: only a version at 26.1.2+ over one below it")


def _check_stopped_worktree(expect):
    """A cascade stopped at a version leaves its worktree under build/fork-branches/ with the run's records edited, or a
    registration whose directory is gone; the next run reuses or re-makes it instead of refusing (weekly-round dry run).
    A person's edit there is still refused. A single-version fork has no version branch: nothing is made for it."""
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w4, _w = worktree_for(r, "1.21.4")
        (w4 / ".port/1.21.4/INVENTORY-CHECK.json").write_text("{}\n", encoding="utf-8")       # a stopped run's record
        (w4 / ".port/1.21.4/GATES.md").unlink()
        (again, why), said = _quiet(lambda: worktree_for(r, "1.21.4"))
        expect(again == w4 and why is None, f"a worktree holding only the stopped run's records is reused: {why}")
        expect("reusing" in said and "INVENTORY-CHECK.json" in said and "GATES.md" in said,
               f"the reuse names the uncommitted records it carries: {said}")
        (w4 / "src/main/java/com/example/mod/Plain.java").write_text("class Plain { int hand; }\n", encoding="utf-8")
        none_, why = worktree_for(r, "1.21.4")
        expect(none_ is None and "Plain.java" in (why or ""), f"a person's edit in it is still refused: {why}")
        shutil.rmtree(w4)                                   # the directory gone, the worktree still registered
        made, why = worktree_for(r, "1.21.4")
        expect(made == w4 and why is None and (w4 / ".git").exists(), f"a stale registration is pruned and re-made: {why}")
    with tempfile.TemporaryDirectory() as d:
        sv = pathlib.Path(d) / "solo"; sv.mkdir()
        git(sv, "init", "-q", "-b", "neoforge-1.21.1", check=True)
        (sv / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        git(sv, "add", "-A", check=True)
        git(sv, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "port", check=True)
        rc, out = _quiet(cascade, sv, "neoforge-1.21.1..1.21.3", "none")
        w_, why = worktree_for(sv, "1.21.3")
        expect(rc == 2 and w_ is None and "no branch" in (why or "") and not (sv / "build").exists(),
               f"a single-version fork: no cascade, no worktree made: {rc} {out[-200:]} {why}")
    expect(run_output(".port/1.21.4/RESIDUE.md", "1.21.4") and not run_output(".port/1.21.4/renames.tsv", "1.21.4")
           and not run_output(".port/1.21.3/RESIDUE.md", "1.21.4") and not run_output("src/RESIDUE.md", "1.21.4"),
           "run_output: only this version's run records")


def _check_prerelease_pin(expect):
    """A dependent version pinned to a library pre-release (tools/layer-deps.py writes the mark into DEPS.md) is not
    done: its pre-release may ship with it, its full Release and promotion wait for the library's version."""
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        before = target_done(r, "1.21.4")
        w4, _w = worktree_for(r, "1.21.4")
        (w4 / ".port/1.21.4/DEPS.md").write_text("# Dependencies for Minecraft 1.21.4\n\n" + LIBRARY_PRERELEASE_MARK
                                                 + " `com.example:lib` is pinned to a library pre-release\n", encoding="utf-8")
        git(w4, "add", "-A", check=True); git(w4, "commit", "-qm", "1.21.4: pinned to the library's pre-release", check=True)
        after = target_done(r, "1.21.4")
        expect(not any("library pre-release" in x for x in before) and any("library pre-release" in x for x in after),
               f"a version pinned to a library pre-release is not done (control: without the mark it was not said): {after}")
        w5, _w = worktree_for(r, "1.21.5")                  # the mark kept beside the pin in branch.properties counts too
        bp = w5 / f"{REC}/1.21.5/{BRANCH_PROPS}"
        bp.write_text(bp.read_text(encoding="utf-8") + "port_jar_prerelease.com.example\\:lib=lib-1.0-mc1.21.5 not done\n",
                      encoding="utf-8")
        git(w5, "commit", "-qam", "1.21.5: the pin's pre-release mark", check=True)
        expect(any("library pre-release" in x for x in target_done(r, "1.21.5")),
               "the pre-release mark beside the pin in branch.properties keeps the version not done")
        # a red full run on record (GATES-RED.md beside an older green GATES.md) keeps a version branch not done
        w3, _w = worktree_for(r, "1.21.3")
        before3 = target_done(r, "1.21.3")
        (w3 / f"{REC}/1.21.3/GATES-RED.md").write_text("Red full gate run at `abc1234` for Minecraft 1.21.3\n", encoding="utf-8")
        git(w3, "add", "-A", check=True); git(w3, "commit", "-qm", "1.21.3: a red full run", check=True)
        after3 = target_done(r, "1.21.3")
        expect(not any("GATES-RED.md" in x for x in before3) and any("GATES-RED.md" in x for x in after3),
               f"version branch: GATES-RED.md keeps it not done (gates_problems): {after3}")
    # the run records a reused worktree may carry are records for ci-gates.py too (never jar content)
    import ast
    names = {e.value for n in ast.parse((ROOT / "tools/ci-gates.py").read_text(encoding="utf-8")).body
             if isinstance(n, ast.Assign) and any(getattr(x, "id", "") == "GATE_OUTPUTS" for x in n.targets)
             for e in getattr(n.value, "elts", [])}
    expect(set(RUN_OUTPUT_NAMES) == set(fp().RUN_OUTPUTS), "RUN_OUTPUT_NAMES is fork-port.py's RUN_OUTPUTS")
    expect(set(RUN_OUTPUT_NAMES) <= names, f"RUN_OUTPUT_NAMES are all ci-gates.py GATE_OUTPUTS: {set(RUN_OUTPUT_NAMES) - names}")


def _check_untaken_head(expect):
    """The weekly round's first dry run: the head already carries the authors' release (merged earlier, no cascade
    since: every port_taken older). `untaken` names it; a fix cascaded from a version branch, or from a fix branch cut
    from port_taken (--port-ref), carries none of it to any version; --port-ref on the head itself is refused."""
    pl = "src/main/java/com/example/mod/Plain.java"
    em = "src/main/java/com/example/mod/ExampleMod.java"
    an = "src/main/java/com/example/mod/AuthorsNew.java"
    vs = ("1.21.3", "1.21.4", "1.21.5")
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        x = resolve_branch(r, "neoforge-1.21.1")
        taken0 = {t: port_taken(reader_of_ref(r, resolve_branch(r, branch_name(t))), t) for t in vs}
        g("checkout", "-q", "-b", "authors-side", x)
        (r / an).write_text("package com.example.mod;\nclass AuthorsNew { int authorsRelease = 2; }\n", encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "authors: release 2")
        a_sha = g("rev-parse", "HEAD")
        g("update-ref", "refs/remotes/authors/main", a_sha)
        g("checkout", "-q", "neoforge-1.21.1"); g("merge", "-q", "--no-ff", "--no-edit", "authors-side")
        g("branch", "-q", "-D", "authors-side")
        m_sha = g("rev-parse", "HEAD")
        got = untaken_authors(r, "neoforge-1.21.1", "refs/remotes/authors/main")
        expect([(c["sha"], c["merge"], c["versions"]) for c in got] == [(m_sha, True, list(vs)), (a_sha, False, list(vs))]
               and all(taken0[t] == x for t in vs),
               f"untaken: the authors' commit the head has and its merge, at every version (port_taken older): {got} {taken0}")
        rc, out = _quiet(untaken_cmd, r, "authors/main")
        expect(rc == 0 and a_sha[:12] in out and "(merge)" in out and "2 commit(s)" in out, f"untaken (command): {out}")
        nowhere = lambda: all(an not in ref_files(r, resolve_branch(r, branch_name(t)))
                              and git(r, "merge-base", "--is-ancestor", a_sha, resolve_branch(r, branch_name(t))).returncode == 1
                              for t in vs)
        # a fix at the lowest OPEN version (1.21.4), cascaded from that version branch
        w4, _w = worktree_for(r, "1.21.4")
        _hand(w4, {pl: ("int v = 1;", "int v = 1; int fixAt4;")}, "fix KI-3 at 1.21.4")
        rc, out = _quiet(cascade, r, "1.21.4..1.21.5", "none")
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        taken = {t: port_taken(reader_of_ref(r, resolve_branch(r, branch_name(t))), t) for t in vs}
        expect(rc == 0 and b"fixAt4" in f5[pl] and b"fixAt4" not in ref_files(r, resolve_branch(r, "neoforge-1.21.3"))[pl]
               and nowhere() and taken == taken0,
               f"cascade 1.21.4..1.21.5: the fix reaches 1.21.5, the head's untaken authors' code no version: {taken} {out[-400:]}")
        # a fix at the head's version without the authors' code: a fix branch from port_taken, --port-ref
        rc, out = _quiet(cascade, r, "neoforge-1.21.1..1.21.5", "none", port_ref="neoforge-1.21.1",
                         upstream="authors/main")
        expect(rc == 2 and "REFUSED" in out and a_sha[:12] in out and nowhere(),
               f"--port-ref on the head (it has the untaken authors' commit): refused, nothing merged: {out[-400:]}")
        g("checkout", "-q", "-b", "fix/KI-4", x)
        (r / em).write_text((r / em).read_text(encoding="utf-8").replace("void a()", "void fixHead() {} void a()"),
                            encoding="utf-8")
        g("commit", "-qam", "fix KI-4 at the head's version")
        f_sha = g("rev-parse", "HEAD")
        g("checkout", "-q", "neoforge-1.21.1")
        rc, out = _quiet(cascade, r, "neoforge-1.21.1..1.21.5", "none", port_ref="fix/KI-4")
        expect(rc == 2 and "git remote add authors" in out and "set-url --push authors" in out,
               f"--port-ref with no authors' branch to check against: refused, says how to add a fetch-only remote: {out[-300:]}")
        rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none", port_ref="fix/KI-4", upstream="authors/main")
        expect(rc == 2 and "starts at" in out, f"--port-ref only from the port branch: {out[-200:]}")
        rc, out = _quiet(cascade, r, "neoforge-1.21.1..1.21.5", "none", port_ref="fix/KI-4", upstream="authors/main")
        fl = {t: ref_files(r, resolve_branch(r, branch_name(t))) for t in vs}
        taken = {t: port_taken(reader_of_ref(r, resolve_branch(r, branch_name(t))), t) for t in vs}
        expect(rc == 0 and all(b"void fixHead() {}" in fl[t][em] and b"new.Thing" in fl[t][em] for t in vs)
               and b"fixAt4" in fl["1.21.5"][pl] and nowhere() and taken["1.21.3"] == f_sha,
               f"--port-ref fix/KI-4: the fix through each version's rows, the untaken authors' code nowhere, port_taken the "
               f"fix: {taken} {out[-500:]}")
        got = untaken_authors(r, "neoforge-1.21.1", "refs/remotes/authors/main")
        expect({c["sha"] for c in got} == {m_sha, a_sha}, f"untaken after the fixes: the authors' code still offered: {got}")
        rc, out = _quiet(cascade, r, "neoforge-1.21.1..1.21.5", "none")
        expect(rc == 0 and not nowhere() and not untaken_authors(r, "neoforge-1.21.1", "refs/remotes/authors/main"),
               f"control: the head cascade (the authors' box ticked) does carry it, and then nothing is untaken: {out[-300:]}")
    # cascade --apply-decisions straight after read-plan (no earlier --apply): a default `patch` with no diff
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {em: ("Thing t;", "Thing t; int h5;")}, "1.21.5 hand change")
        _authors(r, g, {em: ("Thing t;", "Thing t; int AUTHORS_FIX;"), pl: ("int v = 1;", "int v = 2;")}, "authors")
        pdir = pathlib.Path(d) / "plan"
        rc, out = _quiet(cascade, r, "neoforge-1.21.1..1.21.5", mode="plan", out_dir=pdir)
        plan = json.loads((pdir / "CASCADE-PLAN.json").read_text(encoding="utf-8"))
        ids = [x["id"] for x in plan["decisions"] if x["file"] == em]
        dec = pathlib.Path(d) / "o__lib.decisions.json"        # what read-plan --decisions-dir writes for no answer
        dec.write_text(json.dumps({"range": "neoforge-1.21.1..1.21.5", "decisions": [
            {"id": i, "file": em, "versions": ["1.21.5"], "recommended": "patch", "choice": "patch", "by": "default",
             "reason": ""} for i in ids]}), encoding="utf-8")
        rc, out = _quiet(apply_decisions, r, dec, "none", out_dir=pdir)
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        ents = [c for c in remerge_entries(f5.get(".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == em]
        expect(len(ids) == 1 and rc == 0 and "running cascade --apply first" in out and "left open" in out
               and "does not apply" not in out and b"v = 2" in f5[pl] and len(ents) == 1 and ents[0].get("id") == ids[0]
               and any("did not merge into " + em in w for w in target_done(r, "1.21.5")),
               f"--apply-decisions with read-plan's default (patch, no diff) and no earlier --apply: the merge runs, the "
               f"entry is made and left open (what --apply does), no empty patch fed to git apply: {ents} {out[-600:]}")
        dec.write_text(json.dumps({"range": "neoforge-1.21.1..1.21.5", "decisions": [
            {"id": ids[0] if ids else "?", "choice": "take", "by": "fixer agent", "reason": "their fix"}]}), encoding="utf-8")
        rc, out = _quiet(apply_decisions, r, dec, "none", out_dir=pdir)
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        expect(rc == 0 and "running cascade --apply first" not in out and b"AUTHORS_FIX" in f5[em]
               and not [c for c in remerge_entries(f5.get(".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == em],
               f"--apply-decisions again with the fixer's answer: applied, the entry cleared: {out[-400:]}")
    # cascade --apply-decisions --to V, one version at a time (the round's per-version cascade step): each step merges
    # up to V only, the versions above untouched; stepping to the top ends where one run over the range does
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        _authors(r, g, {pl: ("int v = 1;", "int v = 2;")}, "authors")
        pdir = pathlib.Path(d) / "plan"
        dec = pathlib.Path(d) / "o__lib.decisions.json"
        dec.write_text(json.dumps({"range": "neoforge-1.21.1..1.21.5", "decisions": []}), encoding="utf-8")
        has = lambda t: b"v = 2" in ref_files(r, resolve_branch(r, branch_name(t))).get(pl, b"")
        seen = []
        for t in ("1.21.3", "1.21.4", "1.21.5"):
            rc, out = _quiet(apply_decisions, r, dec, "none", out_dir=pdir, to=t)
            seen.append((t, rc, [has(x) for x in ("1.21.3", "1.21.4", "1.21.5")]))
        expect(seen == [("1.21.3", 0, [True, False, False]), ("1.21.4", 0, [True, True, False]),
                        ("1.21.5", 0, [True, True, True])],
               f"--to V: each step carries the authors' change up to V only: {seen}")
        # the full-range run (no --to) applies an answer a middle version holds (its `to` is no hop)
        _authors(r, g, {em: ("Thing t;", "Thing t; int MID;")}, "authors 2")
        w4_, _w = worktree_for(r, "1.21.4")
        _hand(w4_, {em: ("Thing t;", "Thing t; int h4;")}, "1.21.4 hand change")
        rc, out = _quiet(cascade, r, "neoforge-1.21.1..1.21.5", mode="plan", out_dir=pdir)
        plan2 = json.loads((pdir / "CASCADE-PLAN.json").read_text(encoding="utf-8"))
        mid = [x for x in plan2["decisions"] if x["file"] == em and "1.21.4" in (x.get("versions") or [])]
        expect(bool(mid), f"the plan has a decision a middle version holds: {plan2['decisions']}")
        if mid:
            dec.write_text(json.dumps({"range": "neoforge-1.21.1..1.21.5", "decisions": [
                {"id": mid[0]["id"], "choice": "take", "by": "fixer agent", "reason": "theirs"}]}), encoding="utf-8")
            rc, out = _quiet(apply_decisions, r, dec, "none", out_dir=pdir)
            f4 = ref_files(r, resolve_branch(r, "neoforge-1.21.4"))
            expect(rc == 0 and b"MID" in f4[em] and "1.21.4: 1 decision(s) applied" in out,
                   f"--apply-decisions over the range applies a middle version's answer: {out[-500:]}")
        # an answer keyed by a stale id (the plan's preview hashed the diff before the head's own merge): the one
        # answer for that file applies; two answers that disagree for one file never do
        _authors(r, g, {em: ("int MID;", "int MID; int LATE;")}, "authors 3")
        w4_, _w = worktree_for(r, "1.21.4")
        _hand(w4_, {em: ("Thing t;", "Thing t; int h4c;")}, "1.21.4 hand change 2")
        rc, out = _quiet(cascade, r, "neoforge-1.21.1..1.21.5", mode="plan", out_dir=pdir)
        for answers_, want_late in (([{"id": "0" * 12, "file": em, "choice": "take", "by": "plan", "reason": "theirs"},
                                      {"id": "1" * 12, "file": em, "choice": "keep", "by": "plan", "reason": "ours"}], False),
                                     # one answer per group of versions: the one naming 1.21.4 applies there
                                     ([{"id": "0" * 12, "file": em, "choice": "take", "by": "plan", "reason": "theirs",
                                        "versions": ["1.21.4"]},
                                       {"id": "1" * 12, "file": em, "choice": "keep", "by": "plan", "reason": "ours",
                                        "versions": ["1.21.5"]}], True)):
            dec.write_text(json.dumps({"range": "neoforge-1.21.1..1.21.5", "decisions": answers_}), encoding="utf-8")
            rc, out = _quiet(apply_decisions, r, dec, "none", out_dir=pdir)
            f4 = ref_files(r, resolve_branch(r, "neoforge-1.21.4"))
            expect((b"LATE" in f4[em]) == want_late and (("answered by " + "0" * 12) in out) == want_late,
                   f"a stale-id answer: applied by its file when it is the one for that version ({want_late}): {out[-500:]}")
        rc, out = _quiet(apply_decisions, r, dec, "none", out_dir=pdir, to="1.21.9")
        expect(rc == 2 and "not a version of the block's range" in out, f"--to a version off the range: refused: {out[-200:]}")
    # a single-version fork: no version branches, nothing untaken to name
    with tempfile.TemporaryDirectory() as d:
        sv = pathlib.Path(d)
        gs = lambda *a: subprocess.run(["git", "-C", str(sv), *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
        gs("init", "-q", "-b", "neoforge-1.21.1"); gs("config", "user.email", "a@b"); gs("config", "user.name", "a")
        (sv / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        gs("add", "-A"); gs("commit", "-qm", "port"); gs("update-ref", "refs/remotes/authors/main", "HEAD")
        rc, out = _quiet(untaken_cmd, sv, "authors/main")
        expect(rc == 2 and "single-version" in out and untaken_authors(sv, "neoforge-1.21.1", "authors/main") == [],
               f"a single-version fork: untaken names nothing: {out}")


def _check_decision_carried(expect):
    """#424 item 5: an answered `patch` whose change the version's file already holds (a hand fix, an earlier run)
    reverse-applies: the decision counts as carried, its entry cleared, not as "not applied"."""
    em = "src/main/java/com/example/mod/ExampleMod.java"
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {em: ("Thing t;", "Thing t; int h5;")}, "1.21.5 hand change")
        _authors(r, g, {em: ("Thing t;", "Thing t; int AUTHORS_FIX;")}, "authors")
        pdir = pathlib.Path(d) / "plan"
        rc, out = _quiet(cascade, r, "neoforge-1.21.1..1.21.5", "none", mode="apply", out_dir=pdir)
        ents = [c for c in remerge_entries(ref_files(r, resolve_branch(r, "neoforge-1.21.5")).get(
            ".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == em]
        expect(len(ents) == 1, f"carried decision: the fixture's open entry at 1.21.5: {ents} {out[-400:]}")
        if len(ents) != 1:
            return
        w5, _w = worktree_for(r, "1.21.5")
        f = w5 / em
        f.write_text(f.read_text(encoding="utf-8").replace("int h5;", "int h5; int AUTHORS_FIX;"), encoding="utf-8")
        # the answer's patch is in the port branch's names (apply_decisions puts it through the version's rows)
        patch = git(w5, "diff", "--", em).stdout.replace("new.Thing", "old.Thing").replace("newCall", "oldCall")
        git(w5, "commit", "-qam", "1.21.5: the fixer's change, by hand", check=True)
        dec = pathlib.Path(d) / "dec.json"
        dec.write_text(json.dumps({"range": "neoforge-1.21.1..1.21.5", "decisions": [
            {"id": ents[0]["id"], "choice": "patch", "patch": patch, "by": "fixer agent", "reason": "the fix"}]}),
            encoding="utf-8")
        rc, out = _quiet(apply_decisions, r, dec, "none", out_dir=pdir)
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        left = [c for c in remerge_entries(f5.get(".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == em]
        expect(bool(patch.strip()) and rc == 0 and "NOT applied" not in out and "already" in out and not left
               and f5[em].count(b"AUTHORS_FIX") == 1 and b"already carried" in f5.get(".port/DECISIONS.md", b""),
               f"a patch already in the file: carried (it reverse-applies), the entry cleared, logged: {left} {out[-600:]}")


def _check_side_conflicts(expect):
    """#425 item 5: a merge-up whose only conflicts are a per-version pin both sides re-pinned (t keeps its own) and a
    rules list both sides only added lines to (the union) merges by itself, never stopping at a conflict."""
    lock, rules = "examplemod/core.lock", "tools/leak-rules.txt"
    ok = resolve_side_conflict(b"a\nb\n", b"a\n", b"a\nc\n", "1.21.5", "1.21.4", union=True)
    expect(ok == ("union", b"a\nb\nc\n"), f"side conflicts: two added lines of a row list are a union: {ok}")
    expect(resolve_side_conflict(b"a\nb\n", b"a\n", b"a\nc\n", "1.21.5", "1.21.4") is None,
           "side conflicts: lines both added to a file that is no declared row list stay a conflict")
    yb, yo = b"steps:\n  - run: a\n", b"steps:\n  - run: a\n  - uses: x/y@v1\n    with:\n      k: 1\n"
    yt = b"steps:\n  - run: a\n  - uses: z/w@v2\n    with:\n      k: 2\n"
    expect(resolve_side_conflict(yo, yb, yt, "1.21.5", "1.21.4") is None
           and resolve_side_conflict(yo, yb, yt, "1.21.5", "1.21.4", union=True) is None,
           "side conflicts: two YAML blocks added at one place stay a conflict (never a union that loses a `with:`)")
    expect(resolve_side_conflict(b"x=0\nfoo=1\n", b"x=0\n", b"x=0\nfoo=2\n", "1.21.5", "1.21.4", union=True) is None
           and resolve_side_conflict(b"x=0\nfoo = 1\n", b"x=0\n", b"x=0\nfoo: 2\n", "1.21.5", "1.21.4", union=True)
           is None, "side conflicts: two added lines setting one key (k=, k =, k:) stay a conflict")
    rl = resolve_side_conflict(b"[a]\nre:x\nre:y\n  i\nre:w\nre:u\n", b"[a]\nre:x\n",
                               b"[a]\nre:x\nre:z\n  i\nre:v\nre:u\n", "1.21.5", "1.21.4", union=True)
    expect(rl is not None and rl[1].count(b"  i\n") == 2 and rl[1].count(b"re:u\n") == 1 and rl[1].count(b"re:") == 6,
           f"side conflicts: `re:` rows set no key; an indented (structural) line both added is never dropped: {rl}")
    pin = resolve_side_conflict(b"v=1-mc1.21.5\n", b"v=0-mc1.21.4\n", b"v=1-mc1.21.4\n", "1.21.5", "1.21.4")
    expect(pin == ("own pin", b"v=1-mc1.21.5\n"), f"side conflicts: each side's pin names its own version: {pin}")
    expect(resolve_side_conflict(b"x=2\n", b"x=1\n", b"x=3\n", "1.21.5", "1.21.4") is None
           and resolve_side_conflict(b"v=1-mc1.21.40\n", b"v=0\n", b"v=1-mc1.21.4\n", "1.21.5", "1.21.4") is None,
           "side conflicts: a rewritten line naming no version (or 1.21.40, not 1.21.4) stays a conflict")
    with tempfile.TemporaryDirectory() as d:
        r, _g, _run = _migrated_fixture(d)
        w4, _w = worktree_for(r, "1.21.4")
        _hand(w4, {lock: "tag=examplemod-1.0.0-mc1.21.4\n", rules: "alpha\n"}, "1.21.4: a pin and a rules list")
        rc, out = _quiet(cascade, r, "1.21.4..1.21.5", "none")
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {lock: "tag=examplemod-1.0.0-mc1.21.5\n"}, "1.21.5: its own pin")
        w4, _w = worktree_for(r, "1.21.4")
        _hand(w4, {lock: "tag=examplemod-1.0.1-mc1.21.4\n", rules: "alpha\nbeta\n"}, "1.21.4: re-pinned, a rule")
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {lock: "tag=examplemod-1.0.1-mc1.21.5\n", rules: "alpha\ngamma\n"}, "1.21.5: re-pinned, a rule")
        rc2, out2 = _quiet(cascade, r, "1.21.4..1.21.5", "none")
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        expect(rc == 0 and rc2 == 0 and f5.get(lock) == b"tag=examplemod-1.0.1-mc1.21.5\n"
               and sorted((f5.get(rules) or b"").split()) == [b"alpha", b"beta", b"gamma"]
               and "own pin kept" in out2 and "union kept" in out2,
               f"side conflicts: the merge-up keeps 1.21.5's pin and the rules' union: {f5.get(lock)} {f5.get(rules)} "
               f"{out[-300:]} {out2[-600:]}")


def _check_random_sequences(expect, n=None, seed=20261017, say=None):
    """The invariant, under random sequences: after EVERY step, each authors' change a version has reached (its port
    commit at or under the version's port_taken) is in that version's file, or held there by an entry the done check
    lists (or a deferred one whose dependency is still dropped there). Steps: an authors' edit, a hand edit on a
    version, a plain cascade whose conflict a person resolves by keeping ours, a dependency dropped or back, a plain
    cascade, a cascade --apply. Self-contained (it runs against older code too: FB_RANDOM_SEQUENCES sets the count)."""
    import inspect, random
    entries_of = globals().get("remerge_entries") or (lambda data: (json.loads(data or b"{}") or {}).get("conflicts", []))
    # about 2.5 s each on Linux (200: some 9 minutes); opt-in only (--deep, or FB_RANDOM_SEQUENCES=N)
    n = int(os.environ.get("FB_RANDOM_SEQUENCES") or "200") if n is None else n
    if n <= 0:
        return []
    rnd = random.Random(seed)
    has_apply = "mode" in inspect.signature(cascade).parameters
    versions = ("1.21.3", "1.21.4", "1.21.5", "1.21.8")
    files = {"E": "src/main/java/com/example/mod/ExampleMod.java", "A": "src/main/java/com/example/mod/mixin/AMixin.java",
             "P": "src/main/java/com/example/mod/Plain.java", "C": "src/main/java/com/example/mod/compat/OtherCompat.java"}
    slot_re = re.compile(r"int slot(\d) = (\w+) \+ (\w+);")
    deps_row = {"other": "| `com.example:other` | optional | `1` | dropped: no build | - |",
                "jeiish": "| `x:jeiish` | optional | `1` | dropped: no build | - |"}
    violations = []
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        r, g, _run = _migrated_fixture(d)
        _quiet(add_target, r, "1.21.8", allow_undone_parent=True)

        def port_edit(fn, msg):
            g("checkout", "-q", "-f", "neoforge-1.21.1")
            fn()
            g("add", "-A"); g("commit", "-qm", msg)
            g("checkout", "-q", "-f", "neoforge-1.21.x")
        slots = "\n int slot0 = 0 + 0;\n\n\n int slot1 = 0 + 0;\n}\n"

        def setup():
            for k in ("E", "A", "P"):
                f = r / files[k]
                text = f.read_text(encoding="utf-8").rstrip("\n")
                f.write_text(text[:text.rindex("}")].rstrip() + slots, encoding="utf-8")
            (r / files["C"]).parent.mkdir(parents=True, exist_ok=True)
            (r / files["C"]).write_text("package com.example.mod.compat;\nclass OtherCompat {\n boolean on() { return "
                                        "ModList.get().isLoaded(\"other\"); }" + slots, encoding="utf-8")
        port_edit(setup, "authors: slots")
        rc, out = _quiet(cascade, r, "port..1.21.8", "none")
        assert rc == 0, out[-500:]
        heads = {ln.split()[1]: ln.split()[0] for ln in g("for-each-ref", "--format=%(objectname) %(refname)",
                                                        "refs/heads").splitlines()}

        def reset():
            for ref, sha in heads.items():
                git(r, "update-ref", ref, sha, check=True)
            for t in versions:
                w = r / "build/fork-branches" / t
                if w.is_dir():
                    git(w, "merge", "--abort"); git(w, "checkout", "-q", "-f", branch_name(t))
                    git(w, "reset", "-q", "--hard", heads[f"refs/heads/{branch_name(t)}"]); git(w, "clean", "-fdq")
            g("checkout", "-q", "-f", "neoforge-1.21.x"); g("reset", "-q", "--hard", heads["refs/heads/neoforge-1.21.x"])
            g("clean", "-fdq")
        counter = [0]

        def fresh():
            counter[0] += 1
            return str(1000 + counter[0])

        def line_edit(text, slot, part, value):
            def sub(m):
                if m.group(1) != str(slot):
                    return m.group(0)
                a, b = m.group(2), m.group(3)
                return f"int slot{slot} = {value if part == 0 else a} + {value if part == 1 else b};"
            return slot_re.sub(sub, text)
        changes = []        # (key, slot, part, value, port commit, its parent)

        focus = {}             # per sequence: the version, file and slot most steps act on, so the steps meet

        def pick_file():
            return focus["k"] if rnd.random() < 0.7 else rnd.choice("EAPC")

        def pick_version():
            return focus["t"] if rnd.random() < 0.7 else rnd.choice(versions)

        def pick_slot():
            return focus["slot"] if rnd.random() < 0.6 else rnd.randrange(2)

        def authors():
            k, slot, part = pick_file(), pick_slot(), rnd.randrange(2)
            value = fresh()
            f = r / files[k]
            base = resolve_branch(r, "neoforge-1.21.1")
            port_edit(lambda: f.write_text(line_edit(f.read_text(encoding="utf-8"), slot, part, value), encoding="utf-8"),
                      f"authors: {k}{slot}.{part}={value}")
            changes.append((k, slot, part, value, resolve_branch(r, "neoforge-1.21.1"), base))
            return f"authors {k}{slot}.{part}={value}"

        def hand():
            t, k, slot, part = pick_version(), pick_file(), pick_slot(), rnd.randrange(2)
            w, _why = worktree_for(r, t)
            if w is None or not (w / files[k]).is_file():
                return f"hand {t} {k}: no file"
            f = w / files[k]
            value = "h" + fresh()
            f.write_text(line_edit(f.read_text(encoding="utf-8"), slot, part, value), encoding="utf-8")
            git(w, "commit", "-qam", f"{t}: hand {k}{slot}.{part}", check=True)
            return f"hand {t} {k}{slot}.{part}={value}"

        def deps():
            t, which = (focus["t"] if rnd.random() < 0.85 else rnd.choice(versions)), ("other" if rnd.random() < 0.8 else "jeiish")
            w, _why = worktree_for(r, t)
            p = w / REC / t / "DEPS.md"
            text = read_file(p) or "| dependency | role | base pin | for this target | from |\n|---|---|---|---|---|\n"
            row = deps_row[which]
            text = text.replace(row + "\n", "") if row in text else text + row + "\n"
            p.write_text(text, encoding="utf-8")
            git(w, "add", "-A"); git(w, "commit", "-qm", f"{t}: deps {which}", check=True)
            return f"deps {t} {which} {'dropped' if row in text else 'back'}"

        def plain():
            rc, out = _quiet(cascade, r, "port..1.21.8", "none")
            return f"cascade rc {rc}"

        def manual():
            rc, out = _quiet(cascade, r, "port..1.21.8", "none")
            m = re.search(r"cascade STOPPED at (\S+): (\S+) does not merge into", out)
            if not m:
                return f"cascade rc {rc} (no conflict)"
            t, pname = m.group(1), m.group(2)
            w, _why = worktree_for(r, t)
            git(w, "merge", "--no-edit", pname)
            for f in [x for x in git(w, "diff", "--name-only", "--diff-filter=U").stdout.splitlines() if x]:
                if git(w, "checkout", "--ours", "--", f).returncode == 0:
                    git(w, "add", "--", f)
                else:
                    git(w, "rm", "-q", "--", f)
            git(w, "commit", "-qm", f"{t}: merged {pname} by hand, ours kept")
            return f"manual merge at {t}"

        def apply_():
            if not has_apply:
                return plain()
            rc, out = _quiet(cascade, r, "port..1.21.8", "none", mode="apply", out_dir=d / "plan")
            return f"apply rc {rc}"
        steps = [(authors, 30), (hand, 20), (manual, 10), (deps, 10), (plain, 15), (apply_, 15)]

        anc = {}

        def is_anc(a_, b_):
            if (a_, b_) not in anc:
                anc[(a_, b_)] = git(r, "merge-base", "--is-ancestor", a_, b_).returncode == 0
            return anc[(a_, b_)]

        def check(trail):
            for t in versions:
                tip = resolve_branch(r, branch_name(t))
                fl = ref_files(r, tip)
                props_ = parse_props(fl.get(f"{REC}/{t}/{BRANCH_PROPS}", b"").decode("utf-8", "replace"))
                taken = props_.get("port_taken") or git(r, "merge-base", tip, resolve_branch(r, "neoforge-1.21.1")).stdout.strip()
                reached = [c for c in changes if is_anc(c[4], taken)]
                if not reached:
                    continue
                with tempfile.TemporaryDirectory() as e:
                    root = pathlib.Path(e)              # the records are all the done check's entry test reads
                    for p_, data_ in fl.items():
                        if p_.startswith(REC + "/"):
                            (root / p_).parent.mkdir(parents=True, exist_ok=True)
                            (root / p_).write_bytes(data_)
                    listed = "\n".join(remerge_open(root, t, fl))
                ents = entries_of(fl.get(f"{REC}/{t}/REMERGE.json", b""))
                dropped = {m.group(1) for m in re.finditer(r"`([^`]+)` \| optional \| `1` \| dropped:",
                                                           fl.get(f"{REC}/{t}/DEPS.md", b"").decode("utf-8", "replace"))}
                for (k, slot, part) in {(c[0], c[1], c[2]) for c in reached}:
                    path = files[k]
                    data = fl.get(path)
                    if data is None:
                        continue
                    m = [x for x in slot_re.finditer(data.decode("utf-8", "replace")) if x.group(1) == str(slot)]
                    have = m[0].group(2 + part) if m else None
                    mine = [c for c in reached if (c[0], c[1], c[2]) == (k, slot, part)]
                    if have == mine[-1][3]:
                        for c in mine:
                            took.add((t, c))
                        continue
                    missing = [c for c in mine if (t, c) not in took]
                    if not missing:
                        continue                        # the version changed it itself after taking every change
                    first = missing[0]
                    cover = [c for c in ents if c.get("overlay") == path and c.get("from")
                             and is_anc(c["from"], first[5])
                             and (f"did not merge into {path}" in listed or c.get("deferred") in dropped)]
                    if not cover:
                        return (f"{t}: the authors' {k}{slot}.{part}={first[3]} (and later) is not in {path} "
                                f"(it has {have}) and no listed entry holds it from {first[5][:8]}: "
                                f"{[(c.get('since'), c.get('deferred')) for c in ents if c.get('overlay') == path]}")
            return None
        t0 = time.monotonic()
        for i in range(n):
            reset()
            changes.clear()
            took = set()
            focus.update(t=rnd.choice(versions[1:]), k=rnd.choice("CCCAEP"), slot=rnd.randrange(2))
            trail = [f"focus {focus['t']} {focus['k']}{focus['slot']}"]
            # a random start: the focus version may already have its own change to the focus slot, and drop a dependency
            if rnd.random() < 0.6:
                trail.append(hand())
            if rnd.random() < 0.5:
                trail.append(deps())
            for _j in range(rnd.randint(3, 6)):
                fn = rnd.choices([s_ for s_, _w in steps], [w_ for _s, w_ in steps])[0]
                trail.append(fn())
                why = check(trail)
                if why:
                    violations.append(f"sequence {i}: {' / '.join(trail)} -> {why}")
                    break
        (say or (lambda x: None))(f"random sequences: {n} in {time.monotonic() - t0:.0f} s, {len(violations)} violation(s)")
    expect(not violations, f"the taken-or-recorded invariant holds under {n} random sequences (seed {seed}): "
                           + " || ".join(violations[:3]))
    return violations


def _check_deferred_integration(expect):
    """Review finding t8: an unrelated dropped dependency does not make a file an absent integration -- the authors'
    change to it is an open decision, never dropped silently."""
    em = "src/main/java/com/example/mod/ExampleMod.java"
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {".port/1.21.5/DEPS.md": "| dependency | role | base pin | for this target | from |\n|---|---|---|---|---|\n"
                   "| `x:jeiish` | optional | `1` | dropped: no build for 1.21.5 | - |\n",
                   em: ("Thing t;", "Thing t; boolean h5 = ModList.get().isLoaded(\"other\");")}, "1.21.5 hand change")
        _authors(r, g, {em: ("Thing t;", "Thing t; int AUTHORS_FIX;")}, "authors fix")
        rc, out = _quiet(cascade, r, "port..1.21.5", "none", mode="apply")
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        ents = [c for c in remerge_entries(f5.get(".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == em]
        expect(rc == 0 and len(ents) == 1 and not ents[0].get("deferred") and "AUTHORS_FIX" in ents[0].get("diff", "")
               and any("did not merge into " + em in w for w in target_done(r, "1.21.5")),
               f"t8: an unrelated dropped dependency: the authors' change is an open entry, 1.21.5 not done: {ents}")
        expect("git push origin neoforge-1.21.3:keep-current/<date>-1.21.3" in out
               and "nothing was pushed: git push" not in out,
               f"t8: a round's cascade (--apply) closes with the keep-current PR step, not a direct push: {out[-400:]}")
    # t11: a deferred entry never closes by an unrelated edit of its file; it opens again when the dependency returns
    deps = ("| dependency | role | base pin | for this target | from |\n|---|---|---|---|---|\n"
            "| `com.example:other` | optional | `1` | {} | - |\n")
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {".port/1.21.5/DEPS.md": deps.format("dropped: no build for 1.21.5"),
                   em: ("Thing t;", "Thing t; boolean h5 = ModList.get().isLoaded(\"other\");")}, "1.21.5 hand change")
        _authors(r, g, {em: ("Thing t;", "Thing t; int AUTHORS_FIX;")}, "authors")
        rc, out = _quiet(cascade, r, "port..1.21.5", "none", mode="apply")
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        ents = [c for c in remerge_entries(f5.get(".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == em]
        quiet = not any("did not merge into " + em in w for w in target_done(r, "1.21.5"))
        _hand(w5, {em: ("void a()", "void a2() {} void a()")}, "an unrelated fix to the same file")
        _hand(w5, {".port/1.21.5/DEPS.md": deps.format("com.example:other:2.0")}, "the integration is back")
        why = target_done(r, "1.21.5")
        expect(rc == 0 and len(ents) == 1 and ents[0].get("deferred") == "com.example:other" and quiet
               and any("did not merge into " + em in w for w in why),
               f"t11: a deferred entry survives an unrelated edit and opens again when its dependency returns: {why}")


def _check_origin_sync(expect):
    """Weekly round 2026-10-21: the cascade read a local lower branch that origin had moved past (a wrong merge base).
    The same as origin, or ahead of it: used as it is; strictly behind: fast-forwarded (a clean checked-out worktree
    too); --plan reads origin's commit and changes no real branch; diverged, or behind with a dirty checkout: refused."""
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        o = pathlib.Path(d) / "origin.git"
        git(r, "clone", "-q", "--bare", str(r), str(o), check=True)
        git(r, "remote", "add", "origin", str(o), check=True)
        git(r, "fetch", "-q", "origin", check=True)
        before = {b: resolve_branch(r, b) for b in ("neoforge-1.21.3", "neoforge-1.21.4", "neoforge-1.21.5")}
        rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none")
        expect(rc == 0 and "fast-forwarded" not in out and "REFUSED" not in out
               and all(resolve_branch(r, b) == c for b, c in before.items()),
               f"origin_sync: local branches the same as origin: the cascade as before: {out[-300:]}")
        other = pathlib.Path(d) / "other"
        git(d, "clone", "-q", str(o), str(other), check=True)
        for k in ("user.name", "user.email"):
            git(other, "config", k, "a@b", check=True)
        def on_origin(b, f, text):
            git(other, "checkout", "-q", b, check=True)
            (other / f).write_text(text, encoding="utf-8")
            git(other, "add", "-A", check=True); git(other, "commit", "-qm", f"{b}: on origin", check=True)
            git(other, "push", "-q", "origin", b, check=True)
            return git(other, "rev-parse", "HEAD", check=True).stdout.strip()
        new4 = on_origin("neoforge-1.21.4", "NOTE4.txt", "merged on origin\n")
        rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none", mode="plan", out_dir=str(pathlib.Path(d) / "plan"))
        expect(rc == 0 and resolve_branch(r, "neoforge-1.21.4") == before["neoforge-1.21.4"]
               and "reading origin's" in out, f"origin_sync --plan: origin's commit read, no real branch changed: {out[-400:]}")
        w4, _w = worktree_for(r, "1.21.4")
        rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none")
        expect(rc == 0 and resolve_branch(r, "neoforge-1.21.4") == new4 and (w4 / "NOTE4.txt").is_file()
               and "fast-forwarded the local neoforge-1.21.4" in out,
               f"origin_sync: a strictly-behind clean checked-out branch is fast-forwarded: {out[-400:]}")
        new4b = on_origin("neoforge-1.21.4", "NOTE4.txt", "again\n")
        (w4 / "Plain.txt").write_text("x\n", encoding="utf-8"); git(w4, "add", "Plain.txt", check=True)
        rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none")
        expect(rc == 2 and "uncommitted changes" in out and resolve_branch(r, "neoforge-1.21.4") == new4,
               f"origin_sync: behind with a dirty checkout: refused, nothing moved: {out[-300:]}")
        git(w4, "reset", "-q", "--hard", check=True)
        rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none")
        expect(rc == 0 and resolve_branch(r, "neoforge-1.21.4") == new4b, f"origin_sync: clean again, fast-forwarded: {out[-300:]}")
        on_origin("neoforge-1.21.5", "NOTE5.txt", "origin only\n")
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {"NOTE5b.txt": "local only\n"}, "1.21.5: local only")
        mine5 = resolve_branch(r, "neoforge-1.21.5")
        rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none")
        expect(rc == 2 and "has diverged from origin/neoforge-1.21.5" in out and resolve_branch(r, "neoforge-1.21.5") == mine5,
               f"origin_sync: a diverged branch refuses the cascade: {out[-300:]}")
        git(w5, "reset", "-q", "--hard", "origin/neoforge-1.21.5", check=True)
        _hand(w5, {"NOTE5c.txt": "ahead\n"}, "1.21.5: a merge not pushed yet")
        rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none")
        expect(rc == 0 and "REFUSED" not in out, f"origin_sync: a local branch ahead of origin is used as it is: {out[-300:]}")


def _check_deferred_uses(expect):
    """Weekly round 2026-10-21: a file outside the integration package whose authors' change uses a class the version
    drops as a dropped dependency's integration takes the deferred default (not an escalation); --apply-decisions
    takes the owner's `deferred:<dependency>` answer for an escalated one."""
    pl = "src/main/java/com/example/mod/Plain.java"
    dep = "curse.maven:example-spells-123"
    deps = ("| dependency | role | base pin | for this target | from |\n|---|---|---|---|---|\n"
            f"| `{dep}` | extra | `1` | dropped: no 1.21.5 build (extra) | CurseForge |\n")
    drops = "com/example/mod/compat/example_spells/SpellStaff.java\ncom/example/mod/other/Loose.java\n"
    expect(dep_named("example_spells", {dep}) == dep and dep_named("examplespells", {dep}) == dep
           and dep_named("other", {dep}) is None and dep_named(dep, {dep}) == dep
           and dep_named("example", {dep}) is None and dep_named("core", {"a.b:core-tweaks"}) is None
           and class_dep("com/example/mod/compat/core/X.java", "| `a.b:core-tweaks` | extra | `1` | dropped: x | - |\n") is None
           and class_dep("com/example/mod/compat/example_spells/SpellStaff.java", deps) == dep
           and class_dep("com/example/mod/other/Loose.java", deps) is None,
           "dep_named / class_dep: an integration package's name stands for its dropped dependency, nothing else does")
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {".port/1.21.5/DEPS.md": deps, ".port/1.21.5/drops.txt": drops,
                   pl: ("int v = 1;", "int v = 1; int h5;")}, "1.21.5: a hand change, a dropped integration")
        _authors(r, g, {pl: ("int v = 1;", "int v = 1; SpellStaff staff;")}, "authors: the staff")
        rc, out = _quiet(cascade, r, "port..1.21.5", "none", mode="apply", out_dir=str(pathlib.Path(d) / "plan"))
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        ents = [c for c in remerge_entries(f5.get(".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == pl]
        plan = json.loads((pathlib.Path(d) / "plan" / "CASCADE-PLAN.json").read_text(encoding="utf-8"))
        pd = [x for x in plan["decisions"] if x["file"] == pl]
        expect(rc == 0 and len(ents) == 1 and ents[0].get("deferred") == dep and not ents[0].get("escalate")
               and b"SpellStaff" not in f5[pl] and not any("did not merge into " + pl in w for w in target_done(r, "1.21.5"))
               and f"keep (deferred on {dep})".encode() in f5.get(".port/DECISIONS.md", b"")
               and pd and pd[0]["choice"] == DEFERRED + dep and not pd[0]["escalate"],
               f"a file using a dropped integration's class: the deferred default, proposed as deferred:<dep>: {ents} {pd} "
               f"{out[-400:]}")
    # review S2-2: a change that also changes other lines, or is over the budget, is escalated, deferred:<dep> recommended
    for edit, budget_, what in ((("int v = 1;", "int v = 2; SpellStaff staff;"), DEFAULT_BUDGET_LINES, "a mixed change"),
                                (("int v = 1;", "int v = 1; SpellStaff staff;"), 1, "over the budget")):
        with tempfile.TemporaryDirectory() as d:
            r, g, _run = _migrated_fixture(d)
            w5, _w = worktree_for(r, "1.21.5")
            _hand(w5, {".port/1.21.5/DEPS.md": deps, ".port/1.21.5/drops.txt": drops,
                       pl: ("int v = 1;", "int v = 1; int h5;")}, "1.21.5: a hand change, a dropped integration")
            _authors(r, g, {pl: edit}, "authors: the staff and more")
            rc, out = _quiet(cascade, r, "port..1.21.5", "none", mode="apply", budget=budget_)
            f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
            ents = [c for c in remerge_entries(f5.get(".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == pl]
            expect(rc == 0 and len(ents) == 1 and ents[0].get("escalate") and not ents[0].get("deferred")
                   and ents[0].get("choice") == DEFERRED + dep
                   and any("did not merge into " + pl in w for w in target_done(r, "1.21.5")),
                   f"{what} naming a dropped integration's class: escalated (deferred:<dep> recommended), not deferred: "
                   f"{ents} {out[-300:]}")
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {".port/1.21.5/DEPS.md": deps, ".port/1.21.5/drops.txt": drops,
                   pl: ("int v = 1;", "int v = 1; int h5;")}, "1.21.5: a hand change, a dropped class")
        _authors(r, g, {pl: ("int v = 1;", "int v = 1; Loose loose;")}, "authors: a loose class")
        rc, out = _quiet(cascade, r, "port..1.21.5", "none", mode="apply")
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        ents = [c for c in remerge_entries(f5.get(".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == pl]
        expect(rc == 0 and len(ents) == 1 and ents[0].get("escalate") and not ents[0].get("deferred"),
               f"a dropped class no dropped dependency owns: escalated as before: {ents}")
        did = ents[0].get("id") if ents else "?"
        bad, good = pathlib.Path(d) / "bad.json", pathlib.Path(d) / "good.json"
        bad.write_text(json.dumps({"range": "port..1.21.5", "decisions": [{"id": did, "choice": "deferred:nosuchmod",
                                                                          "by": "owner"}]}), encoding="utf-8")
        good.write_text(json.dumps({"range": "port..1.21.5", "decisions": [{"id": did, "choice": "deferred:example_spells",
                                                                           "by": "owner", "reason": "kept, deferred"}]}),
                        encoding="utf-8")
        rc_b, out_b = _quiet(apply_decisions, r, str(bad), "none")
        rc_g, out_g = _quiet(apply_decisions, r, str(good), "none")
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        ents = [c for c in remerge_entries(f5.get(".port/1.21.5/REMERGE.json", b"")) if c.get("overlay") == pl]
        expect(rc_b == 1 and "is not a dependency" in out_b and rc_g == 0 and len(ents) == 1
               and ents[0].get("deferred") == dep and not ents[0].get("escalate")
               and f"keep (deferred on {dep}) | owner".encode() in f5.get(".port/DECISIONS.md", b"")
               and not any("did not merge into " + pl in w for w in target_done(r, "1.21.5")),
               f"--apply-decisions deferred:<dep>: the entry kept, deferred, logged; an undropped name refused: "
               f"{ents} {out_b[-300:]} {out_g[-300:]}")


def _check_release_gate_record(expect):
    """A Port CI pre-release's gate summaries are a version's Gate C record when the branch has no current GATES.md:
    green and current -> done's gates item passes; a FAIL row, summaries naming two commits, a jar-relevant change
    since, or no summary at all -> it does not."""
    global gh_read
    with tempfile.TemporaryDirectory() as d:
        r, _g, _run = _migrated_fixture(d)
        w, _w = worktree_for(r, "1.21.5")
        gm = w / ".port/1.21.5/GATES.md"
        if gm.is_file():
            gm.unlink()
            git(w, "commit", "-qam", "1.21.5: no committed gate record", check=True)
        h = git(w, "rev-parse", "--short", "HEAD").stdout.strip()
        git(r, "remote", "remove", "origin")
        git(r, "remote", "add", "origin", "https://github.com/owner/examplemod.git")
        def summary(c, env, gate="PASS"):
            return (f"Gates for `examplemod` at `{c}` for Minecraft 1.21.5 ({env} environment) -- run by CI\n\n"
                    "| check | result | detail |\n|---|---|---|\n| Gate A -- mixin-config integrity | PASS | 1 test(s) |\n"
                    f"| Gate C -- real client, `launch` | {gate} | reached title screen |\n")
        files_ = {}
        def rel(tag, names):
            return {"tag_name": tag, "published_at": "2026-10-28T00:00:00Z",
                    "assets": [{"name": n, "browser_download_url": f"https://example.invalid/{tag}/{n}"} for n in names]}
        keep = gh_read
        def gh_read(url, accept=None):
            if url not in files_:
                raise OSError(f"HTTP Error 400 for {url}")
            return files_[url].encode("utf-8")
        try:
            def setup(rels, contents):
                RELEASES.clear()
                RELEASES["owner/examplemod"] = rels
                files_.clear()
                files_.update(contents)
            def gates_why():
                return [x for x in target_done(r, "1.21.5") if "Gate C" in x or "GATES" in x or "release" in x]
            tag = "examplemod-1.0-mc1.21.5"
            u = lambda n: f"https://example.invalid/{tag}/{n}"
            setup([rel(tag, ["gates-full.md", "gates-minimal.md", "examplemod-1.0.jar"])],
                  {u("gates-full.md"): summary(h, "full"), u("gates-minimal.md"): summary(h, "minimal")})
            why = gates_why()
            expect(not why, f"a green, current release record stands for GATES.md: {why}")
            # the fork's own Gate C (.port/<mc>/gate-c.json, issue #308): the full summary's row is the Gate C, the
            # minimal one's `full only` row stands only beside it
            def own(c, env, gate="PASS"):
                return summary(c, env).replace(
                    "| Gate C -- real client, `launch` | PASS | reached title screen |\n",
                    f"| Gate C -- fork's own (`tools/gate/rig.sh`, release set) | {gate} | `tools/gate/rig.sh smoke` "
                    "(release_args) exited 0 in 31.0 min |\n" if env == "full" else
                    "| Gate C -- fork's own (`tools/gate/rig.sh`) | full only | declared in `.port/1.21.5/gate-c.json`: it "
                    "runs on the full environment only, whose summary holds its verdict |\n")
            setup([rel(tag, ["gates-full.md", "gates-minimal.md"])],
                  {u("gates-full.md"): own(h, "full"), u("gates-minimal.md"): own(h, "minimal")})
            why = gates_why()
            expect(not why, f"the fork's own Gate C PASS (full) and `full only` (minimal): a release record: {why}")
            expect(gate_text_problems(own(h, "full"), "1.21.5")[1] == [], "a GATES.md with the fork's own Gate C PASS")
            setup([rel(tag, ["gates-full.md", "gates-minimal.md"])],
                  {u("gates-full.md"): own(h, "full", "FAIL"), u("gates-minimal.md"): own(h, "minimal")})
            why = gates_why()
            expect(any("FAIL" in x for x in why), f"the fork's own Gate C FAIL: not done: {why}")
            setup([rel(tag, ["gates-full.md", "gates-minimal.md"])],
                  {u("gates-full.md"): summary(h, "full"), u("gates-minimal.md"): own(h, "minimal")})
            why = gates_why()
            expect(any("no green Gate C" in x and "gates-minimal.md" in x for x in why),
                   f"`full only` with no fork's own Gate C PASS beside it is no Gate C: {why}")
            expect(gate_text_problems(own(h, "minimal"), "1.21.5")[1] != [], "a GATES.md with only `full only`: no Gate C")
            # the fork's own Gate C in Port CI's gate-c job: the full leg says `own job`, gates-gate-c.md holds the PASS
            own_job = own(h, "full").replace(
                "| Gate C -- fork's own (`tools/gate/rig.sh`, release set) | PASS | `tools/gate/rig.sh smoke` (release_args) "
                "exited 0 in 31.0 min |\n", "| Gate C -- fork's own (`tools/gate/rig.sh`) | own job | declared in "
                "`.port/1.21.5/gate-c.json`: it runs in Port CI's gate-c job |\n")
            gc_sum = own(h, "full").replace("(full environment)", "(full: the fork's own Gate C environment)")
            setup([rel(tag, ["gates-full.md", "gates-gate-c.md", "gates-minimal.md"])],
                  {u("gates-full.md"): own_job, u("gates-gate-c.md"): gc_sum, u("gates-minimal.md"): own(h, "minimal")})
            why = gates_why()
            expect(own_job != own(h, "full") and not why,
                   f"the fork's own Gate C in its own job (`own job` + gates-gate-c.md PASS): a release record: {why}")
            setup([rel(tag, ["gates-full.md", "gates-minimal.md"])],
                  {u("gates-full.md"): own_job, u("gates-minimal.md"): own(h, "minimal")})
            why = gates_why()
            expect(any("no green Gate C" in x for x in why),
                   f"`own job` with no gate-c summary beside it is no Gate C: {why}")
            # the API asset URL refused (a signed redirect, a proxy): the download link is read instead
            rel_api = rel(tag, ["gates-full.md", "gates-minimal.md"])
            for a_ in rel_api["assets"]:
                a_["url"] = "https://api.invalid/assets/" + a_["name"]
            setup([rel_api], {u("gates-full.md"): summary(h, "full"), u("gates-minimal.md"): summary(h, "minimal")})
            why = gates_why()
            expect(not why, f"an API asset read that fails falls back to the download link: {why}")
            setup([rel(tag, ["gates-full.md", "gates-minimal.md"])],
                  {u("gates-full.md"): summary(h, "full"), u("gates-minimal.md"): summary(h, "minimal", "FAIL")})
            why = gates_why()
            expect(any("FAIL" in x for x in why), f"a FAIL row in one summary: not done: {why}")
            setup([rel(tag, ["gates-full.md", "gates-minimal.md"])],
                  {u("gates-full.md"): summary(h, "full"), u("gates-minimal.md"): summary("0000000", "minimal")})
            why = gates_why()
            expect(any("different commits" in x for x in why), f"summaries naming two commits: not done: {why}")
            setup([rel(tag, ["examplemod-1.0.jar"])], {})
            why = gates_why()
            expect(any("carries gate summaries" in x for x in why), f"a release with no summary: not done: {why}")
            # the release a caller asked about (layer-deps.py's library-first check of --port-release o/r@TAG, #305): a
            # refusal names TAG and what its record lacks, not the last (oldest) release the search read
            older = "examplemod-0.9-mc1.21.5"
            no_c = summary(h, "full").replace("| Gate C -- real client, `launch` | PASS | reached title screen |\n", "")
            old_r = dict(rel(older, ["gates-full.md"]), published_at="2026-10-01T00:00:00Z")
            setup([rel(tag, ["gates-full.md"]), old_r],
                  {u("gates-full.md"): no_c, f"https://example.invalid/{older}/gates-full.md": summary(h, "full", "FAIL")})
            plain = gates_why()
            asked = [x for x in target_done(r, "1.21.5", release=("owner/examplemod", tag))
                     if "Gate C" in x or "GATES" in x or "release" in x]
            expect(any(older in x for x in plain), f"control: with no release named, the last release read is named: {plain}")
            expect(asked and any(tag in x and "no green Gate C" in x for x in asked) and not any(older in x for x in asked),
                   f"the release asked about: named, with what its gate record lacks (no Gate C row): {asked}")
            setup([old_r], {f"https://example.invalid/{older}/gates-full.md": summary(h, "full", "FAIL")})
            asked = [x for x in target_done(r, "1.21.5", release=("owner/examplemod", tag)) if "release" in x]
            expect(any(f"no release {tag} for Minecraft 1.21.5" in x for x in asked) and not any(older in x for x in asked),
                   f"a release asked about that the list lacks: said so, by its tag: {asked}")
            setup([rel(tag, ["examplemod-1.0.jar"]), old_r], {f"https://example.invalid/{older}/gates-full.md": summary(h, "full", "FAIL")})
            asked = [x for x in target_done(r, "1.21.5", release=("owner/examplemod", tag)) if "release" in x]
            expect(any(f"release {tag} carries no gate summaries" in x for x in asked) and not any(older in x for x in asked),
                   f"a release asked about with no summary: its own reason: {asked}")
            ci_head = lambda c, env: summary(c, env).replace(" for Minecraft 1.21.5", "", 1)   # CI on a version branch
            setup([rel(tag, ["gates-full.md", "gates-minimal.md"])],
                  {u("gates-full.md"): ci_head(h, "full"), u("gates-minimal.md"): ci_head(h, "minimal")})
            why = gates_why()
            expect(not why, f"a release summary with no `for Minecraft` (CI's version-branch header): the tag's: {why}")
            setup([rel(tag, ["gates-full.md"])], {u("gates-full.md"): summary(h, "full").replace("1.21.5", "1.21.4", 1)})
            why = gates_why()
            expect(any("for Minecraft 1.21.4, not 1.21.5" in x for x in why), f"a summary naming another version: {why}")
            expect(gate_text_problems(ci_head(h, "full"), "1.21.5")[1] == [f"GATES.md is for Minecraft ?, not 1.21.5"],
                   "a committed GATES.md still names its version")
            setup([rel(tag, ["gates-full.md"])], {u("gates-full.md"): summary(h, "full")})
            _hand(w, {"src/main/java/com/example/mod/Later.java": "package com.example.mod;\nclass Later {}\n"},
                  "1.21.5: a jar-relevant change after the release")
            why = gates_why()
            expect(any("changed since" in x for x in why), f"a jar-relevant change since the release: not done: {why}")
        finally:
            gh_read = keep
            RELEASES.clear()


def _check_ledgered_not_ok(expect):
    """A REVIEW.md not-ok row is a ledgered finding (not a reason t is not done) only when its note names an S3/S4
    issue open at t that lists that file: another file, an S2, an issue closed at t, an id it only prefixes, or a note
    naming no issue still block."""
    ki = load("ki_fb", "known-issues.py")
    def issue(i, sev, files, st):
        return {"id": i, "title": "x", "severity": sev, "lowest": min(v for v, x in st.items() if x != "n/a"),
                "source": "review", "override": {"severity": sev, "reason": "fixture"},
                "rubric": {"failure": "cosmetic", "reach": "feature", "visibility": "invisible", "workaround": False},
                "status": st, "files": files}
    led = {"schema": ki.SCHEMA, "issues": [issue("EX-7", "S4", ["src/A.java"], {"1.21.5": "open"}),
                                         issue("EX-8", "S2", ["src/B.java"], {"1.21.5": "open"}),
                                         issue("EX-9", "S3", ["src/C.java"], {"1.21.4": "open", "1.21.5": "n/a"})]}
    with tempfile.TemporaryDirectory() as d:
        (pathlib.Path(d) / ".port").mkdir()
        (pathlib.Path(d) / ".port/KNOWN-ISSUES.json").write_text(json.dumps(led), encoding="utf-8")
        minor = ledgered_minor(d, "1.21.5", d)
    expect(minor == {"EX-7": {"src/A.java"}}, f"only the S3/S4 issue open at the version: {minor}")
    rows = {("changed", "src/A.java"): ("not-ok", "stands; " + "x" * 300 + " ledgered as EX-7 (S4)"),
            ("item", "src/A.java"): ("not-ok", "a new defect, not yet ledgered"),
            ("changed", "src/D.java"): ("not-ok", "see EX-7"),
            ("missing", "src/A.java"): ("not-ok", "see EX-70"),
            ("changed", "src/B.java"): ("not-ok", "EX-8 (S2)"),
            ("changed", "src/C.java"): ("ok", "fine")}
    got = accept_ledgered(rows, minor)
    expect(got[("changed", "src/A.java")][0] == "ok" and all(got[k] == v for k, v in rows.items() if k[1] != "src/A.java"
                                                           or k[0] != "changed"),
           f"only the row naming its ledgered S3/S4 issue (past any note length) is accepted: {got}")


def _check_change_reviews(expect):
    """CHANGE-REVIEWS.md: a fix reviewed at 1.21.4 and carried, byte for byte, to 1.21.5 (the same file before, the same
    file after) keeps 1.21.5's REVIEW.md current; the rows absent, or any other change, makes it stale."""
    fx = "src/main/java/com/example/mod/Fixed.java"
    with tempfile.TemporaryDirectory() as d:
        r, _g, _run = _migrated_fixture(d)
        ws = {}
        for t in ("1.21.4", "1.21.5"):
            w, _w = worktree_for(r, t)
            ws[t] = w
            _hand(w, {fx: "package com.example.mod;\nclass Fixed {\n int f() { return 0; }\n}\n"}, f"{t}: the file")
            rv = w / f".port/{t}/REVIEW.md"
            h = git(w, "rev-parse", "--short", "HEAD").stdout.strip()
            rv.write_text(re.sub(r"(?m)^- commit: \S+", f"- commit: {h}", rv.read_text(encoding="utf-8")), encoding="utf-8")
            git(w, "commit", "-qam", f"{t}: review at its branch commit", check=True)
        w4, w5 = ws["1.21.4"], ws["1.21.5"]
        before4 = git(w4, "rev-parse", "HEAD").stdout.strip()
        fix = (" return 0;", " return 1; // the fix")
        _hand(w4, {fx: fix}, "1.21.4: the fix")
        n = add_change_reviews(r, w4, [fx], before4, "o/x 1.21.4, round 2026-10-27")
        git(w4, "add", "-A", check=True); git(w4, "commit", "-qm", "1.21.4: reviewed change recorded", check=True)
        expect(n == 1 and add_change_reviews(r, w4, [fx], before4, "again") == 0,
               f"one row per reviewed change, never twice: {n}")
        _hand(w5, {fx: fix}, "1.21.5: the same fix, merged up")
        why = target_done(r, "1.21.5")
        expect(any(w.startswith("REVIEW.md") and "changed since" in w for w in why),
               f"control: the fix without its review record makes 1.21.5's review stale: {why}")
        rows = (w4 / REC / CHANGE_REVIEWS).read_text(encoding="utf-8")
        _hand(w5, {f"{REC}/{CHANGE_REVIEWS}": rows}, "1.21.5: the record, merged up")
        why = target_done(r, "1.21.5")
        expect(not any(w.startswith("REVIEW.md") for w in why),
               f"the same change to the same file, reviewed at 1.21.4, keeps 1.21.5's review current: {why}")
        _hand(w5, {fx: (" return 1;", " return 2;")}, "1.21.5: a change of its own")
        why = target_done(r, "1.21.5")
        expect(any(w.startswith("REVIEW.md") and "changed since" in w for w in why),
               f"a change no review saw makes it stale again: {why}")


def _check_cascade_plan(expect):
    """cascade --plan / --apply / --apply-decisions on a 4-version fixture: one conflict at two versions grouped into one
    decision, a mechanical one resolved, an optional integration absent at a version decided by default (logged), an
    escalated one open at its versions while the versions above go on, and the answers clearing it everywhere."""
    am = "src/main/java/com/example/mod/mixin/AMixin.java"
    mf = "src/main/java/com/example/mod/M.java"
    oc = "src/main/java/com/example/mod/compat/OtherCompat.java"
    bg = "src/main/java/com/example/mod/Big.java"
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        _quiet(add_target, r, "1.21.8", allow_undone_parent=True)
        w8, _w = worktree_for(r, "1.21.8")
        _hand(w8, {".port/1.21.8/renames.tsv": "# 1.21.8\nFoo\tBar\n",
                   ".port/1.21.8/DEPS.md": "# Dependencies for Minecraft 1.21.8\n\n| dependency | role | base pin | for this "
                   "target | from |\n|---|---|---|---|---|\n| `com.example:other` | optional | `1.0` | dropped: no build "
                   "for 1.21.8 | - |\n"}, "1.21.8: a row and a dropped integration")
        _authors(r, g, {mf: "package com.example.mod;\nclass M {\n Foo f;\n\n\n\n int y = 1;\n}\n",
                        oc: "package com.example.mod.compat;\nclass OtherCompat {\n boolean on() { return ModList.get()"
                            ".isLoaded(\"other\"); }\n void hook() { Other.call(); }\n}\n",
                        bg: "package com.example.mod;\nclass Big {\n int x = 1;\n}\n"}, "authors: three classes")
        # a REVIEW.md naming 1.21.4's branch commit, so one review of the authors' change can cover it (item 5)
        w4, _w = worktree_for(r, "1.21.4")
        rv = w4 / ".port/1.21.4/REVIEW.md"
        h4 = git(w4, "rev-parse", "--short", "HEAD").stdout.strip()
        rv.write_text(re.sub(r"(?m)^- commit: \S+", f"- commit: {h4}", rv.read_text(encoding="utf-8")), encoding="utf-8")
        git(w4, "commit", "-qam", "1.21.4: review at its branch commit", check=True)
        port0 = resolve_branch(r, "neoforge-1.21.1~1")
        rc, out = _quiet(cascade, r, "port..1.21.8", "none")
        expect(rc == 0, f"plan fixture: the new classes reach every version: {out[-300:]}")
        port_a = resolve_branch(r, "neoforge-1.21.1")
        why = target_done(r, "1.21.4")
        expect(any(w.startswith("REVIEW.md") and "changed since" in w for w in why),
               f"control: the authors' change merged since 1.21.4's review makes it stale: {why}")
        rc, out = _quiet(review_authors, r, f"{port0}..{port_a}", "fresh agent X, not the fixer", "the three new classes read")
        why = target_done(r, "1.21.4")
        expect(rc == 0 and not any(w.startswith("REVIEW.md") for w in why),
               f"one review of the authors' change (AUTHORS-REVIEWS.md) covers a version that took it through the rows only: {why}")
        w3, _w = worktree_for(r, "1.21.3")
        _hand(w3, {am: ("void h() {}", "void h() { three(); }")}, "1.21.3's own AMixin")
        w5, _w = worktree_for(r, "1.21.5")
        _hand(w5, {am: ("void h() {}", "void h() { five(); }"), bg: ("int x = 1;", "int x = 5;")}, "1.21.5's own AMixin and Big")
        _hand(w8, {mf: ("int y = 1;", "int y = 8;"), oc: ("void hook() { Other.call(); }", "void hook() { /* other is absent at 1.21.8 */ }")},
              "1.21.8's own M and the stubbed integration")
        _authors(r, g, {am: ("void h() {}", "void h() { authors(); }"), mf: ("Foo f;", "Foo f, g;"),
                        oc: ("void hook() { Other.call(); }", "void hook() { Other.call(); Other.more(); }"),
                        bg: ("int x = 1;\n", "int x = 2;\n" + "".join(f" int extra{i} = {i};\n" for i in range(100)))},
                 "authors: four changes")
        refs = g("for-each-ref", "--format=%(refname) %(objectname)")
        pdir = pathlib.Path(d) / "plan"
        rc, out = _quiet(cascade, r, "port..1.21.8", mode="plan", out_dir=pdir)
        plan = json.loads((pdir / "CASCADE-PLAN.json").read_text(encoding="utf-8")) if (pdir / "CASCADE-PLAN.json").is_file() else {}
        by_file = {x["file"]: x for x in plan.get("decisions", [])}
        expect(rc == 0 and g("for-each-ref", "--format=%(refname) %(objectname)") == refs and not g("status", "--porcelain"),
               f"cascade --plan changes no real branch and no checkout: {out[-300:]}")
        a_ = by_file.get(am, {})
        expect(len([x for x in plan.get("decisions", []) if x["file"] == am]) == 1
               and {"1.21.3", "1.21.5"} <= set(a_.get("versions", [])) and not a_.get("escalate"),
               f"one conflict at 1.21.3 and 1.21.5 (and carried to 1.21.8) is one decision: {a_.get('versions')}")
        expect(any(m["file"] == mf and m["version"] == "1.21.8" for m in plan.get("mechanical", [])) and mf not in by_file,
               f"a difference only 1.21.8's rows make (Foo->Bar) plus a hand edit elsewhere: merged mechanically: {plan.get('mechanical')}")
        o_ = by_file.get(oc, {})
        expect(o_.get("class") == "optional-integration" and o_.get("executed") and o_.get("versions") == ["1.21.8"]
               and o_.get("deferred") == "com.example:other",
               f"the integration absent at 1.21.8: decided by default (keep, stubbed), deferred on its dependency: {o_}")
        b_ = by_file.get(bg, {})
        expect(b_.get("escalate") and set(b_.get("versions", [])) == {"1.21.5", "1.21.8"} and plan.get("escalated") == 1,
               f"an authors' change over the budget: escalated, at 1.21.5 and carried to 1.21.8: {b_.get('versions')}")
        issue = (pdir / "ISSUE.md").read_text(encoding="utf-8") if (pdir / "ISSUE.md").is_file() else ""
        expect(b_.get("id", "?") in issue and a_.get("id", "?") not in issue and DECISIONS_BEGIN in issue
               and isinstance(plan.get("elapsed_s"), (int, float)),
               "the owner's issue holds only the escalated item, with a machine-readable block; the plan says its run time")
        say_time = plan.get("elapsed_s")
        # --head-merge: the same authors' change NOT yet in the port branch (the weekly plan's case) -- merged into it on
        # the throwaway clone first -- plans the same decisions; already in it, nothing is simulated
        tip = resolve_branch(r, "neoforge-1.21.1")
        g("update-ref", "refs/heads/neoforge-1.21.1", f"{tip}~1")
        refs_b = g("for-each-ref", "--format=%(refname) %(objectname)")
        hdir = pathlib.Path(d) / "plan-hm"
        rc_h, out_h = _quiet(cascade, r, "port..1.21.8", mode="plan", out_dir=hdir, head_merge=tip)
        hp = json.loads((hdir / "CASCADE-PLAN.json").read_text(encoding="utf-8")) if (hdir / "CASCADE-PLAN.json").is_file() else {}
        expect(rc_h == 0 and (hp.get("head_merge") or {}).get("merged") and hp["head_merge"]["conflicts"] == []
               and sorted((x["id"], x["file"], tuple(x["versions"])) for x in hp.get("decisions", []))
               == sorted((x["id"], x["file"], tuple(x["versions"])) for x in plan.get("decisions", []))
               and g("for-each-ref", "--format=%(refname) %(objectname)") == refs_b,
               f"--head-merge: the authors' commit merged into the head on the throwaway clone plans the decisions it "
               f"would raise once merged; no real ref moves: {hp.get('head_merge')} {out_h[-300:]}")
        g("update-ref", "refs/heads/neoforge-1.21.1", tip)
        rc_h, out_h = _quiet(cascade, r, "port..1.21.8", mode="plan", out_dir=hdir, head_merge=tip)
        hp = json.loads((hdir / "CASCADE-PLAN.json").read_text(encoding="utf-8"))
        expect(rc_h == 0 and hp["head_merge"].get("already") and len(hp["decisions"]) == len(plan["decisions"]),
               f"--head-merge with the commit already in the head: nothing simulated, the plan as without it: {hp['head_merge']}")
        # --apply: everything merged; only the files with a decision are held, per file, and travel up
        rc, out = _quiet(cascade, r, "port..1.21.8", "none", mode="apply", out_dir=pdir)
        f8 = ref_files(r, resolve_branch(r, "neoforge-1.21.8"))
        f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
        open_ = {t: [c["overlay"] for c in remerge_entries(ref_files(r, resolve_branch(r, branch_name(t))).get(f".port/{t}/REMERGE.json", b""))]
                 for t in ("1.21.3", "1.21.4", "1.21.5", "1.21.8")}
        expect(rc == 0 and git(r, "merge-base", "--is-ancestor", resolve_branch(r, "neoforge-1.21.5"),
                               resolve_branch(r, "neoforge-1.21.8")).returncode == 0
               and b"Bar f, g;" in f8[mf] and b"y = 8" in f8[mf] and b"absent at 1.21.8" in f8[oc]
               and b"int x = 5;" in f5[bg] and b"five();" in f5[am],
               f"--apply: every version merged (1.21.8 above the held ones too), M merged mechanically, the integration kept: {out[-500:]}")
        expect(open_["1.21.4"] == [] and set(open_["1.21.5"]) == {am, bg} and set(open_["1.21.8"]) >= {am, bg} and am in open_["1.21.3"],
               f"open entries only where a decision is held (1.21.4 has none; 1.21.8 carries 1.21.5's): {open_}")
        expect(not any("did not merge into" in w for w in target_done(r, "1.21.4"))
               and any("did not merge into " + bg in w for w in target_done(r, "1.21.8")),
               "only the versions with an open entry are held by it")
        expect(oc in f8.get(".port/DECISIONS.md", b"").decode() and "cascade default" in f8.get(".port/DECISIONS.md", b"").decode(),
               "the default decision is logged in .port/DECISIONS.md with its reasoning")
        def8 = [c for c in remerge_entries(f8.get(".port/1.21.8/REMERGE.json", b"")) if c.get("overlay") == oc]
        expect(len(def8) == 1 and def8[0].get("deferred") == "com.example:other" and "Other.more()" in def8[0].get("diff", "")
               and not any(oc in w for w in target_done(r, "1.21.8")),
               f"the authors' change to the integration is kept as a deferred entry, not counted against done: {def8}")
        # the integration returns at 1.21.8 (DEPS.md no longer drops it): the deferred entry is an open one again
        w8b, _w = worktree_for(r, "1.21.8")
        dp = w8b / ".port/1.21.8/DEPS.md"
        saved_deps = dp.read_text(encoding="utf-8")
        dp.write_text(saved_deps.replace("dropped: no build for 1.21.8", "com.example:other:2.0"), encoding="utf-8")
        git(w8b, "commit", "-qam", "1.21.8: the integration has a build again", check=True)
        expect(any("did not merge into " + oc in w for w in target_done(r, "1.21.8")),
               "once the dependency is no longer dropped at 1.21.8, the deferred entry counts as open")
        git(w8b, "reset", "-q", "--hard", "HEAD~1")
        # the answers: the owner's (Big: our value kept, by content) and the fixer's default (AMixin: take)
        block = read_decisions(pdir / "ISSUE.md")
        for x in block["decisions"]:
            x.update(choice="content", content="package com.example.mod;\nclass Big {\n int x = 5; // ours kept, the "
                     "authors' extras not wanted here\n}\n", reason="our value is the port's; the extras are 1.21.1 only")
        block["decisions"].append({"id": a_.get("id"), "choice": "take", "by": "fixer agent (default)",
                                   "reason": "their fix through the rows; our one-line hooks are not needed any more"})
        ans = pathlib.Path(d) / "answers.json"
        ans.write_text(json.dumps(block), encoding="utf-8")
        rc, out = _quiet(apply_decisions, r, ans, "none", out_dir=pdir)
        files = {t: ref_files(r, resolve_branch(r, branch_name(t))) for t in ("1.21.3", "1.21.5", "1.21.8")}
        left_ = {t: remerge_entries(fl.get(f".port/{t}/REMERGE.json", b"")) for t, fl in files.items()}
        plan2 = json.loads((pdir / "CASCADE-PLAN.json").read_text(encoding="utf-8"))
        expect(rc == 0 and not any(c for v in left_.values() for c in v if not c.get("deferred")) and all(b"authors();" in fl[am] and b"three()" not in fl[am]
                                                           and b"five()" not in fl[am] for fl in files.values())
               and b"Bar.class" in files["1.21.8"][am] and b"ours kept" in files["1.21.8"][bg] and b"ours kept" in files["1.21.5"][bg]
               and plan2.get("open") == 0 and not (pdir / "ISSUE.md").exists(),
               f"--apply-decisions: each answer at every version holding it, the entries cleared, the re-plan empty: {left_} {out[-500:]}")
        log8 = files["1.21.8"].get(".port/DECISIONS.md", b"").decode()
        expect(b_.get("id", "?") in log8 and a_.get("id", "?") in log8 and "owner" in log8,
               f"the answers are logged in .port/DECISIONS.md, carried up with the merge: {log8[-400:]}")
        expect(isinstance(say_time, (int, float)) and say_time < 120, f"the plan is cheap: {say_time} s")
        print(f"cascade --plan on the 4-version fixture: {say_time} s")
    # a single-version fork: the plan refuses, nothing written
    with tempfile.TemporaryDirectory() as d:
        sv = pathlib.Path(d)
        gs = lambda *a: subprocess.run(["git", "-C", str(sv), *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
        gs("init", "-q", "-b", "neoforge-1.21.1"); gs("config", "user.email", "a@b"); gs("config", "user.name", "a")
        (sv / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        gs("add", "-A"); gs("commit", "-qm", "port")
        refs = gs("for-each-ref")
        rc, out = _quiet(cascade, sv, "port..1.21.4", mode="plan")
        expect(rc == 2 and gs("for-each-ref") == refs and not (sv / "build").exists() and not gs("status", "--porcelain"),
               f"a single-version fork: cascade --plan refuses, nothing written: {out}")


def _quiet(fn, *a, **k):
    import contextlib, io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()


def self_check():
    ok = True
    # no background auto-gc/maintenance in the fixtures: a detached `git gc --auto` after a fixture's commits still writes
    # under .git/objects while its temporary directory is removed (CI: "Directory not empty: .../fork/.git/objects")
    n = int(os.environ.get("GIT_CONFIG_COUNT", "0") or 0)
    for k, v in (("gc.auto", "0"), ("maintenance.auto", "false")):
        os.environ[f"GIT_CONFIG_KEY_{n}"], os.environ[f"GIT_CONFIG_VALUE_{n}"] = k, v
        n += 1
    os.environ["GIT_CONFIG_COUNT"] = str(n)

    def expect(c, msg):
        nonlocal ok
        if not c:
            ok = False
            print("FAIL:", msg)
    # ci: the port branch's workflow arguments remapped for a version branch (pure, no fixture). The --dep-jar-variant
    # follows its --dep-jar to the version's release and coordinates; the port branch's kit pin is not carried over.
    dj = "owner/lib@lib-1.1-fix-mc1.21.1/lib-1.1-fix_mr.jar=com.example:lib:1.1-fix"
    port_args = ["--modid", "examplemod", "--dep-jar", dj,
                 "--dep-jar-variant", "owner/lib@lib-1.1-fix-mc1.21.1/lib-1.1-fix_cf.jar=com.example:lib:1.1-fix",
                 "--gatec", "launch,spawn", "--layer-branch", "neoforge-1.21.x", "--kit-version", "28", "--kit-sha", "a" * 64]
    vp = {"port_jar.com.example:lib": "https://github.com/owner/lib/releases/download/lib-1.1-mc1.21.4/lib-1.1_mr.jar " + "b" * 64,
          "substitute.com.example:lib": "com.example:lib:1.1-mc1.21.4"}
    got = remap_ci_args(port_args, vp, "examplemod")
    expect(got == ["--modid", "examplemod", "--dep-jar", "owner/lib@lib-1.1-mc1.21.4/lib-1.1_mr.jar=com.example:lib:1.1-mc1.21.4",
                   "--dep-jar-variant", "owner/lib@lib-1.1-mc1.21.4/lib-1.1_cf.jar=com.example:lib:1.1-mc1.21.4",
                   "--gatec", "launch,spawn"], f"ci: variant remapped with its --dep-jar, no layer branch, no kit pin: {got}")
    expect(remap_ci_args(port_args, vp, "examplemod", 31)[-2:] == ["--kit-version", "31"], "ci --kit-version N pins kit N")
    expect(variant_asset("lib-1.1-fix_mr.jar", "lib-1.1-fix_cf.jar", "lib-1.1_mr-mc1.21.4.jar") == "lib-1.1_cf-mc1.21.4.jar"
           and variant_asset("lib-2.0.jar", "lib-2.0-fabric.jar", "lib-2.1.jar") is None
           and variant_asset("lib-1.0_m1.jar", "lib-1.0_m2.jar", "lib-1.1_m1.jar") == "lib-1.1_m2.jar"
           and variant_asset("lib-1.0_mr.jar", "lib-1.0_cf.jar", "lib-1.1.jar") is None,
           "variant_asset: the variant's word swapped in the pinned name, wherever it stands; None when it is not there")
    try:
        remap_ci_args(port_args, dict(vp, **{"port_jar.com.example:lib": vp["port_jar.com.example:lib"].replace("lib-1.1_mr.jar", "lib-1.1.jar")}), "x")
        expect(False, "ci: a variant with no matching asset in the re-pinned release is refused")
    except ValueError:
        pass
    # a pin URL as the GitHub API writes it (browser_download_url: `+` as %2B) names the asset by its real name, `+`
    plus = remap_ci_args(["--dep-jar", "owner/lib@lib-1.0-mc1.21.1/lib-1.0+mc1.21.1.jar=com.example:lib:1.0"],
                         {"port_jar.com.example:lib": "https://github.com/owner/lib/releases/download/lib-1.1-mc1.21.4/"
                                                       "lib-1.1%2Bmc1.21.4.jar " + "b" * 64,
                          "substitute.com.example:lib": "com.example:lib:1.1-mc1.21.4"}, "examplemod")
    expect(plus == ["--dep-jar", "owner/lib@lib-1.1-mc1.21.4/lib-1.1+mc1.21.4.jar=com.example:lib:1.1-mc1.21.4"],
           f"ci: a %2B in the pin URL is the asset's `+`, never written into the workflow encoded: {plus}")
    unpinned = remap_ci_args(port_args, {}, "examplemod")
    expect(unpinned[:6] == port_args[:6], f"ci: with no version pin the --dep-jar and its variant stay as they are: {unpinned}")
    # the moves stage (weekly-round dry run, 2026-10-18: it rewrote javadoc package names in a hand-changed file at 26.3):
    # a hand-changed file's comments are left alone, its code (strings included) rewritten; a file the rows alone made is
    # re-made whole, so it stays what the rows make of the port branch's file
    src = ('package p;\n/** See {@link a.b.Old} -- a.b.Old moved. */\nclass X { a.b.Old o; // a.b.Old here\n'
           '  String s = "a.b.Old // not a comment"; char c = \'"\'; String t = """\n  a.b.Old\n  """; /* a.b.Old */ a.b.Old p; }\n')
    # #424 item 6: a class renamed twice (at two versions of the chain, either order in the table) reaches its last
    # name, not the middle one; a class renamed back ends where it started; a chain's middle name in the text moves too.
    # A row follows only a NEWER version's row (a name freed at one version and reused later is not chained), and one
    # version's rows are one pass (a swap stays a swap); a table with no section headers is one pass, as before
    for tbl in ("# ---- 1.21.5\na.B\ta.C\n# ---- 1.21.4\na.A\ta.B\n", "# ---- 1.21.4\na.A\ta.B\n# ---- 1.21.5\na.B\ta.C\n"):
        got = apply_rules("class X { a.A x; a.B y; }\n", rules_of(tbl))
        expect(got == "class X { a.C x; a.C y; }\n", f"a class renamed twice reaches its last name ({tbl!r}): {got!r}")
    got = apply_rules("class X { a.A x; a.B y; }\n", rules_of("# ---- 1.21.5\na.B\ta.A\n# ---- 1.21.4\na.A\ta.B\n"))
    expect(got == "class X { a.A x; a.A y; }\n", f"a class renamed and renamed back: no loop, its own name: {got!r}")
    got = apply_rules("class X { a.W w; a.X x; }\n", rules_of("# ---- 1.21.5\na.W\ta.X\n# ---- 1.21.3\na.X\ta.Y\n"))
    expect(got == "class X { a.X w; a.Y x; }\n", f"a name freed (1.21.3) and reused (1.21.5) is no chain: {got!r}")
    for tbl in ("# ---- 1.21.5\na.A\ta.B\na.B\ta.A\n", "a.A\ta.B\na.B\ta.A\n"):
        got = apply_rules("class X { a.A x; a.B y; }\n", rules_of(tbl))
        expect(got == "class X { a.B x; a.A y; }\n", f"a swap within one version stays a swap ({tbl!r}): {got!r}")
    got = apply_rules("o.f(); a.B b;", rules_of("re:\\bo\\.f\\(\\)\to.f(1)\nmember:f\tg\na.B\ta.C\n"))
    expect(got == "o.g(1); a.C b;", f"a re: row still runs before the member row after it, then the types: {got!r}")
    # #424 item 7: a row in a version's own table and again in a shared table (the library shipped it later) is kept
    # once, not refused by the loader; the same type `from` with another target keeps the first (nearest) row, with a
    # warning; the same member name with another target (maybe another class's method) is refused by the loader
    warned = []
    tbl = ("# ---- 1.21.5\na.Old\ta.New\nmember:f\tg\na.Two\ta.Mine\n# ---- shared 1.21.5\n#!exhaustive\na.Old\ta.New\n"
           "member:f\tg\na.Two\ta.Theirs\n#!strict\n")
    expect(dedupe_table(tbl, warned.append).count("a.Old") == 1 and dedupe_table(tbl, lambda m: None).count("member:f") == 1
           and "a.Theirs" not in dedupe_table(tbl, lambda m: None) and len(warned) == 1 and "a.Two" in warned[0],
           f"dedupe_table: identical rows once, a type conflict warned, the nearer kept: {warned}")
    try:
        got = apply_rules("class X { a.Old o; a.Two t; void m() { o.f(); } }\n", rules_of(tbl))
    except SystemExit as e:
        got = f"refused: {e}"
    expect(got == "class X { a.New o; a.Mine t; void m() { o.g(); } }\n", f"a chain table with a row repeated: applied: {got!r}")
    mtbl = "# ---- 1.21.5\nmember:f\tg\n# ---- shared 1.21.5\nmember:f\th\n"
    try:
        rules_of(mtbl)
        got = "applied"
    except SystemExit as e:
        got = f"refused: {e}"
    expect("member:f" in dedupe_table(mtbl, lambda m: None).split("shared")[1] and got.startswith("refused")
           and "DIFFERENT" in got, f"a member name with two targets is refused, as before: {got}")
    mv = rules_of("a.b.Old\tc.d.Old\n")
    want = ('package p;\n/** See {@link a.b.Old} -- a.b.Old moved. */\nclass X { c.d.Old o; // a.b.Old here\n'
            '  String s = "c.d.Old // not a comment"; char c = \'"\'; String t = """\n  c.d.Old\n  """; /* a.b.Old */ c.d.Old p; }\n')
    expect("".join(x for _c, x in java_segments(src)) == src and apply_rules_code(src, mv) == want
           and apply_rules_code(src.replace("\n", "\r\n"), mv) == want.replace("\n", "\r\n"),
           f"apply_rules_code: comments kept, code and literals rewritten, CRLF kept: {apply_rules_code(src, mv)!r}")
    with tempfile.TemporaryDirectory() as e:
        hand, mech = pathlib.Path(e) / "Hand.java", pathlib.Path(e) / "Mech.java"
        hand.write_text(src, encoding="utf-8"); mech.write_text(src, encoding="utf-8")
        n = apply_moves_to_files([hand, mech], mv, [mech])
        expect(n == 2 and hand.read_text(encoding="utf-8") == want and mech.read_text(encoding="utf-8") == apply_rules(src, mv),
               "apply_moves_to_files: a hand-changed file's comments kept, a mechanical file re-made whole")
    # cascade --untaken-ok: the round's frozen input reaches each version's fork-port.py gates; without it the command
    # is exactly what it was
    calls, real_run = [], subprocess.run
    try:
        subprocess.run = lambda cmd, *a_, **k_: (calls.append(cmd), subprocess.CompletedProcess(cmd, 0))[1]
        run_gates("w", "1.21.3", "ab", say=lambda *_: None)
        run_gates("w", "1.21.3", "ab", say=lambda *_: None, untaken_ok="round/frozen.json")
    finally:
        subprocess.run = real_run
    expect(len(calls) == 2 and "--untaken-ok" not in calls[0] and calls[1][:len(calls[0])] == calls[0]
           and calls[1][len(calls[0]):] == ["--untaken-ok", str(pathlib.Path("round/frozen.json").resolve())],
           f"cascade --untaken-ok is passed to the gates run, and only then: {calls}")
    # @OnlyIn stripped from a CRLF file (a Windows checkout): no stray \r
    crlf = "class Cf {\r\n    @OnlyIn(Dist.CLIENT)\r\n    Thing t;\r\n}\r\n"
    expect(strip_onlyin_text(crlf) == "class Cf {\r\n    Thing t;\r\n}\r\n"
           and strip_onlyin_text(crlf.replace("\r\n", "\n")) == "class Cf {\n    Thing t;\n}\n",
           f"@OnlyIn stripped from a CRLF file keeps it CRLF, line for line: {strip_onlyin_text(crlf)!r}")
    # a mixin config with a byte-order mark (and CRLF) is read, and written back with both
    bom = "\ufeff{\r\n  \"package\": \"p\",\r\n  \"mixins\": [\"A\"]\r\n}\r\n"
    got = json_like(mixin_edit(jload(bom.encode("utf-8")), [("mixins", "B")], []), bom)
    expect(got.startswith("\ufeff{\r\n") and got.endswith("}\r\n") and jload(got)["mixins"] == ["A", "B"],
           f"a BOM'd CRLF mixin config: read, edited, written in its own form: {got!r}")
    # line endings: a CRLF gradle.properties stays CRLF, and rows applied to a CRLF source keep CRLF (the moves stage)
    expect(set_props_text("a=1\r\nminecraft_version=1.21.1\r\n", {"minecraft_version": "1.21.4"})
           == "a=1\r\nminecraft_version=1.21.4\r\n", "set_props_text keeps a CRLF file CRLF")
    with tempfile.TemporaryDirectory() as e:
        f = pathlib.Path(e) / "A.java"
        f.write_bytes(b"import old.Thing;\r\nclass A { Thing t; String s = \"\xe9\"; }\r\n")
        n = apply_rules_to_files([f], rules_of("old.Thing\tnew.Thing\n"))
        expect(n == 1 and f.read_bytes() == b"import new.Thing;\r\nclass A { Thing t; String s = \"\xe9\"; }\r\n",
               f"rows applied as bytes keep CRLF and a non-UTF-8 byte: {f.read_bytes()!r}")
    # --platform (FB_SELF_CHECK_PLATFORM): only what an OS can break by itself -- the line-ending unit cases above and
    # the port-ahead judging below (the case that failed natively on Windows), for a CI leg whose logic the
    # default run already covers on another OS
    platform = "--platform" in sys.argv or bool(os.environ.get("FB_SELF_CHECK_PLATFORM"))
    if not platform:
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            r, g, _run = _migrated_fixture(d)
            # the fixture: the branches a migration from the (removed) layer made, frozen (tools/fixtures/); a legacy
            # layer branch beside them is history and ignored
            expect(all(resolve_branch(r, branch_name(t)) for t in ("1.21.3", "1.21.4", "1.21.5"))
                   and resolve_branch(r, "neoforge-1.21.x") and set(version_branches(r)) == {"1.21.3", "1.21.4", "1.21.5"},
                   "the three version branches exist; the legacy layer branch is not one")
            b4, b5 = resolve_branch(r, "neoforge-1.21.4"), resolve_branch(r, "neoforge-1.21.5")
            expect(git(r, "merge-base", "--is-ancestor", b4, b5).returncode == 0
                   and git(r, "merge-base", "--is-ancestor", resolve_branch(r, "neoforge-1.21.1"), resolve_branch(r, "neoforge-1.21.3")).returncode == 0,
                   "stacked: each branch is made from the one below it, the first from the port branch")
            f5 = ref_files(r, b5)
            expect(not any(p.startswith(".multiversion/") for p in f5) and BRANCH_HOOK_LINE in f5["build.gradle"].decode()
                   and ".multiversion/layer.gradle" not in f5["build.gradle"].decode() and b"minecraft_version=1.21.5" in f5["gradle.properties"],
                   "a version branch carries no .multiversion/, the branch hook instead of the layer's, and its own versions")
            expect(b"keep = 5" in f5["src/main/java/com/example/mod/Over.java"] and b"new.Thing" in f5["src/main/java/com/example/mod/ExampleMod.java"]
                   and b"@OnlyIn" not in f5["src/cf/java/com/example/mod/cf/Cf.java"] and b"Thing t;" in f5["src/cf/java/com/example/mod/cf/Cf.java"] and b'"[1.21.5,1.21.6)"' in f5["src/main/resources/META-INF/neoforge.mods.toml"]
                   and b"BMixin" in f5["src/main/resources/examplemod.mixins.json"] and b"v = 4" in f5["src/main/java/com/example/mod/mv/Helper.java"]
                   and "src/main/resources/assets/examplemod/items/a.json" in f5,
                   "1.21.5's tree: its own overlay, the rows, the cf set's inherited overlay, the toml range, the inherited mixin, the nearest helper, the inherited resource")
            expect(all(p in f5 for p in (".port/1.21.5/GATES.md", ".port/1.21.5/REVIEW.md", ".port/1.21.5/MIGRATED.json",
                                        ".port/1.21.5/INVENTORY-CHECK.json", ".port/1.21.5/TEST-ITEMS.md", ".port/1.21.4/GATES.md")),
                   "records under .port/<version>/ (the lower versions' as carried copies)")
            with tempfile.TemporaryDirectory() as e:
                items = review_items(r, export(r, b5, pathlib.Path(e) / "t"), "1.21.5", b5, False)
            expect(("changed", "src/main/java/com/example/mod/Over.java") in items
                   and not any("OnlyHere" in f or "Cf.java" in f for _k, f in items),
                   f"1.21.5's review rows: its own overlay of an authors' file; not an overlay-only class, not the parent's file "
                   f"with @OnlyIn stripped: {items} "
                   + " / ".join(explain_changed(r, "1.21.5", b5, f) for k, f in items if k == "changed" and "Cf.java" in f))
            # the digest mapping is what keeps a moved target done: without it, its layer-commit records do not count
            with tempfile.TemporaryDirectory() as e:
                root = export(r, b5, pathlib.Path(e) / "t")
                (root / REC / "1.21.5/MIGRATED.json").unlink()
                why = target_done(r, "1.21.5", root=root, ref=b5)
                expect(any("GATES.md names" in w and "MIGRATED.json does not map it" in w for w in why)
                       and any(w.startswith("REVIEW.md names") for w in why),
                       f"control: without MIGRATED.json the layer commits in GATES.md/REVIEW.md do not count: {why}")
            # a change after the migration makes the gates and the review stale; a mechanical file edited becomes a review row
            g("checkout", "-q", "neoforge-1.21.4")
            expect(checkout_version(r) == "1.21.4" and target_done(r, "1.21.4") == [], "checked out: done in place")
            # a mode change alone (an executable bit) stales the migrated records too
            if os.name != "nt":
                pm = r / "src/main/java/com/example/mod/Plain.java"
                pm.chmod(0o755)
                why = target_done(r, "1.21.4")
                expect(any(w.startswith("GATES.md") and "no longer equals" in w for w in why),
                       f"a file made executable: the migrated Gate C record no longer matches: {why}")
                pm.chmod(0o644)
            # the library rule: a library version is done only once a dependent passed Gate C against its jar
            bp = r / REC / "1.21.4" / BRANCH_PROPS
            bp.write_text(read_file(bp) + "library=true\n", encoding="utf-8")
            why = target_done(r, "1.21.4")
            expect(len(why) == 1 and why[0].startswith(LIBRARY_PENDING), f"library=true and no dependent recorded: not done: {why}")
            (r / REC / "1.21.4" / "DEPENDENTS.json").write_text(json.dumps([{"dependent": "owner/dep", "gate_c": "PASS",
                                                                             "library_commit": g("rev-parse", "HEAD")}]), encoding="utf-8")
            expect(target_done(r, "1.21.4") == [], "a dependent recorded green against this jar's commit: done")
            (r / REC / "1.21.4" / "DEPENDENTS.json").write_text(json.dumps([{"dependent": "owner/dep", "gate_c": "PASS",
                                                                             "library_commit": "0" * 40}]), encoding="utf-8")
            expect(target_done(r, "1.21.4")[:1] and target_done(r, "1.21.4")[0].startswith(LIBRARY_PENDING),
                   "control: a dependent recorded against another commit does not count")
            # a record made at tag X while the library branch moved on: it counts for X's commit and jar only; the done
            # check names both, rather than passing or reading as "no dependent" (gap 8 after #147)
            rec_c = g("rev-parse", "HEAD")
            (r / REC / "1.21.4" / "DEPENDENTS.json").write_text(json.dumps([{"dependent": "owner/dep", "gate_c": "PASS",
                                                                             "library_tag": "examplelib-1.0-mc1.21.4",
                                                                             "library_commit": rec_c}]), encoding="utf-8")
            g("add", "-A"); g("commit", "-qm", "record at the tag")
            expect(target_done(r, "1.21.4") == [], "the branch moved only by the record itself: the same jar, it counts")
            (r / "src/main/java/com/example/mod/Plain.java").write_text("package com.example.mod;\npublic class Plain { int v = 2; }\n",
                                                                       encoding="utf-8")
            g("add", "-A"); g("commit", "-qm", "the library moved on")
            head_ = g("rev-parse", "HEAD")
            lib_ = [w for w in target_done(r, "1.21.4") if w.startswith("library")]
            expect(len(lib_) == 1 and f"record is for examplelib-1.0-mc1.21.4 ({rec_c[:12]})" in lib_[0]
                   and f"the branch is at {head_[:12]}" in lib_[0],
                   f"a record for an older tag: the done check names the tag and where the branch is: {lib_}")
            g("reset", "-q", "--hard", "HEAD~2")
            g("checkout", "-q", "--", "."); (r / REC / "1.21.4" / "DEPENDENTS.json").unlink(missing_ok=True)
            (r / "src/main/java/com/example/mod/ExampleMod.java").write_text("package com.example.mod;\nclass ExampleMod { int edited; }\n",
                                                                           encoding="utf-8")
            why = target_done(r, "1.21.4")
            expect(any(w.startswith("GATES.md") and ("changed since" in w or "no longer equals" in w) for w in why)
                   and "no verdict: changed src/main/java/com/example/mod/ExampleMod.java" in why,
                   f"an edited file: Gate C stale, and the file (no longer the rows' alone) needs a review row: {why}")
            # a file the parent has and this version deletes is a review row; one drops.txt or a mixin_remove key accounts
            # for needs none (the migrated 1.21.4 lacks AMixin by its mixin_remove key and is done, above)
            (r / "src/main/resources/data/examplemod/recipe/r.json").unlink()
            why = target_done(r, "1.21.4")
            expect("no verdict: deleted src/main/resources/data/examplemod/recipe/r.json" in why
                   and not any("AMixin" in w for w in why), f"a deleted recipe needs a review row; AMixin (mixin_remove) none: {why}")
            g("checkout", "-q", "--", "."); g("checkout", "-q", "neoforge-1.21.x")
            # cascade: the authors' change arrives on the port branch; each version's mechanical files are re-made from it
            # through that version's rows (a conflict git alone would have on the renamed line resolved), a new file too
            g("checkout", "-q", "neoforge-1.21.1")
            (r / "src/main/java/com/example/mod/ExampleMod.java").write_text(
                "package com.example.mod;\nimport old.Thing;\npublic class ExampleMod { Thing t; Thing u; void a() { x.oldCall(); } }\n",
                encoding="utf-8")
            (r / "src/main/java/com/example/mod/NewOne.java").write_text("package com.example.mod;\nimport old.Thing;\nclass NewOne { Thing t; }\n",
                                                                        encoding="utf-8")
            amixin = "src/main/java/com/example/mod/mixin/AMixin.java"
            (r / amixin).write_text((r / amixin).read_text(encoding="utf-8").replace("void h() {}", "void h() { fixed(); }"), encoding="utf-8")
            ledgers = (".port/KNOWN-ISSUES.json", ".port/examplemod/KNOWN-ISSUES.json")    # the head branch's ledgers
            for lf in ledgers + HEAD_ONLY:          # and the weekly plan's workflow and config, head-only too
                (r / lf).parent.mkdir(parents=True, exist_ok=True)
                (r / lf).write_text('{"issues": [], "schema": 1}\n', encoding="utf-8")
            g("add", "-A"); g("commit", "-qm", "authors: a field and a class")
            g("checkout", "-q", "neoforge-1.21.x")
            rc, out = _quiet(cascade, r, "neoforge-1.21.1..1.21.5", "none")
            e5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
            expect(rc == 0 and out.count("| merged |") == 3
                   and e5["src/main/java/com/example/mod/ExampleMod.java"] == b"package com.example.mod;\nimport new.Thing;\npublic class ExampleMod { Thing t; Thing u; void a() { x.newCall(); } }\n"
                   and b"import new.Thing;" in e5["src/main/java/com/example/mod/NewOne.java"] and b"keep = 5" in e5["src/main/java/com/example/mod/Over.java"],
                   f"cascade port..1.21.5: the authors' change reaches every version through its rows, overlays kept: {out[-500:]}")
            expect(not any(lf in ref_files(r, resolve_branch(r, branch_name(t))) for lf in ledgers + HEAD_ONLY
                           for t in ("1.21.3", "1.21.4", "1.21.5")),
                   "the cascade never carries the known-issues ledger (.port/KNOWN-ISSUES.json, .port/<mod>/) or the weekly "
                   "plan's files to a version branch")
            expect(b"fixed();" in e5[amixin] and amixin not in ref_files(r, resolve_branch(r, "neoforge-1.21.4"), "src"),
                   "the authors' fix to a class 1.21.4 takes off (mixin_remove_only) still reaches 1.21.5, which has it")
            why = target_done(r, "1.21.5")
            expect(any(w.startswith("GATES.md") for w in why) and not any(w.startswith("no verdict") for w in why),
                   f"after the merge the gates are stale, and no rows-only file needs a review row: {why}")
            # a fix made at the lowest version reaches the higher ones by merge
            w3, _why = worktree_for(r, "1.21.3")
            (w3 / "src/main/java/com/example/mod/Plain.java").write_text("package com.example.mod;\npublic class Plain { int v = 2; }\n",
                                                                         encoding="utf-8")
            git(w3, "commit", "-qam", "fix at 1.21.3", check=True)
            rc, out = _quiet(cascade, r, "1.21.3..1.21.5", "none")
            expect(rc == 0 and all(b"v = 2" in ref_files(r, resolve_branch(r, branch_name(t)), "src")["src/main/java/com/example/mod/Plain.java"]
                                   for t in ("1.21.4", "1.21.5")), f"cascade 1.21.3..1.21.5 carries a fix up: {out[-400:]}")
            why = target_done(r, "1.21.4")
            expect("no verdict: changed src/main/java/com/example/mod/Plain.java" not in why,
                   f"the fix is 1.21.3's change: on 1.21.4 the file equals its parent's, so no row there: {why}")
            why3 = target_done(r, "1.21.3")
            expect("no verdict: changed src/main/java/com/example/mod/Plain.java" in why3, f"... and a row on 1.21.3, where it was made: {why3}")
            # ... but where 1.21.5 changed that class by hand, the authors' change cannot arrive through 1.21.4: the merge is
            # committed with 1.21.5's file as it was, the authors' diff recorded open in REMERGE.json and printed, and a stop
            w5, _why = worktree_for(r, "1.21.5")
            pre_edit5 = resolve_branch(r, "neoforge-1.21.5")
            (w5 / amixin).write_text((w5 / amixin).read_text(encoding="utf-8").replace("fixed();", "fixed(); mine();"), encoding="utf-8")
            git(w5, "commit", "-qam", "1.21.5's own AMixin edit", check=True)
            g("checkout", "-q", "neoforge-1.21.1")
            (r / amixin).write_text((r / amixin).read_text(encoding="utf-8").replace("fixed();", "fixed(); again();"), encoding="utf-8")
            g("commit", "-qam", "authors: AMixin again")
            g("checkout", "-q", "neoforge-1.21.x")
            before5 = resolve_branch(r, "neoforge-1.21.5")
            rc, out = _quiet(cascade, r, "port..1.21.5", "none")
            f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
            rm5 = jload(f5.get(".port/1.21.5/REMERGE.json", b"{}")).get("conflicts", [])
            expect(rc == 1 and "STOPPED at 1.21.5" in out and amixin in out and "+" in out and "again();" in out
                   and resolve_branch(r, "neoforge-1.21.5") != before5 and b"mine();" in f5[amixin] and b"again();" not in f5[amixin]
                   and [c["overlay"] for c in rm5] == [amixin] and "again();" in rm5[0].get("diff", ""),
                   f"the authors' change to a class the parent does not carry and 1.21.5 changed by hand: merged without it, "
                   f"recorded open in REMERGE.json with the diff, printed, a stop: {out[-700:]}")
            why = target_done(r, "1.21.5")
            expect(any("did not merge into " + amixin in w for w in why), f"... and 1.21.5 is not done while it is open: {why}")
            rc, out = _quiet(cascade, r, "port..1.21.5", "none")
            expect(rc == 0 and "| 1.21.5 | up to date" in out and any("did not merge into " + amixin in w for w in target_done(r, "1.21.5")),
                   f"a later cascade has nothing more to merge, and the entry stays open (the change is not lost): {out[-300:]}")
            # the person applies it through 1.21.5's rows, removes the entry, commits: the cascade goes on, nothing open
            (w5 / amixin).write_text((w5 / amixin).read_text(encoding="utf-8").replace("fixed(); mine();", "fixed(); again(); mine();"),
                                     encoding="utf-8")
            (w5 / ".port/1.21.5/REMERGE.json").write_text(json.dumps({"conflicts": []}) + "\n", encoding="utf-8")
            git(w5, "commit", "-qam", "1.21.5: the authors' AMixin change applied by hand", check=True)
            why = target_done(r, "1.21.5")
            rc, out = _quiet(cascade, r, "1.21.4..1.21.5", "none")
            expect(not any("did not merge into" in w for w in why) and rc == 0 and "| 1.21.5 | up to date" in out,
                   f"applied and the entry removed: nothing open, the cascade resumes: {why} {out[-200:]}")
            git(w5, "reset", "-q", "--hard", pre_edit5)
            before5 = resolve_branch(r, "neoforge-1.21.5")
            # a conflict in a file a person changed stops the cascade there, the merge undone
            g("checkout", "-q", "neoforge-1.21.1")
            (r / "src/main/java/com/example/mod/Over.java").write_text("package com.example.mod;\nimport old.Thing;\npublic class Over { Thing t; int keep = 9; }\n",
                                                                       encoding="utf-8")
            g("commit", "-qam", "authors: Over changed")
            g("checkout", "-q", "neoforge-1.21.x")
            before = resolve_branch(r, "neoforge-1.21.3")
            rc, out = _quiet(cascade, r, "port..1.21.5", "none")
            expect(rc == 1 and "STOPPED at 1.21.3" in out and "src/main/java/com/example/mod/Over.java" in out
                   and resolve_branch(r, "neoforge-1.21.3") == before and not git(w3, "status", "--porcelain").stdout.strip(),
                   f"a conflict on a version's own change stops the cascade, nothing committed, the worktree clean: {out[-500:]}")
            rc, out = _quiet(cascade, r, "1.21.4..1.21.5", "none", dry_run=True)
            expect(rc == 0 and "| 1.21.5 | would merge neoforge-1.21.4" in out and resolve_branch(r, "neoforge-1.21.5") == before5,
                   f"cascade --dry-run (1.21.5 still lacks what stopped it): rc {rc}: {out[-300:]!r}")
            for t in ("1.21.3", "1.21.4", "1.21.5"):
                git(r, "worktree", "remove", "--force", str(r / "build/fork-branches" / t))
            # a new version branch: refused over an undone parent (nothing written), made with the escape (recorded)
            refs = g("for-each-ref")
            rc, out = _quiet(add_target, r, "1.21.8")
            expect(rc == UNDONE_EXIT and "REFUSED 1.21.8" in out and g("for-each-ref") == refs,
                   f"add-target over an undone parent: exit 18, nothing written: {out[-300:]}")
            rc, out = _quiet(add_target, r, "1.21.8", allow_undone_parent=True)
            f8 = ref_files(r, resolve_branch(r, "neoforge-1.21.8")) if rc == 0 else {}
            p8 = parse_props(f8.get(".port/1.21.8/branch.properties", b"").decode())
            expect(rc == 0 and p8.get("parent") == "neoforge-1.21.5" and p8.get("prop.neo_version") == "21.8.54"
                   and p8.get("strip_onlyin") == "true" and p8.get("allowed_undone_parent", "").startswith("1.21.5 ")
                   and b"minecraft_version=1.21.8" in f8["gradle.properties"] and b'"[1.21.8,1.21.9)"' in f8["src/main/resources/META-INF/neoforge.mods.toml"]
                   and b"# ---- shared 1.21.8" in f8[".port/1.21.8/shared-renames.tsv"] and b"keep = 5" in f8["src/main/java/com/example/mod/Over.java"],
                   f"add-target 1.21.8 from 1.21.5: versions, ranges, the shared 1.21.8 table, the parent's own changes kept: {out[-300:]}")
            # an ISO-8859-1 gradle.properties (a Latin-1 comment byte) on the port branch: add-target keeps the byte
            lw = r / "build/latin"
            git(r, "worktree", "add", "-q", "-b", "latin-port", str(lw), "neoforge-1.21.1", check=True)
            gprops = lw / "gradle.properties"
            gprops.write_bytes(b"# caf\xe9\n" + gprops.read_bytes())
            git(lw, "commit", "-qam", "latin-1 comment", check=True)
            try:
                rc, out = _quiet(add_target, r, "1.21.10", parent="port", port_branch="latin-port", allow_undone_parent=True)
            except UnicodeError as ex:
                rc, out = 99, repr(ex)
            fl = ref_files(r, resolve_branch(r, "neoforge-1.21.10")) if rc == 0 else {}
            expect(rc == 0 and fl.get("gradle.properties", b"").startswith(b"# caf\xe9\n")
                   and b"minecraft_version=1.21.10" in fl.get("gradle.properties", b""),
                   f"add-target over an ISO-8859-1 gradle.properties: the byte kept, the versions written: rc {rc}: {out[-300:]}")
            expect(all(lf in ref_files(r, "latin-port") for lf in ledgers + HEAD_ONLY)
                   and not any(lf in fl for lf in ledgers + HEAD_ONLY),
                   "add-target from a head that has the ledger and the weekly plan's files: the new branch carries neither")
            expect(all(head_only(x) for x in (".port/KNOWN-ISSUES.json", ".port/examplemod/KNOWN-ISSUES.json") + HEAD_ONLY)
                   and not any(head_only(x) for x in (".port/1.21.4/branch.properties", ".github/workflows/port-ci.yml",
                                                     "src/main/resources/KNOWN-ISSUES.json")),
                   "head_only: the ledgers and the weekly plan's files, nothing else (the carried records use it too)")
            git(r, "worktree", "remove", "--force", str(lw))
            g("branch", "-D", "latin-port", "neoforge-1.21.10")
            # a port branch that builds a later line than the table's base (here 1.21.8): a jump from it applies only
            # the libraries above that line -- the lower ones' rows would rewrite code that is already right
            lw = r / "build/late"
            git(r, "worktree", "add", "-q", "-b", "late-port", str(lw), "neoforge-1.21.1", check=True)
            gprops = lw / "gradle.properties"
            gprops.write_text(re.sub(r"(?m)^minecraft_version=.*$", "minecraft_version=1.21.8", gprops.read_text(encoding="utf-8")),
                           encoding="utf-8")
            git(lw, "commit", "-qam", "the port branch builds 1.21.8", check=True)
            rc, out = _quiet(add_target, r, "1.21.10", parent="port", port_branch="late-port")
            fl = ref_files(r, resolve_branch(r, "neoforge-1.21.10")) if rc == 0 else {}
            sh = fl.get(".port/1.21.10/shared-renames.tsv", b"")
            expect(rc == 0 and b"# ---- shared 1.21.10" in sh
                   and not any(f"# ---- shared {v}".encode() in sh for v in ("1.21.3", "1.21.4", "1.21.5", "1.21.8")),
                   f"add-target from a 1.21.8 port branch: only the 1.21.10 library, none below the port branch's line: rc {rc}: {out[-300:]}")
            # #262: its branch.properties says what the port branch builds (base_minecraft_version=1.21.8, which the
            # cascade's helper span reads) and keeps Port CI's harness (harness_base=1.21.1, the table's base)
            bp = parse_props(fl.get(".port/1.21.10/branch.properties", b"").decode("utf-8", "surrogateescape"))
            expect(bp.get("base_minecraft_version") == "1.21.8" and bp.get("harness_base") == "1.21.1",
                   f"add-target from a 1.21.8 port branch: base_minecraft_version=1.21.8 and harness_base=1.21.1: {bp}")
            span = helper_span(bp, "1.21.10")
            expect(span and all(mc_key("1.21.8") < mc_key(v) <= mc_key("1.21.10") for v in span)
                   and helper_span({"base_minecraft_version": "1.21.1"}, "1.21.10")[:1] != span[:1],
                   f"the cascade's helper span from a 1.21.8 port branch: above 1.21.8 only: {span}")
            expect(base_keys(bp, "1.21.1", "1.21.10", "1.21.11") == ["base_minecraft_version=1.21.8", "harness_base=1.21.1"]
                   and base_keys({}, "1.21.1", "1.21.1", "1.21.4") == ["base_minecraft_version=1.21.1"],
                   "a child version branch inherits both keys; a 1.21.1 port branch writes only base_minecraft_version, as before")
            git(r, "worktree", "remove", "--force", str(lw))
            g("branch", "-D", "late-port", "neoforge-1.21.10")
            # a port branch nobody names and that does not exist: a clear refusal, not a crash
            rc, out = _quiet(add_target, r, "1.21.10", port_branch="no-such-port", allow_undone_parent=True)
            expect(rc == 2 and "no port branch no-such-port" in out and not resolve_branch(r, "neoforge-1.21.10"),
                   f"add-target with an unresolvable port branch: exit 2, named, nothing made: rc {rc}: {out[-300:]}")
            # sync-shared: the shared library moved (a row and a helper): 1.21.3 takes both, its rows-only files re-made
            with tempfile.TemporaryDirectory() as e:
                lib = pathlib.Path(e)
                (lib / "1.21.3/java").mkdir(parents=True)
                (lib / "1.21.3/renames.tsv").write_text("#!exhaustive\nold.Shared\tnewer.Shared\n#!strict\n", encoding="utf-8")
                (lib / "1.21.3/java/Helper.java").write_text("package @MVPKG@;\npublic class Helper { int v = 33; }\n", encoding="utf-8")
                saved = os.environ.get("MMVU_SHARED_DIR")
                # the library's history unknown (no git): a section that differs from the library's text cannot be told
                # from a hand edit, so it is kept and named to reconcile -- never rewritten on a guess
                os.environ["MMVU_SHARED_DIR"] = str(lib)
                _TEMPLATE_HISTORY.clear()
                pre3u = resolve_branch(r, "neoforge-1.21.3")
                try:
                    rcu, outu = _quiet(sync_shared, r, ["1.21.3"])
                finally:
                    os.environ.pop("MMVU_SHARED_DIR") if saved is None else os.environ.__setitem__("MMVU_SHARED_DIR", saved)
                f3u = ref_files(r, resolve_branch(r, "neoforge-1.21.3"))
                expect(rcu == 0 and b"newer.Shared" not in f3u[".port/1.21.3/shared-renames.tsv"]
                       and "section `shared 1.21.3`, the library's history unknown" in outu and "left alone" in outu,
                       f"sync-shared with the library's history unknown: the differing section kept and said: {outu[-500:]}")
                git(worktree_for(r, "1.21.3")[0], "reset", "-q", "--hard", pre3u)
                # the library in git from here on: its old table text (what the fork's section holds) is in its history
                old_sec = shared_sections(ref_files(r, pre3u)[".port/1.21.3/shared-renames.tsv"].decode())["shared 1.21.3"]
                new_tsv = (lib / "1.21.3/renames.tsv").read_text(encoding="utf-8")
                (lib / "1.21.3/renames.tsv").write_text(old_sec.split("\n", 1)[1], encoding="utf-8")
                gl = lambda *a_: git(lib, *a_, check=True)
                ident = ("-c", "user.name=t", "-c", "user.email=t@example.com")
                gl("init", "-q"); gl("add", "-A"); gl(*ident, "commit", "-qm", "library: the old table")
                (lib / "1.21.3/renames.tsv").write_text(new_tsv, encoding="utf-8")
                gl("add", "-A"); gl(*ident, "commit", "-qm", "library: a new row")
                os.environ["MMVU_SHARED_DIR"] = str(lib)
                _TEMPLATE_HISTORY.clear()
                try:
                    rc, out = _quiet(sync_shared, r, ["1.21.3"])
                finally:
                    os.environ.pop("MMVU_SHARED_DIR") if saved is None else os.environ.__setitem__("MMVU_SHARED_DIR", saved)
                f3 = ref_files(r, resolve_branch(r, "neoforge-1.21.3"))
                expect(rc == 0 and b"newer.Shared" in f3["src/main/java/com/example/mod/UsesHelper.java"]
                       and b"v = 33" in f3["src/main/java/com/example/mod/mv/Helper.java"]
                       and b"newer.Shared" in f3[".port/1.21.3/shared-renames.tsv"]
                       and helper_map(f3[".port/1.21.3/shared-helpers.txt"].decode()).get("src/main/java/com/example/mod/mv/Helper.java")
                       == hash_blobs({"x": f3["src/main/java/com/example/mod/mv/Helper.java"]})["x"],
                       f"sync-shared 1.21.3: the new row re-makes the rows-only file, the installed helper follows the library: {out[-400:]}")
                why = target_done(r, "1.21.3")
                expect(any(w.startswith("REVIEW.md") and ("changed since" in w or "reviewed input" in w or "no longer equals" in w) for w in why),
                       f"the synced tables are reviewed inputs: the review goes stale: {why}")
                expect("WARNING: 1.21.4, 1.21.5" in out and " not synced" in out, f"a partial sync-shared names the versions above it: {out[-400:]}")
                # a version with helpers and no table (1.21.4) is synced too; an edited helper is named, never overwritten
                (lib / "1.21.4/java").mkdir(parents=True)
                (lib / "1.21.4/java/Helper.java").write_text("package @MVPKG@;\npublic class Helper { int v = 44; }\n", encoding="utf-8")
                w5s, _w = worktree_for(r, "1.21.5")
                pre5s = resolve_branch(r, "neoforge-1.21.5")
                hp = w5s / "src/main/java/com/example/mod/mv/Helper.java"
                hp.write_text(hp.read_text(encoding="utf-8").replace("int v", "int edited, v"), encoding="utf-8")
                git(w5s, "commit", "-qam", "1.21.5 edits its helper", check=True)
                os.environ["MMVU_SHARED_DIR"] = str(lib)
                try:
                    rc, out = _quiet(sync_shared, r)
                finally:
                    os.environ.pop("MMVU_SHARED_DIR") if saved is None else os.environ.__setitem__("MMVU_SHARED_DIR", saved)
                f4 = ref_files(r, resolve_branch(r, "neoforge-1.21.4"))
                f5s = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
                expect(rc == 0 and "WARNING" not in out and b"v = 44" in f4["src/main/java/com/example/mod/mv/Helper.java"]
                       and b"int edited, v = 4;" in f5s["src/main/java/com/example/mod/mv/Helper.java"]
                       and "sync-shared 1.21.5: src/main/java/com/example/mod/mv/Helper.java was edited since it was installed" in out,
                       f"sync-shared (every version): 1.21.4's helper-only library synced, 1.21.5's edited helper named and kept: {out[-600:]}")
                git(w5s, "reset", "-q", "--hard", pre5s)

                def env_lib(fn, *a_, **k_):
                    os.environ["MMVU_SHARED_DIR"] = str(lib)
                    _TEMPLATE_HISTORY.clear()
                    try:
                        return _quiet(fn, *a_, **k_)
                    finally:
                        os.environ.pop("MMVU_SHARED_DIR") if saved is None else os.environ.__setitem__("MMVU_SHARED_DIR", saved)
                hrel = "src/main/java/com/example/mod/mv/Helper.java"
                # a synced version is current for --check (no sync work); the cascade from a synced version below keeps
                # each side's installed library copy (never a 3-way merge of two versions' copies: a conflict or a hybrid)
                refs0 = g("for-each-ref")
                rc, out = env_lib(sync_shared, r, ["1.21.4"], check=True)
                expect(rc == 0 and "sync-shared --check 1.21.4: current" in out and g("for-each-ref") == refs0,
                       f"sync-shared --check on a synced version: current, exit 0, no ref moved: {out[-300:]}")
                w4c, _w = worktree_for(r, "1.21.4")
                pre4c = resolve_branch(r, "neoforge-1.21.4")
                rc, out = env_lib(cascade, r, "1.21.3..1.21.4", "none")
                f4c = ref_files(r, resolve_branch(r, "neoforge-1.21.4"))
                expect(rc == 0 and b"v = 44" in f4c[hrel] and resolve_branch(r, "neoforge-1.21.4") != pre4c
                       and "kept as 1.21.4's library copy" in out,
                       f"cascade from a synced 1.21.3 (v=33) into a synced 1.21.4 (v=44): 1.21.4 keeps its own copy: {out[-500:]}")
                git(w4c, "reset", "-q", "--hard", pre4c)
                # the library in git (its history tells an edit from an old copy): a table section edited by hand and a
                # copy edited after the library moved are named to reconcile, never overwritten; an unlisted stand-in of an
                # old library text follows the library; the fork's own copy and a duplicated row are adopt candidates; a
                # file marked MV-AHEAD-OF-TEMPLATE is a harvest candidate
                gl("add", "-A"); gl(*ident, "commit", "-qm", "library")
                w3c, _w = worktree_for(r, "1.21.3")
                pre3c = resolve_branch(r, "neoforge-1.21.3")
                sp3 = w3c / ".port/1.21.3/shared-renames.tsv"
                sp3.write_text(sp3.read_text(encoding="utf-8").replace("#!strict", "fork.Own\tfork.Mine\n#!strict"), encoding="utf-8")
                lst = w3c / ".port/1.21.3/shared-helpers.txt"
                lst.write_text("".join(ln + "\n" for ln in lst.read_text(encoding="utf-8").splitlines() if hrel not in ln), encoding="utf-8")
                (w3c / hrel).write_text("// MV-STAND-IN: the layer's copy, unchanged\n" + (w3c / hrel).read_text(encoding="utf-8"), encoding="utf-8")
                orel = "src/main/java/com/example/mod/mv/Other.java"
                (w3c / orel).write_text("// MV-AHEAD-OF-TEMPLATE: does more than the library's\npackage com.example.mod.mv;\n"
                                        "public class Other { int better; }\n", encoding="utf-8")
                rn3 = w3c / ".port/1.21.3/renames.tsv"
                rn3.write_text(rn3.read_text(encoding="utf-8") + "old.Shared\tnewer.Shared\n", encoding="utf-8")
                git(w3c, "add", "-A"); git(w3c, "commit", "-qm", "1.21.3: hand edits", check=True)
                edited3 = resolve_branch(r, "neoforge-1.21.3")
                (lib / "1.21.3/java/Other.java").write_text("package @MVPKG@;\npublic class Other { }\n", encoding="utf-8")
                (lib / "1.21.3/java/Helper.java").write_text("package @MVPKG@;\npublic class Helper { int v = 35; }\n", encoding="utf-8")
                (lib / "1.21.3/renames.tsv").write_text("#!exhaustive\nold.Shared\tnewer.Shared\nx.Y\tz.Y\n#!strict\n", encoding="utf-8")
                gl("add", "-A"); gl(*ident, "commit", "-qm", "library moved")
                refs0 = g("for-each-ref")
                jf = pathlib.Path(e) / "status.json"
                rc, out = env_lib(sync_shared, r, ["1.21.3"], check=True, json_out=str(jf))
                st3 = json.loads(jf.read_text(encoding="utf-8")).get("1.21.3", {})
                expect(rc == 1 and g("for-each-ref") == refs0 and resolve_branch(r, "neoforge-1.21.3") == edited3
                       and "EDITED .port/1.21.3/shared-renames.tsv (section `shared 1.21.3`" in out
                       and st3.get("reconcile") == [".port/1.21.3/shared-renames.tsv"] and hrel in st3.get("changes", [])
                       and f"adopt: {orel} is the fork's own copy of the shared helper Other (library 1.21.3)" in out
                       and "marked ahead of the library" in out and "duplicates a row of the shared tables" in out
                       and f"ahead of the library (harvest): {orel}:1: does more than the library's" in out
                       and [a["kind"] for a in st3.get("adopt", [])] == ["helper", "row"],
                       f"sync-shared --check: read-only (no ref moved, exit 1), the edited section to reconcile, the stand-in "
                       f"to update, the adopt and harvest candidates: {out[-900:]}")
                rc, out = env_lib(sync_shared, r, ["1.21.3"])
                f3s = ref_files(r, resolve_branch(r, "neoforge-1.21.3"))
                expect(rc == 0 and b"v = 35" in f3s[hrel] and b"MV-STAND-IN" not in f3s[hrel]
                       and helper_map(f3s[".port/1.21.3/shared-helpers.txt"].decode()).get(hrel) == hash_blobs({"x": f3s[hrel]})["x"]
                       and b"fork.Own" in f3s[".port/1.21.3/shared-renames.tsv"] and b"z.Y" not in f3s[".port/1.21.3/shared-renames.tsv"]
                       and f3s[orel] == (w3c / orel).read_bytes() and "was edited by hand: left alone" in out,
                       f"sync-shared: the stand-in follows the library and is listed; the edited section and the fork's own "
                       f"class are left as they were: {out[-500:]}")
                # the library harvests the marked copy (equal now apart from its marker line): adoptable as it is, no
                # longer ahead, and no "harvest it first"
                (lib / "1.21.3/java/Other.java").write_text("package @MVPKG@;\npublic class Other { int better; }\n", encoding="utf-8")
                gl("add", "-A"); gl(*ident, "commit", "-qm", "library: harvested Other")
                rc, out = env_lib(sync_shared, r, ["1.21.3"], check=True, json_out=str(jf))
                st3 = json.loads(jf.read_text(encoding="utf-8")).get("1.21.3", {})
                oa = [a for a in st3.get("adopt", []) if a.get("path") == orel]
                expect(oa and oa[0]["marked_same"] and not oa[0]["same"] and not oa[0]["ahead"]
                       and not any(a["path"] == orel for a in st3.get("ahead", []))
                       and [a["path"] for a in st3.get("harvested", [])] == [orel]
                       and "byte-identical apart from its marker lines" in out and "harvest it first" not in out
                       and "ahead of the library (harvest)" not in out,
                       f"sync-shared --check: a marked copy the library now carries is adoptable, not ahead: {out[-600:]}")
                (lib / "1.21.3/java/Other.java").write_text("package @MVPKG@;\npublic class Other { }\n", encoding="utf-8")
                gl("add", "-A"); gl(*ident, "commit", "-qm", "library: Other back")
                git(w3c, "reset", "-q", "--hard", pre3c)
                # a LISTED helper reverted on purpose to an older library text (no longer its listing) stays edited --
                # the history match is for unlisted copies only
                (lib / "1.21.4/java/Helper.java").write_text("package @MVPKG@;\npublic class Helper { int v = 45; }\n", encoding="utf-8")
                gl("add", "-A"); gl(*ident, "commit", "-qm", "library: 1.21.4 helper moved")
                w4r, _w = worktree_for(r, "1.21.4")
                pre4r = resolve_branch(r, "neoforge-1.21.4")
                v45 = b"package com.example.mod.mv;\npublic class Helper { int v = 45; }\n"
                (w4r / hrel).write_bytes(v45)
                l4 = w4r / ".port/1.21.4/shared-helpers.txt"
                l4.write_text("".join((f"{hrel} {hash_blobs({'x': v45})['x']}" if ln.startswith(hrel + " ") else ln) + "\n"
                                      for ln in l4.read_text(encoding="utf-8").splitlines()), encoding="utf-8")
                git(w4r, "commit", "-qam", "1.21.4: helper at the library's copy", check=True)
                (w4r / hrel).write_bytes(v45.replace(b"45", b"44"))
                git(w4r, "commit", "-qam", "1.21.4: helper reverted to the older library text", check=True)
                rc, out = env_lib(sync_shared, r, ["1.21.4"], check=True)
                wc = [ln for ln in out.splitlines() if "would change" in ln]
                expect(f"EDITED {hrel} (helper, edited by hand)" in out and not any(hrel in ln for ln in wc),
                       f"a listed helper reverted to an older library text: edited, never overwritten: {out[-500:]}")
                rc, out = env_lib(sync_shared, r, ["1.21.4"])
                expect(rc == 0 and ref_files(r, resolve_branch(r, "neoforge-1.21.4"))[hrel] == v45.replace(b"45", b"44"),
                       f"... and sync-shared leaves it as the fork put it: {out[-300:]}")
                git(w4r, "reset", "-q", "--hard", pre4r)
                # a shallow clone of the library that cannot be deepened (the round clones with --depth 1): its history is
                # unknown, so nothing is called edited (a section the library once shipped is never a reconcile job)
                shc = lib / "shallow"
                git(lib, "clone", "-q", "--depth", "1", lib.as_uri(), str(shc), check=True)
                git(shc, "remote", "set-url", "origin", str(lib / "gone"))
                os.environ["MMVU_SHARED_DIR"] = str(shc)
                _TEMPLATE_HISTORY.clear()
                try:
                    expect(template_history("1.21.3/renames.tsv") == set()
                           and section_edited("1.21.3", "# ---- shared 1.21.3\nan.Old\tan.Older\n", lambda x: x) is None,
                           "a shallow library clone that cannot be deepened: no history, an edit cannot be told (kept)")
                finally:
                    os.environ.pop("MMVU_SHARED_DIR") if saved is None else os.environ.__setitem__("MMVU_SHARED_DIR", saved)
                    _TEMPLATE_HISTORY.clear()
                for v in ("1.21.4", "1.21.5", "1.21.8"):
                    if (r / "build/fork-branches" / v).is_dir():
                        git(r, "worktree", "remove", "--force", str(r / "build/fork-branches" / v))
            git(r, "worktree", "remove", "--force", str(r / "build/fork-branches/1.21.3"))
            # a single-version fork: sync-shared has nothing to do and writes nothing
            sv = d / "single"; sv.mkdir()
            gs = lambda *a: subprocess.run(["git", "-C", str(sv), *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
            gs("init", "-q", "-b", "neoforge-1.21.1"); gs("config", "user.email", "a@b"); gs("config", "user.name", "a")
            (sv / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
            gs("add", "-A"); gs("commit", "-qm", "port")
            refs = gs("for-each-ref")
            expect(checkout_version(sv) is None and not version_branches(sv), "a single-version fork has no version branch")
            rc, out = _quiet(sync_shared, sv, check=True)
            expect(rc == 0 and not out.strip() and gs("for-each-ref") == refs and not (sv / REC).exists(),
                   f"single-version fork: sync-shared --check reports nothing and writes nothing: {out}")
    # the port branch moved past the versions (the authors' new code not cascaded yet): each version is judged
    # against the port commit IT carries, never the clone's HEAD -- done from a checkout of the port branch too
    with tempfile.TemporaryDirectory() as d:
        r, g, _run = _migrated_fixture(d)
        g("checkout", "-q", "neoforge-1.21.1")
        (r / "src/main/java/com/example/mod/Later.java").write_text("package com.example.mod;\nclass Later {}\n", encoding="utf-8")
        uh = r / "src/main/java/com/example/mod/UsesHelper.java"
        uh.write_text(uh.read_text(encoding="utf-8").replace("Shared s;", "Shared s; int later;"), encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "authors: a newer commit on the port branch")
        for t in ("1.21.3", "1.21.4", "1.21.5"):
            why = target_done(r, t)
            expect(why == [], f"{t} judged from a checkout of the port branch (ahead of it): done: {why} "
                   + " / ".join(explain_changed(r, t, resolve_branch(r, branch_name(t)), w.split()[-1])
                                for w in why if w.startswith("no verdict: changed ")))
        if not platform:      # logic the default run covers; the platform leg stops at the judging above
            # sync-shared from that checkout: 1.21.3's rows-only file is judged against the port commit 1.21.3 carries
            with tempfile.TemporaryDirectory() as e:
                lib = pathlib.Path(e)
                (lib / "1.21.3").mkdir(parents=True)
                # in git, its history holding the old table the branch's section has (a moved table, not a hand edit)
                old_sec = shared_sections(ref_files(r, resolve_branch(r, "neoforge-1.21.3"))[".port/1.21.3/shared-renames.tsv"]
                                          .decode())["shared 1.21.3"]
                (lib / "1.21.3/renames.tsv").write_text(old_sec.split("\n", 1)[1], encoding="utf-8")
                git(lib, "init", "-q", check=True)
                for msg in ("old table", "new row"):
                    if msg == "new row":
                        (lib / "1.21.3/renames.tsv").write_text("#!exhaustive\nold.Shared\tnewer.Shared\n#!strict\n", encoding="utf-8")
                    git(lib, "add", "-A", check=True)
                    git(lib, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", msg, check=True)
                saved = os.environ.get("MMVU_SHARED_DIR")
                os.environ["MMVU_SHARED_DIR"] = str(lib)
                _TEMPLATE_HISTORY.clear()
                try:
                    rc, out = _quiet(sync_shared, r, ["1.21.3"])
                finally:
                    os.environ.pop("MMVU_SHARED_DIR") if saved is None else os.environ.__setitem__("MMVU_SHARED_DIR", saved)
                u3 = ref_files(r, resolve_branch(r, "neoforge-1.21.3"))["src/main/java/com/example/mod/UsesHelper.java"]
                expect(rc == 0 and b"newer.Shared" in u3 and b"later" not in u3,
                       f"sync-shared from a checkout of the port branch ahead: the rows-only file re-made from 1.21.3's own port commit: {u3!r} {out[-300:]}")
            # a resource 1.21.4 deletes (kept dropped there when the authors change it) and 1.21.5 keeps still takes the
            # authors' later change (no merge carries it)
            rj = "src/main/resources/data/examplemod/recipe/r.json"
            w4, _w = worktree_for(r, "1.21.4")
            git(w4, "rm", "-q", rj, check=True); git(w4, "commit", "-qm", "1.21.4 drops the recipe", check=True)
            rc, out = _quiet(cascade, r, "1.21.4..1.21.5", "none")
            w5, _w = worktree_for(r, "1.21.5")
            git(w5, "checkout", "neoforge-1.21.1~1", "--", rj, check=True)
            git(w5, "commit", "-qm", "1.21.5 keeps the recipe", check=True)
            (r / rj).write_text('{"type": "authors-new"}\n', encoding="utf-8")
            g("commit", "-qam", "authors: the recipe changed")
            rc, out = _quiet(cascade, r, "port..1.21.5", "none")
            f5 = ref_files(r, resolve_branch(r, "neoforge-1.21.5"))
            expect(rc == 0 and f5.get(rj) == b'{"type": "authors-new"}\n' and rj not in ref_files(r, resolve_branch(r, "neoforge-1.21.4")),
                   f"a resource the parent dropped and 1.21.5 keeps: the authors' change reaches 1.21.5: {f5.get(rj)!r} {out[-400:]}")
    # the deep passes (--self-check --deep, or FB_RANDOM_SEQUENCES / FB_DEEP set) -- not run in CI, run them before a
    # release of the tool: the 4-version cascade plan/apply/decisions flow (it builds its own fixture), 200 random cascade sequences against the invariant, and the whole self-check again
    # under core.autocrlf=true. The default run keeps every named case (t6/t7/t8/t11 included) and the CRLF unit cases.
    deep = "--deep" in sys.argv or bool(os.environ.get("FB_DEEP"))
    if not platform:
        _check_port_taken(expect)
        _check_deferred_integration(expect)
        _check_untaken_head(expect)
        _check_decision_carried(expect)
        _check_side_conflicts(expect)
        _check_prerelease_pin(expect)
        _check_ungated_rerun(expect)
        _check_regenerate(expect)
        _check_regenerate_parent(expect)
        _check_decisions_before_gates(expect)
        _check_ab_reuse(expect)
        _check_check_done_rows(expect)
        _check_ci_check(expect)
        _check_ci_own_gatec(expect)
        _check_ci_several_mods(expect)
        _check_mods_off(expect)
        _check_cascade_mod_workflows(expect)
        _check_change_reviews(expect)
        _check_release_gate_record(expect)
        _check_ledgered_not_ok(expect)
        _check_push_advice(expect)
        _check_inventory_settles(expect)
        _check_stopped_worktree(expect)
        _check_stage_checkout(expect)
        _check_remake(expect)
        _check_remake_import(expect)
        _check_shared_chain(expect)
        _check_remerge_through_parent(expect)
        _check_rows_cache_and_interrupt(expect)
        _check_rows_through_merge(expect)
        _check_cutout(expect)
        _check_origin_sync(expect)
        _check_deferred_uses(expect)
    if deep:
        _check_cascade_plan(expect)
    if deep or os.environ.get("FB_RANDOM_SEQUENCES"):
        _check_random_sequences(expect, say=print)
    if deep and not os.environ.get("FB_SELF_CHECK_CRLF"):
        # the same checks with core.autocrlf=true (a Windows checkout's default): a version branch checked out with CRLF
        # line endings must read as its blobs (root_files)
        with tempfile.TemporaryDirectory() as d:
            cfg = pathlib.Path(d) / "gitconfig"
            cfg.write_text("[core]\n\tautocrlf = true\n[user]\n\tname = a\n\temail = a@b\n", encoding="utf-8")
            r = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve()), "--self-check"], capture_output=True,
                               text=True, encoding="utf-8", errors="replace",
                               env={"FB_RANDOM_SEQUENCES": "20", **os.environ, "GIT_CONFIG_GLOBAL": str(cfg),
                                    "FB_SELF_CHECK_CRLF": "1", "FB_DEEP": ""})
            expect("self-check: OK" in r.stdout, "under core.autocrlf=true: " + " | ".join(
                l for l in r.stdout.splitlines() if l.startswith("FAIL"))[:1500])
    print("self-check:", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
