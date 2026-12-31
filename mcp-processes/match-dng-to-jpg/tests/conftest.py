"""A display for the tests of the window. They are skipped where there is none."""
import os
import subprocess
import time

import pytest


# >>> copied from gui/testing.py block gui-testing
def _display_works() -> bool:
    """Whether Tk can open a window on $DISPLAY (always true on Windows)."""
    try:
        import tkinter
        tkinter.Tk().destroy()
        return True
    except Exception:
        return False


@pytest.fixture(scope="session", autouse=True)
def display():
    """Make sure the GUI tests have a display: use $DISPLAY if it works, otherwise start Xvfb (and openbox, if
    installed) on :99. Tests marked gui are skipped when neither is possible. To test at 150% display scaling, start
    Xvfb :98 -screen 0 3000x1800x24 -dpi 144 yourself and run the tests with DISPLAY=:98."""
    procs = []
    if os.name == "posix" and not (os.environ.get("DISPLAY") and _display_works()):
        os.environ["DISPLAY"] = os.environ.get("DISPLAY") or ":99"
        try:
            procs.append(subprocess.Popen(["Xvfb", os.environ["DISPLAY"], "-screen", "0", "1920x1200x24"],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            time.sleep(1.5)
            procs.append(subprocess.Popen(["openbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            time.sleep(1)
        except FileNotFoundError:
            pass
    ok = _display_works()
    yield ok
    for p in reversed(procs):
        p.terminate()


@pytest.fixture(autouse=True)
def _skip_gui_without_display(request, display):
    """Skip a test marked gui when there is no display to run it on."""
    if request.node.get_closest_marker("gui") and not display:
        pytest.skip("no display available")


def settle(app, jobs=(), timeout: float = 10.0):
    """Let pending redraws finish: process events until every attribute named in jobs is None (a scheduled job has
    run), or the timeout passes."""
    end = time.time() + timeout
    while time.time() < end:
        app.update()
        if all(getattr(app, job, None) is None for job in jobs):
            break
        time.sleep(0.02)
    app.update()


def click(widget, x: int = 5, y: int = 5):
    """Click a widget with real events, so a test covers its bindings: press, then release, as a user would. A
    button's invoke() skips the press, so it doesn't test logic that runs on press."""
    widget.update()
    widget.event_generate("<Enter>", x=x, y=y)
    widget.event_generate("<ButtonPress-1>", x=x, y=y)
    widget.update()
    widget.event_generate("<ButtonRelease-1>", x=x, y=y)
    widget.update()


def drag_column_edge(tree, col: str, dx: int):
    """Drag the right edge of a Treeview column's heading ("#0" for the tree column) dx pixels with real events, as the
    user resizes a column. Widths set in code don't count as the user's where an app keeps only those (block
    dialog-layout)."""
    tree.update()
    x = 0
    for c in (["#0"] if "tree" in str(tree.cget("show")) else []) + list(tree["columns"]):
        x += int(tree.column(c, "width"))
        if c == col:
            break
    tree.event_generate("<ButtonPress-1>", x=x, y=5)
    tree.event_generate("<B1-Motion>", x=x + dx, y=5)
    tree.event_generate("<ButtonRelease-1>", x=x + dx, y=5)
    tree.update()


def double_click_column_edge(tree, col: str):
    """Double-click the right edge of a Treeview column's heading with real events, as the user asks for a column to
    fit (block dialog-layout)."""
    tree.update()
    x = 0
    for c in (["#0"] if "tree" in str(tree.cget("show")) else []) + list(tree["columns"]):
        x += int(tree.column(c, "width"))
        if c == col:
            break
    for _ in range(2):
        tree.event_generate("<ButtonPress-1>", x=x, y=5)
        tree.event_generate("<ButtonRelease-1>", x=x, y=5)
    tree.update()


def pending_jobs(app) -> list:
    """The after jobs still queued in the app's Tcl interpreter, as (id, script) pairs. After closing there must be
    none: a job left behind runs with its command gone and prints "invalid command name"."""
    ids = app.tk.splitlist(app.tk.call("after", "info"))
    return [(i, app.tk.call("after", "info", i)) for i in ids]


def is_gray(app, color) -> bool:
    """Whether a Tk color is a true neutral gray (R = G = B)."""
    r, g, b = app.winfo_rgb(color)
    return r == g == b
# <<< copied from gui/testing.py block gui-testing


@pytest.fixture
def h():
    """The helpers above, which test files can't import from here."""
    return type("Helpers", (), {name: staticmethod(f) for name, f in
                                (("settle", settle), ("click", click), ("pending_jobs", pending_jobs), ("is_gray", is_gray))})
