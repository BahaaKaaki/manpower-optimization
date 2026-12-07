"""
Excel template export/import for per-BU Configuration.

The BU's Excel is the single source of truth for everything BU-specific:
the mapping pipeline (Profession → Activity → Job Family), the outsourceability
classification per family, supervisor:worker ratios, ratio drivers, and the
cost-assumption knobs (Saudi pay premium, outsource cost discount).

For a fresh BU the workbook is a "starter": every mapping row is pre-filled
with the tool's hardcoded defaults from ``manpower_app/mappings.py`` and
``manpower_app/rules.py`` so the consultant has a complete editing surface.
The user edits whichever rows differ for their BU and re-uploads.

For an already-configured BU the workbook is a snapshot of the saved values.

Round trip:
    config_json -> build_workbook(...) -> .xlsx bytes -> parse_workbook(...) -> config_json

Backwards-compatible: PR-#2-era 4-sheet workbooks (Outsourceability + Ratios +
Drivers + optional Engine Knobs) still parse. Missing new sheets simply fall
back to the engine's hardcoded defaults.
"""

from __future__ import annotations

import datetime as _dt
import io
import re
from dataclasses import dataclass, field
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
import pandas as pd

from manpower_app.costs import DEFAULT_SUPPLIER_INSURANCE, MAX_COST_SAVING
from manpower_app.suppliers import (
    SUPPLIER_SHEET_COLUMNS,
    SUPPLIERS_SHEET,
    SupplierBook,
    supplier_book_from_config,
    supplier_book_from_frames,
    supplier_book_rows,
)
from manpower_app.mappings import (
    ACTIVITY_MAPPING,
    JOB_FAMILY_MAPPING,
    PROFESSION_MAPPING,
)
from manpower_app.rules import MAXIMUM_RATIO_RULES, OUTSOURCEABILITY_RULES


VALID_OUTSOURCEABILITY = {"Fully Outsourceable", "Partially Outsourceable", "Not Outsourceable"}
RATIO_PATTERN = re.compile(r"^\s*1\s*:\s*\d+\s*$")

COST_ASSUMPTIONS = [
    ("Saudi pay premium", "How much more Saudi employees cost than non-Saudis (e.g. 1.20 = 20% more). Must be between 1.0 and 3.0. Blank = use the tool's default (1.20). This is the starting value of the Saudi Labor Fully Loaded Cost Premium on the Inputs screen, where it can still be changed per run."),
    ("Non-Saudi saving", "For job families with Saudis but no non-Saudis in-house in the payroll: how much cheaper a non-Saudi employee is assumed to be than a Saudi (e.g. 20%). Between 0% and 90%. Blank = 20%. Starting value on the Inputs screen, where it can still be changed per run."),
    ("Outsourcing saving", "For job families with no outsourced workers in the payroll: how much cheaper outsourcing is assumed to be than a Saudi in-house employee (e.g. 30%). Families with no in-house staff work back from their outsourced cost the same way. Between 0% and 90%. Blank = 30%. Starting value on the Inputs screen, where it can still be changed per run."),
    ("Outsource cost discount", "Optional. Replaces EVERY family's outsourced cost, including the payroll's, with the in-house non-Saudi cost minus this share (e.g. 20%). Blank = outsourced costs come from the payroll (and the Outsourcing saving where the payroll has none)."),
    ("Default supplier insurance", "Monthly insurance per outsourced worker (SAR) for a supplier with no Insurance amount in the Suppliers sheet, when the payroll row has no amount either. Blank = 38."),
]


@dataclass
class BUConfigurationPayload:
    """Snapshot of what a BU's Excel carries. Matches the desktop BUConfiguration type."""
    # Mapping pipeline (new — were hardcoded in mappings.py before this MR)
    profession_mapping: dict[str, str] = field(default_factory=dict)  # raw → standardized
    activity_mapping: dict[str, str] = field(default_factory=dict)    # raw → standardized
    job_family_mapping: dict[str, str] = field(default_factory=dict)  # "Activity - Profession" → family

    # Per-family / per-supervisor constraints
    outsourceability_overrides: dict[str, str] = field(default_factory=dict)
    ratio_overrides: dict[str, str] = field(default_factory=dict)
    driver_overrides: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    # Job Families sheet, Max Outsourced Share: {family: 0-1} for Partially Outsourceable families.
    max_outsourced_share: dict[str, float] = field(default_factory=dict)

    # Cost assumptions (BU-level baselines)
    saudi_cost_premium: float | None = None
    # Costs a family's payroll lacks (fractions 0-0.9; None = the tool's 0.20 / 0.30).
    non_saudi_saving: float | None = None
    outsourcing_saving: float | None = None
    outsource_cost_discount: float | None = None
    default_supplier_insurance: float | None = None

    # Saudization by Job Family: the families that get their own Saudization field on the
    # Inputs screen, in display order, each with its starting minimum (0-1):
    # [{"family": "Engineer", "rate": 0.25}, ...]. None = the workbook had no
    # "Saudization by Family" sheet, so the tool shows its default three
    # (Engineer / Representative / Management).
    saudization_families: list[dict[str, Any]] | None = None

    # Supplier terms ("Suppliers" sheet), one row per supplier:
    # [{"supplier", "service_charge", "insurance", "risk", "contract_end"}]. Monthly SAR per
    # worker; risk 0-1. A blank term = each worker's own payroll row applies.
    suppliers: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "profession_mapping": dict(self.profession_mapping),
            "activity_mapping": dict(self.activity_mapping),
            "job_family_mapping": dict(self.job_family_mapping),
            "outsourceability_overrides": dict(self.outsourceability_overrides),
            "ratio_overrides": dict(self.ratio_overrides),
            "driver_overrides": {k: list(v) for k, v in self.driver_overrides.items()},
            "max_outsourced_share": dict(self.max_outsourced_share),
            "saudi_cost_premium": self.saudi_cost_premium,
            "non_saudi_saving": self.non_saudi_saving,
            "outsourcing_saving": self.outsourcing_saving,
            "outsource_cost_discount": self.outsource_cost_discount,
            "default_supplier_insurance": self.default_supplier_insurance,
            "saudization_families": (
                [dict(entry) for entry in self.saudization_families]
                if self.saudization_families is not None
                else None
            ),
            "suppliers": [dict(entry) for entry in self.suppliers],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> "BUConfigurationPayload":
        payload = payload or {}
        return cls(
            profession_mapping=dict(payload.get("profession_mapping") or {}),
            activity_mapping=dict(payload.get("activity_mapping") or {}),
            job_family_mapping=dict(payload.get("job_family_mapping") or {}),
            outsourceability_overrides=dict(payload.get("outsourceability_overrides") or {}),
            ratio_overrides=dict(payload.get("ratio_overrides") or {}),
            driver_overrides={
                k: list(v) for k, v in (payload.get("driver_overrides") or {}).items()
            },
            max_outsourced_share={
                str(family): float(share)
                for family, share in (payload.get("max_outsourced_share") or {}).items()
                if _optional_amount(share) is not None and float(share) <= 1
            },
            saudi_cost_premium=payload.get("saudi_cost_premium"),
            non_saudi_saving=_optional_saving(payload.get("non_saudi_saving")),
            outsourcing_saving=_optional_saving(payload.get("outsourcing_saving")),
            outsource_cost_discount=payload.get("outsource_cost_discount"),
            default_supplier_insurance=_optional_amount(payload.get("default_supplier_insurance")),
            saudization_families=_saudization_families_from_payload(payload.get("saudization_families")),
            **_supplier_rows_from_payload(payload),
        )

    def is_empty(self) -> bool:
        return (
            not self.profession_mapping
            and not self.activity_mapping
            and not self.job_family_mapping
            and not self.outsourceability_overrides
            and not self.ratio_overrides
            and not self.driver_overrides
            and not self.max_outsourced_share
            and self.saudi_cost_premium is None
            and self.non_saudi_saving is None
            and self.outsourcing_saving is None
            and self.outsource_cost_discount is None
            and self.default_supplier_insurance is None
            and self.saudization_families is None
            and not self.suppliers
        )

    def supplier_book(self) -> SupplierBook:
        return supplier_book_from_config(self.suppliers, self.default_supplier_insurance)


