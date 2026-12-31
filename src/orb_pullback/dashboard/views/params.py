"""PARM: §8.4 editable parameters, profile versions, backtest launch."""

from __future__ import annotations

import copy

import pandas as pd
import streamlit as st

from orb_pullback.config import deep_merge
from orb_pullback.dashboard.copy import GUIDE_PARAMS
from orb_pullback.dashboard.layout import empty, guide, kv, panel
from orb_pullback.profiles import (
    clear_pending,
    factory_overrides,
    list_profiles,
    reset_to_factory,
    save_profile,
    set_active,
    set_pending,
    validate_profile_overrides,
)

# (path, label, kind, options, hint). Kinds: time, int, float, bool.
Field = tuple[str, str, str, dict, str]
GROUPS: list[tuple[str, str, list[Field]]] = [
    (
        "Время сессии",
        "часы Нью-Йорка, ЧЧ:ММ",
        [
            ("session.or_start", "Начало OR", "time", {}, "Первая свеча диапазона открытия."),
            ("session.or_end", "Конец OR", "time", {}, "С этого времени ищется импульс."),
            ("session.order_cancel_time", "Отмена заявок", "time", {}, "После этого времени новых входов нет."),
            ("session.flatten_bar_open", "Закрытие позиций", "time", {}, "На открытии этой свечи позиции закрываются по времени."),
        ],
    ),
    (
        "Фильтр дня",
        "какие дни торгуем",
        [
            ("or_filter.w_atr_min", "W / ATR, минимум", "float", {"step": 0.01, "min_value": 0.0}, "Более узкий OR пропускается."),
            ("or_filter.w_atr_max", "W / ATR, максимум", "float", {"step": 0.01, "min_value": 0.0}, "Более широкий OR пропускается."),
            ("atr.period", "Период ATR, дней", "int", {"min_value": 2}, "Сколько прошлых дней входит в средний диапазон. Нужна история на день длиннее."),
            ("avg_volume.lookback_sessions", "Средний объём, сессий", "int", {"min_value": 1}, "За сколько пригодных сессий считается средний объём."),
            ("or_filter.news_filter_enabled", "Пропускать дни новостей", "bool", {}, "FOMC, CPI, NFP и другие события из календаря."),
        ],
    ),
    (
        "Импульс",
        "свеча пробоя",
        [
            ("impulse.body_to_range_min", "Тело / диапазон, минимум", "float", {"step": 0.05, "min_value": 0.0, "max_value": 1.0}, "Доля тела в свече. Отсекает свечи с длинными тенями."),
            ("impulse.close_location_min", "Положение закрытия, минимум", "float", {"step": 0.05, "min_value": 0.0, "max_value": 1.0}, "1 — закрытие на самом экстремуме в сторону пробоя."),
            ("impulse.volume_vs_avg_min", "Объём к среднему, минимум", "float", {"step": 0.1, "min_value": 0.0}, "Сравнение со средним объёмом того же времени дня."),
            ("impulse.vwap_lookback_bars", "Наклон VWAP, свечей", "int", {"min_value": 1}, "VWAP должен двигаться в сторону пробоя за это число свечей."),
        ],
    ),
    (
        "Откат и вход",
        "после импульса",
        [
            ("pullback.window_bars", "Окно отката, свечей", "int", {"min_value": 1}, "За сколько свечей должен появиться сигнал."),
            ("pullback.touch_offset_w", "Зона касания, W", "float", {"step": 0.05, "min_value": 0.0}, "Насколько близко к границе OR должен подойти откат."),
            ("pullback.max_stop_distance_w", "Стоп не дальше, W", "float", {"step": 0.05, "min_value": 0.0}, "Сигналы с более далёким стопом отбрасываются."),
            ("pullback.order_active_bars", "Жизнь заявки, свечей", "int", {"min_value": 1}, "Неисполненная заявка отменяется через это число свечей."),
        ],
    ),
    (
        "Тренд и цель",
        "",
        [
            ("ema_filter.fast", "EMA быстрая", "int", {"min_value": 1}, "Считается по 5-минутным свечам с ночной сессией."),
            ("ema_filter.slow", "EMA медленная", "int", {"min_value": 1}, "Лонг — только если быстрая выше медленной, шорт — наоборот."),
            ("targets.reward_risk", "Тейк, R", "float", {"step": 0.25, "min_value": 0.0}, "Цель в единицах риска: 2 значит вдвое дальше стопа."),
            ("ema_filter.enabled", "Фильтр EMA", "bool", {}, "Выключите, чтобы входить независимо от тренда EMA."),
        ],
    ),
    (
        "Риск",
        "",
        [
            ("account_sim.starting_equity", "Начальный капитал, $", "float", {"step": 1000.0, "min_value": 0.0}, "Для симуляции счёта и размера акций. Капитал live задаётся один раз при первом запуске."),
            ("account_sim.risk_fraction", "Риск на сделку, доля", "float", {"step": 0.001, "min_value": 0.0, "max_value": 1.0, "format": "%.4f"}, "0,005 — это 0,5% капитала."),
            ("limits.max_trades_per_day", "Сделок в день, максимум", "int", {"min_value": 1}, "Отдельно для фьючерсов и акций в симуляции счёта."),
            ("limits.drawdown_warn_r", "Предупреждать о просадке, R", "float", {"step": 1.0, "min_value": 0.0}, "Только предупреждение, сбор статистики не останавливается."),
            ("limits.stop_after_winning_trade", "Остановка после прибыльной", "bool", {}, "После прибыльной сделки в этот день больше не входить."),
        ],
    ),
    (
        "Издержки",
        "за одну сторону сделки",
        [
            ("costs.futures.commission_per_contract_per_side", "Фьючерсы: комиссия, $", "float", {"step": 0.1, "min_value": 0.0}, "За контракт."),
            ("costs.futures.slippage_ticks", "Фьючерсы: проскальзывание, тиков", "int", {"min_value": 0}, "Добавляется к цене входа и выхода по стопу."),
            ("costs.equities.commission_per_share_per_side", "Акции: комиссия, $", "float", {"step": 0.001, "min_value": 0.0, "format": "%.4f"}, "За акцию."),
            ("costs.equities.commission_min_per_side", "Акции: минимум комиссии, $", "float", {"step": 0.1, "min_value": 0.0}, "Минимальная комиссия за сторону."),
            ("costs.equities.slippage", "Акции: проскальзывание, $", "float", {"step": 0.01, "min_value": 0.0}, "На акцию."),
        ],
    ),
]
LABELS = {f[0]: f"{title}: {f[1]}" for title, _, fields in GROUPS for f in fields}


