"""The window (--gui TRUE), driven with real clicks. No darktable needed: where matching is started, the stand-in for it can't
run, so every photo fails, and the window has to tell that."""
import csv
import importlib
import importlib.util
import os
import struct
import subprocess
import sys
import time

import pytest

tk = pytest.importorskip("tkinter")
Image = pytest.importorskip("PIL.Image")
pytest.importorskip("PIL.ImageTk")
pytestmark = pytest.mark.gui

PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
SCRIPT = os.path.join(PROCESS, "match-dng-to-jpg.py")
# loaded by its path: pytest has a module of this name already, made from the folder's
spec = importlib.util.spec_from_file_location("launching_script_for_window", SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)
before = sys.modules.get("match-dng-to-jpg")
sys.modules["match-dng-to-jpg"] = launcher
import window  # noqa: E402
if before is None:
    del sys.modules["match-dng-to-jpg"]
else:
    sys.modules["match-dng-to-jpg"] = before
import launch  # noqa: E402
import session  # noqa: E402
import sidecar  # noqa: E402

XMP = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:darktable="http://darktable.sf.net/" darktable:version_name="%s" darktable:history_end="1"
 darktable:history_auto_hash="a" darktable:history_current_hash="b"><darktable:history><rdf:Seq><rdf:li darktable:num="0"
 darktable:operation="exposure" darktable:params="%s"/></rdf:Seq></darktable:history></rdf:Description></rdf:RDF></x:xmpmeta>"""


def write_xmp(dng, number=0, name="", ev=1.0):
    path = sidecar.version_path(dng, number)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(XMP % (name, struct.pack("<f", ev).hex()))
    return path


def write_dng(path, day):
    """The start of a DNG, with its capture time."""
    with open(path, "wb") as fh:
        fh.write(b"II*\0" + struct.pack("<I", 8) + struct.pack("<HHHII", 1, 0x8769, 4, 1, 26) + b"\0" * 4
                 + struct.pack("<HHHII", 1, 0x9003, 2, 20, 44) + b"\0" * 4 + f"2026:12:{day:02d} 10:16:53\0".encode())


class Desk:
    """A folder with photos a (matched before), b, c (edited by hand), d (without a JPG) and e, taken on December 1 to 5, a
    working folder, and the windows that a test opens."""

    def __init__(self, tmp_path):
        self.photos, self.work = tmp_path / "my photos", tmp_path / "work"
        self.photos.mkdir()
        self.work.mkdir()
        self.mcp = tmp_path / "darktable-mcp.exe"
        self.mcp.write_bytes(b"")
        for day, name in enumerate("abcde", 1):
            write_dng(self.dng(name), day)
            if name != "d":
                Image.new("RGB", (400, 300), (40 * day, 90, 60)).save(self.photos / f"{name}.jpg")
        ledger = sidecar.Ledger(str(self.work / "edited-by-this-tool.json"))
        ledger.add(sidecar.ET.parse(write_xmp(self.dng("a"))).getroot(), self.dng("a"), 2)
        write_xmp(self.dng("c"), ev=2.0)
        self.apps = []

    def dng(self, name):
        return str(self.photos / f"{name}.dng")

    def args(self, **options):
        given = {"gui": "TRUE", "working_folder_path": self.work, "photo_folder_path": self.photos, "darktable_mcp_file_path": self.mcp, **options}
        return launcher.make_parser().parse_args([x for name, value in given.items() for x in ("--" + name.replace("_", "-"), str(value))])

    def open(self, **options):
        app = window.App(self.args(**options), window.Settings(str(self.work), window.SETTINGS_FILE))
        self.apps.append(app)
        app.asked = []
        app.answer = None
        app.ask = lambda kind, text: app.asked.append(text) or app.answer
        app.geometry("%dx%d+0+0" % app.px(*app.MINSIZE))
        wait(app)
        return app

    def report(self):
        with open(self.work / "Match DNG to JPG report.csv", encoding="utf-8-sig", newline="") as fh:
            return {line["Photo"][0]: line["Result"] for line in csv.DictReader(fh)}


def wait(app, until=None, seconds=30):
    """Let the window work until a condition holds, or by default until nothing is pending."""
    end = time.monotonic() + seconds
    quiet = lambda: not (app._refresh_job or app._estimate_job or app.background.busy() or app.run)
    app.update()
    while not (until or quiet)():
        assert time.monotonic() < end, "the window didn't get there in time"
        app.update()
        time.sleep(0.005)
    app.update()


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "match-dng-to-jpg", launcher)
    desk = Desk(tmp_path)
    yield desk
    for app in desk.apps:
        app.answer = True
        try:
            if app.run:
                app.run.runner.kill()
                wait(app)
            app._on_close()
        except tk.TclError:     # closed already
            pass


def chosen(app):
    return "".join(os.path.basename(row.dng)[0] for row in app.chosen())


def row_of(app, name):
    return next(row for row in app.photos.rows.values() if os.path.basename(row.dng) == name + ".dng")


def status(app, name):
    return app.photos.tree.set(row_of(app, name).iid, "status")


def click_box(app, name, h):
    tree, iid = app.photos.tree, row_of(app, name).iid
    tree.see(iid)
    app.update()
    x, y, _, height = tree.bbox(iid)
    h.click(tree, x + app.photos.box, y + height // 2)


def test_every_option_is_in_the_window():
    """--gui and --preview open it, the list has check boxes for --dng-file-paths, and --clean-up-looks is a button."""
    options = set(vars(launcher.make_parser().parse_args([])))
    assert options == set(window.OPTIONS) | {"gui", "preview", "dng_file_paths", "clean_up_looks"}


@pytest.mark.parametrize("options, photos", [
    ({}, "bce"), ({"redo_matched": "TRUE"}, "abce"), ({"start_date": "2026-12-02", "end_date": "2026-12-03"}, "bc"),
    ({"start_date": "2026-12-03", "end_date": "2026-12-02"}, "bc"), ({"maximum_photos": 2}, "be"),
    ({"dng_file_paths": "a.dng, e.dng, gone.dng", "maximum_photos": 1}, "ae"),
    ({"compare_looks": "moody", "light": "bright"}, "bce")])
def test_the_same_photos_as_on_the_command_line(desk, options, photos):
    app = desk.open(**options)
    args = desk.args(**options)
    launcher.settle_conflicts(args)
    there = launcher.select({"--working-folder-path": str(desk.work), "--photo-folder-path": str(desk.photos)}, args)
    assert chosen(app) == photos == "".join(sorted(os.path.basename(p[0])[0] for p in there.ready + there.permission))
    assert app.summary.cget("text").startswith(f"{len(photos)} of ")
    assert app.args.light == args.light and app.args.compare_looks == args.compare_looks


def test_the_list_follows_the_options_and_says_why(desk):
    app = desk.open()
    assert [status(app, n) for n in "abcde"] == ["Matched before", "Will be matched", "Will ask you first", "No JPG with this name", "Will be matched"]
    app.vars["replace_existing_edits"].set(True)
    app.vars["start_date"].set("2026-12-03")
    wait(app)
    assert [status(app, n) for n in "abcde"] == ["Outside the dates"] * 2 + ["Will be matched", "No JPG with this name", "Will be matched"]
    assert [app.photos.tree.item(row_of(app, n).iid, "tags")[0] for n in "bc"] == ["off", "on"]
    assert "min" in app.time_label.cget("text")
    app.vars["start_date"].set("2026-12-3")     # halfway through typing: the photos stay, and nothing can start
    wait(app)
    assert chosen(app) == "ce" and "YYYY-MM-DD" in app.problem_label.cget("text") and app.start_btn.instate(["disabled"])
    app.vars["start_date"].set("")
    wait(app)
    assert chosen(app) == "bce" and not app.problem_label.cget("text") and not app.start_btn.instate(["disabled"])


def test_checks_by_hand(desk, h):
    app = desk.open()
    click_box(app, "b", h)
    assert chosen(app) == "ce" and status(app, "b") == "Unchecked by you"
    click_box(app, "a", h)      # left out by the options, and taken in all the same
    assert chosen(app) == "ace" and status(app, "a") == "Will be matched again"
    click_box(app, "d", h)      # has no JPG
    assert chosen(app) == "ace"
    app.vars["maximum_photos"].set("1")
    wait(app)
    assert chosen(app) == "a"       # b is the one that the maximum leaves, and it is still unchecked
    app.vars["maximum_photos"].set("")
    wait(app)
    h.click(app.reset_btn)
    assert chosen(app) == "bce" and app.reset_btn.instate(["disabled"])
    h.click(app.none_btn)
    assert chosen(app) == "" and app.start_btn.instate(["disabled"])
    h.click(app.all_btn)
    assert chosen(app) == "abce"
    app.photos.tree.selection_set([row_of(app, n).iid for n in "bc"])
    app.photos.tree.focus_force()
    app.photos.tree.event_generate("<space>")
    app.update()
    assert chosen(app) == "ae"
    app.show.set("checked")
    app._show_changed()
    assert len(app.photos.tree.get_children()) == 2


@pytest.mark.parametrize("answer, results", [(True, {"c": "Failed", "e": "Failed"}), (None, {}),
                                             (False, {"c": "Left alone: edited before", "e": "Failed"})])
def test_matching_the_checked_photos(desk, h, answer, results):
    """The question is asked in the window, before anything starts, and only about photos that are checked."""
    app = desk.open()
    click_box(app, "b", h)
    app.answer = answer
    h.click(app.start_btn)
    wait(app, lambda: app.asked)
    wait(app, seconds=60)
    assert len(app.asked) == 1 and "c.dng" in app.asked[0] and "e.dng" not in app.asked[0]
    if answer is None:
        assert not (desk.work / "Match DNG to JPG report.csv").exists()
        return
    assert desk.report() == results
    words = app.status.cget("text")
    assert words.startswith("Saved 0") and f"failed {list(results.values()).count('Failed')}" in words
    assert "2 of 2" in app.output.get("1.0", "end") or answer is False
    assert app.photos.tree.set(row_of(app, "e").iid, "details").startswith("Failed: could not be matched")
    assert app.report_lines == 2 and len(app.report.tree.get_children()) == 2
    assert not os.listdir(desk.work / "tmp")
    assert open(sidecar.path_for(desk.dng("c"))).read().count("exposure") == 1


def test_replacing_without_asking(desk, h):
    app = desk.open(replace_existing_edits="TRUE", start_date="2026-12-03", end_date="2026-12-03")
    h.click(app.start_btn)
    wait(app, lambda: app.run)
    assert app.vars["redo_matched"].get() is False and all(w.instate(["disabled"]) for w in app.inputs) and not app.stop_btn.instate(["disabled"])
    wait(app, seconds=60)
    assert app.asked == [] and desk.report() == {"c": "Failed"}
    assert not any(w.instate(["disabled"]) for w in app.inputs) and app.stop_btn.instate(["disabled"])


def test_an_edit_made_after_the_list_was_read_is_asked_about(desk, h):
    app = desk.open()
    click_box(app, "c", h)
    write_xmp(desk.dng("e"), ev=3.0)
    h.click(app.start_btn)
    wait(app, lambda: app.asked)
    wait(app)
    assert "e.dng" in app.asked[0]


def test_what_is_missing_is_told_before_starting(desk, h):
    app = desk.open()
    app.vars["darktable_mcp_file_path"].set("")
    h.click(app.start_btn)
    wait(app)
    assert "darktable-mcp.exe" in app.status.cget("text") and not app.run


def test_events_show_in_the_list_and_the_bar(desk):
    app = desk.open()

    class Runner:
        lines = window.queue.Queue()
        over = False
        process = type("P", (), {"returncode": 0})()

        def ended(self):
            return self.over
    link = session.Session(str(desk.work / "run"))
    os.mkdir(link.folder)
    app.run = run = window.Run(Runner(), link, dict.fromkeys([desk.dng("b"), desk.dng("e")]))
    for event in (session.line("photo", dng=desk.dng("b"), number=1, of=2, seconds=600.0, this=300.0), "a line for people",
                  session.line("step", what="Masking areas")):
        run.runner.lines.put(event)
    wait(app, lambda: run.step == "Masking areas")
    wait(app, lambda: "Masking" in app.doing.cget("text"))
    assert status(app, "b") == "Matching now" and status(app, "e") == "Waiting"
    assert "Photo 1 of 2: b.dng" in app.doing.cget("text") and "about 10 min left" in app.left_label.cget("text")
    assert "a line for people" in app.output.get("1.0", "end")
    app.stop()
    assert link.asked_to_stop() and app.stop_btn.cget("text") == "Stop now"
    run.runner.lines.put(session.line("done", dng=desk.dng("b"), result="Saved", text="saved b.dng.xmp, difference 9.1 -> 2.0"))
    run.runner.over = True
    wait(app, lambda: not app.run)
    wait(app)
    assert app.status.cget("text") == "Saved 1, not started 1."
    assert app.photos.tree.set(row_of(app, "b").iid, "details") == "Saved: difference 9.1 -> 2.0"


def test_the_editing_ends_between_photos_when_asked(desk):
    link = session.Session(str(desk.work / "run"))
    os.mkdir(link.folder)
    link.write([desk.dng("b"), desk.dng("e")], [])
    link.ask_to_stop()
    command = launcher.editor_command({"--darktable-mcp-file-path": str(desk.mcp), "--photo-folder-path": str(desk.photos)}, str(desk.work),
                                      desk.args(), sys.executable, session_folder_path=link.folder)
    r = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
    assert "Stopped. 2 photos left for another run." in r.stdout and not (desk.work / "Match DNG to JPG report.csv").exists()


def test_closing_during_a_run_waits_for_the_photo(desk):
    app = desk.open()
    app.run = run = window.Run(None, session.Session(str(desk.work)), {})
    app._cancel_job("_poll_job")
    app.answer = False
    app._on_close()
    assert app.run is run and not run.stopping
    app.answer = True
    app._on_close()
    assert run.stopping and app.close_after_run and app.winfo_exists()
    app.run = None


@pytest.fixture
def versions(desk):
    """Photo b with a plain match and a Moody version that is marked to keep."""
    ledger = sidecar.Ledger(str(desk.work / "edited-by-this-tool.json"))
    for number, name in enumerate(("Plain match", "Moody")):
        ledger.add(sidecar.ET.parse(write_xmp(desk.dng("b"), number, name, number)).getroot(), desk.dng("b"), 2, name)
    write_xmp(desk.dng("b"), 1, "keep Moody", 1)
    return desk


@pytest.mark.parametrize("darktable_open", [False, True])
def test_cleaning_up_looks(versions, h, monkeypatch, darktable_open):
    monkeypatch.setattr(launcher, "darktable_is_open", lambda: darktable_open)
    desk, app = versions, versions.open()
    h.click(app.clean_btn)
    dialog = lambda: next((w for w in app.winfo_children() if isinstance(w, window.CleanUpDialog)), None)
    wait(app, dialog)
    box = dialog()
    assert [box.tree.item(i, "values")[:2] for i in box.tree.get_children()] == [("b.dng", "Will be cleaned up")]
    assert os.path.exists(sidecar.version_path(desk.dng("b"), 1))
    h.click(box.go)
    wait(app)
    assert os.path.exists(sidecar.version_path(desk.dng("b"), 1)) == darktable_open
    assert ("close darktable first" if darktable_open else "cleaned up 1, failed 0") in app.status.cget("text").lower()
    if not darktable_open:
        assert "keep Moody; remove Plain match" in app.output.get("1.0", "end")
        assert "clean up: b.dng" in (desk.work / "log.txt").read_text(encoding="utf-8")


def write_report(desk, count=12):
    names = ("Run", "Photo", "Folder", "Result", "Difference, final", "Resolution", "Seconds", "My notes")
    with open(desk.work / "Match DNG to JPG report.csv", "w", encoding="utf-8-sig", newline="") as fh:
        out = csv.writer(fh)
        out.writerow(names)
        for i in range(count):
            out.writerow((f"2026-12-31 10:00:{i:02d}", f"p{i}.dng", "D:/x", "Saved" if i % 3 else "Skipped", i * 1.5, "4080 x 3072", 60 + i, "sky" if i == 4 else ""))


def test_the_report_sorts_and_filters(desk, h):
    write_report(desk)
    app = desk.open()
    app.tab.set("report")
    app._tab_changed()
    wait(app)
    report, tree = app.report, app.report.tree
    first = lambda col: [tree.set(i, col) for i in tree.get_children()][:3]
    assert first("photo") == ["p11.dng", "p10.dng", "p9.dng"]
    report.sort_by(tree, "difference_final")
    assert first("difference_final") == ["0.0", "1.5", "3.0"]
    report.sort_by(tree, "difference_final")
    assert first("difference_final") == ["16.5", "15.0", "13.5"]        # as numbers, not as text

    def drop(col):
        box = report.open_filter(tree, col, 300, 300)
        wait(app, box.winfo_viewable)
        return box
    box = drop("result")
    box.vars["Skipped"].set(False)
    h.click(box.ok_btn)
    assert len(tree.get_children()) == 8 and "8 of 12 photos" in app.report_note.cget("text")
    box = drop("difference_final")
    box.low.set("x")
    box.ok()
    assert "Type a number" in box.note.cget("text")
    box.low.set("6")
    box.high.set("3")
    box.ok()
    assert sorted(first("photo")) == ["p2.dng", "p4.dng"]
    box = drop("my_notes")
    box.text.set("SKY")
    box.ok()
    assert first("photo") == ["p4.dng"]
    app.load_report()       # as after each photo of a run
    wait(app)
    assert first("photo") == ["p4.dng"]
    h.click(app.unfilter_btn)
    assert len(tree.get_children()) == 12 and app.unfilter_btn.instate(["disabled"])


def test_what_was_chosen_is_there_next_time(desk):
    app = desk.open(light="moody", maximum_photos=3)
    app.vars["include_subfolders"].set(True)
    app.vars["use_gpu"].set(False)
    app._on_close()
    app = desk.open(photo_folder_path="", light="as the JPG", maximum_photos=1, use_gpu="TRUE")      # a launcher passes defaults too
    now = {name: var.get() for name, var in app.vars.items()}
    assert now["photo_folder_path"] == str(desk.photos) and now["light"] == "moody" and now["include_subfolders"] and not now["use_gpu"]
    assert now["maximum_photos"] == "1"
    app._on_close()
    with open(desk.work / window.SETTINGS_FILE, "w", encoding="utf-8") as fh:
        fh.write("[options]\nlight = purple\nmaximum_photos = many\nuse_gpu = perhaps\n[panels]\nleft_width = 99999\n")
    app = desk.open()
    assert app.vars["light"].get() == "as the JPG" and app.vars["use_gpu"].get() and "maximum" in app.problem


def test_a_working_folder_entered_later(desk):
    app = desk.open()
    app.vars["maximum_photos"].set("2")
    app._on_close()
    app = desk.open(working_folder_path="", photo_folder_path="")
    app.settings = window.Settings(None)
    for name in ("photo_folder_path", "maximum_photos"):
        app.vars[name].set("")
    app.vars["working_folder_path"].set(f'"{desk.work}"')       # as Windows copies a path
    app.use_working_folder(app.path("working_folder_path"))
    wait(app)
    assert app.working == str(desk.work) and app.vars["maximum_photos"].get() == "2" and chosen(app) == "be" and app.lock


def test_adding_looks_to_compare(desk, h):
    app = desk.open()
    app.vars["light"].set("moody")
    h.click(app.add_look)
    app.vars["color"].set("vivid")
    app.vars["detail"].set("crisp")
    h.click(app.add_look)
    wait(app)
    assert app.vars["compare_looks"].get() == "moody, vivid + crisp" and app.args.compare_looks == "moody, vivid + crisp"
    assert app.vars["light"].get() == "as the JPG" and "2 more versions" in app.look_note.cget("text")
    app.vars["light"].set("moody")
    h.click(app.add_look)
    assert "twice" in app.status.cget("text") and app.vars["compare_looks"].get() == "moody, vivid + crisp"


def test_only_the_listed_dngs_until_told_otherwise(desk, h):
    app = desk.open(dng_file_paths="a.dng, gone.dng")
    assert chosen(app) == "a" and len(app.photos.rows) == 2 and status(app, "gone") == "No such DNG file"
    assert all(w.instate(["disabled"]) for w in app.choosers)
    h.click(app.unlist_btn)
    wait(app)
    assert chosen(app) == "bce" and not any(w.instate(["disabled"]) for w in app.choosers)


def test_pictures_and_capture_times_arrive(desk):
    app = desk.open()
    wait(app, lambda: all(row.picture for row in app.photos.rows.values() if row.jpg) and all(r.taken for r in app.photos.rows.values()))
    assert app.photos.tree.set(row_of(app, "b").iid, "taken") == "2026-12-02 10:16:53"


def test_everything_fits_in_the_smallest_window(desk):
    app = desk.open(dng_file_paths="a.dng, b.dng, c.dng", compare_looks="moody, vivid + crisp")
    app.vars["start_date"].set("tomorrow")      # the longest notes
    wait(app)
    todo, cut = [app], []
    while todo:
        w = todo.pop()
        if isinstance(w, (window.PhotoList, window.ReportTable, tk.Toplevel)) or not w.winfo_ismapped() and w is not app:
            continue
        todo += w.winfo_children()
        parent = w.master
        if isinstance(w, (window.ttk.Button, window.ttk.Checkbutton, window.ttk.Radiobutton, window.ttk.Label, window.ttk.Entry)):
            if w not in (app.status, app.time_label, app.left_label, app.photos.empty) and (
                    w.winfo_width() < w.winfo_reqwidth() or w.winfo_height() < w.winfo_reqheight()
                    or w.winfo_x() + w.winfo_width() > parent.winfo_width() or w.winfo_y() + w.winfo_height() > parent.winfo_height()):
                cut.append((w.winfo_class(), w.cget("text") if "text" in w.keys() else str(w)))
    assert not cut
    assert app.photos.tree.winfo_height() > 3 * app.px(52)


def test_closing_leaves_nothing_behind_and_colors_are_gray(desk, h):
    write_report(desk)
    app = desk.open()
    for name in ("Horizontal.TProgressbar", "Photos.Treeview"):
        for option in ("background", "troughcolor", "bordercolor", "lightcolor", "darkcolor", "foreground"):
            color = window.ttk.Style(app).lookup(name, option)
            assert not color or h.is_gray(app, color), (name, option, color)
    left = []
    destroy = app.destroy
    app.destroy = lambda: (left.extend(h.pending_jobs(app)), destroy())
    app._on_close()
    assert left == [] and (desk.work / window.SETTINGS_FILE).exists()


def test_a_mistake_in_the_code_is_shown(desk):
    app = desk.open()
    app.after(0, lambda: 1 / 0)
    wait(app, lambda: "went wrong" in app.status.cget("text"))
    assert "ZeroDivisionError" in app.output.get("1.0", "end")


def test_a_second_launch_goes_to_the_open_window(desk, monkeypatch):
    seen = []

    def mainloop(app):
        """While the first window is open, launch again."""
        assert not desk.apps, "the second launch opened a window of its own"
        desk.apps.append(app)
        wait(app)
        assert window.open_window(desk.args(maximum_photos=1)) == 0
        wait(app, lambda: app.vars["maximum_photos"].get() == "1")
        wait(app)
        seen.append(chosen(app))
        app._on_close()
    monkeypatch.setattr(window.App, "mainloop", mainloop)
    assert window.open_window(desk.args()) == 0
    assert seen == ["b"]


def test_a_bad_working_folder_is_a_mistake_on_the_command_line(desk):
    with pytest.raises(SystemExit) as exc:
        window.open_window(desk.args(working_folder_path=desk.mcp))
    assert exc.value.code == 2


def test_the_launcher_opens_the_window(desk):
    """A real launch, with an option that is a mistake in the window only: it has to come up and stay."""
    p = subprocess.Popen([sys.executable, SCRIPT, "--gui", "TRUE", "--working-folder-path", str(desk.work)], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT)
    try:
        lock = desk.work / "match-dng-to-jpg.lock"
        end = time.monotonic() + 30
        while not lock.exists() and time.monotonic() < end:
            time.sleep(0.05)
        time.sleep(1.5)
        assert lock.exists() and p.poll() is None, p.stdout.read() if p.poll() is not None else ""
    finally:
        p.kill()
        p.wait()
        p.stdout.close()


def test_a_python_folder_from_before_the_window(tmp_path, monkeypatch):
    """git pull doesn't replace the python folder, so an older one has to be told about."""
    (tmp_path / "DLLs").mkdir()
    (tmp_path / "python.exe").write_bytes(b"")
    monkeypatch.setattr(launch, "BUNDLED_PYTHON", str(tmp_path / "python.exe"))
    assert launch.window_python() == sys.executable
    monkeypatch.setattr(launch.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(launch.NoPython, match="Replace that folder"):
        launch.window_python()
    (tmp_path / "DLLs" / "_tkinter.pyd").write_bytes(b"")
    assert launch.window_python() == str(tmp_path / "python.exe")
