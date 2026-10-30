"""The course a solved river takes across the map: one model for every sheet.

Hydrology routes water cell to cell, so a reach is a chain of cell centres
that turns only in eighths of a circle. Drawn as it is, a river is a
wiring diagram: straight legs, hard corners, tributaries meeting head-on.
Real rivers bend at every scale, wander widest where they run flat and
carry the most water, and join their trunk tangentially.

This module turns a reach's cells and the hydrology's own measurements
(morphology, sinuosity, confinement, discharge) into a continuous course:
a smooth spline through the routed cells, a wander made of several
wavelengths whose amplitude the physics allows, kept on land and out of
standing water, arriving and leaving along the tangent of the reaches it
connects to. The course starts and ends exactly on the routed cell centres,
so the network's topology, every export, and every reading that looks up a
cell stay true. The same function serves the live simulation, the saved
graph a redraw rebuilds from, the vector sheet and the atlas plates.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: Samples along the course per routed cell: enough for a smooth stroke at
#: four times the grid without a polyline showing its joints.
SAMPLES_PER_CELL = 6

# Derived artwork only; native water routing and portable paths are unchanged.
# 3: a bend that would climb is eased toward its leg, and a diagonal leg's
# bend is pinned to its cells' shared corner, before the leg is drawn straight.
# 4: the course is drawn through the routed cells eased toward their
# neighbours (``_drawn_anchors``), not through their centres.
# 5: a reach's ends are eased too, along the river they lie on, the same
# point for every reach meeting there (``courses_for_reaches``).
GEOMETRY_MODEL_VERSION = 5

#: The most the wander's waves together may turn a course, in radians a
#: cell (about 17 degrees; ``_wander``).
MAX_WANDER_TURN = 0.3

#: How far a course may be drawn off a routed cell's centre, in cells along
#: each axis, where it is eased toward its neighbours: inside the cell.
ANCHOR_SHIFT_CELLS = 0.42

#: Passes of the 1-2-1 average that ease the routed cells toward their
#: neighbours (``_drawn_anchors``); a reach is eased with this many cells
#: of its river above and below it.
EASING_PASSES = 2

#: How far a wander may swing a channel from its routed cell centre, in
#: cells, before the physics scales it down. A reach never leaves the cells
#: hydrology gave it by more than this, whatever its morphology.
MAX_SWING_CELLS = 0.85

#: Where a leg's bend would carry the drawn course over higher ground, the
#: bend is tried again at these shares of its offset from the straight leg
#: before the leg is drawn straight.
EASED_BEND_SHARES = (0.6, 0.35, 0.15)


def _unwrap(columns: np.ndarray, width: int) -> np.ndarray:
    """Columns as a continuous run across the seam."""
    x = columns.astype(float) + 0.5
    for index in range(1, len(x)):
        delta = x[index] - x[index - 1]
        if delta > width / 2:
            x[index:] -= width
        elif delta < -width / 2:
            x[index:] += width
    return x


def _catmull_rom(points: np.ndarray, samples: int, *,
                 entry: Optional[np.ndarray] = None,
                 exit_: Optional[np.ndarray] = None) -> np.ndarray:
    """A centripetal Catmull-Rom spline through the points, densified.

    ``entry`` and ``exit_`` are unit tangents at the two ends when a
    neighbouring reach says which way the water arrives or leaves; without
    them the end tangents follow the first and last legs. Vectorised over
    every segment at once: a world has thousands of reaches to redraw.
    """
    n = len(points)
    if n < 2:
        return points.copy()
    first_leg = points[1] - points[0]
    last_leg = points[-1] - points[-2]
    before = points[0] - (entry * np.linalg.norm(first_leg) if entry is not None else first_leg)
    after = points[-1] + (exit_ * np.linalg.norm(last_leg) if exit_ is not None else last_leg)
    extended = np.vstack([before, points, after])
    p0 = extended[:-3]
    p1 = extended[1:-2]
    p2 = extended[2:-1]
    p3 = extended[3:]
    # Centripetal knots: no cusps or loops on tight turns.
    d01 = np.sqrt(np.maximum(np.linalg.norm(p1 - p0, axis=1), 1e-9))
    d12 = np.sqrt(np.maximum(np.linalg.norm(p2 - p1, axis=1), 1e-9))
    d23 = np.sqrt(np.maximum(np.linalg.norm(p3 - p2, axis=1), 1e-9))
    t0 = np.zeros_like(d01)
    t1 = t0 + d01
    t2 = t1 + d12
    t3 = t2 + d23
    u = np.linspace(0.0, 1.0, samples + 1)[1:]                      # (S,)
    t = t1[:, None] + (t2 - t1)[:, None] * u[None, :]               # (N, S)

    def lerp(a, b, ta, tb):
        weight = ((t - ta[:, None]) / np.maximum((tb - ta)[:, None], 1e-9))[..., None]
        return a[:, None, :] * (1.0 - weight) + b[:, None, :] * weight

    a1 = lerp(p0, p1, t0, t1)
    a2 = lerp(p1, p2, t1, t2)
    a3 = lerp(p2, p3, t2, t3)

    def blend(a, b, ta, tb):
        weight = ((t - ta[:, None]) / np.maximum((tb - ta)[:, None], 1e-9))[..., None]
        return a * (1.0 - weight) + b * weight

    b1 = blend(a1, a2, t0, t2)
    b2 = blend(a2, a3, t1, t3)
    curve = blend(b1, b2, t1, t2)                                     # (N, S, 2)
    return np.vstack([points[:1], curve.reshape(-1, 2)])


def wander_amplitude(attributes: Mapping[str, Any], *, meander_scale: float = 1.0,
                     length_cells: float = 10.0) -> float:
    """How far, in cells, this reach may swing from its routed line.

    Read from what hydrology measured: the sinuosity it deemed physically
    possible, how confined the valley is, and the channel's morphology. A
    confined mountain torrent barely swings; a mature lowland meanderer
    swings most. Short reaches swing less, since they have no room to.
    """
    sinuosity = float(attributes.get("sinuosity_target", 1.0) or 1.0)
    confinement = float(np.clip(float(attributes.get("confinement", 0.5) or 0.0), 0.0, 1.0))
    morphology = str(attributes.get("morphology", "") or "")
    reach = np.clip((sinuosity - 1.0) / 0.55, 0.0, 1.0)
    freedom = 1.0 - 0.75 * confinement
    kind = {"meandering": 1.0, "wandering": 0.8, "anastomosing": 0.9,
            "braided": 0.45, "confined": 0.18}.get(morphology, 0.6)
    room = float(np.clip(length_cells / 4.0, 0.25, 1.0))
    return float(np.clip(MAX_SWING_CELLS * reach * freedom * kind * room * float(meander_scale),
                         0.0, MAX_SWING_CELLS * max(float(meander_scale), 0.0)))


def course_seed(path_cells: Sequence[int]) -> int:
    """A reach's own seed: its first and last cells.

    It was the reach's id, which is its place in the world's list: a reach
    gained or lost anywhere renumbered the rest and redrew every river after
    it, so a local rebuild moved the bends of rivers a continent away.
    """
    cells = np.asarray(path_cells, dtype=np.int64).ravel()
    if not cells.size:
        return 0
    return int(cells[0]) * 1_000_003 + int(cells[-1])


def _wander(distance: np.ndarray, amplitude: float, confinement: float,
            seed: int) -> np.ndarray:
    """A deterministic, organic offset along the course.

    Three wavelengths that are not multiples of one another: the valley's
    long swing, the bend within it, and a little ripple, each seeded from
    where the reach runs (:func:`course_seed`) so the same river is the same
    river on every sheet, and after any rebuild that leaves it where it was.

    Together the waves bend the course by at most ``MAX_WANDER_TURN`` a
    cell, each its share: a wave of amplitude a and wavelength L turns it by
    a (2 pi / L)^2 a cell. The bend and ripple (two cells and one, for a
    confined reach) turned it by a radian and more, back and forth, a
    zigzag of one kink a cell, most plainly on a Quick world's 53 km cells.
    """
    if amplitude <= 0.0 or distance.size == 0:
        return np.zeros_like(distance)
    rng = np.random.default_rng(int(seed) * 7919 + 17)
    phases = rng.uniform(0.0, 2.0 * math.pi, 3)
    long_wave = 5.0 + 9.0 * (1.0 - confinement)
    waves = ((1.0, long_wave), (0.42, long_wave / 2.618), (0.16, long_wave / 6.1))
    offset = np.zeros_like(distance)
    for (weight, wavelength), phase in zip(waves, phases):
        number = 2.0 * math.pi / wavelength
        share = weight / 1.58
        reach = share * min(amplitude, MAX_WANDER_TURN / (number * number))
        offset += reach * np.sin(distance * number + phase)
    return offset


def reach_course(path_cells: Sequence[int], width: int, height: int, *,
                 attributes: Optional[Mapping[str, Any]] = None,
                 land: Optional[np.ndarray] = None,
                 water: Optional[np.ndarray] = None,
                 lake: Optional[np.ndarray] = None,
                 elevation: Optional[np.ndarray] = None,
                 diagnostics: Optional[Dict[str, Any]] = None,
                 _terrain=None,
                 _blocked=False,
                 flow_angle: Optional[np.ndarray] = None,
                 dlon_km: Optional[np.ndarray] = None,
                 dlat_km: float = 1.0,
                 meander_scale: float = 1.0,
                 entry_tangent: Optional[Sequence[float]] = None,
                 exit_tangent: Optional[Sequence[float]] = None,
                 before_cells: Sequence[int] = (),
                 after_cells: Sequence[int] = (),
                 start_shift: Optional[Sequence[float]] = None,
                 end_shift: Optional[Sequence[float]] = None,
                 samples_per_cell: int = SAMPLES_PER_CELL) -> np.ndarray:
    """The continuous course of one reach, as (x, y) in cell units.

    ``path_cells`` are flat cell indices in routing order. The result starts
    and ends on the first and last cell centres; x is wrapped into
    ``[0, width)`` and y clipped to the sheet. ``land`` and ``water`` (sea
    or standing water) keep the wander off ground a river cannot cross;
    the final cell may itself be water, the mouth, and is left alone.

    ``before_cells`` and ``after_cells`` are up to two cells of the river
    above and below the reach, and ``start_shift`` and ``end_shift`` where
    its first and last cells are drawn off their centres (cell units): the
    reach is eased as part of that river (``_drawn_anchors``), and every
    reach meeting at a cell is drawn through the same point there.
    """
    if diagnostics is not None:
        diagnostics["terrain_fallback"] = False
        diagnostics["terrain_fallback_legs"] = 0
    attributes = dict(attributes or {})
    if elevation is not None:
        # Portable graph attributes use six decimal places; native archive
        # angles use float32. Live and saved artwork must make the same decision.
        for key in ("sinuosity_target", "confinement"):
            if key in attributes: attributes[key] = round(float(attributes[key]), 6)
        if flow_angle is not None:
            flow_angle = np.asarray(flow_angle, dtype=np.float32)
    path = np.asarray(path_cells, dtype=np.int64)
    if path.size == 0:
        return np.zeros((0, 2), dtype=float)
    rows, columns = np.divmod(path, int(width))
    x = _unwrap(columns, int(width))
    y = rows.astype(float) + 0.5
    centres = np.column_stack((x, y))
    if len(centres) < 2:
        return np.column_stack((np.mod(x, width), y))

    entry = _unit(entry_tangent)
    exit_ = _unit(exit_tangent)
    if entry is None and flow_angle is not None:
        entry = _flow_tangent(flow_angle, path[0], rows[0], columns[0], dlon_km, dlat_km)
    if exit_ is None and flow_angle is not None:
        exit_ = _flow_tangent(flow_angle, path[-1], rows[-1], columns[-1], dlon_km, dlat_km)
    samples = max(2, int(samples_per_cell))
    first, last = centres[:-1], centres[1:]
    if np.any((first[:, 1] == last[:, 1]) & ((first[:, 1] == .5) | (first[:, 1] == height-.5))
              & (np.abs(last[:, 0]-first[:, 0]) > 1.5)):
        samples = max(3, samples)
    # Sea and standing water, as one mask: ``courses_for_reaches`` builds it
    # once for every reach it draws.
    blocked = None
    if land is not None or water is not None:
        blocked = (_blocked_mask(width, height, land, water) if _blocked is False
                   else _blocked)
    terrain = None
    if elevation is not None:
        terrain = _terrain if _terrain is not None else _terrain_fields(elevation, land, water if lake is None else lake)
        if terrain[0].shape != (height, width):
            raise ValueError("River artwork terrain must match its native grid")
    anchors = _drawn_anchors(centres, height,
                             before=_context(before_cells, width, centres[0]),
                             after=_context(after_cells, width, centres[-1]),
                             start_shift=start_shift, end_shift=end_shift)
    points = _catmull_rom(anchors, samples, entry=entry, exit_=exit_)
    points = _ease_ends(points, samples, entry=entry, exit_=exit_)
    if land is not None or water is not None:
        # A spline through two diagonal cells can cut the corner through the
        # sea; where it does, that stretch follows the straight leg instead.
        chord = _drawn_legs(anchors, centres, samples, width, height)
        if chord.shape == points.shape:
            points = _prefer_dry(points, chord, width, height, blocked)

    if len(points) >= 4:
        segments = np.linalg.norm(np.diff(points, axis=0), axis=1)
        distance = np.concatenate(([0.0], np.cumsum(segments)))
        total = float(distance[-1]) if distance[-1] > 0 else 1.0
        confinement = float(np.clip(float(attributes.get("confinement", 0.5) or 0.0), 0.0, 1.0))
        amplitude = wander_amplitude(attributes, meander_scale=meander_scale,
                                     length_cells=total)
        if amplitude > 0.0:
            direction = np.gradient(points, axis=0)
            norms = np.maximum(np.linalg.norm(direction, axis=1), 1e-9)
            normal = np.column_stack((-direction[:, 1] / norms, direction[:, 0] / norms))
            # Pinned at both ends: the course leaves and arrives on the
            # routed cell centres the network is built from. The swing comes
            # in over ``ease`` cells, and no faster than ``MAX_WANDER_TURN``
            # allows (a smoothstep over e cells turns a swing a by 6 a / e^2):
            # most reaches run two or three cells between junctions, and a
            # full swing in and out of each drew an S-bend at every one.
            ease = min(3.0, total * 0.5)
            amplitude = min(amplitude, MAX_WANDER_TURN * ease * ease / 6.0)
            offset = _wander(distance, amplitude, confinement, course_seed(path_cells))
            taper = np.clip(np.minimum(distance, total - distance) / max(ease, 1e-6), 0.0, 1.0)
            taper = taper * taper * (3.0 - 2.0 * taper)
            offset = offset * taper
            if land is not None or water is not None:
                offset = _keep_on_land(points, normal, offset, width, height, blocked)
            points = points + normal * offset[:, None]

    if terrain is not None:
        # Pin every routed cell, then constrain each leg independently. A bad
        # bend has no authority to move the neighbouring valid legs or erase
        # a native channel. This also keeps adjoining fallbacks continuous.
        points[::samples] = anchors
        fallback_legs = 0
        for i in range(len(centres)-1):
            span = slice(i*samples, (i+1)*samples+1)
            a, b = centres[i:i+2]
            polar = (a[1] == b[1] and a[1] in (.5, height-.5)
                     and abs(b[0]-a[0]) > 1.5)
            if not polar and not _course_climbs_prepared(points[span], *terrain):
                continue
            chord = _drawn_legs(anchors[i:i+2], centres[i:i+2], samples, width, height)
            if not polar:
                # A bend that climbs is eased toward its leg, not replaced by
                # it: a third of the routed legs went ruled straight, and the
                # course read as a polyline of hard corners.
                # A diagonal leg crosses between its two cells at their
                # shared corner; any bend there passes through a third cell,
                # usually higher, so a diagonal bend is pinned to the corner
                # and kept within the leg's own two cells.
                bend = points[span] - chord
                if a[0] != b[0] and a[1] != b[1]:
                    bend = bend * np.abs(1.0 - 2.0 * np.linspace(0.0, 1.0, samples + 1))[:, None]
                for share in EASED_BEND_SHARES:
                    trial = chord + bend * share
                    if not _course_climbs_prepared(trial, *terrain):
                        points[span] = trial
                        break
                else:
                    points[span] = chord
                    fallback_legs += 1
                continue
            points[span] = chord
            fallback_legs += 1
        if diagnostics is not None:
            diagnostics["terrain_fallback"] = bool(fallback_legs)
            diagnostics["terrain_fallback_legs"] = fallback_legs

    points[:, 0] = np.mod(points[:, 0], width)
    points[:, 1] = np.clip(points[:, 1], 0.0, float(height))
    return points


def _context(cells, width, near):
    """Cell centres of ``cells`` unwrapped to lie beside the point ``near``."""
    if cells is None or not len(cells):
        return np.zeros((0, 2))
    rows, columns = np.divmod(np.asarray(cells, dtype=np.int64), int(width))
    x = columns.astype(float) + 0.5
    x = x + np.round((near[0] - x) / width) * width
    return np.column_stack((x, rows.astype(float) + 0.5))


def junction_shift(window, at, height):
    """Where the cell at ``window[at]`` is drawn off its centre, eased along
    the cells of ``window`` (centres, cell units) as ``_drawn_anchors``
    eases a reach's interior; zero on a top or bottom row."""
    window = np.asarray(window, dtype=float)
    if window[at, 1] in (0.5, height - 0.5) or not 0 < at < len(window) - 1:
        return np.zeros(2)
    eased = window.copy()
    for _ in range(EASING_PASSES):
        eased[1:-1] = 0.25 * eased[:-2] + 0.5 * eased[1:-1] + 0.25 * eased[2:]
    return np.clip(eased[at] - window[at], -ANCHOR_SHIFT_CELLS, ANCHOR_SHIFT_CELLS)


