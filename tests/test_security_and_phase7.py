"""Phase 7 tests: auth, RBAC, rate limit, headers, injection, purge/delete, WebSocket, cross-eval, protocol."""

from __future__ import annotations

import html
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.security import TokenManager
from scripts.create_recording_session import create_session_manifest, validate_session_manifest
from scripts.run_cross_eval_scaffolding import build_simulated_multi_env_sessions
from backend.models.cross_eval import run_grouped_holdout_evaluation
from backend.features.config import FeatureConfig, FeatureSelectionConfig
from backend.models.config import ModelTrainingConfig
from backend.preprocessing.config import PreprocessingConfig
from scripts.run_replay_demo import run_demo


def _make_client_and_users(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("WIFISENSE_ADMIN_USER", "admin1")
    monkeypatch.setenv("WIFISENSE_ADMIN_PASSWORD", "AdminPass!123")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "phase7_test_secret_key_32_bytes_plus")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "phase7_test_totp_key_distinct_32_bytes")
    monkeypatch.setenv("WIFISENSE_MAX_LOGIN_ATTEMPTS", "3")
    monkeypatch.setenv("WIFISENSE_LOCKOUT_SECONDS", "30")

    ds = tmp_path / "datasets"
    ds.mkdir(parents=True, exist_ok=True)
    app = create_app(
        db_path=tmp_path / "p7.db",
        config_path="config/default_config.yaml",
        models_dir="trained_models",
        datasets_dir=ds,
        evaluation_dir="evaluation",
    )
    client = TestClient(app)

    admin_tok = client.post(
        "/auth/login", json={"username": "admin1", "password": "AdminPass!123"}
    ).json()["access_token"]
    ah = {"Authorization": f"Bearer {admin_tok}"}

    assert client.post(
        "/users",
        json={"username": "rev1", "password": "ReviewerPass!1", "role": "reviewer"},
        headers=ah,
    ).status_code == 200
    assert client.post(
        "/users",
        json={"username": "view1", "password": "ViewerPass!1", "role": "viewer"},
        headers=ah,
    ).status_code == 200

    rev_tok = client.post(
        "/auth/login", json={"username": "rev1", "password": "ReviewerPass!1"}
    ).json()["access_token"]
    view_tok = client.post(
        "/auth/login", json={"username": "view1", "password": "ViewerPass!1"}
    ).json()["access_token"]

    return app, client, ah, {"Authorization": f"Bearer {rev_tok}"}, {"Authorization": f"Bearer {view_tok}"}


