"""TOK-11 — the site's sharing image is the Token Pet one, and every reference agrees.

The first sharing image, ``docs/assets/social-preview-20260913.png``, has "Claude Pet",
"Claude usage" and the old address drawn into its pixels, so no text change can fix it.  It is
replaced by a new file, and the file name changes too: sharing caches (X, Slack, Facebook …)
keep an image per URL, so a new image under the old URL would keep showing the old words.

What these hold:

* the page's ``og:image``, ``twitter:image``, the JSON-LD ``image`` and
  ``primaryImageOfPage``, and the sitemap's first image all name the same file on the site;
* that file exists under ``docs/assets``, is a 1200 x 630 PNG (what ``og:image:width`` /
  ``height`` declare), and is not the old file name;
* the old file is gone from ``docs/assets``, so the site no longer serves the old name;
* the home page's ``dateModified`` and the sitemap's ``lastmod`` for it say the same date.

Stdlib only (the PNG header is read by hand).
"""
import json
import re
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SITE = "https://token-pet.brillianttiger.io/"
OLD_FILE = "social-preview-20260913.png"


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


def _png_size(path):
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    return struct.unpack(">II", head[16:24])


class SocialPreview(unittest.TestCase):
    def test_every_reference_names_the_same_new_file(self):
        urls = {
            "og:image": _meta("property", "og:image"),
            "twitter:image": _meta("name", "twitter:image"),
            "SoftwareApplication.image": _node("SoftwareApplication")["image"],
            "WebPage.primaryImageOfPage": _node("WebPage")["primaryImageOfPage"],
            "sitemap": re.search(r"<image:loc>([^<]+)</image:loc>", _sitemap()).group(1),
        }
        self.assertEqual(len(set(urls.values())), 1, urls)
        url = urls["og:image"]
        self.assertTrue(url.startswith(SITE + "assets/"), url)
        self.assertNotIn(OLD_FILE, url)

    def test_the_file_is_a_1200_by_630_png(self):
        url = _meta("property", "og:image")
        path = DOCS / url[len(SITE):]
        self.assertTrue(path.is_file(), path)
        self.assertEqual(_png_size(path), (1200, 630))
        self.assertEqual(_meta("property", "og:image:width"), "1200")
        self.assertEqual(_meta("property", "og:image:height"), "630")

    def test_old_file_is_gone(self):
        self.assertFalse((DOCS / "assets" / OLD_FILE).exists())
        for name in ("index.html", "sitemap.xml", "llms.txt", "llms-full.txt", "privacy.html"):
            self.assertNotIn(OLD_FILE, (DOCS / name).read_text(encoding="utf-8"), name)

    def test_home_page_dates_agree(self):
        lastmod = re.search(r"<loc>%s</loc>\s*<lastmod>([^<]+)</lastmod>" % re.escape(SITE), _sitemap()).group(1)
        self.assertEqual(_node("WebPage")["dateModified"], lastmod)


if __name__ == "__main__":
    unittest.main()