def _drawn_anchors(centres, height, *, before=None, after=None, start_shift=None,
                   end_shift=None):
    """The points a course is drawn through: the routed cells' centres eased
    toward their neighbours.

    A channel heading between two grid directions is routed as alternating
    steps (east, north-east, east, north-east), and a spline through the
    cell centres drew that as a zigzag, one kink a cell; on a Quick world's
    53 km cells it read as a sawtooth. Each interior centre is moved toward
    the mean of its neighbours (two passes of a 1-2-1 average), by no more
    than ``ANCHOR_SHIFT_CELLS`` along either axis, so it stays inside its
    own cell, and the course follows the heading the steps average to. Its
    two ends, which join it to the reaches it meets, stay on their centres,
    as do the cells of a top or bottom row, whose legs meet at the pole.

    Most reaches run two or three cells between junctions, so with their
    ends on the centres a Quick world's zigzag stayed at every junction.
    Given the river's cells above and below (``before``, ``after``, up to
    two each) the reach is eased as part of that river, and its ends are
    drawn where ``start_shift`` and ``end_shift`` put them: the shift its
    junction takes along the river through it (``junction_shift``), the
    same for every reach that meets there.
    """
    before = np.zeros((0, 2)) if before is None else np.asarray(before, dtype=float)
    after = np.zeros((0, 2)) if after is None else np.asarray(after, dtype=float)
    if len(centres) + len(before) + len(after) < 3:
        return centres.copy()
    eased = np.vstack((before, centres, after))
    for _ in range(EASING_PASSES):
        eased[1:-1] = 0.25 * eased[:-2] + 0.5 * eased[1:-1] + 0.25 * eased[2:]
    eased = eased[len(before):len(before) + len(centres)]
    shift = np.clip(eased - centres, -ANCHOR_SHIFT_CELLS, ANCHOR_SHIFT_CELLS)
    shift[0] = 0.0 if start_shift is None else start_shift
    shift[-1] = 0.0 if end_shift is None else end_shift
    shift[(centres[:, 1] == 0.5) | (centres[:, 1] == height - 0.5)] = 0.0
    return centres + shift


