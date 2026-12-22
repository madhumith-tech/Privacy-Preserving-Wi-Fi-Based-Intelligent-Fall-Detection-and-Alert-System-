"""Hardened FastAPI application factory for Wi-FiSense."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from pathlib import Path
import tempfile
from typing import Any, Optional

from dotenv import load_dotenv

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from backend.api.csv_exports import build_reviewer_csv

from backend.api.security import (
    LoginRateLimiter,
    TokenManager,
    get_current_user,
    is_demo_mode,
    require_roles,
    resolve_secret_key,
    resolve_totp_encryption_key,
    resolve_totp_previous_encryption_key,
)
from backend.api.service import (
    DEMO_BANNER_TEXT,
    MAX_UI_FILE_BYTES,
    MODEL_VERIFICATION_LABEL,
    PipelineService,
)
from backend.hardware.models import DataSourceType


class ReplayRequest(BaseModel):
    mode: str = "simulated_demo"
    file_path: Optional[str] = None
    source_type: Optional[str] = None
    seed: int = 101
    duration_seconds: float = Field(default=45.0, ge=5.0, le=300.0)
    max_frames: int = Field(default=3600, ge=10, le=20000)


class LiveStartRequest(BaseModel):
    port: Optional[str] = Field(default=None, max_length=64)
    baud_rate: Optional[int] = Field(default=None, ge=9600, le=2000000)


class EnvironmentRequest(BaseModel):
    environment_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=300)


class AcknowledgeRequest(BaseModel):
    note: Optional[str] = None


class ReviewRequest(BaseModel):
    review_status: str
    notes: Optional[str] = None


class SwitchModelRequest(BaseModel):
    version: str


class SettingsUpdateRequest(BaseModel):
    duplicate_suppression_seconds: Optional[float] = Field(default=None, ge=0.0, le=3600.0)
    min_peak_change_rate: Optional[float] = Field(default=None, gt=0.0, le=1000.0)
    cooldown_seconds: Optional[float] = Field(default=None, ge=0.0, le=3600.0)
    retention_days: Optional[int] = Field(default=None, ge=1, le=3650)
    person_response_timeout_seconds: Optional[float] = Field(default=None, ge=5.0, le=3600.0)
    guardian_response_timeout_seconds: Optional[float] = Field(default=None, ge=10.0, le=7200.0)
    location_stale_seconds: Optional[float] = Field(default=None, ge=1.0, le=2592000.0)
    location_notify_include_coords: Optional[bool] = None
    location_notify_precision_decimals: Optional[int] = Field(default=None, ge=0, le=4)
    osm_lookup_enabled: Optional[bool] = None
    osm_lookup_consent_recorded: Optional[bool] = None


class GuardianCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    relationship: str = Field(..., min_length=2, max_length=64)
    email: Optional[str] = Field(default=None, max_length=160)
    phone: Optional[str] = Field(default=None, max_length=40)
    preferred_channel: str = "email"
    notify_on_possible_fall: bool = False
    notify_on_needs_help: bool = True
    notify_on_unresponsive: bool = True
    notes: Optional[str] = Field(default=None, max_length=400)


class GuardianUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    relationship: Optional[str] = Field(default=None, min_length=2, max_length=64)
    email: Optional[str] = Field(default=None, max_length=160)
    phone: Optional[str] = Field(default=None, max_length=40)
    preferred_channel: Optional[str] = None
    notify_on_possible_fall: Optional[bool] = None
    notify_on_needs_help: Optional[bool] = None
    notify_on_unresponsive: Optional[bool] = None
    is_active: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=400)


class GuardianAssignRequest(BaseModel):
    guardian_id: str = Field(..., min_length=2, max_length=64)
    participant_id: str = Field(..., min_length=1, max_length=64)
    priority: int = Field(default=1, ge=1, le=10)


class PersonResponseRequest(BaseModel):
    response: str = Field(..., pattern="^(ok|needs_help)$")
    notes: Optional[str] = Field(default=None, max_length=400)


class NotifyEventRequest(BaseModel):
    trigger_reason: str = Field(default="manual_test", max_length=64)


class GuardianLinkRequest(BaseModel):
    guardian_id: str = Field(..., min_length=2, max_length=64)


class GuardianActionRequest(BaseModel):
    action: str = Field(
        ...,
        pattern="^(acknowledged|arrange_assistance|preferred_hospital|handle_personally|resolved)$",
    )
    guardian_id: Optional[str] = Field(default=None, max_length=64)
    guardian_label: Optional[str] = Field(default=None, max_length=120)
    person_contacted: Optional[bool] = None
    person_safety_verified: Optional[bool] = None
    assistance_still_required: Optional[bool] = None
    hospital_name: Optional[str] = Field(default=None, max_length=160)
    hospital_address: Optional[str] = Field(default=None, max_length=300)
    hospital_contact: Optional[str] = Field(default=None, max_length=80)
    hospital_location_note: Optional[str] = Field(default=None, max_length=240)
    notes: Optional[str] = Field(default=None, max_length=500)


class CreateUserRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=8, max_length=128)
    role: str = "viewer"


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)
    otp_code: Optional[str] = Field(default=None, max_length=16)
    recovery_code: Optional[str] = Field(default=None, max_length=32)


class TOTPVerifyRequest(BaseModel):
    otp_code: str = Field(..., min_length=4, max_length=16)


class AdminReset2FARequest(BaseModel):
    admin_password: Optional[str] = Field(default=None, min_length=1, max_length=128)
    admin_otp_code: Optional[str] = Field(default=None, min_length=4, max_length=16)


class LocationCreateRequest(BaseModel):
    location_type: str = Field(..., pattern="^(gps|configured_room|unknown)$")
    participant_id: Optional[str] = Field(default=None, max_length=64)
    environment_id: Optional[str] = Field(default=None, max_length=64)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    accuracy_meters: Optional[float] = Field(default=None, ge=0.0, le=50000.0)
    source_label: str = Field(default="manual_entry", max_length=64)
    consent_recorded: bool = False
    notes: Optional[str] = Field(default=None, max_length=400)


class HospitalCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    address: Optional[str] = Field(default=None, max_length=300)
    phone: Optional[str] = Field(default=None, max_length=80)
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    emergency_dept_note: Optional[str] = Field(default=None, max_length=240)
    is_verified: bool = True


class AddLabelRequest(BaseModel):
    start_time_utc: str
    end_time_utc: str
    activity_label: str = Field(..., min_length=1, max_length=64)
    notes: Optional[str] = Field(default=None, max_length=500)


class PurgeRequest(BaseModel):
    retention_days: Optional[int] = Field(default=None, ge=1, le=3650)
    dry_run: bool = True


def _allowed_origins() -> list[str]:
    raw = os.environ.get(
        "WIFISENSE_ALLOWED_ORIGINS",
        "http://127.0.0.1:8501,http://localhost:8501",
    )
    return [o.strip() for o in raw.split(",") if o.strip()]


def create_app(
    db_path: str | Path | None = None,
    config_path: str | Path = "config/default_config.yaml",
    models_dir: str | Path = "trained_models",
    datasets_dir: str | Path = "datasets",
    evaluation_dir: str | Path = "evaluation",
    notifier: Any = None,
    demo_mode: Optional[bool] = None,
) -> FastAPI:
    """Create and configure the hardened FastAPI instance owning Wi-FiSense."""
    load_dotenv(override=False)
    demo_active = is_demo_mode() if demo_mode is None else bool(demo_mode)
    demo_root: Optional[Path] = None
    if demo_active:
        demo_root = Path(tempfile.mkdtemp(prefix="wifisense_demo_"))
        resolved_db: str | Path = demo_root / "wifisense_demo.db"
        resolved_datasets: str | Path = demo_root / "datasets"
    else:
        resolved_db = db_path if db_path is not None else os.environ.get("WIFISENSE_DB_PATH", "datasets/wifisense.db")
        resolved_datasets = datasets_dir

    svc = PipelineService(
        db_path=resolved_db,
        config_path=config_path,
        models_dir=models_dir,
        datasets_dir=resolved_datasets,
        evaluation_dir=evaluation_dir,
        notifier=notifier,
        demo_mode=demo_active,
    )

    def _block_demo(feature: str) -> None:
        if svc.demo_mode:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Disabled in demo mode: {feature} is unavailable in this simulated public demo.",
            )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            if svc.live_worker.is_running():
                svc.live_worker.stop()
            with svc._live_contexts_lock:  # noqa: SLF001
                remaining = list(svc._live_contexts.keys())  # noqa: SLF001
            for sid in remaining:
                svc.close_live_session(sid, actor="lifespan_shutdown")

    app = FastAPI(title="Wi-FiSense API", version="0.9.0", docs_url=None, redoc_url=None, lifespan=lifespan)
    secret_key, ephemeral_secret = resolve_secret_key()
    if svc.demo_mode and not os.environ.get("WIFISENSE_TOTP_ENCRYPTION_KEY", "").strip():
        import secrets as _secrets

        # 2FA endpoints are completely disabled in demo mode; avoid requiring an unused key if omitted.
        totp_key, ephemeral_totp_key = _secrets.token_bytes(32), False
    else:
        totp_key, ephemeral_totp_key = resolve_totp_encryption_key()
    prev_totp_key = resolve_totp_previous_encryption_key()
    legacy_totp_keys: list[bytes] = []
    if prev_totp_key:
        legacy_totp_keys.append(prev_totp_key)
    # Retain previous bearer key solely to migrate existing pre-Stage-9 v1: secrets at startup.
    legacy_totp_keys.append(secret_key)

    ttl_minutes = int(os.environ.get("WIFISENSE_TOKEN_TTL_MINUTES", "60"))
    max_attempts = int(os.environ.get("WIFISENSE_MAX_LOGIN_ATTEMPTS", "5"))
    lockout_s = float(os.environ.get("WIFISENSE_LOCKOUT_SECONDS", "60"))

    from backend.database.totp_repo import TOTPRepository

    app.state.service = svc
    app.state.demo_mode = svc.demo_mode
    app.state.demo_root = demo_root
    app.state.token_manager = TokenManager(secret_key=secret_key, ttl_minutes=ttl_minutes)
    app.state.rate_limiter = LoginRateLimiter(
        max_attempts=max_attempts, base_lockout_seconds=lockout_s
    )
    app.state.totp_repo = TOTPRepository(
        db_path=resolved_db,
        master_key=totp_key,
        max_failures=max_attempts,
        lockout_seconds=int(lockout_s),
        legacy_keys=legacy_totp_keys,
    )
    if ephemeral_secret:
        svc.repo.add_log(
            "ephemeral_secret_generated",
            actor="system",
            level="WARNING",
            details={"note": "Set WIFISENSE_SECRET_KEY in .env for persistent sessions."},
        )
    if ephemeral_totp_key:
        svc.repo.add_log(
            "ephemeral_totp_key_generated",
            actor="system",
            level="WARNING",
            details={"note": "Set WIFISENSE_TOTP_ENCRYPTION_KEY in .env for persistent 2FA encryption."},
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def security_and_size_middleware(request: Request, call_next):
        content_len = request.headers.get("content-length")
        if content_len and content_len.isdigit():
            if int(content_len) > MAX_UI_FILE_BYTES + 65536:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Request payload exceeds 20 MB limit."},
                )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'self'"
        return response

    @app.exception_handler(Exception)
    async def generic_exception_handler(request: Request, exc: Exception):
        svc.repo.add_log(
            "unhandled_server_error",
            actor="system",
            level="ERROR",
            target=request.url.path,
            details={"error_type": type(exc).__name__},
        )
        return JSONResponse(status_code=500, content={"detail": "Internal server error."})

    # --- Public Endpoints ---
    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "demo_mode": svc.demo_mode,
            "signal_only_mode": svc.active_model is None,
            "demo_banner": DEMO_BANNER_TEXT if svc.demo_mode else None,
        }

    @app.post("/auth/login")
    def login(req: LoginRequest, request: Request) -> dict[str, Any]:
        client_host = request.client.host if request.client else "local"
        key = f"{req.username.strip()}:{client_host}"
        locked_for = app.state.rate_limiter.check_allowed(key)
        if locked_for is not None:
            svc.repo.add_log(
                "login_rate_limited",
                actor=req.username.strip(),
                level="WARNING",
                details={"retry_after_seconds": locked_for},
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Try again later.",
                headers={"Retry-After": str(locked_for)},
            )

        user = svc.repo.verify_user(req.username.strip(), req.password)
        if user is None:
            lock_s = app.state.rate_limiter.record_failure(key)
            svc.repo.add_log(
                "login_failed",
                actor=req.username.strip(),
                level="WARNING",
                details={"locked_seconds": lock_s},
            )
            if lock_s is not None:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many failed login attempts. Account temporarily locked.",
                    headers={"Retry-After": str(lock_s)},
                )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password.",
            )

        if svc.demo_mode and user.get("role") == "admin":
            svc.repo.add_log(
                "demo_admin_login_blocked",
                actor=user["username"],
                level="WARNING",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrator accounts are disabled in public demo mode.",
            )

        if not svc.demo_mode and app.state.totp_repo.is_enabled(user["username"]):
            if not (req.otp_code or req.recovery_code):
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={
                        "detail": "Two-factor verification code required.",
                        "two_factor_required": True,
                    },
                )
            ok_2fa, reason_2fa = app.state.totp_repo.verify_challenge(
                user["username"],
                otp_code=req.otp_code,
                recovery_code=req.recovery_code,
            )
            if not ok_2fa:
                app.state.rate_limiter.record_failure(key)
                if reason_2fa == "locked":
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail="Too many failed 2FA attempts. Temporarily locked.",
                    )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid authenticator or recovery code.",
                )

        app.state.rate_limiter.reset(key)
        token, exp = app.state.token_manager.create_token(user["username"], user["role"])
        svc.repo.add_log("login_success", actor=user["username"], details={"role": user["role"]})
        return {
            "authenticated": True,
            "access_token": token,
            "token_type": "bearer",
            "expires_at": exp,
            "user": user,
            "two_factor_enabled": app.state.totp_repo.is_enabled(user["username"]),
        }

    # --- Viewer+ Read Endpoints ---
    @app.get("/overview")
    def get_overview(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return svc.get_overview()

    @app.get("/hardware/status")
    def get_hardware_status(
        probe: bool = False,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        if probe:
            _block_demo("hardware serial probing")
        return svc.get_hardware_status(probe_stream=probe)

    @app.get("/live/status")
    def get_live_status(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return svc.get_live_status()

    @app.get("/live/latest")
    def get_live_latest(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if svc.latest_live_snapshot is None:
            return {"status": "no data", "snapshot": None, "live_status": svc.get_live_status()}
        return {
            "status": "ok",
            "snapshot": svc.latest_live_snapshot,
            "live_status": svc.get_live_status(),
        }

    @app.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        token = websocket.query_params.get("token", "")
        if not token:
            auth_h = websocket.headers.get("authorization", "")
            if auth_h.startswith("Bearer "):
                token = auth_h[7:].strip()
        try:
            claims = app.state.token_manager.verify_token(token)
        except ValueError:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        if svc.demo_mode and str(claims.get("role")) == "admin":
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
            return

        await websocket.accept()
        try:
            snap = svc.latest_live_snapshot
            await websocket.send_json(
                {
                    "status": "ok" if snap else "no data",
                    "snapshot": snap,
                    "live_status": svc.get_live_status(),
                }
            )
            while True:
                msg = await websocket.receive_text()
                if msg == "ping":
                    snap = svc.latest_live_snapshot
                    await websocket.send_json(
                        {
                            "status": "ok" if snap else "no data",
                            "snapshot": snap,
                            "live_status": svc.get_live_status(),
                        }
                    )
        except WebSocketDisconnect:
            return

    @app.get("/alerts")
    def list_alerts(
        limit: int = 200, user: dict[str, Any] = Depends(get_current_user)
    ) -> dict[str, Any]:
        active_rule, rule_note = svc._resolve_stage1_rule()  # noqa: SLF001
        return {
            "stage1_rule": active_rule,
            "stage1_rule_note": rule_note,
            "stats": svc.repo.count_alert_stats(),
            "alerts": svc.repo.list_alerts(limit=limit),
        }

    @app.get("/alerts/{alert_id}/reviews")
    def list_alert_reviews(
        alert_id: str, user: dict[str, Any] = Depends(get_current_user)
    ) -> dict[str, Any]:
        reviews = svc.repo.list_reviews(alert_id=alert_id)
        if user.get("role") not in {"admin", "reviewer"}:
            # Mask individual reviewer identities for read-only viewer role
            reviews = [
                {**r, "reviewer": "authorized_reviewer"} for r in reviews
            ]
        return {"alert_id": alert_id, "reviews": reviews}

    @app.get("/environments")
    def list_environments(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return {"environments": svc.repo.list_environments()}

    @app.get("/analytics")
    def get_analytics(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return svc.get_analytics()

    @app.get("/datasets")
    def list_datasets(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if svc.demo_mode:
            sessions = [
                s for s in svc.repo.list_sessions() if s.get("source_type") == DataSourceType.SIMULATED.value
            ]
            return {"sessions": sessions, "files": []}
        return {"sessions": svc.repo.list_sessions(), "files": svc.list_datasets()}

    @app.get("/datasets/preview")
    def preview_dataset(
        file_path: str,
        max_rows: int = 200,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        _block_demo("dataset file preview")
        try:
            return svc.preview_dataset_file(file_path, max_rows=max_rows)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Requested file not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/datasets/{session_id}/export")
    def export_session(
        session_id: str, user: dict[str, Any] = Depends(get_current_user)
    ) -> FileResponse:
        _block_demo("dataset download/export")
        sess = svc.repo.get_session(session_id)
        if not sess or not sess.get("data_path"):
            raise HTTPException(status_code=404, detail="Session or recording file not found.")
        p = Path(sess["data_path"]).resolve()
        if svc.datasets_dir.resolve() not in p.parents or not p.exists():
            raise HTTPException(status_code=404, detail="Recording file missing.")
        svc.repo.add_log("dataset_exported", actor=str(user["sub"]), target=session_id)
        return FileResponse(path=p, filename=p.name)

    @app.get("/exports/{export_name}.csv")
    def download_reviewer_csv(
        export_name: str,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> Response:
        with svc.repo._connect() as conn:  # noqa: SLF001
            try:
                csv_bytes, row_count, filename = build_reviewer_csv(
                    conn, export_name, demo_mode=svc.demo_mode
                )
            except KeyError as exc:
                raise HTTPException(status_code=404, detail="CSV export not found.") from exc
        svc.repo.add_log(
            "csv_export_downloaded",
            actor=str(user["sub"]),
            target=filename,
            details={"row_count": row_count, "demo_mode": svc.demo_mode},
        )
        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/models")
    def list_models(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        return {
            "active_version": svc.active_model_version,
            "previous_version": svc.previous_model_version,
            "model_status": svc.model_status,
            "model_diagnostics": svc.model_diagnostics,
            "honesty_label": MODEL_VERIFICATION_LABEL,
            "models": svc.repo.list_model_versions(),
        }

    @app.get("/settings")
    def get_settings(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        data: dict[str, Any] = {
            "hardware": svc.hw_cfg,
            "preprocessing": svc.pre_cfg.model_dump(),
            "verification": svc.ver_cfg.model_dump(),
            "alerts": svc.alert_cfg.model_dump(),
            "retention_days": svc.retention_days,
            "person_response_timeout_seconds": svc.person_response_timeout_seconds,
            "guardian_response_timeout_seconds": svc.guardian_response_timeout_seconds,
            "location": {
                "stale_seconds": svc.location_stale_seconds,
                "notify_include_coords": svc.location_notify_include_coords,
                "notify_precision_decimals": svc.location_notify_precision_decimals,
                "osm_lookup_enabled": svc.osm_lookup_enabled,
                "osm_lookup_consent_recorded": svc.osm_lookup_consent_recorded,
                "overpass_coord_precision": svc.osm_coord_precision,
            },
            "notification_channel": svc.notifier.config.public_status(),
        }
        if user.get("role") == "admin":
            data["users"] = svc.repo.list_users()
        return data

    # --- Reviewer+ Alert & Replay Actions ---
    @app.post("/alerts/{alert_id}/acknowledge")
    def acknowledge_alert(
        alert_id: str,
        req: AcknowledgeRequest,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        try:
            return svc.repo.acknowledge_alert(alert_id, actor=str(user["sub"]))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Alert not found.") from exc

    @app.post("/alerts/{alert_id}/review")
    def review_alert(
        alert_id: str,
        req: ReviewRequest,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        try:
            return svc.repo.review_alert(
                alert_id=alert_id,
                new_status=req.review_status,
                reviewer=str(user["sub"]),
                notes=req.notes,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Alert not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/pipeline/replay")
    def trigger_replay(
        req: ReplayRequest,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        if svc.demo_mode and (
            req.mode != "simulated_demo"
            or (req.source_type and req.source_type != DataSourceType.SIMULATED.value)
        ):
            _block_demo("file/non-simulated replay")
        actor = str(user["sub"])
        try:
            if req.mode == "simulated_demo":
                return svc.replay_simulated_demo(
                    seed=req.seed,
                    duration_seconds=req.duration_seconds,
                    actor=actor,
                )
            if req.mode == "file":
                if not req.file_path:
                    raise HTTPException(status_code=400, detail="file_path is required for file replay.")
                resolved = Path(req.file_path).resolve()
                if svc.datasets_dir.resolve() not in resolved.parents:
                    raise HTTPException(status_code=400, detail="Replay path must be inside datasets/ directory.")
                src = DataSourceType(req.source_type) if req.source_type else None
                return svc.replay_file(
                    file_path=resolved,
                    source_type=src,
                    max_frames=req.max_frames,
                    actor=actor,
                )
            raise HTTPException(status_code=400, detail="Unsupported replay mode.")
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Replay file not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/live/start")
    def start_live(
        req: LiveStartRequest,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        _block_demo("live ESP32 serial hardware streaming")
        try:
            return svc.start_live_monitoring(
                port=req.port,
                baud_rate=req.baud_rate,
                actor=str(user["sub"]),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/live/stop")
    def stop_live(
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        _block_demo("live hardware control")
        return svc.stop_live_monitoring(actor=str(user["sub"]))

    # --- Admin-Only Endpoints ---
    @app.post("/datasets/upload")
    async def upload_dataset(
        file: UploadFile = File(...),
        source_type: str = Form(...),
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("dataset upload")
        try:
            src = DataSourceType(source_type)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid source_type.") from exc
        content = await file.read()
        try:
            return svc.save_validated_upload(
                original_filename=file.filename or "",
                content=content,
                source_type=src,
                actor=str(user["sub"]),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/datasets/{session_id}/label")
    def label_session(
        session_id: str,
        req: AddLabelRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, str]:
        _block_demo("dataset labeling")
        if svc.repo.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="Session not found.")
        svc.repo.add_label(
            session_id=session_id,
            start_time_utc=req.start_time_utc,
            end_time_utc=req.end_time_utc,
            activity_label=req.activity_label,
            notes=req.notes,
        )
        svc.repo.add_log(
            "session_labeled",
            actor=str(user["sub"]),
            target=session_id,
            details={"activity_label": req.activity_label},
        )
        return {"status": "ok", "session_id": session_id, "activity_label": req.activity_label}

    @app.delete("/datasets/sessions/{session_id}")
    def delete_session(
        session_id: str,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("session deletion")
        deleted = svc.repo.delete_session(session_id, actor=str(user["sub"]))
        if not deleted:
            raise HTTPException(status_code=404, detail="Session not found.")
        return {"deleted": True, "session_id": session_id}

    @app.delete("/datasets/participants/{participant_id}")
    def delete_participant(
        participant_id: str,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("participant deletion")
        return svc.delete_participant(participant_id, actor=str(user["sub"]))

    @app.post("/models/switch")
    def switch_model(
        req: SwitchModelRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("model switching")
        try:
            return svc.switch_model(req.version, actor=str(user["sub"]))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Model version not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/models/rollback")
    def rollback_model(
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("model rollback")
        try:
            return svc.rollback_model(actor=str(user["sub"]))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Previous model version not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/environments")
    def save_environment(
        req: EnvironmentRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("room configuration")
        try:
            return svc.repo.upsert_environment(
                environment_id=req.environment_id,
                name=req.name,
                description=req.description,
                actor=str(user["sub"]),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/environments/{environment_id}")
    def remove_environment(
        environment_id: str,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("room deletion")
        try:
            deleted = svc.repo.delete_environment(environment_id, actor=str(user["sub"]))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if not deleted:
            raise HTTPException(status_code=404, detail="Room/environment not found.")
        return {"deleted": True, "environment_id": environment_id}

    @app.post("/settings")
    def update_settings(
        req: SettingsUpdateRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("settings updates")
        svc.update_runtime_settings(
            duplicate_suppression_seconds=req.duplicate_suppression_seconds,
            min_peak_change_rate=req.min_peak_change_rate,
            cooldown_seconds=req.cooldown_seconds,
            retention_days=req.retention_days,
            person_response_timeout_seconds=req.person_response_timeout_seconds,
            guardian_response_timeout_seconds=req.guardian_response_timeout_seconds,
            location_stale_seconds=req.location_stale_seconds,
            location_notify_include_coords=req.location_notify_include_coords,
            location_notify_precision_decimals=req.location_notify_precision_decimals,
            osm_lookup_enabled=req.osm_lookup_enabled,
            osm_lookup_consent_recorded=req.osm_lookup_consent_recorded,
            actor=str(user["sub"]),
        )
        svc.repo.add_log(
            "settings_updated",
            actor=str(user["sub"]),
            details=req.model_dump(exclude_none=True),
        )
        return get_settings(user)

    # --- Stages 5–7: Emergency Events, Person Confirmation, Guardians & Notifications ---
    @app.get("/events")
    def list_emergency_events(
        limit: int = 100, user: dict[str, Any] = Depends(get_current_user)
    ) -> dict[str, Any]:
        svc.process_person_timeouts(actor="events_poll")
        events = svc.emergency_repo.list_emergency_events(limit=limit)
        return {
            "events": events,
            "notification_channel": svc.notifier.config.public_status(),
            "person_response_timeout_seconds": svc.person_response_timeout_seconds,
            "guardian_response_timeout_seconds": svc.guardian_response_timeout_seconds,
        }

    @app.get("/events/{event_id}")
    def get_emergency_event_timeline(
        event_id: str, user: dict[str, Any] = Depends(get_current_user)
    ) -> dict[str, Any]:
        svc.process_person_timeouts(actor="event_detail")
        try:
            return svc.emergency_repo.get_event_timeline(event_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Emergency event not found.") from exc

    @app.post("/events/process-timeouts")
    def trigger_person_timeouts(
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        expired = svc.process_person_timeouts(actor=str(user["sub"]))
        return {"expired_count": len(expired), "expired_events": expired}

    @app.post("/events/{event_id}/person-response")
    def submit_person_response(
        event_id: str,
        req: PersonResponseRequest,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        try:
            return svc.submit_person_response(
                event_id=event_id,
                response=req.response,
                actor=str(user["sub"]),
                channel="dashboard_button",
                notes=req.notes,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Emergency event not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/events/{event_id}/notify")
    def notify_guardians(
        event_id: str,
        req: NotifyEventRequest,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        _block_demo("external email notifications")
        try:
            return svc.notify_guardians_for_event(
                event_id, trigger_reason=req.trigger_reason, actor=str(user["sub"])
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Emergency event not found.") from exc

    @app.post("/events/{event_id}/guardian-link")
    def create_guardian_response_link(
        event_id: str,
        req: GuardianLinkRequest,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        _block_demo("guardian response links")
        try:
            return svc.generate_guardian_link(
                event_id=event_id, guardian_id=req.guardian_id, actor=str(user["sub"])
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/events/{event_id}/guardian-response")
    def submit_guardian_response_auth(
        event_id: str,
        req: GuardianActionRequest,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        try:
            return svc.emergency_repo.record_guardian_response(
                event_id=event_id,
                guardian_id=req.guardian_id,
                guardian_label=(req.guardian_label or str(user["sub"])).strip(),
                action=req.action,
                person_contacted=req.person_contacted,
                person_safety_verified=req.person_safety_verified,
                assistance_still_required=req.assistance_still_required,
                hospital_name=req.hospital_name,
                hospital_address=req.hospital_address,
                hospital_contact=req.hospital_contact,
                hospital_location_note=req.hospital_location_note,
                notes=req.notes,
                actor=str(user["sub"]),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Emergency event not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- Token-Authenticated Expiring Guardian Response Link Endpoints ---
    @app.get("/guardian-response/{token}")
    def view_guardian_link_event(token: str) -> dict[str, Any]:
        _block_demo("external guardian links")
        try:
            return svc.get_guardian_event_by_token(token)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    @app.post("/guardian-response/{token}")
    def respond_via_guardian_link(token: str, req: GuardianActionRequest) -> dict[str, Any]:
        _block_demo("external guardian links")
        try:
            return svc.submit_guardian_response_by_token(
                raw_token=token,
                action=req.action,
                person_contacted=req.person_contacted,
                person_safety_verified=req.person_safety_verified,
                assistance_still_required=req.assistance_still_required,
                hospital_name=req.hospital_name,
                hospital_address=req.hospital_address,
                hospital_contact=req.hospital_contact,
                hospital_location_note=req.hospital_location_note,
                notes=req.notes,
            )
        except ValueError as exc:
            msg = str(exc)
            code = 401 if ("token" in msg.lower() or "link" in msg.lower()) else 400
            raise HTTPException(status_code=code, detail=msg) from exc

    # --- Guardian Registry & Associations (PII masked for viewer) ---
    @app.get("/guardians")
    def list_guardians(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        redact = user.get("role") not in {"admin", "reviewer"}
        return {
            "guardians": svc.emergency_repo.list_guardians(redact_pii=redact),
            "notification_channel": svc.notifier.config.public_status(),
        }

    @app.post("/guardians")
    def create_guardian(
        req: GuardianCreateRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("guardian profile creation")
        try:
            return svc.emergency_repo.create_guardian(
                full_name=req.full_name,
                relationship=req.relationship,
                email=req.email,
                phone=req.phone,
                preferred_channel=req.preferred_channel,
                notify_on_possible_fall=req.notify_on_possible_fall,
                notify_on_needs_help=req.notify_on_needs_help,
                notify_on_unresponsive=req.notify_on_unresponsive,
                notes=req.notes,
                actor=str(user["sub"]),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/guardians/{guardian_id}")
    def update_guardian(
        guardian_id: str,
        req: GuardianUpdateRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("guardian profile edits")
        try:
            return svc.emergency_repo.update_guardian(
                guardian_id,
                full_name=req.full_name,
                relationship=req.relationship,
                email=req.email,
                phone=req.phone,
                preferred_channel=req.preferred_channel,
                notify_on_possible_fall=req.notify_on_possible_fall,
                notify_on_needs_help=req.notify_on_needs_help,
                notify_on_unresponsive=req.notify_on_unresponsive,
                is_active=req.is_active,
                notes=req.notes,
                actor=str(user["sub"]),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Guardian not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/guardians/{guardian_id}/verify")
    def verify_guardian(
        guardian_id: str,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("guardian verification")
        try:
            return svc.emergency_repo.mark_guardian_verified(guardian_id, actor=str(user["sub"]))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Guardian not found.") from exc

    @app.delete("/guardians/{guardian_id}")
    def delete_guardian(
        guardian_id: str,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("guardian deletion")
        deleted = svc.emergency_repo.delete_guardian(guardian_id, actor=str(user["sub"]))
        if not deleted:
            raise HTTPException(status_code=404, detail="Guardian not found.")
        return {"deleted": True, "guardian_id": guardian_id}

    @app.get("/guardian-assignments")
    def list_guardian_assignments(
        participant_id: Optional[str] = None,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        return {"assignments": svc.emergency_repo.list_assignments(participant_id=participant_id)}

    @app.post("/guardian-assignments")
    def assign_guardian(
        req: GuardianAssignRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("guardian assignment")
        try:
            return svc.emergency_repo.assign_guardian(
                guardian_id=req.guardian_id,
                participant_id=req.participant_id,
                priority=req.priority,
                actor=str(user["sub"]),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Guardian not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/guardian-assignments/{guardian_id}/{participant_id}")
    def remove_guardian_assignment(
        guardian_id: str,
        participant_id: str,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("guardian unassignment")
        deleted = svc.emergency_repo.remove_assignment(
            guardian_id, participant_id, actor=str(user["sub"])
        )
        if not deleted:
            raise HTTPException(status_code=404, detail="Assignment not found.")
        return {"deleted": True, "guardian_id": guardian_id, "participant_id": participant_id}

    @app.get("/notifications")
    def list_notifications(
        event_id: Optional[str] = None,
        limit: int = 200,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        return {
            "channel_status": svc.notifier.config.public_status(),
            "notifications": svc.emergency_repo.list_notification_logs(
                event_id=event_id, limit=limit
            ),
        }

    @app.get("/notifications/status")
    def notification_channel_status(
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        return svc.notifier.config.public_status()

    @app.get("/database/migrations")
    def list_migrations(
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("database migrations inspection")
        return {"migrations": svc.emergency_repo.applied_migrations()}

    # --- Stage 8: Consented Locations & Verified Hospital Directory ---
    @app.get("/locations")
    def list_locations(
        participant_id: Optional[str] = None,
        limit: int = 50,
        stale_threshold_seconds: Optional[float] = None,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        if svc.demo_mode:
            return {"stale_threshold_seconds": svc.location_stale_seconds, "locations": [], "demo_mode": True}
        redact = user.get("role") not in {"admin", "reviewer"}
        effective_stale = (
            max(1.0, float(stale_threshold_seconds))
            if stale_threshold_seconds is not None
            else svc.location_stale_seconds
        )
        return {
            "stale_threshold_seconds": effective_stale,
            "locations": svc.loc_repo.list_locations(
                participant_id=participant_id,
                limit=limit,
                actor=str(user["sub"]),
                redact_coords=redact,
                stale_threshold_seconds=effective_stale,
            ),
        }

    @app.post("/locations")
    def record_location(
        req: LocationCreateRequest,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        _block_demo("location recording")
        try:
            return svc.loc_repo.record_location(
                location_type=req.location_type,
                participant_id=req.participant_id,
                environment_id=req.environment_id,
                latitude=req.latitude,
                longitude=req.longitude,
                accuracy_meters=req.accuracy_meters,
                source_label=req.source_label,
                consent_recorded=req.consent_recorded,
                notes=req.notes,
                actor=str(user["sub"]),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/locations/{record_id}")
    def delete_location(
        record_id: str,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("location deletion")
        if not svc.loc_repo.delete_location(record_id, actor=str(user["sub"])):
            raise HTTPException(status_code=404, detail="Location record not found.")
        return {"deleted": True, "record_id": record_id}

    @app.get("/locations/access-logs")
    def list_location_access_logs(
        limit: int = 100,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("location access logs")
        return {"logs": svc.loc_repo.list_location_access_logs(limit=limit)}

    @app.get("/hospitals")
    def list_hospitals(
        ref_lat: Optional[float] = None,
        ref_lon: Optional[float] = None,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        _block_demo("hospital directory lookup")
        from backend.services.location_hospital import HOSPITAL_DISCIPLINE_NOTE

        try:
            items = svc.loc_repo.list_hospitals(ref_lat=ref_lat, ref_lon=ref_lon)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "hospitals": items,
            "osm_lookup_enabled": svc.osm_lookup_enabled,
            "osm_lookup_consent_recorded": svc.osm_lookup_consent_recorded,
            "disclaimer": HOSPITAL_DISCIPLINE_NOTE,
        }

    @app.post("/hospitals")
    def create_hospital(
        req: HospitalCreateRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("hospital directory edits")
        try:
            return svc.loc_repo.add_hospital(
                name=req.name,
                address=req.address,
                phone=req.phone,
                latitude=req.latitude,
                longitude=req.longitude,
                emergency_dept_note=req.emergency_dept_note,
                source_label="MANUAL_VERIFIED",
                is_verified=req.is_verified,
                actor=str(user["sub"]),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/hospitals/{hospital_id}")
    def delete_hospital(
        hospital_id: str,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("hospital deletion")
        if not svc.loc_repo.delete_hospital(hospital_id):
            raise HTTPException(status_code=404, detail="Hospital not found.")
        return {"deleted": True, "hospital_id": hospital_id}

    @app.get("/hospitals/search-osm")
    def search_osm_hospitals(
        latitude: float,
        longitude: float,
        radius_meters: int = 5000,
        consent_documented: bool = False,
        user: dict[str, Any] = Depends(require_roles("admin", "reviewer")),
    ) -> dict[str, Any]:
        _block_demo("external OpenStreetMap lookup")
        from backend.services.location_hospital import query_overpass_hospitals

        effective_consent = bool(consent_documented and svc.osm_lookup_consent_recorded)
        try:
            res = query_overpass_hospitals(
                latitude=latitude,
                longitude=longitude,
                radius_meters=radius_meters,
                enabled=svc.osm_lookup_enabled,
                consent_documented=effective_consent,
                coord_precision=svc.osm_coord_precision,
            )
            svc.repo.add_log(
                "osm_hospital_lookup",
                actor=str(user["sub"]),
                details={
                    "enabled": bool(svc.osm_lookup_enabled),
                    "consent_documented": effective_consent,
                    "result_count": len(res.get("results", [])),
                },
            )
            return res
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- Stage 9: Optional TOTP Two-Factor Authentication ---
    @app.get("/auth/2fa/status")
    def totp_status(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if svc.demo_mode:
            return {
                "username": str(user["sub"]),
                "is_enabled": False,
                "pending_setup": False,
                "enabled_at_utc": None,
                "unused_recovery_codes": 0,
                "demo_disabled": True,
            }
        return app.state.totp_repo.status(str(user["sub"]))

    @app.post("/auth/2fa/setup")
    def totp_setup(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        _block_demo("two-factor authentication setup")
        return app.state.totp_repo.begin_setup(str(user["sub"]))

    @app.post("/auth/2fa/enable")
    def totp_enable(
        req: TOTPVerifyRequest,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        _block_demo("two-factor authentication setup")
        try:
            return app.state.totp_repo.confirm_setup(str(user["sub"]), req.otp_code)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/auth/2fa/regenerate-recovery")
    def totp_regen_recovery(
        req: TOTPVerifyRequest,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        _block_demo("two-factor recovery code regeneration")
        username = str(user["sub"])
        ok, reason = app.state.totp_repo.verify_challenge(username, otp_code=req.otp_code)
        if not ok:
            svc.repo.add_log(
                "totp_regenerate_failed",
                actor=username,
                level="WARNING",
                details={"reason": reason},
            )
            raise HTTPException(
                status_code=401 if reason != "locked" else 429,
                detail="Invalid authenticator code." if reason != "locked" else "Too many failed 2FA attempts.",
            )
        codes = app.state.totp_repo.regenerate_recovery_codes(username)
        return {"username": username, "recovery_codes": codes}

    @app.post("/auth/2fa/disable")
    def totp_disable(
        req: TOTPVerifyRequest,
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        _block_demo("two-factor authentication management")
        username = str(user["sub"])
        ok, reason = app.state.totp_repo.verify_challenge(username, otp_code=req.otp_code)
        if not ok:
            svc.repo.add_log(
                "totp_disable_failed",
                actor=username,
                level="WARNING",
                details={"reason": reason},
            )
            raise HTTPException(
                status_code=401 if reason != "locked" else 429,
                detail="Invalid authenticator code." if reason != "locked" else "Too many failed 2FA attempts.",
            )
        app.state.totp_repo.disable(username, actor=username, reason="self_disable")
        return {"username": username, "is_enabled": False}

    @app.post("/users/{username}/2fa/disable")
    def admin_reset_user_2fa(
        username: str,
        req: AdminReset2FARequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("admin 2FA reset")
        admin_username = str(user["sub"])
        reauth_method: Optional[str] = None
        if req.admin_password:
            verified = svc.repo.verify_user(admin_username, req.admin_password)
            if verified is None:
                svc.repo.add_log(
                    "totp_admin_reset_denied",
                    actor=admin_username,
                    level="WARNING",
                    target=username,
                    details={"reason": "invalid_admin_password"},
                )
                raise HTTPException(status_code=401, detail="Invalid administrator password.")
            reauth_method = "admin_password"
        elif req.admin_otp_code:
            if not app.state.totp_repo.is_enabled(admin_username):
                svc.repo.add_log(
                    "totp_admin_reset_denied",
                    actor=admin_username,
                    level="WARNING",
                    target=username,
                    details={"reason": "admin_2fa_not_enabled"},
                )
                raise HTTPException(
                    status_code=401,
                    detail="Admin password is required (administrator 2FA is not enabled).",
                )
            ok, reason = app.state.totp_repo.verify_challenge(
                admin_username, otp_code=req.admin_otp_code, window=0
            )
            if not ok:
                svc.repo.add_log(
                    "totp_admin_reset_denied",
                    actor=admin_username,
                    level="WARNING",
                    target=username,
                    details={"reason": reason},
                )
                raise HTTPException(
                    status_code=429 if reason == "locked" else 401,
                    detail="Too many failed 2FA attempts." if reason == "locked" else "Fresh authenticator code required.",
                )
            reauth_method = "admin_fresh_totp"
        else:
            svc.repo.add_log(
                "totp_admin_reset_denied",
                actor=admin_username,
                level="WARNING",
                target=username,
                details={"reason": "missing_recent_reauth"},
            )
            raise HTTPException(
                status_code=401,
                detail="Recent administrator re-authentication required (provide admin_password or fresh admin_otp_code).",
            )

        disabled = app.state.totp_repo.disable(
            username,
            actor=admin_username,
            reason="admin_reset",
            reauth_method=reauth_method,
        )
        return {"username": username, "disabled": disabled, "reauth_method": reauth_method}

    @app.post("/users")
    def create_user(
        req: CreateUserRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("user creation")
        try:
            return svc.repo.create_user(
                req.username, req.password, req.role, actor=str(user["sub"])
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/retention/purge")
    def purge_retention(
        req: PurgeRequest,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("retention purge")
        try:
            return svc.purge_retention(
                retention_days=req.retention_days,
                dry_run=req.dry_run,
                actor=str(user["sub"]),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/database/backup")
    def backup_database(
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, str]:
        _block_demo("database backup")
        dest = svc.datasets_dir / "backups" / "wifisense_backup.db"
        out = svc.repo.backup_database(dest)
        return {"backup_path": str(out)}

    @app.get("/logs")
    def list_logs(
        limit: int = 100,
        user: dict[str, Any] = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        _block_demo("audit logs")
        return {"logs": svc.repo.list_logs(limit=limit)}

    return app


def __getattr__(name: str) -> Any:
    if name == "app":
        return create_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
