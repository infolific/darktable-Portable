"""The window of Match DNG to JPG (--gui TRUE): every option, the photos they choose, the matching as it goes, and the report.

It has no rules of its own about photos. selection.py picks them, compare.py plans the cleanup, estimate.py tells the time and
editor.py, started as it is without a window, does the matching. The list of photos goes to it through session.py."""
from __future__ import annotations

import argparse
import copy
import importlib
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import ImageTk

import compare
import dark_filter
import estimate
import selection
import session
import sidecar
import thumbnails
from app_base import Settings, number, setup_working_folder, usage_error
from gui_base import (APP_ID, BG, INK, MUTED, PANEL, RAISED, RULE, RULE2, Background, DarkStyleMixin, DialogLayout,
                      TableFilters, TablePane, Tooltip, WindowLock, WindowMixin, add_copy_menu, ask_folder, ask_open_file,
                      make_dpi_aware, number_of, number_sort_key, set_windows_app_user_model_id)
from launch import NoPython, find_python, path_problem
from report import Report
from selection import ALONE, LATER, MATCHED, OUTSIDE, PERMISSION, READY, UNCLEAR, UNDATED

launcher = importlib.import_module("match-dng-to-jpg")      # an import statement can't name it: it has hyphens
APP_NAME = launcher.APP_NAME
SETTINGS_FILE = APP_ID + ".ini"

# the options in the window, by their names in the command line's arguments
PATHS = ("working_folder_path", "darktable_mcp_file_path", "photo_folder_path")
TEXTS = ("start_date", "end_date", "maximum_photos", "compare_looks")
CHOICES = ("light", "color", "detail")
SWITCHES = ("use_gpu", "include_subfolders", "redo_matched", "replace_existing_edits")
OPTIONS = PATHS + TEXTS + CHOICES + SWITCHES
PLAIN = "as the JPG"

# what a text field has to hold, and what it is called when it doesn't
CHECKS = {"start_date": (selection.iso_date, "The first day"), "end_date": (selection.iso_date, "The last day"),
          "maximum_photos": (number(1, 1000000, int), "The maximum of photos"),
          "compare_looks": (compare.looks_list, "The versions to compare")}

MISSING = "missing"
LEFT_OUT = {MATCHED: "Matched before", LATER: "Past the maximum", OUTSIDE: "Outside the dates", UNDATED: "No capture date",
            ALONE: "No JPG with this name", UNCLEAR: "Several files with this name", MISSING: "No such DNG file"}
CAN_BE_ADDED = (MATCHED, LATER, OUTSIDE, UNDATED)       # left out by the choices, but it could be matched
NO_RECORD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "no working folder", "none.json")


class Row:
    """A photo in the list: what the choices say about it (state, why), and what came of it in this window (result)."""

    def __init__(self, iid, dng):
        self.iid, self.dng, self.jpg, self.state, self.why = iid, dng, "", READY, ""
        self.taken, self.result, self.picture = "", "", None
        self.shown = None       # what the list shows now, so that only what changes is drawn


class PhotoList(TablePane):
    """The photos of the folder, each with a check box: checked ones will be matched."""

    LAYOUT_KEY = "photos"
    ARROW_COLOR = MARK_COLOR = MUTED
    FIT_MAX = 620                   # the names are long, and share their column with the picture
    THUMB, BOX = (64, 44), 14       # logical pixels

    def __init__(self, parent, app):
        super().__init__(parent, app, bg=BG)
        self.thumb, self.box = app.px(*self.THUMB), app.px(self.BOX)
        self.rows, self.order = {}, []      # by the row's id; the ids in folder order
        self.ids = {}                       # DNG -> its row's id, the same for as long as the window is open
        self.only_checked = False
        self._pictures = {}
        self._see_job = None
        st = ttk.Style(app)
        # no triangle and no indent: it is a flat list, whose first column can show a picture
        st.layout("Photos.Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Treeitem.image", {"side": "left", "sticky": ""}), ("Treeitem.text", {"side": "left", "sticky": ""})]})])
        st.configure("Photos.Treeview", rowheight=self.thumb[1] + app.px(8), indent=0)
        st.map("Photos.Treeview", background=[("selected", RULE)], foreground=[("selected", INK)])
        self.tree = ttk.Treeview(self, style="Photos.Treeview", columns=("status", "taken", "details"), show="tree headings",
                                 selectmode="extended")
        for col, text in (("#0", "Photo"), ("status", "What happens"), ("taken", "Taken"), ("details", "Edits it has")):
            self.tree.heading(col, text=text, anchor="w")
            self.tree.column(col, anchor="w", stretch=col == "details")     # what gives way when there is no room
        self.tree.tag_configure("on", background=RAISED, foreground=INK)
        self.tree.tag_configure("off", foreground=MUTED)
        self.track_columns("list", self.tree)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        across = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=lambda *at: (bar.set(*at), self.look()), xscrollcommand=across.set)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.tree.grid(row=0, column=0, sticky="nsew")
        bar.grid(row=0, column=1, sticky="ns")
        across.grid(row=1, column=0, sticky="ew")
        self.empty = ttk.Label(self.tree, style="Muted.TLabel", background=PANEL, justify="center")
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<Double-Button-1>", self._open)
        self.tree.bind("<space>", self._space)

    def _fit_widths(self, tree, col, rows, font):
        """The first column also holds the check box and the picture."""
        more = self.thumb[0] + self.box * 5 // 2 + self.app.px(4) if col == "#0" else 0
        return [width + more for width in super()._fit_widths(tree, col, rows, font)]

    def fit_texts(self, tree, col):
        """What these columns show later has its room from the start."""
        return ["Will be matched again"] if col == "status" else ["2026-12-31 23:59:59"] if col == "taken" else []

    def fill(self, photos, message=""):
        """Show these selection.Photo in place of what is there. message is for an empty list."""
        old, self.rows, self.order = self.rows, {}, []
        for photo in photos:
            iid = self.ids.setdefault(photo.dng, f"p{len(self.ids)}")
            row = self.rows[iid] = old.get(iid) or Row(iid, photo.dng)
            row.jpg, row.state, row.why = photo.jpg, photo.state, photo.why
            self.order.append(iid)
        gone = [iid for iid in old if iid not in self.rows]
        if gone:
            self.tree.delete(*gone)
        for key in [key for key in self._pictures if key[0] in gone]:
            del self._pictures[key]
        if message:
            self.empty.configure(text=message)
            self.empty.place(relx=0.5, rely=0.4, anchor="center")
        else:
            self.empty.place_forget()

    def refresh(self):
        """Draw the rows that changed, and show all of them or the checked ones."""
        for iid in self.order:
            self.draw(self.rows[iid])
        wanted = [iid for iid in self.order if not self.only_checked or self.app.checked(self.rows[iid])]
        if set(self.tree.get_children("")) != set(wanted) or self.tree._sort["col"] is None:
            self.tree.set_children("", *wanted)
        self.rows_changed(self.tree)
        self.look()

    def draw(self, row):
        """Show a row as it is now."""
        app = self.app
        on, box = app.checked(row), app.can_check(row)
        name = selection.shown(row.dng, app.shown_folder)
        now = (name, app.status_of(row), row.taken, row.result or row.why, on, box, row.picture is not None)
        if row.shown == now:
            return
        options = {"text": "  " + name, "values": now[1:4], "tags": ("on" if on else "off",),
                   "image": self._image(row, "" if not box else "on" if on else "off")}
        if self.tree.exists(row.iid):
            self.tree.item(row.iid, **options)
        else:
            self.tree.insert("", "end", row.iid, **options)
        row.shown = now

    def _image(self, row, state):
        """The row's picture for Tk. Rows without a thumbnail share theirs."""
        key = (row.iid if row.picture else "", state)
        if key not in self._pictures:
            self._pictures[key] = ImageTk.PhotoImage(thumbnails.with_box(row.picture, self.thumb, self.box, state), master=self)
        return self._pictures[key]

    def look(self):
        """Soon, ask for the pictures of the rows on screen."""
        if self._see_job is None and not self.app._closing:
            self._see_job = self.after(60, self._ask_for_pictures)

    def _ask_for_pictures(self):
        self._see_job = None
        rows, seen = [], set()
        for y in range(0, self.tree.winfo_height() + self.thumb[1], self.thumb[1]):
            iid = self.tree.identify_row(y)
            if iid and iid not in seen:
                seen.add(iid)
                rows.append(self.rows[iid])
        self.app.loader.want([(r.dng, r.jpg) for r in rows if r.jpg and r.picture is None])

    def _click(self, e):
        """A click on a check box checks or unchecks the photo, and all selected ones when it is one of them."""
        iid = self.tree.identify_row(e.y)
        scrolled = self.tree.xview()[0] * sum(int(self.tree.column(c, "width")) for c in ("#0", "taken", "status", "details"))
        if self.tree.identify_region(e.x, e.y) != "tree" or not iid or e.x + scrolled > self.box * 2:
            return None
        chosen = self.tree.selection()
        self.app.check([self.rows[i] for i in (chosen if iid in chosen else (iid,))], not self.app.checked(self.rows[iid]))
        return "break"

    def _space(self, _e):
        rows = [self.rows[i] for i in self.tree.selection()]
        if rows:
            self.app.check(rows, not all(self.app.checked(r) for r in rows if self.app.can_check(r)))
        return "break"

    def _open(self, e):
        """A double-click on a photo opens its JPG in the usual program."""
        iid = self.tree.identify_row(e.y)
        if iid and self.tree.identify_region(e.x, e.y) in ("tree", "cell") and self.rows[iid].jpg:
            self.app.open_file(self.rows[iid].jpg)


