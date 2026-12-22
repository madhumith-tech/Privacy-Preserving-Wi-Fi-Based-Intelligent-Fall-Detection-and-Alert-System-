"""Central FastAPI service owning the Wi-FiSense pipeline and SQLite state."""

from __future__ import annotations

import json
import os
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import threading
from typing import Any, Optional

import numpy as np
import yaml

from backend.api.security import is_demo_mode
from backend.acquisition.recorder import AcquisitionSessionRunner
from backend.alerts.manager import AlertManager, ReviewStatus
from backend.alerts.notifier import (
    SMTPConfig,
    SMTPNotifier,
    build_guardian_alert_email,
    mask_email,
)
from backend.database.emergency_repo import EmergencyRepository
from backend.database.repository import DatabaseRepository, utc_now_iso
from backend.services.location_hospital import (
    LocationHospitalRepository,
    default_stale_threshold_seconds,
    osm_lookup_enabled,
)
from backend.features.config import FeatureConfig
from backend.features.extractor import CSIFeatureExtractor
from backend.hardware.file_playback import FilePlaybackAdapter
from backend.hardware.live_worker import LiveAcquisitionWorker
from backend.hardware.models import CSIFrame, DataSourceType
from backend.models.artifacts import (
    ArtifactIntegrityError,
    compute_sha256,
    load_verified_bundle,
    verify_bundle_hashes,
)
from backend.models.baseline import TrainedBaselineModel
from backend.preprocessing.config import PreprocessingConfig
from backend.preprocessing.pipeline import CSIPreprocessor, NormalizationStats
from backend.verification.ablation import generate_continuous_stream
from backend.verification.config import AlertConfig, VerificationConfig
from backend.verification.decision import CONFIDENCE_DISCLAIMER, DecisionEngine
from backend.verification.stage1 import Stage1CandidateDetector, Stage1Input
from backend.verification.stage2 import Stage2Verifier
from scripts.check_hardware import check_hardware_capabilities, list_serial_ports

MAX_UI_FILE_BYTES = 20 * 1024 * 1024  # 20 MB housekeeping limit
MODEL_VERIFICATION_LABEL = "Pipeline verification model, not validated for fall detection"
CLASSIFIER_RULE_UNTESTED_NOTE = "classifier-assisted rule untested on real falls"
DEMO_BANNER_TEXT = "Demo build: simulated data only. Not a medical or emergency device."


@dataclass
class SessionVerificationContext:
    """Persistent, thread-safe verification & alert state for one sensing session.

    Maintains Stage 1, Stage 2 (including multi-window candidate tracking and
    cooldown), DecisionEngine, AlertManager (duplicate suppression), initial
    baseline normalization statistics, carry-over window frames, and strict
    monotonic timestamp ordering across successive live batches.
    """

    session_id: str
    source_type: DataSourceType
    source_name: str
    device_id: str
    is_replay: bool
    stage1: Stage1CandidateDetector
    stage2: Stage2Verifier
    decision_engine: DecisionEngine
    alert_manager: AlertManager
    participant_id: Optional[str] = None
    environment_id: Optional[str] = None
    lock: threading.Lock = field(default_factory=threading.Lock)
    baseline_norm_stats: Optional[NormalizationStats] = None
    carryover_frames: list[CSIFrame] = field(default_factory=list)
    last_frame_utc: Optional[datetime] = None
    last_frame_seq_id: Optional[int] = None
    last_window_end_utc: Optional[datetime] = None
    started_at_utc: Optional[datetime] = None
    window_seq: int = 0
    total_frames: int = 0
    total_windows: int = 0
    alerts_raised_count: int = 0
    out_of_order_frames_dropped: int = 0
    duplicate_frames_dropped: int = 0
    disconnect_events: int = 0
    recent_decisions: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=100))
    trace_timestamps_s: deque[float] = field(default_factory=lambda: deque(maxlen=600))
    trace_raw_sub0: deque[Optional[float]] = field(default_factory=lambda: deque(maxlen=600))
    trace_proc_sub0: deque[Optional[float]] = field(default_factory=lambda: deque(maxlen=600))
    active_stage1_rule: str = "signal_only"
    closed: bool = False


