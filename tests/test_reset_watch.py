"""TOK-92: 깜짝 리셋 감지를 주간·모델별 주간·Gemini 게이지까지 넓히고, 리셋 시각이 바뀌면 표시한다.

명세: claude-duet/token-pet/specs/01-surprise-reset-weekly.md (2026-12-13).

  1. 보이는 게이지마다 직전 값과 이번 값을 견준다. 주간·모델별 주간·Gemini 의 세션과 주간에서
     직전 > 5 % 이고 이번 < 1 % 이면 리셋이다. Claude·Codex 의 세션은 지금의 session_reset_jump 그대로다.
  2. 직전에 받은 그 게이지의 리셋 시각보다 10 분 넘게 일찍이면 "깜짝", 아니면 "예정".
  3. 예정 → 점프 한 번. 깜짝 → 점프 두 번 + 그 게이지 라벨을 몇 분 강조. 여러 게이지가 한꺼번에
     다시 차면 점프는 한 묶음.
  4. 리셋 시각이 직전과 1 시간 넘게 달라지면 둘째 줄의 그 시간을 몇 분 강조(사용률과 무관).
  5. 설정 "주간·모델별 리셋에도 반응"으로 끈다. 세션 점프는 그대로다.
  6. 실패한 회차(행이 오지 않은 회차)는 비교에서 건너뛴다 — 다음에 온 값은 마지막으로 받은 값과 견준다.

숫자는 서버 값만 쓴다. 테스트는 합성 행만 쓰고 실제 ~/.claude·~/.codex·키체인을 읽지 않는다.

경쟁 구현(AGENTS.md §3)과 그것을 가르는 테스트:
  W1 세션만 보는 지금 코드                     → test_weekly_drop_is_a_reset
  W2 "직전 회차"를 행이 없던 회차로 덮어씀        → test_missing_round_is_skipped
  W3 깜짝/예정을 '이번' 리셋 시각으로 가름          → test_surprise_uses_previous_reset_time
  W4 지난 리셋 시각을 넘긴 자연 갱신도 '바뀜'으로 봄 → test_natural_rollover_is_not_a_move
  W5 게이지마다 점프(묶지 않음)                  → test_batch_jumps_once
  W6 숨긴 게이지·크레딧도 봄                     → test_readings_only_visible_gauges
  W7 설정을 끄면 기억도 멈춤(켜는 순간 낡은 값과 비교) → test_react_off_still_remembers
"""
import ast
import copy
import pathlib
import unittest
from datetime import datetime, timedelta, timezone

import claude_pet as cp

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = (ROOT / "claude_pet.py").read_text(encoding="utf-8")
WIN = (ROOT / "windows" / "claude_pet_win.py").read_text(encoding="utf-8")

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc)


def rt(**kw):
    base = copy.deepcopy(cp.RUNTIME)
    base.update({"mode": "sub", "codex_mode": "sub", "show_claude": True, "show_codex": True,
                 "show_gemini": True, "claude_gauges": ["session", "weekly", "model", "credit"],
                 "codex_gauges": ["session", "weekly"], "gemini_gauges": ["session", "weekly", "group"],
                 "reset_react": True})
    base.update(kw)
    return base


def claude_rows(session=None, weekly=None, model=None, credit=None):
    """Claude 서버 행 (label, pct, reset_dt, reset_text). label 은 파서가 번역해 둔 글자다."""
    out = []
    if session is not None:
        out.append((cp.t("session"), session[0], session[1], None))
    if weekly is not None:
        out.append((cp.t("weekly"), weekly[0], weekly[1], None))
    if model is not None:
        out.append(("Fable", model[0], model[1], None))
    if credit is not None:
        out.append((cp.t("credit"), credit, None, None))
    return out


def codex_rows(session=None, weekly=None):
    out = []
    if session is not None:
        out.append(("codex_session", session[0], session[1], None))
    if weekly is not None:
        out.append(("codex_weekly", weekly[0], weekly[1], None))
    return out


def watch(memory, readings, now=NOW, react=True):
    return cp.reset_watch(memory, readings, now, react=react)


def wk(pct, reset):
    return {("claude", cp.t("weekly")): (pct, reset, False)}


