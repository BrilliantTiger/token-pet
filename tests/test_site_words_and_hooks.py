"""TOK-133 — the page says every line in every language, and its scripts call one another by names that exist.

Lists that are each written in two places, where only a reader could notice when they parted:

* The page's words are four tables (en, ko, ja, es).  A line added to one and forgotten in another shows as its bare key
  (``say.touch``) in that language only — the ones the team reads least.
* The page starts the room (``docs/assets/space.js``) and then tells it what to do by name (``stage.go("download")``).
  The room in turn asks the page (``host.lang()``, ``host.onChapter(...)``) and hands each chapter's doings to
  ``docs/assets/space/acts.js`` (``acts.enter(i)``), which reaches back into the room (``X.pin(...)``).  A name that is
  no longer there throws on the first frame it is used: the room stops, or the page falls back to its flat form, and
  nothing says why.

What these hold:

* the four tables hold the same keys, and a key is a list of lines in all of them or in none (``t()`` answers a list with
  the key itself);
* every key the markup (``data-i18n``, ``data-i18n-attr``), the page's script or the room's modules (``t("...")``,
  ``L("...")``) ask for is in the tables; a key a script completes (``"lines." + chapter``) has at least one that starts so;
* every name the page calls on the room is in what the room hands back; every name the room calls on the chapters'
  doings is one of them; every name the modules ask the page for is in what the page hands over; every name the
  chapters' doings reach for in the room is offered to them.

Stdlib only.
"""
import json
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
HTML = (DOCS / "index.html").read_text(encoding="utf-8")
SPACE = (DOCS / "assets" / "space.js").read_text(encoding="utf-8")
ACTS = (DOCS / "assets" / "space" / "acts.js").read_text(encoding="utf-8")
MODULES = [DOCS / "assets" / "space.js", *sorted((DOCS / "assets" / "space").glob("*.js"))]
LANGS = ("en", "ko", "ja", "es")
ASKED = re.compile(r"""\b(?:t|L)\((["'])([a-z][\w.-]*)\1\s*(\+?)""")
SCRIPT = re.compile(r"<script\b.*?</script>", re.S)


def _words(html):
    """The page's word tables: the JSON object written after ``const I18N =``."""
    start = html.index("const I18N = ") + len("const I18N = ")
    tables, _ = json.JSONDecoder().raw_decode(html, start)
    return tables


def _entries(text, opener):
    """The names an object written as ``opener ... }`` holds (its own entries, not what is inside them)."""
    i = text.index(opener) + opener.index("{") + 1          # the object begins at the opener's brace
    depth, names, entry = 1, set(), True
    while depth and i < len(text):
        c = text[i]
        if text.startswith("//", i):                       # a comment runs to the end of its line
            i = text.index("\n", i)
            continue
        if c in "\"'`":                                    # a string: to its closing quote
            i += 1
            while text[i] != c:
                i += 2 if text[i] == "\\" else 1
        elif c in "{([":
            depth += 1
        elif c in "})]":
            depth -= 1
        elif depth == 1 and c == ",":
            entry = True
        elif depth == 1 and entry and (c.isalpha() or c == "_"):
            name = re.match(r"\w+", text[i:]).group(0)
            names.add(name)
            entry = False
            i += len(name) - 1
        i += 1
    return names


def _asked(html):
    """Keys the page and the room's modules ask the tables for: whole ones, and beginnings a script completes."""
    markup = SCRIPT.sub("", html)
    whole = set(re.findall(r'\bdata-i18n="([^"]+)"', markup))
    for pairs in re.findall(r'\bdata-i18n-attr="([^"]+)"', markup):
        whole |= {pair.split(":", 1)[1] for pair in pairs.split(";") if ":" in pair}
    begun = set()
    for text in [html, *(m.read_text(encoding="utf-8") for m in MODULES)]:
        for _, key, more in ASKED.findall(text):
            (begun if more else whole).add(key)
    return whole, begun


class Hooks(unittest.TestCase):
    def _held(self, asked, offered, least, what):
        self.assertGreaterEqual(len(asked), least, f"{what}: no calls found, the pattern no longer reads the script")
        self.assertGreaterEqual(len(offered), least, f"{what}: nothing offered found, the pattern no longer reads the script")
        self.assertEqual(sorted(asked - offered), [], what)

    def test_everything_the_page_tells_the_room_is_something_the_room_does(self):
        told = set(re.findall(r"\bstage\.(\w+)\(", HTML))
        self._held(told, _entries(SPACE, "return {go,"), 4, "the page calls these on the room, which hands back no such thing")

    def test_everything_the_room_hands_to_a_chapter_is_something_the_chapters_do(self):
        told = set(re.findall(r"\bacts\.(\w+)\(", SPACE))
        self._held(told, _entries(ACTS, "const api = {"), 8, "the room calls these on the chapters' doings, which have no such thing")

    def test_everything_the_modules_ask_the_page_for_is_handed_over(self):
        asked = set()
        for module in MODULES:
            text = module.read_text(encoding="utf-8")
            asked |= set(re.findall(r"\bhost\.(\w+)", text))
            for names in re.findall(r"const \{([^}]*)\} = host\b", text):
                asked |= {name.strip() for name in names.split(",") if name.strip()}
        self._held(asked, _entries(HTML, "const host = {"), 12, "the room asks the page for these, and the page hands over no such thing")

    def test_everything_a_chapter_reaches_for_in_the_room_is_offered(self):
        asked = set(re.findall(r"\bX\.(\w+)", ACTS))
        self._held(asked, _entries(SPACE, "const X = {"), 6, "the chapters' doings reach for these in the room, which offers no such thing")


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

    def test_no_words_are_carried_that_nothing_asks_for(self):
        keys = set(_words(HTML)["en"])
        whole, begun = _asked(HTML)
        named = set()                                       # a key a script holds in a list or a table and asks for later
        for text in [HTML, *(m.read_text(encoding="utf-8") for m in MODULES)]:
            named |= set(re.findall(r"""["']([a-z][\w-]*\.[\w.-]+)["']""", text))
        idle = sorted(key for key in keys - whole - named if not any(key.startswith(start) for start in begun))
        self.assertEqual(idle, [], "in the tables, and neither the markup nor a script names them")


if __name__ == "__main__":
    unittest.main()
