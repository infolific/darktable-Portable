"""Reads the tags of a DNG. It needs neither darktable nor NumPy, so the preview uses it too."""
from __future__ import annotations

import functools
import struct

BYTES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}   # of a TIFF tag's types
RATIONAL = (5, 10)
CFA = 32803         # a raw image with a color filter array
SUBIFDS, EXIF, ORIENTATION = 330, 34665, 274


class NotSupported(ValueError):
    """This file can't be copied small, so the original is used."""


class Dng:
    """The tags of a DNG: main (the first directory), raw (the full-size raw image's) and exif, each {tag: (type, count,
    bytes)}, and the raw image's width and height."""

    def __init__(self, path):
        with open(path, "rb") as f:
            self.file = f
            head = f.read(8)
            if head[:4] != b"II*\0":
                raise NotSupported("not a little-endian TIFF file")
            self.main = self._directory(struct.unpack("<I", head[4:])[0])
            found = [self.main] + [self._directory(at) for at in self.numbers(self.main, SUBIFDS)]
            raws = [d for d in found if self.numbers(d, 262) == [CFA]]
            if not raws:
                raise NotSupported("no raw image with a color filter array")
            self.raw = max(raws, key=lambda d: self.numbers(d, 256))
            self.width, self.height = self.numbers(self.raw, 256)[0], self.numbers(self.raw, 257)[0]
            exif = self.numbers(self.main, EXIF)
            self.exif = self._directory(exif[0]) if exif else {}
        self.file = None
        self.orientation = (self.numbers(self.main, ORIENTATION) or [1])[0]

    def _directory(self, at):
        f, out = self.file, {}
        f.seek(at)
        entries = f.read(12 * struct.unpack("<H", f.read(2))[0])
        for i in range(0, len(entries), 12):
            tag, kind, count = struct.unpack("<HHI", entries[i:i + 8])
            size = BYTES.get(kind, 0) * count
            value = entries[i + 8:i + 12]
            if size > 4:
                f.seek(struct.unpack("<I", value)[0])
                value = f.read(size)
            out[tag] = (kind, count, value[:size])
        return out

    @staticmethod
    def numbers(directory, tag):
        """A tag's values as numbers; [] when it isn't there."""
        if tag not in directory:
            return []
        kind, count, data = directory[tag]
        if kind in RATIONAL:
            pairs = struct.unpack("<%d%s" % (2 * count, "I" if kind == 5 else "i"), data)
            return [a / (b or 1) for a, b in zip(pairs[::2], pairs[1::2])]
        return list(struct.unpack("<%d%s" % (count, {1: "B", 3: "H", 4: "I", 13: "I"}.get(kind, "x")), data)) if kind in (1, 3, 4, 13) else []


@functools.lru_cache(maxsize=None)
def resolution(path):
    """(width, height) of a DNG's raw image, None when it can't be read."""
    try:
        dng = Dng(path)
    except (OSError, ValueError, LookupError, OverflowError, MemoryError, struct.error):
        return None
    return (dng.width, dng.height) if dng.width and dng.height else None
