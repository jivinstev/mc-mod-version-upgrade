#!/usr/bin/env python3
"""Run a finished port's gates in CI -- no model, no workers, a plain pass/fail with the evidence.

    python3 tools/ci-gates.py --repo . --modid <modid> --base <author's ref> [--gatec launch,spawn,battle,gauntlet]
                              [--summary SUMMARY.md] [--work-dir DIR]

The fork's own CI calls this (templates/upstream-harness/port-ci.yml), so anyone can see on the branch that
the port PROVABLY loads and runs -- not only that it compiles. Measured: none of the four mods ported this
way shipped a test suite of its own, so "the author's tests pass" proves only that the JAR builds.

Same gates the port was held to, with the same code (tools/port_gates.py: the pipeline's own harness and Gate A,
tools/gate-loop.py --no-workers for Gate B and Gate C), so CI cannot judge a port more leniently than the
pipeline did:
  - the author's own `build` (and every Jar task they registered), with none of the harness;
  - Gate A: the mixin-config integrity test (every config entry compiled; every port-added mixin listed);
  - Gate B: a headless dedicated server loads the mod and runs the baseline GameTests;
  - Gate C: a real client under Xvfb + Mesa (software GL): reach the title screen, then spawn every entity.
    A fork with a real-client check of its own declares it in .port/<mc>/gate-c.json (else the nearest lower
    version's): {"schema": 1, "script": "<path>.sh|.py", "args": [...], "release_args": [...], "timeout_minutes": N}.
    On the full environment that script runs in place of the built-in phases, whatever --gatec says (it is the
    fork's gate of record; --no-fork-gatec skips it), once (it owns its retries), as an argv in the fork's checkout,
    under the timeout, with PORT_GATE_MC, PORT_GATE_MODID, PORT_GATE_SET (release or full: --gatec-set, by default
    release on a tag or a release = true dispatch, where release_args replace args), PORT_GATE_REPO and PORT_GATE_OUT
    (a folder for the script's own evidence -- logs, frames -- that Port CI uploads with the gate logs); it is the Gate
    C row (`Gate C -- fork's own (<script>, <set> set)`). The minimal environment records it as `full only`. A bad
    file fails the run; no file changes nothing. "release_flaky_exit": N (3-125, optional) names the exit code the
    script gives when every check passed but one only on its own retry: on the release set that exit is a PASS row
    that starts `WARNING FLAKY` (the release notes quote it), on the full set a FAIL like any other.
    In Port CI a fork with a gate-c.json runs that script in a job of its own, in parallel with the gates:
    --fork-gatec-only runs the author's build and then the fork's Gate C alone (its summary is the release's
    gates-gate-c.md), and the full gates leg passes --fork-gatec-elsewhere, which records the row as `own job`.
The harness is generated OUTSIDE the author's tree (--work-dir, default a temp dir) and wired in with
--init-script, exactly as during the port. The summary (markdown) lists what ran and what passed, and is
what the release notes quote. Standard library only.
"""
import argparse, atexit, shutil, importlib.util, json, os, pathlib, re, subprocess, sys, tempfile, types, zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / file)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


PLATFORM = {"minecraft", "neoforge", "forge", "java", "mixinextras"}


def toml_mods(text):
    """{modId: [required dependency modIds]} from a (neoforge.)mods.toml."""
    mods = re.findall(r'(?s)\[\[mods\]\].*?modId\s*=\s*"([^"]+)"', text)
    out = {m: [] for m in mods}
    for owner, block in re.findall(r'(?s)\[\[dependencies\.([^\]]+)\]\](.*?)(?=\[\[|\Z)', text):
        mid = re.search(r'modId\s*=\s*"([^"]+)"', block)
        req = re.search(r'type\s*=\s*"required"', block) or re.search(r'mandatory\s*=\s*true', block)
        if mid and req and mid.group(1) not in PLATFORM:
            out.setdefault(owner, []).append(mid.group(1))
    return out


def jar_mods(path):
    try:
        z = zipfile.ZipFile(path)
        return toml_mods("".join(z.read(n).decode("utf-8", "replace") for n in z.namelist()
                                 if n in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml")))
    except (OSError, zipfile.BadZipFile):
        return {}


def minimal_exclusions(own_toml, artifacts):
    """The runtime mods a MINIMAL environment leaves out: every mod jar none of whose mods is required -- by this
    mod's neoforge.mods.toml, or (transitively) by a mod that is. Libraries (no mods.toml) and the platform
    stay. -> ([group:module to exclude], {group:module: [modIds]})."""
    own = toml_mods(own_toml)
    need = {d for deps in own.values() for d in deps}
    blocks = len(re.findall(r"\[\[dependencies\.", own_toml))
    parsed = len(re.findall(r'(?s)\[\[dependencies\.([^\]]+)\]\]', own_toml))
    if blocks != parsed:     # a dependency block the parser cannot read would be "not required" -> removed
        raise SystemExit(f"minimal environment: read {parsed} of {blocks} dependency blocks in neoforge.mods.toml")
    jars = {coord: jar_mods(path) for coord, path in artifacts}
    changed = True
    while changed:                                  # close over what the required mods themselves require
        changed = False
        for mods in jars.values():
            if set(mods) & need:
                for deps in mods.values():
                    for d in deps:
                        if d not in need:
                            need.add(d); changed = True
    out = {c: sorted(m) for c, m in jars.items() if m and not (set(m) & (need | PLATFORM))}
    return sorted(out), out


def loaded_mods(log):
    """Mod ids FML listed in its "Mod List:" block -- what the game actually loaded."""
    m = re.search(r"Mod List:\n(.*?)(?:\n\[|\Z)", log, re.S)
    return set(re.findall(r"\(([a-z0-9_.-]+)\)\s*$", m.group(1), re.M)) if m else set()


# What the game prints when it REJECTS a data file and carries on without it. Each is an ERROR or WARN
# line and then silence: the recipe, advancement, tag or loot table simply does not exist, and every
# GameTest still passes. Caught live: 38 advancements and 62 smithing recipes of one port, after green CI.
DATA_REJECTED = re.compile(r"Couldn't parse|Parsing error loading|Couldn't load tag|missing following references|"
                           r"No key \w+ in MapLike|Not a JSON object|Failed to parse|Unknown registry key|"
                           r"MalformedJsonException|Failed to load built-in")


def data_rejections(log, modid):
    """Log lines where the game rejected one of THIS mod's data files: the line, or the one after it (where a
    mod's own loader logs the cause), must name the mod's namespace. Other mods' noise is not this port's."""
    lines, out = log.splitlines(), []
    for i, l in enumerate(lines):
        near = [l] + [x for x in lines[i + 1:i + 2] if not x.startswith("[")]   # a continuation, not a new log line
        if DATA_REJECTED.search(l) and any(f"{modid}:" in x or f"/{modid}/" in x for x in near):
            out.append(l.strip()[:240])
    return list(dict.fromkeys(out))


# A Gradle run that failed only because a dependency or plugin could not be DOWNLOADED (a repository that answered 429 or
# 5xx, timed out, or briefly served nothing) is not a finding on the code: it is run again, up to three times with a
# doubling pause, with --refresh-dependencies, and its row says so. Measured: a dependent's gate failed twice in one hour, once per job, on
# `Plugin [id: 'net.neoforged.gradle.userdev', version: '7.1.39'] was not found` while the same pom answered 200.
# Only a failure whose every "What went wrong" is a download is retried; a compile error, a failing test or a gate is
# never retried here.
DOWNLOAD_FAILURE = re.compile(
    r"was not found in any of the following sources"
    r"|could not resolve plugin artifact"
    r"|Could not resolve all (?:files|dependencies|artifacts|task dependencies) for configuration"
    r"|Could not (?:resolve|download) [\w.\-]+:[\w.\-]+(?::[\w.\-+]+)?"
    r"|Could not (?:GET|HEAD) 'https?://"
    r"|Received status code (?:429|5\d\d)"
    r"|(?:Read|Connect) timed out|Connection reset|Remote host terminated the handshake",
    re.I)
NOT_DOWNLOAD = re.compile(r"Compilation failed|There were failing tests|Execution failed for task '[^']*:(?:compile|test)",
                          re.I)
DOWNLOAD_RETRY_ROW = "passed on a download retry"


def download_failure(log_text):
    """True when the Gradle log failed, and every one of its `* What went wrong:` sections is a download failure (above).
    A log with no such section (Gradle never got that far, or it passed) is not one."""
    parts = re.findall(r"\* What went wrong:\n(.*?)(?=\n\* Try:|\n\* What went wrong:|\Z)", log_text, re.S)
    return bool(parts) and all(DOWNLOAD_FAILURE.search(x) and not NOT_DOWNLOAD.search(x) for x in parts)


def download_failure_text(log_text):
    """The lines a download failure is classified by (DOWNLOAD_FAILURE matches in its `* What went wrong:` sections),
    in order: what two attempts are compared on."""
    parts = re.findall(r"\* What went wrong:\n(.*?)(?=\n\* Try:|\n\* What went wrong:|\Z)", log_text, re.S)
    return tuple(x.strip() for p_ in parts for x in p_.splitlines() if DOWNLOAD_FAILURE.search(x))


def gradle_download_retry(pu, repo, args, log, wait=None, retries=None, sleep=None, **kw):
    """pu.gradle(repo, args, log, **kw), run again while it failed on a download only (download_failure): up to
    `retries` more times (PORT_DOWNLOAD_RETRIES, default 3; 0 means none), each with --refresh-dependencies, after a
    pause that doubles from `wait` seconds (PORT_DOWNLOAD_RETRY_WAIT, default 60: 60, 120, 240). One retry after a
    minute was not enough: a plugin repository that refused a runner did so for several minutes, with the same message,
    and a job re-run later passed (#425). So the first retry always runs; a later retry that fails with the same
    download lines (download_failure_text) as the retry before it ends the retries, so a dependency that does not exist
    costs two pauses, not three. Any other failure ends the retries at once. The first attempt's log is kept beside
    `log` (`<log>.first-attempt`). Returns (result, retried)."""
    import time
    r = pu.gradle(repo, args, log, **kw)
    text = pathlib.Path(log).read_text(encoding="utf-8", errors="replace") if pathlib.Path(log).is_file() else ""
    n = int(os.environ.get("PORT_DOWNLOAD_RETRIES", "3") if retries is None else retries)
    if r.returncode == 0 or n <= 0 or not download_failure(text):
        return r, False
    pathlib.Path(str(log) + ".first-attempt").write_text(text, encoding="utf-8")
    secs = float(os.environ.get("PORT_DOWNLOAD_RETRY_WAIT", "60") if wait is None else wait)
    last = None
    for i in range(n):
        pause = secs * (2 ** i)
        print(f"[ci-gates] Gradle failed on a download only; retry {i + 1} of {n} in {pause:.0f}s with "
              "--refresh-dependencies", flush=True)
        (sleep or time.sleep)(pause)
        r = pu.gradle(repo, ["--refresh-dependencies", *args], log, **kw)
        text = pathlib.Path(log).read_text(encoding="utf-8", errors="replace") if pathlib.Path(log).is_file() else ""
        if r.returncode == 0 or not download_failure(text):
            break
        now = download_failure_text(text)
        if now == last:
            print("[ci-gates] the retry failed on the same download as the one before it; no further retry",
                  flush=True)
            break
        last = now
    return r, True


def install_central_mirror(home=None, env=None):
    """On a Port CI runner, install tools/central-mirror.init.gradle as ~/.gradle/init.d/port-central-mirror.gradle, so
    the Gradle runs that ci-gates does not start itself (a fork's own Gate C script, a client loop) also reach Maven
    Central through Google's mirror; ci-gates' own calls carry it with -I (port_gates.gradle). PORT_CENTRAL_MIRROR=off
    installs nothing (and removes nothing). Only Port CI runs install it: a person's own ~/.gradle is never written.
    Returns the installed path, or None."""
    pu = _load("port_gates_cm", "port_gates.py")
    if not pu.central_mirror_on(env):
        return None
    d = pathlib.Path(home if home is not None else pathlib.Path.home()) / ".gradle/init.d"
    d.mkdir(parents=True, exist_ok=True)
    dst = d / "port-central-mirror.gradle"
    dst.write_text((ROOT / "tools/central-mirror.init.gradle").read_text(encoding="utf-8"), encoding="utf-8")
    return dst


def green_detail(text):
    """What a green gate log proves, in one line: the GameTest count, or the client's PASS line and spawns."""
    m = re.search(r"All (\d+) required tests passed", text) or re.search(r"BOOT_TEST: (PASS[^\n]*)", text)
    spawned = re.search(r"BOOT_TEST: spawned (\d+) creature type", text)
    head = (f"{m.group(1)} required test(s) passed" if m and m.group(1).isdigit() else
            (m.group(1)[:160] if m else "green"))
    return head + (f"; {spawned.group(1)} entity types spawned" if spawned else "")


def log_tails(paths, n=40, cap=12000):
    """The last n lines of each log, for printing into a CI job log when a check fails. CI artifacts cannot be
    downloaded from a cloud session (the egress proxy blocks their storage host), so a failure must carry its own
    evidence in the job output. Printed only on failure: a passing run's output is unchanged."""
    out = []
    for f in sorted(pathlib.Path(x) for x in paths):
        if not f.is_file():
            continue
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        out.append(f"----- tail of {f.name} ({min(n, len(lines))} of {len(lines)} lines) -----")
        out += lines[-n:]
    text = "\n".join(out)
    return text[-cap:] if len(text) > cap else text


# #359: a failed gate's diagnosis printed into the job's console log in a collapsed group, so it can be read through the
# Actions API (the job's log) by a machine that cannot download an artifact (its storage host refused by a proxy)
FAILED_TEST = re.compile(r"(?:^|[\s\]:])([\w.:/-]+) failed!")
PROGRESS = re.compile(r"Preparing spawn area|Preparing start region|Loading terrain|\b\d{1,3}%\s*$|\[[#=>.\- ]{8,}\]|"
                      r"^\s*<[=-]{3,}|^\s*>\s*(?:Task|IDLE)|EXECUTING \[")
DIAG_LINES = 40


def gametest_diagnosis(text, n=DIAG_LINES):
    """[(test id, [the server log lines before its `<id> failed!` line, progress bars left out, the line itself
    last])] for each failed GameTest in a Gate B log; [] when none failed by name."""
    lines = text.splitlines()
    out = []
    for i, ln in enumerate(lines):
        m = FAILED_TEST.search(ln)
        if not m:
            continue
        before = [x for x in lines[max(0, i - 4 * n):i] if x.strip() and not PROGRESS.search(x)][-n:]
        out.append((m.group(1), before + [ln]))
    return out


def console_group(title, lines):
    """A collapsed group of the job's console log (`::group::` ... `::endgroup::`): -> its text."""
    body = [x.replace("::endgroup::", ":: endgroup ::") for x in lines]
    return "\n".join([f"::group::{title}", *body, "::endgroup::"])


GATE_OUTPUTS = ("GATES.md", "GATES-RED.md", "COST.md", "RESIDUE.md", "STUBS.json", "REVIEW.md", "TEST-ITEMS.md",   # what a gate run (and
                "INVENTORY-CHECK.json",      # fork-port.py's done record, layer-inventory.py's account) writes into a target
                "DEPS.md",                   # (and layer-deps.py resolve's table, rewritten by fork-port.py's every setup)
                "DRIFT.md",                  # (and the --accept-upstream-drift line fork-port.py appends before the gates)
                "KNOWN-ISSUES.json")         # (and the known-issues ledger, tools/known-issues.py: a record, never port code)
ROOT_RECORDS = ("README.md",)   # records by their path from the repository root (a README in src/ is jar content)


def tested_tree(repo, mc):
    """The commit a version branch's GATES.md (--mc) certifies. A run on an edited checkout tested more than HEAD, so the record
    says so ("<sha> + uncommitted: a, b") instead of naming a commit that does not hold the code that went green; only
    changes to tracked files count, and the run's own outputs do not. Without --mc (a single-version fork, CI's clean
    checkout) it is HEAD, as before."""
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()
    if not mc:
        return head
    st = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"], capture_output=True,
                        text=True, encoding="utf-8").stdout
    dirty = sorted(f for f in (l[3:].strip() for l in st.splitlines() if len(l) > 3)
                   if f.rsplit("/", 1)[-1] not in GATE_OUTPUTS and f not in ROOT_RECORDS)
    if not dirty:
        return head
    return f"{head} + uncommitted: {', '.join(dirty[:6])}{f' (+{len(dirty) - 6} more)' if len(dirty) > 6 else ''}"


_PORT_ROOT = None


def port_root(repo):
    """Where the .port/ records of the project at `repo` are read: `repo` itself, or -- a mod folder of a repository of
    several mods, run with --repo <folder> -- the git root holding .port/ (tools/port_gates.py port_root)."""
    global _PORT_ROOT
    if _PORT_ROOT is None:
        _PORT_ROOT = _load("port_gates_root", "port_gates.py").port_root
    return _PORT_ROOT(repo)


def branch_version(repo):
    """The Minecraft version of a fork's VERSION BRANCH checked out at `repo` (tools/fork-branches.py: gradle.properties'
    minecraft_version, with .port/<it>/branch.properties beside it -- at the git root for a mod folder, port_root),
    else None -- the port branch and every single-version fork."""
    gp = pathlib.Path(repo) / "gradle.properties"
    m = re.search(r"(?m)^\s*minecraft_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8")) if gp.is_file() else None
    return m.group(1) if m and (port_root(repo) / ".port" / m.group(1) / "branch.properties").is_file() else None


