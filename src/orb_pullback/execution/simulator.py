"""Fill model: 1m event order, slippage, commissions, stop/take, 15:55 open flatten."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from typing import Literal

import pandas as pd

from orb_pullback.config import load_config
from orb_pullback.data.session import filter_rth
from orb_pullback.signals.types import Setup, Trade


@dataclass
class SimOutcome:
    """Result of trying to work an order / manage a position."""

    trade: Trade | None = None
    # When order cancelled/expired without a closed trade:
    cancelled: bool = False
    cancel_reason: str = ""
    # Timestamp of the 5m bar where cancel/expire occurred (for resume).
    event_time: datetime | None = None
    # Position still open (no flatten bar yet) — live intraday.
    position_open: bool = False
    # Order still working: the rest of its window has not arrived yet — live intraday.
    pending: bool = False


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


def _as_ts(ts: datetime | pd.Timestamp, idx: pd.DatetimeIndex) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    if t.tzinfo is None and idx.tz is not None:
        t = t.tz_localize(idx.tz)
    elif t.tzinfo is not None and idx.tz is not None:
        t = t.tz_convert(idx.tz)
    return t


def _order_active_5m(
    session: pd.DataFrame, signal_time: datetime, n: int, last_entry: time
) -> list[pd.Timestamp]:
    """The order's 5m clock-grid slots (signal+5m, +10m, …), present in `session` or not."""
    sig = _as_ts(signal_time, session.index)
    slots = [sig + pd.Timedelta(minutes=5 * k) for k in range(1, n + 1)]
    return [ts for ts in slots if ts.time() <= last_entry]


