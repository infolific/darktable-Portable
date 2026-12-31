"""Comparing looks: which versions of a photo to make, and keeping the one that was picked. It works on sidecars alone, and
needs neither darktable nor NumPy."""
from __future__ import annotations

import argparse
import os
import re

import selection
import sidecar

# the looks each option offers, by option. looks.py says what they do
LOOKS = {"--light": ("bright", "open shadows", "moody"), "--color": ("vivid", "warm", "cool"), "--detail": ("crisp", "soft")}
PLAIN = "Plain match"
MARK = re.compile(r"\bkeep\b", re.IGNORECASE)


def parse(text):
    """The looks to compare that text lists: "moody, vivid + crisp" gives [["moody"], ["vivid", "crisp"]]. ValueError says
    what is wrong with it."""
    found = []
    for part in text.split(","):
        names = [" ".join(name.lower().split()) for name in part.split("+")]
        for name in names:
            if not any(name in looks for looks in LOOKS.values()):
                raise ValueError((f"{name!r} isn't a look" if name else "there is a look missing")
                                 + ". The looks are " + ", ".join(look for looks in LOOKS.values() for look in looks))
        for looks in LOOKS.values():
            same = [name for name in names if name in looks]
            if len(same) > 1:
                raise ValueError(f"{' and '.join(same)} can't be mixed: take one of {', '.join(looks)}")
        look = [name for looks in LOOKS.values() for name in looks if name in names]
        if look in found:
            raise ValueError(f"{' + '.join(look)} is there twice")
        found.append(look)
    return found


def looks_list(text):
    """argparse type of --compare-looks: the list as text, tidied up. Blank stays blank."""
    if not text.strip():
        return ""
    try:
        return ", ".join(" + ".join(look) for look in parse(text))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def title(look):
    """A version's name in darktable: "Vivid + crisp"."""
    return " + ".join(look).capitalize()


def marked(version):
    """Whether the person put the word keep into the version's name."""
    return bool(MARK.search(version.name))


def unmarked(version):
    """The version's name without the mark."""
    name = " ".join(MARK.sub(" ", version.name).split()).strip(" :,-")
    return name or (version.entry or {}).get("version") or "Kept version"


READY, WAITING, STUCK, DONE = "ready", "waiting", "stuck", "done"


class Plan:
    """What to do with the versions of one photo: state, and why in words. When it is ready, pick is the version to keep,
    remove holds the ones to delete and stay those that a person made or changed."""

    def __init__(self, dng, ledger):
        self.dng, self.pick, self.remove, self.stay = dng, None, [], []
        versions = sidecar.versions(dng, ledger)
        self.state, self.why = self._decide(versions)

    def _decide(self, versions):
        problems = [v.problem for v in versions if v.problem]
        if problems:
            return STUCK, problems[0]
        edits = [v for v in versions if v.edited]
        picks = [v for v in edits if marked(v)]
        if len(picks) > 1:
            return STUCK, f"{len(picks)} versions have the word keep in their name: " + ", ".join(v.name for v in picks)
        if not picks and len(edits) > 1:
            return WAITING, f"{len(edits)} versions: " + ", ".join(v.name or f"number {v.number}" for v in edits)
        if not edits:
            return DONE, "no edits"
        pick = self.pick = (picks or edits)[0]
        for v in edits:
            if v is not pick:
                # a run that was stopped may have left the picked edit twice
                (self.remove if v.entry or v.signature == pick.signature else self.stay).append(v)
        if pick.number and any(v.number == 0 for v in self.stay):
            return STUCK, ("you edited the main version (number 0) by hand, so the one to keep can't take its place. Delete one of "
                           "the two in darktable")
        if not pick.number and not self.remove and not marked(pick):
            return DONE, "only one version"
        text = f"keep {unmarked(pick)}"
        if self.remove:
            text += "; remove " + ", ".join(v.name or f"number {v.number}" for v in self.remove)
        if self.stay:
            text += "; edited by hand, so left alone: " + ", ".join(v.name or f"number {v.number}" for v in self.stay)
        return READY, text


