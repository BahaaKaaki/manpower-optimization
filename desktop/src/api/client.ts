import type {
  AssumptionsCatalog,
  CustomFamilySpec,
  OptimizationResponse,
  Settings,
  SupplierTermsRow,
  TargetSplitResponse,
  UploadResponse,
} from "../types";

/**
 * API origin for fetch calls.
 * - Development (Vite): "" so requests hit the dev server and `vite.config.ts` proxies to FastAPI.
 * - Production web (Docker/Azure): build with `VITE_API_BASE=""` (set in Dockerfile) for same-origin API.
 * - Packaged desktop (Tauri): resolve the sidecar URL via invoke. Tauri is detected with
 *   `__TAURI_INTERNALS__` so a stray `VITE_API_BASE` in the build environment cannot force
 *   same-origin fetches to `http://tauri.localhost` (which has no API).
 */
function normalizeApiBase(base: string): string {
  return base.replace(/\/+$/, "");
}

let apiBasePromise: Promise<string> | null = null;

export function initApiBase(): Promise<string> {
  apiBasePromise ??= resolveApiBase().catch((error) => {
    apiBasePromise = null;
    throw error;
  });
  return apiBasePromise;
}

function isTauriDesktop(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

async function resolveApiBase(): Promise<string> {
  if (import.meta.env.DEV) return "";

  // Packaged desktop must use the sidecar URL even if VITE_API_BASE was set in the shell during build.
  if (isTauriDesktop()) {
    const { invoke } = await import("@tauri-apps/api/core");
    return normalizeApiBase(await invoke<string>("get_manpower_api_base"));
  }

  // Docker/web production builds set VITE_API_BASE (often "").
  if (import.meta.env.VITE_API_BASE !== undefined) {
    return normalizeApiBase(import.meta.env.VITE_API_BASE);
  }

  return "";
}

export async function getApiBase(): Promise<string> {
  return initApiBase();
}

// ── App password session ─────────────────────────────────────────────────────
// POST /auth/login returns a token; every other API call sends it as a Bearer header.
// The token lives in memory and in sessionStorage, so a page reload (web build) keeps the
// session but closing the app or the tab ends it. The engine forgets all tokens when it
// restarts, which is every desktop launch.

const SESSION_STORAGE_KEY = "manpower-session";
let sessionToken: string | null = readStoredToken();
let unauthorizedHandler: (() => void) | null = null;

function readStoredToken(): string | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage.getItem(SESSION_STORAGE_KEY);
  } catch {
    return null;
  }
}

function storeToken(token: string | null) {
  sessionToken = token;
  try {
    if (typeof window === "undefined") return;
    if (token) window.sessionStorage.setItem(SESSION_STORAGE_KEY, token);
    else window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
  } catch {
    // Storage blocked (private mode, policy): the in-memory token still works.
  }
}

export function hasSessionToken(): boolean {
  return Boolean(sessionToken);
}

/** Called whenever the API rejects the session (expired, engine restarted, signed out). */
export function onUnauthorized(handler: (() => void) | null) {
  unauthorizedHandler = handler;
}

async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const apiBase = await getApiBase();
  const headers = new Headers(init.headers);
  if (sessionToken) headers.set("Authorization", `Bearer ${sessionToken}`);
  const response = await fetch(`${apiBase}${path}`, { ...init, headers });
  if (response.status === 401 && !path.startsWith("/auth/login")) {
    storeToken(null);
    unauthorizedHandler?.();
  }
  return response;
}

export type LoginResult = { ok: true } | { ok: false; message: string };

