"""§8.3 / §3.1 live guards: stale latch, volume halt, calendar coverage, DD warn."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from orb_pullback.calendar_events import CalendarEvent, EventCalendar
from orb_pullback.live.guards import (
    apply_live_entry_guards,
    calendar_is_current,
    entries_cutover_ts,
    mark_drawdown_warn,
    should_latch_outage,
)
from orb_pullback.live.state import LiveState
from orb_pullback.signals.engine import DayContext
from orb_pullback.signals.types import Trade


def _ctx(**kwargs) -> DayContext:
    base = dict(
        session_date=date(2026, 12, 30),
        atr=40.0,
        avg_or_volume=1000.0,
        avg_slot_volume={},
        tick_size=0.25,
        trade_allowed=True,
    )
    base.update(kwargs)
    return DayContext(**base)  # type: ignore[arg-type]


def test_stale_latch_sticks_after_bars_resume_without_blocking_simulation() -> None:
    state = LiveState(session_date="2026-12-30", gap_block_entries=False, outage_latch=False)
    assert should_latch_outage(stale=True, missing_closed=False) is True
    state.outage_latch = True
    state.gap_block_entries = True
    # Bars resume: missing cleared, but latch stays — new entries still cut off.
    ctx, reason = apply_live_entry_guards(
        _ctx(),
        state,
        volumes_unreliable=False,
        stale_now=False,
        missing_closed=False,
    )
    assert state.outage_latch is True
    # The day must still be simulated so open positions survive.
    assert ctx.trade_allowed is True
    assert reason == "outage_latch"
    assert entries_cutover_ts(state) is not None


def test_volumes_unreliable_blocks_entries() -> None:
    state = LiveState(session_date="2026-12-30")
    ctx, reason = apply_live_entry_guards(
        _ctx(),
        state,
        volumes_unreliable=True,
        stale_now=False,
        missing_closed=False,
    )
    assert ctx.trade_allowed is False
    assert reason == "volumes_unreliable"


def test_calendar_requires_all_news_types_on_or_after_session() -> None:
    cal = EventCalendar(
        events=[
            CalendarEvent(date(2026, 12, 4), "NFP", "old", "bls"),
            CalendarEvent(date(2026, 12, 10), "CPI", "old", "bls"),
            CalendarEvent(date(2026, 12, 9), "FOMC", "old", "fed"),
        ]
    )
    # All three types cover 2026-12-04; NFP ends that day so 12-09 is not covered.
    assert calendar_is_current(cal, date(2026, 12, 4)) is True
    assert calendar_is_current(cal, date(2026, 12, 9)) is False
    assert calendar_is_current(cal, date(2026, 12, 30)) is False
    # FOMC alone into 2027 is not enough — need CPI and NFP too
    cal2 = EventCalendar(
        events=list(cal.events)
        + [CalendarEvent(date(2027, 1, 27), "FOMC", "2027", "fed")]
    )
    assert calendar_is_current(cal2, date(2026, 12, 30)) is False
    cal3 = EventCalendar(
        events=list(cal2.events)
        + [
            CalendarEvent(date(2027, 1, 13), "CPI", "need user/bls", "bls"),
            CalendarEvent(date(2027, 1, 9), "NFP", "need user/bls", "bls"),
        ]
    )
    assert calendar_is_current(cal3, date(2026, 12, 30)) is True


def test_mark_drawdown_warn_10r() -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    et = ZoneInfo("America/New_York")

    def _t(i: int, r: float) -> Trade:
        d = date(2026, 1, 2) + timedelta(days=i)
        ts = datetime(d.year, d.month, d.day, 10, 0, tzinfo=et)
        return Trade(
            date=d,
            side="long",
            orh=1,
            orl=0,
            entry_time=ts,
            entry_price=1,
            stop=0,
            take=2,
            exit_time=ts,
            exit_price=1,
            exit_reason="stop",
            contracts=1,
            pnl_dollars=-2,
            r_multiple=r,
            event_source="5m",
        )

    trades = [_t(i, r) for i, r in enumerate([2.0, 2.0, 2.0, 2.0, 2.0, -3.0, -3.0, -3.0, -3.0])]
    # peak 10R then drawdown to -2R (DD=12) → mark from the bar that first crosses 10R DD
    mark_drawdown_warn(trades, warn_r=10.0)
    marked = [t for t in trades if "DD_WARN_10R" in (t.marked or "")]
    assert marked, "expected DD_WARN_10R once drawdown from peak reaches 10R"
    assert "DD_WARN_10R" in (trades[-1].marked or "")


ET = ZoneInfo("America/New_York")


def _guard(state: LiveState, ctx: DayContext, now: datetime, **kwargs) -> None:
    flags = dict(volumes_unreliable=False, stale_now=False, missing_closed=False)
    apply_live_entry_guards(ctx, state, now=now, **{**flags, **kwargs})


def test_cutover_is_first_unseen_bar_and_fixed_at_first_latch() -> None:
    state = LiveState(last_closed_5m="2026-12-30T10:00:00-05:00")
    _guard(state, _ctx(), datetime(2026, 12, 30, 10, 5, tzinfo=ET))
    assert entries_cutover_ts(state) is None and state.outage_latch_since is None

    first = datetime(2026, 12, 30, 10, 26, tzinfo=ET)
    _guard(state, _ctx(), first, stale_now=True)
    state.last_closed_5m = "2026-12-30T10:40:00-05:00"
    _guard(state, _ctx(), datetime(2026, 12, 30, 10, 55, tzinfo=ET), stale_now=True)

    assert state.outage_latch_since == first.isoformat()
    assert entries_cutover_ts(state) == datetime(2026, 12, 30, 10, 5, tzinfo=ET)


def test_cutover_at_open_and_at_gap() -> None:
    now = datetime(2026, 12, 30, 11, 0, tzinfo=ET)
    nothing_seen = LiveState()
    _guard(nothing_seen, _ctx(), now, stale_now=True)
    assert entries_cutover_ts(nothing_seen) == datetime(2026, 12, 30, 9, 30, tzinfo=ET)

    hole = datetime(2026, 12, 30, 10, 15, tzinfo=ET)
    gapped = LiveState(last_closed_5m="2026-12-30T10:45:00-05:00")
    _guard(gapped, _ctx(first_gap_ts=hole), now, missing_closed=True)
    assert entries_cutover_ts(gapped) == hole
