"""Paper-trading live service on delayed Yahoo data (§8.3)."""

from __future__ import annotations

import json
import logging
import sys
import tempfile
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

import pandas as pd

from orb_pullback.atomic_io import atomic_write_json
from orb_pullback.backtest import prepare_history
from orb_pullback.calendar_events import EventCalendar
from orb_pullback.config import config_hash, load_config, lock_time_et, rules_lock_mismatch
from orb_pullback.data.accumulate import accumulate_available, persist_session_bars
from orb_pullback.data.loader import fetch_instrument_bars
from orb_pullback.data.session import ET, align_to_grid, filter_rth
from orb_pullback.data.store import list_saved_dates, load_session, save_session
from orb_pullback.day_runner import run_day
from orb_pullback.live.context_builder import build_day_context, eligible_trade_session_count
from orb_pullback.live.guards import (
    apply_live_entry_guards,
    entries_cutover_ts,
    mark_drawdown_warn,
)
from orb_pullback.live.state import (
    LiveState,
    forward_lock_path,
    is_day_locked,
    load_state,
    lock_forward_day,
    save_heartbeat,
    save_state,
)
from orb_pullback.report.artifacts import (
    archive_voided_forward_sample,
    save_day_annotation,
    update_forward_summary,
)
from orb_pullback.report.journals import write_rejects, write_trades
from orb_pullback.signals.engine import DayContext
from orb_pullback.signals.types import Trade

# Recalc blocks that a later poll can clear; besides these, "eligible_sessions<N".
_TRANSIENT_BLOCKS = ("no_event_calendar", "atr_unavailable", "volumes_unreliable")
# How long post-session data may stay bad before the day is recorded as unrecoverable.
_RETRY_HOURS = 48
_STALE_POLLS_TO_LATCH = 3


def _official_config():
    """Live/forward always use locked overlay (never Explore draft)."""
    return load_config(source="locked")


def _official_hash() -> str:
    return config_hash(source="locked")


def _rules_lock_path() -> Path:
    cfg = _official_config()
    return Path(cfg["paths"]["state_dir"]) / "rules_lock.json"


def _rules_lock_ok() -> tuple[bool, str]:
    """Forward append requires a lock matching current config and pre-lock calendar (§9.2)."""
    path = _rules_lock_path()
    if not path.exists():
        return False, "rules_lock missing — run scripts/lock_rules.py before forward sample"
    reason = rules_lock_mismatch(json.loads(path.read_text(encoding="utf-8")))
    return not reason, reason


def _rules_lock_start_date() -> date | None:
    """First ET date of the forward sample; a lock at/after the RTH open skips that day."""
    path = _rules_lock_path()
    if not path.exists():
        return None
    locked_at = lock_time_et(json.loads(path.read_text(encoding="utf-8")))
    if locked_at is None:
        return None
    start = locked_at.date()
    if locked_at.time() >= dtime.fromisoformat(_official_config()["session"]["rth_start"]):
        start += timedelta(days=1)
        while start.weekday() >= 5:
            start += timedelta(days=1)
    return start


def _record_unrecoverable(session_date: date, instrument: str, reason: str) -> None:
    from orb_pullback.atomic_io import atomic_write_text

    cfg = _official_config()
    unrec = Path(cfg["paths"]["reports_dir"]) / "unrecoverable_days.csv"
    line = f"{session_date.isoformat()},{instrument},{reason}\n"
    if not unrec.exists():
        atomic_write_text(unrec, "date,instrument,reason\n" + line)
        return
    text = unrec.read_text(encoding="utf-8")
    if session_date.isoformat() not in text:
        atomic_write_text(unrec, text + line)


def _archive_forward_on_rules_mismatch() -> None:
    """Void the old forward sample. Does NOT auto-relock — operator must run lock_rules.py."""
    fl = forward_lock_path()
    old = json.loads(fl.read_text(encoding="utf-8")) if fl.exists() else {}
    # Once per mismatch: same config and lock, and no forward day appended since.
    marker = {"last_archived_config_hash": _official_hash(), "last_archived_lock": _current_lock_gen()}
    appended = any(n.startswith("official_forward_recalc") for n in old.get("notes", {}).values())
    if not appended and old.get("reset_reason") == "rules_changed" and marker.items() <= old.items():
        return

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    moved = archive_voided_forward_sample(stamp=stamp)
    for dest in moved:
        log.warning("archived forward artifact -> %s (rules changed)", dest)

    # archive_voided may have renamed forward_lock.json; rewrite a fresh empty lock.
    atomic_write_json(
        fl,
        {"locked_days": [], "notes": {}, "reset_reason": "rules_changed", "reset_at": stamp, **marker},
    )
    log.error(
        "rules/config hash mismatch — forward sample archived. "
        "Run: python scripts/lock_rules.py  then restart live."
    )

