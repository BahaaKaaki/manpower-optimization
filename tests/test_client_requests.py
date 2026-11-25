"""Client requests of 2026-11: generic / future cost columns, configurable Saudization by
job family, the app password, and the payroll template."""

from __future__ import annotations

import io
import os
import unittest
from unittest import mock

import openpyxl
import pandas as pd

from manpower_app.bu_config_io import BUConfigurationPayload, build_workbook, parse_workbook
from manpower_app.costs import (
    EXTRA_COST_TEMPLATE_COLUMNS,
    calculate_inhouse_fully_loaded_employee_cost,
    calculate_outsource_base_employee_cost,
    calculate_outsource_employee_cost,
    detect_extra_cost_columns,
    is_extra_cost_column,
)
from manpower_app.payroll_template import build_payroll_template
from manpower_app.pipeline import REQUIRED_INHOUSE_COLUMNS, REQUIRED_SUBCONTRACTOR_COLUMNS
from manpower_app.service import (
    OptimizationSettings,
    family_saudization_rates_by_name,
    process_workbook,
    resolve_family_saudization_rates,
    run_optimization,
)

INHOUSE_HEADERS = [
    "No", "Location", "Profession", "Nationality", "Total Paid", "Total Unpaid",
    "Basic", "Housing Paid", "Trans Paid", "Medical Paid", "EOS Paid", "Value O.T (SAR)",
]
SUBCONTRACTOR_HEADERS = [
    "No", "Working in", "Profession", "Nationality", "Basic", "Housing Paid", "Trans Paid",
    "Food", "Gosi", "Value O.T (SAR)", "Government Fees", "E.O.S monthly", "Service Margin",
]


def _payroll_bytes(
    *,
    inhouse_extra: dict[str, list] | None = None,
    subcontractor_extra: dict[str, list] | None = None,
    engineer_saudis: int = 10,
    draftsmen: int = 0,
) -> bytes:
    """Engineer (Not Outsourceable, 10 people), Skilled Labor (Fully Outsourceable, 40 in-house
    + 20 outsourced) and Quarries Foreman (Partially Outsourceable, 5 + 2). Extra cost columns
    are appended to each sheet with one value per row, in row order."""
    inhouse_extra = inhouse_extra or {}
    subcontractor_extra = subcontractor_extra or {}
    wb = openpyxl.Workbook()
    inhouse = wb.active
    inhouse.title = "Inhouse"
    inhouse.append(INHOUSE_HEADERS + list(inhouse_extra))
    rows = []
    for i in range(10):
        nationality = "Saudi" if i < engineer_saudis else "non-saudi"
        rows.append([100 + i, "Head Office", "Engineer", nationality, 18000, 0, 14000, 2000, 800, 800, 400, 0])
    for i in range(40):
        rows.append([200 + i, "Quarries", "Skilled Labor", "non-saudi", 4200, 0, 3300, 500, 200, 150, 50, 0])
    for i in range(5):
        rows.append([300 + i, "Quarries", "Foreman", "non-saudi", 6400, 0, 5000, 800, 300, 200, 100, 0])
    for i in range(draftsmen):  # Draftsman: Not Outsourceable, outside the legacy three
        rows.append([500 + i, "Factory", "Draftsman", "non-saudi", 7000, 0, 5500, 900, 300, 200, 100, 0])
    for index, row in enumerate(rows):
        inhouse.append(row + [values[index] for values in inhouse_extra.values()])

    sub = wb.create_sheet("Subcontractor")
    sub.append(SUBCONTRACTOR_HEADERS + list(subcontractor_extra))
    sub_rows = []
    for i in range(20):
        sub_rows.append([400 + i, "Quarries", "Skilled Labor", "non-saudi", 2400, 200, 100, 50, 0, 0, 0, 0, 100])
    for i in range(2):
        sub_rows.append([450 + i, "Quarries", "Foreman", "non-saudi", 4500, 500, 200, 100, 0, 0, 0, 0, 100])
    for index, row in enumerate(sub_rows):
        sub.append(row + [values[index] for values in subcontractor_extra.values()])

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _family_row(processed, family: str) -> pd.Series:
    df = processed.optimization_df
    return df[df["Job Family"] == family].iloc[0]


