"""Shared Two-Factor Authentication (TOTP) setup and management widget."""

from __future__ import annotations

import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import handle_view_error, render_callout, render_section_header


def render_totp_account_section(
    client: WiFiSenseAPIClient,
    *,
    key_prefix: str = "tfa",
    heading: str = "Optional Two-Factor Authentication (2FA)",
    subtitle: str = "Protect your account using a standard authenticator app on your phone.",
) -> None:
    """Render shared TOTP 2FA setup, recovery code generation, and disable controls."""
    render_section_header(heading, subtitle)
    if st.session_state.get("ws_demo_mode"):
        render_callout(
            "2FA Setup Disabled in Demo Mode",
            "Two-factor authentication enrollment and recovery code actions are disabled in public demo mode.",
            tone="amber",
        )
        return
    try:
        tfa = client.totp_status()
    except Exception as exc:  # noqa: BLE001
        tfa = {"is_enabled": False, "pending_setup": False, "unused_recovery_codes": 0}
        handle_view_error(exc)

    with st.container(border=True):
        if tfa.get("is_enabled"):
            render_callout(
                "2FA Enabled",
                f"Two-factor authentication is ACTIVE on your account. "
                f"Unused single-use recovery codes remaining: {tfa.get('unused_recovery_codes', 0)}.",
                tone="green",
            )
            tc1, tc2 = st.columns(2)
            with tc1:
                with st.form(f"{key_prefix}_regen_recovery_form"):
                    otp_r = st.text_input(
                        "Current 6-digit code to regenerate recovery codes",
                        max_chars=8,
                        key=f"{key_prefix}_otp_regen",
                    )
                    if st.form_submit_button("Regenerate Recovery Codes"):
                        try:
                            res = client.totp_regenerate_recovery(otp_r)
                            st.session_state["new_recovery_codes"] = res["recovery_codes"]
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
            with tc2:
                with st.form(f"{key_prefix}_disable_2fa_form"):
                    otp_d = st.text_input(
                        "Current 6-digit code to disable 2FA",
                        max_chars=8,
                        key=f"{key_prefix}_otp_dis",
                    )
                    if st.form_submit_button("Disable 2FA"):
                        try:
                            client.totp_disable(otp_d)
                            st.session_state.pop("totp_setup_data", None)
                            st.session_state.pop("new_recovery_codes", None)
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
        else:
            st.caption(
                "Optional extra sign-in protection compatible with Google Authenticator, "
                "Authy, 1Password, or Microsoft Authenticator. Setup keys are encrypted at rest."
            )
            if st.button("Start 2FA Setup", key=f"{key_prefix}_btn_start_2fa"):
                try:
                    st.session_state["totp_setup_data"] = client.totp_setup()
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)

            setup_data = st.session_state.get("totp_setup_data")
            if setup_data:
                render_callout(
                    "Save Setup Key Now (Shown Once)",
                    "Enter the manual key or URI into your authenticator app, then enter the 6-digit code below to activate.",
                    tone="blue",
                )
                st.code(f"Manual Key: {setup_data['manual_secret']}\nURI: {setup_data['otpauth_uri']}")
                with st.form(f"{key_prefix}_confirm_2fa_form"):
                    otp_init = st.text_input(
                        "6-digit code from authenticator app",
                        max_chars=8,
                        key=f"{key_prefix}_otp_init",
                    )
                    if st.form_submit_button("Verify & Enable 2FA", type="primary"):
                        try:
                            en = client.totp_enable(otp_init)
                            st.session_state.pop("totp_setup_data", None)
                            st.session_state["new_recovery_codes"] = en["recovery_codes"]
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)

        rec_codes = st.session_state.get("new_recovery_codes")
        if rec_codes:
            render_callout(
                "Save Your Single-Use Recovery Codes Now (Shown Once)",
                "Each code works once if you lose your authenticator app. Store them safely offline.",
                tone="amber",
            )
            st.code("\n".join(rec_codes))
            if st.button("I Have Saved My Recovery Codes", key=f"{key_prefix}_saved_rec"):
                st.session_state.pop("new_recovery_codes", None)
                st.rerun()
