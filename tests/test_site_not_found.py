"""TOK-133 — the page for addresses the site does not have.

GitHub Pages answers every unknown address with ``docs/404.html``, at whatever depth the address
has (``/nothing``, ``/a/b/c``).  So the page cannot use relative addresses the way the other pages
do: ``assets/x.png`` would be looked for under the mistyped folder.  What these hold:

* the page exists, asks search engines not to index it, and the sitemap does not list it;
* every address in it — links, icons, the pictures its style sheet names — is either a full
  ``https://`` address or starts at the site's root; each root address is a file under ``docs/``,
  and a ``#part`` is a part the home page has;
* each language says every line the markup has a place for, and nothing else.

Stdlib only.
"""
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
PAGE = DOCS / "404.html"


def _page():
    return PAGE.read_text(encoding="utf-8")


def _addresses(html):
    found = re.findall(r'(?:href|src)="([^"]+)"', html)
    found += [a.strip("'\"") for a in re.findall(r"url\(([^)]+)\)", html)]
    return found


class NotFoundPage(unittest.TestCase):
    def test_it_is_kept_out_of_search(self):
        html = _page()
        self.assertRegex(html, r'<meta name="robots" content="noindex[^"]*">')
        self.assertNotIn("404", (DOCS / "sitemap.xml").read_text(encoding="utf-8"))
        self.assertNotIn('rel="canonical"', html)

    def test_every_address_starts_at_the_root_and_leads_somewhere(self):
        home = (DOCS / "index.html").read_text(encoding="utf-8")
        addresses = _addresses(_page())
        self.assertTrue(any(a.startswith("/assets/") for a in addresses), addresses)
        for address in addresses:
            if address.startswith("https://"):
                continue
            self.assertRegex(address, r"^/(?!/)", f"{address} is not a root address")
            path, _, part = address.partition("#")
            target = DOCS / (path.lstrip("/") or "index.html")
            self.assertTrue(target.is_file(), address)
            if part:
                self.assertEqual(target.name, "index.html", address)
                self.assertIn(f'id="{part}"', home, address)

    def test_each_language_says_every_line(self):
        html = _page()
        places = set(re.findall(r'data-copy="([^"]+)"', html))
        self.assertTrue(places)
        for place in places:  # English is the markup itself
            self.assertRegex(html, rf'data-copy="{place}">[^<]+<')
        languages = dict(re.findall(r"^\s*(ko|ja|es): \{(.*)\},?$", html, re.M))
        self.assertEqual(sorted(languages), ["es", "ja", "ko"])
        for language, body in languages.items():
            keys = set(re.findall(r'(\w+): "', body))
            self.assertEqual(keys, places | {"title"}, language)


if __name__ == "__main__":
    unittest.main()
