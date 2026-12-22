"""Design tokens, scoped Precision Blue dark CSS, and Plotly styling for Wi-FiSense."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

COLORS = {
    # Exact Part 6 Precision Blue Dark Palette
    "bg": "#090D16",
    "surface": "#111827",
    "surface_elevated": "#1E293B",
    "surface_muted": "#1E293B",
    "border": "#1E293B",
    "border_strong": "#334155",
    "focus_border": "#3B82F6",
    "text_primary": "#F8FAFC",
    "text_secondary": "#94A3B8",
    "text_muted": "#64748B",
    "primary": "#3B82F6",
    "primary_hover": "#2563EB",
    "accent_glow": "rgba(59, 130, 246, 0.15)",
    "primary_soft": "rgba(59, 130, 246, 0.15)",
    "primary_border": "#3B82F6",
    "sky": "#06B6D6",
    "sky_soft": "rgba(6, 182, 214, 0.14)",
    "sky_ink": "#93C5FD",
    "navy": "#F8FAFC",
    # Compatibility aliases kept so existing views reference crisp Precision Blue dark colors
    "deep_purple": "#3B82F6",
    "deep_purple_hover": "#2563EB",
    "lavender": "#06B6D6",
    "light_lavender": "#3B82F6",
    "whisper_lavender": "#1E293B",
    "soft_blue": "rgba(59, 130, 246, 0.15)",
    "soft_blue_ink": "#93C5FD",
    # Semantic colors (Part 6 exact accents paired with WCAG AA >= 4.5:1 dark-mode inks)
    "success": "#10B981",
    "warning": "#F59E0B",
    "error": "#EF4444",
    "info": "#06B6D6",
    "pastel_green": "#10B981",
    "pastel_green_soft": "rgba(16, 185, 129, 0.14)",
    "pastel_green_ink": "#6EE7B7",
    "pastel_pink": "#EF4444",
    "pastel_pink_soft": "rgba(239, 68, 68, 0.15)",
    "pastel_pink_ink": "#FCA5A5",
    "pastel_amber": "#F59E0B",
    "pastel_amber_soft": "rgba(245, 158, 11, 0.14)",
    "pastel_amber_ink": "#FCD34D",
}

FONT_STACK = (
    '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, '
    '"Helvetica Neue", Arial, sans-serif'
)

APP_CSS = f"""
<style>
:root {{
  --ws-primary: {COLORS["primary"]};
  --ws-primary-hover: {COLORS["primary_hover"]};
  --ws-primary-soft: {COLORS["primary_soft"]};
  --ws-primary-border: {COLORS["primary_border"]};
  --ws-accent-glow: {COLORS["accent_glow"]};
  --ws-focus-border: {COLORS["focus_border"]};
  --ws-sky: {COLORS["sky"]};
  --ws-sky-soft: {COLORS["sky_soft"]};
  --ws-sky-ink: {COLORS["sky_ink"]};
  --ws-navy: {COLORS["navy"]};
  --ws-green: {COLORS["pastel_green"]};
  --ws-green-soft: {COLORS["pastel_green_soft"]};
  --ws-green-ink: {COLORS["pastel_green_ink"]};
  --ws-pink: {COLORS["pastel_pink"]};
  --ws-pink-soft: {COLORS["pastel_pink_soft"]};
  --ws-pink-ink: {COLORS["pastel_pink_ink"]};
  --ws-amber: {COLORS["pastel_amber"]};
  --ws-amber-soft: {COLORS["pastel_amber_soft"]};
  --ws-amber-ink: {COLORS["pastel_amber_ink"]};
  --ws-bg: {COLORS["bg"]};
  --ws-surface: {COLORS["surface"]};
  --ws-elevated: {COLORS["surface_elevated"]};
  --ws-surface-muted: {COLORS["surface_muted"]};
  --ws-border: {COLORS["border"]};
  --ws-border-strong: {COLORS["border_strong"]};
  --ws-text: {COLORS["text_primary"]};
  --ws-text-secondary: {COLORS["text_secondary"]};
  --ws-text-muted: {COLORS["text_secondary"]};
  --ws-radius-sm: 10px;
  --ws-radius-md: 14px;
  --ws-radius-lg: 18px;
  --ws-shadow-sm: 0 2px 6px rgba(0, 0, 0, 0.35), 0 0 0 1px rgba(30, 41, 59, 0.8);
  --ws-shadow-md: 0 8px 24px rgba(0, 0, 0, 0.48), 0 0 24px {COLORS["accent_glow"]};
}}

