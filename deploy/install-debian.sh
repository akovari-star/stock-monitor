#!/usr/bin/env bash
# Stock Monitor — Debian 12/13 installer. Run as root from the unpacked source tree:
#   sudo ./deploy/install-debian.sh [--proxy nginx|apache|none] [--no-build]
# Idempotent: re-running updates code + dependencies and keeps config/data.
set -euo pipefail

PROXY=nginx
BUILD=1
while [ $# -gt 0 ]; do
  case "$1" in
    --proxy) PROXY="$2"; shift 2 ;;
    --no-build) BUILD=0; shift ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
done
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }

SRC="$(cd "$(dirname "$0")/.." && pwd)"
APP=/opt/stockmonitor
ETC=/etc/stockmonitor
DATA=/var/lib/stockmonitor
LOGD=/var/log/stockmonitor
BAK=/var/backups/stockmonitor

echo "==> packages"
apt-get update -qq
PKGS="python3 python3-venv python3-pip sqlite3 rsync ca-certificates"
case "$PROXY" in
  nginx) PKGS="$PKGS nginx" ;;
  apache) PKGS="$PKGS apache2" ;;
esac
# shellcheck disable=SC2086
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $PKGS

echo "==> user and directories"
id stockmonitor >/dev/null 2>&1 || adduser --system --group --home "$DATA" --no-create-home stockmonitor
install -d -o stockmonitor -g stockmonitor -m 750 "$DATA" "$LOGD" "$BAK"
install -d -o root -g stockmonitor -m 750 "$ETC"
install -d -m 755 "$APP"

echo "==> frontend"
if [ "$BUILD" = 1 ]; then
  NODE_MAJOR=$(node -v 2>/dev/null | sed 's/^v\([0-9]*\).*/\1/' || echo 0)
  if [ "${NODE_MAJOR:-0}" -ge 20 ]; then
    (cd "$SRC/frontend" && npm ci --no-audit --no-fund && npm run build)
  elif [ -f "$SRC/frontend/dist/index.html" ]; then
    echo "    Node.js >= 20 not found; using the prebuilt frontend/dist"
  else
    echo "Node.js >= 20 is needed to build the UI (or build frontend/dist elsewhere and copy it here)." >&2
    exit 1
  fi
fi
[ -f "$SRC/frontend/dist/index.html" ] || { echo "frontend/dist missing" >&2; exit 1; }

echo "==> code -> $APP"
rsync -a --delete \
  --exclude '.venv' --exclude 'node_modules' --exclude '__pycache__' --exclude 'test-results' \
  --exclude 'data' --exclude '*.db' \
  "$SRC/backend" "$SRC/scripts" "$SRC/deploy" "$APP/"
mkdir -p "$APP/frontend"
rsync -a --delete "$SRC/frontend/dist" "$APP/frontend/"
chown -R root:root "$APP"; chmod -R go-w "$APP"

echo "==> python venv"
[ -x "$APP/venv/bin/python" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q -r "$APP/backend/requirements.txt"

echo "==> configuration"
if [ ! -f "$ETC/stockmonitor.env" ]; then
  install -o root -g stockmonitor -m 640 "$SRC/deploy/stockmonitor.env.example" "$ETC/stockmonitor.env"
  sed -i "s|^SM_SECRET_KEY=.*|SM_SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')|" "$ETC/stockmonitor.env"
  if [ -t 0 ]; then
    echo "    Set the login password (min. 8 characters):"
    HASH_LINE=$(cd "$APP/backend" && "$APP/venv/bin/python" -m stockmonitor.cli hash-password)
    sed -i "s|^SM_PASSWORD_HASH=.*|$HASH_LINE|" "$ETC/stockmonitor.env"
  else
    echo "    !! no TTY: set SM_PASSWORD_HASH in $ETC/stockmonitor.env (stockmonitor.cli hash-password)"
  fi
fi

echo "==> systemd + logrotate"
install -m 644 "$SRC/deploy/systemd/stockmonitor.service" /etc/systemd/system/
install -m 644 "$SRC/deploy/systemd/stockmonitor-backup.service" /etc/systemd/system/
install -m 644 "$SRC/deploy/systemd/stockmonitor-backup.timer" /etc/systemd/system/
install -m 644 "$SRC/deploy/logrotate/stockmonitor" /etc/logrotate.d/stockmonitor
systemctl daemon-reload
systemctl enable --now stockmonitor.service stockmonitor-backup.timer
systemctl restart stockmonitor.service

echo "==> reverse proxy ($PROXY)"
case "$PROXY" in
  nginx)
    if [ ! -f /etc/nginx/sites-available/stockmonitor.conf ]; then
      install -m 644 "$SRC/deploy/nginx/stockmonitor.conf" /etc/nginx/sites-available/
      install -m 644 "$SRC/deploy/nginx/stockmonitor-ratelimit.conf" /etc/nginx/conf.d/
      echo "    edit server_name + certificates in /etc/nginx/sites-available/stockmonitor.conf, then:"
      echo "    ln -s ../sites-available/stockmonitor.conf /etc/nginx/sites-enabled/ && nginx -t && systemctl reload nginx"
    fi ;;
  apache)
    if [ ! -f /etc/apache2/sites-available/stockmonitor.conf ]; then
      install -m 644 "$SRC/deploy/apache/stockmonitor.conf" /etc/apache2/sites-available/
      a2enmod -q ssl proxy proxy_http headers rewrite
      echo "    edit ServerName + certificates in /etc/apache2/sites-available/stockmonitor.conf, then:"
      echo "    a2ensite stockmonitor && apachectl configtest && systemctl reload apache2"
    fi ;;
esac

echo "==> health check"
for _ in $(seq 1 20); do
  if python3 -c "import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8600/api/health',timeout=2).status==200 else 1)" 2>/dev/null; then
    echo "    OK — http://127.0.0.1:8600 (use the reverse proxy over HTTPS)"
    (cd "$APP/backend" && SM_ENV_FILE="$ETC/stockmonitor.env" sudo -u stockmonitor -E "$APP/venv/bin/python" -m stockmonitor.cli check) || true
    exit 0
  fi
  sleep 1
done
echo "service did not become healthy: journalctl -u stockmonitor -n 50" >&2
exit 1
