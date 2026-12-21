"""Design tokens, scoped CSS, and Plotly styling for Wi-FiSense (Light Clinical SaaS)."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

COLORS = {
    "deep_purple": "#5B3CC4",
    "deep_purple_hover": "#4A2FA8",
    "lavender": "#8B75E8",
    "light_lavender": "#DCD2FF",
    "whisper_lavender": "#EFEBFF",
    "soft_blue": "#EAF0FF",
    "soft_blue_ink": "#274799",
    "pastel_green": "#BFE8D0",
    "pastel_green_soft": "#E9F7EF",
    "pastel_green_ink": "#165E3B",
    "pastel_pink": "#F9D6E3",
    "pastel_pink_soft": "#FDF0F5",
    "pastel_pink_ink": "#8E224B",
    "pastel_amber": "#FDECC8",
    "pastel_amber_soft": "#FFF8E9",
    "pastel_amber_ink": "#7A4E09",
    "bg": "#F8F7FC",
    "surface": "#FFFFFF",
    "surface_muted": "#F4F2FA",
    "border": "#E6E1F3",
    "border_strong": "#DCD2FF",
    "text_primary": "#1E1B2E",
    "text_secondary": "#544F6E",
    "text_muted": "#7A7492",
}

FONT_STACK = (
    '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, '
    '"Helvetica Neue", Arial, sans-serif'
)

APP_CSS = f"""
<style>
:root {{
  --ws-purple: {COLORS["deep_purple"]};
  --ws-purple-hover: {COLORS["deep_purple_hover"]};
  --ws-lavender: {COLORS["lavender"]};
  --ws-light-lavender: {COLORS["light_lavender"]};
  --ws-whisper-lavender: {COLORS["whisper_lavender"]};
  --ws-soft-blue: {COLORS["soft_blue"]};
  --ws-soft-blue-ink: {COLORS["soft_blue_ink"]};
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
  --ws-shadow-sm: 0 1px 2px rgba(30, 27, 46, 0.04), 0 4px 12px rgba(91, 60, 196, 0.04);
  --ws-shadow-md: 0 4px 12px rgba(30, 27, 46, 0.05), 0 14px 32px rgba(91, 60, 196, 0.07);
}}

html, body, [class*="css"], .stApp {{
  font-family: {FONT_STACK};
  color: var(--ws-text);
  background-color: var(--ws-bg);
}}

.stApp {{
  background:
    radial-gradient(900px 420px at 8% -5%, rgba(220, 210, 255, 0.34), transparent 60%),
    radial-gradient(760px 380px at 96% 0%, rgba(234, 240, 255, 0.72), transparent 58%),
    var(--ws-bg);
}}

/* Keep header usable for mobile sidebar toggle while removing heavy chrome */
header[data-testid="stHeader"] {{
  background: rgba(248, 247, 252, 0.78);
  backdrop-filter: blur(10px);
}}

.main .block-container {{
  padding-top: 1.5rem;
  padding-bottom: 2.5rem;
  max-width: 1380px;
}}

/* Sidebar surface */
section[data-testid="stSidebar"] {{
  background-color: var(--ws-surface);
  border-right: 1px solid var(--ws-border);
}}

section[data-testid="stSidebar"] > div {{
  padding-top: 1.25rem;
}}

/* Sidebar brand block */
.ws-brand {{
  display: flex;
  align-items: center;
  gap: 0.72rem;
  padding: 0.25rem 0.2rem 0.9rem 0.2rem;
  margin-bottom: 0.45rem;
  border-bottom: 1px solid var(--ws-border);
}}

.ws-brand-mark {{
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: linear-gradient(135deg, var(--ws-purple), var(--ws-lavender));
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  box-shadow: 0 6px 14px rgba(91, 60, 196, 0.22);
}}

.ws-brand-title {{
  font-size: 1.08rem;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ws-text);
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
  padding: 0.28rem 0.62rem;
  border-radius: 999px;
  background: var(--ws-green-soft);
  border: 1px solid var(--ws-green);
  color: var(--ws-green-ink);
  font-size: 0.7rem;
  font-weight: 600;
  margin: 0.5rem 0 0.85rem 0;
}}

.ws-user-card {{
  background: var(--ws-bg);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-md);
  padding: 0.75rem 0.85rem;
  margin-bottom: 0.75rem;
}}

.ws-user-label {{
  font-size: 0.68rem;
  font-weight: 600;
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
  font-weight: 600;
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
  color: var(--ws-text-muted);
  margin: 0.75rem 0 0.35rem 0.15rem;
}}

