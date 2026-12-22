"""TOK-116 — 설정 창 폭 820, 오른쪽 칸을 "AI 연결"·"알림" 두 탭으로(연규님 결정 2026-12-17).

지키는 것:
  * 두 포트 모두 PWID, PHT = 820, 652 (높이 예산 ≤ 656 그대로, 1366 폭 화면에 넉넉히).
  * 오른쪽 칸(440..820)은 탭 둘: "AI 연결"(ai_sec)과 "알림"(s_sec_alerts). 알림 탭에는 리셋 반응·남는 한도·
    주간 페이스와 Claude Code 세션 알림(훅 미리 보기 포함)이 들어간다. 저장되는 설정 키는 그대로다.
  * 알림 탭의 자리는 코어의 표 하나(ALERTS_TAB_LAYOUT / settings_tab_rect)에서 두 포트가 함께 읽는다.
  * 네 언어에서 글자가 잘리지 않는다 — macOS 는 AppKit 의 진짜 위젯 크기로, Windows 는 진짜 Windows 의
    Qt 위젯 크기로 잰다(각 CI 잡에서). 다른 OS 에서는 그 쪽 측정을 큰 소리로 건너뛴다.
"""
import ast
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if sys.platform == "win32":
    from windows.win_core import import_core  # noqa: E402
    claude_pet = import_core()
else:
    import claude_pet  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cp = claude_pet
MAC = os.path.join(REPO, "claude_pet.py")
WIN = os.path.join(REPO, "windows", "claude_pet_win.py")
LANGS = ("en", "ko", "ja", "es")
PHT = 652
PWID = 820
IN_CI = bool(os.environ.get("CI"))


def _src(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _func(path, name):
    src = _src(path)
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError("%s not found in %s" % (name, path))


def _pwid_pht(seg):
    for node in ast.walk(ast.parse(seg.strip() if seg.startswith(" ") else seg)):
        if (isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Tuple)
                and [getattr(e, "id", None) for e in node.targets[0].elts] == ["PWID", "PHT"]):
            return tuple(e.value for e in node.value.elts)
    return None


class Size(unittest.TestCase):
    def test_both_ports_are_820_by_652(self):
        import textwrap
        mac = textwrap.dedent(_func(MAC, "open_settings"))
        self.assertEqual(_pwid_pht(mac), (PWID, PHT))
        win = textwrap.dedent(_func(WIN, "SettingsDialog"))
        self.assertEqual(_pwid_pht(win), (PWID, PHT))
        self.assertLessEqual(PHT, 656)

    def test_no_third_column(self):
        for path in (MAC, WIN):
            self.assertNotIn("ALERTS_COL_X", _src(path))
        self.assertFalse(hasattr(cp, "ALERTS_COL_X"))


