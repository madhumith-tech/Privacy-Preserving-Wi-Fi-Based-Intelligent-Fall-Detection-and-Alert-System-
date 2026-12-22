"""SQLite schema definition for Wi-FiSense (UTC timestamps across all tables)."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin', 'reviewer', 'viewer')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    board_type TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('receiver', 'transmitter', 'simulator', 'playback')),
    serial_port TEXT,
    baud_rate INTEGER,
    channel INTEGER,
    hardware_verified INTEGER NOT NULL DEFAULT 0,
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS environments (
    environment_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS participants (
    participant_id TEXT PRIMARY KEY,
    consent_recorded INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL CHECK(source_type IN ('REAL', 'PUBLIC DATASET', 'SIMULATED')),
    source_name TEXT NOT NULL,
    device_id TEXT NOT NULL,
    participant_id TEXT,
    environment_id TEXT,
    receiver_placement TEXT,
    data_path TEXT,
    frame_count INTEGER NOT NULL DEFAULT 0,
    validation_passed INTEGER NOT NULL DEFAULT 0,
    is_replay INTEGER NOT NULL DEFAULT 0,
    started_at_utc TEXT NOT NULL,
    ended_at_utc TEXT,
    FOREIGN KEY(device_id) REFERENCES devices(device_id),
    FOREIGN KEY(participant_id) REFERENCES participants(participant_id),
    FOREIGN KEY(environment_id) REFERENCES environments(environment_id)
);

CREATE TABLE IF NOT EXISTS labels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    start_time_utc TEXT NOT NULL,
    end_time_utc TEXT NOT NULL,
    activity_label TEXT NOT NULL,
    notes TEXT,
    created_at_utc TEXT NOT NULL,
    FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS model_versions (
    version TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    source_types_json TEXT NOT NULL,
    label_tag TEXT NOT NULL,
    bundle_path TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    previous_model_version TEXT,
    is_active INTEGER NOT NULL DEFAULT 0,
    registered_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    window_id TEXT NOT NULL,
    timestamp_utc TEXT NOT NULL,
    model_version TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK(source_type IN ('REAL', 'PUBLIC DATASET', 'SIMULATED')),
    predicted_activity TEXT NOT NULL,
    confidence_score REAL NOT NULL,
    confidence_category TEXT NOT NULL,
    signal_quality REAL NOT NULL,
    insufficient_quality INTEGER NOT NULL DEFAULT 0,
    final_decision TEXT NOT NULL,
    is_replay INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    candidate_window_id TEXT NOT NULL,
    timestamp_utc TEXT NOT NULL,
    stage1_rule TEXT NOT NULL,
    stage1_status TEXT NOT NULL,
    stage2_status TEXT,
    evidence_json TEXT NOT NULL,
    detection_delay_seconds REAL,
    is_replay INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY,
    session_id TEXT,
    created_at_utc TEXT NOT NULL,
    alert_text TEXT NOT NULL,
    predicted_activity TEXT NOT NULL,
    confidence_score REAL NOT NULL,
    confidence_category TEXT NOT NULL,
    signal_quality REAL NOT NULL,
    verification_evidence_json TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK(source_type IN ('REAL', 'PUBLIC DATASET', 'SIMULATED')),
    is_replay INTEGER NOT NULL DEFAULT 0,
    model_version TEXT NOT NULL,
    stage1_rule TEXT NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    acknowledged_at_utc TEXT,
    acknowledged_by TEXT,
    review_status TEXT NOT NULL CHECK(review_status IN ('not_reviewed', 'confirmed', 'false_alarm', 'uncertain')),
    external_notification_status TEXT NOT NULL,
    FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    previous_status TEXT NOT NULL,
    new_status TEXT NOT NULL CHECK(new_status IN ('not_reviewed', 'confirmed', 'false_alarm', 'uncertain')),
    notes TEXT,
    reviewed_at_utc TEXT NOT NULL,
    FOREIGN KEY(alert_id) REFERENCES alerts(alert_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp_utc TEXT NOT NULL,
    level TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT,
    details_json TEXT NOT NULL
);
"""


