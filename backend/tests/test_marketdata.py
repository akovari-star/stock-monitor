import threading

import pytest

from stockmonitor.marketdata import resample
from stockmonitor.sources.base import SourceError, SymbolNotFound


def history_calls(src, sym=None, iv=None):
    return [c for c in src.calls if c[0] == "history" and (sym is None or c[1] == sym) and (iv is None or c[2] == iv)]


def test_full_then_incremental(md, source):
    md.refresh_series("AAA", "1d")
    calls = history_calls(source, "AAA", "1d")
    assert len(calls) == 1 and calls[0][4] is True  # full download first
    n1 = md.db.one("SELECT COUNT(*) n FROM bars WHERE symbol='AAA' AND interval='1d'")["n"]
    assert n1 > 500
    # within TTL: no new request
    md.refresh_series("AAA", "1d")
    assert len(history_calls(source, "AAA", "1d")) == 1
    # forced: incremental (start given, not full)
    md.refresh_series("AAA", "1d", force=True)
    calls = history_calls(source, "AAA", "1d")
    assert len(calls) == 2 and calls[1][3] is not None and calls[1][4] is False
    n2 = md.db.one("SELECT COUNT(*) n FROM bars WHERE symbol='AAA' AND interval='1d'")["n"]
    assert n2 == n1  # upsert, no duplicates


def test_daily_bars_keyed_by_trading_date(md):
    md.refresh_series("AAA", "1d")
    rows = md.db.query("SELECT ts FROM bars WHERE symbol='AAA' AND interval='1d'")
    assert all(r["ts"] % 86400 == 0 for r in rows)


def test_new_split_triggers_full_reload(md, source):
    md.refresh_series("AAA", "1d")
    source.splits["AAA"] = [(source.now - 2 * 86400, 4.0, 1.0)]
    md.refresh_series("AAA", "1d", force=True)
    calls = history_calls(source, "AAA", "1d")
    assert calls[-1][4] is True  # incremental saw the split -> full reload
    ev = md.events("AAA")
    assert ev["splits"] and ev["splits"][0]["num"] == 4.0


def test_stale_data_on_outage(md, source):
    md.refresh_series("AAA", "1d")
    source.fail = True
    st = md.refresh_series("AAA", "1d", force=True)
    assert st.stale and "outage" in st.error
    df = md.load_frame("AAA", "1d")
    assert not df.empty  # last stored data still served


def test_outage_without_cache_raises(md, source):
    source.fail = True
    with pytest.raises(SourceError):
        md.refresh_series("AAA", "1d")


def test_unknown_symbol(md):
    with pytest.raises(SymbolNotFound):
        md.ensure_instrument("NOPE")


def test_single_flight(md, source):
    """Concurrent refreshes of the same series result in one upstream request."""
    import time

    orig = source.history

    def slow(*a, **k):
        time.sleep(0.2)
        return orig(*a, **k)

    source.history = slow
    ts = [threading.Thread(target=md.refresh_series, args=("BBB", "1d")) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(history_calls(source, "BBB", "1d")) == 1


def test_resample_weekly_monthly(md):
    md.refresh_series("AAA", "1d")
    d = md.load_frame("AAA", "1d")
    w = resample(d, "1wk")
    m = resample(d, "1mo")
    assert len(w) < len(d) and len(m) < len(w)
    # weekly high is the max of the daily highs of that week
    first_week = d[d.index < w.index[1]]
    assert w["h"].iloc[0] == pytest.approx(first_week["h"].max())
    assert w["c"].iloc[0] == pytest.approx(first_week["c"].iloc[-1])
    assert w["v"].iloc[0] == pytest.approx(first_week["v"].sum())


def test_history_ranges(md):
    for rng, iv in [("1D", "5m"), ("1W", "15m"), ("1M", "60m"), ("1Y", "1d"), ("5Y", "1wk"), ("ALL", "1mo")]:
        h = md.history("AAA", rng)
        assert h["interval"] == iv
        assert h["bars"], rng
        assert h["change_pct"] == pytest.approx((h["last"] / h["base"] - 1) * 100)
    with pytest.raises(ValueError):
        md.history("AAA", "7Q")


def test_intraday_display_time_is_exchange_local(md):
    h = md.history("BBB", "1D")  # Europe/Berlin, bars at 14:00-21:00 UTC
    first = h["bars"][0]["t"] % 86400
    assert first in (15 * 3600, 16 * 3600)  # CET/CEST shift applied


def test_quotes_batch_and_ttl(md, source):
    n = md.refresh_quotes(["AAA", "BBB"])
    assert n == 2
    assert md.refresh_quotes(["AAA", "BBB"]) == 0  # within TTL
    q = md.quote("AAA")
    assert q["price"] is not None and q["change_pct"] is not None and len(q["spark"]) > 10
    assert q["stale"] is False


def test_stats_no_fabricated_fields(md):
    md.ensure_instrument("AAA")
    st = md.stats("AAA")
    for k in ("high_52w", "low_52w", "sma50", "sma200", "avg_volume", "prev_close"):
        assert k in st
    for k in ("pe", "eps", "market_cap", "beta", "forward_pe"):
        assert k not in st  # source cannot provide -> omitted, never invented
