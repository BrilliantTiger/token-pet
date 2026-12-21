"""TOK-115 — 승인을 기다리는 세션의 폴더 이름을 우클릭 메뉴 맨 위에(명세 04 동작 4).

지키는 것:
  * 폴더 이름은 그 세션의 Claude Code 로컬 기록(<LOG_DIRS>/<프로젝트>/<세션 id>.jsonl)의 "cwd" 에서
    경로 끝 한 칸만 가져온다. 훅 명령과 UDP 통로는 바뀌지 않는다 — 여전히 종류와 세션 값뿐이다.
  * 폴더 이름은 메모리(WaitBoard)에만 있다. 파일에 쓰거나, 디버그 기록에 남기거나, 어디로 보내지 않는다.
  * 보이는 대기(10초가 지난 것, 승인 대기 알림이 켜져 있을 때)만 메뉴에 오른다. 풀리거나 세션이 끝나거나
    알림을 끄면 사라진다. 앱을 다시 켜면 비어 있다.
  * macOS 와 Windows 가 같은 코어를 부른다.

진짜 ~/.claude 는 읽지 않는다 — 기록 폴더는 모두 임시 폴더이고, dirs= 로 넘긴다.
"""
import ast
import json
import os
import shutil
import sys
import tempfile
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
SID2 = "7c1d2e3f-0000-4abc-9def-123456789abc"


def _rec(cwd, **extra):
    d = {"type": "user", "sessionId": SID, "cwd": cwd, "message": {"role": "user", "content": "x"}}
    d.update(extra)
    return json.dumps(d, ensure_ascii=False)


class _Logs(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="tokenpet-folder-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.projects = os.path.join(self.root, "projects")
        os.makedirs(self.projects)

    def transcript(self, sid, lines, project="-Users-me-work-alpha"):
        d = os.path.join(self.projects, project)
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, sid + ".jsonl")
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        return p


class FolderLabel(unittest.TestCase):
    def test_last_component_only(self):
        self.assertEqual(cp.wait_folder_label("/Users/me/work/alpha"), "alpha")
        self.assertEqual(cp.wait_folder_label("/Users/me/work/alpha/"), "alpha")
        self.assertEqual(cp.wait_folder_label("C:\\Users\\me\\work\\베타"), "베타")
        self.assertEqual(cp.wait_folder_label("C:/Users/me/proj x"), "proj x")

    def test_nothing_to_show(self):
        for bad in ("", "/", "\\", "///", None, 3, ["a"], "/\x00\x07/"):
            self.assertIsNone(cp.wait_folder_label(bad), repr(bad))

    def test_control_characters_are_dropped_and_long_names_cut(self):
        self.assertEqual(cp.wait_folder_label("/a/ab\x1b[31mc\x07"), "ab[31mc")
        long = "x" * 200
        got = cp.wait_folder_label("/a/" + long)
        self.assertLessEqual(len(got), cp.WAIT_FOLDER_MAX)
        self.assertTrue(got.endswith("…"))


