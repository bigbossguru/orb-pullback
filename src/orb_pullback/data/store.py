"""Local candle storage (parquet)."""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from orb_pullback.config import resolve_path
from orb_pullback.data.session import ensure_et_index, on_grid

COLS = ["open", "high", "low", "close", "volume"]


def candle_path(symbol: str, kind: str, cfg: dict) -> Path:
    """kind: 5m_rth, 5m_eth, 1m_rth, 1m_eth."""
    return resolve_path(cfg, "data", "candles_dir") / symbol / f"{kind}.parquet"


def save_bars(symbol: str, kind: str, df: pd.DataFrame, cfg: dict) -> Path:
    path = candle_path(symbol, kind, cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    ensure_et_index(df)[COLS].to_parquet(tmp)
    os.replace(tmp, path)
    return path


def load_bars(symbol: str, kind: str, cfg: dict) -> pd.DataFrame:
    path = candle_path(symbol, kind, cfg)
    if not path.exists():
        return pd.DataFrame(columns=COLS, index=pd.DatetimeIndex([], tz="America/New_York"))
    # Files saved by earlier versions may still contain Yahoo's off-grid last quotes.
    return on_grid(ensure_et_index(pd.read_parquet(path)), int(kind[0]))


def merge_bars(existing: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """Union by time; the newer download wins."""
    if existing.empty:
        return ensure_et_index(new)
    both = pd.concat([ensure_et_index(existing), ensure_et_index(new)])
    return both[~both.index.duplicated(keep="last")].sort_index()
