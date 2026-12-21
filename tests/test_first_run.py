"""TOK-49 — 첫 실행 화면: 쓰는 AI 고르기와 AI 별 안내 (macOS·Windows 같은 흐름).

지키는 것:
  * 설정 파일이 없을 때(처음 켠 것)만 창을 띄운다. 기존 사용자(파일 있음)·이미 답한 사용자는 보지 않는다.
  * 처음 체크는 이 컴퓨터에 CLI 가 있거나 로그인된 AI, 아무것도 없으면 Claude 하나.
  * [시작]: 고른 AI 가 필 표시 설정(show_claude/show_codex/show_gemini)이 되고, 아직 연결되지 않은 AI 는
    설정 "AI 연결"과 같은 흐름(run_ai_connect)으로 **하나씩 차례로** 설치·로그인한다 — 브라우저·창이 한꺼번에
    뜨지 않게. 이미 돌고 있는 제공자·취소한 제공자는 건너뛴다. [나중에]·X 는 표시 설정을 바꾸지 않고 다시
    묻지 않게만 적는다.
  * AI 마다 무엇이 보이는지 한 줄 안내 — Claude 는 claude.ai 채팅과 같은 한도, ChatGPT 는 Codex 사용량만,
    Gemini 는 Antigravity 한도만(gemini.google.com 채팅은 따로). 4개 언어, "5시간" 같은 표현은 없다.
  * 자리는 코어 표 FIRST_RUN_LAYOUT 하나를 두 포트가 읽고, 네 언어에서 글자가 잘리지 않는다 — macOS 는
    AppKit 의 진짜 위젯 크기, Windows 는 진짜 Windows 의 Qt 위젯 크기로 잰다(각 CI 잡). 다른 OS 에서는 큰 소리로 건너뛴다.

진짜 ~/.claude_pet.json 은 열지 않는다 — CONFIG_PATH 를 임시 폴더로 돌린다. CLI·서버는 부르지 않는다.
"""
import ast
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if sys.platform == "win32":
    from windows.win_core import import_core  # noqa: E402
    claude_pet = import_core()
else:
    import claude_pet  # noqa: E402

cp = claude_pet
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAC = os.path.join(REPO, "claude_pet.py")
WIN = os.path.join(REPO, "windows", "claude_pet_win.py")
LANGS = ("en", "ko", "ja", "es")
IN_CI = bool(os.environ.get("CI"))
NONE = {"claude": False, "codex": False, "gemini": False}


def _src(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _node(path, name, kind=(ast.FunctionDef, ast.ClassDef)):
    src = _src(path)
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, kind) and node.name == name:
            return node, ast.get_source_segment(src, node)
    raise AssertionError("%s not found in %s" % (name, path))


def _skip_loudly(test, why):
    sys.stderr.write("\n[test_first_run] SKIP: %s\n" % why)
    test.skipTest(why)


class WhenTheWindowShows(unittest.TestCase):
    def test_no_config_file_means_first_run(self):
        self.assertTrue(cp.first_run_due({}, False))

    def test_an_existing_config_file_is_an_existing_user(self):
        self.assertFalse(cp.first_run_due({}, True))
        self.assertFalse(cp.first_run_due({"pet": "cat"}, True))

    def test_config_file_exists_reads_config_path(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "cfg.json")
            with mock.patch.object(cp, "CONFIG_PATH", path):
                self.assertFalse(cp.config_file_exists())
                with open(path, "w", encoding="utf-8") as f:
                    f.write("{}")
                self.assertTrue(cp.config_file_exists())

    def test_an_answered_window_is_not_asked_again(self):
        self.assertFalse(cp.first_run_due({cp.FIRST_RUN_KEY: True}, False))
        self.assertTrue(cp.first_run_due({cp.FIRST_RUN_KEY: "false"}, False))


class DefaultPicks(unittest.TestCase):
    def test_nothing_found_ticks_claude_only(self):
        self.assertEqual(cp.first_run_defaults(NONE, NONE),
                         {"claude": True, "codex": False, "gemini": False})

    def test_installed_or_signed_in_cli_is_ticked(self):
        got = cp.first_run_defaults({"claude": False, "codex": True, "gemini": False},
                                    {"claude": False, "codex": False, "gemini": True})
        self.assertEqual(got, {"claude": False, "codex": True, "gemini": True})


