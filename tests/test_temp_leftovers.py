"""TOK-126: 테스트와 실기기 확인이 임시 폴더를 남기지 않는다.

- ci/temp_leftover_check.py 는 남은 폴더가 있으면 실패하고, 없으면 통과하고, 폴더를 못 읽으면 통과로 치지 않는다.
- tests/temp_sandbox.py 의 훅은 그 사이에 만든 것을 전부 지우고 tempfile 과 앱의 캐시를 되돌린다.
- 앱의 임시 폴더를 만드는 테스트 모듈은 그 훅을 쓴다.
- ci/real_machine_check.py 는 자기가 만든 폴더만 지운다 — 켜져 있는 앱이 쓰는 고정 이름 폴더는 두고 간다.
임시 폴더만 쓴다.
"""
import contextlib
import importlib.util
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

try:
    import claude_pet  # noqa: E402
except ImportError:
    from windows.win_core import import_core  # noqa: E402
    claude_pet = import_core()

import temp_sandbox  # noqa: E402


def load_ci(name):
    spec = importlib.util.spec_from_file_location("ci_" + name, str(ROOT / "ci" / (name + ".py")))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LeftoverCheck(unittest.TestCase):
    def setUp(self):
        self.check = load_ci("temp_leftover_check")
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.box = box.name

    def run_check(self, folder):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.check.main([folder])
        return code, out.getvalue()

    def test_a_clean_folder_passes(self):
        os.mkdir(os.path.join(self.box, "somebody-else"))
        self.assertEqual(self.run_check(self.box)[0], 0)

    def test_every_name_the_app_or_the_tests_use_fails(self):
        for name in ("claudepet-open-ab12cd34", "claudepet-agy", "claudepet-tests-x", "cp-matrix-x", "cpw-dl-x",
                     "tokenpet-hooks-x", "token-pet-x.command"):
            with self.subTest(name=name):
                path = os.path.join(self.box, name)
                os.mkdir(path)
                code, out = self.run_check(self.box)
                os.rmdir(path)
                self.assertEqual(code, 1)
                self.assertIn(name, out)

    def test_an_unreadable_folder_is_not_a_pass(self):
        self.assertNotIn(self.run_check(os.path.join(self.box, "missing"))[0], (0, None))


class SandboxHooks(unittest.TestCase):
    def test_what_is_made_in_between_is_gone_and_everything_is_put_back(self):
        before = (tempfile.tempdir, claude_pet._gemini_cache["open_dir"], claude_pet._gemini_cache["cwd"])
        set_up, tear_down = temp_sandbox.module_hooks()
        set_up()
        try:
            box = tempfile.gettempdir()
            self.assertTrue(os.path.basename(box).startswith(temp_sandbox.PREFIX))
            made = tempfile.mkdtemp(prefix="claudepet-open-")
            self.assertEqual(os.path.dirname(made), box)
            claude_pet._gemini_cache["open_dir"] = made
        finally:
            tear_down()
        self.assertFalse(os.path.exists(box))
        self.assertEqual((tempfile.tempdir, claude_pet._gemini_cache["open_dir"], claude_pet._gemini_cache["cwd"]),
                         before)

    def test_the_modules_that_make_the_apps_folders_use_the_hooks(self):
        for name in ("test_cli_state_matrix", "test_gemini_usage", "test_gemini_pill", "test_gemini_agy_cadence",
                     "test_updater_adversarial"):
            with self.subTest(module=name):
                text = (ROOT / "tests" / (name + ".py")).read_text(encoding="utf-8")
                self.assertRegex(text, re.compile(r"^setUpModule, tearDownModule = module_hooks\(\)", re.M))


