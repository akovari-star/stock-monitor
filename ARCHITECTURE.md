# Architecture

## Overview

```
Browser (React SPA)  ──HTTPS──▶  nginx / Apache  ──HTTP──▶  FastAPI (127.0.0.1:8600)
                                                              │
                        ┌─────────────────────────────────────┼─────────────────────┐
                        ▼                                     ▼                     ▼
                 MarketData (cache)                     AlertEngine            NewsService
                        │                                     │
                        ▼                                     ▼
                 DataSource interface ──▶ YahooSource ──▶ PoliteClient (rate limit, backoff)
                        │
                        ▼
                 SQLite (WAL)  ◀── Scheduler (asyncio background jobs)
```

- The browser talks only to our own backend and never calls Yahoo.
- The backend is a single Python process:
  - Synchronous FastAPI endpoints run in the thread pool.
  - Background jobs run on the same event loop, driven by an asyncio scheduler.
- The backend also serves the built frontend as static files, so only one service is needed.
- The macOS app (`desktop/`) runs the same backend in a thread and shows the UI in a WKWebView window (see [desktop/README.md](desktop/README.md)).

## Modules (`backend/stockmonitor/`)

| Module | Responsibility |
|---|---|
| `config.py` | Reads `SM_*` environment variables and the env file. Generates and stores the secret key if needed. |
| `db.py` | SQLite schema and migrations. One connection per thread, WAL mode, writes serialized with `BEGIN IMMEDIATE`. Online backup through the SQLite backup API. |
| `sources/base.py` | The `DataSource` interface and data types (`History`, `SparkQuote`, `SearchHit`, `NewsItem`, `InstrumentMeta`). New sources or broker APIs plug in here. |
| `sources/http.py` | `PoliteClient`: token bucket (requests/s), concurrency limit, retries with exponential backoff, cool-down after a 429. |
| `sources/yahoo.py` | Yahoo adapter: chart, spark, search and RSS. |
| `marketdata.py` | Cache and business logic: incremental refresh, a single-flight lock per symbol, market state, quotes, statistics, ranges, resampling. |
| `indicators.py` | NumPy/Pandas indicators and the `compute()` dispatcher, which validates parameters. |
| `analysis.py` | The deterministic technical summary (see below). |
| `compare.py` | Comparison: alignment, currency conversion, normalization. |
| `alerts.py`, `notify.py` | Alert engine and SMTP sending. Optional `on_fire` hook, used by the macOS app for native notifications. |
| `news.py` | News with a 15-minute cache; if the source fails, the stale copy is returned. |
| `scheduler.py` | Background jobs: quotes (every 60 s while a market is open, every 900 s when all are closed), daily data (every 30 min), alerts (every 60 s), cleanup and WAL checkpoint (hourly). |
| `auth.py` | PBKDF2-SHA256 password hashing, session store, login throttle. |
| `app.py` | REST API, middleware (authentication, CSRF, security headers), SPA serving, desktop token login. |
| `cli.py` | `hash-password`, `backup`, `restore`, `check`. |

## Frontend (`frontend/src/`)

- **State:** a zustand store (`store.ts`). Preferences are saved to localStorage, so they show immediately, and to the server (`/api/settings`, debounced by 800 ms).
- **Chart:** `chart/PriceChart.tsx`, built on TradingView Lightweight Charts v5.
  - Oscillators get their own panes.
  - Drawings and the Ichimoku cloud are custom series primitives (`chart/drawings.ts`).
  - `TimeAxis` maps time to the logical index, so drawings stay in place when the range changes.
- **List:** `@tanstack/react-virtual`. Memoized rows re-render only when their own quote changes.
- **Refresh:** quotes are polled, and polling pauses while the tab is hidden. Cached data appears immediately and updates without a page reload.
- **i18n:** `i18n.ts` holds the English and Hungarian dictionaries. English is the default.

## Data source: Yahoo Finance findings

We checked how the public endpoints behave before relying on them.

| Endpoint | Used for | Observed behaviour |
|---|---|---|
| `/v8/finance/chart` | OHLCV, dividends, splits, metadata | `range=max` silently switches to monthly bars, so explicit `period1`/`period2` are sent. 5m/15m data goes back about 60 days and 60m about 730 days. The response's `dataGranularity` is checked. |
| `/v8/finance/spark` | Batched quotes and sparklines (up to 20 symbols per request) | For crypto, `range=1d` returns only data since UTC midnight, so a per-symbol 5m chart request is the fallback. |
| `/v1/finance/search` | Search by ticker, name or ISIN | Returns 429 for some user agents. |
| RSS `feeds.finance.yahoo.com` | News | Often returns a generic feed. |
| `quoteSummary`, `/v7/quote` | — | They need a cookie and a "crumb". **Not used**, so there is no P/E, EPS, market cap or beta. |

- **Keeping the load low:**
  - by default, 2 requests per second and at most 4 in parallel;
  - a cool-down after a 429;
  - batched spark requests;
  - incremental history updates that only fetch data after the last stored bar.
- **Swappable source:** `SM_DATA_SOURCE` selects the adapter (`sources/__init__.py`). A new source only needs to implement `DataSource`.

## Time and price handling

- **Display time:**
  - Intraday bars use the exchange's local wall-clock time encoded as UTC (via zoneinfo, so DST is handled). A 09:00 open therefore shows as 09:00 in every browser.
  - Daily and longer bars use 00:00 UTC of the local trading date.
- **Storage:** daily bars are stored by local trading date. Weekly and monthly bars are resampled locally from the daily bars.
- **Splits and new dividends** trigger a full reload of the daily history, so the adjusted close stays consistent.
  - Charts show unadjusted prices.
  - The comparison view can show adjusted prices on request.
