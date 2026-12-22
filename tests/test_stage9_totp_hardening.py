"""Stage 9 TOTP 2FA hardening tests: AES-256-GCM, key separation, v1->v2 migration, Argon2id recovery codes, lockout, admin reset re-auth, and audit privacy."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.security import resolve_totp_encryption_key
from backend.api.totp import (
    compute_totp,
    decrypt_secret,
    encrypt_secret,
    hash_recovery_code,
    verify_recovery_code,
)
from backend.database.repository import DatabaseRepository
from backend.database.totp_repo import TOTPRepository


def _make_legacy_v1_ciphertext(plaintext: str, legacy_key: bytes) -> str:
    """Construct an authentic legacy v1 HMAC-CTR+MAC ciphertext solely for migration tests."""
    enc_key = hmac.new(legacy_key, b"wifisense-totp-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(legacy_key, b"wifisense-totp-mac-v1", hashlib.sha256).digest()
    nonce = secrets.token_bytes(16)
    pt = plaintext.encode("utf-8")
    out = bytearray()
    counter = 0
    while len(out) < len(pt):
        out.extend(hmac.new(enc_key, nonce + struct.pack(">I", counter), hashlib.sha256).digest())
        counter += 1
    ct = bytes(a ^ b for a, b in zip(pt, bytes(out[: len(pt)])))
    tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    blob = base64.urlsafe_b64encode(nonce + ct + tag).decode("ascii")
    return f"v1:{blob}"


def test_aes_gcm_roundtrip_tamper_wrong_key_and_nonce_uniqueness() -> None:
    key = b"aes_gcm_unit_test_key_32_bytes_plus"
    wrong_key = b"different_aes_gcm_key_32_bytes_plus"
    secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"

    ct1 = encrypt_secret(secret, key)
    ct2 = encrypt_secret(secret, key)
    assert ct1.startswith("v2:") and ct2.startswith("v2:")
    assert ct1 != ct2  # Random 96-bit nonce per encryption

    raw1 = base64.urlsafe_b64decode(ct1[3:].encode("ascii"))
    raw2 = base64.urlsafe_b64decode(ct2[3:].encode("ascii"))
    assert raw1[:12] != raw2[:12]  # Distinct 96-bit nonces

    assert decrypt_secret(ct1, key) == secret
    assert decrypt_secret(ct2, key) == secret

    # Wrong key fails AES-GCM authentication
    with pytest.raises(ValueError, match="AES-256-GCM"):
        decrypt_secret(ct1, wrong_key)

    # Tampering any byte of ciphertext/tag fails authentication
    tampered = bytearray(raw1)
    tampered[-1] ^= 0xFF
    tampered_ct = "v2:" + base64.urlsafe_b64encode(bytes(tampered)).decode("ascii")
    with pytest.raises(ValueError, match="AES-256-GCM"):
        decrypt_secret(tampered_ct, key)


def test_totp_encryption_key_separation_and_dev_mode(monkeypatch) -> None:
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "signing_secret_key_for_test_64chars_hex")
    monkeypatch.delenv("WIFISENSE_TOTP_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("WIFISENSE_DEV_MODE", raising=False)

    # Missing -> refuses to start
    with pytest.raises(RuntimeError, match="WIFISENSE_TOTP_ENCRYPTION_KEY"):
        resolve_totp_encryption_key()

    # Placeholder / weak -> refuses to start
    for bad in ("CHANGE_ME_PLACEHOLDER_LONG_ENOUGH_STRING", "short_key", "a" * 40):
        monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", bad)
        with pytest.raises(RuntimeError, match="WIFISENSE_TOTP_ENCRYPTION_KEY"):
            resolve_totp_encryption_key()

    # Equal to bearer signing key -> refuses to start
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "signing_secret_key_for_test_64chars_hex")
    with pytest.raises(RuntimeError, match="distinct"):
        resolve_totp_encryption_key()

    # Explicit dev mode emits warning and creates ephemeral key
    monkeypatch.delenv("WIFISENSE_TOTP_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("WIFISENSE_DEV_MODE", "true")
    with pytest.warns(RuntimeWarning, match="WIFISENSE_TOTP_ENCRYPTION_KEY"):
        ephem_key, is_ephem = resolve_totp_encryption_key()
    assert is_ephem is True and len(ephem_key) == 32

    # Valid distinct key works outside dev mode
    monkeypatch.delenv("WIFISENSE_DEV_MODE", raising=False)
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "distinct_totp_encryption_key_32_plus_chars")
    key, is_ephem2 = resolve_totp_encryption_key()
    assert is_ephem2 is False and key == b"distinct_totp_encryption_key_32_plus_chars"


def test_v1_to_v2_migration_startup_on_use_and_fail_safe(tmp_path: Path) -> None:
    db_path = tmp_path / "mig.db"
    db_repo = DatabaseRepository(db_path)
    db_repo.create_user("alice", "AlicePass!123", role="reviewer")
    db_repo.create_user("bob", "BobPass!123", role="viewer")
    db_repo.create_user("corrupt_user", "CorruptPass!123", role="viewer")

    legacy_signing_key = b"old_signing_key_32_bytes_minimum_value"
    new_totp_key = b"new_separate_totp_aes_key_32_bytes_min"
    alice_secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PX2"
    bob_secret = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PX3"

    alice_v1 = _make_legacy_v1_ciphertext(alice_secret, legacy_signing_key)
    bob_v1 = _make_legacy_v1_ciphertext(bob_secret, legacy_signing_key)
    corrupt_v1 = _make_legacy_v1_ciphertext("JBSWY3DPEHPK3PXP", b"completely_wrong_legacy_key_123456")

    now = "2026-01-01T00:00:00+00:00"
    with sqlite3.connect(db_path) as conn:
        for uname, ct in (("alice", alice_v1), ("bob", bob_v1), ("corrupt_user", corrupt_v1)):
            conn.execute(
                """
                INSERT INTO user_2fa (
                    username, secret_ciphertext, is_enabled, pending_setup,
                    last_verified_step, failed_attempts, locked_until_utc,
                    created_at_utc, enabled_at_utc, updated_at_utc
                ) VALUES (?, ?, 1, 0, NULL, 0, NULL, ?, ?, ?)
                """,
                (uname, ct, now, now, now),
            )
        conn.commit()

    # 1. Deferred on-first-use test for Bob (and fail-safe on wrong code/corrupt row)
    repo_deferred = TOTPRepository(
        db_path,
        master_key=new_totp_key,
        legacy_keys=[legacy_signing_key],
        migrate_on_init=False,
    )
    # Wrong code on Bob must NOT upgrade or validate
    ok_bad, reason_bad = repo_deferred.verify_challenge("bob", otp_code="000000")
    assert ok_bad is False and reason_bad == "invalid_code"
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT secret_ciphertext FROM user_2fa WHERE username='bob'").fetchone()[0].startswith("v1:")

    # Valid code on Bob upgrades v1: -> v2:
    bob_code, _ = compute_totp(bob_secret)
    ok_bob, reason_bob = repo_deferred.verify_challenge("bob", otp_code=bob_code)
    assert ok_bob is True and reason_bob == "totp"
    with sqlite3.connect(db_path) as conn:
        bob_ct_after = conn.execute("SELECT secret_ciphertext FROM user_2fa WHERE username='bob'").fetchone()[0]
        assert bob_ct_after.startswith("v2:")
        assert decrypt_secret(bob_ct_after, new_totp_key) == bob_secret

    # Corrupt row fails safe
    ok_corrupt, reason_corrupt = repo_deferred.verify_challenge("corrupt_user", otp_code="123456")
    assert ok_corrupt is False and reason_corrupt == "decrypt_failed"

    # 2. Startup migration for remaining Alice row + fail-safe record for corrupt_user
    repo_startup = TOTPRepository(
        db_path,
        master_key=new_totp_key,
        legacy_keys=[legacy_signing_key],
        migrate_on_init=True,
    )
    alice_code, _ = compute_totp(alice_secret)
    ok_alice, _ = repo_startup.verify_challenge("alice", otp_code=alice_code)
    assert ok_alice is True

    with sqlite3.connect(db_path) as conn:
        alice_ct_after = conn.execute("SELECT secret_ciphertext FROM user_2fa WHERE username='alice'").fetchone()[0]
        corrupt_ct_after = conn.execute("SELECT secret_ciphertext FROM user_2fa WHERE username='corrupt_user'").fetchone()[0]
        assert alice_ct_after.startswith("v2:")
        assert corrupt_ct_after == corrupt_v1
        log_actions = [r[0] for r in conn.execute("SELECT action FROM logs").fetchall()]
        assert "totp_secret_migrated_v2" in log_actions
        assert "totp_secret_migration_failed" in log_actions


def test_recovery_codes_argon2id_single_use_and_legacy_sha256_upgrade(tmp_path: Path) -> None:
    salt, phc = hash_recovery_code("ABCD-2345")
    assert salt == "argon2id"
    assert phc.startswith("$argon2id$")
    assert verify_recovery_code("abcd 2345", salt, phc) is True
    assert verify_recovery_code("ZZZZ-9999", salt, phc) is False

    # DB verification with legacy SHA-256 recovery code row -> verifies once, upgrades stored hash, rejects reuse
    db_path = tmp_path / "rec.db"
    db_repo = DatabaseRepository(db_path)
    db_repo.create_user("alice", "AlicePass!123", role="reviewer")
    totp_key = b"recovery_upgrade_totp_key_32_bytes_min"
    repo = TOTPRepository(db_path, master_key=totp_key)
    setup = repo.begin_setup("alice")
    code0, _ = compute_totp(setup["manual_secret"])
    repo.confirm_setup("alice", code0)

    legacy_code = "LEGACY-CODE-1234"
    legacy_norm = "LEGACYCODE1234"
    legacy_salt = "deadbeefcafebabe"
    legacy_sha256 = hashlib.sha256(f"{legacy_salt}:{legacy_norm}".encode("utf-8")).hexdigest()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO user_2fa_recovery_codes (username, code_salt, code_sha256, used_at_utc, created_at_utc) VALUES (?, ?, ?, NULL, ?)",
            ("alice", legacy_salt, legacy_sha256, "2026-01-01T00:00:00+00:00"),
        )
        conn.commit()

    # First use succeeds and upgrades SHA-256 row to Argon2id + marks used
    ok1, reason1 = repo.verify_challenge("alice", recovery_code=legacy_code)
    assert ok1 is True and reason1 == "recovery_code"
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT code_salt, code_sha256, used_at_utc FROM user_2fa_recovery_codes WHERE username='alice' AND used_at_utc IS NOT NULL"
        ).fetchone()
        assert row is not None
        assert row[0] == "argon2id"
        assert row[1].startswith("$argon2id$")

    # Second use MUST fail (single use)
    ok2, reason2 = repo.verify_challenge("alice", recovery_code=legacy_code)
    assert ok2 is False and reason2 == "invalid_code"


def test_2fa_login_lockout_admin_reset_reauth_and_audit_privacy(tmp_path: Path, monkeypatch) -> None:
    admin_pw = "Admin2FAPass!99"
    totp_key = "stage9_distinct_totp_aes_key_32_chars"
    signing_key = "stage9_signing_secret_key_for_tokens_32"

    monkeypatch.setenv("WIFISENSE_ADMIN_USER", "s9_admin")
    monkeypatch.setenv("WIFISENSE_ADMIN_PASSWORD", admin_pw)
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", signing_key)
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", totp_key)
    monkeypatch.setenv("WIFISENSE_MAX_LOGIN_ATTEMPTS", "3")
    monkeypatch.setenv("WIFISENSE_LOCKOUT_SECONDS", "60")

    ds = tmp_path / "datasets"
    ds.mkdir(parents=True, exist_ok=True)
    app = create_app(
        db_path=tmp_path / "s9.db",
        config_path="config/default_config.yaml",
        models_dir="trained_models",
        datasets_dir=ds,
        evaluation_dir="evaluation",
    )
    tc = TestClient(app)

    admin_tok = tc.post("/auth/login", json={"username": "s9_admin", "password": admin_pw}).json()["access_token"]
    ah = {"Authorization": f"Bearer {admin_tok}"}
    tc.post("/users", json={"username": "s9_rev", "password": "Rev2FAPass!99", "role": "reviewer"}, headers=ah)
    rev_tok = tc.post("/auth/login", json={"username": "s9_rev", "password": "Rev2FAPass!99"}).json()["access_token"]
    rh = {"Authorization": f"Bearer {rev_tok}"}

    # 1. Setup & confirm 2FA for s9_rev
    setup = tc.post("/auth/2fa/setup", json={}, headers=rh).json()
    manual_secret = setup["manual_secret"]
    enable_code, _ = compute_totp(manual_secret)
    enabled = tc.post("/auth/2fa/enable", json={"otp_code": enable_code}, headers=rh).json()
    assert enabled["is_enabled"] is True
    recovery_codes = enabled["recovery_codes"]
    assert len(recovery_codes) == 8

    # Confirm ciphertext at rest is v2 AES-256-GCM
    with sqlite3.connect(tmp_path / "s9.db") as conn:
        ct_db = conn.execute("SELECT secret_ciphertext FROM user_2fa WHERE username='s9_rev'").fetchone()[0]
        assert ct_db.startswith("v2:")

    # 2. Password login without OTP demands 2FA
    r_no_otp = tc.post("/auth/login", json={"username": "s9_rev", "password": "Rev2FAPass!99"})
    assert r_no_otp.status_code == 401
    assert r_no_otp.json()["two_factor_required"] is True

    # 3. Wrong OTP failures trigger 2FA lockout (max_failures=3)
    assert tc.post("/auth/login", json={"username": "s9_rev", "password": "Rev2FAPass!99", "otp_code": "000000"}).status_code == 401
    assert tc.post("/auth/login", json={"username": "s9_rev", "password": "Rev2FAPass!99", "otp_code": "000000"}).status_code == 401
    r_lock = tc.post("/auth/login", json={"username": "s9_rev", "password": "Rev2FAPass!99", "otp_code": "000000"})
    assert r_lock.status_code == 429

    # Reset lockout on a separate fresh user path? Test recovery code login on a fresh enrollment or wait?
    # Let's clear HTTP rate_limiter window via fresh client key / verify s9_admin resets s9_rev!
    # 4. Admin reset MUST require recent re-authentication
    assert tc.post("/users/s9_rev/2fa/disable", json={}, headers=ah).status_code == 401
    assert tc.post("/users/s9_rev/2fa/disable", json={"admin_password": "WrongPassword!"}, headers=ah).status_code == 401
    reset_ok = tc.post("/users/s9_rev/2fa/disable", json={"admin_password": admin_pw}, headers=ah)
    assert reset_ok.status_code == 200
    assert reset_ok.json()["disabled"] is True
    assert reset_ok.json()["reauth_method"] == "admin_password"

    # Re-enroll s9_admin with TOTP and verify admin_otp_code re-auth path + single-use recovery code + regenerate + disable
    adm_setup = tc.post("/auth/2fa/setup", json={}, headers=ah).json()
    adm_secret = adm_setup["manual_secret"]
    adm_code1, step1 = compute_totp(adm_secret)
    adm_en = tc.post("/auth/2fa/enable", json={"otp_code": adm_code1}, headers=ah).json()
    adm_rec = adm_en["recovery_codes"]

    # Wait/advance step for TOTP replay protection by testing recovery code login
    r_rec_ok = tc.post(
        "/auth/login",
        json={"username": "s9_admin", "password": admin_pw, "recovery_code": adm_rec[0]},
    )
    assert r_rec_ok.status_code == 200
    # Same recovery code rejected on reuse
    r_rec_reuse = tc.post(
        "/auth/login",
        json={"username": "s9_admin", "password": admin_pw, "recovery_code": adm_rec[0]},
    )
    assert r_rec_reuse.status_code == 401

    # Admin reset using fresh TOTP code (mocking next 30s time step cleanly via app.state.totp_repo or compute_totp check)
    # Force last_verified_step back by 1 step in DB so compute_totp(adm_secret) is accepted as fresh in window=0
    with sqlite3.connect(tmp_path / "s9.db") as conn:
        conn.execute("UPDATE user_2fa SET last_verified_step = ? WHERE username='s9_admin'", (step1 - 2,))
        conn.commit()
    fresh_code, _ = compute_totp(adm_secret)
    reset_otp = tc.post(
        "/users/s9_rev/2fa/disable",
        json={"admin_otp_code": fresh_code},
        headers=ah,
    )
    assert reset_otp.status_code == 200
    assert reset_otp.json()["reauth_method"] == "admin_fresh_totp"

    # Self regenerate & disable with next step
    with sqlite3.connect(tmp_path / "s9.db") as conn:
        conn.execute("UPDATE user_2fa SET last_verified_step = ? WHERE username='s9_admin'", (step1 - 2,))
        conn.commit()
    regen_code, _ = compute_totp(adm_secret)
    regen_r = tc.post("/auth/2fa/regenerate-recovery", json={"otp_code": regen_code}, headers=ah)
    assert regen_r.status_code == 200 and len(regen_r.json()["recovery_codes"]) == 8

    with sqlite3.connect(tmp_path / "s9.db") as conn:
        conn.execute("UPDATE user_2fa SET last_verified_step = ? WHERE username='s9_admin'", (step1 - 2,))
        conn.commit()
    dis_code, _ = compute_totp(adm_secret)
    dis_r = tc.post("/auth/2fa/disable", json={"otp_code": dis_code}, headers=ah)
    assert dis_r.status_code == 200 and dis_r.json()["is_enabled"] is False

    # 5. Audit log completeness & zero secret leakage
    logs = tc.get("/logs", headers=ah).json()["logs"]
    actions = {entry["action"] for entry in logs}
    assert {
        "totp_setup_initiated",
        "totp_enabled",
        "totp_failed",
        "totp_lockout",
        "totp_recovery_code_used",
        "totp_recovery_regenerated",
        "totp_disabled",
        "totp_admin_reset",
        "totp_admin_reset_denied",
    } <= actions

    serialized_logs = json.dumps(logs)
    for forbidden in (
        manual_secret,
        adm_secret,
        enable_code,
        adm_code1,
        admin_pw,
        totp_key,
        signing_key,
        *recovery_codes,
        *adm_rec,
    ):
        assert forbidden not in serialized_logs
