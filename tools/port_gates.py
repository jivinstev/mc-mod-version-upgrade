#!/usr/bin/env python3
"""The gate harness and Gate A, shared by tools/port-upstream.py (the porting pipeline) and tools/ci-gates.py
(a ported fork's CI). Kept apart from the pipeline so the CI kit (tools/port-ci-kit.py) carries the gates and
not the model-driving stages. Standard library only.
"""
import importlib.util, json, os, pathlib, re, shutil, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_tool(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / file)
    mod = importlib.util.module_from_spec(spec); sys.modules.setdefault(name, mod); spec.loader.exec_module(mod)
    return mod


srcsets = _load_tool("srcsets", "srcsets.py")
targets = _load_tool("targets", "targets.py")
BASH = _load_tool("gitbash", "gitbash.py").BASH   # Git Bash on Windows, where plain "bash" is WSL's launcher


class Fail(Exception):
    def __init__(self, msg, usd=0.0):
        super().__init__(msg); self.usd = usd


def sh(cmd, cwd=None, env=None, timeout=None, log=None):
    r = subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", shell=isinstance(cmd, str))
    if log:
        pathlib.Path(log).write_text(r.stdout + r.stderr, encoding="utf-8")
    return r


def git_root(d):
    """The nearest directory at or above `d` holding `.git` (a directory, or a worktree's file), else None."""
    d = pathlib.Path(d).resolve()
    for p in (d, *d.parents):
        if (p / ".git").exists():
            return p
    return None


def gradlew_of(cwd):
    """The Gradle wrapper a gate runs with `cwd` as the project directory: `gradlew` there (the relative name, as every
    single-project checkout always ran it), else the nearest `gradlew` in an ancestor directory up to the git root (a
    repository of several mods, each a folder with its own settings.gradle and one wrapper at the root: Gradle run from
    the mod's folder builds that folder's project). None when there is none, the caller then runs `gradlew` and fails
    as before."""
    cwd = pathlib.Path(cwd).resolve()
    if (cwd / "gradlew").is_file():
        return "gradlew"
    top = git_root(cwd)
    if top is None:
        return None
    for p in cwd.parents:
        if (p / "gradlew").is_file():
            return (p / "gradlew").as_posix()
        if p == top:
            break
    return None


# A project with NO Gradle wrapper (a repository that keeps no jar, so no gradle/wrapper/gradle-wrapper.jar) is built
# with a Gradle of the version it pins: `gradle-version.txt` (one line, e.g. 9.9.1), else the distributionUrl of a
# gradle/wrapper/gradle-wrapper.properties kept without its jar. Locally that is a `gradle` on PATH (or PORT_GRADLE),
# checked to be that version; Port CI installs it with gradle/actions/setup-gradle (tools/port-ci.py gradle_pin_steps).
GRADLE_PIN_FILE = "gradle-version.txt"
GRADLE_WRAPPER_PROPS = "gradle/wrapper/gradle-wrapper.properties"
GRADLE_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)*(?:-[A-Za-z0-9.]+(?:-[A-Za-z0-9.]+)*)?")
DIST_URL = re.compile(r"(?m)^[ \t]*distributionUrl[ \t]*[=:].*/gradle-([^/\s]*)-[a-z]+\.zip[ \t]*\r?$")
_GRADLE_SEEN = {}     # (the command) -> the version its --version printed, once per process


def gradle_pin_of(d):
    """(the pin file, the version it names; '' when it names none readable) for the project directory `d`, else None:
    `d`/gradle-version.txt (its text without whitespace), else `d`/gradle/wrapper/gradle-wrapper.properties'
    distributionUrl (gradle-<version>-bin.zip). The workflow's pin step reads the same two files the same way."""
    d = pathlib.Path(d)
    f = d / GRADLE_PIN_FILE
    if f.is_file():
        return f, "".join(f.read_text(encoding="utf-8", errors="replace").split())
    w = d / GRADLE_WRAPPER_PROPS
    if w.is_file():
        m = DIST_URL.search(w.read_text(encoding="utf-8", errors="replace"))
        return w, m.group(1) if m else ""
    return None


def gradle_route(cwd):
    """How the project at `cwd` is built: ("wrapper", <gradlew_of>) when a gradlew is found (its own, else the nearest
    above it up to the git root -- every fork with a wrapper, unchanged); else ("pinned", <pin file>, <version>) for
    the nearest directory from `cwd` up to the git root that pins a Gradle version (gradle_pin_of); else None."""
    w = gradlew_of(cwd)
    if w:
        return ("wrapper", w)
    cwd = pathlib.Path(cwd).resolve()
    top = git_root(cwd)
    for p in (cwd, *cwd.parents):
        pin = gradle_pin_of(p)
        if pin:
            return ("pinned", *pin)
        if top is None or p == top:
            break
    return None


def has_gradle(cwd):
    """Can the project at `cwd` be built: a gradlew (its own or an ancestor's) or a pinned Gradle version?"""
    return gradle_route(cwd) is not None


