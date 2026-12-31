"""Looks: changes on top of a finished match, for a picture that should differ from its JPG in one chosen way."""
import numpy as np

import imaging
import matcher

# What a look adds to the matched sliders. The look_ ones are left alone by the match, so setting them back in darktable
# gives the plain match again. AgX's brightness bends the finished curve, so black and white stay where they are.
STEPS = {
    "bright": {"look_brightness": 0.2, "look_saturation": 0.06, "look_shadows": -0.1},
    "open shadows": {"look_shadows": 0.6},
    "moody": {"look_brightness": -0.15, "look_saturation": -0.1, "look_shadows": -0.2},
    "crisp": {"sharpen_fine": 0.15, "sharpen_medium": 0.1, "detail_fine": 0.15, "detail_medium": 0.2, "detail_coarse": 0.1},
    "soft": {"sharpen_fine": -0.3, "sharpen_medium": -0.25},
}
MIREDS = {"warm": 15, "cool": -15}      # the shift in color temperature, in the unit that looks alike at any temperature
VIVID = 1.2                             # how much stronger weak and medium colors get
MEDIUM = 10, 45                         # the chroma of those colors


def apply(match, names):
    """The match's slider values with the looks in names added. match keeps its own."""
    v = dict(match.values)
    for name in names:
        for k, step in STEPS.get(name, {}).items():
            v[k] = matcher.within(k, v[k] + step)
        if name in MIREDS:
            v["illuminant_x"], v["illuminant_y"] = warmer(v["illuminant_x"], v["illuminant_y"], MIREDS[name])
    if "vivid" in names:
        v["vibrance"] = _vivid(match, v)
    return v


def _planck(kelvin):
    """The color of a glowing body in CIE 1960 u and v (Krystek's formula)."""
    t = kelvin
    return np.array([(0.860117757 + 1.54118254e-4 * t + 1.28641212e-7 * t * t) / (1 + 8.42420235e-4 * t + 7.08145163e-7 * t * t),
                     (0.317398726 + 4.22806245e-5 * t + 4.20481691e-8 * t * t) / (1 - 2.89741816e-5 * t + 1.61456053e-7 * t * t)])


def kelvin(x, y):
    """The color temperature closest to the light x, y (McCamy's formula)."""
    n = (x - 0.3320) / (0.1858 - y)
    return float(np.clip(449 * n ** 3 + 3525 * n ** 2 + 6823.3 * n + 5520.33, 1700, 25000))


def warmer(x, y, mireds):
    """The light x, y that color calibration should assume for a picture warmer by mireds; its tint stays. The bluer the
    light it assumes, the more yellow it adds."""
    old = kelvin(x, y)
    new = 1e6 / np.clip(1e6 / old - mireds, 40, 590)
    d = -2 * x + 12 * y + 3
    u, v = np.array([4 * x / d, 6 * y / d]) + _planck(new) - _planck(old)
    d = 2 * u - 8 * v + 4
    return float(3 * u / d), float(2 * v / d)


def _vivid(match, v):
    """The vibrance that makes weak and medium colors VIVID times as strong. How far the slider has to go for that depends
    on the photo's other settings, so it is measured."""
    now = v["vibrance"]
    tries = np.linspace(now, 1, 6)
    chroma = [np.hypot(*np.moveaxis(imaging.lab(i)[..., 1:], -1, 0)) for i in match.previews([dict(v, vibrance=float(t)) for t in tries])]
    seen = (chroma[0] > MEDIUM[0]) & (chroma[0] < MEDIUM[1])
    if seen.mean() < 0.01:
        return now              # hardly any color to strengthen
    gains = np.maximum.accumulate([c[seen].mean() / chroma[0][seen].mean() for c in chroma])
    return float(np.interp(VIVID, gains, tries))
