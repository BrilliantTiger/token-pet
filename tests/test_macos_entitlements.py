"""Gates for the macOS signing entitlements (TOK-85).

release.sh signs every executable of the released app with ``entitlements.plist`` under the
hardened runtime.  Each key in that file switches one protection of the hardened runtime
off, so the file is an allowlist: a key reaches the released signature only by being added
to ``ALLOWED`` here on purpose.

* ``entitlements.plist`` holds exactly ``ALLOWED``.  The keys that let other code into the
  signed process are not in it.
* The fast local build (build_app.sh) runs a Python that lives outside the bundle, so it
  keeps its own file, ``entitlements-local.plist``.  release.sh, the workflows and ci/ never
  name that file.
* The release workflow asks the signed apps themselves: after the disk images are made and
  before anything is uploaded, ``ci/release_mac_hardening_check.py`` gets both zips.
* That script's judgement is gated on small inputs, and — where this host has a compiler and
  ``codesign`` — on two real ad-hoc signed executables, one signed with the DYLD exception
  and one without.
* Whether a signed program ignores DYLD_* can only be shown on a machine that keeps those
  variables away from protected programs.  One with System Integrity Protection off does not
  (GitHub's macOS runners are such machines), so the script asks a system program first and
  refuses a machine that cannot tell.

Run from the repository root:

    python3 -m unittest discover -s tests -v -p "test_macos_entitlements.py"
"""

import contextlib
import importlib.util
import io
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
RELEASE_ENTITLEMENTS = ROOT / "entitlements.plist"
LOCAL_ENTITLEMENTS = ROOT / "entitlements-local.plist"
CHECK = ROOT / "ci" / "release_mac_hardening_check.py"
RELEASE_YML = ROOT / ".github" / "workflows" / "release.yml"

JIT = "com.apple.security.cs.allow-jit"
UNSIGNED_MEMORY = "com.apple.security.cs.allow-unsigned-executable-memory"
NO_LIBRARY_VALIDATION = "com.apple.security.cs.disable-library-validation"
DYLD_VARIABLES = "com.apple.security.cs.allow-dyld-environment-variables"
GET_TASK_ALLOW = "com.apple.security.get-task-allow"

# 승인 대기·작업 끝 알림을 누르면 그 터미널 탭으로(TOK-118) — Terminal·iTerm 에 Apple 이벤트를 보낸다.
# 남의 코드를 프로세스 안으로 들이는 권한이 아니고, 쓸 때마다 macOS 의 자동화 허락을 거친다.
APPLE_EVENTS = "com.apple.security.automation.apple-events"

ALLOWED = {JIT, UNSIGNED_MEMORY, APPLE_EVENTS}
LOCAL_BUILD_ONLY = ALLOWED | {NO_LIBRARY_VALIDATION, DYLD_VARIABLES}


def _plist(path):
    with open(path, "rb") as f:
        return plistlib.load(f)


