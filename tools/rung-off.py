#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""A mod a version branch leaves OFF until an upstream artefact it needs has a build for that version (issue #365).

    python3 tools/rung-off.py check --repo DIR [--target MC ...] [--json]
    python3 tools/rung-off.py on    --repo DIR --target MC --mod NAME [--dry-run]
    python3 tools/rung-off.py --self-check

A version branch of a repository of SEVERAL MODS (tools/fork-kind.py mod_dirs; one Port CI workflow per mod) keeps
`.port/<v>/mods-off.txt`, one mod folder per line, `#` starting the reason:

    examplealpha                                                     # off by a person's decision
    examplezeta until modrinth:some-pack@datapack modrinth:other-mod # off until each has a <v> build

Every tool honours it at that version and only there (fork-kind.py mods_off: the file of the branch's own version, on
a version branch only -- a single-version fork and a one-mod fork never read one): `fork-branches.py ci` renders no
workflow for the mod and `ci --run` removes one that is there; ci-check does not call it missing; the done check asks
no gate record of it; fork-port.py neither compiles, audits nor gates it; layer-deps.py does not resolve its
dependencies; the round's pre-merge dependent gate (CI and local route) leaves it out. The cascade keeps the version's
deleted workflow (a branch-owned file), so a lower version's re-pin does not bring it back.

THE SAME AS A MISSING DEPENDENCY. A registry dependency with no build for a version is what layer-deps.py resolve
already handles: an optional one is excluded and recorded in DEPS.md ("dropped: no <v> build"), a required one stops
the version (exit 15). The weekly plan re-checks every dropped one (weekly-plan.py deps, layer-deps.py
dependency_updates) and offers a "restore" box once a build appears. `until` is the same thing for a whole mod of
several, and for an artefact no Gradle build names (a data pack pinned by a lock file): the plan's deps step runs
`check` on every version branch, lists the mods still waiting (and what on) under "Dependency updates", and a mod whose
every artefact has a release build for the version gets a "turn back on" box, ticked by default (an alpha/beta build:
unticked, the reason shown). Ticked, the round's re-pin step at that version runs `on`, renders the mod's workflow
again (its stale-workflow check), and the version's review, gates, PR, CI and release follow as for any rung: nothing
is released that the gates did not pass. A line with no `until` is never turned on by the round.

CHECK looks each artefact up on Modrinth (/v2/project/<project>/version, the version's game version and the loader:
`@<loader>`, default neoforge; `datapack` for a data pack), newest release first, then beta, then alpha. It prints one
line per off mod: `ready`, `waiting` (naming each artefact with no build), `manual` (no `until`) or `unknown` (a lookup
failed: never `ready`); `--json` the same as data. A line it cannot read, or naming no mod folder, is reported.

