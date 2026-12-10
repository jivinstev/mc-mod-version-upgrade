#!/usr/bin/env python3
"""What a keep-current round needs before it starts, checked first, each missing thing said exactly.

    python3 tools/round-preflight.py --fork owner/repo=DIR [--fork ...] [--versions 1.21.1,26.3] [--no-client] [--no-hosts]
    python3 tools/round-preflight.py --self-check

The weekly round (keep-current, "The weekly round") runs this as its first step, before it freezes the plan. It
prints one line per check -- `ok` or `MISSING` with what to do -- and exits 1 when anything is missing, 0 otherwise:

  clones      each fork of the set has a clone at DIR whose origin is owner/repo. A scheduled session cannot attach a
              repository itself (add_repo is refused there): a missing clone means the fork must be added to the
              scheduled task's repositories. The round stops on it, before freezing, and leaves the plan issue open.
  github      which way the tools reach GitHub: GITHUB_TOKEN (wins), else GH_TOKEN, both over REST; else the gh command
              line. Neither a token nor gh: missing. A broken gh login does not matter when a token is set.
  jdk         a JDK for each Minecraft version the forks build: 21 for 1.21.x, 25 for 26.x (a version branch's own
              java_version first) -- found where tools/shipped-gate.py looks (JAVA_HOME first, then JAVA_HOME_<n>,
              /usr/lib/jvm, /opt, ~/.gradle/jdks, ~/.jdks, SDKMAN).
  libEGL      (Linux, a 26.3 or later client) libEGL.so.1, which that client loads (Debian/Ubuntu: libegl1).
  XDG_RUNTIME_DIR  (Linux, any client gate) set to a directory this user can write: the client's audio and display
              libraries need it.

The versions are each fork's version branches (neoforge-<v> with .port/<v>/branch.properties) and its head's
gradle.properties minecraft_version; --versions names them instead. --no-client skips the client's needs (libEGL,
XDG_RUNTIME_DIR) for a round that runs no Gate C. A single-version fork is checked the same way, at its one version.
  origin/HEAD (every kind of fork) its refs/remotes/origin/HEAD, a WARNING when unset, not counted missing (the
              tools fall back to git ls-remote; fix: git remote set-head origin -a).
  remotes     (a version-branch fork) each remote a version's upstream freeze names (upstream=<remote>/<branch>):
              without it the gates stop with exit 19; the fix is the fetch-only `git remote add` tools/fork-port.py
              prints. (a single-version fork, tools/fork-kind.py detect) a remote fetching the authors' repository its
              entry in the set's .github/weekly-plan.json names (`upstream`; read from the clones given, the library's
              head first), which port-sync.py merges from: missing, with the fetch-only add, when none does; no line
              when no clone given carries that config. Missing even when the plan takes no authors' code: the
              preflight runs before the plan is frozen, so it cannot know.
  hosts       (#358, every kind of fork) every host the forks' gates download from, read statically at the refs the round
              builds (each neoforge-* branch and the head the set's weekly-plan.json names; the clone's HEAD only when it
              holds none of them, #420): the Maven repositories of settings/build.gradle(.kts) and gradle/*.gradle (with the
              shorthands mavenCentral(), gradlePluginPortal(), google()), the registry hosts of a CurseForge/Modrinth
              pin (curse.maven, maven.modrinth), any quoted http(s) URL in those files (a download task's) and in a
              pin file the fork declares (*pin*.json/txt/tsv), plus `gate_hosts` in .github/weekly-plan.json (top
              level, or in the fork's entry) for what cannot be read. Each host gets ONE bounded HEAD through the
              environment's proxy, redirects not followed: one the egress proxy refuses (a CONNECT answered 403/407, a
              407) is `MISSING host <h>: refused by the egress proxy (needed by <fork> <ref>:<file>)`, one that answers
              (a redirect or an error of its own) is ok, one that does not answer is MISSING as unreachable. A host only
              ever declared as a Maven repository (a repositories {} block, a shorthand) is a fallback Gradle moves past
              when refused: a WARNING, not missing (#420); a download task's URL, a pin file's, a CurseForge/Modrinth
              registry a pinned coordinate needs and gate_hosts stay MISSING. --no-hosts skips them.

A shallow or single-branch clone (a cloud session's: the fork's GitHub default branch, which may be the authors' own
branch, not the port's head) holds none of origin's neoforge-<v> branches, so it would read as an unported tree: no
26.x version (no JDK 25), no upstream freeze (no remote line) and no weekly-plan.json (it is on the head branch only).
So first, as tools/round.py init does moments later, each clone that lacks one of origin's neoforge-* branches (or is
shallow) gets them fetched as remote-tracking refs (refs/remotes/origin/neoforge-*; no branch or working tree moves,
nothing when the clone already has them all; a single-branch clone's fetch refspec gains neoforge-*: the one
implementation, make_whole, which init runs too); a fetch that fails is MISSING with git's message, as init then refuses
(origin listed within 60 s, a stalled transfer ended, no prompt). When origin cannot
be listed, a shallow clone's other version branches are still counted by name (git ls-remote) at their version's JDK;
a single-version fork's origin names are not counted: its versions are as before. weekly-plan.json is read from HEAD,
origin/HEAD, then the clone's neoforge-* head branches (no .port/<v>/branch.properties: the set's config lives on a
head), then its version branches. Besides those refs and that refspec line it writes nothing. Standard library only.
"""
import argparse, importlib.util, json, os, pathlib, re, shutil, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load(name, file):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def git(repo, *a):
    r = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout


def mc_key(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


def origin_slug(repo):
    rc, url = git(repo, "remote", "get-url", "origin")
    m = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url.strip()) if rc == 0 else None
    return m.group(1) if m else None


