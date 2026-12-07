#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Playtest screenshots as the last smoke pass before promotion: one known good, every rung beside it.

    python3 tools/promotion-review.py pack  --shards DIR --tag TAG --out ZIP [--run-url URL]
    python3 tools/promotion-review.py build --out DIR (--repo OWNER/REPO --tag TAG ... | --zip ZIP ...)
                                            [--known-good TAG|ZIP] [--notes FILE] [--single-file [--max-width PX]]
    python3 tools/promotion-review.py --self-check

`pack` runs in playtest-ci's record job (templates/playtest-ci.yml). It reads the shards a run downloaded (each a
folder holding shard.json and, per playtest, <playtest>/<mc>/frames/ with the runner's playtest-result.json and the
`@shot` frames) and writes playtest-shots-<mc>.zip: every frame (a JPEG when Pillow is importable, else the PNG as it
is) and shots.json, which says per frame its playtest, step, verdicts and what it measured once, here, so a review
never decodes an image: mean brightness, spread, the share of missing-texture magenta and a 32x18 grid of tile
brightness (the measures and thresholds of tools/compare-gatec-shots.py). The record job uploads the zip as an asset
of the pre-release it played, so the screenshots travel with the build, through GitHub's release-asset downloads
(no Actions artifact store), and go when the pre-release goes.

`build` writes one static review page (index.html, the images beside it, and review.json for the agent): per
playtest a row per shot, the KNOWN GOOD on the left and a column per rung. The known good is one run per mod, not
per version: the tag in gate-data's playtest/known-good/<mod>.json (a playtest-ci run dispatched with
`known_good: true` that came back green writes it), or --known-good. Flags are triage for a person, never a
verdict: a shot missing on a rung, a dark or flat frame, missing-texture magenta, a large tile difference from the
known good (it is a number to look at: weather, mobs and anything a model made move between runs), and a playtest
that failed. --notes FILE ({"<playtest>/<shot>": "note", ...}) adds the reviewer's words under a row.
--single-file writes index.html alone, every image inside it as a data: URI (no img/ folder), so the page can be
shared or published as one file: each frame scaled down to --max-width (default 480 px) as a JPEG when Pillow is
importable, else embedded as it is; a frame is then not a link to a larger copy.

