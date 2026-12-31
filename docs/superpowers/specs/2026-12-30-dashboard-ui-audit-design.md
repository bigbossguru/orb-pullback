# Dashboard UI Audit & Restructure — Design

**Date:** 2026-12-30  
**Scope:** Option B — fix display correctness, restructure for readability, complete §8.1 / §8.4 UI gaps.  
**Approval:** Auto-approved by user (review after implementation).

## Goals

1. Every page is scannable: one job per section, metrics as cards (not raw JSON), clear empty states.
2. Day chart shows correct OHLCV, overlays, zones, stop/take, and markers (IMP/SIG/IN/OUT).
3. Stats separate backtest vs live paper; §9 metrics + R curve + drawdown; journal → Day deep-link.
4. Params expose full §8.4 editable set with validation; active/pending/factory workflow unchanged.
5. Live paper shows delay banner, data status, last bar, setup/position, today’s trades, and auto-refresh chart.
6. Verify with screenshots of all five pages after changes.

## Non-goals

- Changing signal/execution logic for PnL.
- New indicators beyond the spec.
- Replacing Streamlit with another UI framework.
- Real broker connectivity.

## Architecture

Modular Streamlit package (approach 2):

```
src/orb_pullback/dashboard/
  app.py              # page_config, sidebar, route, session deep-link
  layout.py           # chrome (profile, badges, delay), metric row helpers
  charts.py           # shared 5m lightweight chart + legend
  io_helpers.py       # CSV/JSON/parquet loaders used by pages
  views/   # not named pages/ — Streamlit would auto-multipage that folder
    overview.py
    day.py
    stats.py
    params.py
    live.py
```

Chart API: `lightweight_charts_v5.lightweight_charts_v5_component` (package `streamlit-lightweight-charts-v5`).


UI reads modules, journals, and live state files. It may call **indicator** helpers for chart overlays (OR/VWAP/EMA) as today. It must not invent its own trade decisions.

Deep-link: `st.session_state["nav"] = {"page": "День", "symbol", "date", "group"}` set from Stats/Overview journal actions; sidebar respects it once then clears the page key.

## Information architecture

| Page | Job |
|------|-----|
| Обзор | Status strip + recent trades summary (BT vs live) + jump links |
| День | Filter → day setups table → chart → trade/reject detail |
| Статистика | Mode (BT/live) → profile filter → metric cards → R curve & DD → journal with “Открыть день” |
| Параметры | Grouped §8.4 form → save/activate/pending/reset/run BT → profile list |
| Live paper | Delay + heartbeat/data status → symbol chart → setups/position → day trades |

Shared chrome on every page: active profile name/id, pending (or —), tuned-on-history badge if set, survivor-bias caption where equities/stats apply, Yahoo delay note on Live (and short on Overview).

## Screen: День

Controls: group, symbol, date (prefilled from deep-link).

1. **Сетапы дня** — rows from trades + rejects for that date (all symbols). Selecting a row sets the chart symbol.
2. **График** — candlestick + volume; VWAP; EMA fast/slow; ORH/ORL/Mid; ±0.25W dashed zones; stop/take solid if trade exists; markers IMP/SIG/IN/OUT; color legend below chart.
3. **Деталь** — trade card or reject reason for selected symbol; empty-state if no bars.

### Journal enrichment (supporting)

Add optional `impulse_ts`, `signal_ts` to trade journal columns when writing trades (from `Signal`). Older CSV rows without columns still render IN/OUT only. No strategy recompute in UI for markers.

## Screen: Обзор

- Title + one-line purpose.
- Three metrics: Active profile, Pending, short delay note.
- Two columns: last N backtest trades (key columns only) and last N live trades; each row can open Day.
- If drawdown_warn present in recent trades, show warning.

## Screen: Статистика

- Radio: backtest | live paper.
- Profile select (required when column present); never mix profiles.
- Note: ES≈MES / NQ≈MNQ not independent.
- Metric cards from `compute_metrics` / `format_metrics`: n, win rate, E[R], 95% CI, PF, max DD R, loss streak, total R, total $.
- If n < `verdict.min_trades_for_conclusion`: error “Недостаточно данных…”.
- Line chart: cumulative R; secondary: drawdown from peak (peak − equity).
- Optional breakdown tabs/expanders: by asset_class (futures vs equities via instruments map), by symbol, by side — without mixing classes in one headline metric set.
- Journal table (readable columns) + button/link “Открыть день”.

## Screen: Параметры (§8.4)

Form sections (expanders):

**Стратегия:** OR start/end, order cancel, flatten; W/ATR min/max; ATR period; avg volume lookback; impulse body/close/volume/vwap lookback; pullback window, touch offset, max stop W, order active bars; EMA on/off + periods; reward_risk; news filter.

**Риск и исполнение:** starting equity, risk fraction, max trades/day, stop after winning, drawdown warn R; futures commission + slippage ticks; equities commission/min/slippage (display; short allow from factory, not presented as user “edge” toggle beyond config).

Validation via existing `validate_profile_overrides`. Buttons: Save, Activate for backtest, Apply to live (next session), Reset factory, Run backtest. Show saved profiles table (name, id, created).

## Screen: Live paper

- Persistent warning: Yahoo delay note from config.
- Autorefresh ~60s.
- Status row: heartbeat age, profile_id, aggregate stale count / last bar max.
- Symbol selector among snapshot symbols.
- Chart for selected symbol (today’s RTH bars + same overlays as Day when computable; markers from live trades / open position stop-take if present).
- Setup state for symbol from `live_state.json` (status, tradeable).
- Open position / orders summary from state if present.
- Today’s live trades table + day R sum.
- Raw JSON dumps removed from primary view (optional expander for debug).

## Visual / UX rules (Streamlit constraints)

- Wide layout; avoid stacking unrelated tables without headers.
- Prefer `st.metric` grids over `st.json` for KPIs.
- Captions for disclaimers; `st.error` / `st.warning` only for verdicts and operational alerts.
- Charts: dark background consistent with current lightweight charts theme; legend as caption/columns under chart, not floating overlays on candles.
- No new purple/glow aesthetic; keep desk-neutral dark Streamlit look.

## Verification

After deploy/rebuild dashboard container:

1. Screenshot each of 5 pages (desktop width).
2. Day: pick a date with a trade if available — confirm overlays + markers; pick reject-only day — confirm reason.
3. Stats: toggle BT/live; confirm metrics render; deep-link opens Day with correct date/symbol.
4. Params: load form values from active/factory; invalid W min≥max blocks save.
5. Live: delay banner visible; status not raw JSON-only; chart or clear empty state.

## Risks

- Historical trades without impulse/signal timestamps → partial markers until re-backtest.
- Equity universe large → Day/Live symbol lists filtered to symbols with local candles / snapshot keys.
- Chart library missing → fallback dataframe (already handled).