def _get(d: dict, path: str):
    for k in path.split("."):
        d = d[k]
    return d


def _set(d: dict, path: str, value) -> None:
    *head, last = path.split(".")
    for k in head:
        d = d[k]
    d[last] = value


def render(cfg: dict, ctx: dict) -> None:
    active = ctx["active"]
    pid = str(active["profile_id"])
    factory = factory_overrides()
    current = deep_merge(factory, active.get("overrides") or {})
    edited = copy.deepcopy(current)

    flash = st.session_state.pop("parm_flash", None)
    if flash:
        st.success(flash)

    form, side = st.columns([3.2, 1.2])
    with form:
        cols = st.columns(2)
        for i, (title, note, fields) in enumerate(GROUPS):
            with cols[i % 2].container(border=True):
                panel(title, note)
                _fields(fields, current, edited, pid)

    changed = [p for p in LABELS if _get(edited, p) != _get(current, p)]
    errors = validate_profile_overrides(edited, cfg)
    with side:
        panel("Профиль в форме", "выбран для бэктеста")
        custom = [p for p in LABELS if _get(current, p) != _get(factory, p)]
        kv(
            [
                ("Имя", active.get("name")),
                ("ID", pid[:12]),
                ("Отличий от заводских", len(custom)),
            ]
        )
        panel("Изменения", str(len(changed)) if changed else "")
        if changed:
            st.dataframe(
                pd.DataFrame(
                    [{"p": LABELS[p], "a": str(_get(current, p)), "b": str(_get(edited, p))} for p in changed]
                ),
                hide_index=True,
                width="stretch",
                column_config={"p": "Параметр", "a": "Было", "b": "Стало"},
            )
        else:
            empty("Форма совпадает с выбранным профилем.")
        for e in errors:
            st.error(e)
        _actions(cfg, ctx, edited, bool(changed), bool(errors))

    panel("Сохранённые профили")
    _profiles(cfg, ctx)
    guide(GUIDE_PARAMS)


