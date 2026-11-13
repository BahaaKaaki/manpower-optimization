import type { OptimizationMode, OptimizationResponse, OptimizationSummary, Settings } from "../types";
import { formatCurrency, formatNumber, formatPercent } from "./format";
import { persistGet, persistSet } from "./persistence";

/** A run the user saved by name, kept on this computer per Business Unit. */
export type SavedScenario = {
  id: string;
  name: string;
  savedAt: string;
  payrollFile: string | null;
  mode: OptimizationMode;
  settings: Settings;
  summary: OptimizationSummary;
  // Per family: the final mix and cost (enough to compare; the full run isn't stored).
  results: Array<Record<string, number | string>>;
};

const RESULT_FIELDS = [
  "Job Family",
  "Saudi Labor",
  "In-House Non-Saudi Labor",
  "Outsourced Labor",
  "Total Employees Headcount",
  "Total Cost (SAR)",
];
export const MAX_COMPARED = 4;

function storageKey(bu: string) {
  return `scenarios:${bu}`;
}

export async function loadScenarios(bu: string | null): Promise<SavedScenario[]> {
  if (!bu) return [];
  try {
    const stored = await persistGet<SavedScenario[]>(storageKey(bu), []);
    return Array.isArray(stored) ? stored : [];
  } catch {
    return [];
  }
}

export async function storeScenarios(bu: string | null, scenarios: SavedScenario[]): Promise<void> {
  if (!bu) return;
  await persistSet(storageKey(bu), scenarios);
}

export function uniqueScenarioName(name: string, existing: SavedScenario[], ignoreId?: string): string {
  const taken = new Set(existing.filter((s) => s.id !== ignoreId).map((s) => s.name.toLowerCase()));
  const base = name.trim() || "Scenario";
  let candidate = base;
  let counter = 2;
  while (taken.has(candidate.toLowerCase())) {
    candidate = `${base} (${counter})`;
    counter += 1;
  }
  return candidate;
}

export function buildScenario(
  name: string,
  optimization: OptimizationResponse,
  settings: Settings,
  payrollFile: string | null,
): SavedScenario {
  const mode = (optimization.summary.optimization_mode ?? settings.optimization_mode ?? "current") as OptimizationMode;
  return {
    id: `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`,
    name,
    savedAt: new Date().toISOString(),
    payrollFile,
    mode,
    settings: JSON.parse(JSON.stringify(settings)) as Settings,
    summary: { ...optimization.summary },
    results: optimization.results.map((row) =>
      Object.fromEntries(RESULT_FIELDS.filter((field) => field in row).map((field) => [field, row[field]])),
    ),
  };
}

export function suggestedScenarioName(settings: Settings, existing: SavedScenario[]): string {
  const base = settings.optimization_mode === "target" ? "Target plan" : "Current manpower";
  return uniqueScenarioName(`${base} ${existing.length + 1}`, existing);
}

function savings(scenario: SavedScenario): number | null {
  const current = scenario.summary.current_payroll_cost;
  const optimized = scenario.summary.optimized_payroll ?? scenario.summary.total_cost;
  if (scenario.mode !== "current" || !current) return null;
  return current - (optimized ?? 0);
}

/** Rows of the on-screen comparison: one per metric, one value per scenario. */
export function comparisonRows(scenarios: SavedScenario[]): Array<{ label: string; values: string[]; emphasis?: boolean }> {
  const value = (fn: (s: SavedScenario) => string) => scenarios.map(fn);
  return [
    { label: "Mode", values: value((s) => (s.mode === "target" ? "Target plan" : "Current manpower")) },
    { label: "Status", values: value((s) => s.summary.optimization_status || "-") },
    {
      label: "Monthly payroll after optimization",
      values: value((s) => formatCurrency(s.summary.optimized_payroll ?? s.summary.total_cost)),
      emphasis: true,
    },
    {
      label: "Monthly savings",
      values: value((s) => {
        const amount = savings(s);
        return amount === null ? "-" : formatCurrency(amount);
      }),
      emphasis: true,
    },
    {
      label: "Savings rate",
      values: value((s) => (savings(s) === null ? "-" : formatPercent((s.summary.optimized_savings ?? 0) * 100, 2))),
    },
    { label: "Saudization achieved", values: value((s) => formatPercent(s.summary.saudization_achieved, 1)) },
    { label: "In-house Saudi", values: value((s) => formatNumber(s.summary.total_saudi_final, 0)) },
    { label: "In-house non-Saudi", values: value((s) => formatNumber(s.summary.total_non_saudi_final, 0)) },
    { label: "Outsourced", values: value((s) => formatNumber(s.summary.total_outsourced_final, 0)) },
    {
      label: "Overall Saudization rate",
      values: value((s) => (s.settings.enforce_saudization ? `${Math.round(s.settings.saudization_rate * 100)}%` : "Off")),
    },
    {
      label: "Saudization minimums by family",
      values: value((s) => {
        const rates = Object.entries(s.settings.family_saudization_rates ?? {}).filter(([, rate]) => rate > 0);
        return rates.length ? rates.map(([family, rate]) => `${family} ${Math.round(rate * 100)}%`).join(", ") : "None";
      }),
    },
    { label: "Risk factor", values: value((s) => `${Math.round(s.settings.risk_factor * 100)}%`) },
    {
      label: "Protect current Saudis",
      values: value((s) => `${Math.round((s.settings.protect_current_saudi_percent ?? 1) * 100)}%`),
    },
    {
      label: "Negotiated rates",
      values: value((s) =>
        s.settings.negotiated_rates
          ? `Insurance ${s.settings.negotiated_insurance_cost}, charge ${s.settings.negotiated_service_margin} SAR`
          : "Off",
      ),
    },
    { label: "Payroll file", values: value((s) => s.payrollFile ?? "-") },
  ];
}

/** Payload for POST /scenarios/export. */
export function exportPayload(scenarios: SavedScenario[]) {
  return scenarios.map((scenario) => ({
    name: scenario.name,
    saved_at: new Date(scenario.savedAt).toLocaleString(),
    payroll_file: scenario.payrollFile,
    mode: scenario.mode,
    summary: scenario.summary,
    settings: scenario.settings,
    results: scenario.results,
  }));
}
