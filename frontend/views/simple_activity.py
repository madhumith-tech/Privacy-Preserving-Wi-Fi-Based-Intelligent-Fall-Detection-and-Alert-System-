"""Simple View Activity page: plain-language timeline for family members and caregivers."""

from __future__ import annotations

import pandas as pd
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


def render_simple_activity(client: WiFiSenseAPIClient, role: str) -> None:
    """Render an easy-to-read activity timeline without technical jargon upfront."""
    try:
        ev_payload = client.events(limit=50)
        ds_payload = client.datasets()
        envs_payload = client.environments()
        notif_payload = client.notifications()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    events = ev_payload.get("events", [])
    sessions = ds_payload.get("sessions", [])
    rooms = envs_payload.get("environments", [])
    notifications = notif_payload.get("notifications", [])

    real_sessions = sum(1 for s in sessions if s.get("source_type") == "REAL")
    practice_sessions = len(sessions) - real_sessions
    open_events = sum(1 for e in events if e.get("resolution_status") != "resolved_ok" and e.get("resolution_status") != "resolved_after_check")

    render_page_hero(
        eyebrow="Simple Caregiver View",
        title="Recent Activity",
        subtitle=(
            "A clear timeline of safety checks, monitoring sessions, rooms, and guardian updates. "
            "Practice replays are always labelled separately from real events."
        ),
        badges=[
            ("PRIVACY PRESERVING", "green"),
            ("NO VIDEO OR AUDIO", "blue"),
        ],
    )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Safety Checks", len(events), f"Open / unresolved: {open_events}", tone="blue")
    with k2:
        render_kpi_card("Real Sessions", real_sessions, "From live hardware sensor", tone="green")
    with k3:
        render_kpi_card("Practice Replays", practice_sessions, "Simulated or dataset tests", tone="lavender")
    with k4:
        render_kpi_card("Configured Rooms", len(rooms), "Manually named zones", tone="blue")

    render_section_header("Latest Safety Check Events", "Newest first")
    if not events:
        render_empty_state(
            "All Quiet — No Events Recorded",
            "No fall-like alerts or safety checks have been recorded yet.",
        )
    else:
        for ev in events[:12]:
            is_rep = bool(ev.get("is_replay"))
            prov_label = f"PRACTICE ({ev['source_type']})" if is_rep else "REAL EVENT"
            person_st = str(ev.get("person_response_status", "pending")).replace("_", " ").title()
            guard_st = str(ev.get("guardian_ack_status", "not_notified")).replace("_", " ").title()
            res_st = str(ev.get("resolution_status", "open")).replace("_", " ").title()
            room_name = ev.get("room_name") or "Unknown location"
            st.markdown(
                f'<div class="ws-card">'
                f'<div style="display:flex;flex-wrap:wrap;gap:0.4rem;margin-bottom:0.45rem;">'
                f'{pill_html(prov_label, source_tone(ev.get("source_type")))}'
                f'{pill_html("Person: " + person_st, "green" if person_st == "Ok" else ("pink" if person_st == "Needs Help" else "amber"), dot=False)}'
                f'{pill_html("Guardian: " + guard_st, "blue", dot=False)}'
                f'{pill_html("Status: " + res_st, "green" if "Resolved" in res_st else "amber", dot=False)}'
                f'</div>'
                f'<div style="font-size:0.96rem;font-weight:700;color:var(--ws-navy);margin-bottom:0.25rem;">'
                f'{esc(ev.get("alert_text") or "Suspected fall: human check required")}'
                f'</div>'
                f'<div style="font-size:0.82rem;color:var(--ws-text-secondary);">'
                f'<strong>Room:</strong> {esc(room_name)} &bull; '
                f'<strong>Time (UTC):</strong> <code>{esc(ev["created_at_utc"])}</code>'
                f'</div>'
                f'</div>',
                unsafe_allow_html=True,
            )

    render_section_header("Monitoring Sessions", "Real sensor runs and offline practice replays")
    if not sessions:
        render_empty_state(
            "No Monitoring Sessions Yet",
            "Connect a Wi-FiSense sensor or ask an authorized user to run an offline replay test.",
        )
    else:
        rows = [
            {
                "Type": "PRACTICE" if s.get("is_replay") else "REAL",
                "Source": s.get("source_type"),
                "Session": s.get("session_id"),
                "Room": s.get("environment_id") or "Not assigned",
                "Started (UTC)": s.get("started_at_utc"),
                "Updates": s.get("frame_count"),
            }
            for s in sessions[:30]
        ]
        st.dataframe(pd.DataFrame(rows), width="stretch")

    if notifications:
        with st.expander("Recent Guardian Notification Activity", expanded=False):
            n_rows = [
                {
                    "Time (UTC)": n.get("updated_at_utc"),
                    "Trigger": n.get("trigger_reason"),
                    "Status": n.get("status"),
                    "Recipient": n.get("recipient_masked"),
                    "Replay?": bool(n.get("is_replay")),
                }
                for n in notifications[:25]
            ]
            st.dataframe(pd.DataFrame(n_rows), width="stretch")

    render_callout(
        "About Location Privacy",
        "Wi-FiSense never invents GPS coordinates or room positions. Configured rooms reflect manual "
        "setup labels only; GPS coordinates are stored only when explicitly provided with consent.",
        tone="blue",
    )
