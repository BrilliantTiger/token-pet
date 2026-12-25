"""TOK-176 — 크리스마스 이벤트 동안 펫이 말풍선으로 "산타 펫 받으러 가기"를 말한다.

연규님 결정(2026-12-24):
  * 이미 Token Pet 을 쓰는 사람에게, 크리스마스 날부터 1월 1일까지 말풍선으로 "산타펫 받으러 가기"를 띄운다.
  * 말풍선을 누르면 이벤트 페이지로 가고, 거기서 펫 버튼을 누르면 바로 받는다.
  * 한 번 받았으면 이벤트 말풍선을 띄울 필요가 없다.

그래서 정한 것:
  * 기간은 이벤트 서비스와 같은 두 시각이다 — 2026-12-25 0시(한국 시간)부터 2027-01-02 0시(한국 시간) 전까지.
    앱은 어디에도 접속하지 않고 이 컴퓨터의 시계로만 본다.
  * 앱이 '받았다'를 아는 길은 둘이다 — 말풍선(또는 메뉴의 같은 항목)을 눌러 받으러 갔다, pets/ 에 산타 펫이 들어와 있다.
    산타 펫은 둘이다(산타녀 펫 santa-pet-1, 산타남 펫 santa-pet-2). 하나라도 있으면 받은 것이다.
  * 누르지 않으면 4시간마다 다시 말한다. 그 간격은 설정 파일에 적어 앱을 다시 켜도 지킨다. 앱이 뜨고 20초 뒤부터.
  * 말풍선은 한 번에 하나다 — 다른 말풍선이 떠 있으면 기다린다. 12초 떠 있고, 마우스가 펫 위에 있는 동안은 사라지지 않는다.
  * 우클릭 메뉴의 같은 항목은 기간 동안 아직 받지 않은 산타 펫이 있으면 있다(받으러 간 적이 있어도 — 돌아갈 길이다).
  * 여는 주소에는 '앱에서 왔다'와 '어디서 눌렀나'만 있다.

경쟁 구현(AGENTS.md §3):
  B1 기간을 이 컴퓨터의 날짜로 본다(시간대마다 다른 순간)   → test_window_is_the_two_instants_of_the_service
  B2 끝 시각을 넣는다 / 1월 1일 0시에 끝낸다                → test_window_is_the_two_instants_of_the_service
  B3 눌러서 받으러 갔는데 또 말한다                         → test_going_once_ends_the_bubble
  B4 산타 펫이 이미 있는데 말한다                           → test_installed_pet_is_never_asked
  B5 간격을 메모리에만 둔다(다시 켜면 또 말한다)             → test_restart_keeps_the_interval
  B6 떠 있는 다른 말풍선을 덮어쓴다                         → test_waits_for_another_bubble
  B7 페이지를 못 열었는데 받은 것으로 적는다                 → test_failed_open_is_not_done
  B8 주소에 사용자·컴퓨터 값을 싣는다                       → test_url_says_only_where_it_was_pressed
  B9 앱이 스스로 접속한다(기간 확인·다운로드)                → test_event_code_reaches_nothing
  B10 앱을 켜자마자 말한다                                  → test_first_bubble_waits_after_launch
  B11 산타 펫을 하나만 안다(다른 한 마리를 넣은 사람에게 또 말한다) → test_either_gift_folder
  B12 한 마리를 넣으면 메뉴의 길도 없앤다(남은 한 마리를 못 받는다)  → test_shown_in_the_window_until_both_pets_are_in
"""
import ast
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if sys.platform == "win32":
    from windows.win_core import import_core  # noqa: E402
    cp = import_core()
else:
    import claude_pet as cp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / "claude_pet.py").read_text(encoding="utf-8")
WIN = (ROOT / "windows" / "claude_pet_win.py").read_text(encoding="utf-8")
PAGE = (ROOT / "docs" / "christmas-event" / "index.html").read_text(encoding="utf-8")
IN_CI = bool(os.environ.get("CI"))
LANGS = ("en", "ko", "ja", "es")
FONT = ROOT / "fonts" / "Pretendard-SemiBold.ttf"

