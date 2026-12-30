"""Choosing soft masks and writing them into a sidecar. No darktable needed."""
import os
import struct
import sys
import xml.etree.ElementTree as ET

import numpy as np
import pytest

PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
import areas  # noqa: E402
import xmp_masks  # noqa: E402

SIDECAR = """<?xml version="1.0" encoding="UTF-8"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
 <rdf:Description rdf:about="" xmlns:darktable="http://darktable.sf.net/" darktable:iop_order_version="4" darktable:history_end="1">
  <darktable:masks_history>
   <rdf:Seq/>
  </darktable:masks_history>
  <darktable:history>
   <rdf:Seq>
    <rdf:li darktable:num="0" darktable:operation="exposure"/>
   </rdf:Seq>
  </darktable:history>
 </rdf:Description></rdf:RDF></x:xmpmeta>"""
DT, RDF = "{http://darktable.sf.net/}", "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
SHAPE = (0.5, 0.25, 0.1, 0.2, 30.0, 0.3, 0.75)


def test_masked_exposures_are_written_the_way_darktable_reads_them():
    root = ET.fromstring(xmp_masks.add_exposures(SIDECAR, [("light", 1.0, [SHAPE, SHAPE], 60), ("dark", -1.0, [SHAPE], 60)]))
    d = root.find(f".//{RDF}Description")
    assert d.get(DT + "history_end") == "3"
    steps = [li for li in d.find(DT + "history").iter(RDF + "li")]
    assert [(s.get(DT + "num"), s.get(DT + "multi_priority"), s.get(DT + "multi_name")) for s in steps[1:]] == [("1", "1", "light"), ("2", "2", "dark")]
    order = d.get(DT + "iop_order_list").split(",")
    assert [order[i + 1] for i, x in enumerate(order) if x == "exposure"] == ["0", "1", "2"]
    masks = [li for li in d.find(DT + "masks_history").iter(RDF + "li")]
    assert {m.get(DT + "mask_num") for m in masks} == {"1"}       # darktable looks for all of them under one step
    ids = [m.get(DT + "mask_id") for m in masks]
    assert len(ids) == len(set(ids)) == 5
    groups = [m for m in masks if m.get(DT + "mask_type") == "4"]
    points = bytes.fromhex(groups[0].get(DT + "mask_points"))
    members = [struct.unpack("<iiif", points[i:i + 16]) for i in range(0, len(points), 16)]
    assert [m[0] for m in members] == [int(m.get(DT + "mask_id")) for m in masks[:2]] and members[0][3] == 0.75
    assert struct.unpack("<6fi", bytes.fromhex(masks[0].get(DT + "mask_points")))[:2] == (0.5, 0.25)


@pytest.mark.parametrize("change", [('iop_order_version="4"', 'iop_order_version="9"'), ("<rdf:Seq/>", "<rdf:Seq><rdf:li/></rdf:Seq>")])
def test_other_kinds_of_sidecar_are_refused(change):
    with pytest.raises(ValueError):
        xmp_masks.add_exposures(SIDECAR.replace(*change), [("light", 1.0, [SHAPE], 60)])


def test_blocks_on_the_sensor():
    """A phone held upright: the picture's top left is the sensor's bottom left."""
    x, y = areas.Sensor(400, 300, 6, 0, 0, 0, 0).blocks(30, 40)
    assert np.allclose((x[0, 0], y[0, 0]), (0.0125, 1 - 1 / 60)) and np.allclose((x[-1, 0], y[0, -1]), (1 - 0.0125, 1 / 60))
    x, y = areas.Sensor(400, 300, 1, 10, 0, 10, 0).blocks(40, 30, (0.5, 0, 1, 1))
    assert np.allclose((x[0, 0], x[0, -1]), ((10 + 380 * (0.5 + 0.5 / 80)) / 400, (10 + 380 * (1 - 0.5 / 80)) / 400))


def test_ellipse_is_the_one_darktable_draws():
    """Radii and border are shares of the shorter side; across the border the mask falls with the square."""
    shape = np.array([0.5, 0.5, np.log(0.2), np.log(0.1), 1.5, np.log(0.4), 1.0])     # turned upright
    x, y = np.array([0.5, 0.5, 0.5, 0.65, 0.95]), np.array([0.5, 0.69, 0.9, 0.5, 0.5])
    far = 0.4, 0.2      # of the short side: the third point upwards, the fourth sideways
    want = [1, 1, ((0.36 - far[0] ** 2) / (0.36 - 0.04)) ** 2, ((0.25 - far[1] ** 2) / (0.25 - 0.01)) ** 2, 0]
    assert np.allclose(areas.Sensor(400, 300, 1, 0, 0, 0, 0).ellipse(x, y, shape), want, atol=1e-4)


def test_masks_for_a_dark_and_a_light_area():
    sensor = areas.Sensor(4000, 3000, 6, 8, 8, 8, 8)
    x, y = sensor.blocks(48, 64)
    spot = lambda cx, cy: np.exp(-((x - cx) ** 2 * 1.78 + (y - cy) ** 2) / 0.03)
    ev = 0.8 * spot(0.25, 0.3) - 0.6 * spot(0.8, 0.7)
    p, sign = areas.choose(ev, np.full(ev.shape, 12.0), sensor)
    assert sorted(set(sign)) == [-1, 1] and len(p) <= areas.MOST
    made = areas.exposure(np.stack([sensor.ellipse(x, y, q) for q in p]), p[:, 6], sign)
    assert np.abs(made - ev).mean() < 0.25 * np.abs(ev).mean() and np.abs(made - ev).max() < 0.25
    layers = areas.layers(p, sign, sensor)
    assert [(name, strength) for name, strength, _, _ in layers] == [("JPG match lighten", 1.0), ("JPG match darken", -1.0)]
    assert all(border >= 0.199 for _, _, shapes, _ in layers for *_, border, _ in shapes)       # no visible edges


def test_no_masks_for_a_picture_that_fits():
    sensor = areas.Sensor(4000, 3000, 1, 0, 0, 0, 0)
    assert len(areas.choose(np.zeros((48, 64)), np.full((48, 64), 12.0), sensor)[0]) == 0


def test_exposure_a_block_needs():
    light = 50 + 10 * areas.EXPOSURES[:, None, None]
    ev, per_stop = areas.needed(np.broadcast_to(light, (len(light), 1, 2)).copy(), np.array([[55.0, 90.0]]))
    assert np.allclose(ev, [[0.5, 1.5]], atol=0.01) and np.allclose(per_stop, 10, atol=0.01)
