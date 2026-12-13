# Installation (Debian 12 / 13)

## Requirements

- Debian 12 (bookworm) or 13 (trixie), with root access.
- Python 3.9 or newer; Debian includes it by default (3.11 or 3.13).
- **Node.js 20 or newer, only for building the frontend.**
  - Debian 12's packaged Node.js (18) is too old.
  - In that case, build the frontend on another machine (`cd frontend && npm ci && npm run build`), copy `frontend/dist` over, and run the installer with `--no-build`.
  - If the installer finds no suitable Node.js, it uses an existing `dist` automatically.
- A TLS certificate for the reverse proxy: your own CA, mkcert, or Let's Encrypt if the host has a public name.

## Step by step

### 1. Run the installer

Copy the source to the server (for example `/root/stockmonitor-src`), then run:

```bash
sudo ./deploy/install-debian.sh --proxy nginx
```

The `--proxy` option accepts `nginx`, `apache` or `none`.

The script:

- installs the packages it needs (python3-venv, sqlite3, rsync, and nginx or apache2);
- creates the `stockmonitor` system user;
- creates these directories:
  - `/opt/stockmonitor` (code and virtualenv)
  - `/var/lib/stockmonitor` (database)
  - `/var/log/stockmonitor` (logs)
  - `/var/backups/stockmonitor` (backups)
- builds the frontend and creates the Python virtualenv;
- creates `/etc/stockmonitor/stockmonitor.env` with a random secret key and the hash of the password you enter;
- enables `stockmonitor.service` and the daily backup timer (`stockmonitor-backup.timer`);
- installs the logrotate configuration;
- finishes with a health check.

### 2. Configure the reverse proxy

**nginx**

1. Edit `/etc/nginx/sites-available/stockmonitor.conf`: set `server_name`, `ssl_certificate` and `ssl_certificate_key`.
2. Enable the site and reload:

```bash
sudo ln -s ../sites-available/stockmonitor.conf /etc/nginx/sites-enabled/ && sudo nginx -t && sudo systemctl reload nginx
```

**Apache**

1. Edit `/etc/apache2/sites-available/stockmonitor.conf`.
2. Enable the site and reload:

```bash
sudo a2ensite stockmonitor && sudo apachectl configtest && sudo systemctl reload apache2
```

The example configs only accept private address ranges (`allow` / `Require ip`). Expose the app to the internet only deliberately; putting it behind a VPN is recommended.

### 3. Log in

Open `https://<server-name>/` and log in.

### Changing the password

Generate a new password hash:

```bash
cd /opt/stockmonitor/backend && sudo -u stockmonitor /opt/stockmonitor/venv/bin/python -m stockmonitor.cli hash-password
```

Put the printed `SM_PASSWORD_HASH=...` line into `/etc/stockmonitor/stockmonitor.env`, then restart the service:

```bash
sudo systemctl restart stockmonitor
```

### Configuration

All settings live in `/etc/stockmonitor/stockmonitor.env`; the template is `deploy/stockmonitor.env.example`. The most important ones:

| Variable | Default | Meaning |
|---|---|---|
| `SM_BIND` / `SM_PORT` | 127.0.0.1 / 8600 | Address and port to listen on. Do not use 0.0.0.0 without a proxy. |
| `SM_PASSWORD_HASH` | – | **Required.** |
| `SM_COOKIE_SECURE` | 1 | Keep it at 1 behind HTTPS. |
| `SM_QUOTE_INTERVAL` / `_CLOSED` | 60 / 900 s | How often quotes refresh while markets are open / closed. |
| `SM_MAX_CONCURRENCY` / `SM_RATE_PER_SEC` | 4 / 2 | Limits that keep the load on the data source low. |
| `SM_SMTP_*` | – | Email alerts. Test them in Alerts → "Test email". |
| `SM_NEWS_ENABLED` | 1 | News. Can also be switched off in the UI. |
| `SM_LOG_FILE` | /var/log/stockmonitor/… | Leave it empty to log to journald. |

Check the configuration:

```bash
cd /opt/stockmonitor/backend && sudo -u stockmonitor SM_ENV_FILE=/etc/stockmonitor/stockmonitor.env /opt/stockmonitor/venv/bin/python -m stockmonitor.cli check
```

## Operations

Service status:

```bash
systemctl status stockmonitor
```

Follow the service journal:

```bash
journalctl -u stockmonitor -f
```

Follow the application log file:

