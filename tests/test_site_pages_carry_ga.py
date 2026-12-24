"""TOK-174 — every published page carries the site's Google tag, and the event page counts its downloads.

The privacy page and ``llms.txt`` say Google Analytics runs on every page of the site, so a page
that goes out without the tag — or with one that skips the consent rules — breaks what they say.
What these hold:

* every HTML page under ``docs/`` loads the tag once, with the one measurement ID, sets the
  consent defaults before the tag loads, honours the stored advertising opt-out
  (``claudepet-ads``) and names its own ``content_group`` — except the pages listed in
  ``UNTAGGED``, which must stay without it (the private metrics page says so itself);
* no two pages share a ``content_group``;
* the Christmas event page (``docs/christmas-event/``) sends the steps of its flow under fixed
  event names, each saying which pet and which kind of computer — the pet also under ``pet``,
  the parameter GA already has a custom dimension for — and the private metrics page names them;
* a visit sent by the app's event bubble (TOK-176, ``?from=app``) gets the pet with one button:
  the page takes the pass from the head of the Token Pet response and does not download the file.

Everything is read out of the pages; the measurement ID comes from the home page, not from here.

Stdlib only.
"""
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
# pages that must not carry the tag, and why
UNTAGGED = {"a/index.html": "the private metrics page: it reads GA and is not itself measured"}
EVENT = "christmas-event/index.html"
FLOW = ("event_pet_select", "event_app_download", "event_pet_download", "event_download_error")


def _pages():
    return sorted(p.relative_to(DOCS).as_posix() for p in DOCS.rglob("*.html"))


def _read(rel):
    return (DOCS / rel).read_text(encoding="utf-8")


def _measurement_id():
    m = re.search(r"googletagmanager\.com/gtag/js\?id=(G-[A-Z0-9]+)", _read("index.html"))
    assert m, "the home page has no Google tag"
    return m.group(1)


class EveryPageCarriesTheTag(unittest.TestCase):
    def test_every_published_page_loads_the_tag_with_the_same_consent_rules(self):
        gid = _measurement_id()
        tagged = [p for p in _pages() if p not in UNTAGGED]
        for must in ("index.html", "privacy.html", EVENT):
            self.assertIn(must, tagged)
        loader = '<script async src="https://www.googletagmanager.com/gtag/js?id=%s"></script>' % gid
        for rel in tagged:
            with self.subTest(page=rel):
                html = _read(rel)
                self.assertEqual(html.count(loader), 1)
                self.assertEqual(len(re.findall(r"googletagmanager\.com/gtag/js", html)), 1)
                self.assertEqual(len(re.findall(r"gtag\('config', '%s'" % re.escape(gid), html)), 1)
                # the consent defaults and the stored opt-out are settled before the tag loads
                before = html[:html.index(loader)]
                default = re.search(r"gtag\('consent', 'default', \{(.*?)\}\);", before, re.S)
                self.assertTrue(default)
                for key in ("analytics_storage", "ad_storage", "ad_user_data", "ad_personalization"):
                    self.assertRegex(default.group(1), r"\b%s: 'granted'" % key)
                self.assertIn("localStorage.getItem('claudepet-ads') === 'denied'", before)
                update = re.search(r"gtag\('consent', 'update', \{(.*?)\}\);", before, re.S)
                self.assertTrue(update)
                for key in ("ad_storage", "ad_user_data", "ad_personalization"):
                    self.assertRegex(update.group(1), r"\b%s: 'denied'" % key)
                self.assertNotIn("analytics_storage", update.group(1))

    def test_pages_listed_as_untagged_stay_untagged(self):
        for rel in UNTAGGED:
            with self.subTest(page=rel):
                self.assertTrue((DOCS / rel).is_file(), "listed in UNTAGGED but no longer published")
                self.assertNotIn("googletagmanager.com/gtag", _read(rel))

    def test_no_two_pages_share_a_content_group(self):
        groups = {}
        for rel in _pages():
            if rel in UNTAGGED:
                continue
            m = re.search(r"content_group: '([a-z_-]+)'", _read(rel))
            self.assertTrue(m, rel)
            groups.setdefault(m.group(1), []).append(rel)
        self.assertEqual({g: p for g, p in groups.items() if len(p) > 1}, {})
        self.assertEqual(groups.get("christmas-event"), [EVENT])


