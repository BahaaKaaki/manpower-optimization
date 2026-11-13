import { useMemo, useState } from "react";

import { CostBasisTable, SupplierHeadroomTable } from "../components/CostBasisTable";
import { ScenarioPanel } from "../components/ScenarioPanel";
import { DataTable, type ColumnDef } from "../components/DataTable";
import { DonutChart } from "../components/DonutChart";
import type { DetailTab, OptimizationResponse, Settings } from "../types";
import {
  formatCompactCurrency,
  formatCurrency,
  formatNumber,
  formatPercent,
  getRowNumber,
  getString,
  safeSavingsPercent,
  toNumber,
} from "../utils/format";
import { useCountUp } from "../utils/useCountUp";

const saudiFlagUrl = new URL("../assets/sa-flag.png", import.meta.url).href;

function SaudiFlag() {
  return (
    <img src={saudiFlagUrl} width="24" height="16" alt="Saudi Arabia" className="saudi-flag" />
  );
}

/**
 * Small Saudization caption rendered directly under each donut chart on the
 * Output summary card. Replaces the standalone SaudizationHero panel — the
 * caption fits inside the existing breakdown column and shares vertical
 * rhythm with the donut, so the page reads as one continuous summary.
 *
 *   [ Donut ]
 *   🇸🇦  23.4%
 *        Current Saudization
 *
 * Rate uses the in-house workforce as the denominator (matches the Nitaqat
 * formula and the bug fix from commit 5b03edc — outsourced workers excluded).
 */
function SaudizationCaption({
  variant,
  saudiCount,
  totalCount,
}: {
  variant: "current" | "optimized";
  saudiCount: number;
  totalCount: number;
}) {
  const safeTotal = Math.max(totalCount, 1);
  const pct = Math.max(0, Math.min(1, saudiCount / safeTotal)) * 100;
  const animated = useCountUp(pct, 600);
  return (
    <div className={`saudization-caption saudization-caption--${variant}`}>
      <img src={saudiFlagUrl} alt="" aria-hidden className="saudization-caption-flag" />
      <div className="saudization-caption-text">
        <span className="saudization-caption-value">{animated.toFixed(1)}%</span>
        <span className="saudization-caption-label">
          {variant === "current" ? "Current Saudization" : "Optimized Saudization"}
        </span>
      </div>
    </div>
  );
}

const chartColors = [
  "#509C35",
  "#2d66b3",
  "#df8930",
  "#5558c8",
  "#7c5cb8",
  "#c98a08",
  "#8b95a4",
];

const allocationColumns: ColumnDef[] = [
  { key: "Job Family" },
  { key: "Saudi Labor" },
  { key: "In-House Non-Saudi Labor" },
  { key: "Outsourced Labor" },
  { key: "Total Employees Headcount", label: "Total Headcount" },
  { key: "Total Cost (SAR)" },
];

const targetColumns: ColumnDef[] = [
  { key: "Job Family" },
  { key: "Outsourceability Type" },
  { key: "Driver Value", label: "Driver" },
  { key: "Current Headcount" },
  { key: "Current Ratio" },
  { key: "Minimum Headcount Needed" },
];

const modelColumns: ColumnDef[] = [
  { key: "Job Family" },
  { key: "Outsourceability Type" },
  { key: "Driver Value", label: "Driver" },
  { key: "Current Headcount" },
  { key: "Current In-House Count" },
  { key: "Current Outsourced Count" },
  { key: "Minimum Headcount Needed" },
  { key: "Risk Factor" },
  { key: "Outsourced v1", label: "Outsourced (reference)" },
  { key: "Optimized Outsourced", label: "Outsourced (optimized)" },
  { key: "Optimized In-house Saudi", label: "In-house Saudi (optimized)" },
  { key: "Optimized In-house Non Saudi", label: "In-house non-Saudi (optimized)" },
  { key: "Tenure Driven Minimum" },
];

const auditColumns: ColumnDef[] = [
  { key: "Job Family" },
  { key: "Outsourceability Type" },
  { key: "Current Headcount" },
  { key: "Final Outsourced" },
  { key: "Final In-House" },
  { key: "Minimum Count" },
  { key: "Risk Factor" },
  { key: "Risk-Adjusted Effective Count", label: "Effective Count" },
  { key: "Risk-Adjusted Minimum Met" },
  { key: "Strict In-House Minimum Met" },
  { key: "Saudi Floor Met" },
  { key: "Tenure Floor Met" },
  { key: "Profession Saudization Met" },
];

