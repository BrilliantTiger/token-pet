"""TOK-13 / TOK-14 — the two plain-text references for language models say Token Pet.

``docs/llms.txt`` and ``docs/llms-full.txt`` are what answer engines read about the app.  The
site (TOK-59) already calls it Token Pet; these two still said Claude Pet throughout.

What these hold, per file:

* the title line names Token Pet;
* "Claude Pet" appears on **exactly one** line, and that line also names Token Pet — the one
  "formerly Claude Pet" sentence decided for TOK-14 (decision 7, 2026-11-12: keep the old name in
  one line so answer engines can join the two names; review removal in 2027-05);
* the release files keep the names installed copies download (``ClaudePet.dmg``,
  ``ClaudePet.app``, ``claude-pet-win-setup.exe`` …) — a search-and-replace that renamed them
  too would send readers to files that do not exist.

Wrong implementations these are written against: the old name left in the body; the old name
removed entirely (no bridge line); the bridge line written twice or in a second file section;
asset file names renamed along with the product name.

Follow-up (2026-12-21, after v1.3.0): the two files described v1.1.0 — Claude Code and Codex
only, "other AI services are not supported" — while the app has read Gemini since v1.2.0 and
gained AI connections (v1.2.0) and the Alerts tab (v1.3.0).  So, per file, also:

* the reference release named near the top is at least 1.3.0, not above this tree's
  ``APP_VERSION``, and has its section in ``RELEASE_NOTES.md``;
* Gemini, the Antigravity CLI (``agy``), "AI connections" and the Alerts tab are described;
* the sentence that only Claude Code and Codex are supported is gone ("It monitors Claude Code and
  Codex; other AI services are not supported").

Stdlib only; reads the files as text.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
FILES = ("llms.txt", "llms-full.txt")
OLD, NEW = "Claude Pet", "Token Pet"
KEPT_ASSETS = ("ClaudePet.dmg", "ClaudePet-universal.dmg", "ClaudePet.app",
               "claude-pet-win-setup.exe", "claude-pet-win.zip")


def _lines(name):
    return (DOCS / name).read_text(encoding="utf-8").splitlines()


class LlmsName(unittest.TestCase):
    def test_title_names_token_pet(self):
        for name in FILES:
            first = _lines(name)[0]
            self.assertTrue(first.startswith("# "), name)
            self.assertIn(NEW, first, name)
            self.assertNotIn(OLD, first, name)

    def test_old_name_only_on_one_bridge_line(self):
        for name in FILES:
            hits = [l for l in _lines(name) if OLD in l]
            self.assertEqual(len(hits), 1, f"{name}: lines with {OLD!r}: {hits}")
            self.assertIn(NEW, hits[0], f"{name}: the bridge line names both")

    def test_release_file_names_are_unchanged(self):
        for name in FILES:
            text = "\n".join(_lines(name))
            for asset in KEPT_ASSETS:
                self.assertIn(asset, text, f"{name}: {asset}")
            for wrong in ("TokenPet.dmg", "TokenPet.app", "token-pet-win"):
                self.assertNotIn(wrong, text, f"{name}: {wrong}")


def _vt(v):
    return tuple(int(x) for x in v.split("."))


class LlmsDescribeTheCurrentRelease(unittest.TestCase):
    def test_reference_release(self):
        app = re.search(r'^APP_VERSION = "([0-9.]+)"', (ROOT / "claude_pet.py").read_text(encoding="utf-8"), re.M).group(1)
        notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
        for name in FILES:
            head = "\n".join(_lines(name)[:8])
            m = re.search(r"Reference(?: release)?: v(\d+\.\d+\.\d+)", head)
            self.assertIsNotNone(m, name)
            v = m.group(1)
            self.assertGreaterEqual(_vt(v), (1, 3, 0), name)
            self.assertLessEqual(_vt(v), _vt(app), name)
            self.assertIn(f"**v{v}**", notes, name)

    def test_current_features_are_described(self):
        for name in FILES:
            text = "\n".join(_lines(name))
            for word in ("Gemini", "Antigravity", "agy", "AI connections", "Alerts"):
                self.assertIn(word, text, f"{name}: {word}")
            self.assertNotIn("Claude Code and Codex; other AI services are not supported", text, name)
            self.assertNotIn("Claude Code and Codex usage in one compact pill", text, name)


if __name__ == "__main__":
    unittest.main()
