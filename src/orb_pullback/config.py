"""Load and validate factory / profile configuration."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


def project_root() -> Path:
    return ROOT


def default_config_path() -> Path:
    env = os.environ.get("ORB_CONFIG")
    if env:
        return Path(env)
    return ROOT / "config" / "config.yaml"


def load_yaml(path: Path | str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Config root must be a mapping: {path}")
    return data


def load_config(path: Path | str | None = None) -> dict[str, Any]:
    return load_yaml(path or default_config_path())


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def resolve_path(cfg: dict[str, Any], *keys: str) -> Path:
    node: Any = cfg
    for key in keys:
        node = node[key]
    p = Path(str(node))
    if not p.is_absolute():
        p = ROOT / p
    return p


def instrument_meta(cfg: dict[str, Any], symbol: str) -> dict[str, Any]:
    instruments = cfg.get("instruments", {})
    if symbol not in instruments:
        raise KeyError(f"Unknown instrument: {symbol}")
    meta = dict(instruments[symbol])
    meta["symbol"] = symbol
    return meta


def is_futures(cfg: dict[str, Any], symbol: str) -> bool:
    return instrument_meta(cfg, symbol).get("asset_class", "futures") == "futures"
