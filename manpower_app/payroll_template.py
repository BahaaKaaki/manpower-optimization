"""Blank payroll workbook (the "Manpower.xlsx" input) that the Upload screen offers for download.

It lists every column the tool reads, so CPC can check an ERP export against it, and ships
four empty "Extra Cost" columns per sheet for generic / future cost items: anything typed
there is added to the employee's monthly cost (see ``manpower_app.costs``).
"""

from __future__ import annotations

import io

import openpyxl
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill

from manpower_app.costs import EXTRA_COST_TEMPLATE_COLUMNS
from manpower_app.payroll_schema import (
    INHOUSE_COST_COLUMNS as INHOUSE_COST_SCHEMA,
    INSURANCE_COLUMN,
    SERVICE_MARGIN_COLUMN,
    SUBCONTRACTOR_BASE_COST_COLUMNS,
    column_headers,
)
from manpower_app.pipeline import REQUIRED_INHOUSE_COLUMNS, REQUIRED_SUBCONTRACTOR_COLUMNS
from manpower_app.suppliers import INSURER_SHEET_COLUMNS, SUPPLIER_SHEET_COLUMNS

# Monthly SAR per employee. Same list (and spellings) the cost engine adds up.
INHOUSE_COST_COLUMNS = column_headers(INHOUSE_COST_SCHEMA)
INHOUSE_OPTIONAL_COLUMNS = ["Hire Date", "Manpower Performance"]
SUBCONTRACTOR_COST_COLUMNS = [
    *column_headers(SUBCONTRACTOR_BASE_COST_COLUMNS),
    INSURANCE_COLUMN.header,
    SERVICE_MARGIN_COLUMN.header,
]
SUBCONTRACTOR_OPTIONAL_COLUMNS = ["Sponser", "Insurance Company"]

_REQUIRED_FILL = PatternFill(start_color="336B24", end_color="336B24", fill_type="solid")
_COST_FILL = PatternFill(start_color="3F4A57", end_color="3F4A57", fill_type="solid")
_OPTIONAL_FILL = PatternFill(start_color="7C8799", end_color="7C8799", fill_type="solid")
_EXTRA_FILL = PatternFill(start_color="C27803", end_color="C27803", fill_type="solid")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_NOTE_FONT = Font(italic=True, color="475264")

_EXTRA_COST_COMMENT = (
    "Generic / future cost item, monthly SAR per employee. Name it 'Extra Cost', a dash, then "
    "what the cost is: 'Extra Cost - Levy 2027', 'Extra Cost - Training'. Blank = 0. "
    "Add more columns the same way."
)


def _write_sheet(ws, groups: list[tuple[list[str], PatternFill]]) -> None:
    headers: list[str] = []
    fills: list[PatternFill] = []
    for names, fill in groups:
        for name in names:
            if name not in headers:
                headers.append(name)
                fills.append(fill)
    ws.append(headers)
    for index, (cell, fill) in enumerate(zip(ws[1], fills), start=1):
        cell.fill = fill
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(vertical="center", horizontal="left")
        ws.column_dimensions[cell.column_letter].width = max(12, len(str(cell.value)) + 4)
        if str(cell.value).startswith("Extra Cost"):
            cell.comment = Comment(_EXTRA_COST_COMMENT, "Manpower Optimization")
    ws.freeze_panes = "A2"