class PipelineService:
    """Thread-safe backend orchestrator owned exclusively by FastAPI."""

    def __init__(
        self,
        db_path: str | Path = "datasets/wifisense.db",
        config_path: str | Path = "config/default_config.yaml",
        models_dir: str | Path = "trained_models",
        datasets_dir: str | Path = "datasets",
        evaluation_dir: str | Path = "evaluation",
        notifier: Optional[SMTPNotifier] = None,
        demo_mode: Optional[bool] = None,
    ) -> None:
        self.demo_mode: bool = is_demo_mode() if demo_mode is None else bool(demo_mode)
        self.config_path = Path(config_path)
        self.models_dir = Path(models_dir)
        self.datasets_dir = Path(datasets_dir)
        self.evaluation_dir = Path(evaluation_dir)
        self.repo = DatabaseRepository(db_path)
        self.emergency_repo = EmergencyRepository(db_path)
        self.loc_repo = LocationHospitalRepository(db_path)
        self.notifier = (
            SMTPNotifier(SMTPConfig(enabled=False))
            if self.demo_mode
            else (notifier or SMTPNotifier(SMTPConfig.from_env()))
        )

        self.pre_cfg = PreprocessingConfig.from_yaml(self.config_path)
        self.feat_cfg = FeatureConfig.from_yaml(self.config_path)
        self.ver_cfg = VerificationConfig.from_yaml(self.config_path)
        self.alert_cfg = AlertConfig.from_yaml(self.config_path)
        raw_cfg = yaml.safe_load(self.config_path.read_text(encoding="utf-8")) or {}
        self.hw_cfg: dict[str, Any] = dict(raw_cfg.get("hardware", {}))
        if self.demo_mode:
            self.hw_cfg["serial_port"] = None
        else:
            env_serial = os.environ.get("WIFISENSE_SERIAL_PORT", "").strip()
            if env_serial:
                self.hw_cfg["serial_port"] = env_serial
            env_baud = os.environ.get("WIFISENSE_SERIAL_BAUD", "").strip()
            if env_baud.isdigit():
                self.hw_cfg["baud_rate"] = int(env_baud)
        self.retention_days: int = int(os.environ.get("WIFISENSE_RETENTION_DAYS", "30"))
        self.person_response_timeout_seconds: float = float(
            os.environ.get("WIFISENSE_PERSON_RESPONSE_TIMEOUT_SECONDS", "60")
        )
        self.guardian_response_timeout_seconds: float = float(
            os.environ.get("WIFISENSE_GUARDIAN_RESPONSE_TIMEOUT_SECONDS", "180")
        )
        self.guardian_link_ttl_minutes: int = int(
            os.environ.get("WIFISENSE_GUARDIAN_LINK_TTL_MINUTES", "60")
        )
        self.public_dashboard_url: str = os.environ.get(
            "WIFISENSE_PUBLIC_DASHBOARD_URL", "http://127.0.0.1:8501"
        ).rstrip("/")
        self.location_stale_seconds: float = default_stale_threshold_seconds()
        self.location_notify_include_coords: bool = (
            False
            if self.demo_mode
            else os.environ.get("WIFISENSE_LOCATION_NOTIFY_INCLUDE_COORDS", "false")
            .strip()
            .lower()
            in {"1", "true", "yes"}
        )
        self.location_notify_precision_decimals: int = max(
            0, min(4, int(os.environ.get("WIFISENSE_LOCATION_NOTIFY_PRECISION_DECIMALS", "2")))
        )
        self.osm_lookup_enabled: bool = False if self.demo_mode else osm_lookup_enabled()
        self.osm_lookup_consent_recorded: bool = (
            False
            if self.demo_mode
            else os.environ.get("WIFISENSE_OSM_LOOKUP_CONSENT_RECORDED", "false")
            .strip()
            .lower()
            in {"1", "true", "yes"}
        )
        self.osm_coord_precision: int = max(
            0, min(4, int(os.environ.get("WIFISENSE_OVERPASS_COORD_PRECISION", "2")))
        )
        self.settings_path: Path = self.datasets_dir / "runtime_settings.json"
        if not self.demo_mode:
            self._load_persisted_settings()

        self.active_model: Optional[TrainedBaselineModel] = None
        self.active_model_version: str = "none"
        self.previous_model_version: Optional[str] = None
        self.model_status: str = "unavailable"
        self.model_diagnostics: list[dict[str, Any]] = []
        self._model_lock = threading.Lock()
        self._snapshot_lock = threading.Lock()
        self.latest_live_snapshot: Optional[dict[str, Any]] = None
        self._live_contexts_lock = threading.Lock()
        self._live_contexts: dict[str, SessionVerificationContext] = {}
        self.live_worker = LiveAcquisitionWorker(
            on_batch=self._handle_live_batch,
            on_disconnect=self._handle_live_disconnect_hook,
            on_stop=self._handle_live_stop_hook,
        )

        self._bootstrap_reference_data()
        if self.demo_mode:
            self._bootstrap_demo_data()
        else:
            self._bootstrap_admin_from_env()

    def _bootstrap_demo_data(self) -> None:
        """Re-seed temp DB cleanly on start with demo viewer/reviewer accounts & fictional entities only."""
        viewer_user = os.environ.get("WIFISENSE_DEMO_VIEWER_USER", "demo_viewer").strip() or "demo_viewer"
        viewer_pw = os.environ.get("WIFISENSE_DEMO_VIEWER_PASSWORD", "").strip()
        reviewer_user = os.environ.get("WIFISENSE_DEMO_REVIEWER_USER", "demo_reviewer").strip() or "demo_reviewer"
        reviewer_pw = os.environ.get("WIFISENSE_DEMO_REVIEWER_PASSWORD", "").strip()

        for label, pw in (("WIFISENSE_DEMO_VIEWER_PASSWORD", viewer_pw), ("WIFISENSE_DEMO_REVIEWER_PASSWORD", reviewer_pw)):
            if not pw or "CHANGE_ME" in pw.upper() or len(pw) < 8:
                raise RuntimeError(
                    f"Refusing to start in WIFISENSE_DEMO_MODE=true: {label} is required "
                    "(>= 8 chars, no 'CHANGE_ME' placeholder)."
                )
        if viewer_user == reviewer_user:
            raise RuntimeError("Demo viewer and reviewer usernames must be distinct.")

        # Wipe dynamic tables cleanly so re-seed on restart starts deterministic in temp DB
        with self.repo._connect() as conn:  # noqa: SLF001
            for tbl in (
                "reviews",
                "alerts",
                "notification_logs",
                "guardian_response_tokens",
                "guardian_responses",
                "person_response_history",
                "emergency_events",
                "guardian_assignments",
                "guardians",
                "location_access_logs",
                "location_records",
                "hospital_directory",
                "verifications",
                "predictions",
                "labels",
                "sessions",
                "user_2fa_recovery_codes",
                "user_2fa",
                "users",
                "logs",
            ):
                conn.execute(f"DELETE FROM {tbl}")  # noqa: S608
            conn.commit()

        self.repo.create_user(viewer_user, viewer_pw, role="viewer", actor="demo_seed")
        self.repo.create_user(reviewer_user, reviewer_pw, role="reviewer", actor="demo_seed")
        self.repo.upsert_environment(
            "demo_room_01",
            "Demo Living Room (Simulated)",
            "Fictional placeholder room for public demo only.",
            actor="demo_seed",
        )
        self.repo.ensure_participant(
            "DEMO_RESIDENT_01",
            consent_recorded=False,
        )
        g = self.emergency_repo.create_guardian(
            full_name="Demo Guardian (Fictional Placeholder)",
            relationship="Demo Caregiver",
            email=None,
            phone=None,
            preferred_channel="none",
            notify_on_possible_fall=False,
            notify_on_needs_help=False,
            notify_on_unresponsive=False,
            notes="Fictional demo contact; external notifications disabled in demo mode.",
            actor="demo_seed",
        )
        self.emergency_repo.assign_guardian(
            guardian_id=g["guardian_id"],
            participant_id="DEMO_RESIDENT_01",
            priority=1,
            actor="demo_seed",
        )
        # Seed one deterministic SIMULATED stream so demo opens ready with a replay alert to inspect
        self.replay_simulated_demo(seed=101, duration_seconds=35.0, actor="demo_seed")
        self.repo.add_log(
            "demo_mode_seeded",
            actor="system",
            details={"viewer_user": viewer_user, "reviewer_user": reviewer_user},
        )

    def _bootstrap_admin_from_env(self) -> None:
        """Create first-run admin from environment variables when users table is empty."""
        if self.repo.user_count() > 0:
            return
        admin_user = os.environ.get("WIFISENSE_ADMIN_USER", "admin").strip()
        admin_pw = os.environ.get("WIFISENSE_ADMIN_PASSWORD", "")
        if admin_user and admin_pw:
            self.repo.create_user(admin_user, admin_pw, role="admin", actor="env_bootstrap")
            self.repo.add_log("admin_bootstrapped", actor="system", target=admin_user)

    def _bootstrap_reference_data(self) -> None:
        """Ensure default devices and available verified model bundles are registered."""
        self.repo.upsert_device(
            device_id="esp32s3_rx_01",
            board_type="ESP32-S3-DevKitC-1",
            role="receiver",
            serial_port=self.hw_cfg.get("serial_port"),
            baud_rate=self.hw_cfg.get("baud_rate", 921600),
            channel=self.hw_cfg.get("fixed_channel_24ghz", 6),
            hardware_verified=False,
        )
        self.repo.upsert_device(
            device_id="sim_rx_01",
            board_type="SimulatedCSIAdapter",
            role="simulator",
            hardware_verified=False,
        )
        self.repo.upsert_device(
            device_id="playback_rx_01",
            board_type="FilePlaybackAdapter",
            role="playback",
            hardware_verified=False,
        )
        self.discover_and_register_models()

    def _load_persisted_settings(self) -> None:
        """Load non-sensitive runtime setting overrides from datasets/runtime_settings.json."""
        if not self.settings_path.exists():
            return
        try:
            data = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return
        if not isinstance(data, dict):
            return
        if "duplicate_suppression_seconds" in data:
            val = float(data["duplicate_suppression_seconds"])
            if 0.0 <= val <= 3600.0:
                self.alert_cfg = self.alert_cfg.model_copy(
                    update={"duplicate_suppression_seconds": val}
                )
        if "min_peak_change_rate" in data:
            val = float(data["min_peak_change_rate"])
            if 0.0 < val <= 1000.0:
                self.ver_cfg = self.ver_cfg.model_copy(
                    update={
                        "stage1": self.ver_cfg.stage1.model_copy(
                            update={"min_peak_change_rate": val}
                        )
                    }
                )
        if "cooldown_seconds" in data:
            val = float(data["cooldown_seconds"])
            if 0.0 <= val <= 3600.0:
                self.ver_cfg = self.ver_cfg.model_copy(
                    update={
                        "stage2": self.ver_cfg.stage2.model_copy(
                            update={"cooldown_seconds": val}
                        )
                    }
                )
        if "retention_days" in data:
            val = int(data["retention_days"])
            if 1 <= val <= 3650:
                self.retention_days = val
        if "person_response_timeout_seconds" in data:
            val = float(data["person_response_timeout_seconds"])
            if 5.0 <= val <= 3600.0:
                self.person_response_timeout_seconds = val
        if "guardian_response_timeout_seconds" in data:
            val = float(data["guardian_response_timeout_seconds"])
            if 10.0 <= val <= 7200.0:
                self.guardian_response_timeout_seconds = val
        if "location_stale_seconds" in data:
            val = float(data["location_stale_seconds"])
            if 1.0 <= val <= 2592000.0:
                self.location_stale_seconds = val
        if "location_notify_include_coords" in data:
            self.location_notify_include_coords = bool(data["location_notify_include_coords"])
        if "location_notify_precision_decimals" in data:
            dec = int(data["location_notify_precision_decimals"])
            if 0 <= dec <= 4:
                self.location_notify_precision_decimals = dec
        if "osm_lookup_enabled" in data:
            self.osm_lookup_enabled = bool(data["osm_lookup_enabled"])
        if "osm_lookup_consent_recorded" in data:
            self.osm_lookup_consent_recorded = bool(data["osm_lookup_consent_recorded"])

    def update_runtime_settings(
        self,
        *,
        duplicate_suppression_seconds: Optional[float] = None,
        min_peak_change_rate: Optional[float] = None,
        cooldown_seconds: Optional[float] = None,
        retention_days: Optional[int] = None,
        person_response_timeout_seconds: Optional[float] = None,
        guardian_response_timeout_seconds: Optional[float] = None,
        location_stale_seconds: Optional[float] = None,
        location_notify_include_coords: Optional[bool] = None,
        location_notify_precision_decimals: Optional[int] = None,
        osm_lookup_enabled: Optional[bool] = None,
        osm_lookup_consent_recorded: Optional[bool] = None,
        actor: str = "admin",
    ) -> None:
        """Apply validated runtime settings in memory and persist atomically to disk."""
        if duplicate_suppression_seconds is not None:
            self.alert_cfg = self.alert_cfg.model_copy(
                update={"duplicate_suppression_seconds": duplicate_suppression_seconds}
            )
        if min_peak_change_rate is not None:
            self.ver_cfg = self.ver_cfg.model_copy(
                update={
                    "stage1": self.ver_cfg.stage1.model_copy(
                        update={"min_peak_change_rate": min_peak_change_rate}
                    )
                }
            )
        if cooldown_seconds is not None:
            self.ver_cfg = self.ver_cfg.model_copy(
                update={
                    "stage2": self.ver_cfg.stage2.model_copy(
                        update={"cooldown_seconds": cooldown_seconds}
                    )
                }
            )
        if retention_days is not None:
            self.retention_days = retention_days
        if person_response_timeout_seconds is not None:
            self.person_response_timeout_seconds = float(person_response_timeout_seconds)
        if guardian_response_timeout_seconds is not None:
            self.guardian_response_timeout_seconds = float(guardian_response_timeout_seconds)
        if location_stale_seconds is not None:
            self.location_stale_seconds = max(1.0, float(location_stale_seconds))
        if location_notify_include_coords is not None:
            self.location_notify_include_coords = bool(location_notify_include_coords)
        if location_notify_precision_decimals is not None:
            self.location_notify_precision_decimals = max(
                0, min(4, int(location_notify_precision_decimals))
            )
        if osm_lookup_enabled is not None:
            self.osm_lookup_enabled = bool(osm_lookup_enabled)
        if osm_lookup_consent_recorded is not None:
            self.osm_lookup_consent_recorded = bool(osm_lookup_consent_recorded)

        persisted = {
            "duplicate_suppression_seconds": float(self.alert_cfg.duplicate_suppression_seconds),
            "min_peak_change_rate": float(self.ver_cfg.stage1.min_peak_change_rate),
            "cooldown_seconds": float(self.ver_cfg.stage2.cooldown_seconds),
            "retention_days": int(self.retention_days),
            "person_response_timeout_seconds": float(self.person_response_timeout_seconds),
            "guardian_response_timeout_seconds": float(self.guardian_response_timeout_seconds),
            "location_stale_seconds": float(self.location_stale_seconds),
            "location_notify_include_coords": bool(self.location_notify_include_coords),
            "location_notify_precision_decimals": int(self.location_notify_precision_decimals),
            "osm_lookup_enabled": bool(self.osm_lookup_enabled),
            "osm_lookup_consent_recorded": bool(self.osm_lookup_consent_recorded),
            "updated_at_utc": utc_now_iso(),
            "updated_by": actor,
        }
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.settings_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(persisted, indent=2), encoding="utf-8")
        tmp_path.replace(self.settings_path)

    def discover_and_register_models(self) -> None:
        """Scan trained_models/ for manifest-verified bundles and record honest diagnostics."""
        if self.demo_mode:
            self.active_model = None
            self.active_model_version = "none"
            self.model_status = "signal_only_demo"
            self.model_diagnostics = [
                {
                    "version": "demo-signal-only",
                    "status": "signal_only_demo",
                    "missing_files": [],
                    "reason": (
                        "Running in signal-only demo mode: trained model bundles and real "
                        "datasets are omitted from this public demo build."
                    ),
                }
            ]
            return
        self.model_diagnostics = []
        if not self.models_dir.exists():
            self.model_status = "training_required"
            return
        candidates = sorted(
            p for p in self.models_dir.iterdir() if p.is_dir() and (p / "manifest.json").exists()
        )
        existing_active = any(m["is_active"] for m in self.repo.list_model_versions())
        for bdir in candidates:
            version = bdir.name
            manifest_path = bdir / "manifest.json"
            missing_files: list[str] = []
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                for fname in manifest.get("files", {}).keys():
                    if not (bdir / fname).exists():
                        missing_files.append(fname)
            except Exception as exc:  # noqa: BLE001
                self.model_diagnostics.append(
                    {
                        "version": version,
                        "status": "integrity_failed",
                        "missing_files": [],
                        "reason": f"Manifest unreadable: {exc}",
                    }
                )
                continue

            if missing_files:
                self.model_diagnostics.append(
                    {
                        "version": version,
                        "status": "missing_weights",
                        "missing_files": missing_files,
                        "reason": (
                            f"Missing artifact file(s): {', '.join(missing_files)}. "
                            "Run scripts/train_baseline.py or scripts/evaluate_wifall.py with legitimate datasets."
                        ),
                    }
                )
                continue

            try:
                verify_bundle_hashes(bdir)
            except ArtifactIntegrityError as exc:
                self.model_diagnostics.append(
                    {
                        "version": version,
                        "status": "integrity_failed",
                        "missing_files": [],
                        "reason": str(exc),
                    }
                )
                continue

            meta_file = bdir / "training_metadata.json"
            meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else {}
            manifest_sha = compute_sha256(manifest_path)
            set_active = (not existing_active) and (version == "v0.1.0-zenodo7791532-baseline")
            self.repo.register_model_version(
                version=version,
                model_name=meta.get("model_name", "unknown"),
                source_types=meta.get("source_types", ["PUBLIC DATASET"]),
                label_tag=MODEL_VERIFICATION_LABEL,
                bundle_path=str(bdir),
                manifest_sha256=manifest_sha,
                set_active=set_active,
            )
            if set_active:
                existing_active = True
            self.model_diagnostics.append(
                {
                    "version": version,
                    "status": "registered",
                    "missing_files": [],
                    "reason": "SHA-256 manifest verified.",
                }
            )

        # Load active model into memory
        self.active_model = None
        self.active_model_version = "none"
        registered = self.repo.list_model_versions()
        for m in registered:
            if m["is_active"]:
                try:
                    self.active_model = load_verified_bundle(m["bundle_path"])
                    self.active_model_version = m["version"]
                    for diag in self.model_diagnostics:
                        if diag["version"] == m["version"]:
                            diag["status"] = "active"
                except ArtifactIntegrityError:
                    self.active_model = None
                    self.active_model_version = "none"
                break

        if self.active_model is not None:
            self.model_status = "active"
        elif registered:
            self.model_status = "available"
        elif any(d["status"] == "missing_weights" for d in self.model_diagnostics):
            self.model_status = "training_required"
        else:
            self.model_status = "unavailable"

    def _resolve_stage1_rule(self) -> tuple[str, str]:
        s1 = Stage1CandidateDetector(self.ver_cfg.stage1)
        avail = self.active_model.classes if self.active_model else []
        rule = s1.resolve_active_rule(avail)
        note = (
            CLASSIFIER_RULE_UNTESTED_NOTE
            if rule == "classifier_assisted"
            else f"signal_only active ({CLASSIFIER_RULE_UNTESTED_NOTE})"
        )
        return rule, note

    def get_hardware_status(self, probe_stream: bool = False) -> dict[str, Any]:
        """Inspect serial ports safely without blocking on arbitrary non-ESP32 ports."""
        if self.demo_mode:
            return {
                "board": self.hw_cfg.get("board", "ESP32-S3-DevKitC-1"),
                "configured_port": None,
                "available_ports": [],
                "port": None,
                "connected": False,
                "csi_available": "DEMO DISABLED",
                "packet_rate_hz": None,
                "packet_rate_status": "DEMO DISABLED (SIMULATED ONLY)",
                "subcarrier_count": None,
                "subcarrier_status": "DEMO SIGNAL-ONLY",
                "phase_available": "DISABLED",
                "aoa_supported": False,
                "baud_rate": int(self.hw_cfg.get("baud_rate", 921600)),
                "notes": [
                    "Public demo mode uses SIMULATED CSI streams only; live hardware serial ports are disabled."
                ],
            }
        live_st = self.live_worker.status()
        configured_port = (self.hw_cfg.get("serial_port") or "").strip() or None
        baud_rate = int(self.hw_cfg.get("baud_rate", 921600))
        try:
            detected_ports = list_serial_ports()
        except Exception as exc:  # noqa: BLE001
            return {
                "board": self.hw_cfg.get("board", "ESP32-S3-DevKitC-1"),
                "configured_port": configured_port,
                "available_ports": [],
                "port": configured_port,
                "connected": bool(live_st["connected"]),
                "csi_available": "YES" if live_st["frames_received"] > 0 else "PENDING",
                "packet_rate_hz": live_st["recent_packet_rate_hz"],
                "packet_rate_status": "MEASURED" if live_st["recent_packet_rate_hz"] else "PENDING",
                "subcarrier_count": live_st["recent_subcarriers"],
                "subcarrier_status": "MEASURED" if live_st["recent_subcarriers"] else "PENDING",
                "phase_available": "PENDING",
                "aoa_supported": False,
                "baud_rate": baud_rate,
                "notes": [f"Serial port scan failed: {exc}"],
            }

        port_names = [p["device"] for p in detected_ports]
        if live_st["running"] and live_st["connected"]:
            return {
                "board": self.hw_cfg.get("board", "ESP32-S3-DevKitC-1"),
                "configured_port": configured_port,
                "available_ports": port_names,
                "port": live_st["port"],
                "connected": True,
                "csi_available": "YES" if live_st["frames_received"] > 0 else "PENDING",
                "packet_rate_hz": live_st["recent_packet_rate_hz"],
                "packet_rate_status": "MEASURED" if live_st["recent_packet_rate_hz"] else "PENDING",
                "subcarrier_count": live_st["recent_subcarriers"],
                "subcarrier_status": "MEASURED" if live_st["recent_subcarriers"] else "PENDING",
                "phase_available": "UNVERIFIED",
                "aoa_supported": False,
                "baud_rate": live_st["baud_rate"],
                "notes": [live_st["quality_note"]],
            }

        if probe_stream and (configured_port or port_names):
            hw = check_hardware_capabilities(
                port=configured_port or port_names[0],
                baud_rate=baud_rate,
                duration_seconds=1.5,
                port_lister=lambda: detected_ports,
            )
            payload = hw.model_dump(mode="json")
            payload["configured_port"] = configured_port
            return payload

        notes: list[str] = []
        if not port_names and configured_port is None:
            notes.append(
                "No USB serial COM ports detected. Connect ESP32-S3-DevKitC-1 and set WIFISENSE_SERIAL_PORT if needed."
            )
        elif configured_port and port_names and configured_port not in port_names:
            notes.append(
                f"Configured port {configured_port} was not found among detected ports: {', '.join(port_names)}."
            )
        elif port_names and configured_port is None:
            notes.append(
                f"Detected serial port(s): {', '.join(port_names)}. Verify which port is the ESP32-S3 before starting live monitoring."
            )
        else:
            notes.append("Serial port configured but live stream probe has not been started.")

        return {
            "board": self.hw_cfg.get("board", "ESP32-S3-DevKitC-1"),
            "configured_port": configured_port,
            "available_ports": port_names,
            "port": configured_port,
            "connected": False,
            "csi_available": "PENDING",
            "packet_rate_hz": None,
            "packet_rate_status": "PENDING",
            "subcarrier_count": None,
            "subcarrier_status": "PENDING",
            "phase_available": "PENDING",
            "aoa_supported": False,
            "baud_rate": baud_rate,
            "sample_count": 0,
            "notes": notes,
        }

    def _get_model_snapshot(self) -> tuple[Optional[TrainedBaselineModel], str]:
        with self._model_lock:
            return self.active_model, self.active_model_version

    def _build_session_context(
        self,
        *,
        session_id: str,
        source_type: DataSourceType,
        source_name: str,
        device_id: str,
        participant_id: Optional[str] = None,
        environment_id: Optional[str] = None,
    ) -> SessionVerificationContext:
        return SessionVerificationContext(
            session_id=session_id,
            source_type=source_type,
            source_name=source_name,
            device_id=device_id,
            participant_id=participant_id,
            environment_id=environment_id,
            is_replay=(source_type != DataSourceType.REAL),
            stage1=Stage1CandidateDetector(self.ver_cfg.stage1),
            stage2=Stage2Verifier(self.ver_cfg.stage2),
            decision_engine=DecisionEngine(self.ver_cfg.decision),
            alert_manager=AlertManager(self.alert_cfg),
        )

    def create_live_context(
        self,
        session_id: str,
        *,
        source_type: DataSourceType = DataSourceType.REAL,
        source_name: str = "esp32_s3_esp_csi",
        device_id: str = "esp32s3_rx_01",
        participant_id: Optional[str] = None,
        environment_id: Optional[str] = None,
    ) -> SessionVerificationContext:
        """Create and register a persistent verification context for one live session."""
        if source_type != DataSourceType.REAL:
            raise ValueError(
                f"Live verification context requires REAL source_type, got {source_type.value}."
            )
        with self._live_contexts_lock:
            existing = self._live_contexts.get(session_id)
            if existing is not None:
                if existing.closed:
                    raise ValueError(f"Live session '{session_id}' is already closed.")
                return existing
            ctx = self._build_session_context(
                session_id=session_id,
                source_type=source_type,
                source_name=source_name,
                device_id=device_id,
                participant_id=participant_id,
                environment_id=environment_id,
            )
            self._live_contexts[session_id] = ctx
            return ctx

    def get_live_context_summary(self, session_id: Optional[str] = None) -> dict[str, Any]:
        with self._live_contexts_lock:
            active_count = len(self._live_contexts)
            ctx = self._live_contexts.get(session_id) if session_id else None
        summary: dict[str, Any] = {"active_contexts": active_count}
        if ctx is not None:
            with ctx.lock:
                summary.update(
                    {
                        "session_id": ctx.session_id,
                        "source_type": ctx.source_type.value,
                        "stage2_tracking": ctx.stage2.is_tracking,
                        "total_frames": ctx.total_frames,
                        "total_windows": ctx.total_windows,
                        "alerts_raised_count": ctx.alerts_raised_count,
                        "out_of_order_frames_dropped": ctx.out_of_order_frames_dropped,
                        "duplicate_frames_dropped": ctx.duplicate_frames_dropped,
                        "disconnect_events": ctx.disconnect_events,
                    }
                )
        return summary

    def get_live_status(self) -> dict[str, Any]:
        st_dict = self.live_worker.status()
        st_dict["verification_context"] = self.get_live_context_summary(st_dict.get("session_id"))
        return st_dict

    def start_live_monitoring(
        self,
        port: Optional[str] = None,
        baud_rate: Optional[int] = None,
        actor: str = "operator",
    ) -> dict[str, Any]:
        target_port = (port or self.hw_cfg.get("serial_port") or "").strip()
        if not target_port:
            raise ValueError(
                "No serial port specified or configured in WIFISENSE_SERIAL_PORT."
            )
        target_baud = int(baud_rate or self.hw_cfg.get("baud_rate", 921600))
        sess_id = f"live_{uuid.uuid4().hex[:10]}"
        self.create_live_context(
            session_id=sess_id,
            source_type=DataSourceType.REAL,
            source_name="esp32_s3_esp_csi",
            device_id="esp32s3_rx_01",
        )
        try:
            st_dict = self.live_worker.start(
                port=target_port,
                baud_rate=target_baud,
                device_id="esp32s3_rx_01",
                session_id=sess_id,
            )
        except Exception:
            self.close_live_session(sess_id, actor=actor)
            raise
        self.repo.add_log(
            "live_monitoring_started",
            actor=actor,
            target=target_port,
            details={"baud_rate": target_baud, "session_id": st_dict["session_id"]},
        )
        st_dict["verification_context"] = self.get_live_context_summary(sess_id)
        return st_dict

    def stop_live_monitoring(self, actor: str = "operator") -> dict[str, Any]:
        sess_id = self.live_worker.status().get("session_id")
        st_dict = self.live_worker.stop()
        if not self.live_worker.is_running() and sess_id:
            self.close_live_session(sess_id, actor=actor)
        self.repo.add_log(
            "live_monitoring_stopped",
            actor=actor,
            target=st_dict.get("port") or "none",
            details={
                "session_id": sess_id,
                "state": st_dict.get("state"),
                "frames_received": st_dict.get("frames_received", 0),
            },
        )
        st_dict["verification_context"] = self.get_live_context_summary(sess_id)
        return st_dict

    def handle_live_disconnect(self, session_id: str) -> Optional[dict[str, Any]]:
        """Resolve any pending Stage 2 candidate as UNCERTAIN and drop stale carryover."""
        with self._live_contexts_lock:
            ctx = self._live_contexts.get(session_id)
        if ctx is None:
            return None
        with ctx.lock:
            ctx.disconnect_events += 1
            ctx.carryover_frames.clear()
            s2_res = ctx.stage2.handle_disconnect()
            if s2_res is None:
                return None
            self.repo.save_verification(
                session_id=ctx.session_id,
                candidate_window_id=s2_res.candidate_window_id,
                timestamp_utc=s2_res.resolved_at_utc.isoformat(),
                stage1_rule=ctx.active_stage1_rule,
                stage1_status="UNCERTAIN",
                stage2_status=s2_res.status,
                evidence=s2_res.evidence,
                detection_delay_seconds=s2_res.detection_delay_seconds,
                is_replay=ctx.is_replay,
            )
            return s2_res.model_dump(mode="json")

    def close_live_session(self, session_id: str, actor: str = "system") -> bool:
        """Resolve in-flight candidate, mark context closed, and release memory."""
        with self._live_contexts_lock:
            ctx = self._live_contexts.pop(session_id, None)
        if ctx is None:
            return False
        with ctx.lock:
            if ctx.closed:
                return False
            ctx.closed = True
            ctx.carryover_frames.clear()
            s2_res = ctx.stage2.handle_disconnect()
            if s2_res is not None:
                self.repo.save_verification(
                    session_id=ctx.session_id,
                    candidate_window_id=s2_res.candidate_window_id,
                    timestamp_utc=s2_res.resolved_at_utc.isoformat(),
                    stage1_rule=ctx.active_stage1_rule,
                    stage1_status="UNCERTAIN",
                    stage2_status=s2_res.status,
                    evidence=s2_res.evidence,
                    detection_delay_seconds=s2_res.detection_delay_seconds,
                    is_replay=ctx.is_replay,
                )
            total_frames = ctx.total_frames
            total_windows = ctx.total_windows
            alerts_raised = ctx.alerts_raised_count
        self.repo.add_log(
            "live_session_closed",
            actor=actor,
            target=session_id,
            details={
                "total_frames": total_frames,
                "total_windows": total_windows,
                "alerts_raised": alerts_raised,
            },
        )
        return True

    def _handle_live_disconnect_hook(self, session_id: str) -> None:
        self.handle_live_disconnect(session_id)

    def _handle_live_stop_hook(self, session_id: str) -> None:
        self.close_live_session(session_id, actor="live_worker")

    def _handle_live_batch(self, frames: list[CSIFrame], session_id: str) -> None:
        if not frames:
            return
        self.process_live_batch(session_id=session_id, frames=frames)

    def _evaluate_windows_with_context(
        self,
        *,
        ctx: SessionVerificationContext,
        windows: list[Any],
        feat_df: Any,
        active_model: Optional[TrainedBaselineModel],
        active_model_version: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, str]:
        """Run classifier + persistent Stage1/Stage2/Decision/AlertManager over ordered windows.

        Caller MUST hold `ctx.lock` when `ctx` is shared across batches.
        """
        pred_classes = ["unknown"] * len(feat_df)
        pred_confs = [0.0] * len(feat_df)
        avail_classes: list[str] = []
        classifier_note = "Signal-only mode (no fall_like class in active model)"
        if active_model is not None:
            try:
                preds, _, _, _ = active_model.predict_dataframe(feat_df)
                pred_classes = [p.predicted_label for p in preds]
                pred_confs = [p.max_confidence for p in preds]
                avail_classes = active_model.classes
                classifier_note = MODEL_VERIFICATION_LABEL
            except Exception as exc:  # noqa: BLE001
                classifier_note = f"Classifier skipped ({exc}); using signal_only Stage 1."

        active_rule = ctx.stage1.resolve_active_rule(avail_classes)
        ctx.active_stage1_rule = active_rule

        decisions_out: list[dict[str, Any]] = []
        alerts_raised: list[dict[str, Any]] = []

        for pos, (_, row) in enumerate(feat_df.iterrows()):
            win = windows[pos]
            win_id = f"{ctx.session_id}_w{ctx.window_seq:05d}"
            ctx.window_seq += 1
            ctx.total_windows += 1
            ctx.last_window_end_utc = win.end_time_utc

            s1_in = Stage1Input(
                window_id=win_id,
                timestamp_utc=win.end_time_utc,
                predicted_class=pred_classes[pos],
                calibrated_confidence=pred_confs[pos],
                available_classes=avail_classes,
                quality_score=float(row["quality_score"]),
                insufficient_quality=bool(row["insufficient_quality"]),
                peak_change_rate=float(row["peak_change_rate"]) if np.isfinite(row["peak_change_rate"]) else 0.0,
                post_to_pre_activity_ratio=(
                    float(row["post_to_pre_activity_ratio"])
                    if np.isfinite(row["post_to_pre_activity_ratio"])
                    else 1.0
                ),
                peak_to_post_energy_ratio=(
                    float(row["peak_to_post_energy_ratio"])
                    if np.isfinite(row["peak_to_post_energy_ratio"])
                    else 1.0
                ),
                mean_abs_diff=float(row["mean_abs_diff"]) if np.isfinite(row["mean_abs_diff"]) else 0.0,
            )
            s1_res = ctx.stage1.evaluate(s1_in)
            s2_res = ctx.stage2.step(s1_in, s1_res)
            dec = ctx.decision_engine.decide(
                s1_in,
                s1_res,
                stage2_result=s2_res,
                is_tracking=ctx.stage2.is_tracking,
            )

            self.repo.save_prediction(
                session_id=ctx.session_id,
                window_id=win_id,
                timestamp_utc=win.end_time_utc.isoformat(),
                model_version=active_model_version,
                source_type=ctx.source_type.value,
                predicted_activity=dec.predicted_activity,
                confidence_score=dec.confidence_score,
                confidence_category=dec.confidence_category.value,
                signal_quality=dec.signal_quality,
                insufficient_quality=bool(win.insufficient_quality),
                final_decision=dec.final_decision,
                is_replay=ctx.is_replay,
            )

            if s1_res.status != "NONE" or s2_res is not None:
                self.repo.save_verification(
                    session_id=ctx.session_id,
                    candidate_window_id=s2_res.candidate_window_id if s2_res else win_id,
                    timestamp_utc=win.end_time_utc.isoformat(),
                    stage1_rule=s1_res.active_rule,
                    stage1_status=s1_res.status,
                    stage2_status=s2_res.status if s2_res else None,
                    evidence=s2_res.evidence if s2_res else s1_res.evidence,
                    detection_delay_seconds=s2_res.detection_delay_seconds if s2_res else None,
                    is_replay=ctx.is_replay,
                )

            if s2_res is not None and s2_res.status == "VERIFIED_SUSPECTED":
                outcome = ctx.alert_manager.raise_alert(
                    event_timestamp_utc=s2_res.resolved_at_utc,
                    predicted_activity=dec.predicted_activity,
                    confidence_score=dec.confidence_score,
                    confidence_category=dec.confidence_category,
                    signal_quality=dec.signal_quality,
                    verification_evidence={
                        "stage1_rule": s1_res.active_rule,
                        "stage2": s2_res.evidence,
                    },
                    source_type=ctx.source_type,
                    model_version=active_model_version,
                )
                if outcome.raised and outcome.alert is not None:
                    al = outcome.alert
                    self.repo.save_alert(
                        alert_id=al.alert_id,
                        session_id=ctx.session_id,
                        created_at_utc=al.created_at_utc.isoformat(),
                        alert_text=al.alert_text,
                        predicted_activity=al.predicted_activity,
                        confidence_score=al.confidence_score,
                        confidence_category=al.confidence_category.value,
                        signal_quality=al.signal_quality,
                        verification_evidence=al.verification_evidence,
                        source_type=ctx.source_type.value,
                        is_replay=ctx.is_replay,
                        model_version=active_model_version,
                        stage1_rule=s1_res.active_rule,
                        external_notification_status=al.external_notification_status.value,
                    )
                    ev = self.emergency_repo.create_emergency_event(
                        alert_id=al.alert_id,
                        session_id=ctx.session_id,
                        participant_id=ctx.participant_id,
                        environment_id=ctx.environment_id,
                        source_type=ctx.source_type.value,
                        is_replay=ctx.is_replay,
                        ai_verification_status="VERIFIED_SUSPECTED",
                        person_timeout_seconds=self.person_response_timeout_seconds,
                        created_at_utc=al.created_at_utc,
                    )
                    if ctx.is_replay or ctx.source_type != DataSourceType.REAL:
                        # Explicitly record replay skip without touching SMTP.
                        self.emergency_repo.create_notification_log(
                            idempotency_key=f"{ev['event_id']}:replay_blocked:possible_fall",
                            event_id=ev["event_id"],
                            alert_id=al.alert_id,
                            guardian_id=None,
                            channel="email_smtp",
                            recipient_masked="none",
                            trigger_reason="possible_fall",
                            status="skipped_replay",
                            source_type=ctx.source_type.value,
                            is_replay=True,
                            provider_response="Blocked: SIMULATED and PUBLIC DATASET replays never trigger real notifications.",
                        )
                    else:
                        self.notify_guardians_for_event(
                            ev["event_id"],
                            trigger_reason="possible_fall",
                            actor="ai_pipeline",
                        )
                    ctx.alerts_raised_count += 1
                    al_dump = al.model_dump(mode="json")
                    al_dump["event_id"] = ev["event_id"]
                    alerts_raised.append(al_dump)

            dec_dict = dec.model_dump(mode="json")
            ctx.recent_decisions.append(dec_dict)
            decisions_out.append(dec_dict)

        return decisions_out, alerts_raised, active_rule, classifier_note

    def process_live_batch(
        self,
        session_id: str,
        frames: list[CSIFrame],
    ) -> Optional[dict[str, Any]]:
        """Process one batch of REAL frames using the session's persistent verification context.

        Maintains Stage 1, Stage 2, cooldown, duplicate suppression, baseline
        normalization, and strict timestamp ordering across batches.
        """
        if not frames:
            return None

        ctx = self.create_live_context(session_id=session_id, source_type=DataSourceType.REAL)
        active_model, active_model_version = self._get_model_snapshot()

        with ctx.lock:
            if ctx.closed:
                return None

            # Strict provenance isolation: reject non-REAL frames before touching state.
            for fr in frames:
                if fr.source_type != ctx.source_type:
                    raise ValueError(
                        f"Mixed source_type rejected in live session '{session_id}': "
                        f"expected {ctx.source_type.value}, got {fr.source_type.value}."
                    )

            # Stable chronological sort + monotonic filtering across batches.
            ordered = sorted(frames, key=lambda fr: (fr.timestamp_utc, fr.seq_id))
            accepted: list[CSIFrame] = []
            for fr in ordered:
                if ctx.last_frame_utc is not None:
                    if fr.timestamp_utc < ctx.last_frame_utc:
                        ctx.out_of_order_frames_dropped += 1
                        continue
                    if (
                        fr.timestamp_utc == ctx.last_frame_utc
                        and ctx.last_frame_seq_id is not None
                        and fr.seq_id == ctx.last_frame_seq_id
                    ):
                        ctx.duplicate_frames_dropped += 1
                        continue
                ctx.last_frame_utc = fr.timestamp_utc
                ctx.last_frame_seq_id = fr.seq_id
                accepted.append(fr)

            if not accepted:
                return None

            if ctx.started_at_utc is None:
                ctx.started_at_utc = accepted[0].timestamp_utc
            ctx.total_frames += len(accepted)

            combined = list(ctx.carryover_frames) + accepted

            # Preserve initial session baseline across batches so normalization does not drift.
            use_train_stats = ctx.baseline_norm_stats
            pre_cfg = self.pre_cfg
            if use_train_stats is not None:
                width = len(accepted[0].amplitudes)
                if len(use_train_stats.mean) == width or pre_cfg.subcarrier_selection_enabled:
                    pre_cfg = pre_cfg.model_copy(update={"normalization_mode": "train_fit"})
                else:
                    use_train_stats = None

            preproc = CSIPreprocessor(pre_cfg)
            sess = preproc.process(
                combined,
                session_id=ctx.session_id,
                participant_id=ctx.participant_id,
                environment_id=ctx.environment_id,
                train_stats=use_train_stats,
            )

            if ctx.baseline_norm_stats is None and sess.normalization_stats is not None:
                if self.pre_cfg.normalization_mode == "session_baseline":
                    ctx.baseline_norm_stats = sess.normalization_stats

            # Keep trailing window_seconds of raw frames as carryover for boundary continuity.
            max_carryover = max(
                10,
                int(round((self.pre_cfg.window_seconds + 0.25) * self.pre_cfg.target_rate_hz)),
            )
            ctx.carryover_frames = combined[-max_carryover:]

            # Ensure session row exists/updates non-destructively (never DELETE CASCADE).
            self.repo.upsert_live_session(
                session_id=ctx.session_id,
                source_type=ctx.source_type.value,
                source_name=ctx.source_name,
                device_id=ctx.device_id,
                participant_id=ctx.participant_id,
                environment_id=ctx.environment_id,
                receiver_placement="desk",
                data_path=None,
                total_frame_count=ctx.total_frames,
                validation_passed=True,
                is_replay=False,
                started_at_utc=ctx.started_at_utc.isoformat(),
                ended_at_utc=ctx.last_frame_utc.isoformat(),
            )

            # Filter out windows already evaluated in earlier batches.
            new_windows = [
                w
                for w in sess.windows
                if ctx.last_window_end_utc is None or w.end_time_utc > ctx.last_window_end_utc
            ]
            if not new_windows:
                return None

            extractor = CSIFeatureExtractor(self.feat_cfg)
            feat_df, ext_report = extractor.extract_table(new_windows)
            if feat_df.empty:
                return None

            decisions_out, alerts_raised, active_rule, classifier_note = (
                self._evaluate_windows_with_context(
                    ctx=ctx,
                    windows=new_windows,
                    feat_df=feat_df,
                    active_model=active_model,
                    active_model_version=active_model_version,
                )
            )

            # Append bounded rolling trace points relative to session start.
            stride = max(1, len(sess.timestamps_utc) // 80)
            t0 = ctx.started_at_utc
            last_trace_t = ctx.trace_timestamps_s[-1] if ctx.trace_timestamps_s else -1.0
            for idx in range(0, len(sess.timestamps_utc), stride):
                rel_t = round((sess.timestamps_utc[idx] - t0).total_seconds(), 3)
                if rel_t <= last_trace_t:
                    continue
                ctx.trace_timestamps_s.append(rel_t)
                raw_v = sess.raw_aligned[idx, 0]
                proc_v = sess.processed[idx, 0]
                ctx.trace_raw_sub0.append(float(raw_v) if np.isfinite(raw_v) else None)
                ctx.trace_proc_sub0.append(float(proc_v) if np.isfinite(proc_v) else None)
                last_trace_t = rel_t

            live_snap = {
                "session_id": ctx.session_id,
                "source_type": ctx.source_type.value,
                "source_name": ctx.source_name,
                "is_replay": False,
                "model_version": active_model_version,
                "model_label": MODEL_VERIFICATION_LABEL,
                "classifier_note": classifier_note,
                "active_stage1_rule": active_rule,
                "stage1_rule_note": CLASSIFIER_RULE_UNTESTED_NOTE,
                "confidence_disclaimer": CONFIDENCE_DISCLAIMER,
                "timestamps_s": list(ctx.trace_timestamps_s),
                "raw_sub0": list(ctx.trace_raw_sub0),
                "proc_sub0": list(ctx.trace_proc_sub0),
                "decisions": list(ctx.recent_decisions),
                "batch_decisions": decisions_out,
                "alerts_raised": alerts_raised,
                "stage2_tracking": ctx.stage2.is_tracking,
                "extraction_ms_per_window": ext_report.ms_per_window,
            }
            with self._snapshot_lock:
                self.latest_live_snapshot = live_snap
            return live_snap

    # --- Stages 5–7: Person Safety Confirmation, Guardians & SMTP Notifications ---
    def _format_consented_notification_location(
        self,
        *,
        participant_id: Optional[str],
        actor: str,
    ) -> tuple[bool, Optional[str]]:
        """Resolve minimum-precision consented location summary for REAL authorized guardian alerts."""
        loc = self.loc_repo.get_latest_consented_location(
            participant_id,
            stale_threshold_seconds=self.location_stale_seconds,
            actor=actor,
        )
        if loc is None:
            return False, None

        parts: list[str] = []
        room_label = loc.get("environment_name") or loc.get("environment_id")
        if room_label:
            parts.append(f"Room: {room_label}")
        if loc.get("notes"):
            parts.append(f"Address/Note: {loc['notes']}")
        if (
            self.location_notify_include_coords
            and loc.get("location_type") == "gps"
            and loc.get("latitude") is not None
            and loc.get("longitude") is not None
        ):
            prec = int(self.location_notify_precision_decimals)
            lat_r = round(float(loc["latitude"]), prec)
            lon_r = round(float(loc["longitude"]), prec)
            parts.append(f"Approx coords ({prec}dp): {lat_r}, {lon_r}")
        if loc.get("is_stale"):
            parts.append(f"STALE (age {loc.get('age_seconds')}s)")
        if not parts:
            parts.append(f"Source: {loc.get('location_type', 'consented')}")
        return True, " | ".join(parts)

    def notify_guardians_for_event(
        self,
        event_id: str,
        *,
        trigger_reason: str,
        actor: str = "system",
    ) -> dict[str, Any]:
        """Dispatch SMTP emails for REAL non-replay events only, with idempotency & audit logs."""
        ev = self.emergency_repo.get_emergency_event(event_id)
        if ev is None:
            raise KeyError(f"Emergency event not found: {event_id}")

        # Hard guarantee: demo mode AND SIMULATED/PUBLIC replays NEVER send external notifications!
        if self.demo_mode or ev["is_replay"] or ev["source_type"] != DataSourceType.REAL.value:
            row, _ = self.emergency_repo.create_notification_log(
                idempotency_key=f"{event_id}:replay_blocked:{trigger_reason}",
                event_id=event_id,
                alert_id=ev["alert_id"],
                guardian_id=None,
                channel="email_smtp",
                recipient_masked="none",
                trigger_reason=trigger_reason,
                status="skipped_replay",
                source_type=ev["source_type"],
                is_replay=True,
                provider_response="Blocked: SIMULATED and PUBLIC DATASET replays never trigger real notifications.",
            )
            self.repo.add_log(
                "notification_blocked_replay",
                actor=actor,
                target=event_id,
                details={"source_type": ev["source_type"], "trigger_reason": trigger_reason},
            )
            return {"sent": 0, "failed": 0, "skipped_replay": True, "logs": [row]}

        guardians = self.emergency_repo.get_active_guardians_for_event(ev.get("participant_id"))
        if not guardians:
            row, _ = self.emergency_repo.create_notification_log(
                idempotency_key=f"{event_id}:no_guardian:{trigger_reason}",
                event_id=event_id,
                alert_id=ev["alert_id"],
                guardian_id=None,
                channel="email_smtp",
                recipient_masked="none",
                trigger_reason=trigger_reason,
                status="skipped_unconfigured",
                source_type=ev["source_type"],
                is_replay=False,
                error_message="No active guardian registered for this person.",
            )
            return {"sent": 0, "failed": 0, "skipped_replay": False, "logs": [row]}

        sent_count = 0
        failed_count = 0
        logs_out: list[dict[str, Any]] = []
        pref_map = {
            "possible_fall": "notify_on_possible_fall",
            "person_needs_help": "notify_on_needs_help",
            "person_unresponsive": "notify_on_unresponsive",
            "manual_test": None,
        }
        pref_col = pref_map.get(trigger_reason)

        for g in guardians:
            if pref_col is not None and not int(g.get(pref_col, 0)):
                continue
            gid = g["guardian_id"]
            masked_to = mask_email(g.get("email"))
            channel = str(g.get("preferred_channel") or "email")
            idem = f"{event_id}:{gid}:{trigger_reason}"

            if not int(g.get("is_verified", 0)):
                row, _ = self.emergency_repo.create_notification_log(
                    idempotency_key=idem,
                    event_id=event_id,
                    alert_id=ev["alert_id"],
                    guardian_id=gid,
                    channel=channel,
                    recipient_masked=masked_to,
                    trigger_reason=trigger_reason,
                    status="skipped_unverified",
                    source_type=ev["source_type"],
                    is_replay=False,
                    error_message="Guardian contact details have not been verified yet.",
                )
                logs_out.append(row)
                continue

            if channel != "email":
                row, _ = self.emergency_repo.create_notification_log(
                    idempotency_key=idem,
                    event_id=event_id,
                    alert_id=ev["alert_id"],
                    guardian_id=gid,
                    channel=channel,
                    recipient_masked=masked_to,
                    trigger_reason=trigger_reason,
                    status="skipped_unconfigured",
                    source_type=ev["source_type"],
                    is_replay=False,
                    error_message=f"Channel '{channel}' is not implemented yet; only email SMTP is supported.",
                )
                logs_out.append(row)
                continue

            log_row, created = self.emergency_repo.create_notification_log(
                idempotency_key=idem,
                event_id=event_id,
                alert_id=ev["alert_id"],
                guardian_id=gid,
                channel="email_smtp",
                recipient_masked=masked_to,
                trigger_reason=trigger_reason,
                status="pending",
                source_type=ev["source_type"],
                is_replay=False,
            )
            if not created:
                logs_out.append(log_row)
                continue

            raw_email = self.emergency_repo.get_guardian_raw_email(gid) or ""
            raw_tok, _, _ = self.emergency_repo.create_guardian_response_token(
                event_id=event_id,
                guardian_id=gid,
                ttl_minutes=self.guardian_link_ttl_minutes,
            )
            response_url = f"{self.public_dashboard_url}/?guardian_token={raw_tok}"
            include_loc, loc_text = self._format_consented_notification_location(
                participant_id=ev.get("participant_id"),
                actor=actor,
            )
            subj, body = build_guardian_alert_email(
                event_id=event_id,
                participant_id=ev.get("participant_id"),
                room_name=ev.get("room_name") or "Unknown location",
                source_type=ev["source_type"],
                ai_verification_status=ev["ai_verification_status"],
                person_response_status=ev["person_response_status"],
                created_at_utc=ev["created_at_utc"],
                response_url=response_url,
                trigger_reason=trigger_reason,
                include_location=include_loc,
                location_text=loc_text,
            )
            self.emergency_repo.update_notification_log(
                log_row["notification_id"], status="sending", attempt_count=0
            )
            res = self.notifier.send_email(to_email=raw_email, subject=subj, body_text=body)
            updated = self.emergency_repo.update_notification_log(
                log_row["notification_id"],
                status=res.status,
                attempt_count=res.attempts,
                error_message=res.error_message,
                provider_response=res.provider_response,
            )
            if res.status == "sent":
                sent_count += 1
            elif res.status == "failed":
                failed_count += 1
            logs_out.append(updated)

        if sent_count > 0:
            self.emergency_repo.mark_event_notified(
                event_id, guardian_timeout_seconds=self.guardian_response_timeout_seconds
            )
        self.repo.add_log(
            "guardian_notification_dispatch",
            actor=actor,
            target=event_id,
            details={
                "trigger_reason": trigger_reason,
                "sent": sent_count,
                "failed": failed_count,
                "total_records": len(logs_out),
            },
        )
        return {
            "sent": sent_count,
            "failed": failed_count,
            "skipped_replay": False,
            "logs": logs_out,
        }

    def process_person_timeouts(self, actor: str = "system") -> list[dict[str, Any]]:
        """Expire overdue pending confirmations to 'unresponsive' and notify guardians (REAL only)."""
        expired = self.emergency_repo.expire_overdue_person_confirmations()
        for ev in expired:
            self.notify_guardians_for_event(
                ev["event_id"], trigger_reason="person_unresponsive", actor=actor
            )
        return expired

    def submit_person_response(
        self,
        *,
        event_id: str,
        response: str,
        actor: str,
        channel: str = "dashboard_button",
        notes: Optional[str] = None,
    ) -> dict[str, Any]:
        ev = self.emergency_repo.record_person_response(
            event_id=event_id,
            response=response,
            actor=actor,
            channel=channel,
            notes=notes,
        )
        notify_result: Optional[dict[str, Any]] = None
        if response == "needs_help":
            notify_result = self.notify_guardians_for_event(
                event_id, trigger_reason="person_needs_help", actor=actor
            )
            ev = self.emergency_repo.get_emergency_event(event_id) or ev
        return {"event": ev, "notification": notify_result}

    def generate_guardian_link(
        self, *, event_id: str, guardian_id: str, actor: str = "admin"
    ) -> dict[str, Any]:
        ev = self.emergency_repo.get_emergency_event(event_id)
        if ev is None:
            raise KeyError(f"Emergency event not found: {event_id}")
        g = self.emergency_repo.get_guardian(guardian_id)
        if g is None:
            raise KeyError(f"Guardian not found: {guardian_id}")
        raw_tok, token_id, exp_iso = self.emergency_repo.create_guardian_response_token(
            event_id=event_id,
            guardian_id=guardian_id,
            ttl_minutes=self.guardian_link_ttl_minutes,
        )
        self.repo.add_log(
            "guardian_link_generated",
            actor=actor,
            target=event_id,
            details={"guardian_id": guardian_id, "token_id": token_id, "expires_at_utc": exp_iso},
        )
        return {
            "token_id": token_id,
            "event_id": event_id,
            "guardian_id": guardian_id,
            "expires_at_utc": exp_iso,
            "token": raw_tok,
            "response_url": f"{self.public_dashboard_url}/?guardian_token={raw_tok}",
        }

    def get_guardian_event_by_token(self, raw_token: str) -> dict[str, Any]:
        tok = self.emergency_repo.lookup_valid_guardian_token(raw_token)
        ev = self.emergency_repo.get_emergency_event(tok["event_id"])
        if ev is None:
            raise ValueError("Associated emergency event no longer exists.")
        g = self.emergency_repo.get_guardian(tok["guardian_id"], redact_pii=True)
        return {
            "event": ev,
            "guardian": {
                "guardian_id": tok["guardian_id"],
                "full_name": g["full_name"] if g else "Authorized Guardian",
                "relationship": g["relationship"] if g else "guardian",
            },
            "expires_at_utc": tok["expires_at_utc"],
            "guardian_responses": self.emergency_repo.list_guardian_responses(ev["event_id"]),
            "hospital_disclaimer": (
                "No automated hospital or ambulance dispatch integration is active. "
                "Contact local emergency services or your chosen hospital directly if urgent help is needed."
            ),
        }

    def submit_guardian_response_by_token(
        self,
        *,
        raw_token: str,
        action: str,
        person_contacted: Optional[bool] = None,
        person_safety_verified: Optional[bool] = None,
        assistance_still_required: Optional[bool] = None,
        hospital_name: Optional[str] = None,
        hospital_address: Optional[str] = None,
        hospital_contact: Optional[str] = None,
        hospital_location_note: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict[str, Any]:
        tok = self.emergency_repo.lookup_valid_guardian_token(raw_token)
        g = self.emergency_repo.get_guardian(tok["guardian_id"], redact_pii=True)
        label = g["full_name"] if g else tok["guardian_id"]
        return self.emergency_repo.record_guardian_response(
            event_id=tok["event_id"],
            guardian_id=tok["guardian_id"],
            guardian_label=label,
            action=action,
            person_contacted=person_contacted,
            person_safety_verified=person_safety_verified,
            assistance_still_required=assistance_still_required,
            hospital_name=hospital_name,
            hospital_address=hospital_address,
            hospital_contact=hospital_contact,
            hospital_location_note=hospital_location_note,
            notes=notes,
            token_id=tok["token_id"],
            actor=f"guardian_link:{tok['guardian_id']}",
        )

    def get_overview(self) -> dict[str, Any]:
        self.process_person_timeouts(actor="overview_check")
        hw_dict = self.get_hardware_status(probe_stream=False)
        live_st = self.get_live_status()
        stats = self.repo.count_alert_stats()
        active_rule, rule_note = self._resolve_stage1_rule()
        alerts = self.repo.list_alerts(limit=1)
        latest_event = alerts[0] if alerts else None
        em_events = self.emergency_repo.list_emergency_events(limit=50)
        pending_confirmations = sum(
            1 for e in em_events if e["person_response_status"] == "pending"
        )
        unresolved_emergencies = sum(
            1 for e in em_events if e["resolution_status"] == "unresolved_emergency"
        )

        with self._snapshot_lock:
            snap = self.latest_live_snapshot
        current_activity = "no data"
        if snap and snap.get("decisions"):
            last_dec = snap["decisions"][-1]
            current_activity = last_dec["predicted_activity"]

        return {
            "system_status": "running",
            "demo_mode": self.demo_mode,
            "demo_banner": DEMO_BANNER_TEXT if self.demo_mode else None,
            "signal_only_mode": self.active_model is None,
            "mode": "demo_simulated" if self.demo_mode else ("live_serial" if (hw_dict["connected"] or live_st["running"]) else "offline_replay"),
            "disclaimer": (
                DEMO_BANNER_TEXT
                if self.demo_mode
                else "Research prototype only. Suspected falls require human check. Not a medical or emergency device."
            ),
            "receiver": hw_dict,
            "live_status": live_st,
            "active_model": {
                "version": self.active_model_version,
                "model_name": self.active_model.model_name if self.active_model else "no data",
                "classes": self.active_model.classes if self.active_model else [],
                "honesty_label": MODEL_VERIFICATION_LABEL,
                "status": self.model_status,
            },
            "model_status": self.model_status,
            "model_diagnostics": self.model_diagnostics,
            "stage1_rule": active_rule,
            "stage1_rule_note": rule_note,
            "current_activity": current_activity,
            "latest_event": latest_event,
            "alert_stats": stats,
            "notification_channel": self.notifier.config.public_status(),
            "emergency_summary": {
                "total_events": len(em_events),
                "pending_person_confirmations": pending_confirmations,
                "unresolved_emergencies": unresolved_emergencies,
                "person_response_timeout_seconds": self.person_response_timeout_seconds,
                "guardian_response_timeout_seconds": self.guardian_response_timeout_seconds,
            },
        }

    def run_replay_pipeline(
        self,
        frames: list[CSIFrame],
        session_id: str,
        source_type: DataSourceType,
        source_name: str,
        device_id: str,
        participant_id: Optional[str] = None,
        environment_id: Optional[str] = None,
        data_path: Optional[str] = None,
        actor: str = "operator",
    ) -> dict[str, Any]:
        """Run an isolated replay session (ephemeral verification context, never mixed with live)."""
        is_replay = source_type != DataSourceType.REAL
        ordered_frames = sorted(frames, key=lambda fr: (fr.timestamp_utc, fr.seq_id))
        preproc = CSIPreprocessor(self.pre_cfg)
        extractor = CSIFeatureExtractor(self.feat_cfg)

        sess = preproc.process(
            ordered_frames,
            session_id=session_id,
            participant_id=participant_id,
            environment_id=environment_id,
        )
        feat_df, ext_report = extractor.extract_table(sess.windows)
        if feat_df.empty:
            raise ValueError(f"Replay {session_id} produced zero sliding windows.")

        self.repo.save_session(
            session_id=session_id,
            source_type=source_type.value,
            source_name=source_name,
            device_id=device_id,
            participant_id=participant_id,
            environment_id=environment_id,
            receiver_placement="replay_offline" if is_replay else "desk",
            data_path=data_path,
            frame_count=len(ordered_frames),
            validation_passed=True,
            is_replay=is_replay,
            started_at_utc=ordered_frames[0].timestamp_utc.isoformat(),
            ended_at_utc=ordered_frames[-1].timestamp_utc.isoformat(),
        )

        # Fresh, isolated verification context strictly scoped to this replay session.
        ctx = self._build_session_context(
            session_id=session_id,
            source_type=source_type,
            source_name=source_name,
            device_id=device_id,
            participant_id=participant_id,
            environment_id=environment_id,
        )
        active_model, active_model_version = self._get_model_snapshot()
        decisions_out, alerts_raised, active_rule, classifier_note = (
            self._evaluate_windows_with_context(
                ctx=ctx,
                windows=sess.windows,
                feat_df=feat_df,
                active_model=active_model,
                active_model_version=active_model_version,
            )
        )

        # Keep bounded UI trace (<= 600 points) for the Live page Plotly view
        stride = max(1, len(sess.timestamps_utc) // 600)
        t0 = sess.timestamps_utc[0]
        live_snap = {
            "session_id": session_id,
            "source_type": source_type.value,
            "source_name": source_name,
            "is_replay": is_replay,
            "model_version": active_model_version,
            "model_label": MODEL_VERIFICATION_LABEL,
            "classifier_note": classifier_note,
            "active_stage1_rule": active_rule,
            "stage1_rule_note": CLASSIFIER_RULE_UNTESTED_NOTE,
            "confidence_disclaimer": CONFIDENCE_DISCLAIMER,
            "timestamps_s": [
                round((ts - t0).total_seconds(), 3) for ts in sess.timestamps_utc[::stride]
            ],
            "raw_sub0": [
                float(x) if np.isfinite(x) else None for x in sess.raw_aligned[::stride, 0]
            ],
            "proc_sub0": [
                float(x) if np.isfinite(x) else None for x in sess.processed[::stride, 0]
            ],
            "decisions": decisions_out,
            "alerts_raised": alerts_raised,
            "extraction_ms_per_window": ext_report.ms_per_window,
        }
        with self._snapshot_lock:
            self.latest_live_snapshot = live_snap
        self.repo.add_log(
            "replay_completed",
            actor=actor,
            target=session_id,
            details={
                "source_type": source_type.value,
                "windows": len(decisions_out),
                "alerts_raised": len(alerts_raised),
            },
        )
        return live_snap

    def replay_simulated_demo(
        self, seed: int = 101, duration_seconds: float = 45.0, actor: str = "operator"
    ) -> dict[str, Any]:
        """Run a short SIMULATED stream containing a scripted fall-like event for E2E replay."""
        frames, _ = generate_continuous_stream(
            seed=seed, duration_seconds=duration_seconds, sample_rate_hz=self.pre_cfg.target_rate_hz
        )
        sess_id = f"sim_replay_{uuid.uuid4().hex[:8]}"
        # Persist simulated frames cleanly inside datasets_dir (temp dir in demo mode)
        out_path = self.datasets_dir / "recordings" / f"{sess_id}.jsonl"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            for fr in frames:
                fh.write(fr.model_dump_json() + "\n")
        return self.run_replay_pipeline(
            frames=frames,
            session_id=sess_id,
            source_type=DataSourceType.SIMULATED,
            source_name="continuous_ablation_sim",
            device_id="sim_rx_01",
            participant_id="DEMO_RESIDENT_01" if self.demo_mode else "P_SIM_01",
            environment_id="demo_room_01" if self.demo_mode else "sim_room_01",
            data_path=str(out_path),
            actor=actor,
        )

    def replay_file(
        self,
        file_path: str | Path,
        source_type: Optional[DataSourceType] = None,
        max_frames: int = 3600,
        actor: str = "operator",
    ) -> dict[str, Any]:
        """Replay a recording from disk through the full FastAPI pipeline."""
        path = Path(file_path)
        adapter = FilePlaybackAdapter(
            file_path=path,
            source_type=source_type,
            assumed_rate_hz=self.pre_cfg.target_rate_hz,
            strict=False,
        )
        with adapter:
            frames = list(adapter.iter_frames(max_frames=max_frames))
        if not frames:
            raise ValueError(f"No valid CSI frames loaded from {path}.")
        resolved_source = frames[0].source_type
        sess_id = f"replay_{path.stem}_{uuid.uuid4().hex[:6]}"
        return self.run_replay_pipeline(
            frames=frames,
            session_id=sess_id,
            source_type=resolved_source,
            source_name=frames[0].source_name,
            device_id="playback_rx_01",
            data_path=str(path),
            actor=actor,
        )

    def replay_uploaded_demo_csv(
        self,
        *,
        original_filename: str,
        content: bytes,
        max_frames: int = 3600,
        actor: str = "reviewer",
    ) -> dict[str, Any]:
        """Validate an uploaded .csv in memory/temp dir and replay it strictly as SIMULATED."""
        if not original_filename or ".." in original_filename or "/" in original_filename or "\\" in original_filename:
            raise ValueError("Invalid filename (path traversal characters not allowed).")
        suffix = Path(original_filename).suffix.lower()
        if suffix in {".pkl", ".pickle"}:
            raise ValueError("Refusing untrusted pickle upload (.pkl/.pickle forbidden).")
        if suffix != ".csv":
            raise ValueError("Only .csv files are supported for live demo upload.")
        if len(content) == 0:
            raise ValueError("Uploaded CSV file is empty.")
        if len(content) > MAX_UI_FILE_BYTES:
            raise ValueError(f"Upload exceeds 20 MB limit ({len(content)} bytes).")
        if b"\x00" in content:
            raise ValueError("Binary/null bytes are not allowed in CSV uploads.")

        bounded_frames = max(10, min(int(max_frames), 3600))
        with tempfile.TemporaryDirectory(prefix="wifisense_demo_csv_") as tmpdir:
            tmp_path = Path(tmpdir) / f"demo_upload_{uuid.uuid4().hex}.csv"
            tmp_path.write_bytes(content)
            adapter = FilePlaybackAdapter(
                file_path=tmp_path,
                source_type=DataSourceType.SIMULATED,
                source_name="uploaded_demo_csv",
                device_id="sim_rx_01",
                assumed_rate_hz=self.pre_cfg.target_rate_hz,
                strict=True,
            )
            try:
                with adapter:
                    frames = list(adapter.iter_frames(max_frames=bounded_frames))
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"Uploaded CSV could not be parsed as CSI frames: {exc}") from exc

        if not frames or any(not f.amplitudes for f in frames):
            raise ValueError("Uploaded CSV contains no valid CSI frames.")

        # Always enforce SIMULATED provenance regardless of any source_type column in the CSV.
        forced_frames = [
            fr.model_copy(update={"source_type": DataSourceType.SIMULATED}) for fr in frames
        ]
        sess_id = f"csv_demo_{uuid.uuid4().hex[:8]}"
        return self.run_replay_pipeline(
            frames=forced_frames,
            session_id=sess_id,
            source_type=DataSourceType.SIMULATED,
            source_name="uploaded_demo_csv",
            device_id="sim_rx_01",
            participant_id="DEMO_RESIDENT_01" if self.demo_mode else "P_SIM_01",
            environment_id="demo_room_01" if self.demo_mode else "sim_room_01",
            data_path=None,
            actor=actor,
        )

    def list_datasets(self) -> list[dict[str, Any]]:
        """List stored DB sessions plus raw/recording/upload files with >20 MB guard flags."""
        files: list[dict[str, Any]] = []
        for sub, is_ignored in (("recordings", True), ("uploads", True), ("raw", True)):
            root = self.datasets_dir / sub
            if not root.exists():
                continue
            for p in sorted(root.rglob("*")):
                if p.is_file() and p.suffix.lower() in {".jsonl", ".csv", ".zip", ".data"}:
                    sz = p.stat().st_size
                    files.append(
                        {
                            "path": str(p),
                            "name": p.name,
                            "category": sub,
                            "size_bytes": sz,
                            "size_mb": round(sz / (1024 * 1024), 2),
                            "git_ignored": is_ignored,
                            "exceeds_20mb_limit": sz > MAX_UI_FILE_BYTES,
                            "renderable_in_ui": sz <= MAX_UI_FILE_BYTES,
                        }
                    )
        return files

    def save_validated_upload(
        self,
        original_filename: str,
        content: bytes,
        source_type: DataSourceType,
        actor: str = "admin",
    ) -> dict[str, Any]:
        """Validate extension, traversal, size, and CSI content; store under generated UUID name."""
        if not original_filename or ".." in original_filename or "/" in original_filename or "\\" in original_filename:
            raise ValueError("Invalid filename (path traversal characters not allowed).")
        suffix = Path(original_filename).suffix.lower()
        if suffix in {".pkl", ".pickle"}:
            raise ValueError("Refusing untrusted pickle upload (.pkl/.pickle forbidden).")
        if suffix not in {".csv", ".jsonl"}:
            raise ValueError("Only .csv and .jsonl dataset uploads are supported.")
        if len(content) == 0:
            raise ValueError("Uploaded file is empty.")
        if len(content) > MAX_UI_FILE_BYTES:
            raise ValueError(f"Upload exceeds 20 MB limit ({len(content)} bytes).")

        uploads_dir = (self.datasets_dir / "uploads").resolve()
        uploads_dir.mkdir(parents=True, exist_ok=True)
        generated_name = f"upload_{uuid.uuid4().hex}{suffix}"
        dest = uploads_dir / generated_name
        dest.write_bytes(content)

        # Content validation: verify file actually parses as valid CSI frames.
        try:
            adapter = FilePlaybackAdapter(
                file_path=dest,
                source_type=source_type,
                assumed_rate_hz=self.pre_cfg.target_rate_hz,
                strict=True,
            )
            with adapter:
                sample_frames = list(adapter.iter_frames(max_frames=10))
            if not sample_frames or any(not f.amplitudes for f in sample_frames):
                raise ValueError("Uploaded file contains no valid CSI frames.")
        except Exception as exc:  # noqa: BLE001
            dest.unlink(missing_ok=True)
            raise ValueError(f"Uploaded content failed CSI validation: {exc}") from exc

        self.repo.add_log(
            "dataset_uploaded",
            actor=actor,
            target=generated_name,
            details={
                "source_type": source_type.value,
                "size_bytes": len(content),
                "sample_frames_checked": len(sample_frames),
            },
        )
        return {
            "generated_filename": generated_name,
            "path": str(dest),
            "source_type": source_type.value,
            "size_bytes": len(content),
            "frames_validated": len(sample_frames),
        }

    def purge_retention(self, retention_days: Optional[int] = None, dry_run: bool = True, actor: str = "admin") -> dict[str, Any]:
        days = retention_days if retention_days is not None else self.retention_days
        if days < 1:
            raise ValueError("retention_days must be >= 1.")
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        managed = (self.datasets_dir / "recordings", self.datasets_dir / "uploads")
        return self.repo.purge_expired_sessions(
            cutoff_utc_iso=cutoff,
            managed_dirs=managed,
            dry_run=dry_run,
            actor=actor,
        )

    def delete_participant(self, participant_id: str, actor: str = "admin") -> dict[str, Any]:
        managed = (self.datasets_dir / "recordings", self.datasets_dir / "uploads")
        return self.repo.delete_participant_data(
            participant_id=participant_id,
            managed_dirs=managed,
            actor=actor,
        )

    def preview_dataset_file(self, file_path: str | Path, max_rows: int = 200) -> dict[str, Any]:
        """Return bounded preview rows; refuse rendering files > 20 MB."""
        path = Path(file_path).resolve()
        root = self.datasets_dir.resolve()
        if root not in path.parents:
            raise ValueError("Access denied: file path must be inside datasets/ directory.")
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        sz = path.stat().st_size
        if sz > MAX_UI_FILE_BYTES:
            raise ValueError(
                f"Refusing to render {path.name} ({sz / (1024 * 1024):.2f} MB > 20 MB limit) in UI. "
                "Use bounded replay instead."
            )
        adapter = FilePlaybackAdapter(path, strict=False)
        with adapter:
            frames = list(adapter.iter_frames(max_frames=min(max_rows, 500)))
        return {
            "path": str(path),
            "size_bytes": sz,
            "source_type": frames[0].source_type.value if frames else "UNKNOWN",
            "preview_count": len(frames),
            "rows": [
                {
                    "timestamp_utc": f.timestamp_utc.isoformat(),
                    "seq_id": f.seq_id,
                    "source_type": f.source_type.value,
                    "activity_label": f.activity_label,
                    "subcarrier_count": len(f.amplitudes),
                    "amp_mean": round(float(np.mean(f.amplitudes)), 4) if f.amplitudes else None,
                }
                for f in frames
            ],
        }

    def get_analytics(self) -> dict[str, Any]:
        """Return Phase 4 & 5 reports verbatim alongside SQLite history counts."""
        p4_path = self.evaluation_dir / "models" / "baseline_evaluation.json"
        p5_path = self.evaluation_dir / "verification" / "ablation_report.json"

        p4_data = json.loads(p4_path.read_text(encoding="utf-8")) if p4_path.exists() else None
        p5_data = json.loads(p5_path.read_text(encoding="utf-8")) if p5_path.exists() else None

        return {
            "banners": [
                "Pipeline verification, not activity accuracy",
                "Real false-alarm reduction: PENDING",
                MODEL_VERIFICATION_LABEL,
            ],
            "phase4_evaluation": p4_data,
            "phase5_ablation": p5_data,
            "activity_distribution": self.repo.get_activity_distribution(),
            "alert_stats": self.repo.count_alert_stats(),
        }

    def switch_model(self, version: str, actor: str = "admin") -> dict[str, Any]:
        """Verify SHA-256 hashes before switching; roll back automatically on failure."""
        models = {m["version"]: m for m in self.repo.list_model_versions()}
        if version not in models:
            raise KeyError(f"Unknown model version: {version}")
        bundle_path = models[version]["bundle_path"]
        with self._model_lock:
            prev_model = self.active_model
            prev_version = self.active_model_version
            try:
                loaded = load_verified_bundle(bundle_path)
                self.repo.set_active_model(version, actor=actor)
                self.previous_model_version = prev_version if prev_version != "none" else None
                self.active_model = loaded
                self.active_model_version = version
                self.model_status = "active"
            except Exception as exc:
                self.active_model = prev_model
                self.active_model_version = prev_version
                self.repo.add_log(
                    "model_switch_rolled_back",
                    actor=actor,
                    level="ERROR",
                    target=version,
                    details={"reason": str(exc), "restored_version": prev_version},
                )
                raise ValueError(f"Model switch failed verification; rolled back to {prev_version}.") from exc

        return {
            "active_version": version,
            "previous_version": self.previous_model_version,
            "model_name": loaded.model_name,
            "honesty_label": MODEL_VERIFICATION_LABEL,
            "sha256_verified": True,
        }

    def rollback_model(self, actor: str = "admin") -> dict[str, Any]:
        """Roll back to the previous verified model version."""
        with self._model_lock:
            target = self.previous_model_version or self.repo.get_previous_model_version()
            if not target:
                raise ValueError("No previous model version recorded to roll back to.")
            models = {m["version"]: m for m in self.repo.list_model_versions()}
            if target not in models:
                raise KeyError(f"Previous model version not found: {target}")
            loaded = load_verified_bundle(models[target]["bundle_path"])
            current = self.active_model_version
            self.repo.set_active_model(target, actor=actor)
            self.active_model = loaded
            self.active_model_version = target
            self.previous_model_version = current if current != "none" else None
            self.model_status = "active"
        self.repo.add_log(
            "model_rollback",
            actor=actor,
            target=target,
            details={"rolled_back_from": current},
        )
        return {
            "active_version": target,
            "rolled_back_from": current,
            "model_name": loaded.model_name,
            "honesty_label": MODEL_VERIFICATION_LABEL,
            "sha256_verified": True,
        }
