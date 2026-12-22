"""TOK-95 — Claude Code 승인 대기·작업 끝 알림(훅).

지키는 것:
  * 켤 때만 ~/.claude/settings.json 의 "hooks" 에 Token Pet 줄을 넣고, 끄거나 완전 삭제할 때 그 줄만 뺀다.
    다른 훅·설정은 바이트 단위로 그대로다(넣었다 빼면 원래 파일과 바이트가 같다).
  * 훅 → 앱 통로는 Claude Code 를 막거나 늦추지 않는다: 모든 훅이 async 이고, 명령은 받는 쪽이 없거나
    입력이 엉망이어도 0 으로 곧 끝난다.
  * 앱으로 가는 것은 이벤트 종류와 세션 구분 값뿐이다. 세션 값은 메모리에서만 센다.
  * 10초 안에 풀린 대기는 보이지 않는다. 작업 끝 알림은 기본 꺼짐.
  * macOS 와 Windows 가 같은 코어를 쓴다(Windows 의 명령은 진짜 Windows CI 에서 PowerShell 로 돌린다).

진짜 ~/.claude/settings.json 은 읽지도 쓰지도 않는다 — 모든 경로는 임시 폴더다.
"""
import ast
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if sys.platform == "win32":
    from windows.win_core import import_core  # noqa: E402
    claude_pet = import_core()
else:
    import claude_pet  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cp = claude_pet
SID = "0b7f3c2e-9a51-4d7e-8c11-2f6a5b9e4d10"
EVENTS = ("PermissionRequest", "Notification", "PostToolBatch", "UserPromptSubmit",
          "Interrupt", "StopFailure", "Stop", "SessionEnd")


def _read(p):
    with open(p, "rb") as f:
        return f.read()


def _write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="tokenpet-hooks-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.path = cp.claude_settings_path(home=self.home)


class HookPlan(unittest.TestCase):
    def test_settings_path_is_under_the_given_home(self):
        self.assertEqual(cp.claude_settings_path(home="/x/y"),
                         os.path.join("/x/y", ".claude", "settings.json"))

    def test_events_and_kinds(self):
        got = [(e, k) for e, _m, k in cp.WAIT_HOOK_EVENTS]
        self.assertEqual([e for e, _k in got], list(EVENTS))
        kinds = dict(got)
        self.assertEqual(kinds["PermissionRequest"], "wait")
        self.assertEqual(kinds["Notification"], "wait")
        self.assertEqual(kinds["Stop"], "done")
        self.assertEqual(kinds["SessionEnd"], "end")
        for e in ("PostToolBatch", "UserPromptSubmit", "Interrupt", "StopFailure"):
            self.assertEqual(kinds[e], "resume")
        matcher = dict((e, m) for e, m, _k in cp.WAIT_HOOK_EVENTS)["Notification"]
        self.assertEqual(set(matcher.split("|")),
                         {"permission_prompt", "elicitation_dialog", "elicitation_url_dialog"})

    def test_every_handler_is_async_short_and_marked(self):
        for plat in ("darwin", "win32"):
            groups = cp.wait_hook_groups(plat)
            self.assertEqual([e for e, _g in groups], list(EVENTS))
            for _e, g in groups:
                self.assertEqual(len(g["hooks"]), 1)
                h = g["hooks"][0]
                self.assertEqual(h["type"], "command")
                self.assertIs(h["async"], True, "Claude Code must never wait for this hook")
                self.assertLessEqual(h["timeout"], 10)
                self.assertIn(cp.WAIT_HOOK_MARK, h["command"])
                self.assertNotIn("args", h)
                self.assertNotIn("onFailure", h)
                if plat == "win32":
                    self.assertEqual(h["shell"], "powershell")
                else:
                    self.assertNotIn("shell", h)

    def test_mac_command_uses_absolute_tools_and_no_app_path(self):
        cmd = cp.wait_hook_command("wait", "darwin")
        for tool in ("/usr/bin/grep", "/usr/bin/head", "/usr/bin/sed", "/usr/bin/nc"):
            self.assertIn(tool, cmd)
        self.assertTrue(cmd.rstrip().split("#")[0].rstrip().endswith("exit 0"))
        for bad in (".app", "ClaudePet", "transcript", "cwd", "tool_input", "message"):
            self.assertNotIn(bad, cmd)

    def test_windows_command_sends_only_kind_and_session(self):
        cmd = cp.wait_hook_command("done", "win32")
        self.assertIn("UdpClient", cmd)
        self.assertIn('"tokenpet2 done $s $h $g p$y"', cmd)   # TOK-118: 세션 뒤에 도는 곳
        self.assertIn("exit 0", cmd)
        for bad in ("transcript", "cwd", "tool_input", "message"):
            self.assertNotIn(bad, cmd)

    def test_unknown_kind_is_refused(self):
        with self.assertRaises(ValueError):
            cp.wait_hook_command("prompt", "darwin")

    def test_preview_shows_every_event_and_the_command(self):
        text = cp.wait_hook_preview("darwin")
        for e in EVENTS:
            self.assertIn(e, text)
        self.assertIn("settings.json", text)
        self.assertIn("/usr/bin/nc", text)


