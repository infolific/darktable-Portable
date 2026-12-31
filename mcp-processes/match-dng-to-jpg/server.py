"""MCP server that matches Pixel DNGs to their JPGs with darktable. Standard input/output, one JSON message per line."""
import base64
import collections
import concurrent.futures as cf
import contextlib
import glob
import importlib
import json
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
from mcp_stdio import serve  # noqa: E402
from permission import ask_person  # noqa: E402
from report import Report  # noqa: E402

launcher = importlib.import_module("match-dng-to-jpg")   # an import statement can't name it: it has hyphens
APP_NAME = launcher.APP_NAME

WAIT = 140          # KoboldCpp gives up on a tool after 180 seconds
CORES = os.cpu_count() or 1
WORKERS = min(8, CORES)     # small renders made at the same time. Each darktable needs about 0.15 GB of memory


# the report's columns
RUN, PHOTO, FOLDER, TAKEN, RESULT = "Run", "Photo", "Folder", "Taken", "Result"
CHECK, LIGHTEN, DARKEN = "Check this one", "Areas to lighten", "Areas to darken"
BEFORE, AUTOMATIC, FINAL, CHANGES = "Difference before", "Difference, automatic match", "Difference, final", "Changes by the AI"
WORST, BRIGHTNESS, SHADOWS, MIDTONES, HIGHLIGHTS = ("Difference, worst 5%", "Brightness", "Shadows brightness", "Midtones brightness",
                                                    "Highlights brightness")
GREEN_RED, BLUE_YELLOW, COLORFUL = "Green to red", "Blue to yellow", "Colorfulness"
FRAMING, SHARPNESS, ISO, EXPOSURE, DENOISE = "Framing", "Fine sharpness %", "ISO", "Exposure set", "Denoise set"
MASKED, LOOK, SECONDS = "Masked areas", "Look", "Seconds"
NAME, NOTE = "Edit name", "Note"
COLUMNS = (RUN, PHOTO, FOLDER, TAKEN, RESULT, CHECK, LIGHTEN, DARKEN, BEFORE, AUTOMATIC, FINAL, WORST, CHANGES, BRIGHTNESS, SHADOWS,
           MIDTONES, HIGHLIGHTS, GREEN_RED, BLUE_YELLOW, COLORFUL, FRAMING, SHARPNESS, ISO, EXPOSURE, DENOISE, MASKED, LOOK, SECONDS, NAME,
           NOTE)
ACCEPTABLE = 5       # an average difference above this is worth a look
SAME = 0.5           # up to this average difference, two renders are the same picture
SAME_SCENE = 0.5     # a framing similarity below this probably means two different pictures


