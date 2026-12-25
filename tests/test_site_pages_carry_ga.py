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
* a visit sent by the app's event bubble (TOK-176, ``?from=app``) has its address cleaned before
  analytics loads, and nothing else changes for it (TOK-184): the mark stays on the history entry,
  the Token Pet step is out of the way and one button gets the pet — the page takes the pass from
  the head of the Token Pet response and does not download the file.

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

    def test_app_attribution_survives_cleaning_the_address_before_analytics(self):
        page = _read(EVENT)
        before, loader, after = page.partition('<script async src="https://www.googletagmanager.com')
        self.assertTrue(loader)
        self.assertIn("new URLSearchParams(location.search)", before)
        self.assertIn("get('from')==='app'", before)
        self.assertIn("from_app:fromApp", before)
        for key, field in (("source", "source"), ("medium", "medium"), ("campaign", "name"),
                           ("content", "content"), ("term", "term")):
            self.assertIn(f"utm_{key}:'campaign_{field}'", before)
        self.assertIn("entry.get(key)", before)
        self.assertIn("campaign[field]=value", before)
        self.assertIn("entry.get('ga_debug')==='1'", before)
        self.assertIn("campaign.debug_mode=true", before)
        cleanup = ("if(location.search)history.replaceState(fromApp?{...history.state,fromApp:true}:history.state,"
                   "'',location.pathname+location.hash);")
        self.assertIn(cleanup, before)
        self.assertLess(before.index("campaign[field]"), before.index(cleanup))
        self.assertLess(before.index("campaign.debug_mode"), before.index(cleanup))
        config = after.split("gtag('config',", 1)[1].split("</script>", 1)[0]
        self.assertIn("Object.assign(", config)
        self.assertRegex(config, r",\s*campaign\s*\)")

    def test_cleaning_the_address_does_not_send_an_app_visit_back_to_the_first_step(self):
        """TOK-184.  What was decided (2026-12-25): from the app, only the parameter is hidden.  The page of
        00:06 that day also made the app visit wait for a download ticket, so everyone the bubble sent saw
        "Token Pet을 먼저 받아 주세요" with the gift locked.  The mark is kept where the address does not show
        it — on the history entry — and read back, so the page is the same on arrival, after a reload and
        on coming back.  Nothing of the app mode may hang on the pass."""
        page, script = _read(EVENT), self._script()
        head = page.partition('<script async src="https://www.googletagmanager.com')[0]
        self.assertIn("const fromApp=entry.get('from')==='app'||history.state?.fromApp===true;", head)
        self.assertIn("history.replaceState(fromApp?{...history.state,fromApp:true}:history.state,", head)
        # the app mode is settled once, from that mark alone
        block = re.search(r"\nif\(fromApp\)\{\n(.*?)\n\}\n", script, re.S)
        self.assertIsNotNone(block, "the app mode is no longer set from the mark alone")
        mode = block.group(1)
        self.assertIn("document.documentElement.classList.add('from-app');", mode)
        self.assertIn("newcomer.hidden=false;", mode)
        self.assertIn("gift.textContent=giftText();", mode)
        self.assertNotIn("ticket", mode)
        self.assertNotRegex(script, r"fromApp&&!*ticket", "the app mode must not wait for a pass again")
        self.assertNotIn("classList.toggle('from-app'", script)
        self.assertIn("gift.disabled=app.disabled||!(ticket||fromApp);", script)
        self.assertIn("open:ticket||fromApp?readyText():'Token Pet을 먼저 받아 주세요.',", script)
        self.assertIn("if((ticket||fromApp)&&phase==='open')message.textContent=readyText();", script)
        # the button names the chosen pet without the step number, and says so again when the choice changes
        self.assertIn("return (fromApp?'':'2. ')+selected.querySelector('.name').textContent+' 받기';", script)
        self.assertEqual(script.count("gift.textContent=giftText();"), 3)
        # in that mode the Token Pet step is out of the way; someone without Token Pet has a way out of it,
        # which takes the mark off before the page opens again
        self.assertIn(".from-app #app{display:none}", page)
        self.assertIn("newcomer.querySelector('a').onclick=()=>history.replaceState(null,'',location.href);", mode)
        self.assertRegex(page, r'<p class="newcomer" hidden>[^<]*<a href="\./">')
        self.assertLess(page.index('id="status"'), page.index('class="newcomer"'),
                        "what the button did is said right under it; the way out comes after")
        # a plain visit is untouched: nothing of the app mode is in the markup
        self.assertNotIn('class="from-app"', page)

    def test_a_visit_from_the_app_gets_the_pet_with_one_button(self):
        """TOK-176: those visitors already have Token Pet, so the gift button works without the Token Pet
        download: the page takes the pass from the head of that download's response and drops the body,
        then asks for the gift with it.  A pass kept in the tab that has run out is replaced, once."""
        script = self._script()
        take = re.search(r"async function pass\(\)\{\n(.*?)\n\}\n", script, re.S)
        self.assertIsNotNone(take, "the step that takes the pass was not found")
        step = take.group(1)
        self.assertIn("fetch(API+'/app/'+platform.value", step)
        self.assertIn("pre.headers.get('X-Event-Ticket')", step)
        self.assertIn("pre.body.cancel()", step, "the Token Pet file itself must not be downloaded")
        self.assertIn("if(!value)throw Error();", step)
        self.assertIn("setTicket(value);", step)
        download = script.split("async function download(isGift)", 1)[1]
        self.assertIn("if(busy||phase!=='open'||(isGift&&!ticket&&!fromApp))return;", download,
                      "without a pass the gift is refused unless the visit is from the app")
        self.assertIn("const fresh=isGift&&!ticket;", download)
        self.assertLess(download.index("if(fresh)await pass();"), download.index("let res=await ask();"),
                        "the pass is taken before the gift is asked for")
        again = re.search(r"if\(isGift&&fromApp&&!fresh&&res\.status===403\)\{(.*?)\}", download, re.S)
        self.assertIsNotNone(again, "a pass that ran out is not replaced on an app visit")
        self.assertEqual(again.group(1).split(), ["await", "pass();", "res=await", "ask();"])
        self.assertEqual(download.count("pass()"), 2, "one new pass at most")
        self.assertLess(download.index(again.group(0)), download.index("setTicket('')"),
                        "the pass is dropped only after the second answer")
        self.assertIn("isGift&&!ticket&&!fromApp?'Token Pet을 다시 받아 주세요.'", download)

    def test_a_plain_visit_gets_its_pass_only_with_the_whole_token_pet_download(self):
        script = self._script()
        download = script.split("async function download(isGift)", 1)[1]
        self.assertIn("isGift?path:'/app/'+platform.value", download)
        self.assertIn("if(!isGift)setTicket(proof);", download)
        self.assertLess(download.index("reader.read()"), download.index("setTicket(proof)"))
        self.assertLess(download.index("link.click()"), download.index("setTicket(proof)"))
        self.assertIn("if(!size||(total>0&&size!==total))throw Error();", download)
        self.assertIn("if(isGift&&[401,403,410].includes(res.status))setTicket('');", download)

    def test_the_current_platform_goes_with_the_gift_request(self):
        script = self._script()
        self.assertIn("'X-Event-Platform':platform.value", script)
        self.assertIn("'X-Event-Ticket':ticket", script)
        self.assertIn("platform.disabled=busy;", script)
        self.assertIn("platform.addEventListener('change',showFormat)", script)


if __name__ == "__main__":
    unittest.main()
