"""Position size (spec 6.1 and 6.2)."""

from __future__ import annotations

import math

from orb_pullback.config import is_futures
from orb_pullback.execution.simulator import costs_for


def _risk_units(risk: float, stop_dist: float, cost: dict) -> int:
    """floor(risk / (stop distance + costs per unit)). Costs are both commissions and both slippages,
    so a plain stop-out never loses more than the budget."""
    points = (stop_dist + 2 * cost["slip"]) * cost["point_value"]
    n = risk / (points + 2 * cost["per_unit"])
    if cost["minimum"]:
        n = min(n, (risk - 2 * cost["minimum"]) / points)
    return max(0, math.floor(n))


def size_units(
    *, mode: str, equity: float, entry_stop: float, stop: float, symbol: str, cfg: dict, open_notional: float = 0.0
) -> int:
    """`strategy`: one contract; `account`: risk-based with exposure caps.

    Equities in `strategy` mode use the risk formula on the *starting* equity, not one share:
    the $1 minimum commission would otherwise swamp the result (a 2R winner booked as a loss).
    """
    acct = cfg["account_sim"]
    futures = is_futures(cfg, symbol)
    if mode == "strategy":
        if futures:
            return 1
        equity, open_notional = float(acct["starting_equity"]), 0.0
    units = _risk_units(equity * float(acct["risk_fraction"]), abs(entry_stop - stop), costs_for(cfg, symbol))
    if not futures:
        room = min(float(acct["max_position_pct"]) * equity, float(acct["max_gross_exposure_pct"]) * equity - open_notional)
        units = min(units, max(0, math.floor(room / entry_stop)))
    return max(units, 1) if mode == "strategy" else units
