"""Missing cost-column check at upload, and plain-language reasons when the rules can't all be met."""

from __future__ import annotations

import io
import json
import re
import unittest
from datetime import datetime

import openpyxl
import pandas as pd

from manpower_app.payroll_schema import INHOUSE_COST_COLUMNS, check_cost_columns
from manpower_app.payroll_template import build_payroll_template
from manpower_app.service import OptimizationSettings, process_workbook, run_optimization


def _workbook(*, inhouse_headers, inhouse_rows, sub_headers, sub_rows) -> bytes:
    wb = openpyxl.Workbook()
    inhouse = wb.active
    inhouse.title = "Inhouse"
    inhouse.append(inhouse_headers)
    for row in inhouse_rows:
        inhouse.append(row)
    sub = wb.create_sheet("Subcontractor")
    sub.append(sub_headers)
    for row in sub_rows:
        sub.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


INHOUSE = ["No", "Location", "Profession", "Nationality", "Total Paid", "Total Unpaid", "Basic", "Hire Date"]
SUB = ["No", "Working in", "Profession", "Nationality", "Basic", "Service Margin"]
LONG_AGO = datetime(2000, 1, 1)


def _protected_payroll() -> bytes:
    """6 non-Saudi draftsmen (not outsourceable) and 10 engineers (2 Saudi), all hired in
    2000, so tenure protection keeps every non-Saudi; 20 outsourced skilled labourers."""
    rows = []
    for i in range(6):
        rows.append([100 + i, "Factory", "Draftsman", "Indian", 7000, 0, 5500, LONG_AGO])
    for i in range(10):
        rows.append([200 + i, "Head Office", "Engineer", "Saudi" if i < 2 else "Egyptian", 18000, 0, 14000, LONG_AGO])
    sub_rows = [[300 + i, "Quarries", "Skilled Labor", "Bangladeshi", 2400, 100] for i in range(20)]
    return _workbook(inhouse_headers=INHOUSE, inhouse_rows=rows, sub_headers=SUB, sub_rows=sub_rows)


class CostColumnCheckTests(unittest.TestCase):
    def test_reports_missing_inhouse_columns_and_accepts_erp_spellings(self):
        df = pd.DataFrame(columns=["No", "Basic", "Housing Paid", "tickt paid", "Vac.  Paid", "bonus", "Te. Accrued"])
        result = check_cost_columns(df, "inhouse")
        self.assertEqual(result["expected"], len(INHOUSE_COST_COLUMNS))
        for found in ("Basic", "Housing Paid", "Tickt Paid", "Vac. Paid", "Bonus", "Tel. Accrued"):
            self.assertNotIn(found, result["missing"])
        for absent in ("Housing Unpaid", "EOS Paid", "Iqama", "Value O.T (SAR)"):
            self.assertIn(absent, result["missing"])

    def test_subcontractor_insurance_source(self):
        base = {"Basic": [2000], "Housing Paid": [100], "Trans Paid": [50], "Food": [0], "Gosi": [0],
                "Value O.T (SAR)": [0], "Government fees": [0], "E.O.S monthly": [0], "Service margin": [90]}
        with_values = check_cost_columns(pd.DataFrame({**base, "Insurance": [120]}), "subcontractor")
        self.assertEqual(with_values["missing"], [])
        self.assertEqual(with_values["insurance"], "column")
        empty = check_cost_columns(pd.DataFrame({**base, "Insurance": [None]}), "subcontractor")
        self.assertEqual(empty["insurance"], "empty")
        self.assertEqual(empty["missing"], [])
        without = check_cost_columns(pd.DataFrame(base), "subcontractor")
        self.assertEqual(without["insurance"], "missing")
        self.assertIn("Insurance Costs", without["missing"])
        no_margin = check_cost_columns(pd.DataFrame({k: v for k, v in base.items() if k != "Service margin"}), "subcontractor")
        self.assertIn("Service Margin", no_margin["missing"])

    def test_the_template_has_every_cost_column(self):
        wb = openpyxl.load_workbook(io.BytesIO(build_payroll_template()))
        for sheet, key in (("Inhouse", "inhouse"), ("Subcontractor", "subcontractor")):
            headers = [cell.value for cell in wb[sheet][1]]
            self.assertEqual(check_cost_columns(pd.DataFrame(columns=headers), key)["missing"], [], sheet)

    def test_upload_reports_missing_columns_and_the_export_lists_them(self):
        processed = process_workbook(io.BytesIO(_protected_payroll()))
        self.assertIn("Housing Paid", processed.cost_columns["inhouse"]["missing"])
        self.assertEqual(processed.cost_columns["subcontractor"]["insurance"], "missing")
        payload = run_optimization(processed, OptimizationSettings(enforce_saudization=False))
        metrics = dict(zip(payload["summary_data"]["Metric"], payload["summary_data"]["Value"]))
        self.assertIn("Housing Paid", metrics["Cost Columns Not Found (counted as 0) - In-house"])
        self.assertIn("Insurance Costs", metrics["Cost Columns Not Found (counted as 0) - Outsourced"])


class InfeasibilityExplanationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.processed = process_workbook(io.BytesIO(_protected_payroll()))

    def _run(self, **overrides):
        settings = dict(
            protect_tenured_inhouse=True,
            tenure_threshold_years=5,
            family_saudization_rates={},
            enforce_saudization=False,
        )
        settings.update(overrides)
        return run_optimization(self.processed, OptimizationSettings(**settings))

    def test_optimal_runs_have_no_reasons(self):
        payload = self._run()
        self.assertEqual(payload["metadata"]["optimization_status"], "Optimal")
        self.assertEqual(payload["metadata"]["infeasibility_reasons"], [])

    def test_a_family_minimum_against_protected_staff_is_named(self):
        payload = self._run(family_saudization_rates={"Draftsman": 1.0})
        metadata = payload["metadata"]
        self.assertNotEqual(metadata["optimization_status"], "Optimal")
        reasons = metadata["infeasibility_reasons"]
        self.assertEqual([reason["family"] for reason in reasons], ["Draftsman"])
        self.assertIn("100% Saudi minimum", reasons[0]["message"])
        self.assertIn("6 non-Saudis are kept in-house by tenure protection", reasons[0]["message"])
        self.assertIn("turn off tenure protection", reasons[0]["message"])
        metrics = dict(zip(payload["summary_data"]["Metric"], payload["summary_data"]["Value"]))
        self.assertIn("Draftsman", metrics["Rules Not Met"])

    def test_a_partial_family_minimum_says_how_many_saudis_it_needs(self):
        reasons = self._run(family_saudization_rates={"Draftsman": 0.5})["metadata"]["infeasibility_reasons"]
        self.assertEqual(len(reasons), 1)
        self.assertIn(
            "6 non-Saudis are kept in-house by tenure protection, so a 50% Saudi minimum needs 6 Saudis",
            reasons[0]["message"],
        )

    def test_the_message_names_high_performer_protection_and_counts_one_person(self):
        from manpower_app.optimization import FamilyBounds, _explain_family

        geologist = FamilyBounds(
            family="Geologist", total=4, max_outsourced=0, saudi_lb=0, saudi_ub=None,
            non_saudi_lb=1, non_saudi_ub=None, minimum_inhouse=4, risk=0.25, family_rate=1.0,
            non_saudi_kept_by="high-performer protection",
        )
        message = _explain_family(geologist)
        self.assertIn("but 1 non-Saudi is kept in-house by high-performer protection", message)
        self.assertIn("turn off high-performer protection", message)

    def test_an_unreachable_overall_rate_reports_the_best_possible(self):
        payload = self._run(enforce_saudization=True, saudization_rate=0.95)
        reasons = payload["metadata"]["infeasibility_reasons"]
        self.assertEqual(len(reasons), 1)
        self.assertIsNone(reasons[0]["family"])
        message = reasons[0]["message"]
        self.assertIn("overall Saudization rate of 95%", message)
        best = float(re.search(r"about ([\d.]+)%", message).group(1))
        # 14 protected non-Saudis; at most 2 Saudi engineers + 20 outsourced turned Saudi.
        self.assertAlmostEqual(best, 22 / 36 * 100, delta=0.2)

    def test_api_exposes_cost_columns_and_reasons(self):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app
        from test_optimization import _mgic_bu_configuration_dict

        client = TestClient(app)
        client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})
        response = client.post(
            "/workbooks/upload",
            files={"file": ("payroll.xlsx", io.BytesIO(_protected_payroll()),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"bu_configuration": json.dumps(_mgic_bu_configuration_dict())},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("Iqama", response.json()["cost_columns"]["inhouse"]["missing"])
        run = client.post(
            "/optimization/run",
            json={"protect_tenured_inhouse": True, "family_saudization_rates": {"Draftsman": 1.0},
                  "enforce_saudization": False},
        )
        self.assertEqual(run.status_code, 200, run.text)
        self.assertEqual(run.json()["metadata"]["infeasibility_reasons"][0]["family"], "Draftsman")


if __name__ == "__main__":
    unittest.main()
