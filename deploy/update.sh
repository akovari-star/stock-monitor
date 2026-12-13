#!/usr/bin/env bash
# Update an installed Stock Monitor from a new source tree:
#   sudo ./deploy/update.sh [--proxy none] [--no-build]
# Takes a backup first, then re-runs the (idempotent) installer, which keeps config and data.
# Database schema migrations run automatically on start.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
SRC="$(cd "$(dirname "$0")/.." && pwd)"
if [ -x /opt/stockmonitor/scripts/backup.sh ]; then
  sudo -u stockmonitor SM_ENV_FILE=/etc/stockmonitor/stockmonitor.env /opt/stockmonitor/scripts/backup.sh /var/backups/stockmonitor 14
fi
args=("$@")
printf '%s\n' "${args[@]:-}" | grep -q -- '--proxy' || args+=(--proxy none)
exec "$SRC/deploy/install-debian.sh" "${args[@]}"
