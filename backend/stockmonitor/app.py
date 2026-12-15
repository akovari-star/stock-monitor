"""FastAPI application: REST API + static frontend."""
from __future__ import annotations

import datetime as dt
import hmac
import json
import logging
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import numpy as np
import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from . import analysis as analysis_mod
from . import compare as compare_mod
from . import indicators as ind
from .alerts import KINDS, AlertEngine, validate_params
from .auth import COOKIE, CSRF_HEADER, CSRF_VALUE, LoginThrottle, SessionStore, verify_password
from .config import Settings, load_settings
from .db import Database, now
from .logging_setup import setup_logging
from .marketdata import ALL_INTERVALS, RANGES, MarketData, NotAvailable
from .news import NewsService
from .scheduler import Scheduler
from .sources import create_source
from .sources.base import DataSource, RateLimited, SourceError, SymbolNotFound
from .watchlists import Watchlists

log = logging.getLogger("stockmonitor")
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="meta")

SYMBOL_RE = re.compile(r"^[A-Z0-9\^=\.\-]{1,32}$")
PUBLIC_PATHS = {"/api/health", "/api/auth/login", "/api/auth/me", "/api/auth/desktop"}


def norm_symbol(symbol: str) -> str:
    s = (symbol or "").strip().upper()
    if not SYMBOL_RE.match(s):
        raise HTTPException(400, "invalid symbol")
    return s


# ------------------------------------------------------------------ models
class LoginIn(BaseModel):
    password: str = Field(..., min_length=1, max_length=200)


class WatchlistIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


class WatchlistPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=60)
    sort_mode: Optional[str] = Field(None, max_length=20)


class OrderIn(BaseModel):
    ids: List[int] = Field(..., max_length=500)


class ItemIn(BaseModel):
    symbol: str = Field(..., max_length=32)
    group: str = Field("", max_length=40)


class ItemPatch(BaseModel):
    group: str = Field("", max_length=40)


class ItemOrderIn(BaseModel):
    symbols: List[str] = Field(..., max_length=2000)


class IndicatorSpec(BaseModel):
    id: str = Field(..., max_length=40)
    kind: str = Field(..., max_length=20)
    params: Dict[str, Union[float, int, str]] = Field(default_factory=dict)


class IndicatorsIn(BaseModel):
    range: str = "1Y"
    interval: Optional[str] = None
    from_t: Optional[int] = Field(None, ge=-5_000_000_000, le=5_000_000_000)
    items: List[IndicatorSpec] = Field(default_factory=list, max_length=40)


class DrawingIn(BaseModel):
    data: Dict[str, Any]


class AlertIn(BaseModel):
    symbol: str = Field(..., max_length=32)
    kind: str
    params: Dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    notify_app: bool = True
    notify_browser: bool = True
    notify_email: bool = False
    note: str = Field("", max_length=200)


class AlertPatch(BaseModel):
    params: Optional[Dict[str, Any]] = None
    enabled: Optional[bool] = None
    notify_app: Optional[bool] = None
    notify_browser: Optional[bool] = None
    notify_email: Optional[bool] = None
    note: Optional[str] = Field(None, max_length=200)


class ReadIn(BaseModel):
    ids: Optional[List[int]] = None
    all: bool = False


# ------------------------------------------------------------------ app factory
class Services:
    def __init__(self, settings: Settings, source: Optional[DataSource] = None):
        self.settings = settings
        self.db = Database(settings.db_path)
        self.source = source or create_source(settings)
        self.md = MarketData(self.db, self.source, settings)
        self.watchlists = Watchlists(self.db)
        self.watchlists.seed()
        self.alerts = AlertEngine(self.db, self.md, settings)
        self.news = NewsService(self.db, self.source)
        self.sessions = SessionStore(self.db, settings.session_days)
        self.throttle = LoginThrottle()
        self.scheduler = Scheduler(self.db, self.md, self.alerts, settings)
        self.started = time.time()