def pinned_gradle(pin, version, env=None):
    """The command that runs the Gradle `pin` names: PORT_GRADLE, else `gradle` on PATH, checked (once per process) to
    print that version. SystemExit, saying what to install, when there is none or it is another version."""
    env = env if env is not None else os.environ
    where = pathlib.Path(pin).as_posix()
    if not GRADLE_VERSION.fullmatch(version or ""):
        raise SystemExit(f"{where} pins no Gradle version this can read (got {version!r}): write one line such as 9.9.1")
    exe = env.get("PORT_GRADLE") or shutil.which("gradle")
    if not exe:
        raise SystemExit(f"no Gradle wrapper (gradlew) up to the git root, and {where} pins Gradle {version}: install "
                         f"Gradle {version} and put its `gradle` on PATH, or name it in PORT_GRADLE")
    # a .bat/.cmd/.exe runs as itself on Windows; a script (Gradle's own `gradle` start script, a test's stand-in)
    # through Git Bash there, and as itself elsewhere
    cmd = ([BASH, exe] if os.name == "nt" and pathlib.Path(exe).suffix.lower() not in (".bat", ".cmd", ".exe")
           else [exe])
    key = tuple(cmd)
    if key not in _GRADLE_SEEN:
        try:
            r = subprocess.run([*cmd, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=600, env=dict(env))
            m = re.search(r"(?m)^Gradle (\S+)", r.stdout or "")
            _GRADLE_SEEN[key] = m.group(1) if m else None
        except (OSError, subprocess.TimeoutExpired):
            _GRADLE_SEEN[key] = None
    got = _GRADLE_SEEN[key]
    if got != version:
        raise SystemExit(f"{where} pins Gradle {version}, but {exe} is "
                         + (f"Gradle {got}" if got else "not a Gradle that runs (`--version` printed no version)")
                         + f": install Gradle {version} and put it first on PATH, or name it in PORT_GRADLE")
    return cmd


def gradlew_cmd(cwd):
    """The start of every gate's Gradle call for the project at `cwd` (gradle_route): [BASH, <its gradlew>]; with no
    wrapper up to the git root, the pinned Gradle (pinned_gradle); with neither, [BASH, "gradlew"], which then fails
    as it always did."""
    route = gradle_route(cwd)
    if route and route[0] == "pinned":
        return pinned_gradle(route[1], route[2])
    return [BASH, route[1] if route else "gradlew"]


def port_root(repo):
    """Where a fork's .port/ records are read for the project at `repo`: `repo` itself when it has .port/ or is the
    repository root (every single-project checkout), else the git root when that holds .port/ (a mod folder of a
    repository of several mods: one .port/<mc>/ for the version branch, at the root)."""
    repo = pathlib.Path(repo)
    if (repo / ".port").is_dir():
        return repo
    top = git_root(repo)
    return top if top is not None and (top / ".port").is_dir() else repo


def central_mirror_on(env=None):
    """Maven Central through Google's mirror (tools/central-mirror.init.gradle) on every gate Gradle call, unless
    PORT_CENTRAL_MIRROR=off. Google mirrors Maven Central only: NeoForge's own maven has no such mirror."""
    return (env if env is not None else os.environ).get("PORT_CENTRAL_MIRROR", "").strip().lower() != "off"


def gradle(repo, args, log, extra_init=(), env=None, timeout=2400):
    cmd = [*gradlew_cmd(repo), "--console=plain"]
    if central_mirror_on(env):
        cmd += ["-I", str(ROOT / "tools/central-mirror.init.gradle")]
    for i in extra_init:
        cmd += ["-I", str(i)]
    cmd += gradle_target_args(env)      # PORT_GRADLE_ARGS: extra arguments every Gradle call of a gate run carries
    return sh(cmd + list(args) + ["-Dorg.gradle.jvmargs=-Xmx6g"], cwd=repo, env=env, timeout=timeout, log=log)


GRADLE_ERROR_CAP = 1000   # PORT_GRADLE_CAP in tools/maxerrs.init.gradle


def compile_log(repo, tasks, log, extra_init=(), env=None, timeout=2400):
    """Compile `tasks` and leave the WHOLE javac error list in `log`, for tools/burndown-count.sh.

    Gradle's own javac integration is quadratic in the error count (tools/maxerrs.init.gradle says why), so the
    compile runs capped, and only a run that HIT the cap is recounted by `portFullErrors` -- the same javac, run
    directly, uncapped -- with its output appended to the same log."""
    init = ROOT / "tools/maxerrs.init.gradle"
    r = gradle(repo, ["-I", str(init), *tasks, "--continue"], log, extra_init=extra_init, env=env, timeout=timeout)
    text = pathlib.Path(log).read_text(encoding="utf-8", errors="replace")
    if not re.search(r"(?m)^\s*%s errors\s*$" % format(GRADLE_ERROR_CAP, ",").replace(",", ",?"), text):
        return r
    full = pathlib.Path(str(log) + ".full")
    r2 = gradle(repo, ["-I", str(init), "portFullErrors", "-PportFullErrorsTasks=" + ",".join(tasks)], full,
                extra_init=extra_init, env=env, timeout=timeout)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write("\n# --- the capped compile hit %d errors; uncapped recount (portFullErrors) ---\n" % GRADLE_ERROR_CAP)
        fh.write(full.read_text(encoding="utf-8", errors="replace"))
    return r2 if r2.returncode else r


def gradle_target_args(env=None):
    """PORT_GRADLE_ARGS: extra Gradle arguments for every call of a gate run, newline-separated."""
    raw = (env if env is not None else os.environ).get("PORT_GRADLE_ARGS", "")
    return [a for a in raw.splitlines() if a.strip()]


def tgt(c):
    """The Target of this run: from --branch normally; from gradle.properties for a caller that never parsed
    arguments (tools/ci-gates.py builds the same context to reuse the harness and Gate A). On a fork's version branch
    (PORT_BRANCH_MC, set by ci-gates.py) the base version's: the harness is then renamed for the branch's version
    (layer_target)."""
    if "target" not in c:
        base = os.environ.get("PORT_BRANCH_BASE") if os.environ.get("PORT_BRANCH_MC") else None
        c["target"] = targets.TARGETS[base] if base in targets.TARGETS else targets.target_of_repo(c["repo"])
    return c["target"]


def author_unlisted_mixins(repo, base):
    """@Mixin classes in the author's tree at `base` that no config of theirs listed: parked by the author.
    The port must keep them unregistered, and the integrity test must not demand otherwise."""
    if not base:
        return []
    out = []
    files = sh(["git", "ls-tree", "-r", "--name-only", base], cwd=repo).stdout.split()
    listed = set()
    for f in files:
        if f.endswith(".json") and "/resources/" in f:
            t = sh(["git", "show", f"{base}:./{f}"], cwd=repo).stdout
            try:
                d = json.loads(t)
            except ValueError:
                continue
            if isinstance(d, dict) and isinstance(d.get("package"), str):
                listed |= {(d["package"], n) for k in ("mixins", "client", "server") for n in d.get(k) or []}
    pkgs = {p for p, _ in listed}
    for f in files:
        if not f.endswith(".java") or "/java/" not in f:
            continue
        cls = f.split("/java/", 1)[1][:-5].replace("/", ".")
        pkg = next((p for p in pkgs if cls.startswith(p + ".")), None)
        if not pkg:
            continue
        name = cls[len(pkg) + 1:]
        if (pkg, name) not in listed and "@Mixin" in sh(["git", "show", f"{base}:./{f}"], cwd=repo).stdout:
            out.append(name)
    return sorted(out)


# The harness's own GameTest structure. A kit-owned name, never the `empty_test` a mod ships for its own GameTests: the
# harness's resources are added to the mod's resource root for the gate run, so a shared name is a duplicate entry
# that fails processResources (and with a duplicate strategy, one of the two files silently loses).
HARNESS_STRUCTURE = "port_ci_harness_empty"
# Entity types the mod deliberately replaces when they join a level, with the fork's reason for each: the baseline's
# every-entity test excuses only the level refusing one of these, and the gate report lists them.
BASELINE_EXEMPT = "baseline-exempt.txt"


def port_file(repo, name, mc=None):
    """The fork's committed .port/<mc>/<name>, else the nearest LOWER version's .port/<v>/<name>, or None, on every kind
    of fork (<mc>: port_mc's order). What these files say (the entities the mod replaces when they join a level, the
    gate subset its GameTest suite needs) is the mod's, not the version's: .port/<lower>/ is carried up by every merge,
    and a single-version fork that moved its minecraft_version keeps its old directory, so a new version inherits
    rather than failing the gate the lower version already settled (measured: a new rung's baseline failed "the level
    refused it"; a new rung ran the whole suite past Port CI's limit). Never a HIGHER version's. An empty file of the
    version's own overrides (it grants nothing, adds no argument); the caller's report names the file used."""
    repo = pathlib.Path(repo)
    mc = port_mc(repo, mc)
    if not mc:
        return None
    root = port_root(repo)
    f = root / ".port" / str(mc) / name
    if f.is_file():
        return f
    d0 = root / ".port"
    lower = sorted((mc_tuple(d.name), d / name) for d in d0.glob("*")
                   if re.fullmatch(r"\d+(\.\d+)+", d.name) and mc_tuple(d.name) < mc_tuple(str(mc))
                   and (d / name).is_file()) if d0.is_dir() else []
    return lower[-1][1] if lower else None


def baseline_exempt_file(repo, mc=None):
    """The fork's .port/<mc>/baseline-exempt.txt, else the nearest lower version's, or None (port_file)."""
    return port_file(repo, BASELINE_EXEMPT, mc)


def baseline_exemptions(repo, modid, mc=None):
    """[(entity id, reason)] from the fork's baseline-exempt.txt, in file order: one `<modid>:<path> <reason>` a line,
    `#` comments and blank lines ignored. A line with no reason, an id outside the mod's namespace or a repeated id is
    refused (Fail): an exemption nobody can explain, or one for another mod's entity, is not one to grant silently."""
    f = baseline_exempt_file(repo, mc)
    if f is None:
        return []
    out, seen = [], set()
    for n, raw in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        line = "" if raw.lstrip().startswith("#") else raw.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        eid, reason = parts[0], (parts[1].strip() if len(parts) > 1 else "")
        where = f"{f.as_posix()}:{n}"
        if not re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", eid):
            raise Fail(f"{where}: {eid!r} is not an entity id (namespace:path)")
        if eid.split(":", 1)[0] != modid:
            raise Fail(f"{where}: {eid} is not in this mod's namespace ({modid}); the baseline only tests the mod's own")
        if not reason:
            raise Fail(f"{where}: {eid} has no reason; say why the mod replaces it (`{eid} <reason>`)")
        if eid in seen:
            raise Fail(f"{where}: {eid} is listed twice")
        seen.add(eid)
        out.append((eid, reason))
    return out


# Extra Gradle arguments for a fork's Port CI gate runs (ci-gates.py --port-ci): e.g. `-Pshard=ci`, so a fork whose
# whole GameTest suite outlasts the kit's Gate B limit gates a subset on Port CI and its full tier elsewhere (a
# keep-current round's local gates, which never read this file). Committed per version, read at run time, so
# regenerating the workflow cannot lose it.
GATE_GRADLE_ARGS = "gate-gradle-args.txt"


def port_mc(repo, mc=None):
    """The Minecraft version a .port/<mc>/ file is looked up for: the given one, else the version branch's
    (PORT_BRANCH_MC), else gradle.properties' minecraft_version, else None -- baseline_exempt_file's order."""
    if mc:
        return str(mc)
    mc = layer_target()
    if mc:
        return mc
    gp = pathlib.Path(repo) / "gradle.properties"
    m = re.search(r"(?m)^\s*minecraft_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8")) if gp.is_file() else None
    return m.group(1) if m else None


