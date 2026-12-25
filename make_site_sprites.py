#!/usr/bin/env python3
"""Builds the pet art the site's machine shows: docs/assets/sprites/, docs/assets/pets/ and docs/assets/faces/.

The machine shows a pet far larger than the app does, and as a solid thing: a cut-out picture pushed out by a height
map and lit as the scene is (docs/assets/tm/pet.js).  One of its chapters plays the app's own animation on a screen,
and the console of another has a round button with each pet's face.  This script writes, per pet:

    sprites/<pet>.webp         8 columns x 6 rows of 192 x 208 cells  (1536 x 1248) — the app's cells, not the
                               96 x 104 ones in docs/assets/sheets/; the full 8 x 11 sheets are 2-3 MB each
                               row 0 idle · 1 waving · 2 jumping · 3 failed · 4 waiting · 5 running (to the right)
    pets/<pet>-color.webp      the pet at rest, 768 x 832: four times the cell, standing exactly where the first
                               idle frame has it
    pets/<pet>-relief.webp     its surface, 384 x 416: red and green are the normal's x and y, blue is the height
                               (1.0 is HMAX of the picture's height; pet.js pushes the picture out by the same number)
    pets/<pet>-color-s.webp, pets/<pet>-relief-s.webp
                               the same pair at 192 x 208, for a pet that is only ever seen small
    faces/<pet>.webp           its head, 160 x 160

and sprites/sprites.json: which row is which, and how many frames each pet has in it.  The page reads it, so a pet
whose sheet has fewer frames in a row never shows an empty cell.

Sources, all already in this repository — no new art is drawn:

    cat                          frames/<state>/NN.png (the app's built-in frame sequences)
    dog, fox, scorpion, elephant .claude_pet/pets/<pet>/spritesheet.webp (the bundled sheets)
    the pet at rest              .claude_pet/pets/<pet>/preview.png (1024 x 1536 on a chroma-key ground);
                                 the cat has no large original, so it is its first idle frame enlarged

The height is not drawn either: the silhouette is blown up like a balloon (wide parts — head, body — rise more than
thin ones — tail, legs), and thin dark lines of the picture are pressed in as shallow grooves, so an arm, a zip or a
jaw reads as a form of its own.

Every picture keeps its colour under the transparent pixels (the nearest solid colour is spread outwards), so a GPU
that filters the texture does not pull a dark fringe in at the pet's edge.

    python3 make_site_sprites.py            # rewrites the three folders

Needs Pillow with WebP support, NumPy and SciPy.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage as ndi
from scipy import sparse
from scipy.sparse.linalg import spsolve

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs" / "assets" / "sprites"
PETS_OUT = ROOT / "docs" / "assets" / "pets"
FACES_OUT = ROOT / "docs" / "assets" / "faces"
CELL_W, CELL_H, COLS = 192, 208, 8
# The rows the page plays, in the order they are written: (name on the page, the app's frame folder, row in the app's sheet).
STATES = (("idle", "idle", 0), ("waving", "waving", 3), ("jumping", "jumping", 4), ("failed", "failed", 5),
          ("waiting", "waiting", 6), ("running", "running-right", 1))
BUNDLED = ("dog", "fox", "scorpion", "elephant")
QUALITY = 86
PORTRAIT_K = 4
HMAX = 0.27          # the relief's blue 1.0 is this fraction of the picture's height: pet.js holds the same number (uDepth)
SMALL_W = CELL_W     # the small pair is one cell wide
FACE = 160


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
    return _bleed(cell)


def _inflate(mask):
    """Blows a silhouette up like a balloon: the height u with -laplace(u) = 2 inside and 0 on the outline, then its
    square root, so a strip of half-width w rises to w (in pixels) and a wide part rises more than a thin one."""
    height, width = mask.shape
    ys, xs = np.nonzero(mask)
    n = len(ys)
    if n == 0:
        return np.zeros((height, width))
    index = -np.ones((height, width), dtype=np.int64)
    index[ys, xs] = np.arange(n)
    rows, cols, vals = [np.arange(n)], [np.arange(n)], [np.full(n, 4.0)]
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        y2, x2 = ys + dy, xs + dx
        inside = (y2 >= 0) & (y2 < height) & (x2 >= 0) & (x2 < width)
        other = np.full(n, -1)
        other[inside] = index[y2[inside], x2[inside]]
        linked = other >= 0
        rows.append(np.arange(n)[linked])
        cols.append(other[linked])
        vals.append(np.full(int(linked.sum()), -1.0))
    system = sparse.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n))
    u = spsolve(system.tocsc(), np.full(n, 2.0))
    out = np.zeros((height, width))
    out[ys, xs] = np.sqrt(np.maximum(u, 0))
    return out


def _relief(cell, groove=0.9, roundness=1.25):
    """The two textures a lit relief needs, from a cut-out picture: (colour, relief).

    colour: the picture with its colours carried out past the outline.  The outline's own pixels are mixed with whatever
            the picture was cut from, so the colour is taken from three pixels further in.
    relief: R, G = the surface normal's x, y (x right, y up); B = the height, 1.0 being HMAX of the picture's height."""
    rgba = np.asarray(cell.convert("RGBA"))
    alpha = rgba[..., 3].astype(np.float32) / 255
    solid = ndi.binary_erosion(alpha > 0.9, iterations=3)
    near = ndi.distance_transform_edt(~solid, return_distances=False, return_indices=True)
    colour = Image.fromarray(np.dstack([rgba[..., :3][near[0], near[1]], rgba[..., 3]]), "RGBA")
    rows = cell.height
    scale = rows / 416                     # the numbers below were found on a picture 416 rows high
    mask = ndi.binary_fill_holes(alpha > 0.5)
    h = _inflate(mask) * roundness
    luma = np.asarray(cell.convert("L")).astype(np.float32) / 255
    k = max(3, int(round(7 * scale)) | 1)
    line = np.clip(ndi.grey_closing(luma, size=(k, k)) - luma - 0.05, 0, 0.5) * mask     # a thin dark line of the picture
    line = ndi.gaussian_filter(line, 1.0 * scale)
    h = np.maximum(h - groove * 9.0 * scale * line, h * 0.55)                           # pressed in, by half the height at most
    h = ndi.gaussian_filter(h, 1.3 * scale) * mask
    gy, gx = np.gradient(h)                # slope, pixels per pixel (the picture's y runs down)
    gx, gy = np.clip(gx, -3.5, 3.5), np.clip(gy, -3.5, 3.5)
    length = np.sqrt(gx * gx + gy * gy + 1)
    red = np.clip(-gx / length * 0.5 + 0.5, 0, 1)
    green = np.clip(gy / length * 0.5 + 0.5, 0, 1)
    blue = np.clip(h / rows / HMAX, 0, 1)
    red[~mask], green[~mask], blue[~mask] = 0.5, 0.5, 0
    relief = Image.fromarray((np.dstack([red, green, blue]) * 255 + 0.5).astype(np.uint8), "RGB")
    return colour, relief


def _write_pet(pet, cell):
    """The lit relief's textures in both sizes and the face; the bytes written."""
    colour, relief = _relief(cell)
    small = (SMALL_W, round(SMALL_W * colour.height / colour.width))
    written = 0
    for name, picture, how in (
            (f"{pet}-color.webp", colour, {"quality": 90, "exact": True, "alpha_quality": 100}),
            (f"{pet}-relief.webp", relief.resize((relief.width // 2, relief.height // 2), Image.LANCZOS), {"lossless": True}),
            (f"{pet}-color-s.webp", colour.resize(small, Image.LANCZOS), {"quality": 88, "exact": True, "alpha_quality": 100}),
            (f"{pet}-relief-s.webp", relief.resize(small, Image.LANCZOS), {"lossless": True})):
        picture.save(PETS_OUT / name, "WEBP", method=6, **how)
        written += (PETS_OUT / name).stat().st_size
    # the face: a square as wide as three quarters of the pet, from just above the top of its head
    x0, y0, x1, _ = cell.getchannel("A").getbbox()
    side = int((x1 - x0) * 0.74)
    left, top = (x0 + x1) // 2 - side // 2, y0 - int(side * 0.04)
    face = cell.crop((left, top, left + side, top + side)).resize((FACE, FACE), Image.LANCZOS)
    face.save(FACES_OUT / f"{pet}.webp", "WEBP", quality=88, method=6)
    return written + (FACES_OUT / f"{pet}.webp").stat().st_size


def main():
    for folder in (OUT, PETS_OUT, FACES_OUT):
        folder.mkdir(parents=True, exist_ok=True)
    meta = {"cell": [CELL_W, CELL_H], "cols": COLS, "rows": [s for s, _, _ in STATES], "pets": {}}
    for pet in ("cat",) + BUNDLED:
        rows = _cat_rows() if pet == "cat" else _bundled_rows(pet)
        counts, size = _write(pet, rows)
        relief = _write_pet(pet, _portrait(pet, rows[0][0]))
        meta["pets"][pet] = counts
        print(f"{pet}: {counts} · sheet {size / 1024:.0f} KB · relief and face {relief / 1024:.0f} KB")
    (OUT / "sprites.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
