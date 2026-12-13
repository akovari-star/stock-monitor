from fastapi.testclient import TestClient

from conftest import HEADERS, PASSWORD


def test_health_is_public(settings, source):
    from stockmonitor.app import create_app

    with TestClient(create_app(settings, source)) as c:
        r = c.get("/api/health")
        assert r.status_code == 200 and r.json()["status"] == "ok"


def test_auth_required_and_login_flow(settings, source):
    from stockmonitor.app import create_app

    with TestClient(create_app(settings, source)) as c:
        assert c.get("/api/watchlists").status_code == 401
        assert c.get("/api/auth/me").json()["authenticated"] is False
        r = c.post("/api/auth/login", json={"password": "wrong"}, headers=HEADERS)
        assert r.status_code == 401
        r = c.post("/api/auth/login", json={"password": PASSWORD}, headers=HEADERS)
        assert r.status_code == 200
        cookie = r.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert c.get("/api/watchlists").status_code == 200
        c.post("/api/auth/logout", headers=HEADERS)
        assert c.get("/api/watchlists").status_code == 401


def test_login_throttle(settings, source):
    from stockmonitor.app import create_app

    with TestClient(create_app(settings, source)) as c:
        for _ in range(5):
            c.post("/api/auth/login", json={"password": "x"}, headers=HEADERS)
        r = c.post("/api/auth/login", json={"password": PASSWORD}, headers=HEADERS)
        assert r.status_code == 429


def test_csrf_header_required(client):
    r = client.post("/api/watchlists", json={"name": "x"}, headers={"X-Requested-With": ""})
    assert r.status_code == 403


def test_security_headers(client):
    r = client.get("/api/config")
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_default_watchlist_seeded(client):
    wl = client.get("/api/watchlists").json()
    assert len(wl) == 1
    syms = [i["symbol"] for i in wl[0]["items"]]
    assert syms[:3] == ["EURHUF=X", "HUF=X", "4GLD.DE"] and "SUNN.SW" in syms and len(syms) == 15


def test_watchlist_crud(client):
    wid = client.post("/api/watchlists", json={"name": "Tech"}).json()["id"]
    assert client.post(f"/api/watchlists/{wid}/items", json={"symbol": "aaa"}).status_code == 200
    assert client.post(f"/api/watchlists/{wid}/items", json={"symbol": "BBB", "group": "EU"}).status_code == 200
    assert client.post(f"/api/watchlists/{wid}/items", json={"symbol": "NOPE"}).status_code == 404
    assert client.post(f"/api/watchlists/{wid}/items", json={"symbol": "bad symbol!"}).status_code == 400
    client.put(f"/api/watchlists/{wid}/items-order", json={"symbols": ["BBB", "AAA"]})
    client.patch(f"/api/watchlists/{wid}", json={"name": "Tech 2", "sort_mode": "change"})
    assert client.patch(f"/api/watchlists/{wid}", json={"sort_mode": "weird"}).status_code == 400
    wl = [w for w in client.get("/api/watchlists").json() if w["id"] == wid][0]
    assert wl["name"] == "Tech 2" and wl["sort_mode"] == "change"
    assert [i["symbol"] for i in wl["items"]] == ["BBB", "AAA"]
    assert wl["items"][0]["group"] == "EU"
    client.delete(f"/api/watchlists/{wid}/items/AAA")
    client.delete(f"/api/watchlists/{wid}")
    assert len(client.get("/api/watchlists").json()) == 1
    only = client.get("/api/watchlists").json()[0]["id"]
    assert client.delete(f"/api/watchlists/{only}").status_code == 400  # last list kept


def test_quotes_history_instrument(client):
    q = client.get("/api/quotes?symbols=AAA,BBB").json()
    assert [x["symbol"] for x in q] == ["AAA", "BBB"]
    assert q[0]["name"] == "Alpha Corp"
    h = client.get("/api/history/AAA?range=1Y").json()
    assert h["interval"] == "1d" and len(h["bars"]) > 200
    assert client.get("/api/history/AAA?range=XX").status_code == 400
    assert client.get("/api/history/AAA?range=1Y&interval=7m").status_code == 400
    i = client.get("/api/instrument/AAA").json()
    assert i["currency"] == "USD" and "sma200" in i["stats"]


def test_indicators_endpoint(client):
    body = {"range": "1Y", "items": [
        {"id": "s", "kind": "sma", "params": {"period": 20}},
        {"id": "m", "kind": "macd", "params": {}},
        {"id": "i", "kind": "ichimoku", "params": {}},
        {"id": "f", "kind": "fib", "params": {}},
    ]}
    r = client.post("/api/indicators/AAA", json=body).json()
    assert len(r["items"]["s"]["lines"]["value"]) > 200
    assert set(r["items"]["m"]["lines"]) == {"macd", "signal", "hist"}
    span = r["items"]["i"]["lines"]["span_a"]
    assert span[-1]["t"] > r["visible_from"]  # projected into the future
    assert "0.618" in r["items"]["f"]["levels"]
    bad = client.post("/api/indicators/AAA", json={"range": "1Y", "items": [{"id": "x", "kind": "evil", "params": {}}]})
    assert bad.status_code == 400


