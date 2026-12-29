"""Scaffold smoke test (critical strategy tests land in Stage 3)."""

from orb_pullback import __version__
from orb_pullback.config import load_config


def test_package_version() -> None:
    assert __version__


def test_config_loads() -> None:
    cfg = load_config()
    assert cfg["primary_instrument"] == "MNQ"
    assert cfg["costs"]["commission_per_contract_per_side"] == 1.0