html, body, [class*="css"], .stApp {{
  font-family: {FONT_STACK};
  color: var(--ws-text);
  background-color: var(--ws-bg);
}}

.stApp {{
  background:
    radial-gradient(960px 440px at 5% -5%, rgba(59, 130, 246, 0.14), transparent 60%),
    radial-gradient(780px 380px at 96% 0%, rgba(6, 182, 214, 0.08), transparent 58%),
    var(--ws-bg);
}}

header[data-testid="stHeader"] {{
  background: rgba(9, 13, 22, 0.88);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--ws-border);
}}

.main .block-container {{
  padding-top: 1.4rem;
  padding-bottom: 2.5rem;
  max-width: 1380px;
}}

/* Sidebar */
section[data-testid="stSidebar"] {{
  background-color: var(--ws-surface);
  border-right: 1px solid var(--ws-border);
}}

section[data-testid="stSidebar"] > div {{
  padding-top: 1.15rem;
}}

.ws-brand {{
  display: flex;
  align-items: center;
  gap: 0.72rem;
  padding: 0.25rem 0.2rem 0.85rem 0.2rem;
  margin-bottom: 0.45rem;
  border-bottom: 1px solid var(--ws-border);
}}

.ws-brand-mark {{
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: linear-gradient(135deg, var(--ws-primary-hover), var(--ws-primary));
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  box-shadow: 0 6px 18px rgba(59, 130, 246, 0.35);
}}

.ws-brand-title {{
  font-size: 1.1rem;
  font-weight: 760;
  letter-spacing: -0.02em;
  color: var(--ws-text);
  line-height: 1.15;
}}

.ws-brand-sub {{
  font-size: 0.74rem;
  color: var(--ws-text-secondary);
  margin-top: 0.1rem;
}}

.ws-privacy-chip {{
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.28rem 0.68rem;
  border-radius: 999px;
  background: var(--ws-green-soft);
  border: 1px solid var(--ws-green);
  color: var(--ws-green-ink);
  font-size: 0.72rem;
  font-weight: 650;
  margin: 0.5rem 0 0.85rem 0;
}}

.ws-user-card {{
  background: var(--ws-elevated);
  border: 1px solid var(--ws-border-strong);
  border-radius: var(--ws-radius-md);
  padding: 0.72rem 0.85rem;
  margin-bottom: 0.75rem;
}}

.ws-user-label {{
  font-size: 0.68rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--ws-text-secondary);
}}

.ws-user-row {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin-top: 0.25rem;
}}