export async function login(password: string): Promise<LoginResult> {
  const apiBase = await getApiBase();
  const response = await fetch(`${apiBase}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  if (response.ok) {
    const payload = (await response.json()) as { token: string };
    storeToken(payload.token);
    return { ok: true };
  }
  let message = "Could not sign in. Try again.";
  try {
    const payload = await response.json();
    if (typeof payload.detail === "string") message = payload.detail;
  } catch {
    // keep the generic message
  }
  return { ok: false, message };
}

/** True when the stored token is still accepted (e.g. after a page reload). */
export async function checkSession(): Promise<boolean> {
  if (!sessionToken) return false;
  const response = await apiFetch("/auth/session");
  return response.ok;
}

export type SessionInfo = { canChangePassword: boolean };

/** Whether this installation lets the user change the password in the app (false when the
 *  server's MANPOWER_PASSWORD_HASH setting owns it). */
export async function fetchSessionInfo(): Promise<SessionInfo> {
  const response = await apiFetch("/auth/session");
  if (!response.ok) return { canChangePassword: false };
  const payload = (await response.json()) as { can_change_password?: boolean };
  return { canChangePassword: payload.can_change_password !== false };
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<LoginResult> {
  const response = await apiFetch("/auth/change-password", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
  if (response.ok) return { ok: true };
  let message = "The password couldn't be changed. Try again.";
  try {
    const payload = await response.json();
    if (typeof payload.detail === "string") message = payload.detail;
  } catch {
    // keep the generic message
  }
  return { ok: false, message };
}

export async function logout(): Promise<void> {
  try {
    if (sessionToken) await apiFetch("/auth/logout", { method: "POST" });
  } finally {
    storeToken(null);
  }
}

async function downloadBlob(path: string, filename: string, failure: string, init: RequestInit = {}) {
  const response = await apiFetch(path, init);
  if (!response.ok) {
    let detail = `${failure} (${response.status})`;
    try {
      const payload = await response.json();
      if (typeof payload.detail === "string") detail = payload.detail;
    } catch {
      // non-JSON error body
    }
    throw new Error(detail);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

async function parseResponse<T>(response: Response, fallbackMessage: string): Promise<T> {
  if (!response.ok) {
    let detail = fallbackMessage;
    try {
      const payload = await response.json();
      detail = payload.detail || fallbackMessage;
    } catch {
      // Preserve the fallback when the server returns non-JSON errors.
    }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}

export async function checkHealth() {
  const apiBase = await getApiBase();
  const response = await fetch(`${apiBase}/health`);
  return response.ok;
}

export async function fetchAssumptions() {
  const response = await apiFetch("/assumptions");
  return parseResponse<AssumptionsCatalog>(response, "Failed to load assumptions catalog.");
}

export type AssumptionDefaults = {
  outsourceability: Record<string, string>;
  max_ratios: Record<string, string>;
  drivers: Record<string, { activity: string; profession: string }[]>;
  profession_mapping: Record<string, string>;
  activity_mapping: Record<string, string>;
  job_family_mapping: Record<string, string>;
  // MGIC's suppliers with their insurance, and the default for any other supplier.
  suppliers?: SupplierTermsRow[];
  default_supplier_insurance?: number;
};

export async function fetchAssumptionDefaults() {
  const response = await apiFetch("/assumptions/defaults");
  return parseResponse<AssumptionDefaults>(response, "Failed to load configuration defaults.");
}

/**
 * Trigger a browser download of the current BU configuration as XLSX. POSTs the
 * payload so the user gets a workbook reflecting their unsaved edits too.
 */
export async function exportBUConfiguration(payload: {
  bu_code: string;
  bu_name?: string;
  configuration: unknown;
}): Promise<void> {
  await downloadBlob(
    "/bu/configuration/export",
    `${payload.bu_code || "manpower-bu"}_configuration.xlsx`,
    "Export failed",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

/** Blank payroll workbook with every column the tool reads + 4 "Extra Cost" placeholders. */
export async function downloadPayrollTemplate(): Promise<void> {
  await downloadBlob("/workbooks/template", "Manpower_Payroll_Template.xlsx", "Template download failed");
}

/** Excel comparison of saved scenarios (Comparison + Headcount by Family sheets). */
export async function exportScenarioComparison(scenarios: unknown[]): Promise<void> {
  await downloadBlob("/scenarios/export", "Manpower_Scenario_Comparison.xlsx", "Comparison export failed", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenarios }),
  });
}

/** The client-facing results workbook (Optimization Results + Summary). */
export async function downloadResults(): Promise<void> {
  await downloadBlob("/exports/results.xlsx", "Manpower_Optimization_Results.xlsx", "Export failed");
}

export type BUConfigurationImportResponse = {
  configuration: {
    outsourceability_overrides: Record<string, string>;
    ratio_overrides: Record<string, string>;
    driver_overrides: Record<string, { activity: string; profession: string }[]>;
    max_outsourced_share?: Record<string, number>;
    saudi_cost_premium: number | null;
    non_saudi_saving?: number | null;
    outsourcing_saving?: number | null;
    outsource_cost_discount: number | null;
    saudization_families?: { family: string; rate: number }[] | null;
  };
  errors: string[];
};

export async function importBUConfiguration(file: File): Promise<BUConfigurationImportResponse> {
  const form = new FormData();
  form.append("file", file);
  const response = await apiFetch("/bu/configuration/import", {
    method: "POST",
    body: form,
  });
  return parseResponse<BUConfigurationImportResponse>(response, "Import failed.");
}

export async function uploadWorkbook(
  file: File,
  customFamilies: CustomFamilySpec[] = [],
  buConfiguration: unknown = null,
) {
  const formData = new FormData();
  formData.append("file", file);
  if (customFamilies.length > 0) {
    formData.append("custom_families", JSON.stringify(customFamilies));
  }
  if (buConfiguration && typeof buConfiguration === "object") {
    formData.append("bu_configuration", JSON.stringify(buConfiguration));
  }
  const response = await apiFetch("/workbooks/upload", {
    method: "POST",
    body: formData,
  });
  return parseResponse<UploadResponse>(response, "Workbook upload failed.");
}

export async function reprocessWithMappings(
  customFamilies: CustomFamilySpec[],
  payrollPairOverrides: Record<string, string> = {},
) {
  const response = await apiFetch("/workbooks/reprocess", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      custom_families: customFamilies,
      payroll_pair_overrides: payrollPairOverrides,
    }),
  });
  return parseResponse<UploadResponse>(response, "Reprocessing with new mappings failed.");
}

/**
 * Read the uploaded payroll again with a BU configuration's mappings (after the user switches BU
 * or imports a new configuration), without uploading the file again.
 */
export async function reprocessWithConfiguration(customFamilies: CustomFamilySpec[], buConfiguration: unknown) {
  const response = await apiFetch("/workbooks/reprocess", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ custom_families: customFamilies, bu_configuration: buConfiguration }),
  });
  return parseResponse<UploadResponse>(response, "Reading the payroll with the new configuration failed.");
}

export async function calculateTargetSplit(settings: Settings) {
  const response = await apiFetch("/optimization/target-split", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
  });
  return parseResponse<TargetSplitResponse>(response, "Target split calculation failed.");
}

export async function runOptimization(settings: Settings) {
  const response = await apiFetch("/optimization/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
  });
  return parseResponse<OptimizationResponse>(response, "Optimization failed.");
}

export async function restoreResults() {
  const response = await apiFetch("/optimization/results");
  if (response.status === 204) return null;
  if (!response.ok) return null;
  return response.json() as Promise<OptimizationResponse>;
}
