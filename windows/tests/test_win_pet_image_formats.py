"""Gates for the pet-image format restriction in the Qt port (CVE-2026-128066). Verifier-owned.

Run from the worktree root (Pillow must be importable by that interpreter):

    python -m unittest discover -s windows/tests -t . -v -p "test_win_pet_image_formats.py"

Verifier-owned under AGENTS.md §2 Condition A. The Developer owns
``windows/claude_pet_win.py`` and ``claude_pet.py`` and must not touch an
assertion, an expected value or a fixture literal in this file.

═══════════════════════════ what is gated ═══════════════════════════

Pillow chooses its decoder from a file's *content*, not its name, so a TIFF
renamed ``spritesheet.webp`` or ``idle/0.png`` reaches the TIFF/EXIF parser the
CVE is about. The two places the port hands user pet images to Pillow must stop
doing that:

* ``_load_sheet_pet(pet_dir, meta)`` decodes the sheet **only as WebP**. Any
  other content (TIFF, PNG) is not decoded and the function returns ``None``
  without raising. A real WebP sheet still yields the same frames as before.
* ``_load_folder_pet(pet_dir)`` decodes ``*.png`` frames **only as PNG**. A
  ``.png`` whose content is TIFF or WebP is skipped (not raised); real PNG frames
  beside it still load; a state left with no frame is absent from the result.

The gates test behaviour, not shape: a well-formed TIFF / WebP / PNG is written
under the wrong name and the loader's *output* is compared. Every disguised file
is first shown to be one Pillow decodes without a restriction
(``DisguisedFixturesAreValidTests``) — so "no frame" can only mean "refused by
format", never "the fixture was broken".

═══════════════════════════ rival truth table (AGENTS.md §3) ═══════════════════════════

Fixtures (frame sizes are distinct so a frame identifies its source file):

* S-webp  ``spritesheet.webp`` = lossless WebP, 8x11 grid of 4x4 cells, idle row red
* S-tiff  ``spritesheet.webp`` = TIFF, same picture
* S-png   ``spritesheet.webp`` = PNG, same picture
* F       ``idle/a.png`` PNG 3x3 red · ``idle/b.png`` TIFF 5x5 green ·
          ``idle/c.png`` WebP 7x7 blue · ``waving/only.png`` TIFF 5x5 green

Rivals: (a) unchanged code; (b) PNG-only on both loaders; (c) extension check
only; (d) restriction added but the refusal escapes as an exception; (e1) only
the sheet loader restricted; (e2) only the folder loader restricted; (f)
WebP-only on both loaders; (g) {PNG, WebP} allowed on both loaders.

    fixture  | (a)       | (b)       | (c)       | (d)    | (e1)      | (e2)      | (f)       | (g)       | CORRECT
    ---------+-----------+-----------+-----------+--------+-----------+-----------+-----------+-----------+-----------
    S-webp   | frames    | None  X   | frames    | frames | frames    | frames    | frames    | frames    | frames
    S-tiff   | frames X  | None      | frames X  | raise X| None      | frames X  | None      | None      | None
    S-png    | frames X  | frames X  | frames X  | raise X| None      | frames X  | None      | frames X  | None
    F idle   | 3,5,7  X  | 3         | 3,5,7  X  | raise X| 3,5,7  X  | 3         | 7      X  | 3,7    X  | 3
    F waving | 5      X  | absent    | 5      X  | (raise)| 5      X  | absent    | absent    | absent    | absent

("frames" = the layout's frame counts with a red 4x4 idle frame; F idle lists
the sizes of the frames returned, in order; X marks where the rival differs from
CORRECT.) Every rival column has at least one X, so no rival passes this file.
(d) is the variant where the restricted ``Image.open`` sits outside the
``try``; in the folder loader a single escape aborts the whole call.

═══════════════════════════ what is real here ═══════════════════════════

Pillow is real (``windows/requirements.txt`` pins it) — the whole point is which
bytes reach which Pillow decoder. PySide6 is **stubbed**, always, even where it
is installed: ``_pil_to_pixmap`` needs only ``QImage(data, w, h, stride, fmt)``
and ``QPixmap.fromImage``, and a stub that keeps ``(w, h, bytes)`` lets the gate
read each frame's size and first pixel without a display or a QApplication. The
port is imported in a **child process** so the stub never enters this
interpreter's ``sys.modules`` (``test_win_v026_port`` imports the real Qt port
in-process). The child's ``HOME`` / ``USERPROFILE`` point at a temporary
directory; nothing here reads ``~/.claude_pet``, ``~/.claude`` or ``~/.codex``.

``CLAUDE_PET_WIN_PORT_SOURCE`` (the same override ``test_win_autostart`` and
``test_win_update`` honour) gates another copy of the port instead — that is how
the rival columns above were run.

If Pillow is missing the gates skip **loudly** — stderr plus ``skipTest`` — so a
missing prerequisite can never read as coverage.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import windows.win_core as win_core  # noqa: E402  — the ONE owner of the core import

cp = win_core.import_core()  # noqa: E402

PORT_SOURCE_ENV = "CLAUDE_PET_WIN_PORT_SOURCE"

try:                                              # pragma: no cover - import shape
    from PIL import Image
    _PIL_ERROR = None
except Exception as exc:                          # pragma: no cover - absent Pillow
    Image = None
    _PIL_ERROR = "%s: %s" % (type(exc).__name__, exc)


def _port_path():
    override = os.environ.get(PORT_SOURCE_ENV)
    if override:
        sys.stderr.write("[%s] gating %s\n" % (PORT_SOURCE_ENV, override))
    return override or os.path.join(ROOT, "windows", "claude_pet_win.py")


def _require_pillow(case):
    if Image is None:
        msg = ("[win-pet-formats] SKIPPING: Pillow unusable here (%s). These gates are the "
               "only ones that see which decoder a pet image reaches; skipping is NOT a pass."
               % _PIL_ERROR)
        print(msg, file=sys.stderr)
        case.skipTest(msg)


# The child: stub PySide6, import the port, run one loader, print what came back.
_CHILD = r'''
import importlib.util, json, os, sys
from unittest import mock

ROOT, PORT, MODE, PET = sys.argv[1:5]


class _QImage:
    Format_RGBA8888 = "Format_RGBA8888"

    def __init__(self, data, w, h, stride, fmt):
        self.data, self.w, self.h = bytes(data), w, h

    def copy(self):
        return self


class _QPixmap:
    @staticmethod
    def fromImage(img):
        return img


for name in ("PySide6", "PySide6.QtCore", "PySide6.QtWidgets", "PySide6.QtSvg"):
    sys.modules[name] = mock.MagicMock(name=name)
gui = mock.MagicMock(name="PySide6.QtGui")
gui.QImage, gui.QPixmap = _QImage, _QPixmap
sys.modules["PySide6.QtGui"] = gui

sys.path.insert(0, os.path.join(ROOT, "windows"))
sys.path.insert(0, ROOT)
spec = importlib.util.spec_from_file_location("claude_pet_win", PORT)
mod = importlib.util.module_from_spec(spec)
sys.modules["claude_pet_win"] = mod
spec.loader.exec_module(mod)

try:
    if MODE == "sheet":
        out = mod._load_sheet_pet(PET, mod.cp._read_pet_json(PET))
    else:
        out = mod._load_folder_pet(PET)
except Exception as exc:
    print("RESULT " + json.dumps({"raised": "%s: %s" % (type(exc).__name__, exc)}))
    raise SystemExit(0)
frames = None if out is None else {
    st: [[f.w, f.h, list(f.data[:4])] for f in imgs] for st, imgs in out.items()}
print("RESULT " + json.dumps({"frames": frames}))
'''

RED, GREEN, BLUE = (255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255)
CELL = 4


def _run(case, mode, pet_dir):
    """Run one loader in a child with stubbed Qt and a throwaway home; return its RESULT dict."""
    home = tempfile.mkdtemp()
    case.addCleanup(lambda: shutil.rmtree(home, ignore_errors=True))
    env = dict(os.environ, HOME=home, USERPROFILE=home)
    env.pop(PORT_SOURCE_ENV, None)
    proc = subprocess.run([sys.executable, "-c", _CHILD, ROOT, _port_path(), mode, pet_dir],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT ")]
    case.assertEqual(proc.returncode, 0, "child failed (not a valid red):\n" + proc.stderr[-2000:])
    case.assertEqual(len(lines), 1, "child printed no RESULT:\n" + proc.stderr[-2000:])
    return json.loads(lines[0][len("RESULT "):])


def _sheet_image():
    """An 8x11 grid of 4x4 cells (production's grid), idle row opaque red, the rest transparent."""
    im = Image.new("RGBA", (cp.PET_SHEET_COLS * CELL, cp.PET_SHEET_ROWS * CELL), (0, 0, 0, 0))
    idle_row, _count = cp._pet_layout({})["idle"]
    im.paste(RED, (0, idle_row * CELL, cp.PET_SHEET_COLS * CELL, (idle_row + 1) * CELL))
    return im


def _save(im, path, fmt):
    kw = {"lossless": True} if fmt == "WEBP" else {}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, format=fmt, **kw)


