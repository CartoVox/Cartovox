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

and to drop a name outright when none of that is possible. A region's name
that fits at no size on one line, and a town's that fits nowhere beside its
symbol, is first tried on two, as a cartographer breaks a long name; only
then is it dropped. Dropping is the correct failure:
a sparse plate reads, a crowded one does not. Every drop, and every name set
on two lines, is reported so the framing can be judged rather than guessed at.

Placement is greedy in priority order. The caller submits names from the top of
the ladder down (ocean, continent, realm, range, river, city, place of power);
whatever claims its box first keeps it.

Masks are given in *grid cells*, not output pixels: a continent footprint at
plate resolution is six megabytes, and every question asked of it here is
answered well enough by the cell field the simulation already computed.
"""

import math

import numpy as np
from PIL import Image, ImageDraw

from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import fallback_fonts, font_covers
from .glyph_fallback import text_bbox as fallback_text_bbox


LABEL_AUDIT_SCHEMA_VERSION = 1
LABEL_PROFILES = ("quiet", "balanced", "reference")
LABEL_CLASSES = (
    "continent", "realm", "water", "range", "river", "power", "region",
    "capital", "city", "town", "village", "lane",
)
#: ``region`` is the regional names that are areas of ground: natural
#: regions, deserts and sand seas, and the author's own regions (ranges and
#: places of power keep their own shares).

# The authored hierarchy at a reference-sized plate. These are offers to the
# placer, not promises that every label will fit. A zero is deliberate: a
# balanced continent sheet is a geographic overview, not a gazetteer, so its
# villages wait for the explicit reference profile.
LABEL_PROFILE_CONTRACT = {
    "quiet": {
        "world": {
            "continent": 4, "realm": 2, "water": 6, "range": 2,
            "river": 2, "power": 1, "region": 2, "capital": 4, "city": 3,
            "town": 0, "village": 0, "lane": 0,
        },
        "continent": {
            "continent": 1, "realm": 2, "water": 6, "range": 4,
            "river": 4, "power": 2, "region": 4, "capital": 4, "city": 5,
            "town": 2, "village": 0, "lane": 1,
        },
        "region": {
            "continent": 0, "realm": 1, "water": 4, "range": 5,
            "river": 6, "power": 3, "region": 3, "capital": 2, "city": 6,
            "town": 8, "village": 3, "lane": 0,
        },
    },
    "balanced": {
        "world": {
            "continent": 7, "realm": 3, "water": 11, "range": 4,
            "river": 3, "power": 3, "region": 5, "capital": 7, "city": 8,
            "town": 0, "village": 0, "lane": 2,
        },
        "continent": {
            "continent": 1, "realm": 3, "water": 11, "range": 7,
            "river": 7, "power": 5, "region": 8, "capital": 7, "city": 10,
            "town": 6, "village": 0, "lane": 3,
        },
        "region": {
            "continent": 0, "realm": 1, "water": 8, "range": 10,
            "river": 12, "power": 8, "region": 6, "capital": 3, "city": 12,
            "town": 20, "village": 12, "lane": 0,
        },
    },
    "reference": {
        "world": {
            "continent": 9, "realm": 5, "water": 18, "range": 7,
            "river": 6, "power": 6, "region": 9, "capital": 12, "city": 16,
            "town": 5, "village": 3, "lane": 5,
        },
        "continent": {
            "continent": 2, "realm": 6, "water": 20, "range": 13,
            "river": 15, "power": 10, "region": 14, "capital": 12, "city": 24,
            "town": 20, "village": 12, "lane": 8,
        },
        "region": {
            "continent": 0, "realm": 2, "water": 15, "range": 18,
            "river": 24, "power": 16, "region": 10, "capital": 5, "city": 24,
            "town": 44, "village": 32, "lane": 0,
        },
    },
}


def normalise_label_profile(value):
    """One stable profile name, with compatibility aliases for old UI copy."""
    value = str(value or "balanced").strip().lower()
    aliases = {"sparse": "quiet", "dense": "reference", "full": "reference"}
    value = aliases.get(value, value)
    return value if value in LABEL_PROFILES else "balanced"


def label_budget_contract(mode, profile="balanced", *, width_px, height_px,
                          margin_px=0.0, km_per_px=0.0,
                          village_density=0.55):
    """Resolve label offers from plate purpose, scale, and usable paper area.

    ``mode`` supplies the cartographic purpose. Pixel area captures how much
    paper the author asked for, while ``km_per_px`` distinguishes a close
    reference sheet from a broad overview at the same dimensions. The legacy
    village-density value remains a final advanced multiplier, never the whole
    hierarchy.
    """
    mode = str(mode or "world").lower()
    if mode not in ("world", "continent", "region"):
        mode = "world"
    profile = normalise_label_profile(profile)
    width = max(1.0, float(width_px))
    height = max(1.0, float(height_px))
    margin = max(0.0, float(margin_px))
    usable_width = max(1.0, width - 2.0 * margin)
    usable_height = max(1.0, height - 2.0 * margin)
    usable_area = usable_width * usable_height
    reference_area = {
        "world": 8_000_000.0,
        "continent": 7_000_000.0,
        "region": 5_000_000.0,
    }[mode]
    area_scale = min(1.45, max(0.60, math.sqrt(usable_area / reference_area)))
    reference_scale = {"world": 14.0, "continent": 5.0, "region": 1.8}[mode]
    measured_scale = max(0.05, float(km_per_px or reference_scale))
    detail_scale = min(1.35, max(0.72, reference_scale / measured_scale))
    density = min(1.0, max(0.0, float(village_density)))
    lower_tiers = {"capital", "city", "town", "village", "lane"}

    limits = {}
    for label_class in LABEL_CLASSES:
        base = int(LABEL_PROFILE_CONTRACT[profile][mode][label_class])
        if base <= 0:
            limits[label_class] = 0
            continue
        scale = area_scale * (detail_scale if label_class in lower_tiers else 1.0)
        if label_class == "village":
            scale *= density
        limits[label_class] = (0 if scale <= 0.0 else
                               max(1, int(math.floor(base * scale + 0.5))))

    return {
        "schema_version": LABEL_AUDIT_SCHEMA_VERSION,
        "profile": profile,
        "mode": mode,
        "limits": limits,
        "authored_scale": {
            "km_per_px": round(measured_scale, 4),
            "detail_scale": round(detail_scale, 4),
        },
        "usable_map": {
            "width_px": round(usable_width),
            "height_px": round(usable_height),
            "area_px": round(usable_area),
            "area_scale": round(area_scale, 4),
        },
        "village_density": round(density, 4),
    }


class LabelBudgetLedger:
    """Track which names a resolved plate budget offered and accepted.

    Rendering remains responsible for deciding whether a name physically fits.
    This ledger owns the earlier editorial decision: whether that class has
    already received its fair share of the sheet. Keeping those two causes
    separate makes a crowded plate diagnosable from its saved audit.
    """

    def __init__(self, contract):
        self.contract = dict(contract)
        limits = dict(self.contract.get("limits") or {})
        self.by_class = {
            label_class: {
                "limit": max(0, int(limits.get(label_class, 0))),
                "candidates": 0,
                "offered": 0,
                "placed": 0,
                "dropped": 0,
                "budget_dropped": 0,
                "placement_dropped": 0,
            }
            for label_class in LABEL_CLASSES
        }

    def offer(self, label_class):
        """Count one viable named feature and say whether it may be placed."""
        if label_class not in self.by_class:
            raise ValueError(f"Unknown atlas label class: {label_class}")
        row = self.by_class[label_class]
        row["candidates"] += 1
        if row["offered"] >= row["limit"]:
            row["budget_dropped"] += 1
            row["dropped"] += 1
            return False
        row["offered"] += 1
        return True

    def admit(self, label_class):
        """Count a name that is set whatever the class's share: a capital,
        or one the author marked to show always or placed by hand."""
        if label_class not in self.by_class:
            raise ValueError(f"Unknown atlas label class: {label_class}")
        row = self.by_class[label_class]
        row["candidates"] += 1
        row["offered"] += 1
        row["admitted"] = row.get("admitted", 0) + 1

    def room(self, label_class):
        """Whether the class has budget left, without offering a name: for a
        name set a second time (a river through a lake, lettered again
        above it), which is offered and counted only once it is placed."""
        row = self.by_class[label_class]
        return row["offered"] < row["limit"]

    def record(self, label_class, placed):
        """Record the placer's verdict for one name admitted by ``offer``."""
        row = self.by_class[label_class]
        if placed:
            row["placed"] += 1
        else:
            row["placement_dropped"] += 1
            row["dropped"] += 1

    def audit(self):
        rows = {key: dict(value) for key, value in self.by_class.items()}
        return {
            "schema_version": int(self.contract.get(
                "schema_version", LABEL_AUDIT_SCHEMA_VERSION)),
            "profile": self.contract.get("profile", "balanced"),
            "mode": self.contract.get("mode", "world"),
            "budget": dict(self.contract),
            "by_class": rows,
            "candidates": sum(row["candidates"] for row in rows.values()),
            "offered": sum(row["offered"] for row in rows.values()),
            "placed": sum(row["placed"] for row in rows.values()),
            "dropped_count": sum(row["dropped"] for row in rows.values()),
            "budget_dropped": sum(
                row["budget_dropped"] for row in rows.values()),
            "placement_dropped": sum(
                row["placement_dropped"] for row in rows.values()),
        }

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

    Exact Euclidean distance between cell centres, in two separable passes
    (``squared_distance_to``), no scipy. It used to be a jump flood, which
    missed the true nearest outside cell on a few cells. The frame counts as
    outside by default, which is what keeps an area label off the neat line
    without needing a second rule for it.
    """
    h, w = mask.shape
    if not mask.any():
        return np.zeros((h, w), np.float32)
    out = ~mask
    if border_is_outside:
        out = out.copy()
        out[0, :] = out[-1, :] = True
        out[:, 0] = out[:, -1] = True
    # With nothing outside, every cell is "very far", as it always was.
    best = np.minimum(squared_distance_to(out), 1e12)
    return np.sqrt(best).astype(np.float32) * mask


def squared_distance_to(seeds):
    """Squared Euclidean distance, in cells, from every cell to the nearest
    True cell of `seeds` (inf where there is none).

    Felzenszwalb and Huttenlocher's two-pass transform ("Distance transforms
    of sampled functions", Theory of Computing 8, 2012). Pass 1, along rows:
    the nearest seed column in the same row. Pass 2, along columns: each row
    q offers the parabola ``(y - q)**2 + f[q]``, and the lower envelope of
    those parabolas is built in one sweep, vectorised across every column at
    once, then read off for each y. Exact for integer cells; the planar twin
    of ``sphere.jump_flood_distance``.
    """
    seeds = np.asarray(seeds, dtype=bool)
    # The compiled transform (world/plate_kernel.py): the same envelope, a
    # column at a time, with the same arithmetic.
    from .plate_kernel import squared_distance
    compiled = squared_distance(seeds)
    if compiled is not None:
        return compiled
    h, w = seeds.shape
    cols = np.arange(w)
    west = np.maximum.accumulate(np.where(seeds, cols, -1), axis=1)
    east = np.minimum.accumulate(np.where(seeds, cols, w)[:, ::-1], axis=1)[:, ::-1]
    gap = np.minimum(np.where(west >= 0, cols - west, np.inf),
                     np.where(east < w, east - cols, np.inf))
    f = gap * gap

    # The envelope per column, as a stack: v[i, c] is its i-th row and
    # z[i, c] the y from which that row is nearest; top[c] its last entry.
    v = np.zeros((h, w), dtype=np.int64)
    z = np.empty((h, w))
    top = np.full(w, -1, dtype=np.int64)
    for q in range(h):
        act = np.flatnonzero(np.isfinite(f[q]))
        if not act.size:
            continue
        lift = f[q, act] + q * q
        t = top[act]
        s = np.full(act.size, -np.inf)

        def crossing(i):
            # Where row q's parabola drops below that of the row on top.
            k = v[t[i], act[i]]
            return (lift[i] - f[k, act[i]] - k * k) / (2.0 * (q - k))

        live = np.flatnonzero(t >= 0)
        s[live] = crossing(live)
        beaten = live[s[live] <= z[t[live], act[live]]]
        while beaten.size:
            t[beaten] -= 1
            s[beaten[t[beaten] < 0]] = -np.inf
            beaten = beaten[t[beaten] >= 0]
            s[beaten] = crossing(beaten)
            beaten = beaten[s[beaten] <= z[t[beaten], act[beaten]]]
        t += 1
        v[t, act] = q
        z[t, act] = s
        top[act] = t

    # Read every y off its column's envelope, north to south.
    best = np.full((h, w), np.inf)
    held = np.flatnonzero(top >= 0)
    at = np.zeros(held.size, dtype=np.int64)
    for y in range(h):
        move = np.flatnonzero(at < top[held])
        move = move[z[at[move] + 1, held[move]] <= y]
        while move.size:
            at[move] += 1
            move = move[at[move] < top[held[move]]]
            move = move[z[at[move] + 1, held[move]] <= y]
        k = v[at, held]
        best[y, held] = (y - k) ** 2 + f[k, held]
    return best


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


def component_interior_points(cells, shape, n=1, min_sep=None):
    """Place labels on a component without flooding the whole world for it.

    Keep a one-cell exterior halo and preserve the original image frame.
    This retains the distance boundary and row-major tie order used by
    ``interior_points``, including components that touch the map's edges.
    """
    cells = np.asarray(cells)
    if cells.size == 0:
        return []
    low = np.maximum(cells.min(axis=0) - 1, 0)
    high = np.minimum(cells.max(axis=0) + 2, shape)
    r0, c0 = map(int, low)
    r1, c1 = map(int, high)
    mask = np.zeros((r1 - r0, c1 - c0), dtype=bool)
    mask[cells[:, 0] - r0, cells[:, 1] - c0] = True
    return [(y + r0, x + c0, depth) for y, x, depth in
            interior_points(mask, n=n, min_sep=min_sep)]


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


def clear_run(pts, centres, apart):
    """The longest stretch of a polyline, by length along it, whose every
    point lies at least ``apart`` from each of ``centres``: where a name set
    nearby leaves room to set it again. Empty where none does."""
    if not len(pts):
        return []
    a = np.asarray(pts, float).reshape(-1, 2)
    clear = np.ones(len(a), dtype=bool)
    for x, y in centres:
        clear &= np.hypot(a[:, 0] - x, a[:, 1] - y) >= apart
    best, best_length, start = [], -1.0, None
    for index in range(len(a) + 1):
        if index < len(a) and clear[index]:
            start = index if start is None else start
            continue
        if start is not None:
            length = float(_arclength(a[start:index])[-1]) if index - start > 1 else 0.0
            if length > best_length:
                best, best_length = list(pts[start:index]), length
            start = None
    return best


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
# Lettering without a raster
# ---------------------------------------------------------------------------
# A map drawn as vectors (a continent map's labels, world/continent_labels.py)
# needs the same lettering rules with no image or font to hand: glyph widths
# are estimated, and glyphs are set along a line the way LabelPlacer.curve
# sets them.

#: Advance of a glyph, in ems of its type size: a lower-case letter, a
#: capital or figure, a space. Close to a book serif's mean widths.
ADVANCE_EM = {"lower": 0.52, "upper": 0.68, "space": 0.28, "narrow": 0.26}
_NARROW = set("iljtf.,'’-:;!|")
#: Each capital's and figure's own advance, in ems: Cinzel's at its regular
#: weight (web/vendor/fonts/Cinzel-Variable.ttf), the face the spaced
#: capitals of regions, realms and continents are set in. One width for
#: every capital set an I in an M's room and an M in an I's: "F R I T H E"
#: read as gaps round the I and an M crowding the R after it. An accented
#: capital takes its letter's width; any other capital the mean.
CAPITAL_EM = {
    "A": 0.71, "B": 0.59, "C": 0.76, "D": 0.81, "E": 0.58, "F": 0.54, "G": 0.80,
    "H": 0.81, "I": 0.34, "J": 0.32, "K": 0.66, "L": 0.56, "M": 0.93, "N": 0.84,
    "O": 0.84, "P": 0.58, "Q": 0.84, "R": 0.68, "S": 0.48, "T": 0.62, "U": 0.79,
    "V": 0.74, "W": 0.98, "X": 0.66, "Y": 0.66, "Z": 0.65, "Æ": 0.90, "Ø": 0.83,
    "Þ": 0.55, "0": 0.60, "1": 0.34, "2": 0.55, "3": 0.50, "4": 0.58, "5": 0.50,
    "6": 0.56, "7": 0.50, "8": 0.55, "9": 0.56,
}


def _capital_em(ch):
    """A capital's or figure's advance (:data:`CAPITAL_EM`)."""
    em = CAPITAL_EM.get(ch)
    if em is None:
        import unicodedata
        em = CAPITAL_EM.get(unicodedata.normalize("NFD", ch)[:1], ADVANCE_EM["upper"])
    return em


def text_advances(text, size_px, tracking_em=0.0):
    """Estimated advance of each glyph of ``text`` set at ``size_px``, with
    ``tracking_em`` of letter spacing after every glyph but the last."""
    out = []
    for index, ch in enumerate(str(text)):
        if ch.isspace():
            em = ADVANCE_EM["space"]
        elif ch in _NARROW:
            em = ADVANCE_EM["narrow"]
        elif ch.isupper() or ch.isdigit():
            em = _capital_em(ch)
        else:
            em = ADVANCE_EM["lower"]
        track = tracking_em if index < len(text) - 1 else 0.0
        out.append((em + track) * float(size_px))
    return out


def reading_orientations(line):
    """The line, and the line reversed, in the order a name along it should
    be tried: left to right when it runs more across than up, top to bottom
    when it runs more up than across (LabelPlacer.curve's rule)."""
    line = list(line)
    dx = line[-1][0] - line[0][0]
    dy = line[-1][1] - line[0][1]
    flip = (dx < 0) if abs(dx) > abs(dy) * 0.35 else (dy < 0)
    return [line[::-1], line] if flip else [line, line[::-1]]


def glyphs_along(line, advances, start):
    """Each glyph's centre (x, y) and angle (degrees, screen coordinates)
    when glyphs of widths ``advances`` are set along ``line`` from arc
    length ``start``; None when they run off its end."""
    cum = _arclength(line)
    if start < 0 or start + float(sum(advances)) > float(cum[-1]) + 1e-9:
        return None
    out, acc = [], float(start)
    for width in advances:
        out.append(_sample(line, cum, acc + width * 0.5))
        acc += width
    return out


def reads_upright(angles, max_turn=52.0):
    """Whether glyphs at these angles read as one word the right way up: they
    turn less than ``max_turn`` over the name and their mean bearing does not
    point back the way it is read."""
    if not len(angles):
        return False
    if max(angles) - min(angles) > max_turn:
        return False
    rad = np.deg2rad(angles)
    return abs(float(np.degrees(np.arctan2(np.sin(rad).mean(), np.cos(rad).mean())))) <= 90.0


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

    def __init__(self, img, margin=0.0, water=None, ppc=1.0, cell_origin=(0, 0),
                 cell_lookup=None, box_on_sheet=None):
        self.img = img
        self.d = ImageDraw.Draw(img, "RGBA")
        self.W, self.H = img.size
        self.margin = float(margin)
        self.water = water
        self.ppc = float(max(ppc, 1e-6))
        self.oy, self.ox = cell_origin
        # Projected sheets sample the original geography through an inverse
        # lookup. Type remains crisp while all subject/shore checks still use
        # the saved cells; the validity mask excludes paper outside the world.
        self.cell_lookup = cell_lookup
        self.box_on_sheet = box_on_sheet
        self.boxes = []          # (box, group) for every committed rectangle
        self.placed = []
        self.dropped = []
        self.stacked = []   # names set on two lines rather than dropped
        self.claims = []         # (key, boxes, want, wet_max, on, on_min)
        self.extent = {}         # key -> the box round everything it set
        self._deferred = []
        self._busy = None
        self._busy_step = 8
        self._group = 0

    # --- tests ---------------------------------------------------------

    def _in_frame(self, box, pad=0.0):
        m = self.margin + pad
        return (box[0] >= m and box[1] >= m
                and box[2] <= self.W - m and box[3] <= self.H - m
                and (self.box_on_sheet is None or self.box_on_sheet(
                    (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad))))

    def _clear(self, boxes, pad):
        for x0, y0, x1, y1 in boxes:
            for (bx0, by0, bx1, by1), _g in self.boxes:
                if not (x1 + pad < bx0 or x0 - pad > bx1
                        or y1 + pad < by0 or y0 - pad > by1):
                    return False
        return True

    def _cells(self, box, mask):
        """Cell-space slice covered by a pixel-space box."""
        h, w = (self.cell_lookup[0].shape if self.cell_lookup is not None
                else mask.shape)
        x0 = int(np.clip(box[0] / self.ppc, 0, w - 1))
        x1 = int(np.clip(np.ceil(box[2] / self.ppc), x0 + 1, w))
        y0 = int(np.clip(box[1] / self.ppc, 0, h - 1))
        y1 = int(np.clip(np.ceil(box[3] / self.ppc), y0 + 1, h))
        if self.cell_lookup is not None:
            rows, cols, valid = self.cell_lookup
            return (mask[rows[y0:y1, x0:x1], cols[y0:y1, x0:x1]]
                    & valid[y0:y1, x0:x1])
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
        if self.cell_lookup is not None:
            valid = self.cell_lookup[2]
            for box in boxes:
                x0, y0 = np.floor(np.asarray(box[:2]) / self.ppc).astype(int)
                x1, y1 = np.ceil(np.asarray(box[2:]) / self.ppc).astype(int)
                footprint = valid[max(0, y0):y1, max(0, x0):x1]
                if not footprint.size or not footprint.all():
                    return False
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
        Split a string into (glyph, font) pairs, synthesising small caps and
        giving each glyph the first face in its chain that carries it.

        Pillow has no small-caps feature and the faces we can rely on have no SC
        cut, so it is built by hand: initials at full size, the rest uppercase
        at roughly three-quarters. Faked small caps are a real convention on
        maps, not a workaround — they are what lets a physical name read as
        quieter than a political one set at the same measure.
        """
        if small is None:
            runs = [(ch, font) for ch in s]
        else:
            runs = []
            at_word_start = True
            for ch in s:
                if ch.isspace():
                    runs.append((ch, font))
                    at_word_start = True
                    continue
                runs.append((ch.upper(), font if at_word_start else small))
                at_word_start = False
        return self._fallback_runs(runs)

    def _fallback_runs(self, runs):
        """Pick the first face in each primary face's chain that has the glyph."""
        faces = {}
        out = []
        for ch, face in runs:
            key = (getattr(face, "path", None), getattr(face, "size", None),
                   getattr(face, "index", 0))
            chain = faces.get(key)
            if chain is None:
                chain = fallback_fonts(face)
                faces[key] = chain
            chosen = face
            if not font_covers(face, ch):
                chosen = next((candidate for candidate in chain
                               if font_covers(candidate, ch)), face)
            out.append((ch, chosen))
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
        # Before giving a name up, a cartographer breaks it: two shorter lines
        # fit where one long one does not. Tried only after every size on one
        # line has failed, so a name that fits is set exactly as it was.
        stacked = self._stacked_area(cands, s, fonts, fill=fill, halo=halo, halo_w=halo_w,
                                     pad=pad, want=want, wet_max=wet_max, on=on, on_min=on_min)
        if stacked:
            self._keep(stacked, key or s, (want, wet_max, on, on_min))
            self.stacked.append(key or s)
            return stacked[0]
        self._drop(key or s, "no clear box on its own ground")
        return False

    @staticmethod
    def _two_lines(s):
        """The split of a name into two lines whose lengths are most even."""
        words = s.split()
        if len(words) < 2:
            return None
        best = None
        for cut in range(1, len(words)):
            first, second = " ".join(words[:cut]), " ".join(words[cut:])
            score = abs(len(first) - len(second))
            if best is None or score < best[0]:
                best = (score, first, second)
        return best[1], best[2]

    def _stacked_area(self, cands, s, fonts, *, fill, halo, halo_w, pad, want,
                      wet_max, on, on_min):
        lines = self._two_lines(s)
        if lines is None:
            return None
        for font, track, small in self._ladder(fonts):
            runs = [self._runs(self._track(line.upper() if track else line, track), font, small)
                    for line in lines]
            fh = float(getattr(font, "size", 12))
            step = fh * 1.1
            best = None
            for cx, cy in cands:
                for dx, dy in AREA_SLIDES:
                    x, y = cx + dx * fh * 1.15, cy + dy * fh * 1.30
                    spots = [(x, y - step / 2), (x, y + step / 2)]
                    boxes = [self._layout_box(xy, row, font, halo_w) for xy, row in zip(spots, runs)]
                    if not all(self._in_frame(box, pad) for box in boxes) or not self._clear(boxes, pad):
                        continue
                    if not self._acceptable(boxes, want, wet_max, on, on_min):
                        continue
                    score = self._busyness(boxes) + (abs(dx) * 1.0 + abs(dy) * 1.4) * 8.0
                    if best is None or score < best[0]:
                        best = (score, spots, boxes, runs)
                if best is not None:
                    break
            if best is not None:
                _, spots, boxes, rows = best
                for xy, row in zip(spots, rows):
                    self._ink_runs(xy, row, fill, halo, halo_w)
                return boxes
        return None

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
        fallback = any(not font_covers(font, ch) for ch in s)
        x, y = xy
        for ring, mul in enumerate((1.0, 1.85, 2.9)):
            if ring and leader is None:
                break
            for ox, oy, anchor in POINT_OFFSETS:
                px = x + ox * radius * mul
                py = y + oy * radius * mul
                try:
                    box = (fallback_text_bbox(self.d, (px, py), s, font, anchor=anchor)
                           if fallback else self.d.textbbox((px, py), s, font=font, anchor=anchor))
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
                if fallback:
                    if halo is not None:
                        draw_fallback_text(self.d, (px, py), s, font, halo, anchor=anchor,
                                           stroke_width=halo_w, stroke_fill=halo)
                    draw_fallback_text(self.d, (px, py), s, font, fill, anchor=anchor)
                else:
                    if halo is not None:
                        self.d.text((px, py), s, font=font, anchor=anchor, fill=halo,
                                    stroke_width=halo_w, stroke_fill=halo)
                    self.d.text((px, py), s, font=font, anchor=anchor, fill=fill)
                self._keep([box], key or s, (want, wet_max, None, 0.0))
                return box
        # A long town name is broken before it is given up, as an area's is:
        # two shorter lines beside the symbol fit where one long one does not.
        stacked = self._stacked_point(xy, s, font, fill=fill, halo=halo, radius=radius,
                                      halo_w=halo_w, pad=pad, want=want, wet_max=wet_max,
                                      leader=leader)
        if stacked:
            self._keep(stacked, key or s, (want, wet_max, None, 0.0))
            self.stacked.append(key or s)
            return stacked[0]
        self._drop(key or s, "no clear box beside its symbol")
        return False

    #: How each of POINT_OFFSETS' anchors sets a name of two lines: the
    #: anchor of each line, and where the first line's anchor stands from
    #: the point in line steps (the second is one step below it). Beside the
    #: symbol the lines are ranged to it; above or below it they are centred.
    _STACKED_ANCHORS = {"lm": ("lm", -0.5), "rm": ("rm", -0.5),
                        "ms": ("ms", -1.0), "mt": ("mt", 0.0)}

    def _stacked_point(self, xy, s, font, *, fill, halo, radius, halo_w, pad, want,
                       wet_max, leader):
        lines = self._two_lines(s)
        if lines is None:
            return None
        fallback = any(not font_covers(font, ch) for line in lines for ch in line)
        x, y = xy
        step = float(getattr(font, "size", 12)) * 1.1
        for ring, mul in enumerate((1.0, 1.85, 2.9)):
            if ring and leader is None:
                break
            for ox, oy, anchor in POINT_OFFSETS:
                line_anchor, first = self._STACKED_ANCHORS[anchor]
                px = x + ox * radius * mul
                py = y + oy * radius * mul
                spots = [(px, py + first * step), (px, py + (first + 1.0) * step)]
                try:
                    boxes = [(fallback_text_bbox(self.d, at, line, font,
                                                 anchor=line_anchor)
                              if fallback else self.d.textbbox(at, line, font=font,
                                                               anchor=line_anchor))
                             for at, line in zip(spots, lines)]
                except Exception:
                    return None
                boxes = [(b[0] - halo_w, b[1] - halo_w, b[2] + halo_w, b[3] + halo_w)
                         for b in boxes]
                if not all(self._in_frame(box, pad) for box in boxes) or not self._clear(boxes, pad):
                    continue
                if not self._acceptable(boxes, want, wet_max, None, 0.0):
                    continue
                if ring:
                    self.d.line((x + ox * radius * 0.45, y + oy * radius * 0.45,
                                 px - ox * radius * 0.2, py - oy * radius * 0.2),
                                fill=leader, width=1)
                for at, line in zip(spots, lines):
                    if fallback:
                        if halo is not None:
                            draw_fallback_text(self.d, at, line, font, halo,
                                               anchor=line_anchor, stroke_width=halo_w,
                                               stroke_fill=halo)
                        draw_fallback_text(self.d, at, line, font, fill,
                                           anchor=line_anchor)
                    else:
                        if halo is not None:
                            self.d.text(at, line, font=font, anchor=line_anchor, fill=halo,
                                        stroke_width=halo_w, stroke_fill=halo)
                        self.d.text(at, line, font=font, anchor=line_anchor, fill=fill)
                return boxes
        return None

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

    def fixed(self, xy, s, fonts, angle=0.0, *, fill, halo, halo_w=3,
              anchor="centre", key=""):
        """Set a name where it is told to, whatever is already there.

        For the author's own placement (a name moved or turned on the Atlas
        screen) and for a name that must appear -- a capital, or one marked
        "always show" -- when no clear room was found. The first size on
        the ladder is used; the block is only shifted to stay inside the
        neat line. ``anchor`` ``"left"`` hangs the block off ``xy`` as a
        point label does, ``"centre"`` centres it there. Never drops.
        """
        if not s:
            return False
        font, track, small = self._ladder(fonts)[0]
        txt = self._track(s.upper() if track else s, track)
        lay = self._compose(self._runs(txt, font, small), fill, halo, halo_w)
        if angle:
            lay = lay.rotate(float(angle), expand=True, resample=Image.BICUBIC)
        x, y = xy
        if anchor == "left":
            x += lay.width / 2
        m = self.margin + 1
        x = min(max(x, m + lay.width / 2), self.W - m - lay.width / 2)
        y = min(max(y, m + lay.height / 2), self.H - m - lay.height / 2)
        box = (x - lay.width / 2, y - lay.height / 2,
               x + lay.width / 2, y + lay.height / 2)
        self._keep([box], key or s)
        self._deferred.append((lay, int(box[0]), int(box[1])))
        return box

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
        held = self.extent.get(key)
        for b in boxes:
            held = (tuple(b) if held is None else
                    (min(held[0], b[0]), min(held[1], b[1]),
                     max(held[2], b[2]), max(held[3], b[3])))
        self.extent[key] = held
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
                "dropped": list(self.dropped), "stacked": list(self.stacked)}