class Layout(unittest.TestCase):
    NAMES = ("reset_react", "leftover_alert", "leftover_hours_label", "leftover_hours",
             "leftover_pct_label", "leftover_pct", "usage_bubble", "usage_bubble_mult_label",
             "usage_bubble_mult", "wait_head", "session_beta", "wait_alert",
             "done_alert", "wait_note", "wait_preview")

    def test_tabs(self):
        self.assertEqual(cp.SETTINGS_TABS, (("ai", "ai_sec"), ("alerts", "s_sec_alerts")))
        x, y, w, h = cp.settings_tab_bar_rect(PHT)
        self.assertGreaterEqual(x, 430)
        self.assertLessEqual(x + w, PWID - 8)
        self.assertGreaterEqual(y + h, PHT - 40)
        self.assertLessEqual(y + h, PHT - 8)

    def test_every_alert_widget_has_a_place_inside_the_right_column(self):
        names = [row[0] for row in cp.ALERTS_TAB_LAYOUT]
        self.assertEqual(sorted(names), sorted(self.NAMES))
        bar_y = cp.settings_tab_bar_rect(PHT)[1]
        rects = {}
        for name in self.NAMES:
            x, y, w, h = cp.settings_tab_rect(name, PHT)
            rects[name] = (x, y, w, h)
            self.assertGreaterEqual(x, 430, name)
            self.assertLessEqual(x + w, PWID - 8, name)
            self.assertGreaterEqual(y, 12, name)
            self.assertLessEqual(y + h, bar_y - 6, name + " overlaps the tab bar")
            self.assertGreater(w, 0)
            self.assertGreater(h, 0)
        items = list(rects.items())
        for i, (a, ra) in enumerate(items):
            for b, rb in items[i + 1:]:
                overlap = (ra[0] < rb[0] + rb[2] and rb[0] < ra[0] + ra[2]
                           and ra[1] < rb[1] + rb[3] and rb[1] < ra[1] + ra[3])
                self.assertFalse(overlap, "%s overlaps %s" % (a, b))

    def test_preview_has_room(self):
        self.assertGreaterEqual(cp.settings_tab_rect("wait_preview", PHT)[3], 200)

    def test_kinds_and_texts(self):
        for name, kind, key, *_rest in cp.ALERTS_TAB_LAYOUT:
            self.assertIn(kind, ("check", "label", "head", "field", "note", "preview"), name)
            if kind in ("check", "label", "head", "note"):
                for lang in LANGS:
                    self.assertTrue(cp.TR[lang].get(key, "").strip(), (lang, key))


class Wiring(unittest.TestCase):
    def test_macos_uses_the_core_table_and_a_tab_control(self):
        panel = _func(MAC, "open_settings")
        self.assertIn("NSSegmentedControl", panel)
        self.assertIn("settings_tab_rect(", panel)
        self.assertIn("settings_tab_bar_rect(", panel)
        self.assertIn('t("ai_sec")', panel)
        self.assertIn('t("s_sec_alerts")', panel)
        self.assertIn("settingsTab:", panel)
        self.assertIn("def settingsTab_(", _src(MAC))

    def test_windows_uses_the_core_table_and_a_tab_bar(self):
        dlg = _func(WIN, "SettingsDialog")
        self.assertIn("QTabBar", dlg)
        self.assertIn("cp.settings_tab_rect(", dlg)
        self.assertIn("cp.settings_tab_bar_rect(", dlg)
        self.assertIn('t("ai_sec")', dlg)
        self.assertIn('t("s_sec_alerts")', dlg)
        self.assertIn("currentChanged", dlg)


# ── 글자가 잘리지 않는다: 진짜 위젯 크기로 잰다 ───────────────────────────────────────────
def _texts():
    """(lang, name, kind, text, w, h) — 알림 탭에 글자로 보이는 것 전부."""
    keep = cp.L["lang"]
    out = []
    try:
        for lang in LANGS:
            cp.set_lang(lang)
            for name, kind, key, *_rest in cp.ALERTS_TAB_LAYOUT:
                x, y, w, h = cp.settings_tab_rect(name, PHT)
                if kind in ("check", "label", "head", "note"):
                    out.append((lang, name, kind, cp.t(key), w, h))
                if name == "wait_note":   # 자동화가 거절되면 같은 자리에 안내 한 줄(TOK-118)
                    out.append((lang, "wait_note_hint", kind, cp.t("s_auto_hint"), w, h))
                elif kind == "preview":
                    out.append((lang, name, kind, cp.wait_hook_preview("darwin" if sys.platform != "win32"
                                                                       else "win32"), w, h))
            out.append((lang, "tabs", "tabs", (cp.t("ai_sec"), cp.t("s_sec_alerts")),
                        cp.settings_tab_bar_rect(PHT)[2], cp.settings_tab_bar_rect(PHT)[3]))
    finally:
        cp.set_lang(keep)
    return out


def _skip_loudly(test, why):
    sys.stderr.write("\n[test_settings_tabs] SKIP: %s\n" % why)
    test.skipTest(why)


