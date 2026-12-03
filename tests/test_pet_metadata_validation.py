"""Gates for pet-folder metadata handling (TOK-84).

A pet folder under ``~/.claude_pet/pets`` is input the app did not write: a user drops
it in, usually from a downloaded archive.  The ``pet.json`` in it must not be able to
stop the app, and the sheet it names must be a file inside that folder.

What is gated, on macOS and on Windows (the Windows workflow has a step for this file):

* ``_read_pet_json`` hands back an object or nothing.  A ``pet.json`` holding a list, a
  string or a number is treated like an unreadable one.
* ``discover_pets`` lists the well-formed pets beside a malformed one instead of raising.
  It runs at start-up and every time the pet menu opens.
* ``_pet_layout`` falls back to the v2 layout for a version that is not a number.
* ``_pet_sheet_path`` returns a path inside the pet folder, or ``None``.  Absolute paths,
  drive and network paths, ``..`` and links that leave the folder are refused, by the same
  rule on both platforms.
* Both loaders (``run_gui`` on macOS, ``windows/claude_pet_win.py``) take the sheet path
  from ``_pet_sheet_path`` and build it nowhere else.

Everything runs in a temporary directory; nothing here reads ``~/.claude_pet``.

Run from the repository root:

    python3 -m unittest discover -s tests -v -p "test_pet_metadata_validation.py"
"""

import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import claude_pet  # noqa: E402
except ImportError:                                   # Windows: fcntl / CDLL(None)
    from windows.win_core import import_core  # noqa: E402
    claude_pet = import_core()

CORE_SOURCE = (ROOT / "claude_pet.py").read_text(encoding="utf-8")
PORT_SOURCE = (ROOT / "windows" / "claude_pet_win.py").read_text(encoding="utf-8")

NOT_OBJECTS = ("[]", '[{"id": "x"}]', '"spritesheet.webp"', "7", "true", "null")


