"""Matches photos from the window, with a real darktable-mcp. Usage: check_window.py <darktable-mcp> <photos> <pictures folder>"""
import csv
import glob
import importlib.util
import os
import sys
import tempfile
import time

H = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(H), os.path.join(os.path.dirname(H), "..", "common"), H]
import mkdng  # noqa: E402
from PIL import Image, ImageGrab  # noqa: E402

spec = importlib.util.spec_from_file_location("match-dng-to-jpg", os.path.join(os.path.dirname(H), "match-dng-to-jpg.py"))
launcher = importlib.util.module_from_spec(spec)
sys.modules["match-dng-to-jpg"] = launcher
spec.loader.exec_module(launcher)
import window  # noqa: E402

exe, src, pictures = sys.argv[1:4]
T = tempfile.mkdtemp(prefix="window \u00e9 ")
F, W = os.path.join(T, "photos"), os.path.join(T, "work & data")
for folder in (F, W, pictures):
    os.makedirs(folder, exist_ok=True)
for n, picture in enumerate(("coffee.png", "chelsea.png", "astronaut.png"), 1):
    mkdng.make(os.path.join(src, picture), os.path.join(F, f"PXL_{n}.RAW-02.ORIGINAL.dng"), size=(800, 600))
    Image.open(os.path.join(src, picture)).convert("RGB").resize((800, 600)).save(os.path.join(F, f"PXL_{n}.RAW-01.COVER.jpg"))

window.make_dpi_aware()
app = window.App(launcher.make_parser().parse_args(["--gui", "TRUE", "--working-folder-path", W, "--photo-folder-path", F,
                                                   "--darktable-mcp-file-path", exe]), window.Settings(W, window.SETTINGS_FILE))
app.report_callback_exception = lambda kind, exc, trace: (_ for _ in ()).throw(exc)


def wait(until, seconds=600):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, app.output.get("1.0", "end")
        app.update()
        time.sleep(0.01)
    app.update()


def shoot(name):
    app.lift()
    app.update()
    ImageGrab.grab().save(os.path.join(pictures, name + ".png"))


def saved():
    return sorted(os.path.basename(p)[4] for p in glob.glob(os.path.join(glob.escape(F), "*.xmp")))


quiet = lambda: not (app._refresh_job or app._estimate_job or app.background.busy() or app.run)
wait(quiet)
wait(lambda: all(r.picture for r in app.photos.rows.values()))
rows = {os.path.basename(r.dng)[4]: r for r in app.photos.rows.values()}
print("scale:", app.px(100), "size:", app.winfo_width(), app.winfo_height(), app.summary.cget("text"), "|", app.time_label.cget("text"))
assert len(app.chosen()) == 3
app.check([rows["2"]], False)
app.start()
wait(lambda: app.run.step == "Matching brightness and colors")
shoot("window-matching")
app.stop()      # the first photo is finished, and the third not started
wait(lambda: not app.run)
wait(quiet)
print(app.output.get("1.0", "end"), app.status.cget("text"))
assert saved() == ["1"] and "Saved 1" in app.status.cget("text") and "not started 1" in app.status.cget("text")
app.start()
wait(lambda: app.run)
wait(lambda: not app.run)
wait(quiet)
print(app.output.get("1.0", "end"), app.status.cget("text"))
assert saved() == ["1", "3"], saved()
with open(os.path.join(W, "Match DNG to JPG report.csv"), encoding="utf-8-sig", newline="") as fh:
    assert [(r["Photo"][4], r["Result"]) for r in csv.DictReader(fh)] == [("1", "Saved"), ("3", "Saved")]
app.tab.set("report")
app._tab_changed()
wait(quiet)
assert len(app.report.tree.get_children()) == 2
shoot("window-report")
app._on_close()
assert os.path.isfile(os.path.join(W, "match-dng-to-jpg.ini")) and not os.listdir(os.path.join(W, "tmp"))
print("WINDOW PASS")
