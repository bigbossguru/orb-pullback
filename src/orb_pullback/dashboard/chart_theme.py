from __future__ import annotations

from orb_pullback.dashboard.theme import TOKENS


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
