"""TOK-26 — the Windows port's own documents call the app Token Pet.

``windows/README.md`` opened with "# ClaudePet for Windows (개발 중)" and
``windows/requirements.txt`` with "# ClaudePet Windows 판 …".  The app is shown as Token Pet
(TOK-59) and the Windows build has shipped since v1.0, so neither the old name nor "in
development" describes it.  Paths and identifiers that keep the old spelling for installed
copies (``ClaudePet\\ClaudePet.exe``, the ``ClaudePet`` Run value, ``.claudepet-old-*``) are
facts about files and stay as they are in the body.

Stdlib only.
"""
import unittest
from pathlib import Path

WIN = Path(__file__).resolve().parent.parent / "windows"


class WindowsDocs(unittest.TestCase):
    def test_readme_title(self):
        first = (WIN / "README.md").read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first, "# Token Pet for Windows")

    def test_requirements_header(self):
        first = (WIN / "requirements.txt").read_text(encoding="utf-8").splitlines()[0]
        self.assertIn("Token Pet", first)
        self.assertNotIn("ClaudePet", first)


if __name__ == "__main__":
    unittest.main()
