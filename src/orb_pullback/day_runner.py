"""Shared single-day runner used by backtest, live, and post-session recalc."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any

import pandas as pd

from orb_pullback.config import load_config
from orb_pullback.execution.simulator import simulate_setup
from orb_pullback.indicators.or_levels import OpeningRange
from orb_pullback.signals.engine import DayContext, DaySignalResult, evaluate_day
from orb_pullback.signals.types import Reject, Setup, Trade


@dataclass
class DayRunResult:
    date: date
    instrument: str
    sample: str
    day_filter_passed: bool = False
    trade_allowed: bool = True
    exclude_reason: str = ""
    or_levels: OpeningRange | None = None
    impulses: list[dict[str, Any]] = field(default_factory=list)
    setups: list[Setup] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    rejects: list[Reject] = field(default_factory=list)
    atr: float | None = None

    def to_annotation(self) -> dict[str, Any]:
        """JSON-serializable day annotation for the dashboard (no strategy recompute)."""
        or_ = None
        if self.or_levels is not None:
            or_ = {
                "orh": self.or_levels.orh,
                "orl": self.or_levels.orl,
                "width": self.or_levels.width,
                "mid": self.or_levels.mid,
                "volume": self.or_levels.volume,
            }
        return {
            "date": self.date.isoformat(),
            "instrument": self.instrument,
            "sample": self.sample,
            "day_filter_passed": self.day_filter_passed,
            "trade_allowed": self.trade_allowed,
            "exclude_reason": self.exclude_reason,
            "atr": self.atr,
            "or": or_,
            "impulses": [
                {
                    "time": (i["time"].isoformat() if hasattr(i["time"], "isoformat") else str(i["time"])),
                    "side": i["side"],
                }
                for i in self.impulses
            ],
            "setups": [
                {
                    "side": s.side,
                    "impulse_time": s.impulse_time.isoformat(),
                    "signal_time": s.signal_time.isoformat(),
                    "entry_stop": s.entry_stop,
                    "stop": s.stop,
                    "orh": s.orh,
                    "orl": s.orl,
                    "mid": s.mid,
                    "width": s.width,
                }
                for s in self.setups
            ],
            "trades": [
                {
                    "side": t.side,
                    "entry_time": t.entry_time.isoformat(),
                    "exit_time": t.exit_time.isoformat(),
                    "entry_price": t.entry_price,
                    "exit_price": t.exit_price,
                    "stop": t.stop,
                    "take": t.take,
                    "exit_reason": t.exit_reason,
                    "r_multiple": t.r_multiple,
                    "pnl_dollars": t.pnl_dollars,
                    "event_source": t.event_source,
                    "marked": t.marked,
                }
                for t in self.trades
            ],
            "rejects": [
                {"stage": r.stage, "reason": r.reason, "detail": r.detail}
                for r in self.rejects
            ],
        }


def run_day(
    *,
    instrument: str,
    session_date: date,
    bars_5m: pd.DataFrame,
    bars_1m: pd.DataFrame | None,
    ctx: DayContext,
    sample: str = "history",
    max_trades: int | None = None,
    stop_after_win: bool | None = None,
) -> DayRunResult:
    cfg = load_config()
    inst = cfg["instruments"][instrument]
    tick = float(inst["tick_size"])
    point = float(inst["point_value"])
    commission = float(cfg["costs"]["commission_per_contract_per_side"])
    slip = int(cfg["costs"]["slippage_ticks"])
    max_trades = max_trades if max_trades is not None else int(cfg["limits"]["max_trades_per_day"])
    stop_after_win = (
        stop_after_win
        if stop_after_win is not None
        else bool(cfg["limits"]["stop_after_winning_day"])
    )

    sig = evaluate_day(bars_5m, ctx)
    out = DayRunResult(
        date=session_date,
        instrument=instrument,
        sample=sample,
        day_filter_passed=sig.day_filter_passed,
        trade_allowed=ctx.trade_allowed,
        exclude_reason=ctx.exclude_reason,
        or_levels=sig.or_levels,
        impulses=list(sig.impulses),
        setups=list(sig.setups),
        rejects=list(sig.rejects),
        atr=ctx.atr,
    )

    if not ctx.trade_allowed or not sig.day_filter_passed:
        return out

    day_trades = 0
    day_won = False
    for setup in sig.setups:
        if day_trades >= max_trades or day_won:
            break
        trade = simulate_setup(
            setup,
            bars_5m,
            bars_1m,
            tick_size=tick,
            point_value=point,
            commission_per_side=commission,
            slip_ticks=slip,
            contracts=1,
        )
        if trade is None:
            out.rejects.append(
                Reject(session_date, "order", "not_filled_or_cancelled", {"signal": str(setup.signal_time)})
            )
            continue
        out.trades.append(trade)
        day_trades += 1
        if trade.pnl_dollars > 0 and stop_after_win:
            day_won = True
    return out