class FolderFromTranscript(_Logs):
    def test_reads_cwd_of_that_session(self):
        self.transcript(SID, [_rec("/Users/me/work/alpha")])
        self.transcript(SID2, [_rec("/Users/me/work/beta", sessionId=SID2)], project="-Users-me-work-beta")
        self.assertEqual(cp.wait_session_folder(SID, dirs=[self.projects]), "alpha")
        self.assertEqual(cp.wait_session_folder(SID2, dirs=[self.projects]), "beta")

    def test_latest_cwd_wins(self):
        self.transcript(SID, [_rec("/Users/me/work/alpha"), _rec("/Users/me/work/alpha/sub")])
        self.assertEqual(cp.wait_session_folder(SID, dirs=[self.projects]), "sub")

    def test_lines_without_cwd_or_broken_lines_are_skipped(self):
        self.transcript(SID, [_rec("/Users/me/work/alpha"), "not json {", json.dumps({"type": "summary"}),
                              '{"cwd": 5}', ""])
        self.assertEqual(cp.wait_session_folder(SID, dirs=[self.projects]), "alpha")

    def test_cwd_found_even_when_the_tail_is_one_huge_line(self):
        self.transcript(SID, [_rec("/Users/me/work/alpha"),
                              json.dumps({"type": "assistant", "big": "y" * (300 * 1024)})])
        self.assertEqual(cp.wait_session_folder(SID, dirs=[self.projects]), "alpha")

    def test_unknown_session_or_missing_dirs(self):
        self.transcript(SID, [_rec("/Users/me/work/alpha")])
        self.assertIsNone(cp.wait_session_folder(SID2, dirs=[self.projects]))
        self.assertIsNone(cp.wait_session_folder(SID, dirs=[os.path.join(self.root, "nope")]))

    def test_session_value_cannot_walk_out_of_the_log_folder(self):
        outside = os.path.join(self.root, "evil.jsonl")
        with open(outside, "w", encoding="utf-8") as f:
            f.write(_rec("/secret/place") + "\n")
        self.transcript(SID, [_rec("/Users/me/work/alpha")])
        for bad in ("../../evil", "../evil", "a/b", "", "*", SID + "\x00", None, 7):
            self.assertIsNone(cp.wait_session_folder(bad, dirs=[self.projects]), repr(bad))

    def test_subagent_files_are_not_the_session(self):
        d = os.path.join(self.projects, "-Users-me-work-alpha", SID, "subagents")
        os.makedirs(d)
        with open(os.path.join(d, SID + ".jsonl"), "w", encoding="utf-8") as f:
            f.write(_rec("/Users/me/elsewhere") + "\n")
        self.assertIsNone(cp.wait_session_folder(SID, dirs=[self.projects]))

    def test_default_dirs_are_log_dirs(self):
        self.transcript(SID, [_rec("/Users/me/work/alpha")])
        old = cp.LOG_DIRS
        cp.LOG_DIRS = [self.projects]
        self.addCleanup(setattr, cp, "LOG_DIRS", old)
        self.assertEqual(cp.wait_session_folder(SID), "alpha")


