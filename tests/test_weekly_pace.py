"""TOK-94: 주간 한도 페이스 — "여유 · 보통 · 빠름" 을 단어로만.

명세: claude-duet/token-pet/specs/03-weekly-pace.md (2026-12-13).

  1. 주간 게이지의 사용률 u(%)와 리셋 시각 r 로 e = 1 − (r − 지금) ÷ 7일, p = u ÷ (e × 100).
  2. p < 0.9 "여유", 0.9 ≤ p ≤ 1.2 "보통", p > 1.2 "빠름".
  3. 필 둘째 줄의 주간 리셋 시간 뒤에 단어 하나: "리셋 세션 3h 42m · 주간 4d 2h · 빠름". "보통"은 적지 않는다.
  4. 색 규칙(50 % 노랑, 85 % 빨강)과 펫 표정은 그대로 — 단어로만 보인다.
  5. 주기가 시작된 지 하루가 안 됐거나 사용률이 10 % 미만이면 적지 않는다.
  6. 기본은 주간 하나만(모델별 주간에는 붙이지 않는다). 7. 설정에서 끈다.

"숫자는 서버 값만" — 새 숫자(고갈 시각, 토큰 수)를 화면에 내지 않는다. 늘어나는 것은 단어 하나다.
필이 길어져도 잘리지 않는지(게이지 하나일 때 포함)는 생산 roam_summary_text 를 생산 기하로 돌려서 본다
(tests/test_single_gauge_pill_width.py 의 같은 장치).

경쟁 구현(AGENTS.md §3):
  P1 e 를 '남은 비율'로 뒤집음(e = (r − 지금) ÷ 7일)   → test_fast_early_in_the_week (뒤집으면 여유)
  P2 경계를 < / > 대신 ≤ / ≥ 로                       → test_boundaries
  P3 조용한 구간 없음                                  → test_quiet_first_day_and_low_usage
  P4 "보통"도 적음                                     → test_normal_is_not_written
  P5 단어가 라벨 색을 바꿈                             → test_colours_unchanged
  P6 모델별 주간에도 붙임                              → test_only_weekly_gets_the_word
"""
import copy
import pathlib
import unittest
from datetime import datetime, timedelta, timezone

import claude_pet as cp
import test_single_gauge_pill_width as sg

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = (ROOT / "claude_pet.py").read_text(encoding="utf-8")
WIN = (ROOT / "windows" / "claude_pet_win.py").read_text(encoding="utf-8")

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc)
DAY = timedelta(days=1)


def pace(pct, remaining, now=NOW):
    return cp.weekly_pace(pct, now + remaining, now)


class PaceTests(unittest.TestCase):
    def test_pace_combines_with_reset_marks(self):
        """리셋 강조(TOK-92)가 붙은 구간에 페이스가 더해져도 둘 다 남는다. Rival: 나중 것이 앞의 것을 덮음."""
        seg = ("exact", [("주간", 80.0, None, None)])
        seg = cp.attach_reset_marks(seg, {"label": {"주간"}, "reset": set()})
        seg = cp.attach_reset_marks(seg, {"label": set(), "reset": set(), "pace": {"주간": "빠름"}})
        self.assertEqual(seg[2]["label"], {"주간"})
        self.assertEqual(seg[2]["pace"], {"주간": "빠름"})

    def test_fast_early_in_the_week(self):
        # 리셋까지 5일 → 지난 비율 2/7. 40 % 면 p = 40 / 28.57 = 1.40 → 빠름 (뒤집은 e 면 0.56 → 여유).
        self.assertEqual(pace(40.0, 5 * DAY), "fast")

    def test_slow_late_in_the_week(self):
        # 리셋까지 1일 → 지난 비율 6/7. 50 % 면 p = 0.583 → 여유.
        self.assertEqual(pace(50.0, 1 * DAY), "slow")

    def test_boundaries(self):
        half = timedelta(days=3.5)          # e = 0.5 → p = u / 50
        self.assertEqual(pace(44.9, half), "slow")
        self.assertEqual(pace(45.0, half), "normal")     # p = 0.9
        self.assertEqual(pace(60.0, half), "normal")     # p = 1.2
        self.assertEqual(pace(60.1, half), "fast")

    def test_quiet_first_day_and_low_usage(self):
        self.assertIsNone(pace(90.0, 6 * DAY + timedelta(hours=1)))     # 시작한 지 23시간
        self.assertEqual(pace(90.0, 6 * DAY - timedelta(minutes=1)), "fast")   # 하루 하고 1분
        self.assertIsNone(pace(9.9, timedelta(days=3.5)))
        # 정확히 하루 지났고 10 % → 조용한 구간이 아니다. e = 1/7, p = 10 / 14.29 = 0.70 → 여유.
        self.assertEqual(pace(10.0, timedelta(days=6)), "slow")
    def test_out_of_cycle_is_none(self):
        self.assertIsNone(pace(50.0, -timedelta(minutes=1)))            # 리셋이 지났다
        self.assertIsNone(pace(50.0, 7 * DAY + timedelta(hours=1)))     # 7일보다 멀다
        self.assertIsNone(cp.weekly_pace(50.0, None, NOW))
        self.assertIsNone(cp.weekly_pace(float("nan"), NOW + DAY, NOW))


