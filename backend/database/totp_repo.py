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
    is_legacy_recovery_hash,
    is_legacy_secret_format,
    verify_recovery_code,
    verify_totp,
)
from backend.database.schema import init_database


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(dt: Optional[datetime] = None) -> str:
    return (dt or _utc_now()).astimezone(timezone.utc).isoformat()


class TOTPRepository:
    """Encrypted TOTP 2FA persistence (AES-256-GCM; never stores/logs plaintext secrets)."""

    def __init__(
        self,
        db_path: str | Path,
        master_key: bytes,
        max_failures: int = 5,
        lockout_seconds: int = 60,
        legacy_keys: Optional[list[bytes]] = None,
        migrate_on_init: bool = True,
    ) -> None:
        self.db_path = init_database(db_path)
        self._master_key = master_key
        self._max_failures = max_failures
        self._lockout_seconds = lockout_seconds
        self._legacy_keys = [k for k in (legacy_keys or []) if k]
        if migrate_on_init:
            self.migrate_legacy_secrets()

    def record_audit_event(
        self,
        action: str,
        actor: str,
        *,
        level: str = "INFO",
        target: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO logs (timestamp_utc, level, actor, action, target, details_json) VALUES (?, ?, ?, ?, ?, ?)",
                (_utc_iso(), level, actor, action, target or actor, json.dumps(details or {})),
            )

    def _decrypt_for_user(
        self,
        ciphertext: str,
    ) -> tuple[str, bool, Optional[str]]:
        """Decrypt secret with master key or legacy keys without mutating DB yet."""
        if not ciphertext:
            raise ValueError("Empty encrypted TOTP secret.")
        try:
            plaintext = decrypt_secret(ciphertext, self._master_key)
            needs_upgrade = is_legacy_secret_format(ciphertext)
            return plaintext, needs_upgrade, ("v1" if needs_upgrade else None)
        except ValueError:
            for alt_key in self._legacy_keys:
                try:
                    plaintext = decrypt_secret(ciphertext, alt_key)
                except ValueError:
                    continue
                fmt = "v1" if is_legacy_secret_format(ciphertext) else "v2_rotated_key"
                return plaintext, True, fmt
            raise

    def _upgrade_secret_in_conn(
        self,
        conn: sqlite3.Connection,
        username: str,
        plaintext: str,
        *,
        from_format: str,
    ) -> None:
        upgraded = encrypt_secret(plaintext, self._master_key)
        now = _utc_iso()
        conn.execute(
            "UPDATE user_2fa SET secret_ciphertext = ?, updated_at_utc = ? WHERE username = ?",
            (upgraded, now, username),
        )
        self._log(
            conn,
            "totp_secret_migrated_v2",
            actor="system",
            details={"target_user": username, "from_format": from_format},
        )

    def _decrypt_with_migration(
        self,
        conn: sqlite3.Connection,
        username: str,
        ciphertext: str,
    ) -> str:
        """Decrypt secret (v2 or v1), re-encrypting legacy/rotated secrets into v2 AES-256-GCM."""
        plaintext, needs_upgrade, from_fmt = self._decrypt_for_user(ciphertext)
        if needs_upgrade:
            self._upgrade_secret_in_conn(
                conn, username, plaintext, from_format=from_fmt or "v1"
            )
        return plaintext

    def migrate_legacy_secrets(self) -> dict[str, int]:
        """Transparently migrate any v1: (or rotated-key) TOTP secrets to current v2: AES-256-GCM.

        Fails safe: if an entry cannot be decrypted, leaves it unchanged, logs an error without
        sensitive data, and reports `failed`.
        """
        migrated = 0
        failed = 0
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT username, secret_ciphertext FROM user_2fa"
            ).fetchall()
            for row in rows:
                uname = str(row["username"])
                ct = str(row["secret_ciphertext"])
                needs_check = is_legacy_secret_format(ct)
                if not needs_check:
                    # Also check if encrypted with an explicit previous rotation key.
                    try:
                        decrypt_secret(ct, self._master_key)
                        continue
                    except ValueError:
                        needs_check = bool(self._legacy_keys)
                        if not needs_check:
                            continue
                try:
                    self._decrypt_with_migration(conn, uname, ct)
                    migrated += 1
                except ValueError:
                    failed += 1
                    self._log(
                        conn,
                        "totp_secret_migration_failed",
                        actor="system",
                        level="ERROR",
                        details={"target_user": uname},
                    )
        return {"migrated": migrated, "failed": failed}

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
            try:
                secret, needs_upgrade, from_fmt = self._decrypt_for_user(row["secret_ciphertext"])
            except ValueError as exc:
                self.record_audit_event(
                    "totp_decryption_failed",
                    actor=username,
                    level="ERROR",
                    details={"stage": "confirm_setup"},
                )
                raise ValueError("Encrypted TOTP setup could not be decrypted.") from exc
            matched_step = verify_totp(secret, otp_code, for_time=now_dt.timestamp())
            if matched_step is None:
                self.record_audit_event(
                    "totp_enable_failed",
                    actor=username,
                    level="WARNING",
                    details={"reason": "invalid_code"},
                )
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
            new_ct = encrypt_secret(secret, self._master_key) if needs_upgrade else row["secret_ciphertext"]
            conn.execute(
                """
                UPDATE user_2fa SET
                    secret_ciphertext = ?,
                    is_enabled = 1,
                    pending_setup = 0,
                    last_verified_step = ?,
                    failed_attempts = 0,
                    locked_until_utc = NULL,
                    enabled_at_utc = ?,
                    updated_at_utc = ?
                WHERE username = ?
                """,
                (new_ct, matched_step, now, now, username),
            )
            if needs_upgrade:
                self._log(
                    conn,
                    "totp_secret_migrated_v2",
                    actor="system",
                    details={"target_user": username, "from_format": from_fmt or "v1"},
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
        window: int = 1,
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
                self._log(conn, "totp_locked_rejected", actor=username, level="WARNING")
                return False, "locked"

            # Path 1: TOTP code
            if otp_code and str(otp_code).strip():
                try:
                    secret, needs_upgrade, from_fmt = self._decrypt_for_user(row["secret_ciphertext"])
                except ValueError:
                    self._log(
                        conn,
                        "totp_decryption_failed",
                        actor=username,
                        level="ERROR",
                        details={"stage": "verify_challenge"},
                    )
                    return False, "decrypt_failed"
                matched = verify_totp(
                    secret,
                    str(otp_code),
                    for_time=now_dt.timestamp(),
                    window=window,
                    last_verified_step=row["last_verified_step"],
                )
                if matched is not None:
                    if needs_upgrade:
                        self._upgrade_secret_in_conn(
                            conn, username, secret, from_format=from_fmt or "v1"
                        )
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
                        upgraded_from_sha256 = is_legacy_recovery_hash(crow["code_sha256"])
                        if upgraded_from_sha256:
                            new_salt, new_hash = hash_recovery_code(str(recovery_code))
                            conn.execute(
                                "UPDATE user_2fa_recovery_codes SET used_at_utc = ?, code_salt = ?, code_sha256 = ? WHERE id = ?",
                                (now, new_salt, new_hash, crow["id"]),
                            )
                        else:
                            conn.execute(
                                "UPDATE user_2fa_recovery_codes SET used_at_utc = ? WHERE id = ?",
                                (now, crow["id"]),
                            )
                        conn.execute(
                            "UPDATE user_2fa SET failed_attempts = 0, locked_until_utc = NULL, updated_at_utc = ? WHERE username = ?",
                            (now, username),
                        )
                        self._log(
                            conn,
                            "totp_recovery_code_used",
                            actor=username,
                            level="WARNING",
                            details={"upgraded_from_sha256": upgraded_from_sha256},
                        )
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
            if new_lock:
                self._log(
                    conn,
                    "totp_lockout",
                    actor=username,
                    level="WARNING",
                    details={"failures": failures, "locked_until_utc": new_lock},
                )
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

    def disable(
        self,
        username: str,
        actor: str,
        *,
        reason: str = "self_disable",
        reauth_method: Optional[str] = None,
    ) -> bool:
        with self._connect() as conn:
            conn.execute("DELETE FROM user_2fa_recovery_codes WHERE username = ?", (username,))
            cur = conn.execute("DELETE FROM user_2fa WHERE username = ?", (username,))
            deleted = cur.rowcount > 0
            action = "totp_admin_reset" if reason == "admin_reset" else "totp_disabled"
            details: dict[str, Any] = {
                "target_user": username,
                "reason": reason,
                "was_enrolled": deleted,
            }
            if reauth_method:
                details["reauth_method"] = reauth_method
            if deleted or reason == "admin_reset":
                self._log(conn, action, actor=actor, level="WARNING", details=details)
        return deleted
