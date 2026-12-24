"""TOK-133 — the page, the room's modules and the files on disk agree.

The home page tells the browser to fetch the room's modules early (``<link rel="modulepreload">``) and
``docs/assets/space.js`` imports them.  The two lists are written in different places, so one can go stale: a module that
is renamed keeps being preloaded under its old name — a 404 on every visit, and the new one fetched late.  That shipped
once on this branch and no test noticed.  What these hold:

* every address the pages name with ``href``, ``src`` or ``url(...)`` that is a file of this site (not another site, not
  a place within the page) is a file under ``docs/``;
* every module ``space.js`` reaches through its relative imports is a file, and the home page preloads exactly those —
  none missing, none left over;
* ``docs/assets/space/`` holds no module the room does not reach, and the room that stood here before it
  (``world.js``, ``world/``) is not left on disk to be served.

Stdlib only.
"""
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
SPACE = DOCS / "assets" / "space.js"
PAGES = ("index.html", "privacy.html", "404.html")
PLAIN = re.compile(r"^[A-Za-z0-9_./-]+$")            # a file of this site: no scheme, no host, nothing put together by script
IMPORT = re.compile(r"""^\s*import\s+(?:[^'"]*?\s+from\s+)?['"](\.{1,2}/[^'"]+)['"]""", re.M)


def _addresses(html):
    """What a page names in href / src attributes and CSS url(...), without the part after # or ?."""
    found = set(re.findall(r'\b(?:href|src)="([^"]*)"', html))
    found |= {u.strip("'\"") for u in re.findall(r"url\(([^)\s]+)\)", html)}
    return {a.split("#")[0].split("?")[0] for a in found}


def _file_for(address):
    """The file GitHub Pages answers a site address with: /x is from the root, x/ is x/index.html."""
    path = DOCS / address.lstrip("/")
    return path / "index.html" if address.endswith("/") or path.is_dir() else path


def _reach(start):
    """Every module reached from one through relative imports, itself included."""
    seen, todo = set(), [start.resolve()]
    while todo:
        module = todo.pop()
        if module in seen:
            continue
        seen.add(module)
        if module.is_file():
            todo += [(module.parent / spec).resolve() for spec in IMPORT.findall(module.read_text(encoding="utf-8"))]
    return seen


class SiteFiles(unittest.TestCase):
    def test_every_file_a_page_names_is_a_file_of_the_site(self):
        for page in PAGES:
            names = {a for a in _addresses((DOCS / page).read_text(encoding="utf-8")) if a and PLAIN.match(a)}
            self.assertTrue(names, page)
            for address in sorted(names):
                self.assertTrue(_file_for(address).is_file(), f"{page}: {address}")

    def test_the_page_preloads_exactly_the_modules_the_room_imports(self):
        html = (DOCS / "index.html").read_text(encoding="utf-8")
        preloaded = {(DOCS / href).resolve() for href in re.findall(r'<link rel="modulepreload" href="([^"]+)"', html)
                     if PLAIN.match(href)}
        reached = _reach(SPACE)
        for module in sorted(reached):
            self.assertTrue(module.is_file(), f"imported, but not a file: {module.relative_to(DOCS.resolve())}")
        names = lambda paths: sorted(str(p.relative_to(DOCS.resolve())) for p in paths)
        self.assertGreater(len(reached), 1, "space.js imports nothing: the pattern no longer reads its imports")
        self.assertEqual(names(preloaded), names(reached))

    def test_no_module_is_left_behind(self):
        reached = _reach(SPACE)
        for module in sorted((DOCS / "assets" / "space").glob("*.js")):
            self.assertIn(module.resolve(), reached, f"nothing imports {module.name}")
        self.assertFalse((DOCS / "assets" / "world.js").exists(), "the room before this one is still served")
        self.assertFalse((DOCS / "assets" / "world").exists(), "the room before this one is still served")


if __name__ == "__main__":
    unittest.main()
