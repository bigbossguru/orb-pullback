"""Shared synthetic session builders and filesystem isolation for tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

ET = ZoneInfo("America/New_York")


@pytest.fixture(autouse=True)
def _isolate_runtime_dirs(tmp_path, monkeypatch):
    """
    Keep tests from touching Docker volume reports/state/data.

    chdir into a temp tree so relative paths.reports_dir / data dirs stay local,
    and symlink project config/ so calendar CSV still resolves.
    """
    from orb_pullback.config import project_root

    state = tmp_path / "state"
    reports = tmp_path / "reports"
    data = tmp_path / "data"
    state.mkdir()
    reports.mkdir()
    data.mkdir()
    cfg_link = tmp_path / "config"
    if not cfg_link.exists():
        cfg_link.symlink_to(project_root() / "config", target_is_directory=True)
    monkeypatch.setenv("ORB_STATE_DIR", str(state))
    monkeypatch.chdir(tmp_path)
    yield


def make_session(
    d: date,
    rows: list[tuple[int, int, float, float, float, float, float]],
) -> pd.DataFrame:
    """rows: (hour, minute, o, h, l, c, v)"""
    idx = []
    data = []
    for h, m, o, hi, lo, c, v in rows:
        idx.append(datetime(d.year, d.month, d.day, h, m, tzinfo=ET))
        data.append({"open": o, "high": hi, "low": lo, "close": c, "volume": v})
    return pd.DataFrame(data, index=pd.DatetimeIndex(idx))


def full_flat_session(d: date, px: float = 20000.0, vol: float = 1000.0) -> pd.DataFrame:
    """78 flat RTH bars for ATR warmup scaffolding."""
    start = datetime(d.year, d.month, d.day, 9, 30, tzinfo=ET)
    idx = [start + timedelta(minutes=5 * i) for i in range(78)]
    data = [{"open": px, "high": px + 1, "low": px - 1, "close": px, "volume": vol} for _ in idx]
    return pd.DataFrame(data, index=pd.DatetimeIndex(idx))


@pytest.fixture
def tick() -> float:
    return 0.25
