"""CSV trade / reject journals."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from orb_pullback.atomic_io import atomic_write_text
from orb_pullback.signals.types import Reject, TradeResult

TRADE_COLS = [
    "date",
    "symbol",
    "side",
    "orh",
    "orl",
    "mid",
    "w",
    "entry_ts",
    "entry_price",
    "stop_price",
    "take_price",
    "exit_ts",
    "exit_price",
    "exit_reason",
    "contracts",
    "pnl_dollars",
    "r_multiple",
    "commission",
    "profile_id",
    "drawdown_warn",
    "impulse_ts",
    "signal_ts",
    "fill_bars",
    "note",
]
REJECT_COLS = ["date", "symbol", "side", "stage", "reason", "profile_id"]


def trade_to_row(t: TradeResult) -> dict:
    return {
        "date": t.date.isoformat(),
        "symbol": t.symbol,
        "side": t.side,
        "orh": t.orh,
        "orl": t.orl,
        "mid": t.mid,
        "w": t.w,
        "entry_ts": t.entry_ts.isoformat(),
        "entry_price": t.entry_price,
        "stop_price": t.stop_price,
        "take_price": t.take_price,
        "exit_ts": t.exit_ts.isoformat(),
        "exit_price": t.exit_price,
        "exit_reason": t.exit_reason,
        "contracts": t.contracts,
        "pnl_dollars": t.pnl_dollars,
        "r_multiple": t.r_multiple,
        "commission": t.commission,
        "profile_id": t.profile_id,
        "drawdown_warn": t.drawdown_warn,
        "impulse_ts": t.impulse_ts.isoformat() if t.impulse_ts else "",
        "signal_ts": t.signal_ts.isoformat() if t.signal_ts else "",
        "fill_bars": t.fill_bars,
        "note": t.note,
    }


def reject_to_row(r: Reject, profile_id: str) -> dict:
    return {
        "date": r.date.isoformat(),
        "symbol": r.symbol,
        "side": r.side or "",
        "stage": r.stage,
        "reason": r.reason,
        "profile_id": profile_id,
    }


def write_journal(path: Path, rows: list[dict] | pd.DataFrame, columns: list[str]) -> None:
    """Replace the file in one step, so a reader never sees it missing or half-written."""
    atomic_write_text(path, pd.DataFrame(rows, columns=columns).to_csv(index=False))


def read_journal(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=TRADE_COLS)
    return pd.read_csv(path, dtype={"profile_id": str})
