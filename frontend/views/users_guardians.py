"""Advanced View Section 7: Users, RBAC, Guardians & Stage 8 Locations/Hospitals."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    handle_view_error,
    render_callout,
    render_empty_state,
    render_page_hero,
    render_section_header,
)
from frontend.views.guardians import render_guardians
from frontend.views.locations_hospitals import render_locations_hospitals


def _render_users_tab(client: WiFiSenseAPIClient, role: str) -> None:
    """Render local RBAC user accounts, user creation, and admin 2FA reset (with re-auth)."""
    if role != "admin":
        render_callout(
            "Admin Access Required",
            "User account listing, creation, and administrative 2FA resets are restricted to administrators "
            "to protect account privacy.",
            tone="blue",
        )
        return

    try:
        cfg = client.settings()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    users = cfg.get("users") or []
    render_section_header("Local RBAC Accounts", "Argon2id password hashes; passwords are never stored or returned in plaintext")
    u_left, u_right = st.columns([1.4, 1.0])
    with u_left:
        if users:
            st.dataframe(pd.DataFrame(users), width="stretch")
        else:
            render_empty_state("no data", "No user records returned.")
    with u_right:
        with st.form("ug_create_user_form"):
            st.markdown("**Create User**")
            new_u = st.text_input("Username", key="ug_new_u")
            new_pw = st.text_input("Password (min 8 chars)", type="password", key="ug_new_pw")
            new_r = st.selectbox("Role", ["viewer", "reviewer", "admin"], key="ug_new_r")
            if st.form_submit_button("Create User", type="primary"):
                try:
                    client.create_user(new_u, new_pw, new_r)
                    render_callout("User Created", f"Created user '{new_u}' ({new_r}).", tone="green")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)

    if users:
        render_section_header(
            "Admin 2FA Reset (Requires Recent Re-Authentication)",
            "Verify your administrator password or a fresh 6-digit TOTP code before disabling another user's 2FA",
        )
        with st.form("ug_admin_reset_2fa_form"):
            target_u = st.selectbox(
                "Target Username",
                [u["username"] for u in users],
                key="ug_reset_target",
            )
            r1, r2 = st.columns(2)
            with r1:
                adm_pw = st.text_input(
                    "Your Admin Password (or leave blank to use TOTP)",
                    type="password",
                    key="ug_reset_pw",
                )
            with r2:
                adm_otp = st.text_input(
                    "Or Fresh Admin 6-digit TOTP Code",
                    max_chars=8,
                    key="ug_reset_otp",
                )
            if st.form_submit_button("Reset User 2FA"):
                try:
                    res = client.admin_reset_user_2fa(
                        target_u,
                        admin_password=adm_pw or None,
                        admin_otp_code=adm_otp or None,
                    )
                    render_callout(
                        "2FA Reset Completed",
                        f"Target '{res['username']}': disabled={res['disabled']} (verified via {res.get('reauth_method')}).",
                        tone="amber",
                    )
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)


def render_users_and_guardians(client: WiFiSenseAPIClient, role: str) -> None:
    """Render combined Users, Guardians & Consented Location/Hospital Directory tabs."""
    render_page_hero(
        eyebrow="Access & Response Network",
        title="Users & Guardians",
        subtitle=(
            "Manage local RBAC accounts (admin, reviewer, viewer), trusted guardians, "
            "and consented location & verified hospital directory settings."
        ),
        badges=[
            ("ARGON2ID + RBAC", "blue"),
            ("ADMIN WRITE" if role == "admin" else "MASKED / READ-ONLY", "green" if role == "admin" else "neutral"),
        ],
    )

    tab_g, tab_u, tab_loc = st.tabs(
        [
            "Guardians & Notifications",
            "User Accounts & Access",
            "Location & Hospital Directory",
        ]
    )
    with tab_g:
        render_guardians(client, role, show_hero=False)
    with tab_u:
        _render_users_tab(client, role)
    with tab_loc:
        render_locations_hospitals(client, role, show_hero=False)
