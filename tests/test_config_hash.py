"""§9.2: config hash is format-independent; calendar lock tolerates future appends."""

from __future__ import annotations

from datetime import date

import yaml

from orb_pullback import config
from orb_pullback.config import (
    DEFAULT_CONFIG_PATH,
    calendar_hash,
    config_hash,
    load_config,
    lock_date_et,
    rules_lock_fields,
    rules_lock_mismatch,
)

HEADER = "date,event_type,note,source\n"
PAST = "2020-01-02,NFP,release,x\n"
FUTURE = "2099-01-01,SHORT_SESSION,closed,x\n"


def test_config_hash_ignores_line_endings_and_dump_roundtrip(tmp_path) -> None:
    text = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")
    lf, crlf, dumped = (tmp_path / n for n in ("lf.yaml", "crlf.yaml", "dumped.yaml"))
    lf.write_bytes(text.encode("utf-8"))
    crlf.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    dumped.write_text(yaml.safe_dump(yaml.safe_load(text), sort_keys=False), encoding="utf-8")

    assert config_hash(lf) == config_hash(crlf) == config_hash(dumped) == config_hash(source="factory")


def test_config_hash_changes_with_params(tmp_path) -> None:
    cfg = load_config(source="factory")
    cfg["limits"]["max_trades_per_day"] += 1
    path = tmp_path / "changed.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    assert config_hash(path) != config_hash(source="factory")


def test_calendar_hash_covers_only_rows_through_date(tmp_path) -> None:
    path = tmp_path / "cal.csv"
    path.write_text(HEADER + PAST, encoding="utf-8")
    base = calendar_hash(date(2026, 12, 30), path)

    path.write_text(HEADER + PAST + FUTURE, encoding="utf-8")
    assert calendar_hash(date(2026, 12, 30), path) == base

    path.write_text(HEADER + PAST.replace("release", "edited") + FUTURE, encoding="utf-8")
    assert calendar_hash(date(2026, 12, 30), path) != base

    path.write_text(HEADER + FUTURE, encoding="utf-8")
    assert calendar_hash(date(2026, 12, 30), path) != base


def test_rules_lock_mismatch(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ORB_STATE_DIR", str(tmp_path))
    cal = tmp_path / "cal.csv"
    cal.write_text(HEADER + PAST, encoding="utf-8")
    monkeypatch.setattr(config, "calendar_path", lambda cfg=None: cal)

    lock = rules_lock_fields()
    assert rules_lock_mismatch(lock) == ""

    cal.write_text(HEADER + PAST + FUTURE, encoding="utf-8")
    assert rules_lock_mismatch(lock) == ""

    cal.write_text(HEADER + FUTURE, encoding="utf-8")
    assert "mismatch" in rules_lock_mismatch(lock)

    assert "mismatch" in rules_lock_mismatch({**lock, "config_hash": "other"})
    # No calendar hash: refuse the append without declaring the sample void.
    reason = rules_lock_mismatch({"config_hash": lock["config_hash"]})
    assert reason and "mismatch" not in reason


def test_lock_date_is_eastern() -> None:
    assert lock_date_et({"locked_at_utc": "2027-01-01T03:00:00+00:00"}) == date(2026, 12, 31)


def test_locked_config_hash_tracks_effective_strategy_params(tmp_path, monkeypatch) -> None:
    """§9.2: changing session/warmup/verdict/instruments must void the lock hash.

    Volume overlays must not jailbreak paths, but strategy sections in the locked
    snapshot (and factory when pinned) are part of the official rules.
    """
    monkeypatch.setenv("ORB_STATE_DIR", str(tmp_path))
    locked = tmp_path / "locked_config.yaml"
    base = load_config(source="factory")
    locked.write_text(yaml.safe_dump(base), encoding="utf-8")

    h0 = config_hash(source="locked")

    # Mutate strategy sections that pin_overlay used to overwrite from factory.
    mutated = yaml.safe_load(locked.read_text(encoding="utf-8"))
    mutated["session"]["last_entry_bar_open"] = "12:00"
    mutated["warmup"]["eligible_sessions"] = 99
    mutated["verdict"]["min_expectancy_r"] = 9.9
    mutated["instruments"]["MNQ"]["point_value"] = 99.0
    locked.write_text(yaml.safe_dump(mutated), encoding="utf-8")

    assert config_hash(source="locked") != h0
    loaded = load_config(source="locked")
    assert loaded["session"]["last_entry_bar_open"] == "12:00"
    assert loaded["warmup"]["eligible_sessions"] == 99
    assert loaded["verdict"]["min_expectancy_r"] == 9.9
    assert loaded["instruments"]["MNQ"]["point_value"] == 99.0
    # Paths still come from factory (jailbreak guard).
    assert loaded["paths"] == base["paths"]
