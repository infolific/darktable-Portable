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


@pytest.mark.parametrize("order", ["<", ">"])
def test_iso(tmp_path, order):
    dng(tmp_path / "a.dng", "2026:12:22 10:16:53", order)
    data = bytearray((tmp_path / "a.dng").read_bytes())
    data[28:40] = struct.pack(order + "HHIHH", 0x8827, 3, 1, 640, 0)
    (tmp_path / "a.dng").write_bytes(data)
    assert selection.exif(str(tmp_path / "a.dng")) == ("", 640)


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


COLUMNS, KEY = ("Run", "Photo", "Result"), ("Run", "Photo")


@pytest.fixture
def new_report(tmp_path):
    """new_report() is a run's report on the same file; its problems are in new_report.problems."""
    def make():
        return report.Report(make.path, COLUMNS, KEY, make.problems.append)
    make.path, make.problems = str(tmp_path / "work" / "Match report.csv"), []
    make.rows = lambda path=make.path: list(csv.reader(open(path, encoding="utf-8-sig", newline="")))
    return make


def test_every_run_adds_to_one_report(new_report):
    r = new_report()
    assert r.add(Run="1", Photo="=1+1\u00e9.dng", Result="Skipped") and r.add(Run="1", Photo="b, c.dng")
    assert r.add(Run="1", Photo="=1+1\u00e9.dng", Result="Saved")      # the same line, filled in
    r = new_report()
    assert r.add(Run="2", Photo="b, c.dng", Result="Saved") and r.saved_to == new_report.path
    assert new_report.rows() == [list(COLUMNS), ["1", "'=1+1\u00e9.dng", "Saved"], ["1", "b, c.dng", ""], ["2", "b, c.dng", "Saved"]]
    raw = open(new_report.path, "rb").read()
    assert raw.startswith(b"\xef\xbb\xbf") and raw.count(b"\r\n") == raw.count(b"\n") == 4
    assert os.listdir(os.path.dirname(new_report.path)) == ["Match report.csv"] and not new_report.problems


def test_what_the_person_did_to_the_report_is_kept(new_report):
    """Excel's other encodings and separators, columns in another order, a column of their own and a note beside the table."""
    os.makedirs(os.path.dirname(new_report.path))
    for encoding, sep in (("utf-8-sig", ","), ("cp1252", ";")):
        with open(new_report.path, "w", encoding=encoding, newline="") as fh:
            fh.write("Photo;Run;Mine\r\n\u00e9.dng;1;redo;look\r\n".replace(";", sep))
        assert new_report().add(Run="2", Photo="b.dng", Result="Saved")
        assert new_report.rows() == [["Photo", "Run", "Mine", "Column 4", "Result"], ["\u00e9.dng", "1", "redo", "look", ""],
                                     ["b.dng", "2", "", "", "Saved"]]


def test_lines_wait_while_the_report_is_open_in_excel(new_report, monkeypatch):
    new_report().add(Run="1", Photo="a", Result="Saved")
    write = report.write_text_file

    def locked(path, *args):
        if path == new_report.path:
            raise PermissionError("open in Excel")
        write(path, *args)
    monkeypatch.setattr(report, "write_text_file", locked)
    for run in "23":
        r = new_report()
        assert not r.add(Run=run, Photo="a", Result="Saved") and r.saved_to == r.waiting
    assert [x[0] for x in new_report.rows()] == ["Run", "1"] and [x[0] for x in new_report.rows(r.waiting)] == ["Run", "2", "3"]
    monkeypatch.undo()
    assert new_report().add(Run="4", Photo="a", Result="Saved")
    assert [x[0] for x in new_report.rows()] == ["Run", "1", "2", "3", "4"] and not os.path.exists(r.waiting)


def test_another_file_with_the_reports_name_is_left_alone(new_report):
    os.makedirs(os.path.dirname(new_report.path))
    with open(new_report.path, "w") as fh:
        fh.write("Name,Price\nApple,1\n")
    r = new_report()
    assert not r.add(Run="1", Photo="a") and r.saved_to == r.waiting and new_report.problems
    assert open(new_report.path).read() == "Name,Price\nApple,1\n"


def test_report_that_cannot_be_written_does_not_stop_the_run(new_report):
    with open(os.path.dirname(new_report.path), "w") as fh:
        fh.write("a file where the folder should be")
    r = new_report()
    assert not r.add(Run="1", Photo="a") and r.saved_to == "" and new_report.problems