KST = timezone(timedelta(hours=9))
START = datetime(2026, 12, 25, 0, 0, tzinfo=KST).timestamp()
END = datetime(2027, 1, 2, 0, 0, tzinfo=KST).timestamp()
OPEN = datetime(2026, 12, 27, 10, 0, tzinfo=KST).timestamp()     # 기간 한가운데의 어느 아침
H = 3600.0
KO = "산타 펫 받으러 가기"


def add_pet(root, folder, pet_id=None, nested=False):
    """pets/<folder>/pet.json 을 만든다(nested 면 pets/<folder>/<folder>/pet.json — zip 을 그대로 푼 모양)."""
    d = os.path.join(root, folder, folder) if nested else os.path.join(root, folder)
    os.makedirs(d)
    with open(os.path.join(d, "pet.json"), "w", encoding="utf-8") as f:
        json.dump({"id": pet_id or folder, "displayName": folder, "spritesheetPath": "spritesheet.webp"}, f)
    return d


class _Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pets = os.path.join(self.tmp.name, "pets")
        os.makedirs(self.pets)
        self.saved = []
        keep = cp.L["lang"]
        self.addCleanup(cp.set_lang, keep)
        cp.set_lang("ko")

    def save(self, updates):
        self.saved.append(dict(updates))
        return True, dict(updates)

    def step(self, st, cfg, epoch, mono, **kw):
        return cp.event_bubble_step(st, cfg, epoch, mono, pets_dir=self.pets, save=self.save, **kw)

    def shown(self, st, cfg, epoch=OPEN, mono=1000.0):
        """앱이 뜬 지 충분히 지난 상태에서 한 번 띄운다 → 띄운 단조 시각."""
        st["event_ready_at"] = mono - 1.0
        self.assertTrue(self.step(st, cfg, epoch, mono))
        return mono


class Window(unittest.TestCase):
    def test_window_is_the_two_instants_of_the_service(self):
        self.assertEqual(cp.EVENT_SANTA_START, START)
        self.assertEqual(cp.EVENT_SANTA_END, END)
        # 같은 순간이다: 어느 시간대의 컴퓨터에서도 UTC 12월 24일 15시에 열리고 1월 1일 15시에 닫힌다
        self.assertEqual(datetime.fromtimestamp(cp.EVENT_SANTA_START, timezone.utc),
                         datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc))
        self.assertEqual(datetime.fromtimestamp(cp.EVENT_SANTA_END, timezone.utc),
                         datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc))
        self.assertFalse(cp.event_santa_open(START - 1))
        self.assertTrue(cp.event_santa_open(START))
        last_minute = datetime(2027, 1, 1, 23, 59, 59, tzinfo=KST).timestamp()
        self.assertTrue(cp.event_santa_open(last_minute), "1월 1일까지다")
        self.assertTrue(cp.event_santa_open(END - 1))
        self.assertFalse(cp.event_santa_open(END), "끝 시각은 빠진다")

    def test_bad_clock_value_is_closed(self):
        for bad in (None, "", "soon", float("nan")):
            self.assertFalse(cp.event_santa_open(bad), repr(bad))

    def test_page_names_the_same_days(self):
        self.assertTrue("2026. 12. 25. ~ 2027. 1. 1." in PAGE, "페이지의 기간 표기가 바뀌었다")
        self.assertTrue("한국 시간 기준" in PAGE, "페이지가 한국 시간 기준이라고 말하지 않는다")


