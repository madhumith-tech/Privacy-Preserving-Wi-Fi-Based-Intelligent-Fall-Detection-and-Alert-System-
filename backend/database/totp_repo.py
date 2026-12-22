"""SQLite repository for optional encrypted RFC 6238 TOTP 2FA and recovery codes."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from backend.api.totp import (
    build_otpauth_uri,
    decrypt_secret,
    encrypt_secret,
    generate_recovery_codes,
    generate_totp_secret,
    hash_recovery_code,
    verify_recovery_code,
    verify_totp,
)
from backend.database.schema import init_database


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(dt: Optional[datetime] = None) -> str:
    return (dt or _utc_now()).astimezone(timezone.utc).isoformat()


class TOTPRepository:
    """Encrypted TOTP 2FA persistence (never stores or logs plaintext secrets or OTPs)."""

    def __init__(self, db_path: str | Path, master_key: bytes, max_failures: int = 5, lockout_seconds: int = 60) -> None:
        self.db_path = init_database(db_path)
        self._master_key = master_key
        self._max_failures = max_failures
        self._lockout_seconds = lockout_seconds

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _log(self, conn: sqlite3.Connection, action: str, actor: str, level: str = "INFO", details: Optional[dict[str, Any]] = None) -> None:
        conn.execute(
            "INSERT INTO logs (timestamp_utc, level, actor, action, target, details_json) VALUES (?, ?, ?, ?, ?, ?)",
            (_utc_iso(), level, actor, action, actor, json.dumps(details or {})),
        )

    def status(self, username: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT is_enabled, pending_setup, enabled_at_utc, updated_at_utc FROM user_2fa WHERE username = ?",
                (username,),
            ).fetchone()
            unused = conn.execute(
                "SELECT COUNT(*) FROM user_2fa_recovery_codes WHERE username = ? AND used_at_utc IS NULL",
                (username,),
            ).fetchone()[0]
        if row is None:
            return {
                "username": username,
                "is_enabled": False,
                "pending_setup": False,
                "enabled_at_utc": None,
                "unused_recovery_codes": 0,
            }
        return {
            "username": username,
            "is_enabled": bool(row["is_enabled"]),
            "pending_setup": bool(row["pending_setup"]),
            "enabled_at_utc": row["enabled_at_utc"],
            "unused_recovery_codes": int(unused),
        }

    def is_enabled(self, username: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT is_enabled FROM user_2fa WHERE username = ?", (username,)
            ).fetchone()
            return bool(row and row["is_enabled"])

    def begin_setup(self, username: str) -> dict[str, Any]:
        """Generate a new encrypted TOTP secret for pending setup (plaintext returned ONCE)."""
        secret = generate_totp_secret()
        ct = encrypt_secret(secret, self._master_key)
        now = _utc_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_2fa (
                    username, secret_ciphertext, is_enabled, pending_setup,
                    last_verified_step, failed_attempts, locked_until_utc,
                    created_at_utc, enabled_at_utc, updated_at_utc
                ) VALUES (?, ?, 0, 1, NULL, 0, NULL, ?, NULL, ?)
                ON CONFLICT(username) DO UPDATE SET
                    secret_ciphertext = excluded.secret_ciphertext,
                    is_enabled = 0,
                    pending_setup = 1,
                    last_verified_step = NULL,
                    failed_attempts = 0,
                    locked_until_utc = NULL,
                    enabled_at_utc = NULL,
                    updated_at_utc = excluded.updated_at_utc
                """,
                (username, ct, now, now),
            )
            conn.execute("DELETE FROM user_2fa_recovery_codes WHERE username = ?", (username,))
            self._log(conn, "totp_setup_initiated", actor=username)
        return {
            "username": username,
            "manual_secret": secret,
            "otpauth_uri": build_otpauth_uri(secret, username),
            "digits": 6,
            "period_seconds": 30,
            "note": "Save this setup key in your authenticator app now. It will not be shown again.",
        }

    def confirm_setup(self, username: str, otp_code: str) -> dict[str, Any]:
        """Verify first OTP code, activate 2FA, and return single-use recovery codes ONCE."""
        now_dt = _utc_now()
        now = _utc_iso(now_dt)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM user_2fa WHERE username = ?", (username,)
            ).fetchone()
            if row is None or not row["pending_setup"]:
                raise ValueError("No pending 2FA setup found. Start setup first.")
            secret = decrypt_secret(row["secret_ciphertext"], self._master_key)
            matched_step = verify_totp(secret, otp_code, for_time=now_dt.timestamp())
            if matched_step is None:
                raise ValueError("Invalid verification code. Please check your authenticator app.")

            recovery_codes = generate_recovery_codes(count=8)
            conn.execute("DELETE FROM user_2fa_recovery_codes WHERE username = ?", (username,))
            for code in recovery_codes:
                salt, digest = hash_recovery_code(code)
                conn.execute(
                    """
                    INSERT INTO user_2fa_recovery_codes (username, code_salt, code_sha256, used_at_utc, created_at_utc)
                    VALUES (?, ?, ?, NULL, ?)
                    """,
                    (username, salt, digest, now),
                )
            conn.execute(
                """
                UPDATE user_2fa SET
                    is_enabled = 1,
                    pending_setup = 0,
                    last_verified_step = ?,
                    failed_attempts = 0,
                    locked_until_utc = NULL,
                    enabled_at_utc = ?,
                    updated_at_utc = ?
                WHERE username = ?
                """,
                (matched_step, now, now, username),
            )
            self._log(conn, "totp_enabled", actor=username)
        return {
            "username": username,
            "is_enabled": True,
            "recovery_codes": recovery_codes,
            "note": "Store these single-use recovery codes safely. They will not be shown again.",
        }

    def verify_challenge(
        self,
        username: str,
        *,
        otp_code: Optional[str] = None,
        recovery_code: Optional[str] = None,
    ) -> tuple[bool, str]:
        """Verify either a TOTP code (replay-protected) or unused recovery code with lockout."""
        now_dt = _utc_now()
        now = _utc_iso(now_dt)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM user_2fa WHERE username = ? AND is_enabled = 1",
                (username,),
            ).fetchone()
            if row is None:
                return True, "not_enabled"

            locked_until = row["locked_until_utc"]
            if locked_until and locked_until > now:
                return False, "locked"

            # Path 1: TOTP code
            if otp_code and str(otp_code).strip():
                secret = decrypt_secret(row["secret_ciphertext"], self._master_key)
                matched = verify_totp(
                    secret,
                    str(otp_code),
                    for_time=now_dt.timestamp(),
                    last_verified_step=row["last_verified_step"],
                )
                if matched is not None:
                    conn.execute(
                        """
                        UPDATE user_2fa SET
                            last_verified_step = ?, failed_attempts = 0, locked_until_utc = NULL, updated_at_utc = ?
                        WHERE username = ?
                        """,
                        (matched, now, username),
                    )
                    self._log(conn, "totp_verified", actor=username)
                    return True, "totp"

            # Path 2: Single-use recovery code
            if recovery_code and str(recovery_code).strip():
                codes = conn.execute(
                    "SELECT id, code_salt, code_sha256 FROM user_2fa_recovery_codes WHERE username = ? AND used_at_utc IS NULL",
                    (username,),
                ).fetchall()
                for crow in codes:
                    if verify_recovery_code(str(recovery_code), crow["code_salt"], crow["code_sha256"]):
                        conn.execute(
                            "UPDATE user_2fa_recovery_codes SET used_at_utc = ? WHERE id = ?",
                            (now, crow["id"]),
                        )
                        conn.execute(
                            "UPDATE user_2fa SET failed_attempts = 0, locked_until_utc = NULL, updated_at_utc = ? WHERE username = ?",
                            (now, username),
                        )
                        self._log(conn, "totp_recovery_code_used", actor=username, level="WARNING")
                        return True, "recovery_code"

            # Failure -> increment counter and apply lockout
            failures = int(row["failed_attempts"]) + 1
            new_lock = None
            if failures >= self._max_failures:
                new_lock = _utc_iso(now_dt + timedelta(seconds=self._lockout_seconds))
            conn.execute(
                "UPDATE user_2fa SET failed_attempts = ?, locked_until_utc = ?, updated_at_utc = ? WHERE username = ?",
                (failures, new_lock, now, username),
            )
            self._log(conn, "totp_failed", actor=username, level="WARNING", details={"locked": bool(new_lock)})
            return False, "locked" if new_lock else "invalid_code"

    def regenerate_recovery_codes(self, username: str) -> list[str]:
        now = _utc_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT is_enabled FROM user_2fa WHERE username = ? AND is_enabled = 1",
                (username,),
            ).fetchone()
            if row is None:
                raise ValueError("Two-factor authentication is not enabled for this account.")
            recovery_codes = generate_recovery_codes(count=8)
            conn.execute("DELETE FROM user_2fa_recovery_codes WHERE username = ?", (username,))
            for code in recovery_codes:
                salt, digest = hash_recovery_code(code)
                conn.execute(
                    "INSERT INTO user_2fa_recovery_codes (username, code_salt, code_sha256, used_at_utc, created_at_utc) VALUES (?, ?, ?, NULL, ?)",
                    (username, salt, digest, now),
                )
            self._log(conn, "totp_recovery_regenerated", actor=username, level="WARNING")
        return recovery_codes

    def disable(self, username: str, actor: str) -> bool:
        with self._connect() as conn:
            conn.execute("DELETE FROM user_2fa_recovery_codes WHERE username = ?", (username,))
            cur = conn.execute("DELETE FROM user_2fa WHERE username = ?", (username,))
            deleted = cur.rowcount > 0
            if deleted:
                self._log(conn, "totp_disabled", actor=actor, level="WARNING", details={"target_user": username})
        return deleted