class WhatIsSaved(unittest.TestCase):
    def test_start_sets_the_three_show_keys(self):
        got = cp.first_run_updates({"claude": True, "codex": False, "gemini": True})
        self.assertEqual(got, {cp.FIRST_RUN_KEY: True, "show_claude": True,
                               "show_codex": False, "show_gemini": True})

    def test_later_changes_no_show_key(self):
        self.assertEqual(cp.first_run_updates(None), {cp.FIRST_RUN_KEY: True})

    def test_queue_is_chosen_and_not_connected_in_provider_order(self):
        chosen = {"gemini": True, "claude": True, "codex": True}
        logged = {"claude": False, "codex": True, "gemini": False}
        self.assertEqual(cp.first_run_queue(chosen, logged), ["claude", "gemini"])
        self.assertEqual(cp.first_run_queue({"claude": False}, NONE), [])

    def test_apply_writes_the_answer_and_keeps_other_keys(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "cfg.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"x": 5, "show_codex": True}, f)
            applied = []
            cfg = {"stale": 1}
            with mock.patch.object(cp, "CONFIG_PATH", path):
                ok = cp.apply_first_run({"claude": True, "codex": False, "gemini": False}, cfg,
                                        apply_fn=applied.append)
            self.assertTrue(ok)
            with open(path, encoding="utf-8") as f:
                disk = json.load(f)
            self.assertEqual(disk, {"x": 5, "show_codex": False, "show_claude": True,
                                    "show_gemini": False, cp.FIRST_RUN_KEY: True})
            self.assertEqual(cfg, disk)
            self.assertEqual(len(applied), 1)

    def test_a_failed_save_changes_nothing_in_memory(self):
        cfg = {"keep": 1}
        with mock.patch.object(cp, "merge_config_updates", return_value=(False, None)):
            self.assertFalse(cp.apply_first_run({"claude": True}, cfg, apply_fn=self.fail))
        self.assertEqual(cfg, {"keep": 1})


class OneAtATime(unittest.TestCase):
    def _run(self, queue, jobs=None, cancels=None, result="ok"):
        jobs = jobs or {p: cp.new_ai_job() for p in cp.CLI_PROVIDERS}
        log, live, overlap = [], [0], []
        finished = threading.Event()
        lock = threading.Lock()

        def fake_run(provider, job, cancel=None):
            with lock:
                live[0] += 1
                if live[0] > 1:
                    overlap.append(provider)
            log.append(("start", provider, job.get("phase")))
            time.sleep(0.05)
            with lock:
                live[0] -= 1
            log.append(("end", provider))
            job["phase"] = None
            return result

        dones = []

        def done(res):
            dones.append(res)
            if len(dones) == expected:
                finished.set()

        expected = [p for p in queue if jobs[p].get("phase") not in ("download", "verify", "login")
                    and not ((cancels or {}).get(p) and cancels[p]())]
        expected = len(expected)
        with mock.patch.object(cp, "run_ai_connect", side_effect=fake_run), \
                mock.patch.object(cp, "find_cli", return_value=None):
            started = cp.start_first_run_connects(queue, jobs, cancels or {}, done=done)
            if expected:
                self.assertTrue(finished.wait(5), log)
            else:
                time.sleep(0.2)
        return started, log, overlap, dones

    def test_runs_in_order_and_never_two_at_once(self):
        started, log, overlap, dones = self._run(["claude", "codex", "gemini"])
        self.assertTrue(started)
        self.assertEqual(overlap, [])
        self.assertEqual([e[1] for e in log if e[0] == "start"], ["claude", "codex", "gemini"])
        self.assertEqual(dones, ["ok", "ok", "ok"])

    def test_each_job_shows_its_phase_only_when_its_turn_comes(self):
        _s, log, _o, _d = self._run(["claude", "codex"])
        self.assertEqual([e[2] for e in log if e[0] == "start"], ["download", "download"])

    def test_a_busy_or_cancelled_provider_is_skipped(self):
        jobs = {p: cp.new_ai_job() for p in cp.CLI_PROVIDERS}
        jobs["codex"]["phase"] = "login"
        _s, log, _o, dones = self._run(["claude", "codex", "gemini"], jobs=jobs,
                                       cancels={"gemini": lambda: True})
        self.assertEqual([e[1] for e in log if e[0] == "start"], ["claude"])
        self.assertEqual(dones, ["ok"])

    def test_a_failure_moves_on_to_the_next(self):
        _s, log, _o, dones = self._run(["claude", "codex"], result="failed")
        self.assertEqual([e[1] for e in log if e[0] == "start"], ["claude", "codex"])

    def test_an_empty_queue_starts_nothing(self):
        started, log, _o, _d = self._run([])
        self.assertFalse(started)
        self.assertEqual(log, [])


class Words(unittest.TestCase):
    KEYS = ("first_title", "first_lead", "first_claude", "first_codex", "first_gemini",
            "first_hint_claude", "first_hint_codex", "first_hint_gemini", "first_start", "first_later")

    def test_every_key_in_four_languages(self):
        for lang in LANGS:
            for key in self.KEYS:
                self.assertTrue(cp.TR[lang].get(key), (lang, key))
        for _n, _k, key, *_ in cp.FIRST_RUN_LAYOUT:
            self.assertIn(key, self.KEYS)

    def test_each_hint_says_what_is_shown(self):
        for lang in LANGS:
            self.assertIn("claude.ai", cp.TR[lang]["first_hint_claude"], lang)
            self.assertIn("ChatGPT", cp.TR[lang]["first_hint_codex"], lang)
            self.assertIn("Codex", cp.TR[lang]["first_hint_codex"], lang)
            self.assertIn("gemini.google.com", cp.TR[lang]["first_hint_gemini"], lang)
            self.assertIn("Antigravity", cp.TR[lang]["first_hint_gemini"], lang)

    def test_no_five_hour_wording(self):
        for lang in LANGS:
            for key in self.KEYS:
                text = cp.TR[lang][key].lower()
                for bad in ("5시간", "5 hour", "5-hour", "5時間", "5 horas"):
                    self.assertNotIn(bad, text, (lang, key))


class Layout(unittest.TestCase):
    def test_every_widget_is_inside_the_window_and_none_overlap(self):
        rects = {}
        for name, *_ in cp.FIRST_RUN_LAYOUT:
            x, y, w, h = cp.first_run_rect(name)
            self.assertGreaterEqual(x, 0, name)
            self.assertGreaterEqual(y, 0, name)
            self.assertLessEqual(x + w, cp.FIRST_RUN_W, name)
            self.assertLessEqual(y + h, cp.FIRST_RUN_H, name)
            rects[name] = (x, y, w, h)
        names = list(rects)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                ax, ay, aw, ah = rects[a]
                bx, by, bw, bh = rects[b]
                apart = ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay
                self.assertTrue(apart, (a, b))

    def test_fits_the_smallest_supported_screen(self):
        self.assertLessEqual(cp.FIRST_RUN_W, 1366)
        self.assertLessEqual(cp.FIRST_RUN_H, 656)


def _texts():
    keep = cp.L["lang"]
    out = []
    try:
        for lang in LANGS:
            cp.set_lang(lang)
            for name, kind, key, _x, _b, w, h in cp.FIRST_RUN_LAYOUT:
                out.append((lang, name, kind, cp.t(key), w, h))
    finally:
        cp.set_lang(keep)
    return out


class FitsOnMacOS(unittest.TestCase):
    def test_texts_fit_in_four_languages(self):
        if sys.platform != "darwin":
            _skip_loudly(self, "AppKit measurement runs on macOS only (Windows has its own test below)")
        try:
            from AppKit import NSButton, NSTextField, NSFont, NSMakeRect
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
            elif kind == "button":
                b = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
                b.setBezelStyle_(1)
                b.setTitle_(text)
                need = b.cell().cellSize().width
                if need > w:
                    bad.append((lang, name, round(need), w))
            elif kind == "head":
                f = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
                f.setBezeled_(False)
                f.setStringValue_(text)
                f.setFont_(NSFont.boldSystemFontOfSize_(15))
                need = f.cell().cellSize().width
                if need > w:
                    bad.append((lang, name, round(need), w))
            else:
                f = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, w, h))
                f.setBezeled_(False)
                f.setStringValue_(text)
                f.setFont_(NSFont.systemFontOfSize_(12 if kind == "lead" else 11))
                f.cell().setWraps_(True)
                if f.respondsToSelector_("setLineBreakStrategy:"):
                    f.setLineBreakStrategy_(0xFFFF)
                need = f.cell().cellSizeForBounds_(NSMakeRect(0, 0, w, 10000)).height
                if need > h:
                    bad.append((lang, name, "height", round(need), h))
        self.assertEqual(bad, [], "text cut off in the first-run window (lang, widget, needed, given)")