# Saudization fields shown when a configuration has no "Saudization by Family" sheet:
# the three families that had fixed inputs before the list became configurable.
DEFAULT_SAUDIZATION_FAMILIES: tuple[tuple[str, float], ...] = (
    ("Engineer", 0.25),
    ("Representative", 0.60),
    ("Management", 0.35),
)
SAUDIZATION_SHEET = "Saudization by Family"


def _supplier_rows_from_payload(payload: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Tolerant decode of the saved supplier rows (persisted by the desktop app)."""
    raw_suppliers = payload.get("suppliers") if isinstance(payload.get("suppliers"), list) else []
    return {"suppliers": supplier_book_rows(supplier_book_from_config(raw_suppliers))}


def _optional_amount(value: Any) -> float | None:
    """A saved non-negative amount, or None when blank or unreadable."""
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None
    return amount if amount >= 0 else None


def _optional_saving(value: Any) -> float | None:
    """A saved saving fraction (0 to MAX_COST_SAVING), or None when blank or out of range."""
    amount = _optional_amount(value)
    return amount if amount is not None and amount <= MAX_COST_SAVING else None


_YES_VALUES = {"yes", "y", "true", "1", "x", "✓", "show"}
_NO_VALUES = {"", "no", "n", "false", "0", "hide", "-"}


def _saudization_families_from_payload(raw: Any) -> list[dict[str, Any]] | None:
    """Tolerant decode of the JSON list (persisted by the desktop app)."""
    if raw is None or not isinstance(raw, list):
        return None
    entries: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        family = str(item.get("family") or "").strip()
        if not family:
            continue
        try:
            rate = float(item.get("rate") or 0.0)
        except (TypeError, ValueError):
            rate = 0.0
        entries.append({"family": family, "rate": max(0.0, min(1.0, rate))})
    return entries


def build_workbook(
    bu_code: str,
    bu_name: str | None,
    config: BUConfigurationPayload,
) -> bytes:
    """Return XLSX bytes — 7 sheets covering the full BU configuration surface.

    For an empty BU the mapping sheets are pre-filled with the tool's hardcoded
    defaults so consultants always have a complete reference to edit. For a
    populated BU the sheets show the saved values verbatim."""
    wb = openpyxl.Workbook()
    _build_readme_sheet(wb.active, bu_code, bu_name, config.is_empty())
    _build_profession_mapping_sheet(wb.create_sheet("Profession Mapping"), config)
    _build_activity_mapping_sheet(wb.create_sheet("Activity Mapping"), config)
    _build_job_families_sheet(wb.create_sheet("Job Families"), config)
    _build_ratios_sheet(wb.create_sheet("Ratios"), config)
    _build_drivers_sheet(wb.create_sheet("Drivers"), config)
    _build_cost_assumptions_sheet(wb.create_sheet("Cost Assumptions"), config)
    _build_saudization_sheet(wb.create_sheet(SAUDIZATION_SHEET), config)
    _build_suppliers_sheet(wb.create_sheet(SUPPLIERS_SHEET), config)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_workbook(source: bytes | io.BytesIO) -> tuple[BUConfigurationPayload, list[str]]:
    """Return (config, errors). When ``errors`` is non-empty the caller should NOT save.

    Reads every recognized sheet. Older 4-sheet workbooks (Outsourceability + Ratios +
    Drivers + optional Engine Knobs) still parse — missing new sheets fall back to
    hardcoded defaults at the engine level."""
    if isinstance(source, bytes):
        source = io.BytesIO(source)
    try:
        wb = openpyxl.load_workbook(source, data_only=True)
    except Exception as exc:
        return BUConfigurationPayload(), [f"Could not open workbook: {exc}"]

    errors: list[str] = []
    config = BUConfigurationPayload()

    # Optional new sheets (mapping pipeline) — back-compat with PR-#2 workbooks.
    if "Profession Mapping" in wb.sheetnames:
        _parse_profession_mapping(wb["Profession Mapping"], config, errors)
    if "Activity Mapping" in wb.sheetnames:
        _parse_activity_mapping(wb["Activity Mapping"], config, errors)
    if "Job Families" in wb.sheetnames:
        _parse_job_families(wb["Job Families"], config, errors)

    # Required by PR-#2 workbooks; still expected for newer ones too.
    if "Outsourceability" in wb.sheetnames:
        # Legacy standalone sheet — pre-Job-Families merge. Still honored.
        _parse_outsourceability(wb["Outsourceability"], config, errors)
    if "Ratios" in wb.sheetnames:
        _parse_ratios(wb["Ratios"], config, errors)
    if "Drivers" in wb.sheetnames:
        _parse_drivers(wb["Drivers"], config, errors)

    # Cost knobs: new "Cost Assumptions" sheet OR legacy "Engine Knobs" sheet.
    if "Cost Assumptions" in wb.sheetnames:
        _parse_cost_assumptions(wb["Cost Assumptions"], config, errors)
    elif "Engine Knobs" in wb.sheetnames:
        _parse_cost_assumptions(wb["Engine Knobs"], config, errors)

    # Optional: which families get their own Saudization field on the Inputs screen.
    # Parsed last so the Job Families sheet above is available to validate names.
    if SAUDIZATION_SHEET in wb.sheetnames:
        _parse_saudization(wb[SAUDIZATION_SHEET], config, errors)
    _parse_supplier_sheets(wb, config, errors)

    return config, errors


# ──────────────────────────────────────────────────────────────────────────
# Helpers — building each sheet


_HEADER_FILL = PatternFill(start_color="336B24", end_color="336B24", fill_type="solid")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_INSTRUCTION_FONT = Font(italic=True, color="475264")


def _style_header_row(ws, row=1):
    for cell in ws[row]:
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(vertical="center", horizontal="left")


_EXAMPLE_FONT = Font(italic=True, color="8a96a3")


def _append_example_row(ws, *values: Any):
    """Append a row formatted as an editable example (italic + muted grey).
    Used in skeleton sheets so the consultant has a format hint they can
    overwrite with their own data."""
    ws.append(list(values))
    last_row = ws.max_row
    for col_idx in range(1, len(values) + 1):
        ws.cell(row=last_row, column=col_idx).font = _EXAMPLE_FONT


def _build_readme_sheet(ws, bu_code: str, bu_name: str | None, is_empty: bool):
    ws.title = "README"
    ws["A1"] = "Business Unit"
    ws["B1"] = bu_code
    ws["A2"] = "Display name"
    ws["B2"] = bu_name or ""
    if is_empty:
        instructions = (
            f"Skeleton workbook for {bu_code}. The mapping sheets are EMPTY (with a couple of "
            f"italic example rows for guidance). Fill them in with the values for THIS BU.\n\n"
            "Workflow (matches the consultant's original approach):\n\n"
            "1) Profession Mapping. List every unique profession that appears in your "
            "payroll and map it to a standardized profession name.\n"
            "2) Activity Mapping. Same, for the location / area values in your payroll.\n"
            "3) Job Families. For each unique (standardized Activity, standardized "
            "Profession) pair, pick which canonical job family it belongs to and set "
            "the outsourceability. For a Partially Outsourceable family, Max Outsourced "
            "Share is the most of its headcount that may be outsourced (e.g. 40%).\n"
            "4) Ratios. Set the max ratio (1:N) for each supervisor family, or for any "
            "Partially Outsourceable family that should keep one per N driver workers.\n"
            "5) Drivers. List which (Activity, Profession) pairs count toward each "
            "family's ratio.\n"
            "6) Cost Assumptions. Saudi pay premium, non-Saudi saving, outsourcing saving, "
            "outsource cost discount and default supplier insurance.\n"
            "7) Saudization by Family. Set Show in tool = Yes for each job family that "
            "needs its own Saudization field on the Inputs screen, with its starting "
            "minimum (e.g. 25%).\n"
            "8) Suppliers. One row per manpower supplier, named as in the payroll's Sponser "
            "column: service charge, insurance, risk and contract end.\n\n"
            "Anything left blank falls back to the tool's defaults at engine time. The "
            "Job Families sheet includes a side reference of the canonical family names "
            "and their default outsourceability so you know which families to route your "
            "pairs into."
        )
    else:
        instructions = (
            "Current saved configuration for this BU. Edit any value to change it; clear "
            "a value to fall back to the tool's default. Save and upload to apply."
        )
    ws["A4"] = instructions
    ws["A4"].alignment = Alignment(wrap_text=True, vertical="top")
    ws["A4"].font = _INSTRUCTION_FONT
    ws.merge_cells("A4:E18")
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 40


def _build_profession_mapping_sheet(ws, config: BUConfigurationPayload):
    ws.append(["Profession (in payroll)", "Standardized Profession"])
    _style_header_row(ws)

    if config.profession_mapping:
        # Filled config: show user data merged with hardcoded defaults so the
        # consultant has full visibility.
        rows = {**PROFESSION_MAPPING, **config.profession_mapping}
        for payroll_value, standardized in sorted(rows.items()):
            ws.append([payroll_value, standardized])
    else:
        # Empty config (e.g. UAAC, FAST). Emit a skeleton: 2 example rows in italic
        # so the user has a format hint, then plenty of blank rows to fill.
        _append_example_row(ws, "(example) Junior Welder", "Welder")
        _append_example_row(ws, "(example) Senior Foreman", "Foreman")

    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 32
    ws["D1"] = (
        "Fill this with your BU's data:\n"
        "1) Extract the unique profession values from your payroll.\n"
        "2) For each, choose a STANDARDIZED profession name.\n"
        "3) Replace the (example) rows and add one row per value.\n"
        "Blank entries fall back to the tool's defaults."
    )
    ws["D1"].alignment = Alignment(wrap_text=True, vertical="top")
    ws["D1"].font = _INSTRUCTION_FONT
    ws.merge_cells("D1:E8")
    ws.column_dimensions["D"].width = 48
    ws.column_dimensions["E"].width = 20


def _build_activity_mapping_sheet(ws, config: BUConfigurationPayload):
    ws.append(["Activity (in payroll)", "Standardized Activity"])
    _style_header_row(ws)

    if config.activity_mapping:
        rows = {**ACTIVITY_MAPPING, **config.activity_mapping}
        for payroll_value, standardized in sorted(rows.items()):
            ws.append([payroll_value, standardized])
    else:
        _append_example_row(ws, "(example) Production Plant", "Factory")
        _append_example_row(ws, "(example) Warehouse North", "Installation")

    ws.column_dimensions["A"].width = 44
    ws.column_dimensions["B"].width = 28
    ws["D1"] = (
        "Fill this with your BU's data:\n"
        "1) Extract the unique location / area values from your payroll.\n"
        "2) For each, choose a STANDARDIZED activity name.\n"
        "3) Replace the (example) rows and add one row per value.\n"
        "Blank entries fall back to the tool's defaults."
    )
    ws["D1"].alignment = Alignment(wrap_text=True, vertical="top")
    ws["D1"].font = _INSTRUCTION_FONT
    ws.merge_cells("D1:E8")
    ws.column_dimensions["D"].width = 48
    ws.column_dimensions["E"].width = 20


def _build_job_families_sheet(ws, config: BUConfigurationPayload):
    """Combined mapping + outsourceability sheet.

    Columns: Activity (standardized) | Profession (standardized) | Job Family |
             Outsourceability (one of the 3 valid strings) | Max Outsourced Share
             (Partially Outsourceable families only; blank = no share limit).
    """
    ws.append(["Activity", "Profession", "Job Family", "Outsourceability", "Max Outsourced Share"])
    _style_header_row(ws)

    # Emit data rows when there's anything to preserve: a job_family_mapping OR
    # outsourceability_overrides. Otherwise it's a skeleton (empty BU).
    has_data = bool(config.job_family_mapping or config.outsourceability_overrides)

    if has_data:
        rows = {**JOB_FAMILY_MAPPING, **config.job_family_mapping}
        for key, family in sorted(rows.items()):
            parts = re.split(r"\s*-\s*", key, maxsplit=1)
            if len(parts) == 2:
                activity, profession = parts[0].strip(), parts[1].strip()
            else:
                activity, profession = key.strip(), ""
            outsourceability = (
                config.outsourceability_overrides.get(family)
                or OUTSOURCEABILITY_RULES.get(family, "")
            )
            share = config.max_outsourced_share.get(family)
            ws.append([activity, profession, family, outsourceability, "" if share is None else share])
            if share is not None:
                ws.cell(row=ws.max_row, column=5).number_format = "0%"
    else:
        # Skeleton: a couple of example rows showing the format.
        _append_example_row(
            ws,
            "(example) Factory", "(example) Welder", "Skilled Labor", "Fully Outsourceable",
        )
        _append_example_row(
            ws,
            "(example) Head Office", "(example) Accountant", "Administration", "Not Outsourceable",
        )

    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 26
    ws.column_dimensions["D"].width = 26
    ws.column_dimensions["E"].width = 22

    # Right-side reference: canonical Job Family names + default outsourceability.
    # Consultants need this so they know which families to route their pairs into.
    ws["F1"] = "Canonical Job Families (reference)"
    ws["F1"].font = Font(bold=True, color="475264")
    ws["G1"] = "Default Outsourceability"
    ws["G1"].font = Font(bold=True, color="475264")
    for i, family_name in enumerate(sorted(OUTSOURCEABILITY_RULES.keys()), start=2):
        ws.cell(row=i, column=6, value=family_name).font = _INSTRUCTION_FONT
        ws.cell(row=i, column=7, value=OUTSOURCEABILITY_RULES[family_name]).font = _INSTRUCTION_FONT
    ws.column_dimensions["F"].width = 28
    ws.column_dimensions["G"].width = 26

    # Below the family reference: valid outsourceability values.
    valid_start = len(OUTSOURCEABILITY_RULES) + 3
    ws.cell(row=valid_start, column=6, value="Valid outsourceability values:").font = Font(
        bold=True, color="475264"
    )
    for i, value in enumerate(sorted(VALID_OUTSOURCEABILITY), start=valid_start + 1):
        ws.cell(row=i, column=6, value=value).font = _INSTRUCTION_FONT


def _build_ratios_sheet(ws, config: BUConfigurationPayload):
    ws.append(["Job Family", "Value (e.g. 1:10)"])
    _style_header_row(ws)

    if config.ratio_overrides:
        # Filled config: every built-in supervisor family plus any other family the BU gave a
        # ratio, with the saved value (blank → the tool's default at engine time).
        for family in sorted(set(MAXIMUM_RATIO_RULES) | set(config.ratio_overrides)):
            saved = config.ratio_overrides.get(family)
            ws.append([family, saved if saved else ""])
    else:
        # Empty config (e.g. UAAC, FAST). Skeleton with 2 example rows — matches
        # the Profession Mapping / Activity Mapping sheets so the consultant always
        # sees the same skeleton pattern across mapping sheets.
        _append_example_row(ws, "(example) Quarries Foreman", "1:15")
        _append_example_row(ws, "(example) Factory Supervisor", "1:20")

    # Text cells, so a ratio typed as 1:30 stays 1:30 instead of becoming a time in Excel.
    for row_number in range(2, ws.max_row + 101):
        ws.cell(row=row_number, column=2).number_format = "@"

    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 22
    ws["D1"] = (
        "Fill this with your BU's data:\n"
        "1) For each supervisor family in your BU, set the max supervisor:worker "
        "ratio in the format 1:N (e.g. 1:10 = one supervisor for every 10 workers).\n"
        "2) Any other Partially Outsourceable job family can have a ratio too: 1:N keeps "
        "one of that family for every N workers its Drivers rows count. Give it Drivers rows.\n"
        "3) Replace the (example) rows and add one row per family.\n"
        "Blank entries fall back to the tool's defaults."
    )
    ws["D1"].alignment = Alignment(wrap_text=True, vertical="top")
    ws["D1"].font = _INSTRUCTION_FONT
    ws.merge_cells("D1:E8")
    ws.column_dimensions["D"].width = 48
    ws.column_dimensions["E"].width = 20


def _build_drivers_sheet(ws, config: BUConfigurationPayload):
    ws.append(["Job Family", "Activity", "Profession"])
    _style_header_row(ws)

    if config.driver_overrides:
        for family in sorted(config.driver_overrides.keys()):
            for entry in config.driver_overrides[family]:
                ws.append([
                    family,
                    entry.get("activity", ""),
                    entry.get("profession", ""),
                ])
    else:
        # Empty config: skeleton with 2 example rows showing how driver entries
        # tie a supervisor family to an (Activity, Profession) pair.
        _append_example_row(ws, "(example) Quarries Foreman", "Quarries", "Welder")
        _append_example_row(ws, "(example) Factory Supervisor", "Factory", "Operator")

    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 22
    ws.column_dimensions["C"].width = 22
    ws["E1"] = (
        "Fill this with your BU's data:\n"
        "1) For each family with a ratio (supervisors, or any Partially Outsourceable family), "
        "list which (Activity, Profession) pairs from your payroll count toward its ratio.\n"
        "2) Add one row per pair; the same family can repeat across multiple rows.\n"
        "3) Replace the (example) rows with your own.\n"
        "Blank entries fall back to the tool's defaults."
    )
    ws["E1"].alignment = Alignment(wrap_text=True, vertical="top")
    ws["E1"].font = _INSTRUCTION_FONT
    ws.merge_cells("E1:F8")
    ws.column_dimensions["E"].width = 48
    ws.column_dimensions["F"].width = 20


def _build_cost_assumptions_sheet(ws, config: BUConfigurationPayload):
    ws.append(["Knob", "Value", "Notes"])
    _style_header_row(ws)
    value_lookup = {
        "Saudi pay premium": config.saudi_cost_premium,
        "Non-Saudi saving": config.non_saudi_saving,
        "Outsourcing saving": config.outsourcing_saving,
        "Outsource cost discount": config.outsource_cost_discount,
        "Default supplier insurance": config.default_supplier_insurance,
    }
    for key, note in COST_ASSUMPTIONS:
        v = value_lookup[key]
        ws.append([key, "" if v is None else v, note])
    for row in ws.iter_rows(min_row=2):
        row[2].font = _INSTRUCTION_FONT
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 100


def _normalize_family_name(value: str) -> str:
    return " ".join(str(value).split()).lower()


def _known_job_families(config: BUConfigurationPayload) -> list[str]:
    """Canonical families plus any family this BU's Job Families sheet routes payroll to."""
    names = {str(name).strip() for name in OUTSOURCEABILITY_RULES}
    names |= {str(name).strip() for name in config.job_family_mapping.values() if str(name).strip()}
    names |= {str(name).strip() for name in config.outsourceability_overrides if str(name).strip()}
    return sorted(names, key=str.lower)


def _build_saudization_sheet(ws, config: BUConfigurationPayload):
    """Job Family | Show in tool | Minimum Saudization.

    Shown families come first (their order is the order on the Inputs screen); every other
    known family follows with Show = No so CPC can switch any of them on without typing
    names. A configuration without this list shows the tool's default three as Yes."""
    ws.append(["Job Family", "Show in tool", "Minimum Saudization"])
    _style_header_row(ws)

    shown = (
        config.saudization_families
        if config.saudization_families is not None
        else [{"family": family, "rate": rate} for family, rate in DEFAULT_SAUDIZATION_FAMILIES]
    )
    shown_keys: set[str] = set()
    for entry in shown:
        ws.append([entry["family"], "Yes", float(entry.get("rate") or 0.0)])
        shown_keys.add(_normalize_family_name(entry["family"]))
    for family in _known_job_families(config):
        if _normalize_family_name(family) not in shown_keys:
            ws.append([family, "No", None])

    # Room for families the user adds at the bottom: same dropdown + percent format.
    last_row = ws.max_row + 50
    for (cell,) in ws.iter_rows(min_row=2, max_row=last_row, min_col=3, max_col=3):
        cell.number_format = "0%"
    show_dropdown = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True)
    show_dropdown.error = "Choose Yes or No."
    show_dropdown.errorTitle = "Show in tool"
    ws.add_data_validation(show_dropdown)
    show_dropdown.add(f"B2:B{last_row}")
    ws.freeze_panes = "A2"

    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 16
    ws.column_dimensions["C"].width = 22
    ws["E1"] = (
        "Saudization by Job Family: choose which families get their own field on the "
        "tool's Inputs screen.\n\n"
        "1) Show in tool = Yes adds a field for that family (No = no field, no family rule).\n"
        "2) Minimum Saudization = the starting value of that field, e.g. 25% means at least "
        "a quarter of the family's in-house staff must be Saudi. Users can still change it "
        "in the tool for each scenario.\n"
        "3) Blank or 0% = the field is shown but starts with no minimum.\n"
        "4) Families shown here appear in this order on the Inputs screen.\n"
        "5) Every family, shown or not, still counts toward the overall Saudization rate.\n\n"
        "To add a family that is not listed, type its name in a new row. It must match a "
        "job family from the Job Families sheet."
    )
    ws["E1"].alignment = Alignment(wrap_text=True, vertical="top")
    ws["E1"].font = _INSTRUCTION_FONT
    ws.merge_cells("E1:F18")
    ws.column_dimensions["E"].width = 60
    ws.column_dimensions["F"].width = 20


