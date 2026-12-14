#!/usr/bin/env python3
"""Run a playtest -- a script of Minecraft commands and `@` directives -- in the REAL client of each installed
Minecraft version, grade every step, and write a report with key frames (and, optionally, a screen recording).

    python3 tools/playtest.py run SCRIPT.playtest [--plan PLAN] [--mc 1.21.1 ...] [--video] [--report DIR]
                                                  [--carrier-jar [MC=]JAR | --carrier-dir DIR] [--timeout 900]
                                                  [--prop K=V ...]
    python3 tools/playtest.py lint SCRIPT.playtest [--jar JAR ...]   # syntax and directives; with --jar, every
                                                              # <ns>:<id> the script names must exist in the jars
    python3 tools/playtest.py inventory --jar JAR [--jar JAR ...] [--json]   # what the mod registers: entities,
                                                              # items, sounds, subtitles and other lang keys, data files
    python3 tools/playtest.py explain RUN_DIR [--mc MC]       # one failed run, compact, for playtest-debug
    python3 tools/playtest.py --self-check
    python3 tools/playtest.py --video-check [OUT]               # record the screen 3 s with the recorder --video uses

The engine is the Gate C carrier (templates/smoke-harness, mod id smokeharness, built per version by
.github/workflows/gatec-carrier.yml) in its `playtest` mode: `-Dsmokeharness.testmode=playtest
-Dsmokeharness.playtest=<script> -Dsmokeharness.playtest.out=<dir>`. The instances are tools/real-install.py's
(`plan` + `install --with-carrier`): one game directory per Minecraft version, never the player's own. Each version
runs alone, one after another, through real-install's launch (the Launcher's command, the version's Java).

Script format: tools/playtest-lint.py's docstring is the grammar (the carrier runs it; `lint` here checks it with
playtest-lint's checker, then adds what needs the mod: --jar ids, --forbid ids, a missing @intent). In short:
Minecraft commands, one per line, plus @intent @step @assert @wait @aim @key @click @expect (incl. @expect command)
@shot @fight @mine @goto @repeat @allow @world @continue-on-fail @end.
Output per version: <report>/<mc>/ with stdout/stderr/latest.log, playtest-result.json and the frames; then
<report>/report.md and report.html (frames embedded by relative path) for the run. Standard library only; macOS
recordings are of the game window (tools/window-record.swift, compiled once with swiftc; works behind a locked
screen), else the system's `screencapture`; Windows and Linux recordings are ffmpeg's (gdigrab of the desktop, x11grab
of DISPLAY), an .mp4.
"""
import argparse, datetime, html, importlib.util, json, os, pathlib, re, shutil, signal, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
RI_PATH = ROOT / "tools" / "real-install.py"
STEP_LINE = re.compile(r"PLAYTEST: STEP (\d+) (.*?): (PASS|FAIL|SKIPPED)\b(?:\s*--\s*(.*))?")
VERDICT_LINE = re.compile(r"PLAYTEST: (PASS|FAIL)\b\s*--\s*(.*)")