ORIGINALS = {
    "empty": b"{}",
    "empty_spaced": b"{ }\n",
    "pretty_no_hooks": (b'{\n  "permissions": {\n    "allow": ["Bash(ls:*)"]\n  },\n'
                        b'  "env": {"FOO": "1"},\n  "model": "opus"\n}\n'),
    "user_hooks_same_events": (
        b'{\n  "hooks": {\n    "Stop": [\n      {\n        "hooks": [\n          {"type": "command", '
        b'"command": "say done"}\n        ]\n      }\n    ],\n    "PreToolUse": [\n      {"matcher": "Bash", '
        b'"hooks": [{"type": "command", "command": "./guard.sh"}]}\n    ]\n  },\n  "theme": "dark"\n}\n'),
    "user_hooks_other_events": (b'{"hooks":{"PreToolUse":[{"matcher":"Edit","hooks":'
                                b'[{"type":"command","command":"fmt"}]}]},"x":1}'),
    "crlf_unicode": ('{\r\n  "statusLine": {"type": "command", "command": "echo 세션"},\r\n'
                     '  "hooks": {\r\n    "Notification": [\r\n      {"hooks": [{"type": "command", '
                     '"command": "afplay ding.aiff"}]}\r\n    ]\r\n  }\r\n}\r\n').encode("utf-8"),
    "numbers_and_literals": b'{"a": -1.5e3, "b": true, "c": null, "d": [1, 2, {"e": "\\"q\\""}]}',
    "bom": b"\xef\xbb\xbf" + b'{\n  "model": "sonnet"\n}\n',
}


