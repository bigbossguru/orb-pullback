"""EMA on ETH session closes (electronic session), not RTH-only."""

from __future__ import annotations

import numpy as np
import pandas as pd
import talib

from orb_pullback.data.session import ensure_et_index


def ema_series(eth_bars: pd.DataFrame, period: int) -> pd.Series:
    df = ensure_et_index(eth_bars)
    if df.empty:
        return pd.Series(dtype=float)
    values = talib.EMA(df["close"].to_numpy(dtype=float), timeperiod=period)
    return pd.Series(values, index=df.index, dtype=float)


def ema_at(eth_bars: pd.DataFrame, ts: pd.Timestamp, period: int) -> float | None:
    s = ema_series(eth_bars, period)
    if s.empty:
        return None
    # Use last ETH bar at or before ts
    s = s[s.index <= ts].dropna()
    if s.empty:
        return None
    v = float(s.iloc[-1])
    return None if np.isnan(v) else v
