"""Session VWAP from 09:30 using typical price (H+L+C)/3."""

from __future__ import annotations

import pandas as pd

from orb_pullback.data.session import ensure_et_index, parse_hhmm


def session_vwap(day_bars: pd.DataFrame, cfg: dict) -> pd.Series:
    df = ensure_et_index(day_bars)
    start = parse_hhmm(cfg["session"]["rth_start"])
    df = df[df.index.time >= start].copy()
    if df.empty:
        return pd.Series(dtype=float)
    typical = (df["high"] + df["low"] + df["close"]) / 3.0
    pv = typical * df["volume"]
    cum_pv = pv.cumsum()
    cum_v = df["volume"].cumsum().replace(0, pd.NA)
    return (cum_pv / cum_v).astype(float)
