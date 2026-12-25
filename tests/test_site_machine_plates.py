"""TOK-133 — the machine's plates and the page's words agree.

The home page is one toy machine: twelve cabinets stacked into a tower, one for each chapter, and a base under them.
Every word of the page is an element of the page (``data-at="name"`` inside its chapter's section) that the machine
pins to one of its plates (``docs/assets/tm/parts.js`` builds the plate ``chapter.name``).  So every name is written in
two places, and only a reader would notice when they part:

* words the page has and the machine has no plate for are never shown: the element is hidden, and nothing says so;
* a plate with no words on it is a blank sign, a button that says nothing;
* a chapter of the page that is not a cabinet, or the other way round, moves every chapter after it one cabinet off;
* a cabinet's sign carries its chapter's headline, which is also what a screen reader calls the chapter;
* a chapter's longer text is a card the machine raises when its button is pressed (in a wide window it stands on the
  wall instead): a card with no text in the page rises empty, text with no button can never be read on a phone, and
  where the machine is not drawn nothing may stay folded;
* the base under the tower ends the page: one button on it, and it leads to the downloads;
* the card is cut to the shortest of its lengths that holds what a language has to say, and the longest lies over the
  whole face of the cabinet, the button that raised it included: a card with no way down of its own could not be put
  away, and lengths that do not grow would leave the longer text in small print;
* every chapter stands before a backdrop of its own colour, the base too, and the colour the browser paints around the
  page before the first frame is the first chapter's.

The plates are named as the cabinets are built, so they are read by building the machine under node, where everything
it is handed (three.js, the toy materials, the pet, the browser) is a stand-in.  Stdlib only.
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
MARKUP = re.sub(r"<(script|style)\b.*?</\1>", "", HTML, flags=re.S)
PARTS = DOCS / "assets" / "tm" / "parts.js"
# plates the page writes nothing on: the two buttons under the one plate that carries the page's two download links
UNLABELLED = {"top.b1", "top.b2"}

HARNESS = r"""
const fs = require("fs");
const names = [];
const code = fs.readFileSync(process.argv[2], "utf8")
  .replace(/^import\s*\{([^}]*)\}\s*from\s*["'][^"']+["'];?[ \t]*$/gm, (_, list) => { names.push(...list.split(",").map(s => s.trim()).filter(Boolean)); return ""; })
  .replace(/^export /gm, "");
// The stand-in: it can be read, written, called and built, and the answer is always itself; as a number it is 0 and as a
// list it is empty.  The parts only have to get as far as naming their plates.
const U = new Proxy(function () { "use strict"; }, {
  get: (_, k) => k === "then" ? undefined : k === Symbol.toPrimitive ? () => 0 : k === Symbol.iterator ? function* () {} : U,
  set: () => true, has: () => true, apply: () => U, construct: () => U,
});
for (const name of ["document", "window", "Image", "requestAnimationFrame", "matchMedia"]) globalThis[name] = U;
globalThis.fetch = () => Promise.reject(new Error("nothing is fetched here"));
const given = {pet: "cat", reduced: true, t: key => String(key), el: () => U};
const env = new Proxy(given, {get: (o, k) => k in o ? o[k] : () => {}});
const {buildMachine, IDS, TINT} = new Function(...names, code + "\nreturn {buildMachine, IDS, TINT};")(...names.map(() => U));
buildMachine(U, env)
  .then(M => process.stdout.write(JSON.stringify({ids: IDS, tint: TINT, plates: Object.keys(M.A), cards: Object.keys(M.cards),
    cuts: Object.fromEntries(Object.entries(M.cards).map(([name, card]) => [name, card.lengths]))})))
  .catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""
_read = {}


def _machine(case):
    """The machine as its parts build it: {ids, tint, plates, cards, cuts}.  Without node it is not built, and the test says so."""
    if "got" not in _read:
        node = shutil.which("node")
        if not node:
            sys.stderr.write("\nSKIP test_site_machine_plates: node is not installed — the machine was NOT built; "
                             "this is not coverage.\n")
            case.skipTest("node is not installed; the machine was not built")
        with tempfile.TemporaryDirectory() as d:
            harness = Path(d) / "harness.js"
            harness.write_text(HARNESS, encoding="utf-8")
            done = subprocess.run([node, str(harness), str(PARTS)], capture_output=True, text=True, timeout=30, cwd=d)
        case.assertEqual(done.returncode, 0, "parts.js could not be built under node with stand-ins for what it is handed "
                                             "(a new import or a new use of the browser needs its stand-in in HARNESS):\n"
                                             + done.stderr[-1200:])
        _read["got"] = json.loads(done.stdout)
    return _read["got"]


