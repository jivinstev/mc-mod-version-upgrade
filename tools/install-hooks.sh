#!/usr/bin/env bash
# Install the local git hooks. Run once after cloning.
#
# The pre-push hook does three things CI cannot: it refuses a direct push to `main` (this repository
# takes pull requests only), it runs the IP gate (names, mod code, and the licence check on the lines the pushed
# commits add: tools/licence-scan.py) BEFORE anything leaves the machine, and it compares the
# pushed template Java with the third-party sources on this machine (tools/check-similarity.py), which CI
# cannot hold. The pre-commit hook runs that last check on each commit, and before it the portability checks
# (tools/check-compat.py and the system bash -n -- bash 3.2 on a Mac) on the staged .py and .sh and the licence check
# on the staged lines (tools/licence-scan.py --staged). CI is the
# authority, but by the time CI speaks the content is already on GitHub -- and for the one thing this
# gate guards, that is too late.
set -uo pipefail
cd -P "$(dirname "$0")/.."   # -P: resolve a symlinked tools/ to the real checkout
mkdir -p .git/hooks
cat > .git/hooks/pre-push <<'HOOK'
#!/usr/bin/env bash
set -uo pipefail
root="$(git rev-parse --show-toplevel)"
push_url="${2:-}"   # git passes the remote's name and its URL
pushes=""
while read -r local_ref local_sha remote_ref remote_sha; do
  pushes="$pushes$local_sha $remote_sha"$'\n'
  case "$remote_ref" in
    refs/heads/main)
      echo "pre-push: REFUSED — this repository takes pull requests only." >&2
      echo "          Push a branch and open a PR:  git push -u origin HEAD" >&2
      echo "          (bootstrap only, and deliberately: git push --no-verify)" >&2
      exit 1 ;;
  esac
done
echo "pre-push: running the IP gate before anything leaves this machine..."
# The forbidden-name list lives OUTSIDE this repository (it must never be published). If .env.local
# names a file (FORBIDDEN_NAMES_FILE=...), the name check runs in --strict mode and a missing file
# fails the push; otherwise every other check still runs and the skip is announced.
names="${FORBIDDEN_NAMES_FILE:-}"   # the environment wins; every agent working on forks sets it (CLAUDE.md)
[ -z "$names" ] && [ -f "$root/.env.local" ] && names="$(sed -n 's/^FORBIDDEN_NAMES_FILE=//p' "$root/.env.local" | tail -1)"
names="${names/#\~/$HOME}"
set -- --root "$root"
[ -n "$names" ] && set -- "$@" --names "$names" --strict
[ -n "$push_url" ] && set -- "$@" --pushing-to "$push_url"   # a guarded name already public THERE is no refusal
. "$root/tools/python.sh" || exit 1   # python3 on Windows too
python3 "$root/tools/check-no-ip.py" "$@" || {
  echo "pre-push: REFUSED — the IP gate failed. Nothing has been pushed." >&2
  exit 1
}
# With a name list or $FORBIDDEN_NAMES, also check what THIS push publishes: commit messages and added lines of the
# pushed commits (the tree scan above cannot see a message, or a name added and removed within the push).
if [ -n "$names" ] || [ -n "${FORBIDDEN_NAMES:-}" ]; then
  zero="0000000000000000000000000000000000000000"
  nameargs=(); [ -n "$names" ] && nameargs=(--names "$names")
  while read -r lsha rsha; do
    [ -z "$lsha" ] || [ "$lsha" = "$zero" ] && continue
    if [ "$rsha" = "$zero" ]; then range=("$lsha" --not --remotes); else range=("$rsha..$lsha"); fi
    python3 "$root/tools/check-no-ip.py" --root "$root" ${nameargs[@]+"${nameargs[@]}"} --push-range "${range[@]}" || {
      echo "pre-push: REFUSED — the push names a forbidden name (see above). Nothing has been pushed." >&2
      exit 1
    }
  done <<< "$pushes"
fi
# Licences: the lines the pushed commits add may not bring in third-party text under a licence off the allow-list in
# tools/licence-rules.json (tools/licence-scan.py; THIRD_PARTY.md is the register). The pre-commit hook judged them at
# commit time; this catches a commit that never met it (a cherry-pick, a rebase, another clone). 2 (could not run)
# refuses too.
if [ -f "$root/tools/licence-scan.py" ]; then
  zero="0000000000000000000000000000000000000000"
  while read -r lsha rsha; do
    [ -z "$lsha" ] || [ "$lsha" = "$zero" ] && continue
    if [ "$rsha" = "$zero" ]; then range=("$lsha" --not --remotes); else range=("$rsha..$lsha"); fi
    out="$(python3 "$root/tools/licence-scan.py" --repo "$root" --range -- "${range[@]}" 2>&1)" || {
      printf '%s\n' "$out" >&2
      echo "pre-push: REFUSED — the push brings in a licence this repository does not take (above; THIRD_PARTY.md). Nothing has been pushed." >&2
      exit 1
    }
  done <<< "$pushes"
