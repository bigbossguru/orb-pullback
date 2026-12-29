"""Contract roll / continuous series helpers (not back-adjusted)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from orb_pullback.calendar_events import third_friday
from orb_pullback.data.loader import fetch_history
from orb_pullback.data.session import filter_rth

# Spec-verified: MNQ=F switched inside session Mon 2026-12-14 ~11:30, jump ~276 pts
KNOWN_INTRASESSION_ROLLS = {
    ("MNQ", date(2026, 12, 14)),
    ("MES", date(2026, 12, 14)),  # verify separately; exclude if jump detected
}

MONTH_CODES = {3: "H", 6: "M", 9: "U", 12: "Z"}


def front_month_yahoo(symbol_root: str, d: date) -> str:
    """Best-effort front contract ticker e.g. MNQH26.CME for search of roll day."""
    # Choose next quarterly month on/after d
    year, month = d.year, d.month
    quarters = [3, 6, 9, 12]
    q = next((m for m in quarters if date(year, m, 1) >= date(year, month, 1)), None)
    if q is None:
        year += 1
        q = 3
    # if past 3rd Friday of this quarter, roll to next
    if d > third_friday(year, q):
        idx = quarters.index(q)
        if idx == 3:
            year += 1
            q = 3
        else:
            q = quarters[idx + 1]
    code = MONTH_CODES[q]
    yy = year % 100
    root = "MNQ" if symbol_root.upper() == "MNQ" else "MES"
    return f"{root}{code}{yy:02d}.CME"


def detect_intrasession_jump(df_5m: pd.DataFrame, session_date: date, jump_pts: float | None = None) -> bool:
    """Detect contract-switch discontinuity, not normal MNQ volatility.

    Spec example: ~276 pt jump on MNQ 2026-12-14. Ordinary 5m closes move far less
    than a roll splice, but MNQ regularly moves >50 pts — use a high absolute floor.
    """
    rth = filter_rth(df_5m, session_date).dropna(subset=["close", "high", "low"])
    if len(rth) < 5:
        return False
    closes = rth["close"].astype(float)
    gaps = closes.diff().abs()
    bar_range = (rth["high"] - rth["low"]).astype(float)
    typical = float(bar_range.median()) if len(bar_range) else 10.0
    threshold = jump_pts if jump_pts is not None else max(150.0, typical * 8.0)
    return bool((gaps > threshold).any())


def find_roll_moment(
    continuous: pd.DataFrame,
    front: pd.DataFrame,
    tolerance: float = 2.0,
) -> pd.Timestamp | None:
    """Before roll prices diverge; after they match. Return first match timestamp."""
    if continuous.empty or front.empty:
        return None
    joined = continuous[["close"]].join(front[["close"]], lsuffix="_c", rsuffix="_f", how="inner")
    if joined.empty:
        return None
    diff = (joined["close_c"] - joined["close_f"]).abs()
    matched = diff <= tolerance
    # find first stretch of matches after a divergence
    diverged = False
    for ts, is_match in matched.items():
        if not is_match:
            diverged = True
            continue
        if diverged and is_match:
            return pd.Timestamp(ts)
    return None


def _in_expiration_week(session_date: date) -> bool:
    from orb_pullback.calendar_events import expiration_week_dates

    return session_date in expiration_week_dates(session_date.year)


def detect_roll_for_session(
    instrument: str,
    session_date: date,
    df_5m: pd.DataFrame,
    *,
    front_df: pd.DataFrame | None = None,
    try_fetch_front: bool = False,
) -> bool:
    """
    §3.3: known day, intrasession jump, or continuous vs new-contract ticker compare.

    Pass `front_df` in tests / when already fetched. Set `try_fetch_front=True`
    during expiry weeks so live/backtest can detect quiet splices while Yahoo
    still serves the front contract (expired tickers 404 later).
    """
    if (instrument.upper(), session_date) in KNOWN_INTRASESSION_ROLLS:
        return True
    if detect_intrasession_jump(df_5m, session_date):
        return True

    continuous = filter_rth(df_5m, session_date)
    if continuous.empty:
        return False

    front = front_df
    if front is None and try_fetch_front and _in_expiration_week(session_date):
        try:
            ticker = front_month_yahoo(instrument, session_date)
            # Narrow window around the session — avoid pulling months of 5m.
            front = fetch_history(
                ticker,
                "5m",
                start=session_date - timedelta(days=1),
                end=session_date + timedelta(days=1),
            )
        except Exception:  # noqa: BLE001 — Yahoo often 404s expired contracts
            front = None

    if front is None or front.empty:
        return False

    front_day = filter_rth(front, session_date)
    if front_day.empty:
        return False
    moment = find_roll_moment(continuous, front_day)
    return moment is not None



def prior_close_different_contract(
    prev_close: float | None,
    curr_open: float | None,
    jump: float = 150.0,
) -> bool:
    """Overnight gap heuristic — floor matches ATR ROLL_GAP_PTS (ordinary MNQ gaps are smaller)."""
    if prev_close is None or curr_open is None:
        return False
    return abs(float(curr_open) - float(prev_close)) > jump
