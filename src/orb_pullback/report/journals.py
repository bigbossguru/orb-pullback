"""CSV journals for trades and rejects."""

from __future__ import annotations

import csv
from pathlib import Path

from orb_pullback.atomic_io import atomic_write_text
from orb_pullback.signals.types import Reject, Trade


TRADE_FIELDS = [
    "date",
    "side",
    "orh",
    "orl",
    "entry_time",
    "entry_price",
    "stop",
    "take",
    "exit_time",
    "exit_price",
    "exit_reason",
    "contracts",
    "pnl_dollars",
    "r_multiple",
    "event_source",
    "instrument",
    "sample",
    "marked",
]


def write_trades(path: Path, trades: list[Trade], instrument: str, sample: str = "history") -> None:
    lines: list[dict] = []
    for t in trades:
        lines.append(
            {
                "date": t.date.isoformat(),
                "side": t.side,
                "orh": t.orh,
                "orl": t.orl,
                "entry_time": t.entry_time.isoformat(),
                "entry_price": t.entry_price,
                "stop": t.stop,
                "take": t.take,
                "exit_time": t.exit_time.isoformat(),
                "exit_price": t.exit_price,
                "exit_reason": t.exit_reason,
                "contracts": t.contracts,
                "pnl_dollars": t.pnl_dollars,
                "r_multiple": t.r_multiple,
                "event_source": t.event_source,
                "instrument": instrument,
                "sample": sample,
                "marked": t.marked,
            }
        )
    buf = _csv_string(TRADE_FIELDS, lines)
    atomic_write_text(path, buf)


def write_rejects(path: Path, rejects: list[Reject], instrument: str, *, append: bool = False) -> None:
    fields = ["date", "stage", "reason", "detail", "instrument"]
    lines = [
        {
            "date": r.date.isoformat(),
            "stage": r.stage,
            "reason": r.reason,
            "detail": str(r.detail),
            "instrument": instrument,
        }
        for r in rejects
    ]
    if append and path.exists() and lines:
        import pandas as pd

        old_df = pd.read_csv(path)
        old_df = old_df.dropna(how="all")
        old = old_df.to_dict(orient="records")
        lines = old + lines
    # Crash-safe: append-before-lock can retry — keep first occurrence of each key.
    seen: set[tuple[str, str, str, str, str]] = set()
    uniq: list[dict] = []
    for row in lines:
        key = (
            str(row.get("date", "")),
            str(row.get("stage", "")),
            str(row.get("reason", "")),
            str(row.get("detail", "")),
            str(row.get("instrument", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        uniq.append(row)
    atomic_write_text(path, _csv_string(fields, uniq))


def _csv_string(fields: list[str], rows: list[dict]) -> str:
    from io import StringIO

    sio = StringIO()
    # Force LF so Windows hosts don't create blank rows on pandas round-trip.
    w = csv.DictWriter(sio, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    for row in rows:
        w.writerow(row)
    return sio.getvalue()
