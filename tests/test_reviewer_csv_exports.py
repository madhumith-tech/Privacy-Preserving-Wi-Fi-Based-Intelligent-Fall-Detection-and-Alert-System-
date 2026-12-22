"""Tests for reviewer-only sanitized CSV exports in Advanced view and FastAPI."""

from __future__ import annotations

import csv
import io
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.csv_exports import sanitize_csv_cell
from frontend.api_client import WiFiSenseAPIClient
from frontend.views.alerts import render_alerts


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _parse_csv_bytes(raw: bytes) -> tuple[list[str], list[dict[str, str]]]:
    text = raw.decode("utf-8")
    reader = list(csv.reader(io.StringIO(text)))
    assert len(reader) >= 1
    header = reader[0]
    rows = [dict(zip(header, r)) for r in reader[1:]]
    return header, rows


def test_csv_formula_injection_sanitizer() -> None:
    assert sanitize_csv_cell(None) == ""
    assert sanitize_csv_cell("normal note") == "normal note"
    assert sanitize_csv_cell(0.85) == "0.85"
    for payload in (
        "=CMD|'/C calc'!A0",
        "+1+1",
        "-2+3",
        "@SUM(1+1)",
        "\t=1+1",
        "\r=1+1",
        " =HYPERLINK(\"http://bad.test\")",
    ):
        escaped = sanitize_csv_cell(payload)
        assert escaped.startswith("'")
        assert escaped[1:] == payload


