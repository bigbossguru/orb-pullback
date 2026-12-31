"""Average OR and per-slot volumes over prior eligible sessions."""

from __future__ import annotations

from datetime import date, time

import pandas as pd

from orb_pullback.data.session import ensure_et_index
from orb_pullback.indicators.or_levels import opening_range


def avg_or_volume(
    history_by_date: dict[date, pd.DataFrame],
    asof: date,
    cfg: dict,
    eligible: set[date] | None = None,
) -> float | None:
    n = int(cfg["avg_volume"]["lookback_sessions"])
    dates = sorted(d for d in history_by_date if d < asof and (eligible is None or d in eligible))
    dates = dates[-n:]
    vols = []
    for d in dates:
        orb = opening_range(history_by_date[d], cfg)
        if orb:
            vols.append(orb["volume"])
    if len(vols) < n:
        return None
    return float(sum(vols) / len(vols))


def avg_slot_volumes(
    history_by_date: dict[date, pd.DataFrame],
    asof: date,
    cfg: dict,
    eligible: set[date] | None = None,
) -> dict[time, float] | None:
    n = int(cfg["avg_volume"]["lookback_sessions"])
    dates = sorted(d for d in history_by_date if d < asof and (eligible is None or d in eligible))
    dates = dates[-n:]
    if len(dates) < n:
        return None
    volume = pd.concat([ensure_et_index(history_by_date[d])["volume"] for d in dates])
    return volume.groupby(volume.index.time).mean().astype(float).to_dict()
