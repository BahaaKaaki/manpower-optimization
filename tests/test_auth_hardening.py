"""Per-computer login lockout, proxy-aware client address, in-app password change, hidden API docs."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient
from starlette.requests import Request

from manpower_api import auth
from manpower_api.app import app


def _request(*, client_host: str = "10.0.0.5", forwarded: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "method": "POST", "path": "/auth/login", "headers": headers,
                    "client": (client_host, 50000), "query_string": b""})


class LockoutTests(unittest.TestCase):
    def setUp(self):
        auth.clear_failed_attempts()

    def tearDown(self):
        auth.clear_failed_attempts()

    def test_wrong_guesses_lock_only_that_computer(self):
        for _ in range(auth.MAX_FAILED_ATTEMPTS):
            auth.record_failed_attempt("10.0.0.5", now=100.0)
        self.assertGreater(auth.seconds_until_retry("10.0.0.5", now=101.0), 0)
        self.assertEqual(auth.seconds_until_retry("10.0.0.6", now=101.0), 0)
        # The window slides: five minutes later the computer may try again.
        self.assertEqual(auth.seconds_until_retry("10.0.0.5", now=100.0 + auth.FAILED_ATTEMPT_WINDOW_SECONDS + 1), 0)

    def test_guessing_from_many_computers_hits_the_global_ceiling(self):
        for index in range(auth.GLOBAL_MAX_FAILED_ATTEMPTS):
            auth.record_failed_attempt(f"10.0.1.{index}", now=200.0)
        self.assertGreater(auth.seconds_until_retry("10.9.9.9", now=201.0), 0)

    def test_signing_in_clears_only_that_computers_failures(self):
        for _ in range(auth.MAX_FAILED_ATTEMPTS):
            auth.record_failed_attempt("a", now=300.0)
            auth.record_failed_attempt("b", now=300.0)
        auth.clear_failed_attempts("a")
        self.assertEqual(auth.seconds_until_retry("a", now=301.0), 0)
        self.assertGreater(auth.seconds_until_retry("b", now=301.0), 0)


class ClientAddressTests(unittest.TestCase):
    def test_direct_connection_uses_the_socket_address(self):
        with mock.patch.dict(os.environ, {auth.TRUST_PROXY_ENV: ""}):
            self.assertEqual(auth.client_key(_request(forwarded="1.1.1.1")), "10.0.0.5")

    def test_trusted_proxy_uses_the_last_forwarded_hop(self):
        with mock.patch.dict(os.environ, {auth.TRUST_PROXY_ENV: "1"}):
            # A client can forge earlier hops; the last one was added by the proxy.
            self.assertEqual(auth.client_key(_request(forwarded="6.6.6.6, 2.2.2.2:443")), "2.2.2.2")
            self.assertEqual(auth.client_key(_request(forwarded="[2001:db8::1]:443")), "2001:db8::1")
            self.assertEqual(auth.client_key(_request()), "10.0.0.5")


class ChangePasswordTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {auth.DATA_DIR_ENV: self.folder.name})
        self.env.start()
        self.saved_hash_env = os.environ.pop(auth.PASSWORD_HASH_ENV, None)
        self.default = mock.patch.object(auth, "DEFAULT_PASSWORD_HASH", auth.hash_password("installer-pass-1", iterations=1000))
        self.default.start()
        auth.clear_failed_attempts()

    def tearDown(self):
        self.default.stop()
        if self.saved_hash_env is not None:
            os.environ[auth.PASSWORD_HASH_ENV] = self.saved_hash_env
        self.env.stop()
        self.folder.cleanup()
        auth.clear_failed_attempts()

    def test_change_writes_a_hash_to_the_data_folder_and_takes_over(self):
        self.assertEqual(auth.password_source(), "default")
        auth.change_password("installer-pass-1", "a-brand-new-secret")
        stored = Path(self.folder.name, auth.PASSWORD_FILE_NAME).read_text(encoding="ascii")
        self.assertTrue(stored.startswith("pbkdf2_sha256$"))
        self.assertNotIn("a-brand-new-secret", stored)
        self.assertEqual(auth.password_source(), "stored")
        self.assertTrue(auth.verify_password("a-brand-new-secret"))
        self.assertFalse(auth.verify_password("installer-pass-1"))

    def test_bad_requests_are_refused(self):
        with self.assertRaises(auth.WrongPassword):
            auth.change_password("not-the-password", "a-brand-new-secret")
        with self.assertRaises(ValueError):
            auth.change_password("installer-pass-1", "short")
        with self.assertRaises(ValueError):
            auth.change_password("installer-pass-1", "installer-pass-1")
        self.assertEqual(auth.password_source(), "default")

    def test_server_managed_password_cannot_be_changed_in_the_app(self):
        with mock.patch.dict(os.environ, {auth.PASSWORD_HASH_ENV: auth.hash_password("server-pass-123", iterations=1000)}):
            self.assertEqual(auth.password_source(), "environment")
            with self.assertRaises(auth.PasswordManagedByServer):
                auth.change_password("server-pass-123", "a-brand-new-secret")

    def test_change_over_http_signs_out_other_sessions(self):
        client = TestClient(app)
        mine, other = auth.issue_token(), auth.issue_token()
        headers = {"Authorization": f"Bearer {mine}"}
        session = client.get("/auth/session", headers=headers)
        self.assertEqual(session.json()["can_change_password"], True)
        wrong = client.post("/auth/change-password", headers=headers,
                            json={"current_password": "nope", "new_password": "a-brand-new-secret"})
        self.assertEqual(wrong.status_code, 400)  # not 401: the session itself is fine
        changed = client.post("/auth/change-password", headers=headers,
                              json={"current_password": "installer-pass-1", "new_password": "a-brand-new-secret"})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertTrue(auth.is_valid_token(mine))
        self.assertFalse(auth.is_valid_token(other))
        self.assertEqual(client.post("/auth/login", json={"password": "a-brand-new-secret"}).status_code, 200)

    def test_http_reports_server_managed_passwords(self):
        client = TestClient(app)
        headers = {"Authorization": f"Bearer {auth.issue_token()}"}
        with mock.patch.dict(os.environ, {auth.PASSWORD_HASH_ENV: auth.hash_password("server-pass-123", iterations=1000)}):
            self.assertEqual(client.get("/auth/session", headers=headers).json()["can_change_password"], False)
            response = client.post("/auth/change-password", headers=headers,
                                   json={"current_password": "server-pass-123", "new_password": "a-brand-new-secret"})
            self.assertEqual(response.status_code, 409)


class ApiDocsTests(unittest.TestCase):
    def test_docs_are_off_by_default(self):
        client = TestClient(app)
        for path in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(client.get(path).status_code, 404, path)


if __name__ == "__main__":
    unittest.main()
