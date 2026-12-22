"""Streamlit Community Cloud root entrypoint for Wi-FiSense.

Starts the FastAPI backend once over localhost HTTP (127.0.0.1 inside the same
container), maps `st.secrets` to environment variables without printing them, and
launches the existing thin-client Streamlit dashboard.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import streamlit as st
import uvicorn

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import frontend.app as dashboard_app


def map_st_secrets_to_env() -> None:
    """Copy `WIFISENSE_*` values from `st.secrets` into `os.environ` silently."""
    try:
        secrets_obj = st.secrets
        # Trigger secret lookup gently; Streamlit raises if no secrets file exists locally.
        keys = list(secrets_obj.keys())
    except Exception:  # noqa: BLE001
        return

    for key in keys:
        val = secrets_obj[key]
        if isinstance(key, str) and key.startswith("WIFISENSE_") and not isinstance(val, Mapping):
            sval = str(val).strip()
            if sval:
                os.environ[key] = sval
        elif key == "wifisense" and isinstance(val, Mapping):
            for sub_k, sub_v in val.items():
                if isinstance(sub_k, str) and sub_k.startswith("WIFISENSE_"):
                    sval = str(sub_v).strip()
                    if sval:
                        os.environ[sub_k] = sval


def _pick_local_port(preferred: int = 8000) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])


@st.cache_resource(show_spinner="Starting Wi-FiSense FastAPI service...")
def ensure_backend_running(preferred_port: int = 8000) -> dict[str, Any]:
    """Start the FastAPI backend once per Streamlit server process and verify `/health`."""
    from backend.api.app import create_app

    port = _pick_local_port(preferred_port)
    err_holder: list[str] = []

    try:
        api_app = create_app(
            config_path="config/default_config.yaml",
            models_dir="trained_models",
            evaluation_dir="evaluation",
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "url": None, "error": f"Backend initialization failed: {exc}"}

    cfg = uvicorn.Config(
        api_app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(cfg)
    # uvicorn runs inside a daemon worker thread, so signal handlers must stay disabled.
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

    def _serve() -> None:
        try:
            server.run()
        except Exception as exc:  # noqa: BLE001
            err_holder.append(str(exc))

    thread = threading.Thread(target=_serve, daemon=True, name="wifisense-fastapi")
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if err_holder:
            return {"ok": False, "url": None, "error": f"FastAPI thread error: {err_holder[0]}"}
        try:
            with httpx.Client(timeout=1.5, trust_env=False) as client:
                resp = client.get(f"{base_url}/health")
                if resp.status_code == 200:
                    return {"ok": True, "url": base_url, "error": None}
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.2)

    return {
        "ok": False,
        "url": None,
        "error": f"FastAPI backend did not respond on {base_url}/health within 15s.",
    }


def entrypoint() -> None:
    """Configure secrets/backend and launch the existing thin-client Streamlit dashboard."""
    dashboard_app._ensure_page_config()  # noqa: SLF001
    map_st_secrets_to_env()
    preferred_port = int(os.environ.get("WIFISENSE_API_PORT", "8000"))
    state = ensure_backend_running(preferred_port=preferred_port)
    if not state.get("ok") or not state.get("url"):
        ensure_backend_running.clear()
        st.error(
            f"Unable to start Wi-FiSense backend service: {state.get('error', 'unknown error')}\n\n"
            "Check your `.streamlit/secrets.toml` or environment variables (see `.streamlit/secrets.toml.example`)."
        )
        return

    api_url = str(state["url"])
    os.environ["WIFISENSE_API_URL"] = api_url
    dashboard_app.API_URL = api_url
    dashboard_app.main()


if __name__ == "__main__":
    entrypoint()
