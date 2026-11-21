"""Supplier and insurer terms from the BU configuration's Suppliers and Insurers sheets.

The client's idea (meeting notes, backlog item N): instead of editing every worker row,
list each manpower supplier once with its terms, and each insurance company once with its
rate. They live in the BU configuration (they change rarely, like the rest of it), not in
the monthly payroll export. The payroll's Subcontractor sheet links a worker to them through
its supplier column
(``Sponser`` in CPC's ERP; ``Sponsor`` / ``Supplier`` / ``Agency`` also work) and an
optional ``Insurance Company`` column.

* **Suppliers** sheet: Supplier | Service Charge | Insurance | Risk | Contract End
  (monthly SAR per worker; Risk as 20% / 0.2 / 20).
* **Insurers** sheet: Insurance Company | Insurance (monthly SAR per worker).

A filled cell wins over the worker's own row, so changing a supplier's charge is one cell.
Precedence per outsourced worker:

* service charge: Suppliers sheet -> the row's service fee column -> 0;
* insurance: Insurers sheet (by the row's insurance company) -> Suppliers sheet -> the
  row's insurance column -> the supplier default (38 / 46 / 50 SAR).

Without these sheets nothing changes. Problems in a sheet (unreadable numbers, duplicate
rows with different terms) are reported when the configuration is imported, and the import
is refused until they are fixed.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from manpower_app.costs import get_insurance_cost
from manpower_app.payroll_schema import INSURANCE_COLUMN, SERVICE_MARGIN_COLUMN
from manpower_app.utils import find_column, get_numeric_from_row, is_blank, normalize_lookup_text, safe_numeric

SUPPLIERS_SHEET = "Suppliers"
INSURERS_SHEET = "Insurers"
SUPPLIER_COLUMN_CANDIDATES = ("Sponser", "Sponsor", "Supplier", "Agency", "Manpower Supplier")
INSURER_COLUMN_CANDIDATES = ("Insurance Company", "Insurer", "Insurance Provider")
SUPPLIER_SHEET_COLUMNS = ("Supplier", "Service Charge", "Insurance", "Risk", "Contract End")
INSURER_SHEET_COLUMNS = ("Insurance Company", "Insurance")

_NAME = ("Supplier", "Sponsor", "Sponser", "Agency", "Name")
_CHARGE = ("Service Charge", "Service Margin", "Service Fee", "Service Charge (SAR / head / month)")
_INSURANCE = ("Insurance", "Insurance (SAR / head / month)", "Insurance Cost", "Insurance Rate", "Rate")
_RISK = ("Risk", "Risk %", "Risk Factor")
_CONTRACT_END = ("Contract End", "Contract End Date", "Contract Expiry")
_INSURER_NAME = ("Insurance Company", "Insurer", "Insurance Provider", "Name")


@dataclass
class SupplierTerms:
    name: str
    service_charge: float | None = None
    insurance: float | None = None
    risk: float | None = None
    contract_end: str | None = None


@dataclass
class SupplierBook:
    suppliers: dict[str, SupplierTerms] = field(default_factory=dict)  # by normalized name
    insurers: dict[str, tuple[str, float]] = field(default_factory=dict)  # key -> (name, rate)
    warnings: list[str] = field(default_factory=list)
    has_suppliers_sheet: bool = False
    has_insurers_sheet: bool = False


def name_key(value: Any) -> str:
    return "" if is_blank(value) else normalize_lookup_text(value)


def _number(value: Any) -> float | None:
    if is_blank(value):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


def _share(value: Any) -> float | None:
    """20%, 0.2 and 20 all mean 20%."""
    if is_blank(value):
        return None
    text = str(value).strip()
    percent = text.endswith("%")
    number = _number(text.rstrip("%")) if isinstance(value, str) else _number(value)
    if number is None:
        return None
    if percent or number > 1:
        number /= 100
    return number if 0 <= number <= 1 else None


def _date_text(value: Any) -> str | None:
    if is_blank(value):
        return None
    if isinstance(value, (dt.datetime, dt.date, pd.Timestamp)):
        return value.strftime("%Y-%m-%d")
    return str(value).strip()


def _find_sheet(sheet_names: list[str], wanted: str) -> str | None:
    return next((name for name in sheet_names if name.strip().lower() == wanted.lower()), None)


def supplier_book_from_frames(suppliers: pd.DataFrame | None, insurers: pd.DataFrame | None) -> SupplierBook:
    """Read the Suppliers / Insurers sheets of a BU configuration workbook (as DataFrames)."""
    book = SupplierBook()
    if suppliers is not None:
        _parse_suppliers(suppliers.copy(), book)
    if insurers is not None:
        _parse_insurers(insurers.copy(), book)
    book.has_suppliers_sheet = bool(book.suppliers)
    book.has_insurers_sheet = bool(book.insurers)
    return book


def supplier_book_from_config(
    suppliers: list[dict[str, Any]] | None, insurers: list[dict[str, Any]] | None
) -> SupplierBook:
    """The supplier book a BU configuration describes (its saved Suppliers / Insurers rows)."""
    book = SupplierBook()
    for entry in suppliers or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("supplier") or "").strip()
        if not name:
            continue
        terms = SupplierTerms(
            name=name,
            service_charge=_number(entry.get("service_charge")),
            insurance=_number(entry.get("insurance")),
            risk=_share(entry.get("risk")) if entry.get("risk") is not None else None,
            contract_end=_date_text(entry.get("contract_end")),
        )
        book.suppliers.setdefault(name_key(name), terms)
    for entry in insurers or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("insurer") or "").strip()
        rate = _number(entry.get("insurance"))
        if name and rate is not None and rate >= 0:
            book.insurers.setdefault(name_key(name), (name, rate))
    book.has_suppliers_sheet = bool(book.suppliers)
    book.has_insurers_sheet = bool(book.insurers)
    return book


def supplier_book_rows(book: SupplierBook) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(suppliers, insurers) as the plain rows a BU configuration stores."""
    suppliers = [
        {
            "supplier": terms.name,
            "service_charge": terms.service_charge,
            "insurance": terms.insurance,
            "risk": terms.risk,
            "contract_end": terms.contract_end,
        }
        for terms in book.suppliers.values()
    ]
    insurers = [{"insurer": name, "insurance": rate} for name, rate in book.insurers.values()]
    return suppliers, insurers


