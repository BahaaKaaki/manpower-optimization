"""Suppliers / Insurers sheets of the BU configuration: one row per supplier or insurer, applied
to the outsourced workers of the uploaded payroll."""

from __future__ import annotations

import io
import json
import unittest
from datetime import datetime

import openpyxl

from manpower_app.bu_config_io import BUConfigurationPayload, build_workbook, parse_workbook
from manpower_app.payroll_template import build_payroll_template
from manpower_app.service import OptimizationSettings, process_workbook, run_optimization, supplier_headroom_frame

INHOUSE = ["No", "Location", "Profession", "Nationality", "Total Paid", "Total Unpaid",
           "Basic", "Housing Paid", "Trans Paid", "Medical Paid", "EOS Paid", "Value O.T (SAR)"]
SUB = ["No", "Working in", "Profession", "Nationality", "Basic", "Housing Paid", "Trans Paid", "Food",
       "Gosi", "Value O.T (SAR)", "Government Fees", "E.O.S monthly", "Service Margin", "Sponser", "Insurance Company"]


def _payroll(*, extra_sheets: bool = False) -> bytes:
    """40 in-house skilled labourers (4,200 each, non-Saudi) and 20 outsourced: 10 from Ewan
    insured with Bupa, 10 from Arco without an insurance company. Base cost 2,750, row
    service margin 100. ``extra_sheets`` adds Suppliers / Insurers sheets to the payroll file,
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
        supplier, insurer = ("Ewan", "Bupa") if i < 10 else ("Arco", None)
        sub.append([100 + i, "Quarries", "Skilled Labor", "Bangladeshi", 2400, 200, 100, 50, 0, 0, 0, 0, 100, supplier, insurer])
    if extra_sheets:
        ws = wb.create_sheet("Suppliers")
        ws.append(["Supplier", "Service Charge", "Insurance", "Risk", "Contract End"])
        ws.append(["Ewan", 9999, 9999, None, None])
        ws = wb.create_sheet("Insurers")
        ws.append(["Insurance Company", "Insurance"])
        ws.append(["Bupa", 9999])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _config_workbook(suppliers=None, insurers=None) -> bytes:
    """A BU configuration Excel (the tool's own template) with these Suppliers / Insurers rows."""
    wb = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", BUConfigurationPayload())))
    for title, headers, rows in (
        ("Suppliers", ["Supplier", "Service Charge", "Insurance", "Risk", "Contract End"], suppliers),
        ("Insurers", ["Insurance Company", "Insurance"], insurers),
    ):
        ws = wb[title]
        ws.delete_rows(2, ws.max_row)
        for row in rows or []:
            ws.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


SUPPLIERS = [
    ["Ewan", 650, 40, "20%", datetime(2027, 6, 30)],
    ["Arco", None, None, None, None],
    ["Mahara", 700, 38, 0.25, None],
]
INSURERS = [["Bupa", 120]]


def _config() -> BUConfigurationPayload:
    config, errors = parse_workbook(_config_workbook(SUPPLIERS, INSURERS))
    assert errors == [], errors
    return config


class ConfigurationSheetTests(unittest.TestCase):
    def test_terms_are_read_with_flexible_values(self):
        book = _config().supplier_book()
        self.assertTrue(book.has_suppliers_sheet and book.has_insurers_sheet)
        ewan = book.suppliers["ewan"]
        self.assertEqual((ewan.service_charge, ewan.insurance, ewan.risk, ewan.contract_end), (650, 40, 0.2, "2027-06-30"))
        self.assertIsNone(book.suppliers["arco"].service_charge)
        self.assertEqual(book.suppliers["mahara"].risk, 0.25)
        self.assertEqual(book.insurers["bupa"], ("Bupa", 120))

    def test_bad_cells_stop_the_import(self):
        config, errors = parse_workbook(_config_workbook(
            suppliers=[["Ewan", "lots", 40, "200%", None], ["Ewan", 999, 1, None, None]],
            insurers=[["Bupa", -5]],
        ))
        joined = "\n".join(errors)
        self.assertIn("'Ewan' Service Charge isn't a valid amount", joined)
        self.assertIn("'Ewan' risk must be between 0% and 100%", joined)
        self.assertIn("'Ewan' is listed twice with different terms", joined)
        self.assertIn("Insurers sheet: 'Bupa' rate isn't a valid amount", joined)
        self.assertNotIn("ignored", joined)

    def test_template_rows_round_trip_and_examples_are_skipped(self):
        config = _config()
        again, errors = parse_workbook(build_workbook("MGIC", "MGIC", config))
        self.assertEqual(errors, [])
        self.assertEqual((again.suppliers, again.insurers), (config.suppliers, config.insurers))
        self.assertEqual(BUConfigurationPayload.from_dict(config.to_dict()).suppliers, config.suppliers)
        empty, errors = parse_workbook(build_workbook("UAAC", None, BUConfigurationPayload()))
        self.assertEqual((empty.suppliers, empty.insurers, errors), ([], [], []))

    def test_sheets_live_in_the_configuration_not_the_payroll_template(self):
        config_sheets = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", BUConfigurationPayload()))).sheetnames
        self.assertIn("Suppliers", config_sheets)
        self.assertIn("Insurers", config_sheets)
        payroll = openpyxl.load_workbook(io.BytesIO(build_payroll_template()))
        self.assertEqual(payroll.sheetnames, ["README", "Inhouse", "Subcontractor"])
        self.assertIn("Insurance Company", [c.value for c in payroll["Subcontractor"][1]])


class SupplierCostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain = process_workbook(io.BytesIO(_payroll()))
        cls.with_terms = process_workbook(io.BytesIO(_payroll()), supplier_book=_config().supplier_book())

    def test_without_terms_the_row_values_apply(self):
        sub = self.plain.subcontractor_cleaned
        self.assertEqual(set(sub["Service_Charge_Per_Employee"]), {100})
        ewan = sub[sub["Supplier"] == "Ewan"]["Insurance_Per_Employee"]
        arco = sub[sub["Supplier"] == "Arco"]["Insurance_Per_Employee"]
        self.assertEqual((set(ewan), set(arco)), ({38}, {50}))  # standard figures
        self.assertEqual(self.plain.suppliers["has_suppliers_sheet"], False)

    def test_sheets_in_the_payroll_file_are_not_read(self):
        processed = process_workbook(io.BytesIO(_payroll(extra_sheets=True)))
        sub = processed.subcontractor_cleaned
        self.assertEqual(set(sub["Service_Charge_Per_Employee"]), {100})
        self.assertNotIn(9999, set(sub["Insurance_Per_Employee"]))

    def test_configuration_terms_replace_the_rows_with_insurer_rates_winning(self):
        sub = self.with_terms.subcontractor_cleaned
        ewan = sub[sub["Supplier"] == "Ewan"].iloc[0]
        arco = sub[sub["Supplier"] == "Arco"].iloc[0]
        self.assertEqual((ewan["Service_Charge_Per_Employee"], ewan["Service_Charge_Source"]), (650, "Suppliers sheet"))
        self.assertEqual((ewan["Insurance_Per_Employee"], ewan["Insurance_Source"]), (120, "Insurers sheet"))
        self.assertEqual((arco["Service_Charge_Per_Employee"], arco["Service_Charge_Source"]), (100, "Payroll row"))
        self.assertEqual((arco["Insurance_Per_Employee"], arco["Insurance_Source"]), (50, "Supplier default"))
        family = self.with_terms.optimization_df.set_index("Job Family").loc["Skilled Labor"]
        self.assertAlmostEqual(float(family["Avg Cost Outsourced"]), 2750 + (120 + 50) / 2 + (650 + 100) / 2)

    def test_upload_summary_lists_suppliers_and_mismatches(self):
        summary = self.with_terms.suppliers
        rows = {row["supplier"]: row for row in summary["suppliers"]}
        self.assertEqual(rows["Ewan"]["workers"], 10)
        self.assertEqual(rows["Ewan"]["risk"], 0.2)
        self.assertEqual(rows["Ewan"]["contract_end"], "2027-06-30")
        self.assertEqual(summary["unlisted_suppliers"], [])
        self.assertEqual(summary["unused_suppliers"], ["Mahara"])

    def test_supplier_risk_is_weighted_into_the_family_risk(self):
        payload = run_optimization(self.with_terms, OptimizationSettings(risk_factor=0.25))
        risk = float(payload["data"].set_index("Job Family").loc["Skilled Labor", "Risk Factor"])
        self.assertAlmostEqual(risk, (10 * 0.2 + 10 * 0.25) / 20)

    def test_supplier_headroom_per_family_and_supplier(self):
        payload = run_optimization(self.with_terms, OptimizationSettings())
        frame = supplier_headroom_frame(self.with_terms, payload["data"]).set_index("Supplier")
        self.assertEqual(int(frame.loc["Ewan", "Workers"]), 10)
        self.assertEqual(frame.loc["Ewan", "Max Service Charge"], 4200 - 2750 - 120)
        self.assertEqual(frame.loc["Ewan", "Headroom"], 4200 - 2750 - 120 - 650)
        self.assertEqual(frame.loc["Arco", "Headroom"], 4200 - 2750 - 50 - 100)
        workbook = openpyxl.load_workbook(io.BytesIO(payload["export_bytes"]))
        self.assertIn("Supplier Headroom", workbook.sheetnames)


class ApiTests(unittest.TestCase):
    def test_upload_and_reread_use_the_configuration_terms(self):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app
        from test_optimization import _mgic_bu_configuration_dict

        client = TestClient(app)
        client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})
        configuration = {**_mgic_bu_configuration_dict(), **{
            key: value for key, value in _config().to_dict().items() if key in ("suppliers", "insurers")
        }}
        upload = client.post(
            "/workbooks/upload",
            files={"file": ("payroll.xlsx", io.BytesIO(_payroll()),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"bu_configuration": json.dumps(configuration)},
        )
        self.assertEqual(upload.status_code, 200, upload.text)
        self.assertEqual(upload.json()["suppliers"]["unused_suppliers"], ["Mahara"])

        # Re-reading without a configuration (custom families only) keeps the terms ...
        kept = client.post("/workbooks/reprocess", json={"custom_families": []})
        self.assertEqual(kept.json()["suppliers"]["unused_suppliers"], ["Mahara"])
        run = client.post("/optimization/run", json={})
        self.assertEqual(run.status_code, 200, run.text)
        self.assertEqual({row["Supplier"] for row in run.json()["supplier_headroom"]}, {"Ewan", "Arco"})
        self.assertIn("supplier_headroom", client.get("/optimization/results").json())

        # ... and re-reading with a configuration that has none clears them.
        cleared = client.post(
            "/workbooks/reprocess",
            json={"custom_families": [], "bu_configuration": _mgic_bu_configuration_dict()},
        )
        self.assertEqual(cleared.json()["suppliers"]["has_suppliers_sheet"], False)

        # Importing the configuration Excel returns the rows the app saves.
        imported = client.post(
            "/bu/configuration/import",
            files={"file": ("config.xlsx", io.BytesIO(_config_workbook(SUPPLIERS, INSURERS)),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(imported.status_code, 200, imported.text)
        body = imported.json()
        self.assertEqual(body["errors"], [])
        self.assertEqual([row["supplier"] for row in body["configuration"]["suppliers"]], ["Ewan", "Arco", "Mahara"])
        self.assertEqual(body["configuration"]["insurers"], [{"insurer": "Bupa", "insurance": 120.0}])


if __name__ == "__main__":
    unittest.main()
