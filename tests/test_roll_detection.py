"""§3.3: roll detection must use continuous vs front-month compare when provided."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from orb_pullback.data.roll import detect_roll_for_session, find_roll_moment
from tests.conftest import make_session

ET = ZoneInfo("America/New_York")


def test_find_roll_moment_after_divergence() -> None:
    d = date(2026, 12, 14)
    # Continuous on old contract until 11:30, then spliced to new (~+276).
    cont_rows = [
        (9, 30, 100, 101, 99, 100, 1000),
        (9, 35, 100, 101, 99, 100.5, 1000),
        (11, 25, 100, 101, 99, 100, 1000),
        (11, 30, 376, 377, 375, 376, 1000),  # after splice
        (11, 35, 376, 377, 375, 376.5, 1000),
    ]
    front_rows = [
        (9, 30, 375, 376, 374, 375, 1000),
        (9, 35, 375, 376, 374, 375.5, 1000),
        (11, 25, 375, 376, 374, 375, 1000),
        (11, 30, 376, 377, 375, 376, 1000),
        (11, 35, 376, 377, 375, 376.5, 1000),
    ]
    cont = make_session(d, cont_rows)
    front = make_session(d, front_rows)
    ts = find_roll_moment(cont, front, tolerance=2.0)
    assert ts is not None
    assert ts.to_pydatetime().hour == 11 and ts.to_pydatetime().minute == 30


def test_detect_roll_uses_front_compare_without_jump() -> None:
    """Quiet splice still detected when front-month series is supplied (no 150pt bar jump)."""
    d = date(2026, 6, 15)  # not in KNOWN_INTRASESSION_ROLLS
    # Gradual-looking continuous that still diverges then matches front.
    cont_rows = [
        (9, 30, 200, 201, 199, 200, 1000),
        (10, 0, 200, 201, 199, 200.5, 1000),
        (10, 30, 200, 201, 199, 200, 1000),
        (11, 0, 250, 251, 249, 250, 1000),  # match front after "roll" (50pt < jump floor)
        (11, 30, 250, 251, 249, 250.5, 1000),
    ]
    front_rows = [
        (9, 30, 249, 250, 248, 249, 1000),
        (10, 0, 249, 250, 248, 249.5, 1000),
        (10, 30, 249, 250, 248, 249, 1000),
        (11, 0, 250, 251, 249, 250, 1000),
        (11, 30, 250, 251, 249, 250.5, 1000),
    ]
    cont = make_session(d, cont_rows)
    front = make_session(d, front_rows)
    # Jump heuristic alone must not fire (50 < 150).
    assert detect_roll_for_session("MNQ", d, cont, front_df=None) is False
    assert detect_roll_for_session("MNQ", d, cont, front_df=front) is True