class ExtraCostColumnTests(unittest.TestCase):
    def test_header_detection_accepts_renamed_and_added_columns(self):
        for header in [
            "Extra Cost 1", "Extra Cost - Levy 2027", "EXTRA_COST_3", "extra cost",
            "ExtraCost5", "Additional Cost: Training", "Future Cost 2", "Generic Cost",
        ]:
            self.assertTrue(is_extra_cost_column(header), header)
        for header in ["Other Paid", "Total Cost", "Cost Center", "Extra", "Costs Extra", "Basic", None]:
            self.assertFalse(is_extra_cost_column(header), header)
        self.assertEqual(
            detect_extra_cost_columns(["No", "Extra Cost 2", "Basic", "Extra Cost - Levy"]),
            ["Extra Cost 2", "Extra Cost - Levy"],
        )

    def test_unit_cost_functions_add_extra_columns(self):
        row = pd.Series({
            "Basic": 1000, "Housing Paid": 200, "Extra Cost 1": 150,
            "Extra Cost - Levy": "1,000", "Extra Cost 3": None, "Extra Cost 4": "n/a",
        })
        extras = ["Extra Cost 1", "Extra Cost - Levy", "Extra Cost 3", "Extra Cost 4"]
        self.assertEqual(calculate_inhouse_fully_loaded_employee_cost(row), 1200)
        self.assertEqual(calculate_inhouse_fully_loaded_employee_cost(row, extra_cost_columns=extras), 2350)
        self.assertEqual(calculate_outsource_base_employee_cost(row, extra_cost_columns=extras), 2350)
        # Outsourced total = base (incl. extras) + default insurance (38) + service margin (0).
        self.assertEqual(calculate_outsource_employee_cost(row, extra_cost_columns=extras), 2388)

    def test_negative_extra_cost_lowers_the_cost(self):
        row = pd.Series({"Basic": 1000, "Extra Cost - Subsidy": -300})
        self.assertEqual(
            calculate_inhouse_fully_loaded_employee_cost(row, extra_cost_columns=["Extra Cost - Subsidy"]),
            700,
        )

    def test_payroll_extra_columns_flow_into_family_costs_and_summary(self):
        n_inhouse, n_sub = 55, 22
        engineer_extra = [100] * 10 + [0] * 45
        levy = [""] * 10 + [40] * 40 + ["TBC"] + [40] * 4  # one unreadable cell counts as 0
        baseline = process_workbook(io.BytesIO(_payroll_bytes()))
        processed = process_workbook(io.BytesIO(_payroll_bytes(
            inhouse_extra={"Extra Cost 1": engineer_extra, "Extra Cost - Levy 2027": levy},
            subcontractor_extra={"Extra Cost 1": [30] * n_sub},
        )))

        def diff(family: str, column: str) -> float:
            return float(_family_row(processed, family)[column]) - float(_family_row(baseline, family)[column])

        self.assertAlmostEqual(diff("Engineer", "Fully Loaded Cost per In-house Employee"), 100)
        self.assertAlmostEqual(diff("Skilled Labor", "Fully Loaded Cost per In-house Employee"), 40)
        self.assertAlmostEqual(diff("Quarries Foreman", "Fully Loaded Cost per In-house Employee"), 32)  # 4 x 40 / 5
        self.assertAlmostEqual(diff("Skilled Labor", "Avg Cost Outsourced"), 30)

        summary = processed.extra_cost_columns
        self.assertEqual([entry["column"] for entry in summary["inhouse"]], ["Extra Cost 1", "Extra Cost - Levy 2027"])
        levy_entry = summary["inhouse"][1]
        self.assertEqual(levy_entry["employees_with_value"], 44)
        self.assertAlmostEqual(levy_entry["monthly_total"], 44 * 40)
        self.assertEqual(levy_entry["non_numeric_cells"], 1)
        self.assertEqual(summary["subcontractor"][0]["monthly_total"], 30 * n_sub)
        self.assertEqual(baseline.extra_cost_columns, {"inhouse": [], "subcontractor": []})
        self.assertEqual(len(engineer_extra), n_inhouse)

    def test_current_payroll_rises_by_exactly_the_extra_costs(self):
        settings = OptimizationSettings(enforce_saudization=False)
        base = run_optimization(process_workbook(io.BytesIO(_payroll_bytes())), settings)
        extra = run_optimization(
            process_workbook(io.BytesIO(_payroll_bytes(
                inhouse_extra={"Extra Cost 1": [50] * 55, "Extra Cost 2": [None] * 55},  # 2 = empty placeholder
                subcontractor_extra={"Extra Cost 1": [10] * 22},
            ))),
            settings,
        )
        self.assertAlmostEqual(
            extra["metadata"]["current_payroll_cost"] - base["metadata"]["current_payroll_cost"],
            50 * 55 + 10 * 22,
            places=4,
        )
        metrics = dict(zip(extra["summary_data"]["Metric"], extra["summary_data"]["Value"]))
        self.assertEqual(metrics["Extra Cost Columns Included - In-house"], "Extra Cost 1")
        self.assertEqual(metrics["Extra Cost Columns Included - Outsourced"], "Extra Cost 1")
        base_metrics = base["summary_data"]["Metric"]
        self.assertFalse(any(metric.startswith("Extra Cost Columns") for metric in base_metrics))


