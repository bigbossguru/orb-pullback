"""Lock paths: UI locks what the form shows; CLI only promotes factory on request."""

from __future__ import annotations

import importlib.util

import pytest

from orb_pullback.config import (
    config_hash,
    load_config,
    locked_config_path,
    project_root,
    read_rules_lock,
    rules_lock_mismatch,
    runtime_config_path,
)
from orb_pullback.runtime_config import (
    apply_strategy_overrides,
    config_diff,
    draft_digest,
    lock_runtime_and_void_forward,
    save_runtime_config,
)


def _draft(risk: float = 0.01, rr: float = 2.0) -> dict:
    return apply_strategy_overrides(
        load_config(source="factory"),
        {"account_sim": {"risk_fraction": risk}, "targets": {"reward_risk": rr}},
    )


def _lock_rules(*argv: str) -> None:
    spec = importlib.util.spec_from_file_location("lock_rules", project_root() / "scripts" / "lock_rules.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main(list(argv))


def test_lock_promotes_the_passed_values_not_the_saved_draft() -> None:
    save_runtime_config(_draft(rr=2.0))
    form = _draft(rr=3.0)
    preview = draft_digest(form)

    assert lock_runtime_and_void_forward(form)["config_hash"] == preview

    assert load_config(source="locked")["targets"]["reward_risk"] == 3.0
    assert load_config(source="runtime")["targets"]["reward_risk"] == 3.0


def test_invalid_form_values_lock_nothing() -> None:
    with pytest.raises(ValueError):
        lock_runtime_and_void_forward(_draft(risk=0.5))
    assert not locked_config_path().exists()


def test_config_diff_lists_changed_leaves_only() -> None:
    factory = load_config(source="factory")
    factory_risk = factory["account_sim"]["risk_fraction"]

    assert config_diff(factory, factory) == []
    assert config_diff(factory, _draft(rr=3.0)) == [
        ("account_sim.risk_fraction", factory_risk, 0.01),
        ("targets.reward_risk", 2.0, 3.0),
    ]


@pytest.mark.parametrize("argv", [(), ("--keep-ui-lock",)])
def test_cli_without_from_factory_keeps_ui_lock_and_draft(argv) -> None:
    lock_runtime_and_void_forward(_draft(risk=0.01))
    locked_h = config_hash(source="locked")

    _lock_rules(*argv)

    assert config_hash(source="locked") == locked_h
    assert load_config(source="runtime")["account_sim"]["risk_fraction"] == 0.01
    assert read_rules_lock()["source"] == "keep_ui_lock"


def test_cli_from_factory_promotes_and_resets_stale_draft() -> None:
    factory_risk = load_config(source="factory")["account_sim"]["risk_fraction"]
    lock_runtime_and_void_forward(_draft(risk=0.01))

    _lock_rules("--from-factory")

    assert load_config(source="locked")["account_sim"]["risk_fraction"] == factory_risk
    assert load_config(source="runtime")["account_sim"]["risk_fraction"] == factory_risk
    assert read_rules_lock()["source"] == "factory"
    assert rules_lock_mismatch(read_rules_lock()) == ""


def test_cli_first_lock_promotes_factory_and_resets_draft() -> None:
    save_runtime_config(_draft(risk=0.01))

    _lock_rules()

    assert locked_config_path().exists()
    assert runtime_config_path().read_bytes() == locked_config_path().read_bytes()
    assert read_rules_lock()["source"] == "factory"


def test_cli_rejects_both_source_flags() -> None:
    with pytest.raises(SystemExit):
        _lock_rules("--from-factory", "--keep-ui-lock")
