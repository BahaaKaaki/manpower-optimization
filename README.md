# Manpower Optimization Tool

Source repository (private): https://github.com/pwc-me-adv-strategyand/manpower-optimization

This project is a manpower planning and payroll optimization tool. It reads workforce data from Excel, maps employees into configured job families, applies outsourceability and Saudization rules, runs an integer optimization model, shows analytics, and exports the recommended allocation with audit detail to Excel.

## Current Delivery Model

The repo now supports two working interfaces:

- `Manpower Tool.py` remains the Streamlit interface for quick local review and logic validation.
- `desktop/` contains the Tauri + React desktop experience: **BU Selection** (per-subsidiary Excel configuration), payroll upload, optimization mode, user assumptions, and results with a Saudization showcase and family mix bars. Profession / activity / job-family mappings and cost assumptions live in each BU’s **9-sheet Excel** (README, Profession Mapping, Activity Mapping, Job Families, Ratios, Drivers, Cost Assumptions, Saudization by Family, Suppliers; download, edit, upload). A configuration from version 0.2.0 that still has a Protection and Risk sheet loads fine; the sheet is ignored. MGIC’s built-in configuration is saved on first use; switching BU or importing a new configuration re-reads the uploaded payroll with the new mappings; there is no separate Mappings workflow stage. Upload hard-blocks when payroll rows reference pairs the active BU Excel does not map. Running the final scenario automatically computes the target split when it has not been run yet so the workflow step for policy review stays honest in the sidebar. The Ready-stage optimization bar can stay pinned while you review inputs, and the scenario builder plus results dashboard share refreshed layout and styling with the rest of the shell. Results donuts place slice callouts on the chart, job-family headcount bars print counts inside segments when there is room, savings KPI titles stay short while values carry the units, and the shell navigation drops the extra subtitle line under each step label.

## Requirements

Use Python 3.11 or newer where possible. Install dependencies with:

```bash
python -m pip install -r requirements.txt
```

## Automated tests

```bash
python -m unittest discover -s tests
```

The real-payroll regression tests run when the client workbook is on the machine: set
`MANPOWER_REAL_PAYROLL` to its path, or keep the gitignored `Manpower.xlsx` at the repo root.
Otherwise they skip (as in CI). On the PwC repo, `.github/workflows/tests.yml` (synced from
`.github-disabled/`) runs the suite and a desktop build on every push to `main` and every PR.

## Quick local testing