class Workflow(unittest.TestCase):
    """검사 단계가 스위트 뒤에 있고, 스위트가 쓴 바로 그 임시 폴더를 본다."""

    def setUp(self):
        text = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.jobs = dict(re.findall(r"^  ([a-z-]+):\n(.*?)(?=^  [a-z-]+:\n|\Z)", text.split("\njobs:\n", 1)[1],
                                    re.M | re.S))

    def test_macos_checks_the_suites_own_temp_folder(self):
        job = self.jobs["macos"]
        suite, check = job.index("unittest discover -s tests"), job.index("ci/temp_leftover_check.py")
        self.assertLess(suite, check)
        self.assertIn('TMPDIR="$SUITE_BOX/tmp"', job[:suite])
        self.assertIn('ci/temp_leftover_check.py "$SUITE_BOX/tmp"', job)

    def test_macos_suite_home_and_temp_are_on_the_startup_disk(self):
        """TOK-144: 러너가 외장 볼륨에 있어도 스위트의 홈·임시 폴더는 시동 디스크다.

        RUNNER_TEMP 아래에 두면 러너의 자리를 따라간다. 2026-12-22 에 러너를 /Volumes/… 로 옮긴 뒤 main 의 스위트가
        열두 건 실패했다 — 앱은 /Volumes 를 보호 폴더로 다루고, 업데이트 도우미의 시험은 거기서 끝나지 않는다.
        """
        job = self.jobs["macos"]
        box = re.search(r"^      SUITE_BOX: (.+)$", job, re.M)
        self.assertTrue(box, "macos 잡의 env 에 SUITE_BOX 가 있다")
        self.assertEqual(box.group(1),
                         "/private/tmp/token-pet-suite-${{ github.run_id }}-${{ github.run_attempt }}",
                         "시동 디스크의 자리이고, 실행·회차마다 다른 이름이다")
        suite = job[job.index("- name: Run full suite"):job.index("- name: Tests left no temp folders")]
        self.assertIn('export HOME="$SUITE_BOX/home" TMPDIR="$SUITE_BOX/tmp"', suite)
        self.assertNotIn("RUNNER_TEMP", suite, "스위트의 홈·임시 폴더가 다시 러너의 자리를 따라간다")
        self.assertIn('mkdir -m 700 "$SUITE_BOX" ', suite)
        self.assertNotIn("mkdir -p", suite, "이미 있는 이름이면 멈춰야 한다 — 남의 폴더일 수 있다")
        last = job[job.index("- name: Remove what this job left behind"):]
        self.assertIn("if: always()", last)
        self.assertIn('rm -rf "$SUITE_BOX"', last)
        # 우리가 만든 폴더일 때만 지운다: 링크가 아니고, 이 계정의 것이다
        guard = last[:last.index('rm -rf "$SUITE_BOX"')]
        for test in ('[ -d "$SUITE_BOX" ]', '[ ! -L "$SUITE_BOX" ]', '[ -O "$SUITE_BOX" ]'):
            self.assertIn(test, guard)
        self.assertLess(last.index('rm -rf "$SUITE_BOX"'), last.index("git clean -ffdx"))

    def test_macos_bundle_home_and_temp_are_on_the_startup_disk(self):
        """번들 확인(환경, CLI 설치·서명)의 홈·임시 폴더도 스위트와 같은 까닭으로 시동 디스크다.

        러너가 외장 볼륨에 있으면 RUNNER_TEMP 아래는 /Volumes/… 다. 앱은 홈이 /Volumes 아래면 다르게 움직이고,
        러너가 거기에 새로 생긴 실행 파일을 실행하면 Gatekeeper 가 검사한다 — 스위트는 그렇게 멈췄다(TOK-144).
        """
        job = self.jobs["macos-bundle"]
        box = re.search(r"^      BUNDLE_BOX: (.+)$", job, re.M)
        self.assertTrue(box, "macos-bundle 잡의 env 에 BUNDLE_BOX 가 있다")
        self.assertEqual(box.group(1),
                         "/private/tmp/token-pet-bundle-${{ github.run_id }}-${{ github.run_attempt }}",
                         "시동 디스크의 자리이고, 실행·회차마다 다르며, 스위트의 폴더와 이름이 겹치지 않는다")
        checks = [line for line in job.splitlines()
                  if "ci/bundle_cli_env_check.py" in line or "ci/cli_signature_e2e.py" in line]
        self.assertEqual(len(checks), 2, "번들 확인은 둘이다")
        for line in checks:
            self.assertIn('HOME="$BUNDLE_BOX/home" TMPDIR="$BUNDLE_BOX/tmp" python3 ', line)
        # 홈·임시 폴더가 다시 러너의 자리를 따라가지 않는다. (실기기 잡에 넘기는 zip 은 RUNNER_TEMP 에 둔다 — 그건 된다.)
        for line in job.splitlines():
            if "HOME=" in line or "TMPDIR=" in line:
                self.assertNotIn("RUNNER_TEMP", line)
        first = job[job.index("- name: Bundle hands a clean environment to the CLIs"):]
        self.assertIn('mkdir -m 700 "$BUNDLE_BOX" "$BUNDLE_BOX/home" "$BUNDLE_BOX/tmp"', first)
        self.assertNotIn("mkdir -p", job, "이미 있는 이름이면 멈춰야 한다 — 남의 폴더일 수 있다")
        last = job[job.index("- name: Remove what this job left behind"):]
        self.assertIn("if: always()", last)
        self.assertIn('rm -rf "$BUNDLE_BOX"', last)
        guard = last[:last.index('rm -rf "$BUNDLE_BOX"')]
        for test in ('[ -d "$BUNDLE_BOX" ]', '[ ! -L "$BUNDLE_BOX" ]', '[ -O "$BUNDLE_BOX" ]'):
            self.assertIn(test, guard)
        self.assertLess(last.index('rm -rf "$BUNDLE_BOX"'), last.index("git clean -ffdx"))

    def test_windows_checks_after_every_test_step(self):
        job = self.jobs["windows"]
        self.assertGreater(job.index("ci/temp_leftover_check.py"), job.rindex("unittest discover"))


class RealMachineCheck(unittest.TestCase):
    def test_it_removes_only_the_folders_it_made(self):
        check = load_ci("real_machine_check")
        with tempfile.TemporaryDirectory() as box:
            paths = {n: os.path.join(box, n) for n in ("claudepet-open-mine", "claudepet-open-the-apps",
                                                       "claudepet-agy", "claudepet-agy-mine")}
            for p in paths.values():
                os.mkdir(p)
            with mock.patch.dict(check.cp._gemini_cache, {"open_dir": paths["claudepet-open-mine"],
                                                          "cwd": paths["claudepet-agy-mine"]}):
                check.remove_own_temp()
            self.assertEqual(sorted(os.listdir(box)), ["claudepet-agy", "claudepet-open-the-apps"])

    def test_it_cleans_up_even_when_the_checks_raise(self):
        check = load_ci("real_machine_check")
        with mock.patch.object(check, "run_checks", side_effect=RuntimeError("boom")), \
                mock.patch.object(check, "remove_own_temp") as removed, \
                mock.patch.object(check, "install_retry_after_probe"), \
                mock.patch.multiple(check.cp, load_config=lambda: {}, apply_config=lambda _c: None,
                                    keychain_locked=lambda: False, start_gemini_login=None, _run_in_terminal=None,
                                    _run_refresh_job=None, _run_codex_login=None, _run_gemini_login=None,
                                    install_cli=None), \
                mock.patch.dict(check.cp.RUNTIME), \
                mock.patch.object(check.sys, "argv", ["real_machine_check.py"]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertRaises(RuntimeError, check.main)
        removed.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
