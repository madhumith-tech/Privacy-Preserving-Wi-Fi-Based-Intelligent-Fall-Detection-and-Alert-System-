"""Design tokens, scoped CSS, and Plotly styling for Wi-FiSense (Precision Blue SaaS)."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

COLORS = {
    # Primary Precision Blue tokens
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_soft": "#EFF6FF",
    "primary_border": "#BFDBFE",
    "sky": "#3B82F6",
    "sky_soft": "#DBEAFE",
    "sky_ink": "#1E40AF",
    "navy": "#0F172A",
    # Compatibility aliases kept so existing views reference valid Precision Blue colors
    "deep_purple": "#2563EB",
    "deep_purple_hover": "#1D4ED8",
    "lavender": "#60A5FA",
    "light_lavender": "#BFDBFE",
    "whisper_lavender": "#EFF6FF",
    "soft_blue": "#EFF6FF",
    "soft_blue_ink": "#1E40AF",
    # Semantic clinical tones
    "pastel_green": "#A7F3D0",
    "pastel_green_soft": "#ECFDF5",
    "pastel_green_ink": "#065F46",
    "pastel_pink": "#FECDD3",
    "pastel_pink_soft": "#FFF1F2",
    "pastel_pink_ink": "#9F1239",
    "pastel_amber": "#FDE68A",
    "pastel_amber_soft": "#FFFBEB",
    "pastel_amber_ink": "#92400E",
    # Neutrals
    "bg": "#F6F8FC",
    "surface": "#FFFFFF",
    "surface_muted": "#F1F5F9",
    "border": "#E2E8F0",
    "border_strong": "#CBD5E1",
    "text_primary": "#0F172A",
    "text_secondary": "#475569",
    "text_muted": "#64748B",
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
  --ws-surface-muted: {COLORS["surface_muted"]};
  --ws-border: {COLORS["border"]};
  --ws-border-strong: {COLORS["border_strong"]};
  --ws-text: {COLORS["text_primary"]};
  --ws-text-secondary: {COLORS["text_secondary"]};
  --ws-text-muted: {COLORS["text_muted"]};
  --ws-radius-sm: 10px;
  --ws-radius-md: 14px;
  --ws-radius-lg: 18px;
  --ws-shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.04), 0 4px 12px rgba(37, 99, 235, 0.04);
  --ws-shadow-md: 0 4px 14px rgba(15, 23, 42, 0.06), 0 16px 36px rgba(37, 99, 235, 0.08);
}}

html, body, [class*="css"], .stApp {{
  font-family: {FONT_STACK};
  color: var(--ws-text);
  background-color: var(--ws-bg);
}}

.stApp {{
  background:
    radial-gradient(920px 420px at 4% -6%, rgba(219, 234, 254, 0.72), transparent 60%),
    radial-gradient(760px 380px at 96% 0%, rgba(239, 246, 255, 0.90), transparent 58%),
    var(--ws-bg);
}}

header[data-testid="stHeader"] {{
  background: rgba(246, 248, 252, 0.82);
  backdrop-filter: blur(10px);
}}

.main .block-container {{
  padding-top: 1.45rem;
  padding-bottom: 2.5rem;
  max-width: 1380px;
}}

/* Sidebar */
section[data-testid="stSidebar"] {{
  background-color: var(--ws-surface);
  border-right: 1px solid var(--ws-border);
}}

section[data-testid="stSidebar"] > div {{
  padding-top: 1.2rem;
}}

.ws-brand {{
  display: flex;
  align-items: center;
  gap: 0.72rem;
  padding: 0.25rem 0.2rem 0.9rem 0.2rem;
  margin-bottom: 0.45rem;
  border-bottom: 1px solid var(--ws-border);
}}

.ws-brand-mark {{
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: linear-gradient(135deg, var(--ws-primary), var(--ws-sky));
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  box-shadow: 0 6px 16px rgba(37, 99, 235, 0.25);
}}

.ws-brand-title {{
  font-size: 1.1rem;
  font-weight: 760;
  letter-spacing: -0.02em;
  color: var(--ws-navy);
  line-height: 1.15;
}}

.ws-brand-sub {{
  font-size: 0.72rem;
  color: var(--ws-text-muted);
  margin-top: 0.1rem;
}}

.ws-privacy-chip {{
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.28rem 0.66rem;
  border-radius: 999px;
  background: var(--ws-green-soft);
  border: 1px solid var(--ws-green);
  color: var(--ws-green-ink);
  font-size: 0.7rem;
  font-weight: 650;
  margin: 0.5rem 0 0.85rem 0;
}}

.ws-user-card {{
  background: var(--ws-bg);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-md);
  padding: 0.72rem 0.85rem;
  margin-bottom: 0.75rem;
}}

.ws-user-label {{
  font-size: 0.68rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--ws-text-muted);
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
  color: var(--ws-navy);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}}

.ws-nav-label {{
  font-size: 0.68rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.07em;
  color: var(--ws-text-muted);
  margin: 0.78rem 0 0.35rem 0.15rem;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] {{
  gap: 0.26rem;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label {{
  background: transparent;
  border: 1px solid transparent;
  border-radius: 10px;
  padding: 0.5rem 0.78rem;
  margin: 0;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {{
  background: var(--ws-bg);
  border-color: var(--ws-border);
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {{
  background: var(--ws-primary-soft);
  border-color: var(--ws-primary-border);
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p {{
  color: var(--ws-primary);
  font-weight: 660;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child {{
  display: none;
}}

/* Hero / page header */
.ws-hero {{
  background: linear-gradient(125deg, #FFFFFF 0%, #F8FBFF 55%, #EFF6FF 100%);
  border: 1px solid var(--ws-border);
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
  font-size: 0.7rem;
  font-weight: 750;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--ws-primary);
  margin-bottom: 0.25rem;
}}

.ws-hero-title {{
  font-size: 1.56rem;
  font-weight: 780;
  letter-spacing: -0.025em;
  color: var(--ws-navy);
  margin: 0;
  line-height: 1.18;
}}

.ws-hero-subtitle {{
  font-size: 0.9rem;
  color: var(--ws-text-secondary);
  margin-top: 0.28rem;
  max-width: 720px;
  line-height: 1.45;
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
  color: var(--ws-navy);
}}

.ws-section-sub {{
  font-size: 0.8rem;
  color: var(--ws-text-muted);
}}

/* Cards */
.ws-card {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-md);
  padding: 1.05rem 1.2rem;
  box-shadow: var(--ws-shadow-sm);
  margin-bottom: 0.85rem;
}}

.ws-card-soft {{
  background: linear-gradient(180deg, #FFFFFF 0%, #F8FAFC 100%);
}}

/* KPI stat card */
.ws-kpi {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-md);
  padding: 0.95rem 1.1rem;
  box-shadow: var(--ws-shadow-sm);
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 0.3rem;
  margin-bottom: 0.7rem;
  position: relative;
  overflow: hidden;
}}

.ws-kpi::before {{
  content: "";
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 3px;
  background: var(--ws-sky);
}}

.ws-kpi.tone-purple::before {{ background: var(--ws-primary); }}
.ws-kpi.tone-lavender::before {{ background: #60A5FA; }}
.ws-kpi.tone-blue::before {{ background: var(--ws-primary); }}
.ws-kpi.tone-green::before {{ background: #10B981; }}
.ws-kpi.tone-pink::before {{ background: #E11D48; }}
.ws-kpi.tone-amber::before {{ background: #D97706; }}

.ws-kpi-top {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}}

.ws-kpi-label {{
  font-size: 0.72rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.055em;
  color: var(--ws-text-muted);
}}

.ws-kpi-value {{
  font-size: 1.48rem;
  font-weight: 780;
  letter-spacing: -0.025em;
  color: var(--ws-navy);
  line-height: 1.2;
  word-break: break-word;
}}

.ws-kpi-value.compact {{
  font-size: 1.16rem;
}}

.ws-kpi-sub {{
  font-size: 0.77rem;
  color: var(--ws-text-secondary);
  line-height: 1.38;
}}

/* Pills */
.ws-pill {{
  display: inline-flex;
  align-items: center;
  gap: 0.32rem;
  padding: 0.22rem 0.62rem;
  border-radius: 999px;
  font-size: 0.71rem;
  font-weight: 660;
  letter-spacing: 0.02em;
  line-height: 1.2;
  border: 1px solid transparent;
  white-space: nowrap;
}}

.ws-pill-dot {{
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  display: inline-block;
}}

.ws-pill.purple, .ws-pill.blue {{
  background: var(--ws-primary-soft);
  border-color: var(--ws-primary-border);
  color: var(--ws-sky-ink);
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
  background: var(--ws-surface-muted);
  border-color: var(--ws-border);
  color: var(--ws-text-secondary);
}}

/* Callouts */
.ws-callout {{
  border-radius: var(--ws-radius-md);
  padding: 0.85rem 1.02rem;
  margin-bottom: 0.85rem;
  border: 1px solid var(--ws-border);
  font-size: 0.86rem;
  line-height: 1.5;
  color: var(--ws-text);
}}

.ws-callout-title {{
  font-size: 0.73rem;
  font-weight: 760;
  text-transform: uppercase;
  letter-spacing: 0.055em;
  margin-bottom: 0.24rem;
}}

.ws-callout.blue, .ws-callout.purple {{
  background: var(--ws-primary-soft);
  border-color: var(--ws-primary-border);
}}
.ws-callout.blue .ws-callout-title, .ws-callout.purple .ws-callout-title {{
  color: var(--ws-sky-ink);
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
  background: var(--ws-bg);
  border: 1px solid var(--ws-border);
  border-radius: 12px;
  padding: 0.68rem 0.82rem;
}}

.ws-kv-key {{
  font-size: 0.69rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.045em;
  color: var(--ws-text-muted);
  margin-bottom: 0.28rem;
}}

.ws-kv-val {{
  font-size: 0.87rem;
  font-weight: 640;
  color: var(--ws-navy);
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
  font-size: 0.95rem;
  font-weight: 720;
  color: var(--ws-navy);
}}

.ws-empty-desc {{
  font-size: 0.83rem;
  color: var(--ws-text-muted);
  margin-top: 0.25rem;
}}

/* Sign-in card */
.ws-login-header {{
  background: linear-gradient(135deg, #FFFFFF 0%, #F0F6FF 55%, #DBEAFE 100%);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-lg) var(--ws-radius-lg) 0 0;
  padding: 1.6rem 1.5rem 1.25rem 1.5rem;
  text-align: center;
  margin-bottom: -1px;
}}

.ws-login-badge {{
  width: 52px;
  height: 52px;
  border-radius: 16px;
  background: linear-gradient(135deg, var(--ws-primary), var(--ws-sky));
  margin: 0 auto 0.85rem auto;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 10px 24px rgba(37, 99, 235, 0.28);
}}

.ws-login-title {{
  font-size: 1.48rem;
  font-weight: 780;
  letter-spacing: -0.02em;
  color: var(--ws-navy);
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
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-md);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  font-size: 0.76rem;
  color: var(--ws-text-secondary);
  line-height: 1.45;
}}

.ws-footer strong {{ color: var(--ws-navy); }}

/* Streamlit widget polish */
div[data-testid="stForm"] {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-md);
  padding: 1.1rem 1.2rem;
  box-shadow: var(--ws-shadow-sm);
}}

div[data-testid="stVerticalBlockBorderWrapper"] {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border) !important;
  border-radius: var(--ws-radius-md) !important;
  box-shadow: var(--ws-shadow-sm);
}}

div[data-testid="stExpander"] {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-md);
  box-shadow: var(--ws-shadow-sm);
  overflow: hidden;
  margin-bottom: 0.65rem;
}}

div[data-testid="stExpander"] summary {{
  background: var(--ws-surface);
  font-weight: 640;
  color: var(--ws-navy);
}}

div[data-testid="stExpander"] summary:hover {{
  background: var(--ws-bg);
}}

div[data-testid="stDataFrame"] {{
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-sm);
  overflow: hidden;
  background: var(--ws-surface);
}}

.stButton > button, div[data-testid="stFormSubmitButton"] > button {{
  border-radius: 10px;
  font-weight: 620;
  font-size: 0.85rem;
  border: 1px solid var(--ws-border-strong);
  background: var(--ws-surface);
  color: var(--ws-primary);
  padding: 0.5rem 0.95rem;
  transition: all 0.15s ease;
}}

.stButton > button:hover, div[data-testid="stFormSubmitButton"] > button:hover {{
  background: var(--ws-primary-soft);
  border-color: var(--ws-sky);
  color: var(--ws-primary-hover);
}}

.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button[kind="primary"] {{
  background: linear-gradient(135deg, var(--ws-primary), var(--ws-sky));
  border-color: var(--ws-primary);
  color: #FFFFFF;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.24);
}}

.stButton > button[kind="primary"]:hover, div[data-testid="stFormSubmitButton"] > button[kind="primary"]:hover {{
  background: linear-gradient(135deg, var(--ws-primary-hover), var(--ws-primary));
  color: #FFFFFF;
}}

div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div {{
  border-radius: 10px !important;
  border-color: var(--ws-border) !important;
  background-color: var(--ws-surface) !important;
}}

div[data-baseweb="input"] > div:focus-within,
div[data-baseweb="select"] > div:focus-within {{
  border-color: var(--ws-sky) !important;
  box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.2) !important;
}}

/* Mobile responsive */
@media (max-width: 768px) {{
  .main .block-container {{
    padding-left: 0.9rem;
    padding-right: 0.9rem;
    padding-top: 1rem;
  }}
  .ws-hero {{ padding: 1rem 1.05rem; }}
  .ws-hero-title {{ font-size: 1.28rem; }}
  .ws-kpi-value {{ font-size: 1.24rem; }}
}}
</style>
"""


