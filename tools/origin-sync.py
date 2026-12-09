#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Are a fork clone's local branches what origin has? Fetch origin, fast-forward a branch strictly behind it, refuse
one that has diverged -- never a reset, never a force.

    python3 tools/origin-sync.py --self-check

A library, no command of its own: tools/port-sync.py runs it on the port branch before it merges the authors' code
(every kind of fork), and tools/fork-branches.py's cascade runs it on the branches it reads (version-branch forks). A
stale local branch (a PR merged on origin, the clone not pulled) gives a merge a wrong merge base. Standard library only.
"""
import pathlib, re, subprocess, sys, tempfile


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, encoding="utf-8",
                          errors="surrogateescape")


def branch_worktrees(repo):
    """{branch name: worktree path} of every checkout (the main one included) that has a branch checked out."""
    out, cur = {}, None
    for ln in git(repo, "worktree", "list", "--porcelain").stdout.splitlines():
        if ln.startswith("worktree "):
            cur = ln[len("worktree "):]
        elif ln.startswith("branch refs/heads/") and cur:
            out[ln[len("branch refs/heads/"):]] = cur
    return out


ROUND_STATE_PATH = ".port/ROUND-STATE.json"
ROUND_SUFFIX = "(keep-current round)"       # the subject every commit the round's driver makes ends with


def records_only_path(path):
    """A records-only file of the round (the one definition; round.py's records_only_path is this): the ledger, the
    README (its Ports block), a .port/ Markdown record, a generated Port CI workflow, the round's state."""
    return bool(re.match(r"^\.port/(?:[^/]+/)*[^/]+\.md$", path) or re.match(r"^\.port/(?:[^/]+/)?KNOWN-ISSUES\.json$", path)
                or path in ("README.md", ROUND_STATE_PATH) or re.match(r"^\.github/workflows/port-ci(?:-[\w.-]+)?\.yml$", path))


def records_commit(repo, sha):
    """#418: is this commit only the round's records? Every file records-only, or the driver's own commit (its subject
    ends ROUND_SUFFIX) changing only .port/ (a freeze moved in branch.properties). A fixer's commit -- a held-back
    release fix to a gate input, say -- is neither, so a divergence that holds one is still refused."""
    files = [f for f in git(repo, "show", "--format=", "--name-only", sha).stdout.splitlines() if f.strip()]
    if files and all(records_only_path(f) for f in files):
        return True
    subject = git(repo, "log", "-1", "--format=%s", sha).stdout.strip()
    return bool(files) and subject.endswith(ROUND_SUFFIX) and all(f.startswith(".port/") for f in files)


def merge_records_only(repo, name, loc, org, wt):
    """#418: merge origin/<name> into the diverged local <name> when what is only here is the round's records (every
    local-only commit is records_commit) or nothing at all (the same tree as origin's). -> (True, what) when merged;
    (False, None) when it does not apply (the refusal stands); (False, why) when it applied and could not be done."""
    same_tree = git(repo, "rev-parse", f"{loc}^{{tree}}").stdout.strip() == git(repo, "rev-parse", f"{org}^{{tree}}").stdout.strip()
    shas = git(repo, "rev-list", "--no-merges", f"{org}..{loc}").stdout.split()
    if not same_tree and (not shas or not all(records_commit(repo, c) for c in shas)):
        return False, None
    what = "the same tree as origin's" if same_tree else f"only the round's records here ({len(shas)} commit(s))"
    msg = f"Merge origin/{name} into {name} (round records kept, #418)"
    ident = ["-c", "user.name=" + (git(repo, "config", "user.name").stdout.strip() or "round"),
             "-c", "user.email=" + (git(repo, "config", "user.email").stdout.strip() or "round@example.invalid")]
    if wt is not None:
        if git(wt, "status", "--porcelain", "--untracked-files=no").stdout.strip():
            return False, (f"the local {name} has diverged from origin/{name} and its checkout {wt} has uncommitted "
                           f"changes: commit or stash them, merge origin/{name} into it, then run the cascade again")
        r = git(wt, *ident, "merge", "--no-ff", "--no-edit", "-q", "-m", msg, org)
        if r.returncode:
            git(wt, "merge", "--abort")
            return False, f"merging origin/{name} into the local {name} conflicted: {(r.stderr or r.stdout).strip()[-200:]}"
        return True, what
    tmp = tempfile.mkdtemp(prefix="origin-sync-")
    try:
        if git(repo, "worktree", "add", "-q", "--detach", tmp, loc).returncode:
            return False, f"cannot make a worktree to merge origin/{name} into the local {name}"
        r = git(tmp, *ident, "merge", "--no-ff", "--no-edit", "-q", "-m", msg, org)
        if r.returncode:
            git(tmp, "merge", "--abort")
            return False, f"merging origin/{name} into the local {name} conflicted: {(r.stderr or r.stdout).strip()[-200:]}"
        new = git(tmp, "rev-parse", "HEAD").stdout.strip()
        if git(repo, "update-ref", f"refs/heads/{name}", new, loc).returncode:
            return False, f"cannot move the local {name} to the merge {new[:12]}"
        return True, what
    finally:
        git(repo, "worktree", "remove", "--force", tmp)
        git(repo, "worktree", "prune")


def origin_sync(repo, names, change=True, say=print, tool="fork-branches", again="run the cascade again",
                merge_records=False):
    """Before a merge reads its branches: are the local ones what origin has? Fetches origin, then per branch: the
    same, or ahead of origin (a merge not pushed yet), or local only -> used as it is; strictly behind -> fast-forwarded
    (change; a checked-out branch only when its checkout is clean), else origin's commit used in its place (a plan's
    throwaway clone, a dry run); diverged, or behind with a dirty checkout -> refused. No `origin` remote: nothing to
    check. `tool` prefixes what is said, `again` ends a refusal (what to run once it is fixed). merge_records (#418;
    the version-branch cascade passes it, port-sync does not): a diverged branch whose local-only commits are only the
    round's records (records_commit), or whose tree is origin's, gets origin's branch merged in (a merge commit, in its
    clean checkout or a throwaway worktree) instead of a refusal -- a hand release's PR merged on origin while the
    round's records were committed here; a conflict is still refused, nothing moved.
    -> ({name: origin's commit} for the branches to read at origin's commit, None) or (None, why refused)."""
    if git(repo, "remote", "get-url", "origin").returncode:
        return {}, None
    f = git(repo, "fetch", "-q", "origin")
    if f.returncode:
        say(f"{tool}: cannot fetch origin ({f.stderr.strip()[-200:]}): comparing with origin's refs as last fetched")
    over, wts = {}, None
    for name in dict.fromkeys(names):
        loc = git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}^{{commit}}").stdout.strip()
        org = git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{name}^{{commit}}").stdout.strip()
        if not loc or not org or loc == org or git(repo, "merge-base", "--is-ancestor", org, loc).returncode == 0:
            continue
        behind = git(repo, "rev-list", "--count", f"{loc}..{org}").stdout.strip()
        if git(repo, "merge-base", "--is-ancestor", loc, org).returncode != 0:
            ahead = git(repo, "rev-list", "--count", f"{org}..{loc}").stdout.strip()
            if merge_records and change:
                if wts is None:
                    wts = branch_worktrees(repo)
                done, why = merge_records_only(repo, name, loc, org, wts.get(name))
                if done:
                    say(f"{tool}: merged origin/{name} ({org[:12]}) into the local {name}: {why}")
                    continue
                if why:
                    return None, why
            return None, (f"the local {name} ({loc[:12]}) has diverged from origin/{name} ({org[:12]}): {ahead} commit(s) "
                          f"only here, {behind} only on origin. Its merges would start from a wrong merge base: merge "
                          f"origin/{name} into it (or reset it to origin/{name} if the local commits are not wanted), "
                          f"then {again}")
        if not change:
            over[name] = org
            say(f"{tool}: the local {name} is {behind} commit(s) behind origin/{name}: reading origin's {org[:12]}")
            continue
        if wts is None:
            wts = branch_worktrees(repo)
        wt = wts.get(name)
        if wt is None:
            r = git(repo, "update-ref", f"refs/heads/{name}", org, loc)
        elif git(wt, "status", "--porcelain", "--untracked-files=no").stdout.strip():
            return None, (f"the local {name} is {behind} commit(s) behind origin/{name} and its checkout {wt} has "
                          f"uncommitted changes: commit or stash them, git -C {wt} merge --ff-only origin/{name}, then "
                          f"{again}")
        else:
            r = git(wt, "merge", "--ff-only", "-q", org)
        if r.returncode:
            return None, (f"cannot fast-forward the local {name} to origin/{name} ({org[:12]}): "
                          f"{(r.stderr or r.stdout).strip()[-200:]}")
        say(f"{tool}: fast-forwarded the local {name} {behind} commit(s) to origin/{name} ({org[:12]})")
    return over, None


