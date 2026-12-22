"""Stages 5–7 tests: additive migration, person confirmation, guardians, mocked SMTP, expiring links."""

from __future__ import annotations

import py_compile
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.alerts.notifier import SMTPConfig, SMTPNotifier, mask_email
from backend.api.app import create_app
from backend.database.schema import MIGRATIONS, init_database


class _FakeSMTP:
    """In-memory mock SMTP server for automated tests (zero real emails sent)."""

    sent_messages: list[dict] = []
    fail_times: int = 0

    def __init__(self, host: str, port: int, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.tls_started = False
        self.logged_in = False

    def starttls(self) -> None:
        self.tls_started = True

    def login(self, user: str, pw: str) -> None:
        self.logged_in = True

    def send_message(self, msg):
        if _FakeSMTP.fail_times > 0:
            _FakeSMTP.fail_times -= 1
            raise ConnectionError("Simulated transient SMTP outage SuperSecretPW!")
        _FakeSMTP.sent_messages.append(
            {
                "to": str(msg["To"]),
                "from": str(msg["From"]),
                "subject": str(msg["Subject"]),
                "body": msg.get_content(),
            }
        )
        return {}

    def quit(self) -> None:
        return None


def _setup_app(tmp_path: Path, monkeypatch, *, smtp_enabled: bool = True):
    _FakeSMTP.sent_messages = []
    _FakeSMTP.fail_times = 0

    monkeypatch.setenv("WIFISENSE_ADMIN_USER", "s5_admin")
    monkeypatch.setenv("WIFISENSE_ADMIN_PASSWORD", "Stage5Admin!99")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "stage5_test_secret_key_32_bytes_min")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "stage5_test_totp_key_distinct_32bytes")

    smtp_cfg = SMTPConfig(
        enabled=smtp_enabled,
        host="smtp.example.test",
        port=587,
        username="bot@example.test",
        password="SuperSecretPW!",
        from_address="alerts@example.test",
        use_tls=True,
        max_retries=1,
    )
    notifier = SMTPNotifier(config=smtp_cfg, smtp_factory=_FakeSMTP)

    ds = tmp_path / "datasets"
    ds.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "s5.db"
    app = create_app(
        db_path=db_path,
        config_path="config/default_config.yaml",
        models_dir="trained_models",
        datasets_dir=ds,
        evaluation_dir="evaluation",
        notifier=notifier,
    )
    tc = TestClient(app)

    admin_tok = tc.post(
        "/auth/login", json={"username": "s5_admin", "password": "Stage5Admin!99"}
    ).json()["access_token"]
    ah = {"Authorization": f"Bearer {admin_tok}"}

    tc.post(
        "/users",
        json={"username": "s5_rev", "password": "Stage5Rev!99", "role": "reviewer"},
        headers=ah,
    )
    tc.post(
        "/users",
        json={"username": "s5_view", "password": "Stage5View!99", "role": "viewer"},
        headers=ah,
    )
    rh = {
        "Authorization": f"Bearer {tc.post('/auth/login', json={'username': 's5_rev', 'password': 'Stage5Rev!99'}).json()['access_token']}"
    }
    vh = {
        "Authorization": f"Bearer {tc.post('/auth/login', json={'username': 's5_view', 'password': 'Stage5View!99'}).json()['access_token']}"
    }
    return app, tc, ah, rh, vh, db_path, ds


