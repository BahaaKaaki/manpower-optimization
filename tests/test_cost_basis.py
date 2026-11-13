"""Cost basis view: where each family's costs come from, and the max service charge
(breakeven) before outsourcing stops saving money."""

from __future__ import annotations

import io
import unittest

import openpyxl
import pandas as pd

from manpower_app.service import OptimizationSettings, cost_basis_frame, process_workbook, run_optimization
from test_client_requests import _payroll_bytes


class CostBasisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Engineer: 10 in-house, not outsourceable. Skilled Labor: 40 in-house (4,200 each,
        # all non-Saudi) + 20 outsourced (base 2,750, default insurance 38, charge 100).
        # Quarries Foreman: 5 + 2. Draftsman: 6 in-house, no outsourced staff.
        cls.processed = process_workbook(io.BytesIO(_payroll_bytes(draftsmen=6)))

    def _frame(self, **settings) -> pd.DataFrame:
        payload = run_optimization(self.processed, OptimizationSettings(**settings))
        return cost_basis_frame(payload["data"]).set_index("Job Family")

    def test_max_service_charge_for_an_outsourceable_family(self):
        frame = self._frame()
        labour = frame.loc["Skilled Labor"]
        self.assertEqual(labour["In-house Non-Saudi Cost"], 4200)
        self.assertEqual(labour["Outsourced Cost"], 2750 + 38 + 100)
        self.assertEqual(labour["In-house Cost Source"], "Payroll")
        self.assertEqual(labour["Outsourced Cost Source"], "Payroll")
        self.assertEqual(labour["Service Charge Today"], 100)
        self.assertEqual(labour["Max Service Charge"], 4200 - 2750 - 38)
        self.assertEqual(labour["Service Charge Headroom"], 4200 - 2750 - 38 - 100)

    def test_no_breakeven_where_outsourcing_is_not_allowed_or_costs_are_estimated(self):
        frame = self._frame()
        self.assertTrue(pd.isna(frame.loc["Engineer", "Max Service Charge"]))
        draftsman = frame.loc["Draftsman"]
        self.assertTrue(str(draftsman["Outsourced Cost Source"]).startswith("Estimated:"))
        self.assertTrue(pd.isna(draftsman["Max Service Charge"]))
        self.assertTrue(pd.isna(draftsman["Service Charge Today"]))

    def test_settings_that_replace_the_payroll_cost_are_labelled(self):
        discounted = self._frame(outsource_cost_discount=0.2).loc["Skilled Labor"]
        self.assertIn("Setting: 20% below the in-house non-Saudi cost", discounted["Outsourced Cost Source"])
        self.assertEqual(discounted["Outsourced Cost Used by Model"], 0.8 * 4200)
        negotiated = self._frame(negotiated_rates=True, negotiated_insurance_cost=60, negotiated_service_margin=300)
        labour = negotiated.loc["Skilled Labor"]
        self.assertIn("negotiated insurance and service charge", labour["Outsourced Cost Source"])
        self.assertEqual(labour["Outsourced Cost Used by Model"], 2750 + 60 + 300)
        # The breakeven still reads the payroll, so it doesn't move with the negotiated inputs.
        self.assertEqual(labour["Max Service Charge"], 4200 - 2750 - 38)

    def test_export_has_a_cost_basis_sheet(self):
        payload = run_optimization(self.processed, OptimizationSettings())
        workbook = openpyxl.load_workbook(io.BytesIO(payload["export_bytes"]))
        self.assertIn("Cost Basis", workbook.sheetnames)
        headers = [cell.value for cell in workbook["Cost Basis"][1]]
        for column in ("Job Family", "In-house Non-Saudi Cost", "Max Service Charge", "Service Charge Headroom"):
            self.assertIn(column, headers)


if __name__ == "__main__":
    unittest.main()
