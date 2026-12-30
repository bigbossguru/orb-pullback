"""Streamlit dashboard — History/Live/Forward display; Params can Explore/Lock rules."""

from __future__ import annotations

import html
import json
from datetime import date
from pathlib import Path
from typing import Literal

import pandas as pd
import streamlit as st
from lightweight_charts_v5 import lightweight_charts_v5_component

from orb_pullback import __version__
from orb_pullback.config import config_hash, load_config, rules_lock_mismatch
from orb_pullback.runtime_config import (
    apply_strategy_overrides,
    ensure_runtime_config,
    lock_runtime_and_void_forward,
    read_explore_job,
    run_explore_backtest,
    save_runtime_config,
)
from orb_pullback.dashboard.chart_theme import (
    candlestick_series_options,
    chart_pane,
    chart_time_et,
    volume_color,
)
from orb_pullback.dashboard.formatters import (
    format_last_bar,
    live_chart_caption,
    pick_live_chart_day,
    review_row,
    select_session_day_annotation,
    summarize_order,
    summarize_position,
)
from orb_pullback.dashboard.funnel_viz import funnel_donuts_html, normalize_funnel_stages
from orb_pullback.dashboard.theme import TOKENS, inject_css
from orb_pullback.data.session import filter_rth
from orb_pullback.data.store import list_saved_dates, load_session
from orb_pullback.indicators.or_levels import compute_or
from orb_pullback.indicators.vwap import session_vwap
from orb_pullback.report.artifacts import load_day_annotation
from orb_pullback.report.metrics import compute_metrics, verdict
from orb_pullback.report.verdict import load_forward_trades, load_trades_csv


def _reports() -> Path:
    return Path(load_config()["paths"]["reports_dir"])


def _load_summary(instrument: str, sample: str) -> dict | None:
    path = _reports() / f"summary_{instrument}_{sample}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _load_funnel(instrument: str, sample: str) -> dict | None:
    path = _reports() / f"funnel_{instrument}_{sample}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _metrics_from_csv(path: Path):
    trades = load_trades_csv(path)
    if not trades:
        return None, []
    cfg = load_config()
    return (
        compute_metrics(
            trades,
            samples=int(cfg["verdict"]["bootstrap_samples"]),
            seed=int(cfg["verdict"]["bootstrap_seed"]),
        ),
        trades,
    )


class StatsDisplay:
    """What the stats block may claim. Pure: no files, no Streamlit, no verdict()."""

    __slots__ = (
        "show_mnq_only_note",
        "claim_empty_sample",
        "show_metric_cards",
        "verdict_action",
    )

    def __init__(
        self,
        *,
        show_mnq_only_note: bool,
        claim_empty_sample: bool,
        show_metric_cards: bool,
        verdict_action: Literal["call", "history_disclaimer", "suppress"],
    ) -> None:
        self.show_mnq_only_note = show_mnq_only_note
        self.claim_empty_sample = claim_empty_sample
        self.show_metric_cards = show_metric_cards
        self.verdict_action = verdict_action


def stats_display(
    sample: str,
    instrument: str,
    *,
    has_metrics: bool,
    volume_halt: bool,
) -> StatsDisplay:
    """Choose stats copy for one sample.

    Non-MNQ forward keeps the §9 MNQ-only note and never claims the sample is
    empty: a forward CSV may exist and is shown as unofficial metric cards.
    A volume halt suppresses the official pass/fail verdict.
    """
    mnq_forward = sample == "forward" and instrument == "MNQ"
    other_forward = sample == "forward" and not mnq_forward
    verdict_action: Literal["call", "history_disclaimer", "suppress"]
    if mnq_forward and has_metrics and not volume_halt:
        verdict_action = "call"
    elif has_metrics and sample != "forward":
        verdict_action = "history_disclaimer"
    else:
        verdict_action = "suppress"
    return StatsDisplay(
        show_mnq_only_note=other_forward,
        claim_empty_sample=(not has_metrics) and not other_forward,
        show_metric_cards=has_metrics,
        verdict_action=verdict_action,
    )


