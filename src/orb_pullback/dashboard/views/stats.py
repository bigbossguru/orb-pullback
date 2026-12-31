"""STAT: §9 metrics, R curve with drawdown, breakdowns, journal."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from orb_pullback.config import resolve_path
from orb_pullback.dashboard import presenters as pr
from orb_pullback.dashboard.charts import r_curve_chart, r_histogram
from orb_pullback.dashboard.copy import EXITS, GUIDE_STATS, HELP, SIDES
from orb_pullback.dashboard.io_helpers import load_journal, load_json
from orb_pullback.dashboard.layout import asset_class_of, empty, guide, kpis, panel, tuned_badge
from orb_pullback.dashboard.tables import trades_table
from orb_pullback.data.universe import survivor_bias_disclaimer
from orb_pullback.profiles import load_profile
from orb_pullback.report.metrics import metrics_from_cfg

BOOKS = {"bt": "Бэктест", "acct": "Симуляция счёта", "live": "Live paper"}
BOOK_HELP = (
    "Бэктест — каждый инструмент отдельно, основная статистика. "
    "Симуляция счёта — те же сигналы с общим капиталом и лимитами. "
    "Live paper — официальный журнал после пересчёта дня."
)
CLASSES = {"futures": "Фьючерсы", "equities": "Акции"}


def render(cfg: dict, ctx: dict) -> None:
    c1, c2, c3 = st.columns([1.5, 1.5, 2], vertical_alignment="bottom")
    book = c1.segmented_control("Журнал", list(BOOKS), format_func=BOOKS.get, default="bt", help=BOOK_HELP) or "bt"
    bt_path = resolve_path(cfg, "paths", "trades_journal")
    trades = load_journal(
        {
            "bt": bt_path,
            "acct": bt_path.with_name("trades_account_sim.csv"),
            "live": resolve_path(cfg, "paths", "live_trades_journal"),
        }[book]
    )
    need = int(cfg["verdict"]["min_trades_for_conclusion"])
    if trades.empty:
        _no_trades(book, need)
        guide(GUIDE_STATS)
        return

    active = str(ctx["active"]["profile_id"])
    pids = sorted(trades["profile_id"].dropna().astype(str).unique(), key=lambda p: p != active)
    pid = c2.selectbox("Профиль", pids, format_func=lambda p: f"{p[:8]} (активный)" if p == active else p[:8])
    trades = trades[trades["profile_id"].astype(str) == pid]

    kinds = trades["symbol"].map(lambda s: asset_class_of(str(s), cfg))
    present = [k for k in CLASSES if (kinds == k).any()]
    kind = c3.segmented_control("Группа", present, format_func=CLASSES.get, default=present[0]) or present[0]
    trades = trades[kinds == kind]

    m = metrics_from_cfg(trades, cfg)
    if book != "live":
        try:
            tuned_badge(load_profile(pid, cfg))
        except (FileNotFoundError, ValueError) as exc:
            st.warning(str(exc))
    _verdict(m, need)
    for hit in pr.drawdown_alerts(trades):
        st.warning(
            f"Просадка достигла {cfg['limits']['drawdown_warn_r']:g}R от пика: "
            f"{hit['symbol']}, {pd.Timestamp(hit['date']):%d.%m.%Y}. Сбор статистики продолжается."
        )
    if book == "acct":
        _sizing(load_json(bt_path.with_name("backtest_summary.json")), pid, kind)
    ci = m["expectancy_ci"]
    kpis(
        [
            ("Сделок", m["n"], HELP["n_trades"]),
            ("Независимых", m["n_independent"], HELP["independent"], None, f"порог {need}"),
            ("E[R]", pr.fmt_signed(m["expectancy_r"], 3), HELP["expectancy"], pr.tone_of(m["expectancy_r"]), "на сделку"),
            ("95% интервал E[R]", f"{pr.fmt_signed(ci[0])} … {pr.fmt_signed(ci[1])}" if ci else pr.DASH, HELP["expectancy_ci"]),
            ("Доля прибыльных", pr.fmt_pct(m["win_rate"]), HELP["win_rate"]),
            ("Profit factor", pr.fmt_num(m["profit_factor"]), HELP["profit_factor"]),
            ("Макс. просадка", pr.fmt_num(m["max_drawdown_r"], 1) + "R", HELP["max_dd"]),
            ("Серия убытков", m["max_loss_streak"], HELP["loss_streak"]),
            ("Итого, R", pr.fmt_signed(m["total_r"], 1), HELP["total_r"], pr.tone_of(m["total_r"])),
            ("Итого, $", pr.fmt_signed(m["total_pnl"], 0), HELP["total_pnl"], pr.tone_of(m["total_pnl"])),
        ]
    )

    curve = pr.r_curve(trades)
    a, b = st.columns([2, 1])
    with a:
        panel("Кривая R и просадка", "после издержек, по времени выхода")
        r_curve_chart(curve)
    with b:
        panel("Распределение результатов", "шаг 0,25R")
        r_histogram(curve)

    for col, (title, field, names) in zip(
        st.columns([1.4, 1, 1]),
        (("По инструментам", "symbol", {}), ("По направлению", "side", SIDES), ("По причине выхода", "exit_reason", EXITS)),
        strict=True,
    ):
        with col:
            panel(title)
            df = pr.breakdown(trades, field)
            df["key"] = df["key"].map(lambda k, names=names: names.get(k, k))
            st.dataframe(
                df,
                hide_index=True,
                width="stretch",
                column_config={
                    "key": "",
                    "n": "Сделок",
                    "win": st.column_config.NumberColumn("Прибыльных", format="%.0f%%"),
                    "avg": st.column_config.NumberColumn("E[R]", format="%+.2f", help=HELP["expectancy"]),
                    "total": st.column_config.NumberColumn("Итого, R", format="%+.1f"),
                },
            )
    if kind == "futures":
        st.caption("ES и MES, NQ и MNQ дают почти одинаковые сигналы: порог и интервал считаются по независимым сделкам.")

    panel("Журнал сделок", f"{len(trades)}, новые сверху")
    trades_table(trades, key=f"stat_{book}_{kind}")
    if kind == "equities":
        st.caption(survivor_bias_disclaimer())
    guide(GUIDE_STATS)


def _verdict(m: dict, need: int) -> None:
    ci = m["expectancy_ci"]
    if m["n_independent"] < need:
        st.error(f"Недостаточно данных для выводов о прибыльности: {m['n_independent']} из {need} независимых сделок.")
    elif ci and ci[0] > 0:
        st.success("95% интервал E[R] целиком выше нуля: на этой выборке преимущество есть.")
    elif ci and ci[1] < 0:
        st.error("95% интервал E[R] целиком ниже нуля: стратегия убыточна на этой выборке.")
    else:
        st.warning("95% интервал E[R] включает ноль: преимущество не доказано.")


def _sizing(summary: dict, pid: str, kind: str) -> None:
    """Share of signals the account could not afford (spec 6.2)."""
    if summary.get("profile_id") != pid:
        return
    acct = summary["account"]
    n = acct["sizing"][kind]
    total = n["placed"] + n["skipped"]
    kpis(
        [
            ("Пропущено из-за размера", pr.fmt_pct(n["skipped"] / total if total else None, 0), HELP["skipped"], None, f"{n['skipped']} из {total} сигналов"),
            ("Капитал в начале, $", pr.fmt_num(acct["start_equity"], 0), "Общий капитал фьючерсов и акций."),
            ("Капитал в конце, $", pr.fmt_num(acct["end_equity"], 0), "Общий капитал фьючерсов и акций.", pr.tone_of(acct["end_equity"] - acct["start_equity"])),
        ]
    )


def _no_trades(book: str, need: int) -> None:
    kpis(
        [
            ("Сделок", 0, HELP["n_trades"], None, f"порог {need}"),
            ("E[R]", pr.DASH, HELP["expectancy"]),
            ("95% интервал E[R]", pr.DASH, HELP["expectancy_ci"]),
            ("Доля прибыльных", pr.DASH, HELP["win_rate"]),
            ("Profit factor", pr.DASH, HELP["profit_factor"]),
            ("Макс. просадка", pr.DASH, HELP["max_dd"]),
        ]
    )
    panel(f"{BOOKS[book]}: сделок пока нет")
    if book == "live":
        empty("Журнал заполняется после закрытия сессии, в 16:20 по Нью-Йорку.")
        return
    empty("Метрики и кривая появятся после первой сделки. Причины отказов собраны на экране OVER, новый расчёт запускается на экране PARM.")
