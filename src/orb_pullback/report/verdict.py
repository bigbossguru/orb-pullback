"""Console report (spec section 9): backtest and live paper, by profile and asset class."""

from __future__ import annotations

import json
import sys

from orb_pullback.config import load_config, resolve_path
from orb_pullback.data.universe import survivor_bias_disclaimer
from orb_pullback.profiles import load_profile
from orb_pullback.report.badges import tuned_on_history_badge
from orb_pullback.report.journals import read_journal
from orb_pullback.report.metrics import asset_class, metrics_from_cfg


def main() -> int:
    cfg = load_config()
    need = int(cfg["verdict"]["min_trades_for_conclusion"])
    print(survivor_bias_disclaimer())
    print("ES/MES и NQ/MNQ дают почти одни и те же сигналы: порог и интервал считаются по независимым сделкам.")
    for title, key in (("BACKTEST", "trades_journal"), ("LIVE PAPER", "live_trades_journal")):
        trades = read_journal(resolve_path(cfg, "paths", key))
        print(f"\n=== {title}: сделок {len(trades)}")
        if trades.empty:
            continue
        for (pid, kind), g in trades.groupby(["profile_id", trades["symbol"].map(lambda s: asset_class(s, cfg))]):
            m = metrics_from_cfg(g, cfg)
            print(f"\nprofile_id={pid} {kind}")
            print(json.dumps(m, indent=2))
            if m["n_independent"] < need:
                print("Недостаточно данных для выводов о прибыльности")
            try:
                badge = tuned_on_history_badge(load_profile(pid, cfg))
            except (FileNotFoundError, ValueError):
                badge = None
            if badge and title == "BACKTEST":
                print(badge)
    return 0


if __name__ == "__main__":
    sys.exit(main())
