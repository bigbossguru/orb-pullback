"""§8.3 / §3.1 live guards: stale latch, volume halt, calendar coverage, DD warn."""

from __future__ import annotations

from datetime import date, timedelta

from orb_pullback.calendar_events import CalendarEvent, EventCalendar
from orb_pullback.live.guards import (
    apply_live_entry_guards,
    calendar_is_current,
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


def test_stale_latches_and_blocks_even_after_bars_resume() -> None:
    state = LiveState(session_date="2026-12-30", gap_block_entries=False, outage_latch=False)
    assert should_latch_outage(stale=True, missing_closed=False) is True
    state.outage_latch = True
    state.gap_block_entries = True
    # Bars resume: missing cleared, but latch stays — entries still blocked.
    ctx, reason = apply_live_entry_guards(
        _ctx(),
        state,
        volumes_unreliable=False,
        stale_now=False,
        missing_closed=False,
    )
    assert state.outage_latch is True
    assert ctx.trade_allowed is False
    assert "outage" in reason or "stale" in reason or "gap" in reason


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


def test_calendar_requires_news_on_or_after_session() -> None:
    cal = EventCalendar(
        events=[
            CalendarEvent(date(2026, 12, 4), "NFP", "old", "bls"),
            CalendarEvent(date(2026, 12, 10), "CPI", "old", "bls"),
        ]
    )
    assert calendar_is_current(cal, date(2026, 12, 10)) is True
    assert calendar_is_current(cal, date(2026, 12, 30)) is False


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
