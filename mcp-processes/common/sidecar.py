"""XMP sidecar rules: who made the darktable edits, and saving without touching anything else."""
import hashlib
import json
import os
import re
import shutil
import time
import xml.etree.ElementTree as ET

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
    """Fingerprint of the darktable edit itself (not timestamps)."""
    items = _dt_items(root)
    core = {k: items.get(k) for k in ("history", "history_end", "masks_history", "iop_order_version", "iop_order_list")}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()


def path_for(dng):
    return dng + ".xmp"


class Ledger:
    """Fingerprints of edits this tool saved. Only a person deleting the file loses them."""

    def __init__(self, path):
        self.path = path
        # a damaged file is kept aside, and its edits then count as manual ones; one that can't be opened stops the run
        self.data = read_json(path, {})

    def add(self, sig, dng, score):
        self.data[self._key(sig, dng)] = dict(file=os.path.basename(dng), saved=time.strftime("%Y-%m-%d %H:%M:%S"), difference=score)
        write_json(self.path, self.data)

    def has(self, sig, dng):
        return self._key(sig, dng) in self.data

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
    """(kind, explanation). kinds: none, tool, default, manual, unknown. The last two need permission."""
    p = path_for(dng)
    if not os.path.exists(p):
        return "none", "no XMP sidecar yet"
    try:
        root = ET.parse(p).getroot()
    except (ET.ParseError, OSError) as e:
        return "unknown", f"the XMP sidecar can't be read ({e})"
    items = _dt_items(root)
    hist = items.get("history")
    entries = hist[3][0][3] if hist and hist[3] else []
    masks = items.get("masks_history")
    has_masks = bool(masks and masks[3] and masks[3][0][3])
    if not entries and not has_masks:
        # history_* leftovers in a form we don't know (very old sidecars) stay protected
        old = [k for k in items if k.startswith(("history_operation", "history_params", "mask")) and k != "masks_history"]
        return ("unknown", "old-style darktable data") if old else ("none", "sidecar has no darktable edits")
    if ledger.has(signature(root), dng):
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


def backup(dng, folder):
    p = path_for(dng)
    if not os.path.exists(p):
        return None
    os.makedirs(folder, exist_ok=True)
    tag = hashlib.sha256(os.path.abspath(p).lower().encode()).hexdigest()[:8]
    dst = os.path.join(folder, time.strftime("%Y%m%d-%H%M%S-") + tag + "-" + os.path.basename(p))
    shutil.copy2(p, dst)
    return dst
