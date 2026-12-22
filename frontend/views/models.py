"""SHA-256 Verified Models registry, switching, and rollback view."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    handle_view_error,
    render_callout,
    render_empty_state,
    render_kpi_card,
    render_page_hero,
    render_section_header,
)


def render_models(client: WiFiSenseAPIClient, role: str) -> None:
    """Render registered model bundles, integrity warnings, and admin switch/rollback controls."""
    try:
        data = client.models()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    models = data["models"]
    active_ver = str(data.get("active_version") or "none")
    prev_ver = data.get("previous_version")
    model_status = str(data.get("model_status") or "unavailable")
    diagnostics = data.get("model_diagnostics") or []

    status_label_map = {
        "active": ("MODEL ACTIVE", "green"),
        "available": ("REGISTERED (INACTIVE)", "blue"),
        "training_required": ("TRAINING REQUIRED", "amber"),
        "signal_only_demo": ("SIGNAL-ONLY DEMO", "blue"),
        "unavailable": ("MODEL UNAVAILABLE", "pink"),
    }
    st_label, st_tone = status_label_map.get(model_status, (model_status.upper(), "neutral"))

    render_page_hero(
        eyebrow="Model Governance",
        title="Models (SHA-256 Verified & Rollback)",
        subtitle=(
            "Every model bundle is verified against its SHA-256 manifest before activation. "
            "Automatic rollback protects the active pipeline on verification failure."
        ),
        badges=[
            (st_label, st_tone),
            ("SHA-256 VERIFIED", "green"),
            ("ADMIN CONTROLS" if role == "admin" else "READ-ONLY", "purple" if role == "admin" else "neutral"),
        ],
    )

    render_callout("Model Validation Honesty Label", str(data["honesty_label"]), tone="amber")

    if model_status == "signal_only_demo":
        render_callout(
            "Signal-Only Demo Mode Active",
            "Trained model bundles and datasets are intentionally excluded from this Streamlit Community Cloud "
            "demo branch. The pipeline operates strictly in signal_only mode using simulated replay streams, "
            "and model switching is disabled.",
            tone="blue",
        )
    elif model_status == "training_required":
        render_callout(
            "Model Training Required — Weights Not Present on Disk",
            "Metadata manifests exist under trained_models/, but serialized .joblib model files are "
            "git-ignored and absent locally. Wi-FiSense honestly falls back to basic signal_only "
            "rules until you train legitimate models using scripts/train_baseline.py or "
            "scripts/evaluate_wifall.py with approved datasets (Zenodo 7791532, WiFall, or REAL captures).",
            tone="pink",
        )

    k1, k2, k3 = st.columns(3)
    with k1:
        render_kpi_card(
            "Active Version",
            active_ver,
            "Currently loaded by FastAPI",
            tone="purple",
            badge=(st_label, st_tone),
            compact=True,
        )
    with k2:
        render_kpi_card(
            "Previous Version",
            prev_ver or "no data",
            "Available rollback target",
            tone="lavender",
            compact=True,
        )
    with k3:
        render_kpi_card(
            "Registered Bundles",
            len(models),
            "Verified bundles in SQLite",
            tone="blue",
        )

    if diagnostics:
        render_section_header(
            "Bundle Diagnostics (Disk Scan)",
            "Exact SHA-256 and missing-artifact verification status for every folder in trained_models/",
        )
        diag_rows = [
            {
                "Bundle Folder": d.get("version"),
                "Status": d.get("status"),
                "Missing Files": ", ".join(d.get("missing_files") or []) or "none",
                "Details": d.get("reason"),
            }
            for d in diagnostics
        ]
        st.dataframe(pd.DataFrame(diag_rows), width="stretch")

    render_section_header("Registered Model Bundles", "Verified metadata from SQLite model_versions")
    if not models:
        render_empty_state(
            "no data",
            "No SHA-256 verified model bundles are currently registered. Train or restore valid model.joblib artifacts first.",
        )
        return

    st.dataframe(pd.DataFrame(models), width="stretch")

    if role == "admin":
        render_section_header(
            "Version Control",
            "Admin-only manifest-verified switch and rollback",
        )
        with st.container(border=True):
            versions = [m["version"] for m in models]
            target = st.selectbox("Switch active model version", versions)
            c1, c2 = st.columns(2)
            with c1:
                if st.button("Switch Model (Verifies SHA-256 Manifest)", type="primary"):
                    try:
                        res = client.switch_model(target)
                        render_callout(
                            "Model Switched",
                            f"Activated {res['active_version']} (SHA-256 verified).",
                            tone="green",
                        )
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
            with c2:
                if prev_ver and st.button("Rollback to Previous Model"):
                    try:
                        res = client.rollback_model()
                        render_callout(
                            "Model Rolled Back",
                            f"Rolled back to {res['active_version']}.",
                            tone="green",
                        )
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
    else:
        render_callout(
            "Read-Only Role",
            "Switching or rolling back model versions requires admin permissions.",
            tone="blue",
        )
