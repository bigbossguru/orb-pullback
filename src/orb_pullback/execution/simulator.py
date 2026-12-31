"""Execution model (spec 5.4, 5.5, 7): one order from placement to exit, paper fills only.

Event order comes from 1m bars where all five minutes exist and agree with the 5m bar,
otherwise from the 5m bar itself (spec 3.1). Only bars of the signal's own date are used.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import pandas as pd

from orb_pullback.config import instrument_meta
from orb_pullback.data.session import ensure_et_index, parse_hhmm
from orb_pullback.signals.types import Signal, TradeResult

Status = Literal["working", "open", "filled", "cancelled"]


@dataclass
class SimResult:
    """`end_ts` is the bar in which the order died or the position closed."""

    status: Status
    end_ts: datetime | None = None
    trade: TradeResult | None = None
    entry_ts: datetime | None = None
    entry_price: float | None = None
    take_price: float | None = None

    @property
    def final(self) -> bool:
        return self.status in ("filled", "cancelled")


def costs_for(cfg: dict, symbol: str) -> dict:
    meta = instrument_meta(cfg, symbol)
    tick, pv = float(meta["tick_size"]), float(meta["point_value"])
    if meta["asset_class"] == "futures":
        c = cfg["costs"]["futures"]
        return {
            "tick": tick,
            "point_value": pv,
            "slip": float(c["slippage_ticks"]) * tick,
            "per_unit": float(c["commission_per_contract_per_side"]),
            "minimum": 0.0,
        }
    c = cfg["costs"]["equities"]
    return {
        "tick": tick,
        "point_value": pv,
        "slip": float(c["slippage"]),
        "per_unit": float(c["commission_per_share_per_side"]),
        "minimum": float(c["commission_min_per_side"]),
    }


def _events(bars_5: pd.DataFrame, bars_1: pd.DataFrame | None, minutes: int, tick: float) -> list[tuple]:
    """(ts, open, high, low, timeframe) in time order."""
    by_slot: dict = {}
    if bars_1 is not None and not bars_1.empty:
        one = ensure_et_index(bars_1)
        one = one[(one.index >= bars_5.index[0]) & (one.index < bars_5.index[-1] + pd.Timedelta(minutes=minutes))]
        by_slot = dict(list(one.groupby(one.index.floor(f"{minutes}min")))) if not one.empty else {}
    out: list[tuple] = []
    for ts, bar in zip(bars_5.index, bars_5.itertuples(index=False), strict=True):
        part = by_slot.get(ts)
        tol = max(2 * tick, 2e-4 * float(bar.close))
        if (
            part is not None
            and len(part) == minutes
            and abs(part["high"].max() - bar.high) <= tol
            and abs(part["low"].min() - bar.low) <= tol
        ):
            out += [
                (t, float(b.open), float(b.high), float(b.low), "1m")
                for t, b in zip(part.index, part.itertuples(index=False), strict=True)
            ]
        else:
            out.append((ts, float(bar.open), float(bar.high), float(bar.low), "5m"))
    return out


def simulate(signal: Signal, bars_5: pd.DataFrame, bars_1: pd.DataFrame | None, cfg: dict, units: int) -> SimResult:
    """Follow one order over closed 5m bars. Prices are mirrored for shorts, so there is one rule set."""
    cost = costs_for(cfg, signal.symbol)
    tick, slip = cost["tick"], cost["slip"]
    minutes = int(cfg["session"]["bar_minutes"])
    step = pd.Timedelta(minutes=minutes)
    rr = float(cfg["targets"]["reward_risk"])
    cancel_t, flatten_t = parse_hhmm(cfg["session"]["order_cancel_time"]), parse_hhmm(cfg["session"]["flatten_bar_open"])

    bars_5 = ensure_et_index(bars_5)
    sig_ts = pd.Timestamp(signal.signal_ts)
    sig_ts = sig_ts.tz_localize(bars_5.index.tz) if sig_ts.tzinfo is None else sig_ts.tz_convert(bars_5.index.tz)
    placed = sig_ts + step
    cancel_at = placed.normalize() + pd.Timedelta(hours=cancel_t.hour, minutes=cancel_t.minute)
    deadline = min(placed + int(cfg["pullback"]["order_active_bars"]) * step, cancel_at)
    if deadline <= placed:
        return SimResult("cancelled", end_ts=sig_ts.to_pydatetime())

    after = bars_5[(bars_5.index >= placed) & (bars_5.index.date == sig_ts.date())]
    if after.empty:
        return SimResult("working")

    m = 1.0 if signal.side == "long" else -1.0
    trigger, stop = m * signal.entry_stop, m * signal.stop_price
    entry = take = entry_ts = None
    frames: set[str] = set()

    def close(ts, price: float, reason: str) -> SimResult:
        trade = _result(signal, entry_ts, m * entry, m * take, ts, m * price, reason, units, cost, frames)
        return SimResult("filled", ts.to_pydatetime(), trade, trade.entry_ts, trade.entry_price, trade.take_price)

    for ts, o, h, lo, frame in _events(after, bars_1, minutes, tick):
        o, h, lo = (o, h, lo) if m > 0 else (-o, -lo, -h)
        if entry is None:
            if ts >= deadline:
                break
            frames.add(frame)
            if o <= stop:  # opened beyond the stop: it was reached before any entry
                return SimResult("cancelled", end_ts=ts.to_pydatetime())
            if h >= trigger:
                entry, entry_ts = max(o, trigger) + slip, ts
                take = entry + rr * (entry - stop)
                if lo <= stop:  # order inside the bar is unknown: entry first, then stop
                    return close(ts, stop - slip, "stop")
                if h >= take + tick:
                    return close(ts, take, "take")
            elif lo <= stop:
                return SimResult("cancelled", end_ts=ts.to_pydatetime())
            continue
        frames.add(frame)
        if ts.time() >= flatten_t:
            return close(ts, o - slip, "time")
        if lo <= stop:
            return close(ts, min(o, stop) - slip, "stop")
        if h >= take + tick:
            return close(ts, take, "take")

    if entry is not None:
        return SimResult("open", None, None, entry_ts.to_pydatetime(), m * entry, m * take)
    if after.index[-1] + step >= deadline:
        return SimResult("cancelled", end_ts=(deadline - step).to_pydatetime())
    return SimResult("working")


def _result(signal, entry_ts, entry, take, exit_ts, exit_px, reason, units, cost, frames) -> TradeResult:
    side = 1.0 if signal.side == "long" else -1.0
    pv = cost["point_value"]
    risk = side * (entry - signal.stop_price)
    commission = 2 * max(cost["per_unit"] * units, cost["minimum"])
    pnl = side * (exit_px - entry) * pv * units - commission
    return TradeResult(
        date=signal.date,
        symbol=signal.symbol,
        side=signal.side,
        orh=signal.orh,
        orl=signal.orl,
        mid=signal.mid,
        w=signal.w,
        entry_ts=entry_ts.to_pydatetime(),
        entry_price=entry,
        stop_price=signal.stop_price,
        take_price=take,
        exit_ts=exit_ts.to_pydatetime(),
        exit_price=exit_px,
        exit_reason=reason,
        contracts=units,
        pnl_dollars=pnl,
        r_multiple=pnl / (risk * pv * units),
        profile_id=signal.profile_id,
        commission=commission,
        impulse_ts=signal.impulse_ts,
        signal_ts=signal.signal_ts,
        fill_bars="mixed" if len(frames) > 1 else next(iter(frames)),
    )
