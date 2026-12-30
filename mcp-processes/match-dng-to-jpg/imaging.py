"""Image maths for the DNG-to-JPG matcher: colour conversion, alignment, scoring."""
import io
import numpy as np
from PIL import Image, ImageCms, ImageDraw, ImageOps

Image.MAX_IMAGE_PIXELS = None


def load_jpg(path):
    """Open a JPG as upright sRGB. Pixel phones save Display P3, so honour the profile."""
    im = Image.open(path)
    icc = im.info.get("icc_profile")
    im = ImageOps.exif_transpose(im).convert("RGB")
    if icc:
        try:
            im = ImageCms.profileToProfile(
                im, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                ImageCms.createProfile("sRGB"),
                renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC)
        except ImageCms.PyCMSError:
            pass
    return im


def arr(im):
    return np.asarray(im, dtype=np.float32) / 255.0


def lab(rgb):
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]], dtype=np.float32)
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883], dtype=np.float32)
    f = np.where(xyz > 0.008856, np.cbrt(np.maximum(xyz, 1e-9)), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], axis=-1)


def luma(rgb):
    return rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def resize(a, w, h):
    """Area-ish resize of a float image (H, W) or (H, W, 3)."""
    if a.ndim == 2:
        return np.asarray(Image.fromarray(a.astype(np.float32)).resize((w, h), Image.BOX if w < a.shape[1] else Image.BILINEAR))
    return np.stack([resize(a[..., i], w, h) for i in range(a.shape[2])], axis=-1)