fi
# Similarity to third-party sources: the template Java this push publishes, compared with the NeoForge, Minecraft and
# GeckoLib sources on THIS machine (tools/check-similarity.py; CI cannot hold them, so this hook is where it runs).
# 1 refuses; 2 (no reference corpus here) refuses only with MMVU_SIMILARITY_STRICT=1, else the skip is announced.
if [ -f "$root/tools/check-similarity.py" ]; then
  strict="${MMVU_SIMILARITY_STRICT:-}"
  [ -z "$strict" ] && [ -f "$root/.env.local" ] && strict="$(sed -n 's/^MMVU_SIMILARITY_STRICT=//p' "$root/.env.local" | tail -1)"
  zero="0000000000000000000000000000000000000000"
  while read -r lsha rsha; do
    [ -z "$lsha" ] || [ "$lsha" = "$zero" ] && continue
    if [ "$rsha" = "$zero" ]; then sel=(--unpushed "$lsha"); else sel=(--range "$rsha..$lsha"); fi
    python3 "$root/tools/check-similarity.py" "${sel[@]}"; rc=$?
    if [ "$rc" = 2 ]; then
      if [ "$strict" = 1 ]; then
        echo "pre-push: REFUSED — the similarity check could not run and MMVU_SIMILARITY_STRICT=1. Nothing has been pushed." >&2
        exit 1
      fi
      echo "pre-push: WARNING — the similarity check did NOT run (see above): this push's template Java was NOT compared" >&2
      echo "          with third-party sources. Set MMVU_SIMILARITY_STRICT=1 to refuse instead." >&2
    elif [ "$rc" != 0 ]; then
      echo "pre-push: REFUSED — template Java looks transcribed from third-party source (see above). Nothing has been pushed." >&2
      exit 1
    fi
  done <<< "$pushes"
fi
# A skill change is a README change, and a single-version route change says so (CLAUDE.md): compared with origin/main
# when this clone has it.
base=""; git -C "$root" rev-parse -q --verify origin/main >/dev/null && base="--base origin/main"
python3 "$root/tools/check-readme.py" --root "$root" $base || {
  echo "pre-push: REFUSED — the README no longer describes the skills, or a single-version route change says nothing (see above). Nothing has been pushed." >&2
  exit 1
}
HOOK
chmod +x .git/hooks/pre-push
echo "installed: .git/hooks/pre-push  (refuses pushes to main; runs check-no-ip.py, licence-scan.py, check-similarity.py and check-readme.py)"
# The pre-commit hook runs the similarity check on what the commit records, so an agent finds out at commit time rather
# than at push time. A commit with no template Java staged returns before Python starts.
cat > .git/hooks/pre-commit <<'HOOK'
#!/usr/bin/env bash
set -uo pipefail
root="$(git rev-parse --show-toplevel)"
# Portability, on every commit (about a second): the staged .py and .sh through tools/check-compat.py (Python 3.9
# syntax, GNU-only shell, a bare "bash" argv...), the staged .py through tools/check-encoding.py, and each staged
# script through the SYSTEM bash -n -- on a Mac that is bash 3.2, the shell CI never runs.
staged="$(git diff --cached --name-only --diff-filter=AMRC -- '*.py' '*.sh')"
if [ -n "$staged" ] && [ -f "$root/tools/check-compat.py" ]; then
  . "$root/tools/python.sh" || exit 1
  # shellcheck disable=SC2086
  (cd "$root" && python3 tools/check-compat.py $staged) >/dev/null 2>&1 || {
    (cd "$root" && python3 tools/check-compat.py $staged) | grep -v '^check-compat: '
    echo "pre-commit: REFUSED — a portability problem (above; CLAUDE.md \"Portability\"). Nothing was committed." >&2
    exit 1
  }
  # every text open/read/write names its encoding (Windows defaults to cp1252): the commonest Windows CI failure
  stagedpy="$(printf '%s\n' $staged | grep '\.py$' || true)"
  if [ -n "$stagedpy" ] && [ -f "$root/tools/check-encoding.py" ]; then
    # shellcheck disable=SC2086
    (cd "$root" && python3 tools/check-encoding.py $stagedpy) >/dev/null 2>&1 || {
      (cd "$root" && python3 tools/check-encoding.py $stagedpy)
      echo "pre-commit: REFUSED — text I/O without encoding=\"utf-8\" (above; Windows reads cp1252). Nothing was committed." >&2
      exit 1
    }
  fi
  sysbash=/bin/bash; [ -x "$sysbash" ] || sysbash=bash
  for f in $staged; do
    case "$f" in *.sh) "$sysbash" -n "$root/$f" || {
      echo "pre-commit: REFUSED — $f does not parse with $("$sysbash" -c 'echo bash $BASH_VERSION'). Nothing was committed." >&2
      exit 1; } ;;
    esac
  done
