"""Fixes found while writing the user manual (2026-11-13).

- A BU's own family names keep the outsourceability its Job Families sheet gives them.
- The BU's activity-profession pairs match ignoring case, like the built-in ones.
- Rows with a blank Location / Working in or Profession are left out and counted.
- The Summary sheet carries the mode, today's payroll, the savings and the Saudi protection level.
- The upload counts the outsourced workers left on the supplier's default insurance.
- The uploaded payroll can be read again with another BU's configuration.
"""

from __future__ import annotations

import io
import json
import unittest

import openpyxl

from manpower_app.mappings import get_job_family_with_fallback, normalized_job_family_mapping
from manpower_app.rules import get_outsourceability_rules
from manpower_app.service import OptimizationSettings, build_summary_data, process_workbook, run_optimization

INHOUSE = ["No", "Location", "Profession", "Nationality", "Total Paid", "Total Unpaid", "Basic"]
SUB = ["No", "Working in", "Profession", "Nationality", "Basic", "Service Margin", "Sponser"]
# "Stone Cutter" is in no built-in mapping, so the pair needs the BU's own Job Families row.
STONE_CUTTING = {"Factory - Stone Cutter": "Stone Cutting"}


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


def _cutters() -> bytes:
    """10 in-house stone cutters at 5,000 a month and 10 outsourced at 3,000 (Arco)."""
    return _payroll(
        [[i, "Factory", "Stone Cutter", "Egyptian", 5000, 0, 5000] for i in range(10)],
        [[100 + i, "Factory", "Stone Cutter", "Indian", 3000, 0, "Arco"] for i in range(10)],
    )


class BUFamilyRulesTests(unittest.TestCase):
    def test_bu_family_names_keep_their_outsourceability(self):
        merged = get_outsourceability_rules({"Stone Cutting": "Fully Outsourceable", "Engineer": "Bogus"})
        self.assertEqual(merged["Stone Cutting"], "Fully Outsourceable")
        self.assertNotEqual(merged["Engineer"], "Bogus")

    def test_a_bu_family_marked_fully_outsourceable_can_be_outsourced(self):
        processed = process_workbook(io.BytesIO(_cutters()), job_family_mapping_overrides=STONE_CUTTING)
        settings = OptimizationSettings(
            enforce_saudization=False,
            outsourceability_overrides={"Stone Cutting": "Fully Outsourceable"},
        )
        payload = run_optimization(processed, settings)
        family = payload["data"].set_index("Job Family").loc["Stone Cutting"]
        self.assertEqual(family["Outsourceability Type"], "Fully Outsourceable")
        # Outsourcing is cheaper here, and nothing keeps the 10 in-house cutters in-house.
        self.assertEqual(payload["results"]["total_outsourced_final"], 20)

    def test_bu_pairs_match_ignoring_case(self):
        lookup = normalized_job_family_mapping({"factory - stone cutter": "Stone Cutting"})
        self.assertEqual(get_job_family_with_fallback("Factory - Stone Cutter", {}, lookup), "Stone Cutting")
        payroll = _payroll([[1, "Factory", "Stone Cutter", "Saudi", 6000, 0, 6000]], [])
        processed = process_workbook(
            io.BytesIO(payroll), job_family_mapping_overrides={"factory - STONE cutter": "Stone Cutting"}
        )
        self.assertEqual(list(processed.inhouse_cleaned["Job_Family"]), ["Stone Cutting"])
        self.assertEqual(processed.unmapped_pairs, [])


class IncompleteRowTests(unittest.TestCase):
    def test_rows_without_location_or_profession_are_left_out_and_counted(self):
        payroll = _payroll(
            [
                [1, "Factory", "Stone Cutter", "Saudi", 6000, 0, 6000],
                [2, None, "Stone Cutter", "Indian", 4000, 0, 4000],
                [3, "Factory", None, "Indian", 4000, 0, 4000],
            ],
            [
                [100, "Factory", "Stone Cutter", "Indian", 3000, 0, "Arco"],
                [101, None, "Stone Cutter", "Indian", 3000, 0, "Arco"],
            ],
        )
        processed = process_workbook(io.BytesIO(payroll), job_family_mapping_overrides=STONE_CUTTING)
        self.assertEqual(processed.incomplete_rows, {"inhouse": 2, "subcontractor": 1})
        self.assertEqual((len(processed.inhouse_cleaned), len(processed.subcontractor_cleaned)), (1, 1))


