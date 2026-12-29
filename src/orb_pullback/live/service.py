"""Paper-trading live service on delayed Yahoo data (§8.3)."""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from orb_pullback.atomic_io import atomic_write_json
from orb_pullback.backtest import prepare_history
from orb_pullback.config import config_hash, load_config
from orb_pullback.data.loader import fetch_instrument_bars
from orb_pullback.data.session import ET, align_to_grid, filter_rth
from orb_pullback.data.store import list_saved_dates, load_session, save_session
from orb_pullback.day_runner import run_day
from orb_pullback.live.context_builder import build_day_context, eligible_trade_session_count
from orb_pullback.live.state import (
    LiveState,
    is_day_locked,
    load_state,
    lock_forward_day,
    save_heartbeat,
    save_state,
)
from orb_pullback.report.artifacts import save_day_annotation
from orb_pullback.report.journals import write_rejects, write_trades
from orb_pullback.signals.types import Trade

log = logging.getLogger("orb_pullback.live")


def _now_et() -> datetime:
    return datetime.now(tz=ET)


def _closed_5m_bars(df: pd.DataFrame) -> pd.DataFrame:
    """A bar is closed when the next grid bar exists (or session past its end)."""
    if df.empty:
        return df
    out = df.sort_index()
    if len(out) < 2:
        # if wall clock past bar end + small buffer, treat last as closed
        last = out.index[-1]
        if _now_et() >= last + timedelta(minutes=5, seconds=30):
            return out
        return out.iloc[0:0]
    # all but last are closed; last closed if next would have started and we're past it
    last = out.index[-1]
    if _now_et() >= last + timedelta(minutes=5, seconds=30):
        return out
    return out.iloc[:-1]


def _append_forward_trade(trade: Trade, instrument: str) -> None:
    cfg = load_config()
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
    write_trades(path, existing, instrument, sample="forward")


def _refresh_today_bars(instrument: str, session_date: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    df5 = fetch_instrument_bars(instrument, "5m", session_date, session_date)
    df1 = fetch_instrument_bars(instrument, "1m", session_date, session_date)
    day5 = filter_rth(df5, session_date)
    day1 = filter_rth(df1, session_date)
    return day5, day1


def post_session_recalc(instrument: str, session_date: date, live_snapshot: LiveState) -> None:
    """Official forward sample: reload day, save, run same day_runner, lock forever."""
    if is_day_locked(session_date):
        log.info("day %s already locked — skip", session_date)
        return

    cfg = load_config()
    # Reload from Yahoo and persist
    day5, day1 = _refresh_today_bars(instrument, session_date)
    if day5.empty:
        lock_forward_day(session_date, note="unrecoverable_empty_reload")
        unrec = Path(cfg["paths"]["reports_dir"]) / "unrecoverable_days.csv"
        line = f"{session_date.isoformat()},{instrument},empty_reload\n"
        if not unrec.exists():
            unrec.write_text("date,instrument,reason\n" + line, encoding="utf-8")
        else:
            unrec.write_text(unrec.read_text(encoding="utf-8") + line, encoding="utf-8")
        return

    aligned, missing = align_to_grid(day5, session_date)
    present = aligned.dropna(subset=["close"])
    save_session(instrument, "5m", session_date, present, missing)
    if not day1.empty:
        save_session(instrument, "1m", session_date, day1, None)

    ctx, _, block = build_day_context(instrument, session_date, present, day1)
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

    for t in day_run.trades:
        _append_forward_trade(t, instrument)

    # Diff vs live snapshot
    live_trades = live_snapshot.trades_today
    recalc_keys = {t.entry_time.isoformat() for t in day_run.trades}
    live_keys = {t.get("entry_time") for t in live_trades}
    diffs = []
    if live_keys != recalc_keys:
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
        },
    )

    # Append rejects journal
    rej_path = Path(cfg["paths"]["reports_dir"]) / f"rejects_{instrument}_forward.csv"
    write_rejects(rej_path, day_run.rejects, instrument, append=True)

    lock_forward_day(session_date, note="official_forward_recalc")
    log.info("locked forward day %s trades=%s", session_date, len(day_run.trades))


def _update_live_from_day_run(state: LiveState, day_run) -> None:
    if day_run.setups and not day_run.trades:
        s = day_run.setups[0]
        state.phase = "order"
        state.setup = {
            "side": s.side,
            "signal_time": s.signal_time.isoformat(),
            "entry_stop": s.entry_stop,
            "stop": s.stop,
        }
        state.order = state.setup
        state.position = None
    if day_run.trades:
        t = day_run.trades[-1]
        open_pos = t.exit_reason == ""  # always closed in batch runner
        state.phase = "day_done" if (state.won_today or state.trades_count >= 2) else "idle"
        state.position = None
        state.order = None
        # merge trades
        entry_key = t.entry_time.isoformat()
        if not any(x.get("entry_time") == entry_key for x in state.trades_today):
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
                }
            )
            state.trades_count = len(state.trades_today)
            state.day_pnl_r = sum(float(x["r_multiple"]) for x in state.trades_today)
            if t.pnl_dollars > 0:
                state.won_today = True
                state.phase = "day_done"


