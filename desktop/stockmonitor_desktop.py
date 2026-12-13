"""Stock Monitor – native macOS launcher.

Runs the unchanged FastAPI backend in a background thread on a random loopback port and
shows the UI in a native window (WKWebView through pywebview). Closing the window only
hides it: the app keeps running (Dock icon + menu bar icon) so quotes refresh and alerts
fire as native notifications. Quit with Cmd+Q or from the menu bar icon.

Data:  ~/Library/Application Support/StockMonitor/   (database, optional stockmonitor.env)
Logs:  ~/Library/Logs/StockMonitor/stockmonitor.log
"""
from __future__ import annotations

import fcntl
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

APP_NAME = "Stock Monitor"
SUPPORT = Path.home() / "Library" / "Application Support" / "StockMonitor"
LOGS = Path.home() / "Library" / "Logs" / "StockMonitor"
STATE_FILE = SUPPORT / "window.json"

log = logging.getLogger("stockmonitor.desktop")
QUITTING = False


# ---------------------------------------------------------------- paths / environment
def resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def static_dir() -> Path:
    base = resource_dir()
    return base / "frontend" if getattr(sys, "frozen", False) else base / "frontend" / "dist"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def prepare_env(port: int, token: str) -> None:
    SUPPORT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    env = {
        "SM_DATA_DIR": str(SUPPORT),
        "SM_ENV_FILE": str(SUPPORT / "stockmonitor.env"),  # optional: SMTP etc.
        "SM_BIND": "127.0.0.1",
        "SM_PORT": str(port),
        "SM_COOKIE_SECURE": "0",  # plain HTTP on loopback inside the app
        "SM_AUTH_DISABLED": "0",
        "SM_DESKTOP_TOKEN": token,
        "SM_STATIC_DIR": str(static_dir()),
        "SM_LOG_FILE": str(LOGS / "stockmonitor.log"),
        "SM_LOG_JSON": "0",
    }
    os.environ.update(env)
    if not (SUPPORT / "stockmonitor.env").exists():
        (SUPPORT / "stockmonitor.env").write_text(
            "# Stock Monitor (macOS) – optional settings, e.g. e-mail alerts:\n"
            "# SM_SMTP_HOST=smtp.example.com\n# SM_SMTP_PORT=587\n# SM_SMTP_USER=\n# SM_SMTP_PASSWORD=\n"
            "# SM_SMTP_FROM=\n# SM_SMTP_TO=\n# SM_QUOTE_INTERVAL=60\n# SM_NEWS_ENABLED=1\n"
        )
        os.chmod(SUPPORT / "stockmonitor.env", 0o600)


def single_instance_lock():
    SUPPORT.mkdir(parents=True, exist_ok=True)
    fh = open(SUPPORT / ".lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    return fh


# ---------------------------------------------------------------- backend thread
class Backend:
    def __init__(self, port: int):
        import uvicorn

        from stockmonitor.app import create_app

        self.port = port
        self.app = create_app()
        cfg = uvicorn.Config(self.app, host="127.0.0.1", port=port, log_config=None, lifespan="on",
                             access_log=False, proxy_headers=False)
        self.server = uvicorn.Server(cfg)
        self.thread = threading.Thread(target=self.server.run, name="backend", daemon=True)

    def start(self, timeout: float = 30) -> bool:
        self.thread.start()
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=1) as r:
                    if r.status == 200:
                        return True
            except Exception:
                time.sleep(0.15)
        return False

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=8)


# ---------------------------------------------------------------- native notifications
class Notifier:
    """UNUserNotificationCenter inside the .app bundle; osascript fallback when run unbundled."""

    def __init__(self):
        self.center = None
        try:
            from Foundation import NSBundle

            bundle = NSBundle.mainBundle()
            if bundle.bundleIdentifier() and str(bundle.bundlePath()).endswith(".app"):
                import UserNotifications as UN

                self.UN = UN
                self.center = UN.UNUserNotificationCenter.currentNotificationCenter()
                self.delegate = _make_un_delegate(UN)
                self.center.setDelegate_(self.delegate)
                self.center.requestAuthorizationWithOptions_completionHandler_(
                    UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound, lambda granted, err: None)
        except Exception:
            log.exception("UserNotifications unavailable, using osascript")
            self.center = None

    def __call__(self, title: str, body: str) -> None:
        if self.center is not None:
            UN = self.UN
            content = UN.UNMutableNotificationContent.alloc().init()
            content.setTitle_(title)
            content.setBody_(body)
            content.setSound_(UN.UNNotificationSound.defaultSound())
            req = UN.UNNotificationRequest.requestWithIdentifier_content_trigger_(str(uuid.uuid4()), content, None)
            self.center.addNotificationRequest_withCompletionHandler_(req, None)
            return
        script = f"display notification {json.dumps(body)} with title {json.dumps(title)} sound name \"default\""
        subprocess.run(["osascript", "-e", script], check=False, timeout=10)


