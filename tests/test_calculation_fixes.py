"""Calculation fixes: insurance header, solver rounding, driver pairs, nationality spellings."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

import pandas as pd

from manpower_app.costs import calculate_outsource_employee_cost
from manpower_app.optimization import _solver_count
from manpower_app.ratios import calculate_driver_values
from manpower_app.utils import is_saudi_nationality


class InsuranceHeaderTests(unittest.TestCase):
    """CPC's ERP export names the column plain "Insurance"."""

    def _cost(self, **cells) -> float:
        row = pd.Series({"Basic": 2000, "Service Margin": 100, **cells})
        return calculate_outsource_employee_cost(row, service_fee_column="Service Margin")

    def test_insurance_column_value_is_used(self):
        self.assertEqual(self._cost(Insurance=120), 2000 + 120 + 100)

    def test_blank_zero_or_class_insurance_falls_back_to_the_default(self):
        from manpower_app.costs import outsource_insurance

        self.assertEqual(self._cost(Insurance=None), 2000 + 38 + 100)
        self.assertEqual(self._cost(Insurance=0), 2000 + 38 + 100)
        # No supplier gets a figure from the code: supplier amounts live in the configuration.
        self.assertEqual(self._cost(Insurance=0, Sponser="Arco"), 2000 + 38 + 100)
        self.assertEqual(outsource_insurance(pd.Series({"Insurance": "C"}), default_insurance=45), 45)

    def test_older_header_names_still_work(self):
        self.assertEqual(self._cost(**{"Insurance Costs": 75}), 2000 + 75 + 100)
        self.assertEqual(self._cost(**{"Medical Insurance": 60}), 2000 + 60 + 100)


class SolverRoundingTests(unittest.TestCase):
    def test_near_integer_solver_values_round_instead_of_truncating(self):
        self.assertEqual(_solver_count(SimpleNamespace(varValue=2.9999999)), 3)
        self.assertEqual(_solver_count(SimpleNamespace(varValue=3.0000001)), 3)
        self.assertEqual(_solver_count(SimpleNamespace(varValue=1e-9)), 0)
        self.assertEqual(_solver_count(SimpleNamespace(varValue=-1e-9)), 0)
        self.assertEqual(_solver_count(SimpleNamespace(varValue=None)), 0)


class DriverPairMatchingTests(unittest.TestCase):
    @staticmethod
    def _workforce() -> pd.DataFrame:
        rows = (
            [("Quarries", "Welder")] * 2
            + [("Factory", "Operator")] * 3
            + [("Quarries", "Operator")] * 5
            + [("Factory", "Welder")] * 7
        )
        return pd.DataFrame(
            [{"Activity_Standardized": a, "Profession_Standardized": p, "Job_Family": p} for a, p in rows]
        )

    def _driver(self, entries) -> int:
        values = calculate_driver_values(self._workforce(), driver_overrides={"Quarries Foreman": entries})
        return values["Quarries Foreman"]

    def test_each_row_is_matched_as_a_pair_not_a_cross_product(self):
        entries = [
            {"activity": "Quarries", "profession": "Welder"},
            {"activity": "Factory", "profession": "Operator"},
        ]
        self.assertEqual(self._driver(entries), 2 + 3)  # not 17: no Quarries Operators, no Factory Welders

    def test_blank_activity_or_profession_means_any(self):
        self.assertEqual(self._driver([{"activity": "Quarries", "profession": ""}]), 2 + 5)
        self.assertEqual(self._driver([{"activity": "", "profession": "Welder"}]), 2 + 7)
        self.assertEqual(self._driver([{"activity": "", "profession": ""}]), 0)

    def test_overlapping_entries_do_not_double_count(self):
        entries = [
            {"activity": "Quarries", "profession": ""},
            {"activity": "Quarries", "profession": "Welder"},
        ]
        self.assertEqual(self._driver(entries), 7)


class NationalityTests(unittest.TestCase):
    def test_saudi_spellings(self):
        for value in ["Saudi", "SAUDI", " saudi ", "Saudi Arabian", "saudi  arabia", "KSA", "k.s.a", "سعودي", "سعودية"]:
            self.assertTrue(is_saudi_nationality(value), value)

    def test_everything_else_is_non_saudi(self):
        for value in ["NON-SAUDI", "Non Saudi", "Egyptian", "Indian", "", None, float("nan"), "Saudi?"]:
            self.assertFalse(is_saudi_nationality(value), value)


if __name__ == "__main__":
    unittest.main()
