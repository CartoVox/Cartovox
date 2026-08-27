"""
Illustrated atlas rendering — the hand-drawn fantasy map style.

The other renderer draws the world the way a satellite sees it. This one draws
it the way a cartographer would: a painted parchment base, inked coastlines, and
terrain built from individual stamped symbols — mountain peaks along the ridges,
trees where the canopy closes, dunes in the ergs, cones on the volcanoes.

Nothing here invents geography. Every symbol is placed from the simulated
fields: peaks follow the orogenic belts, forests follow canopy density, dunes
follow aridity, volcanoes follow arc and hotspot volcanism. The illustration is
a costume over physics that has already been solved.

Symbols are drawn back-to-front by latitude so the southern ones overlap the
northern ones, which is what gives a stamped map its sense of depth.
"""

import os

import numpy as np
from PIL import Image, ImageDraw

from .biomes import BIOME_NAMES
from .brushes import BrushLibrary
from .plates import WORLD_PLATE_FILENAME, WORLD_UNLABELLED_FILENAME

_LIB_CACHE = {}

# Every plate's label audit, keyed by the file it was written to. The renderer
# already knows how many names it clipped, overlapped or had to drop; parking
# the answer here is what lets verify.py assert on it without re-deriving
# anything or changing render_atlas's return type.
PLATE_AUDITS = {}

LABEL_MODES = {"full", "none"}


def _library(seed, variants):
    """One library per (seed, variants); building the stamps is not free."""
    key = (seed, variants)
    if key not in _LIB_CACHE:
        _LIB_CACHE[key] = BrushLibrary(seed=seed, variants=variants)
    return _LIB_CACHE[key]

# Default supersampling factor; overridden per render from cfg.atlas_supersample.
# Drawn big, then resolved down, which is what gives a stamped edge its
# antialiasing. Cost in both time and memory is quadratic in this.
SS = 3


# ---------------------------------------------------------------------------
# Painted palettes.
#
# The parchment ramp below was the original: everything shifted toward the
# paper, which is pleasant on its own and useless at a distance -- grassland,
# savanna and desert land within a few points of each other in value, so the
# climate the simulation worked out is invisible at thumbnail size.
#
# The atlas ramp is built on a deliberate value ladder instead: desert lightest,
# tropical rainforest darkest, with hue separating the pairs that share a value
# (cold steppe is grey where grassland is ochre; savanna is gold where
# semi-arid is orange). The parchment stays in the paper -- the vignette, the
# tooth, the margin -- rather than in the ground colours.
# ---------------------------------------------------------------------------

PAPER = (232, 219, 190)
INK = (58, 46, 34)

_PARCHMENT_PAINT = {
    "Temperate grassland":        (178, 188, 122),
    "Temperate broadleaf forest": (140, 164, 104),
    "Temperate rainforest":       (104, 140, 100),
    "Boreal forest":              (120, 146, 118),
    "Tropical savanna":           (200, 192, 122),
    "Monsoon forest":             (150, 172, 100),
    "Tropical rainforest":        (116, 154, 92),
    "Mangrove coast":             (126, 150, 112),
    "Subtropical desert":         (226, 204, 150),
    "Semi-arid scrub":            (212, 196, 138),
    "Cold desert":                (206, 192, 162),
    "Cold steppe":                (196, 190, 146),
    "Mediterranean woodland":     (188, 186, 118),
    "Tundra":                     (180, 182, 158),
    "Alpine zone":                (186, 178, 166),
    "Polar desert":               (222, 222, 218),
    "Ice cap":                    (242, 246, 250),
    "Wetland / marsh":            (150, 166, 126),
    "Salt pan":                   (234, 228, 212),
    "Freshwater lake":            (122, 158, 172),
}

_ATLAS_PAINT = {
    # dry ground: light, warm, separated by hue
    "Subtropical desert":         (240, 214, 158),   # value 215, sand
    "Salt pan":                   (238, 234, 220),
    "Cold desert":                (204, 200, 180),   # 199, neutral
    "Semi-arid scrub":            (228, 190, 130),   # 194, orange
    "Cold steppe":                (196, 198, 166),   # 194, grey-green
    "Temperate grassland":        (186, 196, 124),   # 185, ochre-green
    "Tropical savanna":           (212, 174,  92),   # 176, gold
    # cold ground
    "Ice cap":                    (246, 249, 252),
    "Polar desert":               (224, 226, 224),
    "Alpine zone":                (190, 182, 174),
    "Tundra":                     (178, 182, 160),
    # wooded ground: a descending value ramp, coolest at the top of it
    "Mediterranean woodland":     (164, 168,  96),   # 158, olive
    "Wetland / marsh":            (132, 158, 122),   # 146
    "Monsoon forest":             (124, 158,  78),   # 139
    "Temperate broadleaf forest": (108, 142,  80),   # 125
    "Mangrove coast":             ( 96, 132,  96),   # 117
    "Boreal forest":              ( 92, 122, 106),   # 111, cool
    "Temperate rainforest":       ( 74, 116,  86),   # 100
    "Tropical rainforest":        ( 56, 106,  62),   # 86, darkest
    "Freshwater lake":            (104, 148, 172),
}

PALETTES = {
    "atlas": (_ATLAS_PAINT, (176, 182, 132),
              (54, 84, 106), (86, 120, 142), (130, 168, 182)),
    "parchment": (_PARCHMENT_PAINT, (176, 182, 132),
                  (78, 106, 122), (104, 134, 148), (150, 180, 186)),
}

# Module-level defaults, rebound per render by `_use_palette`.
LAND_PAINT = _ATLAS_PAINT
SEA_DEEP, SEA_MID, SEA_SHALLOW = PALETTES["atlas"][2:]
_FALLBACK_PAINT = PALETTES["atlas"][1]


def _use_palette(key):
    """Select the ground ramp for this plate; unknown names fall back to atlas."""
    global LAND_PAINT, SEA_DEEP, SEA_MID, SEA_SHALLOW, _FALLBACK_PAINT
    paint, fallback, deep, mid, shallow = PALETTES.get(key, PALETTES["atlas"])
    LAND_PAINT = paint
    _FALLBACK_PAINT = fallback
    SEA_DEEP, SEA_MID, SEA_SHALLOW = deep, mid, shallow


def _paint_for(name):
    return LAND_PAINT.get(name, _FALLBACK_PAINT)


# ---------------------------------------------------------------------------
# Sampling helper
# ---------------------------------------------------------------------------

def _meander(pts, amplitude, wavelength, phase):
    """
    Put the wander back into a channel that D8 routing straightened.

    Flow can only leave a cell in one of eight directions, so on smooth ground
    a river comes out as a dead-straight run -- and a plate full of parallel
    straight lines reads as a comb, which is the one thing a river never looks
    like. The displacement here is perpendicular to the local direction and its
    amplitude is a fraction of a grid cell, so it stays inside the tolerance the
    simulation actually resolves: this is drawing the same channel, not moving
    it. Phase comes from the river's own identity, so it is deterministic.
    """
    if len(pts) < 4 or amplitude <= 0:
        return pts
    a = np.asarray(pts, float)
    seg = np.hypot(*(a[1:] - a[:-1]).T)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    d = np.gradient(a, axis=0)
    n = np.stack([-d[:, 1], d[:, 0]], axis=-1)
    ln = np.hypot(n[:, 0], n[:, 1])
    n = n / np.maximum(ln, 1e-6)[:, None]
    # Two wavelengths, so the wander is not itself a regular wave.
    off = (np.sin(s / wavelength + phase)
           + 0.45 * np.sin(s / (wavelength * 0.41) + phase * 2.3)) * amplitude
    # Pin the ends: the mouth and the headwater are where the simulation is
    # certain, and a river that leaves its own mouth is a bug, not a meander.
    taper = np.clip(np.minimum(s, s[-1] - s) / max(s[-1] * 0.12, 1e-6), 0, 1)
    out = a + n * (off * taper)[:, None]
    # Pillow's line drawing wants plain tuples, not rows of an array.
    return [(float(x), float(y)) for x, y in out]


def _chaikin(pts, iterations=2):
    """
    Corner-cutting subdivision.

    D8 flow routing can only leave a cell in one of eight directions, so a
    channel comes out as long straight runs meeting at 45-degree kinks. Cutting
    the corners turns that staircase back into something a river would do.
    """
    for _ in range(iterations):
        if len(pts) < 3:
            break
        out = [pts[0]]
        for a, b in zip(pts[:-1], pts[1:]):
            out.append((a[0] * 0.75 + b[0] * 0.25, a[1] * 0.75 + b[1] * 0.25))
            out.append((a[0] * 0.25 + b[0] * 0.75, a[1] * 0.25 + b[1] * 0.75))
        out.append(pts[-1])
        pts = out
    return pts


