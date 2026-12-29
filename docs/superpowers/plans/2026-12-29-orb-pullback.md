# ORB-Pullback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mechanical intraday ORB-Pullback system with Yahoo data, backtest, Streamlit dashboard, and delayed paper trading — honest expectancy after costs.

**Architecture:** Shared signal/execution core used by backtest, live paper, and post-session recalculation. Modules: data → indicators → signals → execution → risk → report; dashboard only displays; live polls yfinance and persists atomic state.

**Tech Stack:** Python 3.13, yfinance, pandas, NumPy, streamlit, streamlit-lightweight-charts-v5 (`lightweight_charts_v5`), pytest, Docker (`python:3.13-slim`).

## Global Constraints

- No indicators/filters/exits beyond the spec; no parameter fitting for PnL or trade count.
- Decisions only on closed candles; no look-ahead.
- Market data only from Yahoo Finance (`MNQ=F`, `MES=F`).
- America/New_York time; RTH 9:30–16:00; candle label = open time; 78 five-minute bars (9:30–15:55).
- All parameters in one config file.
- No real broker orders.
- Three pytest tests only (lookahead, signals, execution).
- After each of stages 1–3 show result and wait for user confirmation (spec §10).

---

### Task 1: Project skeleton, Docker, pinned deps (Stage 1)

**Files:**
- Create: `requirements.txt`, `Dockerfile`, `docker-compose.yml`, `config/config.yaml`, `config/calendar_events.csv`, `README.md`
- Create: `src/orb_pullback/{__init__,config}.py` and package `__init__.py` stubs under `data/`, `indicators/`, `signals/`, `execution/`, `risk/`, `report/`, `dashboard/`, `live/`
- Create: `scripts/check_libs.py`, dirs `data/`, `state/`, `reports/`, `tests/`
- Modify: `pyproject.toml`, `.python-version`, `.gitignore`

**Interfaces:**
- Produces: `load_config(path) -> dict` reading YAML; Docker services `dashboard` (8501→127.0.0.1) and `live`

- [ ] **Step 1: Pin Python 3.13 and write requirements + Docker**

Use `python:3.13-slim`, non-root user, writable yfinance cache. Compose: volumes for data/state/reports/config; healthcheck via Python HTTP check (no curl).

- [ ] **Step 2: Run import compatibility check inside Docker**

```bash
docker compose build
docker compose run --rm dashboard python scripts/check_libs.py
```

Expected: all imports OK; chart library importable as `lightweight_charts_v5`.

- [ ] **Step 3: Document Stage 1 questions for user**

Commission confirmation; BLS CPI/NFP dates (script blocked by 403); calendar CSV with FOMC + known CME early-close days sourced.

- [ ] **Step 4: Stop and wait for Stage 1 confirmation**

---

### Task 2: Data layer + calendar (Stage 2)

**Files:**
- Create: `src/orb_pullback/data/{loader,session,quality,store,roll}.py`
- Create: `src/orb_pullback/calendar_events.py`
- Create: `scripts/accumulate_data.py`

**Interfaces:**
- Produces: `fetch_bars(symbol, interval, start, end) -> DataFrame`; `normalize_session(df, date) -> SessionBars`; `save_session` / `load_history`; `find_roll_moment(continuous, front)`; `is_excluded(date, purpose) -> (bool, reason)`
- Consumes: `config`, `calendar_events.csv`

- [ ] **Step 1: Implement yfinance fetch with chunking (1m ≤8d, 5m period=60d)**
- [ ] **Step 2: Session grid alignment, drop incomplete last bar, mark gaps**
- [ ] **Step 3: Quality checks (zero/anomalous volume, 1m vs 5m); halt if volumes unusable**
- [ ] **Step 4: Local accumulation without duplicates; roll detection**
- [ ] **Step 5: Calendar exclusion logic per §3.2**
- [ ] **Step 6: Show Stage 2 results; wait for confirmation**

---

### Task 3: Indicators, signals, execution, tests, backtest, dashboard (Stage 3)

**Files:**
- Create: `src/orb_pullback/indicators/{or_levels,atr,vwap,avg_volume}.py`
- Create: `src/orb_pullback/signals/{day_filter,impulse,pullback,setup}.py`
- Create: `src/orb_pullback/execution/{fills,simulator}.py`
- Create: `src/orb_pullback/risk/{sizing,limits}.py`
- Create: `src/orb_pullback/report/{metrics,journals,funnel}.py`
- Create: `src/orb_pullback/backtest.py`
- Create: `src/orb_pullback/dashboard/app.py`
- Create: `tests/test_lookahead.py`, `tests/test_signals.py`, `tests/test_execution.py`

**Interfaces:**
- Produces: shared `run_day(session_5m, session_1m, context) -> DayResult`; `run_backtest(history) -> BacktestResult`
- Consumes: data + indicators modules

- [ ] **Step 1: Indicators (custom ATR Wilder, VWAP, OR, avg volumes) — no TA-Lib**
- [ ] **Step 2: Long + short signal engine per §5**
- [ ] **Step 3: Execution model per §7; risk accounting §6**
- [ ] **Step 4: Three critical pytest tests**
- [ ] **Step 5: Backtest on available history; journals + funnel**
- [ ] **Step 6: Streamlit dashboard (read-only params; history vs forward)**
- [ ] **Step 7: Manual review pack (≤10 MNQ/MES trades + rejects); frequency forecast; wait**

---

### Task 4: Paper live + forward sample (Stage 4, after user decision)

**Files:**
- Create: `src/orb_pullback/live/{poller,state,service}.py`
- Tag rules/config hash after user approval

- [ ] **Step 1: Persist setup/order/position atomically**
- [ ] **Step 2: Poll closed 5m + 1m; same signal code**
- [ ] **Step 3: Post-16:20 reload/recalc = official forward sample**
- [ ] **Step 4: Live paper tab on dashboard**

---

### Task 5: Section 9 report (Stage 5)

**Files:**
- Create: `src/orb_pullback/report/verdict.py`

- [ ] **Step 1: Bootstrap CI (10_000, fixed seed); criteria; single verdict at 200 MNQ forward trades**
