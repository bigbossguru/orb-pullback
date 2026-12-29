"""ORB-Pullback signal engine (long + short). Shared by backtest and live."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

import pandas as pd

from orb_pullback.config import load_config
from orb_pullback.data.session import filter_rth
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
    # Deprecated day-wide flag — prefer first_gap_ts (§3.2 bar-by-bar).
    gap_before_entry: bool = False
    # Earliest missing 5m open on this session (tz-aware). None = no holes.
    first_gap_ts: datetime | None = None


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


@dataclass
class NextSetupResult:
    setup: Setup | None
    rejects: list[Reject]
    impulses: list[dict[str, Any]]
    # Index from which the next search may start (after cancel/expire/signal).
    resume_idx: int


def _cfg_thresholds() -> dict:
    cfg = load_config()
    return {
        "w_min": float(cfg["or_filter"]["w_atr_min"]),
        "w_max": float(cfg["or_filter"]["w_atr_max"]),
        "body": float(cfg["impulse"]["body_to_range_min"]),
        "close_loc": float(cfg["impulse"]["close_location_min"]),
        "vol_mult": float(cfg["impulse"]["volume_vs_avg_min"]),
        "vwap_lb": int(cfg["impulse"]["vwap_lookback_bars"]),
        "window": int(cfg["pullback"]["window_bars"]),
        "touch_w": float(cfg["pullback"]["touch_offset_w"]),
        "max_stop_w": float(cfg["pullback"]["max_stop_distance_w"]),
        "order_bars": int(cfg["pullback"]["order_active_bars"]),
        "last_signal": time.fromisoformat(cfg["session"].get("last_signal_bar_open", "11:20")),
        "last_impulse": time.fromisoformat(cfg["session"].get("last_impulse_bar_open", "11:15")),
        "last_entry": time.fromisoformat(cfg["session"]["last_entry_bar_open"]),
        "rr": float(cfg["targets"]["reward_risk"]),
    }


def _body_range_ok(o: float, h: float, l: float, c: float, side: Side, thr: dict) -> bool:
    rng = h - l
    if rng <= 0:
        return False
    if side == "long":
        return (c - o) >= thr["body"] * rng and (c - l) >= thr["close_loc"] * rng
    return (o - c) >= thr["body"] * rng and (h - c) >= thr["close_loc"] * rng


def _bars_contiguous(bars: pd.DataFrame, i: int, j: int | None = None) -> bool:
    """True if bar j (default i-1) is the immediately previous 5m grid slot before i."""
    if j is None:
        j = i - 1
    if i <= 0 or j < 0 or j >= i:
        return False
    expected = pd.Timedelta(minutes=5) * (i - j)
    return (bars.index[i] - bars.index[j]) == expected


def _is_impulse(
    i: int,
    bars: pd.DataFrame,
    vwap: pd.Series,
    or_: OpeningRange,
    avg_vol: float,
    side: Side,
    thr: dict,
) -> bool:
    row = bars.iloc[i]
    if bars.index[i].time() < time(9, 45):
        return False
    if i == 0:
        return False
    # Hole in the index must not promote a non-adjacent print to "previous close".
    if not _bars_contiguous(bars, i):
        return False
    prev = bars.iloc[i - 1]
    o, h, l, c, v = float(row.open), float(row.high), float(row.low), float(row.close), float(row.volume)
    lb = thr["vwap_lb"]
    if i < lb or pd.isna(vwap.iloc[i]) or pd.isna(vwap.iloc[i - lb]):
        return False
    vw = float(vwap.iloc[i])
    vw3 = float(vwap.iloc[i - lb])
    if side == "long":
        if not (c > or_.orh and float(prev.close) <= or_.orh):
            return False
        if not (c > o and c > vw and vw > vw3):
            return False
    else:
        if not (c < or_.orl and float(prev.close) >= or_.orl):
            return False
        if not (c < o and c < vw and vw < vw3):
            return False
    if not _body_range_ok(o, h, l, c, side, thr):
        return False
    if avg_vol <= 0 or v < thr["vol_mult"] * avg_vol:
        return False
    return True


def _find_setup_after_impulse(
    bars: pd.DataFrame,
    impulse_idx: int,
    or_: OpeningRange,
    side: Side,
    tick: float,
    thr: dict,
) -> tuple[Setup | None, list[Reject], int]:
    """
    Returns (setup|None, rejects, resume_idx).
    resume_idx = bar at which cancel/expire happened (caller resumes at resume_idx+1).
    """
    rejects: list[Reject] = []
    session_date = bars.index[impulse_idx].date()
    impulse = bars.iloc[impulse_idx]
    impulse_vol = float(impulse.volume)
    window = thr["window"]
    end = min(impulse_idx + 1 + window, len(bars))
    touched = False
    # True pullback must exist on a bar AFTER impulse and BEFORE the signal bar.
    true_pullback_before = False
    pullback_start = impulse_idx + 1

    for j in range(impulse_idx + 1, end):
        row = bars.iloc[j]
        o, h, l, c = float(row.open), float(row.high), float(row.low), float(row.close)

        if side == "long" and c < or_.mid:
            rejects.append(Reject(session_date, "pullback", "close_below_mid", {"time": str(bars.index[j])}))
            return None, rejects, j
        if side == "short" and c > or_.mid:
            rejects.append(Reject(session_date, "pullback", "close_above_mid", {"time": str(bars.index[j])}))
            return None, rejects, j

        if side == "long" and l <= or_.orh + thr["touch_w"] * or_.width:
            touched = True
        if side == "short" and h >= or_.orl - thr["touch_w"] * or_.width:
            touched = True

        # Signal uses true_pullback established on an earlier bar only.
        if touched and true_pullback_before:
            if side == "long" and c > o and c > or_.orh:
                pb = bars.iloc[pullback_start : j + 1]
                avg_pb_vol = float(pb["volume"].mean())
                if avg_pb_vol < impulse_vol:
                    entry_stop = h + tick
                    stop = float(pb["low"].min()) - tick
                    if (entry_stop - stop) > thr["max_stop_w"] * or_.width:
                        rejects.append(
                            Reject(session_date, "signal", "stop_too_wide", {"time": str(bars.index[j])})
                        )
                        return None, rejects, j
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
                    return setup, rejects, j
                rejects.append(
                    Reject(session_date, "signal", "pullback_volume_not_less", {"time": str(bars.index[j])})
                )
            elif side == "short" and c < o and c < or_.orl:
                pb = bars.iloc[pullback_start : j + 1]
                avg_pb_vol = float(pb["volume"].mean())
                if avg_pb_vol < impulse_vol:
                    entry_stop = l - tick
                    stop = float(pb["high"].max()) + tick
                    if (stop - entry_stop) > thr["max_stop_w"] * or_.width:
                        rejects.append(
                            Reject(session_date, "signal", "stop_too_wide", {"time": str(bars.index[j])})
                        )
                        return None, rejects, j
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
                    return setup, rejects, j
                rejects.append(
                    Reject(session_date, "signal", "pullback_volume_not_less", {"time": str(bars.index[j])})
                )

        # True pullback compares only contiguous neighbors (same rule as impulse).
        if _bars_contiguous(bars, j):
            prev_c = float(bars.iloc[j - 1].close)
            is_pb_close = (c < prev_c) if side == "long" else (c > prev_c)
            if is_pb_close:
                true_pullback_before = True

    rejects.append(Reject(session_date, "pullback", "window_expired_no_signal", {}))
    return None, rejects, end - 1


def _earliest_index_hole(bars: pd.DataFrame, session_date: date) -> datetime | None:
    """First missing 5m RTH label implied by the bar index (dropna densify case)."""
    from orb_pullback.data.session import align_to_grid

    if bars.empty:
        return None
    _, missing = align_to_grid(bars, session_date, through=bars.index.max())
    if not missing:
        return None
    return missing[0].to_pydatetime()


def prepare_day(bars_5m: pd.DataFrame, ctx: DayContext) -> DaySignalResult:
    """OR, day filter, VWAP — no setup search yet."""
    thr = _cfg_thresholds()
    result = DaySignalResult(date=ctx.session_date)
    bars = filter_rth(bars_5m, ctx.session_date).dropna(subset=["open", "high", "low", "close", "volume"])
    result.bars = bars
    if bars.empty:
        result.rejects.append(Reject(ctx.session_date, "day", "no_bars", {}))
        return result

    # If caller did not pass first_gap_ts, infer holes from the remaining index.
    hole = _earliest_index_hole(bars, ctx.session_date)
    if hole is not None and (ctx.first_gap_ts is None or hole < ctx.first_gap_ts):
        ctx.first_gap_ts = hole

    if ctx.first_gap_ts is not None:
        result.rejects.append(
            Reject(
                ctx.session_date,
                "day",
                "session_has_missing_bars",
                {"first_gap": str(ctx.first_gap_ts)},
            )
        )
    if not ctx.trade_allowed:
        result.rejects.append(Reject(ctx.session_date, "day", f"excluded:{ctx.exclude_reason}", {}))
        result.or_levels = compute_or(bars, ctx.session_date)
        result.vwap = session_vwap(bars, ctx.session_date)
        return result

    or_ = compute_or(bars, ctx.session_date)
    result.or_levels = or_
    if or_ is None:
        result.rejects.append(Reject(ctx.session_date, "day", "incomplete_or", {}))
        return result

    vwap = session_vwap(bars, ctx.session_date)
    result.vwap = vwap

    if not (thr["w_min"] * ctx.atr <= or_.width <= thr["w_max"] * ctx.atr):
        result.rejects.append(
            Reject(ctx.session_date, "day_filter", "or_width_vs_atr", {"W": or_.width, "ATR": ctx.atr})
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
    return result


def find_next_setup(
    bars: pd.DataFrame,
    vwap: pd.Series,
    or_: OpeningRange,
    ctx: DayContext,
    start_idx: int,
) -> NextSetupResult:
    """Find the next setup starting search at start_idx. Resume after cancel on next bar."""
    thr = _cfg_thresholds()
    rejects: list[Reject] = []
    impulses: list[dict[str, Any]] = []
    if not ctx.trade_allowed:
        return NextSetupResult(None, rejects, impulses, len(bars))

    i = max(0, start_idx)
    while i < len(bars):
        slot = bars.index[i].time()
        if slot > thr["last_impulse"]:
            i += 1
            continue
        avg_vol = ctx.avg_slot_volume.get(slot, 0.0)
        for side in ("long", "short"):
            if not _is_impulse(i, bars, vwap, or_, avg_vol, side, thr):  # type: ignore[arg-type]
                continue
            impulses.append({"time": bars.index[i], "side": side})
            setup, rej, resume_at = _find_setup_after_impulse(
                bars, i, or_, side, ctx.tick_size, thr  # type: ignore[arg-type]
            )
            rejects.extend(rej)
            if setup is None:
                return NextSetupResult(None, rejects, impulses, resume_at + 1)
            if setup.signal_time.time() > thr["last_signal"]:
                rejects.append(
                    Reject(ctx.session_date, "order", "signal_after_entry_cutoff", {"time": str(setup.signal_time)})
                )
                return NextSetupResult(None, rejects, impulses, resume_at + 1)
            setup.atr = ctx.atr
            return NextSetupResult(setup, rejects, impulses, resume_at + 1)
        i += 1
    return NextSetupResult(None, rejects, impulses, len(bars))


def evaluate_day(bars_5m: pd.DataFrame, ctx: DayContext) -> DaySignalResult:
    """
    Convenience: day filter + sequential setups ignoring position occupancy.
    Shared runner (`run_day`) uses prepare_day + find_next_setup with simulation
    occupancy; this path remains for unit tests that only check signal geometry.
    """
    result = prepare_day(bars_5m, ctx)
    if not result.day_filter_passed or result.bars is None or result.or_levels is None or result.vwap is None:
        return result

    bars = result.bars
    i = 0
    while i < len(bars):
        nxt = find_next_setup(bars, result.vwap, result.or_levels, ctx, i)
        result.rejects.extend(nxt.rejects)
        result.impulses.extend(nxt.impulses)
        if nxt.setup is None:
            if nxt.resume_idx <= i:
                break
            i = nxt.resume_idx
            continue
        result.setups.append(nxt.setup)
        # Tests: advance past signal; order/position occupancy is enforced in run_day.
        i = nxt.resume_idx
    return result
