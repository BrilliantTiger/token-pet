"""TOK-127 — 나중에 끝난 세션으로도 간다, 그리고 대기·완료 표시는 베타(기본 꺼짐)다 (연규님 2026-12-22).

  * Orca 프로필(CLAUDE_CONFIG_DIR = …/orca/claude-profiles/<id>/home)로 도는 Claude Code 는 ~/.claude/settings.json 의
    훅을 읽지 않는다. 그래서 그 세션은 끝나도 앱에 아무것도 오지 않았다. 훅은 앱이 아는 설정 파일 전부에 넣고 뺀다.
  * 새 프로필이 생기면 다음 확인 때 넣는다. 다른 글자는 그대로다.
  * 보이는 세션인데 갈 곳(handle)이 없거나 그 터미널이 닫혔으면: 기록의 cwd 로 Orca 탭을 찾고, 못 찾으면 모른다고 말한다.
  * session_beta 가 꺼져 있으면(기본) 필·말풍선·메뉴·이동 모두 없다. 켜면 보이고, 끄면 사라진다.

임시 폴더만 쓴다 — 진짜 ~/.claude 와 Orca 프로필은 열지 않는다.
"""
import ast
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if sys.platform == "win32":
    from windows.win_core import import_core  # noqa: E402
    cp = import_core()
else:
    import claude_pet as cp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / "claude_pet.py").read_text(encoding="utf-8")
WIN = (ROOT / "windows" / "claude_pet_win.py").read_text(encoding="utf-8")
ON = {"session_beta": True, "wait_alert": True, "done_alert": True}