class SettingsEdit(_Tmp):
    def _ours(self, data):
        obj = json.loads(data.decode("utf-8-sig"))
        found = []
        for ev, arr in (obj.get("hooks") or {}).items():
            for g in arr:
                for h in g.get("hooks", []):
                    if cp.WAIT_HOOK_MARK in h.get("command", ""):
                        found.append(ev)
        return obj, found

    def test_install_then_remove_restores_the_exact_bytes(self):
        for name, original in ORIGINALS.items():
            with self.subTest(name):
                _write(self.path, original)
                ok, err = cp.install_wait_hooks(self.path, "darwin")
                self.assertEqual((ok, err), (True, None))
                after = _read(self.path)
                obj, found = self._ours(after)
                self.assertEqual(sorted(found), sorted(EVENTS))
                self.assertTrue(cp.wait_hooks_installed(self.path))
                # 사용자 것은 내용이 그대로 남아 있다
                before = json.loads(original.decode("utf-8-sig"))
                for k, v in before.items():
                    if k != "hooks":
                        self.assertEqual(obj[k], v)
                for ev, arr in (before.get("hooks") or {}).items():
                    self.assertEqual(obj["hooks"][ev][:len(arr)], arr)
                ok, err = cp.remove_wait_hooks(self.path)
                self.assertEqual((ok, err), (True, None))
                self.assertEqual(_read(self.path), original)
                self.assertFalse(cp.wait_hooks_installed(self.path))

    def test_install_twice_is_the_same_as_once(self):
        _write(self.path, ORIGINALS["user_hooks_same_events"])
        cp.install_wait_hooks(self.path, "darwin")
        once = _read(self.path)
        st = os.stat(self.path).st_mtime_ns
        cp.install_wait_hooks(self.path, "darwin")
        self.assertEqual(_read(self.path), once)
        self.assertEqual(os.stat(self.path).st_mtime_ns, st, "an unchanged file must not be rewritten")

    def test_reinstall_replaces_an_old_version_of_our_lines(self):
        _write(self.path, ORIGINALS["pretty_no_hooks"])
        cp.install_wait_hooks(self.path, "darwin", port=40001)
        cp.install_wait_hooks(self.path, "darwin")
        data = _read(self.path)
        self.assertNotIn(b"40001", data)
        _obj, found = self._ours(data)
        self.assertEqual(sorted(found), sorted(EVENTS))
        cp.remove_wait_hooks(self.path)
        self.assertEqual(_read(self.path), ORIGINALS["pretty_no_hooks"])

    def test_missing_file_is_created_and_remove_leaves_an_empty_object(self):
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(cp.install_wait_hooks(self.path, "win32"), (True, None))
        obj, found = self._ours(_read(self.path))
        self.assertEqual(sorted(found), sorted(EVENTS))
        self.assertEqual(set(obj), {"hooks"})
        cp.remove_wait_hooks(self.path)
        self.assertEqual(json.loads(_read(self.path)), {})

    def test_remove_without_file_or_lines_writes_nothing(self):
        self.assertEqual(cp.remove_wait_hooks(self.path), (True, None))
        self.assertFalse(os.path.exists(self.path))
        _write(self.path, ORIGINALS["pretty_no_hooks"])
        st = os.stat(self.path).st_mtime_ns
        self.assertEqual(cp.remove_wait_hooks(self.path), (True, None))
        self.assertEqual(os.stat(self.path).st_mtime_ns, st)

    def test_invalid_files_are_refused_and_left_alone(self):
        bad = {
            "comment": b'{\n  // mine\n  "model": "x"\n}\n',
            "trailing_comma": b'{"a": 1,}',
            "root_array": b"[]",
            "hooks_not_object": b'{"hooks": []}',
            "event_not_array": b'{"hooks": {"Stop": {}}}',
            "duplicate_hooks": b'{"hooks": {}, "hooks": {}}',
            "garbage": b"not json",
        }
        for name, data in bad.items():
            with self.subTest(name):
                _write(self.path, data)
                self.assertEqual(cp.install_wait_hooks(self.path, "darwin"), (False, "invalid"))
                self.assertEqual(_read(self.path), data)
                if name not in ("hooks_not_object", "event_not_array"):
                    self.assertEqual(cp.remove_wait_hooks(self.path), (False, "invalid"))
                    self.assertEqual(_read(self.path), data)

    def test_a_user_group_mixing_our_handler_is_not_touched(self):
        mixed = {"hooks": {"Stop": [{"hooks": [cp.wait_hook_handler("done", "darwin"),
                                               {"type": "command", "command": "say hi"}]}]}}
        data = json.dumps(mixed).encode()
        _write(self.path, data)
        cp.remove_wait_hooks(self.path)
        self.assertEqual(_read(self.path), data)

    def test_file_mode_is_kept(self):
        if sys.platform == "win32":
            self.skipTest("POSIX file modes")
        _write(self.path, ORIGINALS["pretty_no_hooks"])
        os.chmod(self.path, 0o600)
        cp.install_wait_hooks(self.path, "darwin")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_a_symlinked_settings_file_stays_a_symlink(self):
        if sys.platform == "win32":
            self.skipTest("symlinks need privileges on Windows")
        target = os.path.join(self.home, "dotfiles", "claude-settings.json")
        _write(target, ORIGINALS["pretty_no_hooks"])
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        os.symlink(target, self.path)
        cp.install_wait_hooks(self.path, "darwin")
        self.assertTrue(os.path.islink(self.path))
        self.assertTrue(cp.wait_hooks_installed(target))
        cp.remove_wait_hooks(self.path)
        self.assertTrue(os.path.islink(self.path))
        self.assertEqual(_read(target), ORIGINALS["pretty_no_hooks"])

    def test_sync_follows_the_switch(self):
        self.assertIsNone(cp.sync_wait_hooks(False, self.path))
        self.assertFalse(os.path.exists(self.path), "off with nothing installed creates no file")
        self.assertIsNone(cp.sync_wait_hooks(True, self.path, "darwin"))
        self.assertTrue(cp.wait_hooks_installed(self.path))
        self.assertIsNone(cp.sync_wait_hooks(False, self.path))
        self.assertFalse(cp.wait_hooks_installed(self.path))
        _write(self.path, b"{oops")
        self.assertEqual(cp.sync_wait_hooks(True, self.path, "darwin"), "s_err_hooks")

    def test_wanted_is_either_switch(self):
        self.assertFalse(cp.wait_hooks_wanted({}))
        self.assertTrue(cp.wait_hooks_wanted({"session_beta": True, "wait_alert": True}))
        self.assertTrue(cp.wait_hooks_wanted({"session_beta": True, "done_alert": True}))
        self.assertFalse(cp.wait_hooks_wanted({"session_beta": True, "wait_alert": "false", "done_alert": 0}))
        self.assertFalse(cp.wait_hooks_wanted({"wait_alert": True, "done_alert": True}), "베타가 꺼져 있다(TOK-127)")


