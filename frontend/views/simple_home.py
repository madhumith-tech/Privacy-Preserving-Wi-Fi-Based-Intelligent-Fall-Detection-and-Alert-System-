"""Simple View Home dashboard for ordinary family members and caregivers (Precision Blue)."""

from __future__ import annotations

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

    user_info = st.session_state.get("auth_user") or {}
    username = str(user_info.get("username") or "there")

    is_device_connected = bool(rx.get("connected"))
    is_live_monitoring = bool(live_st.get("running") and live_st.get("connected"))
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

    if unresolved_em > 0 or (real_alerts > 0 and active_alerts > 0):
        safety_label, safety_tone, safety_desc = (
            "Check Needed",
            "pink",
            "A safety alert is waiting for human confirmation. Check on the person right away.",
        )
    elif pending_ev is not None:
        safety_label, safety_tone, safety_desc = (
            "Waiting for Response",
            "amber",
            "A safety check was triggered. Tap 'I am OK' or 'I need help' below.",
        )
    elif is_live_monitoring:
        safety_label, safety_tone, safety_desc = (
            "Monitoring Active",
            "green",
            "No active real alerts. The sensor is listening calmly with no cameras or audio.",
        )
    else:
        safety_label, safety_tone, safety_desc = (
            "Standby Mode",
            "blue",
            "No active real alerts right now. Connect the sensor board to start live monitoring.",
        )

    render_page_hero(
        eyebrow="Simple Caregiver View",
        title=f"Welcome, {username}",
        subtitle=(
            "Wi-FiSense watches for sudden fall-like movements using ordinary Wi-Fi signals — "
            "with NO cameras and NO microphones."
        ),
        badges=[
            ("PRIVACY FIRST", "green"),
            (safety_label.upper(), safety_tone),
            ("RESEARCH PROTOTYPE", "amber"),
        ],
    )

    render_callout(
        "Important Safety Reminder",
        "Wi-FiSense is a local research prototype — NOT a certified medical or emergency device. "
        "It cannot tell if someone is injured. Always check on the person directly if an alert appears, "
        "and call local emergency services for urgent help.",
        tone="amber",
    )

    # Immediate accessible safety check banner if an event is awaiting response
    if pending_ev is not None:
        is_rep = bool(pending_ev.get("is_replay"))
        tag = f"PRACTICE / REPLAY ({pending_ev['source_type']})" if is_rep else "REAL EVENT"
        render_callout(
            f"Safety Check Waiting — {tag}",
            f"Event {pending_ev['event_id']}: Please confirm whether the person is safe. "
            f"No response before deadline becomes 'unresponsive' (this does NOT prove a fall occurred).",
            tone="purple" if is_rep else "pink",
        )
        qb1, qb2 = st.columns(2)
        with qb1:
            if st.button("I am OK", key="home_quick_ok", width="stretch"):
                try:
                    client.submit_person_response(pending_ev["event_id"], "ok", notes="Confirmed OK from Home")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)
        with qb2:
            if st.button("I need help", type="primary", key="home_quick_help", width="stretch"):
                try:
                    client.submit_person_response(pending_ev["event_id"], "needs_help", notes="Help requested from Home")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)

    # Row 1: Core Everyday Status Cards
    render_section_header("Overall Status", "Plain-language summary at a glance")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card(
            "Monitoring Status",
            "Active (Live)" if is_live_monitoring else "Standby",
            "Live sensor streaming now." if is_live_monitoring else "No live sensor stream running.",
            tone="green" if is_live_monitoring else "blue",
            badge=("LIVE" if is_live_monitoring else "STANDBY", "green" if is_live_monitoring else "blue"),
            compact=True,
        )
    with c2:
        render_kpi_card(
            "Device Connection",
            "Connected" if is_device_connected else "Not Connected",
            f"Port: {rx.get('port')}" if is_device_connected else "Plug in ESP32-S3 board to monitor live.",
            tone="green" if is_device_connected else "pink",
            badge=("ONLINE" if is_device_connected else "OFFLINE", "green" if is_device_connected else "pink"),
            compact=True,
        )
    with c3:
        render_kpi_card(
            "Current Safety Status",
            safety_label,
            safety_desc,
            tone=safety_tone,
            badge=("SYSTEM OK" if is_system_ok else "CHECK", "green" if is_system_ok else "pink"),
            compact=True,
        )
    with c4:
        render_kpi_card(
            "Active Alerts",
            active_alerts,
            f"REAL: {real_alerts} • Replay: {stats.get('replay_alerts', 0)}",
            tone="pink" if (real_alerts > 0 and active_alerts > 0) else ("amber" if active_alerts > 0 else "green"),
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
                    f'<div style="font-size:0.9rem;font-weight:660;color:#0F172A;">'
                    f'{esc(ev.get("alert_text") or "Suspected fall: human check required")}'
                    f'</div>'
                    f'<div style="font-size:0.78rem;color:#64748B;margin-top:0.18rem;">'
                    f'{esc(ev.get("room_name") or "Unknown room")} &bull; <code>{esc(ev["created_at_utc"])}</code>'
                    f'</div></div>',
                    unsafe_allow_html=True,
                )

    with st.expander("Quick System Health Summary", expanded=False):
        items = [
            ("Privacy (no cameras / no audio)", "Active", "green"),
            ("Backend & database", "Running" if is_system_ok else "Check needed", "green" if is_system_ok else "pink"),
            ("Wi-Fi sensor hardware", "Connected" if is_device_connected else "Not connected", "green" if is_device_connected else "amber"),
            ("AI model weights", "Loaded" if model_status == "active" else "Basic signal check (training required)", "green" if model_status == "active" else "amber"),
            ("Guardian email alerts", "Ready" if smtp_on else "Not configured", "green" if smtp_on else "amber"),
        ]
        st.markdown(
            "".join(
                f'<div style="display:flex;justify-content:space-between;align-items:center;'
                f'padding:0.42rem 0;border-bottom:1px solid #E2E8F0;font-size:0.85rem;">'
                f'<span>{esc(label)}</span>{pill_html(val, tone, dot=False)}</div>'
                for label, val, tone in items
            ),
            unsafe_allow_html=True,
        )
