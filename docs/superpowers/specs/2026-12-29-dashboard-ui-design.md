# Dashboard UI redesign — design spec

**Date:** 2026-12-29  
**Status:** Approved for planning  
**Scope:** Streamlit dashboard presentation only (`src/orb_pullback/dashboard/app.py` and related UI helpers). No strategy / engine / data-pipeline changes.

## Goals

- Professional, minimal, laconic terminal look (Bloomberg-like desk feel).
- Live-first: status, position, day PnL, and session candlestick chart dominate the first screen.
- Dark theme, comfortable density (not ultra-dense).
- Informative without raw JSON dumps or cluttered Streamlit defaults.

## Decisions locked

| Topic | Choice |
|--------|--------|
| Primary mode | Live-first |
| Theme | Dark |
| Density | Comfortable |
| Layout | Stack A: top bar → KPI → context → chart → trades → secondary tabs |
| Chart | TradingView Lightweight Charts via existing `streamlit-lightweight-charts-v5` (`Candlestick` + volume `Histogram` + `Line` overlays) |
| History/Forward funnel | Vertical stack of mini-donut (SVG) stages; column ~280px beside equity |
| Params | Metric tiles + grouped sections + session timeline (not `st.json`) |
| Review | Row cards (date · side chip · R · note · exit) |

## Visual tokens

- Background `#0b0d10`, panel `#0e1116`, border `#1e242c`
- Text `#e6edf3`, muted `#6e7681` / `#8b949e`
- Up/ok `#3dd68c`, down/err `#f85149`, accent/tab `#f0b429`
- Chart: same dark layout; candle up/down match green/red above; OR blue; VWAP magenta (existing semantics)

Typography: monospace-leaning UI labels (CSS), comfortable padding (~10–14px), hairline dividers.

## Screen: Live (default)

1. **Top bar** — brand `ORB-PULLBACK`, version, live badge, instrument (paper), config hash short, Yahoo delay note.
2. **KPI strip** — Status · Phase · Day PnL (R) · Position · ATR/filter · Last bar.
3. **Context row** — Setup/order (human summary, not full JSON) · Message (lock / heartbeat).
4. **Chart hero** — dark Candlestick + volume; ORH/ORL/Mid/Touch/VWAP/Stop/Take lines; markers IMP/SIG/IN/OUT from annotations.
5. **Trades today** — compact table or one-line blotter.
6. **Tabs** — Live (active by default) · History · Forward · Params · Review.

Alerts: rules lock mismatch → error; no heartbeat → info to start live; volume halt / DD warn keep existing severity.

## Screen: History / Forward

Shared shell; instrument select in tab header.

1. KPI strip — N · Win% · E(R) · PF · DD(R) · Verdict (history: no expectancy claim; Forward MNQ: official verdict rules; non-MNQ Forward: info only).
2. Caption — CI, loss streak, sample notes.
3. **Equity (R)** wide left · **Funnel** right (~280px):
   - Stages stacked vertically: Days → OR pass → Impulse → Setup → Trades
   - Mini-donut ring = share of Days; label + count; step % and drop count
   - Header e2e %
4. Day controls — date · jump-to-trade-day
5. Same Candlestick day chart as Live
6. Day trades compact table; full CSV behind expander if needed
7. Excluded days expander unchanged in role

Forward-only: banner that official sample = post-16:20 live recalc (§8.3).

## Screen: Params

- Hash + locked badge when matches `rules_lock`
- **Costs** tiles (slippage, commission, point value / instrument-relevant)
- **Filters** tiles with left accent (OR, impulse, touch, target)
- **Session** horizontal timeline of cutoffs (RTH → last impulse → last signal → flatten → post recalc)
- Remaining verdict / history_start as compact key rows
- Read-only; no strategy decisions (§8.1)

## Screen: Review

- Caption from `manual_review_pack` note + item count
- List of row cards: date, LONG/SHORT chip, R colored, note, exit/reason
- Empty state: caption that pack appears after backtest

## Implementation approach

- Stay on Streamlit; inject CSS for dark shell, hide default chrome noise where safe.
- Prefer small helpers in `dashboard/` (e.g. theme, funnel SVG, params/review renderers) if `app.py` grows; keep display-only.
- Reuse existing loaders (`load_session`, annotations, metrics, heartbeat/state).
- Chart payload: switch layout background to dark tokens; candle colors aligned.
- Autorefresh on Live stays (~60s).
- No new heavy chart libraries; no Plotly for funnel.

## Out of scope

- React/SPA rewrite
- Engine, backtest, live service logic
- Full TradingView embed widget
- Light theme / system auto theme

## Success criteria

- Live opens as the first useful desk view without hunting tabs.
- Candlestick chart interactive (zoom/pan via Lightweight Charts) on Live and research day views.
- Funnel readable at a glance (donuts + counts); no raw funnel JSON on the main surface.
- Params/Review scannable without JSON blobs.
- Existing metrics, verdict rules, and §8.1 display-only constraint preserved.