Standard library only; Pillow is used when importable (in CI) to make the frames small JPEGs and to measure them fast.
"""
import argparse, concurrent.futures, datetime, hashlib, html, importlib.util, io, json, os, pathlib, re, shutil
import subprocess, sys, tempfile, zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
_s = importlib.util.spec_from_file_location("gatec_shots", ROOT / "tools" / "compare-gatec-shots.py")
gshots = importlib.util.module_from_spec(_s)
_s.loader.exec_module(gshots)

SCHEMA = 1
TAG_RE = re.compile(r"^(?P<mod>.+?)-(?P<ver>\d[^-]*)-mc(?P<mc>\d+\.\d+(?:\.\d+)?)(?:-r\d+)?$")
SHOT_RE = re.compile(r"^(?P<n>\d+)-(?P<label>.+)\.png$")
CHANGED_TILE_DELTA = 25.0   # mean per-tile brightness difference (0-255) worth a look; triage, not a verdict
JPEG_WIDTH = 960


class Bad(Exception):
    pass


def tag_parts(tag):
    """'mod-1.2.3-mc1.21.8' -> ('mod', '1.2.3', '1.21.8')."""
    m = TAG_RE.match(tag or "")
    if not m:
        raise Bad(f"not a release tag (<mod>-<version>-mc<minecraft>): {tag!r}")
    return m.group("mod"), m.group("ver"), m.group("mc")


def known_good_path(mod):
    return f"playtest/known-good/{mod}.json"


# ── measuring a frame ────────────────────────────────────────────────────────────────────────────────────────────
def _stats(w, h, ch, px):
    """compare-gatec-shots.Frame's measures over raw pixels: mean, spread, magenta share, 32x18 tile means."""
    tx, ty_n = gshots.TILES_X, gshots.TILES_Y
    tiles, counts = [0.0] * (tx * ty_n), [0] * (tx * ty_n)
    total = total_sq = 0.0
    magenta = 0
    for y in range(h):
        ty = y * ty_n // h
        row = y * w * ch
        for x in range(w):
            i = row + x * ch
            r, g, b = px[i], px[i + 1], px[i + 2]
            lum = (r + g + b) / 3.0
            total += lum
            total_sq += lum * lum
            if r >= gshots.MAGENTA_MIN_R and b >= gshots.MAGENTA_MIN_B and g <= gshots.MAGENTA_MAX_G:
                magenta += 1
            t = ty * tx + (x * tx // w)
            tiles[t] += lum
            counts[t] += 1
    n = w * h
    mean = total / n
    return {"mean": round(mean, 1), "spread": round(max(0.0, total_sq / n - mean * mean) ** 0.5, 1),
            "magenta": round(magenta / n, 5),
            "tiles": [int(round(tiles[i] / counts[i])) if counts[i] else 0 for i in range(len(tiles))]}


def measure(png):
    """(stats, image bytes, extension). With Pillow: measured on a 480 px copy, the frame a JPEG; without: the PNG
    decoded by the standard library, kept as it is."""
    Image = None
    if not os.environ.get("PROMOTION_REVIEW_NO_PIL"):
        try:
            from PIL import Image  # optional: present in CI
        except ImportError:
            Image = None
    if Image is not None:
        im = Image.open(png).convert("RGB")
        w, h = im.size
        small = im.resize((480, max(1, h * 480 // w))) if w > 480 else im
        st = _stats(small.size[0], small.size[1], 3, small.tobytes())
        if w > JPEG_WIDTH:
            im = im.resize((JPEG_WIDTH, h * JPEG_WIDTH // w))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
        st.update(w=w, h=h)
        return st, buf.getvalue(), "jpg"
    w, h, ch, px = gshots.read_png(str(png))
    st = _stats(w, h, ch, px)
    st.update(w=w, h=h)
    return st, pathlib.Path(png).read_bytes(), "png"


def _measure_job(p):
    return measure(p)


def sha256(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()


# ── pack (CI) ────────────────────────────────────────────────────────────────────────────────────────────────────
def collect(shards):
    """Every frame of every shard: (dict without measures, png path), in playtest and shot order."""
    rows = []
    for sj in sorted(pathlib.Path(shards).rglob("shard.json")):
        shard = json.loads(sj.read_text(encoding="utf-8"))
        base = sj.parent
        for name, pt in sorted((shard.get("playtests") or {}).items()):
            for v in pt.get("versions") or []:
                fd = base / name / v["mc"] / "frames"
                if not fd.is_dir():
                    continue
                res = fd / "playtest-result.json"
                steps = json.loads(res.read_text(encoding="utf-8")).get("steps") or [] if res.is_file() else []
                where = {}
                for s in steps:
                    for f in s.get("shots") or []:
                        where.setdefault(f, s)
                seen = {}
                for png in sorted(fd.glob("*.png")):
                    m = SHOT_RE.match(png.name)
                    if not m:
                        continue
                    label = m.group("label")
                    seen[label] = seen.get(label, 0) + 1
                    if seen[label] > 1:
                        label = f"{label}#{seen[label]}"
                    s = where.get(png.name) or {}
                    rows.append(({"leg": shard.get("leg"), "playtest": name, "script": pt.get("script"),
                                  "playtest_verdict": pt.get("verdict"), "mc": v["mc"],
                                  "step": s.get("n"), "step_name": s.get("name"), "step_verdict": s.get("verdict"),
                                  "order": int(m.group("n")), "label": label, "key": f"{name}/{label}",
                                  "sha256": sha256(png)}, png))
    return rows


def shard_verdicts(shards, mc):
    """{playtest: PASS | FAIL} for version `mc` from the shards' own records, frames or none: a playtest that failed
    before its first @shot has no frame, and only this says it ran and failed (#412 review)."""
    out = {}
    for sj in sorted(pathlib.Path(shards).rglob("shard.json")):
        shard = json.loads(sj.read_text(encoding="utf-8"))
        for name, pt in sorted((shard.get("playtests") or {}).items()):
            for v in pt.get("versions") or []:
                if v.get("mc") == mc:
                    verdict = "PASS" if (v.get("verdict") or pt.get("verdict")) == "PASS" else "FAIL"
                    out[name] = "FAIL" if out.get(name) == "FAIL" else verdict
    return out


def pack(shards, tag, out, run_url=None, now=None, workers=None):
    mod, ver, mc = tag_parts(tag)
    rows = collect(shards)
    pngs = [p for _, p in rows]
    if workers == 1 or len(pngs) < 4:
        measured = [measure(p) for p in pngs]
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            measured = list(ex.map(_measure_job, pngs, chunksize=4))
    shots = []
    out = pathlib.Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for (row, _png), (st, data, ext) in zip(rows, measured):
            fname = f"img/{row['playtest']}/{row['order']:02d}-{re.sub(r'[^A-Za-z0-9_.#-]', '_', row['label'])}.{ext}"
            z.writestr(fname, data)
            shots.append(dict(row, file=fname, **st))
        meta = {"schema": SCHEMA, "tag": tag, "mod": mod, "version": ver, "mc": mc, "run": run_url,
                "at": (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "shots": shots, "playtests": shard_verdicts(shards, mc)}
        z.writestr("shots.json", json.dumps(meta, indent=1) + "\n")
    return meta


def cmd_pack(a):
    meta = pack(a.shards, a.tag, a.out, a.run_url)
    n = len(meta["shots"])
    print(f"promotion-review: {a.tag}: {n} frame(s) from {len({s['playtest'] for s in meta['shots']})} playtest(s)"
          f" -> {a.out} ({pathlib.Path(a.out).stat().st_size // 1024} KiB)")
    return 0


# ── build (the review page) ──────────────────────────────────────────────────────────────────────────────────────
def gh(*args, binary=False):
    r = subprocess.run(["gh", *args], capture_output=True)
    if r.returncode != 0:
        raise Bad(f"gh {' '.join(args)}: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return r.stdout if binary else r.stdout.decode("utf-8")


def fetch_zip(repo, tag, dest):
    """The playtest-shots asset of the release `tag`, through GitHub's release-asset download."""
    assets = json.loads(gh("api", f"repos/{repo}/releases/tags/{tag}", "--jq", ".assets"))
    a = next((x for x in assets if x["name"].startswith("playtest-shots-") and x["name"].endswith(".zip")), None)
    if a is None:
        return None
    p = pathlib.Path(dest) / f"{tag}.zip"
    p.write_bytes(gh("api", "-H", "Accept: application/octet-stream", a["url"], binary=True))
    return p


def known_good_tag(repo, mod):
    try:
        out = gh("api", "-H", "Accept: application/vnd.github.raw+json",
                 f"repos/{repo}/contents/{known_good_path(mod)}?ref=gate-data")
    except Bad:
        return None
    return json.loads(out).get("tag")


def load_zip(p):
    z = zipfile.ZipFile(p)
    meta = json.loads(z.read("shots.json").decode("utf-8"))
    if meta.get("schema") != SCHEMA:
        raise Bad(f"{p}: shots.json schema {meta.get('schema')!r}, expected {SCHEMA}")
    return z, meta


def tile_delta(a, b):
    if not a or not b or len(a) != len(b):
        return None
    return round(sum(abs(x - y) for x, y in zip(a, b)) / len(a), 1)


# Missing-texture magenta is judged against the known good's frame (compare-gatec-shots.MAGENTA_GAP): a mod's own
# pink chat text and purple items read as magenta too, at 0.3-0.9% of a frame (measured on a real run), and the known
# good carries the same share. With no known-good frame, only a share no chat line or icon reaches is flagged.
MAGENTA_ALONE = 0.02


def frame_flags(s, base=None):
    f = []
    if s["mean"] < gshots.DARK_MEAN:
        f.append("dark")
    elif s["spread"] < gshots.FLAT_STDDEV:
        f.append("flat")
    if base is not None:
        if s["magenta"] - base.get("magenta", 0) > gshots.MAGENTA_GAP:
            f.append(f"magenta {s['magenta']:.1%} (known good {base.get('magenta', 0):.1%})")
    elif s["magenta"] > MAGENTA_ALONE:
        f.append(f"magenta {s['magenta']:.1%}")
    if s.get("step_verdict") == "FAIL":
        f.append("its step failed")
    return f


def why_missing(meta, playtest, ref):
    """Why a rung has no frame for a shot another column has (#391): from the rung's own shots.json alone.
    ref: that shot as another column has it (its step)."""
    mine = [s for s in meta["shots"] if s["playtest"] == playtest]
    if not mine:
        return "the playtest did not run on this rung (no frame of it)"
    failed = sorted({s["step"] for s in mine if s.get("step_verdict") == "FAIL" and s.get("step")})
    want = (ref or {}).get("step")
    if failed and (want is None or want > failed[0]):
        name = next((s.get("step_name") for s in mine if s.get("step") == failed[0]), None) or ""
        return f"not reached: the playtest failed at step {failed[0]}" + (f" ({name})" if name else "")
    if want is not None and not any(s.get("step") == want for s in mine):
        return f"step {want} took no frame on this rung"
    return "its step ran on this rung and took no frame by this name"


def compare(cols):
    """cols: [(name, meta)] with the known good first (or None). -> rows grouped by playtest, flags per cell."""
    kg = cols[0][1] if cols and cols[0][0] == "known good" else None
    keys = {}
    for _name, meta in cols:
        if meta is None:
            continue
        for pt in meta.get("playtests") or {}:          # a playtest that ran with no frame still gets its section
            keys.setdefault(pt, {})
        for s in meta["shots"]:
            keys.setdefault(s["playtest"], {}).setdefault(s["label"], s["order"])
    by = {n: ({s["key"]: s for s in m["shots"]} if m else None) for n, m in cols}
    out = []
    for pt in sorted(keys):
        rows = []
        for label in sorted(keys[pt], key=lambda l: (keys[pt][l], l)):
            key = f"{pt}/{label}"
            base = by.get("known good", {}).get(key) if kg else None
            cells = []
            for name, _meta in cols:
                shots = by[name]
                if shots is None:
                    cells.append({"col": name, "state": "no shots"})
                    continue
                s = shots.get(key)
                if s is None:
                    ref = next((by[n_][key] for n_, _m in cols if by[n_] and key in by[n_]), None)
                    why = why_missing(dict(cols)[name], pt, ref)
                    cells.append({"col": name, "state": "missing", "why": why,
                                  "flags": [f"missing on this rung: {why}"] if name != "known good" else []})
                    continue
                flags = frame_flags(s, base if name != "known good" else None)
                d = None
                if base is not None and name != "known good":
                    d = tile_delta(base.get("tiles"), s.get("tiles"))
                    if d is not None and d > CHANGED_TILE_DELTA:
                        flags.append(f"changed (tile Δ {d})")
                if base is None and kg is not None and name != "known good":
                    flags.append("new: no known-good frame")
                cells.append({"col": name, "state": "shot", "shot": s, "delta": d, "flags": flags})
            rows.append({"key": key, "label": label, "cells": cells})
        out.append({"playtest": pt, "rows": rows})
    return out


CSS = """:root{--bg:#fff;--fg:#1d1d1f;--muted:#6e6e73;--line:#e5e5ea;--card:#f5f5f7;--warn:#b25000;--bad:#c4302b;--ok:#1d7d3a}
@media(prefers-color-scheme:dark){:root{--bg:#1c1c1e;--fg:#f2f2f7;--muted:#98989f;--line:#38383a;--card:#2c2c2e;--warn:#ff9f0a;--bad:#ff6961;--ok:#4cd964}}
*{box-sizing:border-box}body{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;margin:0;padding:20px 14px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px}.muted{color:var(--muted)}
table.sum{border-collapse:collapse;margin:12px 0;font-size:14px}table.sum td,table.sum th{border-bottom:1px solid var(--line);padding:4px 10px;text-align:left}
.row{margin:14px 0 22px}.row h3{font-size:14px;margin:0 0 6px;font-weight:600}
.strip{display:flex;gap:10px;overflow-x:auto;padding-bottom:6px;scroll-snap-type:x proximity}
.cell{flex:0 0 min(78vw,360px);background:var(--card);border-radius:8px;padding:6px;scroll-snap-align:start}
.cell img{width:100%;border-radius:5px;display:block}.cell .h{font-size:12px;font-weight:600;margin-bottom:4px}
.cell.kg{outline:2px solid var(--ok)}.flag{color:var(--warn);font-size:12px}.flag.bad{color:var(--bad)}
.note{background:var(--card);border-left:3px solid var(--warn);padding:6px 10px;margin:6px 0;font-size:14px}
.missing{height:120px;display:flex;align-items:center;justify-content:center;color:var(--muted);font-size:13px}
.v-PASS{color:var(--ok)}.v-FAIL{color:var(--bad)}
details.pt{border-top:1px solid var(--line);margin:18px 0}details.pt>summary{cursor:pointer;list-style:none;padding:10px 0}
details.pt>summary h2{display:inline;margin:0}.vb{display:inline-block;font-size:12px;border-radius:10px;padding:1px 8px;
margin:2px 4px 2px 0;background:var(--card)}.vb.v-FAIL{outline:1px solid var(--bad)}.vb.v-none{color:var(--muted)}
.heroes{border-left:3px solid var(--ok);padding-left:10px;margin:8px 0 16px}.heroes>h3{margin:4px 0}
.scrubbar{display:flex;flex-wrap:wrap;align-items:center;gap:10px;position:sticky;top:0;background:var(--bg);
padding:8px 0;z-index:1}.scrubbar input[type=range]{flex:1 1 220px;min-width:160px}
.scrubbar button{font:inherit;font-size:12px;border:1px solid var(--line);background:var(--card);color:var(--fg);
border-radius:6px;padding:2px 8px;cursor:pointer}.scrubbar button.bad{color:var(--bad)}
html.js .scrub:not(.all) .srow:not(.on){display:none}"""

# The scrubber: one slider per playtest moves every column to the same shot (JS adds class `js`; without it every row
# shows, as before). Keys: left/right on the focused slider; a flagged shot's button jumps to it.
SCRUB_JS = """document.documentElement.classList.add('js');
document.querySelectorAll('.scrub').forEach(function(sc){
  var rows=sc.querySelectorAll('.srow'), r=sc.querySelector('input[type=range]'), lab=sc.querySelector('.slab');
  function show(i){rows.forEach(function(x,j){x.classList.toggle('on',j==i)});r.value=i;
    lab.textContent=(i+1)+' / '+rows.length+': '+rows[i].getAttribute('data-label');}
  r.addEventListener('input',function(){show(+r.value)});
  sc.querySelectorAll('button[data-i]').forEach(function(b){b.addEventListener('click',function(){show(+b.getAttribute('data-i'))})});
  var all=sc.querySelector('input.all');
  if(all)all.addEventListener('change',function(){sc.classList.toggle('all',all.checked)});
  show(0);
});"""

HERO = re.compile(r"^hero(?:[-_.#].*)?$", re.I)     # `@shot hero-boss-down`: pinned at the top of its playtest


JUMP_CAP = 8


def is_hero(label):
    return bool(HERO.match(label or ""))


def verdicts(cols, playtest):
    """{column: PASS | FAIL | "no shots" (the rung has no screenshots at all) | None (not run there)} for one playtest:
    the rung's recorded verdict (shots.json "playtests", written by pack from the shards), else its frames' (a zip
    packed before that field)."""
    out = {}
    for name, meta in cols:
        if meta is None:
            out[name] = "no shots"
            continue
        if playtest in (meta.get("playtests") or {}):
            out[name] = meta["playtests"][playtest]
            continue
        vs = {s.get("playtest_verdict") for s in meta.get("shots", []) if s["playtest"] == playtest}
        out[name] = None if not vs else ("PASS" if vs == {"PASS"} else "FAIL")
    return out


def page(title, cols, groups, notes):
    e = html.escape
    flagged = [(g["playtest"], r) for g in groups for r in g["rows"]
               if any(c.get("flags") for c in r["cells"])]
    head = ["<table class='sum'><tr><th>column</th><th>tag</th><th>frames</th><th>playtests failed</th></tr>"]
    for name, meta in cols:
        if meta is None:
            head.append(f"<tr><td>{e(name)}</td><td colspan=3 class='muted'>no screenshots for this rung</td></tr>")
            continue
        failed = sorted({s["playtest"] for s in meta["shots"] if s.get("playtest_verdict") != "PASS"}
                        | {p_ for p_, v_ in (meta.get("playtests") or {}).items() if v_ != "PASS"})
        run = f" · <a href='{e(meta['run'])}'>run</a>" if meta.get("run") else ""
        head.append(f"<tr><td>{e(name)}</td><td>{e(meta['tag'])}{run}</td><td>{len(meta['shots'])}</td>"
                    f"<td class='{'v-FAIL' if failed else 'v-PASS'}'>{e(', '.join(failed) or 'none')}</td></tr>")
    head.append("</table>")
    body = [f"<h1>{e(title)}</h1>",
            "<p class='muted'>Playtest screenshots before promotion, one section per playtest with its verdict on each "
            "rung: its hero shots first, then a slider that shows the same shot on every rung at once (arrow keys "
            "step; ⚑ jumps to a flagged one; \"show all\" lists them). The known good is on the left (green outline). Flags are for a person to look at, never a verdict: a tile Δ "
            "is how far the frame's brightness moved from the known good, and mobs, weather and anything a model made "
            "move between runs.</p>", "".join(head),
            f"<p><b>{len(flagged)}</b> of {sum(len(g['rows']) for g in groups)} shot(s) flagged.</p>"]
    def cell(r, c):
        kgc = " kg" if c["col"] == "known good" else ""
        if c["state"] != "shot":
            return (f"<div class='cell{kgc}'><div class='h'>{e(c['col'])}</div>"
                    f"<div class='missing'>{e(c['state'])}" + (f": {e(c['why'])}" if c.get("why") else "") + "</div></div>")
        s = c["shot"]
        step = f"step {s['step']} {s.get('step_name') or ''}" if s.get("step") else ""
        fl = "".join(f"<div class='flag{' bad' if f.startswith(('dark', 'flat', 'magenta', 'missing', 'its step')) else ''}'>⚑ {e(f)}</div>"
                     for f in c.get("flags") or [])
        d = f" · Δ {c['delta']}" if c.get("delta") is not None else ""
        img = f"<img loading='lazy' src='{e(c['src'])}' alt='{e(r['key'])} on {e(c['col'])}'>"
        return (f"<div class='cell{kgc}'><div class='h'>{e(c['col'])} <span class='muted'>{e(step)}{d}</span></div>"
                + (img if c.get("inline") else f"<a href='{e(c['src'])}'>{img}</a>") + f"{fl}</div>")

    def row(r, cls="row"):
        out = [f"<div class='{cls}' id='{e(r['key'])}' data-label='{e(r['label'])}'><h3>{e(r['label'])}</h3>"]
        if notes.get(r["key"]):
            out.append(f"<div class='note'>{e(notes[r['key']])}</div>")
        out.append("<div class='strip'>" + "".join(cell(r, c) for c in r["cells"]) + "</div></div>")
        return "".join(out)

    for g in groups:
        vs = verdicts(cols, g["playtest"])
        badges = "".join(f"<span class='vb v-{v if v in ('PASS', 'FAIL') else 'none'}'>{e(n)}: {v or 'not run'}</span>"
                         for n, v in vs.items())
        hot = any(v == "FAIL" for v in vs.values()) or any(c.get("flags") for r in g["rows"] for c in r["cells"])
        heroes = [r for r in g["rows"] if is_hero(r["label"])]
        rest = [r for r in g["rows"] if not is_hero(r["label"])]
        body.append(f"<details class='pt' id='pt-{e(g['playtest'])}'{' open' if hot else ''}><summary>"
                    f"<h2>{e(g['playtest'])}</h2> {badges}</summary>")
        if not g["rows"]:
            body.append("<p class='muted'>no screenshot on any rung: it ended before its first @shot (its verdict is "
                        "above; the run's log has why)</p>")
        if heroes:
            body.append("<div class='heroes'><h3>Hero shots</h3>" + "".join(row(r) for r in heroes) + "</div>")
        if rest:
            flagged_i = [i for i, r in enumerate(rest) if any(c.get("flags") for c in r["cells"])]
            jumps = "".join(f"<button type='button' class='bad' data-i='{i}'>⚑ {e(rest[i]['label'])}</button>"
                            for i in flagged_i[:JUMP_CAP])
            if len(flagged_i) > JUMP_CAP:        # a rung missing the whole playtest flags every row: no wall of buttons
                jumps += f"<span class='muted'>+{len(flagged_i) - JUMP_CAP} more flagged (show all)</span>"
            body.append(f"<div class='scrub'><div class='scrubbar'><input type='range' min='0' max='{len(rest) - 1}' "
                        f"value='0' aria-label='shot of {e(g['playtest'])}'><span class='slab muted'></span>{jumps}"
                        f"<label class='muted'><input type='checkbox' class='all'> show all</label></div>"
                        + "".join(row(r, "row srow") for r in rest) + "</div>")
        body.append("</details>")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' "
            f"content='width=device-width,initial-scale=1'><title>{e(title)}</title><style>{CSS}</style></head>"
            f"<body>{''.join(body)}<script>{SCRUB_JS}</script></body></html>\n")


SINGLE_FILE_WIDTH = 480


def inline_image(data, name, max_width=SINGLE_FILE_WIDTH):
    """A frame as a data: URI for --single-file (small_image's bytes)."""
    import base64
    mime, data = small_image(data, name, max_width)
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def small_image(data, name, max_width=SINGLE_FILE_WIDTH):
    """(mime, bytes) of a frame for --single-file: scaled down to max_width (a JPEG, quality 70) when Pillow is
    importable, else as it is."""
    mime = "image/png" if name.lower().endswith(".png") else "image/jpeg"
    Image = None
    if not os.environ.get("PROMOTION_REVIEW_NO_PIL"):
        try:
            from PIL import Image  # optional: present in CI
        except ImportError:
            Image = None
    if Image is not None:
        im = Image.open(io.BytesIO(data)).convert("RGB")
        if im.width > max_width:
            im = im.resize((max_width, max(1, round(im.height * max_width / im.width))))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=70, optimize=True)
        data, mime = buf.getvalue(), "image/jpeg"
    return mime, data


def build(out, cols_zips, notes=None, title=None, single_file=False, max_width=SINGLE_FILE_WIDTH):
    """cols_zips: [(column name, zip path or None)], the known good first when there is one. single_file: every image
    inside index.html (inline_image), no img/ folder."""
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cols, zips = [], {}
    for name, p in cols_zips:
        if p is None:
            cols.append((name, None))
            continue
        z, meta = load_zip(p)
        zips[name] = z
        cols.append((name, meta))
    groups = compare(cols)
    for g in groups:
        for r in g["rows"]:
            for c in r["cells"]:
                if c["state"] != "shot":
                    continue
                data = zips[c["col"]].read(c["shot"]["file"])
                if single_file:
                    c["src"], c["inline"] = inline_image(data, c["shot"]["file"], max_width), True
                    continue
                safe = re.sub(r"[^A-Za-z0-9_.-]", "_", c["col"])
                dest = f"img/{safe}/{c['shot']['file'][4:]}"
                (out / dest).parent.mkdir(parents=True, exist_ok=True)
                (out / dest).write_bytes(data)
                c["src"] = dest
    notes = notes or {}
    mods = sorted({m["mod"] for _, m in cols if m})
    title = title or f"Promotion review: {', '.join(mods)}"
    (out / "index.html").write_text(page(title, cols, groups, notes), encoding="utf-8")
    review = {"schema": SCHEMA, "title": title,
              "columns": [{"name": n, "tag": m["tag"] if m else None, "run": m.get("run") if m else None}
                          for n, m in cols],
              "flagged": [{"key": r["key"], "cells": [{"col": c["col"], "flags": c["flags"],
                                                       "src": None if c.get("inline") else c.get("src")}
                                                      for c in r["cells"] if c.get("flags")]}
                          for g in groups for r in g["rows"] if any(c.get("flags") for c in r["cells"])],
              "shots": sum(len(g["rows"]) for g in groups),
              "playtests": [{"playtest": g["playtest"], "verdicts": verdicts(cols, g["playtest"]),
                             "heroes": [r["key"] for r in g["rows"] if is_hero(r["label"])]} for g in groups]}
    (out / "review.json").write_text(json.dumps(review, indent=1) + "\n", encoding="utf-8")
    return review


def cmd_build(a):
    notes = json.loads(pathlib.Path(a.notes).read_text(encoding="utf-8")) if a.notes else {}
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="promotion-review-"))
    cols = []
    try:
        if a.zip:
            if a.known_good:
                cols.append(("known good", pathlib.Path(a.known_good)))
            for p in a.zip:
                with zipfile.ZipFile(p) as z:
                    cols.append((json.loads(z.read("shots.json").decode("utf-8"))["mc"], pathlib.Path(p)))
        else:
            if not a.repo or not a.tag:
                raise Bad("give --repo with --tag (one per rung), or --zip")
            mod = tag_parts(a.tag[0])[0]
            kg = a.known_good or known_good_tag(a.repo, mod)
            if kg:
                p = fetch_zip(a.repo, kg, tmp)
                cols.append(("known good", p))
                print(f"promotion-review: known good {kg}" + ("" if p else " (it has no screenshots)"))
            else:
                print(f"promotion-review: no known good for {mod} yet (gate-data {known_good_path(mod)}): "
                      f"every frame shows as new")
            for t in a.tag:
                cols.append((tag_parts(t)[2], fetch_zip(a.repo, t, tmp)))
        review = build(a.out, cols, notes, a.title, single_file=a.single_file, max_width=a.max_width)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    size = (pathlib.Path(a.out) / "index.html").stat().st_size
    print(f"promotion-review: {a.out}/index.html: {review['shots']} shot(s), {len(review['flagged'])} flagged"
          f" (review.json lists them)" + (f"; one file, {size // 1024} KiB" if a.single_file else ""))
    return 0


# ── self-check ───────────────────────────────────────────────────────────────────────────────────────────────────
def _png(path, w, h, rgb):
    import struct, zlib
    raw = b"".join(b"\x00" + b"".join(bytes(rgb(x, y)) for x in range(w)) for y in range(h))
    def chunk(k, d):
        return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xffffffff)
    pathlib.Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                                   + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _fake_run(root, tag, frames, fail=None):
    """A downloaded shard as playtest-ci's record job sees it: frames = {playtest: [(label, rgb fn)]}."""
    mc = tag_parts(tag)[2]
    sh = pathlib.Path(root) / "playtest-leg-1"
    pts = {}
    for pt, shots in frames.items():
        fd = sh / pt / mc / "frames"
        fd.mkdir(parents=True)
        names = []
        for i, (label, rgb) in enumerate(shots, 1):
            n = f"{i:02d}-{label}.png"
            _png(fd / n, 32, 18, rgb)
            names.append(n)
        verdict = "FAIL" if pt == fail else "PASS"
        (fd / "playtest-result.json").write_text(json.dumps({"steps": [
            {"n": 1, "name": "the step", "verdict": verdict, "shots": names}]}), encoding="utf-8")
        pts[pt] = {"script": f"p/{pt}.playtest", "verdict": verdict, "versions": [{"mc": mc, "verdict": verdict}]}
    (sh / "shard.json").write_text(json.dumps({"tag": tag, "leg": "leg", "shard": 1, "playtests": pts}),
                                   encoding="utf-8")
    return root


def self_check():
    bad = []

    def expect(c, msg):
        if not c:
            bad.append("FAIL: " + msg)

    expect(tag_parts("examplemod-1.0.24-mc1.21.8") == ("examplemod", "1.0.24", "1.21.8"), "a tag's parts")
    expect(tag_parts("world-a-0.1.9-mc26.3-r2") == ("world-a", "0.1.9", "26.3"), "a hyphenated mod, a -rN tag")
    try:
        tag_parts("nightly")
        expect(False, "a tag with no version is refused")
    except Bad:
        pass
    grey = lambda x, y: (120, 130, 110)
    sky = lambda x, y: (90, 140, 230) if y < 9 else (70, 120, 60)
    black = lambda x, y: (0, 0, 0)
    pink = lambda x, y: (248, 0, 248) if (x + y) % 2 else (0, 0, 0)
    chat = lambda x, y: (250, 80, 250) if y == 12 and x < 3 else sky(x, y)   # a pink chat line: 3 of 576 px, 0.5%
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        kg = pack(_fake_run(td / "a", "examplemod-1.0.0-mc1.21.8", {"1-arrive": [("arrived", sky), ("step-1-end", sky)],
                                                                   "2-wish": [("made", grey)], "4-chat": [("said", chat)]}),
                  "examplemod-1.0.0-mc1.21.8", td / "kg.zip", "https://ci/run/1", workers=1)
        expect(len(kg["shots"]) == 4 and kg["mod"] == "examplemod", f"pack: 3 frames, the mod: {kg}")
        s0 = kg["shots"][0]
        expect(s0["key"] == "1-arrive/arrived" and s0["step"] == 1 and s0["step_verdict"] == "PASS"
               and len(s0["tiles"]) == gshots.TILES_X * gshots.TILES_Y, f"a frame's row: {s0}")
        expect(abs(s0["mean"] - (sum(sky(0, 0)) / 3 + sum(sky(0, 17)) / 3) / 2) < 1, "the mean is measured")
        r1 = pack(_fake_run(td / "b", "examplemod-1.0.1-mc1.21.8", {"1-arrive": [("arrived", sky), ("step-1-end", black)],
                                                                   "2-wish": [("made", pink)], "4-chat": [("said", chat)]},
                                 fail="2-wish"),
                  "examplemod-1.0.1-mc1.21.8", td / "r1.zip", workers=1)
        r2 = pack(_fake_run(td / "c", "examplemod-1.0.1-mc26.3", {"1-arrive": [("arrived", grey)],
                                                                 "3-new": [("first", sky)]}),
                  "examplemod-1.0.1-mc26.3", td / "r2.zip", workers=1)
        rev = build(td / "page", [("known good", td / "kg.zip"), ("1.21.8", td / "r1.zip"), ("26.3", td / "r2.zip"),
                                  ("1.21.10", None)], {"1-arrive/arrived": "a cow moved; fine"})
        fl = {(f["key"], c["col"]): c["flags"] for f in rev["flagged"] for c in f["cells"]}
        expect(fl.get(("1-arrive/arrived", "1.21.8")) is None, f"an unchanged frame is not flagged: {fl}")
        expect(any(x.startswith("dark") for x in fl.get(("1-arrive/step-1-end", "1.21.8"), [])), "a black frame: dark")
        expect(any(x.startswith("magenta") for x in fl.get(("2-wish/made", "1.21.8"), [])), "missing texture: magenta")
        expect(fl.get(("4-chat/said", "1.21.8")) is None, f"pink chat the known good shows too is not magenta: {fl}")
        alone = build(td / "page-alone", [("1.21.8", td / "r1.zip")])
        fa = {(f["key"], c["col"]): c["flags"] for f in alone["flagged"] for c in f["cells"]}
        expect(fa.get(("4-chat/said", "1.21.8")) is None, f"no known good: a pink chat line is not magenta: {fa}")
        expect(any(x.startswith("magenta") for x in fa.get(("2-wish/made", "1.21.8"), [])),
               f"no known good: a missing texture still is: {fa}")
        expect("its step failed" in fl.get(("2-wish/made", "1.21.8"), []), "a failed step is flagged")
        expect(any(x.startswith("changed") for x in fl.get(("1-arrive/arrived", "26.3"), [])), "a changed frame")
        miss = fl.get(("1-arrive/step-1-end", "26.3"), [])
        expect(any(x.startswith("missing on this rung: ") for x in miss), f"a frame a rung did not shoot, and why: {miss}")
        expect(any(x == "missing on this rung: the playtest did not run on this rung (no frame of it)"
                   for x in fl.get(("2-wish/made", "26.3"), [])), f"a playtest a rung did not run: {fl.get(('2-wish/made', '26.3'))}")
        expect("not reached: the playtest failed at step 2 (fight)" == why_missing(
                   {"shots": [{"playtest": "p", "step": 1, "step_verdict": "PASS"},
                              {"playtest": "p", "step": 2, "step_name": "fight", "step_verdict": "FAIL"}]}, "p", {"step": 3})
               and why_missing({"shots": [{"playtest": "p", "step": 1, "step_verdict": "PASS"}]}, "p", {"step": 2})
               == "step 2 took no frame on this rung", "why_missing: a failed earlier step, a step with no frame")
        expect("new: no known-good frame" in fl.get(("3-new/first", "26.3"), []), "a frame with no known good")
        h = (td / "page" / "index.html").read_text(encoding="utf-8")
        # #391: a section per playtest with each rung's verdict, its hero shots first, a scrubber over the rest
        pts = {x["playtest"]: x for x in rev["playtests"]}
        expect(pts["2-wish"]["verdicts"] == {"known good": "PASS", "1.21.8": "FAIL", "26.3": None, "1.21.10": "no shots"}
               and pts["1-arrive"]["verdicts"]["26.3"] == "PASS", f"verdicts per playtest and rung: {pts}")
        sec = h.split("id='pt-2-wish'", 1)[1].split("</details>", 1)[0]
        expect(" open>" in h.split("id='pt-2-wish'", 1)[1][:10] and "1.21.8: FAIL" in sec and "26.3: not run" in sec,
               "a failing playtest's section is open, with each rung's verdict")
        expect("class='scrub'" in h and "type='range'" in h and "<script>" in h and "srow" in h
               and h.count("class='row srow'") == rev["shots"] - sum(len(x["heroes"]) for x in rev["playtests"]),
               "every non-hero shot is in a scrubber (all rendered: without JS they all show)")
        expect("data-i='" in h.split("id='pt-1-arrive'", 1)[1].split("</details>", 1)[0],
               "a flagged shot has a jump button in its scrubber")
        expect("a cow moved; fine" in h and "no screenshots for this rung" in h and "known good" in h
               and "prefers-color-scheme" in h and "viewport" in h, "the page: notes, an empty rung, dark mode, phone")
        expect(all((td / "page" / c["src"]).is_file() for f in rev["flagged"] for c in f["cells"] if c.get("src")),
               "every flagged cell's image is on disk beside the page")
        # #412 review: a playtest that failed before its first @shot has no frame; its shard's verdict still says FAIL
        ez = pack(_fake_run(td / "e", "examplemod-1.0.1-mc26.3", {"1-arrive": [("arrived", sky)], "6-early": []},
                            fail="6-early"), "examplemod-1.0.1-mc26.3", td / "ez.zip", workers=1)
        erev = build(td / "page-early", [("known good", td / "kg.zip"), ("26.3", td / "ez.zip")])
        eh = (td / "page-early" / "index.html").read_text(encoding="utf-8")
        ept = {x["playtest"]: x["verdicts"] for x in erev["playtests"]}
        expect(ez["playtests"] == {"1-arrive": "PASS", "6-early": "FAIL"} and ept.get("6-early") == {"known good": None, "26.3": "FAIL"}
               and "id='pt-6-early' open" in eh and "26.3: FAIL" in eh and "no screenshot on any rung" in eh
               and "6-early" in eh.split("<table class='sum'>", 1)[1].split("</table>", 1)[0],
               f"a playtest failed with no frame: FAIL in its own section and the summary: {ept} {ez.get('playtests')}")
        hz = pack(_fake_run(td / "h", "examplemod-1.0.1-mc1.21.8", {"5-boss": [("hero-boss-down", sky), ("approach", grey)]}),
                  "examplemod-1.0.1-mc1.21.8", td / "hz.zip", workers=1)
        hrev = build(td / "page-hero", [("1.21.8", td / "hz.zip")])
        hh = (td / "page-hero" / "index.html").read_text(encoding="utf-8")
        expect(hrev["playtests"][0]["heroes"] == ["5-boss/hero-boss-down"] and "Hero shots" in hh
               and hh.index("hero-boss-down") < hh.index("class='scrub'") and hh.count("class='row srow'") == 1
               and is_hero("Hero") and is_hero("hero_2") and not is_hero("heroic-end"),
               f"a shot named hero-* is pinned above the scrubber: {hrev['playtests']}")
        one = build(td / "page-one", [("known good", td / "kg.zip"), ("1.21.8", td / "r1.zip")], single_file=True)
        h1 = (td / "page-one" / "index.html").read_text(encoding="utf-8")
        expect(not (td / "page-one" / "img").exists() and "src='data:image/" in h1 and "src='img/" not in h1
               and "<a href='data:" not in h1 and h1.count("src='data:image/") == 8
               and all(c["src"] is None for f in one["flagged"] for c in f["cells"]),
               "--single-file: every image inside index.html, no img/, no link to a copy, review.json without data")
        try:
            from PIL import Image
        except ImportError:
            Image = None
        if Image is not None:       # with Pillow (CI), a wide frame is scaled down to --max-width as a JPEG
            buf = io.BytesIO()
            Image.new("RGB", (1920, 1080), (90, 140, 230)).save(buf, "PNG")
            mime, data = small_image(buf.getvalue(), "x.png", 480)
            small = Image.open(io.BytesIO(data))
            expect(mime == "image/jpeg" and small.size == (480, 270)
                   and inline_image(buf.getvalue(), "x.png", 480).startswith("data:image/jpeg;base64,"),
                   f"--single-file: a 1920x1080 frame becomes a 480x270 JPEG: {small.size}")
        os.environ["PROMOTION_REVIEW_NO_PIL"] = "1"
        try:
            plain = pack(_fake_run(td / "d", "examplemod-1.0.0-mc1.21.8", {"1-arrive": [("arrived", sky)]}),
                         "examplemod-1.0.0-mc1.21.8", td / "plain.zip", workers=1)
        finally:
            del os.environ["PROMOTION_REVIEW_NO_PIL"]
        expect(plain["shots"][0]["file"].endswith(".png") and plain["shots"][0]["tiles"] == kg["shots"][0]["tiles"],
               "without Pillow: the PNG kept, the same measures")
        rev0 = build(td / "page0", [("1.21.8", td / "r1.zip")])
        expect(rev0["shots"] == 4 and not any("new: no known-good frame" in c["flags"] for f in rev0["flagged"]
                                              for c in f["cells"]), "no known good at all: nothing is called new")
    print("\n".join(bad) or "self-check: OK")
    return 1 if bad else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--self-check"]:
        return self_check()
    ap = argparse.ArgumentParser(prog="promotion-review", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("pack", help="a run's frames and measures -> playtest-shots-<mc>.zip (CI)")
    s.add_argument("--shards", required=True)
    s.add_argument("--tag", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--run-url")
    s = sub.add_parser("build", help="the review page: the known good, then a column per rung")
    s.add_argument("--out", required=True)
    s.add_argument("--repo", help="owner/repo whose releases carry the zips")
    s.add_argument("--tag", action="append", help="a rung's release tag, in ladder order (repeat)")
    s.add_argument("--zip", action="append", help="a rung's zip on disk instead (repeat)")
    s.add_argument("--known-good", help="the known good's tag (or zip, with --zip); default: gate-data's pointer")
    s.add_argument("--notes", help='JSON {"<playtest>/<shot>": "note"}: the reviewer\'s words under a row')
    s.add_argument("--title")
    s.add_argument("--single-file", action="store_true", help="every image inside index.html (data: URIs), no img/")
    s.add_argument("--max-width", type=int, default=SINGLE_FILE_WIDTH, help="--single-file: frames scaled to this width")
    a = ap.parse_args(argv)
    try:
        return {"pack": cmd_pack, "build": cmd_build}[a.cmd](a)
    except Bad as e:
        print(f"promotion-review: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
