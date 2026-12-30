"""Persist funnel, day annotations, review pack, and summary for the dashboard."""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

from orb_pullback.atomic_io import atomic_write_json, atomic_write_text
from orb_pullback.config import config_hash, load_config
from orb_pullback.day_runner import DayRunResult
from orb_pullback.report.metrics import Metrics

EXPLORE_SAMPLE = "history_explore"


def history_sample() -> str:
    """Sample name for backtest writes: draft-config runs never touch official `history`."""
    explore = os.environ.get("ORB_EXPLORE_MODE", "").strip().lower() in {"1", "true", "yes"}
    draft = os.environ.get("ORB_CONFIG_SOURCE", "").strip().lower() == "runtime"
    return EXPLORE_SAMPLE if explore or draft else "history"


def reports_dir() -> Path:
    return Path(load_config()["paths"]["reports_dir"])


def annotations_dir(instrument: str, sample: str) -> Path:
    return reports_dir() / "annotations" / instrument / sample


def archive_voided_forward_sample(*, stamp: str | None = None) -> list[str]:
    """§9.2: archive forward journals + day annotations after a rules/config change.

    Returns paths that were renamed/moved. Does not touch history sample.
    """
    from datetime import datetime, timezone
    import shutil

    reports = reports_dir()
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    moved: list[str] = []

    for pattern in (
        "trades_*_forward.csv",
        "rejects_*_forward.csv",
        "funnel_*_forward.json",
        "summary_*_forward.json",
        "report_*_forward.md",
        "report_*_forward.json",
        "live_recalc_diff_*",
        "volume_halt_*_forward*",
        "verdict_freeze_*.json",
        "unrecoverable_days.csv",
    ):
        for path in reports.glob(pattern):
            if "_archived_" in path.name:
                continue
            if not path.is_file():
                continue
            dest = path.with_name(f"{path.stem}_archived_{stamp}{path.suffix}")
            path.rename(dest)
            moved.append(str(dest))

    ann_root = reports / "annotations"
    if ann_root.is_dir():
        for fwd in ann_root.glob("*/forward"):
            if not fwd.is_dir():
                continue
            dest = fwd.with_name(f"forward_archived_{stamp}")
            if dest.exists():
                shutil.rmtree(dest)
            fwd.rename(dest)
            moved.append(str(dest))

    # Reset forward day lock so catch-up can rebuild under the new rules.
    from orb_pullback.config import state_dir

    fl = state_dir() / "forward_lock.json"
    if fl.exists():
        dest = fl.with_name(f"forward_lock_archived_{stamp}.json")
        fl.rename(dest)
        moved.append(str(dest))

    return moved


def save_day_annotation(day: DayRunResult) -> Path:
    folder = annotations_dir(day.instrument, day.sample)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day.date.isoformat()}.json"
    atomic_write_json(path, day.to_annotation())
    return path


def load_day_annotation(instrument: str, sample: str, d: date) -> dict[str, Any] | None:
    path = annotations_dir(instrument, sample) / f"{d.isoformat()}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_funnel(instrument: str, sample: str, funnel: dict[str, int], extra: dict | None = None) -> Path:
    path = reports_dir() / f"funnel_{instrument}_{sample}.json"
    payload = {"instrument": instrument, "sample": sample, "funnel": funnel, **(extra or {})}
    atomic_write_json(path, payload)
    return path


def save_summary(
    *,
    instrument: str,
    sample: str,
    metrics: Metrics,
    funnel: dict[str, int],
    frequency_note: str,
    excluded_days: list[dict],
    account_skip_rate: float,
    verdict_text: str,
) -> Path:
    path = reports_dir() / f"summary_{instrument}_{sample}.json"
    atomic_write_json(
        path,
        {
            "instrument": instrument,
            "sample": sample,
            "config_hash": config_hash(),
            "frequency_note": frequency_note,
            "verdict": verdict_text,
            "account_skip_rate": account_skip_rate,
            "funnel": funnel,
            "excluded_days": excluded_days,
            "metrics": {
                "n": metrics.n,
                "win_rate": metrics.win_rate,
                "expectancy_r": metrics.expectancy_r,
                "ci_low": metrics.ci_low,
                "ci_high": metrics.ci_high,
                "profit_factor": metrics.profit_factor,
                "max_dd_r": metrics.max_dd_r,
                "max_loss_streak": metrics.max_loss_streak,
                "total_r": metrics.total_r,
                "total_dollars": metrics.total_dollars,
            },
        },
    )
    return path


