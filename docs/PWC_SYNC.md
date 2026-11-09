# Working in the personal repo, landing on PwC

Two GitHub repos hold this code:

| Repo | Role |
| --- | --- |
| `BahaaKaaki/manpower-optimization` (personal) | Where all work happens: branches, PRs, merges into `main`. |
| `pwc-me-adv-strategyand/manpower-optimization` (PwC) | Takes personal `main` only through `scripts/pwc/sync-from-personal.sh`, run on the PwC machine. |

The two began as separate git histories: the personal repo started from a snapshot on 2026-05-15.
The first sync joins them, and every sync after that is an ordinary merge.

## Rules

1. **Code in the personal repo, not on PwC.** A fix made only on PwC never comes back here. That is how
   the Windows desktop fixes (`fix/windows-desktop-upload-sidecar`), the no-cache SPA middleware and the
   re-pinned test baseline went missing from the personal repo until the 2026-11-09 sync PR. If a
   hotfix has to land on PwC first, make the same change here as a PR the same day.
2. **CI goes in `.github-disabled/`, never `.github/`.** GitHub Actions must not run on the personal
   account: PwC's secrets and Azure identity don't exist there. Put PwC CI/CD (workflows, actions,
   deploy scripts) in `.github-disabled/` here. The sync script copies it into `.github/` on PwC,
   minus `.github-disabled/README.md`. Neither repo has workflows today, so `.github-disabled/` doesn't
   exist yet. Create it, with a short `README.md`, when the first workflow arrives.
3. **On PwC, merge sync PRs with "Create a merge commit".** Squash and rebase both cut the link
   between the histories, and the next sync then conflicts on every file changed since the last one.
   Personal-repo PRs can be squashed as usual.
4. **Client data stays local.** `Manpower.xlsx` is real client payroll data. Git stopped tracking it on
   2026-11-09, and `.gitignore` covers `**/Manpower.xlsx`. Keep your copy on disk and never force-add it.
   Tests and fixtures use the samples under `docs/fixtures/`.
   A clone that still tracked the file loses its working copy when it pulls the commit that stopped
   tracking it. This applies to colleagues' PwC clones after the first sync too. To get the file back
   (it stays ignored):
   `git show "$(git log --diff-filter=D -1 --format=%h -- Manpower.xlsx)^:Manpower.xlsx" > Manpower.xlsx`

## On the PwC machine

### First time

```bash
cd ~/Developer/manpower-optimization
git remote add bahaa https://github.com/BahaaKaaki/manpower-optimization.git   # skip if `git remote` lists bahaa
git fetch bahaa

# Same Manpower.xlsx change the personal repo made: file stays on disk, git stops tracking it
git restore Manpower.xlsx 2>/dev/null || true   # puts it back on disk if it was deleted
git show bahaa/main:.gitignore > .gitignore
git diff .gitignore                             # should add only the two Manpower.xlsx lines
git rm --cached -q --ignore-unmatch Manpower.xlsx
git add .gitignore
git commit -m "Stop tracking Manpower.xlsx; client data stays local"

git status --untracked-files=no                 # must show no changes to tracked files
bash <(git show bahaa/main:scripts/pwc/sync-from-personal.sh)
python -m unittest discover -s tests
git push origin main
```

The middle block makes the same change the personal repo made on 2026-11-09. Make it before the first
sync. Otherwise `.gitignore` differs between the two sides and conflicts, and PwC keeps tracking the
file, because the first merge keeps files that exist on only one side. If `git diff .gitignore`
shows anything besides the two `Manpower.xlsx` lines, PwC changed `.gitignore` since 2026-11-09. In
that case, run `git checkout .gitignore` and add the two lines by hand instead.

The script sees that the histories are unrelated and joins them once, with
`--allow-unrelated-histories`. With no shared history, every file that differs between the two sides
conflicts on this first run. That is why the 2026-11-09 sync PR made personal `main` match PwC `main`
(`1f776a2`) file for file. The only differences left are files that exist on the personal side alone:
two status workbooks under `docs/`, this guide and the script.

**Run the first sync before merging anything else in the personal repo that changes a file PwC also
has.** If it still lists conflicts, `git diff origin/main bahaa/main -- <file>` shows both versions.
Keep the personal one unless PwC has a fix the personal repo lacks. After this first run, conflicts
only come from lines changed on both sides, as in any merge.

### Every time

```bash
git fetch bahaa
bash <(git show bahaa/main:scripts/pwc/sync-from-personal.sh)
python -m unittest discover -s tests
git push origin main
```

`bash <(git show bahaa/main:…)` runs the newest copy of the script straight from personal `main`, so
fixes to the script itself apply on the same run.

### If it stops on conflicts

The script lists the conflicted files. Edit each one, `git add` it, then run the same command again.
The second run finishes the merge commit. To give up instead, run `git merge --abort`.

### If PwC `main` only accepts PRs

After the script finishes:

```bash
git switch -c sync/personal-$(date +%Y%m%d)
git push -u origin HEAD
git switch main && git reset --hard origin/main
```

Open the PR on PwC and merge it with **Create a merge commit**. The next run fast-forwards `main` to
the merged result.

## What the script does

1. Refuses if tracked files have uncommitted changes, unless it is finishing a merge it started.
2. Adds the `bahaa` remote if it's missing, fetches both remotes, and fast-forwards `main` to `origin/main`.
3. Merges personal `main` with `--no-ff`. On the first run only, it adds `--allow-unrelated-histories`.
4. If `.github-disabled/` exists, replaces `.github/` with a copy of it, drops its `README.md` and marks
   `*.sh` files executable.
5. Stops if anything is still conflicted. Otherwise it commits
   `sync: personal main <sha> into PwC main` and checks that `main` now contains that commit.
6. Never pushes. Pushing stays a deliberate step.