def _make_un_delegate(UN):
    from Foundation import NSObject

    class UNDelegate(NSObject):
        # show banners even while the app is frontmost
        def userNotificationCenter_willPresentNotification_withCompletionHandler_(self, center, notification, handler):
            handler(UN.UNNotificationPresentationOptionBanner | UN.UNNotificationPresentationOptionList
                    | UN.UNNotificationPresentationOptionSound)

    return UNDelegate.alloc().init()


# ---------------------------------------------------------------- window state
def load_state() -> dict:
    try:
        st = json.loads(STATE_FILE.read_text())
        return {k: int(st[k]) for k in ("x", "y", "width", "height") if k in st}
    except Exception:
        return {}


def save_state(win) -> None:
    try:
        STATE_FILE.write_text(json.dumps({"x": win.x, "y": win.y, "width": win.width, "height": win.height}))
    except Exception:
        pass


# ---------------------------------------------------------------- Cocoa integration
def install_cocoa_hooks(window) -> None:
    """Runs on the main thread once the Cocoa app exists: dark appearance, Dock reopen,
    Cmd+Q handling and the menu bar status item."""
    import AppKit
    import objc
    from Foundation import NSObject
    from webview.platforms.cocoa import BrowserView

    app = AppKit.NSApplication.sharedApplication()
    app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))

    delegate_cls = BrowserView.AppDelegate
    orig_terminate = delegate_cls.applicationShouldTerminate_

    def applicationShouldTerminate_(self, sender):
        global QUITTING
        QUITTING = True
        return orig_terminate(self, sender)

    def applicationShouldHandleReopen_hasVisibleWindows_(self, sender, visible):
        show_window(window)
        return True

    objc.classAddMethods(delegate_cls, [
        objc.selector(applicationShouldTerminate_, selector=b"applicationShouldTerminate:",
                      signature=orig_terminate.signature),
        objc.selector(applicationShouldHandleReopen_hasVisibleWindows_,
                      selector=b"applicationShouldHandleReopen:hasVisibleWindows:", signature=b"Z@:@Z"),
    ])

    class StatusTarget(NSObject):
        def open_(self, sender):
            show_window(window)

        def quit_(self, sender):
            global QUITTING
            QUITTING = True
            AppKit.NSApp.terminate_(None)

    target = StatusTarget.alloc().init()
    item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(AppKit.NSVariableStatusItemLength)
    img = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_("chart.line.uptrend.xyaxis", APP_NAME)
    if img is not None:
        img.setTemplate_(True)
        item.button().setImage_(img)
    else:
        item.button().setTitle_("SM")
    item.button().setToolTip_(APP_NAME)
    menu = AppKit.NSMenu.alloc().init()
    for title, sel, key in (("Open Stock Monitor", "open:", ""), (None, None, None),
                            ("Quit Stock Monitor", "quit:", "q")):
        if title is None:
            menu.addItem_(AppKit.NSMenuItem.separatorItem())
            continue
        mi = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, sel, key)
        mi.setTarget_(target)
        menu.addItem_(mi)
    item.setMenu_(menu)
    # keep references alive for the process lifetime
    install_cocoa_hooks._keep = (target, item, menu)  # type: ignore[attr-defined]


def show_window(window) -> None:
    import AppKit

    window.show()
    AppKit.NSApp.activateIgnoringOtherApps_(True)


# ---------------------------------------------------------------- main
def main() -> int:
    lock = single_instance_lock()
    if lock is None:
        # another instance owns the data directory; LaunchServices normally activates it instead
        return 0

    port = free_port()
    token = secrets.token_urlsafe(32)
    prepare_env(port, token)
    logging.basicConfig(level=logging.INFO)

    import webview

    backend = Backend(port)
    notifier = Notifier()
    backend.app.state.svc.alerts.on_fire = notifier
    if not backend.start():
        log.error("backend did not start, see %s", LOGS)
        return 1

    st = load_state()
    window = webview.create_window(
        APP_NAME,
        url=f"http://127.0.0.1:{port}/api/auth/desktop?token={token}",
        width=st.get("width", 1400), height=st.get("height", 900),
        x=st.get("x"), y=st.get("y"),
        min_size=(760, 520), background_color="#1c1c1e", text_select=True,
    )

    def on_closing():
        save_state(window)
        if QUITTING:
            return True
        window.hide()  # keep running in the background
        return False

    window.events.closing += on_closing

    def after_start():
        from PyObjCTools import AppHelper

        AppHelper.callAfter(install_cocoa_hooks, window)

    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.start(after_start, private_mode=False, storage_path=str(SUPPORT / "webview"))
    backend.stop()
    lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