def _drawn_legs(anchors, centres, samples, width, height):
    """Each leg from anchor to anchor, ``samples`` to a leg, kept in its two
    cells: a leg between side-by-side cells runs straight (the two cells
    make one rectangle, and each anchor lies in its own), a diagonal leg by
    the corner its cells share, as the routed leg crosses it. So the legs
    visit the cells the routed legs do and no others, and a course that
    falls back to them crosses no ground, sea or lake the routing does not.
    Legs on a top or bottom row meet at the pole (``_native_chords``).
    """
    t = np.linspace(0.0, 1.0, samples + 1)[1:, None]
    parts = [anchors[:1]]
    for i in range(len(anchors) - 1):
        a, b = anchors[i], anchors[i + 1]
        ca, cb = centres[i], centres[i + 1]
        if ca[1] == cb[1] and ca[1] in (.5, height - .5) and abs(cb[0] - ca[0]) > 1.5:
            parts.append(_native_chords(centres[i:i + 2], samples, width, height)[1:])
            continue
        if ca[0] != cb[0] and ca[1] != cb[1]:
            corner = 0.5 * (ca + cb)
            leg = np.where(t <= 0.5, a + (corner - a) * (2.0 * t),
                           corner + (b - corner) * (2.0 * t - 1.0))
        else:
            leg = a + (b - a) * t
        parts.append(leg)
    return np.vstack(parts)


