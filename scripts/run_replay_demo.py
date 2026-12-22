"""Run the full Wi-FiSense replay -> alert -> acknowledge -> review demonstration."""

from __future__ import annotations

import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.api.app import create_app


def run_demo(keep_db_dir: Path | None = None) -> dict[str, object]:
    """Execute end-to-end replay demonstration from a clean start."""
    with tempfile.TemporaryDirectory() as tmp:
        work_dir = keep_db_dir or Path(tmp)
        os.environ.setdefault("WIFISENSE_ADMIN_USER", "demo_admin")
        os.environ.setdefault("WIFISENSE_ADMIN_PASSWORD", "DemoAdmin!2026")
        if not os.environ.get("WIFISENSE_SECRET_KEY", "").strip():
            os.environ["WIFISENSE_SECRET_KEY"] = secrets.token_hex(32)
        if not os.environ.get("WIFISENSE_TOTP_ENCRYPTION_KEY", "").strip():
            os.environ["WIFISENSE_TOTP_ENCRYPTION_KEY"] = secrets.token_hex(32)

        app = create_app(
            db_path=work_dir / "demo.db",
            config_path="config/default_config.yaml",
            models_dir="trained_models",
            datasets_dir=work_dir / "datasets",
            evaluation_dir="evaluation",
        )
        client = TestClient(app)

        login_r = client.post(
            "/auth/login",
            json={
                "username": os.environ["WIFISENSE_ADMIN_USER"],
                "password": os.environ["WIFISENSE_ADMIN_PASSWORD"],
            },
        )
        login_r.raise_for_status()
        token = login_r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        ov_before = client.get("/overview", headers=headers).json()
        replay = client.post(
            "/pipeline/replay",
            json={"mode": "simulated_demo", "seed": 101, "duration_seconds": 45.0},
            headers=headers,
        ).json()
        alerts = client.get("/alerts", headers=headers).json()["alerts"]
        alert_id = alerts[0]["alert_id"]
        ack = client.post(
            f"/alerts/{alert_id}/acknowledge", json={}, headers=headers
        ).json()
        rev = client.post(
            f"/alerts/{alert_id}/review",
            json={"review_status": "false_alarm", "notes": "Clean-start replay demo"},
            headers=headers,
        ).json()
        ov_after = client.get("/overview", headers=headers).json()

        return {
            "overview_before_activity": ov_before["current_activity"],
            "replay_session_id": replay["session_id"],
            "source_type": replay["source_type"],
            "is_replay": replay["is_replay"],
            "alert_raised_id": alert_id,
            "alert_text": ack["alert_text"],
            "acknowledged": bool(ack["acknowledged"]),
            "review_status": rev["review_status"],
            "real_false_alarms_after": ov_after["alert_stats"]["real_false_alarms"],
            "replay_false_alarms_after": ov_after["alert_stats"]["replay_false_alarms"],
        }


if __name__ == "__main__":
    print(json.dumps(run_demo(), indent=2))