class BoardFolders(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.names = {"s1": "alpha", "s2": "beta", "s3": "alpha", "s4": None}

    def resolve(self, sid):
        self.calls.append(sid)
        return self.names.get(sid)

    def test_only_visible_waits_in_start_order_and_deduplicated(self):
        b = cp.WaitBoard()
        b.note("wait", "s2", 100.0)
        b.note("wait", "s1", 101.0)
        b.note("wait", "s3", 102.0)
        b.note("wait", "s4", 103.0)
        b.note("done", "s5", 100.0)
        self.assertEqual(b.waiting_folders(105.0, resolve=self.resolve), [])
        self.assertEqual(self.calls, [], "nothing is looked up before a wait is visible")
        got = b.waiting_folders(120.0, resolve=self.resolve)
        self.assertEqual(got, [("beta", 1), ("alpha", 2)])
        self.assertEqual(b.waiting_folders(121.0, resolve=self.resolve), got)
        self.assertEqual(sorted(self.calls), ["s1", "s2", "s3", "s4"], "one lookup per wait")

    def test_wait_switch_off_shows_nothing(self):
        b = cp.WaitBoard()
        b.note("wait", "s1", 0.0)
        self.assertEqual(b.waiting_folders(50.0, wait_on=False, resolve=self.resolve), [])
        self.assertEqual(self.calls, [])

    def test_resolved_folders_go_away_with_the_wait(self):
        b = cp.WaitBoard()
        b.note("wait", "s1", 0.0)
        b.note("wait", "s2", 0.0)
        self.assertEqual(len(b.waiting_folders(50.0, resolve=self.resolve)), 2)
        b.note("resume", "s1", 60.0)
        b.note("end", "s2", 60.0)
        self.assertEqual(b.waiting_folders(70.0, resolve=self.resolve), [])
        b.note("wait", "s1", 80.0)
        self.names["s1"] = "gamma"           # 새 대기는 다시 찾는다(그사이 폴더를 옮겼을 수 있다)
        self.assertEqual(b.waiting_folders(95.0, resolve=self.resolve), [("gamma", 1)])
        b.clear()
        self.assertEqual(b.waiting_folders(200.0, resolve=self.resolve), [])

    def test_a_lookup_that_raises_is_treated_as_unknown(self):
        b = cp.WaitBoard()
        b.note("wait", "s1", 0.0)

        def boom(_sid):
            raise OSError("denied")
        self.assertEqual(b.waiting_folders(50.0, resolve=boom), [])

    def test_menu_titles(self):
        lang = cp.L["lang"]
        self.addCleanup(cp.set_lang, lang)
        cp.set_lang("ko")
        titles = cp.wait_folder_menu_titles([("alpha", 1), ("be{ta}", 2)])
        self.assertEqual(len(titles), 2)
        self.assertIn("alpha", titles[0])
        self.assertIn("be{ta}", titles[1])
        self.assertIn("2", titles[1].replace("be{ta}", ""))
        self.assertNotIn("2", titles[0].replace("alpha", ""))
        many = [("f%d" % i, 1) for i in range(cp.WAIT_FOLDER_MENU_MAX + 5)]
        self.assertEqual(len(cp.wait_folder_menu_titles(many)), cp.WAIT_FOLDER_MENU_MAX)
        self.assertEqual(cp.wait_folder_menu_titles([]), [])

    def test_menu_text_in_four_languages(self):
        for lang in ("en", "ko", "ja", "es"):
            self.assertIn("menu_wait_folder", cp.TR[lang], lang)
            self.assertIn("{name}", cp.TR[lang]["menu_wait_folder"], lang)


def _defs(src):
    tree = ast.parse(src)
    return {n.name: ast.get_source_segment(src, n) for n in ast.walk(tree)
            if isinstance(n, (ast.ClassDef, ast.FunctionDef))}


class MemoryOnly(unittest.TestCase):
    def test_folder_code_never_writes_logs_or_sends(self):
        src = open(os.path.join(REPO, "claude_pet.py"), encoding="utf-8").read()
        defs = _defs(src)
        for name in ("WaitBoard", "wait_session_folder", "wait_folder_label", "wait_folder_menu_titles"):
            self.assertIn(name, defs)
            seg = defs[name]
            for bad in ("write(", "json.dump", "_dbg(", "print(", "socket", "urlopen", "makedirs",
                        "replace(", "'w'", '"w"', "'a'", '"a"', "'wb'", '"wb"', "'ab'", '"ab"'):
                self.assertNotIn(bad, seg, "%s must keep folder names in memory only (%s)" % (name, bad))

    def test_hook_command_still_carries_no_folder(self):
        for plat in ("darwin", "win32"):
            for kind in cp.WAIT_KINDS:
                self.assertNotIn("cwd", cp.wait_hook_command(kind, plat))
                self.assertNotIn("transcript", cp.wait_hook_command(kind, plat))


def _func_src(path, name):
    src = open(path, encoding="utf-8").read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError("%s not found in %s" % (name, path))


class Wiring(unittest.TestCase):
    MAC = os.path.join(REPO, "claude_pet.py")
    WIN = os.path.join(REPO, "windows", "claude_pet_win.py")

    def test_macos_menu_reads_a_state_hook_and_adds_disabled_items_on_top(self):
        menu = _func_src(self.MAC, "rightMouseDown_")
        self.assertIn('state.get("wait_folders")', menu)
        self.assertIn("insertItem_atIndex_", menu)
        gui = _func_src(self.MAC, "run_gui")
        self.assertIn('state["wait_folders"]', gui)
        self.assertIn("waiting_folders(", gui)
        self.assertIn("wait_folder_menu_titles(", gui)
        # 맨 위: 다른 맨 위 항목(설치·로그인·업데이트)보다 나중에 0 번에 끼운다
        self.assertGreater(menu.index('state.get("wait_folders")'), menu.index('state.get("onboard")'))

    def test_windows_menu_puts_the_same_items_first(self):
        menu = _func_src(self.WIN, "_context_menu")
        self.assertIn("wait_folders", menu)
        self.assertIn("setEnabled(False)", menu)
        self.assertLess(menu.index("wait_folders"), menu.index("for title, fn in top"))
        src = open(self.WIN, encoding="utf-8").read()
        self.assertIn("waiting_folders(", src)
        self.assertIn("cp.wait_folder_menu_titles(", src)


if __name__ == "__main__":
    unittest.main()