function TopDrivers({ rows }: { rows: Record<string, unknown>[] }) {
  const topRows = useMemo(() => {
    return [...rows]
      .sort((a, b) => getRowNumber(b, ["Total Cost (SAR)"]) - getRowNumber(a, ["Total Cost (SAR)"]))
      .slice(0, 5);
  }, [rows]);
  const maxCost = Math.max(...topRows.map((row) => getRowNumber(row, ["Total Cost (SAR)"])), 1);

  return (
    <div className="driver-list">
      {topRows.map((row, index) => {
        const cost = getRowNumber(row, ["Total Cost (SAR)"]);
        return (
          <div className="driver-row" key={getString(row, "Job Family") || String(cost)}>
            <div>
              <span className="driver-dot" style={{ background: chartColors[index % chartColors.length] }} />
              <strong>{getString(row, "Job Family")}</strong>
              <span>{formatCompactCurrency(cost)}</span>
            </div>
            <div className="driver-track">
              <div style={{ width: `${Math.max(4, (cost / maxCost) * 100)}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

function JobFamilyDrilldowns({ rows }: { rows: Record<string, unknown>[] }) {
  const topRows = useMemo(() => {
    return [...rows]
      .sort((a, b) => getRowNumber(b, ["Total Cost (SAR)"]) - getRowNumber(a, ["Total Cost (SAR)"]))
      .slice(0, 4);
  }, [rows]);

  return (
    <div className="job-family-grid">
      {topRows.map((row) => {
        const family = getString(row, "Job Family");
        const saudi = getRowNumber(row, ["Saudi Labor"]);
        const nonSaudi = getRowNumber(row, ["In-House Non-Saudi Labor"]);
        const outsourced = getRowNumber(row, ["Outsourced Labor"]);
        const totalCost = getRowNumber(row, ["Total Cost (SAR)"]);
        const maxHeadcount = Math.max(saudi, nonSaudi, outsourced, 1);
        return (
          <article className="job-card" key={family || String(totalCost)}>
            <div>
              <h3>{family || "Job family"}</h3>
              <strong>{formatCompactCurrency(totalCost)}</strong>
            </div>
            <div className="mini-bars">
              <span>Saudi</span>
              <div><i style={{ width: `${(saudi / maxHeadcount) * 100}%` }} /></div>
              <b>{formatNumber(saudi, 0)}</b>
              <span>Non-Saudi</span>
              <div><i style={{ width: `${(nonSaudi / maxHeadcount) * 100}%` }} /></div>
              <b>{formatNumber(nonSaudi, 0)}</b>
              <span>Outsourced</span>
              <div><i style={{ width: `${(outsourced / maxHeadcount) * 100}%` }} /></div>
              <b>{formatNumber(outsourced, 0)}</b>
            </div>
          </article>
        );
      })}
    </div>
  );
}

function clientOptimizationStatusLabel(raw: string): string {
  const s = raw.trim();
  if (s === "Matches v4") return "Within prior guardrails";
  return s || "Not run yet";
}

function BaselineVsFinalPayroll({
  current,
  optimized,
  savingsAmount,
  savingsPercent,
}: {
  current: number;
  optimized: number;
  savingsAmount: number;
  savingsPercent: number;
}) {
  const max = Math.max(current, optimized, 1);
  const baselinePct = current > 0 ? (current / max) * 100 : 0;
  const optimizedPct = optimized > 0 ? (optimized / max) * 100 : 0;

  return (
    <div className="payroll-compare">
      <div className="payroll-compare-header">
        <p className="eyebrow">Monthly payroll</p>
        <h3>Current baseline vs optimized plan</h3>
      </div>
      <div className="payroll-compare-bars">
        <div className="payroll-compare-row">
          <span className="payroll-compare-label">Current (baseline)</span>
          <div className="payroll-compare-track">
            <div
              className="payroll-compare-fill payroll-compare-fill--baseline"
              style={{ width: `${Math.max(4, baselinePct)}%` }}
            />
          </div>
          <span className="payroll-compare-value">{current ? formatCompactCurrency(current) : "n/a"}</span>
        </div>
        <div className="payroll-compare-row">
          <span className="payroll-compare-label">Optimized</span>
          <div className="payroll-compare-track">
            <div
              className="payroll-compare-fill payroll-compare-fill--optimized"
              style={{ width: `${Math.max(4, optimizedPct)}%` }}
            />
          </div>
          <span className="payroll-compare-value">{formatCompactCurrency(optimized)}</span>
        </div>
      </div>
      <p className="payroll-compare-summary">
        {current ? (
          <>
            Projected savings <strong>{formatCurrency(savingsAmount)}</strong> per month (
            {formatPercent(savingsPercent)})
          </>
        ) : (
          "Upload a validated baseline to express savings against current payroll."
        )}
      </p>
    </div>
  );
}

function sumRows(rows: Record<string, unknown>[], keys: string[]) {
  return rows.reduce((sum, row) => sum + getRowNumber(row, keys), 0);
}

function OutputKpi({
  label,
  value,
  tone = "default",
}: {
  label: string;
  value: string;
  tone?: "default" | "accent";
}) {
  return (
    <div className={`output-kpi output-kpi--${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function OutputPayrollCard({ current, optimized }: { current: number; optimized: number }) {
  const max = Math.max(current, optimized, 1);
  const currentPct = current > 0 ? (current / max) * 100 : 0;
  const optimizedPct = optimized > 0 ? (optimized / max) * 100 : 0;

  return (
    <div className="output-payroll-card">
      <span>Payroll Before / After</span>
      <div className="output-payroll-rows">
        <div className="output-payroll-row">
          <small>Current Payroll</small>
          <div className="output-payroll-track">
            <i className="output-payroll-fill output-payroll-fill--current" style={{ width: `${Math.max(4, currentPct)}%` }} />
          </div>
          <strong>{current ? formatCurrency(current) : "-"}</strong>
        </div>
        <div className="output-payroll-row">
          <small>Optimized Payroll</small>
          <div className="output-payroll-track">
            <i className="output-payroll-fill output-payroll-fill--optimized" style={{ width: `${Math.max(4, optimizedPct)}%` }} />
          </div>
          <strong>{formatCurrency(optimized)}</strong>
        </div>
      </div>
    </div>
  );
}

function FamilyMixBar({
  label,
  saudi,
  nonSaudi,
  outsourced,
  total,
}: {
  label: string;
  saudi: number;
  nonSaudi: number;
  outsourced: number;
  total: number;
}) {
  const denominator = Math.max(total, saudi + nonSaudi + outsourced, 1);
  // Every non-zero segment shows its number inside the bar (per consultant
  // feedback — narrow segments were missing numbers before). The chip row
  // below carries the long label so we don't need codes (IS/IN/O) inside.
  const segments = [
    { key: "saudi", longLabel: "Saudi", longLabelPlural: "Saudis", value: saudi },
    { key: "non-saudi", longLabel: "Non-Saudi", longLabelPlural: "Non-Saudis", value: nonSaudi },
    { key: "outsourced", longLabel: "Outsourced", longLabelPlural: "Outsourced", value: outsourced },
  ];

  return (
    <span className="family-mix-bar-row">
      <span className="family-mix-bar-label">{label}</span>
      <span className="family-mix-bar-stack">
        <span className="family-mix-bar" aria-hidden>
          {segments.map((segment) => {
            const pct = segment.value > 0 ? (segment.value / denominator) * 100 : 0;
            const value = formatNumber(segment.value, 0);

            return (
              <i
                key={segment.key}
                className={`family-mix-bar-segment family-mix-bar-segment--${segment.key}`}
                title={`${label} ${segment.longLabelPlural}: ${value}`}
                style={{ width: `${segment.value > 0 ? Math.max(4, pct) : 0}%` }}
              >
                {segment.value > 0 ? <span>{value}</span> : null}
              </i>
            );
          })}
        </span>
        {/* Counts live ON the bar segments above. The legend (colored circle +
            name, no numbers) is the single strip rendered once beneath the whole
            breakdown — per consultant R6 feedback, the per-bar chip row that
            repeated the counts has been removed. */}
      </span>
    </span>
  );
}

function FamilyRecommendations({
  results,
  modelRows,
  changes = [],
}: {
  results: Record<string, unknown>[];
  modelRows: Record<string, unknown>[];
  changes?: Record<string, unknown>[];
}) {
  const [openFamilies, setOpenFamilies] = useState<Set<string>>(new Set());
  const modelByFamily = useMemo(() => {
    return new Map(modelRows.map((row) => [getString(row, "Job Family"), row]));
  }, [modelRows]);
  const changeByFamily = useMemo(() => {
    return new Map(changes.map((row) => [getString(row, "Job Family"), row]));
  }, [changes]);

  function toggleFamily(family: string) {
    setOpenFamilies((current) => {
      const next = new Set(current);
      if (next.has(family)) next.delete(family);
      else next.add(family);
      return next;
    });
  }

  return (
    <div className="family-recommendations">
      {results.map((row) => {
        const family = getString(row, "Job Family") || "Job family";
        const modelRow = (modelByFamily.get(family) ?? {}) as Record<string, unknown>;
        const isOpen = openFamilies.has(family);
        const currentHeadcount = getRowNumber(modelRow, ["Current Headcount"]);
        const currentSaudi = getRowNumber(modelRow, ["Current Total In-house Saudi", "Total Inhouse Saudi"]);
        const currentNonSaudi = getRowNumber(modelRow, ["Current In-House Non-Saudi Count"]);
        const currentOutsourced = getRowNumber(modelRow, ["Current Outsourced Count"]);
        const optimizedSaudi = getRowNumber(row, ["Saudi Labor"]);
        const optimizedNonSaudi = getRowNumber(row, ["In-House Non-Saudi Labor"]);
        const optimizedOutsourced = getRowNumber(row, ["Outsourced Labor"]);
        const optimizedHeadcount = getRowNumber(row, ["Total Employees Headcount"]);
        const totalCost = getRowNumber(row, ["Total Cost (SAR)"]);
        const change = changeByFamily.get(family);
        const currentCost = change ? toNumber(change["Current Monthly Cost (SAR)"]) : null;
        const hasCurrentCost = Boolean(change && change["Current Monthly Cost (SAR)"] !== null && change["Current Monthly Cost (SAR)"] !== undefined);
        const saving = change ? toNumber(change["Monthly Saving (SAR)"]) : 0;
        const dearer = change ? String(change["Outsourcing Costs More Than In-house"]) === "Yes" : false;
        const extraCost = change ? toNumber(change["Extra Cost at Payroll Prices (SAR)"]) : 0;
        return (
          <article className={`family-recommendation${isOpen ? " family-recommendation--open" : ""}`} key={family}>
            <button type="button" className="family-recommendation-main" onClick={() => toggleFamily(family)}>
              <span className="family-toggle">{isOpen ? "-" : "+"}</span>
              <strong>{family}</strong>
              <span className="family-mix-bars">
                <FamilyMixBar
                  label="Current"
                  saudi={currentSaudi}
                  nonSaudi={currentNonSaudi}
                  outsourced={currentOutsourced}
                  total={currentHeadcount}
                />
                <FamilyMixBar
                  label="Optimized"
                  saudi={optimizedSaudi}
                  nonSaudi={optimizedNonSaudi}
                  outsourced={optimizedOutsourced}
                  total={optimizedHeadcount}
                />
              </span>
            </button>
            {isOpen ? (
              <div className="family-recommendation-detail">
                <div>
                  <span>Current Saudi</span>
                  <strong>{formatNumber(currentSaudi, 0)}</strong>
                </div>
                <div>
                  <span>Current Non-Saudi</span>
                  <strong>{formatNumber(currentNonSaudi, 0)}</strong>
                </div>
                <div>
                  <span>Current Outsourced</span>
                  <strong>{formatNumber(currentOutsourced, 0)}</strong>
                </div>
                <div>
                  <span>Optimized Saudi</span>
                  <strong>{formatNumber(optimizedSaudi, 0)}</strong>
                </div>
                <div>
                  <span>Optimized Non-Saudi</span>
                  <strong>{formatNumber(optimizedNonSaudi, 0)}</strong>
                </div>
                <div>
                  <span>Optimized Outsourced</span>
                  <strong>{formatNumber(optimizedOutsourced, 0)}</strong>
                </div>
                {hasCurrentCost ? (
                  <div>
                    <span>Current Cost</span>
                    <strong>{formatCurrency(currentCost)}</strong>
                  </div>
                ) : null}
                <div>
                  <span>{hasCurrentCost ? "Recommended Cost" : "Total Cost"}</span>
                  <strong>{formatCurrency(totalCost)}</strong>
                </div>
                {hasCurrentCost ? (
                  <div>
                    <span>Monthly Saving</span>
                    <strong>{formatCurrency(saving)}</strong>
                  </div>
                ) : null}
                {dearer ? (
                  <p className="field-caption field-caption--warn family-recommendation-warning">
                    Suppliers cost more than in-house non-Saudi staff in this family. The model treats
                    outsourcing as no dearer, so it shows no saving here
                    {extraCost > 0
                      ? `, but the recommended moves add about ${formatCurrency(extraCost)} a month at payroll prices`
                      : ""}
                    . Review these moves before deciding.
                  </p>
                ) : null}
              </div>
            ) : null}
          </article>
        );
      })}
      {/* Color legend strip beneath the family list. Each family card already carries
          dot-prefixed chip labels, but the consultant asked for a permanent legend
          under the whole section so the eye has a single reference. */}
      <div className="family-mix-legend-strip" role="note">
        <span className="family-mix-legend-strip-label">Legend:</span>
        <span className="family-mix-chip family-mix-chip--saudi"><strong>Saudis</strong></span>
        <span className="family-mix-chip family-mix-chip--non-saudi"><strong>Non-Saudis</strong></span>
        <span className="family-mix-chip family-mix-chip--outsourced"><strong>Outsourced</strong></span>
      </div>
    </div>
  );
}

type ResultsDashboardProps = {
  optimization: OptimizationResponse;
  targetRows: Record<string, unknown>[];
  detailTab: DetailTab;
  onDetailTabChange: (tab: DetailTab) => void;
  debugEnabled: boolean;
  // Saved scenarios (kept per BU on this computer).
  bu?: string | null;
  settings?: Settings;
  payrollFile?: string | null;
  onUseScenarioSettings?: (settings: Settings) => void;
};

export function ResultsDashboard({
  optimization,
  targetRows,
  detailTab,
  onDetailTabChange,
  debugEnabled,
  bu = null,
  settings,
  payrollFile = null,
  onUseScenarioSettings,
}: ResultsDashboardProps) {
  const summary = optimization.summary;
  const isTargetMode = summary.optimization_mode === "target";
  const currentPayroll = toNumber(summary.current_payroll_cost ?? optimization.metadata.current_payroll_cost);
  const optimizedPayroll = toNumber(summary.optimized_payroll ?? summary.total_cost);
  // Negative when the rules cost more than today's mix, the same sign as the savings rate.
  const savingsAmount = currentPayroll - optimizedPayroll;
  const rawSavingsFraction = summary.optimized_savings;
  const hasApiSavings =
    typeof rawSavingsFraction === "number" && Number.isFinite(rawSavingsFraction);
  const rawSavingsPercent = toNumber(rawSavingsFraction);
  const savingsPercent = hasApiSavings
    ? rawSavingsPercent <= 1
      ? rawSavingsPercent * 100
      : rawSavingsPercent
    : safeSavingsPercent(currentPayroll, optimizedPayroll);
  const targetHeadcountTotal = toNumber(summary.target_headcount_total);
  const totalCost = toNumber(summary.total_cost);
  const totalSaudi = toNumber(summary.total_saudi_final);
  const totalNonSaudi = toNumber(summary.total_non_saudi_final);
  const totalOutsourced = toNumber(summary.total_outsourced_final);
  const totalEmployees = toNumber(summary.total_employees_final);
  const costSaudi = toNumber(summary.total_cost_saudi);
  const costNonSaudi = toNumber(summary.total_cost_non_saudi);
  const costOutsourced = toNumber(summary.total_cost_outsourced);
  const dearerRows = (optimization.family_changes ?? []).filter(
    (row) => String(row["Outsourcing Costs More Than In-house"]) === "Yes",
  );
  const dearerFamilies = dearerRows.map((row) => String(row["Job Family"]));
  const dearerExtraCost = dearerRows.reduce(
    (total, row) => total + toNumber(row["Extra Cost at Payroll Prices (SAR)"]),
    0,
  );
  const rawStatus = String(summary.optimization_status || "");
  const statusDisplay = clientOptimizationStatusLabel(rawStatus);
  const statusTone = ["Optimal", "Matches v4"].includes(rawStatus) ? "optimal" : "fallback";
  const currentSaudi = sumRows(optimization.model_processing, ["Current Total In-house Saudi", "Total Inhouse Saudi"]);
  const currentNonSaudi = sumRows(optimization.model_processing, ["Current In-House Non-Saudi Count"]);
  const currentOutsourced = sumRows(optimization.model_processing, ["Current Outsourced Count"]);
  const currentEmployees = currentSaudi + currentNonSaudi + currentOutsourced;

  const hasAuditRows = Boolean(optimization.audit?.length);
  const auditRows = hasAuditRows ? optimization.audit! : optimization.model_processing;

  const perFteSaudi = costSaudi / Math.max(totalSaudi, 1);
  const perFteNonSaudi = costNonSaudi / Math.max(totalNonSaudi, 1);
  const perFteOutsourced = costOutsourced / Math.max(totalOutsourced, 1);

  const compliance = useMemo(() => {
    const rows = auditRows;
    let compliantRows = 0;
    let totalGap = 0;
    rows.forEach((row) => {
      const required = getRowNumber(row, ["Minimum Count", "Minimum Headcount Needed"]);
      const actual = hasAuditRows
        ? getRowNumber(row, ["Risk-Adjusted Effective Count"])
        : getRowNumber(row, ["Optimized In-house Saudi"]) + getRowNumber(row, ["Optimized In-house Non Saudi"]);
      if (actual + 1e-9 >= required) compliantRows += 1;
      else totalGap += required - actual;
    });
    return {
      compliantRows,
      rowCount: rows.length,
      totalGap,
      percent: rows.length ? (compliantRows / rows.length) * 100 : 100,
    };
  }, [auditRows, hasAuditRows]);

  const targetTableRows = useMemo(() => {
    if (targetRows.length) return targetRows;
    return optimization.model_processing.map((row) => ({
      "Job Family": row["Job Family"],
      "Outsourceability Type": row["Outsourceability Type"],
      "Driver Value": row["Driver Value"],
      "Current Headcount": row["Current Headcount"],
      "Current Ratio": row["Current Ratio"],
      "Minimum Headcount Needed": row["Minimum Headcount Needed"],
    }));
  }, [optimization.model_processing, targetRows]);

  const costChartItems = [
    { label: "Saudi labor", value: costSaudi, color: chartColors[0], displayValue: formatCompactCurrency(costSaudi) },
    { label: "In-house non-Saudi", value: costNonSaudi, color: chartColors[1], displayValue: formatCompactCurrency(costNonSaudi) },
    { label: "Outsourced labor", value: costOutsourced, color: chartColors[2], displayValue: formatCompactCurrency(costOutsourced) },
  ];

  const headcountChartItems = [
    { label: "Saudi", value: totalSaudi, color: chartColors[0], displayValue: formatNumber(totalSaudi, 0) },
    { label: "Non-Saudi", value: totalNonSaudi, color: chartColors[1], displayValue: formatNumber(totalNonSaudi, 0) },
    { label: "Outsourced", value: totalOutsourced, color: chartColors[2], displayValue: formatNumber(totalOutsourced, 0) },
  ];

  const currentHeadcountChartItems = [
    { label: "In-house Saudi", value: currentSaudi, color: chartColors[0], displayValue: formatNumber(currentSaudi, 0) },
    { label: "In-house Non-Saudi", value: currentNonSaudi, color: chartColors[1], displayValue: formatNumber(currentNonSaudi, 0) },
    { label: "Outsourced", value: currentOutsourced, color: chartColors[2], displayValue: formatNumber(currentOutsourced, 0) },
  ];

  const optimizedHeadcountChartItems = [
    { label: "In-house Saudi", value: totalSaudi, color: chartColors[0], displayValue: formatNumber(totalSaudi, 0) },
    { label: "In-house Non-Saudi", value: totalNonSaudi, color: chartColors[1], displayValue: formatNumber(totalNonSaudi, 0) },
    { label: "Outsourced", value: totalOutsourced, color: chartColors[2], displayValue: formatNumber(totalOutsourced, 0) },
  ];

  return (
    <section className="results-panel output-panel">
      <div className="output-summary-card">
        <div className="output-summary-head">
          {/* Topbar already shows "OUTPUT" — keep the head row light: just the mode pill +
              status. Drops the redundant "Manpower Optimization Tool" h2 to claw back
              ~50px of vertical space so the whole summary card fits on a laptop screen. */}
          <span className={`mode-pill ${isTargetMode ? "mode-pill--target" : "mode-pill--current"}`}>
            {isTargetMode ? "Target Manpower Plan" : "Optimize Current Manpower"}
          </span>
          {statusTone !== "optimal" ? (
            <span className={`status-pill status-pill--${statusTone}`}>{statusDisplay}</span>
          ) : null}
        </div>

        {statusTone !== "optimal" ? (
          <div className="output-infeasible" role="alert">
            <strong>The rules can't all be met, so the numbers below show today's mix, not a plan.</strong>
            <ul>
              {(optimization.metadata.infeasibility_reasons?.length
                ? optimization.metadata.infeasibility_reasons
                : [{ family: null, message: "No mix meets every rule at once. Relax one protection or minimum at a time to find the one in conflict." }]
              ).map((reason, index) => (
                <li key={`${reason.family ?? "overall"}-${index}`}>{reason.message}</li>
              ))}
            </ul>
            <p>Change that rule on the User Assumptions step and run again.</p>
          </div>
        ) : null}

        {dearerFamilies.length > 0 ? (
          <p className="field-caption field-caption--warn output-dearer-note" role="note">
            In {dearerFamilies.length === 1 ? "1 family" : `${dearerFamilies.length} families`} (
            {dearerFamilies.join(", ")}) suppliers cost more than in-house non-Saudi staff. The model
            treats outsourcing as no dearer there
            {dearerExtraCost > 0
              ? `, so its moves add about ${formatCurrency(dearerExtraCost)} a month at payroll prices that the savings above don't show`
              : ""}
            . Open those families below before deciding.
          </p>
        ) : null}

        <div className={`output-kpi-grid${isTargetMode ? "" : " output-kpi-grid--payroll"}`}>
          {isTargetMode ? (
            <>
              <OutputKpi label="Target Headcount" value={formatNumber(targetHeadcountTotal || totalEmployees, 0)} tone="accent" />
              <OutputKpi label="Projected Monthly Cost" value={formatCurrency(optimizedPayroll)} />
              <OutputKpi label="Saudization Achieved" value={formatPercent(summary.saudization_achieved)} />
            </>
          ) : (
            <>
              <OutputKpi label="Total Savings Achieved" value={currentPayroll ? formatCurrency(savingsAmount) : "-"} tone={savingsAmount < 0 ? undefined : "accent"} />
              <OutputKpi label="Savings Rate Achieved" value={currentPayroll ? formatPercent(savingsPercent) : "-"} />
              <OutputPayrollCard current={currentPayroll} optimized={optimizedPayroll} />
            </>
          )}
        </div>

        {/* Saudization rate uses the IN-HOUSE workforce as the denominator
            (matches Nitaqat convention + the backend's saudization_achieved).
            Outsourced workers are excluded — they don't count toward the rate. */}
        <div className="output-breakdown-grid">
          <div className="output-breakdown-col">
            <DonutChart
              title="Current"
              subtitle=""
              centerValue={formatNumber(currentEmployees, 0)}
              centerLabel="Total"
              items={currentHeadcountChartItems}
              tooltipValueFormatter={(value) => formatNumber(value, 0)}
            />
            <SaudizationCaption
              variant="current"
              saudiCount={currentSaudi}
              totalCount={currentSaudi + currentNonSaudi}
            />
          </div>
          <div className="output-breakdown-divider" aria-hidden>
            <span className="output-breakdown-divider-arrow">→</span>
          </div>
          <div className="output-breakdown-col">
            <DonutChart
              title="Optimized"
              subtitle=""
              centerValue={formatNumber(totalEmployees, 0)}
              centerLabel="Total"
              items={optimizedHeadcountChartItems}
              tooltipValueFormatter={(value) => formatNumber(value, 0)}
            />
            <SaudizationCaption
              variant="optimized"
              saudiCount={totalSaudi}
              totalCount={totalSaudi + totalNonSaudi}
            />
          </div>
        </div>
      </div>

      <section className="output-family-section">
        <div className="output-section-head">
          <span className="output-eyebrow">Job Families</span>
          <h3>Recommended Manpower Mix</h3>
        </div>
        <FamilyRecommendations
          results={optimization.results}
          modelRows={optimization.model_processing}
          changes={optimization.family_changes}
        />
      </section>

      <section className="output-family-section">
        <div className="output-section-head">
          <span className="output-eyebrow">Costs</span>
          <h3>Cost Basis and Supplier Headroom</h3>
        </div>
        <CostBasisTable rows={optimization.model_processing} />
        <SupplierHeadroomTable rows={optimization.supplier_headroom} />
      </section>

      {settings && onUseScenarioSettings ? (
        <section className="output-family-section">
          <div className="output-section-head">
            <span className="output-eyebrow">Scenarios</span>
            <h3>Save and Compare Scenarios</h3>
          </div>
          <ScenarioPanel
            bu={bu}
            optimization={optimization}
            settings={settings}
            payrollFile={payrollFile}
            onUseSettings={onUseScenarioSettings}
          />
        </section>
      ) : null}

      {debugEnabled ? (
        <>
          <div className="detail-tabs detail-tabs--debug" role="tablist" aria-label="Debug result detail tabs">
            <button className={`detail-tab ${detailTab === "insights" ? "active" : ""}`} onClick={() => onDetailTabChange("insights")}>
              Overview
            </button>
            <button className={`detail-tab ${detailTab === "families" ? "active" : ""}`} onClick={() => onDetailTabChange("families")}>
              Job Families
            </button>
            <button className={`detail-tab ${detailTab === "target" ? "active" : ""}`} onClick={() => onDetailTabChange("target")}>
              Target Split
            </button>
            <button className={`detail-tab ${detailTab === "audit" ? "active" : ""}`} onClick={() => onDetailTabChange("audit")}>
              Optimization Audit
            </button>
          </div>

          <div className="detail-panel">
            {detailTab === "insights" ? (
              <div className="insights-panel">
                <div className="insights-summary-row">
                  <BaselineVsFinalPayroll
                    current={currentPayroll}
                    optimized={optimizedPayroll}
                    savingsAmount={savingsAmount}
                    savingsPercent={savingsPercent}
                  />
                  <div className="insights-headcount-donut">
                    <DonutChart
                      title="Headcount mix"
                      subtitle="Optimized allocation"
                      centerValue={formatNumber(totalEmployees, 0)}
                      centerLabel="Employees"
                      items={headcountChartItems}
                      tooltipValueFormatter={(value) => formatNumber(value, 0)}
                    />
                  </div>
                </div>
              </div>
            ) : null}
            {detailTab === "families" ? (
              <DataTable rows={optimization.results} columns={allocationColumns} defaultRows={10} searchable />
            ) : null}
            {detailTab === "target" ? (
              <DataTable rows={targetTableRows} columns={targetColumns} defaultRows={10} compact searchable />
            ) : null}
            {detailTab === "audit" ? (
              <div>
                {compliance.totalGap === 0 && compliance.rowCount > 0 ? (
                  <div className="audit-clean-summary">
                    <div className="audit-clean-summary-head">
                      <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden>
                        <circle cx="10" cy="10" r="9" fill="var(--color-success)" />
                        <path d="M5.5 10.5l3 3 6-6.5" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>
                      <strong>All {compliance.rowCount} families pass every guardrail</strong>
                    </div>
                  </div>
                ) : null}
                <DataTable rows={auditRows} columns={hasAuditRows ? auditColumns : modelColumns} defaultRows={10} compact searchable />
              </div>
            ) : null}
          </div>
        </>
      ) : null}
    </section>
  );
}
