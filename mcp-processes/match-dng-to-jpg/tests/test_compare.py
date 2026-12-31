"""Comparing looks and keeping one. No darktable needed."""
import importlib
import importlib.util
import os
import re
import struct
import subprocess
import sys

import pytest

PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
import compare  # noqa: E402
import sidecar  # noqa: E402
import xmp_masks  # noqa: E402

SCRIPT = os.path.join(PROCESS, "match-dng-to-jpg.py")
spec = importlib.util.spec_from_file_location("launching_script_for_compare", SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)

XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:digiKam="http://www.digikam.org/ns/1.0/"
 xmlns:darktable="http://darktable.sf.net/" xmp:Rating="%s"%s>
<digiKam:TagsList><rdf:Seq><rdf:li>place/garden</rdf:li></rdf:Seq></digiKam:TagsList>%s</rdf:Description></rdf:RDF></x:xmpmeta>"""


def xmp(name="", ev=None, rating=1, auto="a", current="b"):
    """A sidecar with a rating and a tag from digiKam, and an edit when ev is given."""
    if ev is None:
        return XMP % (rating, "", "")
    return XMP % (rating, f' darktable:version_name="{name}" darktable:history_end="1" darktable:history_auto_hash="{auto}" '
                  f'darktable:history_current_hash="{current}"', '<darktable:history><rdf:Seq><rdf:li darktable:num="0" '
                  f'darktable:operation="exposure" darktable:params="{struct.pack("<f", ev).hex()}"/></rdf:Seq></darktable:history>')


@pytest.fixture
def photo(tmp_path):
    """photo(name) makes a photo with a plain match and the looks Bright and Moody, as --compare-looks leaves it."""
    folder, work = tmp_path / "photos", tmp_path / "work"
    folder.mkdir()
    work.mkdir()

    def make(name="p.1", looks=("Bright", "Moody")):
        dng = str(folder / (name + ".dng"))
        open(dng, "wb").close()
        for n, version in enumerate((compare.PLAIN, *looks)):
            write(dng, n, xmp(version, n))
            make.ledger.add(sidecar.ET.parse(sidecar.version_path(dng, n)).getroot(), dng, 2, version)
        return dng
    make.folder, make.work, make.ledger = str(folder), str(work), sidecar.Ledger(str(work / "edited-by-this-tool.json"))
    return make


def write(dng, number, text):
    with open(sidecar.version_path(dng, number), "w", encoding="utf-8") as f:
        f.write(text)


def files(photo):
    return sorted(f for f in os.listdir(photo.folder) if not f.endswith(".dng"))


def clean(photo, **options):
    """Clean up, and return the lines told."""
    told = []
    chosen = compare.CleanUp(photo.folder, photo.ledger, **options)
    failed = chosen.run(os.path.join(photo.work, "xmp-backups"), told.append)
    return failed, told


def edit_in(path):
    """(version name, exposure, rating) of a sidecar."""
    text = open(path, encoding="utf-8").read()
    return (re.search('version_name="(.*?)"', text).group(1), struct.unpack("<f", bytes.fromhex(re.search('params="(.*?)"', text).group(1)))[0],
            int(re.search('Rating="(.)"', text).group(1)))


# ---- the list of looks
def test_the_looks_are_those_of_the_options():
    options = {a.option_strings[-1]: a.choices for a in launcher.make_parser()._actions}
    assert {o: ("as the JPG", *names) for o, names in compare.LOOKS.items()} == {o: tuple(options[o]) for o in compare.LOOKS}


def test_a_list_of_looks():
    text = compare.looks_list(" Moody ,crisp+VIVID,  open  shadows")
    assert text == "moody, vivid + crisp, open shadows"
    assert compare.parse(text) == [["moody"], ["vivid", "crisp"], ["open shadows"]]
    assert [compare.title(x) for x in compare.parse(text)] == ["Moody", "Vivid + crisp", "Open shadows"]
    assert compare.looks_list(" ") == ""


@pytest.mark.parametrize("text, said", [("mody", "'mody' isn't a look"), ("moody,", "missing"), ("bright + moody", "can't be mixed"),
                                        ("soft + warm, warm + soft", "twice")])
def test_a_mistake_in_the_list(text, said):
    with pytest.raises(compare.argparse.ArgumentTypeError, match=said):
        compare.looks_list(text)


# ---- darktable's file names
def test_versions_are_found_by_darktables_rule(photo):
    dng = photo()
    for name in ("p.1_3.dng.xmp", "p.1_x1.dng.xmp", "p.1_07.dng.xmp", "p.1_07.dng", "p.1_004.DNG.XMP", "p.10_01.dng.xmp"):
        open(os.path.join(photo.folder, name), "w").close()
    assert list(sidecar.version_numbers(dng)) == [0, 1, 2, 4]       # 07 belongs to a photo of its own
    numbers = sidecar.free_numbers(dng, reuse=[2])
    assert [next(numbers) for _ in range(5)] == [2, 3, 5, 6, 8]


# ---- keeping one
def test_the_marked_version_takes_the_main_name_and_digikams_newer_data_stays(photo):
    dng = photo()
    write(dng, 2, xmp("keep Moody", 2))
    write(dng, 0, xmp(compare.PLAIN, 0, rating=5))      # rated in digiKam after the run
    assert clean(photo) == (0, ["p.1.dng: keep Moody; remove Plain match, Bright"])
    assert files(photo) == ["p.1.dng.xmp"] and edit_in(dng + ".xmp") == ("Moody", 2, 5)
    assert "place/garden" in open(dng + ".xmp", encoding="utf-8").read()
    kept = os.listdir(os.path.join(photo.work, "xmp-backups"))
    assert sorted(k.split("-", 3)[3] for k in kept) == ["p.1.dng.xmp", "p.1_01.dng.xmp", "p.1_02.dng.xmp"]
    assert clean(photo) == (0, []) and sidecar.classify(dng, photo.ledger)[0] == "tool"


@pytest.mark.parametrize("name, kept", [("KEEP: Bright", "Bright"), ("Bright, keep", "Bright"), ("keep", "Bright")])
def test_ways_to_mark(photo, name, kept):
    dng = photo()
    write(dng, 1, xmp(name, 1))
    assert clean(photo)[0] == 0 and edit_in(dng + ".xmp") == (kept, 1, 1)


def test_the_plain_match_can_be_the_pick(photo):
    dng = photo()
    write(dng, 0, xmp("keep Plain match", 0))
    assert clean(photo)[0] == 0
    assert files(photo) == ["p.1.dng.xmp"] and edit_in(dng + ".xmp") == (compare.PLAIN, 0, 1)


def test_the_only_one_left_is_the_pick(photo):
    dng = photo()
    os.remove(dng + ".xmp")
    os.remove(sidecar.version_path(dng, 1))
    # a new run must not match it again, also when digiKam has written its data to a new main file since
    assert sidecar.classify(dng, photo.ledger)[0] == "tool"
    write(dng, 0, xmp(rating=4))
    assert sidecar.classify(dng, photo.ledger)[0] == "tool"
    assert clean(photo)[0] == 0
    assert files(photo) == ["p.1.dng.xmp"] and edit_in(dng + ".xmp") == ("Moody", 2, 4)


def test_nothing_is_done_without_a_clear_pick(photo):
    waiting, both = photo("a"), photo("b")
    for n, name in ((1, "keep Bright"), (2, "keep Moody")):
        write(both, n, xmp(name, n))
    before = files(photo)
    chosen = compare.CleanUp(photo.folder, photo.ledger)
    assert [[p.dng for p in chosen.plans[s]] for s in (compare.READY, compare.WAITING, compare.STUCK)] == [[], [waiting], [both]]
    assert clean(photo) == (0, []) and files(photo) == before


def test_versions_changed_by_hand(photo):
    pick, other, main = photo("a"), photo("b"), photo("c")
    write(pick, 2, xmp("keep Moody", 2.5))      # the pick itself was edited further
    write(other, 2, xmp("keep Moody", 2))
    write(other, 1, xmp("Bright", 1.5))
    write(main, 2, xmp("keep Moody", 2))
    write(main, 0, xmp("Plain match", 0.5))
    failed, told = clean(photo)
    assert not failed and told == ["a.dng: keep Moody; remove Plain match, Bright",
                                   "b.dng: keep Moody; remove Plain match; edited by hand, so left alone: Bright"]
    assert files(photo) == ["a.dng.xmp", "b.dng.xmp", "b_01.dng.xmp", "c.dng.xmp", "c_01.dng.xmp", "c_02.dng.xmp"]
    assert edit_in(pick + ".xmp")[1] == 2.5 and edit_in(main + ".xmp")[1] == 0.5
    assert "by hand" in compare.Plan(main, photo.ledger).why


def test_photos_this_process_did_not_compare_are_not_touched(photo):
    photo()
    os.rename(os.path.join(photo.folder, "p.1.dng"), os.path.join(photo.folder, "x.dng"))
    for f in files(photo):
        os.rename(os.path.join(photo.folder, f), os.path.join(photo.folder, f.replace("p.1", "x")))
    write(os.path.join(photo.folder, "x.dng"), 1, xmp("keep Bright", 1))
    assert not any(compare.CleanUp(photo.folder, photo.ledger).plans.values())


def test_painted_masks_go_with_their_version(photo):
    dng = photo()
    write(dng, 2, xmp("keep Moody", 2.5))
    for n in (1, 2):
        with open(sidecar.data_file(sidecar.version_path(dng, n)), "w") as f:
            f.write(str(n))
    assert clean(photo)[0] == 0 and files(photo) == ["p.1.dng.dtdata", "p.1.dng.xmp"]
    assert open(dng + ".dtdata").read() == "2"


def test_a_run_that_was_stopped_can_be_finished(photo, monkeypatch):
    dng = photo()
    write(dng, 2, xmp("keep Moody", 2.5))
    with monkeypatch.context() as m:
        m.setattr(sidecar, "remove", lambda path: (_ for _ in ()).throw(PermissionError("in use")))
        failed, told = clean(photo)
        assert failed == 1 and "in use" in told[0]
    assert edit_in(dng + ".xmp") == ("Moody", 2.5, 1) and len(files(photo)) == 3
    assert clean(photo)[0] == 0 and files(photo) == ["p.1.dng.xmp"]


def test_limit_and_dates(photo):
    for name in "ab":
        write(photo(name), 1, xmp("keep Bright", 1))
    chosen = compare.CleanUp(photo.folder, photo.ledger, limit=1)
    assert (len(chosen.plans[compare.READY]), len(chosen.later)) == (1, 1)
    assert not any(compare.CleanUp(photo.folder, photo.ledger, start="2026-01-01").plans.values())     # no capture date


# ---- making the versions
@pytest.fixture
def save(photo, monkeypatch):
    """save(dng, looks) saves a match and versions with those looks, with a stand-in for darktable; bad looks aren't read back
    as they should be."""
    monkeypatch.setitem(sys.modules, "match-dng-to-jpg", launcher)      # pytest has another module of this name
    editor = importlib.import_module("editor")

    def write_edit(writer, path, stack, allowed, layers):
        assert not os.path.exists(path + ".xmp")
        with open(path + ".xmp", "w") as f:
            f.write(xmp("", stack, rating=0))
        return 11

    def check_saved(app, dng, edits):
        if save.bad:
            raise editor.NotTheSame("not the same")
    monkeypatch.setattr(editor.darktable, "write_edit", write_edit)
    monkeypatch.setattr(editor, "check_saved", check_saved)
    monkeypatch.setattr(editor.looks, "apply", lambda m, names: {"moody": 20, "warm": 21}[names[0]])
    match = type("Match", (), dict(values=10, image=None, layers=[], stack=lambda self, v: v, whole=lambda self, v: None))()

    def save(dng, *looks):
        app = type("App", (), dict(compare_looks=[[x] for x in looks], look=[], ledger=photo.ledger, data=photo.work, temp=photo.work,
                                   writer=lambda self: None, fingerprint=staticmethod(editor.App.fingerprint)))()
        edits, _ = editor.write_sidecars(app, dng, match)
        for e in edits:
            photo.ledger.add(sidecar.ET.parse(e.path).getroot(), dng, 2, e.name)
    save.bad = False
    return save


def test_versions_start_with_the_data_in_the_main_sidecar(photo, save):
    dng = photo(looks=())
    write(dng, 0, xmp(rating=5))
    save(dng, "moody", "warm")
    assert [edit_in(sidecar.version_path(dng, n)) for n in range(3)] == [("Plain match", 10, 5), ("Moody", 20, 5), ("Warm", 21, 5)]
    assert "place/garden" in open(sidecar.version_path(dng, 2), encoding="utf-8").read()


def test_a_new_comparison_replaces_the_old_one_but_not_what_a_person_did(photo, save):
    dng = photo(looks=("Bright", "Cool", "Soft", "Vivid"))
    write(dng, 2, xmp("Cool", 2.5))
    write(dng, 3, xmp("keep Soft", 3))
    save(dng, "warm")
    assert [(n, *edit_in(p)[:2]) for n, p in sidecar.version_numbers(dng).items()] == [
        (0, "Plain match", 10), (1, "Warm", 21), (2, "Cool", 2.5), (3, "keep Soft", 3)]
    assert len(os.listdir(os.path.join(photo.work, "xmp-backups"))) == 3


def test_one_match_leaves_the_versions_alone(photo, save):
    dng = photo()
    save(dng)
    assert len(files(photo)) == 3 and edit_in(dng + ".xmp")[1] == 10


def test_nothing_changes_when_a_version_is_not_read_back_right(photo, save):
    dng = photo(looks=("Bright",))
    before = {f: open(os.path.join(photo.folder, f)).read() for f in files(photo)}
    save.bad = True
    with pytest.raises(RuntimeError):
        save(dng, "warm", "moody")
    assert {f: open(os.path.join(photo.folder, f)).read() for f in files(photo)} == before


# ---- the command line
def run(photo, *options):
    return subprocess.run([sys.executable, "-X", "utf8", SCRIPT, "--working-folder-path", photo.work, "--photo-folder-path", photo.folder, *options],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")


def test_clean_up_from_the_command_line(photo):
    dng = photo()
    write(dng, 1, xmp("keep Bright", 1))
    photo("q")
    r = run(photo, "--clean-up-looks", "TRUE")
    assert r.returncode == 0 and "Will be cleaned up: 1" in r.stdout and "Nothing picked yet: left alone: 1" in r.stdout
    assert len(files(photo)) == 6
    r = run(photo, "--clean-up-looks", "TRUE", "--preview", "FALSE")
    assert r.returncode == 0 and "Cleaned up 1, failed 0, left alone 1." in r.stdout
    assert files(photo) == ["p.1.dng.xmp", "q.dng.xmp", "q_01.dng.xmp", "q_02.dng.xmp"]
    assert "clean up: p.1.dng: keep Bright" in open(os.path.join(photo.work, "log.txt"), encoding="utf-8").read()


def test_clean_up_waits_for_darktable_to_be_closed(photo, monkeypatch, capsys):
    """An open darktable would save the removed versions again."""
    write(photo(), 1, xmp("keep Bright", 1))
    answer = b'"darktable.exe","4711","Console","1","900,000 K"\r\n'
    monkeypatch.setattr(launcher.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, answer))
    args = launcher.make_parser().parse_args(["--clean-up-looks", "TRUE"])
    paths = {"--working-folder-path": photo.work, "--photo-folder-path": photo.folder}
    with pytest.raises(SystemExit) as stopped:
        launcher.clean_up(paths, args, False)
    assert stopped.value.code == 1 and "close darktable first" in capsys.readouterr().err and len(files(photo)) == 3
    answer = b"INFO: No tasks are running which match the specified criteria.\r\n"
    with pytest.raises(SystemExit) as done:
        launcher.clean_up(paths, args, False)
    assert done.value.code == 0 and len(files(photo)) == 1


MATCHING = ("--compare-looks", "moody", "--light", "bright", "--redo-matched", "TRUE", "--replace-existing-edits", "TRUE")


def test_clean_up_wins_over_matching(photo):
    """Leftover options for matching don't stop it, and a preview still changes nothing."""
    write(photo(), 1, xmp("keep Bright", 1))
    ignored = "Ignored, because --clean-up-looks TRUE doesn't match photos: --compare-looks, --light, --redo-matched, --replace-existing-edits\n"
    r = run(photo, "--clean-up-looks", "TRUE", *MATCHING)
    assert r.returncode == 0 and ignored in r.stderr and "Will be cleaned up: 1" in r.stdout and len(files(photo)) == 3
    r = run(photo, "--clean-up-looks", "TRUE", *MATCHING, "--preview", "FALSE")
    assert r.returncode == 0 and ignored in r.stderr and "Cleaned up 1, failed 0" in r.stdout and len(files(photo)) == 1