def _seed_alert_and_event(
    app,
    *,
    source_type: str = "REAL",
    is_replay: bool = False,
    participant_id: str | None = "P001",
    person_timeout_seconds: float = 60.0,
) -> tuple[str, str]:
    svc = app.state.service
    now = datetime.now(timezone.utc)
    sid = f"sess_{source_type.lower()}_{now.microsecond}"
    aid = f"alt_{now.microsecond}_{int(is_replay)}"
    svc.repo.upsert_live_session(
        session_id=sid,
        source_type=source_type,
        source_name="unit_test",
        device_id="esp32s3_rx_01",
        participant_id=participant_id,
        environment_id="room_bed",
        receiver_placement="desk",
        data_path=None,
        total_frame_count=200,
        validation_passed=True,
        is_replay=is_replay,
        started_at_utc=now.isoformat(),
        ended_at_utc=now.isoformat(),
    )
    svc.repo.save_alert(
        alert_id=aid,
        session_id=sid,
        created_at_utc=now.isoformat(),
        alert_text="Suspected fall: human check required",
        predicted_activity="suspected_fall",
        confidence_score=0.85,
        confidence_category="high",
        signal_quality=0.92,
        verification_evidence={"stage1_rule": "signal_only"},
        source_type=source_type,
        is_replay=is_replay,
        model_version="none",
        stage1_rule="signal_only",
        external_notification_status="PENDING",
    )
    ev = svc.emergency_repo.create_emergency_event(
        alert_id=aid,
        session_id=sid,
        participant_id=participant_id,
        environment_id="room_bed",
        source_type=source_type,
        is_replay=is_replay,
        ai_verification_status="VERIFIED_SUSPECTED",
        person_timeout_seconds=person_timeout_seconds,
        created_at_utc=now,
    )
    return aid, ev["event_id"]


def test_additive_migration_preserves_existing_rows_and_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    init_database(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO environments (environment_id, name, created_at_utc) VALUES ('env_1', 'Hallway', '2026-01-01T00:00:00+00:00')"
        )
        conn.commit()
    # Re-run init_database twice
    init_database(db_path)
    init_database(db_path)
    with sqlite3.connect(db_path) as conn:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert {
            "users",
            "alerts",
            "reviews",
            "environments",
            "schema_migrations",
            "guardians",
            "guardian_assignments",
            "emergency_events",
            "person_response_history",
            "guardian_responses",
            "guardian_response_tokens",
            "notification_logs",
        } <= tables
        assert conn.execute("SELECT COUNT(*) FROM environments").fetchone()[0] == 1
        assert conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall() == [
            (v,) for v, _, _ in MIGRATIONS
        ]


def test_guardian_crud_rbac_pii_masking_and_secret_protection(tmp_path: Path, monkeypatch) -> None:
    _, tc, ah, rh, vh, _, _ = _setup_app(tmp_path, monkeypatch)

    # Viewer cannot create/edit/delete guardians
    assert tc.post("/guardians", json={"full_name": "X", "relationship": "Son"}, headers=vh).status_code == 403
    assert tc.post("/guardians", json={"full_name": "X", "relationship": "Son"}, headers=rh).status_code == 403

    created = tc.post(
        "/guardians",
        json={
            "full_name": "Priya Nair",
            "relationship": "Daughter",
            "email": "priya@example.org",
            "phone": "+919876543210",
            "preferred_channel": "email",
            "notify_on_needs_help": True,
            "notify_on_unresponsive": True,
        },
        headers=ah,
    ).json()
    gid = created["guardian_id"]
    assert created["is_verified"] == 0

    # Viewer sees masked email/phone ONLY!
    vg = tc.get("/guardians", headers=vh).json()["guardians"][0]
    assert vg["email"] == mask_email("priya@example.org")
    assert "priya@example.org" not in str(vg)
    assert "9876543210" not in str(vg)

    # Verify -> changing email resets verification flag
    ver = tc.post(f"/guardians/{gid}/verify", headers=ah).json()
    assert ver["is_verified"] == 1
    upd = tc.post(f"/guardians/{gid}", json={"email": "priya.new@example.org"}, headers=ah).json()
    assert upd["is_verified"] == 0

    # Assign & unassign participant
    asgn = tc.post("/guardian-assignments", json={"guardian_id": gid, "participant_id": "P001", "priority": 1}, headers=ah)
    assert asgn.status_code == 200
    assert len(tc.get("/guardian-assignments?participant_id=P001", headers=vh).json()["assignments"]) == 1

    # Non-secret SMTP status NEVER leaks username/password
    st = tc.get("/notifications/status", headers=vh).json()
    assert "SuperSecretPW" not in str(st)
    assert "bot@example.test" not in str(st)
    assert st["configured"] is True
    assert st["sms_status"] == "NOT_IMPLEMENTED"

    # Delete guardian cleanly
    assert tc.delete(f"/guardians/{gid}", headers=ah).status_code == 200


