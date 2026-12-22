"""Simple View Alerts page: plain-language alerts, active confirmation countdown, and responses."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    esc,
    handle_view_error,
    pill_html,
    render_callout,
    render_empty_state,
    render_kpi_card,
    render_kv_grid,
    render_page_hero,
    render_section_header,
    source_tone,
)


def compute_remaining_seconds(deadline_utc: str | None, *, now_utc: datetime | None = None) -> int | None:
    """Return remaining seconds until ISO UTC deadline, or None if unparseable."""
    if not deadline_utc:
        return None
    try:
        dl = datetime.fromisoformat(str(deadline_utc))
        if dl.tzinfo is None:
            dl = dl.replace(tzinfo=timezone.utc)
        ref = now_utc or datetime.now(timezone.utc)
        return max(0, int((dl.astimezone(timezone.utc) - ref.astimezone(timezone.utc)).total_seconds()))
    except ValueError:
        return None


def _plain_initial_check(ev: dict[str, Any]) -> tuple[str, str]:
    status = str(ev.get("ai_verification_status") or "")
    if status:
        return ("Detected", "amber")
    return ("Pending", "neutral")


def _plain_followup_check(ev: dict[str, Any]) -> tuple[str, str]:
    s = str(ev.get("ai_verification_status") or "").upper()
    if "VERIFIED" in s:
        return ("Checked & Flagged", "pink")
    if "UNCERTAIN" in s:
        return ("Uncertain", "amber")
    if "REJECT" in s:
        return ("Cleared", "green")
    return ("Checking", "blue")


def _plain_person_status(status: str) -> tuple[str, str]:
    return {
        "pending": ("Waiting for your answer", "amber"),
        "ok": ("Answered: I AM OK", "green"),
        "needs_help": ("Answered: I NEED HELP", "pink"),
        "unresponsive": ("No answer before timeout", "amber"),
    }.get(status, (status.replace("_", " ").title(), "neutral"))


def _plain_guardian_status(status: str) -> tuple[str, str]:
    return {
        "not_notified": ("Not notified yet", "neutral"),
        "notified": ("Guardian notified", "amber"),
        "acknowledged": ("Guardian acknowledged", "blue"),
        "handled_personally": ("Guardian handling personally", "green"),
        "preferred_hospital": ("Preferred hospital chosen", "blue"),
        "arrange_assistance": ("Arranging assistance", "pink"),
        "assistance_requested": ("Arranging assistance", "pink"),
        "resolved": ("Checked & completed", "green"),
        "escalated": ("Needs urgent follow-up", "pink"),
    }.get(status, (status.replace("_", " ").title(), "neutral"))


def _plain_review_status(status: str) -> tuple[str, str]:
    return {
        "not_reviewed": ("Not checked yet", "amber"),
        "confirmed": ("Confirmed event", "green"),
        "false_alarm": ("False alarm", "blue"),
        "uncertain": ("Uncertain", "neutral"),
    }.get(status, (status.replace("_", " ").title(), "neutral"))


def _plain_delivery_status(logs: list[dict[str, Any]], notif_cfg: dict[str, Any]) -> tuple[str, str]:
    if not logs:
        if notif_cfg.get("enabled") and notif_cfg.get("configured"):
            return ("Ready (not sent yet)", "neutral")
        return ("Email alerts not configured", "amber")
    latest = str(logs[0].get("status") or "")
    return {
        "sent": ("Email sent (server accepted)", "green"),
        "failed": ("Email delivery failed", "pink"),
        "skipped_replay": ("Blocked (practice replay)", "purple"),
        "skipped_unconfigured": ("Email not configured", "amber"),
        "skipped_unverified": ("Contact not verified", "amber"),
        "sending": ("Sending...", "blue"),
        "pending": ("Queued", "blue"),
    }.get(latest, (latest.replace("_", " ").title(), "neutral"))


def _next_required_action(ev: dict[str, Any]) -> str:
    p = str(ev.get("person_response_status") or "pending")
    g = str(ev.get("guardian_ack_status") or "not_notified")
    r = str(ev.get("operator_review_status") or "not_reviewed")
    res = str(ev.get("resolution_status") or "open")
    if p == "pending":
        return "Ask the person to tap 'I AM OK' or 'I NEED HELP', or check on them directly."
    if res in {"resolved_ok", "resolved_after_check"}:
        if r == "not_reviewed":
            return "Safety confirmed. Optional: mark final check complete."
        return "No immediate action needed."
    if p in {"needs_help", "unresponsive"} and g in {"not_notified", "notified"}:
        return "Check on the person directly right away, then record a guardian response."
    if r == "not_reviewed":
        return "Review whether this alert was a real event or a false alarm."
    return "Follow up directly if anyone still needs help."


def render_simple_alerts(client: WiFiSenseAPIClient, role: str) -> None:
    """Render plain-language Alerts, 'Are you okay?' countdown, and guardian/review actions."""
    demo_mode = bool(st.session_state.get("ws_demo_mode"))
    signal_only = bool(st.session_state.get("ws_signal_only_mode"))
    try:
        ev_payload = client.events(limit=40)
        notif_payload = client.notifications()
        guardians_payload = client.guardians()
        if demo_mode:
            hospitals = []
        else:
            try:
                hospitals = client.hospitals().get("hospitals", [])
            except Exception:  # noqa: BLE001
                hospitals = []
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    events = ev_payload.get("events", [])
    notifications = notif_payload.get("notifications", [])
    notif_cfg = ev_payload.get("notification_channel") or {}
    guardians = guardians_payload.get("guardians", [])

    render_page_hero(
        eyebrow="Simple Caregiver View",
        title="Safety Alerts",
        subtitle=(
            "Plain-language updates when movement looks like a possible fall. "
            "No cameras • No audio."
        ),
        badges=[
            ("NO CAMERAS • NO AUDIO", "green"),
            ("RESEARCH PROTOTYPE", "amber"),
        ],
    )

    render_callout(
        "Important Notice",
        "This research prototype is NOT a certified medical or emergency service. "
        "It cannot tell if anyone is injured and never contacts emergency services on its own."
        + (" Running in signal-only demo mode on simulated patterns." if (demo_mode or signal_only) else ""),
        tone="amber",
    )

    pending_ev = next((e for e in events if e.get("person_response_status") == "pending"), None)
    if pending_ev is not None:
        rem = compute_remaining_seconds(pending_ev.get("person_response_deadline_utc"))
        is_rep = bool(pending_ev.get("is_replay"))
        ev_badge = f"PRACTICE ({pending_ev['source_type']})" if is_rep else "REAL EVENT"
        timer_text = (
            f"Time remaining before timeout: {rem} seconds"
            if rem is not None and rem > 0
            else "Response time elapsed (no answer does NOT prove a fall occurred)."
        )
        render_callout(
            f"Are you okay? — {ev_badge}",
            f"{timer_text}. Tap one of the buttons below right away.",
            tone="purple" if is_rep else "pink",
        )
        c_ok, c_help, c_ref = st.columns([1.2, 1.2, 0.8])
        with c_ok:
            if st.button("I AM OK", key=f"sa_ok_{pending_ev['event_id']}", width="stretch"):
                try:
                    client.submit_person_response(pending_ev["event_id"], "ok", notes="Confirmed OK on Alerts")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)
        with c_help:
            if st.button("I NEED HELP", type="primary", key=f"sa_help_{pending_ev['event_id']}", width="stretch"):
                try:
                    client.submit_person_response(pending_ev["event_id"], "needs_help", notes="Requested help on Alerts")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)
        with c_ref:
            if st.button("Refresh Timer", key=f"sa_ref_{pending_ev['event_id']}", width="stretch"):
                st.rerun()

    real_ev = sum(1 for e in events if not e.get("is_replay"))
    rep_ev = sum(1 for e in events if e.get("is_replay"))
    waiting_ev = sum(1 for e in events if e.get("person_response_status") == "pending")
    k1, k2, k3 = st.columns(3)
    with k1:
        render_kpi_card("Real Events", real_ev, "From room sensor", tone="pink" if real_ev else "green")
    with k2:
        render_kpi_card("Practice Tests", rep_ev, "Simulated or sample tests", tone="blue")
    with k3:
        render_kpi_card("Waiting for Answer", waiting_ev, "Needs 'Are you okay?' reply", tone="amber" if waiting_ev else "green")

    render_section_header("Alert History & Status Tracks", "Each check stays separate so nothing is assumed")
    if not events:
        render_empty_state(
            "No Safety Alerts",
            "Everything is quiet. Any possible fall alerts or practice tests will appear here.",
        )
        return

    for ev in events[:20]:
        eid = ev["event_id"]
        aid = ev["alert_id"]
        is_rep = bool(ev.get("is_replay"))
        ev_type = f"Practice Test ({ev['source_type']})" if is_rep else "Real Room Event"
        ev_notifs = [n for n in notifications if n.get("event_id") == eid]

        s_init = _plain_initial_check(ev)
        s_follow = _plain_followup_check(ev)
        s_person = _plain_person_status(str(ev.get("person_response_status") or "pending"))
        s_guard = _plain_guardian_status(str(ev.get("guardian_ack_status") or "not_notified"))
        s_rev = _plain_review_status(str(ev.get("operator_review_status") or "not_reviewed"))
        s_deliv = _plain_delivery_status(ev_notifs, notif_cfg)
        next_step = _next_required_action(ev)

        rem = (
            compute_remaining_seconds(ev.get("person_response_deadline_utc"))
            if ev.get("person_response_status") == "pending"
            else None
        )
        header = f"[{ev_type}] {ev['created_at_utc']} — Person: {s_person[0]} | Guardian: {s_guard[0]}"

        with st.expander(header, expanded=(ev.get("person_response_status") == "pending")):
            st.markdown(
                f'<div class="ws-card">'
                f'<div style="display:flex;flex-wrap:wrap;gap:0.4rem;margin-bottom:0.55rem;">'
                f'{pill_html(ev_type, source_tone(ev.get("source_type")))}'
                f'{pill_html(s_person[0], s_person[1])}'
                f'</div>'
                f'<div style="font-size:0.95rem;font-weight:680;color:var(--ws-navy);margin-bottom:0.35rem;">'
                f'Possible fall detected — human check required'
                f'</div>'
                f'<div style="font-size:0.84rem;color:var(--ws-text-secondary);">'
                f'<strong>Next Required Action:</strong> {esc(next_step)}'
                f'{f" <br/><strong>Countdown:</strong> {rem}s remaining" if rem is not None else ""}'
                f'</div>'
                f'</div>',
                unsafe_allow_html=True,
            )

            render_kv_grid(
                [
                    ("1. Initial Alert Check", s_init[0], s_init[1]),
                    ("2. Follow-Up Motion Check", s_follow[0], s_follow[1]),
                    ("3. Person Confirmation", s_person[0], s_person[1]),
                    ("4. Guardian Response", s_guard[0], s_guard[1]),
                    ("5. Human Review", s_rev[0], s_rev[1]),
                    ("6. Message Delivery", s_deliv[0], s_deliv[1]),
                ]
            )

            if ev.get("preferred_hospital_name"):
                render_callout(
                    "Chosen Hospital (Call Directly If Needed)",
                    f"{ev['preferred_hospital_name']} — {ev.get('preferred_hospital_address') or 'Address not entered'} "
                    f"(Phone: {ev.get('preferred_hospital_contact') or 'not entered'})",
                    tone="blue",
                )

            if ev.get("person_response_status") == "pending":
                b1, b2 = st.columns(2)
                with b1:
                    if st.button("I AM OK", key=f"card_ok_{eid}", width="stretch"):
                        try:
                            client.submit_person_response(eid, "ok", notes="Confirmed OK from Alerts list")
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
                with b2:
                    if st.button("I NEED HELP", type="primary", key=f"card_help_{eid}", width="stretch"):
                        try:
                            client.submit_person_response(eid, "needs_help", notes="Requested help from Alerts list")
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)

            if role in {"admin", "reviewer"}:
                g_col, r_col = st.columns(2)
                with g_col:
                    st.markdown("**Guardian Action**")
                    g_opts = [g["guardian_id"] for g in guardians]
                    chosen_gid = (
                        st.selectbox(
                            "Acting Guardian",
                            g_opts,
                            key=f"sg_gid_{eid}",
                            format_func=lambda gid: next(
                                f"{x['full_name']} ({x['relationship']})"
                                for x in guardians
                                if x["guardian_id"] == gid
                            ),
                        )
                        if g_opts
                        else None
                    )
                    g_label = (
                        next(x["full_name"] for x in guardians if x["guardian_id"] == chosen_gid)
                        if chosen_gid
                        else None
                    )
                    if st.button("I WILL HANDLE THE SITUATION", key=f"sg_handle_{eid}", width="stretch"):
                        try:
                            client.submit_guardian_response(
                                eid,
                                {
                                    "action": "handle_personally",
                                    "guardian_id": chosen_gid,
                                    "guardian_label": g_label,
                                    "person_contacted": True,
                                    "person_safety_verified": True,
                                    "assistance_still_required": False,
                                    "notes": "Handled via Simple Alerts",
                                },
                            )
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)

                    if st.button("Arrange Assistance", key=f"sg_assist_{eid}", width="stretch"):
                        try:
                            client.submit_guardian_response(
                                eid,
                                {
                                    "action": "arrange_assistance",
                                    "guardian_id": chosen_gid,
                                    "guardian_label": g_label,
                                    "notes": "Guardian arranging assistance directly",
                                },
                            )
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)

                    if hospitals:
                        h_pick = st.selectbox(
                            "Preferred Hospital (from saved directory)",
                            [h["hospital_id"] for h in hospitals],
                            key=f"sg_hosp_{eid}",
                            format_func=lambda hid: next(
                                x["name"] for x in hospitals if x["hospital_id"] == hid
                            ),
                        )
                        if st.button("Save Preferred Hospital", key=f"sg_saveh_{eid}", width="stretch"):
                            h_obj = next(x for x in hospitals if x["hospital_id"] == h_pick)
                            try:
                                client.submit_guardian_response(
                                    eid,
                                    {
                                        "action": "preferred_hospital",
                                        "guardian_id": chosen_gid,
                                        "guardian_label": g_label,
                                        "hospital_name": h_obj["name"],
                                        "hospital_address": h_obj.get("address"),
                                        "hospital_contact": h_obj.get("phone"),
                                    },
                                )
                                st.rerun()
                            except Exception as exc:  # noqa: BLE001
                                handle_view_error(exc)

                with r_col:
                    st.markdown("**Mark Human Check**")
                    rev_choice = st.selectbox(
                        "Check Outcome",
                        ["confirmed", "false_alarm", "uncertain"],
                        key=f"sg_rev_{eid}",
                        format_func=lambda x: {
                            "confirmed": "Real event confirmed",
                            "false_alarm": "False alarm",
                            "uncertain": "Uncertain",
                        }[x],
                    )
                    rev_note = st.text_input("Short note (optional)", key=f"sg_rnote_{eid}")
                    if st.button("Save Check Result", key=f"sg_saver_{eid}", width="stretch"):
                        try:
                            client.review_alert(aid, rev_choice, notes=rev_note)
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
            else:
                st.caption("Signed in with view-only access. Ask an admin or reviewer to update guardian or check decisions.")
