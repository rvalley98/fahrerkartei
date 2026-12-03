"""App icons drawn with Pillow - no external assets.

    python desktop/make_icons.py <build dir>

macOS: Fahrerkartei.icns + menu bar template PNGs; Windows: Fahrerkartei.ico + tray.png.
Motif: a licence card with a person and a check mark on blue.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

BLUE = (31, 95, 191, 255)
WHITE = (255, 255, 255, 255)


def app_icon(size: int) -> Image.Image:
    s = size / 1024
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((100 * s, 100 * s, 924 * s, 924 * s), radius=185 * s, fill=BLUE)
    # licence card
    d.rounded_rectangle((190 * s, 290 * s, 834 * s, 734 * s), radius=50 * s, fill=WHITE)
    # person: head and shoulders
    d.ellipse((265 * s, 370 * s, 405 * s, 510 * s), fill=BLUE)
    d.pieslice((235 * s, 530 * s, 435 * s, 730 * s), 180, 360, fill=BLUE)
    # text lines
    for y, x2 in ((420, 740), (500, 690)):
        d.rounded_rectangle((470 * s, (y - 18) * s, x2 * s, (y + 18) * s), radius=18 * s, fill=BLUE)
    d.line(((520 * s, 610 * s), (575 * s, 665 * s), (690 * s, 545 * s)), fill=BLUE, width=max(1, int(44 * s)), joint="curve")
    return im


def menubar_icon(size: int) -> Image.Image:
    """Black on transparent; macOS tints template images for light/dark menu bars."""
    s = size / 22
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = max(1, int(1.6 * s))
    d.rounded_rectangle((2 * s, 5 * s, 20 * s, 17 * s), radius=2 * s, outline=(0, 0, 0, 255), width=w)
    d.ellipse((5 * s, 8 * s, 9 * s, 12 * s), fill=(0, 0, 0, 255))
    for y in (9, 13):
        d.line((11 * s, y * s, 17 * s, y * s), fill=(0, 0, 0, 255), width=w)
    return im


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    big = app_icon(1024)
    big.save(out / "Fahrerkartei.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    app_icon(64).save(out / "tray.png")
    if not shutil.which("iconutil"):  # Windows/Linux: no .icns needed
        return
    iconset = out / "Fahrerkartei.iconset"
    shutil.rmtree(iconset, ignore_errors=True)
    iconset.mkdir()
    for px in (16, 32, 128, 256, 512):
        app_icon(px).save(iconset / f"icon_{px}x{px}.png")
        app_icon(px * 2).save(iconset / f"icon_{px}x{px}@2x.png")
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out / "Fahrerkartei.icns")], check=True)
    shutil.rmtree(iconset)
    menubar_icon(22).save(out / "menubar.png")
    menubar_icon(44).save(out / "menubar@2x.png")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
