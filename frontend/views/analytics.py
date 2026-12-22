"""Analytics & Evaluation view for Wi-FiSense."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    handle_view_error,
    render_callout,
    render_empty_state,
    render_page_hero,
    render_section_header,
)
from frontend.theme import COLORS, apply_clinical_plotly_layout


def render_analytics(client: WiFiSenseAPIClient, role: str) -> None:
    """Render evaluation benchmarks and recorded prediction distributions from FastAPI."""
    try:
        data = client.analytics()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    render_page_hero(
        eyebrow="Evaluation & Benchmarks",
        title="Analytics & Evaluation",
        subtitle=(
            "Offline pipeline verification metrics on PUBLIC DATASET and SIMULATED streams. "
            "Not evidence of real-world fall detection accuracy."
        ),
        badges=[
            ("REAL FA REDUCTION: PENDING", "amber"),
            ("OFFLINE BENCHMARKS", "blue"),
        ],
    )

    for banner in data.get("banners", []):
        render_callout("Validation Scope Notice", str(banner), tone="amber")

    # Phase 4 Baseline Comparison
    render_section_header(
        "Phase 4 Baseline Comparison",
        "PUBLIC DATASET — Zenodo 7791532 (pipeline verification)",
    )
    p4 = data.get("phase4_evaluation")
    if p4 is None:
        render_empty_state("no data", "Phase 4 baseline evaluation report is not available.")
    else:
        rows = []
        for mname, rep in p4["models"].items():
            rows.append(
                {
                    "Model": mname,
                    "Source Type": ", ".join(rep["source_types"]),
                    "Macro F1": rep["macro_f1_raw_top_class"],
                    "Balanced Acc": rep["balanced_accuracy_raw_top_class"],
                    "Rejection Rate": rep["rejection_rate"],
                    "Accepted Acc": rep["accepted_accuracy"],
                    "Latency Mean (ms)": rep["latency_mean_ms"],
                    "Fall Status": rep["fall_detection_status"],
                }
            )
        p4_df = pd.DataFrame(rows)
        st.dataframe(p4_df, width="stretch")

        if not p4_df.empty:
            with st.container(border=True):
                fig = go.Figure()
                fig.add_trace(
                    go.Bar(
                        name="Macro F1",
                        x=p4_df["Model"],
                        y=p4_df["Macro F1"],
                        marker_color=COLORS["deep_purple"],
                    )
                )
                fig.add_trace(
                    go.Bar(
                        name="Balanced Acc",
                        x=p4_df["Model"],
                        y=p4_df["Balanced Acc"],
                        marker_color=COLORS["lavender"],
                    )
                )
                fig.add_trace(
                    go.Bar(
                        name="Accepted Acc",
                        x=p4_df["Model"],
                        y=p4_df["Accepted Acc"],
                        marker_color=COLORS["success"],
                    )
                )
                fig.update_layout(barmode="group", yaxis_range=[0, 1.05])
                apply_clinical_plotly_layout(
                    fig,
                    title="Baseline Metrics (Pipeline Verification — Not Fall Accuracy)",
                    xaxis_title="Model",
                    yaxis_title="Score (0–1)",
                    height=330,
                )
                st.plotly_chart(fig, width="stretch")

    # Phase 5 Verification Ablation
    render_section_header(
        "Phase 5 Verification Ablation",
        "SIMULATED & PUBLIC DATASET Replay",
    )
    p5 = data.get("phase5_ablation")
    if p5 is None:
        render_empty_state("no data", "Phase 5 ablation report is not available.")
    else:
        render_callout("Ablation Scope", str(p5["pending_statement"]), tone="blue")
        combined = p5.get("simulated_results", []) + p5.get("public_dataset_replay_results", [])
        if combined:
            p5_df = pd.DataFrame(combined)
            st.dataframe(p5_df, width="stretch")
            if {"config_name", "source_type", "false_alarms_per_hour"}.issubset(p5_df.columns):
                with st.container(border=True):
                    fig_ab = go.Figure()
                    for stype, color in (
                        ("SIMULATED", COLORS["lavender"]),
                        ("PUBLIC DATASET", COLORS["deep_purple"]),
                    ):
                        sub = p5_df[p5_df["source_type"] == stype]
                        if not sub.empty:
                            fig_ab.add_trace(
                                go.Bar(
                                    name=stype,
                                    x=sub["config_name"],
                                    y=sub["false_alarms_per_hour"],
                                    marker_color=color,
                                )
                            )
                    fig_ab.update_layout(barmode="group")
                    apply_clinical_plotly_layout(
                        fig_ab,
                        title="False Alarms per Hour (Replay / Simulated Only — Real FA PENDING)",
                        xaxis_title="Verification Stage",
                        yaxis_title="False Alarms / Hour",
                        height=310,
                    )
                    st.plotly_chart(fig_ab, width="stretch")
        else:
            render_empty_state("no data", "No ablation rows found in report.")

    # Recorded Predictions Distribution
    render_section_header(
        "Recorded Predictions Distribution",
        "Counts aggregated from SQLite predictions table",
    )
    dist = data.get("activity_distribution", [])
    if not dist:
        render_empty_state(
            "no data",
            "No predictions have been recorded yet. Run a replay to populate activity distributions.",
        )
    else:
        dist_df = pd.DataFrame(dist)
        c1, c2 = st.columns([1.2, 1.0])
        with c1:
            st.dataframe(dist_df, width="stretch")
        with c2:
            if {"predicted_activity", "count", "source_type"}.issubset(dist_df.columns):
                with st.container(border=True):
                    fig_d = go.Figure()
                    palette = [COLORS["primary"], COLORS["info"], COLORS["success"], COLORS["warning"]]
                    for i, stype in enumerate(sorted(dist_df["source_type"].astype(str).unique())):
                        sub = dist_df[dist_df["source_type"] == stype]
                        fig_d.add_trace(
                            go.Bar(
                                name=stype,
                                x=sub["predicted_activity"],
                                y=sub["count"],
                                marker_color=palette[i % len(palette)],
                            )
                        )
                    fig_d.update_layout(barmode="stack")
                    apply_clinical_plotly_layout(
                        fig_d,
                        title="Predicted Activity Counts by Source Type",
                        xaxis_title="Predicted Activity",
                        yaxis_title="Window Count",
                        height=300,
                    )
                    st.plotly_chart(fig_d, width="stretch")
