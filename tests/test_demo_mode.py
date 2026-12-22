"""Tests for Streamlit Community Cloud demo mode (WIFISENSE_DEMO_MODE).

Verifies:
- Default local mode stays unchanged when WIFISENSE_DEMO_MODE is unset or false.
- Clean-clone demo startup without committed models or datasets works in signal-only mode.
- Database and temp artifacts stay strictly inside the OS temp directory (never repo root).
- st.secrets mapping reads .streamlit/secrets.toml.example keys silently without printing secrets.
- Only viewer and reviewer demo accounts exist; admin login and admin tokens are blocked (403).
- All forbidden endpoints (live serial, file replay, uploads, downloads, purge, user creation,
  model switch/rollback, settings/room edits, guardian edits, locations, hospitals, OSM, SMTP, 2FA)
  are blocked with HTTP 403.
- Mocked network layer proves no external sockets, HTTP requests, or SMTP connections leave the process.
- Demo replay raises a SIMULATED replay alert, acknowledges it, and reviews it cleanly.
"""

from __future__ import annotations

import os
import py_compile
import shutil
import smtplib
import socket
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

import streamlit_app
from backend.api.app import create_app
from backend.api.security import is_demo_mode
from backend.api.service import DEMO_BANNER_TEXT


def _load_example_secrets_into_env(monkeypatch, tmp_path: Path) -> dict[str, str]:
    example_path = Path(".streamlit/secrets.toml.example")
    raw = example_path.read_text(encoding="utf-8")
    data = tomllib.loads(raw)
    mapped: dict[str, str] = {}
    for k, v in data.items():
        val = str(v)
        if "CHANGE_ME_TO_A_RANDOM" in val:
            val = f"demo_test_secret_{k.lower()}_0123456789abcdef0123456789abcdef"
        elif "CHANGE_ME_" in val:
            val = val.replace("CHANGE_ME_", "DemoTest_")
        mapped[k] = val

    # Deliberately set a decoy repo-local DB path to prove demo mode ignores it in favor of tmpdir
    monkeypatch.setenv("WIFISENSE_DB_PATH", str(tmp_path / "should_never_exist.db"))
    monkeypatch.setenv("WIFISENSE_ADMIN_USER", "blocked_admin")
    monkeypatch.setenv("WIFISENSE_ADMIN_PASSWORD", "BlockedAdminPass!2026")
    return mapped


