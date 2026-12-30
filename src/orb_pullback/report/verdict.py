"""Section 9 forward-sample report and one-shot verdict."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from orb_pullback.atomic_io import atomic_write_json, atomic_write_text
from orb_pullback.config import config_hash, load_config
from orb_pullback.report.artifacts import history_sample
from orb_pullback.report.metrics import Metrics, compute_metrics, verdict
from orb_pullback.signals.types import Trade


def load_trades_csv(path: Path) -> list[Trade]:
    if not path.exists():
        return []
    df = pd.read_csv(path)
    trades: list[Trade] = []
    for _, r in df.iterrows():
        trades.append(
            Trade(
                date=pd.Timestamp(r["date"]).date(),
                side=r["side"],
                orh=float(r["orh"]),
                orl=float(r["orl"]),
                entry_time=pd.Timestamp(r["entry_time"]).to_pydatetime(),
                entry_price=float(r["entry_price"]),
                stop=float(r["stop"]),
                take=float(r["take"]),
                exit_time=pd.Timestamp(r["exit_time"]).to_pydatetime(),
                exit_price=float(r["exit_price"]),
                exit_reason=str(r["exit_reason"]),
                contracts=int(r["contracts"]),
                pnl_dollars=float(r["pnl_dollars"]),
                r_multiple=float(r["r_multiple"]),
                event_source=r["event_source"],
                marked=str(r.get("marked", "") or ""),
            )
        )
    return trades


def _verdict_freeze_path(instrument: str = "MNQ") -> Path:
    cfg = load_config()
    return Path(cfg["paths"]["reports_dir"]) / f"verdict_freeze_{instrument}.json"


def load_forward_trades(instrument: str = "MNQ") -> list[Trade]:
    """
    Official forward trades for §9.

    Once n reaches the verdict threshold, freeze the entry_time set so a later
    catch-up of an older day cannot change which trades are the first 200 (§9.5).
    """
    cfg = load_config()
    path = Path(cfg["paths"]["reports_dir"]) / f"trades_{instrument}_forward.csv"
    trades = load_trades_csv(path)
    need = int(cfg["verdict"]["min_forward_trades_mnq"])
    freeze = _verdict_freeze_path(instrument)
    if freeze.exists():
        keys = set(json.loads(freeze.read_text(encoding="utf-8")).get("entry_times", []))
        frozen = [t for t in trades if t.entry_time.isoformat() in keys]
        frozen.sort(key=lambda t: t.entry_time)
        return frozen[:need]
    selected = trades[:need]
    if len(trades) >= need:
        atomic_write_json(
            freeze,
            {
                "instrument": instrument,
                "n": need,
                "entry_times": [t.entry_time.isoformat() for t in selected],
                "config_hash": config_hash(source="locked"),
            },
        )
    return selected


def metrics_by_side(trades: list[Trade], samples: int, seed: int) -> dict[str, Metrics]:
    out: dict[str, Metrics] = {"all": compute_metrics(trades, samples, seed)}
    for side in ("long", "short"):
        out[side] = compute_metrics([t for t in trades if t.side == side], samples, seed)
    return out


def render_report_md(instrument: str, sample: str, metrics_map: dict[str, Metrics], verdict_text: str) -> str:
    m = metrics_map["all"]
    lines = [
        f"# ORB-Pullback report — {instrument} ({sample})",
        "",
        f"- config hash: `{config_hash()}`",
        f"- verdict: **{verdict_text}**",
        f"- n: {m.n}",
        f"- win rate: {m.win_rate:.2%}",
        f"- E: {m.expectancy_r:.4f} R",
        f"- 95% CI E: [{m.ci_low:.4f}, {m.ci_high:.4f}]",
        f"- profit factor: {m.profit_factor:.4f}",
        f"- max DD: {m.max_dd_r:.4f} R",
        f"- max loss streak: {m.max_loss_streak}",
        f"- total R: {m.total_r:.4f}",
        f"- total $: {m.total_dollars:.2f}",
        "",
        "## By direction",
    ]
    for side in ("long", "short"):
        s = metrics_map[side]
        lines.append(
            f"- {side}: n={s.n} E={s.expectancy_r:.4f}R PF={s.profit_factor:.3f} DD={s.max_dd_r:.3f}R"
        )
    lines += [
        "",
        "History sample must not be used for expectancy conclusions (§9.1).",
        "Verdict uses only the first 200 MNQ forward trades (§9.5).",
        "",
    ]
    return "\n".join(lines)


def write_section9_report(instrument: str = "MNQ", sample: str = "forward") -> Path:
    cfg = load_config()
    reports = Path(cfg["paths"]["reports_dir"])
    samples = int(cfg["verdict"]["bootstrap_samples"])
    seed = int(cfg["verdict"]["bootstrap_seed"])

    if sample == "forward":
        trades = load_forward_trades(instrument)
        vtext = verdict(compute_metrics(trades, samples, seed), cfg)
    else:
        trades = load_trades_csv(reports / f"trades_{instrument}_{sample}.csv")
        vtext = "История — выводы о матожидании запрещены (§9.1)"

    mmap = metrics_by_side(trades, samples, seed)
    md_path = reports / f"report_{instrument}_{sample}.md"
    atomic_write_text(md_path, render_report_md(instrument, sample, mmap, vtext))
    atomic_write_json(
        reports / f"report_{instrument}_{sample}.json",
        {
            "instrument": instrument,
            "sample": sample,
            "config_hash": config_hash(),
            "verdict": vtext,
            "metrics": {k: v.__dict__ for k, v in mmap.items()},
        },
    )
    return md_path


def main() -> None:
    cfg = load_config()
    history = history_sample()
    samples = (history,) if history != "history" else ("history", "forward")
    for sample in samples:
        for inst in cfg["instruments"]:
            if sample == "forward" and inst != "MNQ":
                continue
            path = write_section9_report(inst, sample)
            meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
            print(path, "->", meta["verdict"])


if __name__ == "__main__":
    main()
