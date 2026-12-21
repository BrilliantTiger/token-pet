"""TOK-118 — 토큰 소비가 평소보다 빠르면 펫이 말풍선으로 말한다(필의 '여유·빠름' 단어 대신).

연규님 결정(2026-12-21):
  * 판정은 **이 컴퓨터의 토큰 소비량**이다. 급증 감지가 이미 읽는 로컬 로그(Claude Code, Codex)에서 기존 가중치
    그대로 제공자별 **시간당 합계**를 만들고, 그 합계만 최근 28일치 작은 파일에 둔다(본문·경로·세션 구분 값 없음).
  * Gemini 도 같다. 로컬 기록에 읽을 수 있는 토큰 수가 없으면 앱이 이미 읽는 agy /usage 값의 **변화량**을
    시간당 소비로 쌓는다.
  * 평소 = 지난 날들의 활동한 시간(합계 > 0)의 시간당 소비 **중위값**(평균 아님). 활동 시간이 24개 미만이면 판정하지 않는다.
  * 빠름 = 최근 1시간 ≥ 평소 × 2(설정) 이고 바닥값 이상. 같은 제공자는 3시간 안에 다시 말하지 않는다(재시작해도).
  * 말풍선 문구: "Claude Code 토큰 소비가 평소보다 빨라요" 꼴, 4개 언어, 숫자 없음. 말풍선은 한 번에 하나.
  * 필의 '여유·빠름' 단어(TOK-94)는 없어진다. 설정은 "토큰 소비가 평소보다 빠르면 말풍선으로 알리기"(기본 켬) + 배수.

경쟁 구현(AGENTS.md §3):
  B1 평소를 평균으로                    → test_usual_is_the_median_not_the_mean (튀는 값 하나가 끌고 간다)
  B2 0 인 시간도 평소에 넣음             → test_idle_hours_do_not_count
  B3 근거 부족해도 판정                  → test_too_few_active_hours_is_no_decision
  B4 쿨다운을 메모리에만                 → test_restart_does_not_repeat
  B5 두 제공자를 한 번에 둘 다 말함        → test_one_bubble_at_a_time
  B6 파일에 모델 이름·경로를 적음          → test_saved_file_holds_only_hours_and_times
  B7 28일 넘은 시간을 남김                → test_history_keeps_28_days
  B8 Gemini 를 뺌                        → test_gemini_from_usage_deltas
"""
import json
import math
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if sys.platform == "win32":
    from windows.win_core import import_core  # noqa: E402
    cp = import_core()
else:
    import claude_pet as cp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / "claude_pet.py").read_text(encoding="utf-8")
WIN = (ROOT / "windows" / "claude_pet_win.py").read_text(encoding="utf-8")
IN_CI = bool(os.environ.get("CI"))
LANGS = ("en", "ko", "ja", "es")

NOW = datetime(2026, 12, 21, 12, 30, tzinfo=timezone.utc)
H = 3600


def ep(dt):
    return dt.timestamp()


def entry(dt, total, model="claude-private-model"):
    return (dt, float(total), model, float(total))


def hours_history(value=1000.0, n=30, start_days_ago=3):
    """평소가 value 가 되도록 지난 날들에 활동 시간 n 개를 깐다(시각은 정시)."""
    base = cp.burn_hour(ep(NOW - timedelta(days=start_days_ago)))
    return {base - i * H: float(value) for i in range(n)}


def rt(**kw):
    r = dict(cp.RUNTIME)
    r.update({"show_claude": True, "show_codex": True, "show_gemini": True,
              "claude_gauges": ["session", "weekly"], "codex_gauges": ["session", "weekly"],
              "gemini_gauges": ["session", "weekly"], "usage_bubble": True, "usage_bubble_mult": 2.0})
    r.update(kw)
    return r


def heavy(total, minutes=(5, 20, 40)):
    return [entry(NOW - timedelta(minutes=m), total / len(minutes)) for m in minutes]