class App:
    def __init__(self, exe, data, workers, folder, model="AI", look=(), gpu=False, **choices):
        """workers is how many small renders are made at the same time. look holds the names of the looks to add to every match.
        gpu says whether to use the graphics card for the large renders. choices are Selection's: recursive, redo, start, end,
        limit and replace."""
        self.model, self.look = model, list(look)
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
        self.large, self.small, self.queue, self.pos = [], [], [], -1
        self.allowed = {}
        self.jobs, self.seconds = {}, collections.Counter()    # both by position in the queue
        self.pool = cf.ThreadPoolExecutor(1)
        self.stopping = False
        self.failed = 0
        self.result = {"saved": [], "skipped": []}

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
        off = imaging.difference(card, cpu)[0]
        self.log(f"graphics card and CPU differ by {off['average']} on average, {off['worst_5_percent']} in the worst 5%")
        self.gpu_tested = off["average"] <= SAME
        return self.gpu_tested

    def writer(self):
        """A darktable that writes sidecars, for darktable.write_edit."""
        return darktable.Server(self.exe, os.path.join(self.temp, f"save{time.time_ns()}"), self.dtlog, write_xmp="after edit")

    # ---- folder
    def start_folder(self):
        for j in self.jobs.values():
            j["cancel"] = True
        self.jobs, self.seconds = {}, collections.Counter()
        self.allowed = {}
        self.result = {"saved": [], "skipped": []}
        sel = selection.Selection(self.folder, self.ledger, **self.choices)
        self.queue = [(dng, jpg) for dng, jpg, _ in sel.ready]
        self.blocked = list(sel.permission)
        self.pos = -1
        self.run = time.strftime("%Y-%m-%d %H:%M:%S")
        self.report_file = Report(os.path.join(self.data, f"{APP_NAME} report.csv"), COLUMNS, (RUN, FOLDER, PHOTO), self.log)
        if sel.replace:
            self.allow_blocked()
        names = lambda l: [sel.name(x) for x in l[:15]]
        return {"folder": self.folder, "ready_to_match": len(self.queue), "already_matched_by_this_tool": len(sel.matched),
                "need_the_users_permission": [f"{sel.name(d)}: {why}" for d, _, why in self.blocked[:15]],
                "need_permission_count": len(self.blocked), "dng_without_jpg": names(sel.alone), "dng_without_jpg_count": len(sel.alone),
                "unclear_pairs": names(sel.unclear), "outside_the_users_dates": sel.outside,
                "without_a_capture_date": names(sel.undated), "left_for_another_run_by_the_users_limit": len(sel.later),
                "next_step": ("Call ask_permission once, then next_photo." if self.blocked else
                              "Call next_photo." if self.queue else "Nothing to do. Tell the user.")}

    @contextlib.contextmanager
    def timed(self, i):
        """Count how long something takes as time spent on photo i."""
        seconds, start = self.seconds, time.monotonic()
        try:
            yield
        finally:
            seconds[i] += time.monotonic() - start

    def note_result(self, result, m=None, note="", name="", dng=""):
        """Add what happened to a photo (the current one, unless dng is given) to the report."""
        seconds = "" if dng else round(self.seconds[self.pos]) or ""     # blank when it wasn't worked on
        dng = dng or self.queue[self.pos][0]
        taken, iso = selection.exif(dng)
        cells = {RUN: self.run, PHOTO: os.path.basename(dng), FOLDER: os.path.dirname(dng), TAKEN: taken, ISO: iso, RESULT: result, NOTE: note,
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
                          BEFORE: m.score_before["average"], AUTOMATIC: m.automatic, FINAL: m.score["average"], WORST: m.score["worst_5_percent"],
                          CHANGES: m.changes, BRIGHTNESS: m.score["brightness"], SHADOWS: zone("shadows"), MIDTONES: zone("midtones"),
                          HIGHLIGHTS: zone("highlights"), GREEN_RED: m.score["green_red"], BLUE_YELLOW: m.score["blue_yellow"],
                          COLORFUL: round(colorful, 1), FRAMING: round(m.similarity, 2), SHARPNESS: m.sharpness or "",
                          EXPOSURE: round(m.values["exposure"], 2), DENOISE: round(m.values["denoise"], 2),
                          MASKED: sum(len(ellipses) for _, _, ellipses, _ in m.layers), LOOK: ", ".join(self.look) if result == "Saved" else ""})
        self.report_file.add(**cells)

    def ask_permission(self):
        if not getattr(self, "blocked", None):
            return {"result": "No photo needs permission."}
        shown = "\n".join("  " + os.path.relpath(b[0], self.folder) for b in self.blocked[:12])
        more = f"\n  and {len(self.blocked) - 12} more" if len(self.blocked) > 12 else ""
        ok = ask_person(f"These {len(self.blocked)} photos have darktable edits that weren't confirmed as made by this tool:\n\n{shown}{more}"
                        "\n\nReplace those edits with a fresh match to the JPG? The old XMP files are backed up first.\n\n"
                        "Yes = replace them.   No = leave these photos alone.", APP_NAME, WAIT)
        if not ok:
            n = len(self.blocked)
            for dng, _, why in self.blocked:
                self.note_result("Left alone: edited before", note=why, dng=dng)
            self.blocked = []
            return {"result": f"The user did not allow it. {n} photos stay untouched. Do not ask again."}
        n = self.allow_blocked()
        return {"result": f"The user allowed it. {n} photos were added to the queue."}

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

    # ---- matching, in the background so a tool call never runs past KoboldCpp's limit
    def job(self, i):
        if i not in self.jobs:
            j = self.jobs[i] = {"cancel": False, "status": "waiting"}
            dng, jpg = self.queue[i]

            def match():
                """The finished match, or None when the graphics card had to be given up."""
                j["copies"] = copies.Copies(*self.get_servers(), dng, tempfile.mkdtemp(prefix="photo-", dir=self.temp), matcher.ALLOWED,
                                            self.writer, self.log)
                m = matcher.Match(j["copies"], imaging.load_jpg(jpg), lambda: j["cancel"] or self.stopping, lambda s: j.update(status=s))
                if self.gpu and not self.gpu_tested and not self.test_gpu(m):
                    return self.without_gpu("it doesn't give the same picture as the CPU")
                m.run()
                return m

            def work():
                t = time.time()
                try:
                    m = match()
                except darktable.DarktableError as e:
                    if not self.gpu or self.stopping:
                        raise
                    m = self.without_gpu(str(e))
                if m is None:
                    if "copies" in j:
                        j["copies"].close()
                    m = match()
                self.log(f"matched {dng}: difference {m.score_before['average']} -> {m.score['average']}, fine sharpness {m.sharpness}% of the JPG, "
                         f"{sum(len(e) for _, _, e, _ in m.layers)} masked areas, in {time.time() - t:.0f}s")
                return m

            def timed_work():
                with self.timed(i):
                    return work()
            j["future"] = self.pool.submit(timed_work)
        return self.jobs[i]

    def current(self):
        if not 0 <= self.pos < len(self.queue):
            raise ValueError("No photo is open. Call next_photo.")
        j = self.job(self.pos)
        if not j["future"].done():
            raise ValueError("This photo is still being matched. Call next_photo to keep waiting.")
        return self.queue[self.pos], j["future"].result()

    def next_photo(self):
        if self.pos < 0 or self.queue_done(self.pos):
            done = self.jobs.pop(self.pos, {})
            if "copies" in done and done["future"].done():      # else they go with the rest at the end
                done["copies"].close()
            self.pos += 1
        if self.pos >= len(self.queue):
            return {"finished": True, "saved": len(self.result["saved"]), "skipped": self.result["skipped"],
                    "report": self.report_file.saved_to,
                    "next_step": "All photos are done. Give the user a short summary and the report's path."}
        dng, _ = self.queue[self.pos]
        ok, why = self.permitted(dng)
        if not ok:
            self.mark("skipped", why)
            self.note_result("Skipped", note=f"the XMP file changed since the folder was scanned ({why})")
            return {"photo": os.path.basename(dng), "result": f"Skipped: its sidecar changed since the folder was scanned ({why}).", "next_step": "Call next_photo."}
        j = self.job(self.pos)
        try:
            m = j["future"].result(timeout=WAIT)
        except cf.TimeoutError:
            return {"photo": os.path.basename(dng), "status": "Still working: " + j["status"], "next_step": "Call next_photo again to keep waiting."}
        except Exception as e:
            self.log(f"failed {dng}: {traceback.format_exc()}")
            self.mark("skipped", f"error: {e}")
            self.failed += 1
            self.note_result("Failed", note=str(e))
            return {"photo": os.path.basename(dng), "result": f"Could not be matched: {e}", "next_step": "Call next_photo."}
        if m.automatic is None:
            m.automatic = m.score["average"]
        return self.report(m)

    def queue_done(self, i):
        return any(x["index"] == i for k in self.result for x in self.result[k])

    def mark(self, what, note=""):
        self.result[what].append({"index": self.pos, "photo": os.path.basename(self.queue[self.pos][0]), "note": note})

    def report(self, m):
        d = {"photo": os.path.basename(self.queue[self.pos][0]), "number": f"{self.pos + 1} of {len(self.queue)}",
             "difference_before": m.score_before["average"], "difference_now": m.score, "by_brightness": m.zones,
             "settings": {k: round(m.values[k], 3) for k in matcher.ADJUSTABLE}, "framing_similarity": round(m.similarity, 2)}
        if m.sharpness:
            d["fine_sharpness_percent_of_jpg"] = m.sharpness
        if m.warnings:
            d["warnings"] = m.warnings
        if self.look:
            d["look_the_user_chose"] = f"{', '.join(self.look)}. It is added when the photo is saved, so judge the match without it."
        d["next_step"] = ("Look at the picture. If the DNG looks like the JPG, call save_photo. If something is clearly off, "
                          "call adjust_photo at most 3 times, then save_photo. Use skip_photo only if the two are different pictures.")
        return d, imaging.comparison(m.jpg_view, m.image)

    def adjust_photo(self, changes):
        (_, _), m = self.current()
        if not isinstance(changes, dict) or not changes:
            raise ValueError("Give at least one setting, for example {\"exposure\": 1.2}")
        bad = [k for k in changes if k not in matcher.ADJUSTABLE]
        if bad:
            raise ValueError(f"Not allowed: {', '.join(map(str, bad))}. Allowed settings: {', '.join(matcher.ADJUSTABLE)}")
        old, score = dict(m.values), m.score["average"]
        for k, v in changes.items():
            lo, hi = matcher.P[k][4:6]
            try:
                m.values[k] = min(hi, max(lo, float(v)))
            except (TypeError, ValueError):
                m.values = old
                raise ValueError(f"{k} must be a number from {lo} to {hi}")
        try:
            with self.timed(self.pos):
                m.review()
        except Exception:
            m.values = old
            raise
        if m.score["average"] > score + 0.25:
            worse = m.score["average"]
            m.values = old
            with self.timed(self.pos):
                m.review()
            d, pic = self.report(m)
            d["result"] = f"Undone: that made the match worse ({score} to {worse})."
            return d, pic
        m.changes += 1
        d, pic = self.report(m)
        d["result"] = f"Applied. Difference went from {score} to {m.score['average']}."
        return d, pic

    # ---- saving
    def save_photo(self):
        (dng, _), m = self.current()
        if self.queue_done(self.pos):
            return {"result": "Already saved.", "next_step": "Call next_photo."}
        ok, why = self.permitted(dng)
        if not ok:
            self.mark("skipped", why)
            self.note_result("Skipped", m, f"the XMP file changed while this was running ({why})")
            return {"result": f"Not saved: the sidecar changed while this was running ({why}).", "next_step": "Call next_photo."}
        try:
            with self.timed(self.pos):
                name, defaults = write_sidecar(self, dng, m)
        except NotTheSame as e:
            if not self.gpu:
                self.note_result("Failed", m, f"not saved: {e}")
                raise
            self.without_gpu(str(e))
            self.jobs.pop(self.pos)["copies"].close()
            return {"result": "Not saved yet: it is matched again on the CPU.", "next_step": "Call next_photo."}
        except Exception as e:
            self.note_result("Failed", m, f"not saved: {e}")
            raise
        self.ledger.add(sidecar.signature(sidecar.ET.parse(sidecar.path_for(dng)).getroot()), dng, m.score["average"])
        self.log(f"saved {sidecar.path_for(dng)} as \"{name}\"; history steps 1-{defaults} are darktable's defaults; "
                 f"{self.seconds[self.pos]:.0f}s in all")
        self.mark("saved")
        self.note_result("Saved", m, name=name)
        if self.pos + 1 < len(self.queue):
            self.job(self.pos + 1)
        return {"result": f"Saved {os.path.basename(sidecar.path_for(dng))}", "edit_name": name, "remaining": len(self.queue) - self.pos - 1, "next_step": "Call next_photo."}

    def skip_photo(self, reason=""):
        if not 0 <= self.pos < len(self.queue):
            raise ValueError("No photo is open.")
        if not self.queue_done(self.pos):
            j = self.jobs.get(self.pos, {})
            j["cancel"] = True
            self.mark("skipped", reason)
            done = "future" in j and j["future"].done() and not j["future"].exception()
            self.note_result("Skipped", j["future"].result() if done else None, reason)
        return {"result": "Skipped, nothing written.", "next_step": "Call next_photo."}

    def close(self):
        self.stopping = True
        for s in self.large + self.small:
            s.p.kill()
        self.pool.shutdown(wait=True, cancel_futures=True)
        for s in self.large + self.small:
            s.p.wait()
        self.dtlog.close()
        for _ in range(10):
            shutil.rmtree(self.temp, ignore_errors=True)
            if not os.path.exists(self.temp):
                break
            time.sleep(0.3)


