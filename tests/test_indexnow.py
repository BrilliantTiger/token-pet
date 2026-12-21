"""TOK-19 — after the site is deployed, the pages that build changed are sent to IndexNow.

IndexNow (Bing, Naver, Yandex, Seznam …) takes a list of changed URLs from a site that proves it
owns the host with a key file.  The key file has been on the site since 2026-11
(``docs/<32 hex>.txt``), but nothing ever sent a notification — the repository had no script.

How it runs: GitHub Pages builds the site from ``main``'s ``docs/`` (a "legacy" build), and
each finished build raises a ``page_build`` event.  ``.github/workflows/indexnow.yml`` runs on
that event only, checks out the commit that was built, and runs ``ci/indexnow.py --commit``.
The script lists the files that commit changed against its first parent, keeps those that are
pages in ``docs/sitemap.xml`` (an asset change counts as a change of the home page), and sends
only those.  A build that changed no page sends nothing — IndexNow asks sites not to resend
unchanged URLs, and most merges do not touch the site.

What these hold, with stand-in answers only (nothing is sent anywhere):

* the URL mapping: ``index.html`` and ``assets/*`` → the home page, a page listed in the
  sitemap → itself, the private metrics page (``docs/a/``, noindex), ``CNAME``, the key file
  and anything outside ``docs/`` → nothing;
* the key: exactly one ``<32 hex>.txt`` under ``docs/`` whose content is its own name, or the
  script refuses;
* the request: one POST to the IndexNow endpoint with host, key, keyLocation on that host and the
  URL list; 200 and 202 succeed, 429 is written down and is not a failure (the server asked us to
  wait — not our fault, and the next build sends again), anything else fails;
* the workflow: ``page_build`` is its only trigger and only a build with status ``built`` runs;
  a read-only token not left in the checkout; actions pinned to a commit; GitHub-hosted runner;
  the commit reaches the shell through ``env``, never as ``${{ }}`` inside ``run:``.

Stdlib only.
"""
import importlib.util
import io
import json
import re
import tempfile
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "indexnow.yml"
SITE = "https://token-pet.brillianttiger.io/"
SITEMAP_URLS = {SITE, SITE + "privacy.html", SITE + "llms.txt", SITE + "llms-full.txt"}


def _load():
    spec = importlib.util.spec_from_file_location("indexnow", ROOT / "ci" / "indexnow.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeResponse:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b""


class FakeOpener:
    def __init__(self, status):
        self.status, self.requests = status, []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        if self.status in (200, 202):
            return FakeResponse(self.status)
        raise urllib.error.HTTPError(req.full_url, self.status, "x", {}, io.BytesIO(b""))


class Mapping(unittest.TestCase):
    def setUp(self):
        self.m = _load()

    def urls(self, paths):
        return self.m.urls_for_changes(paths, SITE, SITEMAP_URLS)

    def test_pages_and_assets(self):
        self.assertEqual(self.urls(["docs/index.html"]), [SITE])
        self.assertEqual(self.urls(["docs/assets/preview.png"]), [SITE])
        self.assertEqual(self.urls(["docs/privacy.html", "docs/llms.txt"]), [SITE + "llms.txt", SITE + "privacy.html"])

    def test_nothing_for_non_pages(self):
        for p in ("docs/a/index.html", "docs/CNAME", "docs/13c6d3319cba9499277f6e19bc72ee5b.txt",
                  "claude_pet.py", "README.md", ".github/workflows/indexnow.yml", "docs/sitemap.xml", "docs/robots.txt"):
            self.assertEqual(self.urls([p]), [], p)

    def test_no_duplicates(self):
        self.assertEqual(self.urls(["docs/index.html", "docs/assets/x.png", "docs/assets/y.png"]), [SITE])


class Key(unittest.TestCase):
    def setUp(self):
        self.m = _load()

    def test_the_repositorys_key_file(self):
        key = self.m.find_key(ROOT / "docs")
        self.assertRegex(key, r"^[0-9a-f]{32}$")

    def test_refuses_none_two_or_a_mismatched_file(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            with self.assertRaises(SystemExit):
                self.m.find_key(d)
            (d / ("a" * 32 + ".txt")).write_text("b" * 32)
            with self.assertRaises(SystemExit):
                self.m.find_key(d)
            (d / ("a" * 32 + ".txt")).write_text("a" * 32 + "\n")
            self.assertEqual(self.m.find_key(d), "a" * 32)
            (d / ("c" * 32 + ".txt")).write_text("c" * 32)
            with self.assertRaises(SystemExit):
                self.m.find_key(d)


class Request(unittest.TestCase):
    def setUp(self):
        self.m = _load()

    def test_one_post_with_host_key_and_urls(self):
        op = FakeOpener(200)
        self.assertEqual(self.m.notify("token-pet.brillianttiger.io", "a" * 32, [SITE], opener=op), 0)
        self.assertEqual(len(op.requests), 1)
        req = op.requests[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.full_url, "https://api.indexnow.org/indexnow")
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body, {"host": "token-pet.brillianttiger.io", "key": "a" * 32,
                                "keyLocation": "https://token-pet.brillianttiger.io/" + "a" * 32 + ".txt",
                                "urlList": [SITE]})

    def test_answers(self):
        for status, code in ((200, 0), (202, 0), (429, 0), (400, 1), (403, 1), (422, 1), (500, 1)):
            self.assertEqual(self.m.notify("h.example", "a" * 32, ["https://h.example/"], opener=FakeOpener(status)), code, status)

    def test_nothing_to_send_sends_nothing(self):
        op = FakeOpener(200)
        self.assertEqual(self.m.notify("h.example", "a" * 32, [], opener=op), 0)
        self.assertEqual(op.requests, [])

    def test_a_url_on_another_host_is_refused(self):
        with self.assertRaises(SystemExit):
            self.m.notify("h.example", "a" * 32, ["https://other.example/"], opener=FakeOpener(200))


class Workflow(unittest.TestCase):
    def text(self):
        return WORKFLOW.read_text(encoding="utf-8")

    def code(self):
        return "\n".join(l for l in self.text().splitlines() if not l.lstrip().startswith("#"))

    def test_only_trigger_is_a_page_build(self):
        on = re.search(r"(?ms)^on:\n(.*?)^\S", self.code()).group(1)
        self.assertEqual(re.findall(r"(?m)^  ([a-z_]+):", on), ["page_build"])
        self.assertIn("if: github.event.build.status == 'built'", self.code())

    def test_token_runner_and_pins(self):
        code = self.code()
        self.assertRegex(code, r"(?m)^permissions:\n  contents: read\n")
        self.assertNotRegex(code, r":\s*write\b")
        self.assertEqual(re.findall(r"(?m)^    runs-on: (.+)$", code), ["ubuntu-latest"])
        uses = re.findall(r"(?m)^\s+(?:- )?uses: (\S+)", code)
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
        self.assertRegex(code, r"persist-credentials:\s*false\b")
        self.assertNotIn("secrets.", code)

    def test_no_event_text_inside_run(self):
        lines = self.code().splitlines()
        for i, line in enumerate(lines):
            if re.match(r"^\s*run:", line):
                self.assertNotIn("${{", line)
        self.assertIn('python3 ci/indexnow.py --commit "$BUILD_COMMIT"', self.code())
        self.assertIn("BUILD_COMMIT: ${{ github.event.build.commit }}", self.code())


if __name__ == "__main__":
    unittest.main()
