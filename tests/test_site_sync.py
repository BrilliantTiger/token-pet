"""TOK-133 — the site's version and release notes follow GitHub Releases without a hand in between.

The page used to be edited by hand after a release: the version on the chips, the structured
data, and no release notes at all.  Now ``ci/site_sync.py`` reads the repository's releases and
writes them into ``docs/index.html`` and ``docs/sitemap.xml``, and
``.github/workflows/site-sync.yml`` runs it when a release is published or edited and once a day.

What these hold:

* reading a release body: the notes of version X are the top-level bullets under the line
  ``**vX**`` — not the install steps above it, not nested lines, not the older versions that the
  same body repeats below, nothing after the next heading;
* which releases count: published ones with a ``vX.Y.Z`` tag, ordered by version (9.10 after
  9.9), never a draft, a pre-release or a tag such as ``nightly``;
* release text is written as text: markup in a note comes out escaped, the only tags are
  ``<code>`` and ``<strong>``, and every address is built from the repository and the tag — the
  address the API answered with is not used;
* writing the page: the chips, the two links, the structured data and the list all name the
  newest release, nothing else in the page moves, a second run writes nothing, the date never
  goes back, and a page that lost one of those places is refused, not half-written;
* the command: ``--check`` writes nothing and says 1 when the page is behind; the sitemap's
  home date equals ``dateModified``; a wrong answer from the API leaves the files alone;
* the page's own script — which reads the newest release in the browser until the sync commit
  lands — takes the same notes from the same body as the Python does (run under node);
* the older releases are folded by the page's script and by nothing else: the list in the file is
  whole, the button that unfolds it starts hidden and sits outside the block the sync rewrites,
  and the style sheet and the script agree on how many stay open;
* the workflow runs the site tests on the rewritten page before it pushes, pushes only the two
  files, and takes nothing from the event into a shell line.

Wrong implementations these are written against: taking every bullet in the body (install steps
and older versions with it); sorting tags as text or by date; writing a note into the page
unescaped; trusting ``html_url``; bumping the date on every run so the daily job commits daily;
a regular expression that means one thing in Python and another in JavaScript; a sync commit
that reaches ``main`` with no test in front of it.

Stdlib only; ``node`` for the one test that runs the page's script.  Nothing here calls the
network: the releases are a list written in this file.
"""
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
INDEX = DOCS / "index.html"
WORKFLOW = ROOT / ".github" / "workflows" / "site-sync.yml"
REPO = "https://github.com/BrilliantTiger/token-pet"

_spec = importlib.util.spec_from_file_location("site_sync", ROOT / "ci" / "site_sync.py")
site_sync = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(site_sync)

TICK = chr(96)

# A release body the way release.yml publishes one: the install text, then the changelog from
# the newest version down.  The newest section has what a careless reader would take along.
BODY = "\r\n".join([
    "Token Pet — a desktop pet.",
    "",
    "- an install step that is not a change",
    "",
    "### Changelog",
    "**v9.9.9**",
    "",
    "- First <b>change</b> & more",
    "  - a nested line that is not a note",
    "- Uses " + TICK + "agy --version" + TICK + " and **bold** and [a link](https://example.com/x)",
    "* a star bullet is not one of ours",
    "-no space after the dash",
    "- Third   ",
    "- Fourth",
    "- Fifth",
    "",
    "**v9.9.8**",
    "",
    "- An older note",
    "",
    "## Another heading",
    "- after a heading",
])
NOTES = ["First <b>change</b> & more",
         "Uses " + TICK + "agy --version" + TICK + " and **bold** and [a link](https://example.com/x)",
         "Third", "Fourth", "Fifth"]


def _release(tag, date="2027-01-05T10:00:00Z", body=None, **more):
    out = {"tag_name": tag, "published_at": date, "draft": False, "prerelease": False,
           "html_url": "https://evil.example/" + tag,
           "body": BODY if body is None else body}
    out.update(more)
    return out


