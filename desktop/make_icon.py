"""Draws the app icon (1024 px PNG) with AppKit and converts it to an .icns with iconutil.

    desktop/.venv/bin/python desktop/make_icon.py   ->  desktop/build/StockMonitor.icns
"""
import math
import shutil
import subprocess
from pathlib import Path

import AppKit
from Foundation import NSMakeRect, NSMakePoint

HERE = Path(__file__).resolve().parent
OUT = HERE / "build"


def draw_png(path: Path, size: int = 1024) -> None:
    img = AppKit.NSImage.alloc().initWithSize_((size, size))
    img.lockFocus()
    s = size / 1024.0
    # macOS icon grid: 824 px rounded square centred in 1024
    inset, side, radius = 100 * s, 824 * s, 185 * s
    rect = NSMakeRect(inset, inset, side, side)
    path_bg = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, radius, radius)
    grad = AppKit.NSGradient.alloc().initWithStartingColor_endingColor_(
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.20, 0.20, 0.22, 1),
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.07, 0.07, 0.08, 1))
    grad.drawInBezierPath_angle_(path_bg, -90)

    # grid lines
    AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(1, 1, 1, 0.07).setStroke()
    for k in range(1, 4):
        y = inset + side * k / 4
        ln = AppKit.NSBezierPath.bezierPath()
        ln.moveToPoint_(NSMakePoint(inset + 70 * s, y))
        ln.lineToPoint_(NSMakePoint(inset + side - 70 * s, y))
        ln.setLineWidth_(4 * s)
        ln.stroke()

    # price line (deterministic "chart")
    pts = []
    n = 40
    for i in range(n + 1):
        x = inset + 90 * s + (side - 180 * s) * i / n
        v = 0.22 + 0.55 * i / n + 0.07 * math.sin(i / 2.2) + 0.04 * math.sin(i / 0.9)
        pts.append((x, inset + 120 * s + (side - 300 * s) * v))
    area = AppKit.NSBezierPath.bezierPath()
    area.moveToPoint_(NSMakePoint(pts[0][0], inset + 90 * s))
    for x, y in pts:
        area.lineToPoint_(NSMakePoint(x, y))
    area.lineToPoint_(NSMakePoint(pts[-1][0], inset + 90 * s))
    area.closePath()
    AppKit.NSGradient.alloc().initWithStartingColor_endingColor_(
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.19, 0.82, 0.35, 0.45),
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.19, 0.82, 0.35, 0.0)).drawInBezierPath_angle_(area, -90)
    line = AppKit.NSBezierPath.bezierPath()
    line.moveToPoint_(NSMakePoint(*pts[0]))
    for x, y in pts[1:]:
        line.lineToPoint_(NSMakePoint(x, y))
    line.setLineWidth_(26 * s)
    line.setLineJoinStyle_(AppKit.NSLineJoinStyleRound)
    line.setLineCapStyle_(AppKit.NSLineCapStyleRound)
    AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.19, 0.82, 0.35, 1).setStroke()
    line.stroke()
    img.unlockFocus()

    rep = AppKit.NSBitmapImageRep.imageRepWithData_(img.TIFFRepresentation())
    data = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
    data.writeToFile_atomically_(str(path), True)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    master = OUT / "icon_1024.png"
    draw_png(master)
    iconset = OUT / "StockMonitor.iconset"
    shutil.rmtree(iconset, ignore_errors=True)
    iconset.mkdir()
    for base in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = base * scale
            name = f"icon_{base}x{base}{'@2x' if scale == 2 else ''}.png"
            subprocess.run(["sips", "-z", str(px), str(px), str(master), "--out", str(iconset / name)],
                           check=True, capture_output=True)
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(OUT / "StockMonitor.icns")], check=True)
    print(OUT / "StockMonitor.icns")


if __name__ == "__main__":
    main()
