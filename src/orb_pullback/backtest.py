"""Backtest orchestrator — shared signal/execution path with live."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from orb_pullback.calendar_events import EventCalendar
from orb_pullback.config import load_config
from orb_pullback.data.loader import fetch_instrument_bars
from orb_pullback.data.quality import check_session
from orb_pullback.data.roll import detect_roll_for_session
from orb_pullback.data.session import align_to_grid, filter_rth
from orb_pullback.data.store import list_saved_dates, load_range, save_session
from orb_pullback.day_runner import DayRunResult, run_day
from orb_pullback.indicators.atr import atr_series_for_sessions
from orb_pullback.indicators.avg_volume import average_volumes
from orb_pullback.report.artifacts import (
    build_review_pack,
    save_day_annotation,
    save_funnel,
    save_summary,
)
from orb_pullback.report.journals import write_rejects, write_trades
from orb_pullback.report.metrics import Metrics, compute_metrics, verdict
from orb_pullback.risk.sizing import contracts_for_setup
from orb_pullback.signals.engine import DayContext
from orb_pullback.signals.types import Reject, Trade


@dataclass
class Funnel:
    days: int = 0
    days_after_filter: int = 0
    impulses: int = 0
    signals: int = 0
    orders: int = 0
    trades: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "days": self.days,
            "days_after_filter": self.days_after_filter,
            "impulses": self.impulses,
            "signals": self.signals,
            "orders": self.orders,
            "trades": self.trades,
        }


@dataclass
class BacktestResult:
    instrument: str
    trades: list[Trade] = field(default_factory=list)
    rejects: list[Reject] = field(default_factory=list)
    funnel: Funnel = field(default_factory=Funnel)
    metrics: Metrics | None = None
    excluded_days: list[dict] = field(default_factory=list)
    day_results: dict[date, DayRunResult] = field(default_factory=dict)
    account_skip_rate: float = 0.0
    frequency_note: str = ""


def _session_dates_from_df(df: pd.DataFrame) -> list[date]:
    if df.empty:
        return []
    return sorted({ts.date() for ts in df.index})


def prepare_history(instrument: str, *, force_fetch: bool = False) -> pd.DataFrame:
    cfg = load_config()
    start = date.fromisoformat(cfg["data"]["history_start"])
    end = date.today()
    saved = list_saved_dates(instrument, "5m")
    if force_fetch or not saved:
        df5 = fetch_instrument_bars(instrument, "5m", start, end)
        start_1m = max(start, end - timedelta(days=29))
        df1 = fetch_instrument_bars(instrument, "1m", start_1m, end)
        cal = EventCalendar()
        for d in _session_dates_from_df(df5):
            day5 = filter_rth(df5, d)
            if day5.dropna(subset=["close"]).empty:
                continue
            aligned, missing = align_to_grid(day5, d)
            present = aligned.dropna(subset=["close"])
            if present.empty:
                continue
            if missing:
                cal.mark_missing_bars(d)
            if detect_roll_for_session(instrument, d, day5):
                cal.mark_roll_day(d)
            save_session(instrument, "5m", d, present, missing)
            day1 = filter_rth(df1, d)
            if not day1.empty:
                save_session(instrument, "1m", d, day1, None)
        return df5
    return load_range(instrument, "5m", start, end)


def _frequency_note(funnel: Funnel) -> str:
    n_days = max(1, funnel.days)
    events = funnel.trades or funnel.signals or funnel.impulses
    label = (
        "сделок"
        if funnel.trades
        else "сигналов"
        if funnel.signals
        else "импульсов"
        if funnel.impulses
        else "событий"
    )
    per_year = events / n_days * 252
    if per_year <= 0:
        return (
            "Сделок/сигналов нет на доступных ~60 днях Yahoo 5m — "
            "частота согласуется с оценкой ТЗ (~12 сделок/год → 200 займут >10 лет)."
        )
    trade_proxy = funnel.trades if funnel.trades else max(1, events) * 0.25
    trades_per_year = (trade_proxy / n_days * 252) if not funnel.trades else per_year
    years_200 = 200 / trades_per_year if trades_per_year else float("inf")
    return (
        f"{label.capitalize()}: {events} за {n_days} сессий (~{per_year:.1f}/год). "
        f"Оценка срока на 200 сделок MNQ: ~{years_200:.0f} лет "
        f"(грубо; Yahoo 5m≈60д, история короткая)."
    )


def run_backtest(instrument: str | None = None, *, sample: str = "history") -> BacktestResult:
    cfg = load_config()
    instrument = instrument or cfg["primary_instrument"]
    inst = cfg["instruments"][instrument]
    tick = float(inst["tick_size"])
    point = float(inst["point_value"])
    commission = float(cfg["costs"]["commission_per_contract_per_side"])
    slip = int(cfg["costs"]["slippage_ticks"])

    df5 = prepare_history(instrument)
    start = date.fromisoformat(cfg["data"]["history_start"])
    end = date.today()
    df1 = load_range(instrument, "1m", start, end)

    cal = EventCalendar()
    result = BacktestResult(instrument=instrument)
    dates = _session_dates_from_df(df5)
    result.funnel.days = len(dates)

    for d in dates:
        day5 = filter_rth(df5, d)
        _, missing = align_to_grid(day5, d)
        if missing:
            cal.mark_missing_bars(d)
        if detect_roll_for_session(instrument, d, day5):
            cal.mark_roll_day(d)

    atr_eligible = [d for d in dates if not cal.is_excluded(d, "atr")[0]]
    atr_map = atr_series_for_sessions(df5, atr_eligible, period=int(cfg["atr"]["period"]))
    avg_eligible_all = [d for d in dates if not cal.is_excluded(d, "avg_volume")[0]]

    equity = float(cfg["account_sim"]["starting_equity"])
    skipped = 0
    considered = 0
    peak_r = 0.0
    cum_r = 0.0
    warmup = int(cfg["warmup"]["eligible_sessions"])
    eligible_trade_seen = 0

    for d in dates:
        excl, reason = cal.is_excluded(d, "trade")
        day5 = filter_rth(df5, d)
        q = check_session(day5, d, filter_rth(df1, d) if not df1.empty else None)
        if q.volumes_unreliable:
            result.rejects.append(Reject(d, "quality", "volumes_unreliable", {"notes": q.notes}))
            result.excluded_days.append({"date": d.isoformat(), "reason": "volumes_unreliable"})
            continue
        if q.missing_5m:
            cal.mark_missing_bars(d)
            excl, reason = True, "MISSING_BARS"

        atr = atr_map.get(d)
        prior_avg = [x for x in avg_eligible_all if x < d]
        avg_or, avg_slots = average_volumes(
            df5, prior_avg, lookback=int(cfg["avg_volume"]["lookback_sessions"])
        )
        gap_before = bool(q.missing_5m)

        if excl:
            result.excluded_days.append({"date": d.isoformat(), "reason": reason})
            result.rejects.append(Reject(d, "day", f"excluded:{reason}", {}))
            continue

        eligible_trade_seen += 1
        if eligible_trade_seen <= warmup:
            result.rejects.append(Reject(d, "warmup", "warmup_sessions", {"n": eligible_trade_seen}))
            continue

        if atr is None or atr <= 0:
            result.rejects.append(Reject(d, "day", "atr_unavailable", {}))
            continue

        ctx = DayContext(
            session_date=d,
            atr=float(atr),
            avg_or_volume=avg_or,
            avg_slot_volume=avg_slots,
            tick_size=tick,
            trade_allowed=True,
            exclude_reason="",
            gap_before_entry=gap_before,
        )
        bars1 = filter_rth(df1, d) if not df1.empty else None
        day_run = run_day(
            instrument=instrument,
            session_date=d,
            bars_5m=day5,
            bars_1m=bars1,
            ctx=ctx,
            sample=sample,
        )
        result.day_results[d] = day_run
        result.rejects.extend(day_run.rejects)
        save_day_annotation(day_run)

        if day_run.day_filter_passed:
            result.funnel.days_after_filter += 1
        result.funnel.impulses += len(day_run.impulses)
        result.funnel.signals += len(day_run.setups)
        result.funnel.orders += len(day_run.setups)

        for setup in day_run.setups:
            considered += 1
            acct_n = contracts_for_setup(
                setup,
                equity,
                risk_fraction=float(cfg["account_sim"]["risk_fraction"]),
                point_value=point,
                commission_per_side=commission,
                slip_ticks=slip,
                tick_size=tick,
            )
            if acct_n == 0:
                skipped += 1

        for trade in day_run.trades:
            result.trades.append(trade)
            result.funnel.trades += 1
            cum_r += trade.r_multiple
            peak_r = max(peak_r, cum_r)
            if peak_r - cum_r >= float(cfg["limits"]["drawdown_warn_r"]):
                trade.marked = (trade.marked + "|DD_WARN_10R").strip("|")
            equity += trade.pnl_dollars

    result.account_skip_rate = (skipped / considered) if considered else 0.0
    result.metrics = compute_metrics(
        result.trades,
        samples=int(cfg["verdict"]["bootstrap_samples"]),
        seed=int(cfg["verdict"]["bootstrap_seed"]),
    )
    result.frequency_note = _frequency_note(result.funnel)

    reports = Path(cfg["paths"]["reports_dir"])
    write_trades(reports / f"trades_{instrument}_{sample}.csv", result.trades, instrument, sample)
    write_rejects(reports / f"rejects_{instrument}_{sample}.csv", result.rejects, instrument)
    save_funnel(instrument, sample, result.funnel.as_dict(), {"frequency_note": result.frequency_note})
    save_summary(
        instrument=instrument,
        sample=sample,
        metrics=result.metrics,
        funnel=result.funnel.as_dict(),
        frequency_note=result.frequency_note,
        excluded_days=result.excluded_days,
        account_skip_rate=result.account_skip_rate,
        verdict_text=verdict(result.metrics, cfg) if sample == "forward" else "История — выводы о матожидании запрещены (§9.1)",
    )
    return result


def main() -> None:
    cfg = load_config()
    for inst in cfg["instruments"]:
        print(f"=== Backtest {inst} ===")
        res = run_backtest(inst)
        m = res.metrics
        assert m is not None
        print(res.frequency_note)
        print(
            f"trades={m.n} win={m.win_rate:.2%} E={m.expectancy_r:.3f}R "
            f"CI=[{m.ci_low:.3f},{m.ci_high:.3f}] PF={m.profit_factor:.2f} DD={m.max_dd_r:.2f}R"
        )
        print("verdict:", verdict(m, cfg))
        print("funnel:", res.funnel)
        print("account skip rate:", round(res.account_skip_rate, 3))
    pack = build_review_pack(10)
    print("manual review pack:", pack)


if __name__ == "__main__":
    main()
