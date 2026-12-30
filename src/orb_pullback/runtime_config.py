"""Explore / Lock runtime config overlay in the state volume."""

from __future__ import annotations

import copy
import os
import subprocess
import sys
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import yaml

from orb_pullback.atomic_io import atomic_write_bytes, atomic_write_json, atomic_write_text
from orb_pullback.config import (
    DEFAULT_CONFIG_PATH,
    _digest,
    config_hash,
    explore_job_path,
    load_config,
    locked_config_path,
    pin_overlay_roots,
    rules_lock_fields,
    runtime_config_path,
    state_dir,
)
from orb_pullback.report.artifacts import EXPLORE_SAMPLE, archive_voided_forward_sample


STRATEGY_SECTIONS = (
    "or_filter",
    "impulse",
    "pullback",
    "targets",
    "limits",
    "avg_volume",
    "atr",
    "account_sim",
    "costs",
)


def _factory_paths_and_data(factory: dict[str, Any]) -> dict[str, Any]:
    """Force filesystem roots / tickers from factory — never trust volume YAML paths."""
    return {
        "paths": copy.deepcopy(factory.get("paths") or {}),
        "data": copy.deepcopy(factory.get("data") or {}),
        "instruments": copy.deepcopy(factory.get("instruments") or {}),
        "primary_instrument": factory.get("primary_instrument"),
        "session": copy.deepcopy(factory.get("session") or {}),
        "warmup": copy.deepcopy(factory.get("warmup") or {}),
        "live": copy.deepcopy(factory.get("live") or {}),
        "verdict": copy.deepcopy(factory.get("verdict") or {}),
    }


def sanitize_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Keep strategy edits; pin paths/instruments/session scaffolding to factory."""
    factory = load_config(source="factory")
    out = copy.deepcopy(cfg)
    pinned = _factory_paths_and_data(factory)
    out.update(pinned)
    # Re-apply strategy sections from cfg (overrides pin where intentional).
    for key in STRATEGY_SECTIONS:
        if key in cfg:
            out[key] = copy.deepcopy(cfg[key])
    return out


def validate_strategy(cfg: dict[str, Any]) -> None:
    or_f = cfg.get("or_filter") or {}
    w_min = float(or_f.get("w_atr_min", 0))
    w_max = float(or_f.get("w_atr_max", 0))
    if w_min > w_max:
        raise ValueError(f"or_filter.w_atr_min ({w_min}) > w_atr_max ({w_max})")
    rr = float((cfg.get("targets") or {}).get("reward_risk", 0))
    if rr <= 0:
        raise ValueError("targets.reward_risk must be > 0")
    risk = float((cfg.get("account_sim") or {}).get("risk_fraction", 0))
    if risk <= 0 or risk > 0.05:
        raise ValueError("account_sim.risk_fraction must be in (0, 0.05]")


def ensure_runtime_config() -> dict[str, Any]:
    """Return runtime draft; create from factory bytes if missing."""
    path = runtime_config_path()
    if path.exists():
        return sanitize_config(load_config(path))
    reset_runtime_to_factory()
    return load_config(path)


def reset_runtime_to_factory() -> None:
    """Drop the Explore draft so it can't be locked later by accident."""
    atomic_write_bytes(runtime_config_path(), DEFAULT_CONFIG_PATH.read_bytes())


def draft_digest(cfg: dict[str, Any]) -> str:
    """The config_hash `cfg` will have once locked."""
    return _digest(pin_overlay_roots(sanitize_config(cfg)))


def config_diff(old: dict[str, Any], new: dict[str, Any], prefix: str = "") -> list[tuple[str, Any, Any]]:
    """Changed leaves as (dotted.key, old, new)."""
    out: list[tuple[str, Any, Any]] = []
    for key in sorted(set(old) | set(new), key=str):
        a, b = old.get(key), new.get(key)
        if isinstance(a, dict) and isinstance(b, dict):
            out.extend(config_diff(a, b, f"{prefix}{key}."))
        elif a != b:
            out.append((f"{prefix}{key}", a, b))
    return out


def save_runtime_config(cfg: dict[str, Any]) -> Path:
    clean = sanitize_config(cfg)
    validate_strategy(clean)
    path = runtime_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(clean, default_flow_style=False, allow_unicode=True, sort_keys=False)
    atomic_write_text(path, text)
    return path


