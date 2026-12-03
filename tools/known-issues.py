#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The known-issues ledger of a fork port: every known defect, graded S1-S4 by a fixed rubric, with its status at
each Minecraft version (issue #135, part 1).

    python3 tools/known-issues.py add     [LEDGER] --title T --failure F --visibility V --reach R --workaround yes|no
                                          --lowest MC [--status MC=STATE ...] [--id ID] [--source S] [--notes N]
                                          [--file PATH ...] [--pattern REGEX] [--platform mr|cf ...]
                                          [--suspected --unverified WHY --verify-by WHAT]
    python3 tools/known-issues.py confirm [LEDGER] ID [--evidence TEXT]
    python3 tools/known-issues.py disprove [LEDGER] ID --version MC[,MC...|FROM..TO] --kind KIND --evidence TEXT [--check]
    python3 tools/known-issues.py grade   [LEDGER] ID [--failure F] [--visibility V] [--reach R] [--workaround yes|no]
                                          [--override S --reason WHY [--by WHO] | --clear-override]
    python3 tools/known-issues.py status  [LEDGER] ID [--set MC[,MC...|FROM..TO]=STATE ...] [--lowest MC] [--pattern REGEX]
    python3 tools/known-issues.py lowest  [LEDGER] [ID ...] [--at MC] [--pattern REGEX] [--json]
    python3 tools/known-issues.py list    [LEDGER] [--version MC] [--severity S1,S2] [--min S] [--open] [--platform P]
                                          [--json]
    python3 tools/known-issues.py select  [LEDGER] [--budget N] [--touched PATH ...] [--version MC ...]
                                          [--add ID ...] [--remove ID ...] [--json]
    python3 tools/known-issues.py render-issue  [LEDGER]
    python3 tools/known-issues.py release-notes [LEDGER] --version MC --tag TAG [--min S3] [--platform P] [--repo DIR]
    python3 tools/known-issues.py page    [LEDGER] --fork OWNER/REPO [--details-url URL] [--min S2]
    python3 tools/known-issues.py issue   [LEDGER] --slug OWNER/REPO [--dry-run]
    python3 tools/known-issues.py player  [LEDGER] ID TEXT
    python3 tools/known-issues.py blocks-publish [LEDGER] --version MC --platform mr|cf
    python3 tools/known-issues.py reopens [LEDGER] --version MC (--severity S | --id ID)
    python3 tools/known-issues.py render-plan --input PLAN-INPUT.json --out ISSUE.json
    python3 tools/known-issues.py read-plan (--issue N | --latest) [--slug OWNER/REPO] [--owner LOGIN|@org/team]
                                          [--from-json FILE] [--out FROZEN.json] [--decisions-dir DIR]
    python3 tools/known-issues.py render-ports [LEDGER] [--head BRANCH] [--slug OWNER/REPO] [--releases FILE |
                                          --fetch-releases] [--pinned-issue N] [--readme FILE --write] [--no-done]
    python3 tools/known-issues.py --self-check

LEDGER (where it is read from; the same options on every subcommand):
    --ledger FILE              a file (the default: <--repo or .>/.port/KNOWN-ISSUES.json)
    --repo DIR --ref REF       the ledger committed at REF (`git show REF:.port/KNOWN-ISSUES.json`): the head branch,
                               e.g. --ref neoforge-1.21.1. Read-only: add, grade and status write a file.
    --mod M                    a multi-mod repository's ledger for mod M: .port/M/KNOWN-ISSUES.json
A ledger that does not exist yet reads as empty; `add` creates it.

WHERE IT LIVES. One file per fork, `.port/KNOWN-ISSUES.json`, on the fork's HEAD branch (the root port branch, e.g.
neoforge-1.21.1; a single-version fork's only branch); one per mod, `.port/<mod>/KNOWN-ISSUES.json`, in a multi-mod
repository. It is a record, not port code: Port CI's push trigger ignores it, it never makes gates or a review stale
(tools/ci-gates.py GATE_OUTPUTS, tools/fork-port.py REVIEW_OUTPUTS, tools/port-publish.py GATES_DOC) and
`fork-branches.py cascade` never carries it to a version branch. Tools write it; nobody edits it by hand. Each write
is atomic, with sorted keys, a 2-space indent and a trailing newline, so a change is a small diff.

THE SCHEMA (schema 1):
  {"schema": 1,
   "issues": [{"id": "KI-1", "title": "...",
               "rubric": {"failure": "crash|kick|data|hang|security|build|functional|cosmetic",
                          "visibility": "always|common|rare|invisible",
                          "reach": "normal|feature|unusual|latent", "workaround": false},
               "severity": "S1".."S4",          # the rubric's grade, or the override's when there is one
               "override": null | {"severity": "S2", "reason": "...", "by": "owner"},
               "lowest": "1.21.1",              # the lowest affected Minecraft version (a key of status)
               "status": {"1.21.1": "open", "1.21.3": "fixed@<commit>", "1.21.4": "wontfix:<reason>", "1.21.5": "n/a",
                          "1.21.8": "duplicate:KI-2"},     # tracked by that issue at this version: not open here
               "source": "authors|review|gate|player",
               "files": ["src/main/java/..."],  # optional: the files the defect is in (select's S3 rule)
               "pattern": "textures/block/x",   # optional: an extended regex (git grep -E) whose match in `files` (or
                                                # anywhere, with no files) is EVIDENCE the defect may be there, never
                                                # proof (the same text can be right at another version): `lowest`
                                                # reports a hit as a candidate a person or agent confirms
               "platforms": ["cf"],             # optional: only that platform's jar (mr Modrinth, cf CurseForge);
                                                # absent: every platform
               "notes": "...",
               "player": "...",                 # optional: one line for players, in the words of the project
                                                # page's "Known issues" (`page`); absent: the title
               "confidence": "suspected",       # optional: added without a reproduction or a version comparison
                                                # (absent: confirmed); `confirm` removes it
               "disproved": [{"kind": "no-regression", "evidence": "...", "versions": ["1.21.1"],
                              "date": "2026-10-31"}]}]}   # optional: `disprove`'s records
  A version missing from status is not affected. Which releases contain an issue is never stored: release-notes works
  it out from the tag (with --repo, a fixed@<commit> that is not in the tag counts as open there).

THE RUBRIC (grade derives the severity from the recorded inputs; an owner override wins and is recorded):
  S1  failure crash, kick (or network disconnect), data (world or player data lost or corrupted), hang, security
      (an exposed credential or secret, a token leak, an exploit or privilege path) or build (the version does not
      compile or produce a jar) -- whatever else. It blocks publishing (publish-port refuses an open S1; for an issue
      scoped to one platform, that platform's upload only: `blocks-publish`). Reach latent (nothing calls the code
      today, so no player can hit it yet) makes one of these S2 instead: taken by the next rounds within their budget,
      never parked, and not blocking publishing. An override never grades one below S2 without the owner (`--owner`:
      the owner's `/grade` on the plan issue, which the round applies).
  S4  otherwise: visibility invisible, or reach unusual (an unusual setup, other mods, debug options) or latent.
  S2  otherwise: a functional failure with reach normal, visibility always or common and no workaround.
  S3  everything else: cosmetic, rare, a specific feature only, or a workaround exists. Cosmetic is S3 at most.
  The failure types beside the six S1 ones:
    functional  a feature does not work, or information or controls the player needs are missing, unreadable or
                unusable -- invisible GUI text and a missing UI element are functional;
    cosmetic    the look is wrong, but nothing the player needs is lost (a wrong colour tint, a texture seam).

LOWEST (read-only; the plan and the round run it before a fix): is the defect also at a version BELOW the one it is to
be fixed at (its lowest open version, or --at)? It finds candidates, never proof: Only the fork's `neoforge-<mc>` branches below it whose status the
ledger does not set are looked at (a version set n/a, fixed, wontfix or duplicate is trusted), by git alone on the refs
(origin's, else the local branch; no checkout). With a `pattern` (or --pattern): `git grep -E` in `files` on each such
branch -- a match is a candidate (`found`: "may be at <v> (unconfirmed)"); nothing moves a fix on a hit alone (the
plan's fix_at stays; the round's `lowest` job confirms or rejects it). With no pattern: each branch
holding a listed file byte-identical to the fix version's is `unchanged` ("lowest may be lower (unchecked)"), one
holding it changed is `present`; a branch with none of the files cannot have the defect in them. With no files and no
pattern every such branch is `unchecked`. A single-version fork has no branch below its one version: nothing to check.

SUSPECTED ENTRIES. An entry added without a reproduction or a version comparison (a lesson harvest's or a reader's
suspicion: `add --suspected`, which needs `--unverified WHY` -- why it could not be verified -- and `--verify-by WHAT`
-- what would verify it --, both written into notes as `Unverified: WHY. Verify by: WHAT.`, no JSON key of their own)
carries `"confidence": "suspected"`; `list` shows its grade as `S3?`, render-issue and the
plan issue as "(suspected)". A worker who reproduces it runs `confirm ID [--evidence TEXT]` (the marker removed, the
evidence appended to notes). One who proves it is NOT a defect runs `disprove ID --version V --kind K --evidence TEXT`,
allowed only for a suspected entry whose effective grade (the override's, when there is one) is S3 or S4, with evidence
that cites something concrete -- a commit sha, a `path:line` or a test name -- and K one of no-regression (the
original never had the behaviour), api-unchanged (the target version's API does not change it) or test-passes (a test
of the behaviour passes): each named version (open there; --version takes --set's list and range syntax) becomes
`wontfix:not a defect (disproved, K): TEXT`, the record is appended to `disproved`, and the entry is otherwise kept.
A confirmed entry, an S1/S2, vague evidence or a version disproved once before (the owner reopened it) is refused
(exit 2); `--check` says whether it would be accepted and writes nothing (it reads `--ref` too). With a git clone
(`--repo`), at least one citation must exist there -- a sha that resolves to a commit (the authors' remote included), a
path:line whose file has that many lines at some branch, or a test name some branch's tree holds: that proves the
citation exists, never the conclusion; every closure the round makes is listed for the owner in its closing comment.
A disproval at one version leaves the entry's other versions as they were (open stays open). To reopen a closed one for
good: `status --set <v>=open` and `confirm ID` (no longer suspected, so no round closes it again).

ONLY S1 GOES BACK. A finding at a version that is already done reopens it only when it is an S1 (`reopens` answers
yes, exit 0); any other finding goes into the ledger at its lowest affected version (exit 1).

SELECT (the default policy before a run): every issue still open at a version of the run graded S1; then S2s, lowest
affected version first, up to --budget (default 3); then any S3 in a file the run already touches (--touched). The
owner's --add and --remove apply last, and the output says who chose each item.

THE WEEKLY PLAN ISSUE (issue #135, part 2a; tools/weekly-plan.py runs it as a GitHub Actions workflow, no model):
  render-plan  turns the plan's input (each fork's authors' new commits, its cascade plan, its default selection and
               the other open issues; tools/weekly-plan.py writes it) into ONE issue: the deadline line first (the
               round's start; with no answer the defaults apply), then per fork the authors' commits (a checkbox to
               take them), the known issues as checkboxes pre-ticked for the defaults, the escalated decisions with
               their options (`/decide <id> <choice>`), the dependency updates (tools/weekly-plan.py deps: per
               Minecraft version, each pinned dependency with a newer compatible build, ticked by default, unticked
               with the reason for an alpha/beta, a major-version jump, a dropped Minecraft version or a provider
               switch; a failed lookup listed as "could not check"), and grade overrides (`/grade <ID> <S1-S4> [reason]`). The
               title starts `[decision needed]` when the plan escalates something or lists a suspected entry still
               unresolved two weeks or more after its mark. A previous plan issue no round
               closed is carried in: its ticks and replies, with "last week's round did not run".
  read-plan    the round's first step: the issue's checkboxes and the `/decide` and `/grade` replies, frozen as JSON.
               Only replies from the resolved owner (a user, or a member of the owner team) or from users with write
               access count; every other comment is listed under `ignored`. A checkbox is part of the issue body, which
               only the bot and users with write access can edit. Each fork's `cascade` block is what
               `fork-branches.py cascade --apply-decisions` reads (--decisions-dir writes one file per fork).
               A version-branch fork's entry also says whether the head is cascaded (`head_cascade`: false when the
               plan does not take the authors' code the head has -- new or untaken -- and then no decision applies and
               no decisions file is written) and, per selected issue, `fixes`: the lowest version still open (the
               status map, not `lowest`) and the one cascade that carries the fix. Every fork whose plan has the
               dependency section gets `dep_bumps` (the ticked ones, each with its `layer-deps.py resolve --bump`
               command; the round applies them once at setup) and `dep_kept`. Run before the plan's deadline it
               warns (the owner's window is cut short); --now records an early start the owner asked for.
  render-ports the fork README's Ports block, between `<!-- ports:begin -->` and `<!-- ports:end -->`: one row per
               Minecraft version (branch, newest pre-release or release, done state) and the known-issues links. With
               --write it replaces only the marked block (appended at the end when the README has none); every byte
               outside the markers stays as it was.
  The GitHub API is read with GITHUB_TOKEN / GH_TOKEN when set, else with the `gh` command line.

Exit codes: 0 ok (reopens: it reopens; blocks-publish: nothing blocks); 1 reopens: it does not reopen;
blocks-publish: an open S1 applies to that platform; 2 bad input or an invalid ledger.
"""
import argparse
import collections
import datetime
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import tempfile

SCHEMA = 1
LEDGER_NAME = "KNOWN-ISSUES.json"
SEVERITIES = ("S1", "S2", "S3", "S4")
FAILURES = ("crash", "kick", "data", "hang", "security", "build", "functional", "cosmetic")
BLOCKING = ("crash", "kick", "data", "hang", "security", "build")
PLATFORMS = ("mr", "cf")                     # the Modrinth and CurseForge jars (port-ci.py --variant-jar)
VISIBILITY = ("always", "common", "rare", "invisible")
REACH = ("normal", "feature", "unusual", "latent")
WORKAROUND = ("yes", "no")                   # `add --workaround`, and a round worker's `finding:` line
SOURCES = ("authors", "review", "gate", "player")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MOD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MC_RE = re.compile(r"^\d+(?:\.\d+){1,3}$")
STATE_RE = re.compile(r"^(?:open|n/a|fixed@[0-9a-f]{7,40}|wontfix:\S.*|duplicate:[A-Za-z0-9][A-Za-z0-9._-]{0,63})$")
DEFAULT_BUDGET = 3
TOP_KEYS = {"schema", "issues"}
ISSUE_KEYS = {"id", "title", "rubric", "severity", "override", "lowest", "status", "source", "files", "pattern",
              "platforms", "notes", "player", "confidence", "disproved"}
SUSPECTED = "suspected"                      # the one `confidence` value (absent: confirmed)
DISPROOF_KINDS = ("no-regression", "api-unchanged", "test-passes")
# concrete evidence: a commit sha (7-40 hex with a digit and a letter: not a word, not a number), a path:line, or a test
# name (FooTest, FooTest#bar, testBar, test_bar)
SHA_RE = r"(?<![0-9A-Za-z])(?=[0-9a-f]*[0-9])(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}(?![0-9A-Za-z])"
PATH_LINE_RE = r"([\w./-]+\.\w+):(\d+)"
TEST_RE = r"\b[A-Z]\w*Tests?\b|\btest(?:_\w+|[A-Z]\w*)"
EVIDENCE_RE = re.compile(f"{SHA_RE}|{PATH_LINE_RE}|{TEST_RE}")


class Invalid(Exception):
    pass


def mc_key(v):
    return tuple(int(x) for x in v.split("."))


def sev_rank(s):
    return SEVERITIES.index(s)


def derive(rubric):
    """The rubric's severity for its recorded inputs."""
    if rubric["failure"] in BLOCKING:
        return "S2" if rubric["reach"] == "latent" else "S1"
    if rubric["visibility"] == "invisible" or rubric["reach"] in ("unusual", "latent"):
        return "S4"
    if (rubric["failure"] == "functional" and rubric["reach"] == "normal"
            and rubric["visibility"] in ("always", "common") and not rubric["workaround"]):
        return "S2"
    return "S3"


def effective(issue):
    o = issue.get("override")
    return o["severity"] if o else derive(issue["rubric"])


# ---------------------------------------------------------------- validation

def validate(data):
    """Raise Invalid naming the entry and field of the first problem."""
    if not isinstance(data, dict):
        raise Invalid("the ledger is not a JSON object")
    if data.get("schema") != SCHEMA:
        raise Invalid(f"schema {data.get('schema')!r}: this tool reads schema {SCHEMA}")
    extra = set(data) - TOP_KEYS
    if extra:
        raise Invalid(f"unknown top-level key(s): {', '.join(sorted(extra))}")
    issues = data.get("issues")
    if not isinstance(issues, list):
        raise Invalid("`issues` is not a list")
    seen = set()
    for n, e in enumerate(issues):
        where = f"issue #{n + 1}"
        if not isinstance(e, dict):
            raise Invalid(f"{where} is not an object")
        i = e.get("id")
        if not isinstance(i, str) or not ID_RE.match(i):
            raise Invalid(f"{where}: id {i!r} is not a short name ([A-Za-z0-9._-])")
        where = f"issue {i}"
        if i in seen:
            raise Invalid(f"{where}: duplicate id")
        seen.add(i)
        extra = set(e) - ISSUE_KEYS
        if extra:
            raise Invalid(f"{where}: unknown key(s) {', '.join(sorted(extra))}")
        for k in ("title", "rubric", "severity", "lowest", "status", "source"):
            if k not in e:
                raise Invalid(f"{where}: no {k}")
        if not isinstance(e["title"], str) or not e["title"].strip():
            raise Invalid(f"{where}: empty title")
        r = e["rubric"]
        if not isinstance(r, dict) or set(r) != {"failure", "visibility", "reach", "workaround"}:
            raise Invalid(f"{where}: rubric must hold exactly failure, visibility, reach and workaround")
        for k, allowed in (("failure", FAILURES), ("visibility", VISIBILITY), ("reach", REACH)):
            if r[k] not in allowed:
                raise Invalid(f"{where}: rubric {k} {r[k]!r} is not one of {', '.join(allowed)}"
                              + (" (`visual` is now `cosmetic`, or `functional` when the player loses something "
                                 "they need)" if r[k] == "visual" else ""))
        if not isinstance(r["workaround"], bool):
            raise Invalid(f"{where}: rubric workaround must be true or false")
        o = e.get("override")
        if o is not None:
            if not isinstance(o, dict) or o.get("severity") not in SEVERITIES or not str(o.get("reason", "")).strip() \
                    or set(o) - {"severity", "reason", "by"}:
                raise Invalid(f"{where}: override must be null or {{severity S1-S4, reason, by}}")
        if e["severity"] != effective(e):
            raise Invalid(f"{where}: severity {e['severity']!r} is not what its rubric and override give "
                          f"({effective(e)}): re-grade it with `known-issues.py grade {i}`")
        st = e["status"]
        if not isinstance(st, dict) or not st:
            raise Invalid(f"{where}: status must map at least one Minecraft version to a state")
        for v, s in st.items():
            if not MC_RE.match(str(v)):
                raise Invalid(f"{where}: status key {v!r} is not a Minecraft version")
            if not isinstance(s, str) or not STATE_RE.match(s):
                raise Invalid(f"{where}: status {v}={s!r} is not open, fixed@<commit>, wontfix:<reason>, "
                              "duplicate:<ID> or n/a")
        lo = e["lowest"]
        if not isinstance(lo, str) or not MC_RE.match(lo) or st.get(lo) in (None, "n/a"):
            raise Invalid(f"{where}: lowest {lo!r} must be a version in status that is affected (not n/a)")
        if any(mc_key(v) < mc_key(lo) and s != "n/a" for v, s in st.items()):
            raise Invalid(f"{where}: a version below lowest {lo} is affected: lowest must be the lowest")
        if e["source"] not in SOURCES:
            raise Invalid(f"{where}: source {e['source']!r} is not one of {', '.join(SOURCES)}")
        if "files" in e and (not isinstance(e["files"], list) or not all(isinstance(f, str) and f for f in e["files"])):
            raise Invalid(f"{where}: files must be a list of paths")
        if "pattern" in e and (not isinstance(e["pattern"], str) or not e["pattern"].strip() or "\n" in e["pattern"]):
            raise Invalid(f"{where}: pattern must be one line of text (an extended regex, git grep -E)")
        pl = e.get("platforms", PLATFORMS)
        if "platforms" in e and (not isinstance(pl, list) or not pl or len(set(pl)) != len(pl)
                                 or not set(pl) <= set(PLATFORMS)):
            raise Invalid(f"{where}: platforms must be a non-empty list of {', '.join(PLATFORMS)} (absent: all)")
        if "notes" in e and not isinstance(e["notes"], str):
            raise Invalid(f"{where}: notes must be text")
        if "player" in e and (not isinstance(e["player"], str) or not e["player"].strip() or "\n" in e["player"]):
            raise Invalid(f"{where}: player must be one line of text")
        if "confidence" in e and e["confidence"] != SUSPECTED:
            raise Invalid(f"{where}: confidence {e['confidence']!r} must be {SUSPECTED!r} (absent: confirmed)")
        dp = e.get("disproved", [])
        if "disproved" in e and (not isinstance(dp, list) or not dp or not all(
                isinstance(x, dict) and set(x) == {"kind", "evidence", "versions", "date"} and x["kind"] in DISPROOF_KINDS
                and isinstance(x["evidence"], str) and x["evidence"].strip() and isinstance(x["versions"], list)
                and x["versions"] and all(isinstance(v, str) and MC_RE.match(v) for v in x["versions"])
                and isinstance(x["date"], str) for x in dp)):
            raise Invalid(f"{where}: disproved must be a non-empty list of {{kind ({', '.join(DISPROOF_KINDS)}), "
                          "evidence, versions, date}")
    for e in issues:              # duplicate:<ID> names another issue of this ledger
        for v, s in e["status"].items():
            if s.startswith("duplicate:") and (s[10:] == e["id"] or s[10:] not in seen):
                raise Invalid(f"issue {e['id']}: status {v}={s!r}: duplicate:<ID> must name another issue of this ledger")
    return data


def finding_problems(fd):
    """What keeps a keep-current round worker's `finding:` line (tools/round.py, one JSON object) from becoming this
    tool's `add` arguments -- the same vocabulary `add` takes -- one problem per field, naming the values allowed. []
    when it would be added. round.py record refuses a summary with a problem here, while its worker can still fix the
    line (#371: one refused at the ledger step, after the worker was gone, was lost)."""
    if not isinstance(fd, dict):
        return ["the line is not one JSON object"]
    out = []
    if not isinstance(fd.get("title"), str) or not fd["title"].strip():
        out.append("title: empty -- one line naming the defect")
    for k, allowed in (("failure", FAILURES), ("visibility", VISIBILITY), ("reach", REACH), ("workaround", WORKAROUND)):
        v = fd.get(k)
        if not isinstance(v, str) or v not in allowed:
            out.append(f"{k}: {json.dumps(v)[:80] if v is not None else 'missing'} is not one of {', '.join(allowed)}")
    lo = fd.get("lowest")
    if lo is not None and not (isinstance(lo, str) and MC_RE.match(lo)):
        out.append(f"lowest: {json.dumps(lo)[:80]} is not a Minecraft version (e.g. 1.21.4)")
    return out


def empty():
    return {"schema": SCHEMA, "issues": []}


# ---------------------------------------------------------------- reading and writing

def ledger_rel(mod=None):
    if mod is not None and not MOD_RE.match(mod):
        raise Invalid(f"--mod {mod!r} is not a mod id")
    return f".port/{mod}/{LEDGER_NAME}" if mod else f".port/{LEDGER_NAME}"


def read_ledger(path=None, repo=None, ref=None, mod=None):
    """-> validated ledger dict. From `ref` (git show REF:<ledger>) when given, else from the file."""
    if ref:
        r = subprocess.run(["git", "-C", str(repo or "."), "show", f"{ref}:{ledger_rel(mod)}"], capture_output=True,
                           text=True, encoding="utf-8")
        if r.returncode:
            ok = subprocess.run(["git", "-C", str(repo or "."), "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
                                capture_output=True).returncode == 0
            if not ok:
                raise Invalid(f"no commit {ref!r} in {repo or '.'}")
            return empty()                                       # the ref has no ledger yet
        text = r.stdout
    else:
        p = pathlib.Path(path)
        if not p.is_file():
            return empty()
        text = p.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError as e:
        raise Invalid(f"not JSON: {e}")
    return validate(data)


def natural(i):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", i)]


def dump(data):
    data = {**data, "issues": sorted(data["issues"], key=lambda e: natural(e["id"]))}
    return json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def write_ledger(path, data):
    """Atomic: a temporary file beside it, then a rename. Refused in a version branch's checkout: the ledger lives on
    the head branch only (issue #135 section 3; #359: a per-branch copy numbers its rows by itself)."""
    validate(data)
    vb = version_branch_of(path)
    if vb:
        raise Invalid(f"{path}: this checkout is the version branch {vb}; the known-issues ledger lives on the head branch "
                      "only -- write it there (a finding in a round: its `finding:` line, filed by the driver)")
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".known-issues.", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(dump(data))
        os.replace(tmp, p)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------- queries

def find(data, i):
    for e in data["issues"]:
        if e["id"] == i:
            return e
    raise Invalid(f"no issue {i!r} in the ledger")


def open_versions(e):
    return sorted((v for v, s in e["status"].items() if s == "open"), key=mc_key)


def versions(data):
    return sorted({v for e in data["issues"] for v in e["status"]}, key=mc_key)


def order(e):
    return (sev_rank(e["severity"]), mc_key(e["lowest"]), natural(e["id"]))


def select(data, budget=DEFAULT_BUDGET, touched=(), run_versions=(), add=(), remove=()):
    """The default policy (issue #135 section 8) -> [(issue, why)] in the order they are taken."""
    for i in (*add, *remove):
        find(data, i)
    rv = set(run_versions)

    def live(e):
        ov = open_versions(e)
        return [v for v in ov if v in rv] if rv else ov
    cand = [e for e in data["issues"] if live(e)]
    out = [(e, "S1: always taken") for e in sorted(cand, key=order) if e["severity"] == "S1"]
    s2 = sorted((e for e in cand if e["severity"] == "S2"), key=order)
    out += [(e, f"S2 within the budget of {budget}, lowest affected version first") for e in s2[:max(budget, 0)]]
    t = set(touched)
    out += [(e, "S3 in a file the run already touches") for e in sorted(cand, key=order)
            if e["severity"] == "S3" and t & set(e.get("files", []))]
    taken = {e["id"] for e, _ in out}
    out += [(find(data, i), "added by the owner") for i in add if i not in taken]
    gone = set(remove)
    return [(e, why) for e, why in out if e["id"] not in gone]


def version_refs(repo):
    """{mc: ref} of the fork's `neoforge-<mc>` branches: origin's (what is pushed), else the local branch."""
    r = subprocess.run(["git", "-C", str(repo), "for-each-ref", "--format=%(refname)", "refs/heads/neoforge-*",
                        "refs/remotes/origin/neoforge-*"], capture_output=True, text=True, encoding="utf-8")
    out = {}
    for ref in sorted(r.stdout.split(), key=lambda x: x.startswith("refs/remotes/")):     # origin's last: it wins
        v = ref.rsplit("/neoforge-", 1)[-1]
        if MC_RE.match(v):
            out[v] = ref
    return out


def _tree(repo, ref, cache):
    """{path: blob} of a ref's whole tree, read once per ref."""
    if ref not in cache:
        r = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "-z", ref], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        cache[ref] = {ln.split("\t", 1)[1]: ln.split()[2] for ln in r.stdout.split("\0") if "\t" in ln} if not r.returncode else {}
    return cache[ref]


def lowest_check(repo, e, at=None, refs=None, pattern=None, cache=None):
    """Is the defect also below the version it is to be fixed at (LOWEST in the module text)? Read-only, git alone.
    -> {"id", "at", "below": [versions looked at], "how": "pattern"|"files"|None, "found": [...], "unchanged": [...],
    "present": [...], "unchecked": [...], "lowest": the lowest found (else at), "error": None or why}."""
    refs = version_refs(repo) if refs is None else refs
    cache = {} if cache is None else cache
    ov = open_versions(e)
    at = at or (ov[0] if ov else e["lowest"])
    below = sorted((v for v in refs if mc_key(v) < mc_key(at) and e["status"].get(v, "open") == "open"), key=mc_key)
    pat = pattern or e.get("pattern")
    files = list(e.get("files") or [])
    out = {"id": e["id"], "at": at, "below": below, "how": "pattern" if pat else "files" if files else None,
           "found": [], "unchanged": [], "present": [], "unchecked": [], "lowest": at, "error": None}
    for v in below:
        if pat:
            r = subprocess.run(["git", "-C", str(repo), "grep", "-q", "-E", "-e", pat, refs[v], "--", *files],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode == 0:
                out["found"].append(v)
            elif r.returncode != 1:
                out["unchecked"].append(v)
                out["error"] = (r.stderr.strip() or f"git grep exit {r.returncode}")[-200:]
        elif files:
            here, mine = _tree(repo, refs[v], cache), _tree(repo, refs[at], cache) if at in refs else {}
            hit = [f for f in files if f in here]
            if any(here[f] == mine.get(f) for f in hit):
                out["unchanged"].append(v)
            elif hit:
                out["present"].append(v)
        else:
            out["unchecked"].append(v)
    if out["found"]:
        out["lowest"] = out["found"][0]
    return out


def lowest_note(r):
    """A plan line's words for a lowest_check result ("" when it says nothing)."""
    if r.get("found"):
        return f"may be at {', '.join(r['found'])} (unconfirmed: its pattern is there)"
    if r.get("unchanged"):
        return f"lowest may be lower (unchecked): {', '.join(r['unchanged'])} {'has' if len(r['unchanged']) == 1 else 'have'} its file unchanged"
    return ""


def lowest_line(r):
    """`lowest`'s words for one result."""
    if r["found"]:
        return f"may be at {', '.join(r['found'])} (unconfirmed: the pattern is there)"
    if r["unchanged"]:
        return f"lowest may be lower (unchecked): {', '.join(r['unchanged'])} hold the file unchanged"
    if r["how"] is None and r["below"]:
        return f"unchecked: no files and no pattern ({', '.join(r['below'])} below)"
    return (f"nothing below ({len(r['below'])} version(s) looked at" + (f" by {r['how']}" if r["how"] else "")
            + (f"; {', '.join(r['present'])} hold the file changed" if r["present"] else "")
            + (f"; unchecked {', '.join(r['unchecked'])}" if r["unchecked"] else "") + ")")


def applies(e, platform):
    """Does the issue affect that platform's jar? (no platforms key: every platform)"""
    return platform is None or platform in e.get("platforms", PLATFORMS)


def scope(e):
    return f" ({'/'.join(e['platforms'])} only)" if e.get("platforms") and set(e["platforms"]) != set(PLATFORMS) else ""


def blocks_publish(data, version, platform):
    """The open S1s at `version` that apply to `platform`'s jar."""
    return [e for e in sorted(data["issues"], key=order)
            if e["severity"] == "S1" and e["status"].get(version) == "open" and applies(e, platform)]


def reopens(severity):
    return severity == "S1"


def fixed_in(repo, commit, tag):
    """True / False: the fix commit is / is not in the tag; None when git cannot tell."""
    r = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", commit, tag], capture_output=True)
    return {0: True, 1: False}.get(r.returncode)


def fixes_missing(data, version, tag, repo, platform=None):
    """The S1s recorded fixed at `version` (fixed@<commit>) whose fix the release `tag` does not carry: [(issue, why)].
    git decides (merge-base --is-ancestor): a fix commit that is not in the tag, or that this clone cannot place, is
    missing -- a release never ships an S1 the ledger calls fixed without proving the fix is in it. This is what the
    fix-ledger issues' per-release columns asserted by hand; it needs nothing written per release."""
    out = []
    for e in sorted(data["issues"], key=order):
        s = e["status"].get(version, "")
        if e["severity"] != "S1" or not s.startswith("fixed@") or not applies(e, platform):
            continue
        inside = fixed_in(repo, s[6:], tag)
        if inside is not True:
            out.append((e, f"its fix {s[6:]} is not in {tag}" if inside is False else
                           f"git cannot place its fix {s[6:]} against {tag} in this clone"))
    return out


def release_notes(data, version, tag, min_sev="S3", repo=None, platform=None):
    rows = []
    for e in sorted(data["issues"], key=order):
        if sev_rank(e["severity"]) > sev_rank(min_sev) or not applies(e, platform):
            continue
        s = e["status"].get(version, "n/a")
        if s == "open":
            rows.append((e, ""))
        elif s.startswith("fixed@") and repo is not None:
            inside = fixed_in(repo, s[6:], tag)
            if inside is not True:
                rows.append((e, " (fixed after this release)" if inside is False else
                             " (its fix commit is not in this clone: listed as open)"))
    lines = [f"### Known issues in {tag} (Minecraft {version}{', ' + platform + ' jar' if platform else ''})", ""]
    if not rows:
        lines.append(f"No known issues at {min_sev} or above.")
    for e, extra in rows:
        lines.append(f"- **{e['severity']}** {e['title']} ({e['id']}){'' if platform else scope(e)}{extra}")
    lines += ["", f"_From the port's known-issues ledger; {'S1' if min_sev == 'S1' else 'S1-' + min_sev} listed._"]
    return "\n".join(lines) + "\n"


def span(vs, known):
    """Minecraft versions as a player reads them: a run of consecutive known versions as "A to B"."""
    idx = sorted(known.index(v) for v in vs)
    runs, start = [], idx[0]
    for a, b in zip(idx, idx[1:] + [None]):
        if b != a + 1:
            runs.append(known[start] if start == a else
                        f"{known[start]} and {known[a]}" if a == start + 1 else f"{known[start]} to {known[a]}")
            start = b
    return ", ".join(runs)


ISSUE_MARK = "<!-- known-issues: generated by tools/known-issues.py render-issue"   # render_issue's first line
ISSUE_TITLE = "Known issues"


def known_issues_issue(slug, api=None):
    """The fork's open "Known issues" issue (render_issue's body, its marker first), the oldest when there are several,
    or None."""
    rows = gh_pages(f"/repos/{slug}/issues?state=open", api or gh_api)
    hits = sorted((i for i in rows if "pull_request" not in i and (i.get("body") or "").startswith(ISSUE_MARK)),
                  key=lambda i: i["number"])
    return hits[0] if hits else None


def publish_issue(data, slug, dry=False, api=None, say=print):
    """Create the fork's "Known issues" issue from the ledger (render_issue), or bring its body up to date; a new one
    is pinned (best effort: GitHub's GraphQL pinIssue). -> its URL (None on a dry run with none yet)."""
    api = api or gh_api
    body, cur = render_issue(data), known_issues_issue(slug, api)
    if dry:
        say(f"would {'create' if cur is None else 'update' if cur.get('body') != body else 'leave'} the known-issues "
            f"issue of {slug}" + (f" (#{cur['number']})" if cur else ""))
        return cur and cur.get("html_url")
    if cur is None:
        cur = api(f"/repos/{slug}/issues", "POST", {"title": ISSUE_TITLE, "body": body})
        say(f"created {cur['html_url']}")
        try:
            api("graphql", "POST", {"query": "mutation($id: ID!) { pinIssue(input: {issueId: $id}) { issue { number } } }",
                                    "variables": {"id": cur["node_id"]}})
            say(f"pinned #{cur['number']}")
        except Exception as e:          # noqa: BLE001 -- pinning is a convenience: the issue is there either way
            say(f"note: could not pin #{cur['number']} ({str(e)[:160]}): pin it on GitHub")
    elif cur.get("body") != body:
        api(f"/repos/{slug}/issues/{cur['number']}", "PATCH", {"body": body})
        say(f"updated {cur['html_url']}")
    else:
        say(f"{cur['html_url']} is up to date")
    return cur["html_url"]


def details_link(fork, api=None):
    """Where a page sends readers for the details: the fork's "Known issues" issue when it has one, else its issue
    tracker (also when GitHub cannot be read)."""
    try:
        hit = known_issues_issue(fork, api)
    except Exception:                   # noqa: BLE001 -- offline or no access: the tracker is still right
        hit = None
    return hit["html_url"] if hit else f"https://github.com/{fork}/issues"


def page(data, fork, details_url=None, min_sev="S2"):
    """The project page's "Known issues" section (Modrinth and CurseForge): each issue open at some version and graded
    `min_sev` or worse (S1-S2 by default: an open S1 is never published, so in practice the S2s), in its `player`
    words, with the versions it is open at. S3 and S4 are not listed; the closing line links the details for anyone
    who wants them (the fork's issue tracker by default)."""
    known = versions(data)
    rows = [e for e in sorted(data["issues"], key=order)
            if sev_rank(e["severity"]) <= sev_rank(min_sev) and open_versions(e)]
    url = details_url or f"https://github.com/{fork}/issues"
    lines = ["## Known issues", ""]
    for e in rows:
        text = (e.get("player") or e["title"]).strip().rstrip(".")
        lines.append(f"- **Minecraft {span(open_versions(e), known)}:** {text}.{scope(e)}")
    if rows:
        lines += ["", f"Smaller known issues, and more detail on these: [the port's issue tracker]({url})."]
    else:
        lines.append(f"No major known issues. Smaller ones, and more detail: [the port's issue tracker]({url}).")
    return "\n".join(lines) + "\n"


def cell(s):
    if s is None or s == "n/a":
        return "n/a"
    if s.startswith("fixed@"):
        return f"fixed `{s[6:13]}`"
    if s.startswith("wontfix:"):
        return "wontfix"
    if s.startswith("duplicate:"):
        return f"dup of {s[10:]}"
    return "**open**"


def md(text):
    return text.replace("|", "\\|").replace("\n", " ")


def render_issue(data):
    vs = versions(data)
    out = ["<!-- known-issues: generated by tools/known-issues.py render-issue from .port/KNOWN-ISSUES.json; "
           "do not edit by hand -->", "## Known issues by Minecraft version", ""]
    issues = sorted(data["issues"], key=order)
    if not issues:
        return "\n".join(out + ["No known issues.", ""])
    counts = {s: sum(1 for e in issues if e["severity"] == s and open_versions(e)) for s in SEVERITIES}
    out += ["Open: " + ", ".join(f"{s} {counts[s]}" for s in SEVERITIES) + ".", ""]
    out.append("| Sev | ID | Issue | " + " | ".join(vs) + " |")
    out.append("|---|---|---| " + " | ".join("---" for _ in vs) + " |")
    for e in issues:
        sev = e["severity"] + ("\\*" if e.get("override") else "")
        title = e["title"] + scope(e) + (" (suspected)" if suspected(e) else "")
        out.append(f"| {sev} | {e['id']} | {md(title)} | " + " | ".join(cell(e["status"].get(v)) for v in vs) + " |")
    notes = [f"- {e['id']}: graded {e['override']['severity']} by {e['override'].get('by', 'owner')} "
             f"(the rubric gives {derive(e['rubric'])}): {md(e['override']['reason'])}" for e in issues if e.get("override")]
    notes += [f"- {e['id']} at {v}: won't fix: {md(s[8:])}" for e in issues
              for v, s in sorted(e["status"].items(), key=lambda x: mc_key(x[0])) if s.startswith("wontfix:")]
    notes += [f"- {e['id']} at {v}: a duplicate of {s[10:]} (tracked there)" for e in issues
              for v, s in sorted(e["status"].items(), key=lambda x: mc_key(x[0])) if s.startswith("duplicate:")]
    if notes:
        out += ["", "\\* an owner override.", ""] + notes
    if any(suspected(e) for e in issues):
        out += ["", "(suspected): recorded without a reproduction yet; the round verifies it before fixing it."]
    out += ["", "S1 crash, kick, data loss or hang (blocks publishing); S2 a core feature broken in normal play, no "
            "workaround, or a crash on a path nothing calls yet; S3 cosmetic, uncommon or with a workaround; S4 "
            "invisible or an unusual setup."]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the weekly plan issue (issue #135, part 2a)

PLAN_MARK = "<!-- weekly-plan:v1 -->"
DATA_BEGIN, DATA_END = "<!-- weekly-plan:data", "-->"
CHOICES = ("take", "keep", "patch", "content")
DEFERRED_CHOICE = re.compile(r"^deferred:[A-Za-z0-9._:-]+$")    # keep ours, deferred on a dependency the version drops


def valid_choice(val):
    """A cascade decision's answer: take, keep, patch, content, or deferred:<dependency> (fork-branches.py
    --apply-decisions: ours kept, the authors' change a deferred entry while the version drops that dependency)."""
    return val in CHOICES or bool(DEFERRED_CHOICE.match(val or ""))
WRITE_PERMS = ("admin", "maintain", "write")
BOT = "github-actions[bot]"
SHOWN_COMMITS = 20
CHECKBOX_RE = re.compile(r"(?m)^\s*[-*] \[( |x|X)\] .*?<!-- (ki|authors|dep|adopt):(\S+?) (default|candidate) -->\s*$")
DECIDE_RE = re.compile(r"^/decide\s+(\S+)\s+(\S+)\s*(.*)$")
GRADE_RE = re.compile(r"^/grade\s+(\S+)\s+(\S+)\s*(.*)$")


def data_block(d):
    """The issue's machine-readable part: JSON in an HTML comment (no `--` can end it early)."""
    return DATA_BEGIN + "\n" + json.dumps(d, sort_keys=True, ensure_ascii=True).replace("--", "-\\u002d") + "\n" + DATA_END


def plan_data(body):
    i = (body or "").find(DATA_BEGIN)
    if i < 0 or PLAN_MARK not in body:
        raise Invalid("not a weekly plan issue (no weekly-plan:data block)")
    j = body.find(DATA_END, i + len(DATA_BEGIN))
    try:
        return json.loads(body[i + len(DATA_BEGIN):j])
    except ValueError as e:
        raise Invalid(f"the plan issue's data block is not JSON: {e}")


def mention(owner):
    return "@" + (owner.get("login") or owner.get("team") or "?")


def resolve_owner(plan_owner, repo_owner, owner_type):
    """The fork owner a plan is addressed to: plan_owner (a user, or `@org/team`) from the fork's port config, else
    the repository's owner when that is a user. An organization with no plan_owner has no single owner: Invalid."""
    p = (plan_owner or "").strip().lstrip("@")
    if p:
        if re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", p):
            return {"team": p}
        if re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", p):
            return {"login": p}
        raise Invalid(f"plan_owner {plan_owner!r} is neither a GitHub login nor @org/team")
    if (owner_type or "").lower() == "user" and repo_owner:
        return {"login": repo_owner}
    raise Invalid(f"{repo_owner or 'the repository'} is owned by an organization and the fork's port config names no "
                  "plan_owner: re-run keep-current setup (tools/weekly-plan.py install --plan-owner LOGIN|@org/team)")


def _q(fork_repo, i, multi, clash):
    return f"{fork_repo}:{i}" if multi and i in clash else i


def _where(r):
    """An issue's versions on its plan line: the lowest version still open (the status map: where the round makes the
    fix) when it is not the first affected one, else `lowest` as before."""
    lo = r.get("lowest_open")
    w = f"lowest open {lo} (first affected {r['lowest']})" if lo and lo != r["lowest"] else f"lowest {r['lowest']}"
    return w + (f" ({r['lowest_note']})" if r.get("lowest_note") else "")


def _commit_line(c):
    return (f"- `{c['sha'][:12]}` {md(c['subject'])}" + (" (a merge of the authors' branch)" if c.get("merge") else "")
            + (f" -- not in {', '.join(c['versions'])}" if c.get("versions") else ""))


def fix_plan(f, selected, head_cascade):
    """Per selected issue of a version-branch fork: the version its fix is made at (the lowest one still open at plan
    time, `fix_at`) and the one cascade that carries it up -- never the head's untaken authors' code unless the plan
    takes it (head_cascade). -> [{"id", "at", "how", "cascade"}]."""
    rng = (f.get("cascade") or {}).get("range", "")
    head, newest = (rng.split("..", 1) + [""])[:2] if ".." in rng else (f["head"], "")
    base = f.get("base_version") or (head[len("neoforge-"):] if head.startswith("neoforge-") else None)
    out = []
    for i in selected:
        at = (f.get("fix_at") or {}).get(i)
        tool = "python3 tools/fork-branches.py cascade --repo <checkout>"
        if not at:
            how, cmd = "no open version in the plan's ledger: read the ledger's status map", None
        elif at == base and head_cascade:
            how, cmd = f"on the head {head}; the head cascade carries it", f"{tool} {head}..{newest}"
        elif at == base:
            how = (f"on a branch fix/{i} cut from the lowest version's port_taken, not on the head (the head has authors' "
                   f"code this plan does not take); merged into {head} too")
            cmd = f"{tool} {head}..{newest} --port-ref fix/{i}"
        elif at == newest:
            how, cmd = f"on neoforge-{at}, the newest version: nothing to cascade", None
        else:
            how, cmd = f"on neoforge-{at}, then cascaded from that version branch", f"{tool} {at}..{newest}"
        out.append({"id": i, "at": at, "how": how, "cascade": cmd})
    return out


SAFE_COORD = re.compile(r"^[A-Za-z0-9._+:-]+$")      # tools/layer-deps.py's: what a --bump command may carry


def esc(text):
    """Registry text (a build's name, a reason) for the issue: no code span, mention or table cell it could open."""
    return md(str(text)).replace("`", "\\`").replace("@", "&#64;").replace("<", "&lt;")


def dep_key(r):
    return f"{r['mc']} {r['ga']} {r['to']}"


DEV_ROLES = ("extra", "build-only")     # tools/layer-deps.py's roles of a dependency players never get from the fork


def dep_lines(repo, du, carried):
    """The plan's "Dependency updates" lines of one fork: a box per pinned dependency with a newer compatible build,
    ticked by default unless it has a reason to look first (then unticked, the reason shown); a carried tick wins; a
    lookup that failed listed as "could not check". Production (role "required", no role known, every restore) comes
    first; Dev-only (role "extra" / "build-only": players never get it from the fork) and the "could not check" list
    sit in collapsed <details> blocks -- the same boxes, which read-plan reads wherever they are."""
    ok = lambda r: all(SAFE_COORD.match(str(r.get(k) or "")) for k in ("mc", "ga", "from", "to"))
    rows = [r for r in du.get("rows", []) if ok(r)]
    un = list(du.get("unchecked", [])) + [{"mc": r.get("mc"), "ga": r.get("ga"), "coord": r.get("from"),
                                           "why": "a coordinate holds characters a command must not carry"}
                                          for r in du.get("rows", []) if not ok(r)]
    code = lambda x: f"`{x}`" if SAFE_COORD.match(str(x or "")) else esc(x)
    off = du.get("off") or []
    if not rows and not un and off:
        return off_lines(off, code)
    if not rows and not un:
        return [f"Every pinned CurseForge/Modrinth dependency is on its newest compatible build ({du.get('checked', 0)} "
                "checked)." if du.get("checked") else "No CurseForge/Modrinth dependency pinned."]

    def box(r):
        on = carried.get(dep_key(r), r["default"])
        if r.get("rung"):            # a mod off at a version until upstream builds exist (tools/rung-off.py, #365)
            return (f"- [{'x' if on else ' '}] **turn back on** `{r['ga'][len('mods-off:'):]}` at {r['mc']}: every "
                    f"artefact it waited on has a {r['mc']} build now ("
                    + "; ".join(f"`{x}`" if ARTEFACT.match(x) else esc(x) for x in str(r.get("to_name") or "").split("; "))
                    + "); ticked, the round runs "
                    "`rung-off.py on` there (the line out, its lock re-pinned, its workflow rendered) and gates and "
                    "releases it like any rung" + ("" if r["default"] else f" -- not ticked by default: {esc(r['why'])}")
                    + f" <!-- dep:{repo}:{r['id']} {'default' if r['default'] else 'candidate'} -->")
        names = f" ({esc(r.get('from_name'))} -> {esc(r.get('to_name'))}, {esc(r.get('channel') or '?')})"
        return (f"- [{'x' if on else ' '}] " + ("**restore** " if r.get("restore") else "")
                + f"`{r['ga']}` at {r['mc']}: `{r['from']}` -> `{r['to']}`{names}"
                + ("" if r["default"] else f" -- not ticked by default: {esc(r['why'])}")
                + (f" -- needs NeoForge `{r['neo']['needs']}` (the branch has `{r['neo']['from']}`): ticked, it also "
                   f"moves NeoForge to `{r['neo']['to']}`" if (r.get("neo") or {}).get("to")
                   and all(SAFE_COORD.match(str(r["neo"].get(k) or "")) for k in ("needs", "from", "to")) else "")
                + (f" -- requires {esc(', '.join(r['requires']))}" if r.get("requires") else "")
                + f" <!-- dep:{repo}:{r['id']} {'default' if r['default'] else 'candidate'} -->")
    dev = [r for r in rows if r.get("role") in DEV_ROLES and not r.get("restore")]
    prod = [r for r in rows if r not in dev]
    out = []
    if rows:
        out += ["Ticked, the round bumps it once at its setup (`tools/layer-deps.py resolve --bump`, in that version's "
                "checkout); unticked, the pin stays. Nothing else moves a pinned dependency.", ""]
    if prod:
        out += ["**Production (players install these)**:", ""] + [box(r) for r in prod]
    if dev:
        ticked = sum(1 for r in dev if carried.get(dep_key(r), r["default"]))
        out += ([""] if prod else []) + [
            "<details><summary>" + f"{len(dev)} dev-only dependency bump{'' if len(dev) == 1 else 's'} ({ticked} ticked): "
            "not shipped to players</summary>", ""] + [box(r) for r in dev] + ["", "</details>"]
    if un:
        out += ["", f"<details><summary>Could not check {len(un)} pin{'' if len(un) == 1 else 's'} (the round leaves "
                f"{'it' if len(un) == 1 else 'these'} as {'it is' if len(un) == 1 else 'they are'})</summary>", ""]
        out += [f"- {code(u['ga'])} at {esc(u['mc'])}" + (f" (`{u['coord']}`)" if SAFE_COORD.match(str(u.get("coord") or "")) else "")
                + f": {esc(u['why'])}" for u in un]
        out += ["", "</details>"]
    return out + (([""] + off_lines(off, code)) if off else [])


ARTEFACT = re.compile(r"^modrinth:[a-z0-9_-]+(?:@[a-z0-9_-]+)?(?: [A-Za-z0-9._+-]+)?$")   # rung-off.py's, in a code span


def off_lines(off, code):
    """The mods version branches leave off and are still waiting (tools/rung-off.py check): one line each, no box."""
    code_ = code
    code = lambda x: f"`{x}`" if ARTEFACT.match(str(x or "")) else code_(x)
    out = ["**Off until upstream builds** (`.port/<v>/mods-off.txt`; re-checked every week, turned back on by the round "
           "once every artefact has a build):", ""]
    for o in off:
        what = {"waiting": "waiting for a build of " + ", ".join(code(x) for x in o.get("missing") or []),
                "manual": "off by a person's decision (deleting its line turns it back on)",
                "unknown": f"could not check: {esc(o.get('error'))}",
                "unreadable": f"a line of its mods-off.txt cannot be read: {esc(o.get('error'))}"}.get(o.get("status"), "?")
        out.append(f"- {code(o.get('mod'))} at {esc(o.get('mc'))}: {what}" + (f" ({esc(o['reason'])})" if o.get("reason") else ""))
    return out


def shared_lines(repo, sh, carried):
    """The plan's "Adopt MMVU's shared code" lines of one version-branch fork (tools/weekly-plan.py, from
    fork-branches.py sync-shared --check): what the round's sync step takes by itself, a box per hand-written copy of
    what MMVU's shared library ships -- NOT ticked by default (it changes the fork's code); a carried tick wins -- and
    the code the fork marks ahead of MMVU (the closing comment's Lessons block lists it to harvest)."""
    if sh.get("error"):
        return [f"The shared-library check could not run ({esc(sh['error'])}): the round checks again at its start."]
    vs = sh.get("versions") or {}
    sync = [v for v, x in vs.items() if x.get("changes")]
    rec = [(v, p) for v, x in vs.items() for p in x.get("reconcile", [])]
    out = [(f"The round runs `fork-branches.py sync-shared` first, each as its own commit before the version's gates: "
            f"{len(sync)} version(s) take MMVU's newer shared tables or helpers ({', '.join(sync)})." if sync else
            "Every version is on MMVU's current shared tables and helpers: no sync this round.")]
    if rec:
        out += ["", "Edited by hand while MMVU's copy moved (the round never overwrites them; an agent reconciles each):", ""]
        out += [f"- {esc(p)} at {v}" for v, p in rec]
    ad = sh.get("adopt") or []
    if ad:
        out += ["", "The fork carries its own copy of what MMVU's shared library now ships. Not ticked by default (it "
                "changes the fork's code); ticked, the round replaces the copy with MMVU's at that version and runs "
                "its gates:", ""]
        for a in ad:
            what = (f"the fork's own copy of MMVU's shared helper `{esc(a.get('helper'))}` (library {esc(a.get('library'))}"
                    + (", byte-identical" if a.get("same") else "")
                    + (", byte-identical apart from its marker lines: MMVU has harvested it" if a.get("marked_same") else "")
                    + ")" if a.get("kind") == "helper" else
                    f"the row `{esc(a.get('row'))}` duplicates MMVU's shared table")
            out.append(f"- [{'x' if carried.get(a['id'], False) else ' '}] {esc(a['path'])} at {a['version']}: {what}"
                       + (" -- marked ahead of MMVU: harvest it first" if a.get("ahead") else "")
                       + f" <!-- adopt:{repo}:{a['id']} candidate -->")
    ah = sh.get("ahead") or []
    if ah:
        out += ["", "Marked ahead of MMVU (`MV-AHEAD-OF-TEMPLATE`): the closing comment's Lessons block lists these to "
                "harvest:", ""]
        out += [f"- {esc(a['path'])} at {a['version']}: {esc(a.get('text', ''))[:200]}" for a in ah]
    return out


def head_merge_lines(hm):
    """The Decisions section's words for the previewed head merge (weekly-plan.py cascade, a fork with new upstream
    commits only): the preview's caveat, the head merge's own conflicts, or that it could not run."""
    if hm.get("error"):
        return [f"Could not preview the authors' new commits in the cascade ({esc(hm['error'])[:300]}): the plan is the "
                "head's as it is, and the round's head merge may raise decisions it does not show."]
    out = []
    if hm.get("merged"):
        out.append("Previewed: the round makes its own head merge and ports it, so a decision's id can change; an answer "
                   "whose id the round does not find is asked again there.")
    cf = hm.get("conflicts") or []
    if cf:
        out += ["", f"- **Head merge needs an agent: {len(cf)} file(s)** conflict when the authors' commits merge into "
                "the head (the round's authors step ports them; the preview carried the authors' side of each conflicting "
                "hunk): " + ", ".join(f"`{esc(x)}`" for x in cf[:SHOWN_COMMITS])
                + (f" and {len(cf) - SHOWN_COMMITS} more" if len(cf) > SHOWN_COMMITS else "") + "."]
    return out


def sv_merge_lines(f):
    """A single-version fork's Decisions words for the fetch step's trial merge of the authors' new commits into the head
    (weekly-plan.py fetch: merge_conflicts, authors_merged, merge_error): the conflicting files, no conflict, or that it
    could not run."""
    cf = f.get("merge_conflicts") or []
    if cf:
        return ["", f"- **Head merge needs an agent: {len(cf)} file(s)** conflict when the authors' commits merge into the "
                "head (a trial merge; the round's authors step ports them): " + ", ".join(f"`{esc(x)}`" for x in cf[:SHOWN_COMMITS])
                + (f" and {len(cf) - SHOWN_COMMITS} more" if len(cf) > SHOWN_COMMITS else "") + "."]
    if f.get("authors_merged"):
        return ["", "The authors' new commits merge into the head with no conflict (a trial merge)."]
    return ["", f"Could not preview merging the authors' new commits into the head ("
            f"{esc(f.get('merge_error') or 'the trial merge did not run')[:300]}): the round's merge may conflict in files "
            "this plan does not show."]


def sus(r):
    """A plan row's marker for a suspected entry (weekly-plan.py's rows carry `suspected`; a ledger entry `confidence`);
    one still suspected for STALE_WEEKS weeks or more since its mark (a row's `suspected_weeks`) is said to need a
    decision."""
    if not (r.get("suspected") or r.get("confidence") == SUSPECTED):
        return ""
    n = r.get("suspected_weeks") or 0
    return f" (suspected, unresolved for {n} weeks -- needs a decision)" if n >= STALE_WEEKS else " (suspected)"


STALE_WEEKS = 2           # a suspected entry neither confirmed nor disproved this many weeks after its mark goes to the
                          # owner: the second weekly plan to show it


def suspected_since(repo, ref, rel=None, limit=400):
    """{id: unix time} of each entry suspected in the ledger at `ref`: the commit time of the oldest ledger commit from
    which it has been suspected without a break (the git history of the ledger file -- no key in the entry; the last
    `limit` commits of it are read, so an older mark counts from the oldest read). {} when git cannot say."""
    rel = rel or ledger_rel(None)
    r = subprocess.run(["git", "-C", str(repo), "log", "--format=%H %ct", "-n", str(limit), ref, "--", rel],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        return {}
    since = {}
    for ln in reversed(r.stdout.splitlines()):
        sha, _, ct = ln.partition(" ")
        show = subprocess.run(["git", "-C", str(repo), "show", f"{sha}:{rel}"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        try:
            issues = json.loads(show.stdout).get("issues", []) if show.returncode == 0 else []
        except (ValueError, AttributeError):
            continue
        now_ = {e.get("id") for e in issues if isinstance(e, dict) and e.get("confidence") == SUSPECTED}
        since = {i: since.get(i, int(ct)) for i in now_}
    return since


def suspected_weeks(since, now):
    """The weeks, begun, between `since` (unix time, its mark) and `now` (an ISO time, the plan's): 1 in its first week,
    then one more a week -- weeks since the mark, not plan issues counted (a week no plan opened still counts)."""
    t = datetime.datetime.fromisoformat(str(now).replace("Z", "+00:00")).timestamp()
    return max(1, math.ceil((t - since) / (7 * 86400)))


STANDING_ANSWERS = {
    "flaky_on_retry": "**Flaky on retry**: a gate that failed and passed on its one retry is green, recorded as flaky; "
                      "flaky again in the same round, it is ledgered as a known issue and still does not block.",
    "records_only_authorship": "**Records-only authorship**: a block only about which step wrote a records-only change "
                               "(the ledger, the README Ports block, gate records, a generated Port CI workflow) is kept "
                               "when the content is correct, and the step retried with `--allow`.",
    "s2_at_version": "**S2 at the version being worked**: the fix job runs, then the re-check, instead of a stop; the "
                     "round stops only when the fixer cannot fix it, and says why.",
    "tooling_gap": "**Tooling gap**: a gate the round's own tooling cannot run counts as passed when the same gate passed "
                   "at a lower version this round, the version's own gates are green and nothing the gate tests ships "
                   "this round; recorded as a tooling gap.",
}


def settings_lines(f):
    """The plan's lines for a fork's own settings in .github/weekly-plan.json (#356): where its gates run (`gates`)
    and the standing answers the round takes itself (`standing_answers`). [] when the owner set neither: MMVU's default
    (the round asks) stands, and the plan says nothing new."""
    sa = f.get("standing_answers") if isinstance(f.get("standing_answers"), dict) else {}
    on = [k for k in STANDING_ANSWERS if sa.get(k) is True]
    gates = f.get("gates")
    if not on and gates in (None, "local"):
        return []
    out = []
    if gates == "ci":
        out.append("- **Gates**: Gate A runs on the round's machine; Gate B's and Gate C's gate of record is the "
                   "version's PR CI (`gates: ci`).")
    if on:
        out.append("- **Standing answers** the round takes itself, each listed with its evidence in the closing comment "
                   "(set in `standing_answers`; remove one to have the round ask again):")
        out += [f"  - {STANDING_ANSWERS[k]}" for k in on]
    return out


def render_plan(inp):
    """PLAN-INPUT (tools/weekly-plan.py) -> {"title", "body", "decision_needed"}."""
    forks = inp["forks"]
    multi = len(forks) > 1
    prev = inp.get("previous") or {}
    pf = prev.get("frozen") or {}
    pticks = {f["repo"]: f.get("ticks", {}) for f in pf.get("forks", [])}
    pauth = {f["repo"]: f.get("take_authors") for f in pf.get("forks", [])}
    pdeps = {f["repo"]: f.get("dep_ticks") or {} for f in pf.get("forks", [])}
    padopt = {f["repo"]: f.get("adopt_ticks") or {} for f in pf.get("forks", [])}
    seen, clash = set(), set()
    for f in forks:
        ids = {r["id"] for r in f.get("selection", [])} | {r["id"] for r in f.get("candidates", [])}
        clash |= seen & ids
        seen |= ids
    owner = inp["owner"]
    dl = inp["deadline_text"]
    lines = [PLAN_MARK,
             f"**Deadline: the round starts {dl}. With no answer by then, the defaults below apply.**", "",
             f"{mention(owner)}: the plan for this week's keep-current round of {', '.join(f['repo'] for f in forks)}. "
             "Tick or untick a box to change what the round takes; answer an escalated decision with "
             "`/decide <id> <choice>` and override a grade with `/grade <ID> <S1-S4> [reason]`, each as a comment here. "
             "Only your replies and those of users with write access count. The round reads this issue once, at its "
             "start; after that nothing enters the run except a new S1.", ""]
    if prev.get("issue"):
        lines += [f"> **Last week's round did not run:** #{prev['issue']} was never closed by a round. Its ticks and "
                  f"replies are carried forward below, and #{prev['issue']} is closed as superseded.", ""]
    escalated, data_forks, stale = 0, [], 0
    for f in forks:
        repo = f["repo"]
        lines += [f"## {repo}" + (f" ({f['role']})" if f.get("role") else "") + f" -- head `{f['head']}`", ""]
        lp = inp.get("last_plan") or {}
        if repo in lp.get("ids", {}):       # nothing new (or no earlier plan): the body is exactly as before
            known = set(lp["ids"][repo])
            fresh = [e for e in f.get("ledger_entries", []) if e["id"] not in known]
            if fresh:
                lines += [f"### New in the ledger since the last plan (#{lp['issue']})", "",
                          "Added by the round (its findings, graded by the rubric) or by hand since then; each one open "
                          "is in the lists below.", ""]
                lines += [f"- `{e['id']}` **{e['severity']}** {md(e['title'])}{sus(e)} (lowest {e['lowest']}; "
                          + ", ".join(f"{v} {st}" for v, st in sorted(e.get("status", {}).items(), key=lambda x: mc_key(x[0])))
                          + ")" for e in fresh]
                lines.append("")
        lines += ["### The authors' new commits", ""]
        n = f.get("new_count", 0)
        un = f.get("untaken") or []          # a version-branch fork's head: the authors' code no version has taken
        take = pauth.get(repo) if pauth.get(repo) is not None else True
        if n or un:
            what = ("the authors' new commits" if not un else "the authors' code the head already has" if not n else
                    "the authors' new commits and the code the head already has")
            lines.append(f"- [{'x' if take else ' '}] Take {what} this round <!-- authors:{repo} default -->")
            vbs = f.get("version_bump") if n else None
            # an owned fork's release bump (weekly-plan.py install --release-bump): one dict, or a list in a
            # repository of several mods (one per mod's version file)
            for vb in ([vbs] if isinstance(vbs, dict) else vbs or []):
                where_ = f"`{vb['key']}` in `{vb['file']}`"
                lines.append("  " + (f"The release bump could not read {where_} ({md(vb['error'])}): the round reads it "
                                     "again before it takes anything." if vb.get("error") else
                                     f"`{vb['file']}` stays `{vb['upstream']}`: the take changes nothing of that mod."
                                     if vb.get("unchanged") else
                                     f"Taking it ships version `{vb['to']}`: the round first moves {where_} from "
                                     f"`{vb['upstream']}` to `{vb['to']}` on `{f['upstream_branch']}` (a PR, merged once CI "
                                     "is green), then takes that commit." if vb.get("to") else
                                     f"Taking it ships version `{vb['upstream']}`, which `{f['upstream_branch']}` already "
                                     f"names (the head has `{vb['head']}`): no bump."))
        if n:
            lines += ["", f"`{f['upstream']}` `{f['upstream_branch']}` at `{f['upstream_commit'][:12]}`: {n} new commit(s) "
                      f"the head does not have:", ""]
            lines += [f"- `{c['sha'][:12]}` {md(c['subject'])}" for c in f.get("new_commits", [])[:SHOWN_COMMITS]]
            if n > SHOWN_COMMITS:
                lines.append(f"- ... and {n - SHOWN_COMMITS} more")
        if un:
            if not n:
                lines += ["", f"No new commits from the authors upstream (`{f['upstream']}` `{f['upstream_branch']}` at "
                          f"`{(f.get('upstream_commit') or '?')[:12]}`), but the head `{f['head']}` is ahead of the version "
                          "branches with the authors' code below: merged into the head earlier, never cascaded."]
            lines += ["", f"{len(un)} commit(s) of the authors' that the head has and a version branch has not taken (in "
                      f"that version's `port_taken..{f['head']}`):", ""]
            lines += [_commit_line(c) for c in un[:SHOWN_COMMITS]]
            if len(un) > SHOWN_COMMITS:
                lines.append(f"- ... and {len(un) - SHOWN_COMMITS} more")
        if (n or un) and f.get("cascade") is not None:
            lines += ["", "Ticked, the round cascades the head into every version branch, taking the authors' code (the "
                      "decisions below apply). Unticked, no version takes it this week: the head is not cascaded, and each "
                      "selected known issue is fixed at its lowest open version and cascaded up from there."]
        if not n and not un:
            lines.append(f"No new commits from the authors: the head has `{f['upstream']}` `{f['upstream_branch']}` "
                         f"at `{(f.get('upstream_commit') or '?')[:12]}`.")
        if f.get("vendored"):          # #325: information only, nothing to tick
            lines += ["", "### Vendored component moved (information)", "",
                      "The upstream a vendored component is copied from has moved at these versions; the round re-vendors "
                      "it there (the fork's post_merge command) at that version's merge-up, before its gates:", ""]
            lines += [f"- `neoforge-{x['version']}`: {md(x['why'])}" for x in f["vendored"]]
        lines += ["", "### Known issues", ""]
        ticks = pticks.get(repo, {})
        sel, cand = f.get("selection", []), f.get("candidates", [])
        for r in sel:
            on = ticks.get(r["id"], True)
            lines.append(f"- [{'x' if on else ' '}] **{r['severity']}** `{_q(repo, r['id'], multi, clash)}` "
                         f"{md(r.get('title', ''))}{sus(r)} -- {_where(r)}; {r['why']} <!-- ki:{repo}:{r['id']} default -->")
        for r in cand:
            on = ticks.get(r["id"], False)
            lines.append(f"- [{'x' if on else ' '}] **{r['severity']}** `{_q(repo, r['id'], multi, clash)}` "
                         f"{md(r.get('title', ''))}{sus(r)} -- {_where(r)}; not in the default selection "
                         f"<!-- ki:{repo}:{r['id']} candidate -->")
        if not sel and not cand:
            lines.append(f"No open known issues in the ledger (`.port/{LEDGER_NAME}` on `{f['head']}`).")
        old = [r for r in sel + cand if (r.get("suspected_weeks") or 0) >= STALE_WEEKS]
        if old:              # never left to sit: the owner decides (nothing here changes what the round selects)
            stale += len(old)
            lines += ["", f"**{len(old)} suspected entr{'y' if len(old) == 1 else 'ies'} neither confirmed nor disproved "
                      f"{STALE_WEEKS} or more weeks after its mark:** " + ", ".join(f"`{_q(repo, r['id'], multi, clash)}`" for r in old)
                      + ". Tick one for this round to verify it (reproduce it, or disprove an S3/S4), `/grade` it, or "
                      "close it by hand (`known-issues.py confirm` / `disprove` / `status --set <v>=wontfix:<reason>`); "
                      "left as it is, it is listed again next week."]
        du = f.get("dep_updates")
        if du is not None:
            lines += ["", "### Dependency updates", ""] + dep_lines(repo, du, pdeps.get(repo, {}))
        sh = f.get("shared")
        if sh is not None:           # a version-branch fork only (weekly-plan.py cascade): a single-version plan stays as it was
            lines += ["", "### Adopt MMVU's shared code", ""] + shared_lines(repo, sh, padopt.get(repo, {}))
        settings = settings_lines(f)
        if settings:                 # only a fork whose owner set them: every other plan stays as it was
            lines += ["", "### How the round decides for this fork", ""] + settings
        lines += ["", "### Decisions", ""]
        c = f.get("cascade")
        decs = []
        if c is None:
            lines.append("A single-version fork (no version branches): there is no cascade to plan.")
            lines += sv_merge_lines(f) if n else []
        else:
            plan = c.get("plan") or {}
            ds = plan.get("decisions", [])
            esc = [d for d in ds if d.get("escalate")]
            escalated += len(esc)
            hm = c.get("head_merge")
            lines.append(f"The cascade plan (`fork-branches.py cascade {c['range']} --plan"
                         + (f" --head-merge {str(hm.get('commit') or hm.get('ref') or '')[:12]}`, the authors' new "
                            "commits merged into the head on a throwaway ref first, as the round will; git"
                            if hm and hm.get("merged") else "`, git")
                         + f" and the rename rows only): {len(plan.get('mechanical', []))} file(s) merged mechanically, "
                         f"{len(ds)} decision(s), {len(esc)} escalated to you.")
            if (n or un) and ds:
                lines.append("They are the head cascade's, which carries the authors' code: they apply only with the box "
                             "above ticked; unticked, the round runs no head cascade and none of them applies.")
            lines += head_merge_lines(hm) if hm else []
            for d in esc:
                lines += ["", f"- **`{d['id']}`** `{d['file']}` at {', '.join(d['versions'])}: {md(d.get('reasoning', ''))} "
                          f"Options: {', '.join('`' + x + '`' for x in CHOICES)}, `deferred:<dependency>` (ours kept "
                          f"while that version drops it). Recommended: `{d['choice']}` (the "
                          f"default with no answer). Answer: `/decide {d['id']} <choice>`."]
            rest = [d for d in ds if not d.get("escalate")]
            if rest:
                lines += ["", "Decided by the defaults (no answer needed; `/decide <id> <choice>` overrides one):", ""]
                lines += [f"- `{d['id']}` `{d['file']}` at {', '.join(d['versions'])} -> `{d['choice']}`" for d in rest]
            decs = [{"id": d["id"], "file": d["file"], "versions": d["versions"], "recommended": d["choice"],
                     "escalate": bool(d.get("escalate"))} for d in ds]
        lines.append("")
        data_forks.append({"repo": repo, "head": f["head"], "role": f.get("role", ""), "new_count": n,
                           "upstream": f["upstream"], "upstream_branch": f["upstream_branch"],
                           "upstream_commit": f.get("upstream_commit"), "head_commit": f.get("head_commit"),
                           "defaults": [r["id"] for r in sel], "candidates": [r["id"] for r in cand],
                           "ids": sorted(set(f.get("ledger_ids", [])) | {r["id"] for r in sel + cand}, key=natural),
                           "cascade": None if c is None else {"range": c["range"], "decisions": decs,
                                                              **({"head_merge_conflicts": len(c["head_merge"].get("conflicts") or [])}
                                                                 if c.get("head_merge") else {})}})
        if c is None and n:          # a single-version fork: its trial merge's conflicts, like a head's cascade.head_merge_conflicts
            data_forks[-1]["head_merge_conflicts"] = len(f.get("merge_conflicts") or [])
        if du is not None:           # every kind of fork: the dependency updates the step found
            data_forks[-1]["dep_updates"] = [{k: r.get(k) for k in ("id", "mc", "ga", "from", "to", "default", "why", "neo", "rung")
                                              if k != "rung" or r.get("rung")}
                                             for r in du.get("rows", [])]
        if sh is not None:
            data_forks[-1]["adopt"] = [{k: a.get(k) for k in ("id", "version", "kind", "path")} for a in sh.get("adopt") or []]
        if c is not None:            # a version-branch fork only: a single-version fork's data block stays as it was
            data_forks[-1].update({"untaken_count": len(un), "base_version": f.get("base_version"),
                                   "fix_at": {r["id"]: r.get("lowest_open") or r["lowest"] for r in sel + cand}})
    lines += ["## Grade overrides", "",
              "Each issue above shows its grade (S1 crash, kick, data loss, hang, security or build; S2 a core feature "
              "broken in normal play with no workaround; S3 cosmetic, uncommon or with a workaround; S4 invisible or an "
              "unusual setup). Reply `/grade <ID> <S1-S4> [reason]` to override one; the round records it as your "
              "override (`known-issues.py grade --override`)"
              + (", and an ID two forks share is written `<owner/repo>:<ID>`." if clash else "."), ""]
    carried = {"decide": [d for d in pf.get("decisions", []) if d.get("by") not in (None, "default")],
               "grade": list(pf.get("grades", []))}
    if prev.get("issue") and (carried["decide"] or carried["grade"]):
        lines += [f"Carried from #{prev['issue']} (still applied unless you reply again):", ""]
        lines += [f"- `/decide {d['id']} {d['choice']}` by @{d['by']}" for d in carried["decide"]]
        lines += [f"- `/grade {g['fork']}:{g['id']} {g['severity']}` by @{g['by']}" for g in carried["grade"]]
        lines.append("")
    lines += ["## After the round: promote what you played", "",
              "The round cuts pre-releases and never promotes one. Once you have played them, comment `/promote` here "
              "(every pre-release the round cut) or `/promote <version> ...`, e.g. `/promote 1.21.1 26.3` (those "
              f"Minecraft versions only). Only {mention(owner)} may; a workflow (`weekly-plan-promote.yml`, no model) "
              "then dispatches Port CI's promote for the newest pre-release of each version, recording you as the one "
              "who played it, and replies here with each run.", ""]
    data = {"schema": 1, "repo": inp["repo"], "week": inp["week"], "deadline": inp["deadline"], "owner": owner,
            "forks": data_forks, "carried": carried if prev.get("issue") else {"decide": [], "grade": []},
            "carried_from": prev.get("issue"), "migrator": inp.get("migrator", {})}
    lines += [data_block(data), ""]
    need = escalated > 0 or stale > 0
    title = (("[decision needed] " if need else "") + f"Weekly plan {inp['week']}: keep-current round "
             f"{inp['deadline'][:10]} ({', '.join(f['repo'] for f in forks)})")
    return {"title": title, "body": "\n".join(lines), "decision_needed": need, "week": inp["week"]}


def read_plan(issue, comments, allowed, now=None):
    """The plan issue's answers, frozen: checkboxes (the issue body, editable only by the bot and write-access users),
    then every `/decide` and `/grade` reply from an allowed user, oldest first (a later one wins). -> dict."""
    body = issue.get("body") or ""
    data = plan_data(body)
    forks = {f["repo"]: f for f in data["forks"]}
    ticks = {r: {} for r in forks}
    dticks = {r: {} for r in forks}
    aticks = {r: {} for r in forks}
    authors = {}
    for m in CHECKBOX_RE.finditer(body):
        on, kind, key = m.group(1) != " ", m.group(2), m.group(3)
        if kind == "authors":
            if key in forks:
                authors[key] = on
            continue
        if kind in ("dep", "adopt"):
            repo, _, i = key.rpartition(":")
            if repo in dticks:
                (dticks if kind == "dep" else aticks)[repo][i] = on
            continue
        repo, _, i = key.rpartition(":")
        if repo in ticks:
            ticks[repo][i] = on
    decisions = {}
    for r, f in forks.items():
        for d in (f.get("cascade") or {}).get("decisions", []):
            decisions[(r, d["id"])] = {"choice": d["recommended"], "by": "default", "reason": ""}
    grades, ignored = {}, []

    def target(ref, pool):
        repo, sep, i = ref.rpartition(":")
        if sep:
            return [(repo, i)] if (repo, i) in pool else []
        return [k for k in pool if k[1] == ref]
    dec_pool = set(decisions)
    id_pool = {(r, i) for r, f in forks.items() for i in f.get("ids", []) + f["defaults"] + f["candidates"]}
    for d in data.get("carried", {}).get("decide", []):
        if (d.get("fork"), d.get("id")) in dec_pool:
            decisions[(d["fork"], d["id"])] = {"choice": d["choice"], "by": d["by"], "reason": d.get("reason", ""),
                                               "carried_from": data.get("carried_from")}
    for g in data.get("carried", {}).get("grade", []):
        if (g.get("fork"), g.get("id")) in id_pool:
            grades[(g["fork"], g["id"])] = dict(g, carried_from=data.get("carried_from"))
    for c in sorted(comments, key=lambda c: (c.get("created_at") or "", c.get("id") or 0)):
        who = ((c.get("user") or {}).get("login") or "")
        if who == BOT:
            continue
        for ln in (c.get("body") or "").splitlines():
            ln = ln.strip()
            m, kind = DECIDE_RE.match(ln), "decide"
            if not m:
                m, kind = GRADE_RE.match(ln), "grade"
            if not m:
                continue
            if not allowed(who):
                ignored.append({"by": who, "line": ln, "why": "not the owner and no write access"})
                continue
            ref, val, rest = m.group(1), m.group(2), m.group(3).strip()
            hit = target(ref, dec_pool if kind == "decide" else id_pool)
            if len(hit) != 1:
                ignored.append({"by": who, "line": ln, "why": ("ambiguous: two forks have it, write <owner/repo>:<id>"
                                                               if hit else f"no such {'decision' if kind == 'decide' else 'issue'} in this plan")})
                continue
            if kind == "decide":
                if not valid_choice(val):
                    ignored.append({"by": who, "line": ln, "why": f"choice {val!r} is not one of {', '.join(CHOICES)} "
                                                                  "or deferred:<dependency>"})
                    continue
                decisions[hit[0]] = {"choice": val, "by": who, "reason": rest}
            else:
                if val.upper() not in SEVERITIES:
                    ignored.append({"by": who, "line": ln, "why": f"{val!r} is not S1-S4"})
                    continue
                grades[hit[0]] = {"fork": hit[0][0], "id": hit[0][1], "severity": val.upper(), "by": who,
                                  "reason": rest or f"owner override in plan issue #{issue.get('number')}"}
    out_forks, said_by = [], {}
    for r, f in forks.items():
        t = ticks[r]
        sel = [i for i in f["defaults"] + f["candidates"] if t.get(i, i in f["defaults"])]
        casc = f.get("cascade")
        has = bool(f.get("new_count")) or bool(f.get("untaken_count"))
        take = has and authors.get(r, True)
        # who decided: the plan pre-ticks the box, so an unticked box is the owner's (or a writer's) decision
        take_by = ("nothing to take (no new or untaken authors' commits)" if not has else
                   "default (the box was found ticked, as the plan pre-ticks it)" if authors.get(r) is True else
                   "owner (the box was unticked)" if r in authors else "default (no box found in the issue)")
        said_by[r] = take_by
        out_forks.append({
            "repo": r, "head": f["head"], "role": f.get("role", ""), "upstream": f.get("upstream"),
            "upstream_branch": f.get("upstream_branch"), "upstream_commit": f.get("upstream_commit"),
            "take_authors": take,
            "selected": sel, "ticks": {i: i in sel for i in f["defaults"] + f["candidates"]},
            "added": [i for i in sel if i not in f["defaults"]],
            "removed": [i for i in f["defaults"] if i not in sel],
            "cascade": None if casc is None else {
                "range": casc["range"],
                "decisions": [{"id": d["id"], "file": d["file"], "versions": d["versions"], "recommended": d["recommended"],
                               "choice": decisions[(r, d["id"])]["choice"], "by": decisions[(r, d["id"])]["by"],
                               "reason": decisions[(r, d["id"])]["reason"]} for d in casc["decisions"]]}})
        if casc is not None:
            # the head cascade carries the head's untaken authors' code: it runs only when the plan takes it (or there
            # is none of it); without it the plan's decisions -- all about that cascade -- do not apply
            head_cascade = take or not has
            o = out_forks[-1]
            o["take_authors_by"] = take_by       # a version-branch fork's only: a single-version fork's input stays as it was
            o["head_cascade"] = head_cascade
            if not head_cascade:
                o["cascade"] = {"range": casc["range"], "decisions": [],
                                "not_applied": [d["id"] for d in casc["decisions"]],
                                "why": "the authors' code is not taken this round: no head cascade, so no decision of it applies"}
            o["fixes"] = fix_plan(f, sel, head_cascade)
        if f.get("dep_updates") is not None:
            # the dependency updates the owner left ticked: the round bumps each once, at setup; nothing else moves a pin
            o = out_forks[-1]
            on = {d["id"]: dticks[r].get(d["id"], bool(d.get("default"))) for d in f["dep_updates"]}
            import shlex
            safe = lambda d: all(SAFE_COORD.match(str(d.get(k) or "")) for k in ("mc", "ga", "to"))
            # the NeoForge the bump's build needs (weekly-plan's requirement check): moved by the same command
            neo_to = lambda d: (lambda v: v if v and SAFE_COORD.match(str(v)) else None)((d.get("neo") or {}).get("to"))
            o["dep_bumps"] = [{"id": d["id"], "mc": d["mc"], "ga": d["ga"], "from": d["from"], "to": d["to"],
                               "command": f"python3 mmvu/tools/rung-off.py on --repo "
                                          f"{shlex.quote('<checkout of neoforge-' + d['mc'] + '>')} --target "
                                          f"{shlex.quote(d['mc'])} --mod {shlex.quote(d['ga'][len('mods-off:'):])}"
                               if d.get("rung") and d["ga"].startswith("mods-off:") else
                                          f"python3 mmvu/tools/layer-deps.py resolve --repo "
                                          f"{shlex.quote('<checkout of neoforge-' + d['mc'] + '>')} --target "
                                          f"{shlex.quote(d['mc'])} --bump {shlex.quote(d['ga'] + '=' + d['to'])}"
                                          + (f" --neoforge {shlex.quote(neo_to(d))}" if neo_to(d) else "")}
                              for d in f["dep_updates"] if on[d["id"]] and safe(d)]
            o["dep_kept"] = [d["id"] for d in f["dep_updates"] if not on[d["id"]]]
            o["dep_ticks"] = {f"{d['mc']} {d['ga']} {d['to']}": on[d["id"]] for d in f["dep_updates"]}
        if f.get("adopt") is not None:
            # the hand-written copies of MMVU's shared code the owner ticked to adopt (none by default: a behaviour change)
            o = out_forks[-1]
            on = {a["id"]: aticks[r].get(a["id"], False) for a in f["adopt"]}
            o["adopt"] = [a["id"] for a in f["adopt"] if on[a["id"]]]
            o["adopt_ticks"] = on
    read_plan.take_by = said_by           # read-plan says it for every fork (stderr), the JSON keeps its form
    return {"schema": 1, "issue": issue.get("number"), "repo": data["repo"], "week": data["week"],
            "deadline": data["deadline"], "owner": data["owner"], "frozen_at": now, "forks": out_forks,
            "decisions": [dict({"fork": r, "id": i}, **v) for (r, i), v in sorted(decisions.items())],
            "grades": [grades[k] for k in sorted(grades)], "ignored": ignored, "carried_from": data.get("carried_from")}


GH_TIMEOUT_ENV = "MMVU_GH_TIMEOUT"       # seconds one GitHub call may take (gh or REST); default 60


def gh_timeout():
    try:
        return max(1.0, float(os.environ.get(GH_TIMEOUT_ENV) or 60))
    except ValueError:
        return 60.0


def gh_rest(path, method="GET", data=None, tok=None):
    """One REST call to api.github.com (urllib, a timeout on every socket operation); tok None: anonymous (a public
    repository's issues and releases read without one). -> parsed JSON."""
    import urllib.request
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "mmvu-weekly-plan", "Content-Type": "application/json"}
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    # callers write the path with or without its leading slash (gh api takes both): "repos/o/r" must not become the
    # host api.github.comrepos
    req = urllib.request.Request("https://api.github.com/" + path.lstrip("/"), method=method,
                                 data=None if data is None else json.dumps(data).encode("utf-8"), headers=headers)
    with urllib.request.urlopen(req, timeout=min(30.0, gh_timeout())) as r:
        text = r.read().decode("utf-8")
    return json.loads(text) if text.strip() else {}


def gh_source():
    """Which way gh_api reaches GitHub, said once by the commands that read it."""
    if os.environ.get("GITHUB_TOKEN"):
        return "GITHUB_TOKEN over REST (gh is not used, so a broken gh login does not matter)"
    if os.environ.get("GH_TOKEN"):
        return "GH_TOKEN over REST (gh is not used)"
    return "the gh command line (no GITHUB_TOKEN or GH_TOKEN set), anonymous REST if gh fails or times out"


def gh_api(path, method="GET", data=None):
    """GitHub's REST API: GITHUB_TOKEN (else GH_TOKEN) over REST when set; else the `gh` command line. Every call is
    bounded (MMVU_GH_TIMEOUT, default 60 s; `gh` hung where its GraphQL endpoint was blocked), and a read whose way
    failed falls back -- a token's REST call to `gh`, `gh` to anonymous REST -- before it fails. -> parsed JSON."""
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    errs = []
    if tok:
        try:
            return gh_rest(path, method, data, tok)
        except Exception as e:          # noqa: BLE001 -- a bad token or a blocked call: try the next way for a read
            if method != "GET":
                raise
            errs.append(f"REST with the token: {e}")
    cmd = ["gh", "api", "-X", method, path] + (["--input", "-"] if data is not None else [])
    try:
        r = subprocess.run(cmd, input=None if data is None else json.dumps(data), capture_output=True, text=True,
                           encoding="utf-8", timeout=gh_timeout())
        if r.returncode == 0:
            return json.loads(r.stdout) if r.stdout.strip() else {}
        errs.append(f"gh: {(r.stderr or r.stdout).strip()[-300:]}")
    except subprocess.TimeoutExpired:
        errs.append(f"gh: no answer in {gh_timeout():.0f} s ({GH_TIMEOUT_ENV})"
                    + ("" if method == "GET" else f" -- this {method} may have been posted: check before re-running it"))
    except OSError as e:
        errs.append(f"gh: {e}")
    if method == "GET":
        try:
            return gh_rest(path, method, None, None)
        except Exception as e:          # noqa: BLE001
            errs.append(f"anonymous REST: {e}")
    raise Invalid(f"gh api {path}: " + "; ".join(errs) + " (set GITHUB_TOKEN or log in with gh)")


def gh_pages(path, api=gh_api):
    out, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        got = api(f"{path}{sep}per_page=100&page={page}")
        out += got
        if len(got) < 100:
            return out
        page += 1


def open_plan_issues(slug, api=gh_api):
    """Open plan issues of the repository, newest first."""
    rows = gh_pages(f"/repos/{slug}/issues?state=open&creator=github-actions%5Bbot%5D", api)
    return sorted((i for i in rows if "pull_request" not in i and PLAN_MARK in (i.get("body") or "")),
                  key=lambda i: -i["number"])


def last_plan(slug, api=gh_api):
    """The newest plan issue of the repository, open or closed, as {"issue", "ids": {repo: [ledger IDs it listed]}}; None
    when there is none or it carries no data block. render-plan's "New in the ledger since the last plan" reads it."""
    rows = gh_pages(f"/repos/{slug}/issues?state=all&creator=github-actions%5Bbot%5D", api)
    for i in sorted((i for i in rows if "pull_request" not in i and PLAN_MARK in (i.get("body") or "")),
                    key=lambda i: -i["number"]):
        try:
            data = plan_data(i.get("body"))
        except Invalid:
            continue
        return {"issue": i["number"], "ids": {f["repo"]: f.get("ids") or [] for f in data.get("forks", [])}}
    return None


def owner_check(slug, owner, api=gh_api):
    """allowed(login): the resolved owner (or a member of the owner team), or a user with write access."""
    cache = {}

    def allowed(login):
        if not login:
            return False
        if login in cache:
            return cache[login]
        ok = login.lower() == (owner.get("login") or "").lower()
        if not ok and owner.get("team"):
            org, team = owner["team"].split("/", 1)
            try:
                ok = api(f"/orgs/{org}/teams/{team}/memberships/{login}").get("state") == "active"
            except Exception:
                ok = False
        if not ok:
            try:
                p = api(f"/repos/{slug}/collaborators/{login}/permission")
                ok = p.get("permission") in WRITE_PERMS or p.get("role_name") in WRITE_PERMS
            except Exception:
                ok = False
        cache[login] = ok
        return ok
    return allowed


def slug_of(repo):
    r = subprocess.run(["git", "-C", str(repo), "remote", "get-url", "origin"], capture_output=True, text=True,
                       encoding="utf-8")
    m = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", r.stdout.strip())
    return m.group(1) if m else None


# ---------------------------------------------------------------- the README Ports block

PORTS_BEGIN, PORTS_END = "<!-- ports:begin -->", "<!-- ports:end -->"


def newest_build(repo, v, releases=None):
    """(tag, kind) of version v's newest Port CI tag (`<mod>-<ver>-mc<v>[-rN]`): kind release / pre-release from the
    releases list when given (drafts skipped), else `tag`. (None, None) when there is none."""
    rx = re.compile(rf"-mc{re.escape(v)}(?:-r\d+)?$")
    if releases is not None:
        rs = sorted((r for r in releases if not r.get("draft") and rx.search(r.get("tag_name", ""))),
                    key=lambda r: r.get("published_at") or r.get("created_at") or "", reverse=True)
        return (rs[0]["tag_name"], "pre-release" if rs[0].get("prerelease") else "release") if rs else (None, None)
    r = subprocess.run(["git", "-C", str(repo), "tag", "--list", f"*-mc{v}*", "--sort=-creatordate"],
                       capture_output=True, text=True, encoding="utf-8")
    tags = [t for t in r.stdout.split() if rx.search(t)]
    return (tags[0], "tag") if tags else (None, None)


def ports_rows(repo, head, releases=None, done_fn=None, versions_fn=None):
    """[(mc, branch, tag, kind, done)] -- the head branch first, then each version branch in version order."""
    gp = subprocess.run(["git", "-C", str(repo), "show", f"{head}:gradle.properties"], capture_output=True, text=True,
                        encoding="utf-8", errors="replace").stdout
    m = re.search(r"(?m)^\s*minecraft_version\s*=\s*(\S+)", gp)
    head_mc = m.group(1) if m else head.rsplit("-", 1)[-1]
    rows = [(head_mc, head, *newest_build(repo, head_mc, releases), "head")]
    for v in sorted(versions_fn(repo) if versions_fn else [], key=mc_key):
        if v == head_mc:
            continue
        done = done_fn(v) if done_fn else None
        rows.append((v, f"neoforge-{v}", *newest_build(repo, v, releases),
                     "-" if done is None else ("done" if not done else "not done")))
    return rows


def ports_block(rows, slug, head, pinned=None):
    base = f"https://github.com/{slug}" if slug else ""
    link = lambda text, path: f"[{text}]({base}/{path})" if base else text
    out = [PORTS_BEGIN, "<!-- generated by tools/known-issues.py render-ports; do not edit inside these markers -->",
           "## Ports", "", "| Minecraft | Branch | Newest build | Done |", "|---|---|---|---|"]
    for mc, br, tag, kind, done in rows:
        build = link(f"`{tag}`", f"releases/tag/{tag}") + f" ({kind})" if tag else "none yet"
        out.append(f"| {mc} | {link(f'`{br}`', f'tree/{br}')} | {build} | {done} |")
    ki = [link("by Minecraft version", f"issues/{pinned}")] if pinned else []
    ki.append(link(f"`.port/{LEDGER_NAME}` on `{head}`", f"blob/{head}/.port/{LEDGER_NAME}"))
    out += ["", "Known issues: " + " · ".join(ki), PORTS_END]
    return "\n".join(out) + "\n"


def put_block(text, block):
    """README text with the Ports block replaced (or appended): every byte outside the markers kept."""
    i, j = text.find(PORTS_BEGIN), text.find(PORTS_END)
    if i >= 0 and j > i:
        end = j + len(PORTS_END)
        if text[end:end + 1] == "\n":
            end += 1
        return text[:i] + block + text[end:]
    if i >= 0 or j >= 0:
        raise Invalid("the README has only one of the ports markers: fix it by hand, then rerun")
    return text + ("" if not text or text.endswith("\n") else "\n") + ("\n" if text else "") + block


# ---------------------------------------------------------------- the command line

def today():
    import datetime
    return datetime.date.today().isoformat()


def yesno(s):
    if s in ("yes", "true"):
        return True
    if s in ("no", "false"):
        return False
    raise Invalid(f"--workaround {s!r}: yes or no")


def parse_states(items):
    out = {}
    for it in items or ():
        v, sep, s = it.partition("=")
        if not sep:
            raise Invalid(f"--set/--status {it!r}: MC=STATE")
        out[v.strip()] = s.strip()
    return out


def next_id(data):
    """The next id in the ledger's own numbering: its most used `<PREFIX>-<n>` prefix, zero-padded as its widest number
    is (`EXM-024` -> `EXM-025`); `KI-1` for an empty ledger, as before."""
    got = [(m.group(1), m.group(2)) for e in data["issues"] for m in [re.match(r"^([A-Za-z][A-Za-z0-9]*)-(\d+)$", e["id"])] if m]
    if not got:
        return "KI-1"
    count = collections.Counter(p for p, _n in got)
    prefix = max(count, key=lambda p: (count[p], p == "KI"))
    nums = [n for p, n in got if p == prefix]
    width = max(len(n) for n in nums) if any(n.startswith("0") for n in nums) else 0
    return f"{prefix}-{max(int(n) for n in nums) + 1:0{width}d}"


def fold(head, stray, where):
    """A stray ledger copy (a version branch's: the ledger lives on the head only, issue #135 section 3) folded into the
    head's: a row the head already has -- the same id with the same title, or the same title under another id -- is
    left as the head has it; any other row is added under the head's next id (never an existing head row's id: one id
    must name one defect on every branch, #359), its notes naming the copy and its old id. -> (head, [(old id, new id
    or None when already there)])."""
    head = {**head, "issues": list(head["issues"])}
    by_title = {e["title"].strip().lower(): e["id"] for e in head["issues"]}
    out = []
    for e in sorted(stray.get("issues", []), key=lambda x: natural(x["id"])):
        t = e["title"].strip().lower()
        if t in by_title:
            out.append((e["id"], None))
            continue
        new = dict(e, id=next_id(head))
        new["notes"] = (f"{e.get('notes', '')} " if e.get("notes") else "") + f"(folded from {where}'s ledger copy, as {e['id']})"
        head["issues"].append(new)
        by_title[t] = new["id"]
        out.append((e["id"], new["id"]))
    return validate(head), out


def version_branch_of(path):
    """The version branch a ledger path's checkout is (its tree holds .port/<minecraft_version>/branch.properties naming
    a port_branch other than its own branch=), else None: the ledger is never written there (issue #135 section 3)."""
    root = pathlib.Path(path).resolve().parent
    while root.name != ".port" and root != root.parent:
        root = root.parent
    root = root.parent
    gp = root / "gradle.properties"
    m = re.search(r"(?m)^\s*minecraft_version\s*=\s*(\S+)", gp.read_text(encoding="utf-8")) if gp.is_file() else None
    bp = root / ".port" / m.group(1) / "branch.properties" if m else None
    if not (bp and bp.is_file()):
        return None
    props = dict(ln.split("=", 1) for ln in bp.read_text(encoding="utf-8").splitlines() if "=" in ln)
    own, port = props.get("branch", f"neoforge-{m.group(1)}").strip(), (props.get("port_branch") or "").strip()
    return own if port and own != port else None


def similar_titles(a, b):
    """0..1: how alike two issue titles read (difflib's ratio over the lower-cased words)."""
    import difflib
    w = lambda t: " ".join(re.findall(r"[a-z0-9]+", t.lower()))
    return difflib.SequenceMatcher(None, w(a), w(b)).ratio()


def likely_duplicates(data, title, files):
    """Existing entries a new one probably repeats: one that names a file the new one names and has a similar title
    (similar_titles >= 0.5), or any whose title is nearly the same (>= 0.85). -> [(id, title, why)]."""
    out = []
    for e in data["issues"]:
        sim = similar_titles(title, e.get("title", ""))
        same = sorted(set(files or ()) & set(e.get("files") or ()))
        if same and sim >= 0.5:
            out.append((e["id"], e.get("title", ""), f"same file {same[0]}, similar title"))
        elif sim >= 0.85:
            out.append((e["id"], e.get("title", ""), "nearly the same title"))
    return out


def expand_states(items, have=()):
    """`--set` values, each `MC=STATE`, `MC,MC,...=STATE` or `FROM..TO=STATE` (FROM, TO and every version the entry
    already lists between them) -> {MC: STATE}."""
    out = {}
    for it in items or ():
        vs, sep, st = it.partition("=")
        if not sep:
            raise Invalid(f"--set/--status {it!r}: MC=STATE")
        for v in (x.strip() for x in vs.split(",")):
            lo, dots, hi = v.partition("..")
            if dots:
                for x in (lo, hi):
                    if not MC_RE.match(x):
                        raise Invalid(f"--set {it!r}: {x!r} is not a Minecraft version")
                if mc_key(lo) > mc_key(hi):
                    raise Invalid(f"--set {it!r}: the range runs backwards ({lo} is after {hi}): write {hi}..{lo}")
                span = {lo, hi} | {x for x in have if mc_key(lo) <= mc_key(x) <= mc_key(hi)}
                for x in span:
                    out[x] = st.strip()
            elif not MC_RE.match(v):
                raise Invalid(f"--set {it!r}: {v!r} is not a Minecraft version")
            else:
                out[v] = st.strip()
    return out


def regrade(e, a):
    for k in ("failure", "visibility", "reach"):
        if getattr(a, k, None):
            e["rubric"][k] = getattr(a, k)
    if getattr(a, "workaround", None):
        e["rubric"]["workaround"] = yesno(a.workaround)
    if getattr(a, "clear_override", False):
        e["override"] = None
    if getattr(a, "override", None):
        if not (a.reason or "").strip():
            raise Invalid("--override needs --reason (the override is recorded with why)")
        if e["rubric"]["failure"] in BLOCKING and sev_rank(a.override) > sev_rank("S2") \
                and not getattr(a, "owner", False):
            raise Invalid(f"--override {a.override}: a {e['rubric']['failure']} is S2 at the lowest without the owner "
                          f"-- one nothing reaches today is --reach latent (S2); a lower grade is the owner's call "
                          f"(`/grade {e['id']} {a.override}` on the plan issue, applied with --owner)")
        e["override"] = {"severity": a.override, "reason": a.reason.strip(), "by": a.by or "owner"}
    for k, allowed in (("failure", FAILURES), ("visibility", VISIBILITY), ("reach", REACH)):
        if e["rubric"][k] not in allowed:
            raise Invalid(f"--{k} {e['rubric'][k]!r} is not one of {', '.join(allowed)}")
    e["severity"] = effective(e)


def suspected(e):
    return e.get("confidence") == SUSPECTED


def is_git(repo):
    return repo is not None and subprocess.run(["git", "-C", str(repo), "rev-parse", "--git-dir"], capture_output=True,
                                               text=True, encoding="utf-8").returncode == 0


def verify_citation(repo, ev, refs=None):
    """Does at least one citation of the evidence exist in the fork's clone (its branches, origin's and the authors'
    remote's included)? A commit sha that resolves to a commit, a path:line whose file has that many lines at some ref,
    or a test name that some ref's tree holds (`refs`: only these, e.g. the head, the job's branch and the authors'
    branch -- the round's; default every branch and remote branch). It proves the citation exists, never the
    conclusion. -> what verified it, or None."""
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace")
    for sha in re.findall(SHA_RE, ev):
        if g("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0:
            return f"commit {sha}"
    refs = list(refs) if refs else ["HEAD"] + sorted(set(g("for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes").stdout.split())
                             - {r for r in g("for-each-ref", "--format=%(refname)", "refs/remotes").stdout.split()
                                if r.endswith("/HEAD")})
    for path, line in re.findall(PATH_LINE_RE, ev):
        for ref in refs:
            r = g("show", f"{ref}:{path}")
            if r.returncode == 0 and len(r.stdout.splitlines()) >= int(line) > 0:
                return f"{path}:{line} at {ref}"
    for name in sorted(set(re.findall(TEST_RE, ev))):
        word = re.split(r"[#.]", name)[0]
        for ref in refs:
            if g("grep", "-q", "-w", "-F", "-e", word, ref).returncode == 0:
                return f"test {word} at {ref}"
    return None


def disprove(e, version, kind, evidence, date, repo=None, refs=None):
    """SUSPECTED ENTRIES: close a suspected S3/S4 as not a defect at `version` (--set's list or range syntax), with
    concrete evidence -- with `repo` (a git clone of the fork), at least one citation of it must exist there
    (verify_citation). Changes `e` in place -> the versions closed; raises Invalid, `e` untouched, when refused."""
    if not suspected(e):
        raise Invalid(f"disprove {e['id']}: only a suspected entry may be disproved; {e['id']} is confirmed (fix it, or "
                      "the owner closes it: `status --set <v>=wontfix:<reason>`)")
    if sev_rank(effective(e)) < sev_rank("S3"):
        raise Invalid(f"disprove {e['id']}: it grades {effective(e)}; only an S3 or S4 is closed without the owner -- "
                      "an S1/S2 suspicion is the owner's call (RESULT: blocked naming what to ask)")
    if kind not in DISPROOF_KINDS:
        raise Invalid(f"disprove --kind {kind!r}: one of {', '.join(DISPROOF_KINDS)}")
    ev = " ".join((evidence or "").split())
    if not ev or not EVIDENCE_RE.search(ev):
        raise Invalid(f"disprove {e['id']}: --evidence {ev!r} cites nothing concrete: name a commit sha, a path:line "
                      "or a test name that shows it is not a defect")
    vs = sorted(expand_states([f"{version}=x"], e["status"]), key=mc_key)
    shut = [v for v in vs if e["status"].get(v) != "open"]
    if shut:
        raise Invalid(f"disprove {e['id']}: not open at {', '.join(shut)} (" + ", ".join(
            f"{v}={e['status'].get(v, 'not affected')}" for v in shut) + ")")
    again = [v for v in vs if any(v in x["versions"] for x in e.get("disproved", []))]
    if again:
        raise Invalid(f"disprove {e['id']}: already disproved once at {', '.join(again)} and open again -- reopened by the "
                      "owner, so it is not the round's to close (to reopen one for good: `status --set <v>=open` and "
                      f"`confirm {e['id']}`)")
    if repo is not None and not verify_citation(repo, ev, refs):
        raise Invalid(f"disprove {e['id']}: no citation of --evidence {ev!r} exists in {repo}: a commit sha that "
                      "resolves, a path:line with that many lines at a branch, or a test name in a branch's tree")
    for v in vs:
        e["status"][v] = f"wontfix:not a defect (disproved, {kind}): {ev}"
    e["disproved"] = e.get("disproved", []) + [{"kind": kind, "evidence": ev, "versions": vs, "date": date}]
    return vs


def build_parser():
    ap = argparse.ArgumentParser(prog="known-issues.py", description="The fork port's known-issues ledger (S1-S4).")
    ap.add_argument("--self-check", action="store_true")
    sub = ap.add_subparsers(dest="cmd")

    def common(p):
        p.add_argument("--ledger", help=f"the ledger file (default <repo>/.port/{LEDGER_NAME})")
        p.add_argument("--repo", help="the fork checkout (default .)")
        p.add_argument("--ref", help="read the ledger committed at this ref (the head branch); read-only")
        p.add_argument("--mod", help="a multi-mod repository's ledger for this mod (.port/<mod>/)")
        return p

    def rubric_args(p, required):
        p.add_argument("--failure", choices=FAILURES, required=required)
        p.add_argument("--visibility", choices=VISIBILITY, required=required)
        p.add_argument("--reach", choices=REACH, required=required)
        p.add_argument("--workaround", choices=WORKAROUND, required=required)
    p = common(sub.add_parser("add", help="record a new issue (graded from the rubric)"))
    p.add_argument("--id"); p.add_argument("--title", required=True)
    rubric_args(p, True)
    p.add_argument("--lowest", required=True, help="the lowest affected Minecraft version")
    p.add_argument("--status", action="append", metavar="MC=STATE", help="default: <lowest>=open")
    p.add_argument("--source", choices=SOURCES, default="review")
    p.add_argument("--notes", default="")
    p.add_argument("--file", action="append", dest="files", metavar="PATH")
    p.add_argument("--pattern", help="an extended regex (git grep -E) whose match in the files means the defect is there")
    p.add_argument("--platform", action="append", dest="platforms", choices=PLATFORMS,
                   help="only this platform's jar is affected (repeatable; default: every platform)")
    p.add_argument("--player", help="one line for players: the project page's words for it (page)")
    p.add_argument("--suspected", action="store_true",
                   help="added without a reproduction or a version comparison (a harvest's or a reader's suspicion): "
                        "a round verifies it first, and may close an S3/S4 one as not a defect (disprove). The fork's "
                        "own pinned tools must read the new key: on a fork whose weekly plan's migrator_sha or Port CI "
                        "kit predates suspected entries, a suspected entry breaks its plan issue and its publishing "
                        "until it is re-pinned (weekly-plan.py install --keep-existing, a kit release); the round checks "
                        "that before it writes one, this command does not. Needs --unverified and --verify-by")
    p.add_argument("--unverified", metavar="WHY", help="with --suspected (required): why it could not be verified (notes)")
    p.add_argument("--verify-by", metavar="WHAT", help="with --suspected (required): what would verify it (notes)")
    p = common(sub.add_parser("confirm", help="a suspected issue reproduced: remove the marker, the evidence in notes"))
    p.add_argument("id"); p.add_argument("--evidence", help="what reproduced it (appended to notes)")
    p = common(sub.add_parser("disprove", help="close a suspected S3/S4 as not a defect, with concrete evidence"))
    p.add_argument("id")
    p.add_argument("--version", required=True, metavar="MC[,MC...|FROM..TO]", help="the version(s) it is not a defect at")
    p.add_argument("--kind", required=True, choices=DISPROOF_KINDS)
    p.add_argument("--evidence", required=True, help="a commit sha, a path:line or a test name, and what it shows")
    p.add_argument("--check", action="store_true", help="say whether it would be accepted; write nothing (--ref too)")
    p.add_argument("--cite-ref", action="append", metavar="REF",
                   help="with --repo: look for a path:line or test name only at these refs (repeatable; default every "
                        "branch and remote branch)")
    p = common(sub.add_parser("grade", help="re-grade an issue; an owner override wins and is recorded"))
    p.add_argument("id")
    rubric_args(p, False)
    p.add_argument("--override", choices=SEVERITIES); p.add_argument("--reason"); p.add_argument("--by")
    p.add_argument("--owner", action="store_true",
                   help="the override is the owner's (a /grade on the plan issue): it may grade a crash, kick, data loss, "
                        "hang, security or build failure below S2")
    p.add_argument("--clear-override", action="store_true")
    p = common(sub.add_parser("status", help="set an issue's state at Minecraft versions"))
    p.add_argument("id"); p.add_argument("--set", action="append", default=[], metavar="MC[,MC...|FROM..TO]=STATE",
                                         help="one version, a comma list, or FROM..TO (both ends and every version the "
                                              "entry lists between them); repeatable")
    p.add_argument("--lowest")
    p.add_argument("--pattern", help="set the entry's pattern (an extended regex; `lowest` greps the files for it)")
    p = common(sub.add_parser("lowest", help="is the defect also below the version it is fixed at? (read-only, git only)"))
    p.add_argument("ids", nargs="*", metavar="ID", help="default: every issue still open")
    p.add_argument("--at", help="the version the fix is made at (default: the issue's lowest open version)")
    p.add_argument("--pattern", help="grep for this extended regex instead of the entry's pattern")
    p.add_argument("--json", action="store_true")
    p = common(sub.add_parser("list", help="the issues, filtered by version and severity"))
    p.add_argument("--version"); p.add_argument("--severity", help="comma-separated, e.g. S1,S2")
    p.add_argument("--min", choices=SEVERITIES, help="this severity or worse")
    p.add_argument("--open", action="store_true", help="only issues open (at --version, or anywhere)")
    p.add_argument("--platform", choices=PLATFORMS, help="only issues that affect this platform's jar")
    p.add_argument("--json", action="store_true")
    p = common(sub.add_parser("select", help="the issues a run takes (the default policy, then the owner's changes)"))
    p.add_argument("--budget", type=int, default=DEFAULT_BUDGET, help=f"S2s taken (default {DEFAULT_BUDGET})")
    p.add_argument("--touched", action="append", default=[], metavar="PATH", help="a file the run already changes")
    p.add_argument("--version", action="append", default=[], metavar="MC", help="the run's versions (default: all)")
    p.add_argument("--add", action="append", default=[], metavar="ID")
    p.add_argument("--remove", action="append", default=[], metavar="ID")
    p.add_argument("--json", action="store_true")
    common(sub.add_parser("render-issue", help="the pinned issue's markdown"))
    p = common(sub.add_parser("page", help="the project page's Known issues section (open S1-S2; S3/S4 behind a link)"))
    p.add_argument("--fork", required=True, help="owner/repo: its issue tracker is the details link")
    p.add_argument("--details-url", help="link the details here (default: the fork's Known issues issue, else its "
                                         "issue tracker)")
    p.add_argument("--min", choices=SEVERITIES, default="S2", help="the threshold (default S2: S3 and S4 omitted)")
    p = common(sub.add_parser("issue", help="create or update the fork's pinned Known issues issue from the ledger"))
    p.add_argument("--slug", required=True, help="owner/repo of the fork")
    p.add_argument("--dry-run", action="store_true")
    p = common(sub.add_parser("player", help="set an issue's one line for players (the project page's words)"))
    p.add_argument("id"); p.add_argument("text")
    p = common(sub.add_parser("release-notes", help="the open issues of one version at a tag"))
    p.add_argument("--version", required=True); p.add_argument("--tag", required=True)
    p.add_argument("--min", choices=SEVERITIES, default="S3", help="the threshold (default S3: S4 omitted)")
    p.add_argument("--platform", choices=PLATFORMS, help="the notes of this platform's upload (its issues only)")
    p = common(sub.add_parser("blocks-publish", help="exit 1 when an open S1 applies to this platform at this version"))
    p.add_argument("--version", required=True); p.add_argument("--platform", choices=PLATFORMS, required=True)
    p = common(sub.add_parser("reopens", help="may a finding at a done version reopen it? (S1 only)"))
    p.add_argument("--version", required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--severity", choices=SEVERITIES); g.add_argument("--id")
    p = sub.add_parser("render-plan", help="the weekly plan issue (title and body) from tools/weekly-plan.py's input")
    p.add_argument("--input", required=True); p.add_argument("--out", help="write {title, body} JSON here (default: print)")
    p = sub.add_parser("read-plan", help="the plan issue's ticks and owner replies, frozen as JSON (the round's input)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--issue", type=int); g.add_argument("--latest", action="store_true", help="the newest open plan issue")
    p.add_argument("--slug", help="owner/repo the issue is on (default: the origin of --repo)")
    p.add_argument("--repo", help="a clone of that repository (default .)")
    p.add_argument("--owner", help="the fork owner (default: the one the plan was addressed to)")
    p.add_argument("--from-json", help="read the issue, comments and permissions from this file (offline)")
    p.add_argument("--out"); p.add_argument("--decisions-dir", help="write each fork's cascade --apply-decisions file here")
    p.add_argument("--now", action="store_true", help="the owner asked the round to start now: freeze before the plan's "
                   "deadline on purpose (recorded in frozen.json as early_start); without it an early freeze warns")
    p.add_argument("--clock", help=argparse.SUPPRESS)        # the self-check's fixed "now" (ISO 8601)
    p = common(sub.add_parser("render-ports", help="the README's Ports block (one row per Minecraft version)"))
    p.add_argument("--head", help="the head branch (default: the checked-out branch)")
    p.add_argument("--slug", help="owner/repo for the links (default: the origin remote)")
    p.add_argument("--releases", help="the releases list as JSON (gh api repos/O/R/releases)")
    p.add_argument("--fetch-releases", action="store_true", help="read the releases from GitHub")
    p.add_argument("--pinned-issue", type=int, help="the pinned known-issues issue")
    p.add_argument("--readme", help="the README to update (with --write; default <repo>/README.md)")
    p.add_argument("--write", action="store_true", help="replace the marked block in the README (else print it)")
    p.add_argument("--no-done", action="store_true", help="skip the done checks (the Done column reads -)")
    return ap


def run(argv):
    out = print
    a = build_parser().parse_args(argv)
    if a.self_check:
        return self_check()
    why = _refuse_layer((getattr(a, "repo", None) or ".") if hasattr(a, "repo") else None, "known-issues")
    if why:
        print(why)
        return 2
    if not a.cmd:
        build_parser().print_help()
        return 2
    if a.cmd == "render-plan":
        try:
            inp = json.loads(pathlib.Path(a.input).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise Invalid(f"--input {a.input}: {e}")
        res = render_plan(inp)
        text = json.dumps(res, indent=1, ensure_ascii=False) + "\n"
        if a.out:
            pathlib.Path(a.out).write_text(text, encoding="utf-8")
            out(f"render-plan: {res['title']} -> {a.out}")
        else:
            out(text, end="")
        return 0
    if a.cmd == "read-plan":
        return cmd_read_plan(a, out)
    repo = pathlib.Path(a.repo or ".")
    path = pathlib.Path(a.ledger) if a.ledger else repo / ledger_rel(a.mod)
    if a.cmd == "render-ports":
        return cmd_render_ports(a, repo, out)
    writes = a.cmd in ("add", "grade", "status", "player", "confirm") or (a.cmd == "disprove" and not a.check)
    if writes and a.ref:
        raise Invalid(f"--ref is read-only: {a.cmd} writes the file on the head branch's checkout")
    data = read_ledger(path, repo, a.ref, a.mod)
    vs = (getattr(a, "version", None) if a.cmd != "disprove" else None) or []
    for v in [*([vs] if isinstance(vs, str) else vs), *([a.lowest] if getattr(a, "lowest", None) else [])]:
        if not MC_RE.match(v):
            raise Invalid(f"{v!r} is not a Minecraft version (--version, --lowest)")
    if a.cmd == "add":
        why_, how_ = (" ".join((x or "").split()) for x in (a.unverified, a.verify_by))
        if a.suspected and not (why_ and how_):
            raise Invalid("add --suspected needs --unverified WHY (why it could not be verified) and --verify-by WHAT "
                          "(what would verify it): a defect you can reproduce or compare is added confirmed")
        if (why_ or how_) and not a.suspected:
            raise Invalid("--unverified and --verify-by go with --suspected only")
        i = a.id or next_id(data)
        if any(e["id"] == i for e in data["issues"]):
            raise Invalid(f"issue {i} exists already")
        for d_id, d_title, why in likely_duplicates(data, a.title.strip(), a.files):
            print(f"known-issues: WARNING {i} may repeat {d_id} ({why}: {d_title!r}): if it is the same defect, drop "
                  f"{i} and add to {d_id} instead (known-issues.py status/grade)", file=sys.stderr)
        e = {"id": i, "title": a.title.strip(), "override": None, "lowest": a.lowest, "source": a.source,
             "rubric": {"failure": a.failure, "visibility": a.visibility, "reach": a.reach,
                        "workaround": yesno(a.workaround)},
             "status": parse_states(a.status) or {a.lowest: "open"}}
        if a.notes:
            e["notes"] = a.notes
        if a.suspected:         # the reason inside notes: no new key, so old ledgers and pinned readers stay valid
            line = f"Unverified: {why_.rstrip('.')}. Verify by: {how_.rstrip('.')}."
            e["notes"] = (e["notes"].rstrip() + " " if e.get("notes", "").strip() else "") + line
        if a.files:
            e["files"] = sorted(set(a.files))
        if a.pattern:
            e["pattern"] = a.pattern
        if a.platforms:
            e["platforms"] = sorted(set(a.platforms), key=PLATFORMS.index)
        if a.player:
            e["player"] = a.player.strip()
        if a.suspected:
            e["confidence"] = SUSPECTED
        e["severity"] = effective(e)
        data["issues"].append(e)
        write_ledger(path, data)
        out(f"{i}: {e['severity']}{'?' if a.suspected else ''} ({a.failure}, {a.visibility}, {a.reach}, workaround "
            f"{a.workaround}){' suspected' if a.suspected else ''} -> {path}")
        return 0
    if a.cmd == "confirm":
        e = find(data, a.id)
        if not suspected(e):
            raise Invalid(f"confirm {e['id']}: it is not suspected (already confirmed)")
        del e["confidence"]
        ev = " ".join((a.evidence or "").split())
        line = f"Confirmed {today()}" + (f": {ev}" if ev else ".")
        e["notes"] = (e["notes"].rstrip() + " " if e.get("notes", "").strip() else "") + line
        write_ledger(path, data)
        out(f"{e['id']}: {e['severity']} confirmed" + (f" ({ev})" if ev else ""))
        return 0
    if a.cmd == "disprove":
        e = find(data, a.id)
        vs = disprove(e, a.version, a.kind, a.evidence, today(), repo if a.repo and is_git(repo) else None,
                      a.cite_ref)
        validate(data)
        if a.check:
            out(f"{e['id']}: would be disproved at {', '.join(vs)} ({a.kind}): accepted, nothing written")
            return 0
        write_ledger(path, data)
        out(f"{e['id']}: disproved at {', '.join(vs)} ({a.kind}): " + ", ".join(f"{v}={e['status'][v]}" for v in vs))
        return 0
    if a.cmd == "grade":
        e = find(data, a.id)
        before = e["severity"]
        regrade(e, a)
        write_ledger(path, data)
        r = e["rubric"]
        o = e.get("override")
        out(f"{e['id']}: {before} -> {e['severity']} (rubric {derive(r)}: {r['failure']}, {r['visibility']}, "
            f"{r['reach']}, workaround {'yes' if r['workaround'] else 'no'}"
            + (f"; override {o['severity']} by {o['by']}: {o['reason']}" if o else "") + ")")
        return 0
    if a.cmd == "status":
        e = find(data, a.id)
        if not (a.set or a.lowest or a.pattern):
            raise Invalid("status: nothing to change (--set, --lowest or --pattern)")
        e["status"].update(expand_states(a.set, e["status"]))
        if a.lowest:
            e["lowest"] = a.lowest
        if a.pattern:
            e["pattern"] = a.pattern
        write_ledger(path, data)
        out(f"{e['id']}: " + ", ".join(f"{v}={s}" for v, s in sorted(e["status"].items(), key=lambda x: mc_key(x[0]))))
        return 0
    if a.cmd == "list":
        sevs = set(x.strip() for x in a.severity.split(",")) if a.severity else set(SEVERITIES)
        if sevs - set(SEVERITIES):
            raise Invalid(f"--severity {a.severity!r}: S1-S4, comma-separated")
        rows = []
        for e in sorted(data["issues"], key=order):
            if e["severity"] not in sevs or (a.min and sev_rank(e["severity"]) > sev_rank(a.min)):
                continue
            if a.version and e["status"].get(a.version, "n/a") == "n/a":
                continue
            if not applies(e, a.platform):
                continue
            if a.open and (e["status"].get(a.version) != "open" if a.version else not open_versions(e)):
                continue
            rows.append(e)
        if a.json:
            out(json.dumps(rows, sort_keys=True, indent=2, ensure_ascii=False))
        for e in ([] if a.json else rows):
            st = e["status"].get(a.version) if a.version else ", ".join(
                f"{v}={s}" for v, s in sorted(e["status"].items(), key=lambda x: mc_key(x[0])))
            out(f"{e['id']}\t{e['severity']}{'*' if e.get('override') else ''}{'?' if suspected(e) else ''}\tlowest {e['lowest']}\t{st}\t{e['title']}{scope(e)}")
        return 0
    if a.cmd == "select":
        picked = select(data, a.budget, a.touched, a.version, a.add, a.remove)
        if a.json:
            out(json.dumps([{"id": e["id"], "severity": e["severity"], "lowest": e["lowest"], "why": why}
                            for e, why in picked], indent=2))
        else:
            for e, why in picked:
                out(f"{e['id']}\t{e['severity']}\tlowest {e['lowest']}\t{why}\t{e['title']}")
            for i in a.remove:
                out(f"{i}\t{find(data, i)['severity']}\t-\tremoved by the owner")
        return 0
    if a.cmd == "lowest":
        if a.at and not MC_RE.match(a.at):
            raise Invalid(f"--at {a.at!r} is not a Minecraft version")
        refs, cache = version_refs(repo), {}
        rows = [lowest_check(repo, find(data, i), a.at, refs, a.pattern, cache) for i in a.ids] if a.ids else \
            [lowest_check(repo, e, a.at, refs, a.pattern, cache) for e in sorted(data["issues"], key=order) if open_versions(e)]
        if a.json:
            out(json.dumps(rows, indent=1))
        for r in ([] if a.json else rows):
            out(f"{r['id']}\tat {r['at']}\t" + lowest_line(r) + (f"\tERROR {r['error']}" if r["error"] else ""))
        return 0
    if a.cmd == "render-issue":
        out(render_issue(data), end="")
        return 0
    if a.cmd == "page":
        out(page(data, a.fork, a.details_url or details_link(a.fork), a.min), end="")
        return 0
    if a.cmd == "issue":
        publish_issue(data, a.slug, a.dry_run, say=out)
        return 0
    if a.cmd == "player":
        e = find(data, a.id)
        e["player"] = a.text.strip()
        write_ledger(path, data)
        out(f"{e['id']}: player text set")
        return 0
    if a.cmd == "release-notes":
        text = release_notes(data, a.version, a.tag, a.min, repo if a.repo else None, a.platform)
        out(text, end="")
        return 0
    if a.cmd == "blocks-publish":
        hit = blocks_publish(data, a.version, a.platform)
        for e in hit:
            out(f"{e['id']}\tS1\t{a.version}\t{a.platform}{scope(e)}\t{e['title']}")
        out(f"blocks-publish: {len(hit)} open S1 at {a.version} against the {a.platform} jar: do not upload it"
            if hit else f"blocks-publish: no open S1 at {a.version} against the {a.platform} jar")
        return 1 if hit else 0
    if a.cmd == "reopens":
        sev = a.severity or find(data, a.id)["severity"]
        if reopens(sev):
            out(f"yes: an {sev} at {a.version} reopens it; fix it at its lowest affected version and cascade only that fix")
            return 0
        out(f"no: an {sev} never reopens a done version: record it in the ledger at its lowest affected version "
            f"(known-issues.py add ... --lowest <version>)")
        return 1
    return 2


def fixture_api(fx):
    """A stand-in for gh_api serving a --from-json file: {"issue", "comments", "open", "permissions", "teams"}."""
    def api(path, method="GET", data=None):
        p = path.split("?")[0]
        if re.search(r"/issues$", p):
            return fx.get("open", [fx["issue"]]) if "page=1" in path or "page=" not in path else []
        if re.search(r"/issues/\d+/comments$", p):
            return fx.get("comments", []) if "page=1" in path or "page=" not in path else []
        if re.search(r"/issues/\d+$", p):
            return fx["issue"]
        m = re.search(r"/collaborators/([^/]+)/permission$", p)
        if m:
            return {"permission": fx.get("permissions", {}).get(m.group(1), "none")}
        m = re.search(r"/orgs/([^/]+)/teams/([^/]+)/memberships/([^/]+)$", p)
        if m and m.group(3) in fx.get("teams", {}).get(f"{m.group(1)}/{m.group(2)}", []):
            return {"state": "active"}
        raise Invalid(f"404 {path}")
    return api


def cmd_read_plan(a, out):
    import datetime
    api = gh_api
    if a.from_json:
        try:
            api = fixture_api(json.loads(pathlib.Path(a.from_json).read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError) as e:
            raise Invalid(f"--from-json {a.from_json}: {e}")
    slug = a.slug or slug_of(a.repo or ".")
    if not slug:
        raise Invalid("no --slug and no GitHub origin remote to read it from")
    if not a.from_json:
        print(f"read-plan: GitHub through {gh_source()}", file=sys.stderr)
    if a.latest:
        found = open_plan_issues(slug, api)
        if not found:
            raise Invalid(f"{slug} has no open weekly plan issue (the Tuesday workflow opens one; a round with none "
                          "has no frozen input: stop and report)")
        issue = found[0]
    else:
        issue = api(f"/repos/{slug}/issues/{a.issue}")
    n = issue["number"]
    comments = gh_pages(f"/repos/{slug}/issues/{n}/comments", api)
    data = plan_data(issue.get("body") or "")
    owner = resolve_owner(a.owner, None, None) if a.owner else data["owner"]
    clock = (datetime.datetime.fromisoformat(a.clock.replace("Z", "+00:00")) if a.clock else datetime.datetime.now(datetime.timezone.utc))
    now = clock.isoformat(timespec="seconds")
    frozen = read_plan(issue, comments, owner_check(slug, owner, api), now)
    try:
        ahead = (datetime.datetime.fromisoformat(str(data["deadline"]).replace("Z", "+00:00")) - clock).total_seconds()
    except (KeyError, TypeError, ValueError):
        ahead = 0
    if ahead > 0:
        left = f"{int(ahead // 3600)}h{int(ahead % 3600 // 60):02d}m"
        frozen["early_start"] = {"requested": bool(a.now), "deadline": data["deadline"], "frozen_at": now, "before_deadline": left}
        if a.now:
            print(f"read-plan: an early start the owner asked for (--now): frozen {left} before the deadline {data['deadline']}; "
                "recorded as early_start in the frozen input", file=sys.stderr)
        else:
            print(f"read-plan: WARNING frozen {left} before the plan's deadline {data['deadline']}: the owner's window to "
                  "tick boxes and reply is cut short (the plan workflow and the round are normally 24 hours apart). If the "
                  "owner asked to start now, run read-plan again with --now (recorded in frozen.json); otherwise wait for "
                  "the deadline.", file=sys.stderr)
    elif a.now:
        print(f"read-plan: --now: the deadline {data['deadline']} has passed already; nothing early to record", file=sys.stderr)
    text = json.dumps(frozen, indent=1, ensure_ascii=False) + "\n"
    if a.decisions_dir:
        d = pathlib.Path(a.decisions_dir)
        d.mkdir(parents=True, exist_ok=True)
        for f in frozen["forks"]:
            if f["cascade"] and f.get("head_cascade") is False:
                out(f"read-plan: {f['repo']}: no head cascade this round (the authors' code is not taken): no decisions "
                    f"file; {len(f['cascade']['not_applied'])} plan decision(s) do not apply")
            elif f["cascade"]:
                p = d / (f["repo"].replace("/", "__") + ".decisions.json")
                p.write_text(json.dumps(f["cascade"], indent=1) + "\n", encoding="utf-8")
                out(f"read-plan: {f['repo']}: {len(f['cascade']['decisions'])} decision(s) -> {p}")
    for f in frozen["forks"]:
        print(f"read-plan: {f['repo']}: take_authors {str(f['take_authors']).lower()} -- "
              f"{getattr(read_plan, 'take_by', {}).get(f['repo'], '?')}", file=sys.stderr)
    if a.out:
        pathlib.Path(a.out).write_text(text, encoding="utf-8")
        sel = sum(len(f["selected"]) for f in frozen["forks"])
        bumps = sum(len(f.get("dep_bumps", [])) for f in frozen["forks"])
        out(f"read-plan: #{n} frozen at {now}: {sel} known issue(s) selected, {bumps} dependency bump(s), {len(frozen['grades'])} grade "
            f"override(s), {len(frozen['ignored'])} reply line(s) ignored -> {a.out}")
    else:
        out(text, end="")
    return 0


def cmd_render_ports(a, repo, out):
    head = a.head or subprocess.run(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                                    text=True, encoding="utf-8").stdout.strip()
    if not head or head == "HEAD":
        raise Invalid("--head: which branch is the head of the chain (e.g. neoforge-1.21.1)?")
    slug = a.slug or slug_of(repo)
    releases = None
    if a.releases:
        releases = json.loads(pathlib.Path(a.releases).read_text(encoding="utf-8"))
    elif a.fetch_releases:
        if not slug:
            raise Invalid("--fetch-releases needs --slug or a GitHub origin remote")
        print(f"render-ports: GitHub through {gh_source()}", file=sys.stderr)
        releases = gh_pages(f"/repos/{slug}/releases")
    fb = None
    try:
        import importlib.util
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location("fork_branches_ports",
                                                      pathlib.Path(__file__).resolve().parent / "fork-branches.py")
        fb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fb)
    except (OSError, ImportError):
        fb = None
    rows = ports_rows(repo, head, releases, None if (a.no_done or fb is None) else (lambda v: fb.target_done(repo, v)),
                      fb.version_branches if fb else None)
    block = ports_block(rows, slug, head, a.pinned_issue)
    if not a.write:
        out(block, end="")
        return 0
    p = pathlib.Path(a.readme) if a.readme else repo / "README.md"
    old = ""
    if p.is_file():
        with open(p, encoding="utf-8", newline="") as f:      # newline="": a CRLF README keeps its line ends
            old = f.read()
    new = put_block(old, block)
    if new == old:
        out(f"render-ports: {p} unchanged")
        return 0
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    out(f"render-ports: wrote the Ports block of {p} ({len(rows)} version(s)); commit it alone (a root README edit "
        "runs no Port CI and stales no gate)")
    return 0


def _refuse_layer(repo, tool):
    """tools/fork-kind.py's refusal of a checkout with the removed .multiversion/ layer at HEAD: None, or the message
    (print it and exit 2)."""
    import importlib.util as _ilu
    s = _ilu.spec_from_file_location("fork_kind", pathlib.Path(__file__).resolve().parent / "fork-kind.py")
    m = _ilu.module_from_spec(s); s.loader.exec_module(m)
    return m.refuse_layer(repo, tool)


def main(argv=None):
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except Invalid as e:
        print(f"known-issues: {e}", file=sys.stderr)
        return 2


# ---------------------------------------------------------------- self-check (seconds: one tiny git repo)

def gh_glob(pattern):
    """A GitHub Actions path filter as a regex: `**` crosses directories, `*` does not."""
    out = ""
    for tok in re.split(r"(\*\*/?|\*)", pattern):
        out += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}.get(tok, re.escape(tok))
    return re.compile(f"^{out}$")


def self_check():
    import importlib.util
    import io
    import contextlib
    import time
    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent.parent
    bad = []

    def expect(c, what):
        if not c:
            bad.append(what)

    def cli(*argv):
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = main(list(argv))
        return rc, buf.getvalue() + err.getvalue()

    def load(name, file):
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location(name, root / "tools" / file)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    # the rubric
    R = lambda f, v="common", r="normal", w=False: {"failure": f, "visibility": v, "reach": r, "workaround": w}
    for f in BLOCKING:
        expect(derive(R(f, "rare", "unusual", True)) == "S1", f"{f} is S1 whatever else")
    expect(derive(R("functional")) == "S2", "a functional failure in normal play, common, no workaround is S2")
    expect(derive(R("functional", w=True)) == "S3", "a workaround makes it S3")
    expect(derive(R("functional", "rare")) == "S3", "rare is S3")
    expect(derive(R("functional", r="feature")) == "S3", "a specific feature only is S3")
    expect(derive(R("cosmetic", "always")) == "S3", "cosmetic is S3 at most")
    expect(derive(R("functional", "invisible")) == "S4" and derive(R("cosmetic", r="unusual")) == "S4", "S4")
    # the spec's own examples: invisible GUI text is a functional failure (S2), a wrong colour tint cosmetic (S3)
    expect(derive(R("functional", "common", "normal", False)) == "S2", "invisible text (functional, common, normal, "
           "no workaround) grades S2")
    expect(derive(R("cosmetic", "common", "normal", False)) == "S3", "a wrong colour tint (cosmetic, common) grades S3")
    expect(derive(R("security", "invisible", "unusual", True)) == "S1", "security (a leaked token) grades S1")
    # #371: a round worker's `finding:` line, checked against `add`'s own vocabulary when its summary is recorded
    good = {"title": "t", "failure": "functional", "visibility": "common", "reach": "feature", "workaround": "no",
            "lowest": "1.21.4"}
    expect(finding_problems(good) == [] and finding_problems(dict(good, lowest=None)) == [], "a good finding passes")
    pr_ = finding_problems(dict(good, visibility="only when the player opens the screen", workaround=True))
    expect(len(pr_) == 2 and pr_[0].startswith("visibility: ") and "always, common, rare, invisible" in pr_[0]
           and pr_[1].startswith("workaround: true is not one of yes, no"), f"prose in a rubric field is named: {pr_}")
    expect(finding_problems({"invalid": "finding: {x"})[:1] == ["title: empty -- one line naming the defect"]
           and finding_problems(["x"]) == ["the line is not one JSON object"]
           and finding_problems(dict(good, lowest="26.x"))[0].startswith("lowest: "), "finding_problems: other shapes")
    expect(derive(R("build", "rare", "feature", True)) == "S1", "build (the version does not compile) grades S1")
    expect(reopens("S1") and not any(reopens(s) for s in ("S2", "S3", "S4")), "only S1 reopens a done version")
    # the project page's Known issues: open S2s (and S1s) in players' words with their versions; S3/S4 behind the link
    pg = {"schema": 1, "issues": [
        {"id": "KI-1", "title": "1.21.4+: a technical title", "rubric": R("functional", "always", "feature"),
         "severity": "S2", "override": {"severity": "S2", "reason": "r", "by": "owner"}, "lowest": "1.21.4",
         "status": {"1.21.1": "n/a", "1.21.4": "open", "1.21.5": "open", "1.21.8": "open", "26.1.2": "open"},
         "source": "player", "player": "Accessory bonuses don't apply yet."},
        {"id": "KI-2", "title": "a cosmetic seam", "rubric": R("cosmetic"), "severity": "S3", "override": None,
         "lowest": "1.21.1", "status": {"1.21.1": "open"}, "source": "player"},
        {"id": "KI-3", "title": "fixed functional bug", "rubric": R("functional"), "severity": "S2", "override": None,
         "lowest": "1.21.1", "status": {"1.21.1": "fixed@abcdef1"}, "source": "player"}]}
    validate(pg)
    txt = page(pg, "o/fork")
    expect(txt.startswith("## Known issues\n") and "- **Minecraft 1.21.4 to 26.1.2:** Accessory bonuses don't "
           "apply yet." in txt and "cosmetic seam" not in txt and "fixed functional" not in txt
           and "technical title" not in txt and "(https://github.com/o/fork/issues)" in txt,
           f"page: the open S2 in players' words with its versions; no S3, nothing fixed; the details link: {txt}")
    expect("cosmetic seam" in page(pg, "o/fork", min_sev="S3") and "No major known issues" in
           page({"schema": 1, "issues": pg["issues"][1:]}, "o/fork", "https://example.invalid/k"),
           "page --min S3 lists S3s; with no S2 open it says so, linking --details-url")
    # a release carries every S1 fix the ledger records at its version: git proves it, nothing is written per release
    import tempfile as _tf
    with _tf.TemporaryDirectory() as gd:
        g = lambda *a_: subprocess.run(["git", "-C", gd, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                        "-c", "core.autocrlf=false", *a_], capture_output=True, text=True,
                                       encoding="utf-8", check=True).stdout.strip()
        g("init", "-q"); pathlib.Path(gd, "a").write_text("a\n", encoding="utf-8"); g("add", "-A"); g("commit", "-qm", "fix")
        fix = g("rev-parse", "HEAD"); g("tag", "m-1-mc1.21.4")
        g("checkout", "-qb", "later"); pathlib.Path(gd, "b").write_text("b\n", encoding="utf-8"); g("add", "-A")
        g("commit", "-qm", "later fix"); late = g("rev-parse", "HEAD")
        s1 = lambda st, pl=None: {"id": "KI-9", "title": "a crash", "rubric": R("crash"), "severity": "S1", "override": None,
                                   "lowest": "1.21.4", "status": st, "source": "player", **({"platforms": pl} if pl else {})}
        led = {"schema": 1, "issues": [s1({"1.21.4": f"fixed@{fix}"})]}
        expect(fixes_missing(validate(led), "1.21.4", "m-1-mc1.21.4", gd) == [], "a fix in the tag passes")
        led = {"schema": 1, "issues": [s1({"1.21.4": f"fixed@{late}"})]}
        gone = fixes_missing(validate(led), "1.21.4", "m-1-mc1.21.4", gd)
        expect(len(gone) == 1 and "is not in m-1-mc1.21.4" in gone[0][1], f"a fix made after the tag is missing: {gone}")
        led = {"schema": 1, "issues": [s1({"1.21.4": "fixed@" + "ab" * 20})]}
        expect("cannot place" in fixes_missing(validate(led), "1.21.4", "m-1-mc1.21.4", gd)[0][1], "an unknown commit is missing")
        led = {"schema": 1, "issues": [s1({"1.21.4": f"fixed@{late}"}, ["mr"])]}
        expect(fixes_missing(validate(led), "1.21.4", "m-1-mc1.21.4", gd, "cf") == []
               and fixes_missing(validate(led), "1.21.5", "m-1-mc1.21.4", gd) == [],
               "another platform's S1, or another version's, does not hold this one")
        led = {"schema": 1, "issues": [{**s1({"1.21.4": f"fixed@{late}"}), "severity": "S2", "rubric": R("functional")}]}
        expect(fixes_missing(validate(led), "1.21.4", "m-1-mc1.21.4", gd) == [], "only S1s are held to it")
    # the pinned Known issues issue: created (and pinned) once, then updated in place; the page links it
    calls, store = [], {}
    def fake(path, method="GET", data=None):
        calls.append((method, path))
        if method == "GET":
            return list(store.values()) if "page=1" in path else []
        if path == "graphql":
            return {}
        if method == "POST":
            store[7] = {"number": 7, "node_id": "N7", "html_url": "https://github.com/o/fork/issues/7", "body": data["body"]}
            return store[7]
        store[7]["body"] = data["body"]
        return store[7]
    said = []
    url1 = publish_issue(pg, "o/fork", api=fake, say=said.append)
    expect(url1.endswith("/issues/7") and ("POST", "graphql") in calls and store[7]["body"].startswith(ISSUE_MARK)
           and any(x.startswith("created") for x in said), f"issue: created and pinned: {calls} {said}")
    n = len(calls); publish_issue(pg, "o/fork", api=fake, say=said.append)
    expect(not any(m != "GET" for m, _p in calls[n:]) and said[-1].endswith("up to date"), "unchanged: nothing written")
    pg2 = json.loads(json.dumps(pg)); pg2["issues"][1]["status"]["1.21.1"] = "fixed@abcdef1"
    n = len(calls); publish_issue(pg2, "o/fork", api=fake, say=said.append)
    expect([c for c in calls[n:] if c[0] != "GET"] == [("PATCH", "/repos/o/fork/issues/7")], f"changed: PATCH only: {calls[n:]}")
    expect(details_link("o/fork", fake) == "https://github.com/o/fork/issues/7"
           and details_link("o/fork", lambda *a_, **k_: (_ for _ in ()).throw(OSError("offline")))
           == "https://github.com/o/fork/issues", "the page links the Known issues issue, else (also offline) the tracker")
    expect(span(["1.21.4", "1.21.5"], ["1.21.1", "1.21.4", "1.21.5"]) == "1.21.4 and 1.21.5"
           and span(["1.21.1", "1.21.5"], ["1.21.1", "1.21.4", "1.21.5"]) == "1.21.1, 1.21.5",
           "two in a row read 'and'; a gap in the ledger's versions splits the run")
    try:
        validate({"schema": 1, "issues": [{**pg["issues"][1], "player": "two\nlines"}]}); expect(False, "player: one line")
    except Invalid:
        pass
    import urllib.request
    urls, real_open = [], urllib.request.urlopen

    class _R:
        def __enter__(self):
            return self
        def __exit__(self, *e):
            return False
        def read(self):
            return b"{}"
    urllib.request.urlopen = lambda req, timeout=None: (urls.append(req.full_url), _R())[1]
    try:
        gh_rest("repos/o/r/pulls"); gh_rest("/repos/o/r/issues")
    finally:
        urllib.request.urlopen = real_open
    expect(urls == ["https://api.github.com/repos/o/r/pulls", "https://api.github.com/repos/o/r/issues"],
           f"gh_rest joins a path with or without its leading slash to api.github.com/: {urls}")
    for f in BLOCKING:
        expect(derive(R(f, "invisible", "latent", True)) == "S2", f"a {f} on a path nothing calls yet (latent) is S2")
    expect(derive(R("functional", r="latent")) == "S4" and derive(R("cosmetic", r="latent")) == "S4",
           "latent is S4 for any other failure, as unusual is")

    # #359: the ledger lives on the head only. A version branch's checkout refuses a write; the head and a
    # single-version fork's checkout write as before. A stray copy folds into the head's, its rows renumbered by the
    # head's numbering and an existing head row kept, id and all
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        add_ = lambda r, t: cli("add", "--repo", str(r), "--title", t, "--failure", "functional", "--visibility",
                                "common", "--reach", "normal", "--workaround", "no", "--lowest", "1.21.8", "--status",
                                "1.21.8=open")
        single, head, vb = d / "single", d / "head", d / "vb"
        for r, props in ((single, None), (head, None),
                         (vb, "minecraft_version=26.1\nbranch=neoforge-26.1\nport_branch=neoforge-1.21.8\n")):
            (r / ".port").mkdir(parents=True)
            (r / "gradle.properties").write_text(f"minecraft_version={'26.1' if props else '1.21.8'}\n", encoding="utf-8")
            if props:
                (r / ".port/26.1").mkdir()
                (r / ".port/26.1/branch.properties").write_text(props, encoding="utf-8")
        rc_s, _ = add_(single, "docs typo")
        rc_h, _ = add_(head, "docs typo")
        rc_h2, _ = add_(head, "a second head row")
        rc_v, o_v = add_(vb, "world upgrade loses data")
        expect(rc_s == 0 and rc_h == 0 and rc_h2 == 0 and (single / ".port" / LEDGER_NAME).is_file(),
               "#359: a single-version fork's and a head's checkout write the ledger as before")
        expect(rc_v != 0 and "neoforge-26.1" in o_v and "head branch only" in o_v and not (vb / ".port" / LEDGER_NAME).exists(),
               f"#359: a version branch's checkout refuses to write a ledger copy: {rc_v} {o_v}")
        hd = read_ledger(head / ".port" / LEDGER_NAME)
        stray = {"schema": SCHEMA, "issues": [dict(hd["issues"][0]),                       # KI-1, the same row: kept
                                              dict(hd["issues"][0], id="KI-2", title="world upgrade loses data")]}
        merged, mapping = fold(hd, stray, "neoforge-26.1")
        ids = {e["id"]: e["title"] for e in merged["issues"]}
        expect(mapping == [("KI-1", None), ("KI-2", "KI-3")] and ids["KI-1"] == "docs typo"
               and ids["KI-2"] == "a second head row" and ids["KI-3"] == "world upgrade loses data"
               and "folded from neoforge-26.1's ledger copy, as KI-2" in find(merged, "KI-3")["notes"],
               f"#359: a stray copy's rows fold in under the head's next id, a head row's id unchanged: {mapping} {ids}")
        expect(fold(merged, stray, "neoforge-26.1")[1] == [("KI-1", None), ("KI-2", None)],
               "#359: folding the same copy again adds nothing")

    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        led = d / ".port" / LEDGER_NAME
        L = ("--repo", str(d))
        rc, o = cli("add", *L, "--title", "client crash opening the config screen", "--failure", "crash",
                    "--visibility", "common", "--reach", "normal", "--workaround", "no", "--lowest", "1.21.4",
                    "--status", "1.21.1=n/a", "--status", "1.21.4=open", "--status", "1.21.5=open", "--source", "gate")
        expect(rc == 0 and "KI-1: S1" in o, f"add an S1: {rc} {o}")
        rc, o = cli("add", *L, "--title", "GUI text invisible", "--failure", "functional", "--visibility", "always",
                    "--reach", "normal", "--workaround", "no", "--lowest", "1.21.5", "--status", "1.21.5=open",
                    "--file", "src/main/java/com/example/mod/Gui.java")
        expect(rc == 0 and "KI-2: S2" in o, f"add an S2: {rc} {o}")
        cli("add", *L, "--title", "S2 lower down", "--failure", "functional", "--visibility", "common", "--reach",
            "normal", "--workaround", "no", "--lowest", "1.21.1", "--status", "1.21.1=open", "--status", "1.21.4=open")
        cli("add", *L, "--title", "a texture seam", "--failure", "cosmetic", "--visibility", "common", "--reach", "normal",
            "--workaround", "no", "--lowest", "1.21.4", "--status", "1.21.4=open", "--file", "src/a/Seam.java")
        cli("add", *L, "--title", "a debug log line", "--failure", "functional", "--visibility", "invisible",
            "--reach", "unusual", "--workaround", "yes", "--lowest", "1.21.4", "--status", "1.21.4=open")
        cli("add", *L, "--title", "another texture", "--failure", "cosmetic", "--visibility", "rare", "--reach", "normal",
            "--workaround", "no", "--lowest", "1.21.5", "--status", "1.21.5=open", "--file", "src/a/Other.java")
        text = led.read_text(encoding="utf-8")
        data = json.loads(text)
        expect(text == dump(data) and text.endswith("}\n") and '\n  "issues": [' in text and text.index('"issues"')
               < text.index('"schema"'), "stable formatting: sorted keys, 2-space indent, a trailing newline")
        expect([e["severity"] for e in data["issues"]] == ["S1", "S2", "S2", "S3", "S4", "S3"], f"grades {data}")
        expect(not list(led.parent.glob(".known-issues.*")), "an atomic write leaves no temporary file")
        # a re-grade, the owner's override recorded, then cleared
        rc, o = cli("grade", *L, "KI-4", "--override", "S2", "--reason", "seen by every player", "--by", "owner")
        e4 = find(read_ledger(led), "KI-4")
        expect(rc == 0 and e4["severity"] == "S2" and e4["override"] == {"severity": "S2", "reason": "seen by every player",
               "by": "owner"} and "rubric S3" in o, f"an override wins and is recorded: {o}")
        rc, o = cli("grade", *L, "KI-4", "--override", "S1")
        expect(rc == 2 and "--reason" in o, f"an override without a reason is refused: {rc} {o}")
        rc, o = cli("grade", *L, "KI-4", "--clear-override")
        expect(rc == 0 and find(read_ledger(led), "KI-4")["severity"] == "S3", f"clear the override: {o}")
        # a crash: never graded below S2 but by the owner; one nothing calls yet is S2 by its rubric (--reach latent)
        k1 = find(read_ledger(led), "KI-1"); reach1 = k1["rubric"]["reach"]
        rc, o = cli("grade", *L, "KI-1", "--override", "S4", "--reason", "nothing calls it", "--by", "keep-current-round")
        expect(rc == 2 and "--reach latent" in o and find(read_ledger(led), "KI-1") == k1,
               f"a round's override of a crash below S2 is refused, nothing written: {rc} {o}")
        rc, o = cli("grade", *L, "KI-1", "--override", "S2", "--reason", "nothing calls it yet")
        expect(rc == 0 and find(read_ledger(led), "KI-1")["severity"] == "S2", f"down to S2 is allowed: {rc} {o}")
        rc, o = cli("grade", *L, "KI-1", "--override", "S3", "--reason", "accepted", "--by", "owner", "--owner")
        expect(rc == 0 and find(read_ledger(led), "KI-1")["severity"] == "S3", f"the owner's --owner may go lower: {rc} {o}")
        rc, o = cli("grade", *L, "KI-1", "--clear-override", "--reach", "latent")
        expect(rc == 0 and find(read_ledger(led), "KI-1")["severity"] == "S2" and "rubric S2" in o,
               f"a crash with --reach latent grades S2: {rc} {o}")
        rc, o = cli("grade", *L, "KI-1", "--reach", reach1)
        expect(rc == 0 and find(read_ledger(led), "KI-1") == k1, f"back as it was: {rc} {o}")
        rc, o = cli("grade", *L, "KI-6", "--visibility", "always", "--workaround", "yes")
        expect(rc == 0 and "S3 -> S3" in o, f"a re-grade from new inputs: {o}")
        # status
        before = led.read_text(encoding="utf-8")
        rc, o = cli("status", *L, "KI-1", "--set", "1.21.4=fixed@abcdef1", "--set", "1.21.5=wontfix:the authors' design")
        expect(rc == 0 and "1.21.4=fixed@abcdef1" in o, f"status: {o}")
        after = led.read_text(encoding="utf-8")
        import difflib
        changed = [x for x in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0)
                   if x[:1] in "+-" and not x.startswith(("+++", "---"))]
        expect(len(changed) == 4, f"a status change is a small diff (2 lines out, 2 in): {changed}")
        rc, o = cli("status", *L, "KI-1", "--set", "1.21.4=fixed")
        expect(rc == 2 and "fixed@<commit>" in o and led.read_text(encoding="utf-8") == after,
               f"a bad state exits 2 and writes nothing: {rc} {o}")
        cli("status", *L, "KI-1", "--set", "1.21.4=open", "--set", "1.21.5=open")
        # list
        rc, o = cli("list", *L, "--version", "1.21.5", "--min", "S2")
        expect(rc == 0 and [x.split("\t")[0] for x in o.splitlines()] == ["KI-1", "KI-2"], f"list --version --min: {o}")
        rc, o = cli("list", *L, "--severity", "S3,S4", "--json")
        expect(rc == 0 and [x["id"] for x in json.loads(o)] == ["KI-4", "KI-6", "KI-5"], f"list --severity: {o}")
        # select: every S1, S2 lowest version first up to the budget, S3 only in touched files, the owner's changes
        rc, o = cli("select", *L, "--budget", "1", "--touched", "src/a/Seam.java")
        ids = [x.split("\t")[0] for x in o.splitlines()]
        expect(rc == 0 and ids == ["KI-1", "KI-3", "KI-4"], f"select: S1, the lowest S2 within budget 1, a touched S3: {o}")
        rc, o = cli("select", *L, "--budget", "1", "--add", "KI-5", "--remove", "KI-3", "--json")
        sel = json.loads(o)
        expect(rc == 0 and [x["id"] for x in sel] == ["KI-1", "KI-5"] and sel[1]["why"] == "added by the owner",
               f"select with the owner's add and remove: {o}")
        rc, o = cli("select", *L, "--version", "1.21.5", "--budget", "5")
        expect(rc == 0 and [x.split("\t")[0] for x in o.splitlines()] == ["KI-1", "KI-2"],
               f"select limited to the run's versions: {o}")
        rc, o = cli("select", *L, "--add", "KI-99")
        expect(rc == 2, f"an unknown id exits 2: {o}")
        # only S1 reopens a done version; an S2 found lower goes to the ledger
        rc, o = cli("reopens", *L, "--version", "1.21.4", "--id", "KI-1")
        expect(rc == 0 and o.startswith("yes"), f"an S1 reopens: {o}")
        rc, o = cli("reopens", *L, "--version", "1.21.1", "--severity", "S2")
        expect(rc == 1 and o.startswith("no") and "ledger" in o, f"an S2 at a done version does not reopen it: {o}")
        # the pinned issue
        rc, o = cli("render-issue", *L)
        rows = [x for x in o.splitlines() if re.match(r"^\| S\d", x)]
        expect(rc == 0 and "| Sev | ID | Issue | 1.21.1 | 1.21.4 | 1.21.5 |" in o and [r.split(" | ")[1] for r in rows]
               == ["KI-1", "KI-3", "KI-2", "KI-4", "KI-6", "KI-5"] and "do not edit by hand" in o
               and "| S1 | KI-1 | client crash opening the config screen | n/a | **open** | **open** |" in o,
               f"render-issue: issue by version, sorted by severity then lowest version: {o}")
        # a ledger read from the head ref, and a release tag that does or does not hold a fix
        g = lambda *a: subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                       *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
        g("init", "-q", "-b", "neoforge-1.21.1")
        (d / "f.txt").write_text("1\n", encoding="utf-8")
        g("add", "f.txt"); g("commit", "-qm", "port")
        g("tag", "examplemod-1.0-mc1.21.5")
        (d / "f.txt").write_text("2\n", encoding="utf-8")
        g("commit", "-qam", "fix")
        fix = g("rev-parse", "--short", "HEAD")
        rc, o = cli("status", *L, "KI-2", "--set", f"1.21.5=fixed@{fix}")
        g("add", "-A"); g("commit", "-qm", "ledger")
        rc, o = cli("list", "--repo", str(d), "--ref", "neoforge-1.21.1", "--ledger", str(d / "nowhere.json"), "--json")
        expect(rc == 0 and len(json.loads(o)) == 6, f"read from the head ref (git show), not the file: {o}")
        rc, o = cli("add", "--repo", str(d), "--ref", "neoforge-1.21.1", "--title", "x", "--failure", "hang",
                    "--visibility", "rare", "--reach", "normal", "--workaround", "no", "--lowest", "1.21.1")
        expect(rc == 2 and "read-only" in o, f"a write through --ref is refused: {o}")
        rc, o = cli("list", "--repo", str(d), "--ref", "examplemod-1.0-mc1.21.5", "--json")
        expect(rc == 0 and json.loads(o) == [], f"a ref without a ledger reads as empty: {o}")
        rc, o = cli("list", "--repo", str(d), "--ref", "no-such-ref")
        expect(rc == 2, f"an unknown ref exits 2: {o}")
        rc, o = cli("release-notes", *L, "--version", "1.21.5", "--tag", "examplemod-1.0-mc1.21.5")
        expect(rc == 0 and "**S1** client crash" in o and "**S2** GUI text invisible (KI-2) (fixed after this release)" in o
               and "another texture" in o and "debug log" not in o, f"release notes: S1-S3 open at the tag, S4 omitted: {o}")
        rc, o = cli("release-notes", *L, "--version", "1.21.5", "--tag", "HEAD", "--min", "S1")
        expect(rc == 0 and "GUI text" not in o and "client crash" in o and "another texture" not in o,
               f"release notes at a tag holding the fix, threshold S1: {o}")
        rc, o = cli("release-notes", *L, "--version", "1.21.1", "--tag", "t", "--min", "S1")
        expect(rc == 0 and "No known issues at S1 or above." in o, f"no issues: {o}")
        # per-platform scope: a cf-only S1 blocks the cf upload, not mr; mr's notes omit it
        rc, o = cli("add", *L, "--title", "crash on the CurseForge jar only", "--failure", "crash", "--visibility",
                    "common", "--reach", "normal", "--workaround", "no", "--lowest", "1.21.8", "--platform", "cf")
        expect(rc == 0 and find(read_ledger(led), "KI-7")["platforms"] == ["cf"], f"add --platform cf: {o}")
        rc, o = cli("blocks-publish", *L, "--version", "1.21.8", "--platform", "cf")
        expect(rc == 1 and "KI-7" in o and "do not upload" in o, f"a cf-only S1 blocks cf: {rc} {o}")
        rc, o = cli("blocks-publish", *L, "--version", "1.21.8", "--platform", "mr")
        expect(rc == 0 and "no open S1" in o, f"... and not mr: {rc} {o}")
        rc, o = cli("blocks-publish", *L, "--version", "1.21.5", "--platform", "mr")
        expect(rc == 1 and "KI-1" in o, f"an S1 with no platforms blocks every platform: {rc} {o}")
        rc, o = cli("release-notes", *L, "--version", "1.21.8", "--tag", "t", "--platform", "mr")
        expect(rc == 0 and "CurseForge jar only" not in o and "No known issues" in o, f"mr's notes omit a cf-only issue: {o}")
        rc, o = cli("release-notes", *L, "--version", "1.21.8", "--tag", "t", "--platform", "cf")
        expect(rc == 0 and "**S1** crash on the CurseForge jar only (KI-7)" in o, f"cf's notes list it: {o}")
        rc, o = cli("release-notes", *L, "--version", "1.21.8", "--tag", "t")
        expect(rc == 0 and "(KI-7) (cf only)" in o, f"notes for every platform name the scope: {o}")
        rc, o = cli("list", *L, "--platform", "mr", "--json")
        expect(rc == 0 and "KI-7" not in [x["id"] for x in json.loads(o)] and len(json.loads(o)) == 6, f"list --platform: {o}")
        rc, o = cli("reopens", *L, "--version", "1.21.8", "--id", "KI-7")
        expect(rc == 0, f"reopens is unchanged by platforms: {o}")
        cli("status", *L, "KI-7", "--set", "1.21.8=fixed@abcdef1")
        # weekly-round dry run (2026-10-18): new ids follow the ledger's own numbering, one --set takes several versions,
        # and an entry that repeats one (the same file, a similar title) is warned about
        led2 = d / "other"
        L2 = ("--ledger", str(led2 / LEDGER_NAME))
        base = ("--failure", "functional", "--visibility", "common", "--reach", "feature", "--workaround", "no")
        cli("add", *L2, "--id", "EXM-023", "--title", "the panel closes on its own", *base, "--lowest", "1.21.10",
            "--file", "src/main/java/com/example/mod/Panel.java")
        cli("add", *L2, "--id", "EXM-024", "--title", "fog drawn with the wrong shape", *base, "--lowest", "1.21.10",
            "--status", "1.21.10=open", "--status", "1.21.11=open", "--status", "26.1.2=open", "--status", "26.3=open")
        rc, o = cli("add", *L2, "--title", "a cursor drawn transparent", *base, "--lowest", "26.3")
        expect(rc == 0 and o.startswith("EXM-025: ") and "WARNING" not in o, f"add follows the ledger's prefix: {o}")
        rc, o = cli("add", *L2, "--title", "The panel closes on its own again", *base, "--lowest", "26.3",
                    "--file", "src/main/java/com/example/mod/Panel.java")
        expect(rc == 0 and "EXM-026" in o and "WARNING EXM-026 may repeat EXM-023" in o, f"a likely duplicate is warned about: {o}")
        rc, o = cli("status", *L2, "EXM-024", "--set", "1.21.10,1.21.11=fixed@abc1234", "--set", "26.1.2..26.3=fixed@def5678")
        st = find(read_ledger(led2 / LEDGER_NAME), "EXM-024")["status"]
        expect(rc == 0 and st == {"1.21.10": "fixed@abc1234", "1.21.11": "fixed@abc1234", "26.1.2": "fixed@def5678",
                                  "26.3": "fixed@def5678"}, f"status --set takes a list and a range in one call: {st} {o}")
        rc, o = cli("status", *L2, "EXM-024", "--set", "1.21.10..x=open")
        expect(rc == 2, f"a bad range is refused: {o}")
        rc, o = cli("status", *L2, "EXM-024", "--set", "26.3..1.21.10=open")
        expect(rc == 2 and "backwards" in o and find(read_ledger(led2 / LEDGER_NAME), "EXM-024")["status"]["26.3"] == "fixed@def5678",
               f"a reversed range is refused and nothing is written: {o}")
        expect(next_id({"issues": []}) == "KI-1" and next_id({"issues": [{"id": "KI-9"}]}) == "KI-10",
               "an empty ledger and a KI- ledger number as before")
        # GitHub calls are bounded and fall back (weekly-round dry run: render-ports --fetch-releases hung where gh's
        # GraphQL was blocked): gh timing out, then anonymous REST for a read; a write is never retried anonymously
        saved_env = {k: os.environ.pop(k, None) for k in ("GITHUB_TOKEN", "GH_TOKEN")}
        real_run, real_rest, seen = subprocess.run, globals()["gh_rest"], []
        try:
            def slow(cmd, **k):
                seen.append(("gh", k.get("timeout")))
                raise subprocess.TimeoutExpired(cmd, k.get("timeout"))
            subprocess.run = slow
            globals()["gh_rest"] = lambda path, method="GET", data=None, tok=None: (seen.append(("rest", tok)), [{"tag_name": "t"}])[1]
            got = gh_api("/repos/owner/examplemod/releases?per_page=100&page=1")
            try:
                gh_api("/repos/owner/examplemod/issues", "POST", {"title": "x"})
                wrote = True
            except Invalid as e:
                wrote = "no answer in" not in str(e) or "may have been posted" not in str(e)
            src = gh_source()
        finally:
            subprocess.run, globals()["gh_rest"] = real_run, real_rest
            for k, v in saved_env.items():
                if v is not None:
                    os.environ[k] = v
        expect(got == [{"tag_name": "t"}] and seen[:2] == [("gh", gh_timeout()), ("rest", None)] and not wrote
               and "gh command line" in src, f"gh bounded, a read falls back to REST, a write does not: {seen} {wrote}")
        # a multi-mod repository: one ledger per mod
        rc, o = cli("add", *L, "--mod", "examplemod", "--title", "t", "--failure", "kick", "--visibility", "rare",
                    "--reach", "normal", "--workaround", "no", "--lowest", "1.21.1")
        expect(rc == 0 and (d / ".port/examplemod" / LEDGER_NAME).is_file(), f"--mod writes .port/<mod>/: {o}")
        expect(cli("list", *L, "--mod", "../x")[0] == 2, "a bad --mod exits 2")
        # validation: a bad entry exits 2
        good = json.loads(led.read_text(encoding="utf-8"))
        # duplicate:<ID> (gap 5 after #147): a version of one issue tracked by another -- accepted by the validator and
        # the status command, rendered as such, never open (so neither selected for a round nor in release notes)
        dup = json.loads(json.dumps(good))
        a_, b_ = dup["issues"][0], dup["issues"][1]
        v_ = max(a_["status"], key=mc_key)
        a_["status"][v_] = f"duplicate:{b_['id']}"
        validate(dup)
        rendered = render_issue(dup)
        expect(f"dup of {b_['id']}" in rendered and f"{a_['id']} at {v_}: a duplicate of {b_['id']}" in rendered
               and v_ not in open_versions(a_)
               and a_["id"] not in [e["id"] for e, _w in select(dup, run_versions=[v_])]
               and a_["title"] not in release_notes(dup, v_, "examplemod-1.0-mc" + v_),
               f"duplicate:<ID> renders, is not open, is not selected nor listed in release notes: {rendered}")
        dup_file = d / "dup.json"
        dup_file.write_text(json.dumps(dup), encoding="utf-8")
        rc, o = cli("status", "--ledger", str(dup_file), a_["id"], "--set", f"{v_}=duplicate:{b_['id']}")
        expect(rc == 0, f"status --set MC=duplicate:<ID> is accepted: {rc} {o}")
        dup_file.unlink()
        cases = [
            (lambda x: x.update(schema=2), "schema"),
            (lambda x: x["issues"][0].update(severity="S3"), "re-grade"),
            (lambda x: x["issues"][0]["rubric"].update(failure="boom"), "failure"),
            (lambda x: x["issues"][0]["status"].update({"1.21.9": "fixed@zz"}), "fixed@<commit>"),
            (lambda x: x["issues"][0]["status"].update({"1.21.9": "wontfix:"}), "wontfix:<reason>"),
            (lambda x: x["issues"][0]["status"].update({"1.21.9": "duplicate:"}), "duplicate:<ID>"),
            (lambda x: x["issues"][0]["status"].update({"1.21.9": "duplicate:KI-404"}), "another issue"),
            (lambda x: x["issues"][0]["status"].update({"1.21.9": "duplicate:" + x["issues"][0]["id"]}), "another issue"),
            (lambda x: x["issues"][0].update(lowest="1.21.5"), "lowest must be the lowest"),
            (lambda x: x["issues"][0].update(lowest="1.21.1"), "affected (not n/a)"),
            (lambda x: x["issues"][1].update(id=x["issues"][0]["id"]), "duplicate"),
            (lambda x: x["issues"][0].update(extra=1), "unknown key"),
            (lambda x: x["issues"][0].update(override={"severity": "S2"}), "override"),
            (lambda x: x["issues"][0].update(source="forum"), "source"),
            (lambda x: x["issues"][0].update(platforms=["gh"]), "platforms"),
            (lambda x: x["issues"][0].update(platforms=[]), "platforms"),
        ]
        for mutate, why in cases:
            x = json.loads(json.dumps(good))
            mutate(x)
            p = d / "bad.json"
            p.write_text(json.dumps(x), encoding="utf-8")
            rc, o = cli("list", "--ledger", str(p))
            expect(rc == 2 and why in o, f"a bad entry exits 2 ({why}): {rc} {o}")
        (d / "bad.json").write_text("{", encoding="utf-8")
        expect(cli("render-issue", "--ledger", str(d / "bad.json"))[0] == 2, "not JSON exits 2")

        # the ledger never makes gates or a review stale, and the cascade never carries it -- the other tools' own
        # lists, so only where they are (the Port CI kit ships this file without them: its verify runs the rest)
        others = ("ci-gates.py", "fork-port.py", "layer-deps.py", "port-publish.py", "fork-branches.py")
        if not all((root / "tools" / f).is_file() for f in others):
            print("self-check: the cross-tool checks need the whole repository: skipped (a Port CI kit)")
        else:
            # a version branch (--mc) and a single-version fork (no --mc: HEAD, as before -- byte-for-byte)
            cg = load("ci_gates_ki", "ci-gates.py")
            (d / ".port" / LEDGER_NAME).write_text(dump(empty()), encoding="utf-8")         # an edit to the ledger alone
            head = g("rev-parse", "--short", "HEAD")
            expect(cg.tested_tree(d, "1.21.5") == head, "ci-gates: a ledger edit does not make a version branch's tree edited")
            expect(cg.tested_tree(d, None) == head, "ci-gates: a single-version fork's tested tree is HEAD, as before")
            (d / "README.md").write_text("# a generated Ports block\n", encoding="utf-8")       # a root README edit
            g("add", "README.md")
            expect(cg.tested_tree(d, "1.21.5") == head, "ci-gates: a root README edit does not make the tree edited")
            res = d / "src/main/resources"
            res.mkdir(parents=True)
            (res / "README.md").write_text("in the jar\n", encoding="utf-8")
            g("add", "src")
            expect("uncommitted: src/main/resources/README.md" in cg.tested_tree(d, "1.21.5"),
                   "control: a README under src/main/resources is jar content and still counts")
            (d / "f.txt").write_text("3\n", encoding="utf-8")
            expect("f.txt" in cg.tested_tree(d, "1.21.5"), "control: a code edit still counts")
            fpm = load("fork_port_ki", "fork-port.py")
            expect(LEDGER_NAME in fpm.REVIEW_OUTPUTS and LEDGER_NAME in fpm.NOT_JAR_FILES, "fork-port: a run output")
            expect("README.md" in fpm.ROOT_RECORDS and "README.md" not in fpm.NOT_JAR_FILES,
                   "fork-port: the root README is a record by path, not by name (a README in src/ stays jar content)")
            ldm = load("layer_deps_ki", "layer-deps.py")
            expect(ldm._not_jar("README.md") and ldm._not_jar(".port/KNOWN-ISSUES.json")
                   and not ldm._not_jar("src/main/resources/README.md"), "layer-deps: the root README is not jar content")
            pp = load("port_publish_ki", "port-publish.py")
            expect(all(pp.GATES_DOC.match(f) for f in (".port/KNOWN-ISSUES.json", ".port/examplemod/KNOWN-ISSUES.json"))
                   and pp.GATES_DOC.match("README.md")
                   and not any(pp.GATES_DOC.match(f) for f in ("src/main/resources/KNOWN-ISSUES.json", ".port/a/b/KNOWN-ISSUES.json",
                                                              "src/main/resources/README.md",
                                                              ".port/1.21.4/renames.tsv", "build.gradle")),
                   "port-publish: the ledger and the root README are not jar content (a README in src/ is)")
            fb = load("fork_branches_ki", "fork-branches.py")
            expect(all(fb.LEDGER_PATH.match(f) and not fb.jar_relevant(f, "1.21.4")
                       for f in (".port/KNOWN-ISSUES.json", ".port/examplemod/KNOWN-ISSUES.json"))
                   and not fb.LEDGER_PATH.match(".port/1.21.4/branch.properties")
                   and not fb.jar_relevant("README.md", "1.21.4") and fb.jar_relevant("src/main/resources/README.md", "1.21.4"),
                   "fork-branches: the ledger is no version branch's jar input, and the cascade skips it (LEDGER_PATH)")
            tpl = (root / "templates/upstream-harness/port-ci.yml").read_text(encoding="utf-8")
            # the base list, as a single-version fork gets it (a version branch's records join it: port-ci.py RECORDS_IGNORE)
            push = tpl[tpl.index("  push:"):tpl.index("  pull_request:")].replace("{{RECORDS_IGNORE}}", "")
            m = re.search(r"paths-ignore: (\[.*\])", push)
            ignore = json.loads(m.group(1)) if m else []
            expect(ignore == [".port/KNOWN-ISSUES.json", ".port/*/KNOWN-ISSUES.json", ".port/ROUND-STATE.json", "README.md"],
                   f"Port CI's push trigger paths-ignores the ledgers, the round's saved state and the root README: {ignore}")
            ignored = lambda f: any(gh_glob(p).match(f) for p in ignore)
            expect(all(ignored(f) for f in (".port/KNOWN-ISSUES.json", ".port/examplemod/KNOWN-ISSUES.json", "README.md"))
                   and not any(ignored(f) for f in ("src/main/resources/README.md", "docs/README.md", "build.gradle",
                                                   ".port/a/b/KNOWN-ISSUES.json")),
                   "paths-ignore matches the root README and the ledgers only (GitHub's glob: * stops at /)")
    plan_check(expect, cli)
    plan_untaken_check(expect, cli)
    lowest_selfcheck(expect, cli)
    suspected_selfcheck(expect, cli)
    took = time.monotonic() - t0
    for b in bad:
        print("FAIL:", b)
    print(f"self-check: {'OK' if not bad else 'FAIL'} ({took:.1f} s)")
    return 0 if not bad else 1


def suspected_selfcheck(expect, cli):
    """SUSPECTED ENTRIES: add --suspected, confirm, disprove (allowed for a suspected S3/S4 with concrete evidence; refused
    for a confirmed entry, an S1/S2 -- an S1 by override too -- and vague evidence), and how they are shown."""
    base = ("--visibility", "rare", "--reach", "normal", "--workaround", "no")
    with tempfile.TemporaryDirectory() as d:
        L = ("--ledger", str(pathlib.Path(d) / LEDGER_NAME))
        led = lambda: read_ledger(L[1])
        rc, o = cli("add", *L, "--title", "a tint may no longer apply", "--failure", "cosmetic", *base, "--lowest", "1.21.1",
                    "--status", "1.21.1=open", "--status", "1.21.4=open", "--suspected", "--unverified", "not reproduced here", "--verify-by", "a client test", "--notes", "Suspected; not verified")
        expect(rc == 0 and "KI-1: S3?" in o and find(led(), "KI-1")["confidence"] == SUSPECTED, f"add --suspected: {o}")
        # a suspected entry says why it is not verified and what would verify it -- in notes, no key of its own
        L2 = ("--ledger", str(pathlib.Path(d) / "refusals.json"))      # its own ledger: a wrong accept fails here only
        for extra, why in ((["--suspected"], "--suspected alone"),
                           (["--suspected", "--unverified", "no client here"], "no --verify-by"),
                           (["--suspected", "--unverified", " ", "--verify-by", "a client test"], "a blank --unverified"),
                           (["--unverified", "no client here", "--verify-by", "a client test"], "the reasons without --suspected")):
            rc, o = cli("add", *L2, "--title", "a refused one", "--failure", "cosmetic", *base, "--lowest", "1.21.1", *extra)
            expect(rc == 2 and not pathlib.Path(L2[1]).exists() and "--unverified" in o,
                   f"{why}: refused, nothing written: {rc} {o}")
        e1_ = find(led(), "KI-1")
        expect(e1_["notes"] == "Suspected; not verified Unverified: not reproduced here. Verify by: a client test."
               and set(e1_) <= ISSUE_KEYS, f"the reasons in notes, no new key: {e1_}")
        cli("add", *L, "--title", "a crash may happen", "--failure", "crash", *base, "--lowest", "1.21.1", "--suspected", "--unverified", "not reproduced here", "--verify-by", "a client test")
        cli("add", *L, "--title", "a menu may be unusable", "--failure", "functional", "--visibility", "common", "--reach",
            "normal", "--workaround", "no", "--lowest", "1.21.1", "--suspected", "--unverified", "not reproduced here", "--verify-by", "a client test")
        cli("add", *L, "--title", "a seam we saw", "--failure", "cosmetic", *base, "--lowest", "1.21.1")
        cli("add", *L, "--title", "a seam we only read about", "--failure", "cosmetic", *base, "--lowest", "1.21.1", "--suspected", "--unverified", "not reproduced here", "--verify-by", "a client test")
        cli("grade", *L, "KI-5", "--override", "S1", "--reason", "the owner thinks it loses data", "--by", "owner")
        cli("add", *L, "--title", "a log line may be wrong", "--failure", "functional", "--visibility", "invisible",
            "--reach", "normal", "--workaround", "no", "--lowest", "1.21.1", "--suspected", "--unverified", "not reproduced here", "--verify-by", "a client test")
        expect([find(led(), i)["severity"] for i in ("KI-1", "KI-2", "KI-3", "KI-4", "KI-5", "KI-6")]
               == ["S3", "S1", "S2", "S3", "S1", "S4"] and "confidence" not in find(led(), "KI-4"),
               "the fixture: a suspected S3, S1, S2, S1 by override and S4; a confirmed S3")
        rc, o = cli("list", *L)
        rows = {x.split("\t")[0]: x.split("\t")[1] for x in o.splitlines()}
        expect(rows.get("KI-1") == "S3?" and rows.get("KI-4") == "S3" and rows.get("KI-5") == "S1*?",
               f"list marks a suspected grade with ?: {rows}")
        ri = render_issue(led())
        expect("| a tint may no longer apply (suspected) |" in ri and "| a seam we saw |" in ri
               and "(suspected): recorded without a reproduction" in ri, f"render-issue marks it: {ri}")
        expect("(suspected): recorded" not in render_issue({"schema": 1, "issues": [find(led(), "KI-4")]}),
               "a ledger with no suspected entry renders as before")
        # disprove: refused, nothing written
        before = pathlib.Path(L[1]).read_text(encoding="utf-8")
        ev = "abc1234 (the original source) never tinted it"
        for argv, why, what in (
                (("KI-4", "--version", "1.21.1", "--kind", "no-regression", "--evidence", ev), "is confirmed", "a confirmed entry"),
                (("KI-2", "--version", "1.21.1", "--kind", "no-regression", "--evidence", ev), "grades S1", "an S1"),
                (("KI-3", "--version", "1.21.1", "--kind", "no-regression", "--evidence", ev), "grades S2", "an S2"),
                (("KI-5", "--version", "1.21.1", "--kind", "no-regression", "--evidence", ev), "grades S1", "an S1 by override"),
                (("KI-1", "--version", "1.21.1", "--kind", "no-regression", "--evidence", "checked it, looks fine to me"),
                 "cites nothing concrete", "vague evidence"),
                (("KI-1", "--version", "1.21.1", "--kind", "no-regression", "--evidence", "Tested in build 20261031, defaced"),
                 "cites nothing concrete", "a number, a hex-letter word and 'Tested' are not a sha or a test name"),
                (("KI-1", "--version", "1.21.1", "--kind", "no-regression", "--evidence", "  "), "cites nothing", "empty evidence"),
                (("KI-1", "--version", "1.21.5", "--kind", "no-regression", "--evidence", ev), "not open at 1.21.5", "a version it is not at")):
            rc, o = cli("disprove", *L, *argv)
            expect(rc == 2 and why in o and pathlib.Path(L[1]).read_text(encoding="utf-8") == before,
                   f"disprove refuses {what} (exit 2, nothing written): {rc} {o}")
        rc, o = cli("disprove", *L, "KI-1", "--version", "1.21.1,1.21.4", "--kind", "no-regression", "--evidence", ev, "--check")
        expect(rc == 0 and "accepted, nothing written" in o and pathlib.Path(L[1]).read_text(encoding="utf-8") == before,
               f"disprove --check: accepted, nothing written: {rc} {o}")
        rc, o = cli("disprove", *L, "KI-1", "--version", "1.21.1..1.21.4", "--kind", "no-regression", "--evidence", ev)
        e1 = find(led(), "KI-1")
        want = f"wontfix:not a defect (disproved, no-regression): {ev}"
        expect(rc == 0 and e1["status"] == {"1.21.1": want, "1.21.4": want} and e1["confidence"] == SUSPECTED
               and e1["notes"] == "Suspected; not verified Unverified: not reproduced here. Verify by: a client test." and len(e1["disproved"]) == 1
               and {k: e1["disproved"][0][k] for k in ("kind", "evidence", "versions")}
               == {"kind": "no-regression", "evidence": ev, "versions": ["1.21.1", "1.21.4"]}
               and not open_versions(e1) and "KI-1" not in [e["id"] for e, _w in select(led())],
               f"disprove a suspected S3: wontfix at each version, the record kept, never selected again: {rc} {o} {e1}")
        expect(f"KI-1 at 1.21.1: won't fix: not a defect (disproved, no-regression): {ev}" in render_issue(led()),
               "render-issue shows the disproval")
        for evid in ("src/main/java/com/example/mod/Log.java:42 logs it at debug", "ExampleLogTest#logsOnce passes"):
            data = led(); e6 = find(data, "KI-6")
            e6["status"]["1.21.1"] = "open"; e6.pop("disproved", None)
            k = "api-unchanged" if ":" in evid else "test-passes"
            vs = disprove(e6, "1.21.1", k, evid, "2026-10-31")
            validate(data)
            expect(vs == ["1.21.1"] and e6["status"]["1.21.1"].startswith(f"wontfix:not a defect (disproved, {k}): "),
                   f"an S4 with a path:line or a test name as evidence: {e6}")
        rc, o = cli("confirm", *L, "KI-6", "--evidence", "reproduced in a client: the line repeats")
        e6 = find(led(), "KI-6")
        expect(rc == 0 and "confidence" not in e6 and e6["notes"].startswith("Unverified: not reproduced here. Verify by: a client test. Confirmed ")
               and e6["notes"].endswith(": reproduced in a client: the line repeats"), f"confirm: {rc} {o} {e6}")
        rc, o = cli("confirm", *L, "KI-6")
        expect(rc == 2 and "already confirmed" in o, f"confirm on a confirmed entry is refused: {rc} {o}")
        rc, o = cli("confirm", *L, "KI-3")
        expect(rc == 0 and find(led(), "KI-3")["notes"].startswith("Unverified: not reproduced here. Verify by: a client test. Confirmed ") and "confidence" not in find(led(), "KI-3"),
               f"confirm without --evidence: {rc} {o}")
        for mutate, why in ((lambda e: e.update(confidence="confirmed"), "confidence"),
                            (lambda e: e.update(disproved=[{"kind": "looked", "evidence": "x", "versions": ["1.21.1"],
                                                            "date": "d"}]), "disproved"),
                            (lambda e: e.update(disproved=[]), "disproved")):
            data = led(); mutate(find(data, "KI-1"))
            try:
                validate(data)
                expect(False, f"validate refuses a bad {why}")
            except Invalid as e_:
                expect(why in str(e_), f"validate names {why}: {e_}")
        # an owner's reopen (status --set <v>=open) is never undone by a later disproval
        cli("status", *L, "KI-1", "--set", "1.21.4=open")
        rc, o = cli("disprove", *L, "KI-1", "--version", "1.21.4", "--kind", "no-regression", "--evidence", ev)
        expect(rc == 2 and "already disproved once at 1.21.4" in o and find(led(), "KI-1")["status"]["1.21.4"] == "open",
               f"a version disproved once and reopened is refused: {rc} {o}")
        # with --repo (a git clone): at least one citation must exist there
        g = lambda *a_: subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                        "-c", "core.autocrlf=false", *a_], capture_output=True, text=True,
                                       encoding="utf-8", check=True).stdout.strip()
        g("init", "-q", "-b", "neoforge-1.21.1")
        src = pathlib.Path(d, "src/Tint.java")
        src.parent.mkdir()
        src.write_text("class Tint {\n  int a;\n}\n", encoding="utf-8")
        pathlib.Path(d, "src/TintTest.java").write_text("class TintTest {}\n", encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "port")
        # the FULL sha: SHA_RE needs a digit AND a hex letter (a bare number is no sha), and a 10-character prefix is
        # all digits about once in a hundred commits (CI met 7200814989); 40 such characters never happen
        real = g("rev-parse", "HEAD")
        cli("add", "--repo", d, "--id", "KI-20", "--title", "a tint may be off", "--failure", "cosmetic", *base,
            "--lowest", "1.21.1", "--suspected", "--unverified", "not reproduced here", "--verify-by", "a client test")
        R = ("--repo", d)
        for evid, ok_, what in (("abcdef1234 never tinted it", False, "a sha that does not resolve"),
                                ("src/Tint.java:9 does not tint", False, "a path:line past the end of the file"),
                                ("NoSuchThingTest passes", False, "a test name no tree holds"),
                                (f"{real} never tinted it", True, "a sha that resolves"),
                                ("src/Tint.java:3 has no tint", True, "a path:line that exists"),
                                ("TintTest passes", True, "a test name in the tree")):
            rc, o = cli("disprove", *R, "KI-20", "--version", "1.21.1", "--kind", "no-regression", "--evidence", evid,
                        "--check")
            expect((rc == 0) == ok_ and (ok_ or "no citation" in o), f"--repo: {what} -> {'accepted' if ok_ else 'refused'}: "
                                                                      f"{rc} {o}")
        g("checkout", "-q", "-b", "elsewhere")
        pathlib.Path(d, "src/Other.java").write_text("class Other {}\n", encoding="utf-8")
        g("add", "src/Other.java"); g("commit", "-qm", "elsewhere"); g("checkout", "-q", "neoforge-1.21.1")
        dv = ("disprove", *R, "KI-20", "--version", "1.21.1", "--kind", "no-regression", "--evidence", "src/Other.java:1",
              "--check")
        r1, r2 = cli(*dv), cli(*dv, "--cite-ref", "neoforge-1.21.1")
        expect(r1[0] == 0 and r2[0] == 2, f"--cite-ref limits where a path:line is looked for: {r1} {r2}")
        # the plan issue says (suspected) on a suspected row only
        expect(sus({"suspected": True}) == " (suspected)" and sus({"id": "KI-4"}) == ""
               and sus({"confidence": SUSPECTED}) == " (suspected)", "the plan's marker")


def lowest_selfcheck(expect, cli):
    """LOWEST on a three-version fixture (the head 1.21.1, 1.21.4, 26.1.2): the pattern found below the ledger's
    lowest, a file unchanged below flagged, a set status trusted, a single-version fork with nothing below."""
    import shutil
    d = pathlib.Path(tempfile.mkdtemp(prefix="known-issues-lowest-"))
    try:
        g = lambda *a: subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                       "-c", "gc.auto=0", *a], capture_output=True, text=True, encoding="utf-8")
        g("init", "-q", "-b", "neoforge-1.21.1")
        src = d / "src" / "a"
        src.mkdir(parents=True)
        (src / "Defect.java").write_text("class Defect { void x() { goodCall(); } }\n", encoding="utf-8")
        (src / "Same.java").write_text("class Same {}\n", encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "head")
        for v in ("1.21.4", "26.1.2"):
            g("checkout", "-q", "-b", f"neoforge-{v}")
            (src / "Defect.java").write_text(f"class Defect {{ void x() {{ badCall(); }} }} // {v}\n", encoding="utf-8")
            g("add", "-A"); g("commit", "-qm", v)
        led = d / ".port" / LEDGER_NAME
        base = ["--repo", str(d), "--failure", "functional", "--visibility", "common", "--reach", "normal",
                "--workaround", "no", "--lowest", "26.1.2"]
        rc1, _ = cli("add", *base, "--id", "EXM-1", "--title", "the bad call", "--file", "src/a/Defect.java",
                     "--pattern", r"badCall\(\)")
        rc2, _ = cli("add", *base, "--id", "EXM-2", "--title", "the same file", "--file", "src/a/Same.java")
        rc3, _ = cli("add", *base, "--id", "EXM-3", "--title", "nothing recorded about where")
        rc4, _ = cli("add", *base, "--id", "EXM-4", "--title", "trusted below", "--file", "src/a/Defect.java",
                     "--pattern", "badCall", "--status", "26.1.2=open", "--status", "1.21.4=n/a")
        data = read_ledger(led)
        expect(rc1 == rc2 == rc3 == rc4 == 0 and find(data, "EXM-1")["pattern"] == r"badCall\(\)",
               f"add --pattern records the pattern: {rc1} {rc2} {rc3} {rc4}")
        refs = version_refs(d)
        expect(sorted(refs) == ["1.21.1", "1.21.4", "26.1.2"], f"the fork's version branches: {refs}")
        r1 = lowest_check(d, find(data, "EXM-1"), refs=refs)
        expect(r1["at"] == "26.1.2" and r1["found"] == ["1.21.4"] and r1["lowest"] == "1.21.4" and r1["how"] == "pattern"
               and lowest_note(r1) == "may be at 1.21.4 (unconfirmed: its pattern is there)",
               f"the pattern on 1.21.4 (not on the head) while the ledger says 26.1.2: a candidate, unconfirmed: {r1}")
        r2 = lowest_check(d, find(data, "EXM-2"), refs=refs)
        expect(not r2["found"] and r2["unchanged"] == ["1.21.1", "1.21.4"] and r2["lowest"] == "26.1.2"
               and lowest_note(r2).startswith("lowest may be lower (unchecked): 1.21.1, 1.21.4"),
               f"no pattern, the file byte-identical below: flagged, the fix stays: {r2}")
        r3 = lowest_check(d, find(data, "EXM-3"), refs=refs)
        expect(r3["how"] is None and r3["unchecked"] == ["1.21.1", "1.21.4"] and not lowest_note(r3),
               f"no files, no pattern: every version below unchecked, nothing claimed: {r3}")
        r4 = lowest_check(d, find(data, "EXM-4"), refs=refs)
        expect(r4["below"] == ["1.21.1"] and not r4["found"], f"a status the ledger sets (n/a) is trusted: {r4}")
        rc, o = cli("lowest", "--repo", str(d), "EXM-1", "EXM-2")
        expect(rc == 0 and "EXM-1\tat 26.1.2\tmay be at 1.21.4 (unconfirmed" in o and "lowest may be lower (unchecked)" in o,
               f"lowest prints one line per issue: {o}")
        rc, o = cli("lowest", "--repo", str(d), "EXM-3", "--pattern", "badCall", "--json")
        expect(rc == 0 and json.loads(o)[0]["found"] == ["1.21.4"], f"--pattern overrides the entry's: {o}")
        rc, o = cli("status", "--repo", str(d), "EXM-2", "--pattern", "class Same")
        expect(rc == 0 and find(read_ledger(led), "EXM-2")["pattern"] == "class Same", f"status --pattern: {rc} {o}")
        rc, o = cli("status", "--repo", str(d), "EXM-2")
        expect(rc == 2, f"status with nothing to change is refused: {rc} {o}")
        bad = json.loads(led.read_text(encoding="utf-8"))
        bad["issues"][0]["pattern"] = "two\nlines"
        try:
            validate(bad)
            expect(False, "a two-line pattern is refused")
        except Invalid:
            pass
        # a single-version fork: one branch, nothing below it
        g("checkout", "-q", "neoforge-1.21.1")
        for v in ("1.21.4", "26.1.2"):
            g("branch", "-q", "-D", f"neoforge-{v}")
        r5 = lowest_check(d, find(data, "EXM-1"), at="1.21.1")
        expect(r5["below"] == [] and not r5["found"] and r5["lowest"] == "1.21.1" and not lowest_note(r5),
               f"a single-version fork: nothing below its one version, nothing changes: {r5}")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def plan_untaken_check(expect, cli):
    """The first weekly-round dry run's findings: the head's untaken authors' code in the plan, the round's cascades
    when it is not taken, the lowest open version, the early start -- and a single-version fork's plan byte for byte."""
    import hashlib
    import shutil
    h = lambda x: hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()[:16]
    sv = {"repo": "o/solo", "week": "2026-10-20", "deadline": "2026-10-21T08:21-07:00",
          "deadline_text": "Wednesday 2026-10-21 at 08:21 America/Los_Angeles (PDT)", "owner": {"login": "someone"},
          "forks": [{"repo": "o/solo", "head": "neoforge-1.21.1", "role": "", "upstream": "https://example.invalid/s",
                     "upstream_branch": "main", "upstream_commit": "a" * 40, "head_commit": "b" * 40, "new_count": 2,
                     "new_commits": [{"sha": "1" * 40, "subject": "one"}, {"sha": "2" * 40, "subject": "two"}], "cascade": None,
                     "selection": [{"id": "KI-1", "severity": "S2", "lowest": "1.21.1", "lowest_open": "1.21.1",
                                    "why": "S2 within the budget of 3, lowest affected version first", "title": "a"}],
                     "candidates": [{"id": "KI-2", "severity": "S3", "lowest": "1.21.1", "lowest_open": "1.21.1", "title": "b"}],
                     "ledger_ids": ["KI-1", "KI-2"]}]}
    res = render_plan(json.loads(json.dumps(sv)))
    fr = read_plan({"number": 3, "body": res["body"]}, [], lambda w: True, "2026-10-21T16:00:00+00:00")
    sv0 = json.loads(json.dumps(sv))
    sv0["forks"][0].update(new_count=0, new_commits=[])
    # pinned: a single-version fork's plan issue and frozen input, byte for byte (#161 U3 changed the first on purpose:
    # with new commits its Decisions section shows the fetch step's trial merge, here "Could not preview", none recorded;
    # and on purpose again with promote-by-comment: the body ends with "After the round: promote what you played", the
    # frozen input unchanged)
    expect("Could not preview merging" in res["body"] and "Could not preview" not in render_plan(sv0)["body"]
           and (h(res), h(fr), h(render_plan(sv0))) == ("203729606498decb", "af5159d1b42a19c3", "c89dbadcd674ba25"),
           f"a single-version fork's plan and frozen input are unchanged: {(h(res), h(fr), h(render_plan(sv0)))}")
    # #356: a fork's own settings (`gates`, `standing_answers` in .github/weekly-plan.json) are shown in its plan; a fork
    # with none (above, pinned byte for byte) shows nothing new, and the frozen input reads the same either way
    on = json.loads(json.dumps(sv))
    on["forks"][0].update(gates="ci", standing_answers={"flaky_on_retry": True, "tooling_gap": True,
                                                        "s2_at_version": False})
    ron = render_plan(on)["body"]
    sec = ron.split("### How the round decides for this fork", 1)[-1].split("###", 1)[0]
    expect("### How the round decides for this fork" in ron and "Gate B's and Gate C's gate of record is the version's PR CI"
           in sec and "**Flaky on retry**" in sec and "**Tooling gap**" in sec and "S2 at the version" not in sec
           and "Records-only" not in sec
           and h(read_plan({"number": 3, "body": ron}, [], lambda w: True, "2026-10-21T16:00:00+00:00")) == h(fr)
           and settings_lines({"gates": "local", "standing_answers": {}}) == [],
           f"#356: the plan shows a fork's own settings, and only those it set: {sec}")
    pr_ = res["body"].split("## After the round: promote what you played", 1)
    expect(len(pr_) == 2 and DATA_BEGIN in pr_[1] and "comment `/promote` here" in pr_[1]
           and "`/promote 1.21.1 26.3`" in pr_[1] and "Only @someone may" in pr_[1],
           "the plan tells the owner to comment /promote after playing, and that only they may")
    # an OWNED fork's release bump: one line under the authors' box naming the version the take ships; a plan without
    # one is the pinned plan above, byte for byte, and what the round reads from the issue is unchanged
    vb_ = json.loads(json.dumps(sv))
    bump = {"file": "gradle.properties", "key": "mod_version", "head": "1.0.10", "upstream": "1.0.10", "to": "1.0.11"}
    rb_ = [render_plan(json.loads(json.dumps(dict(vb_, forks=[dict(vb_["forks"][0], version_bump=dict(bump, **x))]))))
           for x in ({}, {"upstream": "1.1.0", "to": None}, {"error": "no line"})]
    fb_ = read_plan({"number": 3, "body": rb_[0]["body"]}, [], lambda w: True, "2026-10-21T16:00:00+00:00")
    several = [dict(bump, file="alpha/gradle.properties", to="1.0.11"),
               dict(bump, file="zeta/gradle.properties", to=None, unchanged=True)]
    rs_ = render_plan(json.loads(json.dumps(dict(vb_, forks=[dict(vb_["forks"][0], version_bump=several)]))))["body"]
    fs_ = read_plan({"number": 3, "body": rs_}, [], lambda w: True, "2026-10-21T16:00:00+00:00")
    expect("moves `mod_version` in `alpha/gradle.properties` from `1.0.10` to `1.0.11`" in rs_
           and "`zeta/gradle.properties` stays `1.0.10`: the take changes nothing of that mod." in rs_ and h(fs_) == h(fr),
           f"several mods' bumps: a line each, the unchanged mod's says so; the frozen input unchanged")
    expect("Taking it ships version `1.0.11`: the round first moves `mod_version` in `gradle.properties` from `1.0.10` "
           "to `1.0.11` on `main`" in rb_[0]["body"] and "ships version `1.1.0`, which `main` already names" in rb_[1]["body"]
           and "could not read `mod_version`" in rb_[2]["body"] and h(fb_) == h(fr),
           f"the release bump's line: the version a take ships; the frozen input unchanged: {h(fb_)}")
    # B3: a suspected entry unresolved two weeks or more after its mark is marked, listed for the owner and puts
    # [decision needed] in the title; one in its first plan only says (suspected); what the round selects is unchanged
    s1 = json.loads(json.dumps(sv))
    s1["forks"][0]["candidates"][0]["suspected"] = True
    r1 = render_plan(json.loads(json.dumps(s1)))
    s1["forks"][0]["candidates"][0]["suspected_weeks"] = 2
    r2 = render_plan(s1)
    expect("`KI-2` b (suspected) --" in r1["body"] and not r1["decision_needed"] and "neither confirmed" not in r1["body"],
           f"a suspected entry in its first plans: (suspected) only: {r1['title']}")
    expect("`KI-2` b (suspected, unresolved for 2 weeks -- needs a decision) --" in r2["body"]
           and "**1 suspected entry neither confirmed nor disproved 2 or more weeks after its mark:** `KI-2`." in r2["body"]
           and r2["decision_needed"] and r2["title"].startswith("[decision needed] ")
           and plan_data(r2["body"])["forks"][0]["candidates"] == plan_data(r1["body"])["forks"][0]["candidates"] == ["KI-2"]
           and "- [ ] **S3** `KI-2`" in r2["body"],
           f"two weeks suspected: marked, listed, [decision needed]; still an unticked candidate: {r2['title']}")
    # its age from the ledger's git history: since the commit that marked it, a confirm in between restarting nothing
    # (it is no longer suspected) and a mark again counting from then
    d = pathlib.Path(tempfile.mkdtemp())
    try:
        led_ = d / ".port" / LEDGER_NAME
        led_.parent.mkdir()
        g = lambda *a, t=None: subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                               *a], capture_output=True, text=True, encoding="utf-8", check=True,
                                              env=dict(os.environ, **({"GIT_COMMITTER_DATE": f"@{t} +0000",
                                                                       "GIT_AUTHOR_DATE": f"@{t} +0000"} if t else {})))
        g("init", "-q", "-b", "neoforge-1.21.1")
        t0 = 1_790_000_000
        def put(conf, t):
            led_.write_text(json.dumps({"schema": 1, "issues": [
                {"id": i, **({"confidence": SUSPECTED} if c else {})} for i, c in conf.items()]}), encoding="utf-8")
            g("add", "-A"); g("commit", "-qm", "ledger", t=t)
        put({"KI-1": True, "KI-2": False}, t0)
        put({"KI-1": True, "KI-2": True, "KI-3": True}, t0 + 86400)
        put({"KI-1": True, "KI-2": True, "KI-3": False}, t0 + 2 * 86400)
        put({"KI-1": True, "KI-2": True, "KI-3": True}, t0 + 10 * 86400)
        got = suspected_since(d, "HEAD")
        expect(got == {"KI-1": t0, "KI-2": t0 + 86400, "KI-3": t0 + 10 * 86400},
               f"suspected since: the first commit of its unbroken run: {got}")
        iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat()
        expect([suspected_weeks(t0, iso(t0 + x * 86400)) for x in (0, 6, 7, 8, 13, 15)] == [1, 1, 1, 2, 2, 3]
               and suspected_weeks(t0, iso(t0 - 86400)) == 1, "1 in its first week, one more a week")
        expect(suspected_since(d, "no-such-ref") == {}, "git cannot say: nothing")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    dec = {"id": "d1e2f3a4b5c6", "file": "src/main/java/com/example/mod/A.java", "versions": ["1.21.4", "1.21.5"],
           "escalate": True, "choice": "keep", "reasoning": "over the budget."}
    dflt = {"id": "a1b2c3d4e5f6", "file": "src/main/java/com/example/mod/B.java", "versions": ["1.21.4"],
            "escalate": False, "choice": "patch", "reasoning": "the authors' fix."}
    un = [{"sha": "f" * 40, "subject": "Merge the authors' 2.0", "merge": True, "versions": ["1.21.3", "1.21.4", "1.21.5"]},
          {"sha": "e" * 40, "subject": "authors: 2.0", "merge": False, "versions": ["1.21.3", "1.21.4", "1.21.5"]}]
    vb = {"repo": "o/lib", "week": "2026-10-20", "deadline": "2026-10-21T08:21-07:00",
          "deadline_text": "Wednesday 2026-10-21 at 08:21 America/Los_Angeles (PDT)", "owner": {"login": "someone"},
          "forks": [{"repo": "o/lib", "head": "neoforge-1.21.1", "role": "library", "upstream": "https://example.invalid/a",
                     "upstream_branch": "main", "upstream_commit": "c" * 40, "head_commit": "d" * 40, "new_count": 0,
                     "untaken": un, "base_version": "1.21.1",
                     "cascade": {"range": "neoforge-1.21.1..1.21.5", "plan": {"mechanical": [], "decisions": [dec, dflt]}},
                     "selection": [{"id": "KI-3", "severity": "S1", "lowest": "1.21.1", "lowest_open": "1.21.4",
                                    "why": "S1: always taken", "title": "a crash"},
                                   {"id": "KI-4", "severity": "S1", "lowest": "1.21.1", "lowest_open": "1.21.1",
                                    "why": "S1: always taken", "title": "a kick"}],
                     "candidates": [{"id": "KI-5", "severity": "S3", "lowest": "1.21.1", "lowest_open": "26.3", "title": "c"}],
                     "ledger_ids": ["KI-3", "KI-4", "KI-5"]}]}
    b = render_plan(vb)["body"]
    expect("- [x] Take the authors' code the head already has this round <!-- authors:o/lib default -->" in b
           and "No new commits from the authors upstream" in b and "is ahead of the version branches" in b
           and "- `ffffffffffff` Merge the authors' 2.0 (a merge of the authors' branch) -- not in 1.21.3, 1.21.4, 1.21.5" in b
           and "- `eeeeeeeeeeee` authors: 2.0 -- not in" in b and "Unticked, no version takes it this week" in b
           and "No new commits from the authors: the head has" not in b,
           f"the head's untaken authors' code: listed with its own box (default ticked, as for new commits): {b}")
    expect("`KI-3` a crash -- lowest open 1.21.4 (first affected 1.21.1);" in b and "`KI-4` a kick -- lowest 1.21.1;" in b
           and "`KI-5` c -- lowest open 26.3 (first affected 1.21.1);" in b,
           "each issue shows its lowest open version when the first affected one is fixed already")
    expect("they apply only with the box above ticked" in b, "the cascade decisions are the head cascade's: conditional on the box")
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)

        def freeze(body, *extra):
            (d / "fx.json").write_text(json.dumps({"issue": {"number": 9, "body": body}, "comments": []}), encoding="utf-8")
            for x in ("frozen.json", "dec"):
                shutil.rmtree(d / x, ignore_errors=True) if x == "dec" else (d / x).unlink(missing_ok=True)
            rc, o = cli("read-plan", "--issue", "9", "--slug", "o/lib", "--owner", "someone", "--from-json", str(d / "fx.json"),
                        "--out", str(d / "frozen.json"), "--decisions-dir", str(d / "dec"), *extra)
            fr = json.loads((d / "frozen.json").read_text(encoding="utf-8")) if rc == 0 else {}
            return rc, o, fr, (fr.get("forks") or [{}])[0]
        late = ("--clock", "2026-10-21T16:00:00+00:00")
        rc, o, fr, f = freeze(b, *late)
        fx = {x["id"]: x for x in f.get("fixes", [])}
        expect(rc == 0 and f.get("take_authors") is True and f.get("head_cascade") is True
               and len(f.get("cascade", {}).get("decisions", [])) == 2 and (d / "dec" / "o__lib.decisions.json").is_file()
               and fx.get("KI-3", {}).get("cascade", "").endswith(" 1.21.4..1.21.5")
               and fx.get("KI-4", {}).get("cascade", "").endswith(" neoforge-1.21.1..1.21.5") and "early_start" not in fr,
               f"ticked: the authors' code is taken, the head cascade runs with its decisions; each fix at its lowest open "
               f"version: {f} {o}")
        expect(f.get("take_authors_by", "").startswith("default") and "take_authors true -- default" in o,
               f"read-plan says a ticked box is the plan's default: {f.get('take_authors_by')} {o}")
        rc, o, fr, f = freeze(b.replace("- [x] Take the authors' code", "- [ ] Take the authors' code"), *late)
        fx = {x["id"]: x for x in f.get("fixes", [])}
        expect(f.get("take_authors_by", "").startswith("owner") and "take_authors false -- owner" in o,
               f"read-plan says the owner unticked the authors' box: {f.get('take_authors_by')} {o}")
        expect(rc == 0 and f.get("take_authors") is False and f.get("head_cascade") is False
               and f.get("cascade", {}).get("decisions") == [] and f["cascade"].get("not_applied") == ["d1e2f3a4b5c6", "a1b2c3d4e5f6"]
               and not (d / "dec" / "o__lib.decisions.json").exists() and "no head cascade" in o
               and fx.get("KI-3", {}).get("at") == "1.21.4" and fx["KI-3"]["cascade"].endswith(" 1.21.4..1.21.5")
               and fx.get("KI-4", {}).get("cascade", "").endswith(" neoforge-1.21.1..1.21.5 --port-ref fix/KI-4"),
               f"unticked: no head cascade, no decision applies, no decisions file; the fixes cascade from their lowest open "
               f"version (the head's version through a fix branch, --port-ref): {f} {o}")
        early = ("--clock", "2026-10-20T18:00:00+00:00")
        rc, o, fr, f = freeze(b, *early)
        es = fr.get("early_start") or {}
        expect(rc == 0 and "WARNING frozen 21h21m before the plan's deadline" in o and "24 hours apart" in o and "--now" in o
               and es.get("requested") is False and es.get("before_deadline") == "21h21m",
               f"read-plan before the deadline warns and records the early freeze: {es} {o}")
        rc, o, fr, f = freeze(b, *early, "--now")
        es = fr.get("early_start") or {}
        expect(rc == 0 and "WARNING" not in o and "early start the owner asked for" in o and es.get("requested") is True
               and es.get("deadline") == "2026-10-21T08:21-07:00",
               f"read-plan --now: the owner's early start, recorded in frozen.json: {es} {o}")


def plan_check(expect, cli):
    """render-plan / read-plan / render-ports on invented data: no network, no git beyond one tiny repo."""
    import shlex
    dec = {"id": "d1e2f3a4b5c6", "file": "src/main/java/com/example/mod/A.java", "versions": ["1.21.4", "1.21.5"],
           "escalate": True, "choice": "keep", "reasoning": "over the budget."}
    dflt = {"id": "a1b2c3d4e5f6", "file": "src/main/java/com/example/mod/B.java", "versions": ["1.21.4"],
            "escalate": False, "choice": "take", "reasoning": "the authors' fix."}
    sel = [{"id": "KI-1", "severity": "S1", "lowest": "1.21.4", "why": "S1: always taken", "title": "a crash | on load"}]
    inp = {"repo": "o/lib", "week": "2026-10-20", "deadline": "2026-10-21T08:21-07:00",
           "deadline_text": "Wednesday 2026-10-21 at 08:21 America/Los_Angeles (PDT)", "owner": {"team": "o/maintainers"},
           "forks": [{"repo": "o/lib", "head": "neoforge-1.21.1", "role": "library", "upstream": "https://example.invalid/a",
                      "upstream_branch": "main", "upstream_commit": "c" * 40, "head_commit": "d" * 40, "new_count": 0,
                      "cascade": {"range": "neoforge-1.21.1..1.21.5", "plan": {"mechanical": [{}], "decisions": [dec, dflt]}},
                      "selection": sel, "candidates": [{"id": "KI-2", "severity": "S2", "lowest": "1.21.5", "title": "t"}],
                      "ledger_ids": ["KI-1", "KI-2", "KI-3"]},
                     {"repo": "o/dep", "head": "neoforge-1.21.1", "role": "dependent", "upstream": "https://example.invalid/b",
                      "upstream_branch": "dev", "upstream_commit": "e" * 40, "new_count": 25,
                      "new_commits": [{"sha": f"{n:040x}", "subject": f"change {n}"} for n in range(25)], "cascade": None,
                      "selection": [], "candidates": [{"id": "KI-1", "severity": "S3", "lowest": "1.21.1", "title": "u"}]}]}
    res = render_plan(inp)
    b = res["body"]
    # "New in the ledger since the last plan": a plan with nothing new is byte-identical; a new entry is listed
    import copy
    inp_n = copy.deepcopy(inp)
    inp_n["forks"][0]["ledger_entries"] = [{"id": i, "severity": "S3", "title": f"t{i}", "lowest": "1.21.4",
                                            "status": {"1.21.4": "open"}} for i in ("KI-1", "KI-2", "KI-3")]
    inp_n["last_plan"] = {"issue": 5, "ids": {"o/lib": ["KI-1", "KI-2", "KI-3"], "o/dep": []}}
    expect(render_plan(inp_n)["body"] == b, "a plan with no new ledger entry is byte-identical")
    inp_n["last_plan"]["ids"]["o/lib"] = ["KI-1", "KI-2"]
    bn = render_plan(inp_n)["body"]
    expect("### New in the ledger since the last plan (#5)" in bn and "- `KI-3` **S3** tKI-3 (lowest 1.21.4; 1.21.4 open)"
           in bn and bn.count("New in the ledger") == 1, f"a new ledger entry is listed under its fork: {bn}")
    expect(res["title"].startswith("[decision needed] Weekly plan 2026-10-20") and res["decision_needed"],
           f"an escalated decision: the title starts [decision needed]: {res['title']}")
    expect(b.split("\n")[1].startswith("**Deadline: the round starts Wednesday 2026-10-21") and "defaults below apply" in
           b.split("\n")[1] and "@o/maintainers" in b, "the deadline line first, then the owner (a team) @mentioned")
    expect("- [x] **S1** `o/lib:KI-1` a crash \\| on load" in b and "- [ ] **S3** `o/dep:KI-1`" in b
           and "`/decide d1e2f3a4b5c6 <choice>`" in b and "`a1b2c3d4e5f6`" in b and "- ... and 5 more" in b
           and "<!-- authors:o/dep default -->" in b and "authors:o/lib" not in b and "single-version fork" in b,
           f"checkboxes pre-ticked for the defaults, ids two forks share qualified, decisions, commits: {b}")
    ok_users = {"owner-member", "writer"}
    cm = lambda n, who, text: {"id": n, "created_at": f"2026-10-20T1{n}:00:00Z", "user": {"login": who}, "body": text}
    ticked = b.replace("- [ ] **S2** `KI-2`", "- [x] **S2** `KI-2`").replace("- [x] Take the authors' new commits this "
                                                                            "round <!-- authors:o/dep", "- [ ] Take the "
                                                                            "authors' new commits this round <!-- authors:o/dep")
    fx = {"issue": {"number": 7, "body": ticked}, "permissions": {"writer": "write", "passerby": "read"},
          "teams": {"o/maintainers": ["owner-member"]},
          "comments": [cm(1, "passerby", "/decide d1e2f3a4b5c6 take"),
                       cm(2, "owner-member", "please\n/decide d1e2f3a4b5c6 take they fixed it\n/grade KI-1 S2"),
                       cm(3, "writer", "/grade o/lib:KI-1 s2 seen once\n/decide d1e2f3a4b5c6 maybe\n/grade KI-9 S1"),
                       cm(4, BOT, "/decide d1e2f3a4b5c6 keep")]}
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        (d / "fx.json").write_text(json.dumps(fx), encoding="utf-8")
        rc, o = cli("read-plan", "--issue", "7", "--slug", "o/lib", "--from-json", str(d / "fx.json"), "--out",
                    str(d / "frozen.json"), "--decisions-dir", str(d / "dec"))
        fr = json.loads((d / "frozen.json").read_text(encoding="utf-8")) if rc == 0 else {}
        lib = (fr.get("forks") or [{}])[0]
        dep = (fr.get("forks") or [{}, {}])[1]
        expect(rc == 0 and lib.get("selected") == ["KI-1", "KI-2"] and lib.get("added") == ["KI-2"] and dep.get("selected") == []
               and dep.get("take_authors") is False and lib.get("take_authors") is False, f"read-plan: the ticks: {o} {fr}")
        d1 = [x for x in fr.get("decisions", []) if x["id"] == "d1e2f3a4b5c6"]
        d2 = [x for x in fr.get("decisions", []) if x["id"] == "a1b2c3d4e5f6"]
        expect(d1 and d1[0]["choice"] == "take" and d1[0]["by"] == "owner-member" and d1[0]["reason"] == "they fixed it"
               and d2 and d2[0]["choice"] == "take" and d2[0]["by"] == "default",
               f"/decide from a member of the owner team counts; no answer keeps the default: {fr.get('decisions')}")
        expect(valid_choice("keep") and valid_choice("deferred:examplespells") and valid_choice("deferred:curse.maven:x-1")
               and not valid_choice("deferred:") and not valid_choice("deferred:$(x)") and not valid_choice("maybe"),
               "a decision answer: take/keep/patch/content or deferred:<dependency>, nothing with shell syntax")
        expect([(g["id"], g["severity"], g["by"]) for g in fr.get("grades", [])] == [("KI-1", "S2", "writer")],
               f"/grade: an id two forks share needs <owner/repo>:, a writer's counts: {fr.get('grades')}")
        why = sorted(x["why"].split(":")[0].split(" ")[0] for x in fr.get("ignored", []))
        expect(len(fr.get("ignored", [])) == 4 and any(x["by"] == "passerby" and "write access" in x["why"]
                                                        for x in fr["ignored"]), f"drive-by and bad replies ignored: {fr.get('ignored')} {why}")
        df = d / "dec" / "o__lib.decisions.json"
        got = json.loads(df.read_text(encoding="utf-8")) if df.is_file() else {}
        expect(got.get("range") == "neoforge-1.21.1..1.21.5" and [x["choice"] for x in got.get("decisions", [])] ==
               ["take", "take"] and not (d / "dec" / "o__dep.decisions.json").exists(),
               f"--decisions-dir: one cascade --apply-decisions file per version-branch fork: {got}")
        # the shared library (a version-branch fork only): the sync preview, the reconcile list, an adopt box NOT ticked
        # by default, the ahead marks; a ticked box comes back as the fork's `adopt`; the single-version fork gets none
        inp3 = json.loads(json.dumps(inp))
        inp3["forks"][0]["shared"] = {
            "versions": {"1.21.4": {"changes": 2, "reconcile": []},
                         "1.21.5": {"changes": 0, "reconcile": ["src/main/java/com/example/mod/mv/Gl.java"]}},
            "adopt": [{"id": "A0123456789", "version": "1.21.5", "kind": "helper", "path": "src/main/java/com/example/mod/mv/Gl.java",
                       "helper": "Gl", "library": "1.21.5", "same": False, "ahead": True},
                      {"id": "Abcdef01234", "version": "1.21.4", "kind": "row", "path": ".port/1.21.4/renames.tsv",
                       "row": "a.B\tc.B", "library": "1.21.4", "same": True}],
            "ahead": [{"version": "1.21.5", "path": "src/main/java/com/example/mod/mv/Gl.java", "line": 1, "text": "a faster draw"}]}
        b3 = render_plan(inp3)["body"]
        sec = b3.split("### Adopt MMVU's shared code", 1)[-1].split("###", 1)[0]
        expect(b3.count("### Adopt MMVU's shared code") == 1 and "1 version(s) take MMVU's newer shared tables or helpers (1.21.4)" in sec
               and "Gl.java at 1.21.5" in sec and "- [ ] " in sec and "- [x]" not in sec
               and "<!-- adopt:o/lib:A0123456789 candidate -->" in sec and "harvest it first" in sec
               and "a faster draw" in sec and b3.replace(sec, "").count("Adopt MMVU") == 1
               and "### Adopt" not in b and render_plan(inp)["body"] == b,
               f"render-plan: the shared-library section of the version-branch fork only, its boxes unticked: {sec}")
        fr3 = read_plan({"number": 7, "body": b3.replace("- [ ] src/main/java/com/example/mod/mv/Gl.java", "- [x] src/main/java/com/example/mod/mv/Gl.java")
                         .replace("- [ ] src/main/java/com/example/mod/mv/Gl\\.java", "- [x] src/main/java/com/example/mod/mv/Gl\\.java")},
                        [], lambda u: True, "t")
        l3, d3 = fr3["forks"][0], fr3["forks"][1]
        expect(l3.get("adopt") == ["A0123456789"] and l3.get("adopt_ticks") == {"A0123456789": True, "Abcdef01234": False}
               and "adopt" not in d3 and "adopt" not in read_plan({"number": 7, "body": b}, [], lambda u: True, "t")["forks"][0],
               f"read-plan: the ticked adopt box only; no adopt key without the section: {l3.get('adopt_ticks')} {sec}")
        # a marked copy MMVU has harvested (equal apart from its marker lines): no "harvest it first", said as harvested
        inp4 = json.loads(json.dumps(inp3))
        inp4["forks"][0]["shared"]["adopt"][0].update(ahead=False, marked_same=True)
        inp4["forks"][0]["shared"]["ahead"] = []
        sec4 = render_plan(inp4)["body"].split("### Adopt MMVU's shared code", 1)[-1].split("###", 1)[0]
        expect("byte-identical apart from its marker lines: MMVU has harvested it" in sec4 and "harvest it first" not in sec4
               and "Marked ahead of MMVU" not in sec4, f"render-plan: a harvested marked copy is adoptable as it is: {sec4}")
        # dependency updates (every kind of fork): ticked by default, unticked with the reason; ticks read back
        du_lib = {"checked": 3, "rows": [
            {"id": "D1", "mc": "1.21.1", "ga": "maven.modrinth:viewer", "from": "maven.modrinth:viewer:a1",
             "to": "maven.modrinth:viewer:a2", "from_name": "1.1", "to_name": "1.2", "channel": "release", "default": True, "why": ""},
            {"id": "D2", "mc": "1.21.4", "ga": "curse.maven:extra-333", "from": "curse.maven:extra-333:5",
             "to": "curse.maven:extra-333:9", "from_name": "x-2.0", "to_name": "x-3.0-beta", "channel": "beta", "default": False,
             "why": "a beta; a major-version jump (x-2.0 -> x-3.0-beta)"}],
            "unchecked": [{"mc": "1.21.5", "ga": "maven.modrinth:down", "coord": "maven.modrinth:down:z", "why": "HTTP Error 503"}]}
        inp2 = json.loads(json.dumps(inp))
        inp2["forks"][0]["dep_updates"] = du_lib
        inp2["forks"][1]["dep_updates"] = {"checked": 2, "rows": [], "unchecked": []}
        b2 = render_plan(inp2)["body"]
        expect("### Dependency updates" in b2 and "- [x] `maven.modrinth:viewer` at 1.21.1: `maven.modrinth:viewer:a1` -> "
               "`maven.modrinth:viewer:a2` (1.1 -> 1.2, release) <!-- dep:o/lib:D1 default -->" in b2
               and "- [ ] `curse.maven:extra-333` at 1.21.4" in b2 and "not ticked by default: a beta; a major-version jump" in b2
               and "<!-- dep:o/lib:D2 candidate -->" in b2 and "`maven.modrinth:down` at 1.21.5 (`maven.modrinth:down:z`): HTTP Error 503" in b2
               and "on its newest compatible build (2 checked)" in b2 and "### Dependency updates" not in b,
               f"render-plan: the dependency section per fork, defaults and reasons, the unchecked listed: {b2}")
        b3 = b2.replace("- [x] `maven.modrinth:viewer`", "- [ ] `maven.modrinth:viewer`").replace("- [ ] `curse.maven:extra-333`",
                                                                                                  "- [x] `curse.maven:extra-333`")
        for body, want in ((b2, ["D1"]), (b3, ["D2"])):
            fr2 = read_plan({"number": 8, "body": body}, [], lambda u: True, "t")
            l2, d2_ = fr2["forks"][0], fr2["forks"][1]
            expect([x["id"] for x in l2.get("dep_bumps", [])] == want and d2_.get("dep_bumps") == []
                   and all(f"--bump {x['ga']}={x['to']}" in x["command"] and f"--target {x['mc']}" in x["command"]
                           for x in l2["dep_bumps"]) and len(l2.get("dep_ticks", {})) == 2,
                   f"read-plan: the ticked dependency bumps, each with its command: {l2.get('dep_bumps')} {l2.get('dep_kept')}")
        # a mod off at a version until upstream builds exist (tools/rung-off.py, #365): a ready one is a "turn back on"
        # box, ticked by default, whose command is rung-off.py on; a waiting one is a plain line naming what it waits on
        rung_inp = json.loads(json.dumps(inp2))
        rung_inp["forks"][1]["dep_updates"] = {"checked": 0, "unchecked": [], "rows": [
            {"id": "R1", "mc": "26.3", "ga": "mods-off:examplezeta", "from": "off", "to": "on", "rung": True,
             "from_name": "off", "to_name": "modrinth:some-pack@datapack 2.0", "channel": "release", "default": True,
             "why": ""}], "off": [{"mc": "26.3", "mod": "examplealpha", "status": "waiting",
                                   "missing": ["modrinth:other-pack@datapack"], "error": None, "reason": "no build yet"}]}
        br_ = render_plan(rung_inp)["body"]
        expect("- [x] **turn back on** `examplezeta` at 26.3: every artefact it waited on has a 26.3 build now (`modrinth:some-pack@datapack 2.0`)" in br_
               and "<!-- dep:o/dep:R1 default -->" in br_ and "**Off until upstream builds**" in br_
               and "- `examplealpha` at 26.3: waiting for a build of `modrinth:other-pack@datapack` (no build yet)" in br_,
               f"render-plan: the rung box and the still-off line: {br_}")
        rb_ = read_plan({"number": 9, "body": br_}, [], lambda u: True, "t")["forks"][1].get("dep_bumps") or []
        expect([x["id"] for x in rb_] == ["R1"] and rb_[0]["command"].startswith("python3 mmvu/tools/rung-off.py on --repo ")
               and rb_[0]["command"].endswith("--target 26.3 --mod examplezeta") and "layer-deps" not in rb_[0]["command"],
               f"read-plan: the ticked rung, with rung-off.py on as its command: {rb_}")
        rb2 = read_plan({"number": 9, "body": br_.replace("- [x] **turn back on**", "- [ ] **turn back on**")}, [],
                        lambda u: True, "t")["forks"][1].get("dep_bumps")
        expect(rb2 == [], f"read-plan: unticked, the mod stays off: {rb2}")
        # a bump whose build needs a newer NeoForge (layer-deps.py bump_requirements): the box says so and the one
        # command moves both; a NeoForge value with shell syntax is never carried into the command
        neo_inp = json.loads(json.dumps(inp2))
        neo_inp["forks"][0]["dep_updates"]["rows"][0].update(
            neo={"from": "21.1.1", "needs": "21.1.9", "to": "21.1.20"}, requires=["examplelib [2.0,)"])
        b5 = render_plan(neo_inp)["body"]
        fr5 = read_plan({"number": 10, "body": b5}, [], lambda u: True, "t")["forks"][0]
        expect("needs NeoForge `21.1.9` (the branch has `21.1.1`): ticked, it also moves NeoForge to `21.1.20`" in b5
               and "requires examplelib [2.0,)" in b5
               and fr5["dep_bumps"][0]["command"].endswith("--neoforge 21.1.20"),
               f"a bump's NeoForge need: in the box and in its command: {fr5.get('dep_bumps')}")
        neo_inp["forks"][0]["dep_updates"]["rows"][0]["neo"]["to"] = "21.1.20;$(x)"
        fr6 = read_plan({"number": 11, "body": render_plan(neo_inp)["body"]}, [], lambda u: True, "t")["forks"][0]
        expect("--neoforge" not in fr6["dep_bumps"][0]["command"] and "$(x)" not in fr6["dep_bumps"][0]["command"],
               f"an unsafe NeoForge value is never put in a command: {fr6['dep_bumps']}")
        # review S2 (security): registry text cannot open a code span or a mention, and a coordinate with shell syntax
        # is never a bump; every command is quoted
        bad_inp = json.loads(json.dumps(inp2))
        bad_inp["forks"][0]["dep_updates"]["rows"] = [dict(du_lib["rows"][0], from_name="`@someone` $(x)"),
                                                     dict(du_lib["rows"][0], id="D2", to="maven.modrinth:viewer:$(touch x)")]
        b4 = render_plan(bad_inp)["body"]
        fr4 = read_plan({"number": 9, "body": b4}, [], lambda u: True, "t")["forks"][0]
        expect("\\`&#64;someone\\` $(x)" in b4 and "`@someone`" not in b4 and "$(touch x)" not in b4.split("<!-- weekly-plan:data")[0]
               and [x["id"] for x in fr4.get("dep_bumps", [])] == ["D1"]
               and shlex.split(fr4["dep_bumps"][0]["command"])[-1] == "maven.modrinth:viewer=maven.modrinth:viewer:a2",
               f"registry text escaped, an unsafe coordinate never a bump, the command quoted: {b4} {fr4}")
        # production / dev-only: a required bump and every restore under Production, an extra or unnamed compileOnly /
        # runtimeOnly one (build-only) in a collapsed Dev-only block, the could-not-check list collapsed; the boxes and
        # their default ticks as before, and a box ticked inside <details> read back by read-plan
        seg = json.loads(json.dumps(inp2))
        r0 = du_lib["rows"]
        seg["forks"][0]["dep_updates"]["rows"] = [
            dict(r0[0], role="required"), dict(r0[1], role="extra"),
            dict(r0[0], id="D3", ga="maven.modrinth:devmod", **{"from": "maven.modrinth:devmod:a1"}, to="maven.modrinth:devmod:a2",
                 role="build-only"),
            dict(r0[1], id="D4", ga="curse.maven:gone-444", **{"from": "curse.maven:gone-444:1"}, to="curse.maven:gone-444:2",
                 restore=True, role="extra", from_name="dropped")]
        b5 = render_plan(seg)["body"]
        sec = b5[b5.index("### Dependency updates"):]
        sec = sec[:sec.index("\n### ", 5)]
        prod_, rest_ = sec.split("<details><summary>2 dev-only dependency bumps (1 ticked): not shipped to players</summary>")
        dev_, un_ = rest_.split("</details>", 1)
        expect("**Production (players install these)**:" in prod_ and "<!-- dep:o/lib:D1 default -->" in prod_
               and "**restore** `curse.maven:gone-444`" in prod_ and "<!-- dep:o/lib:D4 candidate -->" in prod_
               and "- [ ] `curse.maven:extra-333`" in dev_ and "- [x] `maven.modrinth:devmod`" in dev_
               and "dep:o/lib:D1 " not in dev_ and "D4" not in dev_
               and "<details><summary>Could not check 1 pin (the round leaves it as it is)</summary>" in un_
               and "`maven.modrinth:down` at 1.21.5" in un_ and un_.rstrip().endswith("</details>"),
               f"render-plan: Production first (required, restore), Dev-only and could-not-check collapsed: {sec}")
        fr5 = read_plan({"number": 10, "body": b5}, [], lambda u: True, "t")["forks"][0]
        b6 = b5.replace("- [ ] `curse.maven:extra-333`", "- [x] `curse.maven:extra-333`")
        fr6 = read_plan({"number": 11, "body": b6}, [], lambda u: True, "t")["forks"][0]
        expect(sorted(x["id"] for x in fr5.get("dep_bumps", [])) == ["D1", "D3"]
               and sorted(x["id"] for x in fr6.get("dep_bumps", [])) == ["D1", "D2", "D3"]
               and fr6["dep_ticks"]["1.21.4 curse.maven:extra-333 curse.maven:extra-333:9"] is True,
               f"read-plan: the default ticks unchanged, and a dev-only box ticked inside <details> read back: "
               f"{fr5.get('dep_bumps')} {fr6.get('dep_bumps')}")
        expect("dev-only dependency bump" not in b2
               and "**Production (players install these)**:" in b2,
               "rows with no role (an older plan input) are all Production, as fail-closed")
        expect("dep_bumps" not in json.loads(json.dumps(read_plan({"number": 7, "body": b}, [], lambda u: True, "t")))["forks"][0],
               "a plan without the dependency section reads back as before")
        fx2 = dict(fx, issue={"number": 7, "body": "no plan here"})
        (d / "fx2.json").write_text(json.dumps(fx2), encoding="utf-8")
        expect(cli("read-plan", "--issue", "7", "--slug", "o/lib", "--from-json", str(d / "fx2.json"))[0] == 2,
               "an issue that is not a plan exits 2")
        (d / "fx3.json").write_text(json.dumps(dict(fx, open=[])), encoding="utf-8")
        rc, o = cli("read-plan", "--latest", "--slug", "o/lib", "--from-json", str(d / "fx3.json"))
        expect(rc == 2 and "no open weekly plan issue" in o, f"--latest with none open stops: {o}")
        # the README Ports block: rows from the tags and the releases, only the marked block ever changes
        g = lambda *a: subprocess.run(["git", "-C", str(d / "r"), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                       *a], capture_output=True, text=True, encoding="utf-8", check=True)
        (d / "r").mkdir()
        g("init", "-q", "-b", "neoforge-1.21.1")
        (d / "r/gradle.properties").write_text("minecraft_version=1.21.1\n", encoding="utf-8")
        g("add", "-A"); g("commit", "-qm", "port")
        for t in ("examplemod-1.0-mc1.21.1", "examplemod-1.1-mc1.21.1", "examplemod-1.1-mc1.21.10", "examplemod-1.1-mc1.21.4-r2"):
            g("tag", t)
        rel = [{"tag_name": "examplemod-1.0-mc1.21.1", "prerelease": False, "published_at": "2026-01-01"},
               {"tag_name": "examplemod-1.1-mc1.21.1", "prerelease": True, "published_at": "2026-02-01"},
               {"tag_name": "examplemod-1.2-mc1.21.1", "draft": True, "published_at": "2026-03-01"}]
        rows = ports_rows(d / "r", "neoforge-1.21.1", rel, lambda v: [] if v == "1.21.4" else ["no Gate C"],
                          lambda repo: {"1.21.5": "x", "1.21.4": "y"})
        expect(rows == [("1.21.1", "neoforge-1.21.1", "examplemod-1.1-mc1.21.1", "pre-release", "head"),
                        ("1.21.4", "neoforge-1.21.4", None, None, "done"),
                        ("1.21.5", "neoforge-1.21.5", None, None, "not done")], f"rows from the releases: {rows}")
        rows = ports_rows(d / "r", "neoforge-1.21.1", None, None, lambda repo: {"1.21.4": "y"})
        expect(rows[1][2:4] == ("examplemod-1.1-mc1.21.4-r2", "tag") and rows[1][4] == "-", f"rows from the tags: {rows}")
        block = ports_block(rows, "o/lib", "neoforge-1.21.1", 3)
        expect(block.startswith(PORTS_BEGIN) and block.endswith(PORTS_END + "\n")
               and "](https://github.com/o/lib/blob/neoforge-1.21.1/.port/KNOWN-ISSUES.json)" in block
               and "(https://github.com/o/lib/issues/3)" in block, f"the block: {block}")
        authors = "# Example mod\r\n\r\nThe authors' text.\r\n"
        once = put_block(authors, block)
        twice = put_block(once.replace("1.21.4", "1.21.9"), block)
        mid = "Intro\n" + block + "Outro\n"
        expect(once.startswith(authors) and twice == once and put_block(mid, block.replace("Ports", "P")) ==
               "Intro\n" + block.replace("Ports", "P") + "Outro\n", "only the text between the markers ever changes")
        try:
            put_block("x\n" + PORTS_BEGIN + "\n", block); expect(False, "a README with one marker is refused")
        except Invalid:
            pass
        (d / "r/README.md").write_bytes(authors.encode("utf-8"))
        rc, o = cli("render-ports", "--repo", str(d / "r"), "--head", "neoforge-1.21.1", "--slug", "o/lib", "--write", "--no-done")
        txt = (d / "r/README.md").read_bytes().decode("utf-8")
        expect(rc == 0 and txt.startswith(authors) and PORTS_END in txt, f"render-ports --write keeps the CRLF text: {o}")
        rc, o = cli("render-ports", "--repo", str(d / "r"), "--head", "neoforge-1.21.1", "--slug", "o/lib", "--write", "--no-done")
        expect(rc == 0 and "unchanged" in o, f"a second write changes nothing: {o}")


if __name__ == "__main__":
    sys.exit(main())
