"""Datasets, Labels & Statistics view for Wi-FiSense."""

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
    render_page_hero,
    render_section_header,
)


def render_dataset(client: WiFiSenseAPIClient, role: str) -> None:
    """Render datasets summary, admin upload/labeling/deletion, file preview, and DB sessions."""
    try:
        ds = client.datasets()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    sessions = ds["sessions"]
    files = ds["files"]
    total_frames = sum(int(s.get("frame_count") or 0) for s in sessions)
    blocked_files = sum(1 for f in files if f.get("exceeds_20mb_limit"))

    render_page_hero(
        eyebrow="Data Governance",
        title="Datasets, Labels & Statistics",
        subtitle=(
            "Inspect recorded sessions, upload validated CSV/JSONL captures (<= 20 MB, .pkl forbidden), "
            "label activities, preview bounded rows, or execute right-to-be-deleted participant removal."
        ),
        badges=[
            ("MAX 20 MB UI LIMIT", "purple"),
            ("ADMIN WRITE" if role == "admin" else "READ-ONLY", "green" if role == "admin" else "neutral"),
        ],
    )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("DB Sessions", len(sessions), "Total indexed recordings", tone="purple")
    with k2:
        render_kpi_card("Total Frames", total_frames, "Sum across DB sessions", tone="blue")
    with k3:
        render_kpi_card("Stored Files", len(files), "recordings/ • uploads/ • raw/", tone="lavender")
    with k4:
        render_kpi_card(
            "Files > 20 MB",
            blocked_files,
            "Blocked from UI rendering",
            tone="amber" if blocked_files > 0 else "green",
        )

    render_section_header("Dataset Summary Statistics", "Aggregated by provenance source_type")
    if not sessions:
        render_empty_state(
            "no data",
            "No database sessions recorded yet. Run a replay or upload a validated CSI file.",
        )
    else:
        sess_df = pd.DataFrame(sessions)
        st.dataframe(
            sess_df.groupby("source_type", as_index=False)["frame_count"].agg(
                sessions="count", total_frames="sum"
            ),
            width="stretch",
        )

    if role == "admin":
        render_section_header(
            "Admin Dataset Operations",
            "Validated uploads stored under UUID filenames outside any web root",
        )
        with st.container(border=True):
            st.markdown("**Upload Safe CSV / JSONL Recording**")
            st.caption("Accepted: .csv or .jsonl (<= 20 MB). Pickle files (.pkl/.pickle) are rejected.")
            u1, u2 = st.columns([2, 1])
            with u1:
                up = st.file_uploader(
                    "Choose .csv or .jsonl (<= 20 MB; .pkl forbidden)", type=["csv", "jsonl"]
                )
            with u2:
                src_lbl = st.selectbox("Data Source Label", ["SIMULATED", "PUBLIC DATASET", "REAL"])
                if up is not None and st.button("Upload to Backend", type="primary"):
                    try:
                        res = client.upload_dataset(up.name, up.getvalue(), src_lbl)
                        render_callout(
                            "Upload Validated",
                            "",
                            tone="green",
                            body_html=(
                                f"Uploaded safely as <code>{esc(res['generated_filename'])}</code> "
                                f"({esc(res['size_bytes'])} bytes, "
                                f"<code>{esc(res['source_type'])}</code>)."
                            ),
                        )
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)

        if sessions:
            c1, c2 = st.columns(2)
            with c1:
                with st.container(border=True):
                    st.markdown("**Label Session**")
                    sid = st.selectbox("Session to label", [s["session_id"] for s in sessions])
                    lbl = st.selectbox(
                        "Activity label",
                        [
                            "walking",
                            "sitting",
                            "standing",
                            "lying_down",
                            "other_normal",
                            "fall_like",
                        ],
                    )
                    note = st.text_input("Label note", key="lbl_note")
                    if st.button("Add Label"):
                        try:
                            row = next(s for s in sessions if s["session_id"] == sid)
                            client.label_session(
                                sid,
                                row["started_at_utc"],
                                row["ended_at_utc"] or row["started_at_utc"],
                                lbl,
                                note,
                            )
                            render_callout("Label Recorded", f"Added '{lbl}' to {sid}.", tone="green")
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
            with c2:
                with st.container(border=True):
                    st.markdown("**Delete Participant Data**")
                    st.caption(
                        "Removes participant row, linked sessions, predictions, verifications, labels, and managed files."
                    )
                    pids = sorted({s["participant_id"] for s in sessions if s.get("participant_id")})
                    if pids:
                        del_pid = st.selectbox("Participant ID to delete", pids)
                        if st.button("Delete Participant Data"):
                            try:
                                res = client.delete_participant(del_pid)
                                render_callout(
                                    "Participant Deleted",
                                    f"Deleted participant {del_pid}: {res}",
                                    tone="amber",
                                )
                            except Exception as exc:  # noqa: BLE001
                                handle_view_error(exc)
                    else:
                        render_empty_state(
                            "no data",
                            "No participant IDs are associated with current sessions.",
                        )

    render_section_header(
        "Stored Files",
        "Files > 20 MB are automatically blocked from UI rendering",
    )
    if not files:
        render_empty_state("no data", "No files found in datasets/recordings, uploads, or raw.")
    else:
        st.dataframe(pd.DataFrame(files), width="stretch")
        previewable = [f["path"] for f in files if f["renderable_in_ui"]]
        if previewable:
            with st.container(border=True):
                st.markdown("**Bounded File Preview (max 100 rows)**")
                p1, p2 = st.columns([3, 1])
                with p1:
                    sel = st.selectbox("Preview file (bounded to 100 rows)", previewable)
                with p2:
                    st.write("")
                    st.write("")
                    do_preview = st.button("Preview File")
                if do_preview:
                    try:
                        prev = client.preview_dataset(sel, max_rows=100)
                        st.markdown(
                            f"Source Type: `{esc(prev['source_type'])}` | "
                            f"Rows previewed: `{esc(prev['preview_count'])}`"
                        )
                        st.dataframe(pd.DataFrame(prev["rows"]), width="stretch")
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)

    render_section_header("Database Sessions", "Full SQLite sessions index")
    if not sessions:
        render_empty_state("no data", "No database sessions available.")
    else:
        st.dataframe(pd.DataFrame(sessions), width="stretch")
        with st.container(border=True):
            st.markdown("**Export or Manage Session Recording**")
            s_ids = [s["session_id"] for s in sessions]
            target_sid = st.selectbox("Select session", s_ids, key="manage_sid")
            ec1, ec2 = st.columns(2)
            with ec1:
                if st.button("Prepare Export Download", key="btn_prep_export"):
                    try:
                        blob, fname = client.export_session(target_sid)
                        st.session_state["export_ready"] = (target_sid, fname, blob)
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
                ready = st.session_state.get("export_ready")
                if ready and ready[0] == target_sid:
                    st.download_button(
                        f"Download {ready[1]}",
                        data=ready[2],
                        file_name=ready[1],
                        mime="application/octet-stream",
                        key="dl_session_btn",
                    )
            with ec2:
                if role == "admin":
                    confirm_del = st.checkbox(
                        "I understand deleting this session permanently removes its predictions, verifications, and labels.",
                        key="confirm_del_session",
                    )
                    if st.button("Delete Selected Session", key="btn_del_session", disabled=not confirm_del):
                        try:
                            client.delete_session(target_sid)
                            st.session_state.pop("export_ready", None)
                            render_callout("Session Deleted", f"Removed session {target_sid}.", tone="amber")
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
                else:
                    st.caption("Session deletion requires admin role.")

    # Named Rooms / Indoor Zones (uses existing SQLite environments table)
    render_section_header(
        "Indoor Rooms / Zones",
        "Manually configured room labels (does NOT perform automatic real-time GPS or indoor tracking)",
    )
    try:
        envs = client.environments().get("environments", [])
    except Exception as exc:  # noqa: BLE001
        envs = []
        handle_view_error(exc)

    if not envs:
        render_empty_state(
            "no data",
            "No rooms configured yet. Admins can add names like 'Living Room' or 'Bedroom'.",
        )
    else:
        st.dataframe(pd.DataFrame(envs), width="stretch")

    if role == "admin":
        rc1, rc2 = st.columns(2)
        with rc1:
            with st.form("save_env_form"):
                st.markdown("**Add or Update Room / Zone**")
                eid = st.text_input("Room ID (e.g., room_living)")
                ename = st.text_input("Friendly Room Name (e.g., Living Room)")
                edesc = st.text_input("Notes (optional)")
                if st.form_submit_button("Save Room", type="primary"):
                    try:
                        client.save_environment(eid, ename, edesc)
                        render_callout("Room Saved", f"Saved room '{ename}'.", tone="green")
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
        with rc2:
            if envs:
                with st.container(border=True):
                    st.markdown("**Delete Unused Room**")
                    del_eid = st.selectbox("Room to delete", [e["environment_id"] for e in envs], key="del_env_id")
                    if st.button("Delete Room", key="btn_del_env"):
                        try:
                            client.delete_environment(del_eid)
                            render_callout("Room Deleted", f"Deleted room '{del_eid}'.", tone="amber")
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)
