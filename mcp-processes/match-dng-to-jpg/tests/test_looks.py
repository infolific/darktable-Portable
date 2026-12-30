"""The looks added after a match, and their options. No darktable needed."""
import importlib
import importlib.util
import os
import sys

import numpy as np
import pytest

PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
import looks  # noqa: E402
import matcher  # noqa: E402

spec = importlib.util.spec_from_file_location("launching_script_for_looks", os.path.join(PROCESS, "match-dng-to-jpg.py"))
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)
ALL = {*looks.STEPS, *looks.MIREDS, "vivid"}


class Matched:
    """A match whose colors get stronger with vibrance, by half as much as the slider says."""
    within = staticmethod(matcher.Match.within)

    def __init__(self, color=0.1, **values):
        self.color = color
        self.values = dict({k: s if s is not None else 1.0 for k, (_, _, s, *_) in matcher.P.items()}, illuminant_x=0.37, illuminant_y=0.38)
        self.values.update(values)

    def previews(self, settings):
        at = lambda v: self.color * (1 + v["vibrance"] / 2)
        return [np.full((20, 30, 3), 0.5) + np.array([1, 0, -1]) * at(v) for v in settings]


def options():
    """{option: its action}, in the order of --help."""
    return {a.option_strings[-1]: a for a in launcher.make_parser()._actions}


def test_every_look_has_an_option_right_after_maximum_photos():
    found = options()
    names = list(found)
    at = names.index("--maximum-photos")
    assert names[at + 1:at + 4] == ["--light", "--color", "--detail"]
    offered = [c for name in names[at + 1:at + 4] for c in found[name].choices]
    assert offered.count("as the JPG") == 3 and set(offered) - {"as the JPG"} == ALL


@pytest.mark.parametrize("given, chosen", [([], []), (["--light", "AS THE JPG", "--color", "", "--detail", "as the JPG"], []),
                                           (["--detail", "Soft", "--color", "warm", "--light", "Open Shadows"], ["open shadows", "warm", "soft"])])
def test_chosen_looks_reach_the_server(given, chosen, monkeypatch):
    args = launcher.make_parser().parse_args(["--use-ai", "FALSE", *given])
    assert launcher.chosen_looks(args) == chosen
    command = launcher.server_command({"--darktable-mcp-file-path": "d", "--photo-folder-path": "p"}, "w", args)
    monkeypatch.setitem(sys.modules, "match-dng-to-jpg", launcher)     # pytest has another module of this name
    server = importlib.import_module("server")
    assert launcher.chosen_looks(server.make_parser().parse_args(command[command.index("--working-folder-path=w"):])) == chosen


def test_match_itself_never_uses_the_sliders_of_a_look():
    """So a person can set them back in darktable for the plain match, and the AI can't change them."""
    own = {k for k in matcher.P if k.startswith("look_")}
    assert own and not own & {*matcher.EVERY, *matcher.ADJUSTABLE}
    assert {k for name in ("bright", "open shadows", "moody") for k in looks.STEPS[name]} == own


@pytest.mark.parametrize("name", sorted(ALL))
def test_a_look_is_added_to_the_match_and_stays_in_range(name):
    m = Matched(sharpen_fine=0.95, sharpen_medium=-0.45)
    before = dict(m.values)
    v = looks.apply(m, [name])
    assert m.values == before and v != before
    assert all(matcher.P[k][4] <= v[k] <= max(matcher.P[k][5], 1) for k in v if v[k] != before[k])


def test_looks_add_up():
    m = Matched()
    v = looks.apply(m, ["moody", "warm", "soft"])
    apart = [looks.apply(m, [name]) for name in ("moody", "warm", "soft")]
    for k in v:
        assert v[k] in ([a[k] for a in apart if a[k] != m.values[k]] or [m.values[k]])


@pytest.mark.parametrize("x, y", [(0.4476, 0.4074), (0.37, 0.38), (0.3127, 0.3290), (0.28, 0.29)])     # a lamp, the shade
def test_warm_and_cool(x, y):
    warm, cool = (looks.warmer(x, y, looks.MIREDS[k]) for k in ("warm", "cool"))
    at = 1e6 / looks.kelvin(x, y)
    # a bluer light is taken away for a warmer picture
    assert at - 1e6 / looks.kelvin(*warm) == pytest.approx(15, abs=2) and 1e6 / looks.kelvin(*cool) - at == pytest.approx(15, abs=2)
    assert looks.warmer(*warm, -15) == pytest.approx((x, y), abs=2e-4)


@pytest.mark.parametrize("now", [-0.3, 0.0, 0.3])
def test_vivid_measures_how_far_to_go(now):
    m = Matched(vibrance=now)
    v = looks.apply(m, ["vivid"])["vibrance"]
    assert (1 + v / 2) / (1 + now / 2) == pytest.approx(looks.VIVID, abs=0.03)


def test_vivid_leaves_a_gray_picture_alone():
    assert looks.apply(Matched(color=0.002, vibrance=0.1), ["vivid"])["vibrance"] == 0.1
