#!/usr/bin/env bash
# Local development server: backend on 127.0.0.1:8600 serving frontend/dist.
# Auth is disabled and cookies are not "Secure" – never use these settings in production.
set -euo pipefail
cd "$(dirname "$0")/../backend"
export SM_DATA_DIR="${SM_DATA_DIR:-$HOME/.stockmonitor-dev}"
export SM_AUTH_DISABLED="${SM_AUTH_DISABLED:-1}"
export SM_COOKIE_SECURE=0
export SM_LOG_JSON="${SM_LOG_JSON:-0}"
exec .venv/bin/python -m stockmonitor
