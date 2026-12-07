"""Costs a family's payroll lacks come from the cost assumptions on the Inputs screen (the
non-Saudi saving, the outsourcing saving and the Saudi premium), never from fixed numbers."""

from __future__ import annotations

import io
import unittest

import openpyxl
import pandas as pd

from manpower_app.bu_config_io import BUConfigurationPayload, build_workbook, parse_workbook
from manpower_app.service import (
    COST_ENTERED,
    COST_ESTIMATED,
    COST_FROM_PAYROLL,
    SAUDI_COST_ESTIMATED,
    SAUDI_COST_FROM_NON_SAUDI_SAVING,
    OptimizationSettings,
    fill_missing_costs,
    process_workbook,
    run_optimization,
)
from test_client_requests import _payroll_bytes

SAUDI = "Fully Loaded Cost per In-house Saudi Employee"
NON_SAUDI = "Fully Loaded Cost per In-house Non-Saudi Employee"


def _row(**values) -> dict:
    row = {
        "Job Family": "Family",
        "Current Total In-house Saudi": 0,
        "Current In-House Non-Saudi Count": 0,
        "Fully Loaded Cost per In-house Employee": 0.0,
        SAUDI: 0.0,
        NON_SAUDI: 0.0,
        "Avg Cost Outsourced Original": 0.0,
        "Avg Cost Saudi Inhouse": 0.0,
        "Avg Cost Non-Saudi Inhouse": 0.0,
        "In-house Cost Source": COST_FROM_PAYROLL,
        "Outsourced Cost Source": COST_FROM_PAYROLL,
        "Saudi Premium Used": 1.2,
        "Saudi Cost Source": "Premium",
    }
    row.update(values)
    return row


class FillMissingCostsTests(unittest.TestCase):
    def _fill(self, rows, **settings) -> pd.DataFrame:
        frame = pd.DataFrame(rows)
        return fill_missing_costs(frame, OptimizationSettings(**settings)).set_index("Job Family")

    def test_no_outsourced_workers_outsourcing_is_cheaper_than_a_saudi(self):
        rows = [_row(**{"Job Family": "Draftsman", "Current In-House Non-Saudi Count": 6, SAUDI: 12000.0,
                        NON_SAUDI: 10000.0, "Outsourced Cost Source": COST_ESTIMATED})]
        default = self._fill(rows).loc["Draftsman"]
        self.assertAlmostEqual(default["Avg Cost Outsourced Original"], 12000 * 0.70)
        self.assertEqual(default["Outsourced Cost Source"], "Estimated: 30% cheaper than a Saudi employee")
        changed = self._fill(rows, outsourcing_saving=0.10).loc["Draftsman"]
        self.assertAlmostEqual(changed["Avg Cost Outsourced Original"], 12000 * 0.90)
        # The in-house costs from the payroll stay as they are.
        self.assertEqual(changed[NON_SAUDI], 10000.0)

    def test_no_non_saudis_in_house_non_saudi_is_cheaper_than_a_saudi(self):
        rows = [_row(**{"Job Family": "Idle", "Current Total In-house Saudi": 86, SAUDI: 5000.0, NON_SAUDI: 4166.0})]
        default = self._fill(rows).loc["Idle"]
        self.assertAlmostEqual(default[SAUDI], 5000.0)
        self.assertAlmostEqual(default[NON_SAUDI], 5000 * 0.80)
        self.assertAlmostEqual(default["Saudi Premium Used"], 1 / 0.80)
        self.assertEqual(default["Saudi Cost Source"], SAUDI_COST_FROM_NON_SAUDI_SAVING)
        self.assertAlmostEqual(self._fill(rows, non_saudi_saving=0.5).loc["Idle"][NON_SAUDI], 2500.0)

    def test_no_in_house_staff_works_back_from_the_outsourced_cost(self):
        rows = [_row(**{"Job Family": "Finisher", "Avg Cost Outsourced Original": 5600.0,
                        "In-house Cost Source": COST_ESTIMATED})]
        row = self._fill(rows).loc["Finisher"]
        self.assertAlmostEqual(row[SAUDI], 5600 / 0.70)
        self.assertAlmostEqual(row[NON_SAUDI], 5600 / 0.70 * 0.80)
        self.assertEqual(row["Saudi Cost Source"], SAUDI_COST_ESTIMATED)
        self.assertTrue(row["In-house Cost Source"].startswith(COST_ESTIMATED))
        self.assertIn("outsourcing 30% cheaper than a Saudi employee", row["In-house Cost Source"])
        # The outsourced cost itself comes from the payroll and is untouched.
        self.assertEqual(row["Avg Cost Outsourced Original"], 5600.0)

    def test_families_with_every_cost_in_the_payroll_are_untouched(self):
        rows = [_row(**{"Job Family": "Labour", "Current Total In-house Saudi": 2,
                        "Current In-House Non-Saudi Count": 30, SAUDI: 5040.0, NON_SAUDI: 4200.0,
                        "Avg Cost Outsourced Original": 2888.0})]
        before = pd.DataFrame(rows).set_index("Job Family")
        after = self._fill(rows, outsourcing_saving=0.5, non_saudi_saving=0.5)
        pd.testing.assert_frame_equal(after, before)

    def test_families_added_in_the_app_keep_their_entered_costs(self):
        rows = [_row(**{"Job Family": "New", "Avg Cost Saudi Inhouse": 9000.0, "Avg Cost Non-Saudi Inhouse": 7000.0,
                        "Avg Cost Outsourced Original": 5000.0, "Fully Loaded Cost per In-house Employee": 7000.0,
                        "In-house Cost Source": COST_ENTERED, "Outsourced Cost Source": COST_ENTERED})]
        row = self._fill(rows).loc["New"]
        self.assertEqual((row[SAUDI], row[NON_SAUDI], row["Avg Cost Outsourced Original"]), (9000.0, 7000.0, 5000.0))


