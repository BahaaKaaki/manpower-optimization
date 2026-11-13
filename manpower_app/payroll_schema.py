"""The cost columns the tool reads from the payroll workbook (``Manpower.xlsx``).

One list feeds three things, so they can't drift apart:
* the cost engine (``manpower_app.costs``) adds these columns up per person;
* the downloadable payroll template (``manpower_app.payroll_template``) lists them;
* the upload check (``check_cost_columns``) reports the ones a payroll is missing,
  because a missing cost column silently counts as 0.

Headers are matched ignoring case, extra spaces and punctuation (see ``utils.find_column``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd

from manpower_app.utils import detect_service_fee_column, find_column, safe_numeric


@dataclass(frozen=True)
class CostColumn:
    header: str  # the spelling used in the template
    aliases: tuple[str, ...] = ()  # other accepted spellings

    @property
    def candidates(self) -> list[str]:
        return [self.header, *self.aliases]


# In-house: fully loaded monthly cost per person = the sum of these (+ Extra Cost columns).
INHOUSE_COST_COLUMNS: tuple[CostColumn, ...] = (
    CostColumn("Basic"),
    CostColumn("Housing Paid"),
    CostColumn("Housing Unpaid"),
    CostColumn("Tickt Paid"),
    CostColumn("Tickt Unpaid"),
    CostColumn("Trans Paid", ("Trans. Paid",)),
    CostColumn("Trans.Unpaid", ("Trans. Unpaid",)),
    CostColumn("Medical Paid"),
    CostColumn("Med.Unpaid", ("Med. Unpaid",)),
    CostColumn("Vac. Paid"),
    CostColumn("Vac. Unpaid"),
    CostColumn("EOS Paid"),
    CostColumn("EOS Unpaid"),
    CostColumn("CO Social"),
    CostColumn("Food Paid"),
    CostColumn("Food Unpaid"),
    CostColumn("Iqama"),
    CostColumn("Paid Before"),
    CostColumn("Bonus"),
    CostColumn("Other Paid"),
    CostColumn("Other Accrude", ("Other Accrued",)),
    CostColumn("Tel. Accrued", ("Te. Accrued",)),
    CostColumn("Tel. Paid", ("Tel.Paid",)),
    CostColumn("Value O.T (SAR)", ("Value O.T", "O.T Value")),
)

# Outsourced: base cost per person = the sum of these (+ Extra Cost columns); insurance and
# the supplier's service margin come on top (or the negotiated values replace them).
SUBCONTRACTOR_BASE_COST_COLUMNS: tuple[CostColumn, ...] = (
    CostColumn("Basic"),
    CostColumn("Housing Paid"),
    CostColumn("Trans Paid"),
    CostColumn("Food"),
    CostColumn("Gosi"),
    CostColumn("Value O.T (SAR)"),
    CostColumn("Government Fees"),
    CostColumn("E.O.S monthly"),
)
# "Insurance" is the header in CPC's ERP export. Blank or 0 = the supplier default.
INSURANCE_COLUMN = CostColumn(
    "Insurance Costs", ("Insurance Cost", "Medical Insurance Cost", "Medical Insurance", "Insurance")
)
SERVICE_MARGIN_COLUMN = CostColumn("Service Margin", ("Service Fee", "Service Fees", "Service Charge"))


def check_cost_columns(df: pd.DataFrame, sheet: str) -> dict:
    """Which expected cost columns a payroll sheet is missing.

    ``sheet`` is "inhouse" or "subcontractor". Returns ``{"expected": n, "missing": [header,
    ...]}``; the subcontractor result also says where insurance comes from: "column" (the
    payroll's own values), "empty" (the column exists but has no amounts, so supplier
    defaults apply) or "missing" (no column, supplier defaults apply)."""
    columns = list(df.columns)
    if sheet == "inhouse":
        expected = list(INHOUSE_COST_COLUMNS)
        missing = [column.header for column in expected if find_column(columns, column.candidates) is None]
        return {"expected": len(expected), "missing": missing}

    expected = [*SUBCONTRACTOR_BASE_COST_COLUMNS, INSURANCE_COLUMN, SERVICE_MARGIN_COLUMN]
    missing = [
        column.header
        for column in SUBCONTRACTOR_BASE_COST_COLUMNS
        if find_column(columns, column.candidates) is None
    ]
    insurance_header = find_column(columns, INSURANCE_COLUMN.candidates)
    if insurance_header is None:
        missing.append(INSURANCE_COLUMN.header)
        insurance = "missing"
    elif df.empty or not (df[insurance_header].apply(safe_numeric) > 0).any():
        insurance = "empty"
    else:
        insurance = "column"
    if detect_service_fee_column(columns) is None and find_column(columns, SERVICE_MARGIN_COLUMN.candidates) is None:
        missing.append(SERVICE_MARGIN_COLUMN.header)
    return {"expected": len(expected), "missing": missing, "insurance": insurance}


def column_headers(columns: Iterable[CostColumn]) -> list[str]:
    return [column.header for column in columns]
