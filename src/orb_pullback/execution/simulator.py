"""Fill model: slippage, commissions, stop/take, time exit, 1m event ordering."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Literal

import pandas as pd

from orb_pullback.data.session import filter_rth
from orb_pullback.signals.types import Setup, Trade


def _slip(tick: float, ticks: int = 1) -> float:
    return tick * ticks


def _adverse_entry(side: str, trigger: float, tick: float, slip_ticks: int) -> float:
    s = _slip(tick, slip_ticks)
    return trigger + s if side == "long" else trigger - s


def _adverse_stop(side: str, stop: float, tick: float, slip_ticks: int) -> float:
    s = _slip(tick, slip_ticks)
    return stop - s if side == "long" else stop + s


def _adverse_time_exit(side: str, px: float, tick: float, slip_ticks: int) -> float:
    s = _slip(tick, slip_ticks)
    return px - s if side == "long" else px + s


def _bars_after_signal(bars_5m: pd.DataFrame, signal_time: datetime, n: int = 2) -> pd.DataFrame:
    idx = bars_5m.index
    sig = pd.Timestamp(signal_time)
    if sig.tzinfo is None and idx.tz is not None:
        sig = sig.tz_localize(idx.tz)
    future = bars_5m[bars_5m.index > sig]
    return future.iloc[:n]


def _resolve_intrabar_order(
    side: str,
    window: pd.DataFrame,
    entry_stop: float,
    stop: float,
    take: float | None,
    tick: float,
) -> tuple[str | None, float | None, pd.Timestamp | None]:
    """Return (event, price, time) for first relevant event in window. Prefer stop if same bar as take/entry."""
    for ts, row in window.iterrows():
        o, h, l = float(row.open), float(row.high), float(row.low)
        hit_entry = h >= entry_stop if side == "long" else l <= entry_stop
        hit_stop = l <= stop if side == "long" else h >= stop
        hit_take = False
        if take is not None:
            # take counts if price exceeds take by >= 1 tick
            if side == "long":
                hit_take = h >= take + tick
            else:
                hit_take = l <= take - tick

        # gap through levels: open beyond level
        if side == "long":
            gap_entry = o >= entry_stop
            gap_stop = o <= stop
        else:
            gap_entry = o <= entry_stop
            gap_stop = o >= stop

        # If already in a position context, caller handles; here for entry phase:
        if hit_entry or gap_entry:
            # unknown order inside bar: entry then stop
            if hit_stop or gap_stop:
                return "entry_then_stop", entry_stop, ts
            return "entry", entry_stop, ts
        if hit_stop or gap_stop:
            return "stop_before_entry", stop, ts
    return None, None, None


def simulate_setup(
    setup: Setup,
    bars_5m: pd.DataFrame,
    bars_1m: pd.DataFrame | None,
    *,
    tick_size: float,
    point_value: float,
    commission_per_side: float,
    slip_ticks: int = 1,
    contracts: int = 1,
) -> Trade | None:
    session = filter_rth(bars_5m, setup.date)
    active = _bars_after_signal(session, setup.signal_time, n=2)
    if active.empty:
        return None

    # cancel unfilled at 11:30 — last entry bar opens 11:25
    active = active[active.index.time <= time(11, 25)]
    if active.empty:
        return None

    side = setup.side
    entry_stop = setup.entry_stop
    stop = setup.stop

    # Prefer 1m for path once we know entry bar; first detect fill on 5m then refine
    event_source: Literal["1m", "5m"] = "5m"
    filled = False
    entry_time = None
    entry_trigger = entry_stop

    for ts, row in active.iterrows():
        h, l, o = float(row.high), float(row.low), float(row.open)
        # stop before entry cancels order
        if side == "long" and l <= stop:
            # if also entry in same bar: entry then stop (still a trade)
            if h >= entry_stop or o >= entry_stop:
                filled = True
                entry_time = ts
                entry_trigger = entry_stop if o < entry_stop else o
                # will exit stop same bar below
                break
            return None
        if side == "short" and h >= stop:
            if l <= entry_stop or o <= entry_stop:
                filled = True
                entry_time = ts
                entry_trigger = entry_stop if o > entry_stop else o
                break
            return None

        if side == "long" and (h >= entry_stop or o >= entry_stop):
            filled = True
            entry_time = ts
            entry_trigger = max(entry_stop, o) if o >= entry_stop else entry_stop
            break
        if side == "short" and (l <= entry_stop or o <= entry_stop):
            filled = True
            entry_time = ts
            entry_trigger = min(entry_stop, o) if o <= entry_stop else entry_stop
            break

    if not filled or entry_time is None:
        return None

    entry_px = _adverse_entry(side, float(entry_trigger), tick_size, slip_ticks)
    if side == "long":
        r_points = entry_px - stop
        take = entry_px + 2.0 * r_points
    else:
        r_points = stop - entry_px
        take = entry_px - 2.0 * r_points
    if r_points <= 0:
        return None

    # Build path after entry
    path_5m = session[session.index >= entry_time]
    path = path_5m
    if bars_1m is not None and not bars_1m.empty:
        m1 = filter_rth(bars_1m, setup.date)
        m1 = m1[m1.index >= entry_time]
        if not m1.empty:
            path = m1
            event_source = "1m"

    exit_reason = "time"
    exit_time = path_5m.index[-1]
    exit_px = float(path_5m.iloc[-1].open) if False else None  # placeholder

    # Flatten at 15:55 open
    flatten_ts = None
    for ts in path_5m.index:
        if ts.time() == time(15, 55):
            flatten_ts = ts
            break

    first = True
    for ts, row in path.iterrows():
        o, h, l = float(row.open), float(row.high), float(row.low)
        # skip evaluating stop/take before entry on the entry bar's earlier minutes?
        if event_source == "1m" and ts < entry_time:
            continue

        hit_stop = (l <= stop) if side == "long" else (h >= stop)
        gap_stop = (o <= stop) if side == "long" else (o >= stop)
        hit_take = (h >= take + tick_size) if side == "long" else (l <= take - tick_size)

        # On entry bar: entry then stop if both
        if first:
            first = False
            if hit_stop or gap_stop:
                exit_reason = "stop"
                exit_time = ts
                stop_fill = o if gap_stop else stop
                exit_px = _adverse_stop(side, stop_fill, tick_size, slip_ticks)
                break

        if hit_stop or gap_stop:
            # stop wins over take in same bar
            exit_reason = "stop"
            exit_time = ts
            stop_fill = o if gap_stop else stop
            exit_px = _adverse_stop(side, stop_fill, tick_size, slip_ticks)
            break
        if hit_take:
            exit_reason = "take"
            exit_time = ts
            exit_px = take
            break

        if flatten_ts is not None and ts >= flatten_ts and event_source == "5m":
            break
        if flatten_ts is not None and event_source == "1m" and ts >= flatten_ts:
            break

    if exit_px is None:
        # time exit at 15:55 open
        if flatten_ts is not None:
            exit_time = flatten_ts
            px = float(path_5m.loc[flatten_ts, "open"])
        else:
            exit_time = path_5m.index[-1]
            px = float(path_5m.iloc[-1]["close"])
        exit_reason = "time"
        exit_px = _adverse_time_exit(side, px, tick_size, slip_ticks)

    if side == "long":
        gross = (exit_px - entry_px) * point_value * contracts
    else:
        gross = (entry_px - exit_px) * point_value * contracts
    costs = commission_per_side * 2 * contracts
    # stop already includes slip; entry includes slip; time exit includes slip
    pnl = gross - costs
    r_mult = pnl / (r_points * point_value * contracts)

    return Trade(
        date=setup.date,
        side=side,
        orh=setup.orh,
        orl=setup.orl,
        entry_time=pd.Timestamp(entry_time).to_pydatetime(),
        entry_price=entry_px,
        stop=stop,
        take=take,
        exit_time=pd.Timestamp(exit_time).to_pydatetime(),
        exit_price=exit_px,
        exit_reason=exit_reason,
        contracts=contracts,
        pnl_dollars=pnl,
        r_multiple=r_mult,
        event_source=event_source,
        setup=setup,
    )
