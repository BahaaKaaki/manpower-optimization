"""Per-family protection (Keep in-house / Keep Saudis / Freeze) and risk factor, set in the
BU configuration's "Protection and Risk" sheet."""

from __future__ import annotations

import io
import unittest

import openpyxl

from manpower_app.bu_config_io import BUConfigurationPayload, build_workbook, parse_workbook
from manpower_app.service import OptimizationSettings, process_workbook, run_optimization
from test_client_requests import _payroll_bytes

SHEET = "Protection and Risk"


class ProtectionSheetTests(unittest.TestCase):
    def _workbook(self, config: BUConfigurationPayload | None = None):
        return openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", config or BUConfigurationPayload())))

    @staticmethod
    def _parse(wb):
        buffer = io.BytesIO()
        wb.save(buffer)
        return parse_workbook(buffer.getvalue())

    def test_every_family_is_listed_with_no_rule(self):
        ws = self._workbook()[SHEET]
        self.assertEqual([cell.value for cell in ws[1]][:3], ["Job Family", "Protection", "Risk Factor"])
        rows = {row[0]: row for row in ws.iter_rows(min_row=2, values_only=True) if row[0]}
        self.assertEqual(rows["Engineer"][1:3], ("None", None))
        config, errors = self._parse(self._workbook())
        self.assertEqual(errors, [])
        self.assertEqual((config.family_protection, config.family_risk_factors), ({}, {}))

    def test_rules_round_trip(self):
        wb = self._workbook()
        for row in wb[SHEET].iter_rows(min_row=2):
            if row[0].value == "Engineer":
                row[1].value = "keep saudis"
            elif row[0].value == "Skilled Labor":
                row[1].value = "Freeze"
            elif row[0].value == "Quarries Foreman":
                row[2].value = "40%"
        config, errors = self._parse(wb)
        self.assertEqual(errors, [])
        self.assertEqual(config.family_protection, {"Engineer": "keep_saudis", "Skilled Labor": "freeze"})
        self.assertEqual(config.family_risk_factors, {"Quarries Foreman": 0.4})
        again, errors = self._parse(self._workbook(config))
        self.assertEqual(errors, [])
        self.assertEqual(again.family_protection, config.family_protection)
        self.assertEqual(again.family_risk_factors, config.family_risk_factors)
        self.assertEqual(BUConfigurationPayload.from_dict(config.to_dict()).family_protection, config.family_protection)

    def test_mistakes_are_reported(self):
        wb = self._workbook()
        ws = wb[SHEET]
        ws.append(["Enginer", "Freeze", None])
        ws.append(["Driver", "Lock", None])
        ws.append(["Surveyor", "None", "120%"])
        _, errors = self._parse(wb)
        joined = "\n".join(errors)
        self.assertIn("unknown job family 'Enginer'", joined)
        self.assertIn("must be None, Keep in-house, Keep Saudis or Freeze", joined)
        self.assertIn("'Surveyor' risk factor", joined)


class FamilyRuleEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Engineer 10 (2 Saudi), Skilled Labor 40 in-house + 20 outsourced, Quarries Foreman 5 + 2.
        cls.processed = process_workbook(io.BytesIO(_payroll_bytes(engineer_saudis=2)))

    def _run(self, **settings):
        base = dict(
            enforce_saudization=False,
            protect_current_saudi_percent=0.0,
            can_reduce_current_saudi=True,
            family_saudization_rates={},
        )
        base.update(settings)
        payload = run_optimization(self.processed, OptimizationSettings(**base))
        return payload, payload["data"].set_index("Job Family")

    def _mix(self, data, family):
        row = data.loc[family]
        return (
            int(row["Optimized In-house Saudi"]),
            int(row["Optimized In-house Non Saudi"]),
            int(row["Optimized Outsourced"]),
        )

    def test_keep_saudis_holds_todays_saudis(self):
        _, free = self._run()
        _, kept = self._run(family_protection={"Engineer": "keep_saudis"})
        self.assertEqual(self._mix(free, "Engineer")[0], 0)  # cheaper non-Saudis replace them
        self.assertEqual(self._mix(kept, "Engineer")[0], 2)

    def test_keep_inhouse_stops_outsourcing_below_todays_inhouse(self):
        _, free = self._run()
        _, kept = self._run(family_protection={"Skilled Labor": "keep_inhouse"})
        self.assertEqual(self._mix(free, "Skilled Labor")[2], 60)  # all outsourced when free
        saudi, non_saudi, outsourced = self._mix(kept, "Skilled Labor")
        self.assertEqual(saudi + non_saudi, 40)
        self.assertEqual(outsourced, 20)

    def test_freeze_keeps_todays_mix(self):
        payload, frozen = self._run(family_protection={"Skilled Labor": "freeze", "Engineer": "freeze"})
        self.assertEqual(self._mix(frozen, "Skilled Labor"), (0, 40, 20))
        self.assertEqual(self._mix(frozen, "Engineer"), (2, 8, 0))
        audit = payload["audit"].set_index("Job Family")
        self.assertEqual(audit.loc["Skilled Labor", "Family Protection"], "Freeze")
        self.assertEqual(audit.loc["Quarries Foreman", "Family Protection"], "None")
        metrics = dict(zip(payload["summary_data"]["Metric"], payload["summary_data"]["Value"]))
        self.assertEqual(metrics["Protection - Skilled Labor"], "Freeze")

    def test_family_risk_factor_replaces_the_overall_one(self):
        payload, data = self._run(risk_factor=0.25, family_risk_factors={"Quarries Foreman": 1.0})
        self.assertEqual(float(data.loc["Quarries Foreman", "Risk Factor"]), 1.0)
        self.assertEqual(float(data.loc["Skilled Labor", "Risk Factor"]), 0.25)
        audit = payload["audit"].set_index("Job Family")
        self.assertEqual(float(audit.loc["Quarries Foreman", "Risk Factor"]), 1.0)
        self.assertTrue(bool(audit.loc["Quarries Foreman", "Risk-Adjusted Minimum Met"]))
        metrics = dict(zip(payload["summary_data"]["Metric"], payload["summary_data"]["Value"]))
        self.assertEqual(metrics["Risk Factor - Quarries Foreman"], "1.00")
        # With outsourced foremen counting as nothing, at least the minimum stays in-house.
        minimum = int(data.loc["Quarries Foreman", "Minimum Headcount Needed"])
        saudi, non_saudi, _ = self._mix(data, "Quarries Foreman")
        self.assertGreaterEqual(saudi + non_saudi, minimum)

    def test_api_validates_the_rules(self):
        import json

        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app
        from test_optimization import _mgic_bu_configuration_dict

        client = TestClient(app)
        client.headers.update({"Authorization": f"Bearer {auth.issue_token()}"})
        upload = client.post(
            "/workbooks/upload",
            files={"file": ("payroll.xlsx", io.BytesIO(_payroll_bytes()),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"bu_configuration": json.dumps(_mgic_bu_configuration_dict())},
        )
        self.assertEqual(upload.status_code, 200, upload.text)
        self.assertEqual(client.post("/optimization/run", json={"family_protection": {"Engineer": "lock"}}).status_code, 422)
        self.assertEqual(client.post("/optimization/run", json={"family_risk_factors": {"Engineer": 2}}).status_code, 422)
        ok = client.post(
            "/optimization/run",
            json={"family_protection": {"Skilled Labor": "freeze"}, "family_risk_factors": {"Quarries Foreman": 0.5}},
        )
        self.assertEqual(ok.status_code, 200, ok.text)


if __name__ == "__main__":
    unittest.main()
