"""XMP sidecar rules: who made the darktable edits, and saving without touching anything else."""
import hashlib
import json
import os
import re
import shutil
import time
import xml.etree.ElementTree as ET

import xmp_masks
from app_base import read_json, write_json

DT = "{http://darktable.sf.net/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
# darktable data that isn't an edit: never replaced
KEEP = {"colorlabels", "import_timestamp", "export_timestamp", "print_timestamp", "neural_restore"}


# what classify calls edits that this process didn't make, or can't be sure about
NEED_PERMISSION = ("manual", "unknown")


def _descriptions(root):
    return list(root.iter(RDF + "Description"))


def _dt_items(root):
    """Edit-related darktable attributes and elements, as {name: canonical text}."""
    out = {}
    for d in _descriptions(root):
        for k, v in d.attrib.items():
            if k.startswith(DT) and k[len(DT):] not in KEEP:
                out[k[len(DT):]] = v
        for e in d:
            if e.tag.startswith(DT) and e.tag[len(DT):] not in KEEP:
                out[e.tag[len(DT):]] = _canon(e)
    return out


def _canon(e):
    return [e.tag, sorted(e.attrib.items()), (e.text or "").strip(), [_canon(c) for c in e]]


def others(root):
    """Everything that isn't a darktable edit, for proving it was left alone."""
    out = []
    for d in _descriptions(root):
        out += [("a", k, v) for k, v in d.attrib.items() if not _is_edit(k)]
        out += [("e", json.dumps(_canon(c))) for c in d if not _is_edit(c.tag)]
    return sorted(out)


def _is_edit(tag):
    return tag.startswith(DT) and tag[len(DT):] not in KEEP


def signature(root):
    """Fingerprint of the darktable edit itself (not timestamps). It stays the same when darktable only opened the edit and
    saved it again."""
    return _fingerprint(root, _settled)


def _fingerprint(root, form):
    items = _dt_items(root)
    core = {k: items.get(k) for k in ("history", "history_end", "masks_history", "iop_order_version", "iop_order_list")}
    return hashlib.sha256(json.dumps(form(core), sort_keys=True).encode()).hexdigest()


def _settled(x):
    """What _dt_items gives, with every history step and mask as xmp_masks.settled has it."""
    if isinstance(x, dict):
        return {k: _settled(v) for k, v in x.items()}
    if not isinstance(x, list) or not x:
        return x
    tag, attributes, text, children = x
    if tag == RDF + "li":
        attributes = sorted(xmp_masks.settled({k.replace(DT, ""): v for k, v in attributes}).items())
    return [tag, attributes, text, [_settled(c) for c in children]]


def path_for(dng):
    return dng + ".xmp"


class Ledger:
    """Fingerprints of edits this tool saved. Only a person deleting the file loses them."""

    def __init__(self, path, warn=None):
        self.path = path
        # a damaged file is kept aside, and its edits then count as manual ones; one that can't be opened stops the run
        self.data = read_json(path, {}, warn)
        self._compared = {e["file"].lower() for e in self.data.values() if e.get("version")}

    def add(self, root, dng, score, version=""):
        """Note the edit in the sidecar root. version names it when it is one of several to choose from."""
        entry = dict(file=os.path.basename(dng), saved=time.strftime("%Y-%m-%d %H:%M:%S"), difference=score)
        if version:
            entry["version"] = version
            self._compared.add(entry["file"].lower())
        self.data[self._key(signature(root), dng)] = entry
        write_json(self.path, self.data)

    def entry(self, root, dng):
        """What was noted about the edit in the sidecar root, None when this tool didn't make it."""
        found = self.data.get(self._key(signature(root), dng))
        # as up to version 2.0.0 of Match DNG to JPG
        return found or self.data.get(self._key(_fingerprint(root, lambda core: core), dng))

    def compared(self, dng):
        """Whether this tool ever saved several versions of the photo to choose from."""
        return os.path.basename(dng).lower() in self._compared

    @staticmethod
    def _key(sig, dng):
        return sig + ":" + os.path.basename(dng).lower()


def write_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def classify(dng, ledger):
    """(kind, explanation) of a photo. kinds: none, tool, default, manual, unknown. The last two need permission."""
    p = path_for(dng)
    kind, why = "none", "no XMP sidecar yet"
    if os.path.exists(p):
        try:
            kind, why = kind_of(ET.parse(p).getroot(), dng, ledger)
        except (ET.ParseError, OSError) as e:
            return "unknown", f"the XMP sidecar can't be read ({e})"
    if kind in ("none", "default") and ledger.compared(dng) and any(v.edited for v in versions(dng, ledger)):
        return "tool", "matched before, and another version of it was kept"
    return kind, why


def kind_of(root, dng, ledger):
    """classify for one sidecar of the photo."""
    items = _dt_items(root)
    hist = items.get("history")
    entries = hist[3][0][3] if hist and hist[3] else []
    masks = items.get("masks_history")
    has_masks = bool(masks and masks[3] and masks[3][0][3])
    if not entries and not has_masks:
        # history_* leftovers in a form we don't know (very old sidecars) stay protected
        old = [k for k in items if k.startswith(("history_operation", "history_params", "mask")) and k != "masks_history"]
        return ("unknown", "old-style darktable data") if old else ("none", "sidecar has no darktable edits")
    if ledger.entry(root, dng):
        return "tool", "last edited by this tool"
    try:
        end = int(items.get("history_end", "-1"))
    except ValueError:
        end = -1
    cur, auto, basic = (items.get("history_%s_hash" % k) for k in ("current", "auto", "basic"))
    if cur and cur in (auto, basic) and end == len(entries) and not has_masks:
        return "default", "only darktable's automatic defaults"
    if cur and (auto or basic):
        return "manual", "edited in darktable, or by an MCP session this tool has no record of"
    return "unknown", "can't tell who made the darktable edits"