log = logging.getLogger("orb_pullback.live")


def _now_et() -> datetime:
    return datetime.now(tz=ET)


def _current_lock_gen() -> str | None:
    path = _rules_lock_path()
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8")).get("locked_at_utc")


def _save_state_if_lock_stable(state: LiveState, poll_lock_gen: str | None) -> bool:
    """Persist live state only if rules_lock was not rewritten mid-poll."""
    if _current_lock_gen() != poll_lock_gen:
        log.warning("rules_lock changed mid-poll — discarding live state write")
        return False
    save_state(state)
    return True


def _closed_5m_bars(df: pd.DataFrame) -> pd.DataFrame:
    """
    A bar is closed once the next 5m bar exists in the feed (§3.1).

    Yahoo's last bar is still forming. Only after RTH end, when no next bar will
    come, is it taken by the clock (bar open + 5m30s).
    """
    if df.empty:
        return df
    out = df.sort_index()
    last = out.index[-1]
    now = _now_et()
    rth_end = dtime.fromisoformat(_official_config()["session"]["rth_end"])
    session_over = now >= datetime.combine(last.date(), rth_end, tzinfo=ET)
    if session_over and now >= last + timedelta(minutes=5, seconds=30):
        return out
    return out.iloc[:-1]


def _append_forward_trade(trade: Trade, instrument: str) -> None:
    cfg = _official_config()
    path = Path(cfg["paths"]["reports_dir"]) / f"trades_{instrument}_forward.csv"
    existing: list[Trade] = []
    if path.exists():
        import pandas as pd

        df = pd.read_csv(path)
        # rewrite full file with new row appended via journals helper after merge
        from datetime import datetime as dt

        for _, r in df.iterrows():
            existing.append(
                Trade(
                    date=date.fromisoformat(str(r["date"])),
                    side=r["side"],
                    orh=float(r["orh"]),
                    orl=float(r["orl"]),
                    entry_time=pd.Timestamp(r["entry_time"]).to_pydatetime(),
                    entry_price=float(r["entry_price"]),
                    stop=float(r["stop"]),
                    take=float(r["take"]),
                    exit_time=pd.Timestamp(r["exit_time"]).to_pydatetime(),
                    exit_price=float(r["exit_price"]),
                    exit_reason=str(r["exit_reason"]),
                    contracts=int(r["contracts"]),
                    pnl_dollars=float(r["pnl_dollars"]),
                    r_multiple=float(r["r_multiple"]),
                    event_source=r["event_source"],
                    marked=str(r.get("marked", "") or ""),
                )
            )
    # de-dupe by entry_time
    key = trade.entry_time.isoformat()
    existing = [t for t in existing if t.entry_time.isoformat() != key]
    existing.append(trade)
    existing.sort(key=lambda t: t.entry_time)
    warn_r = float(cfg["limits"]["drawdown_warn_r"])
    mark_drawdown_warn(existing, warn_r=warn_r)
    write_trades(path, existing, instrument, sample="forward")


