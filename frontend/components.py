"""Reusable HTML-escaped UI components for the Wi-FiSense Streamlit dashboard."""

from __future__ import annotations

import html
from typing import Any, Iterable

import httpx
import streamlit as st

FOOTER_TEXT = (
    "Wi-FiSense Research Prototype — Local single-machine use only. Not a medical or emergency "
    "device. Detections indicate a suspected fall requiring human check and cannot determine "
    "injury or medical condition."
)

# Inline SVG signal-wave mark (no external assets required, works offline)
BRAND_SVG = (
    '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" '
    'xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
    '<path d="M2 12C4.5 7 8 4.5 12 4.5C16 4.5 19.5 7 22 12" stroke="#F8FAFC" stroke-width="2" stroke-linecap="round"/>'
    '<path d="M5.5 15C7.2 11.7 9.4 10 12 10C14.6 10 16.8 11.7 18.5 15" stroke="#93C5FD" stroke-width="2" stroke-linecap="round"/>'
    '<circle cx="12" cy="18.2" r="2.1" fill="#F8FAFC"/>'
    '</svg>'
)


def esc(val: Any) -> str:
    """Escape any dynamic text before rendering inside Streamlit text/markdown/HTML."""
    return html.escape(str(val if val is not None else ""))


_TONE_SYMBOL = {
    "green": "✓",
    "amber": "▲",
    "pink": "✕",
    "blue": "●",
    "purple": "◈",
    "neutral": "•",
}


def pill_html(label: str, tone: str = "neutral", dot: bool = True) -> str:
    """Return escaped pill badge HTML with semantic symbol + text (never color alone)."""
    sym = _TONE_SYMBOL.get(tone, "•")
    prefix = f'<span class="ws-pill-glyph" aria-hidden="true">{esc(sym)}</span>' if dot else ""
    return f'<span class="ws-pill {esc(tone)}">{prefix}{esc(label)}</span>'


def source_tone(source_type: str | None) -> str:
    """Map Wi-FiSense provenance label to consistent clinical pill color."""
    s = str(source_type or "").upper()
    if s == "REAL":
        return "green"
    if s == "SIMULATED":
        return "purple"
    if s == "PUBLIC DATASET":
        return "blue"
    return "neutral"


def review_tone(review_status: str | None) -> str:
    """Map alert review status to consistent pill color."""
    s = str(review_status or "").lower()
    if s == "confirmed":
        return "green"
    if s == "false_alarm":
        return "pink"
    if s == "uncertain":
        return "amber"
    return "blue"


def render_sidebar_brand() -> None:
    st.sidebar.markdown(
        f'<div class="ws-brand">'
        f'<div class="ws-brand-mark">{BRAND_SVG}</div>'
        f'<div><div class="ws-brand-title">Wi-FiSense</div>'
        f'<div class="ws-brand-sub">Research Prototype</div></div>'
        f'</div>'
        f'<div class="ws-privacy-chip"><span class="ws-pill-dot"></span>No Cameras &bull; No Audio</div>',
        unsafe_allow_html=True,
    )


def render_sidebar_user(username: str, role: str) -> None:
    role_tone = {"admin": "purple", "reviewer": "blue", "viewer": "neutral"}.get(
        role.lower(), "neutral"
    )
    st.sidebar.markdown(
        f'<div class="ws-user-card">'
        f'<div class="ws-user-label">Signed In</div>'
        f'<div class="ws-user-row">'
        f'<span class="ws-user-name">{esc(username)}</span>'
        f'{pill_html(role.upper(), role_tone, dot=False)}'
        f'</div></div>',
        unsafe_allow_html=True,
    )