def shipped_jar_file(repo, bv=None):
    """Where the fork names the jar a player installs (one glob under the build's libs): .port/<mc>/shipped-jar.txt on
    every kind of fork (<mc>: the version branch's, else gradle.properties' minecraft_version), None when no version
    can be read."""
    gp = pathlib.Path(repo) / "gradle.properties"
    m = re.search(r"(?m)^\s*minecraft_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8")) if gp.is_file() else None
    mc = bv or (m.group(1) if m else None)
    return port_root(repo) / ".port" / mc / "shipped-jar.txt" if mc else None


def read_kv(path):
    p = pathlib.Path(path)
    return dict(re.findall(r"(?m)^\s*([\w.:\\-]+)\s*=\s*(.*?)\s*$", p.read_text(encoding="utf-8"))) if p.is_file() else {}


LIBRARY_SKIP = ("spawn", "battle")


SV_PROPS = "port.properties"      # a single-version fork's per-version settings (.port/<mc>/): library=true


def sv_mc(repo):
    """gradle.properties' minecraft_version of a checkout that is no version branch (a single-version fork, or a
    version-branch fork's head), else None."""
    gp = pathlib.Path(repo) / "gradle.properties"
    m = re.search(r"(?m)^\s*minecraft_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8")) if gp.is_file() else None
    return m.group(1) if m and not branch_version(repo) else None


def summary_head(repo, modid, mc, bv, env):
    """The summary's first line, which GATES.md readers parse (`at `<commit>` for Minecraft <v>`): the version is --mc
    on a version branch, and gradle.properties' on a checkout that is no version branch (#161 U5: a single-version
    fork's GATES.md in .port/<mc>/ names its version, as a version branch's does)."""
    mc_ = mc or (sv_mc(repo) if not bv else None)
    return (f"Gates for `{modid}` at `{tested_tree(repo, mc)}`{f' for Minecraft {mc_}' if mc_ else ''} ({env} environment) "
            "-- run by CI with no model and no fixes applied:")


def is_library(repo, bv):
    """A library: a version branch marked library=true in its .port/<bv>/branch.properties (the library rule stands
    in for the skipped phases: a dependent's Gate C against the jar, tools/fork-branches.py), or a single-version fork
    marked library=true in .port/<mc>/port.properties (#161 U5, B1: the keep-current round's pre-merge dependent gate,
    tools/round.py depgate, stands in -- a round refuses a marked library with no dependent in its set)."""
    if bv:
        return read_kv(port_root(repo) / ".port" / bv / "branch.properties").get("library") == "true"
    mc = sv_mc(repo)
    return bool(mc) and read_kv(port_root(repo) / ".port" / mc / SV_PROPS).get("library") == "true"


def library_phases(phases, library):
    """A library fork's Gate C phases: without spawn and battle, which spawn the mod's entities -- a library has none,
    so they check nothing there (issue #133); its versions are proven by a dependent's Gate C instead
    (tools/fork-branches.py library-record). -> (phases kept, phases skipped)."""
    if not library:
        return phases, []
    return [p for p in phases if p not in LIBRARY_SKIP], [p for p in phases if p in LIBRARY_SKIP]


def cf_jars(libs, found):
    """The CurseForge variant jar(s) a build writes beside the shipped one (`*_cf*.jar`): each is booted by the
    shipped-jar gate too, since players install it."""
    return [j for j in sorted(pathlib.Path(libs).glob("*_cf*.jar")) if j != found and "-sources" not in j.name] \
        if pathlib.Path(libs).is_dir() else []


def wiring_ref(repo, bv, base):
    """The sources tools/audit-wiring.py compares the tree with: a version branch's parent branch (origin's, else the
    local one), else the authors' ref (--base); None when neither resolves."""
    cands = []
    if bv:
        parent = read_kv(port_root(repo) / ".port" / bv / "branch.properties").get("parent")
        if parent:
            cands += [f"origin/{parent}", parent]
    if base:
        cands.append(base)
    for ref in cands:
        if ref.startswith("-"):
            continue                    # never an option to git
        if subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
                          capture_output=True).returncode == 0:
            return ref
    return None


def report_row(name, rc, out, prefix):
    """A REPORT row (a finding the run states, never a red gate) for an audit's exit and output, or None when it found
    nothing or could not run: a clean tree's GATES.md is exactly what it was."""
    if rc != 1:
        return None
    lines = [l[len(prefix):].strip() for l in out.splitlines() if l.startswith(prefix)]
    # a crash (a traceback, also exit 1) is no finding: the audit's own count line must close its output
    if not lines or not re.match(r"\d+ (?:finding|stale)", lines[-1]) or len(lines) < 2:
        return None
    return hits_row(name, lines[:-1])


def hits_row(name, hits):
    return f"| {name} | REPORT | {len(hits)} to read: " + "; ".join(h.replace('|', '/') for h in hits)[:600] + " |"


ZERO_USES_ROW = "Durability -- no 0-use tier fed to durability(), an unbreakable tool that breaks on its first hit (report)"


