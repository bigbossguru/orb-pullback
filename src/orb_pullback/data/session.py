"""Session helpers (America/New_York). Candle timestamp = bar open."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

ET = ZoneInfo("America/New_York")


def parse_hhmm(s: str) -> time:
    h, m = str(s).split(":")
    return time(int(h), int(m))


def ensure_et_index(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if not isinstance(out.index, pd.DatetimeIndex):
        raise TypeError("bars require DatetimeIndex (bar open)")
    if out.index.tz is None:
        out.index = out.index.tz_localize(ET)
    else:
        out.index = out.index.tz_convert(ET)
    return out.sort_index()


def filter_rth(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    df = ensure_et_index(df)
    start = parse_hhmm(cfg["session"]["rth_start"])
    end = parse_hhmm(cfg["session"]["rth_end"])
    t = df.index.time
    return df[(t >= start) & (t < end)]


def filter_eth(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Electronic session: from eth_start prior day through eth_end (includes overnight)."""
    df = ensure_et_index(df)
    # CME equity index: 18:00–17:00 next day with a maintenance break; we keep all non-RTH-gap bars
    # as ETH = everything outside a simple maintenance window 17:00–18:00.
    t = df.index.time
    maint_start = parse_hhmm(cfg["session"]["eth_end"])  # 17:00
    maint_end = parse_hhmm(cfg["session"]["eth_start"])  # 18:00
    mask = ~((t >= maint_start) & (t < maint_end))
    return df[mask]


def session_date(ts: pd.Timestamp | datetime) -> date:
    """RTH session date for a timestamp (ETH after 18:00 belongs to next calendar trade date)."""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=ET)
    else:
        ts = ts.astimezone(ET)
    if ts.time() >= time(18, 0):
        return (ts + timedelta(days=1)).date()
    return ts.date()


def rth_expected_bars(cfg: dict) -> int:
    start = parse_hhmm(cfg["session"]["rth_start"])
    end = parse_hhmm(cfg["session"]["rth_end"])
    minutes = (datetime.combine(date.today(), end) - datetime.combine(date.today(), start)).seconds // 60
    return minutes // int(cfg["session"]["bar_minutes"])


def on_grid(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """Drop Yahoo's last-quote rows (e.g. 14:46 between 5m bars): they are not candles."""
    ts = df.index
    return df[(ts.minute % minutes == 0) & (ts.second == 0)] if len(df) else df


def session_problem(day_bars: pd.DataFrame, cfg: dict, *, running: bool = False) -> str:
    """Why a session cannot be used, or "". Every 5m bar from the open must be there.

    `running`: the session is still going, so bars are only due up to the last one received.
    """
    step = pd.Timedelta(minutes=int(cfg["session"]["bar_minutes"]))
    first = pd.Timestamp(datetime.combine(day_bars.index[0].date(), parse_hhmm(cfg["session"]["rth_start"])), tz=ET)
    due = (day_bars.index[-1] - first) // step + 1 if running else rth_expected_bars(cfg)
    if len(day_bars) != due or day_bars.index[0] != first:
        return "ineligible_session"
    if (day_bars["volume"] <= 0).mean() > 0.05:
        return "unreliable_volume"
    inner = day_bars["volume"].iloc[3:-1]  # auctions at the open and close are legitimately large
    if len(inner) > 20 and inner.max() > 50 * inner.median():
        return "unreliable_volume"
    return ""


def iter_session_dates(index: pd.DatetimeIndex) -> list[date]:
    index = index.tz_convert(ET) if index.tz else index.tz_localize(ET)
    return sorted({session_date(ts) for ts in index})
