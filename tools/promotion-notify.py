#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tell the plan owner the promotion review is ready: the round's carrier playtests, collected, on one comment (#413).

    python3 tools/promotion-notify.py build --plan OWNER/REPO#N --out DIR (--config FILE | --fork OWNER/REPO ...)
                                            [--playtest-gate] [--tag OWNER/REPO=TAG ...] [--wait-minutes M] [--poll S]
                                            [--upload]
    python3 tools/promotion-notify.py post  --out DIR [--link KEY=URL ...] [--dry-run]
    python3 tools/promotion-notify.py --self-check

WHY. Port CI's release job starts the carrier playtests on every pre-release it cuts (playtest-ci.yml, dispatched with
the tag), but nothing collected them: in the 2026-12-06 round a person built the promotion-review page by hand and
the plan owner got no word that it was waiting. This is the round's step that does it (keep-current "The weekly
round", the `round:review` job of tools/round.py, once every release step has ended); it runs by hand the same way.

`build` reads the round's pre-release tags -- the `--tag` ones (round.py passes what its releases cut), else, per fork
of the set, the newest pre-release per mod and Minecraft version among those published since the plan issue opened or
named by a comment on it (tools/plan-promote.py round_tags, what a bare `/promote` takes). Only a repository with
playtest-ci.yml (tools/playtest-ci.py) is read; a tag no leg of its `.github/playtest-ci.json` runs for is "no
playtests". It then waits, in ONE blocking loop, for each remaining tag's record (`playtest/<tag>.json` on the
repository's gate-data branch) until every one is in or the time limit passes (--wait-minutes, default 180, counted
from the newest tag's release: a Windows leg's own limit). Per repository and mod it builds the promotion-review
page with `--single-file` against the mod's known good (tools/promotion-review.py build: one index.html, every frame
inside it), from the tags whose record came in; with --upload it puts a copy on the newest of those tags' releases as
`promotion-review.html` (replacing an older one), so the page stays with the builds (the round passes it only when its
`allow` list has pre-release: the asset goes on a pre-release the round cut). It writes DIR/notify.json and
prints one `page: <key> <path>` line per page: the round's job publishes each page where the owner can open it on a
phone (a private Claude artifact) and passes the links to `post`.

`post` writes ONE comment on the plan issue per fork set, or updates the one it wrote before (it carries a marker
naming the fork set, so two rounds that share a plan issue keep a comment each; a re-cut `-rN` re-run updates it): per rung its tag and verdict -- green, red (what failed, the run), no record yet,
no playtests -- each page's link (else the release-asset copy), and the exact lines to reply with: `/promote` (the
owner played them: always promotes, plan-promote notes a red or missing record) and, with "playtest_gate": true,
`/promote verified <the green versions>` (the playtests accepted them; only a green record is promoted). The comment
is the notification: GitHub's own email and mobile push. Nothing here promotes; `/promote` stays the owner's.
Exit 0 done (nothing to review included); 1 a GitHub call failed; 2 bad input. Standard library only.
"""
import argparse, datetime, importlib.util, json, os, pathlib, re, subprocess, sys, tempfile, time

TOOLS = pathlib.Path(__file__).resolve().parent
MARK = "<!-- mmvu:promotion-review -->"      # the unscoped marker a comment before #425 carries
SCOPED = "<!-- mmvu:promotion-review fork={} -->"


def forks_of(data):
    """The fork set a review comment is for, lower case, sorted: notify.json's `forks` (build's --fork / --config),
    else the rows' repositories (a notify.json written before #425)."""
    return sorted({f.lower() for f in data.get("forks") or [r["repo"] for r in data.get("rows") or []]})


def marker(data):
    """The comment's marker, scoped to its fork set: two rounds that share one plan issue (a library's, then its
    dependent's) each keep their own comment (#425)."""
    return SCOPED.format(",".join(forks_of(data)))


def is_ours(body, data):
    """The plan issue's comment `post` updates: the one with this fork set's marker; or, for a single-fork set, a
    comment with the old unscoped marker whose every table row is that fork's."""
    body = body or ""
    if marker(data) in body:
        return True
    fs = forks_of(data)
    if len(fs) != 1 or not re.search(r"^" + re.escape(MARK) + r"$", body, re.M):
        return False
    repos = {m.group(1).lower() for m in re.finditer(r"^\| ([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+) \| ", body, re.M)}
    return repos <= set(fs)
