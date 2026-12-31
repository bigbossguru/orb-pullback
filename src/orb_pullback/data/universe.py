"""Stock candidates (S&P 500 + Nasdaq-100) and the weekly top-N by dollar volume."""

from __future__ import annotations

import copy
import io
import json
import logging
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from orb_pullback.config import resolve_path
from orb_pullback.data.store import candle_path

log = logging.getLogger(__name__)

SURVIVOR_BIAS_NOTE = (
    "Сегодняшний состав индексов, применённый к прошлому, даёт смещение выжившего "
    "(survivor bias)."
)

SP500_URL = "https://www.slickcharts.com/sp500"
NDX_URL = "https://www.slickcharts.com/nasdaq100"


def survivor_bias_disclaimer() -> str:
    return SURVIVOR_BIAS_NOTE


# --- candidates -------------------------------------------------------------


def _fetch_index(url: str) -> list[str]:
    import requests

    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    r.raise_for_status()
    for t in pd.read_html(io.StringIO(r.text)):
        for c in t.columns:
            if str(c).lower() in ("symbol", "ticker"):
                return [str(s).strip().upper().replace(".", "-") for s in t[c]]  # BRK.B -> BRK-B
    raise RuntimeError(f"No symbol column at {url}")


def refresh_universe_csv(cfg: dict) -> tuple[Path, int]:
    """Write the candidate list with its source and date."""
    path = resolve_path(cfg, "equities", "universe_csv")
    asof = date.today().isoformat()
    rows = [
        {"symbol": s, "source": source, "asof": asof}
        for source, url in (("slickcharts-sp500", SP500_URL), ("slickcharts-ndx", NDX_URL))
        for s in _fetch_index(url)
    ]
    df = pd.DataFrame(rows).drop_duplicates(subset=["symbol"]).sort_values("symbol")
    df.to_csv(path, index=False)
    meta = {
        "asof": asof,
        "n_symbols": len(df),
        "sources": [SP500_URL, NDX_URL],
        "survivor_bias": SURVIVOR_BIAS_NOTE,
        "refreshed_at": datetime.now().isoformat(timespec="seconds"),
    }
    path.with_name("equity_universe.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path, len(df)


def equity_candidates(cfg: dict) -> list[str]:
    path = resolve_path(cfg, "equities", "universe_csv")
    if not path.exists():
        return []
    # The futures ticker ES wins over the stock ES (Eversource).
    return [s for s in pd.read_csv(path, dtype=str)["symbol"].str.upper() if s not in cfg["futures_priority"]]


def ensure_equity_instruments(cfg: dict) -> dict:
    """Copy of cfg where every candidate stock is a known instrument."""
    out = copy.deepcopy(cfg)
    for sym in equity_candidates(out):
        out["instruments"].setdefault(
            sym, {"yahoo_ticker": sym, "tick_size": 0.01, "point_value": 1.0, "asset_class": "equities"}
        )
    return out


# --- weekly top-N -----------------------------------------------------------


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def refresh_screen(cfg: dict) -> int:
    """Daily close and volume of all candidates, merged with what is already stored."""
    from orb_pullback.data.loader import fetch_daily

    path = resolve_path(cfg, "data", "daily_screen")
    new = fetch_daily(equity_candidates(cfg))
    if new.empty:
        raise RuntimeError("Yahoo returned no daily data for the stock ranking")
    if path.exists():
        # Freshly downloaded rows win; symbols are replaced as a whole where they overlap.
        old = pd.read_parquet(path)
        new = pd.concat([old, new], ignore_index=True).drop_duplicates(["symbol", "date"], keep="last")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    new.to_parquet(tmp)
    tmp.replace(path)
    return int(new["symbol"].nunique())


def screen_is_fresh(cfg: dict, today: date) -> bool:
    """True when the ranking data reaches the last trading days before this week."""
    path = resolve_path(cfg, "data", "daily_screen")
    if not path.exists():
        return False
    last = _read_screen(str(path), path.stat().st_mtime_ns)["date"].max()
    return last >= _monday(today) - timedelta(days=4)


@lru_cache(maxsize=2)
def _read_screen(path: str, mtime_ns: int) -> pd.DataFrame:
    df = pd.read_parquet(path).sort_values(["symbol", "date"])
    df["dollars"] = df["close"] * df["volume"]
    return df


def rank_by_dollar_volume(screen: pd.DataFrame, asof: date, lookback_days: int, n: int) -> list[str]:
    """Top N by mean dollar volume over the `lookback_days` sessions strictly before `asof`."""
    hist = screen[(screen["date"] < asof) & (screen["date"] >= asof - timedelta(days=3 * lookback_days))]
    g = hist.groupby("symbol").tail(lookback_days).groupby("symbol")
    score = g["dollars"].mean()
    usable = (g.size() == lookback_days) & (g["date"].max() >= asof - timedelta(days=7))
    return score[usable].sort_values(ascending=False).head(n).index.tolist()


def equity_top(cfg: dict, day: date) -> list[str]:
    """Stocks tradeable in the week of `day`, most liquid first, from data before that week."""
    eq = cfg["equities"]
    if not eq["enabled"]:
        return []
    path = resolve_path(cfg, "data", "daily_screen")
    if not path.exists():
        log.error("No ranking data (%s): stocks are not traded. Run scripts/accumulate_data.py", path)
        return []
    return _top_cached(str(path), path.stat().st_mtime_ns, _monday(day), eq["dollar_volume_lookback_days"], eq["top_n"])


@lru_cache(maxsize=512)
def _top_cached(path: str, mtime_ns: int, week: date, lookback: int, n: int) -> list[str]:
    return rank_by_dollar_volume(_read_screen(path, mtime_ns), week, lookback, n)


def futures_symbols(cfg: dict[str, Any]) -> list[str]:
    return list(cfg["futures_priority"])


def scan_symbols(cfg: dict, day: date, *, only_with_local_data: bool = False) -> list[str]:
    """Futures in priority order, then the week's stocks by dollar volume."""
    out = futures_symbols(cfg) + equity_top(cfg, day)
    return [s for s in out if candle_path(s, "5m_rth", cfg).exists()] if only_with_local_data else out
