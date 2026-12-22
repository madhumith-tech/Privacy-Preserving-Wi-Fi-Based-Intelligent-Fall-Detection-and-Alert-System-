"""Honest location management, verified local hospital directory, and optional OSM Overpass lookup.

Strict rules:
- NEVER invent GPS coordinates or hospital names/addresses/numbers.
- GPS coordinates require explicit consent_recorded=True and valid lat/lon bounds.
- External OpenStreetMap Overpass lookup is DISABLED by default unless explicitly
  enabled via WIFISENSE_ENABLE_OSM_HOSPITAL_LOOKUP=true.
- Always preserves a manual-contact fallback disclaimer.
"""

from __future__ import annotations

import math
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional
from urllib.parse import quote

import httpx

from backend.database.schema import init_database

HOSPITAL_DISCIPLINE_NOTE = (
    "No automated hospital acceptance or ambulance dispatch integration is active. "
    "Always call local emergency services or your chosen hospital directly if urgent help is needed."
)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km between two verified WGS84 coordinates."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(min(1.0, math.sqrt(a))), 2)


def build_maps_url(
    *,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    address: Optional[str] = None,
    name: Optional[str] = None,
) -> Optional[str]:
    """Build a safe OpenStreetMap or Google Maps link ONLY when real coordinates or address exist."""
    if latitude is not None and longitude is not None:
        return f"https://www.openstreetmap.org/?mlat={latitude:.6f}&mlon={longitude:.6f}#map=16/{latitude:.6f}/{longitude:.6f}"
    query = " ".join(p.strip() for p in (name or "", address or "") if p and p.strip())
    if query:
        return f"https://www.openstreetmap.org/search?query={quote(query)}"
    return None


def validate_coordinates(latitude: Optional[float], longitude: Optional[float]) -> None:
    if (latitude is None) != (longitude is None):
        raise ValueError("Both latitude and longitude must be provided together.")
    if latitude is not None and longitude is not None:
        if not (-90.0 <= float(latitude) <= 90.0):
            raise ValueError("latitude must be between -90 and 90.")
        if not (-180.0 <= float(longitude) <= 180.0):
            raise ValueError("longitude must be between -180 and 180.")


