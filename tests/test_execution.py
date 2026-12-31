"""Critical test 3: fills, costs, event order and the time exit, to the cent."""

from __future__ import annotations

import pandas as pd
import pytest

from orb_pullback.execution.simulator import simulate
from orb_pullback.signals.types import Signal
from tests.conftest import DAY, at, bars, mirror

# Long: signal bar 10:00, order alive 10:05-10:14, trigger 103, stop 101.
# Entry with 1 tick slippage 103.25 -> R = 2.25 points, take 107.75. MNQ: $2 a point, $1 a side.
FLAT = (102.0, 102.5, 101.5, 102.0, 100)
HOLD = (104.0, 104.5, 103.5, 104.0, 100)
ENTRY = (102.5, 103.5, 102.25, 103.25, 100)


def _signal(side="long"):
    entry, stop = (103.0, 101.0) if side == "long" else (97.0, 99.0)
    return Signal(DAY, "MNQ", side, at("09:50"), at("10:00"), 102, 100, 101, 2, stop, entry, "p")


def _day(changes: dict[str, tuple], tail=HOLD) -> list[tuple]:
    """78 bars: flat until the order, `tail` afterwards, with the given bars replaced."""
    rows = [FLAT] * 7 + [tail] * 71
    for hhmm, row in changes.items():
        rows[int((at(hhmm) - at("09:30")).total_seconds() // 300)] = row
    return rows


def _run(cfg, rows, side="long", ones=None, units=1):
    if side == "short":
        rows = mirror(rows)
    return simulate(_signal(side), bars(DAY, rows), ones, cfg, units)


@pytest.mark.parametrize("side", ["long", "short"])
@pytest.mark.parametrize(
    ("changes", "reason", "exit_price", "hhmm"),
    [
        ({"10:05": ENTRY, "10:10": (104, 110, 100.5, 105, 100)}, "stop", 100.75, "10:10"),  # stop and take in one bar
        ({"10:05": (102.5, 103.5, 100.5, 103, 100)}, "stop", 100.75, "10:05"),  # entry, then stop, in one bar
        ({"10:05": ENTRY, "10:10": (100, 100.5, 99.5, 100, 100)}, "stop", 99.75, "10:10"),  # gap through the stop
        ({"10:05": ENTRY, "10:10": (104, 108, 104, 107, 100)}, "take", 107.75, "10:10"),  # through the take by a tick
        ({"10:05": ENTRY, "15:55": (105, 105.5, 104.5, 104.75, 100)}, "time", 104.75, "15:55"),  # open less slippage
    ],
)
def test_exit_price_pnl_and_r(cfg, side, changes, reason, exit_price, hhmm):
    t = _run(cfg, _day(changes), side).trade
    flip = (lambda p: p) if side == "long" else (lambda p: 200 - p)
    assert (t.entry_price, t.take_price) == (flip(103.25), flip(107.75))
    assert (t.exit_reason, t.exit_price, t.exit_ts) == (reason, flip(exit_price), at(hhmm))
    pnl = (exit_price - 103.25) * 2 - 2
    assert t.commission == 2
    assert t.pnl_dollars == pytest.approx(pnl)
    assert t.r_multiple == pytest.approx(pnl / 4.5)


def test_touching_the_take_is_not_a_fill(cfg):
    t = _run(cfg, _day({"10:05": ENTRY, "10:10": (104, 107.75, 104, 107, 100)})).trade
    assert t.exit_reason == "time"


def test_gap_through_entry_fills_at_the_open(cfg):
    t = _run(cfg, _day({"10:05": (103.75, 104, 103.5, 104, 100)})).trade
    assert t.entry_price == 104.0


def test_stock_costs(cfg):
    cfg["instruments"]["AAPL"] = {"yahoo_ticker": "AAPL", "tick_size": 0.01, "point_value": 1.0, "asset_class": "equities"}
    sig = Signal(DAY, "AAPL", "long", at("09:50"), at("10:00"), 102, 100, 101, 2, 101.0, 103.0, "p")
    rows = _day({"10:05": ENTRY, "10:10": (104, 110, 104, 107, 100)})
    small, large = (simulate(sig, bars(DAY, rows), None, cfg, n).trade for n in (1, 1000))
    assert small.entry_price == pytest.approx(103.02)
    assert (small.commission, large.commission) == (2.0, 10.0)  # $1 minimum a side, then $0.005 a share


@pytest.mark.parametrize(
    ("bar", "status"),
    [
        ((100.5, 104, 100, 103, 100), "cancelled"),  # opens beyond the stop
        ((102, 102.5, 100.5, 102, 100), "cancelled"),  # stop reached, entry not
    ],
)
def test_stop_before_entry_cancels(cfg, bar, status):
    r = _run(cfg, _day({"10:05": bar, "10:10": ENTRY}))
    assert (r.status, r.trade, r.end_ts) == (status, None, at("10:05"))


# --- one-minute data --------------------------------------------------------


def _ones(changes: dict[str, tuple], start="10:05", n=20, base=(102.0, 102.5, 101.5, 102.0, 20)) -> pd.DataFrame:
    rows = [base] * n
    for hhmm, row in changes.items():
        rows[int((at(hhmm) - at(start)).total_seconds() // 60)] = row
    return bars(DAY, rows, start=start, minutes=1)


@pytest.mark.parametrize(
    ("minute", "filled"), [("10:05", True), ("10:11", True), ("10:14", True), ("10:15", False)]
)
def test_order_lives_two_full_bars_on_minute_data(cfg, minute, filled):
    slot = f"10:{5 * (int(minute[3:]) // 5):02d}"
    rows = _day({slot: (102, 103.5, 101.5, 102, 100)}, tail=FLAT)
    r = _run(cfg, rows, ones=_ones({minute: (102, 103.5, 101.5, 102, 20)}))
    assert (r.trade is not None) == filled
    if filled:
        assert r.trade.entry_ts == at(minute)


def test_minutes_decide_the_order_inside_a_bar(cfg):
    rows = _day({"10:05": ENTRY, "10:10": (104, 110, 100.5, 105, 100)})
    ones = _ones(
        {
            **{f"10:{m:02d}": ENTRY for m in range(5, 10)},
            "10:10": (104, 110, 104, 109, 20),  # take first
            "10:11": (109, 109, 100.5, 101, 20),
        }
    )
    t = _run(cfg, rows, ones=ones).trade
    assert (t.exit_reason, t.exit_ts, t.fill_bars) == ("take", at("10:10"), "1m")


def test_missing_minutes_fall_back_to_the_5m_bar(cfg):
    rows = _day({"10:05": ENTRY, "10:10": (104, 104, 100.5, 102, 100)})
    other_day = _ones({})
    other_day.index = other_day.index + pd.Timedelta(days=1)
    assert _run(cfg, rows, ones=other_day).trade.fill_bars == "5m"
    holes = _ones({}).drop(at("10:07"))
    assert _run(cfg, rows, ones=holes).trade.exit_reason == "stop"


def test_never_leaves_the_signal_day(cfg):
    two_days = pd.concat([bars(DAY, _day({"10:05": ENTRY})[:60]), bars(DAY + pd.Timedelta(days=1), _day({}))])
    r = simulate(_signal(), two_days, None, cfg, 1)
    assert (r.status, r.entry_price, r.take_price) == ("open", 103.25, 107.75)


def test_order_waits_until_its_window_has_passed(cfg):
    rows = _day({}, tail=FLAT)
    assert simulate(_signal(), bars(DAY, rows[:8]), None, cfg, 1).status == "working"
    done = simulate(_signal(), bars(DAY, rows[:9]), None, cfg, 1)
    assert (done.status, done.end_ts) == ("cancelled", at("10:10"))


def test_one_missing_minute_disqualifies_the_whole_bar(cfg):
    rows = _day({"10:05": (102, 103.5, 101.5, 102, 100)})
    ones = _ones({"10:06": (102, 103.5, 101.5, 102, 20)})
    assert _run(cfg, rows, ones=ones).trade.entry_ts == at("10:06")
    assert _run(cfg, rows, ones=ones.drop(at("10:08"))).trade.entry_ts == at("10:05")  # the 5m bar decides
