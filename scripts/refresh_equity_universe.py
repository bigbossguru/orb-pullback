#!/usr/bin/env python3
"""Refresh config/equity_universe.csv from Wikipedia S&P 500 + Nasdaq-100 (§3.2)."""

from __future__ import annotations

import logging
import sys

from orb_pullback.config import load_config
from orb_pullback.data.universe import refresh_universe_csv, survivor_bias_disclaimer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def main() -> int:
    cfg = load_config()
    logging.info(survivor_bias_disclaimer())
    path, n = refresh_universe_csv(cfg)
    logging.info("Wrote %s symbols → %s", n, path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
