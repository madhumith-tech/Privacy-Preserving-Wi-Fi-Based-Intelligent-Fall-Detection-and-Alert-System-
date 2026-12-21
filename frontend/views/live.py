"""Live / Replay CSI stream view for the Wi-FiSense clinical dashboard."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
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
    source_tone,
)
from frontend.theme import COLORS, apply_clinical_plotly_layout


def render_live(client: WiFiSenseAPIClient, role: str) -> None:
    """Render the Live / Replay CSI waveform & decision stream view."""
    render_page_hero(
        eyebrow="Signal Monitor",
        title="Live & Replay CSI Stream",
        subtitle=(
            "Inspect raw vs preprocessed Wi-Fi subcarrier amplitudes, trigger offline replays "
            "through the FastAPI pipeline, and review per-window verification decisions."
        ),
        badges=[
            ("AMPLITUDE ONLY", "purple"),
            ("PHASE PENDING", "amber"),
        ],
    )

    if role in {"admin", "reviewer"}:
        with st.expander("Run Offline Replay Through FastAPI Pipeline", expanded=True):
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Simulated Fall-Like Stream**")
                seed = st.number_input("Simulated stream seed", value=101, step=1)
                dur = st.number_input(
                    "Duration (seconds)", value=45.0, min_value=10.0, max_value=180.0
                )
                if st.button("Run SIMULATED Fall-Like Replay", type="primary"):
                    try:
                        with st.spinner("Running FastAPI replay pipeline..."):
                            snap = client.trigger_simulated_replay(
                                seed=int(seed), duration_seconds=float(dur)
                            )
                        render_callout(
                            "Replay Completed",
                            f"Session {snap['session_id']} completed ({len(snap['decisions'])} windows, "
                            f"{len(snap['alerts_raised'])} alert(s) raised).",
                            tone="green",
                        )
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
            with c2:
                st.markdown("**Saved File Playback (<= 20 MB)**")
                try:
                    ds = client.datasets()
                    eligible = [f["path"] for f in ds["files"] if not f["exceeds_20mb_limit"]]
                except Exception as exc:  # noqa: BLE001
                    eligible = []
                    handle_view_error(exc)
                if eligible:
                    chosen = st.selectbox("Saved file replay (<= 20 MB)", eligible)
                    src_opt = st.selectbox("Source label", ["PUBLIC DATASET", "SIMULATED", "REAL"])
                    if st.button("Replay Selected File"):
                        try:
                            with st.spinner("Replaying file through FastAPI pipeline..."):
                                snap = client.trigger_file_replay(chosen, source_type=src_opt)
                            render_callout(
                                "File Replay Completed",
                                f"Replayed session {snap['session_id']}.",
                                tone="green",
                            )
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
                else:
                    render_empty_state(
                        "no data",
                        "No eligible <= 20 MB replay files found in datasets/.",
                    )
    else:
        render_callout(
            "Read-Only Role",
            "Viewer role is read-only; ask a reviewer or admin to trigger a replay.",
            tone="blue",
        )

    try:
        live = client.live_latest()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    snap = live.get("snapshot")
    if snap is None:
        render_empty_state(
            "no data",
            "Run a replay above or connect live ESP32-S3 hardware to inspect CSI signals.",
        )
        return

    is_replay = bool(snap.get("is_replay"))
    src_type = str(snap.get("source_type") or "UNKNOWN")
    badge_text = f"REPLAY ({src_type})" if is_replay else "REAL"
    badge_tone = source_tone(src_type)

    render_section_header(
        f"Active Trace: {snap['session_id']}",
        "Bounded <= 600-point Subcarrier #0 preview from FastAPI",
    )
    st.markdown(
        f'<div style="display:flex;flex-wrap:wrap;gap:0.45rem;align-items:center;margin-bottom:0.75rem;">'
        f'{pill_html(badge_text, badge_tone)}'
        f'{pill_html("Model: " + str(snap["model_version"]), "purple", dot=False)}'
        f'{pill_html("Stage 1: " + str(snap["active_stage1_rule"]), "blue", dot=False)}'
        f'</div>',
        unsafe_allow_html=True,
    )
    render_callout(
        "Model & Rule Context",
        "",
        tone="purple",
        body_html=(
            f"<strong>{esc(snap['model_label'])}</strong> | "
            f"Stage 1 Rule: <code>{esc(snap['active_stage1_rule'])}</code> "
            f"({esc(snap['stage1_rule_note'])})"
        ),
    )

    with st.container(border=True):
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=snap["timestamps_s"],
                y=snap["raw_sub0"],
                name="Raw Subcarrier #0",
                line={"color": COLORS["lavender"], "width": 1.6},
                opacity=0.82,
            )
        )
        fig.add_trace(
            go.Scatter(
                x=snap["timestamps_s"],
                y=snap["proc_sub0"],
                name="Processed Subcarrier #0",
                line={"color": COLORS["deep_purple"], "width": 2.2},
            )
        )
        apply_clinical_plotly_layout(
            fig,
            title=f"[{src_type}] Raw vs Processed CSI Amplitude",
            xaxis_title="Elapsed Time (s)",
            yaxis_title="Amplitude / Normalized",
            height=400,
        )
        st.plotly_chart(fig, width="stretch")

    decs = snap.get("decisions") or []
    if decs:
        latest = decs[-1]
        render_section_header("Latest Window Decision", "Two-stage verifier summary")
        m1, m2, m3, m4 = st.columns(4)
        with m1:
            render_kpi_card(
                "Latest Activity",
                latest["predicted_activity"],
                "Predicted label",
                tone="purple",
                compact=True,
            )
        with m2:
            render_kpi_card(
                "Confidence Category",
                latest["confidence_category"],
                "Calibrated model bucket",
                tone="blue",
                compact=True,
            )
        with m3:
            render_kpi_card(
                "Signal Quality",
                latest["signal_quality"],
                "Window quality score",
                tone="green",
                compact=True,
            )
        with m4:
            v_status = str(latest["verification_status"])
            v_tone = "pink" if "VERIFIED" in v_status.upper() else "lavender"
            render_kpi_card(
                "Verification Status",
                v_status,
                "Stage 2 outcome",
                tone=v_tone,
                compact=True,
            )

        render_callout("Confidence Note", snap["confidence_disclaimer"], tone="blue")
        render_section_header("Recent Decisions", "Last 20 sliding windows")
        st.dataframe(pd.DataFrame(decs).tail(20), width="stretch")
    else:
        render_empty_state("no data", "No window decisions available for this session.")