def _chart_payload(
    bars: pd.DataFrame,
    vwap: pd.Series,
    or_levels,
    markers: list[dict],
    stop: float | None = None,
    take: float | None = None,
) -> dict:
    candles = []
    for ts, row in bars.iterrows():
        if pd.isna(row.get("close")):
            continue
        candles.append(
            {
                "time": chart_time_et(ts),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
            }
        )
    volumes = [
        {
            "time": chart_time_et(ts),
            "value": float(row.volume) if pd.notna(row.volume) else 0.0,
            "color": volume_color(),
        }
        for ts, row in bars.iterrows()
        if pd.notna(row.get("close"))
    ]
    vwap_line = [
        {"time": chart_time_et(ts), "value": float(vwap.loc[ts])}
        for ts in vwap.dropna().index
        if ts in bars.index
    ]
    lines = []
    if or_levels is not None and len(bars):
        t0 = chart_time_et(bars.index[0])
        t1 = chart_time_et(bars.index[-1])
        for price, color, title in [
            (or_levels.orh, TOKENS["blue"], "ORH"),
            (or_levels.orl, TOKENS["blue"], "ORL"),
            (or_levels.mid, TOKENS["muted"], "Mid"),
            (or_levels.orh + 0.25 * or_levels.width, TOKENS["accent"], "Touch+"),
            (or_levels.orl - 0.25 * or_levels.width, TOKENS["accent"], "Touch-"),
        ]:
            lines.append(
                {
                    "type": "Line",
                    "data": [{"time": t0, "value": price}, {"time": t1, "value": price}],
                    "options": {"color": color, "lineWidth": 1, "title": title},
                }
            )
        if stop is not None:
            lines.append(
                {
                    "type": "Line",
                    "data": [{"time": t0, "value": stop}, {"time": t1, "value": stop}],
                    "options": {"color": TOKENS["down"], "lineWidth": 2, "title": "Stop"},
                }
            )
        if take is not None:
            lines.append(
                {
                    "type": "Line",
                    "data": [{"time": t0, "value": take}, {"time": t1, "value": take}],
                    "options": {"color": TOKENS["up"], "lineWidth": 2, "title": "Take"},
                }
            )
    if vwap_line:
        lines.append(
            {
                "type": "Line",
                "data": vwap_line,
                "options": {"color": TOKENS["vwap"], "lineWidth": 2, "title": "VWAP"},
            }
        )
    return {
        "charts": [
            chart_pane(
                480,
                [
                    {
                        "type": "Candlestick",
                        "data": candles,
                        "markers": markers,
                        "options": candlestick_series_options(),
                    },
                    *lines,
                ],
            ),
            chart_pane(120, [{"type": "Histogram", "data": volumes}]),
        ]
    }


def _stats_block(sample: str, instrument: str) -> None:
    cfg = load_config()
    path = _reports() / f"trades_{instrument}_{sample}.csv"
    summary = _load_summary(instrument, sample)
    funnel = _load_funnel(instrument, sample)

    st.subheader(f"Статистика — {sample}")
    if summary and summary.get("frequency_note"):
        st.caption(summary["frequency_note"])
    if summary and summary.get("account_skip_rate") is not None:
        st.caption(f"Account sim skip rate: {float(summary['account_skip_rate']):.1%}")
    if summary and summary.get("volume_halt"):
        st.error("VOLUME HALT — объёмы ненадёжны (§3.1). Эта выборка не для выводов.")

    if sample == "forward" and instrument == "MNQ":
        trades = load_forward_trades("MNQ")
        metrics = (
            compute_metrics(
                trades,
                samples=int(cfg["verdict"]["bootstrap_samples"]),
                seed=int(cfg["verdict"]["bootstrap_seed"]),
            )
            if trades
            else None
        )
    else:
        # History, and non-MNQ forward: CSV cards only. Official verdict stays MNQ.
        metrics, trades = _metrics_from_csv(path)

    volume_halt = bool(summary and summary.get("volume_halt"))
    plan = stats_display(
        sample,
        instrument,
        has_metrics=metrics is not None,
        volume_halt=volume_halt,
    )
    if plan.show_mnq_only_note:
        st.info("Forward-вердикт и официальная выборка — только MNQ (§9).")

    if plan.claim_empty_sample:
        st.info("Нет сделок в этой выборке")
        if sample == "forward" and instrument == "MNQ":
            st.warning("Недостаточно данных")
    elif plan.show_metric_cards:
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("N", metrics.n)
        c2.metric("Win%", f"{metrics.win_rate:.1%}")
        c3.metric("E (R)", f"{metrics.expectancy_r:.3f}")
        c4.metric("PF", f"{metrics.profit_factor:.2f}")
        c5.metric("DD (R)", f"{metrics.max_dd_r:.2f}")
        st.caption(f"95% CI E: [{metrics.ci_low:.3f}, {metrics.ci_high:.3f}] · loss streak {metrics.max_loss_streak}")
        dd_marked = [t for t in trades if "DD_WARN_10R" in (t.marked or "")]
        if dd_marked:
            st.warning(f"Просадка 10R от пика отмечена на {len(dd_marked)} сделке(ах) (§6.3)")
        if plan.verdict_action == "call":
            vtext = verdict(metrics, cfg)
            if metrics.n < int(cfg["verdict"]["min_forward_trades_mnq"]):
                st.warning("Недостаточно данных")
            for side in ("long", "short"):
                side_trades = [t for t in trades if t.side == side]
                if not side_trades:
                    continue
                sm = compute_metrics(
                    side_trades,
                    samples=int(cfg["verdict"]["bootstrap_samples"]),
                    seed=int(cfg["verdict"]["bootstrap_seed"]),
                )
                st.caption(
                    f"{side}: n={sm.n} E={sm.expectancy_r:.3f}R PF={sm.profit_factor:.2f} DD={sm.max_dd_r:.2f}R"
                )
            st.write("Вердикт:", vtext)
        elif plan.verdict_action == "history_disclaimer":
            st.write("Вердикт:", "История — выводы о матожидании запрещены (§9.1)")

    # Design: funnel ~280px in the right column beside equity (even when equity is empty).
    if trades or funnel:
        left, right = st.columns([3, 1])
        with left:
            if trades:
                curve = pd.Series([t.r_multiple for t in trades], name="equity_R").cumsum()
                st.line_chart(curve)
            else:
                st.caption("Кривая R появится после первых сделок в этой выборке.")
        with right:
            if funnel:
                stages = normalize_funnel_stages(funnel)
                # Pin funnel to the column's right edge (align with page/chart right).
                st.markdown(
                    '<div class="orb-funnel-slot">'
                    + funnel_donuts_html(stages, width_px=280)
                    + "</div>",
                    unsafe_allow_html=True,
                )

    if trades and path.exists():
        with st.expander("All trades"):
            _df(pd.read_csv(path))

    if summary and summary.get("excluded_days"):
        with st.expander(f"Исключённые дни ({len(summary['excluded_days'])})"):
            _df(pd.DataFrame(summary["excluded_days"]))


