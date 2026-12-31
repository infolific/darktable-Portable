"""How long a run will take, and choosing photos with a list of DNGs. No darktable needed."""
import csv
import datetime
import os
import shutil
import struct
import subprocess
import sys

import pytest

PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.environ.get("APP_SCRIPT") or os.path.join(PROCESS, "match-dng-to-jpg.py")
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
import dng_file  # noqa: E402
import estimate  # noqa: E402
import selection  # noqa: E402
import sidecar  # noqa: E402

BIG, SMALL = (8156, 6124), (4080, 3072)


def dng(path, size=SMALL):
    """A DNG's tags, without a picture: a raw image of this size."""
    tags = b"".join(struct.pack("<HHII", tag, 4, 1, value) for tag, value in ((256, size[0]), (257, size[1]), (262, 32803)))
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"II*\0" + struct.pack("<IH", 8, 3) + tags + b"\0" * 4)
    path.with_suffix(".jpg").write_bytes(b"")
    return str(path)


def line(n, seconds, size=SMALL, **more):
    """A line of the report."""
    return {"Run": f"2026-12-{n:02} 10:00:00", "Folder": "gone", "Photo": f"{n}.dng", "Result": "Saved", "Seconds": str(seconds),
            "Resolution": f"{size[0]} x {size[1]}" if size else "", "Graphics card": "a card", **more}


def guess(lines, photos, **options):
    return estimate.Estimate(estimate.history(lines), photos, **options)


def test_resolution(tmp_path):
    assert dng_file.resolution(dng(tmp_path / "a.dng", BIG)) == BIG
    for n, data in enumerate((b"", b"II*\0", b"II*\0\xff\xff\xff\xff", b"II*\0" + struct.pack("<IH", 8, 9), b"not a DNG at all")):
        (tmp_path / f"{n}.dng").write_bytes(data)
        assert dng_file.resolution(str(tmp_path / f"{n}.dng")) is None
    assert dng_file.resolution(str(tmp_path / "gone.dng")) is None


def test_the_median_of_the_last_ten_similar_photos(tmp_path):
    a, b = dng(tmp_path / "a.dng"), dng(tmp_path / "b.dng")
    lines = [line(n, 1000) for n in range(1, 6)] + [line(n, 100) for n in range(6, 15)] + [line(15, 900)]
    lines += [line(20, 5, Result="Failed"), line(21, 7, BIG), line(22, 7, Look="Versions: Plain match, Moody"), line(23, 7, Seconds=""),
              line(24, 7, **{"Graphics card": "Not used"})]
    for given in (lines, lines[::-1]):      # the person may have sorted the report
        e = guess(given, [a, b])
        assert e.seconds() == pytest.approx(200) and e.basis() == "based on your last 10 similar photos"
    assert e.text() == "Estimated time: about 3 min for 2 photos (based on your last 10 similar photos)"
    assert guess(lines[:1], [a]).basis() == "based on your last similar photo"


def test_the_nearest_photo_is_scaled(tmp_path):
    big, small = dng(tmp_path / "big.dng", BIG), dng(tmp_path / "small.dng")
    e = guess([line(1, 100), line(2, 500, (1000, 800))], [big])
    assert 110 < e.seconds() < 200 and e.basis() == "based on your last photo, adjusted for another resolution or other settings"
    plain, more = [guess([line(1, 100)], [small], versions=n).seconds() for n in (0, 3)]
    assert plain == pytest.approx(100) and more > 110
    looks = {"Look": "Versions: Plain match, Moody, Vivid + crisp"}
    e = guess([line(1, 100), line(2, 130, **looks)], [small], versions=2)
    assert e.seconds() == pytest.approx(130) and e.kind == estimate.SIMILAR


def test_a_guess_without_earlier_photos(tmp_path):
    big, small = dng(tmp_path / "big.dng", BIG), dng(tmp_path / "small.dng")
    (tmp_path / "odd.dng").write_bytes(b"")
    e = guess([line(1, 100, None)], [big, small, str(tmp_path / "odd.dng")])       # that one's DNG is gone too
    assert e.kind == estimate.GUESSED and "rough guess" in e.basis()
    assert e.expected[big] > e.expected[small] > 0 and e.expected[str(tmp_path / "odd.dng")] > 0


