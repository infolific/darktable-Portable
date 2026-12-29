"""Assembles the Windows zip: this app plus a private copy of Python, NumPy and Pillow. Usage: build.py <pkg folder> <out.zip>"""
import hashlib, io, os, sys, urllib.request, zipfile
PARTS = [
    ("https://api.nuget.org/v3-flatcontainer/python/3.13.17/python.3.13.17.nupkg", "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5", "py"),
    ("numpy==2.6.0", "7fb5108428ca11eee17d8323ffaa75a9e3b27dcf5a24d59195eaecbbc7a7a6a3", "whl"), ("pillow==13.0.0", "9dda0788a9932776a75d8bcc020076edc308ce2508b51f6739a45e3158b3fc42", "whl")]
SKIP = ("Lib/ensurepip", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/test", "Lib/venv", "Lib/site-packages", "include", "libs", "Scripts", "Tools", "DLLs/tcl", "DLLs/tk", "DLLs/_tkinter", "tcl")
def get(u):
    if "==" in u:
        import json
        n, v = u.split("==")
        fs = json.load(urllib.request.urlopen(f"https://pypi.org/pypi/{n}/{v}/json"))["urls"]
        u = next(f["url"] for f in fs if f["filename"].endswith("cp313-cp313-win_amd64.whl"))
    return urllib.request.urlopen(u).read()
def main(pkg, out):
    root = "Match DNG to JPG/"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for d, ds, fs in os.walk(pkg):
            ds[:] = [x for x in ds if x != "__pycache__"]
            for f in fs:
                b = open(os.path.join(d, f), "rb").read().replace(b"\r\n", b"\n")
                if f.endswith((".cmd", ".txt")): b = b.replace(b"\n", b"\r\n")
                z.writestr(root + os.path.relpath(os.path.join(d, f), pkg).replace(os.sep, "/"), b)
        for u, sha, kind in PARTS:
            b = get(u); h = hashlib.sha256(b).hexdigest()
            if h != sha: raise SystemExit(f"{u}: unexpected checksum {h}")
            with zipfile.ZipFile(io.BytesIO(b)) as s:
                for n in s.namelist():
                    if n.endswith("/"): continue
                    if kind == "py":
                        if not n.startswith("tools/") or n[6:].startswith(SKIP): continue
                        t = "python/" + n[6:]
                    else:
                        if "/tests/" in n: continue
                        t = "python/Lib/site-packages/" + n
                    z.writestr(root + t, s.read(n))
    print(out, round(os.path.getsize(out) / 1e6, 1), "MB")
main(*sys.argv[1:3])
