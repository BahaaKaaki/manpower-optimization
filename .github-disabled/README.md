# .github-disabled

PwC-only GitHub configuration. GitHub never runs anything from this folder in the personal
repo (`BahaaKaaki/manpower-optimization`). When the PwC checkout syncs
(`scripts/pwc/sync-from-personal.sh`, see `docs/PWC_SYNC.md`), the script copies this folder
to `.github/` on PwC, minus this README.

- `workflows/tests.yml`: on every push to `main` and every pull request, runs the engine/API
  test suite (Python 3.11) and type-checks and builds the desktop app. The real-payroll
  regression tests skip in CI because client data never leaves the machine.
