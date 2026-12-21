"""Safe background serial acquisition worker for live ESP32-S3 CSI streams.

Enforces single-worker ownership, safe shutdown (never clears a live thread
reference before exit), per-run stop events, bounded reconnection backoff,
timeout flushing, disconnect hooks, and strict REAL provenance separation.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from backend.acquisition.validator import CSIStreamValidator
from backend.hardware.base import (
    AdapterConnectionError,
    AdapterDisconnectedError,
    AdapterTimeoutError,
    MalformedFrameError,
)
from backend.hardware.esp32_serial import ESP32SerialAdapter
from backend.hardware.models import CSIFrame, DataSourceType


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class LiveWorkerStatus:
    """Thread-safe snapshot of live ESP32-S3 serial acquisition state."""

    running: bool = False
    connected: bool = False
    state: str = "idle"  # idle | connecting | streaming | reconnecting | stopping | error | stopped
    source_type: str = DataSourceType.REAL.value
    port: Optional[str] = None
    baud_rate: int = 921600
    session_id: Optional[str] = None
    frames_received: int = 0
    invalid_frames: int = 0
    non_real_frames_rejected: int = 0
    reconnect_attempts: int = 0
    last_frame_utc: Optional[str] = None
    last_error: Optional[str] = None
    started_at_utc: Optional[str] = None
    quality_note: str = "No live hardware stream active."
    recent_packet_rate_hz: Optional[float] = None
    recent_subcarriers: Optional[int] = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "connected": self.connected,
            "state": self.state,
            "source_type": self.source_type,
            "is_replay": False,
            "port": self.port,
            "baud_rate": self.baud_rate,
            "session_id": self.session_id,
            "frames_received": self.frames_received,
            "invalid_frames": self.invalid_frames,
            "non_real_frames_rejected": self.non_real_frames_rejected,
            "reconnect_attempts": self.reconnect_attempts,
            "last_frame_utc": self.last_frame_utc,
            "last_error": self.last_error,
            "started_at_utc": self.started_at_utc,
            "quality_note": self.quality_note,
            "recent_packet_rate_hz": self.recent_packet_rate_hz,
            "recent_subcarriers": self.recent_subcarriers,
        }


class LiveAcquisitionWorker:
    """Single background daemon thread reading REAL CSI frames without blocking FastAPI."""

    def __init__(
        self,
        on_batch: Optional[Callable[[list[CSIFrame], str], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
        on_stop: Optional[Callable[[str], None]] = None,
        batch_size: int = 200,
        batch_interval_seconds: float = 2.0,
        max_reconnect_backoff_seconds: float = 15.0,
        adapter_factory: Optional[Callable[..., ESP32SerialAdapter]] = None,
    ) -> None:
        self._on_batch = on_batch
        self._on_disconnect = on_disconnect
        self._on_stop = on_stop
        self._batch_size = max(1, batch_size)
        self._batch_interval_seconds = max(0.05, batch_interval_seconds)
        self._max_backoff = max(0.5, max_reconnect_backoff_seconds)
        self._adapter_factory = adapter_factory or ESP32SerialAdapter

        self._lock = threading.Lock()
        self._run_id: int = 0
        self._stop_event: threading.Event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._status = LiveWorkerStatus()

    def status(self) -> dict[str, Any]:
        with self._lock:
            snap = self._status.to_dict()
            # Reflect live thread truth even if exit happened concurrently.
            if self._thread is not None and not self._thread.is_alive():
                snap["running"] = False
                snap["connected"] = False
            return snap

    def is_running(self) -> bool:
        with self._lock:
            return bool(self._thread is not None and self._thread.is_alive())

    def start(
        self,
        port: str,
        baud_rate: int = 921600,
        device_id: str = "esp32s3_rx_01",
        session_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Start background acquisition on `port`; refuses duplicate or stopping workers."""
        if not port or not port.strip():
            raise ValueError("A serial port is required to start live hardware monitoring.")
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                if self._status.state == "stopping":
                    raise RuntimeError(
                        "Previous live acquisition worker is still shutting down. Try again shortly."
                    )
                raise RuntimeError("Live acquisition worker is already running.")

            # Clean up any already-exited thread handle before starting a new session.
            self._thread = None
            self._run_id += 1
            run_id = self._run_id
            stop_event = threading.Event()
            self._stop_event = stop_event
            sess_id = session_id or f"live_{uuid.uuid4().hex[:10]}"

            self._status = LiveWorkerStatus(
                running=True,
                connected=False,
                state="connecting",
                port=port.strip(),
                baud_rate=int(baud_rate),
                session_id=sess_id,
                started_at_utc=_utc_iso(),
                quality_note=f"Connecting to {port.strip()} at {baud_rate} baud...",
            )
            thread = threading.Thread(
                target=self._run_loop,
                args=(run_id, stop_event, port.strip(), int(baud_rate), device_id, sess_id),
                name=f"wifisense-live-{sess_id}",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return self._status.to_dict()

    def stop(self, timeout: float = 4.0) -> dict[str, Any]:
        """Signal the background thread to disconnect cleanly.

        IMPORTANT: Never clears `self._thread` or marks `running=False` while the
        thread is still alive; transitions to `state='stopping'` so a duplicate
        worker can never start on top of a stuck serial reader.
        """
        with self._lock:
            thread = self._thread
            stop_event = self._stop_event
            if thread is None or not thread.is_alive():
                self._thread = None
                self._status.running = False
                self._status.connected = False
                if self._status.state not in {"error", "idle"}:
                    self._status.state = "stopped"
                    self._status.quality_note = "Live hardware monitoring stopped."
                return self._status.to_dict()
            self._status.state = "stopping"
            self._status.quality_note = "Stopping live hardware monitoring..."
            stop_event.set()

        thread.join(timeout=timeout)

        with self._lock:
            if thread.is_alive():
                # Keep thread reference intact to prevent concurrent duplicate workers!
                self._status.running = True
                self._status.state = "stopping"
                self._status.last_error = (
                    f"Worker thread did not exit within {timeout:.1f}s; shutdown still pending."
                )
                self._status.quality_note = (
                    "Waiting for serial hardware worker to release port before restarting."
                )
                return self._status.to_dict()

            # Thread exited cleanly — safe to clear handle if it still matches this run.
            if self._thread is thread:
                self._thread = None
            self._status.running = False
            self._status.connected = False
            if self._status.state != "error":
                self._status.state = "stopped"
                self._status.quality_note = "Live hardware monitoring stopped."
            return self._status.to_dict()

    def _update(self, run_id: int, **kwargs: Any) -> None:
        with self._lock:
            if self._run_id != run_id:
                return
            for k, v in kwargs.items():
                setattr(self._status, k, v)

    def _flush_batch(
        self,
        run_id: int,
        buffer: list[CSIFrame],
        session_id: str,
    ) -> None:
        if not buffer:
            return
        batch = sorted(buffer, key=lambda fr: fr.timestamp_utc)
        buffer.clear()
        if self._on_batch is None:
            return
        try:
            report = CSIStreamValidator().validate_recording(batch)
            if report.valid_frames > 0:
                self._on_batch(batch, session_id)
        except Exception as exc:  # noqa: BLE001
            self._update(run_id, last_error=f"Batch processing error: {exc}")

    def _notify_disconnect(self, run_id: int, session_id: str) -> None:
        if self._on_disconnect is None:
            return
        try:
            self._on_disconnect(session_id)
        except Exception as exc:  # noqa: BLE001
            self._update(run_id, last_error=f"Disconnect handling error: {exc}")

    def _notify_stop(self, run_id: int, session_id: str) -> None:
        if self._on_stop is None:
            return
        try:
            self._on_stop(session_id)
        except Exception as exc:  # noqa: BLE001
            self._update(run_id, last_error=f"Stop cleanup error: {exc}")

    def _run_loop(
        self,
        run_id: int,
        stop_event: threading.Event,
        port: str,
        baud_rate: int,
        device_id: str,
        session_id: str,
    ) -> None:
        backoff = 1.0
        buffer: list[CSIFrame] = []
        recent_ts: deque[float] = deque(maxlen=100)
        last_flush = time.monotonic()
        failed_unexpected = False

        try:
            while not stop_event.is_set():
                adapter: Optional[ESP32SerialAdapter] = None
                try:
                    adapter = self._adapter_factory(
                        port=port,
                        baud_rate=baud_rate,
                        device_id=device_id,
                        read_timeout_seconds=0.5,
                        disconnect_timeout_seconds=5.0,
                    )
                    adapter.connect()
                    backoff = 1.0
                    self._update(
                        run_id,
                        connected=True,
                        state="streaming",
                        last_error=None,
                        quality_note=f"Connected to {port}. Listening for valid CSI_DATA frames.",
                    )

                    while not stop_event.is_set():
                        try:
                            frame = adapter.read_frame()
                        except AdapterTimeoutError:
                            # Still flush buffered frames on interval when stream pauses!
                            now_mono = time.monotonic()
                            if buffer and (now_mono - last_flush) >= self._batch_interval_seconds:
                                self._flush_batch(run_id, buffer, session_id)
                                last_flush = now_mono
                            self._update(
                                run_id,
                                quality_note="Connected, waiting for CSI_DATA frames from transmitter.",
                            )
                            continue
                        except MalformedFrameError as exc:
                            with self._lock:
                                if self._run_id == run_id:
                                    self._status.invalid_frames += 1
                                    self._status.last_error = str(exc)
                            continue

                        if frame is None:
                            continue

                        # Strict provenance isolation: live worker accepts REAL frames only.
                        if frame.source_type != DataSourceType.REAL:
                            with self._lock:
                                if self._run_id == run_id:
                                    self._status.invalid_frames += 1
                                    self._status.non_real_frames_rejected += 1
                                    self._status.last_error = (
                                        f"Rejected non-REAL frame ({frame.source_type.value}) in live hardware stream."
                                    )
                            continue

                        now_mono = time.monotonic()
                        recent_ts.append(now_mono)
                        rate_hz: Optional[float] = None
                        if len(recent_ts) >= 2:
                            span = recent_ts[-1] - recent_ts[0]
                            if span > 1e-3:
                                rate_hz = round((len(recent_ts) - 1) / span, 2)

                        buffer.append(frame)
                        with self._lock:
                            if self._run_id == run_id:
                                self._status.frames_received += 1
                                self._status.last_frame_utc = frame.timestamp_utc.isoformat()
                                self._status.recent_packet_rate_hz = rate_hz
                                self._status.recent_subcarriers = (
                                    len(frame.amplitudes) if frame.amplitudes else None
                                )
                                self._status.quality_note = "Receiving live REAL CSI frames."

                        if (
                            len(buffer) >= self._batch_size
                            or (now_mono - last_flush) >= self._batch_interval_seconds
                        ):
                            self._flush_batch(run_id, buffer, session_id)
                            last_flush = now_mono

                except (AdapterConnectionError, AdapterDisconnectedError, OSError) as exc:
                    # Flush any already-received valid frames, then notify disconnect so
                    # any in-flight Stage 2 candidate resolves as UNCERTAIN (never lost).
                    if buffer:
                        self._flush_batch(run_id, buffer, session_id)
                        last_flush = time.monotonic()
                    self._notify_disconnect(run_id, session_id)

                    if stop_event.is_set():
                        break
                    with self._lock:
                        if self._run_id == run_id:
                            self._status.connected = False
                            self._status.reconnect_attempts += 1
                            self._status.state = "reconnecting"
                            self._status.last_error = str(exc)
                            self._status.quality_note = (
                                f"Device disconnected or unavailable ({port}). "
                                f"Retrying in {backoff:.1f}s..."
                            )
                    stop_event.wait(timeout=backoff)
                    backoff = min(self._max_backoff, backoff * 2.0)
                except Exception as exc:  # noqa: BLE001
                    failed_unexpected = True
                    self._notify_disconnect(run_id, session_id)
                    self._update(
                        run_id,
                        connected=False,
                        state="error",
                        last_error=str(exc),
                        quality_note="Live monitoring paused after unexpected error.",
                    )
                    break
                finally:
                    if adapter is not None:
                        try:
                            adapter.close()
                        except Exception:  # noqa: BLE001
                            pass

            # On clean stop (not fatal error), flush remaining valid buffered frames first.
            if not failed_unexpected and buffer:
                self._flush_batch(run_id, buffer, session_id)
        finally:
            self._notify_stop(run_id, session_id)
            with self._lock:
                if self._run_id == run_id:
                    self._status.running = False
                    self._status.connected = False
                    if stop_event.is_set() and not failed_unexpected:
                        self._status.state = "stopped"
                        self._status.quality_note = "Live hardware monitoring stopped."
                        if self._status.last_error and "did not exit within" in self._status.last_error:
                            self._status.last_error = None
                    if self._thread is threading.current_thread():
                        self._thread = None
