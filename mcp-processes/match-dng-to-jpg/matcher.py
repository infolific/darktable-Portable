"""Finds darktable slider settings that make a DNG look like its JPG."""
import struct

import numpy as np

import areas
import imaging

# The only darktable modules this process will ever set: those of darktable.info's standard workflow, and the color
# equalizer, which the owner approved for flowers and other strong colors.
ALLOWED = {"exposure", "channelmixerrgb", "temperature", "agx", "toneequal", "colorbalancergb", "crop",
           "ashift", "demosaic", "contrastntexture", "atrous", "lens", "denoiseprofile", "colorequal"}

# name: (module, field, start, step, low, high). start None = take darktable's own default for the photo.
P = {
    "exposure": ("exposure", "exposure", None, 0.25, -4, 6),
    "illuminant_x": ("channelmixerrgb", "x", None, 0.006, 0.22, 0.6),
    "illuminant_y": ("channelmixerrgb", "y", None, 0.006, 0.22, 0.5),
    "contrast": ("agx", "curve_contrast_around_pivot", None, 0.25, 0.8, 7),
    "toe": ("agx", "curve_toe_power", None, 0.25, 0.5, 6),
    "shoulder": ("agx", "curve_shoulder_power", None, 0.35, 0.5, 10),
    "black_exposure": ("agx", "range_black_relative_ev", None, 0.6, -16, -4),
    "white_exposure": ("agx", "range_white_relative_ev", None, 0.4, 2, 12),
    "color_purity": ("agx", "master_outset_ratio", None, 0.15, 0.2, 2),
    # color calibration's channel mixer; each row keeps a sum of 1 so greys stay grey
    "red_from_green": ("mix", (0, 1), 0, 0.05, -0.5, 0.5), "red_from_blue": ("mix", (0, 2), 0, 0.05, -0.5, 0.5),
    "green_from_red": ("mix", (1, 0), 0, 0.05, -0.5, 0.5), "green_from_blue": ("mix", (1, 2), 0, 0.05, -0.5, 0.5),
    "blue_from_red": ("mix", (2, 0), 0, 0.05, -0.5, 0.5), "blue_from_green": ("mix", (2, 1), 0, 0.05, -0.5, 0.5),
    "saturation": ("colorbalancergb", "saturation_global", 0, 0.08, -0.7, 0.7),
    "chroma": ("colorbalancergb", "chroma_global", 0, 0.08, -0.7, 0.7),
    "vibrance": ("colorbalancergb", "vibrance", 0, 0.1, -0.7, 0.7),
    "hue_shift": ("colorbalancergb", "hue_angle", 0, 3, -25, 25),
    "chroma_shadows": ("colorbalancergb", "chroma_shadows", 0, 0.1, -0.6, 0.6),
    "chroma_highlights": ("colorbalancergb", "chroma_highlights", 0, 0.1, -0.6, 0.6),
    # tints are chroma + hue in darktable; two signed axes are easier to fit
    "shadows_tint_a": ("tint", "shadows", 0, 0.04, -0.4, 0.4), "shadows_tint_b": ("tint", "shadows", 0, 0.04, -0.4, 0.4),
    "highlights_tint_a": ("tint", "highlights", 0, 0.02, -0.25, 0.25), "highlights_tint_b": ("tint", "highlights", 0, 0.02, -0.25, 0.25),
    "local_deepest_blacks": ("toneequal", "noise", 0, 0.25, -1.9, 1.9),
    "local_blacks": ("toneequal", "ultra_deep_blacks", 0, 0.25, -1.9, 1.9),
    "local_deep_shadows": ("toneequal", "deep_blacks", 0, 0.25, -1.9, 1.9),
    "local_shadows": ("toneequal", "blacks", 0, 0.25, -1.9, 1.9),
    "local_light_shadows": ("toneequal", "shadows", 0, 0.25, -1.9, 1.9),
    "local_midtones": ("toneequal", "midtones", 0, 0.25, -1.9, 1.9),
    "local_highlights": ("toneequal", "highlights", 0, 0.25, -1.9, 1.9),
    "local_whites": ("toneequal", "whites", 0, 0.25, -1.9, 1.9),
    "local_brightest": ("toneequal", "speculars", 0, 0.25, -1.9, 1.9),
    # set by the detail step
    "detail_coarse": ("contrastntexture", "gain_coarse", 0, 0.2, -0.8, 2),
    "detail_medium": ("contrastntexture", "gain_medium", 0, 0.2, -0.8, 2),
    "detail_fine": ("contrastntexture", "gain_fine", 0, 0.2, -0.8, 2),
    # contrast equalizer brightness curve: 0 is flat, 1 is the top of the graph
    "sharpen_fine": ("atrous", "fine", 0, 0.15, -0.5, 1), "sharpen_medium": ("atrous", "medium", 0, 0.1, -0.5, 0.8),
    "denoise": ("denoiseprofile", "strength", 0, 0.3, 0, 3),
    "capture_sharpening": ("demosaic", "cs_enabled", 0, 1, 0, 1),
}
TONE = [k for k in P if not k.startswith(("detail_", "sharpen_")) and k not in ("denoise", "capture_sharpening")]
# the color equalizer: hue in degrees, saturation and brightness as factors, each of eight colors. Left to the fit: the AI
# neither sees nor changes them.
COLORS = {f"{color}_{what}": ("colorequal", f"{field}_{color}", start, step, low, high)
          for color in ("red", "orange", "yellow", "green", "cyan", "blue", "lavender", "magenta")
          for what, field, start, step, low, high in (("hue", "hue", 0, 4, -25, 25), ("saturation", "sat", 1, 0.08, 0.5, 1.5),
                                                      ("brightness", "bright", 1, 0.08, 0.5, 1.5))}