class Version:
    """One of the versions (darktable calls them duplicates) of a photo: number 0 is <name>.dng.xmp, 1 is <name>_01.dng.xmp
    and so on. edited: it has more than darktable's defaults. entry: what the ledger says about it, None when a person or
    another program made it or changed it. problem: why it can't be read, else blank."""

    def __init__(self, number, path, dng, ledger):
        self.number, self.path = number, path
        self.name, self.edited, self.entry, self.signature, self.problem, self.data = "", True, None, "", "", b""
        try:
            with open(path, "rb") as f:
                self.data = f.read()
            root = ET.fromstring(self.data)
        except (ET.ParseError, OSError) as e:
            self.problem = f"{os.path.basename(path)} can't be read ({e})"
            return
        self.name = next((d.get(DT + "version_name") for d in _descriptions(root) if d.get(DT + "version_name")), "")
        self.edited = kind_of(root, dng, ledger)[0] not in ("none", "default")
        self.signature, self.entry = signature(root), ledger.entry(root, dng)


def version_path(dng, number):
    """The sidecar of a photo's version, by darktable's rule."""
    stem, ext = os.path.splitext(dng)
    return path_for(f"{stem}_{number:02d}{ext}" if number else dng)


def data_file(path):
    """The file beside the sidecar at path where darktable keeps the pictures its edit uses, such as painted masks."""
    return path[:-len(".xmp")] + ".dtdata"


def version_numbers(dng):
    """{number: sidecar} of a photo's versions, the main one included when it is there."""
    folder, name = os.path.split(dng)
    stem, ext = os.path.splitext(name)
    pattern = re.compile(re.escape(stem) + r"_(\d{2,4})" + re.escape(ext) + r"\.xmp", re.IGNORECASE)
    names = os.listdir(folder or ".")
    there = {n.lower() for n in names}
    found = {}
    for n in sorted(names):
        m = pattern.fullmatch(n)
        # photo_01.dng.xmp is the main sidecar of photo_01.dng, when there is such a photo
        if m and int(m.group(1)) and n[:-len(".xmp")].lower() not in there:
            found.setdefault(int(m.group(1)), os.path.join(folder, n))
    if os.path.exists(path_for(dng)):
        found[0] = path_for(dng)
    return dict(sorted(found.items()))


def versions(dng, ledger):
    """The photo's versions, in the order of their numbers."""
    return [Version(number, path, dng, ledger) for number, path in version_numbers(dng).items()]


def free_numbers(dng, reuse=()):
    """Numbers that a new version of the photo can have, from 1 on. reuse: numbers that are taken now, but will be free."""
    taken = set(version_numbers(dng)) - set(reuse)
    for number in range(1, 10000):
        path = version_path(dng, number)
        if number not in taken and not os.path.exists(path[:-len(".xmp")]) and (number in reuse or not os.path.exists(data_file(path))):
            yield number


def merge(original, fresh, name):
    """original's non-darktable content + fresh's darktable edit, with darktable's version name set. Returns bytes."""
    for m in re.finditer(rb'xmlns:([\w.-]+)="([^"]+)"', original + fresh):
        prefix = m.group(1).decode()
        if not re.match(r"ns\d+$", prefix):
            ET.register_namespace(prefix, m.group(2).decode())
    a, b = ET.fromstring(original), ET.fromstring(fresh)
    before = others(a)
    ds = _descriptions(a)
    if not ds:
        raise ValueError("the existing sidecar has no RDF description to add edits to")
    for d in ds:
        for k in [k for k in d.attrib if _is_edit(k)]:
            del d.attrib[k]
        for c in [c for c in d if _is_edit(c.tag)]:
            d.remove(c)
    for d in _descriptions(b):
        for k, v in d.attrib.items():
            if _is_edit(k):
                ds[0].set(k, v)
        for c in d:
            if _is_edit(c.tag):
                ds[0].append(c)
    ds[0].set(DT + "version_name", name)
    if others(a) != before:
        raise ValueError("merging would have changed non-darktable data")
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(a, encoding="utf-8") + b"\n"


def backup(path, folder):
    """Copy the sidecar at path to folder, and what darktable keeps beside it. Returns the copy, None when there is nothing."""
    copy = None
    for p in (data_file(path), path):
        copy = None
        if os.path.exists(p):
            os.makedirs(folder, exist_ok=True)
            tag = hashlib.sha256(os.path.abspath(p).lower().encode()).hexdigest()[:8]
            copy = os.path.join(folder, time.strftime("%Y%m%d-%H%M%S-") + tag + "-" + os.path.basename(p))
            shutil.copy2(p, copy)
    return copy


def remove(path):
    """Delete the sidecar at path and what darktable keeps beside it."""
    for p in (path, data_file(path)):
        if os.path.exists(p):
            os.remove(p)
