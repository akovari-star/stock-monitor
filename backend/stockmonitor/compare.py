"""Multi-instrument comparison with calendar alignment and currency conversion.

* Daily+ series are aligned on calendar dates (union of trading days). A missing day
  for one market (holiday, different calendar) carries the previous close forward.
  Comparison starts on the first date on which *every* instrument has a price.
* Intraday ranges (1D, 1W) are aligned on real UTC timestamps.
* Currency conversion multiplies each close by the daily FX close (``XXXYYY=X``) of the
  same date (previous available FX close on FX holidays). Minor units (GBp, ZAc, ILA)
  are converted to major units first.
* "Dividend adjusted" uses the source's adjusted close (splits + dividends).
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .marketdata import RANGES, MarketData
from .sources.base import SourceError, SymbolNotFound
from .timeutil import DAY, utc_midnight

MINOR_UNITS = {"GBp": ("GBP", 0.01), "GBX": ("GBP", 0.01), "ZAc": ("ZAR", 0.01), "ILA": ("ILS", 0.01)}
CURRENCIES = ("EUR", "USD", "CHF", "HUF")
MODES = ("price", "pct", "norm100")


def compare(
    md: MarketData,
    symbols: Sequence[str],
    range_code: str,
    mode: str = "pct",
    currency: Optional[str] = None,
    adjusted: bool = False,
) -> dict:
    if range_code not in RANGES:
        raise ValueError("invalid range")
    if mode not in MODES:
        raise ValueError("invalid mode")
    if currency is not None and currency not in CURRENCIES:
        raise ValueError("invalid currency")
    intraday = range_code in ("1D", "1W")
    interval = {"1D": "5m", "1W": "15m"}.get(range_code, "1d" if range_code in ("1M", "3M", "6M", "YTD", "1Y", "2Y") else "1wk")
    if range_code == "ALL":
        interval = "1mo"

    frames: Dict[str, pd.Series] = {}
    infos = []
    notes: List[str] = []
    stale = False
    for sym in symbols:
        inst = md.ensure_instrument(sym)
        df, st = md.get_frame(sym, interval, utc=intraday)
        stale = stale or st.stale
        if df.empty:
            notes.append(f"{sym}: no data")
            continue
        col = "ac" if adjusted and not intraday else "c"
        s = df[col].astype(float)
        cur = inst.get("currency") or ""
        factor = 1.0
        if cur in MINOR_UNITS:
            cur, factor = MINOR_UNITS[cur]
            s = s * factor
        if currency and cur and cur != currency:
            fx = _fx_series(md, cur, currency, intraday)
            if fx is None:
                notes.append(f"{sym}: FX {cur}->{currency} unavailable")
                continue
            if intraday:
                day_keys = (s.index.values // DAY) * DAY
                fx_vals = fx.reindex(sorted(set(fx.index) | set(day_keys))).ffill()
                s = pd.Series(s.values * fx_vals.reindex(day_keys).values, index=s.index)
            else:
                fx_al = fx.reindex(fx.index.union(s.index)).ffill().reindex(s.index)
                s = s * fx_al
        frames[sym] = s.dropna()
        infos.append({"symbol": sym, "name": inst.get("short_name") or inst.get("name") or sym,
                      "currency": currency or cur, "orig_currency": inst.get("currency")})

    if not frames:
        return {"series": [], "mode": mode, "currency": currency, "range": range_code, "notes": notes, "stale": stale}

    all_idx = sorted(set().union(*[set(s.index) for s in frames.values()]))
    aligned = pd.DataFrame({k: v[~v.index.duplicated(keep="last")] for k, v in frames.items()}).reindex(all_idx).ffill()
    # range window
    last_t = int(aligned.index[-1])
    start = _range_start(range_code, last_t, intraday)
    aligned = aligned[aligned.index >= start] if start is not None else aligned
    aligned = aligned.dropna(how="any")
    if aligned.empty:
        notes.append("no overlapping data")
        return {"series": [], "mode": mode, "currency": currency, "range": range_code, "notes": notes, "stale": stale}

    tz_display = None
    if intraday:
        inst0 = md.instrument(symbols[0]) or {}
        tz_display = inst0.get("timezone")
        from .timeutil import local_shift

        disp = local_shift(np.array(aligned.index, dtype=np.int64), tz_display)
    else:
        disp = np.array(aligned.index, dtype=np.int64)

    series = []
    for info in infos:
        sym = info["symbol"]
        if sym not in aligned:
            continue
        v = aligned[sym].values
        base = v[0]
        if mode == "pct":
            vals = (v / base - 1) * 100
        elif mode == "norm100":
            vals = v / base * 100
        else:
            vals = v
        series.append({
            **info,
            "points": [{"t": int(t), "v": float(x)} for t, x in zip(disp, vals)],
            "first": float(base),
            "last": float(v[-1]),
            "change_pct": float((v[-1] / base - 1) * 100),
        })
    return {"series": series, "mode": mode, "currency": currency, "range": range_code,
            "adjusted": adjusted and not intraday, "interval": interval, "notes": notes, "stale": stale}


def _range_start(range_code: str, last_t: int, intraday: bool) -> Optional[int]:
    _, days = RANGES[range_code]
    last_date = dt.datetime.utcfromtimestamp(last_t).date()
    if range_code == "1D":
        return last_t - DAY
    if days is None:
        return None
    if days == -1:
        return utc_midnight(dt.date(last_date.year, 1, 1))
    return utc_midnight(last_date - dt.timedelta(days=days))


def _fx_series(md: MarketData, cur: str, target: str, intraday: bool) -> Optional[pd.Series]:
    for sym, invert in ((f"{cur}{target}=X", False), (f"{target}{cur}=X", True)):
        try:
            md.ensure_instrument(sym)
            df, _ = md.get_frame(sym, "1d")
        except (SymbolNotFound, SourceError):
            continue
        if df.empty:
            continue
        s = df["c"].astype(float)
        return 1.0 / s if invert else s
    return None
