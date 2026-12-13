import numpy as np
import pandas as pd
import pytest

from stockmonitor import indicators as ind


def frame(close, high=None, low=None, vol=None):
    close = np.asarray(close, dtype=float)
    return pd.DataFrame({
        "o": close,
        "h": np.asarray(high, dtype=float) if high is not None else close,
        "l": np.asarray(low, dtype=float) if low is not None else close,
        "c": close,
        "v": np.asarray(vol, dtype=float) if vol is not None else np.ones(len(close)),
    }, index=pd.Index(np.arange(len(close)) * 86400, name="t"))


def test_sma_matches_rolling_mean():
    s = pd.Series(np.arange(1, 31, dtype=float))
    out = ind.sma(s, 5)
    assert out.iloc[:4].isna().all()
    assert out.iloc[4] == 3.0
    assert out.iloc[-1] == pytest.approx(28.0)


def test_ema_seeded_with_sma():
    s = pd.Series(np.arange(1, 11, dtype=float))
    out = ind.ema(s, 3)
    assert np.isnan(out.iloc[1])
    assert out.iloc[2] == pytest.approx(2.0)  # SMA seed
    # linear series: EMA(3) lags by exactly 1 after seeding
    for i in range(3, 10):
        assert out.iloc[i] == pytest.approx(s.iloc[i] - 1.0)


def _rsi_reference(closes, n):
    """Independent straightforward Wilder RSI implementation."""
    ch = [b - a for a, b in zip(closes, closes[1:])]
    g = [max(x, 0) for x in ch]
    l = [max(-x, 0) for x in ch]
    ag, al = sum(g[:n]) / n, sum(l[:n]) / n
    out = [100 - 100 / (1 + ag / al)]
    for i in range(n, len(ch)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + l[i]) / n
        out.append(100 - 100 / (1 + ag / al))
    return out


def test_rsi_reference_values():
    # Classic Wilder example series (StockCharts) – 70.46 for the first value with exact inputs
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28,
              46.28, 46.00, 46.03, 46.41, 46.22, 45.64]
    r = ind.rsi(pd.Series(closes), 14)
    assert r.iloc[:14].isna().all()
    ref = _rsi_reference(closes, 14)
    assert np.allclose(r.iloc[14:].values, ref)
    assert r.iloc[14] == pytest.approx(70.46, abs=0.01)


def test_rsi_extremes():
    up = pd.Series(np.arange(1, 40, dtype=float))
    assert ind.rsi(up, 14).iloc[-1] == 100.0
    flat = pd.Series(np.full(40, 5.0))
    assert ind.rsi(flat, 14).iloc[-1] == 50.0


def test_macd_relations():
    s = pd.Series(np.sin(np.arange(200) / 10) * 10 + 100)
    m = ind.macd(s, 12, 26, 9)
    exp = ind.ema(s, 12) - ind.ema(s, 26)
    pd.testing.assert_series_equal(m["macd"], exp, check_names=False)
    valid = m.dropna()
    assert np.allclose(valid["hist"], valid["macd"] - valid["signal"])
    assert m["signal"].first_valid_index() == 25 + 8


def test_bollinger_population_std():
    s = pd.Series([1.0, 2, 3, 4, 5])
    b = ind.bollinger(s, 5, 2)
    assert b["mid"].iloc[-1] == 3
    assert b["upper"].iloc[-1] == pytest.approx(3 + 2 * np.sqrt(2))
    assert b["lower"].iloc[-1] == pytest.approx(3 - 2 * np.sqrt(2))


def test_atr_constant_range():
    c = np.full(30, 100.0)
    df = frame(c, c + 1, c - 1)
    assert ind.atr(df, 14).iloc[-1] == pytest.approx(2.0)


def test_adx_uptrend():
    c = np.arange(100, 160, dtype=float)
    df = frame(c, c + 0.5, c - 0.5)
    a = ind.adx(df, 14)
    assert a["plus_di"].iloc[-1] > a["minus_di"].iloc[-1]
    assert a["adx"].iloc[-1] > 50


def test_stochastic_close_at_high():
    c = np.arange(1, 30, dtype=float)
    df = frame(c, c, c - 1)
    s = ind.stochastic(df, 14, 3, 3)
    assert s["k"].iloc[-1] == pytest.approx(100.0)


def test_obv():
    df = frame([10, 11, 10, 10, 12], vol=[100, 200, 300, 400, 500])
    assert list(ind.obv(df)) == [0, 200, -100, -100, 400]


def test_vwap_session_reset():
    df = frame([10, 10, 20, 20], vol=[1, 1, 1, 1])
    key = np.array([0, 0, 1, 1])
    v = ind.vwap(df, key)
    assert list(v) == [10, 10, 20, 20]
    assert ind.vwap(df).iloc[-1] == 15


def test_ichimoku_lines():
    h = np.arange(1, 61, dtype=float)
    df = frame(h - 0.5, h, h - 1)
    i = ind.ichimoku(df, 9, 26, 52)
    # tenkan = (max high 9 + min low 9) / 2
    assert i["tenkan"].iloc[-1] == pytest.approx((60 + (52 - 1)) / 2)
    assert np.isnan(i["span_b"].iloc[50])
    assert not np.isnan(i["span_b"].iloc[51])


def test_fibonacci_levels_uptrend():
    df = frame([10, 12, 8, 15, 20], [10, 12, 8, 15, 20], [10, 12, 8, 15, 20])
    lv = ind.fibonacci(df)
    assert lv["0.000"] == 20 and lv["1.000"] == 8
    assert lv["0.500"] == pytest.approx(14)
    assert lv["0.618"] == pytest.approx(20 - 12 * 0.618)


def test_max_drawdown():
    s = pd.Series([100, 120, 60, 90, 130, 117.0])
    dd = ind.max_drawdown(s)
    assert dd["max_dd_pct"] == pytest.approx(-50.0)
    assert dd["current_dd_pct"] == pytest.approx(-10.0)


def test_compute_dispatch_and_param_clamp():
    df = frame(np.linspace(1, 50, 120))
    out = ind.compute(df, "sma", {"period": 100000})
    assert out["value"].isna().all()  # period clamped to 500 > 120 bars
    with pytest.raises(ValueError):
        ind.compute(df, "nope", {})


def test_pivots():
    c = np.array([1, 2, 3, 2, 1, 2, 3, 4, 3, 2, 1, 2, 3], dtype=float)
    pv = ind.pivots(frame(c), 2)
    assert 2 in pv["highs"] and 7 in pv["highs"]
    assert 4 in pv["lows"] and 10 in pv["lows"]