def _sheet_pet(case, fmt):
    d = tempfile.mkdtemp()
    case.addCleanup(lambda: shutil.rmtree(d, ignore_errors=True))
    with open(os.path.join(d, "pet.json"), "w", encoding="utf-8") as f:
        json.dump({"id": "fixture", "displayName": "fixture"}, f)
    _save(_sheet_image(), os.path.join(d, cp.BUNDLED_PET_SHEET), fmt)
    return d


def _folder_pet(case):
    d = tempfile.mkdtemp()
    case.addCleanup(lambda: shutil.rmtree(d, ignore_errors=True))
    _save(Image.new("RGBA", (3, 3), RED), os.path.join(d, "idle", "a.png"), "PNG")
    _save(Image.new("RGBA", (5, 5), GREEN), os.path.join(d, "idle", "b.png"), "TIFF")
    _save(Image.new("RGBA", (7, 7), BLUE), os.path.join(d, "idle", "c.png"), "WEBP")
    _save(Image.new("RGBA", (5, 5), GREEN), os.path.join(d, "waving", "only.png"), "TIFF")
    return d


class DisguisedFixturesAreValidTests(unittest.TestCase):
    """Instrument check: each disguised file is a well-formed image Pillow decodes unrestricted.

    Without this, "the loader returned nothing" could mean a broken fixture rather than a refusal.
    """

    def setUp(self):
        _require_pillow(self)

    def _decodes_as(self, path, fmt, size):
        with Image.open(path) as im:
            im.load()
            self.assertEqual((im.format, im.size), (fmt, size), path)

    def test_disguised_sheets_decode_as_their_real_format(self):
        for fmt in ("TIFF", "PNG", "WEBP"):
            d = _sheet_pet(self, fmt)
            self._decodes_as(os.path.join(d, cp.BUNDLED_PET_SHEET), fmt,
                             (cp.PET_SHEET_COLS * CELL, cp.PET_SHEET_ROWS * CELL))

    def test_disguised_frames_decode_as_their_real_format(self):
        d = _folder_pet(self)
        self._decodes_as(os.path.join(d, "idle", "a.png"), "PNG", (3, 3))
        self._decodes_as(os.path.join(d, "idle", "b.png"), "TIFF", (5, 5))
        self._decodes_as(os.path.join(d, "idle", "c.png"), "WEBP", (7, 7))
        self._decodes_as(os.path.join(d, "waving", "only.png"), "TIFF", (5, 5))


