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
import copies  # noqa: E402
import darktable  # noqa: E402
import imaging  # noqa: E402
import looks  # noqa: E402
import matcher  # noqa: E402
import selection  # noqa: E402
import sidecar  # noqa: E402
from app_base import (ArgumentParser, EXIT_FAILED, EXIT_OK, note, number, say, setup_working_folder,  # noqa: E402
                      tolerant_output, yes_no)
from launch import checked_paths  # noqa: E402
from permission import ask_person  # noqa: E402
from report import Report  # noqa: E402

launcher = importlib.import_module("match-dng-to-jpg")   # an import statement can't name it: it has hyphens
APP_NAME = launcher.APP_NAME

ANSWER_WITHIN = 140         # seconds the Yes/No window waits, since a scheduled run may have nobody to answer it
CORES = os.cpu_count() or 1
WORKERS = min(8, CORES)     # small renders made at the same time. Each darktable needs about 0.15 GB of memory


# the report's columns
RUN, PHOTO, FOLDER, TAKEN, RESULT = "Run", "Photo", "Folder", "Taken", "Result"
CHECK, LIGHTEN, DARKEN = "Check this one", "Areas to lighten", "Areas to darken"
BEFORE, FINAL = "Difference before", "Difference, final"
WORST, BRIGHTNESS, SHADOWS, MIDTONES, HIGHLIGHTS = ("Difference, worst 5%", "Brightness", "Shadows brightness", "Midtones brightness",
                                                    "Highlights brightness")
GREEN_RED, BLUE_YELLOW, COLORFUL = "Green to red", "Blue to yellow", "Colorfulness"
FRAMING, SHARPNESS, ISO, EXPOSURE, DENOISE = "Framing", "Fine sharpness %", "ISO", "Exposure set", "Denoise set"
MASKED, LOOK, SECONDS = "Masked areas", "Look", "Seconds"
NAME, NOTE = "Edit name", "Note"
COLUMNS = (RUN, PHOTO, FOLDER, TAKEN, RESULT, CHECK, LIGHTEN, DARKEN, BEFORE, FINAL, WORST, BRIGHTNESS, SHADOWS, MIDTONES, HIGHLIGHTS,
           GREEN_RED, BLUE_YELLOW, COLORFUL, FRAMING, SHARPNESS, ISO, EXPOSURE, DENOISE, MASKED, LOOK, SECONDS, NAME, NOTE)
ACCEPTABLE = 5       # an average difference above this is worth a look
SAME = 0.5           # up to this average difference, two renders are the same picture
SAME_SCENE = 0.5     # a framing similarity below this probably means two different pictures


class App:
    def __init__(self, exe, data, workers, folder, look=(), gpu=False, **choices):
        """workers is how many small renders are made at the same time. look holds the names of the looks to add to every match.
        gpu says whether to use the graphics card for the large renders. choices are Selection's: recursive, redo, start, end,
        limit and replace."""
        self.look = list(look)
        self.gpu, self.gpu_tested = gpu, False
        self.folder, self.choices = folder, choices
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
        self.saved = self.skipped = self.failed = 0

    def log(self, s):
        self.logfile.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
        self.logfile.flush()

    def get_servers(self):
        """(one darktable for large renders, several for small ones), started when they aren't running. The two kinds take
        turns, so each can have the whole computer."""
        if any(s.p.poll() is not None for s in self.large + self.small):
            self.stop_servers()
        if not self.large:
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
        self.gpu = bool(server.gpu_name)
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
        sel = selection.Selection(self.folder, self.ledger, **self.choices)
        self.queue = [(dng, jpg) for dng, jpg, _ in sel.ready]
        self.blocked, self.allowed = list(sel.permission), {}
        self.run_time = time.strftime("%Y-%m-%d %H:%M:%S")
        self.report_file = Report(os.path.join(self.data, f"{APP_NAME} report.csv"), COLUMNS, (RUN, FOLDER, PHOTO), self.log)
        if sel.replace:
            self.allow_blocked()

    def note_result(self, dng, result, m=None, note="", name=""):
        """Add what happened to a photo to the report."""
        seconds = "" if self.started is None else round(time.monotonic() - self.started)
        taken, iso = selection.exif(dng)
        cells = {RUN: self.run_time, PHOTO: os.path.basename(dng), FOLDER: os.path.dirname(dng), TAKEN: taken, ISO: iso, RESULT: result, NOTE: note,
                 NAME: name, SECONDS: seconds}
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
                          MASKED: sum(len(ellipses) for _, _, ellipses, _ in m.layers), LOOK: ", ".join(self.look) if result == "Saved" else ""})
        self.report_file.add(**cells)

    def ask_permission(self):
        """Ask the person whether the edits of the blocked photos may be replaced. Returns what came of it, as a sentence."""
        shown = "\n".join("  " + os.path.relpath(b[0], self.folder) for b in self.blocked[:12])
        more = f"\n  and {len(self.blocked) - 12} more" if len(self.blocked) > 12 else ""
        ok = ask_person(f"These {len(self.blocked)} photos have darktable edits that weren't confirmed as made by this tool:\n\n{shown}{more}"
                        "\n\nReplace those edits with a fresh match to the JPG? The old XMP files are backed up first.\n\n"
                        "Yes = replace them.   No = leave these photos alone.", APP_NAME, ANSWER_WITHIN)
        if not ok:
            n = len(self.blocked)
            for dng, _, why in self.blocked:
                self.note_result(dng, "Left alone: edited before", note=why)
            self.blocked = []
            return f"No permission: {n} photos stay untouched."
        n = self.allow_blocked()
        return f"Permission given: {n} photos were added."

    def allow_blocked(self):
        """Queue the photos that need permission, for the edits they have now. Only for a person's yes: in the window, or
        as --replace-existing-edits. Returns how many."""
        for dng, jpg, _ in self.blocked:
            self.allowed[dng] = self.fingerprint(dng)
            self.queue.append((dng, jpg))
        n = len(self.blocked)
        self.blocked = []
        return n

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
        c = copies.Copies(*self.get_servers(), dng, tempfile.mkdtemp(prefix="photo-", dir=self.temp), matcher.ALLOWED, self.writer, self.log)
        try:
            m = matcher.Match(c, imaging.load_jpg(jpg))
            if self.gpu and not self.gpu_tested and not self.test_gpu(m):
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
        name, defaults = write_sidecar(self, dng, m)
        self.ledger.add(sidecar.signature(sidecar.ET.parse(sidecar.path_for(dng)).getroot()), dng, m.score["average"])
        self.log(f"saved {sidecar.path_for(dng)} as \"{name}\"; history steps 1-{defaults} are darktable's defaults; "
                 f"{time.monotonic() - self.started:.0f}s in all")
        return name

    def edit(self, dng, jpg):
        """Match a photo and save it. Returns what happened, as text."""
        self.started = m = None
        try:
            self.check_permitted(dng, "since the folder was scanned")
            self.started = time.monotonic()
            m = self.match_photo(dng, jpg)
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
        self.note_result(dng, "Saved", m, name=name)
        weak = "  <- check this one" if m.score["average"] > ACCEPTABLE else ""
        return (f"saved {os.path.basename(sidecar.path_for(dng))}, difference {m.score_before['average']} -> "
                f"{m.score['average']}{weak}")

    def run(self):
        """Match and save every photo in the selection, saying how each went. Returns the exit code: 1 when a photo failed."""
        self.scan()
        if self.blocked:
            note(f"{len(self.blocked)} photos have edits made by someone or something else. Answer the Yes/No window (no answer means No).")
            note(self.ask_permission())
        for i, (dng, jpg) in enumerate(self.queue, 1):
            say(f"{i} of {len(self.queue)}  {os.path.relpath(dng, self.folder)}: {self.edit(dng, jpg)}")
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