class Hourly(unittest.TestCase):
    def test_entries_become_hour_totals(self):
        since = NOW - timedelta(days=7)
        e = [entry(NOW - timedelta(minutes=10), 100), entry(NOW - timedelta(minutes=20), 50),
             entry(NOW - timedelta(hours=2, minutes=1), 7)]
        h = cp.burn_merge_logs({}, e, since, NOW)
        self.assertEqual(h[cp.burn_hour(ep(NOW))], 150.0)
        self.assertEqual(h[cp.burn_hour(ep(NOW - timedelta(hours=2, minutes=1)))], 7.0)
        self.assertEqual(sum(h.values()), 157.0)

    def test_logs_replace_their_window_and_older_hours_stay(self):
        since = NOW - timedelta(days=7)
        old = cp.burn_hour(ep(NOW - timedelta(days=10)))
        inside = cp.burn_hour(ep(NOW - timedelta(days=2)))
        h = cp.burn_merge_logs({old: 5.0, inside: 999.0}, [entry(NOW - timedelta(days=2), 3)], since, NOW)
        self.assertEqual(h[old], 5.0, "로그 창 밖(7일 전)의 저장값은 그대로")
        self.assertEqual(h[inside], 3.0, "로그 창 안은 로그가 정답 — 다시 세어 바꾼다(두 번 더하지 않는다)")
        again = cp.burn_merge_logs(h, [entry(NOW - timedelta(days=2), 3)], since, NOW)
        self.assertEqual(again, h, "같은 로그로 다시 돌려도 같다")

    def test_history_keeps_28_days(self):
        since = NOW - timedelta(days=7)
        keep = cp.burn_hour(ep(NOW - timedelta(days=27)))
        drop = cp.burn_hour(ep(NOW - timedelta(days=29)))
        h = cp.burn_merge_logs({keep: 1.0, drop: 1.0}, [], since, NOW)
        self.assertIn(keep, h)
        self.assertNotIn(drop, h)
        self.assertEqual(cp.BURN_HISTORY_DAYS, 28)

    def test_recent_is_the_last_hour(self):
        e = [entry(NOW - timedelta(minutes=59), 10), entry(NOW - timedelta(minutes=61), 1000)]
        self.assertEqual(cp.burn_recent(e, NOW), 10.0)


class Usual(unittest.TestCase):
    def test_usual_is_the_median_not_the_mean(self):
        h = hours_history(1000.0, 30)
        h[cp.burn_hour(ep(NOW - timedelta(days=5)))] = 1e9      # 튀는 시간 하나
        self.assertEqual(cp.burn_usual(h, ep(NOW)), 1000.0, "평균이면 3천만이 넘는다")
        # 최근 1시간 2500 = 평소 1000 의 2.5배 → 빠름. 평균이었다면 절대 못 넘는다.
        self.assertTrue(cp.burn_decide(2500.0, cp.burn_usual(h, ep(NOW)), 2.0, 0.0, None, ep(NOW)))

    def test_even_count_median(self):
        h = hours_history(10.0, 12)
        h.update({k - 100 * H: 30.0 for k in hours_history(30.0, 12)})
        self.assertEqual(cp.burn_usual(h, ep(NOW)), 20.0)

    def test_idle_hours_do_not_count(self):
        h = hours_history(1000.0, 24)
        h.update({k - 200 * H: 0.0 for k in hours_history(0.0, 100)})
        self.assertEqual(cp.burn_usual(h, ep(NOW)), 1000.0)

    def test_too_few_active_hours_is_no_decision(self):
        self.assertEqual(cp.BURN_MIN_ACTIVE_HOURS, 24)
        self.assertIsNone(cp.burn_usual(hours_history(1000.0, 23), ep(NOW)))
        self.assertEqual(cp.burn_usual(hours_history(1000.0, 24), ep(NOW)), 1000.0)
        self.assertFalse(cp.burn_decide(1e12, None, 2.0, 0.0, None, ep(NOW)))

    def test_the_hours_being_judged_are_not_their_own_usual(self):
        """평소는 '지난 날들'이다 — 지난 24시간은 넣지 않는다(지금 빠른 소비가 평소를 끌어올리지 않게)."""
        h = hours_history(1000.0, 24)
        for i in range(20):
            h[cp.burn_hour(ep(NOW)) - i * H] = 1e9
        self.assertEqual(cp.burn_usual(h, ep(NOW)), 1000.0)


