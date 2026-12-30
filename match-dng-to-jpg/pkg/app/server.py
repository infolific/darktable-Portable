"""MCP server that matches Pixel DNGs to their JPGs with darktable. Standard input/output, one JSON message per line."""
import base64
import concurrent.futures as cf
import ctypes
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import darktable  # noqa: E402
import imaging  # noqa: E402
import matcher  # noqa: E402
import sidecar  # noqa: E402

WAIT = 140          # KoboldCpp gives up on a tool after 180 seconds
JPG = (".jpg", ".jpeg")


def key(name):
    """PXL_1.RAW-01.COVER.jpg and PXL_1.RAW-02.ORIGINAL.dng share the part before the first dot."""
    return name.split(".")[0].lower()


def find_pairs(folder, recursive):
    pairs, alone, unclear = [], [], []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        if not recursive:
            dirs[:] = []
        jpgs = {}
        for f in files:
            if f.lower().endswith(JPG):
                jpgs.setdefault(key(f), []).append(f)
        dngs = {}
        for f in sorted(files):
            if f.lower().endswith(".dng"):
                dngs.setdefault(key(f), []).append(f)
        for k, ds in dngs.items():
            js = jpgs.get(k, [])
            if len(js) > 1:
                js = [j for j in js if ".cover." in j.lower()] or js
            if len(ds) > 1:
                ds = [d for d in ds if ".original." in d.lower()] or ds
            if not js:
                alone += [os.path.join(root, d) for d in ds]
            elif len(js) > 1 or len(ds) > 1:
                unclear += [os.path.join(root, d) for d in ds]
            else:
                pairs.append((os.path.join(root, ds[0]), os.path.join(root, js[0])))
    return pairs, alone, unclear


def ask_person(text):
    """A real Yes/No window, so the language model can't grant permission itself. No answer means no."""
    if os.name != "nt":
        return False
    MB_YESNO, ICONQUESTION, DEFBUTTON2, TOPMOST, FOREGROUND = 4, 0x20, 0x100, 0x40000, 0x10000
    r = ctypes.windll.user32.MessageBoxTimeoutW(None, text, "Match DNG to JPG",
                                                MB_YESNO | ICONQUESTION | DEFBUTTON2 | TOPMOST | FOREGROUND, 0, WAIT * 1000)
    return r == 6