def zero_uses_row(repo, work):
    """The REPORT row of tools/audit-zero-uses.py (CATALOG 177) over the repo's sources, or None: every kind of fork
    (a single-version one and a version branch alike), static, no build needed. Never a FAIL."""
    r = subprocess.run([sys.executable, str(ROOT / "tools/audit-zero-uses.py"), str(repo)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    (pathlib.Path(work) / "audit-zero-uses.log").write_text(r.stdout + r.stderr, encoding="utf-8")
    print((r.stdout.strip().splitlines() or ["audit-zero-uses: no output"])[-1], flush=True)
    row = report_row(ZERO_USES_ROW, r.returncode, r.stdout, "audit-zero-uses:")
    # hits a ModifyDefaultComponentsEvent handler may cover (exit 3, or beside findings): still a REPORT row, never
    # silent -- which items the handler matches is not followed, so someone verifies it
    hp = "audit-zero-uses (handled):"
    handled = [l[len(hp):].strip() for l in r.stdout.splitlines() if l.startswith(hp)] if r.returncode in (1, 3) else []
    closed = re.search(r"(?m)^audit-zero-uses: \d+ finding\(s\)", r.stdout)
    if not handled or not closed:
        return row
    by = sorted({h.rsplit(" -- handled by ", 1)[-1].split(" (verify", 1)[0] for h in handled})
    note = (f"{len(handled)} 0-use tier(s) handled by {', '.join(by)} -- verify it covers these items: "
            + "; ".join(h.split(" -- handled by ", 1)[0] for h in handled))
    if row:
        return row[:-2] + " / " + note.replace("|", "/")[:400] + " |"
    return f"| {ZERO_USES_ROW} | REPORT | " + note.replace("|", "/")[:600] + " |"


MIXIN_ROW = "Mixin targets -- every injection point against the build's Minecraft sources (report)"
LISTENER_ROW = "Event listeners -- none names an abstract or interface event (report)"


def skipped_row(name, why):
    """The row of an audit that had something to check and could not run: said, never a pass and never red."""
    return f"| {name} | REPORT | skipped: {' '.join(why.split()).replace('|', '/')[:300]} |"


def _blocks(out, count_rx):
    """The findings of an audit that prints `  <file>  <what>`, each followed by indented detail lines, and closes with
    a count line matching count_rx: [(head, [detail, ...]), ...] -- head as printed, its padding kept -- or None when
    the output does not close that way (a crash, a refusal)."""
    lines = [l.rstrip() for l in out.splitlines() if l.strip()]
    if not lines or not re.fullmatch(count_rx, lines[-1].strip()):
        return None
    hits = []
    for l in lines[1:-1]:                    # lines[0] is the audit's own "checked N ..." line
        if l.startswith("      ") and hits:
            hits[-1][1].append(" ".join(l.split()))
        elif l.startswith("  "):
            hits.append((l[2:], []))
    return hits or None


def mixin_row(rc, out):
    """A REPORT row for tools/audit-mixin-targets.py's exit and output, or None: all targets match (0), no vanilla
    target checked (2), or a crash (a traceback, no closing `N MISMATCH(ES)` line)."""
    hits = mixin_hits(rc, out)
    return hits_row(MIXIN_ROW, hits) if hits else None


def mixin_hits(rc, out, repo=None, roots=()):
    """One line per mismatch of tools/audit-mixin-targets.py's output, or None (clean, nothing checked, a crash). Its
    file is the repo-relative POSIX path (repo_file): the audit prints it after the mixin package on POSIX and, as a
    backslash path it cannot split, absolute on Windows."""
    hits = _blocks(out, r"\d+ MISMATCH\(ES\)") if rc == 1 else None
    fmt = lambda w: finding(w, MIXIN_HEAD, repo, roots)
    return [f"{fmt(w)}: " + ", ".join(d) if d else fmt(w) for w, d in hits] if hits else None


MIXIN_HEAD = r"(.+?)\s+(@.*)"        # `<file>  @Inject name`: the mixin audit's finding head
LISTENER_HEAD = r"(.+?)\s+(\S+)"    # `<file>  EventType`: the listener audit's


def finding(head, rx, repo, roots):
    """`<file> <what>` from an audit's printed head, its file made repo-relative and POSIX."""
    m = re.fullmatch(rx, head.strip())
    path, what = (m.group(1), m.group(2)) if m else (head.strip(), "")
    return " ".join([repo_file(path, repo, roots), *what.split()])


def repo_file(path, repo, roots=()):
    """A finding's file as a repo-relative POSIX path, the same on every OS and machine: given absolute, relative to a
    source root (the listener audit), or after its mixin/ or mixins/ package (the mixin audit); else as printed, with
    forward slashes."""
    t = path.replace("\\", "/")
    if repo is None:
        return t
    base = pathlib.Path(repo).resolve()
    cands = [pathlib.Path(path)] if os.path.isabs(path) or re.match(r"[A-Za-z]:[\\/]", path) else []
    cands += [pathlib.Path(r) / t for r in roots]
    cands += sorted(f for r in roots for f in pathlib.Path(r).rglob(pathlib.PurePosixPath(t).name)
                    if f.as_posix().endswith("/" + t) and in_mixin_package(f.relative_to(r)))
    for c in cands:
        try:
            if c.is_file():
                return c.resolve().relative_to(base).as_posix()
        except (OSError, ValueError):
            continue
    return t


def listener_row(rc, out, repo=None, roots=()):
    """A REPORT row for tools/audit-event-listeners.py's exit and output, or None: no abstract event (0), no listener
    checked (2), or a crash (no closing `N LISTENER(S) THE BUS WILL REFUSE` line). Files repo-relative and POSIX."""
    hits = _blocks(out, r"\d+ LISTENER\(S\) THE BUS WILL REFUSE") if rc == 1 else None
    fmt = lambda w: finding(w, LISTENER_HEAD, repo, roots)
    return hits_row(LISTENER_ROW, [f"{fmt(w)}: " + d[0].split(" is ", 1)[0] + " is abstract or an interface" if d else fmt(w)
                                   for w, d in hits]) if hits else None


def refused(r):
    """Why an audit that exited 1 without a finding refused to run (its sys.exit message), or None: a crash -- a
    traceback -- is no finding and no refusal, so it writes no row."""
    err = (r.stderr or "").strip()
    if r.returncode != 1 or not err or "Traceback (most recent call last)" in err + (r.stdout or ""):
        return None
    return err.splitlines()[0]


CLASSPATH_TIMEOUT = 300    # seconds: a hung classpath resolution must not eat Port CI's job time limit
AUDIT_TIMEOUT = 600        # seconds, for each audit run (javap included)


def mixin_configs(repo):
    """The mixin classes the fork's mixin configs list: every JSON under src/*/resources with a "package" and a
    mixins/client/server list (as port_gates.author_unlisted_mixins reads the authors'), as fully qualified names."""
    out = set()
    for f in sorted(pathlib.Path(repo).glob("src/*/resources/**/*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("package"), str):
            out |= {f"{d['package']}.{n}" for k in ("mixins", "client", "server") for n in d.get(k) or [] if isinstance(n, str)}
    return out


def in_mixin_package(rel):
    return bool({"mixin", "mixins"} & set(pathlib.PurePath(rel).parts[:-1]))


def mixin_scope(repo):
    """(roots, unchecked): the source roots tools/audit-mixin-targets.py is run on, one run each -- every src/*/java
    holding a @Mixin file in a mixin/ or mixins/ package, the only files it reads -- and the configured mixins it cannot
    check, each with why (a Kotlin source, a package outside mixin/ or mixins/, no source found)."""
    repo = pathlib.Path(repo)
    trees = sorted(p for p in repo.glob("src/*/java") if p.is_dir())
    roots = {t for t in trees for f in t.rglob("*.java")
             if in_mixin_package(f.relative_to(t)) and "@Mixin" in f.read_text(encoding="utf-8", errors="replace")}
    unchecked = []
    for fqn in sorted(mixin_configs(repo)):
        rel = fqn.split("$", 1)[0].replace(".", "/")       # a nested mixin, Outer$Inner, is in Outer's file
        java = [t for t in trees if (t / f"{rel}.java").is_file()]
        if java:
            if in_mixin_package(f"{rel}.java"):
                roots.add(java[0])
            else:
                unchecked.append(f"{fqn} (not in a mixin/ or mixins/ package)")
        elif any(repo.glob(f"src/*/*/{rel}.kt")):
            unchecked.append(f"{fqn} (Kotlin)")
        else:
            unchecked.append(f"{fqn} (no Java source under src/*/java)")
    return sorted(roots), unchecked


def has_listeners(trees):
    return any(re.search(r"@SubscribeEvent\b|\baddListener\s*\(", f.read_text(encoding="utf-8", errors="replace"))
               for t in trees for f in pathlib.Path(t).rglob("*.java"))


def gradle_classpath(repo, work):
    """Gradle's own resolved compile classpath of the build (tools/qtc-init.gradle), as tools/fork-port.py's audit
    stage reads it: (file, "") or (None, why). Never rebuilt by hand (CATALOG X25b-ii)."""
    pu, log = _load("port_gates", "port_gates.py"), pathlib.Path(work) / "qtc-classpath.log"
    try:
        pu.gradle(repo, ["-I", str(ROOT / "tools/qtc-init.gradle"), "-q", "qtcClasspath"], log, timeout=CLASSPATH_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {CLASSPATH_TIMEOUT:g}s resolving Gradle's compile classpath"
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    m = re.search(r"QTC_CLASSPATH_BEGIN\n(.*?)QTC_CLASSPATH_END", text, re.S)
    jars = [l.strip() for l in m.group(1).splitlines() if l.strip()] if m else []
    if not jars:
        m = re.search(r"\* What went wrong:\n(?:.*\n)*?\s*> (.+)", text)
        return None, "Gradle printed no compile classpath" + (f": {m.group(1).strip()[:160]}" if m else "") + \
            " (qtc-classpath.log)"
    cp = pathlib.Path(work) / "qtc-classpath.txt"
    cp.write_text("\n".join(jars) + "\n", encoding="utf-8")
    return cp, ""


def target_audit_rows(repo, bv, work, classpath=gradle_classpath):
    """Report-only rows of the two audits that ask the build's own Minecraft and NeoForge whether the code still binds:
    the mixins' targets (tools/audit-mixin-targets.py, against the sources jar the build staged, once per source root
    holding mixins) and the event listeners' types (tools/audit-event-listeners.py, against Gradle's resolved compile
    classpath). A finding is a REPORT row; a clean audit, or a tree with nothing for it to check, writes none (GATES.md
    unchanged); an audit with something to check and a missing input, a timeout, or configured mixins it cannot read
    writes `skipped: <why>`; a crash writes nothing. Never a FAIL."""
    repo, work, rows = pathlib.Path(repo).resolve(), pathlib.Path(work), []

    def run(tool, log, *args):
        """(returncode, stdout, why it could not run or None); a timeout is a reason, never a crash."""
        try:
            r = subprocess.run([sys.executable, str(ROOT / "tools" / f"{tool}.py"), str(repo), *args], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=AUDIT_TIMEOUT)
        except subprocess.TimeoutExpired:
            (work / log).write_text(f"timed out after {AUDIT_TIMEOUT:g}s\n", encoding="utf-8")
            return None, "", f"timed out after {AUDIT_TIMEOUT:g}s"
        (work / log).write_text(r.stdout + r.stderr, encoding="utf-8")
        print(f"{tool}: " + (r.stdout.strip().splitlines() or ["no output"])[-1], flush=True)
        return r.returncode, r.stdout, refused(r)

    try:
        roots, unchecked = mixin_scope(repo)
        jar = _load("amt", "audit-mixin-targets.py").find_sources_jar(str(repo)) if roots else None
        hits, skipped = [], []
        if roots and not jar:
            skipped.append("no Minecraft sources jar staged by the build (build/moddev/artifacts/*-sources.jar or "
                           "build/neoForm/*/sources.jar or build/neoForm/*/steps/transformSource/outputs.jar)")
        for root in roots if jar else []:
            name = root.relative_to(repo).as_posix()
            rc, out, why = run("audit-mixin-targets", "audit-mixin-targets.log" if len(roots) == 1 else
                               f"audit-mixin-targets-{root.parent.name}.log", jar, f"--sources={root}")
            found = mixin_hits(rc, out, repo, [root])
            if found:              # each finding's path is repo-relative, so it names its source root itself
                hits += found
            elif why:
                skipped.append(f"{name}: {why}" if len(roots) > 1 else why)
        if unchecked:
            skipped.append(f"{len(unchecked)} configured mixin(s) the audit cannot read: " + ", ".join(unchecked))
        rows += [hits_row(MIXIN_ROW, hits)] if hits else []
        rows += [skipped_row(MIXIN_ROW, "; ".join(skipped))] if skipped else []
    except Exception as e:         # the audit's plumbing never reddens or stops the gates
        print(f"[ci-gates] mixin-target audit not run: {e}", flush=True)
    try:
        trees = sorted(str(p) for p in repo.glob("src/*/java") if p.is_dir())
        if has_listeners(trees):
            cp, why = (None, "no javap on PATH (the JDK's)") if not shutil.which("javap") else classpath(repo, work)
            row = None
            if cp is not None:
                rc, out, why = run("audit-event-listeners", "audit-event-listeners.log", f"--cp-file={cp}",
                                   f"--tree={','.join(trees)}", *([f"--mc={bv}"] if bv else []))
                row = listener_row(rc, out, repo, trees)
            row = row or (skipped_row(LISTENER_ROW, why) if why else None)
            rows += [row] if row else []
    except Exception as e:
        print(f"[ci-gates] event-listener audit not run: {e}", flush=True)
    return rows


def exempt_rows(rows, pu, repo, modid):
    """Every exemption the fork's .port/<mc>/baseline-exempt.txt grants the baseline's every-entity test, with its
    reason, as a report row: an excused refusal is in the summary, never only in a log. Nothing when there is none
    (a bad file already failed Gate A, which builds the harness from it)."""
    try:
        ex = pu.baseline_exemptions(repo, modid)
    except pu.Fail:
        return
    if ex:
        f = pu.baseline_exempt_file(repo).relative_to(repo).as_posix()
        rows.append(f"| Gate B -- baseline exemptions (`{f}`) | REPORT | " +
                    "; ".join(f"{e}: {r}".replace("|", "/") for e, r in ex)[:600] + " |")


def gate_args_rows(port_ci, pu, repo, rows, record, round_run=False):
    """A Port CI run (--port-ci): the fork's .port/<mc>/gate-gradle-args.txt appended to PORT_GRADLE_ARGS (after what
    it already holds), so every Gradle call of the run -- the author's build, Gate A, Gate B, Gate C, both environments
    -- carries it, and a REPORT row saying so: a run that gated a subset says which in its summary. A bad file fails the
    run before anything is built. Any other run (a round's or fork-port.py's local gates, the full tier) leaves the
    file unread and says so."""
    f = pu.gate_gradle_args_file(repo)
    if f is None:
        return
    rel = f.relative_to(repo).as_posix()
    if not (port_ci or round_run):
        print(f"[ci-gates] {rel}: not applied -- it is for the fork's Port CI runs (--port-ci) and its round gate runs "
              "(--gate-args); this run gates with no extra Gradle arguments", flush=True)
        return
    try:
        extra = pu.gate_gradle_args(repo)
    except pu.Fail as e:
        record(f"Gate run -- extra Gradle arguments (`{rel}`)", False, str(e)[:300])
        return
    if not extra:
        return
    os.environ["PORT_GRADLE_ARGS"] = pu.with_gradle_args(os.environ.get("PORT_GRADLE_ARGS"), extra)
    shown = " ".join(f"`{x}`" for x in extra).replace("|", "/")
    what = "Port CI run" if port_ci else "round gate run (--gate-args, as Port CI)"
    rows.append(f"| Gate run -- extra Gradle arguments (`{rel}`) | REPORT | {shown} on every Gradle call of this "
                f"{what} (the gates ran what these select) |")
    print(f"[ci-gates] {'Port CI' if port_ci else 'gate run'}: every Gradle call carries {' '.join(extra)} ({rel})",
          flush=True)


# The fork's own Gate C (issue #308): .port/<mc>/gate-c.json, else the nearest lower version's (port_gates.fork_gatec,
# validated by the validator the release gate's file uses). On the full environment it runs in place of the built-in
# client phases and is the Gate C row; the minimal environment records FORK_GATEC_FULL_ONLY instead, which
# tools/fork-branches.py (release_gate_record) and tools/round-audit.py (release_gatec) accept only beside a release's
# full summary whose fork's own Gate C row is PASS.
FORK_GATEC_LABEL = "Gate C -- fork's own"
FORK_GATEC_FULL_ONLY = "full only"
GATEC_SETS = ("release", "full")


def gatec_set(choice="auto", environ=None):
    """Which argument set a run passes the fork's Gate C script: `release` (its release_args) on a run that can
    publish a release -- a tag (GITHUB_REF refs/tags/...), or a workflow_dispatch with release = true and no
    dep_override (read from the event the runner wrote, GITHUB_EVENT_PATH) -- else `full`. --gatec-set release|full
    says it outright; a local run (no GITHUB_* variables) is `full`. An unreadable event is `full`: more, never less."""
    if choice in GATEC_SETS:
        return choice
    env = os.environ if environ is None else environ
    if env.get("GITHUB_REF", "").startswith("refs/tags/"):
        return "release"
    if env.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and env.get("GITHUB_EVENT_PATH"):
        try:
            inputs = json.loads(pathlib.Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8")).get("inputs") or {}
        except (OSError, ValueError, AttributeError):
            inputs = {}
        if isinstance(inputs, dict) and str(inputs.get("release")).lower() == "true" and not inputs.get("dep_override"):
            return "release"
    return "full"


def fork_gatec_argv(g, set_, bash="bash"):
    """(argv, which): the script's command line for set_ -- an argv, never a shell string: python3 (this interpreter)
    for a .py, bash for a .sh, then the script and its arguments -- release_args on the release set when the file has
    them, else args -- and which of the two it took."""
    which = "release_args" if set_ == "release" and g.get("release_args") is not None else "args"
    return [sys.executable if g["script"].endswith(".py") else bash, g["script"], *g[which]], which


def fork_gatec_label(g, set_):
    return f"{FORK_GATEC_LABEL} (`{g['script']}`, {set_} set)"


def _stop_group(p):
    """Stop a timed-out script and what it started (a client): its process group on POSIX (it runs in a session of its
    own), the process tree on Windows."""
    try:
        if hasattr(os, "killpg"):
            os.killpg(p.pid, 15)
        else:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        p.wait(timeout=30)
    except Exception:  # noqa: BLE001 -- best effort; the next lines make sure
        try:
            if hasattr(os, "killpg"):
                os.killpg(p.pid, 9)
            p.kill()
            p.wait(timeout=30)
        except Exception:  # noqa: BLE001
            pass


def run_fork_gatec(argv, cwd, env, log, timeout_s):
    """Run the fork's Gate C script ONCE -- it owns its retry policy (a flaky check retried inside it) -- in `cwd`, its
    output in `log` (a file, never a pipe a client it started could hold open), under `timeout_s` seconds. -> (exit
    code, or None when it ran out of time and was stopped; seconds)."""
    import time
    t0 = time.monotonic()
    with open(log, "w", encoding="utf-8") as out:
        p = subprocess.Popen([str(x) for x in argv], cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, start_new_session=hasattr(os, "killpg"))
        try:
            rc = p.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            _stop_group(p)
            rc = None
    return rc, time.monotonic() - t0


def fork_gatec_row(g, set_, which, rc, secs, log_text, gatec_arg, timeout_s):
    """(label, passed, detail) of the fork's Gate C run: the row names the script, the set and the arguments, says it is
    the fork's declared gate of record run whatever --gatec says, and on a failure quotes the last output lines."""
    took = f"{secs:.0f} s" if secs < 120 else f"{secs / 60:.1f} min"
    cmd = " ".join([g["script"], *g[which]])
    how = f"`{cmd}` ({which}" + (", the file has no release_args" if set_ == "release" and which == "args" else "") + ")"
    decl = (f"declared in `{g['file']}`, the fork's gate of record: run in place of the built-in client phases "
            f"(--gatec `{gatec_arg or 'none'}` does not skip it)")
    tail = [ln.strip() for ln in log_text.splitlines() if ln.strip()][-6:]
    last = "; last output: " + " / ".join(tail)[-500:] if tail else "; no output"
    flaky = g.get("release_flaky_exit")
    if rc == 0:
        detail = f"{how} exited 0 in {took}; {decl}"
    elif rc is not None and rc == flaky and set_ == "release":
        detail = (f"WARNING FLAKY: {how} exited {rc} after {took}, its release_flaky_exit: every check passed, at least "
                  f"one only on its retry; counted as a pass on the release set only{last}; {decl}")
        return fork_gatec_label(g, set_), True, detail.replace("|", "/")[:1200]
    elif rc is not None and rc == flaky:
        detail = (f"{how} exited {rc} after {took}, its release_flaky_exit (a check passed only on its retry): a pass on "
                  f"the release set only, a failure on the {set_} set{last}; {decl}")
    elif rc is None:
        detail = f"{how} did not finish in {timeout_s / 60:g} min (timeout_minutes) and was stopped{last}; {decl}"
    else:
        detail = f"{how} exited {rc} after {took}{last}; {decl}"
    return fork_gatec_label(g, set_), rc == 0, detail.replace("|", "/")[:1200]


def fork_gatec_full_only_row(g):
    """The minimal environment's row: the fork's Gate C does not run there; the full environment's summary holds it."""
    return (f"| {FORK_GATEC_LABEL} (`{g['script']}`) | {FORK_GATEC_FULL_ONLY} | declared in `{g['file']}`: it runs on "
            "the full environment only, whose summary holds its verdict |")


FORK_GATEC_OWN_JOB = "own job"


def fork_gatec_own_job_row(g):
    """The full gates leg's row when Port CI runs the fork's Gate C in its own job (--fork-gatec-elsewhere): that
    job's summary (the release's gates-gate-c.md) holds its verdict."""
    return (f"| {FORK_GATEC_LABEL} (`{g['script']}`) | {FORK_GATEC_OWN_JOB} | declared in `{g['file']}`: it runs in Port "
            "CI's gate-c job, in parallel with these gates, whose summary (gates-gate-c.md) holds its verdict |")


def fork_gatec_step(fork, a, ok, pu, repo, work, rows, record, timeout_s=None):
    """The fork's own Gate C in a gate run (after Gate B): nothing without a gate-c.json (fork None); on the full
    environment its script, run once with PORT_GATE_MC / PORT_GATE_MODID / PORT_GATE_SET / PORT_GATE_REPO, recorded as
    the Gate C row (`not run` after an earlier failure); on the minimal one the FORK_GATEC_FULL_ONLY row; nothing with
    --no-fork-gatec. a: the parsed arguments (env, gatec, gatec_set, no_fork_gatec, modid). timeout_s: the file's
    timeout_minutes unless a test gives seconds."""
    if fork is None:
        return
    if a.no_fork_gatec:
        print(f"[ci-gates] Gate C: the fork's own ({fork['file']}) not run (--no-fork-gatec)", flush=True)
        return
    if a.env != "full":
        rows.append(fork_gatec_full_only_row(fork))
        print(f"[ci-gates] Gate C: the fork's own ({fork['file']}) runs on the full environment only", flush=True)
        return
    set_ = gatec_set(a.gatec_set)
    if not ok:
        rows.append(f"| {fork_gatec_label(fork, set_)} | not run | an earlier gate failed |")
        return
    argv, which = fork_gatec_argv(fork, set_, pu.BASH)
    root = pu.port_root(repo)
    out = pathlib.Path(work) / "gate-c-out"        # the script's own evidence (logs, frames): Port CI uploads this folder
    out.mkdir(parents=True, exist_ok=True)
    genv = dict(os.environ, PORT_GATE_MC=pu.port_mc(repo) or "", PORT_GATE_MODID=a.modid, PORT_GATE_SET=set_,
                PORT_GATE_REPO=str(root), PORT_GATE_OUT=str(out))
    limit = timeout_s if timeout_s is not None else fork["timeout_minutes"] * 60
    log = pathlib.Path(work) / "gate-c-fork.log"
    print(f"[ci-gates] Gate C: the fork's own ({fork['file']}, {set_} set): {' '.join(argv[1:])} "
          f"(timeout {limit / 60:g} min)", flush=True)
    rc, secs = run_fork_gatec(argv, root, genv, log, limit)
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    if rc != 0:                                    # #359: in a collapsed group of the job's log, not only an artifact
        print(console_group(f"Gate C diagnosis: the fork's own script ({fork['script']}) exited "
                            f"{'on its timeout' if rc is None else rc}: its output", text[-6000:].splitlines()), flush=True)
    row = fork_gatec_row(fork, set_, which, rc, secs, text, a.gatec, limit)
    if row[1] and rc != 0:                         # a flaky release pass: say so where the run's annotations show
        print(f"::warning::{row[0]}: {row[2][:300]}", flush=True)
    record(*row)


def harness_base_of(bprops):
    """The gate harness's base for a version branch's branch.properties (PORT_BRANCH_BASE): `harness_base`, else
    base_minecraft_version, else 1.21.1 (#262)."""
    return bprops.get("harness_base") or bprops.get("base_minecraft_version") or "1.21.1"


def multimod_check():
    """--repo <mod folder> of a repository that ships several mods (issue #274): the version branch, its library mark,
    its gate arguments and shipped-jar names are read from the git root's .port/<mc>/; Gradle runs the root's gradlew in
    the mod's folder; the author's unlisted mixins are read from the folder at the base ref. A single-mod checkout reads
    its own root, as always."""
    ok = True
    pu = _load("port_gates_mm", "port_gates.py")
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d).resolve()
        g = lambda *a: subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
                                      capture_output=True, text=True, encoding="utf-8")
        g("init", "-q", "-b", "work"); g("config", "core.autocrlf", "false")   # never the parent branch: macOS git names it main
        m = r / "alpha"
        (m / "src/main/java/com/example/mod/mixin").mkdir(parents=True)
        (m / "src/main/resources").mkdir(parents=True)
        (m / "gradle.properties").write_text("mod_id=examplemod\nminecraft_version=1.21.4\n", encoding="utf-8")
        (m / "src/main/resources/examplemod.mixins.json").write_text(
            '{"package": "com.example.mod.mixin", "mixins": ["Listed"]}', encoding="utf-8")
        for c in ("Listed", "Parked"):
            (m / f"src/main/java/com/example/mod/mixin/{c}.java").write_text(f"@Mixin(X.class) class {c} {{}}\n", encoding="utf-8")
        (r / ".port/1.21.4").mkdir(parents=True)
        (r / ".port/1.21.4/branch.properties").write_text("parent=main\nlibrary=true\n", encoding="utf-8")
        (r / ".port/1.21.4/gate-gradle-args.txt").write_text("-Pshard=ci\n", encoding="utf-8")
        (r / "gradlew").write_text('#!/usr/bin/env bash\npwd > "$(dirname "$0")/ran-in.txt"\n', encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "fixture")
        rp = lambda x: pathlib.Path(x).resolve() if x else x     # macOS: /var -> /private/var, compared resolved
        checks = [("the git root", rp(port_root(m)) == r and rp(port_root(r)) == r, (port_root(m), port_root(r))),
                  ("the version", branch_version(m) == "1.21.4" and is_library(m, "1.21.4"), branch_version(m)),
                  ("the shipped-jar file", rp(shipped_jar_file(m, "1.21.4")) == r / ".port/1.21.4/shipped-jar.txt",
                   shipped_jar_file(m, "1.21.4")),
                  ("the gate arguments", pu.gate_gradle_args(m, "1.21.4") == ["-Pshard=ci"], pu.gate_gradle_args(m, "1.21.4")),
                  ("no wiring ref", wiring_ref(m, "1.21.4", None) is None, wiring_ref(m, "1.21.4", None)),
                  ("the unlisted mixins", pu.author_unlisted_mixins(m, "HEAD") == ["Parked"], pu.author_unlisted_mixins(m, "HEAD"))]
        pu.gradle(m, ["build"], r / "g.log", timeout=60)
        ran = (r / "ran-in.txt").read_text(encoding="utf-8").strip() if (r / "ran-in.txt").is_file() else ""
        # Git Bash's pwd prints /c/Users/... for C:/Users/...: read back as a Windows path before comparing
        win = lambda x: re.sub(r"^/([A-Za-z])/", lambda m_: m_.group(1) + ":/", x) if os.name == "nt" else x
        checks.append(("gradle ran in the folder", bool(ran) and pathlib.Path(win(ran)).resolve() == m, ran))
        for what, good, got in checks:
            if not good:
                ok = False
                print(f"ci-gates self-check FAIL [multi-mod --repo <folder>]: {what}: {got!r}")
    return ok


FORK_GATEC_SH = """#!/usr/bin/env bash
printf '%s\\n' "$PORT_GATE_MC $PORT_GATE_MODID $PORT_GATE_SET" > "$PORT_GATE_REPO/ran-env.txt"
printf 'evidence\\n' > "$PORT_GATE_OUT/evidence.txt"
printf '%s\\n' "$*" > "$PORT_GATE_REPO/ran-args.txt"
pwd > "$PORT_GATE_REPO/ran-in.txt"
echo "rig film one: ok"
if [ "$1" = fail ]; then echo "rig film two: failed twice, FLAKY counts as a failure"; exit 1; fi
if [ "$1" = flaky ]; then echo "rig film two: failed, then passed on its retry"; exit 3; fi
if [ "$1" = sleep ]; then sleep 60 & echo $! > "$PORT_GATE_REPO/child.pid"; wait; fi
exit 0
"""


def pinned_gradle_check():
    """One mod in a folder of a repository that keeps NO Gradle wrapper (no gradlew anywhere: the folder pins its Gradle
    in gradle-version.txt), on a single-version fork and on a version branch: every gate's Gradle call
    (port_gates.gradle) runs the pinned Gradle -- here a stand-in, PORT_GRADLE -- in the mod's folder, and the version
    branch's records are still read at the git root. A Gradle of another version stops the run, saying which."""
    ok = True
    pu = _load("port_gates_pin", "port_gates.py")
    gl = _load("gate_loop_pin", "gate-loop.py")
    saved = {k: os.environ.get(k) for k in ("PORT_GRADLE", "PORT_STUB_VERSION")}
    try:
        for kind in ("single-version", "version branch"):
            with tempfile.TemporaryDirectory() as d:
                r = pathlib.Path(d).resolve() / "repo"
                m = r / "mod"
                (m / "src/main/java").mkdir(parents=True)
                g = lambda *a: subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                               *a], capture_output=True, text=True, encoding="utf-8")
                g("init", "-q", "-b", "work"); g("config", "core.autocrlf", "false")
                (m / "gradle.properties").write_text("mod_id=examplemod\nminecraft_version=1.21.8\n", encoding="utf-8")
                (m / "settings.gradle").write_text("rootProject.name = 'examplemod'\n", encoding="utf-8")
                (m / "gradle-version.txt").write_text("9.9.1\n", encoding="utf-8")
                if kind == "version branch":
                    (r / ".port/1.21.8").mkdir(parents=True)
                    (r / ".port/1.21.8/branch.properties").write_text("parent=main\n", encoding="utf-8")
                    (r / ".port/1.21.8/gate-gradle-args.txt").write_text("-Pshard=ci\n", encoding="utf-8")
                g("add", "-A"); g("commit", "-qm", "fixture")
                stub = gl.write_gradle_stub(pathlib.Path(d).resolve() / "gradle")
                os.environ["PORT_GRADLE"], os.environ["PORT_STUB_VERSION"] = str(stub), "9.9.1"
                pu._GRADLE_SEEN.clear()
                pu.gradle(m, ["build"], pathlib.Path(d) / "g.log", timeout=60)
                ran_f = stub.parent / "ran-in.txt"
                ran = ran_f.read_text(encoding="utf-8").splitlines() if ran_f.is_file() else []
                win = lambda x: re.sub(r"^/([A-Za-z])/", lambda m_: m_.group(1) + ":/", x) if os.name == "nt" else x
                checks = [("the pinned Gradle ran in the mod's folder", len(ran) == 2
                           and pathlib.Path(win(ran[0])).resolve() == m and ran[1].split()[-2:] == ["build", "-Dorg.gradle.jvmargs=-Xmx6g"], ran)]
                if kind == "version branch":
                    checks += [("the version from the root's .port/", branch_version(m) == "1.21.8", branch_version(m)),
                               ("the gate arguments from the root's .port/", pu.gate_gradle_args(m, "1.21.8") == ["-Pshard=ci"],
                                pu.gate_gradle_args(m, "1.21.8"))]
                pu._GRADLE_SEEN.clear(); os.environ["PORT_STUB_VERSION"] = "8.14"
                try:
                    pu.gradle(m, ["build"], pathlib.Path(d) / "g2.log", timeout=60)
                    checks.append(("another Gradle version: refused", False, "ran"))
                except SystemExit as e:
                    checks.append(("another Gradle version: refused, naming both", "9.9.1" in str(e) and "8.14" in str(e), str(e)))
                for what, good, got in checks:
                    if not good:
                        ok = False
                        print(f"ci-gates self-check FAIL [pinned Gradle, {kind}]: {what}: {got!r}")
    finally:
        pu._GRADLE_SEEN.clear()
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return ok


def fork_gatec_check():
    """The fork's own Gate C (issue #308) on fixture forks of both kinds: the file read for the version gated, else the
    nearest lower one's (never a higher one's); a passing script is a PASS Gate C row, a failing one a FAIL row (its
    last output quoted) and a red run; release_args on the release set (else args), the set chosen from the run's
    event; the minimal environment and --no-fork-gatec never run it; an earlier failure leaves it `not run`; the timeout
    stops it and what it started; every bad file refused, by name; no file, nothing."""
    import time
    pu = _load("port_gates_fg", "port_gates.py")
    ok, why = True, []

    def want(name, good, got=None):
        nonlocal ok
        if not good:
            ok = False
            why.append(f"{name}: {got!r}")

    def fails(fn, needle):
        try:
            fn()
            return f"accepted: {fn()!r}"
        except pu.Fail as e:
            return None if needle in str(e) else str(e)

    def args(env="full", gatec="none", gatec_set="auto", no_fork_gatec=False):
        return types.SimpleNamespace(env=env, gatec=gatec, gatec_set=gatec_set, no_fork_gatec=no_fork_gatec,
                                     modid="examplemod")
    saved = {k: os.environ.pop(k, None) for k in ("PORT_BRANCH_MC", "GITHUB_REF", "GITHUB_EVENT_NAME", "GITHUB_EVENT_PATH")}
    # not TemporaryDirectory: on Windows the timeout case's `sleep` (an MSYS process taskkill /T does not reach) still
    # holds gate-c-fork.log when the block ends, and its cleanup then raises WinError 32; removed at the end, tolerantly
    tmp_root = tempfile.mkdtemp(prefix="fork-gatec-")
    try:
        if True:
            d = pathlib.Path(tmp_root).resolve()
            sv = d / "sv"                                  # a single-version fork (P2: the single-version route)
            (sv / "tools/gate").mkdir(parents=True)
            (sv / "gradle.properties").write_text("mod_id=examplemod\nminecraft_version=1.21.4\n", encoding="utf-8")
            with open(sv / "tools/gate/rig.sh", "w", encoding="utf-8", newline="\n") as f_:
                f_.write(FORK_GATEC_SH)
            (sv / "tools/gate/rig.py").write_text("import os, sys\nopen(os.path.join(os.environ['PORT_GATE_REPO'], "
                                                  "'ran-py.txt'), 'w', encoding='utf-8').write(' '.join(sys.argv[1:]))\n",
                                                  encoding="utf-8")
            work = d / "work"
            work.mkdir()

            def put(v, cfg):
                (sv / ".port" / v).mkdir(parents=True, exist_ok=True)
                (sv / ".port" / v / "gate-c.json").write_text(cfg if isinstance(cfg, str) else json.dumps(cfg),
                                                              encoding="utf-8")

            def step(a_, ok_=True, timeout_s=None):
                rows, rec = [], []
                for f in ("ran-env.txt", "ran-args.txt", "ran-in.txt", "ran-py.txt", "child.pid"):
                    (sv / f).unlink(missing_ok=True)

                def record(name, passed, detail):
                    rec.append(passed)
                    rows.append(f"| {name} | {'PASS' if passed else 'FAIL'} | {detail} |")
                fork_gatec_step(pu.fork_gatec(sv), a_, ok_, pu, sv, work, rows, record, timeout_s)
                return rows, rec
            read = lambda f: (sv / f).read_text(encoding="utf-8").strip() if (sv / f).is_file() else None
            # no file: nothing, on either environment
            want("no file: None", pu.fork_gatec(sv) is None and pu.fork_gatec_file(sv) is None, pu.fork_gatec(sv))
            want("no file: no row, no run", step(args()) == ([], []) and step(args("minimal")) == ([], []), step(args()))
            # a passing script: the Gate C row, PASS, run in the checkout with the env, the full set's args
            put("1.21.4", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["all", "--films=8"],
                           "release_args": ["smoke"], "timeout_minutes": 60})
            rows, rec = step(args())
            want("pass: one PASS row", rec == [True] and len(rows) == 1 and rows[0].startswith(
                "| Gate C -- fork's own (`tools/gate/rig.sh`, full set) | PASS | `tools/gate/rig.sh all --films=8` (args) "
                "exited 0 in "), rows)
            want("pass: the row says it is the gate of record --gatec does not skip", "the fork's gate of record" in rows[0]
                 and "--gatec `none` does not skip it" in rows[0] and "`.port/1.21.4/gate-c.json`" in rows[0], rows)
            want("pass: the env", read("ran-env.txt") == "1.21.4 examplemod full", read("ran-env.txt"))
            want("pass: the args, an argv", read("ran-args.txt") == "all --films=8", read("ran-args.txt"))
            ev = work / "gate-c-out" / "evidence.txt"
            want("pass: PORT_GATE_OUT, the folder Port CI uploads, holds the script's own evidence (#318)",
                 ev.is_file() and ev.read_text(encoding="utf-8").strip() == "evidence", ev)
            ran = read("ran-in.txt") or ""
            win = lambda x: re.sub(r"^/([A-Za-z])/", lambda m_: m_.group(1) + ":/", x) if os.name == "nt" else x
            want("pass: run in the checkout", bool(ran) and pathlib.Path(win(ran)).resolve() == sv, ran)
            want("pass: its log kept", "rig film one: ok" in (work / "gate-c-fork.log").read_text(encoding="utf-8"), "")
            # the release set: release_args; with none in the file, args
            rows, rec = step(args(gatec_set="release"))
            want("release: release_args", read("ran-args.txt") == "smoke" and read("ran-env.txt") == "1.21.4 examplemod release"
                 and "(`tools/gate/rig.sh`, release set) | PASS | `tools/gate/rig.sh smoke` (release_args)" in rows[0], rows)
            put("1.21.4", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["all"]})
            rows, rec = step(args(gatec_set="release"))
            want("release, no release_args: args", read("ran-args.txt") == "all" and rec == [True]
                 and "(args, the file has no release_args)" in rows[0], rows)
            # which set: the run's event
            ev = d / "event.json"
            for name, env, set_ in (
                    ("a local run", {}, "full"),
                    ("a tag push", {"GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/tags/examplemod-1.0-mc1.21.4"}, "release"),
                    ("a branch push", {"GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/heads/neoforge-1.21.4"}, "full"),
                    ("a pull request", {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/3/merge"}, "full"),
                    ("release = true", {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/x",
                                        "GITHUB_EVENT_PATH": str(ev), "_ev": {"inputs": {"release": "true"}}}, "release"),
                    ("release = true (a boolean)", {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_EVENT_PATH": str(ev),
                                                    "_ev": {"inputs": {"release": True}}}, "release"),
                    ("release = false", {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_EVENT_PATH": str(ev),
                                         "_ev": {"inputs": {"release": "false"}}}, "full"),
                    ("a dep_override run (never releases)", {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_EVENT_PATH": str(ev),
                                                             "_ev": {"inputs": {"release": "true", "dep_override": "o/l@t/l.jar=g:a:1"}}}, "full"),
                    ("an unreadable event", {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_EVENT_PATH": str(d / "none.json")}, "full")):
                if "_ev" in env:
                    ev.write_text(json.dumps(env.pop("_ev")), encoding="utf-8")
                want(f"set: {name}", gatec_set("auto", env) == set_, gatec_set("auto", env))
            want("set: said outright", gatec_set("full", {"GITHUB_REF": "refs/tags/x"}) == "full"
                 and gatec_set("release", {}) == "release", "")
            # a failing script: FAIL, the last lines quoted, a red run
            put("1.21.4", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["fail"]})
            import contextlib as _cl, io as _io
            buf_ = _io.StringIO()
            with _cl.redirect_stdout(buf_):
                rows, rec = step(args())
            con = buf_.getvalue()
            want("fail (#359): the script's output in a collapsed group of the job's console log",
                 "::group::Gate C diagnosis: the fork's own script (tools/gate/rig.sh) exited 1: its output\n" in con
                 and "rig film two: failed twice" in con.split("::group::Gate C diagnosis", 1)[-1].split("::endgroup::")[0]
                 and con.rstrip().endswith("::endgroup::"), con[-600:])
            want("fail: a FAIL row with the last lines", rec == [False] and "| FAIL | `tools/gate/rig.sh fail` (args) exited 1"
                 in rows[0] and "last output: rig film one: ok / rig film two: failed twice, FLAKY counts as a failure"
                 in rows[0], rows)
            # release_flaky_exit: a PASS with a warning on the release set, a FAIL on the full set; another code fails
            put("1.21.4", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["flaky"], "release_flaky_exit": 3})
            rows, rec = step(args(gatec_set="release"))
            want("flaky, release: PASS, the warning first", rec == [True] and "| PASS | WARNING FLAKY: `tools/gate/rig.sh "
                 "flaky` (args, the file has no release_args) exited 3 after " in rows[0] and "counted as a pass on the "
                 "release set only; last output: rig film one: ok / rig film two: failed, then passed on its retry" in rows[0],
                 rows)
            rows, rec = step(args())
            want("flaky, full: FAIL", rec == [False] and "| FAIL | `tools/gate/rig.sh flaky` (args) exited 3 after " in rows[0]
                 and "a pass on the release set only, a failure on the full set" in rows[0], rows)
            put("1.21.4", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["flaky"]})
            rows, rec = step(args(gatec_set="release"))
            want("flaky, release, no release_flaky_exit: FAIL", rec == [False] and "| FAIL |" in rows[0]
                 and "WARNING" not in rows[0], rows)
            put("1.21.4", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["fail"], "release_flaky_exit": 3})
            rows, rec = step(args(gatec_set="release"))
            want("release_flaky_exit: another failing code is still a FAIL", rec == [False] and "exited 1" in rows[0]
                 and "WARNING" not in rows[0], rows)
            # an earlier gate failed: not run
            rows, rec = step(args(), ok_=False)
            want("earlier failure: not run", rec == [] and read("ran-args.txt") is None and rows == [
                "| Gate C -- fork's own (`tools/gate/rig.sh`, full set) | not run | an earlier gate failed |"], rows)
            # the minimal environment: never run, the `full only` row
            rows, rec = step(args("minimal"))
            want("minimal: not run, `full only`", rec == [] and read("ran-args.txt") is None and rows == [
                "| Gate C -- fork's own (`tools/gate/rig.sh`) | full only | declared in `.port/1.21.4/gate-c.json`: it runs "
                "on the full environment only, whose summary holds its verdict |"], rows)
            want("--no-fork-gatec: nothing", step(args(no_fork_gatec=True)) == ([], []) and read("ran-args.txt") is None, "")
            row_ = fork_gatec_own_job_row({"script": "tools/gate/rig.sh", "file": ".port/1.21.4/gate-c.json"})
            want("--fork-gatec-elsewhere: an `own job` row naming the gate-c job's summary",
                 f"| {FORK_GATEC_OWN_JOB} |" in row_ and "gates-gate-c.md" in row_ and row_.startswith(f"| {FORK_GATEC_LABEL} ("),
                 row_)
            # a .py script runs with this interpreter
            put("1.21.4", {"schema": 1, "script": "tools/gate/rig.py", "args": ["a=1", "b"]})
            rows, rec = step(args())
            want(".py: python", rec == [True] and read("ran-py.txt") == "a=1 b", (rows, read("ran-py.txt")))
            # the timeout stops the script and the process it started
            put("1.21.4", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["sleep"], "timeout_minutes": 1})
            t0 = time.monotonic()
            rows, rec = step(args(), timeout_s=2)
            took = time.monotonic() - t0
            want("timeout: stopped, FAIL", rec == [False] and took < 45 and "did not finish in" in rows[0]
                 and "was stopped; last output: rig film one: ok" in rows[0], (took, rows))
            pid = read("child.pid")
            if pid and hasattr(os, "killpg"):
                alive = True
                for _ in range(50):
                    try:
                        os.kill(int(pid), 0)
                    except OSError:
                        alive = False
                        break
                    time.sleep(0.1)
                want("timeout: the process it started is stopped too", not alive, pid)
            # nearest-lower inheritance: a version with no file of its own takes the nearest LOWER version's
            (sv / ".port/1.21.4/gate-c.json").unlink()
            put("1.21.1", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["low"]})
            put("1.21.3", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["nearer"]})
            put("1.21.5", {"schema": 1, "script": "tools/gate/rig.sh", "args": ["higher"]})
            g = pu.fork_gatec(sv)
            want("inherit: the nearest lower", g and g["file"] == ".port/1.21.3/gate-c.json" and g["args"] == ["nearer"], g)
            rows, rec = step(args())
            want("inherit: run, the row names the file", read("ran-args.txt") == "nearer" and "`.port/1.21.3/gate-c.json`"
                 in rows[0], rows)
            want("inherit: never a higher version's", (pu.fork_gatec(sv, "1.21.2") or {}).get("args") == ["low"]
                 and pu.fork_gatec(sv, "1.20.1") is None, pu.fork_gatec(sv, "1.20.1"))
            # a version branch: .port/<PORT_BRANCH_MC>/ (gradle.properties names the base)
            os.environ["PORT_BRANCH_MC"] = "1.21.5"
            try:
                rows, rec = step(args())
                want("version branch: its own version's file and PORT_GATE_MC", read("ran-args.txt") == "higher"
                     and read("ran-env.txt") == "1.21.5 examplemod full", (read("ran-args.txt"), read("ran-env.txt")))
            finally:
                del os.environ["PORT_BRANCH_MC"]
            # every bad file refused, naming the file, never a fallback
            good = {"schema": 1, "script": "tools/gate/rig.sh", "args": ["x"]}
            (sv / "tools/gate/notes.txt").write_text("x\n", encoding="utf-8")
            (sv / "tools/gate/dir.sh").mkdir()
            for case, cfg, says in (
                    ("not JSON", "{schema: 1", "not JSON"), ("not an object", "[]", "not a JSON object"),
                    ("unknown key", dict(good, shell="x"), "unknown key(s) shell"),
                    ("no schema", {"script": "tools/gate/rig.sh"}, "schema must be 1"),
                    ("schema 2", dict(good, schema=2), "schema must be 1"),
                    ("schema true", dict(good, schema=True), "schema must be 1"),
                    ("no script", {"schema": 1}, "script must be a .py or .sh"),
                    ("script .txt", dict(good, script="tools/gate/notes.txt"), "script must be a .py or .sh"),
                    ("script outside (..)", dict(good, script="../rig.sh"), "inside the repository"),
                    ("script ../ inside", dict(good, script="tools/../tools/gate/rig.sh"), "inside the repository"),
                    ("script absolute", dict(good, script="/tmp/rig.sh"), "inside the repository"),
                    ("script ./", dict(good, script="./tools/gate/rig.sh"), "inside the repository"),
                    ("script with a space", dict(good, script="tools/gate/my rig.sh"), "inside the repository"),
                    ("script an option", dict(good, script="-c.sh"), "starting with '-'"),
                    ("script missing", dict(good, script="tools/gate/none.sh"), "no such file"),
                    ("script a folder", dict(good, script="tools/gate/dir.sh"), "no such file"),
                    ("args a string", dict(good, args="all"), "args must be a list"),
                    ("args too many", dict(good, args=["x"] * 33), "args must be a list"),
                    ("arg a number", dict(good, args=[150]), "each of args"),
                    ("arg empty", dict(good, args=[""]), "each of args"),
                    ("arg a space", dict(good, args=["a b"]), "each of args"),
                    ("arg a $", dict(good, args=["$HOME"]), "each of args"),
                    ("arg an expression", dict(good, args=["${{ github.token }}"]), "each of args"),
                    ("arg a quote", dict(good, args=["a'b"]), "each of args"),
                    ("arg a semicolon", dict(good, args=["a;b"]), "each of args"),
                    ("arg a newline", dict(good, args=["a\nb"]), "each of args"),
                    ("arg too long", dict(good, args=["a" * 201]), "each of args"),
                    ("release_args a string", dict(good, release_args="smoke"), "release_args must be a list"),
                    ("release_arg a $", dict(good, release_args=["$X"]), "each of release_args"),
                    ("flaky exit 0", dict(good, release_flaky_exit=0), "release_flaky_exit must be an exit code"),
                    ("flaky exit 1", dict(good, release_flaky_exit=1), "release_flaky_exit must be an exit code"),
                    ("flaky exit 2", dict(good, release_flaky_exit=2), "release_flaky_exit must be an exit code"),
                    ("flaky exit 126", dict(good, release_flaky_exit=126), "release_flaky_exit must be an exit code"),
                    ("flaky exit a string", dict(good, release_flaky_exit="3"), "release_flaky_exit must be an exit code"),
                    ("flaky exit true", dict(good, release_flaky_exit=True), "release_flaky_exit must be an exit code"),
                    ("timeout 0", dict(good, timeout_minutes=0), "timeout_minutes must be"),
                    ("timeout over the cap", dict(good, timeout_minutes=361), "timeout_minutes must be"),
                    ("timeout a string", dict(good, timeout_minutes="60"), "timeout_minutes must be"),
                    ("timeout a float", dict(good, timeout_minutes=1.5), "timeout_minutes must be"),
                    ("timeout true", dict(good, timeout_minutes=True), "timeout_minutes must be")):
                put("1.21.3", cfg)
                bad = fails(lambda: pu.fork_gatec(sv), says)
                bad = bad or fails(lambda: pu.fork_gatec(sv), ".port/1.21.3/gate-c.json: ")
                want(f"refused: {case}", bad is None, bad)
            put("1.21.3", dict(good, timeout_minutes=360))
            want("release_flaky_exit: read, None when absent", pu.fork_gatec(sv)["release_flaky_exit"] is None and
                 pu.gate_script(json.dumps(dict(good, release_flaky_exit=125)), "x", sv, ("args", "release_args"),
                                codes=("release_flaky_exit",))["release_flaky_exit"] == 125, pu.fork_gatec(sv))
            want("release_flaky_exit: the release gate file refuses it (gate-c.json only)",
                 fails(lambda: pu.gate_script(json.dumps(dict(good, release_flaky_exit=3)), "x", sv), "unknown key") is None, "")
            want("the cap is allowed, the default is 60", pu.fork_gatec(sv)["timeout_minutes"] == 360 and
                 pu.gate_script(json.dumps(good), "x", sv)["timeout_minutes"] == 60, pu.fork_gatec(sv))
    finally:
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v
        shutil.rmtree(tmp_root, ignore_errors=True)      # a file a lingering Windows process holds stays behind, harmless
    for w in why:
        print(f"ci-gates self-check FAIL [fork's own Gate C]: {w}")
    return ok


