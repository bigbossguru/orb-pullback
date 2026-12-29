"""Critical test 1: no look-ahead — future bars must not change past indicators/signals."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from orb_pullback.indicators.atr import atr_for_trading_day, atr_series_for_sessions
from orb_pullback.indicators.avg_volume import average_volumes
from orb_pullback.indicators.vwap import session_vwap
from orb_pullback.signals.engine import DayContext, evaluate_day
from tests.conftest import full_flat_session, make_session


def _past_days(n: int, end: date) -> list[date]:
    out = []
    d = end - timedelta(days=n * 2)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def test_vwap_and_signals_stable_when_future_appended() -> None:
    d = date(2024, 6, 3)
    # Base session through 11:00
    base_rows = []
    px = 100.0
    tmin = 9 * 60 + 30
    while tmin <= 11 * 60:
        h, m = divmod(tmin, 60)
        base_rows.append((h, m, px, px + 2, px - 1, px + 1, 2000.0))
        px += 0.5
        tmin += 5
    base = make_session(d, base_rows)
    vwap_base = session_vwap(base, d)

    # Append afternoon bars
    future_rows = []
    tmin = 11 * 60 + 5
    while tmin <= 15 * 60 + 55:
        h, m = divmod(tmin, 60)
        future_rows.append((h, m, px, px + 5, px - 5, px + 2, 5000.0))
        px += 1
        tmin += 5
    full = pd.concat([base, make_session(d, future_rows)])
    vwap_full = session_vwap(full, d)

    common = vwap_base.index
    pd.testing.assert_series_equal(vwap_base, vwap_full.loc[common], check_names=False)

    # ATR from daily history must ignore future sessions
    hist_dates = _past_days(20, d)
    hist = pd.concat([full_flat_session(x, px=100 + i) for i, x in enumerate(hist_dates)])
    atr1 = atr_series_for_sessions(hist, hist_dates, period=14)
    # add future session day after d
    future_day = d + timedelta(days=1)
    while future_day.weekday() >= 5:
        future_day += timedelta(days=1)
    hist2 = pd.concat([hist, full_flat_session(future_day, px=99999, vol=99999.0)])
    atr2 = atr_series_for_sessions(hist2, hist_dates + [future_day], period=14)
    for day in hist_dates:
        if day in atr1:
            assert atr1[day] == atr2[day]

    # avg volumes for a midpoint day should not change when a future eligible day is added
    mid = hist_dates[16]
    prior = [x for x in hist_dates if x < mid]
    avg_or1, slots1 = average_volumes(hist, prior, lookback=14)
    avg_or2, slots2 = average_volumes(hist2, prior, lookback=14)
    assert avg_or1 == avg_or2
    assert slots1 == slots2
    # Leakage check: feeding the future day into the eligible list must change the average.
    avg_or_leaky, _ = average_volumes(hist2, prior + [future_day], lookback=14)
    assert avg_or_leaky != avg_or1

    # signals on truncated vs extended same morning
    ctx = DayContext(
        session_date=d,
        atr=40.0,
        avg_or_volume=100.0,
        avg_slot_volume={ts.time(): 1000.0 for ts in base.index},
        tick_size=0.25,
        trade_allowed=True,
    )
    # Build OR-friendly morning: wide enough moves
    # Re-evaluate with engineered bars
    eng = _engineered_long_morning(d)
    r1 = evaluate_day(eng.iloc[:20], ctx)
    r2 = evaluate_day(eng, ctx)
    sig1 = [(s.signal_time, s.entry_stop, s.stop) for s in r1.setups]
    sig2 = [(s.signal_time, s.entry_stop, s.stop) for s in r2.setups if s.signal_time <= eng.index[19].to_pydatetime()]
    assert sig1 == sig2


def test_atr_for_trading_day_matches_series_map() -> None:
    """Live atr_for_trading_day(D) must equal backtest atr_map[D]."""
    end = date(2024, 8, 1)
    dates = _past_days(20, end)
    hist = pd.concat([full_flat_session(x, px=100 + i) for i, x in enumerate(dates)])
    series = atr_series_for_sessions(hist, dates, period=14)
    for d in dates:
        if d not in series:
            continue
        prior = [x for x in dates if x < d]
        live_val = atr_for_trading_day(hist, prior, d, period=14)
        assert live_val == series[d]


def _engineered_long_morning(d: date) -> pd.DataFrame:
    """OR 90-100, impulse breakout, pullback, signal — then flat afternoon."""
    rows = []
    # OR
    rows += [
        (9, 30, 95, 100, 94, 99, 3000),
        (9, 35, 99, 100, 92, 93, 3000),
        (9, 40, 93, 96, 90, 91, 3000),
    ]
    # 9:45-10:00 grind
    rows += [
        (9, 45, 91, 98, 91, 97, 2000),
        (9, 50, 97, 99, 96, 98, 2000),
        (9, 55, 98, 100, 97, 99.5, 2000),
    ]
    # Impulse 10:00 close > ORH=100, prev<=100
    rows.append((10, 0, 99.5, 104, 99, 103.5, 5000))
    # Pullback down
    rows.append((10, 5, 103, 103.5, 100.5, 101, 2000))  # close < prev → true PB, touch zone
    # Signal bullish close > ORH
    rows.append((10, 10, 101, 103, 100.8, 102.5, 1500))
    # rest flat
    t = 10 * 60 + 15
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 102, 102.5, 101.5, 102, 1000))
        t += 5
    return make_session(d, rows)
