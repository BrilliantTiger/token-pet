"""TOK-122: 서명 확인이 도구 출력의 글자 때문에 깨지지 않는다.

v1.4.1 까지 배포된 macOS 앱에서는 [설치]가 언제나 "서명이 맞지 않습니다"로 끝났다. 서명은 멀쩡했다:
py2app 번들의 파이썬은 LANG 이 있든 없든 기본 글자 인코딩이 US-ASCII 이고, `codesign -dv` 의
"Timestamp=Dec 18, 2026 at 7:27:45\u202fAM" 에는 ASCII 가 아닌 공백이 있다. subprocess 의 text=True 가
거기서 UnicodeDecodeError 를 냈고 그것이 "서명 불일치"로 바뀌었다. 소스로 돌리면(UTF-8) 보이지 않는다.

여기서 막는 틀린 구현:
  · text=True 만 쓴다(번들에서 죽는다) — 한 자리만 고치고 나머지 자리는 그대로 둔다.
  · 확인하지 못한 것을 통과시킨다. 확인하지 못한 것과 서명이 다른 것을 같은 문구로 말한다.
  · 로그에 경로나 도구 출력을 그대로 남긴다.
진짜 배포본으로 하는 확인은 ci/cli_signature_e2e.py(실기기 job 과 번들 job)다. 여기서는 받지 않는다.
"""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
try:
    import claude_pet  # noqa: E402
except ImportError:                                  # Windows: fcntl 등이 없다 — 포트가 쓰는 대역으로
    from windows.win_core import import_core  # noqa: E402
    claude_pet = import_core()

WORKFLOW = os.path.join(ROOT, ".github", "workflows", "tests.yml")
TEAMS = {"claude": "Q6L2SF6YDW", "codex": "2DC432GLL2", "gemini": "EQHXZ8M8AV"}
LANGS = ("en", "ko", "ja", "es")

# 자식 파이썬(기본 인코딩 US-ASCII — 번들과 같다)에서 도는 것: codesign 만 가짜로 바꾸고 진짜 파이프로 읽는다.
CHILD = r'''
import locale, subprocess, sys
sys.path.insert(0, sys.argv[1])
import claude_pet
team = sys.argv[2]
real = subprocess.run
out = ("Executable=/Users/\uc5f0\uaddc/x\nIdentifier=codex\n"
       "Timestamp=Dec 18, 2026 at 7:27:45\u202fAM\nTeamIdentifier=%s\n" % team)
def run(argv, *a, **k):
    if argv[0] != "/usr/bin/codesign":
        raise AssertionError("not codesign")
    body = "" if "--verify" in argv else out
    return real([sys.executable, "-c", "import sys; sys.stderr.buffer.write(%r)" % body.encode("utf-8")], *a, **k)
claude_pet.subprocess.run = run
print(locale.getpreferredencoding(False), claude_pet.cli_signature_ok("codex", "/synthetic/x"))
'''


@unittest.skipUnless(sys.platform == "darwin", "macOS 의 codesign 읽기 — Windows 는 ci/cli_signature_e2e.py 가 본다")
class AsciiLocaleTests(unittest.TestCase):

    def ask(self, team):
        env = {"PATH": "/usr/bin:/bin", "HOME": tempfile.gettempdir(), "LC_ALL": "C",
               "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0"}
        r = subprocess.run([sys.executable, "-c", CHILD, ROOT, team], env=env, capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        encoding, ok = r.stdout.decode("ascii").split()
        self.assertNotIn("UTF", encoding.upper(), "자식이 번들의 조건(ASCII)으로 돌지 않았다 — 아무것도 시험하지 못했다")
        return ok

    def test_a_good_signature_passes_where_the_default_encoding_is_ascii(self):
        self.assertEqual(self.ask(TEAMS["codex"]), "True")

    def test_another_team_is_still_refused_there(self):
        self.assertEqual(self.ask(TEAMS["gemini"]), "False")


class EveryChildReadTests(unittest.TestCase):

    def test_no_child_output_is_decoded_with_the_default_encoding(self):
        """text=True / universal_newlines 를 쓰는 자리가 하나도 없다 — 자식의 글은 _tool_text() 로 읽는다."""
        for rel in ("claude_pet.py", os.path.join("windows", "claude_pet_win.py"),
                    os.path.join("windows", "win_update.py")):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            bad = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call)
                   for k in n.keywords if k.arg in ("text", "universal_newlines")
                   and not {"encoding", "errors"} <= {x.arg for x in n.keywords}
                   and ast.unparse(n.func).startswith("subprocess.")]
            self.assertEqual(bad, [], "%s: 기본 인코딩으로 읽는 자리" % rel)

    def test_tool_text_never_raises_on_odd_bytes(self):
        kw = claude_pet._tool_text()
        self.assertEqual(kw.get("errors"), "replace")
        if sys.platform != "win32":
            self.assertEqual(kw.get("encoding"), "utf-8")
        r = subprocess.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'a\\xff\\xe2\\x80\\xafb')"],
                           capture_output=True, timeout=60, **kw)
        self.assertTrue(r.stdout.startswith("a") and r.stdout.endswith("b"), r.stdout)


