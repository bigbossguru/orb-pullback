"""Load the single strategy configuration file."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_PATH = Path(
    os.environ.get("ORB_CONFIG", Path(__file__).resolve().parents[2] / "config" / "config.yaml")
)


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    with config_path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Config must be a mapping: {config_path}")
    return data


def config_hash(path: str | Path | None = None) -> str:
    """Stable content hash for rule lock (§9.2)."""
    import hashlib

    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    return hashlib.sha256(config_path.read_bytes()).hexdigest()[:16]
