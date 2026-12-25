"""TOK-11, TOK-133 — the site's sharing image, and every reference to it, agree.

The first sharing image, ``docs/assets/social-preview-20260913.png``, has "Claude Pet",
"Claude usage" and the old address drawn into its pixels, so no text change could fix it (TOK-11).
Its replacement, ``social-preview-token-pet.png``, kept that artwork under new words.  The site
was then redrawn around a 3D desk, and the image became a picture of that first screen:
``social-preview-desk.jpg`` (TOK-133, built by ``make_social_preview.mjs``).  When the desk became a
whole room with a monitor and a cat that walks it, the picture was taken again:
``social-preview-room.jpg``.  That room was then put away for a new one — a dark studio where the
headline stands on the floor and the pet stands on a plinth inside its three usage rings — and the
picture with it: ``social-preview-space.jpg``.  The studio in turn gave way to a toy machine, a tower of
cabinets with the pet in its showcase, and the picture is of that: ``social-preview-machine.jpg``.  The
file name changes each time: sharing caches (X, Slack, Facebook …) keep an image per URL, so a new
image under an old URL would keep showing the old picture.

What these hold:

* the page's ``og:image``, ``twitter:image``, the JSON-LD ``image`` and
  ``primaryImageOfPage``, the sitemap's first image and the privacy page's ``og:image`` all name
  the same file on the site;
* that file exists under ``docs/assets``, is 1200 x 630 (what ``og:image:width`` / ``height``
  declare), is the kind of image ``og:image:type`` says, and has none of the old file names;
* the old files are gone from ``docs/assets``, so the site no longer serves the old names;
* the home page's ``dateModified`` and the sitemap's ``lastmod`` for it say the same date.

Stdlib only (the PNG and JPEG headers are read by hand).
"""
import json
import re
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SITE = "https://token-pet.brillianttiger.io/"
OLD_FILES = ("social-preview-20260913.png", "social-preview-token-pet.png", "social-preview-desk.jpg",
             "social-preview-room.jpg", "social-preview-space.jpg")


def _html():
    return (DOCS / "index.html").read_text(encoding="utf-8")


def _meta(attr, name):
    m = re.search(r'<meta %s="%s" content="([^"]+)"' % (attr, re.escape(name)), _html())
    return m.group(1) if m else None


def _graph():
    m = re.search(r'<script type="application/ld\+json" id="structured-data">(.*?)</script>', _html(), re.S)
    return json.loads(m.group(1))["@graph"]


def _node(kind):
    return [n for n in _graph() if n.get("@type") == kind][0]


def _sitemap():
    return (DOCS / "sitemap.xml").read_text(encoding="utf-8")


def _image(path):
    """(MIME type, (width, height)) of a PNG or a JPEG, read from its header."""
    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", struct.unpack(">II", data[16:24])
    assert data[:2] == b"\xff\xd8", "neither a PNG nor a JPEG"
    at = 2
    while at + 9 < len(data):
        assert data[at] == 0xFF, "lost in the JPEG"
        kind = data[at + 1]
        if kind == 0xFF:  # a fill byte before a marker
            at += 1
            continue
        (size,) = struct.unpack(">H", data[at + 2:at + 4])
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):  # a frame header: it holds the size
            height, width = struct.unpack(">HH", data[at + 5:at + 9])
            return "image/jpeg", (width, height)
        at += 2 + size
    raise AssertionError("no frame header in the JPEG")


class SocialPreview(unittest.TestCase):
    def test_every_reference_names_the_same_new_file(self):
        urls = {
            "og:image": _meta("property", "og:image"),
            "twitter:image": _meta("name", "twitter:image"),
            "SoftwareApplication.image": _node("SoftwareApplication")["image"],
            "WebPage.primaryImageOfPage": _node("WebPage")["primaryImageOfPage"],
            "sitemap": re.search(r"<image:loc>([^<]+)</image:loc>", _sitemap()).group(1),
            "privacy og:image": re.search(r'<meta property="og:image" content="([^"]+)"',
                                          (DOCS / "privacy.html").read_text(encoding="utf-8")).group(1),
        }
        self.assertEqual(len(set(urls.values())), 1, urls)
        url = urls["og:image"]
        self.assertTrue(url.startswith(SITE + "assets/"), url)
        for old in OLD_FILES:
            self.assertNotIn(old, url)

    def test_the_file_is_1200_by_630_and_what_the_page_says_it_is(self):
        url = _meta("property", "og:image")
        path = DOCS / url[len(SITE):]
        self.assertTrue(path.is_file(), path)
        kind, size = _image(path)
        self.assertEqual(size, (1200, 630))
        self.assertEqual(_meta("property", "og:image:type"), kind)
        self.assertEqual(_meta("property", "og:image:width"), "1200")
        self.assertEqual(_meta("property", "og:image:height"), "630")

    def test_old_files_are_gone(self):
        for old in OLD_FILES:
            self.assertFalse((DOCS / "assets" / old).exists(), old)
            for name in ("index.html", "sitemap.xml", "llms.txt", "llms-full.txt", "privacy.html"):
                self.assertNotIn(old, (DOCS / name).read_text(encoding="utf-8"), name)

    def test_home_page_dates_agree(self):
        lastmod = re.search(r"<loc>%s</loc>\s*<lastmod>([^<]+)</lastmod>" % re.escape(SITE), _sitemap()).group(1)
        self.assertEqual(_node("WebPage")["dateModified"], lastmod)


if __name__ == "__main__":
    unittest.main()