ADJUSTABLE = tuple(P)
P.update(COLORS)
EVERY = [*TONE, *COLORS]
# only looks.py moves these
P.update({"look_brightness": ("agx", "look_brightness", None, 0.1, 0.3, 3), "look_saturation": ("agx", "look_saturation", None, 0.1, 0, 2),
          "look_shadows": ("colorbalancergb", "shadows_Y", 0, 0.1, -1, 1)})
# Neighboring sliders of the tone equalizer may differ by this much, in EV. A bigger drop cancels the contrast of what it
# falls on: bright leaves turned into flat, cut-out patches.
LOCAL = [k for k in P if k.startswith("local_")]
LOCAL_DROP, LOCAL_RISE = -0.5, 1.5
# The tone equalizer's mask at its default of 1 follows every edge, which flattens details too. Lower is softer.
LOCAL_FEATHERING = 0.1
FIT_SIZE = 420      # pixels, the longer side of the quick renders that sliders are fitted on
FULL_SIZE = 2400    # the same for the renders of the whole DNG that they are corrected against
BLOCKS = 48         # the shorter side of the grid that colors are compared on
AREA_OFF = 1.5   # a ninth of the picture this much lighter or darker (L, 0 to 100) than in the JPG is worth a mask


class Cancelled(Exception):
    pass


