import { Fragment, type ReactNode, useState } from "react";

import { SectionHeader } from "../components/SectionHeader";
import { type FamilySummary, type Settings } from "../types";
import {
  DEFAULT_NON_SAUDI_SAVING,
  DEFAULT_OUTSOURCING_SAVING,
  DEFAULT_SAUDI_COST_PREMIUM,
  MAX_COST_SAVING,
} from "../utils/buConfig";
import { type SaudizationField, saudizationFieldLabel } from "../utils/saudization";

function ToggleSwitch({
  checked,
  onChange,
  disabled = false,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <label className={`toggle-switch${disabled ? " toggle-switch--disabled" : ""}`}>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="toggle-switch-input"
      />
      <span className="toggle-switch-track">
        <span className="toggle-switch-thumb" />
      </span>
    </label>
  );
}

function FieldStack({ children }: { children: ReactNode }) {
  return <div className="control-fields scenario-accordion-fields">{children}</div>;
}

function ToggleField({
  label,
  checked,
  onChange,
  hint,
  disabled = false,
}: {
  label: string;
  checked: boolean;
  onChange: (value: boolean) => void;
  hint?: string;
  disabled?: boolean;
}) {
  return (
    <div className={`control-row control-row--toggle${disabled ? " control-row--disabled" : ""}`}>
      <div>
        <span className="control-row-label">{label}</span>
        {hint ? <span className="control-row-hint">{hint}</span> : null}
      </div>
      <ToggleSwitch checked={checked} onChange={onChange} disabled={disabled} />
    </div>
  );
}

function NumberField({
  label,
  value,
  onChange,
  min,
  max,
  step = 0.01,
  disabled = false,
  suffix,
  hint,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  min?: number;
  max?: number;
  step?: number;
  disabled?: boolean;
  suffix?: string;
  hint?: string;
}) {
  const isRatio = max === 1 && (min ?? 0) >= 0;

  return (
    <div className={`control-row control-row--number ${disabled ? "control-row--disabled" : ""}`}>
      <div className="control-row-info">
        <span className="control-row-label">{label}</span>
        {hint ? <span className="control-row-hint">{hint}</span> : null}
        <span className="control-row-value">
          {isRatio ? `${(value * 100).toFixed(0)}%` : value}
          {suffix && !isRatio ? ` ${suffix}` : ""}
        </span>
      </div>
      {isRatio ? (
        <input
          type="range"
          className="control-slider"
          min={min}
          max={max}
          step={step}
          value={value}
          disabled={disabled}
          onChange={(e) => onChange(Number(e.target.value))}
        />
      ) : (
        <div className="number-input-wrap">
          <NumericTextInput
            className="number-input"
            min={min}
            max={max}
            step={step}
            value={value}
            disabled={disabled}
            onChange={onChange}
          />
          {suffix ? <span className="number-input-suffix">{suffix}</span> : null}
        </div>
      )}
    </div>
  );
}

