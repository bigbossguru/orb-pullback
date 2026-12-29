# Dashboard UI Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the Streamlit dashboard into a Live-first dark terminal UI per `docs/superpowers/specs/2026-12-29-dashboard-ui-design.md`, keeping display-only behavior (§8.1).

**Architecture:** Extract pure UI helpers under `src/orb_pullback/dashboard/` (theme tokens, funnel donuts, chart dark options, params/review formatters). Rewrite `app.py` shell: Live tab first, then History/Forward/Params/Review. Data loading and metrics stay as today; only presentation changes.

**Tech Stack:** Python 3.13, Streamlit, `streamlit-lightweight-charts-v5` (`lightweight_charts_v5`), pandas, pytest.

## Global Constraints

- Display only — dashboard must not re-decide strategy (§8.1).
- Chart engine: TradingView Lightweight Charts via existing `streamlit-lightweight-charts-v5`; series types PascalCase (`Candlestick`, `Histogram`, `Line`).
- Theme: dark tokens from spec (`#0b0d10`, `#0e1116`, `#1e242c`, `#e6edf3`, `#6e7681`, `#3dd68c`, `#f85149`, `#f0b429`).
- Funnel: vertical mini-donuts, column ~280px; no Plotly; no raw funnel JSON on main surface.
- Live tab is default / first tab; History & Forward secondary.
- No engine/backtest/live-service logic changes.
- Prefer Russian UI copy where the current dashboard already uses Russian; keep critical labels scannable (STATUS, PHASE, etc. may stay Latin as in mockups).

## File structure

| File | Responsibility |
|------|----------------|
| `src/orb_pullback/dashboard/theme.py` | Color tokens + Streamlit CSS string |
| `src/orb_pullback/dashboard/funnel_viz.py` | Normalize funnel dict → stages; SVG donut HTML |
| `src/orb_pullback/dashboard/chart_theme.py` | Dark chart layout / candle / volume color options |
| `src/orb_pullback/dashboard/formatters.py` | Human summaries for order/position; review row fields |
| `src/orb_pullback/dashboard/app.py` | Streamlit pages: Live, History, Forward, Params, Review |
| `tests/test_dashboard_ui.py` | Unit tests for pure helpers |

---

### Task 1: Theme tokens + CSS

**Files:**
- Create: `src/orb_pullback/dashboard/theme.py`
- Create: `tests/test_dashboard_ui.py`
- Modify: (none yet)

**Interfaces:**
- Produces: `TOKENS: dict[str, str]`, `inject_css() -> str` (full `<style>…</style>` block)

- [ ] **Step 1: Write the failing test**

```python
# tests/test_dashboard_ui.py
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_dashboard_ui.py::test_tokens_match_spec tests/test_dashboard_ui.py::test_inject_css_contains_bg_and_hides_toolbar_noise -v`  
Expected: FAIL (module not found)

- [ ] **Step 3: Write minimal implementation**

```python
# src/orb_pullback/dashboard/theme.py
"""Dark terminal tokens and Streamlit CSS for the dashboard."""

from __future__ import annotations

TOKENS: dict[str, str] = {
    "bg": "#0b0d10",
    "panel": "#0e1116",
    "border": "#1e242c",
    "text": "#e6edf3",
    "muted": "#6e7681",
    "muted2": "#8b949e",
    "up": "#3dd68c",
    "down": "#f85149",
    "accent": "#f0b429",
    "blue": "#3d8bfd",
    "vwap": "#E91E63",
}


def inject_css() -> str:
    t = TOKENS
    return f"""
<style>
  .stApp {{ background: {t["bg"]}; color: {t["text"]}; }}
  [data-testid="stHeader"] {{ background: {t["bg"]}; }}
  .block-container {{ padding-top: 1rem; max-width: 1400px; }}
  h1, h2, h3, p, label, .stMarkdown {{ color: {t["text"]}; }}
  div[data-testid="stMetricValue"] {{ font-family: ui-monospace, Consolas, monospace; }}
  div[data-testid="stMetricLabel"] {{ color: {t["muted"]}; letter-spacing: 0.06em; text-transform: uppercase; font-size: 0.7rem; }}
  .orb-panel {{ background: {t["panel"]}; border: 1px solid {t["border"]}; border-radius: 4px; padding: 12px 14px; }}
  .orb-muted {{ color: {t["muted"]}; }}
  .orb-up {{ color: {t["up"]}; }}
  .orb-down {{ color: {t["down"]}; }}
  .orb-accent {{ color: {t["accent"]}; }}
  [data-testid="stTabs"] button {{ color: {t["muted"]}; }}
</style>
"""
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_dashboard_ui.py::test_tokens_match_spec tests/test_dashboard_ui.py::test_inject_css_contains_bg_and_hides_toolbar_noise -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/orb_pullback/dashboard/theme.py tests/test_dashboard_ui.py
git commit -m "feat(dashboard): add dark terminal theme tokens and CSS"
```

