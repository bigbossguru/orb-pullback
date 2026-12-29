"""Wilder ATR(14) from RTH daily bars built from 5-minute data."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from orb_pullback.data.session import filter_rth


@dataclass
class DailyBar:
    date: date
    high: float
    low: float
    close: float
    different_contract_from_prev: bool = False


def build_daily_from_5m(df_5m: pd.DataFrame, dates: list[date]) -> list[DailyBar]:
    bars: list[DailyBar] = []
    prev_close: float | None = None
    for d in dates:
        rth = filter_rth(df_5m, d).dropna(subset=["high", "low", "close"])
        if rth.empty:
            continue
        high = float(rth["high"].max())
        low = float(rth["low"].min())
        close = float(rth["close"].iloc[-1])
        open_ = float(rth["open"].iloc[0])
        different = False
        if prev_close is not None and abs(open_ - prev_close) > 20.0:
            different = True
        bars.append(DailyBar(d, high, low, close, different))
        prev_close = close
    return bars


def true_range(bar: DailyBar, prev_close: float | None) -> float:
    if prev_close is None or bar.different_contract_from_prev:
        return bar.high - bar.low
    return max(bar.high - bar.low, abs(bar.high - prev_close), abs(bar.low - prev_close))


def wilder_atr(daily: list[DailyBar], period: int = 14) -> dict[date, float]:
    """ATR available for day D uses only days strictly before D."""
    if len(daily) < period:
        return {}
    trs: list[float] = []
    prev_close: float | None = None
    for bar in daily:
        trs.append(true_range(bar, prev_close))
        prev_close = bar.close

    # First ATR = mean of first `period` TRs (days[0..period-1]); usable on days[period].
    atr_by_date: dict[date, float] = {}
    if len(daily) <= period:
        return atr_by_date
    atr = sum(trs[:period]) / period
    atr_by_date[daily[period].date] = atr
    for i in range(period, len(daily) - 1):
        atr = ((period - 1) * atr + trs[i]) / period
        atr_by_date[daily[i + 1].date] = atr
    return atr_by_date


def atr_series_for_sessions(
    df_5m: pd.DataFrame,
    eligible_atr_dates: list[date],
    period: int = 14,
) -> dict[date, float]:
    daily = build_daily_from_5m(df_5m, eligible_atr_dates)
    return wilder_atr(daily, period=period)
