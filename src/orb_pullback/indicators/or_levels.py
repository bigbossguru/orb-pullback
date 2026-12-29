"""Opening range from 09:30, 09:35, 09:40 bars."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time

import pandas as pd

from orb_pullback.data.session import filter_rth


@dataclass(frozen=True)
class OpeningRange:
    orh: float
    orl: float
    width: float
    mid: float
    volume: float


def compute_or(df_5m: pd.DataFrame, session_date: date) -> OpeningRange | None:
    rth = filter_rth(df_5m, session_date)
    or_times = {time(9, 30), time(9, 35), time(9, 40)}
    bars = rth[[ts.time() in or_times for ts in rth.index]]
    bars = bars.dropna(subset=["high", "low", "close"])
    if len(bars) < 3:
        return None
    orh = float(bars["high"].max())
    orl = float(bars["low"].min())
    w = orh - orl
    if w <= 0:
        return None
    return OpeningRange(
        orh=orh,
        orl=orl,
        width=w,
        mid=(orh + orl) / 2.0,
        volume=float(bars["volume"].sum()),
    )
