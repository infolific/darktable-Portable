"""Lining the JPG up with the DNG's frame, on made-up pictures with a known answer. No darktable needed."""
import os
import sys

import numpy as np
import pytest
from PIL import Image

PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
import imaging  # noqa: E402
import matcher  # noqa: E402

FRAME = (50, 60, 850, 1127)   # the part of the scene the DNG shows


def scene():
    """A picture with structure at several sizes."""
    r = np.random.default_rng(1)
    a = sum(np.asarray(Image.fromarray(r.random((n * 4, n * 3)).astype("float32")).resize((900, 1200), Image.BICUBIC)) * w
            for n, w in ((3, 1), (10, .7), (40, .5), (120, .3)))
    return Image.fromarray(((a - a.min()) / np.ptp(a)).astype("float32"))


def view(box, width=570, height=760):
    a = np.asarray(scene().resize((width, height), Image.BICUBIC, box=box))
    return np.clip(np.stack([a] * 3, -1), 0, 1)


@pytest.mark.parametrize("box", [(48, 57, 851.5, 1128.3),    # reaches a few pixels past the DNG's frame, as Pixel JPGs do
                                 (130, 200, 730, 1000)])     # a crop
def test_align_finds_the_frame(box):
    want = [(box[0] - 50) / 800, (box[1] - 60) / 1067, (box[2] - 50) / 800, (box[3] - 60) / 1067]
    assert np.allclose(imaging.align(view(FRAME), view(box))[:4], want, atol=0.0006)


def test_jpg_is_compared_where_it_shows_the_dngs_frame():
    m = matcher.Match.__new__(matcher.Match)
    m.jpg_full = Image.new("RGB", (1000, 2000))
    m._frame([], -0.002, 0.1, 1.003, 0.9)
    assert m.crop == (0.0, 0.1, 1.0, 0.9) and np.allclose(m.box, (1000 * 0.002 / 1.005, 0, 1000 * 1.002 / 1.005, 2000))
    assert m.geometry[0]["params"]["cy"] == 0.1
    m._frame([], -0.001, -0.001, 1.001, 1.001)
    assert m.crop == (0.0, 0.0, 1.0, 1.0) and m.geometry == []     # the whole DNG needs no crop


@pytest.mark.parametrize("ax, bx, ay, by", [(0.0, 0.0, 0.0, 0.0), (0.0012, 0.003, -0.0009, -0.002)])
def test_offsets_to_a_fraction_of_a_pixel(ax, bx, ay, by):
    w, h = 900, 1200
    jpg = np.stack([np.asarray(scene())] * 3, -1)
    box = lambda n, a, b: (n * (-a + 0.5 - 0.5 / (1 + b)), n * (-a + 0.5 + 0.5 / (1 + b)))      # what the DNG shows of it
    (left, right), (top, bottom) = box(w, ax, bx), box(h, ay, by)
    big = Image.fromarray(np.pad(np.asarray(scene()), 20, "edge"))
    dng = np.stack([np.asarray(big.resize((w, h), Image.BICUBIC, (left + 20, top + 20, right + 20, bottom + 20)))] * 3, -1)
    assert np.allclose(imaging.offsets(dng, jpg), (ax, bx, ay, by), atol=0.0002)


def test_offsets_of_different_pictures():
    r = np.random.default_rng(3)
    assert imaging.offsets(*(np.repeat(r.random((600, 450, 1)).astype("float32"), 3, 2) for _ in range(2))) is None