def _day_view(instrument: str, sample: str, d: date) -> None:
    bars = load_session(instrument, "5m", d)
    if bars is None or bars.empty:
        st.error("Нет данных за день")
        return
    bars = filter_rth(bars, d).dropna(subset=["close"])
    if bars.empty:
        st.error("Нет RTH-баров за день")
        return
    or_levels = compute_or(bars, d)
    vwap = session_vwap(bars, d)
    ann = load_day_annotation(instrument, sample, d) or load_day_annotation(instrument, "history", d) or {}

    markers: list[dict] = []
    for imp in ann.get("impulses", []):
        markers.append(
            {
                "time": chart_time_et(imp["time"]),
                "position": "belowBar",
                "color": TOKENS["vwap"],
                "shape": "circle",
                "text": f"IMP {imp['side'][:1].upper()}",
            }
        )
    stop = take = None
    for s in ann.get("setups", []):
        markers.append(
            {
                "time": chart_time_et(s["signal_time"]),
                "position": "aboveBar",
                "color": TOKENS["accent"],
                "shape": "square",
                "text": "SIG",
            }
        )
        stop = s.get("stop")
        # take estimated only after fill; leave None unless trade exists
    for t in ann.get("trades", []):
        markers.append(
            {
                "time": chart_time_et(t["entry_time"]),
                "position": "belowBar",
                "color": TOKENS["up"],
                "shape": "arrowUp" if t["side"] == "long" else "arrowDown",
                "text": "IN",
            }
        )
        markers.append(
            {
                "time": chart_time_et(t["exit_time"]),
                "position": "aboveBar",
                "color": TOKENS["down"],
                "shape": "circle",
                "text": str(t.get("exit_reason", "OUT"))[:6],
            }
        )
        stop = t.get("stop", stop)
        take = t.get("take", take)

    if not ann.get("trades"):
        reasons = [f"{r.get('stage')}:{r.get('reason')}" for r in ann.get("rejects", [])]
        if reasons:
            st.caption("Причина отказа: " + "; ".join(reasons[:6]))
        elif ann.get("exclude_reason"):
            st.caption("День исключён: " + ann["exclude_reason"])

    payload = _chart_payload(bars, vwap, or_levels, markers, stop=stop, take=take)
    st.caption("Шкала времени: America/New_York (ET)")
    lightweight_charts_v5_component(
        name=f"{instrument}-{sample}-{d}",
        charts=payload["charts"],
        height=620,
        configure_time_scale=True,
        key=f"chart-{instrument}-{sample}-{d}",
    )


def _state_dir() -> Path:
    return Path(load_config()["paths"]["state_dir"])


def _df(data: pd.DataFrame) -> None:
    st.dataframe(data, use_container_width=True)


def _atr_filter_text(ann: dict | None) -> str:
    if not ann:
        return "—"
    atr = ann.get("atr")
    passed = ann.get("day_filter_passed")
    if atr is None and passed is None:
        return "—"
    if isinstance(atr, bool) or atr is None:
        atr_s = "—"
    elif isinstance(atr, (int, float)):
        atr_s = f"{float(atr):.2f}"
    else:
        atr_s = str(atr)
    if passed is True:
        filt_s = "pass"
    elif passed is False:
        filt_s = "fail"
    else:
        filt_s = "—"
    return f"{atr_s} / {filt_s}"


def _apply_trade_day_jump(jump_key: str, date_key: str, dates: list[date]) -> None:
    pick = st.session_state.get(jump_key)
    if pick == "—":
        st.session_state.pop(f"{jump_key}_missing", None)
        return
    if not pick:
        return
    jumped = date.fromisoformat(str(pick))
    if jumped in dates:
        st.session_state[date_key] = jumped
        st.session_state.pop(f"{jump_key}_missing", None)
    else:
        st.session_state[f"{jump_key}_missing"] = jumped.isoformat()


