#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Promote by comment: the plan owner's `/promote` on the weekly plan issue dispatches Port CI's promote, per version.

    python3 tools/plan-promote.py --config FILE --event FILE [--slug OWNER/REPO]   # GITHUB_TOKEN, GITHUB_REPOSITORY
    python3 tools/plan-promote.py --self-check

The weekly cycle ends with a person playing the round's pre-releases. Promoting them used to take one
`port-ci.py promote` (or one Port CI workflow_dispatch with promote=<tag> and played_by=<login>) per tag; this makes
it one comment on the round's plan issue. It is the step of `.github/workflows/weekly-plan-promote.yml`
(templates/weekly-plan-promote.yml, installed beside the plan workflow by tools/weekly-plan.py install), which runs
on `issue_comment: created` with no model and no secrets: --event is the event payload ($GITHUB_EVENT_PATH), read as
data, so nothing from the comment reaches a shell. --config is `.github/weekly-plan.json` from the head branch.

  /promote                   every pre-release the round cut: the Minecraft versions of the pre-releases published
                             since the plan issue opened, and of every pre-release tag a comment on the issue names
                             (the round's closing comment lists them); each version's newest tag is promoted
  /promote 1.21.8 26.3       those Minecraft versions only
  /promote verified [...]    accepted by the carrier playtests rather than played (needs "playtest_gate": true):
                             Port CI's accepted_by = verified, so the release says "Verified on <day> by the carrier
                             playtests, run <url>", not "Played by" (#382)

`"playtest_gate": true` in the config (keep-current Setup writes it when the repository installs the carrier
playtests) makes this read each tag's carrier-playtest record (`playtest/<tag>.json` on the repository's gate-data
branch, written by the playtest-ci workflow that tools/playtest-ci.py installs). The record gates ONLY
`/promote verified`, the form that says the playtests accepted the build: a missing or red record refuses that
version, naming what failed. A plain `/promote` is the owner saying they played it and accept it, so it always
promotes, whatever the record says (#413); the record goes into played_notes as information: "reviewed carrier
playtests, run <url>" when green, "playtests red (run <url>); promoted on the maintainer's own play" or "no playtest
record; promoted on the maintainer's own play" otherwise, and the reply says the same. A tag no leg of the repository's
`.github/playtest-ci.json` runs for (a mod without playtests) gets no note, and `/promote verified` refuses it. Without
the key nothing is read.

played_notes names the plan issue as text (`owner/repo#N`), never as its URL: publish refuses public notes that link a
numbered issue (port-publish.py public_text_problems), and the note is copied into them, so a URL here made every
comment promotion fail to publish the release it had just promoted (#395). played_notes() is that text.

Only the first non-blank line counts (leading blank lines and spaces are skipped: the workflow's `if` asks only that
the body contain `/promote`), and only a comment on an issue the plan workflow opened (written by github-actions[bot],
carrying the plan's marker and data block); any other comment is left alone, silently. Only the plan owner may
promote (the comment's author: a comment the owner's account posts through a GitHub App -- `performed_via_github_app`,
`user.type` User -- is the owner's and promotes, and the reply names the app; an app's own `[bot]` account never
does): `plan_owner` in the config (a login; for `@org/team`, an active member of that team, read from the API --
the default token may not see team membership, and then nobody is let through), else the repository's owner when that
is a user (known-issues.py resolve_owner, as the plan addresses it). Anyone else gets one reply saying who may
promote, and nothing is dispatched.

Per version (and, in a repository of several mods -- port-ci-<mod>.yml each, no port-ci.yml -- per mod, its tags
`<mod>-...`, dispatched on its own workflow): the newest non-draft release whose tag ends `-mc<version>` or `-mc<version>-rN` (newest by creation
time, then N). It is promoted only when it is a pre-release published by Port CI (github-actions[bot]): a newest
build that is already a full Release, or not Port CI's, is refused -- an older pre-release is never promoted over it.
Port CI (.github/workflows/port-ci.yml) is dispatched on `neoforge-<version>` (the head's own version on the head
branch the config names) with promote=<tag>, played_by=<the commenter>, played_notes="promoted from <owner/repo>#<N>";
a dispatch made with the workflow's token does start the run, and Port CI's promote job then checks the tag again and
its publish job uploads it in the same run, as with `port-ci.py promote`. The token reaches this repository only:
the set's other forks are named with the `port-ci.py promote` command to run for them. One reply lists what was
dispatched (tag -> run link) and anything refused or not found. Exit 0 handled (a refusal included); 1 a dispatch or
GitHub call failed (said in the reply when it could be posted); 2 bad input. Standard library only.
"""
import argparse, datetime, json, os, pathlib, re, sys, time

TOOLS = pathlib.Path(__file__).resolve().parent
BOT = "github-actions[bot]"
PORT_CI = "port-ci.yml"
MC = r"\d+\.\d+(?:\.\d+)?"
VERSION_RE = re.compile(rf"^{MC}$")
TAG_RE = re.compile(rf"-mc(?P<mc>{MC})(?:-r(?P<r>\d+))?$")
TAG_WORD = re.compile(rf"[A-Za-z0-9][\w.+-]*-mc{MC}(?:-r\d+)?(?![\w.-])")
LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:-?[A-Za-z0-9]){0,38}$")
HEAD_RE = re.compile(rf"^neoforge-(?P<mc>{MC})$")
USAGE = "`/promote` (every pre-release this round cut) or `/promote 1.21.8 26.3` (those Minecraft versions only)"


class Bad(Exception):
    pass


def ki():
    import importlib.util
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("known_issues_pp", TOOLS / "known-issues.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def mc_key(v):
    return tuple(int(x) for x in v.split("."))


# ---------------------------------------------------------------- the pure parts

def played_notes(slug, number, rec_url=None, rec=None):
    """What Port CI records after "Played by @<login> on <day>:" -- the plan issue as `owner/repo#N`, never a URL, and
    no link to a numbered issue anywhere (the playtest run link is an Actions run, kept). `rec`: the playtest record's
    state when it was read -- None or "green" (reviewed), "red" or "missing" (promoted on the owner's own play, #413)."""
    note = f"promoted from {slug}#{number}"
    run = rec_url if rec_url and not re.search(r"/(?:issues|pull)/\d+", rec_url) else None
    if rec == "red":
        return f"playtests red{f' (run {run})' if run else ''}; promoted on the maintainer's own play, from {slug}#{number}"
    if rec == "missing":
        return f"no playtest record; promoted on the maintainer's own play, from {slug}#{number}"
    if run:
        note = f"reviewed carrier playtests, run {run}; {note}"
    elif rec_url:
        note = f"reviewed carrier playtests; {note}"
    return note


INVISIBLE = dict.fromkeys(map(ord, "\ufeff\u200b\u200c\u200d\u2060"))   # BOM, zero-width space/joiners, word joiner


def clean(body):
    """A comment's text without the invisible characters an app or a paste can put first (strip() keeps them)."""
    return (body or "").translate(INVISIBLE)


def parse_command(body):
    """The comment's first line -> None (not a /promote), [] (every version the round cut) or the versions named.
    Bad for a /promote whose arguments are not Minecraft versions."""
    first = ((clean(body)).strip().splitlines() or [""])[0].strip()
    m = re.match(r"^/promote(?=\s|$)(.*)$", first)
    if not m:
        return None
    words = [w for w in re.split(r"[\s,]+", m.group(1).strip()) if w and w.lower() != "verified"]
    bad = [w for w in words if not VERSION_RE.match(w)]
    if bad:
        raise Bad(f"`{bad[0][:40]}` is not a Minecraft version")
    return sorted(set(words), key=mc_key)


def wants_verified(body):
    """`/promote verified [versions]`: accepted by the carrier playtests rather than played (#382)."""
    first = (clean(body).strip().splitlines() or [""])[0]
    return bool(re.match(r"^/promote(?=\s|$)", first.strip())) and "verified" in [w.lower() for w in re.split(r"[\s,]+", first)]


def is_plan_issue(issue, k):
    """Opened by the plan workflow: written by the bot, with the plan's marker and a readable data block."""
    if "pull_request" in issue or (issue.get("user") or {}).get("login") != BOT:
        return False
    try:
        k.plan_data(issue.get("body") or "")
        return True
    except k.Invalid:
        return False


def owner_of(cfg, repo, k):
    """The plan owner, as the plan addresses it: {"login"} or {"team": "org/team"}. Invalid when there is none."""
    o = repo.get("owner") or {}
    return k.resolve_owner(cfg.get("plan_owner"), o.get("login"), o.get("type"))


def may_promote(owner, login, api):
    """(allowed, note): the owner's login (any case), or an active member of the owner team."""
    if not login:
        return False, ""
    if owner.get("login"):
        return login.lower() == owner["login"].lower(), ""
    org, team = owner["team"].split("/", 1)
    try:
        return (api(f"/orgs/{org}/teams/{team}/memberships/{login}") or {}).get("state") == "active", ""
    except Exception as e:      # noqa: BLE001 -- not a member, or the token cannot read the team: either way, no
        return False, f" (the team's membership could not be confirmed with this workflow's token: {str(e)[:120]})"


def who_may(owner):
    return f"@{owner['login']}" if owner.get("login") else f"a member of @{owner['team']}"


def tag_mc(tag):
    m = TAG_RE.search(tag or "")
    return (m.group("mc"), int(m.group("r") or 0)) if m else (None, 0)


def mod_workflows(api, slug):
    """[(mod name, workflow file)] Port CI runs as: [("", "port-ci.yml")] for one mod -- also when the list cannot be
    read -- or, for a repository of several mods (no port-ci.yml, one port-ci-<name>.yml per mod, port-ci.py
    --mod-dir), each mod's. Audit 2026-12-06: /promote dispatched port-ci.yml there (404) and picked one mod's tag."""
    try:
        rows = (api(f"/repos/{slug}/actions/workflows?per_page=100") or {}).get("workflows") or []
    except Exception:       # noqa: BLE001 -- unreadable: the one-mod default, as before
        return [("", PORT_CI)]
    names = sorted({pathlib.PurePosixPath(r.get("path") or "").name for r in rows
                    if isinstance(r, dict) and r.get("state") != "deleted"})       # a removed file is listed too
    mods = [(n[len("port-ci-"):-len(".yml")], n) for n in names if re.fullmatch(r"port-ci-[\w.-]+\.yml", n)]
    return mods if mods and PORT_CI not in names else [("", PORT_CI)]


def select_tag(releases, version, mod=""):
    """(tag, None) to promote, or (None, why). The newest non-draft release for `version` (of `mod`, its tags
    `<mod>-<version>-mc...`, in a repository of several mods); only a Port CI pre-release is promoted."""
    rows = [r for r in releases if not r.get("draft") and tag_mc(r.get("tag_name"))[0] == version
            and (not mod or re.match(re.escape(mod) + r"-[0-9]", r.get("tag_name") or ""))]
    if not rows:
        return None, (f"no release tagged `{mod + '-' if mod else '…'}…-mc{version}` or `…-mc{version}-rN`")
    r = max(rows, key=lambda r: (r.get("created_at") or r.get("published_at") or "", tag_mc(r["tag_name"])[1]))
    t = r["tag_name"]
    if not r.get("prerelease"):
        return None, f"the newest release, `{t}`, is already a full Release: nothing to promote"
    if (r.get("author") or {}).get("login") != BOT:
        return None, f"the newest pre-release, `{t}`, was not published by Port CI"
    return t, None


def round_tags(releases, comments, since):
    """The pre-release tags the round cut: published since the plan issue opened, or named by a comment on it (the
    closing comment lists them)."""
    pre = {r["tag_name"]: r for r in releases if r.get("prerelease") and not r.get("draft") and tag_mc(r.get("tag_name"))[0]}
    named = {w for c in comments for w in TAG_WORD.findall(c.get("body") or "")}
    return {t for t, r in pre.items() if (r.get("created_at") or "") >= (since or "") or t in named}


def round_versions(releases, comments, since):
    """The Minecraft versions of the pre-releases the round cut (round_tags)."""
    return sorted({tag_mc(t)[0] for t in round_tags(releases, comments, since)}, key=mc_key)


def branch_for(version, head):
    m = HEAD_RE.match(head or "")
    return head if m and m.group("mc") == version else f"neoforge-{version}"


# ---------------------------------------------------------------- the playtest record

def raw_file(slug, branch, path, urlopen=None):
    """`path` on `branch` of `slug`, as text, from raw.githubusercontent.com (the token, when one is set, for a private
    repository); raises on a 404 or any failure. A 401 or 404 with a token is read once more without it: a session
    whose GITHUB_TOKEN / GH_TOKEN is a placeholder, not a token, gets a 404 for a public repository's file that
    exists, and every playtest record then read as missing (#424, #425)."""
    import urllib.error, urllib.request
    urlopen = urlopen or urllib.request.urlopen
    url = f"https://raw.githubusercontent.com/{slug}/{branch}/{path}"
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    try:
        with urlopen(urllib.request.Request(url, headers={"Authorization": f"token {tok}"} if tok else {}),
                     timeout=30) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        if not tok or e.code not in (401, 404):
            raise
        first = e
    try:                    # a public repository: the same file with no token
        with urlopen(urllib.request.Request(url), timeout=30) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError:
        raise first from None


def playtests_cover(slug, tag, branch, fetch=raw_file):
    """Does a leg of the repository's `.github/playtest-ci.json` (on `branch`, the default branch playtest-ci.yml runs
    from) run for `tag`? False: no playtest covers it -- a mod of the repository without legs, a version no leg runs
    -- so its release gets no playtest note and `/promote verified` cannot take it (#413 review). None: unreadable."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("playtest_ci_cov", TOOLS / "playtest-ci.py")
    pc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pc)
    try:
        cfg = pc.load_config(fetch(slug, branch or "main", ".github/playtest-ci.json"), slug)
    except Exception:       # noqa: BLE001 -- no config, or unreadable: the record decides, as before
        return None
    return bool(pc.legs_for(cfg, pc.tag_mc(tag), tag))


def playtest_record(slug, tag, fetch=raw_file):
    """(green, why, run url) from the carrier playtests' record of exactly `tag`: `playtest/<tag>.json` on the
    repository's gate-data branch (tools/playtest-ci.py writes it). Read only with `"playtest_gate": true` in the
    config; no record, or a record that is not green, refuses `/promote verified` and is noted on a plain `/promote`.
    `why` starts "no playtest record" when there is none."""
    import importlib.util, urllib.parse
    spec = importlib.util.spec_from_file_location("playtest_ci_pp", TOOLS / "playtest-ci.py")
    pc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pc)
    try:
        rec = json.loads(fetch(slug, pc.DATA_BRANCH, urllib.parse.quote(pc.record_path(tag))))
    except Exception as e:      # noqa: BLE001 -- a 404 is "no record", and so is anything unreadable
        return False, "no playtest record for this tag" + ("" if re.search(r"\b404\b", str(e)) else f": {str(e)[:120]}"), None
    ok, why = pc.record_verdict(rec, tag)
    return ok, why + (f", run {rec.get('run')}" if not ok and rec.get("run") else ""), rec.get("run")


# ---------------------------------------------------------------- GitHub

def dispatch(api, slug, branch, inputs, wf=PORT_CI):
    """Dispatch Port CI (workflow file `wf`); -> the run's details when GitHub returns them, else {}. A 4xx refusal
    of the return_run_details flag (older API) is retried once without it; nothing else is retried."""
    path = f"/repos/{slug}/actions/workflows/{wf}/dispatches"
    try:
        return api(path, "POST", {"ref": branch, "inputs": inputs, "return_run_details": True}) or {}
    except Exception as e:      # noqa: BLE001
        if not re.search(r"\b(400|422)\b", str(e)):
            raise
    return api(path, "POST", {"ref": branch, "inputs": inputs}) or {}


def run_link(api, slug, branch, since, taken, sleep=time.sleep, tries=6, wf=PORT_CI):
    """The workflow_dispatch run of Port CI on `branch` created at or after `since` (not one already linked)."""
    for i in range(tries):
        try:
            rows = api(f"/repos/{slug}/actions/workflows/{wf}/runs?event=workflow_dispatch&branch={branch}"
                       "&per_page=10").get("workflow_runs") or []
        except Exception:       # noqa: BLE001 -- the link is a convenience: the generic one stands in
            rows = []
        for r in sorted(rows, key=lambda r: r.get("created_at") or ""):
            if (r.get("created_at") or "") >= since and r.get("html_url") and r["html_url"] not in taken:
                return r["html_url"]
        if i + 1 < tries:
            sleep(5)
    return None


def handle(event, cfg, slug, api, k, sleep=time.sleep, now=None, fetch=raw_file):
    """-> (reply text or None, exit code). None: not ours, said on stdout only."""
    issue, comment, repo = event.get("issue") or {}, event.get("comment") or {}, event.get("repository") or {}
    user = comment.get("user") or {}
    if user.get("type") == "Bot":
        print("plan-promote: a bot's comment: nothing to do")
        return None, 0
    try:
        versions = parse_command(comment.get("body"))
        bad = None
    except Bad as e:
        versions, bad = [], str(e)
    if versions is None:
        print("plan-promote: not a /promote comment: nothing to do")
        return None, 0
    if not is_plan_issue(issue, k):
        print(f"plan-promote: #{issue.get('number')} is not a weekly plan issue: nothing to do")
        return None, 0
    login = user.get("login") or ""
    try:
        owner = owner_of(cfg, repo, k)
    except k.Invalid as e:
        return f"Nothing was promoted: this plan has no owner to promote for ({e}).", 0
    ok, note = may_promote(owner, login, api)
    if not ok:
        return (f"Only {who_may(owner)}, the plan owner (`plan_owner` in `.github/weekly-plan.json`), may promote from "
                f"this issue{note}. Nothing was dispatched."), 0
    if bad or not LOGIN_RE.match(login):
        return f"Nothing was promoted: {bad or 'the commenter is not a GitHub login'}. Write {USAGE}.", 0
    verified = wants_verified(comment.get("body"))
    if verified and not cfg.get("playtest_gate"):
        return ("Nothing was promoted: `/promote verified` names the carrier playtests as what accepted the build, and "
                "this plan has no `\"playtest_gate\": true` to read their record from. Promote what you played with "
                f"{USAGE}."), 0
    releases = k.gh_pages(f"/repos/{slug}/releases", api)
    asked, cut = versions, None
    if not asked:
        comments = k.gh_pages(f"/repos/{slug}/issues/{issue['number']}/comments", api)
        asked = round_versions(releases, comments, issue.get("created_at") or "")
        cut = round_tags(releases, comments, issue.get("created_at") or "")
        if not asked:
            return (f"Nothing was promoted: no pre-release was published since this plan opened and no comment here "
                    f"names one. Name the versions: `/promote 1.21.8 26.3`."), 0
    head = ((cfg.get("forks") or [{}])[0]).get("head") or ""
    lines, rc, taken = [], 0, set()
    wfs = mod_workflows(api, slug)          # [("", port-ci.yml)], or each mod's in a repository of several
    for v in asked:
        for mname, wf in wfs:
            label = f"{v} ({mname})" if mname else v
            if cut is not None and mname and not any(tag_mc(t)[0] == v and re.match(re.escape(mname) + r"-[0-9]", t)
                                                     for t in cut):
                # a bare /promote is "every pre-release the round cut": a mod the round did not cut at v keeps its
                # older pre-release unpromoted (#411 review: it would have promoted a build nobody played this round)
                lines.append(f"- {label}: nothing this round cut")
                continue
            tag, why = select_tag(releases, v, mname)
            if not tag:
                lines.append(f"- {label}: not promoted: {why}")
                continue
            rec_url, rec, said = None, None, ""
            covered = cfg.get("playtest_gate") and playtests_cover(slug, tag, repo.get("default_branch"), fetch)
            if cfg.get("playtest_gate") and covered is False and verified:
                lines.append(f"- {label}: `{tag}`: not promoted: no carrier playtest runs for it, so `/promote "
                             f"verified` cannot take it; `/promote {v}` promotes it on your own play")
                continue
            if cfg.get("playtest_gate") and covered is not False:
                ok, why, rec_url = playtest_record(slug, tag, fetch)
                if not ok and verified:     # the playtests are what accepts a verified build: only a green record
                    lines.append(f"- {label}: `{tag}`: not promoted: `/promote verified` needs its carrier playtests "
                                 f"green ({why}); `/promote {v}` promotes it on your own play")
                    continue
                # a plain /promote is the owner's own play: it promotes whatever the record says, and says what it said
                rec = "green" if ok else ("missing" if why.startswith("no playtest record") else "red")
                said = "" if ok else f" ({'no playtest record' if rec == 'missing' else 'playtests red: ' + why}; " \
                                     "promoted on your own play)"
            br = branch_for(v, head)
            since = (now or datetime.datetime.now(datetime.timezone.utc)).replace(microsecond=0) - datetime.timedelta(seconds=10)
            since = since.strftime("%Y-%m-%dT%H:%M:%SZ")
            notes = played_notes(slug, issue.get("number"), rec_url, rec)
            inputs = {"promote": tag, "played_by": login, "played_notes": notes}
            if verified:            # "Verified on <day> by the carrier playtests, run <url>; ..." (Port CI's accepted_by)
                inputs.update(played_notes=notes.replace("reviewed carrier playtests", "the carrier playtests", 1),
                              accepted_by="verified")
            try:
                got = dispatch(api, slug, br, inputs, wf)
            except Exception as e:  # noqa: BLE001
                lines.append(f"- {label}: `{tag}`: the dispatch of Port CI ({wf}) on `{br}` failed: {str(e)[:200]}")
                rc = 1
                continue
            link = got.get("html_url") or run_link(api, slug, br, since, taken, sleep, wf=wf)
            taken.add(link)
            lines.append(f"- {label}: `{tag}` -> Port CI promote on `{br}`: "
                         + (link or f"https://github.com/{slug}/actions/workflows/{wf} (its newest run)") + said)
    others = [f["repo"] for f in (cfg.get("forks") or [])[1:] if f.get("repo")]
    app = (comment.get("performed_via_github_app") or {}).get("name") or ""
    out = [f"Promote requested by @{login}" + (f" (posted through {app})" if app else "") + " ("
           + ("every pre-release this round cut" if not versions else "Minecraft " + ", ".join(versions)) + "):",
           ""] + lines
    out += ["", "Port CI's promote job checks each tag again (a pre-release it published from that branch), makes it a "
                "full Release recording who played it, and, where the fork publishes, uploads it to Modrinth and "
                "CurseForge in the same run."]
    if others:
        out += ["", "This workflow's token reaches this repository only. The set's other forks ("
                + ", ".join(f"`{o}`" for o in others) + ") are promoted with `python3 tools/port-ci.py promote --fork "
                "<owner/repo> --tag <tag> --played-by " + login + "` (a dependent never ahead of its library)."]
    return "\n".join(out), rc


def main(argv=None):
    ap = argparse.ArgumentParser(prog="plan-promote.py", description=__doc__.split("\n")[0])
    ap.add_argument("--self-check", action="store_true")
    ap.add_argument("--config"); ap.add_argument("--event"); ap.add_argument("--slug")
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if a.self_check:
        return self_check()
    if not (a.config and a.event):
        ap.print_help()
        return 2
    try:
        cfg = json.loads(pathlib.Path(a.config).read_text(encoding="utf-8"))
        event = json.loads(pathlib.Path(a.event).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"plan-promote: {e}", file=sys.stderr)
        return 2
    slug = a.slug or os.environ.get("GITHUB_REPOSITORY") or (event.get("repository") or {}).get("full_name")
    if not slug:
        print("plan-promote: no repository (GITHUB_REPOSITORY or --slug)", file=sys.stderr)
        return 2
    k = ki()
    try:
        reply, rc = handle(event, cfg, slug, k.gh_api, k)
    except Exception as e:      # noqa: BLE001 -- a GitHub read failed: say so on the issue, fail the run
        reply, rc = f"Nothing was promoted: a GitHub call failed ({str(e)[:300]}).", 1
    if reply is None:
        return rc
    n = (event.get("issue") or {}).get("number")
    try:
        k.gh_api(f"/repos/{slug}/issues/{n}/comments", "POST", {"body": reply})
    except Exception as e:      # noqa: BLE001
        print(f"plan-promote: could not reply on #{n}: {e}", file=sys.stderr)
        rc = 1
    print(reply)
    return rc


# ---------------------------------------------------------------- self-check

def self_check():
    bad = []
    expect = lambda c, what: c or bad.append(what)
    k = ki()
    # the command: the first line only, versions validated, everything else not ours
    expect(parse_command("/promote") == [] and parse_command("  /promote  \nthanks") == [],
           "`/promote` alone: every version the round cut")
    expect(parse_command("/promote 26.3 1.21.8 1.21.8") == ["1.21.8", "26.3"]
           and parse_command("/promote 1.21.8, 26.3") == ["1.21.8", "26.3"], "`/promote 1.21.8 26.3`: those, once each")
    expect(all(parse_command(b) is None for b in ("/promoted", "please /promote", "", None, "/grade KI-1 S2",
                                                     "ok\n/promote")), "anything else is not a /promote")
    for g in ("/promote latest", "/promote 1.21.8 $(id)", "/promote 1", "/promote v1.21.8", "/promote 1.21.8.1.2"):
        try:
            parse_command(g); bad.append(f"garbage is refused: {g!r}")
        except Bad:
            pass
    # #424/#425: a placeholder token answers 404 for a public repository's file that exists: read once more without it
    import io, urllib.error
    seen_auth = []

    def fake_open(req, timeout=None):
        auth = req.get_header("Authorization")
        seen_auth.append(auth)
        if auth or "missing" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        return io.BytesIO(b'{"green": true}')
    env_keep = {v: os.environ.get(v) for v in ("GITHUB_TOKEN", "GH_TOKEN")}
    os.environ["GITHUB_TOKEN"] = "placeholder"
    try:
        got = raw_file("o/lib", "gate-data", "playtest/t.json", urlopen=fake_open)
        expect(got == '{"green": true}' and seen_auth == ["token placeholder", None],
               f"#424: a 404 with a token is read again without it: {got!r} {seen_auth}")
        seen_auth.clear()
        try:
            raw_file("o/lib", "gate-data", "playtest/missing.json", urlopen=fake_open)
            bad.append("#424: a file missing with and without the token raised nothing")
        except urllib.error.HTTPError as e:
            expect(e.code == 404 and len(seen_auth) == 2, f"#424: missing both ways is the first 404: {e} {seen_auth}")
        os.environ.pop("GITHUB_TOKEN")
        os.environ.pop("GH_TOKEN", None)
        seen_auth.clear()
        try:
            raw_file("o/lib", "gate-data", "playtest/missing.json", urlopen=fake_open)
        except urllib.error.HTTPError:
            pass
        expect(seen_auth == [None], f"#424: no token, one read: {seen_auth}")
    finally:
        for v_, x_ in env_keep.items():
            if x_ is None:
                os.environ.pop(v_, None)
            else:
                os.environ[v_] = x_
    # the plan issue: the bot's, with the marker and the data block
    body = k.PLAN_MARK + "\n" + k.data_block({"schema": 1, "forks": []})
    plan = {"number": 7, "user": {"login": BOT}, "body": body, "created_at": "2026-11-17T15:00:00Z",
            "html_url": "https://github.com/o/lib/issues/7"}
    expect(is_plan_issue(plan, k), "the plan workflow's issue is a plan issue")
    expect(not is_plan_issue(dict(plan, user={"login": "someone"}), k), "a person's issue with the marker is not")
    expect(not is_plan_issue(dict(plan, body="no marker"), k), "a bot issue without the marker is not")
    expect(not is_plan_issue(dict(plan, pull_request={}), k), "a pull request is not")
    # the owner: a login (any case), a team member, nobody else; a write collaborator is not the owner
    calls = []

    def team_api(path, method="GET", data=None):
        calls.append(path)
        if path == "/orgs/org/teams/maint/memberships/member":
            return {"state": "active"}
        if path == "/orgs/org/teams/maint/memberships/pending":
            return {"state": "pending"}
        raise RuntimeError("HTTP Error 404: Not Found")
    expect(may_promote({"login": "Owner"}, "owner", team_api)[0] and not may_promote({"login": "owner"}, "writer", team_api)[0]
           and not may_promote({"login": "owner"}, "", team_api)[0], "a login owner: that login only")
    expect(may_promote({"team": "org/maint"}, "member", team_api)[0]
           and not may_promote({"team": "org/maint"}, "pending", team_api)[0]
           and not may_promote({"team": "org/maint"}, "stranger", team_api)[0]
           and "could not be confirmed" in may_promote({"team": "org/maint"}, "stranger", team_api)[1],
           "a team owner: an active member only; an unreadable membership lets nobody through")
    repo = {"full_name": "o/lib", "owner": {"login": "o", "type": "User"}}
    expect(owner_of({"plan_owner": "someone"}, repo, k) == {"login": "someone"} and owner_of({}, repo, k) == {"login": "o"}
           and owner_of({"plan_owner": "@org/maint"}, repo, k) == {"team": "org/maint"},
           "plan_owner from the config, else a user-owned repository's owner")
    # tag selection: per version, the newest non-draft release; -rN; only a Port CI pre-release
    R = lambda t, c, pre=True, **kw: dict({"tag_name": t, "created_at": c, "prerelease": pre, "draft": False,
                                            "author": {"login": BOT}}, **kw)
    rel = [R("examplemod-1.0.0-mc1.21.8", "2026-11-01T00:00:00Z", pre=False),
           R("examplemod-1.0.1-mc1.21.8", "2026-11-18T10:00:00Z"),
           R("examplemod-1.0.1-mc1.21.8-r2", "2026-11-18T12:00:00Z"),
           R("examplemod-1.0.1-mc1.21.8-r3", "2026-11-19T00:00:00Z", draft=True),
           R("examplemod-1.0.1-mc1.21.80", "2026-11-20T00:00:00Z"),
           R("examplemod-1.0.1-mc1.21.8-release", "2026-11-20T00:00:00Z"),
           R("examplemod-1.0.1-mc26.3", "2026-11-18T11:00:00Z"),
           R("examplemod-1.0.2-mc26.3", "2026-11-18T13:00:00Z", pre=False),
           R("examplemod-1.0.1-mc26.2", "2026-11-18T11:00:00Z", author={"login": "someone"}),
           R("examplemod-1.0.1-mc1.21.1", "2026-11-10T00:00:00Z"),
           R("examplemod-1.0.1-mc1.21.1-r10", "2026-11-10T00:00:00Z"),
           R("examplemod-1.0.1-mc1.21.1-r9", "2026-11-10T00:00:00Z")]
    expect(select_tag(rel, "1.21.8") == ("examplemod-1.0.1-mc1.21.8-r2", None),
           f"1.21.8: the newest -rN pre-release, not a draft, not -mc1.21.80, not -release: {select_tag(rel, '1.21.8')}")
    expect(select_tag(rel, "1.21.1")[0] == "examplemod-1.0.1-mc1.21.1-r10", "the same time: the higher -rN")
    t, why = select_tag(rel, "26.3")
    expect(t is None and "already a full Release" in why, f"never a non-pre-release, nor an older one over it: {why}")
    t, why = select_tag(rel, "26.2")
    expect(t is None and "not published by Port CI" in why, f"a pre-release Port CI did not publish is refused: {why}")
    expect(select_tag(rel, "1.20.1")[0] is None and "no release" in select_tag(rel, "1.20.1")[1], "none found: said")
    since = "2026-11-17T15:00:00Z"
    expect(round_versions(rel, [], since) == ["1.21.8", "1.21.80", "26.2", "26.3"],
           f"/promote: the pre-releases since the plan opened: {round_versions(rel, [], since)}")
    expect(round_versions(rel, [{"body": "Pre-releases: examplemod-1.0.1-mc1.21.1-r9, done."}], since)[0] == "1.21.1",
           "/promote: a pre-release tag the closing comment names, from before the plan, counts too")
    expect(branch_for("1.21.8", "neoforge-1.21.8") == "neoforge-1.21.8" and branch_for("26.3", "neoforge-1.21.8") ==
           "neoforge-26.3" and branch_for("1.21.1", "main-port") == "neoforge-1.21.1", "the branch per version")

    # end to end against a fake GitHub
    def fake(releases, refuse_details=False, runs=None, workflows=None):
        log = []

        def api(path, method="GET", data=None):
            log.append((method, path, data))
            p = path.split("?")[0]
            if p == "/repos/o/lib/actions/workflows" and workflows is not None:
                return {"workflows": [{"path": f".github/workflows/{w}"} for w in workflows]}
            if p == "/repos/o/lib/releases":
                return releases if "page=1" in path else []
            if p == "/repos/o/lib/issues/7/comments" and method == "GET":
                return [] if "page=1" in path else []
            if p.endswith("/dispatches"):
                if refuse_details and "return_run_details" in data:
                    raise RuntimeError("HTTP Error 422: Unprocessable Entity")
                return {} if refuse_details else {"workflow_run_id": 1, "html_url": f"https://github.com/o/lib/actions/runs/{data['ref']}"}
            if p.endswith("/runs"):
                return {"workflow_runs": runs or []}
            return team_api(path, method, data)
        return api, log
    cfg = {"plan_owner": "someone", "forks": [{"repo": "o/lib", "head": "neoforge-1.21.8"}, {"repo": "o/dep", "head": "neoforge-1.21.8"}]}
    ev = lambda body, login="someone", **kw: {"issue": dict(plan, **kw), "comment": {"body": body, "user": {"login": login, "type": "User"}},
                                               "repository": repo}
    api, log = fake(rel)
    reply, rc = handle(ev("/promote 1.21.8 26.3"), cfg, "o/lib", api, k, sleep=lambda s: None)
    d = [x for x in log if x[1].endswith("/dispatches")]
    expect(rc == 0 and len(d) == 1 and d[0][2]["ref"] == "neoforge-1.21.8"
           and d[0][2]["inputs"] == {"promote": "examplemod-1.0.1-mc1.21.8-r2", "played_by": "someone",
                                     "played_notes": "promoted from o/lib#7"}
           and "`examplemod-1.0.1-mc1.21.8-r2` -> Port CI promote on `neoforge-1.21.8`: https://github.com/o/lib/actions/runs/neoforge-1.21.8" in reply
           and "26.3: not promoted" in reply and "o/dep" in reply, f"owner, two versions: one dispatched, one refused: {rc} {reply} {d}")
    # #395: the owner's comment posted through a GitHub App, its body starting with a blank line, promotes
    api, log = fake(rel)
    via = ev("\ufeff\r\n \u200b /promote 1.21.8\nplayed both")
    via["comment"]["performed_via_github_app"] = {"slug": "some-app", "name": "Some App"}
    reply, rc = handle(via, cfg, "o/lib", api, k, sleep=lambda s: None)
    d = [x for x in log if x[1].endswith("/dispatches")]
    expect(rc == 0 and len(d) == 1 and d[0][2]["inputs"]["promote"] == "examplemod-1.0.1-mc1.21.8-r2"
           and reply.startswith("Promote requested by @someone (posted through Some App)"),
           f"the owner's comment through an app, after a blank line, promotes and says so: {rc} {reply} {d}")
    api, log = fake(rel)
    bot = ev("/promote 1.21.8", login="some-app[bot]")
    bot["comment"]["user"]["type"] = "Bot"
    bot["comment"]["performed_via_github_app"] = {"slug": "some-app", "name": "Some App"}
    expect(handle(bot, cfg, "o/lib", api, k) == (None, 0) and not log, "an app's own account never promotes")
    # audit 2026-12-06: a repository of several mods (port-ci-<mod>.yml each, no port-ci.yml): each mod's newest tag
    # of the version, dispatched on its own workflow; one mod with nothing to promote says so, the other goes on
    mrel = [R("alpha-1.0-mc1.21.8", "2026-11-26T00:00:00Z"), R("zeta-2.0-mc1.21.8", "2026-11-27T00:00:00Z"),
            R("alpha-1.0-mc26.3", "2026-11-27T00:00:00Z")]
    api, log = fake(mrel, workflows=["gates.yml", "port-ci-alpha.yml", "port-ci-zeta.yml", "weekly-plan.yml"])
    reply, rc = handle(ev("/promote 1.21.8 26.3"), cfg, "o/lib", api, k, sleep=lambda s: None)
    d = sorted((x[1].split("/")[-2], x[2]["inputs"]["promote"]) for x in log if x[1].endswith("/dispatches"))
    expect(rc == 0 and d == [("port-ci-alpha.yml", "alpha-1.0-mc1.21.8"), ("port-ci-alpha.yml", "alpha-1.0-mc26.3"),
                             ("port-ci-zeta.yml", "zeta-2.0-mc1.21.8")]
           and "26.3 (zeta): not promoted" in reply and "1.21.8 (alpha)" in reply,
           f"several mods: each mod's tag on its own workflow: {d} {reply}")
    # #411 review: a bare /promote takes only what the round cut, per mod -- zeta's older, never-promoted pre-release
    # at the same version stays as it is
    plan_open = plan.get("created_at") or ""
    old_z = R("zeta-2.0-mc1.21.8", "2000-01-01T00:00:00Z")
    new_a = R("alpha-1.1-mc1.21.8", "2099-01-01T00:00:00Z")
    api, log = fake([old_z, new_a], workflows=["port-ci-alpha.yml", "port-ci-zeta.yml"])
    reply, rc = handle(ev("/promote"), cfg, "o/lib", api, k, sleep=lambda s: None)
    d = [x[2]["inputs"]["promote"] for x in log if x[1].endswith("/dispatches")]
    expect(rc == 0 and d == ["alpha-1.1-mc1.21.8"] and "1.21.8 (zeta): nothing this round cut" in reply,
           f"bare /promote, several mods: only what the round cut: {d} {reply} (plan opened {plan_open})")
    api, log = fake(rel, workflows=["port-ci.yml", "port-ci-kit-release.yml"])
    handle(ev("/promote 1.21.8"), cfg, "o/lib", api, k, sleep=lambda s: None)
    expect([x[1].split("/")[-2] for x in log if x[1].endswith("/dispatches")] == ["port-ci.yml"],
           "one mod (port-ci.yml present): port-ci.yml, as before")
    api, log = fake(rel)
    reply, rc = handle(ev("/promote 26.3", login="writer"), cfg, "o/lib", api, k)
    expect(reply.startswith("Only @someone") and not [x for x in log if x[0] == "POST"],
           f"anyone else: one reply naming the owner, nothing dispatched: {reply}")
    api, log = fake(rel)
    reply, rc = handle(ev("/promote soon"), cfg, "o/lib", api, k)
    expect("not a Minecraft version" in reply and not [x for x in log if x[0] == "POST"], f"garbage: usage, nothing run: {reply}")
    api, log = fake(rel)
    expect(handle(ev("/promote 1.21.8", user={"login": "someone"}), cfg, "o/lib", api, k) == (None, 0)
           and handle(dict(ev("/promote"), comment={"body": "/promote", "user": {"login": "x", "type": "Bot"}}), cfg,
                      "o/lib", api, k) == (None, 0)
           and handle(ev("lgtm"), cfg, "o/lib", api, k) == (None, 0) and not log,
           "not a plan issue, a bot, or not /promote: silent, nothing read")
    now = datetime.datetime(2026, 11, 25, 12, 0, tzinfo=datetime.timezone.utc)
    api, log = fake(rel, refuse_details=True, runs=[{"created_at": "2026-11-25T11:00:00Z", "html_url": "old"},
                                                   {"created_at": "2026-11-25T12:00:01Z", "html_url": "new"}])
    reply, rc = handle(ev("/promote"), cfg, "o/lib", api, k, sleep=lambda s: None, now=now)
    d = [x for x in log if x[1].endswith("/dispatches")]
    expect(rc == 0 and len(d) == 4 and [x[2]["inputs"]["promote"] for x in d[1::2]] ==
           ["examplemod-1.0.1-mc1.21.8-r2", "examplemod-1.0.1-mc1.21.80"]
           and "1.21.8-r2` -> Port CI promote on `neoforge-1.21.8`: new" in reply and "26.3: not promoted" in reply
           and "26.2: not promoted" in reply and "every pre-release this round cut" in reply,
           f"/promote: each version the round cut; without run details the run is found by time: {reply} {d}")
    api, log = fake([R("examplemod-1.0.0-mc1.21.8", "2026-11-01T00:00:00Z")])
    reply, rc = handle(ev("/promote"), cfg, "o/lib", api, k)
    expect("no pre-release was published since this plan opened" in reply and not [x for x in log if x[0] == "POST"],
           f"/promote with nothing new: said, nothing dispatched: {reply}")
    # "playtest_gate": a green carrier-playtest record of exactly the tag, or no promotion
    gcfg = dict(cfg, playtest_gate=True)
    t = "examplemod-1.0.1-mc1.21.8-r2"

    def with_record(rec):
        api0, log0 = fake(rel)

        def fetch(slug, branch, path):
            log0.append(("RAW", f"{slug}/{branch}/{path}", None))
            if rec is None:
                raise RuntimeError("HTTP Error 404: Not Found")
            return json.dumps(rec)
        return api0, log0, fetch
    # #413: the record gates `/promote verified` only; a plain /promote is the owner's own play and always promotes,
    # with the record's state in played_notes and the reply, as information
    for rec, want, note in [
            (None, "no playtest record for this tag",
             "no playtest record; promoted on the maintainer's own play, from o/lib#7"),
            ({"schema": 1, "tag": t, "green": False, "failed": ["real-wish/05m"], "run": "https://r/1"},
             "failed: real-wish/05m, run https://r/1",
             "playtests red (run https://r/1); promoted on the maintainer's own play, from o/lib#7"),
            ({"schema": 1, "tag": "examplemod-1.0.0-mc1.21.8", "green": True}, "the record is for",
             "playtests red; promoted on the maintainer's own play, from o/lib#7")]:
        api, log, fetch = with_record(rec)
        reply, rc = handle(ev("/promote verified 1.21.8"), gcfg, "o/lib", api, k, sleep=lambda s: None, fetch=fetch)
        expect(want in reply and "`/promote verified` needs its carrier playtests green" in reply
               and "`/promote 1.21.8` promotes it on your own play" in reply
               and not [x for x in log if x[1].endswith("/dispatches")],
               f"playtest_gate, /promote verified: {want!r} refuses, nothing dispatched: {reply}")
        api, log, fetch = with_record(rec)
        reply, rc = handle(ev("/promote 1.21.8"), gcfg, "o/lib", api, k, sleep=lambda s: None, fetch=fetch)
        d = [x for x in log if x[1].endswith("/dispatches")]
        expect(rc == 0 and len(d) == 1 and d[0][2]["inputs"]["played_notes"] == note
               and "accepted_by" not in d[0][2]["inputs"] and "promoted on your own play)" in reply
               and ("no playtest record" if rec is None else "playtests red: ") in reply,
               f"playtest_gate, plain /promote: {want!r} promotes anyway, said in the notes and reply: {reply} {d}")
    # #413 review: a tag no leg runs for (a mod without playtests): no note on a plain /promote, refused for verified
    ptc = json.dumps({"schema": 1, "forks": ["o/lib"], "legs": {"a": {"playtests": ["p/1.playtest"], "versions": ["26.3"]}}})
    for body, want_d in (("/promote 1.21.8", 1), ("/promote verified 1.21.8", 0)):
        api, log = fake(rel)
        fetch = lambda s_, b_, p_: ptc if p_.endswith("playtest-ci.json") else (_ for _ in ()).throw(
            RuntimeError("HTTP Error 404: Not Found"))
        reply, rc = handle(ev(body), gcfg, "o/lib", api, k, sleep=lambda s: None, fetch=fetch)
        d = [x for x in log if x[1].endswith("/dispatches")]
        expect(len(d) == want_d and (not d or d[0][2]["inputs"]["played_notes"] == "promoted from o/lib#7")
               and (want_d or "no carrier playtest runs for it" in reply),
               f"no leg for the tag: {body}: {'promoted with no playtest note' if want_d else 'refused'}: {reply} {d}")
    expect(played_notes("o/lib", 7, "https://github.com/o/lib/issues/3", "red")
           == "playtests red; promoted on the maintainer's own play, from o/lib#7",
           "a red record's link to a numbered issue never reaches the notes (#395)")
    api, log, fetch = with_record({"schema": 1, "tag": t, "green": True, "run": "https://r/2"})
    reply, rc = handle(ev("/promote 1.21.8"), gcfg, "o/lib", api, k, sleep=lambda s: None, fetch=fetch)
    d = [x for x in log if x[1].endswith("/dispatches")]
    expect(len(d) == 1 and d[0][2]["inputs"]["played_notes"] == "reviewed carrier playtests, run https://r/2; promoted from o/lib#7"
           and [x[1] for x in log if x[0] == "RAW"] == ["o/lib/main/.github/playtest-ci.json",
                                                         "o/lib/gate-data/playtest/examplemod-1.0.1-mc1.21.8-r2.json"],
           f"playtest_gate: a green record of the tag promotes, the run in the notes: {d} {log}")
    # #382: `/promote verified` -- Port CI's accepted_by verified, the playtest run as the suite; refused without the gate
    api, log, fetch = with_record({"schema": 1, "tag": t, "green": True, "run": "https://r/2"})
    reply, rc = handle(ev("/promote verified 1.21.8"), gcfg, "o/lib", api, k, sleep=lambda s: None, fetch=fetch)
    d = [x for x in log if x[1].endswith("/dispatches")]
    expect(len(d) == 1 and d[0][2]["inputs"]["accepted_by"] == "verified"
           and d[0][2]["inputs"]["played_notes"] == "the carrier playtests, run https://r/2; promoted from o/lib#7",
           f"/promote verified: accepted_by verified, the playtest run named: {d}")
    api, log = fake(rel)
    reply, rc = handle(ev("/promote verified 1.21.8"), cfg, "o/lib", api, k)
    expect("playtest_gate" in reply and not [x for x in log if x[1].endswith("/dispatches")],
           f"/promote verified without the playtest gate: refused, nothing dispatched: {reply}")
    api, log = fake(rel)
    handle(ev("/promote 1.21.8"), cfg, "o/lib", api, k, sleep=lambda s: None)
    expect(all("accepted_by" not in x[2]["inputs"] for x in log if x[1].endswith("/dispatches")),
           "a played /promote sends no accepted_by (a workflow without the input still takes it)")
    api, log = fake(rel)
    handle(ev("/promote 1.21.8"), cfg, "o/lib", api, k, sleep=lambda s: None,
           fetch=lambda *a: log.append(("RAW", "/".join(a), None)) or "{}")
    expect(not [x for x in log if x[0] == "RAW"], "without playtest_gate no record is read")
    for b in bad:
        print("FAIL:", b)
    print(f"plan-promote self-check: {'OK' if not bad else 'FAIL'}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
