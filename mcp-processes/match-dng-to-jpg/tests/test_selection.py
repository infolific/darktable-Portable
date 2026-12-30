"""Choosing the photos and reporting on them. No darktable needed."""
import csv
import os
import struct
import sys

import pytest

PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
import report  # noqa: E402
import selection  # noqa: E402
import sidecar  # noqa: E402

EDIT = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:darktable="http://darktable.sf.net/" darktable:history_end="1" %s><darktable:history>
<rdf:Seq><rdf:li darktable:num="0" darktable:operation="exposure"/></rdf:Seq></darktable:history></rdf:Description></rdf:RDF></x:xmpmeta>"""
MANUAL = EDIT % 'darktable:history_auto_hash="a" darktable:history_current_hash="b"'
DEFAULT = EDIT % 'darktable:history_auto_hash="a" darktable:history_current_hash="a"'


def dng(path, taken="", order="<", tag=0x9003):
    """The start of a DNG: a TIFF header, and the capture time where cameras put it, in the EXIF directory."""
    head = {"<": b"II*\0", ">": b"MM\0*"}[order] + struct.pack(order + "I", 8)
    first = struct.pack(order + "HHHII", 1, 0x8769, 4, 1, 26) + b"\0" * 4
    exif = struct.pack(order + "HHHII", 1, tag, 2, 20, 44) + b"\0" * 4
    with open(path, "wb") as fh:
        fh.write(head + first + exif + taken.encode() + b"\0" if taken else head[:4])


@pytest.fixture
def photo(tmp_path):
    """photo(name, taken, xmp) makes a DNG with its JPG in the folder photo.folder."""
    folder = tmp_path / "photos"
    folder.mkdir()

    def make(name, taken="", xmp=""):
        path = str(folder / (name + ".dng"))
        dng(path, taken)
        (folder / (name + ".jpg")).write_bytes(b"")
        if xmp:
            (folder / (name + ".dng.xmp")).write_text(xmp, encoding="utf-8")
        return path
    make.folder = str(folder)
    make.ledger = sidecar.Ledger(str(tmp_path / "ledger.json"))
    make.select = lambda **k: selection.Selection(make.folder, make.ledger, **k)
    return make


def names(items):
    return [os.path.basename(i[0] if isinstance(i, tuple) else i)[:-4] for i in items]


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize("tag, taken, found", [(0x9003, "2026:12:22 10:16:53", "2026-12-22 10:16:53"),
                                               (0x9004, "2026:12:22 10:16:53", "2026-12-22 10:16:53"),
                                               (0x9003, "0000:00:00 00:00:00", ""), (0x0132, "2026:12:22 10:16:53", ""), (0x9003, "", "")])
def test_capture_time(tmp_path, order, tag, taken, found):
    dng(tmp_path / "a.dng", taken, order, tag)
    assert selection.capture_time(str(tmp_path / "a.dng")) == found


def test_dates_include_both_days(photo):
    for name, taken in (("a", "2026:12:20 23:59:59"), ("b", "2026:12:21 00:00:00"), ("c", "2026:12:22 23:59:59"),
                        ("d", "2026:12:23 00:00:00"), ("e", "")):
        photo(name, taken)
    s = photo.select(start="2026-12-21", end="2026-12-22")
    assert (names(s.ready), s.outside, names(s.undated)) == (["b", "c"], 2, ["e"])
    assert names(photo.select(start="2026-12-22").ready) == ["c", "d"]
    assert names(photo.select(end="2026-12-20").ready) == ["a"]
    s = photo.select()
    assert names(s.ready) == list("abcde") and not s.undated


def test_who_made_the_edits(photo):
    photo("none")
    photo("default", xmp=DEFAULT)
    photo("manual", xmp=MANUAL)
    own = photo("own", xmp=MANUAL)
    photo.ledger.add(sidecar.signature(sidecar.ET.parse(own + ".xmp").getroot()), own, 2.5)
    s = photo.select()
    assert (names(s.ready), names(s.permission), names(s.matched)) == (["default", "none"], ["manual"], ["own"])
    text = s.listing()
    for line in ("Will be edited: 2", "default.dng  (only darktable's automatic defaults)", "only if you say Yes: 1", "left alone: 1\n  own.dng"):
        assert line in text, text
    s = photo.select(redo=True)
    assert (names(s.ready), names(s.matched)) == (["default", "none", "own"], [])


def test_limit_takes_photos_that_need_no_question_first(photo):
    for name, xmp in (("a", MANUAL), ("b", ""), ("c", ""), ("d", MANUAL)):
        photo(name, xmp=xmp)
    s = photo.select(limit=1)
    assert (names(s.ready), names(s.permission), names(s.later)) == (["b"], [], ["c", "a", "d"])
    s = photo.select(limit=3)
    assert (names(s.ready), names(s.permission), names(s.later)) == (["b", "c"], ["a"], ["d"])


def test_report(tmp_path):
    problems = []
    r = report.Report(str(tmp_path / "reports"), "Match", ("Photo", "Result"), problems.append)
    r.set("k1", Photo="=1+1\u00e9.dng", Result="Not reached")
    r.set("k2", Photo="b, c.dng")
    assert r.save()
    r.set("k1", Result="Saved")
    assert r.save()
    raw = open(r.path, "rb").read()
    assert raw.startswith(b"\xef\xbb\xbf") and raw.count(b"\r\n") == raw.count(b"\n") == 3
    with open(r.path, encoding="utf-8-sig", newline="") as fh:
        assert list(csv.reader(fh)) == [["Photo", "Result"], ["'=1+1\u00e9.dng", "Saved"], ["b, c.dng", ""]]
    assert report.Report(str(tmp_path / "reports"), "Match", (), problems.append).path != r.path and not problems


def test_report_that_cannot_be_written_does_not_stop_the_run(tmp_path):
    (tmp_path / "reports").write_text("a file where the folder should be")
    problems = []
    assert not report.Report(str(tmp_path / "reports"), "Match", ("Photo",), problems.append).save()
    assert problems
