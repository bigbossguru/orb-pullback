#!/usr/bin/env python3
"""Download and store candles: futures plus every stock that was in a weekly top-N of the history."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, timedelta

from orb_pullback.config import load_config
from orb_pullback.data.accumulate import refresh_symbols
from orb_pullback.data.calendars import calendar_problem, refresh_earnings
from orb_pullback.data.universe import (
    ensure_equity_instruments,
    equity_top,
    futures_symbols,
    refresh_screen,
    refresh_universe_csv,
    screen_is_fresh,
    survivor_bias_disclaimer,
)

log = logging.getLogger("accumulate")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--refresh-universe", action="store_true", help="download the S&P 500 and Nasdaq-100 lists again")
    p.add_argument("--futures-only", action="store_true")
    args = p.parse_args()

    cfg = load_config()
    today = date.today()
    if args.refresh_universe:
        path, n = refresh_universe_csv(cfg)
        log.info("Candidates: %s symbols in %s", n, path)
    cfg = ensure_equity_instruments(cfg)
    problem = calendar_problem(cfg, today)
    if problem:
        log.error(problem)

    symbols = futures_symbols(cfg)
    if not args.futures_only:
        log.info(survivor_bias_disclaimer())
        if not screen_is_fresh(cfg, today):
            log.info("Ranking data for %s symbols", refresh_screen(cfg))
        weeks = [today - timedelta(weeks=i) for i in range(12)]  # Yahoo keeps about 60 sessions of 5m
        stocks = list(dict.fromkeys(s for w in weeks for s in equity_top(cfg, w)))
        log.info("Stocks in a weekly top-N over the last 12 weeks: %s", len(stocks))
        unknown = refresh_earnings(stocks, cfg)
        if unknown:
            log.warning("Earnings dates unknown, not traded: %s", ", ".join(unknown))
        symbols += stocks

    log.info("Downloading %s symbols", len(symbols))
    missing = refresh_symbols(symbols, cfg)
    log.info("Done, without data: %s", len(missing))
    return 1 if set(missing) & set(futures_symbols(cfg)) else 0


if __name__ == "__main__":
    sys.exit(main())
