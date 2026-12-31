"""How long a run will take: from the seconds that similar photos took before, which the report tells, else a guess from the
size of the photos. It needs neither darktable nor NumPy, so the preview uses it too."""
from __future__ import annotations

import datetime
import math
import os
import statistics

import dng_file

# the report's columns that tell how long photos took, and which photos to compare them with
RUN, PHOTO, FOLDER, RESULT = "Run", "Photo", "Folder", "Result"
RESOLUTION, CARD, LOOK, SECONDS = "Resolution", "Graphics card", "Look", "Seconds"
SAVED = "Saved"
NOT_USED, NOT_USABLE = "Not used", "Not usable"     # the graphics card: --use-gpu FALSE, or darktable couldn't use one
VERSIONS = "Versions: "         # starts the looks of a photo that --compare-looks made several versions of

RECENT = 10         # how many earlier photos an estimate goes by
LOOK_UP = 200       # how many photos from before the report had resolutions are looked up on the disk
USUAL = 12.5e6      # pixels, for a photo whose size can't be read
SIMILAR, ADJUSTED, GUESSED = range(3)      # what the seconds of a photo are based on, best first


def ballpark(pixels, versions, card):
    """Seconds for a photo, with this many versions besides the plain match. Measured on a 4-core computer without a graphics
    card: 179 for 12.5 megapixels, 31 more with two versions, and 221 for 50. How much a card saves is a guess."""
    megapixels = pixels / 1e6
    return (165 + 1.1 * megapixels) * (0.8 if card else 1) + versions * (14 + 0.15 * megapixels)


def report_path(working_folder, app_name):
    """The report in the working folder."""
    return os.path.join(working_folder, f"{app_name} report.csv")


def resolution_text(dng):
    """A DNG's resolution for the report, "8156 x 6124". Blank when it can't be read."""
    size = dng_file.resolution(dng)
    return f"{size[0]} x {size[1]}" if size else ""


class Past:
    """A photo that was matched before: pixels, versions, whether a graphics card was used, and the seconds it took."""

    def __init__(self, line, pixels):
        self.pixels = pixels
        self.seconds = float(line.get(SECONDS, "").replace(",", "."))
        looks = line.get(LOOK, "")
        self.versions = looks.count(",") if looks.startswith(VERSIONS) else 0
        self.asked = line.get(CARD, "") != NOT_USED
        self.card = line.get(CARD, "") not in (NOT_USED, NOT_USABLE)    # blank in lines from before there was the column


def history(lines):
    """The photos that the report's lines say were saved, the newest first."""
    def when(line):
        return datetime.datetime.strptime(line.get(RUN, ""), "%Y-%m-%d %H:%M:%S")
    lines = [line for line in lines if line.get(RESULT) == SAVED]
    try:
        lines.sort(key=when)
    except ValueError:      # Excel writes dates its own way when it saves the file. New lines are at the end anyway
        pass
    found, looked_up = [], 0
    for line in reversed(lines):
        try:
            width, height = line.get(RESOLUTION, "").split(" x ")
            pixels = int(width) * int(height)
        except ValueError:
            if looked_up == LOOK_UP:
                continue
            looked_up += 1
            size = dng_file.resolution(os.path.join(line.get(FOLDER, ""), line.get(PHOTO, "")))
            pixels = size[0] * size[1] if size else 0
        try:
            past = Past(line, pixels)
        except ValueError:      # no seconds, as in reports from before 1.7.0
            continue
        if pixels > 0 and 0 < past.seconds < math.inf:
            found.append(past)
    return found


def expects_card(past, use_gpu):
    """Whether a run will use the graphics card: when it may, and the last one that might have did."""
    return bool(use_gpu) and next((p.card for p in past if p.asked), True)


class Estimate:
    """The time that some photos will take. past is what history gives, versions how many each photo gets besides the plain
    match, and card whether a graphics card is used."""

    def __init__(self, past, photos, versions=0, card=True):
        self.past, self.versions, self.card = past, versions, card
        self.used, self.kind = set(), SIMILAR
        self.expected = {dng: self._expect(dng) for dng in photos}
        self.pace = []      # how much longer than expected each photo of this run took

    def _expect(self, dng):
        """The seconds a photo should take: the median of what the most recent ones of the most similar kind took."""
        size = dng_file.resolution(dng)
        pixels = size[0] * size[1] if size else USUAL
        if not self.past:
            self.kind = GUESSED
            return ballpark(pixels, self.versions, self.card)

        def unlike(p):
            # up to about 2% more or fewer pixels is the same size
            return p.card != self.card, p.versions != self.versions, round(abs(math.log(p.pixels / pixels)) * 20)
        least = min(map(unlike, self.past))
        nearest = [p for p in self.past if unlike(p) == least][:RECENT]
        self.used.update(nearest)
        if least != (False, False, 0) or not size:
            self.kind = max(self.kind, ADJUSTED)
        here = ballpark(pixels, self.versions, self.card)
        return statistics.median(p.seconds * here / ballpark(p.pixels, p.versions, p.card) for p in nearest)

    def took(self, dng, seconds):
        """Learn from a photo of this run."""
        if self.expected.get(dng):
            self.pace.append(seconds / self.expected[dng])

    def seconds(self, photos=None):
        """How long these photos, or all, will take, at the pace of this run's last ones."""
        pace = statistics.median(self.pace[-RECENT:]) if self.pace else 1
        return pace * sum(self.expected[dng] for dng in (self.expected if photos is None else photos))

    def basis(self):
        """What the estimate is based on, in words."""
        if self.kind == GUESSED:
            return "a rough guess, as the report has no photos to go by yet"
        n, similar = len(self.used), "similar " if self.kind == SIMILAR else ""
        last = f"based on your last {similar}photo" if n == 1 else f"based on your last {n} {similar}photos"
        return last + ("" if similar else ", adjusted for another resolution or other settings")

    def text(self):
        """The whole estimate as a line."""
        return f"Estimated time: {duration(self.seconds())} for {count(len(self.expected))} ({self.basis()})"


def count(photos):
    """A number of photos, in words."""
    return "1 photo" if photos == 1 else f"{photos} photos"


def duration(seconds):
    """A time in words, no more exact than an estimate is: "about 1 h 50 min"."""
    minutes = seconds / 60
    if minutes < 1:
        return "less than a minute"
    step = 1 if minutes < 20 else 5
    minutes = round(minutes / step) * step
    hours, rest = divmod(minutes, 60)
    return "about " + " ".join(([f"{hours} h"] if hours else []) + ([f"{rest} min"] if rest else []))


def finish(seconds, now=None):
    """When that many seconds have passed: "around 3:40 PM"."""
    now = now or datetime.datetime.now()
    end = datetime.datetime.fromtimestamp(now.timestamp() + seconds)     # right when the clocks change, too
    clock = f"around {end.hour % 12 or 12}:{end.minute:02d} {'AM' if end.hour < 12 else 'PM'}"
    days = (end.date() - now.date()).days
    return clock + ("" if not days else " tomorrow" if days == 1 else f" on {end.date()}")
