"""Critical test 3: stop vs take same bar, slippage, commission, 15:55 exit."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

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
    trade = simulate_setup(
        setup,
        bars,
        None,
        tick_size=0.25,
        point_value=2.0,
        commission_per_side=1.0,
        slip_ticks=1,
        contracts=1,
    )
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
    trade = simulate_setup(
        setup,
        bars,
        None,
        tick_size=0.25,
        point_value=2.0,
        commission_per_side=1.0,
        slip_ticks=1,
        contracts=1,
    )
    assert trade is not None
    assert trade.exit_reason == "time"
    assert trade.entry_price == 102.25  # 102 + 1 tick
    # time exit at 15:55 open 102.0 minus 1 tick slip = 101.75
    assert trade.exit_price == 101.75
    # gross = (101.75-102.25)*2 = -1; commission 2 → pnl -3
    assert abs(trade.pnl_dollars - (-3.0)) < 1e-9
