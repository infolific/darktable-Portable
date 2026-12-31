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
        problem = path_problem(path, required[option])
        if problem:
            fail(f"{problem} ({option})")
    return paths


def path_problem(path: str, kind: str) -> str:
    """What is wrong with a path that has to be a "file", a "folder" or a "new folder", blank when nothing is."""
    if kind == "new folder" or (os.path.isdir if kind == "folder" else os.path.isfile)(path):
        return ""
    return f"there is no {kind} at {path}"


def check_quotes(parser, option: str, value):
    """Windows reads the \\" at the end of "D:\\Photos\\" as a quotation mark inside the path, which then swallows the
    options after it. No path can hold a quotation mark, so say what happened."""
    if isinstance(value, str) and '"' in value:
        parser.error(f'{option}: leave out the backslash before the closing quotation mark ("D:\\Photos", not '
                     '"D:\\Photos\\")')


class NoPython(RuntimeError):
    """There is no Python here with the modules that are needed; says what to do."""


def find_python(modules) -> str:
    """The Python a process's own work runs with: the one in the package, else the one running now, if it has the
    modules it needs (import names)."""
    if os.path.isfile(BUNDLED_PYTHON):
        return BUNDLED_PYTHON
    missing = [m for m in modules if importlib.util.find_spec(m) is None]
    if missing:
        raise NoPython(f"this Python has no {' or '.join(missing)}. Install NumPy and Pillow, or use the packaged zip, which "
                       "has its own Python")
    return sys.executable


def python_for(modules) -> str:
    """find_python for a launching script: ends the run when there is none."""
    try:
        return find_python(modules)
    except NoPython as exc:
        fail(str(exc))


def window_python() -> str:
    """The Python that can show a window: the package's, else the one running now. NoPython when neither can. A package's
    python folder from before there was a window has no Tkinter, and git pull doesn't replace that folder."""
    folder = os.path.dirname(BUNDLED_PYTHON)
    if os.path.isfile(BUNDLED_PYTHON) and os.path.isfile(os.path.join(folder, "DLLs", "_tkinter.pyd")):
        return BUNDLED_PYTHON
    # Linux packages can have Pillow without its ImageTk; each name needs the ones before it to be looked up
    if all(importlib.util.find_spec(m) for m in ("tkinter", "_tkinter", "PIL", "PIL.ImageTk")):
        return sys.executable
    if os.path.isfile(BUNDLED_PYTHON):
        raise NoPython(f"the Python in {folder} is from before there was a window. Replace that folder with the python folder "
                       "from the latest zip")
    raise NoPython("a window needs a Python with Tkinter and Pillow. Install them, or use the packaged zip, which has its own "
                   "Python")