class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Engineer: 10 Saudis in-house, nobody outsourced. Skilled Labor: 40 non-Saudi in-house
        # (4,200 each) + 20 outsourced (2,750 + insurance 38 + charge 100). Draftsman: 6 non-Saudi
        # in-house, nobody outsourced.
        cls.processed = process_workbook(io.BytesIO(_payroll_bytes(draftsmen=6)))

    def _data(self, **settings) -> pd.DataFrame:
        return run_optimization(self.processed, OptimizationSettings(**settings))["data"].set_index("Job Family")

    def test_payroll_costs_are_used_where_the_payroll_has_them(self):
        labour = self._data().loc["Skilled Labor"]
        self.assertEqual(labour["In-house Non-Saudi Cost"], 4200)
        self.assertEqual(labour["Outsourced Cost"], 2750 + 38 + 100)
        self.assertEqual(labour["Outsourced Cost Source"], "Payroll")

    def test_draftsman_outsourcing_follows_the_saving_on_the_inputs_screen(self):
        for saving in (0.30, 0.10):
            draftsman = self._data(outsourcing_saving=saving).loc["Draftsman"]
            self.assertAlmostEqual(draftsman["Outsourced Cost"], (1 - saving) * draftsman[SAUDI], places=6)
            self.assertIn(f"{saving:.0%} cheaper than a Saudi employee", draftsman["Outsourced Cost Source"])

    def test_engineer_non_saudi_cost_follows_the_non_saudi_saving(self):
        for saving in (0.20, 0.35):
            engineer = self._data(non_saudi_saving=saving).loc["Engineer"]
            # Before the outsourcing cap and the 1 SAR bump for outsourceable families.
            self.assertAlmostEqual(engineer["In-house Non-Saudi Cost"], (1 - saving) * engineer[SAUDI], places=6)

    def test_settings_that_replace_the_payroll_cost_are_labelled(self):
        discounted = self._data(outsource_cost_discount=0.2).loc["Skilled Labor"]
        self.assertIn("Setting: 20% below the in-house non-Saudi cost", discounted["Outsourced Cost Source"])
        self.assertEqual(discounted["Outsourced Cost Used by Model"], 0.8 * 4200)
        negotiated = self._data(negotiated_rates=True, negotiated_insurance_cost=60, negotiated_service_margin=300)
        labour = negotiated.loc["Skilled Labor"]
        self.assertIn("negotiated insurance and service charge", labour["Outsourced Cost Source"])
        self.assertEqual(labour["Outsourced Cost Used by Model"], 2750 + 60 + 300)

    def test_export_lists_the_assumptions_and_has_no_cost_sheets(self):
        payload = run_optimization(self.processed, OptimizationSettings(outsourcing_saving=0.25, non_saudi_saving=0.15))
        workbook = openpyxl.load_workbook(io.BytesIO(payload["export_bytes"]))
        self.assertNotIn("Cost Basis", workbook.sheetnames)
        self.assertNotIn("Supplier Headroom", workbook.sheetnames)
        summary = {row[0]: row[1] for row in workbook["Summary"].iter_rows(min_row=2, values_only=True)}
        self.assertEqual(summary["Outsourcing Saving Where a Family Has No Outsourced Workers (%)"], "25")
        self.assertEqual(summary["Non-Saudi Saving Where a Family Has No Non-Saudis (%)"], "15")


class ConfigurationTests(unittest.TestCase):
    def test_the_savings_round_trip_through_the_configuration_excel(self):
        config = BUConfigurationPayload(non_saudi_saving=0.15, outsourcing_saving=0.35)
        parsed, errors = parse_workbook(build_workbook("MGIC", "MGIC", config))
        self.assertEqual(errors, [])
        self.assertAlmostEqual(parsed.non_saudi_saving, 0.15)
        self.assertAlmostEqual(parsed.outsourcing_saving, 0.35)
        self.assertEqual(BUConfigurationPayload.from_dict(parsed.to_dict()).outsourcing_saving, 0.35)

    def test_blank_means_the_tool_default_and_out_of_range_is_reported(self):
        parsed, errors = parse_workbook(build_workbook("MGIC", "MGIC", BUConfigurationPayload()))
        self.assertEqual(errors, [])
        self.assertIsNone(parsed.outsourcing_saving)
        self.assertIsNone(parsed.non_saudi_saving)

        workbook = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", BUConfigurationPayload())))
        sheet = workbook["Cost Assumptions"]
        for typed, expected in (("30%", 0.3), (30, 0.3), (0.3, 0.3)):
            for row in sheet.iter_rows(min_row=2):
                if row[0].value == "Outsourcing saving":
                    row[1].value = typed
            buffer = io.BytesIO()
            workbook.save(buffer)
            parsed, errors = parse_workbook(buffer.getvalue())
            self.assertEqual(errors, [], typed)
            self.assertAlmostEqual(parsed.outsourcing_saving, expected)
        for row in sheet.iter_rows(min_row=2):
            if row[0].value == "Outsourcing saving":
                row[1].value = "95%"
        buffer = io.BytesIO()
        workbook.save(buffer)
        parsed, errors = parse_workbook(buffer.getvalue())
        self.assertIsNone(parsed.outsourcing_saving)
        self.assertTrue(any("Outsourcing saving" in error for error in errors), errors)


class ApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app

        self.client = TestClient(app)
        self.client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})

    def test_the_run_rejects_a_saving_above_90_percent(self):
        response = self.client.post("/optimization/run", json={"outsourcing_saving": 0.95})
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
