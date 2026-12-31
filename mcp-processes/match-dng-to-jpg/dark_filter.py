"""The drop-downs that filter a table's columns, opened by a right-click on a heading (block table-filters in gui_base.py),
in the dark look. They work like the light ones in app-templates (gui-light's block light-filter)."""
from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import ttk

from gui_base import BG, FILTER_BLANK, MUTED, RULE2, NumberFilter, filter_order, number_of


class DropDown(tk.Toplevel):
    """What the drop-downs share: a window without a title bar that closes, as Cancel does, on Escape, a click outside it or
    when another app gets the focus. Enter is OK. A drop-down fills body in build(), and apply() sets the filter."""

    def __init__(self, app, owner, tree, col, x, y):
        super().__init__(app, bg=RULE2)
        self.app, self.owner, self.tree, self.col = app, owner, tree, col
        self.withdraw()     # placed first: on Windows, one that is placed while it is shown may not appear
        self.overrideredirect(True)
        self._grab_job = self._leave_job = None
        self.first = self       # the widget that gets the focus
        self.heading = str(tree.heading(col, "text")).strip()
        self.current = owner.filter_of(tree, col)
        body = ttk.Frame(self, padding=app.px(12, 10, 12, 10))
        body.pack(fill="both", expand=True, padx=app.lw(1), pady=app.lw(1))
        actions = ttk.Frame(body)
        actions.pack(side="bottom", fill="x", pady=app.px(10, 0))
        self.clear_btn = ttk.Button(actions, text="Clear filter", command=self.clear)
        self.clear_btn.pack(side="left")
        self.clear_btn.state(["!disabled" if self.current is not None else "disabled"])
        self.ok_btn = ttk.Button(actions, text="OK", style="Solid.TButton", command=self.ok)
        self.ok_btn.pack(side="right")
        ttk.Button(actions, text="Cancel", command=self.destroy).pack(side="right", padx=app.px(16, 6))
        self.build(body)
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<ButtonPress>", self._click, add="+")
        self.bind("<FocusOut>", self._focus_left, add="+")
        self._place(x, y)
        self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        self.update_idletasks()
        self._take_grab(5)

    def build(self, body):
        """Fill the drop-down."""
        raise NotImplementedError

    def apply(self) -> bool:
        """Set the filter; False when what was chosen isn't one."""
        raise NotImplementedError

    def _place(self, x, y):
        """Below the pointer, inside the app's window."""
        self.update_idletasks()
        top, w, h = self.app, self.winfo_reqwidth(), self.winfo_reqheight()
        x = max(top.winfo_rootx(), min(x, top.winfo_rootx() + top.winfo_width() - w))
        y = max(top.winfo_rooty(), min(y + self.app.px(4), top.winfo_rooty() + top.winfo_height() - h))
        self.geometry(f"+{x}+{y}")

    def _take_grab(self, tries):
        """Take the clicks and the focus. A window that isn't on screen yet can't, so try again a moment later."""
        self._grab_job = None
        try:
            self.grab_set()
        except tk.TclError:
            if tries > 1:
                self._grab_job = self.after(50, lambda: self._take_grab(tries - 1))
        self.first.focus_force()

    def _click(self, e):
        inside = (0 <= e.x_root - self.winfo_rootx() < self.winfo_width()
                  and 0 <= e.y_root - self.winfo_rooty() < self.winfo_height())
        if not inside:
            self.destroy()

    def _focus_left(self, _e):
        if self._leave_job is None:
            self._leave_job = self.after(100, self._close_if_away)

    def _close_if_away(self):
        """Close when another app has the focus, or this would stay on top of it."""
        self._leave_job = None
        if not self._app_has_focus():
            self.destroy()

    def _app_has_focus(self) -> bool:
        if sys.platform == "win32":     # focus_get can be None there while this app is in front
            try:
                import ctypes
                pid = ctypes.c_ulong()
                user32 = ctypes.windll.user32
                user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), ctypes.byref(pid))
                return pid.value == os.getpid()
            except Exception:
                return True
        try:        # for the tests under Xvfb
            return self.focus_get() is not None
        except (KeyError, tk.TclError):
            return True

    def ok(self):
        """Set the filter and close."""
        if self.apply():
            self.destroy()

    def clear(self):
        """Show every row again, and close."""
        self.owner.set_filter(self.tree, self.col, None)
        self.destroy()

    def destroy(self):
        """Let go of the clicks and close."""
        for job in (self._grab_job, self._leave_job):
            if job:
                self.after_cancel(job)
        self._grab_job = self._leave_job = None
        try:
            self.grab_release()
        except tk.TclError:
            pass
        super().destroy()