def _apply_migrations(conn: sqlite3.Connection) -> list[int]:
    """Run additive, versioned SQLite migrations while preserving all existing tables & rows."""
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at_utc TEXT NOT NULL
        );
        """
    )
    applied = {
        int(row[0])
        for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    newly_applied: list[int] = []
    if 1 not in applied:
        conn.executescript(MIGRATION_V1_SQL)
        from datetime import datetime, timezone

        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at_utc) VALUES (?, ?, ?)",
            (1, "stages5_7_confirmation_guardians_notifications", now_iso),
        )
        newly_applied.append(1)
    if 2 not in applied:
        conn.executescript(MIGRATION_V2_SQL)
        from datetime import datetime, timezone

        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at_utc) VALUES (?, ?, ?)",
            (2, "stages8_9_location_hospitals_totp", now_iso),
        )
        newly_applied.append(2)
    conn.commit()
    return newly_applied


MIGRATION_V2_SQL = """
CREATE TABLE IF NOT EXISTS location_records (
    record_id TEXT PRIMARY KEY,
    participant_id TEXT,
    environment_id TEXT,
    location_type TEXT NOT NULL CHECK(location_type IN ('gps', 'configured_room', 'unknown')),
    latitude REAL,
    longitude REAL,
    accuracy_meters REAL,
    source_label TEXT NOT NULL,
    consent_recorded INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    recorded_by TEXT NOT NULL,
    recorded_at_utc TEXT NOT NULL,
    FOREIGN KEY(participant_id) REFERENCES participants(participant_id) ON DELETE SET NULL,
    FOREIGN KEY(environment_id) REFERENCES environments(environment_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS hospital_directory (
    hospital_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    address TEXT,
    phone TEXT,
    latitude REAL,
    longitude REAL,
    emergency_dept_note TEXT,
    source_label TEXT NOT NULL CHECK(source_label IN ('MANUAL_VERIFIED', 'OPENSTREETMAP_OVERPASS')),
    is_verified INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS location_access_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp_utc TEXT NOT NULL,
    actor TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_2fa (
    username TEXT PRIMARY KEY,
    secret_ciphertext TEXT NOT NULL,
    is_enabled INTEGER NOT NULL DEFAULT 0,
    pending_setup INTEGER NOT NULL DEFAULT 1,
    last_verified_step INTEGER,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until_utc TEXT,
    created_at_utc TEXT NOT NULL,
    enabled_at_utc TEXT,
    updated_at_utc TEXT NOT NULL,
    FOREIGN KEY(username) REFERENCES users(username) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_2fa_recovery_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    code_salt TEXT NOT NULL,
    code_sha256 TEXT NOT NULL,
    used_at_utc TEXT,
    created_at_utc TEXT NOT NULL,
    FOREIGN KEY(username) REFERENCES users(username) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_location_records_participant ON location_records(participant_id);
CREATE INDEX IF NOT EXISTS idx_location_records_time ON location_records(recorded_at_utc);
CREATE INDEX IF NOT EXISTS idx_hospital_directory_active ON hospital_directory(is_active);
CREATE INDEX IF NOT EXISTS idx_recovery_codes_user ON user_2fa_recovery_codes(username);
"""


MIGRATION_V1_SQL = """
CREATE TABLE IF NOT EXISTS guardians (
    guardian_id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    relationship TEXT NOT NULL,
    email TEXT,
    phone TEXT,
    preferred_channel TEXT NOT NULL DEFAULT 'email' CHECK(
        preferred_channel IN ('email', 'sms_pending', 'telegram_pending', 'whatsapp_pending', 'none')
    ),
    notify_on_possible_fall INTEGER NOT NULL DEFAULT 0,
    notify_on_needs_help INTEGER NOT NULL DEFAULT 1,
    notify_on_unresponsive INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    is_verified INTEGER NOT NULL DEFAULT 0,
    verified_at_utc TEXT,
    verification_token_hash TEXT,
    notes TEXT,
    created_by TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS guardian_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guardian_id TEXT NOT NULL,
    participant_id TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 1 CHECK(priority >= 1 AND priority <= 10),
    is_active INTEGER NOT NULL DEFAULT 1,
    assigned_by TEXT NOT NULL,
    assigned_at_utc TEXT NOT NULL,
    UNIQUE(guardian_id, participant_id),
    FOREIGN KEY(guardian_id) REFERENCES guardians(guardian_id) ON DELETE CASCADE,
    FOREIGN KEY(participant_id) REFERENCES participants(participant_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS emergency_events (
    event_id TEXT PRIMARY KEY,
    alert_id TEXT NOT NULL UNIQUE,
    session_id TEXT,
    participant_id TEXT,
    environment_id TEXT,
    source_type TEXT NOT NULL CHECK(source_type IN ('REAL', 'PUBLIC DATASET', 'SIMULATED')),
    is_replay INTEGER NOT NULL DEFAULT 0,
    ai_verification_status TEXT NOT NULL DEFAULT 'VERIFIED_SUSPECTED',
    person_response_status TEXT NOT NULL DEFAULT 'pending' CHECK(
        person_response_status IN ('pending', 'ok', 'needs_help', 'unresponsive', 'cancelled')
    ),
    person_response_deadline_utc TEXT NOT NULL,
    person_responded_at_utc TEXT,
    person_response_note TEXT,
    guardian_ack_status TEXT NOT NULL DEFAULT 'not_notified' CHECK(
        guardian_ack_status IN (
            'not_notified', 'notified', 'acknowledged', 'handled_personally',
            'assistance_requested', 'escalated', 'resolved'
        )
    ),
    guardian_response_deadline_utc TEXT,
    guardian_acknowledged_at_utc TEXT,
    guardian_selected_action TEXT CHECK(
        guardian_selected_action IS NULL OR guardian_selected_action IN (
            'arrange_assistance', 'preferred_hospital', 'handle_personally'
        )
    ),
    person_contacted INTEGER,
    person_safety_verified INTEGER,
    assistance_still_required INTEGER,
    preferred_hospital_name TEXT,
    preferred_hospital_address TEXT,
    preferred_hospital_contact TEXT,
    preferred_hospital_location_note TEXT,
    hospital_contact_status TEXT NOT NULL DEFAULT 'not_initiated' CHECK(
        hospital_contact_status IN ('not_initiated', 'manual_contact_required', 'not_confirmed')
    ),
    location_status TEXT NOT NULL DEFAULT 'unknown',
    resolution_status TEXT NOT NULL DEFAULT 'open' CHECK(
        resolution_status IN ('open', 'resolved_ok', 'resolved_after_check', 'unresolved_emergency')
    ),
    created_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL,
    FOREIGN KEY(alert_id) REFERENCES alerts(alert_id) ON DELETE CASCADE,
    FOREIGN KEY(session_id) REFERENCES sessions(session_id) ON DELETE SET NULL,
    FOREIGN KEY(participant_id) REFERENCES participants(participant_id) ON DELETE SET NULL,
    FOREIGN KEY(environment_id) REFERENCES environments(environment_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS person_response_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL,
    previous_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    actor TEXT NOT NULL,
    channel TEXT NOT NULL,
    notes TEXT,
    responded_at_utc TEXT NOT NULL,
    FOREIGN KEY(event_id) REFERENCES emergency_events(event_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS guardian_responses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL,
    guardian_id TEXT,
    guardian_label TEXT NOT NULL,
    action TEXT NOT NULL CHECK(
        action IN (
            'acknowledged', 'arrange_assistance', 'preferred_hospital',
            'handle_personally', 'escalated', 'resolved'
        )
    ),
    person_contacted INTEGER,
    person_safety_verified INTEGER,
    assistance_still_required INTEGER,
    hospital_name TEXT,
    hospital_address TEXT,
    hospital_contact TEXT,
    hospital_location_note TEXT,
    notes TEXT,
    responded_at_utc TEXT NOT NULL,
    FOREIGN KEY(event_id) REFERENCES emergency_events(event_id) ON DELETE CASCADE,
    FOREIGN KEY(guardian_id) REFERENCES guardians(guardian_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS guardian_response_tokens (
    token_id TEXT PRIMARY KEY,
    token_sha256 TEXT NOT NULL UNIQUE,
    event_id TEXT NOT NULL,
    guardian_id TEXT NOT NULL,
    expires_at_utc TEXT NOT NULL,
    used_at_utc TEXT,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at_utc TEXT NOT NULL,
    FOREIGN KEY(event_id) REFERENCES emergency_events(event_id) ON DELETE CASCADE,
    FOREIGN KEY(guardian_id) REFERENCES guardians(guardian_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notification_logs (
    notification_id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    event_id TEXT NOT NULL,
    alert_id TEXT NOT NULL,
    guardian_id TEXT,
    channel TEXT NOT NULL,
    recipient_masked TEXT NOT NULL,
    trigger_reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK(
        status IN (
            'pending', 'sending', 'sent', 'failed',
            'skipped_replay', 'skipped_unconfigured', 'skipped_unverified', 'acknowledged'
        )
    ),
    attempt_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    provider_response TEXT,
    source_type TEXT NOT NULL,
    is_replay INTEGER NOT NULL DEFAULT 0,
    created_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL,
    FOREIGN KEY(event_id) REFERENCES emergency_events(event_id) ON DELETE CASCADE,
    FOREIGN KEY(alert_id) REFERENCES alerts(alert_id) ON DELETE CASCADE,
    FOREIGN KEY(guardian_id) REFERENCES guardians(guardian_id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_emergency_events_alert_id ON emergency_events(alert_id);
CREATE INDEX IF NOT EXISTS idx_emergency_events_person_status ON emergency_events(person_response_status);
CREATE INDEX IF NOT EXISTS idx_emergency_events_resolution ON emergency_events(resolution_status);
CREATE INDEX IF NOT EXISTS idx_guardian_assignments_participant ON guardian_assignments(participant_id);
CREATE INDEX IF NOT EXISTS idx_notification_logs_event ON notification_logs(event_id);
CREATE INDEX IF NOT EXISTS idx_guardian_responses_event ON guardian_responses(event_id);
CREATE INDEX IF NOT EXISTS idx_person_history_event ON person_response_history(event_id);
"""


def init_database(db_path: str | Path) -> Path:
    """Create parent directories, initialize base 12 tables, and apply additive migrations."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.executescript(SCHEMA_SQL)
            _apply_migrations(conn)
    return path