class FitsOnMacOS(unittest.TestCase):
    def test_alerts_tab_texts_fit_in_four_languages(self):
        if sys.platform != "darwin":
            _skip_loudly(self, "AppKit measurement runs on macOS only (Windows has its own test below)")
        try:
            from AppKit import (NSButton, NSTextField, NSSegmentedControl, NSFont, NSMakeRect,
                                NSMakeSize)
        except ImportError:
            if IN_CI:
                raise
            _skip_loudly(self, "pyobjc (AppKit) is not installed")
        bad = []
        for lang, name, kind, text, w, h in _texts():
            if kind == "check":
                b = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, w, 22))
                b.setButtonType_(3)
                b.setTitle_(text)
                need = b.cell().cellSize().width
                if need > w:
                    bad.append((lang, name, round(need), w))
            elif kind in ("label", "head"):
                f = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
                f.setBezeled_(False)
                f.setStringValue_(text)
                if kind == "head":
                    f.setFont_(NSFont.boldSystemFontOfSize_(13))
                need = f.cell().cellSize().width
                if need > w:
                    bad.append((lang, name, round(need), w))
            elif kind in ("note", "preview"):
                f = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
                f.setBezeled_(False)
                f.setStringValue_(text)
                f.setFont_(NSFont.systemFontOfSize_(10) if kind == "note"
                           else NSFont.monospacedSystemFontOfSize_weight_(8.5, 0.0))
                f.cell().setWraps_(True)
                if f.respondsToSelector_("setLineBreakStrategy:"):
                    f.setLineBreakStrategy_(0xFFFF)
                need = f.cell().cellSizeForBounds_(NSMakeRect(0, 0, w, 10000)).height
                if need > h:
                    bad.append((lang, name, "height", round(need), h))
            elif kind == "tabs":
                s = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(0, 0, 10, h))
                s.setSegmentCount_(2)
                for i, label in enumerate(text):
                    s.setLabel_forSegment_(label, i)
                s.sizeToFit()
                if s.frame().size.width > w:
                    bad.append((lang, name, round(s.frame().size.width), w))
        self.assertEqual(bad, [], "text cut off in the settings window (lang, widget, needed, given)")


class FitsOnWindows(unittest.TestCase):
    def test_alerts_tab_texts_fit_in_four_languages(self):
        if sys.platform != "win32":
            _skip_loudly(self, "Qt measurement runs on real Windows only (macOS has its own test above)")
        try:
            from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QTabBar
            from PySide6.QtGui import QFont
            from PySide6.QtCore import Qt, QRect
        except ImportError:
            if IN_CI:
                raise
            _skip_loudly(self, "PySide6 is not installed")
        app = QApplication.instance() or QApplication([])
        self.addCleanup(lambda: None if app is None else app.processEvents())
        bad = []
        for lang, name, kind, text, w, h in _texts():
            if kind == "check":
                need = QCheckBox(text).sizeHint().width()
                if need > w:
                    bad.append((lang, name, need, w))
            elif kind in ("label", "head"):
                lbl = QLabel(text)
                if kind == "head":
                    lbl.setStyleSheet("font-weight: bold;")
                    lbl.ensurePolished()
                need = lbl.sizeHint().width()
                if need > w:
                    bad.append((lang, name, need, w))
            elif kind in ("note", "preview"):
                f = QFont(app.font())
                if kind == "note":
                    f.setPointSize(10)
                else:
                    f = QFont("Consolas")
                    f.setPointSize(8)
                from PySide6.QtGui import QFontMetrics
                fm = QFontMetrics(f)
                need = fm.boundingRect(QRect(0, 0, w, 10000), int(Qt.TextWordWrap), text).height()
                if need > h:
                    bad.append((lang, name, "height", need, h))
            elif kind == "tabs":
                bar = QTabBar()
                for label in text:
                    bar.addTab(label)
                need = bar.sizeHint().width()
                if need > w:
                    bad.append((lang, name, need, w))
        self.assertEqual(bad, [], "text cut off in the settings window (lang, widget, needed, given)")


if __name__ == "__main__":
    unittest.main()
