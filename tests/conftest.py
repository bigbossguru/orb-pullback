"""Shared synthetic session builders for critical tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

ET = ZoneInfo("America/New_York")


def make_session(
    d: date,
    rows: list[tuple[int, int, float, float, float, float, float]],
) -> pd.DataFrame:
    """rows: (hour, minute, o, h, l, c, v)"""
    idx = []
    data = []
    for h, m, o, hi, lo, c, v in rows:
        idx.append(datetime(d.year, d.month, d.day, h, m, tzinfo=ET))
        data.append({"open": o, "high": hi, "low": lo, "close": c, "volume": v})
    return pd.DataFrame(data, index=pd.DatetimeIndex(idx))


def full_flat_session(d: date, px: float = 20000.0, vol: float = 1000.0) -> pd.DataFrame:
    """78 flat RTH bars for ATR warmup scaffolding."""
    start = datetime(d.year, d.month, d.day, 9, 30, tzinfo=ET)
    idx = [start + timedelta(minutes=5 * i) for i in range(78)]
    data = [{"open": px, "high": px + 1, "low": px - 1, "close": px, "volume": vol} for _ in idx]
    return pd.DataFrame(data, index=pd.DatetimeIndex(idx))


@pytest.fixture
def tick() -> float:
    return 0.25
