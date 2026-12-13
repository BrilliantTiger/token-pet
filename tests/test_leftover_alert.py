"""TOK-93: 리셋 전 "남는 한도" 알림.

명세: claude-duet/token-pet/specs/02-leftover-before-reset.md (2026-12-13).

  1. 어떤 게이지의 리셋까지 남은 시간이 6 시간 이하이고 사용률이 50 % 이하이면 알린다. 대상은 주간과
     모델별 주간(세션 창은 뺀다). 제공자마다 따로(Claude Code·Codex·Gemini).
  2. 같은 리셋 주기 안에서는 다시 알리지 않는다. 사용률이 50 % 를 넘으면 표시를 거둔다.
  3. 펫이 손을 한 번 흔들고(waving), 필 둘째 줄의 그 리셋 시간을 리셋될 때까지 강조색으로 둔다. 새 숫자는
     만들지 않는다.
  4. 설정: 켜고 끄기, "몇 시간 전", "몇 % 이하".

숫자는 서버 값만 쓴다. 합성 행만 쓰고 실제 ~/.claude·~/.codex·키체인을 읽지 않는다.

경쟁 구현(AGENTS.md §3)과 그것을 가르는 테스트:
  L1 매 회차 흔듦(주기 기억 없음)                     → test_once_per_cycle
  L2 리셋 시각이 몇 초 흔들리면 새 주기로 봄            → test_reset_jitter_is_the_same_cycle
  L3 다음 주기에도 다시 알리지 않음(영구 기억)          → test_next_cycle_alerts_again
  L4 50 % 를 넘어도 강조를 남김                        → test_over_threshold_withdraws
  L5 세션 창도 대상                                     → test_session_windows_are_excluded
  L6 경계를 < 로 씀(6 시간 정각·50 % 정각 제외)         → test_thresholds_are_inclusive
  L7 제공자 하나만 봄                                  → test_each_provider_on_its_own
"""
import copy
import pathlib
import unittest
from datetime import datetime, timedelta, timezone

import claude_pet as cp

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = (ROOT / "claude_pet.py").read_text(encoding="utf-8")
WIN = (ROOT / "windows" / "claude_pet_win.py").read_text(encoding="utf-8")

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc)
# 버킷 표의 window 는 agy 가 실제로 주는 글자 모양("5h", "weekly") — gemini_window_kind 가 읽는 것.
BUCKETS = {"g5": ("5h", True), "gw": ("weekly", True), "c5": ("5h", False), "cw": ("weekly", False)}


def rt(**kw):
    base = copy.deepcopy(cp.RUNTIME)
    base.update({"mode": "sub", "codex_mode": "sub", "show_claude": True, "show_codex": True,
                 "show_gemini": True, "claude_gauges": ["session", "weekly", "model", "credit"],
                 "codex_gauges": ["session", "weekly"], "gemini_gauges": ["session", "weekly", "group"],
                 "leftover_alert": True, "leftover_hours": 6.0, "leftover_pct": 50.0})
    base.update(kw)
    return base


def wk(pct, reset):
    return [(cp.t("weekly"), pct, reset, None)]


def tick(st, oauth=None, codex=None, gemini=None, now=NOW, **kw):
    return cp.leftover_tick(st, oauth, codex, gemini, now=now, runtime=rt(**kw), buckets=BUCKETS)


def marked(st, provider, now=NOW):
    m = cp.leftover_segment_marks(st, provider, now, buckets=BUCKETS)
    return set(m["reset"]) if m else set()


