"""Build DayContext for live/recalc from saved history + calendar."""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from orb_pullback.calendar_events import EventCalendar
from orb_pullback.config import load_config
from orb_pullback.data.quality import check_session
from orb_pullback.data.roll import detect_roll_for_session, prior_close_different_contract
from orb_pullback.data.session import ET, align_to_grid, filter_rth
from orb_pullback.data.store import list_saved_dates, load_range, load_session
from orb_pullback.indicators.atr import atr_for_trading_day
from orb_pullback.indicators.avg_volume import average_volumes
from orb_pullback.signals.engine import DayContext


def eligible_trade_session_count(instrument: str, cal: EventCalendar | None = None) -> int:
    """Count calendar-eligible trade sessions (same definition as backtest warmup)."""
    cal = cal or EventCalendar()
    dates = list_saved_dates(instrument, "5m")
    n = 0
    for d in dates:
        excl, _ = cal.is_excluded(d, "trade")
        if excl:
            continue
        df = load_session(instrument, "5m", d)
        if df is None or filter_rth(df, d).dropna(subset=["close"]).empty:
            continue
        n += 1
    return n


def _first_gap_ts(
    missing_iso: list[str],
) -> datetime | None:
    if not missing_iso:
        return None
    ts = pd.Timestamp(missing_iso[0])
    if ts.tzinfo is None:
        ts = ts.tz_localize(ET)
    return ts.to_pydatetime()


def build_day_context(
    instrument: str,
    session_date: date,
    bars_5m: pd.DataFrame,
    bars_1m: pd.DataFrame | None = None,
    *,
    complete_session: bool = True,
) -> tuple[DayContext, EventCalendar, str]:
    """Return (ctx, calendar, block_reason). block_reason empty if tradable.

    When `complete_session` is False (live intraday), unfinished future grid
    slots are not treated as MISSING_BARS — only holes up to the last closed bar.
    """
    cfg = load_config()
    cal = EventCalendar()
    tick = float(cfg["instruments"][instrument]["tick_size"])

    if not cal.has_news_calendar() or not cal.news_covers_session(session_date):
        ctx = DayContext(
            session_date=session_date,
            atr=0.0,
            avg_or_volume=0.0,
            avg_slot_volume={},
            tick_size=tick,
            trade_allowed=False,
            exclude_reason="NO_CALENDAR",
        )
        return ctx, cal, "no_event_calendar"

    warm = int(cfg["warmup"]["eligible_sessions"])
    if eligible_trade_session_count(instrument, cal) < warm:
        ctx = DayContext(
            session_date=session_date,
            atr=0.0,
            avg_or_volume=0.0,
            avg_slot_volume={},
            tick_size=tick,
            trade_allowed=False,
            exclude_reason="WARMUP_INCOMPLETE",
        )
        return ctx, cal, f"eligible_sessions<{warm}"

    start = date.fromisoformat(cfg["data"]["history_start"])
    df5 = load_range(instrument, "5m", start, session_date)
    # Merge in-memory session bars so ATR/path sees today when disk is still empty.
    if bars_5m is not None and not bars_5m.empty:
        df5 = pd.concat([df5, bars_5m]).sort_index()
        df5 = df5[~df5.index.duplicated(keep="last")]

    dates = sorted({ts.date() for ts in df5.index}) if not df5.empty else []
    prev_close: float | None = None
    for d in dates:
        if d == session_date and not complete_session:
            continue  # don't mark unfinished today as missing for ATR eligibility of priors
        day = filter_rth(df5, d)
        present = day.dropna(subset=["close"])
        _, missing = align_to_grid(day, d)
        if missing:
            cal.mark_missing_bars(d)
        if detect_roll_for_session(instrument, d, day, try_fetch_front=True):
            cal.mark_roll_day(d)
        elif not present.empty and prior_close_different_contract(
            prev_close, float(present.iloc[0]["open"])
        ):
            # Overnight contract splice between sessions (§3.3) — exclude from ATR path.
            cal.mark_roll_day(d)
        if not present.empty:
            prev_close = float(present.iloc[-1]["close"])

    excl, reason = cal.is_excluded(session_date, "trade")

    q = check_session(
        bars_5m,
        session_date,
        bars_1m,
        complete_session=complete_session,
    )
    first_gap = _first_gap_ts(q.missing_5m)
    if first_gap is not None:
        cal.mark_missing_bars(session_date)

    if q.volumes_unreliable:
        ctx = DayContext(
            session_date=session_date,
            atr=0.0,
            avg_or_volume=0.0,
            avg_slot_volume={},
            tick_size=tick,
            trade_allowed=False,
            exclude_reason="volumes_unreliable",
            first_gap_ts=first_gap,
            gap_before_entry=False,
        )
        return ctx, cal, "volumes_unreliable"

    atr_eligible = [d for d in dates if d < session_date and not cal.is_excluded(d, "atr")[0]]
    atr = atr_for_trading_day(
        df5,
        atr_eligible,
        session_date,
        period=int(cfg["atr"]["period"]),
        roll_dates=set(cal._roll_days),
    )
    avg_eligible = [d for d in dates if d < session_date and not cal.is_excluded(d, "avg_volume")[0]]
    avg_or, avg_slots = average_volumes(
        df5, avg_eligible, lookback=int(cfg["avg_volume"]["lookback_sessions"])
    )

    if atr is None or atr <= 0:
        ctx = DayContext(
            session_date=session_date,
            atr=0.0,
            avg_or_volume=avg_or,
            avg_slot_volume=avg_slots,
            tick_size=tick,
            trade_allowed=False,
            exclude_reason="ATR_UNAVAILABLE",
            first_gap_ts=first_gap,
            gap_before_entry=False,
        )
        return ctx, cal, "atr_unavailable"

    ctx = DayContext(
        session_date=session_date,
        atr=float(atr),
        avg_or_volume=avg_or,
        avg_slot_volume=avg_slots,
        tick_size=tick,
        trade_allowed=not excl,
        exclude_reason=reason if excl else "",
        first_gap_ts=first_gap,
        gap_before_entry=False,
    )
    block = reason if excl else ""
    return ctx, cal, block