.ws-user-name {{
  font-size: 0.9rem;
  font-weight: 650;
  color: var(--ws-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}}

.ws-nav-label {{
  font-size: 0.68rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.07em;
  color: var(--ws-text-secondary);
  margin: 0.78rem 0 0.35rem 0.15rem;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] {{
  gap: 0.24rem;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label {{
  background: transparent;
  border: 1px solid transparent;
  border-radius: 10px;
  padding: 0.48rem 0.76rem;
  margin: 0;
  cursor: pointer;
  color: var(--ws-text-secondary);
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label p {{
  color: var(--ws-text-secondary);
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {{
  background: var(--ws-elevated);
  border-color: var(--ws-border-strong);
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover p {{
  color: var(--ws-text);
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {{
  background: var(--ws-accent-glow);
  border-color: var(--ws-primary);
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p {{
  color: #93C5FD;
  font-weight: 680;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child {{
  display: none;
}}

/* Hero / page header */
.ws-hero {{
  background: linear-gradient(135deg, #111827 0%, #162033 58%, #1E293B 100%);
  border: 1px solid var(--ws-border-strong);
  border-radius: var(--ws-radius-lg);
  padding: 1.25rem 1.5rem;
  margin-bottom: 1rem;
  box-shadow: var(--ws-shadow-sm);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
}}

.ws-hero-eyebrow {{
  font-size: 0.72rem;
  font-weight: 750;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: #93C5FD;
  margin-bottom: 0.25rem;
}}

.ws-hero-title {{
  font-size: 1.56rem;
  font-weight: 780;
  letter-spacing: -0.025em;
  color: var(--ws-text);
  margin: 0;
  line-height: 1.18;
}}

.ws-hero-subtitle {{
  font-size: 0.9rem;
  color: var(--ws-text-secondary);
  margin-top: 0.3rem;
  max-width: 740px;
  line-height: 1.48;
}}

.ws-hero-badges {{
  display: flex;
  flex-wrap: wrap;
  gap: 0.45rem;
  align-items: center;
}}

/* Section title */
.ws-section-head {{
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 0.5rem;
  margin: 1.18rem 0 0.62rem 0;
}}

.ws-section-title {{
  font-size: 1.03rem;
  font-weight: 720;
  letter-spacing: -0.015em;
  color: var(--ws-text);
}}

.ws-section-sub {{
  font-size: 0.81rem;
  color: var(--ws-text-secondary);
}}

/* Cards */
.ws-card {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border-strong);
  border-radius: var(--ws-radius-md);
  padding: 1.05rem 1.2rem;
  box-shadow: var(--ws-shadow-sm);
  margin-bottom: 0.85rem;
}}

.ws-card-soft {{
  background: linear-gradient(180deg, #111827 0%, #162033 100%);
}}

/* KPI stat card (never truncates or ellipsizes status text) */
.ws-kpi {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border-strong);
  border-radius: var(--ws-radius-md);
  padding: 0.95rem 1.08rem;
  box-shadow: var(--ws-shadow-sm);
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 0.34rem;
  margin-bottom: 0.7rem;
  position: relative;
  overflow-x: hidden;
}}

.ws-kpi::before {{
  content: "";
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 3px;
  border-radius: var(--ws-radius-md) var(--ws-radius-md) 0 0;
  background: var(--ws-primary);
}}

.ws-kpi.tone-purple::before, .ws-kpi.tone-blue::before {{ background: var(--ws-primary); }}
.ws-kpi.tone-lavender::before {{ background: var(--ws-sky); }}
.ws-kpi.tone-green::before {{ background: var(--ws-green); }}
.ws-kpi.tone-pink::before {{ background: var(--ws-pink); }}
.ws-kpi.tone-amber::before {{ background: var(--ws-amber); }}

.ws-kpi-top {{
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.4rem;
}}

.ws-kpi-label {{
  font-size: 0.73rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--ws-text-secondary);
  white-space: normal;
}}

.ws-kpi-value {{
  font-size: 1.38rem;
  font-weight: 780;
  letter-spacing: -0.02em;
  color: var(--ws-text);
  line-height: 1.24;
  white-space: normal;
  overflow-wrap: normal;
  word-break: normal;
  text-overflow: clip;
}}

.ws-kpi-value.compact {{
  font-size: 0.94rem;
}}

.ws-kpi-sub {{
  font-size: 0.78rem;
  color: var(--ws-text-secondary);
  line-height: 1.38;
}}

/* Pills (semantic icon + text, never color alone) */
.ws-pill {{
  display: inline-flex;
  align-items: center;
  gap: 0.34rem;
  padding: 0.23rem 0.64rem;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 660;
  letter-spacing: 0.02em;
  line-height: 1.25;
  border: 1px solid transparent;
  white-space: normal;
  max-width: 100%;
  overflow-wrap: break-word;
}}

.ws-pill-glyph {{
  font-size: 0.72rem;
  line-height: 1;
}}

.ws-pill.purple, .ws-pill.blue {{
  background: var(--ws-primary-soft);
  border-color: var(--ws-primary);
  color: #93C5FD;
}}

.ws-pill.green {{
  background: var(--ws-green-soft);
  border-color: var(--ws-green);
  color: var(--ws-green-ink);
}}

.ws-pill.pink {{
  background: var(--ws-pink-soft);
  border-color: var(--ws-pink);
  color: var(--ws-pink-ink);
}}

.ws-pill.amber {{
  background: var(--ws-amber-soft);
  border-color: var(--ws-amber);
  color: var(--ws-amber-ink);
}}

.ws-pill.neutral {{
  background: var(--ws-elevated);
  border-color: var(--ws-border-strong);
  color: var(--ws-text-secondary);
}}

/* Callouts */
.ws-callout {{
  border-radius: var(--ws-radius-md);
  padding: 0.88rem 1.05rem;
  margin-bottom: 0.85rem;
  border: 1px solid var(--ws-border-strong);
  font-size: 0.87rem;
  line-height: 1.5;
  color: var(--ws-text);
}}

.ws-callout-title {{
  font-size: 0.74rem;
  font-weight: 760;
  text-transform: uppercase;
  letter-spacing: 0.055em;
  margin-bottom: 0.24rem;
}}

.ws-callout.blue, .ws-callout.purple {{
  background: rgba(59, 130, 246, 0.12);
  border-color: var(--ws-primary);
}}
.ws-callout.blue .ws-callout-title, .ws-callout.purple .ws-callout-title {{
  color: #93C5FD;
}}

.ws-callout.green {{
  background: var(--ws-green-soft);
  border-color: var(--ws-green);
}}
.ws-callout.green .ws-callout-title {{ color: var(--ws-green-ink); }}

.ws-callout.pink {{
  background: var(--ws-pink-soft);
  border-color: var(--ws-pink);
}}
.ws-callout.pink .ws-callout-title {{ color: var(--ws-pink-ink); }}

.ws-callout.amber {{
  background: var(--ws-amber-soft);
  border-color: var(--ws-amber);
}}
.ws-callout.amber .ws-callout-title {{ color: var(--ws-amber-ink); }}

/* Key/value grid */
.ws-kv-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 0.65rem;
}}

.ws-kv-item {{
  background: var(--ws-elevated);
  border: 1px solid var(--ws-border-strong);
  border-radius: 12px;
  padding: 0.68rem 0.82rem;
}}

.ws-kv-key {{
  font-size: 0.7rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.045em;
  color: var(--ws-text-secondary);
  margin-bottom: 0.28rem;
}}

.ws-kv-val {{
  font-size: 0.88rem;
  font-weight: 640;
  color: var(--ws-text);
  word-break: break-word;
}}

/* Empty state */
.ws-empty {{
  background: var(--ws-surface);
  border: 1px dashed var(--ws-border-strong);
  border-radius: var(--ws-radius-md);
  padding: 1.55rem 1.2rem;
  text-align: center;
  margin-bottom: 0.85rem;
}}

.ws-empty-title {{
  font-size: 0.96rem;
  font-weight: 720;
  color: var(--ws-text);
}}

.ws-empty-desc {{
  font-size: 0.84rem;
  color: var(--ws-text-secondary);
  margin-top: 0.25rem;
}}

/* Sign-in card */
.ws-login-header {{
  background: linear-gradient(135deg, #111827 0%, #162033 55%, #1E293B 100%);
  border: 1px solid var(--ws-border-strong);
  border-radius: var(--ws-radius-lg) var(--ws-radius-lg) 0 0;
  padding: 1.6rem 1.5rem 1.25rem 1.5rem;
  text-align: center;
  margin-bottom: -1px;
}}

.ws-login-badge {{
  width: 52px;
  height: 52px;
  border-radius: 16px;
  background: linear-gradient(135deg, var(--ws-primary-hover), var(--ws-primary));
  margin: 0 auto 0.85rem auto;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 10px 24px rgba(59, 130, 246, 0.35);
}}

.ws-login-title {{
  font-size: 1.48rem;
  font-weight: 780;
  letter-spacing: -0.02em;
  color: var(--ws-text);
  margin: 0;
}}

.ws-login-sub {{
  font-size: 0.86rem;
  color: var(--ws-text-secondary);
  margin-top: 0.3rem;
}}

/* Footer */
.ws-footer {{
  margin-top: 1.75rem;
  padding: 0.92rem 1.15rem;
  background: var(--ws-surface);
  border: 1px solid var(--ws-border-strong);
  border-radius: var(--ws-radius-md);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  font-size: 0.78rem;
  color: var(--ws-text-secondary);
  line-height: 1.45;
}}

.ws-footer strong {{ color: var(--ws-text); }}

/* Streamlit widget polish & WCAG AA focus indicators */
div[data-testid="stForm"] {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border-strong);
  border-radius: var(--ws-radius-md);
  padding: 1.1rem 1.2rem;
  box-shadow: var(--ws-shadow-sm);
}}

div[data-testid="stVerticalBlockBorderWrapper"] {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border-strong) !important;
  border-radius: var(--ws-radius-md) !important;
  box-shadow: var(--ws-shadow-sm);
}}

div[data-testid="stExpander"] {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border-strong);
  border-radius: var(--ws-radius-md);
  box-shadow: var(--ws-shadow-sm);
  overflow: hidden;
  margin-bottom: 0.65rem;
}}

div[data-testid="stExpander"] summary {{
  background: var(--ws-surface);
  font-weight: 640;
  color: var(--ws-text);
}}

div[data-testid="stExpander"] summary:hover {{
  background: var(--ws-elevated);
}}

div[data-testid="stDataFrame"] {{
  border: 1px solid var(--ws-border-strong);
  border-radius: var(--ws-radius-sm);
  overflow: hidden;
  background: var(--ws-surface);
}}

.stButton > button, div[data-testid="stFormSubmitButton"] > button {{
  border-radius: 10px;
  font-weight: 620;
  font-size: 0.85rem;
  border: 1px solid var(--ws-border-strong);
  background: var(--ws-elevated);
  color: var(--ws-text);
  padding: 0.5rem 0.95rem;
  transition: all 0.15s ease;
}}

.stButton > button:hover, div[data-testid="stFormSubmitButton"] > button:hover {{
  background: var(--ws-accent-glow);
  border-color: var(--ws-primary);
  color: #93C5FD;
}}

.stButton > button:focus-visible, div[data-testid="stFormSubmitButton"] > button:focus-visible {{
  outline: 2px solid var(--ws-focus-border) !important;
  outline-offset: 2px;
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.35) !important;
}}

.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button[kind="primary"] {{
  background: linear-gradient(135deg, #2563EB, #1D4ED8);
  border-color: var(--ws-primary);
  color: #FFFFFF;
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.35);
}}

.stButton > button[kind="primary"]:hover, div[data-testid="stFormSubmitButton"] > button[kind="primary"]:hover {{
  background: linear-gradient(135deg, #1D4ED8, #1E40AF);
  color: #FFFFFF;
}}

div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div {{
  border-radius: 10px !important;
  border-color: var(--ws-border-strong) !important;
  background-color: var(--ws-elevated) !important;
  color: var(--ws-text) !important;
}}

div[data-baseweb="input"] > div:focus-within,
div[data-baseweb="select"] > div:focus-within {{
  border-color: var(--ws-focus-border) !important;
  box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.35) !important;
}}

a {{
  color: #93C5FD;
}}

/* Mobile & Tablet responsive */
@media (max-width: 1024px) {{
  .ws-kpi-value {{ font-size: 1.24rem; }}
  .ws-kpi-value.compact {{ font-size: 0.96rem; }}
}}

@media (max-width: 768px) {{
  .main .block-container {{
    padding-left: 0.9rem;
    padding-right: 0.9rem;
    padding-top: 1rem;
  }}
  .ws-hero {{ padding: 1rem 1.05rem; }}
  .ws-hero-title {{ font-size: 1.28rem; }}
  .ws-kpi-value {{ font-size: 1.15rem; }}
}}
</style>
"""


def inject_theme() -> None:
    """Inject the Precision Blue dark CSS theme into the current Streamlit run."""
    st.markdown(APP_CSS, unsafe_allow_html=True)


def apply_clinical_plotly_layout(
    fig: go.Figure,
    *,
    title: str | None = None,
    xaxis_title: str | None = None,
    yaxis_title: str | None = None,
    height: int = 380,
) -> go.Figure:
    """Apply readable dark-mode Precision Blue styling to a Plotly figure."""
    layout_kwargs: dict[str, object] = {
        "height": height,
        "paper_bgcolor": COLORS["surface"],
        "plot_bgcolor": COLORS["bg"],
        "font": {"family": FONT_STACK, "color": COLORS["text_primary"], "size": 12},
        "margin": {"l": 52, "r": 24, "t": 54 if title else 24, "b": 48},
        "legend": {
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "right",
            "x": 1.0,
            "bgcolor": "rgba(17,24,39,0)",
            "font": {"size": 11, "color": COLORS["text_secondary"]},
        },
        "xaxis": {
            "showgrid": True,
            "gridcolor": COLORS["surface_elevated"],
            "zeroline": False,
            "linecolor": COLORS["border_strong"],
            "tickfont": {"color": COLORS["text_secondary"]},
            "title": {"text": xaxis_title, "font": {"size": 12, "color": COLORS["text_secondary"]}}
            if xaxis_title
            else None,
        },
        "yaxis": {
            "showgrid": True,
            "gridcolor": COLORS["surface_elevated"],
            "zeroline": False,
            "linecolor": COLORS["border_strong"],
            "tickfont": {"color": COLORS["text_secondary"]},
            "title": {"text": yaxis_title, "font": {"size": 12, "color": COLORS["text_secondary"]}}
            if yaxis_title
            else None,
        },
        "hoverlabel": {
            "bgcolor": COLORS["surface_elevated"],
            "bordercolor": COLORS["primary"],
            "font": {"family": FONT_STACK, "color": COLORS["text_primary"], "size": 12},
        },
    }
    if title:
        layout_kwargs["title"] = {
            "text": title,
            "x": 0.0,
            "xanchor": "left",
            "font": {"size": 14, "color": COLORS["text_primary"]},
        }
    fig.update_layout(**layout_kwargs)
    return fig