def test_photos_from_before_the_report_had_resolutions(tmp_path):
    old = dng(tmp_path / "old.dng", BIG)
    lines = [{"Run": "12/20/2026 10:00", "Folder": str(tmp_path), "Photo": "old.dng", "Result": "Saved", "Seconds": "300"}]
    e = guess(lines, [old])
    assert e.seconds() == pytest.approx(300) and e.kind == estimate.SIMILAR


def test_whether_the_card_will_be_used():
    past = estimate.history([line(1, 9, **{"Graphics card": card}) for card in ("a card", "Not usable", "Not used")])
    assert not estimate.expects_card(past, True) and estimate.expects_card([], True) and not estimate.expects_card([], False)
    assert estimate.expects_card(past[2:], True)


def test_the_run_corrects_the_estimate(tmp_path):
    photos = [dng(tmp_path / f"{n}.dng") for n in range(4)]
    e = guess([line(1, 100)], photos)
    e.took(photos[0], 200)
    assert e.seconds(photos[1:]) == pytest.approx(600)
    e.took(photos[1], 100)
    assert e.seconds(photos[2:]) == pytest.approx(300)


@pytest.mark.parametrize("seconds, text", [(20, "less than a minute"), (70, "about 1 min"), (1190, "about 20 min"), (3590, "about 1 h"),
                                           (6500, "about 1 h 50 min"), (90000, "about 25 h")])
def test_durations(seconds, text):
    assert estimate.duration(seconds) == text


@pytest.mark.parametrize("seconds, text", [(60, "around 3:01 PM"), (9 * 3600, "around 12:00 AM tomorrow"), (22 * 3600, "around 1:00 PM tomorrow"),
                                           (40 * 3600, "around 7:00 AM on 2026-07-03")])
def test_when_it_is_done(seconds, text):
    assert estimate.finish(seconds, datetime.datetime(2026, 7, 1, 15, 0)) == text


# ---- a list of DNGs
def test_commas_in_names():
    assert selection.split_list('a.dng,b, c.DNG , "D:\\x, y\\d.dng","e.dng", ,') == ["a.dng", "b, c.DNG", "D:\\x, y\\d.dng", "e.dng"]
    text = selection.dng_list(' "a.dng" ,b, c.dng,')
    assert text == "a.dng, b, c.dng" and selection.split_list(text) == ["a.dng", "b, c.dng"]
    assert selection.dng_list(" ") == ""


@pytest.fixture
def folder(tmp_path):
    for n in "abc":
        dng(tmp_path / "photos" / f"{n}.dng")
    dng(tmp_path / "other, folder" / "d.dng")
    return tmp_path / "photos"