def render_page_hero(
    eyebrow: str,
    title: str,
    subtitle: str,
    badges: Iterable[tuple[str, str]] = (),
) -> None:
    badge_html = "".join(pill_html(lbl, tone) for lbl, tone in badges)
    st.markdown(
        f'<div class="ws-hero">'
        f'<div>'
        f'<div class="ws-hero-eyebrow">{esc(eyebrow)}</div>'
        f'<h1 class="ws-hero-title">{esc(title)}</h1>'
        f'<div class="ws-hero-subtitle">{esc(subtitle)}</div>'
        f'</div>'
        f'<div class="ws-hero-badges">{badge_html}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_section_header(title: str, subtitle: str | None = None) -> None:
    sub_html = f'<span class="ws-section-sub">{esc(subtitle)}</span>' if subtitle else ""
    st.markdown(
        f'<div class="ws-section-head">'
        f'<span class="ws-section-title">{esc(title)}</span>'
        f'{sub_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_kpi_card(
    label: str,
    value: Any,
    subtext: str = "",
    *,
    tone: str = "purple",
    badge: tuple[str, str] | None = None,
    compact: bool = False,
) -> None:
    badge_html = pill_html(badge[0], badge[1], dot=False) if badge else ""
    val_cls = "ws-kpi-value compact" if compact else "ws-kpi-value"
    sub_html = f'<div class="ws-kpi-sub">{esc(subtext)}</div>' if subtext else ""
    st.markdown(
        f'<div class="ws-kpi tone-{esc(tone)}">'
        f'<div class="ws-kpi-top"><span class="ws-kpi-label">{esc(label)}</span>{badge_html}</div>'
        f'<div class="{val_cls}">{esc(value)}</div>'
        f'{sub_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_callout(
    title: str,
    body: str,
    tone: str = "blue",
    *,
    body_html: str | None = None,
) -> None:
    """Render a clinical callout card. Pass plain text via `body` (escaped) or pre-escaped `body_html`."""
    inner = body_html if body_html is not None else esc(body)
    st.markdown(
        f'<div class="ws-callout {esc(tone)}">'
        f'<div class="ws-callout-title">{esc(title)}</div>'
        f'<div>{inner}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_empty_state(title: str, description: str) -> None:
    st.markdown(
        f'<div class="ws-empty">'
        f'<div class="ws-empty-title">{esc(title)}</div>'
        f'<div class="ws-empty-desc">{esc(description)}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_kv_grid(
    items: Iterable[tuple[str, Any, str | None]],
    *,
    title: str | None = None,
    card_wrap: bool = False,
) -> None:
    """Render a responsive key/value grid in a single HTML block (no split Streamlit divs)."""
    cells: list[str] = []
    for key, val, pill_tone in items:
        if pill_tone:
            rendered = pill_html(str(val), pill_tone)
        else:
            rendered = f'<div class="ws-kv-val">{esc(val)}</div>'
        cells.append(
            f'<div class="ws-kv-item"><div class="ws-kv-key">{esc(key)}</div>{rendered}</div>'
        )
    grid_html = f'<div class="ws-kv-grid">{"".join(cells)}</div>'
    if title:
        title_html = (
            f'<div style="font-size:0.9rem;font-weight:700;color:var(--ws-text);margin-bottom:0.65rem;">'
            f'{esc(title)}</div>'
        )
        grid_html = title_html + grid_html
    if card_wrap:
        grid_html = f'<div class="ws-card">{grid_html}</div>'
    st.markdown(grid_html, unsafe_allow_html=True)


def render_footer() -> None:
    st.markdown(
        f'<div class="ws-footer">'
        f'<div><strong>Disclaimer:</strong> {esc(FOOTER_TEXT)}</div>'
        f'<div>{pill_html("Localhost Only", "purple", dot=False)}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def format_api_error(exc: Exception) -> str:
    """Extract a safe, readable error message from API exceptions without leaking traces."""
    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code
        detail = ""
        try:
            payload = exc.response.json()
            if isinstance(payload, dict) and payload.get("detail"):
                detail = str(payload["detail"])
        except Exception:  # noqa: BLE001
            detail = ""
        if status_code == 401:
            return detail or "Session expired or invalid credentials. Please sign in again."
        if status_code == 403:
            return detail or "Insufficient permissions for this action."
        if status_code == 429:
            return detail or "Too many failed attempts. Please wait before trying again."
        return detail or f"Request failed with HTTP {status_code}."
    return str(exc)


def handle_view_error(exc: Exception) -> None:
    """Show a clean clinical error callout and clear token on 401 expiry."""
    msg = format_api_error(exc)
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 401:
        render_callout("Authentication Required", msg, tone="amber")
        if st.button("Return to Sign In"):
            st.session_state["auth_token"] = None
            st.session_state["auth_user"] = None
            st.rerun()
        return
    render_callout("Operation Failed", msg, tone="pink")
