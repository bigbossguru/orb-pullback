"""Load the single strategy configuration file."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import yaml

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = Path(os.environ.get("ORB_CONFIG", _PROJECT_ROOT / "config" / "config.yaml"))


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    with config_path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Config must be a mapping: {config_path}")
    return data


def config_hash(path: str | Path | None = None) -> str:
    """
    Stable content hash for rule lock (§9.2).

    Hashes config.yaml plus calendar_events.csv so calendar edits void the
    forward sample the same way parameter edits do.
    """
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    cfg = load_config(config_path)
    root = config_path.parent.parent if config_path.parent.name == "config" else _PROJECT_ROOT
    cal_rel = cfg.get("data", {}).get("calendar_csv", "config/calendar_events.csv")
    cal_path = Path(cal_rel)
    if not cal_path.is_absolute():
        cal_path = root / cal_rel

    h = hashlib.sha256()
    h.update(config_path.read_bytes())
    if cal_path.exists():
        h.update(b"\0calendar\0")
        h.update(cal_path.read_bytes())
    return h.hexdigest()[:16]
