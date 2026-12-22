"""Settings, Retention, Users & Audit Logs view for Wi-FiSense."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    handle_view_error,
    render_callout,
    render_kpi_card,
    render_kv_grid,
    render_page_hero,
    render_section_header,
)
from frontend.views.totp_section import render_totp_account_section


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
        eyebrow="Configuration & Maintenance",
        title="System Settings & Security",
        subtitle=(
            "Inspect active runtime parameters, tune verification/location/OSM settings, "
            "run retention purges, create SQLite backups, and manage your 2FA security. "
            "Secrets live exclusively in .env."
        ),
        badges=[
            ("ADMIN ACCESS" if role == "admin" else "READ-ONLY", "purple" if role == "admin" else "neutral"),
            ("LOCAL SQLITE", "blue"),
        ],
    )

    render_section_header("Active Runtime Configuration", "Effective values served by FastAPI")
    _render_config_cards(cfg)

    render_totp_account_section(
        client,
        key_prefix="adv_tfa",
        heading="Account Security (Optional Two-Factor Authentication)",
        subtitle="Protect your account with a standard authenticator app (RFC 6238 TOTP)",
    )

    if role != "admin":
        render_callout(
            "Admin Role Required",
            "Updating runtime thresholds, retention purges, backups, and OSM lookup opt-ins require admin role.",
            tone="blue",
        )
        return

    loc_cfg = cfg.get("location") or {}
    render_section_header("Update Thresholds, Timeouts, Location & Retention", "Changes are persisted and logged to audit trail")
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
            loc_stale = st.number_input(
                "Stale location threshold (s)",
                value=float(loc_cfg.get("stale_seconds", 86400.0)),
                min_value=1.0,
                max_value=2592000.0,
            )
            notify_coords = st.checkbox(
                "Include rounded GPS coordinates in consented REAL guardian emails",
                value=bool(loc_cfg.get("notify_include_coords", False)),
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
            coord_dec = st.number_input(
                "GPS rounding decimals (0–4)",
                value=int(loc_cfg.get("notify_precision_decimals", 2)),
                min_value=0,
                max_value=4,
            )
            osm_en = st.checkbox(
                "Enable external OpenStreetMap Overpass lookup (opt-in)",
                value=bool(loc_cfg.get("osm_lookup_enabled", False)),
            )
            osm_cons = st.checkbox(
                "Documented admin/user consent recorded for OSM lookup",
                value=bool(loc_cfg.get("osm_lookup_consent_recorded", False)),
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
                        "location_stale_seconds": loc_stale,
                        "location_notify_include_coords": notify_coords,
                        "location_notify_precision_decimals": int(coord_dec),
                        "osm_lookup_enabled": osm_en,
                        "osm_lookup_consent_recorded": osm_cons,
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
