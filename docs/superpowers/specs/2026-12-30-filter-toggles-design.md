# Filter toggles in config + Params (2026-12-30)

## Goal

Expose every strategy gate as config thresholds + `enabled`/`require_*` flags (option C), wire the signal engine to honor them, and show the full list read-only on the Params tab.

## Defaults

Missing keys default to **current locked behavior** (filters on). Changing any flag changes `config_hash` and voids forward under §9.2.

## Config surface

| Gate | Keys | Off means |
|------|------|-----------|
| OR width vs ATR | `or_filter.enabled`, `w_atr_min`, `w_atr_max` | skip width band |
| OR volume ≥ avg | `or_filter.require_volume_vs_avg` | skip `or_volume_below_avg` |
| Impulse body/close | `impulse.require_body_shape`, body/close mins | skip body geometry |
| Impulse volume | `impulse.require_volume`, `volume_vs_avg_min` | skip slot volume check |
| VWAP slope | `impulse.require_vwap_slope`, `vwap_lookback_bars` | skip vw vs vwN |
| Close vs mid | `pullback.require_close_vs_mid` | no mid reject |
| Touch zone | `pullback.require_touch`, `touch_offset_w` | treat as always touched |
| PB vol < impulse | `pullback.require_volume_less` | skip volume compare |
| Max stop × W | `pullback.require_max_stop`, `max_stop_distance_w` | skip `stop_too_wide` |
| Day trade caps | `limits.max_trades_per_day`, `stop_after_winning_day` | already configurable; show on Params |

Out of scope (data/safety): calendar, gaps, incomplete OR, warmup.

## Params UI

Section FILTERS: each gate as name · on/off · threshold summary. Read-only.
