"""Dark terminal tokens and Streamlit CSS for the dashboard."""

from __future__ import annotations

TOKENS: dict[str, str] = {
    "bg": "#0b0d10",
    "panel": "#0e1116",
    "border": "#1e242c",
    "text": "#e6edf3",
    "muted": "#6e7681",
    "muted2": "#8b949e",
    "up": "#3dd68c",
    "down": "#f85149",
    "accent": "#f0b429",
    "blue": "#3d8bfd",
    "vwap": "#E91E63",
}

# Single stack everywhere (overrides Streamlit "Source Code Pro" from config.toml).
_FONT = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace"


def inject_css() -> str:
    t = TOKENS
    f = _FONT
    return f"""
<style>
  /* Never use `.stApp *` — it overrides Material Icons and shows
     raw ligature names like keyboard_arrow_right in expanders. */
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
  code, pre, .stCodeBlock,
  .orb-panel, .orb-kpi, .orb-topbar, .orb-mono, .orb-kpi-label, .orb-kpi-value,
  .orb-section-label, .orb-tile-value, .orb-review-note, .orb-review-card {{
    font-family: {f} !important;
  }}
  /* Keep icon font intact */
  .material-icons, [data-testid="stIconMaterial"],
  [data-testid="stExpanderToggleIcon"],
  span[class*="material"] {{
    font-family: "Material Symbols Rounded", "Material Icons", sans-serif !important;
  }}
  .stApp {{
    background: {t["bg"]} !important;
    color: {t["text"]} !important;
  }}

  /* Empty Streamlit chrome overlays the tab navbar — collapse it. */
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
    padding-top: 0.4rem !important;
    padding-bottom: 1rem !important;
    padding-left: 1.1rem !important;
    padding-right: 1.1rem !important;
    max-width: 1400px;
  }}
  [data-testid="stVerticalBlock"] {{
    gap: 0.35rem !important;
  }}
  [data-testid="stMarkdownContainer"],
  [data-testid="stCaptionContainer"] {{
    margin: 0 !important;
    padding-top: 0 !important;
    padding-bottom: 0 !important;
  }}
  .stElementContainer {{
    margin-bottom: 0 !important;
  }}

  h1, h2, h3, h4, p, label, .stMarkdown, .stCaption, .stText {{
    color: {t["text"]} !important;
  }}
  h1 {{ font-size: 1.25rem !important; margin: 0.15rem 0 !important; }}
  h2 {{ font-size: 1.1rem !important; margin: 0.15rem 0 !important; }}
  h3 {{
    font-size: 0.95rem !important;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    margin: 0.2rem 0 0.1rem !important;
    font-weight: 650 !important;
  }}
  .stCaption, [data-testid="stCaptionContainer"] {{
    color: {t["muted2"]} !important;
    font-size: 12px !important;
    line-height: 1.35 !important;
  }}

  /* Tabs = sticky top navbar strip */
  [data-testid="stTabs"] {{
    background: transparent;
    border: none;
    padding: 0;
  }}
  [data-testid="stTabs"] [data-baseweb="tab-list"] {{
    position: sticky;
    top: 0;
    z-index: 100;
    gap: 0 !important;
    background: {t["panel"]} !important;
    border: 1px solid {t["border"]};
    border-radius: 4px;
    padding: 0 4px;
    margin-bottom: 0.45rem;
  }}
  /* Kill BaseWeb full-width orange bar under all tabs */
  [data-testid="stTabs"] [data-baseweb="tab-border"],
  [data-testid="stTabs"] [data-baseweb="tab-highlight"] {{
    display: none !important;
  }}
  [data-testid="stTabs"] button {{
    color: {t["muted2"]} !important;
    font-size: 12px !important;
    font-weight: 650 !important;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    background: transparent !important;
    padding: 10px 16px !important;
    border-radius: 0 !important;
    border-bottom: 2px solid transparent !important;
  }}
  [data-testid="stTabs"] button:hover {{
    color: {t["text"]} !important;
  }}
  [data-testid="stTabs"] button[aria-selected="true"] {{
    color: {t["accent"]} !important;
    border-bottom: 2px solid {t["accent"]} !important;
  }}

  [data-testid="stMetric"] {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 4px;
    padding: 8px 10px;
  }}
  [data-testid="stMetricLabel"] {{
    color: {t["muted"]} !important;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    font-size: 0.65rem !important;
  }}
  [data-testid="stMetricValue"] {{
    color: {t["text"]} !important;
    font-size: 1.05rem !important;
  }}
  [data-testid="stMetricDelta"] {{
    color: {t["muted2"]} !important;
  }}

  [data-testid="stSelectbox"] label,
  [data-testid="stTextInput"] label {{
    color: {t["muted"]} !important;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    font-size: 0.65rem !important;
  }}
  [data-baseweb="select"] > div,
  [data-baseweb="input"] {{
    background-color: {t["panel"]} !important;
    border-color: {t["border"]} !important;
    color: {t["text"]} !important;
    min-height: 38px !important;
  }}
  [data-baseweb="popover"] {{
    background-color: {t["panel"]} !important;
  }}

  [data-testid="stDataFrame"],
  [data-testid="stTable"] {{
    border: 1px solid {t["border"]};
    border-radius: 4px;
    overflow: hidden;
  }}
  [data-testid="stDataFrame"] * {{
    color: {t["text"]} !important;
  }}

  [data-testid="stAlert"] {{
    border-radius: 4px;
    border: 1px solid {t["border"]};
    padding-top: 0.55rem !important;
    padding-bottom: 0.55rem !important;
  }}

  [data-testid="stExpander"] {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 4px;
  }}
  .stCodeBlock, pre, code {{
    background: {t["panel"]} !important;
    color: {t["text"]} !important;
    border: 1px solid {t["border"]};
  }}

  hr {{
    border-color: {t["border"]} !important;
    margin: 0.35rem 0 !important;
  }}

  iframe[title="streamlit_lightweight_charts_v5.lightweight_charts_v5_component"] {{
    min-height: 620px;
  }}

  /* Vega / Streamlit native charts */
  [data-testid="stVegaLiteChart"],
  [data-testid="stArrowVegaLiteChart"] {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 4px;
    padding: 4px;
  }}

  .orb-panel {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 4px;
    padding: 10px 12px;
    color: {t["text"]};
    min-width: 0;
  }}
  /* History/Forward: keep FUNNEL flush to the right column edge. */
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
    gap: 6px 12px;
    margin: 0;
    letter-spacing: 0.02em;
  }}
  .orb-topbar > .orb-delay {{
    margin-left: auto;
    max-width: min(420px, 100%);
    text-align: right;
    white-space: normal;
    line-height: 1.35;
    font-size: 11px;
    color: {t["muted"]};
  }}
  .orb-brand {{
    font-weight: 700;
    letter-spacing: 0.08em;
    color: {t["text"]};
  }}
  .orb-kpi-grid {{
    display: grid;
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 6px;
    margin: 0;
  }}
  @media (max-width: 1100px) {{
    .orb-kpi-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
  }}
  .orb-kpi {{
    background: {t["panel"]};
    border: 1px solid {t["border"]};
    border-radius: 4px;
    padding: 8px 10px;
    min-width: 0;
    overflow: hidden;
  }}
  .orb-kpi-label {{
    color: {t["muted"]};
    font-size: 10px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }}
  .orb-kpi-value {{
    color: {t["text"]};
    font-size: 14px;
    margin-top: 2px;
    line-height: 1.3;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }}
  .orb-context-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px;
    margin: 0;
  }}
  @media (max-width: 800px) {{
    .orb-context-grid {{ grid-template-columns: 1fr; }}
  }}
  .orb-section-label {{
    color: {t["muted"]};
    font-size: 10px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    margin: 2px 0 4px;
  }}
  .orb-tile-grid {{
    display: grid;
    gap: 6px;
    margin: 0 0 10px;
  }}
  .orb-tile-value {{
    color: {t["text"]};
    font-size: 18px;
    margin-top: 4px;
  }}
  .orb-review-card {{
    margin-bottom: 6px;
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
    background: #12261a;
    color: {t["up"]};
    padding: 2px 8px;
    border-radius: 3px;
    font-size: 11px;
    letter-spacing: 0.06em;
  }}
</style>
"""