def _dashed(d, pts, fill, width, dash=16, gap=11):
    """A broken stroke, for sea lanes."""
    if len(pts) < 2:
        return
    pts = _chaikin(pts, 2)
    acc = 0.0
    on = True
    for a, b in zip(pts[:-1], pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        seg = float(np.hypot(dx, dy))
        if seg < 1e-6:
            continue
        t = 0.0
        while t < 1.0:
            left = (dash if on else gap) - acc
            step = left / seg
            t1 = min(1.0, t + step)
            if on:
                x0 = a[0] + dx * t
                y0 = a[1] + dy * t
                x1 = a[0] + dx * t1
                y1 = a[1] + dy * t1
                d.line([(x0, y0), (x1, y1)], fill=fill, width=int(width))
            used = (t1 - t) * seg
            acc += used
            t = t1
            if acc >= (dash if on else gap) - 1e-6:
                acc = 0.0
                on = not on


RIVER_INK = (64, 104, 132, 255)
RIVER_CASE = (38, 62, 82, 165)


def _stroke(d, pts, widths, fill=RIVER_INK, case=RIVER_CASE,
            case_extra=0.0, refine=True):
    """
    Draw a river as overlapping round segments, so it tapers smoothly.

    `case_extra` widens a darker line drawn underneath. A single flat stroke
    reads as a pen scratch at any width; a channel with a casing reads as a
    trough cut into the ground, which is what makes a trunk river look like the
    main stem instead of a thicker tributary.
    """
    if len(pts) < 2:
        return
    n0 = len(pts)
    pts = _chaikin(pts) if refine else list(pts)
    # Resample the widths onto the subdivided polyline.
    if n0 > 1 and len(pts) != n0:
        idx = np.linspace(0, n0 - 1, len(pts))
        widths = list(np.interp(idx, np.arange(n0), widths))

    passes = ((case, case_extra), (fill, 0.0)) if case_extra > 0 else ((fill, 0.0),)
    for colour, extra in passes:
        for i in range(len(pts) - 1):
            w = max(1.0, (widths[i] + widths[i + 1]) * 0.5 + extra)
            d.line([pts[i], pts[i + 1]], fill=colour, width=int(round(w)))
            r = w * 0.5
            x, y = pts[i + 1]
            d.ellipse([x - r, y - r, x + r, y + r], fill=colour)


def _shade(col, f):
    return tuple(int(np.clip(c * f, 0, 255)) for c in col)


# ---------------------------------------------------------------------------
# Painterly helpers
# ---------------------------------------------------------------------------

def _value_noise(rng, shape, scale, octaves=4, gain=0.5):
    """
    Cheap fBm by upsampling white noise at halving scales.

    Octaves are summed at a reduced working size and the sum is enlarged once
    at the end. Enlarging every octave to the full supersampled plate first --
    which is what this used to do -- allocated four buffers the size of the
    sheet to produce one, and on a continent plate that was gigabytes of
    transient for a field whose finest detail is several pixels across anyway.
    """
    H, W = shape
    # Work at a resolution that still resolves the smallest octave.
    finest = float(scale) * (0.5 ** (octaves - 1))
    step = max(1, int(min(finest / 2.0, 8.0)))
    wh, ww_ = max(4, H // step), max(4, W // step)

    total = np.zeros((wh, ww_), np.float32)
    amp, norm, sc = 1.0, 0.0, float(scale) / step
    for _ in range(octaves):
        hh = max(2, int(wh / max(sc, 1)))
        wl = max(2, int(ww_ / max(sc, 1)))
        lay = rng.normal(0, 1, (hh, wl)).astype(np.float32)
        # PIL hands back a read-only view of its own buffer, so the scaling
        # has to go through the accumulate rather than in place on `lay`.
        lay = np.asarray(Image.fromarray(lay, mode="F")
                         .resize((ww_, wh), Image.BICUBIC))
        total += lay * amp
        del lay
        norm += amp
        amp *= gain
        sc *= 0.5
    total /= max(norm, 1e-6)
    if (wh, ww_) == (H, W):
        return total
    return np.asarray(Image.fromarray(total, mode="F")
                      .resize((W, H), Image.BICUBIC), np.float32)


def _brush(rng, shape, scale, angle_deg=38.0):
    """
    Directional streaks, like the drag of a loaded brush.

    Built by generating noise that is stretched along one axis and then rotated,
    which is what separates a painted wash from uniform grain.
    """
    # Built on a reduced square and enlarged once. The rotation needs a canvas
    # 1.5x the long edge to avoid clipping its own corners, so doing it at full
    # supersampled size meant a buffer more than twice the area of the plate --
    # for a texture whose finest feature is `scale` pixels wide.
    H, W = shape
    step = max(1, int(min(scale, 6.0)))
    wh, ww_ = max(8, H // step), max(8, W // step)
    big = int(max(wh, ww_) * 1.5)
    sc = max(1.0, scale / step)
    n = rng.normal(0, 1, (max(2, int(big // (sc * 6))), max(2, int(big // sc)))
                   ).astype(np.float32)
    im = Image.fromarray(n, mode="F").resize((big, big), Image.BICUBIC)
    im = im.rotate(angle_deg, resample=Image.BILINEAR)
    arr = np.asarray(im)[(big - wh) // 2:(big - wh) // 2 + wh,
                         (big - ww_) // 2:(big - ww_) // 2 + ww_]
    del im, n
    arr = (arr - arr.mean()) / (arr.std() + 1e-6)
    if arr.shape != (H, W):
        arr = np.asarray(Image.fromarray(np.ascontiguousarray(arr, np.float32),
                                         mode="F").resize((W, H), Image.BICUBIC),
                         np.float32)
    return arr


def _box(a, k):
    """
    Two passes of a separable box filter, radius `k` cells.

    Written to hold as few full-size temporaries as it can: on a supersampled
    continent plate one array is a couple of hundred megabytes, and the naive
    pad/cumsum/vstack form kept four of them alive at once for every blur in
    the renderer.
    """
    out = np.asarray(a, np.float32)
    win = 2 * k + 1
    for _ in range(2):
        for axis in (0, 1):
            n = out.shape[axis]
            # One scratch buffer with the leading zero row/column built in, so
            # the running sum needs neither a pad nor a stack.
            shape = ((n + 2 * k + 1, out.shape[1]) if axis == 0
                     else (out.shape[0], n + 2 * k + 1))
            c = np.empty(shape, np.float32)
            if axis == 0:
                c[0] = 0.0
                c[1:k + 1] = out[0]
                c[k + 1:k + 1 + n] = out
                c[k + 1 + n:] = out[-1]
            else:
                c[:, 0] = 0.0
                c[:, 1:k + 1] = out[:, :1]
                c[:, k + 1:k + 1 + n] = out
                c[:, k + 1 + n:] = out[:, -1:]
            np.cumsum(c, axis=axis, out=c)
            if axis == 0:
                out = c[win:] - c[:-win]
            else:
                out = c[:, win:] - c[:, :-win]
            out /= win
            del c
    return out


def _soft(a, r, exact=False):
    """
    Box blur on a float array (Pillow's blur rejects mode 'F').

    Wide blurs are computed on a decimated copy and enlarged back. This is not
    a speed trade: a box filter of radius r *is* a low-pass filter, so it has
    already discarded everything finer than r, and evaluating it on a grid many
    times finer than its own kernel carries no information. On a supersampled
    continent plate the widest of these has a radius near a thousand pixels,
    and doing it exactly cost more memory than the rest of the renderer put
    together.

    Pass `exact` where the answer *is* the shape -- the sub-cell smoothing the
    coastline is built from -- rather than a smooth field about to be
    thresholded. A bare radius test cannot tell those apart: the same shoreline
    blur is 6 px on a world sheet and 24 px on a regional one.
    """
    k = max(1, int(round(r)))
    a = np.asarray(a, np.float32)
    if exact or k < 16:
        return _box(a, k)
    h, w = a.shape
    f = int(np.clip(k // 8, 1, 16))
    if f <= 1:
        return _box(a, k)
    hh, ww = max(4, h // f), max(4, w // f)
    # BOX on the way down is an area average, which is the correct prefilter
    # before decimating; BILINEAR there leaves aliasing along the edges that
    # then shows up as a percent-level error against the exact answer.
    small = np.asarray(Image.fromarray(a, mode="F").resize((ww, hh), Image.BOX))
    small = _box(np.ascontiguousarray(small), max(1, int(round(k / f))))
    return np.asarray(Image.fromarray(small, mode="F")
                      .resize((w, h), Image.BILINEAR), np.float32)


# ---------------------------------------------------------------------------
# Symbols
# ---------------------------------------------------------------------------

def _mountain(d, x, y, size, snow, rock=(126, 116, 108), rng=None):
    """A peak: lit left face, shadowed right face, optional snow cap."""
    hgt = size * 1.35
    base = size
    left = (x - base, y)
    right = (x + base, y)
    apex = (x + (rng.random() - 0.5) * size * 0.3 if rng is not None else x, y - hgt)

    d.polygon([left, apex, (x, y)], fill=_shade(rock, 1.18), outline=None)
    d.polygon([(x, y), apex, right], fill=_shade(rock, 0.74), outline=None)
    d.line([left, apex, right], fill=_shade(rock, 0.45), width=max(1, int(size / 7)))

    if snow > 0.02:
        capy = y - hgt * (0.45 + 0.35 * snow)
        t = (capy - y) / (-hgt)
        lx = x - base * (1 - t)
        rx = x + base * (1 - t)
        d.polygon([(lx, capy), apex, (rx, capy),
                   (x + (rx - x) * 0.35, capy + size * 0.22),
                   (x - (x - lx) * 0.45, capy - size * 0.05)],
                  fill=(246, 248, 250))


def _hill(d, x, y, size, col):
    d.pieslice([x - size, y - size, x + size, y + size], 180, 360,
               fill=_shade(col, 0.86), outline=_shade(col, 0.6))


def _conifer(d, x, y, size, col):
    dark = _shade(col, 0.62)
    d.line([(x, y), (x, y - size * 0.35)], fill=_shade(col, 0.45), width=max(1, int(size / 4)))
    for i, f in enumerate((1.0, 0.72, 0.46)):
        top = y - size * (0.55 + 0.55 * i)
        wdt = size * 0.62 * f
        d.polygon([(x - wdt, top + size * 0.42), (x, top - size * 0.15),
                   (x + wdt, top + size * 0.42)], fill=dark if i % 2 else _shade(col, 0.74))


def _broadleaf(d, x, y, size, col):
    d.line([(x, y), (x, y - size * 0.5)], fill=_shade(col, 0.42), width=max(1, int(size / 4)))
    r = size * 0.55
    for dx, dy, f in ((-0.5, -0.55, 0.85), (0.5, -0.55, 0.85), (0, -0.95, 1.0)):
        cx, cy = x + dx * r, y + dy * r * 1.5
        d.ellipse([cx - r * f, cy - r * f, cx + r * f, cy + r * f],
                  fill=_shade(col, 0.7 + 0.2 * f))


def _palm(d, x, y, size, col):
    d.line([(x, y), (x + size * 0.2, y - size * 1.1)], fill=(120, 96, 62),
           width=max(1, int(size / 5)))
    tipx, tipy = x + size * 0.2, y - size * 1.1
    for a in (-2.6, -2.0, -1.1, -0.5, 0.2):
        ex = tipx + np.cos(a) * size * 0.85
        ey = tipy + np.sin(a) * size * 0.6
        d.line([(tipx, tipy), (ex, ey)], fill=_shade(col, 0.65), width=max(1, int(size / 5)))


def _dune(d, x, y, size, col):
    d.arc([x - size, y - size * 0.6, x + size, y + size * 0.6], 190, 350,
          fill=_shade(col, 0.72), width=max(1, int(size / 4)))
    d.arc([x - size * 0.5, y - size * 0.25, x + size * 0.5, y + size * 0.5], 195, 345,
          fill=_shade(col, 0.8), width=max(1, int(size / 5)))


def _marsh(d, x, y, size, col):
    for i in (-1, 0, 1):
        d.line([(x + i * size * 0.4, y), (x + i * size * 0.4, y - size * 0.9)],
               fill=_shade(col, 0.55), width=max(1, int(size / 5)))
    d.line([(x - size, y + size * 0.3), (x + size, y + size * 0.3)],
           fill=(126, 158, 168), width=max(1, int(size / 5)))


def _volcano(d, x, y, size, rng):
    base, hgt = size * 1.15, size * 1.3
    d.polygon([(x - base, y), (x - size * 0.3, y - hgt), (x + size * 0.3, y - hgt),
               (x + base, y)], fill=(72, 62, 60))
    d.polygon([(x - base, y), (x - size * 0.3, y - hgt), (x, y - hgt), (x, y)],
              fill=(96, 84, 80))
    d.ellipse([x - size * 0.34, y - hgt - size * 0.16, x + size * 0.34, y - hgt + size * 0.16],
              fill=(196, 70, 34))
    for _ in range(2):
        sx = x + (rng.random() - 0.5) * size * 0.5
        d.line([(sx, y - hgt), (sx + (rng.random() - 0.5) * size, y)],
               fill=(214, 96, 30), width=max(1, int(size / 6)))


def _ice_floe(d, x, y, size):
    d.ellipse([x - size, y - size * 0.6, x + size, y + size * 0.6], fill=(246, 250, 253),
              outline=(196, 214, 226))



# --- fantasy terrain -------------------------------------------------------

def _mushroom(d, x, y, size, col):
    stalk = _shade(col, 0.55)
    d.line([(x, y), (x, y - size * 0.85)], fill=stalk, width=max(1, int(size / 3)))
    d.pieslice([x - size * 0.8, y - size * 1.45, x + size * 0.8, y - size * 0.35],
               180, 360, fill=col, outline=_shade(col, 0.6))
    for dx in (-0.35, 0.2):
        d.ellipse([x + dx * size - size * 0.13, y - size * 1.15,
                   x + dx * size + size * 0.13, y - size * 0.92],
                  fill=_shade(col, 1.35))


def _deadtree(d, x, y, size, col):
    d.line([(x, y), (x, y - size * 1.1)], fill=col, width=max(1, int(size / 4)))
    for a, l in ((-0.9, 0.6), (0.8, 0.55), (-0.5, 0.4), (0.4, 0.45)):
        ty = y - size * (0.55 + l * 0.5)
        d.line([(x, ty), (x + np.sin(a) * size * l, ty - np.cos(a) * size * l * 0.5)],
               fill=col, width=max(1, int(size / 6)))


def _crystal(d, x, y, size, col):
    for k, (dx, h, w) in enumerate(((0.0, 1.25, 0.30), (-0.42, 0.85, 0.22), (0.40, 0.95, 0.24))):
        bx = x + dx * size
        d.polygon([(bx - w * size, y), (bx, y - h * size), (bx + w * size, y)],
                  fill=_shade(col, 1.0 + 0.18 * (k % 2)))
        d.line([(bx, y - h * size), (bx, y)], fill=_shade(col, 0.72),
               width=max(1, int(size / 7)))


def _lava(d, x, y, size, rng):
    d.ellipse([x - size, y - size * 0.55, x + size, y + size * 0.55], fill=(58, 44, 42))
    for _ in range(3):
        ax = x + (rng.random() - 0.5) * size * 1.5
        ay = y + (rng.random() - 0.5) * size * 0.8
        r = size * (0.16 + rng.random() * 0.24)
        d.ellipse([ax - r, ay - r * 0.6, ax + r, ay + r * 0.6],
                  fill=(226, 108, 34) if rng.random() > 0.4 else (248, 178, 62))


def _floating(d, x, y, size, col):
    """An isle hanging in the air: rock, a hint of green, and its own shadow."""
    d.ellipse([x - size * 1.2, y + size * 0.55, x + size * 1.2, y + size * 1.0],
              fill=(0, 0, 0, 60))
    d.polygon([(x - size, y), (x + size, y), (x + size * 0.35, y + size * 0.75),
               (x - size * 0.25, y + size * 0.6)], fill=(126, 112, 104))
    d.ellipse([x - size, y - size * 0.42, x + size, y + size * 0.34], fill=col)


def _ice_spire(d, x, y, size):
    d.polygon([(x - size * 0.4, y), (x, y - size * 1.35), (x + size * 0.4, y)],
              fill=(228, 242, 250), outline=(176, 202, 220))


def _whirl(d, x, y, size):
    for k in range(3):
        r = size * (1.0 - k * 0.27)
        d.arc([x - r, y - r, x + r, y + r], 20 + k * 110, 320 + k * 110,
              fill=(226, 236, 242), width=max(1, int(size / 7)))


# --- works of people -------------------------------------------------------

def _city(d, x, y, size, tier=2):
    """tier 0 = hamlet, 1 = town, 2 = city, 3 = capital."""
    wall = (86, 70, 58)
    roof = (150, 78, 62)
    if tier <= 0:
        d.rectangle([x - size * 0.35, y - size * 0.45, x + size * 0.35, y],
                    fill=(212, 200, 178), outline=wall)
        d.polygon([(x - size * 0.45, y - size * 0.45), (x, y - size * 0.85),
                   (x + size * 0.45, y - size * 0.45)], fill=roof)
        return
    r = size * (0.62 if tier == 1 else 0.85)
    d.ellipse([x - r, y - r * 0.72, x + r, y + r * 0.5], fill=(214, 202, 180),
              outline=wall, width=max(1, int(size / 6)))
    n = 3 if tier == 1 else 5
    for k in range(n):
        a = np.pi * (0.15 + 0.7 * k / max(n - 1, 1))
        tx = x - np.cos(a) * r * 0.72
        ty = y - np.sin(a) * r * 0.5 - r * 0.2
        d.rectangle([tx - size * 0.13, ty - size * 0.5, tx + size * 0.13, ty],
                    fill=(226, 216, 196), outline=wall)
        d.polygon([(tx - size * 0.2, ty - size * 0.5), (tx, ty - size * 0.85),
                   (tx + size * 0.2, ty - size * 0.5)], fill=roof)
    if tier >= 3:
        # a crown of rays, so the seat of a realm reads at a glance
        for k in range(8):
            a = 2 * np.pi * k / 8
            d.line([(x + np.cos(a) * r * 1.15, y + np.sin(a) * r * 0.8),
                    (x + np.cos(a) * r * 1.5, y + np.sin(a) * r * 1.05)],
                   fill=(196, 152, 60), width=max(1, int(size / 7)))


def _ruin(d, x, y, size):
    col = (176, 168, 150)
    for dx, h in ((-0.5, 0.9), (0.0, 0.55), (0.55, 1.05)):
        d.rectangle([x + dx * size - size * 0.16, y - size * h,
                     x + dx * size + size * 0.16, y], fill=col, outline=(112, 104, 92))


# ---------------------------------------------------------------------------
# Decoration
# ---------------------------------------------------------------------------

def _compass(d, cx, cy, r):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=_shade(INK, 1.6), width=max(2, int(r / 18)))
    d.ellipse([cx - r * 0.76, cy - r * 0.76, cx + r * 0.76, cy + r * 0.76],
              outline=_shade(INK, 2.0), width=max(1, int(r / 26)))
    for k in range(4):
        a = np.pi / 2 * k
        tip = (cx + np.sin(a) * r * 0.92, cy - np.cos(a) * r * 0.92)
        l = (cx + np.sin(a + np.pi / 2) * r * 0.17, cy - np.cos(a + np.pi / 2) * r * 0.17)
        rr = (cx + np.sin(a - np.pi / 2) * r * 0.17, cy - np.cos(a - np.pi / 2) * r * 0.17)
        d.polygon([tip, l, (cx, cy)], fill=_shade(INK, 1.35))
        d.polygon([tip, rr, (cx, cy)], fill=_shade(INK, 0.75))
    for k in range(4):
        a = np.pi / 2 * k + np.pi / 4
        tip = (cx + np.sin(a) * r * 0.55, cy - np.cos(a) * r * 0.55)
        l = (cx + np.sin(a + np.pi / 2) * r * 0.11, cy - np.cos(a + np.pi / 2) * r * 0.11)
        rr = (cx + np.sin(a - np.pi / 2) * r * 0.11, cy - np.cos(a - np.pi / 2) * r * 0.11)
        d.polygon([tip, l, (cx, cy)], fill=_shade(INK, 1.15))
        d.polygon([tip, rr, (cx, cy)], fill=_shade(INK, 0.65))


def _scalebar(d, x, y, px_per_km, width_px, font=None):
    # Choose the largest round distance that fits the allotted width.
    best = 50
    for km in (50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000):
        if km * px_per_km <= width_px:
            best = km
    seg = best / 5.0
    h = max(4, int(width_px * 0.018))
    for i in range(5):
        x0 = x + i * seg * px_per_km
        x1 = x0 + seg * px_per_km
        d.rectangle([x0, y, x1, y + h],
                    fill=_shade(INK, 1.4) if i % 2 else PAPER, outline=_shade(INK, 1.2))
    if font:
        # Baseline-anchored above the bar. Anchored from the top, a 39 px face
        # hung 22 px above a 9 px bar lands squarely on it -- which is what the
        # sheet used to show.
        #
        # The midpoint label is dropped when the bar is too short to hold it.
        # A round distance that fits the allotted width says nothing about
        # whether three numbers fit above it, and on a continent sheet they did
        # not: "500" and "1,000 km" printed on top of each other.
        ty = y - h * 0.7
        bar = best * px_per_km
        end = f"{int(best):,} km"
        mid = f"{int(best / 2):,}"
        try:
            w_zero = d.textlength("0", font=font)
            w_end = d.textlength(end, font=font)
            w_mid = d.textlength(mid, font=font)
        except Exception:
            w_zero = w_end = w_mid = bar
        d.text((x, ty), "0", fill=INK, font=font, anchor="lb")
        d.text((x + bar, ty), end, fill=INK, font=font, anchor="rb")
        gap = bar - w_zero - w_end - w_mid
        if gap > w_mid * 1.4:
            d.text((x + bar * 0.5, ty), mid, fill=INK, font=font, anchor="mb")


_FONT_CACHE = {}
_FACE_CACHE = {}

# Papyrus is the single loudest "amateur fantasy map" tell. A restrained didone
# for display and a workhorse serif for labels is what published plates
# actually use.
#
# Faces are looked for in three places, in order:
#
#   1. assets/fonts/ in the repo -- drop EB Garamond, IM Fell or Cinzel in here
#      and every plate picks them up, on any machine, with no code change.
#   2. the host's own library, which on a Mac has Didot and Baskerville.
#   3. the faces matplotlib installs, which are always present because
#      matplotlib is already a dependency. STIXGeneral is a Times-alike with a
#      real italic, so the plate degrades to something a reader would accept
#      rather than to Pillow's bitmap default.
#
# The last rung is what makes this honest: the atlas never silently loses its
# italics because a machine has no Supplemental folder.
_ASSET_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "assets", "fonts")


def _mpl_font_dir():
    try:
        import matplotlib
        return os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    except Exception:
        return None


_FACE_STACKS = {
    "display": (["EBGaramond-SemiBold.ttf", "Cinzel-Regular.ttf",
                 "IMFellEnglish-Regular.ttf", "EBGaramond-Regular.ttf"],
                ["/System/Library/Fonts/Supplemental/Didot.ttc",
                 "/System/Library/Fonts/Supplemental/Baskerville.ttc",
                 "/System/Library/Fonts/Supplemental/Georgia.ttf"],
                ["STIXGeneral.ttf", "DejaVuSerifDisplay.ttf", "DejaVuSerif.ttf"]),
    "body": (["EBGaramond-Regular.ttf", "IMFellEnglish-Regular.ttf",
              "Cinzel-Regular.ttf"],
             ["/System/Library/Fonts/Supplemental/Georgia.ttf",
              "/System/Library/Fonts/Supplemental/Charter.ttc",
              "/System/Library/Fonts/Supplemental/Baskerville.ttc"],
             ["STIXGeneral.ttf", "DejaVuSerif.ttf"]),
    "italic": (["EBGaramond-Italic.ttf", "IMFellEnglish-Italic.ttf"],
               ["/System/Library/Fonts/Supplemental/Georgia Italic.ttf",
                "/System/Library/Fonts/Supplemental/Baskerville.ttc"],
               ["STIXGeneralItalic.ttf", "DejaVuSerif-Italic.ttf"]),
}


def _face_path(style):
    """First readable file for this style, searched assets -> system -> bundled."""
    if style in _FACE_CACHE:
        return _FACE_CACHE[style]
    from PIL import ImageFont
    assets, system, bundled = _FACE_STACKS.get(style, _FACE_STACKS["body"])
    mpl = _mpl_font_dir()
    candidates = [os.path.join(_ASSET_FONT_DIR, n) for n in assets]
    candidates += system
    if mpl:
        candidates += [os.path.join(mpl, n) for n in bundled]
    for path in candidates:
        try:
            ImageFont.truetype(path, 16)
        except Exception:
            continue
        _FACE_CACHE[style] = path
        return path
    _FACE_CACHE[style] = None
    return None


def _font(size, style="body"):
    from PIL import ImageFont
    key = (int(size), style)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    path = _face_path(style)
    out = None
    if path:
        try:
            out = ImageFont.truetype(path, int(size))
        except Exception:
            out = None
    if out is None:
        try:
            out = ImageFont.load_default(int(size))
        except Exception:
            out = ImageFont.load_default()
    _FONT_CACHE[key] = out
    return out


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------

def _ridge_points(elev, mask, rng, min_sep_px, tiers=(1.0, 0.62, 0.40),
                  broad_px=48):
    """
    Peaks along the crest of a range, not on a lattice.

    A jittered grid over the elevation mask gives a rectangular field of
    identical mountains -- the "wallpaper" problem. A range reads as a range
    because the big peaks follow the ridgeline, smaller ones sit on the
    shoulders, and the valleys are left empty. `ridgeness` is the elevation
    above its own local mean, which is positive exactly on crests; greedy
    selection in descending order with a spacing rule then walks that crest.
    """
    if not mask.any():
        return []
    e = elev.astype(np.float32)
    broad = _soft(e, broad_px)
    ridgeness = (e - broad) * mask

    out = []
    for tier_i, frac in enumerate(tiers):
        thr = np.percentile(ridgeness[mask], [88, 62, 30][min(tier_i, 2)])
        cand = mask & (ridgeness > thr)
        if not cand.any():
            continue
        ys, xs = np.nonzero(cand)
        order = np.argsort(-(ridgeness[ys, xs] + e[ys, xs] * 1e-4))
        ys, xs = ys[order], xs[order]
        sep = min_sep_px * (1.0 if tier_i == 0 else 0.72 if tier_i == 1 else 0.6)
        step = max(1, len(ys) // 40000)
        # Spacing tested against a spatial hash rather than against the last few
        # hundred picks. The linear scan was quadratic in the number of peaks and
        # also *wrong* once a range had more than a few hundred of them, because
        # anything older than the window stopped counting.
        cell = max(1.0, sep)
        gh = int(e.shape[0] / cell) + 2
        gw = int(e.shape[1] / cell) + 2
        occ = {}
        for y, x in zip(ys[::step], xs[::step]):
            gy, gx = int(y / cell), int(x / cell)
            ok = True
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for ty, tx in occ.get((gy + dy, gx + dx), ()):
                        if (y - ty) ** 2 + (x - tx) ** 2 < sep * sep:
                            ok = False
                            break
                    if not ok:
                        break
                if not ok:
                    break
            if ok:
                occ.setdefault((gy, gx), []).append((y, x))
                out.append((int(y), int(x), frac))
    return out


def _poisson(rng, mask, weight, min_sep_px, tries=18):
    """
    Bridson-style blue-noise scatter, restricted to a mask.

    The jittered lattice this replaces is still visibly a lattice at regional
    scale; blue noise has no preferred direction, so a forest looks sown rather
    than planted in rows.
    """
    H, W = mask.shape
    cell = max(1.0, min_sep_px / np.sqrt(2))
    gh, gw = int(H / cell) + 1, int(W / cell) + 1
    grid = -np.ones((gh, gw), np.int32)
    pts = []

    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return np.zeros((0, 2), int)
    n_target = int(min(len(ys) * 0.5, (H * W) / (min_sep_px * min_sep_px) * 1.6))
    if n_target <= 0:
        return np.zeros((0, 2), int)
    pick = rng.choice(len(ys), size=min(len(ys), n_target * 6), replace=False)

    for k in pick:
        y, x = int(ys[k]), int(xs[k])
        if rng.random() > weight[y, x]:
            continue
        gy, gx = int(y / cell), int(x / cell)
        ok = True
        for dy in (-2, -1, 0, 1, 2):
            for dx in (-2, -1, 0, 1, 2):
                ny, nx = gy + dy, gx + dx
                if 0 <= ny < gh and 0 <= nx < gw and grid[ny, nx] >= 0:
                    py, px = pts[grid[ny, nx]]
                    if (y - py) ** 2 + (x - px) ** 2 < min_sep_px * min_sep_px:
                        ok = False
                        break
            if not ok:
                break
        if ok:
            grid[gy, gx] = len(pts)
            pts.append((y, x))
    return np.array(pts, int) if pts else np.zeros((0, 2), int)


def _mask_edge(mask, width=2):
    """Cells on the inside boundary of a mask."""
    m = mask.astype(np.uint8)
    er = np.minimum.reduce([np.roll(m, k, ax) for ax in (0, 1) for k in (-width, width)])
    return mask & (er == 0)


def plate_window(grid, region):
    """The cell window a plate's region crops to, as ``(r0, r1, c0, c1)``.

    Shared with the memory preflight so the announcement made before the atlas
    stage describes the same plates the renderer will actually build.
    """
    if region is None:
        return 0, grid.h, 0, grid.w
    lat_min, lat_max, lon_min, lon_max = region
    r0 = int(np.clip((90 - lat_max) / 180 * grid.h, 0, grid.h - 2))
    r1 = int(np.clip((90 - lat_min) / 180 * grid.h, r0 + 2, grid.h))
    c0 = int(np.clip((lon_min + 180) / 360 * grid.w, 0, grid.w - 2))
    c1 = int(np.clip((lon_max + 180) / 360 * grid.w, c0 + 2, grid.w))
    return r0, r1, c0, c1


def plan_plates(grid, cfg, plates):
    """Preflight every plate at once, for the report shown before the stage.

    The author is told what the atlas will cost and what it will give up
    *before* forty minutes of rendering, rather than after a plate dies.
    """
    planned = []
    for plate in plates:
        r0, r1, c0, c1 = plate_window(grid, plate.get("region"))
        planned.append((plate, _preflight(cfg, plate.get("width_px") or 2600,
                                          r1 - r0, c1 - c0, report=lambda _p: None)))
    return planned


def atlas_memory_report(grid, cfg, plates):
    """What the atlas stage will cost, and what it has already given up.

    Returned as both prose for the live generation log and a record for
    ``world_summary.json``, so the dashboard can show the same numbers after
    the fact that the author watched go past during the run.
    """
    from .plate_memory import machine_memory

    planned = plan_plates(grid, cfg, plates)
    guard_enabled = bool(getattr(cfg, "atlas_memory_guard", True))
    # A fixed-resource build deliberately opts out of machine-dependent plate
    # sizing.  Do not reintroduce host state through the informational report:
    # this path is used by the cross-process reproducibility gate, and a live
    # free-memory reading would make an otherwise identical world_summary.json
    # differ from one process to the next.
    available, total = machine_memory() if guard_enabled else (0, 0)
    peak = max((plan.peak_bytes for _plate, plan in planned), default=0)
    reduced = [(plate, plan) for plate, plan in planned if plan.reduced]

    lines = []
    if not planned:
        return {"plates": [], "lines": lines, "peak_bytes": 0,
                "available_bytes": available, "total_bytes": total,
                "reduced_count": 0}

    headline = (f"atlas memory: the largest of {len(planned)} plates needs about "
                f"{peak / 1e9:.1f} GB")
    if total:
        headline += (f"; this machine has {available / 1e9:.1f} GB free of "
                     f"{total / 1e9:.1f} GB")
    elif not guard_enabled:
        headline += "; adaptive memory guard is disabled"
    else:
        # Saying "unknown" is the honest version of the old behaviour, which
        # silently skipped the check on any platform it could not read.
        headline += "; free memory could not be read on this platform"
    lines.append(headline)
    for plate, plan in reduced:
        lines.append(f"{plate.get('file', 'plate')}: {plan.describe()}")
    if not reduced and total:
        lines.append("every plate fits at its requested size")

    return {
        "plates": [{"file": plate.get("file"), **plan.as_dict()}
                   for plate, plan in planned],
        "lines": lines,
        "peak_bytes": peak,
        "peak_gb": round(peak / 1e9, 2),
        "available_bytes": available,
        "total_bytes": total,
        "reduced_count": len(reduced),
    }


def _preflight(cfg, width_px, nrow, ncol, report=None):
    """Decide what this plate will actually be, before anything is allocated.

    The old guard only *warned*, only knew how to read Unix memory, and warned
    once per (width, factor) pair -- so on Windows it said nothing at all, and
    the run died in the middle of the second continent plate with the world
    already forty-three minutes old. This one measures the machine on every
    supported platform and returns a plate that fits.
    """
    from .plate_memory import memory_budget_bytes, plan_plate

    supersample = max(1, int(getattr(cfg, "atlas_supersample", 3)))
    if not bool(getattr(cfg, "atlas_memory_guard", True)):
        from .plate_memory import PlatePlan, estimate_peak_bytes, plate_height
        peak = estimate_peak_bytes(width_px, nrow, ncol, supersample)
        return PlatePlan(int(width_px), supersample,
                         plate_height(width_px, nrow, ncol), peak,
                         int(width_px), supersample, peak, 0, ())

    plan = plan_plate(
        width_px, nrow, ncol, supersample,
        budget_bytes=memory_budget_bytes(
            float(getattr(cfg, "atlas_memory_headroom", 0.70))),
        max_dimension=int(getattr(cfg, "plate_max_dimension", 12000)),
    )
    if report is not None:
        report(plan)
    elif plan.reduced:
        print(f"    note: {plan.describe()}", flush=True)
    return plan


def render_atlas(grid, cfg, elev, land, hydro, biome_id, canopy, out_path,
                 civ=None, fantasy=None, settle=None, tec=None, names=None,
                 region=None, width_px=2600, title=None, seed=0, mode=None,
                 memory_report=None, label_mode="full", companion_path=None):
    """
    region: (lat_min, lat_max, lon_min, lon_max), or None for the whole world.

    A regional crop is where this style belongs -- stamped symbols need room to
    read, and at whole-planet scale a mountain glyph would be smaller than the
    range it stands for.

    memory_report: called with the PlatePlan once the preflight has run, before
    any supersampled plane is allocated. Returns that plan, so a caller can
    record what was actually drawn.

    label_mode: ``full`` draws the normal names, named legend, and cartouche;
    ``none`` omits every name-bearing overlay while retaining the frame,
    compass, scale, and the same geographic field.

    companion_path: when supplied with ``label_mode="full"``, finalize a
    no-label companion from the same expensive painted/stamped base.  This is
    intentionally a finalization pass, not a second atlas render.
    """
    label_mode = str(label_mode or "full").lower()
    if label_mode not in LABEL_MODES:
        raise ValueError("label_mode must be 'full' or 'none'")
    if companion_path is not None and label_mode != "full":
        raise ValueError("a companion can only be produced beside the full plate")
    # A failed retry must never inherit an audit from an earlier render of the
    # same path in this process.
    PLATE_AUDITS.pop(str(out_path), None)
    if companion_path is not None:
        PLATE_AUDITS.pop(str(companion_path), None)
    from .fantasy import FANTASY_COLOR, FANTASY_INDEX
    rng = np.random.default_rng(seed + 991)
    _use_palette(getattr(cfg, "palette", "atlas"))

    # ---- window -------------------------------------------------------
    r0, r1, c0, c1 = plate_window(grid, region)

    nrow, ncol = r1 - r0, c1 - c0
    # Everything below allocates against W, H and SS, so the preflight has to
    # come first and its answer has to be the one that is used.
    plan = _preflight(cfg, width_px, nrow, ncol, report=memory_report)
    W = plan.width_px
    H = plan.height_px
    SS = plan.supersample
    Wp, Hp = W * SS, H * SS

    def crop(a):
        return a[r0:r1, c0:c1]

    E, L, B, C = crop(elev), crop(land), crop(biome_id), crop(canopy)
    RIV, DRAIN = crop(hydro.is_river), crop(hydro.drainage_km2)
    LAKE, PAN = crop(hydro.lake), crop(hydro.salt_pan)
    from .lake_display import select_lakes_for_display
    displayed_lakes = select_lakes_for_display(
        grid, hydro, names=names,
        profile=getattr(cfg, "lake_display_profile", "balanced"))
    LAKE_DRAW = crop(displayed_lakes.lake)
    PAN_DRAW = crop(displayed_lakes.salt_pan)
    FID = crop(fantasy.id_map) if fantasy is not None else np.zeros_like(B)
    FIN = crop(fantasy.intensity) if fantasy is not None else np.zeros(B.shape, np.float32)
    REALM = crop(settle.realm) if settle is not None else np.full(B.shape, -1, np.int16)

    def up(a, mode=Image.BICUBIC):
        arr = np.asarray(a, dtype=np.float32)
        return np.asarray(Image.fromarray(arr, mode="F").resize((Wp, Hp), mode),
                          dtype=np.float32)

    # ---- painted base -------------------------------------------------
    base = np.zeros((nrow, ncol, 3), np.float32)
    for i, name in enumerate(BIOME_NAMES):
        m = (B == i) & L
        if m.any():
            base[m] = _paint_for(name)

    sea = ~L
    dep = np.clip(-E / 4000.0, 0, 1)
    stops = np.array([0.0, 0.025, 0.13, 1.0])
    cols = np.array([SEA_SHALLOW, SEA_SHALLOW, SEA_MID, SEA_DEEP], dtype=np.float32)
    for k in range(3):
        base[..., k] = np.where(sea, np.interp(dep, stops, cols[:, k]), base[..., k])

    # Magical ground repaints whatever was under it.
    for fid, col in FANTASY_COLOR.items():
        m = FID == fid
        if m.any():
            w = np.clip(FIN[m], 0, 1)[..., None] * 0.88
            base[m] = base[m] * (1 - w) + np.array(col, np.float32) * w

    rgb = np.stack([up(base[..., k]) for k in range(3)], axis=-1)
    # Soften the ground to sub-cell scale.
    #
    # Biomes are a categorical field at one value per grid cell, so however it
    # is interpolated the boundary between two of them is a step a whole cell
    # wide -- and once a plate is four thousand pixels across, the reader sees
    # the simulation's grid: axis-aligned staircases and isolated square
    # patches. A soft transition is not a fudge here, it is the more truthful
    # picture: the model does not know where the treeline is to better than one
    # cell, and a painted map does not have hard biome edges anyway. The
    # coastline is unaffected -- it is inked afterwards from its own distance
    # field, at its own weight.
    if cfg.atlas_ground_softness > 0:
        r = max(1.0, (Wp / max(ncol, 1)) * cfg.atlas_ground_softness)
        for k in range(3):
            rgb[..., k] = _soft(rgb[..., k], r, exact=True)

    Ep = up(E)
    px_per_cell = Wp / ncol

    # The land mask, resolved to something a pen could have drawn.
    #
    # A bilinear upsample of a square grid gives a coastline of 45-degree
    # chamfers -- the shape of the sampling, not the shape of a coast. Bicubic
    # plus a sub-cell blur rounds that off. The crinkle then puts the detail
    # back: the simulation knows where the shore is to about one cell and no
    # better, so within its own tolerance the line may as well behave the way a
    # coast does, which is fractal at every scale. The window keeps the noise on
    # the transition, where the mask is genuinely uncertain, and off the open
    # ocean and the deep interior, where it is not.
    Lf = up(L.astype(np.float32), Image.BICUBIC)
    Lf = _soft(Lf, max(1.0, px_per_cell * 0.28), exact=True)
    if cfg.atlas_coast_detail > 0:
        crink = _value_noise(rng, (Hp, Wp), max(3.0, px_per_cell * 0.85), 4)
        Lf = Lf + crink * cfg.atlas_coast_detail * np.clip(4.0 * Lf * (1 - Lf), 0, 1)
    Lp = Lf > 0.5
    Cp = np.clip(up(C), 0, 1)
    FINp = np.clip(up(FIN), 0, 1)

    # ---- painterly treatment -----------------------------------------
    # Three separate things, because one noise field does not read as paint:
    # broad tonal drift, directional brush drag, and fine paper tooth.
    drift = _value_noise(rng, (Hp, Wp), max(8, Wp / 26), octaves=4)
    tooth = _value_noise(rng, (Hp, Wp), 3.0, octaves=2)
    strokes = _brush(rng, (Hp, Wp), max(3.0, Wp / 900.0))

    land_f = Lp.astype(np.float32)
    # Kept deliberately faint. Brush texture is meant to be felt rather than
    # seen; at full strength the streaks read as weather over the whole sheet
    # and fight every symbol drawn on top of them.
    #
    # Each of these fields is a full supersampled plane -- on a large plate,
    # several hundred megabytes each -- so they are dropped the moment the wash
    # they contribute to has been applied. Holding all of them to the end of
    # the function is most of the renderer's peak.
    rgb *= (1.0 + (0.055 * drift + 0.016 * strokes) * land_f)[..., None]
    del strokes
    rgb *= (1.0 + 0.018 * tooth)[..., None]
    del tooth
    rgb *= (1.0 + 0.035 * drift * (1 - land_f))[..., None]

    # Elevation gradient: highlands warm and pale, lowlands deeper.
    hi = np.clip((Ep - 200.0) / 3200.0, 0, 1) * land_f
    rgb[..., 0] += hi * 26
    rgb[..., 1] += hi * 16
    rgb[..., 2] += hi * 4
    del hi
    low = np.clip((300.0 - Ep) / 600.0, 0, 1) * land_f
    rgb *= (1.0 - 0.06 * low)[..., None]
    del low, land_f

    # Relief shading, soft.
    gy, gx = np.gradient(Ep)
    shade = np.clip(1.0 + (gx - gy) / 420.0, 0.80, 1.22)
    del gy, gx
    rgb *= np.where(Lp, shade, 1.0)[..., None]
    del shade

    # The plate stays a float32 array through the whole raster run below and is
    # only handed to Pillow once, where the first vector drawing happens. Every
    # one of the composites that follow used to build a fresh full-size RGBA
    # layer *and* a fresh full-size result image -- on a supersampled continent
    # sheet that is about a gigabyte of churn per stroke, and there are a dozen
    # of them.

    # ---- coast and sea -------------------------------------------------
    # Everything below is measured off one field: an approximate signed
    # distance to the shoreline, in output pixels, positive on land.
    #
    # The old treatment thresholded the upsampled land mask directly, which
    # made the width of the coastline depend on how many pixels a grid cell
    # happened to cover. A world sheet got a hairline and a regional sheet got
    # a twenty-pixel smear of ink -- the same rule producing two different
    # cartographers. Dividing by the local gradient converts the mask ramp back
    # into a distance, so every line here can be specified in pixels and hold
    # at every scale.
    # Nominal symbol size, in *final* pixels. It has to be derived from the
    # delivered width, not the supersampled one: keyed to Wp, raising
    # atlas_supersample silently made every mountain and town bigger, so the
    # setting changed what was drawn instead of only how cleanly it was drawn.
    # The constant reproduces the long-standing look at the old factor of 2.
    sym = max(7.0, W / 82.5)
    km_per_px = (2 * np.pi * grid.radius_km / grid.w) * ncol / W
    # The drawing language is chosen by scale here rather than further down,
    # because the coast, the rivers and the symbols all need to know it.
    if mode is None:
        mode = ("world" if km_per_px > 12.0
                else "continent" if km_per_px > 4.0 else "region")

    # Near the shore the mask ramp itself carries the distance: dividing by its
    # own gradient converts "how far through the transition am I" back into
    # pixels, and it is accurate to a fraction of a pixel. It is only valid
    # inside that transition, though, which is one cell wide -- beyond it the
    # gradient is zero and the answer is infinite. So the far field comes from a
    # jump-flooded distance transform at cell resolution, scaled up. Two fields,
    # each used where it is right, blended across the seam between them.
    from .labels import depth_inside

    def signed_px(cell_mask, ramp=None):
        """Signed distance to a mask's edge in output pixels, positive inside."""
        cm = np.asarray(cell_mask, bool)
        if not cm.any():
            return None
        far = up(depth_inside(cm, border_is_outside=False)
                 - depth_inside(~cm, border_is_outside=False),
                 Image.BICUBIC) * px_per_cell
        if ramp is None:
            ramp = _soft(up(cm.astype(np.float32), Image.BICUBIC),
                         max(1.0, px_per_cell * 0.28), exact=True)
        lf = ramp
        gy_, gx_ = np.gradient(lf)
        near = (lf - 0.5) / np.maximum(np.hypot(gx_, gy_), 1e-4)
        take = np.clip((px_per_cell * 0.55 - np.abs(near))
                       / (px_per_cell * 0.25), 0, 1)
        # Only trust the near field where the far field agrees we are at an
        # edge; well inside, the mask gradient is zero and its reciprocal is
        # meaningless.
        take *= (np.abs(far) < px_per_cell * 1.2)
        return np.where(np.isfinite(near), near, 0.0) * take + far * (1 - take)

    sd = signed_px(L, ramp=Lf)

    def _band(centre, width, feather=0.9):
        """Antialiased alpha for a stroke centred `centre` px from the shore."""
        t = np.abs(sd - centre)
        return np.clip((width * 0.5 + feather - t) / max(feather, 1e-3), 0, 1)

    # `np.multiply(..., out=)` rather than `rgb *= ...`: an augmented assignment
    # would make `rgb` local to these closures and shadow the canvas.
    def _tint(mask_a, colour):
        """Alpha-blend a flat colour into the canvas, in place."""
        a = np.asarray(mask_a, np.float32) * (colour[3] / 255.0)
        np.clip(a, 0.0, 1.0, out=a)
        a = a[..., None]
        np.multiply(rgb, 1.0 - a, out=rgb)
        np.add(rgb, np.asarray(colour[:3], np.float32) * a, out=rgb)

    def _over(layer):
        """Composite a full-size RGBA layer onto the canvas, in place."""
        a = layer[..., 3:4].astype(np.float32) / 255.0
        np.multiply(rgb, 1.0 - a, out=rgb)
        np.add(rgb, layer[..., :3].astype(np.float32) * a, out=rgb)

    unit_px = SS                       # one final-image pixel, in working px

    # Coastal hachures first, so the inked line lands on top of them. Concentric
    # offshore strokes fading outward are the oldest trick in the engraver's
    # book and the single cheapest thing that makes water read as water.
    for k in range(1, int(cfg.atlas_coast_hachures) + 1):
        off = -unit_px * cfg.atlas_coast_weight_px * (3.6 + 4.4 * k)
        a = _band(off, unit_px * cfg.atlas_coast_weight_px * 0.7,
                  feather=unit_px * 0.7)
        _tint(a * (~Lp), (246, 251, 252, int(96 * (0.55 ** (k - 1)))))

    # The shelf break: one firmer line where the sea floor drops away. It is not
    # decoration -- the shelf is in the elevation field, so this is the map
    # naming a real edge.
    if cfg.atlas_shelf_stroke:
        shelf = np.clip((Ep + 1500.0) / 900.0, 0, 1) * (~Lp)
        edge = np.abs(np.gradient(shelf)[0]) + np.abs(np.gradient(shelf)[1])
        a = np.clip(edge * (unit_px * 2.2), 0, 1) * (Ep < -200.0) * (~Lp)
        _tint(a, (40, 66, 84, 80))

    # Depth contours: three engraved isobaths rather than a stipple.
    if cfg.atlas_depth_contours:
        for depth_m, alpha in ((-2200.0, 38), (-4400.0, 30)):
            f = (Ep - depth_m)
            gyD, gxD = np.gradient(f)
            dist = np.abs(f) / np.maximum(np.hypot(gxD, gyD), 1e-3)
            a = np.clip((unit_px * 0.8 - dist) / max(unit_px * 0.8, 1e-3), 0, 1)
            _tint(a * (~Lp), (236, 246, 250, alpha))

    # Rhumb lines: a faint compass web over open water, the way a portolan
    # carries one. Anchored on the deepest point in frame so the rosette never
    # lands on a continent, and kept below the threshold where it competes with
    # type.
    if cfg.atlas_sea_rhumbs and mode != "region" and not Lp.all():
        deep_idx = int(np.argmax(np.where(~Lp, -Ep, -1e9)))
        ry0, rx0 = divmod(deep_idx, Wp)
        ov = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov, "RGBA")
        reach = float(np.hypot(Wp, Hp))
        for k in range(16):
            ang = 2 * np.pi * k / 16
            od.line([(rx0, ry0),
                     (rx0 + np.cos(ang) * reach, ry0 + np.sin(ang) * reach)],
                    fill=(232, 242, 248, 26 if k % 4 else 40),
                    width=max(1, int(unit_px * 0.8)))
        rr = min(Wp, Hp) * 0.075
        od.ellipse([rx0 - rr, ry0 - rr, rx0 + rr, ry0 + rr],
                   outline=(232, 242, 248, 46), width=max(1, int(unit_px)))
        _over(np.where(Lp[..., None], 0, np.asarray(ov)).astype(np.uint8))
        del ov, od

    # Inner halo: a narrow pale shelf inside the shore, not the wide fog that
    # made the old coast read as soft.
    inner = np.clip((unit_px * 3.2 - sd) / (unit_px * 3.2), 0, 1) * Lp
    _tint(inner ** 1.6, (250, 250, 240, 92))

    # The coastline itself: one crisp dark stroke, drawn last so nothing
    # muddies it.
    coast = _band(0.0, unit_px * cfg.atlas_coast_weight_px, feather=unit_px * 0.6)
    _tint(coast, (*_shade(INK, 0.82), 245))

    # ---- realms: territorial wash and frontier -------------------------
    if settle is not None and (REALM >= 0).any():
        pal = [(158, 62, 54), (66, 92, 138), (108, 84, 140), (146, 106, 44),
               (58, 110, 92), (128, 66, 100), (86, 96, 58), (94, 78, 132),
               (150, 92, 60), (72, 104, 112), (126, 110, 52), (110, 62, 74)]
        # A soft territorial wash plus a broken frontier line. A saturated
        # one-pixel Voronoi edge reads as a political GIS layer dropped on top
        # of a painting; a period map tints the province and breaks the border.
        #
        # Both are taken from one smoothed ownership field per realm rather than
        # from a nearest-neighbour upsample of the realm map. The realm solve
        # runs on a grid coarsened by `road_coarsen`, so that upsample is blocky
        # at four cells -- which showed up as a staircase frontier and a wash
        # made of visible tan rectangles once the plates grew past a few
        # thousand pixels. Smoothing at the scale the solve actually resolves is
        # the honest fix: the border is not known any more precisely than that.
        dash = (_value_noise(rng, (Hp, Wp), max(2.0, Wp / 900.0), 2) > -0.15)
        wid = unit_px * 1.5
        rblur = max(1.0, px_per_cell * max(1, int(cfg.road_coarsen)) * 0.55)
        # A political line laid along a shore is just a second coastline.
        # Frontiers are drawn inland, where they say something the coast does
        # not.
        inland = sd > px_per_cell * 0.7
        land_f2 = Lp.astype(np.float32)
        bimg = np.zeros((Hp, Wp, 4), np.uint8)
        for rid in [int(v) for v in np.unique(REALM) if v >= 0]:
            col = pal[rid % len(pal)]
            v = _soft(up((REALM == rid).astype(np.float32), Image.BICUBIC), rblur)

            # Wash: the smoothed ownership itself is the coverage, so a province
            # fades out at its frontier instead of ending on a square edge.
            _tint(np.clip(v * 1.35 - 0.18, 0, 1) * land_f2, (*col, 40))

            gy_, gx_ = np.gradient(v)
            dist = (v - 0.5) / np.maximum(np.hypot(gx_, gy_), 1e-6)
            del v, gy_, gx_
            a = (np.abs(dist) < wid) & inland & dash
            del dist
            if a.any():
                bimg[a] = (*col, 205)
            del a
        _over(bimg)
        del bimg, dash, inland, land_f2

    # Raster run over: hand the canvas to Pillow for the vector work.
    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).convert("RGBA")
    del rgb, sd
    d = ImageDraw.Draw(img, "RGBA")

    # ---- rivers -------------------------------------------------------
    # Width comes from drainage area, which is the only honest source for it,
    # but the ramp is steeper than it was and it is measured against the plate's
    # own symbol size. The old ramp put a trunk carrying a hundred times the
    # water of a creek at barely twice its width, so every channel on the sheet
    # looked the same and none of them read as the main stem.
    drain_full = hydro.drainage_km2
    gw = grid.w
    # Both in final-image pixels, so a channel keeps its weight from a world
    # sheet to a river valley. A trunk at four or five pixels against a
    # tributary at one is the ratio a published plate uses; wider than that and
    # the drainage reads as flooding rather than as a river.
    thin = max(1.0, unit_px * 0.85)
    fat = unit_px * (4.0 if mode == "world" else 5.4)
    reach_records = getattr(hydro, "river_reaches", None) or getattr(hydro, "rivers", [])
    for riv in reach_records:
        pts, widths = [], []
        mean_q = float(riv.get("mean_discharge_m3s", 0.0))
        trunk = (int(riv.get("stream_order", 1)) >= 4
                 or riv.get("drainage_km2", 0.0) >= cfg.major_river_threshold_km2)

        # No decorative meander here, deliberately. A reach arrives with
        # `geometry_xy` -- a cubic curve through the flow field whose sinuosity
        # the simulation solved from morphology, confinement and
        # `channel_meander_scale`. Adding a second sine on top of a measured
        # one would be inventing curvature over a curve that was earned. That
        # is what `_meander` is for, and why `styles.py` is its only caller:
        # the style sheets still draw the raw D8 `path`, which genuinely is a
        # 45-degree staircase.
        def flush():
            if len(pts) >= 2:
                _stroke(d, pts, widths,
                        case_extra=(unit_px * 1.5 if trunk else 0.0),
                        refine="geometry_xy" not in riv)

        prev_col = None
        if riv.get("geometry_xy") is not None:
            routed_points = [
                (float(point[1]), float(point[0]) % gw, None)
                for point in np.asarray(riv["geometry_xy"], dtype=float)]
        else:
            routed_points = [
                (float(divmod(int(fi), gw)[0]), float(divmod(int(fi), gw)[1]), int(fi))
                for fi in riv["path"]]
        for ryf, rxf, fi in routed_points:
            ry = int(np.clip(np.floor(ryf), 0, grid.h - 1))
            rx = int(np.floor(rxf)) % gw
            # A lake receives a river at its shore and, if it overflows, emits a
            # distinct outlet reach.  Never draw the legacy raster centreline
            # across the standing-water polygon itself.
            if bool(hydro.lake[ry, rx]) or bool(hydro.salt_pan[ry, rx]):
                flush()
                pts, widths = [], []
                prev_col = None
                continue
            if not (r0 <= ry < r1 and c0 <= rx < c1):
                flush()
                pts, widths = [], []
                prev_col = None
                continue
            # Flow routing wraps in longitude, so a channel can leave one edge
            # of the sheet and arrive at the other. Drawn as one polyline that
            # is a straight line across the whole map.
            if prev_col is not None and abs(int(rx) - prev_col) > ncol // 2:
                flush()
                pts, widths = [], []
            prev_col = int(rx)
            if riv.get("geometry_xy") is not None:
                pts.append(((rxf - c0) * px_per_cell, (ryf - r0) * px_per_cell))
                lv = np.log10(max(mean_q, 0.01)) - np.log10(max(
                    float(cfg.river_min_mean_discharge_m3s), 0.01))
            else:
                pts.append(((rx - c0 + 0.5) * px_per_cell,
                            (ry - r0 + 0.5) * px_per_cell))
                lv = np.log10(max(drain_full[ry, rx], 1.0)) - np.log10(
                    max(cfg.river_threshold_km2, 1.0))
            widths.append(float(np.clip(thin + lv * (fat - thin) / 3.1, thin, fat)))
        flush()

    # Distributaries where the simulation found a delta. Only channels are
    # drawn, never new ground: the fan spreads over water that is already
    # there, which is what a delta looks like on a plate and costs the map no
    # invented geography.
    for dl in getattr(hydro, "deltas", []) or []:
        if not (r0 <= dl["row"] < r1 and c0 <= dl["col"] < c1):
            continue
        x0 = (dl["col"] - c0 + 0.5) * px_per_cell
        y0 = (dl["row"] - r0 + 0.5) * px_per_cell
        reach_px = dl["reach_km"] / max(km_per_px, 1e-6) * SS
        base = float(np.arctan2(dl["dy"], dl["dx"]))
        lv = np.log10(max(dl["drainage_km2"], 1.0)) - np.log10(
            max(cfg.river_threshold_km2, 1.0))
        w0 = float(np.clip(thin + lv * (fat - thin) / 3.1, thin, fat))
        for k, spread in enumerate((-0.40, 0.0, 0.40)):
            ang = base + spread
            n = 7
            arm, wid = [], []
            for t in np.linspace(0.0, 1.0, n):
                # Distributaries bow outward as they prograde, which is what
                # separates a delta from a spray of straight lines.
                bow = spread * 0.55 * t * t
                arm.append((x0 + np.cos(ang + bow) * reach_px * t,
                            y0 + np.sin(ang + bow) * reach_px * t))
                wid.append(max(thin * 0.7, w0 * (0.62 - 0.42 * t)
                               * (1.0 - 0.25 * abs(spread) * 2)))
            _stroke(d, arm, wid, fill=(76, 118, 146, 165))

    # Lakes are filled as a resampled mask. Stamping a circle per cell leaves
    # the individual circle edges showing along every shore.
    for m, shallow, deep, rim in (
            (LAKE_DRAW, (132, 174, 192), (58, 104, 134), (44, 74, 92)),
            (PAN_DRAW, (242, 238, 224), (206, 198, 176), (150, 140, 118))):
        if not m.any():
            continue
        # Off the same signed-distance field the coast uses. Thresholding the
        # upsampled cell mask instead gave every lake a staircase shore with
        # 45-degree chamfers -- the shape of the grid, not the shape of a lake.
        lake_ramp = _soft(
            up(m.astype(np.float32), Image.BICUBIC),
            max(1.0, px_per_cell * 0.24), exact=True)
        lake_detail = float(getattr(cfg, "atlas_lake_shore_detail", 0.0))
        if lake_detail > 0.0:
            shore_noise = _value_noise(
                rng, (Hp, Wp), max(3.0, px_per_cell * 0.68), octaves=3)
            uncertainty = np.clip(4.0 * lake_ramp * (1.0 - lake_ramp), 0, 1)
            lake_ramp = lake_ramp + shore_noise * lake_detail * uncertainty
        sdl = signed_px(m, ramp=lake_ramp)
        if sdl is None or not (sdl > 0).any():
            continue
        # Depth from how far inside the shore a pixel is. A flat fill with a
        # hard outline reads as a cut-out pasted over the painting; a body of
        # water wants to darken toward the middle like everything else here.
        prox = np.clip(sdl / max(px_per_cell * 2.2, unit_px * 8.0), 0, 1) ** 0.7
        col = (np.array(shallow, np.float32)[None, None, :] * (1 - prox[..., None])
               + np.array(deep, np.float32)[None, None, :] * prox[..., None])
        col *= (1.0 + 0.05 * drift)[..., None]
        lay = np.zeros((Hp, Wp, 4), np.float32)
        lay[..., :3] = col
        lay[..., 3] = np.clip(sdl / max(unit_px, 1.0) + 0.5, 0, 1) * 255
        rim_w = unit_px * cfg.atlas_coast_weight_px * 0.85
        edge = np.clip((rim_w - np.abs(sdl)) / max(rim_w, 1e-3), 0, 1)
        lay[..., :3] = (lay[..., :3] * (1 - edge[..., None] * 0.85)
                        + np.array(rim, np.float32) * edge[..., None] * 0.85)
        lay[..., 3] = np.maximum(lay[..., 3], edge * 235)
        img = Image.alpha_composite(img, Image.fromarray(
            np.clip(lay, 0, 255).astype(np.uint8)))
    d = ImageDraw.Draw(img, "RGBA")

    # ---- roads --------------------------------------------------------
    if settle is not None:
        # Three weights, because a road network with one weight is a web. The
        # rank comes from what each route joins, which the settlement layer
        # already knows.
        road_weights = {"trunk": (0.20, 0.115), "spur": (0.14, 0.075),
                        "track": (0.09, 0.040)}
        classes = getattr(settle, "road_class", None) or []

        def runs_of(path):
            """
            Split a path into pieces that stay inside the frame *and* do not
            jump the map seam.

            Routes are solved on a grid whose longitude wraps, so a road may
            legitimately leave column 719 and arrive at column 0. Both ends are
            inside a world plate's window, so appending them to one polyline
            drew a dead-straight line from one edge of the sheet to the other,
            across whatever lay between. On a world plate that is a road ruled
            across an ocean.
            """
            out, cur, prev_col = [], [], None
            for ry, rx in path:
                if not (r0 <= ry < r1 and c0 <= rx < c1):
                    if cur:
                        out.append(cur)
                        cur = []
                    prev_col = None
                    continue
                if prev_col is not None and abs(int(rx) - prev_col) > ncol // 2:
                    out.append(cur)
                    cur = []
                cur.append(((rx - c0 + 0.5) * px_per_cell,
                            (ry - r0 + 0.5) * px_per_cell))
                prev_col = int(rx)
            if cur:
                out.append(cur)
            return out
        for ri, road in enumerate(getattr(settle, "roads", [])):
            cls = classes[ri] if ri < len(classes) else "spur"
            if mode == "world" and cls == "track":
                continue                    # a cart track is not a world-sheet fact
            casing_w, fill_w = road_weights.get(cls, road_weights["spur"])
            for pts in runs_of(road):
                if len(pts) <= 2:
                    continue
                pts = _chaikin(pts, 2)
                d.line(pts, fill=(74, 56, 40, 220),
                       width=max(2, int(sym * SS * casing_w)))
                if cls == "track":
                    _dashed(d, pts, (222, 204, 166, 210),
                            max(1, int(sym * SS * fill_w)),
                            dash=max(6, int(sym * SS * 0.22)),
                            gap=max(4, int(sym * SS * 0.16)))
                else:
                    d.line(pts, fill=(226, 208, 170, 235),
                           width=max(2, int(sym * SS * fill_w)))

        # Sea lanes: dashed ochre, the maritime counterpart of the road, and
        # subject to the same seam.
        for lane in getattr(settle, "sea_lanes", []) or []:
            for pts in runs_of(lane):
                if len(pts) <= 2:
                    continue
                _dashed(d, pts, (196, 168, 96, 200),
                        max(2, int(sym * SS * 0.11)),
                        dash=max(10, int(sym * SS * 0.55)),
                        gap=max(7, int(sym * SS * 0.35)))

    # ---- drawing language, chosen by scale ----------------------------
    # One language at every scale is the core problem with a naive atlas: a
    # mountain glyph on a 38,000 km sheet stands for a thousand kilometres of
    # rock, and a city symbol covers a province. Published plates change what
    # they draw as the scale changes, so this does too. `mode` was settled
    # above, where the coastline first needed it.
    stamped = mode in ("continent", "region")

    Bp = np.asarray(Image.fromarray(B.astype(np.int32), mode="I")
                    .resize((Wp, Hp), Image.NEAREST), dtype=np.int32)
    FIDp = np.asarray(Image.fromarray(FID.astype(np.int32), mode="I")
                      .resize((Wp, Hp), Image.NEAREST), dtype=np.int32)
    water_p = np.zeros((Hp, Wp), bool)
    for m in (RIV, LAKE, PAN):
        water_p |= np.asarray(Image.fromarray(m.astype(np.uint8) * 255)
                              .resize((Wp, Hp), Image.NEAREST)) > 127
    free = Lp & ~water_p
    plain = free & (FIDp == 0)
    name_of = {n: i for i, n in enumerate(BIOME_NAMES)}
    ones = np.ones((Hp, Wp), np.float32)

    lib = _library(seed, cfg.brush_variants)
    stamps = []
    unit = sym * SS

    forest_names = ("Boreal forest", "Temperate rainforest",
                    "Temperate broadleaf forest", "Monsoon forest",
                    "Tropical rainforest", "Mangrove coast",
                    "Mediterranean woodland")
    forest_ids = [name_of[k] for k in forest_names if k in name_of]

    # ---- forest as a mass, not a tree per cell ------------------------
    # A hand-drawn forest is a filled shape with a decorated edge. Stamping a
    # crown on every cell of the canopy produces wallpaper.
    if forest_ids:
        fmask = Lp & np.isin(Bp, forest_ids) & (FIDp == 0)
        if fmask.any():
            wash = np.zeros((Hp, Wp, 4), np.float32)
            deep = np.array([46, 74, 48], np.float32)
            # Smoothed by a fraction of a *cell*, not of the sheet. The mask
            # comes from a nearest-neighbour biome grid, so the thing being
            # hidden is the cell grid itself: keyed to plate width instead, the
            # radius fell below one cell as the plates grew and the wash came
            # out with the staircase edges it exists to conceal.
            body = np.clip(_soft(fmask.astype(np.float32),
                                 max(3.0, px_per_cell * 0.85)), 0, 1)
            stipple = np.clip(_value_noise(rng, (Hp, Wp), max(3.0, Wp / 620.0), 3), -1, 1)
            wash[..., :3] = deep
            wash[..., 3] = np.clip(body * (0.30 + 0.20 * Cp) * 255
                                   * (0.75 + 0.35 * stipple), 0, 150)
            img = Image.alpha_composite(img, Image.fromarray(
                np.clip(wash, 0, 255).astype(np.uint8)))
            d = ImageDraw.Draw(img, "RGBA")

    if stamped:
        def add(pts, kind, args, size_of, jitter=0.26):
            for y, x in pts:
                j = 1.0 + (rng.random() - 0.5) * 2.0 * jitter
                stamps.append((int(y), int(x), kind, args,
                               float(size_of(int(y), int(x))) * j,
                               int(rng.integers(0, 999)), bool(rng.random() < 0.5)))

        relief = np.clip((Ep - 850.0) / 2500.0, 0, 1)
        desert_ids = {name_of[k] for k in
                      ("Subtropical desert", "Semi-arid scrub", "Cold desert")
                      if k in name_of}

        # --- mountains walk the ridgeline
        # Continent plates want a line of peaks, not a sausage of identical
        # triangles. Wider spacing and one fewer tier leaves the shoulders empty.
        # Peaks close enough to touch along the crest and well apart across it:
        # a range is read as a chain because its symbols overlap into a ridge,
        # not because there are more of them. Spaced at nearly two symbol
        # widths they came out as a field of separate triangles.
        mrange = plain & (Ep > 780.0)
        crest_sep = unit * (1.35 if mode == "continent" else 0.80)
        crest_tiers = (1.0, 0.56) if mode == "continent" else (1.0, 0.66, 0.44)
        peaks = _ridge_points(Ep, mrange, rng, min_sep_px=crest_sep,
                              tiers=crest_tiers,
                              broad_px=max(8, int(unit * 5)))
        cap = 150 if mode == "continent" else 420
        if len(peaks) > cap:
            peaks = peaks[:cap]
        for y, x, frac in peaks:
            snow_raw = float(np.clip((Ep[y, x] - 2500.0) / 1800.0, 0, 1))
            snow = 0.0 if snow_raw < 0.18 else (0.6 if snow_raw < 0.62 else 1.0)
            warm = bool(Bp[y, x] in desert_ids)
            stamps.append((y, x, "mountain", (snow, warm),
                           unit * (1.25 + 2.4 * relief[y, x]) * frac
                           * (1.0 + (rng.random() - 0.5) * 0.5),
                           int(rng.integers(0, 999)), bool(rng.random() < 0.5)))

        # --- hills as a foothill belt outside the range, not everywhere
        high = Ep > 1150.0
        near_range = _soft(high.astype(np.float32), max(3.0, unit * 2.2)) > 0.06
        foot = plain & ~high & near_range & (Ep > 220.0)
        add(_poisson(rng, foot, ones * 0.55, unit * 1.5), "hill", (),
            lambda y, x: unit * 1.35)

        # --- volcanoes on the actual volcanic field
        if tec is not None:
            from .tectonics import ARC, SUBDUCT
            volc_cell = (np.isin(tec.btype, (ARC, SUBDUCT))
                         | (getattr(tec, "hotspot_mask", None) is not None
                            and tec.hotspot_mask))
            if np.ndim(volc_cell) == 0:
                volc_cell = np.isin(tec.btype, (ARC, SUBDUCT))
            vc = crop(volc_cell)
            vnear = _soft(np.asarray(Image.fromarray((vc * 255).astype(np.uint8))
                                     .resize((Wp, Hp), Image.NEAREST)).astype(np.float32) / 255.0,
                          max(2.0, unit * 1.5)) > 0.05
            vmask = plain & vnear & (Ep > 900.0)
        else:
            vmask = plain & (Ep > 1500.0)
        add(_poisson(rng, vmask, ones * 0.30, unit * 6.0), "volcano", (),
            lambda y, x: unit * 2.6)

        # --- trees: edge row always, interior only at regional scale
        kinds = {
            "Boreal forest": ("conifer", (84, 114, 96), 1.0),
            "Temperate rainforest": ("conifer", (70, 114, 92), 1.0),
            "Temperate broadleaf forest": ("broad", (100, 140, 80), 1.0),
            "Monsoon forest": ("broad", (108, 148, 72), 0.9),
            "Tropical rainforest": ("broad", (76, 126, 70), 1.0),
            "Mangrove coast": ("palm", (90, 126, 88), 0.8),
            "Mediterranean woodland": ("broad", (138, 148, 82), 0.5),
            "Tropical savanna": ("broad", (148, 154, 76), 0.22),
            "Wetland / marsh": ("marsh", (120, 144, 102), 0.8),
            "Tundra": ("conifer", (138, 148, 128), 0.25),
        }
        for bname, (kind, col, mult) in kinds.items():
            bi = name_of.get(bname)
            if bi is None:
                continue
            m = plain & (Bp == bi)
            if not m.any():
                continue
            # The biome grid is speckled at pixel resolution, so the boundary
            # of the raw mask is very nearly the whole mask -- which is how the
            # "decorated edge" treatment turned into a carpet of identical
            # conifers across a continent. Closing the mass first gives the
            # forest a real outline to decorate, and leaves the body to the
            # wash underneath.
            solid = _soft(m.astype(np.float32), max(2.0, unit * 0.55)) > 0.42
            edge = _mask_edge(solid, width=max(2, int(unit * 0.6))) & m
            interior = m & ~edge
            add(_poisson(rng, edge, np.clip(0.40 + Cp * mult * 0.5, 0.08, 0.85),
                         unit * 1.25),
                kind, (col,), lambda y, x: unit * (0.95 + 0.55 * Cp[y, x]))
            if mode == "region":
                # Interior stamps are accents on the wash, not a fill. Dense
                # enough to cover the mass and the forest is wallpaper again --
                # which is the thing the edge-row treatment exists to avoid.
                dens = np.clip(0.02 + Cp * 0.11 * mult, 0.015, 0.10)
                add(_poisson(rng, interior, dens, unit * 3.1),
                    kind, (col,), lambda y, x: unit * (0.9 + 0.5 * Cp[y, x]))

        for bname in ("Subtropical desert", "Semi-arid scrub", "Cold desert"):
            bi = name_of.get(bname)
            if bi is None:
                continue
            # Ergs are patches in the deep desert, not a mound on every arid cell.
            deep = 0.30 if "desert" in bname.lower() else 0.12
            m = plain & (Bp == bi) & (Ep < 900.0)
            # Ergs are fields, not a uniform sprinkle: the sand seas sit in the
            # driest hollows, so the scatter is concentrated by a slow noise
            # field rather than spread evenly over every arid cell. Evenly
            # spread at this size they read as a flock of clouds.
            if m.any():
                erg = _value_noise(rng, (Hp, Wp), max(6.0, Wp / 22.0), 3) > 0.25
                add(_poisson(rng, m & erg, ones * deep, unit * 3.0), "dune", (),
                    lambda y, x: unit * 1.55)

        for bname in ("Ice cap", "Polar desert"):
            bi = name_of.get(bname)
            if bi is None:
                continue
            m = Lp & (Bp == bi) & (FIDp == 0)
            if m.any():
                add(_poisson(rng, m, ones * 0.4, unit * 1.7), "ice_floe", (),
                    lambda y, x: unit * 1.4)

        # --- fantasy stamps
        from .fantasy import FANTASY_INDEX as _FI
        fantasy_syms = [
            ("fungal",     0.75, "mushroom",  ((196, 104, 188),), 1.00),
            ("blightland", 1.05, "deadtree",  ((74, 64, 68),),    1.10),
            ("ashland",    1.30, "deadtree",  ((92, 88, 86),),    1.05),
            ("glasswaste", 0.95, "crystal",   ((206, 214, 236),), 1.05),
            ("feywood",    0.78, "conifer",   ((158, 208, 196),), 1.00),
            ("frostbound", 1.10, "ice_spire", (),                 1.10),
            ("firelands",  1.40, "lava",      (),                 1.60),
            ("skyland",    1.90, "floating",  ((128, 158, 116),), 1.90),
            ("maelstrom",  2.60, "whirl",     (),                 2.60),
            ("sunken",     1.55, "ruin",      (),                 1.40),
        ]
        for key, spacing_mul, kind, args, size_mul in fantasy_syms:
            fid = _FI.get(key)
            if fid is None:
                continue
            m = (FIDp == fid)
            if key not in ("maelstrom", "sunken"):
                m = m & ~water_p
            if not m.any():
                continue
            add(_poisson(rng, m, np.clip(FINp * 1.3, 0.2, 0.9), unit * spacing_mul),
                kind, args, lambda y, x, sm=size_mul: unit * sm)

    # ---- settlements: dots at world scale, buildings closer in --------
    # Four symbols, not one: seat of a realm, city, town, and the two that say
    # something a dot cannot -- a port is where you can land, a fortress is
    # where the road cannot go round. The third tier only exists on the
    # close-in plates; on a world sheet it would be a rash of specks.
    town_marks = []
    if civ is not None:
        rows = [(c, 3) for c in civ.cradles] + [(c, 2) for c in civ.secondary]
        if stamped:
            rows += [(c, 1) for c in getattr(civ, "towns", [])]
        for rec, tier in rows:
            ry, rx = rec["row"], rec["col"]
            if not (r0 <= ry < r1 and c0 <= rx < c1):
                continue
            X = (rx - c0 + 0.5) * px_per_cell
            Y = (ry - r0 + 0.5) * px_per_cell
            town_marks.append((X, Y, tier, rec))
            if stamped:
                kind = "port" if rec.get("port") else "city"
                stamps.append((int(Y), int(X), kind, (tier,),
                               unit * (3.4 if tier >= 3 else 2.6 if tier == 2 else 1.9),
                               int(rng.integers(0, 999)), False))

    if stamped and settle is not None:
        for f in getattr(settle, "forts", []) or []:
            if not (r0 <= f["row"] < r1 and c0 <= f["col"] < c1):
                continue
            stamps.append((int((f["row"] - r0 + 0.5) * px_per_cell),
                           int((f["col"] - c0 + 0.5) * px_per_cell),
                           "fort", (), unit * 2.4,
                           int(rng.integers(0, 999)), False))

    # ---- one sorted paste sweep ---------------------------------------
    stamps.sort(key=lambda t: t[0])
    for y, x, kind, args, size, variant, flip in stamps:
        spr = lib.get(kind, *args, size=size, variant=variant, flip=flip)
        if spr is None:
            continue
        img.paste(spr, (int(x - spr.width * 0.5), int(y - spr.height * 0.86)), spr)

    d = ImageDraw.Draw(img, "RGBA")

    if not stamped:
        # World plate: cities are dots with a ring, the way an atlas marks them.
        for X, Y, tier, rec in town_marks:
            r = SS * (5.0 if tier >= 3 else 3.4)
            d.ellipse([X - r * 1.9, Y - r * 1.9, X + r * 1.9, Y + r * 1.9],
                      fill=(250, 244, 226, 210))
            d.ellipse([X - r, Y - r, X + r, Y + r], fill=(58, 46, 34, 255))
            if tier >= 3:
                d.ellipse([X - r * 2.6, Y - r * 2.6, X + r * 2.6, Y + r * 2.6],
                          outline=(58, 46, 34, 220), width=max(1, int(SS * 1.4)))

    # ---- leylines -----------------------------------------------------
    if fantasy is not None and cfg.draw_leylines and mode == 'region':
        for line in getattr(fantasy, "leylines", []):
            runs, pts, prev_x = [], [], None
            for lat, lon in line:
                x = (lon + 180) / 360 * grid.w
                y = (90 - lat) / 180 * grid.h
                if not (c0 <= x < c1 and r0 <= y < r1):
                    if pts:
                        runs.append(pts)
                        pts = []
                    prev_x = None
                    continue
                if prev_x is not None and abs(x - prev_x) > ncol / 2:
                    runs.append(pts)
                    pts = []
                prev_x = x
                pts.append(((x - c0) * px_per_cell, (y - r0) * px_per_cell))
            if pts:
                runs.append(pts)
            for pts in runs:
                if len(pts) <= 2:
                    continue
                d.line(pts, fill=(150, 120, 210, 90), width=max(2, int(sym * SS * 0.10)))
                d.line(pts, fill=(220, 200, 255, 120), width=max(1, int(sym * SS * 0.035)))

    # ---- downsample ----------------------------------------------------
    # This is the end of the expensive geometry, paint, and stamp pass.  Both
    # world variants are finalized from this one immutable base so asking for
    # the companion does not double the atlas-render cost.
    base_img = img.convert("RGB").resize((W, H), Image.LANCZOS)

    # The named legend determines the shared sheet height.  The unlabelled
    # plate deliberately keeps that same canvas and geographic field so the
    # pair can be overlaid pixel-for-pixel; it simply does not draw the named
    # rows into the apparatus band.
    all_legend_entries = _legend_entries(fantasy, names, FID, grid,
                                         r0, r1, c0, c1)
    legend_rows = _legend_layout(
        all_legend_entries, W, _legend_font(W))[1]
    band = max(int(H * 0.105), int(H * 0.045 + legend_rows * H * 0.034)) \
        if cfg.atlas_margin else 0
    frame_pad = max(6, int(min(W, H + band) * 0.016))

    def finalize(active_label_mode, target_path):
        img = base_img.copy()
        has_names = active_label_mode == "full"

        # ---- labels -----------------------------------------------------
        # Drawn after the downsample so type is crisp rather than resampled,
        # and in descending importance so the big names claim space first.
        if has_names and names is not None:
            audit = _draw_labels(
                img, grid, cfg, names, mode, W, H, ncol, nrow,
                r0, r1, c0, c1, land, elev, hydro, civ, settle,
                fantasy, biome_id, km_per_px, title=title,
                margin=frame_pad * 1.7,
                plate=os.path.basename(str(target_path)))
            audit["label_mode"] = "full"
            PLATE_AUDITS[str(target_path)] = audit
            if audit and (audit.get("dropped_count", 0) or audit["clipped"]
                          or audit["overlaps"] or audit["misplaced"]):
                tag = os.path.basename(str(target_path))
                print(f"    labels {tag}: {audit['placed']} set, "
                      f"{audit.get('dropped_count', len(audit['dropped']))} dropped, "
                      f"{audit['clipped']} clipped, {audit['overlaps']} overlapping, "
                      f"{len(audit['misplaced'])} off their feature",
                      flush=True)
                tally = {
                    label_class: row["dropped"]
                    for label_class, row in audit.get("by_class", {}).items()
                    if row.get("dropped")
                }
                print("      dropped: "
                      + ", ".join(f"{k}x{v}" for k, v in sorted(tally.items())),
                      flush=True)
                major = [k for k, _w in audit["dropped"]
                         if not k.startswith(("city ", "town ", "village ",
                                              "lane "))]
                for key in major[:10]:
                    print(f"        {key}", flush=True)
        else:
            PLATE_AUDITS[str(target_path)] = {
                "schema_version": 1,
                "profile": str(getattr(cfg, "atlas_label_profile", "balanced")),
                "mode": mode,
                "label_mode": "none",
                "offered": 0,
                "placed": 0,
                "dropped_count": 0,
                "by_class": {},
                "dropped": [],
                "clipped": 0,
                "overlaps": 0,
                "misplaced": [],
            }

        # ---- aged paper vignette ---------------------------------------
        arr = np.asarray(img).astype(np.float32)
        yy, xx = np.mgrid[0:H, 0:W]
        rad = np.hypot((xx - W / 2) / (W / 2), (yy - H / 2) / (H / 2))
        vig = np.clip(1.06 - 0.30 * np.clip(rad - 0.55, 0, 2) ** 1.5,
                      0.55, 1.06)
        arr *= vig[..., None]
        arr[..., 0] += 8 * (1 - vig)
        arr[..., 1] += 4 * (1 - vig)
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

        # ---- lay the plate onto a sheet with a margin ------------------
        sheet_height = H
        if band:
            sheet = Image.new("RGB", (W, H + band), (238, 228, 202))
            sheet.paste(img, (0, 0))
            img = sheet
            sheet_height = H + band
        d = ImageDraw.Draw(img, "RGBA")

        # ---- frame, compass, scale, optional named apparatus -----------
        pad = frame_pad
        d.rectangle([0, 0, W - 1, sheet_height - 1],
                    outline=(96, 78, 54), width=pad)
        d.rectangle([pad, pad, W - pad - 1, sheet_height - pad - 1],
                    outline=_shade(INK, 1.5), width=max(1, pad // 5))

        km_per_cell = 2 * np.pi * grid.radius_km / grid.w
        px_per_km = (W / ncol) / km_per_cell
        f = _legend_font(W)
        base_y = (sheet_height - band + int(band * 0.40)
                  if band else sheet_height - pad * 4)
        sx = int(W * 0.255) if band else pad * 3
        if has_names and band and (title or (names or {}).get("world")):
            cap0 = band
            ftm = _font(max(16, int(min(W * 0.024, cap0 * 0.34))), "display")
            head0 = _plate_heading(title, names, mode, civ, r0, r1, c0, c1)
            try:
                tw = d.textlength(head0.upper(), font=ftm)
            except Exception:
                tw = W * 0.20
            sx = max(sx, int(pad * 3 + tw + W * 0.030))
        elif (not has_names and mode == "world" and band
              and (title or (names or {}).get("world"))):
            # Keep the scale in exactly the same place as the named world
            # sheet without invoking the cartouche-heading path.  The hidden
            # string is used only for geometry; no name-bearing pixels are
            # drawn on this variant.
            cap0 = band
            ftm = _font(max(16, int(min(W * 0.024, cap0 * 0.34))), "display")
            head0 = str(title or (names or {}).get("world"))
            try:
                tw = d.textlength(head0.upper(), font=ftm)
            except Exception:
                tw = W * 0.20
            sx = max(sx, int(pad * 3 + tw + W * 0.030))
        _scalebar(d, sx, base_y, px_per_km, W * 0.15, f)
        cr = int(W * 0.040)
        _compass(d, W - pad * 2 - cr - 6, pad * 2 + cr + 6, cr)

        if has_names and fantasy is not None:
            _legend(d, W, sheet_height, pad, f, all_legend_entries, band=band)

        # ---- cartouche -------------------------------------------------
        world_name = (names or {}).get("world") if names else None
        if has_names and (title or world_name):
            cap = band if band else int(sheet_height * 0.10)
            ft = _font(max(16, int(min(W * 0.024, cap * 0.34))), "display")
            fs = _font(max(10, int(min(W * 0.0105, cap * 0.15))), "italic")
            head = _plate_heading(title, names, mode, civ, r0, r1, c0, c1)
            sub = {"world": "the known world",
                   "continent": "a continent of " + str(world_name),
                   "region": "a region of " + str(world_name)}.get(mode, "")
            if head == world_name:
                sub = "the known world" if mode == "world" else ""
            tx = pad * 3
            ty = ((sheet_height - band + int(band * 0.30))
                  if band else pad * 3)
            d.text((tx, ty), head.upper(), font=ft, anchor="lm", fill=INK)
            if sub:
                d.text((tx, ty + int(cap * 0.26)), sub, font=fs,
                       anchor="lm", fill=(96, 78, 56))

        img.save(target_path)
        return img

    result = finalize(label_mode, out_path)
    if companion_path is not None:
        finalize("none", companion_path)
    return result


def _plate_heading(title, names, mode, civ, r0, r1, c0, c1):
    """
    A regional plate is titled for the country it shows, not for the planet:
    "a region of X" under the heading "X" says nothing.
    """
    if title:
        return title
    world_name = (names or {}).get("world") if names else None
    if mode == "world" or civ is None or not names:
        return world_name or "the world"
    best = None
    for i, c in enumerate(civ.cradles, 1):
        if not (r0 <= c["row"] < r1 and c0 <= c["col"] < c1):
            continue
        dy = c["row"] - (r0 + r1) / 2
        dx = c["col"] - (c0 + c1) / 2
        dd = dy * dy + dx * dx
        if best is None or dd < best[0]:
            best = (dd, names.get("realms", {}).get(f"C{i}"))
    return (best[1] if best else None) or world_name or "the world"


def _draw_labels(img, grid, cfg, names, mode, W, H, ncol, nrow,
                 r0, r1, c0, c1, land, elev, hydro, civ, settle, fantasy,
                 biome_id, km_per_px, title=None, margin=0.0, plate=""):
    """
    Set every name on the plate, strongest first.

    The order is the hierarchy: ocean, continent, realm, range, river, city,
    place of power. Whatever is placed first owns its ground, so when the sheet
    runs out of room it is always the least important name that goes. Returns
    the placer's audit so the caller can print what it dropped.
    """
    from .labels import (LabelBudgetLedger, LabelPlacer, dilate,
                         interior_points, label_budget_contract, spine)

    ppc = W / ncol                      # output pixels per grid cell

    def xy(row, col):
        return ((col - c0 + 0.5) * ppc, (row - r0 + 0.5) * ppc)

    def inside(row, col):
        return r0 <= row < r1 and c0 <= col < c1

    def crop(a):
        return a[r0:r1, c0:c1]

    LANDC = crop(land)
    # Water as the reader sees it: sea, lake and salt pan. Rivers are left out
    # on purpose — a city on a river is still on land, and counting them would
    # starve every river town of a label.
    WET = (~LANDC) | crop(hydro.lake) | crop(hydro.salt_pan)

    lp = LabelPlacer(img, margin=margin, water=WET, ppc=ppc)
    budget = label_budget_contract(
        mode,
        getattr(cfg, "atlas_label_profile", "balanced"),
        width_px=W,
        height_px=H,
        margin_px=margin,
        km_per_px=km_per_px,
        village_density=getattr(cfg, "atlas_village_label_density", 0.55),
    )
    ledger = LabelBudgetLedger(budget)

    def set_label(label_class, key, draw):
        """Apply the editorial budget before asking the geometric placer."""
        if not ledger.offer(label_class):
            return False
        drops_before = len(lp.dropped)
        placed = bool(draw())
        ledger.record(label_class, placed)
        if not placed and len(lp.dropped) == drops_before:
            lp._drop(key, "no valid placement at this plate scale")
        return placed

    # Four sizes and three treatments, applied consistently: water always
    # italic, political always tracked caps, physical always small caps. That
    # consistency is what lets a reader rank a name without reading it.
    base = max(11, int(W * 0.0115))

    def F(mul, style="body"):
        return _font(max(8, int(base * mul)), style)

    # Each ladder is (face, tracking, small-caps face) tried in order: a name
    # that will not fit at full measure is set tighter, then smaller, before it
    # is given up on.
    L_CONT = [(F(2.6, "display"), 2, None), (F(2.6, "display"), 1, None),
              (F(2.0, "display"), 1, None), (F(1.6, "display"), 1, None)]
    L_REALM = [(F(1.5, "display"), 2, None), (F(1.5, "display"), 1, None),
               (F(1.15, "display"), 1, None)]
    L_SEA = [(F(2.0, "italic"), 2, None), (F(2.0, "italic"), 1, None),
             (F(1.5, "italic"), 1, None)]
    L_BAY = [(F(1.05, "italic"), 1, None), (F(0.88, "italic"), 0, None)]
    L_RANGE = [(F(1.18, "display"), 1, F(0.90, "display")),
               (F(1.18, "display"), 0, F(0.90, "display")),
               (F(0.95, "display"), 0, F(0.74, "display")),
               (F(0.78, "display"), 0, F(0.60, "display"))]
    L_RIVER = [(F(0.98, "italic"), 0, None), (F(0.82, "italic"), 0, None),
               (F(0.68, "italic"), 0, None)]
    L_POWER = [(F(1.05, "italic"), 1, None), (F(0.86, "italic"), 0, None)]
    L_LANE = [(F(0.82, "italic"), 0, None), (F(0.68, "italic"), 0, None)]
    F_CITY = F(1.28, "body")
    F_TOWN = F(1.0, "body")
    F_VILLAGE = F(0.82, "body")

    INK_LAND = (52, 40, 28)
    INK_WATER = (30, 66, 94)
    HALO_WATER = (228, 240, 246)

    def sub_mask(cells):
        m = np.zeros((nrow, ncol), bool)
        cells = np.asarray(cells)
        sel = ((cells[:, 0] >= r0) & (cells[:, 0] < r1)
               & (cells[:, 1] >= c0) & (cells[:, 1] < c1))
        if sel.any():
            m[cells[sel, 0] - r0, cells[sel, 1] - c0] = True
        return m

    # --- 1. open water -------------------------------------------------
    # An ocean name may sit over an island in its own basin, but never over the
    # continent beyond it, so the subject mask is the basin itself.
    if mode in ("world", "continent"):
        for site in names.get("ocean_sites", []):
            if not inside(site["row"], site["col"]):
                continue
            key = "ocean " + site["name"]
            set_label("water", key, lambda site=site, key=key: lp.area(
                [xy(site["row"], site["col"])], site["name"], L_SEA,
                fill=(234, 242, 248), halo=(36, 60, 80), halo_w=3,
                pad=12, want="water", wet_max=0.10, key=key))

    for site in (names.get("water_sites", []) if names else []):
        if not inside(site["row"], site["col"]):
            continue
        if mode == "world" and site.get("area_km2", 0.0) < 1.0e6:
            continue
        key = "water " + site["name"]
        set_label("water", key, lambda site=site, key=key: lp.area(
            [xy(site["row"], site["col"])], site["name"], L_BAY,
            fill=INK_WATER, halo=HALO_WATER, halo_w=2, pad=6,
            want="water", wet_max=0.25, key=key))

    # Lakes. A named lake is the difference between a landmark and a blue
    # smudge; on the world sheet only the ones large enough to read, the same
    # rule the enclosed seas follow.
    for site in (names.get("lake_sites", []) if names else []):
        if not inside(site["row"], site["col"]):
            continue
        if mode == "world" and site.get("area_km2", 0.0) < 1.2e5:
            continue
        # A lake name is nearly always wider than its lake, so demanding that
        # the type sit *inside* the water drops almost all of them -- fifteen of
        # sixteen on one continent sheet. Atlases do not do that either: "Lake
        # Geneva" runs out over the shore. The name only has to touch its own
        # water, which is what makes it that lake's name and not the next one's.
        key = "lake " + site["name"]
        set_label("water", key, lambda site=site, key=key: lp.area(
            [xy(site["row"], site["col"])], site["name"], L_BAY,
            fill=INK_WATER, halo=HALO_WATER, halo_w=2, pad=5,
            want="water", wet_max=0.82, key=key))

    # --- 2. continents -------------------------------------------------
    if mode in ("world", "continent"):
        from .analysis import label_components
        _, comps = label_components(grid, land, min_area_km2=2.0e6)
        for i, c in enumerate(comps[:8], 1):
            nm = names.get("continents", {}).get(f"L{i}")
            if not nm:
                continue
            # A continent plate names itself, not the neighbours that leaked
            # into the frame.
            if mode == "continent" and title and nm.lower() != str(title).lower():
                continue
            m = sub_mask(c["cells"])
            if m.sum() < 20:
                continue
            cands = [xy(y + r0, x + c0) for y, x, _ in interior_points(m, n=3)]
            if cands:
                key = "continent " + nm
                subject = dilate(m, 2)
                set_label("continent", key,
                          lambda cands=cands, nm=nm, key=key,
                          subject=subject: lp.area(
                              cands, nm, L_CONT, fill=(56, 42, 28),
                              halo=(246, 238, 216), halo_w=4, pad=12,
                              on=subject, on_min=0.80, key=key))

    # --- 3. realms -----------------------------------------------------
    realm_limit = budget["limits"]["realm"]
    if (settle is not None and getattr(settle, "realm", None) is not None
            and realm_limit):
        realm = crop(settle.realm)
        for i, _c in enumerate(civ.cradles if civ else []):
            nm = names.get("realms", {}).get(f"C{i+1}")
            if not nm:
                continue
            m = (realm == i) & LANDC
            if m.sum() < 80:
                continue
            cands = [xy(y + r0, x + c0) for y, x, _ in interior_points(m, n=3)]
            if cands:
                key = "realm " + nm
                subject = dilate(m, 1)
                set_label("realm", key,
                          lambda cands=cands, nm=nm, key=key,
                          subject=subject: lp.area(
                              cands, nm, L_REALM, fill=(94, 70, 48),
                              halo=(248, 242, 224), halo_w=3, pad=9,
                              on=subject, on_min=0.80, key=key))

    # --- 4. mountain ranges: small caps along the crest ----------------
    rng_names = names.get("ranges", {})
    if rng_names:
        from .analysis import label_components
        _, rcomps = label_components(grid, land & (elev > 1800.0),
                                     min_area_km2=25000.0)
        rcomps = rcomps[:40]
        # Every visible named range is audited. The profile budget, rather than
        # an unrelated hard-coded cap, decides how many reach the placer.
        for i, c in enumerate(rcomps, 1):
            nm = rng_names.get(f"M{i}")
            if not nm:
                continue
            m = sub_mask(c["cells"])
            if m.sum() < 30:
                continue
            # The name may overhang the crest onto the range's own foothills,
            # but it must not wander out to sea or across a neighbour. The
            # allowance is measured in type heights, not cells, so it holds at
            # every plate scale.
            near = dilate(m, max(2, int(round(base * 1.1 / ppc)))) & LANDC
            cells = np.argwhere(m)
            line = [xy(y + r0, x + c0) for y, x in spine(cells)]
            key = "range " + nm

            def draw_range(line=line, nm=nm, near=near, m=m, cells=cells,
                           key=key):
                ok = False
                if len(line) >= 4:
                    ok = bool(lp.curve(
                        line, nm, L_RANGE, fill=(60, 46, 30),
                        halo=(248, 242, 226), pad=6, want="land",
                        wet_max=0.22, on=near, on_min=0.40, key=key))
                if not ok:
                    pts = interior_points(m, n=1)
                    if pts:
                        yy = cells[:, 0] - cells[:, 0].mean()
                        xx = cells[:, 1] - cells[:, 1].mean()
                        ang = float(np.degrees(np.arctan2(
                            -(yy * xx).sum(),
                            (xx * xx).sum() - (yy * yy).sum()) / 2.0))
                        ok = bool(lp.straight(
                            xy(pts[0][0] + r0, pts[0][1] + c0), nm,
                            L_RANGE, max(-45, min(45, ang)),
                            fill=(60, 46, 30), halo=(248, 242, 226),
                            want="land", wet_max=0.25, key=key))
                return ok

            set_label("range", key, draw_range)

    # --- 5. rivers: italic, set along the channel ----------------------
    riv_names = names.get("rivers", {})
    rivers = sorted(getattr(hydro, "rivers", []), key=lambda r: -r["drainage_km2"])
    for i, riv in enumerate(rivers[:60], 1):
        nm = riv_names.get(f"R{i}")
        if not nm:
            continue
        # Longest run of channel that stays inside the frame: a river that
        # leaves and re-enters must not have its name set across the gap.
        runs, cur = [], []
        for f in riv["path"]:
            y, x = divmod(int(f), grid.w)
            if inside(y, x):
                cur.append(xy(y, x))
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        if not runs:
            continue
        run = max(runs, key=len)
        # A channel that crosses less than a fourteenth of the sheet cannot
        # carry legible type. Attempting it produces a drop report per river
        # and no map, so it is skipped rather than tried.
        if len(run) < 10 or (len(run) * ppc) < W * 0.07:
            continue
        # Name the lower river, where it is widest and the eye follows it down
        # to the sea, rather than the headwaters.
        run = run[len(run) // 4:]
        # A frontier river carries a name on each bank. Both are set only where
        # there is room to read them.
        far = (names.get("rivers_far", {}) or {}).get(f"R{i}")
        label = f"{nm} / {far}" if (far and mode == "region") else nm
        key = "river " + nm
        set_label("river", key, lambda run=run, label=label, key=key: lp.curve(
            run, label, L_RIVER, fill=INK_WATER, halo=HALO_WATER,
            pad=4, key=key))

    # --- 5b. places of power -------------------------------------------
    # These are the most evocative names the world owns. They rank after the
    # geographic skeleton but before settlement detail and trade-lane copy.
    if fantasy is not None:
        for i, r in enumerate(getattr(fantasy, "regions", []), 1):
            nm = names.get("powers", {}).get(f"P{i}")
            if not nm:
                continue
            if mode == "world" and r.get("area_km2", 0.0) < 2.0e5:
                continue
            ry = int(np.clip((90 - r["lat"]) / 180 * grid.h, 0, grid.h - 1))
            rx = int(np.clip((r["lon"] + 180) / 360 * grid.w, 0, grid.w - 1))
            if inside(ry, rx):
                key = "power " + nm
                set_label("power", key,
                          lambda ry=ry, rx=rx, nm=nm, key=key: lp.area(
                              [xy(ry, rx)], nm, L_POWER,
                              fill=(88, 48, 88), halo=(246, 236, 246),
                              halo_w=3, pad=6, key=key))

    # --- 6. settlements ------------------------------------------------
    if civ is not None:
        city_names = names.get("cities", {})
        rad = max(6.0, W * (0.0075 if mode == "world" else 0.010))
        for i, c in enumerate(civ.cradles, 1):
            if not inside(c["row"], c["col"]):
                continue
            name = city_names.get(f"C{i}", "")
            if not name:
                continue
            key = "capital " + str(name)
            set_label("capital", key,
                      lambda c=c, name=name, key=key: lp.point(
                          xy(c["row"], c["col"]), name, F_CITY,
                          fill=(32, 24, 16), halo=(250, 245, 230),
                          radius=rad, leader=(70, 56, 40, 200), key=key))
        for i, c in enumerate(civ.secondary, 1):
            if not inside(c["row"], c["col"]):
                continue
            name = city_names.get(f"s{i}", "")
            if not name:
                continue
            key = "city " + str(name)
            set_label("city", key,
                      lambda c=c, name=name, key=key: lp.point(
                          xy(c["row"], c["col"]), name, F_TOWN,
                          fill=INK_LAND, halo=(250, 245, 230),
                          radius=rad * 0.75, leader=(92, 76, 58, 170),
                          key=key))
        # The third tier is named wherever there is room to read it.
        #
        # It used to be region-only, and the cost of that was severe: a
        # continent whose cities all lost the global top-N draw came out with
        # forty settlement icons and not one name on it. An 18-million-square-
        # kilometre continent carrying five labels reads as a terrain study,
        # not a map. On a continent sheet they are offered in descending
        # suitability and the placer takes what fits -- it already drops a
        # label rather than crowd one, so the cap is legibility, not a rule.
        if mode in ("world", "continent", "region"):
            towns = list(enumerate(getattr(civ, "towns", []), 1))
            towns.sort(key=lambda it: -float(it[1].get("suitability", 0.0)))
            for i, c in towns:
                if not inside(c["row"], c["col"]):
                    continue
                name = city_names.get(f"t{i}", "")
                if not name:
                    continue
                key = "village " + str(name)
                set_label("village", key,
                          lambda c=c, name=name, key=key: lp.point(
                              xy(c["row"], c["col"]), name, F_VILLAGE,
                              fill=(70, 58, 44), halo=(250, 245, 230),
                              radius=rad * 0.6, leader=(110, 92, 70, 150),
                              key=key))

    # --- 7. the trade routes worth naming (lowest priority) ------------
    # A dotted line across the sea is a graphic; the same line called the
    # something-something passage is a thing a character can be sailing on.
    if settle is not None and mode in ("world", "continent"):
        city_names = (names or {}).get("cities", {})
        by_cell = {}
        for i, c in enumerate(getattr(civ, "cradles", []) or [], 1):
            by_cell[(c["row"], c["col"])] = city_names.get(f"C{i}")
        for i, c in enumerate(getattr(civ, "secondary", []) or [], 1):
            by_cell[(c["row"], c["col"])] = city_names.get(f"s{i}")
        lanes = list(zip(getattr(settle, "sea_lanes", []) or [],
                         getattr(settle, "sea_lane_ends", []) or []))
        lanes.sort(key=lambda t: -t[1][2])          # the longest hauls first
        for lane, (pa, pb, _dist) in lanes:
            na = by_cell.get((pa["row"], pa["col"]))
            nb = by_cell.get((pb["row"], pb["col"]))
            if not na or not nb:
                continue
            run = [xy(y, x) for y, x in lane if inside(y, x)]
            if len(run) < 12:
                continue
            key = f"lane {na}-{nb}"
            label = f"the {na}\u2013{nb} passage"
            set_label("lane", key,
                      lambda run=run, label=label, key=key: lp.curve(
                          run, label, L_LANE, fill=(96, 78, 46),
                          halo=(238, 240, 232), pad=5, key=key))

    lp.flush()
    audit = lp.audit()
    budget_audit = ledger.audit()
    # Preserve the original geometric measurements and raw drop reasons while
    # adding the editorial profile, per-class counts, and resolved limits.
    audit.update({key: value for key, value in budget_audit.items()
                  if key != "placed"})
    audit["placed"] = budget_audit["placed"]
    audit["placer_placed"] = len(lp.placed)
    audit["plate"] = str(plate or "")
    return audit


def _legend_entries(fantasy, names, FID, grid, r0, r1, c0, c1):
    """
    The rows the key should carry: one per place of power actually visible in
    this window, named, with the colour of its class.

    Two places of the same class get two rows sharing a swatch, which is right
    -- they are two different places. A class present in the window with no
    named region behind it (a stray cell of a distant blight) falls back to the
    class name so the colour is still explained.
    """
    from .fantasy import FANTASY_NAME
    present = sorted(set(int(v) for v in np.unique(FID) if v > 0))
    if not present:
        return []
    entries, claimed = [], set()
    powers = (names or {}).get("powers", {}) if names else {}
    for i, r in enumerate(getattr(fantasy, "regions", []) or [], 1):
        fid = int(r.get("fantasy_id", r.get("id", 0)) or 0)
        ry = int(np.clip((90 - r["lat"]) / 180 * grid.h, 0, grid.h - 1))
        rx = int(np.clip((r["lon"] + 180) / 360 * grid.w, 0, grid.w - 1))
        if fid not in present or not (r0 <= ry < r1 and c0 <= rx < c1):
            continue
        nm = powers.get(f"P{i}") or r.get("name") or FANTASY_NAME.get(fid, "")
        if nm:
            entries.append((fid, nm))
            claimed.add(fid)
    for fid in present:
        if fid not in claimed:
            entries.append((fid, FANTASY_NAME.get(fid, "")))
    return [e for e in entries if e[1]]


def _legend_font(W):
    return _font(max(11, int(W * 0.011)))


def _legend_layout(entries, W, font):
    """
    Columns, rows, column pitch and swatch size for the margin key.

    The pitch is measured from the actual place names rather than assumed.
    They run from "Reer" to "The Drowned Sea of Nauzar", and a fixed pitch
    sized for the average walks the long ones into the next swatch. Everything
    here is derived from the sheet width, not from the margin height, so the
    band can be sized from the row count without the two defining each other.
    """
    if not entries:
        return 0, 0, 0, 0
    fh = max(11, int(W * 0.011))
    avail = int(W * 0.96) - int(W * 0.40)
    widest = 0
    for _fid, label in entries:
        try:
            box = font.getbbox(label)
            widest = max(widest, box[2] - box[0])
        except Exception:
            widest = max(widest, int(len(label) * fh * 0.55))
    pitch = int(widest + fh * 1.9)
    cols = max(1, min(len(entries), avail // max(pitch, 1)))
    rows = int(np.ceil(len(entries) / cols))
    return cols, rows, pitch, fh


def _legend(d, W, H, pad, font, entries, band=0):
    """
    A key for the impossible things, since nothing else on the map explains
    them. Only what is actually inside this window: keying the whole world's
    inventory on a regional sheet lists a dozen places the reader cannot see.
    """
    from .fantasy import FANTASY_COLOR
    if not entries:
        return
    rows = len(entries)
    if band:
        # Laid out horizontally along the margin, so it never covers geography.
        cols, _rows, pitch, fh = _legend_layout(entries, W, font)
        x0 = int(W * 0.40)
        y0 = H - band + int(band * 0.17)
        for k, (fid, label) in enumerate(entries):
            cx = x0 + (k % cols) * pitch
            cy = y0 + (k // cols) * int(fh * 1.50)
            d.rectangle([cx, cy, cx + fh * 0.7, cy + fh * 0.7],
                        fill=FANTASY_COLOR[fid], outline=_shade(INK, 1.3))
            d.text((cx + fh, cy + fh * 0.1), label, fill=INK, font=font)
        return
    bw = int(W * 0.20)
    bh = int(rows * W * 0.017 + W * 0.030)
    x0 = W - pad * 3 - bw
    y0 = H - pad * 3 - bh
    d.rectangle([x0, y0, x0 + bw, y0 + bh], fill=(238, 228, 202, 232),
                outline=_shade(INK, 1.4), width=max(1, pad // 6))
    fh = int(W * 0.017)
    d.text((x0 + fh * 0.5, y0 + fh * 0.4), "Places of Power", fill=INK, font=font)
    for k, (fid, label) in enumerate(entries):
        yy = y0 + fh * (1.5 + k)
        d.rectangle([x0 + fh * 0.5, yy, x0 + fh * 1.2, yy + fh * 0.7],
                    fill=FANTASY_COLOR[fid], outline=_shade(INK, 1.3))
        d.text((x0 + fh * 1.6, yy - fh * 0.05), label, fill=INK, font=font)