@pytest.mark.parametrize("given, left, told", [
    (("--compare-looks", "moody", "--light", "bright", "--detail", "soft"), {"compare_looks": "moody", "light": "as the JPG", "detail": "as the JPG"},
     ["Ignored, because --compare-looks chooses the looks: --light, --detail"]),
    (("--dng-file-paths", "p.dng", "--start-date", "2026-12-23", "--end-date", "2026-12-22", "--maximum-photos", "1", "--include-subfolders", "TRUE"),
     {"start_date": "", "end_date": "", "maximum_photos": "", "include_subfolders": False},
     ["Ignored, because --dng-file-paths chooses the photos: --start-date, --end-date, --maximum-photos, --include-subfolders"]),
    (("--start-date", "2026-12-23", "--end-date", "2026-12-22"), {"start_date": "2026-12-22", "end_date": "2026-12-23"},
     ["--start-date is after --end-date, so they are swapped: 2026-12-22 to 2026-12-23"]),
    (("--light", "bright", "--redo-matched", "TRUE", "--start-date", "2026-12-22", "--end-date", "2026-12-22"),
     {"light": "bright", "redo_matched": True, "start_date": "2026-12-22"}, []),
    (("--clean-up-looks", "TRUE", "--light", "", "--redo-matched", "", "--compare-looks", ""), {"clean_up_looks": True}, [])])