---

### Task 2: Funnel stage model + SVG donuts

**Files:**
- Create: `src/orb_pullback/dashboard/funnel_viz.py`
- Modify: `tests/test_dashboard_ui.py`

**Interfaces:**
- Consumes: raw funnel dict from `funnel_*.json` (`funnel` key or flat)
- Produces:
  - `@dataclass FunnelStage: key, label, count, share_of_base, step_pct, drop`
  - `normalize_funnel_stages(raw: dict) -> list[FunnelStage]`
  - `funnel_donuts_html(stages: list[FunnelStage], *, width_px: int = 280) -> str`
  - Mapping (real keys → labels): `days`→Days, `days_after_filter`→OR pass, `impulses`→Impulse, `signals`→Setup, `trades`→Trades. Skip `orders` on main strip (or include between Setup and Trades only if count > 0 and spec later asks; default: omit for five-stage mockup alignment).

- [ ] **Step 1: Write the failing tests**

```python
from orb_pullback.dashboard.funnel_viz import normalize_funnel_stages, funnel_donuts_html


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


def test_funnel_donuts_html_contains_svg_and_width():
    stages = normalize_funnel_stages({"days": 10, "days_after_filter": 5, "impulses": 2, "signals": 1, "trades": 1})
    html = funnel_donuts_html(stages, width_px=280)
    assert "280px" in html
    assert "<svg" in html
    assert "OR pass" in html
    assert "Trades" in html
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_dashboard_ui.py::test_normalize_funnel_stages_from_mnq_shape tests/test_dashboard_ui.py::test_funnel_donuts_html_contains_svg_and_width -v`  
Expected: FAIL (import error)

- [ ] **Step 3: Write minimal implementation**

