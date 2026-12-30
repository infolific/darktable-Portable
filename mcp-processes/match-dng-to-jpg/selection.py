"""Which photos a run is about: pairing DNGs with JPGs, the date range, and who made the edits they already have. It only
reads files, and needs neither darktable nor NumPy, so the preview uses it too."""
from __future__ import annotations

import argparse
import datetime
import os
import re
import struct

import sidecar

JPG = (".jpg", ".jpeg")


def key(name):
    """PXL_1.RAW-01.COVER.jpg and PXL_1.RAW-02.ORIGINAL.dng share the part before the first dot."""
    return name.split(".")[0].lower()


def find_pairs(folder, recursive):
    """(pairs of a DNG and its JPG, DNGs without a JPG, DNGs that share a name with several files), in folder order."""
    pairs, alone, unclear = [], [], []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        if not recursive:
            dirs[:] = []
        jpgs = {}
        for f in files:
            if f.lower().endswith(JPG):
                jpgs.setdefault(key(f), []).append(f)
        dngs = {}
        for f in sorted(files):
            if f.lower().endswith(".dng"):
                dngs.setdefault(key(f), []).append(f)
        for k, ds in dngs.items():
            js = jpgs.get(k, [])
            if len(js) > 1:
                js = [j for j in js if ".cover." in j.lower()] or js
            if len(ds) > 1:
                ds = [d for d in ds if ".original." in d.lower()] or ds
            if not js:
                alone += [os.path.join(root, d) for d in ds]
            elif len(js) > 1 or len(ds) > 1:
                unclear += [os.path.join(root, d) for d in ds]
            else:
                pairs.append((os.path.join(root, ds[0]), os.path.join(root, js[0])))
    return pairs, alone, unclear


def iso_date(text):
    """argparse type of a date option: YYYY-MM-DD, kept as text (which sorts like the dates). Blank stays blank."""
    if text == "":
        return ""
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text, re.ASCII):
            raise ValueError
        datetime.date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"takes a date written YYYY-MM-DD, such as 2026-12-22, not {text!r}") from None
    return text


def capture_time(dng):
    """When the photo was taken, by the camera's clock, from the DNG's EXIF data: "2026-12-22 10:16:53". Blank when it
    isn't there. File dates change when files are copied, and Pixel file names are in UTC, so neither is used."""
    return exif(dng)[0]


def exif(dng):
    """(capture time, ISO) from the DNG's EXIF data, each blank when it isn't there."""
    taken = iso = ""
    try:
        with open(dng, "rb") as fh:
            head = fh.read(8)
            order = {b"II": "<", b"MM": ">"}[head[:2]]

            def entries(offset):
                """An image file directory: {tag: (count, the four bytes of its value)}."""
                fh.seek(offset)
                data = fh.read(12 * struct.unpack(order + "H", fh.read(2))[0])
                found = {}
                for i in range(0, len(data), 12):
                    tag, _, count, value = struct.unpack(order + "HHI4s", data[i:i + 12])
                    found[tag] = (count, value)
                return found

            def number(value):
                return struct.unpack(order + "I", value)[0]

            tags = entries(number(entries(number(head[4:]))[0x8769][1]))
            if 0x8827 in tags:
                iso = struct.unpack(order + "H", tags[0x8827][1][:2])[0] or ""
            for tag in (0x9003, 0x9004):   # DateTimeOriginal, DateTimeDigitized
                if tag in tags and not taken:
                    fh.seek(number(tags[tag][1]))
                    try:
                        taken = str(datetime.datetime.strptime(fh.read(19).decode("ascii"), "%Y:%m:%d %H:%M:%S"))
                    except ValueError:   # 0000:00:00, or spaces: the camera's clock wasn't set
                        pass
    except (OSError, KeyError, struct.error):
        pass
    return taken, iso


class Selection:
    """The photos in a folder, sorted by what a run does with them. DNGs outside the dates are only counted."""

    def __init__(self, folder, ledger, recursive=False, redo=False, start="", end="", limit=0, replace=False):
        self.folder = folder
        self.replace = replace   # the person already said yes to the photos in permission, on the command line
        self.outside = 0      # taken before start or after end
        self.undated = []     # no capture date, while start or end is given
        self.ready = []       # (dng, jpg, why): edited without asking
        self.permission = []  # (dng, jpg, why): edited only if the person agrees
        self.matched = []     # matched before by this process, and left alone
        self.later = []       # left for another run by the limit
        pairs, alone, unclear = find_pairs(folder, recursive)

        def within(dng):
            """Whether dng is in the dates; counts or notes it when it isn't."""
            if not start and not end:
                return True
            day = capture_time(dng)[:10]
            if not day:
                self.undated.append(dng)
            elif (start and day < start) or (end and day > end):
                self.outside += 1
            else:
                return True
            return False

        self.alone = [d for d in alone if within(d)]
        self.unclear = [d for d in unclear if within(d)]
        for dng, jpg in pairs:
            if not within(dng):
                continue
            kind, why = sidecar.classify(dng, ledger)
            if kind == "tool" and not redo:
                self.matched.append(dng)
            else:
                (self.permission if kind in sidecar.NEED_PERMISSION else self.ready).append((dng, jpg, why))
        if limit:
            # the ones that need no question first, so that a trial of 5 photos does 5
            self.later = [p[0] for p in self.ready[limit:] + self.permission[max(0, limit - len(self.ready)):]]
            self.permission = self.permission[:max(0, limit - len(self.ready))]
            self.ready = self.ready[:limit]

    def name(self, path):
        """A photo's path as people see it: from the photo folder."""
        return os.path.relpath(path, self.folder)

    def listing(self):
        """The selection as text, for the preview."""
        n = self.name
        parts = [("Will be edited", [f"{n(d)}  ({why})" for d, _, why in self.ready]),
                 ("Edited before by someone or something else: those edits will be replaced, as --replace-existing-edits says"
                  if self.replace else "Edited before by someone or something else: edited only if you say Yes",
                  [f"{n(d)}  ({why})" for d, _, why in self.permission]),
                 ("Matched before by this process: left alone", [n(d) for d in self.matched]),
                 ("Left for another run by --maximum-photos", [n(d) for d in self.later]),
                 ("Can't be matched: no JPG with the same name", [n(d) for d in self.alone]),
                 ("Can't be matched: several DNGs or JPGs with the same name", [n(d) for d in self.unclear]),
                 ("Left out: no capture date in the DNG", [n(d) for d in self.undated])]
        lines = []
        for title, names in parts:
            if names or title == parts[0][0]:
                lines += [f"{title}: {len(names)}"] + ["  " + x for x in names] + [""]
        if self.outside:
            lines += [f"Outside the dates: {self.outside}", ""]
        return "\n".join(lines).rstrip()