class TempHome(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        os.makedirs(os.path.join(self.home, ".claude"))
        self.primary = os.path.join(self.home, ".claude", "settings.json")
        self.orca = (os.path.join(self.home, "AppData", "Roaming", "orca") if sys.platform == "win32"
                     else os.path.join(self.home, "Library", "Application Support", "orca"))
        env = {"CLAUDE_CONFIG_DIR": "", "APPDATA": os.path.join(self.home, "AppData", "Roaming")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        real = os.path.expanduser
        p = mock.patch.object(cp.os.path, "expanduser",
                              lambda s: self.home + s[1:] if s == "~" or s.startswith("~/") else real(s))
        p.start()
        self.addCleanup(p.stop)

    def profile(self, name, text=None):
        d = os.path.join(self.orca, "claude-profiles", name, "home")
        os.makedirs(d)
        p = os.path.join(d, "settings.json")
        if text is not None:
            Path(p).write_text(text, encoding="utf-8")
        return p


class EverySettingsFile(TempHome):
    def test_paths(self):
        self.assertEqual(cp.claude_settings_paths(), [self.primary])
        b, a = self.profile("b"), self.profile("a")
        Path(self.orca, "claude-profiles", "selected-host").write_text("x")      # 프로필이 아닌 파일
        other = os.path.join(self.home, "cfg")
        os.makedirs(other)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": other}):
            self.assertEqual(cp.claude_settings_paths(),
                             [self.primary, os.path.join(other, "settings.json"), a, b])
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": os.path.dirname(a)}):
            self.assertEqual(cp.claude_settings_paths(), [self.primary, a, b], "같은 파일은 한 번만")

    def test_on_puts_the_lines_everywhere_and_off_restores_the_bytes(self):
        text = '{\n  "model": "x",\n  "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}\n}\n'
        a, b = self.profile("a", text), self.profile("b", "{}\n")
        Path(self.primary).write_text(text, encoding="utf-8")
        self.assertIsNone(cp.wait_hooks_save({}, dict(ON)))
        for p in (self.primary, a, b):
            self.assertTrue(cp.wait_hooks_installed(p), p)
        self.assertIn("echo mine", Path(a).read_text(encoding="utf-8"))
        self.assertIsNone(cp.wait_hooks_save(dict(ON), dict(ON, session_beta=False)))
        self.assertEqual(Path(self.primary).read_text(encoding="utf-8"), text)
        self.assertEqual(Path(a).read_text(encoding="utf-8"), text)
        self.assertEqual(Path(b).read_text(encoding="utf-8"), "{}\n")

    def test_a_broken_profile_file_is_left_alone_and_does_not_block(self):
        a, b = self.profile("a", "{oops"), self.profile("b", "{}\n")
        self.assertIsNone(cp.wait_hooks_save({}, dict(ON)))
        self.assertEqual(Path(a).read_text(encoding="utf-8"), "{oops")
        self.assertTrue(cp.wait_hooks_installed(b))

    def test_a_new_profile_gets_the_lines_at_the_next_check(self):
        self.assertIsNone(cp.wait_hooks_save({}, dict(ON)))
        a = self.profile("a", "{}\n")
        self.assertTrue(cp.upgrade_wait_hooks(dict(ON)))
        self.assertTrue(cp.wait_hooks_installed(a))
        self.assertFalse(cp.upgrade_wait_hooks(dict(ON)), "다 있으면 쓰지 않는다")

    def test_the_check_does_nothing_when_off_or_when_the_user_took_the_lines_out(self):
        a = self.profile("a", "{}\n")
        self.assertFalse(cp.upgrade_wait_hooks({"wait_alert": True}), "베타가 꺼져 있다")
        self.assertFalse(cp.upgrade_wait_hooks(dict(ON)), "~/.claude 에 우리 줄이 없다")
        self.assertEqual(Path(a).read_text(encoding="utf-8"), "{}\n")

    def test_recheck_is_periodic(self):
        st, calls = {}, []
        with mock.patch.object(cp, "upgrade_wait_hooks", lambda rt: calls.append(1)):
            self.assertFalse(cp.wait_hooks_recheck(st, {}, 0.0))
            for now, want in ((0.0, True), (1.0, False), (cp.WAIT_HOOK_RECHECK_SEC + 1.0, True)):
                th = cp.wait_hooks_recheck(st, dict(ON), now)
                self.assertEqual(bool(th), want, now)
                if th:
                    th.join(5)
        self.assertEqual(len(calls), 2)

    def test_uninstall_path_removes_from_every_file(self):
        a = self.profile("a", "{}\n")
        cp.install_wait_hooks()
        self.assertTrue(cp.wait_hooks_installed(a))
        self.assertEqual(cp.remove_wait_hooks(), (True, None))
        self.assertFalse(cp.wait_hooks_installed(a) or cp.wait_hooks_installed(self.primary))

    def test_the_settings_text_says_how_many_files(self):
        for lang in cp.SUPPORTED_LANGS:
            self.assertIn("{n}", cp.TR[lang]["s_wait_note"], lang)


class Beta(unittest.TestCase):
    def test_off_by_default_even_for_someone_who_had_the_alerts_on(self):
        tree = ast.parse(APP)
        rt = next(n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "RUNTIME")
        d = {k.value: v for k, v in zip(rt.value.keys, rt.value.values)}
        self.assertIs(d["session_beta"].value, False)
        self.assertIn("session_beta", cp.SETTINGS_OWNED_KEYS)
        self.assertIn("session_beta", cp._RUNTIME_CONFIG_KEYS)
        self.assertEqual(cp.session_alerts_on({"wait_alert": True, "done_alert": True}), (False, False))
        self.assertFalse(cp.wait_hooks_wanted({"wait_alert": True, "done_alert": True}))

    def test_on_shows_and_off_hides_what_the_hooks_reported(self):
        b = cp.WaitBoard()
        b.note("done", "s1", 0.0, handle="term_1", term="Orca")
        b.note("wait", "s2", 0.0, handle="term_2", term="Orca")
        now = cp.WAIT_GRACE_SEC + 1.0
        for beta, want in ((True, (1, 1)), ("false", (0, 0)), (False, (0, 0)), (True, (1, 1))):
            w, d = cp.session_alerts_on(dict(ON, session_beta=beta))
            self.assertEqual(b.counts(now, done_on=d, wait_on=w), want, beta)
            self.assertEqual(len(b.sessions(now, done_on=d, wait_on=w, resolve=lambda s: None)), sum(want))
        w, d = cp.session_alerts_on(dict(ON, session_beta=False))
        st = b.step(now, done_on=d, wait_on=w)
        self.assertEqual((st["wait"], st["done"], st["new_wait"], st["new_done"], st["wave"], st["jump"]),
                         (0, 0, [], [], False, False))
        self.assertIsNone(cp.session_jump_plan(b.sessions(now, done_on=d, wait_on=w, resolve=lambda s: None)))

    def test_turning_it_on_with_neither_alert_ticked_turns_both_on(self):
        base = {"api_budget": "0", "codex_budget": "0"}
        plan, err = cp.plan_settings_save({}, dict(base, session_beta=True, wait_alert=False, done_alert=False))
        self.assertIsNone(err)
        self.assertEqual([plan["updates"][k] for k in ("session_beta", "wait_alert", "done_alert")], [True] * 3)
        plan, _ = cp.plan_settings_save({}, dict(base, session_beta=True, wait_alert=False, done_alert=True))
        self.assertEqual([plan["updates"][k] for k in ("wait_alert", "done_alert")], [False, True])
        plan, _ = cp.plan_settings_save({"session_beta": True}, dict(base, session_beta=True, wait_alert=False, done_alert=False))
        self.assertEqual([plan["updates"][k] for k in ("wait_alert", "done_alert")], [False, False], "이미 켜져 있던 베타")

    def test_labels_say_beta_in_four_languages(self):
        self.assertIn(("session_beta", "check", "s_session_beta"), [r[:3] for r in cp.ALERTS_TAB_LAYOUT])
        for lang in cp.SUPPORTED_LANGS:
            self.assertIn("Beta", cp.TR[lang]["s_session_beta"], lang)
            self.assertTrue(cp.TR[lang]["sess_where_unknown"].strip(), lang)
        self.assertEqual(cp.TR["ko"]["s_wait_sec"], "베타")

    def test_both_ports_go_through_the_one_switch(self):
        for src, pre in ((APP, ""), (WIN, "cp.")):
            self.assertIn(pre + "session_alerts_on(", src)
            self.assertIn(pre + "wait_hooks_recheck(", src)
            self.assertIn('t("s_session_beta")', src)
            self.assertIn("locate=" + pre + "wait_session_place", src)
            self.assertIn('t("sess_where_unknown")', src)
        gui = APP[APP.index("def run_gui("):]
        for src in (gui, WIN):
            for key in ("wait_alert", "done_alert"):          # 체크 칸을 채울 때 말고는 직접 읽지 않는다
                self.assertEqual(src.count('RUNTIME.get("%s")' % key) + src.count('R.get("%s")' % key), 1, key)


def _term(handle, path, agent="claude", live=True):
    return {"handle": handle, "worktreePath": path, "agentIdentity": agent, "connected": live,
            "verdict": "live" if live else "exited"}


class WhereIsIt(unittest.TestCase):
    ROW = {"sid": "s1", "handle": None, "term": "Orca", "tty": None}

    def run_with(self, row, terms, cwd="/w/b", switch_rc=None, entry="cli"):
        calls, said = [], []
        switch_rc = switch_rc or {}

        def run(argv, **_kw):
            calls.append(list(argv))
            if "list" in argv:
                return types.SimpleNamespace(returncode=0, stdout=json.dumps({"result": {"terminals": terms}}).encode())
            rc = switch_rc.get(argv[-1], 0) if "switch" in argv else 0
            return types.SimpleNamespace(returncode=rc, stdout=b"")
        ok = cp.session_go(row, run=run, platform="darwin", orca="/o/orca", locate=lambda sid: (cwd, entry),
                           unknown=lambda: said.append(1))
        return ok, [c[-1] for c in calls if "switch" in c], said

    def test_pure_match(self):
        terms = [_term("a", "/w/a"), _term("b", "/w/b"), _term("sh", "/w/b", agent=None), _term("x", "/w/b", live=False)]
        self.assertEqual(cp.orca_terminal_for_cwd(terms, "/w/b"), "b")
        self.assertEqual(cp.orca_terminal_for_cwd(terms, "/w/b/sub"), "b")
        self.assertIsNone(cp.orca_terminal_for_cwd(terms, "/w/bb"), "이름이 앞부분만 같은 폴더")
        self.assertIsNone(cp.orca_terminal_for_cwd(terms + [_term("b2", "/w/b")], "/w/b"), "둘이면 고르지 않는다")
        self.assertEqual(cp.orca_terminal_for_cwd(terms + [_term("deep", "/w/b/sub")], "/w/b/sub/x"), "deep")
        self.assertIsNone(cp.orca_terminal_for_cwd(terms, None))

    def test_no_handle_is_found_by_folder(self):
        self.assertEqual(self.run_with(self.ROW, [_term("a", "/w/a"), _term("b", "/w/b")]), (True, ["b"], []))

    def test_no_handle_and_not_found_says_so(self):
        ok, switched, said = self.run_with(self.ROW, [_term("a", "/w/a")])
        self.assertEqual((switched, said), ([], [1]))
        _ok, switched, said = self.run_with(self.ROW, [_term("b", "/w/b"), _term("b2", "/w/b")])
        self.assertEqual((switched, said), ([], [1]), "후보가 둘이면 아무 데나 가지 않는다")

    def test_a_closed_terminal_is_looked_up_once_more(self):
        row = dict(self.ROW, handle="gone")
        self.assertEqual(self.run_with(row, [_term("b", "/w/b")], switch_rc={"gone": 1}), (True, ["gone", "b"], []))
        _ok, switched, said = self.run_with(row, [], switch_rc={"gone": 1})
        self.assertEqual((switched, said), (["gone"], [1]))

    def test_a_working_handle_is_used_as_is(self):
        row = dict(self.ROW, handle="mine")
        self.assertEqual(self.run_with(row, [_term("b", "/w/b")]), (True, ["mine"], []))

    def test_cwd_comes_from_the_transcript(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "p"))
            Path(d, "p", "sid-1.jsonl").write_text(json.dumps({"cwd": "/w/a"}) + "\n" + json.dumps({"cwd": "/w/b"}) + "\n")
            self.assertEqual(cp.wait_session_place("sid-1", [d]), ("/w/b", None))
            self.assertEqual(cp.wait_session_folder("sid-1", [d]), "b")
            self.assertIsNone(cp.wait_session_place("../sid-1", [d]))


class DesktopApp(unittest.TestCase):
    """연규님의 llmwiki 세션: Claude 데스크톱 앱의 예약 실행 — handle·TERM_PROGRAM 이 없다. v1.4.1 은 이 행을 "돌고 있는
    첫 터미널 앱"(Orca)으로 보냈다. 이제는 Claude.app 으로만 간다."""
    CLAUDE = ["/usr/bin/open", "-b", "com.anthropic.claudefordesktop"]

    def go(self, row, locate=None, platform="darwin", focus=None):
        calls, said = [], []
        ok = cp.session_go(row, run=lambda a, **k: calls.append(list(a)) or types.SimpleNamespace(returncode=0, stdout=b""),
                           platform=platform, orca="/o/orca", locate=locate, unknown=lambda: said.append(1), focus=focus)
        return ok, calls, said

    def test_goes_to_the_desktop_app_only(self):
        for term in ("claude-desktop", "claude-desktop1"):
            row = {"sid": "s", "handle": None, "term": term, "tty": None}
            self.assertEqual(self.go(row, locate=lambda sid: ("/w/b", "claude-desktop")), (True, [self.CLAUDE], []), term)

    def test_an_old_hook_line_is_recognised_by_the_transcript(self):
        row = {"sid": "s", "handle": None, "term": None, "tty": None}
        self.assertEqual(self.go(row, locate=lambda sid: ("/w/b", "claude-desktop")), (True, [self.CLAUDE], []))

    def test_windows_brings_the_desktop_window(self):
        row = {"sid": "s", "handle": "term_x", "term": "claude-desktop", "tty": "p10"}
        self.assertEqual(self.go(row, platform="win32", focus=lambda pid: pid == 10), (True, [], []))
        self.assertEqual(self.go(row, platform="win32", focus=lambda pid: False), (False, [], [1]))
        procs = {10: (9, "claude.exe"), 9: (1, "Claude.exe"), 1: (0, "explorer.exe")}
        self.assertEqual(cp.win_window_for_pid(10, procs, lambda p: [900] if p == 9 else []), 900)

    def test_mixed_with_orca_sessions_each_goes_to_its_own(self):
        b = cp.WaitBoard()
        for i, m in enumerate(("done a term_a Orca ttys001", "done d - claude-desktop1 -", "done b term_b Orca ttys002",
                               "wait e - claude-desktop -")):
            k, sid, h, term, tty = cp.parse_wait_message(("tokenpet2 " + m).encode())
            b.note(k, sid, float(i), handle=h, term=term, tty=tty)
        rows = b.sessions(20.0, done_on=True, wait_on=True, resolve=lambda sid: "proj")
        self.assertEqual([r["sid"] for r in rows], ["e", "b", "d", "a"])
        got = {r["sid"]: self.go(r)[1][0][-1] for r in rows}
        self.assertEqual(got, {"a": "term_a", "b": "term_b", "d": self.CLAUDE[-1], "e": self.CLAUDE[-1]})

    def test_the_list_marks_scheduled_runs(self):
        keep = cp.L["lang"]
        self.addCleanup(cp.set_lang, keep)
        cp.set_lang("ko")
        rows = [{"folder": "p", "state": "done", "since": 0.0, "term": "claude-desktop1"},
                {"folder": "p", "state": "done", "since": 0.0, "term": "claude-desktop"}]
        self.assertEqual(cp.session_list_titles(rows, 1.0), ["p · 예약 · 끝남 · 방금", "p · 끝남 · 방금"])

    def test_the_real_hook_says_so(self):
        """진짜 셸로 훅을 돌린다 — 물려받은 handle·TERM_PROGRAM 이 있어도 데스크톱 세션이면 버린다."""
        win = sys.platform == "win32"
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(s.close)
        s.bind(("127.0.0.1", 0))
        s.settimeout(30)
        cmd = cp.wait_hook_command("done", None if win else "darwin", s.getsockname()[1])
        argv = ["powershell", "-NoProfile", "-Command", cmd] if win else ["/bin/sh", "-c", cmd]
        for extra, handle, term in (({"CLAUDE_CODE_ENTRYPOINT": "claude-desktop", "CLAUDE_CODE_HOST_SCHEDULED_RUN": "1"}, None, "claude-desktop1"),
                                    ({"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}, None, "claude-desktop"),
                                    ({"CLAUDE_CODE_ENTRYPOINT": "cli"}, "term_x", None if win else "Orca")):
            env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "WT_"))}
            env.update({"ORCA_TERMINAL_HANDLE": "term_x", "TERM_PROGRAM": "Orca"}, **extra)
            r = subprocess.run(argv, input=b'{"session_id":"sid-1","cwd":"/x"}', env=env, timeout=60)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(cp.parse_wait_message(s.recv(512))[:4], ("done", "sid-1", handle, term), extra)

    def test_users_of_the_older_line_get_the_new_one(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            cp.install_wait_hooks(p, "darwin")
            new = Path(p).read_text(encoding="utf-8")
            Path(p).write_text(new.replace("claude-desktop", "old"), encoding="utf-8")
            self.assertTrue(cp.upgrade_wait_hooks(dict(ON), path=p, platform="darwin"))
            self.assertEqual(json.loads(Path(p).read_text(encoding="utf-8")), json.loads(new))


class EveryRowGoesToItsOwn(unittest.TestCase):
    def test_four_sessions_stacked(self):
        """동시에 떠 있던 네 세션이 차례로 끝났다 — 같은 폴더 둘 포함. 어느 줄을 골라도 그 줄의 터미널로만 간다."""
        b = cp.WaitBoard()
        for i in range(4):
            m = cp.parse_wait_message(("tokenpet2 done sid-%d term_%d Orca ttys00%d" % (i, i, i)).encode())
            b.note(m[0], m[1], float(i), handle=m[2], term=m[3], tty=m[4])
        rows = b.sessions(5.0, done_on=True, wait_on=True, resolve=lambda sid: "same")
        self.assertEqual([r["sid"] for r in rows], ["sid-3", "sid-2", "sid-1", "sid-0"])
        for _round in range(2):
            for r in rows:
                got = []
                cp.session_go(r, run=lambda a, **k: got.append(a) or types.SimpleNamespace(returncode=0, stdout=b""),
                              platform="darwin", orca="/o/orca")
                self.assertEqual(got[0][-1], "term_" + r["sid"][-1])


if __name__ == "__main__":
    unittest.main()