def _native_chords(centres, samples, width, height):
    """Ordered native legs, with reflected polar neighbours meeting the pole.

    All longitudes at y=0/height represent one point. A planar chord between
    opposite cells on a polar row instead cuts across unrelated row terrain.
    Keep the same sample count while the leg approaches/leaves that boundary.
    """
    parts = [centres[:1]]
    t = np.linspace(0., 1., samples+1)[1:]
    for a, b in zip(centres[:-1], centres[1:]):
        leg = a+(b-a)*t[:,None]
        polar = (a[1] == b[1] and a[1] in (.5, height-.5)
                 and abs(b[0]-a[0]) > 1.5)
        if polar:
            boundary = 0. if a[1] == .5 else float(height)
            for i, fraction in enumerate(t):
                if fraction < .5:
                    leg[i] = [a[0], a[1]+(boundary-a[1])*2*fraction]
                elif fraction == .5:
                    leg[i] = [a[0], boundary]
                else:
                    leg[i] = [b[0], boundary+(b[1]-boundary)*(2*fraction-1)]
            # Use two samples on the singular boundary so no interior segment
            # connects distant longitudes across unrelated top-row ground.
            middle = max(0, samples//2-1)
            leg[middle] = [a[0], boundary]
            if middle+1 < samples: leg[middle+1] = [b[0], boundary]
        parts.append(leg)
    return np.vstack(parts)


def projected_parts(points, width, height, *, split_seam=True, wrap=True):
    """Flat-map parts of one complete course, split at seam and polar frame.

    Two distinct longitudes at the pole identify the same spherical point;
    their boundary connector must never paint a horizontal map-frame river.
    ``wrap=False`` is a map frame with no seam and no poles on its edge (a
    continent's, world/frames.py): points are kept where they are.
    """
    parts, current = [], []
    previous = None
    for x, y in np.asarray(points, float):
        point = (float(x) % width if wrap else float(x), float(y))
        boundary = (wrap and previous is not None and previous[1] == point[1]
                    and point[1] in (0., float(height)) and previous[0] != point[0])
        seam = split_seam and previous is not None and abs(point[0]-previous[0]) > width/2
        if boundary or seam:
            if len(current) >= 2: parts.append(current)
            current = []
        current.append(point)
        previous = point
    if len(current) >= 2: parts.append(current)
    return parts


def course_climbs_terrain(points, elevation, *, land=None, water=None, lake=None):
    """Whether a polyline climbs delivered dry raster ground by over 1 mm.

    Visit every cell interior crossed by each line segment, including cells
    narrower than the drawing sample spacing. Simultaneous corner crossings
    do not visit the two off-diagonal cells. This constrains raster artwork;
    it does not invent a subcell terrain or water-head solution.
    """
    return _course_climbs_prepared(points, *_terrain_fields(elevation, land, water if lake is None else lake))


def _terrain_fields(elevation, land, water):
    z = np.asarray(elevation, dtype=np.float32)
    if z.ndim != 2 or not np.isfinite(z).all():
        raise ValueError("River artwork needs finite native terrain")
    h, w = z.shape
    ground = np.ones(z.shape, bool) if land is None else np.asarray(land, bool)
    wet = np.zeros(z.shape, bool) if water is None else np.asarray(water, bool)
    if ground.shape != z.shape or wet.shape != z.shape:
        raise ValueError("River artwork terrain and masks must share a grid")
    return z, ground, wet


def _course_climbs_prepared(points, z, ground, wet):
    h, w = z.shape
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all():
        raise ValueError("River artwork needs finite (x, y) points")
    # Every reach leg is checked here, so the walk runs on Python floats:
    # the same arithmetic, without a NumPy scalar per sample.
    xs, ys = points[:, 0].tolist(), points[:, 1].tolist()
    # Accept wrapped saved geometry as well as the unwrapped live spline.
    for i in range(1, len(xs)):
        dx = xs[i]-xs[i-1]
        if dx > w/2:
            for j in range(i, len(xs)): xs[j] -= w
        elif dx < -w/2:
            for j in range(i, len(xs)): xs[j] += w
    previous = None
    def cell(x, y):
        return (min(h-1, max(0, math.floor(y))), math.floor(x) % w)
    def climbs(current):
        nonlocal previous
        rising = (previous is not None and ground[previous] and ground[current]
                  and not wet[previous] and not wet[current]
                  and float(z[current])-float(z[previous]) > .001)
        previous = current
        return rising
    if len(xs) and climbs(cell(xs[0], ys[0])): return True
    for ax, ay, bx, by in zip(xs[:-1], ys[:-1], xs[1:], ys[1:]):
        # A segment on a pole is one physical point, not a trip through the
        # neighbouring latitude row. Preserve the previous head across it.
        if ay == by and ay in (0., float(h)):
            continue
        dx, dy = bx-ax, by-ay
        times = [0., 1.]
        for start, stop, step in ((ax, bx, dx), (ay, by, dy)):
            if abs(step) < 1e-14: continue
            low, high = sorted((start, stop))
            for boundary in range(math.floor(low)+1, math.ceil(high)):
                t = (boundary-start)/step
                if 0 < t < 1: times.append(t)
        # Coalesce only floating-point corner slivers within coordinate ULPs.
        times = sorted(times)
        unique = [times[0]]
        # Coordinate-ULP bound, not a metre-height exemption. Intersections
        # closer than representable coordinate precision share one corner.
        tolerance = 4*math.ulp(max(1., abs(ax), abs(ay), abs(bx), abs(by))) / max(abs(dx), abs(dy), 1e-14)
        for value in times[1:]:
            if value-unique[-1] > tolerance: unique.append(value)
        times = unique
        for left, right in zip(times[:-1], times[1:]):
            middle = (left+right)/2
            if climbs(cell(ax+dx*middle, ay+dy*middle)): return True
    if len(xs) and climbs(cell(xs[-1], ys[-1])): return True
    return False


def _hermite(p0: np.ndarray, m0: np.ndarray, p1: np.ndarray, m1: np.ndarray,
             count: int) -> np.ndarray:
    """``count`` points from p0 to p1 with the given end tangents, p0 excluded."""
    t = np.linspace(0.0, 1.0, count + 1)[1:, None]
    t2, t3 = t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * p0 + (t3 - 2 * t2 + t) * m0
            + (-2 * t3 + 3 * t2) * p1 + (t3 - t2) * m1)