// Numeric text input that drops the leading "0" cleanly on first keystroke.
// Backed by an internal text buffer so the user can wipe and retype without
// the parsed numeric value bleeding back into the display.
//
// When ``value`` is ``undefined`` the input renders empty with the optional
// placeholder; ``onClear`` (if provided) fires when the user blurs an empty
// buffer, letting the caller distinguish "unset" from "zero".
function NumericTextInput({
  value,
  onChange,
  onClear,
  placeholder,
  min,
  max,
  step,
  disabled,
  className,
}: {
  value: number | undefined;
  onChange: (value: number) => void;
  onClear?: () => void;
  placeholder?: string;
  min?: number;
  max?: number;
  step?: number;
  disabled?: boolean;
  className?: string;
}) {
  const [text, setText] = useState<string>(() => (value === undefined ? "" : String(value)));
  const [focused, setFocused] = useState(false);

  // While unfocused, re-sync the buffer from the parent so external state
  // changes are reflected. While focused the user owns the buffer.
  if (!focused) {
    const expected = value === undefined ? "" : String(value);
    if (text !== expected && Number(text) !== value) {
      setText(expected);
    }
  }

  return (
    <input
      type="text"
      inputMode="decimal"
      className={className}
      disabled={disabled}
      value={text}
      placeholder={placeholder}
      onFocus={(e) => {
        setFocused(true);
        e.currentTarget.select();
      }}
      onBlur={() => {
        setFocused(false);
        if (text === "") {
          if (onClear) onClear();
          return;
        }
        if (text === "-" || Number.isNaN(Number(text))) {
          setText(value === undefined ? "" : String(value));
        }
      }}
      onChange={(e) => {
        const raw = e.target.value;
        if (raw === "") {
          setText("");
          if (onClear) onClear();
          else onChange(0);
          return;
        }
        // Allow intermediate states (e.g. "-", "1.") while typing.
        if (raw === "-" || raw === ".") {
          setText(raw);
          return;
        }
        const parsed = Number(raw);
        if (!Number.isFinite(parsed)) return;
        let next = parsed;
        let clamped = false;
        if (min !== undefined && next < min) {
          next = min;
          clamped = true;
        }
        if (max !== undefined && next > max) {
          next = max;
          clamped = true;
        }
        if (step !== undefined && step >= 1) next = Math.round(next);
        // When the typed value exceeded bounds, snap the display to the clamped
        // value so the user can't see a number the engine isn't using. Trailing
        // decimal points like "1." are still preserved (raw and next match).
        setText(clamped ? String(next) : raw);
        onChange(next);
      }}
    />
  );
}

type AccordionId =
  | "saudization"
  | "outsourced"
  | "protection"
  | "target"
  | "hard"
  | "engine-config";

function InfoIcon({ title }: { title: string }) {
  // Lightweight (!) icon with a native title= tooltip. Sufficient for a single
  // short hint; if we ever need rich tooltips we can promote to a custom popover.
  return (
    <span className="control-info-icon" role="img" aria-label="info" title={title}>
      ⓘ
    </span>
  );
}

function SubsectionLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={`scenario-subsection-label${className ? ` ${className}` : ""}`}>{children}</div>;
}

const MAX_RATIO_DEFAULTS: Array<{ family: string; defaultRatio: string }> = [
  { family: "Quarries Foreman", defaultRatio: "1:15" },
  { family: "Safety Officer", defaultRatio: "1:50" },
  { family: "Quarries Supervisor", defaultRatio: "1:10" },
  { family: "Installation Supervisor", defaultRatio: "1:12" },
  { family: "Production Foreman", defaultRatio: "1:15" },
  { family: "Factory Supervisor", defaultRatio: "1:10" },
  { family: "Installation Foreman", defaultRatio: "1:40" },
  { family: "Showroom Supervisor", defaultRatio: "1:10" },
];

function parseRatioDenominator(ratio: string): number {
  const parts = ratio.split(":");
  if (parts.length !== 2) return 0;
  const denom = Number(parts[1]);
  return Number.isFinite(denom) && denom > 0 ? denom : 0;
}

function AccordionSection({
  id,
  title,
  subtitle,
  isOpen,
  onToggle,
  children,
}: {
  id: AccordionId;
  title: string;
  subtitle?: string;
  isOpen: boolean;
  onToggle: (id: AccordionId) => void;
  children: ReactNode;
}) {
  return (
    <div className={`scenario-accordion${isOpen ? " scenario-accordion--open" : ""}`}>
      <button
        type="button"
        className="scenario-accordion-trigger"
        aria-expanded={isOpen}
        aria-controls={`scenario-panel-${id}`}
        id={`scenario-trigger-${id}`}
        onClick={() => onToggle(id)}
      >
        <span className="scenario-accordion-trigger-text">
          <strong>{title}</strong>
          {subtitle ? <span className="scenario-accordion-sub">{subtitle}</span> : null}
        </span>
        <span className="scenario-accordion-chevron" aria-hidden>
          {isOpen ? "−" : "+"}
        </span>
      </button>
      <div
        className="scenario-accordion-panel"
        id={`scenario-panel-${id}`}
        role="region"
        aria-labelledby={`scenario-trigger-${id}`}
        hidden={!isOpen}
      >
        {children}
      </div>
    </div>
  );
}