class App:
    def __init__(self, exe, data, workers, model="AI"):
        self.model = model
        self.exe, self.data, self.workers = exe, data, workers
        os.makedirs(data, exist_ok=True)
        sessions = os.path.join(data, "temp")
        shutil.rmtree(sessions, ignore_errors=True)
        os.makedirs(sessions, exist_ok=True)
        self.temp = tempfile.mkdtemp(prefix="session-", dir=sessions)
        self.dtlog = open(os.path.join(data, "darktable.log"), "wb")
        self.logfile = open(os.path.join(data, "log.txt"), "a", encoding="utf-8")
        self.ledger = sidecar.Ledger(os.path.join(data, "edited-by-this-tool.json"))
        self.servers, self.queue, self.pos = [], [], -1
        self.allowed = {}
        self.jobs = {}
        self.pool = cf.ThreadPoolExecutor(1)
        self.stopping = False
        self.status = ""
        self.result = {"saved": [], "skipped": []}

    def log(self, s):
        self.logfile.write(time.strftime("%Y-%m-%d %H:%M:%S ") + s + "\n")
        self.logfile.flush()

    def get_servers(self):
        if any(s.p.poll() is not None for s in self.servers):
            for s in self.servers:
                s.close()
            self.servers = []
        if not self.servers:
            for i in range(self.workers):
                self.servers.append(darktable.Server(self.exe, os.path.join(self.temp, f"w{time.time_ns()}"), self.dtlog))
        return self.servers

    # ---- folder
    def start_folder(self, folder, recursive=False, redo=False):
        folder = os.path.abspath(folder.strip().strip('"'))
        if not os.path.isdir(folder):
            raise ValueError(f"There is no folder at {folder}")
        for j in self.jobs.values():
            j["cancel"] = True
        self.jobs = {}
        self.folder = folder
        self.allowed = {}
        self.result = {"saved": [], "skipped": []}
        pairs, alone, unclear = find_pairs(folder, recursive)
        self.queue, self.blocked, done = [], [], 0
        for dng, jpg in pairs:
            kind, why = sidecar.classify(dng, self.ledger)
            if kind == "tool" and not redo:
                done += 1
            elif kind in ("manual", "unknown"):
                self.blocked.append((dng, jpg, kind, why))
            else:
                self.queue.append((dng, jpg))
        self.pos = -1
        names = lambda l: [os.path.relpath(x, folder) for x in l[:15]]
        return {"folder": folder, "ready_to_match": len(self.queue), "already_matched_by_this_tool": done,
                "need_the_users_permission": [f"{os.path.relpath(b[0], folder)}: {b[3]}" for b in self.blocked[:15]],
                "need_permission_count": len(self.blocked), "dng_without_jpg": names(alone), "dng_without_jpg_count": len(alone),
                "unclear_pairs": names(unclear),
                "next_step": ("Call ask_permission once, then next_photo." if self.blocked else
                              "Call next_photo." if self.queue else "Nothing to do. Tell the user.")}

    def ask_permission(self):
        if not getattr(self, "blocked", None):
            return {"result": "No photo needs permission."}
        shown = "\n".join("  " + os.path.relpath(b[0], self.folder) for b in self.blocked[:12])
        more = f"\n  and {len(self.blocked) - 12} more" if len(self.blocked) > 12 else ""
        ok = ask_person(f"These {len(self.blocked)} photos have darktable edits that weren't confirmed as made by this tool:\n\n{shown}{more}"
                        "\n\nReplace those edits with a fresh match to the JPG? The old XMP files are backed up first.\n\n"
                        "Yes = replace them.   No = leave these photos alone.")
        if not ok:
            n = len(self.blocked)
            self.blocked = []
            return {"result": f"The user did not allow it. {n} photos stay untouched. Do not ask again."}
        for dng, jpg, *_ in self.blocked:
            self.allowed[dng] = self.fingerprint(dng)
            self.queue.append((dng, jpg))
        n = len(self.blocked)
        self.blocked = []
        return {"result": f"The user allowed it. {n} photos were added to the queue."}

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

            def work():
                t = time.time()
                m = matcher.Match(darktable.Photo(self.get_servers(), dng), imaging.load_jpg(jpg),
                                  lambda: j["cancel"] or self.stopping, lambda s: j.update(status=s))
                m.run()
                self.log(f"matched {dng}: difference {m.score_before['average']} -> {m.score['average']}, fine sharpness {m.sharpness}% of the JPG, in {time.time() - t:.0f}s")
                return m
            j["future"] = self.pool.submit(work)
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
            self.jobs.pop(self.pos, None)
            self.pos += 1
        if self.pos >= len(self.queue):
            return {"finished": True, "saved": len(self.result["saved"]), "skipped": self.result["skipped"],
                    "next_step": "All photos are done. Give the user a short summary."}
        dng, _ = self.queue[self.pos]
        ok, why = self.permitted(dng)
        if not ok:
            self.mark("skipped", why)
            return {"photo": os.path.basename(dng), "result": f"Skipped: its sidecar changed since the folder was scanned ({why}).", "next_step": "Call next_photo."}
        j = self.job(self.pos)
        try:
            m = j["future"].result(timeout=WAIT)
        except cf.TimeoutError:
            return {"photo": os.path.basename(dng), "status": "Still working: " + j["status"], "next_step": "Call next_photo again to keep waiting."}
        except Exception as e:
            self.log(f"failed {dng}: {traceback.format_exc()}")
            self.mark("skipped", f"error: {e}")
            return {"photo": os.path.basename(dng), "result": f"Could not be matched: {e}", "next_step": "Call next_photo."}
        return self.report(m, first=True)

    def queue_done(self, i):
        return any(x["index"] == i for k in self.result for x in self.result[k])

    def mark(self, what, note=""):
        self.result[what].append({"index": self.pos, "photo": os.path.basename(self.queue[self.pos][0]), "note": note})

    def report(self, m, first=False):
        d = {"photo": os.path.basename(self.queue[self.pos][0]), "number": f"{self.pos + 1} of {len(self.queue)}",
             "difference_before": m.score_before["average"], "difference_now": m.score, "by_brightness": m.zones,
             "settings": {k: round(v, 3) for k, v in m.values.items()}, "framing_similarity": round(m.similarity, 2)}
        if m.sharpness:
            d["fine_sharpness_percent_of_jpg"] = m.sharpness
        if m.warnings:
            d["warnings"] = m.warnings
        d["next_step"] = ("Look at the picture. If the DNG looks like the JPG, call save_photo. If something is clearly off, "
                          "call adjust_photo at most 3 times, then save_photo. Use skip_photo only if the two are different pictures.")
        return d, imaging.comparison(m.jpg_view, m.image)

    def adjust_photo(self, changes):
        (_, _), m = self.current()
        if not isinstance(changes, dict) or not changes:
            raise ValueError("Give at least one setting, for example {\"exposure\": 1.2}")
        bad = [k for k in changes if k not in matcher.P]
        if bad:
            raise ValueError(f"Not allowed: {', '.join(map(str, bad))}. Allowed settings: {', '.join(matcher.P)}")
        old, score = dict(m.values), m.score["average"]
        for k, v in changes.items():
            lo, hi = matcher.P[k][4:6]
            try:
                m.values[k] = min(hi, max(lo, float(v)))
            except (TypeError, ValueError):
                m.values = old
                raise ValueError(f"{k} must be a number from {lo} to {hi}")
        try:
            m.review()
        except Exception:
            m.values = old
            raise
        if m.score["average"] > score + 0.25:
            worse = m.score["average"]
            m.values = old
            m.review()
            d, pic = self.report(m)
            d["result"] = f"Undone: that made the match worse ({score} to {worse})."
            return d, pic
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
            return {"result": f"Not saved: the sidecar changed while this was running ({why}).", "next_step": "Call next_photo."}
        name, defaults = write_sidecar(self, dng, m)
        self.ledger.add(sidecar.signature(sidecar.ET.parse(sidecar.path_for(dng)).getroot()), dng, m.score["average"])
        self.log(f"saved {sidecar.path_for(dng)} as \"{name}\"; history steps 1-{defaults} are darktable's defaults")
        self.mark("saved")
        if self.pos + 1 < len(self.queue):
            self.job(self.pos + 1)
        return {"result": f"Saved {os.path.basename(sidecar.path_for(dng))}", "edit_name": name, "remaining": len(self.queue) - self.pos - 1, "next_step": "Call next_photo."}

    def skip_photo(self, reason=""):
        if not 0 <= self.pos < len(self.queue):
            raise ValueError("No photo is open.")
        if not self.queue_done(self.pos):
            self.jobs.get(self.pos, {})["cancel"] = True
            self.mark("skipped", reason)
        return {"result": "Skipped, nothing written.", "next_step": "Call next_photo."}

    def close(self):
        self.stopping = True
        for s in self.servers:
            s.p.kill()
        self.pool.shutdown(wait=True, cancel_futures=True)
        for s in self.servers:
            s.p.wait()
        self.dtlog.close()
        for _ in range(10):
            shutil.rmtree(self.temp, ignore_errors=True)
            if not os.path.exists(self.temp):
                break
            time.sleep(0.3)