def _path_for_window(
    bars_5m: pd.DataFrame,
    bars_1m: pd.DataFrame | None,
    start: pd.Timestamp,
    end: pd.Timestamp | None = None,
) -> tuple[pd.DataFrame, Literal["1m", "5m"]]:
    """
    §7: 1m where the 5m bucket is complete; otherwise that 5m bar.

    `start`/`end` bound the scan. For a full 5m order bar, require 5 one-minute
    prints; a hole falls back to the 5m OHLC so a stop/target is not missed.
    """
    # Align start down to containing 5m label when start is mid-bucket (manage path).
    if bars_5m.empty:
        return bars_5m.iloc[0:0], "5m"

    def _bucket_open(ts: pd.Timestamp) -> pd.Timestamp:
        # 5m grid labels are :00/:05/... — floor to 5 minutes
        minute = (ts.minute // 5) * 5
        return ts.replace(minute=minute, second=0, microsecond=0)

    scan_from = _bucket_open(start)
    w5 = bars_5m[bars_5m.index >= scan_from]
    if end is not None:
        w5 = w5[w5.index < end]
    if w5.empty:
        return w5, "5m"
    if bars_1m is None or bars_1m.empty:
        # Clip first bar if start is mid-bucket — still use 5m from that label onward.
        return w5[w5.index >= scan_from], "5m"

    pieces: list[pd.DataFrame] = []
    mixed = False
    for ts5 in w5.index:
        nxt = ts5 + pd.Timedelta(minutes=5)
        bucket_end = nxt if end is None else min(nxt, end)
        bucket_start = ts5
        m1_full = bars_1m[(bars_1m.index >= bucket_start) & (bars_1m.index < nxt)]
        if len(m1_full) >= 5:
            # Complete bucket — only emit minutes at/after `start` (entry may be mid-bar).
            m1 = m1_full[m1_full.index >= start]
            if end is not None:
                m1 = m1[m1.index < end]
            if not m1.empty:
                pieces.append(m1)
        else:
            mixed = True
            # Incomplete 1m → use 5m bar, but only if the bucket is still relevant after start.
            if ts5 + pd.Timedelta(minutes=5) > start and (end is None or ts5 < end):
                pieces.append(w5.loc[[ts5]])
    if not pieces:
        return w5, "5m"
    out = pd.concat(pieces).sort_index()
    out = out[~out.index.duplicated(keep="last")]
    src: Literal["1m", "5m"] = "5m" if mixed else "1m"
    return out, src


def _hit_entry(side: str, o: float, h: float, l: float, entry_stop: float) -> tuple[bool, float]:
    if side == "long":
        if o >= entry_stop:
            return True, o
        if h >= entry_stop:
            return True, entry_stop
        return False, entry_stop
    if o <= entry_stop:
        return True, o
    if l <= entry_stop:
        return True, entry_stop
    return False, entry_stop


def _hit_stop(side: str, o: float, h: float, l: float, stop: float) -> tuple[bool, float]:
    if side == "long":
        if o <= stop:
            return True, o
        if l <= stop:
            return True, stop
        return False, stop
    if o >= stop:
        return True, o
    if h >= stop:
        return True, stop
    return False, stop


def _hit_take(side: str, h: float, l: float, take: float, tick: float) -> bool:
    if side == "long":
        return h >= take + tick
    return l <= take - tick


def _mid_cancel(side: str, close: float, mid: float) -> bool:
    if side == "long":
        return close < mid
    return close > mid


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
    session_complete: bool = True,
) -> SimOutcome:
    """`session_complete=False` (live intraday): bars past the last one are still to come."""
    cfg = load_config()
    order_bars = int(cfg["pullback"]["order_active_bars"])
    last_entry = time.fromisoformat(cfg["session"]["last_entry_bar_open"])
    flatten_t = time.fromisoformat(cfg["session"]["flatten_bar_open"])
    rr = float(cfg["targets"]["reward_risk"])

    session = filter_rth(bars_5m, setup.date).dropna(subset=["open", "high", "low", "close"])
    if session.empty:
        return SimOutcome(cancelled=True, cancel_reason="no_bars", event_time=setup.signal_time)

    m1_day = filter_rth(bars_1m, setup.date, bar_minutes=1) if bars_1m is not None and not bars_1m.empty else None

    active = _order_active_5m(session, setup.signal_time, order_bars, last_entry)
    if not active:
        return SimOutcome(
            cancelled=True,
            cancel_reason="order_expired_empty",
            event_time=setup.signal_time,
        )

    side = setup.side
    entry_stop = setup.entry_stop
    stop = setup.stop
    mid = setup.mid

    filled = False
    entry_time: pd.Timestamp | None = None
    entry_trigger = entry_stop
    event_source: Literal["1m", "5m"] = "5m"
    cancel_event: datetime | None = None

    for ts5 in active:
        if ts5 not in session.index:
            if not session_complete and ts5 > session.index[-1]:
                return SimOutcome(pending=True, event_time=setup.signal_time)
            # §3.2: we cannot know what happened in the hole — pull the order.
            return SimOutcome(
                cancelled=True,
                cancel_reason="gap_in_order_window",
                event_time=ts5.to_pydatetime(),
            )

        # Mid cancel on working order uses the 5m close (§5.3).
        # Check after scanning this bar's path for entry/stop-before-entry.
        next_5 = ts5 + pd.Timedelta(minutes=5)
        path, src = _path_for_window(session, m1_day, ts5, next_5)
        if path.empty:
            path = session.loc[[ts5]]
            src = "5m"

        for ts, row in path.iterrows():
            o, h, l, c = float(row.open), float(row.high), float(row.low), float(row.close)
            hit_e, trig = _hit_entry(side, o, h, l, entry_stop)
            hit_s, _ = _hit_stop(side, o, h, l, stop)

            if hit_s and not hit_e:
                return SimOutcome(
                    cancelled=True,
                    cancel_reason="stop_before_entry",
                    event_time=pd.Timestamp(ts).to_pydatetime(),
                )
            if hit_e:
                # Same bar: entry then stop still a trade (handled in manage loop).
                filled = True
                entry_time = pd.Timestamp(ts)
                entry_trigger = trig
                event_source = src
                break

        if filled:
            break

        # After path without fill: 5m close through mid cancels working order.
        close_5 = float(session.loc[ts5, "close"])
        if _mid_cancel(side, close_5, mid):
            return SimOutcome(
                cancelled=True,
                cancel_reason="mid_cancel_on_order",
                event_time=pd.Timestamp(ts5).to_pydatetime(),
            )
        cancel_event = pd.Timestamp(ts5).to_pydatetime()

    if not filled or entry_time is None:
        return SimOutcome(
            cancelled=True,
            cancel_reason="order_expired_unfilled",
            event_time=cancel_event or setup.signal_time,
        )

    entry_px = _adverse_entry(side, float(entry_trigger), tick_size, slip_ticks)
    if side == "long":
        r_points = entry_px - stop
        take = entry_px + rr * r_points
    else:
        r_points = stop - entry_px
        take = entry_px - rr * r_points
    if r_points <= 0:
        return SimOutcome(cancelled=True, cancel_reason="non_positive_r", event_time=entry_time.to_pydatetime())

    # Manage position on 1m (preferred) from entry onward; flatten at 15:55 open only.
    flatten_ts = None
    for ts in session.index:
        if ts.time() == flatten_t:
            flatten_ts = ts
            break

    path_end = flatten_ts  # do not include flatten bar range in stop/take scan
    manage, src = _path_for_window(session, m1_day, entry_time, path_end)
    event_source = src if not manage.empty else event_source

    exit_reason: str | None = None
    exit_time: pd.Timestamp | None = None
    exit_px: float | None = None
    marked = ""

    first = True
    for ts, row in manage.iterrows():
        o, h, l = float(row.open), float(row.high), float(row.low)
        hit_s, stop_fill = _hit_stop(side, o, h, l, stop)
        hit_t = _hit_take(side, h, l, take, tick_size)

        if first:
            first = False
            # Entry bar: if stop also prints, stop wins after entry.
            if hit_s:
                exit_reason = "stop"
                exit_time = pd.Timestamp(ts)
                exit_px = _adverse_stop(side, stop_fill, tick_size, slip_ticks)
                break
            if hit_t:
                exit_reason = "take"
                exit_time = pd.Timestamp(ts)
                exit_px = take
                break
            continue

        if hit_s:
            exit_reason = "stop"
            exit_time = pd.Timestamp(ts)
            exit_px = _adverse_stop(side, stop_fill, tick_size, slip_ticks)
            break
        if hit_t:
            exit_reason = "take"
            exit_time = pd.Timestamp(ts)
            exit_px = take
            break

    if exit_px is None:
        if flatten_ts is not None:
            # Flatten at 15:55 open only — do not evaluate that bar's range for stop/take.
            exit_reason = "time"
            exit_time = flatten_ts
            px = float(session.loc[flatten_ts, "open"])
            exit_px = _adverse_time_exit(side, px, tick_size, slip_ticks)
        elif session_complete:
            # The 15:55 bar will never arrive: flatten at the last close, marked.
            last_bars = manage if not manage.empty else session
            exit_reason = "time"
            exit_time = last_bars.index[-1]
            px = float(last_bars.iloc[-1]["close"])
            exit_px = _adverse_time_exit(side, px, tick_size, slip_ticks)
            marked = "NO_FLATTEN_BAR"
        else:
            # 15:55 not here yet — keep the position open.
            if manage.empty:
                last_ts = entry_time
                last_px = entry_px
            else:
                last_ts = manage.index[-1]
                last_px = float(manage.iloc[-1]["close"])
            return SimOutcome(
                trade=Trade(
                    date=setup.date,
                    side=side,
                    orh=setup.orh,
                    orl=setup.orl,
                    entry_time=entry_time.to_pydatetime(),
                    entry_price=entry_px,
                    stop=stop,
                    take=take,
                    exit_time=pd.Timestamp(last_ts).to_pydatetime(),
                    exit_price=last_px,
                    exit_reason="open",
                    contracts=contracts,
                    pnl_dollars=0.0,
                    r_multiple=0.0,
                    event_source=event_source,
                    marked="",  # still open — NO_FLATTEN_BAR is only for forced early exit
                    setup=setup,
                ),
                position_open=True,
                event_time=pd.Timestamp(last_ts).to_pydatetime(),
            )

    assert exit_time is not None and exit_px is not None and exit_reason is not None
    if side == "long":
        gross = (exit_px - entry_px) * point_value * contracts
    else:
        gross = (entry_px - exit_px) * point_value * contracts
    costs = commission_per_side * 2 * contracts
    pnl = gross - costs
    r_mult = pnl / (r_points * point_value * contracts)

    return SimOutcome(
        trade=Trade(
            date=setup.date,
            side=side,
            orh=setup.orh,
            orl=setup.orl,
            entry_time=entry_time.to_pydatetime(),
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
            marked=marked,
            setup=setup,
        ),
        event_time=pd.Timestamp(exit_time).to_pydatetime(),
    )


# Back-compat for tests that expect Trade | None
def simulate_setup_trade(*args, **kwargs) -> Trade | None:
    out = simulate_setup(*args, **kwargs)
    if out.trade is not None and out.trade.exit_reason != "open":
        return out.trade
    if out.trade is not None and out.position_open:
        return out.trade
    return out.trade if out.trade else None
