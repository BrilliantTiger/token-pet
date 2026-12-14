"""TOK-98: Codex 세션 창이 없는 계정(Pro)에서 세션 칸·리셋 감지.

Codex Pro 계정의 wham/usage 응답에는 세션 창이 없다(7일 창 하나, 나머지는 None). Plus 는 그대로 두 창.

  1. 세션 칸이 0 % 나 오류로 보이지 않고 숨겨진다.
  2. 세션 창이 없거나, 새로고침 사이에 생겼다 없어져도 리셋 감지(TOK-92)·세션 점프가 엉뚱하게 뛰지 않는다.
  3. 창이 하나만 와도 주간 칸이 맞게 보인다.

경쟁 구현(AGENTS.md §3)과 그것을 가르는 테스트:
  X1 키 이름으로 레인을 정함(primary=세션)            → test_pro_shape_is_weekly_only
  X2 없는 세션 창을 0 % 행으로 채움                    → test_pro_shape_is_weekly_only, test_session_only_gauge_hides_line
  X3 세션 창이 성공 응답에서 빠져도 옛 기억을 들고 있다가
     다시 생긴 창과 견줌(리셋 시각 '바뀜' 강조)          → test_window_returns_without_stale_compare
  X4 실패한 회차(행 없음)에도 기억을 지움                → test_failed_round_keeps_memory
  X5 Windows 의 _apply_pending 이 다른 길로 판정        → WindowsApplyPendingTests

합성 응답만 쓴다. 실제 ~/.codex·네트워크는 건드리지 않는다.
"""
import ast
import copy
import os
import pathlib
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import claude_pet as cp  # noqa: E402
except ImportError:          # Windows CI: fcntl 이 없어 코어를 윈도우 shim 으로 들인다(test_codex_usage.py 와 같다)
    from windows.win_core import import_core  # noqa: E402
    cp = import_core()

ROOT = pathlib.Path(__file__).resolve().parent.parent
WIN = (ROOT / "windows" / "claude_pet_win.py").read_text(encoding="utf-8")

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc)
WEEK = 604800
FIVE_H = 18000


def rt(**kw):
    base = copy.deepcopy(cp.RUNTIME)
    base.update({"mode": "sub", "codex_mode": "sub", "show_claude": True, "show_codex": True,
                 "show_gemini": True, "codex_gauges": ["session", "weekly"], "reset_react": True})
    base.update(kw)
    return base


def window(seconds, pct, reset):
    return {"limit_window_seconds": seconds, "used_percent": pct,
            "reset_at": int(reset.timestamp())}


def payload(primary=None, secondary=None, **extra):
    limits = {"primary_window": primary, "secondary_window": secondary}
    limits.update(extra)
    return {"rate_limit": limits}


def parse(p):
    return cp.parse_codex_usage(p, now=NOW)


def labels(rows):
    return [r[0] for r in rows or ()]


class ParseTests(unittest.TestCase):
    def test_pro_shape_is_weekly_only(self):
        rows = parse(payload(window(WEEK, 30, NOW + timedelta(days=3)), None))
        self.assertEqual(labels(rows), ["codex_weekly"])
        self.assertEqual(rows[0][1], 30.0)

    def test_secondary_key_missing(self):
        p = {"rate_limit": {"primary_window": window(WEEK, 12, NOW + timedelta(days=2))}}
        self.assertEqual(labels(parse(p)), ["codex_weekly"])

    def test_weekly_in_secondary_primary_none(self):
        rows = parse(payload(None, window(WEEK, 44, NOW + timedelta(days=1))))
        self.assertEqual(labels(rows), ["codex_weekly"])
        self.assertEqual(rows[0][1], 44.0)

    def test_session_window_without_value_is_dropped_not_zero(self):
        broken = {"limit_window_seconds": FIVE_H, "used_percent": None, "reset_at": None}
        rows = parse(payload(broken, window(WEEK, 30, NOW + timedelta(days=3))))
        self.assertEqual(labels(rows), ["codex_weekly"])

    def test_plus_shape_still_two_rows_in_order(self):
        rows = parse(payload(window(WEEK, 30, NOW + timedelta(days=3)),
                             window(FIVE_H, 40, NOW + timedelta(hours=2))))
        self.assertEqual(labels(rows), ["codex_session", "codex_weekly"])

    def test_no_window_at_all_is_none(self):
        self.assertIsNone(parse(payload(None, None)))


