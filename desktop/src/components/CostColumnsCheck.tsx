import type { CostColumnChecks } from "../types";

export function missingCostColumnCount(checks?: CostColumnChecks): number {
  return (checks?.inhouse?.missing.length ?? 0) + (checks?.subcontractor?.missing.length ?? 0);
}

const INSURANCE_NOTES: Record<string, string> = {
  empty:
    "The Insurance column has no amounts, so each outsourced worker's insurance comes from the BU configuration (Suppliers sheet, else the default supplier insurance).",
  missing:
    "There is no insurance column, so each outsourced worker's insurance comes from the BU configuration (Suppliers sheet, else the default supplier insurance).",
};

/**
 * Standard cost columns the payroll lacks. A missing cost column silently counts as 0,
 * so the costs (and savings) would come out too low without this warning.
 */
export function CostColumnsCheck({ checks }: { checks?: CostColumnChecks }) {
  if (!checks || (!checks.inhouse && !checks.subcontractor)) return null;
  const expected = (checks.inhouse?.expected ?? 0) + (checks.subcontractor?.expected ?? 0);
  const groups: Array<[string, string[]]> = [
    ["In-house", checks.inhouse?.missing ?? []],
    ["Outsourced", checks.subcontractor?.missing ?? []],
  ];
  const missing = missingCostColumnCount(checks);
  // Newer engines count the workers left on the default supplier insurance (the Suppliers
  // sheet can supply insurance even when the payroll column is empty).
  const defaulted = checks.subcontractor?.insurance_defaulted;
  const defaultInsurance = checks.subcontractor?.default_insurance ?? 38;
  const insuranceNote =
    defaulted === undefined
      ? checks.subcontractor?.insurance
        ? INSURANCE_NOTES[checks.subcontractor.insurance]
        : undefined
      : defaulted > 0
        ? `${defaulted} outsourced worker${defaulted === 1 ? " has" : "s have"} no insurance amount in the payroll or the BU configuration's Suppliers sheet, so the default supplier insurance applies (SAR ${defaultInsurance} a month, set in the configuration's Cost Assumptions).`
        : undefined;

  return (
    <div className="cost-check">
      {missing === 0 ? (
        <p className="cost-check-ok">
          <span aria-hidden>✓</span> All {expected} standard cost columns found.
        </p>
      ) : (
        <div className="field-caption field-caption--warn">
          <strong>
            {missing} cost column{missing === 1 ? " isn't" : "s aren't"} in this payroll, so{" "}
            {missing === 1 ? "it counts" : "they count"} as 0:
          </strong>
          <ul className="cost-check-list">
            {groups
              .filter(([, names]) => names.length > 0)
              .map(([sheet, names]) => (
                <li key={sheet}>
                  <span className="cost-check-sheet">{sheet}:</span> {names.join(", ")}
                </li>
              ))}
          </ul>
          If your payroll has them under another name, rename the header to match the payroll
          template and upload again.
        </div>
      )}
      {insuranceNote ? <p className="field-caption">{insuranceNote}</p> : null}
    </div>
  );
}
