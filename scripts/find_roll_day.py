#!/usr/bin/env python3
"""Find the session on which Yahoo switched a continuous future to the next contract (spec 3.1).

Compares e.g. ES=F with the named next contract (ESH27.CME) by session: the switch day is the
first session whose closes match the new contract. Prints rows for config/roll_days.csv; the
file is edited by hand so every date in it has been looked at.

Usage: python scripts/find_roll_day.py H27        (H=Mar, M=Jun, U=Sep, Z=Dec + year)
"""

from __future__ import annotations

import sys

import pandas as pd
import yfinance as yf


def closes(ticker: str) -> pd.Series:
    df = yf.download(ticker, period="60d", interval="5m", progress=False, auto_adjust=False)
    if df.empty:
        raise SystemExit(f"No data for {ticker}")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df["Close"].tz_convert("America/New_York").between_time("09:30", "15:59")


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    code = sys.argv[1].upper()
    print("symbol,date,source")
    for symbol in ("ES", "NQ", "MES", "MNQ"):
        cont, new = closes(f"{symbol}=F"), closes(f"{symbol}{code}.CME")
        joined = pd.concat({"cont": cont, "new": new}, axis=1).dropna()
        diff = ((joined["cont"] - joined["new"]).abs() / joined["new"]).groupby(joined.index.date).median()
        print(f"# {symbol} median distance to {code}, last 16 sessions: "
              + " ".join(f"{d:%m-%d}={v:.4%}" for d, v in diff.tail(16).items()))
        off = diff[diff > 0.0005]
        after = diff.index[diff.index > off.index[-1]] if len(off) else []
        print(f"{symbol},{after[0]},yahoo {symbol}=F vs {symbol}{code}.CME" if len(after) else f"# {symbol}: no switch found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