def write_sidecar(app, dng, m):
    """darktable writes the edit; only its darktable part is then put into the existing sidecar, if there is one."""
    p = sidecar.path_for(dng)
    original = app.fingerprint(dng)
    name = f"{app.model} Edits {time.strftime('%Y-%m-%d %H:%M')}"
    app.last_backup = sidecar.backup(dng, os.path.join(app.data, "xmp-backups"))
    sv = darktable.Server(app.exe, os.path.join(app.temp, f"save{time.time_ns()}"), app.dtlog, write_xmp="after edit")
    try:
        photo = darktable.Photo([sv], dng)
        photo.render(m.stack(), 200)
        sv.close()
        with open(p, "rb") as f:
            fresh = f.read()
        if fresh == original:
            raise RuntimeError("darktable didn't write the sidecar")
        final = sidecar.merge(original or fresh, fresh, name)
        sidecar.write_atomic(p, final)
        # prove that darktable reads the saved sidecar back as the picture that was approved
        check = darktable.Server(app.exe, os.path.join(app.temp, f"check{time.time_ns()}"), app.dtlog)
        try:
            i = check.tool("import_images", paths=[dng])["images"][0]["imgid"]
            png = check.tool("render", input={"imgid": i}, width=1000, height=1000)
            got = imaging.arr(imaging.Image.open(imaging.io.BytesIO(png)).convert("RGB"))
        finally:
            check.close()
        if got.shape != m.image.shape or imaging.difference(got, m.image)[0]["average"] > 0.5:
            raise RuntimeError("the saved edit didn't look the same when darktable read it back")
    except BaseException:
        if sv.p.poll() is None:
            sv.close()
        if original:
            sidecar.write_atomic(p, original)
        elif os.path.exists(p):
            os.remove(p)
        raise
    return name, photo.n


