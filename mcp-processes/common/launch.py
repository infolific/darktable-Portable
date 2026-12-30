"""What the launching scripts have in common: checking the paths they are given and choosing the Python to run with."""
from __future__ import annotations

import importlib.util
import os
import sys

from app_base import fail

BUNDLED_PYTHON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "python", "python.exe")


def checked_paths(parser, args, required: dict) -> dict:
    """The full path of each required option, as {option: path}. required maps an option (--photo-folder-path) to
    "file", "folder" or "new folder" (created later if it isn't there). An option left out, or a quotation mark in a path, is a command-line mistake; a path with
    nothing there ends the run with exit code 1."""
    given = {option: getattr(args, option[2:].replace("-", "_")) for option in required}
    missing = [option for option, path in given.items() if not path]
    if missing:
        parser.error("these options are needed: " + ", ".join(missing))
    for option, path in vars(args).items():
        check_quotes(parser, "--" + option.replace("_", "-"), path)
    paths = {option: os.path.abspath(path) for option, path in given.items()}
    for option, path in paths.items():
        if required[option] == "new folder":
            continue
        if not (os.path.isdir if required[option] == "folder" else os.path.isfile)(path):
            fail(f"there is no {required[option]} at {path} ({option})")
    return paths


def check_quotes(parser, option: str, value):
    """Windows reads the \\" at the end of "D:\\Photos\\" as a quotation mark inside the path, which then swallows the
    options after it. No path can hold a quotation mark, so say what happened."""
    if isinstance(value, str) and '"' in value:
        parser.error(f'{option}: leave out the backslash before the closing quotation mark ("D:\\Photos", not '
                     '"D:\\Photos\\")')


def python_for(modules) -> str:
    """The Python a process's server runs with: the one in the package, else the one running now, if it has the
    modules the server needs (import names)."""
    if os.path.isfile(BUNDLED_PYTHON):
        return BUNDLED_PYTHON
    missing = [m for m in modules if importlib.util.find_spec(m) is None]
    if missing:
        fail(f"this Python has no {' or '.join(missing)}. Install NumPy and Pillow, or use the packaged zip, which has "
             "its own Python")
    return sys.executable