PLAYTEST_WF = "playtest-ci.yml"
ASSET = "promotion-review.html"
PLAN_RE = re.compile(r"^(?P<repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(?P<n>\d+)$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
TAG_RE = re.compile(r"^(?P<mod>.+?)-\d[^-]*-mc(?P<mc>\d+\.\d+(?:\.\d+)?)(?:-r(?P<r>\d+))?$")


class Bad(Exception):
    pass


def load(name, file):
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, TOOLS / file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def mc_key(v):
    return tuple(int(x) for x in v.split("."))


def parts(tag):
    """'mod-1.2-mc1.21.8-r2' -> ('mod', '1.21.8', 2)."""
    m = TAG_RE.match(tag or "")
    if not m:
        raise Bad(f"not a release tag (<mod>-<version>-mc<minecraft>[-rN]): {tag!r}")
    return m.group("mod"), m.group("mc"), int(m.group("r") or 0)


def utc(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))


# ---------------------------------------------------------------- which tags, and what their records say

def newest_per_rung(releases, tags):
    """The newest of `tags` per mod and Minecraft version (by release creation time, then -rN): a re-cut replaces its
    rung. -> {tag: created_at}"""
    made = {r["tag_name"]: r.get("created_at") or "" for r in releases if r.get("tag_name") in tags}
    best = {}
    for t in tags:
        mod, mc, r = parts(t)
        key = (made.get(t, ""), r)
        if (mod, mc) not in best or key > best[(mod, mc)][1]:
            best[(mod, mc)] = (t, key)
    return {t: made.get(t, "") for t, _k in best.values()}


def has_playtests(api, repo):
    """playtest-ci.yml is an active workflow of `repo` (it runs from the default branch)."""
    try:
        return (api(f"/repos/{repo}/actions/workflows/{PLAYTEST_WF}") or {}).get("state") == "active"
    except Exception:       # noqa: BLE001 -- a 404: none
        return False


def legs_run(pc, cfg_text, repo, tag):
    """Does any leg of the repository's playtest-ci.json run for `tag`? (None: the config could not be read -- wait.)"""
    if cfg_text is None:
        return None
    cfg = pc.load_config(cfg_text, repo)
    return bool(pc.legs_for(cfg, pc.tag_mc(tag), tag))


def record_state(pp, repo, tag, fetch):
    """('green'|'red'|'none', why, run url) from the tag's record on gate-data (plan-promote's reader)."""
    ok, why, run = pp.playtest_record(repo, tag, fetch)
    if ok:
        return "green", "", run
    if why.startswith("no playtest record"):
        return "none", why, run
    return "red", why, run


def plan_tags(api, k, pp, plan_repo, number, repo):
    """The round's pre-release tags of `repo` when the driver named none: plan-promote's round_tags."""
    issue = api(f"/repos/{plan_repo}/issues/{number}") or {}
    comments = k.gh_pages(f"/repos/{plan_repo}/issues/{number}/comments", api)
    releases = k.gh_pages(f"/repos/{repo}/releases", api)
    return releases, pp.round_tags(releases, comments, issue.get("created_at") or "")


