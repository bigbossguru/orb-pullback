"""File loaders for dashboard pages. Candles are cached until the file changes."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from orb_pullback.data.session import ensure_et_index, on_grid
from orb_pullback.data.store import candle_path


def load_journal(path: Path) -> pd.DataFrame:
    """Trades or rejects. A file without the key columns is reported, not half-shown."""
    df = load_csv(path)
    missing = {"date", "symbol", "profile_id"} - set(df.columns)
    if len(df.columns) and missing:
        st.error(f"{path.name}: нет столбцов {', '.join(sorted(missing))}. Пересчитайте бэктест.")
        return pd.DataFrame()
    return df


def load_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, dtype={"profile_id": str})
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    except Exception as exc:
        st.error(f"Не удалось прочитать {path.name}: {exc}")
        return pd.DataFrame()


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        st.error(f"Не удалось прочитать {path.name}: {exc}")
        return {}


@st.cache_data(max_entries=300, show_spinner=False)
def _read_bars(path: str, mtime_ns: int) -> pd.DataFrame:
    return on_grid(ensure_et_index(pd.read_parquet(path)), int(Path(path).name[0]))


def bars(cfg: dict, symbol: str, kind: str = "5m_rth") -> pd.DataFrame:
    path = candle_path(symbol, kind, cfg)
    if not path.exists():
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    return _read_bars(str(path), path.stat().st_mtime_ns)


@st.cache_data(ttl=300, show_spinner=False)
def symbols_with_bars(candles_dir: str) -> set[str]:
    """One directory scan: per-symbol checks cost over a second on a Docker bind mount."""
    return {p.parent.name for p in Path(candles_dir).glob("*/5m_rth.parquet")}


def day_slice(df: pd.DataFrame, day) -> pd.DataFrame:
    return df[df.index.date == day] if not df.empty else df


def quote(df: pd.DataFrame, day) -> dict | None:
    """Session OHLCV plus change versus the previous session close."""
    if df.empty:
        return None
    cur, prev = day_slice(df, day), df[df.index.date < day]
    if cur.empty:
        return None
    last = float(cur["close"].iloc[-1])
    prev_close = float(prev["close"].iloc[-1]) if not prev.empty else None
    return {
        "last": last,
        "chg": last - prev_close if prev_close else None,
        "chg_pct": last / prev_close - 1 if prev_close else None,
        "open": float(cur["open"].iloc[0]),
        "high": float(cur["high"].max()),
        "low": float(cur["low"].min()),
        "volume": float(cur["volume"].sum()),
        "bar": cur.index[-1],
    }
