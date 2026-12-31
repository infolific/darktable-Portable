"""Rendering on the graphics card, and doing without it when it can't be trusted. No darktable needed."""
import csv
import importlib
import importlib.util
import io
import os
import sys

import numpy as np
import pytest

PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
import darktable  # noqa: E402

spec = importlib.util.spec_from_file_location("launching_script_for_gpu", os.path.join(PROCESS, "match-dng-to-jpg.py"))
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)

CARD = "[opencl_init]\t\t0\t'AMD Accelerated Parallel Processing gfx1100'\n"


@pytest.mark.parametrize("text, name", [(CARD + "[opencl_init] FINALLY: opencl PREFERENCE=YES is AVAILABLE and ENABLED\n",
                                         "AMD Accelerated Parallel Processing gfx1100"),
                                        ("[opencl_init] FINALLY: opencl PREFERENCE=YES is NOT AVAILABLE and NOT ENABLED\n", ""),
                                        ("something else\n", "a graphics card")])      # not sure, so it has to be tested
def test_name_of_the_card(tmp_path, text, name):
    log = tmp_path / "gpu.log"
    log.write_bytes(("[opencl_init] FINALLY: opencl PREFERENCE=YES is NOT AVAILABLE and NOT ENABLED\n" + text).encode())
    assert darktable.gpu_name(str(log), log.stat().st_size - len(text.encode())) == name


@pytest.mark.parametrize("gpu", [False, True])
def test_darktable_uses_the_card_only_when_asked(tmp_path, monkeypatch, gpu):
    given = []

    class Process:
        stdin = io.BytesIO()
        stdout = io.BytesIO(b'{"id": 1, "result": {}}\n')

        def __init__(self, cmd, **_):
            given.extend(cmd)
    monkeypatch.setattr(darktable.subprocess, "Popen", Process)
    kept = str(tmp_path / "kept")
    with open(tmp_path / "log", "wb") as log:
        darktable.Server("darktable-mcp", str(tmp_path / "w"), log, threads=3, gpu=kept if gpu else "")
    assert given[given.index("-t") + 1] == "3"
    assert ("--disable-opencl" in given) != gpu
    assert ("clplatform_amdacceleratedparallelprocessing=TRUE" in given) == gpu     # off in darktable unless asked
    assert (given[given.index("--cachedir") + 1] == kept) == gpu


class Server:
    """A darktable that isn't one. Renders are gray, and those of the card can be off."""
    card_off, broken = 0.0, False

    def __init__(self, exe, temp, log, write_xmp=None, threads=0, gpu=""):
        self.gpu_name = "a card" if gpu else ""
        self.p = type("P", (), {"poll": lambda s: None, "kill": lambda s: None, "wait": lambda s: None})()

    def close(self):
        pass


class Copies:
    def __init__(self, large, small, dng, folder, *_):
        self.large, self.small, self.times, self.dng = large, dng, 2, dng

    def close(self):
        pass


class Photo:
    def __init__(self, servers, *_):
        self.off = Server.card_off if servers[0].gpu_name else 0.0

    def render(self, stack, size):
        return np.full((8, 8, 3), 0.5 + self.off, np.float32)


@pytest.fixture
def app(tmp_path, monkeypatch):
    """The editor's App with one photo and a graphics card, but no darktable."""
    monkeypatch.setitem(sys.modules, "match-dng-to-jpg", launcher)     # pytest has another module of this name
    editor = importlib.import_module("editor")

    class Match:
        def __init__(self, copies, *_):
            self.copies, self.values, self.layers, self.sharpness = copies, {}, [], None
            self.score_before = self.score = {"average": 1.0, "brightness": 0, "green_red": 0, "blue_yellow": 0, "worst_5_percent": 2.0}
            self.similarity, self.zones = 1.0, {"midtones": {"brightness": 0, "colorfulness": 0, "share_percent": 1}}
            self.values = {"exposure": 1.0, "denoise": 0.0}

        def stack(self, v=None):
            return []

        def run(self):
            if Server.broken and self.copies.large[0].gpu_name:
                raise darktable.DarktableError("darktable-mcp stopped unexpectedly")

        def area_exposure(self):
            return {}
    monkeypatch.setattr(Server, "card_off", 0.0)
    monkeypatch.setattr(Server, "broken", False)
    monkeypatch.setattr(editor.darktable, "Server", Server)
    monkeypatch.setattr(editor.darktable, "Photo", Photo)
    monkeypatch.setattr(editor.copies, "Copies", Copies)
    monkeypatch.setattr(editor.matcher, "Match", Match)
    monkeypatch.setattr(editor.imaging, "load_jpg", lambda path: None)
    photos = tmp_path / "photos"
    photos.mkdir()
    for end in ("RAW-01.COVER.jpg", "RAW-02.ORIGINAL.dng"):
        (photos / f"PXL_1.{end}").write_bytes(b"")
    a = editor.App("darktable-mcp", str(tmp_path / "work"), 3, str(photos), gpu=True)
    a.scan()
    a.match_photo = lambda dng, jpg, match=a.match_photo: a.matches.append(match(dng, jpg)) or a.matches[-1]
    a.matches = []
    yield a
    a.close()