Use the **repository root** as the working directory so `Manpower Tool.py` resolves and optional companion files (`Ratio.xlsx`, `CPC logo.png`) load from the same folder as documented in [Local companion files](#local-companion-files).

### Streamlit only

```bash
cd /path/to/manpower-optimization
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
python3 -m pip install -r requirements.txt
streamlit run "Manpower Tool.py"
```

Streamlit listens on **8501** by default (check the terminal URL). Thin entrypoint: `Manpower Tool.py` calls `manpower_app.ui_streamlit.run_app()`.

Shell shortcut (same steps as above, from repo root):

```bash
bash scripts/dev_streamlit.sh
```

### Desktop (FastAPI + Tauri)

In development, the React UI uses same-origin API paths and Vite proxies them to **http://127.0.0.1:8765**. Vite serves the frontend on **5174** by default (`desktop/vite.config.ts`). Packaged desktop builds ask Tauri for the per-instance sidecar URL selected at runtime, so multiple installed desktop instances do not share one hardcoded API port. The API allows browser origins matching **`http://127.0.0.1:*`** and **`http://localhost:*`** via `CORSMiddleware` in `manpower_api/app.py` (regex), plus Tauri schemes — restart **`uvicorn`** after changing CORS code.

**Terminal A — API**

```bash
cd /path/to/manpower-optimization
source .venv/bin/activate   # if you use a venv
bash scripts/dev_api.sh
```

Equivalent manual command:

```bash
python3 -m uvicorn manpower_api.app:app --host 127.0.0.1 --port 8765 --reload
```

**Terminal B — Tauri desktop shell**

```bash
cd /path/to/manpower-optimization/desktop
npm install
npm run tauri:dev
```

Shortcut from repo root (installs npm dependencies on first run if `node_modules` is missing):

```bash
bash scripts/dev_desktop.sh
```

**Browser-only UI (no Tauri window):** with the API running, `cd desktop && npm run dev` opens the Vite app at `http://127.0.0.1:5174` (or `npm run dev -- --port 5175` for another port; restart the API after adding a new CORS origin if needed). Vite proxies `/health`, `/auth`, `/assumptions`, `/workbooks`, `/model`, `/optimization`, `/exports`, and `/bu` to the API on **8765**, so the React client can use same-origin relative URLs in development.

### Deploying the web UI (Docker / Azure)

Build a **single container** that serves the optimized React app and FastAPI on one origin (consultants open one HTTPS URL; no Streamlit):

```bash
docker build -t manpower-web:latest .
docker run --rm -p 8080:8000 manpower-web:latest
```

Then open `http://127.0.0.1:8080`. Azure Container Apps / Web App for Containers steps, ports, and **what to delete after consultant pilots** are in [packaging/deploy/azure-container-app.md](packaging/deploy/azure-container-app.md). If your tenant **blocks creating a container registry** (Premium / private network policies), use **Linux App Service + ZIP** instead: run **`./deploy.sh`** from the repo root (same pattern as `edwin-slides-creator/deploy.sh`; details in [packaging/azure/README.md](packaging/azure/README.md)). The ZIP stages **`pyproject.toml`** plus a **slim** [`requirements-azure.txt`](packaging/azure/requirements-azure.txt) as `requirements.txt` so Oryx runs **`pip install .`** (non-editable) and copies **`manpower_api` / `manpower_app`** into **`antenv`** — editable installs break after Oryx extracts the build under **`/tmp`**. Streamlit/Plotly stay only in root [`requirements.txt`](requirements.txt) for local use. After building the ZIP, **`./scripts/verify-azure-package.sh`** reproduces Oryx-style **`pip install`** and confirms **`manpower_api`** imports. The pilot Web App uses **private endpoint + Private DNS** and **`publicNetworkAccess: Disabled`** (aligned with Edwin); run deploy and open the site from a session where **corporate VPN / internal DNS** resolves `*.privatelink.azurewebsites.net` — see [packaging/azure/NETWORKING_VS_EDWIN.md](packaging/azure/NETWORKING_VS_EDWIN.md). Client-facing **packaged Tauri handoff** (installer, checksums, release notes) is described in [packaging/signing_and_release.md](packaging/signing_and_release.md).

### Savings % alignment

Use the same Excel workbook as in the desktop app. To compare **savings %** between Streamlit and the desktop app, align scenario inputs with the desktop defaults (`desktop/src/App.tsx`, `defaultSettings`) or whatever you set in the Scenario panel: Saudization on/off and rate, risk factor, negotiated rates, tenure protection and threshold, and profession-specific Saudization rates. Savings are reported for the **Final Optimized Scenario**: `(current_payroll_cost - optimized_payroll) / current_payroll_cost`, where `current_payroll_cost` is current outsourced plus in-house using fully loaded in-house averages from the aggregated model input table.

## Matching Streamlit vs Desktop (Tauri)

- **Shared core:** `POST /optimization/run` in `manpower_api` calls `manpower_app.service.run_optimization`, which prepares one model input table, solves the final optimized scenario, and returns compatibility fields for older `payroll_v5` consumers.
- **Defaults:** API request body defaults (`manpower_api/app.py`, `OptimizationSettingsRequest`) match `OptimizationSettings` in `manpower_app/service.py` and the desktop `defaultSettings` in `desktop/src/App.tsx` (e.g. overall Saudization 0.30, risk factor 0.25, engineer/sales/management rates 0.25 / 0.60 / 0.35). The desktop app sends per-family Saudization minimums as `family_saudization_rates`, which replaces those three fixed rates; see [Saudization by job family](#saudization-by-job-family). Streamlit widgets use the same numeric defaults on first load (`manpower_app/ui_streamlit.py`).
- **If percentages still differ:** Confirm identical workbook upload and the same scenario controls on both sides (Streamlit stores inputs in session state; the desktop sends them as JSON). The maintained desktop/API path now uses the consultant risk-factor formula for partially outsourceable rows.

## Optimization Formula Notes

For partially outsourceable job families, the consultant-derived risk factor is applied as a capacity haircut on outsourced employees:

```text
O = outsourced employees
I = in-house employees
T = total count
M = minimum count
R = risk factor

O + I = T
O * (1 - R) + I >= M
```

The equivalent outsource cap is `O <= (T - M) / R` when `R > 0`. When `R == 0` the haircut is disabled — the constraint degenerates to `O + I >= M`, which the LP can satisfy as long as `T >= M`. The API and desktop UI accept `0 <= R <= 1`; the rearranged closed-form `(T - M) / R` is only consulted when `R > 0`. R=0 is supported end-to-end (the previous service-layer guard that raised `ValueError` was removed in the 150526-batch-2 enhancements). The per-constraint pass/fail audit (final outsourced/in-house counts, `O * (1 - R) + I`) is shown in debug mode only (`?debug=1`); it is not part of the Excel export. The export holds **Optimization Results**, **Family Changes** (per family: today's mix against the recommendation, the monthly cost of each and the saving, the payroll's own Saudi / non-Saudi cost ratio and the Saudi premium used, and a note where a cost was estimated) and **Summary** (BU, payroll file, run date, mode, current payroll, savings, Saudization, the run's settings including the Saudi Labor Fully Loaded Cost Premium, the non-Saudi and outsourcing savings and the payroll's own within-family Saudi / non-Saudi cost ratio, rules not met). Cost breakdowns per family and per supplier are not shown or exported.

### Cost-inversion safety net

When a workbook's per-row data makes outsourced workers *more expensive* than in-house non-Saudis for a family (e.g. the consultant-flagged "safety officers" case), the LP would otherwise prefer in-house on cost grounds and ignore the family's outsourceability rule. `manpower_app.costs.cap_outsourced_at_inhouse` caps the outsourced unit cost at the in-house non-Saudi unit cost so the ratio rule decides instead. This mirrors the Saudi premium clamp (`max(1.0, premium)`) which prevents Saudis from ever being cheaper than non-Saudis.

## Business Unit Configuration (batch 2)

The desktop workflow starts with a **BU Selection** step (Home → BU Selection → Data Upload → Optimization Mode → Additional Inputs → User Assumptions → Output). 9 BUs are hardcoded (MGIC active; UAAC, FAST, SACODECO, Sphinx Glass, Premco Precast, Premco Ready Mix, Bahra Steel, UCC pending). Each active BU has its own **Configuration** panel (outsourceability per family, ratios and drivers, and the cost assumptions — Saudi cost premium, non-Saudi saving, outsourcing saving, outsource-cost override). Any job family can have a ratio (1:N = keep one of the family per N workers its Drivers rows count; Excel often stores 1:30 typed in a General cell as the time 01:30, which the import reads back as 1:30, and downloaded configurations keep the Ratios Value column as Text), not only the built-in supervisor families, so any Partially Outsourceable family can keep a share in-house; without a ratio and drivers a Partially Outsourceable family keeps today's mix. The Job Families sheet's **Max Outsourced Share** column (Partially Outsourceable families only; `max_outsourced_share` in the configuration, `max_outsourced_share_overrides` on the run) caps how much of a family's headcount may be outsourced, rounded down (40% of 92 people = at most 36). With a ratio and drivers both limits apply; without them the share replaces today's mix as the limit. A share below today's outsourcing brings people back in-house. The configuration is stored locally per BU via the existing `manpower-prefs.json` Tauri store (or `localStorage` in the browser build) under keys like `bu:MGIC:configuration`, and the active configuration is merged onto every `/optimization/run` request as the `outsourceability_overrides`, `ratio_overrides` (via `max_ratio_overrides`), and `driver_overrides` fields. The backend re-derives `Outsourceability Type`, `Maximum Ratio`, `Driver Value`, and `Minimum Headcount Needed` per family inside `prepare_model_data` whenever overrides are supplied; empty overrides preserve the historical hardcoded defaults so Streamlit is unaffected.

### Saudization by job family

The BU configuration Excel has a **Saudization by Family** sheet: one row per job family with **Show in tool** (Yes / No) and a **Minimum Saudization** starting value (e.g. 25%). Every family set to Yes gets its own field under *Saudization by Job Family* on the Inputs screen, in sheet order; users can change the values per scenario. 0% (or blank) shows the field with no minimum; No means no field and no family rule. A configuration without the sheet shows the previous three fields (Engineer 25%, Representative 60%, Management 35%). The desktop sends the shown families as `family_saudization_rates`; the solver adds `Saudi >= rate x (Saudi + Non-Saudi)` per family (in-house staff only, as in Nitaqat). Unknown family names, values outside 0-100% and conflicting duplicates are reported on import and block the save.

### Protection and risk by job family

**Today's Saudis are not protected.** The solver has no floor on the current Saudi headcount: with Saudis dearer than non-Saudis it keeps only the Saudis the overall and family Saudization minimums need, so a run with no other rules lands on the overall rate (30.04% on the real payroll at the defaults). A family that must stay Saudi gets a family minimum (e.g. Security Guard 100%), plus *Not Outsourceable* in Job Families if it must also stay in-house. Tenure and high-performer protection remain: they keep staff of either nationality in-house. When one of them conflicts with a family minimum the run is infeasible and the reason names it, e.g. *Geologist: a 100% Saudi minimum means every in-house person must be Saudi, but 1 non-Saudi is kept in-house by high-performer protection* (`FamilyBounds.saudi_kept_by` / `non_saudi_kept_by` in `manpower_app/optimization.py`).

The **Saudi Labor Fully Loaded Cost Premium** (default **20%**, `saudi_cost_premium` = 1.20) is how much more a Saudi employee costs than a non-Saudi in the same job family. `calculate_inhouse_cost_split` splits each family's actual in-house cost with it, so the family's in-house total stays as in the payroll. The BU Excel's Cost Assumptions sheet sets each BU's starting value; the Inputs screen (Saudization, section B) shows it and can change it for a run. MGIC configurations saved by 0.2.0 with the old seeded 10% move to 20% once, on first use. The switch **Use each family's payroll costs** (`use_payroll_saudi_costs`, off by default) replaces the premium with each family's own payroll Saudi / non-Saudi ratio of fully loaded costs (clipped to 0.25-4.0); families without both Saudis and non-Saudis in-house keep the premium. Family Changes shows the figure and its source per family, and the Summary the basis.

**Costs the payroll lacks** come from three assumptions on the Inputs screen, never from fixed numbers (`fill_missing_costs` in `manpower_app/service.py`; each BU's starting values in its Cost Assumptions sheet). A family with no Saudis in-house: Saudi cost = non-Saudi cost × the Saudi premium. A family with Saudis but no non-Saudis in-house: non-Saudi cost = Saudi cost × (1 − **non-Saudi saving**, default 20%). A family with no outsourced workers: outsourced cost = Saudi in-house cost × (1 − **outsourcing saving**, default 30%). A family with no in-house staff works back from its outsourced cost: Saudi = outsourced ÷ (1 − outsourcing saving), non-Saudi from the non-Saudi saving. Costs the payroll has are never changed, and families added in the app keep the costs entered there. The in-house cost per person is the sum of the Inhouse sheet's cost columns (including `Value O.T (SAR)` and `Paid Before`), not Total Paid + Total Unpaid; `O.T Hrs` is not used. Note: because the outsourcing cap compares supplier cost with the in-house non-Saudi cost, a different premium can move the capped supplier cost and with it the current-payroll figure slightly (about SAR 22k a month on the real payroll between 10% and 20%).

## Input Workbook

Upload a workbook named or shaped like `Manpower.xlsx` with these required sheets:

- `Inhouse`
- `Subcontractor`

The app expects workforce columns such as employee number, location or working area, profession, nationality, and payroll cost fields. Column names are stripped for whitespace during loading. Rows that cannot be mapped to a configured job family are shown in the UI and processing stops so the mapping can be corrected.

The Upload screen offers a **payroll template** (`GET /workbooks/template`, built by `manpower_app/payroll_template.py`) listing every column the tool reads.

**Generic / future cost items.** Any column in `Inhouse` or `Subcontractor` whose header starts with `Extra Cost` (also accepted: `Additional Cost`, `Future Cost`, `Generic Cost`; case, spaces and punctuation ignored) is added to that person's monthly cost: the fully loaded in-house cost, or the outsourced base cost (so it still applies under negotiated rates). The template ships four empty placeholders per sheet (`Extra Cost 1`-`Extra Cost 4`); users rename them (e.g. `Extra Cost - Levy 2027`) or add more. Values are monthly SAR per person; blank or unreadable cells count as 0, negative values (e.g. a subsidy) lower the cost. After upload the Inputs screen (*Extra Cost Items*) and the Data Upload card list each column with how many people carry a value and its monthly total, and the exported Summary sheet lists the columns that added cost. Detection lives in `manpower_app/costs.py` (`detect_extra_cost_columns`).

**Suppliers sheet (BU configuration).** The BU configuration Excel has a *Suppliers* sheet listing each manpower supplier once (Supplier | Service Charge | Insurance | Risk | Contract End), matched to the payroll Subcontractor sheet's `Sponser` column (`Sponsor` / `Supplier` / `Agency` also work; case doesn't matter). It is saved with the configuration (`suppliers` in `BUConfigurationPayload`) and sent with every upload and re-read; the payroll file's own sheets are not read. A filled cell replaces the amount on every worker row of that supplier. Precedence per worker: service charge = Suppliers sheet, else the row; insurance = Suppliers sheet, else the row's amount, else the configuration's **Default supplier insurance** (Cost Assumptions, `default_supplier_insurance`, blank = 38). No supplier figure lives in code: MGIC's configuration starts with its five suppliers and their insurance (SAED AZKA 46, ARCO 50, Tatweer / Ewan / MAHARA 38; `MGIC_SUPPLIERS` in `manpower_app/suppliers.py`, served by `/assumptions/defaults`), and an MGIC configuration saved before gets them once (`upgradeMgicSuppliers` in `desktop/src/utils/buConfig.ts`). CPC's payroll gives an insurance class (A / B / C) rather than an amount, so the sheet's figures apply. A supplier's Risk replaces the overall risk factor for its workers (each family uses the average over its outsourced workers). The Data Upload card lists each supplier's workers, charge, insurance, risk and contract end and flags mismatches. Bad cells are configuration import errors. Code: `manpower_app/suppliers.py`, `manpower_app/bu_config_io.py`.

## Local Companion Files

Place these files next to `Manpower Tool.py` when available:

- `Ratio.xlsx`: optional ratio and outsourceability research input. If missing, the app falls back to embedded rules.
- `CPC logo.png`: optional logo used in the Streamlit header. If missing, a text placeholder is shown.

## Code Layout

- `Manpower Tool.py`: thin Streamlit launcher.
- `manpower_app/ui_streamlit.py`: Streamlit screens and presentation flow.
- `manpower_app/mappings.py`: pactivity, profession, and job-family mappings.
- `manpower_app/rules.py`: outsourceability and maximum ratio rules.
- `manpower_app/pipeline.py`: workbook loading helpers.
- `manpower_app/costs.py`: in-house and outsourced cost calculations.
- `manpower_app/tenure.py`: tenure detection and tenure protection helpers.
- `manpower_app/ratios.py`: ratio loading, driver values, and minimum in-house calculations.
- `manpower_app/optimization.py`: final optimization solver and legacy stage compatibility helpers.
- `manpower_app/results.py`: optimization result shaping and summary metrics.
- `manpower_app/export.py`: reusable Excel workbook generation helper.

## Saved scenarios

On the Output page, **Save and Compare Scenarios** keeps any run by name (settings, results summary and per-family mix), on this computer per Business Unit (`scenarios:<BU>` in the app's local store). Tick two to four to compare them side by side (results and the settings behind them, with a warning when they came from different payroll files), export the comparison (`POST /scenarios/export`, built by `manpower_app/scenario_export.py`: a *Comparison* sheet and a *Headcount by Family* sheet), or load a scenario's assumptions back into User Assumptions with **Use its settings**.

## App password

The app opens on a password screen. The engine checks the password (`POST /auth/login` in `manpower_api/auth.py`) and returns a session token; every other API route except `/health` answers `401` without it, so the web deploy is protected too, not only the desktop window. Only salted PBKDF2-SHA256 hashes are stored. Sessions last 12 hours and end when the engine restarts (every desktop launch). **Lock** in the top bar signs out.

**Changing it.** **Password** in the top bar changes it from inside the app (current password + new one of at least 10 characters); other open sessions are signed out. The new hash is written to `app_password.hash` in the app's data folder (`MANPOWER_DATA_DIR`, else `%LOCALAPPDATA%\ManpowerOptimization` on Windows, `~/Library/Application Support/ManpowerOptimization` on macOS, `~/.local/share/ManpowerOptimization` elsewhere), so no new installer is needed. Where the hash comes from, first match wins: the `MANPOWER_PASSWORD_HASH` environment variable (web / Docker / Azure; the in-app change is then disabled because the server owns it), the data-folder file, then `DEFAULT_PASSWORD_HASH` in the code (what the installer ships with). `python scripts/set_app_password.py` prints a hash for either of the first and last. To reset a forgotten in-app password, delete `app_password.hash`; the installer's password applies again. Never commit the password itself.

**Guessing.** Five wrong passwords from one computer lock that computer out for five minutes; 50 across all computers lock everyone out for the rest of the window. Behind a reverse proxy (Azure App Service), set `MANPOWER_TRUST_PROXY_HEADERS=1` so the computer is identified by the proxy's `X-Forwarded-For` hop rather than the proxy itself. The interactive API docs (`/docs`, `/openapi.json`) are off unless `MANPOWER_API_DOCS=1`.

## App icon

`python scripts/make_app_icon.py` writes every icon Tauri bundles (`desktop/src-tauri/icons/`, including the multi-size Windows `icon.ico`) plus the web favicon. From 96 px up it uses CPC's own artwork, cut from the official white logo `desktop/public/cpc-logo.png` (595x421, from the cpcholding.com header; also used on the home, password and sidebar screens and, as `CPC logo.png`, by Streamlit) and placed on a dark tile. At 64 px and below those thin lines turn grey, so the taskbar and title-bar sizes use a simplified redraw with thicker arcs. A vector logo from CPC (exported as a 1024 px+ PNG over `cpc-logo.png`) would sharpen the large sizes further. Windows caches icons: after installing a new build, the old icon can persist on pinned shortcuts until they are re-pinned or the icon cache refreshes.

## Desktop App

The Tauri + React desktop app lives in `desktop/`. It calls the local FastAPI wrapper in `manpower_api/`, which reuses the same `manpower_app` model used by Streamlit. Local run commands are in [Quick local testing](#quick-local-testing) (API on **8765**, Vite on **5174** in dev). Cargo writes build output under `desktop/src-tauri/target/`; that directory is ignored and must not be committed. Tauri-generated files under `desktop/src-tauri/gen/` and the PyInstaller sidecar binaries under `desktop/src-tauri/binaries/` are also build outputs (from `cargo tauri` and `scripts/build_api_sidecar.sh` respectively) and are not tracked in git. Packaged runs start one API sidecar per app process, assign a free local port per instance, and stop that sidecar when its window exits so upgrades, uninstalls, and parallel desktop sessions are not blocked; details are in `desktop/README.md` under **Sidecar lifecycle**.

Build desktop artifacts:

```bash
bash scripts/build_desktop_pilot.sh
```

Signing and release guidance is documented in `packaging/signing_and_release.md`.