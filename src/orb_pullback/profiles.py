"""Immutable strategy profiles (§8.4)."""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from orb_pullback.atomic_io import atomic_write_json
from orb_pullback.config import deep_merge, load_config, resolve_path

def _profiles_dir(cfg: dict[str, Any] | None = None) -> Path:
    cfg = cfg or load_config()
    return resolve_path(cfg, "paths", "profiles_dir")


def _active_path(cfg: dict[str, Any] | None = None) -> Path:
    return resolve_path(cfg or load_config(), "paths", "state_dir") / "active_profile.json"


def _live_path(cfg: dict[str, Any] | None = None) -> Path:
    return resolve_path(cfg or load_config(), "paths", "state_dir") / "live_profile.json"


def _pending_path(cfg: dict[str, Any] | None = None) -> Path:
    return resolve_path(cfg or load_config(), "paths", "state_dir") / "pending_profile.json"


def profile_id_for(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


EDITABLE = (
    "session",
    "or_filter",
    "impulse",
    "pullback",
    "ema_filter",
    "targets",
    "atr",
    "avg_volume",
    "costs",
    "account_sim",
    "limits",
)


def factory_overrides() -> dict[str, Any]:
    """Everything a profile may change, with the values of the factory config."""
    cfg = load_config()
    return {k: cfg[k] for k in EDITABLE}


# path -> (label, min, max); None = unbounded. Integers in the factory config must stay integers.
RANGES: dict[str, tuple[str, float | None, float | None]] = {
    "or_filter.w_atr_min": ("W / ATR, минимум", 0, 10),
    "or_filter.w_atr_max": ("W / ATR, максимум", 0, 10),
    "atr.period": ("Период ATR", 2, 60),
    "avg_volume.lookback_sessions": ("Средний объём, сессий", 1, 60),
    "impulse.body_to_range_min": ("Тело / диапазон", 0, 1),
    "impulse.close_location_min": ("Положение закрытия", 0, 1),
    "impulse.volume_vs_avg_min": ("Объём к среднему", 0, 100),
    "impulse.vwap_lookback_bars": ("Наклон VWAP, свечей", 1, 77),
    "pullback.window_bars": ("Окно отката", 1, 77),
    "pullback.touch_offset_w": ("Зона касания, W", 0, 5),
    "pullback.max_stop_distance_w": ("Стоп не дальше, W", 0.01, 10),
    "pullback.order_active_bars": ("Жизнь заявки, свечей", 1, 77),
    "ema_filter.fast": ("EMA быстрая", 1, 500),
    "ema_filter.slow": ("EMA медленная", 2, 500),
    "targets.reward_risk": ("Тейк, R", 0.1, 100),
    "account_sim.starting_equity": ("Начальный капитал", 1, None),
    "account_sim.risk_fraction": ("Риск на сделку", 0.0001, 1),
    "account_sim.max_position_pct": ("Предел одной позиции", 0.01, 10),
    "account_sim.max_gross_exposure_pct": ("Предел всех позиций", 0.01, 10),
    "limits.max_trades_per_day": ("Сделок в день", 1, 100),
    "limits.drawdown_warn_r": ("Предупреждать о просадке, R", 0.1, None),
    "limits.max_futures_positions": ("Позиций по фьючерсам", 1, 4),
    "limits.max_equity_positions": ("Позиций по акциям", 1, 100),
    "costs.futures.commission_per_contract_per_side": ("Фьючерсы: комиссия", 0, None),
    "costs.futures.slippage_ticks": ("Фьючерсы: проскальзывание", 0, 100),
    "costs.equities.commission_per_share_per_side": ("Акции: комиссия", 0, None),
    "costs.equities.commission_min_per_side": ("Акции: минимум комиссии", 0, None),
    "costs.equities.slippage": ("Акции: проскальзывание", 0, None),
}
TIMES = {
    "or_start": "Начало OR",
    "or_end": "Конец OR",
    "order_cancel_time": "Отмена заявок",
    "flatten_bar_open": "Закрытие позиций",
}


def _leaves(d: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        out.update(_leaves(v, f"{prefix}{k}.") if isinstance(v, dict) else {f"{prefix}{k}": v})
    return out


def validate_profile_overrides(overrides: dict[str, Any], cfg: dict[str, Any] | None = None) -> list[str]:
    """Problems in Russian, ready for the form; empty means the profile may be saved."""
    cfg = cfg or load_config()
    factory = _leaves({k: cfg[k] for k in EDITABLE})
    values = {**factory, **_leaves(overrides)}
    errors = [f"Неизвестный параметр: {k}" for k in values if k not in factory]

    for path, base in factory.items():
        v, (label, lo, hi) = values[path], RANGES.get(path, (path, None, None))
        if isinstance(base, bool):
            if not isinstance(v, bool):
                errors.append(f"{label}: нужно да или нет.")
        elif isinstance(base, (int, float)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                errors.append(f"{label}: нужно число.")
            elif isinstance(base, int) and int(v) != v:
                errors.append(f"{label}: нужно целое число.")
            elif (lo is not None and v < lo) or (hi is not None and v > hi):
                errors.append(f"{label}: допустимо от {lo:g}" + (f" до {hi:g}." if hi is not None else "."))

    step, minutes = int(values["session.bar_minutes"]), {}
    for key, label in TIMES.items():
        raw = str(values[f"session.{key}"])
        try:
            t = datetime.strptime(raw, "%H:%M")
        except ValueError:
            errors.append(f"{label}: нужно время ЧЧ:ММ.")
            continue
        minutes[key] = 60 * t.hour + t.minute
        if len(raw) != 5 or minutes[key] % step:
            errors.append(f"{label}: время должно совпадать с началом {step}-минутной свечи.")
    if len(minutes) == len(TIMES):
        open_, close = (int(cfg["session"][k][:2]) * 60 + int(cfg["session"][k][3:]) for k in ("rth_start", "rth_end"))
        order = [open_, *minutes.values(), close]
        if order[0] > order[1] or any(x >= y for x, y in zip(order[1:], order[2:], strict=False)):
            errors.append("Порядок времён: открытие, начало OR, конец OR, отмена заявок, закрытие позиций, конец сессии.")
    if errors:
        return errors

    if values["or_filter.w_atr_min"] >= values["or_filter.w_atr_max"]:
        errors.append("Минимум W / ATR должен быть меньше максимума.")
    if values["ema_filter.fast"] >= values["ema_filter.slow"]:
        errors.append("Быстрая EMA должна быть короче медленной.")
    warm = int(cfg["warmup"]["eligible_sessions"])
    if values["atr.period"] + 1 > warm or values["avg_volume.lookback_sessions"] > warm:
        errors.append(f"Не хватит истории: прогрев {warm} сессий, ATR нужно на одну больше периода.")
    return errors


def save_profile(name: str, overrides: dict[str, Any], cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    errors = validate_profile_overrides(overrides, cfg)
    if errors:
        raise ValueError("; ".join(errors))
    if not name.strip():
        raise ValueError("Нужно имя профиля.")
    payload = {
        "name": name.strip(),
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "overrides": overrides,
    }
    pid = profile_id_for(payload)
    record = {**payload, "profile_id": pid, "uuid": str(uuid.uuid4())}
    path = _profiles_dir(cfg) / f"{pid}.json"
    atomic_write_json(path, record)
    return record


def list_profiles(cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    d = _profiles_dir(cfg)
    if not d.exists():
        return []
    out: list[dict[str, Any]] = []
    for p in sorted(d.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    return out


def load_profile(profile_id: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    path = _profiles_dir(cfg) / f"{profile_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Нет профиля {profile_id}")
    rec = json.loads(path.read_text(encoding="utf-8"))
    if profile_id_for({k: rec.get(k) for k in ("name", "created_at_utc", "overrides")}) != profile_id:
        raise ValueError(f"Файл профиля {profile_id} изменён вручную: содержимое не соответствует ID")
    return rec


# Two independent selections: the backtest profile switches at once, the live one only
# through `pending` at the next session (spec 8.4).


def _selected(path: Path, cfg: dict[str, Any] | None) -> dict[str, Any] | None:
    if not path.exists():
        return None
    return load_profile(json.loads(path.read_text(encoding="utf-8"))["profile_id"], cfg)


def ensure_default_profile(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """The backtest profile; created from the factory config on first use."""
    cfg = cfg or load_config()
    active = read_active(cfg)
    if active is None:
        active = save_profile("factory", factory_overrides(), cfg)
        set_active(active["profile_id"], cfg)
    return active


def read_active(cfg: dict[str, Any] | None = None) -> dict[str, Any] | None:
    return _selected(_active_path(cfg), cfg)


def read_pending(cfg: dict[str, Any] | None = None) -> dict[str, Any] | None:
    return _selected(_pending_path(cfg), cfg)


def live_profile(cfg: dict[str, Any]) -> dict[str, Any]:
    """The profile live paper runs on; starts as a copy of the backtest selection."""
    path = _live_path(cfg)
    rec = _selected(path, cfg)
    if rec is None:
        rec = ensure_default_profile(cfg)
        atomic_write_json(path, {"profile_id": rec["profile_id"]})
    return rec


def set_active(profile_id: str, cfg: dict[str, Any] | None = None) -> None:
    load_profile(profile_id, cfg)
    atomic_write_json(_active_path(cfg), {"profile_id": profile_id})


def set_pending(profile_id: str, cfg: dict[str, Any], today: date) -> None:
    """`today` is the New York date: the profile starts on a later session."""
    load_profile(profile_id, cfg)
    atomic_write_json(_pending_path(cfg), {"profile_id": profile_id, "set_on_date": today.isoformat()})


def clear_pending(cfg: dict[str, Any] | None = None) -> None:
    _pending_path(cfg).unlink(missing_ok=True)


def promote_pending(cfg: dict[str, Any], session_day: date) -> bool:
    """Called once when a session starts. True when the live profile changed."""
    path = _pending_path(cfg)
    if not path.exists():
        return False
    meta = json.loads(path.read_text(encoding="utf-8"))
    if date.fromisoformat(meta["set_on_date"]) >= session_day:
        return False
    load_profile(meta["profile_id"], cfg)
    atomic_write_json(_live_path(cfg), {"profile_id": meta["profile_id"]})
    clear_pending(cfg)
    return True


def effective_config(profile: dict[str, Any] | None = None, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    if profile is None:
        profile = ensure_default_profile(cfg)
    return deep_merge(cfg, profile.get("overrides") or {})


def reset_to_factory(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Select a factory profile for the backtest, reusing an existing identical one."""
    factory = factory_overrides()
    record = next((p for p in list_profiles(cfg) if p.get("overrides") == factory), None)
    record = record or save_profile("factory", factory, cfg)
    set_active(record["profile_id"], cfg)
    return record
