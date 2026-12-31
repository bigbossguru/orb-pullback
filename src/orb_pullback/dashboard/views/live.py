"""LIVE: watchlist, session chart, entry state, position and trades of the day."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh

from orb_pullback.config import resolve_path
from orb_pullback.dashboard import presenters as pr
from orb_pullback.dashboard.charts import levels_panel, session_chart, session_levels, trade_marks
from orb_pullback.dashboard.copy import DIVERGENCE, GUIDE_LIVE, HELP, ORDER_STATUS, reason_text, side_label
from orb_pullback.dashboard.io_helpers import bars, day_slice, load_journal, load_json, quote
from orb_pullback.dashboard.layout import empty, guide, kv, panel, state
from orb_pullback.dashboard.tables import pick_row, trades_table
from orb_pullback.profiles import effective_config

HEIGHT = 600


def render(cfg: dict, ctx: dict) -> None:
    with st.container(key="autorefresh"):
        st_autorefresh(interval=60_000, key="live_refresh")

    ecfg = effective_config(ctx["live"], cfg)
    state_dir = resolve_path(cfg, "paths", "state_dir")
    snap = load_json(state_dir / "live_snapshot.json")

    if snap.get("blocked"):
        st.error(f"Новых входов нет. {snap['blocked']}. Обновите config/calendar_events.csv.")
    if snap.get("backoff_until"):
        st.warning(f"Yahoo ограничил запросы, следующая попытка в {pr.fmt_time(snap['backoff_until'])} NY.")
    metas = snap.get("symbols") or {}
    if not metas:
        empty("Нет данных live-сервиса. Запустите его командой: docker compose up -d live")
        return

    fut = [s for s in ecfg["futures_priority"] if s in metas]
    symbols = fut + [s for s in metas if s not in fut]
    if st.session_state.get("live_symbol") not in symbols:
        st.session_state["live_symbol"] = st.session_state.get("live_last", symbols[0])
        if st.session_state["live_symbol"] not in symbols:
            st.session_state["live_symbol"] = symbols[0]

    left, mid, right = st.columns([1.35, 4, 1.35])
    with left:
        _watchlist(ecfg, symbols, metas)
    symbol = st.session_state["live_last"] = st.session_state["live_symbol"]

    all_bars = bars(ecfg, symbol)
    last_bar = (metas.get(symbol) or {}).get("last_bar")
    day = pd.Timestamp(last_bar).date() if last_bar else ctx["now"].date()
    day_bars = day_slice(all_bars, day)
    levels = session_levels(ecfg, symbol, day, day_bars)
    order = pr.order_levels(snap, symbol, ecfg)
    journal = load_journal(resolve_path(cfg, "paths", "live_trades_journal"))
    trades, preliminary = pr.live_day_trades(journal, snap, str(day))

    with mid:
        _quote_line(symbol, quote(all_bars, day), day)
        lag = pr.bar_lag_minutes(last_bar, ctx["now"], ecfg)
        if lag is not None and lag > float(ecfg["live"]["stale_data_warn_minutes"]):
            st.warning(f"Последняя свеча {symbol} отстаёт от времени сессии на {lag} мин. График неполный.")
        if day_bars.empty:
            empty(f"Нет 5-минутных свечей {symbol} за {day:%d.%m.%Y}.")
        else:
            own = trades[trades["symbol"] == symbol] if not trades.empty else trades
            marks, segments = trade_marks(own)
            if order:
                marks += trade_marks(pd.DataFrame([{k: order[k] for k in ("side", "impulse_ts", "signal_ts", "entry_ts")}]))[0]
                segments += [
                    {"from": order["entry_ts"] or order["signal_ts"], "to": day_bars.index[-1], "price": order[k], "kind": k}
                    for k in ("stop", "take")
                ]
            session_chart(
                ecfg, symbol, day_bars, levels,
                key=f"live_chart_{symbol}", marks=marks, segments=segments, height=HEIGHT,
            )

    with right:
        panel("Состояние входов")
        es = pr.entry_status(metas.get(symbol) or {}, ctx["now"], ecfg)
        state(es.label, es.reason, es.tone)
        panel("Уровни дня")
        levels_panel(ecfg, levels)
        panel("Позиция и заявка")
        if order:
            kv(
                [
                    ("Статус", ORDER_STATUS.get(str(order["status"]), str(order["status"]))),
                    ("Сторона", f"{side_label(order['side'])} × {order['units']}"),
                    ("Вход", pr.fmt_num(order["entry"])),
                    ("Стоп", pr.fmt_num(order["stop"])),
                    ("Тейк", pr.fmt_num(order["take"])) if order["filled"] else ("Тейк, план", pr.fmt_num(order["take"]), HELP["take_plan"]),
                ]
            )
            if order["note"]:
                st.warning(f"Позиция {order['note']}.")
        else:
            empty("Нет позиции и активных заявок.")
        panel("Счёт и лимиты", "live paper")
        rows = [("Капитал, $", pr.fmt_num(snap.get("equity")), "Бумажный счёт с учётом закрытых сделок.")]
        for group, name in (("futures", "фьючерсы"), ("equities", "акции")):
            lim = (snap.get("limits") or {}).get(group)
            if lim:
                rows += [
                    (f"Сделок, {name}", f"{lim['trades']} из {lim['max_trades']}", "Закрытые сделки дня и дневной лимит группы."),
                    (f"Открыто, {name}", f"{lim['open']} из {lim['max_open']}", "Позиции и активные заявки."),
                ]
        kv(rows)

    total = pr.fmt_signed(trades["r_multiple"].astype(float).sum(), 2, "R") if not trades.empty else ""
    note = f"{day:%d.%m.%Y}, все инструменты" + (f", итог {total}" if total else "")
    panel("Сделки дня", note + (", предварительно до пересчёта" if preliminary else ""))
    if trades.empty:
        empty("Сделок за этот день нет.")
    else:
        trades_table(trades, key="live_trades")
    _divergences(state_dir)
    guide(GUIDE_LIVE)


def _divergences(state_dir) -> None:
    """Latest official recalculation against what live showed that day."""
    files = sorted(state_dir.glob("live_divergence_*.json"))
    if not files:
        return
    d = load_json(files[-1])
    notes = [n for n in d.get("notes", []) if n.get("symbol")]
    day = pd.Timestamp(d["date"]).strftime("%d.%m.%Y")
    panel("Сверка с официальным журналом", f"{day}: в live {d['live_count']}, в журнале {d['official_count']}")
    if not notes:
        empty("Расхождений нет.")
        return
    st.dataframe(
        [
            {
                "symbol": n["symbol"],
                "side": side_label(n["side"]),
                "what": DIVERGENCE.get(n["type"], n["type"]),
                "live": pr.fmt_signed(n["live_r"]),
                "official": pr.fmt_signed(n["official_r"]),
                "why": reason_text(n["explain"]),
            }
            for n in notes
        ],
        hide_index=True,
        width="stretch",
        column_config={"symbol": "Тикер", "side": "Сторона", "what": "Сделка", "live": "R в live", "official": "R в журнале", "why": "Почему"},
    )


def _watchlist(cfg: dict, symbols: list[str], metas: dict) -> None:
    rows = []
    for s in symbols:
        meta = metas.get(s) or {}
        lb = meta.get("last_bar")
        q = quote(bars(cfg, s), pd.Timestamp(lb).date()) if lb else None
        rows.append(
            {
                "sym": s,
                "last": q["last"] if q else None,
                "chg": 100 * q["chg_pct"] if q and q["chg_pct"] is not None else None,
                "bar": "ошибка" if meta.get("error") else pr.fmt_time(lb) + (" !" if meta.get("stale") else ""),
            }
        )
    panel("Инструменты", str(len(symbols)))

    def on_pick(i: int) -> None:
        st.session_state["live_symbol"] = symbols[i]

    st.selectbox("Инструмент", symbols, key="live_symbol", label_visibility="collapsed")
    df = pd.DataFrame(rows)
    pick_row(
        df.style.map(lambda v: f"color: {'#2ebd85' if v > 0 else '#f6465d'}" if pd.notna(v) and v else "", subset=["chg"]),
        key="live_watch",
        on_pick=on_pick,
        height=HEIGHT - 20,
        column_config={
            "sym": st.column_config.TextColumn("Тикер", width=58),
            "last": st.column_config.NumberColumn("Цена", format="%.2f", width=74),
            "chg": st.column_config.NumberColumn("Изм.", format="%+.2f%%", help=HELP["watch_chg"], width=60),
            "bar": st.column_config.TextColumn("Бар", help=HELP["last_bar"] + " Знак «!» — данные устарели.", width=46),
        },
    )


def _quote_line(symbol: str, q: dict | None, day) -> None:
    from html import escape

    if not q:
        st.html(f'<div class="t-quote"><span class="sym">{escape(symbol)}</span></div>')
        return
    chg = f"{pr.fmt_signed(q['chg'])} ({pr.fmt_signed(100 * q['chg_pct'] if q['chg_pct'] is not None else None)}%)"
    cells = "".join(
        f"<span><i>{k}</i>{v}</span>"
        for k, v in (
            ("Откр", pr.fmt_num(q["open"])),
            ("Макс", pr.fmt_num(q["high"])),
            ("Мин", pr.fmt_num(q["low"])),
            ("Объём", pr.fmt_volume(q["volume"])),
            ("Бар", f"{q['bar']:%H:%M}, {day:%d.%m}"),
        )
    )
    st.html(
        f'<div class="t-quote"><span class="sym">{escape(symbol)}</span>'
        f'<span class="px">{pr.fmt_num(q["last"])}</span><span class="{pr.tone_of(q["chg"]) or ""}">{chg}</span>{cells}</div>'
    )
