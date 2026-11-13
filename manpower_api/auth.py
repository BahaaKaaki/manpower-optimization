"""App password: the launch screen sends it once, the API answers data requests only with
the session token it gets back.

Only a salted PBKDF2 hash of the password is ever stored. Where the hash comes from, first
match wins:

1. ``MANPOWER_PASSWORD_HASH`` environment variable: web / Docker / Azure deployments set it
   (``python scripts/set_app_password.py`` prints one). The in-app "Change password" is then
   disabled, because the server's settings own the password.
2. ``app_password.hash`` in the app's data folder (``MANPOWER_DATA_DIR``, else
   %LOCALAPPDATA%/ManpowerOptimization on Windows, ~/Library/Application Support/... on macOS,
   ~/.local/share/... elsewhere): written by the in-app "Change password", so the desktop
   app's password can change without a new installer.
3. ``DEFAULT_PASSWORD_HASH`` below: the password the installer ships with.

Wrong passwords lock that computer out for a while (keyed by client address; behind a proxy
set ``MANPOWER_TRUST_PROXY_HEADERS=1`` so the address comes from X-Forwarded-For), and a
higher global ceiling slows guessing spread over many addresses.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import sys
import threading
import time
from collections import deque
from pathlib import Path

from fastapi import HTTPException, Request

# Format: pbkdf2_sha256$<iterations>$<salt base64>$<hash base64>
DEFAULT_PASSWORD_HASH = (
    "pbkdf2_sha256$600000$ZxVIY+6JVtx491xsXBHE5A==$TONnom4ljZmWoipNGTal81BbEk6UZDwiBdEwU/dHquo="
)
PASSWORD_HASH_ENV = "MANPOWER_PASSWORD_HASH"
DATA_DIR_ENV = "MANPOWER_DATA_DIR"
TRUST_PROXY_ENV = "MANPOWER_TRUST_PROXY_HEADERS"
PASSWORD_FILE_NAME = "app_password.hash"

SESSION_TTL_SECONDS = 12 * 60 * 60
MAX_FAILED_ATTEMPTS = 5  # per client address
GLOBAL_MAX_FAILED_ATTEMPTS = 50  # across all addresses
FAILED_ATTEMPT_WINDOW_SECONDS = 5 * 60
MIN_PASSWORD_LENGTH = 10

# Paths that work without a session: the health probe the app polls while the engine
# starts, and the login itself. Everything else (every data endpoint) needs a token.
PUBLIC_PATHS = frozenset({"/health", "/auth/login"})

_lock = threading.Lock()
_sessions: dict[str, float] = {}
_failed_by_client: dict[str, deque[float]] = {}
_failed_global: deque[float] = deque()


class WrongPassword(Exception):
    pass


class PasswordManagedByServer(Exception):
    pass


# ── Hashing ──────────────────────────────────────────────────────────────────


def hash_password(password: str, *, iterations: int = 600_000, salt: bytes | None = None) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    encode = lambda raw: base64.b64encode(raw).decode("ascii")  # noqa: E731
    return f"pbkdf2_sha256${iterations}${encode(salt)}${encode(digest)}"


def data_dir() -> Path:
    env = os.environ.get(DATA_DIR_ENV, "").strip()
    if env:
        return Path(env)
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "ManpowerOptimization"


def _stored_hash() -> str | None:
    try:
        text = (data_dir() / PASSWORD_FILE_NAME).read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if text.startswith("pbkdf2_sha256$") else None


def password_source() -> str:
    """"environment", "changed in the app" ("stored") or the installer default ("default")."""
    if os.environ.get(PASSWORD_HASH_ENV, "").strip():
        return "environment"
    return "stored" if _stored_hash() else "default"


def _configured_hash() -> str:
    return os.environ.get(PASSWORD_HASH_ENV, "").strip() or _stored_hash() or DEFAULT_PASSWORD_HASH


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


def change_password(current_password: str, new_password: str) -> None:
    """Replace the app password (desktop / any install without MANPOWER_PASSWORD_HASH)."""
    if os.environ.get(PASSWORD_HASH_ENV, "").strip():
        raise PasswordManagedByServer(
            "This installation's password is set by the server administrator "
            f"({PASSWORD_HASH_ENV}); change it there."
        )
    if not verify_password(current_password):
        raise WrongPassword("The current password is incorrect.")
    if len(new_password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Use at least {MIN_PASSWORD_LENGTH} characters for the new password.")
    if new_password == current_password:
        raise ValueError("The new password is the same as the current one.")
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / PASSWORD_FILE_NAME
    temporary = folder / f"{PASSWORD_FILE_NAME}.tmp"
    temporary.write_text(hash_password(new_password), encoding="ascii")
    os.replace(temporary, target)


# ── Wrong-password lockout ───────────────────────────────────────────────────


def _strip_port(address: str) -> str:
    address = address.strip()
    if address.startswith("["):  # [IPv6]:port
        return address[1:].split("]", 1)[0]
    if address.count(":") == 1:  # IPv4:port
        return address.split(":", 1)[0]
    return address


def client_key(request: Request) -> str:
    """Who is guessing: the client address (the proxy's last X-Forwarded-For hop when the
    deployment says the proxy can be trusted; earlier hops can be forged by the client)."""
    if os.environ.get(TRUST_PROXY_ENV, "").strip() == "1":
        hops = [hop.strip() for hop in request.headers.get("x-forwarded-for", "").split(",") if hop.strip()]
        if hops:
            return _strip_port(hops[-1])
    return request.client.host if request.client else "unknown"


def _prune(attempts: deque[float], now: float) -> None:
    while attempts and now - attempts[0] > FAILED_ATTEMPT_WINDOW_SECONDS:
        attempts.popleft()


def seconds_until_retry(client: str = "local", now: float | None = None) -> int:
    """0 when this client may try a password; otherwise how long its lockout still lasts."""
    now = time.monotonic() if now is None else now
    with _lock:
        _prune(_failed_global, now)
        own = _failed_by_client.get(client)
        if own is not None:
            _prune(own, now)
        waits = []
        if own is not None and len(own) >= MAX_FAILED_ATTEMPTS:
            waits.append(FAILED_ATTEMPT_WINDOW_SECONDS - (now - own[0]))
        if len(_failed_global) >= GLOBAL_MAX_FAILED_ATTEMPTS:
            waits.append(FAILED_ATTEMPT_WINDOW_SECONDS - (now - _failed_global[0]))
        return max(1, int(max(waits)) + 1) if waits else 0


def record_failed_attempt(client: str = "local", now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    with _lock:
        _failed_by_client.setdefault(client, deque()).append(now)
        _failed_global.append(now)


def clear_failed_attempts(client: str | None = None) -> None:
    """Forget failed attempts for one client (after it signs in), or for everyone."""
    with _lock:
        if client is None:
            _failed_by_client.clear()
            _failed_global.clear()
        else:
            _failed_by_client.pop(client, None)


# ── Sessions ─────────────────────────────────────────────────────────────────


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


def revoke_all_except(token: str | None) -> None:
    """Sign out every other session (after a password change)."""
    with _lock:
        for existing in list(_sessions):
            if existing != token:
                del _sessions[existing]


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