class SegmentTests(unittest.TestCase):
    def rt(self, **kw):
        base = copy.deepcopy(cp.RUNTIME)
        base.update({"mode": "sub", "codex_mode": "sub", "show_claude": True, "show_codex": True,
                     "show_gemini": True, "claude_gauges": ["session", "weekly", "model"],
                     "codex_gauges": ["session", "weekly"],
                     "gemini_gauges": ["session", "weekly", "group"], "weekly_pace": True})
        base.update(kw)
        return base

    def claude(self, weekly_pct, model_pct=90.0):
        return [(cp.t("session"), 10.0, NOW + timedelta(hours=2), None),
                (cp.t("weekly"), weekly_pct, NOW + 5 * DAY, None),
                ("Fable", model_pct, NOW + 5 * DAY, None)]

    def test_only_weekly_gets_the_word(self):
        m = cp.pace_segment_marks(self.claude(40.0), None, None, "claude", NOW, runtime=self.rt())
        self.assertEqual(m["pace"], {cp.t("weekly"): cp.t("pace_fast")})
        self.assertEqual((m["label"], m["reset"]), (set(), set()))

    def test_normal_is_not_written(self):
        # 리셋까지 5일, 30 % → p = 1.05 보통.
        self.assertIsNone(cp.pace_segment_marks(self.claude(30.0), None, None, "claude", NOW,
                                                runtime=self.rt()))

    def test_off_hidden_or_api(self):
        for kw in ({"weekly_pace": False}, {"show_claude": False}, {"mode": "api"},
                   {"claude_gauges": ["session", "model"]}):
            self.assertIsNone(cp.pace_segment_marks(self.claude(40.0), None, None, "claude", NOW,
                                                    runtime=self.rt(**kw)), kw)

    def test_codex_and_gemini_weekly(self):
        codex = [("codex_session", 5.0, NOW + timedelta(hours=1), None),
                 ("codex_weekly", 80.0, NOW + 1 * DAY, None)]
        m = cp.pace_segment_marks(None, codex, None, "codex", NOW, runtime=self.rt())
        self.assertIsNone(m, "6/7 지났고 80 % → p = 0.93 보통")
        codex[1] = ("codex_weekly", 15.0, NOW + 1 * DAY, None)
        m = cp.pace_segment_marks(None, codex, None, "codex", NOW, runtime=self.rt())
        self.assertEqual(m["pace"], {cp.t("codex_weekly"): cp.t("pace_slow")})
        buckets = {"gw": ("weekly", True), "cw": ("weekly", False)}
        gem = [("gemini_group:gw", 40.0, NOW + 5 * DAY, None),
               ("gemini_group:cw", 40.0, NOW + 5 * DAY, None)]
        m = cp.pace_segment_marks(None, None, gem, "gemini", NOW, runtime=self.rt(), buckets=buckets)
        self.assertEqual(m["pace"], {cp.gemini_row_label("gemini_group:gw", buckets): cp.t("pace_fast")},
                         "Gemini 묶음의 주간 하나만 — 다른 묶음(Claude·GPT)은 붙이지 않는다")

    def runs(self, marks):
        seg = ("exact", [(cp.t("session"), 10.0, False, "2h 0m"), (cp.t("weekly"), 40.0, False, "5d 0h")])
        if marks is not None:
            seg = seg + (marks,)
        return cp.roam_summary_runs([seg], cp.t)

    def test_word_follows_the_weekly_reset(self):
        main, sub = self.runs({"label": set(), "reset": set(), "pace": {cp.t("weekly"): cp.t("pace_fast")}})
        text = "".join(x for x, _ in sub)
        self.assertTrue(text.endswith(f"{cp.t('weekly')} 5d 0h{cp.SUMMARY_SEP}{cp.t('pace_fast')}"), text)
        self.assertTrue(cp.summary_sub_line(sub), "단어도 리셋 줄의 글꼴·색(sub)이다")

    def test_colours_unchanged(self):
        plain_main, plain_sub = self.runs(None)
        main, sub = self.runs({"label": set(), "reset": set(), "pace": {cp.t("weekly"): cp.t("pace_fast")}})
        self.assertEqual(main, plain_main)
        self.assertEqual(sub[:len(plain_sub)], plain_sub)
        self.assertTrue(all(k == "sub" for _t, k in sub[len(plain_sub):]))

    def test_words_in_every_language(self):
        for lang in cp.SUPPORTED_LANGS:
            for key in ("pace_slow", "pace_fast", "s_weekly_pace", "s_sec_alerts"):
                v = cp.TR[lang].get(key, "")
                self.assertTrue(v.strip(), (lang, key))
            for key in ("pace_slow", "pace_fast"):
                self.assertFalse(any(ch.isdigit() for ch in cp.TR[lang][key]), "숫자를 만들지 않는다")
        self.assertEqual(cp.TR["ko"]["pace_slow"], "여유")
        self.assertEqual(cp.TR["ko"]["pace_fast"], "빠름")


