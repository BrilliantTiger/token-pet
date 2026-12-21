"""TOK-22 — the Terminal window the app opens is not titled with the old name.

On macOS the app opens a visible Terminal window in one place still reachable from the UI — the
Gemini sign-in window (``start_gemini_login`` → ``_run_in_terminal``) — and Terminal titles the
window with the temporary script's file name.  That name was made with
``tempfile.mkstemp(suffix=".command", prefix="claudepet-")``, so the user saw "claudepet-…" over
a window whose text says Token Pet.

What this holds, by reading the source (no Terminal is opened): the one ``.command`` temp file is
made with a prefix that starts with "token-pet", and ``claudepet`` is not in it.  The hidden
update folders (``.claudepet-new-*`` / ``.claudepet-old-*``) are not shown to anyone and are
found by name by earlier versions' recovery, so they are deliberately not part of this.

Stdlib only; parses claude_pet.py with ast.
"""
import ast
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "claude_pet.py"


def _command_temp_prefixes():
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "mkstemp":
            kw = {k.arg: k.value for k in node.keywords}
            suffix = kw.get("suffix")
            if isinstance(suffix, ast.Constant) and suffix.value == ".command":
                prefix = kw.get("prefix")
                found.append(prefix.value if isinstance(prefix, ast.Constant) else None)
    return found


class TerminalScriptName(unittest.TestCase):
    def test_the_command_file_is_named_token_pet(self):
        prefixes = _command_temp_prefixes()
        self.assertEqual(len(prefixes), 1, prefixes)
        self.assertTrue(prefixes[0] and prefixes[0].startswith("token-pet"), prefixes)
        self.assertNotIn("claudepet", prefixes[0])


if __name__ == "__main__":
    unittest.main()
