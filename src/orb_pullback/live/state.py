"""Persistent live paper state (atomic JSON)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from orb_pullback.atomic_io import atomic_write_json
from orb_pullback.config import load_config

Phase = Literal["idle", "setup", "order", "position", "day_done"]


@dataclass
class LiveState:
    instrument: str = "MNQ"
    session_date: str | None = None
    phase: Phase = "idle"
    setup: dict[str, Any] | None = None
    order: dict[str, Any] | None = None
    position: dict[str, Any] | None = None
    trades_today: list[dict[str, Any]] = field(default_factory=list)
    day_pnl_r: float = 0.0
    trades_count: int = 0
    won_today: bool = False
    last_closed_5m: str | None = None
    last_bar_1m: str | None = None
    data_status: str = "starting"
    message: str = ""
    gap_block_entries: bool = False
    # Sticks for the session after stale feed or grid hole (§8.3); not cleared by bar resume alone.
    outage_latch: bool = False
    # When the latch first fired, and the signal time from which entries are refused.
    outage_latch_since: str | None = None
    outage_entry_cutover: str | None = None
    # Consecutive stale polls; the latch needs several so one bad response doesn't fire it.
    stale_poll_streak: int = 0
    marked_for_review: list[str] = field(default_factory=list)
    live_vs_recalc_diffs: list[dict[str, Any]] = field(default_factory=list)
    last_candle_topup: str | None = None
    updated_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LiveState:
        known = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


def state_path() -> Path:
    cfg = load_config()
    return Path(cfg["paths"]["state_dir"]) / "live_state.json"


def heartbeat_path() -> Path:
    cfg = load_config()
    return Path(cfg["paths"]["state_dir"]) / "live_heartbeat.json"


def load_state() -> LiveState:
    path = state_path()
    if not path.exists():
        cfg = load_config()
        return LiveState(instrument=cfg["live"]["instrument"])
    return LiveState.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_state(state: LiveState) -> None:
    from datetime import timezone

    state.updated_at = datetime.now(timezone.utc).isoformat()
    atomic_write_json(state_path(), state.to_dict())


def save_heartbeat(payload: dict[str, Any]) -> None:
    atomic_write_json(heartbeat_path(), payload)


def forward_lock_path() -> Path:
    cfg = load_config()
    return Path(cfg["paths"]["state_dir"]) / "forward_lock.json"


def is_day_locked(d: date) -> bool:
    path = forward_lock_path()
    if not path.exists():
        return False
    data = json.loads(path.read_text(encoding="utf-8"))
    return d.isoformat() in data.get("locked_days", [])


def lock_forward_day(d: date, note: str = "") -> None:
    path = forward_lock_path()
    data: dict[str, Any] = {"locked_days": [], "notes": {}}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    days = set(data.get("locked_days", []))
    days.add(d.isoformat())
    data["locked_days"] = sorted(days)
    data.setdefault("notes", {})[d.isoformat()] = note
    atomic_write_json(path, data)