def self_check():
    bad = []
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        up, c = d / "up", d / "clone"
        g = lambda r, *a: subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                          *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
        up.mkdir(); g(up, "init", "-q", "-b", "neoforge-1.21.1")
        (up / "A").write_text("a\n", encoding="utf-8"); g(up, "add", "-A"); g(up, "commit", "-qm", "a")
        subprocess.run(["git", "clone", "-q", str(up), str(c)], check=True, capture_output=True)
        said = []
        if origin_sync(c, ["neoforge-1.21.1"], say=said.append) != ({}, None) or said:
            bad.append(f"the same as origin: nothing done, nothing said: {said}")
        (up / "A").write_text("b\n", encoding="utf-8"); g(up, "commit", "-qam", "b")
        tip = g(up, "rev-parse", "HEAD")
        said = []
        over, why = origin_sync(c, ["neoforge-1.21.1"], change=False, say=said.append, tool="port-sync")
        if why or over != {"neoforge-1.21.1": tip} or g(c, "rev-parse", "HEAD") == tip or "port-sync: the local" not in said[0]:
            bad.append(f"behind, change=False: origin's commit named, nothing moved: {over} {why} {said}")
        (c / "A").write_text("dirty\n", encoding="utf-8")
        over, why = origin_sync(c, ["neoforge-1.21.1"], say=said.append, again="run port-sync again")
        if over is not None or "uncommitted" not in why or not why.endswith("run port-sync again"):
            bad.append(f"behind with a dirty checkout: refused: {why}")
        g(c, "checkout", "-q", "--", "A")
        said = []
        over, why = origin_sync(c, ["neoforge-1.21.1"], say=said.append)
        if why or g(c, "rev-parse", "HEAD") != tip or "fast-forwarded" not in said[-1]:
            bad.append(f"behind and clean: fast-forwarded: {why} {said}")
        (c / "B").write_text("x\n", encoding="utf-8"); g(c, "add", "-A"); g(c, "commit", "-qm", "local")
        if origin_sync(c, ["neoforge-1.21.1"], say=said.append) != ({}, None):
            bad.append("ahead of origin: used as it is")
        (up / "A").write_text("c\n", encoding="utf-8"); g(up, "commit", "-qam", "c")
        head = g(c, "rev-parse", "HEAD")
        over, why = origin_sync(c, ["neoforge-1.21.1"], say=said.append)
        if over is not None or "has diverged" not in why or g(c, "rev-parse", "HEAD") != head:
            bad.append(f"diverged: refused, nothing moved (no reset): {why}")
        # #418: merge_records -- a diverged branch with only round records here gets origin merged in, code refused
        g(c, "reset", "-q", "--hard", "HEAD~1")                       # drop the code commit "local" (B)
        (c / ".port").mkdir(exist_ok=True); (c / ".port" / "R.md").write_text("rec\n", encoding="utf-8")
        g(c, "add", "-A"); g(c, "commit", "-qm", "round records")
        (c / ".port" / "branch.properties").write_text("port_taken=x\n", encoding="utf-8")
        g(c, "add", "-A"); g(c, "commit", "-qm", f"Move the freeze of 1.21.1 {ROUND_SUFFIX}")
        said = []
        over, why = origin_sync(c, ["neoforge-1.21.1"], say=said.append)
        if over is not None or "has diverged" not in (why or ""):
            bad.append(f"records-only divergence without merge_records: refused as before (port-sync): {why}")
        over, why = origin_sync(c, ["neoforge-1.21.1"], say=said.append, merge_records=True)
        utip = g(up, "rev-parse", "HEAD")
        if (why or g(c, "merge-base", "--is-ancestor", utip, "HEAD") != "" or not (c / ".port" / "R.md").exists()
                or (c / "A").read_text(encoding="utf-8") != "c\n" or "merged origin/" not in said[-1]):
            bad.append(f"records-only divergence with merge_records: origin merged in, the records kept: {why} {said}")
        g(c, "checkout", "-q", "--detach")                             # the branch not checked out: a throwaway worktree
        (up / "A").write_text("d\n", encoding="utf-8"); g(up, "commit", "-qam", "d")
        g(c, "fetch", "-q", "origin")
        g(c, "worktree", "add", "-q", str(d / "w"), "neoforge-1.21.1")
        (d / "w" / ".port" / "R.md").write_text("rec2\n", encoding="utf-8"); g(d / "w", "commit", "-qam", "records 2")
        g(c, "worktree", "remove", "--force", str(d / "w"))
        over, why = origin_sync(c, ["neoforge-1.21.1"], say=said.append, merge_records=True)
        if why or g(c, "show", "neoforge-1.21.1:A") != "d" or g(c, "show", "neoforge-1.21.1:.port/R.md") != "rec2":
            bad.append(f"records-only divergence, branch not checked out: merged in a throwaway worktree: {why}")
        g(c, "checkout", "-q", "neoforge-1.21.1")
        (c / ".port" / "gate-gradle-args.txt").write_text("-Pshard=ci\n", encoding="utf-8")   # a fixer's gate input
        g(c, "add", "-A"); g(c, "commit", "-qm", "narrow the release gate")
        (up / "A").write_text("d2\n", encoding="utf-8"); g(up, "commit", "-qam", "d2")
        head = g(c, "rev-parse", "HEAD")
        over, why = origin_sync(c, ["neoforge-1.21.1"], say=said.append, merge_records=True)
        if over is not None or "has diverged" not in (why or "") or g(c, "rev-parse", "HEAD") != head:
            bad.append(f"a fixer's .port/ gate input here: refused with merge_records, nothing moved: {why}")
        g(c, "fetch", "-q", "origin"); g(c, "merge", "-q", "--no-edit", "origin/neoforge-1.21.1")
        (c / "B").write_text("code\n", encoding="utf-8"); g(c, "add", "-A"); g(c, "commit", "-qm", "code here")
        (up / "A").write_text("e\n", encoding="utf-8"); g(up, "commit", "-qam", "e")
        head = g(c, "rev-parse", "HEAD")
        over, why = origin_sync(c, ["neoforge-1.21.1"], say=said.append, merge_records=True)
        if over is not None or "has diverged" not in (why or "") or g(c, "rev-parse", "HEAD") != head:
            bad.append(f"a code commit here: still refused with merge_records, nothing moved: {why}")
        g(c, "remote", "remove", "origin")
        if origin_sync(c, ["neoforge-1.21.1"]) != ({}, None):
            bad.append("no origin: nothing to check")
    for m in bad:
        print("FAIL:", m)
    print("self-check:", "OK" if not bad else "FAILED")
    return 0 if not bad else 1


if __name__ == "__main__":
    if "--self-check" in sys.argv:
        sys.exit(self_check())
    print(__doc__.strip().split("\n")[0]); sys.exit(2)
