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
    """The server's App with one photo and a graphics card, but no darktable."""
    monkeypatch.setitem(sys.modules, "match-dng-to-jpg", launcher)     # pytest has another module of this name
    server = importlib.import_module("server")

    class Match:
        def __init__(self, copies, *_):
            self.copies, self.values, self.layers, self.sharpness = copies, {}, [], None
            self.score_before = self.score = {"average": 1.0, "brightness": 0, "green_red": 0, "blue_yellow": 0, "worst_5_percent": 2.0}
            self.similarity, self.automatic, self.changes, self.zones = 1.0, None, 0, {"midtones": {"brightness": 0, "colorfulness": 0, "share_percent": 1}}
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
    monkeypatch.setattr(server.darktable, "Server", Server)
    monkeypatch.setattr(server.darktable, "Photo", Photo)
    monkeypatch.setattr(server.copies, "Copies", Copies)
    monkeypatch.setattr(server.matcher, "Match", Match)
    monkeypatch.setattr(server.imaging, "load_jpg", lambda path: None)
    monkeypatch.setattr(server.App, "report", lambda self, m: {})
    photos = tmp_path / "photos"
    photos.mkdir()
    for end in ("RAW-01.COVER.jpg", "RAW-02.ORIGINAL.dng"):
        (photos / f"PXL_1.{end}").write_bytes(b"")
    a = server.App("darktable-mcp", str(tmp_path / "work"), 3, str(photos), gpu=True)
    a.start_folder()
    yield a
    a.close()


def test_large_renders_use_the_card_and_small_ones_the_cpu(app):
    app.next_photo()
    assert app.gpu and app.gpu_tested
    assert [bool(s.gpu_name) for s in app.large] == [True] and [bool(s.gpu_name) for s in app.small] == [False] * 3
    assert app.current()[1].copies.large == app.large


@pytest.mark.parametrize("how", ["another picture", "a crash"])
def test_a_card_that_fails_is_given_up(app, how, monkeypatch):
    monkeypatch.setattr(Server, *(("card_off", 0.05) if how == "another picture" else ("broken", True)))
    app.next_photo()
    assert not app.gpu and not app.large[0].gpu_name
    assert app.current()[1].copies.large == app.large      # matched on the CPU instead


def test_an_edit_that_looks_different_on_the_cpu_is_matched_again(app, monkeypatch):
    server = sys.modules["server"]

    def write_sidecar(a, dng, m):
        raise server.NotTheSame("the saved edit didn't look the same")
    monkeypatch.setattr(server, "write_sidecar", write_sidecar)
    app.next_photo()
    app.save_photo()
    assert not app.gpu and not app.queue_done(0) and not app.failed
    app.next_photo()
    assert app.pos == 0 and not app.current()[1].copies.large[0].gpu_name
    with pytest.raises(server.NotTheSame):       # now it isn't the card's fault
        app.save_photo()


def test_report_tells_the_seconds_each_photo_took(app, monkeypatch):
    """Matching and saving, both times when the photo is matched again, but not the wait in between."""
    server, clock, saves = sys.modules["server"], [0.0], []
    monkeypatch.setattr(server.time, "monotonic", lambda: clock[0])

    def takes(seconds):
        clock[0] += seconds
    monkeypatch.setattr(server.matcher.Match, "run", lambda m: takes(100))

    def write_sidecar(a, dng, m):
        takes(20)
        saves.append(dng)
        if len(saves) == 1:
            raise server.NotTheSame("the saved edit didn't look the same")
        return "Edits", 11
    monkeypatch.setattr(server, "write_sidecar", write_sidecar)
    monkeypatch.setattr(server.sidecar, "signature", lambda root: "")
    monkeypatch.setattr(server.sidecar.ET, "parse", lambda path: server.sidecar.ET.ElementTree())
    old = app.report_file.path                     # a report from before there was such a column
    with open(old, "w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows([["Run", "Folder", "Photo", "Note"], ["1", "f", "old.dng", "mine"]])
    for _ in range(2):
        app.next_photo()
        takes(1000)
        app.save_photo()
    with open(old, encoding="utf-8-sig", newline="") as fh:
        lines = list(csv.DictReader(fh))
    assert [(x["Photo"], x["Result"], x["Seconds"], x["Note"]) for x in lines] == [
        ("old.dng", "", "", "mine"), ("PXL_1.RAW-02.ORIGINAL.dng", "Saved", "240", "")]


@pytest.mark.parametrize("use_ai, use_gpu, expected", [("FALSE", "TRUE", True), ("FALSE", "FALSE", False), ("TRUE", "TRUE", False)])
def test_the_card_is_left_to_the_ai(use_ai, use_gpu, expected, monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "match-dng-to-jpg", launcher)
    server = importlib.import_module("server")
    args = launcher.make_parser().parse_args(["--use-ai", use_ai, "--use-gpu", use_gpu])
    paths = {"--darktable-mcp-file-path": __file__, "--photo-folder-path": str(tmp_path), "--model-file-path": "m.gguf"}
    command = launcher.server_command(paths, str(tmp_path), args)
    monkeypatch.setattr(sys, "argv", command[command.index("-X") + 2:])
    made = {}

    class App:
        def __init__(self, *a, **k):
            made.update(k, workers=a[2])

        def close(self):
            pass
    monkeypatch.setattr(server, "App", App)
    monkeypatch.setattr(server, "run_without_ai", lambda app: 0)
    monkeypatch.setattr(server, "serve", lambda *a: None)
    try:
        server.main()
    except SystemExit:
        pass
    assert made["gpu"] is expected and made["workers"] == server.WORKERS
