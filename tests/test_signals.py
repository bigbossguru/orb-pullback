"""Critical test 2: a hand-made long, its mirrored short, and every condition that must stop it."""

from __future__ import annotations

import pandas as pd
import pytest

from orb_pullback.day_runner import prepare
from tests.conftest import DAY, SETUP, SIGNAL, at, full_day, history, mirror

NONE = pd.DataFrame(columns=["open", "high", "low", "close", "volume"])


def _run(cfg, rows, *, short=False, tail=(103.0, 103.25, 102.75, 103.0, 1000), eth=None):
    if short:
        rows, tail = mirror(rows), mirror([tail])[0]
    data = pd.concat([history(), full_day(DAY, rows, tail)])
    return prepare("MNQ", data, data if eth is None else eth, NONE, cfg).signals(DAY, cfg, "p")


def _with(index, **changes):
    rows = [dict(zip("ohlcv", r, strict=True)) for r in SETUP]
    rows[index].update(changes)
    return [tuple(r.values()) for r in rows]


def test_long_entry_and_stop(cfg):
    (s,), _ = _run(cfg, SETUP)
    assert (s.side, s.impulse_ts, s.signal_ts) == ("long", SIGNAL["impulse_ts"], SIGNAL["signal_ts"])
    assert (s.entry_stop, s.stop_price) == (103.5, 102.0)
    assert (s.orh, s.orl, s.mid, s.w) == (102.0, 100.0, 101.0, 2.0)


def test_short_is_the_exact_mirror(cfg):
    (s,), _ = _run(cfg, SETUP, short=True)
    assert (s.side, s.impulse_ts, s.signal_ts) == ("short", SIGNAL["impulse_ts"], SIGNAL["signal_ts"])
    assert (s.entry_stop, s.stop_price) == (200 - 103.5, 200 - 102.0)


@pytest.mark.parametrize("short", [False, True])
@pytest.mark.parametrize(
    ("why", "rows"),
    [
        ("no true pullback: touches the zone, never closes lower", _with(5, o=102.75, c=102.75)),
        ("zone not touched", _with(5, l=102.75, c=102.7) [:6] + [(102.75, 103.25, 102.75, 103.0, 1600)]),
        ("closed beyond Mid", _with(5, l=100.5, c=100.75)),
        ("break is not fresh", _with(3, h=102.5, c=102.25)),
        ("impulse volume below 1.2 x average", _with(4, v=2300)),
        ("impulse closes too far from its extreme", _with(4, h=104.0)),
        ("impulse body too small", _with(4, o=102.25)),
        ("pullback volume not below impulse", _with(5, v=9000)),
        ("OR volume below average", [(*r[:4], 1900) for r in SETUP[:3]] + SETUP[3:]),
        ("stop further than 0.75 W", _with(5, l=101.25)),
    ],
)
def test_each_condition_blocks_the_setup(cfg, why, rows, short):
    # The tail stays flat below the signal high, so nothing else can qualify later.
    signals, _ = _run(cfg, rows, short=short, tail=(102.75, 102.75, 102.5, 102.5, 1000))
    assert signals == [], why


def test_ema_filter_needs_the_trend(cfg):
    falling = history()
    falling["close"] = [200 - 0.05 * i for i in range(len(falling))]
    eth = pd.concat([falling, full_day(DAY, SETUP)])
    signals, rejects = _run(cfg, SETUP, eth=eth)
    assert signals == [] and "ema_filter" in {r.reason for r in rejects}
    cfg["ema_filter"]["enabled"] = False
    assert len(_run(cfg, SETUP, eth=eth)[0]) == 1


def test_news_day_is_not_traded(cfg):
    pd.DataFrame({"date": [DAY.isoformat()], "event_type": ["CPI"]}).to_csv(cfg["data"]["calendar_csv"], index=False)
    signals, rejects = _run(cfg, SETUP)
    assert signals == [] and [r.reason for r in rejects] == ["macro_news_day"]


def test_no_signal_after_cancel_time(cfg):
    late = SETUP[:3] + [(101.0, 101.5, 100.75, 101.25, 1500)] * 21 + SETUP[4:]  # impulse at 11:30
    assert _run(cfg, late)[0] == []
    assert at("11:30") == at("09:30") + 24 * (at("09:35") - at("09:30"))


def test_close_beyond_mid_cancels_even_if_price_recovers(cfg):
    cfg["pullback"]["max_stop_distance_w"] = 5.0  # leave Mid as the only thing that can stop it
    signals, rejects = _run(cfg, _with(5, l=100.5, c=100.75))
    assert signals == [] and "close_through_mid" in {r.reason for r in rejects}
    assert len(_run(cfg, _with(5, l=100.5, c=101.25))[0]) == 1


@pytest.mark.parametrize(("waiting", "found"), [(4, 1), (5, 0)])
def test_signal_must_come_within_six_bars(cfg, waiting, found):
    rows = SETUP[:6] + [(102.5, 102.5, 102.25, 102.25, 1500)] * waiting + SETUP[6:]
    assert len(_run(cfg, rows)[0]) == found


@pytest.mark.parametrize(("lo", "hi", "found"), [(0.25, 0.5, 1), (0.26, 0.5, 0), (0.1, 0.24, 0)])
def test_opening_range_width_limits(cfg, lo, hi, found):
    cfg["or_filter"].update(w_atr_min=lo, w_atr_max=hi)  # W = 2, ATR = 8
    assert len(_run(cfg, SETUP)[0]) == found