fi
# Licences (tools/licence-scan.py --staged): the lines this commit adds may not bring in third-party text under a
# licence off the allow-list in tools/licence-rules.json; quiet when clean, and 2 (could not run) refuses too.
if [ -f "$root/tools/licence-scan.py" ]; then
  . "$root/tools/python.sh" || exit 1
  out="$(python3 "$root/tools/licence-scan.py" --repo "$root" --staged 2>&1)" || {
    printf '%s\n' "$out" >&2
    echo "pre-commit: REFUSED — the staged lines bring in a licence this repository does not take (above; THIRD_PARTY.md). Nothing was committed." >&2
    exit 1
  }
fi
# Names (tools/check-no-ip.py --staged): the lines this commit adds may not name anything on the forbidden-name list
# (FORBIDDEN_NAMES_FILE) or in $FORBIDDEN_NAMES, the names kept only in the environment; quiet and 0 with neither.
if [ -f "$root/tools/check-no-ip.py" ]; then
  . "$root/tools/python.sh" || exit 1
  out="$(python3 "$root/tools/check-no-ip.py" --root "$root" --staged 2>&1)" || {
    printf '%s\n' "$out" | grep -v '^check-no-ip: names from' >&2
    echo "pre-commit: REFUSED — the name check failed (above). Nothing was committed." >&2
    exit 1
  }
fi
[ -f "$root/tools/check-similarity.py" ] || exit 0   # a branch from before the gate
git diff --cached --name-only --diff-filter=AMRC -- templates/ | grep -qE '\.java(\.example|\.template)?$' || exit 0
. "$root/tools/python.sh" || exit 1   # python3 on Windows too
strict="${MMVU_SIMILARITY_STRICT:-}"
[ -z "$strict" ] && [ -f "$root/.env.local" ] && strict="$(sed -n 's/^MMVU_SIMILARITY_STRICT=//p' "$root/.env.local" | tail -1)"
python3 "$root/tools/check-similarity.py" --staged; rc=$?
if [ "$rc" = 2 ]; then
  if [ "$strict" = 1 ]; then
    echo "pre-commit: REFUSED — the similarity check could not run and MMVU_SIMILARITY_STRICT=1. Nothing was committed." >&2
    exit 1
  fi
  echo "pre-commit: WARNING — the similarity check did NOT run (see above): the staged template Java was NOT compared" >&2
  echo "            with third-party sources. Set MMVU_SIMILARITY_STRICT=1 to refuse instead." >&2
elif [ "$rc" != 0 ]; then
  echo "pre-commit: REFUSED — staged template Java looks transcribed from third-party source (see above). Nothing was committed." >&2
  exit 1
fi
exit 0
HOOK
chmod +x .git/hooks/pre-commit
echo "installed: .git/hooks/pre-commit  (check-compat.py, check-encoding.py and the system bash -n on staged .py/.sh; licence-scan.py and check-no-ip.py --staged; check-similarity.py --staged when template Java is staged)"
# The commit-msg hook name-checks the message itself, which no tree or diff scan sees until the push.
cat > .git/hooks/commit-msg <<'HOOK'
#!/usr/bin/env bash
set -uo pipefail
root="$(git rev-parse --show-toplevel)"
[ -f "$root/tools/check-no-ip.py" ] || exit 0
. "$root/tools/python.sh" || exit 1
out="$(python3 "$root/tools/check-no-ip.py" --root "$root" --message "$1" 2>&1)" || {
  printf '%s\n' "$out" | grep -v '^check-no-ip: names from' >&2
  echo "commit-msg: REFUSED — the name check failed on the message (above). Nothing was committed." >&2
  exit 1
}
exit 0
HOOK
chmod +x .git/hooks/commit-msg
echo "installed: .git/hooks/commit-msg  (check-no-ip.py --message)"