def test_csv_exports_auth_rbac_sanitization_and_demo_isolation(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WIFISENSE_DEMO_MODE", "true")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "csv_export_test_secret_key_32_bytes_min")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "csv_export_test_totp_key_32_bytes_min_0")
    monkeypatch.setenv("WIFISENSE_DEMO_VIEWER_USER", "demo_viewer")
    monkeypatch.setenv("WIFISENSE_DEMO_VIEWER_PASSWORD", "DemoViewerExport!2026")
    monkeypatch.setenv("WIFISENSE_DEMO_REVIEWER_USER", "demo_reviewer")
    monkeypatch.setenv("WIFISENSE_DEMO_REVIEWER_PASSWORD", "DemoReviewerExport!2026")

    app = create_app(
        db_path=tmp_path / "ignored.db",
        config_path="config/default_config.yaml",
        models_dir=tmp_path / "empty_models",
        datasets_dir=tmp_path / "empty_ds",
        evaluation_dir=tmp_path / "empty_eval",
    )
    try:
        client = TestClient(app)
        viewer_h = _login(client, "demo_viewer", "DemoViewerExport!2026")
        reviewer_h = _login(client, "demo_reviewer", "DemoReviewerExport!2026")

        # 1. Missing or invalid token -> 401
        for name in ("alerts", "events", "reviews", "replay_sessions"):
            assert client.get(f"/exports/{name}.csv").status_code == 401
            assert (
                client.get(f"/exports/{name}.csv", headers={"Authorization": "Bearer bad.token"}).status_code
                == 401
            )

        # 2. Viewer -> 403
        for name in ("alerts", "events", "reviews", "replay_sessions"):
            assert client.get(f"/exports/{name}.csv", headers=viewer_h).status_code == 403

        # 3. Unknown export -> 404 for reviewer
        assert client.get("/exports/users.csv", headers=reviewer_h).status_code == 404

        # 4. Existing blocked demo route remains blocked
        assert client.get("/datasets/1/export", headers=reviewer_h).status_code == 403

        # Seed a review with formula injection + synthetic REAL/guardian/location canaries directly in DB
        alerts_resp = client.get("/alerts", headers=reviewer_h).json()["alerts"]
        assert len(alerts_resp) >= 1
        sim_alert_id = alerts_resp[0]["alert_id"]
        client.post(f"/alerts/{sim_alert_id}/acknowledge", json={}, headers=reviewer_h)
        client.post(
            f"/alerts/{sim_alert_id}/review",
            json={"review_status": "false_alarm", "notes": "=CMD|'/C calc'!A0"},
            headers=reviewer_h,
        )

        # Update person response with formula payload
        events_resp = client.get("/events", headers=reviewer_h).json()["events"]
        assert len(events_resp) >= 1
        sim_event_id = events_resp[0]["event_id"]
        client.post(
            f"/events/{sim_event_id}/person-response",
            json={"response": "ok", "notes": "+1+1"},
            headers=reviewer_h,
        )

        # Inject forbidden REAL session/alert/event + sensitive location/contact canaries into SQLite
        with app.state.service.repo._connect() as conn:  # noqa: SLF001
            conn.execute(
                """
                INSERT INTO sessions (
                    session_id, source_type, source_name, device_id, participant_id,
                    environment_id, receiver_placement, data_path, frame_count,
                    validation_passed, is_replay, started_at_utc, ended_at_utc
                ) VALUES (?, 'REAL', 'esp32', 'sim_rx_01', 'DEMO_RESIDENT_01',
                          'demo_room_01', 'secret_hallway_placement', '/secret/server/path.csv',
                          100, 1, 0, '2026-02-01T00:00:00+00:00', '2026-02-01T00:01:00+00:00')
                """,
                ("real_canary_sess",),
            )
            conn.execute(
                """
                INSERT INTO alerts (
                    alert_id, session_id, created_at_utc, alert_text, predicted_activity,
                    confidence_score, confidence_category, signal_quality,
                    verification_evidence_json, source_type, is_replay, model_version,
                    stage1_rule, acknowledged, review_status, external_notification_status
                ) VALUES (?, 'real_canary_sess', '2026-02-01T00:00:10+00:00',
                          'REAL_CANARY_ALERT', 'fall_like', 0.9, 'high', 0.95, '{}',
                          'REAL', 0, 'v_canary', 'signal_only', 0, 'not_reviewed', 'not_sent')
                """,
                ("real_canary_alert",),
            )
            conn.execute(
                """
                INSERT INTO emergency_events (
                    event_id, alert_id, session_id, participant_id, environment_id,
                    source_type, is_replay, person_response_deadline_utc,
                    preferred_hospital_name, preferred_hospital_address,
                    preferred_hospital_contact, preferred_hospital_location_note,
                    location_status, created_at_utc, updated_at_utc
                ) VALUES (?, 'real_canary_alert', 'real_canary_sess', 'DEMO_RESIDENT_01',
                          'demo_room_01', 'REAL', 0, '2026-02-01T00:05:00+00:00',
                          'CANARY_HOSPITAL', '999 Canary Road', '+919999999999',
                          '12.9716,77.5946', 'gps_canary',
                          '2026-02-01T00:00:10+00:00', '2026-02-01T00:00:10+00:00')
                """,
                ("real_canary_event",),
            )
            conn.execute(
                """
                INSERT INTO guardians (
                    guardian_id, full_name, relationship, email, phone,
                    created_by, created_at_utc, updated_at_utc
                ) VALUES (?, 'Private Guardian Name', 'Sibling',
                          'private.guardian@example.com', '+918888888888',
                          'test', '2026-02-01T00:00:00+00:00', '2026-02-01T00:00:00+00:00')
                """,
                ("g_canary",),
            )
            conn.execute(
                """
                INSERT INTO location_records (
                    record_id, participant_id, environment_id, location_type,
                    latitude, longitude, accuracy_meters, source_label,
                    consent_recorded, notes, recorded_by, recorded_at_utc
                ) VALUES (?, 'DEMO_RESIDENT_01', 'demo_room_01', 'gps',
                          12.9716, 77.5946, 5.0, 'gps', 1,
                          'Home GPS Canary', 'test', '2026-02-01T00:00:00+00:00')
                """,
                ("loc_canary",),
            )
            conn.commit()

        # 5. Reviewer downloads all 4 CSVs and validates schema, demo isolation, formula escaping, and PII exclusion
        forbidden_substrings = (
            "REAL_CANARY_ALERT",
            "real_canary_sess",
            "real_canary_alert",
            "real_canary_event",
            "private.guardian@example.com",
            "+918888888888",
            "Private Guardian Name",
            "CANARY_HOSPITAL",
            "999 Canary Road",
            "12.9716",
            "77.5946",
            "Home GPS Canary",
            "/secret/server/path.csv",
            "secret_hallway_placement",
            "password_hash",
            "secret_ciphertext",
            "DemoReviewerExport!2026",
            "DemoViewerExport!2026",
        )

        expected_files = ("alerts", "events", "reviews", "replay_sessions")
        parsed: dict[str, tuple[list[str], list[dict[str, str]]]] = {}
        for name in expected_files:
            r = client.get(f"/exports/{name}.csv", headers=reviewer_h)
            assert r.status_code == 200, r.text
            assert r.headers["content-type"].startswith("text/csv")
            assert f'filename="{name}.csv"' in r.headers.get("content-disposition", "")
            raw_text = r.content.decode("utf-8")
            for forbidden in forbidden_substrings:
                assert forbidden not in raw_text, f"Forbidden canary {forbidden!r} leaked into {name}.csv"
            hdr, rows = _parse_csv_bytes(r.content)
            assert len(rows) >= 1
            for row in rows:
                if "source_type" in row:
                    assert row["source_type"] == "SIMULATED"
                if name == "replay_sessions":
                    assert row["is_replay"] == "1"
            parsed[name] = (hdr, rows)

        # Formula injection neutralization confirmed
        _, rev_rows = parsed["reviews"]
        assert rev_rows[0]["notes"] == "'=CMD|'/C calc'!A0"
        _, ev_rows = parsed["events"]
        assert ev_rows[0]["person_response_note"] == "'+1+1"

        # Excluded sensitive columns never exist in headers
        for hdr, _ in parsed.values():
            lowered = {c.lower() for c in hdr}
            assert lowered.isdisjoint(
                {
                    "password_hash",
                    "token_sha256",
                    "secret_ciphertext",
                    "email",
                    "phone",
                    "latitude",
                    "longitude",
                    "data_path",
                    "location_status",
                    "preferred_hospital_address",
                    "preferred_hospital_contact",
                    "preferred_hospital_name",
                    "receiver_placement",
                    "environment_id",
                }
            )
    finally:
        if app.state.demo_root is not None:
            shutil.rmtree(app.state.demo_root, ignore_errors=True)


def test_streamlit_alerts_ui_hides_downloads_for_viewer_and_renders_for_reviewer(
    monkeypatch, tmp_path: Path
) -> None:
    import frontend.views.alerts as alerts_view

    monkeypatch.setenv("WIFISENSE_DEMO_MODE", "true")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "ui_csv_test_secret_key_32_bytes_minimum")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "ui_csv_test_totp_key_32_bytes_minimum_0")
    monkeypatch.setenv("WIFISENSE_DEMO_VIEWER_USER", "demo_viewer")
    monkeypatch.setenv("WIFISENSE_DEMO_VIEWER_PASSWORD", "DemoViewerUI!2026")
    monkeypatch.setenv("WIFISENSE_DEMO_REVIEWER_USER", "demo_reviewer")
    monkeypatch.setenv("WIFISENSE_DEMO_REVIEWER_PASSWORD", "DemoReviewerUI!2026")

    import streamlit_app

    streamlit_app.ensure_backend_running.clear()
    try:
        state = streamlit_app.ensure_backend_running(preferred_port=18146)
        assert state["ok"] is True, state
        base_url = str(state["url"])

        viewer_client = WiFiSenseAPIClient(base_url=base_url)
        v_login = viewer_client.login("demo_viewer", "DemoViewerUI!2026")
        viewer_client.token = v_login["access_token"]

        reviewer_client = WiFiSenseAPIClient(base_url=base_url)
        r_login = reviewer_client.login("demo_reviewer", "DemoReviewerUI!2026")
        reviewer_client.token = r_login["access_token"]

        # Capture st.download_button calls cleanly without altering existing UI behavior
        downloads_seen: list[dict] = []

        def _fake_download_button(**kwargs):
            downloads_seen.append(kwargs)
            return False

        monkeypatch.setattr(alerts_view.st, "download_button", _fake_download_button)

        # Viewer: zero download buttons rendered
        render_alerts(viewer_client, "viewer")
        assert downloads_seen == []

        # Reviewer: all 4 CSV download buttons rendered and fetch valid CSV over HTTP 127.0.0.1
        render_alerts(reviewer_client, "reviewer")
        filenames = [d["file_name"] for d in downloads_seen]
        assert filenames == ["alerts.csv", "events.csv", "reviews.csv", "replay_sessions.csv"]
        for d in downloads_seen:
            assert d["mime"] == "text/csv"
            payload = d["data"]()
            assert isinstance(payload, bytes) and len(payload) > 0
            hdr, _ = _parse_csv_bytes(payload)
            assert len(hdr) >= 5
    finally:
        streamlit_app.ensure_backend_running.clear()