def write_sidecar(app, dng, m):
    """darktable writes the edit, the looks included; only its darktable part is then put into the existing sidecar, if
    there is one. Returns (the edit's name, how many history steps are darktable's defaults)."""
    p = sidecar.path_for(dng)
    original = app.fingerprint(dng)
    name = f"Match Edits {time.strftime('%Y-%m-%d %H:%M')}"
    values, image = m.values, m.image
    if app.look:
        values = looks.apply(m, app.look)
        image = m.whole(values)
    app.last_backup = sidecar.backup(dng, os.path.join(app.data, "xmp-backups"))
    # written beside a copy, so that nothing of an older edit gets into it, such as its masks
    folder = tempfile.mkdtemp(prefix="save-", dir=app.temp)
    try:
        copy = shutil.copyfile(dng, os.path.join(folder, os.path.basename(dng)))
        defaults = darktable.write_edit(app.writer(), copy, m.stack(values), matcher.ALLOWED, m.layers)
        with open(sidecar.path_for(copy), "rb") as f:
            fresh = f.read()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    try:
        sidecar.write_atomic(p, sidecar.merge(original or fresh, fresh, name))
        # prove that darktable reads the saved sidecar back as the same picture, always on the CPU
        size = max(image.shape[:2])
        check = darktable.Server(app.exe, os.path.join(app.temp, f"check{time.time_ns()}"), app.dtlog)
        try:
            i = check.tool("import_images", paths=[dng])["images"][0]["imgid"]
            png = check.tool("render", input={"imgid": i}, width=size, height=size)
            got = imaging.arr(imaging.Image.open(imaging.io.BytesIO(png)).convert("RGB"))
        finally:
            check.close()
        if got.shape != image.shape or imaging.difference(got, image)["average"] > SAME:
            raise NotTheSame("the saved edit didn't look the same when darktable read it back")
    except BaseException:
        if original:
            sidecar.write_atomic(p, original)
        elif os.path.exists(p):
            os.remove(p)
        raise
    return name, defaults


def make_parser():
    """The options the launching script passes on (see match-dng-to-jpg.py, where each is described)."""
    parser = ArgumentParser(APP_NAME, description="The part of Match DNG to JPG that edits. Run match-dng-to-jpg.py instead.",
                            epilog=launcher.brand_line())
    parser.add_argument("--working-folder-path", metavar="FOLDER", help="settings, backups, logs and temporary files")
    parser.add_argument("--darktable-mcp-file-path", metavar="FILE", help="darktable-mcp.exe")
    parser.add_argument("--photo-folder-path", metavar="FOLDER", help="the folder with the DNGs and JPGs")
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
    parser.add_argument("--use-gpu", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="FALSE: leave the graphics card alone")
    return parser


def main():
    """Edit the photos the options choose."""
    tolerant_output()
    parser = make_parser()
    args = parser.parse_args()
    paths = checked_paths(parser, args, {"--working-folder-path": "folder", "--darktable-mcp-file-path": "file",
                                         "--photo-folder-path": "folder"})
    app = App(paths["--darktable-mcp-file-path"], setup_working_folder(paths["--working-folder-path"]), WORKERS,
              paths["--photo-folder-path"], launcher.chosen_looks(args),
              gpu=args.use_gpu is not False,
              recursive=args.include_subfolders, redo=args.redo_matched, start=args.start_date, end=args.end_date,
              limit=args.maximum_photos or 0, replace=args.replace_existing_edits)
    try:
        sys.exit(app.run())
    finally:
        app.close()


if __name__ == "__main__":
    main()
