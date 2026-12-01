"""Saudi Labor Fully Loaded Cost Premium: 20% by default, set per run on the Inputs screen
(seeded from the BU configuration), and the removal of the "Protection and Risk" sheet."""

from __future__ import annotations

import io
import unittest

import openpyxl

from manpower_app.bu_config_io import BUConfigurationPayload, build_workbook, parse_workbook
from manpower_app.costs import DEFAULT_SAUDI_COST_PREMIUM
from manpower_app.service import OptimizationSettings, process_workbook, run_optimization
from test_client_requests import _payroll_bytes


def _summary(payload) -> dict:
    sheet = openpyxl.load_workbook(io.BytesIO(payload["export_bytes"]))["Summary"]
    return {metric: value for metric, value in sheet.iter_rows(min_row=2, values_only=True)}


class PremiumDefaultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.processed = process_workbook(io.BytesIO(_payroll_bytes(engineer_saudis=2)))

    def test_default_is_twenty_percent(self):
        self.assertEqual(DEFAULT_SAUDI_COST_PREMIUM, 1.20)
        self.assertEqual(OptimizationSettings().saudi_cost_premium, 1.20)
        payload = run_optimization(self.processed, OptimizationSettings())
        self.assertEqual(_summary(payload)["Saudi Labor Fully Loaded Cost Premium (%)"], "20")

    def test_premium_splits_cost_and_keeps_each_familys_inhouse_total(self):
        """A higher premium makes Saudis dearer and non-Saudis cheaper in the model, but each
        family's in-house total stays as in the payroll."""
        runs = {
            premium: run_optimization(self.processed, OptimizationSettings(saudi_cost_premium=premium))
            for premium in (1.0, 1.2, 1.5)
        }
        payrolls = {premium: round(run["metadata"]["current_payroll_cost"], 2) for premium, run in runs.items()}
        self.assertEqual(len(set(payrolls.values())), 1, payrolls)
        engineer = {
            premium: run["data"].set_index("Job Family").loc["Engineer"] for premium, run in runs.items()
        }
        for premium, row in engineer.items():
            saudi = float(row["Fully Loaded Cost per In-house Saudi Employee"])
            # The split itself, before the outsourcing cap and the 1 SAR bump that apply to
            # outsourceable families such as Engineer.
            non_saudi = float(row["In-house Non-Saudi Cost"])
            self.assertAlmostEqual(saudi / non_saudi, premium, places=6)
            split_total = saudi * row["Current Total In-house Saudi"] + non_saudi * row["Current In-House Non-Saudi Count"]
            self.assertAlmostEqual(
                split_total, float(row["Fully Loaded Cost per In-house Employee"]) * row["Current In-House Count"], places=2
            )
        self.assertEqual(_summary(runs[1.5])["Saudi Labor Fully Loaded Cost Premium (%)"], "50")
        self.assertEqual(_summary(runs[1.0])["Saudi Labor Fully Loaded Cost Premium (%)"], "0")

    def test_api_default_and_bounds(self):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import OptimizationSettingsRequest, app

        self.assertEqual(OptimizationSettingsRequest().saudi_cost_premium, 1.20)
        client = TestClient(app)
        client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})
        # Below 0% (premium < 1.0) is refused.
        self.assertEqual(client.post("/optimization/run", json={"saudi_cost_premium": 0.9}).status_code, 422)


class ProtectionSheetRemovedTests(unittest.TestCase):
    def test_template_has_no_protection_sheet(self):
        wb = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", BUConfigurationPayload())))
        self.assertNotIn("Protection and Risk", wb.sheetnames)
        self.assertIn("Cost Assumptions", wb.sheetnames)

    def test_old_workbook_with_protection_sheet_still_loads(self):
        """A configuration Excel from version 0.2.0 still has the sheet: it is ignored."""
        wb = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", BUConfigurationPayload())))
        old = wb.create_sheet("Protection and Risk")
        old.append(["Job Family", "Protection", "Risk Factor"])
        old.append(["Engineer", "Keep Saudis", 0.4])
        buffer = io.BytesIO()
        wb.save(buffer)
        config, errors = parse_workbook(buffer.getvalue())
        self.assertEqual(errors, [])
        self.assertNotIn("family_protection", config.to_dict())
        self.assertNotIn("family_risk_factors", config.to_dict())

    def test_saved_configuration_with_old_keys_still_loads(self):
        config = BUConfigurationPayload.from_dict({
            "saudi_cost_premium": 1.2,
            "family_protection": {"Engineer": "freeze"},
            "family_risk_factors": {"Engineer": 0.5},
        })
        self.assertEqual(config.saudi_cost_premium, 1.2)

    def test_premium_round_trips_through_the_configuration_excel(self):
        xlsx = build_workbook("MGIC", "MGIC", BUConfigurationPayload(saudi_cost_premium=1.25))
        config, errors = parse_workbook(xlsx)
        self.assertEqual(errors, [])
        self.assertEqual(config.saudi_cost_premium, 1.25)


if __name__ == "__main__":
    unittest.main()
