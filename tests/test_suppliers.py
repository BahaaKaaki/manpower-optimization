"""Suppliers sheet of the BU configuration: one row per supplier, applied to the outsourced
workers of the uploaded payroll, plus the configuration's default supplier insurance."""

from __future__ import annotations

import io
import json
import unittest
from datetime import datetime

import openpyxl

from manpower_app.bu_config_io import BUConfigurationPayload, build_workbook, parse_workbook
from manpower_app.payroll_template import build_payroll_template
from manpower_app.service import OptimizationSettings, process_workbook, run_optimization, supplier_headroom_frame
from manpower_app.suppliers import MGIC_SUPPLIERS, mgic_supplier_rows, supplier_book_from_config

INHOUSE = ["No", "Location", "Profession", "Nationality", "Total Paid", "Total Unpaid",
           "Basic", "Housing Paid", "Trans Paid", "Medical Paid", "EOS Paid", "Value O.T (SAR)"]
SUB = ["No", "Working in", "Profession", "Nationality", "Basic", "Housing Paid", "Trans Paid", "Food",
       "Gosi", "Value O.T (SAR)", "Government Fees", "E.O.S monthly", "Service Margin", "Sponser", "Insurance"]


def _payroll(*, extra_sheets: bool = False) -> bytes:
    """40 in-house skilled labourers (4,200 each, non-Saudi) and 20 outsourced: 10 from Ewan and
    10 from Arco. Base cost 2,750, row service margin 100, and an insurance class ("C") instead
    of an amount, as in CPC's ERP. ``extra_sheets`` adds a Suppliers sheet to the payroll file,
    which the tool does not read (the terms live in the BU configuration)."""
    wb = openpyxl.Workbook()
    inhouse = wb.active
    inhouse.title = "Inhouse"
    inhouse.append(INHOUSE)
    for i in range(40):
        inhouse.append([i, "Quarries", "Skilled Labor", "Egyptian", 4200, 0, 3300, 500, 200, 150, 50, 0])
    sub = wb.create_sheet("Subcontractor")
    sub.append(SUB)
    for i in range(20):
        supplier = "Ewan" if i < 10 else "Arco"
        sub.append([100 + i, "Quarries", "Skilled Labor", "Bangladeshi", 2400, 200, 100, 50, 0, 0, 0, 0, 100, supplier, "C"])
    if extra_sheets:
        ws = wb.create_sheet("Suppliers")
        ws.append(["Supplier", "Service Charge", "Insurance", "Risk", "Contract End"])
        ws.append(["Ewan", 9999, 9999, None, None])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _config_workbook(suppliers=None, default_insurance=None, *, insurers_sheet: bool = False) -> bytes:
    """A BU configuration Excel (the tool's own template) with these Suppliers rows and, when
    given, a Default supplier insurance in Cost Assumptions. ``insurers_sheet`` adds an
    Insurers sheet as configuration files from before it was removed had."""
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", BUConfigurationPayload())))
    ws = wb["Suppliers"]
    ws.delete_rows(2, ws.max_row)
    for row in suppliers or []:
        ws.append(row)
    if default_insurance is not None:
        costs = wb["Cost Assumptions"]
        for row in costs.iter_rows(min_row=2):
            if row[0].value == "Default supplier insurance":
                row[1].value = default_insurance
    if insurers_sheet:
        old = wb.create_sheet("Insurers")
        old.append(["Insurance Company", "Insurance"])
        old.append(["Bupa", 120])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


SUPPLIERS = [
    ["Ewan", 650, 40, "20%", datetime(2027, 6, 30)],
    ["Arco", None, None, None, None],
    ["Mahara", 700, 38, 0.25, None],
]


def _config(default_insurance=None) -> BUConfigurationPayload:
    config, errors = parse_workbook(_config_workbook(SUPPLIERS, default_insurance))
    assert errors == [], errors
    return config