class NotTheSame(RuntimeError):
    """The saved edit doesn't look like the match when it is read back."""


def write_sidecar(app, dng, m):
    """darktable writes the edit, the looks included; only its darktable part is then put into the existing sidecar, if
    there is one. Returns (the edit's name, how many history steps are darktable's defaults)."""
    p = sidecar.path_for(dng)
    original = app.fingerprint(dng)
    name = f"{app.model} Edits {time.strftime('%Y-%m-%d %H:%M')}"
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
        if got.shape != image.shape or imaging.difference(got, image)[0]["average"] > SAME:
            raise NotTheSame("the saved edit didn't look the same when darktable read it back")
    except BaseException:
        if original:
            sidecar.write_atomic(p, original)
        elif os.path.exists(p):
            os.remove(p)
        raise
    return name, defaults


def schema(props=None, required=()):
    return {"type": "object", "properties": props or {}, "required": list(required)}


TOOLS = [
    ("start_folder", "Scan the photo folder the user chose for Pixel DNG + JPG pairs and queue them for matching. Call this first.", schema()),
    ("ask_permission", "Show the user a Yes/No window about photos that have manual or unknown darktable edits. Only the user can answer it.", schema()),
    ("next_photo", "Match the next queued photo and show the result: the target JPG, the DNG now, and a difference map. "
                   "Differences are average color distance, where under 3 is close. Can take minutes; if it says still working, call it again.", schema()),
    ("adjust_photo", "Change settings of the open photo, as absolute values, and see the result. Changes that make the match worse are undone. "
                     "Settings and ranges: " + ", ".join(f"{k} {matcher.P[k][4]}..{matcher.P[k][5]}" for k in matcher.ADJUSTABLE),
     schema({"changes": {"type": "object", "description": "setting name to new value, for example {\"exposure\": 1.2, \"saturation\": 0.1}"}}, ["changes"])),
    ("save_photo", "Save the open photo's edit to the XMP sidecar beside the DNG.", schema()),
    ("skip_photo", "Leave the open photo unchanged and move on.", schema({"reason": {"type": "string"}})),
]