# ──────────────────────────────────────────────────────────────────────────
# Helpers — parsing each sheet


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


_EXCEL_EPOCH = _dt.datetime(1899, 12, 30)


def _ratio_text(value: Any) -> tuple[str, str]:
    """A Ratios cell as '1:N' text, and how it showed in the file (for an error message).

    Excel turns 1:30 typed into a General cell into a time (1 hour 30 minutes), so the cell
    holds a time, not text. Every ratio starts with 1, so a time of 1 hour and N minutes reads
    back as 1:N (Excel may carry a large N into the hours: 1:100 shows as 2:40, still 1:100).
    A bare whole number N is taken as 1:N. Anything else is returned as it shows,
    for the format check to report."""
    if value is None or isinstance(value, bool):
        return ("" if value is None else str(value)), ""
    if isinstance(value, str):
        return value.strip(), value.strip()
    minutes: float | None = None
    if isinstance(value, _dt.datetime):
        minutes = (value - _EXCEL_EPOCH).total_seconds() / 60
    elif isinstance(value, _dt.time):
        minutes = value.hour * 60 + value.minute + value.second / 60
    elif isinstance(value, _dt.timedelta):
        minutes = value.total_seconds() / 60
    elif isinstance(value, (int, float)):
        number = float(value)
        if number >= 1 and number.is_integer():
            return f"1:{int(number)}", f"{int(number)}"
        if 0 < number < 1:
            minutes = number * 24 * 60  # an Excel time kept as a fraction of a day
        else:
            return f"{number:g}", f"{number:g}"
    if minutes is None:
        shown = str(value).strip()
        return shown, shown
    whole = round(minutes)
    shown = f"{whole // 60}:{whole % 60:02d}"
    # 1 hour = the leading 1; the rest = N (Excel may carry 1:100 over to 2:40).
    if abs(minutes - whole) < 1e-6 and whole > 60:
        return f"1:{whole - 60}", shown
    return shown, shown