class ConfigurationSheetTests(unittest.TestCase):
    def test_terms_are_read_with_flexible_values(self):
        book = _config().supplier_book()
        self.assertTrue(book.has_suppliers_sheet)
        ewan = book.suppliers["ewan"]
        self.assertEqual((ewan.service_charge, ewan.insurance, ewan.risk, ewan.contract_end), (650, 40, 0.2, "2027-06-30"))
        self.assertIsNone(book.suppliers["arco"].service_charge)
        self.assertEqual(book.suppliers["mahara"].risk, 0.25)
        self.assertEqual(book.default_insurance, 38)
        self.assertEqual(_config(default_insurance=45).supplier_book().default_insurance, 45)

    def test_bad_cells_stop_the_import(self):
        config, errors = parse_workbook(_config_workbook(
            suppliers=[["Ewan", "lots", 40, "200%", None], ["Ewan", 999, 1, None, None]],
            default_insurance=-5,
        ))
        joined = "\n".join(errors)
        self.assertIn("'Ewan' Service Charge isn't a valid amount", joined)
        self.assertIn("'Ewan' risk must be between 0% and 100%", joined)
        self.assertIn("'Ewan' is listed twice with different terms", joined)
        self.assertIn("'Default supplier insurance' can't be negative", joined)
        self.assertNotIn("ignored", joined)

    def test_template_rows_round_trip_and_examples_are_skipped(self):
        config = _config(default_insurance=42)
        again, errors = parse_workbook(build_workbook("MGIC", "MGIC", config))
        self.assertEqual(errors, [])
        self.assertEqual(again.suppliers, config.suppliers)
        self.assertEqual(again.default_supplier_insurance, 42)
        restored = BUConfigurationPayload.from_dict(config.to_dict())
        self.assertEqual((restored.suppliers, restored.default_supplier_insurance), (config.suppliers, 42))
        empty, errors = parse_workbook(build_workbook("UAAC", None, BUConfigurationPayload()))
        self.assertEqual((empty.suppliers, empty.default_supplier_insurance, errors), ([], None, []))

    def test_an_insurers_sheet_in_an_older_file_is_ignored(self):
        config, errors = parse_workbook(_config_workbook(SUPPLIERS, insurers_sheet=True))
        self.assertEqual(errors, [])
        self.assertNotIn("insurers", config.to_dict())

    def test_only_the_suppliers_sheet_lives_in_the_configuration(self):
        config_sheets = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", BUConfigurationPayload()))).sheetnames
        self.assertIn("Suppliers", config_sheets)
        self.assertNotIn("Insurers", config_sheets)
        payroll = openpyxl.load_workbook(io.BytesIO(build_payroll_template()))
        self.assertEqual(payroll.sheetnames, ["README", "Inhouse", "Subcontractor"])
        headers = [c.value for c in payroll["Subcontractor"][1]]
        self.assertIn("Sponser", headers)
        self.assertNotIn("Insurance Company", headers)

    def test_mgic_starts_with_its_five_suppliers(self):
        rows = mgic_supplier_rows()
        self.assertEqual(
            {row["supplier"]: row["insurance"] for row in rows},
            {"SAED AZKA": 46, "Tatweer": 38, "Ewan": 38, "ARCO": 50, "MAHARA": 38},
        )
        self.assertTrue(all(row["service_charge"] is None and row["risk"] is None for row in rows))
        config = BUConfigurationPayload(suppliers=rows, default_supplier_insurance=38)
        sheet = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", config)))["Suppliers"]
        self.assertEqual([r[0].value for r in sheet.iter_rows(min_row=2, max_row=6)], [n for n, _ in MGIC_SUPPLIERS])


class SupplierCostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain = process_workbook(io.BytesIO(_payroll()))
        cls.with_terms = process_workbook(io.BytesIO(_payroll()), supplier_book=_config().supplier_book())

    def test_without_terms_the_rows_and_the_default_insurance_apply(self):
        sub = self.plain.subcontractor_cleaned
        self.assertEqual(set(sub["Service_Charge_Per_Employee"]), {100})
        # The payroll gives an insurance class, not an amount: every supplier gets the default.
        self.assertEqual(set(sub["Insurance_Per_Employee"]), {38})
        self.assertEqual(set(sub["Insurance_Source"]), {"Default insurance"})
        self.assertEqual(self.plain.suppliers["has_suppliers_sheet"], False)

    def test_sheets_in_the_payroll_file_are_not_read(self):
        processed = process_workbook(io.BytesIO(_payroll(extra_sheets=True)))
        sub = processed.subcontractor_cleaned
        self.assertEqual(set(sub["Service_Charge_Per_Employee"]), {100})
        self.assertNotIn(9999, set(sub["Insurance_Per_Employee"]))

    def test_configuration_terms_replace_the_rows(self):
        sub = self.with_terms.subcontractor_cleaned
        ewan = sub[sub["Supplier"] == "Ewan"].iloc[0]
        arco = sub[sub["Supplier"] == "Arco"].iloc[0]
        self.assertEqual((ewan["Service_Charge_Per_Employee"], ewan["Service_Charge_Source"]), (650, "Suppliers sheet"))
        self.assertEqual((ewan["Insurance_Per_Employee"], ewan["Insurance_Source"]), (40, "Suppliers sheet"))
        self.assertEqual((arco["Service_Charge_Per_Employee"], arco["Service_Charge_Source"]), (100, "Payroll row"))
        self.assertEqual((arco["Insurance_Per_Employee"], arco["Insurance_Source"]), (38, "Default insurance"))
        family = self.with_terms.optimization_df.set_index("Job Family").loc["Skilled Labor"]
        self.assertAlmostEqual(float(family["Avg Cost Outsourced"]), 2750 + (40 + 38) / 2 + (650 + 100) / 2)

    def test_the_default_insurance_comes_from_the_configuration(self):
        processed = process_workbook(io.BytesIO(_payroll()), supplier_book=_config(default_insurance=45).supplier_book())
        sub = processed.subcontractor_cleaned
        self.assertEqual(set(sub[sub["Supplier"] == "Arco"]["Insurance_Per_Employee"]), {45})
        self.assertEqual(processed.cost_columns["subcontractor"]["default_insurance"], 45)

    def test_mgic_suppliers_carry_the_agreed_insurance(self):
        # Supplier names match whatever their case: the payroll's "Arco" is MGIC's "ARCO".
        book = supplier_book_from_config(mgic_supplier_rows(), 38)
        sub = process_workbook(io.BytesIO(_payroll()), supplier_book=book).subcontractor_cleaned
        arco = sub[sub["Supplier"] == "Arco"].iloc[0]
        self.assertEqual((arco["Insurance_Per_Employee"], arco["Insurance_Source"]), (50, "Suppliers sheet"))
        self.assertEqual(set(sub[sub["Supplier"] == "Ewan"]["Insurance_Per_Employee"]), {38})
        self.assertEqual(set(sub["Service_Charge_Per_Employee"]), {100})  # still the payroll rows

    def test_upload_summary_lists_suppliers_and_mismatches(self):
        summary = self.with_terms.suppliers
        rows = {row["supplier"]: row for row in summary["suppliers"]}
        self.assertEqual(rows["Ewan"]["workers"], 10)
        self.assertEqual(rows["Ewan"]["risk"], 0.2)
        self.assertEqual(rows["Ewan"]["contract_end"], "2027-06-30")
        self.assertEqual(summary["unlisted_suppliers"], [])
        self.assertEqual(summary["unused_suppliers"], ["Mahara"])
        self.assertEqual(summary["default_insurance"], 38)
        self.assertNotIn("unlisted_insurers", summary)

    def test_supplier_risk_is_weighted_into_the_family_risk(self):
        payload = run_optimization(self.with_terms, OptimizationSettings(risk_factor=0.25))
        risk = float(payload["data"].set_index("Job Family").loc["Skilled Labor", "Risk Factor"])
        self.assertAlmostEqual(risk, (10 * 0.2 + 10 * 0.25) / 20)

    def test_supplier_headroom_per_family_and_supplier(self):
        payload = run_optimization(self.with_terms, OptimizationSettings())
        frame = supplier_headroom_frame(self.with_terms, payload["data"]).set_index("Supplier")
        self.assertEqual(int(frame.loc["Ewan", "Workers"]), 10)
        self.assertEqual(frame.loc["Ewan", "Max Service Charge"], 4200 - 2750 - 40)
        self.assertEqual(frame.loc["Ewan", "Headroom"], 4200 - 2750 - 40 - 650)
        self.assertEqual(frame.loc["Arco", "Headroom"], 4200 - 2750 - 38 - 100)
        workbook = openpyxl.load_workbook(io.BytesIO(payload["export_bytes"]))
        self.assertIn("Supplier Headroom", workbook.sheetnames)


class ApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app

        self.client = TestClient(app)
        self.client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})

    def test_defaults_carry_mgic_suppliers_and_the_default_insurance(self):
        body = self.client.get("/assumptions/defaults").json()
        self.assertEqual(body["suppliers"], mgic_supplier_rows())
        self.assertEqual(body["default_supplier_insurance"], 38)

    def test_upload_and_reread_use_the_configuration_terms(self):
        from test_optimization import _mgic_bu_configuration_dict

        configured = _config(default_insurance=44).to_dict()
        configuration = {**_mgic_bu_configuration_dict(), **{
            key: configured[key] for key in ("suppliers", "default_supplier_insurance")
        }}
        upload = self.client.post(
            "/workbooks/upload",
            files={"file": ("payroll.xlsx", io.BytesIO(_payroll()),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"bu_configuration": json.dumps(configuration)},
        )
        self.assertEqual(upload.status_code, 200, upload.text)
        self.assertEqual(upload.json()["suppliers"]["unused_suppliers"], ["Mahara"])
        arco = next(row for row in upload.json()["suppliers"]["suppliers"] if row["supplier"] == "Arco")
        self.assertEqual(arco["insurance"], 44)

        # Re-reading without a configuration (custom families only) keeps the terms ...
        kept = self.client.post("/workbooks/reprocess", json={"custom_families": []})
        self.assertEqual(kept.json()["suppliers"]["unused_suppliers"], ["Mahara"])
        run = self.client.post("/optimization/run", json={})
        self.assertEqual(run.status_code, 200, run.text)
        self.assertEqual({row["Supplier"] for row in run.json()["supplier_headroom"]}, {"Ewan", "Arco"})
        self.assertIn("supplier_headroom", self.client.get("/optimization/results").json())

        # ... and re-reading with a configuration that has none clears them.
        cleared = self.client.post(
            "/workbooks/reprocess",
            json={"custom_families": [], "bu_configuration": _mgic_bu_configuration_dict()},
        )
        self.assertEqual(cleared.json()["suppliers"]["has_suppliers_sheet"], False)

        # Importing the configuration Excel returns the rows the app saves.
        imported = self.client.post(
            "/bu/configuration/import",
            files={"file": ("config.xlsx", io.BytesIO(_config_workbook(SUPPLIERS, 44)),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(imported.status_code, 200, imported.text)
        body = imported.json()
        self.assertEqual(body["errors"], [])
        self.assertEqual([row["supplier"] for row in body["configuration"]["suppliers"]], ["Ewan", "Arco", "Mahara"])
        self.assertEqual(body["configuration"]["default_supplier_insurance"], 44)
        self.assertNotIn("insurers", body["configuration"])


if __name__ == "__main__":
    unittest.main()