class Step(_Case):
    def test_first_bubble_waits_after_launch(self):
        st, cfg = {}, {}
        self.assertEqual(cp.EVENT_BUBBLE_FIRST_SEC, 20.0)
        self.assertFalse(self.step(st, cfg, OPEN, 100.0))
        self.assertFalse(self.step(st, cfg, OPEN + 19.9, 119.9))
        self.assertIsNone(cp.bubble_segment(st, 119.9))
        self.assertTrue(self.step(st, cfg, OPEN + 20, 120.0))
        self.assertEqual(cp.bubble_segment(st, 120.0), ("bubble", KO))
        self.assertEqual(st["bubble"]["kind"], "event")

    def test_stays_twelve_seconds(self):
        st, cfg = {}, {}
        at = self.shown(st, cfg)
        self.assertEqual(cp.EVENT_BUBBLE_SHOW_SEC, 12.0)
        self.assertIsNotNone(cp.bubble_segment(st, at + 11.9))
        self.assertIsNone(cp.bubble_segment(st, at + 12.1))

    def test_quiet_outside_the_window(self):
        for epoch in (START - 1, END, END + 30 * 24 * H):
            st = {"event_ready_at": 0.0}
            self.assertFalse(self.step(st, {}, epoch, 1000.0), epoch)
            self.assertIsNone(st.get("bubble"))
        self.assertEqual(self.saved, [], "기간 밖에서는 아무것도 적지 않는다")

    def test_opens_while_the_app_is_running(self):
        st, cfg = {}, {}
        self.assertFalse(self.step(st, cfg, START - 60, 100.0))
        self.assertFalse(self.step(st, cfg, START - 1, 159.0))
        self.assertTrue(self.step(st, cfg, START, 160.0), "기간이 시작되는 박자에 말한다")

    def test_repeats_every_four_hours_until_pressed(self):
        st, cfg = {}, {}
        at = self.shown(st, cfg)
        self.assertEqual(cp.EVENT_BUBBLE_EVERY_SEC, 4 * H)
        self.assertEqual(cfg[cp.EVENT_SANTA_SHOWN_KEY], int(OPEN))
        self.assertFalse(self.step(st, cfg, OPEN + 4 * H - 1, at + 4 * H - 1))
        self.assertTrue(self.step(st, cfg, OPEN + 4 * H, at + 4 * H))
        self.assertEqual(cfg[cp.EVENT_SANTA_SHOWN_KEY], int(OPEN + 4 * H))
        self.assertEqual(self.saved, [{cp.EVENT_SANTA_SHOWN_KEY: int(OPEN)},
                                      {cp.EVENT_SANTA_SHOWN_KEY: int(OPEN + 4 * H)}])

    def test_clock_set_back_does_not_silence_it(self):
        st = {"event_ready_at": 0.0}
        cfg = {cp.EVENT_SANTA_SHOWN_KEY: int(OPEN + 10 * H)}      # 시계가 앞서 있을 때 적힌 값
        self.assertTrue(self.step(st, cfg, OPEN, 1000.0))

    def test_garbage_in_the_config_is_survived(self):
        st = {"event_ready_at": 0.0}
        self.assertTrue(self.step(st, {cp.EVENT_SANTA_SHOWN_KEY: "yesterday"}, OPEN, 1000.0))

    def test_waits_for_another_bubble(self):
        st, cfg = {"event_ready_at": 0.0}, {}
        cp.bubble_show(st, "Claude Code 토큰 소비가 평소보다 빨라요", 1000.0)
        self.assertFalse(self.step(st, cfg, OPEN, 1001.0))
        self.assertEqual(cp.bubble_segment(st, 1001.0)[1], "Claude Code 토큰 소비가 평소보다 빨라요")
        self.assertNotIn(cp.EVENT_SANTA_SHOWN_KEY, cfg, "말하지 않았으면 말했다고 적지 않는다")
        self.assertTrue(self.step(st, cfg, OPEN + 8.5, 1008.5), "앞의 말풍선이 끝난 뒤의 박자")

    def test_hover_keeps_it_up(self):
        st, cfg = {}, {}
        at = self.shown(st, cfg)
        self.assertFalse(self.step(st, cfg, OPEN + 11, at + 11, hover=True))
        self.assertIsNotNone(cp.bubble_segment(st, at + 13), "마우스가 위에 있으면 12초가 지나도 남는다")
        self.assertFalse(self.step(st, cfg, OPEN + 13.5, at + 13.5, hover=True))
        self.assertIsNotNone(cp.bubble_segment(st, at + 16))
        self.assertFalse(self.step(st, cfg, OPEN + 16, at + 16, hover=False))
        self.assertIsNone(cp.bubble_segment(st, at + 16.6), "마우스가 떠나면 곧 닫힌다")

    def test_hover_does_not_stretch_other_bubbles(self):
        st, cfg = {"event_ready_at": 0.0}, {cp.EVENT_SANTA_SHOWN_KEY: int(OPEN)}
        cp.bubble_show(st, "hello", 1000.0, kind="sessions")
        self.assertFalse(self.step(st, cfg, OPEN + 60, 1007.0, hover=True))
        self.assertIsNone(cp.bubble_segment(st, 1008.1))

    def test_hover_does_not_revive_a_gone_bubble(self):
        st, cfg = {}, {}
        at = self.shown(st, cfg)
        self.assertFalse(self.step(st, cfg, OPEN + 60, at + 60, hover=True))
        self.assertIsNone(cp.bubble_segment(st, at + 60))


