# ORB-Pullback Clean-Slate Rewrite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline continuous run). Steps use checkbox syntax.

**Goal:** Replace legacy ORB-Pullback with a clean implementation matching `orb_pullback_agent_prompt_final 1.md`, then run an independent code review.

**Architecture:** Modular `src/orb_pullback/{data,indicators,signals,execution,risk,report,dashboard,live}`; shared signal/execution path for backtest and paper; immutable config profiles; Docker+uv.

**Tech Stack:** Python 3.13, uv, yfinance, pandas, numpy, TA-Lib, streamlit, streamlit-lightweight-charts-v5, pytest, Docker Compose.

## Global Constraints

- No indicators/filters/exits outside the TZ; no PnL-fitting
- Closed bars only; no lookahead; no real broker orders
- Defaults in `config/config.yaml`; commission $1/side; stock shorts off
- Macro calendar: Forex Factory CSV; earnings: yfinance
- Exactly three critical pytest tests
- `uv run` only; no pip/`requirements.txt`
- Do not git commit unless user asks

---

### Task 1: Wipe legacy + scaffold infra

**Files:**
- Delete: legacy modules/scripts/tests listed in design; `requirements.txt`; lock/explore artifacts under `state/` that are lock-specific
- Create/replace: `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `.python-version`, `README.md`, `config/config.yaml`, empty package stubs

- [ ] Remove legacy Python modules, extra tests, lock scripts
- [ ] Rewrite `pyproject.toml` with pinned deps including `TA-Lib`; regenerate `uv.lock`
- [ ] Dockerfile: install TA-Lib C lib + uv pinned; `uv sync --locked`; non-root
- [ ] Compose: dashboard + live; `127.0.0.1:8501`; volumes; healthchecks
- [ ] New `config.yaml` with ES/NQ/MES/MNQ + equity cost defaults + profile defaults

### Task 2: Data layer

**Files:** `src/orb_pullback/data/{loader,store,accumulate,session,quality,roll,universe,calendars}.py`, `scripts/accumulate_data.py`, `config/calendar_events.csv` (FF-sourced), `config/equity_universe.csv`

- [ ] yfinance fetch RTH+ETH 5m/1m; accumulate without dupes; gap marks
- [ ] Session helpers; shortened/gappy day exclusion
- [ ] Futures roll blackout + Yahoo roll-day TR rule
- [ ] Equity universe + weekly top-100 $volume
- [ ] Forex Factory macro sync → CSV; yfinance earnings helper
- [ ] Quality checks; fail loud on unreliable volume

### Task 3: Indicators + signals + execution + risk

**Files:** `indicators/{or_levels,vwap,avg_volume,atr,ema}.py`, `signals/{types,engine}.py`, `execution/simulator.py`, `risk/sizing.py`, `day_runner.py`, `backtest.py`

- [ ] OR/VWAP/avg vol custom; ATR via TA-Lib Wilder on RTH daily; EMA on ETH
- [ ] Signal engine §5 long + short mirror; EMA filter default on; stock long-only
- [ ] Simulator §7
- [ ] Risk 6.1/6.2/6.3
- [ ] Day runner + multi-instrument backtest writing journals with `profile_id`

### Task 4: Three critical tests

**Files:** `tests/test_lookahead.py`, `tests/test_signals.py`, `tests/test_execution.py`, `tests/conftest.py`

- [ ] Lookahead: future bars do not change past signals/VWAP/EMA/ATR/avg vol
- [ ] Signals: hand-built long + mirror short expected entry/stop; no true pullback → no trade
- [ ] Execution: stop+take same bar → stop; slip; commission; 15:55 exit
- [ ] Delete all other tests

### Task 5: Profiles + report + dashboard

**Files:** `src/orb_pullback/profiles.py`, `report/*`, `dashboard/app.py`

- [ ] Immutable profiles CRUD + validation §8.4
- [ ] Metrics §9; separate backtest/live; journals
- [ ] Streamlit UI per §8.1/8.4 (charts, markers, settings, active/pending profile)

### Task 6: Live paper + README polish

**Files:** `live/{service,state,guards,context_builder}.py`, `README.md`

- [ ] Poll loop, atomic state, stale handling, post-session official journal
- [ ] Same signal/execution code; profile apply next session
- [ ] README: run, test, backtest, paper; note any 3.12 fallback

### Task 7: Independent code review

- [ ] Run three tests via `uv run pytest`
- [ ] Dispatch independent review (Bugbot / review skill) against TZ design
- [ ] Fix blocking findings; report summary to user
