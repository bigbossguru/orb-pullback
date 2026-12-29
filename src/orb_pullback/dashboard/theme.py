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


def inject_css() -> str:
    t = TOKENS
    return f"""
<style>
  .stApp {{ background: {t["bg"]}; color: {t["text"]}; }}
  [data-testid="stHeader"] {{ background: {t["bg"]}; }}
  .block-container {{ padding-top: 1rem; max-width: 1400px; }}
  h1, h2, h3, p, label, .stMarkdown {{ color: {t["text"]}; }}
  div[data-testid="stMetricValue"] {{ font-family: ui-monospace, Consolas, monospace; }}
  div[data-testid="stMetricLabel"] {{ color: {t["muted"]}; letter-spacing: 0.06em; text-transform: uppercase; font-size: 0.7rem; }}
  .orb-panel {{ background: {t["panel"]}; border: 1px solid {t["border"]}; border-radius: 4px; padding: 12px 14px; }}
  .orb-muted {{ color: {t["muted"]}; }}
  .orb-up {{ color: {t["up"]}; }}
  .orb-down {{ color: {t["down"]}; }}
  .orb-accent {{ color: {t["accent"]}; }}
  [data-testid="stTabs"] button {{ color: {t["muted"]}; }}
</style>
"""
