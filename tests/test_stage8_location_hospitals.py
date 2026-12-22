"""Stage 8 tests: location consent, bounds, stale markers, viewer redaction, access logs, hospital distance, mocked OSM Overpass, and notification location rules."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.alerts.notifier import SMTPConfig, SMTPNotifier, build_guardian_alert_email
from backend.api.app import create_app
from backend.services.location_hospital import (
    LocationHospitalRepository,
    haversine_km,
    query_overpass_hospitals,
)


class _FakeSMTP:
    """In-memory mock SMTP server (never contacts any external mail server)."""

    sent_messages: list[dict[str, str]] = []

    def __init__(self, host: str, port: int, timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout

    def starttls(self) -> None:
        return None

    def login(self, user: str, pw: str) -> None:
        return None

    def send_message(self, msg) -> dict:
        _FakeSMTP.sent_messages.append(
            {
                "to": str(msg["To"]),
                "subject": str(msg["Subject"]),
                "body": msg.get_content(),
            }
        )
        return {}

    def quit(self) -> None:
        return None


def _setup_stage8_app(tmp_path: Path, monkeypatch, *, enable_smtp: bool = True):
    _FakeSMTP.sent_messages = []
    monkeypatch.setenv("WIFISENSE_ADMIN_USER", "s8_admin")
    monkeypatch.setenv("WIFISENSE_ADMIN_PASSWORD", "Stage8Admin!99")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "stage8_test_secret_key_32_bytes_min")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "stage8_test_totp_key_distinct_32bytes")

    notifier = SMTPNotifier(
        config=SMTPConfig(
            enabled=enable_smtp,
            host="smtp.mock.local",
            port=587,
            username="bot@mock.local",
            password="MockSecretPW!",
            from_address="alerts@mock.local",
            use_tls=True,
            max_retries=1,
        ),
        smtp_factory=_FakeSMTP,
    )
    ds = tmp_path / "datasets"
    ds.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "s8.db"
    app = create_app(
        db_path=db_path,
        config_path="config/default_config.yaml",
        models_dir="trained_models",
        datasets_dir=ds,
        evaluation_dir="evaluation",
        notifier=notifier,
    )
    tc = TestClient(app)
    ah = {
        "Authorization": f"Bearer {tc.post('/auth/login', json={'username': 's8_admin', 'password': 'Stage8Admin!99'}).json()['access_token']}"
    }
    tc.post("/users", json={"username": "s8_rev", "password": "Stage8Rev!99", "role": "reviewer"}, headers=ah)
    tc.post("/users", json={"username": "s8_view", "password": "Stage8View!99", "role": "viewer"}, headers=ah)
    rh = {
        "Authorization": f"Bearer {tc.post('/auth/login', json={'username': 's8_rev', 'password': 'Stage8Rev!99'}).json()['access_token']}"
    }
    vh = {
        "Authorization": f"Bearer {tc.post('/auth/login', json={'username': 's8_view', 'password': 'Stage8View!99'}).json()['access_token']}"
    }
    return app, tc, ah, rh, vh, db_path


def test_location_consent_required_and_lat_lon_bounds(tmp_path: Path, monkeypatch) -> None:
    _, tc, ah, rh, _, _ = _setup_stage8_app(tmp_path, monkeypatch)

    # GPS without explicit consent must fail
    no_consent = tc.post(
        "/locations",
        json={
            "location_type": "gps",
            "participant_id": "P001",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "consent_recorded": False,
        },
        headers=rh,
    )
    assert no_consent.status_code == 400
    assert "consent" in no_consent.json()["detail"].lower()

    # Invalid bounds must fail even when consent is True
    for bad_payload in (
        {"location_type": "gps", "latitude": 91.0, "longitude": 10.0, "consent_recorded": True},
        {"location_type": "gps", "latitude": -95.0, "longitude": 10.0, "consent_recorded": True},
        {"location_type": "gps", "latitude": 10.0, "longitude": 181.0, "consent_recorded": True},
        {"location_type": "gps", "latitude": 10.0, "longitude": None, "consent_recorded": True},
    ):
        r = tc.post("/locations", json=bad_payload, headers=ah)
        assert r.status_code == 400

    # Valid consented GPS succeeds
    ok_gps = tc.post(
        "/locations",
        json={
            "location_type": "gps",
            "participant_id": "P001",
            "latitude": 12.97164,
            "longitude": 77.59456,
            "consent_recorded": True,
            "notes": "Main Building Entrance",
        },
        headers=rh,
    )
    assert ok_gps.status_code == 200
    body = ok_gps.json()
    assert body["consent_recorded"] == 1
    assert body["is_stale"] is False


def test_viewer_redaction_and_location_access_logging(tmp_path: Path, monkeypatch) -> None:
    _, tc, ah, rh, vh, _ = _setup_stage8_app(tmp_path, monkeypatch)
    tc.post(
        "/locations",
        json={
            "location_type": "gps",
            "participant_id": "P002",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "consent_recorded": True,
        },
        headers=ah,
    )

    # Viewer receives redacted coordinates & no map link
    v_res = tc.get("/locations?participant_id=P002", headers=vh).json()["locations"][0]
    assert v_res["latitude"] is None
    assert v_res["longitude"] is None
    assert v_res["maps_url"] is None
    assert v_res["coordinates_redacted"] is True

    # Reviewer receives full consented coords and triggers access log
    r_res = tc.get("/locations?participant_id=P002", headers=rh).json()["locations"][0]
    assert r_res["latitude"] == 12.9716
    assert r_res["coordinates_redacted"] is False

    # Viewer cannot read access logs; admin sees authorized_location_read log
    assert tc.get("/locations/access-logs", headers=vh).status_code == 403
    alogs = tc.get("/locations/access-logs", headers=ah).json()["logs"]
    assert any(l["actor"] == "s8_rev" and l["reason"] == "authorized_location_read" for l in alogs)


def test_stale_location_marker_and_configurable_threshold(tmp_path: Path, monkeypatch) -> None:
    _, tc, ah, _, _, db_path = _setup_stage8_app(tmp_path, monkeypatch)
    rec = tc.post(
        "/locations",
        json={
            "location_type": "configured_room",
            "participant_id": "P003",
            "environment_id": "room_living",
            "consent_recorded": True,
        },
        headers=ah,
    ).json()
    assert rec["is_stale"] is False

    # Backdate recorded_at_utc by 2 hours
    old_iso = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE location_records SET recorded_at_utc = ? WHERE record_id = ?", (old_iso, rec["record_id"]))
        conn.commit()

    # Default 86400s threshold -> still fresh; configurable threshold 60s -> stale!
    fresh_list = tc.get("/locations?participant_id=P003", headers=ah).json()["locations"]
    assert fresh_list[0]["is_stale"] is False

    tc.post("/settings", json={"location_stale_seconds": 60.0}, headers=ah)
    stale_payload = tc.get("/locations?participant_id=P003", headers=ah).json()
    assert stale_payload["stale_threshold_seconds"] == 60.0
    assert stale_payload["locations"][0]["is_stale"] is True
    assert stale_payload["locations"][0]["age_seconds"] >= 7000.0


def test_hospital_directory_distance_and_verified_listings(tmp_path: Path, monkeypatch) -> None:
    _, tc, ah, _, _, _ = _setup_stage8_app(tmp_path, monkeypatch)
    h1 = tc.post(
        "/hospitals",
        json={
            "name": "Far General Hospital",
            "address": "100 Outer Ring",
            "phone": "555-0200",
            "latitude": 13.0716,
            "longitude": 77.6946,
            "is_verified": True,
        },
        headers=ah,
    )
    h2 = tc.post(
        "/hospitals",
        json={
            "name": "Near Community Clinic",
            "address": "10 Center St",
            "phone": "555-0100",
            "latitude": 12.9750,
            "longitude": 77.5960,
            "is_verified": True,
        },
        headers=ah,
    )
    assert h1.status_code == 200 and h2.status_code == 200

    listed = tc.get("/hospitals?ref_lat=12.9716&ref_lon=77.5946", headers=ah).json()
    assert listed["osm_lookup_enabled"] is False
    names = [h["name"] for h in listed["hospitals"]]
    assert names == ["Near Community Clinic", "Far General Hospital"]
    expected_near = haversine_km(12.9716, 77.5946, 12.9750, 77.5960)
    assert listed["hospitals"][0]["distance_km"] == expected_near


def test_osm_overpass_off_by_default_consent_rounded_coords_and_error_handling(
    tmp_path: Path, monkeypatch
) -> None:
    captured_bodies: list[str] = []

    def _mock_ok_handler(request: httpx.Request) -> httpx.Response:
        captured_bodies.append(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "elements": [
                    {
                        "type": "node",
                        "lat": 12.972,
                        "lon": 77.595,
                        "tags": {"name": "Mock OSM Hospital", "phone": "555-9999"},
                    }
                ]
            },
        )

    def _mock_fail_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Simulated Overpass timeout")

    ok_transport = httpx.MockTransport(_mock_ok_handler)
    fail_transport = httpx.MockTransport(_mock_fail_handler)

    # 1. Disabled by default -> zero network calls
    res_off = query_overpass_hospitals(12.97164, 77.59456, transport=ok_transport)
    assert res_off["enabled"] is False and res_off["results"] == []
    assert captured_bodies == []

    # 2. Enabled but consent NOT documented -> refuses without network call
    res_noconsent = query_overpass_hospitals(
        12.97164, 77.59456, enabled=True, consent_documented=False, transport=ok_transport
    )
    assert res_noconsent["consent_required"] is True and res_noconsent["results"] == []
    assert captured_bodies == []

    # 3. Enabled WITH consent -> sends ONLY rounded coordinates (12.97, 77.59)
    res_ok = query_overpass_hospitals(
        12.97164,
        77.59456,
        enabled=True,
        consent_documented=True,
        coord_precision=2,
        trust_env=False,
        transport=ok_transport,
    )
    assert len(captured_bodies) == 1
    assert "12.97%2C77.59" in captured_bodies[0] or "12.97,77.59" in captured_bodies[0]
    assert "12.97164" not in captured_bodies[0] and "77.59456" not in captured_bodies[0]
    assert res_ok["queried_latitude"] == 12.97
    assert res_ok["queried_longitude"] == 77.59
    assert len(res_ok["results"]) == 1
    assert res_ok["results"][0]["is_verified"] is False

    # 4. Network error handled cleanly without raising
    res_err = query_overpass_hospitals(
        12.97164,
        77.59456,
        enabled=True,
        consent_documented=True,
        transport=fail_transport,
    )
    assert res_err["results"] == []
    assert "ReadTimeout" in res_err["message"]

    # 5. API endpoint requires BOTH admin setting AND documented consent
    _, tc, ah, rh, _, _ = _setup_stage8_app(tmp_path, monkeypatch)
    r_api_off = tc.get(
        "/hospitals/search-osm?latitude=12.97&longitude=77.59&consent_documented=true",
        headers=rh,
    ).json()
    assert r_api_off["enabled"] is False
    tc.post("/settings", json={"osm_lookup_enabled": True, "osm_lookup_consent_recorded": True}, headers=ah)
    r_api_noconsent = tc.get(
        "/hospitals/search-osm?latitude=12.97&longitude=77.59&consent_documented=false",
        headers=rh,
    ).json()
    assert r_api_noconsent["consent_required"] is True


def test_notification_location_privacy_consent_real_only_precision_and_mock_smtp(
    tmp_path: Path, monkeypatch
) -> None:
    app, tc, ah, rh, _, _ = _setup_stage8_app(tmp_path, monkeypatch)
    svc = app.state.service

    # Helper creates guardian & assignment
    g = tc.post(
        "/guardians",
        json={
            "full_name": "Authorized Caregiver",
            "relationship": "Spouse",
            "email": "care@example.org",
            "notify_on_needs_help": True,
        },
        headers=ah,
    ).json()
    gid = g["guardian_id"]
    tc.post(f"/guardians/{gid}/verify", headers=ah)
    tc.post("/guardian-assignments", json={"guardian_id": gid, "participant_id": "P_LOC"}, headers=ah)

    # Seed REAL event WITHOUT location consent -> room & coords MUST NOT be in email
    svc.repo.upsert_environment("secret_bed_zone", "Master Suite Secret", "Private room", actor="s8_admin")
    now = datetime.now(timezone.utc)
    for idx in (1, 2, 3):
        sid = f"sess_real_{idx}"
        aid = f"alt_real_{idx}"
        svc.repo.upsert_live_session(
            session_id=sid,
            source_type="REAL",
            source_name="esp32",
            device_id="esp32s3_rx_01",
            participant_id="P_LOC",
            environment_id="secret_bed_zone",
            receiver_placement="desk",
            data_path=None,
            total_frame_count=100,
            validation_passed=True,
            is_replay=False,
            started_at_utc=now.isoformat(),
            ended_at_utc=now.isoformat(),
        )
        svc.repo.save_alert(
            alert_id=aid,
            session_id=sid,
            created_at_utc=now.isoformat(),
            alert_text="Suspected fall: human check required",
            predicted_activity="fall_like",
            confidence_score=0.9,
            confidence_category="high",
            signal_quality=0.95,
            verification_evidence={},
            source_type="REAL",
            is_replay=False,
            model_version="none",
            stage1_rule="signal_only",
            external_notification_status="PENDING",
        )
        svc.emergency_repo.create_emergency_event(
            alert_id=aid,
            session_id=sid,
            participant_id="P_LOC",
            environment_id="secret_bed_zone",
            source_type="REAL",
            is_replay=False,
        )

    events = tc.get("/events", headers=ah).json()["events"]
    ev1 = next(e["event_id"] for e in events if e["alert_id"] == "alt_real_1")
    ev2 = next(e["event_id"] for e in events if e["alert_id"] == "alt_real_2")
    ev3 = next(e["event_id"] for e in events if e["alert_id"] == "alt_real_3")

    # 1. Dispatch BEFORE consent -> location MUST be absent; non-medical phrasing checked
    tc.post(f"/events/{ev1}/person-response", json={"response": "needs_help"}, headers=rh)
    assert len(_FakeSMTP.sent_messages) == 1
    body1 = _FakeSMTP.sent_messages[0]["body"]
    assert "Possible fall detected, please check on P_LOC." in body1
    assert "does NOT claim or confirm that help or an ambulance was dispatched" in body1
    assert "Master Suite Secret" not in body1
    assert "secret_bed_zone" not in body1
    assert "Not shared" in body1

    # 2. Record consented GPS location + keep coords disabled by default (room label & address text only)
    tc.post(
        "/locations",
        json={
            "location_type": "gps",
            "participant_id": "P_LOC",
            "environment_id": "secret_bed_zone",
            "latitude": 12.97164,
            "longitude": 77.59456,
            "consent_recorded": True,
            "notes": "Apt 4B Maple Street",
        },
        headers=ah,
    )
    tc.post(f"/events/{ev2}/person-response", json={"response": "needs_help"}, headers=rh)
    assert len(_FakeSMTP.sent_messages) == 2
    body2 = _FakeSMTP.sent_messages[1]["body"]
    assert "Master Suite Secret" in body2
    assert "Apt 4B Maple Street" in body2
    assert "12.97164" not in body2 and "77.59456" not in body2  # Raw precision never leaked

    # 3. With coordinate rounding explicitly enabled (2 decimal places), rounded coords appear, exact never sent
    tc.post(
        "/settings",
        json={"location_notify_include_coords": True, "location_notify_precision_decimals": 2},
        headers=ah,
    )
    tc.post(f"/events/{ev3}/person-response", json={"response": "needs_help"}, headers=rh)
    assert len(_FakeSMTP.sent_messages) == 3
    body3 = _FakeSMTP.sent_messages[2]["body"]
    assert "12.97, 77.59" in body3
    assert "12.97164" not in body3 and "77.59456" not in body3

    # 4. Direct builder guard: non-REAL event NEVER includes location even if caller sets flags
    _, replay_body = build_guardian_alert_email(
        event_id="evt_sim",
        participant_id="P_LOC",
        room_name="Room",
        source_type="SIMULATED",
        ai_verification_status="VERIFIED_SUSPECTED",
        person_response_status="needs_help",
        created_at_utc=now.isoformat(),
        response_url="http://127.0.0.1:8501/?guardian_token=abc",
        trigger_reason="person_needs_help",
        include_location=True,
        location_text="TOP_SECRET_COORDS 12.97164, 77.59456",
    )
    assert "TOP_SECRET_COORDS" not in replay_body
    assert "12.97164" not in replay_body