def collect(a, api, fetch, k, pp, pc, sleep=time.sleep, clock=None, say=print):
    """The rows of the comment, one per rung, after waiting for the records. -> (rows, waited minutes)."""
    clock = clock or (lambda: datetime.datetime.now(datetime.timezone.utc))
    m = PLAN_RE.match(a.plan or "")
    if not m:
        raise Bad(f"--plan {a.plan!r}: OWNER/REPO#N")
    plan_repo, number = m.group("repo"), int(m.group("n"))
    given = {}
    for x in a.tag or []:
        repo, _, tag = x.partition("=")
        if not REPO_RE.match(repo) or not tag:
            raise Bad(f"--tag {x!r}: OWNER/REPO=TAG")
        parts(tag)
        given.setdefault(repo.lower(), set()).add(tag)      # GitHub's names are case-insensitive
    rows = []
    for repo in a.fork:
        if not has_playtests(api, repo):
            say(f"promotion-notify: {repo}: no carrier playtests (no active {PLAYTEST_WF}): left out")
            continue
        if repo.lower() in given:
            releases = k.gh_pages(f"/repos/{repo}/releases", api)
            tags = given[repo.lower()]
        elif a.tag:
            continue        # the driver named the round's tags: a fork with none cut nothing this round
        else:
            releases, tags = plan_tags(api, k, pp, plan_repo, number, repo)
        try:                # the config playtest-ci.yml reads: the default branch's
            cfg_text = fetch(repo, (api(f"/repos/{repo}") or {}).get("default_branch") or "main",
                             ".github/playtest-ci.json")
        except Exception:   # noqa: BLE001 -- unreadable: every tag is waited for
            cfg_text = None
        for tag, made in sorted(newest_per_rung(releases, tags).items(), key=lambda kv: (parts(kv[0])[0], mc_key(parts(kv[0])[1]))):
            mod, mc, _r = parts(tag)
            runs = legs_run(pc, cfg_text, repo, tag)
            rows.append({"repo": repo, "mod": mod, "mc": mc, "tag": tag, "made": made,
                         "state": "skip" if runs is False else "none", "why": "", "run": None})
    if not rows:
        return rows, 0
    start = clock()
    newest = max((utc(r["made"]) for r in rows if r["made"]), default=start)
    deadline = newest + datetime.timedelta(minutes=a.wait_minutes)
    while True:
        for r in rows:
            if r["state"] in ("none",):
                r["state"], r["why"], r["run"] = record_state(pp, r["repo"], r["tag"], fetch)
        left = [r["tag"] for r in rows if r["state"] == "none"]
        if not left:
            break
        if clock() >= deadline:
            say(f"promotion-notify: the time limit passed with no record for {', '.join(left)}")
            break
        say(f"promotion-notify: waiting for {len(left)} record(s): {', '.join(left)} (until {deadline:%H:%M} UTC)")
        sleep(a.poll)
    return rows, int((clock() - start).total_seconds() // 60)


# ---------------------------------------------------------------- the pages

def key_of(repo, mod, mods):
    return f"{repo}:{mod}" if mods > 1 else repo


def build_pages(rows, out, pr, upload, say=print):
    """One single-file page per repository and mod, from the rungs whose record came in. -> [{key, path, asset}]"""
    pages = []
    groups = {}
    for r in rows:
        if r["state"] in ("green", "red"):
            groups.setdefault((r["repo"], r["mod"]), []).append(r)
    for (repo, mod), rs in sorted(groups.items()):
        nmods = len({m for (rp, m) in groups if rp == repo})
        key = key_of(repo, mod, nmods)
        d = pathlib.Path(out) / re.sub(r"[^A-Za-z0-9_.-]", "_", key)
        tags = [r["tag"] for r in sorted(rs, key=lambda r: mc_key(r["mc"]))]
        ns = argparse.Namespace(out=str(d), repo=repo, tag=tags, zip=None, known_good=None, notes=None,
                                title=f"Promotion review: {key}", single_file=True, max_width=pr.SINGLE_FILE_WIDTH)
        try:
            pr.cmd_build(ns)
        except Exception as e:      # noqa: BLE001 -- a page that cannot be built: the verdicts still go out
            say(f"promotion-notify: {key}: no page ({str(e)[:200]})")
            continue
        page = d / "index.html"
        asset = None
        try:
            asset = upload(repo, tags[-1], page)
        except Exception as e:      # noqa: BLE001
            say(f"promotion-notify: {key}: the page was not uploaded to {tags[-1]} ({str(e)[:200]})")
        pages.append({"key": key, "repo": repo, "mod": mod, "path": page.as_posix(), "asset": asset, "tags": tags})
        say(f"page: {key} {page.as_posix()}")
    return pages


UPLOAD_TYPE = "application/octet-stream"   # GitHub refuses a text/html release asset with HTTP 415 (#424)


def upload_asset(api, repo, tag, path, run=subprocess.run):
    """The page as `promotion-review.html` on the release `tag`, replacing an older copy. -> its download URL. Sent
    as UPLOAD_TYPE: a release asset is always a download, and GitHub answered a text/html upload with HTTP 415."""
    rel = api(f"/repos/{repo}/releases/tags/{tag}") or {}
    for x in rel.get("assets") or []:
        if x.get("name") == ASSET:
            api(f"/repos/{repo}/releases/assets/{x['id']}", "DELETE")
    url = f"https://uploads.github.com/repos/{repo}/releases/{rel['id']}/assets?name={ASSET}"
    r = run(["gh", "api", "-X", "POST", "-H", f"Content-Type: {UPLOAD_TYPE}", url, "--input", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    if r.returncode:
        raise Bad((r.stderr or r.stdout).strip()[-300:])
    return (json.loads(r.stdout) if r.stdout.strip() else {}).get("browser_download_url") or \
        f"https://github.com/{repo}/releases/download/{tag}/{ASSET}"


# ---------------------------------------------------------------- the comment

def verdict_text(r):
    if r["state"] == "green":
        return "green" + (f" ([run]({r['run']}))" if r.get("run") else "")
    if r["state"] == "red":
        return f"**red**: {r['why'][:300]}" + (f" ([run]({r['run']}))" if r.get("run") and r["run"] not in r["why"] else "")
    if r["state"] == "skip":
        return "no playtests for this tag"
    return "no record yet (still running, or it never started: Actions -> playtest-ci)"


def comment(data, links):
    rows, pages, plan_repo = data["rows"], data["pages"], data["plan_repo"]
    out = [marker(data), "### Promotion review: the carrier playtests of this round's pre-releases", "",
           "| repository | Minecraft | pre-release | carrier playtests |", "|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['repo']} | {r['mc']} | `{r['tag']}` | {verdict_text(r)} |")
    out.append("")
    for p in pages:
        if links.get(p["key"]):
            out.append(f"Review page, {p['key']}: {links[p['key']]}"
                       + (f" (a copy is on the release: [{ASSET}]({p['asset']}), a download)" if p.get("asset") else ""))
        elif p.get("asset"):
            out.append(f"Review page, {p['key']}: [{ASSET}]({p['asset']}) on `{p['tags'][-1]}` (download it, then open it)")
        else:
            out.append(f"Review page, {p['key']}: built ({p['path']}) but not published")
    if not pages:
        out.append("No review page: no record came in before the time limit.")
    mine = [r for r in rows if r["repo"].lower() == plan_repo.lower() and r["state"] != "skip"]
    vs = sorted({r["mc"] for r in mine}, key=mc_key)
    green = [v for v in vs if all(r["state"] == "green" for r in mine if r["mc"] == v)]
    out += ["", "Reply on this issue with one line:",
            "- `/promote` -- you played them and accept them: promotes every pre-release this round cut, whatever the "
            "playtests say (a red or missing record is noted on the release)."]
    if vs:
        out.append(f"- `/promote {' '.join(vs)}` -- the same, for those Minecraft versions only.")
    if data.get("gate") and green:
        out.append(f"- `/promote verified {' '.join(green)}` -- the carrier playtests accepted "
                   + ("them" if green == vs else "the green ones") + ": promoted as verified by the playtests, not played.")
    elif data.get("gate"):
        out.append("- `/promote verified` -- not offered: no version's playtests are all green.")
    else:
        out.append("- `/promote verified` -- not available: this plan has no `\"playtest_gate\": true` in "
                   "`.github/weekly-plan.json` (keep-current Setup writes it when the carrier playtests are installed).")
    others = sorted({r["repo"] for r in rows if r["repo"].lower() != plan_repo.lower()})
    if others:
        out += ["", "A comment promotes on " + plan_repo + " only. The set's other forks (" + ", ".join(others)
                + ") are promoted with `python3 tools/port-ci.py promote --fork <owner/repo> --tag <tag> --played-by <login>` "
                "(`--accepted-by verified` for a green one), a dependent never ahead of its library."]
    out += ["", "Nothing here promotes: `/promote` stays yours."]
    return "\n".join(out) + "\n"


def post(api, data, links, dry=False, say=print):
    """Create the one review comment, or update the one already there. -> its URL."""
    text = comment(data, links)
    if dry:
        say(text)
        return None
    repo, n = data["plan_repo"], data["number"]
    k = load("known_issues_pn", "known-issues.py")
    mine = [c for c in k.gh_pages(f"/repos/{repo}/issues/{n}/comments", api) if is_ours(c.get("body"), data)]
    for c in reversed(mine):
        try:
            return (api(f"/repos/{repo}/issues/comments/{c['id']}", "PATCH", {"body": text}) or {}).get("html_url") \
                or c.get("html_url")
        except Exception as e:      # noqa: BLE001 -- another account's comment: a new one below
            say(f"promotion-notify: could not update {c.get('html_url')} ({str(e)[:120]}): posting a new one")
    return (api(f"/repos/{repo}/issues/{n}/comments", "POST", {"body": text}) or {}).get("html_url")


# ---------------------------------------------------------------- commands

def cmd_build(a, api=None, fetch=None, sleep=time.sleep, clock=None, upload=None, say=print):
    k = load("known_issues_pn", "known-issues.py")
    pp, pc, pr = load("plan_promote_pn", "plan-promote.py"), load("playtest_ci_pn", "playtest-ci.py"), \
        load("promotion_review_pn", "promotion-review.py")
    api, fetch = api or k.gh_api, fetch or pp.raw_file
    if a.config:
        cfg = json.loads(pathlib.Path(a.config).read_text(encoding="utf-8"))
        a.fork = a.fork or [f["repo"] for f in cfg.get("forks") or [] if f.get("repo")]
        a.playtest_gate = a.playtest_gate or bool(cfg.get("playtest_gate"))
    if not a.fork:
        raise Bad("name the fork set: --config .github/weekly-plan.json, or --fork OWNER/REPO ...")
    rows, waited = collect(a, api, fetch, k, pp, pc, sleep=sleep, clock=clock, say=say)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    up = upload or ((lambda r, t, p: upload_asset(api, r, t, p)) if a.upload else (lambda r, t, p: None))
    pages = build_pages(rows, out, pr, up, say=say) if rows else []
    m = PLAN_RE.match(a.plan)
    data = {"schema": 1, "plan_repo": m.group("repo"), "number": int(m.group("n")), "gate": bool(a.playtest_gate),
            "forks": sorted({f.lower() for f in a.fork}), "rows": rows, "pages": pages, "waited_minutes": waited}
    (out / "notify.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    if not rows:
        say("promotion-notify: nothing to review (no carrier playtests, or no pre-release this round): no comment")
    else:
        say(f"promotion-notify: {len(rows)} rung(s), {len(pages)} page(s); now publish each page, then: "
            f"python3 {TOOLS / 'promotion-notify.py'} post --out {out.as_posix()} [--link KEY=URL ...]")
    return 0


def cmd_post(a, api=None, say=print):
    data = json.loads((pathlib.Path(a.out) / "notify.json").read_text(encoding="utf-8"))
    if not data.get("rows"):
        say("promotion-notify: nothing to review: no comment")
        return 0
    links = {}
    for x in a.link or []:
        key, _, url = x.partition("=")
        if not url.startswith("https://"):
            raise Bad(f"--link {x!r}: KEY=https://...")
        links[key] = url
    unknown = set(links) - {p["key"] for p in data["pages"]}
    if unknown:
        raise Bad(f"--link names no page: {', '.join(sorted(unknown))} (the pages: "
                  f"{', '.join(p['key'] for p in data['pages']) or 'none'})")
    url = post(api or load("known_issues_pn", "known-issues.py").gh_api, data, links, dry=a.dry_run, say=say)
    if url:
        say(f"promotion-notify: the review comment: {url}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="promotion-notify.py", description=__doc__.split("\n")[0])
    ap.add_argument("--self-check", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    b = sub.add_parser("build")
    b.add_argument("--plan", required=True, help="the plan issue, OWNER/REPO#N")
    b.add_argument("--out", required=True)
    b.add_argument("--config", help=".github/weekly-plan.json: the fork set and playtest_gate")
    b.add_argument("--fork", action="append", default=[], help="a fork of the set (instead of --config)")
    b.add_argument("--playtest-gate", action="store_true", help="the plan has \"playtest_gate\": true")
    b.add_argument("--tag", action="append", help="OWNER/REPO=TAG: a pre-release the round cut (repeat)")
    b.add_argument("--wait-minutes", type=int, default=180, help="after the newest tag's release (default 180)")
    b.add_argument("--poll", type=int, default=120, help="seconds between reads while waiting (default 120)")
    b.add_argument("--upload", action="store_true", help="put a copy of each page on its newest rung's release")
    p = sub.add_parser("post")
    p.add_argument("--out", required=True)
    p.add_argument("--link", action="append", help="KEY=URL: where a page was published (KEY as `page:` printed it)")
    p.add_argument("--dry-run", action="store_true", help="print the comment, post nothing")
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if a.self_check:
        return self_check()
    if not a.cmd:
        ap.print_help()
        return 2
    try:
        return cmd_build(a) if a.cmd == "build" else cmd_post(a)
    except Bad as e:
        print(f"promotion-notify: {e}", file=sys.stderr)
        return 2
    except Exception as e:      # noqa: BLE001 -- a GitHub call
        print(f"promotion-notify: {e}", file=sys.stderr)
        return 1


# ---------------------------------------------------------------- self-check

def self_check():
    bad = []
    expect = lambda c, what: c or bad.append(what)
    k = load("known_issues_pn", "known-issues.py")
    pp, pc = load("plan_promote_pn", "plan-promote.py"), load("playtest_ci_pn", "playtest-ci.py")
    BOT = pp.BOT
    R = lambda t, c: {"tag_name": t, "created_at": c, "prerelease": True, "draft": False, "author": {"login": BOT},
                      "id": abs(hash(t)) % 10000, "assets": []}
    expect(parts("lib-1.0-mc1.21.8-r2") == ("lib", "1.21.8", 2) and parts("a-b-2.0.1-mc26.3") == ("a-b", "26.3", 0),
           "tags parse")
    rel = [R("lib-1.0-mc1.21.1", "2026-12-02T10:00:00Z"), R("lib-1.0-mc1.21.1-r2", "2026-12-02T12:00:00Z"),
           R("lib-1.0-mc26.3", "2026-12-02T11:00:00Z")]
    expect(newest_per_rung(rel, {"lib-1.0-mc1.21.1", "lib-1.0-mc1.21.1-r2", "lib-1.0-mc26.3"})
           == {"lib-1.0-mc1.21.1-r2": "2026-12-02T12:00:00Z", "lib-1.0-mc26.3": "2026-12-02T11:00:00Z"},
           "a -rN re-cut replaces its rung")
    ptcfg = json.dumps({"schema": 1, "forks": ["o/lib"], "legs": {"a": {"playtests": ["p/1.playtest"],
                                                                         "versions": ["1.21.1", "26.3"]}}})

    def world(records, playtests=("o/lib",), plan_comments=None, comments=None):
        log, posted = [], comments if comments is not None else []
        state = {"records": dict(records)}

        def api(path, method="GET", data=None):
            log.append((method, path, data))
            p = path.split("?")[0]
            if p.endswith(f"/actions/workflows/{PLAYTEST_WF}"):
                repo = p.split("/")[2] + "/" + p.split("/")[3]
                if repo in playtests:
                    return {"state": "active"}
                raise RuntimeError("HTTP Error 404: Not Found")
            if p == "/repos/o/lib/releases":
                return rel + [R("lib-0.9-mc1.21.1", "2026-11-01T00:00:00Z")] if "page=1" in path else []
            if p == "/repos/o/dep/releases":
                return [R("dep-1.0-mc1.21.1", "2026-12-02T13:00:00Z")] if "page=1" in path else []
            if p == "/repos/o/lib/issues/7":
                return {"created_at": "2026-12-01T15:00:00Z"}
            if p == "/repos/o/lib/issues/7/comments":
                if method == "POST":
                    posted.append({"id": 50 + len(posted), "body": data["body"], "html_url": f"https://c/{len(posted)}"})
                    return posted[-1]
                return list(posted if comments is not None else plan_comments or []) if "page=1" in path else []
            if p.startswith("/repos/o/lib/issues/comments/") and method == "PATCH":
                c = next(c for c in posted if str(c["id"]) == p.rsplit("/", 1)[1])
                c["body"] = data["body"]
                return c
            if p in ("/repos/o/lib", "/repos/o/dep"):
                return {"default_branch": "main"}
            raise RuntimeError(f"HTTP Error 404: {path}")

        def fetch(slug, branch, path):
            log.append(("RAW", f"{slug}/{branch}/{path}", None))
            if path.endswith("playtest-ci.json"):
                return ptcfg
            tag = path.rsplit("/", 1)[1][:-len(".json")]
            got = state["records"].get(tag)
            if got is None:
                raise RuntimeError("HTTP Error 404: Not Found")
            return json.dumps(got)
        return api, fetch, log, state

    def rec(tag, green, run="https://github.com/o/lib/actions/runs/9", failed=()):
        return {"schema": 1, "tag": tag, "green": green, "failed": list(failed), "missing": [], "run": run}

    class Clock:
        def __init__(self):
            self.t = datetime.datetime(2026, 12, 2, 12, 30, tzinfo=datetime.timezone.utc)

        def __call__(self):
            return self.t

        def sleep(self, s):
            self.t += datetime.timedelta(seconds=s)

    def args(**kw):
        d = dict(plan="o/lib#7", out="", config=None, fork=["o/lib", "o/dep"], playtest_gate=True, tag=None,
                 wait_minutes=180, poll=120)
        d.update(kw)
        return argparse.Namespace(**d)
    say = lambda *x: None
    # the tags from the plan (what a bare /promote takes), each rung's newest; the records waited for, then read
    api, fetch, log, st = world({"lib-1.0-mc26.3": rec("lib-1.0-mc26.3", True)}, playtests=("o/lib",))
    clk = Clock()

    def later(s):            # the 1.21.1 record lands after the first wait
        clk.sleep(s)
        st["records"]["lib-1.0-mc1.21.1-r2"] = rec("lib-1.0-mc1.21.1-r2", False, failed=["a/1"])
    rows, waited = collect(args(), api, fetch, k, pp, pc, sleep=later, clock=clk, say=say)
    expect([(r["tag"], r["state"]) for r in rows] == [("lib-1.0-mc1.21.1-r2", "red"), ("lib-1.0-mc26.3", "green")]
           and waited == 2 and "failed: a/1" in rows[0]["why"],
           f"each rung's newest tag; the missing record waited for; o/dep without playtests left out: {rows} {waited}")
    # the time limit: counted from the newest tag's release; a record that never comes is "no record yet"
    api, fetch, log, st = world({})
    clk = Clock()
    rows, waited = collect(args(wait_minutes=60), api, fetch, k, pp, pc, sleep=clk.sleep, clock=clk, say=say)
    expect(all(r["state"] == "none" for r in rows) and clk.t == datetime.datetime(2026, 12, 2, 13, 0, tzinfo=datetime.timezone.utc),
           f"the limit passes (newest release 12:00 + 60 min, polled every 2): {rows} {clk.t}")
    # the driver's tags: only those; a fork it names nothing for cut nothing
    api, fetch, log, st = world({"dep-1.0-mc1.21.1": rec("dep-1.0-mc1.21.1", True)}, playtests=("o/lib", "o/dep"))
    rows, _w = collect(args(tag=["O/Dep=dep-1.0-mc1.21.1"]), api, fetch, k, pp, pc, sleep=say, clock=Clock(), say=say)
    expect([(r["repo"], r["tag"], r["state"]) for r in rows] == [("o/dep", "dep-1.0-mc1.21.1", "green")],
           f"--tag: the round's own tags only, the fork's name in any case: {rows}")
    # a tag no leg runs for is not waited for
    ptcfg = json.dumps({"schema": 1, "forks": ["o/lib"], "legs": {"a": {"playtests": ["p/1.playtest"], "versions": ["26.3"]}}})
    api, fetch, log, st = world({"lib-1.0-mc26.3": rec("lib-1.0-mc26.3", True)})
    rows, _w = collect(args(), api, fetch, k, pp, pc, sleep=lambda s: bad.append("slept"), clock=Clock(), say=say)
    expect([r["state"] for r in rows] == ["skip", "green"], f"a rung with no leg: no playtests, not waited for: {rows}")
    # the comment: verdicts, links, the exact lines; verified only for the green versions, and only with the gate
    data = {"plan_repo": "o/lib", "number": 7, "gate": True, "pages": [
        {"key": "o/lib", "path": "/x/index.html", "asset": "https://github.com/o/lib/releases/download/t/" + ASSET,
         "tags": ["lib-1.0-mc1.21.1-r2", "lib-1.0-mc26.3"]}],
        "rows": [{"repo": "o/lib", "mc": "1.21.1", "tag": "lib-1.0-mc1.21.1-r2", "state": "red", "why": "failed: a/1",
                  "run": "https://r/1"},
                 {"repo": "o/lib", "mc": "26.3", "tag": "lib-1.0-mc26.3", "state": "green", "why": "", "run": "https://r/2"},
                 {"repo": "o/dep", "mc": "26.3", "tag": "dep-1.0-mc26.3", "state": "none", "why": "", "run": None}]}
    c = comment(data, {"o/lib": "https://claude.ai/artifact/x"})
    expect(c.startswith("<!-- mmvu:promotion-review fork=o/dep,o/lib -->") and "| o/lib | 1.21.1 | `lib-1.0-mc1.21.1-r2` | **red**: failed: a/1 ([run](https://r/1)) |" in c
           and "| o/lib | 26.3 | `lib-1.0-mc26.3` | green ([run](https://r/2)) |" in c and "no record yet" in c
           and "Review page, o/lib: https://claude.ai/artifact/x" in c and "\n- `/promote` --" in c
           and "- `/promote 1.21.1 26.3` --" in c and "- `/promote verified 26.3` -- the carrier playtests accepted the green ones" in c
           and "(o/dep) are promoted with `python3 tools/port-ci.py promote" in c, f"the comment: {c}")
    c = comment(dict(data, gate=False), {})
    expect("/promote verified 26.3" not in c and "not available" in c and f"[{ASSET}](" in c and "download it" in c,
           f"no gate: verified not offered; no link: the release-asset copy: {c}")
    # post: one comment, updated (never a second) on a re-run
    store = []
    api, fetch, log, st = world({}, comments=store)
    u1 = post(api, data, {}, say=say)
    u2 = post(api, dict(data, rows=data["rows"][1:]), {}, say=say)
    expect(len(store) == 1 and u1 == u2 == "https://c/0" and "lib-1.0-mc1.21.1-r2" not in store[0]["body"]
           and any(m_ == "PATCH" for m_, *_r in log), f"post creates once, then updates the same comment: {store}")
    # #425: the marker names the fork set: a second round on the same plan issue keeps its own comment; a single-fork
    # set still updates its comment from before the scoped marker, never another fork's
    store = [{"id": 40, "body": MARK + "\n| o/lib | 26.3 | `lib-1.0-mc26.3` | green |\n", "html_url": "https://c/old"}]
    api, fetch, log, st = world({}, comments=store)
    lib_only = dict(data, forks=["o/lib"], rows=[r for r in data["rows"] if r["repo"] == "o/lib"])
    dep_only = dict(data, forks=["O/Dep"], rows=[r for r in data["rows"] if r["repo"] == "o/dep"])
    u_dep = post(api, dep_only, {}, say=say)
    u_lib = post(api, lib_only, {}, say=say)
    u_lib2 = post(api, lib_only, {}, say=say)
    expect(len(store) == 2 and u_lib == u_lib2 == "https://c/old" and u_dep != u_lib
           and store[0]["body"].startswith("<!-- mmvu:promotion-review fork=o/lib -->")
           and store[1]["body"].startswith("<!-- mmvu:promotion-review fork=o/dep -->") and "| o/lib |" not in store[1]["body"],
           f"#425: one comment per fork set; the old unscoped one is the single fork's own: {store}")
    expect(forks_of({"rows": data["rows"]}) == ["o/dep", "o/lib"], "a notify.json without forks: the rows' repositories")
    # #424: the page goes up as a binary download (a text/html upload was refused with HTTP 415), replacing an older copy
    up_log, up_cmd = [], []

    def up_api(path, method="GET", data=None):
        up_log.append((method, path))
        return {"id": 77, "assets": [{"name": ASSET, "id": 5}]} if method == "GET" else None

    def up_run(cmd, **kw):
        up_cmd.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"browser_download_url": "https://d/" + ASSET}), "")
    got = upload_asset(up_api, "o/lib", "lib-1.0-mc26.3", "/x/index.html", run=up_run)
    ct = [up_cmd[0][i + 1] for i, x in enumerate(up_cmd[0]) if x == "-H"] if up_cmd else []
    expect(got == "https://d/" + ASSET and ct == ["Content-Type: application/octet-stream"]
           and ("DELETE", "/repos/o/lib/releases/assets/5") in up_log
           and "releases/77/assets?name=" + ASSET in up_cmd[0][6],
           f"#424: the upload's Content-Type is a binary one, the older copy deleted: {got} {up_cmd} {up_log}")
    # build end to end, pages faked: notify.json, a `page:` line per page, nothing promoted or dispatched
    with tempfile.TemporaryDirectory() as d:
        api, fetch, log, st = world({"lib-1.0-mc26.3": rec("lib-1.0-mc26.3", True)})
        lines = []

        class PR:
            SINGLE_FILE_WIDTH = 480

            @staticmethod
            def cmd_build(ns):
                pathlib.Path(ns.out).mkdir(parents=True, exist_ok=True)
                (pathlib.Path(ns.out) / "index.html").write_text("<html></html>", encoding="utf-8")
                expect(ns.single_file and ns.tag == ["lib-1.0-mc26.3"] and ns.repo == "o/lib", f"the build: {ns}")
        rows = [{"repo": "o/lib", "mod": "lib", "mc": "26.3", "tag": "lib-1.0-mc26.3", "state": "green"},
                {"repo": "o/lib", "mod": "lib", "mc": "1.21.1", "tag": "lib-1.0-mc1.21.1-r2", "state": "none"}]
        pages = build_pages(rows, d, PR, lambda r, t, p: f"https://x/{t}", say=lines.append)
        expect(pages and pages[0]["key"] == "o/lib" and pages[0]["asset"] == "https://x/lib-1.0-mc26.3"
               and lines == [f"page: o/lib {(pathlib.Path(d) / 'o_lib' / 'index.html').as_posix()}"],
               f"one page per repository, from the rungs with a record, its copy on the newest: {pages} {lines}")
        expect(not [x for x in log if x[0] != "GET" and x[0] != "RAW"], "build writes nothing to GitHub but the asset")
    for b_ in bad:
        print("FAIL:", b_)
    print(f"promotion-notify self-check: {'OK' if not bad else 'FAIL'}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
