"""SQLite repository with UTC timestamps, Argon2 auth, audit logs, and backup/export."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from backend.database.schema import init_database

_HASHER = PasswordHasher()


def utc_now_iso() -> str:
    """Return current UTC timestamp in strict ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class DatabaseRepository:
    """Thread-safe per-operation SQLite data access layer for FastAPI."""

    def __init__(self, db_path: str | Path = "datasets/wifisense.db") -> None:
        self.db_path = init_database(db_path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # --- Audit Logs ---
    def add_log(
        self,
        action: str,
        actor: str = "system",
        level: str = "INFO",
        target: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO logs (timestamp_utc, level, actor, action, target, details_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_now_iso(),
                    level,
                    actor,
                    action,
                    target,
                    json.dumps(details or {}),
                ),
            )
            conn.commit()

    def list_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Users (Argon2id hashed passwords, RBAC) ---
    def create_user(
        self, username: str, password: str, role: str = "viewer", actor: str = "system"
    ) -> dict[str, Any]:
        if role not in {"admin", "reviewer", "viewer"}:
            raise ValueError(f"Invalid role: {role!r}")
        if not username or len(username.strip()) < 2:
            raise ValueError("Username must be at least 2 characters.")
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters.")
        pw_hash = _HASHER.hash(password)
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO users (username, password_hash, role, is_active, created_at_utc)
                VALUES (?, ?, ?, 1, ?)
                """,
                (username.strip(), pw_hash, role, now),
            )
            conn.commit()
        self.add_log("user_created", actor=actor, target=username.strip(), details={"role": role})
        return {"username": username.strip(), "role": role, "created_at_utc": now}

    def user_count(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def verify_user(self, username: str, password: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, password_hash, role, is_active FROM users WHERE username = ?",
                (username,),
            ).fetchone()
        if row is None or not bool(row["is_active"]):
            return None
        try:
            _HASHER.verify(row["password_hash"], password)
        except VerifyMismatchError:
            return None
        return {"id": row["id"], "username": row["username"], "role": row["role"]}

    def list_users(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, username, role, is_active, created_at_utc FROM users ORDER BY id"
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Reference Entities ---
    def upsert_device(
        self,
        device_id: str,
        board_type: str,
        role: str,
        serial_port: Optional[str] = None,
        baud_rate: Optional[int] = None,
        channel: Optional[int] = None,
        hardware_verified: bool = False,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO devices (
                    device_id, board_type, role, serial_port, baud_rate, channel,
                    hardware_verified, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    board_type=excluded.board_type,
                    role=excluded.role,
                    serial_port=excluded.serial_port,
                    baud_rate=excluded.baud_rate,
                    channel=excluded.channel,
                    hardware_verified=excluded.hardware_verified
                """,
                (
                    device_id,
                    board_type,
                    role,
                    serial_port,
                    baud_rate,
                    channel,
                    int(hardware_verified),
                    utc_now_iso(),
                ),
            )
            conn.commit()

    def ensure_environment(self, environment_id: str, name: Optional[str] = None) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO environments (environment_id, name, created_at_utc)
                VALUES (?, ?, ?)
                """,
                (environment_id, name or environment_id, utc_now_iso()),
            )
            conn.commit()

    def list_environments(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM environments ORDER BY created_at_utc DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_environment(
        self,
        environment_id: str,
        name: str,
        description: Optional[str] = None,
        actor: str = "admin",
    ) -> dict[str, Any]:
        env_id = environment_id.strip()
        env_name = name.strip()
        if not env_id or not env_name:
            raise ValueError("Both environment_id and room name are required.")
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO environments (environment_id, name, description, created_at_utc)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(environment_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description
                """,
                (env_id, env_name, (description or "").strip() or None, now),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM environments WHERE environment_id = ?", (env_id,)
            ).fetchone()
        self.add_log(
            "environment_saved",
            actor=actor,
            target=env_id,
            details={"name": env_name},
        )
        return dict(row)

    def delete_environment(self, environment_id: str, actor: str = "admin") -> bool:
        with self._connect() as conn:
            linked = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE environment_id = ?",
                (environment_id,),
            ).fetchone()[0]
            if linked > 0:
                raise ValueError(
                    f"Cannot delete room '{environment_id}': {linked} session(s) reference it."
                )
            cur = conn.execute(
                "DELETE FROM environments WHERE environment_id = ?",
                (environment_id,),
            )
            conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            self.add_log("environment_deleted", actor=actor, target=environment_id)
        return deleted

    def ensure_participant(
        self, participant_id: str, consent_recorded: bool = False
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO participants (participant_id, consent_recorded, created_at_utc)
                VALUES (?, ?, ?)
                """,
                (participant_id, int(consent_recorded), utc_now_iso()),
            )
            conn.commit()

    # --- Sessions & Labels ---
    def save_session(
        self,
        session_id: str,
        source_type: str,
        source_name: str,
        device_id: str,
        participant_id: Optional[str],
        environment_id: Optional[str],
        receiver_placement: Optional[str],
        data_path: Optional[str],
        frame_count: int,
        validation_passed: bool,
        is_replay: bool,
        started_at_utc: str,
        ended_at_utc: Optional[str],
    ) -> None:
        if participant_id:
            self.ensure_participant(participant_id)
        if environment_id:
            self.ensure_environment(environment_id)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO sessions (
                    session_id, source_type, source_name, device_id, participant_id,
                    environment_id, receiver_placement, data_path, frame_count,
                    validation_passed, is_replay, started_at_utc, ended_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    source_type,
                    source_name,
                    device_id,
                    participant_id,
                    environment_id,
                    receiver_placement,
                    data_path,
                    frame_count,
                    int(validation_passed),
                    int(is_replay),
                    started_at_utc,
                    ended_at_utc,
                ),
            )
            conn.commit()

    def upsert_live_session(
        self,
        session_id: str,
        source_type: str,
        source_name: str,
        device_id: str,
        participant_id: Optional[str],
        environment_id: Optional[str],
        receiver_placement: Optional[str],
        data_path: Optional[str],
        total_frame_count: int,
        validation_passed: bool,
        is_replay: bool,
        started_at_utc: str,
        ended_at_utc: Optional[str],
    ) -> None:
        """Insert or update a live session row WITHOUT triggering DELETE CASCADE."""
        if participant_id:
            self.ensure_participant(participant_id)
        if environment_id:
            self.ensure_environment(environment_id)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                    session_id, source_type, source_name, device_id, participant_id,
                    environment_id, receiver_placement, data_path, frame_count,
                    validation_passed, is_replay, started_at_utc, ended_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    frame_count = MAX(sessions.frame_count, excluded.frame_count),
                    validation_passed = excluded.validation_passed,
                    ended_at_utc = CASE
                        WHEN sessions.ended_at_utc IS NULL OR excluded.ended_at_utc > sessions.ended_at_utc
                        THEN excluded.ended_at_utc
                        ELSE sessions.ended_at_utc
                    END
                """,
                (
                    session_id,
                    source_type,
                    source_name,
                    device_id,
                    participant_id,
                    environment_id,
                    receiver_placement,
                    data_path,
                    int(total_frame_count),
                    int(validation_passed),
                    int(is_replay),
                    started_at_utc,
                    ended_at_utc,
                ),
            )
            conn.commit()

    def add_label(
        self,
        session_id: str,
        start_time_utc: str,
        end_time_utc: str,
        activity_label: str,
        notes: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO labels (session_id, start_time_utc, end_time_utc, activity_label, notes, created_at_utc)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, start_time_utc, end_time_utc, activity_label, notes, utc_now_iso()),
            )
            conn.commit()

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sessions ORDER BY started_at_utc DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_session(self, session_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            return dict(row) if row else None

    def delete_session(self, session_id: str, actor: str = "operator") -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            conn.commit()
            deleted = cur.rowcount > 0
        if deleted:
            self.add_log("session_deleted", actor=actor, target=session_id)
        return deleted

    # --- Model Versions ---
    def register_model_version(
        self,
        version: str,
        model_name: str,
        source_types: list[str],
        label_tag: str,
        bundle_path: str,
        manifest_sha256: str,
        set_active: bool = False,
    ) -> None:
        with self._connect() as conn:
            if set_active:
                conn.execute("UPDATE model_versions SET is_active = 0")
            conn.execute(
                """
                INSERT INTO model_versions (
                    version, model_name, source_types_json, label_tag,
                    bundle_path, manifest_sha256, is_active, registered_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(version) DO UPDATE SET
                    model_name=excluded.model_name,
                    source_types_json=excluded.source_types_json,
                    label_tag=excluded.label_tag,
                    bundle_path=excluded.bundle_path,
                    manifest_sha256=excluded.manifest_sha256,
                    is_active=CASE WHEN ? THEN 1 ELSE model_versions.is_active END
                """,
                (
                    version,
                    model_name,
                    json.dumps(source_types),
                    label_tag,
                    bundle_path,
                    manifest_sha256,
                    int(set_active),
                    utc_now_iso(),
                    int(set_active),
                ),
            )
            conn.commit()

    def set_active_model(self, version: str, actor: str = "admin") -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT version FROM model_versions WHERE version = ?", (version,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown model version: {version}")
            prev_row = conn.execute(
                "SELECT version FROM model_versions WHERE is_active = 1 LIMIT 1"
            ).fetchone()
            prev_ver = prev_row["version"] if prev_row else None
            conn.execute("UPDATE model_versions SET is_active = 0")
            conn.execute(
                "UPDATE model_versions SET is_active = 1, previous_model_version = ? WHERE version = ?",
                (prev_ver, version),
            )
            conn.commit()
        self.add_log(
            "model_switched",
            actor=actor,
            target=version,
            details={"previous_version": prev_ver},
        )
        return prev_ver

    def get_previous_model_version(self) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT previous_model_version FROM model_versions WHERE is_active = 1 LIMIT 1"
            ).fetchone()
        return row["previous_model_version"] if row else None

    def list_model_versions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM model_versions ORDER BY registered_at_utc DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Predictions & Verifications ---
    def save_prediction(
        self,
        session_id: str,
        window_id: str,
        timestamp_utc: str,
        model_version: str,
        source_type: str,
        predicted_activity: str,
        confidence_score: float,
        confidence_category: str,
        signal_quality: float,
        insufficient_quality: bool,
        final_decision: str,
        is_replay: bool,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO predictions (
                    session_id, window_id, timestamp_utc, model_version, source_type,
                    predicted_activity, confidence_score, confidence_category,
                    signal_quality, insufficient_quality, final_decision, is_replay
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    window_id,
                    timestamp_utc,
                    model_version,
                    source_type,
                    predicted_activity,
                    confidence_score,
                    confidence_category,
                    signal_quality,
                    int(insufficient_quality),
                    final_decision,
                    int(is_replay),
                ),
            )
            conn.commit()

    def save_verification(
        self,
        session_id: str,
        candidate_window_id: str,
        timestamp_utc: str,
        stage1_rule: str,
        stage1_status: str,
        stage2_status: Optional[str],
        evidence: dict[str, Any],
        detection_delay_seconds: Optional[float],
        is_replay: bool,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO verifications (
                    session_id, candidate_window_id, timestamp_utc, stage1_rule,
                    stage1_status, stage2_status, evidence_json, detection_delay_seconds, is_replay
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    candidate_window_id,
                    timestamp_utc,
                    stage1_rule,
                    stage1_status,
                    stage2_status,
                    json.dumps(evidence),
                    detection_delay_seconds,
                    int(is_replay),
                ),
            )
            conn.commit()

    def get_activity_distribution(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT source_type, predicted_activity, COUNT(*) as count
                FROM predictions
                GROUP BY source_type, predicted_activity
                ORDER BY count DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Alerts & Reviews ---
    def save_alert(
        self,
        alert_id: str,
        session_id: Optional[str],
        created_at_utc: str,
        alert_text: str,
        predicted_activity: str,
        confidence_score: float,
        confidence_category: str,
        signal_quality: float,
        verification_evidence: dict[str, Any],
        source_type: str,
        is_replay: bool,
        model_version: str,
        stage1_rule: str,
        external_notification_status: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO alerts (
                    alert_id, session_id, created_at_utc, alert_text, predicted_activity,
                    confidence_score, confidence_category, signal_quality,
                    verification_evidence_json, source_type, is_replay, model_version,
                    stage1_rule, acknowledged, review_status, external_notification_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'not_reviewed', ?)
                """,
                (
                    alert_id,
                    session_id,
                    created_at_utc,
                    alert_text,
                    predicted_activity,
                    confidence_score,
                    confidence_category,
                    signal_quality,
                    json.dumps(verification_evidence),
                    source_type,
                    int(is_replay),
                    model_version,
                    stage1_rule,
                    external_notification_status,
                ),
            )
            conn.commit()

    def list_alerts(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM alerts ORDER BY created_at_utc DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def acknowledge_alert(self, alert_id: str, actor: str = "operator") -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE alerts SET acknowledged = 1, acknowledged_at_utc = ?, acknowledged_by = ?
                WHERE alert_id = ?
                """,
                (now, actor, alert_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"Alert not found: {alert_id}")
            conn.commit()
            row = conn.execute(
                "SELECT * FROM alerts WHERE alert_id = ?", (alert_id,)
            ).fetchone()
        self.add_log("alert_acknowledged", actor=actor, target=alert_id)
        return dict(row)

    def review_alert(
        self,
        alert_id: str,
        new_status: str,
        reviewer: str = "operator",
        notes: Optional[str] = None,
    ) -> dict[str, Any]:
        if new_status not in {"not_reviewed", "confirmed", "false_alarm", "uncertain"}:
            raise ValueError(f"Invalid review_status: {new_status!r}")
        now = utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT review_status FROM alerts WHERE alert_id = ?", (alert_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Alert not found: {alert_id}")
            prev_status = row["review_status"]
            conn.execute(
                "UPDATE alerts SET review_status = ? WHERE alert_id = ?",
                (new_status, alert_id),
            )
            conn.execute(
                """
                INSERT INTO reviews (alert_id, reviewer, previous_status, new_status, notes, reviewed_at_utc)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (alert_id, reviewer, prev_status, new_status, notes, now),
            )
            conn.commit()
            updated = conn.execute(
                "SELECT * FROM alerts WHERE alert_id = ?", (alert_id,)
            ).fetchone()
        self.add_log(
            "alert_reviewed",
            actor=reviewer,
            target=alert_id,
            details={"previous_status": prev_status, "new_status": new_status},
        )
        return dict(updated)

    def count_alert_stats(self) -> dict[str, int]:
        """Return alert and false-alarm counts separating REAL vs REPLAY operation."""
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
            real_total = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE is_replay = 0 AND source_type = 'REAL'"
            ).fetchone()[0]
            real_false_alarms = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE is_replay = 0 AND source_type = 'REAL' AND review_status = 'false_alarm'"
            ).fetchone()[0]
            replay_total = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE is_replay = 1 OR source_type != 'REAL'"
            ).fetchone()[0]
            replay_false_alarms = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE (is_replay = 1 OR source_type != 'REAL') AND review_status = 'false_alarm'"
            ).fetchone()[0]
            unreviewed = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE review_status = 'not_reviewed'"
            ).fetchone()[0]
        return {
            "total_alerts": int(total),
            "real_alerts": int(real_total),
            "real_false_alarms": int(real_false_alarms),
            "replay_alerts": int(replay_total),
            "replay_false_alarms": int(replay_false_alarms),
            "unreviewed_alerts": int(unreviewed),
        }

    def list_reviews(self, alert_id: Optional[str] = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if alert_id:
                rows = conn.execute(
                    "SELECT * FROM reviews WHERE alert_id = ? ORDER BY id DESC", (alert_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM reviews ORDER BY id DESC LIMIT 200").fetchall()
            return [dict(r) for r in rows]

    # --- Retention Purge & Participant Deletion ---
    def purge_expired_sessions(
        self,
        cutoff_utc_iso: str,
        managed_dirs: tuple[Path, ...],
        dry_run: bool = True,
        actor: str = "admin",
    ) -> dict[str, Any]:
        """Dry-run or execute retention purge of sessions older than cutoff_utc_iso."""
        with self._connect() as conn:
            old_sessions = [
                dict(r)
                for r in conn.execute(
                    "SELECT session_id, data_path, started_at_utc FROM sessions WHERE started_at_utc < ?",
                    (cutoff_utc_iso,),
                ).fetchall()
            ]
            sids = [s["session_id"] for s in old_sessions]
            if not sids:
                summary = {
                    "dry_run": dry_run,
                    "cutoff_utc": cutoff_utc_iso,
                    "sessions_affected": 0,
                    "predictions_affected": 0,
                    "verifications_affected": 0,
                    "files_deleted": 0,
                    "session_ids": [],
                }
                self.add_log(
                    "retention_purge_dry_run" if dry_run else "retention_purge_executed",
                    actor=actor,
                    details=summary,
                )
                return summary

            placeholders = ",".join("?" for _ in sids)
            pred_cnt = conn.execute(
                f"SELECT COUNT(*) FROM predictions WHERE session_id IN ({placeholders})", sids
            ).fetchone()[0]
            ver_cnt = conn.execute(
                f"SELECT COUNT(*) FROM verifications WHERE session_id IN ({placeholders})", sids
            ).fetchone()[0]

            files_deleted = 0
            resolved_roots = [d.resolve() for d in managed_dirs]
            if not dry_run:
                for s in old_sessions:
                    dp = s.get("data_path")
                    if dp:
                        p = Path(dp).resolve()
                        if p.exists() and any(root in p.parents for root in resolved_roots):
                            p.unlink()
                            files_deleted += 1
                conn.execute(
                    f"DELETE FROM sessions WHERE session_id IN ({placeholders})", sids
                )
                conn.commit()

        summary = {
            "dry_run": dry_run,
            "cutoff_utc": cutoff_utc_iso,
            "sessions_affected": len(sids),
            "predictions_affected": int(pred_cnt),
            "verifications_affected": int(ver_cnt),
            "files_deleted": files_deleted,
            "session_ids": sids,
        }
        self.add_log(
            "retention_purge_dry_run" if dry_run else "retention_purge_executed",
            actor=actor,
            details=summary,
        )
        return summary

    def delete_participant_data(
        self,
        participant_id: str,
        managed_dirs: tuple[Path, ...],
        actor: str = "admin",
    ) -> dict[str, Any]:
        """Delete a participant's sessions, predictions, verifications, labels, and managed files."""
        resolved_roots = [d.resolve() for d in managed_dirs]
        with self._connect() as conn:
            sessions = [
                dict(r)
                for r in conn.execute(
                    "SELECT session_id, data_path FROM sessions WHERE participant_id = ?",
                    (participant_id,),
                ).fetchall()
            ]
            sids = [s["session_id"] for s in sessions]
            files_deleted = 0
            if sids:
                placeholders = ",".join("?" for _ in sids)
                for s in sessions:
                    dp = s.get("data_path")
                    if dp:
                        p = Path(dp).resolve()
                        if p.exists() and any(root in p.parents for root in resolved_roots):
                            p.unlink()
                            files_deleted += 1
                conn.execute(
                    f"DELETE FROM sessions WHERE session_id IN ({placeholders})", sids
                )
            cur = conn.execute(
                "DELETE FROM participants WHERE participant_id = ?", (participant_id,)
            )
            conn.commit()
            participant_deleted = cur.rowcount > 0

        result = {
            "participant_id": participant_id,
            "participant_deleted": participant_deleted,
            "sessions_deleted": len(sids),
            "files_deleted": files_deleted,
        }
        self.add_log("participant_deleted", actor=actor, target=participant_id, details=result)
        return result

    # --- Backup & Export ---
    def backup_database(self, dest_path: str | Path) -> Path:
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as src, closing(sqlite3.connect(dest)) as dst:
            with dst:
                src.backup(dst)
        self.add_log("database_backup", actor="system", target=str(dest))
        return dest

    def export_snapshot_json(self, out_path: str | Path) -> Path:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            payload = {
                "exported_at_utc": utc_now_iso(),
                "sessions": [dict(r) for r in conn.execute("SELECT * FROM sessions").fetchall()],
                "alerts": [dict(r) for r in conn.execute("SELECT * FROM alerts").fetchall()],
                "reviews": [dict(r) for r in conn.execute("SELECT * FROM reviews").fetchall()],
                "model_versions": [dict(r) for r in conn.execute("SELECT * FROM model_versions").fetchall()],
                "logs": [dict(r) for r in conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 500").fetchall()],
            }
        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return out