class ReasonTests(unittest.TestCase):
    """다른 서명(signature)과 확인하지 못함(signcheck)은 다른 말이다. 둘 다 설치하지 않는다."""

    def setUp(self):
        self.dbg = []
        for p in (mock.patch.object(claude_pet, "_dbg", lambda *a: self.dbg.append(a)),
                  mock.patch.object(sys, "platform", "darwin")):
            p.start()
            self.addCleanup(p.stop)

    def check(self, verify_rc=0, team=TEAMS["codex"], raises=None):
        def run(argv, *a, **k):
            if raises:
                raise raises
            if "--verify" in argv:
                return subprocess.CompletedProcess(argv, verify_rc, "", "/secret/path: invalid")
            return subprocess.CompletedProcess(argv, 0, "", "Executable=/secret/path\nTeamIdentifier=%s\n" % team)
        with mock.patch.object(claude_pet.subprocess, "run", run):
            ok = claude_pet.cli_signature_ok("codex", "/secret/path")
        return ok, claude_pet._cli_sign_last.get("codex")

    def test_mismatch_and_unchecked_are_told_apart(self):
        self.assertEqual(self.check(), (True, "ok"))
        self.assertEqual(self.check(verify_rc=3, team="ABCDE12345"), (False, "mismatch"))
        self.assertEqual(self.check(verify_rc=1), (False, "mismatch"))
        self.assertEqual(self.check(team="ABCDE12345"), (False, "mismatch"))
        self.assertEqual(self.check(raises=FileNotFoundError("/secret/path")), (False, "unchecked"))
        self.assertEqual(self.check(raises=subprocess.TimeoutExpired("codesign", 1)), (False, "unchecked"))
        self.assertEqual(self.check(verify_rc=2), (False, "unchecked"))      # codesign 이 인자를 못 읽었다
        self.assertEqual(self.check(verify_rc=-9), (False, "unchecked"))

    def test_the_log_names_the_team_and_never_a_path(self):
        self.check(verify_rc=3, team="ABCDE12345")
        text = " ".join(str(x) for call in self.dbg for x in call)
        self.assertIn("ABCDE12345", text)
        self.check(verify_rc=3, team="/secret/path or anything")
        self.check(raises=FileNotFoundError("/secret/path"))
        text = " ".join(str(x) for call in self.dbg for x in call)
        self.assertIn("FileNotFoundError", text)
        self.assertNotIn("secret", text)

    def test_the_row_says_what_happened_and_what_to_do(self):
        for reason in ("signature", "signcheck"):
            row = claude_pet.ai_connect_row("codex", False, False, {"phase": "failed", "reason": reason})
            self.assertEqual((row["status"], row["hint"], row["button"]),
                             ("ai_fail_" + reason, "ai_hint_" + reason, "ai_btn_retry"))
        product = "Token Pet"
        for lang in LANGS:
            table = claude_pet.TR[lang]
            self.assertNotEqual(table["ai_fail_signature"], table["ai_fail_signcheck"])
            for key in ("ai_hint_signature", "ai_hint_signcheck"):
                self.assertIn(product, table[key], (lang, key))
                # 안내 자리는 세 줄이다 — 이미 들어가는 것이 확인된 가장 긴 안내보다 길지 않게.
                self.assertLessEqual(len(table[key]), len(table["ai_hint_cert"]), (lang, key))
                self.assertEqual(len({claude_pet.TR[x][key] for x in LANGS}), len(LANGS))