class Done(_Case):
    def test_going_once_ends_the_bubble(self):
        st, cfg, opened = {}, {}, []
        at = self.shown(st, cfg)
        self.assertTrue(cp.event_bubble_go(cfg, OPEN + 5, opened.append, save=self.save))
        self.assertEqual(opened, [cp.event_santa_url("bubble")])
        self.assertEqual(cfg[cp.EVENT_SANTA_DONE_KEY], int(OPEN + 5))
        self.assertIn({cp.EVENT_SANTA_DONE_KEY: int(OPEN + 5)}, self.saved)
        cp.bubble_dismiss(st)
        for hours in (4, 8, 24, 100):
            self.assertFalse(self.step(st, cfg, OPEN + hours * H, at + hours * H), hours)

    def test_menu_item_counts_as_going(self):
        cfg, opened = {}, []
        self.assertTrue(cp.event_bubble_go(cfg, OPEN, opened.append, "menu", save=self.save))
        self.assertEqual(opened, [cp.event_santa_url("menu")])
        self.assertFalse(self.step({"event_ready_at": 0.0}, cfg, OPEN + 60, 1000.0))

    def test_failed_open_is_not_done(self):
        st, cfg = {"event_ready_at": 0.0}, {}

        def broken(url):
            raise OSError("no browser")
        self.assertFalse(cp.event_bubble_go(cfg, OPEN, broken, save=self.save))
        self.assertNotIn(cp.EVENT_SANTA_DONE_KEY, cfg)
        self.assertEqual(self.saved, [])
        self.assertTrue(self.step(st, cfg, OPEN + 60, 1000.0), "못 갔으면 다음에 다시 말한다")

    def test_installed_pet_is_never_asked(self):
        add_pet(self.pets, cp.EVENT_SANTA_PETS[1])
        st, cfg = {"event_ready_at": 0.0}, {}
        self.assertFalse(self.step(st, cfg, OPEN, 1000.0))
        self.assertIsNone(st.get("bubble"))
        self.assertEqual(cfg[cp.EVENT_SANTA_DONE_KEY], int(OPEN), "이미 있으면 받은 것으로 적는다")
        self.assertEqual(self.saved, [{cp.EVENT_SANTA_DONE_KEY: int(OPEN)}])
        with mock.patch.object(cp, "event_santa_installed", side_effect=AssertionError("폴더를 다시 읽었다")):
            self.assertFalse(self.step(st, cfg, OPEN + 5 * H, 1000.0 + 5 * H))

    def test_pet_folder_is_read_only_when_about_to_speak(self):
        st, cfg = {}, {}
        with mock.patch.object(cp, "event_santa_installed", return_value=False) as seen:
            self.assertFalse(self.step(st, cfg, OPEN, 100.0))          # 아직 20초가 안 됐다
            self.assertFalse(self.step(st, cfg, START - 5, 500.0))     # 기간 밖
            self.assertEqual(seen.call_count, 0)
            self.assertTrue(self.step(st, cfg, OPEN + 30, 130.0))
            self.assertEqual(seen.call_count, 1)
            self.assertFalse(self.step(st, cfg, OPEN + 600, 700.0))    # 간격 안
            self.assertEqual(seen.call_count, 1)

    def test_a_save_that_fails_still_holds_for_this_run(self):
        st, cfg = {"event_ready_at": 0.0}, {}

        def cannot(updates):
            raise OSError("read-only home")
        self.assertTrue(cp.event_bubble_step(st, cfg, OPEN, 1000.0, pets_dir=self.pets, save=cannot))
        self.assertEqual(cfg[cp.EVENT_SANTA_SHOWN_KEY], int(OPEN))
        self.assertFalse(cp.event_bubble_step(st, cfg, OPEN + 60, 1060.0, pets_dir=self.pets, save=cannot))


