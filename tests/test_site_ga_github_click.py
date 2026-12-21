"""TOK-16 — the site's ``github_click`` event still fires after the repository rename.

``docs/index.html`` sends one GA event per link click by event delegation.  A link counts as a
GitHub click when its URL matches one regular expression.  That expression was written for
``BrilliantTiger/claude-pet`` and ``uygnoey/claude-pet``; TOK-58 then pointed every link at
``BrilliantTiger/token-pet``, so no click matched and the event — a dashboard contract (the
event names are fixed, see the comment above ``const GA``) — stopped being sent.

What these hold:

* every repository link on the page (star button, version chip, release notes, footer source)
  matches the expression;
* the former names still match (a link copied from an old page, or the redirect target, is the
  same repository);
* another repository whose name only starts the same (``token-pet-mobile``) does not match;
* a download link and the sponsor link are not GitHub clicks by this expression's branch
  (they are handled earlier, and the order is checked here too);
* the event name ``github_click`` is unchanged.

The expression is read out of the page, not copied: a test that kept its own copy would agree
with itself whatever the page said.  It is a plain JavaScript regex literal with no flags other
than ``i``, which Python's ``re`` reads the same way.

Stdlib only.
"""
import re
import unittest
from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "docs" / "index.html"


def _html():
    return INDEX.read_text(encoding="utf-8")


def _github_regex():
    html = _html()
    i = html.index('GA.send("github_click"')
    line_start = html.rindex("if (/github", 0, i)
    m = re.match(r"if \(/(.+?)/(i?)\.test\(href\)\)\{", html[line_start:])
    assert m, html[line_start:line_start + 120]
    return re.compile(m.group(1).replace("\\/", "/"), re.I if m.group(2) else 0)


class GithubClick(unittest.TestCase):
    def test_every_repository_link_on_the_page_matches(self):
        rx = _github_regex()
        links = set(re.findall(r'href="(https://github\.com/BrilliantTiger/[^"]+)"', _html()))
        repo_links = [u for u in links if "/releases/latest/download/" not in u]
        self.assertTrue(repo_links)
        for u in repo_links:
            self.assertRegex(u, rx)

    def test_current_and_former_names_match(self):
        rx = _github_regex()
        for u in ("https://github.com/BrilliantTiger/token-pet",
                  "https://github.com/BrilliantTiger/token-pet/releases/latest",
                  "https://github.com/BrilliantTiger/claude-pet",
                  "https://github.com/uygnoey/claude-pet"):
            self.assertRegex(u, rx)

    def test_unrelated_github_links_do_not_match(self):
        rx = _github_regex()
        for u in ("https://github.com/sponsors/uygnoey", "https://github.com/uygnoey",
                  "https://github.com/BrilliantTiger/token-pet-mobile",
                  "https://github.com/BrilliantTiger/token-pet-site-redirect"):
            self.assertNotRegex(u, rx)

    def test_downloads_and_sponsor_are_handled_first(self):
        html = _html()
        self.assertLess(html.index('GA.send("download_click"'), html.index('GA.send("github_click"'))
        self.assertLess(html.index('GA.send("sponsor_click"'), html.index('GA.send("github_click"'))


if __name__ == "__main__":
    unittest.main()
