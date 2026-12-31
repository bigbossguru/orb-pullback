"""Limits, sizing, input data, profiles and statistics: the defects found by the audit stay fixed."""

from __future__ import annotations

import math
from datetime import date, timedelta

import pandas as pd
import pytest

from orb_pullback.data.calendars import calendar_problem, earnings_block
from orb_pullback.data.session import on_grid
from orb_pullback.data.universe import rank_by_dollar_volume
from orb_pullback.day_runner import prepare
from orb_pullback.execution.simulator import SimResult
from orb_pullback.profiles import factory_overrides, load_profile, save_profile, validate_profile_overrides
from orb_pullback.report.metrics import compute_metrics, flag_drawdown, metrics_from_cfg
from orb_pullback.risk.limits import Book, prioritize_signals
from orb_pullback.risk.sizing import size_units
from orb_pullback.signals.types import Signal, TradeResult
from tests.conftest import DAY, at, full_day, history, sessions

NONE = pd.DataFrame(columns=["open", "high", "low", "close", "volume"])


def _sig(symbol, signal="10:00", impulse=None, entry=100.0, stop=99.0):
    impulse = impulse or f"{at(signal) - timedelta(minutes=10):%H:%M}"
    return Signal(DAY, symbol, "long", at(impulse), at(signal), 1, 1, 1, 1, stop, entry, "p")


def _done(end, pnl):
    def run(sig, units):
        t = TradeResult(DAY, sig.symbol, sig.side, 1, 1, 1, 1, at("10:05"), 100, 99, 102, at(end), 100, "x", units, pnl, pnl / 100, "p")
        return SimResult("filled", at(end), t)

    return run


@pytest.fixture
def stocks(cfg):
    for s in "ABCDEF":
        cfg["instruments"][s] = {"yahoo_ticker": s, "tick_size": 0.01, "point_value": 1.0, "asset_class": "equities"}
    return cfg


# --- book -------------------------------------------------------------------


def test_result_is_not_used_before_the_exit(stocks):
    book = Book(stocks, "account", 25_000)
    assert book.offer(_sig("A"), _done("14:00", +250)) == ""
    assert book.offer(_sig("B", "11:00"), _done("11:30", -50)) == ""  # A's win is not known yet
    assert book.equity_at(pd.Timestamp(at("11:05"))) == 25_000
    assert book.equity_at(pd.Timestamp(at("14:05"))) == 25_200
    late = Book(stocks, "account", 25_000)
    late.offer(_sig("A"), _done("10:30", +250))
    assert late.offer(_sig("B", "11:00"), _done("11:30", 0)) == "stop_after_winning_trade"


def test_one_position_and_fresh_impulse_per_symbol(cfg):
    book = Book(cfg, "strategy", 25_000)
    assert book.offer(_sig("MNQ"), _done("10:42", -50)) == ""
    assert book.offer(_sig("MNQ", "10:30"), _done("11:00", 0)) == "impulse_not_fresh"  # still open
    assert book.offer(_sig("MNQ", "10:50", impulse="10:35"), _done("11:00", 0)) == "impulse_not_fresh"
    assert book.offer(_sig("MNQ", "10:55", impulse="10:45"), _done("11:00", 0)) == ""


def test_groups_are_limited_separately(stocks):
    stocks["limits"]["max_trades_per_day"] = 10
    book = Book(stocks, "account", 1_000_000)
    stocks["account_sim"]["max_gross_exposure_pct"] = 10
    run = _done("15:00", -10)
    assert [book.offer(_sig(s), run) for s in ("MNQ", "MES", "A", "B", "C", "D")] == [
        "", "max_futures_positions", "", "", "", "max_equity_positions",
    ]


def test_gross_exposure_cap(stocks):
    stocks["limits"].update(max_trades_per_day=10, max_equity_positions=10)
    book = Book(stocks, "account", 25_000)
    for s in "ABCDEF":
        book.offer(_sig(s, stop=99.95), _done("15:00", 0))
    assert sum(o.units * 100 for o in book.orders) <= 50_000