def _ease_ends(points: np.ndarray, samples: int, *,
               entry: Optional[np.ndarray], exit_: Optional[np.ndarray]) -> np.ndarray:
    """Redraw the first and last legs so the course truly leaves and arrives
    along the tangents its neighbours set: a tributary sweeps into its trunk
    rather than striking it square, and a trunk sets off the way its main
    feeder was flowing."""
    out = points.copy()
    n = len(out)
    if n < 2 * samples + 2:
        return out
    if exit_ is not None:
        p0 = out[-samples - 1]
        p1 = out[-1]
        leg = float(np.linalg.norm(p1 - p0))
        m0 = (out[-samples - 1] - out[-samples - 2]) * samples
        m1 = exit_ * leg * 1.8
        out[-samples:] = _hermite(p0, m0, p1, m1, samples)
    if entry is not None:
        p0 = out[0]
        p1 = out[samples]
        leg = float(np.linalg.norm(p1 - p0))
        m0 = entry * leg * 1.8
        m1 = (out[samples + 1] - out[samples]) * samples
        out[1:samples + 1] = _hermite(p0, m0, p1, m1, samples)
    return out


def _unit(vector: Optional[Sequence[float]]) -> Optional[np.ndarray]:
    if vector is None:
        return None
    array = np.asarray(vector, dtype=float)
    norm = float(np.linalg.norm(array))
    return array / norm if norm > 1e-9 else None