def _udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(5)
    return s, s.getsockname()[1]


def _free_port():
    s, port = _udp()
    s.close()
    return port


def _run_hook(kind, stdin, port, timeout=8):
    plat = "win32" if sys.platform == "win32" else "darwin"
    cmd = cp.wait_hook_command(kind, plat, port)
    if plat == "win32":
        argv = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd]
    else:
        argv = ["/bin/sh", "-c", cmd]
    t0 = time.monotonic()
    p = subprocess.run(argv, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=timeout)
    return p, time.monotonic() - t0


class HookCommandRuns(unittest.TestCase):
    """명령을 진짜 셸로 돌린다(macOS: sh, Windows CI: PowerShell). 받는 쪽은 임시 포트의 UDP 소켓."""

    def _payload(self, **extra):
        d = {"session_id": SID, "transcript_path": "/Users/me/.claude/projects/secret/x.jsonl",
             "cwd": "/Users/me/secret-project", "hook_event_name": "PermissionRequest",
             "tool_name": "Bash", "tool_input": {"command": "rm -rf build", "session_id": "other-id"}}
        d.update(extra)
        return json.dumps(d).encode()

    def test_sends_exactly_kind_and_session(self):
        for kind in cp.WAIT_KINDS:
            with self.subTest(kind):
                s, port = _udp()
                self.addCleanup(s.close)
                p, _dt = _run_hook(kind, self._payload(), port)
                self.assertEqual(p.returncode, 0)
                data, _addr = s.recvfrom(1024)
                # TOK-118: 종류·세션 뒤에 그 세션이 도는 곳(Orca handle·터미널 앱·tty)이 붙는다 — 입력 JSON 의
                # 폴더·명령·기록 경로는 여전히 보내지 않는다.
                self.assertTrue(data.startswith(("tokenpet2 %s %s " % (kind, SID)).encode()), data)
                self.assertEqual(cp.parse_wait_message(data)[:2], (kind, SID))
                for leak in (b"secret", b"rm -rf", b"other-id", b"/Users/me"):
                    self.assertNotIn(leak, data)

    def test_no_listener_still_exits_zero_quickly(self):
        p, dt = _run_hook("wait", self._payload(), _free_port())
        self.assertEqual(p.returncode, 0)
        self.assertLess(dt, 6.0)

    def test_garbage_input_exits_zero_and_sends_nothing(self):
        for stdin in (b"", b"not json", b'{"session_id": "has space"}', b'{"x": 1}'):
            with self.subTest(stdin=stdin):
                s, port = _udp()
                self.addCleanup(s.close)
                s.settimeout(1.5)
                p, _dt = _run_hook("wait", stdin, port)
                self.assertEqual(p.returncode, 0)
                with self.assertRaises(socket.timeout):
                    s.recvfrom(1024)

    def test_large_input_does_not_hang(self):
        s, port = _udp()
        self.addCleanup(s.close)
        big = self._payload(tool_response={"stdout": "x" * (2 * 1024 * 1024)})
        p, dt = _run_hook("resume", big, port, timeout=20)
        self.assertEqual(p.returncode, 0)
        self.assertLess(dt, 15.0)
        self.assertTrue(s.recvfrom(1024)[0].startswith(("tokenpet2 resume %s " % SID).encode()))