```python
# src/orb_pullback/dashboard/funnel_viz.py
from __future__ import annotations

from dataclasses import dataclass

from orb_pullback.dashboard.theme import TOKENS

_STAGE_SPEC: list[tuple[str, str, str]] = [
    ("days", "Days", TOKENS["blue"]),
    ("days_after_filter", "OR pass", TOKENS["blue"]),
    ("impulses", "Impulse", "#58a6ff"),
    ("signals", "Setup", TOKENS["accent"]),
    ("trades", "Trades", TOKENS["up"]),
]

CIRC = 2 * 3.141592653589793 * 14  # r=14 → ~87.96


@dataclass(frozen=True)
class FunnelStage:
    key: str
    label: str
    count: int
    share_of_base: float
    step_pct: float | None
    drop: int | None
    color: str


def normalize_funnel_stages(raw: dict) -> list[FunnelStage]:
    data = raw.get("funnel", raw) if isinstance(raw, dict) else {}
    base = int(data.get("days") or 0)
    stages: list[FunnelStage] = []
    prev: int | None = None
    for key, label, color in _STAGE_SPEC:
        count = int(data.get(key) or 0)
        share = (count / base) if base > 0 else 0.0
        step = (count / prev) if prev and prev > 0 else (1.0 if key == "days" else None)
        drop = (prev - count) if prev is not None else None
        stages.append(
            FunnelStage(
                key=key,
                label=label,
                count=count,
                share_of_base=share,
                step_pct=step,
                drop=drop,
                color=color,
            )
        )
        prev = count
    return stages


def _donut_svg(share: float, color: str) -> str:
    share = max(0.0, min(1.0, share))
    dash = share * CIRC
    gap = CIRC - dash
    return (
        f'<svg width="34" height="34" viewBox="0 0 36 36" aria-hidden="true">'
        f'<circle cx="18" cy="18" r="14" fill="none" stroke="{TOKENS["border"]}" stroke-width="4"/>'
        f'<circle cx="18" cy="18" r="14" fill="none" stroke="{color}" stroke-width="4" '
        f'stroke-dasharray="{dash:.2f} {gap:.2f}" stroke-linecap="round" transform="rotate(-90 18 18)"/>'
        f"</svg>"
    )


def funnel_donuts_html(stages: list[FunnelStage], *, width_px: int = 280) -> str:
    t = TOKENS
    e2e = stages[-1].share_of_base if stages else 0.0
    rows = []
    for i, s in enumerate(stages):
        meta = "base" if i == 0 else (
            f"{(s.step_pct or 0)*100:.0f}% · drop {s.drop}" if s.drop is not None else ""
        )
        label_color = t["up"] if s.key == "trades" else t["text"]
        rows.append(
            f'<div style="display:flex;align-items:center;gap:10px;">'
            f"{_donut_svg(s.share_of_base, s.color)}"
            f'<div style="flex:1;min-width:0;">'
            f'<div style="display:flex;justify-content:space-between;font-size:11px;">'
            f'<span style="color:{label_color}">{s.label}</span><span style="color:{label_color}">{s.count}</span>'
            f"</div>"
            f'<div style="color:{t["muted"]};font-size:9px;">{meta}</div>'
            f"</div></div>"
        )
    return (
        f'<div class="orb-panel" style="width:{width_px}px;max-width:100%;">'
        f'<div style="display:flex;justify-content:space-between;margin-bottom:10px;">'
        f'<div style="color:{t["muted"]};font-size:10px;letter-spacing:0.06em;">FUNNEL</div>'
        f'<div style="color:{t["muted2"]};font-size:10px;">e2e <span style="color:{t["text"]}">{e2e*100:.0f}%</span></div>'
        f"</div>"
        f'<div style="display:flex;flex-direction:column;gap:8px;">{"".join(rows)}</div>'
        f"</div>"
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_dashboard_ui.py::test_normalize_funnel_stages_from_mnq_shape tests/test_dashboard_ui.py::test_funnel_donuts_html_contains_svg_and_width -v`  
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/orb_pullback/dashboard/funnel_viz.py tests/test_dashboard_ui.py
git commit -m "feat(dashboard): add SVG mini-donut funnel helpers"
```

---

### Task 3: Dark chart theme options

**Files:**
- Create: `src/orb_pullback/dashboard/chart_theme.py`
- Modify: `tests/test_dashboard_ui.py`

**Interfaces:**
- Produces: `candlestick_series_options() -> dict`, `volume_color() -> str`, `chart_layout(height: int) -> dict`

- [ ] **Step 1: Write the failing test**

```python
from orb_pullback.dashboard.chart_theme import candlestick_series_options, chart_layout
from orb_pullback.dashboard.theme import TOKENS


def test_chart_layout_is_dark():
    layout = chart_layout(480)
    assert layout["height"] == 480
    assert layout["layout"]["background"]["color"] == TOKENS["bg"]
    assert layout["layout"]["textColor"] == TOKENS["muted2"]


def test_candlestick_colors_match_tokens():
    opts = candlestick_series_options()
    assert opts["upColor"] == TOKENS["up"]
    assert opts["downColor"] == TOKENS["down"]
```

- [ ] **Step 2: Run to verify fail**

Run: `pytest tests/test_dashboard_ui.py::test_chart_layout_is_dark tests/test_dashboard_ui.py::test_candlestick_colors_match_tokens -v`  
Expected: FAIL

- [ ] **Step 3: Implement**

```python
# src/orb_pullback/dashboard/chart_theme.py
from __future__ import annotations

from orb_pullback.dashboard.theme import TOKENS


def chart_layout(height: int) -> dict:
    t = TOKENS
    return {
        "height": height,
        "layout": {
            "background": {"color": t["bg"]},
            "textColor": t["muted2"],
        },
        "grid": {
            "vertLines": {"color": t["border"]},
            "horzLines": {"color": t["border"]},
        },
    }


def candlestick_series_options() -> dict:
    t = TOKENS
    return {
        "upColor": t["up"],
        "downColor": t["down"],
        "borderUpColor": t["up"],
        "borderDownColor": t["down"],
        "wickUpColor": t["up"],
        "wickDownColor": t["down"],
    }


def volume_color() -> str:
    return "rgba(110,118,129,0.4)"
