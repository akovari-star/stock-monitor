# Stock Monitor – macOS app

A standalone Mac app. It runs the same backend and UI as the server version, in a native window.

## Usage

1. Open `StockMonitor-1.0.0-arm64.dmg` and drag **Stock Monitor** to Applications.
2. On first launch:
   - **If the build is not signed with a Developer ID,** macOS shows a warning. Right-click the app and choose **Open**; you only need to do this once.
   - **On macOS 15 or later,** that may not be enough. Go to System Settings → Privacy & Security and click "Open Anyway".
   - **Notifications:** the app asks for permission. Allow it so alerts show up as macOS notifications.
3. Closing and reopening:
   - Closing the window (red button) keeps the app running in the background. It keeps refreshing quotes and sending alerts.
   - To bring the window back, click the Dock icon, or use the menu bar icon → "Open Stock Monitor".
   - To quit, press Cmd+Q or use the menu bar icon → "Quit Stock Monitor".

**Requirements:** an Apple Silicon Mac (M1 or later) running macOS 14 (Sonoma) or later.

## Data and settings

| What | Where |
|---|---|
| Database (lists, drawings, alerts, settings, price cache) | `~/Library/Application Support/StockMonitor/stockmonitor.db` |
| Optional settings (email alerts, refresh interval) | `~/Library/Application Support/StockMonitor/stockmonitor.env` |
| Log | `~/Library/Logs/StockMonitor/stockmonitor.log` |

There is no password:

- The backend listens only on a random loopback port (127.0.0.1).
- The window logs in with a random token generated on each launch.
- Other local programs therefore cannot use the backend.

**Backup:** quit the app, then copy `stockmonitor.db`.

**Uninstall:** delete the app and the two folders above.

## Building

### One-time setup

Create a Python 3.12 build environment with [uv](https://docs.astral.sh/uv/), so no system Python is needed:

```bash
cd desktop && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r ../backend/requirements.txt pywebview pyinstaller pyobjc-framework-Cocoa pyobjc-framework-UserNotifications
```

### Build

This builds the UI, the icon, the `.app` and the `.dmg` into `desktop/dist/`. Building the UI needs Node.js 20 or later.

```bash
./desktop/build_mac.sh
```

### Run without packaging (development)

Notifications fall back to `osascript` in this mode.

```bash
desktop/.venv/bin/python desktop/stockmonitor_desktop.py
```

### Signing and notarization (for distribution)

To launch on other Macs without a warning, the app needs an Apple Developer ID (Apple Developer Program, USD 99/year).

1. Build and sign with the hardened runtime and `entitlements.plist`:

   ```bash
   SIGN_ID="Developer ID Application: Name (TEAMID)" ./desktop/build_mac.sh
   ```

2. Store a notarization profile once. It uses your Apple ID and an app-specific password; the command prompts for the password and saves it in the keychain.

   ```bash
   xcrun notarytool store-credentials stockmonitor --apple-id "you@example.com" --team-id TEAMID
   ```

3. Notarize the `.dmg`:

   ```bash
   xcrun notarytool submit desktop/dist/StockMonitor-1.0.0-arm64.dmg --keychain-profile stockmonitor --wait
   ```

4. Staple the notarization ticket to the `.dmg`:

   ```bash
   xcrun stapler staple desktop/dist/StockMonitor-1.0.0-arm64.dmg
   ```

## How it works

- **`stockmonitor_desktop.py`** (the launcher):
  - picks a free loopback port and generates a random token;
  - starts the FastAPI backend (uvicorn) in a background thread;
  - opens a pywebview (WKWebView) window;
  - handles Dock-icon reopen and Cmd+Q, and creates the menu bar icon;
  - posts alerts as native notifications through `UNUserNotificationCenter`.
- **Backend support:**
  - `SM_DESKTOP_TOKEN` and the `/api/auth/desktop` endpoint, active only when the launcher sets the token;
  - the `AlertEngine.on_fire` hook for native notifications.
- **Frontend desktop mode** (`/api/config` → `desktop: true`): the logout button is hidden, and macOS notifications replace browser notifications.
- **`StockMonitor.spec`:** the PyInstaller configuration (bundle id `app.stockmonitor.desktop`).
- **`make_icon.py`:** draws the icon with AppKit and builds the `.icns`.

## Limitations

- **Apple Silicon (arm64) only.** An Intel build needs a separate x86_64 Python environment. A universal2 build would need universal2 wheels for every dependency.
- **macOS 14 or later,** because the numpy wheels target macOS 14.
- **No automatic updates.** To update, drag the new `.app` into Applications. Your data is kept, and schema migrations run automatically.
- **Same Yahoo data-source limitations as the server version.** The app is for personal use; Yahoo's terms make it unsuitable for public distribution.