class MessageAndBoard(unittest.TestCase):
    def test_parse(self):
        # TOK-118: 결과는 (종류, 세션, Orca handle, 터미널 앱, tty) — 옛 형식(tokenpet1)은 뒤 셋이 None.
        self.assertEqual(cp.parse_wait_message(b"tokenpet1 wait abc-1_2"), ("wait", "abc-1_2", None, None, None))
        self.assertEqual(cp.parse_wait_message(b"tokenpet1 end abc\n"), ("end", "abc", None, None, None))
        for bad in (b"", b"tokenpet1 wait", b"tokenpet1 prompt abc", b"tokenpet2 wait abc",
                    b"tokenpet1 wait a b", b"tokenpet1 wait " + b"a" * 129, b"\xff\xfe",
                    b"x" * 300, "tokenpet1 wait 세션".encode()):
            self.assertIsNone(cp.parse_wait_message(bad), bad)

    def test_short_waits_are_never_shown(self):
        b = cp.WaitBoard()
        b.note("wait", "s1", 100.0)
        self.assertEqual(b.counts(105.0), (0, 0))
        b.note("resume", "s1", 108.0)
        for now in (109.0, 111.0, 200.0):
            self.assertEqual(b.step(now)["wait"], 0)
            self.assertFalse(b.step(now)["wave"])

    def test_a_long_wait_shows_waves_and_rewaves(self):
        b = cp.WaitBoard()
        b.note("wait", "s1", 100.0)
        b.note("wait", "s1", 106.0)          # 6초 뒤 알림 — 시작 시각은 그대로
        self.assertEqual(b.step(109.0)["wait"], 0)
        st = b.step(110.0)
        self.assertEqual((st["wait"], st["wave"]), (1, True))
        self.assertFalse(b.step(111.0)["wave"])
        b.note("wait", "s2", 112.0)
        self.assertFalse(b.step(121.0)["wave"])
        self.assertTrue(b.step(122.0)["wave"], "a newly visible waiting session waves again")
        self.assertEqual(b.step(123.0)["wait"], 2)
        self.assertFalse(b.step(122.0 + cp.WAIT_REWAVE_SEC - 1)["wave"])
        self.assertTrue(b.step(122.0 + cp.WAIT_REWAVE_SEC)["wave"])
        b.note("resume", "s1", 400.0)
        b.note("end", "s2", 400.0)
        self.assertEqual(b.step(401.0), {"wait": 0, "done": 0, "wave": False, "jump": False, "new_wait": [], "new_done": []})

    def test_done_is_off_by_default_and_jumps_once(self):
        b = cp.WaitBoard()
        b.note("done", "s1", 100.0)
        self.assertEqual(b.step(100.5), {"wait": 0, "done": 0, "wave": False, "jump": False, "new_wait": [], "new_done": []})
        st = b.step(101.0, done_on=True)
        self.assertEqual((st["done"], st["jump"]), (1, True))
        self.assertFalse(b.step(102.0, done_on=True)["jump"])
        self.assertEqual(b.counts(100.0 + cp.DONE_SHOW_SEC, done_on=True), (0, 0))

    def test_wait_switch_off_hides_waiting(self):
        b = cp.WaitBoard()
        b.note("wait", "s1", 0.0)
        self.assertEqual(b.step(50.0, wait_on=False)["wait"], 0)

    def test_board_keeps_a_bounded_number_of_sessions(self):
        b = cp.WaitBoard()
        for i in range(cp.WAIT_MAX_SESSIONS + 20):
            b.note("wait", "s%d" % i, float(i))
        self.assertLessEqual(b.counts(1e6)[0], cp.WAIT_MAX_SESSIONS)

    def test_board_and_listener_never_touch_files(self):
        src = open(os.path.join(REPO, "claude_pet.py"), encoding="utf-8").read()
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if (isinstance(node, (ast.ClassDef, ast.FunctionDef))
                    and node.name in ("WaitBoard", "start_wait_listener", "parse_wait_message")):
                seg = ast.get_source_segment(src, node)
                for bad in ("open(", "write(", "json.dump", "_dbg(\"wait", "makedirs"):
                    if bad == "_dbg(\"wait" and node.name == "start_wait_listener":
                        continue
                    self.assertNotIn(bad, seg, "%s must keep session ids in memory only" % node.name)

    def test_listener_feeds_the_board(self):
        b = cp.WaitBoard()
        port = _free_port()
        clock = [500.0]
        sock = cp.start_wait_listener(b, port=port, clock=lambda: clock[0])
        self.assertIsNotNone(sock)
        self.addCleanup(sock.close)
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(tx.close)
        tx.sendto(b"junk", ("127.0.0.1", port))
        tx.sendto(b"tokenpet1 wait s1", ("127.0.0.1", port))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and b.counts(1000.0) == (0, 0):
            time.sleep(0.05)
        self.assertEqual(b.counts(1000.0), (1, 0))
        self.assertIsNone(cp.start_wait_listener(cp.WaitBoard(), port=port),
                          "a busy port turns the feature off quietly")