def test_replay_alerts_blocked_from_real_smtp_notifications(tmp_path: Path, monkeypatch) -> None:
    _, tc, ah, rh, _, _, _ = _setup_app(tmp_path, monkeypatch)

    g = tc.post(
        "/guardians",
        json={"full_name": "Caregiver One", "relationship": "Caregiver", "email": "cg@example.org"},
        headers=ah,
    ).json()
    tc.post(f"/guardians/{g['guardian_id']}/verify", headers=ah)
    tc.post("/guardian-assignments", json={"guardian_id": g["guardian_id"], "participant_id": "P_SIM_01"}, headers=ah)

    # Trigger real SIMULATED replay through pipeline
    rep = tc.post(
        "/pipeline/replay",
        json={"mode": "simulated_demo", "seed": 101, "duration_seconds": 45.0},
        headers=rh,
    ).json()
    assert len(rep["alerts_raised"]) >= 1
    ev_id = rep["alerts_raised"][0]["event_id"]

    # Pressing "I need help" or manual notify on REPLAY must NEVER call SMTP!
    res = tc.post(f"/events/{ev_id}/person-response", json={"response": "needs_help"}, headers=rh).json()
    assert res["notification"]["skipped_replay"] is True
    assert _FakeSMTP.sent_messages == []

    # Notification log honestly records skipped_replay
    nlogs = tc.get(f"/notifications?event_id={ev_id}", headers=ah).json()["notifications"]
    assert any(n["status"] == "skipped_replay" for n in nlogs)


def test_real_person_confirmation_timeout_mock_smtp_and_retries(tmp_path: Path, monkeypatch) -> None:
    app, tc, ah, rh, vh, _, _ = _setup_app(tmp_path, monkeypatch)

    g = tc.post(
        "/guardians",
        json={"full_name": "Trusted Guardian", "relationship": "Son", "email": "son@example.org"},
        headers=ah,
    ).json()
    gid = g["guardian_id"]
    tc.post(f"/guardians/{gid}/verify", headers=ah)
    tc.post("/guardian-assignments", json={"guardian_id": gid, "participant_id": "P001"}, headers=ah)

    # 1. "I am OK" flow
    _, ev_ok = _seed_alert_and_event(app, source_type="REAL", is_replay=False, participant_id="P001")
    r_ok = tc.post(f"/events/{ev_ok}/person-response", json={"response": "ok"}, headers=vh).json()
    assert r_ok["event"]["person_response_status"] == "ok"
    assert r_ok["event"]["resolution_status"] == "resolved_ok"
    assert r_ok["event"]["operator_review_status"] == "not_reviewed"  # independent!
    assert _FakeSMTP.sent_messages == []

    # 2. "I need help" flow -> mocked SMTP sends email ONCE (idempotent!)
    _, ev_help = _seed_alert_and_event(app, source_type="REAL", is_replay=False, participant_id="P001")
    r_help = tc.post(f"/events/{ev_help}/person-response", json={"response": "needs_help"}, headers=vh).json()
    assert r_help["notification"]["sent"] == 1
    assert len(_FakeSMTP.sent_messages) == 1
    assert "guardian_token=" in _FakeSMTP.sent_messages[0]["body"]
    assert "NOT a medical or emergency device" in _FakeSMTP.sent_messages[0]["body"]

    # Duplicate trigger must NOT resend
    dup = tc.post(f"/events/{ev_help}/notify", json={"trigger_reason": "person_needs_help"}, headers=rh).json()
    assert dup["sent"] == 0
    assert len(_FakeSMTP.sent_messages) == 1

    # 3. Timeout -> unresponsive -> SMTP failure masked (NO password leaked!)
    _, ev_to = _seed_alert_and_event(app, source_type="REAL", is_replay=False, participant_id="P001")
    with sqlite3.connect(app.state.service.repo.db_path) as conn:
        past = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
        conn.execute("UPDATE emergency_events SET person_response_deadline_utc = ? WHERE event_id = ?", (past, ev_to))
        conn.commit()
    _FakeSMTP.fail_times = 5
    exp = tc.post("/events/process-timeouts", headers=rh).json()
    assert exp["expired_count"] == 1
    tl = tc.get(f"/events/{ev_to}", headers=ah).json()
    assert tl["event"]["person_response_status"] == "unresponsive"
    assert tl["notifications"][0]["status"] == "failed"
    assert tl["notifications"][0]["attempt_count"] >= 2
    assert "SuperSecretPW" not in (tl["notifications"][0]["error_message"] or "")


