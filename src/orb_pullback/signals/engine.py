"""ORB-Pullback signal engine (long + short). Shared by backtest and live."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

import pandas as pd

from orb_pullback.data.session import filter_rth
from orb_pullback.indicators.avg_volume import average_volumes
from orb_pullback.indicators.or_levels import OpeningRange, compute_or
from orb_pullback.indicators.vwap import session_vwap
from orb_pullback.signals.types import Reject, Setup, Side


@dataclass
class DayContext:
    session_date: date
    atr: float
    avg_or_volume: float
    avg_slot_volume: dict[time, float]
    tick_size: float
    trade_allowed: bool
    exclude_reason: str = ""
    gap_before_entry: bool = False


@dataclass
class DaySignalResult:
    date: date
    or_levels: OpeningRange | None = None
    day_filter_passed: bool = False
    impulses: list[dict[str, Any]] = field(default_factory=list)
    setups: list[Setup] = field(default_factory=list)
    rejects: list[Reject] = field(default_factory=list)
    vwap: pd.Series | None = None
    bars: pd.DataFrame | None = None


def _body_range_ok(o: float, h: float, l: float, c: float, side: Side) -> bool:
    rng = h - l
    if rng <= 0:
        return False
    if side == "long":
        return (c - o) >= 0.5 * rng and (c - l) >= 0.75 * rng
    return (o - c) >= 0.5 * rng and (h - c) >= 0.75 * rng


def _is_impulse(i: int, bars: pd.DataFrame, vwap: pd.Series, or_: OpeningRange, avg_vol: float, side: Side) -> bool:
    row = bars.iloc[i]
    if bars.index[i].time() < time(9, 45):
        return False
    if i == 0:
        return False
    prev = bars.iloc[i - 1]
    o, h, l, c, v = float(row.open), float(row.high), float(row.low), float(row.close), float(row.volume)
    vw = float(vwap.iloc[i]) if i < len(vwap) and pd.notna(vwap.iloc[i]) else None
    if vw is None:
        return False
    if i < 3 or pd.isna(vwap.iloc[i - 3]):
        return False
    vw3 = float(vwap.iloc[i - 3])
    if side == "long":
        if not (c > or_.orh and float(prev.close) <= or_.orh):
            return False
        if not (c > o and c > vw):
            return False
        if not (vw > vw3):
            return False
    else:
        if not (c < or_.orl and float(prev.close) >= or_.orl):
            return False
        if not (c < o and c < vw):
            return False
        if not (vw < vw3):
            return False
    if not _body_range_ok(o, h, l, c, side):
        return False
    if avg_vol <= 0 or v < 1.2 * avg_vol:
        return False
    return True


def _find_setup_after_impulse(
    bars: pd.DataFrame,
    impulse_idx: int,
    or_: OpeningRange,
    side: Side,
    tick: float,
    window: int = 6,
) -> tuple[Setup | None, list[Reject]]:
    rejects: list[Reject] = []
    session_date = bars.index[impulse_idx].date()
    impulse = bars.iloc[impulse_idx]
    impulse_vol = float(impulse.volume)
    end = min(impulse_idx + 1 + window, len(bars))
    touched = False
    true_pullback = False
    pullback_start = impulse_idx + 1

    for j in range(impulse_idx + 1, end):
        row = bars.iloc[j]
        o, h, l, c = float(row.open), float(row.high), float(row.low), float(row.close)
        # cancel on mid breach
        if side == "long" and c < or_.mid:
            rejects.append(Reject(session_date, "pullback", "close_below_mid", {"time": str(bars.index[j])}))
            return None, rejects
        if side == "short" and c > or_.mid:
            rejects.append(Reject(session_date, "pullback", "close_above_mid", {"time": str(bars.index[j])}))
            return None, rejects

        if side == "long" and l <= or_.orh + 0.25 * or_.width:
            touched = True
        if side == "short" and h >= or_.orl - 0.25 * or_.width:
            touched = True

        # true pullback: after impulse, before signal, at least one close vs prev close
        if j > impulse_idx + 1:
            prev_c = float(bars.iloc[j - 1].close)
            if side == "long" and c < prev_c:
                true_pullback = True
            if side == "short" and c > prev_c:
                true_pullback = True
        elif j == impulse_idx + 1:
            # first bar after impulse can start true pullback vs impulse close
            prev_c = float(impulse.close)
            if side == "long" and c < prev_c:
                true_pullback = True
            if side == "short" and c > prev_c:
                true_pullback = True

        if not touched or not true_pullback:
            continue

        # signal candle conditions
        if side == "long":
            if not (c > o and c > or_.orh):
                continue
        else:
            if not (c < o and c < or_.orl):
                continue

        # pullback candles: first after impulse through signal inclusive
        pb = bars.iloc[pullback_start : j + 1]
        if pb.empty:
            continue
        avg_pb_vol = float(pb["volume"].mean())
        if not (avg_pb_vol < impulse_vol):
            rejects.append(
                Reject(session_date, "signal", "pullback_volume_not_less", {"time": str(bars.index[j])})
            )
            continue

        if side == "long":
            entry_stop = h + tick
            stop = float(pb["low"].min()) - tick
            if (entry_stop - stop) > 0.75 * or_.width:
                rejects.append(Reject(session_date, "signal", "stop_too_wide", {"time": str(bars.index[j])}))
                return None, rejects
        else:
            entry_stop = l - tick
            stop = float(pb["high"].max()) + tick
            if (stop - entry_stop) > 0.75 * or_.width:
                rejects.append(Reject(session_date, "signal", "stop_too_wide", {"time": str(bars.index[j])}))
                return None, rejects

        setup = Setup(
            date=session_date,
            side=side,
            impulse_time=bars.index[impulse_idx].to_pydatetime(),
            signal_time=bars.index[j].to_pydatetime(),
            orh=or_.orh,
            orl=or_.orl,
            mid=or_.mid,
            width=or_.width,
            entry_stop=entry_stop,
            stop=stop,
            atr=0.0,
        )
        return setup, rejects

    rejects.append(Reject(session_date, "pullback", "window_expired_no_signal", {}))
    return None, rejects


def evaluate_day(bars_5m: pd.DataFrame, ctx: DayContext) -> DaySignalResult:
    result = DaySignalResult(date=ctx.session_date)
    bars = filter_rth(bars_5m, ctx.session_date).dropna(subset=["open", "high", "low", "close", "volume"])
    result.bars = bars
    if bars.empty:
        result.rejects.append(Reject(ctx.session_date, "day", "no_bars", {}))
        return result

    if ctx.gap_before_entry:
        result.rejects.append(Reject(ctx.session_date, "day", "gap_before_entry_no_new_entries", {}))
        # still compute OR/VWAP for display
    if not ctx.trade_allowed:
        result.rejects.append(Reject(ctx.session_date, "day", f"excluded:{ctx.exclude_reason}", {}))
        or_ = compute_or(bars, ctx.session_date)
        result.or_levels = or_
        result.vwap = session_vwap(bars, ctx.session_date)
        return result

    or_ = compute_or(bars, ctx.session_date)
    result.or_levels = or_
    if or_ is None:
        result.rejects.append(Reject(ctx.session_date, "day", "incomplete_or", {}))
        return result

    vwap = session_vwap(bars, ctx.session_date)
    result.vwap = vwap

    # day filter
    if not (0.15 * ctx.atr <= or_.width <= 0.50 * ctx.atr):
        result.rejects.append(
            Reject(
                ctx.session_date,
                "day_filter",
                "or_width_vs_atr",
                {"W": or_.width, "ATR": ctx.atr},
            )
        )
        return result
    if or_.volume < ctx.avg_or_volume:
        result.rejects.append(
            Reject(
                ctx.session_date,
                "day_filter",
                "or_volume_below_avg",
                {"or_vol": or_.volume, "avg": ctx.avg_or_volume},
            )
        )
        return result

    result.day_filter_passed = True
    if ctx.gap_before_entry:
        return result

    # scan impulses — one setup at a time
    i = 0
    busy_until = -1
    while i < len(bars):
        if i <= busy_until:
            i += 1
            continue
        slot = bars.index[i].time()
        avg_vol = ctx.avg_slot_volume.get(slot, 0.0)
        # Entry window ends 11:30; last entry bar opens 11:25 → last useful signal 11:20.
        if slot > time(11, 15):
            i += 1
            continue
        for side in ("long", "short"):
            if not _is_impulse(i, bars, vwap, or_, avg_vol, side):  # type: ignore[arg-type]
                continue
            result.impulses.append({"time": bars.index[i], "side": side})
            setup, rejects = _find_setup_after_impulse(bars, i, or_, side, ctx.tick_size)  # type: ignore[arg-type]
            result.rejects.extend(rejects)
            if setup is None:
                busy_until = min(i + 6, len(bars) - 1)
                break
            if setup.signal_time.time() > time(11, 20):
                result.rejects.append(
                    Reject(ctx.session_date, "order", "signal_after_entry_cutoff", {"time": str(setup.signal_time)})
                )
                busy_until = i + 6
                break
            setup.atr = ctx.atr
            result.setups.append(setup)
            sig_idx = bars.index.get_loc(pd.Timestamp(setup.signal_time))
            if isinstance(sig_idx, slice):
                sig_idx = sig_idx.start
            busy_until = int(sig_idx) + 2
            break
        i += 1

    return result
