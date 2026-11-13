import { useState } from "react";

import { formatCurrency } from "../utils/format";

type Row = Record<string, number | string | null>;

/** Max service charge and headroom per family and supplier. */
export function SupplierHeadroomTable({ rows }: { rows?: Row[] }) {
  if (!rows || rows.length === 0) return null;
  return (
    <div className="cost-basis">
      <p className="cost-basis-intro">
        <strong>By supplier.</strong> The same breakeven per supplier, using each supplier's own base
        cost and insurance. Negative headroom: that supplier already costs more than in-house staff for
        the family.
      </p>
      <div className="cost-basis-scroll">
        <table className="target-headcount-table cost-basis-table">
          <thead>
            <tr>
              <th>Job family</th>
              <th>Supplier</th>
              <th>Workers</th>
              <th>Charge today</th>
              <th>Max charge</th>
              <th>Headroom</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const headroom = numberOrNull(row["Headroom"]);
              return (
                <tr key={`${row["Job Family"]}|${row["Supplier"]}`}>
                  <td>{String(row["Job Family"])}</td>
                  <td className="cost-basis-source">{String(row["Supplier"])}</td>
                  <td>{String(row["Workers"])}</td>
                  <td>{money(row["Service Charge Today"])}</td>
                  <td>{money(row["Max Service Charge"])}</td>
                  <td className={headroom === null ? undefined : headroom < 0 ? "cost-basis-negative" : "cost-basis-positive"}>
                    {headroom === null ? "—" : money(headroom)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function money(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  return Number.isFinite(number) ? formatCurrency(number) : "—";
}

function numberOrNull(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

/**
 * Per family: the in-house non-Saudi and outsourced cost per person per month, where the
 * outsourced cost comes from (payroll, an estimate, a setting), today's supplier service
 * charge, and the most a supplier could charge before outsourcing stops saving money.
 */
export function CostBasisTable({ rows }: { rows: Row[] }) {
  const [onlyOutsourceable, setOnlyOutsourceable] = useState(false);
  const withCosts = rows.filter((row) => row["In-house Non-Saudi Cost"] !== undefined);
  if (withCosts.length === 0) return null;
  const visible = onlyOutsourceable
    ? withCosts.filter((row) => numberOrNull(row["Max Service Charge"]) !== null)
    : withCosts;
  const overBreakeven = withCosts.filter((row) => (numberOrNull(row["Service Charge Headroom"]) ?? 0) < 0);

  return (
    <div className="cost-basis">
      <p className="cost-basis-intro">
        Costs per person per month. <strong>Max service charge</strong> is the supplier charge at which
        outsourcing a family costs the same as employing a non-Saudi in-house; <strong>headroom</strong> is
        that minus today's average charge. Use it to see where supplier rates leave room, and where they
        already cost more than in-house staff.
      </p>
      {overBreakeven.length > 0 ? (
        <p className="field-caption field-caption--warn">
          Outsourcing already costs more than in-house non-Saudi staff for{" "}
          <strong>{overBreakeven.map((row) => String(row["Job Family"])).join(", ")}</strong>: the
          supplier's charge is above the breakeven. Worth renegotiating.
        </p>
      ) : null}
      <label className="cost-basis-filter">
        <input
          type="checkbox"
          checked={onlyOutsourceable}
          onChange={(event) => setOnlyOutsourceable(event.target.checked)}
        />
        Only families with a max service charge
      </label>
      <div className="cost-basis-scroll">
        <table className="target-headcount-table cost-basis-table">
          <thead>
            <tr>
              <th>Job family</th>
              <th>In-house non-Saudi</th>
              <th>Outsourced</th>
              <th>Outsourced cost from</th>
              <th>Charge today</th>
              <th>Max charge</th>
              <th>Headroom</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((row) => {
              const headroom = numberOrNull(row["Service Charge Headroom"]);
              return (
                <tr key={String(row["Job Family"])}>
                  <td>{String(row["Job Family"])}</td>
                  <td>
                    {money(row["In-house Non-Saudi Cost"])}
                    {row["In-house Cost Source"] && row["In-house Cost Source"] !== "Payroll" ? (
                      <span className="cost-basis-note">{String(row["In-house Cost Source"])}</span>
                    ) : null}
                  </td>
                  <td>{money(row["Outsourced Cost"])}</td>
                  <td className="cost-basis-source">{String(row["Outsourced Cost Source"] ?? "")}</td>
                  <td>{money(row["Service Charge Today"])}</td>
                  <td>{money(row["Max Service Charge"])}</td>
                  <td
                    className={
                      headroom === null ? undefined : headroom < 0 ? "cost-basis-negative" : "cost-basis-positive"
                    }
                  >
                    {headroom === null ? "—" : money(headroom)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="field-caption">
        A dash means no breakeven: the family can't be outsourced, or one of its costs is an
        estimate (no outsourced or no in-house staff today) and needs a supplier quote. Where a
        supplier costs more than in-house non-Saudi staff, the model caps the outsourced cost at the
        in-house cost so the outsourceability rule decides.
      </p>
    </div>
  );
}
