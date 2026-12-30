from __future__ import annotations

from datetime import timezone
from typing import Any

import pandas as pd

from orb_pullback.dashboard.theme import TOKENS
from orb_pullback.data.session import ET


def chart_time_et(ts: Any) -> int:
    """Encode America/New_York wall clock as a UTC unix time for Lightweight Charts.

    LWC formats UTCTimestamps with ``getUTCHours`` / ``getUTCMinutes``, so a real
    epoch would show the browser-UTC clock (CET for EU). Passing ET wall time as if
    it were UTC makes the axis and crosshair read NY session time.
    """
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        t = t.tz_localize(ET)
    else:
        t = t.tz_convert(ET)
    wall = t.to_pydatetime().replace(tzinfo=None)
    return int(wall.replace(tzinfo=timezone.utc).timestamp())


def chart_layout(_height: int | None = None) -> dict:
    """LWC chart options for a pane.

    Pane pixel height belongs on the Streamlit pane dict as ``height`` (sibling of
    ``chart``), not inside these options — otherwise lightweight_charts_v5 sums
    ``pane.height`` as NaN and ``setHeight(undefined)`` blanks the canvases.
    """
    t = TOKENS
    return {
        "layout": {
            "background": {"type": "solid", "color": t["bg"]},
            "textColor": t["muted2"],
        },
        "grid": {
            "vertLines": {"color": t["border"]},
            "horzLines": {"color": t["border"]},
        },
        "localization": {"locale": "en-US", "dateFormat": "yyyy-MM-dd"},
        "timeScale": {"timeVisible": True, "secondsVisible": False},
        "rightPriceScale": {"borderColor": t["border"]},
    }


def chart_pane(height: int, series: list) -> dict:
    """One multi-pane entry: top-level height + chart options + series."""
    return {"chart": chart_layout(), "series": series, "height": height}


def candlestick_series_options() -> dict:
    t = TOKENS
    return {
        "upColor": t["up"],
        "downColor": t["down"],
        "borderUpColor": t["up"],
        "borderDownColor": t["down"],
        "wickUpColor": t["up"],
        "wickDownColor": t["down"],
    }


def volume_color() -> str:
    return "rgba(110,118,129,0.4)"
