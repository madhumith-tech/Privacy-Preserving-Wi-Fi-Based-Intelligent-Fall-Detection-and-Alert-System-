"""Tests for uploading a CSI .csv file and running it as a SIMULATED live demo replay."""

from __future__ import annotations

import csv
import io
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.service import MAX_UI_FILE_BYTES
from frontend.api_client import WiFiSenseAPIClient


def _auth(client: TestClient, username: str, password: str) -> dict[str, str]:
    r = client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _build_fall_like_csv_bytes(*, spoof_real_source: bool = True) -> bytes:
    """Build a valid 100 Hz CSI .csv (10 s) containing normal motion + spike + quiescence."""
    buf = io.StringIO(newline="")
    cols = ["timestamp_utc", "source_type", "sc_0", "sc_1", "sc_2", "sc_3", "sc_4", "sc_5"]
    writer = csv.writer(buf)
    writer.writerow(cols)
    t0 = datetime(2026, 2, 1, 0, 0, 0, tzinfo=timezone.utc)
    for idx in range(1000):  # 10.0 seconds @ 100 Hz
        ts = (t0 + timedelta(seconds=idx / 100.0)).isoformat()
        t_s = idx / 100.0
        if 3.0 <= t_s <= 3.3:
            amp = 150.0 if idx % 2 == 0 else 10.0
        elif t_s > 3.5:
            amp = 20.0
        else:
            amp = 20.0 + (idx % 5) * 1.5
        row = [ts, "REAL" if spoof_real_source else "SIMULATED"] + [round(amp + k * 0.2, 3) for k in range(6)]
        writer.writerow(row)
    return buf.getvalue().encode("utf-8")


