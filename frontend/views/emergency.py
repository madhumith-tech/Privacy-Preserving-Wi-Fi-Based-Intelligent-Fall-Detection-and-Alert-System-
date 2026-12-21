"""Person Safety Confirmation & Mobile-Friendly Guardian Emergency Response Panel (Stages 5 & 7)."""

from __future__ import annotations

import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    esc,
    handle_view_error,
    pill_html,
    render_callout,
    render_empty_state,
    render_kv_grid,
    render_page_hero,
    render_section_header,
    source_tone,
)


def _person_tone(status: str) -> str:
    return {
        "ok": "green",
        "needs_help": "pink",
        "unresponsive": "amber",
        "pending": "blue",
    }.get(status, "neutral")


def _guardian_tone(status: str) -> str:
    return {
        "resolved": "green",
        "acknowledged": "blue",
        "handled_personally": "purple",
        "assistance_requested": "pink",
        "notified": "amber",
        "escalated": "pink",
    }.get(status, "neutral")


def _resolution_tone(status: str) -> str:
    return {
        "resolved_ok": "green",
        "resolved_after_check": "green",
        "unresolved_emergency": "pink",
        "open": "amber",
    }.get(status, "neutral")


def _render_four_statuses(ev: dict) -> None:
    """Explicitly display the 4 independent workflow states without conflating them."""
    render_kv_grid(
        [
            ("1. AI Verification", ev.get("ai_verification_status", "unknown"), "purple"),
            ("2. Person Response", ev.get("person_response_status", "pending"), _person_tone(str(ev.get("person_response_status")))),
            ("3. Guardian Ack", ev.get("guardian_ack_status", "not_notified"), _guardian_tone(str(ev.get("guardian_ack_status")))),
            ("4. Operator Review", ev.get("operator_review_status", "not_reviewed"), "blue"),
            ("Resolution Status", ev.get("resolution_status", "open"), _resolution_tone(str(ev.get("resolution_status")))),
            ("Location", ev.get("room_name", "Unknown location"), "neutral"),
            ("GPS Status", "UNAVAILABLE", "amber"),
            ("Hospital Contact", ev.get("hospital_contact_status", "not_initiated"), "neutral"),
        ],
        card_wrap=True,
    )


