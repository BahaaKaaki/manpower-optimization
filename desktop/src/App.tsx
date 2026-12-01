import { ChangeEvent, DragEvent, useEffect, useMemo, useRef, useState } from "react";

import {
  calculateTargetSplit as calculateTargetSplitRequest,
  checkHealth,
  checkSession,
  downloadPayrollTemplate,
  downloadResults as downloadResultsRequest,
  hasSessionToken,
  initApiBase,
  logout,
  onUnauthorized,
  restoreResults,
  runOptimization as runOptimizationRequest,
  reprocessWithConfiguration,
  uploadWorkbook as uploadWorkbookRequest,
} from "./api/client";
import { missingCostColumnCount } from "./components/CostColumnsCheck";
import { AppShell, type StageBadge } from "./features/AppShell";
import { AssumptionsPanel } from "./features/AssumptionsPanel";
import { BUConfigurationPanel } from "./features/BUConfigurationPanel";
import { ChangePasswordDialog } from "./features/ChangePasswordDialog";
import { LockScreen } from "./features/LockScreen";
import { UserGuide } from "./features/UserGuide";
import { BUSelectionWorkspace, BUSINESS_UNITS } from "./features/BUSelectionWorkspace";
import { HomePage } from "./features/HomePage";
import { ModeSelectionWorkspace } from "./features/ModeSelectionWorkspace";
import { ResultsDashboard } from "./features/ResultsDashboard";
import { ScenarioControls } from "./features/ScenarioControls";
import { UploadWorkspace } from "./features/UploadWorkspace";
import type {
  ActivityProfession,
  AppStage,
  BUConfiguration,
  BusinessUnitCode,
  BusyAction,
  CustomFamilySpec,
  DetailTab,
  OptimizationResponse,
  Settings,
  UnmappedPair,
  UploadResponse,
} from "./types";
import {
  DEFAULT_SAUDIZATION_FIELDS,
  type SaudizationField,
  defaultSaudizationRates,
  effectiveSaudizationRates,
  saudizationFieldsFromConfig,
  saudizationFieldsSignature,
} from "./utils/saudization";

async function mergeActiveBUConfiguration(
  settings: Settings,
  activeBU: BusinessUnitCode | null,
): Promise<Settings> {
  const config = activeBU
    ? await persistGet<BUConfiguration | null>(`bu:${activeBU}:configuration`, null)
    : null;
  // Saudization by Job Family: send exactly the families this BU's configuration shows,
  // with the values on screen (or the configured starting value if untouched).
  const familySaudizationRates = effectiveSaudizationRates(
    saudizationFieldsFromConfig(config),
    settings.family_saudization_rates,
  );
  if (!config) {
    return {
      ...settings,
      bu_code: activeBU,
      family_saudization_rates: familySaudizationRates,
    };
  }
  return {
    ...settings,
    bu_code: activeBU,
    family_saudization_rates: familySaudizationRates,
    outsource_cost_discount:
      config.outsource_cost_discount !== undefined && config.outsource_cost_discount !== null
        ? config.outsource_cost_discount
        : settings.outsource_cost_discount,
    max_ratio_overrides: { ...settings.max_ratio_overrides, ...config.ratio_overrides },
    // The override fields below ride along as extra properties on the API request shape
    // (manpower_api/app.py:OptimizationSettingsRequest accepts them directly).
    outsourceability_overrides: config.outsourceability_overrides,
    max_outsourced_share_overrides: config.max_outsourced_share ?? {},
    activity_mapping: config.activity_mapping ?? {},
    profession_mapping: config.profession_mapping ?? {},
    job_family_mapping: config.job_family_mapping ?? {},
    driver_overrides: config.driver_overrides,
  } as Settings & {
    outsourceability_overrides: Record<string, string>;
    max_outsourced_share_overrides: Record<string, number>;
    activity_mapping: Record<string, string>;
    profession_mapping: Record<string, string>;
    job_family_mapping: Record<string, string>;
    driver_overrides: Record<string, { activity: string; profession: string }[]>;
  };
}
import {
  DEFAULT_NON_SAUDI_SAVING,
  DEFAULT_OUTSOURCING_SAVING,
  DEFAULT_SAUDI_COST_PREMIUM,
  buConfigKey,
  ensureMgicConfiguration,
  hasMappings,
  mappingSignature,
  upgradeMgicEngineerOutsourceability,
  upgradeMgicSuppliers,
  upgradeOldDefaultPremium,
} from "./utils/buConfig";
import { persistGet, persistSet } from "./utils/persistence";

