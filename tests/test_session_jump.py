"""TOK-118 추가 — 승인 대기·작업 끝 알림을 알아볼 수 있게, 그리고 누르면 그 세션으로(연규님 2026-12-21).

  * 필 글자는 짧게: ko "⏳ 대기 {n}" · "✓ 완료 {n}" (en Waiting/Done, ja 待ち/完了, es Espera/Listo).
  * 새로 답을 기다리기 시작하거나 끝나면 말풍선으로 한 번: "Claude Code 가 답을 기다려요 · <폴더>",
    "Claude Code 작업이 끝났어요 · <폴더>". 여럿이 한꺼번이면 말풍선 하나로 묶는다. 폴더 이름은 메모리에서만.
  * 말풍선이나 필의 대기·완료를 누르면: 세션이 하나면 바로 그 세션으로, 여럿이면 목록(폴더 · 상태 · 얼마 전).
    Orca 터미널(ORCA_TERMINAL_HANDLE)이면 orca terminal switch --terminal <handle>, 아니면 TERM_PROGRAM 으로 그 앱을 앞으로.
    안 되면(닫힌 터미널, orca 없음) 조용히 목록으로.
  * 훅은 handle·터미널 이름도 보낸다(tokenpet2). 옛 형식(tokenpet1)도 받는다. 켜 둔 사용자의 settings.json 은
    Token Pet 줄만 새 형식으로 바뀌고 다른 글자는 그대로다. handle 은 파일에 남지 않는다.
"""
import ast
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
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
LANGS = ("en", "ko", "ja", "es")
IN_CI = bool(os.environ.get("CI"))


class Lang(unittest.TestCase):
    def setUp(self):
        keep = cp.L["lang"]
        self.addCleanup(cp.set_lang, keep)


class PillWords(Lang):
    def test_short_pill_words(self):
        want = {"ko": ("⏳ 대기 {n}", "✓ 완료 {n}"), "en": ("⏳ Waiting {n}", "✓ Done {n}"),
                "ja": ("⏳ 待ち {n}", "✓ 完了 {n}"), "es": ("⏳ Espera {n}", "✓ Listo {n}")}
        for lang, (w, d) in want.items():
            self.assertEqual((cp.TR[lang]["wait_n"], cp.TR[lang]["done_n"]), (w, d), lang)


class BubbleWords(Lang):
    def test_one_session(self):
        cp.set_lang("ko")
        self.assertEqual(cp.session_bubble_text(["proj"], []), "Claude Code 가 답을 기다려요 · proj")
        self.assertEqual(cp.session_bubble_text([], ["proj"]), "Claude Code 작업이 끝났어요 · proj")
        self.assertEqual(cp.session_bubble_text([None], []), "Claude Code 가 답을 기다려요")
        self.assertIsNone(cp.session_bubble_text([], []))

    def test_many_at_once_is_one_bubble(self):
        cp.set_lang("ko")
        self.assertEqual(cp.session_bubble_text(["a", "b"], []), "Claude Code 세션 2개가 답을 기다려요")
        self.assertEqual(cp.session_bubble_text([], ["a", None, "c"]), "Claude Code 세션 3개의 작업이 끝났어요")
        self.assertEqual(cp.session_bubble_text(["a"], ["b", "c"]), "Claude Code: 답 기다림 1 · 끝남 2")
        long = cp.session_bubble_text(["x" * 60], [])
        self.assertLessEqual(len(long), len("Claude Code 가 답을 기다려요 · ") + cp.SESSION_BUBBLE_FOLDER_MAX)

    def test_every_language(self):
        for lang in LANGS:
            cp.set_lang(lang)
            for args in ((["x"], []), ([], ["x"]), (["x", "y"], []), ([], ["x", "y"])):
                text = cp.session_bubble_text(*args)
                self.assertIn("Claude Code", text, (lang, text))
            for key in ("sess_wait", "sess_done", "sess_ago_now", "sess_ago_min", "sess_ago_hour"):
                self.assertTrue(cp.TR[lang].get(key, "").strip(), (lang, key))


