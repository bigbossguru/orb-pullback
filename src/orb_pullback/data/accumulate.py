"""Persist every available Yahoo session locally (no duplicates, mark gaps)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta

import pandas as pd

from orb_pullback.calendar_events import EventCalendar
from orb_pullback.config import load_config
from orb_pullback.data.loader import fetch_instrument_bars
from orb_pullback.data.roll import detect_roll_for_session
from orb_pullback.data.session import ET, align_to_grid, ensure_et_index, filter_rth
from orb_pullback.data.store import list_saved_dates, load_session, save_session

log = logging.getLogger(__name__)


def _today_et() -> date:
    return datetime.now(tz=ET).date()


def _save_merged(
    instrument: str,
    interval: str,
    session_date: date,
    bars: pd.DataFrame,
    missing: list | None = None,
) -> None:
    """
    Save the union of saved and fetched bars; fetched values win on overlap.

    A partial Yahoo re-fetch must never shrink a session already on disk.
    """
    old = load_session(instrument, interval, session_date)
    if old is not None and not old.empty:
        bars = pd.concat(
            [old.drop(columns="missing_flag", errors="ignore"), ensure_et_index(bars).dropna(subset=["close"])]
        )
        bars = bars[~bars.index.duplicated(keep="last")].sort_index()
        missing = [ts for ts in missing or [] if ts not in bars.index]
    save_session(instrument, interval, session_date, bars, missing)


def persist_session_bars(instrument: str, session_date: date, *, overwrite: bool = False) -> bool:
    """Fetch one RTH session from Yahoo and write parquet. Returns True if saved."""
    if not overwrite:
        existing = load_session(instrument, "5m", session_date)
        if existing is not None and not existing.dropna(subset=["close"]).empty:
            return False

    df5 = fetch_instrument_bars(instrument, "5m", session_date, session_date)
    day5 = filter_rth(df5, session_date)
    if day5.dropna(subset=["close"]).empty:
        return False

    aligned, missing = align_to_grid(day5, session_date)
    present = aligned.dropna(subset=["close"])
    if present.empty:
        return False

    _save_merged(instrument, "5m", session_date, present, missing)

    df1 = fetch_instrument_bars(instrument, "1m", session_date, session_date)
    day1 = filter_rth(df1, session_date, bar_minutes=1)
    if not day1.empty:
        _save_merged(instrument, "1m", session_date, day1)

    log.info(
        "saved %s %s (5m bars=%s missing=%s 1m=%s)",
        instrument,
        session_date,
        len(present),
        len(missing),
        len(day1),
    )
    return True


def accumulate_available(
    instrument: str,
    *,
    lookback_calendar_days: int | None = None,
    overwrite_unlocked: bool = False,
    is_locked: Callable[[date], bool] | None = None,
) -> list[date]:
    """
    Pull the Yahoo-available window and save any session not yet on disk.

    Yahoo 5m ≈ 60d, 1m ≈ 30d — call this regularly so each new session is kept.
    When overwrite_unlocked=True, rewrite sessions that are not forward-locked
    (partial intraday saves get completed after the session).
    """
    cfg = load_config()
    today = _today_et()
    if lookback_calendar_days is None:
        lookback_calendar_days = 60
    start = max(date.fromisoformat(cfg["data"]["history_start"]), today - timedelta(days=lookback_calendar_days))

    df5 = fetch_instrument_bars(instrument, "5m", start, today)
    if df5.empty:
        return []

    saved_before = set(list_saved_dates(instrument, "5m"))
    cal = EventCalendar()
    written: list[date] = []

    for d in sorted({ts.date() for ts in df5.index}):
        day5 = filter_rth(df5, d)
        if day5.dropna(subset=["close"]).empty:
            continue
        locked = bool(is_locked(d)) if is_locked is not None else False
        if d in saved_before and not overwrite_unlocked:
            continue
        if d in saved_before and overwrite_unlocked and locked:
            continue

        aligned, missing = align_to_grid(day5, d)
        present = aligned.dropna(subset=["close"])
        if present.empty:
            continue
        if missing:
            cal.mark_missing_bars(d)
        if detect_roll_for_session(instrument, d, day5):
            cal.mark_roll_day(d)
        _save_merged(instrument, "5m", d, present, missing)
        written.append(d)

    # 1m for recent window only
    start_1m = max(start, today - timedelta(days=29))
    df1 = fetch_instrument_bars(instrument, "1m", start_1m, today)
    for d in written:
        if d < start_1m:
            continue
        day1 = filter_rth(df1, d, bar_minutes=1)
        if not day1.empty:
            _save_merged(instrument, "1m", d, day1)

    return written