def call(app, name, args):
    if name not in {t[0] for t in TOOLS}:
        raise ValueError("Unknown tool")
    out = getattr(app, name)(**args)
    d, pic = out if isinstance(out, tuple) else (out, None)
    content = [{"type": "text", "text": json.dumps(d, ensure_ascii=False)}]
    if pic:
        content.append({"type": "image", "mimeType": "image/jpeg", "data": base64.b64encode(pic).decode()})
    return {"content": content}


def make_parser():
    """The options the launching script passes on (see match-dng-to-jpg.py, where each is described)."""
    parser = ArgumentParser(APP_NAME, description="The MCP server of Match DNG to JPG, started by an MCP client.",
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
    parser.add_argument("--model-name", metavar="NAME", default="AI", help="names the edits")
    parser.add_argument("--use-ai", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="TRUE: answer an MCP client. FALSE: match and save every photo without one")
    parser.add_argument("--use-gpu", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="FALSE: leave the graphics card alone. It is never used with --use-ai TRUE")
    return parser


def run_without_ai(app):
    """Match and save every photo in the selection, saying how each went. Without anyone to look at the pictures, a
    photo whose framing doesn't fit its JPG is skipped. Returns the exit code: 1 when a photo failed."""
    app.start_folder()
    if app.blocked:
        note(f"{len(app.blocked)} photos have edits made by someone or something else. Answer the Yes/No window (no answer means No).")
        note(app.ask_permission()["result"].replace(" Do not ask again.", ""))
    total = len(app.queue)
    while True:
        out = app.next_photo()
        d = out[0] if isinstance(out, tuple) else out
        if d.get("finished"):
            break
        if "status" in d:   # still working
            continue
        where = f"{app.pos + 1} of {total}  {os.path.relpath(app.queue[app.pos][0], app.folder)}"
        if app.queue_done(app.pos):
            say(f"{where}: {d['result']}")
            continue
        _, m = app.current()
        if m.similarity < SAME_SCENE:
            app.skip_photo("the framing doesn't line up with the JPG")
            say(f"{where}: skipped, the framing doesn't line up with the JPG ({m.similarity:.2f})")
            continue
        try:
            result = app.save_photo()["result"]
        except Exception as e:
            app.log(traceback.format_exc())
            app.failed += 1
            app.mark("skipped", f"error: {e}")
            say(f"{where}: not saved, {e}")
            continue
        if not app.queue_done(app.pos):     # to be matched again
            say(f"{where}: {result}")
            continue
        weak = "  <- check this one" if m.score["average"] > ACCEPTABLE else ""
        say(f"{where}: {result}, difference {m.score_before['average']} -> {m.score['average']}{weak}")
    say(f"Saved {len(app.result['saved'])}, skipped or failed {len(app.result['skipped'])}.")
    if app.report_file.saved_to:
        note(f"Report: {app.report_file.saved_to}")
        if app.report_file.saved_to != app.report_file.path:
            note("The usual report couldn't be written, probably because it is open in Excel. The next run adds these lines to it.")
    return EXIT_FAILED if app.failed else EXIT_OK


def main():
    tolerant_output()
    parser = make_parser()
    args = parser.parse_args()
    paths = checked_paths(parser, args, {"--working-folder-path": "folder", "--darktable-mcp-file-path": "file",
                                         "--photo-folder-path": "folder"})
    app = App(paths["--darktable-mcp-file-path"], setup_working_folder(paths["--working-folder-path"]), WORKERS,
              paths["--photo-folder-path"], args.model_name, launcher.chosen_looks(args),
              gpu=args.use_ai is False and args.use_gpu is not False,
              recursive=args.include_subfolders, redo=args.redo_matched, start=args.start_date, end=args.end_date,
              limit=args.maximum_photos or 0, replace=args.replace_existing_edits)
    try:
        if args.use_ai is False:
            sys.exit(run_without_ai(app))
        serve(launcher.APP_ID, launcher.APP_VERSION, TOOLS, lambda name, a: call(app, name, a),
              lambda e: app.log(traceback.format_exc()))
    finally:
        app.close()


if __name__ == "__main__":
    main()
