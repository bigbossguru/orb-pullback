"""Live service (§3.1 / §3.2 / §8.3): closed bars, outage latch, catch-up, startup."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
import yaml

from orb_pullback.config import load_config, project_root
from orb_pullback.data.store import save_session
from orb_pullback.day_runner import DayRunResult, run_day
from orb_pullback.live import service
from orb_pullback.live.state import LiveState, forward_lock_path, lock_forward_day
from orb_pullback.signals.engine import DayContext
from orb_pullback.signals.types import Trade
from tests.conftest import full_flat_session, make_session

ET = ZoneInfo("America/New_York")
DAY = date(2024, 6, 11)  # Tuesday


def _at(h: int, m: int, s: int = 0, d: date = DAY) -> datetime:
    return datetime(d.year, d.month, d.day, h, m, s, tzinfo=ET)


def _clock(monkeypatch, now: datetime) -> None:
    monkeypatch.setattr(service, "_now_et", lambda: now)


def _day_bars(until: tuple[int, int]) -> pd.DataFrame:
    """Long setup signaled 10:10, filled 10:15, then flat between stop and take."""
    rows = [
        (9, 30, 95, 100, 94, 99, 3000),
        (9, 35, 99, 100, 92, 93, 3000),
        (9, 40, 93, 96, 90, 91, 3000),
        (9, 45, 91, 98, 91, 97, 2000),
        (9, 50, 97, 99, 96, 98, 2000),
        (9, 55, 98, 100, 97, 99.5, 2000),
        (10, 0, 99.5, 104, 99.0, 103.5, 5000),
        (10, 5, 103.0, 103.2, 100.5, 101.0, 2000),
        (10, 10, 101.0, 103.0, 100.8, 102.5, 1500),
        (10, 15, 102.6, 104.0, 102.0, 103.5, 1000),
    ]
    t = 10 * 60 + 20
    while t <= 15 * 60 + 55:
        h, m = divmod(t, 60)
        rows.append((h, m, 103.0, 103.5, 102.5, 103.0, 1000))
        t += 5
    return make_session(DAY, [r for r in rows if (r[0], r[1]) <= until])


def _ctx(bars: pd.DataFrame, **kwargs) -> DayContext:
    return DayContext(
        session_date=DAY,
        atr=40.0,
        avg_or_volume=1000.0,
        avg_slot_volume={ts.time(): 1000.0 for ts in bars.index},
        tick_size=0.25,
        trade_allowed=True,
        **kwargs,
    )


def _run(bars: pd.DataFrame, **kwargs):
    ctx_kwargs = {k: kwargs.pop(k) for k in ("first_gap_ts",) if k in kwargs}
    return run_day(
        instrument="MNQ",
        session_date=DAY,
        bars_5m=bars,
        bars_1m=None,
        ctx=_ctx(bars, **ctx_kwargs),
        sample="live",
        **kwargs,
    )


# --- A. closed bars ---------------------------------------------------------


def test_last_bar_is_not_closed_mid_session_however_late_the_clock(monkeypatch) -> None:
    bars = _day_bars((10, 10))
    _clock(monkeypatch, _at(11, 0))
    assert service._closed_5m_bars(bars).index[-1] == _at(10, 5)
    assert service._closed_5m_bars(bars.iloc[:1]).empty


@pytest.mark.parametrize(
    ("now", "last_closed"),
    [
        (_at(16, 0, 29), _at(15, 50)),
        (_at(16, 0, 30), _at(15, 55)),
    ],
)
def test_last_bar_closes_by_clock_after_rth_end(monkeypatch, now, last_closed) -> None:
    _clock(monkeypatch, now)
    assert service._closed_5m_bars(full_flat_session(DAY)).index[-1] == last_closed


# --- D / C / E in the shared runner ----------------------------------------


def test_unfilled_order_at_end_of_live_bars_is_working_not_rejected() -> None:
    day = _run(_day_bars((10, 10)), session_complete=False)
    assert day.working_order is not None
    assert day.working_order.signal_time == _at(10, 10)
    assert [s.signal_time for s in day.setups] == [_at(10, 10)]
    assert not [r for r in day.rejects if r.stage == "order"]


def test_block_new_entries_at_refuses_later_signals_only() -> None:
    bars = _day_bars((11, 0))
    blocked = _run(bars, session_complete=False, block_new_entries_at=_at(10, 10))
    assert blocked.open_position is None and not blocked.setups
    assert any(r.reason == "entries_blocked" for r in blocked.rejects)

    kept = _run(bars, session_complete=False, block_new_entries_at=_at(10, 15))
    assert kept.open_position is not None


def test_gap_between_signal_and_fill_voids_trade() -> None:
    bars = _day_bars((15, 55)).drop(index=_at(10, 15))
    day = _run(bars)
    assert not day.trades and day.open_position is None
    assert any(r.reason == "gap_in_order_window" for r in day.rejects)


def test_gap_reported_by_context_before_fill_rejects_trade() -> None:
    """A hole flagged by quality checks even though the simulator found a row."""
    day = _run(_day_bars((15, 55)), first_gap_ts=_at(10, 15))
    assert not day.trades
    assert any(r.reason == "gap_before_fill" for r in day.rejects)


# --- C / B through poll_once -----------------------------------------------


@pytest.fixture
def poll(monkeypatch):
    """poll_once with feed, disk and calendar stubbed out; run_day stays real."""
    feed: dict[str, pd.DataFrame] = {}
    monkeypatch.setattr(service, "_refresh_today_bars", lambda i, d: (feed["5m"], pd.DataFrame()))
    monkeypatch.setattr(service, "list_saved_dates", lambda i, tf: [DAY])
    monkeypatch.setattr(service, "eligible_trade_session_count", lambda i: 99)
    monkeypatch.setattr(service, "_rules_lock_start_date", lambda: None)
    monkeypatch.setattr(service, "is_day_locked", lambda d: True)
    monkeypatch.setattr(service, "build_day_context", lambda i, d, bars, m1, **kw: (_ctx(bars), None, ""))
    for name in ("save_state", "save_heartbeat", "save_day_annotation"):
        monkeypatch.setattr(service, name, lambda *a, **k: None)

    def _poll(state: LiveState, now: datetime, bars: pd.DataFrame) -> LiveState:
        _clock(monkeypatch, now)
        feed["5m"] = bars
        return service.poll_once(state)

    return _poll


def _fresh_state() -> LiveState:
    return LiveState(instrument="MNQ", session_date=DAY.isoformat(), last_candle_topup=DAY.isoformat())


def _poll3(poll, state: LiveState, now: datetime, bars: pd.DataFrame) -> LiveState:
    """Three polls at the same instant — what it takes to confirm a stale feed."""
    for _ in range(3):
        state = poll(state, now, bars)
    return state


def test_outage_latch_keeps_open_position(poll) -> None:
    state = poll(_fresh_state(), _at(10, 36), _day_bars((10, 25)))
    assert state.phase == "position"

    state = _poll3(poll, state, _at(11, 0), _day_bars((10, 25)))  # feed frozen
    assert state.outage_latch
    assert state.outage_latch_since == _at(11, 0).isoformat()
    assert state.phase == "position" and state.position is not None


def test_outage_latch_blocks_signal_delivered_after_it(poll) -> None:
    state = poll(_fresh_state(), _at(10, 20), _day_bars((10, 10)))
    assert state.last_closed_5m == _at(10, 5).isoformat()

    state = _poll3(poll, state, _at(10, 40), _day_bars((10, 10)))
    assert state.outage_latch

    state = poll(state, _at(10, 45), _day_bars((10, 35)))
    assert state.phase == "idle"
    assert state.position is None and state.order is None


def test_outage_latch_keeps_working_order(poll) -> None:
    state = poll(_fresh_state(), _at(10, 26), _day_bars((10, 15)))  # closed through 10:10
    assert state.phase == "order"

    state = _poll3(poll, state, _at(10, 45), _day_bars((10, 15)))
    assert state.outage_latch
    assert state.phase == "order" and state.order is not None


def test_no_latch_at_open_while_waiting_for_delayed_bars(poll) -> None:
    empty = _day_bars((9, 30))  # only the forming bar
    for now in (_at(9, 30), _at(9, 50)):
        state = poll(_fresh_state(), now, empty)
        assert not state.outage_latch
        assert state.data_status == "waiting_bars"

    state = _poll3(poll, _fresh_state(), _at(9, 51), empty)
    assert state.outage_latch
    assert state.data_status == "stale"


def test_outage_latch_needs_three_consecutive_stale_polls(poll) -> None:
    frozen = _day_bars((10, 10))
    state = poll(_fresh_state(), _at(10, 20), frozen)
    for _ in range(2):
        state = poll(state, _at(10, 40), frozen)
        assert state.data_status == "stale" and not state.outage_latch

    state = poll(state, _at(10, 41), _day_bars((10, 30)))  # feed recovers
    assert state.stale_poll_streak == 0

    for _ in range(2):
        state = poll(state, _at(11, 10), _day_bars((10, 30)))
    assert not state.outage_latch
    state = poll(state, _at(11, 10), _day_bars((10, 30)))
    assert state.outage_latch


def test_regressing_feed_is_not_used_for_decisions(poll, monkeypatch) -> None:
    state = poll(_fresh_state(), _at(10, 36), _day_bars((10, 25)))
    assert state.phase == "position"
    position = state.position
    monkeypatch.setattr(service, "run_day", lambda **k: pytest.fail("ran on regressing bars"))

    for _ in range(2):
        state = poll(state, _at(10, 37), _day_bars((10, 10)))
        assert state.last_closed_5m == _at(10, 20).isoformat()
        assert state.data_status == "fetch_error"
        assert state.phase == "position" and state.position == position
        assert not state.outage_latch

    state = poll(state, _at(10, 37), _day_bars((10, 10)))
    assert state.outage_latch
    assert state.outage_entry_cutover == _at(10, 25).isoformat()


def test_nominal_ten_minute_delay_does_not_latch(poll) -> None:
    # At 10:29 Yahoo shows 10:15 as forming, so 10:10 is the last closed bar.
    state = poll(_fresh_state(), _at(10, 29), _day_bars((10, 15)))
    assert not state.outage_latch
    assert state.data_status == "ok"


# --- G. catch-up order and journal sort ------------------------------------


def _catchup_dates(poll, monkeypatch) -> list[date]:
    seen: list[date] = []
    monkeypatch.setattr(service, "is_day_locked", lambda d: False)
    monkeypatch.setattr(service, "persist_session_bars", lambda *a, **k: True)
    monkeypatch.setattr(service, "post_session_recalc", lambda i, d, s: seen.append(d))

    poll(_fresh_state(), _at(8, 0), _day_bars((9, 30)).iloc[0:0])
    return seen


def test_catchup_recalcs_oldest_first(poll, monkeypatch) -> None:
    seen = _catchup_dates(poll, monkeypatch)

    assert seen == sorted(seen)
    # No lock: the whole Yahoo 5m window, not just the last 30 days.
    assert DAY - timedelta(days=60) <= seen[0] <= DAY - timedelta(days=55)


@pytest.mark.parametrize("days_back", [7, 42, 98])
def test_catchup_starts_at_lock_start(poll, monkeypatch, days_back: int) -> None:
    lock_start = DAY - timedelta(days=days_back)  # a Tuesday
    monkeypatch.setattr(service, "_rules_lock_start_date", lambda: lock_start)

    seen = _catchup_dates(poll, monkeypatch)

    assert seen[0] == lock_start
    assert seen == sorted(seen)


def _trade(d: date) -> Trade:
    ts = _at(10, 15, d=d)
    return Trade(
        date=d,
        side="long",
        orh=100,
        orl=90,
        entry_time=ts,
        entry_price=103.5,
        stop=100.25,
        take=110.0,
        exit_time=ts + timedelta(minutes=5),
        exit_price=110.0,
        exit_reason="take",
        contracts=1,
        pnl_dollars=11.0,
        r_multiple=1.7,
        event_source="5m",
    )


def test_forward_journal_is_sorted_by_entry_time(monkeypatch, tmp_path: Path) -> None:
    cfg = load_config()
    cfg["paths"]["reports_dir"] = str(tmp_path)
    monkeypatch.setattr(service, "_official_config", lambda: cfg)

    service._append_forward_trade(_trade(date(2024, 6, 12)), "MNQ")
    service._append_forward_trade(_trade(date(2024, 6, 10)), "MNQ")

    df = pd.read_csv(tmp_path / "trades_MNQ_forward.csv")
    assert list(df["date"]) == ["2024-06-10", "2024-06-12"]


def test_recalc_with_open_position_does_not_lock(monkeypatch) -> None:
    bars = full_flat_session(DAY)
    locked: list[date] = []
    monkeypatch.setattr(service, "is_day_locked", lambda d: False)
    monkeypatch.setattr(service, "_rules_lock_ok", lambda: (True, ""))
    monkeypatch.setattr(service, "_rules_lock_start_date", lambda: None)
    monkeypatch.setattr(service, "_refresh_today_bars", lambda i, d: (bars, pd.DataFrame()))
    monkeypatch.setattr(service, "save_session", lambda *a, **k: None)
    monkeypatch.setattr(service, "build_day_context", lambda *a, **k: (_ctx(bars), None, ""))
    monkeypatch.setattr(service, "save_day_annotation", lambda *a: None)
    monkeypatch.setattr(service, "lock_forward_day", lambda d, note="": locked.append(d))
    day_run = _run(_day_bars((11, 0)), session_complete=False)
    assert day_run.open_position is not None
    monkeypatch.setattr(service, "run_day", lambda **k: day_run)

    service.post_session_recalc("MNQ", DAY, _fresh_state())

    assert locked == []


# --- post-session recalc: transient vs deterministic blocks ------------------


@pytest.fixture
def recalc(monkeypatch):
    """post_session_recalc with feed and lock stubbed; returns lock notes and run_day inputs."""
    locked: list[str] = []
    ran: list[dict] = []
    monkeypatch.setattr(service, "is_day_locked", lambda d: False)
    monkeypatch.setattr(service, "_rules_lock_ok", lambda: (True, ""))
    monkeypatch.setattr(service, "_rules_lock_start_date", lambda: None)
    monkeypatch.setattr(service, "save_day_annotation", lambda *a: None)
    monkeypatch.setattr(service, "lock_forward_day", lambda d, note="": locked.append(note))

    def _run_day(**kwargs):
        ran.append(kwargs)
        return run_day(**kwargs)

    monkeypatch.setattr(service, "run_day", _run_day)

    def _recalc(block: str = "", *, now: datetime = _at(16, 30), bars: pd.DataFrame | None = None):
        day5 = full_flat_session(DAY) if bars is None else bars
        ctx = _ctx(full_flat_session(DAY))
        ctx.trade_allowed = not block
        _clock(monkeypatch, now)
        monkeypatch.setattr(service, "_refresh_today_bars", lambda i, d: (day5, pd.DataFrame()))
        monkeypatch.setattr(service, "build_day_context", lambda *a, **k: (ctx, None, block))
        service.post_session_recalc("MNQ", DAY, _fresh_state())
        return locked, ran

    return _recalc


def _unrecoverable() -> str:
    path = Path(service._official_config()["paths"]["reports_dir"]) / "unrecoverable_days.csv"
    return path.read_text(encoding="utf-8") if path.exists() else ""


@pytest.mark.parametrize(
    "block", ["no_event_calendar", "eligible_sessions<20", "atr_unavailable", "volumes_unreliable"]
)
def test_recalc_does_not_lock_transient_block(recalc, block: str) -> None:
    locked, ran = recalc(block)
    assert locked == [] and ran == []


def test_recalc_locks_calendar_exclusion(recalc) -> None:
    locked, _ = recalc("FOMC")
    assert len(locked) == 1


def test_recalc_locks_unreliable_volumes_after_48h(recalc) -> None:
    locked, _ = recalc("volumes_unreliable", now=_at(16, 30, d=DAY + timedelta(days=2)))
    assert len(locked) == 1 and "excluded:volumes_unreliable" in locked[0]
    assert f"{DAY.isoformat()},MNQ,volumes_unreliable" in _unrecoverable()


@pytest.mark.parametrize(("days_later", "recorded"), [(0, False), (3, True)])
def test_recalc_empty_reload_is_recorded_after_48h(recalc, days_later: int, recorded: bool) -> None:
    empty = full_flat_session(DAY).iloc[0:0]
    locked, _ = recalc(now=_at(16, 30, d=DAY + timedelta(days=days_later)), bars=empty)
    assert locked == []
    assert (DAY.isoformat() in _unrecoverable()) is recorded


def test_recalc_uses_saved_1m_when_reload_is_empty(recalc) -> None:
    save_session("MNQ", "1m", DAY, full_flat_session(DAY))
    _, ran = recalc()
    assert ran[0]["bars_1m"] is not None and len(ran[0]["bars_1m"]) == 78


# --- configured day limits ---------------------------------------------------


@pytest.mark.parametrize(
    ("max_trades", "stop_after_win", "phase"),
    [(3, False, "order"), (2, False, "day_done"), (3, True, "day_done")],
)
def test_live_book_respects_configured_limits(monkeypatch, max_trades, stop_after_win, phase) -> None:
    cfg = load_config()
    cfg["limits"]["max_trades_per_day"] = max_trades
    cfg["limits"]["stop_after_winning_day"] = stop_after_win
    monkeypatch.setattr(service, "_official_config", lambda: cfg)
    working = SimpleNamespace(side="long", signal_time=_at(11, 0), entry_stop=104.0, stop=100.0)
    first = _trade(DAY)
    second = replace(first, entry_time=_at(10, 40), exit_time=_at(10, 45))
    day_run = DayRunResult(
        date=DAY, instrument="MNQ", sample="live", trades=[first, second], working_order=working
    )

    state = _fresh_state()
    service._update_live_from_day_run(state, day_run)

    assert state.phase == phase


# --- forward archive on rules mismatch ---------------------------------------


def test_rules_mismatch_archives_forward_only_once(monkeypatch) -> None:
    archives: list[str] = []
    monkeypatch.setattr(
        service, "archive_voided_forward_sample", lambda stamp: archives.append(stamp) or []
    )
    rules = service._rules_lock_path()
    rules.parent.mkdir(parents=True, exist_ok=True)
    rules.write_text(json.dumps({"locked_at_utc": "2024-06-01T00:00:00+00:00"}), encoding="utf-8")

    service._archive_forward_on_rules_mismatch()
    service._archive_forward_on_rules_mismatch()
    assert len(archives) == 1
    data = json.loads(forward_lock_path().read_text(encoding="utf-8"))
    assert data["reset_reason"] == "rules_changed"
    assert data["last_archived_config_hash"] == service._official_hash()

    # A forward day appended since then (config reverted for a while) must be voided again.
    lock_forward_day(DAY, note="official_forward_recalc")
    service._archive_forward_on_rules_mismatch()
    assert len(archives) == 2

    # So must the sample of a newer lock.
    rules.write_text(json.dumps({"locked_at_utc": "2024-06-05T00:00:00+00:00"}), encoding="utf-8")
    service._archive_forward_on_rules_mismatch()
    assert len(archives) == 3


# --- H. startup and healthcheck --------------------------------------------


def _dirs_cfg(candles: Path, state: Path, reports: Path) -> dict:
    return {
        "data": {"candles_dir": str(candles)},
        "paths": {"state_dir": str(state), "reports_dir": str(reports)},
    }


def test_unwritable_dirs(tmp_path: Path) -> None:
    ok = [tmp_path / n for n in ("candles", "state", "reports")]
    assert service._unwritable_dirs(_dirs_cfg(*ok)) == []
    assert all(list(p.iterdir()) == [] for p in ok)

    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    assert service._unwritable_dirs(_dirs_cfg(ok[0], blocker, ok[2])) == [str(blocker)]


@pytest.mark.parametrize(("age_s", "code"), [(None, 1), (10, 0), (600, 1)])
def test_compose_live_healthcheck(tmp_path: Path, age_s: int | None, code: int) -> None:
    compose = project_root() / "docker-compose.yml"
    if not compose.exists():
        pytest.skip("docker-compose.yml is not shipped in the image")
    test = yaml.safe_load(compose.read_text(encoding="utf-8"))["services"]["live"]["healthcheck"]["test"]
    heartbeat = tmp_path / "live_heartbeat.json"
    if age_s is not None:
        # Same format the service writes.
        ts = (datetime.now(timezone.utc) - timedelta(seconds=age_s)).isoformat() + "Z"
        heartbeat.write_text(json.dumps({"ts_utc": ts}), encoding="utf-8")
    snippet = test[-1].replace("/app/state/live_heartbeat.json", heartbeat.as_posix())
    assert subprocess.run([sys.executable, "-c", snippet], capture_output=True).returncode == code


# --- I. rules lock cutoff ---------------------------------------------------


@pytest.mark.parametrize(
    ("locked_at_utc", "start"),
    [
        ("2026-12-30T14:29:00+00:00", date(2026, 12, 30)),  # Wed 09:29 ET
        ("2026-12-30T14:30:00+00:00", date(2026, 12, 31)),  # Wed 09:30 ET
        ("2027-01-01T20:00:00+00:00", date(2027, 1, 4)),  # Fri 15:00 ET -> Mon
    ],
)
def test_rules_lock_start_date_cutoff(monkeypatch, tmp_path: Path, locked_at_utc, start) -> None:
    lock = tmp_path / "rules_lock.json"
    lock.write_text(json.dumps({"locked_at_utc": locked_at_utc}), encoding="utf-8")
    monkeypatch.setattr(service, "_rules_lock_path", lambda: lock)
    assert service._rules_lock_start_date() == start


def test_lock_day_is_not_frozen_before_session_ends(poll, monkeypatch) -> None:
    """Locking today mid-session would stop its candles from ever being re-fetched."""
    calls: list[str] = []
    monkeypatch.setattr(service, "_rules_lock_start_date", lambda: DAY + timedelta(days=1))
    monkeypatch.setattr(service, "is_day_locked", lambda d: d != DAY)
    monkeypatch.setattr(service, "persist_session_bars", lambda *a, **k: calls.append("persist"))
    monkeypatch.setattr(service, "lock_forward_day", lambda d, note="": calls.append("lock"))

    poll(_fresh_state(), _at(12, 0), _day_bars((11, 45)))
    assert calls == []

    poll(_fresh_state(), _at(16, 30), _day_bars((15, 55)))
    assert calls[-1] == "lock" and "persist" in calls


def test_recalc_writes_forward_summary_and_funnel_once_per_day(recalc) -> None:
    bars = _day_bars((15, 55))
    recalc(bars=bars)
    recalc(bars=bars)  # retry of the same session must not double-count

    reports = Path(service._official_config()["paths"]["reports_dir"])
    summary = json.loads((reports / "summary_MNQ_forward.json").read_text(encoding="utf-8"))
    funnel = json.loads((reports / "funnel_MNQ_forward.json").read_text(encoding="utf-8"))
    assert summary["funnel"] == funnel["funnel"]
    assert funnel["funnel"]["days"] == 1
    assert funnel["funnel"]["days_after_filter"] == 1
    assert funnel["funnel"]["trades"] == len(pd.read_csv(reports / "trades_MNQ_forward.csv")) >= 1
    assert summary["config_hash"] == service._official_hash()
    assert summary["excluded_days"] == []


def test_forward_summary_lists_excluded_day(recalc) -> None:
    recalc("FOMC")

    reports = Path(service._official_config()["paths"]["reports_dir"])
    summary = json.loads((reports / "summary_MNQ_forward.json").read_text(encoding="utf-8"))
    assert summary["excluded_days"] == [{"date": DAY.isoformat(), "reason": "FOMC"}]
    assert summary["funnel"]["days"] == 1
