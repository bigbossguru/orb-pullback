"""Opening range from RTH 5m bars."""

from __future__ import annotations


import pandas as pd

from orb_pullback.data.session import ensure_et_index, parse_hhmm


def opening_range(day_bars: pd.DataFrame, cfg: dict) -> dict[str, float] | None:
    """OR over [or_start, or_end). Returns ORH, ORL, W, Mid, volume."""
    if day_bars is None or day_bars.empty:
        return None
    df = ensure_et_index(day_bars)
    start = parse_hhmm(cfg["session"]["or_start"])
    end = parse_hhmm(cfg["session"]["or_end"])
    or_bars = df[(df.index.time >= start) & (df.index.time < end)]
    if or_bars.empty:
        return None
    orh = float(or_bars["high"].max())
    orl = float(or_bars["low"].min())
    w = orh - orl
    if w <= 0:
        return None
    return {
        "ORH": orh,
        "ORL": orl,
        "W": w,
        "Mid": (orh + orl) / 2.0,
        "volume": float(or_bars["volume"].sum()),
    }
