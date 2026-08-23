"""
Where the type goes.

A plate is only as good as its names. Terrain without names is a diagram; the
moment a river and the city standing on it carry names in the same tongue, it
reads as somewhere people live. Everything in this module exists to keep type

  * inside the neat line — a name sliced by the frame is worse than no name,
  * on its own subject — a continent's name over that continent, not over the
    strait and the neighbour beyond it,
  * out of its neighbours' way, and
  * off the busiest ground it can avoid,

and to drop a name outright when none of that is possible. Dropping is the
correct failure: a sparse plate reads, a crowded one does not. Every drop is
reported so the framing can be judged rather than guessed at.

Placement is greedy in priority order. The caller submits names from the top of
the ladder down (ocean, continent, realm, range, river, city, place of power);
whatever claims its box first keeps it.

Masks are given in *grid cells*, not output pixels: a continent footprint at
plate resolution is six megabytes, and every question asked of it here is
answered well enough by the cell field the simulation already computed.
"""

import numpy as np
from PIL import Image, ImageDraw

# Cartographic preference order for a name hung off a point symbol. Right and
# slightly high is the classical first choice; straight below is last, because
# below a symbol is where its own roads and its shadow usually are.
POINT_OFFSETS = [
    (1.0, -0.35, "lm"), (-1.0, -0.35, "rm"),
    (1.0, 0.60, "lm"), (-1.0, 0.60, "rm"),
    (1.0, -1.10, "lm"), (-1.0, -1.10, "rm"),
    (0.0, -1.25, "ms"), (0.0, 1.45, "mt"),
]

# Slide order for an area name that cannot sit on its first choice. Ordered by
# distance so the name stays as close to the middle of its subject as it can.
AREA_SLIDES = sorted(
    [(dx, dy) for dx in (-2, -1, 0, 1, 2) for dy in (-1, 0, 1)],
    key=lambda t: abs(t[0]) * 1.0 + abs(t[1]) * 1.35)


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def _shift(a, dy, dx, fill):
    """Translate an array without wrapping; vacated cells take `fill`."""
    out = np.full_like(a, fill)
    h, w = a.shape
    ys0, ys1 = max(0, dy), min(h, h + dy)
    xs0, xs1 = max(0, dx), min(w, w + dx)
    if ys0 >= ys1 or xs0 >= xs1:
        return out
    out[ys0:ys1, xs0:xs1] = a[ys0 - dy:ys1 - dy, xs0 - dx:xs1 - dx]
    return out


def depth_inside(mask, border_is_outside=True):
    """
    Distance (in cells) from every cell of `mask` to the nearest cell outside it.

    Jump flooding: O(log n) vectorised passes, no scipy. The frame counts as
    outside by default, which is what keeps an area label off the neat line
    without needing a second rule for it.
    """
    h, w = mask.shape
    if not mask.any():
        return np.zeros((h, w), np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.int32)
    out = ~mask
    if border_is_outside:
        out = out.copy()
        out[0, :] = out[-1, :] = True
        out[:, 0] = out[:, -1] = True
    oy = np.where(out, yy, -1).astype(np.int32)
    ox = np.where(out, xx, -1).astype(np.int32)

    def d2(cy, cx):
        dy = (yy - cy).astype(np.float32)
        dx = (xx - cx).astype(np.float32)
        return np.where(cy >= 0, dy * dy + dx * dx, np.float32(1e12))

    best = d2(oy, ox)
    step = 1 << int(np.ceil(np.log2(max(h, w, 2))))
    while step >= 1:
        for dy in (-step, 0, step):
            for dx in (-step, 0, step):
                if dy == 0 and dx == 0:
                    continue
                cy = _shift(oy, dy, dx, -1)
                cx = _shift(ox, dy, dx, -1)
                cd = d2(cy, cx)
                better = cd < best
                if better.any():
                    best = np.where(better, cd, best)
                    oy = np.where(better, cy, oy)
                    ox = np.where(better, cx, ox)
        step //= 2
    return np.sqrt(best).astype(np.float32) * mask