class SettingsTests(unittest.TestCase):
    def test_default_and_keys(self):
        self.assertIs(cp.RUNTIME.get("weekly_pace"), True)
        self.assertIn("weekly_pace", cp.SETTINGS_OWNED_KEYS)
        self.assertIn("weekly_pace", cp._RUNTIME_CONFIG_KEYS)
        plan, err = cp.plan_settings_save({}, {"weekly_pace": 0, "api_budget": "0", "codex_budget": "0"})
        self.assertIsNone(err)
        self.assertIs(plan["updates"]["weekly_pace"], False)

    def test_panel_height_unchanged(self):
        # 높이는 그대로 652(≤ 656). 폭은 셋째 칸(알림)을 위해 1200 — main 의 TOK-95 가 오른쪽 칸 아래를 쓴 뒤.
        self.assertIn("PWID, PHT = 1200, 652", APP)

    def test_wiring_on_both(self):
        self.assertIn("pace_segment_marks(", APP)
        self.assertIn("cp.pace_segment_marks(", WIN)
        for src in (APP, WIN):
            self.assertIn('t("s_weekly_pace")', src)
            self.assertIn('"weekly_pace":', src)


# ── 필이 길어져도 잘리지 않는다 — 생산 어댑터를 생산 기하로(test_single_gauge_pill_width 의 장치) ──
def _pace_rows(weekly_pct):
    t = cp.t
    return [(t("session"), 42.0, sg.SESSION_RESET, None),
            (t("weekly"), weekly_pct, sg.WEEKLY_RESET, None),
            ("Fable", 12.0, sg.WEEKLY_RESET, None)]


# sg.NOW 기준 주간 리셋은 3d 10h 30m 뒤 → 지난 비율 e = 85.5 / 168. 34 % → p 0.67 여유, 80 % → p 1.57 빠름.
# 장치의 기본 runtime 은 페이스를 끈다(그 파일의 기존 줄을 지키려고) — 여기서는 켠다.
sg.CONTENT["pace_slow"] = lambda: {"state": {"oauth": _pace_rows(34.0)}, "runtime": {"weekly_pace": True}}
sg.CONTENT["pace_fast"] = lambda: {"state": {"oauth": _pace_rows(80.0)}, "runtime": {"weekly_pace": True}}

PACE_SHAPES = [
    # (이름, Claude 게이지, Codex 게이지, 내용, 붙을 단어 키)
    ("weekly only, fast", ["weekly"], None, "pace_fast", "pace_fast"),
    ("weekly only, slow", ["weekly"], None, "pace_slow", "pace_slow"),
    ("three gauges, fast", ["session", "weekly", "model"], None, "pace_fast", "pace_fast"),
    ("three gauges + codex two rows, slow", ["session", "weekly", "model"], ["session", "weekly"],
     "pace_slow", "pace_slow"),
]


class PacedPillIsNotClippedTests(sg._Base):
    def each(self):
        for lang in sg.LOCALES:
            cp.set_lang(lang)
            for name, cg, xg, content, word in PACE_SHAPES:
                for scale in sg.ALL_SCALES:
                    yield name, word, sg.settle(self, lang, scale, cg, xg, content)

    def test_word_is_on_the_pill(self):
        missing = []
        for name, word, s in self.each():
            text = "\n".join(sg.text_of(line) for _pid, line in sg.lines_of(s))
            if cp.t(word) not in text:
                missing.append(f"{sg.case_tag(s, name)}: {cp.t(word)!r} 없음 — {text!r}")
        self.assert_none(missing, "페이스 단어가 필에 없다:\n  " + "\n  ".join(missing))

    def test_single_gauge_stays_one_line_with_the_word(self):
        problems = []
        for name, word, s in self.each():
            if not name.startswith("weekly only"):
                continue
            lines = sg.lines_of(s)
            want = (f"{cp.t('weekly')} {80 if word == 'pace_fast' else 34}%{cp.SUMMARY_SEP}3d 10h"
                    f"{cp.SUMMARY_SEP}{cp.t(word)}")
            if len(lines) != 1 or sg.text_of(lines[0][1]) != want:
                problems.append(f"{sg.case_tag(s, name)}: {[sg.text_of(l) for _p, l in lines]!r} != {want!r}")
        self.assert_none(problems, "게이지 하나짜리 줄이 한 줄이 아니거나 내용이 다르다:\n  "
                         + "\n  ".join(problems))

    def test_no_line_overflows_its_pill(self):
        problems = []
        for name, _word, s in self.each():
            problems += self.line_overflows(s, name)
        self.assert_none(problems, "페이스 단어가 붙은 줄이 필 글자 자리를 넘는다:\n  " + "\n  ".join(problems))

    def test_nothing_is_clipped_by_the_window(self):
        problems = []
        for name, _word, s in self.each():
            problems += self.window_clips(s, name)
        self.assert_none(problems, "페이스 단어가 붙은 필이 창에 잘린다:\n  " + "\n  ".join(problems))


if __name__ == "__main__":
    unittest.main()