type ScenarioControlsProps = {
  settings: Settings;
  onUpdate: <K extends keyof Settings>(key: K, value: Settings[K]) => void;
  families?: FamilySummary[];
  // Phase 3: whether the uploaded payroll has the "Manpower Performance"
  // column. When false the high-performer protection toggle is disabled and a
  // helper caption explains how to enable it.
  hasPerformanceColumn?: boolean;
  hasTenureColumn?: boolean;
  // Families that get a "Saudization by Job Family" field, chosen in the BU configuration.
  saudizationFields?: SaudizationField[];
  // The Saudi premium set in the BU configuration (Cost Assumptions), shown as a note.
  configuredSaudiPremium?: number | null;
  // The non-Saudi and outsourcing savings set in the BU configuration, shown as notes.
  configuredNonSaudiSaving?: number | null;
  configuredOutsourcingSaving?: number | null;
};

export function ScenarioControls({
  settings,
  onUpdate,
  families = [],
  hasPerformanceColumn = false,
  hasTenureColumn = true,
  saudizationFields = [],
  configuredSaudiPremium = null,
  configuredNonSaudiSaving = null,
  configuredOutsourcingSaving = null,
}: ScenarioControlsProps) {
  // R23: all input accordions start closed so the user can scan the categories
  // before drilling in. Target mode still auto-expands the Target panel below.
  const [openSections, setOpenSections] = useState<Set<AccordionId>>(() => new Set());
  // R6: which families have their per-activity target breakdown expanded.
  const [openTargetFamilies, setOpenTargetFamilies] = useState<Set<string>>(() => new Set());

  function toggleTargetFamily(family: string) {
    setOpenTargetFamilies((current) => {
      const next = new Set(current);
      if (next.has(family)) next.delete(family);
      else next.add(family);
      return next;
    });
  }

  function toggleSection(id: AccordionId) {
    setOpenSections((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const isTargetMode = settings.optimization_mode === "target";
  const allFamilyNames = Array.from(
    new Set([
      ...families.map((f) => f.family_name),
      ...settings.custom_families.map((f) => f.family_name),
    ]),
  ).sort();
  const familyCurrentLookup = new Map(families.map((f) => [f.family_name, f.current_headcount]));
  const payrollFamilyKeys = new Set(allFamilyNames.map((name) => name.trim().toLowerCase()));
  const familyByKey = new Map(families.map((family) => [family.family_name.trim().toLowerCase(), family]));

  // "Today 21% (3 of 14 in-house)" for a family field, or a note when it isn't in the payroll.
  function todaySaudiNote(family: string): { text: string; share: number | null } {
    const key = family.trim().toLowerCase();
    if (payrollFamilyKeys.size > 0 && !payrollFamilyKeys.has(key)) {
      return { text: "Not in this payroll, so it has no effect", share: null };
    }
    const summary = familyByKey.get(key);
    const inhouse = summary?.current_inhouse ?? 0;
    if (!summary || inhouse <= 0) return { text: "", share: null };
    const saudi = summary.current_saudi ?? 0;
    const share = saudi / inhouse;
    return { text: `Today ${Math.round(share * 100)}% (${saudi} of ${inhouse} in-house)`, share };
  }
  const compactSaudization = saudizationFields.length > 6;
  // Saudi labor fully loaded cost premium as a whole percentage (1.20 -> 20).
  const premiumPercent = Math.round(((settings.saudi_cost_premium || DEFAULT_SAUDI_COST_PREMIUM) - 1) * 100);
  const configuredPremiumPercent =
    configuredSaudiPremium !== null && configuredSaudiPremium !== undefined
      ? Math.round((configuredSaudiPremium - 1) * 100)
      : null;

  // The two savings as whole percentages (0.2 -> 20), and how the BU configuration sets them.
  const maxSavingPercent = Math.round(MAX_COST_SAVING * 100);
  const nonSaudiSavingPercent = Math.round((settings.non_saudi_saving ?? DEFAULT_NON_SAUDI_SAVING) * 100);
  const outsourcingSavingPercent = Math.round((settings.outsourcing_saving ?? DEFAULT_OUTSOURCING_SAVING) * 100);
  function savingHint(configured: number | null, toolDefault: number): string {
    return configured !== null && configured !== undefined
      ? `BU configuration: ${Math.round(configured * 100)}%. Change it here for this run.`
      : `Tool default: ${Math.round(toolDefault * 100)}%. Set the BU's own value in the configuration Excel (Cost Assumptions).`;
  }
  function savingFromPercent(percent: number): number {
    return Math.max(0, Math.min(maxSavingPercent, percent)) / 100;
  }

  function setFamilySaudizationRate(family: string, value: number) {
    onUpdate("family_saudization_rates", { ...settings.family_saudization_rates, [family]: value });
  }

  function setTargetHeadcount(family: string, value: number | null) {
    const next = { ...settings.target_headcounts };
    if (value === null) {
      delete next[family];
    } else {
      next[family] = Math.max(0, value | 0);
    }
    onUpdate("target_headcounts", next);
  }

  // R6: per-(family, activity) target plan. Seeded from the uploaded payroll in
  // App.consumeUploadResponse; here the user edits individual activity cells.
  const activitySplits = settings.target_activity_splits ?? {};

  function setActivityTarget(family: string, activity: string, value: number | null) {
    const nextMap: Record<string, Record<string, number>> = {};
    for (const [fam, byAct] of Object.entries(activitySplits)) {
      nextMap[fam] = { ...byAct };
    }
    if (!nextMap[family]) nextMap[family] = {};
    nextMap[family][activity] = Math.max(0, (value ?? 0) | 0);
    onUpdate("target_activity_splits", nextMap);
  }

  function familyActivities(family: string): string[] {
    return Object.keys(activitySplits[family] ?? {}).sort();
  }

  function familyTargetTotal(family: string): number {
    const byActivity = activitySplits[family];
    if (byActivity) {
      return Object.values(byActivity).reduce((sum, n) => sum + (Number(n) || 0), 0);
    }
    // Brand-new custom families (no activity breakdown) fall back to the
    // family-level target input.
    return settings.target_headcounts[family] ?? 0;
  }

  // Item 5 — families planned down to zero. Their headcount drops out of every
  // driver computation, so any supervisor / foreman / safety-officer ratio that
  // depends on them computes from 0. Surface this so a zeroed driver isn't silent.
  const zeroedFamilies = isTargetMode
    ? allFamilyNames.filter((family) => {
        const current = familyCurrentLookup.get(family) ?? 0;
        return current > 0 && familyTargetTotal(family) === 0;
      })
    : [];

  return (
    <>
      <div className="mode-pill" role="status">
        <span className="mode-pill-label">Mode:</span>
        <strong className="mode-pill-value">
          {isTargetMode ? "Target Manpower Plan" : "Optimize Current Manpower"}
        </strong>
        <span className="mode-pill-hint">Change on the Optimization Mode step.</span>
      </div>

      <section className="controls-panel">
        <SectionHeader title="Inputs" />

        <div className="scenario-accordion-stack">
          <AccordionSection
            id="saudization"
            title="Saudization"
            isOpen={openSections.has("saudization")}
            onToggle={toggleSection}
          >
            <div className="scenario-two-column">
              <div className="scenario-column">
                <SubsectionLabel>A. Overall Saudization</SubsectionLabel>
                <FieldStack>
                  <ToggleField
                    label="Enforce overall Saudization"
                    checked={settings.enforce_saudization}
                    onChange={(value) => onUpdate("enforce_saudization", value)}
                  />
                  <NumberField
                    label="Overall rate"
                    min={0}
                    max={1}
                    value={settings.saudization_rate}
                    disabled={!settings.enforce_saudization}
                    onChange={(value) => onUpdate("saudization_rate", value)}
                  />
                </FieldStack>
                <SubsectionLabel className="scenario-subsection-label--spaced">
                  B. Saudi Labor Fully Loaded Cost Premium{" "}
                  <InfoIcon title="How much more a Saudi employee costs than a non-Saudi in the same job family, fully loaded (salary, allowances, GOSI and other payroll costs). The tool splits each family's actual in-house cost with this premium, so the family's in-house total stays as in the payroll; what changes is the price of each move between Saudi and non-Saudi staff." />
                </SubsectionLabel>
                <FieldStack>
                  <ToggleField
                    label="Use each family's payroll costs"
                    hint="On: each job family uses its own Saudi and non-Saudi costs from the payroll. The premium below then applies only to families without both Saudis and non-Saudis in-house."
                    checked={Boolean(settings.use_payroll_saudi_costs)}
                    onChange={(value) => onUpdate("use_payroll_saudi_costs", value)}
                  />
                  <NumberField
                    label="Saudi cost premium over non-Saudi"
                    hint={
                      configuredPremiumPercent !== null
                        ? `BU configuration: ${configuredPremiumPercent}%. Change it here for this run.`
                        : "Tool default: 20%. Set the BU's own value in the configuration Excel (Cost Assumptions)."
                    }
                    min={0}
                    max={200}
                    step={1}
                    suffix="%"
                    value={premiumPercent}
                    onChange={(percent) => onUpdate("saudi_cost_premium", 1 + Math.max(0, Math.min(200, percent)) / 100)}
                  />
                  <NumberField
                    label="Non-Saudi saving where a family has no non-Saudis"
                    hint={savingHint(configuredNonSaudiSaving, DEFAULT_NON_SAUDI_SAVING)}
                    min={0}
                    max={maxSavingPercent}
                    step={1}
                    suffix="%"
                    value={nonSaudiSavingPercent}
                    onChange={(percent) => onUpdate("non_saudi_saving", savingFromPercent(percent))}
                  />
                </FieldStack>
                <p className="field-caption">
                  {settings.use_payroll_saudi_costs
                    ? `Each family's Saudi and non-Saudi costs come from the payroll, so a family where Saudis cost less keeps that. Families without both use ${premiumPercent}%. `
                    : `A Saudi employee is assumed to cost ${premiumPercent}% more than a non-Saudi in the same job family. 0% = same cost. `}
                  Each family's in-house total stays as in the payroll; only the cost of each Saudization
                  step changes. A family with Saudis but no non-Saudis in-house has no non-Saudi cost in
                  the payroll: a non-Saudi there is assumed to cost {nonSaudiSavingPercent}% less than a
                  Saudi. The Family Changes sheet shows the figure each family used.
                </p>
              </div>
              <div className="scenario-column">
                <SubsectionLabel>
                  C. Saudization by Job Family{" "}
                  <InfoIcon title="Minimum share of Saudis among a family's in-house staff (outsourced workers don't count, as in Nitaqat). The families listed here are chosen in the BU configuration Excel, sheet 'Saudization by Family'." />
                </SubsectionLabel>
                <FieldStack>
                  {saudizationFields.length === 0 ? (
                    <p className="field-caption">
                      No job families are selected for this Business Unit. Choose them in the BU
                      configuration Excel, sheet <strong>Saudization by Family</strong> (Show in
                      tool = Yes). Only the overall rate applies.
                    </p>
                  ) : compactSaudization ? (
                    <table className="target-headcount-table saudization-table">
                      <thead>
                        <tr>
                          <th>Job family</th>
                          <th>Today</th>
                          <th>Minimum</th>
                        </tr>
                      </thead>
                      <tbody>
                        {saudizationFields.map((field) => {
                          const note = todaySaudiNote(field.family);
                          const value = settings.family_saudization_rates[field.family] ?? field.defaultRate;
                          return (
                            <tr key={field.family}>
                              <td>{saudizationFieldLabel(field.family)}</td>
                              <td className="saudization-table-today" title={note.text}>
                                {note.share === null ? (note.text ? "not in payroll" : "—") : `${Math.round(note.share * 100)}%`}
                              </td>
                              <td>
                                <span className="saudization-table-input">
                                  <NumericTextInput
                                    min={0}
                                    max={100}
                                    step={1}
                                    className="number-input target-headcount-input"
                                    value={Math.round(value * 100)}
                                    onChange={(percent) => setFamilySaudizationRate(field.family, percent / 100)}
                                  />
                                  %
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  ) : (
                    saudizationFields.map((field) => {
                      const note = todaySaudiNote(field.family);
                      return (
                        <NumberField
                          key={field.family}
                          label={saudizationFieldLabel(field.family)}
                          hint={note.text || undefined}
                          min={0}
                          max={1}
                          value={settings.family_saudization_rates[field.family] ?? field.defaultRate}
                          onChange={(value) => setFamilySaudizationRate(field.family, value)}
                        />
                      );
                    })
                  )}
                </FieldStack>
                <p className="field-caption">
                  Families shown here are set in the BU configuration Excel (sheet Saudization by
                  Family). 0% = no minimum for that family; it still counts toward the overall rate.
                </p>
              </div>
            </div>
          </AccordionSection>

          <AccordionSection
            id="outsourced"
            title="Outsourced Employees"
            isOpen={openSections.has("outsourced")}
            onToggle={toggleSection}
          >
            <div className="scenario-two-column">
              <div className="scenario-column">
                <SubsectionLabel>
                  A. Outsourcing Risk Factor{" "}
                  <InfoIcon title="The risk factor discounts outsourced workers against the minimum-headcount constraint: an outsourced worker counts as (1 − risk) of an in-house worker. At 0 the haircut is disabled and outsourced workers count as in-house. At 1 they don't count at all." />
                </SubsectionLabel>
                <FieldStack>
                  <NumberField
                    label="Risk factor"
                    min={0}
                    max={1}
                    value={settings.risk_factor}
                    onChange={(value) => onUpdate("risk_factor", value)}
                  />
                </FieldStack>
                <SubsectionLabel className="scenario-subsection-label--spaced">
                  C. Outsourcing Cost Saving{" "}
                  <InfoIcon title="Used only for job families with no outsourced workers in the payroll, so there is no outsourced cost to use: outsourcing is assumed to cost this much less than a Saudi in-house employee in the same family. A family with no in-house staff works back the other way, from its outsourced cost. Families whose costs are in the payroll always use the payroll." />
                </SubsectionLabel>
                <FieldStack>
                  <NumberField
                    label="Outsourcing saving where a family has no outsourced workers"
                    hint={savingHint(configuredOutsourcingSaving, DEFAULT_OUTSOURCING_SAVING)}
                    min={0}
                    max={maxSavingPercent}
                    step={1}
                    suffix="%"
                    value={outsourcingSavingPercent}
                    onChange={(percent) => onUpdate("outsourcing_saving", savingFromPercent(percent))}
                  />
                </FieldStack>
                <p className="field-caption">
                  Outsourcing is assumed to cost {outsourcingSavingPercent}% less than a Saudi employee in
                  families with no outsourced workers today. Families with outsourced workers use their
                  payroll costs.
                </p>
              </div>
              <div className="scenario-column">
                <SubsectionLabel>B. Enter Renegotiated Rate</SubsectionLabel>
                <FieldStack>
                  <ToggleField
                    label="Use negotiated rates"
                    checked={settings.negotiated_rates}
                    onChange={(value) => onUpdate("negotiated_rates", value)}
                  />
                  <NumberField
                    label="Insurance cost"
                    value={settings.negotiated_insurance_cost}
                    disabled={!settings.negotiated_rates}
                    suffix="SAR"
                    onChange={(value) => onUpdate("negotiated_insurance_cost", value)}
                  />
                  <NumberField
                    label="Service margin"
                    value={settings.negotiated_service_margin}
                    disabled={!settings.negotiated_rates}
                    suffix="SAR"
                    onChange={(value) => onUpdate("negotiated_service_margin", value)}
                  />
                </FieldStack>
              </div>
            </div>
          </AccordionSection>

          {/* Workforce Protection is available in BOTH Current and Target mode, so a
              protection set in one mode never applies unseen in the other. Today's Saudis
              are not protected as such: families that must stay Saudi get a minimum under
              Saudization by Job Family. The high-performer sub-block stays Current-mode
              only because the engine ignores it in Target mode by design. */}
          <AccordionSection
            id="protection"
            title="Workforce Protection"
            isOpen={openSections.has("protection")}
            onToggle={toggleSection}
          >
            <FieldStack>
              <ToggleField
                label="Protect tenured employees"
                checked={hasTenureColumn && settings.protect_tenured_inhouse}
                disabled={!hasTenureColumn}
                onChange={(value) => onUpdate("protect_tenured_inhouse", value)}
              />
              <NumberField
                label="Minimum tenure"
                min={0}
                max={60}
                step={0.5}
                value={settings.tenure_threshold_years}
                disabled={!hasTenureColumn || !settings.protect_tenured_inhouse}
                suffix="years"
                onChange={(value) => onUpdate("tenure_threshold_years", value)}
              />
              {!hasTenureColumn ? (
                <p className="field-caption field-caption--warn">
                  Tenure data missing - add a <code>Hire Date</code> column (or a{" "}
                  <code>Tenure</code> column in years) to the Inhouse sheet of the uploaded payroll
                  to enable this protection.
                </p>
              ) : null}
              {!isTargetMode ? (
                <>
                  <ToggleField
                    label="Protect high performers"
                    checked={hasPerformanceColumn && settings.protect_high_performers}
                    disabled={!hasPerformanceColumn}
                    onChange={(value) => onUpdate("protect_high_performers", value)}
                  />
                  <NumberField
                    label="High-performer threshold"
                    min={1}
                    max={5}
                    step={1}
                    value={settings.high_performer_threshold}
                    disabled={!hasPerformanceColumn || !settings.protect_high_performers}
                    suffix="and above"
                    onChange={(value) => onUpdate("high_performer_threshold", value)}
                  />
                  {!hasPerformanceColumn ? (
                    <p className="field-caption field-caption--warn">
                      Performance scores missing - add a{" "}
                      <code>Manpower Performance</code> column (1-5 per
                      employee) to the Inhouse sheet of the uploaded payroll to
                      enable this protection.
                    </p>
                  ) : null}
                </>
              ) : null}
            </FieldStack>
          </AccordionSection>

          {isTargetMode ? (
          <AccordionSection
            id="target"
            title="Target Manpower Plan"
            isOpen={openSections.has("target")}
            onToggle={toggleSection}
          >
            <FieldStack>
              <p className="control-row-hint">
                Set the target headcount per family, broken down by activity.
                Expand a family to edit each activity; the family total is the sum
                of its activities. The activity split drives the supervisor /
                foreman / safety-officer ratios.
              </p>
              {zeroedFamilies.length > 0 ? (
                <p className="field-caption field-caption--warn">
                  Planned to zero: <strong>{zeroedFamilies.join(", ")}</strong>.
                  These families drop out of every driver calculation, so any
                  supervisor, foreman, or safety-officer ratio that depends on
                  them will be computed from 0.
                </p>
              ) : null}
              {allFamilyNames.length === 0 ? (
                <p className="mapping-empty">No families yet. Upload a workbook first.</p>
              ) : (
                <table className="target-headcount-table">
                  <thead>
                    <tr>
                      <th></th>
                      <th>Family</th>
                      <th>Current</th>
                      <th>Target</th>
                    </tr>
                  </thead>
                  <tbody>
                    {allFamilyNames.map((family) => {
                      const currentHc = familyCurrentLookup.get(family);
                      const activities = familyActivities(family);
                      const hasActivities = activities.length > 0;
                      const isOpen = openTargetFamilies.has(family);
                      const targetTotal = familyTargetTotal(family);
                      const placeholder = currentHc !== undefined ? String(currentHc) : "0";
                      return (
                        <Fragment key={family}>
                          <tr className={targetTotal === 0 && (currentHc ?? 0) > 0 ? "target-row--zeroed" : undefined}>
                            <td>
                              {hasActivities ? (
                                <button
                                  type="button"
                                  className="target-expand"
                                  aria-label={isOpen ? "Collapse activities" : "Expand activities"}
                                  onClick={() => toggleTargetFamily(family)}
                                >
                                  {isOpen ? "-" : "+"}
                                </button>
                              ) : null}
                            </td>
                            <td>{family}</td>
                            <td>{currentHc !== undefined ? currentHc : <em>new</em>}</td>
                            <td>
                              {hasActivities ? (
                                <span className="target-total" title="Sum of the activity rows below">
                                  {targetTotal}
                                </span>
                              ) : (
                                <NumericTextInput
                                  min={0}
                                  step={1}
                                  className="number-input target-headcount-input"
                                  value={settings.target_headcounts[family]}
                                  placeholder={placeholder}
                                  onChange={(v) => setTargetHeadcount(family, v)}
                                  onClear={() => setTargetHeadcount(family, null)}
                                />
                              )}
                            </td>
                          </tr>
                          {hasActivities && isOpen
                            ? activities.map((activity) => (
                                <tr key={`${family}::${activity}`} className="target-activity-row">
                                  <td></td>
                                  <td className="target-activity-name">{activity}</td>
                                  <td></td>
                                  <td>
                                    <NumericTextInput
                                      min={0}
                                      step={1}
                                      className="number-input target-headcount-input"
                                      value={activitySplits[family]?.[activity] ?? 0}
                                      onChange={(v) => setActivityTarget(family, activity, v)}
                                    />
                                  </td>
                                </tr>
                              ))
                            : null}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </FieldStack>
          </AccordionSection>
          ) : null}
        </div>

      </section>
    </>
  );
}

function RatioOverrideEditor({
  overrides,
  onUpdate,
}: {
  overrides: Record<string, string>;
  onUpdate: (next: Record<string, string>) => void;
}) {
  return (
    <div className="ratio-overrides">
      <div className="ratio-overrides-head">
        <span className="control-row-label">Max supervisor:worker ratios</span>
        <span className="control-row-hint">
          One supervisor / foreman per N workers. Leave at default unless the policy has been
          revised. Editing one row only changes that family.
        </span>
      </div>
      <div className="ratio-overrides-grid">
        {MAX_RATIO_DEFAULTS.map(({ family, defaultRatio }) => {
          const overrideRatio = overrides[family];
          const effective = overrideRatio ?? defaultRatio;
          const denom = parseRatioDenominator(effective);
          return (
            <label key={family} className="ratio-override-row">
              <span className="ratio-override-family">{family}</span>
              <span className="ratio-override-control">
                <span className="ratio-override-prefix">1 :</span>
                <NumericTextInput
                  min={1}
                  step={1}
                  className="number-input ratio-override-input"
                  value={denom || parseRatioDenominator(defaultRatio) || 0}
                  onChange={(value) => {
                    const next = { ...overrides };
                    if (!Number.isFinite(value) || value <= 0) {
                      delete next[family];
                    } else {
                      next[family] = `1:${value}`;
                    }
                    onUpdate(next);
                  }}
                />
                {overrideRatio ? (
                  <button
                    type="button"
                    className="ratio-override-reset"
                    onClick={() => {
                      const next = { ...overrides };
                      delete next[family];
                      onUpdate(next);
                    }}
                  >
                    Reset
                  </button>
                ) : (
                  <span className="ratio-override-default">default</span>
                )}
              </span>
            </label>
          );
        })}
      </div>
    </div>
  );
}
