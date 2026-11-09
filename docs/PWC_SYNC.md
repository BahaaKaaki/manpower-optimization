# Working in the personal repo, landing on PwC

Two GitHub repos hold this code:

| Repo | Role |
| --- | --- |
| `BahaaKaaki/manpower-optimization` (personal) | Where all work happens: branches, PRs, merges into `main`. |
| `pwc-me-adv-strategyand/manpower-optimization` (PwC) | Takes personal `main` only through `scripts/pwc/sync-from-personal.sh`, run on the PwC machine. |

The two began as separate git histories: the personal repo started from a snapshot on 2026-05-15.
The first sync joined them on 2026-11-09, and every sync since is an ordinary merge.

## Remote names

Same as consulting-agent, on every machine:

| Remote | Points to |
| --- | --- |
| `origin` | the personal repo, `BahaaKaaki/manpower-optimization` |
| `pwc` | the PwC repo, `pwc-me-adv-strategyand/manpower-optimization` |

So `git fetch origin` brings in new work, and `git push pwc main` lands it on PwC. The sync script
checks both URLs before it does anything and refuses if either remote points somewhere else.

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

### One-time remote rename

The PwC checkout was first set up with `origin` = PwC and `bahaa` = personal. Rename once to match
consulting-agent:

```bash
cd ~/Developer/manpower-optimization
git remote rename origin pwc && git remote rename bahaa origin
git remote -v      # origin = BahaaKaaki/manpower-optimization, pwc = pwc-me-adv-strategyand/manpower-optimization
git branch -vv     # main tracks pwc/main
```

`git remote rename` also moves each branch's upstream, so `main` keeps tracking the PwC repo, now
called `pwc/main`. If you run the script before renaming, it stops and prints these same commands.

The first sync is already done: on 2026-11-09, PwC `main` took the `Manpower.xlsx` untrack commit
(`a2bb6d0`) and then the merge that joined the histories (`a4dee03`). A fresh clone of the PwC repo
needs nothing else, apart from adding the personal remote:
`git remote rename origin pwc && git remote add origin https://github.com/BahaaKaaki/manpower-optimization.git`.

### Every time

```bash
git fetch origin
bash <(git show origin/main:scripts/pwc/sync-from-personal.sh)
python -m unittest discover -s tests
git push pwc main
```

`bash <(git show origin/main:…)` runs the newest copy of the script straight from personal `main`, so
fixes to the script itself apply on the same run.

### If it stops on conflicts

The script lists the conflicted files. To see both versions of one, run
`git diff pwc/main origin/main -- <file>`. Keep the personal version unless PwC has a fix the personal
repo lacks, in which case bring that fix to the personal repo too (rule 1). Edit each file, `git add` it,
then run the same command again. The second run finishes the merge commit. To give up instead, run
`git merge --abort`.

### If PwC `main` only accepts PRs

After the script finishes:

```bash
git switch -c sync/personal-$(date +%Y%m%d)
git push -u pwc HEAD
git switch main && git reset --hard pwc/main
```

Open the PR on PwC and merge it with **Create a merge commit**. The next run fast-forwards `main` to
the merged result.

## What the script does

1. Checks that `origin` points to the personal repo and `pwc` to the PwC repo. If not, it refuses, and
   prints the rename commands when it finds the old `origin` = PwC, `bahaa` = personal layout.
2. Refuses if tracked files have uncommitted changes, unless it is finishing a merge it started.
3. Fetches `pwc` and `origin`, and fast-forwards `main` to `pwc/main`.
4. Merges personal `main` (`origin/main`) with `--no-ff`. If the histories were ever unrelated again,
   it would add `--allow-unrelated-histories` and say so. That only happened on the first sync.
5. If `.github-disabled/` exists, replaces `.github/` with a copy of it, drops its `README.md` and marks
   `*.sh` files executable, in git as well as on disk.
6. Stops if anything is still conflicted. Otherwise it commits
   `sync: personal main <sha> into PwC main` and checks that `main` now contains that commit.
7. Never pushes. Pushing stays a deliberate step: `git push pwc main`.
