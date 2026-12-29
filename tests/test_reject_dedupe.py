"""Reject journal append must not duplicate rows on retry."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from orb_pullback.report.journals import write_rejects
from orb_pullback.signals.types import Reject


def test_write_rejects_append_dedupes(tmp_path: Path) -> None:
    path = tmp_path / "rejects.csv"
    r = Reject(date(2026, 12, 1), "order", "order_expired_unfilled", {"signal": "x"})
    write_rejects(path, [r], "MNQ", append=True)
    write_rejects(path, [r], "MNQ", append=True)
    text = path.read_text(encoding="utf-8").strip().splitlines()
    # header + one data row
    assert len(text) == 2
