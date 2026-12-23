"""The course a solved river takes across the map: one model for every sheet.

Hydrology routes water cell to cell, so a reach is a chain of cell centres
that turns only in eighths of a circle. Drawn as it is, a river is a
wiring diagram: straight legs, hard corners, tributaries meeting head-on.
Real rivers bend at every scale, wander widest where they run flat and
carry the most water, and join their trunk tangentially.

This module turns a reach's cells and the hydrology's own measurements
(morphology, sinuosity, confinement, discharge) into a continuous course:
a smooth spline through the routed cells, eased and swung along the whole
river where the ground beside it lets it (``_river_lines``), with the
meanders its sinuosity sets laid along it (``meander_form``), kept on land
and out of standing water, never climbing ground the routing does not,
arriving and leaving along the tangent of the reaches it connects to. The
D8 cells stay the hydrology: the course is drawn and measured, and a
river's head and its mouth stay on their cell centres, so the network's
topology, every export, and every reading that looks up a cell stay true.
The same function serves the live simulation, the saved graph a redraw
rebuilds from, the vector sheet and the atlas plates.
See docs/scientific-evidence/river-routing-2026-10-30/.
"""
from __future__ import annotations

import functools
import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import river_kernel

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
# 6: every routed cell is drawn at one point eased and swung along the whole
# river, past its cells where the ground beside them lets it
# (``_river_lines``), and a reach meanders as its sinuosity sets
# (``meander_form``, ``_meandered``).
# 7: a river entering a lake carries a course across it to the reach that
# leaves it, along the lake's cells and the ground its water runs down
# (``lake_crossing``), for drawings that hide the lake.
# 8: meanders as long as the river is wide, never finer than a sheet shows
# (``meander_form``).
# 9: a tributary that comes beside the river it joins before its junction
# joins it there (``_joined_beside``), not running on alongside it; where
# three or more rivers meet at one point the smaller tributaries join a
# little way down the river they feed (``_staggered_joins``).
# 10: tributaries arrive at a finite angle; the main stem stays tangent.
# 11: ordinary tributaries keep a finite angle to the drawn trunk.
# 12: a terrain-limited join can bend inside its existing junction cell.
# 13: a river draining into a lake runs on to the lake's shore, and a river
# leaving one starts at it (``_meet_lake_shores``): both used to stop on the
# centre of the land cell beside the lake, half a cell or more short of it.
# 14: a lake draining straight into a junction other rivers feed is drawn on
# to it ahead of the reach leaving the junction (``_meet_lake_shores``
# ``keep_start``); every other course is unchanged.
# 15: unconfined lowland reaches expand their meander belt across wide flat
# floodplains, planar/ring sheets sample planar wander fields without spherical
# distortion, and braided/mature meandering reaches carry deterministic
# terrain-checked braid threads and oxbow cutoff arcs (RV1).
GEOMETRY_MODEL_VERSION = 15

#: A tributary's course coming within this many cells of the river it joins
#: (the reach it flows into, or another feeding it) joins it there.
BESIDE_CELLS = 0.6
#: The stretch of a tributary's course before its junction, in cells, that
#: may lie this close: the join itself.
JOIN_REACH_CELLS = 1.5
#: Where three or more rivers meet at one point, each tributary after the
#: largest two joins this much further down the river they feed, in cells.
STAR_SPACING_CELLS = 0.35
#: Leave a five-degree margin for sampled approaches measured under 15°.
_NEAR_PARALLEL_JOIN_COS = math.cos(math.radians(20.0))
_ACUTE_JOIN_COS = math.cos(math.radians(15.0))
_WIDE_JOIN_COS = math.cos(math.radians(55.0))

#: The longest course across a lake and down to the reach leaving it, in
#: routed cells: a long thin lake the map hides is crossed whole (Full seed
#: 60613 holds seven of 41-54 cells, almost all water). Longer crossings are
#: left undrawn.
LAKE_CROSSING_MAX_CELLS = 64
#: How far beyond the two ends a crossing may search, in cells.
LAKE_CROSSING_MARGIN_CELLS = 4
#: What a crossing pays per metre it climbs between two dry cells, in
#: cells of length: 10 m costs one cell. Water leaving a lake runs down.
LAKE_CROSSING_CLIMB_M = 10.0
#: What a step onto standing water costs against one on dry ground: a
#: crossing keeps to the lake while it can.
LAKE_CROSSING_WATER_COST = 0.5

#: How far below a lake's outlet the river leaving it may begin, in routed
#: cells, and still be drawn from the lake's shore: its outflow runs down
#: cells too small to be channels until it gathers one
#: (world/hydrology.py ``_link_reaches_through_lakes``), a few at most.
LAKE_OUTLET_ROUTE_CELLS = 8
#: How far inside the dry cell a river's shore point sits, in cells: a hair,
#: so a drawing that cuts a course at the cells of a lake keeps it.
SHORE_INSET_CELLS = 1e-3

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

#: How far a river's bends may carry its drawn course from its routed
#: cells' centres where the ground beside them lets it (``_river_lines``),
#: in cells: about a cell either side, a valley-scale swing a world sheet
#: shows.
RIVER_SWING_CELLS = 1.1
#: The swing's waves are the channel swing's (world/channel_wander.py)
#: this many times as long, and their own draw of the world's seed.
SWING_STRETCH = 2.0
SWING_STREAM = 2

#: Where a leg's bend would carry the drawn course over higher ground, the
#: bend is tried again at these shares of its offset from the straight leg
#: before the leg is drawn straight.
EASED_BEND_SHARES = (0.6, 0.35, 0.15)

#: How far a meander may swing either side of the river's drawn line, in
#: cells, for the shortest bends; broad loops may swing a share of their
#: length (``MEANDER_BELT``) up to ``MEANDER_ROOM_MAX_CELLS`` (and up to
#: ``MEANDER_FLOODPLAIN_MAX_CELLS`` across wide, unconfined flat floodplains).
MEANDER_ROOM_CELLS = 0.25
MEANDER_ROOM_MAX_CELLS = 0.55
MEANDER_FLOODPLAIN_MAX_CELLS = 0.92
MEANDER_BELT = 0.12
#: A meander is about twelve channel widths long (10-14, Leopold and
#: Wolman 1960): a great river's loops are many times a brook's.
MEANDER_WIDTHS = 12.0
#: The shortest meander drawn, in cells along the valley: 8 pixels on a 4x
#: sheet. Real bends are 1-25 km, finer than most grids' cells, and a sheet
#: drawn at their length (one bend in 0.8 cell, epoch 100) carried them as
#: an even squiggle on every river. Where the grid cannot hold a river's
#: own bends they are drawn generalised, as a map-maker draws them: no
#: shorter than this, a small stream's ``MEANDER_SMALL_CELLS`` long and
#: longer as the channel widens (by its width to ``MEANDER_GROWTH``), up
#: to ``MEANDER_WIDEST_CELLS``, inside the valley-scale swing
#: (``_river_lines``, two and more times as long).
MEANDER_SHOWN_CELLS = 2.0
MEANDER_SMALL_CELLS = 2.6
MEANDER_SMALL_WIDTH_M = 50.0
MEANDER_GROWTH = 0.3
MEANDER_WIDEST_CELLS = 5.5
#: Drawn samples per meander, and the most per cell a meandering reach takes.
MEANDER_SAMPLES_PER_WAVE = 15
MAX_SAMPLES_PER_CELL = 20
#: Below this sinuosity a reach is drawn without meanders: a steep or
#: confined channel's 1.05 is its wander and the spline's own bends.
MIN_MEANDER_SINUOSITY = 1.08
#: Over how many cells a reach's meanders come in from its ends: at least
#: this, and a quarter of a meander.
MEANDER_EASE_CELLS = 0.35
MEANDER_EASE_SHARE = 0.25
#: How near a meander comes to the edge of the routed cells, in cells.
MEANDER_MARGIN_CELLS = 0.04
#: How much a bend's length and its angle vary from bend to bend (the
#: spread of their logarithms).
MEANDER_LENGTH_SPREAD = 0.3
MEANDER_ANGLE_SPREAD = 0.18

def _clip(value: float, low: float, high: float) -> float:
    """``np.clip`` of one number, as NumPy does it (a NaN stays NaN, and a
    tie keeps the bound): a world's courses clip a few numbers a cell, and
    NumPy's call on a scalar costs more than the sum it clips."""
    value = value if value != value or value > low else low
    return value if value != value or value < high else high


@functools.lru_cache(maxsize=64)
def _unit_steps(count: int) -> np.ndarray:
    """``np.linspace(0.0, 1.0, count)``, kept (read-only): the courses ask
    for the same few tens of thousands of times."""
    steps = np.linspace(0.0, 1.0, count)
    steps.flags.writeable = False
    return steps


def _edge_pad(values: np.ndarray, width: int) -> np.ndarray:
    """``np.pad(values, width, mode="edge")`` of a non-empty 1-D array."""
    values = np.asarray(values)
    if values.ndim != 1 or not values.size or width < 0:
        return np.pad(values, width, mode="edge")
    return np.concatenate((np.repeat(values[:1], width), values, np.repeat(values[-1:], width)))


def _gradient(values: np.ndarray) -> np.ndarray:
    """``np.gradient(values, axis=0)`` of float64 values, two or more along
    the axis: central differences halved, one-sided at the ends."""
    values = np.asarray(values)
    if values.dtype != np.float64 or values.ndim < 1 or len(values) < 2:
        return np.gradient(values, axis=0)
    out = np.empty_like(values)
    out[1:-1] = (values[2:] - values[:-2]) / 2.0
    out[0] = values[1] - values[0]
    out[-1] = values[-1] - values[-2]
    return out


def _sine_generated_table():
    """A sine-generated curve (Langbein and Leopold 1966) turns by
    theta0 cos(k s) along its own length s: its sinuosity, 1 / J0(theta0),
    and the half-width of its belt as a share of its wavelength on the
    valley, tabulated by theta0."""
    theta = np.linspace(0.0, 1.55, 156)
    along = np.linspace(0.0, 1.0, 2001)
    direction = theta[:, None] * np.cos(2.0 * np.pi * along[None, :])
    step = along[1] - along[0]
    valley = np.cumsum(np.cos(direction), axis=1) * step
    across = np.cumsum(np.sin(direction), axis=1) * step
    wavelength = valley[:, -1]
    return theta, 1.0 / wavelength, (across.max(axis=1) - across.min(axis=1)) / (2.0 * wavelength)


_THETA, _SINUOSITY, _HALF_WIDTH = _sine_generated_table()


def meander_angle(sinuosity: float) -> float:
    """The bend angle of a sine-generated curve of this sinuosity, radians."""
    return float(np.interp(float(sinuosity), _SINUOSITY, _THETA))


def meander_half_width(theta0: float) -> float:
    """The half-width of a sine-generated curve's belt, in valley wavelengths."""
    return float(np.interp(float(theta0), _THETA, _HALF_WIDTH))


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
    if points.dtype == np.float64:
        # The same knots and blends, compiled (world/river_kernel.py).
        curve = river_kernel.catmull(extended, samples, _unit_steps(samples + 1)[1:])
        if curve is not None:
            return curve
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
    u = _unit_steps(samples + 1)[1:]                                # (S,)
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
    confinement = float(_clip(float(attributes.get("confinement", 0.5) or 0.0), 0.0, 1.0))
    morphology = str(attributes.get("morphology", "") or "")
    reach = _clip((sinuosity - 1.0) / 0.55, 0.0, 1.0)
    freedom = 1.0 - 0.75 * confinement
    kind = {"meandering": 1.0, "wandering": 0.8, "anastomosing": 0.9,
            "braided": 0.45, "confined": 0.18}.get(morphology, 0.6)
    room = float(_clip(length_cells / 4.0, 0.25, 1.0))
    return float(_clip(MAX_SWING_CELLS * reach * freedom * kind * room * float(meander_scale),
                         0.0, MAX_SWING_CELLS * max(float(meander_scale), 0.0)))


def swing_amplitude(attributes: Mapping[str, Any], *, meander_scale: float = 1.0,
                    length_cells: float = 10.0) -> float:
    """How far, in cells, a river's valley-scale bends may swing it
    (``_river_lines``): its meanders are the reach's sinuosity
    (``meander_form``), its swing how free its valley leaves it, whatever
    its sinuosity. A confined torrent swings least; a short river has no
    room to."""
    confinement = float(_clip(float(attributes.get("confinement", 0.5) or 0.0), 0.0, 1.0))
    morphology = str(attributes.get("morphology", "") or "")
    kind = {"meandering": 1.0, "wandering": 0.9, "anastomosing": 0.9,
            "braided": 0.6, "confined": 0.3}.get(morphology, 0.7)
    room = float(_clip(length_cells / 4.0, 0.25, 1.0))
    return float(RIVER_SWING_CELLS * (1.0 - 0.75 * confinement) * kind * room
                 * max(float(meander_scale), 0.0))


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


def meander_sinuosity_target(slope: float, mean_m3s: float,
                             valley_width_km: Optional[float] = None, *,
                             confinement: Optional[float] = None,
                             maturity: float = 0.5,
                             bankfull_width_m: Optional[float] = None) -> float:
    """Target sinuosity from channel gradient, discharge and valley width.

    Steep or tightly confined channels stay nearly straight (~1.05). On gentle,
    wide, unconfined floodplains sinuosity rises smoothly with flattening
    gradient, growing discharge and wider valley room (Schumm 1963; Leopold &
    Wolman 1957). Shared by globe, disc, flat/ring hydrology and spline tools.
    """
    s = max(float(slope), 0.0)
    q = max(float(mean_m3s), 0.0)
    conf = 0.5 if confinement is None else float(_clip(float(confinement), 0.0, 1.0))
    if s > 0.010 or conf > 0.78:
        return 1.05
    max_slope, level_slope = 0.0035, 0.00005
    small_q, large_q = 30.0, 3000.0
    low = float(_clip(math.log(max_slope / max(s, 1e-9)) / math.log(max_slope / level_slope), 0.0, 1.0))
    size = float(_clip(math.log(max(q, 1e-9) / small_q) / math.log(large_q / small_q), 0.0, 1.0))
    room = float(_clip(1.0 - conf, 0.0, 1.0))
    if valley_width_km is not None:
        bw_km = (max(float(bankfull_width_m), 10.0) / 1000.0 if bankfull_width_m is not None
                 else max(4.8 * max(q, 0.01) ** 0.50, 10.0) / 1000.0)
        wide = float(_clip((float(valley_width_km) - max(2.0 * bw_km, 2.0))
                           / max(12.0 * bw_km, 45.0), 0.0, 1.0))
        room = float(_clip(room * (0.45 + 0.55 * wide), 0.0, 1.0))
    return float(1.15 + 0.90 * low * (0.28 + 0.72 * size) * room * (0.6 + 0.4 * float(_clip(maturity, 0.0, 1.0))))


