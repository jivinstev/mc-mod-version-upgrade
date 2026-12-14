#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Give a version branch its own build of every mod the fork depends on (issue #77).

    python3 tools/layer-deps.py resolve --repo DIR --target 1.21.4 [--port-checkout owner/repo=DIR ...]
                                [--port-release owner/repo@TAG ...] [--allow-undone-library] [--dry-run]
                                [--bump DEP[=VERSION] ...] [--bump-all]
    python3 tools/layer-deps.py updates --repo DIR [--target MC] [--json]
    python3 tools/layer-deps.py library-done --target 1.21.4 (--port-checkout owner/repo=DIR | --port-release owner/repo@TAG)
    python3 tools/layer-deps.py head-repin --repo DIR --port-release owner/repo@TAG [...] --branch neoforge-<mc>
    python3 tools/layer-deps.py --self-check

A version branch (tools/fork-branches.py: branch neoforge-<t>, checked out) compiles the authors' code against another
Minecraft version, but the authors' build.gradle pins its mods for the BASE version (`curse.maven:somelib-123:456`,
`maven.modrinth:somelib:abc`, a sibling port's `group:artifact:version` from mavenLocal). This finds each one's build
for the version and writes the swaps into its .port/<t>/branch.properties, between `# BEGIN layer-deps` and
`# END layer-deps` (.port/branch.gradle applies them):

  substitute.<group:module>=<group:module:version>   the dependency's build for this Minecraft
  exclude.<group:module>=<reason>                    no build for this Minecraft and not required: off the classpath

and a table of what it did into .port/<t>/DEPS.md. A checkout with the removed .multiversion/ layer at HEAD is refused
(tools/fork-kind.py).

WHERE A BUILD IS LOOKED UP
  curse.maven   the CurseForge project's files for (neoforge, target) when CURSEFORGE_API_KEY is set; else the
                pinned base jar is fetched from cursemaven, its sha1 is looked up on Modrinth (the same file is often
                uploaded to both) and that Modrinth project's builds are used. The DEPS.md row names which.
  maven.modrinth  that Modrinth project's builds.
  a sibling port  the coordinate the fork's port-ci.yml puts into mavenLocal from a sibling port's release
                (`--dep-jar`). A version-branch library's release (a tag ending -mc<t>) holds the jars as its
                build names them, often per variant (`<name>-<ver>_mr.jar`): the asset is read from the release's
                own asset list, the one of the pinned asset's name and variant (when the list cannot be read, the
                jar by name); --port-checkout owner/repo=DIR copies the jar that checkout of its neoforge-<t> branch
                already built (never built here), development only.
  anything else (a `${...}` version, a maven the authors run) is left alone: the target's prop.* lines carry it.
  Newest release first, then beta, then alpha; the channel is recorded.

A PIN IS KEPT; A BUMP IS EXPLICIT (every kind of fork alike: a deliberate change to single-version forks, decided by
the maintainer). A CurseForge/Modrinth dependency the block already pins (substitute.<g:m>=...) is kept exactly as it is
by every later resolve -- fork-port.py's setup, a cascade's, a person's -- with no lookup; only a dependency with no pin
yet (a first resolve) is looked up. `--bump DEP[=VERSION]` (DEP a group:module, a module or a CurseForge slug; VERSION a
file/version id or a whole group:module:version) moves one: to VERSION, else to the newest compatible build;
`--bump-all` moves every one. On a single-version fork (or a version-branch fork's port branch) the pins are
build.gradle's own coordinates and `resolve --bump` rewrites that coordinate in build.gradle, or the gradle.properties
key its version reads, and nothing else; without --bump there is nothing to resolve there (exit 2, as before).
`updates` lists, per Minecraft version the checkout builds, each pinned dependency with a newer compatible build -- what
a bump would take -- with the reason to look first (an alpha or beta, a major-version jump, a build that drops a
Minecraft version the fork builds, a CurseForge pin found on Modrinth only); the weekly plan (tools/weekly-plan.py deps)
lists the same per fork as ticked boxes, and the round applies the ticked ones once with --bump.

WHICH ONES MAY BE DROPPED
  The fork's .github/port-install.json says which mods a player must install (role "required") -- the tested set
  the port ships with. A required mod, or the sibling port, with no build for the target stops this with exit 15:
  the version cannot ship (the fork-versions skill: skip it, and let the next version jump over it: add-target --parent).
  Every other dependency (role "extra", or a compileOnly/runtimeOnly one the manifest does not name: a dev-time mod)
  with no build is excluded, and the drop is recorded. An implementation/api/jarJar dependency the manifest does not name
  is taken as required (fail closed). A Modrinth pin may name the project's slug while the manifest's cdn URL carries its
  id: the slug is looked up (/v2/project/<slug>) to match. A fork without port-install.json treats every dependency
  as required.

  A sibling's `port_jar.` pin (written by `--port-release`) is kept by a later resolve that names that sibling with
  neither --port-checkout nor --port-release, as long as it pins the version port-ci.yml installs, and its jar is
  installed into ~/.m2 by a sha256-checked download (skipped when ~/.m2 already holds it; a failed download or a
  mismatch keeps the pin and says NOT installed in its row). `--dry-run` writes nothing, and neither copies nor fetches
  or installs a sibling jar: its row says what it would do.

LIBRARY FIRST
  A dependent's version T builds only against a sibling library's T that is DONE by tools/fork-branches.py's one done
  list (target_done), the library rule's own reason (no dependent recorded yet) aside: for a --port-checkout, on the
  library's neoforge-T branch; for a --port-release, on the tag's tree with the library's history (a bare clone under
  $MMVU_CACHE_DIR/git/, default ~/.mmvu/cache/git/), so the release and a checkout answer alike. A sibling named by
  --port-checkout or --port-release that is not done stops the resolve with exit 18 (dry run too; nothing is fetched or
  written but DEPS.md's reason). --allow-undone-library lets a --port-checkout through for development only -- DEPS.md
  records it under "Development only" -- never a release. `library-done` asks the same question alone. A pin kept from
  an earlier --port-release is not re-checked.
  A version-branch library's PRE-RELEASE whose version is not done is still taken when its gates are green at the tag
  (GATES.md: a green Gate C at a commit the tag carries): the library rule waits for a dependent's Gate C against the
  library's jar, so a dependent's pre-release may pin it ("Don't exceed your dependency"). DEPS.md marks it
  ("Library pre-release (not done)") and the dependent's version is then not done until the library's is and the pin
  is re-resolved; a person who played the pair may still promote it, and port-publish.py publishes it only once that
  exact library release is promoted and published. A full Release, or a pre-release with red gates, is refused.

A REPOSITORY OF SEVERAL MODS (no mod_id in the root gradle.properties; top-level folders that each name one, each with
its own Port CI workflow `.github/workflows/port-ci-<NAME>.yml` from port-ci.py --mod-dir) is read whole: the sibling
pins are the union of every mod's workflow (the same coordinate pinned differently by two of them, or a CurseForge/Modrinth
dependency two mods' builds pin at different builds, is refused, exit 2,
naming both), the dependencies the union of the root build.gradle (when there is one) and each mod folder's, and the
version branch is the one every mod folder's gradle.properties names. A --dep-jar coordinate no build names (the build
reads the jar from mavenLocal through a `${...}` version, or as a file) gets its row all the same, on every kind of
repository: --port-release re-pins it and writes its port_jar./substitute. lines like a named one's.

HEAD-REPIN (a head: a single-version fork's port branch, or a version-branch fork's head, whose library pins live in its
workflows): `head-repin --repo DIR --port-release owner/repo@TAG --branch neoforge-<mc>` regenerates each Port CI workflow
(port-ci.yml, or each mod's port-ci-<NAME>.yml) whose --dep-jar or --dep-jar-variant pins that library, with the asset of
the new release that stands for the pinned one (as a version branch's resolve picks it) and its sha256 (port-ci.py
downloads it), every other option and the kit read back as they are. Written, not committed: the round's repin-head job
runs the fork's after_repin commands, then commits it all. Exit 2 when no workflow pins the library or the release has
no asset for the pin.

ISOLATION. A dependent never builds a sibling's checkout: --port-checkout copies the jar the checkout built and pins it
as `port_jar_dev.` -- development only, refused by the dependent's done check.

Exit codes: 0 resolved (written unless --dry-run); 15 a required dependency has no build for the target; 18 a sibling
library's target is not done (library-done: 0 done, 18 not); 2 bad input.
Standard library only.
"""
import argparse, hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools/mod-registry"))
sys.path.insert(0, str(ROOT / "tools"))
from gitbash import BASH   # noqa: E402  (Git Bash on Windows, where plain "bash" is WSL's launcher)
from neoversion import neo_line, newest_stable   # noqa: E402  (in the CI kit; fork-branches.py is not)
BEGIN, END = "# BEGIN layer-deps (tools/layer-deps.py)", "# END layer-deps"
MODRINTH = "https://api.modrinth.com/v2"
CURSEMAVEN = "https://cursemaven.com/curse/maven"
CHANNEL = {"release": 0, "beta": 1, "alpha": 2}
EXIT_REQUIRED = 15
EXIT_UNDONE = 18

DEP_LINE = re.compile(r"""^\s*(implementation|api|compileOnly|compileOnlyApi|runtimeOnly|localRuntime|localImplementation|"""
                      r"""modImplementation|modCompileOnly|modRuntimeOnly|jarJar)\s*\(?\s*["']([^"'\s]+)["']""")


# ---------------------------------------------------------------- pure helpers (covered by --self-check)

def strip_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(re.sub(r"(^|\s)//.*$", "", ln) for ln in text.splitlines())


def gradle_deps(text):
    """[{conf, coord, group, module, version, kind}] for every quoted, fully pinned coordinate the build declares.
    kind: curse (curse.maven:<slug>-<projectId>:<fileId>), modrinth (maven.modrinth:<project>:<version>), maven.
    A coordinate with a `$` (a version from gradle.properties) is skipped: the target's prop.* lines own it."""
    out, seen = [], set()
    for ln in strip_comments(text).splitlines():
        m = DEP_LINE.match(ln)
        if not m or "$" in m.group(2):
            continue
        parts = m.group(2).split(":")
        if len(parts) < 3 or (parts[0], parts[1]) in seen:
            continue
        seen.add((parts[0], parts[1]))
        g, mod, v = parts[0], parts[1], parts[2]
        kind = "curse" if g == "curse.maven" else "modrinth" if g == "maven.modrinth" else "maven"
        d = {"conf": m.group(1), "coord": ":".join(parts[:3]), "group": g, "module": mod, "version": v, "kind": kind}
        if kind == "curse":
            cm = re.fullmatch(r"(.+)-(\d+)", mod)
            if not cm:
                continue
            d["cf_project"], d["cf_file"] = cm.group(2), v
        out.append(d)
    return out


def manifest_roles(manifest):
    """{'cf:<projectId>' | 'mr:<projectId>' | 'port:<owner/repo>': role} from port-install.json's files."""
    roles = {}
    for f in (manifest or {}).get("files", []):
        role, url = f.get("role"), f.get("url", "")
        if role == "self":
            continue
        if f.get("port"):
            roles[f"port:{f['port']}"] = role
        m = re.search(r"curseforge\.com/api/v1/mods/(\d+)/files/", url) or re.search(r"edge\.forgecdn\.net/files/", url)
        if m and m.groups():
            roles[f"cf:{m.group(1)}"] = role
        m = re.search(r"cdn\.modrinth\.com/data/([\w]+)/versions/", url)
        if m:
            roles[f"mr:{m.group(1)}"] = role
    return roles


DEP_JAR = re.compile(r'- name: ([\w.-]+) ([\w.+-]+) from the [^\n]* release into mavenLocal \(pinned by sha256\)\n'
                     r'        run: \|\n          mkdir -p "\$HOME/\.m2/repository/([^"]+)"\n'
                     r'          curl -fsSL -o "[^"]+" "https://github\.com/([^/"]+/[^/"]+)/releases/download/([^/"]+)/([^/"]+)"')


def port_deps(workflow):
    """{'group:artifact': {repo, tag, asset, version}} for every sibling port's released jar the fork's port-ci.yml
    installs into mavenLocal (tools/port-ci.py --dep-jar writes these steps)."""
    out = {}
    for m in DEP_JAR.finditer(workflow or ""):
        art, ver, path, repo, tag, asset = m.groups()
        g = path[:-len(f"/{art}/{ver}")].replace("/", ".")
        out[f"{g}:{art}"] = {"repo": repo, "tag": tag, "asset": asset, "version": ver}
    return out


def workflows(repo):
    """[(path, text)] of the fork's Port CI workflows in the checkout at `repo`: its port-ci.yml, or for a repository of
    several mods each port-ci-<NAME>.yml (tools/fork-kind.py port_ci_workflows, the list round.py reads too)."""
    fk = _fork_kind()
    return [(path, fk.workflow_text(repo, path)) for _n, path in fk.port_ci_workflows(repo)]


def union_pins(repo, read, moving=(), follow=False):
    """{group:artifact: value} of `read` (port_deps, workflow_pins) over every Port CI workflow of the checkout: one
    workflow's for a one-mod repository; for a repository of several mods their union. The same coordinate pinned
    differently by two mods' workflows raises ValueError naming both: which release is the build's cannot be told --
    unless it is a library this run re-pins (`moving`: owner/repo names, any case, read from port_deps' `repo`) at the
    same coordinate version in both: the re-pin moves every workflow to its one new release anyway (a split left by an
    earlier re-pin of one mod alone), and the first workflow's value stands for the old one. With `follow` (head-repin,
    which moves a coordinate that is its release's own version with the release: head_repin_args) such a library's
    split pins are accepted at different coordinate versions too, when each follows its own tag (follows_tag);
    head-repin still refuses if the workflows would end pinned differently."""
    out, where = {}, {}
    moving = {m.lower() for m in moving}
    for path, text in workflows(repo):
        for ga, val in read(text).items():
            if (ga in out and out[ga] != val and isinstance(val, dict) and isinstance(out[ga], dict)
                    and val.get("repo", "").lower() in moving and out[ga].get("repo", "").lower() in moving
                    and (val.get("version") == out[ga].get("version")
                         or (follow and follows_tag(val.get("version", ""), val.get("tag", ""))
                             and follows_tag(out[ga].get("version", ""), out[ga].get("tag", ""))))):
                continue
            if ga in out and out[ga] != val:
                show = lambda v: (f"{v['repo']}@{v['tag']}/{v['asset']} as {v['version']}" if isinstance(v, dict)
                                  else f"{v[1].split()[0]} as {v[0]}")
                raise ValueError(f"{ga} is pinned differently by {where[ga]} ({show(out[ga])}) and {path} "
                                 f"({show(val)}): pin one release of it in both workflows")
            out.setdefault(ga, val)
            where.setdefault(ga, path)
    return out


def follows_tag(version, tag):
    """Does a pinned coordinate version follow its release's tag (the tag holds it as one dash-separated part:
    1.0.11 of examplelib-1.0.11-mc1.21.1, or 1.0.11-mc1.21.1 of the same tag)? Such a coordinate is the release's own
    version, and a re-pin moves it with the release (tag_followed_version)."""
    return bool(version) and bool(re.search(rf"(?:^|-){re.escape(version)}(?:-|$)", tag or ""))


def tag_followed_version(version, old_tag, new_tag):
    """The coordinate version `version` moved from release `old_tag` to `new_tag`, when it follows the old tag
    (follows_tag) and the new tag has the same shape around it (the same name before it, the same -mc<mc> after);
    None otherwise (the coordinate is kept)."""
    m = re.search(rf"(?:^|-)({re.escape(version)})(?:-|$)", old_tag or "") if version else None
    if not m:
        return None
    pre, post = old_tag[:m.start(1)], old_tag[m.end(1):]
    if not (new_tag.startswith(pre) and new_tag.endswith(post)) or len(new_tag) <= len(pre) + len(post):
        return None
    new = new_tag[len(pre):len(new_tag) - len(post)]
    return new if re.fullmatch(r"[\w.+-]+", new) else None


def fork_port_deps(repo, moving=(), follow=False):
    """port_deps over every Port CI workflow of the checkout (union_pins; `moving`: the libraries this run re-pins, whose
    split pins are accepted; `follow`: head-repin's, see union_pins)."""
    return union_pins(repo, port_deps, moving, follow)


def build_files(repo):
    """[(path, text)] of the checkout's Gradle builds: the root build.gradle when there is one, then for a repository of
    several mods each mod folder's build.gradle (tools/fork-kind.py mod_dirs, read from the working tree) -- less a mod
    the version branch leaves off (.port/<its minecraft_version>/mods-off.txt, fork-kind mods_off): its dependencies
    are not resolved there, and one with no build for the version (often the very reason it is off) stops nothing."""
    repo = pathlib.Path(repo)
    fk = _fork_kind()
    def on(m):
        gp = repo / m / "gradle.properties"
        v = re.search(r"(?m)^\s*minecraft_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8")) if gp.is_file() else None
        return not (v and m in fk.mods_off(repo, v.group(1), None))
    rels = ["build.gradle"] + [f"{m}/build.gradle" for m in fk.mod_dirs(repo, None) if on(m)]
    return [(r, (repo / r).read_text(encoding="utf-8")) for r in rels if (repo / r).is_file()]


def fork_gradle_deps(repo):
    """gradle_deps over every build of the checkout (build_files), one row per group:module in build_files' order (the
    root's, then each mod's by folder name). A CurseForge/Modrinth dependency two builds pin at different coordinates
    raises ValueError naming both: one mod would be built and gated against a version it never asked for."""
    out, seen = [], {}
    for path, text in build_files(repo):
        for d in gradle_deps(text):
            ga = f"{d['group']}:{d['module']}"
            if ga in seen:
                p0, d0 = seen[ga]
                if d["kind"] in ("curse", "modrinth") and d0["coord"] != d["coord"]:
                    raise ValueError(f"{ga} is pinned differently by {p0} ({d0['coord']}) and {path} ({d['coord']}): pin "
                                     "one build of it in both")
                continue
            seen[ga] = (path, d)
            out.append(d)
    return out


def workflow_only(ports, deps):
    """A row like gradle_deps' for each sibling port a workflow installs (`--dep-jar`) that no build names as a pinned
    coordinate (the build reads the jar from mavenLocal through a `${...}` version, or as a file): resolve gives it a
    port row as it gives a named one, so --port-release re-pins it too."""
    named = {f"{d['group']}:{d['module']}" for d in deps}
    out = []
    for ga in sorted(ports):
        if ga in named:
            continue
        g, a = ga.split(":", 1)
        v = ports[ga]["version"]
        out.append({"conf": "implementation", "coord": f"{ga}:{v}", "group": g, "module": a, "version": v,
                    "kind": "maven", "workflow_only": True})
    return out


def pick(files, target, loader="neoforge"):
    """The build to use for `target`: files whose game versions include it exactly and whose loaders include the
    loader; newest release, else newest beta, else newest alpha. None when there is none.
    files: [{id, mcs, loaders, channel, date}]"""
    ok = [f for f in files if target in f.get("mcs", []) and loader in [x.lower() for x in f.get("loaders", [])]]
    if not ok:
        return None
    return sorted(ok, key=lambda f: (CHANNEL.get(f.get("channel"), 3), _neg(f.get("date") or "")))[0]


def _neg(s):
    return "".join(chr(0x10FFFF - ord(c)) for c in s)


# ---------------------------------------------------------------- a version branch (tools/fork-branches.py)
#
# On a fork of stacked version branches, target T is the branch neoforge-T: its build keys (this block) live in
# .port/T/branch.properties and DEPS.md in .port/T/, the checkout being on that branch. A sibling library is a version
# branch fork too: its release for T is Port CI's per-version release on its neoforge-T branch (tag <mod>-<ver>-mcT,
# the jar named as its build names it); its done check is tools/fork-branches.py's, read at the tag. ISOLATION: a
# dependent never builds a sibling's checkout -- --port-checkout copies the jar the checkout already built and pins
# its sha256 as development only (port_jar_dev.), which the dependent's done check refuses.

def _fb():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fork_branches_for_layer_deps", ROOT / "tools/fork-branches.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def branch_target(repo, target):
    """True when `repo` is checked out on version branch `target`."""
    repo = pathlib.Path(repo)
    if not (repo / ".port" / target / "branch.properties").is_file():
        return False
    def mc(gp):                            # read here, not through fork-branches.py: a fork's CI kit carries this file only
        m = re.search(r"(?m)^\s*minecraft_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8")) if gp.is_file() else None
        return m.group(1) if m else None
    if mc(repo / "gradle.properties"):
        return mc(repo / "gradle.properties") == target
    # a repository of several mods: each mod folder's gradle.properties names the version, every one this target
    mods = _fork_kind().mod_dirs(repo, None)
    return bool(mods) and all(mc(repo / m / "gradle.properties") == target for m in mods)


def target_dir(repo, target):
    return pathlib.Path(repo) / ".port" / target


def props_file(repo, target):
    return target_dir(repo, target) / "branch.properties"


def key(coord):
    """`group:module` escaped as a java.util.Properties key (':' ends an unescaped key)."""
    return coord.replace(":", "\\:")


def render_block(rows):
    """The target.properties block: substitute./exclude. lines, one per resolved or dropped dependency."""
    lines = [BEGIN, "# per-target builds of the authors' pinned dependencies; DEPS.md says where each came from"]
    for r in rows:
        ga = f"{r['group']}:{r['module']}"
        if r.get("to"):
            lines.append(f"substitute.{key(ga)}={r['to']}")
        elif r.get("drop"):
            lines.append(f"exclude.{key(ga)}={r['drop']}")
        if r.get("pin"):            # a sibling port's released per-version jar: the branch's CI installs it from this
            lines.append(f"port_jar.{key(ga)}={r['pin']}")
        if r.get("pin_dev"):        # a jar copied from a sibling's checkout (version branches): development only
            lines.append(f"port_jar_dev.{key(ga)}={r['pin_dev']}")
        if r.get("pin") and r.get("prerelease"):   # pinned to a library pre-release that is not done: kept with the pin
            lines.append(f"{PRERELEASE_KEY}{key(ga)}=" + " ".join(str(r["prerelease"]).split()))
    lines.append(END)
    return "\n".join(lines) + "\n"


def splice(props, block):
    """branch.properties with its layer-deps block replaced (or appended)."""
    if BEGIN in props and END in props:
        a, b = props.index(BEGIN), props.index(END) + len(END)
        rest = props[b:].lstrip("\n")
        return props[:a] + block + rest
    return props.rstrip("\n") + "\n" + block


def render_md(target, rows, stop):
    out = [f"# Dependencies for Minecraft {target}", "",
           "Generated by `tools/layer-deps.py resolve`; re-run it rather than editing this file.", ""]
    if stop:
        out += [f"**Not buildable:** {stop}", ""]
    out += ["| dependency | role | base pin | for this target | from |", "|---|---|---|---|---|"]
    for r in rows:
        got = r.get("to") or ("dropped: " + r["drop"] if r.get("drop") else
                              "REFUSED: " + r["refused"] if r.get("refused") else "MISSING: " + r.get("missing", "?"))
        out.append(f"| `{r['group']}:{r['module']}` | {r['role']} | `{r['version']}` | {got} | "
                   f"{str(r.get('source', '')).replace('|', '/')} |")
    undone = [r for r in rows if r.get("undone")]
    if undone:
        out.append("")
    for r in undone:
        out.append(f"**Development only (`--allow-undone-library`):** `{r['group']}:{r['module']}` was built from a "
                   f"checkout whose {target} target is not done ({r['undone']}). Not for release: once the library's "
                   f"{target} is done and released, re-resolve with `--port-release`.")
    pre = [r for r in rows if r.get("prerelease")]
    if pre and not undone:
        out.append("")
    for r in pre:
        out.append(f"{PRERELEASE_MARK} `{r['group']}:{r['module']}` is pinned to a library pre-release whose {target} is "
                   f"not done ({r['prerelease']}). This version may cut its own pre-release with it (the pair is what a "
                   f"person plays) and a person who played the pair may promote it; it publishes only once that exact library "
                   f"release is promoted and published, and it is not done until the library's {target} is done: then "
                   f"re-resolve with `--port-release`.")
    return "\n".join(out) + "\n"


PRERELEASE_MARK = "**Library pre-release (not done):**"      # tools/fork-branches.py target_done() reads it


# ---------------------------------------------------------------- network lookups

def _get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "mc-mod-version-upgrade/layer-deps", **(headers or {})})
    try:
        import providers      # the migrator's CA handling; a fork's CI kit runs without it
        ctx = providers.ssl_context()
    except ImportError:
        ctx = None
    with urllib.request.urlopen(req, timeout=120, context=ctx) as r:
        return r.read()


def m2_root():
    """The local Maven repository jars are installed into: $MMVU_M2_REPO when set (round.py's version-branch dependent
    gate gives each run a private one, Gradle pointed at it with -Dmaven.repo.local, so no install elsewhere touches
    its candidate jar), else ~/.m2/repository."""
    d = os.environ.get("MMVU_M2_REPO")
    return pathlib.Path(d) if d else pathlib.Path.home() / ".m2/repository"


def write_atomic(path, data):
    """Write `data` (bytes) to `path` through a temporary file beside it and os.replace: a build reading the jar
    concurrently sees the old file or the new one, never half of one."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def install_pin(ga, ver, value):
    """Install a port_jar pin ("<url> <sha256>") into ~/.m2 as ga:ver, the download checked against the sha256; a jar
    already there with that sha256 is not fetched again. -> (ok, message)."""
    url, sha = value.split()
    g, a = ga.split(":")
    have = m2_root() / g.replace(".", "/") / a / ver / f"{a}-{ver}.jar"
    old = hashlib.sha256(have.read_bytes()).hexdigest() if have.is_file() else None
    if old == sha:
        return True, f"{ga}:{ver} already in mavenLocal (sha256 ok)"
    try:
        data = _get(url)
    except Exception as e:
        return False, f"{url}: {e}"
    got = hashlib.sha256(data).hexdigest()
    if got != sha:
        return False, f"{url} has sha256 {got}, the pin says {sha}"
    install_m2(ga, ver, data)
    # a different jar at the coordinate is said loudly: a stale download, or a jar something else put there on purpose
    return True, f"{ga}:{ver} <- {url} (sha256 ok)" + (f"; REPLACED {have.as_posix()} (sha256 {old[:12]} -> {sha[:12]})"
                                                       if old else "")


def install_m2(ga, ver, data):
    """Put a jar into the local Maven repository (m2_root) as group:artifact:ver (with a minimal POM), the way
    port-ci's --dep-jar step does; each file written atomically."""
    g, a = ga.split(":")
    dest = m2_root() / g.replace(".", "/") / a / ver
    dest.mkdir(parents=True, exist_ok=True)
    write_atomic(dest / f"{a}-{ver}.jar", data)
    write_atomic(dest / f"{a}-{ver}.pom", (f"<project><modelVersion>4.0.0</modelVersion><groupId>{g}</groupId>"
                                            f"<artifactId>{a}</artifactId><version>{ver}</version><packaging>jar"
                                            f"</packaging></project>\n").encode("utf-8"))


