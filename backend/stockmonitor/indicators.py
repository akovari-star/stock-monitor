"""Technical indicators (NumPy / Pandas).

All functions take pandas Series/DataFrames aligned on the same index and return
Series/DataFrames with NaN during the warm-up period. Definitions follow the
standard textbook formulas (Wilder smoothing for RSI/ATR/ADX).
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    """EMA seeded with the SMA of the first n values (as most charting packages do)."""
    s = s.astype(float)
    out = pd.Series(np.nan, index=s.index)
    vals = s.values
    valid = np.where(~np.isnan(vals))[0]
    if len(valid) < n:
        return out
    start = valid[0]
    seed_end = start + n
    if seed_end > len(vals):
        return out
    alpha = 2.0 / (n + 1)
    res = np.full(len(vals), np.nan)
    res[seed_end - 1] = np.nanmean(vals[start:seed_end])
    for i in range(seed_end, len(vals)):
        x = vals[i]
        res[i] = res[i - 1] if np.isnan(x) else alpha * x + (1 - alpha) * res[i - 1]
    return pd.Series(res, index=s.index)


def wilder(s: pd.Series, n: int) -> pd.Series:
    """Wilder's smoothing (RMA), seeded with the simple mean of the first n values."""
    vals = s.values.astype(float)
    res = np.full(len(vals), np.nan)
    valid = np.where(~np.isnan(vals))[0]
    if len(valid) < n:
        return pd.Series(res, index=s.index)
    start = valid[0]
    if start + n > len(vals):
        return pd.Series(res, index=s.index)
    res[start + n - 1] = np.nanmean(vals[start : start + n])
    for i in range(start + n, len(vals)):
        x = vals[i]
        res[i] = res[i - 1] if np.isnan(x) else (res[i - 1] * (n - 1) + x) / n
    return pd.Series(res, index=s.index)


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    gain = d.clip(lower=0)
    loss = -d.clip(upper=0)
    ag = wilder(gain.iloc[1:], n).reindex(close.index)
    al = wilder(loss.iloc[1:], n).reindex(close.index)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = ag / al
        out = 100 - 100 / (1 + rs)
    out[(al == 0) & (ag > 0)] = 100.0
    out[(al == 0) & (ag == 0)] = 50.0
    return out


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    m = ema(close, fast) - ema(close, slow)
    sig = ema(m, signal)
    return pd.DataFrame({"macd": m, "signal": sig, "hist": m - sig})


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    mid = sma(close, n)
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    return pd.DataFrame({"mid": mid, "upper": mid + k * sd, "lower": mid - k * sd})


def true_range(df: pd.DataFrame) -> pd.Series:
    pc = df["c"].shift(1)
    tr = pd.concat([df["h"] - df["l"], (df["h"] - pc).abs(), (df["l"] - pc).abs()], axis=1).max(axis=1)
    tr.iloc[0] = df["h"].iloc[0] - df["l"].iloc[0]
    return tr


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return wilder(true_range(df), n)


