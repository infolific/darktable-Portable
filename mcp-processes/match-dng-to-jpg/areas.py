"""Chooses soft masks: a few ellipses in which an exposure change brings a picture's brightness closer to the JPG's."""
import numpy as np

import imaging

EXPOSURES = np.array([-1.5, -0.9, -0.5, -0.2, 0, 0.2, 0.5, 0.9, 1.5])   # the changes a picture is tried at, in EV
STRENGTH = 1.0      # EV of the two masked exposures; an ellipse's opacity sets how much of it applies
FEATHER = 0.01      # of the shorter side: how far a mask may shift to follow edges in the picture
MOST = 7            # ellipses in one photo
WORTH = 0.025       # an ellipse that lowers what is left by less than this share isn't added
BLUR = 1.0          # blocks; the masks are for areas, not for details
# an ellipse: center x and y, log of the two radii, rotation / 60 degrees, log of the soft border, opacity. The border is
# never narrower than a fifth of the picture's shorter side, or the masks' edges would show.
LOW = np.array([-0.15, -0.15, np.log(0.02), np.log(0.02), -3, np.log(0.2), 0.02])
HIGH = np.array([1.15, 1.15, np.log(1.5), np.log(1.5), 3, np.log(1.0), 1.0])


class Sensor:
    """Where a render's blocks lie on the raw image as the sensor recorded it, which is what darktable's masks refer to.
    left, top, right and bottom are the borders darktable cuts off, orientation is the EXIF one."""

    def __init__(self, width, height, orientation, left, top, right, bottom):
        self.width, self.height, self.orientation = width, height, orientation
        self.borders = left, top, right, bottom
        self.short = min(width, height)

    def blocks(self, nx, ny, crop=(0.0, 0.0, 1.0, 1.0)):
        """(x, y) of each block of an upright picture cropped to crop, as fractions of the raw image."""
        u, v = np.meshgrid((np.arange(nx) + 0.5) / nx, (np.arange(ny) + 0.5) / ny)
        u, v = crop[0] + u * (crop[2] - crop[0]), crop[1] + v * (crop[3] - crop[1])
        x, y = {1: (u, v), 2: (1 - u, v), 3: (1 - u, 1 - v), 4: (u, 1 - v), 5: (v, u), 6: (v, 1 - u), 7: (1 - v, 1 - u),
                8: (1 - v, u)}.get(self.orientation, (u, v))
        left, top, right, bottom = self.borders
        return ((left + x * (self.width - left - right)) / self.width, (top + y * (self.height - top - bottom)) / self.height)

    def ellipse(self, x, y, p):
        """darktable's mask of the ellipse p at the positions x, y: 1 inside, falling to 0 across the border."""
        rx, ry, border = np.exp(p[2]), np.exp(p[3]), np.exp(p[5])
        dx, dy = (x - p[0]) * self.width / self.short, (y - p[1]) * self.height / self.short
        far = np.hypot(dx, dy) + 1e-9
        c, s = np.cos(np.radians(p[4] * 60)), np.sin(np.radians(p[4] * 60))
        a, b = (dx * c + dy * s) / far, (dy * c - dx * s) / far
        edge = lambda q, r: q * r / np.sqrt((r * a) ** 2 + (q * b) ** 2 + 1e-18)
        inner, outer = edge(rx, ry), edge(rx + border, ry + border)
        fall = np.clip((outer ** 2 - far ** 2) / (outer ** 2 - inner ** 2), 0, 1) ** 2
        return np.where(far < inner, 1.0, fall)


def needed(light, target):
    """(EV each block needs to be as bright as target, how much brighter it gets per EV). light: L of the blocks at each of
    EXPOSURES."""
    light = np.maximum.accumulate(light + np.arange(len(EXPOSURES))[:, None, None] * 1e-4, 0)
    ev = np.empty(target.shape)
    for i in np.ndindex(target.shape):
        ev[i] = np.interp(target[i], light[(slice(None), *i)], EXPOSURES)
    mid = len(EXPOSURES) // 2
    return ev, np.maximum((light[mid + 1] - light[mid - 1]) / (EXPOSURES[mid + 1] - EXPOSURES[mid - 1]), 0.5)


def exposure(masks, opacity, sign):
    """EV that ellipses add up to: those that lighten (sign 1) share one exposure, those that darken (-1) the other."""
    total = 0.0
    for s in (1, -1):
        if (sign == s).any():
            share = np.clip(np.tensordot(opacity[sign == s], masks[sign == s], 1), 0, 1)
            total = total + np.log2(1 + share * (2 ** (s * STRENGTH) - 1))
    return total