def schema(props=None, required=()):
    return {"type": "object", "properties": props or {}, "required": list(required)}


TOOLS = [
    ("start_folder", "Scan a folder for Pixel DNG + JPG pairs and queue them for matching. Call this first.",
     schema({"folder": {"type": "string", "description": "full Windows path"},
             "recursive": {"type": "boolean", "description": "include subfolders, default false"},
             "redo": {"type": "boolean", "description": "also redo photos this tool already matched, default false"}}, ["folder"])),
    ("ask_permission", "Show the user a Yes/No window about photos that have manual or unknown darktable edits. Only the user can answer it.", schema()),
    ("next_photo", "Match the next queued photo and show the result: the target JPG, the DNG now, and a difference map. "
                   "Differences are average color distance, where under 3 is close. Can take minutes; if it says still working, call it again.", schema()),
    ("adjust_photo", "Change settings of the open photo, as absolute values, and see the result. Changes that make the match worse are undone. "
                     "Settings and ranges: " + ", ".join(f"{k} {v[4]}..{v[5]}" for k, v in matcher.P.items()),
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


def main():
    exe, data = sys.argv[1], sys.argv[2]
    model = sys.argv[3] if len(sys.argv) > 3 else "AI"
    out = sys.stdout.buffer
    sys.stdout = sys.stderr
    app = App(exe, data, 1, model)
    try:
        for line in sys.stdin.buffer:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "id" not in msg:
                continue
            r = {"jsonrpc": "2.0", "id": msg["id"]}
            method, p = msg.get("method"), msg.get("params") or {}
            if method == "initialize":
                r["result"] = {"protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                               "serverInfo": {"name": "match-dng-to-jpg", "version": "1.0"}}
            elif method == "tools/list":
                r["result"] = {"tools": [dict(name=n, description=d, inputSchema=s) for n, d, s in TOOLS]}
            elif method == "ping":
                r["result"] = {}
            elif method == "tools/call":
                try:
                    r["result"] = call(app, p.get("name"), p.get("arguments") or {})
                except Exception as e:
                    app.log(traceback.format_exc())
                    r["result"] = {"isError": True, "content": [{"type": "text", "text": f"Error: {e}"}]}
            else:
                r["error"] = {"code": -32601, "message": "Method not found"}
            out.write(json.dumps(r).encode() + b"\n")
            out.flush()
    finally:
        app.close()


if __name__ == "__main__":
    main()