def gate_gradle_args_file(repo, mc=None):
    """The fork's .port/<mc>/gate-gradle-args.txt, else the nearest lower version's, or None (port_file): a suite that
    needed a subset on one version needs it on the next, and a new version branch must not run the whole suite past
    Port CI's limit until somebody copies the file. An empty file of the version's own adds nothing."""
    return port_file(repo, GATE_GRADLE_ARGS, mc)


def gate_gradle_args(repo, mc=None):
    """[argument] from the fork's gate-gradle-args.txt, in file order: one Gradle argument a line (an option with a
    value in its one-word form, `-Pshard=ci`, `--exclude-task=check`), `#` comment lines and blank lines ignored. A line
    that is not an option (a task name would run on every Gradle call of the gate run) or holds a space (two arguments
    on one line, which Gradle would get as one) is refused (Fail)."""
    f = gate_gradle_args_file(repo, mc)
    if f is None:
        return []
    out = []
    for n, raw in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        line = "" if raw.lstrip().startswith("#") else raw.strip()
        if not line:
            continue
        where = f"{f.as_posix()}:{n}"
        if not line.startswith("-"):
            raise Fail(f"{where}: {line!r} is not a Gradle option; the file holds options only (`-Pshard=ci`), one a line")
        if re.search(r"\s", line):
            raise Fail(f"{where}: {line!r} holds more than one word; one argument a line (`--exclude-task=check`, not "
                       "`-x check`)")
        out.append(line)
    return out