def origin_heads(repo):
    """The branch names origin has (git ls-remote --heads origin 'neoforge-*'; never prompts), or [] when it cannot be
    read: a shallow single-branch clone has none of the other version branches as refs."""
    try:
        r = subprocess.run(["git", "-C", str(repo), "ls-remote", "--heads", "origin", "neoforge-*"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60,
                           env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [ln.split("refs/heads/", 1)[1] for ln in r.stdout.splitlines() if "refs/heads/" in ln] if r.returncode == 0 else []


def fork_versions(repo, heads=origin_heads):
    """{version: java major} a clone builds: its version branches (local or origin's) and its checked-out
    gradle.properties minecraft_version, each version's own java_version first; then a version branch origin has that
    this clone holds no ref of (a shallow single-branch clone; weekly round 2026-10-19: its 26.x versions, and so JDK 25
    and libEGL, went unchecked), by its name (neoforge-<version>) and that version's JDK."""
    sg = _load("shipped_gate_pf", "shipped-gate.py")
    out = {}
    rc, refs = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/neoforge-*", "refs/remotes/origin/neoforge-*")
    for ref in refs.splitlines() if rc == 0 else []:
        v = ref.split("neoforge-", 1)[1]
        rc2, props = git(repo, "show", f"{ref}:.port/{v}/branch.properties")
        if rc2 == 0 and v not in out:
            m = re.search(r"(?m)^java_version\s*=\s*(\d+)\s*$", props)
            out[v] = int(m.group(1)) if m else sg.java_major(v)
    mc = sg.gradle_prop(repo, "minecraft_version")
    if mc and mc not in out:
        out[mc] = sg.jdk_for(repo, mc)
    local = set(refs.split()) if rc == 0 else set()
    # origin's names count only for a version-branch fork (its checkout or a held version branch carries .port/): a
    # single-version fork's origin may hold the authors' or old work branches named neoforge-<v>, which it never builds
    for b in heads(repo) if is_branch_fork(repo, refs.splitlines() if rc == 0 else []) else []:
        v = b.split("neoforge-", 1)[1] if b.startswith("neoforge-") else ""
        if (re.fullmatch(r"\d+\.\d+(?:\.\d+)?", v) and v not in out and b not in local
                and f"origin/{b}" not in local):
            out[v] = sg.java_major(v)
    return out


LIST_TIMEOUT = 60           # git ls-remote: the preflight's one read of origin before (origin_heads)
FETCH_TIMEOUT = 1800        # a whole fetch (an unshallow of a large fork); a stalled transfer ends sooner (lowSpeed*,
                            # HTTPS only: ssh ignores it). MMVU_FETCH_TIMEOUT (seconds) overrides it
FETCH_TRIES = 5             # a fetch another process's ref lock refused is tried again (round.py's git(), 7b60750e)
# another git process holds the ref, index or shallow lock: tried again, never a failure (tools/round.py's git() too)
LOCKED_REF = re.compile(r"cannot lock ref|index\.lock|Unable to create .*\.lock|shallow file has changed", re.I)


def fetch_timeout(env=None):
    """MMVU_FETCH_TIMEOUT (whole seconds, above 0), else FETCH_TIMEOUT."""
    v = (os.environ if env is None else env).get("MMVU_FETCH_TIMEOUT", "")
    return int(v) if v.strip().isdigit() and int(v) > 0 else FETCH_TIMEOUT


def bounded(cmd, timeout, grace=10, **kw):
    """(rc, how) of cmd run to its end, or stopped after `timeout` s: asked to end (terminate: SIGTERM, which lets git
    remove its own .lock files; TerminateProcess on Windows), killed after `grace` s more. how: None (it ended),
    "terminated" or "killed"; rc None when stopped."""
    pr = subprocess.Popen(cmd, **kw)
    try:
        return pr.wait(timeout=timeout), None
    except subprocess.TimeoutExpired:
        pr.terminate()
        try:
            pr.wait(timeout=grace)
            return None, "terminated"
        except subprocess.TimeoutExpired:
            pr.kill()
            pr.wait()
            return None, "killed"


def lock_files(repo):
    """The *.lock files under the clone's git directory (a git stopped mid-fetch may leave them), relative, sorted."""
    rc, gd = git(repo, "rev-parse", "--absolute-git-dir")
    g = pathlib.Path(gd.strip()) if rc == 0 and gd.strip() else None
    return sorted(x.relative_to(g).as_posix() for x in g.rglob("*.lock")) if g and g.is_dir() else []


def net_git(repo, args, timeout, grace=10):
    """(rc, stdout, stderr) of a git command that talks to origin: no prompt (GIT_TERMINAL_PROMPT=0), a stalled
    transfer ended by git itself (http.lowSpeedLimit/Time), the whole bounded by `timeout` (bounded(): asked to end,
    then killed); its output through files, never pipes (Windows: a killed git leaves git-remote-https holding a pipe,
    and the wait would hang on it). Stopped, the message says so and names any .lock file left in the clone."""
    import tempfile
    with tempfile.TemporaryFile() as o, tempfile.TemporaryFile() as e:
        try:
            rc, how = bounded(["git", "-C", str(repo), "-c", "http.lowSpeedLimit=1", "-c", "http.lowSpeedTime=30", *args],
                              timeout, grace, stdin=subprocess.DEVNULL, stdout=o, stderr=e,
                              env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        except OSError as x:
            return 1, "", str(x)
        o.seek(0); e.seek(0)
        out, err = (f.read().decode("utf-8", "replace") for f in (o, e))
    if how:
        left = lock_files(repo)
        return 1, out, (err.strip() + f" (no answer in {timeout} s: {how})" + (
            f"; left behind in its .git: {', '.join(left)} -- remove them once no git runs there" if left else "")).strip()
    return rc, out, err


def make_whole(repo, say=None, sleep=time.sleep):
    """None, or why the clone cannot be made whole -- the one implementation tools/round.py init runs too
    (fetch_version_branches), run here first so the checks read what the round will (weekly round 2026-10-31: a
    dependent's clone of its default branch held no 26.x branch, so no JDK 25 line, and its 26.1.2 measure stopped on
    the Gradle toolchain; the library's held no freeze, so no line for its missing `authors` remote). A shallow or
    single-branch clone has none of origin's neoforge-<v> branches, so a version-branch fork would read as
    single-version: origin's neoforge-* branches are fetched whole as remote-tracking refs (the clone made whole when it
    is shallow; a single-branch clone's fetch refspec gains neoforge-*) when one is missing, and nothing is fetched when
    none is; a fetch another process's ref lock refuses is tried again (FETCH_TRIES). say(what) is told what was
    fetched."""
    rc, out, err = net_git(repo, ["ls-remote", "--heads", "origin", "refs/heads/neoforge-*"], LIST_TIMEOUT)
    if rc:
        return f"cannot list origin's branches ({(err or out).strip()[-200:]}): the fork's kind is read from them"
    remote = sorted(ln.split("refs/heads/", 1)[1] for ln in out.splitlines() if "refs/heads/" in ln)
    shallow = git(repo, "rev-parse", "--is-shallow-repository")[1].strip() == "true"
    missing = [b for b in remote if git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{b}")[0]]
    if not missing and not shallow:
        return None
    for n in range(FETCH_TRIES):       # another process's ref lock: tried again, as round.py's git() did (2 + 3n s)
        rc, out, err = net_git(repo, ["fetch", "-q", *(["--unshallow"] if shallow else []), "origin",
                                      *[f"+refs/heads/{b}:refs/remotes/origin/{b}" for b in remote]], fetch_timeout())
        if not (rc and LOCKED_REF.search(err or "")) or n == FETCH_TRIES - 1:
            break
        sleep(2 + 3 * n)
    if rc:
        return (f"a shallow or single-branch clone (missing {', '.join(missing) or 'its history'}), and fetching them "
                f"failed: {' '.join((err or out).split())[:300]} -- clone the fork whole (no --depth/--single-branch)")
    if missing and not any("*" in x for x in git(repo, "config", "--get-all", "remote.origin.fetch")[1].split()):
        # a single-branch clone's fetch refspec names one branch: later `git fetch origin <b>` must update origin/<b>
        git(repo, "config", "--add", "remote.origin.fetch", "+refs/heads/neoforge-*:refs/remotes/origin/neoforge-*")
    if say:
        say(", ".join(missing) if missing else "history (the clone was shallow)")
    return None


def is_branch_fork(repo, refs=()):
    """Is the clone a fork of stacked version branches: its checkout carries .port/ (a version branch's
    .port/<mc>/branch.properties, or the port branch's records), or a held neoforge-<v> ref has
    .port/<v>/branch.properties?"""
    p = pathlib.Path(repo)
    if (p / ".port").is_dir():
        return True
    return any(git(repo, "cat-file", "-e", f"{ref}:.port/{ref.split('neoforge-', 1)[1]}/branch.properties")[0] == 0
               for ref in refs if "neoforge-" in ref)


def norm_url(u):
    """A repository URL compared loosely: scheme, `git@host:` form, `.git` and case do not matter."""
    u = (u or "").strip().lower()
    u = re.sub(r"^git@([^:]+):", r"https://\1/", u)
    u = re.sub(r"^(?:https?|ssh|git)://(?:[^@/]+@)?", "", u)
    return re.sub(r"(?:\.git)?/*$", "", u)


def plan_config(d):
    """The set's .github/weekly-plan.json as a dict, read from HEAD, else origin/HEAD, else the clone's neoforge-* head
    branches (no .port/<v>/branch.properties), then its version branches, lowest version first: the library's head
    branch holds the set's config (keep-current, "The fork set"), and a clone of the GitHub default branch may not be
    on it. {} when no ref has a readable one."""
    rc, refs = git(d, "for-each-ref", "--format=%(refname:short)", "refs/heads/neoforge-*", "refs/remotes/origin/neoforge-*")
    vb = lambda r: git(d, "cat-file", "-e", f"{r}:.port/{r.split('neoforge-', 1)[1]}/branch.properties")[0] == 0
    held = sorted(refs.split() if rc == 0 else [], key=lambda r: (vb(r), mc_key(r.split("neoforge-", 1)[1]), r))
    for ref in ("HEAD", "origin/HEAD", *held):
        rc, cfg = git(d, "show", f"{ref}:.github/weekly-plan.json")
        if rc != 0:
            continue
        try:
            c = json.loads(cfg)
        except ValueError:
            continue
        if isinstance(c, dict):
            return c
    return {}


def plan_forks(c):
    """The fork entries of a weekly-plan.json dict."""
    forks = c.get("forks") if isinstance(c, dict) else None
    return [f for f in forks if isinstance(f, dict)] if isinstance(forks, list) else []


def plan_upstreams(dirs):
    """{fork slug (lower case): (the authors' repository URL, their branch)} from .github/weekly-plan.json (plan_config)
    of each clone given."""
    out = {}
    for d in dirs:
        for f in plan_forks(plan_config(d)):
            if f.get("repo") and f.get("upstream"):
                out.setdefault(str(f["repo"]).lower(), (str(f["upstream"]), str(f.get("upstream_branch") or "")))
    return out


def authors_remote_check(repo, upstreams):
    """A single-version fork's authors' remote (the check a version branch's upstream freeze gets, from the one record
    a single-version fork has: its weekly-plan.json `upstream`): a remote of the clone that fetches that URL, which
    port-sync.py --upstream <remote>/<branch> merges from. [] when the config names no upstream for this fork."""
    slug = origin_slug(repo)
    up = upstreams.get((slug or "").lower())
    if not up:
        return []
    url, branch = up
    for name in git(repo, "remote")[1].split():
        if norm_url(git(repo, "remote", "get-url", name)[1]) == norm_url(url):
            return [(True, f"authors' remote of {repo}", f"{name} fetches {url}: port-sync.py --upstream {name}/{branch or '<branch>'}")]
    return [(False, f"authors' remote of {repo}", f"no remote fetches {url} (the weekly plan's upstream for {slug}), which "
             f"the round's port-sync.py merges from -- add it once, fetch-only: git -C {repo} remote add authors {url} && "
             f"git -C {repo} remote set-url --push authors DISABLED && git -C {repo} fetch authors")]


def is_single_version(repo):
    """tools/fork-kind.py detect (the one route check): no neoforge-<v> branch, local or origin's, carries
    .port/<v>/branch.properties."""
    return _load("fork_kind_pf", "fork-kind.py").detect(repo)[0] == "single-version"


def remote_checks(repo, upstreams=None):
    """[(ok, what, detail)] for the remotes a round's gates read: origin/HEAD on every kind of fork (the authors' base
    port-ci.py and port-offer.py name; a fresh cloud clone may lack it), and each remote a version's upstream freeze
    names (upstream=<remote>/<branch> in .port/<v>/branch.properties or .multiversion/base.properties): without it the
    gates stop with exit 19 (tools/fork-port.py DRIFT_EXIT: the freeze cannot be compared). A single-version fork has
    no freeze: its authors' remote is the one fetching its weekly-plan.json `upstream` (upstreams, plan_upstreams())."""
    out = []
    rc, refs = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/neoforge-*", "refs/remotes/origin/neoforge-*")
    # a warning (None), never a MISSING: the tools fall back to git ls-remote --symref without it
    h, _ = git(repo, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    out.append((True if h == 0 else None, f"origin/HEAD of {repo}", "set" if h == 0 else
                f"not set (the authors' base is read from it, else from git ls-remote): git -C {repo} remote set-head origin -a"))
    if upstreams and is_single_version(repo):
        out += authors_remote_check(repo, upstreams)
    named = {}
    for ref in (refs.splitlines() if rc == 0 else []) + ["HEAD"]:
        v = ref.split("neoforge-", 1)[1] if "neoforge-" in ref else None
        for f in ([f".port/{v}/branch.properties"] if v else []) + [".multiversion/base.properties"]:
            rc2, props = git(repo, "show", f"{ref}:{f}")
            m = re.search(r"(?m)^upstream\s*=\s*([\w.-]+)/\S+\s*$", props) if rc2 == 0 else None
            if m:
                named.setdefault(m.group(1), m.group(0).split("=", 1)[1].strip())
    remotes = set(git(repo, "remote")[1].split())
    for remote, ref in sorted(named.items()):
        if remote in remotes:
            out.append((True, f"remote {remote} of {repo}", f"the upstream freeze's {ref}"))
            continue
        hint = _load("fork_port_pf", "fork-port.py").add_remote_hint(repo, ref) or ""
        out.append((False, f"remote {remote} of {repo}", f"the upstream freeze names {ref}, and the gates stop with exit 19 "
                    "without it" + hint))
    return out


# ---------------------------------------------------------------- the hosts the forks' gates download from (#358)

BUILD_FILES = re.compile(r"(?:^|/)(?:settings|build)\.gradle(?:\.kts)?$|(?:^|/)gradle/[^/]+\.gradle(?:\.kts)?$|"
                         r"(?:^|/)gradle/[^/]+\.versions\.toml$|"
                         r"(?:^|/)[^/]*pins?[^/]*\.(?:json|txt|tsv|properties)$")
URL = re.compile(r"""["'](https?)://([A-Za-z0-9.-]+\.[A-Za-z]{2,})(?::\d+)?(/[^"'\s$]*)?["']""")
# the shorthand repositories Gradle names without a URL, and the registry hosts a pinned dependency resolves through
SHORTHAND = {"mavenCentral()": "https://repo.maven.apache.org/maven2/", "gradlePluginPortal()": "https://plugins.gradle.org/m2/",
             "google()": "https://dl.google.com/dl/android/maven2/"}
REGISTRY = {"curse.maven": "https://cursemaven.com/", "maven.modrinth": "https://api.modrinth.com/maven/"}
NOT_A_DOWNLOAD = re.compile(r"^(?:www\.w3\.org|schemas\..*|json-schema\.org|xmlns\..*|example\.(?:com|org|net))$", re.I)


def build_refs(repo, heads=()):
    """The refs the round builds, which the host read covers (#420): every neoforge-* branch (local and origin's) and the
    fork's head branch as the set's weekly-plan.json names it (`heads`), local or origin's. Never the clone's HEAD when
    it is not one of them: a cloud clone checks out the fork's GitHub default branch, which may be the authors' unported
    branch the round never builds. HEAD alone only when the clone holds none of them (nothing else to read)."""
    rc, r = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/neoforge-*", "refs/remotes/origin/neoforge-*")
    refs = set(r.split()) if rc == 0 else set()
    for h in heads:
        for ref in (h, f"origin/{h}"):
            if git(repo, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}")[0] == 0:
                refs.add(ref)
    return sorted(refs) or ["HEAD"]


def repository_spans(text):
    """[(start, end)] of every `repositories { ... }` block of a Gradle script (Groovy or Kotlin), nested ones included:
    braces inside strings and comments are skipped; a block's name is the identifier before its `{` (past a call's
    `(...)`). A URL inside one is a declared repository, one of a fallback chain."""
    spans, stack, i, n = [], [], 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "'\"":
            q = text[i:i + 3] if text[i:i + 3] in ("'" * 3, '"' * 3) else c
            j = i + len(q)
            while j < n and not text.startswith(q, j):
                j += 2 if text[j] == "\\" else 1
            i = j + len(q)
            continue
        if c == "{":
            k = i - 1
            while k >= 0 and text[k].isspace():
                k -= 1
            if k >= 0 and text[k] == ")":
                depth = 0
                while k >= 0:
                    depth += {")": 1, "(": -1}.get(text[k], 0)
                    k -= 1
                    if depth == 0:
                        break
                while k >= 0 and text[k].isspace():
                    k -= 1
            m = re.search(r"([\w.]+)$", text[max(0, k - 80):k + 1])
            stack.append(((m.group(1).rsplit(".", 1)[-1] if m else ""), i))
        elif c == "}" and stack:
            name, start = stack.pop()
            if name == "repositories":
                spans.append((start, i))
        i += 1
    return spans


def gate_hosts(repo, refs=None, heads=()):
    """{host: (url, [where], needed)}: every host the fork's gates fetch from, read statically from its build files
    (Gradle's repositories {} and settings, the init scripts under gradle/, any quoted http(s) URL in a download task)
    and the pin files it declares (a file named *pin*), at the refs the round builds (build_refs); the shorthand
    repositories (mavenCentral() ...) and the registry hosts a CurseForge/Modrinth pin resolves through are named too.
    `where` is `<ref>:<file>`. `needed` (#420) is False for a host only ever declared as a Maven repository (inside a
    repositories {} block, or a shorthand): a repository list is a fallback chain, and Gradle moves past a refused one.
    It is True for a URL outside such a block (a download task's), any URL in a pin file, and a registry host a pinned
    coordinate (`curse.maven:`, `maven.modrinth:`) can only come from; a version catalog (gradle/*.versions.toml) is
    read like a pin file, so a coordinate pinned there counts. A repository written in a form the block scan does not
    see (`repositories.maven { ... }`, a URL held in a variable) still counts as needed: loud, as before #420. A URL with
    a Gradle or shell expansion in its host is left out (nothing static to probe)."""
    out = {}
    if refs is None:
        refs = build_refs(repo, heads)
    for ref in refs:
        rc, ls = git(repo, "ls-tree", "-r", "--name-only", ref)
        if rc:
            continue
        for f in sorted(x for x in ls.splitlines() if BUILD_FILES.search(x) and not x.startswith(".port/")
                        or (x.startswith(".port/") and re.search(r"pins?[^/]*\.(?:json|txt|tsv)$", x))):
            rc, text = git(repo, "show", f"{ref}:{f}")
            if rc:
                continue
            pin = not re.search(r"\.gradle(?:\.kts)?$", f)
            spans = [] if pin else repository_spans(text)
            in_repo = lambda pos: any(a < pos < b for a, b in spans)
            found = [(m.group(1), m.group(2).lower(), m.group(3) or "/", pin or not in_repo(m.start()))
                     for m in URL.finditer(text)]
            found += [tuple(re.match(r"(https)://([^/]+)(/.*)", u).groups()) + (False,)
                      for k, u in SHORTHAND.items() if k in text]
            for k, u in REGISTRY.items():
                if k in text:       # a pinned coordinate needs the registry; a declaration (includeGroup) alone does not
                    used = any(not in_repo(m.start()) for m in re.finditer(re.escape(k) + r":", text))
                    found.append(tuple(re.match(r"(https)://([^/]+)(/.*)", u).groups()) + (pin or used,))
            for scheme, h, path, needed in found:
                if NOT_A_DOWNLOAD.match(h) or h in ("localhost",):
                    continue
                url, where, nd = out.get(h) or (f"{scheme}://{h}{path if scheme == 'http' else '/'}", [], False)
                if f"{ref}:{f}" not in where:
                    where.append(f"{ref}:{f}")
                out[h] = (url, where, nd or needed)
    return out


def config_gate_hosts(dirs, slug):
    """The hosts the set's .github/weekly-plan.json (plan_config) declares for the gates (`gate_hosts`: what cannot be
    read statically), top-level or in this fork's entry. -> [host]."""
    for d in dirs:
        c = plan_config(d)
        if not c:
            continue
        hs = list(c.get("gate_hosts") or [])
        hs += [h for f in plan_forks(c) if str(f.get("repo", "")).lower() == slug.lower() for h in f.get("gate_hosts") or []]
        return sorted({re.sub(r"^https?://", "", str(h)).split("/", 1)[0].lower() for h in hs if str(h).strip()})
    return []


def plan_heads(dirs, slug):
    """The fork's head branch as the set's weekly-plan.json names it (`head`), or ()."""
    for d in dirs:
        c = plan_config(d)
        if c:
            return tuple(str(f["head"]) for f in plan_forks(c)
                         if str(f.get("repo", "")).lower() == slug.lower() and f.get("head"))
    return ()


PROBE_TIMEOUT = 15


def probe(url, timeout=PROBE_TIMEOUT):
    """One bounded HEAD of `url` through the environment's proxy (urllib reads HTTPS_PROXY / HTTP_PROXY), redirects not
    followed (#420: the host answering 3xx is reachable; where it points is another host). -> (state, detail): "ok"
    (the host answered, whatever its status: a redirect or an error of its own is still an answer), "refused" (the egress
    proxy refused it: a CONNECT answered 403/407, or a 407, or a proxy-marked refusal of a plain request), "unreachable"
    (no answer: DNS, timeout, reset)."""
    import urllib.error
    import urllib.request
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):    # #420: a 3xx is the host's own answer; its target is not this host
            return None
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "mmvu-preflight"})
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=timeout) as r:
            return "ok", f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        if e.code == 407 or (e.code == 403 and (e.headers.get("Proxy-Status") or e.headers.get("X-Proxy-Error"))):
            return "refused", f"HTTP {e.code} from the proxy"
        if 300 <= e.code < 400:
            return "ok", f"answers HTTP {e.code} (a redirect, not followed)"
        return "ok", f"answers HTTP {e.code} (an error of its own)"
    except urllib.error.URLError as e:
        why = str(e.reason)
        if re.search(r"Tunnel connection failed:\s*40[37]", why):
            return "refused", why
        return "unreachable", why
    except OSError as e:            # a reset, a timeout below urllib
        return "unreachable", str(e)


def host_checks(forks, probe_=None):
    """[(ok, what, detail)] for every host the forks' gates download from (gate_hosts, config_gate_hosts), each probed
    once however many forks need it. A needed host (gate_hosts' `needed`, or listed in gate_hosts of weekly-plan.json)
    the egress proxy refuses, or that does not answer, is MISSING, named with the fork and the file that needs it; a
    host only ever declared as a Maven repository is a WARNING instead (#420: a fallback the gates move past; a real
    need still fails there, naming the artifact); a host that answers -- even with a redirect or an error of its own --
    is ok."""
    probe_ = probe_ or probe
    need = {}
    dirs = [pathlib.Path(d) for _s, d in forks if (pathlib.Path(d) / ".git").exists()]
    for slug, d in forks:
        p = pathlib.Path(d)
        if not (p / ".git").exists():
            continue
        for h, (url, where, needed) in gate_hosts(p, heads=plan_heads(dirs, slug)).items():
            e = need.setdefault(h, [url, [], False])
            e[1].append(f"{slug} {', '.join(where[:2])}" + (" ..." if len(where) > 2 else ""))
            e[2] = e[2] or needed
        for h in config_gate_hosts(dirs, slug):
            e = need.setdefault(h, [f"https://{h}/", [], True])
            e[1].append(f"{slug} gate_hosts in .github/weekly-plan.json")
            e[2] = True
    out = []
    for h in sorted(need):
        url, by, needed = need[h]
        state, why = probe_(url)
        by_ = "; ".join(sorted(set(by)))[:400]
        bad = False if needed else None
        fallback = "" if needed else (" -- only a declared Maven repository, a fallback the gates move past; a real need "
                                      "fails at the gates, naming the artifact")
        if state == "ok":
            out.append((True, f"host {h}", f"reachable ({why}); needed by {by_}"))
        elif state == "refused":
            out.append((bad, f"host {h}", f"refused by the egress proxy ({why}) (needed by {by_})" + (
                f": allow {h} in the environment's network settings before the round" if needed else fallback)))
        else:
            out.append((bad, f"host {h}", f"unreachable ({why}) (needed by {by_})" + fallback))
    return out


def has_lib(name, env=None, dirs=None):
    """Is the shared library `name` loadable: ldconfig's cache, else a file in the usual library directories."""
    env = os.environ if env is None else env
    if dirs is None:
        try:
            r = subprocess.run(["ldconfig", "-p"], capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode == 0 and re.search(rf"(?m)^\s*{re.escape(name)}\s", r.stdout):
                return True
        except OSError:
            pass
        dirs = ["/lib", "/usr/lib", "/lib64", "/usr/lib64", "/usr/lib/x86_64-linux-gnu", "/usr/lib/aarch64-linux-gnu",
                "/lib/x86_64-linux-gnu", "/lib/aarch64-linux-gnu"]
        dirs += [d for d in (env.get("LD_LIBRARY_PATH") or "").split(os.pathsep) if d]
    return any((pathlib.Path(d) / name).exists() for d in dirs)


def checks(forks, versions=None, client=True, env=None, find_java=None, lib=None, linux=None, gh=None, heads=None,
           whole=None, probe_=None, hosts=True):
    """[(ok, what, detail)] for the round's needs. forks: [(owner/repo, dir)]. The keyword arguments stand in for the
    machine in the self-check (whole: make_whole)."""
    env = os.environ if env is None else env
    linux = sys.platform.startswith("linux") if linux is None else linux
    if find_java is None:
        find_java = _load("shipped_gate_pf", "shipped-gate.py").find_java
    lib = lib or has_lib
    whole = whole or make_whole
    out, need, made = [], {}, {}
    for slug, d in forks:           # each clone made whole first, as round.py init does: the checks read what it will
        p = pathlib.Path(d)
        if (p / ".git").exists() and (origin_slug(p) or "").lower() == slug.lower():
            made[slug] = whole(p)
    ups = plan_upstreams([pathlib.Path(d) for _s, d in forks if (pathlib.Path(d) / ".git").exists()])
    for slug, d in forks:
        p = pathlib.Path(d)
        got = origin_slug(p) if (p / ".git").exists() else None
        if not got:
            out.append((False, f"clone of {slug}", f"no clone at {p}: add {slug} to this scheduled task's repositories "
                        "(claude.ai/code/routines -> the task -> Edit -> Select a repository); a scheduled session cannot "
                        "attach one itself"))
            continue
        if got.lower() != slug.lower():
            out.append((False, f"clone of {slug}", f"{p} is a clone of {got}, not {slug}"))
            continue
        out.append((True, f"clone of {slug}", str(p)))
        if made.get(slug):
            out.append((False, f"version branches of {slug}", made[slug]))
        out += remote_checks(p, ups)
        for v, j in (fork_versions(p, heads or origin_heads) if versions is None else {}).items():
            need.setdefault(j, set()).add(v)
    for v in versions or ():
        need.setdefault(25 if re.match(r"26\.", v) else 21, set()).add(v)
    if env.get("GITHUB_TOKEN") or env.get("GH_TOKEN"):
        out.append((True, "github", ("GITHUB_TOKEN" if env.get("GITHUB_TOKEN") else "GH_TOKEN") + " over REST (wins over "
                    "gh: a broken gh login does not matter)"))
    elif (gh if gh is not None else shutil.which("gh")):
        out.append((True, "github", "the gh command line (no GITHUB_TOKEN or GH_TOKEN set)"))
    else:
        out.append((False, "github", "no GITHUB_TOKEN, GH_TOKEN or gh: the plan issue cannot be read"))
    for j in sorted(need):
        vs = ", ".join(sorted(need[j], key=mc_key))
        jv = find_java(j)
        out.append((bool(jv), f"JDK {j}", jv or f"none found for {vs} (install it -- Debian/Ubuntu: openjdk-{j}-jdk-headless -- "
                                                f"or set JAVA_HOME_{j})"))
    all_v = sorted({v for vs in need.values() for v in vs}, key=mc_key)
    if client and linux:
        egl = [v for v in all_v if mc_key(v) >= (26, 3)]
        if egl:
            ok = lib("libEGL.so.1")
            out.append((ok, "libEGL.so.1", "found" if ok else f"the {', '.join(egl)} client loads it: install libegl1 "
                                                                "(Debian/Ubuntu), or the Gate C client fails to start"))
        x = env.get("XDG_RUNTIME_DIR")
        good = bool(x) and os.path.isdir(x) and os.access(x, os.W_OK)
        out.append((good, "XDG_RUNTIME_DIR", x if good else ("unset" if not x else f"{x} is not a writable directory")
                    + ": export XDG_RUNTIME_DIR=$(mktemp -d) && chmod 700 \"$XDG_RUNTIME_DIR\" before the client gates"))
    if hosts:
        out += host_checks([(s_, d_) for s_, d_ in forks if (origin_slug(pathlib.Path(d_)) or "").lower() == s_.lower()
                            if (pathlib.Path(d_) / ".git").exists()], probe_)
    return out


def self_check():
    import tempfile
    bad = []

    def expect(c, msg):
        if not c:
            bad.append(msg)
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        lib = d / "lib"
        run = lambda *a: subprocess.run(["git", "-C", str(lib), *a], capture_output=True, text=True, encoding="utf-8", check=True)
        lib.mkdir()
        run("init", "-q", "-b", "neoforge-1.21.1")
        (lib / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        run("add", "-A"); run("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "port")
        for v in ("26.1.2", "26.3"):
            run("checkout", "-q", "-b", f"neoforge-{v}")
            (lib / f".port/{v}").mkdir(parents=True)
            (lib / f".port/{v}/branch.properties").write_text(f"minecraft_version={v}\njava_version=25\n", encoding="utf-8")
            run("add", "-A"); run("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", v)
        run("checkout", "-q", "neoforge-1.21.1")
        run("remote", "add", "origin", "https://github.com/owner/examplelib.git")
        run("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/neoforge-1.21.1")
        none = lambda repo: []
        nf = lambda repo: None              # the clones here are whole already, and their origin is no real host
        jdks = {21: "/jdk21/bin/java"}
        xdg = d / "xdg"; xdg.mkdir()
        res = checks(whole=nf, forks=[("owner/examplelib", lib), ("owner/examplemod", d / "absent")], env={"GITHUB_TOKEN": "x"},
                     find_java=jdks.get, lib=lambda n: False, linux=True, heads=none)
        by = {w: (ok, det) for ok, w, det in res}
        expect(not by["clone of owner/examplemod"][0] and "scheduled task's repositories" in by["clone of owner/examplemod"][1],
               f"a missing clone says to attach it to the task: {by}")
        expect(by["clone of owner/examplelib"][0] and by["github"][0] and "GITHUB_TOKEN" in by["github"][1], f"clone, github: {by}")
        expect(by["JDK 21"][0] and not by["JDK 25"][0] and "26.1.2, 26.3" in by["JDK 25"][1], f"JDK per version: {by}")
        expect(not by["libEGL.so.1"][0] and "26.3" in by["libEGL.so.1"][1] and not by["XDG_RUNTIME_DIR"][0], f"client needs: {by}")
        res = checks(whole=nf, forks=[("owner/examplelib", lib)], env={"XDG_RUNTIME_DIR": str(xdg)}, find_java=lambda j: f"/jdk{j}",
                     lib=lambda n: True, linux=True, gh="/usr/bin/gh", heads=none)
        expect(all(ok for ok, _w, _d in res) and any(w == "github" and "gh command line" in det for _o, w, det in res),
               f"everything there: all ok, gh named: {res}")
        res = checks(whole=nf, forks=[("owner/examplelib", lib)], versions=["1.21.1"], env={}, find_java=lambda j: None, linux=False, gh="", heads=none)
        expect([w for ok, w, _d in res if not ok] == ["github", "JDK 21"], f"--versions, no client off Linux: {res}")
        res = checks(whole=nf, forks=[("owner/examplelib", lib)], client=False, env={"GH_TOKEN": "y"}, find_java=lambda j: "/j", linux=True,
                     heads=none)
        expect(not any(w in ("libEGL.so.1", "XDG_RUNTIME_DIR") for _o, w, _d in res), "--no-client: no client checks")
        # weekly round 2026-10-19: (a) a shallow single-branch clone holds no ref of its 26.x branches: their names
        # from origin count, at their version's JDK (and the 26.3 client's libEGL); (b) the remote an upstream freeze
        # names; (c) origin/HEAD
        sh = d / "shallow"
        subprocess.run(["git", "clone", "-q", "--single-branch", "-b", "neoforge-26.3", str(lib), str(sh)], check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", str(sh), "remote", "set-url", "origin", "https://github.com/owner/examplelib.git"], check=True)
        subprocess.run(["git", "-C", str(sh), "remote", "set-head", "origin", "-d"], check=True, capture_output=True)
        names = lambda repo: ["neoforge-1.21.1", "neoforge-26.1.2", "neoforge-26.3", "neoforge-1.21.x", "neoforge-26.3-wip"]
        expect(fork_versions(sh, none) == {"1.21.1": 21, "26.3": 25},
               f"control: the clone's refs alone miss 26.1.2: {fork_versions(sh, none)}")
        expect(fork_versions(sh, names) == {"1.21.1": 21, "26.1.2": 25, "26.3": 25},
               f"origin's version branches by name, at their JDK: {fork_versions(sh, names)}")
        res = checks(whole=nf, forks=[("owner/examplelib", sh)], env={"GH_TOKEN": "y", "XDG_RUNTIME_DIR": str(xdg)}, find_java=jdks.get,
                     lib=lambda n: False, linux=True, heads=names)
        by = {w: (ok, det) for ok, w, det in res}
        expect(not by["JDK 25"][0] and "26.1.2, 26.3" in by["JDK 25"][1] and not by["libEGL.so.1"][0],
               f"the shallow clone's 26.x needs are checked: {by}")
        expect(by[f"origin/HEAD of {sh}"][0] is None and f"git -C {sh} remote set-head origin -a" in by[f"origin/HEAD of {sh}"][1],
               f"a version-branch clone with no origin/HEAD: a warning, with the fix: {by}")
        expect(fork_versions(lib, names) == fork_versions(lib, none) == {"1.21.1": 21, "26.1.2": 25, "26.3": 25},
               "a clone holding the branches: the same versions whether origin is read or not")
        sv = d / "single"; sv.mkdir()
        subprocess.run(["git", "-C", str(sv), "init", "-q", "-b", "neoforge-1.21.1"], check=True)
        (sv / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        expect(fork_versions(sv, lambda repo: ["neoforge-1.21.1"]) == fork_versions(sv, none) == {"1.21.1": 21},
               "a single-version fork: its one version, as before")
        run("checkout", "-q", "neoforge-26.3")
        (lib / ".port/26.3/branch.properties").write_text("minecraft_version=26.3\njava_version=25\nupstream=authors/main\n"
                                                         "upstream_commit=" + "a" * 40 + "\n", encoding="utf-8")
        run("add", "-A"); run("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "freeze")
        run("checkout", "-q", "neoforge-1.21.1")
        rm = {w: (ok, det) for ok, w, det in remote_checks(lib)}
        expect(not rm[f"remote authors of {lib}"][0] and "exit 19" in rm[f"remote authors of {lib}"][1]
               and "git remote add authors" in rm[f"remote authors of {lib}"][1]
               and "set-url --push authors DISABLED" in rm[f"remote authors of {lib}"][1] and rm[f"origin/HEAD of {lib}"][0],
               f"the freeze's remote missing: exit 19 named, the fetch-only add command: {rm}")
        run("remote", "add", "authors", "https://github.com/owner/upstreamlib.git")
        rm = {w: (ok, det) for ok, w, det in remote_checks(lib)}
        expect(rm[f"remote authors of {lib}"][0], f"the remote there: ok: {rm}")
        rs = remote_checks(sv)
        expect([(ok, w) for ok, w, _d in rs] == [(None, f"origin/HEAD of {sv}")] and "remote set-head origin -a" in rs[0][2],
               f"a single-version fork with no origin/HEAD: the same warning as a version-branch head (#161 U1, E6): {rs}")
        # a single-version fork whose origin also has a neoforge-26.x branch that is no port (the authors', old work):
        # its versions and its verdict exactly as before origin was read
        expect(fork_versions(sv, lambda repo: ["neoforge-1.21.1", "neoforge-26.3", "neoforge-26.1.2"]) == {"1.21.1": 21},
               f"a single-version fork: origin's other neoforge-<v> names not counted: {fork_versions(sv, lambda repo: ['neoforge-26.3'])}")
        run_sv = lambda *a: subprocess.run(["git", "-C", str(sv), *a], capture_output=True, text=True, encoding="utf-8", check=True)
        run_sv("remote", "add", "origin", "https://github.com/owner/examplemod.git")
        res_sv = checks(whole=nf, forks=[("owner/examplemod", sv)], env={"GH_TOKEN": "y", "XDG_RUNTIME_DIR": str(xdg)}, find_java=jdks.get,
                        lib=lambda n: False, linux=True, heads=lambda repo: ["neoforge-1.21.1", "neoforge-26.3"])
        expect(all(ok is not False for ok, _w, _d in res_sv) and not any("JDK 25" in w for _o, w, _d in res_sv)
               and [w for ok, w, _d in res_sv if ok is None] == [f"origin/HEAD of {sv}"],
               f"a single-version fork with no origin/HEAD and an authors' 26.x branch: nothing missing, the origin/HEAD "
               f"warning, no 26.x JDK: {res_sv}")
        # E6: a single-version fork's authors' remote, from the set's weekly-plan.json (on the library's head)
        cfg = {"forks": [{"repo": "owner/examplelib", "upstream": "https://github.com/up/examplelib", "upstream_branch": "main"},
                         {"repo": "owner/examplemod", "upstream": "https://github.com/up/examplemod", "upstream_branch": "dev"}]}
        (sv / ".github").mkdir()
        (sv / ".github/weekly-plan.json").write_text(json.dumps(cfg), encoding="utf-8")
        run_sv("add", "-A"); run_sv("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "plan")
        ups = plan_upstreams([sv])
        expect(ups.get("owner/examplemod") == ("https://github.com/up/examplemod", "dev"), f"plan_upstreams: {ups}")
        rs = {w: (ok, det) for ok, w, det in remote_checks(sv, ups)}
        expect(rs[f"authors' remote of {sv}"][0] is False and "git -C" in rs[f"authors' remote of {sv}"][1]
               and "remote add authors https://github.com/up/examplemod" in rs[f"authors' remote of {sv}"][1]
               and "set-url --push authors DISABLED" in rs[f"authors' remote of {sv}"][1],
               f"a single-version fork without its authors' remote: missing, with the fetch-only add: {rs}")
        run_sv("remote", "add", "upstream", "git@github.com:Up/examplemod.git")
        rs = {w: (ok, det) for ok, w, det in remote_checks(sv, ups)}
        expect(rs[f"authors' remote of {sv}"][0] is True and "--upstream upstream/dev" in rs[f"authors' remote of {sv}"][1],
               f"the authors' remote there (another URL form): ok: {rs}")
        res = checks(whole=nf, forks=[("owner/examplemod", sv)], env={"GH_TOKEN": "y", "XDG_RUNTIME_DIR": str(xdg)}, find_java=jdks.get,
                     lib=lambda n: False, linux=True, heads=none)
        expect(any(w == f"authors' remote of {sv}" and ok for ok, w, _d in res), f"checks() reads the set's config: {res}")
        # a version-branch fork with the same config: its remote lines are its freezes', exactly as before
        before = remote_checks(lib)
        expect(remote_checks(lib, {"owner/examplelib": ("https://github.com/up/examplelib", "main")}) == before
               and not any("authors' remote" in w for _o, w, _d in before),
               f"a version-branch fork: no weekly-plan remote line, its freeze lines unchanged: {before}")
        # weekly round 2026-10-31: a cloud clone of the fork's GitHub default branch (the authors' own branch, the port
        # head not checked out) holds none of the port's branches -- no 26.x JDK, no freeze remote, no weekly-plan.json
        # read. make_whole fetches origin's neoforge-* branches first, as round.py init does, and the checks see them.
        au = d / "authors-default"; au.mkdir()
        ga = lambda *a: subprocess.run(["git", "-C", str(au), *a], capture_output=True, text=True, encoding="utf-8", check=True)
        cm = lambda m: (ga("add", "-A"), ga("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", m))
        ga("init", "-q", "-b", "main"); ga("config", "core.autocrlf", "false")
        (au / "gradle.properties").write_text("minecraft_version=1.20.1\n", encoding="utf-8"); cm("authors")
        ga("checkout", "-q", "-b", "neoforge-1.21.1")
        (au / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        (au / ".port").mkdir(); (au / ".port/KNOWN-ISSUES.json").write_text("{}\n", encoding="utf-8")
        (au / ".github").mkdir(); (au / ".github/weekly-plan.json").write_text(json.dumps(cfg), encoding="utf-8"); cm("port")
        ga("checkout", "-q", "-b", "neoforge-26.1.2"); (au / ".port/26.1.2").mkdir()
        (au / ".port/26.1.2/branch.properties").write_text("minecraft_version=26.1.2\njava_version=25\nupstream=authors/main\n",
                                                          encoding="utf-8"); cm("26.1.2")
        ga("checkout", "-q", "main")
        gh_url = "https://github.com/owner/examplelib.git"

        def cloud_clone(name, branch):
            c = d / name
            subprocess.run(["git", "clone", "-q", "--single-branch", "--depth", "1", "-b", branch, au.as_uri(), str(c)],
                           check=True, capture_output=True)
            return c
        cc = cloud_clone("cloud", "main")
        subprocess.run(["git", "-C", str(cc), "remote", "set-url", "origin", gh_url], check=True)
        res0 = checks(whole=nf, forks=[("owner/examplelib", cc)], env={"GH_TOKEN": "y"}, find_java=jdks.get, linux=False,
                      heads=none)
        expect([w for ok, w, _d in res0 if ok is False] == [],
               f"control: the clone as given hides its 26.x JDK and its freeze's remote (nothing missing): {res0}")
        subprocess.run(["git", "-C", str(cc), "remote", "set-url", "origin", au.as_uri()], check=True)
        expect(make_whole(cc) is None and git(cc, "rev-parse", "--verify", "-q", "refs/remotes/origin/neoforge-26.1.2")[0] == 0
               and git(cc, "rev-parse", "--abbrev-ref", "HEAD")[1].strip() == "main",
               "make_whole fetches origin's neoforge-* branches as remote-tracking refs; the checkout stays where it was")
        expect(make_whole(cc) is None, "a whole clone: nothing to fetch, no error")
        # a version branch LOWER than the head that carries an older config: the head's config wins
        ga("checkout", "-q", "-b", "neoforge-1.20.6", "neoforge-26.1.2"); (au / ".port/1.20.6").mkdir()
        (au / ".port/1.20.6/branch.properties").write_text("minecraft_version=1.20.6\n", encoding="utf-8")
        (au / ".github/weekly-plan.json").write_text(json.dumps({"forks": [{"repo": "owner/examplemod", "upstream":
                                                     "https://github.com/stale/examplemod"}]}), encoding="utf-8")
        cm("an older config on a version branch"); ga("checkout", "-q", "main")
        told = []
        expect(make_whole(cc, say=told.append) is None and told == ["neoforge-1.20.6"],
               f"a branch origin gained is fetched, and said: {told}")
        bad_ = d / "no-origin"
        subprocess.run(["git", "clone", "-q", "--single-branch", "-b", "main", au.as_uri(), str(bad_)], check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", str(bad_), "remote", "set-url", "origin", (d / "gone.git").as_uri()], check=True)
        why_ = make_whole(bad_) or ""
        expect(why_.startswith("cannot list origin's branches (") and ("gone.git" in why_ or "fatal" in why_),
               f"origin that cannot be listed: git's own message in the MISSING line: {why_}")
        ff_ = d / "fetch-fails"         # origin lists, the fetch fails: git's message in the MISSING line
        subprocess.run(["git", "clone", "-q", "--single-branch", "-b", "main", au.as_uri(), str(ff_)], check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", str(ff_), "config", "fetch.negotiationAlgorithm", "bogus"], check=True)
        why_ = make_whole(ff_) or ""
        expect("and fetching them failed: " in why_ and "bogus" in why_ and "clone the fork whole" in why_,
               f"a fetch that fails: git's message in the MISSING line: {why_}")
        # a fetch another git's ref lock refuses is tried again with round.py git()'s backoff (2 + 3n s)
        lk_ = d / "locked"
        subprocess.run(["git", "clone", "-q", "--single-branch", "-b", "main", au.as_uri(), str(lk_)], check=True,
                       capture_output=True)
        lock_ = lk_ / ".git/refs/remotes/origin/neoforge-1.21.1.lock"
        lock_.parent.mkdir(parents=True, exist_ok=True)
        lock_.write_text("", encoding="utf-8")
        slept = []
        why_ = make_whole(lk_, sleep=lambda t: (slept.append(t), lock_.unlink()))
        expect(why_ is None and slept == [2] and git(lk_, "rev-parse", "-q", "--verify", "refs/remotes/origin/neoforge-1.21.1")[0] == 0,
               f"a ref lock once: tried again after 2 s, then fetched: {why_} {slept}")
        lk2 = d / "locked-for-good"
        subprocess.run(["git", "clone", "-q", "--single-branch", "-b", "main", au.as_uri(), str(lk2)], check=True,
                       capture_output=True)
        (lk2 / ".git/refs/remotes/origin").mkdir(parents=True, exist_ok=True)
        (lk2 / ".git/refs/remotes/origin/neoforge-1.21.1.lock").write_text("", encoding="utf-8")
        slept = []
        why_ = make_whole(lk2, sleep=slept.append) or ""
        expect(slept == [2, 5, 8, 11] and "fetching them failed" in why_ and LOCKED_REF.search(why_),
               f"a lock that stays: {FETCH_TRIES} tries, then git's message: {slept} {why_}")
        expect(fetch_timeout({"MMVU_FETCH_TIMEOUT": "90"}) == 90 and fetch_timeout({"MMVU_FETCH_TIMEOUT": "soon"})
               == fetch_timeout({}) == FETCH_TIMEOUT, "MMVU_FETCH_TIMEOUT: whole seconds, else the default")
        if os.name != "nt":      # signals and the ext transport's shell command (POSIX here)
            stub = ("import signal, sys, time\nif sys.argv[1] == 'deaf':\n    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                    "open(sys.argv[2], 'w').close()\ntime.sleep(60)\n")
            (d / "stub.py").write_text(stub, encoding="utf-8")
            for kind, want in (("polite", "terminated"), ("deaf", "killed")):
                up = d / f"{kind}.up"
                t_ = time.time()
                got_ = bounded([sys.executable, str(d / "stub.py"), kind, str(up)], 3, grace=1)
                expect(got_ == (None, want) and up.exists() and time.time() - t_ < 20,
                       f"a {kind} process past its time: asked to end, killed only if it will not: {got_}")
            ext = ["-c", "protocol.ext.allow=always", "ls-remote"]
            (d / "env.sh").write_text("echo prompt=$GIT_TERMINAL_PROMPT >&2\nexit 1\n", encoding="utf-8")
            (d / "hang.sh").write_text("sleep 20\n", encoding="utf-8")
            env0_ = os.environ.get("GIT_TERMINAL_PROMPT")
            os.environ["GIT_TERMINAL_PROMPT"] = "1"        # the caller's own setting does not matter
            try:
                rc_, _o, e_ = net_git(au, ext + [f"ext::sh {(d / 'env.sh').as_posix()}"], 30)
            finally:
                os.environ.pop("GIT_TERMINAL_PROMPT") if env0_ is None else os.environ.update(GIT_TERMINAL_PROMPT=env0_)
            expect(rc_ != 0 and "prompt=0" in e_, f"no terminal prompt on a network read: {rc_} {e_}")
            t_ = time.time()
            (au / ".git/shallow.lock").write_text("", encoding="utf-8")       # as a git stopped mid-fetch leaves it
            rc_, _o, e_ = net_git(au, ext + [f"ext::sh {(d / 'hang.sh').as_posix()}"], 2, grace=2)
            (au / ".git/shallow.lock").unlink()
            expect(rc_ == 1 and "no answer in 2 s: terminated" in e_ and time.time() - t_ < 15
                   and "left behind in its .git: shallow.lock" in e_,
                   f"a network read that never answers is cut off, and a lock it left is named: {rc_} {e_} "
                   f"{time.time() - t_:.1f}s")
        subprocess.run(["git", "-C", str(cc), "remote", "set-url", "origin", gh_url], check=True)
        seen = []
        res = checks(whole=lambda r: seen.append(pathlib.Path(r)) or None, forks=[("owner/examplelib", cc)],
                     env={"GH_TOKEN": "y"}, find_java=jdks.get, linux=False, heads=none)
        by = {w: (ok, det) for ok, w, det in res}
        expect(seen == [cc], f"checks() makes each clone whole before reading it: {seen}")
        j25, ra = by.get("JDK 25", (True, "")), by.get(f"remote authors of {cc}", (True, ""))
        expect(not j25[0] and "26.1.2" in j25[1] and ra[0] is False and "exit 19" in ra[1] and f"authors' remote of {cc}" not in by,
               f"the whole clone: JDK 25 for 26.1.2 and the freeze's `authors` remote are missing: {by}")
        expect(plan_upstreams([cc]).get("owner/examplemod") == ("https://github.com/up/examplemod", "dev"),
               f"weekly-plan.json read from the head branch (not a lower version branch) when HEAD and origin/HEAD lack "
               f"it: {plan_upstreams([cc])}")
        res = checks(whole=lambda r: "fetching them failed", forks=[("owner/examplelib", cc)], env={"GH_TOKEN": "y"},
                     find_java=jdks.get, linux=False, heads=none)
        expect(any(ok is False and w == "version branches of owner/examplelib" and "failed" in det for ok, w, det in res),
               f"a clone that cannot be made whole is missing: {res}")
        # a single-version fork's clone of its head (origin has only that branch): make_whole fetches nothing and the
        # checks are exactly as before
        sh1 = d / "sv-origin"; sh1.mkdir()
        g1 = lambda *a: subprocess.run(["git", "-C", str(sh1), *a], capture_output=True, text=True, encoding="utf-8", check=True)
        g1("init", "-q", "-b", "neoforge-1.21.1")
        (sh1 / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        g1("add", "-A"); g1("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "port")
        svc = d / "sv-cloud"
        subprocess.run(["git", "clone", "-q", "--single-branch", "-b", "neoforge-1.21.1", sh1.as_uri(), str(svc)],
                       check=True, capture_output=True)
        refs_before = git(svc, "for-each-ref")[1]
        expect(make_whole(svc) is None and git(svc, "for-each-ref")[1] == refs_before
               and git(svc, "config", "--get-all", "remote.origin.fetch")[1].split() == ["+refs/heads/neoforge-1.21.1:refs/remotes/origin/neoforge-1.21.1"],
               "a single-version fork's clone of its one branch: nothing fetched, no ref or config written")
        subprocess.run(["git", "-C", str(svc), "remote", "set-url", "origin", "https://github.com/owner/examplemod.git"], check=True)
        a_ = checks(whole=nf, forks=[("owner/examplemod", svc)], env={"GH_TOKEN": "y"}, find_java=jdks.get, linux=False, heads=none)
        expect([w for ok, w, _d in a_ if ok is False] == [] and not any("version branches" in w for _o, w, _d in a_),
               f"the single-version verdict unchanged: {a_}")
        expect(has_lib("libX.so.1", {}, [str(d)]) is False and (d / "libX.so.1").write_bytes(b"") == 0
               and has_lib("libX.so.1", {}, [str(d)]), "has_lib looks in the directories given")
        hosts_check(d, expect, nf, jdks, none)
        hosts_fixture_420(d, expect, nf, jdks, none)
    for m in bad:
        print("FAIL:", m)
    print("self-check:", "OK" if not bad else "FAILED")
    return 0 if not bad else 1


def hosts_check(d, expect, nf, jdks, none):
    """#358: a fixture fork whose build names a Maven repository and a download task of a stand-in host, probed through
    a stub egress proxy (a real local proxy: CONNECT answered 403 for the refused host, a plain request answered 200);
    with the host allowed it passes; a single-version fixture with no build file of its own has no host line."""
    import http.server
    import threading
    hf = d / "hostfork"
    run = lambda *a: subprocess.run(["git", "-C", str(hf), *a], capture_output=True, text=True, encoding="utf-8", check=True)
    hf.mkdir()
    run("init", "-q", "-b", "main")
    run("config", "user.email", "t@example.com"); run("config", "user.name", "t")
    (hf / "settings.gradle").write_text("pluginManagement { repositories { gradlePluginPortal() } }\n", encoding="utf-8")
    (hf / "build.gradle").write_text(
        'repositories { maven { url "http://maven.example.net/releases" } }\n'
        'tasks.register("fetchPacks", Download) { src "https://datapacks.example.org/packs/pack.zip"; dest file("run") }\n'
        '// a schema reference is no download: "https://json-schema.org/draft-07/schema"\n', encoding="utf-8")
    (hf / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
    run("add", "-A"); run("commit", "-qm", "x")
    run("remote", "add", "origin", "https://github.com/owner/examplemod.git")
    hs = gate_hosts(hf)
    expect(sorted(hs) == ["datapacks.example.org", "maven.example.net", "plugins.gradle.org"]
           and hs["datapacks.example.org"][1] == ["HEAD:build.gradle"] and hs["maven.example.net"][0].startswith("http://"),
           f"#358: the hosts read from the build: a Maven repository, a shorthand, a download task; no schema URL: {hs}")
    seen = []

    class Proxy(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_CONNECT(self):               # an https host: the egress proxy refuses every tunnel here
            seen.append(("CONNECT", self.path))
            self.send_response(403, "Forbidden by policy")
            self.end_headers()

        def do_HEAD(self):                  # a plain http host through the proxy: allowed
            seen.append(("HEAD", self.path))
            if "redirect.example.org" in self.path:     # #420: its root redirects to a host the proxy refuses
                self.send_response(302)
                self.send_header("Location", "https://refused.example.org/")
            else:
                self.send_response(200)
            self.end_headers()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    keep = {k: os.environ.get(k) for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "NO_PROXY", "no_proxy")}
    try:
        for k in keep:
            os.environ.pop(k, None)
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        os.environ.update(HTTPS_PROXY=url, HTTP_PROXY=url, https_proxy=url, http_proxy=url)
        res = checks(whole=nf, forks=[("owner/examplemod", hf)], env={"GH_TOKEN": "y"}, find_java=jdks.get, linux=False,
                     heads=none)
        redir = probe("http://redirect.example.org/", timeout=10)
    finally:
        srv.shutdown()
        for k, v in keep.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
    by = {w: (ok, det) for ok, w, det in res}
    dp = by.get("host datapacks.example.org", (None, ""))
    expect(dp[0] is False and "refused by the egress proxy" in dp[1] and "owner/examplemod HEAD:build.gradle" in dp[1]
           and by.get("host maven.example.net", (None,))[0] is True
           and ("CONNECT", "datapacks.example.org:443") in seen and any(m == "HEAD" for m, _p in seen),
           f"#358: through a stub proxy, the refused host is MISSING naming the fork and the file; the allowed one is ok: "
           f"{by} {seen}")
    expect(redir[0] == "ok" and "302" in redir[1] and ("CONNECT", "refused.example.org:443") not in seen,
           f"#420: a host whose root redirects to a host the proxy refuses is reachable, the redirect not followed: "
           f"{redir} {seen}")
    ok_ = checks(whole=nf, forks=[("owner/examplemod", hf)], env={"GH_TOKEN": "y"}, find_java=jdks.get, linux=False,
                 heads=none, probe_=lambda u: ("ok", "HTTP 200"))
    expect([w for o, w, _d in ok_ if o is False] == [] and sum(w.startswith("host ") for _o, w, _d in ok_) == 3,
           f"#358: with every host allowed, preflight passes: {ok_}")
    err = checks(whole=nf, forks=[("owner/examplemod", hf)], env={"GH_TOKEN": "y"}, find_java=jdks.get, linux=False,
                 heads=none, probe_=lambda u: ("ok", "answers HTTP 404 (an error of its own)"))
    expect(not [w for o, w, _d in err if o is False], "#358: a host answering with an error of its own is reachable")
    # an explicit gate_hosts list in the set's config, for what cannot be read statically
    (hf / ".github").mkdir()
    (hf / ".github/weekly-plan.json").write_text(json.dumps({"gate_hosts": ["https://cdn.example.io/x"], "forks": [
        {"repo": "owner/examplemod", "gate_hosts": ["mirror.example.com"]}]}), encoding="utf-8")
    run("add", "-A"); run("commit", "-qm", "gate_hosts")
    probed = []
    checks(whole=nf, forks=[("owner/examplemod", hf)], env={"GH_TOKEN": "y"}, find_java=jdks.get, linux=False, heads=none,
           probe_=lambda u: (probed.append(u), ("ok", "x"))[1])
    expect("https://cdn.example.io/" in probed and "https://mirror.example.com/" in probed,
           f"#358: gate_hosts in .github/weekly-plan.json is probed too: {probed}")
    # a single-version fixture with no extra hosts behaves as today: no host line, nothing probed
    sv = d / "plainfork"
    sv.mkdir()
    subprocess.run(["git", "-C", str(sv), "init", "-q", "-b", "main"], check=True, capture_output=True)
    (sv / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(sv), "-c", "user.email=t@example.com", "-c", "user.name=t", "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(sv), "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "x"],
                   check=True, capture_output=True)
    subprocess.run(["git", "-C", str(sv), "remote", "add", "origin", "https://github.com/owner/plainmod.git"], check=True)
    probed.clear()
    plain = checks(whole=nf, forks=[("owner/plainmod", sv)], env={"GH_TOKEN": "y"}, find_java=jdks.get, linux=False,
                   heads=none, probe_=lambda u: (probed.append(u), ("refused", "x"))[1])
    expect(not probed and not any(w.startswith("host ") for _o, w, _d in plain),
           f"#358 (single-version): no extra host, no probe, as before: {plain}")


def hosts_fixture_420(d, expect, nf, jdks, none):
    """#420, on both kinds of fork: a clone checked out on the authors' unported default branch (its HEAD) whose
    build declares hosts the round never builds against; the port branches declare a refused fallback repository, a
    download task, a CurseForge pin and the set's gate_hosts. Every host refused: only what is needed is MISSING."""
    for kind in ("version-branch", "single-version"):
        fx = d / f"f420-{kind}"
        run = lambda *a: subprocess.run(["git", "-C", str(fx), "-c", "user.email=t@example.com", "-c", "user.name=t", *a],
                                        capture_output=True, text=True, encoding="utf-8", check=True)
        fx.mkdir()
        run("init", "-q", "-b", "authors")
        (fx / "build.gradle").write_text('repositories { maven { url "https://files.unported.example.net/maven" } }\n'
                                         'task get { doLast { new URL("https://dl.unported.example.net/x.zip") } }\n',
                                         encoding="utf-8")
        run("add", "-A"); run("commit", "-qm", "authors")
        run("checkout", "-q", "-b", "neoforge-1.21.1")
        (fx / "settings.gradle").write_text("pluginManagement { repositories { gradlePluginPortal()\n"
                                            "  maven { url = 'https://fallback.example.net/releases' } } }\n", encoding="utf-8")
        (fx / "build.gradle").write_text(
            '// a comment with a brace { and a "quote\n'
            'repositories {\n  maven("https://fallback2.example.net/m2") // kts form\n'
            '  maven { url "https://cursemaven.com"; content { includeGroup "curse.maven" } }\n}\n'
            'publishing { repositories { maven { url "https://upload.example.net/" } } }\n'
            'dependencies { implementation "curse.maven:examplelib-1:2" }\n'
            'tasks.register("fetchPacks", Download) { src "https://packs.example.net/pack.zip" }\n', encoding="utf-8")
        (fx / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        (fx / ".github").mkdir()
        (fx / ".github/weekly-plan.json").write_text(json.dumps({"forks": [
            {"repo": "owner/f420", "head": "neoforge-1.21.1", "gate_hosts": ["cdn.example.net"]}]}), encoding="utf-8")
        run("add", "-A"); run("commit", "-qm", "port")
        if kind == "version-branch":
            run("checkout", "-q", "-b", "neoforge-26.1")
            (fx / ".port/26.1").mkdir(parents=True)
            (fx / ".port/26.1/branch.properties").write_text("minecraft_version=26.1\njava_version=25\n", encoding="utf-8")
            (fx / ".port/26.1/dependency-pins.json").write_text('{"url": "https://pinned.example.net/lib.jar"}', encoding="utf-8")
            run("add", "-A"); run("commit", "-qm", "26.1")
        run("checkout", "-q", "authors")        # a cloud clone: the fork's GitHub default branch
        run("remote", "add", "origin", "https://github.com/owner/f420.git")
        probed = []
        res = checks(whole=nf, forks=[("owner/f420", fx)], env={"GH_TOKEN": "y"}, find_java=jdks.get, linux=False,
                     heads=none, probe_=lambda u: (probed.append(u), ("refused", "Tunnel connection failed: 403"))[1])
        hosts = {w[5:]: ok for ok, w, _d in res if w.startswith("host ")}
        want = {"cdn.example.net": False, "packs.example.net": False, "cursemaven.com": False,
                "fallback.example.net": None, "fallback2.example.net": None, "upload.example.net": None,
                "plugins.gradle.org": None}
        if kind == "version-branch":
            want["pinned.example.net"] = False
        expect(hosts == want and not any("unported" in u for u in probed),
               f"#420 ({kind}): the authors' HEAD is not read; a refused fallback repository is a WARNING; a download "
               f"task, a pin file, a pinned registry coordinate and gate_hosts stay MISSING: {hosts} {probed}")
        if kind == "single-version":
            expect(is_single_version(fx), f"#420: the single-version fixture is one: {fx}")
    # a registry declared but no coordinate pinned: only a fallback
    rg = d / "f420-registry"
    rg.mkdir()
    subprocess.run(["git", "-C", str(rg), "init", "-q", "-b", "neoforge-1.21.1"], check=True, capture_output=True)
    (rg / "build.gradle").write_text('repositories { maven { url "https://cursemaven.com"; content { includeGroup '
                                     '"curse.maven" } } }\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(rg), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(rg), "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "x"],
                   check=True, capture_output=True)
    hs = gate_hosts(rg)
    expect(hs.get("cursemaven.com", (None, None, True))[2] is False,
           f"#420: a registry repository with no pinned coordinate is a fallback, not needed: {hs}")
    (rg / "gradle").mkdir()
    (rg / "gradle/libs.versions.toml").write_text('[libraries]\nexamplelib = { module = "curse.maven:examplelib-1", '
                                                  'version = "2" }\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(rg), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(rg), "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "y"],
                   check=True, capture_output=True)
    hs = gate_hosts(rg)
    expect(hs.get("cursemaven.com", (None, None, False))[2] is True,
           f"#420: a registry coordinate pinned in a version catalog needs the registry: {hs}")


def _refuse_layer(repo, tool):
    """tools/fork-kind.py's refusal of a checkout with the removed .multiversion/ layer at HEAD: None, or the message
    (print it and exit 2)."""
    import importlib.util as _ilu
    s = _ilu.spec_from_file_location("fork_kind", pathlib.Path(__file__).resolve().parent / "fork-kind.py")
    m = _ilu.module_from_spec(s); s.loader.exec_module(m)
    return m.refuse_layer(repo, tool)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fork", action="append", default=[], metavar="OWNER/REPO=DIR", help="a fork of the set and its clone")
    ap.add_argument("--versions", help="comma-separated Minecraft versions (default: what each clone builds)")
    ap.add_argument("--no-client", action="store_true", help="no Gate C client this round: skip libEGL and XDG_RUNTIME_DIR")
    ap.add_argument("--no-hosts", action="store_true", help="probe no download host (a machine with no egress proxy to ask)")
    ap.add_argument("--self-check", action="store_true")
    a = ap.parse_args(argv)
    if a.self_check:
        return self_check()
    forks = []
    for f in a.fork:
        slug, sep, d = f.partition("=")
        if not sep or not re.fullmatch(r"[\w.-]+/[\w.-]+", slug):
            ap.error(f"--fork OWNER/REPO=DIR, got {f!r}")
        forks.append((slug, pathlib.Path(d).expanduser()))
        why = _refuse_layer(pathlib.Path(d).expanduser(), "round-preflight")
        if why:
            print(f"preflight: {slug}: {why}")
            return 2
    if not forks and not a.versions:
        ap.error("--fork OWNER/REPO=DIR (one per fork of the set) or --versions")
    res = checks(forks, a.versions.split(",") if a.versions else None, client=not a.no_client, hosts=not a.no_hosts)
    for ok, what, det in res:
        print(f"preflight: {'ok     ' if ok else 'WARNING' if ok is None else 'MISSING'} {what}: {det}")
    missing = [w for ok, w, _d in res if ok is False]
    print(f"preflight: {len(missing)} missing" + (f" ({', '.join(missing)}): fix these first; a missing clone stops the "
                                                   "round before it freezes the plan" if missing else ""))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