DL_GRADLEW = """#!/usr/bin/env bash
d="$(cd "$(dirname "$0")" && pwd)"
printf '%s\\n' "$*" >> "$d/calls.txt"
n=$(wc -l < "$d/calls.txt")
case "$(cat "$d/mode.txt")" in
  download) [ "$n" -ge 2 ] && { echo "BUILD SUCCESSFUL"; exit 0; } ;;
  download-thrice) [ "$n" -ge 4 ] && { echo "BUILD SUCCESSFUL"; exit 0; }
    printf "* What went wrong:\\nCould not resolve all files for configuration ':compileClasspath'.\\n> Could not GET 'https://maven.example.invalid/a$n.pom'. Received status code 502\\n\\n* Try:\\n"; exit 1 ;;
  download-always) ;;
  compile) printf "* What went wrong:\\nExecution failed for task ':compileJava'.\\n> Compilation failed; see the compiler output.\\n\\n* Try:\\n"; exit 1 ;;
  ok) echo "BUILD SUCCESSFUL"; exit 0 ;;
esac
printf "* What went wrong:\\nPlugin [id: 'net.neoforged.gradle.userdev', version: '7.1.39'] was not found in any of the following sources:\\n- Plugin Repositories (could not resolve plugin artifact 'x:y:7.1.39')\\n\\n* Try:\\n"
exit 1
"""