def _parse_suppliers(df: pd.DataFrame, book: SupplierBook) -> None:
    df.columns = [str(column).strip() for column in df.columns]
    name_column = find_column(df.columns, _NAME)
    if name_column is None:
        book.warnings.append("Suppliers sheet: no Supplier column, so the sheet was ignored.")
        return
    columns = {
        "service_charge": find_column(df.columns, _CHARGE),
        "insurance": find_column(df.columns, _INSURANCE),
        "risk": find_column(df.columns, _RISK),
        "contract_end": find_column(df.columns, _CONTRACT_END),
    }
    for _, row in df.iterrows():
        name = "" if is_blank(row.get(name_column)) else str(row.get(name_column)).strip()
        if not name or name.startswith("(example)"):
            continue
        terms = SupplierTerms(name=name)
        for attribute in ("service_charge", "insurance"):
            column = columns[attribute]
            if column is None or is_blank(row.get(column)):
                continue
            amount = _number(row.get(column))
            if amount is None or amount < 0:
                book.warnings.append(f"Suppliers sheet: '{name}' {column} isn't a valid amount ('{row.get(column)}'); ignored.")
                continue
            setattr(terms, attribute, amount)
        if columns["risk"] is not None and not is_blank(row.get(columns["risk"])):
            risk = _share(row.get(columns["risk"]))
            if risk is None:
                book.warnings.append(f"Suppliers sheet: '{name}' risk must be between 0% and 100% ('{row.get(columns['risk'])}'); ignored.")
            else:
                terms.risk = risk
        if columns["contract_end"] is not None:
            terms.contract_end = _date_text(row.get(columns["contract_end"]))
        key = name_key(name)
        existing = book.suppliers.get(key)
        if existing is not None and (existing.service_charge, existing.insurance, existing.risk) != (
            terms.service_charge, terms.insurance, terms.risk,
        ):
            book.warnings.append(f"Suppliers sheet: '{name}' is listed twice with different terms; the first row is used.")
            continue
        book.suppliers.setdefault(key, terms)


def _parse_insurers(df: pd.DataFrame, book: SupplierBook) -> None:
    df.columns = [str(column).strip() for column in df.columns]
    name_column = find_column(df.columns, _INSURER_NAME)
    rate_column = find_column(df.columns, _INSURANCE)
    if name_column is None or rate_column is None:
        book.warnings.append("Insurers sheet: needs Insurance Company and Insurance columns, so it was ignored.")
        return
    for _, row in df.iterrows():
        name = "" if is_blank(row.get(name_column)) else str(row.get(name_column)).strip()
        if not name or name.startswith("(example)") or is_blank(row.get(rate_column)):
            continue
        rate = _number(row.get(rate_column))
        if rate is None or rate < 0:
            book.warnings.append(f"Insurers sheet: '{name}' rate isn't a valid amount ('{row.get(rate_column)}'); ignored.")
            continue
        book.insurers.setdefault(name_key(name), (name, rate))


