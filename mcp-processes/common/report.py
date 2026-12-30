"""A run's report for Excel: one line a photo, rewritten after each change, so a run that is stopped leaves a true one."""
from __future__ import annotations

import csv
import os
import re
import time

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
    """A CSV file in folder, named after the process and the time it started. Lines are found by a key (the photo's
    path) and keep the order they were added in. A problem writing it goes to warn(message), and the run goes on."""

    def __init__(self, folder, name, columns, warn):
        self.columns, self.warn, self.lines = columns, warn, {}
        base = os.path.join(folder, f"{name} {time.strftime('%Y-%m-%d %H%M%S')}")
        self.path, n = base + ".csv", 2
        while os.path.exists(self.path):   # another run in the same second, or the hour that comes twice in autumn
            self.path, n = f"{base} ({n}).csv", n + 1

    def set(self, key, **values):
        """Fill in cells of key's line, adding the line if it is new; save() writes them."""
        self.lines.setdefault(key, {}).update(values)

    def save(self):
        """Write the whole file. False when it couldn't be, for example while Excel has it open."""
        def write(fh):
            out = csv.writer(fh)   # ends its lines with CRLF
            out.writerow(self.columns)
            for line in self.lines.values():
                out.writerow([excel_safe(line.get(c, "")) for c in self.columns])
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            write_text_file(self.path, write, "utf-8-sig", "")
        except OSError as exc:
            self.warn(f"the report couldn't be written ({exc})")
            return False
        return True
