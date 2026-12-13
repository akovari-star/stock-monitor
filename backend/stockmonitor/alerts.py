"""Server-side price alerts.

Duplicate suppression:
* Level conditions (price above/below, RSI in range, drawdown) are *edge triggered*:
  an alert fires when its condition turns true, then disarms until the condition
  has been false again (re-arm), so a price hovering above a level fires once.
* Event conditions (MA/MACD crosses, new 52-week extremes, daily % move) carry a
  dedupe key (bar time / trading date); the UNIQUE(alert_id, dedupe_key) index
  guarantees one notification per event.
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from . import indicators as ind
from .config import Settings
from .db import Database, now
from .marketdata import MarketData
from .notify import send_email
from .sources.base import SourceError
from .timeutil import local_date_epoch

log = logging.getLogger(__name__)

KINDS = ("price_above", "price_below", "change_pct", "rsi", "ma_cross", "macd_cross", "new_52w", "drawdown")


def validate_params(kind: str, p: dict) -> dict:
    """Normalise and validate alert parameters; raises ValueError."""
    if kind not in KINDS:
        raise ValueError("unknown alert kind")
    p = dict(p or {})

    def num(name, lo=None, hi=None, default=None):
        v = p.get(name, default)
        if v is None:
            raise ValueError(f"missing {name}")
        v = float(v)
        if not np.isfinite(v) or (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError(f"invalid {name}")
        return v

    if kind in ("price_above", "price_below"):
        return {"value": num("value", 0)}
    if kind == "change_pct":
        d = p.get("direction", "any")
        if d not in ("any", "up", "down"):
            raise ValueError("invalid direction")
        return {"threshold": num("threshold", 0.01, 100), "direction": d}
    if kind == "rsi":
        lo, hi = num("low", 0, 100, 0), num("high", 0, 100, 30)
        if lo >= hi:
            raise ValueError("low must be < high")
        return {"low": lo, "high": hi, "period": int(num("period", 2, 100, 14))}
    if kind == "ma_cross":
        fast = p.get("fast", "price")
        if fast != "price":
            fast = int(num("fast", 1, 400))
        slow = int(num("slow", 2, 400, 50))
        mtype = p.get("type", "sma")
        if mtype not in ("sma", "ema"):
            raise ValueError("invalid type")
        d = p.get("direction", "any")
        if d not in ("any", "up", "down"):
            raise ValueError("invalid direction")
        if fast != "price" and fast >= slow:
            raise ValueError("fast must be < slow")
        return {"fast": fast, "slow": slow, "type": mtype, "direction": d}
    if kind == "macd_cross":
        d = p.get("direction", "any")
        if d not in ("any", "up", "down"):
            raise ValueError("invalid direction")
        return {"direction": d, "fast": int(num("fast", 2, 100, 12)), "slow": int(num("slow", 3, 200, 26)),
                "signal": int(num("signal", 2, 100, 9))}
    if kind == "new_52w":
        w = p.get("which", "any")
        if w not in ("any", "high", "low"):
            raise ValueError("invalid which")
        return {"which": w}
    if kind == "drawdown":
        ref = p.get("reference", "52w")
        if ref not in ("52w", "ath"):
            raise ValueError("invalid reference")
        return {"pct": num("pct", 0.1, 99), "reference": ref}
    raise ValueError("unknown alert kind")


class AlertEngine:
    def __init__(self, db: Database, md: MarketData, settings: Settings):
        self.db = db
        self.md = md
        self.settings = settings
        self._lock = threading.Lock()
        # optional extra notifier (title, body) – the macOS app hooks native notifications here
        self.on_fire: Optional[Callable[[str, str], None]] = None

    # -------------------------------------------------------------- data
    def _live_daily(self, symbol: str) -> Tuple[pd.DataFrame, Optional[float]]:
        """Daily bars with the last bar patched by the live quote (not stored)."""
        inst = self.md.instrument(symbol) or {}
        df = self.md.load_frame(symbol, "1d")
        q = self.md.quote(symbol, with_spark=False)
        price = q.get("price")
        if df.empty or price is None:
            return df, price
        mt = q.get("market_time")
        if mt:
            day = local_date_epoch(int(mt), inst.get("timezone"))
            last_t = int(df.index[-1])
            if day > last_t:
                df = pd.concat([df, pd.DataFrame({"o": [price], "h": [price], "l": [price], "c": [price], "ac": [price], "v": [np.nan]},
                                                 index=pd.Index([day], name="t"))])
            elif day == last_t:
                df = df.copy()
                df.iloc[-1, df.columns.get_loc("c")] = price
                df.iloc[-1, df.columns.get_loc("h")] = max(df["h"].iloc[-1], price)
                df.iloc[-1, df.columns.get_loc("l")] = min(df["l"].iloc[-1], price)
        return df, price

    # -------------------------------------------------------------- evaluation
    def evaluate(self, alert: dict, df: pd.DataFrame, price: Optional[float], quote: dict) -> Tuple[bool, Optional[str], str, Optional[float]]:
        """Returns (condition_true, dedupe_key or None for level alerts, message, value)."""
        kind = alert["kind"]
        p = alert["params"]
        sym = alert["symbol"]
        if price is None:
            return False, None, "", None
        last_t = int(df.index[-1]) if not df.empty else 0
        if kind == "price_above":
            return price > p["value"], None, f"{sym} {price:.4g} > {p['value']:.4g}", price
        if kind == "price_below":
            return price < p["value"], None, f"{sym} {price:.4g} < {p['value']:.4g}", price
        if kind == "change_pct":
            pct = quote.get("change_pct")
            if pct is None:
                return False, None, "", None
            hit = (p["direction"] in ("any", "up") and pct >= p["threshold"]) or (
                p["direction"] in ("any", "down") and pct <= -p["threshold"])
            return hit, f"d{last_t}", f"{sym} {pct:+.2f}% (±{p['threshold']}%)", pct
        if df.empty or len(df) < 3:
            return False, None, "", None
        c = df["c"]
        if kind == "rsi":
            r = ind.rsi(c, p["period"])
            v = float(r.iloc[-1])
            return (p["low"] <= v <= p["high"]), None, f"{sym} RSI{p['period']} = {v:.1f} [{p['low']:.0f}–{p['high']:.0f}]", v
        if kind == "ma_cross":
            ma = ind.ema if p["type"] == "ema" else ind.sma
            fast = c if p["fast"] == "price" else ma(c, p["fast"])
            slow = ma(c, p["slow"])
            d = (fast - slow).values
            if len(d) < 2 or np.isnan(d[-1]) or np.isnan(d[-2]):
                return False, None, "", None
            up = d[-1] > 0 >= d[-2]
            down = d[-1] < 0 <= d[-2]
            hit = (up and p["direction"] in ("any", "up")) or (down and p["direction"] in ("any", "down"))
            fl = "price" if p["fast"] == "price" else f"{p['type'].upper()}{p['fast']}"
            msg = f"{sym}: {fl} {'↑' if up else '↓'} {p['type'].upper()}{p['slow']}"
            return hit, f"x{last_t}{'u' if up else 'd'}", msg, float(slow.iloc[-1])
        if kind == "macd_cross":
            m = ind.macd(c, p["fast"], p["slow"], p["signal"])
            d = (m["macd"] - m["signal"]).values
            if len(d) < 2 or np.isnan(d[-1]) or np.isnan(d[-2]):
                return False, None, "", None
            up = d[-1] > 0 >= d[-2]
            down = d[-1] < 0 <= d[-2]
            hit = (up and p["direction"] in ("any", "up")) or (down and p["direction"] in ("any", "down"))
            return hit, f"m{last_t}{'u' if up else 'd'}", f"{sym}: MACD {'↑' if up else '↓'} signal", float(m['macd'].iloc[-1])
        if kind == "new_52w":
            window = df[df.index.values >= last_t - 365 * 86400]
            prior = window.iloc[:-1]
            if len(prior) < 20:
                return False, None, "", None
            hi_hit = price > float(prior["h"].max())
            lo_hit = price < float(prior["l"].min())
            hit = (hi_hit and p["which"] in ("any", "high")) or (lo_hit and p["which"] in ("any", "low"))
            label = "52W high" if hi_hit else "52W low"
            return hit, f"w{last_t}{'h' if hi_hit else 'l'}", f"{sym}: new {label} {price:.4g}", price
        if kind == "drawdown":
            ref_df = df if p["reference"] == "ath" else df[df.index.values >= last_t - 365 * 86400]
            peak = float(ref_df["h"].max())
            dd = (price / peak - 1) * 100
            return dd <= -p["pct"], None, f"{sym}: {dd:.2f}% from peak {peak:.4g}", dd
        return False, None, "", None

    def check_all(self) -> int:
        """Evaluate all enabled alerts. Returns number of new notifications."""
        if not self._lock.acquire(blocking=False):
            return 0
        try:
            rows = [dict(r) for r in self.db.query("SELECT * FROM alerts WHERE enabled=1")]
            if not rows:
                return 0
            for r in rows:
                r["params"] = json.loads(r["params"])
            symbols = sorted({r["symbol"] for r in rows})
            self.md.refresh_quotes(symbols)
            fired = 0
            for sym in symbols:
                needs_daily = any(r["kind"] not in ("price_above", "price_below", "change_pct") for r in rows if r["symbol"] == sym)
                if needs_daily:
                    try:
                        self.md.refresh_series(sym, "1d")
                    except SourceError:
                        pass
                df, price = self._live_daily(sym)
                quote = self.md.quote(sym, with_spark=False)
                for a in (r for r in rows if r["symbol"] == sym):
                    try:
                        fired += self._process(a, df, price, quote)
                    except Exception:  # never let one bad alert stop the loop
                        log.exception("alert evaluation failed", extra={"alert_id": a["id"]})
            return fired
        finally:
            self._lock.release()

    def _process(self, a: dict, df: pd.DataFrame, price: Optional[float], quote: dict) -> int:
        hit, key, msg, value = self.evaluate(a, df, price, quote)
        t = now()
        if key is None:
            # level alert: edge trigger with re-arm
            if hit and a["armed"]:
                key = f"lvl{t}-{secrets.token_hex(4)}"  # each arming cycle is a distinct event
                self.db.execute("UPDATE alerts SET armed=0, last_checked_at=?, last_state=? WHERE id=?", (t, "true", a["id"]))
            else:
                if not hit and not a["armed"]:
                    self.db.execute("UPDATE alerts SET armed=1 WHERE id=?", (a["id"],))
                self.db.execute("UPDATE alerts SET last_checked_at=?, last_state=? WHERE id=?",
                                (t, "true" if hit else "false", a["id"]))
                return 0
        else:
            self.db.execute("UPDATE alerts SET last_checked_at=?, last_state=? WHERE id=?",
                            (t, "true" if hit else "false", a["id"]))
            if not hit:
                return 0
        cur = self.db.execute(
            "INSERT OR IGNORE INTO alert_events(alert_id, symbol, message, value, triggered_at, dedupe_key) VALUES(?,?,?,?,?,?)",
            (a["id"], a["symbol"], (a["note"] + " – " if a["note"] else "") + msg, value, t, key),
        )
        if cur.rowcount == 0:
            return 0
        event_id = cur.lastrowid
        self.db.execute("UPDATE alerts SET last_triggered_at=? WHERE id=?", (t, a["id"]))
        log.info("alert triggered", extra={"alert_id": a["id"], "symbol": a["symbol"], "msg": msg})
        if self.on_fire and a.get("notify_browser", 1):
            try:
                self.on_fire(f"Stock Monitor – {a['symbol']}", (a["note"] + " – " if a["note"] else "") + msg)
            except Exception:
                log.exception("native notification failed")
        if a["notify_email"] and self.settings.smtp_configured:
            ok = send_email(self.settings, f"[Stock Monitor] {a['symbol']}", msg)
            if ok:
                self.db.execute("UPDATE alert_events SET emailed=1 WHERE id=?", (event_id,))
        return 1
