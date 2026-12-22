"""Stage 8: Consented Location Records, Indoor Rooms & Verified Hospital Directory view."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    esc,
    handle_view_error,
    render_callout,
    render_empty_state,
    render_kpi_card,
    render_page_hero,
    render_section_header,
)


def render_locations_hospitals(client: WiFiSenseAPIClient, role: str, *, show_hero: bool = True) -> None:
    """Manage consented GPS/room location records and verified local hospital contacts."""
    if st.session_state.get("ws_demo_mode"):
        render_callout(
            "Disabled in Demo Mode",
            "Location recording, real hospital directories, and external OpenStreetMap lookups "
            "are disabled in public demo mode.",
            tone="amber",
        )
        return
    try:
        loc_payload = client.locations(limit=50)
        hosp_payload = client.hospitals()
        envs_payload = client.environments()
    except Exception as exc:  # noqa: BLE001
        handle_view_error(exc)
        return

    locations = loc_payload.get("locations", [])
    hospitals = hosp_payload.get("hospitals", [])
    rooms = envs_payload.get("environments", [])
    osm_enabled = bool(hosp_payload.get("osm_lookup_enabled"))

    if show_hero:
        render_page_hero(
            eyebrow="Stage 8 — Location & Care Directory",
            title="Location & Hospitals",
            subtitle=(
                "Privacy-preserving room labels, explicitly consented GPS records, and verified local "
                "hospital contacts. Never invents coordinates, hospitals, or ambulance dispatch claims."
            ),
            badges=[
                ("OSM LOOKUP ON" if osm_enabled else "OFFLINE DIRECTORY ONLY", "blue" if osm_enabled else "amber"),
                ("COORDS MASKED FOR VIEWER" if role == "viewer" else "AUTHORIZED ACCESS", "neutral" if role == "viewer" else "green"),
            ],
        )

    render_callout(
        "Emergency Assistance Disclaimer",
        str(hosp_payload.get("disclaimer") or "Always call local emergency services directly if urgent help is needed."),
        tone="amber",
    )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Configured Rooms", len(rooms), "Manual indoor zone labels", tone="blue")
    with k2:
        gps_ct = sum(1 for r in locations if r.get("location_type") == "gps")
        render_kpi_card("Consented GPS", gps_ct, "Stored only with consent", tone="green")
    with k3:
        render_kpi_card("Saved Hospitals", len(hospitals), "Verified local directory", tone="blue")
    with k4:
        render_kpi_card("External Search", "ENABLED" if osm_enabled else "OFF", "OSM Overpass API", tone="green" if osm_enabled else "neutral")

    # Section 1: Location Records
    render_section_header("Location Records", "Clearly distinguishes GPS, configured room, and unknown location")
    if not locations:
        render_empty_state(
            "Location Currently Unavailable",
            "No location records have been saved yet. Add a configured room or a consented GPS entry below.",
        )
    else:
        rows = [
            {
                "Record ID": r["record_id"],
                "Type": r["location_type"],
                "Participant": r.get("participant_id") or "unassigned",
                "Room": r.get("environment_id") or "—",
                "Latitude": "REDACTED" if r.get("coordinates_redacted") else r.get("latitude"),
                "Longitude": "REDACTED" if r.get("coordinates_redacted") else r.get("longitude"),
                "Consent": bool(r.get("consent_recorded")),
                "Source": r.get("source_label"),
                "Stale": "STALE" if r.get("is_stale") else "FRESH",
                "Age (s)": r.get("age_seconds"),
                "Map Link": r.get("maps_url") or "—",
                "Recorded (UTC)": r.get("recorded_at_utc"),
            }
            for r in locations
        ]
        st.dataframe(pd.DataFrame(rows), width="stretch")

    if role in {"admin", "reviewer"}:
        with st.form("record_loc_form"):
            st.markdown("**Record Location Entry (Consent Required for GPS)**")
            l1, l2, l3 = st.columns(3)
            with l1:
                l_type = st.selectbox("Location Type", ["configured_room", "gps", "unknown"])
                l_pid = st.text_input("Participant ID (optional)", value="P001")
                l_env = st.selectbox(
                    "Configured Room",
                    [""] + [rm["environment_id"] for rm in rooms],
                )
            with l2:
                l_lat = st.text_input("Latitude (GPS only, e.g., 12.9716)", value="")
                l_lon = st.text_input("Longitude (GPS only, e.g., 77.5946)", value="")
                l_acc = st.number_input("Accuracy (meters, optional)", min_value=0.0, value=0.0)
            with l3:
                l_src = st.text_input("Source Label", value="manual_entry")
                l_consent = st.checkbox("Explicit user consent has been recorded", value=False)
                l_notes = st.text_input("Notes (optional)")
            if st.form_submit_button("Save Location Record", type="primary"):
                try:
                    lat_v = float(l_lat.strip()) if l_lat.strip() else None
                    lon_v = float(l_lon.strip()) if l_lon.strip() else None
                    client.record_location(
                        {
                            "location_type": l_type,
                            "participant_id": l_pid.strip() or None,
                            "environment_id": l_env or None,
                            "latitude": lat_v,
                            "longitude": lon_v,
                            "accuracy_meters": float(l_acc) if l_acc > 0 else None,
                            "source_label": l_src,
                            "consent_recorded": l_consent,
                            "notes": l_notes or None,
                        }
                    )
                    render_callout("Location Saved", "Location record stored with privacy audit tracking.", tone="green")
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)

    # Section 2: Verified Local Hospital Directory
    render_section_header("Verified Local Hospital Directory", "Real contacts added by administrators (never fabricated)")
    if not hospitals:
        render_empty_state(
            "No Saved Hospitals Yet",
            "Add verified nearby hospital names, addresses, and phone numbers below so guardians always have accurate manual contact options.",
        )
    else:
        for h in hospitals:
            maps_link = f'<a href="{esc(h["maps_url"])}" target="_blank">Open Map</a>' if h.get("maps_url") else "No map link"
            st.markdown(
                f'<div class="ws-card">'
                f'<div style="font-size:1rem;font-weight:720;color:var(--ws-navy);">{esc(h["name"])}</div>'
                f'<div style="font-size:0.84rem;color:var(--ws-text-secondary);margin-top:0.25rem;line-height:1.5;">'
                f'<strong>Address:</strong> {esc(h.get("address") or "not provided")}<br/>'
                f'<strong>Phone:</strong> {esc(h.get("phone") or "not provided")} &bull; '
                f'<strong>Source:</strong> <code>{esc(h["source_label"])}</code> &bull; {maps_link}'
                f'</div></div>',
                unsafe_allow_html=True,
            )

    if role == "admin":
        c1, c2 = st.columns(2)
        with c1:
            with st.form("add_hospital_form"):
                st.markdown("**Add Verified Hospital Contact**")
                h_name = st.text_input("Hospital Name (required)")
                h_addr = st.text_input("Verified Address")
                h_phone = st.text_input("Verified Phone Number")
                h_lat = st.text_input("Latitude (optional)")
                h_lon = st.text_input("Longitude (optional)")
                h_note = st.text_input("Emergency Dept Note (optional)")
                if st.form_submit_button("Save Verified Hospital", type="primary"):
                    try:
                        client.add_hospital(
                            {
                                "name": h_name,
                                "address": h_addr or None,
                                "phone": h_phone or None,
                                "latitude": float(h_lat.strip()) if h_lat.strip() else None,
                                "longitude": float(h_lon.strip()) if h_lon.strip() else None,
                                "emergency_dept_note": h_note or None,
                                "is_verified": True,
                            }
                        )
                        render_callout("Hospital Saved", f"Added '{h_name}' to verified local directory.", tone="green")
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        handle_view_error(exc)
        with c2:
            if hospitals:
                with st.container(border=True):
                    st.markdown("**Remove Hospital Entry**")
                    del_hid = st.selectbox(
                        "Hospital to remove",
                        [h["hospital_id"] for h in hospitals],
                        format_func=lambda hid: next(
                            f"{x['name']} ({hid})" for x in hospitals if x["hospital_id"] == hid
                        ),
                    )
                    if st.button("Delete Hospital"):
                        try:
                            client.delete_hospital(del_hid)
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            handle_view_error(exc)

    # Optional external OpenStreetMap Overpass lookup
    if role in {"admin", "reviewer"}:
        with st.expander("Optional External Lookup: Nearby Hospitals (OpenStreetMap Overpass)", expanded=False):
            st.caption(
                "Privacy note: Queries public OpenStreetMap servers only when "
                "WIFISENSE_ENABLE_OSM_HOSPITAL_LOOKUP=true is explicitly enabled in .env."
            )
            o1, o2, o3 = st.columns(3)
            with o1:
                o_lat = st.number_input("Search Latitude", value=12.9716, format="%.5f")
            with o2:
                o_lon = st.number_input("Search Longitude", value=77.5946, format="%.5f")
            with o3:
                o_rad = st.number_input("Radius (m)", value=5000, min_value=500, max_value=25000, step=500)
            o_consent = st.checkbox(
                "Documented consent recorded for sending rounded coordinates to OpenStreetMap Overpass",
                value=False,
                key="osm_search_consent",
            )
            if st.button("Search OpenStreetMap"):
                try:
                    res = client.search_osm_hospitals(
                        float(o_lat),
                        float(o_lon),
                        int(o_rad),
                        consent_documented=o_consent,
                    )
                    render_callout("Lookup Result", str(res.get("message", "")), tone="blue")
                    if res.get("results"):
                        st.dataframe(pd.DataFrame(res["results"]), width="stretch")
                except Exception as exc:  # noqa: BLE001
                    handle_view_error(exc)

    if role == "admin":
        with st.expander("Sensitive Location Access Audit Logs (Admin Only)", expanded=False):
            try:
                alogs = client.location_access_logs().get("logs", [])
                if alogs:
                    st.dataframe(pd.DataFrame(alogs), width="stretch")
                else:
                    st.caption("No sensitive location reads logged yet.")
            except Exception as exc:  # noqa: BLE001
                handle_view_error(exc)