RAW = [
    _release("v9.9.8", "2027-01-02T09:00:00Z"),
    _release("v9.10.0", "2027-01-03T09:00:00Z", body="### Changelog\n**v9.10.0**\n\n- Ten comes after nine\n"),
    _release("v9.9.9"),
    _release("v9.9.10-test"),
    _release("nightly"),
    _release('v1.0.0"><script>alert(1)</script>'),
    _release("v9.11.0", draft=True),
    _release("v9.12.0", prerelease=True),
    _release("v9.13.0", date=None),
    "not a release",
]


def _page():
    return INDEX.read_text(encoding="utf-8")


def _block(page):
    m = re.search(r"<!-- releases:start[^\n]*-->\n(.*?)<!-- releases:end -->", page, re.S)
    assert m, "the release list's two comments are in the page"
    return m.group(1)


def _graph(page):
    m = re.search(r'<script type="application/ld\+json" id="structured-data">(.*?)</script>', page, re.S)
    return json.loads(m.group(1))["@graph"]


def _node(page, kind):
    return next(n for n in _graph(page) if n.get("@type") == kind)


class ReadingAReleaseBody(unittest.TestCase):
    def test_only_the_top_level_bullets_of_that_version(self):
        self.assertEqual(site_sync.release_notes(BODY, "v9.9.9"), NOTES)

    def test_an_older_version_in_the_same_body_reads_its_own(self):
        self.assertEqual(site_sync.release_notes(BODY, "v9.9.8"), ["An older note"])

    def test_a_body_without_the_version_line_has_no_notes(self):
        for body in ("", None, "- a bullet with no version above it", "**v9.9.99**\n- another version",
                     "text **v9.9.9** inside a sentence\n- not under a version line"):
            self.assertEqual(site_sync.release_notes(body, "v9.9.9"), [], body)

    def test_inline_marks(self):
        self.assertEqual(site_sync.inline_parts(NOTES[1]),
                         [["text", "Uses "], ["code", "agy --version"], ["text", " and "], ["strong", "bold"],
                          ["text", " and "], ["text", "a link"]])
        self.assertEqual(site_sync.inline_parts("plain"), [["text", "plain"]])
        self.assertEqual(site_sync.inline_parts("a ** b * c " + TICK), [["text", "a ** b * c " + TICK]])

    def test_a_links_text_is_read_for_marks_too(self):
        self.assertEqual(site_sync.inline_parts("see [" + TICK + "agy" + TICK + " and **more**](https://example.com/x) now"),
                         [["text", "see "], ["code", "agy"], ["text", " and "], ["strong", "more"], ["text", " now"]])


class WhichReleasesCount(unittest.TestCase):
    def test_published_version_tags_only_and_by_version_not_by_date(self):
        got = site_sync.published(RAW)
        self.assertEqual([r["tag"] for r in got], ["v9.10.0", "v9.9.9", "v9.9.8"])
        self.assertEqual(got[0], {"tag": "v9.10.0", "date": "2027-01-03", "notes": ["Ten comes after nine"]})

    def test_an_answer_that_is_not_a_list_is_no_releases(self):
        for raw in (None, {}, "x", {"message": "rate limited"}):
            self.assertEqual(site_sync.published(raw), [])


