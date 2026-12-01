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