def run(folder, *options, photo_folder=True):
    given = ["--photo-folder-path", str(folder)] if photo_folder else []
    return subprocess.run([sys.executable, "-X", "utf8", SCRIPT, "--working-folder-path", str(folder.parent / "work"), *given, *options],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")


def test_the_list_overrides_the_other_choices(folder):
    ledger = sidecar.Ledger(str(folder.parent / "ledger.json"))
    text = f"c.dng, {folder.parent / 'other, folder' / 'd.dng'}, a.dng, c.dng, A.dng.txt"
    s = selection.Selection(str(folder), ledger, start="2030-01-01", limit=1, files=text)
    assert [os.path.basename(d) for d, *_ in s.ready] == ["c.dng", "d.dng", "a.dng"]
    assert s.missing == [str(folder / "A.dng.txt")] and s.name(s.ready[1][0]) == s.ready[1][0]
    r = run(folder, "--dng-file-paths", text, "--maximum-photos", "1", "--start-date", "2030-01-01", "--end-date", "2029-01-01")
    assert r.returncode == 0 and "Will be edited: 3\n  c.dng" in r.stdout and "no such DNG file: 1\n  A.dng.txt" in r.stdout, r.stdout + r.stderr
    assert "Estimated time: about" in r.stdout and "for 3 photos (a rough guess" in r.stdout
    assert "chooses the photos: --start-date, --end-date, --maximum-photos" in r.stderr


def test_a_listed_photo_is_matched_again_but_a_persons_edit_is_asked_about(folder, monkeypatch):
    kinds = {"a.dng": "tool", "b.dng": "manual"}
    monkeypatch.setattr(sidecar, "classify", lambda path, _: (kinds[os.path.basename(path)], "why"))
    s = selection.Selection(str(folder), None, files="a.dng, b.dng")
    assert (len(s.ready), len(s.permission), s.matched) == (1, 1, [])


def test_a_listed_dng_is_told_apart_from_others_with_its_name(folder):
    for name in ("p.RAW-02.dng", "p.RAW-03.dng"):
        shutil.copyfile(folder / "a.dng", folder / name)
    (folder / "p.jpg").write_bytes(b"")
    s = selection.Selection(str(folder), sidecar.Ledger(str(folder / "ledger.json")), files="p.RAW-03.dng")
    assert [os.path.basename(d) for d, *_ in s.ready] == ["p.RAW-03.dng"] and not s.unclear


def test_full_paths_need_no_photo_folder(folder):
    r = run(folder, "--dng-file-paths", str(folder / "a.dng"), photo_folder=False)
    assert r.returncode == 0 and f"Will be edited: 1\n  {folder / 'a.dng'}" in r.stdout, r.stderr
    r = run(folder, "--dng-file-paths", "a.dng", photo_folder=False)
    assert r.returncode == 2 and "needed: --photo-folder-path" in r.stderr
    assert run(folder, "--dng-file-paths", " , ").returncode == 2


def test_an_editing_run_with_a_list(folder):
    """The stand-in for darktable can't be started, so each photo fails, and only the listed ones are tried."""
    exe = folder / "darktable-mcp.exe"
    exe.write_bytes(b"")
    os.remove(folder / "c.jpg")
    r = run(folder, "--preview", "FALSE", "--darktable-mcp-file-path", str(exe), "--dng-file-paths",
            f"b.dng, {folder.parent / 'other, folder' / 'd.dng'}, c.dng, gone.dng")
    assert r.returncode == 1 and "skipped or failed 2." in r.stdout, r.stdout + r.stderr
    assert "no JPG with the same name: 1\n  c.dng" in r.stdout and "no such DNG file: 1\n  gone.dng" in r.stdout
    assert "for 2 photos (a rough guess" in r.stderr and "Photo 2 of 2, about" in r.stderr and "left, done around" in r.stderr
    with open(folder.parent / "work" / "Match DNG to JPG report.csv", encoding="utf-8-sig", newline="") as fh:
        assert [(x["Photo"], x["Resolution"]) for x in csv.DictReader(fh)] == [("b.dng", "4080 x 3072"), ("d.dng", "4080 x 3072")]
    r = run(folder, "--preview", "FALSE", "--darktable-mcp-file-path", str(exe), "--dng-file-paths", "gone.dng")
    assert r.returncode == 1 and "nothing to edit" in r.stderr


def test_the_preview_goes_by_the_report(folder):
    work = folder.parent / "work"
    work.mkdir()
    with open(work / "Match DNG to JPG report.csv", "w", encoding="utf-8-sig", newline="") as fh:
        out = csv.DictWriter(fh, list(line(1, 1)))
        out.writeheader()
        out.writerows([line(1, 3000), line(2, 3000)])
    (folder / "a.dng.xmp").write_text("nobody knows who made this")
    r = run(folder)
    assert "Estimated time: about 2 h 30 min for 3 photos (based on your last 2 similar photos)\n" in r.stdout, r.stdout + r.stderr
    assert "That includes about 50 min for 1 photo edited only if you say Yes" in r.stdout