class ResetWatchTests(unittest.TestCase):
    def test_weekly_drop_is_a_reset(self):
        mem, ev = watch({}, wk(80.0, NOW + timedelta(days=3)))
        self.assertEqual(ev["resets"], {})
        mem, ev = watch(mem, wk(0.0, NOW + timedelta(days=7)))
        self.assertEqual(ev["resets"], {("claude", cp.t("weekly")): "surprise"})

    def test_thresholds_are_strict(self):
        # 직전 5 % 는 '5 초과'가 아니다, 이번 1 % 는 '1 미만'이 아니다.
        for before, after, want in ((5.0, 0.0, False), (5.1, 0.0, True), (80.0, 1.0, False),
                                    (80.0, 0.9, True)):
            mem, _ = watch({}, wk(before, NOW + timedelta(days=3)))
            _, ev = watch(mem, wk(after, NOW + timedelta(days=7)))
            self.assertEqual(bool(ev["resets"]), want, (before, after))

    def test_surprise_uses_previous_reset_time(self):
        key = ("claude", cp.t("weekly"))
        # 직전 리셋 시각이 11분 뒤 → 깜짝, 9분 뒤 → 예정, 이미 지남 → 예정.
        for prev_reset, want in ((NOW + timedelta(minutes=11), "surprise"),
                                 (NOW + timedelta(minutes=9), "scheduled"),
                                 (NOW - timedelta(minutes=1), "scheduled")):
            mem, _ = watch({}, wk(60.0, prev_reset))
            # 이번 리셋 시각은 언제나 7일 뒤 — 이것으로 가르면 셋이 같아진다(W3).
            _, ev = watch(mem, wk(0.0, NOW + timedelta(days=7)))
            self.assertEqual(ev["resets"], {key: want}, prev_reset)

    def test_unknown_previous_reset_is_scheduled(self):
        mem, _ = watch({}, wk(60.0, None))
        _, ev = watch(mem, wk(0.0, None))
        self.assertEqual(ev["resets"], {("claude", cp.t("weekly")): "scheduled"})

    def test_session_rows_are_not_reset_events(self):
        key = ("claude", cp.t("session"))
        mem, _ = watch({}, {key: (90.0, NOW + timedelta(hours=3), True)})
        _, ev = watch(mem, {key: (0.0, NOW + timedelta(hours=5), True)})
        self.assertEqual(ev["resets"], {})

    def test_missing_round_is_skipped(self):
        mem, _ = watch({}, wk(80.0, NOW + timedelta(days=3)))
        mem, ev = watch(mem, {})                       # 실패한 회차 — 행이 오지 않았다
        self.assertEqual(ev["resets"], {})
        _, ev = watch(mem, wk(0.0, NOW + timedelta(days=7)))
        self.assertEqual(ev["resets"], {("claude", cp.t("weekly")): "surprise"})

    def test_reset_time_move(self):
        key = ("claude", cp.t("weekly"))
        base = NOW + timedelta(days=2)
        for shift, want in ((timedelta(hours=2), True), (timedelta(hours=-2), True),
                            (timedelta(minutes=59), False), (timedelta(0), False)):
            mem, _ = watch({}, wk(40.0, base))
            _, ev = watch(mem, wk(40.0, base + shift))
            self.assertEqual(key in ev["moved"], want, shift)

    def test_natural_rollover_is_not_a_move(self):
        key = ("claude", cp.t("weekly"))
        mem, _ = watch({}, wk(40.0, NOW - timedelta(minutes=2)))     # 지난 리셋 시각은 이미 지났다
        _, ev = watch(mem, wk(0.0, NOW + timedelta(days=7)))
        self.assertNotIn(key, ev["moved"])
        self.assertEqual(ev["resets"], {key: "scheduled"})

    def test_session_move_counts(self):
        key = ("codex", "codex_session")
        mem, _ = watch({}, {key: (30.0, NOW + timedelta(hours=3), True)})
        _, ev = watch(mem, {key: (30.0, NOW + timedelta(hours=1), True)})
        self.assertIn(key, ev["moved"])

    def test_react_off_still_remembers(self):
        mem, _ = watch({}, wk(80.0, NOW + timedelta(days=3)), react=False)
        mem, ev = watch(mem, wk(0.0, NOW + timedelta(days=7)), react=False)
        self.assertEqual((ev["resets"], set(ev["moved"])), ({}, set()))
        # 켠 뒤의 첫 비교는 꺼져 있던 동안의 마지막 값(0 %)과 한다 — 80 % 와 하면 거짓 리셋이다.
        _, ev = watch(mem, wk(0.0, NOW + timedelta(days=7)))
        self.assertEqual(ev["resets"], {})

    def test_input_memory_is_not_mutated(self):
        mem0 = {}
        watch(mem0, wk(80.0, NOW))
        self.assertEqual(mem0, {})


