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


def test_jpg_is_cut_to_the_dngs_frame():
    m = matcher.Match.__new__(matcher.Match)
    m.jpg_full = Image.new("RGB", (1000, 2000))
    assert m._trim_jpg(-0.002, 0.1, 1.003, 0.9) == (0.0, 0.1, 1.0, 0.9)
    assert m.jpg_full.size == (995, 2000)
    assert m._trim_jpg(0.1, 0.1, 0.9, 0.9) == (0.1, 0.1, 0.9, 0.9) and m.jpg_full.size == (995, 2000)
