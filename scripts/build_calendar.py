"""Rebuild calendar_events.csv from verified public schedules."""

from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "config" / "calendar_events.csv"

# FOMC decision day = second day of meeting. Source: federalreserve.gov
FOMC = [
    ("2024-01-31", "meeting Jan 30-31"),
    ("2024-03-20", "meeting Mar 19-20"),
    ("2024-05-01", "meeting Apr 30-May 1"),
    ("2024-06-12", "meeting Jun 11-12"),
    ("2024-07-31", "meeting Jul 30-31"),
    ("2024-09-18", "meeting Sep 17-18"),
    ("2024-11-07", "meeting Nov 6-7"),
    ("2024-12-18", "meeting Dec 17-18"),
    ("2025-01-29", "meeting Jan 28-29"),
    ("2025-03-19", "meeting Mar 18-19"),
    ("2025-05-07", "meeting May 6-7"),
    ("2025-06-18", "meeting Jun 17-18"),
    ("2025-07-30", "meeting Jul 29-30"),
    ("2025-09-17", "meeting Sep 16-17"),
    ("2025-10-29", "meeting Oct 28-29"),
    ("2025-12-10", "meeting Dec 9-10"),
    ("2026-01-28", "meeting Jan 27-28"),
    ("2026-03-18", "meeting Mar 17-18"),
    ("2026-04-29", "meeting Apr 28-29"),
    ("2026-06-17", "meeting Jun 16-17"),
    ("2026-07-29", "meeting Jul 28-29"),
    ("2026-09-16", "meeting Sep 15-16"),
    ("2026-10-28", "meeting Oct 27-28"),
    ("2026-12-09", "meeting Dec 8-9"),
    # 2027 — verified 2026-12-30 from federalreserve.gov/monetarypolicy/fomccalendars.htm
    ("2027-01-27", "meeting Jan 26-27"),
    ("2027-03-17", "meeting Mar 16-17"),
    ("2027-04-28", "meeting Apr 27-28"),
    ("2027-06-09", "meeting Jun 8-9"),
    ("2027-07-28", "meeting Jul 27-28"),
    ("2027-09-15", "meeting Sep 14-15"),
    ("2027-10-27", "meeting Oct 26-27 Monetary Policy Strategy"),
    ("2027-11-17", "meeting Nov 16-17"),
]

# CPI — verified 2026-12-30 from https://www.bls.gov/schedule/news_release/cpi.htm
CPI = [
    "2024-01-11", "2024-02-13", "2024-03-12", "2024-04-10", "2024-05-15", "2024-06-12",
    "2024-07-11", "2024-08-14", "2024-09-11", "2024-10-10", "2024-11-13", "2024-12-11",
    "2025-01-15", "2025-02-12", "2025-03-12", "2025-04-10", "2025-05-13", "2025-06-11",
    "2025-07-15", "2025-08-12", "2025-09-11", "2025-10-24", "2025-12-18",
    "2026-01-13", "2026-02-13", "2026-03-11", "2026-04-10", "2026-05-12", "2026-06-10",
    "2026-07-14", "2026-08-12", "2026-09-11", "2026-10-14", "2026-11-10", "2026-12-10",
    "2027-01-13", "2027-02-11", "2027-03-10", "2027-04-13", "2027-05-12", "2027-06-10",
    "2027-07-14", "2027-08-11", "2027-09-14", "2027-10-14", "2027-11-10", "2027-12-10",
]

# NFP — verified 2026-12-30 from https://www.bls.gov/schedule/news_release/empsit.htm
NFP = [
    "2024-01-05", "2024-02-02", "2024-03-08", "2024-04-05", "2024-05-03", "2024-06-07",
    "2024-07-05", "2024-08-02", "2024-09-06", "2024-10-04", "2024-11-01", "2024-12-06",
    "2025-01-10", "2025-02-07", "2025-03-07", "2025-04-04", "2025-05-02", "2025-06-06",
    "2025-07-03", "2025-08-01", "2025-09-05", "2025-11-20", "2025-12-16",
    "2026-01-09", "2026-02-11", "2026-03-06", "2026-04-03", "2026-05-08", "2026-06-05",
    "2026-07-02", "2026-08-07", "2026-09-04", "2026-10-02", "2026-11-06", "2026-12-04",
    "2027-01-08", "2027-02-05", "2027-03-05", "2027-04-02", "2027-05-07", "2027-06-04",
    "2027-07-02", "2027-08-06", "2027-09-03", "2027-10-08", "2027-11-05", "2027-12-03",
]