def inject_theme() -> None:
    """Inject the Precision Blue SaaS CSS theme into the current Streamlit run."""
    st.markdown(APP_CSS, unsafe_allow_html=True)


def apply_clinical_plotly_layout(
    fig: go.Figure,
    *,
    title: str | None = None,
    xaxis_title: str | None = None,
    yaxis_title: str | None = None,
    height: int = 380,
) -> go.Figure:
    """Apply consistent Precision Blue SaaS styling to a Plotly figure."""
    layout_kwargs: dict[str, object] = {
        "height": height,
        "paper_bgcolor": COLORS["surface"],
        "plot_bgcolor": "#FAFCFF",
        "font": {"family": FONT_STACK, "color": COLORS["text_primary"], "size": 12},
        "margin": {"l": 48, "r": 24, "t": 54 if title else 24, "b": 46},
        "legend": {
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "right",
            "x": 1.0,
            "bgcolor": "rgba(255,255,255,0)",
            "font": {"size": 11, "color": COLORS["text_secondary"]},
        },
        "xaxis": {
            "showgrid": True,
            "gridcolor": "#E8EEF7",
            "zeroline": False,
            "linecolor": COLORS["border"],
            "title": {"text": xaxis_title, "font": {"size": 12, "color": COLORS["text_secondary"]}}
            if xaxis_title
            else None,
        },
        "yaxis": {
            "showgrid": True,
            "gridcolor": "#E8EEF7",
            "zeroline": False,
            "linecolor": COLORS["border"],
            "title": {"text": yaxis_title, "font": {"size": 12, "color": COLORS["text_secondary"]}}
            if yaxis_title
            else None,
        },
        "hoverlabel": {
            "bgcolor": COLORS["surface"],
            "bordercolor": COLORS["primary_border"],
            "font": {"family": FONT_STACK, "color": COLORS["text_primary"], "size": 12},
        },
    }
    if title:
        layout_kwargs["title"] = {
            "text": title,
            "x": 0.0,
            "xanchor": "left",
            "font": {"size": 14, "color": COLORS["navy"]},
        }
    fig.update_layout(**layout_kwargs)
    return fig
