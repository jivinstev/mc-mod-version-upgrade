#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Carrier playtests in a repository's CI, on Windows, per pre-release: what promotion reads instead of hand play.

    python3 tools/playtest-ci.py install --repo DIR [--kit-ref REF] [--no-commit]   # .github/workflows/playtest-ci.yml
    python3 tools/playtest-ci.py check   --repo DIR                                  # the config, read back and checked
    python3 tools/playtest-ci.py matrix  --config FILE --tag TAG                     # the jobs (GITHUB_OUTPUT lines)
    python3 tools/playtest-ci.py verify-plan --plan FILE --tag TAG                   # the instance runs THAT release
    python3 tools/playtest-ci.py lint    --config FILE --tag TAG --repo DIR          # the scripts TAG runs, linted
    python3 tools/playtest-ci.py shard   --out DIR --tag TAG --leg LEG --shard N [--run-url URL]   # DIR/shard.json
    python3 tools/playtest-ci.py record  --tag TAG --shards DIR [--run-url URL] [--out FILE]      # one record per tag
    python3 tools/playtest-ci.py storable --record FILE                              # exit 0 every leg ran, 1 not
    python3 tools/playtest-ci.py verdict --record FILE                               # exit 0 green, 1 not
    python3 tools/playtest-ci.py known-good --record FILE --tag TAG --data-dir DIR   # green: DIR/playtest/known-good/<mod>.json
    python3 tools/playtest-ci.py --self-check

Before any game is installed, the plan job lints every playtest the tag will run (`lint`: playtest.py's own check,
the one `playtest.py run` makes before it boots the carrier), so a script the grammar refuses, or one the config names
that is not there, fails the run in seconds instead of after a Windows install per shard; a warning is printed and
fails nothing.

A repository opts in with `.github/playtest-ci.json` (nothing changes for one without it):

    {"schema": 1,
     "forks": ["owner/Lib", "owner/Mod"],        # what real-install.py installs (dependents last; default: this repo)
     "label": "mod",                              # instance name prefix (default: the repository's name)
     "timeout": 1200,                             # seconds per playtest per version (default 1200)
     "props": ["k=v"],                            # extra -D properties for the game (playtest.py --prop)
     "legs": {
       "<leg>": {"shards": [["a.playtest", "b.playtest"], ["c.playtest"]],   # or "playtests": [...] (one shard)
                 "versions": ["1.21.8", "26.3"],  # only these Minecraft versions run this leg (default: every one)
                 "environment": "real-wishes",    # an Actions environment (its secrets) for this leg only
                 "secrets": ["SOME_API_KEY"],     # the environment's secrets the game's environment gets
                 "setup": "tools/x.ps1",          # run before the playtests (.ps1 with pwsh, else bash); it may
                                                  # append K=V lines to $PT_PROPS (the game's -D properties) and
                                                  # reads the install's plan at $PT_PLAN
                 "tags": ["isle-"],               # only for tags starting so (a repository releasing several mods)
                 "home_prop": "examplemod.home",  # a new empty folder per playtest, passed as this property
                 "forks": ["owner/Mod"]}}}        # this leg installs these instead (a companion only some versions have)

`install` renders templates/playtest-ci.yml into the repository, pinned to this checkout's commit (--kit-ref), with
one job per leg: every job is windows-latest with Mesa's llvmpipe beside the game's java.exe (the pin windows.yml's
Gate C uses) and ffmpeg recording the desktop (playtest.py --video). A leg's job names its environment and its secrets
only when the config gives them, so a leg without one never sees a secret. Port CI's release job dispatches the
workflow on the default branch with the tag of each pre-release it cuts (#413: a `release: prereleased` trigger never
fired -- a release made with GITHUB_TOKEN starts no workflow, and a release event runs the tag's commit, which does not
carry this workflow); it also runs by hand with a tag. A tag no leg runs for runs the plan job alone, with no record;
per shard it installs the game the way a player's launcher does (real-install.py, the tag's own pre-release, the Gate C carrier), runs each playtest, and uploads the
reports, frames and recordings. Its last job folds every shard into ONE record per tag (`record`): every playtest's
verdict, every key frame's sha256 and the run's URL, pushed to the repository's data-only `gate-data` branch as
`playtest/<tag>.json`. A playtest's own `# play-timeout: <seconds>` line (60..5400) replaces the config's timeout
for it. plan-promote.py reads that record before it promotes (`"playtest_gate": true` in
.github/weekly-plan.json): `/promote verified` needs a green record for the exact tag; a plain `/promote` (the owner's
own play) promotes whatever it says and notes it.