class SummaryTests(unittest.TestCase):
    def pro_rows(self):
        return parse(payload(window(WEEK, 30, NOW + timedelta(days=3)), None))

    def test_pro_line_shows_weekly_only(self):
        seg = cp.codex_summary_segment(rt(), self.pro_rows())
        self.assertEqual(seg[0], "exact")
        shown = [r[0] for r in seg[1]]
        self.assertEqual(shown, [cp.t("codex_weekly")])
        self.assertNotIn(cp.t("codex_session"), shown)
        self.assertEqual([r[1] for r in seg[1]], [30.0])

    def test_session_only_gauge_hides_line(self):
        # 세션 칸만 고른 Pro 사용자: 0 % 도, 오류 문구도 아닌 '줄 없음'.
        self.assertIsNone(cp.codex_summary_segment(rt(codex_gauges=["session"]), self.pro_rows()))

    def test_runs_have_no_session_text(self):
        seg = cp.codex_summary_segment(rt(), self.pro_rows())
        main, _sub = cp.roam_summary_runs([seg], cp.t)
        text = "".join(s for s, _k in main)
        self.assertNotIn(cp.t("codex_session"), text)
        self.assertIn(cp.t("codex_weekly"), text)


def plus(session_pct, session_reset, weekly_pct=30, weekly_reset=NOW + timedelta(days=3)):
    return parse(payload(window(WEEK, weekly_pct, weekly_reset),
                         window(FIVE_H, session_pct, session_reset)))


def pro(weekly_pct=30, weekly_reset=NOW + timedelta(days=3)):
    return parse(payload(window(WEEK, weekly_pct, weekly_reset), None))


class MacSequence:
    """macOS refresh 워커의 순서: 직전 state["codex"] 를 잡고, 반영하고, 세션 점프 + reset_watch_tick."""

    def __init__(self, runtime):
        self.state = {"oauth": None, "codex": None, "gemini": None}
        self.runtime = runtime
        self.jumps = []

    def step(self, codex, now):
        prev_oauth, prev_codex = self.state["oauth"], self.state.get("codex")
        self.state["codex"] = codex
        j = cp.reset_watch_tick(self.state, None, codex, None,
                                cp.session_reset_jump(prev_oauth, None, prev_codex, codex),
                                now=now, runtime=self.runtime, buckets={})
        self.jumps.append(j)
        return j


