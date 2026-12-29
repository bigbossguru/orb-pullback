import inspect
from datetime import date, datetime, timezone

import pandas as pd

from orb_pullback.dashboard.app import _atr_filter_text, _chart_payload, main
from orb_pullback.dashboard.chart_theme import candlestick_series_options, chart_layout, volume_color
from orb_pullback.dashboard.formatters import (
    live_chart_caption,
    pick_live_chart_day,
    review_row,
    summarize_order,
    summarize_position,
)
from orb_pullback.dashboard.funnel_viz import funnel_donuts_html, normalize_funnel_stages
from orb_pullback.dashboard.theme import TOKENS, inject_css
from orb_pullback.indicators.or_levels import OpeningRange


def test_tokens_match_spec():
    assert TOKENS["bg"] == "#0b0d10"
    assert TOKENS["panel"] == "#0e1116"
    assert TOKENS["border"] == "#1e242c"
    assert TOKENS["text"] == "#e6edf3"
    assert TOKENS["muted"] == "#6e7681"
    assert TOKENS["up"] == "#3dd68c"
    assert TOKENS["down"] == "#f85149"
    assert TOKENS["accent"] == "#f0b429"


def test_inject_css_contains_bg_and_hides_toolbar_noise():
    css = inject_css()
    assert TOKENS["bg"] in css
    assert "stApp" in css


def test_normalize_funnel_stages_from_mnq_shape():
    raw = {
        "funnel": {
            "days": 50,
            "days_after_filter": 7,
            "impulses": 2,
            "signals": 0,
            "orders": 0,
            "trades": 0,
        }
    }
    stages = normalize_funnel_stages(raw)
    assert [s.label for s in stages] == ["Days", "OR pass", "Impulse", "Setup", "Trades"]
    assert stages[0].count == 50
    assert stages[0].share_of_base == 1.0
    assert stages[1].count == 7
    assert abs(stages[1].share_of_base - 7 / 50) < 1e-9
    assert stages[1].drop == 43  # 50 - 7
    assert stages[1].step_pct == 7 / 50


def test_chart_layout_is_dark():
    layout = chart_layout(480)
    assert layout["height"] == 480
    assert layout["layout"]["background"]["color"] == TOKENS["bg"]
    assert layout["layout"]["textColor"] == TOKENS["muted2"]


def test_candlestick_colors_match_tokens():
    opts = candlestick_series_options()
    assert opts["upColor"] == TOKENS["up"]
    assert opts["downColor"] == TOKENS["down"]


def test_funnel_donuts_html_contains_svg_and_width():
    stages = normalize_funnel_stages({"days": 10, "days_after_filter": 5, "impulses": 2, "signals": 1, "trades": 1})
    html = funnel_donuts_html(stages, width_px=280)
    assert "280px" in html
    assert "<svg" in html
    assert "OR pass" in html
    assert "Trades" in html


def test_summarize_order_none():
    assert summarize_order(None) == "none · waiting impulse"


def test_summarize_order_with_side():
    text = summarize_order({"side": "long", "status": "working", "limit": 21450.0})
    assert "long" in text.lower()
    assert "working" in text.lower()
    assert "L21450.0" in text


def test_summarize_order_entry_stop_and_stop():
    text = summarize_order({"side": "long", "entry_stop": 21450.25, "stop": 21410.0})
    assert text == "long · open · E21450.25 · S21410.0"


def test_summarize_order_in_position_when_no_order():
    assert summarize_order(None, in_position=True) == "none · in position"
    assert summarize_order({}, in_position=True) == "none · in position"
    text = summarize_order(
        {"side": "short", "status": "working", "entry_stop": 100.0, "stop": 110.0},
        in_position=True,
    )
    assert text == "short · working · E100.0 · S110.0"