class TheListInThePage(unittest.TestCase):
    def setUp(self):
        self.html = site_sync.render_list(site_sync.published(RAW))

    def test_release_text_is_text(self):
        self.assertIn("<li>First &lt;b&gt;change&lt;/b&gt; &amp; more</li>", self.html)
        self.assertIn("<li>Uses <code>agy --version</code> and <strong>bold</strong> and a link</li>", self.html)
        self.assertNotIn("example.com", self.html)
        self.assertNotIn("evil.example", self.html, "addresses are built here, not taken from the answer")
        self.assertNotIn("<script", self.html)
        tags = set(re.findall(r"</?([a-zA-Z0-9]+)", self.html))
        self.assertEqual(tags, {"ol", "li", "div", "a", "time", "ul", "code", "strong"})

    def test_every_link_is_that_releases_page(self):
        hrefs = re.findall(r'href="([^"]*)"', self.html)
        self.assertTrue(hrefs)
        for href in hrefs:
            self.assertRegex(href, "^" + re.escape(REPO) + r"/releases/tag/v[0-9.]+$")

    def test_long_notes_end_in_a_link_to_the_rest(self):
        first = self.html.split('data-tag="v9.9.9"')[1].split("</ul>")[0]
        self.assertEqual(first.count("<li>"), site_sync.NOTES_MAX)
        self.assertIn(f'<li class="rel-more"><a href="{REPO}/releases/tag/v9.9.9" data-n="1">', first)
        self.assertNotIn("Fifth", first)

    def test_a_release_without_notes_still_links_to_its_page(self):
        html = site_sync.render_list(site_sync.published([_release("v9.9.9", body="no changelog here")]))
        self.assertIn(f'<li class="rel-more"><a href="{REPO}/releases/tag/v9.9.9" data-n="0">', html)

    def test_only_the_newest_few(self):
        many = [_release(f"v8.{i}.0") for i in range(site_sync.LIST_MAX + 5)]
        html = site_sync.render_list(site_sync.published(many))
        self.assertEqual(html.count('<li class="rel"'), site_sync.LIST_MAX)
        self.assertIn(f'data-tag="v8.{site_sync.LIST_MAX + 4}.0"', html)


class WritingThePage(unittest.TestCase):
    def setUp(self):
        self.page = _page()
        self.releases = site_sync.published(RAW)
        self.new = site_sync.apply_page(self.page, self.releases, "2027-01-06")

    def test_every_place_names_the_newest_release(self):
        new, url = self.new, REPO + "/releases/tag/v9.10.0"
        self.assertRegex(new, r'<b[^>]*id="ver"[^>]*>v9\.10\.0</b>')
        self.assertRegex(new, r'<b[^>]*id="ver2"[^>]*>v9\.10\.0</b>')
        shown = re.findall(r'<b[^>]*class="verx"[^>]*>([^<]*)</b>', new)
        self.assertTrue(shown)
        self.assertEqual(set(shown), {"v9.10.0"})
        for link in ("verChip", "relnotes"):
            self.assertRegex(new, rf'<a[^>]*id="{link}"[^>]*href="{re.escape(url)}"')
        app = _node(new, "SoftwareApplication")
        self.assertEqual(app["softwareVersion"], "9.10.0")
        self.assertEqual(app["releaseNotes"], url)
        self.assertEqual(_block(new), site_sync.render_list(self.releases))

    def test_nothing_else_moves(self):
        def rest(page):
            page = re.sub(r"(<!-- releases:start[^\n]*-->\n).*?(<!-- releases:end -->)", r"\1\2", page, flags=re.S)
            page = re.sub(r"v?[0-9]+\.[0-9]+\.[0-9]+", "V", page)
            return re.sub(r'"dateModified": "[0-9-]+"', "D", page)
        self.assertEqual(rest(self.new), rest(self.page))

    def test_the_date_moves_with_a_change_and_never_back(self):
        self.assertEqual(_node(self.new, "WebPage")["dateModified"], "2027-01-06")
        earlier = site_sync.apply_page(self.page, self.releases, "2020-01-01")
        self.assertEqual(_node(earlier, "WebPage")["dateModified"], _node(self.page, "WebPage")["dateModified"])

    def test_a_second_run_writes_nothing(self):
        self.assertEqual(site_sync.apply_page(self.new, self.releases, "2027-02-01"), self.new)

    def test_a_page_that_lost_a_place_is_refused(self):
        for broken in (self.page.replace("<!-- releases:end -->", ""),
                       self.page.replace('id="ver2"', 'id="ver3"'),
                       self.page.replace('"softwareVersion"', '"version"'),
                       self.page.replace('id="relnotes"', "")):
            with self.assertRaises(site_sync.PageError):
                site_sync.apply_page(broken, self.releases, "2027-01-06")
        with self.assertRaises(site_sync.PageError):
            site_sync.apply_page(self.page, [], "2027-01-06")


