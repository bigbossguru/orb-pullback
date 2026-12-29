"""Average volumes for OR window and each 5-minute slot over prior eligible sessions."""

from __future__ import annotations

from datetime import date, time

import pandas as pd

from orb_pullback.data.session import filter_rth


def _slot_key(ts: pd.Timestamp) -> time:
    return time(ts.hour, ts.minute)


def session_slot_volumes(df_5m: pd.DataFrame, session_date: date) -> dict[time, float]:
    rth = filter_rth(df_5m, session_date).dropna(subset=["volume"])
    return {_slot_key(ts): float(row.volume) for ts, row in rth.iterrows()}


def or_volume(df_5m: pd.DataFrame, session_date: date) -> float:
    rth = filter_rth(df_5m, session_date)
    or_times = {time(9, 30), time(9, 35), time(9, 40)}
    bars = rth[[ts.time() in or_times for ts in rth.index]]
    return float(bars["volume"].sum()) if len(bars) else 0.0


def average_volumes(
    df_5m: pd.DataFrame,
    prior_eligible_dates: list[date],
    lookback: int = 14,
) -> tuple[float, dict[time, float]]:
    """Return (avg_or_volume, avg_volume_by_slot) over up to `lookback` prior sessions."""
    dates = prior_eligible_dates[-lookback:]
    if not dates:
        return 0.0, {}
    or_vols = [or_volume(df_5m, d) for d in dates]
    avg_or = sum(or_vols) / len(or_vols)
    slot_sums: dict[time, list[float]] = {}
    for d in dates:
        for slot, vol in session_slot_volumes(df_5m, d).items():
            slot_sums.setdefault(slot, []).append(vol)
    avg_slots = {k: sum(v) / len(v) for k, v in slot_sums.items()}
    return avg_or, avg_slots