def build_payroll_template() -> bytes:
    wb = openpyxl.Workbook()

    readme = wb.active
    readme.title = "README"
    lines = [
        ("Manpower payroll template", Font(bold=True, size=14)),
        ("", None),
        ("One workbook, two sheets: Inhouse (employees) and Subcontractor (outsourced workers). "
         "One row per person. All amounts are monthly SAR per person.", _NOTE_FONT),
        ("", None),
        ("Green headers are required. The upload stops if one is missing.", _NOTE_FONT),
        ("Dark headers are the cost items the tool adds up. Missing ones count as 0, so keep the "
         "names exactly as written.", _NOTE_FONT),
        ("Grey headers are optional: Hire Date (Inhouse) enables tenure protection, Manpower "
         "Performance (1-5, Inhouse) enables high-performer protection, Sponser (the supplier) links "
         "each outsourced worker to the Suppliers sheet and sets the default insurance cost, and "
         "Insurance Company links to the Insurers sheet.", _NOTE_FONT),
        ("Nationality counts as Saudi when it says Saudi, Saudi Arabian, Saudi Arabia, KSA or "
         "K.S.A (or \u0633\u0639\u0648\u062f\u064a in Arabic).", _NOTE_FONT),
        ("", None),
        ("Generic / future cost items (orange headers)", Font(bold=True)),
        ("Each sheet has four empty columns: Extra Cost 1 to Extra Cost 4. Use them for any cost the "
         "ERP export does not have yet: a new levy, an allowance, a training budget.", _NOTE_FONT),
        ("- Name each column 'Extra Cost', a dash, then what the cost is: 'Extra Cost - Levy 2027', "
         "'Extra Cost - Training', 'Extra Cost - Housing Allowance'. Any column named this way is "
         "picked up.", _NOTE_FONT),
        ("- Need more? Add more columns named the same way. There is no limit.", _NOTE_FONT),
        ("- Enter monthly SAR per person. Blank = 0. A negative amount (e.g. a wage subsidy) "
         "lowers the cost.", _NOTE_FONT),
        ("- Every Extra Cost column is added to the person's cost, in-house or outsourced. After "
         "upload the tool lists each column it found with its monthly total, so you can check it.", _NOTE_FONT),
        ("", None),
        ("Your own extra columns (names, IDs, departments...) can stay; the tool ignores columns it "
         "does not use.", _NOTE_FONT),
        ("", None),
        ("Suppliers and Insurers sheets (optional)", Font(bold=True)),
        ("Suppliers: one row per manpower supplier, named exactly as in the Subcontractor sheet's "
         "Sponser column, with its Service Charge and Insurance (monthly SAR per worker), an optional "
         "Risk (e.g. 20%) and Contract End. A filled cell replaces the amount on every worker row of that "
         "supplier, so changing a supplier's rate is one cell. Blank cells keep the worker rows' values.",
         _NOTE_FONT),
        ("Insurers: one row per insurance company with its monthly rate per worker, linked through the "
         "Subcontractor sheet's Insurance Company column. An insurer's rate wins over the supplier's.",
         _NOTE_FONT),
        ("A supplier's Risk replaces the overall risk factor for its workers: each job family uses the "
         "average over its outsourced workers. The BU configuration's per-family risk still wins.",
         _NOTE_FONT),
    ]
    for row, (text, font) in enumerate(lines, start=1):
        cell = readme.cell(row=row, column=1, value=text or None)
        if font is not None:
            cell.font = font
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    readme.column_dimensions["A"].width = 110

    _write_sheet(
        wb.create_sheet("Inhouse"),
        [
            (REQUIRED_INHOUSE_COLUMNS, _REQUIRED_FILL),
            (INHOUSE_OPTIONAL_COLUMNS, _OPTIONAL_FILL),
            (INHOUSE_COST_COLUMNS, _COST_FILL),
            (list(EXTRA_COST_TEMPLATE_COLUMNS), _EXTRA_FILL),
        ],
    )
    _write_sheet(
        wb.create_sheet("Subcontractor"),
        [
            (REQUIRED_SUBCONTRACTOR_COLUMNS, _REQUIRED_FILL),
            (SUBCONTRACTOR_OPTIONAL_COLUMNS, _OPTIONAL_FILL),
            (SUBCONTRACTOR_COST_COLUMNS, _COST_FILL),
            (list(EXTRA_COST_TEMPLATE_COLUMNS), _EXTRA_FILL),
        ],
    )

    for title, headers in (("Suppliers", SUPPLIER_SHEET_COLUMNS), ("Insurers", INSURER_SHEET_COLUMNS)):
        ws = wb.create_sheet(title)
        ws.append(list(headers))
        for cell in ws[1]:
            cell.fill = _OPTIONAL_FILL
            cell.font = _HEADER_FONT
            ws.column_dimensions[cell.column_letter].width = max(16, len(str(cell.value)) + 6)
        ws.freeze_panes = "A2"

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