- **Holidays and missing points:** nothing is filled in. The chart shows no gaps between bars, and the comparison aligns series on calendar dates and forward-fills.
- **Outages:** if the source is unavailable, the last stored data is returned with a `stale` flag, and the UI shows a warning.

## Technical summary (rating algorithm)

The summary is deterministic and contains no forecast. Source: `analysis.py`, whose module docstring also documents the algorithm.

Each scored component takes a value of −1, −0.5, 0, +0.5 or +1 and has a fixed weight.

| Component | Weight | Rule |
|---|---|---|
| Short trend | 1.0 | Close vs. EMA20, plus the EMA20 slope over 5 bars (flat if within ±0.1%). Above and rising +1, above and flat +0.5, below and flat −0.5, below and falling −1, conflicting 0. |
| Medium trend | 1.5 | Same rule with SMA50 and its slope over 10 bars. |
| Long trend | 2.0 | Same rule with SMA200 and its slope over 20 bars. |
| MA cross | 1.0 | SMA50 above SMA200: +1; below: −1. |
| RSI(14) | 1.0 | 55–70: +1; 30–45: −1; otherwise 0 (values above 70 or below 30 are only flagged). |
| MACD(12,26,9) | 1.0 | MACD above its signal line: +1; below: −1. |
| ADX(14) | 1.0 | If ADX > 25: +1 when +DI > −DI, otherwise −1. If ADX ≤ 25: 0. |
| Momentum | 1.0 | 20-bar ROC above +2%: +1; below −2%: −1. |
| Breakout | 1.0 | Close above the previous 20-bar high: +1; below the 20-bar low: −1. |
| OBV | 0.5 | OBV above its 20-bar SMA: +1; below: −1. |

The score is the weighted average, `Σ(weight·value) / Σ(weight)`, taken over the components that have enough data. It lies between −1 and +1.

| Score | Rating |
|---|---|
| ≤ −0.6 | Strongly negative |
| ≤ −0.2 | Negative |
| < 0.2 | Neutral |
| < 0.6 | Positive |
| otherwise | Strongly positive |

Volatility, volume change, support/resistance levels, distance from the all-time high and maximum drawdown are shown as context only; they do not affect the score. Available timeframes: daily, weekly and monthly bars.

## Alerts

- **Level alerts** (price, RSI range, daily %) fire on the edge, once. They re-arm only after the condition stops being true, so a condition that stays true does not send repeated notifications.
- **Event alerts** (MA or MACD cross, new 52-week high or low, drawdown) get a dedupe key. A `UNIQUE (alert_id, dedupe_key)` constraint on `alert_events` rules out duplicates at the database level, even across restarts.
- **Evaluation** runs on the server, using daily bars plus the live quote (the last daily bar is updated with the fresh price).
- **Notifications** appear in the app (by polling), in the browser, natively on macOS, and optionally by SMTP email.

## Security

- **Network:** by default the app listens only on 127.0.0.1. HTTPS comes from the reverse proxy, and the example configs admit only private networks.
- **Password:** single user, hashed with PBKDF2-SHA256 (600,000 iterations). The hash is kept in an environment variable, not in code.
- **Sessions:**
  - a random token, of which only the SHA-256 hash is stored in the database;
  - the cookie is `HttpOnly`, `Secure` and `SameSite=Strict`;
  - logging out also deletes the server-side session.
- **CSRF:** every state-changing request must carry the `X-Requested-With: StockMonitor` header. A cross-site form cannot send it, and CORS is not enabled.
- **Login throttle:** 5 failed attempts per 5 minutes per IP address, plus extra rate limiting in the nginx example.
- **Input validation:** pydantic models, a symbol regex, parameters clamped to valid ranges, size limits.
- **Headers:** CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`.
- **RSS parsing** rejects DOCTYPE and ENTITY declarations (to prevent XXE).
- **macOS app:**
  - the backend listens on a random loopback port;
  - the window logs in with a random token generated on each launch (`/api/auth/desktop`, active only when `SM_DESKTOP_TOKEN` is set);
  - other local processes cannot use the API.
- **Operations:**
  - structured JSON logs with logrotate;
  - an `/api/health` endpoint;
  - a sandboxed systemd unit with `Restart=always`;
  - a daily backup timer.

## Design decisions

1. **One process, one database.** FastAPI also serves the frontend. SQLite in WAL mode is plenty for one user, and a backup is a single file.
2. **Sync endpoints on a thread pool,** because pandas and SQLite calls block. A single-flight lock per symbol makes concurrent requests for the same data share one download.
3. **Weekly and monthly bars are computed locally** from daily bars: fewer requests and consistent data.
4. **No fundamentals (P/E and the like).** Working around Yahoo's authenticated endpoints (cookie or crumb scraping, browser impersonation) conflicts with polite, rule-abiding use, so it was left out. The UI hides those fields instead of inventing values.
5. **The backend shifts the Ichimoku lines,** including the cloud projected into the future; a frontend primitive draws them.
6. **Drawings are stored as (time, price) pairs,** not bar indices, so they stay in place when the range changes.
7. **PBKDF2 for password hashing,** because macOS's system Python lacks `hashlib.scrypt`. Verification also accepts scrypt hashes where available.
8. **End-to-end tests use the installed Chrome** (`channel: chrome`), so no separate browser download is needed.
9. **The macOS app uses pywebview + PyInstaller** rather than Electron or Tauri. The app stays a single Python process with no extra runtime, and the web UI is reused unchanged.

## Extending

- **New data source:** create `sources/<name>.py` with a `DataSource` subclass and register it in `create_source()`.
- **Broker API (read-only: positions, balances):** put it in a separate module next to `MarketData`. Order execution is deliberately not supported.
- **Schema migrations:** bump `SCHEMA_VERSION` in `db.py` and add a step in `migrate()`.