def update_forward_summary(day: DayRunResult, *, block: str = "") -> None:
    """
    Keep summary/funnel JSON for the forward sample, one post-session day at a time.

    Counts are stored per date, so a retried recalc replaces its day instead of adding.
    """
    path = reports_dir() / f"summary_{day.instrument}_forward.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    days: dict[str, dict[str, Any]] = old.get("days", {})
    days[day.date.isoformat()] = {
        "days": 1,
        "days_after_filter": int(day.day_filter_passed),
        "impulses": len(day.impulses),
        "signals": len(day.setups),
        "orders": len(day.setups),
        "trades": len(day.trades),
        "excluded": block,
    }
    keys = ("days", "days_after_filter", "impulses", "signals", "orders", "trades")
    funnel = {k: sum(row[k] for row in days.values()) for k in keys}
    atomic_write_json(
        path,
        {
            "instrument": day.instrument,
            "sample": "forward",
            "config_hash": config_hash(source="locked"),
            "funnel": funnel,
            "excluded_days": [
                {"date": d, "reason": row["excluded"]} for d, row in sorted(days.items()) if row["excluded"]
            ],
            "days": days,
        },
    )
    save_funnel(day.instrument, "forward", funnel)


def build_review_pack(limit: int = 10) -> Path:
    """Up to 10 examples: trades first, then rejected setups with reasons (§10.3)."""
    cfg = load_config()
    rows: list[dict[str, Any]] = []
    reports = reports_dir()

    for instrument in cfg["instruments"]:
        trades_path = reports / f"trades_{instrument}_history.csv"
        if trades_path.exists():
            import pandas as pd

            df = pd.read_csv(trades_path)
            for _, r in df.iterrows():
                rows.append(
                    {
                        "kind": "trade",
                        "instrument": instrument,
                        "date": r["date"],
                        "side": r["side"],
                        "detail": f"entry={r['entry_price']} exit={r['exit_price']} R={r['r_multiple']} ({r['exit_reason']})",
                    }
                )

    if len(rows) < limit:
        for instrument in cfg["instruments"]:
            ann_dir = annotations_dir(instrument, "history")
            if not ann_dir.exists():
                continue
            for path in sorted(ann_dir.glob("*.json")):
                data = json.loads(path.read_text(encoding="utf-8"))
                for s in data.get("setups", []):
                    rows.append(
                        {
                            "kind": "setup",
                            "instrument": instrument,
                            "date": data["date"],
                            "side": s["side"],
                            "detail": f"signal={s['signal_time']} entry_stop={s['entry_stop']} stop={s['stop']}",
                        }
                    )
                for r in data.get("rejects", []):
                    if r.get("stage") in {"signal", "pullback", "order", "day_filter"}:
                        rows.append(
                            {
                                "kind": "reject",
                                "instrument": instrument,
                                "date": data["date"],
                                "side": "",
                                "detail": f"{r.get('stage')}:{r.get('reason')} {r.get('detail')}",
                            }
                        )
                if len(rows) >= limit:
                    break
            if len(rows) >= limit:
                break

    # Also pull from rejects CSV if still short
    if len(rows) < limit:
        import pandas as pd

        for instrument in cfg["instruments"]:
            rp = reports / f"rejects_{instrument}_history.csv"
            if not rp.exists():
                continue
            df = pd.read_csv(rp)
            interesting = df[df["stage"].isin(["day_filter", "signal", "pullback", "order", "day"])]
            for _, r in interesting.iterrows():
                rows.append(
                    {
                        "kind": "reject",
                        "instrument": instrument,
                        "date": r["date"],
                        "side": "",
                        "detail": f"{r['stage']}:{r['reason']} {r.get('detail','')}",
                    }
                )
                if len(rows) >= limit:
                    break
            if len(rows) >= limit:
                break

    pack = rows[:limit]
    path = reports / "manual_review_pack.json"
    atomic_write_json(
        path,
        {
            "count": len(pack),
            "note": "До 10 примеров для ручной проверки (§10.3): сделки, иначе отклонённые сетапы.",
            "items": pack,
        },
    )
    # also markdown for quick reading
    lines = ["# Manual review pack", ""]
    for i, item in enumerate(pack, 1):
        lines.append(
            f"{i}. [{item['kind']}] {item['instrument']} {item['date']} {item.get('side','')} — {item['detail']}"
        )
    atomic_write_text(reports / "manual_review_pack.md", "\n".join(lines) + "\n")
    return path
