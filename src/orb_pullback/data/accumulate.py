"""Download candles from Yahoo in batches and merge them into the local store without duplicates."""

from __future__ import annotations

import logging
from collections.abc import Collection

import pandas as pd

from orb_pullback.config import is_futures
from orb_pullback.data.loader import fetch_intraday
from orb_pullback.data.session import filter_eth, filter_rth
from orb_pullback.data.store import load_bars, merge_bars, save_bars

log = logging.getLogger(__name__)

HISTORY = {5: "60d", 1: "7d"}  # Yahoo limits
RECENT = {5: "7d", 1: "7d"}  # not "5d": Yahoo returns nothing for futures with it


def _rescale_split(old: pd.DataFrame, new: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Yahoo restates history after a split; bring the stored candles to the new scale."""
    common = old.index.intersection(new.index)
    if len(common) < 10:
        return old
    ratio = float((new.loc[common, "close"] / old.loc[common, "close"]).median())
    if 0.8 < ratio < 1.25:
        return old
    log.warning("%s: split detected, stored candles rescaled by %.4f", symbol, ratio)
    out = old.astype(float)
    out[["open", "high", "low", "close"]] *= ratio
    out["volume"] /= ratio
    return out


def refresh_symbols(
    symbols: Collection[str], cfg: dict, *, minutes: Collection[int] = (5, 1), full: bool = False
) -> list[str]:
    """Update 5m and/or 1m candles. Returns symbols Yahoo had nothing for (also logged).

    Asks for a short window when the store is recent and for all Yahoo keeps otherwise.
    """
    missing: set[str] = set()
    now = pd.Timestamp.now(tz="UTC")
    for m in minutes:
        by_period: dict[str, list[str]] = {}
        for s in symbols:
            old = load_bars(s, f"{m}m_eth", cfg=cfg)
            recent = not full and not old.empty and now - old.index[-1] < pd.Timedelta(days=4)
            by_period.setdefault(RECENT[m] if recent else HISTORY[m], []).append(s)
        for period, group in by_period.items():
            for s, new in fetch_intraday(group, m, period, cfg).items():
                if new.empty:
                    missing.add(s)
                    continue
                futures = is_futures(cfg, s)
                # 17:00-18:00 is the CME maintenance break; stocks simply keep all extended hours.
                for kind, part in (("rth", filter_rth(new, cfg)), ("eth", filter_eth(new, cfg) if futures else new)):
                    if part.empty:
                        continue
                    old = load_bars(s, f"{m}m_{kind}", cfg=cfg)
                    if not futures and not old.empty:
                        old = _rescale_split(old, part, s)
                    save_bars(s, f"{m}m_{kind}", merge_bars(old, part), cfg=cfg)
    if missing:
        log.warning("Yahoo returned no data for: %s", ", ".join(sorted(missing)))
    return sorted(missing)