def _is_example_value(value: str) -> bool:
    """Skeleton sheets include italic placeholder rows that start with '(example)'.
    The parser must ignore them so the consultant's empty BU doesn't end up with
    fake mapping data after a re-upload."""
    return value.startswith("(example)")


def _parse_profession_mapping(ws, config: BUConfigurationPayload, errors: list[str]):
    """Activity/profession mapping rows are user-defined free text per BU — we don't
    enforce the standardized value matches any canonical list. We just collect every
    row that has both a raw and a standardized value."""
    for row in ws.iter_rows(min_row=2, values_only=True):
        raw = _cell_text(row[0] if len(row) > 0 else "")
        standardized = _cell_text(row[1] if len(row) > 1 else "")
        if not raw or not standardized or _is_example_value(raw):
            continue
        config.profession_mapping[raw] = standardized


def _parse_activity_mapping(ws, config: BUConfigurationPayload, errors: list[str]):
    for row in ws.iter_rows(min_row=2, values_only=True):
        raw = _cell_text(row[0] if len(row) > 0 else "")
        standardized = _cell_text(row[1] if len(row) > 1 else "")
        if not raw or not standardized or _is_example_value(raw):
            continue
        config.activity_mapping[raw] = standardized


def _parse_job_families(ws, config: BUConfigurationPayload, errors: list[str]):
    """Job Families sheet: Activity | Profession | Job Family | Outsourceability.
    Populates BOTH ``job_family_mapping`` (pair → family) and ``outsourceability_overrides``
    (family → outsourceability) from the same rows."""
    family_outsourceability: dict[str, str] = {}
    family_share: dict[str, float] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        activity = _cell_text(row[0] if len(row) > 0 else "")
        profession = _cell_text(row[1] if len(row) > 1 else "")
        family = _cell_text(row[2] if len(row) > 2 else "")
        outsourceability = _cell_text(row[3] if len(row) > 3 else "")
        share_raw = row[4] if len(row) > 4 else None
        if not family:
            continue
        if _is_example_value(activity) or _is_example_value(profession):
            continue
        if share_raw is not None and str(share_raw).strip():
            share, problem = _parse_saudization_rate(share_raw)
            if problem:
                errors.append(
                    f"Job Families: family '{family}' max outsourced share "
                    + problem.replace("minimum ", "")
                )
            elif family in family_share and abs(family_share[family] - share) > 1e-9:
                errors.append(
                    f"Job Families: family '{family}' has conflicting max outsourced shares "
                    f"({family_share[family]:.0%} vs {share:.0%}). Use a single value per family."
                )
            else:
                family_share[family] = share
        if activity or profession:
            pair_key = f"{activity} - {profession}".strip(" -")
            if pair_key:
                config.job_family_mapping[pair_key] = family
        if outsourceability:
            if outsourceability not in VALID_OUTSOURCEABILITY:
                errors.append(
                    f"Job Families: family '{family}' outsourceability must be one of "
                    f"{sorted(VALID_OUTSOURCEABILITY)}, got '{outsourceability}'"
                )
                continue
            existing = family_outsourceability.get(family)
            if existing and existing != outsourceability:
                errors.append(
                    f"Job Families: family '{family}' has conflicting outsourceability values "
                    f"('{existing}' vs '{outsourceability}'). Use a single value per family."
                )
                continue
            family_outsourceability[family] = outsourceability
    config.outsourceability_overrides.update(family_outsourceability)
    for family, share in family_share.items():
        effective = family_outsourceability.get(family) or OUTSOURCEABILITY_RULES.get(family, "Partially Outsourceable")
        if effective != "Partially Outsourceable":
            errors.append(
                f"Job Families: family '{family}' has a max outsourced share but is {effective}; "
                "the share applies only to Partially Outsourceable families."
            )
            continue
        config.max_outsourced_share[family] = share


