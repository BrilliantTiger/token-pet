#!/usr/bin/env python3
"""Builds docs/assets/social-preview-token-pet.png, the site's 1200 x 630 sharing image (TOK-11).

The first image (docs/assets/social-preview-20260913.png, added in b62381d) was committed as a
PNG only, with "Claude Pet", "Claude usage" and the old address drawn into it.  This script keeps
its artwork — the cat on the lime disc and the example usage pill, the right part of that image —
and draws the words again with the current name, providers and address.  No new art is drawn.

The artwork is read from git history (the old file is no longer in the tree), so the result can
be rebuilt from a checkout:

    python3 make_social_preview.py            # writes docs/assets/social-preview-token-pet.png

Needs Pillow, git, the bundled Pretendard (fonts/) and macOS's Georgia (the serif of the first
image).
"""
import io
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs" / "assets" / "social-preview-token-pet.png"
SOURCE = "b62381d:docs/assets/social-preview-20260913.png"
ART_LEFT = 600          # everything right of this, above the footer rule, is artwork only
FOOT_TOP = 585
BG = (23, 38, 58)
INK = (245, 243, 236)
SOFT = (198, 208, 220)
LIME = (214, 243, 106)
RULE = (52, 70, 92)
SERIF = "/System/Library/Fonts/Supplemental/Georgia.ttf"
SERIF_BOLD = "/System/Library/Fonts/Supplemental/Georgia Bold.ttf"
SANS = str(ROOT / "fonts" / "Pretendard-SemiBold.ttf")


def _font(path, size):
    return ImageFont.truetype(path, size)


def _spaced(draw, xy, text, font, fill, spacing):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + spacing


def build():
    raw = subprocess.run(["git", "show", SOURCE], cwd=ROOT, capture_output=True, check=True).stdout
    old = Image.open(io.BytesIO(raw)).convert("RGB")
    if old.size != (1200, 630):
        sys.exit(f"unexpected source size {old.size}")
    img = Image.new("RGB", (1200, 630), BG)
    img.paste(old.crop((ART_LEFT, 0, 1200, FOOT_TOP)), (ART_LEFT, 0))
    d = ImageDraw.Draw(img)
    d.text((65, 52), "Token Pet", font=_font(SERIF_BOLD, 32), fill=INK)
    _spaced(d, (65, 152), "CLAUDE CODE & CODEX USAGE \u00b7 DESKTOP COMPANION", _font(SANS, 13), LIME, 1.6)
    head = _font(SERIF, 70)
    d.text((62, 190), "Good code.", font=head, fill=INK)
    d.text((62, 272), "Great company.", font=head, fill=INK)
    sub = _font(SANS, 19)
    d.text((65, 377), "Your Claude Code & Codex usage. One small pill.", font=sub, fill=SOFT)
    d.text((65, 405), "A little company for Mac & Windows.", font=sub, fill=SOFT)
    foot = _font(SANS, 15)
    d.text((65, 563), "FREE & OPEN SOURCE", font=foot, fill=LIME)
    x = 65 + d.textlength("FREE & OPEN SOURCE", font=foot) + 12
    d.text((x, 563), "/", font=foot, fill=LIME)
    d.text((x + 22, 563), "token-pet.brillianttiger.io", font=foot, fill=LIME)
    d.line((65, 601, 1135, 601), fill=RULE, width=1)
    img.save(OUT, optimize=True)
    return OUT


if __name__ == "__main__":
    print(build())