class ReportTable(TableFilters, TablePane):
    """The report as a table that sorts by a click on a heading and filters by a right-click on one."""

    LAYOUT_KEY = "report"
    ARROW_COLOR = MARK_COLOR = INK
    FILTER_DROPDOWN, SEARCH_DROPDOWN = dark_filter.FilterDropDown, dark_filter.SearchDropDown
    NUMBER_DROPDOWN = dark_filter.NumberDropDown
    # columns with few different values, which a filter lists
    VALUES = (estimate.RUN, estimate.FOLDER, estimate.RESULT, estimate.LOOK, estimate.RESOLUTION, estimate.CARD)

    def __init__(self, parent, app):
        super().__init__(parent, app, bg=BG)
        self.tree = self.built = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.down = ttk.Scrollbar(self, orient="vertical")
        self.across = ttk.Scrollbar(self, orient="horizontal")
        self.down.grid(row=0, column=1, sticky="ns")
        self.across.grid(row=1, column=0, sticky="ew")
        self.empty = ttk.Label(self, style="Muted.TLabel", text="Nothing in the report yet")
        self.empty.grid(row=0, column=0)

    def fill(self, lines):
        """Show these lines of the report, the newest first."""
        names = list(dict.fromkeys(name for line in lines for name in line))
        numbers = [n for n in names if n not in self.VALUES and self._is_number([line.get(n, "") for line in lines])]
        if not lines:
            if self.tree:
                self.tree.delete(*self.filter_rows(self.tree))
                self.tree.grid_remove()
            self.empty.grid()
            return
        if self.built != (names, numbers):
            self._build(names, numbers)
        self.empty.grid_remove()
        self.tree.grid()
        self.tree.delete(*self.filter_rows(self.tree))
        for i, line in enumerate(reversed(lines)):
            iid = f"r{i}"
            cells = {col: line.get(name, "") for col, name in self.columns.items()}
            self.tree.insert("", "end", iid, values=list(cells.values()))
            for name in numbers:
                self.set_sort_key(self.tree, self.ids[name], iid, number_sort_key(line.get(name, "")) if line.get(name) else None)
            size = [int(n) for n in re.findall(r"\d+", line.get(estimate.RESOLUTION, ""))]
            if len(size) == 2:
                self.set_sort_key(self.tree, self.ids[estimate.RESOLUTION], iid, size[0] * size[1])
            self.filter_row(self.tree, iid, cells)

    @staticmethod
    def _is_number(cells):
        filled = [c for c in cells if c]
        return bool(filled) and all(number_of(c) is not None for c in filled)

    def _build(self, names, numbers):
        """Make the table for these columns. The report can have columns that a person added."""
        if self.tree:
            self.save_layout()
            self.tree.destroy()
        self.columns, self.ids = {}, {}
        for name in names:
            col = re.sub(r"\W+", "_", name.lower()).strip("_") or "column"
            while col in self.columns:
                col += "_"
            self.columns[col], self.ids[name] = name, col
        self.tree = tree = ttk.Treeview(self, columns=list(self.columns), show="headings", yscrollcommand=self.down.set,
                                        xscrollcommand=self.across.set)
        for col, name in self.columns.items():
            side = "e" if name in numbers else "w"
            tree.heading(col, text=name, anchor=side)
            tree.column(col, anchor=side)
        self.track_columns("table", tree)
        values = [self.ids[n] for n in names if n in self.VALUES]
        self.track_filters(tree, values, number_columns=[self.ids[n] for n in numbers],
                           search_columns=[self.ids[n] for n in names if n not in self.VALUES and n not in numbers])
        tree.grid(row=0, column=0, sticky="nsew")
        self.down.configure(command=tree.yview)
        self.across.configure(command=tree.xview)
        self.built = (names, numbers)