def _improve(error, p, only, rounds):
    """Least squares (Levenberg-Marquardt) over the ellipses in only. error(p, changed) returns the residuals, changed
    being the one ellipse that differs from the last p, or None. Returns (p, cost)."""
    r = error(p, None)
    cost, damp = float(r @ r), 0.01
    for _ in range(rounds):
        columns = []
        for k in only:
            for i in range(7):
                q = p.copy()
                step = 0.02 if q[k, i] + 0.02 <= HIGH[i] else -0.02
                q[k, i] += step
                columns.append((error(q, k) - r) / step)
        slopes = np.stack(columns, 1)
        a, g = slopes.T @ slopes, slopes.T @ r
        before = cost
        for _ in range(4):
            move = np.linalg.solve(a + damp * np.diag(np.diag(a)) + 1e-9 * np.eye(len(a)), -g).reshape(len(only), 7)
            q = p.copy()
            q[only] = np.clip(p[only] + np.clip(move, -0.3, 0.3), LOW, HIGH)
            s = error(q, None)
            if float(s @ s) < cost:
                p, r, cost, damp = q, s, float(s @ s), damp * 0.2
                break
            damp *= 6
        if before - cost < 0.003 * before:
            break
    return p, cost


def choose(ev, reacts, sensor, crop=(0.0, 0.0, 1.0, 1.0), most=MOST, check=lambda: None):
    """Up to most ellipses that supply ev, the exposure each block needs, as (ellipses, signs), one row each. reacts
    says how strongly each block reacts. check is called now and then, and may raise to stop."""
    ny, nx = ev.shape
    x, y = sensor.blocks(nx, ny, crop)
    ev = np.clip(ev, -1.3, 1.3)
    weight = reacts / np.sqrt(1 + (reacts * ev / 8) ** 2)       # objects of another color shouldn't steer the masks
    ky, kx = imaging.blur_matrix(ny, BLUR), imaging.blur_matrix(nx, BLUR)
    left = lambda now: (ky @ (weight * (now - ev)) @ kx.T).ravel() / np.sqrt(ev.size)
    first = current = float((left(np.zeros_like(ev)) ** 2).sum())
    p, sign = np.zeros((0, 7)), np.zeros(0, int)
    while len(p) < most:
        rest = weight * (ev - (exposure(np.stack([sensor.ellipse(x, y, q) for q in p]), p[:, 6], sign) if len(p) else 0))
        best = None
        for size in (0.05, 0.1, 0.2):
            blurred = imaging.blur(rest, size * nx)
            for s in (1, -1):
                check()
                at = np.unravel_index(np.argmax(s * blurred), blurred.shape)
                new = [x[at], y[at], np.log(size * 1.2), np.log(size * 1.2), 0, np.log(size * 1.5),
                       np.clip(abs(blurred[at]) / weight.mean() * 1.5 / STRENGTH, 0.05, 0.9)]
                trial, signs = np.vstack([p, np.clip(new, LOW, HIGH)]), np.append(sign, s)
                masks = [None]

                def error(q, changed):
                    if changed is None:
                        masks[0] = np.stack([sensor.ellipse(x, y, e) for e in q])
                        return left(exposure(masks[0], q[:, 6], signs))
                    one = masks[0].copy()
                    one[changed] = sensor.ellipse(x, y, q[changed])
                    return left(exposure(one, q[:, 6], signs))
                trial, _ = _improve(error, trial, [len(p)], 12)
                trial, cost = _improve(error, trial, list(range(len(trial))), 8)
                if best is None or cost < best[0]:
                    best = cost, trial, signs
        if best[0] > current * (1 - WORTH) or current - best[0] < 0.01 * first:
            break
        current, p, sign = best
    return p, sign


def layers(ellipses, sign, sensor):
    """The masked exposures for xmp_masks.add_exposures."""
    out = []
    for s, name in ((1, "JPG match lighten"), (-1, "JPG match darken")):
        shapes = [(float(q[0]), float(q[1]), float(np.exp(q[2])), float(np.exp(q[3])), float(q[4] * 60), float(np.exp(q[5])), float(q[6]))
                  for q, z in zip(ellipses, sign) if z == s]
        if shapes:
            out.append((name, s * STRENGTH, shapes, FEATHER * sensor.short))
    return out
