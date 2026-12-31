# ORB-Pullback Clean-Slate Rewrite Design

**Date:** 2026-12-30  
**Source of truth:** `orb_pullback_agent_prompt_final 1.md`  
**Process:** continuous rewrite (option B) → one independent code review  
**Approach:** clean slate (approach 1)

## Decisions locked with user

- Commission default: $1 / contract / side (editable via profile)
- Stock shorts: disabled (long only)
- Macro calendar (FOMC/CPI/NFP): Forex Factory → local CSV
- Stock earnings: yfinance; AMC → skip next session day; missing/unreliable → skip ticker + log
- Delivery: no stage gates; finish then independent review

## Architecture

Package `src/orb_pullback/` modules: `data`, `indicators`, `signals`, `execution`, `risk`, `report`, `dashboard`, `live`.

Dashboard never computes strategy itself — only displays module outputs.

**Deleted legacy:** `rules_lock`, Explore/forward-void, `lock_rules.py`, `apply_config.sh`, lock-centric `runtime_config`, `requirements.txt`, extra tests beyond the three critical ones, old README lock/forward workflow.

**Infra:** Python 3.13 (3.12 fallback documented in README if needed), `uv` + `uv.lock`, Docker non-root, `uv sync --locked`, compose services `dashboard` + `live`, bind `127.0.0.1:8501`.

**Config:** single `config/config.yaml` defaults (§5–7). Immutable named profiles with `profile_id` stamped on every trade (§8.4).

## Data & calendars

- yfinance only; tickers ES=F, NQ=F, MES=F, MNQ=F + equities
- Persist 5m/1m after each session; mark gaps; no duplicates
- RTH 09:30–16:00 ET for trade/OR/VWAP/daily ATR bars
- ETH bars stored for EMA9/20 closes across electronic session
- Futures: non-back-adjusted; roll blackout Mon of week before 3rd-Friday expiry through expiry; Yahoo roll day TR = H−L
- Equities: S&P500+NDX CSV universe → weekly top-100 by prior 20d $ volume; survivor-bias disclaimer; split-adjusted; no roll filter
- Macro CSV from Forex Factory; live refuses new entries without fresh calendar
- Volume quality gate: if unreliable, stop and report
- Event order: 1m preferred else 5m; same-bar stop vs entry/take → stop
- Warmup: 15 eligible sessions

## Signals, execution, risk

Per TZ §§4–7 exactly: OR/ATR/VWAP/EMA/avg volumes; long rules + strict short mirror; stock long-only; execution costs/gaps/flatten 15:55; dual accounting 6.1/6.2; limits 6.3 (futures group vs stocks group; priority MNQ→MES→NQ→ES then stocks by $vol); DD 10R warn-only.

## Dashboard, profiles, live, reports, tests

**Dashboard (§8.1):** instrument/group/date; day setups table; 5m chart (OHLCV, VWAP, EMA9/20, OR levels, ±0.25W zones, markers, stop/take, reject reason); §9 metrics + R curve; separate backtest vs live paper; settings panel §8.4.

**Profiles (§8.4):** named, save/select/reset; immutable versions + ID; validate ranges/time order/history; backtest recalc button; live apply deferred to next session (active vs pending shown). Non-configurable: no lookahead, stop-before-take, no real broker orders.

**Live (§8.3):** yfinance poll ~1m; closed 5m decisions; 1m fills; ≥15 sessions warmup; atomic state; stale >20m → no new entries + log; recover open position from history; post-session reload + official paper journal = same code on saved data + that day’s profile version; divergence log.

**Reports (§9):** separate backtest vs live; metrics listed in TZ; no mixing profile versions; ES≈MES / NQ≈MNQ independence warning; <200 trades in group → insufficient data message; parameter-tuned history badge.

**Tests:** exactly three pytest cases — lookahead, signals (long+short+no true pullback), execution (stop vs take, slip, commission, 15:55).

## Out of scope

- Real broker orders
- Indicators/filters/exits not in TZ
- Parameter fitting to PnL