class Message(unittest.TestCase):
    def test_parse_new_and_old(self):
        p = cp.parse_wait_message
        self.assertEqual(p(b"tokenpet2 wait abc-1 term_X9_y Apple_Terminal ttys003"),
                         ("wait", "abc-1", "term_X9_y", "Apple_Terminal", "ttys003"))
        self.assertEqual(p(b"tokenpet2 done abc - - -"), ("done", "abc", None, None, None))
        self.assertEqual(p(b"tokenpet2 done abc - WindowsTerminal p4242"), ("done", "abc", None, "WindowsTerminal", "p4242"))
        self.assertEqual(p(b"tokenpet1 wait abc"), ("wait", "abc", None, None, None), "옛 형식도 받는다")
        self.assertIsNone(p(b"tokenpet2 wait abc term_x;rm - -"))
        self.assertIsNone(p(b"tokenpet2 wait abc - - /dev/ttys1"))
        self.assertIsNone(p(b"tokenpet2 boom abc - - -"))
        self.assertIsNone(p(b"\xff\xfe"))


class Board(unittest.TestCase):
    def test_new_events_once_and_where(self):
        b = cp.WaitBoard()
        b.note("wait", "s1", 0.0, handle="term_a", term="iTerm.app", tty="ttys001")
        b.note("done", "s2", 0.0, term="Apple_Terminal")
        st = b.step(cp.WAIT_GRACE_SEC + 1, done_on=True, wait_on=True)
        self.assertEqual(st["new_wait"], ["s1"])
        self.assertEqual(st["new_done"], ["s2"])
        st = b.step(cp.WAIT_GRACE_SEC + 2, done_on=True, wait_on=True)
        self.assertEqual((st["new_wait"], st["new_done"]), ([], []), "한 번만")
        ss = b.sessions(cp.WAIT_GRACE_SEC + 3, done_on=True, wait_on=True, resolve=lambda sid: "f-" + sid)
        got = {s["sid"]: (s["state"], s["folder"], s["handle"], s["term"], s["tty"]) for s in ss}
        self.assertEqual(got, {"s1": ("wait", "f-s1", "term_a", "iTerm.app", "ttys001"),
                               "s2": ("done", "f-s2", None, "Apple_Terminal", None)})
        self.assertEqual([s["state"] for s in ss], ["wait", "done"], "대기 먼저")
        b.note("end", "s1", 20.0)
        self.assertEqual([s["sid"] for s in b.sessions(21.0, done_on=True, resolve=lambda sid: None)], ["s2"],
                         "끝난 세션의 데려갈 곳은 버린다")

    def test_wait_within_grace_is_not_new(self):
        b = cp.WaitBoard()
        b.note("wait", "s1", 0.0)
        self.assertEqual(b.step(1.0, wait_on=True)["new_wait"], [])
        b.note("resume", "s1", 2.0)
        self.assertEqual(b.step(cp.WAIT_GRACE_SEC + 5, wait_on=True)["new_wait"], [])

    def test_board_writes_nothing(self):
        tree = ast.parse(APP)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "WaitBoard":
                for n in ast.walk(node):
                    if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "open":
                        self.fail("WaitBoard 가 파일을 연다")
        self.assertNotIn("handle", cp.RUNTIME)


