#!/usr/bin/env python3
"""Builds docs/assets/sprites/<pet>.webp, the sprite sheets the site's 3D stage draws.

The site shows the pets larger than the app does, so it needs the 192 x 208 cells, not the
96 x 104 ones in docs/assets/sheets/.  The full 8 x 11 sheets of the bundled pets are 2-3 MB
each, far too heavy for a web page, and the page only plays five of the nine states.  This script
cuts those five rows out and writes one small sheet per pet:

    8 columns x 5 rows of 192 x 208 cells  (1536 x 1040)
    row 0 idle · 1 waving · 2 jumping · 3 failed · 4 waiting

Sources, both already in this repository — no new art is drawn:

    cat                          frames/<state>/NN.png (the app's built-in frame sequences)
    dog, fox, scorpion, elephant .claude_pet/pets/<pet>/spritesheet.webp (the bundled sheets)

The frame counts per row are written to docs/assets/sprites/sprites.json, which the page reads,
so a pet whose sheet has fewer frames in a row never shows an empty cell.

    python3 make_site_sprites.py            # rewrites docs/assets/sprites/

Needs Pillow with WebP support.
"""
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs" / "assets" / "sprites"
CELL_W, CELL_H, COLS = 192, 208, 8
# The rows the page plays, in the order they are written; the number is the row in the app's sheet.
STATES = (("idle", 0), ("waving", 3), ("jumping", 4), ("failed", 5), ("waiting", 6))
BUNDLED = ("dog", "fox", "scorpion", "elephant")
QUALITY = 86


def _used(cell):
    """A cell counts as a frame when it has any visible pixel."""
    return cell.getchannel("A").getbbox() is not None


def _cat_rows():
    rows = []
    for state, _ in STATES:
        frames = sorted((ROOT / "frames" / state).glob("*.png"))
        if not frames:
            raise SystemExit(f"frames/{state}/ has no frames")
        cells = [Image.open(p).convert("RGBA") for p in frames[:COLS]]
        for p, cell in zip(frames, cells):
            if cell.size != (CELL_W, CELL_H):
                raise SystemExit(f"{p} is {cell.size}, expected {(CELL_W, CELL_H)}")
        rows.append(cells)
    return rows


def _bundled_rows(pet):
    path = ROOT / ".claude_pet" / "pets" / pet / "spritesheet.webp"
    sheet = Image.open(path).convert("RGBA")
    if sheet.size != (CELL_W * COLS, CELL_H * 11):
        raise SystemExit(f"{path} is {sheet.size}, expected {(CELL_W * COLS, CELL_H * 11)}")
    rows = []
    for _, src_row in STATES:
        cells = []
        for col in range(COLS):
            box = (col * CELL_W, src_row * CELL_H, (col + 1) * CELL_W, (src_row + 1) * CELL_H)
            cell = sheet.crop(box)
            if not _used(cell):
                break                     # a state fills its row from column 0, left to right
            cells.append(cell)
        rows.append(cells)
    return rows


def _write(pet, rows):
    sheet = Image.new("RGBA", (CELL_W * COLS, CELL_H * len(STATES)), (0, 0, 0, 0))
    counts = {}
    for r, ((state, _), cells) in enumerate(zip(STATES, rows)):
        if not cells:
            raise SystemExit(f"{pet}: no frames for {state}")
        counts[state] = len(cells)
        for c, cell in enumerate(cells):
            sheet.paste(cell, (c * CELL_W, r * CELL_H))
    out = OUT / f"{pet}.webp"
    sheet.save(out, "WEBP", quality=QUALITY, method=6, exact=False)
    return counts, out.stat().st_size


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {"cell": [CELL_W, CELL_H], "cols": COLS, "rows": [s for s, _ in STATES], "pets": {}}
    for pet in ("cat",) + BUNDLED:
        rows = _cat_rows() if pet == "cat" else _bundled_rows(pet)
        counts, size = _write(pet, rows)
        meta["pets"][pet] = counts
        print(f"{pet}: {counts} · {size / 1024:.0f} KB")
    (OUT / "sprites.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