def test_which_option_wins(given, left, told):
    args = launcher.make_parser().parse_args(list(given))
    assert launcher.settle_conflicts(args) == told
    assert {name: getattr(args, name) for name in left} == left


def test_a_look_that_does_not_exist_is_a_mistake(photo):
    r = run(photo, "--compare-looks", "nice")
    assert r.returncode == 2 and "Error:" in r.stderr


# ---- edits that darktable saved again
MASKS = [("JPG match lighten", 0.4, [(0.5, 0.5, 0.2, 0.1, 0, 0.1, 0.8), (0.3, 0.3, 0.1, 0.1, 10, 0.1, 0.5)], 20)]


def masked(change=lambda points: None, resave=False):
    """A sidecar with a masked exposure, as add_exposures makes it or as darktable's darkroom saves it again."""
    text = xmp_masks.add_exposures(xmp("Moody", 1).replace("<darktable:history>", '<darktable:masks_history><rdf:Seq/></darktable:masks_history>'
                                                         '<darktable:history>').replace("darktable:history_end", 'darktable:iop_order_version="4" '
                                                                                       "darktable:history_end"), MASKS)
    if resave:
        text = text.replace('mask_version="6"', 'mask_version="7"')
        point = lambda number, state, opacity: [number, 1000, state, opacity, 1.0]
        points = [point(0x40000001, 1 << 18 | 1 << 19, 1.0), point(1001, 3, 0.8), point(1002, 3, 0.5)]
        change(points)
        data = b"".join(struct.pack("<iiif156xf64x", *p) for p in points)
        text = re.sub(r'(mask_type="4".*?mask_points=")[^"]*(" darktable:mask_nb=")2', lambda m: m.group(1) + data.hex() + m.group(2) + "3", text)
        old = re.search('blendop_params="(.*?)"', text).group(1)
        text = text.replace(old, (b"\x11" + xmp_masks.unpacked(old)[1:]).hex())
    return sidecar.signature(sidecar.ET.fromstring(text))


