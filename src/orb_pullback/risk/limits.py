"""The day's book of orders and the limits of spec 6.3.

One implementation for the strategy statistics, the account simulation, live paper and the
post-session recalculation. Nothing is counted incrementally: every limit is derived from the
orders as they stood at the moment of the decision, so a result cannot be used before it is
known and a restart cannot lose a counter.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import pandas as pd

from orb_pullback.config import is_futures
from orb_pullback.execution.simulator import SimResult
from orb_pullback.risk.sizing import size_units
from orb_pullback.signals.types import Signal


@dataclass
class Order:
    signal: Signal
    units: int
    result: SimResult = field(default_factory=lambda: SimResult("working"))
    note: str = ""

    def closed_by(self, moment: pd.Timestamp) -> bool:
        return self.result.final and pd.Timestamp(self.result.end_ts) < moment


class Book:
    """Orders of one session. mode: `strategy` (each symbol alone) or `account` (shared equity)."""

    def __init__(self, cfg: dict, mode: str, equity: float, orders: list[Order] | None = None):
        self.cfg, self.mode, self.start_equity = cfg, mode, float(equity)
        self.orders: list[Order] = orders if orders is not None else []
        self.step = pd.Timedelta(minutes=int(cfg["session"]["bar_minutes"]))

    def group(self, symbol: str) -> str:
        if self.mode == "strategy":
            return symbol
        return "futures" if is_futures(self.cfg, symbol) else "equities"

    def max_open(self, group: str) -> int:
        if self.mode == "strategy":
            return 1
        return int(self.cfg["limits"]["max_futures_positions" if group == "futures" else "max_equity_positions"])

    def usage(self, group: str, moment: pd.Timestamp) -> dict:
        orders = [o for o in self.orders if self.group(o.signal.symbol) == group]
        done = [o.result.trade for o in orders if o.closed_by(moment) and o.result.trade]
        return {
            "trades": len(done),
            "won": any(t.r_multiple > 0 for t in done),
            "open": sum(not o.closed_by(moment) for o in orders),
        }

    def equity_at(self, moment: pd.Timestamp) -> float:
        return self.start_equity + sum(
            o.result.trade.pnl_dollars for o in self.orders if o.closed_by(moment) and o.result.trade
        )

    @property
    def final_equity(self) -> float:
        return self.start_equity + sum(o.result.trade.pnl_dollars for o in self.orders if o.result.trade)

    def block_reason(self, group: str, moment: pd.Timestamp) -> str:
        used, lim = self.usage(group, moment), self.cfg["limits"]
        if lim["stop_after_winning_trade"] and used["won"]:
            return "stop_after_winning_trade"
        # A live order may still become a trade, so it already takes one of the day's slots.
        if used["trades"] + used["open"] >= int(lim["max_trades_per_day"]):
            return "max_trades_per_day"
        if used["open"] >= self.max_open(group):
            return "max_futures_positions" if group == "futures" else "max_equity_positions"
        return ""

    def offer(self, sig: Signal, run: Callable[[Signal, int], SimResult]) -> str:
        """Place the order if allowed. Returns the reject reason, or "" when placed."""
        moment = pd.Timestamp(sig.signal_ts) + self.step  # known when the signal bar closes
        for o in self.orders:
            if o.signal.symbol != sig.symbol:
                continue
            # After a cancel or a trade only an impulse that starts later counts as fresh.
            if not o.closed_by(moment) or pd.Timestamp(sig.impulse_ts) <= pd.Timestamp(o.result.end_ts):
                return "impulse_not_fresh"
        reason = self.block_reason(self.group(sig.symbol), moment)
        if reason:
            return reason
        exposure = sum(
            o.units * o.signal.entry_stop
            for o in self.orders
            if not o.closed_by(moment) and not is_futures(self.cfg, o.signal.symbol)
        )
        units = size_units(
            mode=self.mode,
            equity=self.equity_at(moment),
            entry_stop=sig.entry_stop,
            stop=sig.stop_price,
            symbol=sig.symbol,
            cfg=self.cfg,
            open_notional=exposure,
        )
        if units <= 0:
            return "size_zero_skip"
        self.orders.append(Order(sig, units, run(sig, units)))
        return ""


def prioritize_signals(signals: list[Signal], cfg: dict, equity_rank: list[str] | None = None) -> list[Signal]:
    """Chronological; ties: futures in configured order, then equities by dollar volume."""
    order = list(cfg["futures_priority"]) + list(equity_rank or [])
    rank = {s: i for i, s in enumerate(order)}
    return sorted(
        signals,
        key=lambda s: (s.signal_ts, not is_futures(cfg, s.symbol), rank.get(s.symbol, len(rank)), s.symbol, s.impulse_ts),
    )
