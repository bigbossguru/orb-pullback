"""Dashboard data rules: what the screens claim must match journals and live state."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from orb_pullback.config import load_config
from orb_pullback.dashboard import presenters as pr
from orb_pullback.report.metrics import compute_metrics

NY = ZoneInfo("America/New_York")


@pytest.fixture
def cfg():
    return load_config()


def _trades(rows):
    return pd.DataFrame(rows, columns=["symbol", "date", "exit_ts", "r_multiple"])


def test_metrics_use_exit_time_not_journal_order():
    # Journal is written symbol by symbol: MNQ's days first, then AAPL's.
    trades = _trades(
        [
            ("MNQ", "2026-01-05", "2026-01-05T11:00:00-05:00", -1.0),
            ("MNQ", "2026-01-07", "2026-01-07T11:00:00-05:00", -1.0),
            ("AAPL", "2026-01-06", "2026-01-06T11:00:00-05:00", 2.0),
        ]
    )
    m = compute_metrics(trades, bootstrap_samples=50)
    assert m["max_loss_streak"] == 1
    assert m["max_drawdown_r"] == pytest.approx(1.0)


def test_metrics_order_handles_dst_offsets():
    trades = _trades(
        [
            ("B", "2026-11-02", "2026-11-02T11:00:00-05:00", 2.0),
            ("A", "2026-10-30", "2026-10-30T11:00:00-04:00", -1.0),
        ]
    )
    assert pr.r_curve(trades)["cum_r"].tolist() == [-1.0, 1.0]


def test_first_loss_counts_as_drawdown_from_zero():
    trades = _trades([("A", "2026-01-05", "2026-01-05T11:00:00-05:00", -1.0)])
    assert pr.r_curve(trades)["drawdown"].tolist() == [-1.0]
    assert compute_metrics(trades, bootstrap_samples=50)["max_drawdown_r"] == pytest.approx(1.0)


def _status(code, hour, cfg, **meta):
    now = datetime(2026, 12, 30, hour, 30, tzinfo=NY)
    return pr.entry_status({"entry": {"code": code}, **meta}, now, cfg)


def test_entry_status_repeats_the_service_decision(cfg):
    assert _status("scanning", 10, cfg).is_open
    assert not _status("scanning", 12, cfg).is_open  # after the entry window
    for code in ("stale", "calendar", "macro_news_day", "or_width_vs_atr", "stop_after_winning_trade", "new_code", None):
        assert not _status(code, 10, cfg).is_open
    assert "новост" in _status("macro_news_day", 10, cfg).reason.lower()
    assert _status("scanning", 10, cfg, error="boom").reason == "boom"


@pytest.mark.parametrize(
    ("hhmm", "code"),
    [("09:00", "pre"), ("09:35", "or"), ("10:00", "entry"), ("12:00", "manage"), ("15:57", "flatten"), ("16:01", "closed")],
)
def test_market_phase(cfg, hhmm, code):
    h, m = map(int, hhmm.split(":"))
    assert pr.market_phase(datetime(2026, 12, 30, h, m, tzinfo=NY), cfg).code == code


def test_market_phase_weekend(cfg):
    assert pr.market_phase(datetime(2027, 1, 2, 10, 0, tzinfo=NY), cfg).code == "closed"


def test_live_day_uses_live_orders_until_journal_is_written():
    order = {"date": "2026-12-30", "symbol": "MNQ", "status": "filled", "r_multiple": 2.0}
    snap = {"orders": [order, {**order, "status": "open", "r_multiple": None}]}
    df, preliminary = pr.live_day_trades(pd.DataFrame(), snap, "2026-12-30")
    assert preliminary and df["r_multiple"].tolist() == [2.0]

    journal = pd.DataFrame([{"date": "2026-12-30", "symbol": "MNQ", "r_multiple": 1.9}])
    df, preliminary = pr.live_day_trades(journal, snap, "2026-12-30")
    assert not preliminary and df["r_multiple"].tolist() == [1.9]


def test_order_levels_use_the_fill_when_there_is_one(cfg):
    base = {"symbol": "MNQ", "side": "long", "contracts": 1, "entry_stop": 100.0, "stop_price": 98.0, "signal_ts": "", "impulse_ts": ""}
    planned = pr.order_levels({"orders": [{**base, "status": "working"}]}, "MNQ", cfg)
    assert (planned["entry"], planned["take"], planned["filled"]) == (100.0, 104.0, False)
    filled = {**base, "status": "open", "entry_price": 100.25, "take_price": 104.75}
    got = pr.order_levels({"orders": [filled]}, "MNQ", cfg)
    assert (got["entry"], got["take"], got["filled"]) == (100.25, 104.75, True)
    assert pr.order_levels({"orders": [{**filled, "status": "filled"}]}, "MNQ", cfg) is None


def test_missing_values_render_as_dash():
    assert pr.fmt_num(None) == "—"
    assert pr.fmt_num(float("nan")) == "—"
    assert pr.fmt_num(float("inf")) == "∞"
    assert pr.fmt_signed(-1.5, 2, "R") == "−1.50R"


def test_bar_lag_is_capped_at_session_end(cfg):
    now = datetime(2026, 12, 30, 20, 0, tzinfo=NY)
    assert pr.bar_lag_minutes("2026-12-30 15:00:00-05:00", now, cfg) == 55
    assert pr.bar_lag_minutes("2026-12-30 15:55:00-05:00", now, cfg) == 0
    assert pr.bar_lag_minutes(None, now, cfg) is None