# A fork's own gate script, declared in a JSON file the fork commits: .port/<mc>/gate-c.json (its Gate C, run by
# ci-gates.py in place of the built-in client phases, issue #308) and .github/port-release-gate.json (its release gate,
# issue #306). One validator for both, so the two files take the same rules:
#   {"schema": 1, "script": "<repo-relative path>.py|.sh", "args": [...], "timeout_minutes": N}  (+ the caller's lists)
# The script runs as an argv (python3 / bash, never a shell string), so every argument is a literal from a charset with
# no quote, `$`, `{`, space or newline; the path has no `..`, no `.` and no component starting with `-`.
GATE_SCRIPT_ARG = re.compile(r"[A-Za-z0-9_.:=/@+-]+")
GATE_SCRIPT_PATH = re.compile(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*")
GATE_SCRIPT_TIMEOUT = (1, 360, 60)                 # minutes: least, most, default
GATE_SCRIPT_CODE = (3, 125)                       # an exit code a file may give a meaning: never 0, 1, 2, nor a shell's 126+
GATE_SCRIPT_SHAPE = '{"schema": 1, "script": "<path>.py|.sh", "args": ["..."], "timeout_minutes": N}'


def gate_script(text, name, repo=None, lists=("args",), shape=GATE_SCRIPT_SHAPE, codes=()):
    """A fork's own gate declaration (`text`, the JSON of the file `name`), validated: {script, timeout_minutes, and
    each of `lists` and `codes`} -- `args` defaults to [], any other list (gate-c.json's release_args) to None when
    absent; each of `codes` (gate-c.json's release_flaky_exit) is an exit code from GATE_SCRIPT_CODE, None when absent.
    A bad file raises Fail naming `name` and what is wrong; it never falls back to a default. `repo` None: the
    script's existence is not checked (a file read at a git ref)."""
    def bad(why):
        return Fail(f"{name}: {why} -- expected {shape}")
    try:
        cfg = json.loads(text)
    except ValueError as e:
        raise bad(f"not JSON ({e})")
    if not isinstance(cfg, dict):
        raise bad("not a JSON object")
    keys = {"schema", "script", "timeout_minutes", *lists, *codes}
    if set(cfg) - keys:
        raise bad("unknown key(s) " + ", ".join(sorted(set(cfg) - keys)))
    if cfg.get("schema") != 1 or isinstance(cfg.get("schema"), bool):
        raise bad(f"schema must be 1, got {cfg.get('schema')!r}")
    script = cfg.get("script")
    if not isinstance(script, str) or not script.endswith((".py", ".sh")):
        raise bad(f"script must be a .py or .sh file in the repository, got {script!r}")
    if not GATE_SCRIPT_PATH.fullmatch(script) or any(x in (".", "..") or x.startswith("-") for x in script.split("/")):
        raise bad(f"script must be a path inside the repository, relative to its root (no '..', no component "
                  f"starting with '-'), got {script!r}")
    if repo is not None and not (pathlib.Path(repo) / script).is_file():
        raise bad(f"script {script}: no such file in the repository")
    out = {"script": script}
    for k in lists:
        if k not in cfg:
            out[k] = [] if k == "args" else None
            continue
        v = cfg[k]
        if not isinstance(v, list) or len(v) > 32:
            raise bad(f"{k} must be a list of at most 32 strings")
        for x in v:
            if not isinstance(x, str) or len(x) > 200 or not GATE_SCRIPT_ARG.fullmatch(x):
                raise bad(f"each of {k} must be 1-200 characters of [A-Za-z0-9_.:=/@+-], got {x!r}")
        out[k] = list(v)
    for k in codes:
        c = cfg.get(k)
        if c is not None and (not isinstance(c, int) or isinstance(c, bool)
                              or not GATE_SCRIPT_CODE[0] <= c <= GATE_SCRIPT_CODE[1]):
            raise bad(f"{k} must be an exit code from {GATE_SCRIPT_CODE[0]} to {GATE_SCRIPT_CODE[1]} (0, 1 and 2 "
                      f"keep their meaning: pass, fail, could not run), got {c!r}")
        out[k] = c
    lo, hi, default = GATE_SCRIPT_TIMEOUT
    t = cfg.get("timeout_minutes", default)
    if not isinstance(t, int) or isinstance(t, bool) or not lo <= t <= hi:
        raise bad(f"timeout_minutes must be a whole number of minutes from {lo} to {hi}, got {t!r}")
    out["timeout_minutes"] = t
    return out


# The fork's own Gate C (issue #308): .port/<mc>/gate-c.json, else the nearest lower version's (port_file).
FORK_GATEC = "gate-c.json"
FORK_GATEC_SHAPE = ('{"schema": 1, "script": "<path>.py|.sh", "args": ["..."], "release_args": ["..."], '
                    '"release_flaky_exit": N, "timeout_minutes": N}')


def fork_gatec_file(repo, mc=None):
    """The fork's .port/<mc>/gate-c.json, else the nearest lower version's, or None (port_file)."""
    return port_file(repo, FORK_GATEC, mc)


def fork_gatec(repo, mc=None):
    """The fork's own Gate C: None without a gate-c.json, else gate_script's dict and `file` (the file used, relative to
    the git root, where the script is relative to and runs). Fail when the file is bad."""
    f = fork_gatec_file(repo, mc)
    if f is None:
        return None
    root = port_root(pathlib.Path(repo))
    rel = f.relative_to(root).as_posix()
    g = gate_script(f.read_text(encoding="utf-8", errors="replace"), rel, root, ("args", "release_args"),
                    FORK_GATEC_SHAPE, ("release_flaky_exit",))
    return dict(g, file=rel)


def with_gradle_args(current, extra):
    """PORT_GRADLE_ARGS with `extra` appended after what it already holds (a round's -Dmaven.repo.local stays)."""
    return "\n".join(a for a in [*(current or "").splitlines(), *extra] if a.strip())


def _java_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def harness_baseline(gt, pkg, modid, exempt):
    """The baseline GameTest source for the harness: the mod's package and namespace, the kit's own structure, and the
    fork's exemptions written into REPLACED."""
    gt = re.sub(r"(?m)^package\s+[\w.]+;", f"package {pkg}.gatetest;", gt).replace('"examplemod"', f'"{modid}"')
    gt = gt.replace('template = "empty_test"', f'template = "{HARNESS_STRUCTURE}"')
    puts = "\n        ".join(f"REPLACED.put({_java_str(e)}, {_java_str(r)});" for e, r in exempt)
    return gt.replace("/*BASELINE_EXEMPT*/", puts)


def harness(c):
    """The external harness: a baseline GameTest, its structure, the mixin integrity test."""
    h, modid = c["dir"] / "harness", c["args"].modid
    # reuse a harness only when it was built for this target by this harness code: a stale one fails the same way
    # on every later run (measured: a pre-1.21.5-adapter harness, reused through a persistent --work-dir)
    exempt = baseline_exemptions(c["repo"], modid)
    stamp = f"{layer_target() or 'base'}\n{_harness_code_hash()}\n{exempt!r}"
    if h.exists() and (h / ".built-for").is_file() and (h / ".built-for").read_text(encoding="utf-8") == stamp:
        return h
    shutil.rmtree(h, ignore_errors=True)
    pkg = (re.search(r"(?m)^package\s+([\w.]+)\s*;", next((c["repo"] / "src/main/java").rglob("*.java")).read_text(
        encoding="utf-8")) or [None, modid])[1].split(".")
    pkg = ".".join(pkg[:2]) if len(pkg) > 1 else pkg[0]
    gt = (ROOT / "templates/neoforge-mod/test-templates/BaselineGameTest.java.example").read_text(encoding="utf-8")
    gt = harness_baseline(gt, pkg, modid, exempt)
    (h / "java" / pkg.replace(".", "/") / "gatetest").mkdir(parents=True)
    (h / "java" / pkg.replace(".", "/") / "gatetest/BaselineGameTest.java").write_text(gt, encoding="utf-8")
    tg0 = tgt(c)
    if tg0.gametest != "registration":     # data liveness: annotation-discovered targets (1.21.x); 26.x registers tests
        dl = (ROOT / "templates/neoforge-mod/test-templates/DataLivenessGameTest.java.example").read_text(encoding="utf-8")
        dl = re.sub(r"(?m)^package\s+[\w.]+;", f"package {pkg}.gatetest;", dl).replace('"examplemod"', f'"{modid}"')
        dl = dl.replace('template = "empty_test"', f'template = "{HARNESS_STRUCTURE}"')
        (h / "java" / pkg.replace(".", "/") / "gatetest/DataLivenessGameTest.java").write_text(dl, encoding="utf-8")
    sd = h / "resources/data" / modid / "structure"; sd.mkdir(parents=True)
    own = [p for p in sorted((c["repo"] / "src").glob(f"*/resources/data/{modid}/structure/{HARNESS_STRUCTURE}.nbt"))]
    if own:
        raise Fail(f"the mod ships {own[0].as_posix()}, the gate harness's own structure name: rename the mod's file")
    import gzip, importlib.util
    spec = importlib.util.spec_from_file_location("ges", ROOT / "tools/gen-empty-structure.py")
    ges = importlib.util.module_from_spec(spec); spec.loader.exec_module(ges)
    tg = tgt(c)
    world_version = targets.derive_pack(tg, [c["repo"]])[0]["world_version"]     # the structure's DataVersion: the target's
    (sd / f"{HARNESS_STRUCTURE}.nbt").write_bytes(gzip.compress(ges.build(modid, HARNESS_STRUCTURE, 9, world_version)))
    sg = importlib.util.spec_from_file_location("sgc", ROOT / "tools/scaffold-gatec.py")
    sgc = importlib.util.module_from_spec(sg); sg.loader.exec_module(sgc)
    (h / "java" / pkg.replace(".", "/") / "test").mkdir(parents=True, exist_ok=True)
    (h / "java" / pkg.replace(".", "/") / "test/ClientBootSmokeTest.java").write_text(
        sgc.render(sgc.TEMPLATE.read_text(encoding="utf-8"), modid, pkg), encoding="utf-8")
    for cfg in [f.name for f in srcsets.mixin_configs(c["repo"]) if f.parent.parent.name == "main"][:1]:
        t = (ROOT / "templates/neoforge-mod/test-templates/MixinConfigIntegrityTest.java.template").read_text(encoding="utf-8")
        t = t.replace("PACKAGE_PLACEHOLDER", pkg).replace("MODID.mixins.json", cfg)
        parked = author_unlisted_mixins(c["repo"], c["args"].base)
        t = t.replace("/*AUTHOR_UNLISTED*/", ", ".join(f'"{n}"' for n in parked))
        if layer_target():
            # a version branch's mixin config is the one processResources wrote (its mixin changes are made at that
            # step): read it from build/resources/main, not the source tree
            t = t.replace('DIR.resolve("src/main/resources/', 'DIR.resolve("build/resources/main/')
        (h / "test" / pkg.replace(".", "/")).mkdir(parents=True)
        (h / "test" / pkg.replace(".", "/") / "MixinConfigIntegrityTest.java").write_text(t, encoding="utf-8")
    if tg.gametest == "registration":
        harness_registration(c, h, pkg)
    layer = layer_target()
    if layer:
        harness_layer_target(h, layer)
        if no_gametest_annotation(layer):
            harness_layer_registration(c, h, pkg, layer)
    (h / ".built-for").write_text(stamp, encoding="utf-8")
    return h


def _harness_code_hash():
    """What the harness is built from: this module, the harness templates and the GameTest adapter."""
    import hashlib
    d = hashlib.sha256()
    for p in [pathlib.Path(__file__), ROOT / "templates/multi-version/tools/gametest_adapter.py",
              *sorted((ROOT / "templates/upstream-harness").rglob("*"))]:
        if p.is_file():
            d.update(p.read_bytes())
    return d.hexdigest()[:16]


def mc_tuple(mc):
    return tuple(int(x) for x in re.findall(r"\d+", mc))


def no_gametest_annotation(mc):
    """1.21.5 removed the annotation-driven GameTest API (net.minecraft.gametest.framework.GameTest,
    neoforge's GameTestHolder / PrefixGameTestTemplate): tests are data-driven GameTestInstances from there on
    (CATALOG V5, V20, V47). 1.21.1-1.21.4 keep the annotations, so their harness is left byte-identical."""
    return mc_tuple(mc) >= (1, 21, 5)


def harness_layer_registration(c, h, pkg, mc):
    """A version branch past 1.21.5: the (already renamed) harness tests are wired by the generated registrar and
    their dead annotations stripped, by the same templates/multi-version/tools/gametest_adapter.py the 26.x route uses.
    The 1.21.5 dialect keeps ResourceLocation and FML's @EventBusSubscriber bus attribute; 1.21.6+ (FML 9) drops the attribute; 1.21.11 writes Identifier (the 26.x rename) over a non-generic TestEnvironmentDefinition; 26.x is the adapter's default."""
    dialect = ("26" if mc_tuple(mc) >= (26,) else "1.21.11" if mc_tuple(mc) >= (1, 21, 11)
               else "1.21.8" if mc_tuple(mc) >= (1, 21, 6) else "1.21.5")
    r = subprocess.run([sys.executable, str(ROOT / "templates/multi-version/tools/gametest_adapter.py"), "--root",
                        str(h / "java"), "--modid", c["args"].modid, "--package", f"{pkg}.gatetest", "--structure",
                        HARNESS_STRUCTURE, "--dialect", dialect],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode or "wired 0 tests" in r.stdout:
        raise Fail(f"wiring the harness GameTests for {mc} failed: {(r.stderr or r.stdout)[-400:]}")


def layer_target(env=None):
    """The Minecraft version of the version branch this run gates (PORT_BRANCH_MC, set by tools/ci-gates.py; its
    harness is renamed for that version), or None (a single-version fork)."""
    return (env if env is not None else os.environ).get("PORT_BRANCH_MC") or None


def harness_table(mc, seen=()):
    """templates/upstream-harness/versions/<mc>.renames.tsv, with any `#!inherit <mc>` line expanded in place."""
    p = ROOT / "templates/upstream-harness/versions" / f"{mc}.renames.tsv"
    if not p.is_file() and not seen:
        # a new 1.21.x target with no table yet inherits the nearest lower 1.21.x table (a hop inside one family
        # mostly needs no harness rows; any it does need still show up as Gate A compile errors). Never across
        # families: a 26.x target without its own table is still refused.
        fam = mc_tuple(mc)[:2]
        lower = sorted((mc_tuple(q.name[:-len(".renames.tsv")]), q) for q in p.parent.glob("*.renames.tsv")
                       if mc_tuple(q.name[:-len(".renames.tsv")])[:2] == fam
                       and mc_tuple(q.name[:-len(".renames.tsv")]) < mc_tuple(mc))
        if lower:
            print(f"[port_gates] no harness table for {mc}: inheriting {lower[-1][1].name}", file=sys.stderr)
            return harness_table(lower[-1][1].name[:-len(".renames.tsv")], (mc,))
    if not p.is_file():
        raise Fail(f"the gate harness has no rename table for Minecraft {mc} "
                   f"(templates/upstream-harness/versions/{mc}.renames.tsv): it is written for 1.21.1")
    if mc in seen:
        raise Fail(f"#!inherit loop at {mc}")
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.startswith("#!inherit "):
            out.append(harness_table(line.split()[1], (*seen, mc)))
        else:
            out.append(line)
    return "\n".join(out)


def harness_layer_target(h, mc):
    """A version branch builds the author's code for another Minecraft version; the harness (written for 1.21.1) gets
    that version's own rename table."""
    table = h.parent / f"harness-{mc}.renames.tsv"
    table.write_text(harness_table(mc) + "\n", encoding="utf-8")
    out = h / "java.renamed"
    r = subprocess.run([sys.executable, str(ROOT / "templates/multi-version/tools/prepare-sources.py"), "--src",
                        str(h / "java"), "--renames", str(table), "--out", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise Fail(f"renaming the harness for {mc} failed: {(r.stderr or r.stdout)[-400:]}")
    shutil.rmtree(h / "java"); out.rename(h / "java")


def read_patch(text):
    """templates/upstream-harness/clientboot-*.patch.txt -> [(old, new)]. `@@ old` / `@@ new` / `@@` blocks;
    text between them is taken as is, minus its last newline; `#` lines outside a block are comments."""
    blocks, state, old, new = [], None, [], []
    for line in text.split("\n"):
        if line.startswith("@@"):
            word = line[2:].strip()
            if word == "old":
                state, old, new = "old", [], []
            elif word == "new" and state == "old":
                state = "new"
            elif word == "" and state == "new":
                blocks.append(("\n".join(old), "\n".join(new))); state = None
            else:
                raise ValueError(f"unexpected {line!r}")
        elif state == "old":
            old.append(line)
        elif state == "new":
            new.append(line)
        elif line.strip() and not line.startswith("#"):
            raise ValueError(f"text outside a block: {line!r}")
    if state:
        raise ValueError("unterminated block")
    return blocks


def apply_patch(text, blocks, name="the file"):
    """Each block replaces exactly one occurrence; anything else is an error, naming the block."""
    for i, (old, new) in enumerate(blocks, 1):
        n = text.count(old)
        if n != 1:
            raise Fail(f"patch block {i} ({old.strip().splitlines()[0][:70]!r}) matches {n} time(s) in {name}, not 1: "
                       "the harness template moved under the 26.2 patch")
        text = text.replace(old, new)
    return text


def harness_registration(c, h, pkg):
    """The harness for a target without @GameTest discovery (26.x): its sources get the target's renames, then
    the generated registrar wires each test by registration (templates/multi-version/tools/gametest_adapter.py;
    CATALOG V5, V20, V47). Only the harness -- the author's tree is never touched. The hand table alone is used,
    not the machine's generated maps: the hand table is all the harness needs (it compiles against the target), and
    the client patch anchors on the text the hand table leaves, which the generated moves would change (GameRules
    moves package) -- so the harness is the same wherever it is generated, CI with no maps included."""
    t, modid = tgt(c), c["args"].modid
    tools = ROOT / "templates/multi-version/tools"
    out = h / "java.renamed"
    r = subprocess.run([sys.executable, str(tools / "prepare-sources.py"), "--src", str(h / "java"), "--renames",
                        str(ROOT / t.rename_table), "--out", str(out)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise Fail(f"renaming the harness for {t.mc} failed: {(r.stderr or r.stdout)[-400:]}")
    shutil.rmtree(h / "java"); out.rename(h / "java")
    patch = ROOT / t.client_patch
    for f in (h / "java").rglob("ClientBootSmokeTest.java"):      # the call shapes a rename cannot express
        f.write_text(apply_patch(f.read_text(encoding="utf-8"), read_patch(patch.read_text(encoding="utf-8")), f.name),
                     encoding="utf-8")
    r = subprocess.run([sys.executable, str(tools / "gametest_adapter.py"), "--root", str(h / "java"), "--modid", modid,
                        "--package", f"{pkg}.gatetest", "--structure", HARNESS_STRUCTURE],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode or "wired 0 tests" in r.stdout:
        raise Fail(f"wiring the harness GameTests failed: {(r.stderr or r.stdout)[-400:]}")


def gate_env(c):
    env = dict(os.environ, PORT_HARNESS_DIR=str(harness(c)), PORT_MODID=c["args"].modid, PORT_LOG_DIR=str(c["dir"]),
               PORT_GRADLE_INIT=str(ROOT / "templates/upstream-harness/gates.init.gradle"))
    return env


def gate_a(c, log):
    lost = srcsets.undeclared_mixin_configs(c["repo"])
    if lost:
        raise Fail(f"mixin config(s) declared in no neoforge.mods.toml [[mixins]] -- they never load: {lost}")
    env = gate_env(c)
    r = gradle(c["repo"], ["test"], log, extra_init=[env["PORT_GRADLE_INIT"]], env=env)
    res = list((c["repo"] / "build" / "test-results/test").glob("*.xml"))
    ran = sum(int(m) for f in res for m in re.findall(r'tests="(\d+)"', f.read_text(encoding="utf-8")))
    bad = sum(int(m) for f in res for m in re.findall(r'(?:failures|errors)="(\d+)"', f.read_text(encoding="utf-8")))
    if r.returncode or bad:
        errs = list(dict.fromkeys(f"{'/'.join(m[0].split('/')[-3:])}:{m[1]}: {m[2].strip()}" for m in re.findall(
            r"(?m)^\s*(\S+\.java):(\d+): error: (.+)$", pathlib.Path(log).read_text(encoding="utf-8", errors="replace"))))[:3]
        raise Fail(f"Gate A failed ({bad} failure(s)); see {log}" + (f" -- first compile error(s): {' | '.join(errs)}" if errs else ""))
    if not ran:
        raise Fail("Gate A ran no tests -- that is not a pass")
    return ran
