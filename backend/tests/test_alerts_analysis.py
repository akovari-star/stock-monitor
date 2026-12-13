import json

import numpy as np
import pandas as pd
import pytest

from stockmonitor.alerts import AlertEngine, validate_params
from stockmonitor.analysis import analyze, rating_for
from stockmonitor.db import now


def make_alert(md, kind, params, symbol="AAA"):
    p = validate_params(kind, params)
    aid = md.db.execute(
        "INSERT INTO alerts(symbol, kind, params, created_at) VALUES(?,?,?,?)", (symbol, kind, json.dumps(p), now())
    ).lastrowid
    return aid


def events(md):
    return md.db.query("SELECT * FROM alert_events ORDER BY id")


def test_level_alert_edge_triggered_with_rearm(md, settings, source):
    md.ensure_instrument("AAA")
    eng = AlertEngine(md.db, md, settings)
    price = source._meta("AAA").price
    make_alert(md, "price_above", {"value": price * 0.9})
    assert eng.check_all() == 1
    assert eng.check_all() == 0  # still above: no repeat
    # price falls below -> re-arm, rises again -> fires again
    source.price_override["AAA"] = price * 0.8
    md.db.execute("UPDATE quotes SET fetched_at=0")
    assert eng.check_all() == 0
    source.price_override["AAA"] = price
    md.db.execute("UPDATE quotes SET fetched_at=0")
    assert eng.check_all() == 1
    assert len(events(md)) == 2


def test_event_alert_dedupe(md, settings, source):
    md.ensure_instrument("AAA")
    eng = AlertEngine(md.db, md, settings)
    make_alert(md, "change_pct", {"threshold": 0.01, "direction": "any"})
    assert eng.check_all() == 1
    md.db.execute("UPDATE quotes SET fetched_at=0")
    assert eng.check_all() == 0  # same trading day -> same dedupe key


def test_rsi_and_drawdown_alerts_evaluate(md, settings):
    md.ensure_instrument("AAA")
    eng = AlertEngine(md.db, md, settings)
    make_alert(md, "rsi", {"low": 0, "high": 100})
    make_alert(md, "drawdown", {"pct": 0.1, "reference": "ath"})
    make_alert(md, "ma_cross", {"fast": "price", "slow": 20, "type": "sma"})
    make_alert(md, "macd_cross", {})
    make_alert(md, "new_52w", {"which": "any"})
    fired = eng.check_all()
    assert fired >= 1  # RSI always in [0,100]
    rows = md.db.query("SELECT last_checked_at FROM alerts")
    assert all(r["last_checked_at"] for r in rows)


def test_validate_params():
    assert validate_params("price_above", {"value": "12.5"}) == {"value": 12.5}
    with pytest.raises(ValueError):
        validate_params("price_above", {"value": float("nan")})
    with pytest.raises(ValueError):
        validate_params("ma_cross", {"fast": 50, "slow": 20})
    with pytest.raises(ValueError):
        validate_params("drawdown", {"pct": 150})


def test_rating_thresholds():
    assert rating_for(-1) == "strong_negative"
    assert rating_for(-0.6) == "strong_negative"
    assert rating_for(-0.59) == "negative"
    assert rating_for(-0.2) == "negative"
    assert rating_for(0) == "neutral"
    assert rating_for(0.19) == "neutral"
    assert rating_for(0.2) == "positive"
    assert rating_for(0.6) == "strong_positive"


def _trend_frame(slope: float, n: int = 400) -> pd.DataFrame:
    c = 100 * np.exp(slope * np.arange(n)) * (1 + 0.003 * np.sin(np.arange(n)))
    return pd.DataFrame({"o": c, "h": c * 1.005, "l": c * 0.995, "c": c, "ac": c, "v": np.full(n, 1e6)},
                        index=pd.Index(np.arange(n) * 86400, name="t"))


def test_analysis_uptrend_positive_downtrend_negative():
    up = analyze(_trend_frame(0.004), "1d", "en")
    down = analyze(_trend_frame(-0.004), "1d", "en")
    assert up["score"] > 0.4 and up["rating"] in ("positive", "strong_positive")
    assert down["score"] < -0.4 and down["rating"] in ("negative", "strong_negative")
    # deterministic
    assert analyze(_trend_frame(0.004), "1d", "en") == up
    # every scored component carries numeric evidence
    for it in up["items"]:
        if it["weight"] is not None and it["score"] is not None and it["id"] != "obv":
            assert it["details"], it["id"]


def test_analysis_insufficient_data():
    r = analyze(_trend_frame(0.01, 10), "1d", "hu")
    assert r["score"] is None and r["rating"] is None
