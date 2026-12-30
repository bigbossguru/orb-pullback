"""Critical test 3: stop vs take same bar, slippage, commission, 15:55 exit, 1m order."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from orb_pullback.execution.simulator import simulate_setup
from orb_pullback.signals.types import Setup
from tests.conftest import make_session

ET = ZoneInfo("America/New_York")


def test_stop_beats_take_same_bar() -> None:
    d = date(2024, 7, 1)
    setup = Setup(
        date=d,
        side="long",
        impulse_time=datetime(2024, 7, 1, 10, 0, tzinfo=ET),
        signal_time=datetime(2024, 7, 1, 10, 10, tzinfo=ET),
        orh=100,
        orl=90,
        mid=95,
        width=10,
        entry_stop=102.0,
        stop=100.0,
        atr=40,
    )
    rows = [
        (9, 30, 95, 100, 90, 95, 1000),
        (10, 10, 101, 101.5, 100.5, 101.2, 1000),  # signal bar
        # entry bar: trades through entry and stop (and would hit take)
        (10, 15, 101.5, 110.0, 99.0, 105.0, 1000),
        (10, 20, 105, 106, 104, 105, 1000),
    ]
    t = 10 * 60 + 25
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 105, 106, 104, 105, 1000))
        t += 5
    bars = make_session(d, rows)
    out = simulate_setup(
        setup,
        bars,
        None,
        tick_size=0.25,
        point_value=2.0,
        commission_per_side=1.0,
        slip_ticks=1,
        contracts=1,
    )
    trade = out.trade
    assert trade is not None
    assert trade.exit_reason == "stop"
    # entry at 102 + 0.25 slip = 102.25; stop fill 100 - 0.25 = 99.75
    assert trade.entry_price == 102.25
    assert trade.exit_price == 99.75


def test_slippage_commission_and_time_exit() -> None:
    d = date(2024, 7, 2)
    setup = Setup(
        date=d,
        side="long",
        impulse_time=datetime(2024, 7, 2, 10, 0, tzinfo=ET),
        signal_time=datetime(2024, 7, 2, 10, 10, tzinfo=ET),
        orh=100,
        orl=90,
        mid=95,
        width=10,
        entry_stop=102.0,
        stop=99.0,
        atr=40,
    )
    rows = [
        (9, 30, 95, 100, 90, 95, 1000),
        (10, 10, 101, 101.5, 100.5, 101.2, 1000),
        (10, 15, 101.5, 103.0, 101.0, 102.5, 1000),  # fill
    ]
    t = 10 * 60 + 20
    while t <= 15 * 60 + 50:
        h, m = divmod(t, 60)
        # stay between stop and take
        rows.append((h, m, 102.5, 103.0, 101.5, 102.5, 1000))
        t += 5
    rows.append((15, 55, 102.0, 102.5, 101.5, 102.0, 1000))
    bars = make_session(d, rows)
    out = simulate_setup(
        setup,
        bars,
        None,
        tick_size=0.25,
        point_value=2.0,
        commission_per_side=1.0,
        slip_ticks=1,
        contracts=1,
    )
    trade = out.trade
    assert trade is not None
    assert trade.exit_reason == "time"
    assert trade.entry_price == 102.25  # 102 + 1 tick
    # time exit at 15:55 open 102.0 minus 1 tick slip = 101.75
    assert trade.exit_price == 101.75
    # gross = (101.75-102.25)*2 = -1; commission 2 → pnl -3
    assert abs(trade.pnl_dollars - (-3.0)) < 1e-9


def test_1m_stop_before_entry_cancels() -> None:
    """§7: resolve entry vs stop on 1m — stop printing before entry cancels."""
    d = date(2024, 7, 3)
    setup = Setup(
        date=d,
        side="long",
        impulse_time=datetime(2024, 7, 3, 10, 0, tzinfo=ET),
        signal_time=datetime(2024, 7, 3, 10, 10, tzinfo=ET),
        orh=100,
        orl=90,
        mid=95,
        width=10,
        entry_stop=102.0,
        stop=100.0,
        atr=40,
    )
    rows_5 = [
        (9, 30, 95, 100, 90, 95, 1000),
        (10, 10, 101, 101.5, 100.5, 101.2, 1000),
        # 5m bar shows both entry and stop — without 1m would fill then stop
        (10, 15, 101.0, 103.0, 99.0, 102.5, 1000),
    ]
    t = 10 * 60 + 20
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows_5.append((h, m, 102, 103, 101, 102, 1000))
        t += 5
    bars5 = make_session(d, rows_5)

    # Complete 1m bucket: stop first, entry only later — must cancel before fill.
    rows_1 = [
        (10, 15, 101.0, 101.2, 99.5, 100.0, 100),  # hits stop, not entry
        (10, 16, 100.0, 100.5, 99.8, 100.2, 100),
        (10, 17, 100.2, 103.0, 100.1, 102.5, 100),  # would fill entry — too late
        (10, 18, 102.5, 102.8, 102.0, 102.4, 100),
        (10, 19, 102.4, 102.6, 102.0, 102.3, 100),
    ]
    bars1 = make_session(d, rows_1)
    out = simulate_setup(
        setup,
        bars5,
        bars1,
        tick_size=0.25,
        point_value=2.0,
        commission_per_side=1.0,
    )
    assert out.cancelled
    assert out.cancel_reason == "stop_before_entry"
    assert out.trade is None


def test_1555_open_beats_later_stop_in_same_bar() -> None:
    """Flatten at 15:55 open — do not use that bar's range for stop/take."""
    d = date(2024, 7, 4)
    setup = Setup(
        date=d,
        side="long",
        impulse_time=datetime(2024, 7, 4, 10, 0, tzinfo=ET),
        signal_time=datetime(2024, 7, 4, 10, 10, tzinfo=ET),
        orh=100,
        orl=90,
        mid=95,
        width=10,
        entry_stop=102.0,
        stop=99.0,
        atr=40,
    )
    rows = [
        (9, 30, 95, 100, 90, 95, 1000),
        (10, 10, 101, 101.5, 100.5, 101.2, 1000),
        (10, 15, 101.5, 103.0, 101.0, 102.5, 1000),
    ]
    t = 10 * 60 + 20
    while t <= 15 * 60 + 50:
        h, m = divmod(t, 60)
        rows.append((h, m, 102.5, 103.0, 101.5, 102.5, 1000))
        t += 5
    # 15:55 open is fine, but low prints through stop — must still exit at open
    rows.append((15, 55, 102.0, 102.5, 98.0, 99.0, 1000))
    bars = make_session(d, rows)
    out = simulate_setup(
        setup,
        bars,
        None,
        tick_size=0.25,
        point_value=2.0,
        commission_per_side=1.0,
    )
    trade = out.trade
    assert trade is not None
    assert trade.exit_reason == "time"
    assert trade.exit_price == 101.75