class JumpCountTests(unittest.TestCase):
    def ev(self, resets=None):
        return {"resets": dict(resets or {}), "moved": set()}

    def test_counts(self):
        a, b = ("claude", "W"), ("codex", "codex_weekly")
        self.assertEqual(cp.reset_jump_count(False, self.ev()), 0)
        self.assertEqual(cp.reset_jump_count(True, self.ev()), 1)
        self.assertEqual(cp.reset_jump_count(False, self.ev({a: "scheduled"})), 1)
        self.assertEqual(cp.reset_jump_count(False, self.ev({a: "surprise"})), 2)

    def test_batch_jumps_once(self):
        a, b, c = ("claude", "W"), ("codex", "codex_weekly"), ("gemini", "gemini_group:x")
        self.assertEqual(cp.reset_jump_count(True, self.ev({a: "scheduled", b: "scheduled",
                                                             c: "scheduled"})), 1)
        self.assertEqual(cp.reset_jump_count(True, self.ev({a: "surprise", b: "scheduled",
                                                             c: "surprise"})), 2)


class ReadingsTests(unittest.TestCase):
    def test_readings_only_visible_gauges(self):
        r = rt(claude_gauges=["session", "weekly", "credit"])
        rd = cp.reset_watch_readings(
            claude_rows(session=(10.0, NOW), weekly=(20.0, NOW), model=(30.0, NOW), credit=40.0),
            codex_rows(session=(1.0, NOW), weekly=(2.0, NOW)), None, runtime=r)
        self.assertEqual(set(rd), {("claude", cp.t("session")), ("claude", cp.t("weekly")),
                                   ("codex", "codex_session"), ("codex", "codex_weekly")})
        self.assertTrue(rd[("claude", cp.t("session"))][2])
        self.assertFalse(rd[("claude", cp.t("weekly"))][2])
        self.assertTrue(rd[("codex", "codex_session")][2])
        self.assertFalse(rd[("codex", "codex_weekly")][2])
        self.assertEqual(rd[("claude", cp.t("weekly"))][:2], (20.0, NOW))

    def test_model_row_is_watched(self):
        rd = cp.reset_watch_readings(claude_rows(model=(30.0, NOW)), None, None, runtime=rt())
        self.assertEqual(rd, {("claude", "Fable"): (30.0, NOW, False)})

    def test_hidden_and_api_mode_providers_are_not_read(self):
        rows_c = claude_rows(weekly=(20.0, NOW))
        rows_x = codex_rows(weekly=(2.0, NOW))
        self.assertEqual(cp.reset_watch_readings(rows_c, rows_x, None,
                                                 runtime=rt(show_claude=False, codex_mode="api")), {})
        self.assertEqual(cp.reset_watch_readings(rows_c, rows_x, None,
                                                 runtime=rt(mode="api", codex_gauges=["session"])), {})

    def test_gemini_rows_all_count(self):
        buckets = {"g5": ("18000s", True), "gw": ("604800s", True), "cw": ("604800s", False)}
        rows = [("gemini_group:g5", 10.0, NOW, None), ("gemini_group:gw", 20.0, NOW, None),
                ("gemini_group:cw", 30.0, NOW, None)]
        rd = cp.reset_watch_readings(None, None, rows, runtime=rt(), buckets=buckets)
        self.assertEqual(set(rd), {("gemini", "gemini_group:g5"), ("gemini", "gemini_group:gw"),
                                   ("gemini", "gemini_group:cw")})
        self.assertFalse(any(v[2] for v in rd.values()), "Gemini 세션도 이 감지가 맡는다")

    def test_bad_values_are_skipped(self):
        rows = [(cp.t("weekly"), "x", NOW, None), ("Fable", float("nan"), NOW, None)]
        self.assertEqual(cp.reset_watch_readings(rows, None, None, runtime=rt()), {})

    def test_text_only_reset_is_none(self):
        rows = [(cp.t("weekly"), 20.0, None, "3d 2h")]
        rd = cp.reset_watch_readings(rows, None, None, runtime=rt())
        self.assertEqual(rd[("claude", cp.t("weekly"))], (20.0, None, False))