def interior_points(mask, n=4, min_sep=None):
    """
    The `n` deepest interior cells of `mask`, separated from each other.

    The median cell of a region is not in the region when the region is a
    crescent — which is how a realm name ends up floating in a bay. The pole of
    inaccessibility always is, and it is also the widest part of the shape,
    which is where a cartographer would put the name anyway.
    """
    dep = depth_inside(mask)
    if not dep.any():
        return []
    if min_sep is None:
        min_sep = max(2.0, float(dep.max()) * 1.2)
    out = []
    work = dep.copy()
    yy, xx = np.mgrid[0:mask.shape[0], 0:mask.shape[1]]
    for _ in range(n):
        idx = int(np.argmax(work))
        y, x = divmod(idx, mask.shape[1])
        if work[y, x] <= 0:
            break
        out.append((y, x, float(dep[y, x])))
        work = np.where((yy - y) ** 2 + (xx - x) ** 2 < min_sep * min_sep, 0.0, work)
    return out


def dilate(mask, k=1):
    """Grow a mask by `k` cells in the four directions."""
    m = mask
    for _ in range(int(k)):
        m = (m | _shift(m, 1, 0, False) | _shift(m, -1, 0, False)
             | _shift(m, 0, 1, False) | _shift(m, 0, -1, False))
    return m


