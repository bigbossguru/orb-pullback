"""Trade journal includes impulse/signal timestamps for dashboard markers."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from orb_pullback.report.journals import TRADE_COLS, trade_to_row
from orb_pullback.signals.types import TradeResult


def test_trade_to_row_includes_impulse_and_signal_ts():
    tz = ZoneInfo("America/New_York")
    t = TradeResult(
        date=date(2026, 1, 2),
        symbol="MNQ",
        side="long",
        orh=1.0,
        orl=0.0,
        mid=0.5,
        w=1.0,
        entry_ts=datetime(2026, 1, 2, 10, 0, tzinfo=tz),
        entry_price=1.1,
        stop_price=0.9,
        take_price=1.5,
        exit_ts=datetime(2026, 1, 2, 11, 0, tzinfo=tz),
        exit_price=1.5,
        exit_reason="take",
        contracts=1,
        pnl_dollars=10.0,
        r_multiple=2.0,
        profile_id="abc",
        impulse_ts=datetime(2026, 1, 2, 9, 50, tzinfo=tz),
        signal_ts=datetime(2026, 1, 2, 9, 55, tzinfo=tz),
    )
    row = trade_to_row(t)
    assert "impulse_ts" in TRADE_COLS
    assert "signal_ts" in TRADE_COLS
    assert row["impulse_ts"].startswith("2026-01-02T09:50:00")
    assert row["signal_ts"].startswith("2026-01-02T09:55:00")
