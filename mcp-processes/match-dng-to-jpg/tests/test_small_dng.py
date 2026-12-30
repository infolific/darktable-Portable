"""The small copy of a DNG that sliders are fitted on. No darktable needed."""
import os
import sys

import numpy as np
import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
PROCESS = os.path.dirname(HERE)
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common"), HERE]
import mkdng  # noqa: E402
import small_dng  # noqa: E402


@pytest.fixture
def photo(tmp_path):
    """A made-up picture, light at the top left, as a file."""
    v, u = np.mgrid[0:1, 0:1:200j][0] * 0 + np.linspace(0, 1, 150)[:, None], np.linspace(0, 1, 200)[None].repeat(150, 0)
    a = np.stack([1 - 0.8 * u, 1 - 0.8 * v, 0.5 + 0 * u], -1)
    path = tmp_path / "picture.png"
    Image.fromarray((a * 255).astype("uint8")).save(path)
    return str(path)


def test_average_keeps_the_pattern_and_the_colors():
    raw = np.empty((120, 160), np.uint16)
    raw[0::2, 0::2], raw[0::2, 1::2], raw[1::2, 0::2], raw[1::2, 1::2] = 100, 200, 300, 400
    small = small_dng.average(raw, 4)
    assert small.shape == (30, 40)
    assert (small[0::2, 0::2] == 100).all() and (small[0::2, 1::2] == 200).all()
    assert (small[1::2, 0::2] == 300).all() and (small[1::2, 1::2] == 400).all()


def test_average_keeps_things_in_place():
    ramp = np.arange(1600, dtype=np.float32)[None].repeat(120, 0)
    small = small_dng.average(ramp, 4)
    assert np.allclose(small[0, 5:-5], np.arange(400)[5:-5] * 4 + 1.5, atol=0.01)


def test_small_copy_is_the_same_photo(photo, tmp_path):
    pytest.importorskip("rawpy")
    source, target = str(tmp_path / "big.dng"), str(tmp_path / "small.dng")
    mkdng.make(photo, source, size=(4000, 3000), orient=6)
    assert small_dng.make(source, target) == 2
    big, small = small_dng.Dng(source), small_dng.Dng(target)
    assert (big.width, big.height, small.width, small.height) == (4000, 3000, 2000, 1500)
    assert small.orientation == 6
    for tag in (271, 272, 33421, 33422, 50708, 50714, 50717, 50721, 50728):     # camera, pattern, levels, colors
        assert small.main[tag] == big.main[tag], tag
    pixels = [np.frombuffer(open(p, "rb").read()[-2 * d.width * d.height:], "<u2").reshape(d.height, d.width).astype(float)
              for p, d in ((source, big), (target, small))]
    blocks = [p[a::2, b::2].reshape(10, p.shape[0] // 20, 10, p.shape[1] // 20).mean((1, 3)) for p in pixels for a in (0, 1) for b in (0, 1)]
    assert np.allclose(blocks[:4], blocks[4:], rtol=0.003)


def test_files_that_are_better_used_as_they_are(photo, tmp_path):
    pytest.importorskip("rawpy")
    source, target = str(tmp_path / "a.dng"), str(tmp_path / "b.dng")
    mkdng.make(photo, source, size=(1600, 1200))
    with pytest.raises(small_dng.NotSupported, match="small already"):
        small_dng.make(source, target)
    with pytest.raises(small_dng.NotSupported):
        small_dng.make(photo, target)
    assert not os.path.exists(target)
