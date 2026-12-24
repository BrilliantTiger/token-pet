"""TOK-133 — the room's ledger and the page agree.

The home page is one 3D room.  Where each part of the page stands in it is written in ``docs/assets/space/chapters.js``
(the ledger): per chapter the camera, the headline, and the pieces of the page that stand there.  The pieces themselves
are elements of the page (``data-pc="name"``) and the chapters are its sections, so every name is written in two places
and only a reader would notice when they part:

* a piece the page has and the ledger does not is never given a place: it stays at the middle of the room, on its side,
  inside the plinth.  (A piece that was placed but not hidden looked exactly so on a phone, on this branch.)
* a piece the ledger places and the page does not have: its chapter is laid out around nothing;
* a piece that stands in one chapter and is written inside another section is read in the wrong place by a screen reader
  and by a browser that shows the page without the room;
* a headline told to stand ``above`` a piece, or a camera told to ``fit`` one, that is not placed in that view reads no box
  and falls back to a guess;
* a headline whose words are not in the page's tables stands in the room as its bare key.

The ledger is data, so it is read by running it under node.  Stdlib only.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
HTML = (DOCS / "index.html").read_text(encoding="utf-8")
MARKUP = re.sub(r"<script\b.*?</script>", "", HTML, flags=re.S)
LEDGER = DOCS / "assets" / "space" / "chapters.js"
SPACE = (DOCS / "assets" / "space.js").read_text(encoding="utf-8")
VIEWS = ("wide", "tall")

HARNESS = r"""
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8").replace(/^export /gm, "");
const {CHAPTERS, STAGE} = new Function(code + "\nreturn {CHAPTERS, STAGE};")();
process.stdout.write(JSON.stringify({chapters: CHAPTERS, stage: STAGE}));
"""
_read = {}


def _ledger(case):
    """The chapters as the room reads them.  Without node the ledger is not read, and the test says so."""
    if "got" not in _read:
        node = shutil.which("node")
        if not node:
            sys.stderr.write("\nSKIP test_site_space_ledger: node is not installed — the room's ledger was NOT read; "
                             "this is not coverage.\n")
            case.skipTest("node is not installed; the ledger was not read")
        with tempfile.TemporaryDirectory() as d:
            harness = Path(d) / "harness.js"
            harness.write_text(HARNESS, encoding="utf-8")
            done = subprocess.run([node, str(harness), str(LEDGER)], capture_output=True, text=True, timeout=30, cwd=d)
        case.assertEqual(done.returncode, 0, "chapters.js failed under node:\n" + done.stderr[-800:])
        _read["got"] = json.loads(done.stdout)["chapters"]
    return _read["got"]


def _sections():
    """The page's chapters in order: (id, data-ch, where it starts, where it ends)."""
    out = []
    for m in re.finditer(r'<section class="ch" id="([\w-]+)" data-ch="([\w-]+)"', MARKUP):
        out.append((m.group(1), m.group(2), m.start(), MARKUP.index("</section>", m.start())))
    return out


def _words():
    start = HTML.index("const I18N = ") + len("const I18N = ")
    return json.JSONDecoder().raw_decode(HTML, start)[0]


class LedgerAndPage(unittest.TestCase):
    def test_the_chapters_are_the_pages_sections_in_the_same_order(self):
        ids = [c["id"] for c in _ledger(self)]
        sections = _sections()
        self.assertGreater(len(ids), 5, "the ledger holds no chapters: it is no longer read")
        self.assertEqual([s[0] for s in sections], ids)
        self.assertEqual([s[1] for s in sections], ids, "a section's data-ch is its id")
        dial = re.search(r'<nav class="dial".*?</nav>', MARKUP, re.S)
        self.assertTrue(dial, "the page has its ladder of chapters")
        self.assertEqual(re.findall(r'href="#([\w-]+)"', dial.group(0)), ids, "the ladder has one step for each chapter, in order")

    def test_every_piece_of_the_page_has_one_place_and_every_place_has_its_piece(self):
        placed = [name for c in _ledger(self) for name in c["pieces"]]
        written = re.findall(r'\bdata-pc="([\w-]+)"', MARKUP)
        self.assertGreater(len(written), 10, "no pieces found in the page: the pattern no longer reads the markup")
        self.assertEqual(len(set(placed)), len(placed), "a piece stands in two chapters")
        self.assertEqual(len(set(written)), len(written), "a piece is written twice in the page")
        self.assertEqual(sorted(set(written) - set(placed)), [], "in the page, with no place in the room")
        self.assertEqual(sorted(set(placed) - set(written)), [], "given a place in the room, not in the page")

    def test_a_piece_is_written_inside_the_section_of_the_chapter_it_stands_in(self):
        sections = _sections()
        for chapter in _ledger(self):
            span = next(s for s in sections if s[0] == chapter["id"])
            for name in chapter["pieces"]:
                at = MARKUP.index(f'data-pc="{name}"')
                self.assertTrue(span[2] < at < span[3], f"{name} stands in '{chapter['id']}', and is written outside that section")

    def test_every_piece_says_what_it_does_in_both_views(self):
        for chapter in _ledger(self):
            for name, spec in chapter["pieces"].items():
                for view in VIEWS:
                    self.assertIn(view, spec, f"{chapter['id']}: {name} does not say what it does in a {view} window")
                self.assertTrue(any(spec[view] for view in VIEWS), f"{chapter['id']}: {name} is never shown")

    def test_what_a_headline_or_a_camera_leans_on_is_placed_in_that_view(self):
        for chapter in _ledger(self):
            for view in VIEWS:
                here = {name for name, spec in chapter["pieces"].items() if spec.get(view)}
                where = f"{chapter['id']} ({view})"
                pose, head = chapter["pose"].get(view), chapter["type"].get(view)
                self.assertTrue(pose, f"{where}: no camera")
                self.assertTrue(head, f"{where}: no headline")
                leans = [("the camera fits", pose.get("fit")), ("the headline stands above", head.get("above")),
                         ("the headline takes its side from", head.get("xOf"))]
                leans += [(f"{name} is stacked on", spec[view].get("stack")) for name, spec in chapter["pieces"].items() if spec.get(view)]
                for what, name in leans:
                    if name is not None:
                        self.assertIn(name, here, f"{where}: {what} '{name}', which is not placed there")

    def test_every_headline_has_its_words_in_every_language(self):
        words = _words()
        for chapter in _ledger(self):
            head = chapter["type"]
            self.assertTrue(head["key"] and head["inks"], chapter["id"])
            for key in head["key"]:
                for lang, table in words.items():
                    self.assertTrue(str(table.get(key, "")).strip(), f"{chapter['id']}: {lang} has no words for {key}")

    def test_the_rings_are_asked_only_for_what_they_can_do(self):
        can = set(re.findall(r"mode === '(\w+)'", SPACE))
        self.assertGreater(len(can), 5, "no ring arrangements found: the pattern no longer reads space.js")
        for chapter in _ledger(self):
            self.assertIn(chapter["rings"], can, f"{chapter['id']}: the rings do not know '{chapter['rings']}'")


if __name__ == "__main__":
    unittest.main()