class Installed(_Case):
    def test_no_folder_no_pet(self):
        self.assertFalse(cp.event_santa_installed(os.path.join(self.tmp.name, "missing")))
        self.assertFalse(cp.event_santa_installed(self.pets))

    def test_either_gift_folder(self):
        add_pet(self.pets, "dog")
        self.assertFalse(cp.event_santa_installed(self.pets))
        self.assertEqual(cp.event_santa_have(self.pets), set())
        for pid in cp.EVENT_SANTA_PETS:
            with tempfile.TemporaryDirectory() as other:
                add_pet(other, pid)
                self.assertTrue(cp.event_santa_installed(other), pid)
                self.assertEqual(cp.event_santa_have(other), {pid})

    def test_both_gift_folders(self):
        for pid in cp.EVENT_SANTA_PETS:
            add_pet(self.pets, pid)
        self.assertEqual(cp.event_santa_have(self.pets), set(cp.EVENT_SANTA_PETS))

    def test_unzipped_one_level_down(self):
        add_pet(self.pets, cp.EVENT_SANTA_PETS[0], nested=True)
        self.assertEqual(cp.event_santa_have(self.pets), {cp.EVENT_SANTA_PETS[0]})

    def test_renamed_folder_is_known_by_its_id(self):
        add_pet(self.pets, "my-santa", pet_id=cp.EVENT_SANTA_PETS[1])
        self.assertEqual(cp.event_santa_have(self.pets), {cp.EVENT_SANTA_PETS[1]})

    def test_an_empty_folder_with_the_name_is_not_a_pet(self):
        os.makedirs(os.path.join(self.pets, cp.EVENT_SANTA_PETS[0]))
        self.assertFalse(cp.event_santa_installed(self.pets))

    def test_junk_and_dot_folders_are_not_pets(self):
        add_pet(self.pets, "__MACOSX", pet_id=cp.EVENT_SANTA_PETS[0])
        add_pet(self.pets, ".trash", pet_id=cp.EVENT_SANTA_PETS[1])
        self.assertFalse(cp.event_santa_installed(self.pets))

    def test_a_pet_json_that_is_not_an_object_is_survived(self):
        d = add_pet(self.pets, "odd")
        with open(os.path.join(d, "pet.json"), "w", encoding="utf-8") as f:
            f.write('["santa-pet-1"]')
        self.assertEqual(cp.event_santa_have(self.pets), set())

    def test_gift_names_are_the_folders_the_page_tells_people_to_add(self):
        self.assertEqual(cp.EVENT_SANTA_PETS, ("santa-pet-1", "santa-pet-2"))
        for pid in cp.EVENT_SANTA_PETS:
            self.assertTrue("<b>%s</b>" % pid in PAGE, "페이지가 안내하는 폴더 이름과 다르다: " + pid)
            self.assertTrue('<button id="%s" class="choice"' % pid in PAGE, "페이지의 펫 선택과 다르다: " + pid)
        self.assertTrue("link.download=isGift?selected.id+'.zip':filename;" in PAGE, "받는 ZIP 이름이 펫 id 가 아니다")


