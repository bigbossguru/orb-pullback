"""ORB-Pullback signal engine (§5 long + §5.6 short mirror). Closed bars only."""

from __future__ import annotations

from datetime import date, time
from typing import Iterable

import pandas as pd

from orb_pullback.data.calendars import earnings_block, is_macro_news_day
from orb_pullback.data.roll import is_roll_blackout, yahoo_switch_days
from orb_pullback.data.session import ensure_et_index, parse_hhmm
from orb_pullback.indicators.atr import atr_wilder
from orb_pullback.indicators.avg_volume import avg_or_volume, avg_slot_volumes
from orb_pullback.indicators.ema import ema_at
from orb_pullback.indicators.or_levels import opening_range
from orb_pullback.indicators.vwap import session_vwap
from orb_pullback.signals.types import Reject, Signal


def _is_futures(cfg: dict, symbol: str) -> bool:
    meta = cfg.get("instruments", {}).get(symbol)
    if meta:
        return meta.get("asset_class", "futures") == "futures"
    return False


def _allow_short(cfg: dict, symbol: str) -> bool:
    if _is_futures(cfg, symbol):
        return True
    return bool(cfg.get("costs", {}).get("equities", {}).get("allow_short", False))


def _tick(cfg: dict, symbol: str) -> float:
    meta = cfg.get("instruments", {}).get(symbol)
    if meta:
        return float(meta["tick_size"])
    return 0.01


def _to_tick(price: float, tick: float) -> float:
    """Yahoo stock prices carry float noise (446.24999); order levels must sit on the tick grid."""
    return round(round(price / tick) * tick, 6)


def generate_signals_for_day(
    symbol: str,
    day: date,
    bars_5_rth: pd.DataFrame,
    bars_5_eth: pd.DataFrame,
    daily: pd.DataFrame,
    history_by_date: dict[date, pd.DataFrame],
    eligible_dates: set[date],
    cfg: dict,
    profile_id: str,
    sides: Iterable[str] = ("long", "short"),
) -> tuple[list[Signal], list[Reject]]:
    """All setups of the day in time order, before limits.

    Every fresh impulse is followed on its own. Which setup may be traded depends on what
    happened to the previous order; that is decided by the book (risk/limits.py).
    """
    rejects: list[Reject] = []
    signals: list[Signal] = []

    if bars_5_rth is None or bars_5_rth.empty:
        rejects.append(Reject(day, symbol, "no_rth_bars", "data"))
        return signals, rejects

    if _is_futures(cfg, symbol) and is_roll_blackout(day, symbol):
        rejects.append(Reject(day, symbol, "roll_blackout", "day_filter"))
        return signals, rejects

    if day not in eligible_dates and day in history_by_date:
        # shortened/gappy already excluded from eligible
        rejects.append(Reject(day, symbol, "ineligible_session", "day_filter"))
        return signals, rejects

    if cfg.get("or_filter", {}).get("news_filter_enabled", True) and is_macro_news_day(day, cfg):
        rejects.append(Reject(day, symbol, "macro_news_day", "day_filter"))
        return signals, rejects

    if not _is_futures(cfg, symbol):
        blocked = earnings_block(symbol, day, history_by_date, cfg)
        if blocked:
            rejects.append(Reject(day, symbol, blocked, "day_filter"))
            return signals, rejects

    orb = opening_range(bars_5_rth, cfg)
    if not orb:
        rejects.append(Reject(day, symbol, "no_opening_range", "day_filter"))
        return signals, rejects

    atr = atr_wilder(
        daily,
        day,
        period=int(cfg["atr"]["period"]),
        roll_days=yahoo_switch_days(cfg, symbol) if _is_futures(cfg, symbol) else (),
    )
    if atr is None or atr <= 0:
        rejects.append(Reject(day, symbol, "atr_unavailable", "day_filter"))
        return signals, rejects

    w = orb["W"]
    w_min = float(cfg["or_filter"]["w_atr_min"]) * atr
    w_max = float(cfg["or_filter"]["w_atr_max"]) * atr
    if not (w_min <= w <= w_max):
        rejects.append(
            Reject(day, symbol, "or_width_vs_atr", "day_filter", detail={"W": w, "ATR": atr})
        )
        return signals, rejects

    avg_or = avg_or_volume(history_by_date, day, cfg, eligible_dates)
    if avg_or is None:
        rejects.append(Reject(day, symbol, "avg_or_volume_unavailable", "day_filter"))
        return signals, rejects
    if cfg["or_filter"].get("require_volume_vs_avg", True) and orb["volume"] < avg_or:
        rejects.append(Reject(day, symbol, "or_volume_below_avg", "day_filter"))
        return signals, rejects

    slot_avgs = avg_slot_volumes(history_by_date, day, cfg, eligible_dates)
    if slot_avgs is None:
        rejects.append(Reject(day, symbol, "slot_avg_unavailable", "day_filter"))
        return signals, rejects

    df = ensure_et_index(bars_5_rth)
    vwap = session_vwap(df, cfg)
    or_end = parse_hhmm(cfg["session"]["or_end"])
    cancel_t = parse_hhmm(cfg["session"]["order_cancel_time"])

    wanted = []
    for s in sides:
        if s == "short" and not _allow_short(cfg, symbol):
            continue
        wanted.append(s)

    for side in wanted:
        side_signals, side_rejects = _scan_side(
            symbol=symbol,
            day=day,
            side=side,  # type: ignore[arg-type]
            df=df,
            vwap=vwap,
            orb=orb,
            slot_avgs=slot_avgs,
            bars_5_eth=bars_5_eth,
            cfg=cfg,
            profile_id=profile_id,
            or_end=or_end,
            cancel_t=cancel_t,
        )
        signals.extend(side_signals)
        rejects.extend(side_rejects)

    signals.sort(key=lambda s: s.signal_ts)
    return signals, rejects