def classify_reach_morphology(slope: float, mean_m3s: float, peak_m3s: float,
                              min_m3s: float, valley_width_km: float, *,
                              confinement: Optional[float] = None,
                              sediment_scale: float = 1.0,
                              braid_threshold: float = 0.62,
                              maturity: float = 0.5,
                              floodplain_scale: float = 1.0) -> Dict[str, Any]:
    """Classify a river reach's morphology and hydraulic geometry from slope,
    discharge envelope and valley width. Used by flat/ring hydrology and future
    spline/source tools."""
    s = max(float(slope), 0.0)
    mean_q = max(float(mean_m3s), 0.01)
    peak_q = max(float(peak_m3s), mean_q)
    min_q = max(min(float(min_m3s), mean_q), 0.0)
    variability = peak_q / max(mean_q, 1e-6)
    permanence = min_q / max(mean_q, 1e-6)
    bankfull = max(peak_q, mean_q, 0.01)
    width_m = float(_clip(4.8 * bankfull ** 0.50, 1.2, 2600.0))
    depth_m = float(_clip(0.42 * bankfull ** 0.30, 0.18, 45.0))
    if confinement is None:
        valley_conf = float(_clip(1.0 - (float(valley_width_km) - 12.0) / 55.0, 0.0, 1.0))
        confinement = float(_clip(0.14 + 28.0 * s + 0.42 * valley_conf, 0.0, 1.0))
    else:
        confinement = float(_clip(float(confinement), 0.0, 1.0))

    # van den Berg (1995) style braiding criterion for wide, high-power,
    # sediment-loaded channels crossing broad alluvial plains/fans. Steady,
    # near-level lowland rivers (s < 0.00045) stay meandering/anastomosing.
    braid_s_min = max(0.00045, 0.0009 / math.sqrt(max(bankfull / 100.0, 0.1)))
    load_proxy = float(sediment_scale) * (0.24 + 10.0 * s + 0.18 * math.log10(max(bankfull, 1.0)))
    braid_load = load_proxy * math.sqrt(max(variability, 1.0))
    if s > 0.006 or confinement > 0.68:
        morphology = "confined"
        sinuosity = 1.05
    elif (bankfull >= 120.0 and float(valley_width_km) >= 16.0
          and s >= braid_s_min
          and ((variability >= 1.50 and braid_load >= max(0.45, float(braid_threshold) * 1.05))
               or (bankfull >= 1200.0 and s >= 0.0008
                   and braid_load >= max(0.65, float(braid_threshold) * 1.25)))):
        morphology = "braided"
        sinuosity = 1.12
    elif (s < 0.00035 and confinement < 0.38 and mean_q > 220.0 and permanence > 0.52):
        morphology = "anastomosing"
        sinuosity = 1.34
    elif s < 0.0025 and confinement < 0.58:
        morphology = "meandering"
        sinuosity = meander_sinuosity_target(
            s, mean_q, valley_width_km, confinement=confinement,
            maturity=maturity, bankfull_width_m=width_m)
    else:
        morphology = "wandering"
        sinuosity = 1.08 + 0.12 * float(_clip(maturity, 0.0, 1.0))

    floodplain_km = float(_clip(
        width_m / 1000.0 * (8.0 + 34.0 * (1.0 - confinement)) * float(floodplain_scale),
        0.0, 95.0))
    return {
        "morphology": morphology,
        "sinuosity_target": round(float(sinuosity), 6),
        "confinement": round(float(confinement), 6),
        "bankfull_width_m": round(width_m, 4),
        "bankfull_depth_m": round(depth_m, 4),
        "floodplain_width_km": round(floodplain_km, 4),
        "valley_width_km": round(float(valley_width_km), 3),
        "variability": round(float(variability), 4),
        "permanence": round(float(permanence), 4),
    }


def meander_form(attributes: Mapping[str, Any], *, meander_scale: float = 1.0,
                 cell_km: float = 0.0) -> Tuple[float, float]:
    """The bend angle (radians) and valley wavelength (cells) a reach's
    meanders are drawn with; (0, 0) for a reach drawn without them.

    The sinuosity is the one hydrology measured for the reach (its slope,
    discharge and confinement). The wavelength is ``MEANDER_WIDTHS``
    bankfull widths where the cells hold it (``cell_km``, each cell's size
    on the ground), else the generalised bend its width sets
    (``MEANDER_SMALL_CELLS`` to ``MEANDER_WIDEST_CELLS``). A bend wider than
    its room (``MEANDER_BELT`` of its length, ``MEANDER_ROOM_CELLS`` to
    ``MEANDER_ROOM_MAX_CELLS``, expanding up to ``MEANDER_FLOODPLAIN_MAX_CELLS``
    on unconfined flat floodplains) is drawn flatter.
    """
    sinuosity = 1.0 + (float(attributes.get("sinuosity_target", 1.0) or 1.0) - 1.0) * max(
        float(meander_scale), 0.0)
    if sinuosity < MIN_MEANDER_SINUOSITY:
        return 0.0, 0.0
    theta = meander_angle(sinuosity)
    width_m = max(float(attributes.get("bankfull_width_m", 0.0) or 0.0), 0.0)
    confinement = float(_clip(float(attributes.get("confinement", 0.5) or 0.0), 0.0, 1.0))
    freedom = _clip((0.55 - confinement) / 0.55, 0.0, 1.0)
    excess = _clip((sinuosity - 1.20) / 0.55, 0.0, 1.0)
    natural = MEANDER_WIDTHS * width_m / 1000.0 / cell_km if cell_km > 0.0 else 0.0
    small_cells = MEANDER_SMALL_CELLS + 0.8 * freedom * excess
    shown = float(_clip(small_cells * (width_m / MEANDER_SMALL_WIDTH_M) ** MEANDER_GROWTH,
                          small_cells, MEANDER_WIDEST_CELLS))
    wavelength = max(natural, shown)
    belt = MEANDER_BELT + 0.10 * freedom * excess
    max_room = (MEANDER_ROOM_MAX_CELLS
                + (MEANDER_FLOODPLAIN_MAX_CELLS - MEANDER_ROOM_MAX_CELLS) * freedom * excess)
    room = float(_clip(belt * wavelength, MEANDER_ROOM_CELLS, max_room))
    if meander_half_width(theta) * wavelength > room:
        theta = float(np.interp(room / wavelength, _HALF_WIDTH, _THETA))
    return theta, wavelength


