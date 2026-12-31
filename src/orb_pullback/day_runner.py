"""Prepared candles of a symbol and one trading day: signals -> book. Shared by backtest and live."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from orb_pullback.config import is_futures
from orb_pullback.data.calendars import short_session_dates
from orb_pullback.data.loader import build_daily_from_rth_5m
from orb_pullback.data.roll import is_roll_blackout
from orb_pullback.data.session import ensure_et_index, session_problem
from orb_pullback.data.store import load_bars
from orb_pullback.execution.simulator import SimResult, simulate
from orb_pullback.risk.limits import Book, prioritize_signals
from orb_pullback.signals.engine import generate_signals_for_day
from orb_pullback.signals.types import Reject, Signal


@dataclass
class SymbolData:
    """`complete`: full regular sessions (ATR). `eligible`: complete and outside the roll window (volumes)."""

    symbol: str
    by_date: dict[date, pd.DataFrame]
    problems: dict[date, str]
    complete: set[date]
    eligible: set[date]
    daily: pd.DataFrame
    bars_5_eth: pd.DataFrame
    bars_1: dict[date, pd.DataFrame]

    def trade_days(self, cfg: dict) -> list[date]:
        """Every session after the warm-up, including unusable ones: the engine reports why."""
        warm = int(cfg["warmup"]["eligible_sessions"])
        full = sorted(self.complete)
        return [d for d in sorted(self.by_date) if d > full[warm - 1]] if len(full) >= warm else []

    def signals(self, day: date, cfg: dict, profile_id: str) -> tuple[list[Signal], list[Reject]]:
        return generate_signals_for_day(
            self.symbol, day, self.by_date[day], self.bars_5_eth, self.daily, self.by_date, self.eligible, cfg, profile_id
        )

    def run(self, sig: Signal, units: int, cfg: dict) -> SimResult:
        return simulate(sig, self.by_date[sig.date], self.bars_1.get(sig.date), cfg, units)


def _by_date(bars: pd.DataFrame) -> dict[date, pd.DataFrame]:
    return {d: g for d, g in bars.groupby(bars.index.date)} if not bars.empty else {}


def prepare(
    symbol: str,
    bars_5: pd.DataFrame,
    bars_5_eth: pd.DataFrame,
    bars_1: pd.DataFrame,
    cfg: dict,
    *,
    running_day: date | None = None,
) -> SymbolData:
    """`running_day` (live) is judged on the bars due so far; pass closed bars only."""
    by_date = _by_date(ensure_et_index(bars_5))
    short = short_session_dates(cfg)
    problems = {}
    for d, g in by_date.items():
        problem = "short_session" if d in short else session_problem(g, cfg, running=d == running_day)
        if problem:
            problems[d] = problem
    complete = {d for d in by_date if d not in problems}
    futures = is_futures(cfg, symbol)
    return SymbolData(
        symbol=symbol,
        by_date=by_date,
        problems=problems,
        complete=complete,
        eligible={d for d in complete if not (futures and is_roll_blackout(d))},
        daily=build_daily_from_rth_5m(pd.concat([by_date[d] for d in sorted(complete)])) if complete else pd.DataFrame(),
        bars_5_eth=bars_5_eth,
        bars_1=_by_date(ensure_et_index(bars_1)) if not bars_1.empty else {},
    )


def load_symbol(symbol: str, cfg: dict) -> SymbolData:
    return prepare(symbol, *(load_bars(symbol, k, cfg=cfg) for k in ("5m_rth", "5m_eth", "1m_rth")), cfg)


def run_book(
    signals: list[Signal],
    data: dict[str, SymbolData],
    cfg: dict,
    *,
    mode: str,
    equity: float,
    equity_rank: list[str] | None = None,
) -> tuple[Book, list[Reject]]:
    """Feed one day's signals through the limits in the order they became known."""
    book, rejects, seen = Book(cfg, mode, equity), [], set()
    for sig in prioritize_signals(signals, cfg, equity_rank):
        reason = book.offer(sig, lambda s, n: data[s.symbol].run(s, n, cfg))
        key = (sig.symbol, sig.side, sig.signal_ts, reason)
        if reason and key not in seen:
            stage = "risk" if reason == "size_zero_skip" else "limits"
            rejects.append(Reject(sig.date, sig.symbol, reason, stage, side=sig.side))
        seen.add(key)
    for o in book.orders:
        if o.result.status == "cancelled":
            rejects.append(Reject(o.signal.date, o.signal.symbol, "order_not_filled_or_cancelled", "execution", side=o.signal.side))
        elif not o.result.final:
            rejects.append(Reject(o.signal.date, o.signal.symbol, "exit_not_observed", "execution", side=o.signal.side))
    return book, rejects
