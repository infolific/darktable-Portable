"""What the window and the editing step tell each other. The window starts editor.py with a folder of its own for the run: it
puts the photos in there first, and later a file that asks editor.py to stop. editor.py tells how far it is in lines of its
output that start with a mark. It needs neither darktable nor NumPy."""
from __future__ import annotations

import json
import os

from app_base import read_json, write_json

MARK = "\x1e"       # starts a line that is meant for the window; no message has this character


class Session:
    """The folder of one run that the window started."""

    def __init__(self, folder):
        self.folder = folder
        self.photos_file, self.stop_file = os.path.join(folder, "photos.json"), os.path.join(folder, "stop")

    def write(self, photos, replace):
        """Note the DNGs to match, as full paths, and those of them whose edits the person agreed to replace."""
        write_json(self.photos_file, {"photos": list(photos), "replace": list(replace)})

    def read(self):
        """(the DNGs to match, the ones whose edits may be replaced)."""
        found = read_json(self.photos_file, {})
        return found["photos"], set(found["replace"])

    def ask_to_stop(self):
        """Have editor.py stop once the photo it is working on is done."""
        with open(self.stop_file, "wb"):
            pass

    def asked_to_stop(self):
        """Whether the window asked for that."""
        return os.path.exists(self.stop_file)


def line(event, **facts):
    """The line that tells the window about an event."""
    return MARK + json.dumps(dict(facts, event=event))      # ASCII only, so it survives any encoding


def parse(text):
    """The event that a line of output tells about, None for a line that is meant for people."""
    if not text.startswith(MARK):
        return None
    try:
        found = json.loads(text[len(MARK):])
    except ValueError:
        return None
    return found if isinstance(found, dict) and "event" in found else None