class PillSegment(unittest.TestCase):
    def setUp(self):
        self.lang = cp.L["lang"]
        self.addCleanup(cp.set_lang, self.lang)

    def test_segment_and_runs(self):
        self.assertIsNone(cp.wait_summary_segment(0, 0))
        seg = cp.wait_summary_segment(2, 1)
        self.assertEqual(seg, ("notice", [("wait_n", 2), ("done_n", 1)]))
        cp.set_lang("ko")
        main, sub = cp.roam_summary_runs([seg, ("exact", [("세션", 42.0, False, None)])], cp.t)
        self.assertEqual(main[0], ("⏳ 대기 2", "notice"))      # TOK-118: 짧은 필 글자
        self.assertEqual(main[2], ("✓ 완료 1", "notice"))
        self.assertIn("notice", cp.SUMMARY_COLORS)
        self.assertEqual(sub, [])

    def test_texts_in_four_languages(self):
        keys = ("s_wait_sec", "s_wait_alert", "s_done_alert", "s_wait_note", "wait_n", "done_n",
                "s_err_hooks")
        for lang in cp.SUPPORTED_LANGS:
            for k in keys:
                self.assertIn(k, cp.TR[lang], (lang, k))
                self.assertNotIn("5시간", cp.TR[lang][k])
            self.assertIn("{n}", cp.TR[lang]["wait_n"])
            self.assertIn("{n}", cp.TR[lang]["done_n"])
        cp.set_lang("ko")
        self.assertEqual(cp.t("wait_n", n=2), "⏳ 대기 2")      # TOK-118: 짧은 필 글자
        self.assertEqual(cp.t("done_n", n=1), "✓ 완료 1")


class SettingsKeys(unittest.TestCase):
    def test_defaults_off_and_owned(self):
        for k in ("wait_alert", "done_alert"):
            self.assertIn(k, cp.SETTINGS_OWNED_KEYS)
            self.assertIn(k, cp._RUNTIME_CONFIG_KEYS)
        src = open(os.path.join(REPO, "claude_pet.py"), encoding="utf-8").read()
        tree = ast.parse(src)
        runtime = next(n for n in tree.body if isinstance(n, ast.Assign)
                       and getattr(n.targets[0], "id", None) == "RUNTIME")
        d = {k.value: v for k, v in zip(runtime.value.keys, runtime.value.values)}
        self.assertIs(d["wait_alert"].value, False)
        self.assertIs(d["done_alert"].value, False)

    def test_plan_carries_both_switches(self):
        plan, err = cp.plan_settings_save({}, {"wait_alert": 1, "done_alert": 0,
                                                "api_budget": "0", "codex_budget": "0"})
        self.assertIsNone(err)
        self.assertIs(plan["updates"]["wait_alert"], True)
        self.assertIs(plan["updates"]["done_alert"], False)


def _func_src(path, name, cls=None):
    src = open(path, encoding="utf-8").read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError("%s not found in %s" % (name, path))


class Wiring(unittest.TestCase):
    """두 포트가 같은 코어를 부르는가(창 없이, AST/소스로)."""
    MAC = os.path.join(REPO, "claude_pet.py")
    WIN = os.path.join(REPO, "windows", "claude_pet_win.py")

    def test_macos_settings_save_uninstall_and_gui(self):
        panel = _func_src(self.MAC, "open_settings")
        for s in ('t("s_wait_sec")', 't("s_wait_alert")', 't("s_done_alert")', 't("s_wait_note"',
                  "wait_hook_preview("):
            self.assertIn(s, panel)
        save = _func_src(self.MAC, "save_settings")
        for s in ('"wait_alert"', '"done_alert"', "sync_wait_hooks(", "wait_hooks_wanted("):
            self.assertIn(s, save)
        self.assertIn("remove_wait_hooks(", _func_src(self.MAC, "do_uninstall"))
        gui = _func_src(self.MAC, "run_gui")
        for s in ("WaitBoard(", "start_wait_listener(", "wait_summary_segment(", '"waving"',
                  "WAIT_PEEK_SEC"):
            self.assertIn(s, gui)

    def test_windows_settings_save_uninstall_and_window(self):
        src = open(self.WIN, encoding="utf-8").read()
        for s in ('t("s_wait_alert")', 't("s_done_alert")', 't("s_wait_note"', "cp.wait_hook_preview(",
                  "cp.WaitBoard(", "cp.start_wait_listener(", "cp.wait_summary_segment(",
                  "cp.WAIT_PEEK_SEC"):
            self.assertIn(s, src)
        save = _func_src(self.WIN, "save_settings")
        for s in ('"wait_alert"', '"done_alert"', "cp.sync_wait_hooks(", "cp.wait_hooks_wanted("):
            self.assertIn(s, save)
        self.assertIn("cp.remove_wait_hooks(", _func_src(self.WIN, "_uninstall"))


if __name__ == "__main__":
    unittest.main()