def _flow_tangent(flow_angle: np.ndarray, cell: int, row: int, column: int,
                  dlon_km: Optional[np.ndarray], dlat_km: float) -> Optional[np.ndarray]:
    """The flow bearing at a cell as a sheet-space unit tangent."""
    try:
        theta = float(np.asarray(flow_angle).reshape(-1)[int(cell)])
    except (IndexError, TypeError, ValueError):
        return None
    if not math.isfinite(theta):
        return None
    local_dlon = float(np.asarray(dlon_km)[row, column]) if dlon_km is not None else 1.0
    tx = math.sin(theta) / max(local_dlon, 1e-6)
    ty = -math.cos(theta) / max(float(dlat_km), 1e-6)
    return _unit((tx, ty))


def _blocked_mask(width: int, height: int, land: Optional[np.ndarray],
                  water: Optional[np.ndarray]) -> Optional[np.ndarray]:
    blocked = np.zeros((height, width), dtype=bool)
    if land is not None:
        blocked |= ~np.asarray(land, dtype=bool)
    if water is not None:
        blocked |= np.asarray(water, dtype=bool)
    return blocked if blocked.any() else None


def _cells_under(points: np.ndarray, width: int, height: int) -> Tuple[np.ndarray, np.ndarray]:
    cols = np.mod(np.floor(points[:, 0]).astype(np.int64), width)
    rows = np.clip(np.floor(points[:, 1]).astype(np.int64), 0, height - 1)
    return rows, cols


