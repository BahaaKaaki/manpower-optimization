"""Suppliers / Insurers sheets in the payroll workbook: one row per supplier or insurer."""

from __future__ import annotations

import io
import json
import unittest
from datetime import datetime

import openpyxl
import pandas as pd

from manpower_app.payroll_template import build_payroll_template
from manpower_app.service import OptimizationSettings, process_workbook, run_optimization, supplier_headroom_frame
from manpower_app.suppliers import read_supplier_book

INHOUSE = ["No", "Location", "Profession", "Nationality", "Total Paid", "Total Unpaid",
           "Basic", "Housing Paid", "Trans Paid", "Medical Paid", "EOS Paid", "Value O.T (SAR)"]
SUB = ["No", "Working in", "Profession", "Nationality", "Basic", "Housing Paid", "Trans Paid", "Food",
       "Gosi", "Value O.T (SAR)", "Government Fees", "E.O.S monthly", "Service Margin", "Sponser", "Insurance Company"]


def _payroll(*, suppliers=None, insurers=None) -> bytes:
    """40 in-house skilled labourers (4,200 each, non-Saudi) and 20 outsourced: 10 from Ewan
    insured with Bupa, 10 from Arco without an insurance company. Base cost 2,750, row
    service margin 100."""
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
    if suppliers is not None:
        ws = wb.create_sheet("Suppliers")
        ws.append(["Supplier", "Service Charge", "Insurance", "Risk", "Contract End"])
        for row in suppliers:
            ws.append(row)
    if insurers is not None:
        ws = wb.create_sheet("Insurers")
        ws.append(["Insurance Company", "Insurance"])
        for row in insurers:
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


class SupplierSheetParsingTests(unittest.TestCase):
    def test_terms_are_read_with_flexible_values(self):
        book = read_supplier_book(io.BytesIO(_payroll(suppliers=SUPPLIERS, insurers=INSURERS)))
        self.assertTrue(book.has_suppliers_sheet and book.has_insurers_sheet)
        ewan = book.suppliers["ewan"]
        self.assertEqual((ewan.service_charge, ewan.insurance, ewan.risk, ewan.contract_end), (650, 40, 0.2, "2027-06-30"))
        self.assertIsNone(book.suppliers["arco"].service_charge)
        self.assertEqual(book.suppliers["mahara"].risk, 0.25)
        self.assertEqual(book.insurers["bupa"], ("Bupa", 120))
        self.assertEqual(book.warnings, [])

    def test_bad_cells_become_warnings_not_errors(self):
        book = read_supplier_book(io.BytesIO(_payroll(
            suppliers=[["Ewan", "lots", 40, "200%", None], ["Ewan", 999, 1, None, None]],
            insurers=[["Bupa", -5]],
        )))
        joined = "\n".join(book.warnings)
        self.assertIn("'Ewan' Service Charge isn't a valid amount", joined)
        self.assertIn("'Ewan' risk must be between 0% and 100%", joined)
        self.assertIn("'Ewan' is listed twice with different terms", joined)
        self.assertIn("Insurers sheet: 'Bupa' rate isn't a valid amount", joined)
        self.assertEqual(book.suppliers["ewan"].insurance, 40)  # the valid cell still counts


class SupplierCostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plain = process_workbook(io.BytesIO(_payroll()))
        cls.with_terms = process_workbook(io.BytesIO(_payroll(suppliers=SUPPLIERS, insurers=INSURERS)))

    def test_without_sheets_the_row_values_apply(self):
        sub = self.plain.subcontractor_cleaned
        self.assertEqual(set(sub["Service_Charge_Per_Employee"]), {100})
        ewan = sub[sub["Supplier"] == "Ewan"]["Insurance_Per_Employee"]
        arco = sub[sub["Supplier"] == "Arco"]["Insurance_Per_Employee"]
        self.assertEqual((set(ewan), set(arco)), ({38}, {50}))  # supplier defaults
        self.assertEqual(self.plain.suppliers["has_suppliers_sheet"], False)

    def test_sheet_terms_replace_the_rows_with_insurer_rates_winning(self):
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
        configured = run_optimization(
            self.with_terms, OptimizationSettings(risk_factor=0.25, family_risk_factors={"Skilled Labor": 0.5})
        )
        self.assertEqual(float(configured["data"].set_index("Job Family").loc["Skilled Labor", "Risk Factor"]), 0.5)

    def test_supplier_headroom_per_family_and_supplier(self):
        payload = run_optimization(self.with_terms, OptimizationSettings())
        frame = supplier_headroom_frame(self.with_terms, payload["data"]).set_index("Supplier")
        self.assertEqual(int(frame.loc["Ewan", "Workers"]), 10)
        self.assertEqual(frame.loc["Ewan", "Max Service Charge"], 4200 - 2750 - 120)
        self.assertEqual(frame.loc["Ewan", "Headroom"], 4200 - 2750 - 120 - 650)
        self.assertEqual(frame.loc["Arco", "Headroom"], 4200 - 2750 - 50 - 100)
        workbook = openpyxl.load_workbook(io.BytesIO(payload["export_bytes"]))
        self.assertIn("Supplier Headroom", workbook.sheetnames)

    def test_template_and_api(self):
        wb = openpyxl.load_workbook(io.BytesIO(build_payroll_template()))
        self.assertEqual([c.value for c in wb["Suppliers"][1]], ["Supplier", "Service Charge", "Insurance", "Risk", "Contract End"])
        self.assertIn("Insurance Company", [c.value for c in wb["Subcontractor"][1]])

        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app
        from test_optimization import _mgic_bu_configuration_dict

        client = TestClient(app)
        client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})
        upload = client.post(
            "/workbooks/upload",
            files={"file": ("payroll.xlsx", io.BytesIO(_payroll(suppliers=SUPPLIERS, insurers=INSURERS)),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"bu_configuration": json.dumps(_mgic_bu_configuration_dict())},
        )
        self.assertEqual(upload.status_code, 200, upload.text)
        self.assertEqual(upload.json()["suppliers"]["unused_suppliers"], ["Mahara"])
        run = client.post("/optimization/run", json={})
        self.assertEqual(run.status_code, 200, run.text)
        suppliers = {row["Supplier"] for row in run.json()["supplier_headroom"]}
        self.assertEqual(suppliers, {"Ewan", "Arco"})
        restored = client.get("/optimization/results")
        self.assertIn("supplier_headroom", restored.json())


if __name__ == "__main__":
    unittest.main()
