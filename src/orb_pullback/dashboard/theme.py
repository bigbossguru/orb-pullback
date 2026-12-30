"""Trading-desk tokens and Streamlit CSS for the dashboard."""

from __future__ import annotations

TOKENS: dict[str, str] = {
    "bg": "#0b0d10",
    "panel": "#0e1116",
    "panel2": "#12151c",
    "border": "#1e242c",
    "text": "#e6edf3",
    "muted": "#6e7681",
    "muted2": "#8b949e",
    "up": "#3dd68c",
    "down": "#f85149",
    "accent": "#f0b429",
    "blue": "#5b9fd4",
    "vwap": "#E91E63",
}

_FONT_UI = '"IBM Plex Sans", "Segoe UI", "Helvetica Neue", sans-serif'
_FONT_MONO = '"IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'


def inject_css() -> str:
    t = TOKENS
    ui = _FONT_UI
    mono = _FONT_MONO
    return f"""
<style>
  @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap');

  .stApp,
  .stApp p, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp h4,
  [data-testid="stMarkdownContainer"],
  [data-testid="stCaptionContainer"],
  [data-testid="stMetric"],
  [data-testid="stMetricLabel"],
  [data-testid="stMetricValue"],
  [data-testid="stTabs"] button,
  [data-baseweb="select"],
  [data-baseweb="input"],
  [data-testid="stSelectbox"],
  [data-testid="stAlert"],
  .orb-panel, .orb-kpi, .orb-topbar, .orb-kpi-label, .orb-kpi-value,
  .orb-section, .orb-section-title, .orb-section-hint, .orb-tile-value,
  .orb-review-note, .orb-review-card, .orb-tip {{
    font-family: {ui} !important;
  }}
  code, pre, .stCodeBlock, .orb-mono, .orb-kpi-value, .orb-hash {{
    font-family: {mono} !important;
  }}
  .material-icons, [data-testid="stIconMaterial"],
  [data-testid="stExpanderToggleIcon"],
  span[class*="material"] {{
    font-family: "Material Symbols Rounded", "Material Icons", sans-serif !important;
  }}

  .stApp {{
    background: {t["bg"]} !important;
    color: {t["text"]} !important;
  }}

  [data-testid="stHeader"],
  header[data-testid="stHeader"] {{
    height: 0 !important;
    min-height: 0 !important;
    max-height: 0 !important;
    opacity: 0 !important;
    pointer-events: none !important;
    border: none !important;
    background: transparent !important;
  }}
  [data-testid="stToolbar"],
  #MainMenu,
  footer,
  [data-testid="stDecoration"],
  [data-testid="stStatusWidget"],
  [data-testid="stSidebarCollapsedControl"] {{
    display: none !important;
  }}

  .block-container,
  [data-testid="stMainBlockContainer"],
  [data-testid="stAppViewBlockContainer"] {{
    padding-top: 0.75rem !important;
    padding-bottom: 2rem !important;
    padding-left: 1.5rem !important;
    padding-right: 1.5rem !important;
    max-width: 1360px;
  }}
  [data-testid="stVerticalBlock"] {{
    gap: 0.65rem !important;
  }}
  [data-testid="stMarkdownContainer"],
  [data-testid="stCaptionContainer"] {{
    margin: 0 !important;
  }}
  .stElementContainer {{
    margin-bottom: 0 !important;
  }}

  h1, h2, h3, h4, p, label, .stMarkdown, .stCaption, .stText {{
    color: {t["text"]} !important;
  }}
  h1 {{ font-size: 1.35rem !important; font-weight: 600 !important; margin: 0.2rem 0 !important; }}
  h2 {{ font-size: 1.15rem !important; font-weight: 600 !important; margin: 0.2rem 0 !important; }}
  h3 {{
    font-size: 1rem !important;
    font-weight: 600 !important;
    letter-spacing: 0 !important;
    text-transform: none !important;
    margin: 0.35rem 0 0.2rem !important;
  }}
  .stCaption, [data-testid="stCaptionContainer"] {{
    color: {t["muted"]} !important;
    font-size: 0.82rem !important;
    line-height: 1.45 !important;
  }}

  /* Tabs */
  [data-testid="stTabs"] [data-baseweb="tab-list"] {{
    position: sticky;
    top: 0;
    z-index: 100;
    gap: 0.25rem !important;
    background: {t["panel2"]} !important;
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 4px;
    margin-bottom: 0.85rem;
  }}
  [data-testid="stTabs"] [data-baseweb="tab-border"],
  [data-testid="stTabs"] [data-baseweb="tab-highlight"] {{
    display: none !important;
  }}
  [data-testid="stTabs"] button {{
    color: {t["muted"]} !important;
    font-size: 0.9rem !important;
    font-weight: 500 !important;
    letter-spacing: 0 !important;
    text-transform: none !important;
    background: transparent !important;
    padding: 10px 18px !important;
    border-radius: 6px !important;
    border-bottom: none !important;
  }}
  [data-testid="stTabs"] button:hover {{
    color: {t["text"]} !important;
    background: {t["panel"]} !important;
  }}
  [data-testid="stTabs"] button[aria-selected="true"] {{
    color: {t["bg"]} !important;
    background: {t["accent"]} !important;
  }}

  [data-testid="stMetric"] {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 10px 12px;
  }}
  [data-testid="stMetricLabel"] {{
    color: {t["muted"]} !important;
    letter-spacing: 0 !important;
    text-transform: none !important;
    font-size: 0.78rem !important;
    font-weight: 500 !important;
  }}
  [data-testid="stMetricValue"] {{
    color: {t["text"]} !important;
    font-family: {mono} !important;
    font-size: 1.15rem !important;
  }}

  [data-testid="stSelectbox"] label,
  [data-testid="stTextInput"] label,
  [data-testid="stNumberInput"] label,
  [data-testid="stCheckbox"] label {{
    color: {t["muted"]} !important;
    letter-spacing: 0 !important;
    text-transform: none !important;
    font-size: 0.82rem !important;
    font-weight: 500 !important;
  }}
  [data-baseweb="select"] > div,
  [data-baseweb="input"] {{
    background-color: {t["panel"]} !important;
    border-color: {t["border"]} !important;
    color: {t["text"]} !important;
    min-height: 40px !important;
    border-radius: 8px !important;
  }}

  [data-testid="stDataFrame"],
  [data-testid="stTable"] {{
    border: 1px solid {t["border"]};
    border-radius: 8px;
    overflow: hidden;
  }}
  [data-testid="stAlert"] {{
    border-radius: 8px;
    border: 1px solid {t["border"]};
    padding-top: 0.65rem !important;
    padding-bottom: 0.65rem !important;
  }}
  [data-testid="stExpander"] {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
  }}
  hr {{
    border-color: {t["border"]} !important;
    margin: 0.75rem 0 !important;
  }}

  iframe[title="streamlit_lightweight_charts_v5.lightweight_charts_v5_component"] {{
    min-height: 620px;
  }}
  [data-testid="stVegaLiteChart"],
  [data-testid="stArrowVegaLiteChart"] {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 6px;
  }}

  .orb-section {{
    margin: 0 0 0.85rem;
  }}
  .orb-section-title {{
    display: flex;
    align-items: baseline;
    gap: 0.55rem;
    margin: 0 0 0.45rem;
    font-size: 0.95rem;
    font-weight: 600;
    color: {t["text"]};
  }}
  .orb-section-hint {{
    font-size: 0.78rem;
    font-weight: 400;
    color: {t["muted"]};
  }}
  .orb-section-label {{
    color: {t["muted"]};
    font-size: 0.75rem;
    font-weight: 600;
    letter-spacing: 0.02em;
    margin: 0 0 8px;
  }}

  .orb-panel {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 12px 14px;
    color: {t["text"]};
    min-width: 0;
  }}
  .orb-funnel-slot {{
    display: flex;
    justify-content: flex-end;
    width: 100%;
  }}
  .orb-funnel-slot > .orb-funnel {{
    margin-left: auto;
  }}
  .orb-topbar {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px 14px;
    margin: 0 0 0.75rem;
  }}
  .orb-topbar > .orb-delay {{
    margin-left: auto;
    max-width: min(460px, 100%);
    text-align: right;
    white-space: normal;
    line-height: 1.4;
    font-size: 0.78rem;
    color: {t["muted"]};
  }}
  .orb-brand {{
    font-weight: 700;
    letter-spacing: 0.04em;
    color: {t["text"]};
    font-size: 0.95rem;
  }}
  .orb-kpi-grid {{
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 8px;
    margin: 0;
  }}
  @media (max-width: 1100px) {{
    .orb-kpi-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
  }}
  .orb-kpi {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 10px 12px;
    min-width: 0;
    overflow: hidden;
  }}
  .orb-kpi-label {{
    color: {t["muted"]};
    font-size: 0.75rem;
    font-weight: 500;
    letter-spacing: 0;
    text-transform: none;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    cursor: help;
  }}
  .orb-kpi-value {{
    color: {t["text"]};
    font-size: 0.98rem;
    font-weight: 500;
    margin-top: 4px;
    line-height: 1.35;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }}
  .orb-kpi-value.orb-wrap {{
    white-space: normal;
    font-size: 0.85rem;
    line-height: 1.3;
  }}
  .orb-context-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
    margin: 0;
  }}
  @media (max-width: 800px) {{
    .orb-context-grid {{ grid-template-columns: 1fr; }}
  }}
  .orb-tile-grid {{
    display: grid;
    gap: 8px;
    margin: 0 0 12px;
  }}
  .orb-tile-value {{
    color: {t["text"]};
    font-size: 1.05rem;
    font-family: {mono};
    margin-top: 4px;
  }}
  .orb-review-card {{
    margin-bottom: 8px;
    display: flex;
    align-items: center;
    gap: 12px;
  }}
  .orb-review-note {{
    flex: 1;
    color: {t["muted"]};
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }}
  .orb-muted {{ color: {t["muted"]} !important; }}
  .orb-muted2 {{ color: {t["muted2"]} !important; }}
  .orb-up {{ color: {t["up"]} !important; }}
  .orb-down {{ color: {t["down"]} !important; }}
  .orb-accent {{ color: {t["accent"]} !important; }}
  .orb-live-pill {{
    background: #14301f;
    color: {t["up"]};
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: 600;
  }}
  .orb-tip {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 14px;
    height: 14px;
    border-radius: 50%;
    border: 1px solid {t["border"]};
    color: {t["muted"]};
    font-size: 10px;
    font-weight: 600;
    line-height: 1;
    cursor: help;
  }}
  .orb-legend {{
    color: {t["muted"]};
    font-size: 0.78rem;
    margin-top: 0.35rem;
  }}
  .orb-danger {{
    border-color: #5a2a2a !important;
    background: #1a1010 !important;
  }}
</style>
"""
