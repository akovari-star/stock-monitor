"""Time-zone helpers.

Conventions used throughout the API ("display time", field ``t``):

* Intraday bars: unix seconds of the *exchange-local wall clock* expressed as if it were UTC.
  The chart library renders UTC, so the user sees exchange local time, DST included.
* Daily and longer bars: unix seconds of 00:00 UTC on the exchange-local trading date.

Both conventions live on the same axis, so drawings anchored on one interval
line up on another.
"""
from __future__ import annotations

import datetime as dt
from functools import lru_cache
from typing import Optional

import numpy as np
import pandas as pd

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    from backports.zoneinfo import ZoneInfo  # type: ignore

DAY = 86400


@lru_cache(maxsize=256)
def tz(name: Optional[str]):
    if not name:
        return dt.timezone.utc
    try:
        return ZoneInfo(name)
    except Exception:
        return dt.timezone.utc


def local_shift(ts: np.ndarray, tzname: Optional[str]) -> np.ndarray:
    """UTC epoch seconds -> exchange-local wall clock seconds (DST aware)."""
    if len(ts) == 0:
        return ts
    idx = pd.to_datetime(ts, unit="s", utc=True).tz_convert(tz(tzname))
    offs = np.array([o.total_seconds() if o is not None else 0 for o in (t.utcoffset() for t in idx)])
    return (ts + offs).astype(np.int64)


def local_date_epoch(ts: int, tzname: Optional[str]) -> int:
    """UTC epoch of 00:00 UTC on the exchange-local calendar date containing ``ts``."""
    d = dt.datetime.fromtimestamp(ts, tz(tzname)).date()
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp())


def utc_midnight(d: dt.date) -> int:
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp())


def today_local(tzname: Optional[str]) -> dt.date:
    return dt.datetime.now(tz(tzname)).date()