def apply_supplier_terms(sub_df: pd.DataFrame, book: SupplierBook, service_fee_column: str | None) -> pd.DataFrame:
    """Adds per-worker Supplier, Insurer, Service_Charge_Per_Employee, Insurance_Per_Employee
    and their sources. Without supplier / insurer sheets this equals the row-based values."""
    supplier_column = find_column(sub_df.columns, SUPPLIER_COLUMN_CANDIDATES)
    insurer_column = find_column(sub_df.columns, INSURER_COLUMN_CANDIDATES)

    def per_row(row) -> pd.Series:
        supplier_name = "" if supplier_column is None or is_blank(row.get(supplier_column)) else str(row.get(supplier_column)).strip()
        insurer_name = "" if insurer_column is None or is_blank(row.get(insurer_column)) else str(row.get(insurer_column)).strip()
        terms = book.suppliers.get(name_key(supplier_name))
        if terms is not None and terms.service_charge is not None:
            charge, charge_source = terms.service_charge, "Suppliers sheet"
        else:
            charge = (
                safe_numeric(row.get(service_fee_column))
                if service_fee_column
                else get_numeric_from_row(row, SERVICE_MARGIN_COLUMN.candidates)
            )
            charge_source = "Payroll row"
        insurer = book.insurers.get(name_key(insurer_name))
        if insurer is not None:
            insurance, insurance_source = insurer[1], "Insurers sheet"
        elif terms is not None and terms.insurance is not None:
            insurance, insurance_source = terms.insurance, "Suppliers sheet"
        else:
            row_insurance = get_numeric_from_row(row, INSURANCE_COLUMN.candidates)
            if row_insurance > 0:
                insurance, insurance_source = row_insurance, "Payroll row"
            else:
                insurance, insurance_source = get_insurance_cost(supplier_name or None), "Supplier default"
        return pd.Series({
            "Supplier": supplier_name,
            "Insurer": insurer_name,
            "Service_Charge_Per_Employee": charge,
            "Insurance_Per_Employee": insurance,
            "Service_Charge_Source": charge_source,
            "Insurance_Source": insurance_source,
            "Supplier_Risk": terms.risk if terms is not None else None,
        })

    if sub_df.empty:
        for column in ("Supplier", "Insurer", "Service_Charge_Source", "Insurance_Source"):
            sub_df[column] = pd.Series(dtype="object")
        for column in ("Service_Charge_Per_Employee", "Insurance_Per_Employee", "Supplier_Risk"):
            sub_df[column] = pd.Series(dtype="float64")
        return sub_df
    resolved = sub_df.apply(per_row, axis=1)
    for column in resolved.columns:
        sub_df[column] = resolved[column]
    return sub_df


def summarize_suppliers(sub_df: pd.DataFrame, book: SupplierBook) -> dict[str, Any]:
    """What the upload screen shows: each supplier's workers and terms, plus mismatches."""
    rows: list[dict[str, Any]] = []
    in_payroll: set[str] = set()
    if not sub_df.empty and "Supplier" in sub_df.columns:
        for supplier, group in sub_df.groupby(sub_df["Supplier"].fillna("").astype(str)):
            key = name_key(supplier)
            in_payroll.add(key)
            terms = book.suppliers.get(key)
            rows.append({
                "supplier": supplier or "(no supplier)",
                "workers": int(len(group)),
                "service_charge": round(float(group["Service_Charge_Per_Employee"].mean()), 2),
                "insurance": round(float(group["Insurance_Per_Employee"].mean()), 2),
                "risk": terms.risk if terms is not None else None,
                "contract_end": terms.contract_end if terms is not None else None,
                "in_sheet": terms is not None,
            })
    rows.sort(key=lambda row: -row["workers"])
    unlisted = [row["supplier"] for row in rows if not row["in_sheet"]] if book.has_suppliers_sheet else []
    unused = [terms.name for key, terms in book.suppliers.items() if key not in in_payroll]
    insurer_keys = set(sub_df["Insurer"].map(name_key)) if "Insurer" in sub_df.columns and not sub_df.empty else set()
    insurers_unlisted = (
        sorted({str(name) for name in sub_df["Insurer"] if name and name_key(name) not in book.insurers})
        if book.has_insurers_sheet and "Insurer" in sub_df.columns and not sub_df.empty
        else []
    )
    unused_insurers = [name for key, (name, _) in book.insurers.items() if key not in insurer_keys]
    return {
        "has_suppliers_sheet": book.has_suppliers_sheet,
        "has_insurers_sheet": book.has_insurers_sheet,
        "suppliers": rows,
        "unlisted_suppliers": unlisted,
        "unused_suppliers": unused,
        "unlisted_insurers": insurers_unlisted,
        "unused_insurers": unused_insurers,
        "warnings": list(book.warnings),
    }