class Match:
    def __init__(self, copies, jpg_image, cancelled=lambda: False, progress=lambda s: None):
        """copies is a Copies: the photo at full size, a small copy of it for quick renders, and both with masks."""
        self.copies = copies
        self.photo, self.quick = copies.photo, copies.quick
        self.plain = photo = copies.photo        # stays without masks
        self.layers = []                         # the masked exposures, for xmp_masks.add_exposures
        self.jpg_full = jpg_image
        self.box = (0, 0, *jpg_image.size)       # the part of the JPG that shows what the DNG shows, in its pixels
        self.cancelled = cancelled
        self.progress = progress
        self.geometry = []
        self.slopes = {}                         # how each slider changes the residuals
        self.warnings = []
        self._blob = self._eq = self.sharpness = None
        self.automatic, self.changes = None, 0   # the score before the agent's changes, and how many it made
        f = photo.fields
        if "agx" not in f:
            raise RuntimeError("darktable didn't apply AgX to this file, so it may not be a raw DNG")
        self.start = {k: (float(f[m][fld]) if s is None else float(s)) for k, (m, fld, s, *_) in P.items()}
        self.values = dict(self.start)

    # ---- settings -> darktable stack
    def stack(self, v=None, geometry=True):
        v = v or self.values
        mods = {}
        for k, (m, fld, *_r) in P.items():
            if m in ("tint", "denoiseprofile", "demosaic", "mix", "channelmixerrgb", "atrous"):
                continue
            if m in ("contrastntexture",) and not any(v[d] for d in ("detail_coarse", "detail_medium", "detail_fine")):
                continue
            if m == "colorequal" and all(v[c] == P[c][2] for c in COLORS):
                continue        # it makes a render a third slower
            mods.setdefault(m, {})[fld] = float(v[k])
        for z in ("shadows", "highlights"):
            a, b = v[z + "_tint_a"], v[z + "_tint_b"]
            mods["colorbalancergb"][z + "_C"] = float(min(1, np.hypot(a, b)))
            mods["colorbalancergb"][z + "_H"] = float(np.degrees(np.arctan2(b, a)) % 360)
        mods["toneequal"]["feathering"] = LOCAL_FEATHERING
        out = list(self.geometry) if geometry else []
        if v["capture_sharpening"] >= 0.5:
            out.append({"operation": "demosaic", "params": {"cs_enabled": 1}})
        if v["denoise"] > 0:
            out.append({"operation": "denoiseprofile", "params": {"strength": float(v["denoise"])}})
        if abs(v["sharpen_fine"]) > 0.01 or abs(v["sharpen_medium"]) > 0.01:
            out.append({"operation": "atrous", "blob_hex": self._equalizer(v)})
        out.append({"operation": "channelmixerrgb", "blob_hex": self._calibration(v)})
        return out + [{"operation": m, "params": p} for m, p in mods.items()]

    def _equalizer(self, v):
        """The contrast equalizer's curves are arrays too. Only the luma curve is raised; edges get halo protection."""
        if self._eq is None:
            sc = self.photo.servers[0].tool("module_schema", operation="atrous")
            at = {f["name"]: f["offset"] for f in sc["fields"]}
            if sc["params_size"] != 248 or at["y[0][0]"] - at["x[0][0]"] != 120:
                raise RuntimeError("this darktable version changed the contrast equalizer")
            self._eq = at
        at, blob = self._eq, bytearray(248)
        struct.pack_into("<i", blob, at["octaves"], 6)
        struct.pack_into("<f", blob, at["mix"], 1.0)
        f, m = v["sharpen_fine"], v["sharpen_medium"]
        y = [[0.5, 0.5, 0.5, 0.5 + m * 0.25, 0.5 + (m + f) * 0.25, 0.5 + f * 0.5], [0.5] * 6, [0.5] * 6, [0.0] * 6, [0.0] * 6]
        for c in range(5):
            struct.pack_into("<6f", blob, at["x[0][0]"] + 24 * c, *[k / 5 for k in range(6)])
            struct.pack_into("<6f", blob, at["y[0][0]"] + 24 * c, *[min(1, max(0, q)) for q in y[c]])
        return blob.hex()

    def _calibration(self, v):
        """darktable-mcp can't name array entries, so fill in the mixer inside darktable's own parameter block."""
        if self._blob is None:
            sc = self.photo.servers[0].tool("module_schema", operation="channelmixerrgb")
            now = dict(self.photo.fields["channelmixerrgb"], illuminant="DT_ILLUMINANT_CUSTOM")
            base = bytearray(sc["params_size"])
            for f in sc["fields"]:
                x = now.get(f["name"], f.get("default"))
                if f["type"] == "float":
                    struct.pack_into("<f", base, f["offset"], float(x))
                elif f["type"] == "enum" and isinstance(x, str):
                    struct.pack_into("<i", base, f["offset"], next(e["value"] for e in f["values"] if e["name"] == x))
                else:
                    struct.pack_into("<i", base, f["offset"], int(x))
            at = {f["name"]: f["offset"] for f in sc["fields"]}
            self._blob, self._at = bytes(base), [at["x"], at["y"], at["red[0]"], at["green[0]"], at["blue[0]"]]
        blob = bytearray(self._blob)
        struct.pack_into("<f", blob, self._at[0], v["illuminant_x"])
        struct.pack_into("<f", blob, self._at[1], v["illuminant_y"])
        m = np.eye(3)
        for k, (kind, pos, *_r) in P.items():
            if kind == "mix":
                m[pos] = v[k]
                m[pos[0], pos[0]] -= v[k]
        for row, off in zip(m, self._at[2:]):
            struct.pack_into("<3f", blob, off, *row)
        return blob.hex()

    def target(self, shape):
        """The JPG as it should look in a render of this shape."""
        way = imaging.Image.BOX if self.box[2] - self.box[0] > 2 * shape[1] else imaging.Image.BICUBIC
        return imaging.arr(self.jpg_full.resize((shape[1], shape[0]), way, self.box))

    def whole(self, v):
        """A render of the whole DNG, big enough to judge it by: smaller ones come out up to a pixel off."""
        return self.photo.render(self.stack(v), min(FULL_SIZE, max(self.jpg_full.size)))

    def previews(self, settings):
        """Quick renders at several settings, for what doesn't need the whole DNG."""
        return self.quick.render_many([self.stack(v) for v in settings], FIT_SIZE)

    @staticmethod
    def within(slider, value):
        """value, kept in the slider's range."""
        return float(np.clip(value, *P[slider][4:6]))

    def _check(self):
        if self.cancelled():
            raise Cancelled()

    # ---- framing
    def align(self):
        self.progress("lining up the framing")
        full = self.photo.render([], 760)
        self.before = full
        j = self.jpg_full.copy()
        j.thumbnail((760, 760))
        jpg = imaging.arr(j)
        l, t, r, b, ang, sim = imaging.align(full, jpg)
        geo = []
        lens = {"operation": "lens", "params": {"method": "DT_IOP_LENS_METHOD_EMBEDDED_METADATA"}}
        try:
            corrected = self.photo.render([lens], 760)
            if np.abs(corrected - full).mean() > 1e-3:
                alt = imaging.align(corrected, jpg)
                if alt[5] > sim + 0.01:
                    l, t, r, b, ang, sim = alt
                    geo = [lens]
        except RuntimeError:
            pass  # no usable lens data in this file
        self.similarity = sim
        if abs(ang) >= 0.25:
            for sign in (-1, 1):
                rot = {"operation": "ashift", "params": {"rotation": sign * ang}}
                turned = self.photo.render(geo + [rot], 760)
                alt = imaging.align(turned, jpg)
                if alt[5] > self.similarity and abs(alt[4]) < abs(ang) / 2:
                    l, t, r, b, _, self.similarity = alt
                    geo = geo + [rot]
                    break
        self._frame(geo, l, t, r, b)
        if self.similarity < 0.5:
            self.warnings.append("The DNG and JPG don't line up well. They may be different frames or crops, so check the framing.")
            return
        # the same again from many small pieces of a bigger render, to a fraction of a pixel of the full size
        image = crop = None
        for _ in range(3):
            if crop != self.crop:
                image, crop = self.whole(self.start), self.crop
            off = imaging.offsets(image, self.target(image.shape))
            if not off or max(map(abs, off)) > 0.01:
                break
            left, top, right, bottom = self.crop
            x = lambda u: left + (right - left) * (u + off[0] + off[1] * (u - 0.5))
            y = lambda v: top + (bottom - top) * (v + off[2] + off[3] * (v - 0.5))
            W, H = self.jpg_full.size
            x0, y0, x1, y1 = self.box
            self._frame(geo, x(-x0 / (x1 - x0)), y(-y0 / (y1 - y0)), x((W - x0) / (x1 - x0)), y((H - y0) / (y1 - y0)))

    def _frame(self, geometry, l, t, r, b):
        """Set the framing, the whole JPG being at l, t, r, b in the DNG's frame. Where the JPG reaches past the frame,
        that edge is left out of the comparison, so both show exactly the same area: a shift of a few pixels already
        counts as a color difference along every edge."""
        self.crop = l0, t0, r0, b0 = max(0.0, l), max(0.0, t), min(1.0, r), min(1.0, b)
        W, H = self.jpg_full.size
        self.box = tuple(min(n, max(0.0, x)) for x, n in (((l0 - l) / (r - l) * W, W), ((t0 - t) / (b - t) * H, H),
                                                          ((r0 - l) / (r - l) * W, W), ((b0 - t) / (b - t) * H, H)))
        self.geometry = list(geometry)
        if max(l0, t0, 1 - r0, 1 - b0) > 0.0005:
            self.geometry.append({"operation": "crop", "params": {"cx": l0, "cy": t0, "cw": r0, "ch": b0, "ratio_n": 0, "ratio_d": 0}})

    # ---- tone and colour
    def _features(self, img):
        return imaging.grid_lab(img, *self.grid), imaging.tones(img)

    def _aim(self, v):
        """Render v from the whole DNG and note how the quick render of it differs, so that quick renders can stand in
        for whole ones: fine texture averages out differently in them, which made the full-size photo too dark."""
        img = self.whole(v)
        h, w = img.shape[:2]
        self.grid = (BLOCKS, max(4, round(BLOCKS * h / w))) if w <= h else (max(4, round(BLOCKS * w / h)), BLOCKS)
        self.jpg_big = self.target(img.shape)
        half = lambda p: p[::2, ::2]
        self.want = imaging.grid_lab(self.jpg_big, *self.grid), imaging.tones(half(self.jpg_big))
        colors, tones = self._features(self.quick.render(self.stack(v), FIT_SIZE))
        self.offset = imaging.grid_lab(img, *self.grid) - colors, imaging.tones(half(img)) - tones
        return img

    def _residual(self, img, v):
        colors, tones = self._features(img)
        d = colors + self.offset[0] - self.want[0]
        e = np.sqrt((d ** 2).sum(-1, keepdims=True))
        w = 1 / np.sqrt(1 + (e / 12) ** 2)      # local retouches shouldn't steer the global look
        w = w * (1 + 0.8 * np.clip((self.want[0][..., :1] - 75) / 20, 0, 1))
        # small bright areas vanish in block averages, so compare the brightest and darkest percentiles as well
        q = (tones + self.offset[1] - self.want[1]) * imaging.TONE_WEIGHTS
        steps = np.diff([v[k] for k in LOCAL])
        steep = 1.5 * (np.maximum(LOCAL_DROP - steps, 0) + np.maximum(steps - LOCAL_RISE, 0))
        prior = [0.35 * (v[k] - self.start[k]) / P[k][3] for k in EVERY]
        return np.concatenate([q, steep, (d * w).ravel() / np.sqrt(d[..., 0].size) * 3, np.array(prior) * 0.12])

    def _residuals(self, settings):
        return [self._residual(i, v) for i, v in zip(self.previews(settings), settings)]

    def fit(self, passes=((6, 3, TONE), (6, 1, EVERY), (4, 0, EVERY)), search=True):
        """Set the brightness and color sliders. Each pass (rounds, times, sliders) corrects the quick renders against a
        whole one, and then takes up to that many rounds, measuring what the sliders do up to that many times anew.
        Single colors come last, for what is left once brightness and the overall color fit. search: first find a
        starting exposure."""
        v = dict(self.values)
        if search:
            # a quick exposure search gives the full fit a sensible starting point
            self._aim(v)
            tries = [dict(v, exposure=float(np.clip(v["exposure"] + d, -4, 6))) for d in (-2, -1, 0, 1, 2, 3)]
            v = min(zip(self._residuals(tries), tries), key=lambda t: float((t[0] ** 2).sum()))[1]
        for n, (rounds, times, sliders) in enumerate(passes):
            self._check()
            self.progress(f"matching brightness and color, pass {n + 1} of {len(passes)}")
            self._aim(v)
            v = self._descend(v, rounds, times, sliders)
        self.values.update(v)

    def _measure(self, v, r, sliders):
        """How the residuals r at the settings v change with each slider."""
        sizes = [-P[k][3] * 0.5 if v[k] + P[k][3] * 0.5 > P[k][5] else P[k][3] * 0.5 for k in sliders]
        moved = self._residuals([dict(v, **{k: v[k] + s}) for k, s in zip(sliders, sizes)])
        self.slopes.update({k: (m - r) / (s / P[k][3]) for k, s, m in zip(sliders, sizes, moved)})

    def _descend(self, v, rounds, times, sliders):
        """Least squares over some sliders, from the settings v, on quick renders: up to rounds steps. What the sliders do
        is known from an earlier pass, and measured again when that stops helping, up to times times."""
        r = self._residuals([v])[0]
        cost, lam = float((r ** 2).sum()), 0.3
        self._measure(v, r, [k for k in sliders if k not in self.slopes])
        for _ in range(rounds):
            self._check()
            J = np.stack([self.slopes[k] for k in sliders], 1)
            old = cost
            A, g = J.T @ J, J.T @ r
            lams = [lam * f for f in (0.03, 0.15, 0.6, 3)]
            cands = []
            for l in lams:
                step = -np.linalg.solve(A + l * (np.diag(np.diag(A)) + 1e-3 * np.eye(len(A)) * np.trace(A) / len(A)), g)
                step = np.clip(step, -5, 5)
                cands.append({**v, **{k: float(np.clip(v[k] + s * P[k][3], P[k][4], P[k][5])) for k, s in zip(sliders, step)}})
            rs = self._residuals(cands)
            cs = [float((x ** 2).sum()) for x in rs]
            i = int(np.argmin(cs))
            if cs[i] < cost:
                dv = np.array([(cands[i][k] - v[k]) / P[k][3] for k in sliders])
                miss = (rs[i] - r - J @ dv) / max(float(dv @ dv), 1e-9)
                self.slopes.update({k: J[:, n] + miss * dv[n] for n, k in enumerate(sliders)})  # Broyden: learn from the step
                v, r, cost, lam = cands[i], rs[i], cs[i], lams[i]
            else:
                lam *= 8
            if (old - cost) / old < 0.05:
                if not times:
                    break
                times -= 1
                self._measure(v, r, sliders)
        return v

    # ---- areas
    def mask(self):
        """Lighten and darken the areas that sliders for the whole picture can't match, through soft masks."""
        if self.similarity < 0.5 or any(e["operation"] != "crop" for e in self.geometry):
            return      # another picture; or masks would move with a rotation or lens correction, which areas.Sensor can't tell
        self._check()
        self.progress("masking areas that are too light or too dark")
        v = self.values
        before = self._aim(v)
        tries = [dict(v, exposure=v["exposure"] + e) for e in areas.EXPOSURES]
        light = np.stack([self._features(i)[0][..., 0] for i in self.previews(tries)])
        ev, reacts = areas.needed(light + self.offset[0][..., 0], self.want[0][..., 0])
        try:
            sensor = self.copies.sensor()
            ellipses, sign = areas.choose(ev, reacts, sensor, self.crop, check=self._check)
            if not len(ellipses):
                return
            layers = areas.layers(ellipses, sign, sensor)
            photo, quick = self.copies.with_masks(self.stack(v), layers)
            after = photo.render(self.stack(v), max(before.shape[:2]))
        except (RuntimeError, ValueError, OSError) as e:
            self.copies.log(f"no masks: {e}")
            return
        # a darktable that reads the masks some other way than this one would make the match worse, not better
        old, new = (imaging.difference(i, self.jpg_big)[0]["average"] for i in (before, after))
        if new > old - 0.02:
            self.copies.log(f"no masks: they would change the difference from {old} to {new}")
            return
        self.photo, self.quick, self.layers = photo, quick, layers

    # ---- sharpness and noise, judged on 100% crops
    def detail(self):
        self._check()
        self.progress("matching sharpness and noise")
        base = self.photo.render(self.stack(), 1100)
        t = self.target(base.shape)
        want = imaging.bands(t)
        v = dict(self.values)
        # local contrast: bands 2 and 3 of a medium-size preview
        for _ in range(3):
            have = imaging.bands(self.photo.render(self.stack(v), 1100))
            ratio = np.log(want / have)
            if abs(ratio[1]) < 0.04 and abs(ratio[2]) < 0.04:
                break
            for k, x in (("detail_medium", ratio[1]), ("detail_coarse", ratio[2])):
                v[k] = float(np.clip(v[k] + 0.7 * x, P[k][4], P[k][5]))
        plain = dict(v)
        size = 640
        if min(self.box[2] - self.box[0], self.box[3] - self.box[1]) > size * 1.2:
            v = self._sharpen(v, size)
        t_diff = lambda c: imaging.difference(self.photo.render(self.stack(c), 1100), t)[0]["average"]
        old = imaging.difference(base, t)[0]["average"]
        for c in (v, plain):
            if t_diff(c) <= old + 0.6:
                self.values = c
                self.sharpness = getattr(self, "_sharp", None) if c is v else None
                break

    def _spot(self, v, x, y, size):
        """A 100% crop of the DNG, at the same place as the JPG crop at x, y."""
        x0, y0, x1, y1 = self.box
        l, tp, r, b = self.crop
        fx, fy = (r - l) / (x1 - x0), (b - tp) / (y1 - y0)
        x, y = x - x0, y - y0
        crop = {"operation": "crop", "params": {"cx": l + x * fx, "cy": tp + y * fy, "cw": l + (x + size) * fx,
                                                "ch": tp + (y + size) * fy, "ratio_n": 0, "ratio_d": 0}}
        return self.photo.render([e for e in self.stack(v) if e["operation"] != "crop"] + [crop], size)

    def _sharpen(self, v, size):
        """Raise (or lower) fine contrast until edges are as strong as in the JPG at 100%."""
        busy, calm = self._spots(size)
        J = {p: imaging.arr(self.jpg_full.crop((p[0], p[1], p[0] + size, p[1] + size))) for p in busy + calm}
        want = np.mean([np.log(imaging.edges(J[p])) for p in busy], 0)
        v = dict(v, capture_sharpening=1, denoise=0)

        def solve(v, rounds=5):
            for _ in range(rounds):
                self._check()
                have = np.mean([np.log(imaging.edges(self._spot(v, *p, size))) for p in busy], 0)
                miss = want - have
                if abs(miss[0]) < 0.04 and abs(miss[1]) < 0.05:
                    break
                for k, x, gain in (("sharpen_fine", miss[0], 0.9), ("sharpen_medium", miss[1], 1.0)):
                    v[k] = float(np.clip(v[k] + gain * x, P[k][4], P[k][5]))
            return v
        v = solve(v)
        # sharpening also lifts noise: compare a smooth area, and denoise only if the JPG is cleaner there
        noise_j = np.mean([imaging.grain(J[p]) for p in calm])
        for d in (0.3, 0.6, 1.0):
            if np.mean([imaging.grain(self._spot(v, *p, size)) for p in calm]) <= noise_j * 1.35 + 0.15:
                break
            v = solve(dict(v, denoise=d), 2)
        have = np.mean([np.log(imaging.edges(self._spot(v, *p, size))) for p in busy], 0)
        self._sharp = round(float(np.exp(have - want)[0]) * 100)
        return v

    def _spots(self, size):
        """(busy, calm): the most detailed and the smoothest 100% crops of the JPG, avoiding clipped areas."""
        left, top, right, bottom = int(np.ceil(self.box[0])), int(np.ceil(self.box[1])), int(self.box[2]), int(self.box[3])
        y = np.asarray(self.jpg_full.convert("L"), dtype=np.float32)
        found = []
        for ty in range(top, bottom - size + 1, size // 2):
            for tx in range(left, right - size + 1, size // 2):
                p = y[ty:ty + size, tx:tx + size]
                if 25 < p.mean() < 225:
                    found.append((float(np.abs(np.diff(p[::3], axis=1)).mean()), tx, ty))
        if not found:
            c = [((left + right - size) // 2, (top + bottom - size) // 2)]
            return c, c
        found.sort()
        busy = [found[-1][1:]]
        for _, x, yy in found[::-1]:
            if len(busy) < 3 and all(max(abs(x - a), abs(yy - b)) >= size for a, b in busy):
                busy.append((x, yy))
        return busy, [found[0][1:]]

    def run(self):
        self.align()
        self._check()
        self.fit()
        self.mask()
        self.detail()
        self.fit(((4, 1, EVERY),), search=False)      # masks and sharpening moved the colors a little
        self.auto = dict(self.values)
        self.review()
        # what a stop of exposure does to each area, so that a leftover difference can be told as an exposure to mask in
        step = 0.5 if self.values["exposure"] + 0.5 <= P["exposure"][5] else -0.5
        moved = self.whole(dict(self.values, exposure=self.values["exposure"] + step))
        self.per_stop = (imaging.area_brightness(moved) - imaging.area_brightness(self.image)) / step

    def area_exposure(self):
        """{area: exposure in EV that would bring it to the JPG's brightness}, for the areas that visibly need it."""
        off = imaging.area_brightness(self.jpg_view) - imaging.area_brightness(self.image)
        ev = off / np.maximum(self.per_stop, 1)   # nearly white or black areas hardly react
        return {name: round(float(np.clip(e, -2, 2)), 2) for name, o, e in zip(imaging.AREAS, off, ev) if abs(o) >= AREA_OFF}

    def review(self):
        self.image = self.whole(self.values)
        t = self.target(self.image.shape)
        self.jpg_view = t
        self.score, _ = imaging.difference(self.image, t)
        self.zones = imaging.zones(self.image, t)
        if not hasattr(self, "score_before"):
            b = self.plain.render(self.geometry, max(self.image.shape[:2]))
            self.score_before = imaging.difference(b, self.target(b.shape))[0]
        return self.score
