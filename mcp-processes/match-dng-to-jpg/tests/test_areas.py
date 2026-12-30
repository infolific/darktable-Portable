"""The exposure suggested for areas that are lighter or darker than in the JPG. No darktable needed."""
import os
import sys

import pytest

np = pytest.importorskip("numpy")
PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
import imaging  # noqa: E402
import matcher  # noqa: E402


def test_areas_to_lighten_and_darken():
    jpg = np.full((300, 600, 3), 0.5, np.float32)
    dng = jpg.copy()
    dng[200:, 200:400] -= 0.1    # bottom: too dark
    dng[:100, 400:] += 0.1       # top right: too bright
    dng[100:200, :200] -= 0.005  # left: too little to matter
    m = matcher.Match.__new__(matcher.Match)
    m.jpg_view, m.image, m.per_stop = jpg, dng, np.full(9, 12.0)
    off = imaging.area_brightness(jpg) - imaging.area_brightness(dng)
    assert m.area_exposure() == {"top right": round(float(off[2]) / 12, 2), "bottom": round(float(off[7]) / 12, 2)}
    assert off[2] < -5 and off[7] > 5