class TheCommand(unittest.TestCase):
    def run_in(self, tmp, *args):
        return subprocess.run([sys.executable, str(ROOT / "ci" / "site_sync.py"), "--docs", str(tmp / "docs"),
                               "--from", str(tmp / "releases.json"), "--today", "2027-01-06", *args],
                              capture_output=True, text=True, timeout=60)

    def test_check_then_write_then_nothing_left(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "docs").mkdir()
            for name in ("index.html", "sitemap.xml", "CNAME"):
                shutil.copy(DOCS / name, tmp / "docs" / name)
            (tmp / "releases.json").write_text(json.dumps(RAW), encoding="utf-8")
            before = (tmp / "docs" / "index.html").read_bytes()

            check = self.run_in(tmp, "--check")
            self.assertEqual(check.returncode, 1, check.stdout + check.stderr)
            self.assertEqual((tmp / "docs" / "index.html").read_bytes(), before, "--check writes nothing")

            wrote = self.run_in(tmp)
            self.assertEqual(wrote.returncode, 0, wrote.stdout + wrote.stderr)
            self.assertEqual(wrote.stdout.split()[-1], "v9.10.0", "the workflow takes the last word as the tag")
            page = (tmp / "docs" / "index.html").read_text(encoding="utf-8")
            xml = (tmp / "docs" / "sitemap.xml").read_text(encoding="utf-8")
            home = re.search(r"<loc>https://token-pet\.brillianttiger\.io/</loc>\s*<lastmod>([^<]+)</lastmod>", xml)
            self.assertEqual(home.group(1), "2027-01-06")
            self.assertEqual(_node(page, "WebPage")["dateModified"], "2027-01-06")
            self.assertEqual(len(re.findall(r"<lastmod>2027-01-06</lastmod>", xml)), 1, "only the home page's date")

            again = self.run_in(tmp, "--check")
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertEqual(again.stdout.split()[-1], "v9.10.0")

    def test_nothing_is_written_when_the_page_or_the_answer_is_wrong(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "docs").mkdir()
            shutil.copy(DOCS / "sitemap.xml", tmp / "docs" / "sitemap.xml")
            shutil.copy(DOCS / "CNAME", tmp / "docs" / "CNAME")
            broken = _page().replace("<!-- releases:end -->", "")
            (tmp / "docs" / "index.html").write_text(broken, encoding="utf-8")
            (tmp / "releases.json").write_text(json.dumps(RAW), encoding="utf-8")
            self.assertEqual(self.run_in(tmp).returncode, 2)
            self.assertEqual((tmp / "docs" / "index.html").read_text(encoding="utf-8"), broken)

            shutil.copy(INDEX, tmp / "docs" / "index.html")
            for answer, status in (("[]", 2), ('{"message": "rate limited"}', 2), ("not json", 3)):
                (tmp / "releases.json").write_text(answer, encoding="utf-8")
                self.assertEqual(self.run_in(tmp).returncode, status, answer)
                self.assertEqual((tmp / "docs" / "index.html").read_bytes(), INDEX.read_bytes(), answer)


