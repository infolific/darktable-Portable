"""Matches Pixel DNGs to their JPGs with darktable and saves the edits. match-dng-to-jpg.py starts it, with a Python that has
NumPy and Pillow."""
import concurrent.futures as cf
import glob
import importlib
import os
import shutil
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "common")]
import compare  # noqa: E402
import copies  # noqa: E402
import darktable  # noqa: E402
import estimate  # noqa: E402
import imaging  # noqa: E402
import looks  # noqa: E402
import matcher  # noqa: E402
import selection  # noqa: E402
import session  # noqa: E402
import sidecar  # noqa: E402
from app_base import (ArgumentParser, EXIT_FAILED, EXIT_OK, note, number, say, setup_working_folder,  # noqa: E402
                      tolerant_output, yes_no)
from estimate import CARD, FOLDER, LOOK, PHOTO, RESOLUTION, RESULT, RUN, SAVED, SECONDS  # noqa: E402
from launch import checked_paths  # noqa: E402
from permission import ask_person  # noqa: E402
from report import Report  # noqa: E402

launcher = importlib.import_module("match-dng-to-jpg")   # an import statement can't name it: it has hyphens
APP_NAME = launcher.APP_NAME

ANSWER_WITHIN = 140         # seconds the Yes/No window waits, since a scheduled run may have nobody to answer it
CORES = os.cpu_count() or 1
WORKERS = min(8, CORES)     # small renders made at the same time. Each darktable needs about 0.15 GB of memory


# the report's columns, with those in estimate.py
TAKEN, CHECK, LIGHTEN, DARKEN = "Taken", "Check this one", "Areas to lighten", "Areas to darken"
BEFORE, FINAL = "Difference before", "Difference, final"
WORST, BRIGHTNESS, SHADOWS, MIDTONES, HIGHLIGHTS = ("Difference, worst 5%", "Brightness", "Shadows brightness", "Midtones brightness",
                                                    "Highlights brightness")
GREEN_RED, BLUE_YELLOW, COLORFUL = "Green to red", "Blue to yellow", "Colorfulness"
FRAMING, SHARPNESS, ISO, EXPOSURE, DENOISE = "Framing", "Fine sharpness %", "ISO", "Exposure set", "Denoise set"
MASKED, NAME, NOTE = "Masked areas", "Edit name", "Note"
COLUMNS = (RUN, PHOTO, FOLDER, TAKEN, RESULT, CHECK, LIGHTEN, DARKEN, BEFORE, FINAL, WORST, BRIGHTNESS, SHADOWS, MIDTONES, HIGHLIGHTS,
           GREEN_RED, BLUE_YELLOW, COLORFUL, FRAMING, SHARPNESS, ISO, EXPOSURE, DENOISE, MASKED, LOOK, RESOLUTION, CARD, SECONDS,
           NAME, NOTE)
ACCEPTABLE = 5       # an average difference above this is worth a look
SAME = 0.5           # up to this average difference, two renders are the same picture
SAME_SCENE = 0.5     # a framing similarity below this probably means two different pictures