class EventPageFlow(unittest.TestCase):
    def _script(self):
        return re.findall(r"<script>(.*?)</script>", _read(EVENT), re.S)[-1]

    def test_the_steps_of_the_flow_are_sent_under_fixed_names(self):
        script = self._script()
        sent = set(re.findall(r"track\((?:isGift\?)?'(\w+)'(?::'(\w+)')?\)", script))
        names = {n for pair in sent for n in pair if n}
        self.assertEqual(names, set(FLOW))
        # one helper sends them all, and each says which pet and which kind of computer.  "pet" is the
        # parameter GA has a custom dimension for (the home page's pet events use it), so the
        # per-pet numbers need no new definition; "pet_id" is what the page first sent.
        calls = re.findall(r"^.*\bgtag\(.*$", script, re.M)
        self.assertEqual(calls, ["  gtag('event',event,{pet_id:selected.id,pet:selected.id,platform:platform.value});"])
        # the private metrics page gives each of them a name a person can read
        labels = _read("a/index.html")
        for name in FLOW:
            with self.subTest(event=name):
                self.assertRegex(labels, r'\b%s: "이벤트 · ' % name)

    def test_the_two_pets_are_the_two_gifts(self):
        page, script = _read(EVENT), self._script()
        self.assertEqual(re.findall(r'<button id="([\w-]+)" class="choice"', page), ["santa-pet-1", "santa-pet-2"])
        self.assertIn("const path=selected.id==='santa-pet-2'?'/gift/2':'/gift';", script)
        self.assertIn("link.download=isGift?selected.id+'.zip':filename;", script)

    def test_a_visit_from_the_app_gets_the_pet_with_one_button(self):
        """TOK-176: the app's bubble opens the page with ?from=app.  Those visitors already have Token Pet, so the
        gift button works without the Token Pet download: the page takes the pass from the head of that download's
        response and drops the body, then asks for the gift with it."""
        script, page = self._script(), _read(EVENT)
        self.assertIn("const fromApp=new URLSearchParams(location.search).get('from')==='app';", script)
        self.assertIn("gift.disabled=app.disabled||!(ticket||fromApp);", script)
        self.assertIn("(isGift&&!ticket&&!fromApp)", script, "without a pass the gift is refused unless the visit is from the app")
        pre = re.search(r"if\(isGift&&!ticket\)\{(.*?)\n    \}\n", script, re.S)
        self.assertIsNotNone(pre, "the step that takes the pass was not found")
        step = pre.group(1)
        self.assertIn("fetch(API+'/app/'+platform.value", step)
        self.assertIn("pre.headers.get('X-Event-Ticket')", step)
        self.assertIn("pre.body.cancel()", step, "the Token Pet file itself must not be downloaded")
        self.assertIn("setTicket(pass)", step)
        self.assertLess(script.index("if(isGift&&!ticket){"), script.index("const path=selected.id==="),
                        "the pass is taken before the gift is asked for")
        # the button names the chosen pet without the step number, and says so again when the choice changes
        self.assertIn("return (fromApp?'':'2. ')+selected.querySelector('.name').textContent+' 받기';", script)
        self.assertEqual(script.count("gift.textContent=giftText();"), 2)
        # in that mode the Token Pet step is out of the way, and someone without Token Pet has a way back
        self.assertIn(".from-app label,.from-app select,.from-app #app{display:none}", page)
        self.assertRegex(page, r'<p class="newcomer" hidden>[^<]*<a href="\./">')
        self.assertLess(page.index('id="status"'), page.index('class="newcomer"'),
                        "what the button did is said right under it; the way back for newcomers comes after")
        # a plain visit is untouched: nothing of the app mode shows unless the mark is in the address
        self.assertIn("if(fromApp){", script)
        self.assertNotIn('class="from-app"', page)


if __name__ == "__main__":
    unittest.main()
