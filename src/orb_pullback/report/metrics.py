"""Performance metrics and bootstrap CI for expectancy in R."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from orb_pullback.signals.types import Trade


@dataclass
class Metrics:
    n: int
    win_rate: float
    expectancy_r: float
    ci_low: float
    ci_high: float
    profit_factor: float
    max_dd_r: float
    max_loss_streak: int
    total_r: float
    total_dollars: float


def _drawdown_r(rs: list[float]) -> float:
    peak = 0.0
    equity = 0.0
    max_dd = 0.0
    for r in rs:
        equity += r
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return max_dd


def _loss_streak(rs: list[float]) -> int:
    best = cur = 0
    for r in rs:
        if r < 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def bootstrap_mean_ci(
    values: list[float],
    samples: int = 10_000,
    seed: int = 42,
    alpha: float = 0.05,
) -> tuple[float, float]:
    if not values:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    arr = np.asarray(values, dtype=float)
    means = np.empty(samples, dtype=float)
    n = len(arr)
    for i in range(samples):
        means[i] = rng.choice(arr, size=n, replace=True).mean()
    low = float(np.quantile(means, alpha / 2))
    high = float(np.quantile(means, 1 - alpha / 2))
    return low, high


def compute_metrics(trades: list[Trade], samples: int = 10_000, seed: int = 42) -> Metrics:
    rs = [t.r_multiple for t in trades]
    dollars = [t.pnl_dollars for t in trades]
    n = len(rs)
    if n == 0:
        return Metrics(0, 0, 0, float("nan"), float("nan"), 0, 0, 0, 0, 0)
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = gross_win / gross_loss if gross_loss > 0 else float("inf") if gross_win > 0 else 0.0
    e = float(np.mean(rs))
    lo, hi = bootstrap_mean_ci(rs, samples=samples, seed=seed)
    return Metrics(
        n=n,
        win_rate=len(wins) / n,
        expectancy_r=e,
        ci_low=lo,
        ci_high=hi,
        profit_factor=pf,
        max_dd_r=_drawdown_r(rs),
        max_loss_streak=_loss_streak(rs),
        total_r=float(sum(rs)),
        total_dollars=float(sum(dollars)),
    )


def verdict(metrics: Metrics, cfg: dict) -> str:
    need = int(cfg["verdict"]["min_forward_trades_mnq"])
    if metrics.n < need:
        return "Недостаточно данных"
    ok = (
        metrics.expectancy_r >= cfg["verdict"]["min_expectancy_r"]
        and metrics.profit_factor >= cfg["verdict"]["min_profit_factor"]
        and metrics.max_dd_r <= cfg["verdict"]["max_drawdown_r"]
    )
    if not ok:
        return "Критерии не выполнены"
    if metrics.ci_low <= 0:
        return "Преимущество статистически не доказано"
    return "Критерии выполнены"