A record is green when every leg that should have run for its version ran, and every playtest in it passed. A run in
which a leg never started (an environment that refused the run, a cancelled job) stores nothing (`storable`): it says
nothing about the mod, so the stored record, green or red, stands; the job still fails.
Standard library only.
"""
import argparse, datetime, hashlib, io, json, os, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "templates" / "playtest-ci.yml"
CONFIG = ".github/playtest-ci.json"
WORKFLOW = ".github/workflows/playtest-ci.yml"
RECORD_DIR = "playtest"
DATA_BRANCH = "gate-data"
MC = r"\d+\.\d+(?:\.\d+)?"
PREFIX_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
PROPNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
TAG_RE = re.compile(rf"-mc(?P<mc>{MC})(?:-r\d+)?$")
LEG_RE = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
ENV_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
SECRET_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,60}$")
REL_RE = re.compile(r"^(?!/)(?!.*(?:^|/)\.\.(?:/|$))[A-Za-z0-9_./-]+$")
FORK_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?::[A-Za-z0-9_.-]+)?$")
PROP_RE = re.compile(r"^[A-Za-z0-9_.-]+=[^\r\n]*$")


class Bad(Exception):
    pass


# ── the config ───────────────────────────────────────────────────────────────────────────────────────────────────
def load_config(text, repo_slug=None):
    """The config, checked: -> dict with "legs" as {leg: {"shards": [[...]], "versions", "environment", "secrets",
    "setup"}}. Everything a workflow will put on a command line or in YAML is checked against a narrow pattern here,
    so a config cannot smuggle text into the rendered workflow."""
    try:
        c = json.loads(text)
    except ValueError as e:
        raise Bad(f"{CONFIG} is not JSON: {e}")
    if not isinstance(c, dict) or c.get("schema") != 1:
        raise Bad(f'{CONFIG}: "schema": 1 is required')
    forks = c.get("forks") or ([repo_slug] if repo_slug else [])
    if not forks or not all(isinstance(f, str) and FORK_RE.match(f) for f in forks):
        raise Bad(f'{CONFIG}: "forks" must list owner/repo (or owner/repo:NAME): {forks!r}')
    label = c.get("label") or (forks[-1].split("/")[1].split(":")[0])
    if not re.match(r"^[A-Za-z0-9_.-]{1,40}$", label):
        raise Bad(f'{CONFIG}: "label" must be a short name: {label!r}')
    timeout = c.get("timeout", 1200)
    if not isinstance(timeout, int) or not 60 <= timeout <= 5400:
        raise Bad(f'{CONFIG}: "timeout" is seconds, 60..5400: {timeout!r}')
    props = c.get("props") or []
    if not all(isinstance(p, str) and PROP_RE.match(p) and not p.startswith("smokeharness.") for p in props):
        raise Bad(f'{CONFIG}: "props" are K=V, never smokeharness.*: {props!r}')
    legs = c.get("legs")
    if not isinstance(legs, dict) or not legs:
        raise Bad(f'{CONFIG}: "legs" must name at least one leg')
    out = {}
    for name, leg in legs.items():
        if not LEG_RE.match(name) or name == "runs":     # `runs` is the matrix's own key (any leg runs)
            raise Bad(f"{CONFIG}: leg name {name!r}: lower-case letters, digits and -, not `runs`")
        if not isinstance(leg, dict):
            raise Bad(f"{CONFIG}: leg {name}: an object")
        shards = leg.get("shards") or ([leg["playtests"]] if leg.get("playtests") else None)
        if not shards or not all(isinstance(s, list) and s for s in shards):
            raise Bad(f'{CONFIG}: leg {name}: "shards" (a list of lists) or "playtests" (a list)')
        for s in shards:
            for p in s:
                if not isinstance(p, str) or not REL_RE.match(p) or not p.endswith(".playtest"):
                    raise Bad(f"{CONFIG}: leg {name}: {p!r} is not a relative path to a .playtest")
        versions = leg.get("versions")
        if versions is not None and not (isinstance(versions, list) and versions
                                         and all(isinstance(v, str) and re.fullmatch(MC, v) for v in versions)):
            raise Bad(f'{CONFIG}: leg {name}: "versions" lists Minecraft versions: {versions!r}')
        env = leg.get("environment")
        if env is not None and not (isinstance(env, str) and ENV_RE.match(env)):
            raise Bad(f'{CONFIG}: leg {name}: "environment" is an Actions environment name: {env!r}')
        secrets = leg.get("secrets") or []
        if not all(isinstance(s, str) and SECRET_RE.match(s) for s in secrets):
            raise Bad(f'{CONFIG}: leg {name}: "secrets" are secret names (UPPER_CASE): {secrets!r}')
        if secrets and not env:
            raise Bad(f'{CONFIG}: leg {name}: "secrets" need an "environment" (deployment rules keep them off pull '
                      f"requests and forks)")
        setup = leg.get("setup")
        if setup is not None and not (isinstance(setup, str) and REL_RE.match(setup)
                                      and setup.endswith((".ps1", ".sh"))):
            raise Bad(f'{CONFIG}: leg {name}: "setup" is a relative .ps1 or .sh path: {setup!r}')
        lforks = leg.get("forks")
        if lforks is not None and not (isinstance(lforks, list) and lforks
                                       and all(isinstance(f, str) and FORK_RE.match(f) for f in lforks)):
            raise Bad(f'{CONFIG}: leg {name}: "forks" must list owner/repo: {lforks!r}')
        tags = leg.get("tags")
        if tags is not None and not (isinstance(tags, list) and tags
                                     and all(isinstance(t, str) and PREFIX_RE.match(t) for t in tags)):
            raise Bad(f'{CONFIG}: leg {name}: "tags" lists tag prefixes: {tags!r}')
        home = leg.get("home_prop")
        if home is not None and not (isinstance(home, str) and PROPNAME_RE.match(home)
                                     and not home.startswith("smokeharness.")):
            raise Bad(f'{CONFIG}: leg {name}: "home_prop" is a property name: {home!r}')
        out[name] = {"shards": shards, "versions": versions, "environment": env, "secrets": secrets, "setup": setup,
                     "forks": lforks, "tags": tags, "home_prop": home}
    return {"forks": forks, "label": label, "timeout": timeout, "props": props, "legs": out}


def tag_mc(tag):
    m = TAG_RE.search(tag or "")
    return m.group("mc") if m else None


def legs_for(cfg, mc, tag=None):
    """The legs that run for Minecraft `mc` (and, when given, the tag's prefix), in the config's order."""
    return [n for n, leg in cfg["legs"].items() if (not leg["versions"] or mc in leg["versions"])
            and (tag is None or not leg["tags"] or any(tag.startswith(t) for t in leg["tags"]))]


def matrix(cfg, tag):
    """{leg: [{"shard": i, "playtests": [...], "forks": "a/b c/d"}]} for every leg, [] where the leg does not run for
    this version; a leg's own "forks", else the config's."""
    mc = tag_mc(tag)
    if not mc:
        raise Bad(f"{tag!r} is not a release tag ending -mc<version> (or -mc<version>-rN)")
    run = set(legs_for(cfg, mc, tag))
    return mc, {n: ([{"shard": i + 1, "playtests": s, "forks": " ".join(leg["forks"] or cfg["forks"]),
                      "home_prop": leg["home_prop"] or ""}
                     for i, s in enumerate(leg["shards"])] if n in run else [])
                for n, leg in cfg["legs"].items()}


# ── the workflow ─────────────────────────────────────────────────────────────────────────────────────────────────
def leg_job(name, leg):
    """One leg's job, from the template's LEG block: its environment and secrets only when the config gives them."""
    block = TEMPLATE.read_text(encoding="utf-8").split("#LEG-BEGIN\n", 1)[1].split("#LEG-END\n", 1)[0]
    env_line = f"    environment: {leg['environment']}\n" if leg["environment"] else ""
    secret_lines = "".join(f"          {s}: ${{{{ secrets.{s} }}}}\n" for s in leg["secrets"])
    setup = leg["setup"] or ""
    return (block.replace("__LEG__", name).replace("__ENVIRONMENT__\n", env_line)
            .replace("__SECRETS__\n", secret_lines).replace("__SETUP__", setup))


def render(cfg, kit_ref, kit_repo):
    """The workflow for this config, pinned to the kit at `kit_ref`."""
    t = TEMPLATE.read_text(encoding="utf-8")
    head, rest = t.split("#LEG-BEGIN\n", 1)
    tail = rest.split("#LEG-END\n", 1)[1]
    jobs = "".join(leg_job(n, leg) for n, leg in cfg["legs"].items())
    needs = ", ".join(["plan"] + list(cfg["legs"]))
    return ((head + jobs + tail).replace("__KIT_REF__", kit_ref).replace("__KIT_REPO__", kit_repo)
            .replace("__NEEDS__", needs))


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo)] + list(a), capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()


def slug_of(repo):
    url = git(repo, "remote", "get-url", "origin")
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    return m.group(1) if m else None


RECORD_RUNS_GUARD = "fromJSON(needs.plan.outputs.out).runs == 'true'"
NO_LEG_STALE = ("its record job runs for a tag no leg runs for (installed before #413's no-leg skip): such a tag, another "
                "mod's in a repository of several, stores a red record with no legs")
DEAD_TRIGGER_STALE = ("it keeps the `release: prereleased` trigger, which never fires for a Port CI pre-release (#413): "
                      "Port CI's release job dispatches it")


def stale_workflow(wf, cfg):
    """Why an installed playtest-ci.yml is out of date: the record job lacks the no-leg guard, the dead release trigger
    is still there, or -- either way -- the file is not what `install` writes from this kit's template and the config
    at the kit it pins (a template change since, a config changed without reinstalling, a hand edit). -> [reasons]."""
    wf = wf.replace("\r\n", "\n")
    why = []
    if "\n  record:\n" in wf and RECORD_RUNS_GUARD not in wf:
        why.append(NO_LEG_STALE)
    if re.search(r"(?m)^  release:\n", wf):
        why.append(DEAD_TRIGGER_STALE)
    ref = re.search(r"(?m)^  KIT_REF: (\S+)$", wf)
    kit = re.search(r"(?m)^  KIT_REPO: (\S+)$", wf)
    if not (ref and kit) or render(cfg, ref.group(1), kit.group(1)) != wf:
        why.append("it is not what `playtest-ci.py install` writes from this kit's template and the config")
    return why


def cmd_check(a, stale=True):
    repo = pathlib.Path(a.repo)
    p = repo / CONFIG
    if not p.is_file():
        print(f"playtest-ci: no {CONFIG} in {repo}: the repository has not opted in")
        return 2
    cfg = load_config(p.read_text(encoding="utf-8"), slug_of(repo))
    missing = [s for leg in cfg["legs"].values() for sh in leg["shards"] for s in sh if not (repo / s).is_file()]
    missing += [leg["setup"] for leg in cfg["legs"].values() if leg["setup"] and not (repo / leg["setup"]).is_file()]
    for m in missing:
        print(f"playtest-ci: {m}: not in the repository", file=sys.stderr)
    for n, leg in cfg["legs"].items():
        print(f"  leg {n}: {sum(len(s) for s in leg['shards'])} playtest(s) in {len(leg['shards'])} shard(s), "
              f"{'Minecraft ' + ', '.join(leg['versions']) if leg['versions'] else 'every version'}"
              + (f", environment {leg['environment']} ({', '.join(leg['secrets']) or 'no secrets'})"
                 if leg["environment"] else ""))
    wf = repo / WORKFLOW
    if stale and wf.is_file():               # a warning: never the exit code (install reads it, and fixes it)
        for w in stale_workflow(wf.read_text(encoding="utf-8", errors="replace"), cfg):
            print(f"playtest-ci: WARNING: {WORKFLOW} is stale: {w}; reinstall it: python3 tools/playtest-ci.py install "
                  f"--repo {repo.as_posix()}")
    return 1 if missing else 0


def cmd_install(a):
    repo = pathlib.Path(a.repo)
    if cmd_check(a, stale=False) != 0:
        return 2
    cfg = load_config((repo / CONFIG).read_text(encoding="utf-8"), slug_of(repo))
    ref = a.kit_ref or git(ROOT, "rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40}|[A-Za-z0-9._/-]{1,100}", ref or ""):
        raise Bad(f"--kit-ref {ref!r}: a commit or a ref")
    out = repo / WORKFLOW
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(render(cfg, ref, a.kit_repo))
    print(f"playtest-ci: wrote {WORKFLOW} (kit {a.kit_repo}@{ref[:12]})")
    if not a.no_commit:
        subprocess.run(["git", "-C", str(repo), "add", WORKFLOW], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", f"Playtest CI (kit {ref[:12]})"], check=True)
    return 0


# ── one shard, then one record per tag ───────────────────────────────────────────────────────────────────────────
def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def verify_plan(plan, tag):
    """None when some version of the plan installs the release `tag` (real-install's mod `source` names it), else why."""
    for v in plan.get("versions") or []:
        for m in v.get("mods") or []:
            if re.search(rf"\brelease {re.escape(tag)}(?:\s|$)", str(m.get("source") or "")):
                return None
    return f"the plan installs no jar of the release {tag} (a newer pre-release, or the tag is not published yet?)"


def shard_record(out, tag, leg, shard, run_url=None):
    """What one shard ran: per playtest (a folder under `out` holding playtest.py's playtest-report.json) its verdict,
    its steps and every frame's sha256. A playtest named in out/expected.txt with no report is a FAIL ("did not run")."""
    out = pathlib.Path(out)
    expected = [l.strip() for l in (out / "expected.txt").read_text(encoding="utf-8").splitlines() if l.strip()] \
        if (out / "expected.txt").is_file() else []
    rows = {}
    for rj in sorted(out.glob("*/playtest-report.json")):
        d = json.loads(rj.read_text(encoding="utf-8"))
        name = rj.parent.name
        vs = []
        for r in d.get("versions") or []:
            frames = {}
            fd = rj.parent / r["mc"] / "frames"
            for f in sorted(fd.glob("*.png")) if fd.is_dir() else []:
                frames[f.name] = sha256(f)
            vs.append({"mc": r["mc"], "verdict": r.get("verdict"), "detail": r.get("detail", ""),
                       "steps": [{"n": s.get("n"), "name": s.get("name"), "verdict": s.get("verdict")}
                                 for s in r.get("steps") or []],
                       "frames": frames, "video": r.get("video")})
        ok = bool(vs) and all(v["verdict"] == "PASS" for v in vs)
        rows[name] = {"script": d.get("script"), "verdict": "PASS" if ok else "FAIL", "versions": vs}
    for e in expected:
        rows.setdefault(pathlib.PurePosixPath(e).stem, {"script": e, "verdict": "FAIL", "versions": [],
                                                       "detail": "did not run (no report)"})
    return {"schema": 1, "tag": tag, "leg": leg, "shard": int(shard), "run": run_url,
            "playtests": dict(sorted(rows.items()))}


def merge_record(tag, shards, cfg=None, run_url=None, now=None):
    """One record for the tag from its shards. `legs_expected`: what should have run (from the config, when given);
    a leg or shard that should have run and has no shard record makes the record not green."""
    mc = tag_mc(tag)
    legs = {}
    for s in shards:
        if s.get("tag") != tag:
            raise Bad(f"a shard of {s.get('tag')!r} in the record of {tag!r}")
        legs.setdefault(s["leg"], {})[str(s["shard"])] = s["playtests"]
    expected = {}
    if cfg is not None:
        _mc, m = matrix(cfg, tag)
        expected = {n: [str(e["shard"]) for e in rows] for n, rows in m.items() if rows}
    missing = [f"{n} shard {i}" for n, ids in expected.items() for i in ids if i not in legs.get(n, {})]
    failed = [f"{n}/{p}" for n, sh in sorted(legs.items()) for rows in sh.values() for p, r in sorted(rows.items())
              if r.get("verdict") != "PASS"]
    green = not missing and not failed and bool(legs)
    return {"schema": 1, "tag": tag, "mc": mc, "run": run_url,
            "at": (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "green": green, "missing": missing, "failed": failed,
            "legs": {n: dict(sorted(sh.items())) for n, sh in sorted(legs.items())}}


def record_verdict(rec, tag=None):
    """(True, "") when the record is green for `tag`, else (False, why)."""
    if not isinstance(rec, dict) or rec.get("schema") != 1:
        return False, "no playtest record"
    if tag and rec.get("tag") != tag:
        return False, f"the record is for {rec.get('tag')}, not {tag}"
    if rec.get("green"):
        return True, ""
    why = []
    if rec.get("failed"):
        why.append("failed: " + ", ".join(rec["failed"][:6]) + (" ..." if len(rec["failed"]) > 6 else ""))
    if rec.get("missing"):
        why.append("did not run: " + ", ".join(rec["missing"][:6]))
    return False, "; ".join(why) or "not green"


def record_storable(rec):
    """(True, "") when a run's record may replace the stored one: every leg that should have run did, so its verdict is
    about the mod. A leg that never started (an environment that refused the run, a cancelled job, a runner lost) says
    nothing about the mod, so the record is not stored and the last stored verdict stands."""
    if rec.get("missing"):
        return False, "did not run: " + ", ".join(rec["missing"][:6])
    return True, ""


def record_path(tag):
    return f"{RECORD_DIR}/{tag}.json"


KG_TAG_RE = re.compile(rf"^(?P<mod>.+?)-\d[^-]*-mc{MC}(?:-r\d+)?$")


def known_good(rec, tag, now=None):
    """The known-good pointer for the tag's mod (one per mod, not per version: tools/promotion-review.py compares every
    rung with it), or raise Bad when the record is not green for the tag."""
    ok, why = record_verdict(rec, tag)
    if not ok:
        raise Bad(f"{tag} is not a known good: {why}")
    m = KG_TAG_RE.match(tag)
    if not m:
        raise Bad(f"not a release tag (<mod>-<version>-mc<minecraft>): {tag!r}")
    return f"{RECORD_DIR}/known-good/{m.group('mod')}.json", {
        "schema": 1, "tag": tag, "mod": m.group("mod"), "mc": tag_mc(tag), "run": rec.get("run"),
        "at": (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}


# ── commands ─────────────────────────────────────────────────────────────────────────────────────────────────────
def out_lines(path, pairs):
    text = "".join(f"{k}={v}\n" for k, v in pairs)
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
    print(text, end="")


def cmd_matrix(a):
    cfg = load_config(pathlib.Path(a.config).read_text(encoding="utf-8"), a.slug)
    mc, m = matrix(cfg, a.tag)
    pairs = [("mc", mc), ("label", cfg["label"]), ("timeout", cfg["timeout"]),
             ("props", json.dumps(cfg["props"]))]
    for n, rows in m.items():
        pairs.append((f"{n}", json.dumps({"include": rows})))
        pairs.append((f"{n}_runs", "true" if rows else "false"))
    pairs.append(("runs", "true" if any(m.values()) else "false"))      # no leg for this tag: no record job either
    out_lines(os.environ.get("GITHUB_OUTPUT") if a.github_output else None, pairs)
    return 0


def playtest_mod():
    import importlib.util
    spec = importlib.util.spec_from_file_location("playtest_for_ci", ROOT / "tools" / "playtest.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def lint_playtests(cfg, tag, repo):
    """-> (lines, failed): every playtest a leg runs for `tag` (each once, in the config's order), checked as
    `playtest.py run` checks it before it boots the carrier; a missing script is a failure, a warning is not."""
    _mc, m = matrix(cfg, tag)
    names = []
    for rows in m.values():
        for row in rows:
            names += [n for n in row["playtests"] if n not in names]
    pt, lines, failed = playtest_mod(), [], 0
    for n in names:
        f = pathlib.Path(repo) / n
        if not f.is_file():
            lines.append(f"{n}: not found (named in {CONFIG})"); failed += 1; continue
        probs = pt.parse(f.read_text(encoding="utf-8"))["problems"]
        bad = [x for x in probs if not x[1].startswith(("no @intent", "warning:"))]
        lines += [f"{n}:{no}: {msg}" for no, msg in probs]
        lines.append(f"{n}: {'FAIL' if bad else 'OK'}"); failed += bool(bad)
    return lines, failed


def cmd_lint(a):
    cfg = load_config(pathlib.Path(a.config).read_text(encoding="utf-8"), a.slug)
    lines, failed = lint_playtests(cfg, a.tag, a.repo)
    print("\n".join(lines) or f"playtest-ci: no playtest runs for {a.tag}")
    print(f"playtest-ci: lint: {failed} playtest(s) the carrier would refuse" if failed
          else f"playtest-ci: lint: every playtest {a.tag} runs is clean")
    return 1 if failed else 0


def cmd_verify_plan(a):
    why = verify_plan(json.loads(pathlib.Path(a.plan).read_text(encoding="utf-8")), a.tag)
    print(f"playtest-ci: {why}" if why else f"playtest-ci: the plan installs {a.tag}")
    return 1 if why else 0


def cmd_shard(a):
    rec = shard_record(a.out, a.tag, a.leg, a.shard, a.run_url)
    p = pathlib.Path(a.out) / "shard.json"
    p.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    bad = [n for n, r in rec["playtests"].items() if r["verdict"] != "PASS"]
    print(f"playtest-ci: {a.leg} shard {a.shard}: {len(rec['playtests']) - len(bad)}/{len(rec['playtests'])} passed"
          + (f"; failed: {', '.join(bad)}" if bad else ""))
    return 1 if bad else 0


def cmd_record(a):
    shards = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(pathlib.Path(a.shards).rglob("shard.json"))]
    cfg = load_config(pathlib.Path(a.config).read_text(encoding="utf-8"), a.slug) if a.config else None
    rec = merge_record(a.tag, shards, cfg, a.run_url)
    text = json.dumps(rec, indent=2) + "\n"
    if a.out:
        pathlib.Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    ok, why = record_verdict(rec)
    print(f"playtest-ci: {a.tag}: {'GREEN' if ok else 'NOT GREEN -- ' + why}")
    return 0


def cmd_storable(a):
    rec = json.loads(pathlib.Path(a.record).read_text(encoding="utf-8"))
    ok, why = record_storable(rec)
    print("playtest-ci: store the record" if ok else
          f"playtest-ci: an incomplete run ({why}): the stored record is left as it is")
    return 0 if ok else 1


def cmd_known_good(a):
    rec = json.loads(pathlib.Path(a.record).read_text(encoding="utf-8"))
    rel, ptr = known_good(rec, a.tag)
    p = pathlib.Path(a.data_dir) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(ptr, indent=2) + "\n")
    print(f"playtest-ci: {a.tag} is now {ptr['mod']}'s known good ({rel})")
    return 0


def cmd_verdict(a):
    p = pathlib.Path(a.record)
    rec = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
    ok, why = record_verdict(rec, a.tag)
    print("green" if ok else f"not green: {why}")
    return 0 if ok else 1


# ── self-check ───────────────────────────────────────────────────────────────────────────────────────────────────
def self_check():
    import tempfile
    bad = []

    def expect(c, msg):
        if not c:
            bad.append("FAIL: " + msg)

    good = {"schema": 1, "forks": ["o/lib", "o/mod"],
            "legs": {"model-free": {"shards": [["p/01.playtest", "p/02.playtest"], ["p/06.playtest"]]},
                     "companions": {"playtests": ["p/06.playtest"], "versions": ["1.21.8"],
                                    "forks": ["o/companion", "o/mod"]},
                     "real-wish": {"playtests": ["p/05m.playtest"], "versions": ["1.21.8", "26.3"],
                                   "environment": "real-wishes", "secrets": ["SOME_API_KEY"], "setup": "p/setup.ps1"}}}
    cfg = load_config(json.dumps(good))
    expect(cfg["label"] == "mod" and cfg["timeout"] == 1200, f"defaults: the last fork's name, 1200 s: {cfg}")
    mc, m = matrix(cfg, "mod-1.2.3-mc26.3")
    expect(mc == "26.3" and len(m["model-free"]) == 2 and len(m["real-wish"]) == 1, f"26.3 runs both legs: {m}")
    mc, m = matrix(cfg, "mod-1.2.3-mc1.21.10-r2")
    expect(mc == "1.21.10" and m["real-wish"] == [] and m["model-free"][1]["playtests"] == ["p/06.playtest"],
           f"a middle rung runs the model-free leg only: {m}")
    mc, m = matrix(cfg, "mod-1.2.3-mc1.21.8")
    expect(m["companions"][0]["forks"] == "o/companion o/mod" and m["model-free"][0]["forks"] == "o/lib o/mod",
           f"a leg's own forks, else the config's: {m}")
    multi = load_config(json.dumps({"schema": 1, "forks": ["o/mods:alpha"], "legs": {
        "alpha": {"playtests": ["alpha/p/1.playtest"], "tags": ["alpha-"], "home_prop": "examplemod.home"},
        "beta": {"playtests": ["beta/p/1.playtest"], "tags": ["beta-"], "forks": ["o/mods:beta"]}}}))
    mc, m = matrix(multi, "beta-0.1.0-mc1.21.8")
    expect(m["alpha"] == [] and m["beta"][0]["forks"] == "o/mods:beta" and m["beta"][0]["home_prop"] == "",
           f"a repository of several mods runs only the tag's own legs: {m}")
    mc, m = matrix(multi, "alpha-0.1.0-mc1.21.8")
    expect(m["beta"] == [] and m["alpha"][0]["home_prop"] == "examplemod.home", f"the alpha tag's leg: {m}")
    r = merge_record("alpha-0.1.0-mc1.21.8", [{"schema": 1, "tag": "alpha-0.1.0-mc1.21.8", "leg": "alpha",
                                               "shard": 1, "playtests": {"1": {"verdict": "PASS"}}}], multi)
    expect(r["green"], f"the other mod's legs are not expected in its record: {r}")
    for change, want in [({"legs": {"x": {"playtests": ["../up.playtest"]}}}, "relative path"),
                         ({"legs": {"x": {"playtests": ["a.playtest"], "tags": ["a b"]}}}, "tag prefixes"),
                         ({"legs": {"x": {"playtests": ["a.playtest"], "home_prop": "a=b"}}}, "home_prop"),
                         ({"legs": {"x": {"playtests": ["a.playtest"], "secrets": ["K"]}}}, "need an"),
                         ({"legs": {"X y": {"playtests": ["a.playtest"]}}}, "leg name"),
                         ({"legs": {"runs": {"playtests": ["a.playtest"]}}}, "not `runs`"),
                         ({"legs": {"x": {"playtests": ["a.playtest"], "environment": "a\nb"}}}, "environment"),
                         ({"props": ["smokeharness.testmode=x"]}, "props"),
                         ({"forks": ["not a repo"]}, "forks"), ({"schema": 2}, "schema")]:
        try:
            load_config(json.dumps(dict(good, **change)))
            expect(False, f"{change} is refused")
        except Bad as e:
            expect(want in str(e), f"{change} is refused naming {want!r}: {e}")
    wf = render(cfg, "0" * 40, "owner/kit")
    expect("environment: real-wishes" in wf and wf.count("environment:") == 1,
           "only the leg that names an environment gets one")
    expect("SOME_API_KEY: ${{ secrets.SOME_API_KEY }}" in wf and wf.count("secrets.SOME_API_KEY") == 1,
           "a secret reaches only its own leg's job")
    expect("needs: [plan, model-free, companions, real-wish]" in wf and "__" not in wf.replace("__pycache__", ""),
           "every placeholder is filled and the record job waits for every leg")
    expect("ref: " + "0" * 40 in wf and "repository: owner/kit" in wf, "the kit is pinned to a commit")
    expect("runs-on: windows-latest" in wf and "gdigrab" not in wf, "legs run on Windows; the recorder is playtest.py's")
    expect("pull_request" not in wf, "no pull request runs it (secrets, and a fork's code)")
    on = wf.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    expect("  workflow_dispatch:\n" in on and "\n  release:" not in "\n" + on and "github.event.release" not in wf,
           "#413: dispatched (Port CI's release job, or by hand) -- no release trigger, which never fires")
    expect("fromJSON(needs.plan.outputs.out).runs == 'true'" in wf.split("\n  record:\n", 1)[1].split("steps:", 1)[0],
           "a tag no leg runs for stores no record")
    import contextlib
    for tag, want in (("beta-0.1.0-mc1.21.8", "runs=true"), ("gamma-0.1.0-mc1.21.8", "runs=false")):
        with tempfile.TemporaryDirectory() as d:
            cf = pathlib.Path(d) / "c.json"
            cf.write_text(json.dumps({"schema": 1, "forks": ["o/mods:alpha"], "legs": {
                "alpha": {"playtests": ["alpha/p/1.playtest"], "tags": ["alpha-"]},
                "beta": {"playtests": ["beta/p/1.playtest"], "tags": ["beta-"]}}}), encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cmd_matrix(argparse.Namespace(config=str(cf), tag=tag, slug=None, github_output=False))
            expect(want in buf.getvalue().splitlines(), f"matrix {tag}: {want}: {buf.getvalue()}")
    expect("playtest.py explain" in wf, "a failed playtest is explained in the job log, not only in its artifact")
    expect('"$PT_PROPS"' in wf and "PT_PLAN:" in wf, "a leg's setup can add properties read from the install")
    jobs_env = [blk.split("    steps:")[0] for blk in wf.split("runs-on: windows-latest")[1:]]
    expect(all("runner." not in j for j in jobs_env),
           "no job-level env reads the runner context (GitHub refuses the whole workflow file)")
    expect("# play-timeout:" in wf and '"$HOME_PROP=' in wf, "a playtest's own timeout, and a new home per playtest")
    rec_step = wf[wf.index("playtest-ci.py record"):]
    expect("playtest-ci.py storable" in rec_step and rec_step.index("storable") < rec_step.index("git push"),
           "a run in which a leg never started stores no record over the last one")
    py_lists = [l for l in wf.splitlines() if "python -c" in l and "print(" in l]
    expect(py_lists and all("tr -d '\\r'" in l for l in py_lists),
           "every list a leg prints with Windows' Python has its CR stripped before bash reads it")
    plan = {"versions": [{"mc": "26.3", "mods": [{"source": "o/mod release mod-1.2.3-mc26.3 (pre-release)"}]}]}
    expect(verify_plan(plan, "mod-1.2.3-mc26.3") is None and verify_plan(plan, "mod-1.2.4-mc26.3"),
           "the plan must install the tag's own release")
    expect(verify_plan(plan, "mod-1.2.3-mc26.3-r") is not None, "a tag is matched whole")
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        o = d / "out"
        (o / "01" / "26.3" / "frames").mkdir(parents=True)
        (o / "01" / "26.3" / "frames" / "01-step-1-end.png").write_bytes(b"png")
        (o / "01" / "playtest-report.json").write_text(json.dumps({"script": "p/01.playtest", "versions": [
            {"mc": "26.3", "verdict": "PASS", "steps": [{"n": 1, "name": "a", "verdict": "PASS"}], "video": "v.mp4"}]}),
            encoding="utf-8")
        (o / "expected.txt").write_text("p/01.playtest\np/02.playtest\n", encoding="utf-8")
        s1 = shard_record(o, "mod-1.2.3-mc26.3", "model-free", 1, "https://x/run")
        expect(s1["playtests"]["01"]["verdict"] == "PASS"
               and s1["playtests"]["01"]["versions"][0]["frames"]["01-step-1-end.png"] == hashlib.sha256(b"png").hexdigest(),
               f"a shard records each frame's sha256: {s1['playtests'].get('01')}")
        expect(s1["playtests"]["02"]["verdict"] == "FAIL", "a playtest that never reported is a FAIL, not a gap")
        s1["playtests"].pop("02")
        s2 = {"schema": 1, "tag": "mod-1.2.3-mc26.3", "leg": "model-free", "shard": 2,
              "playtests": {"06": {"verdict": "PASS", "versions": []}}}
        now = datetime.datetime(2026, 12, 5, tzinfo=datetime.timezone.utc)
        r = merge_record("mod-1.2.3-mc26.3", [s1, s2], cfg, "https://x/run", now)
        expect(not r["green"] and r["missing"] == ["real-wish shard 1"], f"a leg that should have run did not: {r}")
        expect("companions shard 1" not in r["missing"], "a leg for other versions is not expected")
        s3 = {"schema": 1, "tag": "mod-1.2.3-mc26.3", "leg": "real-wish", "shard": 1,
              "playtests": {"05m": {"verdict": "PASS", "versions": []}}}
        r = merge_record("mod-1.2.3-mc26.3", [s1, s2, s3], cfg, "https://x/run", now)
        expect(r["green"] and record_verdict(r, "mod-1.2.3-mc26.3") == (True, ""), f"every leg green: {r}")
        expect(not record_verdict(r, "mod-1.2.4-mc26.3")[0], "a record of another tag never passes")
        s3["playtests"]["05m"]["verdict"] = "FAIL"
        r = merge_record("mod-1.2.3-mc26.3", [s1, s2, s3], cfg, None, now)
        ok, why = record_verdict(r)
        expect(not ok and "real-wish/05m" in why, f"a failed playtest is named: {why}")
        expect(record_storable(r) == (True, ""), "a run whose legs all ran is stored, red or green")
        r = merge_record("mod-1.2.3-mc26.3", [s1, s2], cfg, None, now)
        ok, why = record_storable(r)
        expect(not ok and "real-wish shard 1" in why, f"a run with a leg that never started is not stored: {why}")
        expect(record_verdict(None) == (False, "no playtest record"), "no record is not green")
        try:
            merge_record("mod-1.2.3-mc26.3", [dict(s2, tag="other-mc26.3")], cfg)
            expect(False, "a shard of another tag is refused")
        except Bad:
            pass
        s3["playtests"]["05m"]["verdict"] = "PASS"
        g = merge_record("mod-1.2.3-mc26.3", [s1, s2, s3], cfg, "https://x/run", now)
        rel, ptr = known_good(g, "mod-1.2.3-mc26.3", now)
        expect(rel == "playtest/known-good/mod.json" and ptr["tag"] == "mod-1.2.3-mc26.3" and ptr["mc"] == "26.3",
               f"a green run's known good is one file per mod: {rel} {ptr}")
        expect(known_good(dict(g, tag="world-a-0.1.9-mc1.21.8"), "world-a-0.1.9-mc1.21.8", now)[0]
               == "playtest/known-good/world-a.json", "a hyphenated mod's known good")
        for rec, tag, what in ((r, "mod-1.2.3-mc26.3", "a red run"), (g, "mod-1.2.4-mc26.3", "another tag's record")):
            try:
                known_good(rec, tag, now)
                expect(False, f"{what} is never a known good")
            except Bad:
                pass
    # #425: an installed playtest-ci.yml older than the template is named stale by `check` (a warning, exit unchanged)
    cur = render(cfg, "0123456789abcdef0123456789abcdef01234567", "o/kit")
    expect(stale_workflow(cur, cfg) == [] and stale_workflow(cur.replace("\n", "\r\n"), cfg) == [],
           "a workflow install writes, at its own kit, is current (CRLF too)")
    old_wf = (cur.replace(" && " + RECORD_RUNS_GUARD, "")
              .replace("\non:\n", "\non:\n  release:\n    types: [prereleased]\n", 1))
    got = stale_workflow(old_wf, cfg)
    expect(NO_LEG_STALE in got and DEAD_TRIGGER_STALE in got and len(got) == 3,
           f"a workflow installed before #413 is stale, with its reasons: {got}")
    other = load_config(json.dumps(dict(good, legs=dict(good["legs"], extra={"playtests": ["p/07.playtest"]}))))
    expect(len(stale_workflow(cur, other)) == 1, "a leg added to the config since the install is stale")
    with tempfile.TemporaryDirectory() as d:
        rp = pathlib.Path(d).resolve()
        (rp / ".github/workflows").mkdir(parents=True)
        (rp / CONFIG).write_text(json.dumps(good), encoding="utf-8")
        for f_ in ("p/01.playtest", "p/02.playtest", "p/06.playtest", "p/05m.playtest", "p/setup.ps1"):
            (rp / f_).parent.mkdir(parents=True, exist_ok=True)
            (rp / f_).write_text("x\n", encoding="utf-8")
        (rp / WORKFLOW).write_text(old_wf, encoding="utf-8")
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_check(argparse.Namespace(repo=str(rp)))
        expect(rc == 0 and "WARNING: .github/workflows/playtest-ci.yml is stale" in buf.getvalue()
               and "install --repo" in buf.getvalue(), f"check warns, exit 0: {rc} {buf.getvalue()}")
        (rp / WORKFLOW).write_text(cur, encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_check(argparse.Namespace(repo=str(rp)))
        expect(rc == 0 and "WARNING" not in buf.getvalue(), f"a current workflow: no warning: {buf.getvalue()}")
    tpl = TEMPLATE.read_text(encoding="utf-8")
    expect("known_good:" in tpl and "promotion-review.py pack" in tpl and "gh release upload \"$TAG\"" in tpl
           and "playtest-ci.py\" known-good" in tpl and "continue-on-error: true" in tpl,
           "the workflow packs the screenshots onto the release and writes a green known_good run's pointer")
    # #426: the plan job lints the scripts this tag runs before any game is installed
    expect("playtest-ci.py lint --config repo/.github/playtest-ci.json" in tpl
           and tpl.index("playtest-ci.py lint") < tpl.index("#LEG-BEGIN"),
           "the plan job lints the tag's playtests, before any leg installs a game")
    with tempfile.TemporaryDirectory() as d:
        rp = pathlib.Path(d)
        (rp / "p").mkdir()
        (rp / "p/01.playtest").write_text("@intent x\n@step a\nsay hi\n", encoding="utf-8")
        (rp / "p/02.playtest").write_text("@intent x\n@step a\n@frobnicate\n", encoding="utf-8")
        (rp / "p/06.playtest").write_text("@intent x\n@step a\nsay go\n@expect chat go\n@wait 2s\n"
                                          "@assert execute if entity @s\n", encoding="utf-8")
        lines, failed = lint_playtests(cfg, "mod-1.2.3-mc1.21.10", d)
        expect(failed == 1 and "p/02.playtest:3: unknown directive @frobnicate" in "\n".join(lines)
               and "p/02.playtest: FAIL" in lines and "p/01.playtest: OK" in lines and "p/06.playtest: OK" in lines
               and any(x.startswith("p/06.playtest:6: warning:") for x in lines)
               and not any("05m" in x for x in lines),
               f"the tag's own legs' scripts are linted; a refused one fails, a warning does not: {lines}")
        lines, failed = lint_playtests(cfg, "mod-1.2.3-mc26.3", d)
        expect(failed == 2 and "p/05m.playtest: not found (named in .github/playtest-ci.json)" in lines,
               f"a playtest the config names that is not there fails: {lines}")
        (rp / "p/02.playtest").write_text("@intent x\n@step a\nsay ok\n", encoding="utf-8")
        expect(lint_playtests(cfg, "mod-1.2.3-mc1.21.10", d)[1] == 0, "clean scripts pass")
    print("\n".join(bad) or "self-check: OK")
    return 1 if bad else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--self-check"]:
        return self_check()
    ap = argparse.ArgumentParser(prog="playtest-ci", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("install")
    s.add_argument("--repo", required=True)
    s.add_argument("--kit-ref", help="the kit commit the workflow runs (default: this checkout's HEAD)")
    s.add_argument("--kit-repo", default="jivinstev/mc-mod-version-upgrade")
    s.add_argument("--no-commit", action="store_true")
    s = sub.add_parser("check")
    s.add_argument("--repo", required=True)
    s = sub.add_parser("matrix")
    s.add_argument("--config", required=True)
    s.add_argument("--tag", required=True)
    s.add_argument("--slug")
    s.add_argument("--github-output", action="store_true", help="also append to $GITHUB_OUTPUT")
    s = sub.add_parser("verify-plan")
    s.add_argument("--plan", required=True)
    s.add_argument("--tag", required=True)
    s = sub.add_parser("lint")
    s.add_argument("--config", required=True)
    s.add_argument("--tag", required=True)
    s.add_argument("--repo", required=True, help="the checkout the config's playtest paths are relative to")
    s.add_argument("--slug")
    s = sub.add_parser("shard")
    for k in ("--out", "--tag", "--leg", "--shard"):
        s.add_argument(k, required=True)
    s.add_argument("--run-url")
    s = sub.add_parser("record")
    s.add_argument("--tag", required=True)
    s.add_argument("--shards", required=True)
    s.add_argument("--config")
    s.add_argument("--slug")
    s.add_argument("--run-url")
    s.add_argument("--out")
    s = sub.add_parser("storable")
    s.add_argument("--record", required=True)
    s = sub.add_parser("known-good")
    s.add_argument("--record", required=True)
    s.add_argument("--tag", required=True)
    s.add_argument("--data-dir", required=True)
    s = sub.add_parser("verdict")
    s.add_argument("--record", required=True)
    s.add_argument("--tag")
    a = ap.parse_args(argv)
    try:
        return {"install": cmd_install, "check": cmd_check, "matrix": cmd_matrix, "verify-plan": cmd_verify_plan, "lint": cmd_lint,
                "shard": cmd_shard, "record": cmd_record, "storable": cmd_storable,
                "verdict": cmd_verdict, "known-good": cmd_known_good}[a.cmd](a)
    except Bad as e:
        print(f"playtest-ci: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
