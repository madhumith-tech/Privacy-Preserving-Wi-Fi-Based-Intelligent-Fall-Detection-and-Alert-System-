"""Simple View Settings page: plain-language privacy, alerts, location consent, 2FA, and logout."""

from __future__ import annotations

import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    handle_view_error,
    render_callout,
    render_kv_grid,
    render_page_hero,
    render_section_header,
)
from frontend.views.totp_section import render_totp_account_section


def render_simple_settings(client: WiFiSenseAPIClient, role: str) -> None:
    """Render everyday account, privacy, notification, location consent, and 2FA settings."""
    try:
        cfg = client.settings()
        envs_payload = client.environments()
        locs_payload = client.locations(limit=10)
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    user_info = st.session_state.get("auth_user") or {}
    username = str(user_info.get("username") or "unknown")
    notif_cfg = cfg.get("notification_channel") or {}
    loc_cfg = cfg.get("location") or {}
    rooms = envs_payload.get("environments", [])
    locs = locs_payload.get("locations", [])

    render_page_hero(
        eyebrow="Simple Caregiver View",
        title="Settings & Privacy",
        subtitle="Manage your account, confirmation timing, location consent, and optional 2FA.",
        badges=[
            ("NO CAMERAS • NO AUDIO", "green"),
            ("LOCAL RESEARCH PROTOTYPE", "amber"),
        ],
    )

    render_callout(
        "Privacy Promise — No Cameras • No Audio",
        "Wi-FiSense never records video or sound. Location coordinates are never invented or shared "
        "in guardian alerts unless explicit consent is recorded and the event comes from live room hardware.",
        tone="green",
    )

    render_section_header("Account & Sign Out", "Signed-in session on this computer")
    render_kv_grid(
        [
            ("Signed In As", username, "blue"),
            ("Access Level", role.title(), "neutral"),
            ("Response Wait Time", f"{int(cfg.get('person_response_timeout_seconds', 60))} seconds", None),
            (
                "Email Alerts",
                "Ready" if (notif_cfg.get("enabled") and notif_cfg.get("configured")) else "Not configured",
                "green" if (notif_cfg.get("enabled") and notif_cfg.get("configured")) else "amber",
            ),
        ],
        card_wrap=True,
    )

    if st.button("Sign Out of This Account", key="simple_settings_logout", type="primary"):
        st.session_state["auth_token"] = None
        st.session_state["auth_user"] = None
        st.session_state.pop("totp_setup_data", None)
        st.session_state.pop("new_recovery_codes", None)
        st.rerun()

    render_section_header("Monitoring & Notification Preferences", "How long alerts wait before notifying guardians")
    if role == "admin":
        with st.form("simple_prefs_form"):
            p1, p2 = st.columns(2)
            with p1:
                person_wait = st.number_input(
                    "Seconds to wait for 'Are you okay?' reply",
                    min_value=5.0,
                    max_value=3600.0,
                    value=float(cfg.get("person_response_timeout_seconds", 60.0)),
                )
            with p2:
                guard_wait = st.number_input(
                    "Seconds to wait for guardian follow-up",
                    min_value=10.0,
                    max_value=7200.0,
                    value=float(cfg.get("guardian_response_timeout_seconds", 180.0)),
                )
            if st.form_submit_button("Save Preferences", type="primary"):
                try:
                    client.update_settings(
                        {
                            "person_response_timeout_seconds": float(person_wait),
                            "guardian_response_timeout_seconds": float(guard_wait),
                        }
                    )
                    render_callout("Preferences Saved", "Confirmation wait times updated.", tone="green")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)
    else:
        render_callout(
            "Alert Timing",
            f"Wait {int(cfg.get('person_response_timeout_seconds', 60))} seconds for an 'Are you okay?' reply "
            f"before marking unanswered. Only administrators can change timing settings.",
            tone="blue",
        )

    render_section_header("Location Consent & Room Privacy", "Explicit permission controls what guardians see")
    consent_count = sum(1 for r in locs if r.get("consent_recorded"))
    render_kv_grid(
        [
            ("Configured Rooms", ", ".join(r["name"] for r in rooms) if rooms else "None set", None),
            ("Consented Location Records", consent_count, "green" if consent_count else "amber"),
            (
                "Share Rounded GPS in Emails",
                "Enabled" if loc_cfg.get("notify_include_coords") else "Room name / note only",
                "blue",
            ),
        ],
        card_wrap=True,
    )

    if role in {"admin", "reviewer"}:
        with st.form("simple_loc_consent_form"):
            st.markdown("**Record Explicit Location Consent (Optional)**")
            room_ids = [""] + [r["environment_id"] for r in rooms]
            sel_room = st.selectbox("Select Room", room_ids, key="s_loc_room")
            pid = st.text_input("Person Identifier (e.g., P001)", value="P001", key="s_loc_pid")
            note_addr = st.text_input("Optional Home Address / Floor Note", key="s_loc_note")
            consent_ok = st.checkbox(
                "The monitored person has given explicit consent to save this room/location for safety alerts.",
                value=False,
                key="s_loc_consent",
            )
            if st.form_submit_button("Save Location Consent"):
                if not sel_room:
                    render_callout("Room Required", "Choose a configured room above, or mark consent only for an existing room.", tone="amber")
                else:
                    try:
                        client.record_location(
                            {
                                "location_type": "configured_room",
                                "participant_id": pid.strip() or None,
                                "environment_id": sel_room,
                                "consent_recorded": consent_ok,
                                "notes": note_addr or None,
                            }
                        )
                        render_callout("Location Consent Saved", "Your privacy choice has been saved.", tone="green")
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)

    render_totp_account_section(
        client,
        key_prefix="simple_tfa",
        heading="Optional Two-Factor Authentication (2FA)",
        subtitle="Add an optional 6-digit phone app check when signing in.",
    )
