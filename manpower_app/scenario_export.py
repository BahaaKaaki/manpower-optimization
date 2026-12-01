"""Excel comparison of saved scenarios (the desktop app's "Compare scenarios" export).

The desktop keeps saved scenarios locally (settings + results summary + per-family mix);
it sends the selected ones here and gets back a workbook with:
* "Comparison": one column per scenario, one row per result or setting;
* "Headcount by Family": per family, each scenario's Saudi / non-Saudi / outsourced mix.
"""

from __future__ import annotations

import io
from typing import Any

import pandas as pd

from manpower_app.utils import safe_numeric



def _unique_names(scenarios: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for index, scenario in enumerate(scenarios, start=1):
        base = str(scenario.get("name") or f"Scenario {index}").strip() or f"Scenario {index}"
        name, counter = base, 2
        while name in names:
            name = f"{base} ({counter})"
            counter += 1
        names.append(name)
    return names


def _sar(value: Any) -> Any:
    return round(safe_numeric(value)) if value is not None else None


def _percent_of(value: Any) -> str:
    return f"{safe_numeric(value) * 100:.0f}%"


def _family_rates(settings: dict[str, Any]) -> str:
    rates = settings.get("family_saudization_rates") or {}
    shown = [f"{family} {safe_numeric(rate) * 100:.0f}%" for family, rate in rates.items() if safe_numeric(rate) > 0]
    return ", ".join(shown) or "None"


def _metrics(scenario: dict[str, Any]) -> dict[str, Any]:
    summary = scenario.get("summary") or {}
    settings = scenario.get("settings") or {}
    mode = str(scenario.get("mode") or summary.get("optimization_mode") or settings.get("optimization_mode") or "current")
    current = summary.get("current_payroll_cost")
    optimized = summary.get("optimized_payroll", summary.get("total_cost"))
    savings = (safe_numeric(current) - safe_numeric(optimized)) if mode == "current" and current else None
    negotiated = settings.get("negotiated_rates")
    tenure = settings.get("protect_tenured_inhouse")
    high_performers = settings.get("protect_high_performers")
    discount = settings.get("outsource_cost_discount")
    return {
        "Payroll file": scenario.get("payroll_file") or "",
        "Saved": scenario.get("saved_at") or "",
        "Mode": "Target manpower plan" if mode == "target" else "Optimize current manpower",
        "Status": summary.get("optimization_status") or "",
        "Monthly payroll after optimization (SAR)": _sar(optimized),
        "Current monthly payroll (SAR)": _sar(current) if mode == "current" and current else None,
        "Monthly savings (SAR)": round(savings) if savings is not None else None,
        "Savings rate (%)": (
            round(safe_numeric(summary.get("optimized_savings")) * 100, 2) if mode == "current" and current else None
        ),
        "Saudization achieved (%)": round(safe_numeric(summary.get("saudization_achieved")), 2),
        "In-house Saudi": int(safe_numeric(summary.get("total_saudi_final"))),
        "In-house non-Saudi": int(safe_numeric(summary.get("total_non_saudi_final"))),
        "Outsourced": int(safe_numeric(summary.get("total_outsourced_final"))),
        "Total headcount": int(safe_numeric(summary.get("total_employees_final"))),
        "Overall Saudization rate required": (
            _percent_of(settings.get("saudization_rate")) if settings.get("enforce_saudization", True) else "Off"
        ),
        "Saudization minimums by family": _family_rates(settings),
        "Risk factor": settings.get("risk_factor"),
        "Tenure protection": f"{safe_numeric(settings.get('tenure_threshold_years')):g}+ years" if tenure else "Off",
        "High-performer protection": (
            f"Rating {safe_numeric(settings.get('high_performer_threshold')):g}+" if high_performers else "Off"
        ),
        "Negotiated rates": (
            f"Insurance {safe_numeric(settings.get('negotiated_insurance_cost')):g}, service charge "
            f"{safe_numeric(settings.get('negotiated_service_margin')):g} SAR"
            if negotiated
            else "Off"
        ),
        "Saudi / non-Saudi cost basis": (
            "Payroll per family" if settings.get("use_payroll_saudi_costs") else "Saudi premium"
        ),
        "Saudi labor fully loaded cost premium": (
            _percent_of(max(0.0, safe_numeric(settings.get("saudi_cost_premium")) - 1))
            if settings.get("saudi_cost_premium") is not None
            else None
        ),
        # Blank for scenarios saved before these were on the Inputs screen.
        "Non-Saudi saving where a family has no non-Saudis": (
            _percent_of(settings.get("non_saudi_saving")) if settings.get("non_saudi_saving") is not None else None
        ),
        "Outsourcing saving where a family has no outsourced workers": (
            _percent_of(settings.get("outsourcing_saving")) if settings.get("outsourcing_saving") is not None else None
        ),
        "Outsource cost discount": _percent_of(discount) if discount is not None else "Off",
    }


def comparison_frame(scenarios: list[dict[str, Any]]) -> pd.DataFrame:
    names = _unique_names(scenarios)
    metrics = [_metrics(scenario) for scenario in scenarios]
    rows = list(metrics[0].keys()) if metrics else []
    return pd.DataFrame(
        {"": rows, **{name: [m.get(row) for row in rows] for name, m in zip(names, metrics)}}
    )


def headcount_frame(scenarios: list[dict[str, Any]]) -> pd.DataFrame:
    names = _unique_names(scenarios)
    families: list[str] = []
    by_scenario: list[dict[str, dict[str, Any]]] = []
    for scenario in scenarios:
        rows = {}
        for row in scenario.get("results") or []:
            family = str(row.get("Job Family") or "").strip()
            if not family:
                continue
            rows[family] = row
            if family not in families:
                families.append(family)
        by_scenario.append(rows)
    columns: dict[str, list[Any]] = {"Job Family": families}
    for name, rows in zip(names, by_scenario):
        for label, key in (("Saudi", "Saudi Labor"), ("Non-Saudi", "In-House Non-Saudi Labor"), ("Outsourced", "Outsourced Labor")):
            columns[f"{name} - {label}"] = [
                int(safe_numeric(rows[family].get(key))) if family in rows else None for family in families
            ]
        columns[f"{name} - Monthly cost (SAR)"] = [
            round(safe_numeric(rows[family].get("Total Cost (SAR)"))) if family in rows else None for family in families
        ]
    return pd.DataFrame(columns)


def build_comparison_workbook(scenarios: list[dict[str, Any]]) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        comparison_frame(scenarios).to_excel(writer, sheet_name="Comparison", index=False)
        headcount_frame(scenarios).to_excel(writer, sheet_name="Headcount by Family", index=False)
        for sheet in writer.sheets.values():
            for column in sheet.columns:
                width = max(len(str(cell.value or "")) for cell in column)
                sheet.column_dimensions[column[0].column_letter].width = min(60, max(12, width + 2))
    return buffer.getvalue()
