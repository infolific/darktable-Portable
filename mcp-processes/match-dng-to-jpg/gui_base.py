"""
What the window shares with the owner's other apps: the window itself, its dark look, tables, file dialogs, and work kept off
the window's thread.

The blocks are exact copies from the app-templates repository (github.com/infolific/app-templates). Change them there,
then run its tools/check_copies.py --app-folder-path <this repository> --update TRUE.
"""
from __future__ import annotations

import ctypes
import functools
import json
import os
import queue
import re
import secrets
import socket
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import urllib.parse
from tkinter import ttk

APP_ID = "match-dng-to-jpg"     # names the icon and the lock file
APP_USER_MODEL_ID = "infolific." + APP_ID


# >>> copied from gui/gui_base.py block startup
def make_dpi_aware():
    """Tell Windows the app draws itself at the display's real resolution. Without it, Windows draws the window at
    100% and stretches the bitmap, which blurs all text, and Tk reports 96 dpi so nothing is scaled. Call it before
    the Tk root exists."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def set_windows_app_user_model_id():
    """Give the process its own taskbar ID on Windows, so its buttons group and pin as this app, with its icon,
    rather than as python.exe. Must run before the first window is created."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def icon_path() -> str:
    """Where the window icon is looked for: <APP_ID>.ico beside the script, or beside the frozen executable. In an
    app split into a package with a launcher, where this block sits in a module of the package, the folder above
    (the launcher's) is looked in when the icon isn't beside the module."""
    name = APP_ID + ".ico"
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(os.path.abspath(sys.executable)), name)
    here = os.path.dirname(os.path.abspath(__file__))
    for folder in (here, os.path.dirname(here)):
        if os.path.exists(os.path.join(folder, name)):
            return os.path.join(folder, name)
    return os.path.join(here, name)
# <<< copied from gui/gui_base.py block startup


