# Runtime Params UI — Explore vs Lock (2026-12-30)

## Decisions

- Modes: **Explore** (history recalc, no lock change) + **Lock & forward** (relock, void forward).
- Storage: `state/runtime_config.yaml` overlay in volume (not host git export).
- Live/forward always use **locked** config only; Explore never affects live.
- Image keeps factory `config/config.yaml`; calendar stays in image `config/calendar_events.csv`.

## Files

| Path | Role |
|------|------|
| `/app/config/config.yaml` | Factory defaults (image) |
| `/app/state/runtime_config.yaml` | Explore draft (volume) |
| `/app/state/locked_config.yaml` | Official locked rules (volume) |
| `/app/state/rules_lock.json` | Hash + tag metadata |
| `/app/state/explore_job.json` | Last Explore job status |

## Config load

- `load_config(source="factory"|"runtime"|"locked")`
- Default for engines: `locked` if file exists else `factory`
- Explore backtest / Params edit: `runtime` if exists else `factory`
- `config_hash(source=...)` hashes chosen yaml + calendar

## UI

Params tab: editable strategy filters/thresholds; show explore hash vs locked hash.
- **Explore / Recalc history** → save runtime → run history backtest → refresh artifacts
- **Lock & reset forward** → confirm → copy runtime→locked → lock_rules → archive forward → note live must reload

## Out of scope v1

Git export, calendar/instruments editing, auth, separate lab container.
