#!/usr/bin/env python3
"""Builds the site's own icons from the app's icon (TOK-133).

The site used the bare cat frame as its icon: a dark cat on nothing, which disappears on a dark tab bar and turns black on
an iPhone home screen. These are the app's icon instead — the cat on its mint tile — cut to the tile:

    docs/favicon.ico                    16, 32 and 48 px; what a browser asks the site's root for
    docs/assets/icon-192.png            the tile with its round corners, for browser tabs
    docs/assets/apple-touch-icon.png    180 px with no transparency (iOS rounds the corners itself)

    python3 make_site_icons.py

Needs Pillow. The art is release/icon.icns (make_icon.py builds that one); nothing new is drawn.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "release" / "icon.icns"
DOCS = ROOT / "docs"


def tile():
    """The icon's largest picture, cut to the tile itself (the margin and the soft shadow around it left out)."""
    icns = Image.open(SOURCE)
    width, height, scale = max(icns.info["sizes"], key=lambda s: s[0] * s[2])
    icns.size = (width, height)
    icns.load(scale)
    art = icns.convert("RGBA")
    solid = art.getchannel("A").point(lambda a: 255 if a > 250 else 0)
    left, top, right, bottom = solid.getbbox()
    side = max(right - left, bottom - top)
    return art.crop((left, top, left + side, top + side))


def build():
    art = tile()
    side = art.width
    art.resize((192, 192), Image.LANCZOS).save(DOCS / "assets" / "icon-192.png", optimize=True)
    art.resize((48, 48), Image.LANCZOS).save(DOCS / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    # No transparency for iOS. The tile's own top-to-bottom colour carries on into the corners: one column of it, taken past
    # the round corner and short of the cat.
    strip = art.crop((side * 26 // 100, 0, side * 26 // 100 + 1, side))
    if strip.getchannel("A").getextrema()[0] < 250:
        raise SystemExit("the column taken for the corners is not all tile")
    whole = strip.convert("RGB").resize((side, side))
    whole.paste(art, (0, 0), art)
    whole.resize((180, 180), Image.LANCZOS).save(DOCS / "assets" / "apple-touch-icon.png", optimize=True)
    for name in ("favicon.ico", "assets/icon-192.png", "assets/apple-touch-icon.png"):
        print("wrote", DOCS / name)


if __name__ == "__main__":
    build()