def _render_guardian_three_choices(
    *,
    key_prefix: str,
    on_submit,
    include_guardian_identity: bool = False,
    guardian_options: list[dict] | None = None,
) -> None:
    """Render the 3 mobile-friendly guardian response options honestly."""
    render_callout(
        "Honest Assistance Notice",
        "No automated hospital or ambulance dispatch integration is active. Selecting an option "
        "records your decision in the audit trail — always contact emergency services or the "
        "chosen hospital directly if urgent medical help is needed.",
        tone="amber",
    )

    sel_gid = None
    sel_label = None
    if include_guardian_identity and guardian_options:
        opts = [g["guardian_id"] for g in guardian_options]
        sel_gid = st.selectbox(
            "Acting Guardian",
            opts,
            key=f"{key_prefix}_gid",
            format_func=lambda gid: next(
                f"{x['full_name']} ({x['relationship']})" for x in guardian_options if x["guardian_id"] == gid
            ),
        )
        sel_label = next(x["full_name"] for x in guardian_options if x["guardian_id"] == sel_gid)

    tab1, tab2, tab3 = st.tabs(
        [
            "Option A: Arrange Assistance",
            "Option B: Preferred Hospital",
            "Option C: I Will Handle This",
        ]
    )

    with tab1:
        st.markdown("**Arrange Assistance Using Verified Available Options**")
        st.caption(
            "No live hospital directory or automated dispatch API is connected yet. "
            "Use direct phone contact with local emergency services or a verified care contact, "
            "then record your action below."
        )
        notes_a = st.text_input("Notes (e.g., who you are calling)", key=f"{key_prefix}_notes_a")
        if st.button("Record: Arranging Assistance", type="primary", key=f"{key_prefix}_btn_a", width="stretch"):
            on_submit(
                {
                    "action": "arrange_assistance",
                    "guardian_id": sel_gid,
                    "guardian_label": sel_label,
                    "notes": notes_a or None,
                }
            )

    with tab2:
        st.markdown("**Record a Preferred Hospital**")
        st.caption(
            "Enter the hospital details chosen by the family/guardian. "
            "Wi-FiSense stores this choice ONLY — it does NOT contact or notify the hospital."
        )
        with st.form(f"{key_prefix}_hosp_form"):
            h_name = st.text_input("Hospital Name (required)")
            h_addr = st.text_input("Hospital Address (optional)")
            h_contact = st.text_input("Hospital Phone / Contact (optional)")
            h_loc = st.text_input("Location / Map Note (optional — do not invent coordinates)")
            h_notes = st.text_input("Additional Notes (optional)")
            if st.form_submit_button("Save Preferred Hospital Choice", type="primary", width="stretch"):
                on_submit(
                    {
                        "action": "preferred_hospital",
                        "guardian_id": sel_gid,
                        "guardian_label": sel_label,
                        "hospital_name": h_name,
                        "hospital_address": h_addr or None,
                        "hospital_contact": h_contact or None,
                        "hospital_location_note": h_loc or None,
                        "notes": h_notes or None,
                    }
                )

    with tab3:
        st.markdown("**I Will Handle This Situation**")
        st.caption(
            "Acknowledging does NOT automatically close an emergency. It only resolves after you "
            "explicitly confirm the person's safety has been verified and no further help is needed."
        )
        with st.form(f"{key_prefix}_handle_form"):
            p_contacted = st.checkbox("I have contacted the person directly", value=False)
            p_safe = st.checkbox("I have verified the person is safe", value=False)
            p_help = st.checkbox("Assistance is still required", value=True)
            h3_notes = st.text_input("Update / Check Notes (optional)")
            if st.form_submit_button("Record: I Am Handling This", type="primary", width="stretch"):
                on_submit(
                    {
                        "action": "handle_personally",
                        "guardian_id": sel_gid,
                        "guardian_label": sel_label,
                        "person_contacted": p_contacted,
                        "person_safety_verified": p_safe,
                        "assistance_still_required": p_help,
                        "notes": h3_notes or None,
                    }
                )


def render_token_guardian_panel(client: WiFiSenseAPIClient, token: str) -> None:
    """Standalone mobile-friendly panel reached via expiring ?guardian_token=... link."""
    try:
        payload = client.get_guardian_event_by_token(token)
    except Exception as exc:  # noqa: BLE001
        render_page_hero(
            eyebrow="Guardian Emergency Link",
            title="Link Unavailable or Expired",
            subtitle="This guardian response link could not be validated.",
            badges=[("ACCESS DENIED", "pink")],
        )
        handle_view_error(exc)
        return

    ev = payload["event"]
    g = payload["guardian"]
    is_rep = bool(ev.get("is_replay"))

    render_page_hero(
        eyebrow="Secure Guardian Emergency Panel",
        title="Safety Check Response",
        subtitle=f"Responding as {g['full_name']} ({g['relationship']}). Link expires {payload['expires_at_utc']}.",
        badges=[
            (f"REPLAY: {ev['source_type']}" if is_rep else "REAL EVENT", source_tone(ev["source_type"])),
            (ev["resolution_status"].upper(), _resolution_tone(ev["resolution_status"])),
        ],
    )

    _render_four_statuses(ev)

    def _submit_tok(body: dict) -> None:
        try:
            client.submit_guardian_response_by_token(token, body)
            render_callout("Response Recorded", "Your response has been saved to the emergency audit trail.", tone="green")
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            handle_view_error(exc)

    _render_guardian_three_choices(key_prefix="tok_panel", on_submit=_submit_tok)

    responses = payload.get("guardian_responses") or []
    if responses:
        render_section_header("Recorded Guardian Responses", "Timestamped audit history")
        for r in responses:
            st.markdown(
                f"- `{esc(r['responded_at_utc'])}` — **{esc(r['action'])}** "
                f"by `{esc(r['guardian_label'])}` "
                f"{('— Hospital: ' + esc(r['hospital_name'])) if r.get('hospital_name') else ''} "
                f"{('— ' + esc(r['notes'])) if r.get('notes') else ''}"
            )


