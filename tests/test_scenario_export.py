"""Excel comparison of saved scenarios."""

from __future__ import annotations

import io
import unittest

import openpyxl

from manpower_app.scenario_export import build_comparison_workbook, comparison_frame, headcount_frame


def _scenario(name: str, *, optimized: float, current: float | None, saudi_rate: float = 0.3, mode: str = "current"):
    return {
        "name": name,
        "saved_at": "13/11/2026, 10:00",
        "payroll_file": "payroll.xlsx",
        "mode": mode,
        "summary": {
            "optimized_payroll": optimized,
            "current_payroll_cost": current,
            "optimized_savings": (current - optimized) / current if current else None,
            "saudization_achieved": 31.25,
            "total_saudi_final": 25,
            "total_non_saudi_final": 55,
            "total_outsourced_final": 20,
            "total_employees_final": 100,
            "optimization_status": "Optimal",
        },
        "settings": {
            "enforce_saudization": True,
            "saudization_rate": saudi_rate,
            "family_saudization_rates": {"Engineer": 0.25, "Driver": 0.0},
            "risk_factor": 0.25,
            "protect_current_saudi_percent": 1.0,
            "negotiated_rates": True,
            "negotiated_insurance_cost": 60,
            "negotiated_service_margin": 300,
            "family_protection": {"Skilled Labor": "freeze"},
            "family_risk_factors": {"Quarries Foreman": 0.4},
            "saudi_cost_premium": 1.1,
            "outsource_cost_discount": None,
        },
        "results": [
            {"Job Family": "Engineer", "Saudi Labor": 5, "In-House Non-Saudi Labor": 5, "Outsourced Labor": 0, "Total Cost (SAR)": 180000.4},
            {"Job Family": "Driver", "Saudi Labor": 0, "In-House Non-Saudi Labor": 2, "Outsourced Labor": 8, "Total Cost (SAR)": 42000},
        ],
    }


class ScenarioExportTests(unittest.TestCase):
    def test_comparison_puts_results_and_settings_side_by_side(self):
        frame = comparison_frame([
            _scenario("Today's rules", optimized=900_000, current=1_000_000),
            _scenario("Today's rules", optimized=950_000, current=1_000_000, saudi_rate=0.4),
        ]).set_index("")
        self.assertEqual(list(frame.columns), ["Today's rules", "Today's rules (2)"])
        self.assertEqual(frame.loc["Monthly savings (SAR)", "Today's rules"], 100_000)
        self.assertEqual(frame.loc["Savings rate (%)", "Today's rules (2)"], 5.0)
        self.assertEqual(frame.loc["Overall Saudization rate required", "Today's rules (2)"], "40%")
        self.assertEqual(frame.loc["Saudization minimums by family", "Today's rules"], "Engineer 25%")
        self.assertEqual(frame.loc["Protection by family", "Today's rules"], "Skilled Labor: Freeze")
        self.assertEqual(frame.loc["Risk factors by family", "Today's rules"], "Quarries Foreman 40%")
        self.assertIn("Insurance 60", frame.loc["Negotiated rates", "Today's rules"])

    def test_target_plans_have_no_savings_rows(self):
        frame = comparison_frame([_scenario("2027 plan", optimized=1_200_000, current=None, mode="target")]).set_index("")
        self.assertEqual(frame.loc["Mode", "2027 plan"], "Target manpower plan")
        self.assertIsNone(frame.loc["Monthly savings (SAR)", "2027 plan"])

    def test_headcount_by_family(self):
        frame = headcount_frame([_scenario("A", optimized=1, current=2), _scenario("B", optimized=1, current=2)])
        self.assertEqual(list(frame["Job Family"]), ["Engineer", "Driver"])
        self.assertEqual(int(frame.loc[1, "B - Outsourced"]), 8)
        self.assertEqual(int(frame.loc[0, "A - Monthly cost (SAR)"]), 180000)

    def test_workbook_sheets(self):
        workbook = openpyxl.load_workbook(io.BytesIO(build_comparison_workbook([
            _scenario("A", optimized=1, current=2), _scenario("B", optimized=1, current=2),
        ])))
        self.assertEqual(workbook.sheetnames, ["Comparison", "Headcount by Family"])

    def test_api_export(self):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app

        client = TestClient(app)
        headers = {"Authorization": f"Bearer {auth.issue_token()}"}
        ok = client.post("/scenarios/export", headers=headers,
                         json={"scenarios": [_scenario("A", optimized=1, current=2), _scenario("B", optimized=1, current=2)]})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertIn("spreadsheetml", ok.headers["content-type"])
        self.assertEqual(client.post("/scenarios/export", headers=headers, json={"scenarios": []}).status_code, 422)
        too_many = [_scenario(str(i), optimized=1, current=2) for i in range(9)]
        self.assertEqual(client.post("/scenarios/export", headers=headers, json={"scenarios": too_many}).status_code, 422)
        self.assertEqual(client.post("/scenarios/export", json={"scenarios": too_many[:2]}).status_code, 401)


if __name__ == "__main__":
    unittest.main()
