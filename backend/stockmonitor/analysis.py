"""Deterministic technical summary.

Algorithm (documented in ARCHITECTURE.md, section "Technical rating"):

Each *scored* component yields a score in {-1, -0.5, 0, +0.5, +1} and has a fixed weight:

=====================  ======  ==========================================================
component              weight  rule
=====================  ======  ==========================================================
trend_short            1.0     close vs EMA20 and EMA20 slope over 5 bars (slope |x| ≤ 0.1 % = flat);
                               above&rising +1, above&flat +0.5, below&flat −0.5,
                               below&falling −1, conflicting 0 (same rule for all trends)
trend_medium           1.5     close vs SMA50 and SMA50 slope over 10 bars
trend_long             2.0     close vs SMA200 and SMA200 slope over 20 bars
ma_cross               1.0     SMA50 above/below SMA200 (golden/death cross state)
rsi                    1.0     RSI14 55–70 → +1, 30–45 → −1, else 0 (>70/<30 flagged only)
macd                   1.0     MACD line above/below signal line
adx                    1.0     ADX14 > 25: +1/−1 by +DI vs −DI, else 0
momentum               1.0     20-bar rate of change: > +2 % → +1, < −2 % → −1
breakout               1.0     close beyond prior 20-bar high/low (+/−1), else 0
obv                    0.5     OBV above/below its 20-bar SMA
=====================  ======  ==========================================================

``score = Σ(weight·s) / Σ(weight)`` over the components that have enough data,
so the score lies in [−1, +1]. Rating thresholds:
≤ −0.6 strongly negative, ≤ −0.2 negative, < +0.2 neutral, < +0.6 positive, else strongly positive.

Volatility, volume change, support/resistance, distance from the all-time high and
maximum drawdown are reported for context only and do not affect the score.
Nothing here is a forecast; the rating summarises the current state of the indicators.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import indicators as ind

WEIGHTS = {
    "trend_short": 1.0,
    "trend_medium": 1.5,
    "trend_long": 2.0,
    "ma_cross": 1.0,
    "rsi": 1.0,
    "macd": 1.0,
    "adx": 1.0,
    "momentum": 1.0,
    "breakout": 1.0,
    "obv": 0.5,
}

RATINGS = [
    (-0.6, "strong_negative"),
    (-0.2, "negative"),
    (0.2, "neutral"),
    (0.6, "positive"),
]

T = {
    "hu": {
        "strong_negative": "Erősen negatív",
        "negative": "Negatív",
        "neutral": "Semleges",
        "positive": "Pozitív",
        "strong_positive": "Erősen pozitív",
        "trend_short": "Rövid távú trend",
        "trend_medium": "Középtávú trend",
        "trend_long": "Hosszú távú trend",
        "ma_cross": "Golden / Death Cross",
        "rsi": "RSI (14)",
        "macd": "MACD (12, 26, 9)",
        "adx": "Trend erőssége (ADX 14)",
        "momentum": "Momentum (20 periódus)",
        "breakout": "Kitörés / letörés (20 periódus)",
        "obv": "Forgalom-trend (OBV)",
        "volatility": "Volatilitás",
        "volume": "Forgalom változása",
        "levels": "Támaszok és ellenállások",
        "ath": "Távolság a történelmi csúcstól",
        "drawdown": "Maximális visszaesés",
        "pivots": "Lokális szélsőértékek",
        "bollinger": "Bollinger-pozíció",
        "up": "emelkedő",
        "down": "csökkenő",
        "side": "oldalazó",
        "above": "felett",
        "below": "alatt",
        "close": "Záróár",
        "slope": "meredekség",
        "golden_state": "SMA50 az SMA200 felett (golden cross állapot)",
        "death_state": "SMA50 az SMA200 alatt (death cross állapot)",
        "recent_golden": "Golden cross {n} periódusa",
        "recent_death": "Death cross {n} periódusa",
        "overbought": "túlvett",
        "oversold": "túladott",
        "bull_zone": "emelkedő momentum-zóna",
        "bear_zone": "gyenge momentum-zóna",
        "neutral_zone": "semleges zóna",
        "macd_above": "MACD a jelzővonal felett",
        "macd_below": "MACD a jelzővonal alatt",
        "macd_cross_up": "emelkedő kereszteződés {n} periódusa",
        "macd_cross_down": "csökkenő kereszteződés {n} periódusa",
        "strong_trend": "erős trend",
        "weak_trend": "gyenge / nincs trend",
        "breakout_up": "kitörés a 20 periódusos maximum fölé",
        "breakout_down": "letörés a 20 periódusos minimum alá",
        "in_range": "a 20 periódusos sávon belül",
        "vol_confirm": "átlag feletti forgalommal",
        "vol_noconfirm": "forgalmi megerősítés nélkül",
        "obv_up": "OBV a 20 periódusos átlaga felett (akkumuláció)",
        "obv_down": "OBV a 20 periódusos átlaga alatt (disztribúció)",
        "hv": "Historikus volatilitás (20, évesítve)",
        "hv_median": "egyéves medián",
        "atr_pct": "ATR az árfolyam %-ában",
        "vol_ratio": "Utolsó 5 periódus átlagforgalma / 50 periódusos átlag",
        "support": "Támasz",
        "resistance": "Ellenállás",
        "touches": "érintés",
        "none_found": "nem azonosítható",
        "ath_text": "Történelmi csúcs (a letöltött adatokban)",
        "dd_text": "Legnagyobb visszaesés",
        "dd_current": "jelenlegi visszaesés a csúcstól",
        "last_high": "Utolsó lokális maximum",
        "last_low": "Utolsó lokális minimum",
        "bb_pos": "%B (0 = alsó sáv, 1 = felső sáv)",
        "bb_width": "sávszélesség",
        "insufficient": "Nincs elég adat",
        "ago": "periódusa",
    },
    "en": {
        "strong_negative": "Strongly negative",
        "negative": "Negative",
        "neutral": "Neutral",
        "positive": "Positive",
        "strong_positive": "Strongly positive",
        "trend_short": "Short-term trend",
        "trend_medium": "Medium-term trend",
        "trend_long": "Long-term trend",
        "ma_cross": "Golden / Death Cross",
        "rsi": "RSI (14)",
        "macd": "MACD (12, 26, 9)",
        "adx": "Trend strength (ADX 14)",
        "momentum": "Momentum (20 periods)",
        "breakout": "Breakout / breakdown (20 periods)",
        "obv": "Volume trend (OBV)",
        "volatility": "Volatility",
        "volume": "Volume change",
        "levels": "Support and resistance",
        "ath": "Distance from all-time high",
        "drawdown": "Maximum drawdown",
        "pivots": "Local extremes",
        "bollinger": "Bollinger position",
        "up": "rising",
        "down": "falling",
        "side": "flat",
        "above": "above",
        "below": "below",
        "close": "Close",
        "slope": "slope",
        "golden_state": "SMA50 above SMA200 (golden cross state)",
        "death_state": "SMA50 below SMA200 (death cross state)",
        "recent_golden": "Golden cross {n} periods ago",
        "recent_death": "Death cross {n} periods ago",
        "overbought": "overbought",
        "oversold": "oversold",
        "bull_zone": "bullish momentum zone",
        "bear_zone": "weak momentum zone",
        "neutral_zone": "neutral zone",
        "macd_above": "MACD above signal line",
        "macd_below": "MACD below signal line",
        "macd_cross_up": "bullish cross {n} periods ago",
        "macd_cross_down": "bearish cross {n} periods ago",
        "strong_trend": "strong trend",
        "weak_trend": "weak / no trend",
        "breakout_up": "breakout above the 20-period high",
        "breakout_down": "breakdown below the 20-period low",
        "in_range": "inside the 20-period range",
        "vol_confirm": "on above-average volume",
        "vol_noconfirm": "without volume confirmation",
        "obv_up": "OBV above its 20-period average (accumulation)",
        "obv_down": "OBV below its 20-period average (distribution)",
        "hv": "Historical volatility (20, annualised)",
        "hv_median": "1-year median",
        "atr_pct": "ATR as % of price",
        "vol_ratio": "Last 5 periods avg volume / 50-period average",
        "support": "Support",
        "resistance": "Resistance",
        "touches": "touches",
        "none_found": "none identified",
        "ath_text": "All-time high (in downloaded data)",
        "dd_text": "Largest drawdown",
        "dd_current": "current drawdown from peak",
        "last_high": "Last local high",
        "last_low": "Last local low",
        "bb_pos": "%B (0 = lower band, 1 = upper band)",
        "bb_width": "band width",
        "insufficient": "Not enough data",
        "ago": "periods ago",
    },
}

_DEC_RE = re.compile(r"(\d)\.(\d)")

ANNUALISE = {"1d": 252, "1wk": 52, "1mo": 12}


def rating_for(score: float) -> str:
    for th, name in RATINGS:
        if score <= th if th < 0 else score < th:
            return name
    return "strong_positive"


def _fmt(x: float, digits: int = 2) -> str:
    if x is None or not np.isfinite(x):
        return "–"
    ax = abs(x)
    if ax >= 1000:
        digits = 0 if ax >= 100000 else 1
    return f"{x:,.{digits}f}".replace(",", " ")


def _slope_pct(s: pd.Series, n: int) -> Optional[float]:
    if len(s) <= n or np.isnan(s.iloc[-1]) or np.isnan(s.iloc[-1 - n]) or s.iloc[-1 - n] == 0:
        return None
    return float((s.iloc[-1] / s.iloc[-1 - n] - 1) * 100)


def _bars_since_cross(a: pd.Series, b: pd.Series, lookback: int) -> Optional[tuple]:
    diff = (a - b).values
    n = len(diff)
    for i in range(n - 1, max(0, n - lookback) - 1, -1):
        if i == 0 or np.isnan(diff[i]) or np.isnan(diff[i - 1]):
            continue
        if diff[i] > 0 >= diff[i - 1]:
            return ("up", n - 1 - i)
        if diff[i] < 0 <= diff[i - 1]:
            return ("down", n - 1 - i)
    return None


def support_resistance(df: pd.DataFrame, price: float, atr_val: Optional[float], window: int = 5) -> Dict:
    """Cluster pivot highs/lows within max(0.5·ATR, 1 % of price) into levels."""
    pv = ind.pivots(df.iloc[-500:], window)
    sub = df.iloc[-500:]
    pts = [float(sub["h"].iloc[i]) for i in pv["highs"]] + [float(sub["l"].iloc[i]) for i in pv["lows"]]
    if not pts:
        return {"supports": [], "resistances": []}
    tol = max((atr_val or 0) * 0.5, price * 0.01)
    pts.sort()
    clusters: List[List[float]] = [[pts[0]]]
    for p in pts[1:]:
        if p - np.mean(clusters[-1]) <= tol:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    levels = [(float(np.mean(c)), len(c)) for c in clusters]
    supports = sorted([lv for lv in levels if lv[0] < price], key=lambda x: -x[0])[:3]
    resist = sorted([lv for lv in levels if lv[0] > price], key=lambda x: x[0])[:3]
    return {
        "supports": [{"price": p, "touches": n} for p, n in supports],
        "resistances": [{"price": p, "touches": n} for p, n in resist],
    }


def analyze(df: pd.DataFrame, interval: str = "1d", lang: str = "en") -> dict:
    tr = T.get(lang, T["en"])
    df = df.dropna(subset=["c"])
    out_items: List[dict] = []
    scores: Dict[str, float] = {}
    n = len(df)
    if n < 30:
        return {"interval": interval, "bars": n, "score": None, "rating": None,
                "rating_label": tr["insufficient"], "items": [], "weights": WEIGHTS}
    c = df["c"]
    price = float(c.iloc[-1])

    def add(cid: str, score: Optional[float], summary: str, details: List[str], scored: bool = True):
        if scored and score is not None:
            scores[cid] = score
        out_items.append({
            "id": cid,
            "title": tr.get(cid, cid),
            "score": score if scored else None,
            "weight": WEIGHTS.get(cid) if scored else None,
            "summary": summary,
            "details": details,
        })

    # --- trends
    for cid, ma, period, sl in (("trend_short", "ema", 20, 5), ("trend_medium", "sma", 50, 10), ("trend_long", "sma", 200, 20)):
        if n < period + sl:
            add(cid, None, tr["insufficient"], [f"{n} < {period + sl}"])
            continue
        m = ind.ema(c, period) if ma == "ema" else ind.sma(c, period)
        mv = float(m.iloc[-1])
        slope = _slope_pct(m, sl)
        dist = (price / mv - 1) * 100
        pos = "above" if price > mv else "below"
        direction = "up" if (slope or 0) > 0.1 else ("down" if (slope or 0) < -0.1 else "side")
        # above & rising +1, below & falling −1, flat MA ±0.5 by side, conflicting signals 0
        s = {
            ("above", "up"): 1.0, ("above", "side"): 0.5, ("above", "down"): 0.0,
            ("below", "up"): 0.0, ("below", "side"): -0.5, ("below", "down"): -1.0,
        }[(pos, direction)]
        label = f"{ma.upper()}{period}"
        add(cid, s, f"{tr[direction]} ({tr['close']} {tr[pos]} {label})",
            [f"{tr['close']}: {_fmt(price)}; {label}: {_fmt(mv)} ({dist:+.2f}%)",
             f"{label} {tr['slope']} {sl}: {slope:+.2f}%" if slope is not None else ""])

    # --- golden / death cross
    if n >= 210:
        s50, s200 = ind.sma(c, 50), ind.sma(c, 200)
        st = s50.iloc[-1] > s200.iloc[-1]
        cross = _bars_since_cross(s50, s200, 60)
        det = [f"SMA50: {_fmt(float(s50.iloc[-1]))}; SMA200: {_fmt(float(s200.iloc[-1]))}"]
        if cross:
            det.append(tr["recent_golden" if cross[0] == "up" else "recent_death"].format(n=cross[1]))
        add("ma_cross", 1.0 if st else -1.0, tr["golden_state" if st else "death_state"], det)
    else:
        add("ma_cross", None, tr["insufficient"], [f"{n} < 210"])

    # --- RSI
    r = ind.rsi(c, 14)
    rv = float(r.iloc[-1])
    if rv > 70:
        s, zone = 0.0, "overbought"
    elif rv < 30:
        s, zone = 0.0, "oversold"
    elif rv >= 55:
        s, zone = 1.0, "bull_zone"
    elif rv <= 45:
        s, zone = -1.0, "bear_zone"
    else:
        s, zone = 0.0, "neutral_zone"
    add("rsi", s, f"{rv:.1f} – {tr[zone]}", [f"RSI14 = {rv:.1f}; 5: {float(r.iloc[-6]):.1f}" if n > 6 else ""])

    # --- MACD
    m = ind.macd(c)
    if not np.isnan(m["signal"].iloc[-1]):
        above = m["macd"].iloc[-1] > m["signal"].iloc[-1]
        det = [f"MACD: {_fmt(float(m['macd'].iloc[-1]), 3)}; signal: {_fmt(float(m['signal'].iloc[-1]), 3)}; hist: {_fmt(float(m['hist'].iloc[-1]), 3)}"]
        cross = _bars_since_cross(m["macd"], m["signal"], 30)
        if cross:
            det.append(tr["macd_cross_up" if cross[0] == "up" else "macd_cross_down"].format(n=cross[1]))
        add("macd", 1.0 if above else -1.0, tr["macd_above" if above else "macd_below"], det)
    else:
        add("macd", None, tr["insufficient"], [])

    # --- ADX
    a = ind.adx(df, 14)
    av = a["adx"].iloc[-1]
    if not np.isnan(av):
        pdi, mdi = float(a["plus_di"].iloc[-1]), float(a["minus_di"].iloc[-1])
        strong = av > 25
        s = (1.0 if pdi > mdi else -1.0) if strong else 0.0
        add("adx", s, f"{av:.1f} – {tr['strong_trend' if strong else 'weak_trend']}",
            [f"ADX: {av:.1f}; +DI: {pdi:.1f}; −DI: {mdi:.1f}"])
    else:
        add("adx", None, tr["insufficient"], [])

    # --- momentum
    if n > 21:
        roc = float((c.iloc[-1] / c.iloc[-21] - 1) * 100)
        s = 1.0 if roc > 2 else (-1.0 if roc < -2 else 0.0)
        det = [f"ROC20: {roc:+.2f}%"]
        if n > 64:
            det.append(f"ROC63: {float((c.iloc[-1] / c.iloc[-64] - 1) * 100):+.2f}%")
        add("momentum", s, f"{roc:+.2f}%", det)

    # --- breakout
    if n > 22:
        prior = df.iloc[-21:-1]
        hh, ll = float(prior["h"].max()), float(prior["l"].min())
        vol = df["v"].fillna(0)
        avg_v = float(vol.iloc[-21:-1].mean()) if vol.iloc[-21:-1].sum() > 0 else 0.0
        vr = float(vol.iloc[-1]) / avg_v if avg_v > 0 else None
        conf = vr is not None and vr >= 1.5
        if price > hh:
            s, key = 1.0, "breakout_up"
        elif price < ll:
            s, key = -1.0, "breakout_down"
        else:
            s, key = 0.0, "in_range"
        det = [f"20H: {_fmt(hh)}; 20L: {_fmt(ll)}; {tr['close']}: {_fmt(price)}"]
        if s != 0 and vr is not None:
            det.append(f"{tr['vol_confirm' if conf else 'vol_noconfirm']} ({vr:.2f}×)")
        add("breakout", s, tr[key], det)

    # --- OBV
    if df["v"].fillna(0).sum() > 0 and n > 25:
        o = ind.obv(df)
        osma = ind.sma(o, 20)
        up = o.iloc[-1] > osma.iloc[-1]
        add("obv", 0.5 if up else -0.5, tr["obv_up" if up else "obv_down"], [])

    # --- context (not scored)
    lr = np.log(c / c.shift(1)).dropna()
    ann = ANNUALISE.get(interval, 252)
    at = ind.atr(df, 14)
    atr_v = float(at.iloc[-1]) if not np.isnan(at.iloc[-1]) else None
    if len(lr) > 25:
        hv = lr.rolling(20).std() * np.sqrt(ann) * 100
        hv_now = float(hv.iloc[-1])
        hv_med = float(hv.iloc[-ann:].median())
        det = [f"{tr['hv']}: {hv_now:.1f}% ({tr['hv_median']}: {hv_med:.1f}%)"]
        if atr_v:
            det.append(f"ATR14: {_fmt(atr_v)} ({tr['atr_pct']}: {atr_v / price * 100:.2f}%)")
        add("volatility", None, f"{hv_now:.1f}%", det, scored=False)

    vol = df["v"].replace(0, np.nan)
    if vol.notna().sum() > 55:
        v5 = float(vol.iloc[-5:].mean())
        v50 = float(vol.iloc[-50:].mean())
        add("volume", None, f"{v5 / v50:.2f}×", [f"{tr['vol_ratio']}: {v5 / v50:.2f}"], scored=False)

    sr = support_resistance(df, price, atr_v)
    det = []
    for lv in sr["resistances"][::-1]:
        det.append(f"{tr['resistance']}: {_fmt(lv['price'])} ({lv['touches']} {tr['touches']}, {(lv['price'] / price - 1) * 100:+.2f}%)")
    for lv in sr["supports"]:
        det.append(f"{tr['support']}: {_fmt(lv['price'])} ({lv['touches']} {tr['touches']}, {(lv['price'] / price - 1) * 100:+.2f}%)")
    add("levels", None, f"{len(sr['supports'])} / {len(sr['resistances'])}" if det else tr["none_found"], det, scored=False)

    pv = ind.pivots(df, 5)
    det = []
    if pv["highs"]:
        i = pv["highs"][-1]
        det.append(f"{tr['last_high']}: {_fmt(float(df['h'].iloc[i]))} ({n - 1 - i} {tr['ago']})")
    if pv["lows"]:
        i = pv["lows"][-1]
        det.append(f"{tr['last_low']}: {_fmt(float(df['l'].iloc[i]))} ({n - 1 - i} {tr['ago']})")
    add("pivots", None, "", det, scored=False)

    b = ind.bollinger(c)
    if not np.isnan(b["upper"].iloc[-1]):
        width = float(b["upper"].iloc[-1] - b["lower"].iloc[-1])
        pb = (price - float(b["lower"].iloc[-1])) / width if width else 0.5
        add("bollinger", None, f"%B {pb:.2f}", [f"{tr['bb_pos']}: {pb:.2f}; {tr['bb_width']}: {width / float(b['mid'].iloc[-1]) * 100:.2f}%"], scored=False)

    ath = float(df["h"].max())
    add("ath", None, f"{(price / ath - 1) * 100:+.2f}%", [f"{tr['ath_text']}: {_fmt(ath)}"], scored=False)

    dd = ind.max_drawdown(c)
    add("drawdown", None, f"{dd['max_dd_pct']:.2f}%",
        [f"{tr['dd_text']}: {dd['max_dd_pct']:.2f}%", f"{tr['dd_current']}: {dd.get('current_dd_pct', 0):.2f}%"], scored=False)

    for it in out_items:
        it["details"] = [d for d in it["details"] if d]
        if lang == "hu":  # Hungarian decimal comma
            it["summary"] = _DEC_RE.sub(r"\1,\2", it["summary"])
            it["details"] = [_DEC_RE.sub(r"\1,\2", d) for d in it["details"]]

    total_w = sum(WEIGHTS[k] for k in scores)
    score = sum(WEIGHTS[k] * v for k, v in scores.items()) / total_w if total_w else None
    rating = rating_for(score) if score is not None else None
    return {
        "interval": interval,
        "bars": n,
        "last_t": int(df.index[-1]),
        "price": price,
        "score": round(score, 3) if score is not None else None,
        "rating": rating,
        "rating_label": tr[rating] if rating else tr["insufficient"],
        "items": out_items,
        "levels": sr,
        "weights": WEIGHTS,
    }