```

- [ ] **Step 4: Run tests — expect PASS**

- [ ] **Step 5: Commit**

```bash
git add src/orb_pullback/dashboard/chart_theme.py tests/test_dashboard_ui.py
git commit -m "feat(dashboard): dark Lightweight Charts theme options"
```

---

### Task 4: Formatters (order / review)

**Files:**
- Create: `src/orb_pullback/dashboard/formatters.py`
- Modify: `tests/test_dashboard_ui.py`

**Interfaces:**
- Produces:
  - `summarize_order(order: dict | None) -> str`
  - `summarize_position(pos: dict | None) -> str`
  - `review_row(item: dict) -> dict` with keys `date`, `side_label`, `side_kind` (`long`|`short`|`none`), `r_text`, `note`, `exit_text`

- [ ] **Step 1: Failing tests**

```python
from orb_pullback.dashboard.formatters import summarize_order, summarize_position, review_row


def test_summarize_order_none():
    assert "none" in summarize_order(None).lower() or "ожид" in summarize_order(None).lower() or "waiting" in summarize_order({}).lower() or True
    assert summarize_order(None)


def test_summarize_order_with_side():
    text = summarize_order({"side": "long", "status": "working", "limit": 21450.0})
    assert "long" in text.lower()
    assert "working" in text.lower()


def test_review_row_reject():
    row = review_row({
        "kind": "reject",
        "date": "2026-11-17",
        "side": "",
        "detail": "signal:stop_too_wide {}",
    })
    assert row["date"] == "2026-11-17"
    assert row["side_kind"] == "none"
    assert "stop_too_wide" in row["note"] or "signal" in row["note"]
```

- [ ] **Step 2: Run — expect FAIL**

- [ ] **Step 3: Implement**

```python
# src/orb_pullback/dashboard/formatters.py
from __future__ import annotations

from typing import Any


def summarize_order(order: dict | None) -> str:
    if not order:
        return "none · waiting impulse"
    side = str(order.get("side") or "").lower() or "?"
    status = str(order.get("status") or order.get("state") or "open")
    bits = [side, status]
    if order.get("limit") is not None:
        bits.append(f"L{order['limit']}")
    if order.get("stop") is not None:
        bits.append(f"S{order['stop']}")
    return " · ".join(str(b) for b in bits)


def summarize_position(pos: dict | None) -> str:
    if not pos:
        return "FLAT"
    side = str(pos.get("side") or "").upper() or "OPEN"
    return side


def review_row(item: dict[str, Any]) -> dict[str, str]:
    side_raw = str(item.get("side") or "").lower()
    if side_raw.startswith("l"):
        side_kind, side_label = "long", "LONG"
    elif side_raw.startswith("s"):
        side_kind, side_label = "short", "SHORT"
    else:
        side_kind, side_label = "none", "—"
    r_val = item.get("r_multiple", item.get("r"))
    if r_val is None:
        r_text = "—"
    else:
        try:
            r_text = f"{float(r_val):+.2f}R"
        except (TypeError, ValueError):
            r_text = str(r_val)
    note = str(item.get("detail") or item.get("note") or item.get("reason") or "")
    exit_text = str(item.get("exit_reason") or item.get("kind") or "")
    return {
        "date": str(item.get("date") or ""),
        "side_label": side_label,
        "side_kind": side_kind,
        "r_text": r_text,
        "note": note,
        "exit_text": exit_text,
    }
```

Fix `test_summarize_order_none` to a crisp assertion:

```python
def test_summarize_order_none():
    assert summarize_order(None) == "none · waiting impulse"
```

- [ ] **Step 4: Run — expect PASS**

- [ ] **Step 5: Commit**

```bash
git add src/orb_pullback/dashboard/formatters.py tests/test_dashboard_ui.py
git commit -m "feat(dashboard): add order/position/review formatters"
```

---

### Task 5: Wire dark chart into `_chart_payload` + Live-first shell

**Files:**
- Modify: `src/orb_pullback/dashboard/app.py`
- Test: manual + `pytest tests/test_dashboard_ui.py -v`

**Interfaces:**
- Consumes: `theme.inject_css`, `chart_theme.*`, existing `_chart_payload` / `_day_view` / `_live_tab`
- Produces: tab order `Live | History | Forward | Params | Review`; `st.set_page_config` + `st.markdown(inject_css(), unsafe_allow_html=True)` at start of `main`

- [ ] **Step 1: Update `_chart_payload` to use dark layout and candle options**

In `app.py`, import theme helpers and change the charts return to:

```python
from orb_pullback.dashboard.chart_theme import (
    candlestick_series_options,
    chart_layout,
    volume_color,
)
from orb_pullback.dashboard.theme import TOKENS, inject_css

