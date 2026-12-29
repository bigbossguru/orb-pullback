"""Shared signal/execution result types."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

Side = Literal["long", "short"]


@dataclass
class Reject:
    date: date
    stage: str
    reason: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class Setup:
    date: date
    side: Side
    impulse_time: datetime
    signal_time: datetime
    orh: float
    orl: float
    mid: float
    width: float
    entry_stop: float  # buy stop or sell stop
    stop: float
    atr: float


@dataclass
class Trade:
    date: date
    side: Side
    orh: float
    orl: float
    entry_time: datetime
    entry_price: float
    stop: float
    take: float
    exit_time: datetime
    exit_price: float
    exit_reason: str
    contracts: int
    pnl_dollars: float
    r_multiple: float
    event_source: Literal["1m", "5m"]
    marked: str = ""
    setup: Setup | None = None