class ProbeTests(unittest.TestCase):
    """--cli-signature-probe: CI 가 앱의 설치 코드 그대로 받아 확인하게 하는 숨은 인자. 앱 bin 은 건드리지 않는다."""

    def run_probe(self, fail=None, ok=lambda p, path: False, marker=(False, None, ())):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            out = os.path.join(tmp, "o.json")
            seen = []

            def fake(provider, info, opener, progress, cancel):
                if provider == fail:
                    raise claude_pet.CliInstallError("signature")
                path = claude_pet.app_cli_path(provider)
                seen.append(path)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(b"synthetic")
                return path
            env, exists = dict(os.environ), os.path.exists
            c = claude_pet
            with mock.patch.object(c, "_install_app_cli", fake), mock.patch.object(c, "cli_signature_ok", ok), \
                    mock.patch.object(c, "cli_release_info", lambda *a, **k: {"version": "1.2.3"}), \
                    mock.patch.object(c, "_cli_probe_run", lambda p, path, v: (v == "1.2.3", "synthetic")), \
                    mock.patch.object(c, "_gemini_login_marker", lambda rules: marker), \
                    mock.patch.object(c, "keychain_locked", lambda: False), \
                    mock.patch.object(c, "_run_agy_usage", side_effect=AssertionError("agy 를 띄웠다")), \
                    mock.patch.dict(c._gemini_cache), mock.patch.dict(c.GEMINI_STATUS), \
                    mock.patch.dict(c._oauth_token_cache, {"tok": None}), mock.patch.dict(c.OAUTH_STATUS):
                rc = c.cli_signature_probe_main(["app", c.CLI_SIGNATURE_PROBE_FLAG, out, "--into", tmp])
            self.assertEqual(dict(os.environ), env, "환경을 돌려놓지 않았다")
            self.assertIs(os.path.exists, exists)
            self.assertTrue(seen and all(p.startswith(tmp) for p in seen), "임시 홈 밖에 깔았다")
            with open(out, encoding="utf-8") as f:
                return rc, json.load(f)

    def verdict(self, rep):
        sys.path.insert(0, os.path.join(ROOT, "ci"))
        self.addCleanup(sys.path.remove, os.path.join(ROOT, "ci"))
        import cli_signature_e2e
        return cli_signature_e2e.verdict(rep)

    def test_a_clean_machine_goes_from_not_installed_to_sign_in_for_all_three(self):
        rc, rep = self.run_probe()
        self.assertEqual(rc, 0)
        native = [r for r in rep["results"] if r["native"]]
        self.assertEqual([r["provider"] for r in native], ["claude", "codex", "gemini"])
        for r in native:
            self.assertEqual((r["row_before"], r["row_after"], r["found"], r["ran"]),
                             (["ai_not_installed", "ai_btn_install"], ["ai_need_login", "ai_btn_login"], True, True), r)
        self.assertEqual(self.verdict(rep), [])
        self.assertTrue(rep["encoding"])

    def test_a_refused_install_is_reported_and_fails(self):
        _rc, rep = self.run_probe(fail="codex")
        self.assertEqual({r["provider"] for r in rep["results"] if r["kind"] == "signature"}, {"codex"})
        self.assertTrue(self.verdict(rep))

    def test_existing_gemini_sign_in_data_is_not_used(self):
        """그 기기 사용자의 로그인 정보가 보이면 agy 를 띄우지 않는다(대역이 띄우면 실패한다)."""
        _rc, rep = self.run_probe(marker=(True, "x", ()))
        row = next(r for r in rep["results"] if r["provider"] == "gemini" and r["native"])
        self.assertEqual((row["signin_data"], row["row_after"]), (True, ["ai_verifying", None]))
        self.assertEqual(self.verdict(rep), [])

    def test_a_check_that_accepts_any_vendor_fails(self):
        _rc, rep = self.run_probe(ok=lambda p, path: True)
        self.assertTrue(self.verdict(rep))

    def test_bad_arguments_do_nothing(self):
        self.assertEqual(claude_pet.cli_signature_probe_main(["app", "--cli-signature-probe"]), 2)
        self.assertEqual(claude_pet.cli_signature_probe_main(["app", "--cli-signature-probe", "x"]), 2)

    def test_both_entry_points_answer_before_becoming_an_app(self):
        with open(os.path.join(ROOT, "claude_pet.py"), encoding="utf-8") as f:
            tail = f.read().rsplit('if __name__ == "__main__":', 1)[1]
        self.assertLess(tail.index("cli_signature_probe_main(sys.argv)"), tail.index("run_gui()"))
        with open(os.path.join(ROOT, "windows", "claude_pet_win.py"), encoding="utf-8") as f:
            body = f.read().rsplit("def main():", 1)[1]
        self.assertLess(body.index("cp.cli_signature_probe_main(sys.argv)"),
                        body.index("acquire_single_instance_mutex()"))