def _auth(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_streamlit_entrypoint_compiles_and_no_windows_only_packages() -> None:
    py_compile.compile("streamlit_app.py", doraise=True)
    py_compile.compile("frontend/app.py", doraise=True)
    reqs = Path("requirements.txt").read_text(encoding="utf-8").lower()
    for win_pkg in ("pywin32", "pypiwin32", "wmi==", "pyreadline", "msvc"):
        assert win_pkg not in reqs


def test_st_secrets_mapping_never_prints_secrets(monkeypatch, capsys, tmp_path: Path) -> None:
    mapped = _load_example_secrets_into_env(monkeypatch, tmp_path)
    orig_vals = {k: os.environ.get(k) for k in mapped}
    for k in mapped:
        monkeypatch.delenv(k, raising=False)

    monkeypatch.setattr(streamlit_app.st, "secrets", mapped)
    try:
        streamlit_app.map_st_secrets_to_env()

        captured = capsys.readouterr()
        combined_out = captured.out + captured.err
        for k, v in mapped.items():
            assert os.environ.get(k) == v
            if len(v) >= 8:
                assert v not in combined_out
    finally:
        for k, orig in orig_vals.items():
            if orig is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = orig


def test_default_local_mode_remains_unaffected(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("WIFISENSE_DEMO_MODE", raising=False)
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "local_mode_secret_key_32_bytes_minimum_ok")
    monkeypatch.setenv("WIFISENSE_TOTP_ENCRYPTION_KEY", "local_mode_totp_key_32_bytes_minimum_ok")
    monkeypatch.setenv("WIFISENSE_ADMIN_USER", "local_admin")
    monkeypatch.setenv("WIFISENSE_ADMIN_PASSWORD", "LocalAdminPass!2026")
    assert is_demo_mode() is False

    ds_dir = tmp_path / "local_ds"
    ds_dir.mkdir(parents=True, exist_ok=True)
    app = create_app(
        db_path=tmp_path / "local.db",
        config_path="config/default_config.yaml",
        models_dir="trained_models",
        datasets_dir=ds_dir,
        evaluation_dir=tmp_path / "eval",
    )
    assert app.state.demo_mode is False
    client = TestClient(app)
    health = client.get("/health").json()
    assert health["demo_mode"] is False
    admin_hdr = _auth(client, "local_admin", "LocalAdminPass!2026")
    assert client.get("/logs", headers=admin_hdr).status_code == 200


def test_demo_mode_clean_clone_temp_db_replay_review_and_forbidden_blocks(
    monkeypatch, tmp_path: Path
) -> None:
    mapped = _load_example_secrets_into_env(monkeypatch, tmp_path)
    for k, v in mapped.items():
        monkeypatch.setenv(k, v)
    assert is_demo_mode() is True

    # Simulate a clean clone with only config/, no trained_models/*.joblib and no datasets/raw/
    clean_root = tmp_path / "clean_clone"
    (clean_root / "config").mkdir(parents=True, exist_ok=True)
    shutil.copy2("config/default_config.yaml", clean_root / "config" / "default_config.yaml")
    empty_models = clean_root / "trained_models"
    empty_datasets = clean_root / "datasets"
    empty_eval = clean_root / "evaluation"

    # Mock network layer to fail loudly if anything tries to contact external hosts or SMTP
    network_attempts: list[str] = []

    def _forbid_connect(address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) and address else str(address)
        if host not in {"127.0.0.1", "localhost", "::1"}:
            network_attempts.append(f"socket:{address}")
            raise AssertionError(f"Unexpected external socket connect in demo mode: {address}")
        raise AssertionError(f"Unexpected raw socket connect in TestClient unit test: {address}")

    class _BlockedSMTP:
        def __init__(self, *args, **kwargs):
            network_attempts.append(f"smtp:{args}")
            raise AssertionError("SMTP must never be instantiated in demo mode")

    orig_httpx_request = httpx.Client.request

    def _guard_httpx(self, method, url, *args, **kwargs):
        url_str = str(url)
        if not url_str.startswith(("http://127.0.0.1", "http://testserver")):
            network_attempts.append(f"httpx:{method} {url_str}")
            raise AssertionError(f"Unexpected external HTTP call in demo mode: {method} {url_str}")
        return orig_httpx_request(self, method, url, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", _forbid_connect)
    monkeypatch.setattr(smtplib, "SMTP", _BlockedSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _BlockedSMTP)
    monkeypatch.setattr(httpx.Client, "request", _guard_httpx)

    app = create_app(
        db_path=clean_root / "should_never_write_to_repo.db",
        config_path=clean_root / "config" / "default_config.yaml",
        models_dir=empty_models,
        datasets_dir=empty_datasets,
        evaluation_dir=empty_eval,
    )

    try:
        assert app.state.demo_mode is True
        assert app.state.demo_root is not None
        assert Path(app.state.demo_root).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
        assert not (clean_root / "should_never_write_to_repo.db").exists()
        assert not (tmp_path / "should_never_exist.db").exists()

        client = TestClient(app)

        # Public health check confirms demo & signal-only mode + required banner
        health = client.get("/health").json()
        assert health["demo_mode"] is True
        assert health["signal_only_mode"] is True
        assert health["demo_banner"] == DEMO_BANNER_TEXT

        # Admin account must not exist and admin login must fail
        users_in_db = app.state.service.repo.list_users()
        roles_in_db = {u["role"] for u in users_in_db}
        assert "admin" not in roles_in_db
        assert roles_in_db == {"viewer", "reviewer"}
        assert client.post(
            "/auth/login",
            json={"username": "blocked_admin", "password": "BlockedAdminPass!2026"},
        ).status_code == 401

        # Forged admin bearer token must be refused with 403 in demo mode
        forged_admin_tok, _ = app.state.token_manager.create_token("blocked_admin", "admin", ttl_seconds=600)
        assert client.get("/overview", headers={"Authorization": f"Bearer {forged_admin_tok}"}).status_code == 403

        viewer_h = _auth(
            client,
            mapped["WIFISENSE_DEMO_VIEWER_USER"],
            mapped["WIFISENSE_DEMO_VIEWER_PASSWORD"],
        )
        reviewer_h = _auth(
            client,
            mapped["WIFISENSE_DEMO_REVIEWER_USER"],
            mapped["WIFISENSE_DEMO_REVIEWER_PASSWORD"],
        )

        ov = client.get("/overview", headers=viewer_h).json()
        assert ov["demo_mode"] is True
        assert ov["signal_only_mode"] is True
        assert ov["demo_banner"] == DEMO_BANNER_TEXT
        assert ov["stage1_rule"] == "signal_only"
        assert ov["model_status"] == "signal_only_demo"
        assert ov["active_model"]["version"] == "none"
        assert ov["receiver"]["connected"] is False

        # Seeded fictional entities & initial simulated replay alert exist
        envs = client.get("/environments", headers=viewer_h).json()["environments"]
        assert len(envs) == 1
        assert "Demo" in envs[0]["name"]

        guardians = client.get("/guardians", headers=viewer_h).json()["guardians"]
        assert len(guardians) == 1
        assert "Fictional Placeholder" in guardians[0]["full_name"]

        locs = client.get("/locations", headers=viewer_h).json()
        assert locs["locations"] == []

        ds_info = client.get("/datasets", headers=viewer_h).json()
        assert ds_info["files"] == []
        assert all(s["source_type"] == "SIMULATED" for s in ds_info["sessions"])

        # Reviewer triggers SIMULATED replay (default seed 101) -> raises alert -> acknowledges -> reviews
        rep = client.post(
            "/pipeline/replay",
            json={"mode": "simulated_demo", "seed": 101, "duration_seconds": 45.0},
            headers=reviewer_h,
        )
        assert rep.status_code == 200, rep.text
        rep_data = rep.json()
        assert rep_data["is_replay"] is True
        assert rep_data["source_type"] == "SIMULATED"
        assert len(rep_data["alerts_raised"]) >= 1
        alert_id = str(rep_data["alerts_raised"][0]["alert_id"])

        alerts_list = client.get("/alerts", headers=reviewer_h).json()["alerts"]
        matching = [a for a in alerts_list if str(a["alert_id"]) == alert_id]
        assert len(matching) == 1
        assert matching[0]["is_replay"] == 1
        assert matching[0]["source_type"] == "SIMULATED"
        assert matching[0]["alert_text"] == "Suspected fall: human check required"

        ack = client.post(f"/alerts/{alert_id}/acknowledge", json={}, headers=reviewer_h)
        assert ack.status_code == 200
        assert ack.json()["acknowledged"] == 1

        rev = client.post(
            f"/alerts/{alert_id}/review",
            json={"review_status": "false_alarm", "notes": "Demo build verification"},
            headers=reviewer_h,
        )
        assert rev.status_code == 200
        assert rev.json()["review_status"] == "false_alarm"

        ov_after = client.get("/overview", headers=viewer_h).json()
        assert ov_after["alert_stats"]["real_false_alarms"] == 0
        assert ov_after["alert_stats"]["replay_false_alarms"] >= 1

        # Verify EVERY forbidden route / action returns HTTP 403 in demo mode
        forbidden_calls: list[Any] = [
            client.get("/hardware/status", params={"probe": True}, headers=reviewer_h),
            client.post("/live/start", json={"port": "COM3"}, headers=reviewer_h),
            client.post("/live/stop", json={}, headers=reviewer_h),
            client.post("/pipeline/replay", json={"mode": "file", "file_path": "fake.csv"}, headers=reviewer_h),
            client.post("/pipeline/replay", json={"mode": "public_dataset", "file_path": "fake.csv"}, headers=reviewer_h),
            client.post(
                "/pipeline/replay",
                json={"mode": "simulated_demo", "source_type": "REAL", "seed": 101},
                headers=reviewer_h,
            ),
            client.post(
                "/datasets/upload",
                files={"file": ("demo.csv", b"timestamp,c0\n1.0,2.0\n")},
                data={"source_type": "SIMULATED"},
                headers=reviewer_h,
            ),
            client.get("/datasets/preview", params={"file_path": "fake.csv"}, headers=reviewer_h),
            client.get("/datasets/1/export", headers=reviewer_h),
            client.post("/datasets/1/label", json={"activity_label": "walking"}, headers=reviewer_h),
            client.delete("/datasets/sessions/1", headers=reviewer_h),
            client.delete("/datasets/participants/DEMO_RESIDENT_01", headers=reviewer_h),
            client.post("/models/switch", json={"version": "v1"}, headers=reviewer_h),
            client.post("/models/rollback", json={}, headers=reviewer_h),
            client.post("/environments", json={"environment_id": "env_x", "name": "Room X"}, headers=reviewer_h),
            client.delete("/environments/demo_room_01", headers=reviewer_h),
            client.post("/settings", json={"section": "retention", "values": {"days": 7}}, headers=reviewer_h),
            client.post("/users", json={"username": "hacker", "password": "Password123!", "role": "viewer"}, headers=reviewer_h),
            client.post("/users/demo_viewer/2fa/disable", json={}, headers=reviewer_h),
            client.post("/retention/purge", json={"dry_run": True}, headers=reviewer_h),
            client.post("/database/backup", json={}, headers=reviewer_h),
            client.get("/logs", headers=reviewer_h),
            client.post("/events/1/notify", json={"trigger_reason": "manual_test"}, headers=reviewer_h),
            client.post("/events/1/guardian-link", json={"guardian_id": "g_1"}, headers=reviewer_h),
            client.get("/guardian-response/fake_token", headers=reviewer_h),
            client.post("/guardian-response/fake_token", json={"action": "handle_personally"}, headers=reviewer_h),
            client.post("/guardians", json={"full_name": "Real Name", "relationship": "Family"}, headers=reviewer_h),
            client.post("/guardians/g_1", json={"full_name": "Updated Name"}, headers=reviewer_h),
            client.post("/guardians/g_1/verify", json={}, headers=reviewer_h),
            client.delete("/guardians/1", headers=reviewer_h),
            client.get("/database/migrations", headers=reviewer_h),
            client.post("/guardian-assignments", json={"guardian_id": "g_1", "participant_id": "DEMO_RESIDENT_01"}, headers=reviewer_h),
            client.delete("/guardian-assignments/g_1/DEMO_RESIDENT_01", headers=reviewer_h),
            client.post(
                "/locations",
                json={"location_type": "gps", "latitude": 12.9, "longitude": 77.5, "consent_recorded": True},
                headers=reviewer_h,
            ),
            client.delete("/locations/loc_1", headers=reviewer_h),
            client.get("/locations/access-logs", headers=reviewer_h),
            client.get("/hospitals", headers=reviewer_h),
            client.post("/hospitals", json={"name": "City Hospital"}, headers=reviewer_h),
            client.delete("/hospitals/1", headers=reviewer_h),
            client.get("/hospitals/search-osm", params={"latitude": 12.9, "longitude": 77.5}, headers=reviewer_h),
            client.post("/auth/2fa/setup", json={}, headers=reviewer_h),
            client.post("/auth/2fa/enable", json={"otp_code": "123456"}, headers=reviewer_h),
            client.post("/auth/2fa/disable", json={"otp_code": "123456"}, headers=reviewer_h),
            client.post("/auth/2fa/regenerate-recovery", json={"otp_code": "123456"}, headers=reviewer_h),
        ]
        for resp in forbidden_calls:
            assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.request.method} {resp.request.url} -> {resp.text}"

        assert network_attempts == []
    finally:
        if app.state.demo_root is not None:
            shutil.rmtree(app.state.demo_root, ignore_errors=True)


def test_streamlit_entrypoint_starts_localhost_fastapi_and_communicates_over_http(
    monkeypatch, tmp_path: Path
) -> None:
    """Verify streamlit_app starts FastAPI on 127.0.0.1 and the frontend API client uses HTTP."""
    from frontend.api_client import WiFiSenseAPIClient

    mapped = _load_example_secrets_into_env(monkeypatch, tmp_path)
    for k, v in mapped.items():
        monkeypatch.setenv(k, v)

    # Clear Streamlit cache_resource so ensure_backend_running launches fresh in this test
    streamlit_app.ensure_backend_running.clear()
    try:
        state = streamlit_app.ensure_backend_running(preferred_port=18123)
        assert state["ok"] is True, state
        url = str(state["url"])
        assert url.startswith("http://127.0.0.1:")

        client = WiFiSenseAPIClient(base_url=url)
        health = client.health()
        assert health["demo_mode"] is True
        assert health["signal_only_mode"] is True
        assert health["demo_banner"] == DEMO_BANNER_TEXT

        login_res = client.login(
            mapped["WIFISENSE_DEMO_REVIEWER_USER"],
            mapped["WIFISENSE_DEMO_REVIEWER_PASSWORD"],
        )
        assert login_res["user"]["role"] == "reviewer"
        client.token = str(login_res["access_token"])
        ov = client.overview()
        assert ov["demo_mode"] is True
        assert ov["signal_only_mode"] is True
    finally:
        streamlit_app.ensure_backend_running.clear()


def test_make_demo_secrets_script_generates_distinct_keys_and_prints_nothing(
    tmp_path: Path, capsys
) -> None:
    import pytest

    from scripts.make_demo_secrets import build_demo_secrets, main as make_main, write_credentials_file

    example_keys = set(tomllib.loads(Path(".streamlit/secrets.toml.example").read_text(encoding="utf-8")).keys())
    toml_text, creds = build_demo_secrets()
    parsed = tomllib.loads(toml_text)

    assert set(parsed.keys()) == example_keys
    assert parsed["WIFISENSE_DEMO_MODE"] == "true"
    assert len(parsed["WIFISENSE_SECRET_KEY"]) == 64
    assert len(parsed["WIFISENSE_TOTP_ENCRYPTION_KEY"]) == 64
    assert parsed["WIFISENSE_SECRET_KEY"] != parsed["WIFISENSE_TOTP_ENCRYPTION_KEY"]
    assert creds["viewer_password"] != creds["reviewer_password"]
    assert len(creds["viewer_password"]) >= 20
    assert len(creds["reviewer_password"]) >= 20

    # Must refuse writing credentials inside the repository
    with pytest.raises(ValueError, match="repository"):
        write_credentials_file(creds, Path("should_not_write_inside_repo.txt"))

    cred_out = tmp_path / "wifisense_demo_credentials.local.txt"
    rc = make_main(["--credentials-file", str(cred_out), "--no-clipboard"])
    assert rc == 0
    assert cred_out.exists()
    text = cred_out.read_text(encoding="utf-8")
    assert "viewer_user: demo_viewer" in text
    assert "reviewer_user: demo_reviewer" in text
    assert "WIFISENSE_SECRET_KEY" not in text

    out = capsys.readouterr()
    combined = out.out + out.err
    # Ensure no passwords/keys ever hit stdout/stderr
    assert "demo_viewer" not in combined or "viewer_password" not in combined
    assert parsed["WIFISENSE_SECRET_KEY"] not in combined
    assert creds["viewer_password"] not in combined
    assert creds["reviewer_password"] not in combined


