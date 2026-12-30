"""Live service (§3.1 / §3.2 / §8.3): closed bars, outage latch, catch-up, startup."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
import yaml

from orb_pullback.config import load_config, project_root
from orb_pullback.day_runner import run_day
from orb_pullback.live import service
from orb_pullback.live.state import LiveState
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


def test_outage_latch_keeps_open_position(poll) -> None:
    state = poll(_fresh_state(), _at(10, 36), _day_bars((10, 25)))
    assert state.phase == "position"

    state = poll(state, _at(11, 0), _day_bars((10, 25)))  # feed frozen
    assert state.outage_latch
    assert state.outage_latch_since == _at(11, 0).isoformat()
    assert state.phase == "position" and state.position is not None


def test_outage_latch_blocks_signal_delivered_after_it(poll) -> None:
    state = poll(_fresh_state(), _at(10, 20), _day_bars((10, 10)))
    assert state.last_closed_5m == _at(10, 5).isoformat()

    state = poll(state, _at(10, 40), _day_bars((10, 10)))
    assert state.outage_latch

    state = poll(state, _at(10, 45), _day_bars((10, 35)))
    assert state.phase == "idle"
    assert state.position is None and state.order is None


def test_outage_latch_keeps_working_order(poll) -> None:
    state = poll(_fresh_state(), _at(10, 26), _day_bars((10, 15)))  # closed through 10:10
    assert state.phase == "order"

    state = poll(state, _at(10, 45), _day_bars((10, 15)))
    assert state.outage_latch
    assert state.phase == "order" and state.order is not None


def test_no_latch_at_open_while_waiting_for_delayed_bars(poll) -> None:
    empty = _day_bars((9, 30))  # only the forming bar
    for now in (_at(9, 30), _at(9, 50)):
        state = poll(_fresh_state(), now, empty)
        assert not state.outage_latch
        assert state.data_status == "waiting_bars"

    state = poll(_fresh_state(), _at(9, 51), empty)
    assert state.outage_latch
    assert state.data_status == "stale"


def test_nominal_ten_minute_delay_does_not_latch(poll) -> None:
    # At 10:29 Yahoo shows 10:15 as forming, so 10:10 is the last closed bar.
    state = poll(_fresh_state(), _at(10, 29), _day_bars((10, 15)))
    assert not state.outage_latch
    assert state.data_status == "ok"


# --- G. catch-up order and journal sort ------------------------------------


def test_catchup_recalcs_oldest_first(poll, monkeypatch) -> None:
    seen: list[date] = []
    monkeypatch.setattr(service, "is_day_locked", lambda d: False)
    monkeypatch.setattr(service, "persist_session_bars", lambda *a, **k: True)
    monkeypatch.setattr(service, "post_session_recalc", lambda i, d, s: seen.append(d))

    poll(_fresh_state(), _at(8, 0), _day_bars((9, 30)).iloc[0:0])

    assert len(seen) > 5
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