def install_pins(repo, target, pin_jar=None):
    """Install the jars version branch `target` pins into ~/.m2 before a local build: each port_jar.<g:a>=<url>
    <sha256> of .port/<target>/branch.properties, under the coordinate its substitute.<g:a> names, the download
    sha256-checked and a jar already there with that sha256 kept (install_pin). These are the pins the branch's Port
    CI installs too, but not exactly its set: CI installs what its workflow's --dep-jar steps name (fork-branches.py
    remap_ci_args swaps a step's release for the pin when it is a GitHub release URL with a substitute coordinate), so
    this can also install a pin no step names. A file with no pin, or no file, installs nothing. Without it a fresh
    machine's compileClasspath could not resolve the pinned library at every dependent version (measured, keep-current
    round 2026-10-31: each worker installed the jar by hand and re-ran). A head (single-version) branch pins in its
    workflow instead: install_workflow_pins. -> [(ok, message)], one per pin."""
    tp = props_file(repo, target)
    text = tp.read_text(encoding="utf-8") if tp.is_file() else ""
    got = {}
    for kind, k, v in PIN_LINE.findall(text):
        got.setdefault(k.replace("\\:", ":"), {})[kind] = v
    out = []
    for ga in sorted(got):
        pin, coord = got[ga].get("port_jar"), got[ga].get("substitute")
        if not pin:
            continue
        if not coord or coord.count(":") < 2 or len(pin.split()) != 2:
            out.append((False, f"{ga}: port_jar pin without a substitute.{key(ga)} coordinate or a sha256: not installed"))
            continue
        g, a, ver = coord.split(":", 2)
        out.append((pin_jar or install_pin)(f"{g}:{a}", ver, pin))
    return out


DEP_JAR_SHA = re.compile(DEP_JAR.pattern + r'\n          echo "([0-9a-f]{64})  ')


def workflow_pins(workflow):
    """{group:artifact: (version, "<url> <sha256>")} for each sibling release jar the workflow's --dep-jar steps
    (tools/port-ci.py dep_jars) put into mavenLocal, with the sha256 the step checks."""
    out = {}
    for m in DEP_JAR_SHA.finditer(workflow or ""):
        art, ver, path, repo, tag, asset, sha = m.groups()
        g = path[:-len(f"/{art}/{ver}")].replace("/", ".")
        out[f"{g}:{art}"] = (ver, f"https://github.com/{repo}/releases/download/{tag}/{asset} {sha}")
    return out


def install_workflow_pins(repo, pin_jar=None):
    """Install into ~/.m2 what a head branch's Port CI installs before it builds: each --dep-jar step of its
    .github/workflows/port-ci.yml (the sibling release jar at the step's coordinate, sha256-checked as the step checks
    it), through install_pin. A single-version fork pins its library there, not in .port/<mc>/branch.properties; a
    workflow with no such step, or none, installs nothing. Its --dep-jar-variant legs are CI's alone. -> [(ok,
    message)], one per step."""
    pins = union_pins(repo, workflow_pins)
    return [(pin_jar or install_pin)(ga, ver, val) for ga, (ver, val) in sorted(pins.items())]


def mr_files(project):
    vs = json.loads(_get(f"{MODRINTH}/project/{project}/version"))
    return [{"id": v["id"], "mcs": v.get("game_versions", []), "loaders": v.get("loaders", []),
             "channel": v.get("version_type"), "date": v.get("date_published"), "name": v.get("version_number")}
            for v in vs]


def mr_project_id(slug):
    """A Modrinth slug's project id (maven.modrinth accepts either; port-install.json's cdn URLs carry the id), or None."""
    try:
        return json.loads(_get(f"{MODRINTH}/project/{slug}"))["id"]
    except Exception:
        return None


def mr_project_of_sha1(sha1):
    try:
        return json.loads(_get(f"{MODRINTH}/version_file/{sha1}?algorithm=sha1"))["project_id"]
    except Exception:
        return None


def cf_provider():
    import providers
    p = providers.CurseForgeProvider()
    return p if p.available() else None


CF_CHANNEL = {1: "release", 2: "beta", 3: "alpha"}
CF_NEOFORGE = 6


def cf_files(cf, project, target):
    """The project's NeoForge files for exactly `target`, asked of CurseForge by filter: paging the whole file list
    stops at a few hundred files, and a mod that ships for every loader and version has thousands."""
    out, index = [], 0
    while True:
        res = cf._get(f"/mods/{project}/files?gameVersion={target}&modLoaderType={CF_NEOFORGE}&index={index}&pageSize=50")
        for f in res.get("data", []):
            gv = f.get("gameVersions", [])
            out.append({"id": str(f["id"]), "mcs": [g for g in gv if g[:1].isdigit()],
                        "loaders": [g.lower() for g in gv if not g[:1].isdigit()],
                        "channel": CF_CHANNEL.get(f.get("releaseType"), "alpha"),
                        "date": f.get("fileDate"), "name": f.get("fileName")})
        index += 50
        if not res.get("data") or index >= res.get("pagination", {}).get("totalCount", 0):
            return out


def resolve_curse(d, target, cf, cache):
    if cf is not None:
        f = pick(cf_files(cf, d["cf_project"], target), target)
        if f:
            return {"to": f"{d['group']}:{d['module']}:{f['id']}", "source": f"CurseForge file {f['id']} ({f['name']})"}
        return {"missing": f"no NeoForge {target} file on CurseForge project {d['cf_project']}", "source": "CurseForge"}
    url = f"{CURSEMAVEN}/{d['module']}/{d['version']}/{d['module']}-{d['version']}.jar"
    try:
        sha1 = hashlib.sha1(_get(url)).hexdigest()
    except Exception as e:
        return {"missing": f"base jar not fetchable from cursemaven ({e})", "source": "cursemaven"}
    proj = mr_project_of_sha1(sha1)
    if not proj:
        return {"missing": "the base jar is not on Modrinth and CURSEFORGE_API_KEY is not set (CurseForge not checked)",
                "source": "Modrinth (by sha1)"}
    return resolve_modrinth(proj, target, cache, via=f"Modrinth project {proj}, found by the base jar's sha1; CurseForge not checked")


def resolve_modrinth(project, target, cache, via=None):
    files = cache.setdefault(project, None) or mr_files(project)
    cache[project] = files
    f = pick(files, target)
    src = via or f"Modrinth project {project}"
    if not f:
        return {"missing": f"no NeoForge {target} version on Modrinth", "source": src}
    return {"to": f"maven.modrinth:{project}:{f['id']}", "source": f"{src}: {f['name']} ({f['channel']})"}


def port_version(version, target):
    """The coordinate version a sibling's jar for `target` is installed under: <version>-mc<target>. A version that
    already ends in -mc<target> (a version branch's workflow pins the version's own release, `1.1-mc1.21.8`) is not
    suffixed again (it was: `1.1-mc1.21.8-mc1.21.8`)."""
    return version if version.endswith(f"-mc{target}") else f"{version}-mc{target}"


def is_version_tag(tag, target):
    """Is `tag` a version branch's release tag for `target`: <mod>-<ver>-mc<target>, or a re-cut of it
    (<mod>-<ver>-mc<target>-r<N>, Port CI's count-up when the plain tag exists at another commit)?"""
    return bool(re.search(r"-mc" + re.escape(target) + r"(?:-r\d+)?$", tag or ""))


def tag_version(tag, target):
    """The mod version a version branch's release tag carries: `1.2` of examplelib-1.2-mc1.21.8 (or -r<N>),
    `1.1.9-fix` of examplelib-1.1.9-fix-mc26.3: what follows the first `-<digit>` of the part before -mc<target>.
    None for a tag of another shape."""
    m = re.match(r"^(.+?)-mc" + re.escape(target) + r"(?:-r\d+)?$", tag or "")
    if not m:
        return None
    parts = m.group(1).split("-")
    for i in range(1, len(parts)):
        if parts[i][:1].isdigit():
            v = "-".join(parts[i:])
            return v if re.fullmatch(r"[A-Za-z0-9._+-]+", v) else None
    return None


def pinned_url(url):
    """A download URL as a pin stores it: `+` for the API's %2B (the asset's real name, as Port CI spells it), so a stored pin is one
    canonical string, the one Port CI's workflows spell; readers still decode an older %2B pin (#385, #393)."""
    return re.sub(r"%2[Bb]", "+", url)       # only `+`: a decoded %20 would split the "<url> <sha256>" pin


def recut_number(tag):
    """The re-cut number of a release tag: N for <...>-r<N>, 1 for the plain tag (the first cut)."""
    m = re.search(r"-r(\d+)$", tag or "")
    return int(m.group(1)) if m else 1


SIDE_JAR = re.compile(r"-(?:sources|javadoc|api|dev|slim)\.jar$")


# a version's qualifiers after its numbers (`-fix`, `-fix-fix`, `-beta.2`, `-rc1`, `+1.21.4`): hyphen or plus chunks
# that hold a digit, or are a known release word (fix, hotfix, beta, alpha, rc, pre, patch; any case, repeatable) --
# never an underscore (`_mr`/`_cf` is the variant), and never a loader or side word (`-NeoForge`, `-fabric`, `-client`)
_QUALIFIER_WORDS = r"(?:fix|hotfix|beta|alpha|rc|pre|patch)"
_VERSION_QUALIFIER = (r"(?:[-+](?:[A-Za-z0-9.]*\d[A-Za-z0-9.]*|(?i:" + _QUALIFIER_WORDS + r")[0-9.]*)(?![A-Za-z]))*")


def asset_shape(name):
    """A jar's name with its versions blanked: `lib-1.1.9_mr.jar`, `lib-1.1.8_mr-mc1.21.8.jar`, `lib-1.1.9-fix-fix_mr.jar`
    -> `lib-#_mr.jar`; what stays is the mod's name and the variant (`_mr`, `_cf`, `-fabric`, `-client`), compared
    without case (`-NeoForge` is `-neoforge`). The `.jar` extension is set aside first, so no qualifier can take it."""
    stem, ext = (name[:-4], ".jar") if name.lower().endswith(".jar") else (name, "")
    stem = re.sub(r"-mc\d+(?:\.\d+)*", "", stem)
    return (re.sub(r"\d+(?:\.\d+)+" + _VERSION_QUALIFIER, "#", stem) + ext).lower()


def pick_release_asset(names, want, target):
    """The release asset that stands for `want` (the asset the workflow pins, often of an older release) among a
    version branch's release `names`: the same name, or <stem>-mc<target>.jar, or the one jar of the same shape
    (asset_shape: the mod's name and the variant honoured, so `_cf` never stands in for `_mr`, nor another mod's jar for
    this one's). A lone jar of another shape is no match. -> (name, None) or (None, why)."""
    jars = [n for n in names if n.endswith(".jar") and not SIDE_JAR.search(n)]
    want = urllib.parse.unquote(want)   # a name read back out of a download URL (`+` as %2B) is the asset's real name
    stem = want[:-4]
    for n in (want, f"{stem}-mc{target}.jar"):
        if n in jars:
            return n, None
    same = [n for n in jars if asset_shape(n) == asset_shape(want)]
    if len(same) == 1:
        return same[0], None
    return None, (f"no asset of the release stands for {want} ({'several' if same else 'none'} of the same name and "
                  f"variant among {', '.join(jars) or 'no jar'})")


def release_assets(repo, tag, get=None):
    """([(name, download url)], None) of a GitHub release (the REST API; GH_TOKEN/GITHUB_TOKEN when set), or (None, the
    error) -- the caller falls back to the names it can guess and reports this error when those fail too."""
    tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    try:
        rel = json.loads((get or _get)(f"https://api.github.com/repos/{repo}/releases/tags/{tag}",
                                       {"Authorization": f"Bearer {tok}"} if tok else None))
        return [(x["name"], x.get("browser_download_url") or f"https://github.com/{repo}/releases/download/{tag}/{x['name']}")
                for x in rel.get("assets", []) if x.get("name")], None
    except Exception as e:     # noqa: BLE001 -- said, not swallowed
        return None, f"cannot list {repo}'s release {tag} ({type(e).__name__}: {e})"


def release_port_version(spec, target, co):
    """(coordinate version, note) of a sibling's jar for `target`: the spec's own version, or, when --port-release
    names a version branch's release, the version that tag carries -- re-pinning to examplelib-<NEW>-mc<t> installs
    and substitutes <NEW>-mc<t>, not the workflow's older <OLD>-mc<t> (#393). note says the move, as a --bump does."""
    ver = port_version(spec["version"], target)
    tv = tag_version(co, target) if isinstance(co, str) and is_version_tag(co, target) else None
    if tv and port_version(tv, target) != ver:
        return port_version(tv, target), f"version from the release tag: {ver} -> {port_version(tv, target)}"
    return ver, ""


def resolve_port(ga, spec, target, checkouts):
    repo = spec["repo"]
    stem = spec["asset"][:-4]
    co = checkouts.get(repo)
    ver, moved = release_port_version(spec, target, co)
    moved = f"; {moved}" if moved else ""
    list_err = None
    if isinstance(co, str) and is_version_tag(co, target):
        # a version branch's release (<mod>-<ver>-mc<t>): its jars are named as the build names them, often with a
        # variant (lib-1.1.9_mr.jar); read the release's actual assets rather than guessing a name
        assets, list_err = release_assets(repo, co)
        if assets is not None:
            name, why = pick_release_asset([n for n, _u in assets], spec["asset"], target)
            if not name:
                return {"missing": f"{repo}'s release {co}: {why}", "source": repo}
            url = dict(assets)[name]
            try:
                data = _get(url)
            except Exception as e:
                return {"missing": f"{repo}'s release {co}: cannot download {name} ({e})", "source": repo}
            install_m2(ga, ver, data)
            sha = hashlib.sha256(data).hexdigest()
            return {"to": f"{ga}:{ver}", "pin": f"{pinned_url(url)} {sha}",
                    "source": f"{repo} release {co}: {name} (sha256 {sha[:16]}…){moved}"}
    if isinstance(co, str) and not is_version_tag(co, target):
        return {"missing": f"{repo}'s release {co} is not a version branch's release for {target} (a tag ending "
                           f"-mc{target})", "source": repo}
    if isinstance(co, str):         # a version branch's release whose asset list could not be read: the jar by name
        url = f"https://github.com/{repo}/releases/download/{co}/{stem}-mc{target}.jar"
        try:
            data = _get(url)
        except Exception:
            url = f"https://github.com/{repo}/releases/download/{co}/{spec['asset']}"
            try:
                data = _get(url)
            except Exception as e2:
                return {"missing": f"{repo}'s release {co} has neither {stem}-mc{target}.jar nor {spec['asset']} ({e2})"
                                   + (f"; and {list_err}" if list_err else ""), "source": repo}
        install_m2(ga, ver, data)
        sha = hashlib.sha256(data).hexdigest()
        return {"to": f"{ga}:{ver}", "pin": f"{pinned_url(url)} {sha}",
                "source": f"{repo} release {co}: {url.rsplit('/', 1)[1]} (sha256 {sha[:16]}…){moved}"}
    if not co:
        return {"missing": f"no --port-checkout {repo}=DIR or --port-release {repo}@TAG to take its {target} jar from",
                "source": repo}
    if (co / ".port" / target / "branch.properties").exists():
        return checkout_jar(ga, spec, target, co, ver)
    return {"missing": f"{repo}'s checkout {co} is not on its version branch for {target} (no .port/{target}/branch.properties)",
            "source": repo}


def checkout_jar(ga, spec, target, co, ver):
    """--port-checkout of a VERSION-BRANCH sibling: never build there (its checkout is another run's). Take the jar
    that checkout already built for `target` (it must be on that branch, its build/libs holding the release asset's
    name), copy it into mavenLocal, and pin its sha256 as development only: CI cannot fetch it and the dependent's
    done check refuses it until it is re-resolved against a release (--port-release)."""
    fb = _fb()
    if fb.checkout_version(co) != target:
        return {"missing": f"{spec['repo']}'s checkout {co} is not on {fb.branch_name(target)}", "source": spec["repo"]}
    jar = co / "build/libs" / spec["asset"]
    if not jar.is_file():
        return {"missing": f"{spec['repo']}'s checkout has no {jar.relative_to(co).as_posix()} (build it there first; a "
                           "dependent never builds a sibling's checkout)", "source": spec["repo"]}
    data = jar.read_bytes()
    install_m2(ga, ver, data)
    sha = hashlib.sha256(data).hexdigest()
    head = _git(co, "rev-parse", "--short", "HEAD").stdout.strip()
    return {"to": f"{ga}:{ver}", "pin_dev": f"{sha} {spec['repo']}@{head}",
            "source": f"{spec['repo']} checkout {head}: {spec['asset']} (sha256 {sha[:16]}...) copied into mavenLocal -- "
                      "development only, re-resolve with --port-release"}


# ---------------------------------------------------------------- library first (a sibling's target must be done)

NOT_JAR = {"GATES.md", "GATES-RED.md", "COST.md", "RESIDUE.md", "STUBS.json", "REVIEW.md", "TEST-ITEMS.md", "BEHAVIOUR.json", "DEPS.md",
           "DRIFT.md", "INVENTORY.json", "INVENTORY-CHECK.json", "KNOWN-ISSUES.json"}


ROOT_RECORDS = ("README.md",)       # by path from the repository root: a README under src/ is jar content


def _not_jar(f):
    return f.rsplit("/", 1)[-1] in NOT_JAR or f in ROOT_RECORDS


def _git(co, *a):
    # GIT_OPTIONAL_LOCKS=0: `git status` must not refresh (write) the sibling's index -- another run may hold its checkout
    return subprocess.run(["git", "-C", str(co), *a], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})


def _reasons(why, more=6):
    return "; ".join(why[:more]) + (f" (+{len(why) - more} more)" if len(why) > more else "")


def library_done(repo, co, target):
    """resolve()'s check for a sibling named by --port-checkout (co a Path) or --port-release (co a tag): a version
    branch's release or checkout (a layer sibling is refused: the layer route was removed, tools/fork-kind.py)."""
    if isinstance(co, str):
        if branch_release(repo, co, target):
            return library_done_branch_release(repo, co, target)
        return False, f"{co} is not a version branch's release for {target} (no .port/{target}/branch.properties at the tag)", []
    why = _fork_kind().refuse_layer(co, "layer-deps")
    if why:
        return False, why, []
    if _fb().is_branch_fork(co, target):
        return library_done_branch(co, target)
    return False, f"{co} has no version branch for {target}", []


_FK = []


def _fork_kind():
    if not _FK:
        import importlib.util
        spec = importlib.util.spec_from_file_location("fork_kind_for_layer_deps", ROOT / "tools/fork-kind.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _FK.append(m)
    return _FK[0]


def _library_first(why):
    """The library's done reasons that block a dependent: all but the library rule's own (a dependent passing Gate C
    against the library's jar is what that rule waits for -- the dependent cannot wait for itself)."""
    fb = _fb()
    return [w for w in why if not w.startswith(fb.LIBRARY_PENDING)]


def library_done_branch(co, target):
    """A version-branch sibling checkout: tools/fork-branches.py target_done() on its neoforge-<target> branch (read
    from the branch's commit when the checkout is elsewhere), never writing. -> (done, why, notes)"""
    fb = _fb()
    why = _library_first(fb.target_done(co, target))
    if why:
        return False, f"fork-branches.py's done list says not done: {_reasons(why)}", []
    return True, f"version branch {fb.branch_name(target)} done", ["tools/fork-branches.py target_done(): done"]


def branch_release(repo, tag, target, get=None):
    """Is release `tag` of `repo` a version branch's (its tree holds .port/<target>/branch.properties)?"""
    import urllib.error
    get = get or _get
    try:
        get(f"https://raw.githubusercontent.com/{repo}/{tag}/.port/{target}/branch.properties")
        return True
    except urllib.error.HTTPError:
        return False
    except Exception:          # noqa: BLE001 -- unreachable: not a version branch's release
        return False


GIT_URL_ENV = "LAYER_DEPS_GIT_URL"          # a format with {repo} (tests: a local path); default GitHub over https


CACHE_ENV = "MMVU_CACHE_DIR"                # where library clones are cached; default ~/.mmvu/cache


def cache_dir():
    """The cache directory: $MMVU_CACHE_DIR, else ~/.mmvu/cache (the home directory as Python finds it on each OS)."""
    return pathlib.Path(os.environ.get(CACHE_ENV) or pathlib.Path.home() / ".mmvu/cache")


def portable(text):
    """`text` with this machine's paths in a form any machine reads the same (#425 item 3): a library-done answer can
    name the library's cached clone or a temporary tree, and the pre-release mark that carries it is committed (a public
    branch.properties and DEPS.md). The cache directory becomes `<mmvu-cache>`, the temporary directory `<tmp>`, the
    home directory `~`; slashes are `/`."""
    text = str(text)
    roots = []
    for p_, word in ((cache_dir(), "<mmvu-cache>"), (pathlib.Path(tempfile.gettempdir()), "<tmp>"),
                     (pathlib.Path.home(), "~")):
        for q in {p_, p_.resolve()}:
            roots += [(str(q), word), (q.as_posix(), word)]
    for frm, word in sorted({r for r in roots if len(r[0]) > 1}, key=lambda r: -len(r[0])):
        # the root where a path starts with it (not a longer name: /tmp is not /tmpx), the rest of that path with `/`
        text = re.sub(r"(?<![\w.~<>-])" + re.escape(frm) + r"(?![\w.-])([^\s;,()'\"`]*)",
                      lambda m, w=word: w + m.group(1).replace("\\", "/"), text)
    return text


def library_clone(repo):
    """A bare clone of `repo` under <cache>/git/ ($MMVU_CACHE_DIR, default ~/.mmvu/cache), fetched each call from the
    URL as it is now (a cached clone's origin is re-pointed when the URL changed): the library's history and tags,
    read without a checkout of anyone's."""
    url = os.environ.get(GIT_URL_ENV, "https://github.com/{repo}.git").format(repo=repo)
    d = cache_dir() / "git" / repo.replace("/", "__")
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if not (d / "HEAD").is_file():
        d.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["git", "clone", "-q", "--bare", url, str(d)], capture_output=True, text=True, encoding="utf-8",
                           env=env)
        if r.returncode:
            return None, f"cannot clone {url}: {r.stderr.strip()[-200:]}"
    else:
        subprocess.run(["git", "-C", str(d), "remote", "set-url", "origin", url], capture_output=True, text=True,
                       encoding="utf-8", env=env)
    r = subprocess.run(["git", "-C", str(d), "fetch", "-q", "--prune", "origin", "+refs/heads/*:refs/heads/*",
                        "+refs/tags/*:refs/tags/*"], capture_output=True, text=True, encoding="utf-8", env=env)
    if r.returncode:
        return None, f"cannot fetch {url}: {r.stderr.strip()[-200:]}"
    return d, None


def gates_at_tag(repo, tag, target):
    """The gates item of the done list (tools/fork-branches.py gates_problems: a green Gate C in .port/<t>/GATES.md at a
    commit the tag carries, nothing jar-relevant changed since) read at release `tag`. -> [] or the problems."""
    fb = _fb()
    d, err = library_clone(repo)
    if d is None:
        return [err]
    c = _git(d, "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}").stdout.strip()
    if not c:
        return [f"{repo} has no tag {tag}"]
    with tempfile.TemporaryDirectory() as t:
        root = fb.export(d, c, pathlib.Path(t) / "tree")
        return fb.gates_problems(d, root, target, c, False, fb.root_files(d, root, False), (repo, tag))


def library_prerelease(repo, tag, target, get=None, gates=None):
    """May a dependent's PRE-RELEASE pin this library release although the library's version is not done? Yes when the
    release is a version branch's, a GitHub pre-release, and its gates are green at the tag (gates_at_tag). The library
    rule waits for a dependent's Gate C on the library's jar, and that Gate C needs the jar pinned first: this is how the
    pair is built and played ("Don't exceed your dependency"); done, a full Release and promotion still need the
    library's version done. -> (ok, why)."""
    import urllib.error
    get = get or _get
    if not branch_release(repo, tag, target, get):
        return False, f"{tag} is not a version branch's release"
    tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    try:
        rel = json.loads(get(f"https://api.github.com/repos/{repo}/releases/tags/{tag}",
                             {"Authorization": f"Bearer {tok}"} if tok else None))
    except (urllib.error.URLError, OSError, ValueError) as e:
        return False, f"cannot read {repo}'s release {tag} ({e})"
    if not rel.get("prerelease"):
        return False, f"{tag} is a full Release: a full Release of a library version needs that version done"
    why = (gates or gates_at_tag)(repo, tag, target)
    if why:
        return False, f"{tag} is a pre-release, but its gates are not green: {_reasons(why)}"
    return True, f"{tag} is a pre-release with green gates (GATES.md at the tag)"


def library_done_branch_release(repo, tag, target):
    """A version-branch library's release: the same done list (tools/fork-branches.py target_done) run on the tag's
    tree with the library's own history -- so the release-side answer and the checkout's agree (issue #133, gap 1).
    -> (done, why, notes)"""
    fb = _fb()
    d, err = library_clone(repo)
    if d is None:
        return False, err, []
    c = _git(d, "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}").stdout.strip()
    if not c:
        return False, f"{repo} has no tag {tag}", []
    with tempfile.TemporaryDirectory() as t:
        root = fb.export(d, c, pathlib.Path(t) / "tree")
        # (repo, tag): the gate record is THIS release's, and a refusal names it and what it lacks (issue #305)
        why = _library_first(fb.target_done(d, target, root=root, ref=c, release=(repo, tag)))
    if why:
        return False, f"its {target} at {tag} is not done: {_reasons(why)}", []
    return True, f"version branch {fb.branch_name(target)} done at {tag}", [f"release {tag} ({c[:12]})"]


# configurations that put a mod on the runtime classpath: one the manifest does not name is taken as required (fail
# closed -- a mod the jar needs at run time that silently fell off the classpath ships a broken target)
# (jarJar bundles the mod inside the jar, so it is there at run time too)
RUNTIME_CONFS = {"implementation", "api", "modImplementation", "jarJar"}


PRERELEASE_KEY = "port_jar_prerelease."     # beside port_jar.<g:a>: that pin is a library pre-release not done yet


