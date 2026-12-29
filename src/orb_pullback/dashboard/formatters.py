from __future__ import annotations

from typing import Any


def summarize_order(order: dict | None) -> str:
    if not order:
        return "none · waiting impulse"
    side = str(order.get("side") or "").lower() or "?"
    status = str(order.get("status") or order.get("state") or "open")
    bits = [side, status]
    if order.get("limit") is not None:
        bits.append(f"L{order['limit']}")
    if order.get("stop") is not None:
        bits.append(f"S{order['stop']}")
    return " · ".join(str(b) for b in bits)


def summarize_position(pos: dict | None) -> str:
    if not pos:
        return "FLAT"
    side = str(pos.get("side") or "").upper() or "OPEN"
    return side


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
