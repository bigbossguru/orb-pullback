"""OVER: is there a result yet, what blocks trades, latest trades."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from orb_pullback.config import resolve_path
from orb_pullback.dashboard import presenters as pr
from orb_pullback.dashboard.copy import HELP, REASONS, STAGES, STRATEGY_STEPS
from orb_pullback.dashboard.io_helpers import load_journal, load_json
from orb_pullback.dashboard.layout import asset_class_of, bars, empty, kpis, kv, panel
from orb_pullback.dashboard.tables import trades_table
from orb_pullback.data.universe import survivor_bias_disclaimer


def render(cfg: dict, ctx: dict) -> None:
    bt = load_journal(resolve_path(cfg, "paths", "trades_journal"))
    live = load_journal(resolve_path(cfg, "paths", "live_trades_journal"))
    rejects = load_journal(resolve_path(cfg, "paths", "rejects_journal"))
    snap = load_json(resolve_path(cfg, "paths", "state_dir") / "live_snapshot.json")
    need = int(cfg["verdict"]["min_trades_for_conclusion"])

    # Results of different profiles are never mixed: the tiles show the active one.
    pid = str(ctx["active"]["profile_id"])
    cur = bt[bt["profile_id"].astype(str) == pid] if not bt.empty else bt
    kpis(
        [
            ("Сделок в бэктесте", len(cur), HELP["n_trades"], None, f"для выводов нужно {need}"),
            _class_tile(cfg, cur, "futures", "E[R], фьючерсы"),
            _class_tile(cfg, cur, "equities", "E[R], акции"),
            ("Сделок в live", len(live), "Официальный журнал live paper, все профили.", None, "после пересчёта дня"),
            ("Отказов", pr.fmt_num(len(rejects), 0), HELP["rejects"], None, _period(rejects)),
            ("Сканируется", len(snap.get("symbols") or {}), HELP["scan"], None, "инструментов"),
        ]
    )
    summary = load_json(resolve_path(cfg, "paths", "trades_journal").with_name("backtest_summary.json"))
    if summary and summary["profile_id"] != pid:
        st.warning("Последний бэктест считался по другому профилю. Запустите расчёт на экране PARM: отказы ниже относятся к старым правилам.")
    for title, journal in (("бэктест", cur), ("live paper", live)):
        for hit in pr.drawdown_alerts(journal):
            st.warning(
                f"Просадка {cfg['limits']['drawdown_warn_r']:g}R от пика: {title}, {hit['symbol']}, "
                f"{pd.Timestamp(hit['date']):%d.%m.%Y}."
            )

    left, right = st.columns([1.6, 1])
    with left:
        panel("Почему стратегия не входила", f"бэктест, {_period(rejects)}" if len(rejects) else "бэктест")
        if rejects.empty:
            empty("Журнал отказов пуст. Запустите бэктест на экране PARM.")
        else:
            if cur.empty:
                st.markdown("Сделок нет: ни одна заявка не исполнилась. Ниже видно, что останавливало стратегию.")
            _reasons(rejects)
    with right:
        panel("Как работает стратегия")
        st.html(
            '<ol class="t-steps">'
            + "".join(f"<li><b>{t}.</b> <span>{d}</span></li>" for t, d in STRATEGY_STEPS)
            + "</ol>"
        )

    if summary:
        _coverage(summary)

    a, b = st.columns(2)
    with a:
        panel("Последние сделки: бэктест")
        if cur.empty:
            empty("Для активного профиля сделок нет.")
        else:
            trades_table(cur, key="over_bt", limit=10, compact=True)
    with b:
        panel("Последние сделки: live paper")
        if live.empty:
            empty("Журнал пуст. Он заполняется после закрытия сессии, в 16:20 по Нью-Йорку.")
        else:
            trades_table(live, key="over_live", limit=10, compact=True)
    st.caption(survivor_bias_disclaimer())


def _coverage(summary: dict) -> None:
    """What the backtest actually covers: data gaps are part of the result."""
    a, b = st.columns([1, 1.6])
    with a:
        panel("Охват бэктеста")
        kv(
            [
                ("Период", f"{_day(summary['first_day'])}–{_day(summary['last_day'])}"),
                ("Фьючерсы", ", ".join(summary["futures"]) or "нет"),
                ("Акций участвовало", summary["equities_traded"], f"Каждую неделю берутся {summary['equities_top_n']} самых ликвидных по прошлым данным."),
                ("Нет свечей", len(summary["equities_missing_candles"]), "Акции из недельных списков, для которых нет локальной 5-минутной истории."),
                ("Нет дат отчётности", len(summary["earnings_unknown"]), "Эти акции не торгуются: день отчёта неизвестен."),
            ]
        )
    with b:
        days = summary["excluded_days"]
        panel("Исключённые дни", f"{len(days)}, не торгуются и не входят в средние")
        st.dataframe(
            [
                {"day": _day(d), "why": REASONS.get(x["reason"], (x["reason"], ""))[0], "n": len(x["symbols"]), "who": ", ".join(x["symbols"][:12]) + (" …" if len(x["symbols"]) > 12 else "")}
                for d, x in reversed(days.items())
            ],
            hide_index=True,
            width="stretch",
            height=215,
            column_config={"day": "Дата", "why": "Причина", "n": "Инструментов", "who": "Какие"},
        )


def _day(iso: str | None) -> str:
    return pd.Timestamp(iso).strftime("%d.%m.%Y") if iso else pr.DASH


def _class_tile(cfg: dict, trades, kind: str, label: str) -> tuple:
    if trades.empty:
        return label, pr.DASH, HELP["expectancy"], None, "сделок нет"
    r = trades.loc[trades["symbol"].map(lambda s: asset_class_of(str(s), cfg) == kind), "r_multiple"].astype(float)
    if r.empty:
        return label, pr.DASH, HELP["expectancy"], None, "сделок нет"
    return label, pr.fmt_signed(r.mean(), 2, "R"), HELP["expectancy"], pr.tone_of(r.mean()), f"сделок {len(r)}, итого {pr.fmt_signed(r.sum(), 1, 'R')}"


def _period(rejects) -> str:
    if rejects.empty:
        return ""
    d = sorted(rejects["date"].astype(str))
    return f"{d[0][8:10]}.{d[0][5:7]}–{d[-1][8:10]}.{d[-1][5:7]}.{d[-1][:4]}"


def _reasons(rejects) -> None:
    counts = rejects.groupby(["stage", "reason"]).size().sort_values(ascending=False)
    rows = []
    for (stage, reason), n in counts.items():
        label, why = REASONS.get(reason, (reason, ""))
        rows.append((label, int(n), f"{STAGES.get(stage, stage)}. {why}"))
    bars(rows)
    st.caption(
        "Одна запись — один день по одному инструменту или один отклонённый сигнал. "
        "Фильтры проверяются по очереди, в журнал попадает первый сработавший. "
        "Дни, прошедшие фильтры, но без импульса, в журнал не пишутся."
    )