def _prefer_dry(points: np.ndarray, chord: np.ndarray, width: int, height: int,
                blocked: Optional[np.ndarray]) -> np.ndarray:
    """Spline samples that landed on sea or a lake take the chord's place."""
    if blocked is None or len(points) < 3:
        return points
    rows, cols = _cells_under(points, width, height)
    wet = blocked[rows, cols]
    wet[0] = wet[-1] = False
    if not wet.any():
        return points
    out = points.copy()
    out[wet] = chord[wet]
    return out


def _keep_on_land(points: np.ndarray, normal: np.ndarray, offset: np.ndarray,
                  width: int, height: int, blocked: Optional[np.ndarray]) -> np.ndarray:
    """Shrink any swing that would carry the channel into sea or a lake."""
    if blocked is None:
        return offset
    out = offset.copy()
    scale = np.ones(len(points))
    interior = np.ones(len(points), dtype=bool)
    interior[0] = interior[-1] = False
    for _ in range(5):
        trial = points + normal * (out * scale)[:, None]
        rows, cols = _cells_under(trial, width, height)
        wet = blocked[rows, cols] & interior
        if not wet.any():
            break
        scale[wet] *= 0.5
    else:
        trial = points + normal * (out * scale)[:, None]
        rows, cols = _cells_under(trial, width, height)
        scale[blocked[rows, cols] & interior] = 0.0
    return out * scale


def _leg_direction(path: np.ndarray, width: int, *, at_start: bool) -> Optional[np.ndarray]:
    """The direction of a reach's first or last leg, seam-safe."""
    path = np.asarray(path, dtype=np.int64)
    if path.size < 2:
        return None
    pair = path[:2] if at_start else path[-2:]
    rows, columns = np.divmod(pair, int(width))
    x = _unwrap(columns, int(width))
    return _unit((x[1] - x[0], float(rows[1] - rows[0])))