def _parse_outsourceability(ws, config: BUConfigurationPayload, errors: list[str]):
    """Legacy standalone Outsourceability sheet (PR-#2 era). Still honored when present;
    its rows merge into the same outsourceability_overrides dict."""
    for row in ws.iter_rows(min_row=2, values_only=True):
        family = _cell_text(row[0] if len(row) > 0 else "")
        value = _cell_text(row[1] if len(row) > 1 else "")
        if not family or not value:
            continue
        if family not in OUTSOURCEABILITY_RULES:
            errors.append(f"Outsourceability: unknown job family '{family}' (typo?)")
            continue
        if value not in VALID_OUTSOURCEABILITY:
            errors.append(
                f"Outsourceability: '{family}' value must be one of {sorted(VALID_OUTSOURCEABILITY)}, got '{value}'"
            )
            continue
        config.outsourceability_overrides[family] = value


def _known_job_families(config: BUConfigurationPayload) -> set[str]:
    """Job families a Ratios or Drivers row may name: the tool's own, and every family this
    configuration's Job Families sheet (or outsourceability rows) uses."""
    return (
        set(MAXIMUM_RATIO_RULES)
        | set(OUTSOURCEABILITY_RULES)
        | set(config.job_family_mapping.values())
        | set(config.outsourceability_overrides)
    )


