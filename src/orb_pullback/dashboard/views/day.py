"""DAY: one session of the backtest — chart, verdict for the symbol, all decisions."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from orb_pullback.config import resolve_path
from orb_pullback.dashboard import presenters as pr
from orb_pullback.dashboard.charts import levels_panel, session_chart, session_levels, trade_marks
from orb_pullback.dashboard.copy import EXITS, GUIDE_DAY, REASONS, STAGES, reason_label, side_label
from orb_pullback.dashboard.io_helpers import bars, day_slice, load_journal, symbols_with_bars
from orb_pullback.dashboard.layout import empty, guide, kv, panel, state
from orb_pullback.dashboard.tables import pick_row
from orb_pullback.profiles import effective_config, load_profile


def render(cfg: dict, ctx: dict) -> None:
    ecfg = effective_config(ctx["active"], cfg)
    bt = load_journal(resolve_path(cfg, "paths", "trades_journal"))
    live = load_journal(resolve_path(cfg, "paths", "live_trades_journal"))
    rejects = load_journal(resolve_path(cfg, "paths", "rejects_journal"))

    fut = list(ecfg["futures_priority"])
    have = symbols_with_bars(str(resolve_path(ecfg, "data", "candles_dir")))
    symbols = [s for s in fut + sorted(set(ecfg["instruments"]) - set(fut)) if s in have]
    if not symbols:
        empty("Нет локальных свечей. Загрузите историю: python scripts/accumulate_data.py")
        return

    # Widget state is dropped when another screen is shown, so remember the last view.
    mem = st.session_state.pop("day_target", None) or st.session_state.get("day_mem") or {}
    if mem and "day_symbol" not in st.session_state or mem is not st.session_state.get("day_mem"):
        if mem.get("symbol") in symbols:
            st.session_state["day_symbol"] = mem["symbol"]
        if mem.get("date"):
            st.session_state["day_date"] = date.fromisoformat(mem["date"])
        if mem.get("book"):
            st.session_state["day_book"] = mem["book"]
    st.session_state.setdefault("day_date", _latest(bt, rejects) or ctx["now"].date())

    c1, c2, c3, _ = st.columns([1, 1, 1.4, 2.6], vertical_alignment="bottom")
    day = c1.date_input("Дата сессии", key="day_date", format="DD.MM.YYYY")
    symbol = c2.selectbox("Инструмент", symbols, key="day_symbol")
    book = c3.segmented_control(
        "Журнал", ["bt", "live"], format_func={"bt": "Бэктест", "live": "Live paper"}.get, key="day_book", default="bt"
    ) or "bt"
    st.session_state["day_mem"] = {"symbol": symbol, "date": str(day), "book": book}

    day_tr = _on_day(bt if book == "bt" else live, day)
    day_rej = _on_day(rejects, day) if book == "bt" else pd.DataFrame()
    own_tr = day_tr[day_tr["symbol"] == symbol] if not day_tr.empty else day_tr
    own_rej = day_rej[day_rej["symbol"] == symbol] if not day_rej.empty else day_rej

    # Lines must match the rules the shown decision was made with, not today's selection.
    pids = [str(p) for df in (own_tr, own_rej) if not df.empty for p in df["profile_id"]]
    if pids and pids[0] != ctx["active"]["profile_id"]:
        try:
            old = load_profile(pids[0], cfg)
            ecfg = effective_config(old, cfg)
            st.caption(f"Этот день рассчитан по профилю {old['name']} · {pids[0][:8]}, линии построены по нему.")
        except (FileNotFoundError, ValueError) as exc:
            st.warning(f"{exc}. Линии построены по текущему профилю.")

    day_bars = day_slice(bars(ecfg, symbol), day)
    levels = session_levels(ecfg, symbol, day, day_bars)

    left, right = st.columns([4.2, 1.35])
    with left:
        panel(f"{symbol}, {day:%d.%m.%Y}", "5 минут, основная сессия")
        if day_bars.empty:
            empty(f"Нет свечей {symbol} за {day:%d.%m.%Y}: выходной, праздник или день вне загруженной истории.")
        else:
            marks, segments = trade_marks(own_tr)
            session_chart(
                ecfg, symbol, day_bars, levels,
                key=f"day_chart_{symbol}_{day}_{book}", marks=marks, segments=segments, height=560,
            )
    with right:
        panel("Решение стратегии", symbol)
        _verdict(own_tr, own_rej, day_bars, book)
        panel("Уровни дня")
        levels_panel(ecfg, levels)

    rows = _decisions(day_tr, day_rej)
    panel("Все решения за день", f"{len(rows)}, клик по строке открывает график" if rows else "")
    if rows:

        def on_pick(i: int) -> None:
            if rows[i]["symbol"] in symbols:
                st.session_state["day_symbol"] = rows[i]["symbol"]

        pick_row(
            pd.DataFrame(rows),
            key=f"day_rows_{day}_{book}",
            on_pick=on_pick,
            column_config={
                "symbol": st.column_config.TextColumn("Тикер", width="small"),
                "what": st.column_config.TextColumn("Решение", width="small"),
                "side": st.column_config.TextColumn("Сторона", width="small"),
                "stage": st.column_config.TextColumn("Этап", width="small"),
                "why": st.column_config.TextColumn("Причина", width="medium"),
                "r": st.column_config.TextColumn("R", width="small"),
            },
        )
    else:
        empty("В журнале нет сделок и отказов за эту дату.")
    guide(GUIDE_DAY)


def _on_day(df: pd.DataFrame, day: date) -> pd.DataFrame:
    return df[df["date"].astype(str) == str(day)] if not df.empty else df


def _latest(*frames: pd.DataFrame) -> date | None:
    days = [str(f["date"].astype(str).max()) for f in frames if not f.empty]
    return date.fromisoformat(max(days)[:10]) if days else None


def _verdict(trades: pd.DataFrame, rejects: pd.DataFrame, day_bars: pd.DataFrame, book: str) -> None:
    for t in trades.to_dict("records"):
        r = t.get("r_multiple")
        state(f"{side_label(t.get('side'))}: {pr.fmt_signed(r, 2, 'R')}", f"Выход: {EXITS.get(t.get('exit_reason'), t.get('exit_reason'))}", pr.tone_of(r))
        kv(
            [
                ("Вход", f"{pr.fmt_num(t.get('entry_price'))}, {pr.fmt_time(t.get('entry_ts'))}"),
                ("Выход", f"{pr.fmt_num(t.get('exit_price'))}, {pr.fmt_time(t.get('exit_ts'))}"),
                ("Стоп", pr.fmt_num(t.get("stop_price"))),
                ("Тейк", pr.fmt_num(t.get("take_price"))),
                ("Количество", pr.fmt_num(t.get("contracts"), 0)),
                ("P&L, $", pr.fmt_signed(t.get("pnl_dollars")), "После комиссий и проскальзывания.", pr.tone_of(t.get("pnl_dollars"))),
            ]
        )
    groups = rejects.fillna("").groupby(["stage", "reason", "side"], sort=False) if not rejects.empty else ()
    for (stage, reason, side), g in groups:
        label, why = REASONS.get(reason, (reason, ""))
        where = STAGES.get(stage, stage) + (f", {side_label(side).lower()}" if side else "")
        state(label, f"{where}. {why}" + (f" Повторов: {len(g)}." if len(g) > 1 else ""), "warn")
    if trades.empty and rejects.empty:
        if day_bars.empty:
            empty("Нет данных за этот день.")
        elif book == "live":
            empty("В live-журнале нет сделок за этот день.")
        else:
            state("Нет записи в журнале", "День в прогреве, ещё не вошёл в бэктест или прошёл фильтры, но импульса не было.")


def _decisions(trades: pd.DataFrame, rejects: pd.DataFrame) -> list[dict]:
    rows = [
        {
            "symbol": t["symbol"],
            "what": "Сделка",
            "side": side_label(t.get("side")),
            "stage": "Выход",
            "why": EXITS.get(t.get("exit_reason"), t.get("exit_reason")),
            "r": pr.fmt_signed(t["r_multiple"]),
        }
        for t in trades.to_dict("records")
    ]
    rows += [
        {
            "symbol": r["symbol"],
            "what": "Отказ",
            "side": side_label(r.get("side")),
            "stage": STAGES.get(r["stage"], r["stage"]),
            "why": reason_label(r["reason"]),
            "r": "",
        }
        for r in rejects.to_dict("records")
    ]
    return rows