@pytest.fixture
def saves(monkeypatch):
    """What was saved, without a darktable to write it. A test can put exceptions in problems, one for each try."""
    editor = importlib.import_module("editor")
    out = type("Saves", (), {"done": [], "problems": []})()

    def write_sidecars(a, dng, m):
        if out.problems:
            raise out.problems.pop(0)
        out.done.append(dng)
        return [], 11
    monkeypatch.setattr(editor, "write_sidecars", write_sidecars)
    return out


def test_large_renders_use_the_card_and_small_ones_the_cpu(app, saves):
    assert app.run() == 0 and app.saved == len(saves.done) == 1
    assert app.gpu and app.gpu_tested
    assert [bool(s.gpu_name) for s in app.large] == [True] and [bool(s.gpu_name) for s in app.small] == [False] * 3
    assert [m.copies.large for m in app.matches] == [app.large]


@pytest.mark.parametrize("how", ["another picture", "a crash"])
def test_a_card_that_fails_is_given_up(app, saves, how, monkeypatch):
    monkeypatch.setattr(Server, *(("card_off", 0.05) if how == "another picture" else ("broken", True)))
    assert app.run() == 0 and app.saved == 1
    assert not app.gpu and not app.large[0].gpu_name
    assert [m.copies.large for m in app.matches] == [app.large]      # matched on the CPU instead


def test_the_report_tells_the_card_and_the_estimate_learns(app, saves, monkeypatch):
    lines = lambda: [x["Graphics card"] for x in app.report_file.read()]
    app.run()
    assert lines() == ["a card"] and app.estimate.card and len(app.estimate.pace) == 1
    app.scan()
    app.queue *= 2
    monkeypatch.setattr(Server, "broken", True)
    app.run_time = "2099-01-01 00:00:00"
    app.scan = lambda: None
    app.run()
    assert lines() == ["a card", "Not usable"]
    assert not app.estimate.card and len(app.estimate.pace) == 1      # not the photo that was made twice


def test_an_edit_that_looks_different_on_the_cpu_is_matched_again(app, saves):
    not_the_same = sys.modules["editor"].NotTheSame("the saved edit didn't look the same")
    saves.problems = [not_the_same]
    assert app.run() == 0 and (app.saved, app.failed) == (1, 0)
    assert not app.gpu and [bool(m.copies.large[0].gpu_name) for m in app.matches] == [True, False]
    saves.problems = [not_the_same]
    assert app.run() == 1 and app.failed == 1 and len(app.matches) == 3       # now it isn't the card's fault


def test_another_picture_is_skipped(app, saves, monkeypatch):
    monkeypatch.setattr(sys.modules["editor"].matcher.Match, "run", lambda m: setattr(m, "similarity", 0.3))
    assert app.run() == 0 and (app.saved, app.skipped, saves.done) == (0, 1, [])


def test_report_tells_the_seconds_each_photo_took(app, saves, monkeypatch):
    """Matching and saving, both times when the photo is matched again."""
    editor, clock = sys.modules["editor"], [0.0]
    monkeypatch.setattr(editor.time, "monotonic", lambda: clock[0])

    def takes(seconds):
        clock[0] += seconds
    monkeypatch.setattr(editor.matcher.Match, "run", lambda m: takes(100))

    write = editor.write_sidecars
    monkeypatch.setattr(editor, "write_sidecars", lambda *a: takes(20) or write(*a))
    saves.problems = [editor.NotTheSame("the saved edit didn't look the same")]
    old = app.report_file.path                     # a report from before there was such a column
    with open(old, "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows([["Run", "Folder", "Photo", "Note"], ["1", "f", "old.dng", "mine"]])
    app.run()
    with open(old, encoding="utf-8-sig", newline="") as fh:
        lines = list(csv.DictReader(fh))
    assert [(x["Photo"], x["Result"], x["Seconds"], x["Note"]) for x in lines] == [
        ("old.dng", "", "", "mine"), ("PXL_1.RAW-02.ORIGINAL.dng", "Saved", "240", "")]


@pytest.mark.parametrize("use_gpu, expected", [("", True), ("TRUE", True), ("FALSE", False)])
def test_the_card_is_used_unless_told_not_to(use_gpu, expected, monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "match-dng-to-jpg", launcher)
    editor = importlib.import_module("editor")
    args = launcher.make_parser().parse_args(["--use-gpu", use_gpu])
    paths = {"--darktable-mcp-file-path": __file__, "--photo-folder-path": str(tmp_path)}
    command = launcher.editor_command(paths, str(tmp_path), args)
    monkeypatch.setattr(sys, "argv", command[command.index("-X") + 2:])
    made = {}

    class App:
        def __init__(self, *a, **k):
            made.update(k, workers=a[2])

        def run(self):
            return 0

        def close(self):
            pass
    monkeypatch.setattr(editor, "App", App)
    with pytest.raises(SystemExit) as end:
        editor.main()
    assert end.value.code == 0 and made["gpu"] is expected and made["workers"] == editor.WORKERS