class Decide(unittest.TestCase):
    def test_threshold_floor_and_cooldown(self):
        n = ep(NOW)
        self.assertEqual(cp.BURN_MULT, 2.0)
        self.assertEqual(cp.BURN_COOLDOWN_SEC, 3 * H)
        self.assertTrue(cp.burn_decide(2000.0, 1000.0, 2.0, 0.0, None, n))
        self.assertFalse(cp.burn_decide(1999.0, 1000.0, 2.0, 0.0, None, n))
        self.assertFalse(cp.burn_decide(2000.0, 1000.0, 2.0, 5000.0, None, n), "바닥값 아래")
        self.assertFalse(cp.burn_decide(5000.0, 1000.0, 2.0, 0.0, n - 2 * H, n), "3시간 안")
        self.assertTrue(cp.burn_decide(5000.0, 1000.0, 2.0, 0.0, n - 3 * H, n))
        self.assertTrue(cp.burn_decide(3500.0, 1000.0, 3.0, 0.0, None, n))
        self.assertFalse(cp.burn_decide(2500.0, 1000.0, 3.0, 0.0, None, n), "배수 설정을 따른다")


class Tick(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "usage_hours.json")

    def seed(self, providers=("claude",), value=1000.0):
        store = {}
        for p in providers:
            store.setdefault("hours", {})[p] = hours_history(value, 30, start_days_ago=10)
        cp.burn_save(store, self.path)

    def logs(self, claude=None, codex=None):
        since = NOW - timedelta(days=7)
        out = {"claude": (claude or [], since)}
        if codex is not None:
            out["codex"] = (codex, since)
        return out

    def floor(self, p):
        return cp.BURN_FLOOR[p]

    def test_fast_speaks_once_and_restart_does_not_repeat(self):
        self.seed()
        big = max(5000.0, self.floor("claude") * 3)
        store = {}
        self.assertEqual(cp.burn_tick(store, self.logs(heavy(big)), None, NOW, runtime=rt(),
                                      path=self.path), "claude")
        self.assertIsNone(cp.burn_tick(store, self.logs(heavy(big)), None, NOW + timedelta(minutes=1),
                                       runtime=rt(), path=self.path))

    def test_restart_does_not_repeat(self):
        self.seed()
        big = max(5000.0, self.floor("claude") * 3)
        self.assertEqual(cp.burn_tick({}, self.logs(heavy(big)), None, NOW, runtime=rt(),
                                      path=self.path), "claude")
        fresh = {}      # 앱을 다시 켰다
        self.assertIsNone(cp.burn_tick(fresh, self.logs(heavy(big)), None, NOW + timedelta(minutes=5),
                                       runtime=rt(), path=self.path))
        later = NOW + timedelta(hours=3, minutes=1)
        self.assertEqual(cp.burn_tick(fresh, self.logs([entry(later - timedelta(minutes=5), big)]), None,
                                      later, runtime=rt(), path=self.path), "claude")

    def test_normal_use_is_quiet(self):
        self.seed(value=max(1000.0, self.floor("claude")))
        usual = max(1000.0, self.floor("claude"))
        self.assertIsNone(cp.burn_tick({}, self.logs(heavy(usual * 1.5)), None, NOW, runtime=rt(),
                                       path=self.path))

    def test_one_bubble_at_a_time(self):
        self.seed(("claude", "codex"))
        big = max(5000.0, self.floor("claude") * 3, self.floor("codex") * 3)
        codex = [(d, t, "codex", n) for d, t, _m, n in heavy(big)]
        store = {}
        first = cp.burn_tick(store, self.logs(heavy(big), codex), None, NOW, runtime=rt(), path=self.path)
        self.assertEqual(first, "claude")
        # 말풍선이 떠 있는 동안에는 판정하지 않는다
        self.assertIsNone(cp.burn_tick(store, self.logs(heavy(big), codex), None, NOW, runtime=rt(),
                                       path=self.path, can_speak=False))
        second = cp.burn_tick(store, self.logs(heavy(big), codex), None, NOW + timedelta(seconds=30),
                              runtime=rt(), path=self.path)
        self.assertEqual(second, "codex", "두 번째 제공자는 첫 말풍선이 끝난 뒤 차례로")

    def test_off_or_hidden_records_but_does_not_speak(self):
        self.seed()
        big = max(5000.0, self.floor("claude") * 3)
        for kw in ({"usage_bubble": False}, {"show_claude": False}):
            store = {}
            self.assertIsNone(cp.burn_tick(store, self.logs(heavy(big)), None, NOW, runtime=rt(**kw),
                                           path=self.path), kw)
            self.assertGreater(store["hours"]["claude"][cp.burn_hour(ep(NOW))], 0, "기록은 계속 쌓는다")

    def test_saved_file_holds_only_hours_and_times(self):
        self.seed()
        big = max(5000.0, self.floor("claude") * 3)
        e = [entry(NOW - timedelta(minutes=5), big, model="claude-secret-project-/Users/x/proj")]
        cp.burn_tick({}, self.logs(e), None, NOW, runtime=rt(), path=self.path)
        raw = Path(self.path).read_text(encoding="utf-8")
        self.assertNotIn("secret", raw)
        self.assertNotIn("/Users", raw)
        data = json.loads(raw)
        self.assertLessEqual(set(data), {"v", "hours", "spoke"})
        for p, hours in data["hours"].items():
            self.assertIn(p, cp.BURN_PROVIDERS)
            for k, v in hours.items():
                int(k)
                self.assertIsInstance(v, (int, float))
        for p, v in data.get("spoke", {}).items():
            self.assertIn(p, cp.BURN_PROVIDERS)
            self.assertIsInstance(v, (int, float))

    def test_bad_file_is_ignored(self):
        Path(self.path).write_text("{not json", encoding="utf-8")
        self.assertIsNone(cp.burn_tick({}, self.logs([]), None, NOW, runtime=rt(), path=self.path))

    def test_default_path_is_under_the_pet_folder(self):
        self.assertEqual(cp.burn_history_path("/tmp/h"), os.path.join("/tmp/h", "usage_hours.json"))
        self.assertEqual(os.path.dirname(cp.burn_history_path()), cp.USER_PET_HOME)

    def test_gemini_from_usage_deltas(self):
        tr = cp.GeminiBurnTracker()
        r = NOW + timedelta(hours=3)
        self.assertEqual(tr.feed([("gemini_group:a", 10.0, r, None)], ep(NOW)), [])
        self.assertEqual(tr.feed([("gemini_group:a", 15.0, r, None)], ep(NOW) + 60), [(ep(NOW) + 60, 5.0)])
        self.assertEqual(tr.feed([("gemini_group:a", 15.0, r, None)], ep(NOW) + 90), [], "같은 값은 0")
        self.assertEqual(tr.feed([("gemini_group:a", 2.0, r + timedelta(hours=5), None)], ep(NOW) + 120), [],
                         "리셋(리셋 시각이 바뀜)은 소비가 아니다")
        self.assertEqual(tr.feed([("gemini_group:a", 1.0, r + timedelta(hours=5), None)], ep(NOW) + 150), [],
                         "줄어든 값은 0")
        got = tr.feed([("gemini_group:a", 4.0, r + timedelta(hours=5), None),
                       ("gemini_group:b", 9.0, r, None)], ep(NOW) + 180)
        self.assertEqual(got, [(ep(NOW) + 180, 3.0)], "처음 보는 버킷은 기준만 잡는다")

    def test_gemini_speaks_like_the_others(self):
        store = {"hours": {"gemini": hours_history(2.0, 30, start_days_ago=10)}}
        cp.burn_save(store, self.path)
        s = {}
        r = NOW + timedelta(hours=3)
        f = max(1.0, cp.BURN_FLOOR["gemini"])
        rows = lambda pct: [("gemini_group:a", pct, r, None)]
        cp.burn_tick(s, self.logs(), rows(1.0), NOW - timedelta(minutes=30), runtime=rt(), path=self.path)
        got = cp.burn_tick(s, self.logs(), rows(1.0 + max(10.0, 4 * f)), NOW, runtime=rt(), path=self.path)
        self.assertEqual(got, "gemini")
        self.assertGreater(s["hours"]["gemini"][cp.burn_hour(ep(NOW))], 0)


