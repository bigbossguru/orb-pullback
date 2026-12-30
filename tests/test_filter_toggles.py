"""Config enable flags for strategy gates."""

from __future__ import annotations

from datetime import date

from orb_pullback.signals.engine import DayContext, prepare_day
from tests.conftest import make_session


def _or_day_bars(d: date):
    # W = 10; volume sum of OR bars = 900 (below avg 1000)
    rows = [
        (9, 30, 95, 100, 94, 99, 300),
        (9, 35, 99, 100, 92, 93, 300),
        (9, 40, 93, 96, 90, 91, 300),
        (9, 45, 91, 92, 90, 91, 200),
    ]
    t = 9 * 60 + 50
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 91, 92, 90, 91, 200))
        t += 5
    return make_session(d, rows)


def test_or_volume_filter_honors_require_volume_vs_avg(monkeypatch) -> None:
    from orb_pullback.config import load_config
    import orb_pullback.signals.engine as engine

    d = date(2024, 6, 12)
    bars = _or_day_bars(d)
    ctx = DayContext(
        session_date=d,
        atr=40.0,  # W=10 → 0.25 ATR, inside 0.15–0.50
        avg_or_volume=1000.0,
        avg_slot_volume={},
        tick_size=0.25,
        trade_allowed=True,
    )

    base = load_config()

    def with_vol(flag: bool) -> dict:
        return {**base, "or_filter": {**base["or_filter"], "require_volume_vs_avg": flag}}

    monkeypatch.setattr(engine, "load_config", lambda path=None: with_vol(True))
    blocked = prepare_day(bars, ctx)
    assert not blocked.day_filter_passed
    assert any(r.reason == "or_volume_below_avg" for r in blocked.rejects)

    monkeypatch.setattr(engine, "load_config", lambda path=None: with_vol(False))
    allowed = prepare_day(bars, ctx)
    assert allowed.day_filter_passed


def test_or_width_filter_honors_enabled(monkeypatch) -> None:
    from orb_pullback.config import load_config
    import orb_pullback.signals.engine as engine

    d = date(2024, 6, 13)
    bars = _or_day_bars(d)
    ctx = DayContext(
        session_date=d,
        atr=5.0,  # W=10 → 2.0 ATR, outside band
        avg_or_volume=100.0,
        avg_slot_volume={},
        tick_size=0.25,
        trade_allowed=True,
    )
    base = load_config()

    def with_width(flag: bool) -> dict:
        return {
            **base,
            "or_filter": {**base["or_filter"], "enabled": flag, "require_volume_vs_avg": False},
        }

    monkeypatch.setattr(engine, "load_config", lambda path=None: with_width(True))
    blocked = prepare_day(bars, ctx)
    assert not blocked.day_filter_passed
    assert any(r.reason == "or_width_vs_atr" for r in blocked.rejects)

    monkeypatch.setattr(engine, "load_config", lambda path=None: with_width(False))
    assert prepare_day(bars, ctx).day_filter_passed