def _window_setup(d: date) -> Setup:
    return Setup(
        date=d,
        side="long",
        impulse_time=datetime(d.year, d.month, d.day, 10, 0, tzinfo=ET),
        signal_time=datetime(d.year, d.month, d.day, 10, 10, tzinfo=ET),
        orh=100,
        orl=90,
        mid=95,
        width=10,
        entry_stop=102.0,
        stop=99.0,
        atr=40,
    )


_SIGNAL_ROWS = [
    (9, 30, 95, 100, 90, 95, 1000),
    (10, 10, 101, 101.5, 100.5, 101.2, 1000),
]
_UNFILLED_1015 = (10, 15, 101.2, 101.5, 100.5, 101.0, 1000)
_FILL_1015 = (10, 15, 101.5, 103.0, 101.0, 102.5, 1000)


def _sim(rows, **kwargs):
    d = date(2024, 7, 5)
    return simulate_setup(
        _window_setup(d),
        make_session(d, rows),
        None,
        tick_size=0.25,
        point_value=2.0,
        commission_per_side=1.0,
        **kwargs,
    )


def test_live_order_pending_until_its_window_has_arrived() -> None:
    for rows in (_SIGNAL_ROWS, _SIGNAL_ROWS + [_UNFILLED_1015]):
        out = _sim(rows, session_complete=False)
        assert out.pending and not out.cancelled and out.trade is None

    rows = _SIGNAL_ROWS + [_UNFILLED_1015, (10, 20, 101.0, 101.5, 100.5, 101.0, 1000)]
    out = _sim(rows, session_complete=False)
    assert out.cancel_reason == "order_expired_unfilled"


def test_missing_slot_in_order_window_cancels() -> None:
    """§3.2: the window is clock slots, so 10:25 can't stand in for a missing 10:20."""
    rows = _SIGNAL_ROWS + [_UNFILLED_1015, (10, 25, 101.5, 103.0, 101.0, 102.5, 1000)]
    for complete in (True, False):
        out = _sim(rows, session_complete=complete)
        assert out.cancel_reason == "gap_in_order_window"
        assert out.event_time == datetime(2024, 7, 5, 10, 20, tzinfo=ET)


def test_missing_flatten_bar_exits_at_last_close() -> None:
    rows = _SIGNAL_ROWS + [_FILL_1015, (15, 50, 102.5, 103.0, 101.5, 102.0, 1000)]
    out = _sim(rows)
    assert not out.position_open
    assert out.trade.exit_reason == "time"
    assert out.trade.exit_price == 101.75  # last close 102.0 minus 1 tick
    assert out.trade.marked == "NO_FLATTEN_BAR"


def test_live_position_stays_open_before_flatten_bar_arrives() -> None:
    rows = _SIGNAL_ROWS + [_FILL_1015, (15, 50, 102.5, 103.0, 101.5, 102.0, 1000)]
    out = _sim(rows, session_complete=False)
    assert out.position_open
    assert out.trade.exit_reason == "open"
    assert out.trade.marked == ""  # NO_FLATTEN_BAR only after forced early flatten