def osm_lookup_enabled() -> bool:
    return os.environ.get("WIFISENSE_ENABLE_OSM_HOSPITAL_LOOKUP", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def overpass_endpoint() -> str:
    return os.environ.get(
        "WIFISENSE_OVERPASS_URL", "https://overpass-api.de/api/interpreter"
    ).strip()


class LocationHospitalRepository:
    """Thread-safe SQLite repository for Stage 8 location & hospital records."""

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

    def _log_access(
        self,
        conn: sqlite3.Connection,
        *,
        actor: str,
        target_type: str,
        target_id: Optional[str],
        reason: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO location_access_logs (timestamp_utc, actor, target_type, target_id, reason)
            VALUES (?, ?, ?, ?, ?)
            """,
            (_utc_iso(), actor, target_type, target_id, reason),
        )

    def record_location(
        self,
        *,
        location_type: str,
        participant_id: Optional[str] = None,
        environment_id: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        accuracy_meters: Optional[float] = None,
        source_label: str = "manual_entry",
        consent_recorded: bool = False,
        notes: Optional[str] = None,
        actor: str = "admin",
    ) -> dict[str, Any]:
        if location_type not in {"gps", "configured_room", "unknown"}:
            raise ValueError(f"Unsupported location_type: {location_type!r}")
        if location_type == "gps":
            if not consent_recorded:
                raise ValueError(
                    "Explicit user consent (consent_recorded=True) is required before storing GPS coordinates."
                )
            if latitude is None or longitude is None:
                raise ValueError("GPS location requires both latitude and longitude.")
            validate_coordinates(latitude, longitude)
        elif location_type == "configured_room":
            if not (environment_id or "").strip():
                raise ValueError("configured_room location requires an environment_id.")
            latitude = None
            longitude = None
            accuracy_meters = None
        else:
            latitude = None
            longitude = None
            accuracy_meters = None

        rec_id = f"loc_{uuid.uuid4().hex[:12]}"
        now = _utc_iso()
        pid = (participant_id or "").strip() or None
        eid = (environment_id or "").strip() or None

        with self._connect() as conn:
            if pid:
                conn.execute(
                    "INSERT OR IGNORE INTO participants (participant_id, consent_recorded, created_at_utc) VALUES (?, ?, ?)",
                    (pid, int(consent_recorded), now),
                )
            conn.execute(
                """
                INSERT INTO location_records (
                    record_id, participant_id, environment_id, location_type,
                    latitude, longitude, accuracy_meters, source_label,
                    consent_recorded, notes, recorded_by, recorded_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec_id,
                    pid,
                    eid,
                    location_type,
                    latitude,
                    longitude,
                    accuracy_meters,
                    source_label.strip() or "manual_entry",
                    int(consent_recorded),
                    (notes or "").strip() or None,
                    actor,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM location_records WHERE record_id = ?", (rec_id,)
            ).fetchone()
        return self._enrich_location(dict(row))

    def _enrich_location(self, d: dict[str, Any], *, redact_coords: bool = False) -> dict[str, Any]:
        out = dict(d)
        if redact_coords:
            out["latitude"] = None
            out["longitude"] = None
            out["maps_url"] = None
            out["coordinates_redacted"] = d.get("latitude") is not None
        else:
            out["maps_url"] = build_maps_url(
                latitude=out.get("latitude"),
                longitude=out.get("longitude"),
            )
            out["coordinates_redacted"] = False
        return out

    def list_locations(
        self,
        *,
        participant_id: Optional[str] = None,
        limit: int = 50,
        actor: str = "system",
        redact_coords: bool = False,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if participant_id:
                rows = conn.execute(
                    "SELECT * FROM location_records WHERE participant_id = ? ORDER BY recorded_at_utc DESC LIMIT ?",
                    (participant_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM location_records ORDER BY recorded_at_utc DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            if not redact_coords and rows:
                self._log_access(
                    conn,
                    actor=actor,
                    target_type="location_records",
                    target_id=participant_id or "all",
                    reason="authorized_location_read",
                )
            return [self._enrich_location(dict(r), redact_coords=redact_coords) for r in rows]

    def delete_location(self, record_id: str, actor: str = "admin") -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM location_records WHERE record_id = ?", (record_id,))
            deleted = cur.rowcount > 0
            if deleted:
                self._log_access(
                    conn,
                    actor=actor,
                    target_type="location_record_deleted",
                    target_id=record_id,
                    reason="admin_delete",
                )
            return deleted

    def list_location_access_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM location_access_logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Verified Local Hospital Directory ---
    def add_hospital(
        self,
        *,
        name: str,
        address: Optional[str] = None,
        phone: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        emergency_dept_note: Optional[str] = None,
        source_label: str = "MANUAL_VERIFIED",
        is_verified: bool = True,
        actor: str = "admin",
    ) -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Hospital name is required.")
        if source_label not in {"MANUAL_VERIFIED", "OPENSTREETMAP_OVERPASS"}:
            raise ValueError(f"Invalid source_label: {source_label!r}")
        validate_coordinates(latitude, longitude)

        hid = f"hosp_{uuid.uuid4().hex[:10]}"
        now = _utc_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO hospital_directory (
                    hospital_id, name, address, phone, latitude, longitude,
                    emergency_dept_note, source_label, is_verified, is_active,
                    created_by, created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    hid,
                    clean_name,
                    (address or "").strip() or None,
                    (phone or "").strip() or None,
                    latitude,
                    longitude,
                    (emergency_dept_note or "").strip() or None,
                    source_label,
                    int(is_verified),
                    actor,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM hospital_directory WHERE hospital_id = ?", (hid,)
            ).fetchone()
        return self._enrich_hospital(dict(row))

    def _enrich_hospital(
        self,
        d: dict[str, Any],
        *,
        ref_lat: Optional[float] = None,
        ref_lon: Optional[float] = None,
    ) -> dict[str, Any]:
        out = dict(d)
        out["maps_url"] = build_maps_url(
            latitude=out.get("latitude"),
            longitude=out.get("longitude"),
            address=out.get("address"),
            name=out.get("name"),
        )
        if (
            ref_lat is not None
            and ref_lon is not None
            and out.get("latitude") is not None
            and out.get("longitude") is not None
        ):
            out["distance_km"] = haversine_km(
                ref_lat, ref_lon, float(out["latitude"]), float(out["longitude"])
            )
        else:
            out["distance_km"] = None
        return out

    def list_hospitals(
        self,
        *,
        ref_lat: Optional[float] = None,
        ref_lon: Optional[float] = None,
    ) -> list[dict[str, Any]]:
        validate_coordinates(ref_lat, ref_lon)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM hospital_directory WHERE is_active = 1 ORDER BY is_verified DESC, name ASC"
            ).fetchall()
            items = [
                self._enrich_hospital(dict(r), ref_lat=ref_lat, ref_lon=ref_lon)
                for r in rows
            ]
        items.sort(key=lambda x: (x["distance_km"] is None, x["distance_km"] or 0.0, x["name"]))
        return items

    def delete_hospital(self, hospital_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM hospital_directory WHERE hospital_id = ?", (hospital_id,)
            )
            return cur.rowcount > 0


def query_overpass_hospitals(
    latitude: float,
    longitude: float,
    radius_meters: int = 5000,
    timeout_seconds: float = 8.0,
) -> dict[str, Any]:
    """Optional read-only OpenStreetMap Overpass lookup.

    Disabled by default unless WIFISENSE_ENABLE_OSM_HOSPITAL_LOOKUP=true.
    Never fabricates hospitals on error or when disabled.
    """
    validate_coordinates(latitude, longitude)
    if not osm_lookup_enabled():
        return {
            "enabled": False,
            "provider": "openstreetmap_overpass",
            "results": [],
            "message": (
                "External OpenStreetMap hospital lookup is disabled by default for privacy. "
                "Set WIFISENSE_ENABLE_OSM_HOSPITAL_LOOKUP=true in .env to enable it, or use "
                "your verified local hospital directory / manual contact."
            ),
            "disclaimer": HOSPITAL_DISCIPLINE_NOTE,
        }

    radius = max(500, min(25000, int(radius_meters)))
    query = (
        f"[out:json][timeout:8];"
        f'(node["amenity"="hospital"](around:{radius},{latitude},{longitude});'
        f'way["amenity"="hospital"](around:{radius},{latitude},{longitude}););'
        f"out center 15;"
    )
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.post(overpass_endpoint(), data={"data": query})
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        return {
            "enabled": True,
            "provider": "openstreetmap_overpass",
            "results": [],
            "message": f"External hospital lookup failed ({type(exc).__name__}). Use verified saved hospitals or call local emergency services directly.",
            "disclaimer": HOSPITAL_DISCIPLINE_NOTE,
        }

    results: list[dict[str, Any]] = []
    for elem in payload.get("elements", []):
        tags = elem.get("tags") or {}
        name = tags.get("name")
        if not name:
            continue
        lat = elem.get("lat") or (elem.get("center") or {}).get("lat")
        lon = elem.get("lon") or (elem.get("center") or {}).get("lon")
        addr_parts = [
            tags.get("addr:housenumber"),
            tags.get("addr:street"),
            tags.get("addr:city"),
            tags.get("addr:postcode"),
        ]
        address = ", ".join(p for p in addr_parts if p) or None
        phone = tags.get("phone") or tags.get("contact:phone") or None
        results.append(
            {
                "name": str(name),
                "address": address,
                "phone": phone,
                "latitude": lat,
                "longitude": lon,
                "distance_km": haversine_km(latitude, longitude, float(lat), float(lon))
                if (lat is not None and lon is not None)
                else None,
                "maps_url": build_maps_url(
                    latitude=float(lat) if lat is not None else None,
                    longitude=float(lon) if lon is not None else None,
                    address=address,
                    name=str(name),
                ),
                "source_label": "OPENSTREETMAP_OVERPASS",
                "is_verified": False,
            }
        )
    results.sort(key=lambda x: (x["distance_km"] is None, x["distance_km"] or 0.0))
    return {
        "enabled": True,
        "provider": "openstreetmap_overpass",
        "results": results,
        "message": (
            f"Found {len(results)} OpenStreetMap hospital listing(s). "
            "Verify phone/availability manually — Wi-FiSense does NOT contact hospitals."
        ),
        "disclaimer": HOSPITAL_DISCIPLINE_NOTE,
    }
