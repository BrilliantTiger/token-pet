"""TOK-133 — the page, the machine's modules and the files on disk agree.

The home page is one toy machine, drawn by the modules under ``docs/assets/tm/``.  The page tells the browser to fetch
them early (``<link rel="modulepreload">``), starts the first of them (``import("./assets/tm/main.js")``), and that one
imports the rest.  The lists are written in different places, so one can go stale: a module that is renamed keeps being
preloaded under its old name — a 404 on every visit, and the new one fetched late.  That shipped once on this branch
and no test noticed.  The pets are a list of the same kind: their names are in the page, in the machine and in the
names of the pictures on disk, and a pet whose picture is missing is an empty showcase that says nothing.

What these hold:

* every address the pages name with ``href``, ``src`` or ``url(...)`` that is a file of this site (not another site, not
  a place within the page) is a file under ``docs/``;
* the module the page starts is the one whose imports it preloads: every module reached from it is a file, and the page
  preloads exactly those — none missing, none left over;
* ``docs/assets/tm/`` holds no module the machine does not reach, and what stood here before it (``space.js``,
  ``space/``, ``world.js``, ``world/``) is not left on disk to be served;
* the page and the machine name the same pets, and each has its pictures: the lit relief in two sizes, the face on its
  button, and the sheet of frames the walking chapter plays — whose rows the machine reads where ``sprites.json`` says
  they are;
* the relief pictures hold a height as a fraction of a number (``HMAX``) that the script which writes them and the
  module which pushes them out each have: with two numbers every pet is flatter or fatter than it was drawn.

Stdlib only.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
ASSETS = DOCS / "assets"
TM = ASSETS / "tm"
PAGES = ("index.html", "privacy.html", "404.html")
PLAIN = re.compile(r"^[A-Za-z0-9_./-]+$")            # a file of this site: no scheme, no host, nothing put together by script
IMPORT = re.compile(r"""^\s*import\s+(?:[^'"]*?\s+from\s+)?['"](\.{1,2}/[^'"]+)['"]""", re.M)
STARTED = re.compile(r"""\bimport\(\s*["']\./([A-Za-z0-9_./-]+)["']\s*\)""")


def _home():
    return (DOCS / "index.html").read_text(encoding="utf-8")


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


def _started(case):
    """The module the page starts the machine with."""
    started = STARTED.findall(_home())
    case.assertEqual(len(started), 1, "the page starts the machine with one module")
    return DOCS / started[0]


def _pets(case):
    """The pets as the page names them, which is also how the machine has to."""
    page = json.loads(re.search(r"\bconst PETS = (\[[^\]]*\])", _home()).group(1))
    machine = re.findall(r"'(\w+)'", re.search(r"\bconst PETN = \[([^\]]*)\]", (TM / "parts.js").read_text(encoding="utf-8")).group(1))
    case.assertGreaterEqual(len(page), 2, "the page names no pets: the pattern no longer reads its script")
    case.assertEqual(machine, page, "the machine and the page name different pets")
    return page


class SiteFiles(unittest.TestCase):
    def test_every_file_a_page_names_is_a_file_of_the_site(self):
        for page in PAGES:
            names = {a for a in _addresses((DOCS / page).read_text(encoding="utf-8")) if a and PLAIN.match(a)}
            self.assertTrue(names, page)
            for address in sorted(names):
                self.assertTrue(_file_for(address).is_file(), f"{page}: {address}")

    def test_the_page_preloads_exactly_the_modules_the_machine_imports(self):
        preloaded = {(DOCS / href).resolve() for href in re.findall(r'<link rel="modulepreload" href="([^"]+)"', _home())
                     if PLAIN.match(href)}
        reached = _reach(_started(self))
        for module in sorted(reached):
            self.assertTrue(module.is_file(), f"imported, but not a file: {module.relative_to(DOCS.resolve())}")
        names = lambda paths: sorted(str(p.relative_to(DOCS.resolve())) for p in paths)
        self.assertGreater(len(reached), 1, "the machine imports nothing: the pattern no longer reads its imports")
        self.assertEqual(names(preloaded), names(reached))

    def test_no_module_is_left_behind(self):
        reached = _reach(_started(self))
        modules = sorted(TM.glob("*.js"))
        self.assertTrue(modules, "the machine's modules are no longer where this looks")
        for module in modules:
            self.assertIn(module.resolve(), reached, f"nothing imports {module.name}")
        for old in ("space.js", "space", "world.js", "world"):
            self.assertFalse((ASSETS / old).exists(), f"what stood here before the machine is still served: assets/{old}")


class Pets(unittest.TestCase):
    def test_every_pet_has_its_pictures_and_no_picture_is_of_a_pet_that_is_gone(self):
        pets = _pets(self)
        faces = re.findall(r'<img src="assets/faces/(\w+)\.webp"', _home())
        self.assertEqual(faces, pets, "the console has one face for each pet, in the machine's order")
        loader = (TM / "pet.js").read_text(encoding="utf-8")
        for piece in ("'assets/pets/'", "'-color'", "'-relief'", "'-s.webp'", "'.webp'"):
            self.assertIn(piece, loader, "pet.js no longer puts a picture's name together this way: the names below are stale")
        for pet in pets:
            for name in (f"pets/{pet}-color.webp", f"pets/{pet}-relief.webp", f"pets/{pet}-color-s.webp",
                         f"pets/{pet}-relief-s.webp", f"faces/{pet}.webp", f"sprites/{pet}.webp"):
                self.assertTrue((ASSETS / name).is_file(), f"no picture: assets/{name}")
        for folder, owner in (("pets", lambda stem: stem.split("-")[0]), ("faces", lambda stem: stem)):
            pictures = sorted((ASSETS / folder).glob("*.webp"))
            self.assertTrue(pictures, folder)
            for picture in pictures:
                self.assertIn(owner(picture.stem), pets, f"a picture of no pet: assets/{folder}/{picture.name}")

    def test_the_walking_chapter_reads_a_sheet_where_the_generator_put_its_rows(self):
        """Until sprites.json arrives the machine plays the sheets from what is written in parts.js, which has to be true of all of them."""
        sheets = json.loads((ASSETS / "sprites" / "sprites.json").read_text(encoding="utf-8"))
        parts = (TM / "parts.js").read_text(encoding="utf-8")
        table = lambda name: {k: int(v) for k, v in re.findall(r"(\w+): (\d+)", re.search(r"\b%s = \{([^}]*)\}" % name, parts).group(1))}
        rows, frames = table("ROW"), table("NF")
        self.assertTrue(rows, "the rows the machine plays are no longer read")
        self.assertEqual(sorted(frames), sorted(rows))
        self.assertEqual(sorted(sheets["pets"]), sorted(_pets(self)), "sprites.json and the page name different pets")
        for name, at in rows.items():
            self.assertIn(name, sheets["rows"], f"the sheets have no row '{name}'")
            self.assertEqual(sheets["rows"].index(name), at, f"'{name}' is not the row the machine starts from")
            fewest = min(pet[name] for pet in sheets["pets"].values())
            self.assertLessEqual(frames[name], fewest, f"'{name}': a pet's sheet has {fewest} frames, and the machine plays {frames[name]} before it knows")

    def test_the_relief_is_pushed_out_by_the_height_it_was_written_for(self):
        number = r"^HMAX = ([0-9.]+)\b"
        written = re.findall(number, (ROOT / "make_site_sprites.py").read_text(encoding="utf-8"), re.M)
        pushed = re.findall(number.replace("^", r"^const "), (TM / "pet.js").read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(written), 1, "make_site_sprites.py no longer names the height the pictures are written for")
        self.assertEqual(pushed, written, "pet.js pushes the relief out by another height than the pictures hold")
        self.assertIn("height * HMAX", (TM / "pet.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