def _load_check():
    spec = importlib.util.spec_from_file_location("release_mac_hardening_check", CHECK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _code(text):
    return "\n".join(re.sub(r"(^|\s)#.*$", "", line) for line in text.splitlines())


class ReleaseEntitlementsTests(unittest.TestCase):
    def test_the_released_signature_carries_only_the_allowed_keys(self):
        found = _plist(RELEASE_ENTITLEMENTS)
        self.assertEqual(set(found), ALLOWED)
        for key, value in found.items():
            self.assertIs(value, True, key)

    def test_release_sh_signs_with_that_file(self):
        text = (ROOT / "release.sh").read_text(encoding="utf-8")
        self.assertIn('ENT="$(pwd)/entitlements.plist"', text)
        signing = [line for line in _code(text).splitlines() if "codesign -f" in line]
        self.assertTrue(signing)
        for line in signing:
            self.assertIn("--options runtime", line)
            self.assertIn('--entitlements "$ENT"', line)


class LocalBuildEntitlementsTests(unittest.TestCase):
    def test_the_local_build_has_its_own_file(self):
        found = _plist(LOCAL_ENTITLEMENTS)
        self.assertLessEqual(set(found), LOCAL_BUILD_ONLY)
        text = (ROOT / "build_app.sh").read_text(encoding="utf-8")
        self.assertIn("/entitlements-local.plist", text)
        self.assertNotIn("/entitlements.plist", text)

    def test_nothing_that_releases_names_the_local_file(self):
        paths = [ROOT / "release.sh", ROOT / "setup.py", ROOT / "verify_release_artifact.py"]
        paths += sorted((ROOT / "ci").glob("*"))
        paths += sorted((ROOT / ".github" / "workflows").glob("*.yml"))
        for path in paths:
            if path.is_file():
                with self.subTest(path=path.name):
                    self.assertNotIn("entitlements-local", path.read_text(encoding="utf-8", errors="replace"))


class ReleaseWorkflowAsksTheSignedAppsTests(unittest.TestCase):
    def test_both_zips_are_checked_after_signing_and_before_upload(self):
        code = _code(RELEASE_YML.read_text(encoding="utf-8"))
        mac = code.split("\n  mac:\n", 1)[1].split("\n  win:\n", 1)[0]
        call = "python3 ci/release_mac_hardening_check.py release/ClaudePet.zip release/ClaudePet-universal.zip"
        self.assertEqual(mac.count("release_mac_hardening_check.py"), 1)
        self.assertIn(call, mac)
        self.assertLess(mac.index("./release.sh dmg"), mac.index(call))
        self.assertLess(mac.index(call), mac.index("actions/upload-artifact"))
        step = mac[:mac.index(call)].rsplit("\n      - ", 1)[1]
        self.assertNotIn("continue-on-error", step)
        self.assertNotIn("if:", step)


class CheckJudgementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.check = _load_check()

    def test_refused_keys(self):
        self.assertEqual(set(self.check.REFUSED), {NO_LIBRARY_VALIDATION, DYLD_VARIABLES, GET_TASK_ALLOW})

    def test_an_unsigned_or_plain_signature_has_no_entitlements(self):
        self.assertEqual(self.check.read_entitlements(b""), {})
        self.assertEqual(self.check.read_entitlements(b"\n"), {})

    def test_entitlements_are_read_from_codesigns_xml(self):
        xml = plistlib.dumps({JIT: True, UNSIGNED_MEMORY: True})
        self.assertEqual(self.check.read_entitlements(xml), {JIT: True, UNSIGNED_MEMORY: True})

    def test_the_declared_set_passes(self):
        declared = {JIT: True, UNSIGNED_MEMORY: True}
        self.assertEqual(self.check.entitlement_problems(dict(declared), declared), [])

    def test_each_refused_key_is_a_problem_even_when_declared(self):
        for key in (NO_LIBRARY_VALIDATION, DYLD_VARIABLES, GET_TASK_ALLOW):
            with self.subTest(key=key):
                declared = {JIT: True, key: True}
                problems = self.check.entitlement_problems(dict(declared), declared)
                self.assertTrue(any(key in p for p in problems), problems)

    def test_a_signature_that_differs_from_the_file_is_a_problem(self):
        declared = {JIT: True, UNSIGNED_MEMORY: True}
        extra = "com.apple.security.cs.disable-executable-page-protection"
        self.assertTrue(self.check.entitlement_problems({JIT: True, UNSIGNED_MEMORY: True, extra: True}, declared))
        self.assertTrue(self.check.entitlement_problems({JIT: True}, declared))
        self.assertTrue(self.check.entitlement_problems({}, declared))

    def test_hardened_runtime_is_read_from_the_flags(self):
        on = "CodeDirectory v=20500 size=512 flags=0x10000(runtime) hashes=5+7 location=embedded"
        adhoc_on = "CodeDirectory v=20500 size=512 flags=0x10002(adhoc,runtime) hashes=5+7 location=embedded"
        off = "CodeDirectory v=20400 size=512 flags=0x2(adhoc) hashes=5+7 location=embedded"
        none = "CodeDirectory v=20400 size=512 flags=0x0(none) hashes=5+7 location=embedded"
        self.assertTrue(self.check.has_hardened_runtime(on))
        self.assertTrue(self.check.has_hardened_runtime(adhoc_on))
        self.assertFalse(self.check.has_hardened_runtime(off))
        self.assertFalse(self.check.has_hardened_runtime(none))
        self.assertFalse(self.check.has_hardened_runtime(""))

    def test_dyld_output_is_recognised(self):
        obeyed = "dyld[4242]: <6B0C3A52-1F0E-3C2B-9B0E-1F2E3D4C5B6A> /usr/lib/libSystem.B.dylib\n"
        self.assertTrue(self.check.dyld_obeyed(obeyed))
        self.assertTrue(self.check.dyld_obeyed("starting\n" + obeyed))
        self.assertFalse(self.check.dyld_obeyed(""))
        self.assertFalse(self.check.dyld_obeyed("the word dyld[1]: inside a line is not dyld speaking\n"))

    def test_the_control_decides_whether_this_machine_can_tell(self):
        """A machine that hands DYLD_* to a system program cannot show that the signed app ignores them."""
        silent = (0, "")
        loud = (0, "dyld[7]: <6B0C3A52-1F0E-3C2B-9B0E-1F2E3D4C5B6A> /usr/lib/libSystem.B.dylib\n")
        for answer, restricts in ((silent, True), (loud, False), ((1, ""), False)):
            with self.subTest(answer=answer):
                with mock.patch.object(self.check, "run_with_dyld_print", return_value=answer) as run:
                    self.assertEqual(self.check.machine_restricts_dyld("/nonexistent-home"), restricts)
                self.assertEqual(run.call_args[0][0], [self.check.CONTROL])
        self.assertRegex(self.check.CONTROL, r"^/usr/bin/\w+$")
        with mock.patch.object(self.check, "run_with_dyld_print", side_effect=OSError("no such program")):
            self.assertFalse(self.check.machine_restricts_dyld("/nonexistent-home"))

    def test_a_machine_that_cannot_tell_is_refused_before_any_zip_is_opened(self):
        out = io.StringIO()
        with mock.patch.object(self.check, "machine_restricts_dyld", return_value=False), \
                mock.patch.object(self.check, "check_app") as check_app, \
                mock.patch.object(self.check.subprocess, "run") as run, contextlib.redirect_stdout(out):
            self.assertEqual(self.check.main(["check", "ClaudePet.zip"]), 1)
        check_app.assert_not_called()
        run.assert_not_called()
        self.assertIn("cannot be checked here", out.getvalue())


@unittest.skipUnless(sys.platform == "darwin", "codesign and dyld are macOS")
class CheckOnRealSignaturesTests(unittest.TestCase):
    """Two tiny executables signed ad hoc under the hardened runtime: one with the DYLD exception, one without."""

    @classmethod
    def setUpClass(cls):
        cls.check = _load_check()
        cls.tmp = tempfile.mkdtemp()
        cls.addClassCleanup(lambda: shutil.rmtree(cls.tmp, ignore_errors=True))
        cc = shutil.which("cc")
        if not cc or not os.path.exists("/usr/bin/codesign"):
            raise unittest.SkipTest("this host has no compiler or no codesign; skipping is NOT a pass")
        src = os.path.join(cls.tmp, "hello.c")
        with open(src, "w", encoding="ascii") as f:
            f.write("int main(void) { return 0; }\n")
        ent = os.path.join(cls.tmp, "dyld.plist")
        with open(ent, "wb") as f:
            plistlib.dump({DYLD_VARIABLES: True}, f)
        cls.open_exe = os.path.join(cls.tmp, "with-dyld-exception")
        cls.closed_exe = os.path.join(cls.tmp, "hardened")
        for exe, extra in ((cls.open_exe, ["--entitlements", ent]), (cls.closed_exe, [])):
            subprocess.run([cc, "-o", exe, src], check=True, capture_output=True)
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--options", "runtime", *extra, exe],
                           check=True, capture_output=True)

    def test_entitlements_and_runtime_flag_are_read_from_a_real_signature(self):
        self.assertEqual(self.check.signed_entitlements(self.open_exe), {DYLD_VARIABLES: True})
        self.assertEqual(self.check.signed_entitlements(self.closed_exe), {})
        for exe in (self.open_exe, self.closed_exe):
            self.assertTrue(self.check.has_hardened_runtime(self.check.signature_text(exe)), exe)

    def _dyld_output(self, exe):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home, exist_ok=True)
        rc, err = self.check.run_with_dyld_print([exe], home)
        self.assertEqual(rc, 0)
        return home, err

    def test_with_the_exception_dyld_obeys_the_variable(self):
        _, err = self._dyld_output(self.open_exe)
        self.assertTrue(self.check.dyld_obeyed(err), "dyld printed nothing for the executable signed with the exception")

    def test_the_control_agrees_with_a_hardened_executable(self):
        """The check first asks a system program whether this machine keeps DYLD_* away from protected programs at
        all — a machine with System Integrity Protection off (GitHub's macOS runners) does not.  That answer has to
        match what a hardened executable without the exception really does on this machine."""
        home, err = self._dyld_output(self.closed_exe)
        self.assertEqual(self.check.machine_restricts_dyld(home), not self.check.dyld_obeyed(err), err[:400])

    def test_without_the_exception_dyld_ignores_the_variable(self):
        home, err = self._dyld_output(self.closed_exe)
        if not self.check.machine_restricts_dyld(home):
            raise unittest.SkipTest("this machine hands DYLD_* to protected programs (System Integrity Protection is "
                                    "off); the check refuses such a machine — skipping is NOT a pass")
        self.assertFalse(self.check.dyld_obeyed(err), err[:400])


if __name__ == "__main__":
    unittest.main()
