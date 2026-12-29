"""Streamlit dashboard — displays module outputs only (§8.1)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st
from lightweight_charts_v5 import lightweight_charts_v5_component

from orb_pullback import __version__
from orb_pullback.config import config_hash, load_config
from orb_pullback.data.session import filter_rth
from orb_pullback.data.store import list_saved_dates, load_session
from orb_pullback.indicators.or_levels import compute_or
from orb_pullback.indicators.vwap import session_vwap
from orb_pullback.report.artifacts import load_day_annotation
from orb_pullback.report.metrics import compute_metrics, verdict
from orb_pullback.report.verdict import load_trades_csv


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
                "time": int(ts.timestamp()),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
            }
        )
    volumes = [
        {
            "time": int(ts.timestamp()),
            "value": float(row.volume) if pd.notna(row.volume) else 0.0,
            "color": "rgba(100,100,100,0.4)",
        }
        for ts, row in bars.iterrows()
        if pd.notna(row.get("close"))
    ]
    vwap_line = [
        {"time": int(ts.timestamp()), "value": float(vwap.loc[ts])}
        for ts in vwap.dropna().index
        if ts in bars.index
    ]
    lines = []
    if or_levels is not None and len(bars):
        t0 = int(bars.index[0].timestamp())
        t1 = int(bars.index[-1].timestamp())
        for price, color, title in [
            (or_levels.orh, "#2196F3", "ORH"),
            (or_levels.orl, "#2196F3", "ORL"),
            (or_levels.mid, "#9E9E9E", "Mid"),
            (or_levels.orh + 0.25 * or_levels.width, "#FF9800", "Touch+"),
            (or_levels.orl - 0.25 * or_levels.width, "#FF9800", "Touch-"),
        ]:
            lines.append(
                {
                    "type": "line",
                    "data": [{"time": t0, "value": price}, {"time": t1, "value": price}],
                    "options": {"color": color, "lineWidth": 1, "title": title},
                }
            )
        if stop is not None:
            lines.append(
                {
                    "type": "line",
                    "data": [{"time": t0, "value": stop}, {"time": t1, "value": stop}],
                    "options": {"color": "#F44336", "lineWidth": 2, "title": "Stop"},
                }
            )
        if take is not None:
            lines.append(
                {
                    "type": "line",
                    "data": [{"time": t0, "value": take}, {"time": t1, "value": take}],
                    "options": {"color": "#4CAF50", "lineWidth": 2, "title": "Take"},
                }
            )
    if vwap_line:
        lines.append(
            {
                "type": "line",
                "data": vwap_line,
                "options": {"color": "#E91E63", "lineWidth": 2, "title": "VWAP"},
            }
        )
    return {
        "charts": [
            {
                "chart": {"height": 480, "layout": {"background": {"color": "#FFFFFF"}}},
                "series": [{"type": "candlestick", "data": candles, "markers": markers}, *lines],
            },
            {"chart": {"height": 120}, "series": [{"type": "histogram", "data": volumes}]},
        ]
    }


def _stats_block(sample: str, instrument: str) -> None:
    cfg = load_config()
    path = _reports() / f"trades_{instrument}_{sample}.csv"
    metrics, trades = _metrics_from_csv(path)
    summary = _load_summary(instrument, sample)
    funnel = _load_funnel(instrument, sample)

    st.subheader(f"Статистика — {sample}")
    if summary and summary.get("frequency_note"):
        st.caption(summary["frequency_note"])

    if metrics is None:
        st.info("Нет сделок в этой выборке")
        vtext = "Недостаточно данных"
    else:
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("N", metrics.n)
        c2.metric("Win%", f"{metrics.win_rate:.1%}")
        c3.metric("E (R)", f"{metrics.expectancy_r:.3f}")
        c4.metric("PF", f"{metrics.profit_factor:.2f}")
        c5.metric("DD (R)", f"{metrics.max_dd_r:.2f}")
        st.caption(f"95% CI E: [{metrics.ci_low:.3f}, {metrics.ci_high:.3f}] · loss streak {metrics.max_loss_streak}")
        if sample == "forward":
            vtext = verdict(metrics, cfg)
        else:
            vtext = "История — выводы о матожидании запрещены (§9.1)"
        if metrics.n < cfg["verdict"]["min_forward_trades_mnq"]:
            st.warning("Недостаточно данных")
        st.write("Вердикт:", vtext)
        if trades:
            curve = pd.Series([t.r_multiple for t in trades]).cumsum()
            st.line_chart(curve.rename("equity_R"))
            df = pd.read_csv(path)
            st.dataframe(df, use_container_width=True)

    if funnel:
        st.write("Воронка:", funnel.get("funnel", funnel))


def _day_view(instrument: str, sample: str, d: date) -> None:
    bars = load_session(instrument, "5m", d)
    if bars is None or bars.empty:
        st.error("Нет данных за день")
        return
    bars = filter_rth(bars, d).dropna(subset=["close"])
    or_levels = compute_or(bars, d)
    vwap = session_vwap(bars, d)
    ann = load_day_annotation(instrument, sample, d) or load_day_annotation(instrument, "history", d) or {}

    markers: list[dict] = []
    for imp in ann.get("impulses", []):
        markers.append(
            {
                "time": int(pd.Timestamp(imp["time"]).timestamp()),
                "position": "belowBar",
                "color": "#9C27B0",
                "shape": "circle",
                "text": f"IMP {imp['side'][:1].upper()}",
            }
        )
    stop = take = None
    for s in ann.get("setups", []):
        markers.append(
            {
                "time": int(pd.Timestamp(s["signal_time"]).timestamp()),
                "position": "aboveBar",
                "color": "#FF9800",
                "shape": "square",
                "text": "SIG",
            }
        )
        stop = s.get("stop")
        # take estimated only after fill; leave None unless trade exists
    for t in ann.get("trades", []):
        markers.append(
            {
                "time": int(pd.Timestamp(t["entry_time"]).timestamp()),
                "position": "belowBar",
                "color": "#4CAF50",
                "shape": "arrowUp" if t["side"] == "long" else "arrowDown",
                "text": "IN",
            }
        )
        markers.append(
            {
                "time": int(pd.Timestamp(t["exit_time"]).timestamp()),
                "position": "aboveBar",
                "color": "#F44336",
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
    lightweight_charts_v5_component(name=f"{instrument}-{sample}-{d}", charts=payload["charts"], height=620)


def main() -> None:
    st.set_page_config(page_title="ORB-Pullback", layout="wide")
    cfg = load_config()
    st.title("ORB-Pullback")
    st.caption(
        f"v{__version__} · config `{config_hash()}` · "
        "Реальных ордеров нет. Live: задержка Yahoo ~10 минут."
    )

    tab_hist, tab_fwd, tab_live, tab_params, tab_review = st.tabs(
        ["История", "Forward", "Live paper", "Параметры", "Ручная проверка"]
    )

    with tab_params:
        st.json(
            {
                "costs": cfg["costs"],
                "or_filter": cfg["or_filter"],
                "impulse": cfg["impulse"],
                "pullback": cfg["pullback"],
                "verdict": cfg["verdict"],
                "history_start": cfg["data"]["history_start"],
                "config_hash": config_hash(),
            }
        )

    with tab_review:
        pack = _reports() / "manual_review_pack.json"
        if pack.exists():
            data = json.loads(pack.read_text(encoding="utf-8"))
            st.write(data.get("note"))
            st.dataframe(pd.DataFrame(data.get("items", [])), use_container_width=True)
        else:
            st.info("Пакет появится после `python -m orb_pullback.backtest`")

    def _sample_tab(sample: str) -> None:
        instruments = list(cfg["instruments"])
        instrument = st.selectbox("Инструмент", instruments, key=f"inst_{sample}")
        _stats_block(sample, instrument)
        dates = list_saved_dates(instrument, "5m")
        if not dates:
            st.warning("Нет локальных свечей")
            return
        # jump to trade day if clicked via select
        trades_path = _reports() / f"trades_{instrument}_{sample}.csv"
        default_i = len(dates) - 1
        if trades_path.exists():
            df = pd.read_csv(trades_path)
            if not df.empty:
                last = date.fromisoformat(str(df.iloc[-1]["date"]))
                if last in dates:
                    default_i = dates.index(last)
        d = st.selectbox("Дата", dates, index=default_i, key=f"date_{sample}")
        if trades_path.exists():
            df = pd.read_csv(trades_path)
            day_rows = df[df["date"] == d.isoformat()]
            if not day_rows.empty:
                st.write("Сделки дня:")
                st.dataframe(day_rows, use_container_width=True)
        _day_view(instrument, sample if sample == "forward" else "history", d)

    with tab_hist:
        _sample_tab("history")

    with tab_fwd:
        st.info("Официальная forward-выборка = post-16:20 пересчёт live (§8.3).")
        _sample_tab("forward")

    with tab_live:
        st.warning(cfg["live"]["yahoo_delay_note"] + " — не для ручной/реальной торговли.")
        st_autorefresh = getattr(st, "fragment", None)
        try:
            from streamlit_autorefresh import st_autorefresh as _ar  # type: ignore

            _ar(interval=60_000, key="live_refresh")
        except Exception:
            st.caption("Автообновление: перезагрузите вкладку или поставьте streamlit-autorefresh")

        hb = Path(cfg["paths"]["state_dir"]) / "live_heartbeat.json"
        state_p = Path(cfg["paths"]["state_dir"]) / "live_state.json"
        if hb.exists():
            hb_data = json.loads(hb.read_text(encoding="utf-8"))
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Статус", hb_data.get("status", "?"))
            c2.metric("Фаза", hb_data.get("phase", "?"))
            c3.metric("R дня", hb_data.get("day_pnl_r", 0))
            c4.metric("Последняя свеча", str(hb_data.get("last_bar", "—"))[-14:])
            st.json(hb_data)
        else:
            st.info("Нет heartbeat — `docker compose up -d live`")
        if state_p.exists():
            st.subheader("Состояние")
            st.json(json.loads(state_p.read_text(encoding="utf-8")))
        # live chart for today if bars exist
        instrument = cfg["live"]["instrument"]
        dates = list_saved_dates(instrument, "5m")
        if dates:
            _day_view(instrument, "live", dates[-1])


if __name__ == "__main__":
    main()
