#!/usr/bin/env bash
# Builds "Stock Monitor.app" and a .dmg into desktop/dist/.
#   ./desktop/build_mac.sh            (ad-hoc signed: runs on this Mac / after right-click → Open)
#   SIGN_ID="Developer ID Application: Name (TEAMID)" ./desktop/build_mac.sh   (signed + hardened runtime)
# Requires desktop/.venv (see desktop/README.md) and Node.js >= 20 for the UI build.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
PY="$HERE/.venv/bin/python"
VERSION=1.0.0

echo "==> frontend"
(cd "$ROOT/frontend" && { [ -d node_modules ] || npm ci --no-audit --no-fund; } && npm run build >/dev/null)

echo "==> icon"
mkdir -p "$HERE/build"
"$PY" "$HERE/make_icon.py" >/dev/null

echo "==> pyinstaller"
"$PY" -m PyInstaller --noconfirm --clean --log-level WARN \
  --workpath "$HERE/build/pyi" --distpath "$HERE/dist" "$HERE/StockMonitor.spec"
APP="$HERE/dist/Stock Monitor.app"

if [ -n "${SIGN_ID:-}" ]; then
  echo "==> codesign ($SIGN_ID)"
  codesign --force --deep --options runtime --timestamp \
    --entitlements "$HERE/entitlements.plist" --sign "$SIGN_ID" "$APP"
else
  echo "==> ad-hoc codesign"
  codesign --force --deep --sign - "$APP"
fi
codesign --verify --deep --strict "$APP"

echo "==> dmg"
DMG="$HERE/dist/StockMonitor-$VERSION-arm64.dmg"
STAGE="$HERE/build/dmg"
rm -rf "$STAGE" "$DMG"; mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -quiet -volname "Stock Monitor" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"
if [ -n "${SIGN_ID:-}" ]; then codesign --sign "$SIGN_ID" --timestamp "$DMG"; fi

du -sh "$APP" "$DMG"
echo "done: $APP"
echo "      $DMG"