def test_priority_only_breaks_ties(stocks):
    got = prioritize_signals([_sig("B"), _sig("A"), _sig("ES"), _sig("MNQ"), _sig("C", "09:55")], stocks, ["A", "B"])
    assert [s.symbol for s in got] == ["C", "MNQ", "ES", "A", "B"]


def test_stop_out_never_costs_more_than_the_budget(stocks):
    args = dict(mode="account", equity=25_000, cfg=stocks)
    n = size_units(symbol="A", entry_stop=52, stop=50, **args)
    assert n * (2 + 2 * 0.02) + 2 * max(1, 0.005 * n) <= 125 < (n + 1) * (2 + 2 * 0.02) + 2
    assert size_units(symbol="MNQ", entry_stop=20_050, stop=20_000, **args) == 1  # 50 pts * $2 + costs = $103
    assert size_units(symbol="MNQ", entry_stop=20_070, stop=20_000, **args) == 0
    assert size_units(symbol="A", entry_stop=52, stop=50, mode="strategy", equity=1, cfg=stocks) == n


# --- input data -------------------------------------------------------------


def test_roll_days_leave_volumes_but_short_days_leave_everything(cfg):
    days = sessions(date(2024, 7, 5), 25)
    data = pd.concat([full_day(d, [(100, 101, 99, 100, 1000)]) for d in days])
    short = days[-3]
    data = data[~((data.index.date == short) & (data.index.hour >= 13))]
    d = prepare("MNQ", data, data, NONE, cfg)
    roll = date(2024, 6, 20)
    assert roll in d.complete and roll not in d.eligible and roll in d.daily.index.date
    assert short not in d.complete and short not in d.daily.index.date
    assert d.problems == {short: "ineligible_session"}
    assert short in d.trade_days(cfg)  # so the journal can say why it was skipped


@pytest.mark.parametrize("missing", ["09:30", "09:35", "12:00", "15:55"])
def test_any_missing_bar_disqualifies_the_day(cfg, missing):
    data = pd.concat([history(), full_day(DAY, [(100, 101, 99, 100, 1000)])]).drop(at(missing))
    assert DAY in prepare("MNQ", data, data, NONE, cfg).problems


def test_running_day_needs_only_the_bars_due_so_far(cfg):
    day = full_day(DAY, [(100, 101, 99, 100, 1000)]).iloc[:6]
    data = pd.concat([history(), day])
    assert DAY in prepare("MNQ", data, data, NONE, cfg, running_day=DAY).eligible
    assert DAY in prepare("MNQ", data, data, NONE, cfg).problems


def test_last_quote_rows_are_not_candles():
    idx = pd.DatetimeIndex([at("14:40"), at("14:45"), at("14:46")])
    assert len(on_grid(pd.DataFrame({"close": 1.0}, index=idx), 5)) == 2


def test_ranking_uses_only_earlier_weeks():
    monday = date(2024, 7, 8)
    past = [monday - timedelta(days=i) for i in range(1, 60) if (monday - timedelta(days=i)).weekday() < 5]
    rows = [(d, "OLD", 100.0) for d in past] + [(d, "NEW", 1.0) for d in past]
    rows += [(monday + timedelta(days=i), "NEW", 1e9) for i in range(5)]
    screen = pd.DataFrame(rows, columns=["date", "symbol", "dollars"]).sort_values(["symbol", "date"])
    assert rank_by_dollar_volume(screen, monday, 20, 2) == ["OLD", "NEW"]


def test_earnings_after_close_block_the_next_session(cfg):
    pd.DataFrame(
        {"symbol": ["A", "B"], "ts": ["2024-07-23T16:00:00-04:00", "2024-07-24T08:00:00-04:00"], "fetched_at": "x"}
    ).to_csv(cfg["data"]["earnings_cache"], index=False)
    days = sessions(date(2024, 7, 26), 10)
    got = {(s, d.day): earnings_block(s, d, days, cfg) for s in "AB" for d in days[-4:]}
    assert {k for k, v in got.items() if v} == {("A", 24), ("B", 24)}
    assert earnings_block("ZZZ", DAY, days, cfg) == "earnings_unknown"


