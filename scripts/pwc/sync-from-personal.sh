#!/usr/bin/env bash
# The way personal main (BahaaKaaki/manpower-optimization) enters PwC main
# (pwc-me-adv-strategyand/manpower-optimization). Runbook: docs/PWC_SYNC.md.
#  - all work happens in the personal repo; the PwC checkout takes it only through this script;
#  - the first run joins the two histories (they started separately); later runs are plain merges;
#  - .github mirrors .github-disabled when that folder exists (PwC-only CI lives there);
#  - it never pushes, and it stops on conflicts: resolve them (git add), then run it again to finish.
# Usage, from the PwC checkout (runs the newest copy of this script):
#   git fetch bahaa && bash <(git show bahaa/main:scripts/pwc/sync-from-personal.sh) [<personal commit>]
# Written for macOS's bash 3.2 as well as newer shells.
set -euo pipefail

PERSONAL_REMOTE="${PERSONAL_REMOTE:-bahaa}"
PERSONAL_URL="https://github.com/BahaaKaaki/manpower-optimization.git"
BRANCH="main"
TARGET="${1:-$PERSONAL_REMOTE/main}"

cd "$(git rev-parse --show-toplevel)"

if ! git rev-parse -q --verify MERGE_HEAD >/dev/null; then
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    echo "The checkout has uncommitted changes to tracked files; commit or stash them first. Nothing synced." >&2
    git status --short --untracked-files=no >&2
    exit 1
  fi
  if ! git remote get-url "$PERSONAL_REMOTE" >/dev/null 2>&1; then
    git remote add "$PERSONAL_REMOTE" "$PERSONAL_URL"
  fi
  git fetch -q origin
  git fetch -q "$PERSONAL_REMOTE"
  git switch -q "$BRANCH"
  if ! git merge -q --ff-only "origin/$BRANCH"; then
    echo "Local $BRANCH has commits origin/$BRANCH does not (a sync PR squashed or rebased?). Fix $BRANCH first. Nothing synced." >&2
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
echo "Next: python -m unittest discover -s tests, then git push origin $BRANCH"
echo "(If $BRANCH only takes PRs: push a branch and merge the PR with 'Create a merge commit', never squash or rebase.)"
