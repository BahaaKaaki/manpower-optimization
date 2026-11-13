"""Family Changes (today vs the recommendation per family), the assumptions in the Summary
sheet, and the warning where suppliers cost more than in-house staff."""

from __future__ import annotations

import io
import json
import unittest

import openpyxl
import pandas as pd

from manpower_app.service import OptimizationSettings, family_changes_frame, process_workbook, run_optimization

INHOUSE = ["No", "Location", "Profession", "Nationality", "Total Paid", "Total Unpaid", "Basic"]
SUB = ["No", "Working in", "Profession", "Nationality", "Basic", "Service Margin", "Sponser"]


def _payroll(inhouse_rows, sub_rows) -> bytes:
    wb = openpyxl.Workbook()
    inhouse = wb.active
    inhouse.title = "Inhouse"
    inhouse.append(INHOUSE)
    for row in inhouse_rows:
        inhouse.append(row)
    sub = wb.create_sheet("Subcontractor")
    sub.append(SUB)
    for row in sub_rows:
        sub.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _dearer_suppliers() -> bytes:
    """Skilled labourers: 40 in-house non-Saudis at 3,000 a month and 20 outsourced from Arco at
    a 5,000 base (+50 default insurance), so outsourcing costs more than in-house staff."""
    return _payroll(
        [[i, "Quarries", "Skilled Labor", "Egyptian", 3000, 0, 3000] for i in range(40)],
        [[100 + i, "Quarries", "Skilled Labor", "Bangladeshi", 5000, 0, "Arco"] for i in range(20)],
    )


def _cheaper_suppliers() -> bytes:
    """30 in-house non-Saudis at 4,200, 10 Saudis at 6,300 (payroll ratio 1.5) and 20 outsourced
    at a 2,000 base + 50 insurance + 100 service charge."""
    return _payroll(
        [[i, "Quarries", "Skilled Labor", "Egyptian", 4200, 0, 4200] for i in range(30)]
        + [[50 + i, "Quarries", "Skilled Labor", "Saudi", 6300, 0, 6300] for i in range(10)],
        [[100 + i, "Quarries", "Skilled Labor", "Bangladeshi", 2000, 100, "Arco"] for i in range(20)],
    )


def _summary(payload) -> dict:
    sheet = openpyxl.load_workbook(io.BytesIO(payload["export_bytes"]))["Summary"]
    return {metric: value for metric, value in sheet.iter_rows(min_row=2, values_only=True)}


class DearerOutsourcingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        processed = process_workbook(io.BytesIO(_dearer_suppliers()))
        cls.payload = run_optimization(processed, OptimizationSettings(enforce_saudization=False))
        cls.family = cls.payload["family_changes"].set_index("Job Family").loc["Skilled Labor"]

    def test_the_move_is_flagged_with_its_cost_at_payroll_prices(self):
        family = self.family
        self.assertEqual(family["Outsourcing Costs More Than In-house"], "Yes")
        # The model treats outsourcing as no dearer and moves all 40 in-house staff ...
        self.assertEqual((int(family["Change in Outsourced"]), int(family["Recommended Outsourced"])), (40, 60))
        # ... which shows no saving in the model but costs (5,050 - 3,000) x 40 more at payroll prices.
        self.assertAlmostEqual(float(family["Monthly Saving (SAR)"]), 0, delta=1)
        self.assertAlmostEqual(float(family["Extra Cost at Payroll Prices (SAR)"]), 2050 * 40, delta=1)

    def test_summary_names_the_family_and_the_extra_cost(self):
        summary = _summary(self.payload)
        self.assertEqual(summary["Families Where Outsourcing Costs More Than In-house"], "Skilled Labor")
        self.assertEqual(summary["Extra Cost of Their Recommended Moves at Payroll Prices (SAR / Month)"], "82,000")
        self.assertIn("Family Changes", openpyxl.load_workbook(io.BytesIO(self.payload["export_bytes"])).sheetnames)


class CheaperOutsourcingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = run_optimization(process_workbook(io.BytesIO(_cheaper_suppliers())), OptimizationSettings())

    def test_family_row_compares_today_with_the_recommendation(self):
        family = self.payload["family_changes"].set_index("Job Family").loc["Skilled Labor"]
        self.assertEqual(family["Outsourcing Costs More Than In-house"], "No")
        self.assertEqual(float(family["Extra Cost at Payroll Prices (SAR)"]), 0)
        self.assertEqual((int(family["Current Saudi"]), int(family["Current Non-Saudi"]), int(family["Current Outsourced"])), (10, 30, 20))
        self.assertGreater(float(family["Monthly Saving (SAR)"]), 0)
        self.assertAlmostEqual(
            float(family["Monthly Saving (SAR)"]),
            float(family["Current Monthly Cost (SAR)"]) - float(family["Recommended Monthly Cost (SAR)"]),
            delta=0.01,
        )
        self.assertEqual(float(family["Payroll Saudi / Non-Saudi Cost"]), 1.5)
        self.assertEqual(float(family["Saudi Pay Premium Used"]), 1.1)

    def test_summary_lists_the_assumptions_used(self):
        summary = _summary(self.payload)
        self.assertEqual(summary["Saudi Pay Premium"], "1.10")
        self.assertEqual(summary["Payroll Saudi / Non-Saudi Cost Within Families (Total Paid + Unpaid)"], "1.50")
        self.assertEqual(summary["Negotiated Rates"], "Off")
        self.assertEqual(summary["High-Performer Protection"], "Off")
        self.assertEqual(summary["Outsource Cost Discount"], "Not set")
        self.assertIn("Run Date", summary)
        self.assertNotIn("Families Where Outsourcing Costs More Than In-house", summary)

    def test_target_mode_has_no_current_cost_or_saving(self):
        data = pd.DataFrame([{
            "Job Family": "Skilled Labor", "Outsourceability Type": "Fully Outsourceable",
            "Current Total In-house Saudi": 1, "Current In-House Non-Saudi Count": 2, "Current Outsourced Count": 3,
            "In-house Non-Saudi Cost": 4000, "Outsourced Cost": 3000,
            "Avg Cost Saudi Inhouse": 6000, "Avg Cost Non-Saudi Inhouse": 4000,
        }])
        results = pd.DataFrame([{
            "Job Family": "Skilled Labor", "Saudi Labor": 1, "In-House Non-Saudi Labor": 0,
            "Outsourced Labor": 9, "Total Cost (SAR)": 33000,
        }])
        frame = family_changes_frame(data, results, OptimizationSettings(optimization_mode="target"))
        self.assertNotIn("Monthly Saving (SAR)", frame.columns)
        self.assertNotIn("Current Monthly Cost (SAR)", frame.columns)
        self.assertEqual(int(frame.loc[0, "Change in Outsourced"]), 6)


class ApiTests(unittest.TestCase):
    def test_run_returns_family_changes_and_records_bu_and_payroll_file(self):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app
        from test_optimization import _mgic_bu_configuration_dict

        client = TestClient(app)
        client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})
        upload = client.post(
            "/workbooks/upload",
            files={"file": ("october.xlsx", io.BytesIO(_cheaper_suppliers()),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"bu_configuration": json.dumps(_mgic_bu_configuration_dict())},
        )
        self.assertEqual(upload.status_code, 200, upload.text)
        run = client.post("/optimization/run", json={"bu_code": "MGIC"})
        self.assertEqual(run.status_code, 200, run.text)
        self.assertEqual([row["Job Family"] for row in run.json()["family_changes"]], ["Skilled Labor"])
        export = client.get("/exports/results.xlsx")
        self.assertEqual(export.status_code, 200, export.text[:200])
        sheet = openpyxl.load_workbook(io.BytesIO(export.content))["Summary"]
        summary = {metric: value for metric, value in sheet.iter_rows(min_row=2, values_only=True)}
        self.assertEqual((summary["Business Unit"], summary["Payroll File"]), ("MGIC", "october.xlsx"))
        self.assertIn("family_changes", client.get("/optimization/results").json())


if __name__ == "__main__":
    unittest.main()
