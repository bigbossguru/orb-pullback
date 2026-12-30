"""Yahoo Finance market data loader (sole market data source)."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf

from orb_pullback.config import load_config
from orb_pullback.data.session import ET, ensure_et_index, is_interval_aligned


def _empty_ohlcv() -> pd.DataFrame:
    idx = pd.DatetimeIndex([], tz=ET)
    return pd.DataFrame(
        {"open": [], "high": [], "low": [], "close": [], "volume": []},
        index=idx,
    )


_tz_cache_dir: str | None = None


def _setup_cache() -> Path:
    """yfinance ignores YF_CACHE_DIR by itself; point its cache there explicitly."""
    global _tz_cache_dir
    cache = Path(os.environ.get("YF_CACHE_DIR") or load_config()["data"]["yfinance_cache_dir"])
    cache.mkdir(parents=True, exist_ok=True)
    os.environ["YF_CACHE_DIR"] = str(cache)
    setter = getattr(yf, "set_tz_cache_location", None)
    # Setting the location closes yfinance's cache DB, so only do it on change.
    if setter is not None and _tz_cache_dir != str(cache):
        setter(str(cache))
        _tz_cache_dir = str(cache)
    return cache


def _normalize(df: pd.DataFrame, interval_minutes: int) -> pd.DataFrame:
    if df is None or df.empty:
        return _empty_ohlcv()
    out = df.copy()
    out.columns = [str(c).lower() for c in out.columns]
    rename = {}
    for c in out.columns:
        if c.startswith("open"):
            rename[c] = "open"
        elif c.startswith("high"):
            rename[c] = "high"
        elif c.startswith("low"):
            rename[c] = "low"
        elif c.startswith("close") and "adj" not in c:
            rename[c] = "close"
        elif c.startswith("volume"):
            rename[c] = "volume"
    out = out.rename(columns=rename)
    keep = [c for c in ["open", "high", "low", "close", "volume"] if c in out.columns]
    out = out[keep]
    try:
        out = ensure_et_index(out)
    except TypeError:
        return _empty_ohlcv()
    out = out[[is_interval_aligned(ts, interval_minutes) for ts in out.index]]
    if len(out):
        now = datetime.now(tz=ET)
        last = out.index[-1]
        bar_end = last + timedelta(minutes=interval_minutes)
        if now < bar_end:
            out = out.iloc[:-1]
    out = out[~out.index.duplicated(keep="last")].sort_index()
    if out.empty:
        return _empty_ohlcv()
    return out.astype(
        {"open": float, "high": float, "low": float, "close": float, "volume": float},
        errors="ignore",
    )


def _chunk_ranges(start: date, end: date, max_days: int) -> list[tuple[date, date]]:
    ranges: list[tuple[date, date]] = []
    cur = start
    while cur <= end:
        chunk_end = min(cur + timedelta(days=max_days - 1), end)
        ranges.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)
    return ranges


def fetch_history(
    ticker: str,
    interval: str,
    start: date | None = None,
    end: date | None = None,
    *,
    period: str | None = None,
) -> pd.DataFrame:
    """Fetch OHLCV from yfinance. interval: '1m' or '5m'."""
    _setup_cache()
    minutes = 1 if interval == "1m" else 5
    t = yf.Ticker(ticker)

    if period and interval == "5m":
        raw = t.history(period=period, interval=interval, auto_adjust=False, prepost=False)
        return _normalize(raw, minutes)

    if start is None or end is None:
        raise ValueError("start and end required unless period is set for 5m")

    max_days = 8 if interval == "1m" else 59
    frames: list[pd.DataFrame] = []
    for a, b in _chunk_ranges(start, end, max_days):
        try:
            raw = t.history(
                start=a.isoformat(),
                end=(b + timedelta(days=1)).isoformat(),
                interval=interval,
                auto_adjust=False,
                prepost=False,
            )
        except Exception:
            continue
        part = _normalize(raw, minutes)
        if not part.empty:
            frames.append(part)
    if not frames:
        return _empty_ohlcv()
    out = pd.concat(frames).sort_index()
    out = out[~out.index.duplicated(keep="last")]
    out = out[(out.index.date >= start) & (out.index.date <= end)]
    return out if not out.empty else _empty_ohlcv()


def fetch_instrument_bars(instrument: str, interval: str, start: date, end: date) -> pd.DataFrame:
    cfg = load_config()
    ticker = cfg["instruments"][instrument]["yahoo_ticker"]
    today = datetime.now(tz=ET).date()
    if interval == "5m":
        df = fetch_history(ticker, "5m", period="60d")
        if df.empty:
            return df
        return df[(df.index.date >= start) & (df.index.date <= end)]
    if interval == "1m":
        start_1m = max(start, today - timedelta(days=29))
        return fetch_history(ticker, "1m", start=start_1m, end=end)
    return fetch_history(ticker, interval, start=start, end=end)