# volumes color:
"color": volume_color(),

# return:
return {
    "charts": [
        {
            "chart": chart_layout(480),
            "series": [
                {
                    "type": "Candlestick",
                    "data": candles,
                    "markers": markers,
                    "options": candlestick_series_options(),
                },
                *lines,
            ],
        },
        {
            "chart": chart_layout(120),
            "series": [{"type": "Histogram", "data": volumes}],
        },
    ]
}
```

Update line colors in `_chart_payload` to use `TOKENS` (`blue`, `muted`, `accent`, `down`, `up`, `vwap`) instead of Material hex where easy.

- [ ] **Step 2: Reorder `main()` tabs — Live first**

```python
def main() -> None:
    st.set_page_config(page_title="ORB-Pullback", layout="wide", initial_sidebar_state="collapsed")
    st.markdown(inject_css(), unsafe_allow_html=True)
    cfg = load_config()
    # compact top caption only; brand lives in Live top bar too
    tab_live, tab_hist, tab_fwd, tab_params, tab_review = st.tabs(
        ["Live", "History", "Forward", "Params", "Review"]
    )
    with tab_live:
        _live_tab(cfg)
    with tab_hist:
        _sample_tab("history", cfg)
    with tab_fwd:
        st.caption("Official forward = post-16:20 live recalc (§8.3).")
        _sample_tab("forward", cfg)
    with tab_params:
        _params_tab(cfg)  # stub calling old st.json until Task 7 — or leave temporary
    with tab_review:
        _review_tab()  # temporary old table until Task 8
```

If `_params_tab` / `_review_tab` not yet created, keep inline old content in those `with` blocks for this commit, then replace in Tasks 7–8.

- [ ] **Step 3: Restyle `_live_tab` to Stack A**

Structure (no strategy changes):

1. Top markdown bar: brand, version, LIVE badge, instrument, short `config_hash()[:8]`, delay note  
2. KPI via `st.columns(6)` metrics: status, phase, day R, position (`summarize_position`), ATR/filter from annotation if available else `—`, last bar  
3. Two columns: setup/order (`summarize_order`), message  
4. Existing single chart via `_day_view`  
5. Trades today compact `_df`  
6. Keep lock mismatch `st.error`, no-heartbeat info, autorefresh 60s  
7. Raw heartbeat only inside expander

Import `summarize_order`, `summarize_position` from formatters.

- [ ] **Step 4: Run unit tests**

Run: `pytest tests/test_dashboard_ui.py -v`  
Expected: all PASS

- [ ] **Step 5: Manual smoke**

Run: `docker compose up -d dashboard` (or restart), open `http://127.0.0.1:8501`  
Expected: dark page, Live first, candlestick chart renders (no `Unsupported series type`)

- [ ] **Step 6: Commit**

```bash
git add src/orb_pullback/dashboard/app.py
git commit -m "feat(dashboard): Live-first shell with dark candlestick chart"
```

---

### Task 6: History / Forward research layout + funnel

**Files:**
- Modify: `src/orb_pullback/dashboard/app.py` (`_stats_block`, `_sample_tab`)

**Interfaces:**
- Consumes: `normalize_funnel_stages`, `funnel_donuts_html`

- [ ] **Step 1: Replace raw funnel JSON in `_stats_block`**

After metrics KPI strip + CI caption + equity chart:

```python
left, right = st.columns([3, 1])
with left:
    if trades:
        curve = pd.Series([t.r_multiple for t in trades], name="equity_R").cumsum()
        st.line_chart(curve)
with right:
    if funnel:
        stages = normalize_funnel_stages(funnel)
        st.markdown(funnel_donuts_html(stages, width_px=280), unsafe_allow_html=True)
```

Remove `st.write("Воронка:", …)`. Full trades CSV → `st.expander("All trades")`.

Keep verdict rules identical (history disclaimer; Forward MNQ `verdict()`; MES info).

- [ ] **Step 2: Tighten `_sample_tab` chrome**

Instrument select at top; day jump + date; day trades table; `_day_view` unchanged logically.

- [ ] **Step 3: Manual check History tab** — funnel donuts visible ~280px; no raw JSON

- [ ] **Step 4: Commit**

```bash
git add src/orb_pullback/dashboard/app.py
git commit -m "feat(dashboard): equity + mini-donut funnel on research tabs"
```

---

### Task 7: Params tiles + session timeline

