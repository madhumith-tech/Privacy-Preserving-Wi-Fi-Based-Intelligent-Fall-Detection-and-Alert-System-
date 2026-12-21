"""Plain-language Simple View for ordinary users, family members, and caregivers."""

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
    """Render an accessible, jargon-free home screen answering the 9 core caregiver questions."""
    try:
        ov = client.overview()
        envs_resp = client.environments()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    rx = ov["receiver"]
    live_st = ov.get("live_status") or {}
    stats = ov["alert_stats"]
    latest = ov.get("latest_event")
    model_status = ov.get("model_status", "unavailable")
    rooms = envs_resp.get("environments", [])

    is_device_connected = bool(rx.get("connected"))
    is_live_monitoring = bool(live_st.get("running") and live_st.get("connected"))
    is_system_ok = ov.get("system_status") == "running"
    has_unreviewed = int(stats.get("unreviewed_alerts", 0)) > 0
    has_real_alerts = int(stats.get("real_alerts", 0)) > 0

    latest_is_replay = False
    latest_review = "none"
    if latest is not None:
        latest_is_replay = bool(latest.get("is_replay")) or latest.get("source_type") != "REAL"
        latest_review = str(latest.get("review_status") or "not_reviewed")

    # Hero card answering Question 1 ("What does this system do?")
    render_page_hero(
        eyebrow="Simple Caregiver View",
        title="Wi-FiSense Home Status",
        subtitle=(
            "This system listens to normal Wi-Fi signal changes in a room to spot sudden "
            "movements that might be a fall. It uses NO cameras and NO microphones."
        ),
        badges=[
            ("PRIVACY FIRST", "green"),
            ("RESEARCH PROTOTYPE", "amber"),
        ],
    )

    render_callout(
        "Important Safety Reminder",
        "Wi-FiSense is a local research prototype, NOT a certified medical or emergency device. "
        "It cannot tell if someone is injured or unconscious. Always check on the person directly "
        "if an alert appears, and never rely on it as the only safety measure.",
        tone="amber",
    )

    # Top plain-language answers (Questions 2, 3, 4)
    render_section_header("Right Now at a Glance", "Plain-language status check")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card(
            "Being Monitored?",
            "YES — Live" if is_live_monitoring else "NO — Standby",
            (
                "Actively receiving real room signals."
                if is_live_monitoring
                else "No live sensor stream is running right now."
            ),
            tone="green" if is_live_monitoring else "amber",
            badge=("LIVE" if is_live_monitoring else "STANDBY", "green" if is_live_monitoring else "amber"),
            compact=True,
        )
    with c2:
        render_kpi_card(
            "Device Connected?",
            "YES" if is_device_connected else "NOT CONNECTED",
            (
                f"Sensor connected on {rx.get('port')}"
                if is_device_connected
                else "No Wi-Fi sensing board is currently connected."
            ),
            tone="green" if is_device_connected else "pink",
            badge=("ONLINE" if is_device_connected else "OFFLINE", "green" if is_device_connected else "pink"),
            compact=True,
        )
    with c3:
        if model_status == "active":
            det_val, det_tone, det_sub = (
                "AI + Signal Check",
                "green",
                "Verification model loaded (not yet validated on real falls).",
            )
        elif model_status == "training_required":
            det_val, det_tone, det_sub = (
                "Basic Signal Check",
                "amber",
                "AI model file is missing; only basic movement rules can run.",
            )
        else:
            det_val, det_tone, det_sub = (
                "Basic Signal Check",
                "blue",
                "Software running; trained AI model is not loaded.",
            )
        render_kpi_card(
            "System Working?",
            "YES" if is_system_ok else "CHECK NEEDED",
            f"Software running • Detection: {det_val}",
            tone=det_tone if is_system_ok else "pink",
            badge=("OK" if is_system_ok else "ISSUE", "green" if is_system_ok else "pink"),
            compact=True,
        )
    with c4:
        notif_cfg = ov.get("notification_channel") or {}
        em_sum = ov.get("emergency_summary") or {}
        smtp_on = bool(notif_cfg.get("enabled") and notif_cfg.get("configured"))
        pending_ct = int(em_sum.get("pending_person_confirmations", 0))
        render_kpi_card(
            "Guardian Email",
            "READY" if smtp_on else "NOT CONFIGURED",
            (
                f"SMTP enabled • Pending checks: {pending_ct}"
                if smtp_on
                else "Set SMTP vars in .env to enable email alerts."
            ),
            tone="green" if smtp_on else "lavender",
            badge=("SMTP ON" if smtp_on else "LOCAL ONLY", "green" if smtp_on else "purple"),
            compact=True,
        )

    # Fall & confirmation status (Questions 5, 6, 7)
    render_section_header("Fall Check Status", "Clear separation between real events and practice replays")
    left, right = st.columns([1.25, 1.0])
    with left:
        if latest is None:
            render_empty_state(
                "No Possible Fall Recorded",
                "The system has not recorded any suspected-fall alerts yet. "
                "When a sudden fall-like movement is flagged, it will appear here clearly.",
            )
        else:
            if latest_is_replay:
                headline = "Practice / Replay Alert Recorded (NOT a Real Emergency)"
                banner_tone = "purple"
            elif latest_review == "confirmed":
                headline = "Real Fall Alert — Confirmed by Reviewer"
                banner_tone = "pink"
            elif latest_review == "false_alarm":
                headline = "Previous Alert Marked as False Alarm"
                banner_tone = "green"
            else:
                headline = "Possible Fall Detected — Needs Human Check"
                banner_tone = "pink"

            prov = f"REPLAY: {latest['source_type']}" if latest_is_replay else "REAL"
            render_callout(
                headline,
                "",
                tone=banner_tone,
                body_html=(
                    f'<div style="display:flex;flex-wrap:wrap;gap:0.4rem;margin:0.35rem 0 0.55rem 0;">'
                    f'{pill_html(prov, source_tone(latest.get("source_type")))}'
                    f'{pill_html("Review: " + latest_review, "amber" if latest_review == "not_reviewed" else "green", dot=False)}'
                    f'{pill_html("Guardian: Open Safety & Guardian", "purple", dot=False)}'
                    f'</div>'
                    f'<strong>Message:</strong> {esc(latest["alert_text"])}<br/>'
                    f'<strong>Time (UTC):</strong> <code>{esc(latest["created_at_utc"])}</code><br/>'
                    f'<strong>Next Step:</strong> Open <em>Safety &amp; Guardian</em> in the sidebar to tap '
                    f'<em>I am OK</em> / <em>I need help</em> or record a guardian response.'
                ),
            )

        # Plain-language rooms card
        room_names = ", ".join(r["name"] for r in rooms) if rooms else "Not configured yet (unknown location)"
        render_callout(
            "Location & Rooms",
            "",
            tone="blue",
            body_html=(
                f"<strong>Configured Rooms:</strong> {esc(room_names)}<br/>"
                f"<strong>GPS Location:</strong> Unavailable (Wi-FiSense does not currently collect GPS data). "
                f"Room names are configured manually and do not automatically track which room a person is in."
            ),
        )

    with right:
        # Questions 8 & 9 ("What should happen next?" & "Is emergency assistance required?")
        if has_real_alerts and has_unreviewed:
            steps_tone = "pink"
            steps_title = "What To Do Right Now (Unreviewed Alert)"
            steps_html = (
                "1. <strong>Check on the person immediately</strong> (in person or by phone).<br/>"
                "2. <strong>If they are hurt or cannot respond:</strong> Call local emergency services right away.<br/>"
                "3. <strong>Record what happened:</strong> Open <em>Alerts</em> to mark this alert as "
                "<em>Confirmed</em>, <em>False Alarm</em>, or <em>Uncertain</em>.<br/>"
                "4. <strong>Remember:</strong> Automatic guardian emails/SMS are not configured yet — contact family directly."
            )
        elif has_unreviewed:
            steps_tone = "purple"
            steps_title = "What Should Happen Next (Practice / Replay Alert)"
            steps_html = (
                "1. There are unreviewed <strong>practice/replay</strong> alerts waiting in the queue.<br/>"
                "2. Open <em>Alerts</em> to review and clear them (replay false alarms never affect REAL statistics).<br/>"
                "3. For real home monitoring, connect verified ESP32-S3 hardware first."
            )
        else:
            steps_tone = "green"
            steps_title = "What Should Happen Next"
            steps_html = (
                "1. <strong>No active real alerts.</strong> Continue normal daily checks.<br/>"
                "2. To run live monitoring, connect the ESP32-S3 sensor board and ask an admin to start monitoring.<br/>"
                "3. To explore how Wi-FiSense works safely offline, an authorized user can run a practice replay "
                "in <em>Advanced View → Live</em>."
            )
        render_callout(steps_title, "", tone=steps_tone, body_html=steps_html)

        with st.container(border=True):
            st.markdown("**Simple Checklist (Current System Setup)**")
            items = [
                ("No cameras / no audio privacy", "Active", "green"),
                ("Backend & database running", "Active" if is_system_ok else "Check", "green" if is_system_ok else "pink"),
                ("Wi-Fi sensing hardware", "Connected" if is_device_connected else "Pending", "green" if is_device_connected else "amber"),
                ("Trained AI model weights", "Loaded" if model_status == "active" else "Training needed", "green" if model_status == "active" else "amber"),
                ("Guardian email / SMS alerts", "Not configured", "purple"),
                ("Person 'I am OK' button", "Coming in Stage 5", "blue"),
            ]
            rows_html = "".join(
                f'<div style="display:flex;justify-content:space-between;align-items:center;'
                f'padding:0.42rem 0;border-bottom:1px solid #EFEBF8;font-size:0.84rem;">'
                f'<span>{esc(label)}</span>{pill_html(state, tone, dot=False)}</div>'
                for label, state, tone in items
            )
            st.markdown(rows_html, unsafe_allow_html=True)

    # Expandable plain-language troubleshooting notes
    hw_notes = rx.get("notes") or []
    with st.expander("Helpful Details & Hardware Notes", expanded=False):
        if hw_notes:
            for n in hw_notes:
                st.write(f"- {n}")
        else:
            st.write("No additional hardware notes reported.")
        if role in {"admin", "reviewer"}:
            st.caption("Tip: Switch to Advanced View in the sidebar to run replays, manage datasets, or inspect technical diagnostics.")