class FilterDropDown(DropDown):
    """A check box for each value the column has, with how many rows have it among those the other filters show."""

    MAX_LIST_HEIGHT = 300   # logical pixels; a longer list scrolls

    def build(self, body):
        app, counts = self.app, self.owner.column_values(self.tree, self.col)
        self.values = sorted(set(counts) | (self.current or set()), key=filter_order)
        ttk.Label(body, text=f"Show rows whose {self.heading} is", style="Small.TLabel").pack(anchor="w")
        top = ttk.Frame(body)
        top.pack(fill="x", pady=app.px(6, 6))
        self.all_var = tk.BooleanVar(self)
        ttk.Checkbutton(top, text="Select all", variable=self.all_var, command=self._select_all).pack(side="left")
        ttk.Button(top, text="Invert", style="Chip.TButton", command=self.invert).pack(side="right")
        holder = ttk.Frame(body)
        holder.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(holder, bg=BG, highlightthickness=0, bd=0)
        inner = ttk.Frame(self.canvas)
        self.canvas.create_window(0, 0, window=inner, anchor="nw")
        self.vars = {}
        for value in self.values:
            self.vars[value] = tk.BooleanVar(self, self.current is None or value in self.current)
            ttk.Checkbutton(inner, text=f"{value or FILTER_BLANK}   ({counts.get(value, 0)})", variable=self.vars[value],
                            command=self._checked).pack(anchor="w", pady=app.px(1))
        inner.update_idletasks()
        width, height, most = inner.winfo_reqwidth(), inner.winfo_reqheight(), app.px(self.MAX_LIST_HEIGHT)
        self.canvas.configure(width=max(width, app.px(200)), height=min(height, most), scrollregion=(0, 0, width, height))
        if height > most:
            bar = ttk.Scrollbar(holder, orient="vertical", command=self.canvas.yview)
            self.canvas.configure(yscrollcommand=bar.set)
            bar.pack(side="right", fill="y")
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.bind(seq, self._wheel)
        self.canvas.pack(side="left", fill="both", expand=True)
        self._checked()

    def _wheel(self, e):
        self.canvas.yview_scroll(-1 if e.num == 4 or e.delta > 0 else 1, "units")

    def _select_all(self):
        for var in self.vars.values():
            var.set(self.all_var.get())
        self._checked()

    def invert(self):
        """Check the values that aren't, and the other way around."""
        for var in self.vars.values():
            var.set(not var.get())
        self._checked()

    def chosen(self) -> list:
        """The values that are checked."""
        return [v for v in self.values if self.vars[v].get()]

    def _checked(self):
        chosen = self.chosen()
        self.all_var.set(len(chosen) == len(self.values))
        self.ok_btn.state(["!disabled" if chosen else "disabled"])

    def apply(self) -> bool:
        chosen = self.chosen()
        if chosen:
            self.owner.set_filter(self.tree, self.col, None if len(chosen) == len(self.values) else chosen)
        return bool(chosen)


class SearchDropDown(DropDown):
    """A field: only the rows whose text contains what is typed are shown, or only the others."""

    def build(self, body):
        ttk.Label(body, text=f"Show rows whose {self.heading} contains", style="Small.TLabel").pack(anchor="w")
        self.text = tk.StringVar(self, self.current.text if self.current else "")
        self.without = tk.BooleanVar(self, bool(self.current and self.current.invert))
        self.first = ttk.Entry(body, textvariable=self.text, width=34)
        self.first.pack(fill="x", pady=self.app.px(6, 6))
        ttk.Checkbutton(body, text="Show the rows that don't contain it", variable=self.without).pack(anchor="w")

    def apply(self) -> bool:
        self.owner.set_search(self.tree, self.col, self.text.get().strip(), self.without.get())
        return True


class NumberDropDown(DropDown):
    """Only the rows whose number is at least or at most what is typed are shown."""

    def build(self, body):
        app, numbers = self.app, [n for n in map(number_of, self.owner.column_numbers(self.tree, self.col)) if n is not None]
        ttk.Label(body, text=f"Show rows whose {self.heading} is", style="Small.TLabel").pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(fill="x", pady=app.px(6, 4))
        limits = (self.current.low, self.current.high) if self.current else (None, None)
        self.low, self.high = (tk.StringVar(self, "" if limit is None else f"{limit:g}") for limit in limits)
        self.first = ttk.Entry(row, textvariable=self.low, width=8, justify="right")
        for widget in (ttk.Label(row, text="from"), self.first, ttk.Label(row, text="to"),
                       ttk.Entry(row, textvariable=self.high, width=8, justify="right")):
            widget.pack(side="left", padx=app.px(0, 8))
        self.note = ttk.Label(body, style="Small.TLabel", foreground=MUTED,
                              text=f"The rows shown have {min(numbers):g} to {max(numbers):g}" if numbers else "")
        self.note.pack(anchor="w")
        self.blanks = tk.BooleanVar(self, bool(getattr(self.current, "blanks", False)))
        ttk.Checkbutton(body, text="Also the rows without a number", variable=self.blanks).pack(anchor="w", pady=app.px(6, 0))

    def apply(self) -> bool:
        texts = [var.get().strip() for var in (self.low, self.high)]
        low, high = map(number_of, texts)
        if any(text and n is None for text, n in zip(texts, (low, high))):
            self.note.configure(text="⚠ Type a number, or leave the field blank")
            return False
        if low is not None and high is not None:
            low, high = min(low, high), max(low, high)
        chosen = None if low is None and high is None else NumberFilter("between", low, high, self.blanks.get())
        self.owner.set_number(self.tree, self.col, chosen)
        return True