def resolve(repo, target, checkouts, lookups=None, dry_run=False, pins=None, allow_undone=False, prereleases=None,
            kept=None, bumps=None):
    """(rows, stop). lookups overrides the network (self-check). dry_run: a sibling checkout is not built or installed
    (its row says what would be). pins: {group:module: (substitute coord, port_jar value)} the target's block already
    holds -- a released sibling's pin is kept when no --port-checkout/--port-release names it this run.
    kept: {group:module: substitute coordinate} -- the registry (CurseForge/Modrinth) pins the block already holds, each
    kept as it is with no lookup: a resolve never moves a pinned dependency by itself. bumps: {group:module: coordinate
    or None} -- the explicit --bump/--bump-all: a coordinate is pinned as given, None re-picks the newest compatible
    build (the lookup a missing pin gets); "*" in it means every registry dependency.
    A sibling named by --port-checkout or --port-release is used only when its own `target` is done (library_done:
    a green Gate C recorded in its GATES.md at the commit used, then fork-port.py's done list); else its
    row is "refused" and the resolve stops -- unless allow_undone and it is a checkout, whose row then says
    "undone" (DEPS.md records the override)."""
    lk = {"curse": resolve_curse, "modrinth": resolve_modrinth, "port": resolve_port, "cf": cf_provider,
          "mr_id": mr_project_id, "pin_jar": install_pin, "library_done": library_done,
          "prerelease": library_prerelease, **(lookups or {})}
    pins = pins or {}
    mpath = repo / ".github/port-install.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else None
    roles = manifest_roles(manifest)
    ports = fork_port_deps(repo, checkouts)     # every Port CI workflow: one per mod of a repository of several
    deps = fork_gradle_deps(repo)               # the root build.gradle and each mod folder's
    deps += workflow_only(ports, deps)          # a --dep-jar no build names: a port row all the same
    kept, bumps = kept or {}, bumps or {}
    regs = [f"{d['group']}:{d['module']}" for d in deps if d["kind"] in ("curse", "modrinth")]
    # CurseForge is asked only when some dependency is looked up (a resolve that keeps every pin needs no network)
    cf = lk["cf"]() if any(pin_choice(ga, kept, bumps)[0] in ("lookup", "bump") for ga in regs if ga not in ports) else None
    cache, ids, rows, missing_required, refused = {}, {}, [], [], []
    for d in deps:
        ga = f"{d['group']}:{d['module']}"
        row = dict(d)
        unnamed = "required" if manifest is None or d["conf"] in RUNTIME_CONFS else "build-only"
        if ga in ports:
            spec = ports[ga]
            row["role"] = roles.get(f"port:{spec['repo']}", "required")
            pin = pins.get(ga)
            co = checkouts.get(spec["repo"])
            # the version a --port-release tag carries (#393); with no sibling named this run, the tag of the release the
            # kept pin downloads from, so an earlier re-pin to a newer tag is kept, not dropped
            kept_tag = re.search(r"/releases/download/([^/\s]+)/", (pin or ("", ""))[1] or "") if co is None else None
            ver = f"{ga}:{release_port_version(spec, target, co if co is not None else (kept_tag.group(1) if kept_tag else None))[0]}"
            if co is not None:
                # library first: the dependent's target T builds only against a library T that is done
                done, why, notes = lk["library_done"](spec["repo"], co, target)
                pre = lk["prerelease"](spec["repo"], co, target) if not done and isinstance(co, str) else (False, "")
                was = (prereleases or {}).get(ga)
                if (not done and not pre[0] and was and isinstance(co, str) and pin and pin[0] == ver
                        and f"/releases/download/{co}/" in pin[1] and pre[1].startswith("cannot read")):
                    # the same release, already pinned as a library pre-release with green gates, re-named by a setup's
                    # re-resolve whose session cannot read GitHub's release API: the earlier check stands, said so
                    print(f"layer-deps: {target} {ga}: {co} kept as the library pre-release it was pinned as (the pin is "
                          f"unchanged; this run could not re-check it: {pre[1]})")
                    pre = (True, None)
                if not done and isinstance(co, pathlib.Path) and allow_undone:
                    row["undone"] = why
                elif not done and pre[0]:
                    # a dependent's pre-release may pin the library's pre-release; DEPS.md marks it, and the dependent's
                    # version is not done until the library's is (it publishes only with that library release published)
                    row["prerelease"] = portable(was if pre[1] is None else f"{pre[1]}; its {target} is not done: {why}")
                    row["library"] = portable(f"{target} NOT done, pre-release pinned: {pre[1] or was}")
                elif not done:
                    row.update({"refused": f"{spec['repo']}'s {target} target is not done: {why}", "source": spec["repo"]})
                    refused.append(f"{ga} ({row['refused']})")
                    rows.append(row)
                    continue
                else:
                    row["library"] = portable("; ".join([f"{target} done: {why}"] + notes))
            if spec["repo"] not in checkouts and pin and pin[0] == ver and pin[1]:
                # pinned by an earlier `resolve --port-release`, and nothing this run names the sibling: keep the pin
                row.update({"to": ver, "pin": pin[1], "source": f"{spec['repo']}: kept the earlier --port-release pin"})
                if (prereleases or {}).get(ga):
                    # a kept pin keeps what it was: a library pre-release whose version was not done when it was pinned
                    row["prerelease"] = portable(prereleases[ga])
                if not dry_run:
                    # the pin alone serves CI (the version's workflow pins it); put the jar into this machine's
                    # mavenLocal too, so a fresh checkout's compile resolves the substitute -- a sha256-checked download
                    ok, msg = lk["pin_jar"](ga, ver.split(":", 2)[2], pin[1])
                    row["source"] += f"; {msg}" if ok else f"; NOT installed into mavenLocal: {msg}"
            elif dry_run and isinstance(checkouts.get(spec["repo"]), str):
                tv, moved = release_port_version(spec, target, checkouts[spec["repo"]])
                row.update({"to": f"{ga}:{tv}", "source": f"{spec['repo']}: would fetch release "
                            f"{checkouts[spec['repo']]}'s asset for {spec['asset']}, pin and install it (dry run)"
                            + (f"; {moved}" if moved else "")})
            elif dry_run and isinstance(checkouts.get(spec["repo"]), pathlib.Path):
                co = checkouts[spec["repo"]]
                row.update({"to": ver, "source": f"{spec['repo']}: would copy {co}'s built {spec['asset']} (version "
                                                 f"branch {target}; development only) into mavenLocal (dry run)"}
                           if (co / ".port" / target / "branch.properties").exists()
                           else {"missing": f"{spec['repo']} has no {target} version branch checked out", "source": spec["repo"]})
            else:
                row.update(lk["port"](ga, spec, target, checkouts))
            if row.get("library") and row.get("to"):
                row["source"] = f"{row.get('source', '')}; library {row['library']}"
        elif d["kind"] in ("curse", "modrinth") and pin_choice(ga, kept, bumps)[0] in ("keep", "to"):
            # pinned already (kept as it is), or bumped to an exact coordinate: no lookup, the pin is the build's
            how, to = pin_choice(ga, kept, bumps)
            was = deps_md_row(repo, target, ga) if how == "keep" else None
            if was and was[3] == to:
                # the row the earlier resolve wrote for this very build: its role and source, so DEPS.md stays as it was
                row.update({"role": was[1].strip("`") or unnamed, "to": to, "source": was[4]})
            else:
                row["role"] = registry_role(d, roles, unnamed, manifest, ids, lk)
                row.update({"to": to, "source": f"bumped explicitly (--bump): {kept.get(ga, d['coord'])} -> {to}" if how == "to"
                            else f"kept the pin (a resolve never moves a pinned dependency; `--bump {ga}` moves it)"})
        elif d["kind"] == "curse":
            row["role"] = roles.get(f"cf:{d['cf_project']}", unnamed)
            row.update(lk["curse"](d, target, cf, cache))
            if pin_choice(ga, kept, bumps)[0] == "bump":
                row["source"] = f"bumped (--bump): the newest compatible build; {row.get('source', '')}"
        elif d["kind"] == "modrinth":
            # the build names a slug or an id; the manifest's cdn URL carries the id
            role = roles.get(f"mr:{d['module']}")
            if role is None and manifest is not None:
                if d["module"] not in ids:
                    ids[d["module"]] = lk["mr_id"](d["module"])
                role = roles.get(f"mr:{ids[d['module']]}") if ids[d["module"]] else None
            row["role"] = role or unnamed
            row.update(lk["modrinth"](d["module"], target, cache))
            if pin_choice(ga, kept, bumps)[0] == "bump":
                row["source"] = f"bumped (--bump): the newest compatible build; {row.get('source', '')}"
        else:
            continue
        if row.get("missing"):
            if row["role"] == "required":
                missing_required.append(f"{ga} ({row['missing']})")
            else:
                row["drop"] = f"no {target} build ({row['role']})"
        rows.append(row)
    stop = ("required dependencies with no build for " + target + ": " + "; ".join(missing_required)) if missing_required else None
    unsafe = [f"{r['group']}:{r['module']} -> {r['to']!r}" for r in rows
              if r.get("to") and r.get("kind") in ("curse", "modrinth") and not SAFE_COORD.match(r["to"])]
    if unsafe:
        # a registry's version string is the publisher's: never written into branch.properties / target.properties
        stop = "; ".join(x for x in ["coordinates holding characters a build file must not get (only A-Z a-z 0-9 . _ + : - "
                                     "are written): " + "; ".join(unsafe), stop] if x)
    if refused:
        stop = "; ".join(x for x in ["library first: sibling library targets not done: " + "; ".join(refused) +
                                      " (finish and release the library's target first; --allow-undone-library is for "
                                      "development against a --port-checkout only)", stop] if x)
    return rows, stop


def pin_choice(ga, kept, bumps):
    """What a resolve does with registry dependency `ga`: ("to", coord) bumped to an exact coordinate; ("bump", None)
    bumped to the newest compatible build (--bump GA, --bump-all); ("keep", coord) pinned already, kept as it is;
    ("lookup", None) not pinned yet: the newest compatible build, as a first resolve picks it."""
    if ga in bumps:
        return ("to", bumps[ga]) if bumps[ga] else ("bump", None)
    if "*" in bumps:
        return "bump", None
    if ga in kept:
        return "keep", kept[ga]
    return "lookup", None


def registry_role(d, roles, unnamed, manifest, ids, lk):
    """A CurseForge/Modrinth dependency's role from port-install.json (a Modrinth slug matched through its id)."""
    if d["kind"] == "curse":
        return roles.get(f"cf:{d['cf_project']}", unnamed)
    role = roles.get(f"mr:{d['module']}")
    if role is None and manifest is not None:
        if d["module"] not in ids:
            ids[d["module"]] = lk["mr_id"](d["module"])
        role = roles.get(f"mr:{ids[d['module']]}") if ids[d["module"]] else None
    return role or unnamed


def deps_md_row(repo, target, ga):
    """The cells [dependency, role, base pin, for this target, from] of `ga`'s row in the target's DEPS.md, or None: a
    kept pin takes its role and source from it, so a re-resolve that keeps every pin leaves DEPS.md as it was (and asks
    nothing of the network)."""
    md = target_dir(repo, target) / "DEPS.md"
    for line in (md.read_text(encoding="utf-8").splitlines() if md.is_file() else []):
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if len(cells) == 5 and cells[0] == f"`{ga}`":
            return cells
    return None


def current_registry_pins(repo, target):
    """{group:module: substitute coordinate} for each registry pin (a substitute. line with no port_jar pin: a CurseForge
    or Modrinth build) the target's layer-deps block holds."""
    tp = props_file(repo, target)
    text = tp.read_text(encoding="utf-8") if tp.is_file() else ""
    if BEGIN not in text or END not in text:
        return {}
    blk = text[text.index(BEGIN):text.index(END)]
    sibling = {k.replace("\\:", ":") for k in re.findall(r"(?m)^port_jar(?:_dev)?\.(.+?)=", blk)}
    return {k.replace("\\:", ":"): v for k, v in SUBSTITUTE.findall(blk) if k.replace("\\:", ":") not in sibling}


PIN_LINE = re.compile(r"(?m)^(substitute|port_jar)\.(.+?)=(.*?)\s*$")


def current_pins(repo, target):
    """{group:module: (substitute coordinate, port_jar value)} for each port_jar pin in the target's layer-deps block."""
    tp = props_file(repo, target)
    text = tp.read_text(encoding="utf-8") if tp.is_file() else ""
    if BEGIN not in text or END not in text:
        return {}
    got = {}
    for kind, k, v in PIN_LINE.findall(text[text.index(BEGIN):text.index(END)]):
        got.setdefault(k.replace("\\:", ":"), {})[kind] = v
    return {ga: (x.get("substitute"), x["port_jar"]) for ga, x in got.items() if x.get("port_jar")}


def current_prereleases(repo, target):
    """{group:module: why} for each pin of the block marked as a library pre-release (PRERELEASE_KEY); a pin the block
    does not mark but DEPS.md does (a block written before the key existed, or by hand) is taken from DEPS.md's
    "Library pre-release" line -- a re-resolve that keeps the pin keeps the mark (weekly round 2026-10-19: each
    fork-port.py setup's re-resolve dropped it, and the dependent read done)."""
    tp = props_file(repo, target)
    text = tp.read_text(encoding="utf-8") if tp.is_file() else ""
    if BEGIN not in text or END not in text:
        return {}
    got = {k.replace("\\:", ":"): v for k, v in
           re.findall(r"(?m)^" + re.escape(PRERELEASE_KEY) + r"(.+?)=(.*?)\s*$", text[text.index(BEGIN):text.index(END)])}
    md = target_dir(repo, target) / "DEPS.md"
    for ga, why in re.findall(re.escape(PRERELEASE_MARK) + r" `([^`]+)` is pinned to a library pre-release whose \S+ is "
                              r"not done \((.*?)\)\. This version may cut",
                              md.read_text(encoding="utf-8") if md.is_file() else ""):
        got.setdefault(ga, why)
    return got


def write(repo, target, rows, stop):
    t = target_dir(repo, target)
    if not t.is_dir():
        return False
    (t / "DEPS.md").write_text(render_md(target, rows, stop), encoding="utf-8")
    if stop:
        return True
    p = props_file(repo, target)
    p.write_text(splice(p.read_text(encoding="utf-8"), render_block(rows)), encoding="utf-8")
    return True


def move_library_line(repo, target, rows, name, tag):
    """The freeze's record of a library release (`library.<owner/repo>=TAG` in branch.properties, fork-port.py
    freeze_upstream) moved to `tag` when this resolve pinned that release (#425 item 2: a re-pin left it at the old
    release, and the next freeze refused, or kept the old library, until it was re-run with --library). Only an existing
    line moves (a branch that never froze the library gets none), and only when a row's pin is that release.
    -> "library.<name>=<tag>" when the line moved, else None."""
    if not any(f"/{name}/releases/download/{tag}/".lower() in str(r.get("pin") or "").lower() for r in rows):
        return None                      # a slug's case is GitHub's choice: compared without it
    p = props_file(repo, target)
    text = p.read_text(encoding="utf-8")
    pat = re.compile(r"(?m)^(library\.(?i:" + re.escape(name) + r")[ \t]*=[ \t]*)(\S*)[ \t]*$")
    m = pat.search(text)
    if not m or m.group(2) == tag:
        return None
    p.write_text(text[:m.start()] + m.group(1) + tag + text[m.end():], encoding="utf-8")
    return f"library.{name}={tag}"


def parse_bumps(specs, bump_all, deps):
    """--bump DEP[=COORD|=VERSION] (repeatable) and --bump-all -> {group:module: coordinate or None}, "*" for all. DEP is
    a group:module, a module or a CurseForge slug the build pins; VERSION alone keeps the pinned group:module. Raises
    ValueError naming a DEP the build does not pin."""
    out = {"*": None} if bump_all else {}
    for spec in specs or []:
        dep, _, ver = spec.partition("=")
        hit = [d for d in deps if dep in (f"{d['group']}:{d['module']}", d["module"])
               or (d["kind"] == "curse" and re.fullmatch(re.escape(dep) + r"-\d+", d["module"]))]
        if len(hit) != 1:
            raise ValueError(f"--bump {spec}: " + ("names more than one dependency" if hit else
                             "no CurseForge or Modrinth dependency of that name in build.gradle (one of: "
                             + ", ".join(f"{d['group']}:{d['module']}" for d in deps) + ")"))
        ga = f"{hit[0]['group']}:{hit[0]['module']}"
        out[ga] = (ver if ver.count(":") >= 2 else f"{ga}:{ver}") if ver else None
        if out[ga] and not SAFE_COORD.match(out[ga]):
            raise ValueError(f"--bump {spec}: {out[ga]!r} holds characters a build file must not get (only A-Z a-z 0-9 . _ "
                             "+ : - are written)")
    return out


def set_neoforge(repo, target, to, say=print):
    """Move the version's NeoForge to `to` (a build of the same Minecraft line): gradle.properties' neo_version and, on
    a version branch, .port/<target>/branch.properties' prop.neo_version, every other byte kept. -> 0, or 2 refused."""
    repo = pathlib.Path(repo)
    nl = neo_line(to) if SAFE_COORD.match(to or "") else None
    if not nl or nl[0] != target:
        say(f"layer-deps: --neoforge {to}: not a NeoForge build for Minecraft {target}"); return 2
    done = []
    for rel, key in (("gradle.properties", "neo_version"), (f".port/{target}/branch.properties", "prop.neo_version")):
        f = repo / rel
        if not f.is_file():
            continue
        with open(f, encoding="utf-8", newline="") as fh:
            text = fh.read()
        new, n = re.subn(r"(?m)^(" + re.escape(key) + r"\s*=\s*)[^\r\n]*", lambda m: m.group(1) + to, text, count=1)
        if n:
            with open(f, "w", encoding="utf-8", newline="") as fh:
                fh.write(new)
            done.append(rel)
    if not done:
        say(f"layer-deps: --neoforge {to}: no neo_version key in gradle.properties"); return 2
    say(f"layer-deps: NeoForge at {target} -> {to} ({', '.join(done)})")
    return 0


def cmd_resolve(a):
    repo = pathlib.Path(a.repo).resolve()
    why = _fork_kind().refuse_layer(repo, "layer-deps")
    if why:
        print(why); return 2
    if getattr(a, "neoforge", None) and not a.dry_run and set_neoforge(repo, a.target, a.neoforge):
        return 2
    if not branch_target(repo, a.target):
        if getattr(a, "bump", None) or getattr(a, "bump_all", False):
            return cmd_bump_single(repo, a.target, a.bump, a.bump_all, a.dry_run)
        if getattr(a, "neoforge", None):      # a NeoForge move alone (a dependent's, round.py implied_neo_bumps): done
            return 0
        print(f"layer-deps: the checkout is not version branch {a.target} (a single-version fork has nothing to resolve; "
              "its pins are build.gradle's, moved only by --bump)")
        return 2
    try:
        # two mods' workflows pinning one library differently: refused before anything -- unless this run re-pins that
        # library (--port-release / --port-checkout), which moves both to its one new release
        fork_port_deps(repo, [s.partition("@")[0] for s in getattr(a, "port_release", [])]
                       + [s.partition("=")[0] for s in a.port_checkout])
        bumps = parse_bumps(getattr(a, "bump", []), getattr(a, "bump_all", False),
                            [d for d in fork_gradle_deps(repo) if d["kind"] in ("curse", "modrinth")])
    except ValueError as e:
        print(f"layer-deps: {e}"); return 2
    checkouts = {}
    for s in a.port_checkout:
        k, _, v = s.partition("=")
        if not v:
            print(f"layer-deps: --port-checkout must be owner/repo=DIR, got {s!r}"); return 2
        checkouts[k] = pathlib.Path(v).expanduser().resolve()
    for s in getattr(a, "port_release", []):
        k, _, v = s.partition("@")
        if not v or not re.fullmatch(r"[\w.-]+/[\w.-]+", k) or not re.fullmatch(r"[\w.+-]+", v):
            print(f"layer-deps: --port-release must be owner/repo@TAG, got {s!r}"); return 2
        checkouts[k] = v
    rows, stop = resolve(repo, a.target, checkouts, dry_run=a.dry_run, pins=current_pins(repo, a.target),
                         allow_undone=getattr(a, "allow_undone_library", False),
                         prereleases=current_prereleases(repo, a.target), kept=current_registry_pins(repo, a.target),
                         bumps=bumps)
    for r in rows:
        state = ("-> " + r["to"]) if r.get("to") else ("DROPPED " + r["drop"]) if r.get("drop") else \
                ("REFUSED " + r["refused"]) if r.get("refused") else ("MISSING " + r.get("missing", ""))
        print(f"layer-deps: {a.target} {r['group']}:{r['module']} [{r['role']}] {state}")
        if r.get("library"):
            print(f"layer-deps: {a.target} {r['group']}:{r['module']}: library {r['library']}")
        if r.get("undone"):
            print(f"layer-deps: {a.target} {r['group']}:{r['module']}: LIBRARY NOT DONE, used anyway "
                  f"(--allow-undone-library, recorded in DEPS.md): {r['undone']}")
        if r.get("prerelease"):
            print(f"layer-deps: {a.target} {r['group']}:{r['module']}: LIBRARY PRE-RELEASE, not done: pinned for the "
                  f"pair a person plays (recorded in DEPS.md; not done until the library's {a.target} is, published only "
                  f"with that library release published): "
                  f"{r['prerelease']}")
    wrote = False if a.dry_run else write(repo, a.target, rows, stop)
    if wrote and not stop:
        for s in getattr(a, "port_release", []):
            moved = move_library_line(repo, a.target, rows, *s.partition("@")[::2])
            if moved:
                print(f"layer-deps: {a.target}: the freeze's {moved} (branch.properties) moved with the re-pin")
    n_sub, n_drop = sum(1 for r in rows if r.get("to")), sum(1 for r in rows if r.get("drop"))
    if stop:
        print(f"layer-deps: STOP {stop}")
        return EXIT_UNDONE if any(r.get("refused") for r in rows) else EXIT_REQUIRED
    print(f"layer-deps: {a.target}: {n_sub} substituted, {n_drop} dropped" + (", written" if wrote else ", not written"))
    return 0


# ---------------------------------------------------------------- explicit dependency updates (every kind of fork)
#
# A resolve never moves a pinned dependency (above); moving one is explicit: `resolve --bump DEP[=VERSION]` /
# `--bump-all`. The same rule holds on a single-version fork, whose pins are build.gradle's own coordinates (or the
# gradle.properties key a coordinate's version reads): there --bump rewrites that coordinate, and nothing else moves it.
# `updates` (and tools/weekly-plan.py's plan) lists, per Minecraft version a fork builds, each pinned CurseForge/Modrinth
# dependency that has a newer compatible build -- what a bump would take -- with the reason a person should look first:
# an alpha or beta, a major-version jump, a build that drops a Minecraft version the fork builds, or a provider switch.

def read_props_text(text):
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "!")) and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def build_pins(build_text, props_text=""):
    """[{group, module, version, coord, kind, conf, src}] for each CurseForge/Modrinth coordinate build.gradle pins -- a
    literal one (src "literal"), or one whose version is a whole gradle.properties key (`${key}`/`$key`, src "prop:<key>",
    expanded). What a single-version fork builds against, and what --bump rewrites."""
    props = read_props_text(props_text)
    out, seen = [], set()
    for ln in strip_comments(build_text or "").splitlines():
        m = DEP_LINE.match(ln)
        if not m:
            continue
        parts = m.group(2).split(":")
        if len(parts) < 3 or parts[0] not in ("curse.maven", "maven.modrinth") or (parts[0], parts[1]) in seen:
            continue
        src = "literal"
        if "$" in parts[2]:
            km = re.fullmatch(r"\$\{?([\w.]+)\}?", parts[2])
            if not km or km.group(1) not in props or "$" in parts[0] + parts[1]:
                continue
            parts[2], src = props[km.group(1)], f"prop:{km.group(1)}"
        seen.add((parts[0], parts[1]))
        d = {"conf": m.group(1), "group": parts[0], "module": parts[1], "version": parts[2],
             "coord": ":".join(parts[:3]), "kind": "curse" if parts[0] == "curse.maven" else "modrinth", "src": src,
             "raw": m.group(2)}
        if d["kind"] == "curse":
            cm = re.fullmatch(r"(.+)-(\d+)", parts[1])
            if not cm:
                continue
            d["cf_project"] = cm.group(2)
        out.append(d)
    return out


def version_pins(build_text, props_text, branch_props_text=""):
    """{group:module: coordinate} the build of one Minecraft version uses: build.gradle's registry pins, each replaced by
    the version's layer-deps block substitute (a version branch's branch.properties) and left out when the block excludes
    it; a sibling port's pins (port_jar.) are not registry pins."""
    pins = {f"{d['group']}:{d['module']}": d["coord"] for d in build_pins(build_text, props_text)}
    text = branch_props_text or ""
    if BEGIN in text and END in text:
        blk = text[text.index(BEGIN):text.index(END)]
        sibling = {k.replace("\\:", ":") for k in re.findall(r"(?m)^port_jar(?:_dev)?\.(.+?)=", blk)}
        for k, v in SUBSTITUTE.findall(blk):
            ga = k.replace("\\:", ":")
            if ga not in sibling and v.split(":")[0] in ("curse.maven", "maven.modrinth"):
                pins[ga] = v
        for k in re.findall(r"(?m)^exclude\.(.+?)=", blk):
            pins.pop(k.replace("\\:", ":"), None)
    return pins


def pin_roles(build_text, props_text, manifest_text, lk=None):
    """{group:module: role} of build.gradle's registry pins, as resolve gives them (port-install.json's role, else
    "required" for an implementation/api/jarJar one or with no manifest, "build-only" for a compileOnly/runtimeOnly one
    it does not name): what the weekly plan sorts its dependency boxes by -- "required" (players install it) or a
    dev-time one ("extra", "build-only"). An unreadable manifest is no manifest (every dependency required)."""
    try:
        manifest = json.loads(manifest_text) if (manifest_text or "").strip() else None
    except ValueError:
        manifest = None
    roles, ids = manifest_roles(manifest), {}
    lk = {"mr_id": mr_project_id, **(lk or {})}
    out = {}
    for d in build_pins(build_text, props_text):
        unnamed = "required" if manifest is None or d["conf"] in RUNTIME_CONFS else "build-only"
        out[f"{d['group']}:{d['module']}"] = registry_role(d, roles, unnamed, manifest, ids, lk)
    return out


def _major(name, mcs):
    """The first number of a build's own version (its name with the Minecraft versions and loader words taken out)."""
    s = name or ""
    for mc in sorted({x for v in mcs for x in (v, ".".join(v.split(".")[:2]))}, key=len, reverse=True):
        s = re.sub(r"(?<![\d.])" + re.escape(mc) + r"(?![\d])", " ", s)
    s = re.sub(r"(?i)neoforge|forge|fabric|quilt|\bmc", " ", s)
    m = re.search(r"(?<![\w.])v?(\d+)(?:\.\d+)+", s) or re.search(r"(?<![\w.])v?(\d+)(?![\w])", s)
    return int(m.group(1)) if m else None


def mr_version_of_sha1(sha1):
    """The Modrinth version whose file has this sha1, as mr_files() rows have it, or None."""
    try:
        v = json.loads(_get(f"{MODRINTH}/version_file/{sha1}?algorithm=sha1"))
    except Exception:
        return None
    return {"project": v.get("project_id"), "id": v["id"], "mcs": v.get("game_versions", []), "loaders": v.get("loaders", []),
            "channel": v.get("version_type"), "date": v.get("date_published"), "name": v.get("version_number")}


