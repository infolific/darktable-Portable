"""The small pictures and capture times in the window's list of photos, read on a thread of their own: what is on screen
first. It never touches Tk."""
from __future__ import annotations

import queue
import threading

from PIL import Image, ImageDraw, ImageOps

from gui_base import FAINT, INK, PANEL, RAISED, RULE, RULE2


class Loader:
    """Reads what want() asks for, the last request first, and then the capture times of all photos given to times_of().
    found holds what it read: ("picture", dng, a Pillow image or None) and ("taken", dng, text)."""

    def __init__(self, size):
        self.size, self.found = size, queue.Queue()
        self._change = threading.Condition()
        self._wanted, self._times, self._closed = [], [], False
        self._facts = None
        threading.Thread(target=self._run, name="thumbnails", daemon=True).start()

    def want(self, photos):
        """Read the pictures of these (dng, jpg) next, instead of any that were asked for before."""
        with self._change:
            self._wanted = list(photos)[::-1]
            self._change.notify()

    def times_of(self, dngs, facts):
        """Read the capture times of these photos, through facts, when there is nothing else to do."""
        with self._change:
            self._times, self._facts = list(dngs)[::-1], facts
            self._change.notify()

    def close(self):
        """Stop after what is being read now."""
        with self._change:
            self._closed = True
            self._change.notify()

    def _run(self):
        while True:
            with self._change:
                while not (self._closed or self._wanted or self._times):
                    self._change.wait()
                if self._closed:
                    return
                picture = self._wanted.pop() if self._wanted else None
                dng, facts = (picture[0], None) if picture else (self._times.pop(), self._facts)
            try:
                self.found.put(("picture", dng, thumbnail(picture[1], self.size)) if picture else ("taken", dng, facts.taken(dng)))
            except Exception:       # one odd file must not end the thread
                self.found.put(("picture", dng, None) if picture else ("taken", dng, ""))


def thumbnail(jpg, size):
    """The JPG as a small picture in a frame of this size, None when it can't be read."""
    try:
        with Image.open(jpg) as image:
            image.draft("RGB", (size[0] * 2, size[1] * 2))      # a JPG can be read at an eighth of its size, much faster
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail(size)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    out = Image.new("RGB", size, PANEL)
    out.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    return out


def with_box(picture, size, box, state):
    """A row's picture: a check box of box pixels, and the photo's thumbnail, or an empty frame. state is "on", "off", or ""
    for a photo that can't be chosen."""
    gap = box // 2
    out = Image.new("RGBA", (gap + box + gap + size[0] + gap, size[1]), (0, 0, 0, 0))
    draw = ImageDraw.Draw(out)
    top, line = (size[1] - box) // 2, max(1, box // 12)
    if state:
        draw.rectangle((gap, top, gap + box - 1, top + box - 1), fill=RAISED, outline=INK if state == "on" else RULE2, width=line)
    if state == "on":
        points = [(gap + box * x, top + box * y) for x, y in ((0.22, 0.52), (0.42, 0.72), (0.78, 0.28))]
        draw.line(points, fill=INK, width=max(2, box // 7), joint="curve")
    if picture:
        out.paste(picture if state == "on" else Image.blend(picture, Image.new("RGB", size, PANEL), 0.45), (box + 2 * gap, 0))
    else:
        draw.rectangle((box + 2 * gap, 0, box + 2 * gap + size[0] - 1, size[1] - 1), outline=RULE)
        x, y = box + 2 * gap + size[0] // 2, size[1] // 2
        draw.line((x - gap, y, x + gap, y), fill=FAINT, width=line)
    return out
