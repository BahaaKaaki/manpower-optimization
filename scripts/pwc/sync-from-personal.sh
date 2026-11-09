#!/usr/bin/env bash
# The way personal main (BahaaKaaki/manpower-optimization) enters PwC main
# (pwc-me-adv-strategyand/manpower-optimization). Runbook: docs/PWC_SYNC.md.
#  - remotes are named like consulting-agent: origin = personal repo, pwc = PwC repo;
#  - all work happens in the personal repo; the PwC checkout takes it only through this script;
#  - the histories were joined by the first sync (2026-11-09); every run since is a plain merge;
#  - .github mirrors .github-disabled when that folder exists (PwC-only CI lives there);
#  - it never pushes, and it stops on conflicts: resolve them (git add), then run it again to finish.
# Usage, from the PwC checkout (runs the newest copy of this script):
#   git fetch origin && bash <(git show origin/main:scripts/pwc/sync-from-personal.sh) [<personal commit>]
# Written for macOS's bash 3.2 as well as newer shells.
set -euo pipefail

PERSONAL_REMOTE="${PERSONAL_REMOTE:-origin}"
PWC_REMOTE="${PWC_REMOTE:-pwc}"
PERSONAL_REPO="BahaaKaaki/manpower-optimization"
PWC_REPO="pwc-me-adv-strategyand/manpower-optimization"
BRANCH="main"
TARGET="${1:-$PERSONAL_REMOTE/main}"

cd "$(git rev-parse --show-toplevel)"

# Each remote must point where its name says, so a sync can never merge or push the wrong way.
url_of() { git remote get-url "$1" 2>/dev/null || true; }
# Here-strings, not pipes: with pipefail, grep -q closing a pipe early could fail a correct match.
url_is() { grep -qiF -- "$2" <<<"$1"; }
personal_url="$(url_of "$PERSONAL_REMOTE")"
pwc_url="$(url_of "$PWC_REMOTE")"
if ! url_is "$personal_url" "$PERSONAL_REPO" || ! url_is "$pwc_url" "$PWC_REPO"; then
  {
    echo "Remotes must be named like consulting-agent: $PERSONAL_REMOTE = $PERSONAL_REPO, $PWC_REMOTE = $PWC_REPO."
    echo "Found: $PERSONAL_REMOTE = ${personal_url:-(none)}, $PWC_REMOTE = ${pwc_url:-(none)}"
    if url_is "$personal_url" "$PWC_REPO" && url_is "$(url_of bahaa)" "$PERSONAL_REPO"; then
      echo "This is the old layout (origin = PwC, bahaa = personal). Rename once with:"
      echo "  git remote rename origin pwc && git remote rename bahaa origin"
    else
      echo "Fix with git remote add / git remote set-url, then run this again."
    fi
    echo "Nothing synced."
  } >&2
  exit 1
fi

if ! git rev-parse -q --verify MERGE_HEAD >/dev/null; then
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "The checkout has uncommitted changes to tracked files; commit or stash them first. Nothing synced." >&2
    git status --short --untracked-files=no >&2
    exit 1
  fi
  git fetch -q "$PWC_REMOTE"
  git fetch -q "$PERSONAL_REMOTE"
  git switch -q "$BRANCH"
  if ! git merge -q --ff-only "$PWC_REMOTE/$BRANCH"; then
    echo "Local $BRANCH has commits $PWC_REMOTE/$BRANCH does not (a sync PR squashed or rebased?). Fix $BRANCH first. Nothing synced." >&2
    exit 1
  fi
  if git merge-base --is-ancestor "$TARGET" HEAD; then
    echo "$BRANCH already contains $TARGET ($(git rev-parse --short "$TARGET")). Nothing to sync."
    exit 0
  fi
  join=""
  if ! git merge-base HEAD "$TARGET" >/dev/null; then
    join="--allow-unrelated-histories"
    echo "First sync: joining the personal history to PwC's. This happens once."
  fi
  # $join is deliberately unquoted: empty means no flag.
  if ! git merge --no-ff --no-commit $join "$TARGET"; then
    if ! git rev-parse -q --verify MERGE_HEAD >/dev/null; then
      echo "The merge of $TARGET did not start (see git's message above). Nothing synced." >&2
      exit 1
    fi
  fi
fi

merged="$(git rev-parse -q --verify MERGE_HEAD || true)"

# PwC-only CI: the personal repo keeps it in .github-disabled, where Actions never run; PwC runs it from .github.
if [ -d .github-disabled ]; then
  rm -rf .github
  cp -R .github-disabled .github
  rm -f .github/README.md
  find .github -name '*.sh' -exec chmod +x {} + 2>/dev/null || true
  git add -A .github
  # Record the bit in git too: scripts committed from Windows arrive as 100644.
  git ls-files -- '.github/*.sh' | while IFS= read -r script; do
    git update-index --chmod=+x -- "$script"
  done
fi

left="$(git diff --name-only --diff-filter=U)"
if [ -n "$left" ]; then
  printf 'Resolve these (edit, then git add each), then run this script again:\n%s\n' "$left" >&2
  exit 1
fi

if [ -n "$merged" ]; then
  git commit -q -m "sync: personal main $(git rev-parse --short "$merged") into PwC $BRANCH"
elif ! git diff --cached --quiet; then
  git commit -q -m "ci: mirror .github from .github-disabled"
fi

if ! git merge-base --is-ancestor "${merged:-$TARGET}" HEAD; then
  echo "$BRANCH does not contain ${merged:-$TARGET} after this sync. Nothing to push." >&2
  exit 1
fi

echo "PwC $BRANCH $(git rev-parse --short HEAD) now contains personal $(git rev-parse --short "${merged:-$TARGET}")."
echo "Next: python -m unittest discover -s tests, then git push $PWC_REMOTE $BRANCH"
echo "(If $BRANCH only takes PRs: push a branch to $PWC_REMOTE and merge the PR with 'Create a merge commit', never squash or rebase.)"