class ResetSequenceTests(unittest.TestCase):
    def run_seq(self, rounds):
        seq = MacSequence(rt())
        for i, rows in enumerate(rounds):
            seq.step(rows, NOW + timedelta(seconds=30 * i))
        return seq

    def test_pro_steady_never_jumps(self):
        seq = self.run_seq([pro(), pro(), pro(31), None, pro(31)])
        self.assertEqual(seq.jumps, [0, 0, 0, 0, 0])
        self.assertFalse(seq.state.get("reset_marks"))

    def test_session_window_disappears(self):
        seq = self.run_seq([plus(40, NOW + timedelta(hours=2)), pro(), pro()])
        self.assertEqual(seq.jumps, [0, 0, 0])
        self.assertFalse(seq.state.get("reset_marks"))

    def test_session_window_appears_fresh(self):
        seq = self.run_seq([pro(), plus(0, NOW + timedelta(hours=5)), plus(1, NOW + timedelta(hours=5))])
        self.assertEqual(seq.jumps, [0, 0, 0])
        self.assertFalse(seq.state.get("reset_marks"))

    def test_window_returns_without_stale_compare(self):
        # 세션 창이 40 % 로 있다가 빠지고, 다시 생길 때는 새 창(0 %, 다른 리셋 시각)이다.
        # 사라진 창의 옛 리셋 시각과 견주어 '리셋 시각 바뀜'을 켜면 안 된다.
        seq = self.run_seq([plus(40, NOW + timedelta(hours=2)), pro(),
                            plus(0, NOW + timedelta(hours=5))])
        self.assertEqual(seq.jumps, [0, 0, 0])
        self.assertFalse(seq.state.get("reset_marks"))

    def test_missing_window_is_forgotten(self):
        # 성공한 응답에 세션 창이 없으면 그 창의 기억은 지워진다(실패한 회차와 다르다).
        seq = self.run_seq([plus(40, NOW + timedelta(hours=2)), pro()])
        self.assertNotIn(("codex", "codex_session"), seq.state["reset_memory"])
        self.assertIn(("codex", "codex_weekly"), seq.state["reset_memory"])

    def test_flapping_session_window(self):
        # 세션 창이 있다(매번 다른 리셋 시각) 없다를 되풀이한다.
        rounds = [plus(40, NOW + timedelta(hours=2 + 2 * i)) if i % 2 == 0 else pro()
                  for i in range(6)]
        seq = self.run_seq(rounds)
        self.assertEqual(seq.jumps, [0] * 6)
        self.assertFalse(seq.state.get("reset_marks"))

    def test_weekly_stays_compared_across_shapes(self):
        # 창 모양이 바뀌어도 주간은 같은 기억으로 이어진다 — 진짜 주간 리셋은 그대로 잡힌다.
        seq = self.run_seq([plus(40, NOW + timedelta(hours=2), weekly_pct=60), pro(weekly_pct=0)])
        self.assertEqual(seq.jumps, [0, 2])

    def test_failed_round_keeps_memory(self):
        # 행이 아예 오지 않은 회차는 실패한 회차다 — 세션 기억을 지우지 않는다(TOK-92 규칙 6).
        seq = self.run_seq([plus(40, NOW + timedelta(hours=2)), None])
        self.assertIn(("codex", "codex_session"), seq.state["reset_memory"])

    def test_unticked_gauge_keeps_memory(self):
        # 서버가 보낸 창을 사용자가 숨긴 것은 '창이 없어진' 것이 아니다.
        seq = MacSequence(rt())
        seq.step(plus(40, NOW + timedelta(hours=2)), NOW)
        seq.runtime = rt(codex_gauges=["weekly"])
        seq.step(plus(41, NOW + timedelta(hours=2)), NOW + timedelta(seconds=30))
        self.assertIn(("codex", "codex_session"), seq.state["reset_memory"])


def _apply_pending_fn():
    tree = ast.parse(WIN)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_apply_pending":
            mod = ast.Module(body=[node], type_ignores=[])
            ns = {"cp": cp}
            exec(compile(mod, "windows/claude_pet_win.py", "exec"), ns)
            return ns["_apply_pending"]
    raise AssertionError("_apply_pending not found in windows/claude_pet_win.py")


class FakeWin:
    def __init__(self):
        self._refresh_lock = threading.Lock()
        self._pending = None
        self.state = {"oauth": None, "codex": None, "gemini": None}
        self.overrides = []

    def set_override(self, name):
        self.overrides.append(name)


class WindowsApplyPendingTests(unittest.TestCase):
    """Windows 포트의 _apply_pending 을 소스에서 꺼내 진짜로 돌린다(PySide6 없이)."""

    def run_win(self, rounds):
        fn = _apply_pending_fn()
        win = FakeWin()
        runtime = rt()
        with mock.patch.object(cp, "RUNTIME", runtime), mock.patch.object(cp, "GEMINI_BUCKETS", {}):
            for i, rows in enumerate(rounds):
                win._pending = {"codex": rows}
                fixed = NOW + timedelta(seconds=30 * i)
                real = cp.reset_watch_tick
                with mock.patch.object(cp, "reset_watch_tick",
                                       lambda *a, **k: real(*a, **dict(k, now=fixed))):
                    fn(win)
        return win

    def test_pro_and_flapping_never_jump(self):
        win = self.run_win([pro(), plus(40, NOW + timedelta(hours=2)), pro(),
                            plus(0, NOW + timedelta(hours=5)), pro()])
        self.assertEqual(win.overrides, [])
        self.assertFalse(win.state.get("reset_marks"))

    def test_real_weekly_reset_still_jumps(self):
        win = self.run_win([pro(weekly_pct=60), pro(weekly_pct=0)])
        self.assertEqual(win.overrides, ["jumping"])


if __name__ == "__main__":
    unittest.main()