class Words(unittest.TestCase):
    def test_bubble_text_in_four_languages(self):
        keep = cp.L["lang"]
        self.addCleanup(cp.set_lang, keep)
        cp.set_lang("ko")
        self.assertEqual(cp.burn_bubble_text("claude"), "Claude Code 토큰 소비가 평소보다 빨라요")
        self.assertEqual(cp.burn_bubble_text("codex"), "Codex 토큰 소비가 평소보다 빨라요")
        self.assertEqual(cp.burn_bubble_text("gemini"), "Gemini 토큰 소비가 평소보다 빨라요")
        for lang in LANGS:
            cp.set_lang(lang)
            for p in cp.BURN_PROVIDERS:
                text = cp.burn_bubble_text(p)
                self.assertTrue(text.startswith(("Claude Code", "Codex", "Gemini")), (lang, text))
                self.assertFalse(any(ch.isdigit() for ch in text), "숫자를 만들지 않는다")
            for key in ("bubble_fast", "s_usage_bubble", "s_usage_bubble_mult", "s_err_bubble"):
                self.assertTrue(cp.TR[lang].get(key, "").strip(), (lang, key))

    def test_pace_words_are_gone(self):
        for lang in LANGS:
            for key in ("pace_slow", "pace_fast", "s_weekly_pace"):
                self.assertNotIn(key, cp.TR[lang])
        self.assertFalse(hasattr(cp, "pace_segment_marks"))
        for src in (APP, WIN):
            self.assertNotIn("pace_segment_marks", src)


