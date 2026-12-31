"""Delayed Yahoo paper trading: the backtest's signal, limit and execution code on arriving candles.

Each poll replays the orders of the session from candles, so a restart or an outage cannot
duplicate or lose anything. What is stored is only the decisions: which signal was taken, with
what size, and why others were not.
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from orb_pullback.atomic_io import atomic_write_json
from orb_pullback.config import is_futures, load_config, resolve_path
from orb_pullback.data import accumulate, universe
from orb_pullback.data.calendars import calendar_problem, refresh_earnings
from orb_pullback.data.loader import RateLimited
from orb_pullback.data.session import parse_hhmm
from orb_pullback.data.store import candle_path, load_bars
from orb_pullback.day_runner import SymbolData, prepare
from orb_pullback.live.recalc import post_session_recalc
from orb_pullback.live.state import (
    load_state,
    order_from_dict,
    order_to_dict,
    save_state,
    signal_id,
)
from orb_pullback.profiles import effective_config, live_profile, load_profile, promote_pending
from orb_pullback.report.journals import trade_to_row
from orb_pullback.risk.limits import Book, prioritize_signals

log = logging.getLogger("orb_pullback.live")

REVIEW_GAP = "восстановлена после перерыва в данных, проверьте"
RECALC_GIVE_UP = timedelta(days=5)


class Clock:
    """Session times of one New York day."""

    def __init__(self, now: datetime, cfg: dict):
        s = cfg["session"]
        self.now, self.today = now, now.date()
        at = lambda key: datetime.combine(self.today, parse_hhmm(s[key]), tzinfo=now.tzinfo)  # noqa: E731
        self.open, self.close = at("rth_start"), at("rth_end")
        self.cancel, self.recalc = at("order_cancel_time"), at("post_session_recalc_after")
        self.weekday = now.weekday() < 5
        self.in_rth = self.weekday and self.open <= now < self.close


# --- candles ----------------------------------------------------------------

_cache: dict[tuple, Any] = {}


def _load(symbol: str, kind: str, cfg: dict) -> pd.DataFrame:
    return _load_stamped(symbol, kind, cfg)[1]


def _load_stamped(symbol: str, kind: str, cfg: dict) -> tuple[int, pd.DataFrame]:
    path = candle_path(symbol, kind, cfg)
    stamp = path.stat().st_mtime_ns if path.exists() else 0
    key = (str(path), "bars")
    if key not in _cache or _cache[key][0] != stamp:
        _cache[key] = (stamp, load_bars(symbol, kind, cfg=cfg))
    return _cache[key]


def closed_bars(bars_5: pd.DataFrame, bars_eth: pd.DataFrame, clock: Clock) -> pd.DataFrame:
    """A candle is closed once a later one exists. The last regular bar is closed by the first
    after-hours bar, or by the clock when Yahoo shows none."""
    if bars_5.empty:
        return bars_5
    last = bars_5.index[-1]
    later = not bars_eth.empty and bars_eth.index[-1] > last
    return bars_5 if later or clock.now - last > timedelta(minutes=45) else bars_5.iloc[:-1]


def _symbol_data(symbol: str, cfg: dict, clock: Clock, profile_id: str) -> tuple[SymbolData, pd.DataFrame]:
    (t5, b5), (_, eth), (t1, b1) = (_load_stamped(symbol, k, cfg) for k in ("5m_rth", "5m_eth", "1m_rth"))
    closed = closed_bars(b5, eth, clock)
    running = clock.now < clock.close
    stamp = (t5, t1, len(closed), clock.today, running, profile_id)
    key = (symbol, "data")
    if key not in _cache or _cache[key][0] != stamp:
        _cache[key] = (stamp, prepare(symbol, closed, eth, b1, cfg, running_day=clock.today if running else None))
    return _cache[key][1], closed


# --- download schedule ------------------------------------------------------


def _due(fetch: dict, key: str, now: datetime, minutes: float) -> bool:
    last = fetch.get(key)
    return last is None or now - datetime.fromisoformat(last) >= timedelta(minutes=minutes) - timedelta(seconds=5)


def _refresh(symbols: list[str], active: set[str], state: dict, clock: Clock, cfg: dict) -> None:
    """Futures every poll, stocks every few minutes; 1m candles only while an order needs them
    (the full 1m history is stored after the session). Slows down when Yahoo refuses."""
    fetch, now = state["fetch"], clock.now
    if fetch.get("backoff_until") and now < datetime.fromisoformat(fetch["backoff_until"]):
        return
    live = cfg["live"]
    futures = [s for s in symbols if is_futures(cfg, s)]
    stocks = [s for s in symbols if not is_futures(cfg, s)]
    trading = clock.weekday and clock.open <= now < clock.cancel + timedelta(minutes=30)
    session = clock.weekday and clock.open - timedelta(minutes=30) <= now < clock.close + timedelta(minutes=30)
    pause = live["equities_poll_minutes"] if trading or active - set(futures) else live["equities_idle_poll_minutes"]
    try:
        if session or _due(fetch, "futures", now, 60):
            accumulate.refresh_symbols(futures, cfg, minutes=(5,))
            fetch["futures"] = now.isoformat()
        if stocks and _due(fetch, "equities", now, pause if session else 24 * 60):
            accumulate.refresh_symbols(stocks, cfg, minutes=(5,))
            fetch["equities"] = now.isoformat()
        if active:
            accumulate.refresh_symbols(sorted(active), cfg, minutes=(1,))
        fetch.pop("backoff_until", None)
        fetch.pop("backoff_minutes", None)
    except RateLimited as exc:
        wait = min(30, 2 * fetch.get("backoff_minutes", 1))
        fetch.update(backoff_minutes=wait, backoff_until=(now + timedelta(minutes=wait)).isoformat())
        log.warning("Yahoo rate limit, next request in %s min: %s", wait, exc)


# --- one poll ---------------------------------------------------------------


def _profile_cfg(profile_id: str, base: dict) -> dict:
    return effective_config(load_profile(profile_id, base), base)


def _open_session(state: dict, clock: Clock, base: dict) -> None:
    """At the first poll of a trading day: switch the pending profile and fix the day's terms."""
    key = clock.today.isoformat()
    if key in state["sessions"] or not clock.in_rth:
        return
    if promote_pending(base, clock.today):
        log.info("Pending profile is now live")
    state["sessions"][key] = {
        "profile_id": live_profile(base)["profile_id"],
        "equity_start": state["live_equity"],
        "orders": [],
        "decisions": {},
        "recalculated": False,
    }


