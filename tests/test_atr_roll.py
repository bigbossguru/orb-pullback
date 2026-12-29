"""§3.3: after a contract roll, next ATR-eligible TR must be high−low (not gap vs prior close)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from orb_pullback.indicators.atr import atr_for_trading_day, build_daily_from_5m, true_range
from tests.conftest import full_flat_session


def _weekdays_before(end: date, n: int) -> list[date]:
    out: list[date] = []
    d = end - timedelta(days=1)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def test_build_daily_marks_first_eligible_day_after_roll() -> None:
    """Roll day is ATR-excluded; the next eligible day must flag different_contract_from_prev."""
    fri = date(2026, 12, 11)
    roll_mon = date(2026, 12, 14)
    tue = date(2026, 12, 15)
    # Eligible ATR series skips the roll day (as calendar does).
    df = pd.concat(
        [
            full_flat_session(fri, px=100.0),
            full_flat_session(tue, px=380.0),  # new contract level after ~280pt splice
        ]
    )
    daily = build_daily_from_5m(df, [fri, tue], roll_dates={roll_mon})
    assert len(daily) == 2
    assert daily[0].different_contract_from_prev is False
    assert daily[1].different_contract_from_prev is True
    # TR must ignore overnight/contract jump vs Fri close.
    tr = true_range(daily[1], daily[0].close)
    assert tr == daily[1].high - daily[1].low
    assert tr < abs(daily[1].high - daily[0].close)


def test_atr_after_roll_does_not_absorb_contract_jump() -> None:
    """ATR known on Wed after Mon roll must not be inflated by the splice gap."""
    # 14 flat sessions ending Fri before roll, then Tue/Wed after (roll Mon excluded).
    roll_mon = date(2026, 12, 14)
    tue = date(2026, 12, 15)
    wed = date(2026, 12, 16)
    priors = _weekdays_before(roll_mon, 14)
    assert priors[-1] < roll_mon

    parts = [full_flat_session(d, px=100.0 + i) for i, d in enumerate(priors)]
    parts.append(full_flat_session(tue, px=380.0))
    parts.append(full_flat_session(wed, px=381.0))
    df = pd.concat(parts)

    eligible = priors + [tue]  # roll day omitted
    # ATR for Wed uses priors + Tue. Broken impl absorbs Fri→Tue jump into Tue's TR.
    atr = atr_for_trading_day(df, eligible, wed, period=14, roll_dates={roll_mon})
    assert atr is not None

    # Reference: same path but force H−L on Tue by marking roll correctly.
    daily = build_daily_from_5m(df, eligible, roll_dates={roll_mon})
    assert daily[-1].date == tue
    assert daily[-1].different_contract_from_prev is True
    # Inflated TR would be ~280; correct range is ~2 (flat session high−low).
    from orb_pullback.indicators.atr import true_range as tr_fn

    bad_tr = max(
        daily[-1].high - daily[-1].low,
        abs(daily[-1].high - daily[-2].close),
        abs(daily[-1].low - daily[-2].close),
    )
    good_tr = tr_fn(daily[-1], daily[-2].close)
    assert good_tr == daily[-1].high - daily[-1].low
    assert bad_tr > 50  # contract jump would dominate if used
    assert good_tr < 5
