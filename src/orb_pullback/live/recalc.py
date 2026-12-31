"""Official paper journal: the finished session replayed from stored candles (spec 8.3).

Same code as the account simulation, with the profile and the equity the session started with.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pandas as pd

from orb_pullback.atomic_io import atomic_write_json
from orb_pullback.config import resolve_path
from orb_pullback.day_runner import SymbolData, run_book
from orb_pullback.report.journals import TRADE_COLS, read_journal, trade_to_row, write_journal
from orb_pullback.report.metrics import flag_drawdown
from orb_pullback.risk.limits import Order
from orb_pullback.signals.types import TradeResult

log = logging.getLogger(__name__)


def _key(t: TradeResult) -> tuple[str, str, str]:
    return t.symbol, t.side, t.signal_ts.isoformat()


def compare(live: list[Order], official: list[TradeResult], decisions: dict[str, str]) -> list[dict[str, Any]]:
    """What live showed versus the official journal, with the reason where it is known."""
    shown = {_key(o.result.trade): o.result.trade for o in live if o.result.trade}
    final = {_key(t): t for t in official}
    notes = []
    for k in sorted(shown.keys() | final.keys()):
        a, b = shown.get(k), final.get(k)
        row = {"symbol": k[0], "side": k[1], "signal_ts": k[2], "live_r": a and a.r_multiple, "official_r": b and b.r_multiple}
        if a and b:
            if abs(a.r_multiple - b.r_multiple) < 0.005 and a.exit_reason == b.exit_reason and a.contracts == b.contracts:
                continue
            kind, why = "changed", "Yahoo уточнил свечи после закрытия, или изменились объём позиции и порядок событий на минутных данных."
        elif a:
            kind, why = "live_only", "После уточнения свечей сигнал исчез или его остановил лимит."
        else:
            reason = next((v for s, v in decisions.items() if s.startswith(f"{k[0]}|{k[1]}|") and s.endswith(k[2])), None)
            kind = "official_only"
            why = f"Live отклонил сигнал: {reason}." if reason else "Live не видел этого сигнала: данные пришли позже или были уточнены."
        notes.append({"type": kind, **row, "explain": why})
    return notes


def post_session_recalc(
    cfg: dict,
    day: date,
    data: dict[str, SymbolData],
    record: dict[str, Any],
    live_orders: list[Order],
    equity_rank: list[str],
) -> float:
    """Write the official journal of `day`. Returns the equity after it. `cfg` is that day's profile."""
    signals = []
    for d in data.values():
        if day in d.complete and day in d.trade_days(cfg):
            signals += d.signals(day, cfg, record["profile_id"])[0]
    book, _ = run_book(signals, data, cfg, mode="account", equity=record["equity_start"], equity_rank=equity_rank)
    trades = [o.result.trade for o in book.orders if o.result.trade]

    notes = compare(live_orders, trades, record["decisions"])
    changed = {(n["symbol"], n["signal_ts"]): n["type"] for n in notes}
    review = {(o.signal.symbol, o.signal.signal_ts.isoformat()): o.note for o in live_orders if o.note}
    for t in trades:
        k = (t.symbol, t.signal_ts.isoformat())
        t.note = "; ".join(x for x in (review.get(k), changed.get(k)) if x)

    path = resolve_path(cfg, "paths", "live_trades_journal")
    old = read_journal(path)
    new = pd.DataFrame([trade_to_row(t) for t in trades], columns=TRADE_COLS)
    old = old[old["date"].astype(str) != day.isoformat()]
    merged = pd.concat([x for x in (old, new) if not x.empty], ignore_index=True) if len(old) or len(new) else new
    write_journal(path, flag_drawdown(merged, cfg), TRADE_COLS)

    atomic_write_json(
        resolve_path(cfg, "paths", "state_dir") / f"live_divergence_{day.isoformat()}.json",
        {
            "date": day.isoformat(),
            "profile_id": record["profile_id"],
            "live_count": sum(o.result.trade is not None for o in live_orders),
            "official_count": len(trades),
            "incomplete_symbols": sorted(s for s, d in data.items() if day in d.problems),
            "notes": notes,
        },
    )
    log.info("Official journal %s: %s trades, %s differences from live", day, len(trades), len(notes))
    return book.final_equity