class Menu(_Case):
    def test_shown_in_the_window_until_both_pets_are_in(self):
        self.assertFalse(cp.event_santa_menu_on(START - 1, self.pets))
        self.assertTrue(cp.event_santa_menu_on(START, self.pets))
        self.assertTrue(cp.event_santa_menu_on(END - 1, self.pets))
        self.assertFalse(cp.event_santa_menu_on(END, self.pets))
        add_pet(self.pets, cp.EVENT_SANTA_PETS[0])
        self.assertTrue(cp.event_santa_menu_on(OPEN, self.pets), "한 마리만 넣었으면 남은 한 마리를 받으러 갈 길이 있다")
        self.assertFalse(cp.event_bubble_step({"event_ready_at": 0.0}, {}, OPEN, 1000.0, pets_dir=self.pets, save=self.save),
                         "그래도 말풍선은 더 묻지 않는다")
        add_pet(self.pets, cp.EVENT_SANTA_PETS[1])
        self.assertFalse(cp.event_santa_menu_on(OPEN, self.pets))


class Restart(unittest.TestCase):
    def test_restart_keeps_the_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            pets = os.path.join(tmp, "pets")
            os.makedirs(pets)
            keep = cp.L["lang"]
            self.addCleanup(cp.set_lang, keep)
            with mock.patch.object(cp, "CONFIG_PATH", os.path.join(tmp, "claude_pet.json")):
                self.assertTrue(cp.save_config({"pet": "default", "scale": 0.5}))
                cfg = cp.load_config()
                st = {"event_ready_at": 0.0}
                self.assertTrue(cp.event_bubble_step(st, cfg, OPEN, 1000.0, pets_dir=pets))
                on_disk = cp.load_config()
                self.assertEqual(on_disk[cp.EVENT_SANTA_SHOWN_KEY], int(OPEN))
                self.assertEqual(on_disk["pet"], "default", "다른 키는 그대로다")
                self.assertEqual(on_disk["scale"], 0.5)

                cfg2, st2 = cp.load_config(), {"event_ready_at": 0.0}        # 앱을 다시 켰다
                self.assertFalse(cp.event_bubble_step(st2, cfg2, OPEN + 600, 50.0, pets_dir=pets))
                self.assertTrue(cp.event_bubble_step(st2, cfg2, OPEN + 4 * H, 60.0, pets_dir=pets))

                opened = []
                self.assertTrue(cp.event_bubble_go(cfg2, OPEN + 4 * H + 3, opened.append))
                cfg3, st3 = cp.load_config(), {"event_ready_at": 0.0}        # 또 다시 켰다
                self.assertEqual(cfg3[cp.EVENT_SANTA_DONE_KEY], int(OPEN + 4 * H + 3))
                self.assertFalse(cp.event_bubble_step(st3, cfg3, OPEN + 30 * H, 70.0, pets_dir=pets))

    def test_keys_are_not_settings_window_keys(self):
        for key in (cp.EVENT_SANTA_SHOWN_KEY, cp.EVENT_SANTA_DONE_KEY):
            self.assertNotIn(key, cp.SETTINGS_OWNED_KEYS, "설정 창 저장이 이 키를 덮어쓰면 안 된다")
            self.assertNotIn(key, cp._RUNTIME_CONFIG_KEYS)


class Url(unittest.TestCase):
    def test_url_says_only_where_it_was_pressed(self):
        for medium in ("bubble", "menu"):
            u = urlsplit(cp.event_santa_url(medium))
            self.assertEqual((u.scheme, u.netloc, u.path, u.fragment),
                             ("https", "token-pet.brillianttiger.io", "/christmas-event/", ""))
            self.assertEqual(dict(parse_qsl(u.query, keep_blank_values=True)),
                             {"from": "app", "utm_source": "token_pet_app", "utm_medium": medium,
                              "utm_campaign": "christmas_2026"})
        self.assertEqual(cp.event_santa_url(), cp.event_santa_url("bubble"))
        self.assertEqual(cp.event_santa_url("../../x?y=1&z"), cp.event_santa_url("bubble"),
                         "모르는 값은 주소에 들어가지 않는다")

    def test_page_reads_the_same_mark(self):
        self.assertTrue("get('from')==='app'" in PAGE, "이벤트 페이지가 from=app 을 읽어 앱에서 온 방문을 구분한다")


