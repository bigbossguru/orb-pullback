from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

_SESSION_ANNOTATION_SAMPLES = ("live", "forward", "history")


def summarize_order(order: dict | None, *, in_position: bool = False) -> str:
    if not order:
        if in_position:
            return "none · in position"
        return "none · waiting impulse"
    side = str(order.get("side") or "").lower() or "?"
    status = str(order.get("status") or order.get("state") or "open")
    bits = [side, status]
    if order.get("entry_stop") is not None:
        bits.append(f"E{order['entry_stop']}")
    if order.get("limit") is not None:
        bits.append(f"L{order['limit']}")
    if order.get("stop") is not None:
        bits.append(f"S{order['stop']}")
    return " · ".join(str(b) for b in bits)


def pick_live_chart_day(
    session_day: date | None, saved_dates: list[date]
) -> tuple[date | None, bool]:
    """Prefer the heartbeat session when 5m bars exist. Fallback is the latest saved day."""
    if session_day is not None and session_day in saved_dates:
        return session_day, False
    if saved_dates:
        return saved_dates[-1], True
    return None, False


def select_session_day_annotation(
    session_day: date | None,
    loader: Callable[[str, date], dict | None],
) -> dict | None:
    """Annotation for the live session day only.

    Tries samples live, then forward, then history. A chart fallback day is never
    queried. Missing session date or annotation returns None.
    """
    if session_day is None:
        return None
    for sample in _SESSION_ANNOTATION_SAMPLES:
        ann = loader(sample, session_day)
        if ann:
            return ann
    return None


def live_chart_caption(plotted: date, session_day: date | None, *, fallback: bool) -> str:
    shown = plotted.isoformat()
    if not fallback:
        return f"Chart {shown}"
    if session_day is None:
        session_label = "session date missing"
    else:
        session_label = session_day.isoformat()
    return f"Chart {shown} — fallback, not the live session day ({session_label})"


def summarize_position(pos: dict | None) -> str:
    if not pos:
        return "FLAT"
    side = str(pos.get("side") or "").upper() or "OPEN"
    return side


def format_last_bar(value: object) -> str:
    """Compact last-bar label for KPI tiles (avoids ISO overflow)."""
    if value is None or value == "" or value == "—":
        return "—"
    text = str(value).strip()
    if "T" in text:
        time_part = text.split("T", 1)[1]
        if len(time_part) >= 5 and time_part[2] == ":":
            return time_part[:5]
    if len(text) > 12:
        return text[-8:]
    return text


def review_row(item: dict[str, Any]) -> dict[str, str]:
    side_raw = str(item.get("side") or "").lower()
    if side_raw.startswith("l"):
        side_kind, side_label = "long", "LONG"
    elif side_raw.startswith("s"):
        side_kind, side_label = "short", "SHORT"
    else:
        side_kind, side_label = "none", "—"
    r_val = item.get("r_multiple", item.get("r"))
    if r_val is None:
        r_text = "—"
    else:
        try:
            r_text = f"{float(r_val):+.2f}R"
        except (TypeError, ValueError):
            r_text = str(r_val)
    note = str(item.get("detail") or item.get("note") or item.get("reason") or "")
    exit_text = str(item.get("exit_reason") or item.get("kind") or "")
    return {
        "date": str(item.get("date") or ""),
        "side_label": side_label,
        "side_kind": side_kind,
        "r_text": r_text,
        "note": note,
        "exit_text": exit_text,
    }