def _candidate_files(coord, mc, lk=None, cache=None):
    """(the project's builds, the pinned build or None, coordinate maker, provider switch?) of a pinned registry
    coordinate, for Minecraft `mc`. Raises LookupError when it cannot tell."""
    lk = {"mr_files": mr_files, "cf": cf_provider, "cf_files": cf_files, "mr_sha1": mr_version_of_sha1,
          "curse_jar": lambda m, v: _get(f"{CURSEMAVEN}/{m}/{v}/{m}-{v}.jar"), **(lk or {})}
    cache = {} if cache is None else cache
    g, m, v = (coord.split(":") + ["", ""])[:3]
    switch = False
    if g == "maven.modrinth":
        files = cache.get(("mr", m)) or lk["mr_files"](m)
        cache[("mr", m)] = files
        cur = next((f for f in files if v in (f.get("id"), f.get("name"))), None)
        style = "name" if cur and v == cur.get("name") and v != cur.get("id") else "id"
        mk = lambda f: f"maven.modrinth:{m}:{f[style]}"
    elif g == "curse.maven":
        pid = (re.fullmatch(r"(.+)-(\d+)", m) or [None, None, None])[2]
        if not pid:
            raise LookupError(f"{coord}: not a cursemaven coordinate")
        cf = cache.get("cf", False)
        if cf is False:
            cf = cache["cf"] = lk["cf"]()
        if cf is not None:
            files = cache.get(("cf", pid, mc)) or lk["cf_files"](cf, pid, mc)
            cache[("cf", pid, mc)] = files
            cur = next((f for f in files if f.get("id") == v), None)
            mk = lambda f: f"curse.maven:{m}:{f['id']}"
        else:
            # no CURSEFORGE_API_KEY (the plan workflow has no secrets): the pinned jar's sha1 on Modrinth, as resolve does
            cur = lk["mr_sha1"](hashlib.sha1(lk["curse_jar"](m, v)).hexdigest())
            if not cur:
                raise LookupError("the pinned CurseForge file is not on Modrinth and CURSEFORGE_API_KEY is not set")
            files = cache.get(("mr", cur["project"])) or lk["mr_files"](cur["project"])
            cache[("mr", cur["project"])] = files
            mk, switch = (lambda f, p=cur["project"]: f"maven.modrinth:{p}:{f['id']}"), True
    else:
        raise LookupError(f"{coord}: not a CurseForge or Modrinth coordinate")
    return files, cur, mk, switch


def update_candidate(coord, mc, lk=None, cache=None):
    """(current build, newer build, its coordinate, provider switch?) for a pinned registry coordinate at Minecraft `mc`:
    the newest compatible build published after the pinned one (release first, then beta, then alpha, as pick() picks);
    newer None when there is none. Raises LookupError when it cannot tell (the plan says "could not check")."""
    files, cur, mk, switch = _candidate_files(coord, mc, lk, cache)
    if cur is None:
        raise LookupError(f"the pinned build {coord.split(':')[-1]} is not among the project's builds")
    newer = [f for f in files if (f.get("date") or "") > (cur.get("date") or "") and f.get("id") != cur.get("id")]
    new = pick(newer, mc)
    return cur, new, (mk(new) if new else None), switch


def restore_candidate(coord, mc, lk=None, cache=None):
    """(build, its coordinate, provider switch?) for a dependency a version DROPPED (no build for `mc` when it was
    resolved; `coord` is the authors' base pin): the build pick() takes for `mc` now, or (None, None, switch). Raises
    LookupError when it cannot tell."""
    files, _cur, mk, switch = _candidate_files(coord, mc, lk, cache)
    new = pick(files, mc)
    return new, (mk(new) if new else None), switch


def dropped_pins(build_text, props_text, branch_props_text=""):
    """{group:module: the authors' base coordinate} of each registry dependency a version's layer-deps block excludes
    (DEPS.md "dropped: no <v> build"): what the weekly plan re-checks for a build that has appeared since."""
    base = {f"{d['group']}:{d['module']}": d["coord"] for d in build_pins(build_text, props_text)}
    text = branch_props_text or ""
    if BEGIN not in text or END not in text:
        return {}
    blk = text[text.index(BEGIN):text.index(END)]
    out = {}
    for k in re.findall(r"(?m)^exclude\.(.+?)=", blk):
        ga = k.replace("\\:", ":")
        if ga in base:
            out[ga] = base[ga]
    return out


SAFE_COORD = re.compile(r"^[A-Za-z0-9._+:-]+$")     # what a coordinate may hold to be written into a command (and a box)


def dependency_updates(pins_by_mc, lk=None, dropped_by_mc=None, neo_by_mc=None):
    """{"rows": [{"id", "mc", "ga", "from", "to", "from_name", "to_name", "channel", "default", "why"}],
    "unchecked": [{"mc", "ga", "coord", "why"}], "checked": n} for {mc: {group:module: coordinate}}. A row is ticked
    (default) unless the newer build is an alpha or beta, a major-version jump, drops a Minecraft version the fork builds
    that the pinned build serves, or switches provider. A lookup that fails is listed unchecked, never raised.
    dropped_by_mc ({mc: {group:module: base coordinate}}, dropped_pins): a dependency a version dropped that has a build
    for it now is a "restore" row (restore: True), never ticked by default -- bringing an integration back is a port of
    its code, the owner's call."""
    built = sorted(pins_by_mc, key=lambda v: tuple(int(x) for x in re.findall(r"\d+", v)))
    rows, unchecked, n, cache = [], [], 0, {}
    # the requirement check reads each newer build's jar: with real lookups (lk None), or a stand-in that supplies one
    if lk is not None and "jar_reqs" not in lk and "get" not in lk:
        neo_by_mc = None
    for mc in built:
        for ga, coord in sorted(pins_by_mc[mc].items()):
            n += 1
            try:
                if not SAFE_COORD.match(coord) or not SAFE_COORD.match(ga):
                    raise LookupError("the pinned coordinate holds characters a command must not carry")
                cur, new, to, switch = update_candidate(coord, mc, lk, cache)
                if to is not None and not SAFE_COORD.match(to):
                    # a registry version string is the publisher's: `$(...)` or a backtick would run in the round's
                    # --bump command (with its push credentials), so it is never offered
                    raise LookupError("the newer build's version holds characters a command must not carry "
                                      "(only A-Z a-z 0-9 . _ + : - are taken): bump it by hand if it is right")
            except Exception as e:      # noqa: BLE001 -- fail soft: "could not check", the plan goes on
                unchecked.append({"mc": mc, "ga": ga, "coord": coord if SAFE_COORD.match(coord) else "",
                                  "why": str(e)[:200] or type(e).__name__})
                continue
            if not new:
                continue
            why = []
            if new.get("channel") in ("alpha", "beta"):
                why.append(f"a {new['channel']}")
            a, b = _major(cur.get("name"), cur.get("mcs", []) + new.get("mcs", [])), \
                _major(new.get("name"), cur.get("mcs", []) + new.get("mcs", []))
            if a is not None and b is not None and b > a:
                why.append(f"a major-version jump ({cur.get('name')} -> {new.get('name')})")
            gone = [v for v in built if v in cur.get("mcs", []) and v not in new.get("mcs", [])]
            if gone:
                why.append(f"drops Minecraft {', '.join(gone)}, which the fork builds and the pinned build serves")
            if switch:
                why.append("found on Modrinth by the CurseForge jar's sha1 (no CURSEFORGE_API_KEY): the bump switches the "
                           "pin to a Modrinth coordinate")
            rows.append({"id": f"D{len(rows) + 1}", "mc": mc, "ga": ga, "from": coord, "to": to,
                         "from_name": cur.get("name"), "to_name": new.get("name"), "channel": new.get("channel"),
                         "default": not why, "why": "; ".join(why)})
            if neo_by_mc is not None:
                bump_requirements(rows[-1], neo_by_mc.get(mc), lk)
    for mc in sorted(dropped_by_mc or {}, key=lambda v: tuple(int(x) for x in re.findall(r"\d+", v))):
        for ga, coord in sorted(dropped_by_mc[mc].items()):
            n += 1
            try:
                if not SAFE_COORD.match(coord) or not SAFE_COORD.match(ga):
                    raise LookupError("the pinned coordinate holds characters a command must not carry")
                new, to, switch = restore_candidate(coord, mc, lk, cache)
                if to is not None and not SAFE_COORD.match(to):
                    raise LookupError("the build's version holds characters a command must not carry "
                                      "(only A-Z a-z 0-9 . _ + : - are taken): restore it by hand if it is right")
            except Exception as e:      # noqa: BLE001 -- fail soft
                unchecked.append({"mc": mc, "ga": ga, "coord": coord if SAFE_COORD.match(coord) else "",
                                  "why": f"dropped at {mc}: " + (str(e)[:200] or type(e).__name__)})
                continue
            if not new:
                continue
            why = [f"restore: dropped at {mc} (no build when it was resolved; DEPS.md), a build exists now -- if ticked, "
                   "the dependency is pinned again and its integration code has to compile, be ported and reviewed"]
            if new.get("channel") in ("alpha", "beta"):
                why.append(f"a {new['channel']}")
            if switch:
                why.append("found on Modrinth by the CurseForge jar's sha1 (no CURSEFORGE_API_KEY): a Modrinth coordinate")
            rows.append({"id": f"D{len(rows) + 1}", "mc": mc, "ga": ga, "from": coord, "to": to, "restore": True,
                         "from_name": "dropped", "to_name": new.get("name"), "channel": new.get("channel"),
                         "default": False, "why": "; ".join(why)})
            if neo_by_mc is not None:
                bump_requirements(rows[-1], neo_by_mc.get(mc), lk)
    return {"rows": rows, "unchecked": unchecked, "checked": n}