def test_analysis_and_compare(client):
    a = client.get("/api/analysis/AAA?tf=1d&lang=en").json()
    assert a["rating"] in ("strong_negative", "negative", "neutral", "positive", "strong_positive")
    assert -1 <= a["score"] <= 1
    assert client.get("/api/analysis/AAA?tf=2h").status_code == 400
    c = client.get("/api/compare?symbols=AAA,BBB&range=1Y&mode=norm100").json()
    assert len(c["series"]) == 2
    assert all(s["points"][0]["v"] == 100 for s in c["series"])
    t0 = [s["points"][0]["t"] for s in c["series"]]
    assert t0[0] == t0[1]  # common start date
    c2 = client.get("/api/compare?symbols=AAA,BBB&range=1Y&mode=price&currency=EUR").json()
    assert all(s["currency"] == "EUR" for s in c2["series"])
    assert client.get("/api/compare?symbols=AAA&range=1Y&currency=JPY").status_code == 400


def test_drawings_crud(client):
    d = {"type": "trend", "points": [{"t": 1, "p": 2}, {"t": 3, "p": 4}], "color": "#fff", "width": 1}
    assert client.put("/api/drawings/AAA/abc123", json={"data": d}).status_code == 200
    assert client.get("/api/drawings/AAA").json()[0]["id"] == "abc123"
    assert client.put("/api/drawings/AAA/bad id!", json={"data": d}).status_code in (400, 404)
    client.delete("/api/drawings/AAA/abc123")
    assert client.get("/api/drawings/AAA").json() == []


def test_alerts_crud_and_validation(client):
    r = client.post("/api/alerts", json={"symbol": "AAA", "kind": "price_above", "params": {"value": 1}})
    assert r.status_code == 200
    aid = r.json()["id"]
    assert client.post("/api/alerts", json={"symbol": "AAA", "kind": "rsi", "params": {"low": 50, "high": 10}}).status_code == 400
    assert client.post("/api/alerts", json={"symbol": "AAA", "kind": "nope", "params": {}}).status_code == 400
    fired = client.post("/api/alerts/check").json()["fired"]
    assert fired == 1
    ev = client.get("/api/alerts/events").json()
    assert ev["unread"] == 1 and "AAA" in ev["events"][0]["message"]
    assert client.post("/api/alerts/check").json()["fired"] == 0  # no duplicate
    client.post("/api/alerts/events/read", json={"all": True})
    assert client.get("/api/alerts/events").json()["unread"] == 0
    assert client.patch(f"/api/alerts/{aid}", json={"enabled": False}).json()["enabled"] is False
    client.delete(f"/api/alerts/{aid}")
    assert client.get("/api/alerts").json() == []


def test_search_and_news(client):
    hits = client.get("/api/search?q=alpha").json()
    assert hits[0]["symbol"] == "AAA"
    n = client.get("/api/news/AAA").json()
    assert len(n["items"]) == 3 and n["items"][0]["link"].startswith("https://")


def test_settings_roundtrip(client):
    client.put("/api/settings", json={"prefs": {"lang": "en"}})
    assert client.get("/api/settings").json()["prefs"]["lang"] == "en"


def test_unknown_api_route(client):
    assert client.get("/api/does-not-exist").status_code == 404


def test_cookie_flags_and_security_headers(settings, source):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from stockmonitor.app import create_app
    from conftest import HEADERS, PASSWORD

    app = create_app(replace(settings, cookie_secure=True), source)
    with TestClient(app, base_url="https://testserver") as c:
        r = c.post("/api/auth/login", json={"password": PASSWORD}, headers=HEADERS)
        assert r.status_code == 200
        sc = r.headers["set-cookie"].lower()
        assert "httponly" in sc and "secure" in sc and "samesite=strict" in sc
        h = c.get("/api/health").headers
        assert h["x-frame-options"] == "DENY"
        assert "content-security-policy" in h
        # session token is not stored in clear text
        token = r.cookies.get("sm_session") or c.cookies.get("sm_session")
        db = app.state.svc.db
        assert not db.one("SELECT 1 FROM sessions WHERE token_hash=?", (token,))
        # logout invalidates the session server-side
        c.post("/api/auth/logout", headers=HEADERS)
        c.cookies.set("sm_session", token)
        assert c.get("/api/watchlists").status_code == 401


def test_input_validation(client):
    assert client.get("/api/history/AAA;DROP").status_code in (400, 404)
    assert client.get("/api/history/AAA?range=XX").status_code in (400, 422)
    assert client.post("/api/watchlists", json={"name": "x" * 500}).status_code == 422


def test_desktop_token_login(settings, source):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from stockmonitor.app import create_app

    # disabled unless the launcher sets a token
    with TestClient(create_app(settings, source)) as c:
        assert c.get("/api/auth/desktop?token=").status_code == 403
        assert c.get("/api/config").status_code == 401
    app = create_app(replace(settings, desktop_token="tok-123"), source)
    with TestClient(app) as c:
        assert c.get("/api/auth/desktop?token=wrong", follow_redirects=False).status_code == 403
        r = c.get("/api/auth/desktop?token=tok-123", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"
        cfg = c.get("/api/config").json()
        assert cfg["desktop"] is True


def test_alert_native_hook(client):
    fired = []
    client.app.state.svc.alerts.on_fire = lambda t, b: fired.append((t, b))
    client.get("/api/quotes", params={"symbols": "AAA"})
    r = client.post("/api/alerts", json={"symbol": "AAA", "kind": "price_above", "params": {"value": 1}})
    assert r.status_code in (200, 201)
    client.post("/api/alerts/check")
    assert fired and "AAA" in fired[0][0]
