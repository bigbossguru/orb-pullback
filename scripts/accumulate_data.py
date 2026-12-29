"""Fetch and accumulate MNQ/MES 5m+1m candles from Yahoo Finance."""

from __future__ import annotations

import sys
from datetime import date, timedelta

from orb_pullback.calendar_events import EventCalendar
from orb_pullback.config import load_config
from orb_pullback.data.accumulate import accumulate_available
from orb_pullback.data.quality import check_session
from orb_pullback.data.session import filter_rth
from orb_pullback.data.store import list_saved_dates, load_session


def main() -> int:
    cfg = load_config()
    cal = EventCalendar()
    if not cal.has_news_calendar():
        print("STOP: calendar missing CPI/NFP/FOMC — paper trading would be disabled")
        return 2

    unreliable = False
    for instrument in cfg["instruments"]:
        print(f"Accumulating {instrument}...")
        written = accumulate_available(instrument, lookback_calendar_days=60, overwrite_unlocked=False)
        print(f"  newly written: {len(written)} -> {written[-5:] if written else []}")
        dates = list_saved_dates(instrument, "5m")
        print(f"  saved 5m sessions: {len(dates)}")
        print(f"  saved 1m sessions: {len(list_saved_dates(instrument, '1m'))}")
        checked = 0
        for d in reversed(dates):
            df5 = load_session(instrument, "5m", d)
            df1 = load_session(instrument, "1m", d)
            if df5 is None or filter_rth(df5, d).dropna(subset=["close"]).empty:
                continue
            q = check_session(df5, d, df1)
            checked += 1
            if q.volumes_unreliable:
                unreliable = True
                print(f"  VOLUME UNRELIABLE on {d}: {q.notes}")
            if q.missing_5m:
                print(f"  missing bars {d}: {len(q.missing_5m)}")
            if checked >= 8:
                break
        if checked == 0:
            print("  no RTH sessions with bars to quality-check")

    if unreliable:
        print("STOP: volumes unreliable — OR/avg volume filters depend on them")
        return 1
    print("Accumulation OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
