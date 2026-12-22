"""Wi-FiSense Local Streamlit Dashboard (authenticated thin client over FastAPI)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv(override=False)

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from frontend.api_client import WiFiSenseAPIClient
from frontend.components import (
    BRAND_SVG,
    FOOTER_TEXT,
    esc as _esc,
    format_api_error,
    render_callout,
    render_footer,
    render_sidebar_brand,
    render_sidebar_user,
)
from frontend.theme import inject_theme
from frontend.views.alerts import render_alerts
from frontend.views.analytics import render_analytics
from frontend.views.audit_logs import render_audit_logs
from frontend.views.dataset import render_dataset
from frontend.views.emergency import render_emergency_center, render_token_guardian_panel
from frontend.views.live import render_live
from frontend.views.models import render_models
from frontend.views.overview import render_overview
from frontend.views.settings import render_settings
from frontend.views.simple_activity import render_simple_activity
from frontend.views.simple_alerts import render_simple_alerts
from frontend.views.simple_guardians import render_simple_guardians
from frontend.views.simple_home import render_simple_home
from frontend.views.simple_settings import render_simple_settings
from frontend.views.users_guardians import render_users_and_guardians

API_URL = os.environ.get("WIFISENSE_API_URL", "http://127.0.0.1:8000")
DEMO_BANNER = "Demo build: simulated data only. Not a medical or emergency device."
_PAGE_CONFIGURED = False


def _ensure_page_config() -> None:
    global _PAGE_CONFIGURED  # noqa: PLW0603
    if not _PAGE_CONFIGURED:
        st.set_page_config(
            page_title="Wi-FiSense Research Prototype",
            layout="wide",
            initial_sidebar_state="expanded",
        )
        _PAGE_CONFIGURED = True


def _render_advanced_alerts_and_reviews(client: WiFiSenseAPIClient, role: str) -> None:
    """Combined Advanced View Section 3: Alert Queue & Person/Guardian Escalation."""
    tab_queue, tab_em = st.tabs(["Alert Review Queue", "Person Confirmation & Guardian Panel"])
    with tab_queue:
        render_alerts(client, role)
    with tab_em:
        render_emergency_center(client, role)


SIMPLE_PAGES = {
    "Home": render_simple_home,
    "Alerts": render_simple_alerts,
    "Activity": render_simple_activity,
    "Guardians": render_simple_guardians,
    "Settings": render_simple_settings,
}

NAV_PAGES = {
    "Overview": render_overview,
    "Live Monitoring": render_live,
    "Alerts & Reviews": _render_advanced_alerts_and_reviews,
    "Analytics": render_analytics,
    "Dataset": render_dataset,
    "Models": render_models,
    "Users & Guardians": render_users_and_guardians,
    "Settings": render_settings,
    "Audit Logs": render_audit_logs,
}

# Re-export explicitly for test suites (tests/test_security_and_phase7.py imports _esc).
__all__ = ["_esc", "FOOTER_TEXT", "main"]


def _api(token: str | None = None) -> WiFiSenseAPIClient:
    return WiFiSenseAPIClient(base_url=API_URL, token=token)


def _render_backend_unreachable(exc: Exception) -> None:
    _, center, _ = st.columns([0.15, 0.7, 0.15])
    with center:
        st.markdown(
            f'<div class="ws-login-header" style="border-radius:18px;margin-bottom:1rem;">'
            f'<div class="ws-login-badge">{BRAND_SVG}</div>'
            f'<h1 class="ws-login-title">Backend Unreachable</h1>'
            f'<div class="ws-login-sub">Cannot connect to the local FastAPI service</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
        render_callout(
            "Connection Error",
            "",
            tone="pink",
            body_html=(
                f"FastAPI backend is unreachable at <code>{_esc(API_URL)}</code> "
                f"({_esc(exc)}).<br/><br/>"
                f"Start it first with: <code>python run.py serve-api</code>"
            ),
        )
        render_footer()


def _render_demo_banner(demo_mode: bool, signal_only_mode: bool = False) -> None:
    if not demo_mode:
        return
    signal_note = (
        " Running in signal-only mode (trained model weights and real datasets are not included)."
        if signal_only_mode
        else ""
    )
    render_callout("Public Demo Mode", f"{DEMO_BANNER}{signal_note}", tone="amber")


def _render_sign_in(probe: WiFiSenseAPIClient, *, demo_mode: bool = False) -> None:
    _, center, _ = st.columns([1, 1.25, 1])
    with center:
        st.markdown(
            f'<div class="ws-login-header">'
            f'<div class="ws-login-badge">{BRAND_SVG}</div>'
            f'<h1 class="ws-login-title">Wi-FiSense Sign In</h1>'
            f'<div class="ws-login-sub">'
            f'Privacy-preserving Wi-Fi fall detection dashboard &bull; No cameras or audio'
            f'</div></div>',
            unsafe_allow_html=True,
        )
        with st.form("login_form"):
            uname = st.text_input("Username", placeholder="Enter your username")
            pw = st.text_input("Password", type="password", placeholder="Enter your password")
            otp_code = ""
            rec_code = ""
            if not demo_mode:
                with st.expander("Have Two-Factor Authentication (2FA) enabled?", expanded=bool(st.session_state.get("login_needs_2fa"))):
                    otp_code = st.text_input("6-digit Authenticator Code (optional)", max_chars=8)
                    rec_code = st.text_input("Or single-use Recovery Code (optional)", max_chars=16)
            submitted = st.form_submit_button("Sign In", type="primary", width="stretch")
            if submitted:
                try:
                    res = probe.login(
                        uname,
                        pw,
                        otp_code=otp_code or None,
                        recovery_code=rec_code or None,
                    )
                    st.session_state.pop("login_needs_2fa", None)
                    st.session_state["auth_token"] = res["access_token"]
                    st.session_state["auth_user"] = res["user"]
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    msg = format_api_error(exc)
                    if "two-factor" in msg.lower():
                        st.session_state["login_needs_2fa"] = True
                    render_callout("Sign-In Failed", msg, tone="pink")
        st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)
        info_msg = (
            "Public Demo Access: Sign in with your configured viewer or reviewer demo account. "
            "Admin accounts, live hardware, file uploads, and external calls are disabled."
            if demo_mode
            else "What this does: Watches room movement using Wi-Fi signals without cameras or microphones. Authorized sign-in is required."
        )
        render_callout("Public Demo Access" if demo_mode else "Local Research Prototype", info_msg, tone="blue")
    render_footer()


def main() -> None:
    _ensure_page_config()
    inject_theme()
    render_sidebar_brand()

    probe = _api()
    try:
        health = probe.health()
    except Exception as exc:  # noqa: BLE001
        _render_backend_unreachable(exc)
        return

    demo_mode = bool(health.get("demo_mode"))
    signal_only_mode = bool(health.get("signal_only_mode"))
    st.session_state["ws_demo_mode"] = demo_mode
    st.session_state["ws_signal_only_mode"] = signal_only_mode
    _render_demo_banner(demo_mode, signal_only_mode=signal_only_mode)

    # Standalone mobile-friendly Guardian Emergency Response Link (token-authenticated)
    guardian_tok = st.query_params.get("guardian_token", "")
    if isinstance(guardian_tok, list):
        guardian_tok = guardian_tok[0] if guardian_tok else ""
    if guardian_tok:
        if demo_mode:
            render_callout("Disabled in Demo Mode", "External guardian links are disabled in demo mode.", tone="amber")
        else:
            render_token_guardian_panel(probe, str(guardian_tok))
        render_footer()
        return

    if "auth_token" not in st.session_state:
        st.session_state["auth_token"] = None
        st.session_state["auth_user"] = None

    if not st.session_state["auth_token"]:
        _render_sign_in(probe, demo_mode=demo_mode)
        return

    user = st.session_state["auth_user"]
    role = str(user["role"])
    render_sidebar_user(str(user["username"]), role)

    if st.sidebar.button("Sign Out", width="stretch"):
        st.session_state["auth_token"] = None
        st.session_state["auth_user"] = None
        st.session_state.pop("totp_setup_data", None)
        st.session_state.pop("new_recovery_codes", None)
        st.rerun()

    st.sidebar.markdown('<div class="ws-nav-label">Dashboard Mode</div>', unsafe_allow_html=True)
    default_mode_idx = 1 if role == "admin" else 0
    mode = st.sidebar.radio(
        "Dashboard Mode",
        ["Simple View", "Advanced View"],
        index=default_mode_idx,
        label_visibility="collapsed",
        key="ws_view_mode",
    )

    st.sidebar.markdown('<div class="ws-nav-label">Navigation</div>', unsafe_allow_html=True)
    if mode == "Simple View":
        page = st.sidebar.radio(
            "Simple Navigation",
            list(SIMPLE_PAGES.keys()),
            label_visibility="collapsed",
            key="ws_simple_nav",
        )
        renderer = SIMPLE_PAGES[page]
    else:
        page = st.sidebar.radio(
            "Navigation",
            list(NAV_PAGES.keys()),
            label_visibility="collapsed",
            key="ws_adv_nav",
        )
        renderer = NAV_PAGES[page]

    client = _api(token=st.session_state["auth_token"])
    renderer(client, role)
    render_footer()


if __name__ == "__main__":
    main()