class PayrollTemplateTests(unittest.TestCase):
    def test_template_has_required_columns_and_four_extra_cost_placeholders(self):
        wb = openpyxl.load_workbook(io.BytesIO(build_payroll_template()))
        self.assertEqual(wb.sheetnames, ["README", "Inhouse", "Subcontractor"])
        inhouse = [cell.value for cell in wb["Inhouse"][1]]
        sub = [cell.value for cell in wb["Subcontractor"][1]]
        for column in REQUIRED_INHOUSE_COLUMNS:
            self.assertIn(column, inhouse)
        for column in REQUIRED_SUBCONTRACTOR_COLUMNS:
            self.assertIn(column, sub)
        self.assertEqual(detect_extra_cost_columns(inhouse), list(EXTRA_COST_TEMPLATE_COLUMNS))
        self.assertEqual(detect_extra_cost_columns(sub), list(EXTRA_COST_TEMPLATE_COLUMNS))

    def test_filled_template_uploads_and_counts_extra_costs(self):
        wb = openpyxl.load_workbook(io.BytesIO(build_payroll_template()))
        for sheet, values in (
            ("Inhouse", {"No": 1, "Location": "Head Office", "Profession": "Engineer", "Nationality": "Saudi",
                         "Total Paid": 15000, "Total Unpaid": 0, "Basic": 12000, "Extra Cost 2": 250}),
            ("Subcontractor", {"No": 2, "Working in": "Quarries", "Profession": "Skilled Labor",
                               "Nationality": "non-saudi", "Basic": 2500, "Extra Cost 1": 75}),
        ):
            ws = wb[sheet]
            headers = [cell.value for cell in ws[1]]
            ws.append([values.get(header) for header in headers])
        buffer = io.BytesIO()
        wb.save(buffer)
        processed = process_workbook(io.BytesIO(buffer.getvalue()))
        self.assertEqual(len(processed.extra_cost_columns["inhouse"]), 4)
        totals = {entry["column"]: entry["monthly_total"] for entry in processed.extra_cost_columns["inhouse"]}
        self.assertEqual(totals["Extra Cost 2"], 250)
        sub_totals = {entry["column"]: entry["monthly_total"] for entry in processed.extra_cost_columns["subcontractor"]}
        self.assertEqual(sub_totals["Extra Cost 1"], 75)
        engineer = _family_row(processed, "Engineer")
        self.assertAlmostEqual(float(engineer["Fully Loaded Cost per In-house Employee"]), 12250)