def spine(cells, nbins=13):
    """
    A centreline down the long axis of a blob of cells.

    A range is named *along* its crest, not across it, and a curved chain has no
    single angle that works. Projecting the cells onto their principal axis and
    averaging within bins gives a line that bends with the range, which is what
    the type then follows.
    """
    a = np.asarray(cells, np.float64)
    if len(a) < 6:
        return []
    q = a - a.mean(axis=0)
    cov = q.T @ q / len(q)
    evals, evecs = np.linalg.eigh(cov)
    axis = evecs[:, int(np.argmax(evals))]
    t = q @ axis
    lo, hi = float(t.min()), float(t.max())
    if hi - lo < 1e-6:
        return []
    nbins = int(np.clip(nbins, 3, max(3, len(a) // 6)))
    edges = np.linspace(lo, hi, nbins + 1)
    out = []
    for k in range(nbins):
        m = (t >= edges[k]) & (t <= edges[k + 1])
        if m.sum() < 2:
            continue
        out.append((float(a[m, 0].mean()), float(a[m, 1].mean())))
    return out


def _smooth_polyline(pts, window=5):
    """Moving average along a polyline, so letters do not wobble on a D8 channel."""
    if len(pts) < window or window < 3:
        return list(pts)
    a = np.asarray(pts, float)
    k = window // 2
    pad = np.vstack([np.repeat(a[:1], k, axis=0), a, np.repeat(a[-1:], k, axis=0)])
    ker = np.ones(window) / window
    return list(zip(np.convolve(pad[:, 0], ker, "valid"),
                    np.convolve(pad[:, 1], ker, "valid")))


def _arclength(pts):
    a = np.asarray(pts, float)
    seg = np.hypot(*(a[1:] - a[:-1]).T)
    return np.concatenate([[0.0], np.cumsum(seg)])


def _sample(pts, cum, s):
    """Point and tangent angle (degrees, screen coords) at arc length `s`."""
    a = np.asarray(pts, float)
    i = int(np.searchsorted(cum, s, "right") - 1)
    i = max(0, min(i, len(a) - 2))
    span = max(cum[i + 1] - cum[i], 1e-6)
    t = (s - cum[i]) / span
    p = a[i] * (1 - t) + a[i + 1] * t
    # Tangent measured over a window rather than one segment: a subdivided
    # segment is short enough that rounding turns the angle into a staircase.
    j0 = max(0, i - 2)
    j1 = min(len(a) - 1, i + 3)
    dv = a[j1] - a[j0]
    return float(p[0]), float(p[1]), float(np.degrees(np.arctan2(-dv[1], dv[0])))


# ---------------------------------------------------------------------------
# Placer
# ---------------------------------------------------------------------------

class LabelPlacer:
    """
    Greedy, priority-ordered placement against a hard neat line.

    `water` and every `on=` mask are cell-resolution boolean fields; `ppc` is
    how many output pixels one cell covers. The masks are not decoration — they
    are the assertions that catch a realm name adrift in a gulf and a continent
    name laid across the strait onto its neighbour, which are the two most
    damning defects a plate can carry.
    """

    _GLYPH_CACHE = {}

    def __init__(self, img, margin=0.0, water=None, ppc=1.0, cell_origin=(0, 0)):
        self.img = img
        self.d = ImageDraw.Draw(img, "RGBA")
        self.W, self.H = img.size
        self.margin = float(margin)
        self.water = water
        self.ppc = float(max(ppc, 1e-6))
        self.oy, self.ox = cell_origin
        self.boxes = []          # (box, group) for every committed rectangle
        self.placed = []
        self.dropped = []
        self.claims = []         # (key, boxes, want, wet_max, on, on_min)
        self._deferred = []
        self._busy = None
        self._busy_step = 8
        self._group = 0

    # --- tests ---------------------------------------------------------

    def _in_frame(self, box, pad=0.0):
        m = self.margin + pad
        return (box[0] >= m and box[1] >= m
                and box[2] <= self.W - m and box[3] <= self.H - m)

    def _clear(self, boxes, pad):
        for x0, y0, x1, y1 in boxes:
            for (bx0, by0, bx1, by1), _g in self.boxes:
                if not (x1 + pad < bx0 or x0 - pad > bx1
                        or y1 + pad < by0 or y0 - pad > by1):
                    return False
        return True

    def _cells(self, box, mask):
        """Cell-space slice covered by a pixel-space box."""
        h, w = mask.shape
        x0 = int(np.clip(box[0] / self.ppc, 0, w - 1))
        x1 = int(np.clip(np.ceil(box[2] / self.ppc), x0 + 1, w))
        y0 = int(np.clip(box[1] / self.ppc, 0, h - 1))
        y1 = int(np.clip(np.ceil(box[3] / self.ppc), y0 + 1, h))
        return mask[y0:y1, x0:x1]

    def _wet(self, box):
        if self.water is None:
            return 0.0
        sub = self._cells(box, self.water)
        return float(sub.mean()) if sub.size else 0.0

    def _cover(self, boxes, mask):
        """Fraction of the label's footprint standing on `mask`."""
        tot = hit = 0
        for b in boxes:
            sub = self._cells(b, mask)
            tot += sub.size
            hit += int(sub.sum())
        return hit / tot if tot else 0.0

    def _busyness(self, boxes):
        """
        Mean local contrast under the type.

        Type survives on quiet ground and dies on a mountain range. Measuring
        the image already drawn is more honest than guessing from the fields,
        because it accounts for the stamps and the border tint too.
        """
        if self._busy is None:
            k = self._busy_step
            g = np.asarray(self.img.convert("L"), np.float32)
            hh, ww = g.shape[0] // k * k, g.shape[1] // k * k
            b = g[:hh, :ww].reshape(hh // k, k, ww // k, k)
            self._busy = b.std(axis=(1, 3))
        k = self._busy_step
        vals = []
        for box in boxes:
            x0 = int(np.clip(box[0] / k, 0, self._busy.shape[1] - 1))
            x1 = int(np.clip(box[2] / k, x0 + 1, self._busy.shape[1]))
            y0 = int(np.clip(box[1] / k, 0, self._busy.shape[0] - 1))
            y1 = int(np.clip(box[3] / k, y0 + 1, self._busy.shape[0]))
            vals.append(self._busy[y0:y1, x0:x1].mean())
        return float(np.mean(vals)) if vals else 0.0

    def _acceptable(self, boxes, want, wet_max, on, on_min):
        if want is not None:
            wet = float(np.mean([self._wet(b) for b in boxes]))
            if want == "land" and wet > wet_max:
                return False
            if want == "water" and (1.0 - wet) > wet_max:
                return False
        if on is not None and self._cover(boxes, on) < on_min:
            return False
        return True

    # --- text ----------------------------------------------------------

    @staticmethod
    def _track(s, track):
        if track and track > 0:
            return (" " * max(1, int(track))).join(list(s))
        return s

    def _runs(self, s, font, small=None):
        """
        Split a string into (glyph, font) pairs, synthesising small caps.

        Pillow has no small-caps feature and the faces we can rely on have no SC
        cut, so it is built by hand: initials at full size, the rest uppercase
        at roughly three-quarters. Faked small caps are a real convention on
        maps, not a workaround — they are what lets a physical name read as
        quieter than a political one set at the same measure.
        """
        if small is None:
            return [(ch, font) for ch in s]
        out = []
        at_word_start = True
        for ch in s:
            if ch.isspace():
                out.append((ch, font))
                at_word_start = True
                continue
            out.append((ch.upper(), font if at_word_start else small))
            at_word_start = False
        return out

    def _run_width(self, runs):
        return float(sum(self.d.textlength(ch, font=f) for ch, f in runs))

    # Rotations are bucketed this finely before both keying and drawing. A
    # bucket is invisible on the page and keeps the cache small.
    _ANGLE_STEP = 1.5

    def _glyph(self, ch, font, angle, fill, halo, halo_w):
        """
        A single rotated glyph, cached.

        The angle is quantised *before* it is drawn, not only before it is
        keyed. Keying on a rounded angle while rendering at the exact one makes
        the cache unsound: two glyphs a degree apart share an entry, so which
        rotation you get depends on which was drawn first -- and therefore on
        what the process rendered earlier. That made plate output depend on
        process history, which is precisely the determinism the whole project
        rests on. It survived the cross-process check because both sides of that
        comparison have identical history.

        The font is identified by what it *is* rather than by `id()`, which is
        only unique among live objects and is reused after a collection.
        """
        q = round(angle / self._ANGLE_STEP) * self._ANGLE_STEP
        key = (ch, getattr(font, "path", None), getattr(font, "size", None),
               q, fill, halo, halo_w)
        hit = self._GLYPH_CACHE.get(key)
        if hit is not None:
            return hit
        angle = q
        bb = ImageDraw.Draw(Image.new("RGBA", (8, 8))).textbbox((0, 0), ch, font=font)
        w = max(2, bb[2] - bb[0] + 2 * halo_w + 4)
        h = max(2, bb[3] - bb[1] + 2 * halo_w + 4)
        lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        at = (halo_w + 2 - bb[0], halo_w + 2 - bb[1])
        if halo is not None:
            ld.text(at, ch, font=font, fill=halo, stroke_width=halo_w,
                    stroke_fill=halo)
        ld.text(at, ch, font=font, fill=fill)
        # Pillow rotates counter-clockwise as displayed, so a glyph rotated by
        # `angle` has its baseline pointing along (cos a, -sin a) in screen
        # coordinates -- which is exactly the convention `_sample` returns the
        # tangent in. Negating it here pointed the letters back up the feature
        # while they were still being laid out down it, so every name on a
        # north-south river came out reversed.
        lay = lay.rotate(angle, expand=True, resample=Image.BICUBIC)
        if len(self._GLYPH_CACHE) > 6000:
            self._GLYPH_CACHE.clear()
        self._GLYPH_CACHE[key] = lay
        return lay

    @staticmethod
    def _ladder(fonts):
        """Normalise a font argument into a shrink ladder of (font, track, small)."""
        if not isinstance(fonts, (list, tuple)):
            return [(fonts, 0.0, None)]
        out = []
        for item in fonts:
            if isinstance(item, (list, tuple)):
                f = item[0]
                tr = item[1] if len(item) > 1 else 0.0
                sm = item[2] if len(item) > 2 else None
            else:
                f, tr, sm = item, 0.0, None
            out.append((f, tr, sm))
        return out

    # --- placement -----------------------------------------------------

    def area(self, cands, s, fonts, *, fill, halo, halo_w=3, pad=8,
             want=None, wet_max=0.08, on=None, on_min=0.72, key=""):
        """
        A name for a region, tried at each candidate centre in preference order.

        `cands` are pixel centres already inside the feature (see
        `interior_points`); the slides only move a name off a collision, and the
        `on` test stops a slide from carrying it off its own subject. When
        nothing fits, the next rung of the shrink ladder is tried — which is
        what a cartographer does before giving up on a name.
        """
        if not s:
            return False
        for font, track, small in self._ladder(fonts):
            txt = self._track(s.upper() if track else s, track)
            runs = self._runs(txt, font, small)
            best = None
            for cx, cy in cands:
                fh = float(getattr(font, "size", 12))
                for dx, dy in AREA_SLIDES:
                    xy = (cx + dx * fh * 1.15, cy + dy * fh * 1.30)
                    box = self._layout_box(xy, runs, font, halo_w)
                    if not self._in_frame(box, pad) or not self._clear([box], pad):
                        continue
                    if not self._acceptable([box], want, wet_max, on, on_min):
                        continue
                    score = (self._busyness([box])
                             + (abs(dx) * 1.0 + abs(dy) * 1.4) * 8.0)
                    if best is None or score < best[0]:
                        best = (score, xy, box, runs)
                if best is not None:
                    break               # honour the candidate preference order
            if best is not None:
                _, xy, box, runs = best
                self._ink_runs(xy, runs, fill, halo, halo_w)
                self._keep([box], key or s, (want, wet_max, on, on_min))
                return box
        self._drop(key or s, "no clear box on its own ground")
        return False

    def point(self, xy, s, font, *, fill, halo, radius, halo_w=3, pad=3,
              want="land", wet_max=0.45, leader=None, key=""):
        """
        A name hung off a point symbol, with a leader line as the last resort.

        A city whose name has been pushed three symbol-widths away is still
        findable if a hairline connects the two; without the line it reads as
        the name of whatever it happens to be sitting on.
        """
        if not s:
            return False
        x, y = xy
        for ring, mul in enumerate((1.0, 1.85, 2.9)):
            if ring and leader is None:
                break
            for ox, oy, anchor in POINT_OFFSETS:
                px = x + ox * radius * mul
                py = y + oy * radius * mul
                try:
                    box = self.d.textbbox((px, py), s, font=font, anchor=anchor)
                except Exception:
                    return False
                box = (box[0] - halo_w, box[1] - halo_w,
                       box[2] + halo_w, box[3] + halo_w)
                if not self._in_frame(box, pad) or not self._clear([box], pad):
                    continue
                if not self._acceptable([box], want, wet_max, None, 0.0):
                    continue
                if ring:
                    self.d.line((x + ox * radius * 0.45, y + oy * radius * 0.45,
                                 px - ox * radius * 0.2, py - oy * radius * 0.2),
                                fill=leader, width=1)
                if halo is not None:
                    self.d.text((px, py), s, font=font, anchor=anchor, fill=halo,
                                stroke_width=halo_w, stroke_fill=halo)
                self.d.text((px, py), s, font=font, anchor=anchor, fill=fill)
                self._keep([box], key or s, (want, wet_max, None, 0.0))
                return box
        self._drop(key or s, "no clear box beside its symbol")
        return False

    def curve(self, pts, s, fonts, *, fill, halo, halo_w=3, pad=4,
              want=None, wet_max=0.5, on=None, on_min=0.0, key="", defer=True,
              starts=(0.5, 0.34, 0.66, 0.2, 0.8), max_turn=52.0):
        """
        Set a name along a feature's centreline, one glyph at a time.

        A rotated bounding box is a straight line pretending to follow a river:
        past a gentle bend it either leaves the channel or crosses it. Glyphs
        placed independently on the arc-length parameterisation stay with the
        feature the whole way, which is what makes the name read as belonging
        to it.
        """
        if not s or len(pts) < 4:
            return False
        line = _smooth_polyline(pts, window=7)
        cum = _arclength(line)
        total = float(cum[-1])
        if total < 8:
            return False
        # Set the name so it reads the right way up, whatever direction the
        # feature runs. Left-to-right when the feature is more across than up;
        # top-to-bottom when it is more up than across, which is the convention
        # for a north-south river.
        #
        # The overall direction only picks the orientation to *try first*. It
        # cannot decide the question on its own, because the glyphs occupy one
        # span of the line, and on a channel that doubles back that span can run
        # the opposite way to the feature as a whole -- which is how names on
        # meandering rivers came out mirrored. The span's own mean bearing is
        # checked below, and a span that would read upside down is rejected.
        dx = line[-1][0] - line[0][0]
        dy = line[-1][1] - line[0][1]
        flip = (dx < 0) if abs(dx) > abs(dy) * 0.35 else (dy < 0)
        orientations = [line[::-1], line] if flip else [line, line[::-1]]

        for font, track, small in self._ladder(fonts):
            txt = self._track(s.upper() if track else s, track)
            runs = self._runs(txt, font, small)
            widths = [self.d.textlength(ch, font=f) for ch, f in runs]
            need = float(sum(widths))
            if need > total * 0.94:
                continue
            for line, cum, start in [(ln, _arclength(ln), st)
                                     for ln in orientations for st in starts]:
                s0 = (total - need) * start
                glyphs, boxes, angles = [], [], []
                acc, ok = s0, True
                for (ch, chf), wd in zip(runs, widths):
                    gx, gy, ang = _sample(line, cum, acc + wd * 0.5)
                    acc += wd
                    angles.append(ang)
                    if ch.isspace():
                        continue
                    lay = self._glyph(ch, chf, ang, fill, halo, halo_w)
                    px, py = gx - lay.width / 2, gy - lay.height / 2
                    box = (px, py, px + lay.width, py + lay.height)
                    if not self._in_frame(box, 1):
                        ok = False
                        break
                    boxes.append(box)
                    glyphs.append((lay, int(round(px)), int(round(py))))
                if not ok or not glyphs or not self._clear(boxes, pad):
                    continue
                # A name that turns more than about half a right angle over its
                # own length stops reading as one word and starts reading as
                # decoration. Better to slide it to a straighter reach, or set
                # it as a block, than to bend it round a hairpin.
                if angles and (max(angles) - min(angles)) > max_turn:
                    continue
                # And a span whose mean bearing points back the way we read is
                # a mirrored name, however gentle its curve.
                rad = np.deg2rad(angles)
                mean_ang = float(np.degrees(np.arctan2(np.sin(rad).mean(),
                                                       np.cos(rad).mean())))
                if abs(mean_ang) > 90.0:
                    continue
                if not self._acceptable(boxes, want, wet_max, on, on_min):
                    continue
                self._keep(boxes, key or s, (want, wet_max, on, on_min))
                if defer:
                    self._deferred.extend(glyphs)
                else:
                    for lay, px, py in glyphs:
                        self.img.paste(lay, (px, py), lay)
                return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes))
        return False

    def straight(self, xy, s, fonts, angle, *, fill, halo, halo_w=3, pad=4,
                 want=None, wet_max=0.5, on=None, on_min=0.0, key="", defer=True):
        """Rotated-block setting, for a feature too short to run type along."""
        if not s:
            return False
        x, y = xy
        for font, track, small in self._ladder(fonts):
            txt = self._track(s.upper() if track else s, track)
            runs = self._runs(txt, font, small)
            lay = self._compose(runs, fill, halo, halo_w)
            lay = lay.rotate(angle, expand=True, resample=Image.BICUBIC)
            box = (x - lay.width / 2, y - lay.height / 2,
                   x + lay.width / 2, y + lay.height / 2)
            if not self._in_frame(box, pad) or not self._clear([box], pad):
                continue
            if not self._acceptable([box], want, wet_max, on, on_min):
                continue
            self._keep([box], key or s, (want, wet_max, on, on_min))
            pos = (int(box[0]), int(box[1]))
            if defer:
                self._deferred.append((lay, pos[0], pos[1]))
            else:
                self.img.paste(lay, pos, lay)
            return box
        self._drop(key or s, "no clear box along its feature")
        return False

    # --- drawing -------------------------------------------------------

    def _compose(self, runs, fill, halo, halo_w):
        """Render mixed-size runs into one transparent layer."""
        size = max(getattr(f, "size", 12) for _c, f in runs)
        w = int(self._run_width(runs)) + 2 * halo_w + 6
        h = int(size * 1.6) + 2 * halo_w + 6
        lay = Image.new("RGBA", (max(2, w), max(2, h)), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        cx = halo_w + 3.0
        for ch, chf in runs:
            if not ch.isspace():
                if halo is not None:
                    ld.text((cx, h / 2), ch, font=chf, anchor="ls", fill=halo,
                            stroke_width=halo_w, stroke_fill=halo)
                ld.text((cx, h / 2), ch, font=chf, anchor="ls", fill=fill)
            cx += ld.textlength(ch, font=chf)
        return lay

    def _layout_box(self, xy, runs, font, halo_w):
        """Bounding box of a mixed-run string centred on `xy`."""
        w = self._run_width(runs)
        size = max(getattr(f, "size", 12) for _c, f in runs)
        h = size * 1.05
        x, y = xy
        return (x - w / 2 - halo_w, y - h / 2 - halo_w,
                x + w / 2 + halo_w, y + h / 2 + halo_w)

    def _ink_runs(self, xy, runs, fill, halo, halo_w):
        w = self._run_width(runs)
        x = xy[0] - w / 2
        y = xy[1]
        for ch, chf in runs:
            if not ch.isspace():
                if halo is not None:
                    self.d.text((x, y), ch, font=chf, anchor="lm", fill=halo,
                                stroke_width=halo_w, stroke_fill=halo)
                self.d.text((x, y), ch, font=chf, anchor="lm", fill=fill)
            x += self.d.textlength(ch, font=chf)

    # --- bookkeeping ---------------------------------------------------

    def _keep(self, boxes, key, claim=None):
        self._group += 1
        for b in boxes:
            self.boxes.append((b, self._group))
        self.placed.append(key)
        if claim is not None:
            self.claims.append((key, list(boxes)) + tuple(claim))

    def _drop(self, key, why):
        self.dropped.append((key, why))

    def flush(self):
        for lay, px, py in self._deferred:
            self.img.paste(lay, (px, py), lay)
        self._deferred = []

    def audit(self):
        """
        What the placer can prove about its own output.

        Clipping and overlap are counted from the rectangles actually committed,
        so the numbers are measurements rather than hopes. Glyphs of one curved
        name overlap each other by design, so only cross-label pairs count.
        """
        clipped = sum(1 for b, _g in self.boxes if not self._in_frame(b))
        bad = set()
        for i, (a, ga) in enumerate(self.boxes):
            for b, gb in self.boxes[i + 1:]:
                if ga == gb:
                    continue
                if not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3]):
                    bad.add((min(ga, gb), max(ga, gb)))
        # Re-run every acceptance test against what was actually committed. The
        # placement path already enforces these, so a non-zero count here means
        # a bug in the placer rather than a crowded sheet -- which is exactly
        # what a check is for.
        misplaced = [k for k, boxes, want, wet_max, on, on_min in self.claims
                     if not self._acceptable(boxes, want, wet_max, on, on_min)]
        return {"placed": len(self.placed), "clipped": clipped,
                "overlaps": len(bad), "misplaced": misplaced,
                "dropped": list(self.dropped)}
