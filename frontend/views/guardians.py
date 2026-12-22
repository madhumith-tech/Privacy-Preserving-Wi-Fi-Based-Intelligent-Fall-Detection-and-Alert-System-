"""Guardian Registry, Participant Associations & Notification Logs view (Stages 6–7)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    esc,
    handle_view_error,
    render_callout,
    render_empty_state,
    render_kpi_card,
    render_kv_grid,
    render_page_hero,
    render_section_header,
)


def render_guardians(client: WiFiSenseAPIClient, role: str, *, show_hero: bool = True) -> None:
    """Manage guardians, participant assignments, non-secret SMTP status, and delivery logs."""
    try:
        g_payload = client.guardians()
        a_payload = client.guardian_assignments()
        n_payload = client.notifications()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    guardians = g_payload.get("guardians", [])
    assignments = a_payload.get("assignments", [])
    notifications = n_payload.get("notifications", [])
    chan = g_payload.get("notification_channel", {})
    smtp_ready = bool(chan.get("enabled") and chan.get("configured"))

    if show_hero:
        render_page_hero(
            eyebrow="Family & Caregiver Network",
            title="Guardians & Notifications",
            subtitle=(
                "Register trusted guardians, link them to monitored participant IDs, verify contact "
                "details, and audit email notification delivery records. Credentials stay strictly in .env."
            ),
            badges=[
                ("SMTP ACTIVE" if smtp_ready else "SMTP NOT CONFIGURED", "green" if smtp_ready else "amber"),
                ("ADMIN WRITE" if role == "admin" else "MASKED READ-ONLY", "purple" if role == "admin" else "neutral"),
            ],
        )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Registered Guardians", len(guardians), "Total records", tone="purple")
    with k2:
        verified_ct = sum(1 for g in guardians if g.get("is_verified") and g.get("is_active"))
        render_kpi_card("Verified Active", verified_ct, "Eligible for email alerts", tone="green")
    with k3:
        render_kpi_card("Associations", len(assignments), "Guardian-to-person links", tone="blue")
    with k4:
        sent_ct = sum(1 for n in notifications if n.get("status") == "sent")
        fail_ct = sum(1 for n in notifications if n.get("status") == "failed")
        render_kpi_card(
            "Emails Sent / Failed",
            f"{sent_ct} / {fail_ct}",
            "Replay alerts strictly excluded",
            tone="pink" if fail_ct > 0 else "lavender",
        )

    render_section_header("Notification Channel Status", "Non-secret diagnostics (credentials never exposed)")
    render_kv_grid(
        [
            ("Email (SMTP)", "ENABLED" if chan.get("enabled") else "DISABLED", "green" if chan.get("enabled") else "amber"),
            ("SMTP Configured", "YES" if chan.get("configured") else "MISSING .env", "green" if chan.get("configured") else "amber"),
            ("Sender (Masked)", chan.get("from_masked", "unset"), None),
            ("TLS / SSL", f"TLS={chan.get('use_tls')} / SSL={chan.get('use_ssl')}", "blue"),
            ("SMS / Telegram / WhatsApp", "NOT IMPLEMENTED", "neutral"),
        ],
        card_wrap=True,
    )
    render_callout(
        "Honest Delivery Guarantee",
        "Wi-FiSense records 'sent' only when the SMTP server accepts the email — this does NOT prove "
        "the guardian read it. SIMULATED and PUBLIC DATASET replay alerts are strictly blocked from "
        "sending real notifications.",
        tone="blue",
    )

    render_section_header("Registered Guardians", "Viewer role sees masked contact details only")
    if not guardians:
        render_empty_state(
            "no data",
            "No guardians registered yet. Admins can add a trusted family member or caregiver below.",
        )
    else:
        rows = [
            {
                "ID": g["guardian_id"],
                "Name": g["full_name"],
                "Relationship": g["relationship"],
                "Email": g.get("email") if role in {"admin", "reviewer"} else g.get("email_masked"),
                "Phone": g.get("phone") if role in {"admin", "reviewer"} else g.get("phone_masked"),
                "Channel": g["preferred_channel"],
                "Verified": bool(g["is_verified"]),
                "Active": bool(g["is_active"]),
                "On Needs Help": bool(g["notify_on_needs_help"]),
                "On Unresponsive": bool(g["notify_on_unresponsive"]),
            }
            for g in guardians
        ]
        st.dataframe(pd.DataFrame(rows), width="stretch")

    if role == "admin":
        render_section_header("Admin Guardian Management", "Create, edit, verify, remove, and assign guardians")
        c1, c2 = st.columns(2)
        with c1:
            with st.form("create_guardian_form"):
                st.markdown("**Register New Guardian**")
                g_name = st.text_input("Full Name")
                g_rel = st.text_input("Relationship (e.g., Daughter, Caregiver)")
                g_email = st.text_input("Email Address")
                g_phone = st.text_input("Phone (optional, manual reference)")
                g_chan = st.selectbox(
                    "Preferred Channel",
                    ["email", "none", "sms_pending", "telegram_pending", "whatsapp_pending"],
                )
                n_help = st.checkbox("Notify on 'I need help'", value=True)
                n_unresp = st.checkbox("Notify on no response (timeout)", value=True)
                n_poss = st.checkbox("Notify immediately on possible fall", value=False)
                g_notes = st.text_input("Notes (optional)")
                if st.form_submit_button("Register Guardian", type="primary"):
                    try:
                        res = client.create_guardian(
                            {
                                "full_name": g_name,
                                "relationship": g_rel,
                                "email": g_email or None,
                                "phone": g_phone or None,
                                "preferred_channel": g_chan,
                                "notify_on_needs_help": n_help,
                                "notify_on_unresponsive": n_unresp,
                                "notify_on_possible_fall": n_poss,
                                "notes": g_notes or None,
                            }
                        )
                        render_callout(
                            "Guardian Registered",
                            f"Added {res['full_name']} ({res['guardian_id']}). Mark verified after confirming contact.",
                            tone="green",
                        )
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)

        with c2:
            if guardians:
                with st.container(border=True):
                    st.markdown("**Verify / Edit / Remove Guardian**")
                    g_ids = [g["guardian_id"] for g in guardians]
                    sel_gid = st.selectbox(
                        "Select Guardian",
                        g_ids,
                        format_func=lambda gid: next(
                            f"{x['full_name']} ({gid})" for x in guardians if x["guardian_id"] == gid
                        ),
                    )
                    cur_g = next(x for x in guardians if x["guardian_id"] == sel_gid)
                    b1, b2, b3 = st.columns(3)
                    with b1:
                        if st.button("Mark Verified", key="btn_verify_g"):
                            try:
                                client.verify_guardian(sel_gid)
                                st.rerun()
                            except Exception as exc:  # noqa: BLE001
                                handle_view_error(exc)
                    with b2:
                        toggle_lbl = "Deactivate" if cur_g["is_active"] else "Reactivate"
                        if st.button(toggle_lbl, key="btn_toggle_g"):
                            try:
                                client.update_guardian(
                                    sel_gid, {"is_active": not bool(cur_g["is_active"])}
                                )
                                st.rerun()
                            except Exception as exc:  # noqa: BLE001
                                handle_view_error(exc)
                    with b3:
                        if st.button("Delete", key="btn_delete_g"):
                            try:
                                client.delete_guardian(sel_gid)
                                st.rerun()
                            except Exception as exc:  # noqa: BLE001
                                handle_view_error(exc)

                    with st.form("edit_guardian_form"):
                        e_email = st.text_input("Update Email (clears verified flag)", value=cur_g.get("email") or "")
                        e_phone = st.text_input("Update Phone", value=cur_g.get("phone") or "")
                        e_rel = st.text_input("Update Relationship", value=cur_g.get("relationship") or "")
                        if st.form_submit_button("Save Guardian Changes"):
                            try:
                                client.update_guardian(
                                    sel_gid,
                                    {
                                        "email": e_email or None,
                                        "phone": e_phone or None,
                                        "relationship": e_rel or None,
                                    },
                                )
                                render_callout("Updated", f"Updated {esc(sel_gid)}.", tone="green")
                                st.rerun()
                            except Exception as exc:  # noqa: BLE001
                                handle_view_error(exc)

                with st.form("assign_guardian_form"):
                    st.markdown("**Associate Guardian With Monitored Person**")
                    a_gid = st.selectbox(
                        "Guardian",
                        g_ids,
                        key="assign_gid",
                        format_func=lambda gid: next(
                            f"{x['full_name']} ({gid})" for x in guardians if x["guardian_id"] == gid
                        ),
                    )
                    a_pid = st.text_input("Participant ID (e.g., P001)", value="P001")
                    a_prio = st.number_input("Contact Priority (1 = highest)", min_value=1, max_value=10, value=1)
                    if st.form_submit_button("Assign Guardian", type="primary"):
                        try:
                            client.assign_guardian(a_gid, a_pid, int(a_prio))
                            render_callout("Assigned", f"Linked {a_gid} to {a_pid}.", tone="green")
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
            else:
                render_empty_state("No Guardians Yet", "Register a guardian on the left to manage verification or assignments.")

    render_section_header("Participant Assignments", "Active guardian priority order per participant")
    if not assignments:
        render_empty_state("no data", "No guardian-to-participant associations recorded yet.")
    else:
        st.dataframe(pd.DataFrame(assignments), width="stretch")
        if role == "admin":
            with st.container(border=True):
                labels = [f"{a['guardian_id']}|{a['participant_id']}" for a in assignments]
                pick = st.selectbox("Remove assignment", labels)
                if st.button("Remove Selected Assignment"):
                    gid, pid = pick.split("|", 1)
                    try:
                        client.remove_guardian_assignment(gid, pid)
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)

    render_section_header("Notification Delivery & Failure Logs", "Masked recipients only; zero credentials logged")
    if not notifications:
        render_empty_state("no data", "No notification logs recorded yet.")
    else:
        st.dataframe(pd.DataFrame(notifications), width="stretch")