def apply_strategy_overrides(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Deep-merge only STRATEGY_SECTIONS from overrides into a copy of base."""
    out = copy.deepcopy(base)
    for key in STRATEGY_SECTIONS:
        if key not in overrides:
            continue
        if isinstance(out.get(key), dict) and isinstance(overrides[key], dict):
            merged = dict(out[key])
            merged.update(overrides[key])
            out[key] = merged
        else:
            out[key] = copy.deepcopy(overrides[key])
    return sanitize_config(out)


@contextmanager
def use_config_source(source: str) -> Iterator[None]:
    """Test helper: temporarily set ORB_CONFIG_SOURCE (avoid in Streamlit — use subprocess)."""
    prev = os.environ.get("ORB_CONFIG_SOURCE")
    os.environ["ORB_CONFIG_SOURCE"] = source
    try:
        yield
    finally:
        if prev is None:
            os.environ.pop("ORB_CONFIG_SOURCE", None)
        else:
            os.environ["ORB_CONFIG_SOURCE"] = prev


def write_explore_job(**fields: Any) -> None:
    path = explore_job_path()
    payload = {"updated_at_utc": datetime.now(timezone.utc).isoformat(), **fields}
    atomic_write_json(path, payload)


def read_explore_job() -> dict[str, Any] | None:
    path = explore_job_path()
    if not path.exists():
        return None
    import json

    return json.loads(path.read_text(encoding="utf-8"))


def run_explore_backtest() -> dict[str, Any]:
    """Run history backtest in a subprocess so Streamlit env stays on locked/auto."""
    write_explore_job(status="running", message="history backtest started")
    env = os.environ.copy()
    env["ORB_CONFIG_SOURCE"] = "runtime"
    env["ORB_EXPLORE_MODE"] = "1"
    try:
        subprocess.run(
            [sys.executable, "-m", "orb_pullback.backtest"],
            check=True,
            env=env,
            cwd=str(Path(__file__).resolve().parents[2]),
        )
        # Explore verdict only — never rewrite official history/forward reports.
        subprocess.run(
            [
                sys.executable,
                "-c",
                "from orb_pullback.report.verdict import write_section9_report; "
                "from orb_pullback.config import load_config; "
                "cfg=load_config(source='runtime'); "
                f"[write_section9_report(i,'{EXPLORE_SAMPLE}') for i in cfg['instruments']]",
            ],
            check=False,
            env=env,
            cwd=str(Path(__file__).resolve().parents[2]),
        )
        digest = config_hash(source="runtime")
        write_explore_job(status="done", message="explore reports written", explore_hash=digest)
        return {"ok": True, "explore_hash": digest}
    except Exception as exc:
        write_explore_job(status="error", message=str(exc), traceback=traceback.format_exc())
        return {"ok": False, "error": str(exc)}


def lock_runtime_and_void_forward(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Archive forward first, then promote runtime → locked, then write rules_lock last.

    `cfg` (the current form values) is saved as the draft before anything is locked.
    """
    if cfg is not None:
        save_runtime_config(cfg)
    runtime = sanitize_config(ensure_runtime_config())
    validate_strategy(runtime)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    # 1) Archive voided sample + backup forward_lock before switching rules.
    archived = archive_voided_forward_sample(stamp=stamp)
    fl = state_dir() / "forward_lock.json"
    if fl.exists():
        old = fl.read_text(encoding="utf-8")
        atomic_write_text(fl.with_name(f"forward_lock_archived_{stamp}.json"), old)
        atomic_write_json(
            fl,
            {
                "locked_days": [],
                "notes": {},
                "reset_reason": "rules_changed_via_ui",
                "reset_at": stamp,
            },
        )

    # 2) Promote sanitized runtime → locked.
    locked_path = locked_config_path()
    text = yaml.safe_dump(runtime, default_flow_style=False, allow_unicode=True, sort_keys=False)
    atomic_write_text(locked_path, text)

    # 3) rules_lock last (live treats mismatch as void).
    fields = rules_lock_fields()
    digest, tag = fields["config_hash"], fields["tag"]
    lock_path = state_dir() / "rules_lock.json"
    atomic_write_json(
        lock_path,
        {
            **fields,
            "note": "Forward sample starts after this lock. Any rule change voids the sample.",
            "source": "runtime_ui",
        },
    )

    # Reset live day state so old-rules trades don't linger.
    live_state = state_dir() / "live_state.json"
    if live_state.exists():
        atomic_write_json(
            live_state,
            {
                "instrument": runtime.get("live", {}).get("instrument", "MNQ"),
                "session_date": "",
                "phase": "idle",
                "reset_reason": "rules_changed_via_ui",
                "reset_at": stamp,
            },
        )

    return {"ok": True, "config_hash": digest, "tag": tag, "archived": archived}
