"""Critical test 1: later candles never change earlier indicators or signals."""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
import pytest

from orb_pullback.day_runner import prepare
from orb_pullback.indicators.atr import atr_wilder
from orb_pullback.indicators.avg_volume import avg_or_volume, avg_slot_volumes
from orb_pullback.indicators.ema import ema_series
from orb_pullback.indicators.vwap import session_vwap
from tests.conftest import DAY, SETUP, full_day, history

NONE = pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
WILD = (150.0, 180.0, 20.0, 60.0, 900_000)  # what comes later is as different as it gets


def _ids(signals):
    return [(s.side, s.impulse_ts, s.signal_ts, s.entry_stop, s.stop_price) for s in signals]


def _all_bars() -> pd.DataFrame:
    future = full_day(DAY + timedelta(days=1), [WILD] * 78)
    return pd.concat([history(), full_day(DAY, SETUP, tail=WILD), future])


def test_indicators_ignore_the_future(cfg):
    everything = _all_bars()
    day = everything[everything.index.date == DAY]
    past = everything[everything.index.date <= DAY].iloc[: -(78 - len(SETUP))]
    cut = len(SETUP)

    pd.testing.assert_series_equal(session_vwap(day, cfg).iloc[:cut], session_vwap(day.iloc[:cut], cfg), check_freq=False)
    pd.testing.assert_series_equal(ema_series(everything, 9).iloc[: len(past)], ema_series(past, 9), check_freq=False)

    a, b = (prepare("MNQ", x, x, NONE, cfg, running_day=DAY) for x in (past, everything))
    assert atr_wilder(a.daily, DAY) == atr_wilder(b.daily, DAY) == pytest.approx(8.0)
    assert avg_or_volume(a.by_date, DAY, cfg, a.eligible) == avg_or_volume(b.by_date, DAY, cfg, b.eligible) == 6000
    assert avg_slot_volumes(a.by_date, DAY, cfg, a.eligible) == avg_slot_volumes(b.by_date, DAY, cfg, b.eligible)


def test_signals_are_the_same_on_every_prefix_of_the_day(cfg):
    everything = _all_bars()
    known = everything[everything.index.date < DAY]
    day = everything[everything.index.date == DAY]
    final = _ids(prepare("MNQ", everything, everything, NONE, cfg).signals(DAY, cfg, "p")[0])
    assert len(final) == 1

    for n in range(4, 30):
        seen = pd.concat([known, day.iloc[:n]])
        got = _ids(prepare("MNQ", seen, seen, NONE, cfg, running_day=DAY).signals(DAY, cfg, "p")[0])
        assert got == (final if n >= len(SETUP) else []), f"after {n} bars"
