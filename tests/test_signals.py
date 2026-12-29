"""Critical test 2: long/short setups and no-trade without true pullback."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from orb_pullback.day_runner import run_day
from orb_pullback.signals.engine import DayContext, evaluate_day
from tests.conftest import make_session

ET = ZoneInfo("America/New_York")


def _avg_slots(session) -> dict:
    return {ts.time(): 1000.0 for ts in session.index}


def test_long_setup_entry_and_stop() -> None:
    d = date(2024, 6, 4)
    rows = [
        (9, 30, 95, 100, 94, 99, 3000),
        (9, 35, 99, 100, 92, 93, 3000),
        (9, 40, 93, 96, 90, 91, 3000),
        (9, 45, 91, 98, 91, 97, 2000),
        (9, 50, 97, 99, 96, 98, 2000),
        (9, 55, 98, 100, 97, 99.5, 2000),
        # impulse
        (10, 0, 99.5, 104, 99.0, 103.5, 5000),
        # true pullback + touch
        (10, 5, 103.0, 103.2, 100.5, 101.0, 2000),
        # signal
        (10, 10, 101.0, 103.0, 100.8, 102.5, 1500),
        (10, 15, 102.5, 103, 102, 102.5, 1000),
        (10, 20, 102.5, 103, 102, 102.5, 1000),
    ]
    # pad to keep VWAP defined
    t = 10 * 60 + 25
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 102, 102.5, 101.5, 102, 1000))
        t += 5
    bars = make_session(d, rows)
    ctx = DayContext(
        session_date=d,
        atr=40.0,
        avg_or_volume=1000.0,
        avg_slot_volume=_avg_slots(bars),
        tick_size=0.25,
        trade_allowed=True,
    )
    res = evaluate_day(bars, ctx)
    assert res.day_filter_passed
    assert res.setups, f"rejects={res.rejects}"
    s = res.setups[0]
    assert s.side == "long"
    assert s.entry_stop == 103.0 + 0.25
    # pullback lows min = 100.5 → stop 100.25
    assert s.stop == 100.5 - 0.25


def test_short_mirror_prices_only() -> None:
    d = date(2024, 6, 5)
    # OR 90-100 same
    rows = [
        (9, 30, 95, 100, 94, 95, 3000),
        (9, 35, 95, 98, 91, 92, 3000),
        (9, 40, 92, 93, 90, 91, 3000),
        (9, 45, 91, 92, 90.5, 91, 2000),
        (9, 50, 91, 91.5, 90.2, 90.5, 2000),
        (9, 55, 90.5, 91, 90.1, 90.2, 2000),
        # short impulse: close < ORL=90, prev >= 90
        (10, 0, 90.2, 90.3, 86.0, 86.5, 5000),
        # true pullback up + touch ORL-0.25W (=87.5)
        (10, 5, 86.5, 89.5, 86.4, 88.5, 2000),
        # signal bearish close < ORL
        (10, 10, 88.5, 88.8, 87.0, 87.2, 1500),
        (10, 15, 87.2, 87.5, 87.0, 87.1, 1000),
        (10, 20, 87.1, 87.5, 87.0, 87.1, 1000),
    ]
    t = 10 * 60 + 25
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 87, 87.5, 86.5, 87, 1000))
        t += 5
    bars = make_session(d, rows)
    ctx = DayContext(
        session_date=d,
        atr=40.0,
        avg_or_volume=1000.0,
        avg_slot_volume=_avg_slots(bars),
        tick_size=0.25,
        trade_allowed=True,
    )
    res = evaluate_day(bars, ctx)
    assert res.setups, f"rejects={res.rejects}"
    s = res.setups[0]
    assert s.side == "short"
    assert s.entry_stop == 87.0 - 0.25
    assert s.stop == 89.5 + 0.25


def test_no_trade_without_true_pullback() -> None:
    d = date(2024, 6, 6)
    rows = [
        (9, 30, 95, 100, 94, 99, 3000),
        (9, 35, 99, 100, 92, 93, 3000),
        (9, 40, 93, 96, 90, 91, 3000),
        (9, 45, 91, 98, 91, 97, 2000),
        (9, 50, 97, 99, 96, 98, 2000),
        (9, 55, 98, 100, 97, 99.5, 2000),
        (10, 0, 99.5, 104, 99.0, 103.5, 5000),
        # higher closes only — touch zone but NO down-close pullback
        (10, 5, 103.5, 104, 100.5, 103.6, 2000),
        (10, 10, 103.6, 105, 103.0, 104.5, 1500),
        (10, 15, 104.5, 105, 104, 104.5, 1000),
    ]
    t = 10 * 60 + 20
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 104, 104.5, 103.5, 104, 1000))
        t += 5
    bars = make_session(d, rows)
    ctx = DayContext(
        session_date=d,
        atr=40.0,
        avg_or_volume=1000.0,
        avg_slot_volume=_avg_slots(bars),
        tick_size=0.25,
        trade_allowed=True,
    )
    res = evaluate_day(bars, ctx)
    assert res.impulses
    assert res.setups == []


def test_signal_bar_alone_is_not_true_pullback() -> None:
    """§5.3: down-close must be before the signal bar — signal itself does not count."""
    d = date(2024, 6, 7)
    rows = [
        (9, 30, 95, 100, 94, 99, 3000),
        (9, 35, 99, 100, 92, 93, 3000),
        (9, 40, 93, 96, 90, 91, 3000),
        (9, 45, 91, 98, 91, 97, 2000),
        (9, 50, 97, 99, 96, 98, 2000),
        (9, 55, 98, 100, 97, 99.5, 2000),
        (10, 0, 99.5, 104, 99.0, 103.5, 5000),
        (10, 5, 103.5, 104.0, 100.5, 103.8, 2000),  # touch, close up vs impulse
        # First down-close AND bullish close > ORH on SAME bar — must NOT qualify
        (10, 10, 101.0, 103.0, 100.8, 102.5, 1500),
    ]
    t = 10 * 60 + 15
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 102, 102.5, 101.5, 102, 1000))
        t += 5
    bars = make_session(d, rows)
    ctx = DayContext(
        session_date=d,
        atr=40.0,
        avg_or_volume=1000.0,
        avg_slot_volume=_avg_slots(bars),
        tick_size=0.25,
        trade_allowed=True,
    )
    res = evaluate_day(bars, ctx)
    assert res.impulses
    assert res.setups == []


def test_one_position_blocks_second_setup() -> None:
    """§5.5: while a position is open, a later valid impulse must not produce a second trade."""
    d = date(2024, 6, 10)
    # Deep pullback → wide stop so price can revisit ≤ORH for a fresh break without stopping out.
    rows = [
        (9, 30, 95, 100, 94, 99, 3000),
        (9, 35, 99, 100, 92, 93, 3000),
        (9, 40, 93, 96, 90, 91, 3000),
        (9, 45, 91, 98, 91, 97, 2000),
        (9, 50, 97, 99, 96, 98, 2000),
        (9, 55, 98, 100, 97, 99.5, 2000),
        (10, 0, 99.5, 104, 99.0, 103.5, 5000),
        (10, 5, 103.0, 103.2, 96.5, 101.0, 2000),  # PB low 96.5 → stop 96.25 (≤0.75W)
        (10, 10, 101.0, 103.0, 100.8, 102.5, 1500),
        (10, 15, 102.6, 104.0, 102.0, 103.5, 1000),  # fill
    ]
    t = 10 * 60 + 20
    while t < 10 * 60 + 50:
        h, m = divmod(t, 60)
        rows.append((h, m, 103.0, 103.5, 102.5, 103.0, 1000))
        t += 5
    # Back to ≤ORH without hitting stop, then a second fresh break (valid if flat).
    rows += [
        (10, 50, 103.0, 103.2, 99.0, 99.5, 2000),
        (10, 55, 99.5, 100.0, 99.0, 99.2, 2000),
        (11, 0, 99.2, 108.0, 99.0, 107.5, 5000),
        (11, 5, 107.0, 107.2, 101.0, 105.0, 2000),  # touch ORH+0.25W + true PB
        (11, 10, 105.0, 107.0, 104.8, 106.5, 1500),
    ]
    t = 11 * 60 + 15
    while t <= 15 * 60 + 50:
        h, m = divmod(t, 60)
        rows.append((h, m, 103.0, 103.5, 102.5, 103.0, 1000))
        t += 5
    rows.append((15, 55, 103.0, 103.5, 102.5, 103.0, 1000))
    bars = make_session(d, rows)
    ctx = DayContext(
        session_date=d,
        atr=40.0,
        avg_or_volume=1000.0,
        avg_slot_volume=_avg_slots(bars),
        tick_size=0.25,
        trade_allowed=True,
    )
    geo = evaluate_day(bars, ctx)
    assert len(geo.setups) >= 2, f"geometry should allow 2 setups, got {geo.setups!r} rejects={geo.rejects}"
    day = run_day(
        instrument="MNQ",
        session_date=d,
        bars_5m=bars,
        bars_1m=None,
        ctx=ctx,
        sample="history",
    )
    assert len(day.trades) == 1
    assert day.trades[0].exit_reason == "time"


def test_gap_after_exit_keeps_trade() -> None:
    """§3.2: a hole after the exit must not drop the trade."""
    d = date(2024, 6, 11)
    rows = [
        (9, 30, 95, 100, 94, 99, 3000),
        (9, 35, 99, 100, 92, 93, 3000),
        (9, 40, 93, 96, 90, 91, 3000),
        (9, 45, 91, 98, 91, 97, 2000),
        (9, 50, 97, 99, 96, 98, 2000),
        (9, 55, 98, 100, 97, 99.5, 2000),
        (10, 0, 99.5, 104, 99.0, 103.5, 5000),
        (10, 5, 103.0, 103.2, 100.5, 101.0, 2000),
        (10, 10, 101.0, 103.0, 100.8, 102.5, 1500),
        (10, 15, 102.6, 104.0, 102.0, 103.5, 1000),  # fill @103.25 + slip → 103.5; stop 100.25; take 110.0
        (10, 20, 103.5, 111.0, 103.0, 110.5, 1000),  # pierce take+tick
    ]
    t = 10 * 60 + 25
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 109, 109.5, 108.5, 109, 1000))
        t += 5
    bars = make_session(d, rows)
    # Remove a late afternoon bar (after exit) — trade must remain.
    bars = bars.drop(labels=[pd.Timestamp(datetime(2024, 6, 11, 14, 0, tzinfo=ET))])
    ctx = DayContext(
        session_date=d,
        atr=40.0,
        avg_or_volume=1000.0,
        avg_slot_volume=_avg_slots(bars),
        tick_size=0.25,
        trade_allowed=True,
        first_gap_ts=datetime(2024, 6, 11, 14, 0, tzinfo=ET),
    )
    day = run_day(
        instrument="MNQ",
        session_date=d,
        bars_5m=bars,
        bars_1m=None,
        ctx=ctx,
        sample="history",
    )
    assert len(day.trades) == 1
    assert "GAP_WHILE_OPEN" not in (day.trades[0].marked or "")
