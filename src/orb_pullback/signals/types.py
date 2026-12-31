"""Signal/setup dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

Side = Literal["long", "short"]


@dataclass
class Reject:
    date: date
    symbol: str
    reason: str
    stage: str
    side: Side | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class Signal:
    date: date
    symbol: str
    side: Side
    impulse_ts: datetime
    signal_ts: datetime
    orh: float
    orl: float
    mid: float
    w: float
    stop_price: float
    entry_stop: float  # buy stop or sell stop
    profile_id: str


@dataclass
class TradeResult:
    date: date
    symbol: str
    side: Side
    orh: float
    orl: float
    mid: float
    w: float
    entry_ts: datetime
    entry_price: float
    stop_price: float
    take_price: float
    exit_ts: datetime
    exit_price: float
    exit_reason: str
    contracts: int
    pnl_dollars: float
    r_multiple: float
    profile_id: str
    commission: float = 0.0
    drawdown_warn: bool = False
    impulse_ts: datetime | None = None
    signal_ts: datetime | None = None
    fill_bars: str = ""  # timeframe that decided the event order: 1m, 5m or mixed
    note: str = ""
