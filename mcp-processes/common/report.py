"""A process's report for Excel: one file that every run adds to, written after each line, so a run that is stopped leaves a true one."""
from __future__ import annotations

import csv
import io
import os
import re

from app_base import write_text_file


# >>> copied from shared/excel_cells.py block excel-cells
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\n")
PLAIN_NUMBER = re.compile(r"[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?")


def is_formula(text: str) -> bool:
    """Whether Excel could run a cell holding text as a formula. A number (-5, +1.5) is only a number."""
    return text.startswith(FORMULA_STARTS) and not PLAIN_NUMBER.fullmatch(text)


def excel_safe(value):
    """A cell for a CSV or TSV file: text Excel would run as a formula gets a leading ', and anything else, texts and
    numbers alike, is left as it is. For every cell holding text from outside: a file's name, a web page, a log."""
    return "'" + value if isinstance(value, str) and is_formula(value) else value


def excel_unsafe(value):
    """The text excel_safe was given, for an app that reads its own CSV files back."""
    return value[1:] if isinstance(value, str) and value[:1] == "'" and is_formula(value[1:]) else value
# <<< copied from shared/excel_cells.py block excel-cells


class Report:
    """One CSV file that every run adds its lines to. A line is found again by its cells in the key columns, so it can be
    filled in as the run goes. What the person did to the file is kept: columns of their own, notes, another order,
    lines taken out. While it can't be written, usually because Excel has it open, the lines wait in a second file
    beside it, and the next save that works moves them over. A problem goes to warn(message), and the run goes on."""

    def __init__(self, path, columns, key, warn):
        self.path, self.columns, self.key, self.warn = path, list(columns), tuple(key), warn
        self.waiting = os.path.splitext(path)[0] + " (waiting).csv"
        self.lines = {}
        self.saved_to = ""   # the file the last save went to, blank when there is none

    def add(self, **cells):
        """Add a line, or fill in cells of the one with the same key, and write the file. False when it couldn't be."""
        cells = {name: "" if value is None else str(excel_safe(value)) for name, value in cells.items()}
        self.lines.setdefault(self._id(cells), {}).update(cells)
        return self.save()

    def save(self):
        """Write this run's lines, and any that were waiting, into the file."""
        try:
            self._merge(self.path, self._read(self.waiting)[1] + list(self.lines.values()))
            self.saved_to = self.path
            if os.path.exists(self.waiting):
                os.remove(self.waiting)
            return True
        except (OSError, ValueError, csv.Error) as exc:
            self.warn(f"the report {self.path} couldn't be written ({exc})")
        self.saved_to = ""
        try:
            self._merge(self.waiting, list(self.lines.values()))
            self.saved_to = self.waiting
        except (OSError, ValueError, csv.Error) as exc:
            self.warn(f"nor could {self.waiting} ({exc})")
        return False

    def read(self):
        """Every line in the file, and those waiting, each a dict of texts. [] when there are none, or they can't be read."""
        try:
            lines = self._read(self.path)[1] + self._read(self.waiting)[1]
        except (OSError, ValueError, csv.Error) as exc:
            self.warn(f"the report {self.path} couldn't be read ({exc})")
            return []
        return [{name: excel_unsafe(value) for name, value in line.items()} for line in lines]

    def _id(self, line):
        return tuple(line.get(name, "") for name in self.key)

    def _read(self, path):
        """(headings, lines) of a report, each line a dict. Excel may have saved it in another encoding or with
        semicolons. ValueError when it is some other file, which is then left alone."""
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except FileNotFoundError:
            return [], []
        if not data.strip():
            return [], []
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", "replace")
        first = text.splitlines()[0]
        rows = [row for row in csv.reader(io.StringIO(text, newline=""), delimiter=max(",;\t", key=first.count)) if any(row)]
        width = max(map(len, rows))
        names = []
        for i, name in enumerate(rows[0] + [""] * (width - len(rows[0]))):   # a note beside the table has no heading
            names.append(name if name and name not in names else f"Column {i + 1}")
        if not set(self.key) <= set(names):
            raise ValueError("it isn't a report of this process")
        return names, [dict(zip(names, row)) for row in rows[1:]]

    def _merge(self, path, new):
        """Put lines into the file at path, over the ones with the same key, else at its end."""
        names, lines = self._read(path)
        names += [name for line in [dict.fromkeys(self.columns)] + new for name in line if name not in names]
        names = list(dict.fromkeys(names))
        at = {self._id(line): line for line in lines}
        for line in new:
            if self._id(line) in at:
                at[self._id(line)].update(line)
            else:
                at[self._id(line)] = dict(line)
                lines.append(at[self._id(line)])

        def write(fh):
            out = csv.writer(fh)   # ends its lines with CRLF
            out.writerow(names)
            out.writerows([line.get(name, "") for name in names] for line in lines)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_text_file(path, write, "utf-8-sig", "")
