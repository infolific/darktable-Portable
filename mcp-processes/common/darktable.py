"""Talks to darktable-mcp over stdio. Everything runs on an in-memory library."""
import base64
import io
import json
import os
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

import xmp_masks


class DarktableError(RuntimeError):
    pass


# darktable leaves AMD's driver for Windows off unless asked: it caused trouble in the past
GPU_DRIVERS = ("clplatform_amdacceleratedparallelprocessing",)


class Server:
    """A darktable-mcp of our own. threads limits the CPU cores it uses. gpu is a folder that is kept between runs: with one,
    it renders on the graphics card and keeps the code it has to compile for the card there. gpu_name is then the card in
    use, blank when darktable found none it can use and works on the CPU."""

    def __init__(self, exe, temp, log, write_xmp=None, threads=0, gpu=""):
        self.lock = threading.Lock()
        self.n = 0
        os.makedirs(temp, exist_ok=True)
        dirs = {k: os.path.join(temp, k) for k in ("config", "cache", "tmp", "home")}
        for d in dirs.values():
            os.makedirs(d, exist_ok=True)
        env = dict(os.environ, HOME=dirs["home"], XDG_CONFIG_HOME=dirs["home"], XDG_CACHE_HOME=dirs["home"],
                   XDG_DATA_HOME=dirs["home"], TMP=dirs["tmp"], TEMP=dirs["tmp"], GSETTINGS_BACKEND="memory")
        for k in ("PYTHONHOME", "PYTHONPATH"):
            env.pop(k, None)
        cmd = [exe, "--core", "--configdir", dirs["config"], "--cachedir", gpu or dirs["cache"], "--tmpdir", dirs["tmp"],
               "--library", ":memory:",
               "--conf", "write_sidecar_files=" + (write_xmp or "never"),
               "--conf", "plugins/darkroom/workflow=scene-referred (AgX)"]
        if threads:
            cmd += ["-t", str(threads)]
        if gpu:
            os.makedirs(gpu, exist_ok=True)
            cmd += ["-d", "opencl", "--conf", "opencl=TRUE"] + [x for d in GPU_DRIVERS for x in ("--conf", d + "=TRUE")]
            before = os.path.getsize(log.name)
        else:
            cmd.append("--disable-opencl")
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=env,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "darktable-mcp-process", "version": "1"}})
        self.gpu_name = gpu_name(log.name, before) if gpu else ""

    def request(self, method, params):
        with self.lock:
            self.n += 1
            try:
                self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method,
                                               "params": params}).encode() + b"\n")
                self.p.stdin.flush()
                while True:
                    line = self.p.stdout.readline()
                    if not line:
                        raise DarktableError("darktable-mcp stopped unexpectedly")
                    if not line.lstrip().startswith(b"{"):
                        continue
                    msg = json.loads(line)
                    if msg.get("id") == self.n:
                        break
            except OSError as e:
                raise DarktableError(f"darktable-mcp stopped unexpectedly ({e})")
        if "error" in msg:
            raise DarktableError(str(msg["error"].get("message", msg["error"])))
        return msg["result"]

    def tool(self, name, **args):
        r = self.request("tools/call", {"name": name, "arguments": args})
        c = r["content"][0]
        if r.get("isError"):
            raise DarktableError(c.get("text", "darktable error"))
        return base64.b64decode(c["data"]) if c["type"] == "image" else json.loads(c["text"])

    def open(self, path, keep_edit=False):
        """(image id, history). The photo starts from darktable's defaults, or with keep_edit from its sidecar."""
        r = self.tool("import_images", paths=[path])["images"][0]
        if "imgid" not in r:
            raise DarktableError(r.get("error") or "darktable can't open this file")
        if not keep_edit:
            self.tool("reset_history", imgid=r["imgid"])
        self.tool("image_stats", input={"imgid": r["imgid"]}, width=64, height=64)
        return r["imgid"], self.tool("get_history", imgid=r["imgid"])

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()


def gpu_name(log, start=0):
    """The graphics card darktable says it uses in its -d opencl output, in the file log from start on. Blank when it says
    that it uses none."""
    with open(log, "rb") as f:
        f.seek(start)
        text = f.read().decode("utf-8", "replace")
    if re.search("FINALLY.* NOT ", text):
        return ""
    found = re.search(r"\[opencl_init\]\s+\d+\s+'(.+)'", text)
    return found.group(1) if found else "a graphics card"


class Photo:
    """One photo open in every worker, always rendered as defaults + a complete stack. allowed names the only darktable
    modules a stack may set. With like, another Photo of the same picture, a stack goes on top of the edit in the
    photo's sidecar instead, and like tells the defaults."""

    def __init__(self, servers, path, allowed, like=None):
        self.allowed = allowed
        self.servers = servers
        with ThreadPoolExecutor(len(servers)) as ex:
            opened = list(ex.map(lambda s: s.open(path, like is not None), servers))
        self.ids = [o[0] for o in opened]
        self.base = opened[0][1]
        self.n = len(self.base)
        self.fields = like.fields if like else {e["operation"]: e["fields"] for e in self.base}

    def render(self, stack, size, worker=0):
        for e in stack:
            if e["operation"] not in self.allowed:
                raise DarktableError(f"module {e['operation']} isn't on the allowed list")
        png = self.servers[worker].tool("render", input={"imgid": self.ids[worker]}, width=size, height=size,
                                        history_end=self.n, stack=stack)
        return np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), dtype=np.float32) / 255.0

    def render_many(self, stacks, size):
        k = len(self.servers)
        out = [None] * len(stacks)

        def run(w):
            for i in range(w, len(stacks), k):
                out[i] = self.render(stacks[i], size, w)
        with ThreadPoolExecutor(k) as ex:
            list(ex.map(run, range(k)))
        return out


def write_edit(writer, path, stack, allowed, layers=()):
    """Have darktable write stack to the sidecar beside path, then add layers, exposures limited to masks (see
    xmp_masks.py). writer is a Server that writes sidecars; it is closed, which finishes the file. Returns how many
    history steps are darktable's defaults."""
    try:
        photo = Photo([writer], path, allowed)
        photo.render(stack, 200)
    finally:
        writer.close()
    if layers:
        with open(path + ".xmp", encoding="utf-8", newline="") as f:
            text = f.read()
        text = xmp_masks.add_exposures(text, layers)
        with open(path + ".xmp", "w", encoding="utf-8", newline="") as f:
            f.write(text)
    return photo.n
