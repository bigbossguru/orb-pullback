"""Live paper, end to end: run_once with a controlled clock over candles that arrive 10 minutes late."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pandas as pd
import pytest

from orb_pullback.data.store import load_bars, save_bars
from orb_pullback.live import service
from orb_pullback.profiles import factory_overrides, live_profile, save_profile, set_active, set_pending
from orb_pullback.report.journals import read_journal
from tests.conftest import DAY, SETUP, at, full_day, history

# After the signal: entry 10:05, then the take (103.75 + 2R, R from stop 102) on 10:30.
WINNER = SETUP + [(103.25, 104.0, 103.0, 103.75, 1000)] + [(103.75, 104.0, 103.5, 103.75, 1000)] * 4
WINNER += [(104.0, 110.0, 104.0, 109.0, 1000)]
STOCK = {"tick_size": 0.01, "point_value": 1.0, "asset_class": "equities"}


@pytest.fixture
def desk(cfg, profile_id, monkeypatch):
    """Runs polls; candles become visible 10 minutes after they open plus the bar length."""
    cfg["account_sim"]["starting_equity"] = 100_000.0
    for s in ("AAA", "BBB", "CCC", "DDD"):
        cfg["instruments"][s] = {"yahoo_ticker": s, **STOCK}
    pd.DataFrame(
        {"symbol": ["AAA", "BBB", "CCC", "DDD"], "ts": "2024-06-20T16:00:00-04:00", "fetched_at": "2024-07-01"}
    ).to_csv(cfg["data"]["earnings_cache"], index=False)
    overrides = factory_overrides()
    overrides["account_sim"]["starting_equity"] = 100_000.0
    set_active(save_profile("rich", overrides, cfg)["profile_id"], cfg)

    class Desk:
        symbols: list[str] = []
        now = at("09:00")
        outage: tuple | None = None

        def add(self, symbol, rows, day=DAY):
            self.symbols.append(symbol)
            data = pd.concat([history(day), full_day(day, rows, tail=(103.75, 104.0, 103.5, 103.75, 1000))])
            after = data.iloc[[-1]].copy()
            after.index = after.index + timedelta(minutes=5)  # first after-hours bar
            save_bars(symbol, "5m_rth", data, cfg)
            save_bars(symbol, "5m_eth", pd.concat([data, after]), cfg)

        def poll(self, hhmm, day=DAY):
            self.now = at(hhmm, day)
            service.run_once(cfg, now=self.now)
            return self.snapshot

        def day(self, start="09:35", end="16:25", step=5, day=DAY):
            t = at(start, day)
            while t <= at(end, day):
                self.poll(f"{t:%H:%M}", day)
                t += timedelta(minutes=step)
            return self.snapshot

        @property
        def snapshot(self):
            return json.loads(Path(cfg["paths"]["state_dir"], "live_snapshot.json").read_text("utf-8"))

        @property
        def state(self):
            return json.loads(Path(cfg["paths"]["state_dir"], "live_state.json").read_text("utf-8"))

        @property
        def journal(self):
            return read_journal(Path(cfg["paths"]["live_trades_journal"]))

    d = Desk()
    d.symbols = []

    def visible(symbol, kind, c):
        df = load_bars(symbol, kind, cfg=c)
        limit = d.now - timedelta(minutes=10)
        if d.outage and d.outage[0] <= d.now < d.outage[1]:
            limit = d.outage[0] - timedelta(minutes=10)
        df = df[df.index <= limit]
        return len(df), df

    service._cache.clear()
    monkeypatch.setattr(service, "_load_stamped", visible)
    monkeypatch.setattr(service.accumulate, "refresh_symbols", lambda *a, **k: [])
    monkeypatch.setattr(service.universe, "ensure_equity_instruments", lambda c: c)
    monkeypatch.setattr(service.universe, "scan_symbols", lambda c, day, **k: list(d.symbols))
    monkeypatch.setattr(service, "_maintain", lambda *a: None)
    return d


def test_order_is_taken_during_the_session_and_reaches_the_official_journal(desk):
    desk.add("MNQ", WINNER)
    assert desk.poll("10:10")["orders"] == []
    snap = desk.poll("10:16")  # the 10:05 bar has appeared, so the signal bar is closed
    assert [(o["symbol"], o["status"]) for o in snap["orders"]] == [("MNQ", "working")]
    assert desk.poll("10:21")["orders"][0]["status"] == "open"
    snap = desk.day("10:26", "10:46")
    assert snap["orders"][0]["status"] == "filled" and snap["orders"][0]["exit_reason"] == "take"
    assert snap["limits"]["futures"]["won"] is True

    desk.day("16:10", "16:25")
    (t,) = desk.journal.to_dict("records")
    assert (t["symbol"], t["exit_reason"]) == ("MNQ", "take") and pd.isna(t["note"])
    assert desk.state["live_equity"] == pytest.approx(100_000 + t["pnl_dollars"])


def test_restart_and_repeated_polls_change_nothing(desk):
    desk.add("MNQ", WINNER)
    desk.poll("10:16")
    first = desk.poll("10:21")["orders"]
    service._cache.clear()  # what a restart loses
    assert desk.poll("10:21")["orders"] == first == desk.poll("10:22")["orders"]
    assert len(desk.state["sessions"][DAY.isoformat()]["orders"]) == 1


def test_stock_position_does_not_block_futures(desk):
    desk.add("MNQ", WINNER)
    desk.add("AAA", WINNER)
    assert {o["symbol"] for o in desk.poll("10:16")["orders"]} == {"MNQ", "AAA"}


def test_stock_limits_survive_between_polls(desk):
    later = [WINNER[3]] * 6
    for s, rows in (("AAA", WINNER), ("BBB", WINNER[:3] + later + WINNER[3:])):  # BBB signals 30 minutes later
        desk.add(s, rows)
    snap = desk.day("09:35", "11:20")
    assert [o["symbol"] for o in snap["orders"]] == ["AAA"]
    assert "stop_after_winning_trade" in desk.state["sessions"][DAY.isoformat()]["decisions"].values()
    assert snap["symbols"]["BBB"]["entry"]["code"] == "stop_after_winning_trade"


def test_gap_blocks_entries(desk, cfg):
    desk.add("MNQ", WINNER)
    for kind in ("5m_rth", "5m_eth"):
        save_bars("MNQ", kind, load_bars("MNQ", kind, cfg).drop(at("09:35")), cfg)
    snap = desk.day("10:00", "10:40")
    assert snap["orders"] == [] and snap["symbols"]["MNQ"]["entry"]["code"] == "ineligible_session"


def test_filtered_day_is_not_reported_as_open(desk, cfg):
    pd.DataFrame(
        {"date": [DAY.isoformat(), "2099-01-01", "2099-01-01"], "event_type": ["FOMC", "CPI", "NFP"]}
    ).to_csv(cfg["data"]["calendar_csv"], index=False)
    pd.concat([pd.read_csv(cfg["data"]["calendar_csv"]), pd.DataFrame({"date": ["2099-01-01"], "event_type": ["FOMC"]})]).to_csv(
        cfg["data"]["calendar_csv"], index=False
    )
    desk.add("MNQ", WINNER)
    assert desk.poll("10:30")["symbols"]["MNQ"]["entry"]["code"] == "macro_news_day"


def test_expired_calendar_stops_new_entries_only(desk, cfg):
    desk.add("MNQ", WINNER)
    desk.poll("10:16")
    pd.DataFrame({"date": ["2024-01-01"], "event_type": ["CPI"]}).to_csv(cfg["data"]["calendar_csv"], index=False)
    desk.add("AAA", WINNER)
    snap = desk.poll("10:46")
    assert [(o["symbol"], o["status"]) for o in snap["orders"]] == [("MNQ", "filled")]
    assert snap["blocked"] and snap["symbols"]["AAA"]["entry"]["code"] == "calendar"


def test_outage_missed_signal_is_skipped_and_open_position_is_marked(desk):
    desk.add("MNQ", WINNER[:-1])  # no take: stays open to 15:55
    desk.add("AAA", WINNER[:3] + [WINNER[3]] * 6 + WINNER[3:])
    desk.day("09:35", "10:25")
    desk.outage = (at("10:25"), at("12:00"))
    assert desk.poll("10:55")["symbols"]["MNQ"]["stale"]
    snap = desk.poll("12:00")
    assert [(o["symbol"], o["status"], o["note"]) for o in snap["orders"]] == [("MNQ", "open", service.REVIEW_GAP)]
    assert "missed_outage" in desk.state["sessions"][DAY.isoformat()]["decisions"].values()


def test_missed_recalculation_is_done_later(desk):
    desk.add("MNQ", WINNER)
    desk.day("09:35", "11:00")
    assert desk.journal.empty
    desk.poll("08:00", DAY + timedelta(days=1))
    assert desk.journal["date"].tolist() == [DAY.isoformat()]


def test_profile_changes_only_with_the_next_session(desk, cfg):
    desk.add("MNQ", WINNER)
    before = live_profile(cfg)["profile_id"]
    desk.poll("09:35")
    o = factory_overrides()
    o["targets"]["reward_risk"] = 4.0
    new = save_profile("wide", o, cfg)["profile_id"]
    set_active(new, cfg)  # backtest selection: live must not notice
    set_pending(new, cfg, DAY)
    desk.day("09:40", "16:25")
    assert desk.snapshot["profile_id"] == before
    assert set(desk.journal["profile_id"]) == {before}
    nxt = DAY + timedelta(days=1)
    assert desk.poll("09:00", nxt)["profile_id"] == before
    assert desk.poll("09:31", nxt)["profile_id"] == new


def test_damaged_state_file_is_set_aside(desk, cfg):
    desk.add("MNQ", WINNER)
    Path(cfg["paths"]["state_dir"], "live_state.json").write_text("{broken", encoding="utf-8")
    desk.poll("10:16")
    assert Path(cfg["paths"]["state_dir"], "live_state.corrupt.json").exists()
