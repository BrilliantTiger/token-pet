"""TOK-12 — the metrics page and robots.txt say Token Pet.

TOK-59 renamed ``docs/index.html`` and ``docs/privacy.html``.  Two smaller files under
``docs/`` kept the old name: the private metrics page ``docs/a/index.html`` (its title and
heading) and the comment on the first line of ``docs/robots.txt``.

These hold that neither says "Claude Pet" any more and that each names Token Pet where the old
name was.  Stdlib only; reads the files as text.
"""
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
OLD, NEW = "Claude Pet", "Token Pet"


class MetricsAndRobots(unittest.TestCase):
    def test_metrics_page(self):
        text = (DOCS / "a" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn(OLD, text)
        title = re.search(r"<title>(.*?)</title>", text, re.S).group(1)
        self.assertIn(NEW, title)

    def test_robots_comment(self):
        lines = (DOCS / "robots.txt").read_text(encoding="utf-8").splitlines()
        self.assertNotIn(OLD, "\n".join(lines))
        self.assertTrue(lines[0].startswith("# " + NEW), lines[0])


if __name__ == "__main__":
    unittest.main()
