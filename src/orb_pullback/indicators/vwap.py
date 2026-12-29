"""Session VWAP from 09:30 using typical price (H+L+C)/3 weighted by volume."""

from __future__ import annotations

import pandas as pd

from orb_pullback.data.session import ensure_et_index, filter_rth


def session_vwap(df_5m: pd.DataFrame, session_date=None) -> pd.Series:
    if session_date is not None:
        bars = filter_rth(df_5m, session_date)
    else:
        bars = ensure_et_index(df_5m)
    bars = bars.dropna(subset=["high", "low", "close", "volume"]).copy()
    if bars.empty:
        return pd.Series(dtype=float)
    typical = (bars["high"] + bars["low"] + bars["close"]) / 3.0
    pv = typical * bars["volume"].astype(float)
    cum_pv = pv.cumsum()
    cum_vol = bars["volume"].astype(float).cumsum().replace(0, pd.NA)
    vwap = cum_pv / cum_vol
    vwap.name = "vwap"
    return vwap