def test_rbac_enforcement_headers_cors_and_expiring_tokens(tmp_path: Path, monkeypatch) -> None:
    app, client, admin_h, rev_h, view_h = _make_client_and_users(tmp_path, monkeypatch)

    # Public endpoints work without token & return security headers
    h = client.get("/health")
    assert h.status_code == 200
    assert h.headers["x-content-type-options"] == "nosniff"
    assert h.headers["x-frame-options"] == "DENY"
    assert h.headers["referrer-policy"] == "no-referrer"
    assert h.headers["cache-control"] == "no-store"

    # Protected endpoints require token
    for ep in ("/overview", "/live/latest", "/alerts", "/analytics", "/datasets", "/models", "/settings", "/logs"):
        assert client.get(ep).status_code == 401

    # Expired token rejected
    expired_tok, _ = app.state.token_manager.create_token("view1", "viewer", ttl_seconds=-10)
    assert client.get("/overview", headers={"Authorization": f"Bearer {expired_tok}"}).status_code == 401

    # Viewer is strictly read-only (cannot replay, review, upload, switch model, change settings, or read logs)
    assert client.get("/overview", headers=view_h).status_code == 200
    assert client.get("/logs", headers=view_h).status_code == 403
    assert client.post("/pipeline/replay", json={"mode": "simulated_demo"}, headers=view_h).status_code == 403
    assert client.post("/alerts/alt_fake/acknowledge", json={}, headers=view_h).status_code == 403
    assert client.post("/alerts/alt_fake/review", json={"review_status": "false_alarm"}, headers=view_h).status_code == 403
    assert client.post("/settings", json={"retention_days": 10}, headers=view_h).status_code == 403
    assert client.post("/models/rollback", json={}, headers=view_h).status_code == 403

    # Reviewer can replay and review alerts, but CANNOT touch admin endpoints
    rep = client.post(
        "/pipeline/replay",
        json={"mode": "simulated_demo", "seed": 101, "duration_seconds": 45.0},
        headers=rev_h,
    )
    assert rep.status_code == 200
    alert_id = rep.json()["alerts_raised"][0]["alert_id"]
    assert client.post(f"/alerts/{alert_id}/acknowledge", json={}, headers=rev_h).status_code == 200
    assert client.post(
        f"/alerts/{alert_id}/review",
        json={"review_status": "confirmed", "notes": "<script>alert(1)</script>"},
        headers=rev_h,
    ).status_code == 200

    assert client.get("/logs", headers=rev_h).status_code == 403
    assert client.post("/settings", json={"retention_days": 15}, headers=rev_h).status_code == 403
    assert client.post("/users", json={"username": "u2", "password": "Password!12", "role": "viewer"}, headers=rev_h).status_code == 403
    assert client.post("/retention/purge", json={"dry_run": True}, headers=rev_h).status_code == 403

    # Admin can update settings, read audit logs, and verify escaped/audit records
    assert client.post("/settings", json={"retention_days": 15}, headers=admin_h).status_code == 200
    logs = client.get("/logs", headers=admin_h).json()["logs"]
    actions = {l["action"] for l in logs}
    assert {"login_success", "user_created", "replay_completed", "alert_acknowledged", "alert_reviewed", "settings_updated"} <= actions

    # CORS restricts untrusted origins
    cors_bad = client.options(
        "/overview",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in cors_bad.headers


def test_login_rate_limiting_and_lockout(tmp_path: Path, monkeypatch) -> None:
    _, client, _, _, _ = _make_client_and_users(tmp_path, monkeypatch)
    for attempt in range(2):
        r = client.post("/auth/login", json={"username": "view1", "password": "WrongPassword"})
        assert r.status_code == 401
    # 3rd failure triggers lockout -> 429 with Retry-After
    r3 = client.post("/auth/login", json={"username": "view1", "password": "WrongPassword"})
    assert r3.status_code == 429
    assert "retry-after" in {k.lower(): v for k, v in r3.headers.items()}
    # Even valid password is locked out until Retry-After expires
    r4 = client.post("/auth/login", json={"username": "view1", "password": "ViewerPass!1"})
    assert r4.status_code == 429


def test_upload_safety_traversal_sql_injection_and_websocket(tmp_path: Path, monkeypatch) -> None:
    app, client, admin_h, _, view_h = _make_client_and_users(tmp_path, monkeypatch)

    # Path traversal in upload filename rejected
    trav = client.post(
        "/datasets/upload",
        files={"file": ("../evil.csv", b"timestamp_utc,subcarrier_0\n2026-01-01T00:00:00Z,10.0\n")},
        data={"source_type": "SIMULATED"},
        headers=admin_h,
    )
    assert trav.status_code == 400

    # Non-CSI / corrupt content rejected
    bad_content = client.post(
        "/datasets/upload",
        files={"file": ("not_csi.csv", b"col1,col2\nhello,world\n")},
        data={"source_type": "SIMULATED"},
        headers=admin_h,
    )
    assert bad_content.status_code == 400

    # Valid CSI upload succeeds with generated UUID filename in datasets/uploads/
    valid_csv = b"timestamp_utc,activity_label,subcarrier_0,subcarrier_1\n2026-01-01T00:00:00Z,walking,10.1,11.2\n"
    ok_up = client.post(
        "/datasets/upload",
        files={"file": ("my_capture.csv", valid_csv)},
        data={"source_type": "SIMULATED"},
        headers=admin_h,
    )
    assert ok_up.status_code == 200
    up_data = ok_up.json()
    assert up_data["generated_filename"].startswith("upload_")
    assert "my_capture" not in up_data["generated_filename"]
    assert Path(up_data["path"]).exists()

    # SQL injection string in session lookup/deletion & label notes handled safely via parameterized queries
    sqli = "'; DROP TABLE users; --"
    assert client.delete(f"/datasets/participants/{sqli}", headers=admin_h).status_code == 200
    assert client.get("/overview", headers=admin_h).status_code == 200  # users table intact

    # XSS string escaped safely helper check
    from frontend.app import _esc

    escaped = _esc("<script>alert('xss')</script>")
    assert "<script>" not in escaped and "&lt;script&gt;" in escaped

    # WebSocket requires valid token and streams live snapshot
    with pytest.raises(Exception):
        with client.websocket_connect("/ws/live"):
            pass

    view_tok = view_h["Authorization"].split()[1]
    with client.websocket_connect(f"/ws/live?token={view_tok}") as ws:
        msg = ws.receive_json()
        assert msg["status"] in {"no data", "ok"}
        ws.send_text("ping")
        msg2 = ws.receive_json()
        assert "status" in msg2


def test_retention_purge_dry_run_execution_and_participant_deletion(
    tmp_path: Path, monkeypatch
) -> None:
    app, client, admin_h, _, _ = _make_client_and_users(tmp_path, monkeypatch)
    svc = app.state.service

    # Insert an expired session (45 days old) and a recent session
    old_ts = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
    new_ts = datetime.now(timezone.utc).isoformat()
    old_file = svc.datasets_dir / "recordings" / "old_sess.jsonl"
    old_file.parent.mkdir(parents=True, exist_ok=True)
    old_file.write_text('{"dummy": 1}\n', encoding="utf-8")

    svc.repo.save_session(
        session_id="old_sess",
        source_type="SIMULATED",
        source_name="sim",
        device_id="sim_rx_01",
        participant_id="P_OLD",
        environment_id="room_a",
        receiver_placement="desk",
        data_path=str(old_file),
        frame_count=10,
        validation_passed=True,
        is_replay=True,
        started_at_utc=old_ts,
        ended_at_utc=old_ts,
    )
    svc.repo.save_session(
        session_id="new_sess",
        source_type="SIMULATED",
        source_name="sim",
        device_id="sim_rx_01",
        participant_id="P_NEW",
        environment_id="room_a",
        receiver_placement="desk",
        data_path=None,
        frame_count=10,
        validation_passed=True,
        is_replay=True,
        started_at_utc=new_ts,
        ended_at_utc=new_ts,
    )

    # Dry-run reports 1 session affected without deleting
    dry = client.post(
        "/retention/purge", json={"retention_days": 30, "dry_run": True}, headers=admin_h
    ).json()
    assert dry["sessions_affected"] == 1
    assert old_file.exists()

    # Execution deletes old_sess + file, keeps new_sess
    exe = client.post(
        "/retention/purge", json={"retention_days": 30, "dry_run": False}, headers=admin_h
    ).json()
    assert exe["sessions_affected"] == 1
    assert exe["files_deleted"] == 1
    assert not old_file.exists()
    assert svc.repo.get_session("new_sess") is not None

    # Delete participant P_NEW removes participant and its session
    del_p = client.delete("/datasets/participants/P_NEW", headers=admin_h).json()
    assert del_p["participant_deleted"] is True
    assert del_p["sessions_deleted"] == 1
    assert svc.repo.get_session("new_sess") is None


def test_model_rollback_and_replay_demo_script(tmp_path: Path, monkeypatch) -> None:
    _, client, admin_h, _, _ = _make_client_and_users(tmp_path, monkeypatch)
    mods = client.get("/models", headers=admin_h).json()["models"]
    versions = [m["version"] for m in mods]
    if len(versions) >= 2:
        alt = next(v for v in versions if v != "v0.1.0-zenodo7791532-baseline")
        sw = client.post("/models/switch", json={"version": alt}, headers=admin_h)
        assert sw.status_code == 200
        rb = client.post("/models/rollback", json={}, headers=admin_h)
        assert rb.status_code == 200
        assert rb.json()["active_version"] == "v0.1.0-zenodo7791532-baseline"

    demo_out = run_demo()
    assert demo_out["overview_before_activity"] == "no data"
    assert demo_out["acknowledged"] is True
    assert demo_out["review_status"] == "false_alarm"
    assert demo_out["real_false_alarms_after"] == 0


def test_cross_eval_scaffolding_and_protocol_manifest_checks(tmp_path: Path) -> None:
    sessions = build_simulated_multi_env_sessions()
    pre_cfg = PreprocessingConfig(
        target_rate_hz=100.0, outlier_method="none", filter_method="none", window_seconds=1.5, stride_seconds=0.5
    )
    comp = run_grouped_holdout_evaluation(
        sessions,
        mode="leave_one_environment_out",
        holdout_group="room_c",
        pre_cfg=pre_cfg,
        feat_cfg=FeatureConfig(),
        sel_cfg=FeatureSelectionConfig(top_k_features=8, seed=42),
        mod_cfg=ModelTrainingConfig(
            random_seed=42, cv_folds=2, rf_n_estimators=[15], rf_max_depth=[5], rf_min_samples_leaf=[1], svm_c_values=[1.0], svm_gamma_values=["scale"]
        ),
        output_dir=tmp_path / "cross_out",
    )
    assert (tmp_path / "cross_out" / "leave_one_environment_out_report.json").exists()
    assert (tmp_path / "cross_out" / "leave_one_environment_out_report.md").exists()
    assert "SIMULATED" in next(iter(comp.models.values())).source_types

    # Protocol metadata validation rejects missing fields
    assert len(validate_session_manifest({"session_id": "s1"})) == 4
    manifest_p = create_session_manifest(
        session_id="s_test_01",
        participant_id="P001",
        environment_id="room_a",
        receiver_placement="desk_1m",
        activity_label="walking",
        out_dir=tmp_path / "rec",
    )
    assert json.loads(manifest_p.read_text(encoding="utf-8"))["ready_for_training"] is True


def test_secret_key_required_outside_dev_mode(tmp_path: Path, monkeypatch) -> None:
    from backend.api.security import resolve_secret_key

    monkeypatch.delenv("WIFISENSE_SECRET_KEY", raising=False)
    monkeypatch.delenv("WIFISENSE_DEV_MODE", raising=False)
    with pytest.raises(RuntimeError, match="Refusing to start"):
        resolve_secret_key()

    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "CHANGE_ME_PLACEHOLDER")
    with pytest.raises(RuntimeError, match="Refusing to start"):
        resolve_secret_key()

    monkeypatch.setenv("WIFISENSE_DEV_MODE", "true")
    with pytest.warns(RuntimeWarning, match="WARNING: WIFISENSE_SECRET_KEY"):
        key, is_ephemeral = resolve_secret_key()
    assert len(key) == 32 and is_ephemeral is True

    monkeypatch.delenv("WIFISENSE_DEV_MODE", raising=False)
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "strong_env_secret_key_123456")
    key2, is_ephemeral2 = resolve_secret_key()
    assert is_ephemeral2 is False and key2 == b"strong_env_secret_key_123456"
