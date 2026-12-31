"""Which photos a run is about: pairing DNGs with JPGs, the date range, and who made the edits they already have. It only
reads files, and needs neither darktable nor NumPy, so the preview uses it too."""
from __future__ import annotations

import argparse
import datetime
import os
import re
import struct

import sidecar

JPG, DNG = (".jpg", ".jpeg"), (".dng",)


def key(name):
    """PXL_1.RAW-01.COVER.jpg and PXL_1.RAW-02.ORIGINAL.dng share the part before the first dot."""
    return name.split(".")[0].lower()


def by_key(names, endings):
    """{key: the names with one of these endings}, in the order of the names."""
    found = {}
    for name in names:
        if name.lower().endswith(endings):
            found.setdefault(key(name), []).append(name)
    return found


def covers(jpgs):
    """The JPGs of one photo that can be its match: those the phone calls the cover, if any."""
    return [j for j in jpgs if ".cover." in j.lower()] or jpgs if len(jpgs) > 1 else jpgs


def find_pairs(folder, recursive):
    """(pairs of a DNG and its JPG, DNGs without a JPG, DNGs that share a name with several files), in folder order."""
    pairs, alone, unclear = [], [], []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        if not recursive:
            dirs[:] = []
        jpgs = by_key(files, JPG)
        for k, ds in by_key(sorted(files), DNG).items():
            js = covers(jpgs.get(k, []))
            if len(ds) > 1:
                ds = [d for d in ds if ".original." in d.lower()] or ds
            if not js:
                alone += [os.path.join(root, d) for d in ds]
            elif len(js) > 1 or len(ds) > 1:
                unclear += [os.path.join(root, d) for d in ds]
            else:
                pairs.append((os.path.join(root, ds[0]), os.path.join(root, js[0])))
    return pairs, alone, unclear


def pair_files(files):
    """find_pairs for these DNGs alone. Naming one tells it apart from other DNGs with the same name."""
    pairs, alone, unclear, jpgs = [], [], [], {}
    for dng in files:
        folder, name = os.path.split(dng)
        if folder not in jpgs:
            jpgs[folder] = by_key(os.listdir(folder), JPG)
        js = covers(jpgs[folder].get(key(name), []))
        if len(js) == 1:
            pairs.append((dng, os.path.join(folder, js[0])))
        else:
            (unclear if js else alone).append(dng)
    return pairs, alone, unclear


def split_list(text):
    """The entries of a comma-separated list of DNGs. A comma only ends an entry after .dng, as names and folders can have
    commas too. Quotation marks around an entry, as Windows copies paths, are taken off."""
    parts = re.split(r'(?<=\.dng)\s*,|(?<=\.dng")\s*,', text, flags=re.IGNORECASE)
    parts = [re.sub(r'^"([^"]*)"$', r"\1", part.strip(" \t\r\n,")).strip() for part in parts]
    return [part for part in parts if part]


def dng_list(text):
    """argparse type of --dng-file-paths: the list as text, tidied up. Blank stays blank."""
    if not text.strip():
        return ""
    entries = split_list(text)
    if not entries:
        raise argparse.ArgumentTypeError(f"takes DNG files with commas between them, not {text!r}")
    return ", ".join(entries)


def listed(files, folder):
    """(the DNGs in the list files that are there, the entries that aren't), as full paths, each once. files is the list as
    text, or a list of paths. A name without a full path is looked for in folder."""
    there, missing = {}, {}
    for entry in split_list(files) if isinstance(files, str) else files:
        path = os.path.abspath(os.path.join(folder, entry))
        good = path.lower().endswith(DNG) and os.path.isfile(path)
        (there if good else missing).setdefault(os.path.normcase(path), path)
    return list(there.values()), list(missing.values())


def permission_question(dngs, folder):
    """What the person is asked before edits that this process didn't make are replaced."""
    names = "\n".join("  " + shown(dng, folder) for dng in dngs[:12])
    more = f"\n  and {len(dngs) - 12} more" if len(dngs) > 12 else ""
    return (f"These {len(dngs)} photos have darktable edits that weren't confirmed as made by this tool:\n\n{names}{more}"
            "\n\nReplace those edits with a fresh match to the JPG? The old XMP files are backed up first.\n\n"
            "Yes = replace them.   No = leave these photos alone.")


def shown(path, folder):
    """A photo's path as people see it: from the photo folder, or in full when it is somewhere else."""
    try:
        short = os.path.relpath(path, folder) if folder else path
    except ValueError:      # on another drive
        return path
    return path if short.split(os.sep)[0] == os.pardir else short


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


# what a run does with a photo, and why some are left out
READY, PERMISSION, MATCHED, LATER = "ready", "permission", "matched", "later"
ALONE, UNCLEAR, UNDATED, OUTSIDE = "alone", "unclear", "undated", "outside"


class Photo:
    """A DNG and what a run does with it: jpg is blank when it has none of its own, state is one of the words above, and
    why says in words who made the edits it has."""

    def __init__(self, dng, jpg, state, why=""):
        self.dng, self.jpg, self.state, self.why = dng, jpg, state, why