class WorkflowTests(unittest.TestCase):
    """실제 공식 배포의 서명 확인이 네 job 에서 돈다 — 실기기 둘과 빌드한 번들 둘. 실패를 넘기는 표시는 없다."""

    def test_the_four_jobs_run_the_real_download(self):
        with open(WORKFLOW, encoding="utf-8") as f:
            text = f.read()
        jobs = dict(re.findall(r"(?ms)^  ([a-z-]+):\n(.*?)(?=^  [a-z-]+:\n|\Z)", text.split("\njobs:\n", 1)[1]))
        for job in ("real-macos", "real-windows", "macos-bundle", "windows-bundle"):
            steps = [s for s in jobs[job].split("\n      - ") if "ci/cli_signature_e2e.py" in s]
            self.assertEqual(len(steps), 1, job)
            self.assertNotIn("continue-on-error", steps[0])
            self.assertNotIn("|| true", steps[0])
            self.assertEqual("ClaudePet" in steps[0], job.endswith("-bundle"), "번들 job 은 빌드한 앱에게 물어야 한다")


class ScriptVerdictTests(unittest.TestCase):
    """ci/cli_signature_e2e.py 의 판정 — 네트워크 실패도, 빠진 제공자도 초록이 아니다."""

    def problems(self, change=None):
        sys.path.insert(0, os.path.join(ROOT, "ci"))
        self.addCleanup(sys.path.remove, os.path.join(ROOT, "ci"))
        import cli_signature_e2e as e2e
        rows = [{"provider": p, "machine": "m", "version": "1", "ok": True, "kind": None, "detail": "ok",
                 "others_refused": True, "native": True, "ran": True, "found": True, "signin_data": False,
                 "row_before": ["ai_not_installed", "ai_btn_install"], "row_after": ["ai_need_login", "ai_btn_login"]}
                for p in ("claude", "codex", "gemini")]
        rep = {"encoding": "US-ASCII", "results": rows}
        if change:
            change(rep)
        return e2e.verdict(rep)

    def test_only_three_good_providers_pass(self):
        self.assertEqual(self.problems(), [])
        for change in (lambda r: r["results"].pop(),
                       lambda r: r["results"].clear(),
                       lambda r: r["results"][0].update(ok=False, kind="network"),
                       lambda r: r["results"][1].update(ok=False, kind="signature"),
                       lambda r: r["results"][2].update(others_refused=False),
                       lambda r: r["results"][0].update(ran=False),
                       lambda r: r["results"][0].update(found=False),
                       lambda r: r["results"][0].update(row_after=["ai_connected", None]),
                       lambda r: r["results"][0].update(row_before=["ai_need_login", "ai_btn_login"])):
            self.assertTrue(self.problems(change))


if __name__ == "__main__":
    unittest.main()