def _parse_ratios(ws, config: BUConfigurationPayload, errors: list[str]):
    known = _known_job_families(config)
    for row in ws.iter_rows(min_row=2, values_only=True):
        family = _cell_text(row[0] if len(row) > 0 else "")
        value, shown = _ratio_text(row[1] if len(row) > 1 else None)
        if not family or not value or _is_example_value(family):
            continue
        if family not in known:
            errors.append(f"Ratios: unknown job family '{family}' (typo? It must match the Job Families sheet)")
            continue
        if not RATIO_PATTERN.match(value):
            errors.append(
                f"Ratios: '{family}' value must be of the form 1:N, for example 1:30 (got '{shown}'). "
                "If Excel changed it into a time, format the Value column as Text and type it again."
            )
            continue
        config.ratio_overrides[family] = value.replace(" ", "")


def _parse_drivers(ws, config: BUConfigurationPayload, errors: list[str]):
    known = _known_job_families(config)
    for row in ws.iter_rows(min_row=2, values_only=True):
        family = _cell_text(row[0] if len(row) > 0 else "")
        activity = _cell_text(row[1] if len(row) > 1 else "")
        profession = _cell_text(row[2] if len(row) > 2 else "")
        if not family or _is_example_value(family):
            continue
        if family not in known:
            errors.append(f"Drivers: unknown job family '{family}' (typo? It must match the Job Families sheet)")
            continue
        if not activity and not profession:
            continue
        config.driver_overrides.setdefault(family, []).append({
            "activity": activity,
            "profession": profession,
        })


