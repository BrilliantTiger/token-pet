"""TOK-133 — the site's icons are files the site has.

A page names its icons in ``<link rel="icon">`` and ``<link rel="apple-touch-icon">``.  A browser
also asks the site's root for ``/favicon.ico`` when nothing names one (a text file opened by
itself, a crawler).  The icons are the app's icon cut to its tile (``make_site_icons.py``); the
bare cat frame they replace disappeared on a dark tab bar.  What these hold:

* the home page and the privacy page name the same icons, by relative addresses (the preview copy
  of the site lives in a folder), and every one is a file under ``docs/``;
* ``docs/favicon.ico`` is an icon file with the 16 and 32 px sizes a tab uses;
* the iPhone icon is 180 px square and has no transparency — iOS paints what is transparent black.

Stdlib only (the ICO and PNG headers are read by hand).
"""
import re
import struct
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
PAGES = ("index.html", "privacy.html")


def _icons(page):
    html = (DOCS / page).read_text(encoding="utf-8")
    found = {}
    for tag in re.findall(r"<link\b[^>]*>", html[:html.index("</head>")]):
        rel = re.search(r'rel="([^"]+)"', tag)
        href = re.search(r'href="([^"]+)"', tag)
        if rel and href and rel.group(1) in ("icon", "apple-touch-icon"):
            found.setdefault(rel.group(1), []).append(href.group(1))
    return found


class SiteIcons(unittest.TestCase):
    def test_pages_name_icons_the_site_has(self):
        for page in PAGES:
            icons = _icons(page)
            self.assertEqual(sorted(icons), ["apple-touch-icon", "icon"], page)
            for href in icons["icon"] + icons["apple-touch-icon"]:
                self.assertNotRegex(href, r"^(?:[a-z]+:|/)", f"{page}: {href} is not a relative address")
                self.assertTrue((DOCS / href).is_file(), f"{page}: {href}")
        self.assertEqual(_icons("index.html"), _icons("privacy.html"))

    def test_the_root_has_a_favicon(self):
        data = (DOCS / "favicon.ico").read_bytes()
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind), (0, 1), "not an ICO file")
        sizes = {data[6 + 16 * i] or 256 for i in range(count)}
        self.assertLessEqual({16, 32}, sizes)

    def test_the_iphone_icon_is_opaque(self):
        (href,) = _icons("index.html")["apple-touch-icon"]
        data = (DOCS / href).read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", "not a PNG")
        width, height, _depth, colour = struct.unpack(">IIBB", data[16:26])
        self.assertEqual((width, height), (180, 180))
        self.assertEqual(colour, 2, "colour type 2 is plain RGB: no alpha channel")
        self.assertNotIn(b"tRNS", data)


if __name__ == "__main__":
    unittest.main()
