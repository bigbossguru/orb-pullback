from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from orb_pullback.config import load_config
from orb_pullback.profiles import factory_overrides, save_profile, set_active

ET = ZoneInfo("America/New_York")
DAY = date(2024, 7, 24)  # Wednesday; its 16 sessions of history avoid every roll window


@pytest.fixture
def cfg(tmp_path):
    base = load_config()
    for k, v in base["paths"].items():
        base["paths"][k] = str(tmp_path / v)
    data = base["data"]
    data["candles_dir"] = str(tmp_path / "candles")
    data["earnings_cache"] = str(tmp_path / "earnings.csv")
    data["daily_screen"] = str(tmp_path / "daily_screen.parquet")
    data["calendar_csv"] = str(tmp_path / "calendar.csv")
    pd.DataFrame(
        {"date": ["2099-01-01"] * 3, "event_type": ["FOMC", "CPI", "NFP"], "source": "test"}
    ).to_csv(data["calendar_csv"], index=False)
    return base


@pytest.fixture
def profile_id(cfg):
    rec = save_profile("test", factory_overrides(), cfg)
    set_active(rec["profile_id"], cfg)
    return rec["profile_id"]


def at(hhmm: str, day: date = DAY) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=ET)


def sessions(last: date, n: int) -> list[date]:
    out, d = [], last
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def bars(day: date, rows: list[tuple], *, start: str = "09:30", minutes: int = 5) -> pd.DataFrame:
    idx = pd.DatetimeIndex([at(start, day) + timedelta(minutes=minutes * i) for i in range(len(rows))])
    return pd.DataFrame(rows, index=idx, columns=["open", "high", "low", "close", "volume"], dtype=float)


# A hand-made long setup around ORH 102, ORL 100, W 2, Mid 101, touch zone 102.5.
SETUP = [
    (100.0, 101.0, 100.0, 100.5, 3000),  # 09:30 OR
    (100.5, 102.0, 100.25, 101.5, 3000),  # 09:35 OR
    (101.5, 101.75, 100.0, 101.0, 3000),  # 09:40 OR
    (101.0, 101.5, 100.75, 101.25, 1500),  # 09:45 still inside
    (101.25, 103.0, 101.0, 102.75, 4000),  # 09:50 impulse
    (102.75, 103.0, 102.25, 102.5, 1500),  # 09:55 pullback: lower close, touches the zone
    (102.5, 103.25, 102.5, 103.0, 1600),  # 10:00 signal: entry 103.5, stop 102.0
]
SIGNAL = {"impulse_ts": at("09:50"), "signal_ts": at("10:00"), "entry_stop": 103.5, "stop_price": 102.0}


def full_day(day: date, rows: list[tuple], tail: tuple = (103.0, 103.25, 102.75, 103.0, 1000)) -> pd.DataFrame:
    return bars(day, rows + [tail] * (78 - len(rows)))


def history(day: date = DAY, n: int = 16) -> pd.DataFrame:
    """Quiet earlier sessions: average volume 2000 per bar, daily range 8 (so W = 2 is 0.25 ATR)."""
    rows = [(100.0, 104.0, 96.0, 100.0, 2000)] + [(100.0, 100.5, 99.5, 100.0, 2000)] * 77
    return pd.concat([bars(d, rows) for d in sessions(day, n + 1)[:-1]])


def mirror(rows: list[tuple], pivot: float = 100.0) -> list[tuple]:
    return [(2 * pivot - o, 2 * pivot - lo, 2 * pivot - h, 2 * pivot - c, v) for o, h, lo, c, v in rows]
