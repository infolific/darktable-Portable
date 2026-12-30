"""Finds darktable slider settings that make a DNG look like its JPG."""
import struct

import numpy as np

import imaging

# The only darktable modules this process will ever set (darktable.info's standard workflow).
ALLOWED = {"exposure", "channelmixerrgb", "temperature", "agx", "toneequal", "colorbalancergb", "crop",
           "ashift", "demosaic", "contrastntexture", "atrous", "lens", "denoiseprofile"}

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
    "local_blacks": ("toneequal", "ultra_deep_blacks", 0, 0.25, -1.9, 1.9),
    "local_deep_shadows": ("toneequal", "deep_blacks", 0, 0.25, -1.9, 1.9),
    "local_shadows": ("toneequal", "blacks", 0, 0.25, -1.9, 1.9),
    "local_light_shadows": ("toneequal", "shadows", 0, 0.25, -1.9, 1.9),
    "local_midtones": ("toneequal", "midtones", 0, 0.25, -1.9, 1.9),
    "local_highlights": ("toneequal", "highlights", 0, 0.25, -1.9, 1.9),
    "local_whites": ("toneequal", "whites", 0, 0.25, -1.9, 1.9),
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
FIT_SIZE = 360
AREA_OFF = 1.5   # a ninth of the picture this much lighter or darker (L, 0 to 100) than in the JPG is worth a mask


class Cancelled(Exception):
    pass


