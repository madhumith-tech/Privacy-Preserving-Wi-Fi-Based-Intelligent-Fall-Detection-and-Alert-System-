"""Advanced View Section 9: Immutable Security & Operational Audit Logs."""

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


def render_audit_logs(client: WiFiSenseAPIClient, role: str) -> None:
    """Render security, login, review, 2FA, settings, and location access audit logs."""
    render_page_hero(
        eyebrow="Security & Accountability",
        title="Audit Logs",
        subtitle=(
            "Timestamped UTC audit trail for sign-ins, failed logins, alert reviews, guardian actions, "
            "2FA events, location reads, and configuration changes. Secrets are never logged."
        ),
        badges=[
            ("ADMIN ONLY" if role != "admin" else "AUDIT ACCESS", "green" if role == "admin" else "amber"),
            ("APPEND-ONLY TRAIL", "blue"),
        ],
    )

    if role != "admin":
        render_callout(
            "Administrator Permission Required",
            "Viewing raw security and operational audit logs requires the 'admin' role.",
            tone="blue",
        )
        return

    try:
        logs = client.logs().get("logs", [])
        loc_logs = client.location_access_logs(limit=100).get("logs", [])
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    failed_logins = sum(
        1 for entry in logs if str(entry.get("action") or "") in {"login_failed", "login_rate_limited", "totp_failed", "totp_lockout"}
    )
    security_events = sum(
        1 for entry in logs if str(entry.get("action") or "").startswith("totp_") or str(entry.get("level") or "") in {"WARNING", "ERROR"}
    )
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("System Events", len(logs), "Recent SQLite audit rows", tone="blue")
    with k2:
        render_kpi_card("Failed Auth / Lockouts", failed_logins, "Password & 2FA failures", tone="pink" if failed_logins else "green")
    with k3:
        render_kpi_card("Security / Warning Rows", security_events, "2FA, rate-limit, warning/error", tone="amber" if security_events else "green")
    with k4:
        render_kpi_card("Location Access Logs", len(loc_logs), "Authorized coordinate reads", tone="blue")

    render_section_header("Filter Audit Events", "Filter by action, actor, or severity level")
    if not logs:
        render_empty_state("no data", "No audit log entries found.")
    else:
        df = pd.DataFrame(logs)
        f1, f2, f3 = st.columns(3)
        with f1:
            sel_level = st.selectbox(
                "Level",
                ["ALL"] + sorted(df["level"].astype(str).unique().tolist()),
                key="audit_level_filter",
            )
        with f2:
            sel_action = st.selectbox(
                "Action",
                ["ALL"] + sorted(df["action"].astype(str).unique().tolist()),
                key="audit_action_filter",
            )
        with f3:
            actor_q = st.text_input("Filter by actor contains", key="audit_actor_filter").strip().lower()

        filtered = df
        if sel_level != "ALL":
            filtered = filtered[filtered["level"].astype(str) == sel_level]
        if sel_action != "ALL":
            filtered = filtered[filtered["action"].astype(str) == sel_action]
        if actor_q:
            filtered = filtered[filtered["actor"].astype(str).str.lower().str.contains(actor_q, na=False)]

        st.dataframe(filtered, width="stretch")

    render_section_header("Location Access Audit Trail", "Records every non-redacted location or hospital notification read")
    if not loc_logs:
        render_empty_state("no data", "No sensitive location access events recorded yet.")
    else:
        st.dataframe(pd.DataFrame(loc_logs), width="stretch")