class SummarySheetTests(unittest.TestCase):
    def test_summary_carries_mode_payroll_savings_and_saudi_protection(self):
        processed = process_workbook(io.BytesIO(_cutters()), job_family_mapping_overrides=STONE_CUTTING)
        settings = OptimizationSettings(
            enforce_saudization=False,
            outsourceability_overrides={"Stone Cutting": "Fully Outsourceable"},
            protect_current_saudi_percent=0.5,
        )
        payload = run_optimization(processed, settings)
        sheet = openpyxl.load_workbook(io.BytesIO(payload["export_bytes"]))["Summary"]
        rows = {metric: value for metric, value in sheet.iter_rows(min_row=2, values_only=True)}

        def amount(metric):
            return float(str(rows[metric]).replace(",", ""))

        self.assertEqual(rows["Optimization Mode"], "Optimize Current Manpower")
        self.assertAlmostEqual(
            amount("Monthly Savings (SAR)"),
            amount("Current Monthly Payroll (SAR)") - amount("Total Cost (SAR / Month)"),
            delta=1,
        )
        self.assertGreater(amount("Monthly Savings (SAR)"), 0)
        self.assertEqual(rows["Protect Current Saudis"], "50% of today's Saudis")
        self.assertNotIn("Can Reduce Saudi", rows)

    def test_target_mode_has_no_savings_rows(self):
        results = {
            "total_cost": 100.0,
            "total_employees_final": 2,
            "total_saudi_final": 1,
            "total_non_saudi_final": 1,
            "total_outsourced_final": 0,
            "saudization_achieved": 50.0,
            "optimization_status": "Optimal",
        }
        summary = build_summary_data(
            results,
            {"tenure_constraint_active": False, "current_payroll_cost": 0},
            OptimizationSettings(optimization_mode="target", protect_current_saudi_percent=0),
        )
        values = dict(zip(summary["Metric"], summary["Value"]))
        self.assertEqual(values["Optimization Mode"], "Target Manpower Plan")
        self.assertEqual(values["Protect Current Saudis"], "Off")
        self.assertNotIn("Monthly Savings (SAR)", values)


class InsuranceDefaultTests(unittest.TestCase):
    def test_upload_counts_workers_left_on_the_default_insurance(self):
        from test_suppliers import _config, _payroll as supplier_payroll

        plain = process_workbook(io.BytesIO(supplier_payroll()))
        self.assertEqual(plain.cost_columns["subcontractor"]["insurance_defaulted"], 20)
        # Ewan's workers are insured with Bupa (the configuration's Insurers sheet); Arco has no
        # insurance anywhere.
        with_sheets = process_workbook(io.BytesIO(supplier_payroll()), supplier_book=_config().supplier_book())
        self.assertEqual(with_sheets.cost_columns["subcontractor"]["insurance_defaulted"], 10)


class ReprocessTests(unittest.TestCase):
    def test_the_payroll_is_read_again_with_another_bu_configuration(self):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app

        client = TestClient(app)
        client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})
        upload = client.post(
            "/workbooks/upload",
            files={"file": ("payroll.xlsx", io.BytesIO(_cutters()),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"bu_configuration": json.dumps({"job_family_mapping": STONE_CUTTING})},
        )
        self.assertEqual(upload.status_code, 200, upload.text)
        self.assertEqual({f["family_name"] for f in upload.json()["families"]}, {"Stone Cutting"})
        self.assertEqual(upload.json()["incomplete_rows"], {"inhouse": 0, "subcontractor": 0})

        again = client.post(
            "/workbooks/reprocess",
            json={"bu_configuration": {"job_family_mapping": {"Factory - Stone Cutter": "Cutting Crew"}}},
        )
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual({f["family_name"] for f in again.json()["families"]}, {"Cutting Crew"})

        unconfigured = client.post("/workbooks/reprocess", json={"bu_configuration": {}})
        self.assertEqual(unconfigured.status_code, 400)


if __name__ == "__main__":
    unittest.main()