def test_pick_live_chart_day_prefers_session_and_labels_fallback():
    session = date(2026, 12, 29)
    older = date(2026, 12, 26)
    plotted, fallback = pick_live_chart_day(session, [older, session])
    assert (plotted, fallback) == (session, False)
    assert live_chart_caption(plotted, session, fallback=fallback) == "Chart 2026-12-29"

    plotted, fallback = pick_live_chart_day(session, [older])
    assert (plotted, fallback) == (older, True)
    caption = live_chart_caption(plotted, session, fallback=fallback)
    assert caption == "Chart 2026-12-26 — fallback, not the live session day (2026-12-29)"

    plotted, fallback = pick_live_chart_day(None, [older])
    assert (plotted, fallback) == (older, True)
    assert "session date missing" in live_chart_caption(plotted, None, fallback=fallback)

    assert pick_live_chart_day(session, []) == (None, False)


def test_summarize_position_flat_and_side():
    assert summarize_position(None) == "FLAT"
    assert summarize_position({"side": "short"}) == "SHORT"


def test_review_row_reject():
    row = review_row({
        "kind": "reject",
        "date": "2026-11-17",
        "side": "",
        "detail": "signal:stop_too_wide {}",
    })
    assert row["date"] == "2026-11-17"
    assert row["side_kind"] == "none"
    assert row["side_label"] == "—"
    assert "stop_too_wide" in row["note"]
    assert row["exit_text"] == "reject"


def test_chart_payload_uses_dark_pascal_series():
    idx = pd.DatetimeIndex([datetime(2026, 1, 2, 14, 30, tzinfo=timezone.utc)])
    bars = pd.DataFrame(
        {"open": [1.0], "high": [2.0], "low": [0.5], "close": [1.5], "volume": [10.0]},
        index=idx,
    )
    vwap = pd.Series([1.2], index=idx)
    levels = OpeningRange(orh=4.0, orl=1.0, width=3.0, mid=2.5, volume=30.0)
    payload = _chart_payload(bars, vwap, levels, markers=[], stop=0.8, take=3.0)
    charts = payload["charts"]
    assert charts[0]["chart"]["layout"]["background"]["color"] == TOKENS["bg"]
    assert charts[1]["chart"]["height"] == 120
    candle = charts[0]["series"][0]
    assert candle["type"] == "Candlestick"
    assert candle["options"] == candlestick_series_options()
    line_types = {s["type"] for s in charts[0]["series"][1:]}
    assert line_types == {"Line"}
    colors = {s["options"]["color"] for s in charts[0]["series"][1:]}
    assert TOKENS["blue"] in colors
    assert TOKENS["muted"] in colors
    assert TOKENS["accent"] in colors
    assert TOKENS["down"] in colors
    assert TOKENS["up"] in colors
    assert TOKENS["vwap"] in colors
    hist = charts[1]["series"][0]
    assert hist["type"] == "Histogram"
    assert hist["data"][0]["color"] == volume_color()


def test_main_opens_live_first_with_dark_css():
    src = inspect.getsource(main)
    assert '["Live", "History", "Forward", "Params", "Review"]' in src
    assert "inject_css()" in src
    assert 'initial_sidebar_state="collapsed"' in src
    live = src.split("with tab_live:", 1)[1]
    assert live.index("_live_tab") < live.index("with tab_hist:")


def test_atr_filter_text_missing_and_values():
    assert _atr_filter_text(None) == "—"
    assert _atr_filter_text({}) == "—"
    assert _atr_filter_text({"atr": 12.5, "day_filter_passed": True}) == "12.50 / pass"
    assert _atr_filter_text({"atr": None, "day_filter_passed": False}) == "— / fail"


def test_review_row_long_r():
    row = review_row({"date": "2026-11-18", "side": "long", "r_multiple": 1.5, "exit_reason": "target"})
    assert row["side_kind"] == "long"
    assert row["side_label"] == "LONG"
    assert row["r_text"] == "+1.50R"
    assert row["exit_text"] == "target"
