"""Backtest report samples (Explore vs official history) and 1m/5m quality."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from orb_pullback import backtest, runtime_config
from orb_pullback.config import load_config
from tests.conftest import full_flat_session

DAY = date(2024, 6, 11)  # Tuesday


@pytest.fixture
def candles(monkeypatch):
    """
    Flat sessions, enough to clear warmup. 1m bars agree with 5m; on the last
    day the 15:55 bar's high prints at 15:58.
    """
    five = pd.concat([full_flat_session(d.date()) for d in pd.bdate_range("2024-05-13", DAY)])
    five.loc[five.index[-1], "high"] = 20010.0
    one = pd.concat([five.set_index(five.index + pd.Timedelta(minutes=k)) for k in range(5)]).sort_index()
    one.loc[one.index[-5:], "high"] = 20001.0
    one.loc[one.index[-2], "high"] = 20010.0
    monkeypatch.setattr(backtest, "prepare_history", lambda i, **k: five)
    monkeypatch.setattr(backtest, "load_range", lambda i, tf, s, e: one)
    monkeypatch.setattr(backtest, "detect_roll_for_session", lambda *a, **k: False)


def _reports() -> Path:
    return Path(load_config()["paths"]["reports_dir"])


def test_1530_session_tail_is_not_a_false_1m_5m_mismatch(candles) -> None:
    result = backtest.run_backtest("MNQ")

    assert not [r for r in result.rejects if r.reason == "mismatch_1m_5m"]


@pytest.mark.parametrize(
    "env", [{"ORB_EXPLORE_MODE": "1"}, {"ORB_CONFIG_SOURCE": "runtime"}]
)
def test_explore_run_leaves_official_history_reports_alone(candles, monkeypatch, env) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    reports = _reports()
    reports.mkdir(exist_ok=True)
    official = {
        "trades_MNQ_history.csv": "official trades",
        "summary_MNQ_history.json": "official summary",
        "funnel_MNQ_history.json": "official funnel",
        "rejects_MNQ_history.csv": "official rejects",
        "manual_review_pack.json": "official pack",
    }
    for name, text in official.items():
        (reports / name).write_text(text, encoding="utf-8")

    backtest.main()

    assert {n: (reports / n).read_text(encoding="utf-8") for n in official} == official
    for name in (
        "trades_MNQ_history_explore.csv",
        "summary_MNQ_history_explore.json",
        "funnel_MNQ_history_explore.json",
        "rejects_MNQ_history_explore.csv",
    ):
        assert (reports / name).exists(), name
    assert (reports / "annotations" / "MNQ" / "history_explore").is_dir()
    assert not (reports / "annotations" / "MNQ" / "history").exists()


def test_official_run_still_writes_history(candles) -> None:
    backtest.main()

    assert (_reports() / "trades_MNQ_history.csv").exists()
    assert not (_reports() / "trades_MNQ_history_explore.csv").exists()


def test_explore_job_reports_verdict_on_explore_sample(monkeypatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(runtime_config.subprocess, "run", lambda cmd, **k: calls.append(cmd))

    assert runtime_config.run_explore_backtest()["ok"]

    assert "'history_explore'" in calls[1][-1]
    assert "'history')" not in calls[1][-1]
