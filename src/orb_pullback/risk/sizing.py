"""Account simulation sizing (strategy stats always use 1 contract)."""

from __future__ import annotations

import math

from orb_pullback.signals.types import Setup


def contracts_for_setup(
    setup: Setup,
    equity: float,
    *,
    risk_fraction: float,
    point_value: float,
    commission_per_side: float,
    slip_ticks: int,
    tick_size: float,
) -> int:
    if setup.side == "long":
        stop_dist = setup.entry_stop - setup.stop
    else:
        stop_dist = setup.stop - setup.entry_stop
    if stop_dist <= 0:
        return 0
    # costs per contract: commission both sides + 1 tick slip entry + 1 tick slip stop
    costs = commission_per_side * 2 + (slip_ticks * tick_size * point_value) * 2
    risk_dollars = equity * risk_fraction
    per_contract = stop_dist * point_value + costs
    if per_contract <= 0:
        return 0
    return max(0, math.floor(risk_dollars / per_contract))
