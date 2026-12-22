"""Stage 2–4 tests: settings persistence, hardware detection, model diagnostics, reviews, rooms, live worker."""

from __future__ import annotations

import json
import py_compile
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.app import create_app


def _make_app_and_headers(tmp_path: Path, monkeypatch, models_dir: Path | str = "trained_models"):
    monkeypatch.setenv("WIFISENSE_ADMIN_USER", "s2_admin")
    monkeypatch.setenv("WIFISENSE_ADMIN_PASSWORD", "Stage2Admin!99")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "stage2_test_secret_key_32_bytes_min")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "stage2_test_totp_key_distinct_32bytes")
    ds = tmp_path / "datasets"
    ds.mkdir(parents=True, exist_ok=True)
    app = create_app(
        db_path=tmp_path / "s2.db",
        config_path="config/default_config.yaml",
        models_dir=models_dir,
        datasets_dir=ds,
        evaluation_dir="evaluation",
    )
    tc = TestClient(app)
    tok = tc.post(
        "/auth/login", json={"username": "s2_admin", "password": "Stage2Admin!99"}
    ).json()["access_token"]
    ah = {"Authorization": f"Bearer {tok}"}
    tc.post(
        "/users",
        json={"username": "s2_viewer", "password": "Stage2Viewer!99", "role": "viewer"},
        headers=ah,
    )
    vtok = tc.post(
        "/auth/login", json={"username": "s2_viewer", "password": "Stage2Viewer!99"}
    ).json()["access_token"]
    vh = {"Authorization": f"Bearer {vtok}"}
    return app, tc, ah, vh, ds


def test_settings_persist_across_restart(tmp_path: Path, monkeypatch) -> None:
    _, tc1, ah1, _, ds = _make_app_and_headers(tmp_path, monkeypatch)
    r = tc1.post(
        "/settings",
        json={
            "duplicate_suppression_seconds": 75.0,
            "min_peak_change_rate": 68.5,
            "cooldown_seconds": 22.0,
            "retention_days": 45,
        },
        headers=ah1,
    )
    assert r.status_code == 200
    assert (ds / "runtime_settings.json").exists()

    # Recreate a brand-new FastAPI app pointing at the same DB & datasets dir
    app2 = create_app(
        db_path=tmp_path / "s2.db",
        config_path="config/default_config.yaml",
        models_dir="trained_models",
        datasets_dir=ds,
        evaluation_dir="evaluation",
    )
    tc2 = TestClient(app2)
    tok2 = tc2.post(
        "/auth/login", json={"username": "s2_admin", "password": "Stage2Admin!99"}
    ).json()["access_token"]
    s2 = tc2.get("/settings", headers={"Authorization": f"Bearer {tok2}"}).json()
    assert s2["alerts"]["duplicate_suppression_seconds"] == 75.0
    assert s2["verification"]["stage1"]["min_peak_change_rate"] == 68.5
    assert s2["verification"]["stage2"]["cooldown_seconds"] == 22.0
    assert s2["retention_days"] == 45


def test_hardware_env_port_and_model_diagnostics_missing_weights(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("WIFISENSE_SERIAL_PORT", "COM99")
    # Build a synthetic trained_models dir whose manifest references missing model.joblib
    fake_models = tmp_path / "fake_models"
    bdir = fake_models / "v0.9.9-missing-weights"
    bdir.mkdir(parents=True)
    (bdir / "manifest.json").write_text(
        json.dumps(
            {
                "version": "v0.9.9-missing-weights",
                "hash_algorithm": "sha256",
                "files": {"model.joblib": "deadbeef"},
            }
        ),
        encoding="utf-8",
    )
    _, tc, ah, _, _ = _make_app_and_headers(tmp_path, monkeypatch, models_dir=fake_models)

    hw = tc.get("/hardware/status", headers=ah).json()
    assert hw["configured_port"] == "COM99"
    assert hw["connected"] is False

    mods = tc.get("/models", headers=ah).json()
    assert mods["model_status"] == "training_required"
    assert len(mods["model_diagnostics"]) == 1
    assert mods["model_diagnostics"][0]["status"] == "missing_weights"
    assert "model.joblib" in mods["model_diagnostics"][0]["missing_files"]


def test_review_history_rbac_and_environments_crud(tmp_path: Path, monkeypatch) -> None:
    _, tc, ah, vh, _ = _make_app_and_headers(tmp_path, monkeypatch)

    # Trigger replay -> review alert -> verify review history visibility & viewer masking
    rep = tc.post(
        "/pipeline/replay",
        json={"mode": "simulated_demo", "seed": 101, "duration_seconds": 45.0},
        headers=ah,
    ).json()
    aid = rep["alerts_raised"][0]["alert_id"]
    tc.post(
        f"/alerts/{aid}/review",
        json={"review_status": "false_alarm", "notes": "Checked in person — safe"},
        headers=ah,
    )

    adm_rev = tc.get(f"/alerts/{aid}/reviews", headers=ah).json()["reviews"]
    assert len(adm_rev) == 1
    assert adm_rev[0]["notes"] == "Checked in person — safe"
    assert adm_rev[0]["reviewer"] == "s2_admin"

    view_rev = tc.get(f"/alerts/{aid}/reviews", headers=vh).json()["reviews"]
    assert view_rev[0]["reviewer"] == "authorized_reviewer"

    # Room / environment CRUD (existing SQLite table)
    assert tc.post(
        "/environments",
        json={"environment_id": "room_living", "name": "Living Room"},
        headers=vh,
    ).status_code == 403
    created = tc.post(
        "/environments",
        json={"environment_id": "room_living", "name": "Living Room", "description": "Main floor"},
        headers=ah,
    )
    assert created.status_code == 200
    assert any(e["environment_id"] == "room_living" for e in tc.get("/environments", headers=vh).json()["environments"])
    assert tc.delete("/environments/room_living", headers=ah).status_code == 200


def test_live_worker_rbac_and_error_handling(tmp_path: Path, monkeypatch) -> None:
    _, tc, ah, vh, _ = _make_app_and_headers(tmp_path, monkeypatch)

    # Viewer cannot start/stop live monitoring
    assert tc.post("/live/start", json={"port": "COM99"}, headers=vh).status_code == 403
    assert tc.post("/live/stop", headers=vh).status_code == 403

    # Missing port returns 400 clearly
    monkeypatch.delenv("WIFISENSE_SERIAL_PORT", raising=False)
    assert tc.post("/live/start", json={}, headers=ah).status_code == 400

    # Status endpoint reports idle truthfully
    st_resp = tc.get("/live/status", headers=vh).json()
    assert st_resp["running"] is False
    assert st_resp["source_type"] == "REAL"


def test_stage2_stage3_frontend_compiles() -> None:
    for rel in (
        "backend/hardware/live_worker.py",
        "backend/api/service.py",
        "backend/api/app.py",
        "frontend/api_client.py",
        "frontend/app.py",
        "frontend/views/simple_home.py",
        "frontend/views/overview.py",
        "frontend/views/live.py",
        "frontend/views/alerts.py",
        "frontend/views/dataset.py",
        "frontend/views/models.py",
    ):
        py_compile.compile(rel, doraise=True)