class Facts:
    """What the files say about the photos. The window keeps one, so that another choice of photos doesn't read every file
    again; forget a photo once its files changed."""

    def __init__(self, ledger):
        self.ledger = ledger
        self._taken, self._kinds, self._pairs = {}, {}, {}

    @staticmethod
    def _kept(found, key, read):
        if key not in found:
            found[key] = read()
        return found[key]

    def pairs(self, folder, recursive):
        """find_pairs, read once."""
        return self._kept(self._pairs, (folder, bool(recursive)), lambda: find_pairs(folder, recursive))

    def taken(self, dng):
        """capture_time, read once."""
        return self._kept(self._taken, dng, lambda: capture_time(dng))

    def kind(self, dng):
        """sidecar.classify, read once."""
        return self._kept(self._kinds, dng, lambda: sidecar.classify(dng, self.ledger))

    def forget(self, dng):
        """Read again who made the photo's edits when that is asked for next."""
        self._kinds.pop(dng, None)


class Selection:
    """The photos in a folder, sorted by what a run does with them. DNGs outside the dates are only counted. files is the
    text of a list of DNGs, or their full paths, which are then the only photos, whatever the other choices of photos say.
    photos has every DNG once, in folder order."""

    def __init__(self, folder, ledger, recursive=False, redo=False, start="", end="", limit=0, replace=False, files="", facts=None):
        facts = facts or Facts(ledger)
        self.folder = folder
        self.replace = replace   # the person already said yes to the photos in permission, on the command line
        self.missing = []     # in the list, but not a DNG that is there
        if files:
            there, self.missing = listed(files, folder)
            pairs, alone, unclear = pair_files(there)
            redo, start, end, limit = True, "", "", 0
        else:
            pairs, alone, unclear = facts.pairs(folder, recursive)

        def outside(dng):
            """UNDATED or OUTSIDE for a photo that the dates leave out, else blank."""
            if not start and not end:
                return ""
            day = facts.taken(dng)[:10]
            if not day:
                return UNDATED
            return OUTSIDE if (start and day < start) or (end and day > end) else ""

        without = [Photo(d, "", outside(d) or state) for state, dngs in ((ALONE, alone), (UNCLEAR, unclear)) for d in dngs]
        paired = []
        for dng, jpg in pairs:
            state, why = outside(dng), ""
            if not state:
                kind, why = facts.kind(dng)
                state = MATCHED if kind == "tool" and not redo else PERMISSION if kind in sidecar.NEED_PERMISSION else READY
            paired.append(Photo(dng, jpg, state, why))
        # the ones that need no question first, so that a trial of 5 photos does 5
        later = [p for state in (READY, PERMISSION) for p in paired if p.state == state][limit:] if limit else []
        for photo in later:
            photo.state = LATER
        self.photos = without + paired if files else sorted(without + paired, key=lambda p: (os.path.dirname(p.dng), os.path.basename(p.dng)))

        def some(state):
            return [p for p in without + paired if p.state == state]
        self.ready = [(p.dng, p.jpg, p.why) for p in some(READY)]              # edited without asking
        self.permission = [(p.dng, p.jpg, p.why) for p in some(PERMISSION)]    # edited only if the person agrees
        self.matched = [p.dng for p in some(MATCHED)]      # matched before by this process, and left alone
        self.later = [p.dng for p in later]                # left for another run by the limit
        self.alone, self.unclear = [p.dng for p in some(ALONE)], [p.dng for p in some(UNCLEAR)]
        self.undated = [p.dng for p in some(UNDATED)]      # no capture date, while start or end is given
        self.outside = len(some(OUTSIDE))                  # taken before start or after end

    def name(self, path):
        """A photo's path as people see it."""
        return shown(path, self.folder)

    def unusable(self):
        """[(why, the photos)] for the DNGs that can't be matched at all."""
        found = (("In the list, but there is no such DNG file", self.missing),
                 ("Can't be matched: no JPG with the same name", self.alone),
                 ("Can't be matched: several DNGs or JPGs with the same name", self.unclear))
        return [(why, [self.name(d) for d in dngs]) for why, dngs in found if dngs]

    def listing(self):
        """The selection as text, for the preview."""
        n = self.name
        parts = [("Will be edited", [f"{n(d)}  ({why})" for d, _, why in self.ready]),
                 ("Edited before by someone or something else: those edits will be replaced, as --replace-existing-edits says"
                  if self.replace else "Edited before by someone or something else: edited only if you say Yes",
                  [f"{n(d)}  ({why})" for d, _, why in self.permission]),
                 ("Matched before by this process: left alone", [n(d) for d in self.matched]),
                 ("Left for another run by --maximum-photos", [n(d) for d in self.later]),
                 *self.unusable(),
                 ("Left out: no capture date in the DNG", [n(d) for d in self.undated])]
        lines = []
        for title, names in parts:
            if names or title == parts[0][0]:
                lines += [f"{title}: {len(names)}"] + ["  " + x for x in names] + [""]
        if self.outside:
            lines += [f"Outside the dates: {self.outside}", ""]
        return "\n".join(lines).rstrip()
