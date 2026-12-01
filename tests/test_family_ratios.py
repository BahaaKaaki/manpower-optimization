"""Any job family can have a ratio and drivers in the BU configuration (not only the eight
supervisor families), so a Partially Outsourceable family can keep a share in-house."""

from __future__ import annotations

import io
import unittest

from manpower_app.bu_config_io import BUConfigurationPayload, build_workbook, parse_workbook
from manpower_app.service import OptimizationSettings, prepare_model_data, process_workbook
from test_client_requests import _payroll_bytes

ENGINEER_RULES = {
    "outsourceability_overrides": {"Engineer": "Partially Outsourceable"},
    "max_ratio_overrides": {"Engineer": "1:10"},
    "driver_overrides": {"Engineer": [{"activity": "Quarries", "profession": "Skilled Labor"}]},
}


class ConfigurationTests(unittest.TestCase):
    def test_a_non_supervisor_family_keeps_its_ratio_and_drivers(self):
        config = BUConfigurationPayload(
            job_family_mapping={"Quarries - Geologist Lead": "Geology Lead"},
            outsourceability_overrides={"Engineer": "Partially Outsourceable"},
            ratio_overrides={"Engineer": "1:30", "Geology Lead": "1:50"},
            driver_overrides={
                "Engineer": [{"activity": "Factory", "profession": "Labor"}],
                "Geology Lead": [{"activity": "Quarries", "profession": "Labor"}],
            },
        )
        parsed, errors = parse_workbook(build_workbook("MGIC", "MGIC", config))
        self.assertEqual(errors, [])
        self.assertEqual(parsed.ratio_overrides["Engineer"], "1:30")
        self.assertEqual(parsed.ratio_overrides["Geology Lead"], "1:50")
        self.assertEqual(parsed.driver_overrides["Engineer"], [{"activity": "Factory", "profession": "Labor"}])

    def test_a_family_name_nothing_else_uses_is_still_reported(self):
        config = BUConfigurationPayload(ratio_overrides={"Quarries Foreman": "1:15"})
        import openpyxl

        workbook = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", config)))
        workbook["Ratios"].append(["Enginer", "1:30"])
        workbook["Drivers"].append(["Enginer", "Factory", "Labor"])
        buffer = io.BytesIO()
        workbook.save(buffer)
        _, errors = parse_workbook(buffer.getvalue())
        self.assertTrue(any("Ratios: unknown job family 'Enginer'" in error for error in errors), errors)
        self.assertTrue(any("Drivers: unknown job family 'Enginer'" in error for error in errors), errors)


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Engineer: 10 in-house. Quarries Skilled Labor: 40 in-house + 20 outsourced = the driver.
        cls.processed = process_workbook(io.BytesIO(_payroll_bytes()))

    def _engineer(self, **settings):
        data, _ = prepare_model_data(self.processed, OptimizationSettings(**settings))
        return data.set_index("Job Family").loc["Engineer"]

    def test_the_ratio_sets_the_minimum_and_the_risk_factor_how_far_contractors_cover_it(self):
        engineer = self._engineer(**ENGINEER_RULES)
        self.assertEqual(int(engineer["Driver Value"]), 60)
        self.assertEqual(engineer["Maximum Ratio"], "1:10")
        self.assertEqual(int(engineer["Minimum Headcount Needed"]), 6)
        # Risk 25%: a contractor counts as 0.75, so up to (10 - 6) / 0.25 = 16, capped at 10.
        self.assertEqual(int(engineer["Outsourced v1"]), 10)
        # Risk 100%: contractors count for nothing, so 6 stay in-house and 4 may go.
        self.assertEqual(int(self._engineer(**ENGINEER_RULES, risk_factor=1.0)["Outsourced v1"]), 4)

    def test_without_a_ratio_a_partially_outsourceable_family_keeps_todays_mix(self):
        engineer = self._engineer(outsourceability_overrides={"Engineer": "Partially Outsourceable"})
        self.assertEqual(int(engineer["Minimum Headcount Needed"]), 10)
        self.assertEqual(int(engineer["Outsourced v1"]), 0)


if __name__ == "__main__":
    unittest.main()