def _sample_tab(sample: str, cfg: dict) -> None:
    instruments = list(cfg["instruments"])
    # Controls first (one row) so stats/chart aren't split by mid-page dropdowns.
    c_inst, c_date, c_jump = st.columns([1, 1, 1])
    with c_inst:
        instrument = st.selectbox("Инструмент", instruments, key=f"inst_{sample}")

    dates = list_saved_dates(instrument, "5m")
    trades_path = _reports() / f"trades_{instrument}_{sample}.csv"
    trade_dates: list[date] = []
    if trades_path.exists():
        tdf = pd.read_csv(trades_path)
        if not tdf.empty and "date" in tdf.columns:
            trade_dates = sorted({date.fromisoformat(str(x)) for x in tdf["date"].tolist()})

    date_key = f"date_{sample}_{instrument}"
    jump_key = f"jump_{sample}_{instrument}"
    d: date | None = None
    if dates:
        if date_key not in st.session_state or st.session_state[date_key] not in dates:
            default = dates[-1]
            if trade_dates:
                last = trade_dates[-1]
                if last in dates:
                    default = last
            st.session_state[date_key] = default
        with c_date:
            d = st.selectbox("Дата", dates, key=date_key)
        with c_jump:
            if trade_dates:
                st.selectbox(
                    "День сделки",
                    options=["—"] + [d0.isoformat() for d0 in trade_dates],
                    key=jump_key,
                    on_change=_apply_trade_day_jump,
                    args=(jump_key, date_key, dates),
                )
        missing = st.session_state.get(f"{jump_key}_missing")
        if missing:
            st.warning(f"Нет свечей за {missing}")
    else:
        st.warning("Нет локальных свечей")

    _stats_block(sample, instrument)

    if d is None:
        return
    if trades_path.exists():
        tdf = pd.read_csv(trades_path)
        day_rows = tdf[tdf["date"].astype(str) == d.isoformat()] if not tdf.empty else tdf
        if day_rows is not None and not day_rows.empty:
            st.write("Сделки дня:")
            _df(day_rows)
    _day_view(instrument, sample if sample == "forward" else "history", d)


def _live_tab(cfg: dict) -> None:
    instrument = str(cfg["live"]["instrument"])
    short_hash = config_hash()[:8]
    delay = str(cfg["live"].get("yahoo_delay_note", "")).strip()
    not_for_trade = "не для ручной/реальной торговли"
    if delay and not_for_trade not in delay:
        delay = f"{delay} — {not_for_trade}"
    elif not delay:
        delay = not_for_trade
    st.markdown(
        (
            '<div class="orb-panel orb-topbar">'
            '<span class="orb-brand">ORB-PULLBACK</span>'
            f'<span class="orb-muted">v{html.escape(str(__version__))}</span>'
            '<span class="orb-live-pill">● LIVE</span>'
            f'<span class="orb-muted">{html.escape(instrument)} · paper</span>'
            f'<span class="orb-muted2">config <span class="orb-accent">{html.escape(short_hash)}</span></span>'
            f'<span class="orb-delay">{html.escape(delay)}</span>'
            "</div>"
        ),
        unsafe_allow_html=True,
    )

    try:
        from streamlit_autorefresh import st_autorefresh as _ar  # type: ignore

        _ar(interval=60_000, key="live_refresh")
    except Exception:
        st.caption("Автообновление: перезагрузите вкладку или поставьте streamlit-autorefresh")

    lock_p = _state_dir() / "rules_lock.json"
    if lock_p.exists():
        lock = json.loads(lock_p.read_text(encoding="utf-8"))
        reason = rules_lock_mismatch(lock)
        if reason:
            st.error(f"{reason} — forward append заблокирован. Запустите lock_rules.py")
    else:
        st.warning("Нет rules_lock.json — официальный forward не пишется")

    hb_path = _state_dir() / "live_heartbeat.json"
    state_p = _state_dir() / "live_state.json"
    hb_data: dict = {}
    state_data: dict = {}
    hb_exists = hb_path.exists()
    state_exists = state_p.exists()
    if hb_exists:
        hb_data = json.loads(hb_path.read_text(encoding="utf-8"))
    else:
        st.info("Нет heartbeat — `docker compose up -d live`")
    if state_exists:
        state_data = json.loads(state_p.read_text(encoding="utf-8"))

    status = hb_data.get("status") or state_data.get("data_status") or "—"
    phase = hb_data.get("phase") or state_data.get("phase") or "—"
    if "day_pnl_r" in hb_data:
        day_r = hb_data.get("day_pnl_r")
    elif "day_pnl_r" in state_data:
        day_r = state_data.get("day_pnl_r")
    else:
        day_r = "—"
    if state_exists:
        raw_pos = state_data.get("position")
        position = raw_pos if isinstance(raw_pos, dict) else None
    elif isinstance(hb_data.get("position"), dict):
        position = hb_data["position"]
    else:
        position = None
    last_bar = hb_data.get("last_bar") or state_data.get("last_closed_5m") or "—"

    session_day: date | None = None
    sd_raw = hb_data.get("session_date") or state_data.get("session_date")
    if sd_raw:
        try:
            session_day = date.fromisoformat(str(sd_raw)[:10])
        except ValueError:
            session_day = None
    dates = list_saved_dates(instrument, "5m")
    chart_day, chart_fallback = pick_live_chart_day(session_day, dates)

    ann = select_session_day_annotation(
        session_day,
        lambda sample, day: load_day_annotation(instrument, sample, day),
    ) or {}

    day_r_text = html.escape(str(day_r))
    day_r_cls = "orb-kpi-value"
    try:
        if float(day_r) > 0:
            day_r_cls = "orb-kpi-value orb-up"
        elif float(day_r) < 0:
            day_r_cls = "orb-kpi-value orb-down"
    except (TypeError, ValueError):
        pass
    status_cls = "orb-kpi-value orb-up" if str(status).lower() in {"ok", "live", "ready"} else "orb-kpi-value"
    pos_text = html.escape(summarize_position(position))
    atr_text = html.escape(_atr_filter_text(ann))
    last_text = html.escape(format_last_bar(last_bar))
    st.markdown(
        (
            '<div class="orb-kpi-grid">'
            f'<div class="orb-kpi"><div class="orb-kpi-label">Status</div>'
            f'<div class="{status_cls}">{html.escape(str(status))}</div></div>'
            f'<div class="orb-kpi"><div class="orb-kpi-label">Phase</div>'
            f'<div class="orb-kpi-value">{html.escape(str(phase))}</div></div>'
            f'<div class="orb-kpi"><div class="orb-kpi-label">Day PnL</div>'
            f'<div class="{day_r_cls}">{day_r_text}</div></div>'
            f'<div class="orb-kpi"><div class="orb-kpi-label">Position</div>'
            f'<div class="orb-kpi-value">{pos_text}</div></div>'
            f'<div class="orb-kpi"><div class="orb-kpi-label">ATR / Filter</div>'
            f'<div class="orb-kpi-value">{atr_text}</div></div>'
            f'<div class="orb-kpi"><div class="orb-kpi-label">Last Bar</div>'
            f'<div class="orb-kpi-value">{last_text}</div></div>'
            "</div>"
        ),
        unsafe_allow_html=True,
    )

    raw_order = state_data.get("order") or state_data.get("setup") or hb_data.get("order") or hb_data.get("setup")
    order = raw_order if isinstance(raw_order, dict) else None
    message = hb_data.get("message") or state_data.get("message") or "—"
    setup_text = html.escape(summarize_order(order, in_position=bool(position)))
    msg_text = html.escape(str(message))
    st.markdown(
        (
            '<div class="orb-context-grid">'
            '<div class="orb-panel">'
            f'<div class="orb-kpi-label">Setup / Order</div>'
            f'<div class="orb-muted2" style="margin-top:6px;">{setup_text}</div>'
            "</div>"
            '<div class="orb-panel">'
            f'<div class="orb-kpi-label">Message</div>'
            f'<div class="orb-muted2" style="margin-top:6px;">{msg_text}</div>'
            "</div>"
            "</div>"
        ),
        unsafe_allow_html=True,
    )

    if chart_day is not None:
        st.caption(live_chart_caption(chart_day, session_day, fallback=chart_fallback))
        _day_view(instrument, "live", chart_day)
    else:
        st.info("Нет свечей для графика")

    trades_today = state_data.get("trades_today") or hb_data.get("trades_today") or []
    st.markdown("**Trades today**")
    if trades_today:
        _df(pd.DataFrame(trades_today))
    else:
        st.caption("—")

    if hb_exists or state_exists:
        with st.expander("Heartbeat / raw state"):
            st.json({"heartbeat": hb_data, "state": state_data})


