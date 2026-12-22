"""Thin authenticated HTTP client connecting Streamlit strictly to FastAPI."""

from __future__ import annotations

from typing import Any, Optional

import httpx


class WiFiSenseAPIClient:
    """HTTP client talking exclusively to the FastAPI backend."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        token: Optional[str] = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        if self.token:
            return {"Authorization": f"Bearer {self.token}"}
        return {}

    def _client(self) -> httpx.Client:
        # Local single-machine API traffic must bypass environment HTTP(S)_PROXY settings.
        return httpx.Client(timeout=self.timeout, trust_env=False)

    def _get(self, path: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        with self._client() as client:
            resp = client.get(f"{self.base_url}{path}", params=params, headers=self._headers())
            resp.raise_for_status()
            return resp.json()

    def _post(self, path: str, json_body: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        with self._client() as client:
            resp = client.post(
                f"{self.base_url}{path}", json=json_body or {}, headers=self._headers()
            )
            resp.raise_for_status()
            return resp.json()

    def _delete(self, path: str) -> dict[str, Any]:
        with self._client() as client:
            resp = client.delete(f"{self.base_url}{path}", headers=self._headers())
            resp.raise_for_status()
            return resp.json()

    def health(self) -> dict[str, Any]:
        return self._get("/health")

    def login(
        self,
        username: str,
        password: str,
        otp_code: Optional[str] = None,
        recovery_code: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"username": username, "password": password}
        if otp_code:
            body["otp_code"] = otp_code.strip()
        if recovery_code:
            body["recovery_code"] = recovery_code.strip()
        return self._post("/auth/login", body)

    def overview(self) -> dict[str, Any]:
        return self._get("/overview")

    def live_latest(self) -> dict[str, Any]:
        return self._get("/live/latest")

    def trigger_simulated_replay(
        self, seed: int = 101, duration_seconds: float = 45.0
    ) -> dict[str, Any]:
        return self._post(
            "/pipeline/replay",
            {"mode": "simulated_demo", "seed": seed, "duration_seconds": duration_seconds},
        )

    def trigger_file_replay(
        self, file_path: str, source_type: Optional[str] = None
    ) -> dict[str, Any]:
        return self._post(
            "/pipeline/replay",
            {"mode": "file", "file_path": file_path, "source_type": source_type},
        )

    def alerts(self) -> dict[str, Any]:
        return self._get("/alerts")

    def acknowledge_alert(self, alert_id: str) -> dict[str, Any]:
        return self._post(f"/alerts/{alert_id}/acknowledge", {})

    def review_alert(
        self, alert_id: str, review_status: str, notes: str = ""
    ) -> dict[str, Any]:
        return self._post(
            f"/alerts/{alert_id}/review",
            {"review_status": review_status, "notes": notes},
        )

    def analytics(self) -> dict[str, Any]:
        return self._get("/analytics")

    def datasets(self) -> dict[str, Any]:
        return self._get("/datasets")

    def preview_dataset(self, file_path: str, max_rows: int = 200) -> dict[str, Any]:
        return self._get("/datasets/preview", {"file_path": file_path, "max_rows": max_rows})

    def upload_dataset(self, filename: str, content: bytes, source_type: str) -> dict[str, Any]:
        with self._client() as client:
            resp = client.post(
                f"{self.base_url}/datasets/upload",
                files={"file": (filename, content)},
                data={"source_type": source_type},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def upload_demo_csv_replay(
        self, filename: str, content: bytes, max_frames: int = 3600
    ) -> dict[str, Any]:
        with self._client() as client:
            resp = client.post(
                f"{self.base_url}/pipeline/upload-demo-csv",
                files={"file": (filename, content)},
                data={"max_frames": str(int(max_frames))},
                headers=self._headers(),
            )
            resp.raise_for_status()
            return resp.json()

    def label_session(
        self, session_id: str, start_utc: str, end_utc: str, label: str, notes: str = ""
    ) -> dict[str, Any]:
        return self._post(
            f"/datasets/{session_id}/label",
            {
                "start_time_utc": start_utc,
                "end_time_utc": end_utc,
                "activity_label": label,
                "notes": notes,
            },
        )

    def delete_participant(self, participant_id: str) -> dict[str, Any]:
        return self._delete(f"/datasets/participants/{participant_id}")

    def models(self) -> dict[str, Any]:
        return self._get("/models")

    def switch_model(self, version: str) -> dict[str, Any]:
        return self._post("/models/switch", {"version": version})

    def rollback_model(self) -> dict[str, Any]:
        return self._post("/models/rollback", {})

    def settings(self) -> dict[str, Any]:
        return self._get("/settings")

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/settings", payload)

    def create_user(self, username: str, password: str, role: str) -> dict[str, Any]:
        return self._post(
            "/users", {"username": username, "password": password, "role": role}
        )

    def purge_retention(self, retention_days: int, dry_run: bool = True) -> dict[str, Any]:
        return self._post(
            "/retention/purge", {"retention_days": retention_days, "dry_run": dry_run}
        )

    def backup_database(self) -> dict[str, Any]:
        return self._post("/database/backup")

    def logs(self) -> dict[str, Any]:
        return self._get("/logs")

    def hardware_status(self, probe: bool = False) -> dict[str, Any]:
        return self._get("/hardware/status", {"probe": str(probe).lower()})

    def live_status(self) -> dict[str, Any]:
        return self._get("/live/status")

    def start_live(
        self, port: Optional[str] = None, baud_rate: Optional[int] = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if port:
            body["port"] = port
        if baud_rate is not None:
            body["baud_rate"] = int(baud_rate)
        return self._post("/live/start", body)

    def stop_live(self) -> dict[str, Any]:
        return self._post("/live/stop", {})

    def alert_reviews(self, alert_id: str) -> dict[str, Any]:
        return self._get(f"/alerts/{alert_id}/reviews")

    def environments(self) -> dict[str, Any]:
        return self._get("/environments")

    def save_environment(
        self, environment_id: str, name: str, description: str = ""
    ) -> dict[str, Any]:
        return self._post(
            "/environments",
            {
                "environment_id": environment_id,
                "name": name,
                "description": description,
            },
        )

    def delete_environment(self, environment_id: str) -> dict[str, Any]:
        return self._delete(f"/environments/{environment_id}")

    def export_session(self, session_id: str) -> tuple[bytes, str]:
        with self._client() as client:
            resp = client.get(
                f"{self.base_url}/datasets/{session_id}/export",
                headers=self._headers(),
            )
            resp.raise_for_status()
            disp = resp.headers.get("content-disposition", "")
            filename = f"{session_id}.jsonl"
            if "filename=" in disp:
                filename = disp.split("filename=", 1)[1].strip().strip('"')
            return resp.content, filename

    def delete_session(self, session_id: str) -> dict[str, Any]:
        return self._delete(f"/datasets/sessions/{session_id}")

    # --- Stages 5–7: Person Confirmation, Guardians, Responses & Notifications ---
    def events(self, limit: int = 100) -> dict[str, Any]:
        return self._get("/events", {"limit": limit})

    def event_timeline(self, event_id: str) -> dict[str, Any]:
        return self._get(f"/events/{event_id}")

    def process_timeouts(self) -> dict[str, Any]:
        return self._post("/events/process-timeouts", {})

    def submit_person_response(
        self, event_id: str, response: str, notes: str = ""
    ) -> dict[str, Any]:
        return self._post(
            f"/events/{event_id}/person-response",
            {"response": response, "notes": notes},
        )

    def notify_event_guardians(
        self, event_id: str, trigger_reason: str = "manual_test"
    ) -> dict[str, Any]:
        return self._post(
            f"/events/{event_id}/notify",
            {"trigger_reason": trigger_reason},
        )

    def create_guardian_link(self, event_id: str, guardian_id: str) -> dict[str, Any]:
        return self._post(
            f"/events/{event_id}/guardian-link",
            {"guardian_id": guardian_id},
        )

    def submit_guardian_response(
        self, event_id: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return self._post(f"/events/{event_id}/guardian-response", payload)

    def get_guardian_event_by_token(self, token: str) -> dict[str, Any]:
        return self._get(f"/guardian-response/{token}")

    def submit_guardian_response_by_token(
        self, token: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return self._post(f"/guardian-response/{token}", payload)

    def guardians(self) -> dict[str, Any]:
        return self._get("/guardians")

    def create_guardian(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/guardians", payload)

    def update_guardian(self, guardian_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post(f"/guardians/{guardian_id}", payload)

    def verify_guardian(self, guardian_id: str) -> dict[str, Any]:
        return self._post(f"/guardians/{guardian_id}/verify", {})

    def delete_guardian(self, guardian_id: str) -> dict[str, Any]:
        return self._delete(f"/guardians/{guardian_id}")

    def guardian_assignments(self, participant_id: Optional[str] = None) -> dict[str, Any]:
        params = {"participant_id": participant_id} if participant_id else None
        return self._get("/guardian-assignments", params=params)

    def assign_guardian(
        self, guardian_id: str, participant_id: str, priority: int = 1
    ) -> dict[str, Any]:
        return self._post(
            "/guardian-assignments",
            {
                "guardian_id": guardian_id,
                "participant_id": participant_id,
                "priority": int(priority),
            },
        )

    def remove_guardian_assignment(
        self, guardian_id: str, participant_id: str
    ) -> dict[str, Any]:
        return self._delete(f"/guardian-assignments/{guardian_id}/{participant_id}")

    def notifications(self, event_id: Optional[str] = None) -> dict[str, Any]:
        params = {"event_id": event_id} if event_id else None
        return self._get("/notifications", params=params)

    def notification_status(self) -> dict[str, Any]:
        return self._get("/notifications/status")

    def migrations(self) -> dict[str, Any]:
        return self._get("/database/migrations")

    # --- Stage 8: Locations & Verified Hospital Directory ---
    def locations(self, participant_id: Optional[str] = None, limit: int = 50) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if participant_id:
            params["participant_id"] = participant_id
        return self._get("/locations", params=params)

    def record_location(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/locations", payload)

    def delete_location(self, record_id: str) -> dict[str, Any]:
        return self._delete(f"/locations/{record_id}")

    def location_access_logs(self, limit: int = 100) -> dict[str, Any]:
        return self._get("/locations/access-logs", {"limit": limit})

    def hospitals(
        self, ref_lat: Optional[float] = None, ref_lon: Optional[float] = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if ref_lat is not None and ref_lon is not None:
            params["ref_lat"] = ref_lat
            params["ref_lon"] = ref_lon
        return self._get("/hospitals", params=params or None)

    def add_hospital(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/hospitals", payload)

    def delete_hospital(self, hospital_id: str) -> dict[str, Any]:
        return self._delete(f"/hospitals/{hospital_id}")

    def search_osm_hospitals(
        self,
        latitude: float,
        longitude: float,
        radius_meters: int = 5000,
        *,
        consent_documented: bool = False,
    ) -> dict[str, Any]:
        return self._get(
            "/hospitals/search-osm",
            {
                "latitude": latitude,
                "longitude": longitude,
                "radius_meters": radius_meters,
                "consent_documented": str(bool(consent_documented)).lower(),
            },
        )

    # --- Stage 9: Optional TOTP Two-Factor Authentication ---
    def totp_status(self) -> dict[str, Any]:
        return self._get("/auth/2fa/status")

    def totp_setup(self) -> dict[str, Any]:
        return self._post("/auth/2fa/setup", {})

    def totp_enable(self, otp_code: str) -> dict[str, Any]:
        return self._post("/auth/2fa/enable", {"otp_code": otp_code})

    def totp_regenerate_recovery(self, otp_code: str) -> dict[str, Any]:
        return self._post("/auth/2fa/regenerate-recovery", {"otp_code": otp_code})

    def totp_disable(self, otp_code: str) -> dict[str, Any]:
        return self._post("/auth/2fa/disable", {"otp_code": otp_code})

    def admin_reset_user_2fa(
        self,
        username: str,
        *,
        admin_password: Optional[str] = None,
        admin_otp_code: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if admin_password:
            body["admin_password"] = admin_password
        if admin_otp_code:
            body["admin_otp_code"] = admin_otp_code
        return self._post(f"/users/{username}/2fa/disable", body)