class MaxOutsourcedShareTests(unittest.TestCase):
    """Job Families sheet, Max Outsourced Share: the most of a Partially Outsourceable family's
    headcount that may be outsourced."""

    @classmethod
    def setUpClass(cls):
        # Engineer: 10 Saudis in-house, nobody outsourced. Quarries Foreman: 5 in-house + 2
        # outsourced, built-in ratio and drivers.
        cls.processed = process_workbook(io.BytesIO(_payroll_bytes()))

    def _run(self, **settings):
        from manpower_app.service import run_optimization

        payload = run_optimization(self.processed, OptimizationSettings(**settings))
        return payload, payload["data"].set_index("Job Family")

    def test_without_a_ratio_the_share_sets_the_limit(self):
        _, data = self._run(
            outsourceability_overrides={"Engineer": "Partially Outsourceable"},
            max_outsourced_share_overrides={"Engineer": 0.4},
        )
        engineer = data.loc["Engineer"]
        self.assertEqual(int(engineer["Outsourced v1"]), 4)
        self.assertEqual(int(engineer["Minimum Headcount Needed"]), 6)
        # Outsourcing is the cheaper option here, so the model uses the whole share and no more.
        self.assertEqual(int(engineer["Optimized Outsourced"]), 4)

    def test_with_a_ratio_both_limits_apply(self):
        _, data = self._run(**ENGINEER_RULES, max_outsourced_share_overrides={"Engineer": 0.3})
        # The ratio alone allows all 10 (risk 25%); the share caps it at 3.
        self.assertEqual(int(data.loc["Engineer", "Outsourced v1"]), 3)
        self.assertLessEqual(int(data.loc["Engineer", "Optimized Outsourced"]), 3)

    def test_a_share_below_todays_outsourcing_brings_people_in_house(self):
        _, data = self._run(max_outsourced_share_overrides={"Quarries Foreman": 0.1})
        self.assertEqual(int(data.loc["Quarries Foreman", "Current Outsourced Count"]), 2)
        self.assertEqual(int(data.loc["Quarries Foreman", "Optimized Outsourced"]), 0)

    def test_the_share_is_ignored_for_other_outsourceability_types(self):
        not_outsourceable = {"Engineer": "Not Outsourceable"}
        _, with_share = self._run(
            outsourceability_overrides=not_outsourceable,
            max_outsourced_share_overrides={"Skilled Labor": 0.1, "Engineer": 0.5},
        )
        _, without = self._run(outsourceability_overrides=not_outsourceable)
        for family in ("Skilled Labor", "Engineer"):
            self.assertEqual(
                int(with_share.loc[family, "Optimized Outsourced"]), int(without.loc[family, "Optimized Outsourced"])
            )

    def test_head_office_families_keep_both_limits(self):
        from manpower_app.optimization import max_outsourced_allowed
        from manpower_app.rules import HQ_FIXED_INHOUSE_FAMILIES

        row = {
            "Job Family": sorted(HQ_FIXED_INHOUSE_FAMILIES)[0],
            "Outsourceability Type": "Partially Outsourceable",
            "Current Headcount": 10,
            "HQ Inhouse Count": 2,
            "Max Outsourced Share": 0.5,
        }
        self.assertEqual(max_outsourced_allowed(row), 5)
        self.assertEqual(max_outsourced_allowed({**row, "Max Outsourced Share": 0.9}), 8)

    def test_the_summary_lists_the_shares(self):
        payload, _ = self._run(
            outsourceability_overrides={"Engineer": "Partially Outsourceable"},
            max_outsourced_share_overrides={"Engineer": 0.4},
        )
        summary = dict(zip(payload["summary_data"]["Metric"], payload["summary_data"]["Value"]))
        self.assertEqual(summary["Max Outsourced Share - Engineer (%)"], "40")


class MaxOutsourcedShareConfigurationTests(unittest.TestCase):
    def _workbook_with(self, rows):
        import openpyxl

        config = BUConfigurationPayload(outsourceability_overrides={"Engineer": "Partially Outsourceable"})
        workbook = openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", config)))
        sheet = workbook["Job Families"]
        for row in rows:
            sheet.append(row)
        buffer = io.BytesIO()
        workbook.save(buffer)
        return parse_workbook(buffer.getvalue())

    def test_the_share_round_trips_through_the_configuration_excel(self):
        config = BUConfigurationPayload(
            outsourceability_overrides={"Engineer": "Partially Outsourceable"},
            max_outsourced_share={"Engineer": 0.4},
        )
        parsed, errors = parse_workbook(build_workbook("MGIC", "MGIC", config))
        self.assertEqual(errors, [])
        self.assertAlmostEqual(parsed.max_outsourced_share["Engineer"], 0.4)
        self.assertEqual(BUConfigurationPayload.from_dict(parsed.to_dict()).max_outsourced_share, {"Engineer": 0.4})

    def test_forty_percent_can_be_typed_three_ways(self):
        for value in ("40%", 40, 0.4):
            parsed, errors = self._workbook_with([["Head Office", "Engineer", "Engineer", "Partially Outsourceable", value]])
            self.assertEqual(errors, [], value)
            self.assertAlmostEqual(parsed.max_outsourced_share["Engineer"], 0.4)

    def test_a_share_on_a_family_that_is_not_partially_outsourceable_is_reported(self):
        _, errors = self._workbook_with([["Quarries", "Skilled Labor", "Skilled Labor", "Fully Outsourceable", "50%"]])
        self.assertTrue(any("'Skilled Labor' has a max outsourced share but is Fully Outsourceable" in e for e in errors), errors)

    def test_conflicting_shares_are_reported(self):
        _, errors = self._workbook_with([
            ["Head Office", "Engineer", "Engineer", "Partially Outsourceable", "40%"],
            ["Factory", "Engineer", "Engineer", "Partially Outsourceable", "30%"],
        ])
        self.assertTrue(any("conflicting max outsourced shares" in e for e in errors), errors)

    def test_the_api_rejects_a_share_above_100_percent(self):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app

        client = TestClient(app)
        client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})
        response = client.post("/optimization/run", json={"max_outsourced_share_overrides": {"Engineer": 1.5}})
        self.assertEqual(response.status_code, 422)
