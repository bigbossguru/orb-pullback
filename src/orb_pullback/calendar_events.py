"""Event calendar exclusions per §3.2."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable, Literal

import pandas as pd

from orb_pullback.config import load_config

Purpose = Literal["trade", "avg_volume", "atr"]


@dataclass(frozen=True)
class CalendarEvent:
    date: date
    event_type: str
    note: str
    source: str


def third_friday(year: int, month: int) -> date:
    d = date(year, month, 1)
    # first Friday
    while d.weekday() != 4:
        d += timedelta(days=1)
    return d + timedelta(weeks=2)


def expiration_week_dates(year: int) -> set[date]:
    out: set[date] = set()
    for month in (3, 6, 9, 12):
        fri = third_friday(year, month)
        monday = fri - timedelta(days=4)
        for i in range(5):
            out.add(monday + timedelta(days=i))
    return out


def load_calendar(path: str | Path | None = None) -> list[CalendarEvent]:
    from orb_pullback.config import calendar_path

    csv_path = Path(path) if path else calendar_path()
    df = pd.read_csv(csv_path)
    events: list[CalendarEvent] = []
    for row in df.itertuples(index=False):
        events.append(
            CalendarEvent(
                date=pd.Timestamp(row.date).date(),
                event_type=str(row.event_type),
                note=str(row.note),
                source=str(row.source),
            )
        )
    return events


class EventCalendar:
    def __init__(self, events: Iterable[CalendarEvent] | None = None) -> None:
        self.events = list(events) if events is not None else load_calendar()
        self._by_date: dict[date, list[CalendarEvent]] = {}
        for ev in self.events:
            self._by_date.setdefault(ev.date, []).append(ev)
        years = {ev.date.year for ev in self.events} or {date.today().year}
        years |= {min(years) - 1, max(years) + 1}
        self._exp_weeks: set[date] = set()
        for y in years:
            self._exp_weeks |= expiration_week_dates(y)
        self._roll_days: set[date] = {
            ev.date for ev in self.events if ev.event_type == "ROLL_DAY"
        }
        self._missing_bars: set[date] = {
            ev.date for ev in self.events if ev.event_type == "MISSING_BARS"
        }
        self._short: set[date] = {
            ev.date for ev in self.events if ev.event_type == "SHORT_SESSION"
        }
        self._news: set[date] = {
            ev.date for ev in self.events if ev.event_type in {"FOMC", "CPI", "NFP"}
        }

    def mark_roll_day(self, d: date) -> None:
        self._roll_days.add(d)

    def mark_missing_bars(self, d: date) -> None:
        self._missing_bars.add(d)

    def events_on(self, d: date) -> list[CalendarEvent]:
        return list(self._by_date.get(d, []))

    def is_excluded(self, d: date, purpose: Purpose) -> tuple[bool, str]:
        reasons: list[str] = []
        if d in self._short:
            reasons.append("SHORT_SESSION")
        if d in self._missing_bars:
            # trading gap rules handled in signals; for eligibility columns:
            if purpose in {"avg_volume", "atr"}:
                reasons.append("MISSING_BARS")
        if d in self._roll_days:
            reasons.append("ROLL_DAY")
        if d in self._exp_weeks and d not in self._roll_days:
            if purpose in {"trade", "avg_volume"}:
                reasons.append("EXPIRATION_WEEK")
            # atr: allowed except roll day inside session (roll already caught)
        if d in self._news and purpose == "trade":
            news = [e.event_type for e in self.events_on(d) if e.event_type in {"FOMC", "CPI", "NFP"}]
            reasons.append("+".join(news) if news else "NEWS")

        if not reasons:
            return False, ""
        # SHORT/ROLL always exclude all purposes
        if any(r in {"SHORT_SESSION", "ROLL_DAY"} for r in reasons):
            return True, ",".join(reasons)
        if purpose == "trade" and reasons:
            return True, ",".join(reasons)
        if purpose == "avg_volume" and any(
            r in {"SHORT_SESSION", "MISSING_BARS", "ROLL_DAY", "EXPIRATION_WEEK"} for r in reasons
        ):
            return True, ",".join(reasons)
        if purpose == "atr" and any(r in {"SHORT_SESSION", "MISSING_BARS", "ROLL_DAY"} for r in reasons):
            return True, ",".join(reasons)
        return False, ""

    def list_exclusions(self, start: date, end: date) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        d = start
        while d <= end:
            excl, reason = self.is_excluded(d, "trade")
            if excl:
                out.append({"date": d.isoformat(), "purpose": "trade", "reason": reason})
            d += timedelta(days=1)
        return out

    def has_news_calendar(self) -> bool:
        return bool(self._news)

    def news_covers_session(self, session_date: date) -> bool:
        """
        §8.3: calendar is current only if FOMC, CPI, and NFP each have at least
        one date on or after `session_date` (historical rows alone are not enough).
        """
        for etype in ("FOMC", "CPI", "NFP"):
            dates = [ev.date for ev in self.events if ev.event_type == etype]
            if not dates or max(dates) < session_date:
                return False
        return True