def _replay(record: dict, day: date, cfg: dict, clock: Clock) -> Book:
    """Rebuild the day's book from the stored orders and the candles received so far."""
    orders = [order_from_dict(d) for d in record["orders"]]
    seen = record.setdefault("last_bar", {})
    for o in orders:
        data, _ = _symbol_data(o.signal.symbol, cfg, clock, record["profile_id"])
        bars = data.by_date.get(day)
        if bars is None:
            continue
        o.result = data.run(o.signal, o.units, cfg)
        last, prev = bars.index[-1], seen.get(o.signal.symbol)
        gap = timedelta(minutes=float(cfg["live"]["stale_data_warn_minutes"]))
        alive_in_gap = prev and (not o.result.final or pd.Timestamp(o.result.end_ts) > pd.Timestamp(prev))
        if alive_in_gap and last - pd.Timestamp(prev) > gap and not o.note:
            o.note = REVIEW_GAP
            log.warning("%s: order replayed after a data gap, marked for review", o.signal.symbol)
        seen[o.signal.symbol] = last.isoformat()
    return Book(cfg, "account", record["equity_start"], orders)


def run_once(cfg: dict | None = None, now: datetime | None = None) -> None:
    base = universe.ensure_equity_instruments(cfg or load_config())
    now = now or datetime.now(ZoneInfo(base["session"]["timezone"]))
    clock = Clock(now, base)
    state_dir = resolve_path(base, "paths", "state_dir")
    state = load_state(state_dir / "live_state.json")
    if state["live_equity"] is None:
        state["live_equity"] = float(effective_config(live_profile(base), base)["account_sim"]["starting_equity"])

    if not clock.in_rth or not resolve_path(base, "data", "daily_screen").exists():
        _maintain(state, clock, base)
    _recalculate(state, clock, base)  # first, so a new session starts from the official equity
    _open_session(state, clock, base)

    symbols = universe.scan_symbols(base, clock.today)
    unfinished = {
        s for rec in state["sessions"].values() if not rec["recalculated"] for s in rec.get("active", [])
    }
    _refresh(symbols, unfinished, state, clock, base)
    symbols = [s for s in symbols if candle_path(s, "5m_rth", base).exists()]

    problem = calendar_problem(base, clock.today)
    if problem:
        log.error("%s. Новых входов нет.", problem)

    view: dict[str, Any] = {s: _symbol_view(s, base, clock) for s in symbols}
    key = clock.today.isoformat()
    record = state["sessions"].get(key)
    book = None
    if record and not record["recalculated"]:
        day_cfg = _profile_cfg(record["profile_id"], base)
        book = _replay(record, clock.today, day_cfg, clock)
        _take_signals(book, record, view, symbols, day_cfg, clock, problem)
        record["orders"] = [order_to_dict(o) for o in book.orders]
        record["active"] = sorted({o.signal.symbol for o in book.orders if not o.result.final})
    for sym in view:
        view[sym].setdefault("entry", {"code": "closed"})

    save_state(state_dir / "live_state.json", state)
    atomic_write_json(state_dir / "live_snapshot.json", _snapshot(state, view, book, clock, base, problem))
    # Written last: a stale heartbeat means polls are failing, not only that the process is dead.
    atomic_write_json(
        state_dir / "live_heartbeat.json",
        {
            "ts_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "profile_id": live_profile(base)["profile_id"],
        },
    )


