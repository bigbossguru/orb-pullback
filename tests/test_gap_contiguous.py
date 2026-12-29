"""§3.2 / lookahead: a hole must not make a non-adjacent bar look like 'previous' close."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from orb_pullback.day_runner import run_day
from orb_pullback.signals.engine import DayContext, evaluate_day, prepare_day
from tests.conftest import make_session

ET = ZoneInfo("America/New_York")


def test_impulse_requires_contiguous_previous_bar() -> None:
    """Missing 09:55 must not let 10:00 treat 09:50 as the previous close for a fresh break."""
    d = date(2024, 6, 12)
    rows = [
        (9, 30, 95, 100, 94, 99, 3000),
        (9, 35, 99, 100, 92, 93, 3000),
        (9, 40, 93, 96, 90, 91, 3000),
        (9, 45, 91, 98, 91, 97, 2000),
        (9, 50, 97, 99, 96, 98, 2000),  # close 98 ≤ ORH=100
        # 09:55 MISSING — without contiguous check, 10:00 would use 09:50 as prev
        (10, 0, 99.5, 104, 99.0, 103.5, 5000),  # would look like fresh break vs 98
        (10, 5, 103.0, 103.2, 100.5, 101.0, 2000),
        (10, 10, 101.0, 103.0, 100.8, 102.5, 1500),
    ]
    t = 10 * 60 + 15
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 102, 102.5, 101.5, 102, 1000))
        t += 5
    bars = make_session(d, rows)
    # Ensure 09:55 is absent
    assert not any(ts.time().hour == 9 and ts.time().minute == 55 for ts in bars.index)

    ctx = DayContext(
        session_date=d,
        atr=40.0,
        avg_or_volume=1000.0,
        avg_slot_volume={ts.time(): 1000.0 for ts in bars.index},
        tick_size=0.25,
        trade_allowed=True,
        first_gap_ts=datetime(2024, 6, 12, 9, 55, tzinfo=ET),
    )
    res = evaluate_day(bars, ctx)
    # Geometry search may still list rejects; must not produce a valid setup that
    # relied on a non-adjacent previous close.
    assert res.setups == [] or all(
        s.impulse_time.time() != datetime(2024, 6, 12, 10, 0, tzinfo=ET).time() for s in res.setups
    )
    # Stronger: no impulse at the post-gap bar
    impulse_times = [i["time"] for i in res.impulses]
    assert not any(getattr(t, "hour", None) == 10 and getattr(t, "minute", None) == 0 for t in impulse_times)


def test_prepare_day_sets_first_gap_when_index_has_hole() -> None:
    d = date(2024, 6, 13)
    rows = [
        (9, 30, 95, 100, 94, 99, 3000),
        (9, 35, 99, 100, 92, 93, 3000),
        (9, 40, 93, 96, 90, 91, 3000),
    ]
    t = 9 * 60 + 50  # skip 09:45
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 95, 96, 94, 95, 1000))
        t += 5
    bars = make_session(d, rows)
    ctx = DayContext(
        session_date=d,
        atr=40.0,
        avg_or_volume=100.0,
        avg_slot_volume={ts.time(): 1000.0 for ts in bars.index},
        tick_size=0.25,
        trade_allowed=True,
        first_gap_ts=None,
    )
    prepare_day(bars, ctx)
    assert ctx.first_gap_ts is not None
    assert ctx.first_gap_ts.hour == 9 and ctx.first_gap_ts.minute == 45
