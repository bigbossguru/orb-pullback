"""Build DayContext for live/recalc from saved history + calendar."""

from __future__ import annotations

from datetime import date

import pandas as pd

from orb_pullback.calendar_events import EventCalendar
from orb_pullback.config import load_config
from orb_pullback.data.quality import check_session
from orb_pullback.data.roll import detect_roll_for_session
from orb_pullback.data.session import align_to_grid, filter_rth
from orb_pullback.data.store import list_saved_dates, load_range
from orb_pullback.indicators.atr import atr_series_for_sessions
from orb_pullback.indicators.avg_volume import average_volumes
from orb_pullback.signals.engine import DayContext


def eligible_trade_session_count(instrument: str, cal: EventCalendar | None = None) -> int:
    cal = cal or EventCalendar()
    dates = list_saved_dates(instrument, "5m")
    n = 0
    for d in dates:
        excl, _ = cal.is_excluded(d, "trade")
        if not excl:
            # also require enough bars
            from orb_pullback.data.store import load_session

            df = load_session(instrument, "5m", d)
            if df is None:
                continue
            _, missing = align_to_grid(filter_rth(df, d), d)
            if missing:
                continue
            n += 1
    return n


def build_day_context(
    instrument: str,
    session_date: date,
    bars_5m: pd.DataFrame,
    bars_1m: pd.DataFrame | None = None,
) -> tuple[DayContext, EventCalendar, str]:
    """Return (ctx, calendar, block_reason). block_reason empty if tradable."""
    cfg = load_config()
    cal = EventCalendar()
    if not cal.has_news_calendar():
        ctx = DayContext(
            session_date=session_date,
            atr=0.0,
            avg_or_volume=0.0,
            avg_slot_volume={},
            tick_size=float(cfg["instruments"][instrument]["tick_size"]),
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
            tick_size=float(cfg["instruments"][instrument]["tick_size"]),
            trade_allowed=False,
            exclude_reason="WARMUP_INCOMPLETE",
        )
        return ctx, cal, f"eligible_sessions<{warm}"

    # Mark rolls/missing on history
    start = date.fromisoformat(cfg["data"]["history_start"])
    df5 = load_range(instrument, "5m", start, session_date)
    dates = sorted({ts.date() for ts in df5.index}) if not df5.empty else []
    for d in dates:
        day = filter_rth(df5, d)
        _, missing = align_to_grid(day, d)
        if missing:
            cal.mark_missing_bars(d)
        if detect_roll_for_session(instrument, d, day):
            cal.mark_roll_day(d)

    excl, reason = cal.is_excluded(session_date, "trade")
    q = check_session(bars_5m, session_date, bars_1m)
    if q.missing_5m:
        cal.mark_missing_bars(session_date)
        excl, reason = True, "MISSING_BARS"

    atr_eligible = [d for d in dates if d < session_date and not cal.is_excluded(d, "atr")[0]]
    # Include prior sessions only; ATR for *today* uses the latest value after prior day.
    atr_map = atr_series_for_sessions(df5, atr_eligible, period=int(cfg["atr"]["period"]))
    atr = atr_map.get(session_date)
    if atr is None and atr_map:
        prior_keys = [d for d in atr_map if d <= session_date]
        # If today not in map (intraday, not yet saved), take latest prior ATR.
        prior_keys = [d for d in atr_map if d < session_date] or list(atr_map)
        if prior_keys:
            atr = atr_map[max(prior_keys)]
    avg_eligible = [d for d in dates if d < session_date and not cal.is_excluded(d, "avg_volume")[0]]
    avg_or, avg_slots = average_volumes(
        df5, avg_eligible, lookback=int(cfg["avg_volume"]["lookback_sessions"])
    )

    tick = float(cfg["instruments"][instrument]["tick_size"])
    if atr is None or atr <= 0:
        ctx = DayContext(
            session_date=session_date,
            atr=0.0,
            avg_or_volume=avg_or,
            avg_slot_volume=avg_slots,
            tick_size=tick,
            trade_allowed=False,
            exclude_reason="ATR_UNAVAILABLE",
            gap_before_entry=bool(q.missing_5m),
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
        gap_before_entry=bool(q.missing_5m),
    )
    block = reason if excl else ""
    return ctx, cal, block
