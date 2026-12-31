# Dashboard UI Audit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline). Steps use checkbox syntax.

**Goal:** Restructure the Streamlit dashboard into modular pages that correctly display charts/metrics and meet §8.1/§8.4 readability requirements, verified with screenshots.

**Architecture:** Split `dashboard/app.py` into `layout`, `charts`, `io_helpers`, and `pages/*`; enrich trade journal with impulse/signal timestamps; keep UI read-only for strategy decisions.

**Tech Stack:** Python 3.13, Streamlit, streamlit-lightweight-charts-v5, pandas, existing `orb_pullback` modules.

## Global Constraints

- Dashboard does not invent trades; indicators only for chart overlays.
- Backtest and live paper journals stay separate.
- Profiles immutable; validation via `validate_profile_overrides`.
- Port bind `127.0.0.1:8501`; Russian UI labels preserved.
- Do not mix futures and equities in headline §9 metrics without separation.

---

### Task 1: Journal impulse/signal columns

**Files:**
- Modify: `src/orb_pullback/signals/types.py` (TradeResult optional fields if needed)
- Modify: `src/orb_pullback/report/journals.py`
- Modify: `src/orb_pullback/execution/simulator.py` (pass timestamps into TradeResult)
- Test: `tests/test_journals_markers.py` (new, small)

**Interfaces:**
- Produces: `TRADE_COLS` includes `impulse_ts`, `signal_ts`; `trade_to_row` writes them; simulator copies from `Signal`.

- [ ] Add `impulse_ts` / `signal_ts` to `TradeResult` and journal columns; wire simulator; test round-trip row keys.

### Task 2: Shared dashboard helpers

**Files:**
- Create: `src/orb_pullback/dashboard/io_helpers.py`
- Create: `src/orb_pullback/dashboard/layout.py`
- Create: `src/orb_pullback/dashboard/charts.py`

**Interfaces:**
- Produces: `load_csv`, `load_json`, `page_chrome`, `metric_grid`, `render_day_chart`, `build_day_annotations`, `goto_day(symbol, date, group)`.

- [ ] Extract loaders, chrome, chart+annotations from current `app.py` into helpers; legend under chart; IMP/SIG markers when timestamps exist.

### Task 3: Pages — Overview, Day, Stats

**Files:**
- Create: `src/orb_pullback/dashboard/views/__init__.py`
- Create: `src/orb_pullback/dashboard/views/overview.py`
- Create: `src/orb_pullback/dashboard/views/day.py`
- Create: `src/orb_pullback/dashboard/views/stats.py`

- [ ] Implement per design: readable tables, metric cards, R curve + DD, deep-link to Day.

### Task 4: Pages — Params + Live

**Files:**
- Create: `src/orb_pullback/dashboard/views/params.py`
- Create: `src/orb_pullback/dashboard/views/live.py`
- Modify: `src/orb_pullback/dashboard/app.py` (thin router)

- [ ] Full §8.4 form in expanders; Live status/chart/trades without primary JSON dump; wire sidebar + session nav.

### Task 5: Rebuild + screenshot verification

- [ ] `docker compose up -d --build dashboard` (or restart if volume-mounted).
- [ ] Screenshot all 5 pages; fix any display bugs found.
- [ ] Run `pytest -q` for critical tests + new journal test.

---

## Spec coverage check

| Spec item | Task |
|-----------|------|
| Day chart overlays + markers | 2, 3 |
| Setups table | 3 |
| §9 metrics + R + DD + journal→day | 3 |
| Separate BT / live | 3, 4 |
| §8.4 params | 4 |
| Live delay/status/chart/trades | 4 |
| Impulse/signal in journal for markers | 1 |
| Screenshot verification | 5 |