```bash
tail -f /var/log/stockmonitor/stockmonitor.log
```

Health check:

```bash
curl -s http://127.0.0.1:8600/api/health
```

- The systemd service restarts automatically (`Restart=always`).
- Logs rotate daily and are kept for 14 days (`/etc/logrotate.d/stockmonitor`).

### Backup and restore

**Automatic backup:** runs daily at 03:15 and keeps 14 days of backups in `/var/backups/stockmonitor/stockmonitor-*.db.gz`.

**Manual backup** (safe while the service is running):

```bash
sudo -u stockmonitor SM_ENV_FILE=/etc/stockmonitor/stockmonitor.env /opt/stockmonitor/scripts/backup.sh /var/backups/stockmonitor 14
```

**Restore:** the script stops the service, checks the backup's integrity, writes the database back, and restarts the service.

```bash
sudo /opt/stockmonitor/scripts/restore.sh /var/backups/stockmonitor/stockmonitor-20261213-031500.db.gz
```

## Updating

1. Copy the new source tree to the server.
2. Run the updater:

```bash
sudo ./deploy/update.sh
```

The updater:

- takes a backup first;
- re-runs the idempotent installer, which keeps your configuration and data and updates the code and dependencies;
- restarts the service.

Database schema migrations run automatically on startup.

3. Check the health endpoint and the logs.

**If something goes wrong:** restore the pre-update backup with `restore.sh` and reinstall the previous source version.

## Docker (optional)

1. Create the env file from the template:

```bash
cp deploy/stockmonitor.env.example stockmonitor.env
```

2. Set `SM_PASSWORD_HASH` in `stockmonitor.env`.
3. Build and start the container:

```bash
docker compose up -d --build
```

The container publishes only on 127.0.0.1:8600, so it still needs a reverse proxy in front of it. Data is kept in the `stockmonitor-data` volume.

## Limitations

### Limited by the data source (Yahoo Finance)

1. **P/E, forward P/E, EPS, market cap and beta are not available.**
   - They need Yahoo's `quoteSummary` endpoint, which requires cookie/crumb authentication; working around that was deliberately left out.
   - The statistics table hides these fields instead of inventing values.
   - The `DataSource.fundamentals()` hook is ready for a future adapter that uses an official API.
2. **Intraday history** goes back about 60 days for 5- and 15-minute data, and about 2 years for hourly data.
   - So 1D uses 5-minute bars, 1W uses 15-minute bars, and 1M uses hourly bars.
   - 3M and longer ranges use daily, weekly or monthly bars.
3. **Delayed quotes.** Many non-US exchanges (for example BÉT, XETRA and SIX) are delayed by 15–20 minutes. The UI marks such quotes as "Delayed" when the source reports the delay.
4. **News**
   - The RSS feed often returns general market news rather than news about the specific instrument.
   - It can be empty for less-known stocks, such as those listed on BÉT.
   - Summaries appear only when the feed provides them.
5. **ISIN search** depends on Yahoo's search, which does not know every ISIN, especially for smaller European stocks.
6. **Market state and holidays.**
   - Open/closed state is derived from the source's current trading period.
   - The source provides no exchange holiday calendar, so on a holiday "closed" follows from the lack of fresh data.
7. **Adjusted prices.** Yahoo provides only the adjusted close, not adjusted OHLC. The dividend-adjusted comparison is therefore available only for daily and longer ranges, based on the close.
8. **Unofficial endpoints with no SLA.**
   - Format changes or blocking can happen at any time. If they do, the app shows the last stored data with a warning.
   - For personal use under Yahoo's terms of service.
9. **Intraday comparison in a common currency** uses daily FX rates (that day's closing rate), not minute-by-minute rates.

### Not implemented or simplified

10. **Single user:** no user management and no two-factor authentication.
11. **No order execution or broker API,** by design. The architecture allows adding a read-only broker integration.
12. **Browser notifications** need browser permission and an HTTPS or localhost origin. There is no push service, so nothing arrives while the tab is closed; email covers that case. The macOS app shows native notifications instead.
13. **Drawings:** channel and Fibonacci levels are fixed (0, 23.6, 38.2, 50, 61.8, 78.6 and 100%) and cannot be edited in the UI. Colour, width and text can be edited.
14. **Screenshot comparison with the reference:** Playwright takes screenshots and checks the layout. A pixel-exact comparison with Apple Stocks isn't possible because the data and fonts differ; differences were fixed by visual inspection.