def _event_functions():
    tree = ast.parse(APP)
    return [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith(("event_", "_event_"))]


class Reach(unittest.TestCase):
    def test_event_code_reaches_nothing(self):
        names = {f.name for f in _event_functions()}
        self.assertEqual(names, {"event_santa_url", "event_santa_open", "event_santa_have", "event_santa_installed",
                                 "event_santa_menu_on", "_event_santa_note", "event_bubble_step",
                                 "event_bubble_go"})
        banned = {"urllib", "urlopen", "Request", "http_get", "_cli_get", "socket", "subprocess", "requests",
                  "open", "startfile", "system", "Popen"}
        bad = []
        for fn in _event_functions():
            for node in ast.walk(fn):
                word = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
                if word in banned:
                    bad.append((fn.name, word, node.lineno))
        self.assertEqual(bad, [], "이벤트 코드는 접속하지도, 프로그램을 띄우지도, 파일을 직접 열지도 않는다 — "
                                  "페이지를 여는 일은 포트가 넘겨준 opener 하나다")

    def test_wiring_on_both(self):
        for src, pre in ((APP, ""), (WIN, "cp.")):
            self.assertIn(pre + "event_bubble_step(", src)
            self.assertIn(pre + "event_bubble_go(", src)
            self.assertIn(pre + "event_santa_menu_on(", src)
            self.assertIn('kind == "event"', src)
            self.assertIn('t("menu_santa")', src)
            self.assertIn("hover=bool(", src)
        self.assertIn('subprocess.Popen(["/usr/bin/open", url])', APP)
        self.assertIn('"openEvent:"', APP)
        self.assertIn("def openEvent_(self, sender):", APP)
        self.assertIn("cp.event_bubble_go(self.cfg, time.time(), os.startfile, medium)", WIN)


class Words(unittest.TestCase):
    def test_bubble_and_menu_in_four_languages(self):
        self.assertEqual(cp.TR["ko"]["bubble_santa"], KO)
        self.assertEqual(cp.TR["ko"]["menu_santa"], "🎅 " + KO)
        seen = set()
        for lang in LANGS:
            for key in ("bubble_santa", "menu_santa"):
                text = cp.TR[lang].get(key, "")
                self.assertTrue(text.strip(), (lang, key))
                self.assertFalse(any(ch.isdigit() for ch in text), (lang, key))
                self.assertNotIn("{", text)
            self.assertTrue(cp.TR[lang]["menu_santa"].startswith("🎅 "), lang)
            seen.add(cp.TR[lang]["bubble_santa"])
        self.assertEqual(len(seen), len(LANGS), "언어마다 옮긴 문구다")

    def test_no_real_person_is_named(self):
        for lang in LANGS:
            for key in ("bubble_santa", "menu_santa"):
                self.assertNotIn("카리나", cp.TR[lang][key])
                self.assertNotIn("karina", cp.TR[lang][key].lower())


# ── 말풍선 글자가 잘리지 않는다: 진짜 글꼴로 잰다(test_usage_bubble 과 같은 길) ─────────────────────────
def _event_texts():
    return [(lang, cp.TR[lang]["bubble_santa"]) for lang in LANGS]


def _skip_loudly(test, why):
    sys.stderr.write("\n[test_event_bubble] SKIP: %s\n" % why)
    test.skipTest(why)


def _register_font_ctypes(path):
    """Pretendard 를 이 프로세스에 등록한다 — CoreText 의 C 함수를 ctypes 로 직접 부른다(test_usage_bubble 과 같은 길:
    CI 의 파이썬에는 pyobjc 의 CoreText 모듈이 없다)."""
    import ctypes
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ct = ctypes.CDLL("/System/Library/Frameworks/CoreText.framework/CoreText")
    cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
    cf.CFURLCreateFromFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long,
                                                           ctypes.c_bool]
    ct.CTFontManagerRegisterFontsForURL.restype = ctypes.c_bool
    ct.CTFontManagerRegisterFontsForURL.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
    raw = os.fsencode(str(path))
    url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), False)
    ct.CTFontManagerRegisterFontsForURL(url, 1, None)     # 이미 등록돼 있으면 False — 상관없다