# Equity-index early close / halt days that leave RTH 9:30-16:00 incomplete.
# 2026 from cmegroup.com/trading-hours; 2024-2025 federal holiday pattern + known specials.
SHORT = [
    ("2024-01-15", "MLK Day equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2024-02-19", "Presidents Day equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2024-03-29", "Good Friday equity index early close", "https://www.cmegroup.com/trading-hours"),
    ("2024-05-27", "Memorial Day equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2024-06-19", "Juneteenth equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2024-07-03", "Independence Day observed / early close", "https://www.cmegroup.com/trading-hours"),
    ("2024-07-04", "Independence Day closed/short", "https://www.cmegroup.com/trading-hours"),
    ("2024-09-02", "Labor Day equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2024-11-28", "Thanksgiving equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2024-11-29", "Day after Thanksgiving early close", "https://www.cmegroup.com/trading-hours"),
    ("2024-12-24", "Christmas Eve early close", "https://www.cmegroup.com/trading-hours"),
    ("2024-12-25", "Christmas Day closed", "https://www.cmegroup.com/trading-hours"),
    ("2025-01-09", "National Day of Mourning early close ~08:30 CT",
     "https://www.cmegroup.com/content/dam/cmegroup/notices/ser/2025/01/ser-9499r.pdf"),
    ("2025-01-20", "MLK Day equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2025-02-17", "Presidents Day equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2025-04-18", "Good Friday equity index early close", "https://www.cmegroup.com/trading-hours"),
    ("2025-05-26", "Memorial Day equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2025-06-19", "Juneteenth equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2025-07-03", "Independence Day observed early close", "https://www.cmegroup.com/trading-hours"),
    ("2025-07-04", "Independence Day closed/short", "https://www.cmegroup.com/trading-hours"),
    ("2025-09-01", "Labor Day equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2025-11-27", "Thanksgiving equity index early halt", "https://www.cmegroup.com/trading-hours"),
    ("2025-11-28", "Day after Thanksgiving early close", "https://www.cmegroup.com/trading-hours"),
    ("2025-12-24", "Christmas Eve early close", "https://www.cmegroup.com/trading-hours"),
    ("2025-12-25", "Christmas Day closed", "https://www.cmegroup.com/trading-hours"),
    ("2026-01-19", "MLK Day equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-02-16", "Presidents Day equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-04-03", "Good Friday equity index early close 08:15 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-05-25", "Memorial Day equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-06-19", "Juneteenth equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-07-03", "Independence Day observed equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-09-07", "Labor Day equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-11-26", "Thanksgiving equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-11-27", "Day after Thanksgiving equity index close 12:15 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-12-24", "Christmas Eve equity index close 12:15 CT", "https://www.cmegroup.com/trading-hours"),
    ("2026-12-25", "Christmas Day closed", "https://www.cmegroup.com/trading-hours"),
    ("2027-01-01", "New Year's Day closed", "https://www.cmegroup.com/trading-hours"),
    ("2027-01-18", "MLK Day equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2027-02-15", "Presidents Day equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2027-03-26", "Good Friday equity index closed", "https://www.cmegroup.com/trading-hours"),
    ("2027-05-31", "Memorial Day equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2027-06-18", "Juneteenth observed equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2027-06-19", "Juneteenth (Saturday)", "https://www.cmegroup.com/trading-hours"),
    ("2027-07-05", "Independence Day observed equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2027-09-06", "Labor Day equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2027-11-25", "Thanksgiving equity index halt 12:00 CT", "https://www.cmegroup.com/trading-hours"),
    ("2027-11-26", "Day after Thanksgiving equity index close 12:15 CT", "https://www.cmegroup.com/trading-hours"),
    ("2027-12-24", "Christmas Day observed equity index closed", "https://www.cmegroup.com/trading-hours"),
    ("2027-12-25", "Christmas Day (Saturday)", "https://www.cmegroup.com/trading-hours"),
]

FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
BLS_CPI = "https://www.bls.gov/schedule/news_release/cpi.htm"
BLS_NFP = "https://www.bls.gov/schedule/news_release/empsit.htm"


def main() -> None:
    rows: list[dict[str, str]] = []
    for d, note in FOMC:
        rows.append({"date": d, "event_type": "FOMC", "note": f"FOMC decision day ({note})", "source": FED})
    for d in CPI:
        rows.append({"date": d, "event_type": "CPI", "note": "CPI release", "source": BLS_CPI})
    for d in NFP:
        rows.append({"date": d, "event_type": "NFP", "note": "Employment Situation release", "source": BLS_NFP})
    for d, note, src in SHORT:
        rows.append({"date": d, "event_type": "SHORT_SESSION", "note": note, "source": src})
    rows.sort(key=lambda r: (r["date"], r["event_type"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["date", "event_type", "note", "source"])
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} rows -> {OUT}")


if __name__ == "__main__":
    main()