class Jump(Lang):
    S1 = {"sid": "a", "state": "wait", "since": 100.0, "folder": "proj", "handle": "term_abc", "term": None, "tty": None}
    S2 = {"sid": "b", "state": "done", "since": 40.0, "folder": None, "handle": None, "term": "Apple_Terminal",
          "tty": None}

    def test_plan(self):
        self.assertEqual(cp.session_jump_plan([self.S1]), ("go", self.S1))
        self.assertEqual(cp.session_jump_plan([self.S1, self.S2]), ("list", [self.S1, self.S2]))
        self.assertIsNone(cp.session_jump_plan([]))

    def test_orca_steps(self):
        steps = cp.session_go_plan(self.S1, "darwin", orca="/opt/orca")
        self.assertEqual(steps[0], ("switch", ["/opt/orca", "terminal", "switch", "--terminal", "term_abc"]))
        self.assertEqual(steps[1], ("app", ["/usr/bin/open", "-b", "com.stablyai.orca"]))
        self.assertEqual(cp.session_go_plan(self.S1, "darwin", orca=None),
                         [("app", ["/usr/bin/open", "-b", "com.stablyai.orca"])], "orca 를 못 찾아도 Orca 앱은 앞으로")
        self.assertEqual(cp.session_go_plan(dict(self.S2, term="Orca"), "darwin"),
                         [("app", ["/usr/bin/open", "-b", "com.stablyai.orca"])], "TERM_PROGRAM=Orca")
        w = cp.session_go_plan(self.S1, "win32", orca="C:/orca.exe")
        self.assertEqual(w, [("switch", ["C:/orca.exe", "terminal", "switch", "--terminal", "term_abc"])])
        w = cp.session_go_plan(dict(self.S1, tty="p42"), "win32", orca="C:/orca.exe")
        self.assertEqual([r for r, _a in w], ["switch", "window"], "Windows: switch 뒤 그 창을 앞으로")

    def test_terminal_tab_steps(self):
        s = dict(self.S2, tty="ttys003")
        steps = cp.session_go_plan(s, "darwin")
        self.assertEqual([r for r, _a in steps], ["tab", "app"])
        self.assertEqual(steps[0][1][:2], ["/usr/bin/osascript", "-e"])
        self.assertIn('tty of tb is "/dev/ttys003"', steps[0][1][2])
        self.assertIn("set index of w to 1", steps[0][1][2])
        self.assertEqual(steps[1], ("app", ["/usr/bin/open", "-b", "com.apple.Terminal"]))
        self.assertIn('tell application id "com.apple.Terminal"', steps[0][1][2])
        it = cp.session_go_plan(dict(s, term="iTerm.app"), "darwin")
        self.assertIn('tell application id "com.googlecode.iterm2"', it[0][1][2],
                      "iTerm.app 의 AppleScript 이름은 기기마다 달라 번들 ID 로 부른다")
        self.assertIn('tty of se is "/dev/ttys003"', it[0][1][2])
        self.assertEqual(it[1], ("app", ["/usr/bin/open", "-b", "com.googlecode.iterm2"]))
        self.assertEqual(cp.session_go_plan(self.S2, "darwin"), [("app", ["/usr/bin/open", "-b", "com.apple.Terminal"])])
        self.assertEqual(cp.session_go_plan(dict(s, term="vscode"), "darwin"),
                         [("app", ["/usr/bin/open", "-b", "com.microsoft.VSCode"])], "탭을 못 찾는 앱은 앱까지")
        self.assertEqual(cp.session_go_plan(dict(s, term="weird"), "darwin"),
                         [("guess", list(cp.SESSION_GUESS_APPS))], "모르는 터미널 → 돌고 있는 터미널 앱")

    def test_applescript_escapes(self):
        self.assertEqual(cp._applescript_str('a"b\\c'), '"a\\"b\\\\c"')
        self.assertIsNone(cp.session_tty_path('s"; do shell script "x'))
        self.assertIsNone(cp.session_tty_path("p1234"), "Windows 프로세스 번호는 tty 가 아니다")
        self.assertEqual(cp.session_tty_path("ttys003"), "/dev/ttys003")

    def test_go_outcomes(self):
        calls = []

        def runner(results):
            it = iter(results)

            def run(argv, **kw):
                calls.append(argv)
                rc, out = next(it)
                return subprocess.CompletedProcess(argv, rc, stdout=out, stderr=b"")
            return run

        self.assertTrue(cp.session_go(self.S1, run=runner([(0, b""), (0, b"")]), platform="darwin", orca="/opt/orca"))
        self.assertEqual(calls[0][:3], ["/opt/orca", "terminal", "switch"])
        self.assertTrue(cp.session_go(self.S1, run=runner([(1, b""), (0, b"")]), platform="darwin", orca="/opt/orca"),
                        "닫힌 터미널이어도 Orca 앱은 앞으로")
        self.assertEqual(calls[-1], ["/usr/bin/open", "-b", "com.stablyai.orca"])
        self.assertTrue(cp.session_go(self.S1, run=runner([(0, b"")]), platform="darwin", orca=None),
                        "orca 를 못 찾아도 Orca 앱은 앞으로")
        tab = dict(self.S2, tty="ttys003")
        self.assertTrue(cp.session_go(tab, run=runner([(0, b"ok\n")]), platform="darwin"))
        self.assertTrue(cp.session_go(tab, run=runner([(0, b"none\n"), (0, b"")]), platform="darwin"),
                        "탭이 닫혔다 → 앱까지")
        cp.SESSION_AUTOMATION["denied"] = False
        self.addCleanup(cp.SESSION_AUTOMATION.__setitem__, "denied", False)
        self.assertTrue(cp.session_go(tab, run=runner([(1, b""), (0, b"")]), platform="darwin"),
                        "자동화 거절 → 앱까지")
        self.assertTrue(cp.SESSION_AUTOMATION["denied"])
        self.assertEqual(calls[-1], ["/usr/bin/open", "-b", "com.apple.Terminal"])

    def test_old_event_still_brings_a_terminal_forward(self):
        """TOK-120: handle·터미널을 모르는 옛 형식 이벤트도 조용히 끝나지 않는다 — 돌고 있는 터미널 앱을 앞으로."""
        old = {"sid": "o", "state": "done", "since": 1.0, "folder": None, "handle": None, "term": None, "tty": None}
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            rc = 0 if argv[:3] == ["/usr/bin/pgrep", "-xq", "iTerm2"] or argv[0] == "/usr/bin/open" else 1
            return subprocess.CompletedProcess(argv, rc, stdout=b"", stderr=b"")
        self.assertTrue(cp.session_go(old, run=run, platform="darwin", orca=None))
        self.assertEqual(calls[-1], ["/usr/bin/open", "-b", "com.googlecode.iterm2"])
        none = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, stdout=b"", stderr=b"")
        self.assertFalse(cp.session_go(old, run=none, platform="darwin", orca=None), "도는 터미널이 없다")

    def test_finds_orca_without_path(self):
        """TOK-120: 서명된 앱은 GUI 의 짧은 PATH 로 뜬다 — Orca.app 번들 안의 orca 를 찾아야 한다."""
        with tempfile.TemporaryDirectory() as d:
            exe = os.path.join(d, "Applications", "Orca.app", "Contents", "Resources", "bin", "orca")
            places = (exe, "~/nowhere/orca")
            orig = cp.ORCA_CLI_PLACES_MAC
            cp.ORCA_CLI_PLACES_MAC = places
            self.addCleanup(setattr, cp, "ORCA_CLI_PLACES_MAC", orig)
            env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": d}
            self.assertIsNone(cp.find_orca_cli("darwin", env=env, which=lambda n: None,
                                               isfile=lambda p: os.path.isfile(p)))
            os.makedirs(os.path.dirname(exe))
            Path(exe).write_text("#!/bin/sh\n", encoding="utf-8")
            os.chmod(exe, 0o755)
            self.assertEqual(cp.find_orca_cli("darwin", env=env, which=lambda n: None,
                                              isfile=lambda p: os.path.isfile(p)), exe)
        self.assertEqual(orig[0], "/Applications/Orca.app/Contents/Resources/bin/orca")
        self.assertEqual(cp.find_orca_cli("darwin", env={}, which=lambda n: "/x/orca"), "/x/orca", "PATH 가 먼저")
        win = cp.find_orca_cli("win32", env={"LOCALAPPDATA": "C:\\L"}, which=lambda n: None,
                               isfile=lambda p: p.endswith("orca.cmd"))
        self.assertEqual(win, "C:\\L\\Programs\\Orca\\resources\\bin\\orca.cmd")

    def test_one_session_goes_straight_there(self):
        """TOK-120: 하나면 필·말풍선 어디를 눌러도 목록 없이 바로 — 실패해도 목록 하나짜리를 띄우지 않는다."""
        for src, fn in ((APP, "session_jump"), (WIN, "_session_jump")):
            node = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == fn)
            body = ast.get_source_segment(src, node)
            self.assertIn("session_start(", body, fn)
            self.assertNotIn("[one]", body, fn + ": 하나짜리 목록으로 떨어지지 않는다")
        # 필 클릭과 말풍선 클릭이 같은 session_jump 를 부른다
        self.assertEqual(APP.count('state["session_jump"]()'), 2)

    def test_mac_menu_pick_goes(self):
        """TOK-120: 진짜 NSMenu 를 만들어 항목을 누르면 target 의 sessionPick_ 이 그 줄의 세션으로 간다."""
        if sys.platform != "darwin":
            sys.stderr.write("\n[test_session_jump] SKIP: AppKit only on macOS\n")
            self.skipTest("AppKit only on macOS")
        try:
            import objc
            from Foundation import NSObject
        except ImportError:
            if IN_CI:
                raise
            self.skipTest("pyobjc missing")
        picked = []
        rows = [self.S1, self.S2]

        class Picker(NSObject):
            def sessionPick_(self, sender):
                picked.append(rows[int(sender.tag())])
        from AppKit import NSApplication
        NSApplication.sharedApplication()          # 메뉴의 action 은 NSApp 을 거쳐 target 에 간다 — 앱에는 늘 있다
        target = Picker.alloc().init()
        m = cp.build_session_menu(rows, target, 200.0)
        self.assertEqual(m.numberOfItems(), 2)
        m.performActionForItemAtIndex_(1)
        self.assertEqual(picked, [self.S2])
        # 앱의 Handler.sessionPick_ 은 session_pick_row → session_go 로 간다
        self.assertIn("session_pick_row(int(sender.tag()))", APP)
        node = next(n for n in ast.walk(ast.parse(APP)) if isinstance(n, ast.FunctionDef) and n.name == "session_pick_row")
        self.assertIn("session_start(", ast.get_source_segment(APP, node))
        self.assertIn("build_session_menu(rows, handler", APP)
        del objc

    def test_win_menu_pick_goes(self):
        """TOK-120: 진짜 QMenu 의 항목을 trigger() 하면 그 줄의 세션으로 간다."""
        self.assertIn("cp.session_qmenu(self, rows", WIN)
        if sys.platform != "win32":
            sys.stderr.write("\n[test_session_jump] SKIP: Qt menu only on real Windows\n")
            self.skipTest("Qt only on Windows")
        try:
            from PySide6.QtWidgets import QApplication, QMenu
        except ImportError:
            if IN_CI:
                raise
            self.skipTest("PySide6 missing")
        app = QApplication.instance() or QApplication([])
        got = []
        m = cp.session_qmenu(None, [self.S1, self.S2], 200.0, got.append, QMenu)
        acts = m.actions()
        self.assertEqual(len(acts), 2)
        acts[1].trigger()
        self.assertEqual(got, [self.S2])
        del app

    def test_windows_window_search(self):
        procs = {10: (9, "claude.exe"), 9: (8, "pwsh.exe"), 8: (7, "OpenConsole.exe"), 7: (1, "WindowsTerminal.exe"),
                 1: (0, "explorer.exe")}
        self.assertEqual(cp.win_window_for_pid(10, procs, lambda p: [700] if p in (7, 1) else []), 700)
        classic = {10: (9, "claude.exe"), 9: (1, "powershell.exe"), 1: (0, "explorer.exe")}
        self.assertIsNone(cp.win_window_for_pid(10, classic, lambda p: [111]), "explorer 창은 고르지 않는다")
        self.assertEqual(cp.win_window_for_pid(10, classic, lambda p: [111], lambda p: 555 if p == 10 else None), 555)
        loop = {10: (11, "a.exe"), 11: (10, "b.exe")}
        self.assertIsNone(cp.win_window_for_pid(10, loop, lambda p: [1]))
        self.assertTrue(cp.session_go(dict(self.S2, term="WindowsTerminal", tty="p10"), platform="win32", orca=None,
                                      focus=lambda pid: pid == 10))
        self.assertFalse(cp.session_go(dict(self.S2, term="WindowsTerminal", tty="p10"), platform="win32", orca=None,
                                       focus=lambda pid: False))

    def test_list_titles(self):
        cp.set_lang("ko")
        titles = cp.session_list_titles([self.S1, self.S2], now=100.0 + 3 * 60)
        self.assertEqual(titles[0], "proj · 답 기다림 · 3분 전")
        self.assertTrue(titles[1].startswith("Claude Code · 끝남 · "), titles[1])

    def test_where_stays_in_memory(self):
        for name in ("session_go", "session_go_plan", "win_focus_pid"):
            fn = getattr(cp, name)
            src = ast.get_source_segment(APP, next(n for n in ast.walk(ast.parse(APP))
                                                   if isinstance(n, ast.FunctionDef) and n.name == name))
            self.assertNotIn("open(", src.replace("/usr/bin/open", ""), name)
            self.assertNotIn("_dbg(\"session go: step failed\", role, argv", src)

    def test_macos_may_ask_to_automate_terminals(self):
        import plistlib
        for name in ("entitlements.plist", "entitlements-local.plist"):
            ent = plistlib.loads((ROOT / name).read_bytes())
            self.assertIs(ent.get("com.apple.security.automation.apple-events"), True, name)
        for name in ("setup.py", "build_app.sh"):
            self.assertIn("NSAppleEventsUsageDescription", (ROOT / name).read_text(encoding="utf-8"), name)

    def test_release_check_needs_apple_events_text(self):
        """TOK-120: 서명된 릴리스 zip 을 보는 CI 검사가 Info.plist 의 자동화 문구를 요구한다."""
        import importlib.util
        import plistlib
        spec = importlib.util.spec_from_file_location("rmhc", ROOT / "ci" / "release_mac_hardening_check.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "ClaudePet.app"
            (app / "Contents").mkdir(parents=True)
            self.assertTrue(mod.info_plist_problems(str(app)), "Info.plist 없음")
            (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleName": "ClaudePet"}))
            self.assertTrue(mod.info_plist_problems(str(app)), "문구 없음")
            (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"NSAppleEventsUsageDescription": "x"}))
            self.assertEqual(mod.info_plist_problems(str(app)), [])
        self.assertIn("problems = list(info_plist_problems(app))", (ROOT / "ci" / "release_mac_hardening_check.py").read_text(encoding="utf-8"))

    def test_real_machine_jobs_run_the_e2e(self):
        """TOK-120: 실기기 job 이 실제 터미널 e2e 를 돌린다(대역만으로 끝내지 않는다)."""
        wf = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        mac = wf[wf.index("  real-macos:"):wf.index("  real-windows:")]
        win = wf[wf.index("  real-windows:"):]
        self.assertIn("python3 ci/session_jump_e2e.py --app ", mac)      # TOK-127: 소스가 아니라 빌드된 .app
        self.assertIn("needs: macos-bundle", mac)
        self.assertIn("python ci/session_jump_e2e.py", win)

    def test_wiring(self):
        for src, pre in ((APP, ""), (WIN, "cp.")):
            self.assertIn(pre + "session_bubble_text(", src)
            self.assertIn(pre + "session_jump_plan(", src)
            self.assertIn(pre + "session_go(", src)
            self.assertIn("session_list_titles(" if not pre else "cp.session_qmenu(", src)
            self.assertIn(pre + "wait_hooks_recheck(", src)
            self.assertIn(pre + "SESSION_AUTOMATION", src)