class FitsOnMacOS(unittest.TestCase):
    def test_bubble_text_fits_in_one_line(self):
        if sys.platform != "darwin":
            _skip_loudly(self, "AppKit measurement runs on macOS only")
        try:
            from AppKit import NSFont, NSAttributedString, NSFontAttributeName
        except ImportError:
            if IN_CI:
                raise
            _skip_loudly(self, "pyobjc is not installed")
        _register_font_ctypes(FONT)
        font = NSFont.fontWithName_size_("Pretendard-SemiBold", 11)
        self.assertIsNotNone(font, "번들 글꼴이 등록되지 않았다")
        room = cp.BUBBLE_MAX_W - 2 * cp.PILL_PAD
        bad = []
        for lang, text in _event_texts():
            w = NSAttributedString.alloc().initWithString_attributes_(
                text, {NSFontAttributeName: font}).size().width
            if w > room:
                bad.append((lang, round(w, 1), room))
        self.assertEqual(bad, [], "말풍선 글자가 한 줄 자리를 넘는다")


class FitsOnWindows(unittest.TestCase):
    def test_bubble_text_fits_in_one_line(self):
        if sys.platform != "win32":
            _skip_loudly(self, "Qt measurement runs on real Windows only")
        try:
            from PySide6.QtWidgets import QApplication
            from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF
        except ImportError:
            if IN_CI:
                raise
            _skip_loudly(self, "PySide6 is not installed")
        app = QApplication.instance() or QApplication([])
        fid = QFontDatabase.addApplicationFont(str(FONT))
        fams = QFontDatabase.applicationFontFamilies(fid)
        self.assertTrue(fams, "번들 글꼴이 등록되지 않았다")
        f = QFont(fams[0])
        f.setPointSizeF(11)
        fm = QFontMetricsF(f)
        room = cp.BUBBLE_MAX_W - 2 * cp.PILL_PAD
        bad = [(lang, round(fm.horizontalAdvance(text), 1), room)
               for lang, text in _event_texts() if fm.horizontalAdvance(text) > room]
        self.assertEqual(bad, [], "말풍선 글자가 한 줄 자리를 넘는다")
        del app


# ── 생산 어댑터를 생산 기하로: 이벤트 말풍선이 떠 있으면 필은 그 한 줄이고, 창에 잘리지 않는다 ──
if sys.platform != "win32":
    try:
        import test_single_gauge_pill_width as sg
    except Exception:          # pragma: no cover — AppKit 없는 곳
        sg = None
else:
    sg = None

if sg is not None:
    sg.CONTENT["bubble_event"] = lambda: {"state": {"oauth": sg.claude_rows(),
                                                    "bubble_summary": lambda: ("bubble", cp.t("bubble_santa"))}}

    class EventBubbleOnThePill(sg._Base):
        def each(self):
            for lang in sg.LOCALES:
                cp.set_lang(lang)
                for scale in sg.ALL_SCALES:
                    yield lang, sg.settle(self, lang, scale, ["session", "weekly"], None, "bubble_event")

        def test_pill_is_the_bubble_line(self):
            bad = []
            for lang, s in self.each():
                lines = [sg.text_of(line) for _pid, line in sg.lines_of(s)]
                if lines != [cp.TR[lang]["bubble_santa"]]:
                    bad.append(f"{sg.case_tag(s, lang)}: {lines!r}")
            self.assert_none(bad, "이벤트 말풍선이 떠 있는데 필이 그 한 줄이 아니다:\n  " + "\n  ".join(bad))

        def test_no_overflow_or_clip(self):
            bad = []
            for lang, s in self.each():
                bad += self.line_overflows(s, lang) + self.window_clips(s, lang)
            self.assert_none(bad, "이벤트 말풍선이 필·창에 잘린다:\n  " + "\n  ".join(bad))


if __name__ == "__main__":
    unittest.main()
