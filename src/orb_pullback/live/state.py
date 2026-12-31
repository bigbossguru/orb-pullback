"""Persistent live paper state: one record per session, everything else is derived from it."""

from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any

from orb_pullback.atomic_io import atomic_write_json
from orb_pullback.execution.simulator import SimResult
from orb_pullback.risk.limits import Order
from orb_pullback.signals.types import Signal

log = logging.getLogger(__name__)

KEEP_SESSIONS = 10


def load_state(path: Path) -> dict[str, Any]:
    """{"live_equity", "sessions": {date: {profile_id, equity_start, orders, decisions, recalculated}}}"""
    state: dict[str, Any] = {}
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            backup = path.with_suffix(".corrupt.json")
            os.replace(path, backup)
            log.error("State file is damaged; kept as %s, starting with an empty state", backup.name)
    return {
        "live_equity": state.get("live_equity"),
        "sessions": state.get("sessions", {}),
        "fetch": state.get("fetch", {}),
    }


def save_state(path: Path, state: dict[str, Any]) -> None:
    done = sorted(d for d, rec in state["sessions"].items() if rec.get("recalculated"))
    for d in done[:-KEEP_SESSIONS]:
        del state["sessions"][d]
    atomic_write_json(path, state)


def signal_to_dict(s: Signal) -> dict[str, Any]:
    out = dict(vars(s))
    for k in ("date", "impulse_ts", "signal_ts"):
        out[k] = out[k].isoformat()
    return out


def signal_from_dict(d: dict[str, Any]) -> Signal:
    return Signal(
        **{
            **d,
            "date": date.fromisoformat(d["date"]),
            "impulse_ts": datetime.fromisoformat(d["impulse_ts"]),
            "signal_ts": datetime.fromisoformat(d["signal_ts"]),
        }
    )


def order_to_dict(o: Order) -> dict[str, Any]:
    """Only the decision is stored; the outcome is replayed from candles."""
    return {"signal": signal_to_dict(o.signal), "units": o.units, "note": o.note}


def order_from_dict(d: dict[str, Any]) -> Order:
    return Order(signal_from_dict(d["signal"]), int(d["units"]), SimResult("working"), d.get("note", ""))


def signal_id(s: Signal) -> str:
    return f"{s.symbol}|{s.side}|{s.impulse_ts.isoformat()}|{s.signal_ts.isoformat()}"
