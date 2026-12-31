#!/usr/bin/env python3
"""Builds the Windows zip: every process, common/ and one private copy of Python with Tkinter, NumPy, Pillow and rawpy,
in the same layout as this repository. Needs the zstandard package. Usage: build_zip.py --output-file-path FILE"""
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

import zstandard

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "common"))
from app_base import ArgumentParser, fail, note  # noqa: E402

PYTHON = ("https://api.nuget.org/v3-flatcontainer/python/3.13.17/python.3.13.17.nupkg",
          "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5")
WHEELS = (("numpy", "2.6.0", "7fb5108428ca11eee17d8323ffaa75a9e3b27dcf5a24d59195eaecbbc7a7a6a3"),
          ("pillow", "13.0.0", "9dda0788a9932776a75d8bcc020076edc308ce2508b51f6739a45e3158b3fc42"),
          ("rawpy", "0.28.0", "5dddd07b8c126402962f75562a66f94b30ee554405d5b4ae4d4ca2dbad8c5aca"))
# The Python above comes without Tkinter, which the windows need. conda-forge has it built for the same version of Python:
# (package, checksum, {folder or file in it: where it goes in python/})
CONDA = "https://conda.anaconda.org/conda-forge/win-64/"
TKINTER = ((CONDA + "python-3.13.17-h254dcb4_100_cp313.conda", "fa09467a115086d94019559501cab0f5653405333e5d7bbedaeabf98a1afec3f",
            {"DLLs/_tkinter.pyd": "DLLs/_tkinter.pyd", "Lib/tkinter/": "Lib/tkinter/"}),
           (CONDA + "tk-8.6.13-h967ab96_4.conda", "f19618a3a82cc483dacf1c70a30367ee7b0c7e71b90f1f80e14feff44fbd3688",
            {"Library/bin/tcl86t.dll": "DLLs/tcl86t.dll", "Library/bin/tk86t.dll": "DLLs/tk86t.dll",
             "Library/bin/zlib1.dll": "DLLs/zlib1.dll", "Library/lib/tcl8.6/": "tcl/tcl8.6/", "Library/lib/tk8.6/": "tcl/tk8.6/",
             "Library/lib/tcl8/": "tcl/tcl8/"}))
SITE = "mcp-processes/python/Lib/site-packages/"
# parts of Python no process needs
SKIP = ("Lib/ensurepip", "Lib/idlelib", "Lib/tkinter", "Lib/turtledemo", "Lib/test", "Lib/venv", "Lib/site-packages",
        "include", "libs", "Scripts", "Tools")
# files of the repository that aren't for users
NOT_PACKED = ("tests", "tools", ".gitignore", "pytest.ini")


def download(url, sha):
    """The file at url as an open zip, once its SHA-256 is the expected one."""
    data = urllib.request.urlopen(url).read()
    found = hashlib.sha256(data).hexdigest()
    if found != sha:
        fail(f"{url}: unexpected checksum {found}")
    return zipfile.ZipFile(io.BytesIO(data))


def conda_files(url, sha, wanted):
    """(name in python/, content) of the wanted files of a conda package: a zip with a compressed tar in it."""
    with download(url, sha) as part:
        packed = part.read(next(n for n in part.namelist() if n.startswith("pkg-")))
    found = set()
    with tarfile.open(fileobj=io.BytesIO(zstandard.ZstdDecompressor().stream_reader(packed).read())) as tar:
        for member in tar:
            source = next((w for w in wanted if member.name == w or w.endswith("/") and member.name.startswith(w)), None)
            if source and member.isfile() and "/demos/" not in member.name and "__pycache__" not in member.name:
                found.add(source)
                yield wanted[source] + member.name[len(source):], tar.extractfile(member).read()
    if found != set(wanted):
        fail(f"{url}: no {', '.join(sorted(set(wanted) - found))}")


def wheel_url(name, version):
    """Where PyPI keeps a package's wheel for this Python on 64-bit Windows."""
    files = json.load(urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json"))["urls"]
    return next(f["url"] for f in files if f["filename"].endswith("cp313-cp313-win_amd64.whl"))


def own_files():
    """(name in the zip, content) of the files git tracks here, without tests and tools."""
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, stdout=subprocess.PIPE).stdout
    for name in filter(None, listed.decode("utf-8").split("\0")):
        if any(part in NOT_PACKED for part in name.split("/")):
            continue
        with open(os.path.join(ROOT, *name.split("/")), "rb") as fh:
            data = fh.read()
        if not name.endswith(".ico"):
            data = data.replace(b"\r\n", b"\n")
        if name.endswith(".txt"):
            data = data.replace(b"\n", b"\r\n")
        yield name, data


def main():
    """Build the zip at --output-file-path."""
    parser = ArgumentParser("Build MCP processes zip", description=__doc__)
    parser.add_argument("--output-file-path", metavar="FILE", help="needed: the zip to write")
    args = parser.parse_args()
    if not args.output_file_path:
        parser.error("--output-file-path is needed")
    with zipfile.ZipFile(args.output_file_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in own_files():
            z.writestr("mcp-processes/" + name, data)
        with download(*PYTHON) as part:
            for n in part.namelist():
                if n.startswith("tools/") and not n.endswith("/") and not n[6:].startswith(SKIP):
                    z.writestr("mcp-processes/python/" + n[6:], part.read(n))
        for url, sha, wanted in TKINTER:
            for name, data in conda_files(url, sha, wanted):
                z.writestr("mcp-processes/python/" + name, data)
        for name, version, sha in WHEELS:
            with download(wheel_url(name, version), sha) as part:
                for n in part.namelist():
                    if not n.endswith("/") and "/tests/" not in n:
                        z.writestr(SITE + n, part.read(n))
                        # rawpy needs Microsoft's C++ library, which not every computer has. NumPy brings it, renamed.
                        if n.startswith("numpy.libs/msvcp140"):
                            z.writestr(SITE + "rawpy/msvcp140.dll", part.read(n))
    note(f"{args.output_file_path}: {os.path.getsize(args.output_file_path) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