def _symbol_view(symbol: str, cfg: dict, clock: Clock) -> dict:
    bars = _load(symbol, "5m_rth", cfg)
    last = bars.index[-1] if len(bars) else None
    stale = False
    if clock.in_rth:
        step = timedelta(minutes=int(cfg["session"]["bar_minutes"]))
        since = max(last + step, pd.Timestamp(clock.open)) if last is not None else pd.Timestamp(clock.open)
        stale = clock.now - since > timedelta(minutes=float(cfg["live"]["stale_data_warn_minutes"]))
        if stale:
            log.warning("%s: no new candles since %s, no new entries", symbol, last)
    return {"last_bar": last.isoformat() if last is not None else None, "stale": stale}


def _take_signals(
    book: Book, record: dict, view: dict, symbols: list[str], cfg: dict, clock: Clock, calendar_error: str
) -> None:
    """Decide on every signal not decided yet, in the order the signals became known."""
    today, fresh, data = clock.today, [], {}
    for sym in symbols:
        v = view[sym]
        try:
            d, _ = _symbol_data(sym, cfg, clock, record["profile_id"])
            data[sym] = d
            if calendar_error:
                v["entry"] = {"code": "calendar"}
            elif v["stale"]:
                v["entry"] = {"code": "stale"}
            elif today not in d.by_date:
                v["entry"] = {"code": "waiting"}
            elif today not in d.trade_days(cfg):
                v["entry"] = {"code": "warmup"}
            else:
                key = (sym, "signals")
                if key not in _cache or _cache[key][0] is not d:
                    _cache[key] = (d, d.signals(today, cfg, record["profile_id"]))
                signals, rejects = _cache[key][1]
                blocked = next((r.reason for r in rejects if r.stage in ("day_filter", "data")), None)
                v["entry"] = {"code": blocked or "scanning", "signals": len(signals)}
                fresh += [s for s in signals if signal_id(s) not in record["decisions"]]
        except Exception as exc:
            log.exception("%s: signals failed", sym)
            v["error"] = str(exc)

    late = timedelta(minutes=float(cfg["live"]["stale_data_warn_minutes"])) + 2 * book.step
    for sig in prioritize_signals(fresh, cfg, [s for s in symbols if not is_futures(cfg, s)]):
        if clock.now - (sig.signal_ts + book.step) > late:
            reason = "missed_outage"  # seen only after an outage: a real desk could not have taken it
        else:
            reason = book.offer(sig, lambda s, n: data[s.symbol].run(s, n, cfg))
        record["decisions"][signal_id(sig)] = reason
        log.info("%s %s %s: %s", sig.symbol, sig.side, sig.signal_ts, reason or "order placed")

    moment = pd.Timestamp(clock.now)
    for sym in symbols:
        entry = view[sym].get("entry")
        if entry and entry["code"] == "scanning":
            entry["code"] = book.block_reason(book.group(sym), moment) or "scanning"


