"""Terminal chrome: header, status strip, panels, KPI tiles, hints."""

from __future__ import annotations

from datetime import date, datetime
from html import escape
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import streamlit as st

from orb_pullback.config import resolve_path
from orb_pullback.dashboard import presenters as pr
from orb_pullback.dashboard.copy import HELP
from orb_pullback.dashboard.io_helpers import load_json
from orb_pullback.profiles import ensure_default_profile, live_profile, read_pending
from orb_pullback.report.badges import tuned_on_history_badge

NAV = {
    "live": "LIVE Монитор",
    "over": "OVER Обзор",
    "day": "DAY Разбор дня",
    "stat": "STAT Статистика",
    "parm": "PARM Параметры",
}
_CSS = Path(__file__).with_name("terminal.css")


def inject_styles() -> None:
    st.html(f"<style>{_CSS.read_text(encoding='utf-8')}</style>")


def ny_now(cfg: dict) -> datetime:
    return datetime.now(ZoneInfo(cfg["session"]["timezone"]))


# --- navigation -------------------------------------------------------------


def goto_day(symbol: str, day: str | date) -> None:
    """Open the day screen; applied before widgets exist on the next run."""
    st.session_state["nav_jump"] = {"symbol": str(symbol), "date": str(day)[:10]}
    st.rerun()


def _keep_page() -> None:
    # A second click on the active tab deselects it; stay on the page instead.
    if st.session_state["nav_page"] is None:
        st.session_state["nav_page"] = st.session_state["nav_last"]


def render_header(cfg: dict) -> str:
    jump = st.session_state.pop("nav_jump", None)
    if jump:
        st.session_state["nav_page"] = "day"
        st.session_state["day_target"] = jump
    st.session_state.setdefault("nav_page", "live")

    left, mid, right = st.columns([1.5, 5, 1.5], vertical_alignment="center")
    left.html('<div class="t-brand"><b>ORB-PB</b><span>бумажная торговля</span></div>')
    page = mid.segmented_control(
        "Экран",
        options=list(NAV),
        format_func=NAV.get,
        key="nav_page",
        on_change=_keep_page,
        label_visibility="collapsed",
        width="stretch",
    )
    now = ny_now(cfg)
    right.html(f'<div class="t-clock">Нью-Йорк<b>{now:%H:%M}</b></div>')
    page = page or "live"
    st.session_state["nav_last"] = page
    return page


def render_status(cfg: dict) -> dict:
    """Same strip on every screen: phase, service health, feed, profile."""
    now = ny_now(cfg)
    active, live, pending = ensure_default_profile(cfg), live_profile(cfg), read_pending(cfg)
    hb = load_json(resolve_path(cfg, "paths", "state_dir") / "live_heartbeat.json") or {}
    phase = pr.market_phase(now, cfg)
    age, age_tone = pr.heartbeat_age(hb.get("ts_utc"), now)
    cells = [
        ("Сессия", phase.label, phase.tone, HELP["phase"]),
        ("Live-сервис", f"{age} назад" if age != pr.DASH else "нет сигнала", age_tone, HELP["heartbeat"]),
        ("Данные", f"Yahoo, {cfg['live']['yahoo_delay_note'].lower()}", "warn", HELP["feed"]),
        ("Профиль live", f"{live['name']} · {live['profile_id'][:8]}", None, HELP["profile"]),
        ("Следующий профиль live", pending["name"] if pending else "без изменений", "warn" if pending else None, HELP["pending"]),
        ("Профиль бэктеста", f"{active['name']} · {active['profile_id'][:8]}", None, HELP["bt_profile"]),
    ]
    st.html(
        '<div class="t-strip">'
        + "".join(
            f'<div>{_label(k, tip)}<span class="v {tone or ""}">{escape(str(v))}</span></div>'
            for k, v, tone, tip in cells
        )
        + "</div>"
    )
    return {"active": active, "live": live, "pending": pending, "now": now, "phase": phase}


def tuned_badge(profile: dict) -> None:
    badge = tuned_on_history_badge(profile)
    if badge:
        st.warning(f"{badge}. Результаты на ней нельзя считать независимой проверкой.")


# --- building blocks --------------------------------------------------------


def _label(text: str, tip: str | None, *, right: bool = False) -> str:
    if not tip:
        return f'<span class="k">{escape(text)}</span>'
    return (
        f'<span class="k"><span class="tip{" r" if right else ""}" tabindex="0" '
        f'data-tip="{escape(tip, quote=True)}">{escape(text)}</span></span>'
    )


def panel(title: str, note: str = "") -> None:
    st.html(f'<div class="t-panel"><b>{escape(title)}</b><span class="note">{escape(note)}</span></div>')


def kpis(items: list[tuple]) -> None:
    """(label, value, hint[, tone[, sub]])"""
    out = []
    for i, item in enumerate(items):
        label, value, tip, tone, sub = (*item, None, None)[:5]
        out.append(
            f"<div>{_label(label, tip, right=i == len(items) - 1)}"
            f'<span class="v {tone or ""}">{escape(str(value))}</span>'
            + (f'<span class="s">{escape(sub)}</span>' if sub else "")
            + "</div>"
        )
    st.html(f'<div class="t-kpis">{"".join(out)}</div>')


def kv(rows: list[tuple]) -> None:
    """(label, value[, hint[, tone]])"""
    out = []
    for row in rows:
        label, value, tip, tone = (*row, None, None)[:4]
        out.append(f'{_label(label, tip)}<span class="v {tone or ""}">{escape(str(value))}</span>')
    st.html(f'<div class="t-kv">{"".join(out)}</div>')


def state(title: str, text: str, tone: str | None = None) -> None:
    st.html(f'<div class="t-state"><b class="{tone or ""}">{escape(title)}</b><span>{escape(text)}</span></div>')


def empty(text: str) -> None:
    st.html(f'<div class="t-empty">{escape(text)}</div>')


def bars(rows: list[tuple[str, int, str]]) -> None:
    """(label, count, hint)"""
    top = max((n for _, n, _ in rows), default=1)
    st.html(
        '<div class="t-bars">'
        + "".join(
            f'{_label(label, tip)}<div class="bar"><i style="width:{100 * n / top:.1f}%"></i></div>'
            f'<span class="n">{n}</span>'
            for label, n, tip in rows
        )
        + "</div>"
    )


def guide(body_md: str) -> None:
    with st.expander("Как читать этот экран"):
        st.markdown(body_md)


def asset_class_of(symbol: str, cfg: dict[str, Any]) -> str:
    return str(cfg.get("instruments", {}).get(symbol, {}).get("asset_class") or "equities")
