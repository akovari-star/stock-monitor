#!/usr/bin/env bash
# Restore a backup made by backup.sh. Stops and restarts the service.
#   sudo scripts/restore.sh /var/backups/stockmonitor/stockmonitor-YYYYmmdd-HHMMSS.db.gz
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${1:?usage: restore.sh BACKUP(.db|.db.gz)}"
PY="${SM_PYTHON:-$ROOT/venv/bin/python}"
[ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
export SM_ENV_FILE="${SM_ENV_FILE:-/etc/stockmonitor/stockmonitor.env}"
SVC="${SM_SERVICE:-stockmonitor}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
if [[ "$SRC" == *.gz ]]; then gunzip -c "$SRC" > "$TMP/restore.db"; else cp "$SRC" "$TMP/restore.db"; fi
chmod 644 "$TMP/restore.db"; chmod 755 "$TMP"
HAVE_SYSTEMD=0
if command -v systemctl >/dev/null && systemctl list-unit-files "$SVC.service" >/dev/null 2>&1; then HAVE_SYSTEMD=1; fi
[ "$HAVE_SYSTEMD" = 1 ] && systemctl stop "$SVC"
cd "$ROOT/backend"
if id stockmonitor >/dev/null 2>&1 && [ "$(id -u)" = 0 ]; then
  sudo -u stockmonitor -E "$PY" -m stockmonitor.cli restore "$TMP/restore.db"
else
  "$PY" -m stockmonitor.cli restore "$TMP/restore.db"
fi
[ "$HAVE_SYSTEMD" = 1 ] && systemctl start "$SVC"
echo "restored from $SRC"
