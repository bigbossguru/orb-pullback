"""Macro calendar (config CSV, federalreserve.gov and bls.gov) and earnings dates (yfinance, cached)."""

from __future__ import annotations

import logging
from collections.abc import Collection
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path

import pandas as pd

from orb_pullback.atomic_io import atomic_write_text
from orb_pullback.config import resolve_path

log = logging.getLogger(__name__)

MACRO_TYPES = ("FOMC", "CPI", "NFP")
EARNINGS_MAX_AGE = timedelta(days=7)


@lru_cache(maxsize=8)
def _read_calendar(path: str, mtime_ns: int, size: int) -> dict[str, frozenset[date]]:
    df = pd.read_csv(path)
    kind = df["event_type"].astype(str).str.upper().str.strip()
    days = pd.to_datetime(df["date"]).dt.date
    return {k: frozenset(days[kind == k]) for k in kind.unique()}


def load_calendar(cfg: dict) -> dict[str, frozenset[date]]:
    """Dates by event type. A missing file is an error: silently trading through news is worse."""
    path = resolve_path(cfg, "data", "calendar_csv")
    if not path.exists():
        raise FileNotFoundError(f"Нет календаря новостей: {path}")
    st = path.stat()
    return _read_calendar(str(path), st.st_mtime_ns, st.st_size)


def is_macro_news_day(d: date, cfg: dict) -> bool:
    cal = load_calendar(cfg)
    return any(d in cal.get(k, ()) for k in MACRO_TYPES)


def short_session_dates(cfg: dict) -> frozenset[date]:
    """Empty without a calendar: a short day also fails the bar count, and open orders must be managed."""
    try:
        return load_calendar(cfg).get("SHORT_SESSION", frozenset())
    except FileNotFoundError:
        return frozenset()


def calendar_problem(cfg: dict, today: date) -> str:
    """"" when every event type is scheduled at least once from today on, else what is missing."""
    try:
        cal = load_calendar(cfg)
    except FileNotFoundError as exc:
        return str(exc)
    missing = [k for k in MACRO_TYPES if not any(d >= today for d in cal.get(k, ()))]
    return f"В календаре нет будущих дат: {', '.join(missing)}" if missing else ""


# --- earnings ---------------------------------------------------------------


def _read_earnings(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=["symbol", "ts", "fetched_at"])
    return pd.read_csv(path, dtype=str)


def refresh_earnings(symbols: Collection[str], cfg: dict) -> list[str]:
    """Update cached dates older than a week. Returns symbols that still have no dates."""
    import yfinance as yf

    path = resolve_path(cfg, "data", "earnings_cache")
    df = _read_earnings(path)
    now = pd.Timestamp.now(tz="UTC")
    fetched = pd.to_datetime(df.groupby("symbol")["fetched_at"].max(), utc=True)
    due = [s for s in symbols if s not in fetched.index or now - fetched[s] > EARNINGS_MAX_AGE]
    for i, s in enumerate(due, 1):
        try:
            got = yf.Ticker(cfg["instruments"][s]["yahoo_ticker"]).get_earnings_dates(limit=12)
        except Exception as exc:
            log.warning("earnings %s: %s", s, exc)
            continue
        if got is None or got.empty:
            log.warning("earnings %s: Yahoo has no dates", s)
            continue
        new = pd.DataFrame({"symbol": s, "ts": [t.isoformat() for t in got.index], "fetched_at": now.isoformat()})
        df = pd.concat([df[df["symbol"] != s], new], ignore_index=True)
        if i % 20 == 0:
            atomic_write_text(path, df.to_csv(index=False))
    if due:
        atomic_write_text(path, df.to_csv(index=False))
    return [s for s in symbols if s not in set(df["symbol"])]


@lru_cache(maxsize=8)
def _earnings_by_symbol(path: str, mtime_ns: int) -> dict[str, list[datetime]]:
    df = _read_earnings(Path(path))
    return {s: sorted(datetime.fromisoformat(t) for t in g["ts"]) for s, g in df.groupby("symbol")}


def earnings_block(symbol: str, d: date, sessions: Collection[date], cfg: dict) -> str:
    """Reject reason or "". After-close reports block the next session, all others their own day.

    A report without a time of day (midnight) blocks both. No report known within about a
    quarter of `d` means the date is unknown, which is said openly instead of being guessed.
    """
    path = resolve_path(cfg, "data", "earnings_cache")
    dates = _earnings_by_symbol(str(path), path.stat().st_mtime_ns).get(symbol, []) if path.exists() else []
    if not any(abs((t.date() - d).days) <= 100 for t in dates):
        return "earnings_unknown"
    for t in dates:
        own_day = t.time() < time(16, 0)
        next_day = t.time() >= time(16, 0) or t.time() == time(0, 0)
        if own_day and t.date() == d:
            return "earnings_day"
        if next_day and t.date() < d and not any(t.date() < s < d for s in sessions) and (d - t.date()).days <= 7:
            return "earnings_day"
    return ""
