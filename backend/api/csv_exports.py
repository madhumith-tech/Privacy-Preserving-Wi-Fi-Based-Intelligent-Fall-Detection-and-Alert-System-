"""In-memory sanitized CSV exports for authorized reviewers."""

from __future__ import annotations

import csv
import io
import sqlite3
from contextlib import closing
from typing import Any

ALLOWED_EXPORTS: dict[str, str] = {
    "alerts": "alerts.csv",
    "events": "events.csv",
    "reviews": "reviews.csv",
    "replay_sessions": "replay_sessions.csv",
}

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize CSV formula injection without altering normal non-formula data."""
    if value is None:
        return ""
    text = str(value)
    if text and (
        text[0] in _FORMULA_PREFIXES
        or text.lstrip(" \t\r\n").startswith(("=", "+", "-", "@"))
    ):
        return "'" + text
    return text


def _rows_to_csv_bytes(columns: list[str], rows: list[sqlite3.Row]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([sanitize_csv_cell(row[col]) for col in columns])
    return buf.getvalue().encode("utf-8")


def build_reviewer_csv(
    conn: sqlite3.Connection,
    export_name: str,
    *,
    demo_mode: bool,
) -> tuple[bytes, int, str]:
    """Build an in-memory sanitized CSV export excluding secrets, contacts, and location data.

    Returns `(csv_bytes, row_count, download_filename)`.
    """
    if export_name not in ALLOWED_EXPORTS:
        raise KeyError(f"Unsupported CSV export: {export_name}")

    conn.row_factory = sqlite3.Row

    if export_name == "alerts":
        columns = [
            "alert_id",
            "session_id",
            "created_at_utc",
            "alert_text",
            "predicted_activity",
            "confidence_score",
            "confidence_category",
            "signal_quality",
            "source_type",
            "is_replay",
            "model_version",
            "stage1_rule",
            "acknowledged",
            "acknowledged_at_utc",
            "acknowledged_by",
            "review_status",
            "external_notification_status",
        ]
        sql = f"SELECT {', '.join(columns)} FROM alerts"
        if demo_mode:
            sql += " WHERE source_type = 'SIMULATED'"
        sql += " ORDER BY created_at_utc DESC"
        rows = conn.execute(sql).fetchall()
        return _rows_to_csv_bytes(columns, rows), len(rows), ALLOWED_EXPORTS[export_name]

    if export_name == "events":
        columns = [
            "event_id",
            "alert_id",
            "session_id",
            "participant_id",
            "source_type",
            "is_replay",
            "ai_verification_status",
            "person_response_status",
            "person_response_deadline_utc",
            "person_responded_at_utc",
            "person_response_note",
            "guardian_ack_status",
            "guardian_response_deadline_utc",
            "guardian_acknowledged_at_utc",
            "guardian_selected_action",
            "person_contacted",
            "person_safety_verified",
            "assistance_still_required",
            "hospital_contact_status",
            "resolution_status",
            "created_at_utc",
            "updated_at_utc",
        ]
        sql = f"SELECT {', '.join(columns)} FROM emergency_events"
        if demo_mode:
            sql += " WHERE source_type = 'SIMULATED'"
        sql += " ORDER BY created_at_utc DESC"
        rows = conn.execute(sql).fetchall()
        return _rows_to_csv_bytes(columns, rows), len(rows), ALLOWED_EXPORTS[export_name]

    if export_name == "reviews":
        columns = [
            "review_id",
            "alert_id",
            "session_id",
            "source_type",
            "is_replay",
            "reviewer",
            "previous_status",
            "new_status",
            "notes",
            "reviewed_at_utc",
        ]
        sql = (
            "SELECT r.id AS review_id, r.alert_id, a.session_id, a.source_type, a.is_replay, "
            "r.reviewer, r.previous_status, r.new_status, r.notes, r.reviewed_at_utc "
            "FROM reviews r INNER JOIN alerts a ON a.alert_id = r.alert_id"
        )
        if demo_mode:
            sql += " WHERE a.source_type = 'SIMULATED'"
        sql += " ORDER BY r.reviewed_at_utc DESC, r.id DESC"
        rows = conn.execute(sql).fetchall()
        return _rows_to_csv_bytes(columns, rows), len(rows), ALLOWED_EXPORTS[export_name]

    # replay_sessions
    columns = [
        "session_id",
        "source_type",
        "source_name",
        "device_id",
        "participant_id",
        "frame_count",
        "validation_passed",
        "is_replay",
        "started_at_utc",
        "ended_at_utc",
    ]
    sql = f"SELECT {', '.join(columns)} FROM sessions"
    if demo_mode:
        sql += " WHERE source_type = 'SIMULATED' AND is_replay = 1"
    else:
        sql += " WHERE is_replay = 1"
    sql += " ORDER BY started_at_utc DESC"
    rows = conn.execute(sql).fetchall()
    return _rows_to_csv_bytes(columns, rows), len(rows), ALLOWED_EXPORTS[export_name]


def generate_reviewer_csv_from_db(
    db_path: str,
    export_name: str,
    *,
    demo_mode: bool,
) -> tuple[bytes, int, str]:
    """Open SQLite read-only and build the requested reviewer CSV export in memory."""
    with closing(sqlite3.connect(db_path)) as conn:
        return build_reviewer_csv(conn, export_name, demo_mode=demo_mode)