# >>> copied from gui/gui_base.py block window-mixin
class WindowMixin:
    """Display scaling and window handling for the app's main window, a tk.Tk subclass: class App(WindowMixin,
    tk.Tk). Call _init_window(settings) first thing after tk.Tk.__init__, _restore_geometry once the window is
    built, bind_window_configure with a <Configure> handler that calls _track_geometry, and _save_geometry from
    _on_close."""

    GEOMETRY = (1480, 980)   # default window size, in logical pixels (pixels on a 100% display)
    MINSIZE = (1200, 820)
    WINDOW_TAG = "WindowMixin"   # the bind tag only the main window carries (bind_window_configure)

    def _init_window(self, settings):
        """Set up scaling and the window's size limits; nothing is drawn yet."""
        self.settings = settings
        self.ui = self._ui_scale()
        self._closing = False   # set by _on_close, so events fired while closing schedule nothing
        self._zoomed = False
        self._normal_geometry = "{}x{}".format(*self.px(*self.GEOMETRY))
        self.geometry(self._normal_geometry)
        self.minsize(*self.px(*self.MINSIZE))
        self._set_window_icon()
        self.bind_table_keys()

    # ---------------------------------------------------------------- display scaling
    def _ui_scale(self) -> float:
        """How much larger than on a 100% display to draw things sized in pixels, following the display
        scaling Tk already applies to text (150% on Windows gives 1.5)."""
        try:
            return max(1.0, round(self.winfo_fpixels("1i") / 96 * 4) / 4)
        except tk.TclError:
            return 1.0

    def px(self, *v):
        """Logical pixels to screen pixels: one value gives an int, several give a tuple (for padding)."""
        out = tuple(int(round(x * self.ui)) for x in v)
        return out[0] if len(out) == 1 else out

    def lw(self, v: float) -> int:
        """A canvas line width, scaled and whole. Tk on Windows draws a fractional width rounded up but erases
        only the unrounded area, which leaves trails behind moving items."""
        return max(1, int(v * self.ui + 0.5))

    # ---------------------------------------------------------------- scheduled jobs
    def _cancel_job(self, attr: str):
        """Cancel the job whose id is kept in the attribute attr, if any, and clear the attribute. Safe inside the job
        itself: Tk ignores cancelling an event that has already fired. A function that is both a scheduled job and
        called directly must use this, not just clear the attribute, or the queued job escapes _on_close."""
        job = getattr(self, attr, None)
        setattr(self, attr, None)
        if job:
            self.after_cancel(job)

    # ---------------------------------------------------------------- mistakes in the app's own code
    def report_callback_exception(self, kind, value, trace):
        """Tk calls this for an exception in a click, a key or a scheduled job. It is printed, as Tk does, and shown
        in the window through show_callback_error, since pythonw.exe has no console (sys.stderr is None there) and
        the action it stopped would otherwise just not happen, with no word of why."""
        import traceback
        details = "".join(traceback.format_exception(kind, value, trace))
        if sys.stderr is not None:
            sys.stderr.write(details)
        if self._closing:
            return
        try:
            self.show_callback_error(f"\u26a0 Something went wrong ({kind.__name__}: {value}). Please report it.",
                                     details)
        except Exception:
            pass   # the window is gone, or the app's own way of showing it failed: it was printed anyway

    def show_callback_error(self, message: str, details: str):
        """Show a mistake report_callback_exception caught. An app with a status bar overrides this to show the
        message there in the theme's red (and details where it has room, such as an output panel); by default a
        message box, once a window, since a failing scheduled job would otherwise open one after another."""
        if getattr(self, "_callback_error_shown", False):
            return
        self._callback_error_shown = True
        from tkinter import messagebox
        messagebox.showerror(self.title(), f"{message}\n\n{details[-1500:]}", parent=self)

    # ---------------------------------------------------------------- window size, position and state
    def _is_zoomed(self) -> bool:
        """Whether the window is maximized."""
        try:
            if self.state() == "zoomed":   # Windows
                return True
        except tk.TclError:
            pass
        try:
            return bool(int(self.attributes("-zoomed")))   # X11, only so the tests run under Xvfb
        except (tk.TclError, ValueError):
            return False

    def _set_zoomed(self):
        """Maximize the window (X11's -zoomed only so the tests run under Xvfb)."""
        try:
            self.state("zoomed")
        except tk.TclError:
            try:
                self.attributes("-zoomed", True)
            except tk.TclError:
                pass

    def _screen_area(self):
        """(x, y, width, height) of the whole desktop across monitors, or None where Tk can't tell."""
        if sys.platform == "win32":
            try:
                import ctypes
                gm = ctypes.windll.user32.GetSystemMetrics
                area = gm(76), gm(77), gm(78), gm(79)   # SM_XVIRTUALSCREEN .. SM_CYVIRTUALSCREEN
                if area[2] > 0 and area[3] > 0:
                    return area
            except Exception:
                pass
        return 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()

    def _title_bar_on_screen(self, x: int, y: int, w: int) -> bool:
        """Whether a window w pixels wide at (x, y) would have its title bar on a monitor, so it can be grabbed. Windows
        is asked about points on the title bar, monitor by monitor: the desktop's bounding rectangle would accept a
        place beside a smaller monitor, where no monitor is. Under Xvfb (the tests) the desktop is one rectangle."""
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                user32.MonitorFromPoint.restype = ctypes.c_void_p
                user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
                probes = ((x + 40, y + 10), (x + w // 2, y + 10), (x + w - 40, y + 10))
                # 0 is MONITOR_DEFAULTTONULL: no monitor there gives NULL, not the nearest one.
                return any(user32.MonitorFromPoint(wintypes.POINT(px, py), 0) for px, py in probes)
            except Exception:
                pass
        area = self._screen_area()
        return area is None or (area[0] - w + 120 <= x <= area[0] + area[2] - 120
                                and area[1] <= y <= area[1] + area[3] - 60)

    def _restore_geometry(self):
        """Put the window back where it was left ([window] geometry and state). A position is kept only if the title
        bar would be on screen, so a window saved on an unplugged monitor opens at the default place. Returns the
        size the window will have, for choosing a layout before it is shown."""
        # Tk reports "WxH+X+Y", where X or Y is written "+-100" on a monitor left of or above the main one.
        m = re.fullmatch(r"(\d+)x(\d+)(?:\+(-?\d+)\+(-?\d+))?", self.settings.get_str("window", "geometry", ""))
        w, h = self.px(*self.GEOMETRY)
        if m:
            w, h = int(m.group(1)), int(m.group(2))
            geo = f"{w}x{h}"
            if m.group(3):
                x, y = int(m.group(3)), int(m.group(4))
                if self._title_bar_on_screen(x, y, w):
                    geo += f"+{x}+{y}"
            self.geometry(geo)
            self._normal_geometry = geo
        if self.settings.get_str("window", "state", "normal") == "zoomed":
            self._set_zoomed()
            self._zoomed = True
            w, h = self.winfo_screenwidth(), self.winfo_screenheight()
        return w, h

    def bind_window_configure(self, handler):
        """Call handler(event) on the window's own <Configure> events. Bound on the window itself, a handler also runs
        for every widget inside it (each has the window among its bind tags), through Python, only to return: about
        800 calls while Scriptary laid out one panel of 30 rows. A bind tag only the window carries skips them."""
        if self.WINDOW_TAG not in self.bindtags():
            self.bindtags((self.WINDOW_TAG,) + self.bindtags())
        self.bind_class(self.WINDOW_TAG, "<Configure>", handler, add="+")

    def bind_command_key(self, letter: str, handler, shift_handler=None):
        """Call handler(event) on Ctrl+letter anywhere in the app (bind_all), with Caps Lock
        on or off, and shift_handler(event), if given, on Ctrl+Shift+letter. With Caps Lock on, Ctrl+Z arrives as
        <Control-Z>, as Ctrl+Shift+Z does: a <Control-z> binding misses it, and a <Control-Z> one for Redo took it
        for Redo (Image to Image Color Matcher). The Shift bit in the event's state tells them apart. A handler
        returns "break" when it acted."""
        def on_key(e):
            h = shift_handler if e.state & 0x0001 else handler   # Shift
            return h(e) if h else None
        for key in (letter.lower(), letter.upper()):
            self.bind_all(f"<Control-{key}>", on_key)

    def bind_table_keys(self):
        """Ctrl+Home, Ctrl+End and Ctrl+A in every table (ttk Treeview) of the app, its dialogs' too. Ctrl+Home and
        Ctrl+End select the first or last row, make it the focus row (where the arrow keys go on from) and scroll it
        into view, as in a spreadsheet; Ctrl+A selects every row shown. Tk's own Treeview bindings have none of them.
        Bound on the Treeview class, so tables made later get them too, and a table can't be left out; _init_window
        calls this."""
        self.bind_class("Treeview", "<Control-Home>", lambda e: WindowMixin.go_to_row(e.widget, last=False))
        self.bind_class("Treeview", "<Control-End>", lambda e: WindowMixin.go_to_row(e.widget, last=True))
        for key in ("a", "A"):   # <Control-A>: Ctrl+A with Caps Lock on, or Ctrl+Shift+A
            self.bind_class("Treeview", f"<Control-{key}>", WindowMixin.select_all_rows)

    @staticmethod
    def select_all_rows(e):
        """Ctrl+A in a table: select every row shown, scrolled into view or not; rows a filter detached aren't among
        them, nor the rows inside an item (a tree's). Only in a table that selects several rows (selectmode
        "extended"); Ctrl+Shift+A is left alone, as in text fields. Selecting fires <<TreeviewSelect>>. Returns "break"
        when it acted, so a Ctrl+A bound for the whole app doesn't act as well."""
        tree = e.widget
        if e.state & 0x0001 or str(tree.cget("selectmode")) != "extended":   # Shift
            return None
        tree.selection_set(tree.get_children(""))
        return "break"

    @staticmethod
    def go_to_row(tree, last: bool):
        """Select the first row of a table, or its last row in view (inside open items, for a tree), make it the focus
        row and scroll to it. Rows a filter detached aren't among them. Selecting fires <<TreeviewSelect>>, as a click
        does. Returns "break", so a Ctrl+Home bound for the whole app doesn't act as well."""
        rows = tree.get_children("")
        if not rows:
            return "break"
        iid = rows[-1] if last else rows[0]
        while last and tree.item(iid, "open") and tree.get_children(iid):
            iid = tree.get_children(iid)[-1]
        if str(tree.cget("selectmode")) != "none":
            tree.selection_set(iid)
        tree.focus(iid)
        tree.see(iid)
        return "break"

    # The ttk widget a style is for, by its last part, so style_height can measure one.
    STYLE_WIDGETS = {"TButton": "Button", "Toolbutton": "Checkbutton", "TMenubutton": "Menubutton",
                     "TEntry": "Entry", "TSpinbox": "Spinbox", "TCombobox": "Combobox"}

    def style_height(self, style: str) -> int:
        """How tall a widget of a ttk style is, with the style's font, padding and arrows (a button with one line)."""
        kind = self.STYLE_WIDGETS[style.split(".")[-1]]
        probe = getattr(ttk, kind)(self, style=style)
        try:
            if kind in ("Button", "Checkbutton", "Menubutton"):
                probe.configure(text="Ag")
            return probe.winfo_reqheight()
        finally:
            probe.destroy()

    def fit_control_heights(self, height: int, *styles: str):
        """Give each ttk style the top and bottom padding that makes its widgets exactly height pixels tall, keeping
        its side padding, so the buttons, fields, drop-downs, spin boxes and switches in a row line up. Fixed padding
        can't do it: clam's borders, focus rings and arrows don't scale with the fonts, which left a drop-down 8 px
        shorter than the buttons beside it at 100% (Image Color Checker). A spin box's two stacked arrows are made
        smaller when they alone are taller than height."""
        st = ttk.Style(self)
        for style in styles:
            pad = [int(float(v)) for v in re.findall(r"-?\d+(?:\.\d+)?", str(st.lookup(style, "padding")))] or [0]
            left, right = pad[0], pad[2] if len(pad) > 2 else pad[0]
            st.configure(style, padding=(left, 0, right, 0))
            h = self.style_height(style)
            arrow = int(float(st.lookup(style, "arrowsize") or 0))
            while h > height and arrow > 1:
                arrow -= 1
                st.configure(style, arrowsize=arrow)
                h = self.style_height(style)
            # Padding adds at most a pixel each, and less beside a spin box's arrows, which may be the taller part.
            extra = max(0, height - h)
            while True:
                st.configure(style, padding=(left, extra // 2, right, extra - extra // 2))
                if extra >= height or self.style_height(style) >= height:
                    break
                extra += 1

    def _track_geometry(self, e) -> bool:
        """Note the window's normal size and position and whether it is maximized, from a <Configure> event. Returns
        whether the event was the window's own (not a child's) and the app isn't closing."""
        if e.widget is not self or self._closing:
            return False
        if self.state() not in ("iconic", "withdrawn"):
            self._zoomed = self._is_zoomed()
            if not self._zoomed and self.winfo_ismapped():
                self._normal_geometry = self.geometry()
        return True

    def _save_geometry(self):
        """Store the window's normal size and position and whether it is maximized, in [window]."""
        try:
            if self.state() not in ("iconic", "withdrawn"):
                self._zoomed = self._is_zoomed()
                if not self._zoomed:
                    self._normal_geometry = self.geometry()
        except tk.TclError:
            pass
        self.settings.set("window", "geometry", self._normal_geometry)
        self.settings.set("window", "state", "zoomed" if self._zoomed else "normal")

    def _set_window_icon(self):
        """Use <APP_ID>.ico beside the script as the icon of every window, when there is one. On Windows the .ico
        itself is used, so the title bar and taskbar each pick the size they need; under Xvfb, where the tests run,
        each size in it is handed to Tk as an image, which needs Pillow."""
        path = icon_path()
        if not os.path.exists(path):
            return
        try:
            if sys.platform == "win32":
                self.iconbitmap(default=path)
                return
            from PIL import Image, ImageTk
            with Image.open(path) as ico:
                sizes = sorted(ico.info.get("sizes") or [ico.size], reverse=True)
                self._icon_imgs = [ImageTk.PhotoImage(ico.ico.getimage(sz), master=self) for sz in sizes]
            self.iconphoto(True, *self._icon_imgs)
        except Exception as exc:   # a damaged icon file, or no Pillow, must not stop the app
            print(f"Could not use the icon {path} ({exc})", file=sys.stderr)

COPY_MENU_TAG = "CopyMenu"


def add_copy_menu(widget, text=None):
    """Give a label that shows a message (the status bar, a panel's status) a right-click menu with Copy, which puts
    the whole message on the clipboard: a long one is cut off at the window's edge, and an error is often wanted
    elsewhere (a search, a bug report). text, if given, is a function returning what to copy, for a label showing a
    shortened form of it. The binding sits on a bind tag of its own, so an app's later widget.bind(...) can't replace
    it. The menu takes its colors from the option database (*Menu), which the theme's style sets. Returns widget."""
    widget.copy_text = text or (lambda: label_text(widget))
    if COPY_MENU_TAG not in widget.bindtags():
        widget.bindtags((COPY_MENU_TAG,) + widget.bindtags())
    widget.bind_class(COPY_MENU_TAG, "<Button-3>", _show_copy_menu)
    return widget


def label_text(widget) -> str:
    """The text a tk or ttk label shows: its textvariable's value when it has one, since its text option then isn't
    kept up to date."""
    var = str(widget.cget("textvariable"))
    return str(widget.getvar(var)) if var else str(widget.cget("text"))


def copy_to_clipboard(widget, text: str):
    """Put text on the clipboard, replacing what was there."""
    widget.clipboard_clear()
    widget.clipboard_append(text)


def _show_copy_menu(e):
    """Open the label's menu at the pointer, with Copy disabled while the label shows nothing."""
    widget = e.widget
    menu = getattr(widget, "copy_menu", None)
    if menu is None:
        menu = tk.Menu(widget, tearoff=0)
        menu.add_command(label="Copy", command=lambda: copy_to_clipboard(widget, widget.copy_text()))
        widget.copy_menu = menu
    menu.entryconfigure("Copy", state="normal" if widget.copy_text().strip() else "disabled")
    try:
        menu.tk_popup(e.x_root, e.y_root)
    finally:
        menu.grab_release()
    return "break"
# <<< copied from gui/gui_base.py block window-mixin


# >>> copied from gui/gui_base.py block dialog-layout
def number_sort_key(text: str):
    """A number cell's sort key, for set_sort_key: its value as a number ("8.8", "1,234", "-3.5", "12%"), so 8.8 comes
    before 35.9, which a sort by text puts after it; another text after every number; None for a blank cell (last)."""
    text = str(text).replace(",", "").strip().rstrip("%")
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return float("inf")
    return number if number == number else float("inf")


class DialogLayout:
    """A popup window of the main window (self.app, a WindowMixin window with its Settings) that opens where it was
    last closed, with tables that fit their columns, sort, and remember both. Mix it in ahead of tk.Toplevel: class
    Report(DialogLayout, tk.Toplevel). Call init_layout() right after tk.Toplevel.__init__, track_columns() and
    track_sash() while building, then place_window() for a resizable dialog or place_at() for one whose contents decide
    its size. destroy() keeps the layout in the settings' [dialogs] section, under keys starting with LAYOUT_KEY; it is
    written to disk with the other settings when the app closes.

    A table's columns fit its rows when they first arrive, and the columns that stretch give up room so none runs past
    the table's edge, when that is enough; when it isn't (many columns), none gives up any, and the table scrolls
    sideways to show every column whole. Room left over goes to the right-most column (fill_room, fill_targets), on
    every change of the table's width, while the others keep the width of their data: spread over a middle column, it
    pulled a row's values apart in a wide window. Tk's own stretching is turned off, since with columns wider
    than the table it narrowed the stretching ones, the last one to its minwidth, cutting their text off however far
    the table scrolled. The user's drag on a column's edge sets that column's own width; from then on the widths
    they chose are kept. Until then, rows inserted or changed after the fit widen the columns they need, up to
    FIT_MAX (_grow_columns): a table fitted to rows still empty would otherwise stay narrow. A
    double-click on a column's right edge fits that column to its heading and its widest cell, as in a spreadsheet,
    and counts as the user's choice too. A sortable table sorts by a column when its heading is clicked and reverses
    on a second click; a triangle beside the heading shows which way, the sort holds when the rows are filled again,
    and the table reopens with it.

    A table showing its tree column (show="tree headings") fits, sorts and remembers it too, as column "#0", whose
    text is the item's text. Each item's children are sorted among themselves, so a hierarchy keeps its shape, and a
    fit measures the rows in view (the children of open items), each with its indent.

    A fit measures at most FIT_ROWS rows; fit_texts() names texts a column must fit besides them (a status column's
    values, which may all be in rows not measured: past FIT_ROWS, or in a closed folder). Of those texts, only the
    FIT_MEASURE longest are measured: measuring a text takes about half a millisecond under X, so a double-click on a
    column's edge in a table of 20,000 rows took 12 seconds, and the widest text is among the longest.

    A sort puts the rows in order with one call (Treeview's children command) rather than a move per row: moving a
    row to a place walks the rows before it, so sorting 20,000 rows took 4 seconds, and the table sorts again each
    time rows arrive. The texts it sorts by are read from Tk once and kept until the row changes (through insert,
    item, set or delete, which the table's own methods note), so sorting again after a few rows arrive reads only
    theirs: reading every cell took most of each sort. A table whose sort takes more than SORT_SLOW seconds is sorted
    again for arriving rows only once SORT_SHARE of the time since has gone by (at 20,000 rows, about every half
    second), so rows arriving all the time (a crawl, a scan) don't keep the window busy sorting; a heading click
    sorts at once. A module copying this block imports time.

    A table that filters its rows marks each column with a filter on it by mark_heading(): a funnel beside the
    heading, in MARK_COLOR, ahead of the sort triangle, the column widened if it can't show both."""

    LAYOUT_KEY = ""                 # each dialog's own: a lowercase word that starts its settings keys
    ARROW_COLOR = "#5e5e5e"         # the sort triangle: the palette's dim text (gui-light's TEXT_DIM)
    MARK_COLOR = "#1b4fa0"          # a filtered column's funnel: the palette's accent (gui-light's ACCENT)
    FIT_MAX = 420                   # the widest a column is fitted to, in logical pixels
    FIT_ROWS = 1000                 # how many rows are measured when fitting
    FIT_MEASURE = 50                # of their distinct texts, how many of the longest are measured
    GROW_MEASURE = 3                # of the texts of rows changed since, how many of the longest are measured
    CELL_PAD, HEADING_PAD = 16, 30  # room around a cell's text, and a heading's (with the triangle), logical pixels
    LAYOUT_TAG = "DialogLayout"     # the bind tag only the dialogs themselves carry, not the widgets inside them
    SORT_SLOW = 0.02                # seconds: a table sorting slower than this waits between sorts for arriving rows
    SORT_SHARE = 0.1                # of the time while rows arrive, the most a slow table spends sorting them

    def init_layout(self):
        """Set up the layout's state; self.app must be set."""
        self._tables: dict = {}         # name -> Treeview
        self._sashes: dict = {}         # name -> tk.PanedWindow
        self._arrows: dict = {}         # (filtered, ascending or None) -> the heading's PhotoImage
        self._normal_geometry = ""
        self._zoomed = False
        self._layout_saved = False
        self._settle_job = None         # the idle job that settles tables whose rows changed
        self._zoom_job = None
        self._sash_jobs: list = []
        self._unsettled: list = []
        # The title-bar close button must also go through destroy(), which keeps the layout.
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        # On a tag only the dialog carries: bound on the dialog itself, every widget inside it would call it too.
        self.bindtags((self.LAYOUT_TAG,) + self.bindtags())
        self.bind_class(self.LAYOUT_TAG, "<Configure>", DialogLayout._on_layout_configure)

    # ---------------------------------------------------------------- settings
    def _key(self, *parts) -> str:
        """The settings key for one part of the layout (INI keys are lowercase)."""
        return "_".join((self.LAYOUT_KEY,) + parts).lower()

    def _get(self, *parts) -> str:
        """A stored part of the layout, or "" when there is none."""
        return self.app.settings.get_str("dialogs", self._key(*parts), "")

    def _put(self, value, *parts):
        """Store a part of the layout (written to disk with the other settings)."""
        self.app.settings.set("dialogs", self._key(*parts), value)

    # ---------------------------------------------------------------- size and place
    def place_window(self, w: int, h: int, x: int, y: int):
        """Size and place a resizable dialog as it was last closed, or at w x h and x, y (screen pixels) the first
        time. A saved size larger than the screen is cut to it; a saved place whose title bar would be off every
        monitor is dropped for the default one."""
        m = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", self._get("geometry"))
        if m:
            sw, sh, sx, sy = map(int, m.groups())
            sw, sh = min(sw, self.winfo_screenwidth()), min(sh, self.winfo_screenheight())
            if sw >= self.app.px(200) and sh >= self.app.px(150):
                w, h = sw, sh
                if self.app._title_bar_on_screen(sx, sy, w):
                    x, y = sx, sy
        self.geometry(f"{w}x{h}+{x}+{y}")
        if self._get("state") == "zoomed":
            self._zoom_job = self.after(50, self._zoom)

    def place_at(self, x: int, y: int):
        """Place a dialog whose contents decide its size where it was last closed, or at x, y the first time."""
        self.update_idletasks()
        m = re.fullmatch(r"\d+x\d+\+(-?\d+)\+(-?\d+)", self._get("geometry"))
        if m and self.app._title_bar_on_screen(int(m.group(1)), int(m.group(2)), self.winfo_reqwidth()):
            x, y = int(m.group(1)), int(m.group(2))
        self.geometry(f"+{x}+{y}")

    def _zoom(self):
        """Maximize the dialog (X11's -zoomed only so the tests run under Xvfb)."""
        self._zoom_job = None
        try:
            self.state("zoomed")
        except tk.TclError:
            try:
                self.attributes("-zoomed", True)
            except tk.TclError:
                pass

    def _is_dialog_zoomed(self) -> bool:
        """Whether the dialog is maximized."""
        try:
            if self.state() == "zoomed":
                return True
            return bool(int(self.attributes("-zoomed")))
        except (tk.TclError, ValueError):
            return False

    @staticmethod
    def _on_layout_configure(e):
        """Pass a dialog's own <Configure> event to it (one binding serves every dialog)."""
        track = getattr(e.widget, "_track_layout", None)
        if track is not None:
            track(e)

    def _track_layout(self, e=None):
        """Note the dialog's normal size and place, from its own <Configure> events."""
        if e is not None and e.widget is not self:
            return
        try:
            if self.state() == "normal" and self.winfo_ismapped() and self.winfo_width() > 1:
                self._zoomed = self._is_dialog_zoomed()
                if not self._zoomed:
                    self._normal_geometry = self.geometry()
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- dividers
    def track_sash(self, name: str, pane: tk.PanedWindow):
        """Remember pane's first divider under name; put it back once the pane is laid out."""
        self._sashes[name] = pane
        m = re.fullmatch(r"(-?\d+),(-?\d+)", self._get("sash", name))
        if m:
            def place():
                """Move the divider to its saved place."""
                try:
                    pane.sash_place(0, int(m.group(1)), int(m.group(2)))
                except tk.TclError:
                    pass
            self._sash_jobs.append(self.after(120, place))

    # ---------------------------------------------------------------- tables
    def track_columns(self, name: str, tree, sortable: bool = True):
        """Fit, sort and remember tree's columns under name, which is unique within the dialog: put back the widths
        the user set and the sort they left; otherwise the columns are fitted when the first rows arrive. Rows
        inserted at any time call rows_changed() once Tk is idle."""
        saved = dict(p.split(":", 1) for p in self._get("columns", name).split() if ":" in p)
        tree._user_sized = False
        for col in self._columns(tree):
            if saved.get(col, "").isdigit() and int(saved[col]) >= self.app.px(40):
                tree.column(col, width=int(saved[col]))
                tree._user_sized = True
        tree._fitted = tree._user_sized
        tree._widths_at_press = None
        # Tk's stretching narrows stretching columns when the columns are wider than the table: fill_room does it.
        tree._stretch = [c for c in self._columns(tree) if tree.column(c, "stretch")]
        for col in self._columns(tree):
            tree.column(col, stretch=False)
        tree._natural = self._widths(tree)   # each column's own width, before fill_room adds the room left over
        tree._changed_rows = set()           # rows inserted or changed since the columns were last fitted or widened
        tree._sort = {"col": None, "reverse": False}
        tree._marked = set()    # the columns mark_heading() marked as filtered
        tree._sort_keys = {}
        tree._sort_groups = {}
        tree._sort_texts = {}   # column -> {iid: its text, lowercased}, read from Tk once, forgotten when it changes
        tree._sort_took = 0.0   # how long the last sort took, and when it ended (time.monotonic())
        tree._sorted_at = 0.0
        if sortable:
            for col in self._columns(tree):
                tree.heading(col, command=lambda c=col, t=tree: self.sort_by(t, c))
            col, _, way = self._get("sort", name).partition(" ")
            if col in self._columns(tree):
                tree._sort = {"col": col, "reverse": way == "descending"}
            self._apply_sort(tree)
        # A bind tag of its own, so a dialog binding the same events on the tree can't replace these.
        tag = f"DialogLayout{id(tree)}"
        tree.bindtags((tag,) + tuple(tree.bindtags()))
        tree.bind_class(tag, "<ButtonPress-1>", lambda e, t=tree: self._note_widths(t, e))
        tree.bind_class(tag, "<ButtonRelease-1>", lambda e, t=tree: self._check_widths(t))
        tree.bind_class(tag, "<Double-Button-1>", lambda e, t=tree: self._fit_on_edge(t, e))
        # Fitting waits for the table to be on screen: <Configure> comes before the table is mapped, <Map> after.
        for seq in ("<Configure>", "<Map>"):
            tree.bind_class(tag, seq, lambda e, t=tree: self._on_table_configure(t))
        self._note_changes(tree)
        self._tables[name] = tree

    def _on_table_configure(self, tree):
        """The table was shown or its size changed: fit it if it is ready, else share the room it has anew."""
        if not self._fit_if_ready(tree):
            self.fill_room(tree)

    def fill_room(self, tree):
        """Give each column its own width, then the room left in the table to its fill columns (fill_targets), so
        the columns reach its right edge; columns wider than the table keep their own widths, and it scrolls."""
        try:
            width = self.inside_width(tree)
            if width <= 1:
                return
            widths = {c: tree._natural.get(c, int(tree.column(c, "width"))) for c in self._columns(tree)}
            shown = self._columns(tree, shown=True)
            spare = width - sum(widths[c] for c in shown)
            targets = [c for c in self.fill_targets(tree) if c in shown]
            if spare > 0 and targets:
                each, extra = divmod(spare, len(targets))
                for i, c in enumerate(targets):
                    widths[c] += each + (extra if i == len(targets) - 1 else 0)
            for c, w in widths.items():
                if int(tree.column(c, "width")) != w:
                    tree.column(c, width=w)
        except tk.TclError:
            pass   # the table is closing

    def fill_targets(self, tree) -> list:
        """The column taking the room left in a table: its right-most one shown, so the others stay as wide as their
        data and a row's values stay together."""
        return self._columns(tree, shown=True)[-1:]

    def _note_changes(self, tree):
        """Wrap the tree's methods that change rows: an insert or a changed cell settles the table, and forgets the
        row's texts kept for sorting; the row is noted for widening the columns (_grow_columns)."""
        insert, item, set_cell, delete = tree.insert, tree.item, tree.set, tree.delete

        def forget(iid):
            """Drop a row's kept texts, and note it as changed."""
            for texts in tree._sort_texts.values():
                texts.pop(iid, None)
            tree._changed_rows.add(iid)

        def _insert(parent, index, iid=None, **kw):
            """Tree.insert, noting that the table needs settling."""
            self._table_changed(tree)
            iid = insert(parent, index, iid, **kw)
            forget(iid)
            return iid

        def _item(iid, option=None, **kw):
            """Tree.item, forgetting the row's texts when its values or text change."""
            if "values" in kw or "text" in kw:
                forget(iid)
                self._table_changed(tree)
            return item(iid, option, **kw)

        def _set(iid, column=None, value=None):
            """Tree.set, forgetting the row's texts when a cell changes."""
            if value is not None:
                forget(iid)
                self._table_changed(tree)
            return set_cell(iid, column, value)

        def _delete(*items):
            """Tree.delete, forgetting the rows' texts."""
            for iid in items:
                forget(iid)
                tree._changed_rows.discard(iid)
            return delete(*items)
        tree.insert, tree.item, tree.set, tree.delete = _insert, _item, _set, _delete

    @staticmethod
    def inside_width(tree) -> int:
        """The width tree's columns share: its width less its border, which clam draws 2 px each side whatever the
        style's borderwidth, so columns filling the whole width scrolled by 4 px and hid the last column's edge. Found
        where the headings begin (identify_region), so it follows the theme; a table not laid out yet (no headings
        found) takes the border last found in another table of its window (one theme), else none."""
        width = tree.winfo_width()
        try:
            for x in range(min(12, width // 2)):
                if tree.identify_region(x, 12) != "nothing":
                    tree._root().table_border = x
                    return width - 2 * x
        except tk.TclError:
            pass   # the table is closing
        return width - 2 * getattr(tree._root(), "table_border", 0)

    @staticmethod
    def _columns(tree, shown: bool = False) -> list:
        """tree's columns: "#0" first when it shows its tree column, then every data column, or with shown only those
        on screen (its displaycolumns)."""
        cols = list(tree["columns"])
        if shown and tuple(tree["displaycolumns"]) not in (("#all",), ()):
            cols = list(tree["displaycolumns"])
        return (["#0"] if "tree" in str(tree.cget("show")) else []) + cols

    @staticmethod
    def _rows(tree, limit=None) -> list:
        """The rows in the order shown, the children of open items among them, up to limit: those a fit measures."""
        out, stack = [], list(reversed(tree.get_children("")))
        nested = "tree" in str(tree.cget("show"))
        while stack and (limit is None or len(out) < limit):
            iid = stack.pop()
            out.append(iid)
            if nested and tree.item(iid, "open"):
                stack.extend(reversed(tree.get_children(iid)))
        return out

    def _indent(self, tree) -> int:
        """How far the tree column indents each level, its expand triangle included."""
        style = ttk.Style(self).lookup(str(tree.cget("style")) or "Treeview", "indent")
        try:
            return int(float(style))
        except (TypeError, ValueError):
            return 20   # Tk's own

    def set_sort_key(self, tree, col: str, iid: str, key):
        """Sort row iid by key in column col, instead of by its text (a date; a number through number_sort_key)."""
        tree._sort_keys.setdefault(col, {})[iid] = key

    def set_sort_group(self, tree, iid: str, group: int):
        """Sort row iid among the rows of group (rows without one are in group 0): whatever the column and direction,
        lower groups come first, each in the column's order (in a file tree, folders before files)."""
        tree._sort_groups[iid] = group

    def _fit_widths(self, tree, col: str, rows: list, font) -> list:
        """The widths column col needs for its cells in rows and its fit_texts, each with its padding (in the tree
        column, its row's indent too): those of the FIT_MEASURE longest distinct texts, the slow part being measuring
        them."""
        pad = self.app.px(self.CELL_PAD)
        indent = self._indent(tree) if col == "#0" else 0
        texts: dict = {}   # text -> the deepest it is shown, in levels (a level being about 2 characters' width)
        for iid in rows:
            depth = 0
            if indent:
                depth, parent = 1, tree.parent(iid)
                while parent:
                    depth, parent = depth + 1, tree.parent(parent)
            text = self.cell_text(tree, iid, col)
            if texts.get(text, -1) < depth:
                texts[text] = depth
        for text in self.fit_texts(tree, col):
            texts.setdefault(text, 0)
        longest = sorted(texts, key=lambda t: len(t) + 2 * texts[t], reverse=True)[:self.FIT_MEASURE]
        return [font.measure(text) + pad + texts[text] * indent for text in longest]

    def fit_texts(self, tree, col: str) -> list:
        """Texts column col of tree must fit, besides the rows a fit measures: a dialog gives the values a column
        may show in rows not measured (past FIT_ROWS, or in a closed folder), such as a status's. None by default."""
        return []

    def cell_text(self, tree, iid: str, col: str) -> str:
        """The whole text of a cell, for fitting its column; a dialog that shortens its cells gives it in full."""
        return str(tree.item(iid, "text") if col == "#0" else tree.set(iid, col))

    def rows_changed(self, tree):
        """Called when Tk is idle after rows were inserted in tree: rows filled again keep the sort."""
        if tree._sort["col"] is not None:
            self._apply_sort(tree)

    def sort_by(self, tree, col: str):
        """A click on col's heading: sort by it, or reverse the order."""
        st = tree._sort
        st["reverse"] = (not st["reverse"]) if st["col"] == col else False
        st["col"] = col
        self._apply_sort(tree)

    def _apply_sort(self, tree):
        """Put tree's rows in the order of its sort (in a tree, each item's children among themselves), and mark the
        sorted column with its triangle."""
        st = tree._sort
        col = st["col"]
        for c in self._columns(tree):
            tree.heading(c, image=self._heading_image(tree, c))
        if col is None:
            return
        start = time.monotonic()
        keys = tree._sort_keys.get(col, {})
        texts = tree._sort_texts.setdefault(col, {})

        def key(iid):
            """Rows with a key of their own sort by it; the rest by their text ("" for an empty cell)."""
            k = keys.get(iid)
            if k is None:
                k = texts.get(iid)
                if k is None:
                    k = texts[iid] = str(tree.item(iid, "text") if col == "#0" else tree.set(iid, col)).lower()
            return k
        groups = tree._sort_groups
        nested = "tree" in str(tree.cget("show"))
        parents = [""]
        while parents:
            parent = parents.pop()
            children = tree.get_children(parent)
            cells = {iid: key(iid) for iid in children}
            filled = [iid for iid in children if cells[iid] != ""]
            # empty cells come last whichever the direction, in the order they were in, as in a spreadsheet
            order = sorted(filled, key=cells.get, reverse=st["reverse"])
            order += [iid for iid in children if cells[iid] == ""]
            if groups:   # a stable sort: each group keeps the column's order, and comes first whichever the direction
                order.sort(key=lambda iid: groups.get(iid, 0))
            if tuple(order) != tuple(children):
                tree.set_children(parent, *order)   # one call: a move per row walks the rows before it each time
            if nested:
                parents.extend(iid for iid in children if tree.get_children(iid))
        shown = tree.selection()[:1] or ((tree.focus(),) if tree.focus() else ())
        if shown:
            tree.see(shown[0])
        tree._sorted_at = time.monotonic()
        tree._sort_took = tree._sorted_at - start

    def mark_heading(self, tree, col: str, filtered: bool):
        """Show a funnel beside col's heading while a filter hides rows by it (filtered), or take it away; widen the
        column if its heading no longer fits."""
        if filtered:
            tree._marked.add(col)
        else:
            tree._marked.discard(col)
        tree.heading(col, image=self._heading_image(tree, col))
        style = ttk.Style(self)
        head = tkfont.Font(root=self, font=style.lookup((str(tree.cget("style")) or "Treeview") + ".Heading", "font")
                           or "TkHeadingFont")
        floor = self._heading_floor(tree, col, head)
        if tree._natural.get(col, 0) < floor:
            tree._natural[col] = floor
            self.fill_room(tree)

    def _heading_floor(self, tree, col: str, head) -> int:
        """The narrowest col may be: its heading's text, the room around it, and a filter's funnel."""
        mark = self._marks(True, None).width() if col in getattr(tree, "_marked", ()) else 0
        return max(int(tree.column(col, "minwidth")),
                   head.measure(str(tree.heading(col, "text"))) + self.app.px(self.HEADING_PAD) + mark)

    def _heading_image(self, tree, col: str):
        """What col's heading shows beside its text: a funnel if filtered, the triangle if sorted; "" for neither."""
        st = tree._sort
        ascending = (not st["reverse"]) if st["col"] == col else None
        filtered = col in getattr(tree, "_marked", ())
        return self._marks(filtered, ascending) if filtered or ascending is not None else ""

    def _arrow(self, ascending: bool):
        """The sort triangle alone, pointing up for ascending and down for descending."""
        return self._marks(False, ascending)

    def _marks(self, filtered: bool, ascending):
        """A heading's image: a funnel when filtered, then the sort triangle (ascending None: none), each after a gap.
        Solid, built row by row so the triangles are exact mirror images (Tk's polygon fill leaves out one edge), and
        scaled with the display."""
        img = self._arrows.get((filtered, ascending))
        if img is not None:
            return img
        unit = 2 * self.app.ui
        half_w, rows, gap = max(3, round(unit * 2.2)), max(3, round(unit * 2.4)), self.app.px(6)
        f_half, f_rows = max(4, round(unit * 2.6)), max(6, round(unit * 4.4))
        width = (gap + 2 * f_half if filtered else 0) + (gap + 2 * half_w if ascending is not None else 0)
        height = max(f_rows if filtered else 0, rows if ascending is not None else 0)
        img = tk.PhotoImage(master=self, width=width, height=height)
        x = 0
        if filtered:   # a cone narrowing over its top half to a stem a third as wide
            x += gap
            top, top_y, stem = f_rows // 2, (height - f_rows) // 2, max(1, round(f_half / 3))
            for i in range(f_rows):
                half = f_half - (f_half - stem) * i / max(1, top - 1) if i < top else stem
                x0, x1 = x + round(f_half - half), x + round(f_half + half)
                if x1 > x0:
                    img.put(self.MARK_COLOR, to=(x0, top_y + i, x1, top_y + i + 1))
            x += 2 * f_half
        if ascending is not None:
            x += gap
            top_y = (height - rows) // 2
            for i in range(rows):
                half = half_w * (rows - i) / rows
                y = rows - 1 - i if ascending else i
                x0, x1 = x + round(half_w - half), x + round(half_w + half)
                if x1 > x0:
                    img.put(self.ARROW_COLOR, to=(x0, top_y + y, x1, top_y + y + 1))
        self._arrows[(filtered, ascending)] = img
        return img

    def _widths(self, tree) -> dict:
        """Each column's width, in screen pixels."""
        return {c: int(tree.column(c, "width")) for c in self._columns(tree)}

    def _note_widths(self, tree, e):
        """A press on a column's edge may start a resize: note the widths."""
        try:
            on_edge = tree.identify_region(e.x, e.y) == "separator"
        except tk.TclError:
            on_edge = False
        tree._widths_at_press = self._widths(tree) if on_edge else None

    def _check_widths(self, tree):
        """After a drag on a column's edge, the widths are the user's, except the room left that a fill column was
        given and the user didn't drag: that stays spare room, so a column widened takes it back rather than pushing
        the table past its edge."""
        before, tree._widths_at_press = tree._widths_at_press, None
        after = self._widths(tree)
        if before is not None and before != after:
            tree._user_sized = tree._fitted = True
            fitted = {c: tree._natural[c] for c in self.fill_targets(tree)
                      if c in tree._natural and before.get(c) == after.get(c)}
            tree._natural = dict(after, **fitted)
            if fitted:
                self.fill_room(tree)

    def _fit_on_edge(self, tree, e):
        """A double-click on a column's right edge fits that column; it doesn't reach the table's own double-click
        (opening a row), which would act on the selection."""
        try:
            if tree.identify_region(e.x, e.y) != "separator":
                return None
        except tk.TclError:
            return None
        col = self._column_at_edge(tree, e.x)
        if col:
            self.fit_column(tree, col)
            tree._user_sized = tree._fitted = True
        return "break"

    @staticmethod
    def _column_at_edge(tree, x: int) -> str:
        """The column whose right edge is nearest x (a point in the tree, scrolled sideways or not)."""
        cols = DialogLayout._columns(tree, shown=True)
        total = sum(int(tree.column(c, "width")) for c in cols)
        x += round(tree.xview()[0] * total)
        best, edge = "", 0
        for c in cols:
            edge += int(tree.column(c, "width"))
            if not best or abs(edge - x) < best[1]:
                best = (c, abs(edge - x))
        return best[0] if best else ""

    def fit_column(self, tree, col: str):
        """Make one column as wide as its heading and its widest cell among the rows shown, with no FIT_MAX cap: the
        user asked for this column whole."""
        style = ttk.Style(self)
        name = str(tree.cget("style")) or "Treeview"
        body = tkfont.Font(root=self, font=style.lookup(name, "font") or "TkDefaultFont")
        head = tkfont.Font(root=self, font=style.lookup(name + ".Heading", "font") or "TkHeadingFont")
        floor = self._heading_floor(tree, col, head)
        tree._natural[col] = max([floor] + self._fit_widths(tree, col, self._rows(tree), body))
        self.fill_room(tree)

    def _table_changed(self, tree):
        """Rows were inserted: settle the table once Tk is idle."""
        if tree not in self._unsettled:
            self._unsettled.append(tree)
        if self._settle_job is None:
            self._settle_job = self.after_idle(self._settle_tables)

    def _settle_tables(self):
        """Once rows have stopped arriving: keep each changed table's sort, and fit a table seeing its first rows. A
        table whose sort is slow waits until it is due (_sort_wait), on a timer."""
        self._settle_job = None
        trees, self._unsettled = self._unsettled, []
        wait = None
        for tree in trees:
            try:
                if not tree.winfo_exists():
                    continue
                due = self._sort_wait(tree)
                if due > 0:
                    self._unsettled.append(tree)
                    wait = due if wait is None else min(wait, due)
                    continue
                self.rows_changed(tree)
                if not self._fit_if_ready(tree):
                    self._grow_columns(tree)
            except tk.TclError:
                pass   # the dialog is closing
        if wait is not None:
            self._settle_job = self.after(max(1, int(wait * 1000)), self._settle_tables)

    def _sort_wait(self, tree) -> float:
        """How many seconds a table must wait before sorting again for arriving rows: none for one that sorts quickly
        (under SORT_SLOW), else until the time since its last sort is its sort's time over SORT_SHARE."""
        took = getattr(tree, "_sort_took", 0.0)
        if tree._sort["col"] is None or took < self.SORT_SLOW:
            return 0.0
        return max(0.0, tree._sorted_at + took / self.SORT_SHARE - took - time.monotonic())

    def _fit_if_ready(self, tree) -> bool:
        """Fit a table's columns once, when it has rows and is on screen at its own width. Returns whether it did."""
        try:
            if tree._fitted or not tree.get_children("") or not tree.winfo_ismapped() or tree.winfo_width() <= 1:
                return False
        except tk.TclError:
            return False
        tree._fitted = True
        self.fit_columns(tree)
        return True

    def _grow_columns(self, tree):
        """Widen a fitted table's columns, up to FIT_MAX, for the rows inserted or changed since: the first fit may
        have seen only rows still empty (pages waiting to be crawled). Never narrows one, and leaves a table alone
        once the user has set its widths. Only the GROW_MEASURE longest texts of each column are measured, each text
        once (_text_widths), so rows arriving all the time cost little."""
        rows, tree._changed_rows = tree._changed_rows, set()
        if not rows or not tree._fitted or tree._user_sized:
            return
        rows = [iid for iid in rows if tree.exists(iid)]
        spec = ttk.Style(self).lookup(str(tree.cget("style")) or "Treeview", "font") or "TkDefaultFont"
        body = tkfont.Font(root=self, font=spec)
        pad, cap, grown = self.app.px(self.CELL_PAD), self.app.px(self.FIT_MAX), False
        for col in self._columns(tree, shown=True):
            if col == "#0" or tree._natural.get(col, cap) >= cap:
                continue   # the tree column's indent is for a fit to measure
            texts = sorted({self.cell_text(tree, iid, col) for iid in rows}, key=len, reverse=True)
            need = max([0] + [self._text_width(body, str(spec), t) + pad for t in texts[:self.GROW_MEASURE]])
            if need > tree._natural[col]:
                tree._natural[col] = min(need, cap)
                grown = True
        if grown:
            self.fill_room(tree)

    def _text_width(self, font, spec: str, text: str) -> int:
        """A text's width in font (spec, its description, keys the cache), measured once: a table repeats its
        values (statuses, yes and no)."""
        cache = self.__dict__.setdefault("_measured", {})
        key = (spec, text)
        if key not in cache:
            if len(cache) > 20000:
                cache.clear()
            cache[key] = font.measure(text)
        return cache[key]

    def fit_columns(self, tree):
        """Make each column as wide as its heading and its widest cell, up to FIT_MAX; then, if they are wider than
        the table and the columns that stretch can give up the excess, take it from them, widest first, down to their
        headings (when they can't, the table scrolls, and narrowing them would only hide their text); then fill the
        room left (fill_room). Generates <<ColumnsFitted>> on the tree."""
        style = ttk.Style(self)
        name = str(tree.cget("style")) or "Treeview"
        body = tkfont.Font(root=self, font=style.lookup(name, "font") or "TkDefaultFont")
        head = tkfont.Font(root=self, font=style.lookup(name + ".Heading", "font") or "TkHeadingFont")
        rows = self._rows(tree, self.FIT_ROWS)
        tree._changed_rows = set()
        widths, floors = {}, {}
        for col in self._columns(tree, shown=True):
            floor = self._heading_floor(tree, col, head)
            width = max([floor] + self._fit_widths(tree, col, rows, body))
            widths[col], floors[col] = max(floor, min(width, self.app.px(self.FIT_MAX))), floor
        excess = sum(widths.values()) - self.inside_width(tree)
        stretching = [c for c in widths if c in tree._stretch]
        if excess > sum(widths[c] - floors[c] for c in stretching):
            excess = 0
        for col in sorted(stretching, key=lambda c: -widths[c]):
            if excess <= 0:
                break
            give = min(excess, widths[col] - floors[col])
            widths[col] -= give
            excess -= give
        tree._natural.update(widths)
        self.fill_room(tree)
        tree.event_generate("<<ColumnsFitted>>")

    # ---------------------------------------------------------------- keeping it
    def save_layout(self):
        """Store the size, place, maximized state, user-set column widths, sorts and dividers in [dialogs]."""
        self._track_layout()
        if self._normal_geometry:
            self._put(self._normal_geometry, "geometry")
        self._put("zoomed" if self._is_dialog_zoomed() else "normal", "state")
        for name, tree in self._tables.items():
            if tree._user_sized:
                widths = {c: tree._natural.get(c, w) for c, w in self._widths(tree).items()}
                self._put(" ".join(f"{c}:{w}" for c, w in widths.items()), "columns", name)
            st = tree._sort
            if st["col"] is not None:
                self._put(f"{st['col']} {'descending' if st['reverse'] else 'ascending'}", "sort", name)
        for name, pane in self._sashes.items():
            try:
                self._put("{},{}".format(*pane.sash_coord(0)), "sash", name)
            except tk.TclError:
                pass

    def destroy(self):
        """Keep the layout, cancel the dialog's jobs, then close it."""
        if not self._layout_saved:
            self._layout_saved = True
            for job in [self._settle_job, self._zoom_job] + self._sash_jobs:
                if job is not None:
                    try:
                        self.after_cancel(job)
                    except tk.TclError:
                        pass
            self._settle_job = self._zoom_job = None
            self._sash_jobs = []
            try:
                self.save_layout()
            except tk.TclError:
                pass   # never stop the dialog closing
        super().destroy()
# <<< copied from gui/gui_base.py block dialog-layout


# >>> copied from gui/gui_base.py block table-pane
class FillColumn:
    """Mixed in ahead of DialogLayout (class Report(FillColumn, DialogLayout, tk.Toplevel), or through TablePane): a
    fitted table with room left over first widens the columns the fit cut short at FIT_MAX (long paths), so they show
    their text whole where the table is wide enough, then gives what is left to the right-most column, as
    DialogLayout does, or to the one FILL_COLUMNS names (table name -> column) for a table with a reason to differ. refit() fits a table again when it is
    filled anew (after a filter change, a new run), so it suits what it shows now; widths the user dragged are kept
    only until then."""

    FILL_COLUMNS: dict = {}

    def fit_columns(self, tree):
        """Fit as DialogLayout does, then share the room left among the columns cut short, then the fill column."""
        super().fit_columns(tree)
        spare = self.inside_width(tree) - sum(tree._natural[c] for c in self._columns(tree, shown=True))
        if spare > 0 and self._uncap(tree, spare):
            self.fill_room(tree)

    def fill_targets(self, tree) -> list:
        """The column FILL_COLUMNS names for the table, if any, else the right-most (DialogLayout)."""
        name = next((n for n, t in self._tables.items() if t is tree), "")
        col = self.FILL_COLUMNS.get(name)
        return [col] if col else super().fill_targets(tree)

    def _uncap(self, tree, spare: int) -> int:
        """Widen the columns fitted at FIT_MAX towards their widest cell, sharing spare in proportion to what each
        needs when it can't give them all of it. Returns the room used."""
        cap = self.app.px(self.FIT_MAX)
        capped = [c for c in self._columns(tree, shown=True) if tree._natural[c] == cap]
        if not capped:
            return 0
        style = ttk.Style(self)
        body = tkfont.Font(root=self, font=style.lookup(str(tree.cget("style")) or "Treeview", "font")
                           or "TkDefaultFont")
        rows = self._rows(tree, self.FIT_ROWS)
        need = {c: max([0] + self._fit_widths(tree, c, rows, body)) - cap for c in capped}
        total = sum(n for n in need.values() if n > 0)
        used = 0
        for c, n in need.items():
            if n > 0:
                more = n if total <= spare else n * spare // total
                tree._natural[c] = cap + more
                used += more
        return used

    def refit(self, tree):
        """Fit tree's columns again once the rows about to be inserted have settled (an empty table waits)."""
        tree._user_sized = tree._fitted = False

    def save_layout(self):
        """Keep the layout as DialogLayout does, forgetting dragged widths that a refit has replaced."""
        super().save_layout()
        for name, tree in self._tables.items():
            if not tree._user_sized:
                self._put("", "columns", name)


class TablePane(FillColumn, DialogLayout, tk.Frame):
    """A part of the main window (not a popup) with tables that sort by a heading click, fit their columns and
    remember both, as block dialog-layout's do: class Results(TablePane), calling TablePane.__init__(self, parent,
    app, bg=...) first, then track_columns() as a dialog does. Only the table part of DialogLayout is set up; its
    window parts (size, place, maximized, the close button) do nothing here. The main window's _on_close calls
    save_layout() on each pane before saving the settings; LAYOUT_KEY names the pane's keys in [dialogs]."""

    def __init__(self, parent, app, **frame_options):
        tk.Frame.__init__(self, parent, **frame_options)
        self.app = app
        # The table part of init_layout(), which would also take over a popup's close button and track its size.
        self._tables, self._sashes, self._arrows = {}, {}, {}
        self._normal_geometry, self._zoomed, self._layout_saved = "", False, False
        self._settle_job = self._zoom_job = None
        self._sash_jobs, self._unsettled = [], []

    def _track_layout(self, e=None):
        """A pane has no size or place of its own to keep."""

    def _is_dialog_zoomed(self) -> bool:
        """A pane is never maximized."""
        return False
# <<< copied from gui/gui_base.py block table-pane


# >>> copied from gui/gui_base.py block table-filters
FILTER_BLANK = "(blank)"   # how a filter lists an empty cell


def filter_order(value: str) -> tuple:
    """How a filter lists a column's values: numbers in order (8.8 before 35.9), then texts in any case, then blank."""
    if value == "":
        return (2, 0, "")
    number = number_of(value)
    if number is not None:
        return (0, number, value)
    return (1, 0, value.lower())


class ContainsFilter:
    """A search filter on a column of texts (URLs, names): the rows whose text contains text, in any case, or with
    invert those whose text doesn't. TableFilters keeps it where a value filter keeps its set of values, so `value in
    it` says whether a row passes."""

    def __init__(self, text: str, invert: bool = False):
        self.text, self.invert = text, bool(invert)
        self._folded = text.casefold()

    def __contains__(self, value: str) -> bool:
        return (self._folded in value.casefold()) != self.invert


def number_of(text: str):
    """The number a cell or a field holds ("12", "1,234", "-3.5"), or None when it isn't one (blank, a text)."""
    text = str(text).replace(",", "").strip()
    try:
        number = float(text)
    except ValueError:
        return None
    return number if number == number and abs(number) != float("inf") else None


NUMBER_OPERATORS = ("=", "≠", ">", "≥", "<", "≤", "between")


class NumberFilter:
    """A filter on a column of counts: the rows whose number compares with value as op says (one of
    NUMBER_OPERATORS), or for "between" lies from low to high, both included, None meaning no limit. A cell that
    isn't a number (blank: a row not counted yet) passes only with blanks. TableFilters keeps it where a value
    filter keeps its set of values, so `value in it` says whether a row passes."""

    def __init__(self, op: str, low=None, high=None, blanks: bool = False):
        if op not in NUMBER_OPERATORS:
            raise ValueError(f"unknown operator {op!r}")
        if op != "between" and low is None:
            raise ValueError(f"{op} needs a number")
        self.op, self.low, self.high, self.blanks = op, low, (high if op == "between" else None), bool(blanks)

    def __contains__(self, value: str) -> bool:
        n = number_of(value)
        if n is None:
            return self.blanks
        op, low, high = self.op, self.low, self.high
        if op == "between":
            return (low is None or n >= low) and (high is None or n <= high)
        return {"=": n == low, "≠": n != low, ">": n > low, "≥": n >= low, "<": n < low, "≤": n <= low}[op]

# A URL column's filter (url_columns): the search, and the shape of the address.
URL_EXTENSION_RE = re.compile(r"[^/.]\.([A-Za-z0-9]{1,10})$|^\.([A-Za-z0-9]{1,10})$")   # "a.php", and ".env" too
URL_ENCODED_RE = re.compile(r"%[0-9A-Fa-f]{2}")
URL_TRAVERSAL_RE = re.compile(r"\.\.[/\\]|[/\\]\.\.$")
UNUSUAL_KINDS = (("encoded", "%-encoded"), ("non_ascii", "Non-ASCII"), ("double_slash", "Double //"),
                 ("traversal", "../ traversal"))
URL_ENDINGS = (("", "Any"), ("slash", "/"), ("extension", "An extension"), ("neither", "Neither"))
URL_QUERIES = (("", "Any"), ("with", "With ?"), ("without", "Without"))
URL_CASES = (("", "Any"), ("upper", "Has uppercase"), ("lower", "Lowercase only"))
NO_FOLDER = "(none)"   # the top folder of an address at the site's root: /, /index.php


class UrlShape:
    """What a URL filter asks of an address (url_shape): its target (the path and query, without the site), path and
    query, the parameters the query names, how the path ends, its extension, depth and top folder, which unusual
    characters it has, and whether its path has uppercase."""

    __slots__ = ("target", "path", "query", "parameters", "ending", "extension", "depth", "folder", "unusual",
                 "upper")


@functools.lru_cache(maxsize=65536)
def url_shape(value: str):
    """The shape of a URL cell: a path (/blog/?s=x), or a whole address (https://site/blog/) read by its path; None
    for a blank one ("" or "-"). The depth counts the path's parts (/ is 0, /blog/ 1, /blog/a.php 2); the top folder
    is the first part when a / follows it, else NO_FOLDER. Cached: a drop-down asks again of each row as its fields
    change, and a table repeats its addresses."""
    value = value.strip()
    if value in ("", "-"):
        return None
    if "://" in value.split("?", 1)[0]:
        rest = value.split("://", 1)[1]
        host = rest.split("?", 1)[0].split("/", 1)[0]
        value = rest[len(host):]
        value = value if value.startswith("/") else "/" + value
    path, _, query = value.partition("?")
    path = path.split("#", 1)[0]
    s = UrlShape()
    s.target, s.path, s.query = value, path, query
    s.parameters = {p.split("=", 1)[0].casefold() for p in re.split(r"[&;]", query) if p}
    parts = [p for p in path.split("/") if p]
    found = URL_EXTENSION_RE.search(path.rsplit("/", 1)[-1])
    s.extension = (found.group(1) or found.group(2)).lower() if found and not path.endswith("/") else ""
    s.ending = "slash" if path.endswith("/") else "extension" if s.extension else "neither"
    s.depth = len(parts)
    s.folder = f"/{parts[0]}/" if parts and (len(parts) > 1 or path.endswith("/")) else NO_FOLDER
    decoded = urllib.parse.unquote(urllib.parse.unquote(value))
    unusual = set()
    if URL_ENCODED_RE.search(value):
        unusual.add("encoded")
    if any(ord(c) > 127 for c in decoded) or "\\x" in value:   # Apache writes a byte it won't show as \xNN
        unusual.add("non_ascii")
    if "//" in path or "//" in decoded.partition("?")[0]:
        unusual.add("double_slash")
    if URL_TRAVERSAL_RE.search(decoded):
        unusual.add("traversal")
    s.unusual = frozenset(unusual)
    s.upper = any(c.isupper() for c in URL_ENCODED_RE.sub("", path))
    return s


class UrlFilter:
    """A filter on a URL column (url_columns): the rows whose address contains text, in any case (or with invert
    doesn't), and has the shape asked for. Each blank or empty part asks nothing: ending (URL_ENDINGS), query
    (URL_QUERIES) and a parameter the query names, extensions and folders (any of them; lowercase extensions without
    the dot, folders as /wp-admin/ or NO_FOLDER), depth from low to high (None for no limit), unusual (rows with any
    of these UNUSUAL_KINDS) and case (URL_CASES). A blank cell passes only a search. An app adds a test of its own in
    a subclass: its own argument, shaped() and shape_passes(). TableFilters keeps it where a search keeps its
    ContainsFilter."""

    def __init__(self, text: str = "", invert: bool = False, ending: str = "", query: str = "",
                 parameter: str = "", extensions=(), folders=(), low=None, high=None, unusual=(), case: str = ""):
        self.text, self.invert = text, bool(invert)
        self.ending, self.query, self.parameter = ending, query, parameter.strip()
        self.extensions = frozenset(e.lower().lstrip(".") for e in extensions)
        self.folders = frozenset(folders)
        self.low, self.high = low, high
        self.unusual, self.case = frozenset(unusual), case
        self._search = ContainsFilter(text, invert) if text else None

    def shaped(self) -> bool:
        """Whether the filter asks anything of the address's shape (beyond the search)."""
        return bool(self.ending or self.query or self.parameter or self.extensions or self.folders
                    or self.low is not None or self.high is not None or self.unusual or self.case)

    def empty(self) -> bool:
        """Whether the filter asks nothing at all: every row passes, so the drop-down takes it off."""
        return self._search is None and not self.shaped()

    def shape_passes(self, s: UrlShape) -> bool:
        """Whether an address of shape s (not blank) has the shape asked for."""
        if self.ending and s.ending != self.ending:
            return False
        if self.query == "with" and not s.query or self.query == "without" and s.query:
            return False
        if self.parameter and self.parameter.casefold() not in s.parameters:
            return False
        if self.extensions and s.extension not in self.extensions or self.folders and s.folder not in self.folders:
            return False
        if self.low is not None and s.depth < self.low or self.high is not None and s.depth > self.high:
            return False
        if self.unusual and not self.unusual & s.unusual:
            return False
        return not self.case or s.upper == (self.case == "upper")

    def __contains__(self, value: str) -> bool:
        if self._search is not None and value not in self._search:
            return False
        if not self.shaped():
            return True
        s = url_shape(value)
        return s is not None and self.shape_passes(s)


class TableFilters:
    """Mixed in ahead of the layout (class Results(TableFilters, TablePane), or a dialog's class Report(TableFilters,
    DialogLayout, tk.Toplevel)) for flat tables (show="headings") whose rows can be filtered by the values of some
    columns. A right-click on such a column's heading opens FILTER_DROPDOWN (gui-light's FilterDropDown, block
    light-filter): every value the column has, each with how many rows the other columns' filters let through have
    it (0 for none), checked to be shown. A filtered column's heading shows a funnel (mark_heading). A row passes
    when every filter of its table lets its value through.

    A column of texts too varied to list (URLs) can be searched instead: given in search_columns, its right-click opens
    SEARCH_DROPDOWN (gui-light's SearchDropDown), and set_search keeps a ContainsFilter on it, which shows the rows
    whose text contains what was typed, in any case (or, inverted, those whose text doesn't). It has the funnel, and
    clear_filters, clear_all_filters and any_filtered treat it as any other filter.

    A column of addresses (URLs, referrers) given in url_columns has the search and more: its right-click opens
    URL_DROPDOWN (gui-light's UrlDropDown), and set_url_filter keeps a UrlFilter on it, which also asks the address's
    shape (how the path ends, a query and a parameter, extensions, depth, top folder, unusual characters, uppercase).
    Without a URL_DROPDOWN, such a column opens the search.

    A column of counts (numbers from 0 to thousands, too many to list as values) is filtered by comparing instead:
    given in number_columns, its right-click opens NUMBER_DROPDOWN (gui-light's NumberDropDown), and set_number keeps
    a NumberFilter on it (=, ≠, >, ≥, <, ≤ a number, or between two, blank cells shown or not), with the funnel.
    column_numbers gives the drop-down the column's cells in the rows the other filters let through, for its range,
    its presets and its count of the rows matching. Numbers that are codes (statuses) are values, not counts.

    The table keeps each row's texts in the filtered columns: the app calls filter_row(tree, iid, cells) after each
    insert or change, which shows or hides that row at once, and a filter needn't ask Tk for each cell (half a
    millisecond each under X). Rows hidden are detached, so tree.get_children() is the rows shown, filter_rows(tree)
    every row; a deleted row is forgotten. A filter change shows the rows passing with one set_children call and sorts
    them at once (a move per row walks the rows before it: seconds with 20,000 rows). Each filter change generates
    <<FiltersChanged>> on the pane or dialog, for a count of the rows shown."""

    FILTER_DROPDOWN = None   # the drop-down class: FilterDropDown from gui-light's block light-filter
    SEARCH_DROPDOWN = None   # the search columns' drop-down: SearchDropDown from gui-light's block light-filter
    NUMBER_DROPDOWN = None   # the count columns' drop-down: NumberDropDown from gui-light's block light-filter
    URL_DROPDOWN = None      # the URL columns' drop-down: UrlDropDown from gui-light's block light-filter

    def track_filters(self, tree, columns, bind: bool = True, search_columns=(), number_columns=(), url_columns=()):
        """Let tree's rows be filtered by the values of columns, searched in search_columns, compared with numbers in
        number_columns, and searched and shaped in url_columns (searched too: a search column); call after
        track_columns. With bind, a right-click on a heading opens its filter; an app with its own right-click on rows
        calls filter_click() from its handler instead."""
        tree._value_columns = tuple(columns)
        tree._url_columns = tuple(c for c in url_columns if c not in tree._value_columns)
        tree._search_columns = tuple(dict.fromkeys(c for c in tuple(search_columns) + tree._url_columns
                                                   if c not in tree._value_columns))   # each once
        tree._number_columns = tuple(c for c in number_columns
                                     if c not in tree._value_columns and c not in tree._search_columns)
        tree._filter_columns = tree._value_columns + tree._search_columns + tree._number_columns   # each row's texts
        tree._filters = {}    # column -> the set of values shown, a ContainsFilter, a NumberFilter or a UrlFilter
        tree._cells = {}      # iid -> {column: its text}, for every row, shown or hidden
        tree._hidden = set()  # the rows a filter hides, detached from the table
        delete = tree.delete

        def _delete(*items):
            """Forget the rows deleted."""
            for iid in items:
                tree._cells.pop(iid, None)
                tree._hidden.discard(iid)
            return delete(*items)
        tree.delete = _delete
        if bind:
            tree.bind("<Button-3>", lambda e, t=tree: self.filter_click(t, e), add="+")

    @staticmethod
    def column_at(tree, x: int) -> str:
        """The column at x in tree (its name, not its number), or "" for none."""
        index = int(tree.identify_column(x)[1:] or 0) - 1
        shown = tuple(tree["displaycolumns"])
        cols = list(tree["columns"]) if shown in (("#all",), ()) else list(shown)
        return cols[index] if 0 <= index < len(cols) else ""

    def filter_click(self, tree, e):
        """A right-click: on a filtered column's heading, open its filter. Returns "break" for a click on any
        heading, None elsewhere (a row: the app's own menu, if it has one)."""
        if tree.identify_region(e.x, e.y) != "heading":
            return None
        col = self.column_at(tree, e.x)
        if col in tree._filter_columns:
            self.open_filter(tree, col, e.x_root, e.y_root)
        return "break"

    def open_filter(self, tree, col: str, x: int, y: int):
        """Open the drop-down of col's filter at the screen point x, y: the URL filter for a URL column (the search
        without a URL_DROPDOWN), the search for a search column, the comparison for a count column."""
        kind = (self.URL_DROPDOWN if col in tree._url_columns and self.URL_DROPDOWN is not None
                else self.SEARCH_DROPDOWN if col in tree._search_columns
                else self.NUMBER_DROPDOWN if col in tree._number_columns else self.FILTER_DROPDOWN)
        return kind(self.app, self, tree, col, x, y)

    def filter_row(self, tree, iid: str, cells: dict):
        """Note a row's texts (a dict that may hold every column's) after an insert or a change, and show the row or
        hide it as the filters say."""
        row = tree._cells[iid] = {c: str(cells.get(c, "")) for c in tree._filter_columns}
        shown = self._passes(tree, row)
        if shown and iid in tree._hidden:
            tree._hidden.discard(iid)
            tree.move(iid, "", "end")
            self._table_changed(tree)   # sorted into place once Tk is idle
        elif not shown and iid not in tree._hidden:
            tree._hidden.add(iid)
            tree.detach(iid)

    @staticmethod
    def _passes(tree, row: dict) -> bool:
        """Whether every filter of tree lets a row with these texts through."""
        return all(row.get(col, "") in allowed for col, allowed in tree._filters.items())

    @staticmethod
    def filter_rows(tree) -> list:
        """Every row of tree, shown or hidden by a filter, in the order they were first noted."""
        return list(tree._cells)

    @staticmethod
    def column_values(tree, col: str) -> dict:
        """Each value of col that any row of tree has, shown or hidden, with how many rows the other columns'
        filters let through have it (col's own filter left out, so its drop-down counts what checking a value would
        show): 0 for a value only rows those filters hide have."""
        others = [(c, allowed) for c, allowed in tree._filters.items() if c != col]
        counts: dict = {}
        for row in tree._cells.values():
            v = row.get(col, "")
            counts[v] = counts.get(v, 0) + all(row.get(c, "") in allowed for c, allowed in others)
        return counts

    @staticmethod
    def column_numbers(tree, col: str) -> list:
        """col's text in each row the other columns' filters let through, shown or hidden (col's own filter left
        out), for a count column's drop-down: its range, its presets and how many rows a comparison would show."""
        others = [(c, allowed) for c, allowed in tree._filters.items() if c != col]
        return [row.get(col, "") for row in tree._cells.values()
                if all(row.get(c, "") in allowed for c, allowed in others)]

    @staticmethod
    def filter_of(tree, col: str):
        """The values col's filter shows (a search column's ContainsFilter, a count column's NumberFilter, a URL
        column's UrlFilter), or None when it has none."""
        return tree._filters.get(col)

    def set_number(self, tree, col: str, number_filter):
        """Show only the rows whose number in col a NumberFilter lets through (None: no filter on col), and mark the
        heading."""
        if number_filter is None:
            self.set_filter(tree, col, None)
            return
        tree._filters[col] = number_filter
        self.mark_heading(tree, col, True)
        self._show_passing(tree)

    def set_url_filter(self, tree, col: str, url_filter):
        """Show only the rows whose address in col a UrlFilter lets through (None: no filter on col), and mark the
        heading."""
        if url_filter is None:
            self.set_filter(tree, col, None)
            return
        tree._filters[col] = url_filter
        self.mark_heading(tree, col, True)
        self._show_passing(tree)

    def set_search(self, tree, col: str, text: str, invert: bool = False):
        """Show only the rows whose text in col contains text, in any case (with invert, those whose text doesn't);
        blank text takes col's search off. Marks the heading."""
        if text == "":
            self.set_filter(tree, col, None)
            return
        tree._filters[col] = ContainsFilter(text, invert)
        self.mark_heading(tree, col, True)
        self._show_passing(tree)

    def set_filter(self, tree, col: str, allowed):
        """Show only the rows whose text in col is one of allowed (None: no filter on col), and mark the heading."""
        if allowed is None:
            tree._filters.pop(col, None)
        else:
            tree._filters[col] = set(allowed)
        self.mark_heading(tree, col, col in tree._filters)
        self._show_passing(tree)

    def clear_filters(self, tree):
        """Take every filter off tree and show all its rows."""
        for col in list(tree._filters):
            del tree._filters[col]
            self.mark_heading(tree, col, False)
        self._show_passing(tree)

    def clear_all_filters(self):
        """Take every filter off every table tracked with filters (for a Clear filters button), each table filtered
        showing all its rows again."""
        for tree in self._tables.values():
            if getattr(tree, "_filters", None):
                self.clear_filters(tree)

    def any_filtered(self) -> bool:
        """Whether a filter is set on any table tracked with filters (a Clear filters button is on only then)."""
        return any(getattr(tree, "_filters", None) for tree in self._tables.values())

    def _show_passing(self, tree):
        """Show the rows every filter lets through, in one call, sorted at once, and say so."""
        rows = self.filter_rows(tree)
        shown = [iid for iid in rows if self._passes(tree, tree._cells[iid])]
        tree._hidden = set(rows) - set(shown)
        tree.set_children("", *shown)
        self.rows_changed(tree)   # sorted now, not when a slow table's sort is next due
        self.event_generate("<<FiltersChanged>>")

    @staticmethod
    def hidden_count(tree) -> int:
        """How many rows of tree a filter hides."""
        return len(tree._hidden)

    @staticmethod
    def filtered(tree) -> bool:
        """Whether a filter is set on tree."""
        return bool(tree._filters)
# <<< copied from gui/gui_base.py block table-filters


# >>> copied from gui/gui_base.py block background
_TK_THREAD = [None]   # the thread Tk runs on, once keep_tk_cleanup_on_its_thread has been called
_LEFT_FOR_TK = []     # Tk objects the garbage collector met on another thread, kept for Tk's thread to clean up


def keep_tk_cleanup_on_its_thread():
    """Make Tk's variables, images and fonts clean up on Tk's thread only (call it on that thread; Background does).
    Each has a __del__ that calls Tk, and the garbage collector runs on whichever thread happens to allocate: once
    a closed dialog's StringVars are garbage, a worker thread building a large result collects them, its call to Tk
    waits for Tk's thread, and if that thread is waiting for a lock the worker holds, the window freezes for good
    (Website Crawler did, saving a project after a label dialog). Off Tk's thread, __del__ now only leaves a twin
    of the object (the same attributes) for hand_tk_cleanup_over to drop on Tk's thread."""
    first = _TK_THREAD[0] is None
    _TK_THREAD[0] = threading.get_ident()
    if not first:
        return
    classes = [tk.Variable, tk.Image, tkfont.Font]
    pil = sys.modules.get("PIL.ImageTk")   # Pillow's images delete their Tk image too
    classes += [c for c in (getattr(pil, "PhotoImage", None), getattr(pil, "BitmapImage", None)) if c is not None]
    for cls in classes:
        _wrap_tk_cleanup(cls)


def _wrap_tk_cleanup(cls):
    """Replace cls.__del__ with one that runs only on Tk's thread."""
    original = cls.__del__

    def __del__(self):
        """Clean up on Tk's thread; on another, leave a twin for it."""
        if threading.get_ident() == _TK_THREAD[0]:
            original(self)
            return
        twin = object.__new__(type(self))
        twin.__dict__.update(self.__dict__)
        _LEFT_FOR_TK.append(twin)
    cls.__del__ = __del__


def hand_tk_cleanup_over():
    """On Tk's thread: clean up the Tk objects the garbage collector met on other threads."""
    while _LEFT_FOR_TK:
        _LEFT_FOR_TK.pop()   # the last reference: its __del__ runs here


class Background:
    """Work that can block for long (listing a folder, a drive's label, a query on a large database, a copy) run on a
    thread, so the window never waits on a sleeping disk or a lost network share, with its result handed back on
    Tk's thread. self.background = Background(self) in the window; self.background.close() in _on_close.

    start(key, work, done) runs work() on a daemon thread, then done(result, error) on Tk's thread, error being the
    exception work raised, or None. work must not touch Tk: it gets its inputs as arguments (a copy of what may change
    meanwhile) and opens its own database connection. start first waits up to QUICK seconds, so quick work shows at
    once, with no flash of a placeholder, and returns True once done has run; past that it returns False (show a
    placeholder: "Loading…"), and a poll every POLL_MS hands the result over. Only the newest job of a key reports: a
    job started while one of its key runs waits for it, replacing any job waiting before it, and the running one's
    result is dropped as out of date. A thread stuck on a disk can't be stopped; being a daemon, it ends with the
    app.

    A job that writes something the user asked for (a save, an export) is started with save=True: being on a daemon
    thread, it would otherwise be cut off when the window closes, with nothing said. No later job of its key replaces
    it, its done always runs, and _on_close waits for it, first thing:

        if not self.background.saves_done(self._on_close, ask=self._ask_close_anyway):
            self._set_status("Finishing the save before closing…")
            return

    Any thread of the app (these, a crawler's, a scanner's) may run the garbage collector, which must not clean up
    Tk's objects there (see keep_tk_cleanup_on_its_thread): a Background keeps that cleanup on Tk's thread, handing
    it over every CLEANUP_MS, so an app with threads makes one when its window opens, even before it has work for
    it."""

    QUICK = 0.05     # seconds start waits before leaving the work to the poll: below what a click feels
    POLL_MS = 40
    CLEANUP_MS = 500

    def __init__(self, widget):
        self.widget = widget
        self._running: dict = {}   # key -> the job running: its finished Event, result, error and done
        self._waiting: dict = {}   # key -> [(work, done, save)], to start in turn when the key's running job ends
        self._then = None          # what to call once every save is done: the window's _on_close
        self._asking = False       # saves_done's question on the screen
        self._poll_job = None
        self._closed = False
        keep_tk_cleanup_on_its_thread()
        self._cleanup_job = widget.after(self.CLEANUP_MS, self._cleanup)

    def _cleanup(self):
        """Clean up the Tk objects left by other threads, and come back."""
        try:
            hand_tk_cleanup_over()
        finally:   # one failure must not end the cleanup for good
            self._cleanup_job = self.widget.after(self.CLEANUP_MS, self._cleanup)

    def start(self, key, work, done, save: bool = False) -> bool:
        """Run work() on a thread and done(result, error) on Tk's thread; True when done has already run. save says
        that work writes something the user would lose, so it always runs to its end."""
        if self._closed:
            return False
        if key in self._running:
            self._waiting[key] = [w for w in self._waiting.get(key, []) if w[2]] + [(work, done, save)]
            return False
        job = self._launch(key, work, done, save)
        if job["finished"].wait(self.QUICK):
            self._hand_over(key)
            return True
        self._schedule()
        return False

    def busy(self, key=None) -> bool:
        """Whether a job of key (of any key, when None) is running or waiting to report."""
        return bool(self._running) if key is None else key in self._running

    def saving(self) -> bool:
        """Whether a job started with save=True is running or waiting to start."""
        return any(job["save"] for job in self._running.values()) or any(
            w[2] for waiting in self._waiting.values() for w in waiting)

    def saves_done(self, then, ask=None) -> bool:
        """For _on_close: True when no save is under way, so the window can close. Otherwise False, and then() (the
        window's _on_close again) is called once they are all done; one that fails calls the closing off, so the
        user reads why and can save again. Asked again meanwhile (a second click on Close: the share may be gone, and
        the save never end), ask() puts the question, and True closes without waiting."""
        if not self.saving():
            self._then = None
            return True
        if self._asking:
            return False
        again, self._then = self._then is not None, then
        if not again or ask is None:
            return False
        self._asking = True   # the saves may end while the question is on the screen: _poll leaves then to us
        try:
            anyway = ask()
        finally:
            self._asking = False
        if anyway or (self._then is not None and not self.saving()):
            self._then = None
            return True
        return False

    def cancel(self, key):
        """Drop the result of key's job, and any job waiting behind it (the thread itself runs on). Not for a key
        that saves."""
        self._waiting.pop(key, None)
        job = self._running.get(key)
        if job is not None:
            job["done"] = lambda result, error: None

    def close(self):
        """Drop every result and stop polling: the window is closing."""
        self._closed = True
        self._waiting.clear()
        self._running.clear()
        self._then = None
        for name in ("_poll_job", "_cleanup_job"):
            if getattr(self, name) is not None:
                try:
                    self.widget.after_cancel(getattr(self, name))
                except tk.TclError:
                    pass
                setattr(self, name, None)

    def _launch(self, key, work, done, save: bool = False) -> dict:
        """Start work on a daemon thread as key's running job."""
        job = {"finished": threading.Event(), "result": None, "error": None, "done": done, "save": save}

        def run():
            """The thread: work's result, or the exception it raised."""
            try:
                job["result"] = work()
            except BaseException as exc:
                job["error"] = exc
            finally:
                job["finished"].set()
        self._running[key] = job
        threading.Thread(target=run, name=f"background {key}", daemon=True).start()
        return job

    def _hand_over(self, key):
        """key's job has finished: start the job waiting behind it, if any (this result is out of date, unless it is
        a save's), or call its done with the result."""
        job = self._running.pop(key)
        waiting = self._waiting.pop(key, None)
        if waiting:
            self._launch(key, *waiting[0])
            if waiting[1:]:
                self._waiting[key] = waiting[1:]
            self._schedule()
            if not job["save"]:
                return
        if job["save"] and job["error"] is not None:
            self._then = None   # not saved: the window stays open to say so
        job["done"](job["result"], job["error"])

    def _schedule(self):
        """Poll for finished jobs while any runs."""
        if self._poll_job is None and self._running and not self._closed:
            self._poll_job = self.widget.after(self.POLL_MS, self._poll)

    def _poll(self):
        """Hand over the results of the jobs that have finished."""
        self._poll_job = None
        try:
            for key, job in list(self._running.items()):
                if job["finished"].is_set() and self._running.get(key) is job:   # a done may start new jobs
                    self._hand_over(key)
        finally:
            self._schedule()
        if self._then is not None and not self._asking and not self.saving():
            then, self._then = self._then, None
            then()
# <<< copied from gui/gui_base.py block background


# >>> copied from gui/gui_base.py block file-dialogs
class OPENFILENAMEW(ctypes.Structure):
    """comdlg32's OPENFILENAMEW, with its sizes written out (DWORD 32 bits, WORD 16, pointers the platform's), so the
    layout is Windows's on any 64-bit system and a test can check it (152 bytes)."""
    _fields_ = [("lStructSize", ctypes.c_uint32), ("hwndOwner", ctypes.c_void_p), ("hInstance", ctypes.c_void_p),
                ("lpstrFilter", ctypes.c_void_p), ("lpstrCustomFilter", ctypes.c_void_p),
                ("nMaxCustFilter", ctypes.c_uint32), ("nFilterIndex", ctypes.c_uint32),
                ("lpstrFile", ctypes.c_void_p), ("nMaxFile", ctypes.c_uint32), ("lpstrFileTitle", ctypes.c_void_p),
                ("nMaxFileTitle", ctypes.c_uint32), ("lpstrInitialDir", ctypes.c_void_p),
                ("lpstrTitle", ctypes.c_void_p), ("Flags", ctypes.c_uint32), ("nFileOffset", ctypes.c_uint16),
                ("nFileExtension", ctypes.c_uint16), ("lpstrDefExt", ctypes.c_void_p), ("lCustData", ctypes.c_void_p),
                ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", ctypes.c_void_p), ("pvReserved", ctypes.c_void_p),
                ("dwReserved", ctypes.c_uint32), ("FlagsEx", ctypes.c_uint32)]


# Explorer style, the path must exist, the process's current folder left alone, no read-only box; an Open dialog's
# file must exist, and a Save dialog asks before replacing one.
OFN_OPEN_FLAGS = 0x00080000 | 0x00000800 | 0x00000008 | 0x00000004 | 0x00001000
OFN_SAVE_FLAGS = 0x00080000 | 0x00000800 | 0x00000008 | 0x00000004 | 0x00000002
ALL_FILES = (("All files", "*"),)


def dialog_folder(path: str) -> str:
    """The folder a file dialog opens at for a path: the path itself when it is a folder, else its folder (a
    wildcard's too), or the nearest one above it that is there; "" when the path is blank or none of it is there.
    The path is kept as written (a mounted vault's folder isn't resolved to where it really is)."""
    path = path.strip().strip('"').strip()
    if not path:
        return ""
    path = os.path.abspath(os.path.expanduser(path))
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    while not os.path.isdir(folder):
        parent = os.path.dirname(folder)
        if parent == folder:
            return ""
        folder = parent
    return folder


def windows_filter(filetypes) -> str:
    """Tk's filetypes ((("Images", "*.jpg *.png"), ("All files", "*"))) as Windows's filter text: each label and its
    patterns joined by ;, all ending in two nulls; Tk's "*" is Windows's "*.*"."""
    parts = []
    for label, patterns in filetypes:
        patterns = patterns.split() if isinstance(patterns, str) else list(patterns)
        parts += [label, ";".join("*.*" if p in ("*", "*.*") else p for p in patterns)]
    return "\0".join(parts) + "\0\0"


def dialog_file_name(path: str, folder: str) -> str:
    """The file an Open dialog starts with chosen in folder: the path's own file when it is there; for a wildcard (or
    a file that is gone), the newest file in folder matching the path's name, else the newest file in folder; "" for
    none. Windows's dialog goes to the folder of the file it is given, but may pass over a folder given alone (on the
    owner's computer it opened Downloads), so a file is chosen whenever there is one."""
    import fnmatch
    path = path.strip().strip('"').strip()
    if not folder or not path:
        return ""
    if os.path.isfile(path):
        return os.path.basename(path)
    pattern = os.path.basename(path)
    try:
        files = [(e.stat().st_mtime, e.name) for e in os.scandir(folder) if e.is_file()]
    except OSError:
        return ""
    matching = [f for f in files if fnmatch.fnmatch(f[1], pattern)]
    return max(matching or files)[1] if files else ""


def windows_initial_file(folder: str, name: str = "") -> str:
    """The file name Windows's Open or Save dialog starts with: the whole path of name in folder, or the folder alone
    ending in a separator when there is no name (a wildcard's path). Windows's dialog reopens where it was last used
    and passes over lpstrInitialDir, but goes to a path in its file name; the separator leaves the name box empty."""
    if not folder:
        return name
    return os.path.join(folder, name)   # with no name, the folder ending in a separator


def windows_file_dialog(owner: int, title: str, folder: str, name: str = "", filetypes=ALL_FILES,
                        save: bool = False, extension: str = ""):
    """Windows's own Open or Save dialog (GetOpenFileNameW, GetSaveFileNameW), opening in folder with name filled in:
    the path chosen, "" when cancelled, or None when the dialog failed. The folder is handed over as written."""
    buffer = ctypes.create_unicode_buffer(windows_initial_file(folder, name), 32768)
    texts = [ctypes.create_unicode_buffer(t) for t in (windows_filter(filetypes), folder, title,
                                                        extension.lstrip("."))]
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.hwndOwner = owner
    ofn.lpstrFilter = ctypes.addressof(texts[0])
    ofn.nFilterIndex = 1
    ofn.lpstrFile = ctypes.addressof(buffer)
    ofn.nMaxFile = len(buffer)
    ofn.lpstrInitialDir = ctypes.addressof(texts[1]) if folder else None
    ofn.lpstrTitle = ctypes.addressof(texts[2])
    ofn.lpstrDefExt = ctypes.addressof(texts[3]) if extension else None
    ofn.Flags = OFN_SAVE_FLAGS if save else OFN_OPEN_FLAGS
    comdlg32 = ctypes.windll.comdlg32
    if (comdlg32.GetSaveFileNameW if save else comdlg32.GetOpenFileNameW)(ctypes.byref(ofn)):
        return buffer.value
    return "" if comdlg32.CommDlgExtendedError() == 0 else None


def windows_folder_dialog(owner: int, title: str, folder: str):
    """Windows's own folder picker (IFileOpenDialog, picking folders), opening in folder: the folder chosen, "" when
    cancelled, or None when the dialog failed. The folder is handed to the shell as written."""
    import uuid

    def guid(text):
        """A GUID, as COM takes it."""
        return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)

    def address(value):
        """A pointer to a ctypes value, as an argument."""
        return ctypes.c_void_p(ctypes.addressof(value))

    def call(obj, index, *args):
        """Method index of a COM object's table, called with args (ctypes values): its HRESULT."""
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        prototype = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *(type(a) for a in args))
        return prototype(table[index])(obj, *args)
    ole32 = ctypes.windll.ole32
    started = ole32.CoInitializeEx(None, 2)   # apartment-threaded, as Tk's own dialogs are
    dialog, item, result, text = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if ole32.CoCreateInstance(guid("dc1c5a9c-e88a-4dde-a5a1-60f82a20aef7"), None, 1,
                                  guid("d57c7288-d4ad-4768-be02-9d969532d960"), ctypes.byref(dialog)) < 0:
            return None
        options = ctypes.c_uint32()
        call(dialog, 10, address(options))   # GetOptions, then SetOptions: folders, on disk, there, current one kept
        call(dialog, 9, ctypes.c_uint32(options.value | 0x20 | 0x40 | 0x800 | 0x8))
        call(dialog, 17, ctypes.c_wchar_p(title))   # SetTitle
        if folder and ctypes.windll.shell32.SHCreateItemFromParsingName(
                ctypes.c_wchar_p(folder), None, guid("43826d1e-e718-42ee-bc55-a1e261c37bfe"), ctypes.byref(item)) >= 0:
            call(dialog, 12, item)   # SetFolder
        shown = call(dialog, 3, ctypes.c_void_p(owner))   # Show
        if shown == 0x800704C7 - 2 ** 32:   # cancelled
            return ""
        if shown < 0 or call(dialog, 20, address(result)) < 0:   # GetResult
            return None
        if call(result, 5, ctypes.c_uint32(0x80058000), address(text)) < 0:   # GetDisplayName, the file-system path
            return None
        return ctypes.wstring_at(text.value)
    finally:
        if text.value:
            ole32.CoTaskMemFree(text)
        for obj in (result, item, dialog):
            if obj.value:
                call(obj, 2)   # Release
        if started in (0, 1):
            ole32.CoUninitialize()


def _windows_dialog(parent, ask, *args, **options):
    """On Windows, ask(owner window, *args, **options), one of Windows's own dialogs: its answer, or None when it
    failed or this isn't Windows (then Tk's dialog is used)."""
    if sys.platform != "win32":
        return None
    try:
        return ask(int(parent.winfo_toplevel().wm_frame(), 16), *args, **options)
    except Exception:   # anything amiss in the call: Tk's dialog instead
        return None


def _chosen(path) -> str:
    """A dialog's answer as a path, or "" for none (Tk's can answer () when cancelled)."""
    return os.path.normpath(path) if isinstance(path, str) and path else ""


def ask_open_file(parent, title: str, path: str = "", filetypes=ALL_FILES) -> str:
    """Ask for a file to open, starting in the folder of path (dialog_folder) with its file chosen when it is there:
    the path chosen, or "" when cancelled. Windows's own dialog on Windows, Tk's elsewhere or when it fails."""
    folder = dialog_folder(path)
    name = dialog_file_name(path, folder)
    chosen = _windows_dialog(parent, windows_file_dialog, title, folder, name, filetypes)
    if chosen is None:
        from tkinter import filedialog
        options = {"initialdir": folder} if folder else {}
        if name:
            options["initialfile"] = name
        chosen = filedialog.askopenfilename(parent=parent, title=title, filetypes=filetypes, **options)
    return _chosen(chosen)


def ask_save_file(parent, title: str, path: str = "", filetypes=ALL_FILES, extension: str = "") -> str:
    """Ask where to save a file, starting in the folder of path with its name filled in (the file need not be
    there); extension (".png") is added to a name typed without one. The path chosen, or "" when cancelled; the
    dialog asks before replacing a file. Windows's own dialog on Windows, Tk's elsewhere or when it fails."""
    folder = dialog_folder(path)
    path = path.strip().strip('"')
    name = os.path.basename(path) if path and not os.path.isdir(path) else ""
    chosen = _windows_dialog(parent, windows_file_dialog, title, folder, name, filetypes, save=True,
                             extension=extension)
    if chosen is None:
        from tkinter import filedialog
        options = {"initialdir": folder} if folder else {}
        if name:
            options["initialfile"] = name
        if extension:
            options["defaultextension"] = extension
        chosen = filedialog.asksaveasfilename(parent=parent, title=title, filetypes=filetypes, **options)
    return _chosen(chosen)


def ask_folder(parent, title: str, path: str = "") -> str:
    """Ask for a folder, starting at path's folder (dialog_folder): the folder chosen, or "" when cancelled. Windows's
    own picker on Windows, Tk's elsewhere or when it fails."""
    folder = dialog_folder(path)
    chosen = _windows_dialog(parent, windows_folder_dialog, title, folder)
    if chosen is None:
        from tkinter import filedialog
        options = {"initialdir": folder} if folder else {}
        chosen = filedialog.askdirectory(parent=parent, title=title, mustexist=True, **options)
    return _chosen(chosen)
# <<< copied from gui/gui_base.py block file-dialogs


# >>> copied from gui/window_lock.py block window-lock
class WindowLock:
    """One window per working folder, since two would share and overwrite the same settings and data files.
    The first window locks <APP_ID>.lock in the working folder (the system drops the lock when the process ends,
    even in a crash) and listens on a local port written in that file, with a random token made for this window;
    a second launch can't take the lock, so it sends its options and the token to that port and exits. A message
    without the token is dropped: any program on the computer, another user's too, can connect to the port. The window
    takes what is in messages from a repeating job on Tk's thread, and asks before replacing what the user has open."""

    LOCK_OFFSET = 64     # the byte locked, past the port and token, so a second launch can read them (Windows locks
    #                      are mandatory: a locked byte can't be read)

    def __init__(self, folder: str):
        self.path = os.path.join(folder, APP_ID + ".lock")
        self.fd = None
        self.server = None
        self.token = ""
        self.messages = queue.Queue()

    def acquire(self) -> bool:
        """Take the lock and start listening; False when another window holds it. Raises OSError when the lock file
        can't be made (a folder that can't be written to): the window then opens without one."""
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, self.LOCK_OFFSET, 0)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl   # for the tests, which run under Linux
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self.fd = fd
        self.token = secrets.token_hex(16)
        try:
            self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server.bind(("127.0.0.1", 0))
            self.server.listen(4)
            port = self.server.getsockname()[1]
        except OSError:   # no port to be had: still the one window, but a second launch can't reach it
            if self.server is not None:
                self.server.close()
            self.server, port = None, 0
        os.lseek(fd, 0, 0)
        os.write(fd, f"{port:<10} {self.token}\n".encode("ascii"))
        if self.server is not None:
            threading.Thread(target=self._listen, name="window lock", daemon=True).start()
        return True

    def _listen(self):
        """Background thread: queue each message a second launch sends (one line of JSON) with this window's token."""
        server = self.server
        while True:
            try:
                conn, _addr = server.accept()
            except OSError:
                return                     # closed: the window has gone
            try:
                conn.settimeout(5)
                data = b""
                while not data.endswith(b"\n") and len(data) < 1 << 20:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                message = json.loads(data.decode("utf-8"))
                if isinstance(message, dict) and self._has_token(message):
                    self.messages.put(message)
            except (OSError, ValueError):
                pass
            finally:
                conn.close()

    def _has_token(self, message: dict) -> bool:
        """Take the token out of a message; whether it is this window's."""
        token = message.pop("token", None)
        return isinstance(token, str) and secrets.compare_digest(token.encode("utf-8", "replace"),
                                                                 self.token.encode("ascii"))

    def hand_over(self, message: dict) -> bool:
        """From a second launch: send message to the open window. Whether it was received."""
        try:
            # unbuffered: a buffered read asks for more than these bytes, and Windows refuses one that meets the lock
            with open(self.path, "rb", buffering=0) as fh:
                port, token = fh.read(self.LOCK_OFFSET).split()[:2]
                port, message = int(port), dict(message, token=token.decode("ascii"))
        except (OSError, ValueError):
            return False
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(-1)   # let the open window come to the front
            except Exception:
                pass
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=3) as conn:
                conn.sendall(json.dumps(message).encode("utf-8") + b"\n")
            return True
        except OSError:
            return False

    def release(self):
        """Stop listening and let the lock go."""
        if self.server is not None:
            try:
                self.server.shutdown(socket.SHUT_RDWR)   # for the tests: Linux goes on accepting while _listen waits
            except OSError:
                pass   # Windows: a listening socket isn't connected, and closing it is enough
            self.server.close()
            self.server = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
# <<< copied from gui/window_lock.py block window-lock


# >>> copied from gui-dark/dark_theme.py block dark-palette
# Every UI color is a true neutral (R = G = B) so the interface never biases color judgement.
BG, PANEL, RAISED, RULE, RULE2 = "#262626", "#2f2f2f", "#383838", "#474747", "#5c5c5c"
INK, MUTED, FAINT = "#ededed", "#a3a3a3", "#7d7d7d"
# <<< copied from gui-dark/dark_theme.py block dark-palette


# >>> copied from gui-dark/dark_theme.py block dark-style
class DarkStyleMixin:
    """Fonts, the ttk styles, and the helpers built on them. Call _setup_style() before building any widget."""

    SASH = 8   # divider thickness, in logical pixels

    def _setup_style(self):
        """Fonts and the ttk theme: the clam theme recolored in the neutral grays, with the named styles the panels
        use, and dividers drawn as a faint line through a band of background."""
        # Every font is made for this window (root=self): one made without it belongs to the first Tk window
        # created, so a second window would set and measure the first one's fonts.
        base = tkfont.Font(root=self, name="TkDefaultFont", exists=True)
        base.configure(size=10)
        fam = base.cget("family")
        self.f_base = base
        self.f_small = tkfont.Font(root=self, family=fam, size=9)
        self.f_small_b = tkfont.Font(root=self, family=fam, size=9, weight="bold")
        self.f_b = tkfont.Font(root=self, family=fam, size=10, weight="bold")
        self.f_h3 = tkfont.Font(root=self, family=fam, size=12, weight="bold")
        self.f_h2 = tkfont.Font(root=self, family=fam, size=20, weight="bold")
        self.f_big = tkfont.Font(root=self, family=fam, size=30, weight="bold")
        P = self.px
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=INK, fieldbackground=RAISED, bordercolor=RULE2,
                     lightcolor=RAISED, darkcolor=RAISED, troughcolor=PANEL, focuscolor=INK,
                     selectbackground=INK, selectforeground=BG, insertcolor=INK, font=base)
        # Clam's own state colors are warm beige (#eeebe7, #dcdad5, #bab5ab, #9e9a91) and blue (#5895bc, #4a6984),
        # and they show on hover, press, disabled and read-only widgets and on selected text in an unfocused field.
        # Replace every one with a gray; tests/test_gui.py (test_styles_neutral) checks them in every state.
        st.map(".", background=[("disabled", BG), ("active", RULE)], foreground=[("disabled", FAINT)],
               selectbackground=[("!focus", RULE2)], selectforeground=[("!focus", INK)])
        st.map("Toolbutton", background=[("disabled", BG), ("pressed", RULE), ("active", RULE)],
               lightcolor=[("pressed", RULE)], darkcolor=[("pressed", RULE)])
        st.configure("TFrame", background=BG)
        st.configure("Panel.TFrame", background=PANEL)
        st.configure("Scope.TFrame", background="#000000")
        st.configure("TLabel", background=BG, foreground=INK)
        st.configure("Muted.TLabel", foreground=MUTED)
        st.configure("Faint.TLabel", foreground=FAINT)
        st.configure("Small.TLabel", foreground=MUTED, font=self.f_small)
        st.configure("H2.TLabel", font=self.f_h2)
        st.configure("H3.TLabel", font=self.f_h3)
        st.configure("B.TLabel", font=self.f_b)
        st.configure("Big.TLabel", font=self.f_big)
        st.configure("Scope.TLabel", background="#000000", foreground="#8a8a8a", font=self.f_small)
        # width=0: clam's default minimum of 11 characters per button made one app's toolbar 1708 pixels wide
        # instead of about 1540.
        st.configure("TButton", background=RAISED, foreground=INK, padding=P(10, 4), borderwidth=1, width=0)
        st.map("TButton", background=[("active", RULE)], foreground=[("disabled", FAINT)],
               lightcolor=[("pressed", RULE)], darkcolor=[("pressed", RULE)])
        st.configure("Solid.TButton", background=INK, foreground=BG)
        st.map("Solid.TButton", background=[("active", "#ffffff")], foreground=[("active", BG)])
        st.configure("Chip.TButton", padding=P(6, 3))
        st.configure("ChipOn.TButton", background=INK, foreground=BG, padding=P(6, 3))
        st.map("ChipOn.TButton", background=[("active", INK)], foreground=[("active", BG)])
        st.configure("Seg.Toolbutton", background=RAISED, foreground=MUTED, padding=P(9, 4), borderwidth=1)
        # A disabled switch keeps its choice visible: the selected cell RULE2 with BG text, the others FAINT text.
        st.map("Seg.Toolbutton",
               background=[("disabled", "selected", RULE2), ("disabled", RAISED), ("selected", INK), ("active", RULE)],
               foreground=[("disabled", "selected", BG), ("disabled", FAINT), ("selected", BG), ("active", INK)])
        # A segmented switch that can't do anything useful right now (for example, a view that needs a second
        # photo): still clickable, but its text and its selected cell are quieter.
        st.configure("Dim.Seg.Toolbutton", foreground=FAINT)
        st.map("Dim.Seg.Toolbutton", background=[("selected", MUTED), ("active", RULE)],
               foreground=[("selected", BG), ("active", MUTED)])
        st.configure("Dark.Toolbutton", background="#000000", foreground="#9a9a9a", padding=P(8, 3),
                     bordercolor="#444444")
        st.map("Dark.Toolbutton", background=[("selected", "#e6e6e6"), ("active", "#222222")],
               foreground=[("selected", "#000000"), ("active", "#ffffff")])
        # Clam draws check boxes and radio buttons from indicatorbackground, indicatorforeground (the tick or dot) and
        # the two border colors, not from indicatorcolor, which it ignores.
        for name, right in (("TCheckbutton", 4), ("TRadiobutton", 6)):
            st.configure(name, background=BG, foreground=INK, indicatorsize=P(12), indicatormargin=P(1, 1, right, 1),
                         indicatorbackground=RAISED, indicatorforeground=INK, upperbordercolor=RULE2,
                         lowerbordercolor=RULE2)
            st.map(name, background=[("active", BG)], foreground=[("disabled", FAINT)],
                   indicatorbackground=[("disabled", BG), ("pressed", RULE), ("alternate", RULE2)],
                   indicatorforeground=[("disabled", FAINT)])
        st.configure("TCombobox", fieldbackground=RAISED, background=RAISED, foreground=INK, arrowcolor=INK,
                     arrowsize=P(14))
        # Scrollbars: a RAISED thumb on the PANEL trough, as in Image Compare. Left to the "." colors, the thumb would
        # be BG, darker than its trough, and the arrows clam's own color.
        st.configure("TScrollbar", background=RAISED, troughcolor=PANEL, bordercolor=BG, arrowcolor=MUTED,
                     arrowsize=P(14))
        st.map("TScrollbar", background=[("active", RULE)])
        st.map("TCombobox", fieldbackground=[("readonly", RAISED)], foreground=[("readonly", INK)],
               background=[("active", RULE), ("pressed", RULE)], arrowcolor=[("disabled", FAINT)])
        st.configure("TSpinbox", fieldbackground=RAISED, background=RAISED, foreground=INK, arrowcolor=INK,
                     arrowsize=P(14))
        st.map("TSpinbox", background=[("readonly", RAISED), ("active", RULE)], arrowcolor=[("disabled", FAINT)],
               bordercolor=[("focus", INK)], lightcolor=[("focus", RAISED)], darkcolor=[("focus", RAISED)])
        st.configure("TEntry", fieldbackground=RAISED, foreground=INK)
        # Text in fields and drop-downs starts 6 px in; their heights are set below.
        for name in ("TEntry", "TSpinbox", "TCombobox"):
            st.configure(name, padding=P(6, 0))
        # One control height, a TButton's, for every button, field, drop-down, spin box and segmented switch, so a
        # row of them lines up at any scaling and with any fonts: each style's top and bottom padding is measured to
        # reach it. Clam's own padding left fields and drop-downs 8 px shorter than a button at 100%. Chips and
        # Dark.Toolbutton stay compact on purpose: they fill grids and the scope's header, not rows of controls.
        self.control_h = self.style_height("TButton")
        self.fit_control_heights(self.control_h, "Seg.Toolbutton", "TEntry", "TSpinbox", "TCombobox")
        # Clam draws a focused entry's border in blue (#6f9dc6 / #4a6984); keep it gray like everything else.
        st.map("TEntry", bordercolor=[("focus", INK)], lightcolor=[("focus", RAISED)], darkcolor=[("focus", RAISED)],
               background=[("readonly", RAISED)])
        # A path field with a file dragged over it (drag and drop through the optional tkinterdnd2).
        st.configure("Drop.TEntry", fieldbackground=RULE, bordercolor=INK, lightcolor=RULE, darkcolor=RULE)
        st.map("Drop.TEntry", bordercolor=[("focus", INK)], lightcolor=[("focus", RULE)], darkcolor=[("focus", RULE)])
        st.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=INK, borderwidth=0,
                     rowheight=max(P(28), base.metrics("linespace") + P(8)))
        st.map("Treeview", background=[("selected", RAISED)], foreground=[("selected", INK)])
        # A heading's text lines up with its column's values: Tk draws a cell's text 4 screen pixels inside its
        # padding, a heading's at its padding (clam's 3 put headings 1 pixel left of the values).
        inset = P(4)
        st.configure("Treeview.Cell", padding=(inset - 4, 0))
        st.configure("Treeview.Heading", background=BG, foreground=MUTED, relief="flat", borderwidth=0,
                     padding=(inset, 3))
        st.map("Treeview.Heading", background=[("active", BG)])
        st.configure("Horizontal.TScale", background=INK, troughcolor=RAISED, bordercolor=RULE2,
                     lightcolor=INK, darkcolor=INK, sliderlength=P(30), sliderthickness=P(15))
        # A disabled slider's handle sinks to RULE2; _set_enabled dims its name and value with it.
        st.map("Horizontal.TScale", background=[("disabled", RULE2), ("active", "#ffffff")],
               lightcolor=[("disabled", RULE2)], darkcolor=[("disabled", RULE2)])
        st.configure("TPanedwindow", background=BG)
        S = self.sash = self.px(self.SASH)
        st.configure("Sash", sashthickness=S, gripcount=0, background=BG)
        # Dividers: a band of background with a faint line through the middle.
        self._sash_imgs = []
        mid, lw = S // 2, max(1, int(self.ui))
        for orient, vertical_line in (("Vertical", True), ("Horizontal", False)):   # named for the sash, not the panes
            img = tk.PhotoImage(master=self, width=S, height=S)
            img.put(BG, to=(0, 0, S, S))
            img.put(RULE, to=(mid, 0, mid + lw, S) if vertical_line else (0, mid, S, mid + lw))
            self._sash_imgs.append(img)
            st.element_create(f"{orient}.divider", "image", img, sticky="nsew")
            st.layout(f"{orient}.Sash", [(f"{orient}.divider", {"sticky": "nsew"})])
        self.option_add("*TCombobox*Listbox.background", RAISED)
        self.option_add("*TCombobox*Listbox.foreground", INK)
        self.option_add("*TCombobox*Listbox.selectBackground", INK)
        self.option_add("*TCombobox*Listbox.selectForeground", BG)
        # Menus, for an app with a menu bar: Tk menus aren't ttk widgets, so they take their colors from the option
        # database. On Windows the bar itself is drawn by the system; its menus follow these.
        for opt, color in (("background", RAISED), ("foreground", INK), ("activeBackground", INK),
                           ("activeForeground", BG), ("disabledForeground", FAINT), ("selectColor", INK)):
            self.option_add(f"*Menu.{opt}", color)

    def _rich(self, parent, height):
        """A read-only text box for mixed text: tags "b" bold, "m" muted, "mb" muted bold, "tip" small and muted."""
        t = tk.Text(parent, height=height, wrap="word", bg=BG, fg=INK, bd=0, highlightthickness=0,
                    padx=0, pady=0, cursor="arrow", font=self.f_base, takefocus=0)
        t.tag_configure("b", font=self.f_b)
        t.tag_configure("m", foreground=MUTED)
        t.tag_configure("mb", foreground=MUTED, font=self.f_b)
        t.tag_configure("tip", foreground=MUTED, font=self.f_small, spacing3=self.px(8))
        t.configure(state="disabled")
        return t

    @staticmethod
    def _set_rich(t, parts):
        """Replace a _rich box's text with parts: [(text, tag), ...], where the tag may be ""."""
        t.configure(state="normal")
        t.delete("1.0", "end")
        for text, tag in parts:
            t.insert("end", text, tag)
        t.configure(state="disabled")

    def _swatch(self, color, w=18, h=18):
        """A small solid-color image for a chip button (a color taken from the photo), kept alive on the window.
        One image per color and size is kept and reused, so panels rebuilt on every change don't pile up images."""
        w, h = self.px(w, h)
        cache = self.__dict__.setdefault("_swatch_imgs", {})
        img = cache.get((color, w, h))
        if img is None:
            img = cache[(color, w, h)] = tk.PhotoImage(master=self, width=w, height=h)
            img.put(color, to=(0, 0, w, h))
        return img

    @staticmethod
    def _set_enabled(on: bool, *widgets):
        """Enable or disable ttk widgets together, such as a slider with its name and value: a disabled label is
        FAINT (the "." style's map) and a disabled slider's handle RULE2. None in widgets is passed over."""
        for w in widgets:
            if w is not None:
                w.state(["!disabled"] if on else ["disabled"])

    def _mark(self, filled: bool, font=None, color: str = INK):
        """The square that tells two sides apart: filled for the left (first) one, hollow for the right, as an image
        for a label (image=..., compound="left") or a canvas (create_image), the same size either way. Drawn, not
        typed as the characters for them: fonts draw the hollow square at another size than the filled one (Segoe UI
        on Windows does). Sized to font's capitals (bold UI font by default); one image per kind, size and color is
        kept and reused."""
        s = max(5, round((font or self.f_b).metrics("ascent") * 0.7))
        w = max(1, round(s / 6))
        cache = self.__dict__.setdefault("_mark_imgs", {})
        img = cache.get((filled, s, color))
        if img is None:
            img = cache[(filled, s, color)] = tk.PhotoImage(master=self, width=s, height=s)
            for box in [(0, 0, s, s)] if filled else [(0, 0, s, w), (0, s - w, s, s), (0, 0, w, s), (s - w, 0, s, s)]:
                img.put(color, to=box)
        return img

    def _chip(self, parent, text, cmd, on=False, swatch=None):
        """A chip button, drawn solid when on."""
        kw = {"image": swatch, "compound": "left"} if swatch is not None else {}
        return ttk.Button(parent, text=text, command=cmd, style="ChipOn.TButton" if on else "Chip.TButton", **kw)

    def _para(self, parent, text, style="Muted.TLabel", pady=(4, 8)):
        """A paragraph that wraps to its panel's width (see _on_panel_resize)."""
        lbl = ttk.Label(parent, text=text, style=style, wraplength=self.px(400), justify="left")
        lbl.pack(anchor="w", fill="x", pady=self.px(*pady))
        return lbl

    def _chip_grid(self, parent, items, cols=3):
        """A grid of equal-width chip buttons, in at most cols columns: fewer whenever the chips' text wouldn't fit at
        the grid's width, laid out again whenever that width changes, so a chip is never cut off. items: (text,
        command, on, swatch-or-None). The chips are the grid's children, in the order given."""
        g = ttk.Frame(parent)
        g.pack(fill="x", pady=self.px(2, 8))
        for text, cmd, on, sw in items:
            self._chip(g, text, cmd, on, sw)
        g.bind("<Configure>", lambda e: self._schedule_chip_fit(g, cols), add="+")
        self._fit_chip_grid(g, cols, max(parent.winfo_width(), self.px(200)))
        return g

    def _schedule_chip_fit(self, g, most: int):
        """Lay chip grid g out again once Tk is idle, with any other grid waiting: regridding its chips from inside
        the grid's own <Configure> handler can crash Tk. The job's id is kept in _chip_job, which the app's _on_close
        cancels with its other jobs."""
        self.__dict__.setdefault("_chip_grids", {})[g] = most
        if not getattr(self, "_chip_job", None) and not getattr(self, "_closing", False):
            self._chip_job = self.after_idle(self._fit_chip_grids)

    def _fit_chip_grids(self):
        """Lay out each chip grid waiting since its width changed, skipping any destroyed since (a rebuilt panel)."""
        self._chip_job = None
        grids, self._chip_grids = self.__dict__.get("_chip_grids", {}), {}
        for g, most in grids.items():
            if g.winfo_exists():
                self._fit_chip_grid(g, most, g.winfo_width())

    def _fit_chip_grid(self, g, most: int, width: int):
        """Lay a chip grid's chips out in as many columns as fit in width (at most most), in their original order."""
        chips = g.winfo_children()
        if not chips:
            return
        gap = self.px(4)
        need = max(c.winfo_reqwidth() for c in chips) + gap
        cols = max(1, min(most, (width + gap) // need))
        if getattr(g, "_cols", None) == cols:
            return
        g._cols = cols
        for c in range(most):
            g.columnconfigure(c, weight=1 if c < cols else 0, uniform="chips" if c < cols else "")
        for i, chip in enumerate(chips):
            chip.grid(row=i // cols, column=i % cols, sticky="ew", padx=self.px(0, 4), pady=self.px(0, 4))

    @staticmethod
    def _on_panel_resize(e):
        """Rewrap a panel's paragraphs to its new width."""
        wrap = max(200, e.width - 20)
        for w in e.widget.winfo_children():
            if isinstance(w, ttk.Label) and str(w.cget("wraplength")) not in ("", "0"):
                w.configure(wraplength=wrap)
# <<< copied from gui-dark/dark_theme.py block dark-style


# >>> copied from gui-dark/dark_theme.py block dark-tooltip
class Tooltip:
    """A tip that appears when the pointer rests on a widget: INK text on RAISED, in a RULE2 outline, below the widget
    or above it when the window has no room below (a panel at the bottom). The widget may be a composite (a frame of
    cells, a button drawn as a frame and a label): moving between its parts keeps the tip, and a click on any of them
    hides it. It needs the main window's px(), lw() and f_base, and binds through a tag of its own, so the widget's
    own bindings stay as they are. The text may be a function returning it, for a tip that follows the app's state
    (Image Blender with Mask names the files a button will write); a blank text shows no tip. The widget's tooltip
    attribute is the Tooltip, for tests."""

    DELAY_MS = 500
    WRAP = 360   # logical pixels

    def __init__(self, widget, text):
        self.widget, self.text = widget, text
        self._job = None
        self._tip = None
        self._tag = f"Tooltip{id(self)}"
        widget.bind_class(self._tag, "<Enter>", self._schedule)
        widget.bind_class(self._tag, "<Leave>", self._on_leave)
        widget.bind_class(self._tag, "<ButtonPress>", self._hide)
        widget.bind_class(self._tag, "<Destroy>", self._hide)
        for w in self._parts():
            w.bindtags((self._tag,) + w.bindtags())
        widget.tooltip = self

    def _parts(self):
        """The widget and everything inside it."""
        parts, todo = [], [self.widget]
        while todo:
            w = todo.pop()
            parts.append(w)
            todo.extend(w.winfo_children())
        return parts

    def _schedule(self, e=None):
        """Show the tip once the pointer has rested, unless it is already showing or on its way (the pointer moved
        from one part of the widget to another)."""
        if self._job is None and self._tip is None:
            self._job = self.widget.after(self.DELAY_MS, self._show)

    def _on_leave(self, e):
        """Hide the tip when the pointer leaves the widget, not when it only moves onto another of its parts."""
        try:
            inside = self.widget.winfo_containing(e.x_root, e.y_root) in self._parts()
        except (tk.TclError, KeyError):   # KeyError: the pointer is over a window Tkinter doesn't know (a menu)
            inside = False
        if not inside:
            self._hide()

    def _show(self):
        """Draw the tip below the widget, or above it if it would run past the bottom of the widget's window, and
        inside the window's left and right edges."""
        self._job = None
        w = self.widget
        text = self.text() if callable(self.text) else self.text
        if not text or not w.winfo_ismapped():
            return
        root = w.nametowidget(".")
        P = root.px
        self._tip = tip = tk.Toplevel(root, bg=RULE2)   # not the widget's child, which would count as one of its parts
        tip.withdraw()
        tip.wm_overrideredirect(True)
        tk.Label(tip, text=text, bg=RAISED, fg=INK, font=root.f_base, justify="left", wraplength=P(self.WRAP),
                 padx=P(8), pady=P(4), bd=0).pack(padx=root.lw(1), pady=root.lw(1))
        tip.update_idletasks()
        tw, th = tip.winfo_reqwidth(), tip.winfo_reqheight()
        top = w.winfo_toplevel()
        left, right = top.winfo_rootx(), top.winfo_rootx() + top.winfo_width()
        x = max(left, min(w.winfo_rootx() + P(4), right - tw))
        y = w.winfo_rooty() + w.winfo_height() + P(4)
        if y + th > top.winfo_rooty() + top.winfo_height():
            y = w.winfo_rooty() - th - P(4)
        tip.wm_geometry(f"+{x}+{y}")
        tip.deiconify()

    def _hide(self, e=None):
        """Remove the tip, or stop it from appearing."""
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None
# <<< copied from gui-dark/dark_theme.py block dark-tooltip
