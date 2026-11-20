import type { ExtraCostColumn, ExtraCostColumns } from "../types";
import { formatCurrency, formatNumber } from "../utils/format";

export function extraCostTotals(columns?: ExtraCostColumns) {
  const all = [...(columns?.inhouse ?? []), ...(columns?.subcontractor ?? [])];
  return {
    count: all.length,
    used: all.filter((column) => column.employees_with_value > 0).length,
    monthlyTotal: all.reduce((sum, column) => sum + (Number(column.monthly_total) || 0), 0),
  };
}

/** One-line summary for collapsed headers, e.g. "2 in use · SAR 41,250 / month". */
export function extraCostSubtitle(columns?: ExtraCostColumns): string {
  const { count, used, monthlyTotal } = extraCostTotals(columns);
  if (count === 0) return "None in this payroll";
  if (used === 0) return `${count} empty column${count === 1 ? "" : "s"} · nothing added`;
  return `${used} in use · ${formatCurrency(monthlyTotal)} / month`;
}

/**
 * Generic / future cost items found in the uploaded payroll: every column whose name starts
 * with "Extra Cost" is added to the person's monthly cost. Listing them with their totals lets
 * the user confirm the tool picked up exactly what they added.
 */
export function ExtraCostSummary({ columns }: { columns?: ExtraCostColumns }) {
  const groups: Array<[string, ExtraCostColumn[]]> = [
    ["In-house", columns?.inhouse ?? []],
    ["Outsourced", columns?.subcontractor ?? []],
  ];
  const { count } = extraCostTotals(columns);

  if (count === 0) {
    return (
      <p className="field-caption">
        No extra cost columns in this payroll. To add a new cost (a levy, an allowance, a training
        budget), add a column to the Inhouse or Subcontractor sheet named <code>Extra Cost</code>, a
        dash, then what the cost is, e.g. <code>Extra Cost - Levy 2027</code>, and enter the monthly
        SAR per person. The payroll template has four ready.
      </p>
    );
  }

  const unreadable = groups.flatMap(([, list]) => list.filter((column) => column.non_numeric_cells > 0));

  return (
    <div className="extra-cost-summary">
      <table className="target-headcount-table extra-cost-table">
        <thead>
          <tr>
            <th>Column</th>
            <th>Sheet</th>
            <th>People</th>
            <th>Monthly total</th>
          </tr>
        </thead>
        <tbody>
          {groups.flatMap(([sheet, list]) =>
            list.map((column) => {
              const empty = column.employees_with_value === 0;
              return (
                <tr key={`${sheet}:${column.column}`} className={empty ? "extra-cost-row--empty" : undefined}>
                  <td>{column.column}</td>
                  <td>{sheet}</td>
                  <td>{empty ? "empty" : formatNumber(column.employees_with_value, 0)}</td>
                  <td>{empty ? "-" : formatCurrency(column.monthly_total)}</td>
                </tr>
              );
            }),
          )}
        </tbody>
      </table>
      {unreadable.map((column) => (
        <p key={`warn:${column.column}`} className="field-caption field-caption--warn">
          {column.column}: {column.non_numeric_cells} cell{column.non_numeric_cells === 1 ? " isn't a number" : "s aren't numbers"} and
          {column.non_numeric_cells === 1 ? " was" : " were"} counted as 0.
        </p>
      ))}
      <p className="field-caption">
        Each column is added to the person's monthly cost, before and after optimization. Empty
        columns add nothing.
      </p>
    </div>
  );
}
