"""Live paper entry guards (§3.1 / §6.3 / §8.3) — pure helpers for testability."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from orb_pullback.calendar_events import EventCalendar
from orb_pullback.data.session import ET, session_open
from orb_pullback.live.state import LiveState
from orb_pullback.signals.engine import DayContext
from orb_pullback.signals.types import Trade


def should_latch_outage(*, stale: bool, missing_closed: bool) -> bool:
    """Any stale feed or closed-grid hole latches the session outage (§8.3)."""
    return bool(stale or missing_closed)


def calendar_is_current(cal: EventCalendar, session_date: date) -> bool:
    """§8.3: no trading without a current news calendar covering the session."""
    return cal.news_covers_session(session_date)


def apply_live_entry_guards(
    ctx: DayContext,
    state: LiveState,
    *,
    volumes_unreliable: bool,
    stale_now: bool,
    missing_closed: bool,
    now: datetime | None = None,
) -> tuple[DayContext, str]:
    """
    Mutate latch on `state` and return (ctx, block_reason).

    Outage latch sticks for the session once stale/hole is seen — recovering
    bars alone must not re-enable new entries without operator review marks.
    The latch leaves `ctx.trade_allowed` alone: the day is re-simulated from bars
    on every poll, so earlier positions and working orders must survive. New
    entries are refused via `entries_cutover_ts`.
    """
    if should_latch_outage(stale=stale_now, missing_closed=missing_closed):
        state.outage_latch = True
        state.gap_block_entries = True

    latched = state.outage_latch or state.gap_block_entries
    if latched and state.outage_latch_since is None:
        state.outage_latch_since = (now or datetime.now(tz=ET)).isoformat()
        # Wall clock runs ahead of the delayed feed, so cut at the first bar not yet seen.
        if state.last_closed_5m:
            cutover = datetime.fromisoformat(state.last_closed_5m) + timedelta(minutes=5)
        else:
            cutover = session_open(ctx.session_date)
        if missing_closed and ctx.first_gap_ts is not None:
            cutover = min(cutover, ctx.first_gap_ts)
        state.outage_entry_cutover = cutover.isoformat()

    if volumes_unreliable:
        ctx.trade_allowed = False
        ctx.exclude_reason = ctx.exclude_reason or "volumes_unreliable"
        return ctx, "volumes_unreliable"

    if latched:
        return ctx, "outage_latch" if state.outage_latch else "gap_block_entries"

    return ctx, ""


def entries_cutover_ts(state: LiveState) -> datetime | None:
    """Setups signaled at/after this time are not taken; None while not latched."""
    if not (state.outage_latch or state.gap_block_entries) or not state.outage_entry_cutover:
        return None
    return datetime.fromisoformat(state.outage_entry_cutover)


def mark_drawdown_warn(trades: list[Trade], warn_r: float = 10.0) -> None:
    """§6.3: mark trades once equity in R draws down `warn_r` from peak (in-place)."""
    peak = 0.0
    cum = 0.0
    for t in trades:
        cum += float(t.r_multiple)
        peak = max(peak, cum)
        if peak - cum >= warn_r:
            if "DD_WARN_10R" not in (t.marked or ""):
                t.marked = (t.marked + "|DD_WARN_10R").strip("|")