class Bubble(unittest.TestCase):
    def test_generic_bubble(self):
        st = {}
        self.assertIsNone(cp.bubble_segment(st, 100.0))
        cp.bubble_show(st, "hello", 100.0)
        self.assertEqual(cp.BUBBLE_SHOW_SEC, 8.0)
        self.assertEqual(cp.bubble_segment(st, 107.9), ("bubble", "hello"))
        self.assertIsNone(cp.bubble_segment(st, 108.1))
        cp.bubble_show(st, "again", 200.0, sec=3)
        cp.bubble_dismiss(st)
        self.assertIsNone(cp.bubble_segment(st, 200.5), "누르면 바로 닫힌다")

    def test_bubble_runs(self):
        main, sub = cp.roam_summary_runs([("bubble", "hi there")], cp.t)
        self.assertEqual(main, [("hi there", "bubble")])
        self.assertEqual(sub, [])
        self.assertIn("bubble", cp.SUMMARY_COLORS)


class Settings(unittest.TestCase):
    def test_keys(self):
        self.assertIs(cp.RUNTIME.get("usage_bubble"), True)
        self.assertEqual(cp.RUNTIME.get("usage_bubble_mult"), 2.0)
        for k in ("usage_bubble", "usage_bubble_mult"):
            self.assertIn(k, cp.SETTINGS_OWNED_KEYS)
            self.assertIn(k, cp._RUNTIME_CONFIG_KEYS)
        self.assertNotIn("weekly_pace", cp.SETTINGS_OWNED_KEYS)
        self.assertNotIn("weekly_pace", cp.RUNTIME)

    def test_save_plan(self):
        base = {"api_budget": "0", "codex_budget": "0"}
        plan, err = cp.plan_settings_save({}, dict(base, usage_bubble=0, usage_bubble_mult="3"))
        self.assertIsNone(err)
        self.assertIs(plan["updates"]["usage_bubble"], False)
        self.assertEqual(plan["updates"]["usage_bubble_mult"], 3.0)
        for bad in ("1", "0.5", "10.5", "abc", "nan", ""):
            plan, err = cp.plan_settings_save({}, dict(base, usage_bubble=1, usage_bubble_mult=bad))
            self.assertEqual(err, cp.t("s_err_bubble"), bad)

    def test_layout_rows(self):
        names = [row[0] for row in cp.ALERTS_TAB_LAYOUT]
        for n in ("usage_bubble", "usage_bubble_mult_label", "usage_bubble_mult"):
            self.assertIn(n, names)
        self.assertNotIn("weekly_pace", names)

    def test_wiring_on_both(self):
        for src, pre in ((APP, ""), (WIN, "cp.")):
            self.assertIn('t("s_usage_bubble")', src)
            self.assertIn('"usage_bubble_mult"', src)
            self.assertIn(pre + "burn_refresh_step(", src)
            self.assertIn('"usage_burn"', src)       # 워커는 앱이 건 훅으로만 부른다(창 없는 시험은 읽지도 쓰지도 않는다)
            self.assertIn(pre + "bubble_segment(", src)
            self.assertIn(pre + "bubble_dismiss(", src)
            self.assertIn(pre + "burn_bubble_text(", src)


