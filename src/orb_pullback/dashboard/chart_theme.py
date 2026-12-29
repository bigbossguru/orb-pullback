from __future__ import annotations

from orb_pullback.dashboard.theme import TOKENS


def chart_layout(height: int) -> dict:
    t = TOKENS
    return {
        "height": height,
        "layout": {
            "background": {"color": t["bg"]},
            "textColor": t["muted2"],
        },
        "grid": {
            "vertLines": {"color": t["border"]},
            "horzLines": {"color": t["border"]},
        },
    }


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
