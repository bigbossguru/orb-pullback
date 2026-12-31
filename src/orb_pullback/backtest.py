"""Backtest over the local candle history: strategy statistics (6.1) and account simulation (6.2)."""

from __future__ import annotations

import logging
import sys
from collections import Counter
from datetime import datetime, timezone

import pandas as pd

from orb_pullback.atomic_io import atomic_write_json
from orb_pullback.config import load_config, resolve_path
from orb_pullback.data.calendars import refresh_earnings
from orb_pullback.data.universe import ensure_equity_instruments, equity_top, futures_symbols, survivor_bias_disclaimer
from orb_pullback.day_runner import load_symbol, run_book
from orb_pullback.profiles import effective_config, ensure_default_profile
from orb_pullback.report.journals import REJECT_COLS, TRADE_COLS, reject_to_row, trade_to_row, write_journal
from orb_pullback.report.metrics import asset_class, flag_drawdown
from orb_pullback.signals.types import TradeResult

log = logging.getLogger(__name__)


def run_backtest(cfg: dict | None = None, *, fetch_earnings: bool = True) -> list[TradeResult]:
    base = cfg or load_config()
    profile = ensure_default_profile(base)
    pid = profile["profile_id"]
    ecfg = ensure_equity_instruments(effective_config(profile, base))
    log.info(survivor_bias_disclaimer())

    candles = resolve_path(ecfg, "data", "candles_dir")
    local = {p.parent.name for p in candles.glob("*/5m_rth.parquet")} & set(ecfg["instruments"])
    data = {s: load_symbol(s, ecfg) for s in sorted(local)}
    # A day newer than the last full session is still being downloaded, not a bad day.
    days = {s: {x for x in d.trade_days(ecfg) if x <= max(d.complete)} for s, d in data.items()}
    calendar = sorted(set().union(*days.values())) if days else []
    futures = [s for s in futures_symbols(ecfg) if s in data]
    # A stock is traded only in weeks when it was in the top-N by earlier volume.
    top = {d: equity_top(ecfg, d) for d in calendar}
    used = {s for names in top.values() for s in names if s in data}
    no_dates = refresh_earnings(sorted(used), ecfg) if fetch_earnings and used else []

    equity = float(ecfg["account_sim"]["starting_equity"])
    trades: list[TradeResult] = []
    account: list[TradeResult] = []
    rejects, account_rejects = [], []
    sized: Counter = Counter()
    for d in calendar:
        signals = []
        for s in futures + [x for x in top[d] if x in data]:
            if d not in days[s]:
                continue
            found, refused = data[s].signals(d, ecfg, pid)
            signals += found
            rejects += refused
        if not signals:
            continue
        book, refused = run_book(signals, data, ecfg, mode="strategy", equity=equity)
        rejects += refused
        trades += [o.result.trade for o in book.orders if o.result.trade]

        book, refused = run_book(signals, data, ecfg, mode="account", equity=equity, equity_rank=top[d])
        account_rejects += refused
        account += [o.result.trade for o in book.orders if o.result.trade]
        equity = book.final_equity
        for o in book.orders:
            sized[asset_class(o.signal.symbol, ecfg), "placed"] += 1
        for r in refused:
            if r.reason == "size_zero_skip":
                sized[asset_class(r.symbol, ecfg), "skipped"] += 1

    def journal(items: list[TradeResult]) -> pd.DataFrame:
        items = sorted(items, key=lambda t: (t.exit_ts, t.symbol))
        return flag_drawdown(pd.DataFrame([trade_to_row(t) for t in items], columns=TRADE_COLS), ecfg)

    path = resolve_path(ecfg, "paths", "trades_journal")
    write_journal(path, journal(trades), TRADE_COLS)
    write_journal(path.with_name("trades_account_sim.csv"), journal(account), TRADE_COLS)
    for target, items in (
        (resolve_path(ecfg, "paths", "rejects_journal"), rejects),
        (path.with_name("rejects_account_sim.csv"), account_rejects),
    ):
        write_journal(target, [reject_to_row(r, pid) for r in items], REJECT_COLS)

    excluded: dict[str, dict] = {}
    for s in sorted(used | set(futures)):
        for d, why in data[s].problems.items():
            if data[s].complete and d <= max(data[s].complete):
                excluded.setdefault(d.isoformat(), {"reason": why, "symbols": []})["symbols"].append(s)
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "profile_id": pid,
        "first_day": calendar[0].isoformat() if calendar else None,
        "last_day": calendar[-1].isoformat() if calendar else None,
        "futures": futures,
        "equities_traded": len(used),
        "equities_top_n": int(ecfg["equities"]["top_n"]),
        "equities_missing_candles": sorted({s for names in top.values() for s in names} - set(data)),
        "earnings_unknown": no_dates,
        "account": {
            "start_equity": float(ecfg["account_sim"]["starting_equity"]),
            "end_equity": round(equity, 2),
            "sizing": {
                k: {"placed": sized[k, "placed"], "skipped": sized[k, "skipped"]} for k in ("futures", "equities")
            },
        },
        "excluded_days": dict(sorted(excluded.items())),
    }
    atomic_write_json(path.with_name("backtest_summary.json"), summary)
    log.info("Backtest: strategy=%s account=%s rejects=%s profile=%s", len(trades), len(account), len(rejects), pid)
    return trades


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run_backtest()
    return 0


if __name__ == "__main__":
    sys.exit(main())
