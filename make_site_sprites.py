#!/usr/bin/env python3
"""Builds docs/assets/sprites/: the pet art the site's 3D world draws.

The world shows the pets far larger than the app does, so it needs the 192 x 208 cells (not the
96 x 104 ones in docs/assets/sheets/), and for a pet at rest something sharper still.  The full
8 x 11 sheets of the bundled pets are 2-3 MB each, far too heavy for a web page, and the page
plays six of the nine states.  This script writes, per pet:

    <pet>.webp            8 columns x 6 rows of 192 x 208 cells  (1536 x 1248)
                          row 0 idle · 1 waving · 2 jumping · 3 failed · 4 waiting · 5 running (to the right)
    portraits/<pet>.webp  one 768 x 832 cell: the pet at rest, four times the cell size, standing exactly
                          where the first idle frame has it, so the world can cross-fade between the two

Sources, all already in this repository — no new art is drawn:

    cat                          frames/<state>/NN.png (the app's built-in frame sequences)
    dog, fox, scorpion, elephant .claude_pet/pets/<pet>/spritesheet.webp (the bundled sheets)
    portraits                    .claude_pet/pets/<pet>/preview.png (1024 x 1536 on a chroma-key ground);
                                 the cat has no large original, so its portrait is its first idle frame enlarged

Every cell keeps its colour under the transparent pixels (the nearest solid colour is spread
outwards), so a GPU that filters the texture does not pull a dark fringe in at the pet's edge.
The frame counts per row are written to docs/assets/sprites/sprites.json, which the page reads,
so a pet whose sheet has fewer frames in a row never shows an empty cell.

    python3 make_site_sprites.py            # rewrites docs/assets/sprites/

Needs Pillow with WebP support, NumPy and SciPy.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs" / "assets" / "sprites"
CELL_W, CELL_H, COLS = 192, 208, 8
# The rows the page plays, in the order they are written: (name on the page, the app's frame folder, row in the app's sheet).
STATES = (("idle", "idle", 0), ("waving", "waving", 3), ("jumping", "jumping", 4), ("failed", "failed", 5),
          ("waiting", "waiting", 6), ("running", "running-right", 1))
BUNDLED = ("dog", "fox", "scorpion", "elephant")
QUALITY = 86
PORTRAIT_K = 4


def _used(cell):
    """A cell counts as a frame when it has any visible pixel."""
    return cell.getchannel("A").getbbox() is not None


def _bleed(cell):
    """Gives every transparent pixel the colour of the nearest solid one; alpha is left as it is."""
    a = np.asarray(cell.convert("RGBA")).copy()
    solid = a[..., 3] > 8
    if solid.all() or not solid.any():
        return cell
    near = ndi.distance_transform_edt(~solid, return_distances=False, return_indices=True)
    a[..., :3] = a[..., :3][near[0], near[1]]
    return Image.fromarray(a)


def _cat_rows():
    rows = []
    for _, folder, _ in STATES:
        frames = sorted((ROOT / "frames" / folder).glob("*.png"))
        if not frames:
            raise SystemExit(f"frames/{folder}/ has no frames")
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
    for _, _, src_row in STATES:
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
    for r, ((state, _, _), cells) in enumerate(zip(STATES, rows)):
        if not cells:
            raise SystemExit(f"{pet}: no frames for {state}")
        counts[state] = len(cells)
        for c, cell in enumerate(cells):
            sheet.paste(_bleed(cell), (c * CELL_W, r * CELL_H))
    out = OUT / f"{pet}.webp"
    sheet.save(out, "WEBP", quality=QUALITY, method=6, exact=True)
    return counts, out.stat().st_size


def _matte(path):
    """Cuts a pet out of its chroma-key ground: (RGBA image, the ground colour it found)."""
    im = np.asarray(Image.open(path).convert("RGB")).astype(np.float32)
    ground = np.median(np.concatenate([im[0], im[-1], im[:, 0], im[:, -1]]), axis=0)
    if (ground > 128).sum() == 2:          # magenta: two channels high, one low
        low = int(np.argmin(ground))
        high = [i for i in range(3) if i != low]
        excess = np.minimum(im[..., high[0]], im[..., high[1]]) - im[..., low]
        full = min(ground[high[0]], ground[high[1]]) - ground[low]
    else:                                  # green: one channel high
        high = [int(np.argmax(ground))]
        rest = [i for i in range(3) if i != high[0]]
        excess = im[..., high[0]] - np.maximum(im[..., rest[0]], im[..., rest[1]])
        full = ground[high[0]] - max(ground[rest[0]], ground[rest[1]])
    key = np.clip(excess / max(float(full), 1.0), 0, 1)   # 1 = pure ground
    # the ground is what touches the border, plus enclosed gaps that are plainly the ground colour;
    # anything else that merely resembles it (a green glint on the scorpion) belongs to the pet
    labels, n = ndi.label(key > 0.6)
    outside = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))) - {0}
    back = np.isin(labels, list(outside))
    if n:
        idx = np.arange(1, n + 1)
        area = ndi.sum(np.ones_like(key), labels, idx)
        mean = ndi.mean(key, labels, idx)
        back |= np.isin(labels, [i for i, ar, mu in zip(idx, area, mean) if i not in outside and ar > 10 and mu > 0.82])
    near = ndi.binary_dilation(back, iterations=5)
    alpha = np.where(near, np.clip((0.85 - key) / 0.75, 0, 1), 1.0)
    alpha = np.where(back & (key > 0.8), 0.0, alpha)
    alpha = np.clip((alpha - 0.05) / 0.95, 0, 1)
    colour = np.clip((im - (1 - alpha[..., None]) * ground) / np.maximum(alpha, 1e-3)[..., None], 0, 255)
    rim = near & (alpha > 0)               # take the ground's colour cast off the edge, and only there
    if len(high) == 2:
        spill = np.clip(np.minimum(colour[..., high[0]], colour[..., high[1]]) - colour[..., low] - 4, 0, None) * rim
        colour[..., high[0]] -= spill
        colour[..., high[1]] -= spill
    else:
        rest = [i for i in range(3) if i != high[0]]
        spill = np.clip(colour[..., high[0]] - np.maximum(colour[..., rest[0]], colour[..., rest[1]]) - 4, 0, None) * rim
        colour[..., high[0]] -= spill
    return Image.fromarray(np.dstack([colour, alpha * 255]).astype(np.uint8))


def _box(im, floor=24):
    a = np.asarray(im.getchannel("A"))
    ys, xs = np.where(a > floor)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _portrait(pet, first):
    """The pet at rest, PORTRAIT_K times the cell, placed where the first idle frame has it."""
    k = PORTRAIT_K
    src = ROOT / ".claude_pet" / "pets" / pet / "preview.png"
    if not src.exists():                   # the cat: nothing larger than its frames exists
        big = first.resize((CELL_W * k, CELL_H * k), Image.LANCZOS)
        cell = big.filter(ImageFilter.UnsharpMask(radius=2.2, percent=70, threshold=2))
    else:
        cut = _matte(src)
        fx0, fy0, fx1, fy1 = _box(first)
        px0, py0, px1, py1 = _box(cut)
        scale = (fy1 - fy0) * k / (py1 - py0)
        cut = cut.crop((px0, py0, px1, py1))
        cut = cut.resize((max(1, round(cut.width * scale)), max(1, round(cut.height * scale))), Image.LANCZOS)
        cell = Image.new("RGBA", (CELL_W * k, CELL_H * k), (0, 0, 0, 0))
        cell.alpha_composite(cut, (round((fx0 + fx1) / 2 * k - cut.width / 2), round(fy1 * k - cut.height)))
    out = OUT / "portraits" / f"{pet}.webp"
    _bleed(cell).save(out, "WEBP", quality=90, method=6, exact=True)
    return out.stat().st_size


def main():
    (OUT / "portraits").mkdir(parents=True, exist_ok=True)
    meta = {"cell": [CELL_W, CELL_H], "cols": COLS, "rows": [s for s, _, _ in STATES], "portrait": PORTRAIT_K, "pets": {}}
    for pet in ("cat",) + BUNDLED:
        rows = _cat_rows() if pet == "cat" else _bundled_rows(pet)
        counts, size = _write(pet, rows)
        big = _portrait(pet, rows[0][0])
        meta["pets"][pet] = counts
        print(f"{pet}: {counts} · sheet {size / 1024:.0f} KB · portrait {big / 1024:.0f} KB")
    (OUT / "sprites.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