/** The settings a run used, without the BU's mapping tables (saved scenarios stay small). */
function scenarioSettings(merged: Settings): Settings {
  const copy: Record<string, unknown> = { ...merged };
  for (const key of [
    "activity_mapping",
    "profession_mapping",
    "job_family_mapping",
    "driver_overrides",
    "outsourceability_overrides",
    "max_outsourced_share_overrides",
  ]) {
    delete copy[key];
  }
  return copy as Settings;
}

const defaultSettings: Settings = {
  enforce_saudization: true,
  saudization_rate: 0.3,
  risk_factor: 0.25,
  negotiated_rates: false,
  negotiated_insurance_cost: 0,
  negotiated_service_margin: 0,
  protect_tenured_inhouse: false,
  tenure_threshold_years: 5,
  family_saudization_rates: defaultSaudizationRates(DEFAULT_SAUDIZATION_FIELDS),
  protect_high_performers: false,
  high_performer_threshold: 4.0,
  saudi_cost_premium: DEFAULT_SAUDI_COST_PREMIUM,
  use_payroll_saudi_costs: false,
  non_saudi_saving: DEFAULT_NON_SAUDI_SAVING,
  outsourcing_saving: DEFAULT_OUTSOURCING_SAVING,
  outsource_cost_discount: null,
  max_ratio_overrides: {},
  optimization_mode: "current",
  target_headcounts: {},
  target_activity_splits: {},
  custom_families: [],
};

const ENGINE_POLL_MS = 400;

/** What the sign-in screen says while the engine starts, by how long it has been starting. */
function engineStartingStatus(elapsedMs: number): string {
  if (elapsedMs < 6_000) return "Starting the engine…";
  if (elapsedMs < 90_000) {
    return "Starting the engine… The first start after installing can take up to a minute.";
  }
  return "The engine is taking longer than usual. If nothing changes, close the tool and open it again.";
}

function isDebugEnabled(): boolean {
  if (typeof window === "undefined") return false;
  const params = new URLSearchParams(window.location.search);
  return params.get("debug") === "1" || window.localStorage.getItem("cpc-debug") === "1";
}

