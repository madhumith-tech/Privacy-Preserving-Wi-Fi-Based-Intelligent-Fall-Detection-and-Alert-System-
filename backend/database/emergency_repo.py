"""SQLite data-access layer for Stages 5–7: confirmation, guardians, responses, and notification logs."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from backend.alerts.notifier import mask_email, mask_phone
from backend.database.schema import init_database


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(dt: Optional[datetime] = None) -> str:
    return (dt or _utc_now()).astimezone(timezone.utc).isoformat()


def _sha256_text(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _sanitize_guardian_row(row: dict[str, Any], *, redact_pii: bool = False) -> dict[str, Any]:
    out = dict(row)
    out.pop("verification_token_hash", None)
    out["email_masked"] = mask_email(out.get("email"))
    out["phone_masked"] = mask_phone(out.get("phone"))
    if redact_pii:
        out["email"] = out["email_masked"]
        out["phone"] = out["phone_masked"]
        out["notes"] = None
    return out


class EmergencyRepository:
    """Thread-safe per-operation SQLite layer for Stages 5–7 tables."""

    def __init__(self, db_path: str | Path) -> None:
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

    def _log(
        self,
        conn: sqlite3.Connection,
        action: str,
        actor: str,
        target: Optional[str] = None,
        level: str = "INFO",
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        import json

        conn.execute(
            """
            INSERT INTO logs (timestamp_utc, level, actor, action, target, details_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (_utc_iso(), level, actor, action, target, json.dumps(details or {})),
        )

    def applied_migrations(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT version, name, applied_at_utc FROM schema_migrations ORDER BY version"
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Guardians & Participant Associations ---
    def create_guardian(
        self,
        *,
        full_name: str,
        relationship: str,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        preferred_channel: str = "email",
        notify_on_possible_fall: bool = False,
        notify_on_needs_help: bool = True,
        notify_on_unresponsive: bool = True,
        notes: Optional[str] = None,
        actor: str = "admin",
    ) -> dict[str, Any]:
        name = full_name.strip()
        rel = relationship.strip()
        if not name or not rel:
            raise ValueError("Guardian full_name and relationship are required.")
        clean_email = (email or "").strip() or None
        if clean_email and "@" not in clean_email:
            raise ValueError("Invalid guardian email address.")
        clean_phone = (phone or "").strip() or None
        if preferred_channel not in {
            "email",
            "sms_pending",
            "telegram_pending",
            "whatsapp_pending",
            "none",
        }:
            raise ValueError(f"Unsupported preferred_channel: {preferred_channel!r}")

        gid = f"grd_{uuid.uuid4().hex[:10]}"
        now = _utc_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO guardians (
                    guardian_id, full_name, relationship, email, phone, preferred_channel,
                    notify_on_possible_fall, notify_on_needs_help, notify_on_unresponsive,
                    is_active, is_verified, notes, created_by, created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?, ?, ?)
                """,
                (
                    gid,
                    name,
                    rel,
                    clean_email,
                    clean_phone,
                    preferred_channel,
                    int(notify_on_possible_fall),
                    int(notify_on_needs_help),
                    int(notify_on_unresponsive),
                    (notes or "").strip() or None,
                    actor,
                    now,
                    now,
                ),
            )
            self._log(
                conn,
                "guardian_created",
                actor=actor,
                target=gid,
                details={
                    "relationship": rel,
                    "preferred_channel": preferred_channel,
                    "email_masked": mask_email(clean_email),
                },
            )
            row = conn.execute("SELECT * FROM guardians WHERE guardian_id = ?", (gid,)).fetchone()
        return _sanitize_guardian_row(dict(row))

    def list_guardians(self, *, redact_pii: bool = False, include_inactive: bool = True) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if include_inactive:
                rows = conn.execute("SELECT * FROM guardians ORDER BY created_at_utc DESC").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM guardians WHERE is_active = 1 ORDER BY created_at_utc DESC"
                ).fetchall()
            return [_sanitize_guardian_row(dict(r), redact_pii=redact_pii) for r in rows]

    def get_guardian(self, guardian_id: str, *, redact_pii: bool = False) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM guardians WHERE guardian_id = ?", (guardian_id,)
            ).fetchone()
            return _sanitize_guardian_row(dict(row), redact_pii=redact_pii) if row else None

    def get_guardian_raw_email(self, guardian_id: str) -> Optional[str]:
        """Internal backend-only accessor for SMTP dispatch (never returned by public GET)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT email FROM guardians WHERE guardian_id = ? AND is_active = 1",
                (guardian_id,),
            ).fetchone()
            return str(row["email"]) if row and row["email"] else None

    def update_guardian(
        self,
        guardian_id: str,
        *,
        full_name: Optional[str] = None,
        relationship: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        preferred_channel: Optional[str] = None,
        notify_on_possible_fall: Optional[bool] = None,
        notify_on_needs_help: Optional[bool] = None,
        notify_on_unresponsive: Optional[bool] = None,
        is_active: Optional[bool] = None,
        notes: Optional[str] = None,
        actor: str = "admin",
    ) -> dict[str, Any]:
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM guardians WHERE guardian_id = ?", (guardian_id,)
            ).fetchone()
            if existing is None:
                raise KeyError(f"Guardian not found: {guardian_id}")
            cur_d = dict(existing)

            new_email = cur_d["email"] if email is None else (email.strip() or None)
            if new_email and "@" not in new_email:
                raise ValueError("Invalid guardian email address.")
            email_changed = new_email != cur_d["email"]

            new_channel = preferred_channel if preferred_channel is not None else cur_d["preferred_channel"]
            if new_channel not in {
                "email",
                "sms_pending",
                "telegram_pending",
                "whatsapp_pending",
                "none",
            }:
                raise ValueError(f"Unsupported preferred_channel: {new_channel!r}")

            now = _utc_iso()
            # Changing email clears verification status so contact must be re-verified!
            is_verified = 0 if email_changed else int(cur_d["is_verified"])
            verified_at = None if email_changed else cur_d["verified_at_utc"]

            conn.execute(
                """
                UPDATE guardians SET
                    full_name = ?,
                    relationship = ?,
                    email = ?,
                    phone = ?,
                    preferred_channel = ?,
                    notify_on_possible_fall = ?,
                    notify_on_needs_help = ?,
                    notify_on_unresponsive = ?,
                    is_active = ?,
                    is_verified = ?,
                    verified_at_utc = ?,
                    notes = ?,
                    updated_at_utc = ?
                WHERE guardian_id = ?
                """,
                (
                    (full_name.strip() if full_name is not None else cur_d["full_name"]),
                    (relationship.strip() if relationship is not None else cur_d["relationship"]),
                    new_email,
                    (phone.strip() or None) if phone is not None else cur_d["phone"],
                    new_channel,
                    int(notify_on_possible_fall) if notify_on_possible_fall is not None else cur_d["notify_on_possible_fall"],
                    int(notify_on_needs_help) if notify_on_needs_help is not None else cur_d["notify_on_needs_help"],
                    int(notify_on_unresponsive) if notify_on_unresponsive is not None else cur_d["notify_on_unresponsive"],
                    int(is_active) if is_active is not None else cur_d["is_active"],
                    is_verified,
                    verified_at,
                    ((notes.strip() or None) if notes is not None else cur_d["notes"]),
                    now,
                    guardian_id,
                ),
            )
            self._log(
                conn,
                "guardian_updated",
                actor=actor,
                target=guardian_id,
                details={"email_changed": email_changed, "is_verified": bool(is_verified)},
            )
            row = conn.execute("SELECT * FROM guardians WHERE guardian_id = ?", (guardian_id,)).fetchone()
        return _sanitize_guardian_row(dict(row))

    def mark_guardian_verified(self, guardian_id: str, actor: str = "admin") -> dict[str, Any]:
        now = _utc_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE guardians SET is_verified = 1, verified_at_utc = ?, updated_at_utc = ?
                WHERE guardian_id = ?
                """,
                (now, now, guardian_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"Guardian not found: {guardian_id}")
            self._log(conn, "guardian_verified", actor=actor, target=guardian_id)
            row = conn.execute("SELECT * FROM guardians WHERE guardian_id = ?", (guardian_id,)).fetchone()
        return _sanitize_guardian_row(dict(row))

    def delete_guardian(self, guardian_id: str, actor: str = "admin") -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM guardians WHERE guardian_id = ?", (guardian_id,))
            deleted = cur.rowcount > 0
            if deleted:
                self._log(conn, "guardian_deleted", actor=actor, target=guardian_id)
        return deleted

    def assign_guardian(
        self,
        *,
        guardian_id: str,
        participant_id: str,
        priority: int = 1,
        actor: str = "admin",
    ) -> dict[str, Any]:
        pid = participant_id.strip()
        if not pid:
            raise ValueError("participant_id is required.")
        if not (1 <= int(priority) <= 10):
            raise ValueError("priority must be between 1 and 10.")
        now = _utc_iso()
        with self._connect() as conn:
            g_row = conn.execute(
                "SELECT guardian_id FROM guardians WHERE guardian_id = ?", (guardian_id,)
            ).fetchone()
            if g_row is None:
                raise KeyError(f"Guardian not found: {guardian_id}")
            conn.execute(
                """
                INSERT OR IGNORE INTO participants (participant_id, consent_recorded, created_at_utc)
                VALUES (?, 0, ?)
                """,
                (pid, now),
            )
            conn.execute(
                """
                INSERT INTO guardian_assignments (
                    guardian_id, participant_id, priority, is_active, assigned_by, assigned_at_utc
                ) VALUES (?, ?, ?, 1, ?, ?)
                ON CONFLICT(guardian_id, participant_id) DO UPDATE SET
                    priority = excluded.priority,
                    is_active = 1,
                    assigned_by = excluded.assigned_by,
                    assigned_at_utc = excluded.assigned_at_utc
                """,
                (guardian_id, pid, int(priority), actor, now),
            )
            self._log(
                conn,
                "guardian_assigned",
                actor=actor,
                target=f"{guardian_id}:{pid}",
                details={"priority": int(priority)},
            )
            row = conn.execute(
                """
                SELECT ga.*, g.full_name, g.relationship, g.preferred_channel, g.is_verified, g.is_active AS guardian_active
                FROM guardian_assignments ga
                JOIN guardians g ON g.guardian_id = ga.guardian_id
                WHERE ga.guardian_id = ? AND ga.participant_id = ?
                """,
                (guardian_id, pid),
            ).fetchone()
        return dict(row)

    def remove_assignment(self, guardian_id: str, participant_id: str, actor: str = "admin") -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM guardian_assignments WHERE guardian_id = ? AND participant_id = ?",
                (guardian_id, participant_id),
            )
            deleted = cur.rowcount > 0
            if deleted:
                self._log(
                    conn,
                    "guardian_unassigned",
                    actor=actor,
                    target=f"{guardian_id}:{participant_id}",
                )
        return deleted

    def list_assignments(self, participant_id: Optional[str] = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            base_sql = """
                SELECT ga.*, g.full_name, g.relationship, g.preferred_channel, g.is_verified,
                       g.is_active AS guardian_active, g.email, g.phone
                FROM guardian_assignments ga
                JOIN guardians g ON g.guardian_id = ga.guardian_id
            """
            if participant_id:
                rows = conn.execute(
                    base_sql + " WHERE ga.participant_id = ? ORDER BY ga.priority ASC, ga.id ASC",
                    (participant_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    base_sql + " ORDER BY ga.participant_id ASC, ga.priority ASC"
                ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["email_masked"] = mask_email(d.pop("email", None))
                d["phone_masked"] = mask_phone(d.pop("phone", None))
                out.append(d)
            return out

    def get_active_guardians_for_event(self, participant_id: Optional[str]) -> list[dict[str, Any]]:
        """Return active guardians assigned to `participant_id` (or all active if unassigned)."""
        with self._connect() as conn:
            if participant_id:
                rows = conn.execute(
                    """
                    SELECT g.*, ga.priority
                    FROM guardian_assignments ga
                    JOIN guardians g ON g.guardian_id = ga.guardian_id
                    WHERE ga.participant_id = ? AND ga.is_active = 1 AND g.is_active = 1
                    ORDER BY ga.priority ASC, ga.id ASC
                    """,
                    (participant_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            rows = conn.execute(
                "SELECT *, 1 AS priority FROM guardians WHERE is_active = 1 ORDER BY created_at_utc ASC"
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Emergency Events & Person Safety Confirmation ---
    def create_emergency_event(
        self,
        *,
        alert_id: str,
        session_id: Optional[str],
        participant_id: Optional[str],
        environment_id: Optional[str],
        source_type: str,
        is_replay: bool,
        ai_verification_status: str = "VERIFIED_SUSPECTED",
        person_timeout_seconds: float = 60.0,
        created_at_utc: Optional[datetime] = None,
    ) -> dict[str, Any]:
        now_dt = created_at_utc or _utc_now()
        deadline_base_dt = max(_utc_now(), now_dt.astimezone(timezone.utc))
        deadline_dt = deadline_base_dt + timedelta(seconds=max(5.0, float(person_timeout_seconds)))
        now_iso = _utc_iso(now_dt)
        loc_status = "configured_room" if environment_id else "unknown"
        event_id = f"evt_{uuid.uuid4().hex[:12]}"

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM emergency_events WHERE alert_id = ?", (alert_id,)
            ).fetchone()
            if existing is not None:
                return dict(existing)

            conn.execute(
                """
                INSERT INTO emergency_events (
                    event_id, alert_id, session_id, participant_id, environment_id,
                    source_type, is_replay, ai_verification_status,
                    person_response_status, person_response_deadline_utc,
                    guardian_ack_status, hospital_contact_status, location_status,
                    resolution_status, created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, 'not_notified', 'not_initiated', ?, 'open', ?, ?)
                """,
                (
                    event_id,
                    alert_id,
                    session_id,
                    participant_id,
                    environment_id,
                    source_type,
                    int(is_replay),
                    ai_verification_status,
                    _utc_iso(deadline_dt),
                    loc_status,
                    now_iso,
                    now_iso,
                ),
            )
            conn.execute(
                """
                INSERT INTO person_response_history (
                    event_id, previous_status, new_status, actor, channel, notes, responded_at_utc
                ) VALUES (?, 'none', 'pending', 'system', 'ai_pipeline', 'Waiting for person safety check.', ?)
                """,
                (event_id, now_iso),
            )
            row = conn.execute(
                "SELECT * FROM emergency_events WHERE event_id = ?", (event_id,)
            ).fetchone()
        return dict(row)

    def _enrich_event(self, conn: sqlite3.Connection, row: dict[str, Any]) -> dict[str, Any]:
        ev = dict(row)
        al = conn.execute(
            "SELECT alert_text, review_status, acknowledged, confidence_score, confidence_category, signal_quality, stage1_rule, model_version FROM alerts WHERE alert_id = ?",
            (ev["alert_id"],),
        ).fetchone()
        if al:
            ev["alert_text"] = al["alert_text"]
            ev["operator_review_status"] = al["review_status"]
            ev["alert_acknowledged"] = bool(al["acknowledged"])
            ev["confidence_score"] = al["confidence_score"]
            ev["confidence_category"] = al["confidence_category"]
            ev["signal_quality"] = al["signal_quality"]
            ev["stage1_rule"] = al["stage1_rule"]
            ev["model_version"] = al["model_version"]
        else:
            ev["operator_review_status"] = "unknown"
            ev["alert_acknowledged"] = False

        if ev.get("environment_id"):
            env_r = conn.execute(
                "SELECT name FROM environments WHERE environment_id = ?",
                (ev["environment_id"],),
            ).fetchone()
            ev["room_name"] = env_r["name"] if env_r else ev["environment_id"]
        else:
            ev["room_name"] = "Unknown location (no room assigned)"

        ev["gps_status"] = "unavailable"
        ev["is_replay"] = bool(ev.get("is_replay")) or ev.get("source_type") != "REAL"
        return ev

    def get_emergency_event(self, event_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM emergency_events WHERE event_id = ?", (event_id,)
            ).fetchone()
            return self._enrich_event(conn, dict(row)) if row else None

    def list_emergency_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM emergency_events ORDER BY created_at_utc DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._enrich_event(conn, dict(r)) for r in rows]

    def record_person_response(
        self,
        *,
        event_id: str,
        response: str,  # ok | needs_help | unresponsive | cancelled
        actor: str = "monitored_person",
        channel: str = "dashboard_button",
        notes: Optional[str] = None,
    ) -> dict[str, Any]:
        if response not in {"ok", "needs_help", "unresponsive", "cancelled"}:
            raise ValueError(f"Invalid person response: {response!r}")
        now = _utc_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM emergency_events WHERE event_id = ?", (event_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Emergency event not found: {event_id}")
            prev_status = row["person_response_status"]
            res_status = row["resolution_status"]
            if response == "ok" and prev_status in {"pending", "unresponsive", "needs_help"}:
                # Only mark resolved_ok if no guardian emergency escalation is already active
                if row["guardian_ack_status"] in {"not_notified"}:
                    res_status = "resolved_ok"
            elif response in {"needs_help", "unresponsive"}:
                res_status = "unresolved_emergency"

            conn.execute(
                """
                UPDATE emergency_events SET
                    person_response_status = ?,
                    person_responded_at_utc = ?,
                    person_response_note = ?,
                    resolution_status = ?,
                    updated_at_utc = ?
                WHERE event_id = ?
                """,
                (
                    response,
                    now,
                    (notes or "").strip() or None,
                    res_status,
                    now,
                    event_id,
                ),
            )
            conn.execute(
                """
                INSERT INTO person_response_history (
                    event_id, previous_status, new_status, actor, channel, notes, responded_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (event_id, prev_status, response, actor, channel, (notes or "").strip() or None, now),
            )
            self._log(
                conn,
                "person_response_recorded",
                actor=actor,
                target=event_id,
                details={"previous": prev_status, "new": response, "channel": channel},
            )
            updated = conn.execute(
                "SELECT * FROM emergency_events WHERE event_id = ?", (event_id,)
            ).fetchone()
            return self._enrich_event(conn, dict(updated))

    def expire_overdue_person_confirmations(self, now_utc: Optional[datetime] = None) -> list[dict[str, Any]]:
        """Mark pending events past their deadline as 'unresponsive' (never confirms a fall!)."""
        now_dt = now_utc or _utc_now()
        now_iso = _utc_iso(now_dt)
        expired: list[dict[str, Any]] = []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT event_id FROM emergency_events
                WHERE person_response_status = 'pending'
                  AND person_response_deadline_utc <= ?
                """,
                (now_iso,),
            ).fetchall()
            event_ids = [r["event_id"] for r in rows]

        for eid in event_ids:
            expired.append(
                self.record_person_response(
                    event_id=eid,
                    response="unresponsive",
                    actor="timeout_checker",
                    channel="system_timeout",
                    notes="No response received before confirmation timeout (does NOT prove a fall occurred).",
                )
            )
        return expired

    def list_person_response_history(self, event_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM person_response_history WHERE event_id = ? ORDER BY id ASC",
                (event_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Guardian Response Tokens & Actions ---
    def create_guardian_response_token(
        self,
        *,
        event_id: str,
        guardian_id: str,
        ttl_minutes: int = 60,
    ) -> tuple[str, str, str]:
        """Create a random URL-safe token; persist ONLY its SHA-256 hash."""
        raw_token = secrets.token_urlsafe(32)
        token_sha = _sha256_text(raw_token)
        token_id = f"gtok_{uuid.uuid4().hex[:10]}"
        now_dt = _utc_now()
        exp_iso = _utc_iso(now_dt + timedelta(minutes=max(5, int(ttl_minutes))))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO guardian_response_tokens (
                    token_id, token_sha256, event_id, guardian_id, expires_at_utc, revoked, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (token_id, token_sha, event_id, guardian_id, exp_iso, _utc_iso(now_dt)),
            )
        return raw_token, token_id, exp_iso

    def lookup_valid_guardian_token(self, raw_token: str) -> dict[str, Any]:
        cleaned = (raw_token or "").strip()
        if len(cleaned) < 16:
            raise ValueError("Invalid guardian response token.")
        token_sha = _sha256_text(cleaned)
        now_iso = _utc_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM guardian_response_tokens WHERE token_sha256 = ?",
                (token_sha,),
            ).fetchone()
            if row is None:
                raise ValueError("Guardian response link not found.")
            d = dict(row)
            if d["revoked"]:
                raise ValueError("Guardian response link has been revoked.")
            if d["expires_at_utc"] <= now_iso:
                raise ValueError("Guardian response link has expired.")
            return d

    def record_guardian_response(
        self,
        *,
        event_id: str,
        guardian_id: Optional[str],
        guardian_label: str,
        action: str,
        person_contacted: Optional[bool] = None,
        person_safety_verified: Optional[bool] = None,
        assistance_still_required: Optional[bool] = None,
        hospital_name: Optional[str] = None,
        hospital_address: Optional[str] = None,
        hospital_contact: Optional[str] = None,
        hospital_location_note: Optional[str] = None,
        notes: Optional[str] = None,
        token_id: Optional[str] = None,
        actor: str = "guardian",
    ) -> dict[str, Any]:
        valid_actions = {
            "acknowledged",
            "arrange_assistance",
            "preferred_hospital",
            "handle_personally",
            "escalated",
            "resolved",
        }
        if action not in valid_actions:
            raise ValueError(f"Invalid guardian action: {action!r}")

        now = _utc_iso()
        with self._connect() as conn:
            ev_row = conn.execute(
                "SELECT * FROM emergency_events WHERE event_id = ?", (event_id,)
            ).fetchone()
            if ev_row is None:
                raise KeyError(f"Emergency event not found: {event_id}")
            ev = dict(ev_row)

            # Separate guardian acknowledgement status from resolution!
            new_ack = ev["guardian_ack_status"]
            new_selected = ev["guardian_selected_action"]
            new_hosp_status = ev["hospital_contact_status"]
            new_resolution = ev["resolution_status"]

            if action == "acknowledged":
                new_ack = "acknowledged"
            elif action == "arrange_assistance":
                new_ack = "assistance_requested"
                new_selected = "arrange_assistance"
                new_hosp_status = "manual_contact_required"
                new_resolution = "unresolved_emergency"
            elif action == "preferred_hospital":
                if not (hospital_name or "").strip():
                    raise ValueError("hospital_name is required when recording a preferred hospital.")
                new_ack = "assistance_requested"
                new_selected = "preferred_hospital"
                new_hosp_status = "manual_contact_required"
                new_resolution = "unresolved_emergency"
            elif action == "handle_personally":
                new_ack = "handled_personally"
                new_selected = "handle_personally"
                # NEVER auto-resolve simply because guardian acknowledges!
                if person_safety_verified is True and assistance_still_required is False:
                    new_resolution = "resolved_after_check"
                else:
                    new_resolution = "unresolved_emergency" if ev["resolution_status"] != "resolved_ok" else "open"
            elif action == "escalated":
                new_ack = "escalated"
                new_resolution = "unresolved_emergency"
            elif action == "resolved":
                if person_safety_verified is not True:
                    raise ValueError("Cannot mark event resolved without verifying the person's safety.")
                new_ack = "resolved"
                new_resolution = "resolved_after_check"

            conn.execute(
                """
                UPDATE emergency_events SET
                    guardian_ack_status = ?,
                    guardian_acknowledged_at_utc = COALESCE(guardian_acknowledged_at_utc, ?),
                    guardian_selected_action = ?,
                    person_contacted = COALESCE(?, person_contacted),
                    person_safety_verified = COALESCE(?, person_safety_verified),
                    assistance_still_required = COALESCE(?, assistance_still_required),
                    preferred_hospital_name = COALESCE(?, preferred_hospital_name),
                    preferred_hospital_address = COALESCE(?, preferred_hospital_address),
                    preferred_hospital_contact = COALESCE(?, preferred_hospital_contact),
                    preferred_hospital_location_note = COALESCE(?, preferred_hospital_location_note),
                    hospital_contact_status = ?,
                    resolution_status = ?,
                    updated_at_utc = ?
                WHERE event_id = ?
                """,
                (
                    new_ack,
                    now,
                    new_selected,
                    None if person_contacted is None else int(person_contacted),
                    None if person_safety_verified is None else int(person_safety_verified),
                    None if assistance_still_required is None else int(assistance_still_required),
                    (hospital_name or "").strip() or None,
                    (hospital_address or "").strip() or None,
                    (hospital_contact or "").strip() or None,
                    (hospital_location_note or "").strip() or None,
                    new_hosp_status,
                    new_resolution,
                    now,
                    event_id,
                ),
            )
            conn.execute(
                """
                INSERT INTO guardian_responses (
                    event_id, guardian_id, guardian_label, action,
                    person_contacted, person_safety_verified, assistance_still_required,
                    hospital_name, hospital_address, hospital_contact, hospital_location_note,
                    notes, responded_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    guardian_id,
                    guardian_label,
                    action,
                    None if person_contacted is None else int(person_contacted),
                    None if person_safety_verified is None else int(person_safety_verified),
                    None if assistance_still_required is None else int(assistance_still_required),
                    (hospital_name or "").strip() or None,
                    (hospital_address or "").strip() or None,
                    (hospital_contact or "").strip() or None,
                    (hospital_location_note or "").strip() or None,
                    (notes or "").strip() or None,
                    now,
                ),
            )
            if token_id:
                conn.execute(
                    "UPDATE guardian_response_tokens SET used_at_utc = COALESCE(used_at_utc, ?) WHERE token_id = ?",
                    (now, token_id),
                )
            if guardian_id:
                conn.execute(
                    """
                    UPDATE notification_logs SET status = 'acknowledged', updated_at_utc = ?
                    WHERE event_id = ? AND guardian_id = ? AND status = 'sent'
                    """,
                    (now, event_id, guardian_id),
                )
            self._log(
                conn,
                "guardian_response_recorded",
                actor=actor,
                target=event_id,
                details={
                    "action": action,
                    "guardian_id": guardian_id,
                    "hospital_contact_status": new_hosp_status,
                    "resolution_status": new_resolution,
                },
            )
            updated = conn.execute(
                "SELECT * FROM emergency_events WHERE event_id = ?", (event_id,)
            ).fetchone()
            return self._enrich_event(conn, dict(updated))

    def list_guardian_responses(self, event_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM guardian_responses WHERE event_id = ? ORDER BY id ASC",
                (event_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Notification Delivery & Failure Logs ---
    def create_notification_log(
        self,
        *,
        idempotency_key: str,
        event_id: str,
        alert_id: str,
        guardian_id: Optional[str],
        channel: str,
        recipient_masked: str,
        trigger_reason: str,
        status: str,
        source_type: str,
        is_replay: bool,
        attempt_count: int = 0,
        error_message: Optional[str] = None,
        provider_response: Optional[str] = None,
    ) -> tuple[dict[str, Any], bool]:
        """Insert notification log atomically; returns (row, created_bool) preventing duplicates."""
        now = _utc_iso()
        nid = f"ntf_{uuid.uuid4().hex[:12]}"
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM notification_logs WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return dict(existing), False
            conn.execute(
                """
                INSERT INTO notification_logs (
                    notification_id, idempotency_key, event_id, alert_id, guardian_id,
                    channel, recipient_masked, trigger_reason, status, attempt_count,
                    error_message, provider_response, source_type, is_replay,
                    created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    nid,
                    idempotency_key,
                    event_id,
                    alert_id,
                    guardian_id,
                    channel,
                    recipient_masked,
                    trigger_reason,
                    status,
                    int(attempt_count),
                    error_message,
                    provider_response,
                    source_type,
                    int(is_replay),
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM notification_logs WHERE notification_id = ?", (nid,)
            ).fetchone()
            return dict(row), True

    def update_notification_log(
        self,
        notification_id: str,
        *,
        status: str,
        attempt_count: int,
        error_message: Optional[str] = None,
        provider_response: Optional[str] = None,
    ) -> dict[str, Any]:
        now = _utc_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE notification_logs SET
                    status = ?,
                    attempt_count = ?,
                    error_message = ?,
                    provider_response = ?,
                    updated_at_utc = ?
                WHERE notification_id = ?
                """,
                (status, int(attempt_count), error_message, provider_response, now, notification_id),
            )
            row = conn.execute(
                "SELECT * FROM notification_logs WHERE notification_id = ?", (notification_id,)
            ).fetchone()
            return dict(row)

    def mark_event_notified(self, event_id: str, guardian_timeout_seconds: float = 180.0) -> None:
        now_dt = _utc_now()
        deadline_iso = _utc_iso(now_dt + timedelta(seconds=max(10.0, float(guardian_timeout_seconds))))
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE emergency_events SET
                    guardian_ack_status = CASE
                        WHEN guardian_ack_status = 'not_notified' THEN 'notified'
                        ELSE guardian_ack_status
                    END,
                    guardian_response_deadline_utc = COALESCE(guardian_response_deadline_utc, ?),
                    updated_at_utc = ?
                WHERE event_id = ?
                """,
                (deadline_iso, _utc_iso(now_dt), event_id),
            )

    def list_notification_logs(
        self, event_id: Optional[str] = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if event_id:
                rows = conn.execute(
                    "SELECT * FROM notification_logs WHERE event_id = ? ORDER BY created_at_utc DESC LIMIT ?",
                    (event_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM notification_logs ORDER BY created_at_utc DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def get_event_timeline(self, event_id: str) -> dict[str, Any]:
        ev = self.get_emergency_event(event_id)
        if ev is None:
            raise KeyError(f"Emergency event not found: {event_id}")
        return {
            "event": ev,
            "person_response_history": self.list_person_response_history(event_id),
            "guardian_responses": self.list_guardian_responses(event_id),
            "notifications": self.list_notification_logs(event_id=event_id),
        }
