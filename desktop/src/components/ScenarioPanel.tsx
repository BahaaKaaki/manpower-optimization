import { useEffect, useState } from "react";

import { exportScenarioComparison } from "../api/client";
import type { OptimizationResponse, Settings } from "../types";
import { formatCurrency } from "../utils/format";
import {
  MAX_COMPARED,
  type SavedScenario,
  buildScenario,
  comparisonRows,
  exportPayload,
  loadScenarios,
  storeScenarios,
  suggestedScenarioName,
  uniqueScenarioName,
} from "../utils/scenarios";

type Props = {
  bu: string | null;
  optimization: OptimizationResponse;
  settings: Settings;
  payrollFile: string | null;
  /** Load a saved scenario's assumptions back into the Inputs screen. */
  onUseSettings: (settings: Settings) => void;
};

/**
 * Save runs by name and compare up to four side by side (results and the settings behind
 * them), on screen or as an Excel workbook. Scenarios are kept on this computer, per BU.
 */
export function ScenarioPanel({ bu, optimization, settings, payrollFile, onUseSettings }: Props) {
  const [scenarios, setScenarios] = useState<SavedScenario[]>([]);
  const [name, setName] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void loadScenarios(bu).then((stored) => {
      if (cancelled) return;
      setScenarios(stored);
      setName(suggestedScenarioName(settings, stored));
    });
    return () => {
      cancelled = true;
    };
    // Reload when the BU changes; the suggested name only needs the first settings.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bu]);

  async function persist(next: SavedScenario[], note: string) {
    setScenarios(next);
    try {
      await storeScenarios(bu, next);
      setMessage(note);
    } catch {
      setMessage("Couldn't save on this computer. The list will be lost when the app closes.");
    }
  }

  async function save() {
    const finalName = uniqueScenarioName(name, scenarios);
    const scenario = buildScenario(finalName, optimization, settings, payrollFile);
    const next = [scenario, ...scenarios];
    await persist(next, `Saved "${finalName}".`);
    setSelected((current) => [scenario.id, ...current].slice(0, MAX_COMPARED));
    setName(suggestedScenarioName(settings, next));
  }

  async function remove(id: string) {
    const scenario = scenarios.find((s) => s.id === id);
    await persist(scenarios.filter((s) => s.id !== id), `Deleted "${scenario?.name ?? "scenario"}".`);
    setSelected((current) => current.filter((value) => value !== id));
  }

  async function rename() {
    if (!renaming) return;
    const finalName = uniqueScenarioName(renaming.name, scenarios, renaming.id);
    await persist(
      scenarios.map((s) => (s.id === renaming.id ? { ...s, name: finalName } : s)),
      `Renamed to "${finalName}".`,
    );
    setRenaming(null);
  }

  function toggle(id: string) {
    setSelected((current) => {
      if (current.includes(id)) return current.filter((value) => value !== id);
      if (current.length >= MAX_COMPARED) return current;
      return [...current, id];
    });
  }

  async function exportComparison() {
    setExporting(true);
    try {
      await exportScenarioComparison(exportPayload(compared));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setExporting(false);
    }
  }

  const compared = selected
    .map((id) => scenarios.find((s) => s.id === id))
    .filter((s): s is SavedScenario => Boolean(s));
  const rows = compared.length >= 2 ? comparisonRows(compared) : [];
  const differentPayroll = (s: SavedScenario) => Boolean(payrollFile && s.payrollFile && s.payrollFile !== payrollFile);

  return (
    <div className="scenario-panel">
      <div className="scenario-save">
        <input
          type="text"
          className="scenario-name-input"
          value={name}
          maxLength={120}
          placeholder="Scenario name, e.g. Today's rules"
          onChange={(event) => setName(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && name.trim()) void save();
          }}
          aria-label="Scenario name"
        />
        <button type="button" className="btn btn-primary" disabled={!name.trim() || !bu} onClick={() => void save()}>
          Save this result
        </button>
      </div>
      {message ? <p className="field-caption">{message}</p> : null}

      {scenarios.length === 0 ? (
        <p className="field-caption">
          No saved scenarios yet. Save this result, change the assumptions, run again and save that
          too; then tick two to four of them to compare.
        </p>
      ) : (
        <>
          <p className="field-caption">
            Tick up to {MAX_COMPARED} scenarios to compare. Saved on this computer for this Business Unit.
          </p>
          <ul className="scenario-list">
            {scenarios.map((scenario) => {
              const amount =
                scenario.mode === "current" && scenario.summary.current_payroll_cost
                  ? scenario.summary.current_payroll_cost - (scenario.summary.optimized_payroll ?? 0)
                  : null;
              const isSelected = selected.includes(scenario.id);
              return (
                <li key={scenario.id} className={`scenario-item${isSelected ? " scenario-item--selected" : ""}`}>
                  <label className="scenario-item-main">
                    <input
                      type="checkbox"
                      checked={isSelected}
                      disabled={!isSelected && selected.length >= MAX_COMPARED}
                      onChange={() => toggle(scenario.id)}
                    />
                    <span className="scenario-item-text">
                      {renaming?.id === scenario.id ? (
                        <input
                          type="text"
                          className="scenario-name-input scenario-name-input--inline"
                          value={renaming.name}
                          autoFocus
                          onChange={(event) => setRenaming({ id: scenario.id, name: event.target.value })}
                          onKeyDown={(event) => {
                            if (event.key === "Enter") void rename();
                            if (event.key === "Escape") setRenaming(null);
                          }}
                          onClick={(event) => event.preventDefault()}
                        />
                      ) : (
                        <strong>{scenario.name}</strong>
                      )}
                      <span className="scenario-item-meta">
                        {new Date(scenario.savedAt).toLocaleString()} ·{" "}
                        {scenario.mode === "target" ? "Target plan" : "Current manpower"} ·{" "}
                        {amount !== null ? `saves ${formatCurrency(amount)} / month` : formatCurrency(scenario.summary.optimized_payroll)}
                        {scenario.summary.optimization_status !== "Optimal" ? ` · ${scenario.summary.optimization_status}` : ""}
                        {differentPayroll(scenario) ? ` · from ${scenario.payrollFile}` : ""}
                      </span>
                    </span>
                  </label>
                  <span className="scenario-item-actions">
                    {renaming?.id === scenario.id ? (
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => void rename()}>
                        Save name
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => setRenaming({ id: scenario.id, name: scenario.name })}
                      >
                        Rename
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      title="Load this scenario's assumptions into the User Assumptions step"
                      onClick={() => onUseSettings(scenario.settings)}
                    >
                      Use its settings
                    </button>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => void remove(scenario.id)}>
                      Delete
                    </button>
                  </span>
                </li>
              );
            })}
          </ul>
        </>
      )}

      {rows.length > 0 ? (
        <div className="scenario-compare">
          <div className="scenario-compare-head">
            <strong>Comparing {compared.length} scenarios</strong>
            <button type="button" className="btn btn-secondary btn-sm" disabled={exporting} onClick={() => void exportComparison()}>
              {exporting ? "Exporting…" : "Export comparison (Excel)"}
            </button>
          </div>
          {compared.some(differentPayroll) ? (
            <p className="field-caption field-caption--warn">
              Some of these scenarios used a different payroll file, so their numbers aren't directly comparable.
            </p>
          ) : null}
          <div className="cost-basis-scroll">
            <table className="target-headcount-table scenario-compare-table">
              <thead>
                <tr>
                  <th></th>
                  {compared.map((scenario) => (
                    <th key={scenario.id}>{scenario.name}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.label} className={row.emphasis ? "scenario-compare-row--emphasis" : undefined}>
                    <td>{row.label}</td>
                    {row.values.map((value, index) => (
                      <td key={`${row.label}-${index}`}>{value}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}
