"""Wilder ATR via TA-Lib on daily bars built from RTH 5m; prior days only."""

from __future__ import annotations

from collections.abc import Collection
from datetime import date

import numpy as np
import pandas as pd
import talib


def atr_wilder(daily: pd.DataFrame, asof: date, period: int = 14, roll_days: Collection[date] = ()) -> float | None:
    """ATR over days strictly before `asof`. On a contract switch day TR = high - low."""
    if daily is None or daily.empty:
        return None
    hist = daily[daily.index.date < asof]
    if len(hist) < period + 1:
        return None
    high, low, close = (hist[c].to_numpy(dtype=float, copy=True) for c in ("high", "low", "close"))
    for i, d in enumerate(hist.index.date):
        if i and d in roll_days:
            close[i - 1] = low[i]  # a close is only used for the next day's TR
    val = float(talib.ATR(high, low, close, timeperiod=period)[-1])
    return None if np.isnan(val) else val