def download_retry_check():
    """A Gradle run that failed on a download only is run again, up to three times with a doubling pause, with
    --refresh-dependencies on the retries alone; a compile failure, a mixed failure and a pass are never retried; a
    download failure on every retry stays a failure. Driven
    on a single-version fixture checkout (one project, its own gradlew)."""
    ok, why = True, []
    pu = _load("port_gates_dl", "port_gates.py")
    plugin = ("* What went wrong:\nPlugin [id: 'net.neoforged.gradle.userdev', version: '7.1.39'] was not found in any "
              "of the following sources:\n\n- Plugin Repositories (could not resolve plugin artifact 'a:b:7.1.39')\n\n* Try:\n")
    cases = [("plugin not found", plugin, True),
             ("artifact GET 502", "* What went wrong:\nCould not resolve all files for configuration ':compileClasspath'.\n"
                                  "> Could not GET 'https://maven.example.invalid/a.pom'. Received status code 502\n", True),
             ("429", "* What went wrong:\nCould not resolve com.example:lib:1.0.\n> Received status code 429 from server\n", True),
             ("read timed out", "* What went wrong:\nCould not resolve all dependencies for configuration ':x'.\n"
                                "> Read timed out\n", True),
             ("compile error", "* What went wrong:\nExecution failed for task ':compileJava'.\n> Compilation failed\n", False),
             ("failing test", "* What went wrong:\nExecution failed for task ':test'.\n> There were failing tests.\n", False),
             ("download and a compile error", plugin + "\n* What went wrong:\nExecution failed for task ':compileJava'.\n"
                                              "> Compilation failed\n", False),
             ("no section", "BUILD SUCCESSFUL in 3s\n", False),
             ("a test that prints a download error", "Could not GET 'https://x.invalid/'\n* What went wrong:\n"
                                                    "Execution failed for task ':test'.\n> There were failing tests.\n", False)]
    for name, text, want in cases:
        if download_failure(text) != want:
            ok = False
            why.append(f"classifier, {name}: {not want}")
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d).resolve()
        (r / ".git").mkdir()
        (r / "gradle.properties").write_text("mod_id=examplemod\nminecraft_version=1.21.1\n", encoding="utf-8")
        (r / "gradlew").write_text(DL_GRADLEW, encoding="utf-8")
        # #425: a repository that refuses for minutes: up to three retries, the pause doubling (60, 120, 240 s)
        # a retry that fails on the same download as the retry before it ends the retries (a dependency that does not
        # exist); a different download failure each time keeps going; PORT_DOWNLOAD_RETRIES=0 retries nothing
        for mode, rc, retried, calls, pauses, n_ in (
                ("download", 0, True, 2, [10], 3), ("download-thrice", 0, True, 4, [10, 20, 40], 3),
                ("download-always", 1, True, 3, [10, 20], 3), ("download-always", 1, True, 2, [10], 1),
                ("download-always", 1, False, 1, [], 0), ("compile", 1, False, 1, [], 3), ("ok", 0, False, 1, [], 3)):
            (r / "mode.txt").write_text(mode + "\n", encoding="utf-8")
            (r / "calls.txt").write_text("", encoding="utf-8")
            slept = []
            old_env = os.environ.get("PORT_DOWNLOAD_RETRIES")
            os.environ["PORT_DOWNLOAD_RETRIES"] = str(n_)        # the variable's route, as a runner sets it
            try:
                res, did = gradle_download_retry(pu, r, ["build"], r / "g.log", wait=10, sleep=slept.append, timeout=60)
            finally:
                if old_env is None:
                    os.environ.pop("PORT_DOWNLOAD_RETRIES", None)
                else:
                    os.environ["PORT_DOWNLOAD_RETRIES"] = old_env
            got = [l for l in (r / "calls.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
            refresh = ["--refresh-dependencies" in l for l in got]
            good = (res.returncode == rc and did == retried and len(got) == calls and slept == pauses
                    and refresh == [False] + [True] * (calls - 1))
            if retried:
                good &= (r / "g.log.first-attempt").is_file()
                (r / "g.log.first-attempt").unlink(missing_ok=True)
            if not good:
                ok = False
                why.append(f"fixture, {mode} (retries {n_}): rc={res.returncode} retried={did} calls={got} pauses={slept}")
    with tempfile.TemporaryDirectory() as d:
        # the mirror: -I on every gate Gradle call, and installed for runs ci-gates does not start; PORT_CENTRAL_MIRROR=off
        # drops both. The retry keeps the mirror: it goes through the same pu.gradle.
        r = pathlib.Path(d).resolve()
        (r / "gradlew").write_text(DL_GRADLEW, encoding="utf-8")
        (r / "mode.txt").write_text("download\n", encoding="utf-8")
        for env, want in ((dict(os.environ, PORT_CENTRAL_MIRROR=""), True), (dict(os.environ, PORT_CENTRAL_MIRROR="off"), False)):
            (r / "calls.txt").write_text("", encoding="utf-8")
            gradle_download_retry(pu, r, ["build"], r / "g.log", wait=0, retries=1, env=env, timeout=60)
            got = [l for l in (r / "calls.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
            mirrored = ["central-mirror.init.gradle" in l for l in got]
            if len(got) != 2 or mirrored != [want, want]:
                ok = False
                why.append(f"mirror on every attempt ({'on' if want else 'off'}): {got}")
            home = r / ("home-" + ("on" if want else "off"))
            dst = install_central_mirror(home=home, env=env)
            inst = home / ".gradle/init.d/port-central-mirror.gradle"
            if want != inst.is_file() or (want and (dst is None or "CentralMirror" not in inst.read_text(encoding="utf-8"))):
                ok = False
                why.append(f"install ({'on' if want else 'off'}): {dst}")
    for w in why:
        print(f"ci-gates self-check FAIL [download retry]: {w}")
    return ok


def write_summary(path, md):
    """Write the gates summary, making its folder first (#416: a multi-mod checkout has no root build/, so a summary
    under <work>/build raised FileNotFoundError after every gate had passed, and the run read as red)."""
    out = pathlib.Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(md) + "\n", encoding="utf-8")


def self_check():
    ok = green_detail("[x] All 4 required tests passed :)") == "4 required test(s) passed"
    import tempfile as _tw
    with _tw.TemporaryDirectory() as d:       # #416: a summary into a folder that does not exist yet is written
        write_summary(pathlib.Path(d) / "no-build" / "round-gates-x.md", ["a", "b"])
        ok &= (pathlib.Path(d) / "no-build" / "round-gates-x.md").read_text(encoding="utf-8") == "a\nb\n"
    # #262: the harness's base -- harness_base wins; else base_minecraft_version, as before; else 1.21.1
    ok &= harness_base_of({"base_minecraft_version": "1.21.8", "harness_base": "1.21.1"}) == "1.21.1"
    ok &= harness_base_of({"base_minecraft_version": "1.21.1"}) == "1.21.1" and harness_base_of({}) == "1.21.1"
    ok &= harness_base_of({"base_minecraft_version": "26.2"}) == "26.2"
    ok &= green_detail("M_BOOT_TEST: spawned 40 creature type(s): [a]\nM_BOOT_TEST: PASS — ticked 200").startswith(
        "PASS — ticked 200; 40 entity types spawned")
    ok &= green_detail("") == "green"
    own = ('[[mods]]\nmodId="${mod_id}"\n[[dependencies.${mod_id}]] #optional\n    modId="lib" #mandatory\n'
           '    type = "required" #mandatory\n[[dependencies.${mod_id}]]\nmodId="opt"\ntype="optional"\n')
    import tempfile as _t
    with _t.TemporaryDirectory() as d:
        def jar(name, toml):
            path = pathlib.Path(d) / name
            with zipfile.ZipFile(path, "w") as z:
                if toml is not None:
                    z.writestr("META-INF/neoforge.mods.toml", toml)
            return str(path)
        arts = [("g:lib", jar("lib.jar", '[[mods]]\nmodId="lib"\n[[dependencies.lib]]\nmodId="base"\ntype="required"\n')),
                ("g:base", jar("base.jar", '[[mods]]\nmodId="base"\n')),
                ("g:opt", jar("opt.jar", '[[mods]]\nmodId="opt"\n')),
                ("g:spark", jar("spark.jar", '[[mods]]\nmodId="spark"\n')),
                ("g:plainlib", jar("plain.jar", None))]
        ex, _info = minimal_exclusions(own, arts)
        ok &= ex == ["g:opt", "g:spark"]               # optional + dev-only out; required + its own requirement in
    ok &= loaded_mods("x\n     Mod List:\n\t\tName Version (Mod Id)\n\n\t\tCurios 9 (curios)\n\t\tMe 1 (me)\n[10:00] next") \
        == {"curios", "me"}
    rej = ("[x] ERROR Couldn't parse data file 'm:adv/a' from 'mod/m': No key id in MapLike[{\"item\":\"m:i\"}]\n"
           "[x] ERROR [m] Failed to load built-in recipe: smithing/b.json\n"
           "java.lang.IllegalArgumentException: Invalid recipe m:b: No key id in MapLike\n"
           "[x] ERROR Couldn't parse data file 'other:x': No key id\n[x] INFO loaded m:fine")
    ok &= len(data_rejections(rej, "m")) == 3 and data_rejections(rej, "zz") == []
    with _t.TemporaryDirectory() as d:
        (pathlib.Path(d) / "a.log").write_text("\n".join(f"l{i}" for i in range(100)), encoding="utf-8")
        t = log_tails([pathlib.Path(d) / "a.log", pathlib.Path(d) / "missing.log"], n=3)
        ok &= t.splitlines() == ["----- tail of a.log (3 of 100 lines) -----", "l97", "l98", "l99"]
        ok &= log_tails([pathlib.Path(d) / "missing.log"]) == ""
    # the report-only audits: a row only for a finding, so a clean tree's GATES.md is what it was (single-version too)
    ok &= report_row("W", 0, "audit-wiring: 0 finding(s)", "audit-wiring:") is None
    ok &= report_row("W", 2, "audit-wiring: no Java sources", "audit-wiring:") is None
    rr = report_row("W", 1, "audit-wiring: event wiring lost: A|B\naudit-wiring: 1 finding(s) against x", "audit-wiring:")
    ok &= rr == "| W | REPORT | 1 to read: event wiring lost: A/B |" and "FAIL" not in rr
    ok &= report_row("D", 1, "Traceback (most recent call last):\n  File ...\nKeyError: 'x'", "audit-descriptors:") is None
    ok &= report_row("D", 1, "audit-descriptors: something odd\nTraceback ...", "audit-descriptors:") is None
    ok &= report_row("D", 1, "audit-descriptors: a.java:3: \"x\": gone\naudit-descriptors: 1 stale of 4 vanilla", "audit-descriptors:") \
        == "| D | REPORT | 1 to read: a.java:3: \"x\": gone |"
    # the mixin-target and event-listener audits' own output: a finding a row, a clean or empty run none, a crash none
    mx = ("checked 4 mixin targets in src/main/java against neoforge-21.1.228-sources.jar\n\n"
          "  DragonMixin.java                               @Inject hurt\n      mixin:   (int)\n      vanilla: (float)\n\n1 MISMATCH(ES)\n")
    ok &= mixin_row(1, mx) == f"| {MIXIN_ROW} | REPORT | 1 to read: DragonMixin.java @Inject hurt: mixin: (int), vanilla: (float) |"
    ok &= mixin_row(0, "checked 4 mixin targets\n\nall targets match\n") is None and mixin_row(2, "NO TARGETS CHECKED") is None
    ok &= mixin_row(1, "checked 4 mixin targets\n  DragonMixin.java  @Inject hurt\nTraceback (most recent call last):") is None
    ev = ("checked 2 event listener(s) in src/main/java\n\n  a/Hook.java                                    Stage\n"
          "      net.x.Stage is ABSTRACT or an INTERFACE -- the bus refuses it at load;\n      name one of its subclasses instead.\n"
          "\n1 LISTENER(S) THE BUS WILL REFUSE\n")
    ok &= listener_row(1, ev) == f"| {LISTENER_ROW} | REPORT | 1 to read: a/Hook.java Stage: net.x.Stage is abstract or an interface |"
    ok &= listener_row(0, "checked 2 event listener(s)\n\nno listener names an abstract or interface event type") is None
    ok &= listener_row(1, "checked 2 event listener(s) in x\n") is None
    cp = lambda rc, out, err: subprocess.CompletedProcess([], rc, out, err)
    ok &= refused(cp(1, "", "no resolved classpath at x.txt\n  run ...")) == "no resolved classpath at x.txt"
    ok &= refused(cp(1, "", "Traceback (most recent call last):\n  File ...\nKeyError: 'x'")) is None
    ok &= refused(cp(1, mx, "")) is None and refused(cp(2, "", "x")) is None
    ok &= skipped_row("M", "no | jar\n  here") == "| M | REPORT | skipped: no / jar here |"
    with tempfile.TemporaryDirectory() as d:     # a finding's file: repo-relative and POSIX whatever the audit printed
        r = pathlib.Path(d); root = r / "src/main/java"; mx = root / "com/example/mod/mixin/DragonMixin.java"
        mx.parent.mkdir(parents=True); mx.write_text("x", encoding="utf-8")
        want = "src/main/java/com/example/mod/mixin/DragonMixin.java"
        ok &= repo_file(str(mx), r, [root]) == want                                         # absolute (Windows)
        ok &= repo_file("DragonMixin.java", r, [root]) == want                              # after mixin/ (POSIX)
        ok &= repo_file("com\\example\\mod\\mixin\\DragonMixin.java", r, [root]) == want  # OS separators
        ok &= repo_file("Gone.java", r, [root]) == "Gone.java" and repo_file("a\\B.java", None) == "a/B.java"
        ok &= finding(f"{mx}   @Inject hurt", MIXIN_HEAD, r, [root]) == f"{want} @Inject hurt"
    with _t.TemporaryDirectory() as d:   # wiring_ref: a version branch's parent, else --base, else nothing
        g = lambda *x: subprocess.run(["git", "-C", d, *x], capture_output=True, check=True)
        g("init", "-q", "-b", "neoforge-1.21.1"); g("config", "user.email", "a@b"); g("config", "user.name", "a")
        (pathlib.Path(d) / "f").write_text("x", encoding="utf-8"); g("add", "-A"); g("commit", "-qm", "x")
        (pathlib.Path(d) / ".port/1.21.4").mkdir(parents=True)
        (pathlib.Path(d) / ".port/1.21.4/branch.properties").write_text("parent=neoforge-1.21.1\n", encoding="utf-8")
        ok &= wiring_ref(d, "1.21.4", "authors/main") == "neoforge-1.21.1" and wiring_ref(d, None, "neoforge-1.21.1") == \
            "neoforge-1.21.1" and wiring_ref(d, None, "nosuch/ref") is None and wiring_ref(d, None, None) is None
        (pathlib.Path(d) / ".port/1.21.4/branch.properties").write_text("parent=--output=x\n", encoding="utf-8")
        ok &= wiring_ref(d, "1.21.4", None) is None and not (pathlib.Path(d) / "x").exists()
    with _t.TemporaryDirectory() as d:   # tested_tree: a version branch's run names the edits it tested; HEAD alone when clean
        g = lambda *x: subprocess.run(["git", "-C", d, *x], capture_output=True, check=True)
        g("init", "-q"); g("config", "user.email", "a@b"); g("config", "user.name", "a")
        t = pathlib.Path(d) / ".port/1.21.4"; t.mkdir(parents=True)
        (t / "A.java").write_text("a", encoding="utf-8"); (t / "GATES.md").write_text("g", encoding="utf-8")
        (t / "INVENTORY-CHECK.json").write_text("{}", encoding="utf-8")
        (t / "DEPS.md").write_text("# Dependencies\n", encoding="utf-8")
        (t / "DRIFT.md").write_text("- accepted\n", encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "c")
        h = subprocess.run(["git", "-C", d, "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                           encoding="utf-8").stdout.strip()
        (t / "GATES.md").write_text("g2", encoding="utf-8")
        (t / "INVENTORY-CHECK.json").write_text("{\"x\": 1}", encoding="utf-8")   # layer-inventory.py's account: an output
        (t / "DEPS.md").write_text("# Dependencies\n\nresolved here\n", encoding="utf-8")   # setup's layer-deps resolve
        (t / "DRIFT.md").write_text("- accepted\n- accepted again\n", encoding="utf-8")   # this run's drift line
        ok &= tested_tree(d, "1.21.4") == h                      # the run's own output is not an edit
        (t / "A.java").write_text("b", encoding="utf-8")
        ok &= tested_tree(d, "1.21.4") == f"{h} + uncommitted: .port/1.21.4/A.java"
        ok &= tested_tree(d, None) == h                          # single-version: HEAD, exactly as before
        # --shipped on a version branch boots the sibling ports' jars beside it (layer-deps.sibling_jars, its own
        # self-check covers a dependent fixture); a fork with no sibling substitute gets no --deps
        ok &= _load("layer_deps", "layer-deps.py").sibling_jars(d, "1.21.4") == []
    # a version branch (tools/fork-branches.py) is known by .port/<its gradle.properties version>/; a single-version
    # fork is not one; a library's Gate C drops spawn and battle; the _cf jar is booted too
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d)
        (r / "gradle.properties").write_text("minecraft_version=1.21.4\nneo_version=21.4.158\n", encoding="utf-8")
        ok &= branch_version(r) is None                                   # single-version fork: unchanged path
        (r / ".port/1.21.3").mkdir(parents=True); (r / ".port/1.21.3/branch.properties").write_text("x=1\n", encoding="utf-8")
        ok &= branch_version(r) is None                                   # only a parent's carried records: not this one
        (r / ".port/1.21.4").mkdir(); (r / ".port/1.21.4/branch.properties").write_text("library=true\n", encoding="utf-8")
        ok &= branch_version(r) == "1.21.4" and read_kv(r / ".port/1.21.4/branch.properties").get("library") == "true"
        ok &= library_phases(["launch", "spawn", "battle", "gauntlet"], True) == (["launch", "gauntlet"], ["spawn", "battle"])
        ok &= library_phases(["launch", "spawn"], False) == (["launch", "spawn"], [])
        ok &= is_library(r, "1.21.4")
        ok &= not is_library(r, None)              # not a version branch: every phase, as before
        libs = r / "libs"; libs.mkdir()
        for n in ("m-1_mr.jar", "m-1_cf.jar", "m-1_cf-sources.jar"):
            (libs / n).write_bytes(b"x")
        ok &= [j.name for j in cf_jars(libs, libs / "m-1_mr.jar")] == ["m-1_cf.jar"]
    with tempfile.TemporaryDirectory() as d:      # #161 U5 (B1): a single-version library's marker is .port/<mc>/port.properties
        r = pathlib.Path(d)
        (r / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        ok &= not is_library(r, None) and sv_mc(r) == "1.21.1"       # unmarked: every phase
        (r / ".port/1.21.1").mkdir(parents=True)
        (r / ".port/1.21.1/port.properties").write_text("library=true\n", encoding="utf-8")
        ok &= is_library(r, None)
        (r / ".port/1.21.1/branch.properties").write_text("x=1\n", encoding="utf-8")
        ok &= sv_mc(r) is None and not is_library(r, "1.21.1")      # a version branch reads branch.properties only
    with tempfile.TemporaryDirectory() as d:      # #161 U5: a single-version fork's summary names its version
        r = pathlib.Path(d)
        subprocess.run(["git", "init", "-q", str(r)], check=True)
        (r / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
                        "--allow-empty", "-m", "x"], check=True)
        ok &= " for Minecraft 1.21.1 (full environment)" in summary_head(r, "m", None, None, "full")
        (r / ".port/1.21.4").mkdir(parents=True)
        (r / "gradle.properties").write_text("minecraft_version=1.21.4\n", encoding="utf-8")
        (r / ".port/1.21.4/branch.properties").write_text("x=1\n", encoding="utf-8")
        ok &= "for Minecraft" not in summary_head(r, "m", None, "1.21.4", "full")      # a version branch: --mc only
        ok &= " for Minecraft 1.21.4 (minimal" in summary_head(r, "m", "1.21.4", "1.21.4", "minimal")
    with tempfile.TemporaryDirectory() as d:      # --shipped on a version branch: the variant's expectations file
        r, sg = pathlib.Path(d), _load("shipped_gate", "shipped-gate.py")
        (r / ".port/1.21.4").mkdir(parents=True)
        (r / ".port/1.21.4/shipped-expect-cf.txt").write_text("A.log:x\n", encoding="utf-8")
        ok &= sg.expect_file(r, "1.21.4", "cf") == r / ".port/1.21.4/shipped-expect-cf.txt"
        ok &= sg.expect_file(r, "1.21.4", sg.variant_of("*_mr.jar")) is None
    with tempfile.TemporaryDirectory() as d:      # #161 U1 (B2): --shipped on a single-version fork reads .port/<mc>/
        r, sg = pathlib.Path(d), _load("shipped_gate", "shipped-gate.py")
        ok &= shipped_jar_file(r) is None                                 # no gradle.properties: no version to name
        (r / "gradle.properties").write_text("minecraft_version=1.21.1\nneo_version=21.1.100\n", encoding="utf-8")
        ok &= branch_version(r) is None and shipped_jar_file(r) == r / ".port/1.21.1/shipped-jar.txt"
        ok &= shipped_jar_file(r, "1.21.4") == r / ".port/1.21.4/shipped-jar.txt"    # a version branch: as before
        (r / ".port/1.21.1").mkdir(parents=True)
        (r / ".port/1.21.1/shipped-expect-mr.txt").write_text("A.log:x\n", encoding="utf-8")
        ok &= sg.expect_file(r, None, sg.variant_of("*_mr.jar")) == r / ".port/1.21.1/shipped-expect-mr.txt"
        ok &= sg.expect_file(r, None, None) is None and branch_version(r) is None   # still single-version
    with tempfile.TemporaryDirectory() as d:      # a 0-use tier on a single-version fork: a REPORT row; a clean tree none
        r = pathlib.Path(d) / "sv"
        (r / "src/main/java/com/example/mod").mkdir(parents=True)
        (r / "gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        tier = r / "src/main/java/com/example/mod/InfTier.java"
        tier.write_text("class InfTier implements Tier {\n  public int getUses() { return 0; }\n}\n", encoding="utf-8")
        row = zero_uses_row(r, d)
        ok &= branch_version(r) is None and bool(row) and f"| {ZERO_USES_ROW} | REPORT | 1 to read: " in row \
            and "src/main/java/com/example/mod/InfTier.java:2" in row and "FAIL" not in row
        # a mod-bus ModifyDefaultComponentsEvent handler removing MAX_DAMAGE covers it: no row, the log still says it
        (r / "src/main/java/com/example/mod/Defaults.java").write_text(
            "class Defaults {\n  static void on(ModifyDefaultComponentsEvent e) {\n"
            "    e.modify(X, b -> b.remove(DataComponents.MAX_DAMAGE));\n  }\n}\n", encoding="utf-8")
        row = zero_uses_row(r, d)
        ok &= bool(row) and row == (f"| {ZERO_USES_ROW} | REPORT | 1 0-use tier(s) handled by "
                                    "src/main/java/com/example/mod/Defaults.java:3 -- verify it covers these items: "
                                    "src/main/java/com/example/mod/InfTier.java:2: getUses() returns 0 |") \
            and "audit-zero-uses (handled): src/main/java/com/example/mod/InfTier.java:2" \
            in (pathlib.Path(d) / "audit-zero-uses.log").read_text(encoding="utf-8")
        (r / "src/main/java/com/example/mod/Other.java").write_text(
            "class Other implements Tier {\n  public int getUses() { return 0; }\n}\n", encoding="utf-8")
        row = zero_uses_row(r, d) or ""       # a second 0-use tier: both handled, both in the one row
        ok &= row.startswith(f"| {ZERO_USES_ROW} | REPORT | 2 0-use tier(s) handled by ") and "Other.java:2" in row
        (r / "src/main/java/com/example/mod/Other.java").unlink()
        tier.write_text("class InfTier implements Tier {\n  public int getUses() { return 512; }\n}\n", encoding="utf-8")
        ok &= zero_uses_row(r, d) is None
    ok &= multimod_check()
    ok &= pinned_gradle_check()
    ok &= fork_gatec_check()
    ok &= download_retry_check()
    print("self-check:", "OK" if ok else "FAIL")
    return 0 if ok else 1


def main():
    if "--self-check" in sys.argv:
        return self_check()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default="."); ap.add_argument("--modid", required=True)
    ap.add_argument("--base", help="the author's ref (mixins they left unlisted stay exempt from Gate A)")
    ap.add_argument("--gatec", default="launch,spawn,battle,gauntlet",
                    help="Gate C phases; '' or 'none' skips the built-in Gate C. A fork's own Gate C (.port/<mc>/gate-c.json) "
                         "runs on the full environment in place of these phases whatever this says (--no-fork-gatec)")
    ap.add_argument("--gatec-set", choices=("auto", "release", "full"), default="auto",
                    help="the fork's own Gate C: release runs its release_args (else args), full its args; auto (default): "
                         "release on a tag or a release = true dispatch (GITHUB_REF / GITHUB_EVENT_PATH), else full")
    ap.add_argument("--no-fork-gatec", action="store_true",
                    help="do not run the fork's own Gate C (tools/fork-port.py's A/B tier: no real client at all)")
    ap.add_argument("--fork-gatec-only", action="store_true",
                    help="the fork's own Gate C alone, on the full environment: the author's build, then its script (Port "
                         "CI's gate-c job, in parallel with the gates)")
    ap.add_argument("--fork-gatec-elsewhere", action="store_true",
                    help="the fork's own Gate C runs in a job of its own (Port CI's gate-c): record it as `own job` here "
                         "instead of running it")
    ap.add_argument("--summary", default="ci-gates-summary.md"); ap.add_argument("--work-dir")
    ap.add_argument("--skip-author-build", action="store_true")
    ap.add_argument("--env", choices=("full", "minimal"), default="full",
                    help="full: every mod the build puts on the runtime; minimal: only what neoforge.mods.toml "
                         "requires (optional integrations and dev-only mods removed from the runtime, not the compile)")
    ap.add_argument("--shipped", action="store_true",
                    help="also boot the BUILT jar in a real NeoForge server and read the mod's own logs (tools/shipped-gate.py); "
                         "expectations come from the fork's .port/<mc>/shipped-expect-<variant>.txt, else "
                         ".port/<mc>/shipped-expect.txt (every kind of fork)")
    ap.add_argument("--shipped-jar", help="glob (under the build's libs dir) naming the jar a player installs; default: "
                                          ".port/<mc>/shipped-jar.txt, else the only jar there")
    ap.add_argument("--port-ci", action="store_true",
                    help="this is the fork's Port CI run (the workflow passes it): the fork's .port/<mc>/gate-gradle-args.txt "
                         "(one Gradle argument a line, e.g. -Pshard=ci) is appended to PORT_GRADLE_ARGS for every Gradle "
                         "call of the run; without it (and without --gate-args) the file is not read")
    ap.add_argument("--gate-args", action="store_true",
                    help="apply the fork's .port/<mc>/gate-gradle-args.txt as --port-ci does, on a run that is not Port CI's "
                         "(fork-port.py's gates, so the round's gate run selects the subset the fork declared, #330)")
    ap.add_argument("--mc", help="the Minecraft version of the version branch checked out (tools/fork-branches.py; "
                                 "it must be that branch's): the run takes build/.fork-port.lock, so a second run on the "
                                 "same checkout is refused (exit 14)")
    a = ap.parse_args()
    if a.port_ci:
        cm = install_central_mirror()
        print(f"[ci-gates] Maven Central through Google's mirror for every Gradle run: {cm}" if cm else
              "[ci-gates] PORT_CENTRAL_MIRROR=off: no Central mirror", flush=True)
    repo = pathlib.Path(a.repo).resolve()
    why = _load("fork_kind", "fork-kind.py").refuse_layer(repo, "ci-gates")
    if why:
        print(f"[ci-gates] {why}", flush=True)
        return 2
    bv = branch_version(repo)        # a version branch (tools/fork-branches.py): a plain build at its own version
    if bv:
        bprops = read_kv(port_root(repo) / ".port" / bv / "branch.properties")
        # the harness is written for the base version and renamed for this one (port_gates.py). `harness_base` names it
        # when the port branch builds a later line than any harness (#262: base_minecraft_version is then the port
        # branch's own version, which fork-branches.py reads); without it, base_minecraft_version, as before
        os.environ["PORT_BRANCH_MC"] = bv
        os.environ["PORT_BRANCH_BASE"] = harness_base_of(bprops)
    if a.mc and bv and a.mc != bv:
        print(f"[ci-gates] --mc {a.mc}: the checkout is version branch {bv}", flush=True)
        return 2
    if a.mc and not bv:
        print(f"[ci-gates] --mc {a.mc}: the checkout is not a version branch (no .port/<its version>/branch.properties); "
              "a single-version fork's gates take no --mc", flush=True)
        return 2
    if a.mc:
        # one gate run per checkout (CATALOG X44): a single-version fork never takes the lock. tools/fork-port.py holds
        # it for its whole run and its gates stage reaches here as a child (let through)
        lock = _load("checkout_lock", "checkout-lock.py").CheckoutLock(repo, "ci-gates.py", a.mc)
        busy = lock.acquire()
        if busy:
            print(f"[ci-gates] {busy}", flush=True)
            return 14
        atexit.register(lock.release)
        print(f"[ci-gates] version branch {bv} (.port/{bv}/branch.properties)", flush=True)
    work = pathlib.Path(a.work_dir or tempfile.mkdtemp(prefix="port-ci-")).resolve()
    work.mkdir(parents=True, exist_ok=True)
    pu, ss = _load("port_gates", "port_gates.py"), _load("srcsets", "srcsets.py")
    bdir = repo / "build"
    c = {"repo": repo, "dir": work, "args": types.SimpleNamespace(modid=a.modid, base=a.base)}
    rows, ok = [], True

    def record(name, passed, detail):
        nonlocal ok
        ok &= passed
        rows.append(f"| {name} | {'PASS' if passed else 'FAIL'} | {detail} |")
        print(f"[ci-gates] {name}: {'PASS' if passed else 'FAIL'} -- {detail}", flush=True)

    gate_args_rows(a.port_ci, pu, repo, rows, record, round_run=a.gate_args)
    fork = None              # the fork's own Gate C: a bad file fails the run before anything is built, never ignored
    gf = pu.fork_gatec_file(repo)
    if gf is not None:
        try:
            fork = pu.fork_gatec(repo)
        except pu.Fail as e:
            record(f"{FORK_GATEC_LABEL} (`{gf.relative_to(pu.port_root(repo)).as_posix()}`)", False,
                   str(e).replace("|", "/")[:600])
    if a.fork_gatec_only and (a.env != "full" or a.fork_gatec_elsewhere or a.no_fork_gatec):
        print("[ci-gates] --fork-gatec-only runs on the full environment, with neither --fork-gatec-elsewhere nor "
              "--no-fork-gatec", flush=True)
        return 2
    if a.fork_gatec_only and fork is None and gf is None:
        record(FORK_GATEC_LABEL, False, "--fork-gatec-only, but the fork declares no .port/<mc>/gate-c.json (nor does a "
                                        "lower version): regenerate the workflow")
    use_fork = fork is not None and a.env == "full" and not a.no_fork_gatec
    excluded, ex, arts = {}, [], []
    if a.env == "minimal":
        env0 = dict(os.environ, **pu.gate_env(c))
        lst = work / "runtime-artifacts.log"
        r, rt_retried = gradle_download_retry(pu, repo, ["portRuntimeArtifacts", "-q"], lst,
                                              extra_init=[env0["PORT_GRADLE_INIT"]], env=env0)
        arts = [tuple(l[len("PORT_RT "):].split("\t", 1)) for l in lst.read_text(encoding="utf-8", errors="replace").splitlines()
                if l.startswith("PORT_RT ")]
        if r.returncode or not arts:
            record("minimal environment", False, "could not list the runtime's mods (see runtime-artifacts.log)")
            print(log_tails([lst], n=60), flush=True)
            arts = []
        toml = repo / "src/main/resources/META-INF/neoforge.mods.toml"
        ex, excluded = minimal_exclusions(toml.read_text(encoding="utf-8") if toml.is_file() else "", arts)
        os.environ["PORT_RUNTIME_EXCLUDE"] = ",".join(ex)
        if arts:
            rows.append("| environment | minimal | " + (("without " + ", ".join(m for ms in excluded.values() for m in ms))
                                                       if ex else "nothing to leave out: every runtime mod is required")
                        + (f"; listed {DOWNLOAD_RETRY_ROW}" if rt_retried else "") + " |")
            print(f"[ci-gates] minimal environment: leaving out {ex or 'nothing'}", flush=True)
    if not a.skip_author_build and a.env == "full":
        jars = ss.author_jar_tasks(repo)
        # the harness' Gate A test classes of an earlier run on this checkout are still in the build dir, and with no test
        # source of the author's Gradle reports compileTestJava NO-SOURCE but `test` runs what is left there: the author's
        # build "failed" on our own harness (measured: a second ci-gates run on the same checkout). CI is always fresh.
        shutil.rmtree(bdir / "classes/java/test", ignore_errors=True)
        shutil.rmtree(bdir / "test-results", ignore_errors=True)
        r, retried = gradle_download_retry(pu, repo, ["build", *jars], work / "author-build.log")
        built = sorted(p.name for p in (bdir / "libs").glob("*.jar")) if (bdir / "libs").is_dir() else []
        passed = r.returncode == 0 and bool(built)
        if not passed:   # the reason, on the run page -- the log itself is only in the downloadable artifact
            log = (work / "author-build.log").read_text(encoding="utf-8", errors="replace")
            m = re.search(r"\* What went wrong:\n(.*?)(?:\n\* Try:|\Z)", log, re.S)
            print("author's build failed:\n" + (m.group(1).strip() if m else log[-3000:]), flush=True)
        record("author's own build (`build" + "".join(f" {j}" for j in jars) + "`)", passed,
               (", ".join(built) or "no jar produced") + (f"; {DOWNLOAD_RETRY_ROW}" if retried and passed else
                                                          "; failed again on its download retries" if retried else ""))

    if a.fork_gatec_only:        # Port CI's gate-c job: the fork's own Gate C on what the author's build made, alone
        fork_gatec_step(fork, a, ok, pu, repo, work, rows, record)
        md = [summary_head(repo, a.modid, a.mc, bv, "full: the fork's own Gate C"), "",
              "| check | result | detail |", "|---|---|---|", *rows, "",
              "Not covered by any automated gate: gameplay by a person."]
        write_summary(a.summary, md)
        print("\n".join(md))
        return 0 if ok else 1

    if ok:
        try:
            n = pu.gate_a(c, work / "gateA.log")
            record("Gate A -- mixin-config integrity", True, f"{n} test(s)")
        except pu.Fail as e:
            record("Gate A -- mixin-config integrity", False, str(e)[:300])

    if ok:     # static: data and assets NeoForge would silently ignore (the GameTest sees server data only)
        r = subprocess.run([sys.executable, str(ROOT / "tools/fix-datapack-layout.py"), str(repo), "--verify"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        (work / "datapack-verify.log").write_text(r.stdout + r.stderr, encoding="utf-8")
        lines = [l.strip() for l in (r.stdout + r.stderr).splitlines() if l.strip()]
        rep = [l[len("⚠ report:"):].strip() for l in lines if l.startswith("⚠ report:")]
        record("Data -- nothing NeoForge would silently ignore", r.returncode == 0,
               ("1.21-clean" + ("; report: " + rep[0][:240].replace("|", "/") if rep else "")) if r.returncode == 0 else
               "; ".join(l for l in lines if l.startswith(("✗", "REFUSED")))[:300] or lines[-1][:300])

    if ok:     # report only, never red: wiring the port dropped against its parent / the authors' source (CATALOG 12e),
        # and vanilla descriptors kept as strings outside the mixins checked against the build's sources jar (V118)
        against = wiring_ref(repo, bv, a.base)
        if against:
            r = subprocess.run([sys.executable, str(ROOT / "tools/audit-wiring.py"), "--repo", str(repo), "--against", against],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            (work / "audit-wiring.log").write_text(r.stdout + r.stderr, encoding="utf-8")
            print((r.stdout.strip().splitlines() or ["audit-wiring: no output"])[-1], flush=True)
            row = report_row(f"Wiring -- subscribers and capabilities against `{against}` (report)", r.returncode,
                             r.stdout, "audit-wiring:")
            if row:
                rows.append(row)
        r = subprocess.run([sys.executable, str(ROOT / "tools/audit-descriptors.py"), str(repo)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        (work / "audit-descriptors.log").write_text(r.stdout + r.stderr, encoding="utf-8")
        print((r.stdout.strip().splitlines() or ["audit-descriptors: no output"])[-1], flush=True)
        row = report_row("Descriptors -- vanilla names in strings outside the mixins (report)", r.returncode, r.stdout,
                         "audit-descriptors:")
        if row:
            rows.append(row)
        row = zero_uses_row(repo, work)              # report only: a 0-use tier (CATALOG 177)
        if row:
            rows.append(row)
        # report only, as on a version branch's fork-port audit stage (which gates on them): the mixins' targets and the
        # event listeners' types against the build's own Minecraft and NeoForge -- the authors' newly merged code too
        rows += target_audit_rows(repo, bv, work)

    if ok:     # static: a payload codec that rejects every send (client disconnect, no server-side gate sees it)
        r = subprocess.run([sys.executable, str(ROOT / "tools/audit-unit-codecs.py"), str(repo / "src/main/java")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        lines = [l.strip() for l in r.stdout.splitlines() if l.strip()]
        record("Payloads -- every StreamCodec.unit payload has equal instances", r.returncode == 0,
               (lines[0] if r.returncode else lines[-1] if lines else "no output")[:300])

    if ok and a.env == "minimal" and ex:
        # Before booting anything: does code the minimal run will load need a mod it leaves out?
        jars = [path for coord, path in arts if coord in ex]
        cls = bdir / "classes/java/main"
        r = subprocess.run([sys.executable, str(ROOT / "tools/optional-dep-scan.py"), "--classes", str(cls),
                            *[x for j in jars for x in ("--jar", j)]],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        (work / "optional-dep-scan.log").write_text(r.stdout + r.stderr, encoding="utf-8")
        print(r.stdout.rstrip(), flush=True)
        last = (r.stdout.strip().splitlines() or ["no output"])[-1]
        record("Optional mods -- nothing the mod loads needs one", r.returncode == 0,
               last.replace("optional-dep-scan: ", "")[:300])

    env = dict(os.environ, **pu.gate_env(c))
    library = is_library(repo, bv)
    phases, skipped = library_phases([q for q in a.gatec.split(",") if q and q != "none"], library)
    if use_fork:             # the fork's own Gate C stands in for the built-in client phases (below, after Gate B)
        phases, skipped = [], []
    for q in skipped:
        rows.append(f"| Gate C -- real client, `{q}` | skipped | a library: no entity of its own to spawn; proven by a "
                    + ("dependent's Gate C against this jar (tools/fork-branches.py library-record) |" if bv else
                       "dependent's gates against this jar before the merge (tools/round.py depgate) |"))
        print(f"[ci-gates] Gate C {q}: skipped (library)", flush=True)
    for label, extra in [("Gate B -- headless server loads the mod, GameTests", [])] + \
            [(f"Gate C -- real client, `{p}`", ["--gatec", p]) for p in phases]:
        if not ok:
            rows.append(f"| {label} | not run | an earlier gate failed |")
            continue
        if not extra and os.environ.get("PORT_GATE_B_ELSEWHERE") == "1" and not a.port_ci:
            # the keep-current round on a fork whose `gates` setting is "ci" (tools/round.py gate_b_ci_env): the PR's CI
            # is Gate B's gate of record, as it is Gate C's; this run is Gate A's. Never in Port CI itself (--port-ci)
            rows.append(f"| {label} | elsewhere | the PR's CI is its gate of record (the fork's `gates: ci`) |")
            print(f"[ci-gates] {label}: elsewhere -- the PR's CI is its gate of record", flush=True)
            continue
        log = work / ("gate-" + (extra[1] if extra else "b") + ".jsonl")
        r = subprocess.run([sys.executable, str(ROOT / "tools/gate-loop.py"), "--work", str(repo), "--namespace",
                            a.modid, "--no-workers", "--log", str(log), *extra], env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=3 * 3600)
        detail = "green"
        if r.returncode:
            m = re.search(r"GATE \S+ FAILED:\n(.*)", r.stdout, re.S)
            lines = (m.group(1) if m else (r.stdout + r.stderr)[-600:]).strip().splitlines()
            items = [x.strip()[2:] for x in lines if x.lstrip().startswith("- ")]   # a list of findings: name them
            detail = ("; ".join(items[:3]) + (f"; +{len(items) - 3} more" if len(items) > 3 else "") if items
                      else lines[0] if lines else "no output")[:300]
            print(r.stdout[-6000:], flush=True)
            if a.port_ci and not extra:     # #359: each failed GameTest's server log lines, readable in the job's log
                gl = pathlib.Path(env["PORT_LOG_DIR"]) / "gate-loop.log"
                served = gl.read_text(encoding="utf-8", errors="replace") if gl.exists() else r.stdout
                for tid, lns in gametest_diagnosis(served)[:5]:
                    print(console_group(f"Gate B diagnosis: {tid} failed (the server log before it)", lns), flush=True)
        else:
            gl = pathlib.Path(env["PORT_LOG_DIR"]) / f"gate-loop{'-' + extra[1] if extra else ''}.log"
            text = gl.read_text(encoding="utf-8", errors="replace") if gl.exists() else ""
            detail = green_detail(text)
            if extra:     # a green client with recorded pre-existing defects says so, never silently
                gl = _load("gate_loop", "gate-loop.py")
                _b, known = gl.log_findings(text, a.modid, repo)
                if known:
                    detail += f"; {len(known)} known pre-existing defect(s) listed in .github/gatec-known.txt"
                foreign = gl.foreign_findings(text, repo)
                if foreign:   # another mod's code threw during this run: not this port's failure, but its trail
                    print("[ci-gates] WARNING: logged exceptions thrown in OTHER mods' code during this run "
                          "(report each to that mod):\n" + "\n".join(f"  - {f}" for f in foreign), flush=True)
                    detail += (f"; warning: {len(foreign)} logged exception(s) in other mods' code, e.g. "
                               f"{foreign[0].split(', caught')[0]}")
            leaked = sorted(loaded_mods(text) & {m for ms in excluded.values() for m in ms})
            if leaked:      # a minimal pass that loaded the mods it meant to leave out tested nothing
                record(label, False, f"minimal environment not applied: the game loaded {', '.join(leaked)}")
                continue
            if a.env == "minimal" and excluded and not loaded_mods(text):
                record(label, False, "minimal environment unverified: no Mod List in the log")
                continue
            if not extra:
                bad = data_rejections(text, a.modid)
                record("Data loads -- the server rejected none of the mod's data files", not bad,
                       f"{len(bad)} rejected, e.g. {bad[0]}" if bad else "no rejection logged")
        record(label, r.returncode == 0, detail)
    if fork is not None and a.env == "full" and a.fork_gatec_elsewhere and not a.no_fork_gatec:
        rows.append(fork_gatec_own_job_row(fork))
        print(f"[ci-gates] Gate C: the fork's own ({fork['file']}) runs in its own job (gate-c)", flush=True)
    else:
        fork_gatec_step(fork, a, ok, pu, repo, work, rows, record)
    exempt_rows(rows, pu, repo, a.modid)

    if a.shipped:
        if not ok:
            rows.append("| Shipped jar -- the built jar boots in a real server | not run | an earlier gate failed |")
        else:
            libs = bdir / "libs"
            sj = shipped_jar_file(repo, bv)
            pat = a.shipped_jar or (sj.read_text(encoding="utf-8").split() or [""])[0] \
                if (a.shipped_jar or (sj and sj.is_file())) else None
            found = sorted(libs.glob(pat)) if pat and libs.is_dir() else (sorted(libs.glob("*.jar")) if libs.is_dir() else [])
            label = "Shipped jar -- the built jar boots in a real server, the mod's own logs show its subsystems ran"
            if len(found) != 1:
                record(label, False, f"cannot tell which jar a player installs: {len(found)} match(es) in {libs}"
                                     f"{' for ' + pat if pat else ''}; pass --shipped-jar GLOB or write "
                                     f"{sj.relative_to(repo).as_posix() if sj else '.port/<mc>/shipped-jar.txt'}")
            for jar in ([found[0]] + (cf_jars(libs, found[0]) if a.mc else [])) if len(found) == 1 else []:
                first = jar == found[0]
                log_name = "shipped-gate.log" if first else f"shipped-gate-{jar.stem}.log"
                cmd = [sys.executable, str(ROOT / "tools/shipped-gate.py"), "--repo", str(repo), "--jar", str(jar),
                       "--work-dir", str(work / ("shipped" if jar == found[0] else f"shipped-{jar.stem}"))]
                if bv:
                    gp = repo / "gradle.properties"
                    m = re.search(r"^neo_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8"), re.M) if gp.is_file() else None
                    cmd += ["--mc", bv] + (["--neo", m.group(1)] if m else [])
                    # .port/<bv>/shipped-expect-<variant>.txt (cf for a *_cf*.jar beside it), else the unsuffixed one
                    sg = _load("shipped_gate", "shipped-gate.py")
                    ef = sg.expect_file(port_root(repo), bv, sg.variant_of(pat) if first else "cf")
                    if ef:
                        cmd += ["--expect-file", str(ef)]
                    sib = _load("layer_deps", "layer-deps.py").sibling_jars(port_root(repo), bv)
                    if sib:
                        cmd += ["--deps", *sib]
                else:
                    gp = repo / "gradle.properties"
                    m = re.search(r"^neo_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8"), re.M) if gp.is_file() else None
                    if m:
                        cmd += ["--neo", m.group(1)]
                    # .port/<mc>/shipped-expect-<variant>.txt, else .port/<mc>/shipped-expect.txt, as on a version branch
                    sg = _load("shipped_gate", "shipped-gate.py")
                    ef = sg.expect_file(port_root(repo), sv_mc(repo), sg.variant_of(pat))
                    if ef:
                        cmd += ["--expect-file", str(ef)]
                r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
                (work / log_name).write_text(r.stdout + r.stderr, encoding="utf-8")
                print(r.stdout[-4000:] if r.returncode == 0 else r.stdout + r.stderr, flush=True)
                if r.returncode != 0:   # the mod's own logs and latest.log: why an agent/coremod did not run (#88)
                    print(log_tails(sorted((work / ("shipped" if first else f"shipped-{jar.stem}") / "server" / "logs").glob("*.log"))), flush=True)
                rl = [l.replace("[shipped-gate] ", "") for l in r.stdout.splitlines() if "FAIL" in l or "PASS" in l]
                bad = [l for l in rl if l.startswith("FAIL")]
                record(label if first else f"{label} ({jar.name})", r.returncode == 0,
                       f"{jar.name}: " + ("; ".join(l[:160] for l in bad[:2]) + f" (see {work / log_name})" if bad
                                                  else f"{len([l for l in rl if l.startswith('PASS')])} check(s) green"
                                                       if r.returncode == 0 else (r.stdout + r.stderr).strip().splitlines()[-1][:200]))

    md = [summary_head(repo, a.modid, a.mc, bv, a.env), "",
          "| check | result | detail |", "|---|---|---|", *rows, "",
          "Not covered by any automated gate: gameplay by a person."]
    write_summary(a.summary, md)
    print("\n".join(md))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
