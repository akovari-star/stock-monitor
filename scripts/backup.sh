#!/usr/bin/env bash
# Online, consistent SQLite backup (safe while the service runs).
#   scripts/backup.sh [DEST_DIR] [KEEP_DAYS]
# Uses the env file (SM_ENV_FILE, default /etc/stockmonitor/stockmonitor.env) to find the DB.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-/var/backups/stockmonitor}"
KEEP="${2:-14}"
PY="${SM_PYTHON:-$ROOT/venv/bin/python}"
[ -x "$PY" ] || PY="$ROOT/backend/.venv/bin/python"
export SM_ENV_FILE="${SM_ENV_FILE:-/etc/stockmonitor/stockmonitor.env}"
mkdir -p "$DEST"
FILE="$DEST/stockmonitor-$(date +%Y%m%d-%H%M%S).db"
cd "$ROOT/backend"
"$PY" -m stockmonitor.cli backup "$FILE"
gzip -f "$FILE"
find "$DEST" -name 'stockmonitor-*.db.gz' -mtime +"$KEEP" -delete
echo "backup: $FILE.gz"