def adx(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    up = df["h"].diff()
    down = -df["l"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    tr = true_range(df)
    atr_ = wilder(tr.iloc[1:], n).reindex(df.index)
    pdi = 100 * wilder(plus_dm.iloc[1:], n).reindex(df.index) / atr_
    mdi = 100 * wilder(minus_dm.iloc[1:], n).reindex(df.index) / atr_
    with np.errstate(divide="ignore", invalid="ignore"):
        dx = 100 * (pdi - mdi).abs() / (pdi + mdi)
    adx_ = wilder(dx, n)
    return pd.DataFrame({"adx": adx_, "plus_di": pdi, "minus_di": mdi})


def stochastic(df: pd.DataFrame, k: int = 14, d: int = 3, smooth: int = 3) -> pd.DataFrame:
    ll = df["l"].rolling(k, min_periods=k).min()
    hh = df["h"].rolling(k, min_periods=k).max()
    with np.errstate(divide="ignore", invalid="ignore"):
        raw = 100 * (df["c"] - ll) / (hh - ll)
    kline = raw.rolling(smooth, min_periods=smooth).mean() if smooth > 1 else raw
    dline = kline.rolling(d, min_periods=d).mean()
    return pd.DataFrame({"k": kline, "d": dline})


def obv(df: pd.DataFrame) -> pd.Series:
    v = df["v"].fillna(0)
    direction = np.sign(df["c"].diff().fillna(0))
    return (direction * v).cumsum()


def vwap(df: pd.DataFrame, session_key: Optional[np.ndarray] = None) -> pd.Series:
    """Volume weighted average price. Intraday: reset each session (session_key = day number).
    Without session key it is cumulative over the whole frame (anchored VWAP)."""
    tp = (df["h"] + df["l"] + df["c"]) / 3
    v = df["v"].fillna(0)
    pv = tp * v
    if session_key is not None:
        g = pd.Series(session_key, index=df.index)
        cum_pv = pv.groupby(g).cumsum()
        cum_v = v.groupby(g).cumsum()
    else:
        cum_pv = pv.cumsum()
        cum_v = v.cumsum()
    with np.errstate(divide="ignore", invalid="ignore"):
        out = cum_pv / cum_v
    return out.where(cum_v > 0)


def ichimoku(df: pd.DataFrame, tenkan: int = 9, kijun: int = 26, senkou: int = 52) -> pd.DataFrame:
    """Ichimoku. Senkou spans are returned *unshifted*; the caller projects them
    ``kijun`` periods forward (the API does this with the bar time step)."""
    def mid(n):
        return (df["h"].rolling(n, min_periods=n).max() + df["l"].rolling(n, min_periods=n).min()) / 2

    t = mid(tenkan)
    k = mid(kijun)
    return pd.DataFrame(
        {
            "tenkan": t,
            "kijun": k,
            "span_a": (t + k) / 2,
            "span_b": mid(senkou),
            "chikou": df["c"],  # plotted kijun periods back
        }
    )


def fibonacci(df: pd.DataFrame, lookback: int = 0) -> Dict[str, float]:
    """Retracement levels between the highest high and lowest low of the window.
    Direction follows which extreme came last (up-move -> levels measured from the high)."""
    w = df if not lookback else df.iloc[-lookback:]
    if w.empty:
        return {}
    hi_i = int(np.nanargmax(w["h"].values))
    lo_i = int(np.nanargmax(-w["l"].values))
    hi = float(w["h"].iloc[hi_i])
    lo = float(w["l"].iloc[lo_i])
    rng = hi - lo
    up = hi_i > lo_i
    levels = {}
    for r in (0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0):
        levels[f"{r:.3f}"] = hi - rng * r if up else lo + rng * r
    levels["_high"] = hi
    levels["_low"] = lo
    levels["_high_t"] = int(w.index[hi_i])
    levels["_low_t"] = int(w.index[lo_i])
    return levels


def max_drawdown(close: pd.Series) -> Dict[str, float]:
    c = close.dropna()
    if c.empty:
        return {"max_dd_pct": 0.0}
    peak = c.cummax()
    dd = c / peak - 1
    trough_i = int(np.argmin(dd.values))
    peak_i = int(np.argmax(c.values[: trough_i + 1])) if trough_i > 0 else 0
    return {
        "max_dd_pct": float(dd.iloc[trough_i] * 100),
        "peak_t": int(c.index[peak_i]),
        "trough_t": int(c.index[trough_i]),
        "current_dd_pct": float(dd.iloc[-1] * 100),
    }


def pivots(df: pd.DataFrame, window: int = 5) -> Dict[str, List[int]]:
    """Indices of local maxima/minima: bar is the extreme of +-window bars (fractals)."""
    h = df["h"].values
    l = df["l"].values
    n = len(df)
    highs, lows = [], []
    for i in range(window, n - window):
        seg_h = h[i - window : i + window + 1]
        seg_l = l[i - window : i + window + 1]
        if h[i] == np.nanmax(seg_h) and np.sum(seg_h == h[i]) == 1:
            highs.append(i)
        if l[i] == np.nanmin(seg_l) and np.sum(seg_l == l[i]) == 1:
            lows.append(i)
    return {"highs": highs, "lows": lows}


# ---------------------------------------------------------------- API helper
OVERLAY = {"sma", "ema", "bb", "vwap", "ichimoku"}
OSCILLATOR = {"rsi", "macd", "atr", "adx", "stoch", "obv"}


def compute(df: pd.DataFrame, kind: str, params: dict, intraday: bool = False) -> Dict[str, pd.Series]:
    """Compute one indicator by name; returns named output lines."""
    c = df["c"]
    p = params or {}

    def ip(name, default, lo=1, hi=500):
        try:
            v = int(p.get(name, default))
        except (TypeError, ValueError):
            v = default
        return max(lo, min(hi, v))

    def fp(name, default, lo=0.1, hi=10.0):
        try:
            v = float(p.get(name, default))
        except (TypeError, ValueError):
            v = default
        return max(lo, min(hi, v))

    if kind == "sma":
        return {"value": sma(c, ip("period", 20))}
    if kind == "ema":
        return {"value": ema(c, ip("period", 20))}
    if kind == "rsi":
        return {"value": rsi(c, ip("period", 14))}
    if kind == "macd":
        m = macd(c, ip("fast", 12), ip("slow", 26), ip("signal", 9))
        return {k: m[k] for k in m}
    if kind == "bb":
        b = bollinger(c, ip("period", 20), fp("stddev", 2.0))
        return {k: b[k] for k in b}
    if kind == "atr":
        return {"value": atr(df, ip("period", 14))}
    if kind == "adx":
        a = adx(df, ip("period", 14))
        return {k: a[k] for k in a}
    if kind == "stoch":
        s = stochastic(df, ip("k", 14), ip("d", 3), ip("smooth", 3))
        return {k: s[k] for k in s}
    if kind == "obv":
        return {"value": obv(df)}
    if kind == "vwap":
        key = (df.index.values // 86400) if intraday else None
        return {"value": vwap(df, key)}
    if kind == "ichimoku":
        i = ichimoku(df, ip("tenkan", 9), ip("kijun", 26), ip("senkou", 52))
        return {k: i[k] for k in i}
    raise ValueError(f"unknown indicator {kind}")