def _maintain(state: dict, clock: Clock, cfg: dict) -> None:
    """Weekly stock ranking and earnings dates, outside the session."""
    fetch = state["fetch"]
    if not cfg["equities"]["enabled"] or not _due(fetch, "maintenance", clock.now, 6 * 60):
        return
    try:
        if not universe.screen_is_fresh(cfg, clock.today):
            log.info("Stock ranking updated: %s symbols", universe.refresh_screen(cfg))
        unknown = refresh_earnings(universe.equity_top(cfg, clock.today), cfg)
        if unknown:
            log.warning("Earnings dates unknown, not traded: %s", ", ".join(unknown))
    except Exception:
        log.exception("Maintenance failed, will retry")
    fetch["maintenance"] = clock.now.isoformat()


def _recalculate(state: dict, clock: Clock, base: dict) -> None:
    """Official journal for every finished session that does not have one yet, oldest first."""
    for key in sorted(state["sessions"]):
        rec, day = state["sessions"][key], date.fromisoformat(key)
        if rec["recalculated"] or day > clock.today or (day == clock.today and clock.now < clock.recalc):
            continue
        if not _due(rec, "recalc_try", clock.now, 10):
            return
        rec["recalc_try"] = clock.now.isoformat()
        try:
            cfg = _profile_cfg(rec["profile_id"], base)
            symbols = universe.scan_symbols(base, day)
            accumulate.refresh_symbols(symbols, cfg, full=clock.today - day > timedelta(days=3))
            data = {
                s: prepare(s, *(load_bars(s, k, cfg=cfg) for k in ("5m_rth", "5m_eth", "1m_rth")), cfg)
                for s in symbols
                if candle_path(s, "5m_rth", cfg).exists()
            }
            traded = [s for s, d in data.items() if day in d.by_date]
            futures_ok = any(day in data[s].complete for s in traded if is_futures(cfg, s))
            known_short = any(data[s].problems.get(day) == "short_session" for s in traded)
            if not futures_ok and not known_short and clock.today - day < RECALC_GIVE_UP and (traded or day == clock.today):
                log.warning("Session %s is not complete at Yahoo yet, official journal postponed", day)
                return
            orders = _replay(rec, day, cfg, clock).orders
            rank = [s for s in symbols if not is_futures(cfg, s)]
            state["live_equity"] = post_session_recalc(cfg, day, data, rec, orders, rank)
            rec.update(recalculated=True, active=[])
        except RateLimited as exc:
            log.warning("Recalculation of %s postponed: %s", day, exc)
            return
        except Exception:
            log.exception("Recalculation of %s failed, will retry", day)
            return


def _snapshot(state: dict, view: dict, book: Book | None, clock: Clock, base: dict, problem: str) -> dict:
    """Everything the dashboard shows, already decided here."""
    profile = live_profile(base)
    out: dict[str, Any] = {
        "ts": clock.now.isoformat(),
        "profile_id": profile["profile_id"],
        "session": clock.today.isoformat(),
        "blocked": problem or None,
        "backoff_until": state["fetch"].get("backoff_until"),
        "equity": state["live_equity"],
        "symbols": view,
        "orders": [],
        "limits": {},
    }
    if book is None:
        return out
    moment = pd.Timestamp(clock.now)
    out["equity"] = book.equity_at(moment)
    for group in ("futures", "equities"):
        out["limits"][group] = {
            **book.usage(group, moment),
            "max_trades": int(book.cfg["limits"]["max_trades_per_day"]),
            "max_open": book.max_open(group),
        }
    for o in book.orders:
        s, r = o.signal, o.result
        row = trade_to_row(r.trade) if r.trade else {
            "date": s.date.isoformat(),
            "symbol": s.symbol,
            "side": s.side,
            "impulse_ts": s.impulse_ts.isoformat(),
            "signal_ts": s.signal_ts.isoformat(),
            "entry_ts": r.entry_ts.isoformat() if r.entry_ts else None,
            "entry_price": r.entry_price,
            "stop_price": s.stop_price,
            "take_price": r.take_price,
            "contracts": o.units,
        }
        out["orders"].append({**row, "status": r.status, "entry_stop": s.entry_stop, "note": o.note})
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # misses are reported once, by us
    cfg = load_config()
    poll = int(cfg["live"]["poll_seconds"])
    log.info("Live paper starting; poll=%ss; %s", poll, cfg["live"]["yahoo_delay_note"])
    while True:
        started = time.monotonic()
        try:
            run_once()
        except Exception:
            log.exception("run_once failed")
        time.sleep(max(5.0, poll - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