ON takes the line out and re-pins the artefacts in the mod's own lock files: every JSON file tracked under the mod
folder whose name holds `lock`, each object in it with `url` and `sha1` whose `project` (a Modrinth URL or slug) names
the artefact, or whose `url` is that project's Modrinth CDN file. It sets url, sha1 and, when the object has them,
bytes, file, version (the build's version number) and mc (its game versions); it verifies the download's sha1 and size
against Modrinth, and when the object records a `license` (or `licence`), that the archive's own LICENSE file still
states it (MIT, Apache-2.0, ... by its usual wording or SPDX id): a licence it cannot confirm stops `on` (exit 4), the
person's to read. Any other field of the object (a pack format, a description) is left as it was and named. An
artefact no lock pins is named too: a Gradle pin is layer-deps.py resolve --bump's. Not committed: the round's re-pin
step commits it with the workflows `fork-branches.py ci --run` renders; by hand, run that and commit.

Exit codes: check 0 (always, when the file could be read; the lines say what); on 0 turned on (or would be, --dry-run),
3 an artefact still has no build for the version, 4 a download or licence check failed, 2 bad input.
Standard library only.
"""
import argparse, hashlib, io, json, os, pathlib, re, subprocess, sys, tempfile, urllib.parse, urllib.request, zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODRINTH = "https://api.modrinth.com/v2"
CHANNEL = {"release": 0, "beta": 1, "alpha": 2}
LICENCE_WORDS = {              # how a LICENSE file states the licences a lock row may record
    "MIT": ("permission is hereby granted, free of charge", "mit license"),
    "APACHE-2.0": ("apache license", "version 2.0"),
    "BSD-3-CLAUSE": ("redistribution and use in source and binary forms", "neither the name"),
    "BSD-2-CLAUSE": ("redistribution and use in source and binary forms",),
    "ISC": ("permission to use, copy, modify, and/or distribute this software",),
    "MPL-2.0": ("mozilla public license", "2.0"),
    "ZLIB": ("this software is provided 'as-is'",),
    "CC0-1.0": ("cc0",),
    "UNLICENSE": ("this is free and unencumbered software released into the public domain",),
}


def _fk():
    import importlib.util
    spec = importlib.util.spec_from_file_location("rung_off_fk", ROOT / "tools/fork-kind.py")
    m = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(m)
    return m


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, encoding="utf-8", errors="replace")


def _get(url, binary=False):
    req = urllib.request.Request(url, headers={"User-Agent": "mc-mod-version-upgrade/rung-off (+tools/rung-off.py)"})
    with urllib.request.urlopen(req, timeout=60) as r:      # noqa: S310 -- fixed https hosts
        data = r.read()
    return data if binary else data.decode("utf-8")


def build_for(project, mc, loader, get=None):
    """The newest build of Modrinth `project` for Minecraft `mc` and `loader` (newest release first, then beta, then
    alpha): {"project", "version_id", "version", "channel", "mcs", "url", "file", "sha1", "bytes"}, or None when there is
    none. A failed lookup raises (the caller says `unknown`, never `ready`)."""
    q = urllib.parse.urlencode({"game_versions": json.dumps([mc]), "loaders": json.dumps([loader or "neoforge"])})
    vs = json.loads((get or _get)(f"{MODRINTH}/project/{urllib.parse.quote(project)}/version?{q}"))
    vs = [v for v in vs if mc in (v.get("game_versions") or []) and (loader or "neoforge") in (v.get("loaders") or [])
          and v.get("files")]
    if not vs:
        return None
    v = sorted(vs, key=lambda x: x.get("date_published") or "", reverse=True)
    v = sorted(v, key=lambda x: CHANNEL.get(x.get("version_type"), 3))[0]
    f = next((x for x in v["files"] if x.get("primary")), v["files"][0])
    return {"project": project, "version_id": v.get("id"), "version": v.get("version_number"),
            "channel": v.get("version_type"), "mcs": v.get("game_versions") or [], "url": f.get("url"),
            "file": f.get("filename"), "sha1": (f.get("hashes") or {}).get("sha1"), "bytes": f.get("size")}


def version_refs(repo):
    """{mc: ref} of the clone's version branches (fork-kind.py version_refs: local, else origin's)."""
    return _fk().version_refs(repo)


def status(repo, targets=None, get=None, refs=None):
    """[{"mc", "mod", "why", "until", "status", "builds", "missing", "error"}] for every off mod of the version
    branches (`targets`: those only; `refs`: {mc: ref}, else the clone's, a checkout's working tree when ref is None),
    and [{"mc", "line", "error"}] for the lines it cannot use. status: ready / waiting / manual / unknown."""
    fk = _fk()
    refs = refs if refs is not None else version_refs(repo)
    rows, bad = [], []
    for mc in sorted(refs, key=fk.mc_key):
        if targets and mc not in targets:
            continue
        ref = refs[mc]
        if not fk.workflow_text(repo, f".port/{mc}/branch.properties", ref):
            continue
        entries, unread = fk.parse_mods_off(fk.workflow_text(repo, f".port/{mc}/{fk.MODS_OFF}", ref))
        bad += [dict(b, mc=mc) for b in unread]
        mods = set(fk.mod_dirs(repo, ref))
        for e in entries:
            if e["mod"] not in mods:
                bad.append({"mc": mc, "line": e["line"], "error": f"{e['mod']} is no mod folder of neoforge-{mc}"})
                continue
            row = {"mc": mc, "mod": e["mod"], "why": e["why"], "until": e["until"], "builds": {}, "missing": [],
                   "error": None}
            if not e["until"]:
                row["status"] = "manual"
                rows.append(row)
                continue
            for u in e["until"]:
                tag = f"modrinth:{u['project']}" + (f"@{u['loader']}" if u.get("loader") else "")
                try:
                    b = build_for(u["project"], mc, u.get("loader") or "neoforge", get)
                except Exception as ex:     # noqa: BLE001 -- fail soft: unknown, never ready
                    row["error"] = f"{tag}: {str(ex)[:200] or type(ex).__name__}"
                    continue
                if b:
                    row["builds"][tag] = b
                else:
                    row["missing"].append(tag)
            row["status"] = "unknown" if row["error"] else ("waiting" if row["missing"] else "ready")
            rows.append(row)
    return rows, bad


def describe(r):
    if r["status"] == "manual":
        return f"{r['mc']} {r['mod']}: manual (off by a person's decision; on when the line is deleted)"
    if r["status"] == "unknown":
        return f"{r['mc']} {r['mod']}: unknown (a lookup failed: {r['error']})"
    if r["status"] == "waiting":
        return (f"{r['mc']} {r['mod']}: waiting -- no {r['mc']} build of {', '.join(r['missing'])}"
                + (f"; has one: {', '.join(r['builds'])}" if r["builds"] else ""))
    return (f"{r['mc']} {r['mod']}: ready -- " + ", ".join(f"{k} {b['version']} ({b['channel']})" for k, b in r["builds"].items()))


def cmd_check(a, get=None, say=print):
    repo = pathlib.Path(a.repo).resolve()
    why = _fk().refuse_layer(repo, "rung-off")
    if why:
        say(why)
        return 2
    rows, bad = status(repo, a.target or None, get)
    if a.json:
        say(json.dumps({"rows": rows, "unreadable": bad}, indent=1))
        return 0
    for r in rows:
        say("rung-off: " + describe(r))
    for b in bad:
        say(f"rung-off: {b['mc']} .port/{b['mc']}/mods-off.txt line {b['line']}: {b['error']}")
    if not rows and not bad:
        say("rung-off: no version branch leaves a mod off")
    return 0


# ---------------------------------------------------------------------------------------------- on

def _names(obj, project):
    """Does lock object `obj` pin Modrinth `project` (its `project` a slug or a modrinth.com URL ending in it)?"""
    p = str(obj.get("project") or "").rstrip("/")
    return p == project or p.endswith("/" + project)


def lock_pins(repo, mod_dir):
    """[(path, data)] of the JSON lock files tracked under mod_dir (file name holding `lock`)."""
    files = git(repo, "ls-files", "--", mod_dir).stdout.splitlines()
    out = []
    for f in sorted(files):
        name = pathlib.PurePosixPath(f).name.lower()
        if "lock" in name and name.endswith(".json"):
            try:
                out.append((f, json.loads((pathlib.Path(repo) / f).read_text(encoding="utf-8"))))
            except ValueError:
                continue
    return out


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def licence_ok(data, licence):
    """Does the archive `data` (a zip) carry a LICENSE file stating `licence`? -> (ok, why)."""
    want = LICENCE_WORDS.get(str(licence).upper())
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return False, "the download is not a zip: its licence cannot be read"
    names = [n for n in z.namelist() if re.match(r"(?i)^(?:[^/]+/)?licen[cs]e(?:\.(?:md|txt))?$", n)]
    if not names:
        return False, "the archive has no LICENSE file"
    text = " ".join(z.read(n).decode("utf-8", "replace").lower() for n in names)
    text = re.sub(r"\s+", " ", text)
    if want and all(w in text for w in want):
        return True, f"{names[0]} states {licence}"
    if str(licence).lower() in text:
        return True, f"{names[0]} names {licence}"
    return False, f"{names[0]} does not state {licence} (the lock records it): a person reads it before it is pinned"


def cmd_on(a, get=None, say=print):
    repo = pathlib.Path(a.repo).resolve()
    fk = _fk()
    why = fk.refuse_layer(repo, "rung-off")
    if why:
        say(why)
        return 2
    if not (repo / ".port" / a.target / "branch.properties").is_file():
        say(f"rung-off: {repo} is not checked out on a version branch with .port/{a.target}/branch.properties "
            "(a single-version fork has no mod off: nothing to turn on)")
        return 2
    rows, _bad = status(repo, [a.target], get, refs={a.target: None})
    row = next((r for r in rows if r["mod"] == a.mod), None)
    if not row:
        say(f"rung-off: {a.mod} is not off at {a.target} (.port/{a.target}/{fk.MODS_OFF})")
        return 2
    if row["status"] == "manual":
        say(f"rung-off: {a.mod} is off at {a.target} by a person's decision (no `until`): delete its line by hand")
        return 2
    if row["status"] != "ready":
        say("rung-off: NOT turned on: " + describe(row))
        return 3
    changes, left, missing = [], [], []
    files = dict(lock_pins(repo, a.mod))
    for tag, b in row["builds"].items():
        hits = [(f, o) for f, data in files.items() for o in _walk(data)
                if "url" in o and "sha1" in o and (_names(o, b["project"]) or f"/{b['project']}/" in str(o.get("url")))]
        if not hits:
            missing.append(tag)
            continue
        try:
            blob = (get or _get)(b["url"], True)
        except Exception as ex:      # noqa: BLE001
            say(f"rung-off: NOT turned on: {tag}: the download failed ({ex})")
            return 4
        if b.get("sha1") and hashlib.sha1(blob).hexdigest() != b["sha1"]:       # noqa: S324 -- the registry's own digest
            say(f"rung-off: NOT turned on: {tag}: the download's sha1 is not Modrinth's {b['sha1']}")
            return 4
        for f, o in hits:
            lic = o.get("license") or o.get("licence")
            if lic:
                ok, why = licence_ok(blob, lic)
                if not ok:
                    say(f"rung-off: NOT turned on: {tag} in {f}: {why}")
                    return 4
            new = {"url": b["url"], "sha1": hashlib.sha1(blob).hexdigest()}           # noqa: S324
            for k, v in (("bytes", len(blob)), ("file", b["file"]), ("version", b["version"]), ("mc", b["mcs"])):
                if k in o:
                    new[k] = v
            before = {k: o.get(k) for k in new}
            o.update(new)
            changes.append(f"{f}: {tag} {before.get('version', before['url'])} -> {b['version']}")
            kept = sorted(k for k in o if k not in new and k not in ("project", "license", "licence", "title", "author",
                                                                      "copyright", "source", "_comment"))
            if kept:
                left.append(f"{f} ({tag}): {', '.join(kept)} left as they were")
    text = (repo / ".port" / a.target / fk.MODS_OFF).read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    del lines[row_line(lines, a.mod) - 1]
    if a.dry_run:
        say(f"rung-off: would turn {a.mod} on at {a.target}: " + "; ".join(changes or ["no lock pin changed"]))
    else:
        for f, data in files.items():
            if any(c.startswith(f + ":") for c in changes):
                (repo / f).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (repo / ".port" / a.target / fk.MODS_OFF).write_text("".join(lines), encoding="utf-8")
        say(f"rung-off: {a.mod} is on at {a.target} (its line taken out of .port/{a.target}/{fk.MODS_OFF})"
            + ("; re-pinned " + "; ".join(changes) if changes else ""))
    for x in left:
        say(f"rung-off: check by hand: {x}")
    for m in missing:
        say(f"rung-off: no lock under {a.mod}/ pins {m}: re-pin it where the build names it (a Gradle pin: "
            f"layer-deps.py resolve --bump)")
    say(f"rung-off: next: python3 tools/fork-branches.py ci --repo <the clone> --target {a.target} --run renders its "
        "workflow (the round's re-pin step does it), then the version's gates; commit")
    return 0


def row_line(lines, mod):
    for n, ln in enumerate(lines, 1):
        body = ln.partition("#")[0].split()
        if body and body[0] == mod:
            return n
    raise ValueError(mod)


# ---------------------------------------------------------------------------------------------- self-check

def self_check():
    ok = True

    def expect(c, msg):
        nonlocal ok
        if not c:
            ok = False
            print("FAIL:", msg)
    licence = "MIT License\n\nCopyright (c) 2024 Example\n\nPermission is hereby granted, free of charge, to any person\n"

    def zip_of(lic):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("pack.mcmeta", "{}")
            if lic:
                z.writestr("LICENSE", lic)
        return b.getvalue()
    blobs = {"https://cdn.modrinth.com/data/AAA/versions/v2/some-pack-2.0.zip": zip_of(licence),
             "https://cdn.modrinth.com/data/BBB/versions/w9/other-3.0.jar": zip_of(None)}
    builds = {("some-pack", "datapack"): [], ("other", "neoforge"): []}

    def get(url, binary=False):
        if binary:
            return blobs[url]
        if "/project/broken/" in url:
            raise OSError("HTTP Error 503")
        m = re.search(r"/project/([^/]+)/version\?(.*)$", url)
        q = urllib.parse.parse_qs(m.group(2))
        return json.dumps(builds.get((m.group(1), json.loads(q["loaders"][0])[0]), []))

    def ver(url, mc, vn, typ="release"):
        return {"id": vn, "version_number": vn, "version_type": typ, "game_versions": [mc], "loaders": ["datapack", "neoforge"],
                "date_published": "2026-12-01", "files": [{"primary": True, "url": url, "filename": url.rsplit("/", 1)[1],
                                                         "size": len(blobs[url]), "hashes": {"sha1": hashlib.sha1(blobs[url]).hexdigest()}}]}
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d) / "multi"
        r.mkdir()
        g = lambda *a_: subprocess.run(["git", "-C", str(r), *a_], capture_output=True, text=True, encoding="utf-8", check=True)
        def w(p_, t_):
            f = r / p_
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(t_, encoding="utf-8")
        g("init", "-q", "-b", "neoforge-26.3"); g("config", "user.email", "t@example.invalid"); g("config", "user.name", "t")
        w("gradle.properties", "org.gradle.jvmargs=-Xmx2G\n")
        for n in ("alpha", "zeta"):
            w(f"{n}/gradle.properties", f"mod_id=example{n}\nminecraft_version=26.3\n")
        lock = {"v": 1, "packs": {"p": {"project": "https://modrinth.com/datapack/some-pack", "license": "MIT",
                                        "version": "1.0", "mc": ["26.2"], "packFormats": ["107.1"], "file": "old.zip",
                                        "url": "https://cdn.modrinth.com/data/AAA/versions/v1/old.zip", "sha1": "0" * 40,
                                        "bytes": 1}}}
        w("zeta/packs.lock.json", json.dumps(lock, indent=2) + "\n")
        w(".port/26.3/branch.properties", "minecraft_version=26.3\n")
        w(".port/26.3/mods-off.txt", "# off here\nalpha  # by hand\n"
          "zeta until modrinth:some-pack@datapack modrinth:other  # upstream has no 26.3 build\nghost  # gone\n")
        g("add", "-A"); g("commit", "-qm", "zeta off at 26.3")
        rows, bad = status(r, get=get)
        st = {x["mod"]: x["status"] for x in rows}
        expect(st == {"alpha": "manual", "zeta": "waiting"} and rows[1]["missing"] == ["modrinth:some-pack@datapack",
                                                                                     "modrinth:other"]
               and [b["line"] for b in bad] == [4], f"check: waiting on both, the manual line, the stray line: {rows} {bad}")
        a = argparse.Namespace(repo=str(r), target="26.3", mod="zeta", dry_run=False)
        said = []
        expect(cmd_on(a, get, said.append) == 3 and "waiting" in said[-1], f"on refuses while one is waiting: {said}")
        builds[("some-pack", "datapack")] = [ver("https://cdn.modrinth.com/data/AAA/versions/v2/some-pack-2.0.zip", "26.3", "2.0")]
        builds[("other", "neoforge")] = [ver("https://cdn.modrinth.com/data/BBB/versions/w9/other-3.0.jar", "26.3", "3.0", "beta")]
        rows, _b = status(r, get=get)
        z = next(x for x in rows if x["mod"] == "zeta")
        expect(z["status"] == "ready" and z["builds"]["modrinth:other"]["channel"] == "beta",
               f"check: ready once both have a 26.3 build (the beta's channel kept for the plan): {z}")
        builds[("other", "neoforge")] = [dict(ver("https://cdn.modrinth.com/data/BBB/versions/w9/other-3.0.jar", "26.2", "3.0"))]
        expect(next(x for x in status(r, get=get)[0] if x["mod"] == "zeta")["status"] == "waiting",
               "a build tagged for another Minecraft only is no build")
        builds[("other", "neoforge")] = [ver("https://cdn.modrinth.com/data/BBB/versions/w9/other-3.0.jar", "26.3", "3.0")]
        w(".port/26.3/mods-off.txt", "zeta until modrinth:broken  # x\n")
        expect(status(r, refs={"26.3": None}, get=get)[0][0]["status"] == "unknown", "a failed lookup: unknown, never ready")
        g("checkout", "-q", "--", ".port/26.3/mods-off.txt")
        # a licence the lock records that the new archive does not state: refused, nothing written
        good = blobs["https://cdn.modrinth.com/data/AAA/versions/v2/some-pack-2.0.zip"]
        blobs["https://cdn.modrinth.com/data/AAA/versions/v2/some-pack-2.0.zip"] = zip_of("All rights reserved.\n")
        builds[("some-pack", "datapack")] = [ver("https://cdn.modrinth.com/data/AAA/versions/v2/some-pack-2.0.zip", "26.3", "2.0")]
        said.clear()
        expect(cmd_on(a, get, said.append) == 4 and "does not state MIT" in said[-1]
               and not git(r, "status", "--porcelain").stdout.strip(), f"a licence change stops `on`: {said}")
        blobs["https://cdn.modrinth.com/data/AAA/versions/v2/some-pack-2.0.zip"] = good
        builds[("some-pack", "datapack")] = [ver("https://cdn.modrinth.com/data/AAA/versions/v2/some-pack-2.0.zip", "26.3", "2.0")]
        said.clear()
        expect(cmd_on(a, get, said.append) == 0, f"on: {said}")
        got = json.loads((r / "zeta/packs.lock.json").read_text(encoding="utf-8"))["packs"]["p"]
        off_now = (r / ".port/26.3/mods-off.txt").read_text(encoding="utf-8")
        expect(got["url"].endswith("some-pack-2.0.zip") and got["sha1"] == hashlib.sha1(good).hexdigest()
               and got["bytes"] == len(good) and got["version"] == "2.0" and got["mc"] == ["26.3"]
               and got["file"] == "some-pack-2.0.zip" and got["packFormats"] == ["107.1"] and got["license"] == "MIT",
               f"on: the lock row re-pinned, its other fields kept: {got}")
        expect("zeta" not in off_now and "alpha  # by hand" in off_now and "ghost" in off_now,
               f"on: only zeta's line taken out: {off_now!r}")
        expect(any("packFormats" in s_ and "left as they were" in s_ for s_ in said)
               and any("no lock under zeta/ pins modrinth:other" in s_ for s_ in said),
               f"on names what it left and what no lock pins: {said}")
        expect(_fk().mods_on(r, "26.3", None) == ["zeta"], "after on: zeta built at 26.3 again, alpha still off")
        a2 = argparse.Namespace(repo=str(r), target="26.3", mod="alpha", dry_run=False)
        expect(cmd_on(a2, get, lambda *_: None) == 2, "a manual line is never turned on by the tool")
    # SINGLE-VERSION (P2): no .port/<v>/branch.properties -- the file is never read, nothing is off, `on` refuses
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d) / "single"
        r.mkdir()
        g = lambda *a_: subprocess.run(["git", "-C", str(r), *a_], capture_output=True, text=True, encoding="utf-8", check=True)
        g("init", "-q", "-b", "neoforge-26.3"); g("config", "user.email", "t@example.invalid"); g("config", "user.name", "t")
        (r / "gradle.properties").write_text("org.gradle.jvmargs=-Xmx2G\n", encoding="utf-8")
        for n in ("alpha", "zeta"):
            (r / n).mkdir()
            (r / n / "gradle.properties").write_text(f"mod_id=example{n}\nminecraft_version=26.3\n", encoding="utf-8")
        (r / ".port/26.3").mkdir(parents=True)
        (r / ".port/26.3/mods-off.txt").write_text("zeta until modrinth:some-pack@datapack\n", encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "a single-version fork of two mods")
        calls = []
        rows, bad = status(r, get=lambda *x: calls.append(x) or "[]")
        expect(rows == [] and bad == [] and not calls and _fk().mods_on(r, "26.3", None) == ["alpha", "zeta"],
               f"single-version: nothing off, no lookup made: {rows} {bad} {calls}")
        expect(cmd_on(argparse.Namespace(repo=str(r), target="26.3", mod="zeta", dry_run=False), get, lambda *_: None) == 2,
               "single-version: `on` refuses (no version branch)")
    print("rung-off self-check:", "OK" if ok else "FAIL")
    return 0 if ok else 1


def main():
    if "--self-check" in sys.argv:
        return self_check()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--repo", required=True)
    c.add_argument("--target", action="append", help="this version only (repeatable); default every version branch")
    c.add_argument("--json", action="store_true")
    o = sub.add_parser("on")
    o.add_argument("--repo", required=True, help="a checkout of neoforge-<target>")
    o.add_argument("--target", required=True)
    o.add_argument("--mod", required=True)
    o.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    return cmd_check(a) if a.cmd == "check" else cmd_on(a)


if __name__ == "__main__":
    sys.exit(main())
