from __future__ import annotations

from dataclasses import dataclass

from orb_pullback.dashboard.theme import TOKENS

_STAGE_SPEC: list[tuple[str, str, str]] = [
    ("days", "Days", TOKENS["blue"]),
    ("days_after_filter", "OR pass", TOKENS["blue"]),
    ("impulses", "Impulse", "#58a6ff"),
    ("signals", "Setup", TOKENS["accent"]),
    ("trades", "Trades", TOKENS["up"]),
]

CIRC = 2 * 3.141592653589793 * 14  # r=14 → ~87.96


@dataclass(frozen=True)
class FunnelStage:
    key: str
    label: str
    count: int
    share_of_base: float
    step_pct: float | None
    drop: int | None
    color: str


def normalize_funnel_stages(raw: dict) -> list[FunnelStage]:
    data = raw.get("funnel", raw) if isinstance(raw, dict) else {}
    base = int(data.get("days") or 0)
    stages: list[FunnelStage] = []
    prev: int | None = None
    for key, label, color in _STAGE_SPEC:
        count = int(data.get(key) or 0)
        share = (count / base) if base > 0 else 0.0
        step = (count / prev) if prev and prev > 0 else (1.0 if key == "days" else None)
        drop = (prev - count) if prev is not None else None
        stages.append(
            FunnelStage(
                key=key,
                label=label,
                count=count,
                share_of_base=share,
                step_pct=step,
                drop=drop,
                color=color,
            )
        )
        prev = count
    return stages


def _donut_svg(share: float, color: str) -> str:
    share = max(0.0, min(1.0, share))
    dash = share * CIRC
    gap = CIRC - dash
    return (
        f'<svg width="34" height="34" viewBox="0 0 36 36" aria-hidden="true">'
        f'<circle cx="18" cy="18" r="14" fill="none" stroke="{TOKENS["border"]}" stroke-width="4"/>'
        f'<circle cx="18" cy="18" r="14" fill="none" stroke="{color}" stroke-width="4" '
        f'stroke-dasharray="{dash:.2f} {gap:.2f}" stroke-linecap="round" transform="rotate(-90 18 18)"/>'
        f"</svg>"
    )


def funnel_donuts_html(stages: list[FunnelStage], *, width_px: int = 280) -> str:
    t = TOKENS
    e2e = stages[-1].share_of_base if stages else 0.0
    rows = []
    for i, s in enumerate(stages):
        meta = "base" if i == 0 else (
            f"{(s.step_pct or 0)*100:.0f}% · drop {s.drop}" if s.drop is not None else ""
        )
        label_color = t["up"] if s.key == "trades" else t["text"]
        rows.append(
            f'<div style="display:flex;align-items:center;gap:10px;">'
            f"{_donut_svg(s.share_of_base, s.color)}"
            f'<div style="flex:1;min-width:0;">'
            f'<div style="display:flex;justify-content:space-between;font-size:11px;">'
            f'<span style="color:{label_color}">{s.label}</span><span style="color:{label_color}">{s.count}</span>'
            f"</div>"
            f'<div style="color:{t["muted"]};font-size:9px;">{meta}</div>'
            f"</div></div>"
        )
    return (
        f'<div class="orb-panel orb-funnel" style="width:{width_px}px;max-width:100%;'
        f'display:flex;flex-direction:column;box-sizing:border-box;">'
        f'<div style="display:flex;justify-content:space-between;align-items:baseline;'
        f'margin-bottom:8px;width:100%;flex-shrink:0;">'
        f'<div class="orb-section-label" style="margin:0;">FUNNEL</div>'
        f'<div class="orb-muted2" style="font-size:10px;">e2e <span style="color:{t["text"]}">{e2e*100:.0f}%</span></div>'
        f"</div>"
        f'<div style="display:flex;flex-direction:column;gap:6px;width:100%;">{"".join(rows)}</div>'
        f"</div>"
    )