class _TempDirCase(unittest.TestCase):
    def setUp(self):
        # realpath: the macOS temp dir is itself reached through a link (/var -> /private/var).
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _write(self, path, text="x"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def _link(self, target, link, is_dir=False):
        try:
            os.symlink(target, link, target_is_directory=is_dir)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("this host cannot make a link: %s" % exc)


class ReadPetJsonTests(_TempDirCase):
    def test_an_object_is_returned(self):
        self._write(os.path.join(self.tmp, "pet.json"), '{"id": "dog", "displayName": "Dog"}')
        self.assertEqual(claude_pet._read_pet_json(self.tmp), {"id": "dog", "displayName": "Dog"})

    def test_anything_but_an_object_reads_as_nothing(self):
        for text in NOT_OBJECTS:
            with self.subTest(pet_json=text):
                self._write(os.path.join(self.tmp, "pet.json"), text)
                self.assertIsNone(claude_pet._read_pet_json(self.tmp))


class DiscoverPetsTests(_TempDirCase):
    def test_a_malformed_pet_does_not_hide_the_others(self):
        pets_dir = os.path.join(self.tmp, "pets")
        self._write(os.path.join(pets_dir, "good", "pet.json"), '{"id": "good", "displayName": "Good"}')
        self._write(os.path.join(pets_dir, "good", "spritesheet.webp"))
        for i, text in enumerate(NOT_OBJECTS):
            self._write(os.path.join(pets_dir, "odd%d" % i, "pet.json"), text)
        empty = os.path.join(self.tmp, "no-bundled-pet")
        os.makedirs(empty)
        with mock.patch.object(claude_pet, "USER_PETS_DIR", pets_dir), \
                mock.patch.object(claude_pet, "PET_DIR", empty):
            pets = claude_pet.discover_pets()
        by_id = {p["id"]: p for p in pets}
        self.assertIn("good", by_id)
        self.assertEqual(by_id["good"]["name"], "Good")
        for p in pets:
            self.assertIsInstance(p["name"], str)


class PetLayoutTests(unittest.TestCase):
    NOT_NUMBERS = ("abc", "2.5", [2], {"v": 2}, float("inf"), float("nan"))

    def test_a_version_that_is_not_a_number_uses_the_v2_layout(self):
        for key in ("spriteVersionNumber", "spriteVersion"):
            for ver in self.NOT_NUMBERS:
                with self.subTest(key=key, version=ver):
                    self.assertIs(claude_pet._pet_layout({key: ver}), claude_pet.PET_LAYOUT_V2)

    def test_a_known_version_is_still_selected(self):
        for ver in (2, "2", 2.0):
            with self.subTest(version=ver):
                self.assertIs(claude_pet._pet_layout({"spriteVersionNumber": ver}), claude_pet.PET_LAYOUTS[2])
        self.assertIs(claude_pet._pet_layout({}), claude_pet.PET_LAYOUT_V2)


class SheetPathTests(_TempDirCase):
    def setUp(self):
        super().setUp()
        self.pet = os.path.join(self.tmp, "pets", "dog")
        self._write(os.path.join(self.pet, "spritesheet.webp"))
        self._write(os.path.join(self.pet, "art", "sheet.webp"))
        self.outside = self._write(os.path.join(self.tmp, "outside.webp"))

    def _path(self, meta):
        return claude_pet._pet_sheet_path(self.pet, meta)

    def _assert_inside(self, got, *parts):
        self.assertIsNotNone(got)
        self.assertEqual(os.path.realpath(got), os.path.realpath(os.path.join(self.pet, *parts)))

    def test_the_default_sheet_and_a_file_in_a_subfolder_are_accepted(self):
        self._assert_inside(self._path({}), "spritesheet.webp")
        self._assert_inside(self._path({"spritesheetPath": "spritesheet.webp"}), "spritesheet.webp")
        self._assert_inside(self._path({"spritesheetPath": "art/sheet.webp"}), "art", "sheet.webp")

    def test_a_path_that_leaves_the_folder_is_refused(self):
        refused = (
            "../outside.webp",
            "../../outside.webp",
            "art/../../../outside.webp",
            "art\\..\\..\\..\\outside.webp",
            self.outside,
            "/etc/hosts",
            "\\Windows\\win.ini",
            "\\\\server\\share\\sheet.webp",
            "//server/share/sheet.webp",
            "C:\\Users\\Public\\sheet.webp",
            "c:/Users/Public/sheet.webp",
            "C:sheet.webp",
            "sheet\x00.webp",
        )
        for name in refused:
            with self.subTest(spritesheetPath=name):
                self.assertIsNone(self._path({"spritesheetPath": name}))

    def test_a_value_that_is_not_text_is_refused(self):
        for value in (["spritesheet.webp"], {"path": "spritesheet.webp"}, 7, True):
            with self.subTest(spritesheetPath=value):
                self.assertIsNone(self._path({"spritesheetPath": value}))

    def test_a_link_that_leaves_the_folder_is_refused(self):
        os.remove(os.path.join(self.pet, "spritesheet.webp"))
        self._link(self.outside, os.path.join(self.pet, "spritesheet.webp"))
        self.assertIsNone(self._path({}))
        elsewhere = os.path.join(self.tmp, "elsewhere")
        self._write(os.path.join(elsewhere, "sheet.webp"))
        self._link(elsewhere, os.path.join(self.pet, "linked"), is_dir=True)
        self.assertIsNone(self._path({"spritesheetPath": "linked/sheet.webp"}))

    def test_a_pet_folder_that_is_itself_a_link_still_works(self):
        linked_pet = os.path.join(self.tmp, "pets", "dog-link")
        self._link(self.pet, linked_pet, is_dir=True)
        got = claude_pet._pet_sheet_path(linked_pet, {})
        self._assert_inside(got, "spritesheet.webp")


class LoadersUseTheHelperTests(unittest.TestCase):
    @staticmethod
    def _function(source, name):
        m = re.search(r"^([ \t]*)def %s\(.*?(?=^\1def |\Z)" % re.escape(name), source, re.M | re.S)
        return m.group(0) if m else ""

    def _assert_uses_helper(self, source, call):
        body = self._function(source, "_load_sheet_pet")
        self.assertTrue(body, "_load_sheet_pet not found")
        self.assertIn(call, body)
        self.assertNotIn("spritesheetPath", body.split('"""')[-1])

    def test_macos_loader(self):
        self._assert_uses_helper(CORE_SOURCE, "_pet_sheet_path(pet_dir, meta)")

    def test_windows_loader(self):
        self._assert_uses_helper(PORT_SOURCE, "cp._pet_sheet_path(pet_dir, meta)")


if __name__ == "__main__":
    unittest.main()
