from orb_pullback.dashboard.chart_theme import candlestick_series_options, chart_layout
from orb_pullback.dashboard.formatters import review_row, summarize_order, summarize_position
from orb_pullback.dashboard.funnel_viz import funnel_donuts_html, normalize_funnel_stages
from orb_pullback.dashboard.theme import TOKENS, inject_css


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


def test_review_row_long_r():
    row = review_row({"date": "2026-11-18", "side": "long", "r_multiple": 1.5, "exit_reason": "target"})
    assert row["side_kind"] == "long"
    assert row["side_label"] == "LONG"
    assert row["r_text"] == "+1.50R"
    assert row["exit_text"] == "target"