class App:
    def __init__(self, exe, data, workers, folder, look=(), gpu=False, compare_looks=(), window=None, **choices):
        """workers is how many small renders are made at the same time. look holds the names of the looks to add to every match.
        compare_looks holds lists of such names: each photo then also gets a version with each. gpu says whether to use the graphics card for the large renders. choices are Selection's: recursive, redo, start, end,
        limit, replace and files. window is the Session of a window that started this run and chose its photos."""
        self.look, self.compare_looks = list(look), [list(names) for names in compare_looks]
        self.gpu, self.gpu_tested = gpu, False
        self.card = ""          # the graphics card's name, once darktable uses it
        self.no_card = estimate.NOT_USABLE if gpu else estimate.NOT_USED      # what the report says without one
        self.folder, self.choices, self.window = folder, choices, window
        self.exe, self.data, self.workers = exe, data, workers
        os.makedirs(data, exist_ok=True)
        sessions = os.path.join(data, "tmp")
        os.makedirs(sessions, exist_ok=True)
        for old in glob.glob(os.path.join(glob.escape(sessions), "session-*")):   # left by a run that was killed
            shutil.rmtree(old, ignore_errors=True)
        self.temp = tempfile.mkdtemp(prefix="session-", dir=sessions)
        self.dtlog = open(os.path.join(data, "darktable.log"), "wb")
        self.logfile = open(os.path.join(data, "log.txt"), "a", encoding="utf-8")
        self.ledger = sidecar.Ledger(os.path.join(data, "edited-by-this-tool.json"))
        self.large, self.small = [], []
        self.queue, self.blocked, self.allowed = [], [], {}
        self.started = None     # when the work on the current photo began
        self.getting_ready = 0  # seconds of it that went into starting darktable and testing the graphics card
        self.estimate = None    # how long the photos of this run take
        self.saved = self.skipped = self.failed = 0

    def log(self, s):
        self.logfile.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
        self.logfile.flush()

    def tell(self, event, **facts):
        """Tell the window that started this run, if one did, how far it is."""
        if self.window:
            say(session.line(event, **facts))

    def get_servers(self):
        """(one darktable for large renders, several for small ones), started when they aren't running. The two kinds take
        turns, so each can have the whole computer."""
        if any(s.p.poll() is not None for s in self.large + self.small):
            self.stop_servers()
        if not self.large:
            self.tell("step", what="Starting darktable")
            folder = tempfile.mkdtemp(prefix="servers-", dir=self.temp)
            if self.gpu:
                self.large = [self.gpu_server(folder)]
            with cf.ThreadPoolExecutor(self.workers) as ex:
                self.small = list(ex.map(lambda i: darktable.Server(self.exe, os.path.join(folder, str(i)), self.dtlog,
                                                                    threads=max(1, CORES // self.workers)), range(self.workers)))
            if not self.large:
                self.large = [darktable.Server(self.exe, os.path.join(folder, "large"), self.dtlog)]
        return self.large, self.small

    def gpu_server(self, folder):
        """A darktable that uses the graphics card, or the CPU when it can't."""
        kept = os.path.join(self.data, "graphics-card")
        if not os.path.isdir(kept):
            note("Preparing the graphics card. This takes a minute or two, the first time only.")
        with open(os.path.join(self.data, "darktable-gpu.log"), "wb") as log:
            server = darktable.Server(self.exe, os.path.join(folder, "gpu"), log, gpu=kept)
        self.gpu, self.card = bool(server.gpu_name), server.gpu_name
        text = f"Large renders use {server.gpu_name}." if self.gpu else "darktable found no graphics card it can use, so the CPU does everything."
        self.log(text)
        note(text)
        return server

    def stop_servers(self):
        for s in self.large + self.small:
            s.close()
        self.large, self.small = [], []

    def without_gpu(self, why):
        """Go on with the CPU alone for the rest of this run."""
        text = f"Going on without the graphics card: {why}"
        self.log(text)
        note(text)
        self.gpu = False
        self.stop_servers()

    def test_gpu(self, m):
        """Whether the graphics card gives the same picture as the CPU, with every module Match uses."""
        path = m.copies.small if m.copies.times > 1 else m.copies.dng
        stack = m.stack({k: matcher.within(k, v + matcher.P[k][3]) for k, v in m.values.items()})
        card, cpu = (darktable.Photo(servers, path, matcher.ALLOWED).render(stack, 1000) for servers in (self.large, self.small[:1]))
        off = imaging.difference(card, cpu)
        self.log(f"graphics card and CPU differ by {off['average']} on average, {off['worst_5_percent']} in the worst 5%")
        self.gpu_tested = off["average"] <= SAME
        return self.gpu_tested

    def writer(self):
        """A darktable that writes sidecars, for darktable.write_edit."""
        return darktable.Server(self.exe, os.path.join(self.temp, f"save{time.time_ns()}"), self.dtlog, write_xmp="after edit")

    # ---- folder
    def scan(self):
        """Queue the folder's photos that need no permission, and list those that do in blocked."""
        if self.window:
            self.choices["files"], self.may_replace = self.window.read()
        sel = selection.Selection(self.folder, self.ledger, **self.choices)
        self.queue = [(dng, jpg) for dng, jpg, _ in sel.ready]
        self.blocked, self.allowed = list(sel.permission), {}
        self.run_time = time.strftime("%Y-%m-%d %H:%M:%S")
        self.report_file = Report(estimate.report_path(self.data, APP_NAME), COLUMNS, (RUN, FOLDER, PHOTO), self.log)
        if sel.replace:
            self.allow_blocked()

    def looks_text(self):
        """The looks of a saved photo, for the report."""
        if self.compare_looks:
            return estimate.VERSIONS + ", ".join([compare.PLAIN] + [compare.title(names) for names in self.compare_looks])
        return ", ".join(self.look)

    def note_result(self, dng, result, m=None, note="", name=""):
        """Add what happened to a photo to the report."""
        seconds = "" if self.started is None else round(time.monotonic() - self.started)
        if m and result != "Failed" and self.estimate and self.estimate.card == self.gpu:     # else the card was given up halfway
            self.estimate.took(dng, seconds - self.getting_ready)
        taken, iso = selection.exif(dng)
        cells = {RUN: self.run_time, PHOTO: os.path.basename(dng), FOLDER: os.path.dirname(dng), TAKEN: taken, ISO: iso, RESULT: result, NOTE: note,
                 NAME: name, SECONDS: seconds, RESOLUTION: estimate.resolution_text(dng), CARD: self.card if self.gpu else self.no_card}
        if m:
            why = []
            if m.score["average"] > ACCEPTABLE:
                why.append("the colors differ")
            if m.similarity < SAME_SCENE:
                why.append("the framing doesn't line up")
            zone = lambda z: m.zones.get(z, {}).get("brightness", "")
            areas = m.area_exposure() if m.similarity >= SAME_SCENE else {}
            told = lambda sign: "; ".join(f"{a} {e:+.2f} EV" for a, e in areas.items() if e * sign > 0)
            colorful = sum(z["colorfulness"] * z["share_percent"] for z in m.zones.values()) / sum(z["share_percent"] for z in m.zones.values())
            cells.update({CHECK: "Yes: " + ", ".join(why) if why else "", LIGHTEN: told(1), DARKEN: told(-1),
                          BEFORE: m.score_before["average"], FINAL: m.score["average"], WORST: m.score["worst_5_percent"],
                          BRIGHTNESS: m.score["brightness"], SHADOWS: zone("shadows"), MIDTONES: zone("midtones"),
                          HIGHLIGHTS: zone("highlights"), GREEN_RED: m.score["green_red"], BLUE_YELLOW: m.score["blue_yellow"],
                          COLORFUL: round(colorful, 1), FRAMING: round(m.similarity, 2), SHARPNESS: m.sharpness or "",
                          EXPOSURE: round(m.values["exposure"], 2), DENOISE: round(m.values["denoise"], 2),
                          MASKED: sum(len(ellipses) for _, _, ellipses, _ in m.layers), LOOK: self.looks_text() if result == SAVED else ""})
        self.report_file.add(**cells)

    def ask_permission(self):
        """Ask the person whether the edits of the blocked photos may be replaced. Returns what came of it, as a sentence."""
        if self.window:     # it asked before it started this run
            n = self.allow_blocked(self.may_replace)
        elif ask_person(selection.permission_question([b[0] for b in self.blocked], self.folder), APP_NAME, ANSWER_WITHIN):
            n = self.allow_blocked()
        else:
            n = 0
        left = len(self.blocked)
        for dng, _, why in self.blocked:
            self.note_result(dng, "Left alone: edited before", note=why)
            self.tell("done", dng=dng, result="Left alone", text=why)
        self.blocked = []
        return " ".join(([f"Permission given: {n} photos were added."] if n else [])
                        + ([f"No permission: {left} photos stay untouched."] if left else []))

    def allow_blocked(self, only=None):
        """Queue the photos that need permission, for the edits they have now. Only for a person's yes: in the window, or
        as --replace-existing-edits. only: the DNGs that the yes was for, None for all. Returns how many."""
        yes = [b for b in self.blocked if only is None or b[0] in only]
        for dng, jpg, _ in yes:
            self.allowed[dng] = self.fingerprint(dng)
            self.queue.append((dng, jpg))
        self.blocked = [b for b in self.blocked if b not in yes]
        return len(yes)

    @staticmethod
    def fingerprint(dng):
        try:
            with open(sidecar.path_for(dng), "rb") as f:
                return f.read()
        except FileNotFoundError:
            return b""

    def permitted(self, dng):
        kind, why = sidecar.classify(dng, self.ledger)
        if kind in ("none", "tool", "default"):
            return True, why
        return (dng in self.allowed and self.allowed[dng] == self.fingerprint(dng)), why

    # ---- matching and saving
    def match(self, dng, jpg):
        """The finished match, its copies still open."""
        t = time.monotonic()
        servers = self.get_servers()
        self.getting_ready += time.monotonic() - t
        c = copies.Copies(*servers, dng, tempfile.mkdtemp(prefix="photo-", dir=self.temp), matcher.ALLOWED, self.writer, self.log)
        try:
            m = matcher.Match(c, imaging.load_jpg(jpg))
            m.step = lambda what: self.tell("step", what=what)
            if self.gpu and not self.gpu_tested:
                t = time.monotonic()
                same = self.test_gpu(m)
                self.getting_ready += time.monotonic() - t
                if not same:
                    raise darktable.DarktableError("it doesn't give the same picture as the CPU")
            m.run()
        except BaseException:
            c.close()
            raise
        return m

    def match_photo(self, dng, jpg):
        """The finished match, made on the CPU when the graphics card fails."""
        t = time.time()
        try:
            m = self.match(dng, jpg)
        except darktable.DarktableError as e:
            if not self.gpu:
                raise
            self.without_gpu(str(e))
            m = self.match(dng, jpg)
        self.log(f"matched {dng}: difference {m.score_before['average']} -> {m.score['average']}, fine sharpness {m.sharpness}% of the JPG, "
                 f"{sum(len(e) for _, _, e, _ in m.layers)} masked areas, in {time.time() - t:.0f}s")
        return m

    def check_permitted(self, dng, when):
        """Skip a photo whose sidecar was changed by someone else in the meantime."""
        ok, why = self.permitted(dng)
        if not ok:
            raise Skip(f"the XMP file changed {when} ({why})")

    def save(self, dng, m):
        """Save the match beside its DNG, and record that this tool made it. Returns the edit's name."""
        if m.similarity < SAME_SCENE:       # and nobody looks at the pictures to tell
            raise Skip("the framing doesn't line up with the JPG")
        self.check_permitted(dng, "while this was running")
        edits, defaults = write_sidecars(self, dng, m)
        for e in edits:
            self.ledger.add(sidecar.ET.parse(e.path).getroot(), dng, m.score["average"], e.name if self.compare_looks else "")
        name = ", ".join(e.name for e in edits)
        self.log(f"saved {sidecar.path_for(dng)} as \"{name}\"; history steps 1-{defaults} are darktable's defaults; "
                 f"{time.monotonic() - self.started:.0f}s in all")
        return name

    def edit(self, dng, jpg):
        """Match a photo and save it. Returns what happened, as text."""
        self.started = m = None
        self.getting_ready = 0
        try:
            self.check_permitted(dng, "since the folder was scanned")
            self.started = time.monotonic()
            m = self.match_photo(dng, jpg)
            self.tell("step", what="Saving")
            try:
                name = self.save(dng, m)
            except NotTheSame as e:
                if not self.gpu:
                    raise
                self.without_gpu(str(e))
                m.copies.close()
                m = None
                m = self.match_photo(dng, jpg)
                name = self.save(dng, m)
        except Skip as e:
            self.skipped += 1
            self.note_result(dng, "Skipped", m, str(e))
            return f"skipped, {e}"
        except Exception as e:
            self.log(f"failed {dng}: {traceback.format_exc()}")
            self.failed += 1
            self.note_result(dng, "Failed", m, f"not saved: {e}" if m else str(e))
            return f"not saved, {e}" if m else f"could not be matched: {e}"
        finally:
            if m:
                m.copies.close()
        self.saved += 1
        self.note_result(dng, SAVED, m, name=name)
        weak = "  <- check this one" if m.score["average"] > ACCEPTABLE else ""
        more = f" and {len(self.compare_looks)} more versions" if self.compare_looks else ""
        return (f"saved {os.path.basename(sidecar.path_for(dng))}{more}, difference {m.score_before['average']} -> "
                f"{m.score['average']}{weak}")

    def new_estimate(self, photos, card=None):
        """Estimate how long these photos take, from the report as it is now. card says whether the graphics card is used,
        None before that is known."""
        past = estimate.history(self.report_file.read())
        self.estimate = estimate.Estimate(past, photos, len(self.compare_looks), estimate.expects_card(past, self.gpu) if card is None else card)

    def tell_time_left(self, number, photos):
        """Say how long the photos that are left take, before the one with this number."""
        if self.estimate.card != self.gpu:      # it turned out otherwise, or the card was given up
            self.new_estimate(photos, self.gpu)
        left = self.estimate.seconds(photos)
        note(f"Photo {number} of {len(self.queue)}, {estimate.duration(left)} left, done {estimate.finish(left)}")

    def run(self):
        """Match and save every photo in the selection, saying how each went. Returns the exit code: 1 when a photo failed."""
        self.scan()
        if self.blocked:
            if not self.window:
                note(f"{len(self.blocked)} photos have edits made by someone or something else. Answer the Yes/No window (no answer means No).")
            note(self.ask_permission())
        photos = [dng for dng, _ in self.queue]
        self.new_estimate(photos)
        if photos:
            note(f"{self.estimate.text()}, done {estimate.finish(self.estimate.seconds())}")
        for i, (dng, jpg) in enumerate(self.queue, 1):
            if self.window and self.window.asked_to_stop():
                note(f"Stopped. {estimate.count(len(photos) - i + 1)} left for another run.")
                break
            if i > 1:
                self.tell_time_left(i, photos[i - 1:])
            self.tell("photo", dng=dng, number=i, of=len(photos), seconds=self.estimate.seconds(photos[i - 1:]),
                      this=self.estimate.seconds([dng]))
            before = self.saved, self.skipped
            result = self.edit(dng, jpg)
            say(f"{i} of {len(self.queue)}  {selection.shown(dng, self.folder)}: {result}")
            self.tell("done", dng=dng, text=result,
                      result=SAVED if self.saved > before[0] else "Skipped" if self.skipped > before[1] else "Failed")
        say(f"Saved {self.saved}, skipped or failed {self.skipped + self.failed}.")
        if self.report_file.saved_to:
            note(f"Report: {self.report_file.saved_to}")
            if self.report_file.saved_to != self.report_file.path:
                note("The usual report couldn't be written, probably because it is open in Excel. The next run adds these lines to it.")
        return EXIT_FAILED if self.failed else EXIT_OK

    def close(self):
        for s in self.large + self.small:
            s.p.kill()
        for s in self.large + self.small:
            s.p.wait()
        self.dtlog.close()
        for _ in range(10):
            shutil.rmtree(self.temp, ignore_errors=True)
            if not os.path.exists(self.temp):
                break
            time.sleep(0.3)


class Skip(Exception):
    """A photo that is left as it is, and why."""


class NotTheSame(RuntimeError):
    """The saved edit doesn't look like the match when it is read back."""


class Edit:
    """An edit to save: its name in darktable, its slider values and the picture they should give. path is its sidecar, data
    what goes into it, and copy a copy of the photo with the same sidecar beside it."""

    def __init__(self, name, values, image):
        self.name, self.values, self.image = name, values, image
        self.path, self.data, self.copy = "", b"", ""


def planned_edits(app, m):
    """The edits to save for a match: one, or with looks to compare the plain match and one for each."""
    def with_look(name, names):
        values = looks.apply(m, names) if names else m.values
        return Edit(name, values, m.whole(values) if names else m.image)
    if not app.compare_looks:
        return [with_look(f"Match Edits {time.strftime('%Y-%m-%d %H:%M')}", app.look)]
    return [with_look(compare.PLAIN, [])] + [with_look(compare.title(names), names) for names in app.compare_looks]


def write_sidecars(app, dng, m):
    """Save the first of the planned edits as the photo's main sidecar and the others as further versions of it. darktable writes them;
    only the darktable part is then put into the existing main sidecar, and every version starts with the other data in it.
    Versions from an earlier comparison are replaced, unless a person changed or marked them. Either all is saved, or
    everything is as it was. Returns (the edits, how many history steps are darktable's defaults)."""
    edits = planned_edits(app, m)
    main, original = sidecar.path_for(dng), app.fingerprint(dng)
    old = [v for v in sidecar.versions(dng, app.ledger) if v.number and v.entry and not compare.marked(v)] if app.compare_looks else []
    numbers = sidecar.free_numbers(dng, [v.number for v in old])
    for e in edits:
        e.path = sidecar.version_path(dng, next(numbers)) if e is not edits[0] else main
    folder = tempfile.mkdtemp(prefix="save-", dir=app.temp)
    try:
        fresh = []
        for i, e in enumerate(edits):
            # written beside a copy, so that nothing of an older edit gets into it, such as its masks
            os.mkdir(os.path.join(folder, str(i)))
            copy = os.path.join(folder, str(i), os.path.basename(dng))
            if i:
                same_file(edits[0].copy, copy)
            else:
                shutil.copyfile(dng, copy)
            defaults = darktable.write_edit(app.writer(), copy, m.stack(e.values), matcher.ALLOWED, m.layers)
            with open(sidecar.path_for(copy), "rb") as f:
                fresh.append(f.read())
            data = sidecar.merge(original or fresh[0], fresh[i], e.name)
            sidecar.write_atomic(sidecar.path_for(copy), data)
            e.data, e.copy = data, copy
        before = {main: original, **{v.path: v.data for v in old}}
        for path in before:
            sidecar.backup(path, os.path.join(app.data, "xmp-backups"))
        try:
            for e in edits:
                sidecar.write_atomic(e.path, e.data)
            check_saved(app, dng, edits)
        except BaseException:
            for path in {**before, **{e.path: b"" for e in edits if e.path not in before}}:
                if before.get(path):
                    sidecar.write_atomic(path, before[path])
                elif os.path.exists(path):
                    os.remove(path)
            raise
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    for v in old:
        if v.path not in [e.path for e in edits]:
            sidecar.remove(v.path)
    return edits, defaults


def same_file(path, other):
    """Make other the same file as path, or a copy where the disk can't do that."""
    try:
        os.link(path, other)
    except OSError:
        shutil.copyfile(path, other)


def check_saved(app, dng, edits):
    """Prove that darktable reads each saved sidecar back as the same picture, always on the CPU. Further versions are read
    beside their copy of the photo, as darktable-mcp can't tell a photo's versions apart."""
    check = darktable.Server(app.exe, os.path.join(app.temp, f"check{time.time_ns()}"), app.dtlog)
    try:
        for e in edits:
            size = max(e.image.shape[:2])
            i = check.tool("import_images", paths=[dng if e is edits[0] else e.copy])["images"][0]["imgid"]
            png = check.tool("render", input={"imgid": i}, width=size, height=size)
            got = imaging.arr(imaging.Image.open(imaging.io.BytesIO(png)).convert("RGB"))
            if got.shape != e.image.shape or imaging.difference(got, e.image)["average"] > SAME:
                raise NotTheSame("the saved edit didn't look the same when darktable read it back")
    finally:
        check.close()


def make_parser():
    """The options the launching script passes on (see match-dng-to-jpg.py, where each is described)."""
    parser = ArgumentParser(APP_NAME, description="The part of Match DNG to JPG that edits. Run match-dng-to-jpg.py instead.",
                            epilog=launcher.brand_line())
    parser.add_argument("--working-folder-path", metavar="FOLDER", help="settings, backups, logs and temporary files")
    parser.add_argument("--darktable-mcp-file-path", metavar="FILE", help="darktable-mcp.exe")
    parser.add_argument("--photo-folder-path", metavar="FOLDER", help="the folder with the DNGs and JPGs")
    parser.add_argument("--dng-file-paths", metavar="FILES", type=selection.dng_list, help="only these DNGs, with commas between them")
    parser.add_argument("--session-folder-path", metavar="FOLDER",
                        help="where the window that starts this run puts the photos it chose, instead of the choices of photos here")
    parser.add_argument("--include-subfolders", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="also match the photos in its subfolders")
    parser.add_argument("--redo-matched", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="also redo photos this process matched before")
    parser.add_argument("--replace-existing-edits", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="TRUE: replace other edits without asking")
    parser.add_argument("--start-date", metavar="DATE", type=selection.iso_date, help="no photos taken before it")
    parser.add_argument("--end-date", metavar="DATE", type=selection.iso_date, help="no photos taken after it")
    parser.add_argument("--maximum-photos", metavar="COUNT", type=number(1, 1000000, int), help="edit at most this many")
    parser.add_argument("--light", choices=("as the JPG", "bright", "open shadows", "moody"), default="as the JPG", help="a look to add")
    parser.add_argument("--color", choices=("as the JPG", "vivid", "warm", "cool"), default="as the JPG", help="a look to add")
    parser.add_argument("--detail", choices=("as the JPG", "crisp", "soft"), default="as the JPG", help="a look to add")
    parser.add_argument("--compare-looks", metavar="LOOKS", type=compare.looks_list, help="looks to make a version with each")
    parser.add_argument("--use-gpu", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="FALSE: leave the graphics card alone")
    return parser


def main():
    """Edit the photos the options choose."""
    tolerant_output()
    parser = make_parser()
    args = parser.parse_args()
    needed = launcher.needed_paths(args, launcher.NEEDED_TO_EDIT)
    window = session.Session(os.path.abspath(args.session_folder_path)) if args.session_folder_path else None
    if window and not args.photo_folder_path:
        needed.pop("--photo-folder-path", None)      # the window gives the photos' full paths
    paths = checked_paths(parser, args, needed)
    app = App(paths["--darktable-mcp-file-path"], setup_working_folder(paths["--working-folder-path"]), WORKERS,
              paths.get("--photo-folder-path", ""), launcher.chosen_looks(args),
              gpu=args.use_gpu is not False, compare_looks=compare.parse(args.compare_looks) if args.compare_looks else (), window=window,
              recursive=args.include_subfolders, redo=args.redo_matched, start=args.start_date, end=args.end_date,
              limit=args.maximum_photos or 0, replace=args.replace_existing_edits, files=args.dng_file_paths)
    try:
        sys.exit(app.run())
    finally:
        app.close()


if __name__ == "__main__":
    main()