class Hook(unittest.TestCase):
    def test_command_sends_handle_and_terminal(self):
        for plat in ("darwin", "win32"):
            c = cp.wait_hook_command("wait", plat)
            self.assertIn("tokenpet2", c)
            self.assertIn("ORCA_TERMINAL_HANDLE", c)
            self.assertIn("WT_SESSION" if plat == "win32" else "TERM_PROGRAM", c)
            self.assertIn("ParentProcessId" if plat == "win32" else "ps -o tty=", c)
            self.assertIn(cp.WAIT_HOOK_MARK, c)
        # Windows 의 미리보기가 설정 창 높이에 들어가야 한다(TOK-116 실측) — 명령이 다시 불어나지 않게.
        self.assertLessEqual(len(cp.wait_hook_command("wait", "win32")), 560)

    def _run_sh(self, env_extra):
        if sys.platform == "win32" or not os.path.exists("/usr/bin/nc"):
            self.skipTest("POSIX sh + nc")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        s.settimeout(5)
        self.addCleanup(s.close)
        port = s.getsockname()[1]
        env = {"PATH": "/usr/bin:/bin", "HOME": tempfile.gettempdir()}
        env.update(env_extra)
        r = subprocess.run(["/bin/sh", "-c", cp.wait_hook_command("wait", "darwin", port)],
                           input=b'{"session_id":"sid-1","cwd":"/x"}', env=env, timeout=10)
        self.assertEqual(r.returncode, 0)
        return s.recv(512).decode()

    def test_real_sh_sends_the_handle(self):
        got = self._run_sh({"ORCA_TERMINAL_HANDLE": "term_abc_1", "TERM_PROGRAM": "iTerm.app"})
        msg = cp.parse_wait_message(got.encode())
        self.assertEqual(msg[:4], ("wait", "sid-1", "term_abc_1", "iTerm.app"), got)

    def test_real_sh_drops_a_bad_handle(self):
        got = self._run_sh({"ORCA_TERMINAL_HANDLE": "term_x; touch /tmp/pwn", "TERM_PROGRAM": "a b$(x)"})
        self.assertTrue(got.startswith("tokenpet2 wait sid-1 - abx "), got)
        self.assertIsNotNone(cp.parse_wait_message(got.encode()))

    def test_upgrade_replaces_only_our_old_lines(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "settings.json")
        old_cmd = "printf 'tokenpet1 wait %s' x; exit 0 # " + cp.WAIT_HOOK_MARK
        text = ('{\n  "model": "x",\n  "hooks": {\n    "Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]},'
                ' {"hooks": [{"type": "command", "command": ' + json.dumps(old_cmd) + ', "async": true}]}]\n  }\n}\n')
        Path(path).write_text(text, encoding="utf-8")
        rt = {"wait_alert": True, "session_beta": True}
        self.assertTrue(cp.upgrade_wait_hooks(rt, path=path, platform="darwin"))
        new = Path(path).read_text(encoding="utf-8")
        self.assertNotIn("tokenpet1", new)
        self.assertIn("tokenpet2", new)
        self.assertIn('{"hooks": [{"type": "command", "command": "echo mine"}]}', new)
        self.assertTrue(new.startswith('{\n  "model": "x",\n  "hooks": {\n    "Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}'))
        self.assertFalse(cp.upgrade_wait_hooks(rt, path=path, platform="darwin"), "이미 새 형식이면 쓰지 않는다")
        before = Path(path).read_bytes()
        self.assertFalse(cp.upgrade_wait_hooks({}, path=path, platform="darwin"), "꺼져 있으면 손대지 않는다")
        self.assertEqual(Path(path).read_bytes(), before)


