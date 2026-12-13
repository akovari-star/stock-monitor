# PyInstaller spec for the macOS app.  Build with:  ./desktop/build_mac.sh
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

HERE = Path(SPECPATH)
ROOT = HERE.parent
VERSION = "1.0.0"

hidden = (collect_submodules("uvicorn") + collect_submodules("stockmonitor")
          + ["webview.platforms.cocoa", "UserNotifications", "PyObjCTools.AppHelper"])

a = Analysis(
    [str(HERE / "stockmonitor_desktop.py")],
    pathex=[str(ROOT / "backend")],
    datas=[(str(ROOT / "frontend" / "dist"), "frontend")],
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "matplotlib", "IPython", "PyQt5", "PyQt6", "PySide6", "gi", "cefpython3"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Stock Monitor", console=False,
          argv_emulation=False, target_arch="arm64", codesign_identity=None, entitlements_file=None)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Stock Monitor")
app = BUNDLE(
    coll,
    name="Stock Monitor.app",
    icon=str(HERE / "build" / "StockMonitor.icns"),
    bundle_identifier="app.stockmonitor.desktop",
    version=VERSION,
    info_plist={
        "CFBundleName": "Stock Monitor",
        "CFBundleDisplayName": "Stock Monitor",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "14.0",
        "LSApplicationCategoryType": "public.app-category.finance",
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        "NSHumanReadableCopyright": "Stock Monitor – for personal use",
    },
)
