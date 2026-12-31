"""Streamlit dashboard entry point: header, status strip, one screen."""

from __future__ import annotations

import streamlit as st

from orb_pullback.config import load_config
from orb_pullback.dashboard.layout import inject_styles, render_header, render_status
from orb_pullback.dashboard.views import day, live, overview, params, stats
from orb_pullback.data.universe import ensure_equity_instruments

st.set_page_config(page_title="ORB-Pullback терминал", layout="wide", initial_sidebar_state="collapsed")

SCREENS = {"live": live, "over": overview, "day": day, "stat": stats, "parm": params}


def main() -> None:
    inject_styles()
    cfg = ensure_equity_instruments(load_config())
    page = render_header(cfg)
    try:
        ctx = render_status(cfg)
    except (FileNotFoundError, ValueError, KeyError) as exc:
        st.error(f"Не удалось прочитать профиль: {exc}. Проверьте файлы в папке state.")
        return
    SCREENS[page].render(cfg, ctx)


if __name__ == "__main__":
    main()
