"""The "Use each family's payroll costs" switch: each family's own payroll Saudi / non-Saudi
cost ratio replaces the Saudi premium; families without both keep the premium."""

from __future__ import annotations

import io
import unittest

import openpyxl

from manpower_app.service import (
    SAUDI_COST_FROM_PAYROLL,
    SAUDI_COST_FROM_PREMIUM,
    SAUDI_COST_ESTIMATED,
    SAUDI_COST_FROM_NON_SAUDI_SAVING,
    SAUDI_COST_PREMIUM_FALLBACK,
    OptimizationSettings,
    process_workbook,
    run_optimization,
)
from test_client_requests import _payroll_bytes
from test_family_changes import _payroll


def _summary(payload) -> dict:
    sheet = openpyxl.load_workbook(io.BytesIO(payload["export_bytes"]))["Summary"]
    return {metric: value for metric, value in sheet.iter_rows(min_row=2, values_only=True)}


def _saudis_cheaper() -> bytes:
    """Skilled labourers: 30 in-house non-Saudis at 6,000 and 10 Saudis at 4,500 (ratio 0.75),
    plus 20 outsourced."""
    return _payroll(
        [[i, "Quarries", "Skilled Labor", "Egyptian", 6000, 0, 6000] for i in range(30)]
        + [[50 + i, "Quarries", "Skilled Labor", "Saudi", 4500, 0, 4500] for i in range(10)],
        [[100 + i, "Quarries", "Skilled Labor", "Bangladeshi", 3000, 100, "Arco"] for i in range(20)],
    )


class SaudisCheaperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        processed = process_workbook(io.BytesIO(_saudis_cheaper()))
        cls.off = run_optimization(processed, OptimizationSettings())
        cls.on = run_optimization(processed, OptimizationSettings(use_payroll_saudi_costs=True))

    def _row(self, payload):
        return payload["data"].set_index("Job Family").loc["Skilled Labor"]

    def test_switch_uses_the_payroll_ratio_even_below_one(self):
        row = self._row(self.on)
        self.assertEqual(row["Saudi Cost Source"], SAUDI_COST_FROM_PAYROLL)
        self.assertAlmostEqual(float(row["Saudi Premium Used"]), 0.75)
        self.assertAlmostEqual(float(row["Fully Loaded Cost per In-house Saudi Employee"]), 4500, places=2)
        self.assertAlmostEqual(float(row["Fully Loaded Cost per In-house Non-Saudi Employee"]), 6000, places=2)

    def test_switch_off_keeps_the_premium(self):
        row = self._row(self.off)
        self.assertEqual(row["Saudi Cost Source"], SAUDI_COST_FROM_PREMIUM)
        self.assertAlmostEqual(float(row["Saudi Premium Used"]), 1.20)
        saudi = float(row["Fully Loaded Cost per In-house Saudi Employee"])
        non_saudi = float(row["Fully Loaded Cost per In-house Non-Saudi Employee"])
        self.assertAlmostEqual(saudi / non_saudi, 1.20, places=6)

    def test_the_family_inhouse_total_is_the_same_either_way(self):
        for payload in (self.off, self.on):
            row = self._row(payload)
            split_total = (
                float(row["Fully Loaded Cost per In-house Saudi Employee"]) * 10
                + float(row["Fully Loaded Cost per In-house Non-Saudi Employee"]) * 30
            )
            self.assertAlmostEqual(split_total, 30 * 6000 + 10 * 4500, places=2)

    def test_export_shows_the_basis_and_the_figure_used(self):
        self.assertEqual(
            _summary(self.on)["Saudi / Non-Saudi Cost Basis"],
            "Payroll costs per family (the premium where a family has no Saudis, the non-Saudi saving "
            "where it has no non-Saudis)",
        )
        self.assertEqual(_summary(self.off)["Saudi / Non-Saudi Cost Basis"], "Saudi premium for every family")
        changes = self.on["family_changes"].set_index("Job Family").loc["Skilled Labor"]
        self.assertEqual(float(changes["Saudi Labor Fully Loaded Cost Premium Used (%)"]), -25.0)
        self.assertEqual(changes["Saudi Cost Source"], SAUDI_COST_FROM_PAYROLL)
        self.assertEqual(float(changes["Payroll Saudi / Non-Saudi Cost"]), 0.75)


class FallbackTests(unittest.TestCase):
    def test_families_without_both_keep_the_premium(self):
        processed = process_workbook(io.BytesIO(_payroll_bytes(engineer_saudis=2)))
        payload = run_optimization(
            processed, OptimizationSettings(use_payroll_saudi_costs=True, saudi_cost_premium=1.3)
        )
        data = payload["data"]
        self.assertFalse(data.empty)
        for _, row in data.iterrows():
            saudis = row["Current Total In-house Saudi"] > 0
            non_saudis = row["Current In-House Non-Saudi Count"] > 0
            if saudis and non_saudis:
                self.assertEqual(row["Saudi Cost Source"], SAUDI_COST_FROM_PAYROLL, row["Job Family"])
            elif saudis:
                # Only Saudis in-house: the non-Saudi saving (20%) gives the non-Saudi cost.
                self.assertEqual(row["Saudi Cost Source"], SAUDI_COST_FROM_NON_SAUDI_SAVING, row["Job Family"])
                self.assertAlmostEqual(float(row["Saudi Premium Used"]), 1 / 0.8)
            elif non_saudis:
                self.assertEqual(row["Saudi Cost Source"], SAUDI_COST_PREMIUM_FALLBACK, row["Job Family"])
                self.assertAlmostEqual(float(row["Saudi Premium Used"]), 1.3)
            else:
                self.assertEqual(row["Saudi Cost Source"], SAUDI_COST_ESTIMATED, row["Job Family"])

    def test_api_accepts_the_switch(self):
        from manpower_api.app import OptimizationSettingsRequest

        self.assertFalse(OptimizationSettingsRequest().use_payroll_saudi_costs)
        self.assertTrue(OptimizationSettingsRequest(use_payroll_saudi_costs=True).to_settings().use_payroll_saudi_costs)


if __name__ == "__main__":
    unittest.main()
