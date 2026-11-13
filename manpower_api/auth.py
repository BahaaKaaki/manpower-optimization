"""App password: the launch screen sends it once, the API answers data requests only with
the session token it gets back.

Only a salted PBKDF2 hash of the password lives in the code. To change the password, run
``python scripts/set_app_password.py`` and either paste the printed hash into
``DEFAULT_PASSWORD_HASH`` (desktop builds) or set it as the ``MANPOWER_PASSWORD_HASH``
environment variable (web / Docker deployments, no rebuild needed).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import deque

from fastapi import HTTPException, Request

# Format: pbkdf2_sha256$<iterations>$<salt base64>$<hash base64>
DEFAULT_PASSWORD_HASH = (
    "pbkdf2_sha256$600000$ZxVIY+6JVtx491xsXBHE5A==$TONnom4ljZmWoipNGTal81BbEk6UZDwiBdEwU/dHquo="
)
PASSWORD_HASH_ENV = "MANPOWER_PASSWORD_HASH"

SESSION_TTL_SECONDS = 12 * 60 * 60
MAX_FAILED_ATTEMPTS = 5
FAILED_ATTEMPT_WINDOW_SECONDS = 5 * 60

# Paths that work without a session: the health probe the app polls while the engine
# starts, and the login itself. Everything else (every data endpoint) needs a token.
PUBLIC_PATHS = frozenset({"/health", "/auth/login"})

_lock = threading.Lock()
_sessions: dict[str, float] = {}
_failed_attempts: deque[float] = deque()


def hash_password(password: str, *, iterations: int = 600_000, salt: bytes | None = None) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    encode = lambda raw: base64.b64encode(raw).decode("ascii")  # noqa: E731
    return f"pbkdf2_sha256${iterations}${encode(salt)}${encode(digest)}"


def _configured_hash() -> str:
    return os.environ.get(PASSWORD_HASH_ENV, "").strip() or DEFAULT_PASSWORD_HASH


def verify_password(password: str, encoded: str | None = None) -> bool:
    encoded = encoded or _configured_hash()
    try:
        algorithm, iterations, salt_b64, hash_b64 = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        expected = base64.b64decode(hash_b64)
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, expected)


def seconds_until_retry(now: float | None = None) -> int:
    """0 when a login attempt is allowed; otherwise how long the lockout still lasts."""
    now = time.monotonic() if now is None else now
    with _lock:
        while _failed_attempts and now - _failed_attempts[0] > FAILED_ATTEMPT_WINDOW_SECONDS:
            _failed_attempts.popleft()
        if len(_failed_attempts) < MAX_FAILED_ATTEMPTS:
            return 0
        return max(1, int(FAILED_ATTEMPT_WINDOW_SECONDS - (now - _failed_attempts[0])) + 1)


def record_failed_attempt(now: float | None = None) -> None:
    with _lock:
        _failed_attempts.append(time.monotonic() if now is None else now)


def clear_failed_attempts() -> None:
    with _lock:
        _failed_attempts.clear()


def issue_token() -> str:
    token = secrets.token_urlsafe(32)
    now = time.monotonic()
    with _lock:
        for existing, expires in list(_sessions.items()):
            if expires <= now:
                del _sessions[existing]
        _sessions[token] = now + SESSION_TTL_SECONDS
    return token


def revoke_token(token: str | None) -> None:
    if not token:
        return
    with _lock:
        _sessions.pop(token, None)


def is_valid_token(token: str | None) -> bool:
    if not token:
        return False
    with _lock:
        expires = _sessions.get(token)
        if expires is None:
            return False
        if expires <= time.monotonic():
            del _sessions[token]
            return False
        return True


def token_from_request(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return None


def require_session(request: Request) -> None:
    """App-wide dependency: every route except PUBLIC_PATHS needs a valid session token."""
    if request.method == "OPTIONS" or request.url.path in PUBLIC_PATHS:
        return
    if not is_valid_token(token_from_request(request)):
        raise HTTPException(
            status_code=401,
            detail="Session expired or not signed in. Enter the app password again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
