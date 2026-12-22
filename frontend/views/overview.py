"""Overview view for the Wi-FiSense clinical dashboard."""

from __future__ import annotations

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
    review_tone,
    source_tone,
)


def render_overview(client: WiFiSenseAPIClient, role: str) -> None:
    """Render the Overview command center using live FastAPI /overview data."""
    try:
        ov = client.overview()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    rx = ov["receiver"]
    model = ov["active_model"]
    stats = ov["alert_stats"]
    rx_connected = bool(rx.get("connected"))
    mode_label = "LIVE SERIAL" if rx_connected else "OFFLINE REPLAY"

    render_page_hero(
        eyebrow="Command Center",
        title="System Overview",
        subtitle=(
            "Real-time monitoring status, hardware readiness, active verification model, "
            "and strict separation of REAL vs REPLAY alerts."
        ),
        badges=[
            (ov["system_status"].upper(), "green" if ov["system_status"] == "running" else "amber"),
            ("CONNECTED" if rx_connected else "HARDWARE PENDING", "green" if rx_connected else "amber"),
            (mode_label, "blue" if not rx_connected else "purple"),
        ],
    )

    render_callout("Research Prototype Notice", ov["disclaimer"], tone="amber")

    # Top row: Core system status KPIs
    render_section_header("Operational Status", "Live telemetry from FastAPI backend")
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            "System Status",
            ov["system_status"].upper(),
            f"Mode: {ov.get('mode', mode_label)}",
            tone="green",
            badge=("API OK", "green"),
        )
    with k2:
        render_kpi_card(
            "Receiver Status",
            "CONNECTED" if rx_connected else "PENDING",
            str(rx.get("board") or "ESP32-S3-DevKitC-1"),
            tone="green" if rx_connected else "amber",
            badge=("UART" if rx_connected else "OFFLINE", "green" if rx_connected else "amber"),
        )
    with k3:
        curr_act = str(ov.get("current_activity") or "no data")
        render_kpi_card(
            "Current Activity",
            curr_act,
            "Latest decision window" if curr_act != "no data" else "Awaiting live or replay stream",
            tone="blue" if curr_act != "no data" else "lavender",
            compact=True,
        )
    with k4:
        render_kpi_card(
            "Active Stage 1 Rule",
            str(ov.get("stage1_rule") or "no data"),
            "Two-stage candidate detector",
            tone="purple",
            compact=True,
        )

    # Model honesty & Stage 1 rule card
    model_status = str(ov.get("model_status") or model.get("status") or "unavailable")
    demo_mode = bool(ov.get("demo_mode"))
    signal_only = bool(ov.get("signal_only_mode") or model_status != "active")
    model_status_note = (
        "Trained weights present and active."
        if model_status == "active"
        else "Signal-only mode active (model weights absent on disk — running signal_only rules)."
    )
    if demo_mode:
        render_callout(
            "Signal-Only Demo Status",
            "Public demo runs strictly in signal_only mode on SIMULATED data. "
            "Model weights and real datasets are omitted.",
            tone="blue",
        )
    render_callout(
        "Active Model Validation Status",
        "",
        tone="purple",
        body_html=(
            f"<strong>Model (<code>{esc(model['version'])}</code> — {esc(model_status.upper())}):</strong> "
            f"{esc(model['honesty_label'])}<br/>"
            f"<strong>Availability:</strong> {esc(model_status_note)}<br/>"
            f"<strong>Stage 1 Rule Note:</strong> <code>{esc(ov['stage1_rule'])}</code> — "
            f"{esc(ov['stage1_rule_note'])}"
        ),
    )

    # Second row: Alert counters strictly separating REAL vs REPLAY
    render_section_header(
        "Alert Summary",
        "REAL counts strictly exclude SIMULATED and PUBLIC DATASET replay alerts",
    )
    a1, a2, a3, a4 = st.columns(4)
    with a1:
        render_kpi_card(
            "REAL Alerts",
            stats["real_alerts"],
            "From live REAL hardware only",
            tone="green",
            badge=("REAL", "green"),
        )
    with a2:
        render_kpi_card(
            "REAL False Alarms",
            stats["real_false_alarms"],
            "Reviewed false_alarm on REAL streams",
            tone="pink",
            badge=("REAL", "pink"),
        )
    with a3:
        render_kpi_card(
            "Replay Alerts",
            stats["replay_alerts"],
            "SIMULATED / PUBLIC DATASET (excluded from REAL)",
            tone="lavender",
            badge=("REPLAY", "purple"),
        )
    with a4:
        render_kpi_card(
            "Unreviewed Alerts",
            stats["unreviewed_alerts"],
            "Pending human verification check",
            tone="blue",
            badge=("ACTION" if stats["unreviewed_alerts"] > 0 else "CLEAR", "amber" if stats["unreviewed_alerts"] > 0 else "green"),
        )

    # Bottom 2-column grid: Hardware Capabilities + Latest Event
    left_col, right_col = st.columns([1.25, 1.0])
    with left_col:
        render_section_header("Hardware Capability Status", "ESP32-S3 CSI diagnostics")
        ports = rx.get("available_ports") or []
        ports_text = ", ".join(str(p) for p in ports) if ports else "none detected"
        hw_items = [
            ("Board", rx.get("board") or "PENDING", None),
            ("Available Ports", ports_text, None),
            (
                "CSI Available",
                "YES" if rx.get("csi_available") else "PENDING",
                "green" if rx.get("csi_available") else "amber",
            ),
            ("Packet Rate Status", rx.get("packet_rate_status") or "PENDING", "blue"),
            ("Subcarrier Status", rx.get("subcarrier_status") or "PENDING", "blue"),
            (
                "Phase Available",
                "YES" if rx.get("phase_available") else "DISABLED",
                "green" if rx.get("phase_available") else "neutral",
            ),
            (
                "AoA Supported",
                "YES" if rx.get("aoa_supported") else "NOT SUPPORTED",
                "green" if rx.get("aoa_supported") else "pink",
            ),
        ]
        render_kv_grid(hw_items, card_wrap=True)

    with right_col:
        render_section_header("Latest Event", "Most recent suspected-fall alert")
        ev = ov.get("latest_event")
        if ev is None:
            render_empty_state(
                "no data",
                "No alerts have been recorded yet. Run a replay from Live or connect verified hardware.",
            )
        else:
            is_rep = bool(ev.get("is_replay")) or str(ev.get("source_type", "")) != "REAL"
            prov_label = f"REPLAY: {ev['source_type']}" if is_rep else "REAL"
            rev_status = str(ev.get("review_status") or "not_reviewed")
            ack_label = "ACKNOWLEDGED" if ev.get("acknowledged") else "UNACKNOWLEDGED"
            ack_tone = "green" if ev.get("acknowledged") else "amber"
            st.markdown(
                f'<div class="ws-card ws-card-soft">'
                f'<div style="display:flex;flex-wrap:wrap;gap:0.4rem;margin-bottom:0.65rem;">'
                f'{pill_html(prov_label, source_tone(ev.get("source_type")))}'
                f'{pill_html(rev_status, review_tone(rev_status))}'
                f'{pill_html(ack_label, ack_tone, dot=False)}'
                f'</div>'
                f'<div style="font-size:1.06rem;font-weight:720;color:var(--ws-navy);margin-bottom:0.55rem;">'
                f'{esc(ev["alert_text"])}'
                f'</div>'
                f'<div style="font-size:0.8rem;color:var(--ws-text-secondary);line-height:1.55;">'
                f'<strong>Timestamp (UTC):</strong> <code>{esc(ev["created_at_utc"])}</code><br/>'
                f'<strong>Alert ID:</strong> <code>{esc(ev.get("alert_id", "no data"))}</code><br/>'
                f'<strong>Review Status:</strong> <code>{esc(rev_status)}</code>'
                f'</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
