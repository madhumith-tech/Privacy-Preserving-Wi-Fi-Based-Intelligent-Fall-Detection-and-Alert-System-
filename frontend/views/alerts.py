"""Alerts & Human Review queue view for Wi-FiSense."""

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

REVIEW_OPTIONS = ["not_reviewed", "confirmed", "false_alarm", "uncertain"]


def render_alerts(client: WiFiSenseAPIClient, role: str) -> None:
    """Render the Alerts & Human Review workflow."""
    try:
        payload = client.alerts()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    stats = payload["stats"]
    alerts = payload["alerts"]
    can_review = role in {"admin", "reviewer"}

    render_page_hero(
        eyebrow="Human Verification Queue",
        title="Alerts & Human Review",
        subtitle=(
            "Review suspected-fall detections with explicit provenance badges. "
            "Every alert requires human check and never infers injury or medical condition."
        ),
        badges=[
            (f"Stage 1: {payload['stage1_rule']}", "purple"),
            ("CAN REVIEW" if can_review else "READ-ONLY", "green" if can_review else "neutral"),
        ],
    )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card(
            "REAL False Alarms",
            stats["real_false_alarms"],
            "Strictly excludes replay alerts",
            tone="pink",
            badge=("REAL", "pink"),
        )
    with k2:
        render_kpi_card(
            "REAL Alerts",
            stats["real_alerts"],
            "Live hardware detections",
            tone="green",
            badge=("REAL", "green"),
        )
    with k3:
        render_kpi_card(
            "Replay Alerts",
            stats["replay_alerts"],
            "SIMULATED / PUBLIC DATASET",
            tone="lavender",
            badge=("REPLAY", "purple"),
        )
    with k4:
        render_kpi_card(
            "Unreviewed Alerts",
            stats["unreviewed_alerts"],
            "Awaiting operator check",
            tone="blue",
            badge=("QUEUE", "amber" if stats["unreviewed_alerts"] > 0 else "green"),
        )

    render_callout(
        "Active Stage 1 Rule Note",
        "",
        tone="purple",
        body_html=(
            f"<strong>Active Stage 1 Rule:</strong> <code>{esc(payload['stage1_rule'])}</code> — "
            f"{esc(payload['stage1_rule_note'])}<br/>"
            f"<strong>REAL False Alarms:</strong> <code>{esc(stats['real_false_alarms'])}</code> "
            f"(strictly excludes replay alerts) | "
            f"<strong>Replay Alerts:</strong> <code>{esc(stats['replay_alerts'])}</code>"
        ),
    )

    if can_review:
        render_section_header(
            "Reviewer CSV Downloads",
            "Sanitized in-memory exports (excludes secrets, guardian contacts, and location data)",
        )
        dcols = st.columns(4)
        for col, (exp_name, filename) in zip(
            dcols,
            [
                ("alerts", "alerts.csv"),
                ("events", "events.csv"),
                ("reviews", "reviews.csv"),
                ("replay_sessions", "replay_sessions.csv"),
            ],
        ):
            with col:
                st.download_button(
                    label=f"Download {filename}",
                    data=lambda name=exp_name: client.download_export_csv(name),
                    file_name=filename,
                    mime="text/csv",
                    key=f"dl_csv_{exp_name}",
                    on_click="ignore",
                )

    render_section_header("Alert Queue", f"{len(alerts)} alert(s) returned by backend")
    if not alerts:
        render_empty_state(
            "no data",
            "No alerts have been raised yet. Unreviewed alerts will appear here for human verification.",
        )
        return

    for al in alerts:
        is_rep = bool(al.get("is_replay")) or al["source_type"] != "REAL"
        badge = f"[REPLAY: {al['source_type']}]" if is_rep else "[REAL]"
        rev_status = str(al.get("review_status") or "not_reviewed")
        acked = bool(al.get("acknowledged"))
        header = (
            f"{badge} {al['alert_text']} | {al['created_at_utc']} | "
            f"Review: {rev_status} | Ack: {acked}"
        )

        with st.expander(header, expanded=(rev_status == "not_reviewed")):
            st.markdown(
                f'<div style="display:flex;flex-wrap:wrap;gap:0.4rem;margin-bottom:0.65rem;">'
                f'{pill_html("REPLAY: " + str(al["source_type"]) if is_rep else "REAL", source_tone(al["source_type"]))}'
                f'{pill_html(rev_status, review_tone(rev_status))}'
                f'{pill_html("ACKNOWLEDGED" if acked else "UNACKNOWLEDGED", "green" if acked else "amber", dot=False)}'
                f'</div>',
                unsafe_allow_html=True,
            )

            render_kv_grid(
                [
                    ("Alert ID", al["alert_id"], None),
                    ("Model Version", al["model_version"], "purple"),
                    ("Stage 1 Rule", al["stage1_rule"], "blue"),
                    ("Confidence", f"{al['confidence_score']} ({al['confidence_category']})", None),
                    ("Signal Quality", al["signal_quality"], None),
                    ("External Notification", al["external_notification_status"], "neutral"),
                ]
            )
            st.caption("Model label: Pipeline verification model, not validated for fall detection.")

            if can_review:
                st.divider()
                c1, c2 = st.columns([1, 2.2])
                with c1:
                    st.markdown("**Acknowledgement**")
                    if not acked:
                        if st.button("Acknowledge", key=f"ack_{al['alert_id']}", type="primary"):
                            try:
                                client.acknowledge_alert(al["alert_id"])
                                st.rerun()
                            except Exception as exc:  # noqa: BLE001
                                handle_view_error(exc)
                    else:
                        st.markdown(
                            pill_html("Already Acknowledged", "green"),
                            unsafe_allow_html=True,
                        )
                with c2:
                    st.markdown("**Human Review Decision**")
                    idx = REVIEW_OPTIONS.index(rev_status) if rev_status in REVIEW_OPTIONS else 0
                    status = st.selectbox(
                        "Review Status",
                        REVIEW_OPTIONS,
                        index=idx,
                        key=f"rev_{al['alert_id']}",
                    )
                    notes = st.text_input("Notes", key=f"note_{al['alert_id']}")
                    if st.button("Save Review", key=f"save_{al['alert_id']}"):
                        try:
                            client.review_alert(al["alert_id"], status, notes=notes)
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
            else:
                render_callout(
                    "Read-Only Access",
                    "Viewer role is read-only; review actions are disabled.",
                    tone="blue",
                )

            st.divider()
            st.markdown("**Review History & Notes**")
            try:
                rev_payload = client.alert_reviews(al["alert_id"])
                reviews = rev_payload.get("reviews", [])
            except Exception as exc:  # noqa: BLE001
                reviews = []
                handle_view_error(exc)
            if not reviews:
                st.caption("No human review notes recorded yet for this alert.")
            else:
                for rv in reviews:
                    note_txt = rv.get("notes") or "(no notes)"
                    st.markdown(
                        f"- `{esc(rv['reviewed_at_utc'])}` — "
                        f"**{esc(rv['previous_status'])} → {esc(rv['new_status'])}** "
                        f"by `{esc(rv['reviewer'])}`: {esc(note_txt)}"
                    )