def create_app(settings: Optional[Settings] = None, source: Optional[DataSource] = None) -> FastAPI:
    settings = settings or load_settings()
    setup_logging(settings)
    svc = Services(settings, source)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.background_tasks:
            svc.scheduler.start()
        log.info("Stock Monitor started", extra={"version": __version__, "bind": settings.bind, "port": settings.port})
        yield
        await svc.scheduler.stop()
        svc.db.close()

    app = FastAPI(title="Stock Monitor", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url="/api/openapi.json")
    app.state.svc = svc

    # -------------------------------------------------------------- middleware
    @app.middleware("http")
    async def security(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
                    return JSONResponse({"detail": "missing CSRF header"}, status_code=403)
            if path not in PUBLIC_PATHS and not settings.auth_disabled:
                if not svc.sessions.valid(request.cookies.get(COOKIE)):
                    return JSONResponse({"detail": "not authenticated"}, status_code=401)
        t0 = time.monotonic()
        response = await call_next(request)
        ms = int((time.monotonic() - t0) * 1000)
        if path.startswith("/api/") and ms > 2000:
            log.info("slow request", extra={"path": path, "ms": ms})
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
        if path.startswith("/api/"):
            h.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(SymbolNotFound)
    async def _nf(request: Request, exc: SymbolNotFound):
        return JSONResponse({"detail": "symbol not found"}, status_code=404)

    @app.exception_handler(RateLimited)
    async def _rl(request: Request, exc: RateLimited):
        return JSONResponse({"detail": "data source rate limited, try again later"}, status_code=503)

    @app.exception_handler(SourceError)
    async def _se(request: Request, exc: SourceError):
        return JSONResponse({"detail": f"data source unavailable: {exc}"}, status_code=503)

    @app.exception_handler(NotAvailable)
    async def _na(request: Request, exc: NotAvailable):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ValueError)
    async def _ve(request: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    # -------------------------------------------------------------- health / auth
    @app.get("/api/health")
    def health():
        ok = True
        try:
            svc.db.one("SELECT 1")
        except Exception:
            ok = False
        return JSONResponse(
            {
                "status": "ok" if ok else "error",
                "version": __version__,
                "uptime": int(time.time() - svc.started),
                "source": svc.source.name,
                "jobs": svc.scheduler.last_run,
            },
            status_code=200 if ok else 503,
        )

    @app.post("/api/auth/login")
    def login(body: LoginIn, request: Request, response: Response):
        ip = request.client.host if request.client else "?"
        if svc.throttle.blocked(ip):
            raise HTTPException(429, "too many attempts, wait a few minutes")
        if not settings.password_hash:
            raise HTTPException(503, "no password configured (set SM_PASSWORD_HASH)")
        if not verify_password(body.password, settings.password_hash):
            svc.throttle.failure(ip)
            log.warning("failed login", extra={"ip": ip})
            raise HTTPException(401, "invalid password")
        svc.throttle.success(ip)
        token = svc.sessions.create(request.headers.get("user-agent", ""))
        response.set_cookie(COOKIE, token, max_age=settings.session_days * 86400, httponly=True,
                            secure=settings.cookie_secure, samesite="strict", path="/")
        return {"ok": True}

    @app.get("/api/auth/desktop")
    def desktop_login(request: Request, token: str = Query("", max_length=200)):
        # Only active in the macOS app: the launcher opens this URL in its own window with a
        # random per-process token, so the embedded UI is logged in without a password while
        # other local processes cannot use the loopback port.
        if not settings.desktop_token or not hmac.compare_digest(token, settings.desktop_token):
            raise HTTPException(403, "forbidden")
        sess = svc.sessions.create(request.headers.get("user-agent", "desktop"))
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(COOKIE, sess, max_age=settings.session_days * 86400, httponly=True,
                        secure=settings.cookie_secure, samesite="strict", path="/")
        return resp

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        svc.sessions.delete(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(request: Request):
        return {"authenticated": settings.auth_disabled or svc.sessions.valid(request.cookies.get(COOKIE)),
                "auth_required": not settings.auth_disabled}

    # -------------------------------------------------------------- config / settings
    @app.get("/api/config")
    def config():
        return {
            "version": __version__,
            "source": svc.source.name,
            "limitations": list(svc.source.limitations),
            "news_enabled": settings.news_enabled,
            "smtp_configured": settings.smtp_configured,
            "quote_interval": settings.quote_interval,
            "ranges": list(RANGES.keys()),
            "intervals": list(ALL_INTERVALS),
            "alert_kinds": list(KINDS),
            "desktop": settings.desktop,
        }

    @app.get("/api/settings")
    def get_settings():
        return svc.db.get_setting("ui", {})

    @app.put("/api/settings")
    def put_settings(body: Dict[str, Any]):
        raw = json.dumps(body)
        if len(raw) > 256 * 1024:
            raise HTTPException(413, "settings too large")
        cur = svc.db.get_setting("ui", {})
        cur.update(body)
        svc.db.set_setting("ui", cur)
        return cur

    # -------------------------------------------------------------- watchlists
    @app.get("/api/watchlists")
    def list_watchlists():
        return svc.watchlists.all()

    @app.post("/api/watchlists")
    def create_watchlist(body: WatchlistIn):
        wid = svc.watchlists.create(body.name.strip())
        return {"id": wid}

    def _wl(wid: int) -> int:
        if not svc.watchlists.exists(wid):
            raise HTTPException(404, "watchlist not found")
        return wid

    @app.patch("/api/watchlists/{wid}")
    def patch_watchlist(wid: int, body: WatchlistPatch):
        svc.watchlists.update(_wl(wid), body.name.strip() if body.name else None, body.sort_mode)
        return {"ok": True}

    @app.delete("/api/watchlists/{wid}")
    def delete_watchlist(wid: int):
        svc.watchlists.delete(_wl(wid))
        return {"ok": True}

    @app.put("/api/watchlists-order")
    def order_watchlists(body: OrderIn):
        svc.watchlists.reorder_lists(body.ids)
        return {"ok": True}

    @app.post("/api/watchlists/{wid}/items")
    def add_item(wid: int, body: ItemIn):
        sym = norm_symbol(body.symbol)
        _wl(wid)
        svc.md.ensure_instrument(sym)  # validates that the source knows the symbol
        svc.watchlists.add_item(wid, sym, body.group.strip())
        svc.md.refresh_quotes([sym], force=True)
        return {"ok": True, "quote": svc.md.quote(sym)}

    @app.delete("/api/watchlists/{wid}/items/{symbol}")
    def remove_item(wid: int, symbol: str):
        svc.watchlists.remove_item(_wl(wid), norm_symbol(symbol))
        return {"ok": True}

    @app.patch("/api/watchlists/{wid}/items/{symbol}")
    def patch_item(wid: int, symbol: str, body: ItemPatch):
        svc.watchlists.set_group(_wl(wid), norm_symbol(symbol), body.group.strip())
        return {"ok": True}

    @app.put("/api/watchlists/{wid}/items-order")
    def order_items(wid: int, body: ItemOrderIn):
        svc.watchlists.reorder_items(_wl(wid), [norm_symbol(s) for s in body.symbols])
        return {"ok": True}

    # -------------------------------------------------------------- quotes / search
    @app.get("/api/quotes")
    def quotes(symbols: str = Query(..., max_length=20000), spark: bool = True):
        syms = list(dict.fromkeys(norm_symbol(s) for s in symbols.split(",") if s.strip()))[:1000]
        svc.md.refresh_quotes(syms)
        missing = [s for s in syms if svc.md.instrument(s) is None][:30]
        if missing:
            # names / currencies for never-seen symbols (rate limited by the source client)
            list(_pool.map(_safe_meta, missing))
        return [svc.md.quote(s, with_spark=spark) for s in syms]

    def _safe_meta(sym: str) -> None:
        try:
            svc.md.ensure_meta(sym)
        except (SourceError, SymbolNotFound):
            pass

    @app.get("/api/search")
    def search(q: str = Query(..., min_length=1, max_length=60)):
        query = q.strip()
        key = query.lower()
        row = svc.db.one("SELECT data, fetched_at FROM search_cache WHERE query=?", (key,))
        if row and now() - row["fetched_at"] < 86400:
            return json.loads(row["data"])
        hits: List[dict] = []
        try:
            hits = [asdict(h) for h in svc.source.search(query)]
            svc.db.execute("INSERT OR REPLACE INTO search_cache(query, data, fetched_at) VALUES(?,?,?)",
                           (key, json.dumps(hits), now()))
        except SourceError as exc:
            log.warning("search failed, using local fallback", extra={"error": str(exc)})
            like = f"%{query}%"
            for r in svc.db.query(
                "SELECT symbol, name, exchange_name, type FROM instruments WHERE symbol LIKE ? OR name LIKE ? LIMIT 12",
                (like, like),
            ):
                hits.append({"symbol": r["symbol"], "name": r["name"] or r["symbol"],
                             "exchange": r["exchange_name"] or "", "type": r["type"] or ""})
        return hits

    # -------------------------------------------------------------- instrument
    @app.get("/api/instrument/{symbol}")
    def instrument(symbol: str):
        sym = norm_symbol(symbol)
        inst = svc.md.ensure_instrument(sym)
        svc.md.refresh_quotes([sym])
        q = svc.md.quote(sym, with_spark=False)
        stats = svc.md.stats(sym)
        return {
            "symbol": sym,
            "name": inst.get("name"),
            "short_name": inst.get("short_name"),
            "exchange": inst.get("exchange_name") or inst.get("exchange"),
            "exchange_code": inst.get("exchange"),
            "currency": inst.get("currency"),
            "type": inst.get("type"),
            "timezone": inst.get("timezone"),
            "price_hint": inst.get("price_hint"),
            "quote": q,
            "stats": stats,
        }

    @app.get("/api/history/{symbol}")
    def history(symbol: str, range: str = "1D", interval: Optional[str] = None, warmup: int = Query(0, ge=0, le=1000),
                from_t: Optional[int] = Query(None, ge=-5_000_000_000, le=5_000_000_000)):
        sym = norm_symbol(symbol)
        if range not in RANGES:
            raise HTTPException(400, "invalid range")
        if interval is not None and interval not in ALL_INTERVALS:
            raise HTTPException(400, "invalid interval")
        return svc.md.history(sym, range, interval, warmup, from_t=from_t)

    @app.post("/api/indicators/{symbol}")
    def indicators(symbol: str, body: IndicatorsIn):
        sym = norm_symbol(symbol)
        if body.range not in RANGES:
            raise HTTPException(400, "invalid range")
        h = svc.md.history(sym, body.range, body.interval, warmup=0, from_t=body.from_t)
        iv = h["interval"]
        df = svc.md.load_frame(sym, iv)
        vis = h["visible_from"]
        idx = df.index.values
        first = int(np.searchsorted(idx, vis))
        df = df.iloc[max(0, first - 600):]
        intraday = iv in ("5m", "15m", "60m")
        out: Dict[str, Any] = {}
        for spec in body.items:
            if spec.kind == "fib":
                vdf = df[df.index.values >= vis]
                out[spec.id] = {"levels": ind.fibonacci(vdf)}
                continue
            try:
                lines = ind.compute(df, spec.kind, spec.params, intraday=intraday)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            if spec.kind == "ichimoku":
                lines = _shift_ichimoku(df, lines, int(spec.params.get("kijun", 26) or 26), iv)
            out[spec.id] = {"lines": {name: _series_points(s, vis) for name, s in lines.items()}}
        return {"symbol": sym, "interval": iv, "visible_from": vis, "items": out}

    @app.get("/api/analysis/{symbol}")
    def analysis(symbol: str, tf: str = "1d", lang: str = "en"):
        sym = norm_symbol(symbol)
        if tf not in ("1d", "1wk", "1mo"):
            raise HTTPException(400, "invalid timeframe")
        svc.md.ensure_instrument(sym)
        df, st = svc.md.get_frame(sym, tf)
        res = analysis_mod.analyze(df, tf, "hu" if lang == "hu" else "en")
        res["stale"] = st.stale
        res["symbol"] = sym
        return res

    @app.get("/api/compare")
    def compare(symbols: str, range: str = "1Y", mode: str = "pct", currency: Optional[str] = None,
                adjusted: bool = False):
        syms = list(dict.fromkeys(norm_symbol(s) for s in symbols.split(",") if s.strip()))
        if not 1 <= len(syms) <= 8:
            raise HTTPException(400, "1–8 symbols")
        return compare_mod.compare(svc.md, syms, range, mode, currency or None, adjusted)

    # -------------------------------------------------------------- drawings
    @app.get("/api/drawings/{symbol}")
    def drawings(symbol: str):
        sym = norm_symbol(symbol)
        rows = svc.db.query("SELECT id, data FROM drawings WHERE symbol=? ORDER BY created_at", (sym,))
        return [{"id": r["id"], **json.loads(r["data"])} for r in rows]

    @app.put("/api/drawings/{symbol}/{did}")
    def put_drawing(symbol: str, did: str, body: DrawingIn):
        sym = norm_symbol(symbol)
        if not re.match(r"^[A-Za-z0-9_\-]{1,40}$", did):
            raise HTTPException(400, "invalid id")
        raw = json.dumps(body.data)
        if len(raw) > 20000:
            raise HTTPException(413, "drawing too large")
        t = now()
        svc.db.execute(
            """INSERT INTO drawings(id, symbol, data, created_at, updated_at) VALUES(?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at""",
            (did, sym, raw, t, t),
        )
        return {"ok": True}

    @app.delete("/api/drawings/{symbol}/{did}")
    def delete_drawing(symbol: str, did: str):
        svc.db.execute("DELETE FROM drawings WHERE symbol=? AND id=?", (norm_symbol(symbol), did))
        return {"ok": True}

    # -------------------------------------------------------------- alerts
    def _alert_row(r) -> dict:
        d = dict(r)
        d["params"] = json.loads(d["params"])
        for k in ("enabled", "notify_app", "notify_browser", "notify_email", "armed"):
            d[k] = bool(d[k])
        return d

    @app.get("/api/alerts")
    def list_alerts(symbol: Optional[str] = None):
        if symbol:
            rows = svc.db.query("SELECT * FROM alerts WHERE symbol=? ORDER BY id DESC", (norm_symbol(symbol),))
        else:
            rows = svc.db.query("SELECT * FROM alerts ORDER BY id DESC")
        return [_alert_row(r) for r in rows]

    @app.post("/api/alerts")
    def create_alert(body: AlertIn):
        sym = norm_symbol(body.symbol)
        params = validate_params(body.kind, body.params)
        svc.md.ensure_instrument(sym)
        aid = svc.db.execute(
            """INSERT INTO alerts(symbol, kind, params, enabled, notify_app, notify_browser, notify_email, note, created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (sym, body.kind, json.dumps(params), int(body.enabled), int(body.notify_app), int(body.notify_browser),
             int(body.notify_email), body.note, now()),
        ).lastrowid
        return _alert_row(svc.db.one("SELECT * FROM alerts WHERE id=?", (aid,)))

    @app.patch("/api/alerts/{aid}")
    def patch_alert(aid: int, body: AlertPatch):
        r = svc.db.one("SELECT * FROM alerts WHERE id=?", (aid,))
        if not r:
            raise HTTPException(404, "alert not found")
        if body.params is not None:
            svc.db.execute("UPDATE alerts SET params=?, armed=1 WHERE id=?",
                           (json.dumps(validate_params(r["kind"], body.params)), aid))
        for f in ("enabled", "notify_app", "notify_browser", "notify_email"):
            v = getattr(body, f)
            if v is not None:
                svc.db.execute(f"UPDATE alerts SET {f}=? WHERE id=?", (int(v), aid))
        if body.note is not None:
            svc.db.execute("UPDATE alerts SET note=? WHERE id=?", (body.note, aid))
        return _alert_row(svc.db.one("SELECT * FROM alerts WHERE id=?", (aid,)))

    @app.delete("/api/alerts/{aid}")
    def delete_alert(aid: int):
        svc.db.execute("DELETE FROM alerts WHERE id=?", (aid,))
        return {"ok": True}

    @app.get("/api/alerts/events")
    def alert_events(since: int = 0, limit: int = Query(50, ge=1, le=500)):
        rows = svc.db.query(
            """SELECT e.*, a.notify_browser, a.notify_app, a.kind FROM alert_events e
               LEFT JOIN alerts a ON a.id = e.alert_id WHERE e.id > ? ORDER BY e.id DESC LIMIT ?""",
            (since, limit),
        )
        unread = svc.db.one("SELECT COUNT(*) n FROM alert_events WHERE read=0")["n"]
        return {"events": [dict(r) for r in rows], "unread": unread}

    @app.post("/api/alerts/events/read")
    def read_events(body: ReadIn):
        if body.all:
            svc.db.execute("UPDATE alert_events SET read=1 WHERE read=0")
        elif body.ids:
            with svc.db.tx() as c:
                c.executemany("UPDATE alert_events SET read=1 WHERE id=?", [(i,) for i in body.ids])
        return {"ok": True}

    @app.post("/api/alerts/check")
    def check_alerts():
        return {"fired": svc.alerts.check_all()}

    @app.post("/api/alerts/test-email")
    def test_email():
        from .notify import send_email

        if not settings.smtp_configured:
            raise HTTPException(400, "SMTP not configured")
        ok = send_email(settings, "[Stock Monitor] test", "Test e-mail from Stock Monitor.")
        if not ok:
            raise HTTPException(502, "sending failed, see server log")
        return {"ok": True}

    # -------------------------------------------------------------- news
    @app.get("/api/news/{symbol}")
    def news(symbol: str):
        if not settings.news_enabled:
            return {"items": [], "disabled": True}
        return svc.news.get(norm_symbol(symbol))

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def api_404(path: str):
        raise HTTPException(404, "not found")

    # -------------------------------------------------------------- static frontend
    static = settings.static_dir
    if static and Path(static).is_dir():
        assets = Path(static) / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")
        index = Path(static) / "index.html"

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            f = (Path(static) / path).resolve()
            if path and f.is_file() and Path(static).resolve() in f.parents:
                return FileResponse(str(f))
            return FileResponse(str(index), headers={"Cache-Control": "no-cache"})

    return app


def _series_points(s: pd.Series, vis: int) -> List[dict]:
    idx = s.index.values
    vals = s.values.astype(float)
    m = (idx >= vis) & np.isfinite(vals)
    return [{"t": int(t), "v": float(v)} for t, v in zip(idx[m], vals[m])]


def _shift_ichimoku(df: pd.DataFrame, lines: Dict[str, pd.Series], kijun: int, interval: str) -> Dict[str, pd.Series]:
    idx = df.index.values.astype(np.int64)
    if len(idx) < 2:
        return lines
    # future time axis for the projected cloud
    if interval in ("1d",):
        last = dt.datetime.utcfromtimestamp(int(idx[-1])).date()
        fut = []
        d = last
        while len(fut) < kijun:
            d += dt.timedelta(days=1)
            if d.weekday() < 5:
                fut.append(int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp()))
        fut = np.array(fut, dtype=np.int64)
    else:
        step = int(np.median(np.diff(idx[-50:])))
        fut = idx[-1] + step * np.arange(1, kijun + 1)
    ext = np.concatenate([idx, fut])
    out = dict(lines)
    for k in ("span_a", "span_b"):
        vals = lines[k].values
        out[k] = pd.Series(vals, index=ext[kijun : kijun + len(vals)])
    ch = lines["chikou"].values
    out["chikou"] = pd.Series(ch[kijun:], index=idx[: len(idx) - kijun])
    return out