def render_emergency_center(client: WiFiSenseAPIClient, role: str) -> None:
    """Authenticated Person Safety Confirmation & Guardian Response Center."""
    try:
        ev_payload = client.events()
        g_payload = client.guardians()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    events = ev_payload.get("events", [])
    guardians = g_payload.get("guardians", [])
    chan = ev_payload.get("notification_channel", {})

    render_page_hero(
        eyebrow="Safety Check & Escalation",
        title="Person Confirmation & Guardian Panel",
        subtitle=(
            "Separate tracking for AI verification, person safety confirmation ('I am OK' / 'I need help'), "
            "guardian acknowledgement, and operator review."
        ),
        badges=[
            (f"TIMEOUT: {int(ev_payload.get('person_response_timeout_seconds', 60))}s", "blue"),
            ("SMTP ON" if chan.get("enabled") and chan.get("configured") else "SMTP OFF", "green" if chan.get("enabled") and chan.get("configured") else "amber"),
        ],
    )

    if not events:
        render_empty_state(
            "No Safety Events Yet",
            "When a suspected-fall alert is generated, the person safety confirmation buttons "
            "and guardian response options will appear here.",
        )
        return

    # Select active event
    ev_ids = [e["event_id"] for e in events]
    sel_eid = st.selectbox(
        "Select Emergency / Safety Event",
        ev_ids,
        format_func=lambda eid: next(
            (
                f"[{'REPLAY' if x['is_replay'] else 'REAL'}] {x['event_id']} | "
                f"Person: {x['person_response_status']} | Guardian: {x['guardian_ack_status']} | "
                f"Res: {x['resolution_status']}"
            )
            for x in events
            if x["event_id"] == eid
        ),
    )
    ev = next(x for x in events if x["event_id"] == sel_eid)

    if ev["is_replay"]:
        render_callout(
            "Practice / Replay Event",
            "This event came from SIMULATED or PUBLIC DATASET data. It is strictly blocked from "
            "sending real SMTP emails to guardians.",
            tone="purple",
        )

    _render_four_statuses(ev)

    # Step 2: Big accessible Person Safety Confirmation buttons
    render_section_header(
        "Step 2: Person Safety Confirmation",
        f"Deadline (UTC): {ev['person_response_deadline_utc']} — No response becomes 'unresponsive' (does NOT prove a fall).",
    )
    p1, p2 = st.columns(2)
    with p1:
        if st.button("I am OK", key=f"ok_{sel_eid}", width="stretch"):
            try:
                client.submit_person_response(sel_eid, "ok", notes="Confirmed OK via dashboard")
                render_callout("Response Saved", "Recorded: Person confirmed 'I am OK'.", tone="green")
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                handle_view_error(exc)
    with p2:
        if st.button("I need help", type="primary", key=f"help_{sel_eid}", width="stretch"):
            try:
                res = client.submit_person_response(sel_eid, "needs_help", notes="Requested help via dashboard")
                notif = res.get("notification") or {}
                if notif.get("skipped_replay"):
                    render_callout("Help Recorded (Replay Blocked)", "Marked 'needs_help'. Replay alert did NOT send real email.", tone="purple")
                else:
                    render_callout(
                        "Help Recorded",
                        f"Marked 'needs_help'. Guardian emails sent: {notif.get('sent', 0)}, failed: {notif.get('failed', 0)}.",
                        tone="pink",
                    )
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                handle_view_error(exc)

    # Preferred hospital summary if recorded
    if ev.get("preferred_hospital_name"):
        render_callout(
            "Preferred Hospital Recorded (Manual Contact Required)",
            "",
            tone="blue",
            body_html=(
                f"<strong>Name:</strong> {esc(ev['preferred_hospital_name'])}<br/>"
                f"<strong>Address:</strong> {esc(ev.get('preferred_hospital_address') or 'not provided')}<br/>"
                f"<strong>Contact:</strong> {esc(ev.get('preferred_hospital_contact') or 'not provided')}<br/>"
                f"<strong>Location Note:</strong> {esc(ev.get('preferred_hospital_location_note') or 'not provided')}<br/>"
                f"<em>Status: {esc(ev.get('hospital_contact_status'))} — no automated hospital dispatch confirmed.</em>"
            ),
        )

    # Step 3: Guardian Response Panel (reviewer/admin)
    if role in {"admin", "reviewer"}:
        render_section_header("Step 3: Guardian Emergency Response Panel", "Mobile-friendly decision capture")

        def _submit_auth(body: dict) -> None:
            try:
                client.submit_guardian_response(sel_eid, body)
                render_callout("Guardian Action Recorded", f"Saved '{body['action']}' in emergency audit trail.", tone="green")
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                handle_view_error(exc)

        _render_guardian_three_choices(
            key_prefix=f"auth_{sel_eid}",
            on_submit=_submit_auth,
            include_guardian_identity=bool(guardians),
            guardian_options=guardians,
        )

        # Manual notification & expiring link generation
        with st.expander("Dispatch Notification / Generate Expiring Guardian Link", expanded=False):
            c1, c2 = st.columns(2)
            with c1:
                if st.button("Send / Retry Guardian Email Notification", key=f"notify_{sel_eid}"):
                    try:
                        out = client.notify_event_guardians(sel_eid, trigger_reason="manual_test")
                        st.json(out)
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
            with c2:
                if guardians:
                    link_gid = st.selectbox(
                        "Guardian for secure expiring link",
                        [g["guardian_id"] for g in guardians],
                        key=f"lgid_{sel_eid}",
                    )
                    if st.button("Generate Expiring Response Link", key=f"genlink_{sel_eid}"):
                        try:
                            lnk = client.create_guardian_link(sel_eid, link_gid)
                            st.code(lnk["response_url"])
                            st.caption(f"Expires UTC: {lnk['expires_at_utc']} (token stored only as SHA-256 hash in SQLite).")
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
                else:
                    st.caption("Register a guardian first to generate an expiring response link.")
    else:
        render_callout("Read-Only Guardian Panel", "Recording guardian responses requires reviewer or admin role.", tone="blue")

    # Timeline & Audit History
    render_section_header("Event Audit Timeline", "Separate records for person confirmation, guardian actions, and notifications")
    try:
        tl = client.event_timeline(sel_eid)
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    t1, t2, t3 = st.columns(3)
    with t1:
        st.markdown("**Person Response History**")
        for h in tl.get("person_response_history", []):
            st.markdown(
                f"- `{esc(h['responded_at_utc'])}` — `{esc(h['previous_status'])}` → **`{esc(h['new_status'])}`** "
                f"({esc(h['channel'])})"
            )
    with t2:
        st.markdown("**Guardian Responses**")
        gres = tl.get("guardian_responses", [])
        if not gres:
            st.caption("No guardian responses yet.")
        for gr in gres:
            st.markdown(
                f"- `{esc(gr['responded_at_utc'])}` — **{esc(gr['action'])}** by `{esc(gr['guardian_label'])}`"
            )
    with t3:
        st.markdown("**Notification Logs**")
        nlogs = tl.get("notifications", [])
        if not nlogs:
            st.caption("No notifications logged yet.")
        for nl in nlogs:
            st.markdown(
                f"- `{esc(nl['updated_at_utc'])}` — **{esc(nl['status'])}** "
                f"({esc(nl['trigger_reason'])}, to `{esc(nl['recipient_masked'])}`)"
            )
