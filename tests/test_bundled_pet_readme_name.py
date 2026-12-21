"""TOK-23 — the pet guides shipped inside the app call it Token Pet.

The app seeds four guides, ``.claude_pet/README*.md``, into a new user's ``~/.claude_pet/``
(missing-only: an existing copy is never rewritten, so only new installs see this change).  They
still introduced the pets as being "for **claude-pet**" and said "claude-pet loads custom pets"
in all four languages.

What these hold, per guide: the old product name ``claude-pet`` is gone, Token Pet is named,
and the paths a reader copies — ``~/.claude_pet/pets/`` and the app's own
``/Applications/ClaudePet.app/…`` — are unchanged, because those folders did not move
(decision 5, 2026-11-12: user data paths stay; the app folder keeps its name for the updater).

Stdlib only.
"""
import unittest
from pathlib import Path

PETS = Path(__file__).resolve().parent.parent / ".claude_pet"
GUIDES = ("README.md", "README.ko.md", "README.ja.md", "README.es.md")


class BundledGuides(unittest.TestCase):
    def test_name(self):
        for name in GUIDES:
            text = (PETS / name).read_text(encoding="utf-8")
            self.assertNotIn("claude-pet", text, name)
            self.assertIn("Token Pet", text, name)

    def test_paths_are_unchanged(self):
        for name in GUIDES:
            text = (PETS / name).read_text(encoding="utf-8")
            self.assertIn("~/.claude_pet/pets/", text, name)
            self.assertIn("/Applications/ClaudePet.app/Contents/Resources/.claude_pet/pets/", text, name)


if __name__ == "__main__":
    unittest.main()
