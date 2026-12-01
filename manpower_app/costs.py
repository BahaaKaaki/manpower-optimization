from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

import pandas as pd

from manpower_app.payroll_schema import (
    INHOUSE_COST_COLUMNS,
    INSURANCE_COLUMN,
    SERVICE_MARGIN_COLUMN,
    SUBCONTRACTOR_BASE_COST_COLUMNS,
)
from manpower_app.utils import get_numeric_from_row, is_blank, normalize_lookup_text, safe_numeric


# ── Generic / future cost items ──────────────────────────────────────────────
# Any column in the Inhouse or Subcontractor sheet whose header starts with one of
# these words is added to that employee's monthly cost, so CPC can bring in a new
# cost (a levy, an allowance, a training budget...) without a code change. The
# payroll template ships four empty placeholders named "Extra Cost 1".."Extra Cost 4";
# users rename them ("Extra Cost - Levy 2027") or add more with the same prefix.
EXTRA_COST_PREFIXES: tuple[str, ...] = ("extracost", "additionalcost", "futurecost", "genericcost")
EXTRA_COST_TEMPLATE_COLUMNS: tuple[str, ...] = tuple(f"Extra Cost {n}" for n in range(1, 5))
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def is_extra_cost_column(column) -> bool:
    """True for headers like "Extra Cost 1", "Extra Cost - Levy 2027", "EXTRA_COST_3",
    "Additional Cost: Training", "Future Cost 2" (case, spaces and punctuation ignored)."""
    compact = _NON_ALNUM_RE.sub("", normalize_lookup_text(column))
    return compact.startswith(EXTRA_COST_PREFIXES)


def detect_extra_cost_columns(columns: Iterable) -> list:
    """Extra cost columns in sheet order."""
    return [column for column in columns if is_extra_cost_column(column)]


def extra_cost_amount(row, extra_cost_columns: Sequence = ()) -> float:
    """Sum of the row's extra cost cells (monthly SAR). Blank or non-numeric cells count as 0;
    negative values are kept so a recurring credit (e.g. a wage subsidy) lowers the cost."""
    return sum(safe_numeric(row.get(column)) for column in extra_cost_columns)


def _is_non_numeric(value) -> bool:
    if is_blank(value):
        return False
    if isinstance(value, (int, float)):
        return False
    try:
        float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return True
    return False


def summarize_extra_cost_columns(df: pd.DataFrame, extra_cost_columns: Sequence) -> list[dict]:
    """Per extra cost column: how many employees carry a value, the monthly total, and how
    many cells could not be read as numbers (those count as 0). Shown after upload so the
    user can confirm the tool picked up exactly the costs they added."""
    summary = []
    for column in extra_cost_columns:
        values = df[column] if column in df.columns else pd.Series(dtype="float64")
        numeric = values.apply(safe_numeric) if len(values) else pd.Series(dtype="float64")
        summary.append({
            "column": str(column).strip(),
            "employees_with_value": int((numeric != 0).sum()),
            "monthly_total": float(numeric.sum()),
            "non_numeric_cells": int(values.apply(_is_non_numeric).sum()) if len(values) else 0,
        })
    return summary


# Monthly insurance per outsourced worker (SAR) when neither the BU configuration's
# Suppliers sheet nor the payroll row gives an amount. Each BU can change it in its
# configuration (Cost Assumptions > Default supplier insurance).
DEFAULT_SUPPLIER_INSURANCE = 38.0


def outsource_insurance(row, default_insurance: float = DEFAULT_SUPPLIER_INSURANCE) -> float:
    """Monthly insurance for one outsourced worker: the payroll's own amount, or the default
    when the column is missing, blank or 0. ("Insurance" is the header in CPC's ERP.)"""
    insurance_cost = get_numeric_from_row(row, INSURANCE_COLUMN.candidates)
    return insurance_cost if insurance_cost > 0 else default_insurance


def outsource_service_margin(row, service_fee_column=None) -> float:
    """Monthly service charge (supplier margin) for one outsourced worker."""
    if service_fee_column:
        return safe_numeric(row.get(service_fee_column))
    return get_numeric_from_row(row, SERVICE_MARGIN_COLUMN.candidates)


def calculate_outsource_employee_cost(
    row,
    service_fee_column=None,
    negotiated_service_margin=False,
    extra_cost_columns: Sequence = (),
):
    # The `negotiated_service_margin` flag historically capped the workbook's per-row
    # margin at 500 SAR (the assumed "negotiated floor"). That floor is now the user's
    # responsibility via the settings.negotiated_service_margin input on the LP path,
    # so the flag is kept for the call-site signature but no longer mutates the cost.
    return (
        calculate_outsource_base_employee_cost(row, extra_cost_columns=extra_cost_columns)
        + outsource_insurance(row)
        + outsource_service_margin(row, service_fee_column)
    )


def calculate_outsource_base_employee_cost(row, extra_cost_columns: Sequence = ()):
    """Outsourced cost before insurance and service margin. Extra cost columns are part of
    the base, so they still apply when the user switches to negotiated rates."""
    return sum(
        get_numeric_from_row(row, column.candidates) for column in SUBCONTRACTOR_BASE_COST_COLUMNS
    ) + extra_cost_amount(row, extra_cost_columns)