# ── 필의 대기·완료 글자와 말풍선이 잘리지 않는다: 진짜 글꼴로 잰다(test_usage_bubble 과 같은 자) ──
def _texts():
    keep = cp.L["lang"]
    try:
        out = []
        for lang in LANGS:
            cp.set_lang(lang)
            out += [(lang, "wait_n", cp.t("wait_n").format(n=12)), (lang, "done_n", cp.t("done_n").format(n=12)),
                    (lang, "both", cp.t("wait_n").format(n=12) + cp.SUMMARY_SEP + cp.t("done_n").format(n=12)),
                    (lang, "bubble_wait", cp.session_bubble_text(["x" * cp.WAIT_FOLDER_MAX], [])),
                    (lang, "bubble_done", cp.session_bubble_text([], ["x" * cp.WAIT_FOLDER_MAX])),
                    (lang, "bubble_many", cp.session_bubble_text(["a", "b"], ["c", "d"]))]
        return out
    finally:
        cp.set_lang(keep)


FONT = ROOT / "fonts" / "Pretendard-SemiBold.ttf"
ROOM = None


def _room():
    return cp.SESSION_BUBBLE_MAX_W - 2 * cp.PILL_PAD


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
    def test_texts_fit(self):
        if sys.platform != "darwin":
            sys.stderr.write("\n[test_session_jump] SKIP: AppKit only on macOS\n")
            self.skipTest("AppKit only on macOS")
        try:
            from AppKit import NSFont, NSAttributedString, NSFontAttributeName
        except ImportError:
            if IN_CI:
                raise
            self.skipTest("pyobjc missing")
        _register_font_ctypes(FONT)
        font = NSFont.fontWithName_size_("Pretendard-SemiBold", 11)
        self.assertIsNotNone(font, "Pretendard 를 등록하지 못했다 — 잴 수 없다")
        bad = []
        for lang, name, text in _texts():
            w = NSAttributedString.alloc().initWithString_attributes_(text, {NSFontAttributeName: font}).size().width
            if w > _room():
                bad.append((lang, name, round(w, 1), _room()))
        self.assertEqual(bad, [])


class FitsOnWindows(unittest.TestCase):
    def test_texts_fit(self):
        if sys.platform != "win32":
            sys.stderr.write("\n[test_session_jump] SKIP: Qt only on real Windows\n")
            self.skipTest("Qt only on Windows")
        try:
            from PySide6.QtWidgets import QApplication
            from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF
        except ImportError:
            if IN_CI:
                raise
            self.skipTest("PySide6 missing")
        app = QApplication.instance() or QApplication([])
        fams = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(FONT)))
        self.assertTrue(fams)
        f = QFont(fams[0])
        f.setPointSizeF(11)
        fm = QFontMetricsF(f)
        bad = [(lang, name, round(fm.horizontalAdvance(t), 1), _room())
               for lang, name, t in _texts() if fm.horizontalAdvance(t) > _room()]
        self.assertEqual(bad, [])
        del app


if __name__ == "__main__":
    unittest.main()