_PERCENT_KNOBS = frozenset({"non-saudi saving", "outsourcing saving", "outsource cost discount"})


def _parse_cost_assumptions(ws, config: BUConfigurationPayload, errors: list[str]):
    """Parses both the new 'Cost Assumptions' sheet and the legacy 'Engine Knobs' sheet.
    Accepts both 'Saudi pay premium' and the legacy 'Saudi cost premium' label."""
    for row in ws.iter_rows(min_row=2, values_only=True):
        key = _cell_text(row[0] if len(row) > 0 else "")
        value_raw = row[1] if len(row) > 1 else None
        if not key:
            continue
        if isinstance(value_raw, str) and not value_raw.strip():
            value_raw = None
        if value_raw is None:
            continue
        key_normalized = key.lower().strip()
        if key_normalized in _PERCENT_KNOBS:
            # Shares of a cost: 30%, 0.3 and 30 all mean 30%, as in the other sheets.
            value, problem = _parse_saudization_rate(value_raw)
            if problem:
                errors.append(f"Cost Assumptions: '{key}' must be a percentage like 30% (got '{value_raw}')")
                continue
        else:
            try:
                value = float(value_raw)
            except (TypeError, ValueError):
                errors.append(f"Cost Assumptions: '{key}' value must be a number (got '{value_raw}')")
                continue
        if key_normalized in ("saudi pay premium", "saudi cost premium"):
            if value < 1.0 or value > 3.0:
                errors.append(
                    f"Cost Assumptions: 'Saudi pay premium' must be between 1.0 and 3.0 (got {value})"
                )
                continue
            config.saudi_cost_premium = value
        elif key_normalized in ("non-saudi saving", "outsourcing saving"):
            if value < 0.0 or value > MAX_COST_SAVING:
                errors.append(
                    f"Cost Assumptions: '{key}' must be between 0% and {MAX_COST_SAVING:.0%} (got {value:.0%})"
                )
                continue
            if key_normalized == "non-saudi saving":
                config.non_saudi_saving = value
            else:
                config.outsourcing_saving = value
        elif key_normalized == "outsource cost discount":
            if value < 0.0 or value > 1.0:
                errors.append(
                    f"Cost Assumptions: 'Outsource cost discount' must be between 0 and 1 (got {value})"
                )
                continue
            config.outsource_cost_discount = value
        elif key_normalized == "default supplier insurance":
            if value < 0.0:
                errors.append(
                    f"Cost Assumptions: 'Default supplier insurance' can't be negative (got {value})"
                )
                continue
            config.default_supplier_insurance = value
        else:
            errors.append(f"Cost Assumptions: unknown knob '{key}' (typo?)")