class ThePageAsCommitted(unittest.TestCase):
    """What a crawler, and a visitor whose browser runs no script, are given."""

    def test_the_list_is_there_and_agrees_with_the_version_shown(self):
        page = _page()
        block = _block(page)
        tags = re.findall(r'<li class="rel" data-tag="(v[0-9.]+)">', block)
        self.assertGreaterEqual(len(tags), 3)
        self.assertEqual(tags, sorted(tags, key=site_sync.version_key, reverse=True))
        self.assertEqual("v" + _node(page, "SoftwareApplication")["softwareVersion"], tags[0])
        self.assertRegex(page, rf'<b[^>]*id="ver"[^>]*>{re.escape(tags[0])}</b>')
        url = REPO + "/releases/tag/" + tags[0]
        for link in ("verChip", "relnotes"):
            self.assertRegex(page, rf'<a[^>]*id="{link}"[^>]*href="{re.escape(url)}"')
        self.assertEqual(_node(page, "SoftwareApplication")["releaseNotes"], url)
        self.assertIn('<ol class="rel-list" id="relList">', block)
        self.assertGreaterEqual(block.count("<li>"), len(tags), "each release shows at least one note")

    def test_older_releases_fold_only_when_the_page_script_asks(self):
        """A crawler and a reader whose browser runs no script are given the whole list: the fold is
        a class the page's script puts on the list, and the button that undoes it starts hidden."""
        page = _page()
        block = _block(page)
        self.assertNotIn("relOlder", block)
        self.assertNotRegex(block, r'class="[^"]*\bfold\b')
        button = re.search(r'<button[^>]*id="relOlder"[^>]*>', page)
        self.assertTrue(button, "the button that shows the older releases")
        self.assertRegex(button.group(0), r"\shidden[\s>]")
        self.assertIn('aria-controls="relList"', button.group(0))
        self.assertGreater(button.start(), page.index("<!-- releases:end -->"), "outside what the sync rewrites")
        css = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", page, re.S))
        hiding = [sel.strip() for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
                  if re.search(r"\.rel(?![\w-])", sel) and re.search(r"display\s*:\s*none", body)]
        self.assertTrue(hiding, "the rule that folds the list")
        for sel in hiding:
            self.assertIn(".rel-list.fold", sel, "a release is hidden only under the class the script sets")
        shown = int(re.search(r"\bREL_SHOW = (\d+)\b", page).group(1))
        self.assertGreaterEqual(shown, 1)
        self.assertIn(".rel-list.fold > .rel:nth-child(n+%d){display:none}" % (shown + 1), page)
        self.assertIn(".rel-list.fold > .rel:nth-child(%d){" % shown, page)
        labels = re.findall(r'"rel\.older":\s*"([^"]*)"', page)
        self.assertEqual(len(labels), 4, "one label for each language")
        for label in labels:
            self.assertIn("{n}", label)

    def test_the_list_holds_nothing_but_what_the_script_writes(self):
        block = _block(_page())
        self.assertLessEqual(set(re.findall(r"</?([a-zA-Z0-9]+)", block)), {"ol", "li", "div", "a", "time", "ul", "code", "strong"})
        for href in re.findall(r'href="([^"]*)"', block):
            self.assertRegex(href, "^" + re.escape(REPO) + r"/releases/tag/v[0-9.]+$")


HARNESS = r"""
const fs = require("fs");
const input = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const read = new Function(input.code + "\nreturn {releaseNotes, inlineParts};")();
const out = input.cases.map(c => { const notes = read.releaseNotes(c.body, c.tag); return {notes, parts: notes.map(read.inlineParts)}; });
process.stdout.write(JSON.stringify(out));
"""