def test_upload_demo_csv_auth_validation_and_simulated_replay(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WIFISENSE_DEMO_MODE", "true")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "csv_demo_upload_secret_key_32_bytes_ok")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "csv_demo_upload_totp_key_32_bytes_ok_0")
    monkeypatch.setenv("WIFISENSE_DEMO_VIEWER_USER", "demo_viewer")
    monkeypatch.setenv("WIFISENSE_DEMO_VIEWER_PASSWORD", "DemoViewerCsvUp!2026")
    monkeypatch.setenv("WIFISENSE_DEMO_REVIEWER_USER", "demo_reviewer")
    monkeypatch.setenv("WIFISENSE_DEMO_REVIEWER_PASSWORD", "DemoReviewerCsvUp!2026")

    app = create_app(
        db_path=tmp_path / "ignored.db",
        config_path="config/default_config.yaml",
        models_dir=tmp_path / "empty_models",
        datasets_dir=tmp_path / "empty_ds",
        evaluation_dir=tmp_path / "empty_eval",
    )
    try:
        client = TestClient(app)
        viewer_h = _auth(client, "demo_viewer", "DemoViewerCsvUp!2026")
        reviewer_h = _auth(client, "demo_reviewer", "DemoReviewerCsvUp!2026")

        csv_bytes = _build_fall_like_csv_bytes(spoof_real_source=True)

        # 1. Auth & RBAC checks
        assert (
            client.post("/pipeline/upload-demo-csv", files={"file": ("test.csv", csv_bytes)}).status_code
            == 401
        )
        assert (
            client.post(
                "/pipeline/upload-demo-csv",
                files={"file": ("test.csv", csv_bytes)},
                headers={"Authorization": "Bearer invalid.tok"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/pipeline/upload-demo-csv",
                files={"file": ("test.csv", csv_bytes)},
                headers=viewer_h,
            ).status_code
            == 403
        )

        # 2. Existing demo-mode restrictions remain intact
        assert (
            client.post(
                "/datasets/upload",
                files={"file": ("test.csv", csv_bytes)},
                data={"source_type": "SIMULATED"},
                headers=reviewer_h,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/pipeline/replay",
                json={"mode": "file", "file_path": "fake.csv"},
                headers=reviewer_h,
            ).status_code
            == 403
        )

        # 3. Validation failures -> 400
        for bad_name, payload in (
            ("bad.pkl", b"pickle"),
            ("../escape.csv", csv_bytes),
            ("notes.txt", csv_bytes),
            ("empty.csv", b""),
            ("nullbyte.csv", b"timestamp_utc,sc_0\n\x00"),
            ("bad_cols.csv", b"col_a,col_b\n1,2\n"),
        ):
            r_bad = client.post(
                "/pipeline/upload-demo-csv",
                files={"file": (bad_name, payload)},
                headers=reviewer_h,
            )
            assert r_bad.status_code == 400, f"Expected 400 for {bad_name}, got {r_bad.status_code}"

        # Size limit (> 20 MB) -> 400
        huge = b"a" * (MAX_UI_FILE_BYTES + 1)
        assert (
            client.post(
                "/pipeline/upload-demo-csv",
                files={"file": ("huge.csv", huge)},
                headers=reviewer_h,
            ).status_code
            == 400
        )

        # 4. Valid CSV upload & replay as SIMULATED (even when CSV had source_type=REAL)
        ok = client.post(
            "/pipeline/upload-demo-csv",
            files={"file": ("walk_fall.csv", csv_bytes)},
            headers=reviewer_h,
        )
        assert ok.status_code == 200, ok.text
        snap = ok.json()
        assert snap["is_replay"] is True
        assert snap["source_type"] == "SIMULATED"
        assert snap["source_name"] == "uploaded_demo_csv"
        assert snap["session_id"].startswith("csv_demo_")
        assert len(snap["decisions"]) >= 1

        # Updates /live/latest immediately and never leaks into REAL false alarms
        latest = client.get("/live/latest", headers=reviewer_h).json()["snapshot"]
        assert latest["session_id"] == snap["session_id"]
        assert latest["source_type"] == "SIMULATED"

        ov = client.get("/overview", headers=reviewer_h).json()
        assert ov["alert_stats"]["real_alerts"] == 0
        assert ov["alert_stats"]["real_false_alarms"] == 0
    finally:
        if app.state.demo_root is not None:
            shutil.rmtree(app.state.demo_root, ignore_errors=True)


def test_streamlit_client_and_live_view_upload_demo_csv(monkeypatch, tmp_path: Path) -> None:
    import frontend.views.live as live_view
    import streamlit_app

    monkeypatch.setenv("WIFISENSE_DEMO_MODE", "true")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "ui_csv_replay_secret_key_32_bytes_ok")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "ui_csv_replay_totp_key_32_bytes_ok_0")
    monkeypatch.setenv("WIFISENSE_DEMO_VIEWER_USER", "demo_viewer")
    monkeypatch.setenv("WIFISENSE_DEMO_VIEWER_PASSWORD", "DemoViewerLiveUI!2026")
    monkeypatch.setenv("WIFISENSE_DEMO_REVIEWER_USER", "demo_reviewer")
    monkeypatch.setenv("WIFISENSE_DEMO_REVIEWER_PASSWORD", "DemoReviewerLiveUI!2026")

    streamlit_app.ensure_backend_running.clear()
    try:
        state = streamlit_app.ensure_backend_running(preferred_port=18157)
        assert state["ok"] is True, state
        base_url = str(state["url"])

        rev_client = WiFiSenseAPIClient(base_url=base_url)
        login_res = rev_client.login("demo_reviewer", "DemoReviewerLiveUI!2026")
        rev_client.token = login_res["access_token"]

        snap = rev_client.upload_demo_csv_replay("sample_csi.csv", _build_fall_like_csv_bytes())
        assert snap["is_replay"] is True
        assert snap["source_type"] == "SIMULATED"
        assert snap["session_id"].startswith("csv_demo_")

        # Viewer must never see upload widgets on Live view
        seen_uploaders: list[str] = []
        monkeypatch.setattr(live_view.st, "file_uploader", lambda label, **kw: seen_uploaders.append(label) or None)
        live_view.render_live(rev_client, "viewer")
        assert seen_uploaders == []

        live_view.render_live(rev_client, "reviewer")
        assert any(".csv" in lbl for lbl in seen_uploaders)
    finally:
        streamlit_app.ensure_backend_running.clear()
