"""TOK-7 — the site's structured data names the current release and the renamed repository.

``docs/index.html`` carries a schema.org graph that search engines and answer engines read
without running the page's JavaScript.  After the rename (TOK-59) it still said
``softwareVersion: 1.1.0`` with v1.1.0's release notes, and the source-code entry was still
named ``claude-pet``.  The two "Latest" chips are filled in by JavaScript from the GitHub API,
but their static text — what a crawler and a visitor without JavaScript see — said v1.1.0 too.

What these hold:

* ``softwareVersion`` is a released Token Pet version: at least 1.2.1 (the first release under
  the new name), not above this tree's ``APP_VERSION``, and one that has its section in
  ``RELEASE_NOTES.md``;
* ``releaseNotes`` is that version's release page, and both static chips show the same version;
* the SoftwareSourceCode entry is named after the repository, ``token-pet``.

The version is not tied to ``APP_VERSION`` exactly: a release commit raises ``APP_VERSION``
before the release exists, and the site must not point at a release page that is not there yet.

Wrong implementations these are written against: a version bumped in one place and not the
others; release notes left on an older tag; a version that was never released; the repository
name left as claude-pet.

Stdlib only; reads the files as text.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "docs" / "index.html"
REPO = "https://github.com/BrilliantTiger/token-pet"


def _vt(v):
    return tuple(int(x) for x in v.split("."))


def _html():
    return INDEX.read_text(encoding="utf-8")


def _graph():
    m = re.search(r'<script type="application/ld\+json" id="structured-data">(.*?)</script>', _html(), re.S)
    return json.loads(m.group(1))["@graph"]


def _node(kind):
    nodes = [n for n in _graph() if n.get("@type") == kind]
    assert len(nodes) == 1, kind
    return nodes[0]


def _app_version():
    m = re.search(r'^APP_VERSION = "([0-9.]+)"', (ROOT / "claude_pet.py").read_text(encoding="utf-8"), re.M)
    return m.group(1)


class SiteVersion(unittest.TestCase):
    def test_software_version_is_a_released_token_pet_version(self):
        v = _node("SoftwareApplication")["softwareVersion"]
        self.assertRegex(v, r"^\d+\.\d+\.\d+$")
        self.assertGreaterEqual(_vt(v), (1, 2, 1), "first release shown as Token Pet")
        self.assertLessEqual(_vt(v), _vt(_app_version()))
        notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
        self.assertIn(f"**v{v}**", notes)

    def test_release_notes_link_matches(self):
        app = _node("SoftwareApplication")
        self.assertEqual(app["releaseNotes"], f"{REPO}/releases/tag/v{app['softwareVersion']}")

    def test_static_chips_show_the_same_version(self):
        v = _node("SoftwareApplication")["softwareVersion"]
        html = _html()
        for el in ("ver", "ver2"):
            m = re.search(r'<b[^>]*id="%s"[^>]*>([^<]*)</b>' % el, html)
            self.assertIsNotNone(m, el)
            self.assertEqual(m.group(1), f"v{v}", el)

    def test_source_code_entry_is_token_pet(self):
        src = _node("SoftwareSourceCode")
        self.assertEqual(src["name"], "token-pet")
        self.assertEqual(src["codeRepository"], REPO)


if __name__ == "__main__":
    unittest.main()