export default function App() {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  // App password: nothing but the lock screen renders until the engine accepts it.
  const [locked, setLocked] = useState(true);
  const [apiReady, setApiReady] = useState(false);
  const [status, setStatus] = useState(() => engineStartingStatus(0));
  const [error, setError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<BusyAction>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [uploadInfo, setUploadInfo] = useState<UploadResponse | null>(null);
  const [targetRows, setTargetRows] = useState<Record<string, unknown>[]>([]);
  const [optimization, setOptimization] = useState<OptimizationResponse | null>(null);
  const [restoredOptimization, setRestoredOptimization] = useState<OptimizationResponse | null>(null);
  const [settings, setSettings] = useState<Settings>(defaultSettings);
  const [detailTab, setDetailTab] = useState<DetailTab>("insights");
  const [activeStage, setActiveStage] = useState<AppStage>("home");
  const [debugEnabled] = useState(isDebugEnabled);
  // unmappedPairs surfaces from the upload response; with mappings now owned by the BU
  // Excel, encountering an unmapped pair is an error condition — the UploadWorkspace
  // hard-blocks until the user fixes the BU's Excel and re-uploads.
  const [unmappedPairs, setUnmappedPairs] = useState<UnmappedPair[]>([]);
  const [activeBU, setActiveBU] = useState<BusinessUnitCode | null>(null);
  const [configuringBU, setConfiguringBU] = useState<BusinessUnitCode | null>(null);
  const [guideOpen, setGuideOpen] = useState<boolean>(false);
  const [passwordDialogOpen, setPasswordDialogOpen] = useState<boolean>(false);
  // True once the active BU has at least one of profession/activity/job-family
  // mappings populated. When false, the Upload screen renders a hard-block
  // card instead of the drop zone. Polled when activeBU changes and after
  // the Configuration panel closes (the user may have just uploaded a config).
  const [isBUConfigured, setIsBUConfigured] = useState<boolean>(false);
  // Fields of the "Saudization by Job Family" block, chosen by the active BU's configuration.
  const [saudizationFields, setSaudizationFields] = useState<SaudizationField[]>(DEFAULT_SAUDIZATION_FIELDS);
  const appliedSaudizationSignature = useRef(saudizationFieldsSignature(DEFAULT_SAUDIZATION_FIELDS));
  // The cost assumptions (Saudi premium, non-Saudi and outsourcing savings) the active BU's
  // configuration starts the Inputs screen with; the screen values are reset only when these
  // change, so closing the panel keeps on-screen edits.
  const appliedPremiumRef = useRef<string | null>(null);
  const [configuredPremium, setConfiguredPremium] = useState<number | null>(null);
  const [configuredSavings, setConfiguredSavings] = useState<{ nonSaudi: number | null; outsourcing: number | null }>({
    nonSaudi: null,
    outsourcing: null,
  });
  // The settings the last run actually used (the BU's values included), for saved scenarios.
  const [lastRunSettings, setLastRunSettings] = useState<Settings | null>(null);
  // Which BU and mapping tables the payroll on screen was read with (null = no payroll).
  const uploadSignatureRef = useRef<string | null>(null);

  // Any 401 from the engine (session expired, engine restarted) brings the lock back.
  useEffect(() => {
    onUnauthorized(() => {
      setLocked(true);
      setStatus("Session ended - enter the password again");
    });
    return () => onUnauthorized(null);
  }, []);

  // Hydrate persisted custom_families on boot. Until the persistence layer reports back,
  // settings.custom_families is empty (the default). After hydration, any prior session's
  // user-defined families come back automatically.
  useEffect(() => {
    let cancelled = false;
    void persistGet<CustomFamilySpec[]>("custom_families", []).then((stored) => {
      if (cancelled || stored.length === 0) return;
      setSettings((current) => ({ ...current, custom_families: stored }));
    });
    void persistGet<BusinessUnitCode | null>("active_bu", null).then((stored) => {
      if (cancelled || !stored) return;
      setActiveBU(stored);
    });
    // MGIC's seed happens inside BUConfigurationPanel the first time it opens,
    // so the seed and the read don't race each other.
    return () => {
      cancelled = true;
    };
  }, []);

  // Persist custom_families on every change. Save is fire-and-forget; persistence is
  // best-effort, not on the critical path.
  useEffect(() => {
    void persistSet("custom_families", settings.custom_families);
  }, [settings.custom_families]);

  useEffect(() => {
    if (activeBU) void persistSet("active_bu", activeBU);
  }, [activeBU]);

  // Compute whether the active BU has any mapping data configured. Refresh
  // whenever the active BU changes OR whenever the Configuration panel closes
  // (the user may have just uploaded the BU's Excel and now is_empty is false).
  useEffect(() => {
    let cancelled = false;
    if (!activeBU) {
      setIsBUConfigured(false);
      return () => {
        cancelled = true;
      };
    }
    const bu = activeBU;
    void (async () => {
      let stored = await persistGet<BUConfiguration | null>(buConfigKey(bu), null);
      // MGIC ships with the tool's built-in configuration: save it on first use, so a fresh
      // install can upload MGIC's payroll without opening its panel first. That needs the
      // engine, so it waits until the tool is unlocked.
      if (bu === "MGIC" && !hasMappings(stored) && apiReady && !locked) {
        try {
          stored = await ensureMgicConfiguration();
        } catch {
          // The Configuration panel seeds it too; the upload screen says what to do.
        }
      }
      if (bu === "MGIC" && apiReady && !locked) {
        try {
          stored = await upgradeMgicSuppliers(bu, stored);
        } catch {
          // Tried again next time; until then the payroll rows and the default insurance apply.
        }
      }
      stored = await upgradeOldDefaultPremium(bu, stored);
      stored = await upgradeMgicEngineerOutsourceability(bu, stored);
      if (cancelled) return;
      setConfiguredPremium(stored?.saudi_cost_premium ?? null);
      setConfiguredSavings({
        nonSaudi: stored?.non_saudi_saving ?? null,
        outsourcing: stored?.outsourcing_saving ?? null,
      });
      // The configuration decides which Saudization fields show. Reset their values only
      // when the list itself changed, so closing the panel doesn't wipe on-screen edits.
      const premium = stored?.saudi_cost_premium ?? DEFAULT_SAUDI_COST_PREMIUM;
      const nonSaudiSaving = stored?.non_saudi_saving ?? DEFAULT_NON_SAUDI_SAVING;
      const outsourcingSaving = stored?.outsourcing_saving ?? DEFAULT_OUTSOURCING_SAVING;
      const premiumKey = `${bu}:${premium}:${nonSaudiSaving}:${outsourcingSaving}`;
      if (premiumKey !== appliedPremiumRef.current) {
        appliedPremiumRef.current = premiumKey;
        setSettings((current) => ({
          ...current,
          saudi_cost_premium: premium,
          non_saudi_saving: nonSaudiSaving,
          outsourcing_saving: outsourcingSaving,
        }));
      }
      const fields = saudizationFieldsFromConfig(stored);
      const signature = saudizationFieldsSignature(fields);
      if (signature !== appliedSaudizationSignature.current) {
        appliedSaudizationSignature.current = signature;
        setSaudizationFields(fields);
        setSettings((current) => ({ ...current, family_saudization_rates: defaultSaudizationRates(fields) }));
      }
      const configured = hasMappings(stored);
      setIsBUConfigured(configured);
      // The payroll on screen was read with another BU's (or an older) configuration: read it
      // again with this one, so its job families match the rules the next run uses.
      const mappings = mappingSignature(bu, stored);
      if (uploadSignatureRef.current !== null && uploadSignatureRef.current !== mappings) {
        uploadSignatureRef.current = mappings;
        void rereadPayroll(bu, configured ? stored : null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [activeBU, configuringBU, apiReady, locked]);


  // With BU Excel owning all mappings, the workflow has no separate "Mappings" stage.
  // If the uploaded payroll has unmapped (activity, profession) pairs, UploadWorkspace
  // hard-blocks until the user fixes the BU's Excel — we don't gate downstream stages
  // here, but `uploadCleared` reflects whether the upload landed without unmapped pairs.
  const uploadCleared = uploadInfo !== null && unmappedPairs.length === 0;

  const reachableStages = useMemo<Set<AppStage>>(() => {
    const reachable = new Set<AppStage>(["home", "bu-selection"]);
    if (activeBU) reachable.add("upload");
    if (uploadCleared) {
      reachable.add("mode");
      reachable.add("ready");
    }
    if (uploadCleared && optimization) reachable.add("results");
    return reachable;
  }, [activeBU, uploadCleared, optimization]);

  // Stage to display = user's selection when its data is still present, otherwise the
  // highest reachable stage. Lets the user navigate freely between any stage that has
  // data without destroying later stages on backwards navigation.
  const stage: AppStage = useMemo(() => {
    if (reachableStages.has(activeStage)) return activeStage;
    if (uploadCleared && optimization) return "results";
    if (uploadCleared) return "ready";
    if (activeBU) return "upload";
    return "bu-selection";
  }, [activeStage, reachableStages, optimization, uploadCleared, activeBU]);

  // Per-step badges: surface real state in the sidebar (filename / unmapped count /
  // current vs target mode / optimization status) so the user can read progress at a
  // glance without clicking each step.
  const stageBadges = useMemo<Partial<Record<AppStage, StageBadge>>>(() => {
    const badges: Partial<Record<AppStage, StageBadge>> = {};

    if (uploadError) {
      badges.upload = { label: "Validation failed", tone: "danger" };
    } else if (busyAction === "upload") {
      badges.upload = { label: "Uploading…", tone: "info" };
    } else if (uploadInfo) {
      const filename = uploadInfo.filename ?? "Workbook loaded";
      const compact = filename.length > 22 ? `${filename.slice(0, 20)}…` : filename;
      badges.upload = { label: compact, tone: "positive" };
    }

    // When uploadInfo is present but unmapped pairs exist, the upload step badge
    // already reflects the trouble via tone="danger" set above. No separate Mappings
    // badge anymore.
    if (uploadInfo && unmappedPairs.length > 0) {
      badges.upload = { label: `${unmappedPairs.length} unmapped`, tone: "danger" };
    } else if (uploadInfo && missingCostColumnCount(uploadInfo.cost_columns) > 0) {
      const missing = missingCostColumnCount(uploadInfo.cost_columns);
      badges.upload = { label: `${missing} cost column${missing === 1 ? "" : "s"} missing`, tone: "warning" };
    }

    if (activeBU) {
      const bu = BUSINESS_UNITS.find((b) => b.code === activeBU);
      if (bu) badges["bu-selection"] = { label: bu.code.replace(/_/g, " "), tone: "positive" };
    } else {
      badges["bu-selection"] = { label: "Select a BU", tone: "warning" };
    }

    if (uploadCleared) {
      badges.mode = {
        label: settings.optimization_mode === "target" ? "Target plan" : "Current",
        tone: settings.optimization_mode === "target" ? "info" : "neutral",
      };
      badges.ready = {
        label: settings.optimization_mode === "target" ? "Target plan" : "Current",
        tone: settings.optimization_mode === "target" ? "info" : "neutral",
      };
    }

    if (busyAction === "optimize") {
      badges.results = { label: "Optimizing…", tone: "info" };
    } else if (optimization) {
      const status = optimization.summary?.optimization_status ?? "";
      const isOptimal = status === "Optimal";
      badges.results = {
        label: isOptimal ? "Optimal" : status || "Done",
        tone: isOptimal ? "positive" : "warning",
      };
    } else if (uploadCleared) {
      badges.results = { label: "Run optimization", tone: "neutral" };
    }

    return badges;
  }, [
    uploadInfo,
    uploadError,
    busyAction,
    unmappedPairs.length,
    uploadCleared,
    optimization,
    settings.optimization_mode,
    settings.custom_families.length,
    activeBU,
  ]);

  // Wait for the engine: ask straight away, then every few hundred milliseconds until it answers.
  // Until it listens, the browser reports "Failed to fetch"; that is expected while it starts, so
  // the screen shows how long the wait is instead of the raw error.
  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const startedAt = Date.now();
    async function waitForEngine() {
      try {
        await initApiBase();
        if (cancelled) return;
        if (await checkHealth()) {
          if (cancelled) return;
          setApiReady(true);
          setStatus("Ready");
          // A reload of the web build keeps its session token; reuse it if still valid.
          let resumed = false;
          if (hasSessionToken()) {
            try {
              resumed = await checkSession();
            } catch {
              resumed = false; // stay on the password screen; the engine itself is up
            }
          }
          if (resumed && !cancelled) {
            setLocked(false);
            void restoreExistingResults();
          }
          return;
        }
      } catch {
        // Not listening yet.
      }
      if (cancelled) return;
      setApiReady(false);
      setStatus(engineStartingStatus(Date.now() - startedAt));
      timer = window.setTimeout(() => void waitForEngine(), ENGINE_POLL_MS);
    }
    void waitForEngine();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, []);

  function handleUnlocked() {
    setLocked(false);
    setStatus("Ready");
    void restoreExistingResults();
  }

  async function lockApp() {
    await logout();
    setLocked(true);
    setStatus("Locked");
  }

  async function restoreExistingResults() {
    try {
      const payload = await restoreResults();
      if (!payload) return;
      setRestoredOptimization(payload);
      setStatus("Previous results available");
    } catch {
      // Results are optional on first launch.
    }
  }

  function restorePreviousScenarioInternal(payload: OptimizationResponse) {
    setOptimization(payload);
    setLastRunSettings(null);
    setDetailTab("insights");
    setActiveStage("results");
    setStatus("Previous results restored");
  }

  async function withBusy(action: Exclude<BusyAction, null>, callback: () => Promise<void>) {
    setBusyAction(action);
    setError(null);
    try {
      await callback();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setStatus("Action failed");
    } finally {
      setBusyAction(null);
    }
  }

  function consumeUploadResponse(payload: UploadResponse) {
    setUploadInfo(payload);
    setUnmappedPairs(payload.unmapped_pairs ?? []);
    // Phase 3: if the uploaded payroll has no Manpower Performance column,
    // force the high-performer protection toggle off so the UI state matches
    // what the engine can actually enforce (otherwise the toggle would stay
    // "on" visually but greyed out, which is confusing).
    if (payload.has_performance_column === false && settings.protect_high_performers) {
      updateSetting("protect_high_performers", false);
    }
    // Same for tenure protection: it needs a Hire Date (or tenure) column in the Inhouse sheet.
    if (!payload.tenure_source_column && settings.protect_tenured_inhouse) {
      updateSetting("protect_tenured_inhouse", false);
    }
    // R6: seed the target-mode activity plan from the uploaded payroll's current
    // per-(family, activity) headcounts. The user then edits only the cells that
    // change; the full map is sent on optimize so driver-based minimums (Safety
    // Officers, Foremen, Supervisors) recompute against the whole plan. A fresh
    // upload re-seeds (a new payroll is a new baseline).
    const breakdown = payload.family_activity_breakdown;
    if (breakdown && Object.keys(breakdown).length > 0) {
      const seeded: Record<string, Record<string, number>> = {};
      for (const [family, byActivity] of Object.entries(breakdown)) {
        seeded[family] = { ...byActivity };
      }
      updateSetting("target_activity_splits", seeded);
    }
  }

  // Read the uploaded payroll again after the BU (or its configuration) changed. Without a
  // configuration the payroll can't be read with this BU's rules, so it is cleared instead.
  async function rereadPayroll(bu: BusinessUnitCode, config: BUConfiguration | null) {
    setOptimization(null);
    setRestoredOptimization(null);
    setLastRunSettings(null);
    setTargetRows([]);
    const buName = BUSINESS_UNITS.find((unit) => unit.code === bu)?.name ?? bu;
    if (!config) {
      uploadSignatureRef.current = null;
      setUploadInfo(null);
      setUnmappedPairs([]);
      setStatus(`Configure ${buName}, then upload its payroll`);
      return;
    }
    setBusyAction("upload");
    setError(null);
    try {
      setStatus("Reading the payroll again...");
      const payload = await reprocessWithConfiguration(settings.custom_families, config);
      consumeUploadResponse(payload);
      const unresolved = payload.unmapped_pairs?.length ?? 0;
      setStatus(
        unresolved > 0
          ? `${unresolved} unmapped role${unresolved === 1 ? "" : "s"} - update BU Excel`
          : `Payroll read with ${buName}'s configuration`,
      );
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setStatus("Action failed");
    } finally {
      setBusyAction(null);
    }
  }

  async function uploadWorkbook(file: File) {
    if (!file.name.toLowerCase().endsWith(".xlsx")) {
      setUploadError("The file must be an .xlsx Excel workbook. Please check the file format and try again.");
      return;
    }

    setBusyAction("upload");
    setUploadError(null);
    setError(null);
    try {
      setStatus("Processing...");
      // Pull the active BU's saved configuration so its mappings (profession, activity,
      // job family) are applied to the payroll on the first pass — no separate Mappings
      // stage anymore.
      const buConfiguration = activeBU
        ? await persistGet<BUConfiguration | null>(`bu:${activeBU}:configuration`, null)
        : null;
      const payload = await uploadWorkbookRequest(file, settings.custom_families, buConfiguration);
      consumeUploadResponse(payload);
      uploadSignatureRef.current = mappingSignature(activeBU, buConfiguration);
      setUploadError(null);
      setTargetRows([]);
      setOptimization(null);
      setRestoredOptimization(null);
      setDetailTab("insights");
      const unresolved = payload.unmapped_pairs?.length ?? 0;
      if (unresolved > 0) {
        // Stay on the Upload stage; UploadWorkspace renders an alert pointing the user
        // back to the BU's Excel to add the missing mappings.
        setStatus(`${unresolved} unmapped role${unresolved === 1 ? "" : "s"} - update BU Excel`);
      } else {
        setActiveStage("mode");
        setStatus(`${payload.job_family_count} job families`);
      }
    } catch (caught) {
      setUploadError(caught instanceof Error ? caught.message : String(caught));
      setStatus("Validation failed");
    } finally {
      setBusyAction(null);
    }
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (file) void uploadWorkbook(file);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);
    const file = event.dataTransfer.files?.[0];
    if (file) void uploadWorkbook(file);
  }

  async function calculateTargetSplit() {
    // Internal helper used by runOptimization. Not bound to a user-visible action since
    // the "Policy Check" stage was removed; the min-headcount data is still surfaced in
    // the Decision view's audit table.
    setStatus("Checking minimum headcounts...");
    const payload = await calculateTargetSplitRequest(settings);
    setTargetRows(payload.rows);
  }

  async function runOptimization() {
    await withBusy("optimize", async () => {
      const settingsWithBU = await mergeActiveBUConfiguration(settings, activeBU);
      if (targetRows.length === 0) {
        const targetPayload = await calculateTargetSplitRequest(settingsWithBU);
        setTargetRows(targetPayload.rows);
      }
      setStatus("Running optimization...");
      const payload = await runOptimizationRequest(settingsWithBU);
      setOptimization(payload);
      setLastRunSettings(scenarioSettings(settingsWithBU));
      setDetailTab("insights");
      setActiveStage("results");
      setStatus("Optimization complete");
    });
  }

  async function downloadResults() {
    try {
      await downloadResultsRequest();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setStatus("Export failed");
    }
  }

  async function downloadTemplate() {
    try {
      await downloadPayrollTemplate();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  function updateSetting<K extends keyof Settings>(key: K, value: Settings[K]) {
    setSettings((current) => ({ ...current, [key]: value }));
  }

  function restorePreviousScenario() {
    if (!restoredOptimization) return;
    restorePreviousScenarioInternal(restoredOptimization);
  }

  function handleNavigate(target: AppStage) {
    // Pure navigation: just change the displayed stage. Data for later stages stays around
    // so the user can come back forward without re-running. Data is only cleared when the
    // user uploads a new workbook (which is an explicit reset).
    setActiveStage(target);
  }

  if (locked) {
    return (
      <div className="layout-root layout-root--home">
        <LockScreen apiReady={apiReady} status={status} onUnlocked={handleUnlocked} />
      </div>
    );
  }

  return (
    <>
    <AppShell
      stage={stage}
      reachableStages={reachableStages}
      stageBadges={stageBadges}
      apiReady={apiReady}
      status={status}
      canRun={Boolean(uploadInfo)}
      canResumeResults={Boolean(restoredOptimization) && !optimization}
      onResumeResults={restorePreviousScenario}
      onDownload={optimization ? () => void downloadResults() : undefined}
      onOpenGuide={() => setGuideOpen(true)}
      onLock={() => void lockApp()}
      onChangePassword={() => setPasswordDialogOpen(true)}
      onNavigate={handleNavigate}
    >
      {error ? (
        <div className="error-banner">
          <div className="error-banner-body">
            <strong>Something went wrong</strong>
            <p>{error}</p>
          </div>
          <button className="error-banner-dismiss" onClick={() => setError(null)} aria-label="Dismiss">×</button>
        </div>
      ) : null}

      {stage === "home" ? (
        <HomePage onStart={() => setActiveStage("bu-selection")} />
      ) : stage === "bu-selection" && configuringBU ? (
        <BUConfigurationPanel
          // Force a fresh component instance whenever the BU changes so no
          // state from a previously-opened BU's panel can leak into this one.
          key={configuringBU}
          buCode={configuringBU}
          buName={BUSINESS_UNITS.find((b) => b.code === configuringBU)?.name ?? configuringBU}
          onClose={() => setConfiguringBU(null)}
          onSaved={(code) => {
            // Saving sets this BU as the active one and advances straight to upload.
            // The Configuration save is the "use it" gesture, so the user doesn't have
            // to click the tile a second time after configuring.
            setActiveBU(code);
            setConfiguringBU(null);
            setActiveStage("upload");
          }}
        />
      ) : stage === "bu-selection" ? (
        <BUSelectionWorkspace
          activeBU={activeBU}
          onUse={(code) => {
            setActiveBU(code);
            setActiveStage("upload");
          }}
          onConfigure={(code) => setConfiguringBU(code)}
        />
      ) : stage === "mode" && uploadInfo ? (
        <ModeSelectionWorkspace settings={settings} onUpdate={updateSetting} />
      ) : stage === "results" && optimization ? (
        <ResultsDashboard
          optimization={optimization}
          targetRows={targetRows}
          detailTab={detailTab}
          onDetailTabChange={setDetailTab}
          debugEnabled={debugEnabled}
          bu={activeBU}
          settings={lastRunSettings ?? settings}
          payrollFile={uploadInfo?.filename ?? null}
          onUseScenarioSettings={(saved) => {
            // Keep the families defined in the app; take every assumption from the scenario (an
            // assumption the scenario predates keeps its value on screen).
            setSettings((current) => ({ ...current, ...saved, custom_families: current.custom_families }));
            setActiveStage("ready");
            setStatus("Scenario settings loaded - run to see the result");
          }}
        />
      ) : (
        <>
          {stage === "upload" ? (
            <UploadWorkspace
              apiReady={apiReady}
              busyAction={busyAction}
              uploadInfo={uploadInfo}
              uploadError={uploadError}
              isDragging={isDragging}
              fileInputRef={fileInputRef}
              onFileChange={handleFileChange}
              onDrop={handleDrop}
              onDragStateChange={setIsDragging}
              onCalculateTargetSplit={() => void calculateTargetSplit()}
              restoredResultsAvailable={Boolean(restoredOptimization)}
              onRestoreResults={restorePreviousScenario}
              debugEnabled={debugEnabled}
              unmappedPairs={unmappedPairs}
              onDownloadTemplate={() => void downloadTemplate()}
              activeBUName={activeBU ? (BUSINESS_UNITS.find((b) => b.code === activeBU)?.name ?? activeBU) : null}
              isBUConfigured={isBUConfigured}
              onOpenBUConfiguration={() => {
                if (activeBU) {
                  setConfiguringBU(activeBU);
                  setActiveStage("bu-selection");
                }
              }}
            />
          ) : null}

          {stage !== "upload" && uploadCleared ? (
            <ScenarioControls
              settings={settings}
              onUpdate={updateSetting}
              families={uploadInfo.families ?? []}
              hasPerformanceColumn={uploadInfo.has_performance_column ?? false}
              hasTenureColumn={Boolean(uploadInfo.tenure_source_column)}
              saudizationFields={saudizationFields}
              configuredSaudiPremium={configuredPremium}
              configuredNonSaudiSaving={configuredSavings.nonSaudi}
              configuredOutsourcingSaving={configuredSavings.outsourcing}
            />
          ) : null}

          {stage !== "upload" && uploadCleared ? (
            <div className={`action-bar${stage === "ready" ? " action-bar--sticky" : ""}`}>
              <div className="action-bar-text">
                <p className="eyebrow">Ready</p>
                <h3>Run Optimization</h3>
              </div>
              <div className="action-bar-buttons">
                <button className="btn btn-primary" disabled={busyAction === "optimize"} onClick={() => void runOptimization()}>
                  {busyAction === "optimize" ? <><span className="spinner" /> Optimizing...</> : "Run Optimization"}
                </button>
                {optimization ? (
                  <button
                    className="btn btn-secondary"
                    onClick={() => setActiveStage("results")}
                    title="Open the latest optimization results"
                  >
                    Open last results
                  </button>
                ) : null}
              </div>
            </div>
          ) : null}
        </>
      )}

      {apiReady && debugEnabled && stage !== "home" ? <AssumptionsPanel /> : null}
    </AppShell>
    <UserGuide open={guideOpen} onClose={() => setGuideOpen(false)} />
    <ChangePasswordDialog open={passwordDialogOpen} onClose={() => setPasswordDialogOpen(false)} />
    </>
  );
}
