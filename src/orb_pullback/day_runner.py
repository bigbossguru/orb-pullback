"""Shared single-day runner used by backtest, live, and post-session recalc."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import pandas as pd

from orb_pullback.config import load_config
from orb_pullback.execution.simulator import simulate_setup
from orb_pullback.indicators.or_levels import OpeningRange
from orb_pullback.signals.engine import DayContext, find_next_setup, prepare_day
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
    open_position: Trade | None = None
    # Working order still active at end of available bars (live / cancelled mid-poll).
    working_order: Setup | None = None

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
            "open_position": (
                {
                    "side": self.open_position.side,
                    "entry_time": self.open_position.entry_time.isoformat(),
                    "entry_price": self.open_position.entry_price,
                    "stop": self.open_position.stop,
                    "take": self.open_position.take,
                    "marked": self.open_position.marked,
                }
                if self.open_position is not None
                else None
            ),
        }


def _as_ts(ts: datetime | pd.Timestamp, idx: pd.DatetimeIndex) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    if t.tzinfo is None and idx.tz is not None:
        t = t.tz_localize(idx.tz)
    elif t.tzinfo is not None and idx.tz is not None:
        t = t.tz_convert(idx.tz)
    return t


def _bar_index_at_or_after(bars: pd.DataFrame, ts: datetime | pd.Timestamp) -> int:
    t = _as_ts(ts, bars.index)
    pos = bars.index.searchsorted(t, side="right")
    return int(pos)


def _gap_blocks_entry(first_gap: datetime | None, decision_ts: datetime, idx: pd.DatetimeIndex) -> bool:
    """§3.2: if a candle was missing before the entry decision, no new entries."""
    if first_gap is None:
        return False
    return _as_ts(first_gap, idx) <= _as_ts(decision_ts, idx)


def _mark_gap(trade: Trade, first_gap: datetime | None, idx: pd.DatetimeIndex) -> None:
    """Mark if a hole fell while the position was open."""
    if first_gap is None:
        return
    g = _as_ts(first_gap, idx)
    entry = _as_ts(trade.entry_time, idx)
    exit_ = _as_ts(trade.exit_time, idx)
    if entry <= g <= exit_ or (trade.exit_reason == "open" and g >= entry):
        if "GAP" not in (trade.marked or ""):
            trade.marked = (trade.marked + "|GAP_WHILE_OPEN").strip("|")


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
    block_new_entries_at: datetime | None = None,
    session_complete: bool = True,
) -> DayRunResult:
    """
    Single shared state machine (§5.5 / §6.3):
    flat → setup/order → position → flat.
    After cancel, expiry, or exit, search resumes on the next 5m bar.

    §3.2 gaps: block new entries only when a hole is at/before the decision bar;
    manage open risk on available bars and mark; keep trades that closed before a hole.

    `block_new_entries_at` (§8.3 live outage) refuses setups signaled at/after it.
    `session_complete=False` leaves unfinished orders and positions working.
    """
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

    prepared = prepare_day(bars_5m, ctx)
    out = DayRunResult(
        date=session_date,
        instrument=instrument,
        sample=sample,
        day_filter_passed=prepared.day_filter_passed,
        trade_allowed=ctx.trade_allowed,
        exclude_reason=ctx.exclude_reason,
        or_levels=prepared.or_levels,
        impulses=[],
        setups=[],
        rejects=list(prepared.rejects),
        atr=ctx.atr,
    )

    if (
        not ctx.trade_allowed
        or not prepared.day_filter_passed
        or prepared.bars is None
        or prepared.or_levels is None
        or prepared.vwap is None
    ):
        return out

    bars = prepared.bars
    vwap = prepared.vwap
    or_ = prepared.or_levels
    first_gap = ctx.first_gap_ts
    # Legacy bool: treat as gap at session open (block all new entries).
    if first_gap is None and ctx.gap_before_entry and len(bars):
        first_gap = bars.index[0].to_pydatetime()

    day_trades = 0
    day_won = False
    search_idx = 0

    while search_idx < len(bars) and day_trades < max_trades and not day_won:
        nxt = find_next_setup(bars, vwap, or_, ctx, search_idx)
        out.rejects.extend(nxt.rejects)
        out.impulses.extend(nxt.impulses)

        if nxt.setup is None:
            if nxt.resume_idx <= search_idx:
                break
            search_idx = nxt.resume_idx
            continue

        setup = nxt.setup

        # §3.2: hole before this entry decision → no new entries from here on.
        if _gap_blocks_entry(first_gap, setup.signal_time, bars.index):
            out.rejects.append(
                Reject(
                    session_date,
                    "order",
                    "gap_before_entry",
                    {"signal": str(setup.signal_time), "first_gap": str(first_gap)},
                )
            )
            break

        if block_new_entries_at is not None and _as_ts(setup.signal_time, bars.index) >= _as_ts(
            block_new_entries_at, bars.index
        ):
            out.rejects.append(
                Reject(
                    session_date,
                    "order",
                    "entries_blocked",
                    {"signal": str(setup.signal_time), "blocked_at": str(block_new_entries_at)},
                )
            )
            break

        out.setups.append(setup)

        outcome = simulate_setup(
            setup,
            bars_5m,
            bars_1m,
            tick_size=tick,
            point_value=point,
            commission_per_side=commission,
            slip_ticks=slip,
            contracts=1,
            session_complete=session_complete,
        )

        if outcome.pending:
            out.working_order = setup
            break

        if outcome.cancelled or outcome.trade is None:
            out.rejects.append(
                Reject(
                    session_date,
                    "order",
                    outcome.cancel_reason or "not_filled_or_cancelled",
                    {"signal": str(setup.signal_time)},
                )
            )
            if outcome.event_time is not None:
                search_idx = _bar_index_at_or_after(bars, outcome.event_time)
            else:
                search_idx = nxt.resume_idx
            continue

        trade = outcome.trade
        # §3.2: a hole between the signal and the fill voids the entry.
        if (
            first_gap is not None
            and _as_ts(setup.signal_time, bars.index)
            < _as_ts(first_gap, bars.index)
            <= _as_ts(trade.entry_time, bars.index)
        ):
            out.rejects.append(
                Reject(
                    session_date,
                    "order",
                    "gap_before_fill",
                    {"signal": str(setup.signal_time), "first_gap": str(first_gap)},
                )
            )
            break
        _mark_gap(trade, first_gap, bars.index)

        if outcome.position_open or trade.exit_reason == "open":
            out.open_position = trade
            break

        out.trades.append(trade)
        day_trades += 1
        if trade.pnl_dollars > 0 and stop_after_win:
            day_won = True
            break

        search_idx = _bar_index_at_or_after(bars, trade.exit_time)

    return out