class SheetOpensOnlyAsWebpTests(unittest.TestCase):
    """``_load_sheet_pet``: WebP content loads exactly as before; TIFF / PNG content → None, no raise."""

    def setUp(self):
        _require_pillow(self)

    def test_real_webp_sheet_still_loads_every_state(self):
        res = _run(self, "sheet", _sheet_pet(self, "WEBP"))
        self.assertNotIn("raised", res, res)
        frames = res["frames"]
        self.assertIsNotNone(frames, "a real WebP sheet no longer loads (rival b: PNG-only on the sheet)")
        expected = {st: count for st, (_row, count) in cp._pet_layout({}).items()}
        self.assertEqual({st: len(v) for st, v in frames.items()}, expected)
        self.assertEqual(frames["idle"][0], [CELL, CELL, list(RED)])

    def test_tiff_named_spritesheet_webp_is_not_decoded(self):
        res = _run(self, "sheet", _sheet_pet(self, "TIFF"))
        self.assertEqual(res, {"frames": None},
                         "a TIFF named %s reached Pillow's TIFF decoder" % cp.BUNDLED_PET_SHEET)

    def test_png_named_spritesheet_webp_is_not_decoded(self):
        res = _run(self, "sheet", _sheet_pet(self, "PNG"))
        self.assertEqual(res, {"frames": None},
                         "a PNG named %s was decoded; the sheet must open only as WebP"
                         % cp.BUNDLED_PET_SHEET)


class FolderFramesOpenOnlyAsPngTests(unittest.TestCase):
    """``_load_folder_pet``: only PNG content becomes a frame; disguised files are skipped, not raised."""

    def setUp(self):
        _require_pillow(self)

    def test_only_the_real_png_frame_survives(self):
        res = _run(self, "folder", _folder_pet(self))
        self.assertEqual(res, {"frames": {"idle": [[3, 3, list(RED)]]}},
                         "expected only idle/a.png (3x3 PNG); 5x5 = TIFF, 7x7 = WebP were decoded")


if __name__ == "__main__":
    unittest.main()
