"""Local candle accumulation (parquet), atomic writes."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from orb_pullback.atomic_io import atomic_write_bytes
from orb_pullback.config import load_config
from orb_pullback.data.session import ensure_et_index


def _root() -> Path:
    cfg = load_config()
    return Path(cfg["data"]["candles_dir"])


def candle_path(instrument: str, interval: str, d: date) -> Path:
    return _root() / instrument.lower() / interval / f"{d.isoformat()}.parquet"


def save_session(instrument: str, interval: str, d: date, df: pd.DataFrame, missing: list | None = None) -> Path:
    path = candle_path(instrument, interval, d)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = ensure_et_index(df).copy()
    out["missing_flag"] = False
    if missing:
        # Record gap timestamps in a sidecar list column on attrs via meta file instead of
        # inserting all-NA rows (avoids pandas concat warnings and sparse junk).
        out.attrs["missing_bars"] = [pd.Timestamp(m).isoformat() for m in missing]
    out = out.sort_index()
    # atomic parquet via temp buffer
    import io

    buf = io.BytesIO()
    out.to_parquet(buf, index=True)
    atomic_write_bytes(path, buf.getvalue())
    return path


def load_session(instrument: str, interval: str, d: date) -> pd.DataFrame | None:
    path = candle_path(instrument, interval, d)
    if not path.exists():
        return None
    df = pd.read_parquet(path)
    return ensure_et_index(df)


def list_saved_dates(instrument: str, interval: str) -> list[date]:
    folder = _root() / instrument.lower() / interval
    if not folder.exists():
        return []
    dates: list[date] = []
    for p in sorted(folder.glob("*.parquet")):
        dates.append(date.fromisoformat(p.stem))
    return dates


def load_range(instrument: str, interval: str, start: date, end: date) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for d in list_saved_dates(instrument, interval):
        if start <= d <= end:
            df = load_session(instrument, interval, d)
            if df is not None and not df.empty:
                frames.append(df)
    if not frames:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    out = pd.concat(frames).sort_index()
    return out[~out.index.duplicated(keep="last")]
