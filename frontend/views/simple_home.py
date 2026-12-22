"""Simple View Home dashboard for ordinary family members and caregivers (Precision Blue)."""

from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    esc,
    handle_view_error,
    pill_html,
    render_callout,
    render_empty_state,
    render_kpi_card,
    render_page_hero,
    render_section_header,
    source_tone,
)
from frontend.views.simple_alerts import compute_remaining_seconds


def render_simple_home(client: WiFiSenseAPIClient, role: str) -> None:
    """Render the welcome-friendly Home dashboard answering all everyday safety questions."""
    try:
        ov = client.overview()
        envs_resp = client.environments()
        ev_payload = client.events(limit=10)
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    rx = ov["receiver"]
    live_st = ov.get("live_status") or {}
    stats = ov["alert_stats"]
    em_sum = ov.get("emergency_summary") or {}
    notif_cfg = ov.get("notification_channel") or {}
    events = ev_payload.get("events", [])
    rooms = envs_resp.get("environments", [])
    model_status = ov.get("model_status", "unavailable")
    demo_mode = bool(ov.get("demo_mode"))
    signal_only_mode = bool(ov.get("signal_only_mode"))

    user_info = st.session_state.get("auth_user") or {}
    username = str(user_info.get("username") or "there")

    is_device_connected = bool(rx.get("connected"))
    frames_rx = int(live_st.get("frames_received") or 0)
    is_receiving_data = bool(live_st.get("running") and is_device_connected and frames_rx > 0)
    last_frame_utc = live_st.get("last_frame_utc")
    is_system_ok = ov.get("system_status") == "running"
    smtp_on = bool(notif_cfg.get("enabled") and notif_cfg.get("configured"))
    active_alerts = int(stats.get("unreviewed_alerts", 0))
    real_alerts = int(stats.get("real_alerts", 0))
    unresolved_em = int(em_sum.get("unresolved_emergencies", 0))

    # Last person confirmation summary
    last_confirmed_ev = next(
        (e for e in events if e.get("person_response_status") in {"ok", "needs_help", "unresponsive"}),
        None,
    )
    pending_ev = next(
        (e for e in events if e.get("person_response_status") == "pending"),
        None,
    )
    real_unresolved = sum(
        1
        for e in events
        if not e.get("is_replay") and e.get("resolution_status") == "unresolved_emergency"
    )

    if real_unresolved > 0 or (real_alerts > 0 and active_alerts > 0):
        safety_label, safety_tone, safety_badge, safety_desc = (
            "Possible Fall Detected",
            "pink",
            "CHECK NEEDED",
            "A real alert is waiting for a human check. Please check on the person.",
        )
    elif pending_ev is not None:
        safety_label, safety_tone, safety_badge, safety_desc = (
            "Waiting for Your Response",
            "amber",
            "REPLY NEEDED",
            "Please answer 'Are you okay?' below.",
        )
    elif is_receiving_data:
        safety_label, safety_tone, safety_badge, safety_desc = (
            "Monitoring Active",
            "green",
            "ACTIVE",
            "Receiving room updates normally with no cameras and no audio.",
        )
    elif is_device_connected:
        safety_label, safety_tone, safety_badge, safety_desc = (
            "Waiting for Monitoring Data",
            "amber",
            "WAITING",
            "The room sensor is plugged in, waiting for room movement data.",
        )
    else:
        safety_label, safety_tone, safety_badge, safety_desc = (
            "Device Disconnected",
            "blue",
            "STANDBY",
            "App is running in standby mode. Connect the room sensor to monitor live.",
        )

    render_page_hero(
        eyebrow="Simple Caregiver View",
        title=f"Welcome, {username}",
        subtitle=(
            "Wi-FiSense watches for sudden fall-like movements in the room — "
            "No cameras • No audio."
        ),
        badges=[
            ("NO CAMERAS • NO AUDIO", "green"),
            (safety_label.upper(), safety_tone),
            ("RESEARCH PROTOTYPE", "amber"),
        ],
    )

    render_callout(
        "Important Safety Reminder",
        "Wi-FiSense is a local research prototype — NOT a medical or emergency service. "
        "It cannot tell if someone is injured and does not call emergency services on its own.",
        tone="amber",
    )
    if demo_mode:
        mode_note = (
            "Signal-only replay mode active (no ML model weights or real datasets committed in demo build)."
            if signal_only_mode
            else "Simulated demo mode active."
        )
        render_callout(
            "Demo Mode Status (Simulated Data Only)",
            f"All monitoring and alerts on this page come strictly from simulated replay data. {mode_note}",
            tone="blue",
        )

    # Immediate accessible "Are you okay?" banner with live countdown
    if pending_ev is not None:
        is_rep = bool(pending_ev.get("is_replay"))
        tag = f"PRACTICE TEST ({pending_ev['source_type']})" if is_rep else "REAL EVENT"
        rem_s = compute_remaining_seconds(pending_ev.get("person_response_deadline_utc"))
        countdown_line = (
            f"Time left to reply: {rem_s} seconds."
            if rem_s is not None and rem_s > 0
            else "Response wait window ended."
        )
        render_callout(
            f"Are you okay? — {tag}",
            f"{countdown_line} No response before timeout becomes 'unresponsive' and does NOT prove a fall occurred.",
            tone="purple" if is_rep else "pink",
        )
        qb1, qb2, qb3 = st.columns([1.2, 1.2, 0.8])
        with qb1:
            if st.button("I AM OK", key="home_quick_ok", width="stretch"):
                try:
                    client.submit_person_response(pending_ev["event_id"], "ok", notes="Confirmed OK from Home")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)
        with qb2:
            if st.button("I NEED HELP", type="primary", key="home_quick_help", width="stretch"):
                try:
                    client.submit_person_response(pending_ev["event_id"], "needs_help", notes="Help requested from Home")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)
        with qb3:
            if st.button("Refresh Countdown", key="home_quick_refresh", width="stretch"):
                st.rerun()

    # Row 1: Separate statuses for Backend Running, Hardware Connected, Receiving Data, and Active Alerts
    render_section_header("Overall Status", "App status, sensor connection, and incoming updates are tracked separately")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card(
            "App Running",
            "Running" if is_system_ok else "Check Needed",
            "Local background service is online." if is_system_ok else "Check the local service.",
            tone="green" if is_system_ok else "pink",
            badge=("APP OK" if is_system_ok else "DOWN", "green" if is_system_ok else "pink"),
            compact=True,
        )
    with c2:
        render_kpi_card(
            "Sensor Connection",
            "Connected" if is_device_connected else "Device Disconnected",
            f"Port: {rx.get('port')}" if is_device_connected else "Sensor board is not connected.",
            tone="green" if is_device_connected else "pink",
            badge=("PLUGGED IN" if is_device_connected else "OFFLINE", "green" if is_device_connected else "pink"),
            compact=True,
        )
    with c3:
        recv_label = "Monitoring Active" if is_receiving_data else "Waiting for Data"
        recv_sub = (
            f"Last update: {last_frame_utc}"
            if last_frame_utc
            else "No monitoring updates received yet."
        )
        render_kpi_card(
            "Monitoring Data",
            recv_label,
            recv_sub,
            tone="green" if is_receiving_data else "amber",
            badge=("RECEIVING" if is_receiving_data else "NO DATA", "green" if is_receiving_data else "amber"),
            compact=True,
        )
    with c4:
        render_kpi_card(
            "Alerts Waiting",
            active_alerts,
            f"Real: {real_alerts} • Practice: {stats.get('replay_alerts', 0)}",
            tone="pink" if (real_alerts > 0 and active_alerts > 0) else ("amber" if active_alerts > 0 else "green"),
            badge=(safety_badge, safety_tone),
            compact=False,
        )

    # Row 2: Confirmation, Guardian Notification, Location & Recent Activity
    left, right = st.columns([1.2, 1.0])
    with left:
        render_section_header("Safety Confirmation & Guardian Status", "Separate from AI detection")
        if last_confirmed_ev is None:
            last_conf_text = "No person confirmation recorded yet."
        else:
            pst = str(last_confirmed_ev["person_response_status"]).replace("_", " ").upper()
            last_conf_text = f"{pst} ({last_confirmed_ev.get('person_responded_at_utc') or last_confirmed_ev['created_at_utc']})"
        render_callout(
            "Last Person Confirmation",
            last_conf_text,
            tone="blue",
        )
        render_callout(
            "Guardian Notification Status",
            (
                "Email alerts are ENABLED and configured. Real events notify verified guardians."
                if smtp_on
                else "Automatic email alerts are NOT configured yet (local dashboard only). Configure SMTP in .env to enable emails."
            ),
            tone="green" if smtp_on else "amber",
        )
        room_names = ", ".join(r["name"] for r in rooms) if rooms else "Not configured yet"
        render_callout(
            "Location & Rooms",
            f"Configured rooms: {room_names}. GPS location is unavailable unless explicitly provided with consent.",
            tone="blue",
        )

    with right:
        render_section_header("Recent Activity", "Latest safety checks and system state")
        if not events:
            render_empty_state(
                "All Quiet",
                "No alerts or safety checks have been recorded yet.",
            )
        else:
            for ev in events[:4]:
                is_rep = bool(ev.get("is_replay"))
                badge = f"REPLAY ({ev['source_type']})" if is_rep else "REAL"
                st.markdown(
                    f'<div class="ws-card">'
                    f'<div style="display:flex;flex-wrap:wrap;gap:0.35rem;margin-bottom:0.35rem;">'
                    f'{pill_html(badge, source_tone(ev.get("source_type")))}'
                    f'{pill_html("Person: " + str(ev.get("person_response_status")), "blue", dot=False)}'
                    f'</div>'
                    f'<div style="font-size:0.9rem;font-weight:660;color:var(--ws-navy);">'
                    f'{esc(ev.get("alert_text") or "Suspected fall: human check required")}'
                    f'</div>'
                    f'<div style="font-size:0.78rem;color:var(--ws-text-muted);margin-top:0.18rem;">'
                    f'{esc(ev.get("room_name") or "Unknown room")} &bull; <code>{esc(ev["created_at_utc"])}</code>'
                    f'</div></div>',
                    unsafe_allow_html=True,
                )

    with st.expander("Quick System Health Summary", expanded=False):
        items = [
            ("Privacy (no cameras / no audio)", "Active", "green"),
            ("Application running", "Running" if is_system_ok else "Check needed", "green" if is_system_ok else "pink"),
            ("Room sensor hardware", "Connected" if is_device_connected else "Disconnected", "green" if is_device_connected else "amber"),
            ("Monitoring data received", f"Yes ({frames_rx})" if is_receiving_data else "Waiting for data", "green" if is_receiving_data else "amber"),
            ("Detection mode", "Full pattern check ready" if model_status == "active" else "Basic motion check (no training files yet)", "green" if model_status == "active" else "amber"),
            ("Guardian email alerts", "Ready" if smtp_on else "Not configured", "green" if smtp_on else "amber"),
        ]
        st.markdown(
            "".join(
                f'<div style="display:flex;justify-content:space-between;align-items:center;'
                f'padding:0.42rem 0;border-bottom:1px solid var(--ws-border);font-size:0.85rem;">'
                f'<span>{esc(label)}</span>{pill_html(val, tone, dot=False)}</div>'
                for label, val, tone in items
            ),
            unsafe_allow_html=True,
        )
