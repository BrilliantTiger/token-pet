"""Gates for the shell text of the Terminal sign-in and install scripts (TOK-86).

``start_claude_install``, ``start_claude_login``, ``start_codex_install`` and ``start_codex_login``
write a bash script: a line of translated text to echo, and the path of the CLI that was found.
Whatever those strings hold, bash must read each one as a single literal word — a folder name
is not a place for the shell to run something.

The scripts are run for real under /bin/bash in a temporary folder, with a stand-in CLI.  The
install scripts are never run whole (they would download and install): only their echo lines are.
Nothing here opens Terminal or touches the real home.

Run from the repository root:

    python3 -m unittest discover -s tests -v -p "test_terminal_script_quoting.py"
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import claude_pet  # noqa: E402

# Folder names a user could have, each of which bash would act on inside double quotes.
AWKWARD_FOLDERS = (
    "$(touch substituted)",
    "\x60touch backticked\x60",
    "$HOME",
    "a b\"c'd",
)
MARKERS = ("substituted", "backticked")


@unittest.skipUnless(os.path.exists("/bin/bash") and sys.platform != "win32", "these are bash scripts")
class TerminalScriptQuotingTests(unittest.TestCase):
    def setUp(self):
        self._fresh()

    def _fresh(self):
        """A new empty folder to run in — one per case, so a marker left by one cannot fail the next."""
        work = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(work, ignore_errors=True))
        self.work = work
        self.ran = os.path.join(work, "cli-ran")

    def _fake_cli(self, folder, name):
        d = os.path.join(self.work, folder)
        os.makedirs(d)
        path = os.path.join(d, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write('#!/bin/sh\nprintf "%s\\n" "$*" > "$RAN_FILE"\n')
        os.chmod(path, 0o755)
        return path

    def _script(self, start, **patches):
        seen = []
        with mock.patch.object(claude_pet, "_run_in_terminal", side_effect=seen.append):
            with mock.patch.multiple(claude_pet, **patches):
                start()
        self.assertEqual(len(seen), 1)
        return seen[0]

    def _bash(self, script):
        env = {"PATH": "/usr/bin:/bin", "HOME": os.path.join(self.work, "home"), "RAN_FILE": self.ran}
        return subprocess.run(["/bin/bash", "-c", script], cwd=self.work, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=30)

    def _assert_nothing_was_substituted(self):
        for marker in MARKERS:
            self.assertFalse(os.path.exists(os.path.join(self.work, marker)), "bash ran the text of a folder name")

    def test_claude_login_runs_the_cli_it_found_and_nothing_else(self):
        for folder in AWKWARD_FOLDERS:
            with self.subTest(folder=folder):
                self._fresh()
                cli = self._fake_cli(folder, "claude")
                self._bash(self._script(claude_pet.start_claude_login, _find_claude_cli=lambda: cli))
                self._assert_nothing_was_substituted()
                self.assertTrue(os.path.exists(self.ran), "the CLI that was found did not run")
                with open(self.ran, encoding="utf-8") as f:
                    self.assertEqual(f.read().strip(), "auth login")

    def test_codex_login_puts_that_folder_on_the_path_and_nothing_else(self):
        for folder in AWKWARD_FOLDERS:
            with self.subTest(folder=folder):
                self._fresh()
                cli = self._fake_cli(folder, "codex")
                self._bash(self._script(claude_pet.start_codex_login, _find_codex_cli=lambda: cli))
                self._assert_nothing_was_substituted()
                self.assertTrue(os.path.exists(self.ran), "the CLI in that folder did not run")
                with open(self.ran, encoding="utf-8") as f:
                    self.assertEqual(f.read().strip(), "login")

    def test_echoed_lines_are_literal(self):
        text = "$(touch substituted) \x60touch backticked\x60 $HOME \"quoted\" it's"
        for start in (claude_pet.start_claude_install, claude_pet.start_codex_install):
            with self.subTest(start=start.__name__):
                self._fresh()
                script = self._script(start, t=lambda key: text)
                echoes = [line for line in script.splitlines() if line.startswith("echo ")]
                self.assertGreaterEqual(len(echoes), 3)
                done = self._bash("\n".join(echoes))
                self._assert_nothing_was_substituted()
                self.assertEqual(done.stdout.splitlines(), [text] * len(echoes))


if __name__ == "__main__":
    unittest.main()