class CleanUpDialog(DialogLayout, tk.Toplevel):
    """What the cleanup would do to each photo that has several versions, and the button to do it."""

    LAYOUT_KEY = "cleanup"
    ARROW_COLOR = MARK_COLOR = MUTED

    def __init__(self, app, chosen, start):
        tk.Toplevel.__init__(self, app, bg=BG)
        self.app, self.start = app, start
        self.init_layout()
        self.title("Clean up looks")
        self.transient(app)
        P, ready = app.px, len(chosen.plans[compare.READY])
        head = ttk.Frame(self, padding=P(12, 12, 12, 8))
        head.pack(fill="x")
        ttk.Label(head, style="H3.TLabel", text=f"{estimate.count(ready)} will be cleaned up" if ready else
                  "There is nothing to clean up").pack(anchor="w")
        ttk.Label(head, style="Muted.TLabel", justify="left", wraplength=P(700), text=(
            "For each photo, one version is kept: the one with the word keep in its name in darktable, or the only one left. "
            "All versions are copied to xmp-backups first. Close darktable before you start.")).pack(anchor="w", pady=P(4, 0))
        foot = ttk.Frame(self, padding=P(12, 8, 12, 12))
        foot.pack(side="bottom", fill="x")
        self.go = ttk.Button(foot, text=f"Clean up {estimate.count(ready)}", style="Solid.TButton" if ready else "TButton",
                             command=self.accept)
        self.go.pack(side="right")
        self.go.state(["!disabled" if ready else "disabled"])
        ttk.Button(foot, text="Cancel" if ready else "Close", command=self.destroy).pack(side="right", padx=P(0, 6))
        body = ttk.Frame(self, padding=P(12, 0, 12, 0))
        body.pack(fill="both", expand=True)
        self.tree = tree = ttk.Treeview(body, columns=("photo", "state", "what"), show="headings")
        for col, text in (("photo", "Photo"), ("state", "What happens"), ("what", "Versions")):
            tree.heading(col, text=text, anchor="w")
            tree.column(col, anchor="w")
        self.track_columns("plans", tree)
        bar = ttk.Scrollbar(body, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        tree.tag_configure("on", background=RAISED)
        tree.tag_configure("off", foreground=MUTED)
        for text, plans in (("Will be cleaned up", chosen.plans[compare.READY]), ("Past the maximum", chosen.later),
                            ("Nothing picked yet", chosen.plans[compare.WAITING]), ("Needs a look", chosen.plans[compare.STUCK]),
                            ("Nothing to do", chosen.plans[compare.DONE])):
            for plan in plans:
                tree.insert("", "end", values=(chosen.name(plan), text, plan.why),
                            tags=("on" if plan.state == compare.READY and plan not in chosen.later else "off",))
        w, h = P(900, 520)
        self.place_window(w, h, app.winfo_rootx() + (app.winfo_width() - w) // 2, app.winfo_rooty() + P(80))
        self.bind("<Escape>", lambda e: self.destroy())
        self.wait_visibility()
        self.grab_set()
        self.go.focus_set()

    def accept(self):
        """The person said yes."""
        self.destroy()
        self.start()


class Runner:
    """editor.py at work: its output as it comes, and how to end it."""

    def __init__(self, command, folder):
        self.lines = queue.Queue()
        self.process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        encoding="utf-8", errors="replace", bufsize=1,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.reader = threading.Thread(target=self._read, name="editor output", daemon=True)
        self.reader.start()

    def _read(self):
        with self.process.stdout as out:
            for line in out:
                self.lines.put(line.rstrip("\n"))

    def ended(self) -> bool:
        """Whether it is over and all of its output has been read."""
        return self.process.poll() is not None and not self.reader.is_alive() and self.lines.empty()

    def kill(self):
        """End it now, with the darktables it started."""
        if self.process.poll() is not None:
            return
        if os.name == "nt":
            try:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.process.pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
            except (OSError, subprocess.SubprocessError):
                pass
        try:
            self.process.kill()
        except OSError:
            pass


class Run:
    """How far a run is."""

    def __init__(self, runner, link, photos):
        self.runner, self.link, self.photos = runner, link, photos
        self.number, self.of, self.dng, self.step = 0, len(photos), "", "Starting"
        self.began = time.monotonic()       # the current photo
        self.left = self.this = 0.0         # seconds expected: for all that is left, and for the current photo
        self.counts = {}                    # result -> how many photos
        self.stopping = False


class App(WindowMixin, DarkStyleMixin, tk.Tk):
    """The window. The options panel feeds collect(), whose answer goes through selection.py on a thread; the list then shows
    what came out, and what the person checked or unchecked by hand on top of that."""

    GEOMETRY = (1560, 1000)
    MINSIZE = (1200, 860)
    # (settings key, paned window, whether it is the size of the pane before the divider, default, the least before, after)
    SPLITS = (("left_width", "across", True, 400, 370, 640), ("bottom_height", "updown", False, 260, 480, 150))
    TYPING_MS, POLL_MS = 300, 60

    def __init__(self, args, settings=None, lock=None):
        super().__init__()
        self._init_window(settings or Settings(None))
        self.title(APP_NAME)
        self.configure(bg=BG)
        self._setup_style()
        ttk.Style(self).configure("Horizontal.TProgressbar", background=INK, troughcolor=RAISED, bordercolor=RULE2, lightcolor=INK,
                                  darkcolor=INK, thickness=self.px(8))
        self.background = Background(self)
        self.lock = lock
        self.working = ""           # the working folder in use, once it was entered
        self.files = args.dng_file_paths        # only these DNGs, as --dng-file-paths has them
        self.shown_folder = ""      # the photo folder that names in the list are shown from
        self.by_hand = {}           # DNG -> whether the person checked it, against what the choices say
        self.facts = self.facts_for = None
        self.args = None            # the last choices without a mistake in them
        self.problem = ""
        self.run = None
        self.cleaning = False
        self.close_after_run = False
        self.told = queue.Queue()   # lines about the cleanup, from its thread
        self.guess = ""
        self.warnings = []
        self._refresh_job = self._estimate_job = self._poll_job = self._fit_job = self._hold_job = self._chip_job = None
        self._hold = True
        self._when_ready = None     # what waits for the photos to be up to date
        self.vars = {name: (tk.BooleanVar if name in SWITCHES else tk.StringVar)(self) for name in OPTIONS}
        self.defaults = launcher.make_parser().parse_args([])
        self._build()
        self.loader = thumbnails.Loader(self.photos.thumb)
        self._fill_in(args)
        self._restore_window()
        for var in self.vars.values():
            var.trace_add("write", lambda *_: self.changed())
        self.use_working_folder(args.working_folder_path, loaded=True)
        self.bind_window_configure(self._track_geometry)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<F5>", lambda e: self.rescan())
        self._poll()
        self.refresh()

    # ---------------------------------------------------------------- building the window
    def _build(self):
        P = self.px
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.inputs = []            # what can't be changed during a run
        self.choosers = []          # what doesn't count while there is a list of DNGs
        top = ttk.Frame(self, padding=P(12, 10, 12, 8))
        top.grid(row=0, column=0, sticky="ew")
        self._build_top(top)
        main = ttk.Frame(self, padding=P(12, 0, 12, 0))
        main.grid(row=1, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(0, weight=1)
        self.updown = ttk.PanedWindow(main, orient="vertical")
        self.updown.grid(row=0, column=0, sticky="nsew")
        self.across = ttk.PanedWindow(self.updown, orient="horizontal")
        left, right = ttk.Frame(self.across, padding=P(0, 4, 8, 4)), ttk.Frame(self.across, padding=P(8, 4, 0, 4))
        bottom = ttk.Frame(self.updown, padding=P(0, 6, 0, 0))
        self.across.add(left, weight=0)
        self.across.add(right, weight=1)
        self.updown.add(self.across, weight=1)
        self.updown.add(bottom, weight=0)
        self._build_options(left)
        self._build_photos(right)
        self._build_bottom(bottom)
        foot = ttk.Frame(self)
        foot.grid(row=2, column=0, sticky="ew")
        if self._is_admin():
            self.title(f"Administrator: {APP_NAME}")
            admin = ttk.Label(foot, text="⛨ Administrator", font=self.f_small_b, padding=P(12, 4, 12, 8))
            admin.pack(side="right")
            Tooltip(admin, "Whatever this window starts or changes has administrator rights too. Start it normally to drop them.")
        self.status = ttk.Label(foot, style="Small.TLabel", padding=P(12, 4, 12, 8))
        self.status.pack(side="left", fill="x", expand=True)
        add_copy_menu(self.status)

    @staticmethod
    def _is_admin() -> bool:
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            return False

    def _path_field(self, parent, name, browse, tip):
        """A field for a path with its Browse button, not placed yet."""
        entry = ttk.Entry(parent, textvariable=self.vars[name], width=12)
        button = ttk.Button(parent, text="Browse…", command=browse)
        Tooltip(entry, tip)
        self.inputs += [entry, button]
        return entry, button

    def _switch(self, parent, name, text, tip):
        """A check box for an option."""
        box = ttk.Checkbutton(parent, text=text, variable=self.vars[name])
        Tooltip(box, tip)
        self.inputs.append(box)
        return box

    def _build_top(self, top):
        """What isn't about the photos: the working folder, darktable and the graphics card."""
        P = self.px
        self.entries = {}
        fields = (("working_folder_path", "Working folder", lambda: self.browse_folder("working_folder_path", "Working folder"),
                   "Everything that is written goes here, except the edits.\n• The record of edits made, the report, backups, logs and "
                   "what this window remembers.\n• Use the same one every time: without its record, earlier matches count as edits "
                   "made by hand."),
                  ("darktable_mcp_file_path", "darktable MCP file", self.browse_mcp,
                   "darktable-mcp.exe, in the App\\darktable\\bin folder of darktable Portable. Matching needs it."))
        for i, (name, text, browse, tip) in enumerate(fields):
            ttk.Label(top, text=text, style="Muted.TLabel").grid(row=0, column=3 * i, padx=P(0 if not i else 18, 8))
            self.entries[name], button = self._path_field(top, name, browse, tip)
            self.entries[name].grid(row=0, column=3 * i + 1, sticky="ew")
            button.grid(row=0, column=3 * i + 2, padx=P(6, 0))
            top.columnconfigure(3 * i + 1, weight=1, uniform="paths")
        for event in ("<FocusOut>", "<Return>"):
            self.entries["working_folder_path"].bind(event, lambda e: self.use_working_folder(self.path("working_folder_path")), add="+")
        self._switch(top, "use_gpu", "Use the graphics card",
                     "darktable uses the graphics card for large renders, once it has shown that it gives the same picture as the "
                     "processor.").grid(row=0, column=6, padx=P(18, 0))

    def _build_options(self, left):
        """Which photos, and what is done to them."""
        P = self.px
        left.columnconfigure(1, weight=1)
        at = [0]

        def place(widget, label="", chooser=False, pady=(0, 8)):
            """The next row: a control beside its label, or across the panel."""
            if label:
                ttk.Label(left, text=label, style="Muted.TLabel").grid(row=at[0], column=0, sticky="w", padx=P(0, 10), pady=P(*pady))
                widget.grid(row=at[0], column=1, sticky="ew", pady=P(*pady))
            else:
                widget.grid(row=at[0], column=0, columnspan=2, sticky="ew", pady=P(*pady))
            at[0] += 1
            if chooser:
                self.choosers += [w for w in [widget, *widget.winfo_children()] if not isinstance(w, (ttk.Label, ttk.Frame))]

        place(ttk.Label(left, text="Photos to match", style="H3.TLabel"), pady=(0, 8))
        row = ttk.Frame(left)
        row.columnconfigure(0, weight=1)
        self.entries["photo_folder_path"], button = self._path_field(
            row, "photo_folder_path", lambda: self.browse_folder("photo_folder_path", "Folder with the DNGs and their JPGs"),
            "The folder with the DNGs and their JPGs. Each edit is saved beside its DNG.")
        self.entries["photo_folder_path"].grid(row=0, column=0, sticky="ew")
        button.grid(row=0, column=1, padx=P(6, 0))
        place(row, "Photo folder")
        place(self._switch(left, "include_subfolders", "Include subfolders", "Also the photos in the folders inside it."), chooser=True)
        row = ttk.Frame(left)
        for column, (name, text) in enumerate((("start_date", ""), ("end_date", "to"))):
            if text:
                ttk.Label(row, text=text, style="Muted.TLabel").grid(row=0, column=1, padx=P(8, 8))
            entry = self.entries[name] = ttk.Entry(row, textvariable=self.vars[name], width=11)
            entry.grid(row=0, column=2 * column, sticky="ew")
            row.columnconfigure(2 * column, weight=1)
            self.inputs.append(entry)
            Tooltip(entry, "Only photos taken from the first day to the last, both included.\n• Written YYYY-MM-DD.\n• By the capture "
                           "date in the DNG.\n• Blank: no limit.")
        place(row, "Taken", chooser=True)
        entry = self.entries["maximum_photos"] = ttk.Entry(left, textvariable=self.vars["maximum_photos"], width=8, justify="right")
        self.inputs.append(entry)
        Tooltip(entry, "At most this many photos, in the order of their names (blank: all). Those that need no question come first.")
        place(entry, "Maximum photos", chooser=True)
        entry.grid_configure(sticky="w")
        place(self._switch(left, "redo_matched", "Redo photos matched before", "Take them in again, instead of leaving them out."),
              chooser=True, pady=(0, 14))

        place(ttk.Label(left, text="Processing", style="H3.TLabel"), pady=(0, 8))
        tips = {"light": "bright: lighter, with the brightest parts protected.\nopen shadows: lifts dark areas and leaves the rest alone.\n"
                         "moody: a bit darker, with deeper shadows and calmer color.",
                "color": "vivid: stronger colors, mostly the weaker ones.\nwarm: a little more yellow.\ncool: a little more blue.",
                "detail": "crisp: sharper than the JPG, with more local contrast. Brings out noise too.\nsoft: gentler fine detail, for people."}
        row = ttk.Frame(left)
        self.looks = {}
        for i, name in enumerate(CHOICES):
            ttk.Label(row, text=name.capitalize(), style="Muted.TLabel").grid(row=0, column=i, sticky="w")
            box = self.looks[name] = ttk.Combobox(row, textvariable=self.vars[name], state="readonly", width=9,
                                                  values=(PLAIN,) + compare.LOOKS["--" + name])
            box.grid(row=1, column=i, sticky="ew", padx=P(0, 6 if i < 2 else 0))
            row.columnconfigure(i, weight=1, uniform="looks")
            Tooltip(box, "A look to add once the photo matches its JPG.\n\n" + tips[name])
            self.inputs.append(box)
        place(row)
        row = ttk.Frame(left)
        row.columnconfigure(0, weight=1)
        entry = self.entries["compare_looks"] = ttk.Entry(row, textvariable=self.vars["compare_looks"], width=12)
        entry.grid(row=0, column=0, sticky="ew")
        self.add_look = ttk.Button(row, text="Add look", command=self.add_to_comparison)
        self.add_look.grid(row=0, column=1, padx=P(6, 0))
        self.inputs += [entry, self.add_look]
        Tooltip(entry, "Several versions of each photo to choose from: the plain match, and one for each look in this list.\n• Commas "
                       "separate the versions: moody, vivid + crisp.\n• Blank: one version.\n• Then pick one in darktable's duplicate "
                       "manager, and use Clean up looks.")
        Tooltip(self.add_look, "Adds the light, color and detail chosen above as one more version.")
        place(row, "Compare")
        self.look_note = ttk.Label(left, style="Small.TLabel", wraplength=P(330), justify="left")
        place(self.look_note)
        place(self._switch(left, "replace_existing_edits", "Replace edits made by hand without asking",
                           "For photos edited by hand, or by something that can't be told. The old XMP files are backed up first.\n"
                           "• Off: you are asked when you click Start."))
        self.problem_label = ttk.Label(left, style="B.TLabel", wraplength=P(350), justify="left")
        place(self.problem_label)
        add_copy_menu(self.problem_label)
        left.bind("<Configure>", self._wrap_notes)

    def _wrap_notes(self, e):
        for label in (self.look_note, self.problem_label):
            label.configure(wraplength=max(200, e.width - self.px(16)))

    def _build_photos(self, right):
        """The list of photos, what will happen to them, and the buttons that do it."""
        P = self.px
        right.columnconfigure(0, weight=1)
        right.rowconfigure(3, weight=1)
        head = ttk.Frame(right)
        head.grid(row=0, column=0, sticky="ew")
        self.start_btn = ttk.Button(head, text="Start matching", style="Solid.TButton", command=self.start)
        self.stop_btn = ttk.Button(head, text="Stop", command=self.stop)
        self.clean_btn = ttk.Button(head, text="Clean up looks…", command=self.plan_clean_up)
        for button, tip in ((self.start_btn, "Matches the checked photos and saves the edits beside them."),
                            (self.stop_btn, lambda: "Ends the matching now. The photo it is working on isn't saved."
                             if self.run and self.run.stopping else "Stops once the photo it is working on is saved."),
                            (self.clean_btn, "Keeps the version you picked of each photo made with Compare, and removes the others.\n"
                                             "• Shows what it will do, and asks first.\n• The photo folder, subfolders, dates and maximum "
                                             "count. The check boxes don't.")):
            button.pack(side="right", padx=P(6, 0))
            Tooltip(button, tip)
        self.summary = ttk.Label(head, style="H3.TLabel")
        self.summary.pack(side="left")
        self.time_label = ttk.Label(right, style="Small.TLabel")
        self.time_label.grid(row=1, column=0, sticky="ew", pady=P(4, 8))
        add_copy_menu(self.time_label)
        bar = ttk.Frame(right)
        bar.grid(row=2, column=0, sticky="ew", pady=P(0, 6))
        self.show = tk.StringVar(self, self.settings.get_str("view", "photos", "all", ("all", "checked")))
        for value, text in (("all", "All photos"), ("checked", "Checked only")):
            ttk.Radiobutton(bar, text=text, value=value, variable=self.show, style="Seg.Toolbutton", command=self._show_changed).pack(side="left")
        self.all_btn = ttk.Button(bar, text="Check all", command=lambda: self.check(self.photos.rows.values(), True))
        self.none_btn = ttk.Button(bar, text="Uncheck all", command=lambda: self.check(self.photos.rows.values(), False))
        self.reset_btn = ttk.Button(bar, text="Undo my checks", command=self.reset_checks)
        self.rescan_btn = ttk.Button(bar, text="Rescan", command=self.rescan)
        self.unlist_btn = ttk.Button(bar, text="Whole folder", command=self.drop_list)
        for button, gap, tip in ((self.all_btn, 14, "Checks every photo that can be matched, also those that the choices on the left leave out."),
                                 (self.none_btn, 6, "Unchecks every photo."),
                                 (self.reset_btn, 6, "Goes back to the photos that the choices on the left pick."),
                                 (self.rescan_btn, 6, "Looks at the folder again (F5).")):
            button.pack(side="left", padx=P(gap, 0))
            Tooltip(button, tip)
        Tooltip(self.unlist_btn, "Only the DNGs given with --dng-file-paths are listed now. Lists the whole photo folder instead.")
        self.photos = PhotoList(right, self)
        self.photos.only_checked = self.show.get() == "checked"
        self.photos.grid(row=3, column=0, sticky="nsew")

    def _build_bottom(self, bottom):
        """The two tabs: the matching as it goes, and the report."""
        P = self.px
        bottom.columnconfigure(0, weight=1)
        bottom.rowconfigure(1, weight=1)
        bar = ttk.Frame(bottom)
        bar.grid(row=0, column=0, sticky="ew", pady=P(0, 6))
        self.tab = tk.StringVar(self, "now")
        for value, text in (("now", "Current processing"), ("report", "Report")):
            ttk.Radiobutton(bar, text=text, value=value, variable=self.tab, style="Seg.Toolbutton", command=self._tab_changed).pack(side="left")
        self.report_bar = ttk.Frame(bar)
        self.excel_btn = ttk.Button(self.report_bar, text="Open in Excel", command=self.open_report)
        self.excel_btn.pack(side="right", padx=P(6, 0))
        self.unfilter_btn = ttk.Button(self.report_bar, text="Clear filters", command=lambda: self.report.clear_all_filters())
        self.unfilter_btn.pack(side="right")
        self.report_note = ttk.Label(self.report_bar, style="Small.TLabel")
        self.report_note.pack(side="left", padx=P(12, 0))

        self.now = ttk.Frame(bottom)
        self.now.grid(row=1, column=0, sticky="nsew")
        self.now.columnconfigure(0, weight=1)
        self.now.rowconfigure(2, weight=1)
        self.doing = ttk.Label(self.now, style="B.TLabel", text="Nothing is running")
        self.doing.grid(row=0, column=0, sticky="w")
        self.left_label = ttk.Label(self.now, style="Small.TLabel")
        self.left_label.grid(row=0, column=1, sticky="e", padx=P(12, 0))
        add_copy_menu(self.doing)
        self.progress = ttk.Progressbar(self.now, style="Horizontal.TProgressbar", maximum=1.0)
        self.progress.grid(row=1, column=0, columnspan=2, sticky="ew", pady=P(6, 6))
        holder = ttk.Frame(self.now)
        holder.grid(row=2, column=0, columnspan=2, sticky="nsew")
        holder.columnconfigure(0, weight=1)
        holder.rowconfigure(0, weight=1)
        self.output = tk.Text(holder, height=4, wrap="word", bg=PANEL, fg=INK, bd=0, highlightthickness=0, padx=P(8), pady=P(6),
                              font=self.f_small, state="disabled", selectbackground=INK, selectforeground=BG, inactiveselectbackground=RULE2)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=self.output.yview)
        self.output.configure(yscrollcommand=scroll.set)
        self.output.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        self.report = ReportTable(bottom, self)
        self.report.bind("<<FiltersChanged>>", lambda e: self._tell_report())
        self.report_lines = 0

    # ---------------------------------------------------------------- the options
    def _fill_in(self, args):
        """Fill the fields: what was given on the command line, else what the window had last time. A launcher may pass every
        option, so one that is at its default counts as not given."""
        for name, var in self.vars.items():
            given, default = getattr(args, name), getattr(self.defaults, name)
            if name in SWITCHES:
                var.set(bool(given) if given not in ("", default) else self.settings.get_bool("options", name, bool(default)))
            else:
                choices = (PLAIN,) + compare.LOOKS["--" + name] if name in CHOICES else None
                text = str(given) if given not in ("", default) else self.settings.get_str("options", name, str(default), choices)
                var.set(text)

    def path(self, name) -> str:
        """The path in a field, without the quotation marks that Windows copies with one."""
        text = self.vars[name].get().strip().strip('"').strip()
        return os.path.abspath(text) if text else ""

    def collect(self):
        """(the options as the command line would have them, what is wrong with them). Conflicts are settled as they are there."""
        args = copy.copy(self.defaults)
        problems = []
        for name, var in self.vars.items():
            value = var.get()
            if name in PATHS:
                value = self.path(name)
            elif name in CHECKS:
                check, label = CHECKS[name]
                try:
                    value = check(value.strip())
                except argparse.ArgumentTypeError as exc:
                    problems.append(f"{label}: {exc}")
            setattr(args, name, value)
        args.dng_file_paths = self.files
        args.working_folder_path = self.working
        if not problems:
            launcher.settle_conflicts(args)
        return args, problems[0] if problems else ""

    def changed(self):
        """An option changed: apply it once the typing pauses."""
        if self._closing:
            return
        self._cancel_job("_refresh_job")
        self._refresh_job = self.after(self.TYPING_MS, self.refresh)

    def use_working_folder(self, path, loaded=False):
        """Work with this folder from now on: its record, its report, and what the window had last time. loaded: the settings
        were read already."""
        if path == self.working or self.run or self.cleaning:
            return
        self.working = path
        if not loaded:
            if self.lock:
                self.lock.release()
                self.lock = None
            there = bool(path) and os.path.isdir(path)
            before, self.settings = self.settings, Settings(path if there else None, SETTINGS_FILE)
            if there:
                self.lock, other = lock_folder(path)
                if other:
                    self.say(f"⚠ Another window is using {path}. Don't match in both at the same time.")
                args, _ = self.collect()
                self._fill_in(args)
            else:
                self.settings.cp = before.cp        # goes into the new folder once there is one
        if self.settings.problem:
            self.say("⚠ " + self.settings.problem)
        self.facts = None
        self.changed()
        self.load_report()

    def browse_folder(self, name, title):
        """Pick a folder for a field."""
        chosen = ask_folder(self, title, self.path(name))
        if chosen:
            self.vars[name].set(chosen)
            if name == "working_folder_path":
                self.use_working_folder(self.path(name))

    def browse_mcp(self):
        """Pick darktable-mcp.exe."""
        chosen = ask_open_file(self, "darktable-mcp.exe", self.path("darktable_mcp_file_path"),
                               (("darktable MCP server", "darktable-mcp*.exe"), ("Programs", "*.exe")))
        if chosen:
            self.vars["darktable_mcp_file_path"].set(chosen)

    def add_to_comparison(self):
        """Move the looks chosen in the three lists into the versions to compare."""
        names = [self.vars[name].get() for name in CHOICES if self.vars[name].get() != PLAIN]
        if not names:
            self.say("Choose a light, color or detail first")
            return
        field = self.vars["compare_looks"]
        text = ", ".join(filter(None, [field.get().strip().strip(","), " + ".join(names)]))
        try:
            field.set(compare.looks_list(text))
        except argparse.ArgumentTypeError as exc:
            self.say(f"⚠ {exc}")
            return
        for name in CHOICES:
            self.vars[name].set(PLAIN)

    # ---------------------------------------------------------------- the photos
    def rescan(self):
        """Look at the folder and the edits again."""
        self.facts = None
        self.refresh()

    def refresh(self):
        """Apply the options to the photos, on a thread: a folder can be large, or on a disk that sleeps."""
        self._cancel_job("_refresh_job")
        args, self.problem = self.collect()
        self._show_problem()
        if self.problem or self.run:
            self._when_ready = None
            self._update_buttons()
            return
        self.args = args
        for_, facts = (args.photo_folder_path, self.working), self.facts
        if self.facts_for != for_:
            facts = None

        def work():
            warnings = []
            now = facts or selection.Facts(sidecar.Ledger(os.path.join(self_working, "edited-by-this-tool.json") if self_working else NO_RECORD,
                                                          warnings.append))
            folder = args.photo_folder_path
            if folder and not os.path.isdir(folder):
                return now, None, f"There is no folder at {folder}", warnings
            if not folder and launcher.needs_photo_folder(args):
                return now, None, "Choose the photo folder on the left", warnings
            chosen = selection.Selection(folder, now.ledger, bool(args.include_subfolders), bool(args.redo_matched), args.start_date,
                                         args.end_date, args.maximum_photos or 0, bool(args.replace_existing_edits), args.dng_file_paths, now)
            return now, chosen, "" if chosen.photos or chosen.missing else "There are no DNGs in this folder", warnings
        self_working = self.working

        def done(result, error):
            if error:
                self.facts = None
                self.photos.fill([], f"⚠ {error}")
            else:
                self.facts, chosen, message, warnings = result
                self.facts_for, self.shown_folder = for_, args.photo_folder_path
                for text in warnings:
                    self.say("⚠ " + text)
                photos = chosen.photos + [selection.Photo(dng, "", MISSING) for dng in chosen.missing] if chosen else []
                self.photos.fill(photos, message)
                self.loader.times_of([r.dng for r in self.photos.rows.values() if not r.taken and r.state != MISSING], self.facts)
            self.photos.refresh()
            self.show_choice()
            then, self._when_ready = self._when_ready, None
            if then and self.facts:
                then()
        if not self.background.start("photos", work, done) and not self.photos.rows:
            self.photos.fill([], "Looking at the photos…")

    def can_check(self, row) -> bool:
        """Whether a photo can be matched at all. Without a JPG of its own it can't."""
        return bool(row.jpg)

    def picked(self, row) -> bool:
        """Whether the choices on the left take the photo."""
        return row.state in (READY, PERMISSION)

    def checked(self, row) -> bool:
        """Whether the photo will be matched: what the person said, else what the choices say."""
        return self.can_check(row) and self.by_hand.get(row.dng, self.picked(row))

    def check(self, rows, on):
        """The person checks or unchecks photos."""
        if self.run or self.cleaning:
            return
        for row in rows:
            if self.can_check(row):
                self.by_hand[row.dng] = on
                if self.picked(row) == on:
                    del self.by_hand[row.dng]
        self.photos.refresh()
        self.show_choice()

    def reset_checks(self):
        """Forget what was checked and unchecked by hand."""
        self.by_hand.clear()
        self.photos.refresh()
        self.show_choice()

    def drop_list(self):
        """Go from the DNGs given on the command line to the whole folder."""
        self.files = ""
        self.refresh()

    def chosen(self) -> list:
        """The rows that are checked, in folder order."""
        return [self.photos.rows[iid] for iid in self.photos.order if self.checked(self.photos.rows[iid])]

    def status_of(self, row) -> str:
        """What happens to a photo, in the list."""
        if self.run and row.dng in self.run.photos:
            if row.dng == self.run.dng:
                return "Matching now"
            return row.result.split(":")[0] if row.result else "Waiting"
        if not self.checked(row):
            return LEFT_OUT.get(row.state, "Unchecked by you")
        if row.state == PERMISSION:
            return "Will be matched" if self.vars["replace_existing_edits"].get() else "Will ask you first"
        return "Will be matched again" if row.state == MATCHED or row.why == "last edited by this tool" else "Will be matched"

    def _show_changed(self):
        self.photos.only_checked = self.show.get() == "checked"
        self.photos.refresh()

    def show_choice(self):
        """Tell how many photos are checked, and soon how long they take."""
        chosen, there = self.chosen(), len([r for r in self.photos.rows.values() if r.state != MISSING])
        if not self.run:
            self.summary.configure(text=f"{len(chosen)} of {there} photos will be matched" if there else "No photos")
            self.guess = ""
            self.time_label.configure(text=" ")
            self._cancel_job("_estimate_job")
            if chosen:
                self._estimate_job = self.after(120, self.tell_time)
        if self.files:
            self.unlist_btn.pack(side="left", padx=self.px(6, 0))
        else:
            self.unlist_btn.pack_forget()
        versions = self.args.compare_looks.count(",") + 1 if self.args and self.args.compare_looks else 0
        self.look_note.configure(text=f"Each photo gets the plain match and {versions} more version{'s' * (versions > 1)}. Light, color and "
                                      "detail don't count." if versions else "To compare looks, choose one above and click Add look.")
        self._update_buttons()

    def tell_time(self):
        """Estimate how long the checked photos take, from the report, on a thread."""
        self._estimate_job = None
        photos, args, working = [r.dng for r in self.chosen()], self.args, self.working

        def work():
            guess = launcher.time_estimate(working, args, photos, lambda text: None)
            text = f"{estimate.duration(guess.seconds())}, done {estimate.finish(guess.seconds())} ({guess.basis()})"
            return text[0].upper() + text[1:]

        def done(text, error):
            if not self.run:
                self.guess = "" if error else text
                self.time_label.configure(text=self.guess or " ")
        self.background.start("estimate", work, done)

    def _show_problem(self):
        text = self.problem
        if not text and self.args and self.vars["start_date"].get().strip() > self.vars["end_date"].get().strip() != "":
            text = "The first day is after the last one, so they are swapped."
        self.problem_label.configure(text="⚠ " + text if text else "")

    def _update_buttons(self):
        """What can be clicked and changed now."""
        busy = bool(self.run) or self.cleaning
        on = lambda yes, *widgets: [w.state(["!disabled" if yes else "disabled"]) for w in widgets]
        on(not busy, *self.inputs)
        on(not busy and not self.files, *self.choosers)
        on(not busy and bool(self.photos.rows), self.all_btn, self.none_btn)
        on(not busy and bool(self.by_hand), self.reset_btn)
        on(not busy, self.rescan_btn, self.unlist_btn)
        on(not busy and not self.problem and bool(self.chosen()), self.start_btn)
        on(not busy and not self.problem, self.clean_btn)
        on(bool(self.run), self.stop_btn)
        self.start_btn.configure(style="Solid.TButton" if not busy and not self.problem and self.chosen() else "TButton")
        self.stop_btn.configure(text="Stop now" if self.run and self.run.stopping else "Stop")

    # ---------------------------------------------------------------- matching
    def say(self, text):
        """A message in the status bar."""
        self.status.configure(text=text, foreground=INK if text.startswith("⚠") else MUTED)

    def show_callback_error(self, message, details):
        """A mistake in this code (WindowMixin) goes to the status bar, and in full to the output."""
        self.say(message)
        self.write(details)

    def write(self, text):
        """Add a line to the output of the current processing."""
        at_end = self.output.yview()[1] > 0.999
        self.output.configure(state="normal")
        self.output.insert("end", text + "\n")
        self.output.configure(state="disabled")
        if at_end:
            self.output.see("end")

    def ask(self, kind, text) -> object:
        """A question in a window of its own. kind: "yesno", or "yesnocancel", whose answer can be None."""
        return getattr(messagebox, "ask" + kind)(APP_NAME, text, parent=self, default="no")

    def needed(self, *names) -> bool:
        """Whether the paths that something needs are there. Tells about the first that isn't, and goes to its field."""
        kinds = {"working_folder_path": ("the working folder", "new folder"), "photo_folder_path": ("the photo folder", "folder"),
                 "darktable_mcp_file_path": ("darktable-mcp.exe", "file")}
        for name in names:
            label, kind = kinds[name]
            path = self.path(name)
            problem = path_problem(path, kind) if path else f"choose {label} first"
            if problem:
                self.say(f"⚠ {problem[0].upper()}{problem[1:]}")
                self.entries[name].focus_set()
                return False
        return True

    def start(self):
        """Match the checked photos, once the person agreed where edits would be replaced."""
        self.use_working_folder(self.path("working_folder_path"))
        self.when_ready(self._start)

    def _start(self):
        if self.run or self.cleaning or self.problem or not self.chosen() or not self.needed("working_folder_path", "darktable_mcp_file_path"):
            return
        rows, args, facts = self.chosen(), self.args, self.facts
        self.start_btn.state(["disabled"])

        def work():
            """Who made the edits that these photos have at this moment."""
            for row in rows:
                facts.forget(row.dng)
            return [row.dng for row in rows if facts.kind(row.dng)[0] in sidecar.NEED_PERMISSION]

        def done(asked, error):
            self._update_buttons()
            if error:
                self.say(f"⚠ {error}")
                return
            replace = asked
            if asked and not args.replace_existing_edits:
                answer = self.ask("yesnocancel", selection.permission_question(asked, args.photo_folder_path))
                if answer is None:
                    return
                replace = asked if answer else []
            self.launch([row.dng for row in rows], replace, args)
        self.background.start("start", work, done)

    def when_ready(self, action):
        """Do something with the photos once an option that was typed just before is applied."""
        if self._refresh_job or not self.facts:
            self._when_ready = action
            self.refresh()
        elif self.background.busy("photos"):
            self._when_ready = action
        else:
            action()

    def launch(self, photos, replace, args):
        """Start editor.py for these photos."""
        if self.run or self._closing:
            return
        args = copy.copy(args)
        args.dng_file_paths = args.start_date = args.end_date = args.maximum_photos = ""       # the list says it all
        args.replace_existing_edits = False
        try:
            folder = self.set_up_working_folder()
            link = session.Session(tempfile.mkdtemp(prefix="window-", dir=os.path.join(folder, "tmp")))
            link.write(photos, replace)
            paths = {"--darktable-mcp-file-path": args.darktable_mcp_file_path, "--photo-folder-path": args.photo_folder_path}
            command = launcher.editor_command(paths, folder, args, find_python(launcher.EDITOR_NEEDS), session_folder_path=link.folder)
            runner = Runner(command, folder)
        except (OSError, NoPython) as exc:
            self.say(f"⚠ The matching couldn't start: {exc}")
            return
        for row in self.photos.rows.values():
            row.result = ""
        self.run = Run(runner, link, dict.fromkeys(photos))
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.configure(state="disabled")
        self.tab.set("now")
        self._tab_changed()
        self.summary.configure(text=f"Matching {estimate.count(len(photos))}")
        self.time_label.configure(text=" ")
        self.say("")
        self.photos.refresh()
        self._update_buttons()

    def set_up_working_folder(self) -> str:
        """Make the working folder, if it isn't there yet, and use it."""
        new = not os.path.isdir(self.working)
        folder = setup_working_folder(self.working)
        if new or not self.settings.path:
            kept, self.settings = self.settings.cp, Settings(folder, SETTINGS_FILE)
            self.settings.cp = kept
            if not self.lock:
                self.lock, _ = lock_folder(folder)
        return folder

    def stop(self):
        """Stop after the current photo; on a second click, now."""
        run = self.run
        if not run:
            return
        if not run.stopping:
            run.stopping = True
            try:
                run.link.ask_to_stop()
            except OSError as exc:
                self.say(f"⚠ {exc}")
            self.show_progress()
            self._update_buttons()
        elif self.ask("yesno", "Stop now? The photo it is working on won't be saved. The ones before it are.") and self.run is run:
            run.runner.kill()

    def _poll(self):
        """Take in what threads and the editing step have to tell."""
        self._poll_job = self.after(self.POLL_MS, self._poll)       # first, so that a mistake below doesn't end it
        self._take_pictures()
        while not self.told.empty():
            self.write(self.told.get())
        if self.lock:
            while not self.lock.messages.empty():
                self.come_forward(self.lock.messages.get())
        run = self.run
        if run:
            while not run.runner.lines.empty():
                line = run.runner.lines.get()
                event = session.parse(line)
                if event:
                    self._take_event(event)
                else:
                    self.write(line)
            self.show_progress()
            if run.runner.ended():
                self.finish_run()

    def _take_pictures(self):
        """Show thumbnails and capture times that were read, a few at a time."""
        for _ in range(40):
            try:
                kind, dng, found = self.loader.found.get_nowait()
            except queue.Empty:
                return
            row = self.photos.rows.get(self.photos.ids.get(dng, ""))
            if row:
                if kind == "picture":
                    row.picture = found or False
                else:
                    row.taken = found
                self.photos.draw(row)

    def _take_event(self, event):
        """Something the editing step told about a photo."""
        run, what = self.run, event["event"]
        if what == "photo":
            run.number, run.of, run.dng, run.step = event["number"], event["of"], event["dng"], "Starting"
            run.left, run.this, run.began = event["seconds"], event["this"], time.monotonic()
            iid = self.photos.ids.get(run.dng, "")
            if self.photos.tree.exists(iid) and iid in self.photos.tree.get_children(""):
                self.photos.tree.see(iid)
        elif what == "step":
            run.step = event["what"]
        elif what == "done":
            run.counts[event["result"]] = run.counts.get(event["result"], 0) + 1
            run.dng = "" if run.dng == event["dng"] else run.dng
            row = self.photos.rows.get(self.photos.ids.get(event["dng"], ""))
            if row:     # "saved PXL_1.dng.xmp, difference 9.1 -> 2.0" has its first part in the status
                row.result = event["result"] + ": " + re.sub(r"^(saved .*?, |skipped, |not saved, )", "", event["text"])
            self.load_report()
        if what != "step":
            for row in self.photos.rows.values():
                self.photos.draw(row)

    def show_progress(self):
        """The line and the bar about the current photo."""
        run = self.run
        now = time.monotonic() - run.began
        name = f"Photo {run.number} of {run.of}: {selection.shown(run.dng, self.shown_folder)}. " if run.dng else ""
        text = f"{name}{run.step}, {int(now // 60)}:{int(now % 60):02d}"
        self.doing.configure(text=text + (". Stopping after this photo" if run.stopping else ""))
        done = sum(run.counts.values())
        part = min(0.95, now / run.this) if run.dng and run.this else 0
        self.progress.configure(value=(done + part) / max(1, len(run.photos)))
        left = max(0, run.left - now)
        self.left_label.configure(text=f"{estimate.duration(left)} left, done {estimate.finish(left)}" if run.dng and not run.stopping else "")

    def finish_run(self):
        """The editing step has ended."""
        run, self.run = self.run, None
        code, saved = run.runner.process.returncode, run.counts.get(estimate.SAVED, 0)
        others = [f"{word.lower()} {n}" for word, n in run.counts.items() if word != estimate.SAVED]
        rest = len(run.photos) - sum(run.counts.values())
        text = ", ".join([f"Saved {saved}"] + others + ([f"not started {rest}"] if rest else [])) + "."
        if rest and not run.stopping:
            text = f"⚠ The matching ended early (exit code {code}). {text} The output says why."
        self.doing.configure(text=text)
        self.left_label.configure(text="")
        self.progress.configure(value=0 if rest else 1)
        self.say(text)
        shutil.rmtree(run.link.folder, ignore_errors=True)
        for dng in run.photos:
            row = self.photos.rows.get(self.photos.ids.get(dng, ""))
            if row and row.result:
                self.by_hand.pop(dng, None)
        self.load_report()
        self.rescan()
        if self.close_after_run:
            self._on_close()

    # ---------------------------------------------------------------- cleaning up looks
    def plan_clean_up(self):
        """Work out what the cleanup would do, and show it."""
        self.use_working_folder(self.path("working_folder_path"))
        self.when_ready(self._plan_clean_up)

    def _plan_clean_up(self):
        needed = ["working_folder_path"] + (["photo_folder_path"] if launcher.needs_photo_folder(self.collect()[0]) else [])
        if self.run or self.cleaning or self.problem or not self.needed(*needed):
            return
        args, working = copy.copy(self.args), self.working

        def work():
            paths = {"--working-folder-path": working, "--photo-folder-path": args.photo_folder_path}
            return launcher.plan_clean_up(paths, args, sidecar.Ledger(os.path.join(working, "edited-by-this-tool.json")))

        def done(chosen, error):
            if error:
                self.say(f"⚠ {error}")
            elif not self.run and not self._closing:
                self.say("")
                CleanUpDialog(self, chosen, lambda: self.clean_up(chosen))
        if not self.background.start("plan", work, done):
            self.say("Looking at the versions…")

    def clean_up(self, chosen):
        """Do what the plan says, on a thread."""
        self.cleaning = True
        self.tab.set("now")
        self._tab_changed()
        self.doing.configure(text="Cleaning up looks")
        self._update_buttons()

        def work():
            if launcher.darktable_is_open():
                raise RuntimeError(launcher.CLOSE_DARKTABLE)
            return launcher.run_clean_up(self.working, chosen, self.told.put)

        def done(failed, error):
            self.cleaning = False
            ready = len(chosen.plans[compare.READY])
            text = str(error)[:1].upper() + str(error)[1:] if error else f"Cleaned up {ready - failed}, failed {failed}."
            self.doing.configure(text=text)
            self.say("⚠ " + text if error or failed else text)
            self.rescan()
        self.background.start("clean up", work, done, save=True)

    # ---------------------------------------------------------------- the report
    def _tab_changed(self):
        report = self.tab.get() == "report"
        for widget, shown in ((self.now, not report), (self.report, report)):
            if shown:
                widget.grid(row=1, column=0, sticky="nsew")
            else:
                widget.grid_remove()
        if report:
            self.report_bar.pack(side="left", fill="x", expand=True)
            self.load_report()
        else:
            self.report_bar.pack_forget()

    def load_report(self):
        """Read the report again, on a thread."""
        working = self.working

        def work():
            told = []
            path = estimate.report_path(working, APP_NAME)
            lines = Report(path, (), (estimate.RUN, estimate.FOLDER, estimate.PHOTO), told.append).read() if working else []
            return lines, told

        def done(result, error):
            lines, told = result or ([], [str(error)])
            self.report_lines = len(lines)
            self.report.fill(lines)
            self._tell_report()
            for text in told:
                self.say("⚠ " + text[:1].upper() + text[1:])
        self.background.start("report", work, done)

    def _tell_report(self):
        filtered, tree = self.report.any_filtered(), self.report.tree
        shown = len(tree.get_children("")) if tree and self.report_lines else 0
        lines = f"{self.report_lines} photo{'s' * (self.report_lines != 1)}"
        self.report_note.configure(text=(f"{shown} of {lines}" if filtered else lines) + ". Click a heading to sort, right-click it to filter")
        self.unfilter_btn.state(["!disabled" if filtered else "disabled"])
        self.excel_btn.state(["!disabled" if self.report_lines else "disabled"])

    def open_report(self):
        """Open the report in the program for CSV files."""
        self.open_file(estimate.report_path(self.working, APP_NAME))

    def open_file(self, path):
        """Open a file in the usual program for it."""
        try:
            os.startfile(path)
        except (AttributeError, OSError) as exc:
            self.say(f"⚠ {path} couldn't be opened ({exc})")

    # ---------------------------------------------------------------- the window
    def come_forward(self, options):
        """Another launch for the same working folder: show this window, with the options it was given."""
        if self.state() == "iconic":
            self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        self.after_idle(lambda: self.attributes("-topmost", False))
        self.focus_force()
        if self.run or self.cleaning:
            self.say("Something is running, so the options of the new launch were left out")
            return
        for name, value in options.items():
            if name in self.vars and name != "working_folder_path":
                self.vars[name].set(value)
        self.files = options.get("dng_file_paths", self.files)
        self.changed()

    def _restore_window(self):
        """The size, place and dividers of last time."""
        self._restore_geometry()
        self.sizes = {key: self.settings.get_int("panels", key, default, 100, 4000) for key, _, _, default, _, _ in self.SPLITS}
        for pane in (self.updown, self.across):
            pane.bind("<Configure>", self._schedule_fit, add="+")
            pane.bind("<ButtonPress-1>", lambda e: setattr(self, "_hold", False), add="+")
            pane.bind("<B1-Motion>", self._schedule_fit, add="+")
            pane.bind("<ButtonRelease-1>", lambda e: self.after_idle(self._remember_sizes), add="+")
        self._hold_job = self.after(1500, self._let_go)

    def _let_go(self):
        self._hold_job = None
        self._hold = False

    def _schedule_fit(self, _e=None):
        if not self._fit_job and not self._closing:
            self._fit_job = self.after_idle(self._fit_panes)

    def _fit_panes(self):
        """Keep the panel on the left and the one at the bottom at their sizes, and every pane at its least."""
        self._fit_job = None
        for key, attr, first, _, before, after in self.SPLITS:
            pane = getattr(self, attr)
            size = pane.winfo_width() if first else pane.winfo_height()
            if size < 50:
                continue
            at = pane.sashpos(0)
            if self._hold or size != getattr(pane, "_size", size):
                at = self.px(self.sizes[key]) if first else size - self.px(self.sizes[key]) - self.sash
            pane._size = size
            at = max(self.px(before), min(at, size - self.sash - self.px(after)))
            if pane.sashpos(0) != at:
                pane.sashpos(0, at)

    def _remember_sizes(self):
        """The person moved a divider."""
        self._fit_panes()
        for key, attr, first, *_ in self.SPLITS:
            pane = getattr(self, attr)
            at = pane.sashpos(0)
            self.sizes[key] = round((at if first else pane.winfo_height() - at - self.sash) / self.ui)

    def _keep_settings(self):
        """Save what the window should have next time."""
        self._save_geometry()
        for key, size in self.sizes.items():
            self.settings.set("panels", key, size)
        self.settings.set("view", "photos", self.show.get())
        for name, var in self.vars.items():
            if name != "working_folder_path":
                self.settings.set("options", name, var.get())
        self.photos.save_layout()
        if self.report.tree:
            self.report.save_layout()
        return self.settings.save()

    def _on_close(self):
        """Save, and close. A run is asked to stop first, and the window closes when it has."""
        if self.run:
            if not self.close_after_run:
                if self.ask("yesno", "Photos are being matched. Stop after the current one, and then close?") and self.run:
                    self.close_after_run = True
                    if not self.run.stopping:
                        self.stop()
                if self.run:
                    return
            elif self.ask("yesno", "Close now? The photo it is working on won't be saved.") and self.run:
                self.run.runner.kill()
                return
            elif self.run:
                return
        if not self.background.saves_done(self._on_close):
            self.say("Finishing the cleanup before closing…")
            return
        self._closing = True
        error = self._keep_settings()
        if error:
            messagebox.showwarning(APP_NAME, f"The window's settings couldn't be saved ({error}).", parent=self)
        self.background.close()
        self.loader.close()
        for name in ("_refresh_job", "_estimate_job", "_poll_job", "_fit_job", "_hold_job", "_chip_job"):
            self._cancel_job(name)
        for pane in (self.photos, self.report):
            for name in ("_see_job", "_settle_job"):
                if getattr(pane, name, None):
                    pane.after_cancel(getattr(pane, name))
                    setattr(pane, name, None)
        if self.lock:
            self.lock.release()
        self.destroy()


def lock_folder(folder):
    """(this window's lock on the working folder, whether another window has it). No lock when it can't be made."""
    lock = WindowLock(folder)
    try:
        return (lock, False) if lock.acquire() else (None, True)
    except OSError:
        return None, False


def open_window(args) -> int:
    """Show the window until it is closed. Returns the exit code."""
    folder, lock, problem = args.working_folder_path, None, ""
    if folder:
        try:
            folder = args.working_folder_path = setup_working_folder(folder)
        except OSError as exc:
            usage_error(f"cannot use {folder} as the working folder ({exc})", APP_NAME)
        lock = WindowLock(folder)
        try:
            if not lock.acquire():
                defaults = launcher.make_parser().parse_args([])
                given = {name: value for name, value in vars(args).items() if value not in ("", getattr(defaults, name))}
                if lock.hand_over(given):
                    launcher.note("The window for this working folder is open already. It has the options now.")
                    return 0
                problem, lock = f"Another window is using {folder}. Don't match in both at the same time.", None
        except OSError as exc:
            lock, problem = None, f"{folder} can't be written to ({exc})"
    make_dpi_aware()
    set_windows_app_user_model_id()
    app = App(args, Settings(folder or None, SETTINGS_FILE), lock)
    if problem:
        app.say("⚠ " + problem)
    if args.clean_up_looks is True:
        app.after(400, app.plan_clean_up)
    app.mainloop()
    return 0