def _fmt_num(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        text = f"{value:.4f}".rstrip("0").rstrip(".")
        return text or "0"
    if value is None or value == "":
        return "—"
    return str(value)


def _rules_locked(digest: str) -> bool:
    lock_p = _state_dir() / "rules_lock.json"
    if not lock_p.exists():
        return False
    lock = json.loads(lock_p.read_text(encoding="utf-8"))
    return lock.get("config_hash") == digest and not rules_lock_mismatch(lock)


def _metric_tile(label: str, value: str, *, accent: bool = False) -> str:
    edge = f"border-left:3px solid {TOKENS['accent']};" if accent else ""
    return (
        f'<div class="orb-panel" style="{edge}">'
        f'<div class="orb-kpi-label">{html.escape(label)}</div>'
        f'<div class="orb-tile-value orb-mono">{html.escape(value)}</div>'
        f"</div>"
    )


def _tile_grid(tiles: list[str], columns: int) -> str:
    return (
        f'<div class="orb-tile-grid" style="grid-template-columns:repeat({columns},minmax(0,1fr));">'
        f"{''.join(tiles)}</div>"
    )


_SESSION_CUTOFFS: tuple[tuple[str, str], ...] = (
    ("rth_start", "RTH"),
    ("last_impulse_bar_open", "Last impulse"),
    ("last_signal_bar_open", "Last signal"),
    ("flatten_bar_open", "Flatten"),
    ("post_session_recalc_after", "Recalc"),
)


def _session_nodes(session: dict) -> list[tuple[str, str]]:
    return [(label, _fmt_num(session.get(key))) for key, label in _SESSION_CUTOFFS]


def _session_timeline(session: dict) -> str:
    parts: list[str] = []
    for i, (label, value) in enumerate(_session_nodes(session)):
        if i:
            parts.append(
                f'<div style="flex:1;height:1px;background:{TOKENS["border"]};min-width:12px;margin-bottom:14px;"></div>'
            )
        parts.append(
            "<div>"
            f'<div class="orb-kpi-label">{html.escape(label)}</div>'
            f'<div class="orb-mono" style="color:{TOKENS["text"]};margin-top:2px;">{html.escape(value)}</div>'
            "</div>"
        )
    return (
        '<div class="orb-panel" style="margin-bottom:10px;">'
        '<div class="orb-section-label">SESSION</div>'
        f'<div style="display:flex;align-items:flex-end;gap:8px;">{"".join(parts)}</div>'
        "</div>"
    )


def _compact_rows(pairs: list[tuple[str, str]]) -> str:
    lines = []
    for label, value in pairs:
        lines.append(
            f'<div style="display:flex;justify-content:space-between;gap:12px;padding:4px 0;'
            f'border-bottom:1px solid {TOKENS["border"]};">'
            f'<span class="orb-muted">{html.escape(label)}</span>'
            f'<span class="orb-mono" style="color:{TOKENS["text"]};">{html.escape(value)}</span>'
            "</div>"
        )
    return (
        '<div class="orb-panel">'
        '<div class="orb-section-label">VERDICT</div>'
        f"{''.join(lines)}</div>"
    )


def _on_off(enabled: bool) -> str:
    return "on" if enabled else "off"


def _filter_rows(cfg: dict) -> list[tuple[str, str, str]]:
    """(name, on/off, threshold summary) for Params FILTERS — defaults match engine."""
    or_f = cfg.get("or_filter") or {}
    impulse = cfg.get("impulse") or {}
    pullback = cfg.get("pullback") or {}
    limits = cfg.get("limits") or {}
    targets = cfg.get("targets") or {}
    w_min = _fmt_num(or_f.get("w_atr_min"))
    w_max = _fmt_num(or_f.get("w_atr_max"))
    return [
        (
            "OR width / ATR",
            _on_off(bool(or_f.get("enabled", True))),
            f"{w_min} – {w_max}",
        ),
        (
            "OR volume ≥ avg",
            _on_off(bool(or_f.get("require_volume_vs_avg", True))),
            f"lookback {_fmt_num((cfg.get('avg_volume') or {}).get('lookback_sessions', 14))}",
        ),
        (
            "Impulse body/close",
            _on_off(bool(impulse.get("require_body_shape", True))),
            f"body≥{_fmt_num(impulse.get('body_to_range_min'))} close≥{_fmt_num(impulse.get('close_location_min'))}",
        ),
        (
            "Impulse volume",
            _on_off(bool(impulse.get("require_volume", True))),
            f"≥ {_fmt_num(impulse.get('volume_vs_avg_min'))}× slot avg",
        ),
        (
            "VWAP slope",
            _on_off(bool(impulse.get("require_vwap_slope", True))),
            f"lookback {_fmt_num(impulse.get('vwap_lookback_bars'))} bars",
        ),
        (
            "Touch ORH/ORL",
            _on_off(bool(pullback.get("require_touch", True))),
            f"offset {_fmt_num(pullback.get('touch_offset_w'))}×W",
        ),
        (
            "Close vs mid",
            _on_off(bool(pullback.get("require_close_vs_mid", True))),
            "reject through mid",
        ),
        (
            "Pullback vol < impulse",
            _on_off(bool(pullback.get("require_volume_less", True))),
            "avg PB vol",
        ),
        (
            "Max stop × W",
            _on_off(bool(pullback.get("require_max_stop", True))),
            f"≤ {_fmt_num(pullback.get('max_stop_distance_w'))}×W",
        ),
        (
            "Pullback window",
            "on",
            f"{_fmt_num(pullback.get('window_bars'))} bars · order {_fmt_num(pullback.get('order_active_bars'))}",
        ),
        (
            "Reward / risk",
            "on",
            _fmt_num(targets.get("reward_risk")),
        ),
        (
            "Max trades / day",
            "on",
            _fmt_num(limits.get("max_trades_per_day")),
        ),
        (
            "Stop after winning day",
            _on_off(bool(limits.get("stop_after_winning_day", True))),
            "limits",
        ),
    ]


def _filters_panel(cfg: dict) -> str:
    lines = []
    for name, state, detail in _filter_rows(cfg):
        tone = "orb-up" if state == "on" else "orb-down"
        lines.append(
            f'<div style="display:flex;justify-content:space-between;gap:12px;padding:5px 0;'
            f'border-bottom:1px solid {TOKENS["border"]};align-items:baseline;">'
            f'<span style="color:{TOKENS["text"]};">{html.escape(name)}</span>'
            f'<span class="orb-mono" style="text-align:right;">'
            f'<span class="{tone}">{html.escape(state)}</span>'
            f'<span class="orb-muted2"> · {html.escape(detail)}</span>'
            f"</span></div>"
        )
    return (
        '<div class="orb-panel" style="margin-bottom:10px;">'
        '<div class="orb-section-label">FILTERS</div>'
        f"{''.join(lines)}</div>"
    )


def params_tab_html(
    cfg: dict,
    *,
    digest: str,
    locked_ok: bool,
    explore_digest: str | None = None,
) -> str:
    """Params summary markup (costs / filters snapshot / session / verdict)."""
    costs = cfg.get("costs") or {}
    targets = cfg.get("targets") or {}
    verdict_cfg = cfg.get("verdict") or {}
    data = cfg.get("data") or {}
    primary = str(cfg.get("primary_instrument") or "—")
    instruments = cfg.get("instruments") or {}
    point_value = (instruments.get(primary) or {}).get("point_value")
    badge = (
        '<span class="orb-up">locked</span>'
        if locked_ok
        else '<span class="orb-down">unlocked / mismatch</span>'
    )
    explore_bit = ""
    if explore_digest:
        diverge = explore_digest != digest
        tone = "orb-down" if diverge else "orb-up"
        label = "explore ≠ lock" if diverge else "explore = lock"
        explore_bit = (
            f' · explore <code>{html.escape(explore_digest[:8])}</code> '
            f'<span class="{tone}">{label}</span>'
        )
    cost_tiles = [
        _metric_tile("Slippage ticks", _fmt_num(costs.get("slippage_ticks"))),
        _metric_tile("Commission / side", _fmt_num(costs.get("commission_per_contract_per_side"))),
        _metric_tile(f"Point value · {primary}", _fmt_num(point_value)),
    ]
    rows = [
        ("Min trades", _fmt_num(verdict_cfg.get("min_forward_trades_mnq"))),
        ("Min expectancy", _fmt_num(verdict_cfg.get("min_expectancy_r"))),
        ("Min profit factor", _fmt_num(verdict_cfg.get("min_profit_factor"))),
        ("Max drawdown", _fmt_num(verdict_cfg.get("max_drawdown_r"))),
        ("Bootstrap samples", _fmt_num(verdict_cfg.get("bootstrap_samples"))),
        ("Bootstrap seed", _fmt_num(verdict_cfg.get("bootstrap_seed"))),
        ("Bootstrap CI", _fmt_num(verdict_cfg.get("bootstrap_ci"))),
        ("History start", _fmt_num(data.get("history_start"))),
        ("Reward / risk", _fmt_num(targets.get("reward_risk"))),
    ]
    return (
        f'<div class="orb-panel" style="margin-bottom:10px;">'
        f"<strong>locked</strong> <code>{html.escape(digest[:8])}</code> {badge}{explore_bit}"
        f"</div>"
        '<div class="orb-section-label">COSTS</div>'
        f"{_tile_grid(cost_tiles, 3)}"
        f"{_filters_panel(cfg)}"
        f"{_session_timeline(cfg.get('session') or {})}"
        f"{_compact_rows(rows)}"
    )


def _params_tab(cfg: dict) -> None:
    """Editable strategy filters: Explore (history only) vs Lock (void forward)."""
    locked_cfg = load_config(source="locked")
    locked_h = config_hash(source="locked")
    locked_ok = _rules_locked(locked_h)
    runtime = ensure_runtime_config()
    explore_h = config_hash(source="runtime")

    st.markdown(
        params_tab_html(
            locked_cfg,
            digest=locked_h,
            locked_ok=locked_ok,
            explore_digest=explore_h,
        ),
        unsafe_allow_html=True,
    )
    st.caption(
        "Explore пересчитывает History/Review под draft в volume. "
        "Live/Forward всегда на locked. Lock фиксирует draft и обнуляет forward (§9.2)."
    )

    or_f = dict(runtime.get("or_filter") or {})
    impulse = dict(runtime.get("impulse") or {})
    pullback = dict(runtime.get("pullback") or {})
    targets = dict(runtime.get("targets") or {})
    limits = dict(runtime.get("limits") or {})

    with st.form("params_explore_form"):
        st.markdown("##### Strategy draft (Explore)")
        c1, c2, c3 = st.columns(3)
        with c1:
            or_enabled = st.checkbox("OR width filter", value=bool(or_f.get("enabled", True)))
            or_vol = st.checkbox(
                "OR volume ≥ avg",
                value=bool(or_f.get("require_volume_vs_avg", True)),
            )
            w_min = st.number_input("w_atr_min", value=float(or_f.get("w_atr_min", 0.15)), step=0.01, format="%.2f")
            w_max = st.number_input("w_atr_max", value=float(or_f.get("w_atr_max", 0.50)), step=0.01, format="%.2f")
        with c2:
            body_on = st.checkbox("Impulse body/close", value=bool(impulse.get("require_body_shape", True)))
            vol_on = st.checkbox("Impulse volume", value=bool(impulse.get("require_volume", True)))
            vwap_on = st.checkbox("VWAP slope", value=bool(impulse.get("require_vwap_slope", True)))
            body = st.number_input(
                "body_to_range_min",
                value=float(impulse.get("body_to_range_min", 0.5)),
                step=0.05,
                format="%.2f",
            )
            close_loc = st.number_input(
                "close_location_min",
                value=float(impulse.get("close_location_min", 0.75)),
                step=0.05,
                format="%.2f",
            )
            vol_mult = st.number_input(
                "volume_vs_avg_min",
                value=float(impulse.get("volume_vs_avg_min", 0.0)),
                step=0.1,
                format="%.2f",
            )
        with c3:
            touch_on = st.checkbox("Require touch", value=bool(pullback.get("require_touch", True)))
            mid_on = st.checkbox("Close vs mid", value=bool(pullback.get("require_close_vs_mid", True)))
            pb_vol_on = st.checkbox(
                "Pullback vol < impulse",
                value=bool(pullback.get("require_volume_less", True)),
            )
            max_stop_on = st.checkbox("Max stop × W", value=bool(pullback.get("require_max_stop", True)))
            touch_w = st.number_input(
                "touch_offset_w",
                value=float(pullback.get("touch_offset_w", 0.25)),
                step=0.05,
                format="%.2f",
            )
            max_stop_w = st.number_input(
                "max_stop_distance_w",
                value=float(pullback.get("max_stop_distance_w", 0.75)),
                step=0.05,
                format="%.2f",
            )
            rr = st.number_input(
                "reward_risk",
                value=float(targets.get("reward_risk", 2.0)),
                step=0.1,
                format="%.2f",
            )
            max_trades = st.number_input(
                "max_trades_per_day",
                value=int(limits.get("max_trades_per_day", 2)),
                min_value=1,
                step=1,
            )
            stop_win = st.checkbox(
                "Stop after winning day",
                value=bool(limits.get("stop_after_winning_day", True)),
            )

        save_only = st.form_submit_button("Save draft")
        explore = st.form_submit_button("Explore / Recalc history", type="primary")

    if save_only or explore:
        overrides = {
            "or_filter": {
                **or_f,
                "enabled": or_enabled,
                "require_volume_vs_avg": or_vol,
                "w_atr_min": float(w_min),
                "w_atr_max": float(w_max),
            },
            "impulse": {
                **impulse,
                "require_body_shape": body_on,
                "require_volume": vol_on,
                "require_vwap_slope": vwap_on,
                "body_to_range_min": float(body),
                "close_location_min": float(close_loc),
                "volume_vs_avg_min": float(vol_mult),
            },
            "pullback": {
                **pullback,
                "require_touch": touch_on,
                "require_close_vs_mid": mid_on,
                "require_volume_less": pb_vol_on,
                "require_max_stop": max_stop_on,
                "touch_offset_w": float(touch_w),
                "max_stop_distance_w": float(max_stop_w),
            },
            "targets": {**targets, "reward_risk": float(rr)},
            "limits": {
                **limits,
                "max_trades_per_day": int(max_trades),
                "stop_after_winning_day": bool(stop_win),
            },
        }
        draft = apply_strategy_overrides(runtime, overrides)
        save_runtime_config(draft)
        st.success("Draft saved to state/runtime_config.yaml")
        if explore:
            with st.spinner("Running history backtest (Explore)…"):
                result = run_explore_backtest()
            if result.get("ok"):
                st.success(f"History refreshed · explore hash {result.get('explore_hash')}")
                st.rerun()
            else:
                st.error(f"Explore failed: {result.get('error')}")

    job = read_explore_job()
    if job:
        st.caption(
            f"Last Explore job: {job.get('status')} — {job.get('message', '')} "
            f"({job.get('updated_at_utc', '')})"
        )

    st.markdown("---")
    st.markdown("##### Lock & forward")
    st.warning("Lock копирует draft → locked, обновляет rules_lock и **архивирует forward** (§9.2).")
    confirm = st.checkbox("I understand this voids the forward sample")
    if st.button("Lock & reset forward", disabled=not confirm, type="primary"):
        result = lock_runtime_and_void_forward()
        if result.get("ok"):
            st.success(f"Locked {result.get('config_hash')} · forward archived")
            st.info("Restart live container if it was mid-session: docker compose restart live")
            st.rerun()
        else:
            st.error(str(result))


def _side_chip(kind: str, label: str) -> str:
    safe = html.escape(label)
    if kind == "long":
        tone = TOKENS["up"]
        css = "orb-up"
    elif kind == "short":
        tone = TOKENS["down"]
        css = "orb-down"
    else:
        return f'<span class="orb-muted">{safe}</span>'
    return (
        f'<span class="{css}" style="background:{tone}22;border:1px solid {tone};'
        f'padding:1px 6px;border-radius:3px;font-size:11px;letter-spacing:0.06em;">{safe}</span>'
    )


def _r_class(r_text: str) -> str:
    if r_text.startswith("+"):
        return "orb-up"
    if r_text.startswith("-"):
        return "orb-down"
    return "orb-muted"


def review_rows_html(items: list[dict]) -> str:
    """Display-only review cards. Does not score or filter the pack."""
    cards: list[str] = []
    for item in items:
        row = review_row(item)
        cards.append(
            '<div class="orb-panel orb-review-card">'
            f'<span class="orb-mono" style="color:{TOKENS["text"]};">{html.escape(row["date"])}</span>'
            f'{_side_chip(row["side_kind"], row["side_label"])}'
            f'<span class="orb-mono {_r_class(row["r_text"])}">{html.escape(row["r_text"])}</span>'
            f'<span class="orb-review-note" title="{html.escape(row["note"])}">{html.escape(row["note"])}</span>'
            f'<span class="orb-muted2">{html.escape(row["exit_text"])}</span>'
            "</div>"
        )
    return "".join(cards)


def _review_tab() -> None:
    pack = _reports() / "manual_review_pack.json"
    if not pack.exists():
        st.caption("Пакет появится после `python -m orb_pullback.backtest`")
        return
    data = json.loads(pack.read_text(encoding="utf-8"))
    items = data.get("items") or []
    st.caption(f"{data.get('note', '')} · {len(items)} items")
    body = review_rows_html(items)
    if body:
        st.markdown(body, unsafe_allow_html=True)


def main() -> None:
    st.set_page_config(page_title="ORB-Pullback", layout="wide", initial_sidebar_state="collapsed")
    st.markdown(inject_css(), unsafe_allow_html=True)
    # Live/Forward/official digests always use locked (or factory if never locked).
    cfg = load_config(source="locked")
    tab_live, tab_hist, tab_fwd, tab_params, tab_review = st.tabs(
        ["Live paper", "History", "Forward", "Params", "Review"]
    )
    with tab_live:
        _live_tab(cfg)
    with tab_hist:
        _sample_tab("history", cfg)
    with tab_fwd:
        st.caption("Official forward = post-16:20 live recalc (§8.3). Live ignores Explore draft.")
        _sample_tab("forward", cfg)
    with tab_params:
        _params_tab(cfg)
    with tab_review:
        _review_tab()


if __name__ == "__main__":
    main()
