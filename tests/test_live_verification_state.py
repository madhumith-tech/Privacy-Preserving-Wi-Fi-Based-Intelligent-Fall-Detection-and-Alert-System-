"""Tests for persistent live verification state and LiveAcquisitionWorker reliability."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pytest

from backend.api.service import PipelineService
from backend.hardware.base import (
    AdapterDisconnectedError,
    AdapterTimeoutError,
)
from backend.hardware.live_worker import LiveAcquisitionWorker
from backend.hardware.models import CSIFrame, DataSourceType
from backend.verification.ablation import generate_continuous_stream


def _make_real_fall_like_frames(
    *,
    seed: int = 101,
    duration_seconds: float = 45.0,
    sample_rate_hz: float = 100.0,
) -> list[CSIFrame]:
    """Generate a deterministic multi-second fall-like sequence labelled REAL for pipeline unit testing."""
    sim_frames, _ = generate_continuous_stream(
        seed=seed,
        duration_seconds=duration_seconds,
        sample_rate_hz=sample_rate_hz,
    )
    return [
        fr.model_copy(
            update={
                "source_type": DataSourceType.REAL,
                "source_name": "esp32_s3_unit_test",
                "device_id": "esp32s3_rx_01",
            }
        )
        for fr in sim_frames
    ]


def _make_service(tmp_path: Path, monkeypatch) -> PipelineService:
    monkeypatch.setenv("WIFISENSE_ADMIN_USER", "live_admin")
    monkeypatch.setenv("WIFISENSE_ADMIN_PASSWORD", "LiveAdminPass!99")
    monkeypatch.setenv("WIFISENSE_SECRET_KEY", "live_test_secret_key_32_bytes_min")
    ds = tmp_path / "datasets"
    ds.mkdir(parents=True, exist_ok=True)
    return PipelineService(
        db_path=tmp_path / "live.db",
        config_path="config/default_config.yaml",
        models_dir="trained_models",
        datasets_dir=ds,
        evaluation_dir="evaluation",
    )


def test_stage2_accumulates_evidence_across_multiple_batches_and_preserves_db_rows(
    tmp_path: Path, monkeypatch
) -> None:
    svc = _make_service(tmp_path, monkeypatch)
    frames = _make_real_fall_like_frames(seed=101, duration_seconds=45.0, sample_rate_hz=100.0)

    # First verify offline reference on the single full stream raises >= 1 alert.
    ref_snap = svc.run_replay_pipeline(
        frames=frames,
        session_id="ref_full_stream",
        source_type=DataSourceType.SIMULATED,
        source_name="sim_ref",
        device_id="sim_rx_01",
    )
    assert len(ref_snap["alerts_raised"]) >= 1

    # Now stream the EXACT SAME waveform across 1.5s live batches (150 frames each)
    # — shorter than the 2.0s window size AND much shorter than the 2.5s Stage 2 horizon!
    live_sid = "live_multi_batch_01"
    svc.create_live_context(live_sid, source_type=DataSourceType.REAL)

    batch_size = 150
    total_alerts_live: list[dict] = []
    saw_tracking = False
    batches_with_windows = 0
    for i in range(0, len(frames), batch_size):
        chunk = frames[i : i + batch_size]
        snap = svc.process_live_batch(live_sid, chunk)
        if snap is not None:
            batches_with_windows += 1
            if snap.get("stage2_tracking"):
                saw_tracking = True
            total_alerts_live.extend(snap.get("alerts_raised", []))

    assert batches_with_windows >= 10
    assert saw_tracking is True, "Stage 2 must remain TRACKING across batch boundaries"
    assert len(total_alerts_live) >= 1, "Stage 2 must verify candidate across multiple batches"

    # Confirm foreign-key safety: all predictions and alerts survived upsert_live_session!
    alerts_in_db = [a for a in svc.repo.list_alerts(limit=100) if a["session_id"] == live_sid]
    assert len(alerts_in_db) == len(total_alerts_live)
    assert all(a["source_type"] == "REAL" and a["is_replay"] == 0 for a in alerts_in_db)

    sess_row = svc.repo.get_session(live_sid)
    assert sess_row is not None
    assert sess_row["frame_count"] == len(frames)

    # Confirm predictions count matches monotonic window_seq (no reset, no cascade wipe).
    summary = svc.get_live_context_summary(live_sid)
    assert summary["total_windows"] >= 50
    assert summary["alerts_raised_count"] == len(alerts_in_db)

    # Confirm clean shutdown removes context from memory.
    assert svc.close_live_session(live_sid) is True
    assert svc.get_live_context_summary(live_sid)["active_contexts"] == 0


def test_cooldown_and_duplicate_suppression_persist_across_batches(
    tmp_path: Path, monkeypatch
) -> None:
    svc = _make_service(tmp_path, monkeypatch)
    frames = _make_real_fall_like_frames(seed=101, duration_seconds=45.0, sample_rate_hz=100.0)
    sid = "live_dup_suppression"
    ctx = svc.create_live_context(sid, source_type=DataSourceType.REAL)

    # Feed first half of stream in batches to establish state.
    for i in range(0, 2000, 250):
        svc.process_live_batch(sid, frames[i : i + 250])

    # Simulate an alert just raised inside AlertManager at timestamp T.
    base_t = frames[2000].timestamp_utc
    from backend.verification.decision import ConfidenceCategory

    first = ctx.alert_manager.raise_alert(
        event_timestamp_utc=base_t,
        predicted_activity="suspected_fall",
        confidence_score=0.9,
        confidence_category=ConfidenceCategory.HIGH,
        signal_quality=0.95,
        verification_evidence={},
        source_type=DataSourceType.REAL,
        model_version="none",
    )
    assert first.raised is True

    # Feed remaining stream — alert manager state MUST still be the exact same object
    # suppressing duplicates within duplicate_suppression_seconds.
    second = ctx.alert_manager.raise_alert(
        event_timestamp_utc=base_t + timedelta(seconds=5.0),
        predicted_activity="suspected_fall",
        confidence_score=0.9,
        confidence_category=ConfidenceCategory.HIGH,
        signal_quality=0.95,
        verification_evidence={},
        source_type=DataSourceType.REAL,
        model_version="none",
    )
    assert second.raised is False
    assert second.suppressed_as_duplicate is True
    assert svc.create_live_context(sid) is ctx
    svc.close_live_session(sid)


def test_session_isolation_provenance_guard_and_timestamp_ordering(
    tmp_path: Path, monkeypatch
) -> None:
    svc = _make_service(tmp_path, monkeypatch)
    real_frames = _make_real_fall_like_frames(seed=101, duration_seconds=6.0, sample_rate_hz=100.0)
    sim_frames, _ = generate_continuous_stream(seed=102, duration_seconds=6.0, sample_rate_hz=100.0)

    ctx_a = svc.create_live_context("live_a")
    ctx_b = svc.create_live_context("live_b")
    assert ctx_a is not ctx_b
    assert ctx_a.stage2 is not ctx_b.stage2
    assert ctx_a.alert_manager is not ctx_b.alert_manager

    # Mixing SIMULATED frames into a REAL live session MUST fail.
    with pytest.raises(ValueError, match="Mixed source_type rejected"):
        svc.process_live_batch("live_a", sim_frames[:200])

    # Replay session must NOT touch or pollute live contexts.
    svc.run_replay_pipeline(
        frames=sim_frames,
        session_id="sim_isolated",
        source_type=DataSourceType.SIMULATED,
        source_name="sim",
        device_id="sim_rx_01",
    )
    assert svc.get_live_context_summary("live_a")["total_frames"] == 0
    assert svc.get_live_context_summary("live_b")["total_frames"] == 0

    # Out-of-order & duplicate frames across batches must be dropped cleanly.
    svc.process_live_batch("live_a", real_frames[:300])
    svc.process_live_batch("live_a", real_frames[100:250])  # entirely older than last_frame_utc
    summary_a = svc.get_live_context_summary("live_a")
    assert summary_a["out_of_order_frames_dropped"] >= 149
    assert svc.get_live_context_summary("live_b")["total_frames"] == 0

    svc.close_live_session("live_a")
    svc.close_live_session("live_b")


def test_disconnect_and_close_resolve_inflight_stage2_candidate_as_uncertain(
    tmp_path: Path, monkeypatch
) -> None:
    svc = _make_service(tmp_path, monkeypatch)
    sid = "live_disconnect_test"
    ctx = svc.create_live_context(sid)

    # Seed session row so verification FK constraint succeeds.
    now = datetime.now(timezone.utc)
    svc.repo.upsert_live_session(
        session_id=sid,
        source_type="REAL",
        source_name="esp32_s3_esp_csi",
        device_id="esp32s3_rx_01",
        participant_id=None,
        environment_id=None,
        receiver_placement="desk",
        data_path=None,
        total_frame_count=200,
        validation_passed=True,
        is_replay=False,
        started_at_utc=now.isoformat(),
        ended_at_utc=now.isoformat(),
    )

    from backend.verification.stage1 import Stage1Input, Stage1Result

    cand_in = Stage1Input(
        window_id=f"{sid}_w00000",
        timestamp_utc=now,
        predicted_class="unknown",
        calibrated_confidence=0.2,
        available_classes=[],
        quality_score=0.95,
        insufficient_quality=False,
        peak_change_rate=80.0,
        post_to_pre_activity_ratio=0.4,
        peak_to_post_energy_ratio=10.0,
        mean_abs_diff=1.5,
    )
    cand_res = Stage1Result(
        window_id=cand_in.window_id,
        timestamp_utc=now,
        status="CANDIDATE",
        reason_code="signal_only_transient_candidate",
        signal_status="ok",
        active_rule="signal_only",
    )
    assert ctx.stage2.step(cand_in, cand_res) is None
    assert ctx.stage2.is_tracking is True

    # Disconnect must resolve the pending candidate as UNCERTAIN and persist it.
    res = svc.handle_live_disconnect(sid)
    assert res is not None
    assert res["status"] == "UNCERTAIN"
    assert ctx.stage2.is_tracking is False

    import sqlite3

    with sqlite3.connect(svc.repo.db_path) as conn:
        rows = conn.execute(
            "SELECT stage2_status FROM verifications WHERE session_id = ?", (sid,)
        ).fetchall()
    assert rows == [("UNCERTAIN",)]
    svc.close_live_session(sid)


def test_concurrent_live_batches_serialize_cleanly(tmp_path: Path, monkeypatch) -> None:
    svc = _make_service(tmp_path, monkeypatch)
    frames = _make_real_fall_like_frames(seed=105, duration_seconds=10.0, sample_rate_hz=100.0)
    sid = "live_concurrent"
    svc.create_live_context(sid)

    errors: list[Exception] = []

    def _submit(chunk: list[CSIFrame]) -> None:
        try:
            svc.process_live_batch(sid, chunk)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=_submit, args=(frames[i : i + 250],))
        for i in range(0, len(frames), 250)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15.0)

    assert not errors
    summary = svc.get_live_context_summary(sid)
    assert summary["total_frames"] > 0
    svc.close_live_session(sid)


class _BlockingAdapter:
    """Fake serial adapter blocking inside read_frame until explicitly released."""

    def __init__(self, release_event: threading.Event, **kwargs) -> None:
        self._release = release_event
        self.closed = False

    def connect(self) -> None:
        return None

    def read_frame(self) -> Optional[CSIFrame]:
        self._release.wait(timeout=5.0)
        raise AdapterTimeoutError("released")

    def close(self) -> None:
        self.closed = True


def test_live_worker_stop_never_clears_alive_thread_and_blocks_duplicate_start() -> None:
    release = threading.Event()
    stopped_sessions: list[str] = []

    worker = LiveAcquisitionWorker(
        on_stop=lambda sid: stopped_sessions.append(sid),
        adapter_factory=lambda **kw: _BlockingAdapter(release, **kw),
    )

    st_start = worker.start(port="COM_TEST", session_id="live_block_01")
    assert st_start["running"] is True
    time.sleep(0.05)

    # Stop with very short timeout while read_frame() is still blocked.
    st_stopping = worker.stop(timeout=0.05)
    assert st_stopping["state"] == "stopping"
    assert st_stopping["running"] is True
    assert worker.is_running() is True

    # Starting a duplicate worker MUST be rejected while old thread is alive!
    with pytest.raises(RuntimeError, match="shutting down"):
        worker.start(port="COM_TEST")

    # Release the blocked adapter and verify clean shutdown & cleanup.
    release.set()
    time.sleep(0.25)
    assert worker.is_running() is False
    st_final = worker.status()
    assert st_final["running"] is False
    assert st_final["state"] == "stopped"
    assert stopped_sessions == ["live_block_01"]


def test_live_worker_rejects_non_real_flushes_on_timeout_and_notifies_disconnect() -> None:
    t0 = datetime.now(timezone.utc)
    sim_frame = CSIFrame(
        timestamp_utc=t0,
        seq_id=1,
        device_id="sim_rx_01",
        source_type=DataSourceType.SIMULATED,
        source_name="fake_sim",
        amplitudes=[10.0, 11.0],
    )
    real_frame = CSIFrame(
        timestamp_utc=t0 + timedelta(milliseconds=10),
        seq_id=2,
        device_id="esp32s3_rx_01",
        source_type=DataSourceType.REAL,
        source_name="esp32_s3_esp_csi",
        amplitudes=[10.0, 11.0],
    )

    batches: list[tuple[list[CSIFrame], str]] = []
    disconnects: list[str] = []
    step_box = {"n": 0}

    class _ScriptedAdapter:
        def __init__(self, **kwargs) -> None:
            pass

        def connect(self) -> None:
            return None

        def read_frame(self) -> Optional[CSIFrame]:
            step_box["n"] += 1
            if step_box["n"] == 1:
                return sim_frame
            if step_box["n"] == 2:
                return real_frame
            if step_box["n"] == 3:
                time.sleep(0.1)
                raise AdapterTimeoutError("pause")
            raise AdapterDisconnectedError("unplugged")

        def close(self) -> None:
            return None

    worker = LiveAcquisitionWorker(
        on_batch=lambda b, sid: batches.append((b, sid)),
        on_disconnect=lambda sid: disconnects.append(sid),
        batch_size=100,  # large so timeout flush must fire!
        batch_interval_seconds=0.05,
        max_reconnect_backoff_seconds=0.5,
        adapter_factory=lambda **kw: _ScriptedAdapter(**kw),
    )

    worker.start(port="COM_SCRIPT", session_id="live_script_01")
    time.sleep(0.35)
    st = worker.stop(timeout=2.0)

    assert st["non_real_frames_rejected"] >= 1
    assert len(batches) >= 1
    assert all(fr.source_type == DataSourceType.REAL for b, _ in batches for fr in b)
    assert "live_script_01" in disconnects