# ── 말풍선 글자가 잘리지 않는다: 진짜 글꼴로 잰다 ─────────────────────────────────────────
def _bubble_texts():
    keep = cp.L["lang"]
    try:
        out = []
        for lang in LANGS:
            cp.set_lang(lang)
            out += [(lang, p, cp.burn_bubble_text(p)) for p in cp.BURN_PROVIDERS]
        return out
    finally:
        cp.set_lang(keep)


def _skip_loudly(test, why):
    sys.stderr.write("\n[test_usage_bubble] SKIP: %s\n" % why)
    test.skipTest(why)


FONT = ROOT / "fonts" / "Pretendard-SemiBold.ttf"


def _register_font_ctypes(path):
    """Pretendard 를 이 프로세스에 등록한다 — CoreText 의 C 함수를 ctypes 로 직접 부른다(CI 의 파이썬에는
    pyobjc 의 CoreText 모듈이 없다). 앱은 번들의 ATSApplicationFontsPath 나 CoreText 모듈로 같은 일을 한다."""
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
        for lang, p, text in _bubble_texts():
            w = NSAttributedString.alloc().initWithString_attributes_(
                text, {NSFontAttributeName: font}).size().width
            if w > room:
                bad.append((lang, p, round(w, 1), room))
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
        bad = [(lang, p, round(fm.horizontalAdvance(text), 1), room)
               for lang, p, text in _bubble_texts() if fm.horizontalAdvance(text) > room]
        self.assertEqual(bad, [], "말풍선 글자가 한 줄 자리를 넘는다")
        del app


# ── 생산 어댑터를 생산 기하로: 말풍선이 떠 있으면 필은 그 한 줄이고, 창에 잘리지 않는다 ──
if sys.platform != "win32":
    try:
        import test_single_gauge_pill_width as sg
    except Exception:          # pragma: no cover — AppKit 없는 곳
        sg = None
else:
    sg = None

if sg is not None:
    def _bubble_content(provider):
        return lambda: {"state": {"oauth": sg.claude_rows(),
                                  "bubble_summary": lambda: ("bubble", cp.burn_bubble_text(provider))}}

    for _p in cp.BURN_PROVIDERS if hasattr(cp, "BURN_PROVIDERS") else ():
        sg.CONTENT["bubble_" + _p] = _bubble_content(_p)

    class BubbleOnThePill(sg._Base):
        def each(self):
            for lang in sg.LOCALES:
                cp.set_lang(lang)
                for p in cp.BURN_PROVIDERS:
                    for scale in sg.ALL_SCALES:
                        yield p, sg.settle(self, lang, scale, ["session", "weekly"], None, "bubble_" + p)

        def test_pill_is_the_bubble_line(self):
            bad = []
            for p, s in self.each():
                lines = [sg.text_of(line) for _pid, line in sg.lines_of(s)]
                if lines != [cp.burn_bubble_text(p)]:
                    bad.append(f"{sg.case_tag(s, p)}: {lines!r}")
            self.assert_none(bad, "말풍선이 떠 있는데 필이 그 한 줄이 아니다:\n  " + "\n  ".join(bad))

        def test_no_overflow_or_clip(self):
            bad = []
            for p, s in self.each():
                bad += self.line_overflows(s, p) + self.window_clips(s, p)
            self.assert_none(bad, "말풍선이 필·창에 잘린다:\n  " + "\n  ".join(bad))


if __name__ == "__main__":
    unittest.main()
