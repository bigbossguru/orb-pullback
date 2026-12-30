"""Explore overlay vs locked config sources."""

from __future__ import annotations

from orb_pullback.config import (
    config_hash,
    load_config,
    locked_config_path,
    read_rules_lock,
    rules_lock_mismatch,
    runtime_config_path,
)
from orb_pullback.runtime_config import (
    apply_strategy_overrides,
    ensure_runtime_config,
    lock_runtime_and_void_forward,
    save_runtime_config,
    use_config_source,
)


def test_runtime_and_locked_sources(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ORB_STATE_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)  # lock archives reports/ relative to cwd; keep host files safe
    factory = load_config(source="factory")
    draft = apply_strategy_overrides(
        factory,
        {"or_filter": {**(factory.get("or_filter") or {}), "require_volume_vs_avg": False}},
    )
    save_runtime_config(draft)
    assert runtime_config_path().exists()

    with use_config_source("runtime"):
        assert load_config()["or_filter"]["require_volume_vs_avg"] is False
        explore_h = config_hash()

    # Before lock, auto uses factory (no locked file yet)
    assert load_config(source="auto")["or_filter"].get("require_volume_vs_avg") == factory["or_filter"].get(
        "require_volume_vs_avg"
    )

    result = lock_runtime_and_void_forward()
    assert result["ok"]
    assert locked_config_path().exists()
    assert load_config(source="locked")["or_filter"]["require_volume_vs_avg"] is False
    assert config_hash(source="locked") == explore_h
    assert config_hash(source="auto") == explore_h
    assert rules_lock_mismatch(read_rules_lock()) == ""


def test_ensure_runtime_creates_from_factory(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ORB_STATE_DIR", str(tmp_path))
    cfg = ensure_runtime_config()
    assert runtime_config_path().exists()
    assert "or_filter" in cfg
