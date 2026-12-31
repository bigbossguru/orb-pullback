"""Spec section 9 metrics."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from orb_pullback.config import is_futures

EMPTY = {
    "n": 0,
    "n_independent": 0,
    "win_rate": None,
    "expectancy_r": None,
    "expectancy_ci": None,
    "profit_factor": None,
    "max_drawdown_r": None,
    "max_loss_streak": None,
    "total_r": None,
    "total_pnl": None,
}


def chronological(trades: pd.DataFrame) -> pd.DataFrame:
    """Order by exit time: R curve, drawdown and streaks depend on it."""
    if trades.empty or "exit_ts" not in trades.columns:
        return trades
    ts = pd.to_datetime(trades["exit_ts"], utc=True, errors="coerce", format="ISO8601")
    return trades.loc[ts.sort_values(kind="stable").index]


def independent_key(trades: pd.DataFrame, cfg: dict) -> pd.Series:
    """Same key = same bet: one index (ES and MES, NQ and MNQ) or one stock on one day."""
    index = trades["symbol"].map(lambda s: cfg["instruments"].get(s, {}).get("index", s))
    return trades["date"].astype(str) + "|" + index


def asset_class(symbol: str, cfg: dict) -> str:
    return "futures" if symbol in cfg["instruments"] and is_futures(cfg, symbol) else "equities"


def compute_metrics(
    trades: pd.DataFrame,
    *,
    key: pd.Series | None = None,
    bootstrap_samples: int = 10000,
    bootstrap_seed: int = 42,
    ci: float = 0.95,
) -> dict[str, Any]:
    """`key` marks trades that are not independent; the interval resamples whole groups of them."""
    if trades is None or trades.empty:
        return dict(EMPTY)
    trades = chronological(trades)
    r = trades["r_multiple"].astype(float).to_numpy()
    gain, loss = float(r[r > 0].sum()), float(-r[r < 0].sum())
    equity = np.cumsum(r)
    peak = np.maximum(np.maximum.accumulate(equity), 0.0)  # the curve starts at 0R

    streak = worst = 0
    for x in r:
        streak = streak + 1 if x < 0 else 0
        worst = max(worst, streak)

    groups = np.arange(len(r)) if key is None else pd.factorize(key.loc[trades.index])[0]
    sums, sizes = np.bincount(groups, weights=r), np.bincount(groups)
    k = len(sums)
    band = None
    if k >= 2:
        pick = np.random.default_rng(bootstrap_seed).integers(0, k, size=(bootstrap_samples, k))
        means = sums[pick].sum(axis=1) / sizes[pick].sum(axis=1)
        lo, hi = np.quantile(means, [(1 - ci) / 2, (1 + ci) / 2])
        band = (float(lo), float(hi))
    return {
        "n": len(r),
        "n_independent": k,
        "win_rate": float((r > 0).mean()),
        "expectancy_r": float(r.mean()),
        "expectancy_ci": band,
        "profit_factor": gain / loss if loss > 0 else (float("inf") if gain > 0 else None),
        "max_drawdown_r": float((peak - equity).max()),
        "max_loss_streak": worst,
        "total_r": float(r.sum()),
        "total_pnl": float(trades["pnl_dollars"].astype(float).sum()) if "pnl_dollars" in trades else None,
    }


def metrics_from_cfg(trades: pd.DataFrame, cfg: dict) -> dict[str, Any]:
    v = cfg["verdict"]
    return compute_metrics(
        trades,
        key=independent_key(trades, cfg) if not trades.empty else None,
        bootstrap_samples=int(v["bootstrap_samples"]),
        bootstrap_seed=int(v["bootstrap_seed"]),
        ci=float(v["bootstrap_ci"]),
    )


def flag_drawdown(trades: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Set `drawdown_warn` on the trade that first takes a curve the warning distance below its peak.

    Futures and equities, and different profiles, are separate curves.
    """
    if trades.empty:
        return trades
    out = trades.copy()
    out["drawdown_warn"] = False
    warn = float(cfg["limits"]["drawdown_warn_r"])
    for _, g in chronological(out).groupby([out["profile_id"], out["symbol"].map(lambda s: asset_class(s, cfg))]):
        equity = g["r_multiple"].astype(float).cumsum()
        hit = g.index[(equity.cummax().clip(lower=0) - equity) >= warn]
        if len(hit):
            out.loc[hit[0], "drawdown_warn"] = True
    return out