class Match:
    def __init__(self, photo, jpg_image, cancelled=lambda: False, progress=lambda s: None):
        self.photo = photo
        self.jpg_full = jpg_image
        self.cancelled = cancelled
        self.progress = progress
        self.geometry = []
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
            mods.setdefault(m, {})[fld] = float(v[k])
        for z in ("shadows", "highlights"):
            a, b = v[z + "_tint_a"], v[z + "_tint_b"]
            mods["colorbalancergb"][z + "_C"] = float(min(1, np.hypot(a, b)))
            mods["colorbalancergb"][z + "_H"] = float(np.degrees(np.arctan2(b, a)) % 360)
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
        return imaging.arr(self.jpg_full.resize((shape[1], shape[0]), imaging.Image.BOX if self.jpg_full.width > 2 * shape[1] else imaging.Image.BICUBIC))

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
        l, t, r, b = self._trim_jpg(l, t, r, b)
        if max(l, t, 1 - r, 1 - b) > 0.0005:
            geo.append({"operation": "crop", "params": {"cx": l, "cy": t, "cw": r, "ch": b, "ratio_n": 0, "ratio_d": 0}})
        self.geometry = geo
        self.crop = (l, t, r, b)
        if self.similarity < 0.5:
            self.warnings.append("The DNG and JPG don't line up well. They may be different frames or crops, so check the framing.")

    def _trim_jpg(self, l, t, r, b):
        """The box inside the DNG's frame. Where the JPG reaches past the frame, cut that edge off the JPG, so both show
        exactly the same area: a shift of a few pixels already counts as a color difference along every edge."""
        w, h = r - l, b - t
        box = (max(0.0, l), max(0.0, t), min(1.0, r), min(1.0, b))
        W, H = self.jpg_full.size
        cut = (round((box[0] - l) / w * W), round((box[1] - t) / h * H), round((box[2] - l) / w * W), round((box[3] - t) / h * H))
        if cut != (0, 0, W, H):
            self.jpg_full = self.jpg_full.crop(cut)
        return box

    # ---- tone and colour
    def _residual(self, img, target_lab, v):
        ny, nx = target_lab.shape[:2]
        d = imaging.grid_lab(img, nx, ny) - target_lab
        e = np.sqrt((d ** 2).sum(-1, keepdims=True))
        w = 1 / np.sqrt(1 + (e / 12) ** 2)      # local retouches shouldn't steer the global look
        w = w * (1 + 0.8 * np.clip((target_lab[..., :1] - 75) / 20, 0, 1))
        # small bright areas vanish in block averages, so compare the brightest and darkest percentiles as well
        q = (imaging.tones(img) - self.tones) * imaging.TONE_WEIGHTS
        prior = [0.35 * (v[k] - self.start[k]) / P[k][3] for k in TONE]
        return np.concatenate([q, (d * w).ravel() / np.sqrt(nx * ny) * 3, np.array(prior) * 0.12])

    def fit(self, rounds=7):
        self.progress("matching brightness and color")
        img = self.photo.render(self.stack(), FIT_SIZE)
        h, w = img.shape[:2]
        nx = 40 if w >= h else round(40 * w / h)
        ny = max(4, round(nx * h / w))
        t = self.target((h, w))
        tgt, self.tones = imaging.grid_lab(t, nx, ny), imaging.tones(t)
        # a quick exposure search gives the full fit a sensible starting point
        opts = [dict(self.values, exposure=float(np.clip(self.values["exposure"] + d, -4, 6))) for d in (-2, -1, 0, 1, 2, 3)]
        imgs = self.photo.render_many([self.stack(o) for o in opts], FIT_SIZE)
        costs = [float((self._residual(i, tgt, o) ** 2).sum()) for i, o in zip(imgs, opts)]
        i = int(np.argmin(costs))
        v, r = opts[i], self._residual(imgs[i], tgt, opts[i])
        cost, lam, J, stale = costs[i], 0.3, None, True
        for n in range(rounds):
            self._check()
            self.progress(f"matching brightness and color, round {n + 1} of up to {rounds}")
            fresh = stale
            if stale:
                trial, sgn = [], []
                for k in TONE:
                    s = P[k][3] * 0.5
                    if v[k] + s > P[k][5]:
                        s = -s
                    trial.append(dict(v, **{k: v[k] + s}))
                    sgn.append(s / P[k][3])
                imgs = self.photo.render_many([self.stack(t) for t in trial], FIT_SIZE)
                J = np.stack([(self._residual(i, tgt, t) - r) / s for i, t, s in zip(imgs, trial, sgn)], 1)
            old = cost
            A, g = J.T @ J, J.T @ r
            lams = [lam * f for f in (0.03, 0.15, 0.6, 3)]
            cands = []
            for l in lams:
                step = -np.linalg.solve(A + l * (np.diag(np.diag(A)) + 1e-3 * np.eye(len(A)) * np.trace(A) / len(A)), g)
                step = np.clip(step, -5, 5)
                cands.append({**v, **{k: float(np.clip(v[k] + s * P[k][3], P[k][4], P[k][5])) for k, s in zip(TONE, step)}})
            imgs = self.photo.render_many([self.stack(c) for c in cands], FIT_SIZE)
            rs = [self._residual(i, tgt, c) for i, c in zip(imgs, cands)]
            cs = [float((x ** 2).sum()) for x in rs]
            i = int(np.argmin(cs))
            if cs[i] < cost:
                dv = np.array([(cands[i][k] - v[k]) / P[k][3] for k in TONE])
                J = J + np.outer(rs[i] - r - J @ dv, dv) / max(float(dv @ dv), 1e-9)  # Broyden: reuse the slopes
                v, r, cost, lam = cands[i], rs[i], cs[i], lams[i]
            else:
                lam *= 8
            gain = (old - cost) / old
            if fresh and gain < 0.015:
                break
            stale = gain < 0.08
        self.values.update(v)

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
        W, H = self.jpg_full.size
        size = 640
        if min(W, H) > size * 1.2:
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
        W, H = self.jpg_full.size
        l, tp, r, b = self.crop
        fx, fy = (r - l) / W, (b - tp) / H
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
        W, H = self.jpg_full.size
        y = np.asarray(self.jpg_full.convert("L"), dtype=np.float32)
        found = []
        for ty in range(0, H - size + 1, size // 2):
            for tx in range(0, W - size + 1, size // 2):
                p = y[ty:ty + size, tx:tx + size]
                if 25 < p.mean() < 225:
                    found.append((float(np.abs(np.diff(p[::3], axis=1)).mean()), tx, ty))
        if not found:
            c = [((W - size) // 2, (H - size) // 2)]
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
        self.detail()
        self.auto = dict(self.values)
        self.review()
        # what a stop of exposure does to each area, so that a leftover difference can be told as an exposure to mask in
        step = 0.5 if self.values["exposure"] + 0.5 <= P["exposure"][5] else -0.5
        moved = self.photo.render(self.stack(dict(self.values, exposure=self.values["exposure"] + step)), 1000)
        self.per_stop = (imaging.area_brightness(moved) - imaging.area_brightness(self.image)) / step

    def area_exposure(self):
        """{area: exposure in EV that would bring it to the JPG's brightness}, for the areas that visibly need it."""
        off = imaging.area_brightness(self.jpg_view) - imaging.area_brightness(self.image)
        ev = off / np.maximum(self.per_stop, 1)   # nearly white or black areas hardly react
        return {name: round(float(np.clip(e, -2, 2)), 2) for name, o, e in zip(imaging.AREAS, off, ev) if abs(o) >= AREA_OFF}

    def review(self):
        self.image = self.photo.render(self.stack(), 1000)
        t = self.target(self.image.shape)
        self.jpg_view = t
        self.score, _ = imaging.difference(self.image, t)
        self.zones = imaging.zones(self.image, t)
        if not hasattr(self, "score_before"):
            b = self.photo.render(self.geometry, 1000)
            self.score_before = imaging.difference(b, self.target(b.shape))[0]
        return self.score