def poll_once(state: LiveState) -> LiveState:
    cfg = load_config()
    instrument = state.instrument or cfg["live"]["instrument"]
    now = _now_et()
    session_date = now.date()
    # Globex evening after 18:00 belongs to next trade date for equities RTH next morning —
    # for RTH strategy we only trade 9:30-16:00 ET calendar date.
    state.instrument = instrument

    if state.session_date != session_date.isoformat():
        state = LiveState(instrument=instrument, session_date=session_date.isoformat())

    # Bootstrap history once
    if not list_saved_dates(instrument, "5m"):
        state.data_status = "bootstrapping_history"
        save_heartbeat({"status": "bootstrap", "ts": now.isoformat()})
        prepare_history(instrument, force_fetch=True)

    warm = int(cfg["warmup"]["eligible_sessions"])
    elig = eligible_trade_session_count(instrument)
    if elig < warm:
        state.data_status = "warmup"
        state.message = f"eligible sessions {elig}<{warm} — no trading"
        state.phase = "idle"
        save_state(state)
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

    # Post-session official recalc
    recalc_after = dtime.fromisoformat(cfg["session"]["post_session_recalc_after"])
    if now.time() >= recalc_after and state.session_date == session_date.isoformat():
        if not is_day_locked(session_date):
            state.message = "post-session recalc in progress"
            save_state(state)
            post_session_recalc(instrument, session_date, state)
            state.message = "post-session recalc done"
            state.data_status = "session_locked"
            save_state(state)

    # During RTH poll
    rth_start = dtime.fromisoformat(cfg["session"]["rth_start"])
    rth_end = dtime.fromisoformat(cfg["session"]["rth_end"])
    in_rth = rth_start <= now.time() <= rth_end

    try:
        day5_raw, day1_raw = _refresh_today_bars(instrument, session_date)
    except Exception as exc:  # noqa: BLE001
        state.data_status = "fetch_error"
        state.message = str(exc)
        save_state(state)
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
    if not closed5.empty:
        state.last_closed_5m = closed5.index[-1].isoformat()
    if not day1_raw.empty:
        state.last_bar_1m = day1_raw.index[-1].isoformat()

    # Stale data check
    stale_min = int(cfg["live"]["stale_data_warn_minutes"])
    if in_rth and not closed5.empty:
        age = (now - closed5.index[-1].to_pydatetime()).total_seconds() / 60.0
        if age > stale_min:
            state.gap_block_entries = True
            state.data_status = "stale"
            state.message = f"no new bars >{stale_min}m — new entries blocked"
            log.warning(state.message)
        else:
            state.gap_block_entries = False
            state.data_status = "ok"
    elif in_rth and closed5.empty:
        state.data_status = "waiting_bars"
        state.message = "waiting for first closed RTH bars"
    else:
        state.data_status = state.data_status or "ok"

    if closed5.empty:
        save_state(state)
        save_heartbeat(
            {
                "status": state.data_status,
                "message": state.message,
                "phase": state.phase,
                "session_date": state.session_date,
                "last_bar": state.last_closed_5m,
                "day_pnl_r": state.day_pnl_r,
                "yahoo_delay_note": cfg["live"]["yahoo_delay_note"],
                "ts_utc": datetime.now(timezone.utc).isoformat() + "Z",
                "config_hash": config_hash(),
            }
        )
        return state

    # Detect gaps in closed grid so far
    grid_so_far = closed5.index
    full_grid, missing = align_to_grid(closed5, session_date)
    # only missing timestamps that should already have closed
    missing_closed = [m for m in missing if m <= grid_so_far[-1]]
    if missing_closed:
        state.gap_block_entries = True
        state.message = f"gap in history ({len(missing_closed)} bars) — new entries blocked"
        state.marked_for_review.append(f"gap:{session_date}")

    ctx, _, block = build_day_context(instrument, session_date, closed5, day1_raw)
    if state.gap_block_entries:
        # Spec: gaps → no new entries; open risk managed via day_runner gap flag.
        ctx.gap_before_entry = True

    if block:
        state.message = f"blocked:{block}"
        ctx.trade_allowed = False

    if state.won_today or state.trades_count >= int(cfg["limits"]["max_trades_per_day"]):
        ctx.trade_allowed = False
        state.phase = "day_done"

    day_run = run_day(
        instrument=instrument,
        session_date=session_date,
        bars_5m=closed5,
        bars_1m=day1_raw if not day1_raw.empty else None,
        ctx=ctx,
        sample="live",
    )
    # Persist live annotation (not official forward)
    save_day_annotation(day_run)
    _update_live_from_day_run(state, day_run)
    if day_run.rejects and not day_run.trades:
        last = day_run.rejects[-1]
        state.message = state.message or f"{last.stage}:{last.reason}"

    save_state(state)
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
            "yahoo_delay_note": cfg["live"]["yahoo_delay_note"],
            "ts_utc": datetime.now(timezone.utc).isoformat() + "Z",
            "config_hash": config_hash(),
            "eligible_sessions": elig,
        }
    )
    return state


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_config()
    poll = int(cfg["live"]["poll_seconds"])
    log.info(
        "orb-pullback live paper starting (Yahoo delay ~10m, config=%s). No broker orders.",
        config_hash(),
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