class LeftoverTests(unittest.TestCase):
    def test_alert_waves_and_marks(self):
        st = {}
        self.assertTrue(tick(st, oauth=wk(30.0, NOW + timedelta(hours=5))))
        self.assertEqual(marked(st, "claude"), {cp.t("weekly")})
        m = cp.leftover_segment_marks(st, "claude", NOW, buckets=BUCKETS)
        self.assertEqual(m["label"], set(), "라벨은 그대로 — 남은시간만 강조한다")

    def test_far_from_reset_is_quiet(self):
        st = {}
        self.assertFalse(tick(st, oauth=wk(30.0, NOW + timedelta(days=2))))
        self.assertEqual(marked(st, "claude"), set())

    def test_thresholds_are_inclusive(self):
        for hours, pct, want in ((6.0, 50.0, True), (6.0 + 1 / 3600, 50.0, False),
                                 (6.0, 50.1, False), (0.01, 0.0, True)):
            st = {}
            got = tick(st, oauth=wk(pct, NOW + timedelta(hours=hours)))
            self.assertEqual(got, want, (hours, pct))

    def test_passed_reset_is_quiet(self):
        st = {}
        self.assertFalse(tick(st, oauth=wk(10.0, NOW - timedelta(minutes=1))))

    def test_once_per_cycle(self):
        st = {}
        reset = NOW + timedelta(hours=5)
        self.assertTrue(tick(st, oauth=wk(30.0, reset)))
        self.assertFalse(tick(st, oauth=wk(31.0, reset), now=NOW + timedelta(minutes=1)))
        self.assertEqual(marked(st, "claude", NOW + timedelta(minutes=1)), {cp.t("weekly")},
                         "강조는 리셋될 때까지 남는다")

    def test_reset_jitter_is_the_same_cycle(self):
        st = {}
        self.assertTrue(tick(st, oauth=wk(30.0, NOW + timedelta(hours=5))))
        self.assertFalse(tick(st, oauth=wk(30.0, NOW + timedelta(hours=5, seconds=40)),
                              now=NOW + timedelta(seconds=30)))

    def test_over_threshold_withdraws(self):
        st = {}
        reset = NOW + timedelta(hours=5)
        tick(st, oauth=wk(45.0, reset))
        self.assertFalse(tick(st, oauth=wk(55.0, reset), now=NOW + timedelta(minutes=5)))
        self.assertEqual(marked(st, "claude", NOW + timedelta(minutes=5)), set())
        # 다시 50 % 아래로 와도 같은 주기에서는 흔들지 않는다.
        self.assertFalse(tick(st, oauth=wk(40.0, reset), now=NOW + timedelta(minutes=6)))

    def test_mark_ends_at_reset(self):
        st = {}
        reset = NOW + timedelta(hours=1)
        tick(st, oauth=wk(10.0, reset))
        later = reset + timedelta(seconds=1)
        tick(st, oauth=wk(10.0, reset), now=later)          # 실패한 회차라 옛 행이 남은 경우
        self.assertEqual(marked(st, "claude", later), set())

    def test_next_cycle_alerts_again(self):
        st = {}
        reset = NOW + timedelta(hours=5)
        self.assertTrue(tick(st, oauth=wk(30.0, reset)))
        nxt = NOW + timedelta(days=7)
        self.assertTrue(tick(st, oauth=wk(30.0, reset + timedelta(days=7)), now=nxt))

    def test_missing_round_keeps_the_cycle(self):
        st = {}
        reset = NOW + timedelta(hours=5)
        tick(st, oauth=wk(30.0, reset))
        self.assertFalse(tick(st, oauth=None, now=NOW + timedelta(minutes=1)))
        self.assertFalse(tick(st, oauth=wk(30.0, reset), now=NOW + timedelta(minutes=2)))

    def test_session_windows_are_excluded(self):
        soon = NOW + timedelta(hours=2)
        st = {}
        self.assertFalse(tick(st, oauth=[(cp.t("session"), 10.0, soon, None)],
                              codex=[("codex_session", 10.0, soon, None)],
                              gemini=[("gemini_group:g5", 10.0, soon, None),
                                      ("gemini_group:c5", 10.0, soon, None)]))

    def test_model_codex_and_gemini_weekly_count(self):
        soon = NOW + timedelta(hours=2)
        st = {}
        self.assertTrue(tick(st, oauth=[("Fable", 10.0, soon, None)],
                             codex=[("codex_weekly", 10.0, soon, None)],
                             gemini=[("gemini_group:gw", 10.0, soon, None),
                                     ("gemini_group:cw", 10.0, soon, None)]))
        self.assertEqual(marked(st, "claude"), {"Fable"})
        self.assertEqual(marked(st, "codex"), {cp.t("codex_weekly")})
        self.assertEqual(marked(st, "gemini"), {cp.gemini_row_label("gemini_group:gw", BUCKETS),
                                                cp.gemini_row_label("gemini_group:cw", BUCKETS)})

    def test_each_provider_on_its_own(self):
        soon = NOW + timedelta(hours=2)
        st = {}
        self.assertTrue(tick(st, oauth=wk(10.0, soon)))
        # Claude 는 이미 알렸다 — Codex 가 새로 조건에 들면 그것만으로 다시 흔든다.
        self.assertTrue(tick(st, oauth=wk(10.0, soon), codex=[("codex_weekly", 10.0, soon, None)],
                             now=NOW + timedelta(minutes=1)))

    def test_hidden_or_unchosen_or_api_is_ignored(self):
        soon = NOW + timedelta(hours=2)
        for kw in ({"show_claude": False}, {"claude_gauges": ["session"]}, {"mode": "api"},
                   {"leftover_alert": False}):
            st = {}
            self.assertFalse(tick(st, oauth=wk(10.0, soon), **kw), kw)
            self.assertEqual(marked(st, "claude"), set(), kw)

    def test_settings_values_are_used(self):
        st = {}
        self.assertTrue(tick(st, oauth=wk(70.0, NOW + timedelta(hours=10)),
                             leftover_hours=12.0, leftover_pct=80.0))

    def test_marks_rev_moves_when_marks_change(self):
        st = {}
        tick(st, oauth=wk(30.0, NOW + timedelta(hours=5)))
        rev = st.get("leftover_marks_rev")
        tick(st, oauth=wk(30.0, NOW + timedelta(hours=5)), now=NOW + timedelta(minutes=1))
        self.assertEqual(st.get("leftover_marks_rev"), rev)
        tick(st, oauth=wk(60.0, NOW + timedelta(hours=5)), now=NOW + timedelta(minutes=2))
        self.assertNotEqual(st.get("leftover_marks_rev"), rev)