class FitsOnWindows(unittest.TestCase):
    def test_texts_fit_in_four_languages(self):
        if sys.platform != "win32":
            _skip_loudly(self, "Qt measurement runs on real Windows only (macOS has its own test above)")
        try:
            from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton
            from PySide6.QtGui import QFont, QFontMetrics
            from PySide6.QtCore import Qt, QRect
        except ImportError:
            if IN_CI:
                raise
            _skip_loudly(self, "PySide6 is not installed")
        app = QApplication.instance() or QApplication([])
        bad = []
        for lang, name, kind, text, w, h in _texts():
            if kind == "check":
                need = QCheckBox(text).sizeHint().width()
                if need > w:
                    bad.append((lang, name, need, w))
            elif kind == "button":
                need = QPushButton(text).sizeHint().width()
                if need > w:
                    bad.append((lang, name, need, w))
            elif kind == "head":
                lbl = QLabel(text)
                lbl.setStyleSheet("font-weight: bold; font-size: 12pt;")
                lbl.ensurePolished()
                need = lbl.sizeHint().width()
                if need > w:
                    bad.append((lang, name, need, w))
            else:
                f = QFont(app.font())
                f.setPointSize(10 if kind == "lead" else 9)
                need = QFontMetrics(f).boundingRect(QRect(0, 0, w, 10000), int(Qt.TextWordWrap), text).height()
                if need > h:
                    bad.append((lang, name, "height", need, h))
        self.assertEqual(bad, [], "text cut off in the first-run window (lang, widget, needed, given)")


