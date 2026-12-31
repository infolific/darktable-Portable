"""Makes a small copy of a DNG for quick renders: the same raw data averaged to a fraction of the size, with the same
color information. darktable renders it about ten times faster than the original, and nearly the same."""
import struct

import numpy as np

from dng_file import CFA, EXIF, Dng, NotSupported

SIZE = 2000         # the copy's longer side in pixels, about
ACTIVE_AREA, CROP_ORIGIN, CROP_SIZE, OPCODES2 = 50829, 50719, 50720, 51009
# what the copy keeps: camera, color, black and white levels, noise, corrections and capture settings
KEEP = (271, 272, 274, 305, 306, 33421, 33422, 50706, 50707, 50708, 50710, 50711, 50713, 50714, 50717, 50718, 50721, 50722,
        50723, 50724, 50727, 50728, 50730, 50731, 50732, 50733, 50734, 50738, 50739, 50778, 50779, 50780, 50936, 50940, 50941,
        51009, 51022, 51041, 51110)
KEEP_EXIF = (33434, 33437, 34855, 36867, 37386, 42036)
# a raw image that needs one of these is left alone: a linearization table, rows or columns with black levels of their own
REFUSE = (50712, 50715, 50716)


def average(raw, k):
    """A color filter array of 1/k the size with the same pattern: each value is the mean of the same-color ones around it."""
    height, width = (n // k // 2 * 2 for n in raw.shape)
    out = np.empty((height, width), np.float32)
    for a in range(2):
        for b in range(2):
            p = raw[a::2, b::2].astype(np.float32)
            for axis, (offset, n) in enumerate(((a, height), (b, width))):
                q = np.moveaxis(p, axis, 0)
                size = q.shape[0]
                center = (2 * np.arange(n // 2) + offset + 0.5) * k          # of the new values, in old pixels
                low, high = (np.clip((center + side - offset - 0.5) / 2 + 0.5, 0, size) for side in (-k, k))
                total = np.concatenate([np.zeros((1,) + q.shape[1:]), np.cumsum(q, 0, dtype=np.float64)])

                def upto(x):
                    i = np.minimum(x.astype(int), size - 1)
                    f = (x - i)[:, None]
                    return total[i] * (1 - f) + total[i + 1] * f
                p = np.moveaxis(((upto(high) - upto(low)) / (high - low)[:, None]).astype(np.float32), 0, axis)
            out[a::2, b::2] = p
    return out


def _scaled_opcodes(data, old, new):
    """The gain maps (lens shading) of an opcode list, with their areas changed from the old (height, width) to the new."""
    out, at = bytearray(data), 4
    for _ in range(struct.unpack(">I", data[:4])[0]):
        number, _, _, size = struct.unpack(">4I", data[at:at + 16])
        at += 16
        if number == 9:
            top, left, bottom, right = struct.unpack(">4I", data[at:at + 16])
            edge = lambda x, n, m: m if x >= n - 1 else x * m // n
            struct.pack_into(">4I", out, at, top, left, edge(bottom, old[0], new[0]), edge(right, old[1], new[1]))
        at += size
    return bytes(out)


def _directory_bytes(tags, start):
    """A TIFF directory for a file position, and where each short value is in it."""
    after, entries, extra, places = start + 2 + 12 * len(tags) + 4, b"", b"", {}
    for tag in sorted(tags):
        kind, count, data = tags[tag]
        if len(data) <= 4:
            places[tag] = start + 2 + len(entries) + 8
            value = data.ljust(4, b"\0")
        else:
            value = struct.pack("<I", after + len(extra))
            extra += data + b"\0" * (len(data) % 2)
        entries += struct.pack("<HHI", tag, kind, count) + value
    return struct.pack("<H", len(tags)) + entries + b"\0" * 4 + extra, places


def make(source, target):
    """Write a small copy of the DNG source as target and return how many times smaller it is. NotSupported when this
    kind of file, or one this small, is better used as it is."""
    try:
        import rawpy   # reads the raw data, which phones compress
    except ImportError as exc:
        raise NotSupported(f"rawpy isn't available ({exc})")
    dng = Dng(source)
    k = round(max(dng.width, dng.height) / SIZE)
    if k < 2:
        raise NotSupported("the photo is small already")
    if any(t in d for t in REFUSE for d in (dng.main, dng.raw)) or dng.numbers(dng.raw, 33421) != [2, 2]:
        raise NotSupported("an unusual kind of raw image")
    if dng.numbers(dng.raw, ACTIVE_AREA) not in ([], [0, 0, dng.height, dng.width]):
        raise NotSupported("a raw image with masked borders")
    try:
        # opened here, because rawpy itself can't open every name that Windows allows
        with open(source, "rb") as f, rawpy.imread(f) as photo:
            raw = photo.raw_image.copy()
    except rawpy.LibRawError as exc:
        raise NotSupported(f"rawpy can't read it ({exc})")
    if raw.shape != (dng.height, dng.width):
        raise NotSupported("rawpy reads another size")
    small = average(raw, k)
    height, width = small.shape
    data = np.clip(np.round(small), 0, 65535).astype("<u2").tobytes()
    tags = {t: d[t] for d in (dng.main, dng.raw) for t in KEEP if t in d}
    if OPCODES2 in tags:
        kind, count, opcodes = tags[OPCODES2]
        tags[OPCODES2] = (kind, count, _scaled_opcodes(opcodes, raw.shape, small.shape))

    def put(tag, kind, *values):
        tags[tag] = (kind, len(values), struct.pack("<%d%s" % (len(values), {3: "H", 4: "I"}[kind]), *values))
    for tag, kind, value in ((254, 4, 0), (256, 4, width), (257, 4, height), (258, 3, 16), (259, 3, 1), (262, 3, CFA), (273, 4, 0),
                             (277, 3, 1), (278, 4, height), (279, 4, len(data)), (284, 3, 1), (EXIF, 4, 0)):
        put(tag, kind, value)
    origin, size = dng.numbers(dng.raw, CROP_ORIGIN), dng.numbers(dng.raw, CROP_SIZE)
    if origin and size:
        left, top = (round(x / k) for x in origin)
        right, bottom = (round((n - o - s) / k) for n, o, s in zip((dng.width, dng.height), origin, size))
        put(CROP_ORIGIN, 4, left, top)
        put(CROP_SIZE, 4, width - left - right, height - top - bottom)
    main, places = _directory_bytes(tags, 8)
    main += b"\0" * (len(main) % 2)
    exif, _ = _directory_bytes({t: dng.exif[t] for t in KEEP_EXIF if t in dng.exif}, 8 + len(main))
    out = bytearray(b"II*\0" + struct.pack("<I", 8) + main + exif)
    struct.pack_into("<I", out, places[EXIF], 8 + len(main))
    struct.pack_into("<I", out, places[273], len(out))
    with open(target, "wb") as f:
        f.write(out + data)
    return k
