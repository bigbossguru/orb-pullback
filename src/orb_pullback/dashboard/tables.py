"""Tables shared by the screens: clickable rows and the trade journal."""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd
import streamlit as st

from orb_pullback.dashboard import presenters as pr
from orb_pullback.dashboard.copy import EXITS, SIDES
from orb_pullback.dashboard.layout import goto_day


def pick_row(data, *, key: str, on_pick: Callable[[int], None] | None = None, **kwargs) -> int | None:
    """Dataframe where a click on any cell picks its row. `on_pick` runs before the next render."""

    def changed() -> None:
        cells = st.session_state[key].selection.cells
        if cells:
            on_pick(cells[0][0])

    event = st.dataframe(
        data,
        key=key,
        hide_index=True,
        width="stretch",
        selection_mode="single-cell",
        on_select=changed if on_pick else "rerun",
        **kwargs,
    )
    cells = event.selection.cells
    return cells[0][0] if cells else None


def trades_table(trades: pd.DataFrame, *, key: str, limit: int | None = None, compact: bool = False) -> None:
    """Newest first; a click opens the day of the trade."""
    df = pr.chronological(trades).iloc[::-1]
    if limit:
        df = df.head(limit)

    def col(name: str) -> pd.Series:
        return df[name] if name in df.columns else pd.Series([None] * len(df), index=df.index)

    view = pd.DataFrame(
        {
            "date": pd.to_datetime(col("date")).dt.date,
            "symbol": col("symbol"),
            "side": col("side").map(SIDES),
            "in": col("entry_ts").map(pr.fmt_time),
            "out": col("exit_ts").map(pr.fmt_time),
            "entry": pd.to_numeric(col("entry_price")),
            "exit": pd.to_numeric(col("exit_price")),
            "why": col("exit_reason").map(lambda v: EXITS.get(v, v)),
            "r": pd.to_numeric(col("r_multiple")),
            "pnl": pd.to_numeric(col("pnl_dollars")),
        }
    )
    # The live buffer has no prices or fill times until the post-session journal.
    view = view.drop(columns=[c for c in ("in", "out", "entry", "exit", "pnl") if view[c].isin([None, pr.DASH]).all() or view[c].isna().all()])
    if compact:
        view = view.drop(columns=["entry", "exit"], errors="ignore")
    color = lambda v: f"color: {'#2ebd85' if v > 0 else '#f6465d'}" if pd.notna(v) and v else ""  # noqa: E731
    row = pick_row(
        view.style.map(color, subset=[c for c in ("r", "pnl") if c in view]),
        key=key,
        column_config={
            "date": st.column_config.DateColumn("Дата", format="DD.MM.YYYY"),
            "symbol": "Тикер",
            "side": "Сторона",
            "in": st.column_config.TextColumn("Вход", help="Время Нью-Йорка"),
            "out": st.column_config.TextColumn("Выход", help="Время Нью-Йорка"),
            "entry": st.column_config.NumberColumn("Цена входа", format="%.2f"),
            "exit": st.column_config.NumberColumn("Цена выхода", format="%.2f"),
            "why": "Причина",
            "r": st.column_config.NumberColumn("R", format="%+.2f", help="Результат в единицах риска, после издержек"),
            "pnl": st.column_config.NumberColumn("P&L, $", format="%+.2f"),
        },
    )
    if row is not None:
        picked = view.iloc[row]
        if st.button(f"Открыть {picked['symbol']} за {picked['date']:%d.%m.%Y}", key=f"{key}_go", type="primary"):
            goto_day(picked["symbol"], picked["date"])
    else:
        st.caption("Нажмите на сделку, чтобы открыть её день на графике.")
