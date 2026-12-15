# Stock Monitor

A self-hosted, single-user stock watchlist and technical-analysis web app with a dark interface modelled on Apple Stocks. The default language is English; the interface can be switched to Hungarian.

It also ships as a native macOS app (see [desktop/README.md](desktop/README.md)).

![Stock Monitor – technical analysis view of NVDA with candlesticks, SMA 50/200 and RSI](docs/screenshot.webp)

> Not investment advice. The app places no orders and makes no forecasts: the technical summary describes the current state of the indicators using deterministic rules.

## Features

- **Watchlists**
  - Search by ticker, ISIN or name.
  - Multiple lists with renaming, groups, drag-and-drop ordering, and sorting by name, change or custom order.
  - Intraday sparklines, autosave, a virtualized list and keyboard navigation.
- **Price view**
  - Ranges: 1D, 1W, 1M, 3M, 6M, YTD, 1Y, 2Y, 5Y, 10Y and ALL, with automatic resolution.
  - Chart types: area, line, candlestick or OHLC.
  - Linear or log scale, volume, dividend and split markers, fullscreen.
  - Scroll left to load older history automatically, back to the data source's limit for the current resolution.
  - A statistics table that shows only real data.
- **Technical analysis**
  - Indicators: SMA, EMA, RSI, MACD, Bollinger Bands, ATR, ADX, Stochastic, VWAP, OBV, Ichimoku and Fibonacci.
  - Each indicator's period, colour, line width and visibility can be set.
  - Oscillators appear in synchronized panes.
  - Drawing tools: horizontal and vertical line, trend line, channel, zone, Fibonacci, rectangle, text and measure. Drawings are saved per instrument.
  - A deterministic five-level technical summary for daily, weekly and monthly timeframes, with a numeric reason for every finding.
- **Compare**
  - Absolute, percentage, or normalized to 100.
  - Optional common currency (EUR, USD, CHF or HUF) and a dividend-adjusted variant.
  - Series are aligned across different trading days and time zones.
- **Alerts**
  - Conditions: price above or below a level, daily % move, RSI range, MA cross, MACD cross, new 52-week high or low, and drawdown from peak.
  - Notifications in the app, in the browser (or natively on macOS), and by SMTP email.
  - Evaluated on the server, with no duplicate notifications.
- **News** per instrument; can be switched off.
- **Caching**
  - The browser never calls Yahoo directly.
  - Local OHLCV storage with incremental updates.
  - Request coalescing, rate limiting and exponential backoff.
  - Background refresh.
  - If the data source is down, the last stored data is shown with a warning.

## Quick start (development)

Set up the backend virtual environment:

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

Build the frontend:

```bash
cd frontend && npm ci && npm run build
```

Start the development server:

```bash
./scripts/dev-server.sh
```

Then open http://127.0.0.1:8600. The dev script disables login and stores data in `~/.stockmonitor-dev`.

For live reload, also run `cd frontend && npm run dev` and open http://localhost:5173. It proxies `/api` requests to port 8600.

- Production install on Debian: [INSTALL.md](INSTALL.md)
- Native macOS app (.app / .dmg): [desktop/README.md](desktop/README.md)
- Design and architecture: [ARCHITECTURE.md](ARCHITECTURE.md)

## Tests

Backend tests:

```bash
cd backend && .venv/bin/python -m pytest -q
```

Frontend unit tests:

```bash
cd frontend && npm test
```

End-to-end tests (build first):

```bash
cd frontend && npm run build && npm run e2e
```

- **pytest:** indicators (checked against independent reference values), data handling and caching, the API, authentication and security headers, alerts, and the analysis.
- **vitest:** formatting, time-to-index mapping, and list sorting.
- **Playwright**
  - Starts a deterministic backend that uses the offline `FakeSource` (`backend/tests/e2e_server.py`).
  - Covers login, the watchlist, search and add, ranges, technical mode, drawing, compare and alerts.
  - Saves screenshots to `e2e/screenshots/`.
  - Uses the installed Google Chrome by default; set `PW_CHANNEL=chromium` to use Playwright's own Chromium.

## Layout

```
backend/stockmonitor/   FastAPI app (app.py), data sources (sources/), cache (marketdata.py),
                        indicators, analysis, compare, alerts, scheduler, auth, CLI
backend/tests/          pytest + FakeSource + e2e server
frontend/src/           React + TypeScript (Vite), Lightweight Charts, zustand
frontend/e2e/           Playwright tests
deploy/                 Debian installer and updater, systemd, nginx, Apache, logrotate, env example
desktop/                macOS app: launcher, PyInstaller spec, icon, build_mac.sh
scripts/                dev-server.sh, backup.sh, restore.sh
Dockerfile, docker-compose.yml   optional container setup
```

## Data source limitations

The full list is in the [Limitations](INSTALL.md#limitations) section of INSTALL.md. In short:

- P/E, forward P/E, EPS, market cap and beta are not available, because they need an authenticated Yahoo endpoint, which this app does not use.
- Intraday history is limited: 5- and 15-minute data goes back about 60 days, and hourly data about 2 years.
- Quotes from most non-US exchanges are delayed by 15–20 minutes; the interface shows when a quote is delayed.
- The Yahoo endpoints are unofficial and have no SLA. The app is for personal use only.

## License

The code is released under the [MIT License](LICENSE).

Market data is not covered by this license. It comes from Yahoo Finance's unofficial endpoints and is subject to Yahoo's terms of service; use it for personal purposes only.