class TickTests(unittest.TestCase):
    """reset_watch_tick — 두 플랫폼이 부르는 한 자리. 기억·강조·점프 수를 state 에 남긴다."""

    def test_surprise_marks_label_and_double_jump(self):
        st = {}
        r = rt()
        self.assertEqual(cp.reset_watch_tick(st, claude_rows(weekly=(70.0, NOW + timedelta(days=2))),
                                             None, None, False, now=NOW, runtime=r), 0)
        n = cp.reset_watch_tick(st, claude_rows(weekly=(0.0, NOW + timedelta(days=7))), None, None,
                                False, now=NOW + timedelta(seconds=30), runtime=r)
        self.assertEqual(n, 2)
        marks = cp.reset_segment_marks(st, "claude", NOW + timedelta(minutes=1))
        self.assertEqual(marks["label"], {cp.t("weekly")})
        self.assertEqual(marks["reset"], {cp.t("weekly")}, "깜짝 리셋은 리셋 시각도 바꾼다")
        # 강조는 몇 분 뒤 사라진다.
        later = NOW + timedelta(seconds=30 + cp.RESET_MARK_SEC + 1)
        self.assertIsNone(cp.reset_segment_marks(st, "claude", later))

    def test_session_jump_alone_is_one(self):
        st = {}
        self.assertEqual(cp.reset_watch_tick(st, None, None, None, True, now=NOW, runtime=rt()), 1)

    def test_react_off_keeps_session_jump_only(self):
        st = {}
        r = rt(reset_react=False)
        cp.reset_watch_tick(st, claude_rows(weekly=(70.0, NOW + timedelta(days=2))), None, None,
                            False, now=NOW, runtime=r)
        n = cp.reset_watch_tick(st, claude_rows(weekly=(0.0, NOW + timedelta(days=7))), None, None,
                                True, now=NOW, runtime=r)
        self.assertEqual(n, 1)
        self.assertIsNone(cp.reset_segment_marks(st, "claude", NOW))

    def test_moved_marks_reset_only(self):
        st = {}
        r = rt()
        cp.reset_watch_tick(st, None, codex_rows(weekly=(40.0, NOW + timedelta(days=3))), None,
                            False, now=NOW, runtime=r)
        n = cp.reset_watch_tick(st, None, codex_rows(weekly=(40.0, NOW + timedelta(days=5))), None,
                                False, now=NOW, runtime=r)
        self.assertEqual(n, 0)
        m = cp.reset_segment_marks(st, "codex", NOW)
        self.assertEqual(m["label"], set())
        self.assertEqual(m["reset"], {cp.t("codex_weekly")}, "Codex 는 화면 라벨(t(label))로 짝짓는다")