def _parse_saudization_rate(value: Any) -> tuple[float, str | None]:
    """Accepts 25%, 0.25 or 25 (all mean 25%). Blank = 0. Returns (rate 0-1, problem)."""
    if value is None:
        return 0.0, None
    percent_given = False
    if isinstance(value, bool):
        return 0.0, f"minimum must be a percentage like 25% (got '{value}')"
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if not text:
            return 0.0, None
        percent_given = text.endswith("%")
        try:
            number = float(text.rstrip("%").strip())
        except ValueError:
            return 0.0, f"minimum must be a percentage like 25% (got '{value}')"
        if percent_given:
            number /= 100
    if not percent_given and number > 1:
        number /= 100  # typed 25 in a cell without percent format
    if number < 0 or number > 1:
        return 0.0, f"minimum must be between 0% and 100% (got '{value}')"
    return number, None


def _parse_saudization(ws, config: BUConfigurationPayload, errors: list[str]):
    """Saudization by Family: rows with Show in tool = Yes become fields on the Inputs
    screen, in sheet order. Rows set to No are ignored (no field, no family rule)."""
    known = {_normalize_family_name(name): name for name in _known_job_families(config)}
    entries: list[dict[str, Any]] = []
    seen: dict[str, float] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        family = _cell_text(row[0] if len(row) > 0 else "")
        if not family or _is_example_value(family):
            continue
        show_raw = row[1] if len(row) > 1 else None
        if isinstance(show_raw, bool):
            show = show_raw
        else:
            show_text = _cell_text(show_raw).lower()
            if show_text in _YES_VALUES:
                show = True
            elif show_text in _NO_VALUES:
                show = False
            else:
                errors.append(
                    f"Saudization by Family: 'Show in tool' for '{family}' must be Yes or No "
                    f"(got '{show_raw}')"
                )
                continue
        if not show:
            continue
        canonical = known.get(_normalize_family_name(family))
        if canonical is None:
            errors.append(
                f"Saudization by Family: unknown job family '{family}' (typo?). Use a name "
                "from the Job Families sheet."
            )
            continue
        rate, problem = _parse_saudization_rate(row[2] if len(row) > 2 else None)
        if problem:
            errors.append(f"Saudization by Family: '{family}' {problem}")
            continue
        key = _normalize_family_name(canonical)
        if key in seen:
            if abs(seen[key] - rate) > 1e-9:
                errors.append(
                    f"Saudization by Family: '{canonical}' is listed twice with different "
                    "minimums. Keep one row per family."
                )
            continue
        seen[key] = rate
        entries.append({"family": canonical, "rate": rate})
    config.saudization_families = entries


# ──────────────────────────────────────────────────────────────────────────
# Suppliers sheet


def _sheet_note(ws, text: str, merge: str = "H1:I18"):
    anchor = merge.split(":")[0]
    ws[anchor] = text
    ws[anchor].alignment = Alignment(wrap_text=True, vertical="top")
    ws[anchor].font = _INSTRUCTION_FONT
    ws.merge_cells(merge)
    ws.column_dimensions[anchor[0]].width = 60


def _build_suppliers_sheet(ws, config: BUConfigurationPayload):
    """Supplier | Service Charge | Insurance | Risk | Contract End (monthly SAR per worker)."""
    ws.append(list(SUPPLIER_SHEET_COLUMNS))
    _style_header_row(ws)
    if config.suppliers:
        for entry in config.suppliers:
            ws.append([
                entry.get("supplier"),
                entry.get("service_charge"),
                entry.get("insurance"),
                entry.get("risk"),
                entry.get("contract_end"),
            ])
    else:
        _append_example_row(ws, "(example) Supplier A", 650, 38, 0.2, "2027-06-30")
        _append_example_row(ws, "(example) Supplier B", None, 50, None, None)
    for (cell,) in ws.iter_rows(min_row=2, max_row=ws.max_row + 50, min_col=4, max_col=4):
        cell.number_format = "0%"
    ws.freeze_panes = "A2"
    for column, width in zip("ABCDE", (28, 18, 14, 10, 16)):
        ws.column_dimensions[column].width = width
    _sheet_note(
        ws,
        "Suppliers: one row per manpower supplier, named as in the payroll's Sponser column "
        "(upper and lower case don't matter).\n\n"
        "Service Charge and Insurance: monthly SAR per worker. A filled cell replaces the amount "
        "on every payroll row of that supplier, so a rate change is one cell. A blank cell keeps "
        "the payroll rows' own amounts.\n\n"
        "Insurance: when neither this sheet nor the payroll row gives an amount (for example the "
        "payroll shows an insurance class such as C), the Default supplier insurance in Cost "
        f"Assumptions applies ({DEFAULT_SUPPLIER_INSURANCE:g} SAR unless changed there).\n\n"
        "Risk (optional, e.g. 20%): replaces the overall risk factor for that supplier's workers. "
        "Each job family uses the average over its outsourced workers.\n\n"
        "Contract End (optional): shown on the Data Upload screen.\n\n"
        "Leave the sheet empty to use the payroll rows for every supplier.",
    )


def _sheet_frame(ws) -> pd.DataFrame | None:
    rows = [list(row) for row in ws.iter_rows(values_only=True)]
    if not rows:
        return None
    header = [str(cell).strip() if cell is not None else "" for cell in rows[0]]
    keep = [index for index, name in enumerate(header) if name]
    if not keep:
        return None
    body = [[row[index] if index < len(row) else None for index in keep] for row in rows[1:]]
    return pd.DataFrame(body, columns=[header[index] for index in keep])


def _parse_supplier_sheets(wb, config: BUConfigurationPayload, errors: list[str]):
    suppliers_name = next((name for name in wb.sheetnames if name.strip().lower() == SUPPLIERS_SHEET.lower()), None)
    if suppliers_name is None:
        return
    book = supplier_book_from_frames(_sheet_frame(wb[suppliers_name]))
    for warning in book.warnings:
        errors.append(warning.replace("; ignored.", ".").replace("; the first row is used.", "."))
    config.suppliers = supplier_book_rows(book)