class SaudizationByFamilyConfigTests(unittest.TestCase):
    SHEET = "Saudization by Family"

    def _workbook(self, config: BUConfigurationPayload | None = None):
        return openpyxl.load_workbook(io.BytesIO(build_workbook("MGIC", "MGIC", config or BUConfigurationPayload())))

    @staticmethod
    def _parse(wb) -> tuple[BUConfigurationPayload, list[str]]:
        buffer = io.BytesIO()
        wb.save(buffer)
        return parse_workbook(buffer.getvalue())

    @staticmethod
    def _rows(ws) -> dict[str, tuple]:
        return {row[0]: row for row in ws.iter_rows(min_row=2, values_only=True) if row[0]}

    def test_default_sheet_lists_the_three_legacy_fields_then_every_family_as_no(self):
        ws = self._workbook()[self.SHEET]
        self.assertEqual([cell.value for cell in ws[1]][:3], ["Job Family", "Show in tool", "Minimum Saudization"])
        first_three = [row[:3] for row in ws.iter_rows(min_row=2, max_row=4, values_only=True)]
        self.assertEqual(
            first_three,
            [("Engineer", "Yes", 0.25), ("Representative", "Yes", 0.6), ("Management", "Yes", 0.35)],
        )
        rows = self._rows(ws)
        self.assertEqual(rows["Skilled Labor"][1], "No")
        self.assertEqual(rows["Quarries Foreman"][1], "No")

    def test_parse_round_trip_and_selection_of_more_families(self):
        wb = self._workbook()
        ws = wb[self.SHEET]
        for row in ws.iter_rows(min_row=2):
            family = row[0].value
            if family == "Management":
                row[1].value = "No"
            if family == "Quarries Foreman":
                row[1].value = "yes"
                row[2].value = "15%"
        ws.append(["skilled labor", "Yes", 40])  # name case-insensitive, 40 means 40%
        config, errors = self._parse(wb)
        self.assertEqual(errors, [])
        self.assertEqual(
            config.saudization_families,
            [
                {"family": "Engineer", "rate": 0.25},
                {"family": "Representative", "rate": 0.6},
                {"family": "Quarries Foreman", "rate": 0.15},
                {"family": "Skilled Labor", "rate": 0.4},
            ],
        )
        # Saved configuration -> download -> upload keeps the same list.
        again, errors = self._parse(self._workbook(config))
        self.assertEqual(errors, [])
        self.assertEqual(again.saudization_families, config.saudization_families)

    def test_blank_rate_means_shown_without_a_minimum(self):
        wb = self._workbook()
        wb[self.SHEET].append(["Driver", "Yes", None])
        config, errors = self._parse(wb)
        self.assertEqual(errors, [])
        self.assertIn({"family": "Driver", "rate": 0.0}, config.saudization_families)

    def test_mistakes_are_reported_and_block_the_import(self):
        wb = self._workbook()
        ws = wb[self.SHEET]
        ws.append(["Enginer", "Yes", 0.3])
        ws.append(["Driver", "Maybe", 0.3])
        ws.append(["Technician", "Yes", "abc"])
        ws.append(["Surveyor", "Yes", "150%"])
        ws.append(["Engineer", "Yes", 0.5])  # already listed with 25%
        _, errors = self._parse(wb)
        joined = "\n".join(errors)
        self.assertIn("unknown job family 'Enginer'", joined)
        self.assertIn("must be Yes or No", joined)
        self.assertIn("'Technician' minimum must be a percentage", joined)
        self.assertIn("between 0% and 100%", joined)
        self.assertIn("'Engineer' is listed twice", joined)

    def test_configuration_without_the_sheet_keeps_legacy_behaviour(self):
        payload = BUConfigurationPayload.from_dict({"ratio_overrides": {}})
        self.assertIsNone(payload.saudization_families)
        self.assertIsNone(payload.to_dict()["saudization_families"])
        wb = self._workbook()
        del wb[self.SHEET]
        config, errors = self._parse(wb)
        self.assertEqual(errors, [])
        self.assertIsNone(config.saudization_families)


class FamilySaudizationEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 2 Saudi engineers out of 10; Saudization per family is the only rule in play.
        cls.processed = process_workbook(io.BytesIO(_payroll_bytes(engineer_saudis=2, draftsmen=6)))

    def _run(self, **settings):
        defaults = dict(enforce_saudization=False)
        defaults.update(settings)
        payload = run_optimization(self.processed, OptimizationSettings(**defaults))
        data = payload["data"].set_index("Job Family")
        return payload, data

    def test_legacy_three_fields_still_apply_when_no_list_is_sent(self):
        _, data = self._run()
        self.assertEqual(int(data.loc["Engineer", "Optimized In-house Saudi"]), 3)  # 25% of 10, rounded up

    def test_list_replaces_the_fixed_fields(self):
        _, data = self._run(family_saudization_rates={"Engineer": 0.6})
        self.assertEqual(int(data.loc["Engineer", "Optimized In-house Saudi"]), 6)
        _, data = self._run(family_saudization_rates={})
        # No minimum and today's Saudis aren't protected, so none have to stay (they cost more).
        self.assertEqual(int(data.loc["Engineer", "Optimized In-house Saudi"]), 0)

    def test_any_family_can_get_a_minimum(self):
        # Draftsman had no Saudization field before; 6 non-Saudi draftsmen, not outsourceable.
        _, without = self._run(family_saudization_rates={})
        payload, with_rule = self._run(family_saudization_rates={"Draftsman": 0.5})
        self.assertEqual(int(without.loc["Draftsman", "Optimized In-house Saudi"]), 0)
        self.assertEqual(int(with_rule.loc["Draftsman", "Optimized In-house Saudi"]), 3)
        self.assertEqual(int(with_rule.loc["Draftsman", "Optimized In-house Non Saudi"]), 3)
        audit = payload["audit"].set_index("Job Family")
        self.assertEqual(float(audit.loc["Draftsman", "Profession Saudization Rate"]), 0.5)
        self.assertTrue(bool(audit.loc["Draftsman", "Profession Saudization Met"]))
        metrics = dict(zip(payload["summary_data"]["Metric"], payload["summary_data"]["Value"]))
        self.assertEqual(metrics["Saudization Required - Draftsman (%)"], "50.00")
        self.assertNotIn("Saudization Required - Engineer (%)", metrics)  # list replaced the fixed three

    def test_rate_lookup_is_case_insensitive_and_clamped(self):
        settings = OptimizationSettings(family_saudization_rates={" Skilled  Labor ": 1.7, "Engineer": -1})
        self.assertEqual(resolve_family_saudization_rates(settings), {"skilled labor": 1.0, "engineer": 0.0})
        self.assertEqual(
            family_saudization_rates_by_name(OptimizationSettings()),
            {"Engineer": 0.25, "Representative": 0.6, "Management": 0.35},
        )


class AppPasswordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient

        from manpower_api import auth
        from manpower_api.app import app

        cls.auth = auth
        cls.client = TestClient(app)
        cls.test_hash = auth.hash_password("test-password-123", iterations=1_000)

    def setUp(self):
        self.auth.clear_failed_attempts()
        self.env = mock.patch.dict(os.environ, {self.auth.PASSWORD_HASH_ENV: self.test_hash})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.auth.clear_failed_attempts()

    def test_data_routes_need_a_session_but_health_does_not(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        for path in ("/assumptions", "/assumptions/defaults", "/workbooks/template", "/optimization/results", "/auth/session"):
            self.assertEqual(self.client.get(path).status_code, 401, path)
        self.assertEqual(self.client.post("/optimization/run", json={}).status_code, 401)

    def test_correct_password_returns_a_working_token(self):
        response = self.client.post("/auth/login", json={"password": "test-password-123"})
        self.assertEqual(response.status_code, 200)
        headers = {"Authorization": f"Bearer {response.json()['token']}"}
        self.assertEqual(self.client.get("/auth/session", headers=headers).status_code, 200)
        self.assertEqual(self.client.get("/assumptions/defaults", headers=headers).status_code, 200)
        self.assertEqual(self.client.post("/auth/logout", headers=headers).status_code, 200)
        self.assertEqual(self.client.get("/auth/session", headers=headers).status_code, 401)

    def test_wrong_password_is_refused_and_repeated_failures_lock_login(self):
        for _ in range(self.auth.MAX_FAILED_ATTEMPTS):
            response = self.client.post("/auth/login", json={"password": "nope"})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["detail"], "Incorrect password.")
        locked = self.client.post("/auth/login", json={"password": "test-password-123"})
        self.assertEqual(locked.status_code, 429)
        self.assertIn("Retry-After", locked.headers)

    def test_only_the_hash_is_stored_and_it_verifies(self):
        self.assertTrue(self.auth.verify_password("test-password-123", self.test_hash))
        self.assertFalse(self.auth.verify_password("test-password-12", self.test_hash))
        self.assertFalse(self.auth.verify_password("anything", "not-a-hash"))
        self.assertTrue(self.auth.DEFAULT_PASSWORD_HASH.startswith("pbkdf2_sha256$600000$"))

    def test_upload_response_lists_extra_cost_columns_and_settings_reject_bad_rates(self):
        import json

        from test_optimization import _mgic_bu_configuration_dict

        headers = {"Authorization": f"Bearer {self.auth.issue_token()}"}
        contents = _payroll_bytes(inhouse_extra={"Extra Cost - Levy 2027": [10] * 55})
        response = self.client.post(
            "/workbooks/upload",
            headers=headers,
            files={"file": ("payroll.xlsx", io.BytesIO(contents),
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"bu_configuration": json.dumps(_mgic_bu_configuration_dict())},
        )
        self.assertEqual(response.status_code, 200, response.text)
        families = {family["family_name"]: family for family in response.json()["families"]}
        self.assertEqual((families["Engineer"]["current_inhouse"], families["Engineer"]["current_saudi"]), (10, 10))
        self.assertEqual((families["Skilled Labor"]["current_inhouse"], families["Skilled Labor"]["current_saudi"]), (40, 0))
        extra = response.json()["extra_cost_columns"]
        self.assertEqual(extra["inhouse"][0]["column"], "Extra Cost - Levy 2027")
        self.assertEqual(extra["inhouse"][0]["monthly_total"], 550)
        self.assertEqual(extra["subcontractor"], [])
        bad = self.client.post(
            "/optimization/run", headers=headers, json={"family_saudization_rates": {"Engineer": 1.5}}
        )
        self.assertEqual(bad.status_code, 422)
        good = self.client.post(
            "/optimization/run", headers=headers, json={"family_saudization_rates": {"Quarries Foreman": 0.5}}
        )
        self.assertEqual(good.status_code, 200, good.text)


if __name__ == "__main__":
    unittest.main()