class SummaryTests(unittest.TestCase):

    def test_marks_from_two_features_combine(self):
        """리셋 강조(TOK-92)와 남는 한도(TOK-93)가 한 구간에 붙으면 둘 다 남는다. Rival: 나중 것이 앞의 것을 덮음."""
        seg = ("exact", [("주간", 40.0, None, None)])
        seg = cp.attach_reset_marks(seg, {"label": {"주간"}, "reset": set()})
        seg = cp.attach_reset_marks(seg, {"label": set(), "reset": {"주간"}})
        self.assertEqual(seg[2]["label"], {"주간"})
        self.assertEqual(seg[2]["reset"], {"주간"})
        self.assertEqual(cp.attach_reset_marks(("exact", []), None), ("exact", []))
    def test_reset_run_is_highlighted_and_nothing_new_is_written(self):
        seg = ("exact", [(cp.t("session"), 30.0, False, "2h 1m"), (cp.t("weekly"), 20.0, False, "5h 0m")])
        plain_main, plain_sub = cp.roam_summary_runs([seg], cp.t)
        main, sub = cp.roam_summary_runs([seg + ({"label": set(), "reset": {cp.t("weekly")}},)], cp.t)
        self.assertEqual([t for t, _ in main], [t for t, _ in plain_main])
        self.assertEqual([t for t, _ in sub], [t for t, _ in plain_sub], "글자는 한 자도 늘지 않는다")
        self.assertIn((f"{cp.t('weekly')} 5h 0m", "sub_hi"), sub)
        self.assertTrue(cp.summary_sub_line(sub))


class SettingsTests(unittest.TestCase):
    def test_defaults_and_keys(self):
        self.assertIs(cp.RUNTIME.get("leftover_alert"), True)
        self.assertEqual(cp.RUNTIME.get("leftover_hours"), 6.0)
        self.assertEqual(cp.RUNTIME.get("leftover_pct"), 50.0)
        for k in ("leftover_alert", "leftover_hours", "leftover_pct"):
            self.assertIn(k, cp.SETTINGS_OWNED_KEYS)
            self.assertIn(k, cp._RUNTIME_CONFIG_KEYS)

    def form(self, **kw):
        f = {"api_budget": "0", "codex_budget": "0"}
        f.update(kw)
        return f

    def test_plan_parses_values(self):
        plan, err = cp.plan_settings_save({}, self.form(leftover_alert=0, leftover_hours="12",
                                                        leftover_pct="30"))
        self.assertIsNone(err)
        self.assertIs(plan["updates"]["leftover_alert"], False)
        self.assertEqual(plan["updates"]["leftover_hours"], 12.0)
        self.assertEqual(plan["updates"]["leftover_pct"], 30.0)

    def test_plan_rejects_bad_values_whole(self):
        for hours, pct in (("0", "50"), ("abc", "50"), ("169", "50"), ("6", "-1"), ("6", "101"),
                           ("6", "nan"), ("inf", "50")):
            plan, err = cp.plan_settings_save({}, self.form(leftover_hours=hours, leftover_pct=pct))
            self.assertIsNone(plan, (hours, pct))
            self.assertEqual(err, cp.t("s_err_leftover"), (hours, pct))

    def test_tr_keys(self):
        for lang in cp.SUPPORTED_LANGS:
            for key in ("s_sec_alerts", "s_leftover_alert", "s_leftover_hours", "s_leftover_pct",
                        "s_err_leftover"):
                self.assertTrue(cp.TR[lang].get(key, "").strip(), (lang, key))

    def test_panel_height_unchanged(self):
        # 높이는 그대로 652(≤ 656). 폭은 셋째 칸(알림)을 위해 1200 — main 의 TOK-95 가 오른쪽 칸 아래를 쓴 뒤.
        self.assertIn("PWID, PHT = 1200, 652", APP)


class WiringTests(unittest.TestCase):
    def test_mac_refresh_waves(self):
        self.assertRegex(APP, r"leftover_tick\(\s*state,")
        self.assertIn("leftover_segment_marks(state,", APP)

    def test_windows_refresh_waves(self):
        self.assertIn("cp.leftover_tick(", WIN)
        self.assertIn("cp.leftover_segment_marks(st,", WIN)

    def test_settings_widgets_on_both(self):
        for src in (APP, WIN):
            for key in ("s_leftover_alert", "s_leftover_hours", "s_leftover_pct"):
                self.assertIn(f't("{key}")', src)
            for key in ('"leftover_alert":', '"leftover_hours":', '"leftover_pct":'):
                self.assertIn(key, src)


if __name__ == "__main__":
    unittest.main()
