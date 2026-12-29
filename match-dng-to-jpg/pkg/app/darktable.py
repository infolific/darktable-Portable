"""Talks to darktable-mcp over stdio. Everything runs on an in-memory library."""
import base64
import io
import json
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

import imaging

# The only darktable modules this tool will ever set (darktable.info's standard workflow).
ALLOWED = {"exposure", "channelmixerrgb", "temperature", "agx", "toneequal", "colorbalancergb", "crop",
           "ashift", "demosaic", "contrastntexture", "atrous", "lens", "denoiseprofile"}


class DarktableError(RuntimeError):
    pass


class Server:
    def __init__(self, exe, temp, log, write_xmp=None):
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
        # OpenCL is off because the language model fills the graphics card.
        cmd = [exe, "--core", "--configdir", dirs["config"], "--cachedir", dirs["cache"], "--tmpdir", dirs["tmp"],
               "--library", ":memory:", "--disable-opencl",
               "--conf", "write_sidecar_files=" + (write_xmp or "never"),
               "--conf", "plugins/darkroom/workflow=scene-referred (AgX)"]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=env,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "match-dng", "version": "1"}})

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

    def open(self, path):
        r = self.tool("import_images", paths=[path])["images"][0]
        if "imgid" not in r:
            raise DarktableError(r.get("error") or "darktable can't open this file")
        self.tool("reset_history", imgid=r["imgid"])
        self.tool("image_stats", input={"imgid": r["imgid"]}, width=64, height=64)
        return r["imgid"], self.tool("get_history", imgid=r["imgid"])

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            self.p.kill()


class Photo:
    """One DNG open in every worker, always rendered as defaults + a complete stack."""

    def __init__(self, servers, path):
        self.servers = servers
        with ThreadPoolExecutor(len(servers)) as ex:
            opened = list(ex.map(lambda s: s.open(path), servers))
        self.ids = [o[0] for o in opened]
        self.base = opened[0][1]
        self.n = len(self.base)
        self.fields = {e["operation"]: e["fields"] for e in self.base}

    def render(self, stack, size, worker=0):
        for e in stack:
            if e["operation"] not in ALLOWED:
                raise DarktableError(f"module {e['operation']} isn't on the allowed list")
        png = self.servers[worker].tool("render", input={"imgid": self.ids[worker]}, width=size, height=size,
                                        history_end=self.n, stack=stack)
        return imaging.arr(Image.open(io.BytesIO(png)).convert("RGB"))

    def render_many(self, stacks, size):
        k = len(self.servers)
        out = [None] * len(stacks)

        def run(w):
            for i in range(w, len(stacks), k):
                out[i] = self.render(stacks[i], size, w)
        with ThreadPoolExecutor(k) as ex:
            list(ex.map(run, range(k)))
        return out