class ThePageReadsABodyTheSameWay(unittest.TestCase):
    """Until the sync commit lands, the page's own script reads the newest release's body.  It and
    ci/site_sync.py must take the same lines from the same body."""

    CASES = [
        {"tag": "v9.9.9", "body": BODY},
        {"tag": "v9.9.8", "body": BODY},
        {"tag": "v9.9.9", "body": BODY.replace("\r\n", "\n")},
        {"tag": "v1.0.0", "body": BODY},
        {"tag": "v9.9.9", "body": ""},
        {"tag": "v9.9.9", "body": "  **v9.9.9** \t\n-  two spaces, tabs\tinside and a trailing tab\t\n- x\n\t**v9.9.8**\n- older"},
        {"tag": "v9.9.9", "body": "**v9.9.9**\n- a\u00a0no-break space at the end\u00a0\n- wide\u3000space\u3000\n- line\u2028separator\n#no space is no heading\n- still a note\n###\tTabbed heading\n- gone"},
        {"tag": "v9.9.9", "body": "**v9.9.9**\n- " + TICK + "a" + TICK + TICK + "b" + TICK + " **x****y** [t](u v) [t](u) [](u) **" + TICK + "c" + TICK + "** " + TICK + "**d**" + TICK + "\n- [a]\t(b) [a](b\tc) ]( )( **\n"},
        {"tag": "v9.9.9", "body": "**v9.9.9**\n**v9.9.9-rc1**\n- under another version line"},
        {"tag": "v9.9.9", "body": "**v9.9.9**\n- see [" + TICK + "agy" + TICK + " and **more**](https://example.com/x) now\n- [**all bold**](u) then [plain](u)"},
        {"tag": "v9.9.9", "body": "**v9.9.9**\n- 한글 노트 “따옴표” — 그리고 " + TICK + "코드" + TICK + "\n- 日本語 **太字**\n"},
    ]

    def test_node_and_python_agree(self):
        node = shutil.which("node")
        if not node:
            sys.stderr.write("\nSKIP test_site_sync: node is not installed — the page's release-note reader "
                             "was NOT run; this is not coverage.\n")
            self.skipTest("node is not installed; the page script was not run")
        m = re.search(r"// ── release notes: reading a release body.*?\n(.*?)// ── release notes: end ──", _page(), re.S)
        self.assertTrue(m, "the page's reader sits between its two comments")
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "case.json").write_text(json.dumps({"code": m.group(1), "cases": self.CASES}), encoding="utf-8")
            (tmp / "harness.js").write_text(HARNESS, encoding="utf-8")
            done = subprocess.run([node, str(tmp / "harness.js"), str(tmp / "case.json")], capture_output=True,
                                  text=True, timeout=30, cwd=d)
        self.assertEqual(done.returncode, 0, "the page's reader failed under node:\n" + done.stderr[-800:])
        theirs = json.loads(done.stdout)
        self.assertEqual(len(theirs), len(self.CASES))
        seen = 0
        for case, got in zip(self.CASES, theirs):
            notes = site_sync.release_notes(case["body"], case["tag"])
            self.assertEqual(got["notes"], notes, case)
            self.assertEqual(got["parts"], [site_sync.inline_parts(n) for n in notes], case)
            seen += len(notes)
        self.assertGreaterEqual(seen, 15, "the cases must give both readers something to read")


def _code(text):
    return "\n".join(line for line in text.split("\n") if not line.lstrip().startswith("#"))


def _runs(text):
    """The shell of every multi-line run step, in order."""
    out, lines = [], text.split("\n")
    for i, line in enumerate(lines):
        if line.strip() != "run: |":
            continue
        depth, body = len(line) - len(line.lstrip()), []
        for nxt in lines[i + 1:]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= depth:
                break
            body.append(nxt)
        out.append("\n".join(body))
    return out