def _fields(fields: list[Field], current: dict, edited: dict, pid: str) -> None:
    cols = st.columns(2)
    for i, (path, label, kind, opts, tip) in enumerate(fields):
        value, key = _get(current, path), f"parm_{pid}_{path}"
        col = cols[i % 2]
        if kind == "time":
            new = col.text_input(label, value=str(value), help=tip, key=key, max_chars=5)
        elif kind == "bool":
            new = st.toggle(label, value=bool(value), help=tip, key=key)
        elif kind == "int":
            new = int(col.number_input(label, value=int(value), step=1, help=tip, key=key, **opts))
        else:
            new = col.number_input(label, value=float(value), help=tip, key=key, **opts)
        _set(edited, path, new)


def _done(text: str) -> None:
    st.session_state["parm_flash"] = text
    st.rerun()


def _actions(cfg: dict, ctx: dict, edited: dict, changed: bool, invalid: bool) -> None:
    panel("Сохранить как новый профиль")
    name = st.text_input("Имя профиля", placeholder="например, wider-or")
    off = invalid or not changed or not name.strip()
    if st.button("Сохранить для бэктеста", type="primary", disabled=off, width="stretch", help="Сохранить и выбрать для бэктеста. На live не влияет."):
        rec = save_profile(name, edited, cfg)
        set_active(rec["profile_id"], cfg)
        _done(f"Профиль {rec['name']} выбран. Запустите бэктест, чтобы обновить статистику.")
    if st.button("Сохранить и в live со следующего дня", disabled=off, width="stretch", help="Включится с открытием следующей сессии."):
        rec = save_profile(name, edited, cfg)
        set_pending(rec["profile_id"], cfg, ctx["now"].date())
        _done(f"Профиль {rec['name']} включится в live на следующей сессии.")
    if st.button("Только сохранить", disabled=off, width="stretch"):
        rec = save_profile(name, edited, cfg)
        _done(f"Профиль {rec['name']} сохранён.")

    panel("Бэктест")
    st.caption("Считается по выбранному профилю и заменяет прошлый журнал бэктеста.")
    if st.button("Запустить бэктест", width="stretch"):
        from orb_pullback.backtest import run_backtest

        try:
            with st.spinner("Считаем историю по всем инструментам"):
                n = len(run_backtest(cfg))
        except Exception as exc:
            st.error(f"Бэктест не выполнен: {exc}")
        else:
            _done(f"Бэктест готов, сделок: {n}.")
    if st.button("Заводские настройки для бэктеста", width="stretch", help="Live и ожидающий профиль не меняются."):
        reset_to_factory(cfg)
        _done("Для бэктеста выбран заводской профиль.")


def _profiles(cfg: dict, ctx: dict) -> None:
    rows = sorted(list_profiles(cfg), key=lambda p: str(p.get("created_at_utc")), reverse=True)
    pending = ctx["pending"]
    roles = {
        "бэктест": ctx["active"]["profile_id"],
        "live": ctx["live"]["profile_id"],
        "ожидает в live": pending["profile_id"] if pending else None,
    }
    st.dataframe(
        [
            {
                "name": p["name"],
                "id": p["profile_id"],
                "created": pd.Timestamp(p["created_at_utc"]).strftime("%d.%m.%Y %H:%M"),
                "status": ", ".join(r for r, pid in roles.items() if pid == p["profile_id"]),
            }
            for p in rows
        ],
        hide_index=True,
        width="stretch",
        column_config={"name": "Имя", "id": "ID", "created": "Создан, UTC", "status": "Где используется"},
    )
    names = {p["profile_id"]: f"{p['name']} · {p['profile_id'][:8]}" for p in rows}
    c1, c2, c3, c4 = st.columns([2, 1, 1.3, 1.3], vertical_alignment="bottom")
    pick = c1.selectbox("Выбрать сохранённый профиль", list(names), format_func=names.get)
    if c2.button("Для бэктеста", width="stretch", disabled=pick == roles["бэктест"]):
        set_active(pick, cfg)
        _done(f"Для бэктеста выбран {names[pick]}. Запустите расчёт, чтобы обновить статистику.")
    if c3.button("В live со следующего дня", width="stretch", disabled=pick in (roles["live"], roles["ожидает в live"])):
        set_pending(pick, cfg, ctx["now"].date())
        _done(f"{names[pick]} включится в live на следующей сессии.")
    if c4.button("Отменить ожидающий", width="stretch", disabled=pending is None):
        clear_pending(cfg)
        _done("Ожидающий профиль снят, live продолжит на текущем.")
