"""Session data quality checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from orb_pullback.data.session import align_to_grid, filter_rth


@dataclass
class QualityReport:
    date: date
    missing_5m: list[str] = field(default_factory=list)
    zero_volume_bars: int = 0
    anomalous_volume_bars: int = 0
    mismatch_1m_5m: list[str] = field(default_factory=list)
    volumes_unreliable: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def ok_for_trading_grid(self) -> bool:
        return len(self.missing_5m) == 0


def check_session(
    df_5m: pd.DataFrame,
    session_date: date,
    df_1m: pd.DataFrame | None = None,
    *,
    through: pd.Timestamp | None = None,
    complete_session: bool = True,
) -> QualityReport:
    """
    If `complete_session` is False (live intraday), only holes up to `through`
    (default: last present bar) count as missing — unfinished grid is not a gap.
    """
    report = QualityReport(date=session_date)
    rth = filter_rth(df_5m, session_date)
    if rth.empty:
        report.notes.append("no RTH bars")
        return report

    if through is None and not complete_session:
        through = rth.dropna(subset=["close"]).index.max() if "close" in rth.columns else rth.index.max()

    aligned, missing = align_to_grid(rth, session_date, through=None if complete_session else through)
    report.missing_5m = [ts.isoformat() for ts in missing]

    present = aligned.dropna(subset=["close"]) if "close" in aligned.columns else aligned.dropna(how="all")
    if present.empty:
        report.notes.append("no RTH bars")
        return report

    vol = present["volume"].fillna(0)
    report.zero_volume_bars = int((vol <= 0).sum())
    report.anomalous_volume_bars = int((vol < 0).sum())
    if len(present) >= 20 and report.zero_volume_bars > len(present) * 0.5:
        report.volumes_unreliable = True
        report.notes.append("volume field unreliable for OR/avg filters")
    if report.anomalous_volume_bars > 0:
        report.volumes_unreliable = True
        report.notes.append("negative volumes present")

    if df_1m is not None and not df_1m.empty:
        m1 = filter_rth(df_1m, session_date, bar_minutes=1)
        for ts, row in present.iterrows():
            window = m1[(m1.index >= ts) & (m1.index < ts + pd.Timedelta(minutes=5))]
            if window.empty:
                continue
            hi = float(window["high"].max())
            lo = float(window["low"].min())
            # 1 tick for MNQ/MES = 0.25
            if abs(hi - float(row["high"])) > 0.25 or abs(lo - float(row["low"])) > 0.25:
                report.mismatch_1m_5m.append(ts.isoformat())

    return report