class TheWorkflow(unittest.TestCase):
    """The sync commit goes to main without a pull request, and a push made with the workflow's
    own token starts no other workflow.  So this job is that commit's only check.  That push does
    not start a GitHub Pages build either, so the job asks for one and waits until it is live."""

    def setUp(self):
        self.text = _code(WORKFLOW.read_text(encoding="utf-8"))
        self.runs = _runs(self.text)

    def test_when_it_runs(self):
        on = self.text.split("\npermissions:")[0]
        self.assertRegex(on, r'workflow_run:.*\n\s+workflows:\s*\["release"\]')
        self.assertRegex(on, r"release:\s*\n\s+types:\s*\[published, edited, deleted\]")
        self.assertIn("schedule:", on)
        self.assertIn("workflow_dispatch:", on)
        self.assertNotRegex(on, r"(?m)^  (push|pull_request)\b")

    def test_only_this_repositorys_own_finished_release(self):
        cond = re.search(r"if:(.*?)runs-on:", self.text, re.S).group(1)
        self.assertIn("github.repository == 'BrilliantTiger/token-pet'", cond)
        self.assertIn("github.event.workflow_run.conclusion == 'success'", cond)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository", cond)
        self.assertRegex(self.text, r"runs-on:\s*ubuntu-latest")
        self.assertNotIn("self-hosted", self.text)

    def test_the_token_can_write_contents_and_ask_for_a_build_and_nothing_else(self):
        self.assertRegex(self.text, r"(?m)^permissions:\n  contents: read\n")
        job = self.text.split("\njobs:")[1]
        sync, notify = job.split("\n  indexnow:")
        self.assertEqual(re.findall(r"(?m)^      ([a-z-]+): (write|read)$", sync), [("contents", "write"), ("pages", "write")])
        self.assertEqual(re.findall(r"(?m)^      ([a-z-]+): (write|read)$", notify), [("contents", "read")])
        self.assertNotIn("secrets.", self.text)

    def test_the_site_tests_stand_between_the_rewrite_and_the_push(self):
        run = self.runs[0]
        order = [run.index("python3 ci/site_sync.py"), run.index('python3 -m unittest discover -s tests -p "test_site_*.py"'),
                 run.index("git commit"), run.index("git push origin HEAD:main")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("|| true", run)
        self.assertNotIn("set +e", run)
        self.assertNotIn("continue-on-error", self.text)
        self.assertEqual(re.findall(r"git add (.+)", run), ["docs/index.html docs/sitemap.xml"])
        self.assertNotIn("--force", run)

    def test_the_commit_is_followed_to_the_live_site(self):
        """A push made with GITHUB_TOKEN starts no Pages build, so the job asks for one itself and
        fails unless a build that holds main's docs/ is reported as built."""
        self.assertEqual(len(self.runs), 2)
        write, publish = self.runs
        self.assertIn('echo "sha=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"', write)
        self.assertLess(write.index("git push origin HEAD:main"), write.index('>> "$GITHUB_OUTPUT"'))
        order = [publish.index('"${api}/pages/builds/latest"'), publish.index('gh api --method POST "${api}/pages/builds"'),
                 publish.index('if [ "$status" = "errored" ]'), publish.index('"${api}/compare/${want}...${commit}"')]
        self.assertEqual(order, sorted(order))
        self.assertEqual(publish.rstrip().split("\n")[-1].strip(), "exit 1", "running out of time is a failure")
        self.assertNotIn("|| true", publish)
        # the step runs on every run, also when nothing was committed: a build an earlier run missed is asked for again
        step = self.text.split("- name: Ask Pages to build main, and wait until docs/ is live")[1].split("run: |")[0]
        self.assertNotRegex(step, r"(?m)^\s+if:")

    def test_indexnow_is_told_about_a_commit_this_run_pushed(self):
        notify = self.text.split("\n  indexnow:")[1]
        self.assertRegex(notify, r"(?m)^    needs: sync$")
        self.assertRegex(notify, r"(?m)^    if: needs\.sync\.outputs\.sha != ''$")
        self.assertIn("persist-credentials: false", notify)
        self.assertIn("fetch-depth: 2", notify)
        self.assertIn('run: python3 ci/indexnow.py --commit "$BUILD_COMMIT"', notify)

    def test_no_event_text_inside_a_shell_line(self):
        for run in self.runs:
            self.assertNotIn("${{", run)
        for line in re.findall(r"(?m)^\s+run: (?!\|)(.+)$", self.text):
            self.assertNotIn("${{", line)


if __name__ == "__main__":
    unittest.main()