def _scan_side(
    *,
    symbol: str,
    day: date,
    side: str,
    df: pd.DataFrame,
    vwap: pd.Series,
    orb: dict,
    slot_avgs: dict,
    bars_5_eth: pd.DataFrame,
    cfg: dict,
    profile_id: str,
    or_end: time,
    cancel_t: time,
) -> tuple[list[Signal], list[Reject]]:
    signals: list[Signal] = []
    rejects: list[Reject] = []
    tick = _tick(cfg, symbol)
    long = side == "long"
    orh, orl, mid, w = orb["ORH"], orb["ORL"], orb["Mid"], orb["W"]
    break_level = orh if long else orl
    touch_level = orh + float(cfg["pullback"]["touch_offset_w"]) * w if long else orl - float(cfg["pullback"]["touch_offset_w"]) * w
    window = int(cfg["pullback"]["window_bars"])
    body_min = float(cfg["impulse"]["body_to_range_min"])
    close_loc = float(cfg["impulse"]["close_location_min"])
    vol_mult = float(cfg["impulse"]["volume_vs_avg_min"])
    vwap_lb = int(cfg["impulse"]["vwap_lookback_bars"])
    ema_on = bool(cfg.get("ema_filter", {}).get("enabled", True))
    ema_fast_p = int(cfg.get("ema_filter", {}).get("fast", 9))
    ema_slow_p = int(cfg.get("ema_filter", {}).get("slow", 20))
    max_stop_w = float(cfg["pullback"]["max_stop_distance_w"])

    # bars after OR
    post = df[df.index.time >= or_end]
    if post.empty:
        return signals, rejects

    i = 0
    idx_list = list(post.index)
    while i < len(idx_list):
        ts = idx_list[i]
        if ts.time() >= cancel_t:
            break
        row = post.loc[ts]
        # need previous close for fresh break — use full df
        loc = df.index.get_loc(ts)
        if isinstance(loc, slice) or not isinstance(loc, int):
            i += 1
            continue
        if loc == 0:
            i += 1
            continue
        prev = df.iloc[loc - 1]
        o, h, l, c, v = float(row.open), float(row.high), float(row.low), float(row.close), float(row.volume)
        rng = h - l
        if rng <= 0:
            i += 1
            continue

        # Impulse
        if long:
            fresh = c > break_level and float(prev.close) <= break_level
            direction_ok = c > o and c > float(vwap.get(ts, c))
            close_loc_ok = (c - l) / rng >= close_loc
            vwap_slope_ok = True
            if ts in vwap.index:
                v_now = float(vwap.loc[ts])
                # three bars earlier in vwap series
                v_pos = list(vwap.index).index(ts) if ts in vwap.index else -1
                if v_pos >= vwap_lb:
                    v_old = float(vwap.iloc[v_pos - vwap_lb])
                    vwap_slope_ok = v_now > v_old
                else:
                    vwap_slope_ok = False
        else:
            fresh = c < break_level and float(prev.close) >= break_level
            direction_ok = c < o and c < float(vwap.get(ts, c))
            close_loc_ok = (h - c) / rng >= close_loc
            vwap_slope_ok = True
            if ts in vwap.index:
                v_pos = list(vwap.index).index(ts)
                if v_pos >= vwap_lb:
                    v_now = float(vwap.iloc[v_pos])
                    v_old = float(vwap.iloc[v_pos - vwap_lb])
                    vwap_slope_ok = v_now < v_old
                else:
                    vwap_slope_ok = False

        body_ok = abs(c - o) / rng >= body_min
        slot = ts.time().replace(second=0, microsecond=0)
        avg_v = slot_avgs.get(slot)
        vol_ok = avg_v is not None and v >= vol_mult * avg_v

        if not (fresh and direction_ok and close_loc_ok and vwap_slope_ok and body_ok and vol_ok):
            i += 1
            continue

        impulse_ts = ts
        impulse_vol = v
        # Pullback window: next `window` bars
        touched = False
        true_pullback = False
        cancelled = ""
        signal: Signal | None = None
        for j in range(1, window + 1):
            if i + j >= len(idx_list):
                break
            pts = idx_list[i + j]
            if pts.time() >= cancel_t:
                break
            prow = post.loc[pts]
            po, ph, pl, pc, pv = (
                float(prow.open),
                float(prow.high),
                float(prow.low),
                float(prow.close),
                float(prow.volume),
            )
            if long:
                if pl <= touch_level:
                    touched = True
                if pc < mid:
                    cancelled = "close_through_mid"
                    break
                # Signal may use true_pullback only from an EARLIER bar (§5.3: after impulse, before signal)
                if touched and true_pullback and pc > po and pc > orh:
                    # pullback bars: first after impulse through signal inclusive
                    pb = post.loc[idx_list[i + 1] : pts]
                    if pb.empty:
                        continue
                    if float(pb["volume"].mean()) >= impulse_vol:
                        rejects.append(
                            Reject(day, symbol, "pullback_volume_not_less", "signal", side=side)
                        )
                        continue
                    if ema_on:
                        e9 = ema_at(bars_5_eth, pts, ema_fast_p)
                        e20 = ema_at(bars_5_eth, pts, ema_slow_p)
                        if e9 is None or e20 is None or not (e9 > e20):
                            rejects.append(Reject(day, symbol, "ema_filter", "signal", side=side))
                            continue
                    # stop / entry
                    stop = _to_tick(float(pb["low"].min()), tick) - tick
                    entry_stop = _to_tick(ph, tick) + tick
                    if (entry_stop - stop) > max_stop_w * w:
                        cancelled = "stop_distance_gt_maxW"
                        break
                    signal = Signal(
                        date=day,
                        symbol=symbol,
                        side="long",
                        impulse_ts=impulse_ts.to_pydatetime(),
                        signal_ts=pts.to_pydatetime(),
                        orh=orh,
                        orl=orl,
                        mid=mid,
                        w=w,
                        stop_price=stop,
                        entry_stop=entry_stop,
                        profile_id=profile_id,
                    )
                    break
                prior_close = float(post.loc[idx_list[i + j - 1]].close)
                if pc < prior_close:
                    true_pullback = True
            else:
                if ph >= touch_level:
                    touched = True
                if pc > mid:
                    cancelled = "close_through_mid"
                    break
                if touched and true_pullback and pc < po and pc < orl:
                    pb = post.loc[idx_list[i + 1] : pts]
                    if pb.empty:
                        continue
                    if float(pb["volume"].mean()) >= impulse_vol:
                        rejects.append(
                            Reject(day, symbol, "pullback_volume_not_less", "signal", side=side)
                        )
                        continue
                    if ema_on:
                        e9 = ema_at(bars_5_eth, pts, ema_fast_p)
                        e20 = ema_at(bars_5_eth, pts, ema_slow_p)
                        if e9 is None or e20 is None or not (e9 < e20):
                            rejects.append(Reject(day, symbol, "ema_filter", "signal", side=side))
                            continue
                    stop = _to_tick(float(pb["high"].max()), tick) + tick
                    entry_stop = _to_tick(pl, tick) - tick
                    if (stop - entry_stop) > max_stop_w * w:
                        cancelled = "stop_distance_gt_maxW"
                        break
                    signal = Signal(
                        date=day,
                        symbol=symbol,
                        side="short",
                        impulse_ts=impulse_ts.to_pydatetime(),
                        signal_ts=pts.to_pydatetime(),
                        orh=orh,
                        orl=orl,
                        mid=mid,
                        w=w,
                        stop_price=stop,
                        entry_stop=entry_stop,
                        profile_id=profile_id,
                    )
                    break
                prior_close = float(post.loc[idx_list[i + j - 1]].close)
                if pc > prior_close:
                    true_pullback = True

        if cancelled:
            stage = "pullback" if cancelled == "close_through_mid" else "signal"
            rejects.append(Reject(day, symbol, cancelled, stage, side=side))
        elif signal is not None:
            signals.append(signal)
        i += 1

    return signals, rejects
