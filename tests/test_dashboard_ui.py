import inspect
import json
from datetime import date, datetime, timezone

import pandas as pd

from orb_pullback.config import rules_lock_fields
from orb_pullback.dashboard.app import (
    _atr_filter_text,
    _chart_payload,
    _params_tab,
    _review_tab,
    _rules_locked,
    _stats_block,
    main,
    params_tab_html,
    review_rows_html,
    stats_display,
)
from orb_pullback.dashboard.chart_theme import (
    candlestick_series_options,
    chart_layout,
    chart_pane,
    volume_color,
)
from orb_pullback.dashboard.formatters import (
    live_chart_caption,
    pick_live_chart_day,
    review_row,
    select_session_day_annotation,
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
    assert "stToolbar" in css
    assert "#MainMenu" in css
    assert "stHeader" in css
    assert "height: 0" in css
    assert "IBM Plex Sans" in css
    assert "orb-kpi-grid" in css
    assert "stVerticalBlock" in css
    assert "tab-highlight" in css
    assert "orb-review-note" in css
    assert "orb-section-title" in css
    assert "orb-tip" in css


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
    assert "height" not in layout
    assert layout["layout"]["background"]["type"] == "solid"
    assert layout["layout"]["background"]["color"] == TOKENS["bg"]
    assert layout["layout"]["textColor"] == TOKENS["muted2"]
    assert layout["localization"]["locale"] == "en-US"
    pane = chart_pane(480, [])
    assert pane["height"] == 480
    assert "height" not in pane["chart"]


def test_chart_time_et_encodes_ny_wall_clock_as_utc():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from orb_pullback.dashboard.chart_theme import chart_time_et

    et = ZoneInfo("America/New_York")
    # Winter EST: 09:30 ET == 14:30 UTC real instant, but axis must show 09:30.
    winter = datetime(2026, 1, 2, 9, 30, tzinfo=et)
    assert chart_time_et(winter) == int(datetime(2026, 1, 2, 9, 30, tzinfo=timezone.utc).timestamp())
    # Same instant given as UTC must still encode ET wall 09:30.
    assert chart_time_et(datetime(2026, 1, 2, 14, 30, tzinfo=timezone.utc)) == chart_time_et(winter)
    # Summer EDT: 09:30 ET.
    summer = datetime(2026, 7, 2, 9, 30, tzinfo=et)
    assert chart_time_et(summer) == int(datetime(2026, 7, 2, 9, 30, tzinfo=timezone.utc).timestamp())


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


def test_format_last_bar_compacts_iso():
    from orb_pullback.dashboard.formatters import format_last_bar

    assert format_last_bar("2026-12-29T15:55:00-05:00") == "15:55"
    assert format_last_bar("—") == "—"
    assert format_last_bar(None) == "—"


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
    assert charts[0]["chart"]["layout"]["background"]["type"] == "solid"
    assert charts[0]["height"] == 480
    assert charts[1]["height"] == 120
    assert "height" not in charts[0]["chart"]
    assert "height" not in charts[1]["chart"]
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
    # 14:30 UTC on 2026-01-02 == 09:30 ET; LWC axis must receive 09:30-as-UTC.
    from orb_pullback.dashboard.chart_theme import chart_time_et

    assert candle["data"][0]["time"] == chart_time_et(idx[0])
    assert candle["data"][0]["time"] == int(datetime(2026, 1, 2, 9, 30, tzinfo=timezone.utc).timestamp())


def test_main_opens_live_first_with_dark_css():
    src = inspect.getsource(main)
    assert '["Live", "Backtest", "Params"]' in src
    assert "History" not in src.split("st.tabs", 1)[1].split(")", 1)[0]
    assert "inject_css()" in src
    assert 'initial_sidebar_state="collapsed"' in src
    live = src.split("with tab_live:", 1)[1]
    assert live.index("_live_tab") < live.index("with tab_backtest:")
    assert "_backtest_tab" in live


def test_atr_filter_text_missing_and_values():
    assert _atr_filter_text(None) == "—"
    assert _atr_filter_text({}) == "—"
    assert _atr_filter_text({"atr": 12.5, "day_filter_passed": True}) == "12.50 / pass"
    assert _atr_filter_text({"atr": None, "day_filter_passed": False}) == "— / fail"


def test_atr_tile_prefers_session_day_annotation_over_chart_day():
    session = date(2026, 12, 29)
    chart = date(2026, 12, 26)
    store = {
        ("live", session): {"atr": 22.5, "day_filter_passed": True},
        ("history", chart): {"atr": 9.0, "day_filter_passed": False},
        ("forward", chart): {"atr": 8.0, "day_filter_passed": True},
    }
    asked: list[tuple[str, date]] = []

    def loader(sample: str, day: date):
        asked.append((sample, day))
        return store.get((sample, day))

    ann = select_session_day_annotation(session, loader)
    assert _atr_filter_text(ann) == "22.50 / pass"
    assert asked == [("live", session)]

    asked.clear()
    store.pop(("live", session))
    store[("forward", session)] = {"atr": 15.0, "day_filter_passed": False}
    store[("history", session)] = {"atr": 3.0, "day_filter_passed": True}
    ann = select_session_day_annotation(session, loader)
    assert _atr_filter_text(ann) == "15.00 / fail"
    assert [sample for sample, _ in asked] == ["live", "forward"]
    assert all(day == session for _, day in asked)

    assert select_session_day_annotation(None, loader) is None
    assert _atr_filter_text(select_session_day_annotation(date(2026, 1, 1), lambda _s, _d: None)) == "—"


def _params_cfg() -> dict:
    return {
        "primary_instrument": "MNQ",
        "instruments": {"MNQ": {"point_value": 2.0}, "MES": {"point_value": 5.0}},
        "costs": {"slippage_ticks": 1, "commission_per_contract_per_side": 1.0},
        "or_filter": {
            "enabled": True,
            "w_atr_min": 0.15,
            "w_atr_max": 0.5,
            "require_volume_vs_avg": False,
        },
        "impulse": {
            "require_body_shape": True,
            "body_to_range_min": 0.5,
            "close_location_min": 0.75,
            "require_volume": True,
            "volume_vs_avg_min": 0,
            "require_vwap_slope": True,
            "vwap_lookback_bars": 3,
        },
        "pullback": {
            "window_bars": 6,
            "require_touch": True,
            "touch_offset_w": 0.25,
            "require_close_vs_mid": True,
            "require_volume_less": True,
            "require_max_stop": True,
            "max_stop_distance_w": 0.75,
            "order_active_bars": 2,
        },
        "avg_volume": {"lookback_sessions": 14},
        "limits": {"max_trades_per_day": 2, "stop_after_winning_day": True},
        "targets": {"reward_risk": 2.0},
        "session": {
            "rth_start": "09:30",
            "last_impulse_bar_open": "11:15",
            "last_signal_bar_open": "11:20",
            "flatten_bar_open": "15:55",
            "post_session_recalc_after": "16:20",
            "last_entry_bar_open": "11:25",
            "order_cancel_time": "11:30",
        },
        "verdict": {
            "min_forward_trades_mnq": 200,
            "min_expectancy_r": 0.15,
            "min_profit_factor": 1.2,
            "max_drawdown_r": 15.0,
            "bootstrap_samples": 10000,
            "bootstrap_seed": 42,
            "bootstrap_ci": 0.95,
        },
        "data": {"history_start": "2024-01-02"},
    }


def test_params_tab_html_tiles_timeline_and_lock_badge():
    cfg = _params_cfg()
    locked = params_tab_html(cfg, digest="abcdef1234567890", locked_ok=True)
    assert "abcdef12" in locked
    assert 'class="orb-up">locked</span>' in locked
    assert "unlocked" not in locked
    assert "locked" in locked  # header label
    assert locked.count("orb-panel") >= 4
    assert "orb-section-label" in locked
    assert "orb-tile-grid" in locked
    assert "orb-mono" in locked
    assert "Фильтры" in locked
    for label in (
        "Slippage",
        "Commission",
        "Point value",
        "MNQ",
        "OR width / ATR",
        "OR volume ≥ avg",
        "Impulse body/close",
        "Touch ORH/ORL",
        "Reward / risk",
        "Stop after winning day",
    ):
        assert label in locked
    assert "OR volume ≥ avg" in locked and "off" in locked  # require_volume_vs_avg False
    assert ">1<" in locked or ">1</" in locked
    assert "0.15" in locked and "0.5" in locked
    assert "0.25" in locked
    timeline = locked.split("Сессия", 1)[1].split("Вердикт", 1)[0]
    for stamp in ("09:30", "11:15", "11:20", "15:55", "16:20"):
        assert stamp in timeline
    assert "11:25" not in timeline
    assert "11:30" not in timeline
    assert "Last entry" not in timeline
    assert "Cancel" not in timeline
    order = ("RTH", "Last impulse", "Last signal", "Flatten", "Recalc")
    positions = [timeline.find(label) for label in order]
    assert positions == sorted(positions)
    assert all(pos >= 0 for pos in positions)
    for label in ("Min trades", "Min expectancy", "Min profit factor", "Max drawdown", "History start"):
        assert label in locked
    assert "2024-01-02" in locked
    assert "200" in locked and "1.2" in locked and "0.95" in locked
    assert '"costs"' not in locked

    open_lock = params_tab_html(cfg, digest="abcdef1234567890", locked_ok=False)
    assert 'class="orb-down">unlocked / mismatch</span>' in open_lock

    cfg["session"].pop("last_impulse_bar_open")
    cfg["session"]["last_signal_bar_open"] = ""
    missing = params_tab_html(cfg, digest="abcdef1234567890", locked_ok=True)
    missing_timeline = missing.split("Сессия", 1)[1].split("Вердикт", 1)[0]
    missing_pos = [missing_timeline.find(label) for label in order]
    assert missing_pos == sorted(missing_pos)
    assert all(pos >= 0 for pos in missing_pos)
    impulse = missing_timeline.split("Last impulse", 1)[1].split("Last signal", 1)[0]
    signal = missing_timeline.split("Last signal", 1)[1].split("Flatten", 1)[0]
    assert "—" in impulse
    assert "11:15" not in impulse
    assert "—" in signal
    assert "11:20" not in signal
    assert "Last entry" not in missing_timeline
    assert "Cancel" not in missing_timeline


def test_rules_locked_reads_state_file(tmp_path, monkeypatch):
    monkeypatch.setattr("orb_pullback.dashboard.app._state_dir", lambda: tmp_path)
    monkeypatch.setenv("ORB_STATE_DIR", str(tmp_path))
    lock = rules_lock_fields()
    digest = lock["config_hash"]
    assert _rules_locked(digest) is False
    (tmp_path / "rules_lock.json").write_text(json.dumps(lock), encoding="utf-8")
    assert _rules_locked(digest) is True
    assert _rules_locked("other") is False
    stale = {**lock, "calendar_hash_through_lock": "stale"}
    (tmp_path / "rules_lock.json").write_text(json.dumps(stale), encoding="utf-8")
    assert _rules_locked(digest) is False


def test_params_tab_replaces_config_json():
    params = inspect.getsource(main).split("with tab_params:", 1)[1]
    assert "_params_tab(cfg)" in params
    assert "st.json" not in params
    src = inspect.getsource(_params_tab)
    assert "config_hash" in src
    assert "_rules_locked" in src or "rules_lock" in src
    assert "Explore" in src or "explore" in src
    assert "Lock" in src
    assert "st.json" not in src
    assert "params_tab_html" in src


def test_review_row_long_r():
    row = review_row({"date": "2026-11-18", "side": "long", "r_multiple": 1.5, "exit_reason": "target"})
    assert row["side_kind"] == "long"
    assert row["side_label"] == "LONG"
    assert row["r_text"] == "+1.50R"
    assert row["exit_text"] == "target"


def test_review_rows_html_cards():
    html_out = review_rows_html([
        {
            "date": "2026-11-18",
            "side": "long",
            "r_multiple": 1.5,
            "detail": "target hit <b>",
            "exit_reason": "target",
        },
        {
            "date": "2026-11-19",
            "side": "short",
            "r": -0.5,
            "note": "stopped",
            "kind": "trade",
        },
        {
            "kind": "reject",
            "date": "2026-11-17",
            "side": "",
            "detail": "signal:stop_too_wide",
        },
    ])
    assert html_out.count("orb-review-card") == 3
    assert "2026-11-18" in html_out
    assert "orb-up" in html_out
    assert TOKENS["up"] in html_out  # side chip tone
    assert "LONG" in html_out
    assert "+1.50R" in html_out
    assert "target hit &lt;b&gt;" in html_out
    assert "<b>" not in html_out
    assert "target" in html_out
    assert "orb-review-note" in html_out
    short = html_out.split("2026-11-19", 1)[1].split("2026-11-17", 1)[0]
    assert "orb-down" in short
    assert TOKENS["down"] in short
    assert "SHORT" in short
    assert "-0.50R" in short
    assert "stopped" in short
    reject = html_out.split("2026-11-17", 1)[1]
    assert 'class="orb-muted"' in reject
    assert "—" in reject
    assert "stop_too_wide" in reject
    assert "reject" in reject
    assert review_rows_html([]) == ""


def test_non_mnq_forward_does_not_claim_empty_sample():
    for instrument in ("MES", "MYM"):
        for has_metrics in (True, False):
            plan = stats_display("forward", instrument, has_metrics=has_metrics, volume_halt=False)
            assert plan.show_mnq_only_note is True
            assert plan.claim_empty_sample is False
            assert plan.show_metric_cards is has_metrics
            assert plan.verdict_action == "suppress"
    mnq_empty = stats_display("forward", "MNQ", has_metrics=False, volume_halt=False)
    assert mnq_empty.show_mnq_only_note is False
    assert mnq_empty.claim_empty_sample is True
    assert mnq_empty.verdict_action == "suppress"
    history_empty = stats_display("history", "MES", has_metrics=False, volume_halt=False)
    assert history_empty.claim_empty_sample is True
    history = stats_display("history", "MES", has_metrics=True, volume_halt=False)
    assert history.claim_empty_sample is False
    assert history.show_metric_cards is True
    assert history.verdict_action == "history_disclaimer"
    assert history.show_mnq_only_note is False


def test_volume_halt_suppresses_pass_verdict():
    halted = stats_display("forward", "MNQ", has_metrics=True, volume_halt=True)
    assert halted.verdict_action == "suppress"
    assert halted.show_metric_cards is True
    assert halted.claim_empty_sample is False
    assert halted.show_mnq_only_note is False
    clear = stats_display("forward", "MNQ", has_metrics=True, volume_halt=False)
    assert clear.verdict_action == "call"
    assert stats_display("forward", "MNQ", has_metrics=False, volume_halt=True).verdict_action == "suppress"
    # History disclaimer is not a pass/fail verdict(); halt does not turn it into one.
    halted_history = stats_display("history", "MNQ", has_metrics=True, volume_halt=True)
    assert halted_history.verdict_action == "history_disclaimer"


def test_stats_block_keeps_funnel_in_right_column_even_without_trades():
    """Design: funnel ~280px beside equity; empty sample must not drop it full-left alone."""
    src = inspect.getsource(_stats_block)
    assert "st.columns([3, 1])" in src
    # Must not have a funnel-only branch that skips the side-by-side columns.
    assert "Avoid empty 3:1 column" not in src
    assert "orb-funnel-slot" in src


def test_theme_pins_funnel_slot_to_right():
    from orb_pullback.dashboard.theme import inject_css

    css = inject_css()
    assert ".orb-funnel-slot" in css
    assert "justify-content: flex-end" in css


def test_stats_block_gates_empty_sample_and_verdict():
    src = inspect.getsource(_stats_block)
    assert "metrics, trades = None, []" not in src
    assert "stats_display(" in src
    assert src.index("claim_empty_sample") < src.index("Нет сделок в этой выборке")
    assert "VOLUME HALT" in src
    assert "DD_WARN_10R" in src
    assert "funnel_donuts_html" in src
    assert "Официальный вердикт — только MNQ (§9)." in src
    assert "_metrics_from_csv(path)" in src
    assert "Выборка" in src
    assert 'verdict_action == "call"' in src
    assert "verdict(metrics, cfg)" in src
    assert "Кривая R и воронка" in src


def test_review_lives_under_backtest_expander():
    from orb_pullback.dashboard.app import _backtest_tab

    src = inspect.getsource(_backtest_tab)
    assert "Ручная проверка" in src
    assert "_review_tab()" in src
    assert "st.radio" in src
    assert "Forward" in src
    main_src = inspect.getsource(main)
    assert "tab_review" not in main_src
    assert "_backtest_tab" in main_src


def _capture_day_view(monkeypatch, sample: str) -> list[dict]:
    """Markers _day_view draws when only the history sample has trades for the day."""
    from orb_pullback.dashboard import app
    from orb_pullback.report.artifacts import annotations_dir
    from tests.conftest import full_flat_session

    day = date(2024, 6, 11)
    folder = annotations_dir("MNQ", "history")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day.isoformat()}.json").write_text(
        json.dumps(
            {
                "trades": [
                    {
                        "side": "long",
                        "entry_time": "2024-06-11T10:15:00-04:00",
                        "exit_time": "2024-06-11T10:30:00-04:00",
                        "exit_reason": "take",
                        "stop": 19990.0,
                        "take": 20020.0,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    charts: list = []
    monkeypatch.setattr(app, "load_session", lambda *a: full_flat_session(day))
    monkeypatch.setattr(app, "lightweight_charts_v5_component", lambda **k: charts.extend(k["charts"]))
    app._day_view("MNQ", sample, day)
    return charts[0]["series"][0]["markers"]


def test_forward_and_live_charts_do_not_borrow_history_trades(monkeypatch):
    assert _capture_day_view(monkeypatch, "forward") == []
    assert _capture_day_view(monkeypatch, "live") == []
    assert [m["text"] for m in _capture_day_view(monkeypatch, "history")] == ["IN", "take"]


def _params_script():
    from orb_pullback.config import load_config
    from orb_pullback.dashboard.app import _params_tab

    _params_tab(load_config(source="locked"))


def _app_test(script, *args):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(script, args=args, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


def _by_label(elements, label: str):
    return next(e for e in elements if e.label == label)


def test_lock_button_locks_unsaved_form_values_and_shows_diff():
    from orb_pullback.config import load_config

    at = _app_test(_params_script)
    _by_label(at.number_input, "reward_risk").set_value(3.0).run()
    diff = " ".join(str(w.value) for w in at.warning)
    assert "targets.reward_risk" in diff and "3.0" in diff

    _by_label(at.checkbox, "Понимаю: это обнуляет forward-выборку").check().run()
    _by_label(at.button, "Lock & reset forward").click().run()

    assert not at.exception, at.exception
    assert load_config(source="locked")["targets"]["reward_risk"] == 3.0
    assert load_config(source="runtime")["targets"]["reward_risk"] == 3.0


def test_lock_button_reports_invalid_form_values():
    from orb_pullback.config import locked_config_path

    at = _app_test(_params_script)
    _by_label(at.number_input, "w_atr_min").set_value(0.9).run()
    _by_label(at.checkbox, "Понимаю: это обнуляет forward-выборку").check().run()
    _by_label(at.button, "Lock & reset forward").click().run()

    assert not at.exception, at.exception
    assert "w_atr_min" in " ".join(str(e.value) for e in at.error)
    assert not locked_config_path().exists()


def test_params_tab_shows_explore_results_separately():
    from orb_pullback.report.artifacts import save_summary
    from orb_pullback.report.metrics import compute_metrics

    at = _app_test(_params_script)
    assert not [m for m in at.markdown if "Explore results" in m.value]

    save_summary(
        instrument="MNQ",
        sample="history_explore",
        metrics=compute_metrics([], samples=10, seed=1),
        funnel={"days": 3},
        frequency_note="",
        excluded_days=[],
        account_skip_rate=0.0,
        verdict_text="",
    )
    at = _app_test(_params_script)
    assert [m for m in at.markdown if "Explore results" in m.value]


def _stats_script(sample):
    from orb_pullback.dashboard.app import _stats_block

    _stats_block(sample, "MNQ")


def test_forward_view_surfaces_unrecoverable_days():
    from orb_pullback.report.artifacts import reports_dir

    reports_dir().mkdir(exist_ok=True)
    (reports_dir() / "unrecoverable_days.csv").write_text(
        "date,instrument,reason\n2024-06-11,MNQ,empty_reload\n2024-06-12,MES,empty_reload\n",
        encoding="utf-8",
    )

    at = _app_test(_stats_script, "forward")
    assert [e.label for e in at.expander if "Невосстановимые дни (1)" in e.label]
    assert list(at.dataframe[0].value["date"]) == ["2024-06-11"]

    at = _app_test(_stats_script, "history")
    assert not [e for e in at.expander if "Невосстановимые" in e.label]
