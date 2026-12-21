"""TOK-56 — Windows 에서 펫을 아주 작게 줄여도 필과 글자가 창 안에 있다.

macOS 는 1.1.2 에서 고쳤다(TOK-42): `geom()` 의 창 폭 W 에 `SUMMARY_MIN_W + 2·SUMMARY_EDGE`
바닥이 있고, 글자 예산 `_pill_text_budget()` 은 필이 그 W 에서 실제로 내주는 글자 자리 그대로다
(120 바닥 없음). Windows 포트의 `PetWindow.geom()` 에는 그 바닥이 없어, 배율 0.3·짧은 내용에서
W 가 128 보다 좁아지고 `roam_pill_rect` 가 그리는 120pt 필이 창(crop) 밖으로 나갔다 — 펫이
오른쪽이면 `조회 중…` 의 앞 12pt 가 잘렸다.

PySide6 없이 돈다: 포트를 임포트하지 않고 `PetWindow` 의 두 메서드를 AST 로 꺼내, 코어
(`claude_pet`)를 `cp` 로 둔 이름공간에서 가짜 self 로 돌린다. 기하는 전부 코어의 것이다.

저장소 루트에서: python3 -m unittest discover -s windows/tests -t . -v
"""

import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PORT = os.path.join(ROOT, "windows", "claude_pet_win.py")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

if sys.platform == "win32":
    # 진짜 Windows 에는 fcntl 이 없다 — 코어 import 의 주인(win_core)이 호환층을 먼저 깔고 가져온다.
    from windows.win_core import import_core  # noqa: E402
    cp = import_core()
else:
    import claude_pet as cp  # noqa: E402


def _methods(*names):
    with open(PORT, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == "PetWindow")
    out = {}
    for n in cls.body:
        if isinstance(n, ast.FunctionDef) and n.name in names:
            mod = ast.Module(body=[n], type_ignores=[])
            ns = {"cp": cp}
            exec(compile(mod, PORT, "exec"), ns)
            out[n.name] = ns[n.name]
    missing = set(names) - set(out)
    if missing:
        raise AssertionError(f"PetWindow 에 {sorted(missing)} 가 없다")
    return out


M = _methods("geom", "_pill_text_budget", "pill_band")

# 내장 펫의 기본 프레임 크기(tests/test_single_gauge_pill_width.py 가 frames/idle/00.png 에서 읽는 값).
PW0, PH0 = 192, 208
SCALES = (0.3, 0.4, 0.5, 1.0)
# 측정한 필 글자 폭 — 0 은 아직 안 잰 첫 프레임(PILL_W 출발점), 40 은 `조회 중…` 정도의 짧은 내용.
PILL_WS = (None, 1, 20, 40, 60, 90, 120, 200)


class _Fake:
    def __init__(self, scale, pill_w):
        self.PW0, self.PH0, self.scale = PW0, PH0, scale
        self.state = {"pill_w": pill_w, "summary_lines_n": 1}

    def geom(self):
        return M["geom"](self)

    def pill_band(self):
        return M["pill_band"](self)


class SmallPetPillStaysInTheWindowTests(unittest.TestCase):

    def test_window_is_at_least_the_smallest_pill_plus_its_edges(self):
        floor = cp.SUMMARY_MIN_W + 2 * cp.SUMMARY_EDGE
        bad = []
        for scale in SCALES:
            for pw in PILL_WS:
                W = _Fake(scale, pw).geom()[2]
                if W < floor:
                    bad.append(f"배율 {scale} pill_w {pw}: W={W} < {floor}")
        self.assertEqual(bad, [], "창이 가장 작은 필보다 좁다:\n  " + "\n  ".join(bad))

    def test_pill_rect_is_inside_the_window_on_both_sides(self):
        bad = []
        for scale in SCALES:
            for pw in PILL_WS:
                f = _Fake(scale, pw)
                ppw, pph, W, _H = f.geom()
                text_w = pw if pw is not None else cp.PILL_W - 2 * cp.PILL_PAD
                for right in (False, True):
                    x, _y, w, _h = cp.roam_pill_rect(
                        cp.DISPLAY_SUMMARY, right, False, W, ppw, pph,
                        f.pill_band(), text_w)
                    if x < 0 or x + w > W:
                        bad.append(f"배율 {scale} pill_w {pw} right={right}: "
                                   f"필 [{x}, {x + w}] 창 [0, {W}]")
        self.assertEqual(bad, [], "필이 창 밖으로 나가 잘린다:\n  " + "\n  ".join(bad))

    def test_text_budget_is_the_text_area_the_pill_actually_gives(self):
        """예산 = 필 최대 폭 − 2·PILL_PAD − 로고. 120 바닥을 깔면 좁은 필에서 넘치는 줄을 안 접는다."""
        bad = []
        for scale in SCALES:
            for pw in PILL_WS:
                f = _Fake(scale, pw)
                W = f.geom()[2]
                room = max(cp.SUMMARY_MIN_W, W - 2 * cp.SUMMARY_EDGE)
                want = room - 2 * cp.PILL_PAD - cp.SUMMARY_LOGO_W
                got = M["_pill_text_budget"](f)
                if got != want:
                    bad.append(f"배율 {scale} pill_w {pw}: 예산 {got} ≠ 글자 자리 {want}")
        self.assertEqual(bad, [], "접힘 예산이 필의 글자 자리와 다르다:\n  " + "\n  ".join(bad))

    def test_macos_geom_has_the_same_floor(self):
        """대조군: macOS 판은 이미 이 바닥을 가진다 — 같은 식이 두 포트에 있어야 한다."""
        with open(os.path.join(ROOT, "claude_pet.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("SUMMARY_MIN_W + 2 * SUMMARY_EDGE", src)


if __name__ == "__main__":
    unittest.main()
