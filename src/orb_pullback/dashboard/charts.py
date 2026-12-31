"""Five-minute session chart (price pane + volume pane) and the R curve."""

from __future__ import annotations

from datetime import date, timezone
from html import escape
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from orb_pullback.config import is_futures
from orb_pullback.dashboard import presenters as pr
from orb_pullback.dashboard.copy import HELP
from orb_pullback.dashboard.io_helpers import bars as load
from orb_pullback.dashboard.layout import kv
from orb_pullback.data.roll import yahoo_switch_days
from orb_pullback.data.session import ET
from orb_pullback.day_runner import prepare
from orb_pullback.indicators.atr import atr_wilder
from orb_pullback.indicators.ema import ema_series
from orb_pullback.indicators.or_levels import opening_range
from orb_pullback.indicators.vwap import session_vwap

GREEN, RED = "#2ebd85", "#f6465d"
C = {
    "vwap": "#f59e0b",
    "ema_fast": "#5aa9e6",
    "ema_slow": "#c8cdd5",
    "orh": GREEN,
    "orl": RED,
    "mid": "#7d8590",
    "stop": "#ff8a5c",
    "take": "#a3d65c",
    "imp": "#5aa9e6",
    "sig": "#f59e0b",
}
_DASHED, _SOLID = 2, 0
NO_BARS = pd.DataFrame()


def _t(ts: Any) -> int:
    """New York wall clock encoded as UTC, so the axis shows session time."""
    t = pd.Timestamp(ts)
    t = t.tz_localize(ET) if t.tzinfo is None else t.tz_convert(ET)
    return int(t.tz_localize(None).tz_localize(timezone.utc).timestamp())


def session_levels(cfg: dict, symbol: str, day: date, day_bars: pd.DataFrame) -> dict:
    """OR levels and ATR from indicator modules, for the chart and the side panel."""
    orb = opening_range(day_bars, cfg) if not day_bars.empty else None
    daily = prepare(symbol, load(cfg, symbol), NO_BARS, NO_BARS, cfg).daily
    roll = yahoo_switch_days(cfg, symbol) if is_futures(cfg, symbol) else ()
    atr = atr_wilder(daily, day, period=int(cfg["atr"]["period"]), roll_days=roll)
    return {**(orb or {}), "ATR": atr}


def levels_panel(cfg: dict, lv: dict) -> None:
    ratio = lv["W"] / lv["ATR"] if lv.get("W") and lv.get("ATR") else None
    lo, hi = float(cfg["or_filter"]["w_atr_min"]), float(cfg["or_filter"]["w_atr_max"])
    tone = None if ratio is None else "ok" if lo <= ratio <= hi else "bad"
    kv(
        [
            ("ORH", pr.fmt_num(lv.get("ORH")), HELP["orh"]),
            ("Mid", pr.fmt_num(lv.get("Mid")), HELP["mid"]),
            ("ORL", pr.fmt_num(lv.get("ORL")), HELP["orl"]),
            ("Ширина W", pr.fmt_num(lv.get("W")), HELP["w"]),
            (f"ATR {cfg['atr']['period']}", pr.fmt_num(lv.get("ATR")), HELP["atr"]),
            ("W / ATR", pr.fmt_num(ratio), f"{HELP['w_atr']} Норма: {lo:g}–{hi:g}.", tone),
        ]
    )