class SummaryMarkTests(unittest.TestCase):
    def seg(self):
        return ("exact", [(cp.t("session"), 30.0, False, "2h 1m"), (cp.t("weekly"), 0.0, False, "6d 23h")])

    def test_no_marks_unchanged(self):
        kind, payload = self.seg()
        self.assertEqual(cp.roam_summary_runs([(kind, payload)], cp.t),
                         cp.roam_summary_runs([(kind, payload, None)], cp.t))

    def test_label_and_reset_marks(self):
        kind, payload = self.seg()
        marks = {"label": {cp.t("weekly")}, "reset": {cp.t("weekly")}}
        main, sub = cp.roam_summary_runs([(kind, payload, marks)], cp.t)
        kinds = dict((txt, k) for txt, k in main)
        self.assertEqual(kinds[cp.t("weekly")], "accent")
        self.assertEqual(kinds[cp.t("session")], "value")
        self.assertIn((f"{cp.t('weekly')} 6d 23h", "sub_hi"), sub)
        self.assertIn((f"{cp.t('session')} 2h 1m", "sub"), sub)
        self.assertIn("accent", cp.SUMMARY_COLORS)
        self.assertIn("sub_hi", cp.SUMMARY_COLORS)
        self.assertNotEqual(cp.SUMMARY_COLORS["sub_hi"], cp.SUMMARY_COLORS["sub"])

    def test_spike_wins_over_accent(self):
        payload = [(cp.t("session"), 30.0, True, "2h 1m")]
        main, _ = cp.roam_summary_runs([("exact", payload, {"label": {cp.t("session")}, "reset": set()})], cp.t)
        self.assertEqual(main[0][1], "bad")

    def test_highlighted_reset_line_is_still_a_reset_line(self):
        # 강조된 리셋 run 이 섞여도 그 줄은 '리셋 줄'(작은 글꼴)이다.
        line = [("reset ", "sub"), ("Weekly 6d", "sub_hi"), (cp.SUMMARY_SEP, "sub"), ("Session 2h", "sub")]
        self.assertTrue(cp.summary_sub_line(line))
        self.assertFalse(cp.summary_sub_line([("Weekly", "value"), ("6d", "sub_hi")]))
        lines = cp._summary_fold_runs([("Weekly 6d", "sub_hi"), (cp.SUMMARY_SEP, "sub"), ("Session 2h", "sub")],
                                      1e9, len)
        self.assertTrue(all(cp.summary_sub_line(l) for l in lines))

    def test_single_gauge_inline_keeps_highlight(self):
        groups = [("claude", [("exact", [(cp.t("weekly"), 0.0, False, "6d 23h")],
                               {"label": set(), "reset": {cp.t("weekly")}})])]
        (_pid, lines), = cp.summary_lines(groups, len, 1e9)
        self.assertEqual(len(lines), 1)
        self.assertIn(("6d 23h", "sub_hi"), lines[0])

    def test_gauge_count_reads_three_tuples(self):
        segs = [("exact", [("a", 1.0, False, None)], {"label": set(), "reset": set()})]
        self.assertEqual(cp._summary_gauge_count(segs), 1)
        self.assertEqual(cp._summary_only_gauge_label(segs), "a")


class SettingsTests(unittest.TestCase):
    def test_default_on_and_owned(self):
        self.assertIs(cp.RUNTIME.get("reset_react"), True)
        self.assertIn("reset_react", cp.SETTINGS_OWNED_KEYS)
        self.assertIn("reset_react", cp._RUNTIME_CONFIG_KEYS)

    def test_plan_carries_bool(self):
        plan, err = cp.plan_settings_save({}, {"reset_react": 0, "api_budget": "0", "codex_budget": "0"})
        self.assertIsNone(err)
        self.assertIs(plan["updates"]["reset_react"], False)

    def test_tr_keys_in_every_language(self):
        for lang in cp.SUPPORTED_LANGS:
            for key in ("s_sec_alerts", "s_reset_react"):
                self.assertIn(key, cp.TR[lang], (lang, key))
                self.assertTrue(cp.TR[lang][key].strip())
        self.assertNotIn("5", cp.TR["ko"]["s_reset_react"], "'5시간'이라고 부르지 않는다")

    def test_panel_height_unchanged(self):
        # 높이는 그대로 652(≤ 656). 폭은 셋째 칸(알림)을 위해 1200 — main 의 TOK-95 가 오른쪽 칸 아래를 쓴 뒤.
        self.assertIn("PWID, PHT = 1200, 652", APP)


class WiringTests(unittest.TestCase):
    """창 없이 소스에서 연결을 확인한다(AST·글자). 두 플랫폼이 같은 코어 함수를 부른다."""

    def test_mac_refresh_calls_tick_and_keeps_session_jump(self):
        self.assertIn("session_reset_jump(prev_oauth, oauth, prev_codex, codex)", APP)
        self.assertRegex(APP, r"reset_watch_tick\(\s*state,")
        self.assertIn('state["jump_more"]', APP)

    def test_windows_apply_calls_tick(self):
        self.assertIn("cp.session_reset_jump(", WIN)
        self.assertIn("cp.reset_watch_tick(", WIN)
        self.assertIn('st["jump_more"]', WIN)

    def test_settings_widgets_on_both(self):
        for src in (APP, WIN):
            self.assertIn('t("s_reset_react")', src)
            self.assertIn('"reset_react":', src)

    def test_draw_uses_sub_line_helper(self):
        # 리셋 줄 판정을 한 함수로 — 강조된 리셋 run 이 섞여도 작은 글꼴로 그린다.
        for src in (APP, WIN):
            self.assertNotRegex(src, r'all\(k(ind)? == "sub" for')
        self.assertIn("cp.summary_sub_line(", WIN)


if __name__ == "__main__":
    unittest.main()
