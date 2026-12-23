"""TOK-133 — the page answers every thing on the desk, and says every line in every language.

Three lists are each written in two places, and only a reader could notice when they parted:

* The 3D world marks the things on the desk that answer a press (``userData.pick = {kind: ...}`` in
  ``docs/assets/world/``) and calls ``on[kind]`` in the page.  When the printer became such a thing
  the page's table had no ``printer``: pressing it printed the slip again and nothing happened in
  the release notes beside it.  No test noticed.
* The page's words are four tables (en, ko, ja, es).  A line added to one and forgotten in another
  shows as its bare key (``say.touch``) in that language only — the ones the team reads least.
* The page tells the world what to do by name (``stage.setAsk(true)``), in places only if the world
  can (``stage.setAsk && ...``, for a world that is not up yet).  A name the world's class no longer
  has is then never called, and nothing says so: the cat just stops turning to the reader.

What these hold:

* every kind of thing the world lets a reader press has an entry in the page's ``on`` table;
* every name the page calls on the world is a method of the world's class;
* the four tables hold the same keys, and a key is a list of lines in all of them or in none
  (``t()`` answers a list with the key itself);
* every key the markup (``data-i18n``, ``data-i18n-attr``) or the script (``t("...")``, ``L("...")``)
  asks for is in the tables; a key the script completes (``"lines." + chapter``) has at least one
  that starts so;
* a caption that can stand short (``data-short``: where a window has no room for all of it, only
  its first words are shown, cut at the `` · `` after them) has that `` · `` in every language.
  Without it the whole sentence stands on one line over the picture.

Stdlib only.
"""
import json
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
HTML = (DOCS / "index.html").read_text(encoding="utf-8")
MODULES = [DOCS / "assets" / "world.js", *sorted((DOCS / "assets" / "world").glob("*.js"))]
LANGS = ("en", "ko", "ja", "es")
PICK = re.compile(r"pick\s*=\s*\{\s*kind:\s*'(\w+)'")
ASKED = re.compile(r'\b(?:t|L)\("([a-z][\w.-]*)"\s*(\+?)')
TOLD = re.compile(r"\bstage\.(\w+)\(")
METHOD = re.compile(r"^  (\w+)\([^)]*\)\s*\{", re.M)   # a method of the world's class: two spaces in, its name, its brace
SCRIPT = re.compile(r"<script\b.*?</script>", re.S)


def _words(html):
    """The page's word tables: the JSON object written after ``const I18N =``."""
    start = html.index("const I18N = ") + len("const I18N = ")
    tables, _ = json.JSONDecoder().raw_decode(html, start)
    return tables


def _handlers(html):
    """The names in the table the page hands the world as ``on: {...}`` (its own entries, not what is inside them)."""
    i = html.index("on: {") + len("on: {")
    depth, names, entry = 1, set(), True
    while depth and i < len(html):
        c = html[i]
        if html.startswith("//", i):                       # a comment runs to the end of its line
            i = html.index("\n", i)
            continue
        if c in "\"'`":                                    # a string: to its closing quote
            i += 1
            while html[i] != c:
                i += 2 if html[i] == "\\" else 1
        elif c in "{([":
            depth += 1
        elif c in "})]":
            depth -= 1
        elif depth == 1 and c == ",":
            entry = True
        elif depth == 1 and entry and (c.isalpha() or c == "_"):
            name = re.match(r"\w+", html[i:]).group(0)
            names.add(name)
            entry = False
            i += len(name) - 1
        i += 1
    return names


def _asked(html):
    """Keys the page asks its tables for: whole ones, and beginnings the script completes."""
    markup = SCRIPT.sub("", html)
    whole = set(re.findall(r'\bdata-i18n="([^"]+)"', markup))
    for pairs in re.findall(r'\bdata-i18n-attr="([^"]+)"', markup):
        whole |= {pair.split(":", 1)[1] for pair in pairs.split(";") if ":" in pair}
    begun = set()
    for key, more in ASKED.findall(html):
        (begun if more else whole).add(key)
    return whole, begun


class DeskAndPage(unittest.TestCase):
    def test_every_thing_that_answers_a_press_has_an_answer_in_the_page(self):
        kinds = {kind for module in MODULES for kind in PICK.findall(module.read_text(encoding="utf-8"))}
        self.assertGreater(len(kinds), 3, "no pressable things found: the pattern no longer reads the world's modules")
        handlers = _handlers(HTML)
        for kind in sorted(kinds):
            self.assertIn(kind, handlers, f"the desk's '{kind}' answers a press, the page's on-table has no '{kind}'")

    def test_everything_the_page_tells_the_world_is_something_the_world_does(self):
        told = set(TOLD.findall(HTML))
        does = set(METHOD.findall(MODULES[0].read_text(encoding="utf-8")))
        self.assertGreater(len(told), 10, "no calls on the world found: the pattern no longer reads the page")
        self.assertGreater(len(does), 20, "no methods found: the pattern no longer reads the world's class")
        self.assertEqual(sorted(told - does), [], "the page calls these on the world, and its class has no such method")


class Words(unittest.TestCase):
    def test_the_four_languages_hold_the_same_keys(self):
        words = _words(HTML)
        self.assertEqual(tuple(words), LANGS)
        base = set(words["en"])
        self.assertGreater(len(base), 100)
        for lang in LANGS[1:]:
            keys = set(words[lang])
            self.assertEqual(sorted(base - keys), [], f"{lang} lacks")
            self.assertEqual(sorted(keys - base), [], f"only {lang} has")

    def test_a_key_is_a_list_of_lines_in_every_language_or_in_none(self):
        words = _words(HTML)
        for key, value in words["en"].items():
            for lang in LANGS[1:]:
                self.assertEqual(isinstance(words[lang].get(key), list), isinstance(value, list), f"{lang}: {key}")

    def test_every_key_the_page_asks_for_is_in_the_tables(self):
        keys = set(_words(HTML)["en"])
        whole, begun = _asked(HTML)
        self.assertGreater(len(whole), 100, "no keys found in the markup: the pattern no longer reads it")
        self.assertTrue(begun, "no completed keys found in the script: the pattern no longer reads it")
        for key in sorted(whole):
            self.assertIn(key, keys)
        for start in sorted(begun):
            self.assertTrue(any(key.startswith(start) for key in keys), f'no key starts with "{start}"')

    def test_a_caption_that_can_stand_short_has_its_first_words_apart_in_every_language(self):
        short = set(re.findall(r'\bdata-i18n="([^"]+)"\s+data-short\b', SCRIPT.sub("", HTML)))
        self.assertTrue(short, "no data-short captions found: the pattern no longer reads the markup")
        words = _words(HTML)
        for key in sorted(short):
            for lang in LANGS:
                self.assertGreater(words[lang][key].find(" · "), 0, f"{lang}: {key} has no ' · ' to be cut at")


if __name__ == "__main__":
    unittest.main()
