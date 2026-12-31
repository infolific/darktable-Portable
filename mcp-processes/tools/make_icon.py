#!/usr/bin/env python3
"""Draws match-dng-to-jpg/match-dng-to-jpg.ico, the window's icon: the same picture twice, flat gray as the DNG and in color as
the JPG. Needs Pillow. Run it again after a change here."""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
# (sky, sun, hill in front) of the DNG's half and of the JPG's
GRAY = ("#8c8c8c", "#d8d8d8", "#4c4c4c")
COLOR = ("#4a90d0", "#ffd45a", "#3f8f4f")


def half(size, colors):
    """The whole picture in one half's colors."""
    sky, sun, hill = colors
    img = Image.new("RGBA", (size, size), sky)
    draw = ImageDraw.Draw(img)
    u = size / 32
    draw.ellipse((12 * u, 6 * u, 20 * u, 14 * u), fill=sun)
    draw.polygon([(-2 * u, 32 * u), (10 * u, 15 * u), (16 * u, 22 * u), (22 * u, 16 * u), (34 * u, 32 * u)], fill=hill)
    return img


def icon(size):
    """The icon at one size, drawn four times as large and shrunk, so its edges are smooth."""
    big = size * 4
    img = half(big, GRAY)
    img.paste(half(big, COLOR).crop((big // 2, 0, big, big)), (big // 2, 0))
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), radius=big // 6, fill=255)
    img.putalpha(mask)
    ImageDraw.Draw(img).rectangle((big // 2 - big // 40, 0, big // 2 + big // 40, big), fill="white")
    img.putalpha(mask)
    return img.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    images = [icon(size) for size in SIZES]
    images[-1].save(os.path.join(ROOT, "match-dng-to-jpg", "match-dng-to-jpg.ico"), sizes=[(s, s) for s in SIZES],
                    append_images=images[:-1])