def test_guardian_response_link_three_options_and_separate_states(tmp_path: Path, monkeypatch) -> None:
    app, tc, ah, rh, _, db_path, _ = _setup_app(tmp_path, monkeypatch)

    g = tc.post(
        "/guardians",
        json={"full_name": "Elena Vance", "relationship": "Sister", "email": "elena@example.org"},
        headers=ah,
    ).json()
    gid = g["guardian_id"]
    _, ev_id = _seed_alert_and_event(app, source_type="REAL", is_replay=False, participant_id="P001")

    lnk = tc.post(f"/events/{ev_id}/guardian-link", json={"guardian_id": gid}, headers=rh).json()
    raw_tok = lnk["token"]

    # Plaintext token must NEVER be stored in SQLite!
    with sqlite3.connect(db_path) as conn:
        raw_dump = str(conn.execute("SELECT * FROM guardian_response_tokens").fetchall())
    assert raw_tok not in raw_dump

    # Invalid token rejected with 401
    assert tc.get("/guardian-response/invalid_token_value_123456").status_code == 401

    # Option B: preferred hospital (never claims contacted/dispatched!)
    opt_b = tc.post(
        f"/guardian-response/{raw_tok}",
        json={
            "action": "preferred_hospital",
            "hospital_name": "City Care Hospital",
            "hospital_address": "12 Oak St",
            "hospital_contact": "555-0199",
        },
    )
    assert opt_b.status_code == 200
    ev_b = opt_b.json()
    assert ev_b["preferred_hospital_name"] == "City Care Hospital"
    assert ev_b["hospital_contact_status"] == "manual_contact_required"
    assert ev_b["resolution_status"] == "unresolved_emergency"

    # Option C without verifying safety -> MUST STAY UNRESOLVED!
    opt_c1 = tc.post(
        f"/guardian-response/{raw_tok}",
        json={
            "action": "handle_personally",
            "person_contacted": True,
            "person_safety_verified": False,
            "assistance_still_required": True,
        },
    ).json()
    assert opt_c1["guardian_ack_status"] == "handled_personally"
    assert opt_c1["resolution_status"] == "unresolved_emergency"

    # Option C WITH verified safety & no further assistance -> resolves cleanly, while operator_review stays separate!
    opt_c2 = tc.post(
        f"/guardian-response/{raw_tok}",
        json={
            "action": "handle_personally",
            "person_contacted": True,
            "person_safety_verified": True,
            "assistance_still_required": False,
        },
    ).json()
    assert opt_c2["resolution_status"] == "resolved_after_check"
    assert opt_c2["operator_review_status"] == "not_reviewed"
    assert opt_c2["ai_verification_status"] == "VERIFIED_SUSPECTED"


def test_timeout_settings_persist_and_frontend_compiles(tmp_path: Path, monkeypatch) -> None:
    _, tc, ah, _, _, db_path, ds = _setup_app(tmp_path, monkeypatch)
    r = tc.post(
        "/settings",
        json={"person_response_timeout_seconds": 90, "guardian_response_timeout_seconds": 240},
        headers=ah,
    )
    assert r.status_code == 200

    app2 = create_app(db_path=db_path, datasets_dir=ds)
    tc2 = TestClient(app2)
    tok2 = tc2.post("/auth/login", json={"username": "s5_admin", "password": "Stage5Admin!99"}).json()["access_token"]
    s2 = tc2.get("/settings", headers={"Authorization": f"Bearer {tok2}"}).json()
    assert s2["person_response_timeout_seconds"] == 90.0
    assert s2["guardian_response_timeout_seconds"] == 240.0

    for rel in (
        "backend/alerts/notifier.py",
        "backend/database/emergency_repo.py",
        "backend/database/schema.py",
        "backend/api/service.py",
        "backend/api/app.py",
        "frontend/api_client.py",
        "frontend/app.py",
        "frontend/views/guardians.py",
        "frontend/views/emergency.py",
        "frontend/views/simple_home.py",
        "frontend/views/settings.py",
    ):
        py_compile.compile(rel, doraise=True)