def _sections():
    """The page's chapters in order, the base last: (id, data-ch, the tag that opens it, what is inside it)."""
    out = []
    for m in re.finditer(r'<(section|footer) class="ch" id="([\w-]+)" data-ch="([\w-]+)"[^>]*>', MARKUP):
        out.append((m.group(2), m.group(3), m.group(0), MARKUP[m.end():MARKUP.index(f"</{m.group(1)}>", m.end())]))
    return out


def _labels():
    """Every element of the page that is pinned to a plate, by the plate's name: chapter.name."""
    return [f"{name}.{at}" for name, _, _, inside in _sections() for at in re.findall(r'\bdata-at="([\w-]+)"', inside)]


def _rules():
    """The page's style rules: (selector, body), comments left out."""
    css = re.sub(r"/\*.*?\*/", "", "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", HTML, re.S)), flags=re.S)
    return [(selector.strip(), body) for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


class MachineAndPage(unittest.TestCase):
    def test_the_cabinets_are_the_pages_chapters_in_the_same_order(self):
        ids = _machine(self)["ids"]
        sections = _sections()
        self.assertGreater(len(ids), 5, "the machine has no cabinets: it is no longer read")
        self.assertEqual([s[0] for s in sections], ids + ["base"], "one section for each cabinet, top to bottom, and the base under them")
        self.assertEqual([s[1] for s in sections], ids + ["base"], "a section's data-ch is its id")
        for name, _, _, inside in sections:
            self.assertNotRegex(inside, r"<(section|footer)\b", f"{name}: a chapter inside a chapter")
        steps = re.search(r'<nav\b[^>]*\bid="steps".*?</nav>', MARKUP, re.S)
        self.assertTrue(steps, "the page has its ladder of chapters")
        self.assertEqual(re.findall(r'href="#([\w-]+)"', steps.group(0)), ids, "the ladder has one step for each chapter, in order")

    def test_every_label_has_its_plate_and_every_plate_its_label(self):
        plates = set(_machine(self)["plates"])
        written = _labels()
        self.assertGreater(len(written), 60, "no labels found in the page: the pattern no longer reads the markup")
        self.assertGreater(len(plates), 60, "the machine was built without its plates: the stand-ins no longer carry it through")
        twice = sorted({name for name in written if written.count(name) > 1})
        self.assertEqual(twice, [], "written twice in one chapter: one plate, two elements")
        lost = sorted(name for name in written if name not in plates and name + "@wide" not in plates)
        self.assertEqual(lost, [], "in the page, with no plate on the machine: never shown")
        blank = sorted(plate for plate in plates if plate.split("@")[0] not in set(written) | UNLABELLED)
        self.assertEqual(blank, [], "a plate of the machine with nothing of the page on it")
        self.assertEqual(sorted(UNLABELLED - plates), [], "listed here as a plate without words, and no longer a plate")

    def test_a_plate_is_told_apart_only_for_a_wide_window(self):
        """main.js looks for name@wide when the window is wide; any other ending is a plate nothing looks for."""
        endings = {plate.split("@", 1)[1] for plate in _machine(self)["plates"] if "@" in plate}
        self.assertEqual(endings, {"wide"})
        self.assertIn("'@wide'", (PARTS.parent / "main.js").read_text(encoding="utf-8"))

    def test_every_chapter_has_one_headline_and_it_is_on_the_sign(self):
        chapters = [s for s in _sections() if s[0] != "base"]
        self.assertEqual(len(re.findall(r"<h1\b", MARKUP)), 1, "the page has one first headline")
        for i, (name, _, tag, inside) in enumerate(chapters):
            signs = [(level, attrs) for level, attrs in re.findall(r"<(h[1-6])\b([^>]*)>", inside) if 'data-at="sign"' in attrs]
            self.assertEqual(len(signs), 1, f"{name}: one headline on the sign")
            level, attrs = signs[0]
            self.assertEqual(level, "h1" if i == 0 else "h2", f"{name}: the first chapter's headline is the page's, the others are chapters of it")
            ident = re.search(r'\bid="([\w-]+)"', attrs)
            self.assertTrue(ident, f"{name}: the headline has no id")
            self.assertIn(f'aria-labelledby="{ident.group(1)}"', tag, f"{name}: the chapter is not called by its headline")

    def test_the_base_ends_the_page_with_a_way_to_the_downloads(self):
        ids = _machine(self)["ids"]
        base = [inside for name, _, _, inside in _sections() if name == "base"]
        self.assertEqual(len(base), 1, "the page has one base")
        gets = re.findall(r'<a\b[^>]*\bdata-at="get"[^>]*>', base[0])
        self.assertEqual(len(gets), 1, "the base has one button of its own")
        target = re.search(r'\bhref="#([\w-]+)"', gets[0])
        self.assertTrue(target, "the base's button leads to a chapter of this page")
        self.assertEqual(target.group(1), "download", "the last button of the page leads to the downloads")
        self.assertIn("download", ids, "the machine has the cabinet the base's button leads to")
        self.assertRegex(base[0], r'<button\b[^>]*\bdata-at="tray"[^>]*\baria-label="[^"]+"', "the capsules can be reached and are named")

    def test_every_chapter_and_the_base_stand_before_a_backdrop(self):
        machine = _machine(self)
        self.assertEqual(sorted(machine["tint"]), sorted(machine["ids"] + ["base"]))
        for name, colour in machine["tint"].items():
            self.assertRegex(colour, r"^#[0-9a-f]{6}$", name)
        theme = re.search(r'<meta name="theme-color" content="([^"]+)">', HTML)
        self.assertTrue(theme, "the page names the colour the browser paints around it")
        self.assertEqual(theme.group(1), machine["tint"][machine["ids"][0]], "the browser's colour is not the first chapter's backdrop")


class SmallerPrint(unittest.TestCase):
    """A chapter's longer text is a card the machine raises when its button is pressed; in a wide window it stands on the wall."""

    def test_every_card_has_its_text_and_a_button_in_its_chapter(self):
        cards = set(_machine(self)["cards"])
        self.assertGreater(len(cards), 5, "the machine raises no cards: it is no longer read")
        for name, _, _, inside in _sections():
            text = re.findall(r'<div class="lb more[^"]*" id="more-([\w-]+)"', inside)
            if name not in cards:
                self.assertEqual(text, [], f"{name}: text for a card the machine does not raise there")
                continue
            self.assertEqual(text, [name], f'{name}: the machine raises a card there, and the page has no text for it (id="more-{name}")')
            buttons = re.findall(r'<button\b[^>]*\baria-controls="more-%s"[^>]*>' % name, inside)
            self.assertTrue(buttons, f"{name}: no button raises the card")
            for button in buttons:
                if 'data-act="more"' in button:
                    self.assertIn('aria-expanded="false"', button, f"{name}: the button does not say that the card is down")

    def test_a_card_can_be_put_away_from_the_card_itself(self):
        cards = set(_machine(self)["cards"])
        seen = 0
        for name, _, _, inside in _sections():
            if name not in cards:
                continue
            seen += 1
            card = inside[inside.index(f'id="more-{name}"'):]
            self.assertEqual(len(re.findall(r'<button class="x"', card)), 1, f"{name}: the card has one way down of its own")
            self.assertRegex(card, r'<button class="x" data-act="more"[^>]*\baria-label="[^"]+"[^>]*></button></div></div>\s*$',
                             f"{name}: the card's way down is the last thing in it, puts the card away and says so")
        self.assertGreater(seen, 5, "no card was looked at")

    def test_a_card_is_cut_longer_for_longer_text(self):
        cuts = _machine(self)["cuts"]
        self.assertGreater(len(cuts), 5, "the machine raises no cards: it is no longer read")
        for name, cut in cuts.items():
            self.assertGreaterEqual(len(cut), 2, f"{name}: the card comes in one length only")
            for shorter, longer in zip(cut, cut[1:]):
                self.assertGreater(longer - shorter, 0.2, f"{name}: a cut of the card is no longer than the one before it: {cut}")

    def test_nothing_stays_folded_where_the_machine_is_not_drawn(self):
        """Without WebGL the page is a plain document (html without the class tm): everything a card holds is read in place."""
        seen = 0
        for selector, body in _rules():
            if not re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", body):
                continue
            for one in selector.split(","):
                if re.search(r"\.more(?![\w-])", one):
                    seen += 1
                    self.assertRegex(one, r"(?<!not\()\.tm\b|\[data-layout=", f"'{one.strip()}' hides part of a card outside the machine")
        self.assertGreater(seen, 1, "nothing hides any part of a card: the pattern no longer reads the page's style")


if __name__ == "__main__":
    unittest.main()