def ri():
    spec = importlib.util.spec_from_file_location("real_install", RI_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ── the script ───────────────────────────────────────────────────────────────────────────────────────────────────
def grammar():
    """tools/playtest-lint.py: the carrier's grammar, checked without Minecraft (one grammar, one checker)."""
    spec = importlib.util.spec_from_file_location("playtest_lint", ROOT / "tools" / "playtest-lint.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def parse(text):
    """-> {"intent", "steps": [{"n", "name", "lines": [(lineno, text)]}], "problems": [(lineno, msg)]}, the steps
    numbered as the carrier numbers them (1..n; lines before any @step form step "main"). The syntax problems are
    playtest-lint's; a script with no @intent is a problem here too (playtest-debug judges a failure by it)."""
    out = {"intent": "", "steps": [], "problems": list(grammar().lint(text)[0])}
    cur = None
    for no, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        word, _, rest = line[1:].partition(" ") if line.startswith("@") else ("", "", "")
        if word == "intent" and cur is None:
            out["intent"] = rest.strip()
        elif word == "step":
            cur = {"n": len(out["steps"]) + 1, "name": rest.strip(), "lines": []}
            out["steps"].append(cur)
        elif word == "end":
            break
        elif word in ("world", "continue-on-fail") or (word == "allow" and cur is None):
            continue
        else:
            if cur is None:
                cur = {"n": len(out["steps"]) + 1, "name": "main", "lines": []}
                out["steps"].append(cur)
            cur["lines"].append((no, line[1:] if line.startswith("/") else line))
    if not out["intent"]:
        out["problems"].append((0, "no @intent: say what the script proves (playtest-debug judges a failure by it)"))
    return out


# ── what a mod registers (the vocabulary a script can name) ──────────────────────────────────────────────────────────
def inventory(jars):
    """From the jars alone (no decompiling): per namespace, the entity and item/block ids (from their lang keys), the
    sound events (sounds.json), every other lang key grouped by its first segment (subtitles, boss lines, chat
    messages, ...) and the data files by folder (loot tables, advancements, recipes, ...)."""
    import zipfile
    inv, adv, lang = {}, {}, {}
    for jar in jars:
        with zipfile.ZipFile(jar) as z:
            for n in z.namelist():
                parts = n.split("/")
                if len(parts) < 3 or parts[0] not in ("assets", "data") or n.endswith("/"):
                    continue
                ns = parts[1]
                if ns in ("minecraft", "c", "neoforge", "forge"):
                    continue
                d = inv.setdefault(ns, {"entities": set(), "items": set(), "blocks": set(), "sounds": set(),
                                        "other_ids": set(), "lang": {}, "data": {}})
                if parts[0] == "assets" and parts[2] == "sounds.json":
                    try:
                        d["sounds"] |= set(json.loads(z.read(n).decode("utf-8")))
                    except ValueError:
                        pass
                elif parts[0] == "assets" and parts[2] == "lang" and parts[-1] == "en_us.json":
                    try:
                        keys = json.loads(z.read(n).decode("utf-8"))
                    except ValueError:
                        continue
                    lang.update(keys)
                    for k in keys:
                        seg = k.split(".")
                        if len(seg) >= 3 and seg[1] == ns and seg[0] in ("entity", "item", "block"):
                            d[{"entity": "entities", "item": "items", "block": "blocks"}[seg[0]]].add(seg[2])
                        else:
                            d["lang"].setdefault(seg[0], []).append(k)
                            if len(seg) == 3 and seg[1] == ns and seg[0] in ("attribute", "effect", "enchantment"):
                                d["other_ids"].add(seg[2])      # /attribute, /effect and /enchant take these ids
                elif parts[0] == "data" and len(parts) >= 4:
                    d["data"].setdefault(parts[2], []).append("/".join(parts[3:]).rsplit(".", 1)[0])
                    if parts[2] in ("advancement", "advancements") and n.endswith(".json"):
                        try:
                            a = json.loads(z.read(n).decode("utf-8"))
                        except ValueError:
                            continue
                        title = ((a.get("display") or {}).get("title") or {})
                        adv[f"{ns}:" + "/".join(parts[3:])[:-5]] = {
                            "parent": a.get("parent"),
                            "title": title.get("translate") if isinstance(title, dict) else title,
                            "triggers": sorted({(c or {}).get("trigger", "?") for c in (a.get("criteria") or {}).values()})}
    out = {ns: {k: sorted(v) if isinstance(v, set) else {g: sorted(x) for g, x in sorted(v.items())}
                for k, v in d.items()} for ns, d in sorted(inv.items())}
    for ns in out:
        out[ns]["progression"] = progression({k: v for k, v in adv.items() if k.startswith(ns + ":")}, lang)
    return out


def progression(adv, lang):
    """A mod's story, read from its advancement tree: each advancement's chain of parents, longest first. An advancement
    the game cannot grant by itself (trigger minecraft:impossible) is granted by the mod's code -- a quest handler's
    stage. A long chain of those is a story to play through; none means a mod of parts (items, mobs) with no journey."""
    def chain(a):
        seen, c = set(), [a]
        while adv.get(c[-1], {}).get("parent") in adv and c[-1] not in seen:
            seen.add(c[-1])
            c.append(adv[c[-1]]["parent"])
        return c[::-1]
    leaves = [a for a in adv if not any(v.get("parent") == a for v in adv.values())]
    chains = sorted((chain(a) for a in leaves), key=lambda c: (-len(c), c))
    coded = sorted(a for a, v in adv.items() if "minecraft:impossible" in v["triggers"])
    title = lambda a: lang.get(adv[a].get("title") or "", a.split(":", 1)[1])
    return {"advancements": len(adv), "granted_by_code": coded,
            "chains": [[{"id": a, "title": title(a), "by_code": a in coded} for a in c] for c in chains[:12]],
            "story": bool(coded) and bool(chains) and len(chains[0]) >= 4}


ID_REF = re.compile(r"\b([a-z0-9_.-]+):([a-z0-9_./-]+)")


def unknown_ids(parsed, inv):
    """Every <ns>:<id> in the script whose namespace is the mod's, but which the mod does not register."""
    known = {}
    for ns, d in inv.items():
        known[ns] = set(d["entities"]) | set(d["items"]) | set(d["blocks"]) | set(d["sounds"]) | set(d["other_ids"])
        for g, files in d["data"].items():
            known[ns] |= set(files)
            if g == "worldgen":     # worldgen/structure/<id>: a jigsaw structure's own id (its templates live elsewhere)
                known[ns] |= {f.split("/", 1)[1] for f in files if f.startswith(("structure/", "structure_set/"))}
    out = []
    for s in parsed["steps"]:
        for no, line in s["lines"]:
            for ns, ident in ID_REF.findall(line):
                if ns in known and ident not in known[ns]:
                    out.append((no, f"{ns}:{ident} is not registered by the mod (playtest.py inventory lists what is)"))
    return out


def forbidden(parsed, ids):
    """Lines naming an id the plan rules out (a debug entity, a creative-only test item): never summoned or given."""
    out = []
    for s in parsed["steps"]:
        for no, line in s["lines"]:
            for f in ids:
                if re.search(r"(?<![\w:])" + re.escape(f) + r"(?![\w/])", line):
                    out.append((no, f"{f} is forbidden by the plan (--forbid)"))
    return out


# ── one version ──────────────────────────────────────────────────────────────────────────────────────────────────
WINDOW_RECORD_SRC = ROOT / "tools" / "window-record.swift"


def window_recorder(plat):
    """The game-window recorder (tools/window-record.swift, ScreenCaptureKit), compiled once with swiftc and cached
    by the source's hash under ~/.mmvu/bin. None off macOS, without swiftc, or when it does not compile: the run then
    falls back to `screencapture`. Why it comes first: `screencapture -v` records the DISPLAY, so a locked or asleep
    screen records the lock screen (measured: an all-black file behind a locked Mac), while a one-window stream
    gets the game's own pixels behind the lock as long as the display stays awake."""
    if plat.os_name != "osx" or not WINDOW_RECORD_SRC.is_file() or not shutil.which("swiftc"):
        return None
    import hashlib
    tag = hashlib.sha256(WINDOW_RECORD_SRC.read_bytes()).hexdigest()[:12]
    exe = pathlib.Path(os.environ.get("MMVU_HOME", pathlib.Path.home() / ".mmvu")) / "bin" / f"window-record-{tag}"
    if not exe.is_file():
        exe.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["swiftc", "-O", "-swift-version", "5", "-o", str(exe), str(WINDOW_RECORD_SRC)],
                           capture_output=True, text=True, encoding="utf-8")
        if r.returncode != 0 or not exe.is_file():
            print(f"--video: tools/window-record.swift did not compile, using screencapture: "
                  f"{(r.stderr or '').strip().splitlines()[-1:] }", file=sys.stderr)
            return None
    return exe


WINDOW_RC = {3: "the game's window never appeared", 4: "macOS refused the capture (Screen Recording permission)",
             5: "no frame arrived (the display asleep?)"}


class Recorder:
    """The game while it runs. First choice: the game WINDOW alone (window_recorder: works behind a locked screen,
    and the recording holds nothing but the game). Fallback: the whole screen with macOS's `screencapture -v`. Both
    are stopped with SIGINT so the file is finalised. Anywhere else, or when macOS refuses (Screen Recording not
    granted), it says so and the run goes on with the key frames alone."""
    def __init__(self, path, plat, wait=900, window=None, env=None):
        self.path, self.proc, self.note, self.wait, self.window = pathlib.Path(path), None, None, wait, window
        self.kind = "window" if window else "screen"
        self.ffmpeg = None
        if plat.os_name in ("windows", "linux"):
            self.path = self.path.with_suffix(".mp4")
            self.ffmpeg = ffmpeg_argv(plat.os_name, self.path, os.environ if env is None else env)
            if not self.ffmpeg:
                self.note = ("no recording: ffmpeg is not on PATH" if not shutil.which("ffmpeg")
                             else "no recording: no X display (DISPLAY is not set)") + " (key frames are still taken)"
        elif not window and (plat.os_name != "osx" or not shutil.which("screencapture")):
            self.note = "no recording: only macOS, Windows and Linux are supported (key frames are still taken)"

    def __enter__(self):
        if self.note is None:
            if self.ffmpeg:
                # stdin is how ffmpeg is told to stop ("q"), on Windows as elsewhere: a console child gets no SIGINT
                self.proc = subprocess.Popen(self.ffmpeg, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.PIPE)
                return self
            argv = ([str(self.window), "--out", str(self.path), "--wait", str(int(self.wait))] if self.window
                    else ["screencapture", "-v", "-C", str(self.path)])
            self.proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        return self

    def __exit__(self, *exc):
        if self.proc is None:
            return False
        if self.proc.poll() is None:
            if self.ffmpeg:
                try:
                    self.proc.stdin.write(b"q")
                    self.proc.stdin.close()
                except OSError:
                    pass
            else:
                self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(10)
        err = (self.proc.stderr.read() or b"").decode("utf-8", "replace") if self.proc.stderr else ""
        if self.ffmpeg:
            if not self.path.is_file() or self.path.stat().st_size == 0:
                self.note = f"no recording: ffmpeg wrote nothing (exit {self.proc.returncode}: {err.strip()[-200:]})"
            return False
        if not self.path.is_file() or self.path.stat().st_size == 0:
            why = WINDOW_RC.get(self.proc.returncode) if self.window else None
            if why and self.proc.returncode != 4:
                self.note = f"no recording: {why} ({err.strip()[-160:]})"
            else:
                self.note = ("no recording: " + video_help(responsible_app()) + (f" ({err.strip()[-160:]})" if err.strip() else ""))
        return False


VIDEO_FPS = 15
VIDEO_WIDTH = 1280


def ffmpeg_argv(os_name, path, env):
    """The ffmpeg command that records the screen to `path` (H.264, VIDEO_WIDTH wide, VIDEO_FPS): Windows' desktop
    through gdigrab, Linux's X display (DISPLAY, e.g. an Xvfb's) through x11grab. The whole screen, not the game's
    window: the window does not exist yet when recording starts, its title changes per version, and on a CI runner
    the game is all that is on the screen. None when ffmpeg is not on PATH, or on Linux with no DISPLAY."""
    ff = shutil.which("ffmpeg")
    if not ff:
        return None
    if os_name == "windows":
        src = ["-f", "gdigrab", "-draw_mouse", "0", "-framerate", str(VIDEO_FPS), "-i", "desktop"]
    elif os_name == "linux":
        display = (env or {}).get("DISPLAY")
        if not display:
            return None
        src = ["-f", "x11grab", "-draw_mouse", "0", "-framerate", str(VIDEO_FPS), "-i", display]
    else:
        return None
    return ([ff, "-hide_banner", "-loglevel", "error", "-y"] + src
            + ["-vf", f"scale={VIDEO_WIDTH}:-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)])


def responsible_app():
    """The outermost .app bundle above this process (Terminal, iTerm, Claude, an IDE): macOS grants Screen Recording to
    that app, not to python3 or screencapture, and a command-line child never gets a prompt of its own."""
    app, pid = None, os.getpid()
    for _ in range(30):
        r = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True, encoding="utf-8")
        parts = r.stdout.strip().split(None, 1)
        if len(parts) < 2:
            break
        ppid, comm = parts
        m = re.search(r"([^/]+\.app)/Contents/", comm)
        if m:
            app = m.group(1)
        if ppid in ("0", "1") or ppid == str(pid):
            break
        pid = int(ppid)
    return app


def recording_allowed(scratch, window=None):
    """Can this process capture the screen? With the window recorder: its --list (exit 4 when refused). Otherwise one
    silent still (screencapture -x): without the permission it fails at once with "could not create image from
    display" -- the same refusal a recording gets, measured."""
    if window:
        return subprocess.run([str(window), "--list"], capture_output=True).returncode == 0
    shot = pathlib.Path(scratch) / ".playtest-preflight.png"
    r = subprocess.run(["screencapture", "-x", str(shot)], capture_output=True, text=True, encoding="utf-8")
    ok = r.returncode == 0 and shot.is_file() and shot.stat().st_size > 0
    if shot.is_file():
        shot.unlink()
    return ok


def video_help(app):
    who = app or "the app you run this from (Terminal, iTerm, Claude, your IDE)"
    return (f"--video: macOS does not allow screen recording for {who}. Open System Settings > Privacy & Security > "
            f"Screen & System Audio Recording, turn {who} on (add it with + if it is not listed), then quit and reopen "
            f"{who} -- macOS applies the change only to a fresh start. Until then the run goes on with key frames only.")


def run_version(R, plan, v, script, out, a, plat, log):
    mcdir = pathlib.Path(plan["minecraft_dir"])
    inst = pathlib.Path(v["instance"])
    res = {"mc": v["mc"], "neoforge": v.get("neoforge"), "verdict": "FAIL", "detail": "", "steps": [], "out": str(out),
           "video": None, "notes": []}
    if not (inst / R.MARK).is_file():
        res["detail"] = "the instance is not installed (real-install.py install --with-carrier)"
        return res
    vid = v.get("version_id") or R.IP.neoforge_installed(mcdir, v["neoforge"] or "0.0.0")
    vid = vid if (vid or "").startswith("neoforge-") else f"neoforge-{vid}" if vid else None
    java = R.java_exe(mcdir, v["java_component"], plat)
    carrier = carrier_jar(v, inst, a)
    if not vid or not java or not carrier:
        res["detail"] = ("NeoForge is not installed" if not vid else "no Java for it" if not java else
                         "no Gate C carrier in the instance (install --with-carrier, or --carrier-jar/--carrier-dir)")
        return res
    frames = out / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    props = {"smokeharness.boottest": "true", "smokeharness.testmode": "playtest",
             "smokeharness.playtest": str(pathlib.Path(script).resolve()), "smokeharness.playtest.out": str(frames),
             "smokeharness.namespaces": ",".join(v.get("modids_under_test") or [])}
    for kv in getattr(a, "prop", None) or []:        # --prop K=V: the mod's own switches (its home folder, a flag)
        k, _, val = kv.partition("=")
        if k.startswith("smokeharness."):
            res["detail"] = f"--prop {k}: the carrier's own properties are set by this tool"
            return res
        props[k] = val
    argv, missing = R.build_launch(mcdir, vid, inst, plat, java, props, a.xmx)
    if missing:
        res["detail"] = f"{len(missing)} missing file(s), e.g. {missing[0]} (real-install.py install)"
        return res
    done = lambda t: bool(VERDICT_LINE.search(t)) or bool(R.FATAL_LOG.search(t))
    log(f"Minecraft {v['mc']} [{vid}]: playtest {pathlib.Path(script).name} (timeout {a.timeout}s)", flush=True)
    rec = Recorder(out / f"playtest-{v['mc']}.mov", plat, wait=a.timeout, window=getattr(a, "window_rec", None)) if a.video else None
    if rec:
        with rec:
            text, err, crash, secs, rc = R.run_once(argv, inst, out, a.timeout, done, plat)
        if rec.note:
            res["notes"].append(rec.note)
        elif rec.path.is_file():
            res["video"] = rec.path.name
    else:
        text, err, crash, secs, rc = R.run_once(argv, inst, out, a.timeout, done, plat)
    res["seconds"] = secs
    data = {}
    rj = frames / "playtest-result.json"
    if rj.is_file():
        try:
            data = json.loads(rj.read_text(encoding="utf-8"))
        except ValueError:
            res["notes"].append("playtest-result.json did not parse")
    res["steps"] = data.get("steps") or [{"n": int(m.group(1)), "name": m.group(2), "verdict": m.group(3),
                                           "detail": m.group(4) or ""} for m in STEP_LINE.finditer(text)]
    res["events"] = data.get("events", [])
    m = VERDICT_LINE.search(text)
    if m:
        res["verdict"], res["detail"] = m.group(1), m.group(2).strip()
    elif crash:
        res["detail"] = f"the game crashed ({crash}) before the playtest finished"
    elif "glfwGetPrimaryMonitor failed" in text + err:
        # measured: the display slept between two runs -- the game never opened a window; not the mod, not the script
        res["detail"] = ("the display was asleep or the screen locked (glfwGetPrimaryMonitor failed): keep the screen "
                         "awake and unlocked, and run it again")
    else:
        res["detail"] = (R.native_crash(err + "\n" + text) or
                         (f"no verdict within {a.timeout}s" if secs >= a.timeout else f"the game exited ({rc}) before a verdict"))
    return res


def carrier_jar(v, inst, a):
    """The carrier in the instance's mods/, replaced first by --carrier-jar / --carrier-dir when given (a CI-built jar
    before its release exists)."""
    mods = inst / "mods"
    src = None
    for spec in a.carrier_jar or []:
        mc, _, path = spec.rpartition("=") if "=" in spec else ("", "", spec)
        if not mc or mc == v["mc"]:
            src = pathlib.Path(path)
    if a.carrier_dir:
        hits = sorted(pathlib.Path(a.carrier_dir).rglob(f"gatec-carrier-{v['mc']}.jar"))
        src = hits[0] if hits else src
    if src:
        for old in mods.glob("gatec-carrier-*.jar"):
            old.unlink()
        shutil.copyfile(src, mods / src.name)
    hits = sorted(mods.glob("gatec-carrier-*.jar"))
    return hits[0] if hits else None


# ── the report ───────────────────────────────────────────────────────────────────────────────────────────────────
def write_report(rep, script, parsed, results):
    rep.mkdir(parents=True, exist_ok=True)
    (rep / "playtest-report.json").write_text(json.dumps({"script": str(script), "intent": parsed["intent"],
                                                          "versions": results}, indent=2), encoding="utf-8")
    ok = all(r["verdict"] == "PASS" for r in results) and results
    md = [f"# Playtest: {pathlib.Path(script).name}", "", f"**Intent:** {parsed['intent']}", "",
          f"**Result: {'PASS' if ok else 'FAIL'}** -- {sum(r['verdict'] == 'PASS' for r in results)} of "
          f"{len(results)} version(s) passed", "", "| Minecraft | NeoForge | Result | Detail |", "|---|---|---|---|"]
    md += [f"| {r['mc']} | {r.get('neoforge')} | {r['verdict']} | {r['detail']} |" for r in results]
    for r in results:
        md += ["", f"## {r['mc']}: {r['verdict']}", ""]
        md += [f"- step {s.get('n')} **{s.get('name')}**: {s.get('verdict')} -- {s.get('detail', '')}" for s in r["steps"]]
        md += [f"- note: {n}" for n in r.get("notes", [])]
        if r.get("video"):
            md.append(f"- recording: `{r['mc']}/{r['video']}`")
    (rep / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (rep / "report.html").write_text(render_html(script, parsed, results, ok), encoding="utf-8")
    return ok


def render_html(script, parsed, results, ok):
    e = html.escape
    rows = "".join(f"<tr><td>{e(r['mc'])}</td><td>{e(str(r.get('neoforge')))}</td><td class='{r['verdict'].lower()}'>"
                   f"{e(r['verdict'])}</td><td>{e(r['detail'])}</td></tr>" for r in results)
    secs = []
    for r in results:
        steps = ""
        for s in r["steps"]:
            shots = "".join(f"<figure><img loading='lazy' src='{e(r['mc'])}/frames/{e(f)}' alt='{e(f)}'>"
                            f"<figcaption>{e(f)}</figcaption></figure>" for f in s.get("shots", []))
            steps += (f"<details{' open' if s.get('verdict') == 'FAIL' else ''}><summary><span class='{str(s.get('verdict')).lower()}'>"
                      f"{e(str(s.get('verdict')))}</span> step {e(str(s.get('n')))}: {e(str(s.get('name')))}</summary>"
                      f"<p>{e(str(s.get('detail', '')))}</p><div class='shots'>{shots}</div></details>")
        notes = "".join(f"<p class='note'>{e(n)}</p>" for n in r.get("notes", []))
        vid = f"<p>Recording: <code>{e(r['mc'])}/{e(r['video'])}</code></p>" if r.get("video") else ""
        secs.append(f"<section><h2>{e(r['mc'])} <span class='{r['verdict'].lower()}'>{e(r['verdict'])}</span></h2>"
                    f"{notes}{vid}{steps}</section>")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Playtest report</title><style>
:root{{--bg:#fff;--fg:#1b1b1f;--muted:#5d5d66;--line:#dedee3;--pass:#13795b;--fail:#b3261e}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{--bg:#141417;--fg:#ececf1;--muted:#a3a3ad;--line:#2c2c33;--pass:#4cc38a;--fail:#ff8a80}}}}
:root[data-theme="dark"]{{--bg:#141417;--fg:#ececf1;--muted:#a3a3ad;--line:#2c2c33;--pass:#4cc38a;--fail:#ff8a80}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;margin:0 auto;max-width:1100px;padding:24px 16px}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left}}
.pass{{color:var(--pass);font-weight:600}}.fail{{color:var(--fail);font-weight:600}}.note{{color:var(--muted)}}
details{{border:1px solid var(--line);border-radius:8px;margin:8px 0;padding:8px 12px}}summary{{cursor:pointer}}
.shots{{display:grid;gap:8px;grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}}
figure{{margin:0}}img{{border-radius:6px;max-width:100%}}figcaption{{color:var(--muted);font-size:12px}}
</style></head><body><h1>Playtest: {e(pathlib.Path(script).name)}</h1><p><strong>Intent:</strong> {e(parsed['intent'])}</p>
<p class="{'pass' if ok else 'fail'}">Result: {'PASS' if ok else 'FAIL'}: {sum(r['verdict'] == 'PASS' for r in results)} of {len(results)} version(s) passed</p>
<table><tr><th>Minecraft</th><th>NeoForge</th><th>Result</th><th>Detail</th></tr>{rows}</table>{''.join(secs)}</body></html>
"""


def explain(run_dir, mc=None):
    """The one failed version of a run, compact: intent, the failing step's lines and observations, and the logs' tails
    -- what playtest-debug reads."""
    rep = json.loads((pathlib.Path(run_dir) / "playtest-report.json").read_text(encoding="utf-8"))
    cands = [v for v in rep["versions"] if (mc is None or v["mc"] == mc) and v["verdict"] != "PASS"]
    if not cands:
        return {"intent": rep["intent"], "failed": None}
    v = cands[0]
    out = pathlib.Path(v["out"])
    fail = next((s for s in v["steps"] if s.get("verdict") == "FAIL"), None)
    tail = lambda p, n: "\n".join(p.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]) if p.is_file() else ""
    return {"intent": rep["intent"], "script": rep["script"], "mc": v["mc"], "neoforge": v.get("neoforge"),
            "verdict": v["verdict"], "detail": v["detail"], "failed_step": fail,
            "steps": [{k: s.get(k) for k in ("n", "name", "verdict", "detail")} for s in v["steps"]],
            "events": v.get("events", []), "notes": v.get("notes", []),
            "latest_log_tail": tail(out / "latest.log", 60), "stderr_tail": tail(out / "stderr.log", 30),
            "frames": sorted(p.name for p in (out / "frames").glob("*.png")) if (out / "frames").is_dir() else []}


# ── CLI ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def load_plan(a):
    if a.plan:
        p = pathlib.Path(a.plan)
    else:
        cands = sorted((pathlib.Path.home() / ".mmvu" / "real-install").glob("*/plan.json"))
        if len(cands) != 1:
            raise SystemExit("playtest: pass --plan (real-install.py's plan.json): "
                             + (f"{len(cands)} plans found" if cands else "none found -- run real-install.py plan/install first"))
        p = cands[0]
    plan = json.loads(p.read_text(encoding="utf-8"))
    if a.mc:
        unknown = [m for m in a.mc if m not in {v["mc"] for v in plan["versions"]}]
        if unknown:
            raise SystemExit(f"playtest: {', '.join(unknown)} not in the plan {p}")
        plan = dict(plan, versions=[v for v in plan["versions"] if v["mc"] in a.mc])
    return p, plan


def cmd_run(a):
    script = pathlib.Path(a.script)
    parsed = parse(script.read_text(encoding="utf-8"))
    bad = [(n, m) for n, m in parsed["problems"] if not m.startswith(("no @intent", "warning:"))]   # those only warn
    for n, m in parsed["problems"]:
        print(f"{script}:{n}: {m}", file=sys.stderr)
    if bad:
        return 2
    R = ri()
    plat = R.Plat.host()
    pf, plan = load_plan(a)
    rep = pathlib.Path(a.report) if a.report else pf.parent / "playtests" / f"{script.stem}-{datetime.datetime.now():%Y%m%d-%H%M%S}"
    rep = rep.resolve()          # the game runs in the instance folder: a relative out dir would land there
    a.window_rec = window_recorder(plat) if a.video else None
    if a.video and plat.os_name == "osx":
        rep.mkdir(parents=True, exist_ok=True)
        if not recording_allowed(rep, a.window_rec):
            print(video_help(responsible_app()), file=sys.stderr)
            a.video = False
    results = []
    for v in plan["versions"]:
        res = run_version(R, plan, v, script, rep / v["mc"], a, plat, print)
        results.append(res)
        print(f"  {res['verdict']}  {v['mc']}: {res['detail']}", flush=True)
    ok = write_report(rep, script, parsed, results)
    print(f"\nplaytest: {'PASS' if ok else 'FAIL'} -- {sum(r['verdict'] == 'PASS' for r in results)}/{len(results)} "
          f"version(s); report {rep / 'report.html'}")
    return 0 if ok else 1


def cmd_inventory(a):
    inv = inventory(a.jar)
    if a.json:
        print(json.dumps(inv, indent=2))
        return 0
    for ns, d in inv.items():
        print(f"== {ns}")
        for k in ("entities", "items", "blocks", "sounds", "other_ids"):
            if d[k]:
                print(f"  {k} ({len(d[k])}): {', '.join(d[k])}")
        for g, keys in d["lang"].items():
            print(f"  lang {g} ({len(keys)}): {', '.join(keys[:12])}{' ...' if len(keys) > 12 else ''}")
        for g, files in d["data"].items():
            print(f"  data {g} ({len(files)}): {', '.join(files[:8])}{' ...' if len(files) > 8 else ''}")
        pg = d.get("progression") or {}
        if pg.get("advancements"):
            print(f"  progression: {pg['advancements']} advancement(s), {len(pg['granted_by_code'])} granted by the mod's "
                  f"code; {'a story to play through' if pg['story'] else 'no story chain'}")
            for c in pg["chains"][:6]:
                print("    " + " > ".join(("*" if x["by_code"] else "") + x["title"] for x in c))
    return 0


def cmd_lint(a):
    parsed = parse(pathlib.Path(a.script).read_text(encoding="utf-8"))
    if a.jar:
        parsed["problems"] += unknown_ids(parsed, inventory(a.jar))
    parsed["problems"] += forbidden(parsed, a.forbid or [])
    for n, m in parsed["problems"]:
        print(f"{a.script}:{n}: {m}")
    steps = parsed["steps"]
    print(f"playtest lint: {'FAIL' if parsed['problems'] else 'PASS'} -- {len(steps)} step(s), "
          f"intent: {parsed['intent'] or '(none)'}")
    return 1 if [x for x in parsed["problems"] if not x[1].startswith("warning:")] else 0      # a warning only warns


def self_check():
    bad = []
    def expect(c, m):
        if not c:
            bad.append(m)
    p = parse("@intent the zombie dies\ngamemode creative\n@step summon\n/summon minecraft:zombie ~ ~ ~3\n"
              "@expect sound minecraft:entity.zombie.ambient within 10s\n@step kill\n@aim entity minecraft:zombie\n"
              "@key key.attack hold 5t\n@assert execute unless entity @e[type=minecraft:zombie]\n@shot dead\n")
    expect(p["intent"] == "the zombie dies" and not p["problems"], f"a valid script parses clean: {p['problems']}")
    expect([s["name"] for s in p["steps"]] == ["main", "summon", "kill"] and [s["n"] for s in p["steps"]] == [1, 2, 3],
           f"steps numbered as the carrier numbers them: {[(s['n'], s['name']) for s in p['steps']]}")
    expect(p["steps"][1]["lines"][0][1] == "summon minecraft:zombie ~ ~ ~3", "a leading / is dropped")
    for src, want in [("@intent x\n@wiat 5s\n", "unknown directive"), ("@intent x\n@wait 5\n", "a duration is"),
                      ("@intent x\n@expect noise a\n", "unknown @expect kind"), ("@intent x\n@key key.use hold 5\n", "hold"),
                      ("@intent x\n@aim at zombie\n", "@aim entity"), ("@intent x\n@expect sound\n", "needs a match"),
                      ("@step\n", "needs a name"), ("say hi\n", "no @intent")]:
        expect(any(want in m for _n, m in parse(src)["problems"]), f"{src!r} is refused naming {want!r}")
    t = ("x PLAYTEST: STEP 1 summon: PASS -- spawned\n[12:00] [Render thread/INFO] [smokeharness/]: PLAYTEST: STEP 2 kill: "
         "FAIL -- @assert line 9 failed\n[12:00] [x/INFO] [smokeharness/]: PLAYTEST: FAIL -- 1/2 steps\n")
    steps = [(m.group(1), m.group(3)) for m in STEP_LINE.finditer(t)]
    expect(steps == [("1", "PASS"), ("2", "FAIL")] and VERDICT_LINE.search(t).group(1) == "FAIL",
           f"step and verdict lines are read with a log4j prefix: {steps}")
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        res = [{"mc": "1.21.1", "neoforge": "21.1.1", "verdict": "FAIL", "detail": "1/2 steps", "out": str(d / "1.21.1"),
                "steps": [{"n": 1, "name": "summon", "verdict": "PASS", "detail": "", "shots": ["01-step-1-end.png"]},
                          {"n": 2, "name": "kill", "verdict": "FAIL", "detail": "@assert failed", "shots": []}],
                "notes": ["no recording: x"], "video": None}]
        (d / "1.21.1").mkdir()
        (d / "1.21.1" / "latest.log").write_text("a\nb\n", encoding="utf-8")
        ok = write_report(d, d / "t.playtest", p, res)
        h = (d / "report.html").read_text(encoding="utf-8")
        expect(not ok and "1.21.1/frames/01-step-1-end.png" in h and "<details open>" in h and "prefers-color-scheme" in h,
               "the HTML report links each step's frames by relative path and opens the failed step")
        x = explain(d, "1.21.1")
        expect(x["failed_step"]["name"] == "kill" and x["intent"] == "the zombie dies" and "b" in x["latest_log_tail"],
               f"explain: the failed step, the intent and the log tail: {x.get('failed_step')}")
        import zipfile
        jar = d / "m.jar"
        with zipfile.ZipFile(jar, "w") as z:
            z.writestr("assets/examplemod/sounds.json", json.dumps({"boss_music": {}}))
            z.writestr("assets/examplemod/lang/en_us.json", json.dumps({
                "entity.examplemod.boss": "Boss", "item.examplemod.blade": "Blade",
                "subtitles.examplemod.boss_music": "Music plays", "examplemod.boss.line_1": "Hello",
                "effect.examplemod.doom": "Doom"}))
            z.writestr("data/examplemod/loot_table/entities/boss.json", "{}")
            z.writestr("data/examplemod/worldgen/structure/ruins.json", "{}")
            z.writestr("data/examplemod/structure/ruins/houses/house.nbt", "")
            z.writestr("assets/minecraft/lang/en_us.json", "{}")
            for i, (a, par) in enumerate([("start", None), ("meet", "start"), ("trial", "meet"), ("end", "trial"), ("side", "start")]):
                z.writestr(f"data/examplemod/advancement/{a}.json", json.dumps(
                    {"parent": f"examplemod:{par}" if par else None, "display": {"title": {"translate": f"adv.{a}"}},
                     "criteria": {"c": {"trigger": "minecraft:impossible" if a in ("meet", "trial") else "minecraft:inventory_changed"}}}))
        inv = inventory([jar])
        e = inv.get("examplemod", {})
        expect(list(inv) == ["examplemod"] and e["entities"] == ["boss"] and e["items"] == ["blade"]
               and e["sounds"] == ["boss_music"] and "subtitles" in e["lang"] and "loot_table" in e["data"]
               and e["other_ids"] == ["doom"],
               f"inventory reads entities, items, sounds, lang groups and data, and skips minecraft: {inv}")
        pg = inv["examplemod"]["progression"]
        expect(pg["story"] and [x["id"] for x in pg["chains"][0]] == ["examplemod:start", "examplemod:meet", "examplemod:trial", "examplemod:end"]
               and pg["granted_by_code"] == ["examplemod:meet", "examplemod:trial"],
               f"inventory reads the advancement tree: the longest chain first, code-granted stages marked: {pg}")
        r = parse("@intent x\n@goto structure examplemod:ruins\n@goto structure examplemod:ruinz\n")
        expect([n for n, _m in unknown_ids(r, inv)] == [3], f"a jigsaw structure's id is known from worldgen/structure: {unknown_ids(r, inv)}")
        q = parse("@intent x\nsummon examplemod:boss\ngive @s examplemod:blade\nsummon examplemod:bos\n"
                  "@expect sound examplemod:boss_music\nsummon minecraft:zombie\neffect give @s examplemod:doom\n")
        u = unknown_ids(q, inv)
        expect([n for n, _m in u] == [4], f"lint --jar flags only the misspelt id: {u}")
        f = forbidden(parse("@intent x\nsummon examplemod:test_entity\nsummon examplemod:test_entity_two\n"),
                      ["examplemod:test_entity"])
        expect([n for n, _m in f] == [2], f"--forbid matches the whole id only: {f}")
    class P:
        def __init__(self, n):
            self.os_name = n
    if shutil.which("ffmpeg"):
        w = ffmpeg_argv("windows", "o.mp4", {})
        expect(w and "gdigrab" in w and w[w.index("-i") + 1] == "desktop" and w[-1] == "o.mp4",
               f"Windows records the desktop with gdigrab: {w}")
        x = ffmpeg_argv("linux", "o.mp4", {"DISPLAY": ":99"})
        expect(x and "x11grab" in x and x[x.index("-i") + 1] == ":99", f"Linux records DISPLAY with x11grab: {x}")
        expect(ffmpeg_argv("linux", "o.mp4", {}) is None, "Linux with no DISPLAY records nothing")
        r = Recorder("v/playtest-1.21.8.mov", P("linux"), env={})
        expect(r.note and "DISPLAY" in r.note and r.path.suffix == ".mp4", f"no display is said, not failed: {r.note}")
    expect(ffmpeg_argv("osx", "o.mp4", {"DISPLAY": ":0"}) is None, "macOS keeps its own recorder")
    h = video_help("Terminal.app")
    expect("Screen & System Audio Recording" in h and "quit and reopen Terminal.app" in h,
           f"--video's refusal names the app to allow and the restart: {h}")
    print("\n".join(bad) or "self-check: OK")
    return 1 if bad else 0


def video_check(out, seconds=3):
    """--video-check [OUT]: record this machine's screen for a few seconds with the recorder a run would use, and
    say what came out (CI proves the Windows and Linux recorders with it). Exit 0 when a non-empty file was written."""
    R = ri()
    plat = R.Plat.host()
    rec = Recorder(pathlib.Path(out).resolve(), plat, wait=seconds + 30, window=window_recorder(plat))
    with rec:
        time.sleep(seconds)
    size = rec.path.stat().st_size if rec.path.is_file() else 0
    print(f"video-check: {rec.path} {size} bytes" + (f" -- {rec.note}" if rec.note else ""))
    return 0 if size > 0 and not rec.note else 1


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["--self-check"]:
        return self_check()
    if argv[:1] == ["--video-check"]:
        return video_check(argv[1] if len(argv) > 1 else "video-check.mp4")
    ap = argparse.ArgumentParser(prog="playtest", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a playtest on each installed version")
    r.add_argument("script")
    r.add_argument("--plan", help="real-install.py's plan.json (default: the only one under ~/.mmvu/real-install)")
    r.add_argument("--mc", action="append", help="only these Minecraft versions (repeat)")
    r.add_argument("--video", action="store_true", help="record the screen while each version runs (macOS: the game window; Windows and Linux: ffmpeg)")
    r.add_argument("--prop", action="append", metavar="K=V", help="an extra -D system property for the game (repeat), "
                   "e.g. the mod's own home folder so a run never touches the player's")
    r.add_argument("--report", help="the report folder (default: next to the plan, under playtests/)")
    r.add_argument("--carrier-jar", action="append", metavar="[MC=]JAR", help="use this carrier jar (a CI build)")
    r.add_argument("--carrier-dir", help="a folder of gatec-carrier-<mc>.jar (e.g. a downloaded CI artifact)")
    r.add_argument("--timeout", type=int, default=900, help="seconds per version (default 900)")
    r.add_argument("--xmx", default="4G")
    l = sub.add_parser("lint", help="check a script's syntax and directives, without Minecraft")
    l.add_argument("script")
    l.add_argument("--jar", action="append", help="check every <ns>:<id> against what these jars register")
    l.add_argument("--forbid", action="append", metavar="NS:ID", help="an id the script must never name (repeat)")
    i = sub.add_parser("inventory", help="what the mod's jars register: entities, items, sounds, lang keys, data")
    i.add_argument("--jar", action="append", required=True)
    i.add_argument("--json", action="store_true")
    x = sub.add_parser("explain", help="the failed run of one version, compact, for playtest-debug")
    x.add_argument("run_dir")
    x.add_argument("--mc")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return cmd_run(a)
    if a.cmd == "lint":
        return cmd_lint(a)
    if a.cmd == "inventory":
        return cmd_inventory(a)
    print(json.dumps(explain(a.run_dir, a.mc), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