def _texture(y):
    """Exposure-independent structure: log luminance minus its local mean, normalised."""
    l = np.log(np.maximum(y, 0) + 0.03)
    h, w = l.shape
    k = max(2, min(h, w) // 12)
    low = resize(resize(l, max(2, w // k), max(2, h // k)), w, h)
    t = l - low
    return np.clip(t / (t.std() + 1e-6), -3, 3)


def _ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-9))


def _sample(img, cx, cy, w, h, angle, outw, outh):
    """Bilinear sample of a w x h box centred on (cx, cy) (fractions), rotated by angle degrees."""
    H, W = img.shape
    u, v = np.meshgrid((np.arange(outw) + 0.5) / outw - 0.5, (np.arange(outh) + 0.5) / outh - 0.5)
    x, y = u * w * W, v * h * H
    t = np.deg2rad(angle)
    xs = cx * W + x * np.cos(t) - y * np.sin(t) - 0.5
    ys = cy * H + x * np.sin(t) + y * np.cos(t) - 0.5
    xs, ys = np.clip(xs, 0, W - 1.001), np.clip(ys, 0, H - 1.001)
    x0, y0 = xs.astype(int), ys.astype(int)
    fx, fy = xs - x0, ys - y0
    return ((img[y0, x0] * (1 - fx) + img[y0, x0 + 1] * fx) * (1 - fy)
            + (img[y0 + 1, x0] * (1 - fx) + img[y0 + 1, x0 + 1] * fx) * fy)


SPILL = 0.006   # how far the JPG may reach past the DNG's frame: darktable trims a few pixels that the phone keeps


def align(raw_rgb, jpg_rgb):
    """Find which part of the full DNG frame the JPG shows.

    Returns (left, top, right, bottom, angle, similarity); edges are fractions of the frame, and may lie up to SPILL
    outside it."""
    H, W = raw_rgb.shape[:2]
    jh, jw = jpg_rgb.shape[:2]
    # height fraction = width fraction * ratio, assuming square pixels
    ratio = (jh / jw) * (W / H)
    ry, jy = luma(raw_rgb), luma(jpg_rgb)

    def fit(level, start, steps):
        scale = level / max(W, H)
        rt = _texture(resize(ry, round(W * scale), round(H * scale)))

        def score(p):
            cx, cy, s, ang = p
            ow, oh = max(8, round(s * W * scale)), max(8, round(s * ratio * H * scale))
            if min(cx - s / 2, cy - s * ratio / 2) < -SPILL or max(cx + s / 2, cy + s * ratio / 2) > 1 + SPILL:
                return -1.0
            key = (ow, oh)
            if key not in cache:
                cache[key] = _texture(resize(jy, ow, oh))
            return _ncc(_sample(rt, cx, cy, s, s * ratio, ang, ow, oh), cache[key])

        cache = {}
        best, bs = np.array(start, float), score(start)
        step = np.array(steps, float)
        while step[0] > 0.12 / level:
            moved = False
            for i in range(4):
                for d in (-1, 1):
                    q = best.copy()
                    q[i] += d * step[i]
                    v = score(q)
                    if v > bs + 1e-5:
                        best, bs, moved = q, v, True
            if not moved:
                step /= 2
        return best, bs

    smax = min(1.0, 1.0 / ratio)
    starts = []
    for s in np.linspace(smax, 0.45 * smax, 12):
        rx, ryy = (1 - s) / 2, (1 - s * ratio) / 2
        for cx in sorted({0.5, 0.5 - rx * 0.5, 0.5 + rx * 0.5}):
            for cy in sorted({0.5, 0.5 - ryy * 0.5, 0.5 + ryy * 0.5}):
                starts.append((cx, cy, s, 0.0))
    coarse = [fit(96, s, (0.02, 0.02, 0.02, 0.5)) for s in starts]
    coarse.sort(key=lambda t: -t[1])
    best, bs = fit(256, tuple(coarse[0][0]), (0.008, 0.008, 0.008, 0.4))
    best, bs = fit(700, tuple(best), (0.003, 0.003, 0.003, 0.2))
    cx, cy, s, ang = best
    box = (cx - s / 2, cy - s * ratio / 2, cx + s / 2, cy + s * ratio / 2)
    return (*map(float, box), float(ang), float(bs))


def blur_matrix(n, sigma):
    """The n x n matrix that blurs a column of n values with a Gaussian of sigma pixels."""
    x = np.arange(n, dtype=np.float32)
    k = np.exp(-0.5 * ((x[:, None] - x) / sigma) ** 2)
    return k / k.sum(1, keepdims=True)


def blur(a, sigma):
    """Gaussian blur of a (H, W) image."""
    return blur_matrix(a.shape[0], sigma) @ a @ blur_matrix(a.shape[1], sigma).T


TILES = 8, 6    # rows and columns of the pieces that offsets compares


def offsets(dng, jpg):
    """How far dng's content is shifted against jpg's, two pictures of the same size: (ax, bx, ay, by), where what jpg
    shows at the fractions x, y is at x + ax + bx * (x - 0.5), y + ay + by * (y - 0.5) in dng. None when too few pieces
    of the pictures agree."""
    pics = []
    for rgb in (dng, jpg):
        light = blur(lab(rgb)[..., 0], 1)
        pics.append(light - blur(light, 12))
    height, width = pics[0].shape
    h, w = height // TILES[0], width // TILES[1]
    window = np.outer(np.hanning(h), np.hanning(w))
    found = []
    for i in range(TILES[0]):
        for j in range(TILES[1]):
            a, b = (np.fft.rfft2(p[i * h:(i + 1) * h, j * w:(j + 1) * w] * window) for p in pics)
            cross = a * np.conj(b)
            peak = np.fft.fftshift(np.fft.irfft2(cross / (np.abs(cross) + 1e-9), (h, w)))
            y, x = np.unravel_index(np.argmax(peak), peak.shape)
            part = np.clip(peak[max(0, y - 2):y + 3, max(0, x - 2):x + 3], 0, None)     # the peak lies between pixels
            ys, xs = np.mgrid[max(0, y - 2):max(0, y - 2) + part.shape[0], max(0, x - 2):max(0, x - 2) + part.shape[1]]
            total = part.sum() + 1e-9
            found.append(((j + 0.5) / TILES[1] - 0.5, (i + 0.5) / TILES[0] - 0.5,
                          float((xs * part).sum() / total) - w // 2, float((ys * part).sum() / total) - h // 2, float(total)))
    u, v, dx, dy, sure = np.array(found).T
    out = []
    for at, moved, size in ((u, dx, width), (v, dy, height)):
        good = np.clip(sure, 0, 1) ** 2
        for _ in range(5):                      # pieces that disagree with the others lose their weight
            line = np.linalg.lstsq(np.stack([good, good * at], 1), moved * good, rcond=None)[0]
            miss = np.abs(line[0] + line[1] * at - moved)
            good = np.clip(sure, 0, 1) ** 2 / (1 + (miss / 0.5) ** 2)
        if (miss < 1.5).mean() < 0.4:
            return None
        out += [float(line[0] / size), float(line[1] / size)]
    return tuple(out)


def grid_lab(rgb, nx, ny):
    """Lab of block averages, plus the spread of L inside each block."""
    return lab(np.clip(resize(rgb, nx, ny), 0, 1))


def difference(a, b):
    """Average colour difference (Delta E 76) after a light blur, so noise and tiny shifts don't count."""
    h, w = b.shape[:2]
    nx = min(w, 128)
    ny = max(2, round(nx * h / w))
    d = grid_lab(a, nx, ny) - grid_lab(b, nx, ny)
    e = np.sqrt((d ** 2).sum(-1))
    return dict(average=round(float(e.mean()), 2), worst_5_percent=round(float(np.percentile(e, 95)), 2),
                brightness=round(float(d[..., 0].mean()), 2), green_red=round(float(d[..., 1].mean()), 2),
                blue_yellow=round(float(d[..., 2].mean()), 2)), e


def zones(a, b):
    """Difference by JPG brightness, for the agent to reason about."""
    nx = 96
    ny = max(2, round(nx * b.shape[0] / b.shape[1]))
    la, lb = grid_lab(a, nx, ny), grid_lab(b, nx, ny)
    out = {}
    for name, lo, hi in (("shadows", -1, 30), ("midtones", 30, 70), ("highlights", 70, 101)):
        m = (lb[..., 0] > lo) & (lb[..., 0] <= hi)
        if m.mean() < 0.01:
            continue
        d = (la - lb)[m].mean(0)
        ca, cb = np.hypot(la[..., 1], la[..., 2])[m].mean(), np.hypot(lb[..., 1], lb[..., 2])[m].mean()
        out[name] = dict(share_percent=round(float(m.mean() * 100)), brightness=round(float(d[0]), 1),
                         green_red=round(float(d[1]), 1), blue_yellow=round(float(d[2]), 1),
                         colorfulness=round(float(ca - cb), 1))
    return out


AREAS = ("top left", "top", "top right", "left", "center", "right", "bottom left", "bottom", "bottom right")


def area_brightness(rgb):
    """L of the picture's nine areas, three by three, in the order of AREAS."""
    light = grid_lab(rgb, 96, 96)[..., 0]
    return light.reshape(3, 32, 3, 32).mean((1, 3)).ravel()


def bands(rgb, levels=3):
    """RMS energy of successive fine-to-coarse detail bands of luminance."""
    y = lab(rgb)[..., 0]
    out = []
    for _ in range(levels):
        h, w = y.shape
        half = resize(y, w // 2, h // 2)
        out.append(float(np.sqrt(np.mean((y[:h // 2 * 2, :w // 2 * 2] - np.kron(half, np.ones((2, 2)))) ** 2))) + 0.02)
        y = half
    return np.array(out)


TONE_WEIGHTS = np.array([0.5, 0.4, 0.4, 0.5, 0.8, 1.0, 1.2, 1.2], dtype=np.float32)


def tones(rgb):
    """Brightness of the darkest 2%, middle and brightest parts of the picture."""
    return np.percentile(lab(rgb)[..., 0], [2, 25, 50, 80, 90, 95, 98, 99.5])


def _bands(rgb, n):
    y = lab(rgb)[..., 0]
    for _ in range(n):
        h, w = y.shape[0] // 2 * 2, y.shape[1] // 2 * 2
        half = resize(y, w // 2, h // 2) if (h, w) == y.shape else resize(y[:h, :w], w // 2, h // 2)
        yield np.abs(y[:h, :w] - np.kron(half, np.ones((2, 2))))
        y = half


def edges(rgb):
    """Edge strength at the two finest scales. The strongest 5% are edges; noise hardly reaches them."""
    return np.array([np.percentile(b, 95) for b in _bands(rgb, 2)]) + 0.1


def grain(rgb):
    """Noise level: the typical pixel-to-pixel difference, ignoring edges."""
    return float(np.median(next(_bands(rgb, 1))))


def comparison(jpg, dng, width=560):
    """One JPEG for the agent: target, current DNG, and a difference map."""
    h = round(width * jpg.shape[0] / jpg.shape[1])
    if h > width * 1.4:
        width = round(width * 0.7)
        h = round(width * jpg.shape[0] / jpg.shape[1])
    a, b = (Image.fromarray((np.clip(x, 0, 1) * 255).astype(np.uint8)).resize((width, h), Image.LANCZOS) for x in (jpg, dng))
    _, e = difference(dng, jpg)
    m = np.clip(e / 20, 0, 1)
    heat = Image.fromarray((np.stack([m, m * 0.45, 0.15 * (1 - m)], -1) * 255).astype(np.uint8)).resize((width, h), Image.BILINEAR)
    sheet = Image.new("RGB", (width * 3 + 16, h + 18), "white")
    d = ImageDraw.Draw(sheet)
    for i, (t, im) in enumerate((("TARGET JPG", a), ("DNG NOW", b), ("DIFFERENCE (bright = worse)", heat))):
        sheet.paste(im, (i * (width + 8), 18))
        d.text((i * (width + 8) + 4, 3), t, fill="black")
    buf = io.BytesIO()
    sheet.save(buf, "JPEG", quality=82)
    return buf.getvalue()
