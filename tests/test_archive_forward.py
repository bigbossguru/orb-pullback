"""§9.2 void archives forward journals and day annotations."""

from __future__ import annotations

import json
from pathlib import Path

from orb_pullback.report.artifacts import archive_voided_forward_sample


def test_archive_voided_forward_moves_annotations_and_csvs(tmp_path, monkeypatch) -> None:
    reports = tmp_path / "reports"
    ann = reports / "annotations" / "MNQ" / "forward"
    ann.mkdir(parents=True)
    (ann / "2026-12-01.json").write_text(
        json.dumps({"rejects": [{"reason": "or_volume_below_avg"}]}),
        encoding="utf-8",
    )
    (reports / "trades_MNQ_forward.csv").write_text("date\n2026-12-01\n", encoding="utf-8")
    (reports / "rejects_MNQ_forward.csv").write_text("date,reason\n", encoding="utf-8")

    monkeypatch.setattr(
        "orb_pullback.report.artifacts.reports_dir",
        lambda: reports,
    )

    moved = archive_voided_forward_sample(stamp="TESTSTAMP")
    assert not (reports / "annotations" / "MNQ" / "forward").exists()
    assert (reports / "annotations" / "MNQ" / "forward_archived_TESTSTAMP").is_dir()
    assert (reports / "trades_MNQ_forward_archived_TESTSTAMP.csv").exists()
    assert (reports / "rejects_MNQ_forward_archived_TESTSTAMP.csv").exists()
    assert any("forward_archived_TESTSTAMP" in p for p in moved)