def calculate_inhouse_fully_loaded_employee_cost(row, extra_cost_columns: Sequence = ()):
    cost = extra_cost_amount(row, extra_cost_columns) + sum(
        get_numeric_from_row(row, column.candidates) for column in INHOUSE_COST_COLUMNS
    )

    return cost


DEFAULT_SAUDI_COST_PREMIUM = 1.20
# Costs a family's payroll lacks come from these assumptions (Inputs screen; each BU's starting
# values in its configuration, Cost Assumptions):
# - no outsourced workers: outsourced cost = Saudi in-house cost x (1 - outsourcing saving)
# - no non-Saudis in-house: non-Saudi cost = Saudi cost x (1 - non-Saudi saving)
# - no Saudis in-house: Saudi cost = non-Saudi cost x the Saudi premium (above)
DEFAULT_OUTSOURCING_SAVING = 0.30
DEFAULT_NON_SAUDI_SAVING = 0.20
# A saving of 100% would make a cost zero (or, worked backwards, infinite).
MAX_COST_SAVING = 0.90


def clamp_saving(value, default: float) -> float:
    """A saving fraction from the settings, kept between 0 and MAX_COST_SAVING."""
    if value is None:
        return default
    return max(0.0, min(MAX_COST_SAVING, safe_numeric(value)))


def cap_outsourced_at_inhouse(outsourced_unit_cost, inhouse_non_saudi_unit_cost):
    """Enforce the consultant assumption that outsourced workers are not more expensive
    than in-house non-Saudis. If the uploaded workbook has the inversion (e.g. safety
    officers where in-house is cheaper than outsourced), the LP would otherwise prefer
    in-house on cost grounds and ignore the outsourceability rule. Capping outsourced
    at the in-house non-Saudi unit cost neutralizes the cost inversion and lets the
    ratio/outsourceability rule decide. Mirrors the Saudi premium clamp pattern below.
    """
    outsourced = safe_numeric(outsourced_unit_cost)
    inhouse = safe_numeric(inhouse_non_saudi_unit_cost)
    if inhouse <= 0 or outsourced <= 0:
        return outsourced
    return min(outsourced, inhouse)


def bump_inhouse_non_saudi_above_outsourced(
    inhouse_non_saudi_unit_cost,
    outsourced_unit_cost,
    outsourceability_type,
    *,
    epsilon: float = 1.0,
):
    """Symmetric counterpart to ``cap_outsourced_at_inhouse``.

    Consultant feedback from Scenario 1: when in-house non-Saudi cost is naturally
    LESS than outsourced cost in the data (or equal after the existing cap), the LP
    keeps everyone in-house on pure cost grounds — ignoring the outsourceability
    rule. Force a strict cost preference for outsourcing by bumping in-house
    non-Saudi unit cost slightly above outsourced for any family that is at least
    Partially Outsourceable. Saudi in-house cost is intentionally left untouched so
    Saudization compliance still works.
    """
    if outsourceability_type not in {"Fully Outsourceable", "Partially Outsourceable"}:
        return inhouse_non_saudi_unit_cost
    inhouse = safe_numeric(inhouse_non_saudi_unit_cost)
    outsourced = safe_numeric(outsourced_unit_cost)
    if inhouse <= 0 or outsourced <= 0:
        return inhouse_non_saudi_unit_cost
    if inhouse <= outsourced:
        return outsourced + epsilon
    return inhouse


def calculate_inhouse_cost_split(
    average_cost,
    saudi_count,
    non_saudi_count,
    saudi_premium=DEFAULT_SAUDI_COST_PREMIUM,
    minimum_premium=1.0,
):
    """Split a blended in-house average cost into per-Saudi and per-non-Saudi costs.

    ``saudi_premium`` is the assumed multiplier of Saudi cost over non-Saudi cost (1.20 by
    default — Saudis cost 20% more). The user can override it via the soft-input settings
    to model "what if Saudis cost X% more". The premium is floored at ``1.0`` so Saudis
    can never be cheaper than non-Saudis within a job family — if the inputs would
    produce that inversion, we fall back to 1.0 × non-Saudi.

    ``minimum_premium`` lowers that floor. The payroll-cost switch passes 0 with the family's
    own Saudi / non-Saudi ratio, which can be below 1 where Saudis cost less.
    """
    average_cost = safe_numeric(average_cost)
    saudi_count = safe_numeric(saudi_count)
    non_saudi_count = safe_numeric(non_saudi_count)
    premium = safe_numeric(saudi_premium) or DEFAULT_SAUDI_COST_PREMIUM
    premium = max(safe_numeric(minimum_premium), premium)

    if saudi_count + non_saudi_count == 0:
        non_saudi_cost = average_cost * 2 / (1 + premium)
    else:
        non_saudi_cost = (
            average_cost * (saudi_count + non_saudi_count)
            / (non_saudi_count + premium * saudi_count)
        )

    return pd.Series(
        [non_saudi_cost, premium * non_saudi_cost],
        index=[
            "Fully Loaded Cost per In-house Non-Saudi Employee",
            "Fully Loaded Cost per In-house Saudi Employee",
        ],
    )