def _refresh_today_bars(instrument: str, session_date: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    df5 = fetch_instrument_bars(instrument, "5m", session_date, session_date)
    df1 = fetch_instrument_bars(instrument, "1m", session_date, session_date)
    day5 = filter_rth(df5, session_date)
    day1 = filter_rth(df1, session_date, bar_minutes=1)
    return day5, day1


def post_session_recalc(instrument: str, session_date: date, live_snapshot: LiveState) -> None:
    """Official forward sample: reload day, save, run same day_runner, lock forever."""
    if is_day_locked(session_date):
        log.info("day %s already locked — skip", session_date)
        return

    cfg = _official_config()
    cal = EventCalendar()
    excl, reason = cal.is_excluded(session_date, "trade")
    if excl and any(x in reason for x in ("SHORT_SESSION",)):
        # Known closed/short day — lock as excluded, do not treat as unrecoverable fetch miss.
        lock_forward_day(session_date, note=f"calendar_excluded:{reason}")
        log.info("locked excluded calendar day %s (%s)", session_date, reason)
        return

    ok_lock, lock_msg = _rules_lock_ok()
    if not ok_lock:
        if "mismatch" in lock_msg:
            _archive_forward_on_rules_mismatch()
        log.error("refusing forward append: %s", lock_msg)
        return

    lock_start = _rules_lock_start_date()
    if lock_start is not None and session_date < lock_start:
        # Pre-lock sessions belong to history, not the official forward sample (§9.2).
        lock_forward_day(session_date, note=f"pre_lock_history_only(lock_start={lock_start})")
        log.info("skip forward for %s (before rules lock %s)", session_date, lock_start)
        return

    # Reload from Yahoo and persist
    try:
        day5, day1 = _refresh_today_bars(instrument, session_date)
    except Exception as exc:  # noqa: BLE001
        log.warning("post-session fetch failed %s: %s — will retry next poll", session_date, exc)
        return

    age_hours = (_now_et() - datetime.combine(session_date, dtime(16, 20), tzinfo=ET)).total_seconds() / 3600.0
    if day5.empty:
        if age_hours >= _RETRY_HOURS:
            _record_unrecoverable(session_date, instrument, "empty_5m_reload")
        log.warning("empty 5m reload for %s — defer lock", session_date)
        return

    aligned, missing = align_to_grid(day5, session_date)
    present = aligned.dropna(subset=["close"])
    expected = int(cfg["session"]["bars_per_session"])
    # Defer while Yahoo may still deliver the tail — never lock a short grid.
    if len(present) < expected:
        if age_hours < _RETRY_HOURS:
            log.warning(
                "incomplete session %s bars=%s/%s missing=%s — defer lock",
                session_date,
                len(present),
                expected,
                len(missing),
            )
            return
        # After 48h still short: classify as unrecoverable gap day, run gap rules, then lock.
        _record_unrecoverable(session_date, instrument, f"incomplete_grid_{len(present)}_of_{expected}")
        log.warning("locking incomplete %s after retries as gap session", session_date)

    # Merge with disk so a short Yahoo reload cannot shrink a saved session.
    from orb_pullback.data.accumulate import _save_merged

    _save_merged(instrument, "5m", session_date, present, missing)
    present = load_session(instrument, "5m", session_date)
    if present is None or present.empty:
        log.warning("merge left empty 5m for %s — defer lock", session_date)
        return
    present = present.dropna(subset=["close"])
    if not day1.empty:
        _save_merged(instrument, "1m", session_date, day1)
        day1 = load_session(instrument, "1m", session_date) or day1
    else:
        # Yahoo's 1m window is shorter than the catch-up range; use the saved copy.
        saved_1m = load_session(instrument, "1m", session_date)
        if saved_1m is not None:
            day1 = saved_1m

    ctx, _, block = build_day_context(
        instrument, session_date, present, day1 if not day1.empty else None, complete_session=True
    )
    # Never lock on a transient failure; calendar exclusions are final and lock below.
    note = "official_forward_recalc"
    if block == "volumes_unreliable" and age_hours >= _RETRY_HOURS:
        _record_unrecoverable(session_date, instrument, block)
        note = f"{note}:excluded:{block}"
    elif block in _TRANSIENT_BLOCKS or block.startswith("eligible_sessions"):
        log.warning("recalc %s blocked:%s — defer lock", session_date, block)
        return
    day_run = run_day(
        instrument=instrument,
        session_date=session_date,
        bars_5m=present,
        bars_1m=day1 if not day1.empty else None,
        ctx=ctx,
        sample="forward",
    )
    day_run.sample = "forward"
    save_day_annotation(day_run)
    if day_run.open_position is not None:
        log.error("position still open after recalc %s — not locking, will retry", session_date)
        return

    warn_r = float(cfg["limits"]["drawdown_warn_r"])
    mark_drawdown_warn(day_run.trades, warn_r=warn_r)
    for t in day_run.trades:
        _append_forward_trade(t, instrument)

    live_trades = live_snapshot.trades_today
    had_live = bool(live_snapshot.session_date == session_date.isoformat() and (
        live_trades or live_snapshot.phase not in {"idle", ""}
    ))
    recalc_keys = {t.entry_time.isoformat() for t in day_run.trades}
    live_keys = {t.get("entry_time") for t in live_trades}
    diffs = []
    if not had_live:
        diffs.append({"type": "no_live_snapshot", "explain": "Service did not run a live book for this session."})
    elif live_keys != recalc_keys:
        diffs.append(
            {
                "type": "trade_set_mismatch",
                "live": sorted(x for x in live_keys if x),
                "recalc": sorted(recalc_keys),
                "explain": "Live path used streaming closed bars; official sample is full-day reload.",
            }
        )
    diff_path = Path(cfg["paths"]["reports_dir"]) / f"live_recalc_diff_{session_date.isoformat()}.json"
    atomic_write_json(
        diff_path,
        {
            "date": session_date.isoformat(),
            "block": block,
            "diffs": diffs,
            "live_trades": live_trades,
            "recalc_trades": [t.entry_time.isoformat() for t in day_run.trades],
            "rejects": [{"stage": r.stage, "reason": r.reason} for r in day_run.rejects],
            "live_snapshot_phase": live_snapshot.phase,
            "live_snapshot_message": live_snapshot.message,
        },
    )

    rej_path = Path(cfg["paths"]["reports_dir"]) / f"rejects_{instrument}_forward.csv"
    write_rejects(rej_path, day_run.rejects, instrument, append=True)
    update_forward_summary(day_run, block=block)

    lock_forward_day(session_date, note=note)
    log.info("locked forward day %s trades=%s", session_date, len(day_run.trades))


def _day_done(state: LiveState, cfg: dict) -> bool:
    limits = cfg["limits"]
    return state.trades_count >= int(limits["max_trades_per_day"]) or (
        state.won_today and bool(limits["stop_after_winning_day"])
    )


def _update_live_from_day_run(state: LiveState, day_run) -> None:
    """Replay closed trades, then open position or clear dead orders (§8.3)."""
    cfg = _official_config()
    warn_r = float(cfg["limits"]["drawdown_warn_r"])
    mark_drawdown_warn(day_run.trades, warn_r=warn_r)
    for t in day_run.trades:
        entry_key = t.entry_time.isoformat()
        if any(x.get("entry_time") == entry_key for x in state.trades_today):
            continue
        state.trades_today.append(
            {
                "side": t.side,
                "entry_time": entry_key,
                "exit_time": t.exit_time.isoformat(),
                "entry_price": t.entry_price,
                "exit_price": t.exit_price,
                "stop": t.stop,
                "take": t.take,
                "exit_reason": t.exit_reason,
                "r_multiple": t.r_multiple,
                "pnl_dollars": t.pnl_dollars,
                "marked": t.marked,
            }
        )
        if t.pnl_dollars > 0:
            state.won_today = True

    peak = 0.0
    cum = 0.0
    for row in state.trades_today:
        cum += float(row["r_multiple"])
        peak = max(peak, cum)
        if peak - cum >= warn_r and "DD_WARN_10R" not in str(row.get("marked") or ""):
            row["marked"] = (str(row.get("marked") or "") + "|DD_WARN_10R").strip("|")

    state.trades_count = len(state.trades_today)
    state.day_pnl_r = sum(float(x["r_multiple"]) for x in state.trades_today)

    if day_run.open_position is not None:
        t = day_run.open_position
        state.phase = "position"
        state.position = {
            "side": t.side,
            "entry_time": t.entry_time.isoformat(),
            "entry_price": t.entry_price,
            "stop": t.stop,
            "take": t.take,
            "marked": t.marked,
        }
        state.order = None
        state.setup = None
        return

    working = day_run.working_order
    state.position = None
    if working is not None and not _day_done(state, cfg):
        state.phase = "order"
        state.setup = {
            "side": working.side,
            "signal_time": working.signal_time.isoformat(),
            "entry_stop": working.entry_stop,
            "stop": working.stop,
        }
        state.order = state.setup
        return

    state.order = None
    state.setup = None
    state.phase = "day_done" if _day_done(state, cfg) else "idle"


def poll_once(state: LiveState) -> LiveState:
    cfg = _official_config()
    instrument = state.instrument or cfg["live"]["instrument"]
    now = _now_et()
    session_date = now.date()
    # Globex evening after 18:00 belongs to next trade date for equities RTH next morning —
    # for RTH strategy we only trade 9:30-16:00 ET calendar date.
    state.instrument = instrument
    poll_lock_gen = _current_lock_gen()

    if state.session_date != session_date.isoformat():
        state = LiveState(instrument=instrument, session_date=session_date.isoformat())

    # Keep local candle archive current for MNQ + MES (spec §3.1).
    # Cheap: only fills dates not yet on disk from the recent Yahoo window.
    if not list_saved_dates(instrument, "5m"):
        state.data_status = "bootstrapping_history"
        save_heartbeat({"status": "bootstrap", "ts_utc": datetime.now(timezone.utc).isoformat() + "Z"})
        prepare_history(instrument, force_fetch=True)
    else:
        # Once per ET calendar day: full Yahoo window for MNQ+MES; overwrite until locked.
        if state.last_candle_topup != session_date.isoformat():
            for inst in cfg["instruments"]:
                written = accumulate_available(
                    inst,
                    lookback_calendar_days=60,
                    overwrite_unlocked=True,
                    is_locked=is_day_locked,
                )
                if written:
                    log.info("accumulated new sessions %s: %s", inst, written)
            state.last_candle_topup = session_date.isoformat()
            _save_state_if_lock_stable(state, poll_lock_gen)

    warm = int(cfg["warmup"]["eligible_sessions"])
    elig = eligible_trade_session_count(instrument)
    if elig < warm:
        state.data_status = "warmup"
        state.message = f"eligible sessions {elig}<{warm} — no trading"
        state.phase = "idle"
        _save_state_if_lock_stable(state, poll_lock_gen)
        save_heartbeat(
            {
                "status": "warmup",
                "message": state.message,
                "eligible": elig,
                "yahoo_delay_note": cfg["live"]["yahoo_delay_note"],
                "ts_utc": datetime.now(timezone.utc).isoformat() + "Z",
                "last_bar": state.last_closed_5m,
            }
        )
        return state

    # Catch up: unlocked weekdays past 16:20, only on/after rules-lock start (§9.2).
    recalc_after = dtime.fromisoformat(cfg["session"]["post_session_recalc_after"])
    cal = EventCalendar()
    lock_start = _rules_lock_start_date()
    # From the lock start (today always included, for the pre-lock persist below);
    # without a lock, as far back as the Yahoo 5m window reaches.
    first = min(lock_start, session_date) if lock_start else session_date - timedelta(days=60)
    for back in range((session_date - first).days, -1, -1):  # oldest first
        d = session_date - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        session_finished = (d < session_date) or (d == session_date and now.time() >= recalc_after)
        if not session_finished or is_day_locked(d):
            continue
        if lock_start is not None and d < lock_start:
            # Locked days are never re-fetched, so save today's full session first.
            if d == session_date:
                try:
                    for inst in cfg["instruments"]:
                        persist_session_bars(inst, d, overwrite=True)
                except Exception as exc:  # noqa: BLE001
                    log.warning("persist pre-lock %s failed: %s", d, exc)
                    continue
            lock_forward_day(d, note=f"pre_lock_history_only(lock_start={lock_start})")
            continue
        excl, reason = cal.is_excluded(d, "trade")
        if excl and "SHORT_SESSION" in reason:
            lock_forward_day(d, note=f"calendar_excluded:{reason}")
            continue
        try:
            for inst in cfg["instruments"]:
                persist_session_bars(inst, d, overwrite=not is_day_locked(d))
        except Exception as exc:  # noqa: BLE001
            log.warning("persist catch-up %s failed: %s", d, exc)
            continue
        state.message = f"post-session recalc {d.isoformat()}"
        _save_state_if_lock_stable(state, poll_lock_gen)
        snap = state if d == session_date else LiveState(instrument=instrument, session_date=d.isoformat())
        try:
            post_session_recalc(instrument, d, snap)
        except Exception as exc:  # noqa: BLE001
            log.warning("post-session recalc %s failed: %s — will retry", d, exc)
            continue
        if d == session_date and is_day_locked(d):
            state.message = "post-session recalc done"
            state.data_status = "session_locked"
            _save_state_if_lock_stable(state, poll_lock_gen)

    # During RTH poll
    rth_start = dtime.fromisoformat(cfg["session"]["rth_start"])
    rth_end = dtime.fromisoformat(cfg["session"]["rth_end"])
    in_rth = rth_start <= now.time() <= rth_end

    try:
        day5_raw, day1_raw = _refresh_today_bars(instrument, session_date)
    except Exception as exc:  # noqa: BLE001
        state.data_status = "fetch_error"
        state.message = str(exc)
        _save_state_if_lock_stable(state, poll_lock_gen)
        save_heartbeat(
            {
                "status": "error",
                "message": str(exc),
                "yahoo_delay_note": cfg["live"]["yahoo_delay_note"],
                "ts_utc": datetime.now(timezone.utc).isoformat() + "Z",
            }
        )
        return state

    closed5 = _closed_5m_bars(day5_raw)
    # A feed that ends before an already seen bar is never used for decisions (§3.1).
    regressed = bool(
        not closed5.empty
        and state.last_closed_5m
        and closed5.index[-1] < datetime.fromisoformat(state.last_closed_5m)
    )
    if regressed:
        closed5 = closed5.iloc[:0]
    elif not closed5.empty:
        state.last_closed_5m = closed5.index[-1].isoformat()
    if not day1_raw.empty and not regressed:
        state.last_bar_1m = day1_raw.index[-1].isoformat()

    # Stale / gap checks — latch sticks for the session (§8.3).
    stale = False
    stale_min = int(cfg["live"]["stale_data_warn_minutes"])
    if in_rth:
        # Age runs from the last closed bar's close (from the open if none yet). The
        # closed-bar rule already holds one bar back, so open-based age false-latches.
        if state.last_closed_5m:
            fresh_at = datetime.fromisoformat(state.last_closed_5m) + timedelta(minutes=5)
        else:
            fresh_at = datetime.combine(session_date, rth_start, tzinfo=ET)
        stale = regressed or (now - fresh_at).total_seconds() / 60.0 > stale_min
    state.stale_poll_streak = state.stale_poll_streak + 1 if stale else 0
    stale_now = state.stale_poll_streak >= _STALE_POLLS_TO_LATCH

    if regressed:
        state.data_status = "fetch_error"
        state.message = f"feed ends before last seen bar {state.last_closed_5m} — ignored"
        log.warning(state.message)
    elif stale:
        state.data_status = "stale"
        state.message = f"no new bars >{stale_min}m"
        if stale_now:
            state.message += " — new entries blocked"
        log.warning(state.message)
    elif not in_rth:
        state.data_status = state.data_status or "ok"
    elif closed5.empty:
        state.data_status = "waiting_bars"
        state.message = "waiting for first closed RTH bars"
    else:
        state.data_status = "ok"
    if stale_now:
        tag = f"stale:{session_date}"
        if tag not in state.marked_for_review:
            state.marked_for_review.append(tag)
            state.marked_for_review = state.marked_for_review[-20:]

    if closed5.empty:
        if stale_now:
            apply_live_entry_guards(
                DayContext(
                    session_date=session_date,
                    atr=0.0,
                    avg_or_volume=0.0,
                    avg_slot_volume={},
                    tick_size=float(cfg["instruments"][instrument]["tick_size"]),
                    trade_allowed=False,
                ),
                state,
                volumes_unreliable=False,
                stale_now=True,
                missing_closed=False,
                now=now,
            )
        _save_state_if_lock_stable(state, poll_lock_gen)
        save_heartbeat(
            {
                "status": state.data_status,
                "message": state.message,
                "phase": state.phase,
                "session_date": state.session_date,
                "last_bar": state.last_closed_5m,
                "day_pnl_r": state.day_pnl_r,
                "outage_latch": state.outage_latch,
                "yahoo_delay_note": cfg["live"]["yahoo_delay_note"],
                "ts_utc": datetime.now(timezone.utc).isoformat() + "Z",
                "config_hash": _official_hash(),
            }
        )
        return state

    # Detect gaps only up to the last closed bar (unfinished session ≠ MISSING_BARS).
    grid_so_far = closed5.index
    _, missing = align_to_grid(closed5, session_date, through=grid_so_far[-1])
    missing_closed = list(missing)
    if missing_closed:
        state.message = f"gap in history ({len(missing_closed)} bars) — entries after hole blocked"
        tag = f"gap:{session_date}"
        if tag not in state.marked_for_review:
            state.marked_for_review.append(tag)
            state.marked_for_review = state.marked_for_review[-20:]

    session_complete = now.time() >= dtime.fromisoformat(cfg["session"]["post_session_recalc_after"])
    ctx, _, block = build_day_context(
        instrument,
        session_date,
        closed5,
        day1_raw if not day1_raw.empty else None,
        complete_session=session_complete,
    )
    # Prefer hole list from closed grid so far (§3.2 bar-by-bar via first_gap_ts).
    if missing_closed and ctx.first_gap_ts is None:
        ctx.first_gap_ts = missing_closed[0].to_pydatetime()

    volumes_unreliable = block == "volumes_unreliable"
    ctx, guard_reason = apply_live_entry_guards(
        ctx,
        state,
        volumes_unreliable=volumes_unreliable,
        stale_now=stale_now,
        missing_closed=bool(missing_closed),
        now=now,
    )
    if block:
        state.message = f"blocked:{block}"
        ctx.trade_allowed = False
    elif guard_reason:
        state.message = f"blocked:{guard_reason}"

    # Do NOT clear trade_allowed for day_done — run_day must still reconstruct
    # completed trades for annotations/charts. Limits are enforced inside run_day.
    day_run = run_day(
        instrument=instrument,
        session_date=session_date,
        bars_5m=closed5,
        bars_1m=day1_raw if not day1_raw.empty else None,
        ctx=ctx,
        sample="live",
        block_new_entries_at=entries_cutover_ts(state),
        session_complete=session_complete,
    )
    # Persist live annotation (not official forward)
    save_day_annotation(day_run)
    _update_live_from_day_run(state, day_run)
    if day_run.rejects and not day_run.trades:
        last = day_run.rejects[-1]
        state.message = state.message or f"{last.stage}:{last.reason}"
    if _day_done(state, cfg):
        state.phase = "day_done"

    _save_state_if_lock_stable(state, poll_lock_gen)
    save_heartbeat(
        {
            "status": state.data_status,
            "message": state.message,
            "phase": state.phase,
            "session_date": state.session_date,
            "setup": state.setup,
            "position": state.position,
            "trades_today": state.trades_today,
            "day_pnl_r": state.day_pnl_r,
            "last_bar": state.last_closed_5m,
            "outage_latch": state.outage_latch,
            "gap_block_entries": state.gap_block_entries,
            "yahoo_delay_note": cfg["live"]["yahoo_delay_note"],
            "ts_utc": datetime.now(timezone.utc).isoformat() + "Z",
            "config_hash": _official_hash(),
            "eligible_sessions": elig,
        }
    )
    return state


def _unwritable_dirs(cfg: dict) -> list[str]:
    """Runtime dirs where a temp file can't be created and removed."""
    bad: list[str] = []
    for raw in (cfg["data"]["candles_dir"], cfg["paths"]["state_dir"], cfg["paths"]["reports_dir"]):
        path = Path(raw)
        try:
            path.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path, prefix=".write_check_"):
                pass
        except OSError as exc:
            log.error("directory not writable: %s (%s)", path.resolve(), exc)
            bad.append(str(path))
    return bad


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = _official_config()
    if _unwritable_dirs(cfg):
        sys.exit(1)
    poll = int(cfg["live"]["poll_seconds"])
    log.info(
        "orb-pullback live paper starting (Yahoo delay ~10m, config=%s). No broker orders.",
        _official_hash(),
    )
    # Ensure history present
    try:
        prepare_history(cfg["live"]["instrument"], force_fetch=False)
    except Exception as exc:  # noqa: BLE001
        log.warning("history prepare: %s", exc)

    while True:
        try:
            state = load_state()
            poll_once(state)
        except Exception:
            log.exception("poll failed")
            save_heartbeat(
                {
                    "status": "error",
                    "message": "poll exception — see logs",
                    "ts_utc": datetime.now(timezone.utc).isoformat() + "Z",
                    "yahoo_delay_note": cfg["live"]["yahoo_delay_note"],
                }
            )
        time.sleep(poll)


if __name__ == "__main__":
    main()