def clean_up(plan, backups):
    """Do what a plan says: the pick's edit goes into the main sidecar, which keeps everything else in it, and the other
    versions are deleted. Every file is copied to the folder backups first."""
    pick, main = plan.pick, sidecar.path_for(plan.dng)
    old = b""
    if os.path.exists(main):
        with open(main, "rb") as f:
            old = f.read()
    for path in dict.fromkeys([main, pick.path] + [v.path for v in plan.remove]):
        sidecar.backup(path, backups)
    merged = sidecar.merge(old or pick.data, pick.data, unmarked(pick))
    if sidecar.signature(sidecar.ET.fromstring(merged)) != pick.signature:
        raise ValueError("the edit would have changed")
    if pick.number:
        # first the pictures that the edit uses, so that it is never without them
        source, target = sidecar.data_file(pick.path), sidecar.data_file(main)
        if os.path.exists(source):
            with open(source, "rb") as f:
                sidecar.write_atomic(target, f.read())
        elif os.path.exists(target):
            os.remove(target)
    sidecar.write_atomic(main, merged)
    for v in ([pick] if pick.number else []) + [v for v in plan.remove if v.number]:
        sidecar.remove(v.path)


class CleanUp:
    """The photos in a folder that this process made several versions of, and what to do with each. files is the text of a
    list of DNGs, which are then the only photos, whatever the other choices of photos say."""

    def __init__(self, folder, ledger, recursive=False, start="", end="", limit=0, files=""):
        self.folder, self.ledger = folder, ledger
        self.plans = {READY: [], WAITING: [], STUCK: [], DONE: []}
        self.missing, self.others = [], []      # in the list, but not there, or without versions
        if files:
            dngs, self.missing = selection.listed(files, folder)
            self.others = [dng for dng in dngs if not ledger.compared(dng)]
            start, end, limit = "", "", 0
        else:
            dngs = self._in_folder(recursive)
        for dng in dngs:
            if not ledger.compared(dng):
                continue
            day = selection.capture_time(dng)[:10] if start or end else ""
            if (start and day < start) or (end and (not day or day > end)):
                continue
            plan = Plan(dng, ledger)
            self.plans[plan.state].append(plan)
        ready = self.plans[READY]
        self.plans[READY], self.later = (ready[:limit], ready[limit:]) if limit else (ready, [])

    def _in_folder(self, recursive):
        """The DNGs in the folder, in the order of their names."""
        for root, dirs, files in os.walk(self.folder):
            dirs.sort()
            if not recursive:
                dirs[:] = []
            yield from (os.path.join(root, name) for name in sorted(files) if name.lower().endswith(selection.DNG))

    def listing(self):
        """The plans as text, for the preview."""
        lines = []
        for heading, plans in (("Will be cleaned up", self.plans[READY]), ("Left for another run by --maximum-photos", self.later),
                               ("Nothing picked yet: left alone", self.plans[WAITING]), ("Needs a look: left alone", self.plans[STUCK])):
            if plans or plans is self.plans[READY]:
                lines += [f"{heading}: {len(plans)}"] + [f"  {self.name(p)}  ({p.why})" for p in plans] + [""]
        if self.plans[DONE]:
            lines += [f"Only one version left, nothing to do: {len(self.plans[DONE])}", ""]
        for heading, dngs in (("In the list, but there is no such DNG file", self.missing),
                              ("In the list, but --compare-looks made no versions of it", self.others)):
            if dngs:
                lines += [f"{heading}: {len(dngs)}"] + ["  " + selection.shown(dng, self.folder) for dng in dngs] + [""]
        return "\n".join(lines).rstrip()

    def name(self, plan):
        """A photo's path as people see it."""
        return selection.shown(plan.dng, self.folder)

    def run(self, backups, tell):
        """Clean up every photo that is ready, with a line to tell for each. Returns how many failed."""
        failed = 0
        for plan in self.plans[READY]:
            try:
                now = Plan(plan.dng, self.ledger)
                if (now.state, now.why) != (READY, plan.why):
                    raise ValueError("its versions changed while this was running")
                clean_up(now, backups)
                tell(f"{self.name(plan)}: {plan.why}")
            except (OSError, ValueError) as exc:
                failed += 1
                tell(f"{self.name(plan)}: not cleaned up, {exc}")
        return failed
