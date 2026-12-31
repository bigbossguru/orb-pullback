"""Pure data shaping for the screens (no Streamlit): statuses, tables, formatting."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd

from orb_pullback.dashboard.copy import ENTRY_BLOCKS, REASONS
from orb_pullback.data.session import parse_hhmm
from orb_pullback.report.metrics import chronological

DASH = "—"


@dataclass(frozen=True)
class Status:
    code: str
    label: str
    tone: str | None
    reason: str = ""

    @property
    def is_open(self) -> bool:
        return self.code == "open"


# --- formatting -------------------------------------------------------------


def _bad(v: Any) -> bool:
    try:
        return v is None or v == "" or math.isnan(float(v))
    except (TypeError, ValueError):
        return True


def fmt_num(v: Any, digits: int = 2) -> str:
    if _bad(v):
        return DASH
    f = float(v)
    if math.isinf(f):
        return "∞" if f > 0 else "−∞"
    s = f"{f:,.{digits}f}" if abs(f) >= 100_000 else f"{f:.{digits}f}"
    return s.replace(",", " ").replace("-", "−")


def fmt_signed(v: Any, digits: int = 2, suffix: str = "") -> str:
    if _bad(v):
        return DASH
    s = fmt_num(v, digits)
    return f"{'+' if float(v) > 0 else ''}{s}{suffix}"


def fmt_pct(v: Any, digits: int = 1) -> str:
    return DASH if _bad(v) else f"{fmt_num(100 * float(v), digits)}%"


def fmt_volume(v: Any) -> str:
    if _bad(v):
        return DASH
    f = float(v)
    for div, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if f >= div:
            return f"{f / div:.1f}{unit}"
    return f"{f:.0f}"


def tone_of(v: Any) -> str | None:
    if _bad(v) or float(v) == 0:
        return None
    return "ok" if float(v) > 0 else "bad"


def fmt_time(ts: Any) -> str:
    if ts is None or ts == "" or (isinstance(ts, float) and math.isnan(ts)):
        return DASH
    try:
        return pd.Timestamp(ts).strftime("%H:%M")
    except (TypeError, ValueError):
        return DASH


# --- session and live state -------------------------------------------------


def market_phase(now: datetime, cfg: dict) -> Status:
    """Phase by New York clock. Exchange holidays are not known here."""
    s = cfg["session"]
    t = now.time()
    if now.weekday() >= 5:
        return Status("closed", "Выходной", None, "Биржа закрыта, данные последней сессии.")
    if t < parse_hhmm(s["rth_start"]):
        return Status("pre", "До открытия", None, f"Основная сессия начнётся в {s['rth_start']} NY.")
    if t < parse_hhmm(s["or_end"]):
        return Status("or", "Формируется OR", "warn", f"Opening range строится до {s['or_end']} NY.")
    if t < parse_hhmm(s["order_cancel_time"]):
        return Status("entry", "Окно входа", "ok", f"Новые входы возможны до {s['order_cancel_time']} NY.")
    if t < parse_hhmm(s["flatten_bar_open"]):
        return Status("manage", "Сопровождение", "warn", "Новых входов нет, ведутся только открытые позиции.")
    if t < parse_hhmm(s["rth_end"]):
        return Status("flatten", "Закрытие позиций", "warn", f"С {s['flatten_bar_open']} NY позиции закрываются по времени.")
    return Status("closed", "Закрыто", None, "Основная сессия завершена.")


def entry_status(meta: dict, now: datetime, cfg: dict) -> Status:
    """Wording for the decision the live service stored in the snapshot (`entry.code`)."""
    if meta.get("error"):
        return Status("blocked", "Ошибка данных", "bad", str(meta["error"]))
    phase = market_phase(now, cfg)
    if phase.code != "entry":
        return Status("closed", "Входы закрыты", None, phase.reason)
    entry = meta.get("entry") or {}
    code = entry.get("code")
    if code == "scanning":
        n = int(entry.get("signals") or 0)
        return Status("open", "Входы открыты", "ok", f"Идёт поиск сетапа. Сигналов за день: {n}.")
    if code in ENTRY_BLOCKS:
        return Status("blocked", "Входы закрыты", "bad" if code in ("stale", "calendar") else "warn", ENTRY_BLOCKS[code])
    if code in REASONS:
        label, why = REASONS[code]
        return Status("blocked", "Входы закрыты", "warn", f"{label}. {why}")
    return Status("blocked", "Входы закрыты", "warn", "Live-сервис ещё не принял решение по этому инструменту.")


def bar_lag_minutes(last_bar: Any, now: datetime, cfg: dict) -> int | None:
    """How far the last bar's close is behind the session clock (capped at the RTH end)."""
    if not last_bar:
        return None
    ts = pd.Timestamp(last_bar)
    end = datetime.combine(ts.date(), parse_hhmm(cfg["session"]["rth_end"]), tzinfo=ts.tzinfo)
    closed = ts + pd.Timedelta(minutes=int(cfg["session"]["bar_minutes"]))
    return max(0, int((min(pd.Timestamp(now), pd.Timestamp(end)) - closed).total_seconds() // 60))


def heartbeat_age(ts_utc: str | None, now: datetime) -> tuple[str, str]:
    """(text, tone). Older than 5 minutes matches the container healthcheck limit."""
    if not ts_utc:
        return DASH, "bad"
    try:
        t = pd.Timestamp(ts_utc)
        t = t.tz_localize("UTC") if t.tzinfo is None else t
        sec = max(0, int((pd.Timestamp(now) - t).total_seconds()))
    except (TypeError, ValueError):
        return DASH, "bad"
    text = f"{sec} с" if sec < 120 else f"{sec // 60} мин" if sec < 7200 else f"{sec // 3600} ч"
    return text, "ok" if sec <= 300 else "bad"


def live_day_trades(journal: pd.DataFrame, snap: dict, day: str) -> tuple[pd.DataFrame, bool]:
    """Trades of the day; closed live orders until the official journal has them."""
    official = journal[journal["date"].astype(str) == day] if not journal.empty else journal
    if not official.empty:
        return official, False
    rows = [o for o in snap.get("orders", []) if o.get("status") == "filled" and o.get("date") == day]
    return pd.DataFrame(rows), bool(rows)


def order_levels(snap: dict, symbol: str, cfg: dict) -> dict | None:
    """The live order or position of a symbol. Before the fill the take is only planned."""
    od = next((o for o in snap.get("orders", []) if o["symbol"] == symbol and o["status"] in ("working", "open")), None)
    if od is None:
        return None
    entry, stop = od.get("entry_price") or od["entry_stop"], od["stop_price"]
    planned = entry + float(cfg["targets"]["reward_risk"]) * (entry - stop)
    return {
        "side": od["side"],
        "status": od["status"],
        "units": od["contracts"],
        "filled": od.get("entry_price") is not None,
        "entry": entry,
        "stop": stop,
        "take": od.get("take_price") or planned,
        "note": od.get("note"),
        "signal_ts": od["signal_ts"],
        "impulse_ts": od["impulse_ts"],
        "entry_ts": od.get("entry_ts"),
    }


# --- journals ---------------------------------------------------------------


def r_curve(trades: pd.DataFrame) -> pd.DataFrame:
    df = chronological(trades)
    r = df["r_multiple"].astype(float).reset_index(drop=True)
    cum = r.cumsum()
    return pd.DataFrame(
        {
            "n": range(1, len(r) + 1),
            "r": r,
            "cum_r": cum,
            "drawdown": cum - cum.cummax().clip(lower=0),
            "symbol": df["symbol"].to_numpy() if "symbol" in df else "",
            "date": df["date"].astype(str).to_numpy() if "date" in df else "",
        }
    )


def breakdown(trades: pd.DataFrame, by: str) -> pd.DataFrame:
    g = trades.assign(r_multiple=trades["r_multiple"].astype(float)).groupby(by)["r_multiple"]
    out = pd.DataFrame(
        {"n": g.count(), "win": g.apply(lambda s: 100 * (s > 0).mean()), "avg": g.mean(), "total": g.sum()}
    )
    return out.sort_values("total", ascending=False).reset_index().rename(columns={by: "key"})


def drawdown_alerts(trades: pd.DataFrame) -> list[dict]:
    """Trades on which a curve first fell the warning distance below its peak."""
    if trades.empty or "drawdown_warn" not in trades.columns:
        return []
    hit = trades[trades["drawdown_warn"].astype(str).str.lower() == "true"]
    return hit[["date", "symbol"]].to_dict("records")
