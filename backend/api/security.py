"""Security helpers: expiring HMAC tokens, login rate limiting with backoff, and RBAC."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import warnings
from dataclasses import dataclass, field
from typing import Optional

from fastapi import Depends, HTTPException, Request, status

VALID_ROLES = ("admin", "reviewer", "viewer")


def is_demo_mode() -> bool:
    """Return True only when WIFISENSE_DEMO_MODE is explicitly enabled."""
    return os.environ.get("WIFISENSE_DEMO_MODE", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def resolve_secret_key() -> tuple[bytes, bool]:
    """Load WIFISENSE_SECRET_KEY from environment or fail outside explicit dev mode."""
    env_val = os.environ.get("WIFISENSE_SECRET_KEY", "").strip()
    if env_val and "CHANGE_ME" not in env_val and len(env_val) >= 16:
        return env_val.encode("utf-8"), False

    dev_mode = os.environ.get("WIFISENSE_DEV_MODE", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    if dev_mode:
        msg = (
            "WARNING: WIFISENSE_SECRET_KEY is missing; generating an ephemeral runtime "
            "signing key because WIFISENSE_DEV_MODE=true. Existing tokens will invalidate on restart."
        )
        warnings.warn(msg, RuntimeWarning, stacklevel=2)
        print(msg, file=sys.stderr, flush=True)
        return secrets.token_bytes(32), True

    raise RuntimeError(
        "Refusing to start: WIFISENSE_SECRET_KEY environment variable is required "
        "(>= 16 chars, no 'CHANGE_ME' placeholder). Set WIFISENSE_DEV_MODE=true explicitly "
        "only for temporary local development."
    )


def _is_weak_key_material(val: str) -> bool:
    """Reject placeholders, short secrets, or low-entropy repeated characters."""
    if not val or "CHANGE_ME" in val.upper() or len(val) < 32:
        return True
    if len(set(val)) < 8:
        return True
    return False


def resolve_totp_encryption_key() -> tuple[bytes, bool]:
    """Load WIFISENSE_TOTP_ENCRYPTION_KEY from env, distinct from WIFISENSE_SECRET_KEY."""
    env_val = os.environ.get("WIFISENSE_TOTP_ENCRYPTION_KEY", "").strip()
    signing_val = os.environ.get("WIFISENSE_SECRET_KEY", "").strip()
    if env_val:
        if _is_weak_key_material(env_val):
            raise RuntimeError(
                "Refusing to start: WIFISENSE_TOTP_ENCRYPTION_KEY is weak or a placeholder "
                "(must be >= 32 high-entropy characters, no 'CHANGE_ME')."
            )
        if signing_val and env_val == signing_val:
            raise RuntimeError(
                "Refusing to start: WIFISENSE_TOTP_ENCRYPTION_KEY must be distinct from "
                "WIFISENSE_SECRET_KEY."
            )
        return env_val.encode("utf-8"), False

    dev_mode = os.environ.get("WIFISENSE_DEV_MODE", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    if dev_mode:
        msg = (
            "WARNING: WIFISENSE_TOTP_ENCRYPTION_KEY is missing; generating an ephemeral runtime "
            "TOTP encryption key because WIFISENSE_DEV_MODE=true. Existing encrypted 2FA secrets "
            "cannot be decrypted across restarts."
        )
        warnings.warn(msg, RuntimeWarning, stacklevel=2)
        print(msg, file=sys.stderr, flush=True)
        return secrets.token_bytes(32), True

    raise RuntimeError(
        "Refusing to start: WIFISENSE_TOTP_ENCRYPTION_KEY environment variable is required "
        "(>= 32 chars, distinct from WIFISENSE_SECRET_KEY, no 'CHANGE_ME' placeholder). "
        "Set WIFISENSE_DEV_MODE=true explicitly only for temporary local development."
    )


def resolve_totp_previous_encryption_key() -> Optional[bytes]:
    """Optional previous TOTP encryption key used only during controlled key rotation."""
    prev_val = os.environ.get("WIFISENSE_TOTP_PREVIOUS_ENCRYPTION_KEY", "").strip()
    if not prev_val or "CHANGE_ME" in prev_val.upper():
        return None
    return prev_val.encode("utf-8")


class TokenManager:
    """Issues and verifies expiring HMAC-SHA256 bearer tokens."""

    def __init__(self, secret_key: bytes, ttl_minutes: int = 60) -> None:
        self._secret = secret_key
        self.ttl_seconds = max(60, ttl_minutes * 60)

    def create_token(
        self, username: str, role: str, ttl_seconds: Optional[int] = None
    ) -> tuple[str, int]:
        now = int(time.time())
        exp = now + (ttl_seconds if ttl_seconds is not None else self.ttl_seconds)
        payload = {"sub": username, "role": role, "iat": now, "exp": exp}
        body = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        sig = _b64url_encode(
            hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).digest()
        )
        return f"{body}.{sig}", exp

    def verify_token(self, token: str) -> dict[str, object]:
        parts = token.strip().split(".")
        if len(parts) != 2:
            raise ValueError("Malformed token.")
        body, sig = parts
        expected_sig = _b64url_encode(
            hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid token signature.")
        try:
            payload = json.loads(_b64url_decode(body).decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError("Corrupt token payload.") from exc
        if int(payload.get("exp", 0)) <= int(time.time()):
            raise ValueError("Token expired.")
        if payload.get("role") not in VALID_ROLES or not payload.get("sub"):
            raise ValueError("Invalid token claims.")
        return payload


@dataclass
class _AttemptRecord:
    failures: int = 0
    locked_until: float = 0.0


@dataclass
class LoginRateLimiter:
    """In-memory login rate limiter with exponential lockout backoff."""

    max_attempts: int = 5
    base_lockout_seconds: float = 60.0
    max_lockout_seconds: float = 900.0
    _records: dict[str, _AttemptRecord] = field(default_factory=dict)

    def check_allowed(self, key: str) -> Optional[int]:
        """Return remaining lockout seconds if blocked, else None."""
        rec = self._records.get(key)
        if rec is None:
            return None
        now = time.monotonic()
        if rec.locked_until > now:
            return max(1, int(round(rec.locked_until - now)))
        return None

    def record_failure(self, key: str) -> Optional[int]:
        """Increment failure count; return lockout seconds if threshold exceeded."""
        rec = self._records.setdefault(key, _AttemptRecord())
        rec.failures += 1
        if rec.failures >= self.max_attempts:
            exponent = rec.failures - self.max_attempts
            lock_s = min(
                self.base_lockout_seconds * (2 ** exponent),
                self.max_lockout_seconds,
            )
            rec.locked_until = time.monotonic() + lock_s
            return int(round(lock_s))
        return None

    def reset(self, key: str) -> None:
        self._records.pop(key, None)


def get_current_user(request: Request) -> dict[str, object]:
    """FastAPI dependency enforcing valid Bearer token authentication."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = auth_header[7:].strip()
    token_mgr: TokenManager = request.app.state.token_manager
    try:
        payload = token_mgr.verify_token(token)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    if getattr(request.app.state, "demo_mode", False) and str(payload.get("role")) == "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator accounts are disabled in public demo mode.",
        )
    return payload


def require_roles(*allowed_roles: str):
    """FastAPI dependency enforcing role-based access control."""

    def _checker(user: dict[str, object] = Depends(get_current_user)) -> dict[str, object]:
        role = str(user.get("role", ""))
        if role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this operation.",
            )
        return user

    return _checker