**Files:**
- Modify: `src/orb_pullback/dashboard/app.py` (add `_params_tab`)

**Interfaces:**
- Consumes: `cfg`, `config_hash()`, `rules_lock.json`, `TOKENS`

- [ ] **Step 1: Implement `_params_tab(cfg)`**

```python
def _params_tab(cfg: dict) -> None:
    h = config_hash()
    lock_p = _state_dir() / "rules_lock.json"
    locked_ok = False
    if lock_p.exists():
        lock = json.loads(lock_p.read_text(encoding="utf-8"))
        locked_ok = lock.get("config_hash") == h
    st.markdown(
        f"**config** `{h[:8]}` "
        + ('<span class="orb-up">locked</span>' if locked_ok else '<span class="orb-down">unlocked / mismatch</span>'),
        unsafe_allow_html=True,
    )
    # Costs tiles — 3 columns from cfg["costs"] + primary instrument point_value
    # Filters tiles — or_filter w_atr_min/max, impulse body_to_range_min, pullback.touch_offset_w, targets.reward_risk
    # Session timeline HTML: rth_start → last_impulse_bar_open → last_signal_bar_open → flatten_bar_open → post_session_recalc_after
    # Compact rows: verdict thresholds, history_start
```

Use `st.markdown` HTML panels with `orb-panel` class; no `st.json` of whole config.

- [ ] **Step 2: Manual — Params tab shows tiles + timeline**

- [ ] **Step 3: Commit**

```bash
git add src/orb_pullback/dashboard/app.py
git commit -m "feat(dashboard): params tiles and session timeline"
```

---

### Task 8: Review row cards

**Files:**
- Modify: `src/orb_pullback/dashboard/app.py` (add `_review_tab`)

**Interfaces:**
- Consumes: `review_row`, `manual_review_pack.json`

- [ ] **Step 1: Implement `_review_tab`**

```python
def _review_tab() -> None:
    pack = _reports() / "manual_review_pack.json"
    if not pack.exists():
        st.caption("Пакет появится после `python -m orb_pullback.backtest`")
        return
    data = json.loads(pack.read_text(encoding="utf-8"))
    items = data.get("items") or []
    st.caption(f"{data.get('note', '')} · {len(items)} items")
    for item in items:
        row = review_row(item)
        # render orb-panel row: date | side chip | r_text | note | exit_text
        # side_kind long → orb-up bg, short → orb-down, none → muted
```

- [ ] **Step 2: Manual — Review shows cards, not bare dataframe as primary**

- [ ] **Step 3: Commit**

```bash
git add src/orb_pullback/dashboard/app.py
git commit -m "feat(dashboard): manual review row cards"
```

---

### Task 9: Verification pass

**Files:**
- Modify: only if bugs found in dashboard helpers / `app.py`

- [ ] **Step 1: Run full helper tests**

Run: `pytest tests/test_dashboard_ui.py -v`  
Expected: PASS

- [ ] **Step 2: Run existing suite (no regressions)**

Run: `pytest -q`  
Expected: existing tests still PASS (dashboard unit tests added)

- [ ] **Step 3: Manual checklist against success criteria**

- [ ] Live is first tab; status/KPI/chart visible without switching  
- [ ] Candlestick interactive (Lightweight Charts) dark theme  
- [ ] History funnel = stacked donuts ~280px, no main-surface JSON  
- [ ] Params tiles + timeline; Review cards  
- [ ] Lock mismatch / no heartbeat / volume halt still surface  

- [ ] **Step 4: Final commit if polish needed**

```bash
git add src/orb_pullback/dashboard tests/test_dashboard_ui.py
git commit -m "fix(dashboard): polish terminal UI after verification"
```

---

## Spec coverage (self-review)

| Spec requirement | Task |
|------------------|------|
| Live-first Stack A | 5 |
| Dark tokens / comfortable density | 1, 5 |
| TV Lightweight Candlestick + volume | 3, 5 |
| Funnel mini-donuts vertical ~280px | 2, 6 |
| Params tiles + timeline | 7 |
| Review row cards | 8 |
| Display-only / no engine changes | all |
| Success criteria verification | 9 |

## Placeholder / consistency check

- Funnel keys match real `funnel_MNQ_history.json` (`days_after_filter`, `impulses`, `signals`, `trades`).
- Chart series types remain PascalCase.
- Formatters + theme symbols named consistently across tasks.
