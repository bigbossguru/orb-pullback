"""RTH session grid helpers (America/New_York)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

ET = ZoneInfo("America/New_York")


def session_open(d: date) -> datetime:
    return datetime.combine(d, time(9, 30), tzinfo=ET)


def build_rth_grid(d: date, bar_minutes: int = 5) -> pd.DatetimeIndex:
    """78 five-minute bars labeled by open: 09:30 .. 15:55."""
    start = session_open(d)
    end = datetime.combine(d, time(15, 55), tzinfo=ET)
    return pd.date_range(start=start, end=end, freq=f"{bar_minutes}min", tz=ET)


def ensure_et_index(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if not isinstance(out.index, pd.DatetimeIndex):
        raise TypeError("Expected DatetimeIndex")
    if out.index.tz is None:
        out.index = out.index.tz_localize(ET)
    else:
        out.index = out.index.tz_convert(ET)
    return out


def filter_rth(df: pd.DataFrame, d: date | None = None) -> pd.DataFrame:
    out = ensure_et_index(df)
    if d is not None:
        out = out[out.index.date == d]
    minutes = out.index.hour * 60 + out.index.minute
    mask = (minutes >= 9 * 60 + 30) & (minutes <= 15 * 60 + 55)
    return out.loc[mask]


def align_to_grid(df: pd.DataFrame, d: date, bar_minutes: int = 5) -> tuple[pd.DataFrame, list[pd.Timestamp]]:
    """Reindex to full RTH grid. Returns (aligned, missing timestamps)."""
    grid = build_rth_grid(d, bar_minutes=bar_minutes)
    out = ensure_et_index(df)
    # drop off-grid timestamps
    on_grid = out.index.isin(grid)
    out = out.loc[on_grid]
    aligned = out.reindex(grid)
    if "close" in aligned.columns:
        missing = [ts for ts in grid if pd.isna(aligned.loc[ts, "close"])]
    else:
        missing = [ts for ts in grid if aligned.loc[ts].isna().all()]
    return aligned, missing


def is_interval_aligned(ts: pd.Timestamp, minutes: int) -> bool:
    total = ts.hour * 60 + ts.minute
    return total % minutes == 0 and ts.second == 0