def trade_marks(trades: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    """Markers and stop/take segments. Rows may lack fields (live buffer, old journals)."""
    marks: list[dict] = []
    segments: list[dict] = []
    for t in trades.to_dict("records"):
        long = t.get("side") != "short"
        near, far = ("belowBar", "aboveBar") if long else ("aboveBar", "belowBar")
        up, down = ("arrowUp", "arrowDown") if long else ("arrowDown", "arrowUp")
        for field, pos, color, shape, text in (
            ("impulse_ts", near, C["imp"], "circle", "IMP"),
            ("signal_ts", near, C["sig"], "square", "SIG"),
            ("entry_ts", near, "#ffffff", up, "IN"),
            ("exit_ts", far, "#ffffff", down, "OUT"),
        ):
            if pd.notna(t.get(field)) and str(t.get(field)):
                marks.append({"ts": t[field], "position": pos, "color": color, "shape": shape, "text": text})
        if pd.notna(t.get("entry_ts")) and pd.notna(t.get("exit_ts")):
            for level in ("stop", "take"):
                if pd.notna(t.get(f"{level}_price")):
                    segments.append(
                        {"from": t["entry_ts"], "to": t["exit_ts"], "price": float(t[f"{level}_price"]), "kind": level}
                    )
    return marks, segments


def _line(data: list[dict], color: str, *, width: int = 1, style: int = _SOLID, label: str = "") -> dict:
    return {
        "type": "Line",
        "data": data,
        "options": {
            "color": color,
            "lineWidth": width,
            "lineStyle": style,
            "title": label,
            "lastValueVisible": bool(label),
            "priceLineVisible": False,
            "crosshairMarkerVisible": False,
        },
    }


def session_chart(
    cfg: dict,
    symbol: str,
    day_bars: pd.DataFrame,
    levels: dict,
    *,
    key: str,
    marks: list[dict] = (),
    segments: list[dict] = (),
    height: int = 560,
) -> None:
    from lightweight_charts_v5 import lightweight_charts_v5_component

    df = day_bars
    step = pd.Timedelta(minutes=int(cfg["session"]["bar_minutes"]))
    first, last = df.index[0], df.index[-1]

    def snap(ts: Any) -> pd.Timestamp:
        # Fills are stamped on 1m bars; off-grid times would add phantom columns.
        t = pd.Timestamp(ts)
        t = t.tz_localize(ET) if t.tzinfo is None else t.tz_convert(ET)
        return min(max(t.floor(step), first), last)

    def span(a: pd.Timestamp, b: pd.Timestamp, price: float) -> list[dict]:
        idx = df.index[(df.index >= a) & (df.index <= b)]
        if len(idx) == 1 and len(df) > 1:
            i = min(df.index.get_loc(idx[0]), len(df) - 2)
            idx = df.index[i : i + 2]
        return [{"time": _t(ts), "value": price} for ts in idx]

    tick = float(cfg["instruments"].get(symbol, {}).get("tick_size", 0.01))
    candle = {
        "type": "Candlestick",
        "data": [
            {"time": _t(ts), "open": float(o), "high": float(h), "low": float(lo), "close": float(c)}
            for ts, o, h, lo, c in zip(df.index, df["open"], df["high"], df["low"], df["close"], strict=True)
        ],
        "options": {
            "upColor": GREEN,
            "downColor": RED,
            "wickUpColor": GREEN,
            "wickDownColor": RED,
            "borderVisible": False,
            "priceFormat": {"type": "price", "precision": 2, "minMove": tick},
        },
        "markers": [
            {"time": _t(snap(m["ts"])), **{k: m[k] for k in ("position", "color", "shape", "text")}}
            for m in sorted(marks, key=lambda m: snap(m["ts"]))
        ],
    }
    series = [candle]

    if "W" in levels:
        off = float(cfg["pullback"]["touch_offset_w"]) * levels["W"]
        candle["rectangles"] = [
            {
                "startTime": _t(first),
                "endTime": _t(last),
                "startPrice": levels[k] + off,
                "endPrice": levels[k] - off,
                "fillColor": color,
                "borderColor": color,
                "borderWidth": 0.01,
                "opacity": 0.1,
            }
            for k, color in (("ORH", C["orh"]), ("ORL", C["orl"]))
        ]
        for k, color, style in (("ORH", C["orh"], _SOLID), ("Mid", C["mid"], _DASHED), ("ORL", C["orl"], _SOLID)):
            series.append(_line(span(first, last, levels[k]), color, style=style, label=k))

    vwap = session_vwap(df, cfg).reindex(df.index)
    lines = [(vwap, C["vwap"], 2)]
    eth = load(cfg, symbol, "5m_eth")
    if not eth.empty:
        for name in ("fast", "slow"):
            ema = ema_series(eth, int(cfg["ema_filter"][name])).reindex(df.index, method="ffill")
            lines.append((ema, C[f"ema_{name}"], 1))
    for values, color, width in lines:
        data = [{"time": _t(ts), "value": float(v)} for ts, v in values.items() if pd.notna(v)]
        if data:
            series.append(_line(data, color, width=width))

    for s in segments:
        series.append(
            _line(span(snap(s["from"]), snap(s["to"]), s["price"]), C[s["kind"]], width=2, label=s["kind"].upper())
        )

    volume = {
        "type": "Histogram",
        "data": [
            {"time": _t(ts), "value": float(v), "color": f"{GREEN if c >= o else RED}80"}
            for ts, v, o, c in zip(df.index, df["volume"], df["open"], df["close"], strict=True)
        ],
        "options": {"priceFormat": {"type": "volume"}, "priceLineVisible": False},
    }
    grid = {"color": "#15181d"}
    vol_h = round(height * 0.2)
    lightweight_charts_v5_component(
        name=key,
        key=key,
        height=height,
        zoom_level=10_000,  # above bar count: fit the whole session
        fonts=["IBM Plex Mono"],
        charts=[
            {
                "height": height - vol_h,
                "series": series,
                "chart": {
                    "layout": {
                        "background": {"color": "#0a0b0d"},
                        "textColor": "#9aa1ac",
                        "fontFamily": "IBM Plex Mono, Consolas, monospace",
                        "fontSize": 11,
                        "panes": {"separatorColor": "#262a31", "enableResize": False},
                    },
                    "grid": {"vertLines": grid, "horzLines": grid},
                    "timeScale": {"timeVisible": True, "secondsVisible": False},
                    "crosshair": {"mode": 0},
                    "priceScaleBorderColor": "#262a31",
                    "timeScaleBorderColor": "#262a31",
                },
            },
            {"height": vol_h, "series": [volume]},
        ],
    )
    _legend(cfg, bool(segments))


def _legend(cfg: dict, with_trade: bool) -> None:
    ema = cfg["ema_filter"]
    items = [
        ("VWAP", C["vwap"], ""),
        (f"EMA {ema['fast']}", C["ema_fast"], ""),
        (f"EMA {ema['slow']}", C["ema_slow"], ""),
        ("ORH", C["orh"], ""),
        ("ORL", C["orl"], ""),
        ("Mid", C["mid"], "dash"),
        (f"Зона отката ±{float(cfg['pullback']['touch_offset_w']):g}W", C["orh"], "zone"),
    ]
    if with_trade:
        items += [("Стоп", C["stop"], ""), ("Тейк", C["take"], "")]
    html = ""
    for name, color, cls in items:
        css = f"background:{color}" if cls == "zone" else f"border-color:{color}"
        html += f'<span><s class="{cls}" style="{css}"></s>{escape(name)}</span>'
    st.html(f'<div class="t-legend">{html}<span>Время: Нью-Йорк</span></div>')


# --- statistics -------------------------------------------------------------


def _themed(chart: alt.Chart) -> alt.Chart:
    font = "IBM Plex Sans"
    return (
        chart.configure(background="#0a0b0d", font=font)
        .configure_view(stroke="#262a31")
        .configure_axis(
            gridColor="#15181d", domainColor="#262a31", tickColor="#262a31",
            labelColor="#9aa1ac", titleColor="#9aa1ac", titleFontWeight="normal",
            labelFont="IBM Plex Mono", labelFontSize=11, titleFontSize=12,
        )
    )


def r_curve_chart(curve: pd.DataFrame) -> None:
    x = alt.X("n:Q", title=None, axis=alt.Axis(tickMinStep=1, format="d"), scale=alt.Scale(nice=False))
    tip = [
        alt.Tooltip("n:Q", title="Сделка №"),
        alt.Tooltip("date:N", title="Дата"),
        alt.Tooltip("symbol:N", title="Инструмент"),
        alt.Tooltip("r:Q", title="Результат, R", format="+.2f"),
        alt.Tooltip("cum_r:Q", title="Накоплено, R", format="+.2f"),
        alt.Tooltip("drawdown:Q", title="Просадка, R", format=".2f"),
    ]
    start = pd.DataFrame([{"n": 0, "r": 0.0, "cum_r": 0.0, "drawdown": 0.0, "symbol": "", "date": "старт"}])
    base = alt.Chart(pd.concat([start, curve], ignore_index=True)).encode(x=x, tooltip=tip)
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#5a616c", strokeDash=[4, 3]).encode(y="y:Q")
    hover = alt.selection_point(on="pointerover", nearest=True, fields=["n"], empty=False)
    dots = base.mark_circle(size=60, color="#f59e0b").encode(
        y="cum_r:Q", opacity=alt.condition(hover, alt.value(1), alt.value(0))
    ).add_params(hover)
    top = (zero + base.mark_line(color="#f59e0b", strokeWidth=2).encode(y=alt.Y("cum_r:Q", title="Накоплено, R")) + dots)
    bottom = base.mark_area(color=RED, opacity=0.45, line={"color": RED}).encode(
        y=alt.Y("drawdown:Q", title="Просадка, R"), x=x.title("Номер сделки по времени выхода")
    )
    chart = alt.vconcat(top.properties(height=260, width="container"), bottom.properties(height=100, width="container"))
    st.altair_chart(_themed(chart.resolve_scale(x="shared")), use_container_width=True, theme=None)


def r_histogram(curve: pd.DataFrame) -> None:
    chart = (
        alt.Chart(curve)
        .mark_bar(binSpacing=1)
        .encode(
            x=alt.X("r:Q", bin=alt.Bin(step=0.25), title="Результат сделки, R"),
            y=alt.Y("count()", title="Сделок", axis=alt.Axis(tickMinStep=1, format="d")),
            color=alt.condition("datum.r > 0", alt.value(GREEN), alt.value(RED)),
            tooltip=[alt.Tooltip("r:Q", bin=alt.Bin(step=0.25), title="R"), alt.Tooltip("count()", title="Сделок")],
        )
        .properties(height=378)
    )
    st.altair_chart(_themed(chart), use_container_width=True, theme=None)
