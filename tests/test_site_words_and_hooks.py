"""TOK-133 — the page says every line in every language, and its scripts call one another by names that exist.

Lists that are each written in two places, where only a reader could notice when they parted:

* The page's words are four tables (en, ko, ja, es).  A line added to one and forgotten in another shows as its bare key
  (``prov.last``) in that language only — the ones the team reads least.
* The page starts the machine (``docs/assets/tm/main.js``) and then tells it what to do by name (``stage.go("download")``).
  The machine in turn asks the page (``host.t``, ``host.onChapter(...)``).  It is built by ``docs/assets/tm/parts.js``, which
  it then reaches into (``M.layout(...)``, ``M.cards``) and which asks it for what it was handed (``env.t(...)``,
  ``env.el(...)``).  A name that is no longer there throws on the first frame it is used: the machine stops, or the page
  falls back to its plain form, and nothing says why.

What these hold:

* the four tables hold the same keys, and a key is a list of lines in all of them or in none (``t()`` answers a list with
  the key itself);
* every key the markup (``data-i18n``, ``data-i18n-attr``), the page's script or the machine's modules (``t("...")``)
  ask for is in the tables; a key a script completes (``"faq.q" + i``) has at least one that starts so;
* every name the page calls on the machine is in what the machine hands back; every name the modules ask the page for is
  in what the page hands over; every name the machine reaches for in its parts is one the parts give it; every name the
  parts ask of the machine is one it hands them.

Stdlib only.
"""
import json
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
HTML = (DOCS / "index.html").read_text(encoding="utf-8")
MAIN = (DOCS / "assets" / "tm" / "main.js").read_text(encoding="utf-8")
PARTS = (DOCS / "assets" / "tm" / "parts.js").read_text(encoding="utf-8")
MODULES = sorted((DOCS / "assets" / "tm").glob("*.js"))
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
    """Keys the page and the machine's modules ask the tables for: whole ones, and beginnings a script completes."""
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

    def test_everything_the_page_tells_the_machine_is_something_the_machine_does(self):
        told = set(re.findall(r"\bstage\.(\w+)\(", HTML))
        self._held(told, _entries(MAIN, "return {go,"), 4, "the page calls these on the machine, which hands back no such thing")

    def test_everything_the_modules_ask_the_page_for_is_handed_over(self):
        asked = set()
        for module in MODULES:
            text = module.read_text(encoding="utf-8")
            asked |= set(re.findall(r"\bhost\.(\w+)", text))
            for names in re.findall(r"const \{([^}]*)\} = host\b", text):
                asked |= {name.strip() for name in names.split(",") if name.strip()}
        self._held(asked, _entries(HTML, "const host = {"), 10, "the machine asks the page for these, and the page hands over no such thing")

    def test_everything_the_machine_reaches_for_in_its_parts_is_given(self):
        asked = set(re.findall(r"\bM\.(\w+)", MAIN))
        given = _entries(PARTS, "const M = {") | set(re.findall(r"\bM\.(\w+) = ", PARTS))
        self._held(asked, given, 8, "the machine reaches for these in what its parts build, and the parts give no such thing")

    def test_everything_the_parts_ask_of_the_machine_is_handed_to_them(self):
        asked = set(re.findall(r"\benv\.(\w+)", PARTS))
        self._held(asked, _entries(MAIN, "buildMachine(stage, {"), 6, "the parts ask the machine for these, and it hands them no such thing")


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
        """The tables themselves are left out of the search: a key is not asked for by being written down."""
        tables_from = HTML.index("const I18N = ")
        _, tables_to = json.JSONDecoder().raw_decode(HTML, tables_from + len("const I18N = "))
        page = HTML[:tables_from] + HTML[tables_to:]
        keys = set(_words(HTML)["en"])
        whole, begun = _asked(HTML)
        named = set()                                       # a key a script holds in a list or a table and asks for later
        for text in [page, *(m.read_text(encoding="utf-8") for m in MODULES)]:
            named |= set(re.findall(r"""["']([a-z][\w-]*\.[\w.-]+)["']""", text))
        idle = sorted(key for key in keys - whole - named if not any(key.startswith(start) for start in begun))
        self.assertEqual(idle, [], "in the tables, and neither the markup nor a script names them")


if __name__ == "__main__":
    unittest.main()
