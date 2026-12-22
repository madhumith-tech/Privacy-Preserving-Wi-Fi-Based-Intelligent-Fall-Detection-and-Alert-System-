"""Simple View Guardians page: trusted contacts, status, notification rules, and history."""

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
)


def render_simple_guardians(client: WiFiSenseAPIClient, role: str) -> None:
    """Render a plain-language Guardians & Caregiver Contacts page respecting RBAC & privacy."""
    try:
        g_payload = client.guardians()
        a_payload = client.guardian_assignments()
        n_payload = client.notifications()
        ev_payload = client.events(limit=30)
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    guardians = g_payload.get("guardians", [])
    assignments = a_payload.get("assignments", [])
    notifications = n_payload.get("notifications", [])
    events = ev_payload.get("events", [])
    chan = g_payload.get("notification_channel", {})
    email_ready = bool(chan.get("enabled") and chan.get("configured"))

    render_page_hero(
        eyebrow="Simple Caregiver View",
        title="Trusted Guardians",
        subtitle=(
            "Family members and caregivers who can be alerted during real events. "
            "Contact details stay masked for view-only accounts."
        ),
        badges=[
            ("EMAIL ALERTS READY" if email_ready else "EMAIL ALERTS NOT SET UP", "green" if email_ready else "amber"),
            ("NO CAMERAS • NO AUDIO", "green"),
        ],
    )

    verified_ct = sum(1 for g in guardians if g.get("is_verified") and g.get("is_active"))
    ack_events = [e for e in events if e.get("guardian_ack_status") not in (None, "not_notified")]
    k1, k2, k3 = st.columns(3)
    with k1:
        render_kpi_card("Trusted Contacts", len(guardians), "Total saved guardians", tone="blue")
    with k2:
        render_kpi_card("Verified & Active", verified_ct, "Confirmed ready to reach", tone="green" if verified_ct else "amber")
    with k3:
        render_kpi_card("Guardian Replies", len(ack_events), "Events with a caregiver reply", tone="blue")

    render_section_header("Saved Guardians", "Privacy masking applies automatically for view-only users")
    if not guardians:
        render_empty_state(
            "No Guardians Saved Yet",
            "Ask an administrator to add a trusted family member or caregiver contact.",
        )
    else:
        for g in guardians:
            contact_email = g.get("email") if role in {"admin", "reviewer"} else g.get("email_masked")
            contact_phone = g.get("phone") if role in {"admin", "reviewer"} else g.get("phone_masked")
            prefs: list[str] = []
            if g.get("notify_on_needs_help"):
                prefs.append("When help requested")
            if g.get("notify_on_unresponsive"):
                prefs.append("When no reply before timeout")
            if g.get("notify_on_possible_fall"):
                prefs.append("Immediately on possible fall")
            pref_text = ", ".join(prefs) if prefs else "Manual link only"
            ver_pill = pill_html("Verified Contact" if g.get("is_verified") else "Needs Verification", "green" if g.get("is_verified") else "amber")
            act_pill = pill_html("Active" if g.get("is_active") else "Paused", "blue" if g.get("is_active") else "neutral", dot=False)
            st.markdown(
                f'<div class="ws-card">'
                f'<div style="display:flex;flex-wrap:wrap;gap:0.4rem;margin-bottom:0.4rem;">'
                f'{ver_pill}{act_pill}'
                f'</div>'
                f'<div style="font-size:0.96rem;font-weight:700;color:var(--ws-navy);">'
                f'{esc(g["full_name"])} &mdash; {esc(g["relationship"])}'
                f'</div>'
                f'<div style="font-size:0.84rem;color:var(--ws-text-secondary);margin-top:0.25rem;line-height:1.5;">'
                f'<strong>Email:</strong> {esc(contact_email or "not set")} &bull; '
                f'<strong>Phone:</strong> {esc(contact_phone or "not set")}<br/>'
                f'<strong>Notify When:</strong> {esc(pref_text)}'
                f'</div></div>',
                unsafe_allow_html=True,
            )

    if role == "admin":
        render_section_header("Manage Guardians (Admin)", "Add a contact or update preferences")
        c1, c2 = st.columns(2)
        with c1:
            with st.form("sg_create_guardian"):
                st.markdown("**Add New Guardian**")
                g_name = st.text_input("Full Name")
                g_rel = st.text_input("Relationship (e.g., Daughter, Caregiver)")
                g_email = st.text_input("Email Address")
                g_phone = st.text_input("Phone (optional)")
                n_help = st.checkbox("Alert if person taps 'I NEED HELP'", value=True)
                n_unresp = st.checkbox("Alert if no answer before timeout", value=True)
                n_poss = st.checkbox("Alert right away on possible fall", value=False)
                if st.form_submit_button("Save Guardian", type="primary"):
                    try:
                        res = client.create_guardian(
                            {
                                "full_name": g_name,
                                "relationship": g_rel,
                                "email": g_email or None,
                                "phone": g_phone or None,
                                "preferred_channel": "email",
                                "notify_on_needs_help": n_help,
                                "notify_on_unresponsive": n_unresp,
                                "notify_on_possible_fall": n_poss,
                            }
                        )
                        render_callout("Guardian Saved", f"Added {res['full_name']}. Verify contact details before live use.", tone="green")
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
        with c2:
            if guardians:
                with st.container(border=True):
                    st.markdown("**Update Preferences or Verify**")
                    g_ids = [g["guardian_id"] for g in guardians]
                    sel_gid = st.selectbox(
                        "Choose Guardian",
                        g_ids,
                        key="sg_edit_gid",
                        format_func=lambda gid: next(
                            f"{x['full_name']} ({x['relationship']})" for x in guardians if x["guardian_id"] == gid
                        ),
                    )
                    cur = next(x for x in guardians if x["guardian_id"] == sel_gid)
                    if st.button("Mark Contact Verified", key="sg_verify_btn"):
                        try:
                            client.verify_guardian(sel_gid)
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
                    with st.form("sg_upd_prefs"):
                        u_email = st.text_input("Email", value=cur.get("email") or "")
                        u_help = st.checkbox("Alert on 'I NEED HELP'", value=bool(cur.get("notify_on_needs_help")))
                        u_unresp = st.checkbox("Alert on no answer", value=bool(cur.get("notify_on_unresponsive")))
                        u_poss = st.checkbox("Alert right away on possible fall", value=bool(cur.get("notify_on_possible_fall")))
                        if st.form_submit_button("Save Preferences"):
                            try:
                                client.update_guardian(
                                    sel_gid,
                                    {
                                        "email": u_email or None,
                                        "notify_on_needs_help": u_help,
                                        "notify_on_unresponsive": u_unresp,
                                        "notify_on_possible_fall": u_poss,
                                    },
                                )
                                st.rerun()
                            except Exception as exc:  # noqa: BLE001
                                handle_view_error(exc)
    else:
        render_callout(
            "View-Only Guardian Directory",
            "Adding or editing guardian contacts is restricted to administrator accounts to protect privacy.",
            tone="blue",
        )

    render_section_header("Recent Replies & Delivery History", "Masked addresses only")
    if ack_events:
        ack_rows = [
            {
                "Time (UTC)": e.get("updated_at_utc") or e.get("created_at_utc"),
                "Type": "Practice Test" if e.get("is_replay") else "Real Event",
                "Guardian Reply": str(e.get("guardian_ack_status") or "").replace("_", " ").title(),
                "Chosen Hospital": e.get("preferred_hospital_name") or "None",
            }
            for e in ack_events[:15]
        ]
        st.dataframe(pd.DataFrame(ack_rows), width="stretch")
    elif not notifications:
        render_empty_state("No Replies Yet", "Guardian replies and message delivery attempts will appear here.")

    if notifications:
        with st.expander("Message Delivery History", expanded=False):
            n_rows = [
                {
                    "Time (UTC)": n.get("updated_at_utc"),
                    "Recipient": n.get("recipient_masked"),
                    "Delivery": n.get("status"),
                    "Practice Test?": bool(n.get("is_replay")),
                }
                for n in notifications[:20]
            ]
            st.dataframe(pd.DataFrame(n_rows), width="stretch")
    if assignments:
        with st.expander("Person-to-Guardian Links", expanded=False):
            st.dataframe(pd.DataFrame(assignments), width="stretch")