def courses_for_reaches(reaches: Iterable[Dict[str, Any]], width: int, height: int, *,
                        land: Optional[np.ndarray] = None,
                        water: Optional[np.ndarray] = None,
                        lake: Optional[np.ndarray] = None,
                        elevation: Optional[np.ndarray] = None,
                        flow_angle: Optional[np.ndarray] = None,
                        dlon_km: Optional[np.ndarray] = None,
                        dlat_km: float = 1.0,
                        meander_scale: float = 1.0,
                        scale: float = 1.0,
                        samples_per_cell: int = SAMPLES_PER_CELL) -> int:
    """Set ``geometry_xy`` on every reach that carries a ``path``.

    A tributary leaves along its own last leg but is asked to arrive along
    the first leg of the reach it joins, and a trunk sets off along the last
    leg of its largest feeder, so confluences read as water joining water
    rather than lines crossing. ``scale`` multiplies the result for a sheet
    drawn larger than the grid. Returns how many reaches were given a course.
    """
    rows = list(reaches)
    terrain = _terrain_fields(elevation, land, water if lake is None else lake) if elevation is not None else None
    if terrain is not None:
        if terrain[0].shape != (height, width):
            raise ValueError("River artwork terrain must match its native grid")
        if flow_angle is not None: flow_angle = np.asarray(flow_angle, dtype=np.float32)
    by_id = {int(reach.get("id", index)): reach for index, reach in enumerate(rows)}
    blocked = _blocked_mask(width, height, land, water)

    def main_feeder(reach):
        feeders = [by_id[int(value)] for value in reach.get("upstream_reaches", []) or []
                   if int(value) in by_id and by_id[int(value)].get("path") is not None]
        if not feeders:
            return None
        return max(feeders, key=lambda row: float(row.get("mean_discharge_m3s", 0.0) or 0.0))

    def river_through(reach):
        """Up to two cells of the river above ``reach`` and below it."""
        main = main_feeder(reach)
        above = [] if main is None else [int(c) for c in np.asarray(main["path"])[-EASING_PASSES - 1:-1]]
        downstream = by_id.get(int(reach.get("downstream_reach", -1)))
        below = ([] if downstream is None or downstream.get("path") is None
                 else [int(c) for c in np.asarray(downstream["path"])[1:EASING_PASSES + 1]])
        return above, below

    # Each junction is drawn at one point, eased along the river through it:
    # the reach leaving it and that reach's largest feeder.
    shifts = {}
    for reach in rows:
        if reach.get("path") is None or len(reach["path"]) < 2:
            continue
        above, _below = river_through(reach)
        if not above:
            continue
        cells = [*above, *[int(c) for c in np.asarray(reach["path"])[:EASING_PASSES + 1]]]
        window = _context(cells, width, _context(cells[len(above):len(above) + 1], width,
                                                 (0.0, 0.0))[0])
        shifts[int(reach.get("id", -1))] = junction_shift(window, len(above), height)
    count = 0
    for reach in rows:
        path = reach.get("path")
        if path is None:
            continue
        path = np.asarray(path, dtype=np.int64)
        if path.size < 2:
            continue
        downstream = by_id.get(int(reach.get("downstream_reach", -1)))
        exit_tangent = (_leg_direction(downstream["path"], width, at_start=True)
                        if downstream is not None and downstream.get("path") is not None else None)
        feeders = [by_id[int(value)] for value in reach.get("upstream_reaches", []) or []
                   if int(value) in by_id and by_id[int(value)].get("path") is not None]
        entry_tangent = None
        if feeders:
            main = max(feeders, key=lambda row: float(row.get("mean_discharge_m3s", 0.0) or 0.0))
            entry_tangent = _leg_direction(main["path"], width, at_start=False)
        diagnostics = {}
        above, below = river_through(reach)
        start_shift = shifts.get(int(reach.get("id", -1)))
        end_shift = (None if downstream is None
                     else shifts.get(int(downstream.get("id", -1))))
        course = reach_course(
            path, width, height, attributes=reach, land=land, water=water, lake=lake,
            elevation=elevation, diagnostics=diagnostics, _terrain=terrain, _blocked=blocked,
            flow_angle=flow_angle, dlon_km=dlon_km, dlat_km=dlat_km,
            meander_scale=meander_scale, entry_tangent=entry_tangent,
            exit_tangent=exit_tangent,
            before_cells=above if start_shift is not None else (),
            after_cells=below if end_shift is not None else (),
            start_shift=start_shift, end_shift=end_shift,
            samples_per_cell=samples_per_cell)
        if scale != 1.0:
            course = course * float(scale)
        reach["geometry_xy"] = course
        reach["geometry_terrain_fallback"] = diagnostics["terrain_fallback"]
        reach["geometry_terrain_fallback_legs"] = diagnostics["terrain_fallback_legs"]
        count += 1
    return count


def walk_receivers(start: int, end: int, receiver: np.ndarray, limit: int, *,
                   alternate: Optional[np.ndarray] = None,
                   channel: Optional[np.ndarray] = None,
                   drainage: Optional[np.ndarray] = None) -> List[int]:
    """The cells from ``start`` to ``end`` along the saved routing.

    A saved world made before the graph recorded every reach's cells still
    holds the routing fields; the channel is read back from them. Where the
    flow splits between two receivers the walk takes the one that is a
    river cell carrying more drainage, which is the channel hydrology drew.
    The walk gives up after ``limit`` steps and returns just the two ends.
    """
    receiver = np.asarray(receiver).reshape(-1)
    second = np.asarray(alternate).reshape(-1) if alternate is not None else None
    is_channel = np.asarray(channel).reshape(-1) if channel is not None else None
    flow = np.asarray(drainage, dtype=float).reshape(-1) if drainage is not None else None
    path = [int(start)]
    cursor = int(start)
    seen = {cursor}
    for _ in range(max(int(limit), 1)):
        if cursor == int(end):
            return path
        candidates = []
        for field in (receiver, second):
            if field is None or not (0 <= cursor < field.size):
                continue
            nxt = int(field[cursor])
            if nxt < 0 or nxt == cursor or nxt in seen:
                continue
            channel_cell = bool(is_channel[nxt]) if is_channel is not None and nxt < is_channel.size else True
            weight = float(flow[nxt]) if flow is not None and nxt < flow.size else 0.0
            candidates.append((channel_cell or nxt == int(end), weight, nxt))
        if not candidates:
            break
        candidates.sort(key=lambda row: (row[0], row[1]), reverse=True)
        cursor = candidates[0][2]
        seen.add(cursor)
        path.append(cursor)
    return path if path[-1] == int(end) else [int(start), int(end)]


def taper_widths(width_start: float, width_end: float, count: int) -> np.ndarray:
    """Stroke widths along a course, widening downstream."""
    if count <= 1:
        return np.asarray([width_end], dtype=float)
    return np.linspace(float(width_start), float(width_end), int(count))