def jar_requirements(jar):
    """[{"mod", "range", "required"}] the jar's META-INF/neoforge.mods.toml (else mods.toml) declares in its
    [[dependencies.<id>]] tables: what that build needs at run time, NeoForge's own minimum included."""
    import io, zipfile
    with zipfile.ZipFile(io.BytesIO(jar)) as z:
        names = set(z.namelist())
        name = next((n for n in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml") if n in names), None)
        text = z.read(name).decode("utf-8", "replace") if name else ""
    out, cur = [], None
    for ln in text.splitlines():
        s = ln.split("#", 1)[0].strip() if not ln.strip().startswith('"') else ln.strip()
        if s.startswith("[["):
            cur = {"mod": None, "range": "", "required": True} if s.startswith("[[dependencies.") else None
            if cur is not None:
                out.append(cur)
            continue
        if s.startswith("["):
            cur = None
            continue
        m = re.match(r'(\w+)\s*=\s*"([^"]*)"', s) or re.match(r"(\w+)\s*=\s*(\w+)", s)
        if cur is not None and m:
            k, v = m.group(1), m.group(2)
            if k == "modId":
                cur["mod"] = v
            elif k == "versionRange":
                cur["range"] = v
            elif k == "type":
                cur["required"] = v.lower() == "required"
            elif k == "mandatory":
                cur["required"] = v.lower() == "true"
    return [d for d in out if d["mod"]]


def range_floor(rng):
    """The lowest version a Maven range admits ("[26.3.0.97,)" -> "26.3.0.97"), or None when it has no lower bound."""
    m = re.match(r"\s*[\[(]\s*([^,\])]*)", rng or "")
    v = (m.group(1).strip() if m else (rng or "").strip()) or None
    return v if v and SAFE_COORD.match(v) else None


def _vkey(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def coord_jar(coord, lk=None):
    """The jar bytes of a CurseForge (curse.maven) or Modrinth (maven.modrinth) coordinate."""
    lk = lk or {}
    p = coord.split(":")
    if coord.startswith("maven.modrinth:") and len(p) == 3:
        v = json.loads((lk.get("get") or _get)(f"{MODRINTH}/version/{p[2]}"))
        f = next((x for x in v.get("files", []) if x.get("primary")), (v.get("files") or [None])[0])
        if not f:
            raise LookupError(f"{coord}: the Modrinth version lists no file")
        return (lk.get("get") or _get)(f["url"])
    if coord.startswith("curse.maven:") and len(p) == 3:
        return (lk.get("get") or _get)(f"{CURSEMAVEN}/{p[1]}/{p[2]}/{p[1]}-{p[2]}.jar")
    raise LookupError(f"{coord}: not a CurseForge or Modrinth coordinate")


_NEO_NEWEST = {}


def neo_newest(mc):
    """The newest stable NeoForge build for Minecraft `mc` on the NeoForge maven (tools/neoversion.py newest_stable), or None."""
    if "all" not in _NEO_NEWEST:
        xml = _get("https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml").decode("utf-8")
        _NEO_NEWEST["all"] = newest_stable(xml)
    return _NEO_NEWEST["all"].get(mc)


def bump_requirements(row, neo_now, lk=None):
    """What the newer build of a bump row needs beyond it (keep-current: a ticked bump never stops the round on a
    requirement nobody saw -- weekly round 2026-11-18: a Curios build needing NeoForge 26.3.0.97 on a branch at .76).
    Fills row["neo"] = {"from", "needs", "to"} when it needs a newer NeoForge than `neo_now` (to: the build it needs,
    which the same box moves to -- the newest stable build of that line only when the floor names no build of it; None
    when no build meets it, and the row is then not ticked by default) and row["requires"] with its other required mods and their ranges, for the owner to read. A jar that
    cannot be read leaves row["requires_unchecked"] with why; nothing is raised."""
    lk = lk or {}
    try:
        reqs = (lk.get("jar_reqs") or (lambda c: jar_requirements(coord_jar(c, lk))))(row["to"])
    except Exception as e:      # noqa: BLE001 -- fail soft: the box is offered as before, said unchecked
        row["requires_unchecked"] = str(e)[:160] or type(e).__name__
        return row
    neo = next((d for d in reqs if d["mod"] == "neoforge" and d["required"]), None)
    floor = range_floor(neo["range"]) if neo else None
    if floor and neo_now and _vkey(floor) > _vkey(neo_now):
        # the move is to the build the jar asks for, not the newest: the smallest change that meets it (weekly round
        # 2026-11-18: the newest 26.3 build, .113, also refuses a wildcard Entity access transformer that .101 starts)
        newest = (lk.get("neo_newest") or neo_newest)(row["mc"])
        ok = bool(newest) and SAFE_COORD.match(newest) and _vkey(newest) >= _vkey(floor)
        to = floor if ok and (neo_line(floor) or [None])[0] == row["mc"] else newest
        row["neo"] = {"from": neo_now, "needs": floor, "to": to if ok else None}
        if not ok:
            row["default"] = False
            row["why"] = "; ".join(x for x in (row.get("why"), f"needs NeoForge {floor} or newer and no NeoForge build "
                                                f"for {row['mc']} meets it yet") if x)
    other = [f"{d['mod']} {d['range']}".strip() for d in reqs
             if d["required"] and d["mod"] not in ("neoforge", "minecraft", "java")]
    if other:
        row["requires"] = other
    return row


def bump_command(mc, ga, to, checkout="<checkout of neoforge-{mc}>", neo=None):
    """The one command that applies a bump, the same for every kind of fork; `neo`, a NeoForge version the bump's build
    needs, moves the version's NeoForge in the same command (resolve --neoforge)."""
    import shlex
    return (f"python3 tools/layer-deps.py resolve --repo {shlex.quote(checkout.format(mc=mc))} --target {shlex.quote(mc)} "
            f"--bump {shlex.quote(f'{ga}={to}')}" + (f" --neoforge {shlex.quote(neo)}" if neo else ""))


def _mask_comments(text):
    """`text` with every comment character (// to the end of the line, /* ... */) turned into a space, string literals
    and line endings kept: the same length, so an offset into it is an offset into `text`."""
    out, i, n, q = list(text), 0, len(text), None
    while i < n:
        c = text[i]
        if q:
            if c == "\\":
                i += 2; continue
            if c == q or c == "\n":
                q = None
            i += 1; continue
        if c in "\"'":
            q = c; i += 1; continue
        if text.startswith("//", i):
            while i < n and text[i] not in "\r\n":
                out[i] = " "; i += 1
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if text[k] not in "\r\n":
                    out[k] = " "
            i = j; continue
        i += 1
    return "".join(out)


def _dep_code_lines(text):
    """[(start offset, masked line)] of each line of `text` that is a dependency declaration outside any comment (the
    line's comments blanked, so offsets into it are offsets into `text`)."""
    masked, out, pos = _mask_comments(text), [], 0
    for ln in masked.splitlines(True):
        if DEP_LINE.match(ln.rstrip("\r\n")):
            out.append((pos, ln))
        pos += len(ln)
    return out


def replace_coordinate(text, old, new):
    """(`text` with the quoted coordinate `old` replaced by `new` on the dependency lines outside comments only, as a
    whole quoted token -- `lib:1.2` never rewrites `lib:1.2.5` -- every other byte, line endings included, kept; the
    number of replacements)."""
    tok = re.compile(r"""(["'])""" + re.escape(old) + r"""(["'])""")
    spans = [(pos + m.start() + 1, pos + m.end() - 1) for pos, ln in _dep_code_lines(text) for m in tok.finditer(ln)]
    for a, b in reversed(spans):
        text = text[:a] + new + text[b:]
    return text, len(spans)


def cmd_bump_single(repo, target, specs, bump_all, dry_run=False, lk=None, say=print):
    """--bump on a single-version fork (or a version-branch fork's port branch): its pins are build.gradle's. Each named
    dependency's coordinate is rewritten -- in build.gradle when literal, else the gradle.properties key its version
    reads -- to the given version or the newest compatible build (update_candidate); nothing else is touched. A bump
    that changes the coordinate's group or module where the version is a gradle.properties key is refused (edit it by
    hand). -> 0, or 2 on bad input or a failed lookup."""
    bg, gp = repo / "build.gradle", repo / "gradle.properties"
    # bytes in and out: a CRLF build stays CRLF
    build = bg.read_bytes().decode("utf-8") if bg.is_file() else ""
    props = gp.read_bytes().decode("utf-8") if gp.is_file() else ""
    mc = read_props_text(props).get("minecraft_version")
    if mc and mc != target:
        say(f"layer-deps: {repo} builds Minecraft {mc}, not {target}: run --bump on the checkout of neoforge-{target}")
        return 2
    deps = build_pins(build, props)
    try:
        bumps = parse_bumps(specs, bump_all, deps)
    except ValueError as e:
        say(f"layer-deps: {e}"); return 2
    todo = [d for d in deps if f"{d['group']}:{d['module']}" in bumps or "*" in bumps]
    new_build, new_props, did = build, props, 0
    for d in todo:
        ga = f"{d['group']}:{d['module']}"
        to = bumps.get(ga)
        if not to:
            try:
                _cur, new, to, switch = update_candidate(d["coord"], target, lk)
            except Exception as e:      # noqa: BLE001
                say(f"layer-deps: {target} {ga}: cannot look up a newer build ({e}); pass --bump {ga}=<version>"); return 2
            if not to:
                say(f"layer-deps: {target} {ga}: {d['coord']} is the newest compatible build, kept"); continue
            if switch:
                say(f"layer-deps: {target} {ga}: the newer build was found on Modrinth only ({to}); a single-version "
                    f"pin keeps its provider: pass --bump {ga}=<CurseForge file id> (CURSEFORGE_API_KEY finds it)")
                return 2
        if not SAFE_COORD.match(to or ""):
            say(f"layer-deps: {target} {ga}: {to!r} holds characters a build file must not get (only A-Z a-z 0-9 . _ + : - "
                "are written): refused, nothing written"); return 2
        if to == d["coord"]:
            say(f"layer-deps: {target} {ga}: already {to}"); continue
        if d["src"].startswith("prop:"):
            key = d["src"][5:]
            if to.rsplit(":", 1)[0] != ga:
                say(f"layer-deps: {target} {ga}: its version is gradle.properties' {key}, and {to} changes the "
                    "coordinate itself: edit build.gradle by hand")
                return 2
            ref = re.compile(r"\$\{?" + re.escape(key) + r"(?![\w.])\}?")
            users = [c for _i, c in _dep_code_lines(build) if ref.search(c)]
            before = new_props
            if len(users) > 1:
                say(f"layer-deps: {target} {ga}: its version is gradle.properties' {key}, which {len(users)} dependency "
                    f"lines read: bumping it would move the others too -- edit them by hand")
                return 2
            new_props = re.sub(r"(?m)^([ \t]*" + re.escape(key) + r"[ \t]*=[ \t]*)" + re.escape(d["version"])
                               + r"([ \t]*)(?=\r?$)", lambda x: x.group(1) + to.rsplit(":", 1)[1] + x.group(2), new_props)
            if new_props == before:
                say(f"layer-deps: {target} {ga}: gradle.properties' {key}={d['version']} was not found to rewrite: "
                    "nothing written"); return 2
        else:
            new_build, n = replace_coordinate(new_build, d["coord"], to)
            if not n:
                say(f"layer-deps: {target} {ga}: {d['coord']} was not found on a dependency line outside a comment: "
                    "nothing written"); return 2
        did += 1
        say(f"layer-deps: {target} {ga}: {d['coord']} -> {to} (bumped explicitly, single-version build)")
    if did and not dry_run:
        if new_build != build:
            bg.write_bytes(new_build.encode("utf-8"))
        if new_props != props:
            gp.write_bytes(new_props.encode("utf-8"))
    say(f"layer-deps: {target}: {did} bumped" + (" (dry run, not written)" if dry_run and did else ""))
    return 0


def checkout_pins(repo, target=None):
    """{mc: {group:module: coordinate}} for the checkout `repo`: its own Minecraft version's pins (a version branch's
    block applied)."""
    repo = pathlib.Path(repo)
    rd = lambda p: (repo / p).read_text(encoding="utf-8") if (repo / p).is_file() else ""
    build, props = rd("build.gradle"), rd("gradle.properties")
    mc = target or read_props_text(props).get("minecraft_version") or "?"
    return {mc: version_pins(build, props, rd(f".port/{mc}/branch.properties"))}


def checkout_dropped(repo, target=None):
    """{mc: {group:module: base coordinate}} of the dependencies a version branch's checkout dropped (its block's
    excludes); {} for a single-version checkout (no .port/<mc>/branch.properties)."""
    repo = pathlib.Path(repo)
    rd = lambda p: (repo / p).read_text(encoding="utf-8") if (repo / p).is_file() else ""
    props = rd("gradle.properties")
    mc = target or read_props_text(props).get("minecraft_version") or "?"
    d = dropped_pins(rd("build.gradle"), props, rd(f".port/{mc}/branch.properties"))
    return {mc: d} if d else {}


def cmd_updates(a):
    why = _fork_kind().refuse_layer(pathlib.Path(a.repo), "layer-deps")
    if why:
        print(why); return 2
    gp = pathlib.Path(a.repo) / "gradle.properties"
    pins = checkout_pins(pathlib.Path(a.repo), a.target)
    neo = read_props_text(gp.read_text(encoding="utf-8") if gp.is_file() else "").get("neo_version")
    res = dependency_updates(pins, None, checkout_dropped(pathlib.Path(a.repo), a.target), {mc: neo for mc in pins})
    if a.json:
        print(json.dumps(res, indent=1))
        return 0
    for r in res["rows"]:
        print(f"layer-deps: {'restore' if r.get('restore') else 'update'} {r['mc']} {r['ga']}: {r['from']} -> {r['to']} "
              f"({r['from_name']} -> {r['to_name']}, "
              f"{r['channel']})" + (f" -- look first: {r['why']}" if r["why"] else "")
              + (f" -- needs NeoForge {r['neo']['needs']} (now {r['neo']['from']}): also moves it to {r['neo']['to']}"
                 if (r.get("neo") or {}).get("to") else "")
              + (f" -- requires {', '.join(r['requires'])}" if r.get("requires") else "")
              + f"\n    {bump_command(r['mc'], r['ga'], r['to'], a.repo, (r.get('neo') or {}).get('to'))}")
    for u in res["unchecked"]:
        print(f"layer-deps: could not check {u['mc']} {u['ga']} ({u['coord']}): {u['why']}")
    print(f"layer-deps: {res['checked']} pinned registry dependenc{'y' if res['checked'] == 1 else 'ies'} checked, "
          f"{len(res['rows'])} with a newer compatible build, {len(res['unchecked'])} could not be checked")
    return 0


# ---------------------------------------------------------------- self-check

def self_check():
    bad = []

    def expect(c, msg):
        if not c:
            bad.append(msg)

    build = '''dependencies {
    implementation("com.example:lib:1.0") { transitive = false }
    implementation "curse.maven:somelib-111:222"
    implementation "curse.maven:extra-333:444"
    // implementation "curse.maven:commented-555:666"
    /* implementation "curse.maven:blockcommented-777:888" */
    compileOnly "maven.modrinth:devmod:abc123"
    implementation "net.neoforged:neoforge:${neo_version}"
    implementation "curse.maven:somelib-111:999"
}'''
    deps = gradle_deps(build)
    expect([d["coord"] for d in deps] == ["com.example:lib:1.0", "curse.maven:somelib-111:222", "curse.maven:extra-333:444",
                                          "maven.modrinth:devmod:abc123"], f"gradle_deps: {[d['coord'] for d in deps]}")
    expect(deps[1]["cf_project"] == "111" and deps[1]["cf_file"] == "222", "curse coordinate parsed")
    man = {"files": [{"role": "self", "url": "x"},
                     {"role": "required", "port": "owner/lib", "url": "https://github.com/owner/lib/releases/download/t/lib.jar"},
                     {"role": "required", "url": "https://www.curseforge.com/api/v1/mods/111/files/222/download"},
                     {"role": "extra", "url": "https://www.curseforge.com/api/v1/mods/333/files/444/download"}]}
    roles = manifest_roles(man)
    expect(roles == {"port:owner/lib": "required", "cf:111": "required", "cf:333": "extra"}, f"roles: {roles}")
    wf = ('      - name: lib 1.0 from the lib-1.0-mc1.21.1 release into mavenLocal (pinned by sha256)\n'
          '        run: |\n          mkdir -p "$HOME/.m2/repository/com/example/lib/1.0"\n'
          '          curl -fsSL -o "$HOME/.m2/repository/com/example/lib/1.0/lib-1.0.jar" '
          '"https://github.com/owner/lib/releases/download/lib-1.0-mc1.21.1/lib-1.0_a.jar"\n')
    expect(port_deps(wf) == {"com.example:lib": {"repo": "owner/lib", "tag": "lib-1.0-mc1.21.1", "asset": "lib-1.0_a.jar",
                                                 "version": "1.0"}}, f"port_deps: {port_deps(wf)}")
    files = [{"id": "a", "mcs": ["1.21.4"], "loaders": ["neoforge"], "channel": "beta", "date": "2026-03"},
             {"id": "b", "mcs": ["1.21.4"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
             {"id": "c", "mcs": ["1.21.4"], "loaders": ["neoforge"], "channel": "release", "date": "2026-02"},
             {"id": "d", "mcs": ["1.21.4"], "loaders": ["fabric"], "channel": "release", "date": "2026-09"},
             {"id": "e", "mcs": ["1.21.40"], "loaders": ["neoforge"], "channel": "release", "date": "2026-09"}]
    expect(pick(files, "1.21.4")["id"] == "c", "pick: newest release beats a newer beta, fabric and 1.21.40 ignored")
    expect(pick(files[:1], "1.21.4")["id"] == "a", "pick: a beta when no release")
    expect(pick(files, "1.21.5") is None, "pick: nothing for another version")
    blk = render_block([{"group": "curse.maven", "module": "somelib-111", "to": "maven.modrinth:p:v"},
                        {"group": "curse.maven", "module": "extra-333", "drop": "no 1.21.4 build (extra)"}])
    expect("substitute.curse.maven\\:somelib-111=maven.modrinth:p:v\n" in blk and
           "exclude.curse.maven\\:extra-333=no 1.21.4 build (extra)\n" in blk, f"render_block: {blk}")
    props = "prop.minecraft_version=1.21.4\n"
    once = splice(props, blk)
    expect(splice(once, blk) == once and once.startswith(props), "splice is idempotent and keeps the rest")
    expect(splice(once, render_block([])).count(BEGIN) == 1, "splice replaces, never stacks")

    # the whole resolve over a fixture fork, network replaced
    with tempfile.TemporaryDirectory() as td:
        repo = pathlib.Path(td)
        (repo / ".port/1.21.4").mkdir(parents=True)
        (repo / "gradle.properties").write_text("minecraft_version=1.21.4\n", encoding="utf-8")     # version branch 1.21.4
        (repo / ".port/1.21.4/branch.properties").write_text(props, encoding="utf-8")
        (repo / ".github/workflows").mkdir(parents=True)
        (repo / "build.gradle").write_text(build, encoding="utf-8")
        (repo / ".github/port-install.json").write_text(json.dumps(man), encoding="utf-8")
        (repo / ".github/workflows/port-ci.yml").write_text(wf, encoding="utf-8")
        have = {"somelib-111": True, "extra-333": False}
        lk = {"cf": lambda: None,
              "curse": lambda d, t, cf, c: ({"to": f"maven.modrinth:{d['module']}:v{t}", "source": "fake"} if have[d["module"]]
                                            else {"missing": "none", "source": "fake"}),
              "modrinth": lambda p, t, c: {"missing": "none", "source": "fake"},
              "port": lambda ga, s, t, co: {"to": f"{ga}:{s['version']}-mc{t}", "source": "fake"},
              "mr_id": lambda slug: None, "library_done": lambda r, co, t: (True, "fake done", []),
              "prerelease": lambda r, co, t: (False, "not a pre-release (fake)")}
        rows, stop = resolve(repo, "1.21.4", {}, lk)
        expect(stop is None, f"optional misses do not stop: {stop}")
        by = {r["module"]: r for r in rows}
        expect(by["lib"]["to"] == "com.example:lib:1.0-mc1.21.4" and by["lib"]["role"] == "required", "sibling port per target")
        expect(by["extra-333"].get("drop") and by["devmod"].get("drop") and by["devmod"]["role"] == "build-only",
               "an extra and a dev-only mod with no build are dropped")
        write(repo, "1.21.4", rows, stop)
        tp = (repo / ".port/1.21.4/branch.properties").read_text(encoding="utf-8")
        expect("substitute.curse.maven\\:somelib-111=" in tp and "exclude.maven.modrinth\\:devmod=" in tp, f"written: {tp}")
        expect((repo / ".port/1.21.4/DEPS.md").exists(), "DEPS.md written")
        have["somelib-111"] = False
        rows, stop = resolve(repo, "1.21.4", {}, lk)
        expect(stop and "curse.maven:somelib-111" in stop, f"a required miss stops: {stop}")
        write(repo, "1.21.4", rows, stop)
        tp2 = (repo / ".port/1.21.4/branch.properties").read_text(encoding="utf-8")
        expect(tp2 == tp, "a stopped resolve leaves target.properties as it was")
        # a sibling's --port-release pin survives a re-resolve that does not name the sibling (fork-port's setup); one
        # that names it, or a pin for another version, is resolved afresh
        have["somelib-111"] = True
        ported = []
        pinned = []
        lk_p = dict(lk, port=lambda ga, s, t, co: (ported.append(ga), {"to": f"{ga}:{s['version']}-mc{t}", "source": "fake"})[1],
                    pin_jar=lambda ga, v, val: (pinned.append((ga, v, val)), (True, "fake install"))[1])
        pin = ("com.example:lib:1.0-mc1.21.4", "https://github.com/owner/lib/releases/download/x/lib-1.0_a-mc1.21.4.jar " + "b" * 64)
        rows, stop = resolve(repo, "1.21.4", {}, lk_p, pins={"com.example:lib": pin})
        write(repo, "1.21.4", rows, stop)
        expect(not ported and current_pins(repo, "1.21.4") == {"com.example:lib": pin},
               f"an earlier port_jar pin is kept: {current_pins(repo, '1.21.4')} {ported}")
        expect(pinned == [("com.example:lib", "1.0-mc1.21.4", pin[1])], f"a kept pin is installed into mavenLocal: {pinned}")
        # #393 review: a pin an earlier --port-release moved to a NEWER tag's version is kept too (the version read
        # from the tag in its URL, not the workflow's older one), not dropped as a required miss
        newer = ("com.example:lib:1.3-mc1.21.4",
                 "https://github.com/owner/lib/releases/download/lib-1.3-mc1.21.4-r2/lib-1.3_a-mc1.21.4.jar " + "c" * 64)
        ported[:] = []
        rows, stop = resolve(repo, "1.21.4", {}, lk_p, pins={"com.example:lib": newer})
        lib_ = rows[[r["module"] for r in rows].index("lib")]
        expect(stop is None and not ported and lib_.get("pin") == newer[1] and lib_.get("to") == newer[0],
               f"a newer-tag pin is kept by a resolve that does not name the sibling: {stop} {ported} {lib_}")
        # a kept pin that was a library pre-release stays marked (review of #147: a later resolve that did not name the
        # library dropped the DEPS.md mark, and the dependent read done)
        rows, stop = resolve(repo, "1.21.4", {}, lk_p, pins={"com.example:lib": pin})
        rows[[r["module"] for r in rows].index("lib")]["prerelease"] = "lib-1.0-mc1.21.4 is a pre-release; not done"
        write(repo, "1.21.4", rows, stop)
        pre_ = current_prereleases(repo, "1.21.4")
        rows, stop = resolve(repo, "1.21.4", {}, lk_p, pins=current_pins(repo, "1.21.4"), prereleases=pre_)
        write(repo, "1.21.4", rows, stop)
        md_ = (repo / ".port/1.21.4/DEPS.md").read_text(encoding="utf-8")
        expect(pre_ == {"com.example:lib": "lib-1.0-mc1.21.4 is a pre-release; not done"} and PRERELEASE_MARK in md_
               and current_prereleases(repo, "1.21.4") == pre_ and not ported,
               f"a kept pre-release pin keeps its mark in the block and in DEPS.md: {pre_} {md_}")
        rows, stop = resolve(repo, "1.21.4", {}, lk_p, pins=current_pins(repo, "1.21.4"))
        write(repo, "1.21.4", rows, stop)
        expect(not current_prereleases(repo, "1.21.4"), "control: without the carried mark it is gone")
        # weekly round 2026-10-19: each fork-port.py setup re-resolved and the "Library pre-release" mark went. (1) a
        # block that does not carry the key while DEPS.md marks the pin: the mark is read from DEPS.md
        mark = "lib-1.0-mc1.21.4 is a pre-release with green gates (GATES.md at the tag); its 1.21.4 is not done: x"
        rows, stop = resolve(repo, "1.21.4", {}, lk_p, pins={"com.example:lib": pin}, prereleases={"com.example:lib": mark})
        write(repo, "1.21.4", rows, stop)
        tpx = props_file(repo, "1.21.4")
        tpx.write_text("".join(ln for ln in tpx.read_text(encoding="utf-8").splitlines(True)
                               if not ln.startswith(PRERELEASE_KEY)), encoding="utf-8")
        expect(current_prereleases(repo, "1.21.4") == {"com.example:lib": mark},
               f"a pre-release mark only DEPS.md carries is read back: {current_prereleases(repo, '1.21.4')}")
        # (2) the same release named again by --port-release while the release API cannot be read: kept, marked, said
        pin_x = ("com.example:lib:1.0-mc1.21.4", "https://github.com/owner/lib/releases/download/x/lib-1.0_a-mc1.21.4.jar " + "b" * 64)
        lk_x = dict(lk_p, port=lk["port"], library_done=lambda r, co, t: (False, "no green Gate C", []),
                    prerelease=lambda r, co, t: (False, f"cannot read {r}'s release {co} (HTTP Error 403: Forbidden)"))
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": "x"}, lk_x, pins={"com.example:lib": pin_x},
                             prereleases={"com.example:lib": mark})
        lib_row = [r for r in rows if r["module"] == "lib"][0]
        expect(stop is None and lib_row.get("prerelease") == mark and not lib_row.get("refused"),
               f"the same pre-release re-named when the API cannot be read: kept with its mark: {stop} {lib_row}")
        # #425 item 3: a library-done answer naming the cached clone or a temporary tree is committed in the pre-release
        # mark (branch.properties, DEPS.md): written in a portable form, no path of this machine
        cache_why = (f"GATES.md at {cache_dir() / 'git' / 'owner__lib'} has no green Gate C (tree "
                     f"{pathlib.Path(tempfile.gettempdir()) / 'tmpx' / 'tree'})")
        lk_z = dict(lk_p, port=lk["port"], library_done=lambda r, co, t: (False, cache_why, []),
                    prerelease=lambda r, co, t: (True, f"{co} is a pre-release with green gates"))
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": "x"}, lk_z, pins={"com.example:lib": pin_x})
        for r_ in rows:
            if r_["module"] == "lib":
                r_.setdefault("pin", pin_x[1])          # the fake port lookup pins nothing; the release's pin, as a real one
        write(repo, "1.21.4", rows, stop)
        txt = props_file(repo, "1.21.4").read_text(encoding="utf-8") + (repo / ".port/1.21.4/DEPS.md").read_text(encoding="utf-8")
        local = [x for x in (str(cache_dir()), cache_dir().as_posix(), str(pathlib.Path(tempfile.gettempdir()) / "tmpx"),
                             (pathlib.Path(tempfile.gettempdir()) / "tmpx").as_posix()) if x in txt]
        expect(stop is None and PRERELEASE_KEY in txt and not local and "<mmvu-cache>/git/owner__lib" in txt
               and "<tmp>/tmpx/tree" in txt, f"the pre-release mark names no path of this machine: {stop} {local} {txt[-900:]}")
        # #425 item 2: the re-pin moves the freeze's `library.<repo>` line to the release it pinned (only an existing
        # line, only when a row's pin is that release)
        bpx = props_file(repo, "1.21.4")
        bpx.write_text(bpx.read_text(encoding="utf-8") + "library.owner/lib=lib-0.9-mc1.21.4\n", encoding="utf-8")
        got_ = [move_library_line(repo, "1.21.4", rows, "owner/lib", "x"), move_library_line(repo, "1.21.4", rows, "owner/lib", "x"),
                move_library_line(repo, "1.21.4", rows, "owner/lib", "y"), move_library_line(repo, "1.21.4", rows, "owner/other", "x")]
        lib_lines = [ln for ln in bpx.read_text(encoding="utf-8").splitlines() if ln.startswith("library.")]
        expect(got_ == ["library.owner/lib=x", None, None, None] and lib_lines == ["library.owner/lib=x"],
               f"the freeze's library line moves with the re-pin, once, and only to the release pinned: {got_} {lib_lines}")
        bpx.write_text("".join(ln for ln in bpx.read_text(encoding="utf-8").splitlines(True) if not ln.startswith("library.")),
                       encoding="utf-8")
        bpx.write_text(bpx.read_text(encoding="utf-8") + "library.Owner/Lib=lib-0.9-mc1.21.4\n", encoding="utf-8")
        got_ = move_library_line(repo, "1.21.4", rows, "owner/lib", "x")
        expect(got_ == "library.owner/lib=x" and "library.Owner/Lib=x\n" in bpx.read_text(encoding="utf-8"),
               f"the library line moves whatever the slug's case: {got_}")
        bpx.write_text("".join(ln for ln in bpx.read_text(encoding="utf-8").splitlines(True) if not ln.startswith("library.")),
                       encoding="utf-8")
        for why_, pins_, pre_x, co_ in (("a full Release", {"com.example:lib": pin_x}, {"com.example:lib": mark}, "x"),
                                        ("another tag", {"com.example:lib": pin_x}, {"com.example:lib": mark}, "y"),
                                        ("never marked", {"com.example:lib": pin_x}, {}, "x")):
            lk_y = dict(lk_x, prerelease=lambda r, co, t, w=why_: (False, f"{co} is {w}") if w == "a full Release"
                        else (False, f"cannot read {r}'s release {co} (HTTP Error 403)"))
            rows, stop = resolve(repo, "1.21.4", {"owner/lib": co_}, lk_y, pins=pins_, prereleases=pre_x)
            expect(stop and "library first" in stop, f"control ({why_}): refused as before: {stop}")
        del pinned[1:]                           # the kept-pin installs above are not the dry-run case's
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": "newtag"}, lk_p, pins={"com.example:lib": pin})
        expect(ported == ["com.example:lib"], "a run that names the sibling resolves it afresh")
        rows, stop = resolve(repo, "1.21.4", {}, lk_p, pins={"com.example:lib": ("com.example:lib:0.9-mc1.21.4", pin[1])})
        expect(ported == ["com.example:lib"] * 2, "a pin for another version is not kept")
        rows, stop = resolve(repo, "1.21.4", {}, lk_p, pins={"com.example:lib": pin}, dry_run=True)
        expect(len(pinned) == 1 and rows[0].get("pin") == pin[1], "dry run: a kept pin is not installed")
        # --dry-run never copies or installs a sibling checkout's jar: it says what it would do
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": repo}, lk_p, dry_run=True)
        expect(len(ported) == 2 and stop is None and any("would copy" in r.get("source", "") and "development only" in r.get("source", "")
                                                         for r in rows),
               f"dry run: no sibling build or copy, what it would do said: {rows}")
        # Modrinth: the build names a slug, the manifest's cdn URL the project id -- matched through the id lookup;
        # a runtime dependency the manifest does not name is required (fail closed), a compileOnly one is not
        man2 = dict(man, files=man["files"] + [{"role": "required",
                                                "url": "https://cdn.modrinth.com/data/AbCd1234/versions/v1/slugmod.jar"}])
        (repo / ".github/port-install.json").write_text(json.dumps(man2), encoding="utf-8")
        (repo / "build.gradle").write_text(build.replace('compileOnly "maven.modrinth:devmod:abc123"',
                                                         'compileOnly "maven.modrinth:devmod:abc123"\n'
                                                         '    implementation "maven.modrinth:slugmod:v1"\n'
                                                         '    implementation "curse.maven:unlisted-999:1"\n'
                                                         '    jarJar "curse.maven:bundled-888:1"'), encoding="utf-8")
        lk_m = dict(lk, curse=lambda d, t, cf, c: ({"to": "x:y:z", "source": "fake"} if d["module"] == "somelib-111"
                                                    else {"missing": "none", "source": "fake"}),
                    mr_id=lambda slug: {"slugmod": "AbCd1234"}.get(slug))
        rows, stop = resolve(repo, "1.21.4", {}, lk_m)
        by = {r["module"]: r for r in rows}
        expect(by["slugmod"]["role"] == "required" and stop and "slugmod" in stop,
               f"a slug-pinned required Modrinth mod with no build stops: {stop}")
        expect(by["unlisted-999"]["role"] == "required" and "unlisted-999" in stop and by["devmod"]["role"] == "build-only",
               f"an unlisted implementation dependency is required, a compileOnly one build-only: {stop}")
        expect(by["bundled-888"]["role"] == "required" and "bundled-888" in stop,
               f"an unlisted jarJar (bundled, so runtime) dependency is required: {stop}")
        (repo / "build.gradle").write_text(build, encoding="utf-8")
        (repo / ".github/port-install.json").write_text(json.dumps(man), encoding="utf-8")
        # library first: a sibling named by --port-checkout/--port-release whose target is not done is refused (the
        # resolve stops, nothing written but DEPS.md); --allow-undone-library lets a CHECKOUT through, recorded in DEPS.md
        ported.clear()
        lk_u = dict(lk_p, library_done=lambda r, co, t: (False, "no green Gate C", []))
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": repo}, lk_u)
        by = {r["module"]: r for r in rows}
        expect(stop and stop.startswith("library first") and by["lib"].get("refused") and not ported,
               f"an undone sibling checkout is refused, not built: {stop}")
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": "tag1"}, lk_u, allow_undone=True)
        expect(stop and "library first" in stop and not ported, f"--allow-undone-library does not pass a release: {stop}")
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": repo}, lk_u, allow_undone=True)
        by = {r["module"]: r for r in rows}
        md = render_md("1.21.4", rows, stop)
        expect(stop is None and ported == ["com.example:lib"] and by["lib"].get("undone") == "no green Gate C"
               and "`--allow-undone-library`" in md and "com.example:lib" in md.split("Development only")[1],
               f"--allow-undone-library on a checkout: used, and DEPS.md says so: {stop} {md}")
        # --port-release of a version branch's release (weekly-round dry run, 2026-10-18): the coordinate is not suffixed
        # twice, and the jar is the release's own asset of the pinned name and variant, not <asset>-mc<t>.jar
        expect(port_version("1.1-mc1.21.8", "1.21.8") == "1.1-mc1.21.8" and port_version("1.1", "1.21.8") == "1.1-mc1.21.8"
               and port_version("1.1-mc1.21.4", "1.21.8") == "1.1-mc1.21.4-mc1.21.8",
               "port_version: -mc<t> once, a plain version suffixed")
        rel = ["examplelib-1.2_mr.jar", "examplelib-1.2_cf.jar", "examplelib-1.2-sources.jar"]
        expect(pick_release_asset(rel, "examplelib-1.1_mr.jar", "1.21.8")[0] == "examplelib-1.2_mr.jar"
               and pick_release_asset(rel, "examplelib-1.1_cf.jar", "1.21.8")[0] == "examplelib-1.2_cf.jar"
               and pick_release_asset(rel, "examplelib-1.1.jar", "1.21.8")[0] is None
               and pick_release_asset(["examplelib-1.2.jar"], "examplelib-1.1.jar", "1.21.8")[0] == "examplelib-1.2.jar"
               and pick_release_asset(["examplelib-1.2_cf.jar"], "examplelib-1.1_mr.jar", "1.21.8")[0] is None
               and pick_release_asset(["otherlib-9.0.jar"], "examplelib-1.1_mr.jar", "1.21.8")[0] is None
               and pick_release_asset(["examplelib-1.2-mc1.21.8.jar"], "examplelib-1.1.jar", "1.21.8")[0]
               == "examplelib-1.2-mc1.21.8.jar",
               "pick_release_asset: the variant honoured; a bare name with two variants is ambiguous, never a guess")
        # a pinned name read back out of a download URL (`+` as %2B, round 2026-12-05) still finds the release's `+` jar
        plus = ["examplelib-1.2+mc1.21.8.jar", "examplelib-1.2+mc1.21.8-sources.jar"]
        expect(pick_release_asset(plus, "examplelib-1.2%2Bmc1.21.8.jar", "1.21.8")[0] == "examplelib-1.2+mc1.21.8.jar"
               and pick_release_asset(plus, "examplelib-1.1%2Bmc1.21.4.jar", "1.21.8")[0] == "examplelib-1.2+mc1.21.8.jar",
               "pick_release_asset: a %2B-encoded pin is the release's `+` asset")
        # a version with a letters-only qualifier (`1.1.9-fix`, `-fix-fix`; weekly round 2026-10-21): the same shape, and
        # still the variant and the mod's name honoured
        fixrel = ["examplelib-1.2-fix-fix_mr.jar", "examplelib-1.2-fix-fix_cf.jar", "otherlib-1.2-fix_mr.jar"]
        expect(asset_shape("examplelib-1.2-fix-fix_mr.jar") == asset_shape("examplelib-1.1_mr.jar") == "examplelib-#_mr.jar"
               and asset_shape("examplelib-1.2-beta1_mr.jar") == "examplelib-#_mr.jar"
               and asset_shape("examplelib-1.2-fabric.jar") == "examplelib-#-fabric.jar"
               and asset_shape("examplelib-1.2-fix-neoforge.jar") == "examplelib-#-neoforge.jar"
               and pick_release_asset(fixrel, "examplelib-1.1_mr.jar", "1.21.4")[0] == "examplelib-1.2-fix-fix_mr.jar"
               and pick_release_asset(fixrel, "examplelib-1.1-fix_cf.jar", "1.21.4")[0] == "examplelib-1.2-fix-fix_cf.jar"
               and pick_release_asset(["examplelib-1.2-fix_cf.jar"], "examplelib-1.1_mr.jar", "1.21.4")[0] is None
               and pick_release_asset(["otherlib-1.2-fix_mr.jar"], "examplelib-1.1_mr.jar", "1.21.4")[0] is None
               and pick_release_asset(["examplelib-1.2-fix-fabric.jar"], "examplelib-1.1.jar", "1.21.4")[0] is None,
               "asset_shape: a -fix qualifier blanked with the version; _cf never for _mr, another mod's jar never")
        # review S2-1: `.jar` is no qualifier, loader and side words in any case are the variant, and only a qualifier
        # with a digit or a release word is blanked (the four repro cases)
        expect(pick_release_asset(["examplelib-1.2-Fabric.jar", "examplelib-1.2-Forge.jar"], "examplelib-1.1-NeoForge.jar",
                                  "1.21.4")[0] is None
               and pick_release_asset(["examplelib-1.2-client.jar"], "examplelib-1.1-fix.jar", "1.21.4")[0] is None
               and pick_release_asset(["examplelib-1.2-fix.jar"], "examplelib-1.1.jar", "1.21.4")[0] == "examplelib-1.2-fix.jar"
               and pick_release_asset(["examplelib-1.2-NeoForge.jar", "examplelib-1.2-Fabric.jar"], "examplelib-1.1-neoforge.jar",
                                      "1.21.4")[0] == "examplelib-1.2-NeoForge.jar"
               and asset_shape("examplelib-1.2-RC2-Hotfix-common.jar") == "examplelib-#-common.jar"
               and asset_shape("examplelib-1.2+1.21.4-beta.2.jar") == "examplelib-#.jar",
               "asset_shape: `.jar` kept out, loader/side words honoured in any case, only digit or release-word qualifiers blanked")
        g_, m2 = globals(), []
        saved = {k: g_[k] for k in ("_get", "install_m2")}
        api = json.dumps({"assets": [{"name": n, "browser_download_url": f"https://dl.example/{n}"} for n in rel]}).encode()
        try:
            g_["_get"] = lambda url, h=None: api if "/releases/tags/" in url else url.rsplit("/", 1)[1].encode()
            g_["install_m2"] = lambda ga, ver, data: m2.append((ga, ver, data))
            spec = {"repo": "owner/lib", "asset": "examplelib-1.1_cf.jar", "version": "1.1-mc1.21.8"}
            got = resolve_port("com.example:lib", spec, "1.21.8", {"owner/lib": "examplelib-1.2-mc1.21.8"})
        finally:
            g_.update(saved)
        boom = lambda url, h=None: (_ for _ in ()).throw(OSError("blocked by the proxy"))
        al, ae = release_assets("owner/lib", "x-mc1.21.8", boom)
        expect(al is None and "blocked by the proxy" in ae, f"release_assets says why it could not list: {ae}")
        try:
            g_["_get"] = boom
            miss = resolve_port("com.example:lib", spec, "1.21.8", {"owner/lib": "examplelib-1.2-mc1.21.8"})
        finally:
            g_.update(saved)
        expect("blocked by the proxy" in miss.get("missing", "") and "cannot list" in miss.get("missing", ""),
               f"a release that cannot be listed or fetched names the real error: {miss}")
        expect(got.get("to") == "com.example:lib:1.2-mc1.21.8" and got.get("pin", "").startswith("https://dl.example/examplelib-1.2_cf.jar ")
               and m2 == [("com.example:lib", "1.2-mc1.21.8", b"examplelib-1.2_cf.jar")]
               and "version from the release tag: 1.1-mc1.21.8 -> 1.2-mc1.21.8" in got.get("source", ""),
               f"--port-release of a version branch's release: its _cf asset, one -mc suffix, the tag's version: {got} {m2}")
        # #393: the pin stores the asset's real name (`+`, not the API's %2B), and the coordinate (substitute and the
        # ~/.m2 install) follows the release being pinned, re-cuts included; the same release's version is no move
        m2[:] = []
        plus_api = json.dumps({"assets": [{"name": "examplelib-1.3+mc1.21.8.jar",
                                           "browser_download_url": "https://dl.example/t/examplelib-1.3%2Bmc1.21.8.jar"}]}).encode()
        fetched = []
        try:
            g_["_get"] = lambda url, h=None: (plus_api if "/releases/tags/" in url else fetched.append(url) or b"jar")
            g_["install_m2"] = lambda ga, ver, data: m2.append((ga, ver, data))
            spec_p = {"repo": "owner/lib", "asset": "examplelib-1.1+mc1.21.8.jar", "version": "1.1"}
            gp = resolve_port("com.example:lib", spec_p, "1.21.8", {"owner/lib": "examplelib-1.3-mc1.21.8-r2"})
            same = resolve_port("com.example:lib", dict(spec_p, version="1.3-mc1.21.8"), "1.21.8",
                                {"owner/lib": "examplelib-1.3-mc1.21.8"})
        finally:
            g_.update(saved)
        expect(gp.get("pin", "").startswith("https://dl.example/t/examplelib-1.3+mc1.21.8.jar ") and "%2B" not in gp["pin"]
               and fetched[0] == "https://dl.example/t/examplelib-1.3%2Bmc1.21.8.jar"
               and gp.get("to") == "com.example:lib:1.3-mc1.21.8" and m2[0] == ("com.example:lib", "1.3-mc1.21.8", b"jar")
               and "1.1-mc1.21.8 -> 1.3-mc1.21.8" in gp.get("source", "")
               and same.get("to") == "com.example:lib:1.3-mc1.21.8" and "->" not in same.get("source", ""),
               f"--port-release: the decoded URL stored, the tag's version substituted and installed: {gp} {same} {m2}")
        expect(tag_version("examplelib-1.2-mc1.21.8", "1.21.8") == "1.2"
               and tag_version("examplelib-1.1.9-fix-mc26.3-r9", "26.3") == "1.1.9-fix"
               and tag_version("example-lib-2.0+b3-mc1.21.8", "1.21.8") == "2.0+b3"
               and tag_version("examplelib-mc1.21.8", "1.21.8") is None and tag_version("examplelib-1.2", "1.21.8") is None
               and pinned_url("https://x/d/t/a-1%2Bmc1.jar") == "https://x/d/t/a-1+mc1.jar",
               "tag_version / pinned_url")
        # a re-cut release tag (<mod>-<ver>-mc<t>-r<N>, Port CI's count-up; weekly round 2026-10-19: `--port-release
        # owner/lib@lib-1.1.9-mc26.3-r3` was read as a layer release and failed) is the same version branch's release
        expect(is_version_tag("examplelib-1.2-mc1.21.8", "1.21.8") and is_version_tag("examplelib-1.2-mc1.21.8-r3", "1.21.8")
               and not is_version_tag("examplelib-1.2-mc1.21.8-r3", "1.21.80") and not is_version_tag("x-mc1.21.8-rc1", "1.21.8")
               and not is_version_tag("examplelib-1.2", "1.21.8") and recut_number("x-mc1.21.8") == 1
               and recut_number("x-mc1.21.8-r3") == 3, "is_version_tag / recut_number: -mc<t> with an optional -r<N>")
        m2.clear()
        try:
            g_["_get"] = lambda url, h=None: api if "/releases/tags/" in url else url.rsplit("/", 1)[1].encode()
            g_["install_m2"] = lambda ga, ver, data: m2.append((ga, ver, data))
            got3 = resolve_port("com.example:lib", spec, "1.21.8", {"owner/lib": "examplelib-1.2-mc1.21.8-r3"})
            asked3 = []
            g_["_get"] = lambda url, h=None: (asked3.append(url), (_ for _ in ()).throw(OSError("blocked"))
                                              if "/releases/tags/" in url or url.endswith("-mc1.21.8.jar") else b"jar")[1]
            got3b = resolve_port("com.example:lib", spec, "1.21.8", {"owner/lib": "examplelib-1.2-mc1.21.8-r3"})
        finally:
            g_.update(saved)
        expect(got3.get("to") == "com.example:lib:1.2-mc1.21.8" and got3.get("pin", "").startswith("https://dl.example/examplelib-1.2_cf.jar ")
               and "examplelib-1.2-mc1.21.8-r3" in got3.get("source", ""),
               f"--port-release of a re-cut tag: the version branch's release, its own asset: {got3}")
        expect(got3b.get("to") == "com.example:lib:1.2-mc1.21.8" and asked3[-1].endswith("/examplelib-1.2-mc1.21.8-r3/examplelib-1.1_cf.jar"),
               f"a re-cut tag that cannot be listed falls back to the pinned asset name, as the plain tag does: {got3b} {asked3}")
        # the library/dependent loop (weekly-round dry run, 2026-10-18): a library version is done only once a dependent's
        # Gate C is recorded on its jar, and the dependent could not pin it until it was done. A version-branch library's
        # PRE-RELEASE with green gates is taken for the dependent's pre-release (marked in DEPS.md, the dependent's
        # version not done); a checkout, a full Release or red gates are still refused
        asked = []
        lk_pre = dict(lk_u, prerelease=lambda r, co, t: (asked.append(co), (True, f"{co} is a pre-release with green gates"))[1])
        ported.clear()
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": "lib-1.0-mc1.21.4"}, lk_pre)
        by = {r["module"]: r for r in rows}
        md = render_md("1.21.4", rows, stop)
        expect(stop is None and ported == ["com.example:lib"] and by["lib"].get("prerelease") and not by["lib"].get("refused")
               and PRERELEASE_MARK in md and "Development only" not in md and "not done" in md,
               f"a library pre-release with green gates: pinned, and DEPS.md marks it: {stop} {md}")
        ported.clear()
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": repo}, lk_pre)
        expect(stop and "library first" in stop and not ported and asked == ["lib-1.0-mc1.21.4"],
               f"a checkout is never a pre-release (not asked, refused): {stop} {asked}")
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": "lib-1.0-mc1.21.4"},
                             dict(lk_u, prerelease=lambda r, co, t: (False, "a full Release")))
        expect(stop and "library first" in stop and not ported, f"no green pre-release: refused as before: {stop}")
        got = []
        fake_get = lambda url, h=None: (got.append(url), json.dumps({"prerelease": "/releases/tags/" in url and "pre" in url}).encode()
                                        if "/releases/tags/" in url else b"minecraft_version=1.21.4\n")[1]
        ok_, why_ = library_prerelease("owner/lib", "lib-pre-mc1.21.4", "1.21.4", fake_get, gates=lambda *a_: [])
        bad_, why_b = library_prerelease("owner/lib", "lib-1.0-mc1.21.4", "1.21.4", fake_get, gates=lambda *a_: [])
        red_, why_r = library_prerelease("owner/lib", "lib-pre-mc1.21.4", "1.21.4", fake_get,
                                         gates=lambda *a_: ["no green Gate C recorded in GATES.md"])
        expect(ok_ and not bad_ and "full Release" in why_b and not red_ and "GATES.md" in why_r,
               f"library_prerelease: a pre-release with green gates only: {why_} | {why_b} | {why_r}")
        rows, stop = resolve(repo, "1.21.4", {"owner/lib": repo}, lk_p)
        by = {r["module"]: r for r in rows}
        expect(stop is None and "library 1.21.4 done: fake done" in by["lib"]["source"]
               and "Development only" not in render_md("1.21.4", rows, stop), f"a done library: used, and said so: {by['lib']}")
        # control: without a manifest every dependency is required
        (repo / ".github/port-install.json").unlink()
        rows, stop = resolve(repo, "1.21.4", {}, lk)
        expect(stop and "devmod" in stop, "no manifest: every dependency is required")
        # single-version fork: nothing to do, nothing written
        sv = pathlib.Path(td) / "sv"; sv.mkdir()
        (sv / "build.gradle").write_text(build, encoding="utf-8")
        r = cmd_resolve(argparse.Namespace(repo=str(sv), target="1.21.4", port_checkout=[], dry_run=False))
        expect(r == 2 and sorted(p.name for p in sv.iterdir()) == ["build.gradle"], "single-version fork untouched")
    # a released sibling jar is pinned in the block
    blk2 = render_block([{"group": "com.example", "module": "lib", "to": "com.example:lib:1.0-mc1.21.4",
                          "pin": "https://github.com/owner/lib/releases/download/lib-1.0-mc1.21.1/lib-1.0_a-mc1.21.4.jar " + "a" * 64}])
    expect("port_jar.com.example\\:lib=https://github.com/owner/lib/releases/download/lib-1.0-mc1.21.1/lib-1.0_a-mc1.21.4.jar "
           + "a" * 64 in blk2, f"pin line: {blk2}")
    _check_pins_and_bumps(expect)
    _check_install_pins(expect)
    _check_several_mods(expect)
    _check_library_first_names_tag(expect)
    _check_fork_gatec_library(expect)
    if bad:
        print("layer-deps self-check: FAIL\n  " + "\n  ".join(bad))
        return 1
    print("layer-deps self-check: OK")
    return 0


def _check_library_first_names_tag(expect):
    """The library-first refusal of `--port-release owner/repo@TAG` (library_done_branch_release, issue #305): it names
    TAG and what TAG's gate record lacks -- never the oldest release its search of the library's releases read last."""
    global _fb
    if not (ROOT / "tools/fork-branches.py").is_file():
        # the Port CI kit ships layer-deps.py without fork-branches.py (library-first runs in the round, from a full
        # checkout): this check builds a version-branch fixture with it, so the kit's verify skips it, saying so
        print("layer-deps: library-first check skipped: tools/fork-branches.py is not here (the Port CI kit)")
        return
    fb_once = _fb()
    keep_fb, keep_env = _fb, {k: os.environ.get(k) for k in (GIT_URL_ENV, CACHE_ENV)}
    with tempfile.TemporaryDirectory() as td:
        r, _g, _run = fb_once._migrated_fixture(td)          # a version-branch library: neoforge-1.21.1 .. 1.21.5
        w, _w = fb_once.worktree_for(r, "1.21.5")
        gm = w / ".port/1.21.5/GATES.md"
        if gm.is_file():
            gm.unlink()
            fb_once.git(w, "commit", "-qam", "1.21.5: its gate record is the release's", check=True)
        h = fb_once.git(w, "rev-parse", "--short", "HEAD").stdout.strip()
        tag, older = "examplelib-1.1-mc1.21.5", "examplelib-1.0-mc1.21.5"
        fb_once.git(r, "tag", tag, "neoforge-1.21.5", check=True)
        head = (f"Gates for `examplelib` at `{h}` for Minecraft 1.21.5 (full environment) -- run by CI\n\n"
                "| check | result | detail |\n|---|---|---|\n| Gate A -- mixin-config integrity | PASS | 1 test(s) |\n")
        files = {f"https://example.invalid/{tag}/gates-full.md": head,                     # no Gate C row at all
                 f"https://example.invalid/{older}/gates-full.md": head + "| Gate C -- real client, `launch` | FAIL | x |\n"}
        rel = lambda t_, when: {"tag_name": t_, "published_at": when, "assets": [
            {"name": "gates-full.md", "browser_download_url": f"https://example.invalid/{t_}/gates-full.md"}]}

        def read(url, accept=None):
            if url not in files:
                raise OSError(f"HTTP Error 404 for {url}")
            return files[url].encode("utf-8")
        fb_once.gh_read = read
        fb_once.RELEASES["owner/examplelib"] = [rel(tag, "2026-11-20T00:00:00Z"), rel(older, "2026-10-01T00:00:00Z")]
        os.environ[GIT_URL_ENV] = str(r)                # a local clone stands for github.com/owner/examplelib
        os.environ[CACHE_ENV] = str(pathlib.Path(td) / "cache")
        _fb = lambda: fb_once                           # noqa: E731 -- the one module instance the stubs live in
        try:
            done, why, _n = library_done_branch_release("owner/examplelib", tag, "1.21.5")
        finally:
            _fb = keep_fb
            for k, v in keep_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        expect(not done and f"at {tag} is not done" in why and f"{tag}'s gates-full.md" in why
               and "no green Gate C" in why and older not in why,
               f"--port-release owner/examplelib@{tag} refused: names {tag} and its missing Gate C row, not {older}: {why}")


def _check_pins_and_bumps(expect):
    """A pinned dependency is kept by every re-resolve, on a version-branch fixture (no lookup, the
    block and DEPS.md byte for byte as they were); --bump moves it (to a version, or to the newest); a single-version
    fixture: resolve without --bump changes nothing, --bump rewrites its build.gradle literal or gradle.properties key;
    `updates` names each newer build, ticked or with its reason, and a failed lookup as unchecked."""
    import contextlib, io
    build = ('dependencies {\n    implementation "curse.maven:somelib-111:222"\n'
             '    runtimeOnly "maven.modrinth:viewer:${viewer_version}"\n    compileOnly "maven.modrinth:devmod:abc123"\n}\n')
    vbuild = build.replace("${viewer_version}", "v10")
    looked = []
    lk = {"cf": lambda: None, "mr_id": lambda slug: None,
          "curse": lambda d, t, cf, c: (looked.append(d["module"]), {"to": f"maven.modrinth:somelib:new{len(looked)}",
                                                                      "source": "fake newest"})[1],
          "modrinth": lambda p, t, c: (looked.append(p), {"to": f"maven.modrinth:{p}:new{len(looked)}", "source": "fake"})[1]}
    def q(fn, *a, **k):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            return fn(*a, **k), buf
    with tempfile.TemporaryDirectory() as td:
        # a version branch: neoforge-1.21.4's checkout, its block in .port/1.21.4/branch.properties
        vb = pathlib.Path(td) / "vb"
        (vb / ".port/1.21.4").mkdir(parents=True)
        (vb / "gradle.properties").write_text("minecraft_version=1.21.4\nviewer_version=1.0\n", encoding="utf-8")
        (vb / "build.gradle").write_text(build.replace("${viewer_version}", "v10"), encoding="utf-8")
        bp = vb / ".port/1.21.4/branch.properties"
        bp.write_text("minecraft_version=1.21.4\nparent=neoforge-1.21.1\n", encoding="utf-8")
        rows, stop = resolve(vb, "1.21.4", {}, lk)
        write(vb, "1.21.4", rows, stop)
        first, md1 = bp.read_text(encoding="utf-8"), (vb / ".port/1.21.4/DEPS.md").read_text(encoding="utf-8")
        kept = current_registry_pins(vb, "1.21.4")
        expect(looked == ["somelib-111", "viewer", "devmod"] and kept == {"curse.maven:somelib-111": "maven.modrinth:somelib:new1",
               "maven.modrinth:viewer": "maven.modrinth:viewer:new2", "maven.modrinth:devmod": "maven.modrinth:devmod:new3"},
               f"a first resolve looks every dependency up and pins it: {looked} {kept}")
        rows, stop = resolve(vb, "1.21.4", {}, lk, kept=kept)
        write(vb, "1.21.4", rows, stop)
        expect(len(looked) == 3 and bp.read_text(encoding="utf-8") == first
               and (vb / ".port/1.21.4/DEPS.md").read_text(encoding="utf-8") == md1,
               f"a re-resolve keeps every pin, with no lookup: branch.properties and DEPS.md unchanged: {looked}")
        rc, buf = q(cmd_resolve, argparse.Namespace(repo=str(vb), target="1.21.4", port_checkout=[], port_release=[],
                                                    dry_run=False, allow_undone_library=False, bump=[], bump_all=False))
        expect(rc == 0 and bp.read_text(encoding="utf-8") == first,
               f"the command line re-resolve (fork-port.py setup's) keeps every pin, with no network: {rc} {buf.getvalue()}")
        rows, stop = resolve(vb, "1.21.4", {}, lk, kept=kept, bumps=parse_bumps(["viewer=maven.modrinth:viewer:v12"], False,
                                                                                    gradle_deps(vbuild)))
        by = {r["module"]: r for r in rows}
        expect(len(looked) == 3 and by["viewer"]["to"] == "maven.modrinth:viewer:v12" and "--bump" in by["viewer"]["source"]
               and by["somelib-111"]["to"] == "maven.modrinth:somelib:new1",
               f"--bump DEP=COORD pins that one as given, the others kept: {by}")
        rows, stop = resolve(vb, "1.21.4", {}, lk, kept=kept, bumps=parse_bumps(["somelib"], False, gradle_deps(vbuild)))
        by = {r["module"]: r for r in rows}
        expect(looked[3:] == ["somelib-111"] and by["somelib-111"]["to"] == "maven.modrinth:somelib:new4"
               and by["viewer"]["to"] == "maven.modrinth:viewer:new2", f"--bump DEP (a CurseForge slug) re-picks that one only: {looked}")
        rows, stop = resolve(vb, "1.21.4", {}, lk, kept=kept, bumps=parse_bumps([], True, gradle_deps(vbuild)))
        expect(len(looked) == 7, f"--bump-all re-picks every one: {looked}")
        try:
            parse_bumps(["nosuch"], False, gradle_deps(vbuild)); expect(False, "--bump of a dependency the build does not pin is refused")
        except ValueError:
            pass
        # a single-version fork: build.gradle's coordinates are the pins
        sv = pathlib.Path(td) / "sv"
        sv.mkdir()
        (sv / "build.gradle").write_text(build, encoding="utf-8")
        (sv / "gradle.properties").write_text("minecraft_version=1.21.1\nviewer_version=1.0\n", encoding="utf-8")
        snap = lambda: ((sv / "build.gradle").read_text(encoding="utf-8"), (sv / "gradle.properties").read_text(encoding="utf-8"))
        s0 = snap()
        ns = lambda **k: argparse.Namespace(**{"repo": str(sv), "target": "1.21.1", "port_checkout": [], "port_release": [],
                                               "dry_run": False, "allow_undone_library": False, "bump": [], "bump_all": False, **k})
        rc, buf = q(cmd_resolve, ns())
        expect(rc == 2 and snap() == s0 and "only by --bump" in buf.getvalue(),
               f"single-version: resolve without --bump has nothing to do and changes nothing: {buf.getvalue()}")
        expect([(d["coord"], d["src"]) for d in build_pins(*s0)] == [("curse.maven:somelib-111:222", "literal"),
               ("maven.modrinth:viewer:1.0", "prop:viewer_version"), ("maven.modrinth:devmod:abc123", "literal")],
               f"build_pins: literal and gradle.properties-keyed pins: {build_pins(*s0)}")
        rc, buf = q(cmd_resolve, ns(bump=["somelib=999", "maven.modrinth:viewer=1.1"]))
        s1 = snap()
        expect(rc == 0 and 'implementation "curse.maven:somelib-111:999"' in s1[0] and "viewer_version=1.1\n" in s1[1]
               and "${viewer_version}" in s1[0] and 'compileOnly "maven.modrinth:devmod:abc123"' in s1[0],
               f"single-version --bump: the literal rewritten in build.gradle, the keyed one in gradle.properties: {s1} {buf.getvalue()}")
        rc, buf = q(cmd_resolve, ns(bump=["viewer=maven.modrinth:other:2"]))
        expect(rc == 2 and snap() == s1, f"a keyed pin's coordinate change is refused: {buf.getvalue()}")
        # review S2: only the dependency's own quoted token on a line outside comments; a key two coordinates read
        # refuses; CRLF stays CRLF
        (sv / "build.gradle").write_bytes(('dependencies {\r\n    implementation "curse.maven:somelib-111:999"\r\n'
                                           '    // implementation "curse.maven:somelib-111:999"\r\n'
                                           '    /* implementation "curse.maven:somelib-111:999" */\r\n'
                                           '    runtimeOnly "maven.modrinth:viewer:${viewer_version}"\r\n'
                                           '    implementation "maven.modrinth:devmod:abc123"\r\n'
                                           '    compileOnly "maven.modrinth:devmod:abc1234"\r\n}\r\n').encode("utf-8"))
        (sv / "gradle.properties").write_bytes(b"minecraft_version=1.21.1\r\nviewer_version=1.1\r\n")
        rc, buf = q(cmd_resolve, ns(bump=["somelib=1000", "devmod=abc1239", "viewer=1.2"]))
        bb, pp = (sv / "build.gradle").read_bytes(), (sv / "gradle.properties").read_bytes()
        expect(rc == 0 and b'implementation "curse.maven:somelib-111:1000"\r\n' in bb
               and b'// implementation "curse.maven:somelib-111:999"' in bb and b'/* implementation "curse.maven:somelib-111:999" */' in bb
               and b'"maven.modrinth:devmod:abc1239"' in bb and b'"maven.modrinth:devmod:abc1234"' in bb
               and b"viewer_version=1.2\r\n" in pp and bb.count(b"\r\n") == 8 and b"\n" not in bb.replace(b"\r\n", b""),
               f"single-version --bump: the token on the live line only, comments and a longer coordinate untouched, CRLF "
               f"kept: {bb!r} {pp!r} {buf.getvalue()}")
        (sv / "build.gradle").write_bytes(bb.replace(b'    implementation "maven.modrinth:devmod:abc1239"',
                                                     b'    implementation "maven.modrinth:other:${viewer_version}"'))
        rc, buf = q(cmd_resolve, ns(bump=["viewer=1.3"]))
        expect(rc == 2 and (sv / "gradle.properties").read_bytes() == pp and "2 dependency lines read" in buf.getvalue(),
               f"a gradle.properties key another coordinate reads is refused, nothing written: {buf.getvalue()}")
        (sv / "build.gradle").write_text(build, encoding="utf-8")
        (sv / "gradle.properties").write_text("minecraft_version=1.21.1\nviewer_version=1.1\n", encoding="utf-8")
        # re-review S2: a coordinate behind a /* */ comment on the same line is still the one rewritten; a bump that
        # rewrote nothing fails, and so does a registry id with build-file syntax (single-version and version branch)
        (sv / "build.gradle").write_text('dependencies {\n    /* old */ implementation "maven.modrinth:viewer:1.1"\n}\n',
                                         encoding="utf-8")
        rc, buf = q(cmd_resolve, ns(bump=["viewer=1.2"]))
        expect(rc == 0 and '/* old */ implementation "maven.modrinth:viewer:1.2"' in (sv / "build.gradle").read_text(encoding="utf-8"),
               f"a coordinate after a block comment on its line is rewritten: {buf.getvalue()}")
        expect(replace_coordinate('x\n// implementation "maven.modrinth:viewer:1.2"\n', "maven.modrinth:viewer:1.2", "z")[1] == 0,
               "replace_coordinate: nothing outside a dependency line, nothing in a comment")
        payload = 'a2" ; println(\'pwned\') ; def z = "'
        pf = {"viewer": [{"id": "1.2", "name": "1.2", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
                         {"id": payload, "name": "1.3", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-02"}]}
        bsave = (sv / "build.gradle").read_bytes()
        rc, buf = q(cmd_bump_single, sv, "1.21.1", ["viewer"], False, False, {"mr_files": lambda p_: pf[p_]})
        expect(rc == 2 and (sv / "build.gradle").read_bytes() == bsave and "pwned" not in bsave.decode("utf-8"),
               f"single-version: a registry id with build-file syntax is refused, nothing written: {buf.getvalue()}")
        rc, buf = q(cmd_resolve, ns(bump=["viewer=" + payload]))
        expect(rc == 2 and (sv / "build.gradle").read_bytes() == bsave, f"a user-given unsafe version is refused: {buf.getvalue()}")
        lk_evil = dict(lk, modrinth=lambda p_, t_, c_: {"to": f"maven.modrinth:{p_}:{payload}", "source": "evil registry"})
        b0 = bp.read_text(encoding="utf-8")
        rows, stop = resolve(vb, "1.21.4", {}, lk_evil, kept=current_registry_pins(vb, "1.21.4"),
                             bumps=parse_bumps(["viewer"], False, gradle_deps(vbuild)))
        write(vb, "1.21.4", rows, stop)
        expect(stop and "must not get" in stop and bp.read_text(encoding="utf-8") == b0 and "pwned" not in bp.read_text(encoding="utf-8"),
               f"version branch: a registry coordinate with build-file syntax stops the resolve, branch.properties unchanged: {stop}")
        (sv / "build.gradle").write_text(build, encoding="utf-8")
        files = {"viewer": [{"id": "a1", "name": "1.1", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
                            {"id": "a2", "name": "1.2", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-03"}]}
        fl = {"mr_files": lambda p: files[p]}
        rc, buf = q(cmd_bump_single, sv, "1.21.1", ["viewer"], False, False, fl)
        expect(rc == 0 and "viewer_version=1.2\n" in snap()[1], f"single-version --bump DEP: the newest compatible: {buf.getvalue()}")
    # updates: the plan's rows, their defaults and reasons
    mrf = {"rel": [{"id": "r1", "name": "2.0.1", "mcs": ["1.21.1", "1.21.4"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
                   {"id": "r2", "name": "2.1.0", "mcs": ["1.21.1", "1.21.4"], "loaders": ["neoforge"], "channel": "release", "date": "2026-02"}],
           "beta": [{"id": "b1", "name": "1.0", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
                    {"id": "b2", "name": "1.1-beta", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "beta", "date": "2026-02"}],
           "major": [{"id": "m1", "name": "examplemod-1.21.1-neoforge-19.4.0", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
                     {"id": "m2", "name": "examplemod-1.21.1-neoforge-20.0.1", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-02"}],
           "drop": [{"id": "d1", "name": "3.0", "mcs": ["1.21.1", "1.21.4"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
                    {"id": "d2", "name": "3.1", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-02"}],
           "fresh": [{"id": "f1", "name": "1.0", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"}]}

    def mr(p):
        if p == "down":
            raise OSError("HTTP Error 503")
        return mrf[p]
    sw = {"project": "sw", "id": "s1", "name": "1.0", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"}
    mrf["sw"] = [sw, dict(sw, id="s2", name="1.1", date="2026-02")]
    pins = {"1.21.1": {"maven.modrinth:rel": "maven.modrinth:rel:r1", "maven.modrinth:beta": "maven.modrinth:beta:1.0",
                       "maven.modrinth:major": "maven.modrinth:major:m1", "maven.modrinth:drop": "maven.modrinth:drop:d1",
                       "maven.modrinth:fresh": "maven.modrinth:fresh:f1", "maven.modrinth:down": "maven.modrinth:down:x",
                       "curse.maven:sw-77": "curse.maven:sw-77:5"},
            "1.21.4": {"maven.modrinth:rel": "maven.modrinth:rel:r1"}}
    res = dependency_updates(pins, {"mr_files": mr, "cf": lambda: None, "mr_sha1": lambda h: sw, "curse_jar": lambda m, v: b"jar"})
    got = {(r["mc"], r["ga"]): r for r in res["rows"]}
    expect(got[("1.21.1", "maven.modrinth:rel")]["to"] == "maven.modrinth:rel:r2" and got[("1.21.1", "maven.modrinth:rel")]["default"]
           and got[("1.21.4", "maven.modrinth:rel")]["default"]
           and got[("1.21.1", "maven.modrinth:beta")]["to"] == "maven.modrinth:beta:1.1-beta"
           and not got[("1.21.1", "maven.modrinth:beta")]["default"] and "a beta" in got[("1.21.1", "maven.modrinth:beta")]["why"]
           and "major-version jump" in got[("1.21.1", "maven.modrinth:major")]["why"]
           and "drops Minecraft 1.21.4" in got[("1.21.1", "maven.modrinth:drop")]["why"]
           and ("1.21.1", "maven.modrinth:fresh") not in got
           and got[("1.21.1", "curse.maven:sw-77")]["to"] == "maven.modrinth:sw:s2" and "switches the pin" in got[("1.21.1", "curse.maven:sw-77")]["why"]
           and [u["ga"] for u in res["unchecked"]] == ["maven.modrinth:down"] and "503" in res["unchecked"][0]["why"]
           and res["checked"] == 8,
           f"updates: a release ticked; a beta, a major jump, a dropped version, a provider switch unticked with the reason; "
           f"the current one not listed; a failed lookup unchecked: {res}")
    # review S2 (security): a registry version string is the publisher's -- `$(...)` or a backtick in it would run in
    # the round's --bump command; such a build is never offered, and the command is quoted
    evil = {"evil": [{"id": "e1", "name": "1.0", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
                     {"id": "e2", "name": "1.1$(touch pwned)`id`", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release",
                      "date": "2026-02"}]}
    res = dependency_updates({"1.21.1": {"maven.modrinth:evil": "maven.modrinth:evil:1.0"}}, {"mr_files": lambda p: evil[p]})
    import shlex
    cmd = bump_command("1.21.1", "maven.modrinth:x", "maven.modrinth:x:1.2", "<checkout of neoforge-{mc}>")
    expect(not res["rows"] and res["unchecked"] and "characters a command must not carry" in res["unchecked"][0]["why"]
           and shlex.split(cmd)[-1] == "maven.modrinth:x=maven.modrinth:x:1.2" and "'<checkout of neoforge-1.21.1>'" in cmd,
           f"a version string with shell syntax is never offered; the --bump command is quoted: {res} {cmd}")
    expect(version_pins(build.replace("${viewer_version}", "v1"), "", f"{BEGIN}\nsubstitute.maven.modrinth\\:viewer=maven.modrinth:viewer:v9\n"
                        f"exclude.maven.modrinth\\:devmod=x\nsubstitute.com.example\\:lib=com.example:lib:1-mc1.21.4\n"
                        f"port_jar.com.example\\:lib=u s\n{END}\n") == {"curse.maven:somelib-111": "curse.maven:somelib-111:222",
                                                                    "maven.modrinth:viewer": "maven.modrinth:viewer:v9"},
           "version_pins: the block's substitutes over build.gradle's, an exclude dropped, a sibling port not a registry pin")
    # pin_roles: the plan's production / dev-only split reads resolve's roles, nothing of its own
    pb = ('dependencies {\n    implementation "curse.maven:somelib-111:222"\n    compileOnly "curse.maven:extra-333:444"\n'
          '    runtimeOnly "maven.modrinth:devmod:abc123"\n    implementation "maven.modrinth:corelib:x1"\n}\n')
    man_ = json.dumps({"files": [{"role": "self", "url": "x"},
                                 {"role": "required", "url": "https://www.curseforge.com/api/v1/mods/111/files/222/download"},
                                 {"role": "extra", "url": "https://www.curseforge.com/api/v1/mods/333/files/444/download"},
                                 {"role": "required", "url": "https://cdn.modrinth.com/data/AbC123/versions/v/c.jar"}]})
    pr = pin_roles(pb, "", man_, {"mr_id": lambda s: {"corelib": "AbC123"}.get(s)})
    expect(pr == {"curse.maven:somelib-111": "required", "curse.maven:extra-333": "extra",
                  "maven.modrinth:devmod": "build-only", "maven.modrinth:corelib": "required"}
           and set(pin_roles(pb, "", "", {"mr_id": lambda s: None}).values()) == {"required"}
           and set(pin_roles(pb, "", "{not json", {"mr_id": lambda s: None}).values()) == {"required"},
           f"pin_roles: the manifest's roles (a Modrinth slug through its id), an unnamed compileOnly/runtimeOnly one "
           f"build-only; no manifest or an unreadable one: every pin required: {pr}")
    # a dependency a version dropped (weekly round 2026-10-21: never re-checked): its base pin, offered as an unticked
    # restore row once a build for that version exists; none for a version that excludes nothing (a single-version fork)
    blk_ = f"{BEGIN}\nexclude.maven.modrinth\\:devmod=no 1.21.4 build (extra)\nexclude.com.example\\:lib=x\n{END}\n"
    dp = dropped_pins(build.replace("${viewer_version}", "v1"), "", blk_)
    expect(list(dp) == ["maven.modrinth:devmod"] and dropped_pins(build, "", "") == {}
           and dropped_pins(build, "", f"{BEGIN}\nsubstitute.maven.modrinth\\:viewer=maven.modrinth:viewer:v9\n{END}\n") == {},
           f"dropped_pins: an excluded registry pin's base coordinate, nothing else: {dp}")
    rf = {"back": [{"id": "k1", "name": "1.0", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
                   {"id": "k4", "name": "1.0+1.21.4", "mcs": ["1.21.4"], "loaders": ["neoforge"], "channel": "release", "date": "2026-05"}],
          "gone": [{"id": "g1", "name": "1.0", "mcs": ["1.21.1"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"}]}
    res = dependency_updates({"1.21.4": {}}, {"mr_files": lambda p_: rf[p_]},
                             {"1.21.4": {"maven.modrinth:back": "maven.modrinth:back:k1", "maven.modrinth:gone": "maven.modrinth:gone:g1"}})
    expect(len(res["rows"]) == 1 and res["rows"][0]["restore"] and res["rows"][0]["to"] == "maven.modrinth:back:k4"
           and not res["rows"][0]["default"] and res["rows"][0]["why"].startswith("restore: dropped at 1.21.4")
           and res["checked"] == 2 and not res["unchecked"]
           and dependency_updates({"1.21.4": {}}, {"mr_files": lambda p_: rf[p_]}) == {"rows": [], "unchecked": [], "checked": 0},
           f"restore: a dropped dependency with a build now is an unticked restore row; one still without none: {res}")
    _check_bump_requirements(expect)


def _check_bump_requirements(expect):
    """A bump's newer build is read for what it needs (weekly round 2026-11-18): a NeoForge minimum above the version's
    NeoForge puts the move on the same row and command; none meeting it unticks the row; an unreadable jar is said, not
    raised; resolve --neoforge moves the version's NeoForge on a version branch and on a single-version checkout."""
    import contextlib, io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("META-INF/neoforge.mods.toml", 'modLoader="javafml"\n[[mods]]\nmodId="examplemod"\n'
                   '[[dependencies.examplemod]]\nmodId="neoforge"\ntype="required"\nversionRange="[26.3.0.97,)"\n'
                   '[[dependencies.examplemod]]\nmodId="minecraft"\ntype="required"\nversionRange="[26.3,26.3.1)"\n'
                   '[[dependencies.examplemod]]\nmodId="examplelib"\ntype="required"\nversionRange="[2.0,)"\n'
                   '[[dependencies.examplemod]]\nmodId="viewer"\ntype="optional"\nversionRange="[1,)"\n')
    reqs = jar_requirements(buf.getvalue())
    expect([(d["mod"], d["range"], d["required"]) for d in reqs] == [("neoforge", "[26.3.0.97,)", True),
           ("minecraft", "[26.3,26.3.1)", True), ("examplelib", "[2.0,)", True), ("viewer", "[1,)", False)],
           f"jar_requirements reads each [[dependencies]] table: {reqs}")
    expect(range_floor("[26.3.0.97,)") == "26.3.0.97" and range_floor("(,2.0]") is None and range_floor("1.2") == "1.2",
           "range_floor: the lowest version a range admits")
    files = {"cur": [{"id": "c1", "name": "16.0", "mcs": ["26.3"], "loaders": ["neoforge"], "channel": "release", "date": "2026-01"},
                     {"id": "c2", "name": "16.1", "mcs": ["26.3"], "loaders": ["neoforge"], "channel": "release", "date": "2026-05"}]}
    pins = {"26.3": {"maven.modrinth:cur": "maven.modrinth:cur:c1"}}
    lk = lambda newest, jr=None: {"mr_files": lambda p_: files[p_], "neo_newest": lambda mc: newest,
                                  "jar_reqs": jr or (lambda c: jar_requirements(buf.getvalue()))}
    r = dependency_updates(pins, lk("26.3.0.113"), None, {"26.3": "26.3.0.76"})["rows"][0]
    expect(r["neo"] == {"from": "26.3.0.76", "needs": "26.3.0.97", "to": "26.3.0.97"} and r["default"]
           and r["requires"] == ["examplelib [2.0,)"],
           f"a bump whose build needs a newer NeoForge carries the move, still ticked: {r}")
    expect(bump_command("26.3", "maven.modrinth:cur", r["to"], neo=r["neo"]["to"]).endswith(
           "--bump maven.modrinth:cur=maven.modrinth:cur:c2 --neoforge 26.3.0.97"), "the one command moves both")
    r = dependency_updates(pins, lk("26.3.0.113"), None, {"26.3": "26.3.0.100"})["rows"][0]
    expect("neo" not in r and r["default"], f"a NeoForge already new enough: no move: {r}")
    r = dependency_updates(pins, lk("26.3.0.90"), None, {"26.3": "26.3.0.76"})["rows"][0]
    expect(r["neo"]["to"] is None and not r["default"] and "no NeoForge build for 26.3 meets it" in r["why"],
           f"no NeoForge build meets it: unticked, said: {r}")
    r = dependency_updates(pins, lk("26.3.0.113", lambda c: (_ for _ in ()).throw(OSError("offline"))), None,
                           {"26.3": "26.3.0.76"})["rows"][0]
    expect(r["default"] and "offline" in r.get("requires_unchecked", "") and "neo" not in r,
           f"an unreadable jar is said, the box offered as before: {r}")
    r = dependency_updates(pins, {"mr_files": lambda p_: files[p_]}, None, {"26.3": "26.3.0.76"})["rows"][0]
    expect("neo" not in r and "requires_unchecked" not in r, "a stand-in lookup with no jar reader skips the check")
    with tempfile.TemporaryDirectory() as td:
        vb, sv = pathlib.Path(td) / "vb", pathlib.Path(td) / "sv"
        (vb / ".port/26.3").mkdir(parents=True); sv.mkdir()
        (vb / "gradle.properties").write_bytes(b"minecraft_version=26.3\r\nneo_version=26.3.0.76\r\n")
        (vb / ".port/26.3/branch.properties").write_bytes(b"prop.minecraft_version=26.3\nprop.neo_version=26.3.0.76\n")
        (sv / "gradle.properties").write_bytes(b"minecraft_version=26.3\nneo_version=26.3.0.76\nmod_id=examplemod\n")
        say = []
        expect(set_neoforge(vb, "26.3", "26.3.0.113", say.append) == 0
               and (vb / "gradle.properties").read_bytes() == b"minecraft_version=26.3\r\nneo_version=26.3.0.113\r\n"
               and (vb / ".port/26.3/branch.properties").read_bytes()
               == b"prop.minecraft_version=26.3\nprop.neo_version=26.3.0.113\n",
               f"version branch: both keys moved, line endings kept: {say}")
        expect(set_neoforge(sv, "26.3", "26.3.0.113", say.append) == 0
               and (sv / "gradle.properties").read_bytes() == b"minecraft_version=26.3\nneo_version=26.3.0.113\nmod_id=examplemod\n",
               "single-version: gradle.properties' neo_version moved, nothing else")
        ns = argparse.Namespace(repo=str(sv), target="26.3", neoforge="26.3.0.120", bump=[], bump_all=False, dry_run=False)
        with contextlib.redirect_stdout(io.StringIO()):
            rc_ = cmd_resolve(ns)
        expect(rc_ == 0 and b"neo_version=26.3.0.120" in (sv / "gradle.properties").read_bytes(),
               f"single-version: resolve --neoforge alone (a library's implied move) moves it and succeeds: {rc_}")
        expect(set_neoforge(sv, "26.3", "26.2.0.90", say.append) == 2
               and b"26.3.0.120" in (sv / "gradle.properties").read_bytes(),
               "a NeoForge build of another Minecraft line is refused, nothing written")


# port-ci.py dep_jars' rendering of one --dep-jar step, for the self-check where port-ci.py is not beside this file
DEP_JAR_STEP = (
    "      - name: examplelib 2.0 from the examplelib-2.0-mc1.21.1 release into mavenLocal (pinned by sha256)\n"
    "        run: |\n"
    "          mkdir -p \"$HOME/.m2/repository/com/example/examplelib/2.0\"\n"
    "          curl -fsSL -o \"$HOME/.m2/repository/com/example/examplelib/2.0/examplelib-2.0.jar\" "
    "\"https://github.com/owner/examplelib/releases/download/examplelib-2.0-mc1.21.1/examplelib-2.0.jar\"\n"
    "          echo \"{sha}  $HOME/.m2/repository/com/example/examplelib/2.0/examplelib-2.0.jar\" | sha256sum -c -\n"
    "          echo '<project><modelVersion>4.0.0</modelVersion><groupId>com.example</groupId><artifactId>examplelib"
    "</artifactId><version>2.0</version><packaging>jar</packaging></project>' > "
    "\"$HOME/.m2/repository/com/example/examplelib/2.0/examplelib-2.0.pom\"")


def several_mods_fixture(root, mc, lib_tag="examplelib-1.0-mc1.21.1", zeta_tag=None, sha_of=None):
    """A repository of two mods (alpha/, zeta/, a shared/ folder; no mod_id at the root) whose Port CI workflows
    port-ci-alpha.yml and port-ci-zeta.yml each --dep-jar a jar of owner/examplelib's release: alpha's named in its
    build.gradle, zeta's (another artifact of the release) named by no build -- a workflow-only pin. Also used by
    tools/round.py's and tools/fork-branches.py's self-checks."""
    root = pathlib.Path(root)
    pc = _port_ci()
    sha_of = sha_of or (lambda url: hashlib.sha256(url.encode("utf-8")).hexdigest())
    w = lambda rel, t: ((root / rel).parent.mkdir(parents=True, exist_ok=True), (root / rel).write_text(t, encoding="utf-8"))
    w("gradle.properties", "org.gradle.jvmargs=-Xmx2G\n")
    w("shared/level.gradle", "// shared\n")
    specs = {"alpha": f"owner/examplelib@{lib_tag}/examplelib-1.0.jar=com.example:examplelib:1.0",
             "zeta": f"owner/examplelib@{zeta_tag or lib_tag}/examplelib-core-1.0.jar=com.example:examplelib-core:1.0"}
    for n in ("alpha", "zeta"):
        w(f"{n}/gradle.properties", f"mod_id=example{n}\nmod_version=0.1.0\nminecraft_version={mc}\nneo_version=21.1.1\n"
                                    "lib_version=1.0\n")
        w(f"{n}/build.gradle", "apply from: '../shared/level.gradle'\ndependencies {\n"
          + ('    implementation "com.example:examplelib:1.0"\n    implementation "curse.maven:somelib-111:999"\n' if n == "alpha"
             else '    implementation "com.example:examplelib-core:${lib_version}"\n') + "}\n")
        w(f".github/workflows/port-ci-{n}.yml",
          f'name: Port CI {n}\non:\n  push:\n    paths: ["{n}/**", "shared/**", ".github/workflows/port-ci-{n}.yml"]\n'
          "jobs:\n  gates:\n    steps:\n"
          f'      - run: curl -fsSL -o "$RUNNER_TEMP/kit.tar.gz" https://example.invalid/port-ci-kit-v9/port-ci-kit-v9.tar.gz\n'
          f'          echo "{"a" * 64}  $RUNNER_TEMP/kit.tar.gz" | sha256sum -c -\n'
          + pc.dep_jars([specs[n]], sha_of=sha_of) + "\n"
          f'      - run: python3 .port-tools/tools/ci-gates.py --repo {n} --modid "example{n}" --gatec "launch,spawn"\n')
    w(".github/workflows/ci.yml", "name: the repository's own CI\n")
    return specs


def _check_fork_gatec_library(expect):
    """Library first (#308): a library release whose GATES.md at the tag records the fork's own Gate C (ci-gates.py,
    .port/<mc>/gate-c.json) PASS has green gates (gates_at_tag, the check library_prerelease and the release-side done
    list read), as a built-in Gate C does; with A/B rows only it has none. Needs tools/fork-branches.py, which the Port
    CI kit does not ship: skipped there, saying so."""
    if not (ROOT / "tools/fork-branches.py").is_file():
        print("layer-deps self-check: the fork's own Gate C library check skipped: tools/fork-branches.py is not here "
              "(the Port CI kit)")
        return
    saved = {k: os.environ.get(k) for k in (GIT_URL_ENV, CACHE_ENV)}
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td).resolve()
        lib = td / "owner" / "lib"
        (lib / ".port/1.21.4").mkdir(parents=True)
        g = lambda *a: subprocess.run(["git", "-C", str(lib), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                       *a], capture_output=True, text=True, encoding="utf-8")
        g("init", "-q", "-b", "neoforge-1.21.4")
        g("config", "core.autocrlf", "false")
        (lib / "gradle.properties").write_text("mod_id=examplelib\nminecraft_version=1.21.4\n", encoding="utf-8")
        (lib / ".port/1.21.4/branch.properties").write_text("parent=neoforge-1.21.1\nlibrary=true\n", encoding="utf-8")
        (lib / "Lib.java").write_text("class Lib {}\n", encoding="utf-8")
        g("add", "-A")
        g("commit", "-qm", "the library")
        c = g("rev-parse", "--short", "HEAD").stdout.strip()

        def tagged(tag, gate_rows):
            (lib / ".port/1.21.4/GATES.md").write_text(
                f"Gates for `examplelib` at `{c}` for Minecraft 1.21.4 (full environment)\n\n| check | result | detail |\n"
                "|---|---|---|\n| Gate A -- mixin-config integrity | PASS | 1 test(s) |\n"
                "| Gate B -- headless server loads the mod, GameTests | PASS | 4 required test(s) passed |\n" + gate_rows,
                encoding="utf-8")
            g("add", "-A")
            g("commit", "-qm", "gate record")
            g("tag", tag)
        tagged("examplelib-1.0-mc1.21.4", "")
        tagged("examplelib-1.1-mc1.21.4", "| Gate C -- fork's own (`tools/gate/rig.sh`, release set) | PASS | "
                                          "`tools/gate/rig.sh smoke` (release_args) exited 0 in 31.0 min |\n")
        try:
            os.environ[GIT_URL_ENV] = str(td) + "/{repo}"
            os.environ[CACHE_ENV] = str(td / "cache")
            own = gates_at_tag("owner/lib", "examplelib-1.1-mc1.21.4", "1.21.4")
            ab = gates_at_tag("owner/lib", "examplelib-1.0-mc1.21.4", "1.21.4")
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        expect(own == [], f"library first: the fork's own Gate C PASS in GATES.md at the tag is green gates: {own}")
        expect(any("no green Gate C" in w for w in ab), f"library first: A/B rows only are not: {ab}")


def _check_several_mods(expect):
    """A REPOSITORY OF SEVERAL MODS (#274 C2): every reader takes the union of the mods' workflows and builds; the same
    coordinate pinned differently is refused naming both workflows; resolve --port-release re-pins a workflow-only pin
    like a named one; head-repin regenerates each mod's workflow; a one-mod workflow-only pin gets its row too."""
    import contextlib, io
    if not (ROOT / "tools/port-ci.py").is_file():
        # the Port CI kit ships layer-deps.py without port-ci.py (a fork's CI never runs head-repin, the round does,
        # from a full checkout): these checks render workflows with it, so the kit's verify skips them, saying so
        print("layer-deps: several-mods checks skipped: tools/port-ci.py is not here (the Port CI kit)")
        return
    with tempfile.TemporaryDirectory() as td:
        m = pathlib.Path(td) / "multi"
        several_mods_fixture(m, "1.21.4")
        expect(sorted(fork_port_deps(m)) == ["com.example:examplelib", "com.example:examplelib-core"],
               f"the pins: the union of both mods' workflows: {sorted(fork_port_deps(m))}")
        expect([p_ for p_, _t in build_files(m)] == ["alpha/build.gradle", "zeta/build.gradle"]
               and [f"{d['group']}:{d['module']}" for d in fork_gradle_deps(m)] == ["com.example:examplelib",
                                                                                     "curse.maven:somelib-111"],
               f"the builds: each mod folder's (no root build.gradle): {build_files(m)}")
        (m / ".port/1.21.4").mkdir(parents=True, exist_ok=True)
        (m / ".port/1.21.4/mods-off.txt").write_text("zeta until modrinth:some-pack  # no build yet\n", encoding="utf-8")
        expect([p_ for p_, _t in build_files(m)] == ["alpha/build.gradle", "zeta/build.gradle"],
               "mods-off.txt with no branch.properties (not a version branch): every mod's build, as before")
        (m / ".port/1.21.4/branch.properties").write_text("minecraft_version=1.21.4\n", encoding="utf-8")
        expect([p_ for p_, _t in build_files(m)] == ["alpha/build.gradle"],
               f"a version branch: the mod it leaves off is not resolved: {build_files(m)}")
        for f_ in ("mods-off.txt", "branch.properties"):
            (m / ".port/1.21.4" / f_).unlink()
        shutil.rmtree(m / ".port")
        expect([r["module"] for r in workflow_only(fork_port_deps(m), fork_gradle_deps(m))] == ["examplelib-core"],
               "zeta's --dep-jar no build names: a workflow-only row")
        (m / ".port/1.21.4").mkdir(parents=True)
        (m / ".port/1.21.4/branch.properties").write_text("parent=neoforge-1.21.1\n", encoding="utf-8")
        expect(branch_target(m, "1.21.4") and not branch_target(m, "1.21.5"),
               "a version branch of several mods: the version every mod folder names")
        # resolve --port-release: both pins re-pinned through resolve_port (the release's asset list, the download and
        # its sha256), the workflow-only one exactly as the named one
        G, saved = globals(), {k: globals()[k] for k in ("release_assets", "_get")}
        rel = ("examplelib-1.1-mc1.21.4", ["examplelib-1.1.jar", "examplelib-core-1.1.jar", "examplelib-1.1-sources.jar"])
        G["release_assets"] = lambda repo, tag, get=None: (
            [(n, f"https://github.com/{repo}/releases/download/{tag}/{n}") for n in rel[1]], None)
        G["_get"] = lambda url, headers=None: f"jar at {url}".encode("utf-8")
        old_m2 = os.environ.get("MMVU_M2_REPO")
        os.environ["MMVU_M2_REPO"] = str(pathlib.Path(td) / "m2")
        try:
            lk = {"cf": lambda: None, "library_done": lambda r, co, t: (True, "fake done", []),
                  "curse": lambda d, t, cf, c: {"to": f"maven.modrinth:{d['module']}:v{t}", "source": "fake"}}
            rows, stop = resolve(m, "1.21.4", {"owner/examplelib": rel[0]}, lk)
            by = {r["module"]: r for r in rows}
            expect(stop is None and by["examplelib-core"].get("to") == "com.example:examplelib-core:1.1-mc1.21.4"
                   and by["examplelib-core"]["role"] == "required"
                   and by["examplelib-core"]["pin"].startswith(f"https://github.com/owner/examplelib/releases/download/"
                                                               f"{rel[0]}/examplelib-core-1.1.jar ")
                   and by["examplelib"]["pin"].split()[0].endswith("/examplelib-1.1.jar") and "somelib-111" in by,
                   f"--port-release: the workflow-only pin re-pinned like the named one: {stop} {rows}")
            write(m, "1.21.4", rows, stop)
            props = (m / ".port/1.21.4/branch.properties").read_text(encoding="utf-8")
            sha = hashlib.sha256(f"jar at https://github.com/owner/examplelib/releases/download/{rel[0]}/"
                                 "examplelib-core-1.1.jar".encode("utf-8")).hexdigest()
            expect("substitute.com.example\\:examplelib-core=com.example:examplelib-core:1.1-mc1.21.4\n" in props
                   and f"port_jar.com.example\\:examplelib-core=https://github.com/owner/examplelib/releases/download/"
                       f"{rel[0]}/examplelib-core-1.1.jar {sha}\n" in props
                   and "port_jar.com.example\\:examplelib=" in props,
                   f"branch.properties: port_jar./substitute. for the workflow-only pin as for the named one: {props}")
            expect(sorted(sibling_substitutes(m, "1.21.4")) == ["com.example:examplelib", "com.example:examplelib-core"],
                   f"sibling_substitutes: both mods' siblings: {sibling_substitutes(m, '1.21.4')}")
        finally:
            G.update(saved)
            if old_m2 is None:
                os.environ.pop("MMVU_M2_REPO", None)
            else:
                os.environ["MMVU_M2_REPO"] = old_m2
        got = []
        install_workflow_pins(m, pin_jar=lambda ga, v, val: (got.append((ga, v)), (True, "fake"))[1])
        expect(got == [("com.example:examplelib", "1.0"), ("com.example:examplelib-core", "1.0")],
               f"install_workflow_pins: every mod's pins: {got}")
        # the same coordinate pinned differently by two mods' workflows: refused, naming both
        c = pathlib.Path(td) / "conflict"
        several_mods_fixture(c, "1.21.4")
        zf = c / ".github/workflows/port-ci-zeta.yml"
        zf.write_text(zf.read_text(encoding="utf-8").replace("examplelib-core", "examplelib").replace("lib-1.0-mc", "lib-0.9-mc"),
                      encoding="utf-8")
        try:
            fork_port_deps(c)
            err = ""
        except ValueError as e:
            err = str(e)
        expect("port-ci-alpha.yml" in err and "port-ci-zeta.yml" in err and "com.example:examplelib" in err,
               f"one coordinate pinned differently by two mods: an error naming both workflows: {err!r}")
        (c / ".port/1.21.4").mkdir(parents=True)
        (c / ".port/1.21.4/branch.properties").write_text("x=1\n", encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_resolve(argparse.Namespace(repo=str(c), target="1.21.4", port_checkout=[], port_release=[],
                                                dry_run=True, bump=[], bump_all=False))
        expect(rc == 2 and "port-ci-zeta.yml" in buf.getvalue(), f"resolve refuses it (exit 2): {rc} {buf.getvalue()}")
        # a CurseForge/Modrinth dependency two mods' builds pin at different files: refused, naming both builds; the
        # same file in both is one row
        r_ = pathlib.Path(td) / "registry"
        several_mods_fixture(r_, "1.21.4")
        zb = r_ / "zeta/build.gradle"
        zb.write_text(zb.read_text(encoding="utf-8").replace("dependencies {\n", "dependencies {\n    implementation "
                                                             "\"curse.maven:somelib-111:999\"\n"), encoding="utf-8")
        expect([f"{d['group']}:{d['module']}" for d in fork_gradle_deps(r_)].count("curse.maven:somelib-111") == 1,
               "the same registry build pinned by two mods: one row, no error")
        zb.write_text(zb.read_text(encoding="utf-8").replace("somelib-111:999", "somelib-111:998"), encoding="utf-8")
        try:
            fork_gradle_deps(r_)
            err = ""
        except ValueError as e:
            err = str(e)
        expect("alpha/build.gradle" in err and "zeta/build.gradle" in err and "curse.maven:somelib-111" in err
               and ":999" in err and ":998" in err,
               f"a registry dependency two mods pin at different builds: an error naming both builds and both: {err!r}")
        (r_ / ".port/1.21.4").mkdir(parents=True)
        (r_ / ".port/1.21.4/branch.properties").write_text("x=1\n", encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_resolve(argparse.Namespace(repo=str(r_), target="1.21.4", port_checkout=[], port_release=[],
                                                dry_run=True, bump=[], bump_all=False))
        expect(rc == 2 and "zeta/build.gradle" in buf.getvalue(), f"resolve refuses it (exit 2): {rc} {buf.getvalue()}")
        # head-repin: each mod's workflow that pins the library regenerated with its new release's assets
        h = pathlib.Path(td) / "head"
        several_mods_fixture(h, "1.21.1")
        (h / ".github/workflows/port-ci-other.yml").write_text("name: the repository's own\n", encoding="utf-8")
        cmds, out = [], []
        assets = lambda repo, tag: (["examplelib-1.1.jar", "examplelib-core-1.1.jar", "examplelib-1.1-sources.jar"], None)
        rc = head_repin(h, {"owner/examplelib": "examplelib-1.1-mc1.21.1"}, "neoforge-1.21.1", assets,
                        runner=lambda cmd: (cmds.append(cmd), 0)[1], say=out.append)
        dep = lambda cmd: [cmd[i + 1] for i in range(len(cmd) - 1) if cmd[i] == "--dep-jar"]
        expect(rc == 0 and len(cmds) == 2
               and [c_[c_.index("--mod-dir") + 1] for c_ in cmds] == ["alpha", "zeta"]
               and dep(cmds[0]) == ["owner/examplelib@examplelib-1.1-mc1.21.1/examplelib-1.1.jar=com.example:examplelib:1.0"]
               and dep(cmds[1]) == ["owner/examplelib@examplelib-1.1-mc1.21.1/examplelib-core-1.1.jar="
                                    "com.example:examplelib-core:1.0"]
               and all(c_[-3:] == ["--branch", "neoforge-1.21.1", "--no-commit"] and c_[c_.index("--kit-version") + 1] == "9"
                       and "--also-path" in c_ for c_ in cmds),
               f"head-repin: each mod's workflow, its own options and kit, the new release's asset: {rc} {cmds} {out}")
        cmds.clear()
        rc = head_repin(h, {"owner/other": "other-1.0-mc1.21.1"}, "neoforge-1.21.1", assets,
                        runner=lambda cmd: (cmds.append(cmd), 0)[1], say=out.append)
        expect(rc == 2 and not cmds and "owner/other" in out[-1], f"a library no workflow pins: exit 2: {out[-1:]}")
        rc = head_repin(h, {"owner/examplelib": "examplelib-1.1-mc1.21.1"}, "neoforge-1.21.1",
                        lambda r, t: (["other-1.1.jar"], None), runner=lambda cmd: (cmds.append(cmd), 0)[1], say=out.append)
        expect(rc == 2 and not cmds and "no asset" in out[-1], f"a release with no asset for the pin: exit 2: {out[-1:]}")
        # split pins: both mods pin examplelib (the same coordinate) at DIFFERENT releases -- head-repin moves both to the
        # new release and says so per workflow; the union check accepts it only for the library re-pinned here
        sp = pathlib.Path(td) / "split"
        several_mods_fixture(sp, "1.21.1")
        zf_ = sp / ".github/workflows/port-ci-zeta.yml"
        zf_.write_text(zf_.read_text(encoding="utf-8").replace("examplelib-core", "examplelib")
                       .replace("examplelib-1.0-mc1.21.1", "examplelib-0.9-mc1.21.1"), encoding="utf-8")
        try:
            fork_port_deps(sp)
            split_err = ""
        except ValueError as e:
            split_err = str(e)
        expect("pinned differently" in split_err, f"split pins with no re-pin: still refused: {split_err!r}")
        cmds, out = [], []
        rc = head_repin(sp, {"owner/examplelib": "examplelib-1.1-mc1.21.1"}, "neoforge-1.21.1", assets,
                        runner=lambda cmd: (cmds.append(cmd), 0)[1], say=out.append)
        both = "owner/examplelib@examplelib-1.1-mc1.21.1/examplelib-1.1.jar=com.example:examplelib:1.0"
        expect(rc == 0 and len(cmds) == 2 and all(dep(c_) == [both] for c_ in cmds)
               and any("alpha examplelib-1.0-mc1.21.1 -> examplelib-1.1-mc1.21.1" in o
                       and "zeta examplelib-0.9-mc1.21.1 -> examplelib-1.1-mc1.21.1" in o for o in out),
               f"head-repin: split pins of the re-pinned library move to its one new release, reported per workflow: "
               f"{rc} {cmds} {out}")
        # the results would differ (the two pin different coordinate versions): refused, naming both
        zf_.write_text(zf_.read_text(encoding="utf-8").replace("examplelib/1.0", "examplelib/0.9")
                       .replace("<version>1.0</version>", "<version>0.9</version>")
                       .replace("examplelib 1.0 from", "examplelib 0.9 from"), encoding="utf-8")
        expect({pd["version"] for _p, t_ in workflows(sp) for pd in port_deps(t_).values()} == {"1.0", "0.9"},
               "fixture: the two mods now pin examplelib at different coordinate versions")
        cmds, out = [], []
        rc = head_repin(sp, {"owner/examplelib": "examplelib-1.1-mc1.21.1"}, "neoforge-1.21.1", assets,
                        runner=lambda cmd: (cmds.append(cmd), 0)[1], say=out.append)
        expect(rc == 2 and not cmds and any("pinned differently" in o for o in out),
               f"split pins whose re-pin results would differ: refused before anything is written: {rc} {out}")
        # ... unless no build names the coordinate (the jar is read by file or from a lock, as a level build reads its
        # core) and each pin is its release's own version: then both follow the new release to one pin
        for n_ in ("alpha", "zeta"):
            (sp / n_ / "build.gradle").write_text("apply from: '../shared/level.gradle'\n", encoding="utf-8")
        cmds, out = [], []
        rc = head_repin(sp, {"owner/examplelib": "examplelib-1.1-mc1.21.1"}, "neoforge-1.21.1", assets,
                        runner=lambda cmd: (cmds.append(cmd), 0)[1], say=out.append)
        one_pin = "owner/examplelib@examplelib-1.1-mc1.21.1/examplelib-1.1.jar=com.example:examplelib:1.1"
        expect(rc == 0 and len(cmds) == 2 and all(dep(c_) == [one_pin] for c_ in cmds)
               and any("alpha examplelib-1.0-mc1.21.1 -> examplelib-1.1-mc1.21.1" in o
                       and "zeta examplelib-0.9-mc1.21.1 -> examplelib-1.1-mc1.21.1" in o for o in out),
               f"head-repin: split pins at their releases' own versions, named by no build, end on the new release's "
               f"version: {rc} {cmds} {out}")
        expect(follows_tag("1.0.11", "examplemod-1.0.11-mc1.21.8") and follows_tag("1.0.11-mc1.21.8", "examplemod-1.0.11-mc1.21.8")
               and not follows_tag("1.0", "examplemod-1.0.11-mc1.21.8") and not follows_tag("", "x-1.0"),
               "follows_tag: the version is one dash-separated part of the tag (or its tail)")
        expect(tag_followed_version("1.0.11", "examplemod-1.0.11-mc1.21.8", "examplemod-1.0.12-mc1.21.8") == "1.0.12"
               and tag_followed_version("1.0.11-mc1.21.8", "examplemod-1.0.11-mc1.21.8", "examplemod-1.0.12-mc1.21.8")
               == "1.0.12-mc1.21.8"
               and tag_followed_version("1.0.11", "examplemod-1.0.11-mc1.21.8", "othermod-1.0.12-mc1.21.8") is None
               and tag_followed_version("1.0.11", "examplemod-1.0.11-mc1.21.8", "examplemod-1.0.12-mc1.21.10") is None
               and tag_followed_version("2.0", "examplemod-1.0.11-mc1.21.8", "examplemod-1.0.12-mc1.21.8") is None,
               "tag_followed_version: the new tag's version in the same place, or None (the coordinate is kept)")
        # resolve --port-release on a version branch with split pins of the released library: no longer refused upfront
        c2 = pathlib.Path(td) / "split-vb"
        several_mods_fixture(c2, "1.21.4")
        z2 = c2 / ".github/workflows/port-ci-zeta.yml"
        z2.write_text(z2.read_text(encoding="utf-8").replace("examplelib-core", "examplelib").replace("lib-1.0-mc", "lib-0.9-mc"),
                      encoding="utf-8")
        expect(sorted(fork_port_deps(c2, ["Owner/ExampleLib"])) == ["com.example:examplelib"],
               "fork_port_deps: split pins of a library this run re-pins are accepted (any case)")
        try:
            fork_port_deps(c2, ["owner/other"])
            other_err = ""
        except ValueError as e:
            other_err = str(e)
        expect("pinned differently" in other_err, "split pins of a library this run does NOT re-pin: still refused")
        # one mod: a workflow-only pin gets its row too; the head's one workflow regenerated as before
        one = pathlib.Path(td) / "one"
        (one / ".github/workflows").mkdir(parents=True)
        (one / "gradle.properties").write_text("mod_id=examplemod\nminecraft_version=1.21.1\nneo_version=21.1.1\n",
                                               encoding="utf-8")
        (one / "build.gradle").write_text('dependencies {\n    implementation files("libs/x.jar")\n}\n', encoding="utf-8")
        (one / ".github/workflows/port-ci.yml").write_text(
            (h / ".github/workflows/port-ci-zeta.yml").read_text(encoding="utf-8").replace("--repo zeta", "--repo ."),
            encoding="utf-8")
        expect([r["module"] for r in workflow_only(fork_port_deps(one), fork_gradle_deps(one))] == ["examplelib-core"],
               "one mod: a --dep-jar no build names gets its row")
        cmds.clear()
        rc = head_repin(one, {"owner/examplelib": "examplelib-1.1-mc1.21.1"}, "neoforge-1.21.1", assets,
                        runner=lambda cmd: (cmds.append(cmd), 0)[1], say=out.append)
        expect(rc == 0 and len(cmds) == 1 and "--mod-dir" not in cmds[0] and cmds[0][cmds[0].index("--modid") + 1] == "examplezeta",
               f"one mod: its port-ci.yml regenerated alone: {cmds}")


def _check_install_pins(expect):
    """install_pins: the version's pins into ~/.m2 (a stand-in download, a temporary home), sha256-checked, a jar there
    with that sha256 never fetched again; a single-version fork with pins gets them, one without is untouched."""
    global _get
    jar = b"PK\x03\x04 a library jar"
    sha = hashlib.sha256(jar).hexdigest()
    url = "https://github.com/owner/examplelib/releases/download/examplelib-1.0-mc1.21.1/examplelib-1.0_a.jar"
    fetched, keep_get, keep_env = [], _get, {k: os.environ.get(k) for k in ("HOME", "USERPROFILE")}
    _get = lambda u, headers=None: (fetched.append(u), jar)[1]
    with tempfile.TemporaryDirectory() as td:
        home = pathlib.Path(td) / "home"
        home.mkdir()
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)
        try:
            m2 = home / ".m2/repository/com/example/examplelib/1.0-mc1.21.1/examplelib-1.0-mc1.21.1.jar"
            for kind, mc in (("single-version", "1.21.1"), ("version-branch", "1.21.4")):
                repo = pathlib.Path(td) / kind
                (repo / ".port" / mc).mkdir(parents=True)
                (repo / "gradle.properties").write_text(f"minecraft_version={mc}\n", encoding="utf-8")
                (repo / ".port" / mc / "branch.properties").write_text(
                    f"{BEGIN}\nsubstitute.com.example\\:examplelib=com.example:examplelib:1.0-mc{mc}\n"
                    f"port_jar.com.example\\:examplelib={url} {sha}\n{END}\n", encoding="utf-8")
                want = m2.parent.parent / f"1.0-mc{mc}" / f"examplelib-1.0-mc{mc}.jar"
                del fetched[:]
                r1 = install_pins(repo, mc)
                r2 = install_pins(repo, mc)
                expect(len(r1) == 1 and r1[0][0] and want.read_bytes() == jar and want.with_suffix(".pom").is_file()
                       and len(r2) == 1 and r2[0][0] and "already in mavenLocal" in r2[0][1] and fetched == [url],
                       f"install_pins on a {kind} branch: installed under the substitute's coordinate, sha256-checked, "
                       f"not fetched again: {r1} {r2} {fetched}")
                want.parent.mkdir(parents=True, exist_ok=True)
                want.write_bytes(b"a stale jar")
                r3 = install_pins(repo, mc)
                expect(r3 and r3[0][0] and want.read_bytes() == jar and f"REPLACED {want.as_posix()} (sha256 "
                       f"{hashlib.sha256(b'a stale jar').hexdigest()[:12]} -> {sha[:12]})" in r3[0][1],
                       f"a jar there with another sha256 is replaced, and said so: {r3}")
            bad_ = pathlib.Path(td) / "bad"
            (bad_ / ".port/1.21.1").mkdir(parents=True)
            (bad_ / ".port/1.21.1/branch.properties").write_text(
                f"substitute.com.example\\:other=com.example:other:2.0\nport_jar.com.example\\:other={url} {'0' * 64}\n",
                encoding="utf-8")
            r4 = install_pins(bad_, "1.21.1")
            expect(len(r4) == 1 and not r4[0][0] and "sha256" in r4[0][1]
                   and not (home / ".m2/repository/com/example/other").exists(), f"a sha256 mismatch installs nothing: {r4}")
            # a single-version head pins its library in its Port CI workflow (port-ci.py --dep-jar), not in .port/;
            # the step is port-ci.py's own rendering where it is beside this file, else (the Port CI kit, which does not
            # ship port-ci.py) the copy below, which must stay what port-ci.py renders
            pin = "owner/examplelib@examplelib-2.0-mc1.21.1/examplelib-2.0.jar=com.example:examplelib:2.0"
            step = DEP_JAR_STEP.replace("{sha}", sha)
            if (ROOT / "tools/port-ci.py").is_file():
                import importlib.util as _iu
                _sp = _iu.spec_from_file_location("port_ci_for_layer_deps", ROOT / "tools/port-ci.py")
                pc = _iu.module_from_spec(_sp)
                _sp.loader.exec_module(pc)
                rendered = pc.dep_jars([pin], sha_of=lambda u: sha)
                expect(rendered == step, "the self-check's copy of port-ci.py's --dep-jar step is what port-ci.py renders "
                                         "(update DEP_JAR_STEP in layer-deps.py with it)")
                step = rendered
            head_ = pathlib.Path(td) / "head"
            (head_ / ".github/workflows").mkdir(parents=True)
            (head_ / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
            (head_ / ".github/workflows/port-ci.yml").write_text(
                "jobs:\n  gates:\n    steps:\n" + step + "\n", encoding="utf-8")
            del fetched[:]
            w1 = install_workflow_pins(head_)
            hw = home / ".m2/repository/com/example/examplelib/2.0/examplelib-2.0.jar"
            expect(len(w1) == 1 and w1[0][0] and hw.read_bytes() == jar and fetched == [
                       "https://github.com/owner/examplelib/releases/download/examplelib-2.0-mc1.21.1/examplelib-2.0.jar"]
                   and install_pins(head_, "1.21.1") == [],
                   f"a single-version head: its workflow's --dep-jar installed at the step's coordinate: {w1} {fetched}")
            (head_ / ".github/workflows/port-ci.yml").write_text("jobs: {}\n", encoding="utf-8")
            expect(install_workflow_pins(head_) == [] and install_workflow_pins(pathlib.Path(td) / "nofile") == [],
                   "a workflow with no --dep-jar step, or none, installs nothing")
            # a private repository (MMVU_M2_REPO, round.py's version-branch dependent gate): installs go there, ~/.m2
            # is not touched; each file is written through a temporary file, none left behind
            priv, keep_m2 = pathlib.Path(td) / "private-m2", os.environ.get("MMVU_M2_REPO")
            os.environ["MMVU_M2_REPO"] = str(priv)
            try:
                before_ = sorted(str(p) for p in home.rglob("*"))
                install_m2("com.example:cand", "1.0-mc1.21.4", b"the candidate")
                pj = priv / "com/example/cand/1.0-mc1.21.4/cand-1.0-mc1.21.4.jar"
                expect(pj.is_file() and pj.read_bytes() == b"the candidate" and sorted(str(p) for p in home.rglob("*")) == before_
                       and not [p for p in priv.rglob("*.tmp")] and pj.with_suffix(".pom").is_file()
                       and m2_root() == priv,
                       "MMVU_M2_REPO: an install goes into the private repository, atomically, ~/.m2 untouched")
            finally:
                os.environ.pop("MMVU_M2_REPO", None)
                if keep_m2 is not None:
                    os.environ["MMVU_M2_REPO"] = keep_m2
            none_ = pathlib.Path(td) / "nopins"
            (none_ / ".port/1.21.1").mkdir(parents=True)
            (none_ / ".port/1.21.1/branch.properties").write_text("upstream_commit=abc\n", encoding="utf-8")
            before = sorted(str(p) for p in home.rglob("*"))
            del fetched[:]
            expect(install_pins(none_, "1.21.1") == [] and install_pins(pathlib.Path(td) / "nofile", "1.21.1") == []
                   and not fetched and sorted(str(p) for p in home.rglob("*")) == before,
                   "a single-version fork without pins (or without the file) is untouched")
        finally:
            _get = keep_get
            for k, v in keep_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


PORT_JAR = re.compile(r"(?m)^port_jar\.(.+?)=(https://github\.com/[\w.-]+/[\w.-]+/releases/download/\S+\.jar) ([0-9a-f]{64})\s*$")


SUBSTITUTE = re.compile(r"(?m)^substitute\.(.+?)=(\S+)\s*$")


def sibling_substitutes(repo, target):
    """{group:module: substitute coordinate} for each sibling port the target's layer-deps block swaps to that port's
    per-target jar: a coordinate the fork's port-ci.yml (each mod's port-ci-<NAME>.yml in a repository of several mods)
    installs from a sibling's release (`--dep-jar`), substituted with a version <v>-mc<target> (resolve_port's form). A
    fork with no sibling port, or a target with no block: {}."""
    repo = pathlib.Path(repo)
    tp = props_file(repo, target)
    text = tp.read_text(encoding="utf-8") if tp.is_file() else ""
    if BEGIN not in text or END not in text:
        return {}
    try:
        ports = fork_port_deps(repo)
    except ValueError:
        ports = {}              # two mods pin a library differently: resolve says so; no sibling is booted on a guess
    out = {}
    for k, coord in SUBSTITUTE.findall(text[text.index(BEGIN):text.index(END)]):
        ga = k.replace("\\:", ":")
        # resolve_port's form, <v>-mc<target>: the workflow's version, or the newer one a --port-release tag carried
        if ga in ports and coord.startswith(f"{ga}:") and coord.endswith(f"-mc{target}"):
            out[ga] = coord
    return out


def sibling_jars(repo, target, home=None):
    """The sibling ports' jars for this version in mavenLocal (what a resolve installed) for its sibling substitutes:
    what a version branch's shipped-jar gate boots beside the built jar, as port-ci's `shipped jars`
    job passes the --dep-jar jars on the port branch. A jar not in mavenLocal is left out (shipped-gate then names the
    missing mod). `home`: a home whose ~/.m2 to read, else m2_root()."""
    m2 = pathlib.Path(home) / ".m2/repository" if home else m2_root()
    out = []
    for ga, coord in sibling_substitutes(repo, target).items():
        g, a, ver = coord.split(":", 2)
        jar = m2 / g.replace(".", "/") / a / ver / f"{a}-{ver}.jar"
        if jar.is_file():
            out.append(str(jar))
    return out


# ---------------------------------------------------------------- a head's re-pin (single-version: the workflow pins)

_PC = []


def _port_ci():
    if not _PC:
        import importlib.util
        spec = importlib.util.spec_from_file_location("port_ci_for_layer_deps", ROOT / "tools/port-ci.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _PC.append(m)
    return _PC[0]


def head_repin_args(rec, releases, assets_of, mc, named=frozenset()):
    """A head workflow's read-back port-ci.py arguments `rec` (port-ci.py recover_args) with each --dep-jar and
    --dep-jar-variant of a released library moved to its new release: `releases` {owner/repo (lower case): tag}; the
    asset is the one of that release standing for the pinned one (pick_release_asset: the same name and variant, as
    resolve_port reads a release). The coordinate is kept when a build names it (`named`: the group:artifact of every
    `g:a:<version>` a build of the checkout spells, a literal or a ${property}) or does not follow the old tag; a
    coordinate that is the old release's own version (follows_tag) and no build names (the build reads the jar by file
    or from a lock) moves to the new release's version, so two workflows split across releases end on one pin. assets_of(repo, tag) -> ([names], None) or
    (None, why). -> (args, [(old spec, new spec)]); ValueError when a release has no asset that stands for the pin."""
    out, moved, i = [], [], 0
    while i < len(rec):
        if rec[i] in ("--dep-jar", "--dep-jar-variant") and i + 1 < len(rec):
            spec = rec[i + 1]
            m = re.fullmatch(r"([\w.-]+/[\w.-]+)@([^/=]+)/([^/=]+\.jar)=(.+)", spec)
            tag = releases.get(m.group(1).lower()) if m else None
            if tag:
                names, why = assets_of(m.group(1), tag)
                if names is None:
                    raise ValueError(f"{m.group(1)}'s release {tag}: {why}")
                name, why = pick_release_asset(names, m.group(3), mc)
                if not name:
                    raise ValueError(f"{m.group(1)}'s release {tag}: {why}")
                coord = m.group(4)
                ga_, _c, ver = coord.rpartition(":")
                moved_ver = tag_followed_version(ver, m.group(2), tag) if ga_ and ga_ not in named else None
                new = f"{m.group(1)}@{tag}/{name}={ga_ + ':' + moved_ver if moved_ver else coord}"
                if new != spec:
                    moved.append((spec, new))
                spec = new
            out += [rec[i], spec]
            i += 2
            continue
        out.append(rec[i])
        i += 1
    return out, moved


def head_repin(repo, releases, branch, assets_of=None, runner=None, say=print):
    """`head-repin`: every Port CI workflow of the head checkout `repo` (port-ci.yml, or each mod's port-ci-<NAME>.yml
    of a repository of several mods) whose --dep-jar pins a released library regenerated with that library's new
    release (head_repin_args), its other options and its kit read back as they are; port-ci.py downloads the new
    asset and pins its sha256, as it pins every --dep-jar. Written, not committed: the round's repin-head job runs the
    fork's after_repin commands and commits it all at once. -> 0, or 2 (nothing pins a named library; a release with
    no asset for the pin; two mods' workflows pinning one coordinate differently)."""
    repo = pathlib.Path(repo)
    try:
        fork_port_deps(repo, releases, follow=True)      # a library re-pinned here may be pinned differently by two mods' workflows
    except ValueError as e:
        say(f"layer-deps: head-repin: {e}"); return 2
    # a coordinate a build names (`g:a:1.0`, or `g:a:${prop}`: a property holds the version) is kept as it is
    named = {ga for _p, t_ in build_files(repo) for ga in re.findall(r"([\w.-]+:[\w.-]+):", t_)}
    pc = _port_ci()
    assets_of = assets_of or (lambda r, t: (lambda a: ([n for n, _u in a[0]] if a[0] is not None else None, a[1]))(
        release_assets(r, t)))
    hit, rc, plan, after = set(), 0, [], {}
    for path, text in workflows(repo):
        try:
            rec = pc.recover_args(text)
        except SystemExit as e:
            say(f"layer-deps: head-repin: {path} cannot be read back: {e}"); return 2
        mod_dir = rec[rec.index("--mod-dir") + 1] if "--mod-dir" in rec else ""
        gp = repo / mod_dir / "gradle.properties"
        mc = (re.search(r"(?m)^\s*minecraft_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8")) or [None, ""])[1] \
            if gp.is_file() else ""
        try:
            args, moved = head_repin_args(rec, releases, assets_of, mc, named)
        except ValueError as e:
            say(f"layer-deps: head-repin: {path}: {e}"); return 2
        hit |= {pd["repo"].lower() for pd in port_deps(text).values() if pd["repo"].lower() in releases}
        for ga, pd in port_deps(text).items():          # what each workflow pins of a re-pinned library, before -> after
            if pd["repo"].lower() in releases:
                new = next((n for o, n in moved if o.startswith(f"{pd['repo']}@{pd['tag']}/{pd['asset']}=")),
                           f"{pd['repo']}@{pd['tag']}/{pd['asset']}={ga}:{pd['version']}")
                after.setdefault(ga, []).append((path, pd["tag"], new))
        plan.append((path, args, moved))
    for ga, rows in sorted(after.items()):
        name = lambda p_: pathlib.PurePosixPath(p_).stem.replace("port-ci-", "") or p_
        if len({n.split("@", 1)[1].split("/", 1)[0] + "=" + n.split("=", 1)[1] for _p, _t, n in rows}) > 1:
            say(f"layer-deps: head-repin: {ga} would end pinned differently: "
                + "; ".join(f"{name(p_)} -> {n}" for p_, _t, n in rows) + " -- pin one release of it in every workflow")
            return 2
        if len(rows) > 1 or len({t for _p, t, _n in rows}) > 1:
            say(f"layer-deps: head-repin: {ga}: " + ", ".join(
                f"{name(p_)} {t} -> {n.split('@', 1)[1].split('/', 1)[0]}" for p_, t, n in rows))
    for path, args, moved in plan:
        if not moved:
            continue
        for old, new in moved:
            say(f"layer-deps: head-repin: {path}: {old} -> {new}")
        cmd = [sys.executable, str(ROOT / "tools/port-ci.py"), "--repo", str(repo), *args, "--branch", branch, "--no-commit"]
        rc = (runner or (lambda c: subprocess.run(c).returncode))(cmd)
        if rc:
            say(f"layer-deps: head-repin: port-ci.py exit {rc} regenerating {path}"); return rc
    missing = sorted(set(releases) - hit)
    if missing:
        say("layer-deps: head-repin: no Port CI workflow of the checkout pins a release of " + ", ".join(missing)
            + " (--dep-jar): nothing to re-pin there"); return 2
    say("layer-deps: head-repin: written, not committed (run the fork's after_repin commands, then commit it all)")
    return 0


def cmd_head_repin(a):
    repo = pathlib.Path(a.repo).resolve()
    why = _fork_kind().refuse_layer(repo, "layer-deps")
    if why:
        print(why); return 2
    releases = {}
    for s_ in a.port_release:
        k, _, v = s_.partition("@")
        if not v or not re.fullmatch(r"[\w.-]+/[\w.-]+", k) or not re.fullmatch(r"[\w.+-]+", v):
            print(f"layer-deps: --port-release must be owner/repo@TAG, got {s_!r}"); return 2
        releases[k.lower()] = v
    return head_repin(repo, releases, a.branch)


def cmd_library_done(a):
    """Exit 0 when the sibling's target is done, 18 when not, 2 on bad input: what fork-port.py (or a person) asks
    before a dependent's target starts."""
    if bool(a.port_checkout) == bool(a.port_release):
        print("layer-deps: library-done needs one of --port-checkout owner/repo=DIR or --port-release owner/repo@TAG")
        return 2
    if a.port_checkout:
        repo, _, d = a.port_checkout.partition("=")
        if not d:
            print(f"layer-deps: --port-checkout must be owner/repo=DIR, got {a.port_checkout!r}"); return 2
        co = pathlib.Path(d).expanduser().resolve()
    else:
        repo, _, co = a.port_release.partition("@")
        if not co:
            print(f"layer-deps: --port-release must be owner/repo@TAG, got {a.port_release!r}"); return 2
    done, why, notes = library_done(repo, co, a.target)
    print(f"layer-deps: library {repo} {a.target}: {'DONE' if done else 'NOT DONE'}: {why}")
    for n in notes:
        print(f"layer-deps: library {repo} {a.target}: note: {n}")
    return 0 if done else EXIT_UNDONE


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--self-check", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("resolve")
    r.add_argument("--repo", required=True)
    r.add_argument("--target", required=True)
    r.add_argument("--port-checkout", action="append", default=[],
                   help="owner/repo=DIR: a sibling fork's checkout on its version branch (its jar copied, development only)")
    r.add_argument("--port-release", action="append", default=[],
                   help="owner/repo@TAG: a sibling version branch's release (<mod>-<ver>-mc<t>), whose asset of the pinned "
                        "name and variant is read from the release; pinned (url + sha256) for CI")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--bump", action="append", default=[], metavar="DEP[=VERSION]",
                   help="move this pinned CurseForge/Modrinth dependency: to VERSION (a file/version id, or a whole "
                        "group:module:version), else to the newest compatible build. Without it a pinned dependency is "
                        "kept as it is; on a single-version fork it edits build.gradle (or the gradle.properties key)")
    r.add_argument("--bump-all", action="store_true", help="move every pinned registry dependency to its newest compatible build")
    r.add_argument("--neoforge", metavar="VERSION", help="move the version's NeoForge to VERSION first (a build of the same "
                   "Minecraft line): what a ticked bump's build needs, as the weekly plan names it")
    r.add_argument("--allow-undone-library", action="store_true",
                   help="development only: build against a --port-checkout sibling whose target is not done (recorded in DEPS.md)")
    hr = sub.add_parser("head-repin", help="a head (single-version) checkout: regenerate each Port CI workflow whose "
                        "--dep-jar pins a released library with that release (written, not committed)")
    hr.add_argument("--repo", required=True)
    hr.add_argument("--port-release", action="append", required=True, metavar="OWNER/REPO@TAG",
                    help="the library's new release; repeat for several libraries")
    hr.add_argument("--branch", required=True, help="the head branch the workflow runs on (neoforge-<mc>), never the "
                    "work branch checked out")
    ld = sub.add_parser("library-done", help="is a sibling library's target done? exit 0 yes, 18 no")
    ld.add_argument("--target", required=True)
    ld.add_argument("--port-checkout", help="owner/repo=DIR")
    ld.add_argument("--port-release", help="owner/repo@TAG")
    up = sub.add_parser("updates", help="each pinned CurseForge/Modrinth dependency with a newer compatible build "
                        "(what --bump would take), with the reason to look first; nothing is changed")
    up.add_argument("--repo", required=True); up.add_argument("--target", help="the checkout's Minecraft version (default: "
                    "gradle.properties')"); up.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.self_check:
        return self_check()
    if a.cmd == "resolve":
        return cmd_resolve(a)
    if a.cmd == "updates":
        return cmd_updates(a)
    if a.cmd == "library-done":
        return cmd_library_done(a)
    if a.cmd == "head-repin":
        return cmd_head_repin(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
