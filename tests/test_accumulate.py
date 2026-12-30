"""Candle accumulation never loses saved bars; yfinance cache location is applied."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from orb_pullback.data import accumulate, loader
from orb_pullback.data.store import load_session, save_session
from tests.conftest import full_flat_session

DAY = date(2024, 6, 11)  # Tuesday


def _minutes(bars_5m: pd.DataFrame) -> pd.DataFrame:
    return pd.concat([bars_5m.set_index(bars_5m.index + pd.Timedelta(minutes=k)) for k in range(5)]).sort_index()


@pytest.fixture
def feed(monkeypatch):
    bars: dict[str, pd.DataFrame] = {}
    monkeypatch.setattr(accumulate, "fetch_instrument_bars", lambda i, tf, s, e: bars[tf])
    monkeypatch.setattr(accumulate, "detect_roll_for_session", lambda *a, **k: False)
    monkeypatch.setattr(accumulate, "_today_et", lambda: DAY + timedelta(days=1))
    return bars


def _overwrite(how: str) -> None:
    if how == "accumulate":
        accumulate.accumulate_available("MNQ", overwrite_unlocked=True)
    else:
        accumulate.persist_session_bars("MNQ", DAY, overwrite=True)


@pytest.mark.parametrize("how", ["accumulate", "persist"])
def test_partial_refetch_keeps_saved_bars_and_updates_overlap(feed, how: str) -> None:
    full = full_flat_session(DAY)
    save_session("MNQ", "5m", DAY, full)
    save_session("MNQ", "1m", DAY, _minutes(full))
    partial = full_flat_session(DAY, px=20100.0).iloc[:40]
    feed["5m"], feed["1m"] = partial, _minutes(partial)

    _overwrite(how)

    saved = load_session("MNQ", "5m", DAY)
    assert len(saved) == 78
    assert saved["close"].iloc[0] == 20100.0 and saved["close"].iloc[-1] == 20000.0
    assert not saved["missing_flag"].any()
    assert len(load_session("MNQ", "1m", DAY)) == 78 * 5


def test_refetch_with_different_holes_saves_the_union(feed) -> None:
    full = full_flat_session(DAY)
    save_session("MNQ", "5m", DAY, full.iloc[:60])
    feed["5m"], feed["1m"] = full.iloc[10:], full.iloc[0:0]

    _overwrite("accumulate")

    assert list(load_session("MNQ", "5m", DAY).index) == list(full.index)


@pytest.mark.parametrize("from_env", [True, False])
def test_loader_points_yfinance_tz_cache_at_cache_dir(monkeypatch, tmp_path, from_env: bool) -> None:
    seen: list[str] = []
    monkeypatch.setattr(loader.yf, "set_tz_cache_location", seen.append, raising=False)
    monkeypatch.setattr(loader, "_tz_cache_dir", None)
    if from_env:
        monkeypatch.setenv("YF_CACHE_DIR", str(tmp_path / "from_env"))
        expected = tmp_path / "from_env"
    else:
        monkeypatch.delenv("YF_CACHE_DIR", raising=False)
        expected = loader.Path(loader.load_config()["data"]["yfinance_cache_dir"])

    loader._setup_cache()
    loader._setup_cache()

    assert seen == [str(expected)]
    assert expected.is_dir()
