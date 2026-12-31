"""Yahoo Finance loader (sole market data source), batched."""

from __future__ import annotations

import logging

import pandas as pd
import yfinance as yf

from orb_pullback.config import is_futures
from orb_pullback.data.session import ET, ensure_et_index, on_grid

log = logging.getLogger(__name__)

COLS = ["open", "high", "low", "close", "volume"]


class RateLimited(RuntimeError):
    """Yahoo refused the request; the caller must slow down."""


def _download(tickers: list[str], **kwargs) -> pd.DataFrame:
    yf.shared._ERRORS.clear()
    raw = yf.download(tickers, group_by="ticker", progress=False, threads=8, **kwargs)
    errors = " ".join(str(e) for e in yf.shared._ERRORS.values())
    if "RateLimit" in errors or "Too Many Requests" in errors:
        raise RateLimited(errors[:200])
    return raw


def _one(raw: pd.DataFrame, ticker: str) -> pd.DataFrame:
    if raw is None or raw.empty or ticker not in raw.columns.get_level_values(0):
        return pd.DataFrame(columns=COLS)
    df = raw[ticker].rename(columns=str.lower)
    return df[COLS].dropna(subset=["open", "high", "low", "close"])  # a batch shares one index


def fetch_intraday(symbols: list[str], minutes: int, period: str, cfg: dict) -> dict[str, pd.DataFrame]:
    """Regular and extended-hours candles by symbol. Symbols without data map to an empty frame.

    Futures come as Yahoo quotes them (not back-adjusted); stocks are split-adjusted.
    """
    out: dict[str, pd.DataFrame] = {}
    for futures in (True, False):
        group = {s: cfg["instruments"][s]["yahoo_ticker"] for s in symbols if is_futures(cfg, s) == futures}
        if not group:
            continue
        raw = _download(list(group.values()), interval=f"{minutes}m", period=period, prepost=True, auto_adjust=not futures)
        for s, ticker in group.items():
            df = _one(raw, ticker)
            out[s] = on_grid(ensure_et_index(df), minutes) if not df.empty else df
    return out


def fetch_daily(tickers: list[str], period: str = "6mo") -> pd.DataFrame:
    """Long table (date, symbol, close, volume) used only to rank stocks by dollar volume."""
    parts = []
    for i in range(0, len(tickers), 100):
        chunk = tickers[i : i + 100]
        raw = _download(chunk, interval="1d", period=period, auto_adjust=True)
        for t in chunk:
            df = _one(raw, t)
            if not df.empty:
                parts.append(
                    pd.DataFrame({"date": df.index.date, "symbol": t, "close": df["close"].values, "volume": df["volume"].values})
                )
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["date", "symbol", "close", "volume"])


def build_daily_from_rth_5m(bars_5_rth: pd.DataFrame) -> pd.DataFrame:
    """Daily OHLCV from RTH 5m only (Yahoo daily candles are not used for ATR)."""
    df = ensure_et_index(bars_5_rth)
    out = df.groupby(df.index.date).agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    out.index = pd.to_datetime(out.index).tz_localize(ET)
    return out