/* Refined sidebar radio navigation */
section[data-testid="stSidebar"] div[role="radiogroup"] {{
  gap: 0.28rem;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label {{
  background: transparent;
  border: 1px solid transparent;
  border-radius: 11px;
  padding: 0.52rem 0.78rem;
  margin: 0;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {{
  background: var(--ws-bg);
  border-color: var(--ws-border);
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {{
  background: var(--ws-whisper-lavender);
  border-color: var(--ws-light-lavender);
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p {{
  color: var(--ws-purple);
  font-weight: 650;
}}

section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child {{
  display: none;
}}

/* Hero / page header */
.ws-hero {{
  background: linear-gradient(125deg, #FFFFFF 0%, #F7F5FE 62%, #EEF3FF 100%);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-lg);
  padding: 1.2rem 1.45rem;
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
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--ws-purple);
  margin-bottom: 0.25rem;
}}

.ws-hero-title {{
  font-size: 1.55rem;
  font-weight: 750;
  letter-spacing: -0.025em;
  color: var(--ws-text);
  margin: 0;
  line-height: 1.18;
}}

.ws-hero-subtitle {{
  font-size: 0.88rem;
  color: var(--ws-text-secondary);
  margin-top: 0.28rem;
  max-width: 680px;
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
  margin: 1.15rem 0 0.62rem 0;
}}

.ws-section-title {{
  font-size: 1.02rem;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--ws-text);
}}

.ws-section-sub {{
  font-size: 0.8rem;
  color: var(--ws-text-muted);
}}

/* Generic white card */
.ws-card {{
  background: var(--ws-surface);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-md);
  padding: 1.05rem 1.2rem;
  box-shadow: var(--ws-shadow-sm);
  margin-bottom: 0.85rem;
}}

.ws-card-soft {{
  background: linear-gradient(180deg, #FFFFFF 0%, #FAF9FE 100%);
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
  background: var(--ws-lavender);
}}

.ws-kpi.tone-purple::before {{ background: var(--ws-purple); }}
.ws-kpi.tone-lavender::before {{ background: var(--ws-lavender); }}
.ws-kpi.tone-blue::before {{ background: #6E93E6; }}
.ws-kpi.tone-green::before {{ background: #3FA673; }}
.ws-kpi.tone-pink::before {{ background: #D45E8B; }}
.ws-kpi.tone-amber::before {{ background: #D49A2A; }}

.ws-kpi-top {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}}

.ws-kpi-label {{
  font-size: 0.73rem;
  font-weight: 650;
  text-transform: uppercase;
  letter-spacing: 0.055em;
  color: var(--ws-text-muted);
}}

.ws-kpi-value {{
  font-size: 1.48rem;
  font-weight: 760;
  letter-spacing: -0.025em;
  color: var(--ws-text);
  line-height: 1.2;
  word-break: break-word;
}}

.ws-kpi-value.compact {{
  font-size: 1.18rem;
}}

.ws-kpi-sub {{
  font-size: 0.76rem;
  color: var(--ws-text-secondary);
  line-height: 1.35;
}}

/* Status / provenance pill */
.ws-pill {{
  display: inline-flex;
  align-items: center;
  gap: 0.32rem;
  padding: 0.22rem 0.62rem;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 650;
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

.ws-pill.purple {{
  background: var(--ws-whisper-lavender);
  border-color: var(--ws-light-lavender);
  color: var(--ws-purple);
}}

.ws-pill.blue {{
  background: var(--ws-soft-blue);
  border-color: #CBD9FA;
  color: var(--ws-soft-blue-ink);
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

/* Callout banners */
.ws-callout {{
  border-radius: var(--ws-radius-md);
  padding: 0.82rem 1rem;
  margin-bottom: 0.85rem;
  border: 1px solid var(--ws-border);
  font-size: 0.85rem;
  line-height: 1.48;
  color: var(--ws-text);
}}

.ws-callout-title {{
  font-size: 0.74rem;
  font-weight: 750;
  text-transform: uppercase;
  letter-spacing: 0.055em;
  margin-bottom: 0.22rem;
}}

.ws-callout.blue {{
  background: var(--ws-soft-blue);
  border-color: #CEDCFA;
}}
.ws-callout.blue .ws-callout-title {{ color: var(--ws-soft-blue-ink); }}

.ws-callout.purple {{
  background: var(--ws-whisper-lavender);
  border-color: var(--ws-light-lavender);
}}
.ws-callout.purple .ws-callout-title {{ color: var(--ws-purple); }}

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

/* Hardware capability grid */
.ws-kv-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
  gap: 0.65rem;
}}

.ws-kv-item {{
  background: var(--ws-bg);
  border: 1px solid var(--ws-border);
  border-radius: 12px;
  padding: 0.68rem 0.82rem;
}}

.ws-kv-key {{
  font-size: 0.7rem;
  font-weight: 650;
  text-transform: uppercase;
  letter-spacing: 0.045em;
  color: var(--ws-text-muted);
  margin-bottom: 0.28rem;
}}

.ws-kv-val {{
  font-size: 0.86rem;
  font-weight: 620;
  color: var(--ws-text);
  word-break: break-word;
}}

/* Alert metadata strip */
.ws-meta-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 0.55rem;
  margin-bottom: 0.7rem;
}}

/* Empty state card */
.ws-empty {{
  background: var(--ws-surface);
  border: 1px dashed var(--ws-border-strong);
  border-radius: var(--ws-radius-md);
  padding: 1.5rem 1.2rem;
  text-align: center;
  margin-bottom: 0.85rem;
}}

.ws-empty-title {{
  font-size: 0.94rem;
  font-weight: 700;
  color: var(--ws-text);
}}

.ws-empty-desc {{
  font-size: 0.82rem;
  color: var(--ws-text-muted);
  margin-top: 0.25rem;
}}

/* Sign-in card */
.ws-login-header {{
  background: linear-gradient(135deg, #FFFFFF 0%, #F3EFFF 58%, #EAF0FF 100%);
  border: 1px solid var(--ws-border);
  border-radius: var(--ws-radius-lg) var(--ws-radius-lg) 0 0;
  padding: 1.6rem 1.5rem 1.25rem 1.5rem;
  text-align: center;
  margin-bottom: -1px;
}}

.ws-login-badge {{
  width: 50px;
  height: 50px;
  border-radius: 16px;
  background: linear-gradient(135deg, var(--ws-purple), var(--ws-lavender));
  margin: 0 auto 0.85rem auto;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 10px 22px rgba(91, 60, 196, 0.24);
}}

.ws-login-title {{
  font-size: 1.45rem;
  font-weight: 760;
  letter-spacing: -0.02em;
  color: var(--ws-text);
  margin: 0;
}}

.ws-login-sub {{
  font-size: 0.85rem;
  color: var(--ws-text-secondary);
  margin-top: 0.3rem;
}}

/* Footer */
.ws-footer {{
  margin-top: 1.75rem;
  padding: 0.9rem 1.15rem;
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

.ws-footer strong {{
  color: var(--ws-text);
}}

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
  font-weight: 600;
  color: var(--ws-text);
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
  font-weight: 600;
  font-size: 0.85rem;
  border: 1px solid var(--ws-border-strong);
  background: var(--ws-surface);
  color: var(--ws-purple);
  padding: 0.48rem 0.95rem;
  transition: all 0.15s ease;
}}

.stButton > button:hover, div[data-testid="stFormSubmitButton"] > button:hover {{
  background: var(--ws-whisper-lavender);
  border-color: var(--ws-lavender);
  color: var(--ws-purple-hover);
}}

.stButton > button[kind="primary"], div[data-testid="stFormSubmitButton"] > button[kind="primary"] {{
  background: linear-gradient(135deg, var(--ws-purple), var(--ws-lavender));
  border-color: var(--ws-purple);
  color: #FFFFFF;
  box-shadow: 0 4px 12px rgba(91, 60, 196, 0.22);
}}

.stButton > button[kind="primary"]:hover, div[data-testid="stFormSubmitButton"] > button[kind="primary"]:hover {{
  background: linear-gradient(135deg, var(--ws-purple-hover), var(--ws-purple));
  color: #FFFFFF;
}}

/* Inputs */
div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div {{
  border-radius: 10px !important;
  border-color: var(--ws-border) !important;
  background-color: var(--ws-surface) !important;
}}

div[data-baseweb="input"] > div:focus-within,
div[data-baseweb="select"] > div:focus-within {{
  border-color: var(--ws-lavender) !important;
  box-shadow: 0 0 0 2px rgba(139, 117, 232, 0.18) !important;
}}

/* Responsive adjustments */
@media (max-width: 768px) {{
  .main .block-container {{
    padding-left: 0.9rem;
    padding-right: 0.9rem;
    padding-top: 1rem;
  }}
  .ws-hero {{
    padding: 1rem 1.05rem;
  }}
  .ws-hero-title {{
    font-size: 1.28rem;
  }}
  .ws-kpi-value {{
    font-size: 1.25rem;
  }}
}}
</style>
"""


def inject_theme() -> None:
    """Inject the Light Clinical SaaS CSS theme into the current Streamlit run."""
    st.markdown(APP_CSS, unsafe_allow_html=True)


def apply_clinical_plotly_layout(
    fig: go.Figure,
    *,
    title: str | None = None,
    xaxis_title: str | None = None,
    yaxis_title: str | None = None,
    height: int = 380,
) -> go.Figure:
    """Apply consistent light clinical SaaS styling to a Plotly figure."""
    layout_kwargs: dict[str, object] = {
        "height": height,
        "paper_bgcolor": COLORS["surface"],
        "plot_bgcolor": "#FCFBFF",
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
            "gridcolor": "#EEEAF7",
            "zeroline": False,
            "linecolor": COLORS["border"],
            "title": {"text": xaxis_title, "font": {"size": 12, "color": COLORS["text_secondary"]}}
            if xaxis_title
            else None,
        },
        "yaxis": {
            "showgrid": True,
            "gridcolor": "#EEEAF7",
            "zeroline": False,
            "linecolor": COLORS["border"],
            "title": {"text": yaxis_title, "font": {"size": 12, "color": COLORS["text_secondary"]}}
            if yaxis_title
            else None,
        },
        "hoverlabel": {
            "bgcolor": COLORS["surface"],
            "bordercolor": COLORS["light_lavender"],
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