def _meander(distance: np.ndarray, theta: float, wavelength: float, seed: int) -> np.ndarray:
    """The meanders' offset from the drawn line at each ``distance`` along
    it (cells).

    A sine-generated curve laid bend by bend: each half-bend, inflection to
    inflection, turns the channel by theta sin(pi u) over its own length,
    and lengths and angles vary from bend to bend (by about a third and a
    fifth, as real trains of bends do), so no two bends are alike. The
    channel is integrated and read back on the valley, about its own mean.
    """
    if theta <= 0.0 or wavelength <= 0.0 or distance.size == 0:
        return np.zeros_like(distance)
    rng = np.random.default_rng(int(seed) * 6007 + 29)
    sinuosity = float(np.interp(theta, _THETA, _SINUOSITY))
    half = 0.5 * wavelength * sinuosity
    count = int((float(distance[-1]) + 3.0 * wavelength) * sinuosity / (0.55 * half)) + 4
    # No bend shorter than a sheet shows (``MEANDER_SHOWN_CELLS``).
    shortest = max(0.55, min(MEANDER_SHOWN_CELLS / wavelength, 1.0))
    lengths = half * np.clip(np.exp(rng.normal(0.0, MEANDER_LENGTH_SPREAD, count)), shortest, 1.8)
    angles = np.minimum(theta * np.clip(np.exp(rng.normal(0.0, MEANDER_ANGLE_SPREAD, count)),
                                        0.65, 1.25), _THETA[-1])
    edges = np.concatenate(([0.0], np.cumsum(lengths)))
    ds = half / 24.0
    s = np.arange(0.0, edges[-1], ds)
    bend = np.minimum(np.searchsorted(edges, s, side="right") - 1, count - 1)
    u = (s - edges[bend]) / lengths[bend]
    direction = np.where(bend % 2 == 0, 1.0, -1.0) * angles[bend] * np.sin(np.pi * u)
    valley = np.concatenate(([0.0], np.cumsum(np.cos(direction[:-1]) * ds)))
    across = np.concatenate(([0.0], np.cumsum(np.sin(direction[:-1]) * ds)))
    window = max(int(round(2.0 * half / ds)), 1)
    middle = np.convolve(_edge_pad(across, window // 2), np.ones(window) / window,
                         mode="same")[window // 2:window // 2 + across.size]
    # Where along its first bend the reach begins.
    shift = float(rng.uniform(0.0, lengths[0]))
    return np.interp(distance + shift, valley, across - middle)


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
                 samples_per_cell: int = SAMPLES_PER_CELL,
                 cell_shifts: Optional[np.ndarray] = None) -> np.ndarray:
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

    ``cell_shifts`` (one (dx, dy) a routed cell, ``courses_for_reaches``)
    say where the river through each cell is drawn instead: its eased line
    and its swing, laid along the whole river. Between them the reach
    meanders (``meander_form``); the meanders come to its ends on its line.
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
        # The graph keeps a channel's width to four places (meander_form).
        if "bankfull_width_m" in attributes:
            attributes["bankfull_width_m"] = round(float(attributes["bankfull_width_m"] or 0.0), 4)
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
    theta, wavelength = meander_form(attributes, meander_scale=meander_scale,
                                     cell_km=float(dlat_km) if dlon_km is not None else 0.0)
    # A meandering reach is drawn with more samples a cell, its line first
    # as any other's and then its bends along it (``_meandered``), a whole
    # number of times as many, so every point of its line is kept: a line
    # resampled between them cut the corner a diagonal step passes through.
    bends = samples
    if theta > 0.0:
        wanted = min(MAX_SAMPLES_PER_CELL, int(math.ceil(MEANDER_SAMPLES_PER_WAVE / wavelength)))
        bends = samples * max(1, min(int(math.ceil(wanted / samples)),
                                     MAX_SAMPLES_PER_CELL // samples))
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
    if cell_shifts is not None:
        anchors = centres + np.asarray(cell_shifts, dtype=float).reshape(-1, 2)
    else:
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

    # Whole-river shifts already include the wander. Its amplitude is
    # zero here, so a second set of distances and normals goes unused.
    if cell_shifts is None and len(points) >= 4:
        segments = np.linalg.norm(np.diff(points, axis=0), axis=1)
        distance = np.concatenate(([0.0], np.cumsum(segments)))
        total = float(distance[-1]) if distance[-1] > 0 else 1.0
        confinement = float(_clip(float(attributes.get("confinement", 0.5) or 0.0), 0.0, 1.0))
        amplitude = wander_amplitude(attributes, meander_scale=meander_scale,
                                     length_cells=total)
        direction = _gradient(points)
        norms = np.maximum(np.linalg.norm(direction, axis=1), 1e-9)
        normal = np.column_stack((-direction[:, 1] / norms, direction[:, 0] / norms))
        offset = np.zeros(len(points))
        if amplitude > 0.0:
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
        if offset.any():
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
                    bend = bend * np.abs(1.0 - 2.0 * _unit_steps(samples + 1))[:, None]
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

    if theta > 0.0 and len(points) >= 4:
        points = _meandered(points, samples, bends, theta, wavelength, course_seed(path_cells),
                            terrain, blocked, width, height, centres, path)

    points[:, 0] = np.mod(points[:, 0], width)
    points[:, 1] = np.clip(points[:, 1], 0.0, float(height))
    return points


def _meandered(points, drawn, samples, theta, wavelength, seed, terrain, blocked, width, height,
               centres=None, cells=None):
    """``points`` with the reach's meanders laid along them.

    The meanders come to the reach's ends on its line, where the reaches
    meeting there are drawn through one point. Each routed cell carries a
    share of them, one to begin with, and the shares run straight from cell
    to cell, so the course stays continuous. A leg whose meanders would
    cross the sea or standing water, or on terrain climb into a higher cell,
    has the shares at its two ends halved and then dropped; a leg with none
    is the leg already drawn, which does neither.

    ``points`` are drawn ``drawn`` samples a leg; the result, ``samples``.
    """
    legs = (len(points) - 1) // drawn
    if legs < 1 or legs * drawn + 1 != len(points):
        return points
    polar = [i for i in range(min(legs, 0 if centres is None else len(centres) - 1))
             if centres[i][1] == centres[i + 1][1] and centres[i][1] in (.5, height - .5)
             and abs(centres[i + 1][0] - centres[i][0]) > 1.5]
    if samples != drawn:
        at = np.linspace(0.0, len(points) - 1.0, legs * samples + 1)
        points = np.column_stack((np.interp(at, np.arange(len(points)), points[:, 0]),
                                  np.interp(at, np.arange(len(points)), points[:, 1])))
        # Legs across a pole are drawn on their own (``_native_chords``).
        for i in polar:
            points[i * samples:(i + 1) * samples + 1] = _native_chords(
                centres[i:i + 2], samples, width, height)
    # Laid on the line drawn four times finer, then each leg's samples
    # spread evenly along the meandering course, so the tight bends are
    # drawn as curves and every leg keeps its samples.
    fine = 4
    at = np.linspace(0.0, len(points) - 1.0, (len(points) - 1) * fine + 1)
    base = np.column_stack((np.interp(at, np.arange(len(points)), points[:, 0]),
                            np.interp(at, np.arange(len(points)), points[:, 1])))
    segments = np.linalg.norm(np.diff(base, axis=0), axis=1)
    distance = np.concatenate(([0.0], np.cumsum(segments)))
    total = float(distance[-1])
    if total <= 0.0:
        return points
    # Across the line as it runs over about a cell, so a corner of the line
    # does not fold the meanders laid along it; inside a bend tighter than
    # that they swing no further than half its radius.
    direction = _gradient(base)
    span = max(int(round(samples * fine * 0.5)), 1)
    kernel = np.ones(2 * span + 1) / (2 * span + 1)
    direction = np.column_stack([np.convolve(_edge_pad(direction[:, k], span), kernel,
                                             mode="valid") for k in range(2)])
    norms = np.maximum(np.linalg.norm(direction, axis=1), 1e-9)
    normal = np.column_stack((-direction[:, 1] / norms, direction[:, 0] / norms))
    heading = np.unwrap(np.arctan2(direction[:, 1], direction[:, 0]))
    bend = _gradient(heading) / np.maximum(_gradient(distance), 1e-9)
    # Coming in over a quarter of a meander, flat at the end, so the course
    # still leaves and arrives along the tangents its neighbours set.
    ease = min(max(MEANDER_EASE_CELLS, MEANDER_EASE_SHARE * wavelength), total / 4.0)
    taper = np.clip(np.minimum(distance, total - distance) / max(ease, 1e-6), 0.0, 1.0)
    taper = taper * taper * (3.0 - 2.0 * taper)
    offset = taper * taper * _meander(distance, theta, wavelength, seed)
    inside = offset * bend > 0.0
    offset = np.where(inside, np.clip(offset, -0.5 / np.maximum(np.abs(bend), 1e-9),
                                      0.5 / np.maximum(np.abs(bend), 1e-9)), offset)
    if cells is not None:
        # Within the routed cells, the valley floor the river runs on: a
        # bend that would reach past them is drawn smaller, the whole bend
        # (offset sign to sign) at once and eased over a quarter of a
        # meander, so it keeps its shape rather than running flat along an
        # edge and stepping off it.
        rows, cols = _cells_under(base, width, height)
        routed = np.asarray(cells, dtype=np.int64)
        cells = np.union1d(routed, rows * int(width) + cols)
        if terrain is not None:
            ring1 = _floodplain(routed, terrain, blocked, width, height)
            cells = np.union1d(cells, ring1)
            max_off = float(np.max(np.abs(offset))) if offset.size else 0.0
            if max_off > MEANDER_ROOM_MAX_CELLS + 1e-6 and ring1.size:
                # Wide unconfined floodplains: let loops sweep a second ring of
                # strictly non-higher flat dry cells (still terrain-checked below).
                cells = np.union1d(cells, _floodplain(ring1, terrain, blocked, width, height))
        reach_dist = max(0.6, (float(np.max(np.abs(offset))) if offset.size else 0.0)
                         + MEANDER_MARGIN_CELLS + 0.08)
        room = _room_within(base, normal, np.sign(offset), cells, width, height,
                            reach=reach_dist)
        fit = np.where(np.abs(offset) > 1e-9,
                       np.clip((room - MEANDER_MARGIN_CELLS) / np.maximum(np.abs(offset), 1e-9),
                               0.0, 1.0), 1.0)
        bend_id = np.concatenate(([0], np.cumsum(np.diff(np.sign(offset)) != 0)))
        least = np.full(int(bend_id[-1]) + 1, 1.0)
        np.minimum.at(least, bend_id, fit)
        step = max(float(np.mean(segments)), 1e-9)
        reach = max(int(round(0.125 * wavelength / step)), 1)
        fit = _sliding(_sliding(least[bend_id], reach, np.min), reach, np.mean)
        offset = offset * fit
    share = np.ones(legs + 1)
    for i in polar:
        share[i] = share[i + 1] = 0.0
    per_leg = samples * fine
    t = _unit_steps(per_leg + 1)
    even = _unit_steps(samples + 1)

    def laid(profile):
        course = base + normal * (offset * profile)[:, None]
        out = [course[:1]]
        for i in range(legs):
            if share[i] == 0.0 and share[i + 1] == 0.0:
                # A leg without meanders is the leg already drawn.
                out.append(points[i * samples + 1:(i + 1) * samples + 1])
                continue
            leg = course[i * per_leg:(i + 1) * per_leg + 1]
            along = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(leg, axis=0), axis=1))))
            if along[-1] <= 0.0:
                out.append(leg[::fine][1:])
                continue
            want = even[1:] * along[-1]
            out.append(np.column_stack((np.interp(want, along, leg[:, 0]),
                                        np.interp(want, along, leg[:, 1]))))
        return np.vstack(out)

    def crossing(trial, exact=False):
        """The legs whose meanders cross water the course did not, or climb
        into a cell it did not climb into (a mouth's last leg enters the
        sea; a leg that could not be kept off higher ground,
        ``terrain_fallback``, still climbs), the whole course walked at once
        so a bend back into a cell it has crossed is seen."""
        bad = set()
        if blocked is not None:
            rows, cols = _cells_under(trial, width, height)
            wet = np.flatnonzero(blocked[rows, cols] & dry)
            bad.update(min(int(i) // samples, legs - 1) for i in wet)
        if terrain is not None:
            if exact:
                climbs = [(i, r * width + c) for i, (r, c) in _climbing_segments(trial, *terrain)]
            else:
                climbs = zip(*_climbing_cells(trial, *terrain))
            bad.update(min(int(i) // samples, legs - 1) for i, cell in climbs
                       if int(cell) not in already)
        return sorted(bad)

    dry = np.ones(len(points), dtype=bool)
    if blocked is not None:
        rows, cols = _cells_under(points, width, height)
        dry = ~blocked[rows, cols]
    already = set()
    if terrain is not None:
        already = {int(cell) for cell in _climbing_cells(points, *terrain)[1]}
        already |= {r * width + c for _i, (r, c) in _climbing_segments(points, *terrain)}

    # The trials below, compiled (world/river_kernel.py): the same courses
    # laid, walked and taken, from a copy of the shares.
    found = river_kernel.meander(base, normal, offset, points, legs, samples, fine, share.copy(),
                                 t, even, blocked, dry, terrain,
                                 np.fromiter(already, dtype=np.int64, count=len(already)),
                                 width, height)
    if found is not None:
        return found[1] if found[0] else points
    exact = False
    for _round in range(4 * legs + 8):
        profile = np.concatenate([share[i] + (share[i + 1] - share[i]) * t[:-1] for i in range(legs)]
                                 + [share[-1:]])
        trial = laid(profile)
        bad = [i for i in crossing(trial, exact) if share[i] > 0.0 or share[i + 1] > 0.0]
        if not bad:
            if exact:
                return trial
            # What the quick walk settled on, walked exactly.
            exact = True
            bad = [i for i in crossing(trial, True) if share[i] > 0.0 or share[i + 1] > 0.0]
            if not bad:
                return trial
        for i in bad:
            for end in (i, i + 1):
                share[end] = share[end] * 0.5 if share[end] > 0.25 else 0.0
    return points


def _room_within(points, normal, side, cells, width, height, reach=0.6, step=0.04):
    """How far each point may move along ``side`` times its normal, cells,
    before it leaves ``cells`` (flat indices)."""
    cells = np.unique(np.asarray(cells, dtype=np.int64))
    steps = np.arange(step, reach + step / 2, step)
    room = river_kernel.room_within(points, normal, side, cells, steps, width, height)
    if room is not None:
        return room
    # Test the offsets together. Stop at the first gap even if the
    # normal enters another allowed cell beyond it. Bound the scratch
    # space on long reaches.
    room = np.zeros(len(points))
    if not len(steps):
        return room
    for start in range(0, len(points), 1024):
        part = slice(start, start + 1024)
        moved = (points[part, None, :] +
                 normal[part, None, :] * (side[part, None] * steps)[:, :, None])
        rows, cols = _cells_under(moved.reshape(-1, 2), width, height)
        index = rows * int(width) + cols
        at = np.minimum(np.searchsorted(cells, index), len(cells) - 1)
        outside = (cells[at] != index).reshape(-1, len(steps))
        first = outside.argmax(axis=1)
        room[part] = np.where(outside[:, 0], 0.0, steps[first - 1])
    return room


_NEIGHBOURS = np.array([(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                        if dy or dx], dtype=np.int64).T


def _floodplain(cells, terrain, blocked, width, height):
    """The dry neighbours of the routed ``cells`` no higher than the cell
    beside them (flat indices): the plain a river's loops may sweep across.
    A loop that would still climb is eased (``_meandered``)."""
    z, ground, wet = terrain
    found = river_kernel.floodplain(cells, z, ground, wet, blocked, width, height)
    if found is not None:
        return found
    rows, cols = np.divmod(np.asarray(cells, dtype=np.int64), int(width))
    dy, dx = _NEIGHBOURS
    near_rows = rows[:, None] + dy
    near_cols = (cols[:, None] + dx) % width
    inside = (near_rows >= 0) & (near_rows < height)
    near_rows.clip(0, height - 1, out=near_rows)
    near = near_rows, near_cols
    low = inside & ground[near] & ~wet[near] & (z[near] <= z[rows, cols][:, None])
    if blocked is not None:
        low &= ~blocked[near]
    return np.unique(near_rows[low] * int(width) + near_cols[low])


def _sliding(values, half, reduce):
    """``reduce`` (np.min, np.mean) over a window of ``half`` either side."""
    padded = _edge_pad(values, half)
    windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * half + 1)
    return reduce(windows, axis=1)


def _context(cells, width, near):
    """Cell centres of ``cells`` unwrapped to lie beside the point ``near``."""
    if cells is None or not len(cells):
        return np.zeros((0, 2))
    rows, columns = np.divmod(np.asarray(cells, dtype=np.int64), int(width))
    x = columns.astype(float) + 0.5
    x = x + np.round((near[0] - x) / width) * width
    return np.column_stack((x, rows.astype(float) + 0.5))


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
    drawn where ``start_shift`` and ``end_shift`` put them, the same for
    every reach that meets there. ``courses_for_reaches`` eases whole
    rivers instead (``_river_lines``); this serves a reach drawn alone.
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
    t = _unit_steps(samples + 1)[1:, None]
    parts = [anchors[:1]]
    for i in range(len(anchors) - 1):
        a, b = anchors[i], anchors[i + 1]
        ca, cb = centres[i], centres[i + 1]
        if ca[1] == cb[1] and ca[1] in (.5, height - .5) and abs(cb[0] - ca[0]) > 1.5:
            parts.append(_native_chords(centres[i:i + 2], samples, width, height)[1:])
            continue
        if (ca[0] != cb[0] and ca[1] != cb[1]
                and np.all(np.abs(a - ca) < 0.5) and np.all(np.abs(b - cb) < 0.5)):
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
    t = _unit_steps(samples + 1)[1:]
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
    it does not invent a subcell terrain or water-head solution. A course
    may wind back into a cell it has already crossed: a meander bending
    back over its own valley floor is not climbing ground the river has
    not run on.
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
    points = np.asarray(points, dtype=float)
    if points.ndim == 2 and points.shape[1] == 2:
        # The compiled walk stops at the first climb (world/river_kernel.py).
        found = river_kernel.climbs(points, z, ground, wet, first=True)
        if found is not None:
            return bool(found)
    return next(_climbing_segments(points, z, ground, wet), None) is not None


def _climbing_cells(points, z, ground, wet, step=0.02):
    """``_climbing_segments`` read off the course sampled every ``step``
    cells: each segment that climbs into a cell not crossed before, and
    that cell (as a flat index). Vectorised, for the searches that try a
    course many times; a sample this fine can miss a corner sliver, so what
    they settle on is walked again exactly."""
    points = np.asarray(points, dtype=float)
    found = river_kernel.climbing_cells(points, z, ground, wet, step)
    if found is not None:
        return found
    h, w = z.shape
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    count = np.maximum(np.ceil(lengths / step).astype(np.int64), 1)
    segment = np.repeat(np.arange(len(lengths)), count)
    first = np.concatenate(([0], np.cumsum(count)[:-1]))
    t = (np.arange(int(count.sum())) - np.repeat(first, count)) / np.repeat(count, count)
    dense = points[segment] + (points[segment + 1] - points[segment]) * t[:, None]
    dense = np.vstack((dense, points[-1:]))
    segment = np.append(segment, len(lengths) - 1)
    rows = np.clip(np.floor(dense[:, 1]).astype(np.int64), 0, h - 1)
    cols = np.floor(dense[:, 0]).astype(np.int64) % w
    cells = rows * w + cols
    change = np.concatenate(([True], cells[1:] != cells[:-1]))
    cells, segment = cells[change], segment[change]
    _unique, where = np.unique(cells, return_index=True)
    new = np.zeros(len(cells), dtype=bool)
    new[where] = True
    zf, gf, wf = z.reshape(-1), ground.reshape(-1), wet.reshape(-1)
    before = np.concatenate(([cells[0]], cells[:-1]))
    rising = (new & gf[cells] & gf[before] & ~wf[cells] & ~wf[before]
              & (zf[cells].astype(float) - zf[before].astype(float) > .001))
    rising[0] = False
    return segment[rising], cells[rising]


def _climbing_segments(points, z, ground, wet):
    """Each segment of ``points`` (by the index of its first point) on
    which the course climbs into a cell it has not crossed before, and that
    cell (row, column)."""
    h, w = z.shape
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all():
        raise ValueError("River artwork needs finite (x, y) points")
    # The compiled walk (world/river_kernel.py), which is the walk below
    # and so also what the vectorised form computes.
    found = river_kernel.climbs(points, z, ground, wet)
    if found is not None:
        for index, cell in found:
            yield index, divmod(cell, w)
        return
    # A short course (a leg) is walked; a long one at once.
    if len(points) < 64 or np.any(np.abs(np.diff(points, axis=0)) >= 1.0):
        yield from _climbing_walk(points, z, ground, wet)
        return
    # Accept wrapped saved geometry as well as the unwrapped live spline.
    jumps = np.diff(points[:, 0])
    xs = points[:, 0] - w * np.concatenate(([0.0], np.cumsum((jumps > w / 2).astype(float)
                                                            - (jumps < -w / 2).astype(float))))
    ys = points[:, 1]
    if np.any(np.abs(np.diff(xs)) >= 1.0):
        yield from _climbing_walk(points, z, ground, wet)
        return
    ax, ay, bx, by = xs[:-1], ys[:-1], xs[1:], ys[1:]
    dx, dy = bx - ax, by - ay
    # Where each segment crosses a column or row boundary: at most one of
    # each, its steps being shorter than a cell (the walk, _climbing_walk,
    # does the same arithmetic one segment at a time).
    times = [np.zeros(len(ax))]
    for start, stop, step in ((ax, bx, dx), (ay, by, dy)):
        low, high = np.minimum(start, stop), np.maximum(start, stop)
        boundary = np.floor(low) + 1.0
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (boundary - start) / step
        crossing = (np.abs(step) >= 1e-14) & (boundary < np.ceil(high)) & (t > 0) & (t < 1)
        times.append(np.where(crossing, t, np.nan))
    times.append(np.ones(len(ax)))
    times = np.sort(np.column_stack(times), axis=1)
    tolerance = (4 * np.spacing(np.maximum.reduce([np.ones(len(ax)), np.abs(ax), np.abs(ay),
                                                   np.abs(bx), np.abs(by)]))
                 / np.maximum.reduce([np.abs(dx), np.abs(dy), np.full(len(ax), 1e-14)]))
    last = times[:, 0]
    middles = []
    for column in range(1, 4):
        value = times[:, column]
        kept = value - last > tolerance
        middles.append(np.where(kept, (last + value) / 2, np.nan))
        last = np.where(kept, value, last)
    middles = np.column_stack(middles)
    pole = (ay == by) & ((ay == 0.0) | (ay == float(h)))
    middles[pole] = np.nan
    segment = np.repeat(np.arange(len(ax)), 3)
    middle = middles.reshape(-1)
    real = ~np.isnan(middle)
    segment, middle = segment[real], middle[real]
    sx = np.concatenate(([xs[0]], ax[segment] + dx[segment] * middle, [xs[-1]]))
    sy = np.concatenate(([ys[0]], ay[segment] + dy[segment] * middle, [ys[-1]]))
    segment = np.concatenate(([0], segment, [len(ax) - 1]))
    rows = np.minimum(h - 1, np.maximum(0, np.floor(sy).astype(np.int64)))
    cols = np.floor(sx).astype(np.int64) % w
    cells = rows * w + cols
    change = np.concatenate(([True], cells[1:] != cells[:-1]))
    cells, segment = cells[change], segment[change]
    _unique, where = np.unique(cells, return_index=True)
    new = np.zeros(len(cells), dtype=bool)
    new[where] = True
    zf, gf, wf = z.reshape(-1), ground.reshape(-1), wet.reshape(-1)
    before = np.concatenate(([cells[0]], cells[:-1]))
    rising = (new & gf[cells] & gf[before] & ~wf[cells] & ~wf[before]
              & (zf[cells].astype(float) - zf[before].astype(float) > .001))
    rising[0] = False
    for index, cell in zip(segment[rising].tolist(), cells[rising].tolist()):
        yield index, divmod(cell, w)


def _climbing_walk(points, z, ground, wet):
    """``_climbing_segments`` one segment at a time, for courses with steps
    of a cell or more."""
    h, w = z.shape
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
    crossed = set()
    def cell(x, y):
        return (min(h-1, max(0, math.floor(y))), math.floor(x) % w)
    def climbs(current):
        nonlocal previous
        rising = (previous is not None and current not in crossed
                  and ground[previous] and ground[current]
                  and not wet[previous] and not wet[current]
                  and float(z[current])-float(z[previous]) > .001)
        if previous is not None:
            crossed.add(previous)
        previous = current
        return rising
    if len(xs) and climbs(cell(xs[0], ys[0])): yield 0, previous
    for index, (ax, ay, bx, by) in enumerate(zip(xs[:-1], ys[:-1], xs[1:], ys[1:])):
        # A segment on a pole is one physical point, not a trip through the
        # neighbouring latitude row. Preserve the previous head across it.
        if ay == by and ay in (0., float(h)):
            continue
        dx, dy = bx-ax, by-ay
        # Most spline samples stay strictly within one cell. The full
        # walk visits just the midpoint there, or none for a degenerate
        # segment below its coordinate tolerance.
        if math.floor(ax) == math.floor(bx) and math.floor(ay) == math.floor(by):
            tolerance = 4*math.ulp(max(1., abs(ax), abs(ay), abs(bx), abs(by)))
            if max(abs(dx), abs(dy), 1e-14) > tolerance:
                if climbs(cell(ax + dx * .5, ay + dy * .5)):
                    yield index, previous
            continue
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
            if climbs(cell(ax+dx*middle, ay+dy*middle)): yield index, previous
    if len(xs) and climbs(cell(xs[-1], ys[-1])): yield max(len(xs) - 2, 0), previous


def _hermite(p0: np.ndarray, m0: np.ndarray, p1: np.ndarray, m1: np.ndarray,
             count: int) -> np.ndarray:
    """``count`` points from p0 to p1 with the given end tangents, p0 excluded."""
    t = _unit_steps(count + 1)[1:, None]
    t2, t3 = t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * p0 + (t3 - 2 * t2 + t) * m0
            + (-2 * t3 + 3 * t2) * p1 + (t3 - t2) * m1)


def _confluence_tangent(incoming: Optional[np.ndarray], trunk: Optional[np.ndarray], *,
                        degrees: float = 40.0) -> Optional[np.ndarray]:
    """A tributary arrives at an angle off its trunk, from its own side.

    Only tributaries use this; the main feeder remains the trunk's smooth
    continuation. An exactly aligned approach has no side to invent.
    """
    incoming, trunk = _unit(incoming), _unit(trunk)
    if incoming is None or trunk is None:
        return trunk
    side = float(trunk[0] * incoming[1] - trunk[1] * incoming[0])
    if abs(side) < 1e-9:
        return trunk
    angle = math.copysign(math.radians(degrees), side)
    normal = np.array([-trunk[1], trunk[0]])
    return trunk * math.cos(angle) + normal * math.sin(angle)


def _ease_ends(points: np.ndarray, samples: int, *,
               entry: Optional[np.ndarray], exit_: Optional[np.ndarray]) -> np.ndarray:
    """Redraw the first and last legs so the course truly leaves and arrives
    along the tangents its neighbours set: a tributary sweeps into its trunk
    rather than striking it square, and a trunk sets off the way its main
    feeder was flowing."""
    out = points.copy()
    n = len(out)
    if n < 3:
        return out
    # Short tributaries need the join angle too. Reserve half the samples
    # for each end so their two Hermite pieces never overwrite one another.
    samples = min(samples, (n - 1) // 2)
    if exit_ is not None:
        p0 = out[-samples - 1]
        p1 = out[-1]
        leg = float(np.linalg.norm(p1 - p0))
        m0 = (points[-samples - 1] - points[-samples - 2]) * samples
        m1 = exit_ * leg * 1.8
        out[-samples:] = _hermite(p0, m0, p1, m1, samples)
    if entry is not None:
        p0 = out[0]
        p1 = out[samples]
        leg = float(np.linalg.norm(p1 - p0))
        m0 = entry * leg * 1.8
        m1 = (points[samples + 1] - points[samples]) * samples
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


#: The reach courses a build drew, beside the world's checkpoints
#: (world/stage_checkpoint.py), for the next build to take back.
COURSE_MEMO = "river-courses.npz"
COURSE_MEMO_SCHEMA = 1
#: The grids a course is drawn on, compared bit for bit with the saved ones.
_MEMO_FIELDS = ("elevation", "land", "water", "lake", "flow_angle", "dlon_km")
#: The reach's own values ``reach_course`` reads (``meander_form``,
#: ``wander_amplitude``).
_MEMO_ATTRIBUTES = ("sinuosity_target", "confinement", "bankfull_width_m", "morphology")


def course_reach_cells(meander_scale: float) -> int:
    """How far from its routed cells, in cells, drawing a reach can read the ground.

    Every point ``reach_course`` tries starts at an anchor: a cell centre
    eased at most ``ANCHOR_SHIFT_CELLS`` along the river and swung at most
    ``RIVER_SWING_CELLS`` times the meander scale across it
    (``_river_lines``). The spline between anchors and its eased ends stay
    within half a leg of them; the meanders within
    ``MEANDER_ROOM_MAX_CELLS``, tried up to 0.6 of a cell (``_room_within``);
    the floodplain is the routed cells' neighbours. That is under
    3.7 + 2.2 x the scale; two cells more are kept in hand, and a course
    drawn outside its box is never kept (:meth:`CourseMemo.remember`).
    """
    return int(math.ceil(4.0 + 2.5 * max(float(meander_scale), 1.0)))


class CourseMemo:
    """Reach courses an earlier build drew, given back without drawing them.

    A reach's course is read from its own cells, the values it was routed
    with (``_MEMO_ATTRIBUTES``), the tangents of the reaches it meets, where
    its cells are drawn (``_river_lines``) and the drawing's settings, all
    of which make its key, and from the ground within
    :func:`course_reach_cells` of its cells' box. When the key is the saved
    one and no cell of the ground in that box changed since the earlier
    build, the drawing reads the same numbers and draws the same course:
    the saved course is the course, to the bit.

    A river's line (``_river_lines``: where each of its cells is drawn) is
    taken back the same way: its key is its cells, their reaches' values and
    where the river it joins draws their junction, and it reads the ground
    within the same reach of its cells.

    A local rebuild (world/local_rebuild.py) changes the ground near the
    edit only, so every reach away from it is the saved world's. The
    junctions and lake crossings are laid over all of them again as always
    (``courses_for_reaches``). ``saved`` is what :meth:`read` found.
    """

    def __init__(self, saved: Optional[Dict[str, Any]] = None):
        self.saved = saved
        self.identity = None
        self.fields: Dict[str, np.ndarray] = {}
        self.changed = None
        self.found: Dict[bytes, Tuple[np.ndarray, int]] = {}
        self.recalled = 0
        self.lines_recalled = 0
        self.margin = 0

    @staticmethod
    def _identity(width: int, height: int, settings: Mapping[str, Any]) -> str:
        import json
        from .stage_checkpoint import _code_fingerprint
        return json.dumps([COURSE_MEMO_SCHEMA, GEOMETRY_MODEL_VERSION, _code_fingerprint(),
                           int(width), int(height),
                           {key: settings[key] for key in sorted(settings)}], default=repr)

    def begin(self, width: int, height: int, fields: Mapping[str, Optional[np.ndarray]],
              settings: Mapping[str, Any]) -> None:
        """Start one drawing of the courses on ``fields`` (``_MEMO_FIELDS``)."""
        self.identity = self._identity(width, height, settings)
        self.margin = course_reach_cells(float(settings.get("meander_scale", 1.0)))
        self.fields = {name: np.ascontiguousarray(value) for name, value in fields.items()
                       if value is not None}
        self.found = {}
        self.changed = None
        saved = self.saved
        if not saved or saved.get("identity") != self.identity:
            return
        if set(saved["fields"]) != set(self.fields):
            return
        changed = np.zeros((int(height), int(width)), dtype=bool)
        for name, value in self.fields.items():
            old = saved["fields"][name]
            if old.dtype != value.dtype or old.shape != value.shape:
                return
            if value.shape == changed.shape:
                # Compared as bits: a NaN or a signed zero is its own value.
                changed |= (old.view(np.uint8).reshape(*value.shape, -1)
                            != value.view(np.uint8).reshape(*value.shape, -1)).any(axis=-1)
            elif not np.array_equal(old.view(np.uint8), value.view(np.uint8)):
                return
        self.changed = changed

    @staticmethod
    def key(path: np.ndarray, attributes: Mapping[str, Any], entry, exit_,
            cell_shifts: np.ndarray) -> bytes:
        import hashlib
        import json
        digest = hashlib.blake2b(digest_size=20, person=b"reach-course")
        digest.update(np.ascontiguousarray(path, dtype=np.int64).tobytes())
        values = [attributes.get(name) for name in _MEMO_ATTRIBUTES]
        digest.update(json.dumps(values, default=float).encode())
        for tangent in (entry, exit_):
            digest.update(b"-" if tangent is None
                          else b"t" + np.asarray(tangent, dtype=np.float64).tobytes())
        digest.update(np.ascontiguousarray(cell_shifts, dtype=np.float64).tobytes())
        return digest.digest()

    @staticmethod
    def line_key(cells: Sequence[int], attributes: Sequence[Mapping[str, Any]],
                 end: Optional[Tuple[float, float]]) -> bytes:
        """A river's line (``_river_lines``): its cells, each cell's reach
        values, and where the river it joins draws their junction."""
        import hashlib
        import json
        digest = hashlib.blake2b(digest_size=20, person=b"river-line")
        digest.update(np.asarray(cells, dtype=np.int64).tobytes())
        digest.update(json.dumps([list(attributes), end]).encode())
        return digest.digest()

    def recall_line(self, key: bytes, cells: Sequence[int], width: int,
                    height: int) -> Optional[np.ndarray]:
        """Where a river's cells are drawn, when laying it would give it again."""
        held = self._held(key, np.asarray(cells, dtype=np.int64), width, height)
        if held is None:
            return None
        self.lines_recalled += 1
        return held[0].copy()

    def remember_line(self, key: bytes, shift: np.ndarray) -> None:
        shift = np.asarray(shift)
        # Kept only when it lies well inside the ground its key reads.
        if (shift.dtype == np.float64 and shift.ndim == 2 and shift.shape[1] == 2
                and np.abs(shift).max(initial=0.0) <= self.margin - 2):
            self.found[key] = (shift.copy(), -1)

    def _box(self, path: np.ndarray, width: int, height: int, margin: int):
        rows, columns = np.divmod(np.asarray(path, dtype=np.int64), int(width))
        x = _unwrap(columns, int(width))
        r0, r1 = max(int(rows.min()) - margin, 0), min(int(rows.max()) + margin, int(height) - 1)
        x0, x1 = int(math.floor(x.min())) - margin, int(math.ceil(x.max())) + margin
        return r0, r1, x0, x1

    def _unchanged(self, path: np.ndarray, width: int, height: int) -> bool:
        r0, r1, x0, x1 = self._box(path, width, height, self.margin)
        band = self.changed[r0:r1 + 1]
        if x1 - x0 + 1 >= int(width):
            return not band.any()
        return not band[:, np.arange(x0, x1 + 1) % int(width)].any()

    def recall(self, key: bytes, path: np.ndarray, width: int,
               height: int) -> Optional[Tuple[np.ndarray, int]]:
        """(course, terrain fallback legs) when drawing would give them again."""
        held = self._held(key, path, width, height)
        if held is None:
            return None
        self.recalled += 1
        return held[0].copy(), int(held[1])

    def _held(self, key: bytes, path: np.ndarray, width: int, height: int):
        if self.changed is None:
            return None
        held = self.saved["courses"].get(key)
        if held is None or not self._unchanged(path, width, height):
            return None
        self.found[key] = held
        return held

    def remember(self, key: bytes, path: np.ndarray, width: int, height: int,
                 course: np.ndarray, legs: int) -> None:
        course = np.asarray(course)
        if course.dtype != np.float64 or course.ndim != 2 or course.shape[1] != 2:
            return
        # Kept only when it lies well inside the ground its key reads.
        r0, r1, x0, x1 = self._box(path, width, height, self.margin - 2)
        across = np.mod(course[:, 0] - x0, int(width))
        inside = ((course[:, 1] >= r0) & (course[:, 1] <= r1 + 1)
                  & ((x1 - x0 + 1 >= int(width)) | (across <= x1 - x0 + 1)))
        if inside.all():
            self.found[key] = (course.copy(), int(legs))

    def save(self, path: str) -> None:
        """This build's courses on its ground, for the next build to take back."""
        import os
        from .windows_safe import replacing
        if self.identity is None:
            return
        keys = list(self.found)
        lengths = np.array([len(self.found[key][0]) for key in keys], dtype=np.int64)
        points = (np.concatenate([self.found[key][0] for key in keys])
                  if keys else np.zeros((0, 2)))
        arrays = {f"field_{name}": value for name, value in self.fields.items()}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with replacing(path) as temporary:
            with open(temporary, "wb") as handle:
                np.savez(handle, identity=np.frombuffer(self.identity.encode("utf-8"), np.uint8),
                         keys=np.frombuffer(b"".join(keys), np.uint8).reshape(len(keys), -1)
                         if keys else np.zeros((0, 20), np.uint8),
                         lengths=lengths, points=np.asarray(points, np.float64),
                         legs=np.array([self.found[key][1] for key in keys], np.int64),
                         **arrays)

    @staticmethod
    def read(path: str) -> Optional[Dict[str, Any]]:
        """A saved memo, or None: one that cannot be read is no memo."""
        try:
            with np.load(path, allow_pickle=False) as data:
                identity = bytes(data["identity"]).decode("utf-8")
                keys = np.asarray(data["keys"], np.uint8)
                lengths = np.asarray(data["lengths"], np.int64)
                points = np.asarray(data["points"], np.float64)
                legs = np.asarray(data["legs"], np.int64)
                fields = {name[len("field_"):]: np.asarray(data[name])
                          for name in data.files if name.startswith("field_")}
        except (OSError, KeyError, ValueError, TypeError, UnicodeDecodeError):
            return None
        if (keys.ndim != 2 or len(keys) != len(lengths) or len(legs) != len(lengths)
                or points.ndim != 2 or points.shape[1:] != (2,)
                or int(lengths.sum()) != len(points) or (lengths < 0).any()):
            return None
        ends = np.cumsum(lengths)
        courses = {bytes(key): (points[end - length:end], int(leg))
                   for key, length, end, leg in zip(keys, lengths, ends, legs)}
        return {"identity": identity, "fields": fields, "courses": courses}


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
                        samples_per_cell: int = SAMPLES_PER_CELL,
                        seed: int = 0,
                        memo: Optional[CourseMemo] = None,
                        receiver: Optional[np.ndarray] = None,
                        planar: Optional[Tuple[bool, bool]] = None,
                        _shores=None) -> int:
    """Set ``geometry_xy`` on every reach that carries a ``path``.

    A tributary leaves along its own last leg but is asked to arrive along
    the first leg of the reach it joins, and a trunk sets off along the last
    leg of its largest feeder, so confluences read as water joining water
    rather than lines crossing. ``scale`` multiplies the result for a sheet
    drawn larger than the grid. ``seed`` is the world's: its rivers' swing
    (``_river_lines``). ``memo`` gives back the courses an earlier build
    drew of reaches whose ground did not change (:class:`CourseMemo`).
    ``receiver``, each cell's channel receiver (flat or on the grid), says
    which lake a river drains into and which river leaves a lake: each is
    drawn to the lake's shore (``_meet_lake_shores``). Without it a river
    ending beside standing water is drawn to the nearest shore, and rivers
    leaving lakes start where they are routed.
    Returns how many reaches were given a course.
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

    # Each routed cell is drawn at one point, the same for every reach
    # through it: eased and wandering along the river it lies on.
    if memo is not None:
        memo.begin(width, height, {
            "elevation": None if terrain is None else terrain[0],
            "land": None if land is None else np.asarray(land, dtype=bool),
            "water": None if water is None else np.asarray(water, dtype=bool),
            "lake": None if lake is None else np.asarray(lake, dtype=bool),
            "flow_angle": flow_angle,
            "dlon_km": None if dlon_km is None else np.asarray(dlon_km, dtype=np.float64)},
            {"dlat_km": float(dlat_km), "meander_scale": float(meander_scale),
             "samples_per_cell": int(samples_per_cell),
             "planar": list(planar) if planar is not None else None,
             "given": [name for name, value in (("land", land), ("water", water), ("lake", lake),
                                                ("elevation", elevation), ("flow_angle", flow_angle),
                                                ("dlon_km", dlon_km)) if value is not None]})
    cell_x_km = (float(np.mean(dlon_km)) if dlon_km is not None else float(dlat_km))
    shifts = _river_lines(rows, main_feeder, width, height, meander_scale,
                          terrain=terrain, blocked=blocked, dlat_km=dlat_km,
                          cell_x_km=cell_x_km, planar=planar, seed=seed, memo=memo)
    # Standing water (lakes and salt pans) a river runs into or out of.
    standing = water if water is not None else lake
    if standing is not None:
        standing = np.asarray(standing, dtype=bool)
        standing = standing.reshape(height, width) if standing.size == width * height else None
    if _shores is not None:
        # The saved graph was split between workers after finding lake
        # outflows. Object identities are local to this process.
        shores = {id(row): plan for row, plan in zip(rows, _shores) if plan is not None}
    else:
        shores = ({} if standing is None else
                  _lake_shore_plan(rows, by_id, width, height, standing,
                                   land=land, receiver=receiver))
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
        if downstream is not None:
            dominant = main_feeder(downstream)
            if dominant is not reach:
                arrival = _leg_direction(path, width, at_start=False)
                exit_tangent = _confluence_tangent(arrival, exit_tangent)
                if dominant is not None and exit_tangent is not None:
                    # The trunk starts in its dominant feeder's direction.
                    # Only change its neighbour when aiming off the raw leg
                    # would put that tributary nearly along the eased trunk.
                    eased = _leg_direction(dominant["path"], width, at_start=False)
                    if eased is not None and np.dot(exit_tangent, eased) > _NEAR_PARALLEL_JOIN_COS:
                        # The curved approach still carries some of its own
                        # turning angle before it reaches this tangent.
                        angled = _confluence_tangent(arrival, eased, degrees=35.0)
                        if float(np.dot(angled, eased)) <= _NEAR_PARALLEL_JOIN_COS:
                            exit_tangent = angled
        feeders = [by_id[int(value)] for value in reach.get("upstream_reaches", []) or []
                   if int(value) in by_id and by_id[int(value)].get("path") is not None]
        entry_tangent = None
        if feeders:
            main = max(feeders, key=lambda row: float(row.get("mean_discharge_m3s", 0.0) or 0.0))
            entry_tangent = _leg_direction(main["path"], width, at_start=False)
        diagnostics = {}
        cell_shifts = np.asarray([shifts.get(int(c), (0.0, 0.0)) for c in path])
        key = held = None
        if memo is not None:
            key = memo.key(path, reach, entry_tangent, exit_tangent, cell_shifts)
            held = memo.recall(key, path, width, height)
        if held is not None:
            course, legs = held
            diagnostics = {"terrain_fallback": bool(legs), "terrain_fallback_legs": legs}
        else:
            course = reach_course(
                path, width, height, attributes=reach, land=land, water=water, lake=lake,
                elevation=elevation, diagnostics=diagnostics, _terrain=terrain, _blocked=blocked,
                flow_angle=flow_angle, dlon_km=dlon_km, dlat_km=dlat_km,
                meander_scale=meander_scale, entry_tangent=entry_tangent,
                exit_tangent=exit_tangent, samples_per_cell=samples_per_cell,
                cell_shifts=cell_shifts)
            if memo is not None:
                memo.remember(key, path, width, height, course,
                              diagnostics["terrain_fallback_legs"])
        if id(reach) in shores:
            head, tail, joined = shores[id(reach)]
            # An outflow into a junction is drawn once the joins are settled.
            course = _meet_lake_shores(course, path, width, height, standing,
                                       head=None if joined else head, tail=tail,
                                       samples_per_cell=samples_per_cell)
        if scale != 1.0:
            course = course * float(scale)
        reach["geometry_xy"] = course
        reach["geometry_terrain_fallback"] = diagnostics["terrain_fallback"]
        reach["geometry_terrain_fallback_legs"] = diagnostics["terrain_fallback_legs"]
        # Secondary channel features: braided multi-thread channels on wide
        # sediment-loaded braided reaches, and abandoned oxbow cutoff loops on
        # mature unconfined meandering floodplains.
        native_course = course / float(scale) if scale != 1.0 else course
        r_seed = course_seed(path) ^ (int(seed) * 1009)
        braids = braid_threads(native_course, reach, width=width, height=height,
                               terrain=terrain, blocked=blocked, seed=r_seed)
        if braids:
            reach["braid_xy"] = [b * float(scale) if scale != 1.0 else b for b in braids]
        oxbows = oxbow_arcs(native_course, reach, width=width, height=height,
                            terrain=terrain, blocked=blocked, seed=r_seed)
        if oxbows:
            reach["oxbow_xy"] = [o * float(scale) if scale != 1.0 else o for o in oxbows]
        count += 1
    def accepts_join(tail):
        native = tail / float(scale)
        if blocked is not None:
            rr, cc = _cells_under(native[1:-1], width, height)
            if blocked[rr, cc].any():
                return False
        return terrain is None or not _course_climbs_prepared(native, *terrain)

    attached = _joined_beside(rows, by_id, float(scale), accepts_join=accepts_join)
    attached.update(_staggered_joins(rows, by_id, float(scale), accepts_join=accepts_join))
    _open_shallow_joins(rows, by_id, main_feeder, float(scale), samples_per_cell,
                       attached=attached, accepts_join=accepts_join)
    for reach in rows:
        head, _tail, joined = shores.get(id(reach), (None, None, False))
        if joined and head is not None and reach.get("geometry_xy") is not None:
            # The lake's outflow runs into a junction other rivers feed: it
            # is drawn on to the junction ahead of the reach leaving it, and
            # the junction, where every feeder already ends, stays a point
            # of the reach (``keep_start``).
            reach["geometry_xy"] = _meet_lake_shores(
                np.asarray(reach["geometry_xy"], dtype=float) / float(scale),
                np.asarray(reach["path"], dtype=np.int64), width, height, standing,
                head=head, samples_per_cell=samples_per_cell, keep_start=True) * float(scale)
    if lake is not None and elevation is not None:
        _lake_crossings(rows, by_id, width, height, land=land, lake=lake,
                        elevation=elevation, scale=scale, samples_per_cell=samples_per_cell)
    return count


def _lake_shore_plan(rows, by_id, width: int, height: int, standing: np.ndarray, *,
                     land: Optional[np.ndarray] = None,
                     receiver: Optional[np.ndarray] = None) -> Dict[int, Tuple[Any, Any]]:
    """Which reaches end or begin at a lake:
    ``{id(reach): (head, tail, joined)}``.

    ``tail`` is the standing-water cell a reach's last cell drains into:
    hydrology ends a channel on the dry cell before the water
    (world/hydrology.py ``_link_reaches_through_lakes``). ``head`` is the
    routed cells from a lake cell down to the first cell of the reach its
    outflow gathers into, ``[water, dry, ..., first]``: the outflow leaves
    the lake by a dry cell and may run a few cells too small to be channel
    (``LAKE_OUTLET_ROUTE_CELLS``) first. ``joined`` says that first cell is
    a junction other rivers feed too: the outflow is drawn on to it ahead
    of the reach, and the junction stays where they meet. All come from
    ``receiver``; without it a reach ending beside standing water
    drains into the neighbour that continues its last leg, and no head is
    known. A reach ending in the sea, or joining another, has no tail.
    """
    flat = standing.reshape(-1)
    if flat.size != width * height or not flat.any():
        return {}
    ground = (np.asarray(land, dtype=bool).reshape(-1) if land is not None
              and np.size(land) == flat.size else np.ones(flat.size, dtype=bool))
    onward = None
    if receiver is not None and np.size(receiver) == flat.size:
        onward = np.asarray(receiver, dtype=np.int64).reshape(-1)
    plan: Dict[int, List[Any]] = {}
    starts: Dict[int, List[Dict[str, Any]]] = {}
    owned = np.zeros(flat.size, dtype=bool)
    for reach in rows:
        path = reach.get("path")
        if path is None or np.size(path) < 2:
            continue
        path = np.asarray(path, dtype=np.int64).reshape(-1)
        owned[path] = True
        starts.setdefault(int(path[0]), []).append(reach)
        last = int(path[-1])
        if by_id.get(int(reach.get("downstream_reach", -1))) is not None:
            continue
        if not ground[last] or flat[last]:
            continue
        tail = None
        if onward is not None:
            nxt = int(onward[last])
            if 0 <= nxt < flat.size and flat[nxt]:
                tail = nxt
        else:
            tail = _water_beside(path, width, height, standing)
        if tail is not None:
            plan[id(reach)] = [None, tail, False]
    if onward is not None:
        best: Dict[int, Tuple[Tuple[int, int, int], List[int], Dict[str, Any]]] = {}
        wet = np.flatnonzero(flat & (onward >= 0) & (onward < flat.size))
        out = onward[wet]
        leaving = ground[out] & ~flat[out]
        for water, first in zip(wet[leaving].tolist(), out[leaving].tolist()):
            route = [first]
            cursor = first
            while cursor not in starts and not owned[cursor] \
                    and len(route) <= LAKE_OUTLET_ROUTE_CELLS:
                cursor = int(onward[cursor])
                if not (0 <= cursor < flat.size) or flat[cursor] or not ground[cursor] \
                        or cursor in route:
                    break
                route.append(cursor)
            if route[-1] not in starts:
                continue
            row0, col0 = divmod(first, width)
            row1, col1 = divmod(water, width)
            diagonal = int(row0 != row1 and col0 != col1)
            for reach in starts[route[-1]]:
                fed = any(int(value) in by_id and by_id[int(value)].get("path") is not None
                          for value in reach.get("upstream_reaches", []) or [])
                rank = (len(route), diagonal, water)
                held = best.get(id(reach))
                if held is None or rank < held[0]:
                    best[id(reach)] = (rank, [water] + route, fed)
        for key, (_rank, head, fed) in best.items():
            entry = plan.setdefault(key, [None, None, False])
            entry[0], entry[2] = head, fed
    return {key: (value[0], value[1], bool(value[2]) if len(value) > 2 else False)
            for key, value in plan.items()}


#: What a lake's outflow (``lake_outflow_reaches``) does not take from the
#: river it joins: that river's links, its name and its own drawing.
_OUTFLOW_NOT_INHERITED = frozenset({
    "lake_outlet_reach", "through_lakes", "lake_inflow_reaches", "source_lakes",
    "lake_crossing_xy", "through_hidden_lake", "course", "culvert", "culvert_outlet_reach",
    "culvert_inflow_reaches", "distributary_of", "delta_index", "point_drainage",
    "end_mean_discharge_m3s"})


def lake_outflow_reaches(reaches: Iterable[Dict[str, Any]], width: int, height: int,
                         standing: Optional[np.ndarray], receiver: Optional[np.ndarray], *,
                         land: Optional[np.ndarray] = None,
                         drainage: Optional[np.ndarray] = None,
                         scale: float = 1.0,
                         samples_per_cell: int = SAMPLES_PER_CELL) -> List[Dict[str, Any]]:
    """A drawn reach for each lake whose outflow joins a river part-way
    along one of its reaches, not at a junction: the short line from the
    lake's shore to the point where it meets that river.

    Hydrology splits a reach where the outflow of a lake rivers feed meets
    it (world/hydrology.py ``_link_reaches_through_lakes``), and a lake
    draining into a reach's first cell is drawn on to it
    (``_meet_lake_shores``), but a lake no river feeds keeps the reach
    whole, so its outflow belonged to no reach and no line left the lake.
    Each is a reach of its own for drawing only, numbered after every
    reach (``reaches`` with their ``geometry_xy``, scaled by ``scale``), so
    the river it joins and every other course keep their lines and
    numbers: ``lake_outflow_into`` names the river, ``downstream_reach`` is
    -1 so no drawing treats it as a feeder that shows or widens the river,
    and it is drawn wherever the river is drawn at the join
    (``path_drainage_km2`` and ``basin_km2`` are the river's there). Its
    ``path`` is the lake cell and the routed cells down to the join, and it
    is as wide as the share of the river's water the lake gives at the join.
    """
    rows = [reach for reach in reaches
            if reach.get("path") is not None and np.size(reach["path"]) >= 2
            and reach.get("geometry_xy") is not None and len(reach["geometry_xy"]) >= 2]
    if standing is None or receiver is None or not rows:
        return []
    flat = np.asarray(standing, dtype=bool).reshape(-1)
    if flat.size != width * height or np.size(receiver) != flat.size or not flat.any():
        return []
    onward = np.asarray(receiver, dtype=np.int64).reshape(-1)
    ground = (np.asarray(land, dtype=bool).reshape(-1) if land is not None
              and np.size(land) == flat.size else np.ones(flat.size, dtype=bool))
    area = (np.asarray(drainage, dtype=float).reshape(-1) if drainage is not None
            and np.size(drainage) == flat.size else None)
    starts = set()
    owner: Dict[int, Tuple[Dict[str, Any], int]] = {}
    for reach in rows:
        path = np.asarray(reach["path"], dtype=np.int64).reshape(-1)
        starts.add(int(path[0]))
        for index, cell in enumerate(path[1:].tolist(), start=1):
            owner.setdefault(int(cell), (reach, index))
    standing_grid = flat.reshape(height, width)
    best: Dict[Tuple[int, int], Tuple[Tuple[int, int, int], List[int]]] = {}
    wet = np.flatnonzero(flat & (onward >= 0) & (onward < flat.size))
    out = onward[wet]
    leaving = ground[out] & ~flat[out]
    for water, first in zip(wet[leaving].tolist(), out[leaving].tolist()):
        # The outflow's route, as _lake_shore_plan walks it.
        route = [first]
        cursor = first
        while cursor not in starts and cursor not in owner \
                and len(route) <= LAKE_OUTLET_ROUTE_CELLS:
            cursor = int(onward[cursor])
            if not (0 <= cursor < flat.size) or flat[cursor] or cursor in route:
                break
            # It may meet the river at its mouth, the sea cell it ends on.
            if not ground[cursor] and cursor not in owner:
                break
            route.append(cursor)
        join = route[-1]
        if join in starts or join not in owner:
            continue
        row0, col0 = divmod(first, width)
        row1, col1 = divmod(water, width)
        rank = (len(route), int(row0 != row1 and col0 != col1), water)
        key = (id(owner[join][0]), join)
        if key not in best or rank < best[key][0]:
            best[key] = (rank, [water] + route)
    if not best:
        return []
    next_id = 1 + max(int(reach.get("id", index)) for index, reach in enumerate(reaches))
    made = []
    for _rank, cells in sorted(best.values()):
        water, route = cells[0], cells[1:]
        reach, index = owner[route[-1]]
        drawn = np.asarray(reach["geometry_xy"], dtype=float)
        course = drawn / float(scale)
        path = np.asarray(reach["path"], dtype=np.int64).reshape(-1)
        legs = len(path) - 1
        row, column = divmod(route[-1], width)
        if (len(course) - 1) % legs == 0:
            # The river's point at the join cell: its course keeps a
            # routed cell's place among its samples.
            at = index * ((len(course) - 1) // legs)
        else:
            gap = course - np.array([column + 0.5, row + 0.5])
            gap[:, 0] -= width * np.round(gap[:, 0] / width)
            at = int(np.argmin(np.hypot(gap[:, 0], gap[:, 1])))
        meet = course[at].copy()
        rows_, columns = np.divmod(np.asarray(route, dtype=np.int64), int(width))
        centres = np.column_stack((_unwrap(columns, int(width)), rows_ + 0.5))
        centres[:, 0] += width * round((meet[0] - centres[-1, 0]) / width)
        outlet = centres[0].copy()
        centres[-1] = meet
        toward = outlet - (centres[1] if len(centres) > 1 else meet)
        if float(np.hypot(*toward)) < 1e-6:
            # The river passes the join cell's centre: aim at the lake.
            wr, wc = divmod(water, width)
            toward = np.array([(wc - column + width // 2) % width - width // 2, wr - row],
                              dtype=float)
        offset = _shore_offset(route[0], water, width, standing_grid, toward)
        if offset is None:
            continue
        anchors = np.vstack([outlet + offset, centres])
        samples = max(2, int(samples_per_cell))
        line = (_catmull_rom(anchors, samples) if len(anchors) > 2
                else _resampled(anchors, samples + 1))
        line[:, 0] = np.mod(line[:, 0], width)
        line[:, 1] = np.clip(line[:, 1], 0.0, float(height))
        line = line * float(scale) if scale != 1.0 else line
        # It ends on the river's own point, to the bit.
        line[-1] = drawn[at]
        stub = {name: value for name, value in reach.items() if name not in _OUTFLOW_NOT_INHERITED}
        # The share of the river's water at the join the lake gives.
        share = 1.0
        if area is not None and area[route[-1]] > 0.0:
            share = float(np.clip(area[water] / area[route[-1]], 0.0, 1.0))
        for name in ("mean_discharge_m3s", "minimum_discharge_m3s", "peak_discharge_m3s"):
            if name in stub:
                stub[name] = float(stub[name] or 0.0) * share
        river_area = (np.asarray(reach["path_drainage_km2"], dtype=float)
                      if reach.get("path_drainage_km2") is not None
                      else (area[path] if area is not None else None))
        if river_area is not None and len(river_area) == len(path):
            stub["path_drainage_km2"] = np.full(
                len(cells), float(np.maximum.accumulate(river_area)[index]))
        elif "path_drainage_km2" in stub:
            stub["path_drainage_km2"] = None
        stub.update({
            "id": next_id,
            "lake_outflow_into": int(reach.get("id", -1)),
            "upstream_reaches": [],
            "downstream_reach": -1,
            "stream_order": 1,
            "path": np.asarray(cells, dtype=np.int64),
            "ends_in_sea": not bool(ground[route[-1]]),
            "length_km": float(reach.get("length_km", 0.0) or 0.0) * len(route) / max(legs, 1),
            "geometry_xy": line,
            "geometry_terrain_fallback": False,
            "geometry_terrain_fallback_legs": 0,
        })
        made.append(stub)
        next_id += 1
    return made


def with_lake_outflows(hydro: Any) -> List[Dict[str, Any]]:
    """A water stage's drawn reaches with its lakes' outflows that join a
    river part-way along (``lake_outflow_reaches``), for the sheets and
    vector exports a build draws from its own simulation. Reaches rebuilt
    from a saved world already carry them (world/upsample.py
    ``saved_river_reaches``) and are returned as they are."""
    reaches = list(getattr(hydro, "river_reaches", None) or [])
    if not reaches or any("lake_outflow_into" in reach for reach in reaches):
        return reaches
    if float(getattr(hydro, "drawing_scale", 1) or 1) != 1.0:
        return reaches
    lake = getattr(hydro, "lake", None)
    receiver = getattr(hydro, "channel_downstream", None)
    if lake is None or receiver is None or np.ndim(lake) != 2:
        return reaches
    standing = np.asarray(lake, dtype=bool)
    salt = getattr(hydro, "salt_pan", None)
    if salt is not None and np.shape(salt) == standing.shape:
        standing = standing | np.asarray(salt, dtype=bool)
    height, width = standing.shape
    return reaches + lake_outflow_reaches(
        reaches, width, height, standing, receiver, land=getattr(hydro, "land", None),
        drainage=getattr(hydro, "drainage_km2", None))


def _water_beside(path: np.ndarray, width: int, height: int,
                  standing: np.ndarray) -> Optional[int]:
    """The standing-water neighbour of a reach's last cell that its last leg
    runs on into (one across an edge before one across a corner), or None."""
    row, column = divmod(int(path[-1]), width)
    leg = _leg_direction(path, width, at_start=False)
    choice, score = None, -np.inf
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if not (dr or dc) or not 0 <= row + dr < height:
                continue
            cell = (row + dr) * width + (column + dc) % width
            if not standing.reshape(-1)[cell]:
                continue
            value = (0.0 if leg is None else float(np.dot(_unit((dc, dr)), leg))) \
                + (0.0 if dr and dc else 2.0)
            if value > score:
                choice, score = cell, value
    return choice


def _shore_offset(dry: int, water: int, width: int, standing: np.ndarray,
                  toward: Optional[np.ndarray]) -> Optional[np.ndarray]:
    """Where a river between a dry cell and the standing water beside it
    meets the water's edge, from the dry cell's centre in cell units, a hair
    inside the dry cell (``SHORE_INSET_CELLS``); None if not neighbours.

    Across an edge it is the middle of that edge. Across a corner it is the
    middle of an edge of the water's that faces one of the two cells between
    them (a lake cell there gives the dry cell's own edge with it), the one
    lying more along ``toward``: maps draw a lake's edge as its cells, as a
    smoothed sign or as a contour between the cells' centres, and all three
    pass through the middles of its edges, but only the first through its
    corners.
    """
    row0, col0 = divmod(int(dry), width)
    row1, col1 = divmod(int(water), width)
    dr = row1 - row0
    dc = (col1 - col0 + width // 2) % width - width // 2
    if max(abs(dr), abs(dc)) != 1:
        return None
    if not dr or not dc:
        offset = np.array([0.5 * dc, 0.5 * dr])
    elif standing[row0, (col0 + dc) % width]:
        offset = np.array([0.5 * dc, 0.0])
    elif standing[row1, col0]:
        offset = np.array([0.0, 0.5 * dr])
    else:
        across = np.array([1.0 * dc, 0.5 * dr])
        down = np.array([0.5 * dc, 1.0 * dr])
        aim = _unit(toward)
        offset = across if aim is None or np.dot(across, aim) >= np.dot(down, aim) else down
    return offset * (1.0 - SHORE_INSET_CELLS / float(np.linalg.norm(offset)))


def _resampled(points: np.ndarray, count: int) -> np.ndarray:
    """``count`` points evenly along a polyline, its two ends kept."""
    along = np.r_[0.0, np.cumsum(np.hypot(*np.diff(points, axis=0).T))]
    if along[-1] <= 1e-12:
        return np.repeat(points[:1], count, axis=0)
    at = np.linspace(0.0, along[-1], count)
    out = np.column_stack((np.interp(at, along, points[:, 0]), np.interp(at, along, points[:, 1])))
    out[0], out[-1] = points[0], points[-1]
    return out


def _meet_lake_shores(course: np.ndarray, path: np.ndarray, width: int, height: int,
                      standing: np.ndarray, *, head=None, tail=None,
                      samples_per_cell: int = SAMPLES_PER_CELL,
                      keep_start: bool = False) -> np.ndarray:
    """A course run on to the shore of the lake it drains into (``tail``,
    the lake cell) and started at the shore of the lake it leaves (``head``,
    the routed cells from the lake cell to its first; ``_lake_shore_plan``).

    Hydrology ends a river on the dry cell before a lake and starts the one
    leaving it below the outlet, so both were drawn half a cell or more off
    the lake's edge, and a river looked to stop short of the lake. The course
    keeps its samples: the last leg is drawn on to the shore, and the first
    leg (with as many more as the outflow ran cells before it gathered a
    channel) from it, each resampled along its new length, so a drawing that
    reads a point's routed cell by its place (world/river_display.py) reads
    the same cells. ``keep_start`` keeps the course's first point among its
    samples: the start of a reach other rivers feed is the junction they
    end at, and the outflow is drawn on to it.
    """
    out = np.asarray(course, dtype=float).copy()
    if len(out) < 2:
        return out
    # Unwrapped across the seam while it is redrawn.
    jumps = np.diff(out[:, 0])
    out[1:, 0] += np.cumsum(np.where(jumps > width / 2, -width,
                                     np.where(jumps < -width / 2, width, 0.0)))
    legs = len(path) - 1
    per_leg = (len(out) - 1) // legs if legs and (len(out) - 1) % legs == 0 else len(out) - 1
    if tail is not None:
        offset = _shore_offset(int(path[-1]), int(tail), width, standing, out[-1] - out[-2])
        if offset is not None:
            span = per_leg
            out[-span - 1:] = _resampled(np.vstack([out[-span - 1:], out[-1] + offset]), span + 1)
    if head is not None:
        water, route = int(head[0]), [int(cell) for cell in head[1:]]
        rows, columns = np.divmod(np.asarray(route, dtype=np.int64), int(width))
        centres = np.column_stack((_unwrap(columns, int(width)), rows + 0.5))
        centres[:, 0] += width * round((out[0, 0] - centres[-1, 0]) / width)
        # The shore is found from the dry cell's centre: where the outflow
        # gathers at once, the course's first point may be eased off it.
        outlet = centres[0].copy()
        centres[-1] = out[0]
        after = centres[1] if len(centres) > 1 else out[1]
        offset = _shore_offset(route[0], water, width, standing, outlet - after)
        if offset is not None:
            anchors = np.vstack([outlet + offset, centres])
            lead = (_catmull_rom(anchors, max(2, int(samples_per_cell)),
                                 exit_=_unit(out[1] - out[0]))
                    if len(anchors) > 2 else anchors)
            span = per_leg * min(len(route), max(legs, 1)) if per_leg < len(out) - 1 else per_leg
            span = min(span, len(out) - 1)
            if not keep_start:
                out[:span + 1] = _resampled(np.vstack([lead[:-1], out[:span + 1]]), span + 1)
            elif span >= 2:
                # The samples shared by length between the outflow and the
                # stretch below the junction, the junction a sample of both.
                before = float(np.hypot(*np.diff(lead, axis=0).T).sum())
                after = float(np.hypot(*np.diff(out[:span + 1], axis=0).T).sum())
                share = int(round(span * before / max(before + after, 1e-9)))
                share = min(max(share, 1), span - 1)
                joined = np.vstack([_resampled(lead, share + 1)[:-1],
                                    _resampled(out[:span + 1], span - share + 1)])
                out[:span + 1] = joined
    out[:, 0] = np.mod(out[:, 0], width)
    out[:, 1] = np.clip(out[:, 1], 0.0, float(height))
    return out


def _point_along(points: np.ndarray, distance: float) -> np.ndarray:
    """The point ``distance`` along a course from its start (its end when
    it is shorter)."""
    along = np.r_[0.0, np.cumsum(np.hypot(*np.diff(points, axis=0).T))]
    return np.array([np.interp(distance, along, points[:, 0]),
                     np.interp(distance, along, points[:, 1])])


def _ended_at(points: np.ndarray, last: int, end: np.ndarray,
              tangent: Optional[np.ndarray] = None, *, degrees=40.0,
              exit_strength: float = 1.0, accepts_join=None) -> np.ndarray:
    """Keep the course to ``last`` and join ``end`` from its own side.

    Keep the old straight join where the curve would enter water or climb.
    The sample count stays fixed: drawings read flow by a point's place.
    """
    count = len(points) - last - 1
    if count <= 0:
        return points
    chord = end - points[last]
    arrive = _confluence_tangent(chord, tangent, degrees=degrees)
    tail = np.linspace(0.0, 1.0, count + 1)[1:, None]
    straight = points[last] + tail * chord
    if arrive is None or count < 2:
        return np.vstack([points[:last + 1], straight])
    leave = _unit(points[last] - points[last - 1]) if last else _unit(chord)
    if leave is None:
        leave = arrive
    leg = float(np.linalg.norm(chord))
    curved = _hermite(points[last], leave * leg, end, arrive * (leg * exit_strength), count)
    if accepts_join is not None and not accepts_join(np.vstack([points[last], curved])):
        curved = straight
    return np.vstack([points[:last + 1], curved])


def _open_shallow_joins(rows, by_id, main_feeder, scale, samples, *, attached, accepts_join):
    """Open shallow ordinary joins using the finished courses at the junction."""
    span = 0.2 * scale

    def direction(points):
        # For an ordinarily sampled course four points cover the look-ahead.
        short = points[:4]
        if len(points) > len(short) and np.hypot(*np.diff(short, axis=0).T).sum() < span:
            short = points
        return _unit(_point_along(short, span) - short[0])

    for reach in rows:
        if id(reach) in attached:
            continue  # Keep both courses in an already repositioned join.
        points = reach.get("geometry_xy")
        downstream = by_id.get(int(reach.get("downstream_reach", -1)))
        if points is None or downstream is None or main_feeder(downstream) is reach:
            continue
        trunk = downstream.get("geometry_xy")
        if trunk is None or len(trunk) < 2 or len(points) < 3:
            continue
        if not np.array_equal(points[-1], trunk[0]):
            continue  # Early or staggered joins already follow their own targets.
        tangent = direction(trunk)
        reverse_approach = direction(points[::-1])
        if (tangent is None or reverse_approach is None
                or -np.dot(tangent, reverse_approach) <= _ACUTE_JOIN_COS):
            continue
        last = max(1, len(points) - samples - 1)
        # The sampled approach also turns along the chord, so the drawn
        # angle is wider than the endpoint tangent of this short Hermite tail.
        trial = _ended_at(points, last, points[-1], tangent, degrees=26.5)
        def acceptable(course, start):
            incoming = direction(course[::-1])
            return (incoming is not None
                    and _WIDE_JOIN_COS <= -np.dot(tangent, incoming) <= _NEAR_PARALLEL_JOIN_COS
                    and accepts_join(course[start:]))

        if acceptable(trial, last):
            reach["geometry_xy"] = trial
            continue

        # If the longer curve climbs adjacent ground, turn the last two
        # segments more sharply inside the cell the junction already occupies.
        # A straight segment between points inside this cell cannot cross any
        # water or rising ground. Keep the original entry to the cell as well.
        last = len(points) - 3
        if last < 1:
            continue
        terminal = np.floor(points[-1] / scale)
        if not np.all(np.floor(points[last:] / scale) == terminal):
            continue
        short = _ended_at(points, last, points[-1], tangent, degrees=55.0, exit_strength=2.0)
        tail = short[last:]
        chord = tail[-1] - tail[0]
        if (np.all(np.floor(tail / scale) == terminal)
                and np.all(np.diff(tail, axis=0) @ chord > 0.0)
                and acceptable(short, last)):
            reach["geometry_xy"] = short


def _staggered_joins(rows, by_id, scale: float, *, accepts_join=None) -> set[int]:
    """Where three or more courses end at the start of the reach they feed
    (the world routes them all into one cell, and every reach meeting there
    is drawn to one point), the main feeder and the largest tributary keep
    that point and each smaller tributary, largest first, joins
    :data:`STAR_SPACING_CELLS` further down the reach: its course is cut
    back by as much and drawn on to that point. A star of rivers meeting
    at one point became, on a sharpened window, a star of channels."""
    attached = set()
    spacing = STAR_SPACING_CELLS * scale
    for reach in rows:
        course = reach.get("geometry_xy")
        if course is None or len(course) < 2:
            continue
        trunk = np.asarray(course, dtype=float)
        meeting = trunk[0]
        feeders = [by_id[int(value)] for value in reach.get("upstream_reaches", []) or []
                   if int(value) in by_id and by_id[int(value)].get("geometry_xy") is not None]
        feeders = [row for row in feeders if len(row["geometry_xy"]) >= 2
                   and np.hypot(*(np.asarray(row["geometry_xy"][-1], dtype=float) - meeting))
                   < 0.05 * scale]
        if len(feeders) < 3:
            continue
        feeders.sort(key=lambda row: float(row.get("mean_discharge_m3s", 0.0) or 0.0),
                     reverse=True)
        along = float(np.hypot(*np.diff(trunk, axis=0).T).sum())
        for k, row in enumerate(feeders[2:], start=1):
            shift = min(k * spacing, 0.8 * along)
            if shift <= 0.0:
                continue
            points = np.asarray(row["geometry_xy"], dtype=float)
            away = np.flatnonzero(np.hypot(*(points - meeting).T) > shift)
            attached.update((id(reach), id(row)))
            row["geometry_xy"] = _ended_at(points, int(away[-1]) if away.size else 0,
                                           _point_along(trunk, shift),
                                           _point_along(trunk, min(shift + 0.1 * scale, along))
                                           - _point_along(trunk, max(0.0, shift - 0.1 * scale)),
                                           accepts_join=accepts_join)
    return attached


def _joined_beside(rows, by_id, scale: float, *, accepts_join=None) -> set[int]:
    """Each tributary that runs beside the river it joins before its junction
    ends where it first comes within :data:`BESIDE_CELLS` of it, at the
    nearest point of that river's course: it joins there, not alongside.

    The world routes water cell to cell, and a tributary may run in the cell
    beside its trunk for several cells before it steps into it; drawn, the
    two ran side by side a fraction of a cell apart and met at a sharp
    point, or drew a loop where both entered one cell. The river it joins
    is the reach it flows into and the larger reaches feeding that one (the
    largest, the main stem, never joins early); the last
    :data:`JOIN_REACH_CELLS` before its junction are the join itself."""
    attached = set()
    near = BESIDE_CELLS * scale
    tail = JOIN_REACH_CELLS * scale
    for reach in rows:
        course = reach.get("geometry_xy")
        downstream = by_id.get(int(reach.get("downstream_reach", -1)))
        if course is None or downstream is None or downstream.get("geometry_xy") is None:
            continue
        points = np.asarray(course, dtype=float)
        if len(points) < 3:
            continue
        # Only a tributary joins early: the reaches it may join are the one
        # below and those feeding it that carry more water.
        size = (float(reach.get("mean_discharge_m3s", 0.0) or 0.0), -int(reach.get("id", 0)))
        siblings = [by_id[int(value)] for value in downstream.get("upstream_reaches", []) or []
                    if int(value) in by_id and by_id[int(value)] is not reach]
        others = [downstream] + [row for row in siblings if row.get("geometry_xy") is not None
                                 and (float(row.get("mean_discharge_m3s", 0.0) or 0.0),
                                      -int(row.get("id", 0))) > size]
        if len(others) == 1 and siblings:
            continue
        along = np.r_[0.0, np.cumsum(np.hypot(*np.diff(points, axis=0).T))]
        before = points[along < along[-1] - tail]
        if not len(before):
            continue
        low = before.min(axis=0) - near
        high = before.max(axis=0) + near
        targets = [other for other in others if len(other["geometry_xy"]) >= 2]
        courses = [np.asarray(other["geometry_xy"], dtype=float) for other in targets]
        if not courses:
            continue
        target = np.concatenate(courses)
        tangents = np.concatenate([_gradient(course) for course in courses])
        nearby = np.all((target >= low) & (target <= high), axis=1)
        target, tangents = target[nearby], tangents[nearby]
        if not len(target):
            continue
        gap = np.hypot(before[:, None, 0] - target[None, :, 0],
                       before[:, None, 1] - target[None, :, 1])
        close = np.flatnonzero(gap.min(axis=1) < near)
        if not close.size:
            continue
        first = int(close[0])
        nearest = int(np.argmin(gap[first]))
        selected = np.flatnonzero(nearby)[nearest]
        owner = np.searchsorted(np.cumsum([len(course) for course in courses]), selected, side="right")
        attached.update((id(reach), id(targets[owner])))
        reach["geometry_xy"] = _ended_at(points, first, target[nearest], tangents[nearest],
                                        accepts_join=accepts_join)
    return attached


def _lake_crossings(rows, by_id, width, height, *, land, lake, elevation, scale,
                    samples_per_cell):
    """``lake_crossing_xy`` on every reach whose water runs on through a lake
    to a reach with a course (``lake_outlet_reach``): the drawn course from
    its last point across the lake and down the ground below its outlet to
    the leaving reach's first point (``lake_crossing``), in the units of
    ``geometry_xy``, or None where no crossing is found. A drawing that hides
    the lake draws the river along it (world/river_display.py)."""
    lake = np.asarray(lake, dtype=bool)
    ground = np.asarray(land, dtype=bool) if land is not None else np.ones_like(lake)
    elevation = np.asarray(elevation, dtype=float)
    if lake.shape != (height, width) or elevation.shape != (height, width) \
            or ground.shape != (height, width):
        return
    for reach in rows:
        target = by_id.get(int(reach.get("lake_outlet_reach", -1)))
        if target is None or target is reach:
            continue
        own, onward = reach.get("geometry_xy"), target.get("geometry_xy")
        path, after = reach.get("path"), target.get("path")
        if own is None or onward is None or path is None or after is None:
            continue
        if len(own) < 2 or len(onward) < 2 or len(path) < 1 or len(after) < 1:
            continue
        cells = lake_crossing(int(np.asarray(path).reshape(-1)[-1]),
                              int(np.asarray(after).reshape(-1)[0]),
                              width, height, ground=ground, lake=lake, elevation=elevation)
        reach["lake_crossing_xy"] = None
        if cells is None:
            continue
        reach["lake_crossing_xy"] = _crossing_course(
            cells, np.asarray(own, dtype=float) / scale, np.asarray(onward, dtype=float) / scale,
            width, samples_per_cell) * scale


def lake_crossing(start: int, goal: int, width: int, height: int, *, ground: np.ndarray,
                  lake: np.ndarray, elevation: np.ndarray) -> Optional[List[int]]:
    """The cells from a river's last cell before a lake to the first cell of
    the reach its water leaves by, or None.

    A river stops at a lake's shore and the reach leaving the lake starts
    where its outflow, run down from the outlet, next gathers a channel:
    across the lake, out at its outlet, and down the ground below. The
    cheapest walk between the two, cell to neighbouring cell, keeps to the
    lake's water (``LAKE_CROSSING_WATER_COST``), pays for every metre it
    climbs from one dry cell to the next (``LAKE_CROSSING_CLIMB_M``), never
    enters the sea, and searches only near the two ends. A walk longer than
    ``LAKE_CROSSING_MAX_CELLS`` is not drawn.
    """
    import heapq

    start_row, start_col = divmod(int(start), int(width))
    goal_row, goal_col = divmod(int(goal), int(width))
    # Columns as an unwrapped run from the start, so the box may cross the seam.
    delta = (goal_col - start_col + width // 2) % width - width // 2
    margin = LAKE_CROSSING_MARGIN_CELLS
    row0 = max(0, min(start_row, goal_row) - margin)
    row1 = min(height - 1, max(start_row, goal_row) + margin)
    col0 = min(0, delta) - margin
    col1 = max(0, delta) + margin
    if (col1 - col0 + 1) >= width or max(row1 - row0, abs(delta)) > LAKE_CROSSING_MAX_CELLS:
        return None
    box_w = col1 - col0 + 1
    rows = np.arange(row0, row1 + 1)
    columns = np.mod(start_col + np.arange(col0, col1 + 1), width)
    wet = np.asarray(lake, dtype=bool)[np.ix_(rows, columns)]
    dry = np.asarray(ground, dtype=bool)[np.ix_(rows, columns)] & ~wet
    height_m = np.asarray(elevation, dtype=float)[np.ix_(rows, columns)]
    passable = wet | dry
    source = (start_row - row0, -col0)
    target = (goal_row - row0, delta - col0)
    box_h = len(rows)
    # Walked as Python's own numbers, row by row: the same float64 sums.
    wet, dry = wet.ravel().tolist(), dry.ravel().tolist()
    passable, height_m = passable.ravel().tolist(), height_m.ravel().tolist()
    cost = [math.inf] * (box_h * box_w)
    steps = [0] * (box_h * box_w)
    parent = [-1] * (box_h * box_w)
    cost[source[0] * box_w + source[1]] = 0.0
    goal_at = target[0] * box_w + target[1]
    shore_m = height_m[source[0] * box_w + source[1]]
    queue = [(0.0, source[0], source[1])]
    while queue:
        value, r, c = heapq.heappop(queue)
        here = r * box_w + c
        if value > cost[here]:
            continue
        if (r, c) == target:
            break
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if not dr and not dc:
                    continue
                nr, nc = r + dr, c + dc
                if not (0 <= nr < box_h and 0 <= nc < box_w):
                    continue
                there = nr * box_w + nc
                if not passable[there] and there != goal_at:
                    continue
                step = math.sqrt(2.0) if dr and dc else 1.0
                if wet[there]:
                    step *= LAKE_CROSSING_WATER_COST
                else:
                    # Up from dry ground, or out of the water above where
                    # the river came in: no lake stands higher than that.
                    below = height_m[here] if dry[here] else shore_m
                    step += max(0.0, height_m[there] - below) / LAKE_CROSSING_CLIMB_M
                trial = value + step
                if trial < cost[there]:
                    cost[there] = trial
                    steps[there] = steps[here] + 1
                    parent[there] = here
                    heapq.heappush(queue, (trial, nr, nc))
    if not math.isfinite(cost[goal_at]) or steps[goal_at] > LAKE_CROSSING_MAX_CELLS:
        return None
    walk = []
    cursor = goal_at
    while cursor >= 0:
        r, c = divmod(cursor, box_w)
        walk.append(int(rows[r]) * width + int(columns[c]))
        cursor = parent[cursor]
    walk.reverse()
    return walk


def _crossing_course(cells: Sequence[int], own: np.ndarray, onward: np.ndarray,
                     width: int, samples_per_cell: int) -> np.ndarray:
    """A crossing's cells drawn as a course: from the river's last drawn
    point to the leaving reach's first, through the cells' centres eased
    toward their neighbours, leaving and arriving along the two courses."""
    rows, columns = np.divmod(np.asarray(cells, dtype=np.int64), int(width))
    points = np.column_stack((_unwrap(columns, int(width)), rows + 0.5))
    # On the river's own drawn ends, the crossing's columns run on from them.
    points[:, 0] += width * round((own[-1, 0] - points[0, 0]) / width)
    end = onward[0].copy()
    end[0] += width * round((points[-1, 0] - end[0]) / width)
    points[0] = own[-1]
    points[-1] = end
    legs = np.array([own[-1] - own[-2], onward[1] - onward[0]])
    legs[:, 0] -= width * np.round(legs[:, 0] / width)
    leaving, arriving = _unit(legs[0]), _unit(legs[1])
    # Eased through the cells; where easing cuts a corner into a cell the
    # walk does not visit (the bank of a narrow lake, a ridge in a bend), the
    # spline through their centres, and failing that the walk itself.
    walked = {(int(r), int(c)) for r, c in zip(rows, columns)}

    def within(course):
        # A diagonal step passes its two cells' shared corner: a point is
        # within the walk if it is a hair from one of the walk's cells.
        inside = np.zeros(len(course), dtype=bool)
        for dy in (-1e-6, 1e-6):
            for dx in (-1e-6, 1e-6):
                under = zip(np.floor(course[:, 1] + dy).astype(np.int64),
                            np.mod(np.floor(course[:, 0] + dx).astype(np.int64), int(width)))
                inside |= np.fromiter((cell in walked for cell in under), dtype=bool,
                                      count=len(course))
        return bool(inside.all())

    if len(points) == 2:
        span = float(np.linalg.norm(points[1] - points[0]))
        count = max(2, int(math.ceil(samples_per_cell * span)))
        course = np.vstack([points[:1], _hermite(
            points[0], (leaving if leaving is not None else 0.0) * span,
            points[1], (arriving if arriving is not None else 0.0) * span, count)])
        if within(course):
            return course
    else:
        eased = points.copy()
        for _ in range(EASING_PASSES):
            eased[1:-1] = 0.25 * eased[:-2] + 0.5 * eased[1:-1] + 0.25 * eased[2:]
        for anchors in (eased, points):
            course = _catmull_rom(anchors, samples_per_cell, entry=leaving, exit_=arriving)
            if within(course):
                return course
    t = _unit_steps(samples_per_cell + 1)[1:, None]
    return np.vstack([points[:1]] + [a + (b - a) * t for a, b in zip(points[:-1], points[1:])])


def _river_lines(rows, main_feeder, width, height, meander_scale, *, terrain=None,
                 blocked=None, dlat_km=1.0, cell_x_km=1.0, planar=None, seed=0, memo=None):
    """Where each routed cell is drawn, and where each reach's meanders start.

    A river is a run of reaches each the largest feeder of the next, from a
    head to where it joins a larger river, a lake or the sea. Its cells are
    eased toward their neighbours along the whole river (``_drawn_anchors``
    did it a reach at a time) and swung across it (``_swing_field``, as far
    as ``swing_amplitude`` lets each reach), within ``ANCHOR_SHIFT_CELLS``
    of their centres: a river's bends span many
    reaches, and most reaches are two or three cells between junctions, too
    short to bend at all on their own. Larger rivers are laid first; a
    tributary ends where its river draws the junction. A river's head and
    its last cell (a mouth, a lake shore) stay on their centres, as do the
    cells of a top or bottom row. Returns ``{cell: (dx, dy)}``.

    On even ground a river's bends reach past its routed cells, up to
    ``RIVER_SWING_CELLS`` from their centres: a channel routed straight down
    a row or a column for ten cells, drawn inside them, still read as a
    ruled line on a world sheet. Its course is let out only where the
    ground beside it is no higher than the river already runs (``terrain``,
    the course walked as ``_climbing_segments`` walks it) and dry
    (``blocked``): across a plain it swings, in a valley it keeps to the
    floor its cells are. ``memo`` gives back a river an earlier build laid
    when nothing it reads changed (:class:`CourseMemo`).
    """
    children = {}
    for reach in rows:
        main = main_feeder(reach) if reach.get("path") is not None else None
        if main is not None:
            children[int(main.get("id", -1))] = reach
    rivers = []
    for reach in rows:
        if reach.get("path") is None or len(reach["path"]) < 2 or main_feeder(reach) is not None:
            continue
        chain = [reach]
        while int(chain[-1].get("id", -1)) in children and len(chain) <= len(rows):
            chain.append(children[int(chain[-1].get("id", -1))])
        rivers.append(chain)
    rivers.sort(key=lambda chain: (-max(float(row.get("mean_discharge_m3s", 0.0) or 0.0)
                                        for row in chain), -len(chain)))
    shifts = {}
    for chain in rivers:
        cells, owner = [], []
        for row in chain:
            path = [int(c) for c in np.asarray(row["path"]).reshape(-1)]
            for c in (path if not cells else path[1:]):
                cells.append(c)
                owner.append(row)
        # The river's wander, each cell swinging as far as its own reach may.
        attributes = []
        for row in owner:
            values = {key: round(float(row.get(key, default) or 0.0), 6)
                      for key, default in (("sinuosity_target", 1.0), ("confinement", 0.5))}
            values["morphology"] = str(row.get("morphology", "") or "")
            attributes.append(values)
        held = key = None
        if memo is not None:
            key = memo.line_key(cells, attributes, shifts.get(cells[-1]))
            held = memo.recall_line(key, cells, width, height)
        shift = held if held is not None else _river_line(
            cells, attributes, shifts.get(cells[-1], (0.0, 0.0)), width, height, meander_scale,
            terrain=terrain, blocked=blocked, dlat_km=dlat_km, cell_x_km=cell_x_km,
            planar=planar, seed=seed)
        if memo is not None and held is None:
            memo.remember_line(key, shift)
        for index, cell in enumerate(cells):
            if cell not in shifts:
                shifts[cell] = (float(shift[index, 0]), float(shift[index, 1]))
    return shifts


def _river_line(cells, attributes, end_shift, width, height, meander_scale, *, terrain,
                blocked, dlat_km, cell_x_km=1.0, planar=None, seed):
    """Where each of one river's ``cells`` is drawn off its centre
    (``_river_lines``); ``end_shift`` is where the river it joins draws
    their junction, ``attributes`` each cell's reach values."""
    rows_of, columns = np.divmod(np.asarray(cells, dtype=np.int64), int(width))
    centres = np.column_stack((_unwrap(columns, int(width)), rows_of + 0.5))
    eased = centres.copy()
    for _ in range(EASING_PASSES):
        eased[1:-1] = 0.25 * eased[:-2] + 0.5 * eased[1:-1] + 0.25 * eased[2:]
    steps = np.linalg.norm(np.diff(eased, axis=0), axis=1)
    distance = np.concatenate(([0.0], np.cumsum(steps)))
    total = float(distance[-1])
    # The river's wander, each cell swinging as far as its own reach may.
    reach_amplitude = np.array([swing_amplitude(values, meander_scale=meander_scale,
                                                length_cells=total) for values in attributes])
    offset = np.zeros(len(cells))
    if reach_amplitude.max(initial=0.0) > 0.0 and total > 0.0:
        # The swing is the ground's (``_swing_field``), read where each
        # cell is drawn: a river is bent by where it runs, not by how
        # far it has come, so a change at its head moves no bend below.
        amplitude = np.convolve(_edge_pad(reach_amplitude, 1),
                                np.ones(3) / 3.0, mode="valid")
        offset = amplitude * _swing_field(eased, width, height, dlat_km, seed,
                                          cell_x_km=cell_x_km, planar=planar)
        # Coming to its ends: a river's head, its mouth, the junction
        # with the river it joins.
        ease = min(2.0, total / 3.0)
        taper = np.clip(np.minimum(distance, total - distance) / max(ease, 1e-6), 0.0, 1.0)
        offset = offset * taper * taper * (3.0 - 2.0 * taper)
    tangent = _gradient(eased)
    norms = np.maximum(np.linalg.norm(tangent, axis=1), 1e-9)
    normal = np.column_stack((-tangent[:, 1] / norms, tangent[:, 0] / norms))
    # The eased line inside the cells, as every river is drawn; the
    # swing on it only where the ground lets it (``_let_out``).
    shift = np.clip(eased - centres, -ANCHOR_SHIFT_CELLS, ANCHOR_SHIFT_CELLS)
    beyond = normal * offset[:, None]
    fixed = np.zeros(len(cells), dtype=bool)
    fixed[0] = fixed[-1] = True
    fixed |= (centres[:, 1] == 0.5) | (centres[:, 1] == height - 0.5)
    shift[0] = 0.0
    shift[-1] = end_shift
    shift[fixed & ~np.isin(np.arange(len(cells)), [0, len(cells) - 1])] = 0.0
    beyond[fixed] = 0.0
    if np.abs(beyond).max(initial=0.0) > 1e-9:
        shift = shift + _let_out(centres + shift, beyond, terrain, blocked, width, height)
    return shift


def _swing_field(points, width, height, dlat_km, seed, *, cell_x_km=1.0, planar=None):
    """The world's swing at ``points`` (cell units of a sheet ``width`` by
    ``height``, its cells ``dlat_km`` tall), in (-1, 1).

    On spheres (``planar is None``), samples 3D waves on the globe surface.
    On planar/ring/torus sheets (``planar=(wraps_x, wraps_y)``), samples
    seamless planar/cylindrical/toroidal waves in physical sheet km so narrow
    ring belts are never distorted by a spherical projection."""
    if planar is not None:
        from .channel_wander import planar_wander_at
        wraps_x, wraps_y = bool(planar[0]), bool(planar[1])
        x_km = np.asarray(points[:, 0], dtype=float) * float(cell_x_km)
        y_km = np.asarray(points[:, 1], dtype=float) * float(dlat_km)
        return planar_wander_at(
            x_km, y_km, float(width) * float(cell_x_km), float(height) * float(dlat_km),
            float(dlat_km), int(seed), SWING_STREAM, wraps_x=wraps_x, wraps_y=wraps_y)
    from .channel_wander import wander_at
    radius_km = float(dlat_km) * float(height) / math.pi
    lon = np.deg2rad(np.asarray(points[:, 0], dtype=float) / float(width) * 360.0 - 180.0)
    lat = np.deg2rad(90.0 - np.asarray(points[:, 1], dtype=float) / float(height) * 180.0)
    xyz = np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))
    field = wander_at(xyz * radius_km / SWING_STRETCH, float(dlat_km) / SWING_STRETCH, int(seed),
                      SWING_STREAM)
    return np.zeros(len(points)) if field is None else np.asarray(field, dtype=float)


def braid_threads(course_xy: np.ndarray, attributes: Mapping[str, Any], *,
                  width: int, height: int, terrain=None, blocked=None,
                  seed: int = 0) -> List[np.ndarray]:
    """Deterministic secondary channels for a braided reach.

    Generates 1-2 channels that peel off the main course around mid-channel
    gravel/sand bars and rejoin downstream. Only produced for ``braided``
    reaches long enough to hold bars, and every thread is checked to stay off
    sea/lakes and never climb saved terrain. Reusable by spline/source tools.
    """
    if str(attributes.get("morphology") or "") != "braided":
        return []
    pts = np.asarray(course_xy, dtype=float)
    if len(pts) < 12:
        return []
    unwrapped = pts.copy()
    for i in range(1, len(unwrapped)):
        dx = unwrapped[i, 0] - unwrapped[i - 1, 0]
        if dx > width * 0.5:
            unwrapped[i:, 0] -= width
        elif dx < -width * 0.5:
            unwrapped[i:, 0] += width
    segs = np.linalg.norm(np.diff(unwrapped, axis=0), axis=1)
    dist = np.concatenate(([0.0], np.cumsum(segs)))
    total = float(dist[-1])
    if total < 2.5:
        return []
    tangent = _gradient(unwrapped)
    norms = np.maximum(np.linalg.norm(tangent, axis=1), 1e-9)
    normal = np.column_stack((-tangent[:, 1] / norms, tangent[:, 0] / norms))
    rng = np.random.default_rng(int(seed) * 3571 + 19)
    width_m = float(attributes.get("bankfull_width_m", 120.0) or 120.0)
    bar_amp = float(_clip(0.14 + 0.08 * math.log10(max(width_m / 40.0, 1.0)), 0.14, 0.34))
    bar_len = float(_clip(2.0 + 0.25 * total, 2.2, 5.5))
    n_bars = min(4, max(1, int(total / max(bar_len, 1.8))))
    threads: List[np.ndarray] = []
    for k in range(n_bars):
        s0 = (k + 0.15) * (total / n_bars)
        s1 = min(total - 0.15, s0 + bar_len * float(rng.uniform(0.7, 1.05)))
        if s1 - s0 < 1.2:
            continue
        i0 = int(np.searchsorted(dist, s0, side="left"))
        i1 = int(np.searchsorted(dist, s1, side="right"))
        if i1 - i0 < 5:
            continue
        sub = unwrapped[i0:i1 + 1]
        sub_n = normal[i0:i1 + 1]
        u = np.linspace(0.0, 1.0, len(sub))
        side = 1.0 if ((k + int(rng.integers(0, 2))) % 2 == 0) else -1.0
        amp = bar_amp * float(rng.uniform(0.75, 1.15))
        envelope = np.sin(math.pi * u) ** 1.3
        for scale_try in (1.0, 0.6):
            trial = sub + sub_n * (side * amp * scale_try * envelope)[:, None]
            trial[:, 0] = np.mod(trial[:, 0], width)
            trial[:, 1] = np.clip(trial[:, 1], 0.0, float(height))
            if blocked is not None:
                rr, cc = _cells_under(trial[1:-1], width, height)
                if blocked[rr, cc].any():
                    continue
            if terrain is not None and _course_climbs_prepared(trial, *terrain):
                continue
            threads.append(trial)
            break
    return threads


def oxbow_arcs(course_xy: np.ndarray, attributes: Mapping[str, Any], *,
               width: int, height: int, terrain=None, blocked=None,
               seed: int = 0) -> List[np.ndarray]:
    """Deterministic abandoned meander loops (oxbows) beside sharp bends of
    mature, unconfined meandering reaches on flat floodplains.

    Placed on the outer side of high-curvature bends on flat dry ground (never
    climbing higher elevation or entering sea/lakes). Reusable by spline/source
    tools.
    """
    morph = str(attributes.get("morphology") or "")
    sinuosity = float(attributes.get("sinuosity_target", 1.0) or 1.0)
    confinement = float(_clip(float(attributes.get("confinement", 0.5) or 0.0), 0.0, 1.0))
    if morph not in ("meandering", "anastomosing") or sinuosity < 1.32 or confinement > 0.42:
        return []
    pts = np.asarray(course_xy, dtype=float)
    if len(pts) < 24:
        return []
    unwrapped = pts.copy()
    for i in range(1, len(unwrapped)):
        dx = unwrapped[i, 0] - unwrapped[i - 1, 0]
        if dx > width * 0.5:
            unwrapped[i:, 0] -= width
        elif dx < -width * 0.5:
            unwrapped[i:, 0] += width
    segs = np.linalg.norm(np.diff(unwrapped, axis=0), axis=1)
    dist = np.concatenate(([0.0], np.cumsum(segs)))
    total = float(dist[-1])
    if total < 4.5:
        return []
    tangent = _gradient(unwrapped)
    norms = np.maximum(np.linalg.norm(tangent, axis=1), 1e-9)
    unit_t = tangent / norms[:, None]
    normal = np.column_stack((-unit_t[:, 1], unit_t[:, 0]))
    heading = np.unwrap(np.arctan2(unit_t[:, 1], unit_t[:, 0]))
    curvature = _gradient(heading) / np.maximum(_gradient(dist), 1e-6)

    # Smooth curvature slightly and find local outer-bend peaks away from ends.
    margin = max(4, len(pts) // 8)
    abs_k = np.abs(curvature)
    rng = np.random.default_rng(int(seed) * 4993 + 37)
    candidates = []
    step = max(6, len(pts) // 10)
    for idx in range(margin, len(pts) - margin, step):
        lo = max(margin, idx - step // 2)
        hi = min(len(pts) - margin, idx + step // 2)
        peak = lo + int(np.argmax(abs_k[lo:hi]))
        if abs_k[peak] >= 0.42:
            candidates.append(peak)
    if not candidates:
        return []
    z_grid = None if terrain is None else terrain[0]
    ground_grid = None if terrain is None else terrain[1]
    wet_grid = None if terrain is None else terrain[2]
    oxbows: List[np.ndarray] = []
    max_oxbows = 2 if total < 12.0 else 3
    last_s = -1e9
    for peak in candidates:
        if len(oxbows) >= max_oxbows:
            break
        if dist[peak] - last_s < 3.2:
            continue
        if float(rng.random()) > _clip((sinuosity - 1.25) / 0.55, 0.25, 0.85):
            continue
        # Outer side of the bend points opposite the turn centre.
        outer = -1.0 if curvature[peak] > 0.0 else 1.0
        n_vec = normal[peak] * outer
        t_vec = unit_t[peak]
        radius = float(_clip(0.28 + 0.16 * (sinuosity - 1.3), 0.28, 0.52))
        offset_out = radius * 0.72
        centre = unwrapped[peak] + n_vec * offset_out
        ang = np.linspace(-0.78 * math.pi, 0.78 * math.pi, 11)
        arc = (centre[None, :]
               + t_vec[None, :] * (radius * np.sin(ang))[:, None]
               + n_vec[None, :] * (radius * 0.65 * np.cos(ang))[:, None])
        arc[:, 0] = np.mod(arc[:, 0], width)
        arc[:, 1] = np.clip(arc[:, 1], 0.0, float(height))
        rr, cc = _cells_under(arc, width, height)
        if blocked is not None and blocked[rr, cc].any():
            continue
        if z_grid is not None:
            pr, pc = _cells_under(unwrapped[peak:peak + 1], width, height)
            bend_z = float(z_grid[pr[0], pc[0]])
            if not ground_grid[rr, cc].all() or wet_grid[rr, cc].any():
                continue
            if (z_grid[rr, cc] > bend_z + 1e-6).any():
                continue
        oxbows.append(arc)
        last_s = float(dist[peak])
    return oxbows


def _let_out(anchors, beyond, terrain, blocked, width, height):
    """How much of ``beyond`` (a swing off each anchor) a river may take:
    each cell's share starts whole, and the two cells of a stretch
    whose line would climb (``_climbing_segments``, which lets a course
    back into a cell it has crossed) or cross water are halved and then
    dropped, until no stretch does more than the line without the swing.
    The line is checked as a reach draws it, a spline through the anchors,
    and as one falls back to where a bend would climb, straight from
    anchor to anchor (``reach_course``)."""
    if terrain is None and blocked is None:
        return np.zeros_like(beyond)
    fine = 6
    t = _unit_steps(fine + 1)[:-1]

    def lines(points):
        straight = np.vstack([points[i] + (points[i + 1] - points[i]) * t[:, None]
                              for i in range(len(points) - 1)] + [points[-1:]])
        return _catmull_rom(points, fine), straight

    def climbs(dense, exact):
        if exact:
            return [(i, r * width + c) for i, (r, c) in _climbing_segments(dense, *terrain)]
        return list(zip(*_climbing_cells(dense, *terrain)))

    def stretches(points, exact=False):
        found = set()
        for dense in lines(points):
            if blocked is not None:
                rows, cols = _cells_under(dense, width, height)
                wet = blocked[rows, cols]
                wet[-fine:] = False
                found.update(int(i) // fine for i in np.flatnonzero(wet))
            if terrain is not None:
                found.update(min(int(i) // fine, len(points) - 2) for i, cell in climbs(dense, exact)
                             if int(cell) not in inside)
        return found

    inside = set()
    if terrain is not None:
        for dense in lines(anchors):
            inside |= {int(cell) for _i, cell in climbs(dense, False)}
            inside |= {int(cell) for _i, cell in climbs(dense, True)}
    # The trials below, compiled (world/river_kernel.py).
    found = river_kernel.let_out(anchors, beyond, fine, _unit_steps(fine + 1)[1:], t,
                                 blocked, terrain,
                                 np.fromiter(inside, dtype=np.int64, count=len(inside)),
                                 width, height)
    if found is not None:
        return np.zeros_like(beyond) if found is False else beyond * found[:, None]
    share = np.ones(len(anchors))
    exact = False
    for _round in range(4 * len(anchors) + 8):
        trial = anchors + beyond * share[:, None]
        bad = [i for i in stretches(trial, exact) if share[i] > 0.0 or share[i + 1] > 0.0]
        if not bad and not exact:
            # What the quick walk settled on, walked exactly.
            exact = True
            bad = [i for i in stretches(trial, True) if share[i] > 0.0 or share[i + 1] > 0.0]
        if not bad:
            return beyond * share[:, None]
        for i in bad:
            for end in (i, i + 1):
                share[end] = share[end] * 0.5 if share[end] > 0.25 else 0.0
    return np.zeros_like(beyond)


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
