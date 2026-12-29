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


def build_daily_from_5m(
    df_5m: pd.DataFrame,
    dates: list[date],
    *,
    roll_dates: set[date] | None = None,
) -> list[DailyBar]:
    """
    Build RTH daily bars.

    §3.3: if the previous ATR-eligible close belongs to another contract
    (a roll fell strictly after that session and on/before this day), mark
    `different_contract_from_prev` so True Range = high − low.

    Roll days themselves are normally omitted from `dates` (ATR-excluded);
    marking only `d in roll_dates` would never fire on the series that Wilder
    actually uses.
    """
    bars: list[DailyBar] = []
    rolls = roll_dates or set()
    prev_date: date | None = None
    for d in dates:
        rth = filter_rth(df_5m, d).dropna(subset=["high", "low", "close"])
        if rth.empty:
            continue
        high = float(rth["high"].max())
        low = float(rth["low"].min())
        close = float(rth["close"].iloc[-1])
        if prev_date is None:
            different = False
        else:
            # Any roll between previous eligible session and this one ⇒ new contract.
            different = any(prev_date < r <= d for r in rolls)
        bars.append(DailyBar(d, high, low, close, different))
        prev_date = d
    return bars


def true_range(bar: DailyBar, prev_close: float | None) -> float:
    if prev_close is None or bar.different_contract_from_prev:
        return bar.high - bar.low
    return max(bar.high - bar.low, abs(bar.high - prev_close), abs(bar.low - prev_close))


def wilder_atr(daily: list[DailyBar], period: int = 14) -> dict[date, float]:
    """ATR available for day D uses only days strictly before D."""
    if len(daily) <= period:
        return {}
    trs: list[float] = []
    prev_close: float | None = None
    for bar in daily:
        trs.append(true_range(bar, prev_close))
        prev_close = bar.close

    atr_by_date: dict[date, float] = {}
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
    *,
    roll_dates: set[date] | None = None,
) -> dict[date, float]:
    daily = build_daily_from_5m(df_5m, eligible_atr_dates, roll_dates=roll_dates)
    return wilder_atr(daily, period=period)


def atr_for_trading_day(
    df_5m: pd.DataFrame,
    eligible_atr_dates: list[date],
    trading_day: date,
    period: int = 14,
    *,
    roll_dates: set[date] | None = None,
) -> float | None:
    """
    ATR known at the open of `trading_day` (prior sessions only).

    Works even when `trading_day` has no rows in `df_5m` yet (pre-RTH / live),
    by Wilder-stepping through all prior eligible TRs.
    """
    prior = sorted({d for d in eligible_atr_dates if d < trading_day})
    daily = build_daily_from_5m(df_5m, prior, roll_dates=roll_dates)
    if len(daily) < period:
        return None
    trs: list[float] = []
    prev_close: float | None = None
    for bar in daily:
        trs.append(true_range(bar, prev_close))
        prev_close = bar.close
    atr = sum(trs[:period]) / period
    for i in range(period, len(trs)):
        atr = ((period - 1) * atr + trs[i]) / period
    return float(atr)
