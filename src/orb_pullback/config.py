"""Load strategy configuration (factory image / runtime explore / locked)."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import yaml

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = Path(os.environ.get("ORB_CONFIG", _PROJECT_ROOT / "config" / "config.yaml"))

ConfigSource = Literal["factory", "runtime", "locked", "auto"]


def project_root() -> Path:
    return _PROJECT_ROOT


def state_dir() -> Path:
    """Runtime volume directory (Docker: /app/state)."""
    env = os.environ.get("ORB_STATE_DIR")
    if env:
        return Path(env)
    # Prefer path from factory config when available; fall back to ./state.
    try:
        factory = _load_yaml(DEFAULT_CONFIG_PATH)
        rel = (factory.get("paths") or {}).get("state_dir", "state")
        p = Path(rel)
        return p if p.is_absolute() else _PROJECT_ROOT / p
    except Exception:
        return _PROJECT_ROOT / "state"


def runtime_config_path() -> Path:
    return state_dir() / "runtime_config.yaml"


def locked_config_path() -> Path:
    return state_dir() / "locked_config.yaml"


def explore_job_path() -> Path:
    return state_dir() / "explore_job.json"


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Config must be a mapping: {path}")
    return data


def resolve_config_path(source: ConfigSource | None = None) -> Path:
    """
    factory — image/defaults
    runtime — Explore draft if present else factory
    locked  — official Lock snapshot if present else factory
    auto    — ORB_CONFIG_SOURCE env, else locked-if-present else factory
              (live / engines use this; Explore sets ORB_CONFIG_SOURCE=runtime)
    """
    src: ConfigSource
    if source is not None:
        src = source
    else:
        env = os.environ.get("ORB_CONFIG_SOURCE", "auto").strip().lower()
        src = env if env in {"factory", "runtime", "locked", "auto"} else "auto"  # type: ignore[assignment]

    if src == "factory":
        return DEFAULT_CONFIG_PATH
    if src == "runtime":
        path = runtime_config_path()
        return path if path.exists() else DEFAULT_CONFIG_PATH
    if src == "locked":
        path = locked_config_path()
        return path if path.exists() else DEFAULT_CONFIG_PATH
    # auto
    locked = locked_config_path()
    if locked.exists():
        return locked
    return DEFAULT_CONFIG_PATH


def pin_overlay_roots(cfg: dict[str, Any]) -> dict[str, Any]:
    """
    Keep volume YAML from redirecting writes (paths + data dirs).

    Strategy sections (session, warmup, verdict, instruments, limits, …) come from
    the overlay so locked/runtime snapshots match what engines actually run (§9.2).
    """
    import copy

    factory = _load_yaml(DEFAULT_CONFIG_PATH)
    out = copy.deepcopy(cfg)
    if "paths" in factory:
        out["paths"] = copy.deepcopy(factory["paths"])
    # Pin only filesystem roots under data; keep history_start and other rules.
    f_data = factory.get("data") or {}
    o_data = dict(out.get("data") or {})
    for key in ("candles_dir", "cache_dir", "yfinance_cache_dir", "calendar_csv"):
        if key in f_data:
            o_data[key] = copy.deepcopy(f_data[key])
    if o_data:
        out["data"] = o_data
    return out


def load_config(
    path: str | Path | None = None,
    *,
    source: ConfigSource | None = None,
) -> dict[str, Any]:
    if path is not None:
        raw = _load_yaml(Path(path))
        try:
            resolved = Path(path).resolve()
            overlays = {runtime_config_path().resolve(), locked_config_path().resolve()}
            if resolved in overlays:
                return pin_overlay_roots(raw)
        except OSError:
            pass
        return raw

    # Resolve effective source the same way resolve_config_path does.
    src: ConfigSource
    if source is not None:
        src = source
    else:
        env = os.environ.get("ORB_CONFIG_SOURCE", "auto").strip().lower()
        src = env if env in {"factory", "runtime", "locked", "auto"} else "auto"  # type: ignore[assignment]

    resolved = resolve_config_path(src)
    data = _load_yaml(resolved)
    if src in {"runtime", "locked"} or (
        src == "auto" and locked_config_path().exists() and resolved == locked_config_path()
    ):
        return pin_overlay_roots(data)
    return data


def calendar_path(cfg: dict[str, Any] | None = None) -> Path:
    cfg = cfg if cfg is not None else load_config(source="factory")
    cal_rel = cfg.get("data", {}).get("calendar_csv", "config/calendar_events.csv")
    cal_path = Path(cal_rel)
    if not cal_path.is_absolute():
        cal_path = _PROJECT_ROOT / cal_rel
    return cal_path


def config_hash(
    path: str | Path | None = None,
    *,
    source: ConfigSource | None = None,
) -> str:
    """
    Stable content hash of the config used by engines (§9.2).

    Hashes the parsed mapping with sorted keys, so line endings, comments, key
    order and safe_dump round-trips don't change it. When `source` is used (no
    explicit path), hashes the *effective* load_config() result — including
    path pins — so factory changes that affect live/forward void the lock.
    The calendar is locked separately, see calendar_hash().
    """
    if path is not None:
        return _digest(_load_yaml(Path(path)))
    return _digest(load_config(source=source))


def _digest(data: Any) -> str:
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def calendar_hash(through: date, path: str | Path | None = None) -> str:
    """Hash of (date, event_type, note) for calendar rows dated on or before `through`."""
    cal_path = Path(path) if path is not None else calendar_path()
    rows: list[tuple[str, str, str]] = []
    if cal_path.exists():
        with cal_path.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                day = date.fromisoformat(row["date"].strip())
                if day <= through:
                    rows.append((day.isoformat(), row["event_type"].strip(), row["note"].strip()))
    return _digest(sorted(rows))


def lock_time_et(lock: dict[str, Any]) -> datetime | None:
    """Lock timestamp in ET (naive timestamps are UTC)."""
    raw = lock.get("locked_at_utc") or lock.get("locked_at")
    if not raw:
        return None
    ts = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(ZoneInfo("America/New_York"))


def lock_date_et(lock: dict[str, Any]) -> date | None:
    """ET calendar date of the lock timestamp."""
    ts = lock_time_et(lock)
    return ts.date() if ts is not None else None


def rules_lock_fields() -> dict[str, str]:
    """Fields to store in rules_lock.json for the current locked rules."""
    now = datetime.now(timezone.utc).isoformat()
    cfg = load_config(source="locked")
    digest = config_hash(source="locked")
    return {
        "config_hash": digest,
        "calendar_hash_through_lock": calendar_hash(
            lock_date_et({"locked_at_utc": now}), calendar_path(cfg)
        ),
        "tag": f"rules-lock-{digest}",
        "locked_at_utc": now,
    }


def read_rules_lock() -> dict[str, Any] | None:
    path = state_dir() / "rules_lock.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def rules_lock_mismatch(lock: dict[str, Any]) -> str:
    """
    Empty string if `lock` still matches the current rules, else the reason.

    Reasons containing "mismatch" mean the forward sample is void. Calendar rows
    dated after the lock date are ignored, so appending future events is safe.
    """
    locked = str(lock.get("config_hash", ""))
    if not locked:
        return "rules_lock empty"
    current = config_hash(source="locked")
    if locked != current:
        return f"rules_lock mismatch locked={locked} current={current}"
    stored = lock.get("calendar_hash_through_lock")
    through = lock_date_et(lock)
    if not stored or through is None:
        return "rules_lock incomplete (no calendar hash or lock date) — run scripts/lock_rules.py"
    cal_path = calendar_path(load_config(source="locked"))
    if stored != calendar_hash(through, cal_path):
        return f"rules_lock mismatch: calendar rows dated <= {through} changed"
    return ""