class MacWiring(unittest.TestCase):
    def test_run_gui_decides_before_anything_writes_and_opens_later(self):
        _n, seg = _node(MAC, "run_gui")
        self.assertIn("first_run_due(cfg, config_file_exists())", seg)
        i_due = seg.index("first_run_due(")
        self.assertLess(i_due, seg.index("seed_bundled_pet_assets()"),
                        "decide right after load_config, before anything can create the file")
        self.assertTrue('"firstRunOpen:"' in seg, "missing: %s" % ('"firstRunOpen:"',))

    def test_handler_has_the_three_actions_and_x_closes_as_later(self):
        _n, seg = _node(MAC, "Handler", ast.ClassDef)
        for m in ("def firstRunStart_", "def firstRunLater_", "def firstRunOpen_"):
            self.assertTrue(m in seg, "missing: %s" % (m,))
        _n, close = _node(MAC, "windowWillClose_")
        self.assertTrue('ui.get("first_panel")' in close, "missing: %s" % ('ui.get("first_panel")',))

    def test_start_uses_the_shared_core(self):
        _n, seg = _node(MAC, "close_first_run")
        for name in ("apply_first_run(", "first_run_queue(", "start_first_run_connects(", "open_settings()"):
            self.assertTrue(name in seg, "missing: %s" % (name,))
        _n, opener = _node(MAC, "open_first_run")
        self.assertTrue("FIRST_RUN_LAYOUT" in opener, "missing: %s" % ("FIRST_RUN_LAYOUT",))
        self.assertTrue("first_run_defaults(" in opener, "missing: %s" % ("first_run_defaults(",))


class WindowsWiring(unittest.TestCase):
    def test_main_decides_before_anything_writes_and_opens_after_show(self):
        _n, seg = _node(WIN, "main")
        self.assertIn("cp.first_run_due(cfg, cp.config_file_exists())", seg)
        self.assertLess(seg.index("first_run_due("), seg.index("seed_bundled_pets()"))
        self.assertTrue("_open_first_run" in seg, "missing: %s" % ("_open_first_run",))

    def test_dialog_reads_the_core_table_and_uses_the_shared_core(self):
        _n, seg = _node(WIN, "FirstRunDialog", ast.ClassDef)
        for name in ("cp.FIRST_RUN_LAYOUT", "cp.first_run_defaults(", "cp.FIRST_RUN_W", "cp.FIRST_RUN_H"):
            self.assertTrue(name in seg, "missing: %s" % (name,))
        _n, close = _node(WIN, "close_first_run")
        for name in ("cp.apply_first_run(", "cp.first_run_queue(", "cp.start_first_run_connects(",
                     "self._open_settings()"):
            self.assertTrue(name in close, "missing: %s" % (name,))


if __name__ == "__main__":
    unittest.main()
