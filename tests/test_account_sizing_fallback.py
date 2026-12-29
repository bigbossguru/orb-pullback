"""§6.2: account-sim fallback must reverse entry slip, not use fill as entry_stop."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from orb_pullback.risk.sizing import contracts_for_setup
from orb_pullback.signals.types import Setup, Trade

ET = ZoneInfo("America/New_York")


def test_fallback_entry_stop_reverses_slip_same_as_linked_setup() -> None:
    d = date(2026, 1, 5)
    ts = datetime(2026, 1, 5, 10, 15, tzinfo=ET)
    tick = 0.25
    setup = Setup(
        date=d,
        side="long",
        impulse_time=ts,
        signal_time=ts,
        orh=100,
        orl=90,
        mid=95,
        width=10,
        entry_stop=102.0,
        stop=100.0,
        atr=40,
    )
    # Fill after +1 tick adverse slip
    trade = Trade(
        date=d,
        side="long",
        orh=100,
        orl=90,
        entry_time=ts,
        entry_price=102.25,
        stop=100.0,
        take=106.5,
        exit_time=ts,
        exit_price=100.0,
        exit_reason="stop",
        contracts=1,
        pnl_dollars=-1,
        r_multiple=-1,
        event_source="5m",
        setup=None,
    )
    # Reconstruct as backtest does
    entry_stop = trade.entry_price - tick
    fallback = Setup(
        date=trade.date,
        side=trade.side,
        impulse_time=trade.entry_time,
        signal_time=trade.entry_time,
        orh=trade.orh,
        orl=trade.orl,
        mid=(trade.orh + trade.orl) / 2,
        width=trade.orh - trade.orl,
        entry_stop=entry_stop,
        stop=trade.stop,
        atr=0.0,
    )
    kwargs = dict(
        equity=25_000.0,
        risk_fraction=0.005,
        point_value=2.0,
        commission_per_side=1.0,
        slip_ticks=1,
        tick_size=tick,
    )
    assert contracts_for_setup(fallback, **kwargs) == contracts_for_setup(setup, **kwargs)
    # Using fill price as entry_stop would understate stop distance and oversize
    bad = Setup(
        date=d,
        side="long",
        impulse_time=ts,
        signal_time=ts,
        orh=100,
        orl=90,
        mid=95,
        width=10,
        entry_stop=trade.entry_price,
        stop=100.0,
        atr=0.0,
    )
    assert contracts_for_setup(bad, **kwargs) != contracts_for_setup(setup, **kwargs)