def test_an_edit_that_darktable_only_opened_is_still_our_own():
    assert masked(resave=True) == masked()


@pytest.mark.parametrize("where, value", [((1, 3), 0.7), ((1, 2), 7), ((0, 2), 1 << 18), ((0, 4), 0.5), ((2, 0), 1005)])
def test_a_changed_mask_counts_as_an_edit(where, value):
    def change(points):
        points[where[0]][where[1]] = value
    assert masked(change, resave=True) != masked()


def test_edits_recorded_by_earlier_versions_are_still_known(photo):
    dng = photo("old")
    root = sidecar.ET.parse(dng + ".xmp").getroot()
    ledger = sidecar.Ledger(os.path.join(photo.work, "other.json"))
    ledger.data[sidecar._fingerprint(root, lambda core: core) + ":old.dng"] = {"file": "old.dng"}
    assert sidecar.classify(dng, ledger)[0] == "tool" and not ledger.compared(dng)


def test_clean_up_of_a_list(photo):
    for name in ("p.1", "q"):
        write(photo(name), 1, xmp("keep Bright", 1))
    open(os.path.join(photo.folder, "r.dng"), "wb").close()
    text = "q.dng, r.dng, gone.dng"
    r = run(photo, "--clean-up-looks", "TRUE", "--dng-file-paths", text, "--start-date", "2030-01-01")
    assert r.returncode == 0 and "Will be cleaned up: 1\n  q.dng" in r.stdout and "no such DNG file: 1\n  gone.dng" in r.stdout
    assert "made no versions of it: 1\n  r.dng" in r.stdout
    r = run(photo, "--clean-up-looks", "TRUE", "--preview", "FALSE", "--dng-file-paths", text)
    assert r.returncode == 1 and "Cleaned up 1, failed 0, left alone 1." in r.stdout and "gone.dng" in r.stdout
    assert [f for f in files(photo) if f.startswith("q")] == ["q.dng.xmp"] and len(files(photo)) == 4
