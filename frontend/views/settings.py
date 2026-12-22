"""Settings, Retention, Users & Audit Logs view for Wi-FiSense."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    handle_view_error,
    render_callout,
    render_empty_state,
    render_kpi_card,
    render_kv_grid,
    render_page_hero,
    render_section_header,
)


def _render_config_cards(cfg: dict) -> None:
    """Display active system configuration as clean clinical summary cards + expandable JSON."""
    hw = cfg.get("hardware", {})
    alerts = cfg.get("alerts", {})
    ver = cfg.get("verification", {})
    s1 = ver.get("stage1", {})
    s2 = ver.get("stage2", {})
    pre = cfg.get("preprocessing", {})

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            "Retention Days",
            cfg.get("retention_days", "no data"),
            "Auto-purge policy threshold",
            tone="purple",
        )
    with k2:
        render_kpi_card(
            "Duplicate Suppression",
            f"{alerts.get('duplicate_suppression_seconds', 'no data')} s",
            "Alert manager cooldown",
            tone="blue",
        )
    with k3:
        render_kpi_card(
            "Stage 1 Peak Rate",
            s1.get("min_peak_change_rate", "no data"),
            "min_peak_change_rate",
            tone="lavender",
        )
    with k4:
        render_kpi_card(
            "Stage 2 Cooldown",
            f"{s2.get('cooldown_seconds', 'no data')} s",
            "Post-event cooldown window",
            tone="green",
        )

    c1, c2 = st.columns(2)
    with c1:
        render_kv_grid(
            [
                ("Board", hw.get("board", "PENDING"), None),
                ("Channel (2.4 GHz)", hw.get("fixed_channel_24ghz", "PENDING"), "purple"),
                ("Baud Rate", hw.get("baud_rate", "PENDING"), None),
                ("Use Phase", "YES" if hw.get("use_phase") else "DISABLED", "neutral"),
                ("AoA Supported", "YES" if hw.get("aoa_supported") else "NO", "pink"),
            ],
            title="Hardware Configuration",
            card_wrap=True,
        )
    with c2:
        render_kv_grid(
            [
                ("Target Rate", f"{pre.get('target_rate_hz', 'no data')} Hz", "blue"),
                ("Outlier Method", pre.get("outlier_method", "no data"), None),
                ("Filter Method", pre.get("filter_method", "no data"), None),
                ("Window / Stride", f"{pre.get('window_seconds', '?')}s / {pre.get('stride_seconds', '?')}s", None),
                ("Phase Sanitization", pre.get("phase_sanitization_status", "PENDING"), "amber"),
            ],
            title="Preprocessing Snapshot",
            card_wrap=True,
        )

    with st.expander("View Full Effective Configuration (JSON)", expanded=False):
        st.json({k: v for k, v in cfg.items() if k != "users"})


def render_settings(client: WiFiSenseAPIClient, role: str) -> None:
    """Render system settings, retention purge, SQLite backup, users, and audit logs."""
    try:
        cfg = client.settings()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    render_page_hero(
        eyebrow="Administration & Security",
        title="Settings, Retention, Users & Audit Logs",
        subtitle=(
            "Inspect active runtime parameters, tune alert and verification thresholds, "
            "run safe retention purges, create database backups, and review audit history."
        ),
        badges=[
            ("ADMIN ACCESS" if role == "admin" else "READ-ONLY", "purple" if role == "admin" else "neutral"),
            ("LOCAL SQLITE", "blue"),
        ],
    )

    render_section_header("Active Runtime Configuration", "Effective values served by FastAPI")
    _render_config_cards(cfg)

    # --- Optional TOTP Two-Factor Authentication (available to EVERY signed-in user) ---
    render_section_header(
        "Account Security (Optional Two-Factor Authentication)",
        "Protect your account with a standard authenticator app (RFC 6238 TOTP)",
    )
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
                with st.form("regen_recovery_form"):
                    otp_r = st.text_input("Current 6-digit code to regenerate recovery codes", max_chars=8)
                    if st.form_submit_button("Regenerate Recovery Codes"):
                        try:
                            res = client.totp_regenerate_recovery(otp_r)
                            st.session_state["new_recovery_codes"] = res["recovery_codes"]
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
            with tc2:
                with st.form("disable_2fa_form"):
                    otp_d = st.text_input("Current 6-digit code to disable 2FA", max_chars=8)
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
                "Optional: Add an extra layer of sign-in protection using Google Authenticator, "
                "Authy, 1Password, or Microsoft Authenticator. Secrets are encrypted at rest."
            )
            if st.button("Start 2FA Setup", key="btn_start_2fa"):
                try:
                    st.session_state["totp_setup_data"] = client.totp_setup()
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)

            setup_data = st.session_state.get("totp_setup_data")
            if setup_data:
                render_callout(
                    "Save Setup Key Now (Shown Once)",
                    "Enter the manual key or otpauth URI into your authenticator app, then enter the 6-digit code below to activate.",
                    tone="blue",
                )
                st.code(f"Manual Key: {setup_data['manual_secret']}\nURI: {setup_data['otpauth_uri']}")
                with st.form("confirm_2fa_form"):
                    otp_init = st.text_input("6-digit code from authenticator app", max_chars=8)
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
                "Each code works once if you lose access to your authenticator app. Store them securely offline.",
                tone="amber",
            )
            st.code("\n".join(rec_codes))
            if st.button("I Have Saved My Recovery Codes"):
                st.session_state.pop("new_recovery_codes", None)
                st.rerun()

    if role != "admin":
        render_callout(
            "Admin Role Required",
            "Settings changes, retention purges, user management, and audit logs require admin role.",
            tone="blue",
        )
        return

    render_section_header("Update Thresholds, Timeouts & Retention", "Changes are persisted and logged to audit trail")
    with st.form("settings_form"):
        f1, f2 = st.columns(2)
        with f1:
            dup_s = st.number_input(
                "Duplicate suppression (s)",
                value=float(cfg["alerts"]["duplicate_suppression_seconds"]),
                min_value=0.0,
            )
            peak_rate = st.number_input(
                "Stage 1 min_peak_change_rate",
                value=float(cfg["verification"]["stage1"]["min_peak_change_rate"]),
                min_value=1.0,
            )
            person_to = st.number_input(
                "Person confirmation timeout (s)",
                value=float(cfg.get("person_response_timeout_seconds", 60.0)),
                min_value=5.0,
                max_value=3600.0,
            )
        with f2:
            cool_s = st.number_input(
                "Stage 2 cooldown (s)",
                value=float(cfg["verification"]["stage2"]["cooldown_seconds"]),
                min_value=0.0,
            )
            ret_d = st.number_input("Retention days", value=int(cfg["retention_days"]), min_value=1)
            guardian_to = st.number_input(
                "Guardian response timeout (s)",
                value=float(cfg.get("guardian_response_timeout_seconds", 180.0)),
                min_value=10.0,
                max_value=7200.0,
            )
        if st.form_submit_button("Apply Settings", type="primary"):
            try:
                client.update_settings(
                    {
                        "duplicate_suppression_seconds": dup_s,
                        "min_peak_change_rate": peak_rate,
                        "cooldown_seconds": cool_s,
                        "retention_days": int(ret_d),
                        "person_response_timeout_seconds": person_to,
                        "guardian_response_timeout_seconds": guardian_to,
                    }
                )
                render_callout("Settings Updated", "Settings updated, persisted, and logged.", tone="green")
            except Exception as exc:  # noqa: BLE001
                handle_view_error(exc)

    notif_cfg = cfg.get("notification_channel") or {}
    render_section_header("SMTP Email Channel (Read-Only Status)", "Edit .env to configure credentials — never exposed here")
    render_kv_grid(
        [
            ("SMTP Enabled", "YES" if notif_cfg.get("enabled") else "NO", "green" if notif_cfg.get("enabled") else "amber"),
            ("SMTP Configured", "YES" if notif_cfg.get("configured") else "NO", "green" if notif_cfg.get("configured") else "amber"),
            ("From (Masked)", notif_cfg.get("from_masked", "unset"), None),
            ("Port / TLS", f"{notif_cfg.get('port', 587)} / TLS={notif_cfg.get('use_tls')}", "blue"),
        ],
        card_wrap=True,
    )

    try:
        migs = client.migrations().get("migrations", [])
        if migs:
            with st.expander("Applied SQLite Schema Migrations", expanded=False):
                st.dataframe(pd.DataFrame(migs), width="stretch")
    except Exception:  # noqa: BLE001
        pass

    render_section_header("Maintenance Operations", "Retention purge & SQLite online backup")
    m1, m2 = st.columns(2)
    with m1:
        with st.container(border=True):
            st.markdown("**Retention Purge**")
            st.caption("Always run a dry-run first to inspect affected sessions and managed files.")
            b1, b2 = st.columns(2)
            with b1:
                if st.button("Retention Purge Dry-Run"):
                    try:
                        res = client.purge_retention(int(cfg["retention_days"]), dry_run=True)
                        st.json(res)
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
            with b2:
                if st.button("Execute Retention Purge"):
                    try:
                        res = client.purge_retention(int(cfg["retention_days"]), dry_run=False)
                        render_callout("Retention Purge Executed", str(res), tone="amber")
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
    with m2:
        with st.container(border=True):
            st.markdown("**SQLite Database Backup**")
            st.caption("Creates an online backup copy under datasets/backups/.")
            if st.button("Backup SQLite Database", type="primary"):
                try:
                    b = client.backup_database()
                    render_callout(
                        "Backup Created",
                        f"Backup written to {b['backup_path']}.",
                        tone="green",
                    )
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)

    render_section_header("Users (Admin Only)", "Argon2id hashed local RBAC accounts")
    u_left, u_right = st.columns([1.4, 1.0])
    with u_left:
        if cfg.get("users"):
            st.dataframe(pd.DataFrame(cfg["users"]), width="stretch")
        else:
            render_empty_state("no data", "No user records returned.")
    with u_right:
        with st.form("create_user_form"):
            st.markdown("**Create User**")
            new_u = st.text_input("Username")
            new_pw = st.text_input("Password (min 8 chars)", type="password")
            new_r = st.selectbox("Role", ["viewer", "reviewer", "admin"])
            if st.form_submit_button("Create User", type="primary"):
                try:
                    client.create_user(new_u, new_pw, new_r)
                    render_callout(
                        "User Created",
                        f"Created user {new_u} ({new_r}).",
                        tone="green",
                    )
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)

    render_section_header("Audit Logs (Admin Only)", "Recent security & operational events")
    try:
        logs = client.logs()["logs"]
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return
    if not logs:
        render_empty_state("no data", "No audit log entries found.")
    else:
        st.dataframe(pd.DataFrame(logs), width="stretch")