def test_calendar_must_reach_forward(cfg):
    assert calendar_problem(cfg, DAY) == ""
    pd.DataFrame({"date": ["2099-01-01", "2099-01-01", "2024-01-01"], "event_type": ["FOMC", "CPI", "NFP"]}).to_csv(
        cfg["data"]["calendar_csv"], index=False
    )
    assert "NFP" in calendar_problem(cfg, DAY)


# --- profiles ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("session.or_end", "09:75"),
        ("session.or_end", "09:47"),
        ("session.or_start", "08:00"),
        ("session.flatten_bar_open", "16:00"),
        ("session.order_cancel_time", "09:40"),
        ("ema_filter.fast", 50),
        ("ema_filter.fast", 0),
        ("impulse.body_to_range_min", 5.0),
        ("impulse.vwap_lookback_bars", 500),
        ("pullback.max_stop_distance_w", 0),
        ("limits.max_trades_per_day", 0),
        ("costs.futures.slippage_ticks", -1),
        ("targets.reward_risk", math.nan),
        ("account_sim.starting_equity", math.inf),
        ("atr.period", 900),
        ("targets.unknown", 1),
    ],
)
def test_invalid_profile_is_refused(cfg, path, value):
    o = factory_overrides()
    *head, last = path.split(".")
    node = o
    for k in head:
        node = node[k]
    node[last] = value
    assert validate_profile_overrides(o, cfg)
    with pytest.raises(ValueError):
        save_profile("bad", o, cfg)


def test_edited_profile_file_is_refused(cfg):
    rec = save_profile("x", factory_overrides(), cfg)
    path = next(p for p in __import__("pathlib").Path(cfg["paths"]["profiles_dir"]).glob(f"{rec['profile_id']}.json"))
    path.write_text(path.read_text("utf-8").replace('"reward_risk": 2.0', '"reward_risk": 3.0'), encoding="utf-8")
    with pytest.raises(ValueError):
        load_profile(rec["profile_id"], cfg)


# --- statistics -------------------------------------------------------------


def _journal(rows):
    df = pd.DataFrame(rows, columns=["date", "symbol", "r_multiple"])
    df["exit_ts"] = df["date"] + "T11:00:00-04:00"
    df["pnl_dollars"], df["profile_id"] = 0.0, "p"
    return df


def test_copies_of_one_signal_do_not_add_evidence(cfg):
    days = [d.isoformat() for d in sessions(DAY, 40)]
    one = _journal([(d, "NQ", 2.0 if i % 5 < 2 else -1.0) for i, d in enumerate(days)])
    both = pd.concat([one, one.assign(symbol="MNQ")], ignore_index=True)
    a, b = metrics_from_cfg(one, cfg), metrics_from_cfg(both, cfg)
    assert (b["n"], b["n_independent"]) == (80, 40)
    assert b["expectancy_ci"] == pytest.approx(a["expectancy_ci"])
    naive = compute_metrics(both)["expectancy_ci"]
    assert naive[1] - naive[0] < b["expectancy_ci"][1] - b["expectancy_ci"][0]


def test_drawdown_is_flagged_per_asset_class(cfg):
    days = [d.isoformat() for d in sessions(DAY, 12)]
    mixed = _journal([(d, "MNQ" if i % 2 else "AAPL", -1.0) for i, d in enumerate(days)])
    assert not flag_drawdown(mixed, cfg)["drawdown_warn"].any()  # -6R each, not -12R together
    alone = flag_drawdown(_journal([(d, "MNQ", -1.0) for d in days]), cfg)
    assert alone["drawdown_warn"].tolist() == [False] * 9 + [True] + [False] * 2
