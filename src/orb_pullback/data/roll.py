"""Futures roll blackout and Yahoo roll-day TR handling."""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

import pandas as pd

from orb_pullback.config import resolve_path


def third_friday(year: int, month: int) -> date:
    d = date(year, month, 1)
    # first Friday
    while d.weekday() != 4:
        d += timedelta(days=1)
    return d + timedelta(weeks=2)


def quarterly_expiries(year: int) -> list[date]:
    return [third_friday(year, m) for m in (3, 6, 9, 12)]


def roll_blackout_range(expiry: date) -> tuple[date, date]:
    """Monday of week preceding expiry week through expiry day inclusive."""
    # Expiry week starts on Monday of the week containing expiry
    expiry_week_monday = expiry - timedelta(days=expiry.weekday())
    start = expiry_week_monday - timedelta(days=7)
    return start, expiry


@lru_cache(maxsize=64)
def blackout_dates_for_year(year: int) -> frozenset[date]:
    out: set[date] = set()
    for exp in quarterly_expiries(year):
        start, end = roll_blackout_range(exp)
        d = start
        while d <= end:
            out.add(d)
            d += timedelta(days=1)
    return frozenset(out)


def is_roll_blackout(d: date, symbol: str | None = None) -> bool:
    """Roll filter applies to futures only; caller should skip equities."""
    return d in blackout_dates_for_year(d.year)


def yahoo_switch_days(cfg: dict, symbol: str) -> set[date]:
    """Confirmed days on which Yahoo moved to the next contract (scripts/find_roll_day.py)."""
    df = pd.read_csv(resolve_path(cfg, "data", "roll_days_csv"), comment="#")
    return {date.fromisoformat(d) for d in df.loc[df["symbol"] == symbol, "date"]}
