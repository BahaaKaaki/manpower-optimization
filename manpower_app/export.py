from __future__ import annotations

import io

import pandas as pd


def build_results_workbook(
    results_df: pd.DataFrame,
    summary_data: dict[str, list[object]],
    processing_debug_df: pd.DataFrame | None = None,
    audit_df: pd.DataFrame | None = None,
    cost_basis_df: pd.DataFrame | None = None,
    supplier_headroom_df: pd.DataFrame | None = None,
    family_changes_df: pd.DataFrame | None = None,
) -> bytes:
    """Build the results workbook (desktop export and Streamlit download)."""
    output_buffer = io.BytesIO()
    with pd.ExcelWriter(output_buffer, engine="openpyxl") as writer:
        results_df.to_excel(writer, sheet_name="Optimization Results", index=False)
        if family_changes_df is not None and not family_changes_df.empty:
            family_changes_df.to_excel(writer, sheet_name="Family Changes", index=False)
        if cost_basis_df is not None and not cost_basis_df.empty:
            cost_basis_df.to_excel(writer, sheet_name="Cost Basis", index=False)
        if supplier_headroom_df is not None and not supplier_headroom_df.empty:
            supplier_headroom_df.to_excel(writer, sheet_name="Supplier Headroom", index=False)
        if audit_df is not None:
            audit_df.to_excel(writer, sheet_name="Optimization Audit", index=False)
        if processing_debug_df is not None:
            processing_debug_df.to_excel(writer, sheet_name="Model Processing", index=False)
        pd.DataFrame(summary_data).to_excel(writer, sheet_name="Summary", index=False)

    output_buffer.seek(0)
    return output_buffer.getvalue()
