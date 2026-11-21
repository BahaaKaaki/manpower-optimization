import type { SupplierSummaryData } from "../types";
import { formatCurrency, formatNumber } from "../utils/format";

/**
 * Suppliers in the uploaded payroll, with the service charge and insurance actually used
 * (from the BU configuration's Suppliers / Insurers sheets when filled, else the worker rows),
 * and mismatches between those sheets and the Subcontractor sheet.
 */
export function SupplierSummary({ data }: { data?: SupplierSummaryData }) {
  if (!data || data.suppliers.length === 0) return null;
  const notes: string[] = [];
  if (data.unlisted_suppliers.length > 0) {
    notes.push(`Not in the BU configuration's Suppliers sheet, so their rows' own amounts apply: ${data.unlisted_suppliers.join(", ")}.`);
  }
  if (data.unused_suppliers.length > 0) {
    notes.push(`In the BU configuration's Suppliers sheet but no workers in this payroll: ${data.unused_suppliers.join(", ")}.`);
  }
  if (data.unlisted_insurers.length > 0) {
    notes.push(`Insurance companies not in the BU configuration's Insurers sheet: ${data.unlisted_insurers.join(", ")}.`);
  }

  return (
    <div className="extra-cost-summary">
      <p className="field-caption">
        {data.has_suppliers_sheet || data.has_insurers_sheet
          ? "Amounts come from the BU configuration's Suppliers / Insurers sheets where filled, else from each worker's row. Monthly SAR per worker."
          : "Amounts come from each worker's row. To set each supplier's terms in one place, fill the Suppliers sheet of the BU configuration Excel."}
      </p>
      <div className="cost-basis-scroll">
        <table className="target-headcount-table supplier-table">
          <thead>
            <tr>
              <th>Supplier</th>
              <th>Workers</th>
              <th>Service charge</th>
              <th>Insurance</th>
              <th>Risk</th>
              <th>Contract end</th>
            </tr>
          </thead>
          <tbody>
            {data.suppliers.map((row) => (
              <tr key={row.supplier}>
                <td>
                  {row.supplier}
                  {data.has_suppliers_sheet && !row.in_sheet ? <span className="cost-basis-note">not in the configuration</span> : null}
                </td>
                <td>{formatNumber(row.workers, 0)}</td>
                <td>{formatCurrency(row.service_charge)}</td>
                <td>{formatCurrency(row.insurance)}</td>
                <td>{row.risk === null || row.risk === undefined ? "—" : `${Math.round(row.risk * 100)}%`}</td>
                <td>{row.contract_end ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {[...notes, ...data.warnings].map((note) => (
        <p key={note} className="field-caption field-caption--warn">
          {note}
        </p>
      ))}
    </div>
  );
}
