"""The ground of one continent tile (docs/continent-maps.md, phase C2).

A tile's ground is a child map's terrain (world/regional_refinement_simulation.py)
generalised to the continent's equal-area frame:

* **Parent blocks.** The tile's window is cut into blocks of ``factor`` by
  ``factor`` fine cells, each as wide as a world cell is tall; a block's
  values are the world's at its centre (world/continent_tiles.py). The
  child-map code refines these blocks as it refines a child map's cells:
  parent-conserved fBm detail, the coast guard, the world's rivers as
  corridors, stream-power erosion and the sub-cell coast forms
  (world/regional_coasts.py, world/regional_deposits.py).
* **Continent-wide noise.** The detail, the corridors' bends and the worn
  coast's headlands are hashed from the plane's coordinates, so two tiles
  draw the same numbers where they overlap.
* **The world's water.** Its rivers are laid in as corridors between its
  cells' centres on the plane; its water leaves the window where its flow
  leaves it, and water entering the window brings its catchment with it.
* **Erosion on the continent's scale.** The erosion's yardsticks are the
  continent's, not each window's: its land's relief, and the stream power of
  its busiest channels surveyed from all its tiles before any is built
  (world/continent_generation.py). Neighbouring tiles cut their valleys
  alike, and the erosion routes once and cuts its passes on that drainage.
* **The world's cells kept.** Last, the world's coast is kept at its own
  cells (:func:`world_coast`), and every world cell's mean height is put
  back on its fine cells, exactly, with land kept land and sea kept sea:
  the fine map's mean over a world cell is the world's value. A strait
  or land bridge one or two world cells across keeps a band of its own
  kind between its cells' centres (:func:`world_links`), so what joins on
  the world joins on the tile. Out in the
  open sea, far from land and deeper than a shelf, the means are eased
  between the world's cells by at most :data:`SEA_FLOOR_EASE_CAP_M`
  (:func:`sea_floor_ease`), so the world's 1 degree floor does not draw
  a staircase. A low plain a metre or so above the sea has its mean lifted
  a few metres towards the ground round it (:func:`low_plain_lift`), so it
  is not a flat block; nothing else moves.
* **A finer step's own coast.** A region's or continent's finer step
  (a ``crop`` that is the step above, ``nested``) does not keep the step
  above's land cell by cell: its coast is drawn across those cells where
  its own heights and the coast's noise put it
  (regional_coasts.free_shore), with the step above's land kept over each
  3 x 3 of its cells and its islands and straits joined as they are, and
  the guard, the settle and :func:`world_coast` hold that coast instead.
  Each cell's mean height is still put back exactly.
* **The world's deepest sea kept.** No fine cell's sea floor goes more
  than its margin below the deepest world cell round it
  (:func:`sea_floor_bound`): :data:`SEA_FLOOR_MARGIN_M`, and up to
  :data:`SEA_FLOOR_LIFT_CAP_M` more under a cell its neighbours stand
  above (:func:`sea_floor_margin`), so the means put back can slope a
  shelf's edge smoothly. The detail draws a trench's floor, never one
  kilometres deeper.

A tile reads the world and never writes it. It is a pure function of the
world, the frame and the tile, so tiles can be built in any order, on any
number of workers, to the same bytes.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, Mapping, Optional, Sequence

import numpy as np

from . import downscale as ds
from . import regional_coasts as coasts
from .continent_tiles import TileWindow, WorldCrop, coordinate_fbm
from .disc_shape import HUB_GROUP_FIELD, round_lake_ground
from .regional_refinement_geometry import (
    ROOM_MIN_M,
    WRONG_SIDE_SHARE,
    _neighbourhood,
    conserve,
    conserve_by_room,
    conserve_within_room,
    release_pinned,
)
from .regional_refinement_hydrology import (
    FLOW_PATH_MIN_CELLS,
    FLOW_PATH_WEIGHT,
    _channel_receivers,
    _entry_cell,
    _route,
    _slope_to_receiver,
    corridor_depth,
)
from .regional_refinement_settings import CORRIDOR_HALF_WIDTH_CELLS, EROSION_PASSES, EROSION_STRENGTH

#: Noise streams, one per use, so adding one never moves another's numbers.
DETAIL_SALT = 0xC0_0D17A1
WARP_ROW_SALT = 0xC0_0A11
WARP_COL_SALT = 0xC0_0A12
WEAR_SALT = 0xC0_0EA5
SHORE_SALT = 0xC0_5407E

#: The world's fields a tile's ground reads, and how a parent block reads
#: each: smoothly between world cells, or the world cell under its centre.
SMOOTH_FIELDS = ("elevation", "hydrology_routing_elevation_m")
NEAREST_FIELDS = ("biome_id", "lake", "salt_pan", *coasts.COAST_FIELDS)
#: The world's water, read cell by cell.
WATER_FIELDS = ("land", "is_river", "lake", "lake_outlet", "drainage_km2", "channel_receiver",
                "flow_receiver_a", "flow_receiver_b", "flow_fraction_a", "flow_fraction_b",
                "discharge_mean_m3s")
FIELDS = tuple(dict.fromkeys(("elevation", *SMOOTH_FIELDS, *NEAREST_FIELDS, *WATER_FIELDS)))

#: The sea floor given to parent blocks past the antipode's circle, which
#: no point of the sphere reaches (only on a supercontinent's far corners).
UNREACHED_DEPTH_M = -4000.0

#: How far above the datum land is kept, and below it sea, metres: the coast
#: guard's margin on a tile, and the world's means'.
SHORE_MARGIN_M = 0.5

#: How many erosion passes route the ground afresh. The rest cut on the
#: drainage of the last routing: a few passes deepen the valleys the water
#: already found, and each routing of a tile costs about a second.
EROSION_ROUTINGS = 1

#: Smooth passes that put each world cell's mean back before the last of it
#: is taken out per cell. Six left up to a hundred metres to that exact step
#: where the world's sea floor drops a few kilometres between two cells, and
#: it showed as world-cell blocks along the shelves; each pass removes about
#: a quarter of what the cell-sized pattern leaves, so 24 leave under a
#: metre (docs/scientific-evidence/view-quality-2026-10-30).
MEAN_PASSES = 24

#: The open sea whose world cells' means a tile may ease: deeper than this
#: below the datum and at least :data:`OPEN_SEA_LAND_CELLS` world cells from
#: any land. Shelves, coastal cells and land keep the world's means exactly,
#: and their fine ground to the bit: the coasts, reefs, deltas and the water
#: read them. The world's 1 degree floor steps from cell to cell where its
#: basins meet its rises, and a fine map holding each cell's mean exactly
#: must draw that staircase (docs/scientific-evidence/seabed-2026-10-30).
OPEN_SEA_DEPTH_M = 200.0
OPEN_SEA_LAND_CELLS = 3
#: Binomial passes easing the open sea's floor between world cells, read
#: over the open sea only.
SEA_FLOOR_EASE_PASSES = 2
#: The most an open-sea cell's mean moves, either way, and never shallower
#: than :data:`OPEN_SEA_DEPTH_M`. The same bound both ways keeps the sea's
#: floor where it was on average (a bound in a share of the depth lets deep
#: cells rise further than shallow ones sink, and the floor shoals).
SEA_FLOOR_EASE_CAP_M = 150.0
#: Smooth passes putting an eased mean on its fine cells: the change fades
#: out towards the cells kept exactly, so it takes more than
#: :data:`MEAN_PASSES` to leave under a metre to the exact step.
EASE_PASSES = 48
#: The world-shaped field the tiles read the eased means from: the change
#: to each world cell's mean, zero where it is kept exactly.
SEA_FLOOR_EASE_FIELD = "_sea_floor_ease_m"
#: The deepest a fine cell's sea floor may go below the deepest world cell
#: round it, metres, before :data:`SEA_FLOOR_LIFT_SHARE` widens it (the
#: 3 x 3 round each world cell, read between their centres: within two
#: cells at a cell's corner). Unbounded, the detail
#: (scaled by the local relief, kilometres beside a trench) and the means
#: put back between a trench's cell and its shallower neighbours drew sea
#: floors 4 to 7 km deeper than any world cell over them
#: (docs/scientific-evidence/trench-depth-2026-11-06).
SEA_FLOOR_MARGIN_M = 300.0
#: A world cell below its neighbours has its mean lifted where the world is
#: read between its cells (bilinearly between their centres, a cell's mean
#: is 36/64 its own height, 6/64 each side neighbour's and 1/64 each
#: corner's), and the means put back sink its middle by about this many
#: times that lift so its edges can meet its neighbours: held within the
#: margin alone, a cell under a shelf was a flat square at its floor and the
#: shelf's edge a world-cell staircase (trench-depth-2026-11-06, "The
#: shelf's edge as steps").
SEA_FLOOR_LIFT_SHARE = 2.0
#: The most that lift adds to the margin, metres: a trench a world cell wide
#: is drawn at most this much deeper than the margin allows elsewhere.
SEA_FLOOR_LIFT_CAP_M = 700.0
#: A neighbour's share of a cell's mean read bilinearly between centres, by
#: how many steps away it is (one: a side, two: a corner).
_READ_WEIGHT = {1: 6.0 / 64.0, 2: 1.0 / 64.0}
#: The world-shaped field the tiles read that floor from
#: (:func:`sea_floor_bound`), between the world's cells.
SEA_FLOOR_BOUND_FIELD = "_sea_floor_bound_m"
#: Dry land lower than this above the datum is a low plain whose mean a tile
#: may lift (:func:`low_plain_lift`), fully at the datum and not at all at
#: this height. Kept at its mean, a world cell a metre above the sea had
#: half a metre of room above the shore's margin for every fine cell: a flat
#: block among rougher ground, its edges the world cell's.
LOW_PLAIN_M = 10.0
#: The deepest a world land cell's own sea is counted, metres below the
#: datum, where the tile's coast takes sea into it
#: (:func:`moved_world_means`): the water by a coast, within half a world
#: cell of the shore.
COAST_SEA_DEPTH_M = 40.0
#: The most a low plain's mean is lifted, metres: towards the mean its
#: ground has read between the world's cells (bilinearly between their
#: centres), so it rises into the higher ground round it rather than
#: stopping at its cell's edge. Never lowered, so no plain is drowned.
LOW_PLAIN_LIFT_M = 6.0


def continent_scales(fields: Mapping[str, np.ndarray], land: np.ndarray) -> Dict[str, float]:
    """The continent's relief, the erosion's first yardstick: the spread of
    its land's heights between the 3rd and 97th percentiles, as a child map
    measures its window's. The second, the stream power of its busiest
    channels, is surveyed from its tiles (world/continent_generation.py)."""
    z = np.asarray(fields["elevation"], dtype=float)[land]
    relief = float(np.percentile(z, 97) - np.percentile(z, 3)) if z.size else 0.0
    return {"relief_m": round(relief, 6)}


# ---------------------------------------------------------------------------
# The open sea
# ---------------------------------------------------------------------------

def open_sea(elevation: np.ndarray, land: np.ndarray, sea_level: float = 0.0) -> np.ndarray:
    """The world's open-sea cells: deeper than :data:`OPEN_SEA_DEPTH_M` and
    at least :data:`OPEN_SEA_LAND_CELLS` cells from land all round (columns
    wrap, the poles' rows repeat)."""
    land = np.asarray(land, dtype=bool)
    near = land.copy()
    for _ in range(OPEN_SEA_LAND_CELLS - 1):
        grown = np.pad(near, ((1, 1), (0, 0)), mode="edge")
        grown = grown[:-2] | grown[1:-1] | grown[2:]
        near = grown | np.roll(grown, 1, axis=1) | np.roll(grown, -1, axis=1)
    return ~near & (np.asarray(elevation, dtype=float) < sea_level - OPEN_SEA_DEPTH_M)


def sea_floor_ease(elevation: np.ndarray, land: np.ndarray, sea_level: float = 0.0
                   ) -> np.ndarray:
    """How much each world cell's mean is eased on the tiles, world-shaped
    (:data:`SEA_FLOOR_EASE_FIELD`): zero but on the open sea
    (:func:`open_sea`), whose floor is eased between its cells by
    :data:`SEA_FLOOR_EASE_PASSES` binomial passes over the open sea alone,
    each cell's change bounded by :data:`SEA_FLOOR_EASE_CAP_M`
    (:func:`ease_open_sea` lays it on the fine cells). A pure function of
    the world, so every tile reads the same means. The world itself is
    never changed."""
    z = np.asarray(elevation, dtype=float)
    eased = open_sea(z, land, sea_level)
    if not eased.any():
        return np.zeros(z.shape, dtype=np.float32)
    weight = eased.astype(float)
    floor = np.where(eased, z, 0.0)

    def binomial(values):
        padded = np.pad(values, ((1, 1), (0, 0)), mode="edge")
        rows = 0.25 * padded[:-2] + 0.5 * padded[1:-1] + 0.25 * padded[2:]
        return 0.25 * np.roll(rows, 1, axis=1) + 0.5 * rows + 0.25 * np.roll(rows, -1, axis=1)

    for _ in range(SEA_FLOOR_EASE_PASSES):
        smooth = binomial(floor * weight) / np.maximum(binomial(weight), 1e-9)
        floor = np.where(eased, smooth, floor)
    rise = np.clip(sea_level - OPEN_SEA_DEPTH_M - z, 0.0, SEA_FLOOR_EASE_CAP_M)
    change = np.where(eased, np.clip(floor - z, -SEA_FLOOR_EASE_CAP_M, rise), 0.0)
    return change.astype(np.float32)


def low_plain_lift(crop: WorldCrop, sea_level: float = 0.0) -> np.ndarray:
    """How far each low plain's mean is lifted on the tiles, crop-shaped:
    zero but on dry land within :data:`LOW_PLAIN_M` of the datum, where the
    mean rises towards the one its ground reads between cell centres
    (36/64 its own height, 6/64 each side neighbour's, 1/64 each corner's),
    by at most :data:`LOW_PLAIN_LIFT_M`, the most at the datum and fading
    to none at :data:`LOW_PLAIN_M`. Beside the sea, or lower ground, it is
    not lifted. A pure function of the crop's cells and their neighbours,
    so tiles sharing a cell lift it alike. Only the world's cells are
    lifted (a continent, a region's first step); a finer step keeps the
    means of the step above, already lifted."""
    z = np.asarray(crop.fields["elevation"], dtype=float)
    land = np.asarray(crop.fields["land"], dtype=bool)
    lake = np.asarray(crop.fields.get("lake", np.zeros(land.shape, dtype=bool)), dtype=bool)
    above = z - sea_level
    plain = land & ~lake & (above > 0.0) & (above < LOW_PLAIN_M)
    if not plain.any():
        return np.zeros(z.shape)
    weights = np.array([1.0 if dy and dx else 6.0 if dy or dx else 36.0
                        for dy in (-1, 0, 1) for dx in (-1, 0, 1)]) / 64.0
    read = crop.neighbourhood(z, lambda stack, axis: np.tensordot(weights, stack, axes=(0, axis)))
    fade = np.clip(1.0 - above / LOW_PLAIN_M, 0.0, 1.0)
    return np.where(plain, np.clip(read - z, 0.0, LOW_PLAIN_LIFT_M) * fade, 0.0)


def shoal_sink(crop: WorldCrop, sea_level: float = 0.0) -> np.ndarray:
    """How far each shoal's mean sinks on the tiles, crop-shaped: the sea's
    :func:`low_plain_lift`. Zero but on sea within :data:`LOW_PLAIN_M` of
    the datum, whose mean sinks towards the one its floor reads between
    cell centres, by at most :data:`LOW_PLAIN_LIFT_M`, the most at the datum
    and none at :data:`LOW_PLAIN_M` deep. Where the ground round it reads
    higher (a bay among land), it does not sink. Kept at its mean, a world cell a metre under the sea had
    half a metre of room below the shore's margin for every fine cell: a
    flat square of shallow sea among deeper water. Only the world's cells
    sink (a continent, a region's first step)."""
    z = np.asarray(crop.fields["elevation"], dtype=float)
    land = np.asarray(crop.fields["land"], dtype=bool)
    below = sea_level - z
    shoal = ~land & (below > 0.0) & (below < LOW_PLAIN_M)
    if not shoal.any():
        return np.zeros(z.shape)
    weights = np.array([1.0 if dy and dx else 6.0 if dy or dx else 36.0
                        for dy in (-1, 0, 1) for dx in (-1, 0, 1)]) / 64.0
    read = crop.neighbourhood(z, lambda stack, axis: np.tensordot(weights, stack, axes=(0, axis)))
    fade = np.clip(1.0 - below / LOW_PLAIN_M, 0.0, 1.0)
    return np.where(shoal, -np.clip(z - read, 0.0, LOW_PLAIN_LIFT_M) * fade, 0.0)


def _round_cell(z: np.ndarray, wrap: bool = True):
    """Each cell's eight neighbours and itself, as ``(dy, dx, values)``: the
    poles' (or a window's) edge rows repeat, columns wrap when ``wrap``
    (else repeat too)."""
    padded = np.pad(z, ((1, 1), (0, 0) if wrap else (1, 1)), mode="edge")
    height, width = z.shape
    for dy in (-1, 0, 1):
        rows = padded[1 + dy:1 + dy + height]
        for dx in (-1, 0, 1):
            yield dy, dx, (np.roll(rows, -dx, axis=1) if wrap else rows[:, 1 + dx:1 + dx + width])


def sea_floor_margin(elevation: np.ndarray, sea_level: float = 0.0,
                     wrap: bool = True) -> np.ndarray:
    """How far each world cell's fine cells may go below it, metres:
    :data:`SEA_FLOOR_MARGIN_M`, and :data:`SEA_FLOOR_LIFT_SHARE` times how
    far the world read between its cells lifts the cell's mean (its shallower
    neighbours' pull, the land's counted at the sea's level) up to
    :data:`SEA_FLOOR_LIFT_CAP_M` more: a cell below a shelf must sink in its
    middle to keep its mean as its edges rise to meet its neighbours."""
    z = np.asarray(elevation, dtype=float)
    lift = np.zeros(z.shape)
    for dy, dx, values in _round_cell(np.minimum(z, sea_level), wrap):
        if dy or dx:
            lift += _READ_WEIGHT[abs(dy) + abs(dx)] * (values - z)
    extra = np.minimum(SEA_FLOOR_LIFT_SHARE * np.maximum(lift, 0.0), SEA_FLOOR_LIFT_CAP_M)
    return SEA_FLOOR_MARGIN_M + extra


def sea_floor_bound(elevation: np.ndarray, sea_level: float = 0.0,
                    wrap: bool = True) -> np.ndarray:
    """The deepest each world cell's fine cells may go
    (:data:`SEA_FLOOR_BOUND_FIELD`), world-shaped: the lowest of its own and
    its eight neighbours' heights less their :func:`sea_floor_margin`
    (columns wrap unless ``wrap`` is false, the poles' rows repeat). Read
    between the world's cells on a tile it is under every world cell's own
    height by its margin or more, so every cell's mean can be kept above
    it. A pure function of the world, which is never changed."""
    z = np.asarray(elevation, dtype=float)
    deepest = z - sea_floor_margin(z, sea_level, wrap)
    low = deepest.copy()
    for _dy, _dx, values in _round_cell(deepest, wrap):
        low = np.minimum(low, values)
    return low.astype(np.float32)


def tile_floor(window: TileWindow, crop: WorldCrop,
               laid: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
    """The deepest each of the tile's fine cells may go: the world's
    :func:`sea_floor_bound` read between its cells (``None`` when the crop
    carries none), lowered by what the strokes laid on the tile cut
    (``laid``, the change they made), so an author's trench is their own."""
    bound = crop.fields.get(SEA_FLOOR_BOUND_FIELD)
    if bound is None:
        return None
    floor = crop.bilinear(np.asarray(bound, dtype=float), *crop.local(window.lat, window.lon))
    if laid is not None:
        floor = floor + np.minimum(laid, 0.0)
    return floor


# ---------------------------------------------------------------------------
# Parent blocks
# ---------------------------------------------------------------------------

def parent_fields(window: TileWindow, crop: WorldCrop) -> Dict[str, np.ndarray]:
    """The world's fields at the window's parent blocks."""
    fy, fx = crop.local(window.coarse_lat, window.coarse_lon)
    row, col = crop.cell_of(window.coarse_lat, window.coarse_lon)
    out = {}
    for name in SMOOTH_FIELDS:
        if name in crop.fields:
            out[name] = crop.bilinear(crop.fields[name], fy, fx)
    for name in NEAREST_FIELDS:
        if name in crop.fields:
            out[name] = np.asarray(crop.fields[name])[row, col]
    land = np.asarray(crop.fields["land"], dtype=float)
    # The coast runs where the world's land and sea meet, half way between
    # their cells' centres.
    out["land"] = crop.bilinear(land, fy, fx) >= 0.5
    if not window.coarse_reached.all():
        # Past the antipode's circle there is no ground: open sea, never stored.
        gone = ~window.coarse_reached
        out["land"] = out["land"] & ~gone
        out["elevation"] = np.where(gone, UNREACHED_DEPTH_M, out["elevation"])
    return out


def _parent_window(window: TileWindow) -> Dict[str, Any]:
    """A child map's window over the tile's parent blocks: every block, in
    order, so the child-map readers (``_take``) read them as they are."""
    rows, cols = window.coarse_shape
    return {"rows": np.arange(rows), "cols": np.arange(cols), "factor": window.factor,
            "shape": window.shape}


# ---------------------------------------------------------------------------
# The world's water on the tile
# ---------------------------------------------------------------------------

#: Points a world cell along a drawn course a region's first step holds.
COURSE_POINTS_PER_CELL = 4


def world_courses(reaches, height: int, width: int) -> Dict[str, Any]:
    """The World map's drawn river courses (world/river_course.py, as
    ``upsample.saved_river_reaches`` rebuilds them) in the shape a crop
    carries (``WorldCrop.courses``): every course's points, about
    ``COURSE_POINTS_PER_CELL`` a cell, as fractional world (row, column)
    with the cell's centre at whole numbers, as ``WorldCrop.place`` reads
    them, each with the drainage there; where each course starts; and the
    world cells whose link to the next cell the courses draw (every routed
    cell of a reach but its last)."""
    from .river_display import point_drainage
    rows, cols, drainage, starts, covered = [], [], [], [], set()
    for reach in reaches:
        geometry = reach.get("geometry_xy")
        path = reach.get("path")
        if geometry is None or path is None or len(geometry) < 2 or len(path) < 2:
            continue
        points = np.asarray(geometry, dtype=float)
        flow = point_drainage(reach, len(points))
        flow = np.zeros(len(points)) if flow is None else np.asarray(flow, dtype=float)
        # Across the seam a course runs on, so its steps stay short.
        x = points[:, 0].copy()
        x[1:] -= width * np.cumsum(np.round(np.diff(x) / width))
        steps = np.hypot(np.diff(x), np.diff(points[:, 1]))
        along = np.concatenate(([0.0], np.cumsum(steps)))
        count = max(int(math.ceil(along[-1] * COURSE_POINTS_PER_CELL)), 1)
        at = np.linspace(0.0, along[-1], count + 1)
        starts.append(len(rows))
        rows.extend(np.round(np.interp(at, along, points[:, 1]) - 0.5, 4).tolist())
        cols.extend(np.round(np.interp(at, along, x) - 0.5, 4).tolist())
        drainage.extend(np.round(np.interp(at, along, flow), 1).tolist())
        covered.update(int(cell) for cell in np.asarray(path, dtype=np.int64)[:-1])
    return {"rows": rows, "cols": cols, "drainage_km2": drainage, "starts": starts,
            "covered": sorted(covered), "height": int(height), "width": int(width)}


def courses_near(courses: Optional[Mapping[str, Any]], row0: int, row1: int, col0: int,
                 ncols: int) -> Optional[Dict[str, Any]]:
    """``courses`` (``world_courses``) cut to the courses with a point in a
    crop's rows ``row0:row1`` and its ``ncols`` columns from ``col0``, each
    with its ``forms`` where they carry them; None without any."""
    if not courses or not courses.get("starts"):
        return None
    width = int(courses["width"])
    rows = np.asarray(courses["rows"], dtype=float)
    cols = np.asarray(courses["cols"], dtype=float)
    starts = list(courses["starts"]) + [rows.size]
    inside = ((rows >= row0 - 1) & (rows < row1 + 1)
              & (np.mod(np.floor(cols) - col0 + 1, width) < ncols + 2))
    out = {"rows": [], "cols": [], "drainage_km2": [], "starts": [],
           "height": courses["height"], "width": width}
    forms = courses.get("forms")
    if forms is not None:
        out["forms"] = []
    for index, (a, b) in enumerate(zip(starts[:-1], starts[1:])):
        if not inside[a:b].any():
            continue
        out["starts"].append(len(out["rows"]))
        out["rows"].extend(courses["rows"][a:b])
        out["cols"].extend(courses["cols"][a:b])
        out["drainage_km2"].extend(courses["drainage_km2"][a:b])
        if forms is not None:
            out["forms"].append(forms[index])
    if not out["starts"]:
        return None
    flat = np.asarray(courses["covered"], dtype=np.int64)
    r, c = np.divmod(flat, width)
    near = (r >= row0) & (r < row1) & (np.mod(c - col0, width) < ncols)
    out["covered"] = flat[near].tolist()
    return out


def course_segments(window: TileWindow, crop: WorldCrop) -> list:
    """The crop's drawn courses (``WorldCrop.courses``) on the window's fine
    cells: (start, end, drainage at the start, crop row and column of the
    world cell under it) for each step of a course with an end near the
    window."""
    courses = getattr(crop, "courses", None)
    if not courses or not courses.get("starts"):
        return []
    rows = np.asarray(courses["rows"], dtype=float)
    cols = np.asarray(courses["cols"], dtype=float)
    flow = np.asarray(courses["drainage_km2"], dtype=float)
    y, x = crop.place(window, rows, cols)
    lat = 90.0 - (rows + 0.5) * crop.dlat
    lon = -180.0 + (cols + 0.5) * crop.dlon
    cell_row, cell_col = crop.cell_of(lat, lon)
    margin = CORRIDOR_HALF_WIDTH_CELLS * window.factor + 2.0
    shape = window.shape
    near = (np.isfinite(y) & np.isfinite(x) & (y >= -margin) & (y < shape[0] + margin)
            & (x >= -margin) & (x < shape[1] + margin))
    first = np.zeros(rows.size, dtype=bool)
    first[np.asarray(courses["starts"], dtype=np.int64)] = True
    out = []
    for k in np.flatnonzero((near[:-1] | near[1:]) & ~first[1:]):
        out.append(((float(y[k]), float(x[k])), (float(y[k + 1]), float(x[k + 1])),
                    float(flow[k]), int(cell_row[k]), int(cell_col[k])))
    return out


#: Noise stream of the bends a region's finer step lays the step above's
#: rivers along (:func:`bent_links`).
LINK_BEND_SALT = 0xC0_0B3D
#: How far a held river swings off the straight link between two cells of
#: the step above, at the link's middle, in that step's cells: at most this,
#: and about half of it typically.
LINK_BEND_CELLS = 0.45
#: The bends' noise lattice, in the step above's cells: a held river bends
#: one way and then the other over two or three of them.
LINK_BEND_SPAN_CELLS = 1.0
#: Points each half of a bent link is drawn with.
LINK_BEND_SAMPLES = 4


def _point_fbm(seed: int, y_km: np.ndarray, x_km: np.ndarray, start_km: float,
               octaves: int, hurst: float) -> np.ndarray:
    """:func:`continent_tiles.coordinate_fbm` at scattered points of the
    plane (``y_km`` and ``x_km`` the same shape) rather than on a grid."""
    from .continent_tiles import lattice_normal
    rows = -np.asarray(y_km, dtype=np.float64)
    cols = np.asarray(x_km, dtype=np.float64)
    total = np.zeros(rows.shape)
    amplitude, norm = 1.0, 0.0
    spacing = float(start_km)
    for octave in range(int(octaves)):
        v, u = rows / spacing, cols / spacing
        iy, ix = np.floor(v), np.floor(u)
        fy, fx = v - iy, u - ix
        corner = [lattice_normal(seed, octave, iy + a, ix + b) for a in (0, 1) for b in (0, 1)]
        top = corner[0] * (1 - fx) + corner[1] * fx
        bottom = corner[2] * (1 - fx) + corner[3] * fx
        total += (top * (1 - fy) + bottom * fy) * amplitude
        norm += amplitude
        amplitude *= 0.5 ** hurst
        spacing /= 2.0
    return total / max(norm, 1e-9)


def bent_links(window: TileWindow, crop: WorldCrop, seed: int) -> Dict[int, list]:
    """The step above's river and flow-path links as a region's finer step
    holds them: for each (keyed by its first cell's flat index in ``crop``),
    the centres of the window's fine cells its stretch of course runs
    through, in order.

    The step above routed its rivers cell to cell, eight ways; held along
    the straight links between its cells' centres, a river running three of
    its cells on one diagonal ran 10-15 km ruled straight on the finer step,
    and the finest step copied it. Here each link's middle is moved square
    to it by up to :data:`LINK_BEND_CELLS` of a cell, by a noise on the
    plane (``seed``, :data:`LINK_BEND_SPAN_CELLS`), and the link is laid as
    a curve from its cell's centre through that point to the next centre: a
    run of links bends this way and that, as the World map's drawn courses
    swing through their cells, and neighbouring tiles lay the same course.
    Every course still passes through the centres, so rivers join where
    the step above joins them and its catchments are kept."""
    fields = crop.fields
    land = np.asarray(fields["land"], dtype=bool)
    rivers = np.asarray(fields.get("is_river", np.zeros(land.shape, bool)), dtype=bool)
    area = np.asarray(fields.get("drainage_km2", np.zeros(land.shape)), dtype=float)
    # The rivers and the flow paths already gathering FLOW_PATH_MIN_CELLS of
    # catchment, as both hold them (:func:`tile_boundary`).
    held = (land & (rivers | (area >= FLOW_PATH_MIN_CELLS
                              * crop.cell_area_km2()[:, None]))).ravel()
    receiver = np.asarray(_channel_receivers(fields), dtype=np.int64).ravel()
    links = np.flatnonzero(held & (receiver >= 0))
    if not links.size:
        return {}
    width = crop.width
    a_rows, a_cols = np.divmod(links, width)
    a_y, a_x = crop.place(window, crop.rows[a_rows], crop.cols[a_cols])
    ends = receiver[links]
    b_rows, b_cols = np.divmod(ends, width)
    b_y, b_x = crop.place(window, crop.rows[b_rows], crop.cols[b_cols])
    a_y, a_x, b_y, b_x = (np.asarray(v, dtype=float) for v in (a_y, a_x, b_y, b_x))
    usable = np.isfinite(a_y) & np.isfinite(a_x) & np.isfinite(b_y) & np.isfinite(b_x)
    mid_y, mid_x = 0.5 * (a_y + b_y), 0.5 * (a_x + b_x)
    step_y, step_x = b_y - a_y, b_x - a_x
    length = np.maximum(np.hypot(step_y, step_x), 1e-9)
    f = float(window.factor)
    frame = window.frame
    y_km = frame.y_max_km - (window.row0 + np.where(usable, mid_y, 0.0)) * window.cell_km
    x_km = frame.x_min_km + (window.col0 + np.where(usable, mid_x, 0.0)) * window.cell_km
    noise = _point_fbm(int(seed) ^ LINK_BEND_SALT, y_km, x_km,
                       LINK_BEND_SPAN_CELLS * f * window.cell_km, 2, ds.HURST)
    # The noise is about normal with a deviation of a half: most links
    # swing by about half the most, a few by all of it.
    offset = LINK_BEND_CELLS * f * np.clip(1.6 * noise, -1.0, 1.0)
    mid_y = mid_y - step_x / length * offset
    mid_x = mid_x + step_y / length * offset
    # Each link a curve from its cell's centre to the next's through its
    # moved middle: a quadratic whose control point lies twice as far off.
    ctrl_y = 2.0 * mid_y - 0.5 * (a_y + b_y)
    ctrl_x = 2.0 * mid_x - 0.5 * (a_x + b_x)
    # Each curve is laid on the fine cells it crosses, centre to centre: a
    # course held along the curve itself was held deepest only where a
    # cell's centre lay on it, the cells along it standing up to a third of
    # the hold higher or lower, and the water crossed each hollow that left
    # by a straight breach over the corridor's side, off its valley.
    t = np.linspace(0.0, 1.0, (2 * LINK_BEND_SAMPLES) * max(4, int(math.ceil(2.0 * f))) + 1)
    out: Dict[int, list] = {}
    for k, cell in enumerate(links.tolist()):
        if not usable[k]:
            continue
        ys = (1 - t) ** 2 * a_y[k] + 2 * t * (1 - t) * ctrl_y[k] + t ** 2 * b_y[k]
        xs = (1 - t) ** 2 * a_x[k] + 2 * t * (1 - t) * ctrl_x[k] + t ** 2 * b_x[k]
        rows, cols = np.floor(ys), np.floor(xs)
        keep = np.r_[True, (rows[1:] != rows[:-1]) | (cols[1:] != cols[:-1])]
        out[cell] = list(zip((rows[keep] + 0.5).tolist(), (cols[keep] + 0.5).tolist()))
    return out


#: A carried river's valley (:func:`course_valleys`): its floor, as wide on
#: each side as this share of the corridor's half width (never under
#: :data:`VALLEY_BED_MIN_CELLS` fine cells), and its sides rising from it to
#: the ground at the corridor's edge.
VALLEY_BED_SHARE = 0.25
VALLEY_BED_MIN_CELLS = 0.75


def valley_bed_cells(factor: int) -> float:
    """How far either side of a carried river's course its valley's floor
    reaches, in fine cells (:func:`course_valleys`)."""
    reach = max(1.0, CORRIDOR_HALF_WIDTH_CELLS * factor)
    return max(VALLEY_BED_MIN_CELLS, VALLEY_BED_SHARE * reach)


def _course_profile(z: np.ndarray, valleys: Sequence[Any], low: float) -> list:
    """Each valley's floor at its points, read off the ground ``z`` along
    the courses: half way between the ground cut down to the lowest point
    above (a running minimum, source to mouth) and filled up to the highest
    point below (a running maximum, mouth to source). Both fall along every
    course, so their mean does too, and it moves the ground along a course
    as little one way as the other. A course's ends are shared by the
    courses joining there; a point off the window reads nothing; a course
    into the sea ends at ``low``."""
    height, width = z.shape
    keys: Dict[Any, int] = {}
    ground: list = []
    nodes = []
    for index, (points, first, last, to_sea) in enumerate(valleys):
        ids = []
        for j, (y, x) in enumerate(points):
            key = first if j == 0 else last if j == len(points) - 1 else (index, j)
            if key not in keys:
                keys[key] = len(ground)
                r, c = int(math.floor(y)), int(math.floor(x))
                inside = 0 <= r < height and 0 <= c < width
                ground.append(float(z[r, c]) if inside else math.nan)
            ids.append(keys[key])
        if to_sea:
            ground[ids[-1]] = low
        nodes.append(ids)
    g = np.asarray(ground, dtype=float)
    src = np.concatenate([np.asarray(ids[:-1]) for ids in nodes]) if nodes else np.zeros(0, int)
    dst = np.concatenate([np.asarray(ids[1:]) for ids in nodes]) if nodes else np.zeros(0, int)
    known = np.isfinite(g)
    cut = np.where(known, g, np.inf)
    fill = np.where(known, g, -np.inf)
    for _ in range(g.size):
        lower = cut.copy()
        np.minimum.at(lower, dst, cut[src])
        if np.array_equal(lower, cut):
            break
        cut = lower
    for _ in range(g.size):
        higher = fill.copy()
        np.maximum.at(higher, src, fill[dst])
        if np.array_equal(higher, fill):
            break
        fill = higher
    floor = np.where(np.isfinite(cut) & np.isfinite(fill), 0.5 * (cut + fill),
                     np.where(np.isfinite(cut), cut, fill))
    return [floor[np.asarray(ids)] for ids in nodes]


def _parent_course_floor(points, start: float, end: float, discharge: float) -> np.ndarray:
    """One parent link's floor, independent of the fine tile reading it.

    The parent channel beds supply the end levels. Discharge uses the
    procedural channels' depth law (region_steps), bounded by the link's
    fall so incision cannot make an uphill tail or move either junction.
    """
    points = np.asarray(points, dtype=float)
    along = np.r_[0.0, np.cumsum(np.hypot(*np.diff(points, axis=0).T))]
    t = along / max(float(along[-1]), 1e-9)
    drop = max(float(start) - float(end), 0.0)
    depth = float(np.clip(0.42 * max(float(discharge), 0.01) ** 0.30, 0.18, 45.0))
    bend = min(1.0, 4.0 * depth / max(drop, 1e-9))
    return float(start) - drop * (t + bend * t * (1.0 - t))


def course_valleys(z: np.ndarray, valleys: Sequence[Any], factor: int, low: float,
                   *, profiles: Optional[Sequence[np.ndarray]] = None,
                   gorge: Optional[Sequence[np.ndarray]] = None):
    """``z`` with a valley along each carried river's course: ``valleys``
    are (its fine cells' centres, source to mouth; its start's and end's
    cells of the step above; whether it ends in the sea), as
    :func:`tile_boundary` gives them.

    The finer step holds the step above's rivers along bends between its
    cells' centres (:func:`bent_links`), but its ground was made from those
    cells' heights and its own detail: a course could cross a ridge 100 m
    and more high between two cells, and the river held to it was cut
    through it as a trench (``continent_hydrology.carve_channels`` lowers a
    bed only). Here the ground is shaped to a valley along the course: its
    floor, carried from the parent link in ``profiles`` (or read off the
    ground with :func:`_course_profile` when none are supplied), falls along
    it, :func:`valley_bed_cells` either side of it; its sides
    run smoothly from the floor to the ground at the corridor's edge, cut
    and filled alike. No land goes under ``low``. Returns the ground and
    its valleys' floors (a mask), which the means put back leave where they
    are (:func:`tile_ground`).

    ``gorge`` (None, or a weight for each point of each course: a canyon's
    reach, world/landform_relief.py ``canyon_weights``) makes the valley a
    gorge there: a wider floor at the same falling level, rising a little
    away from the course so its water runs to the river, then sheer walls
    and a bench to the rim (``landform_relief.gorge_rise``). The weight
    blends the walls' shape between the valley's sides and the gorge's,
    never the floor's level, so the bed falls along the course as before
    and the gorge eases out with no hollow at either end of its reach. Its
    walls stand where the ground does above the floor; where the ground lies
    below it, the valley is filled as before."""
    reach = max(1.0, CORRIDOR_HALF_WIDTH_CELLS * factor)
    bed = valley_bed_cells(factor)
    height, width = z.shape
    out = np.asarray(z, dtype=float).copy()
    nearest = np.full(z.shape, np.inf)
    floors = np.zeros(z.shape, dtype=bool)
    if profiles is None:
        profiles = _course_profile(z, valleys, low)
    cells = None
    gorged = None
    if gorge is not None:
        from .landform_relief import GORGE_FLOOR_TILT_M, gorge_cells, gorge_rise
        cells = gorge_cells(bed, reach)
        gorged = np.zeros(z.shape, dtype=bool)
        beds = np.zeros(z.shape, dtype=bool)
    for index, ((points, *_ends), heights) in enumerate(zip(valleys, profiles)):
        if len(points) < 2:
            continue
        weights = None if gorge is None else np.asarray(gorge[index], dtype=float)
        for j in range(len(points) - 1):
            # An off-window end must not discard the valid course inside it.
            if not np.isfinite(heights[j:j + 2]).all():
                continue
            canyon = weights is not None and max(weights[j], weights[j + 1]) > 0.0
            span = max(reach, cells[3]) if canyon else reach
            (ay, ax), (by, bx) = points[j], points[j + 1]
            top = max(0, int(math.floor(min(ay, by) - span)))
            bottom = min(height, int(math.ceil(max(ay, by) + span)) + 1)
            left = max(0, int(math.floor(min(ax, bx) - span)))
            right = min(width, int(math.ceil(max(ax, bx) + span)) + 1)
            if top >= bottom or left >= right:
                continue
            yy, xx = np.mgrid[top:bottom, left:right].astype(float)
            yy += 0.5
            xx += 0.5
            vy, vx = by - ay, bx - ax
            length = vy * vy + vx * vx
            t = np.zeros_like(yy) if length <= 0 else np.clip(
                ((yy - ay) * vy + (xx - ax) * vx) / length, 0.0, 1.0)
            distance = np.hypot(yy - (ay + t * vy), xx - (ax + t * vx))
            floor = heights[j] + (heights[j + 1] - heights[j]) * t
            rise = np.clip((distance - bed) / max(reach - bed, 1e-9), 0.0, 1.0)
            rise = rise * rise * (3.0 - 2.0 * rise)
            ground = z[top:bottom, left:right]
            shaped = floor + (ground - floor) * rise
            if canyon:
                share = weights[j] + (weights[j + 1] - weights[j]) * t
                walls = np.where(ground > floor, (1.0 - share) * rise
                                 + share * gorge_rise(distance, cells), rise)
                tilt = share * GORGE_FLOOR_TILT_M * np.minimum(distance, cells[0])
                shaped = floor + (ground - floor) * walls + tilt
                floors[top:bottom, left:right] |= (share >= 0.5) & (distance < cells[0])
            # The course nearest a cell shapes it.
            closest = nearest[top:bottom, left:right]
            here = (distance < span) & (distance < closest)
            region = out[top:bottom, left:right]
            region[here] = shaped[here]
            closest[here] = distance[here]
            floors[top:bottom, left:right] |= distance < bed
            if canyon:
                gorged[top:bottom, left:right] |= here
                beds[top:bottom, left:right] |= here & (distance < bed)
    if gorged is not None and gorged.any():
        # Where the courses bend, the floor a cell takes from its nearest
        # course can leave it a few centimetres under its neighbours: the
        # gorge is filled to its spill towards the river and its edges, so
        # it holds no hollow the valley did not.
        from .regional_refinement_hydrology import priority_flood
        inner = gorged.copy()
        inner[1:-1, 1:-1] &= (gorged[:-2, 1:-1] & gorged[2:, 1:-1]
                              & gorged[1:-1, :-2] & gorged[1:-1, 2:])
        inner[0, :] = inner[-1, :] = inner[:, 0] = inner[:, -1] = False
        filled = priority_flood(out, gorged, beds | (gorged & ~inner))[0]
        out = np.where(gorged, np.maximum(out, filled), out)
    land = z >= low
    return np.where(land, np.maximum(out, low), z), floors & land


def tile_boundary(window: TileWindow, crop: WorldCrop,
                  seed: Optional[int] = None, *, sea_level: float = 0.0,
                  valley_parent: Optional[WorldCrop] = None) -> Dict[str, Any]:
    """The world's rivers, outlets and inflows on the tile's fine cells.

    As ``regional_refinement_hydrology.parent_boundary`` for a child map, with
    every world cell placed by its centre on the continent's plane:

    * ``segments``: every world flow link with an end in the window, a river
      at full weight and a path already gathering FLOW_PATH_MIN_CELLS of
      catchment at FLOW_PATH_WEIGHT;
    * ``exits``: where the world's water leaves the window, and ``sinks``:
      the world cells inside it whose water ends there (closed basins and
      lakes), each a crop cell index;
    * ``inflow_area`` / ``inflow_discharge``: the catchment and discharge of
      every world cell outside the window draining into it, and of every
      lake the world lets out at an outlet inside it.

    A link over a pole is a straight line through the pole on the plane.

    A crop carrying the World map's drawn courses (a region's first step,
    ``WorldCrop.courses``) holds its rivers along them instead (``fixed``:
    laid without the corridors' warp, since a course bends already), so the
    region's great rivers lie where the World map draws them; a river link
    no course draws keeps its segment.

    A region's finer step (``crop.nested``) given the step's ``seed`` holds
    the step above's rivers along :func:`bent_links` (``fixed`` too), not
    along the straight links between its cells, and its rivers' links are
    its ``valleys`` (:func:`course_valleys`). Where water routing shortcuts
    a course that leaves and re-enters the window, ``valley_parent`` supplies
    the original parent links and discharge for the valley floor.
    """
    shape = window.shape
    width = crop.width
    fields = crop.fields
    receiver = _channel_receivers(fields)
    land = np.asarray(fields["land"], dtype=bool)
    rivers = np.asarray(fields.get("is_river", np.zeros(land.shape, bool)), dtype=bool)
    drainage = np.asarray(fields.get("drainage_km2", np.zeros(land.shape)), dtype=float)
    discharge = np.asarray(fields.get("discharge_mean_m3s", np.zeros(land.shape)), dtype=float)
    outlets = fields.get("lake_outlet")
    area_row = crop.cell_area_km2()

    def place(global_rows, global_cols):
        return crop.place(window, global_rows, global_cols)

    rows_c, cols_c = np.nonzero(land)
    g_rows = crop.rows[rows_c]
    g_cols = crop.cols[cols_c]
    here_y, here_x = place(g_rows, g_cols)
    target = receiver[rows_c, cols_c].astype(np.int64)
    t_rows, t_cols = np.divmod(np.maximum(target, 0), width)
    there_y, there_x = place(t_rows, t_cols)

    def inside(y, x):
        return np.isfinite(y) & np.isfinite(x) & (y >= 0) & (y < shape[0]) & (x >= 0) & (x < shape[1])

    here_in = inside(here_y, here_x)
    there_in = inside(there_y, there_x) & (target >= 0)
    covered = frozenset((getattr(crop, "courses", None) or {}).get("covered") or ())
    bent = (bent_links(window, crop, seed)
            if getattr(crop, "nested", False) and seed is not None else {})
    bent_fixed = []
    valleys = []
    valley_floors = []
    valley_discharge = []
    segments = []
    exits = np.zeros(shape, dtype=bool)
    inflow_area = np.zeros(shape)
    inflow_discharge = np.zeros(shape)
    sinks = []

    def clamp(y, x):
        return int(min(max(y, 0), shape[0] - 1)), int(min(max(x, 0), shape[1] - 1))

    reach = max(1.0, CORRIDOR_HALF_WIDTH_CELLS * window.factor)

    def intersects(points):
        if not points:
            return False
        ys, xs = np.asarray(points, dtype=float).T
        return (ys.max() >= -reach and ys.min() < shape[0] + reach
                and xs.max() >= -reach and xs.min() < shape[1] + reach)

    valley_fields, valley_links, valley_receiver = fields, bent, receiver
    if valley_parent is not None and seed is not None:
        valley_fields = valley_parent.fields
        valley_links = bent_links(window, valley_parent, seed)
        valley_receiver = _channel_receivers(valley_fields)

    if valley_links:
        parent_height = np.asarray(valley_fields["elevation"], dtype=float).ravel()
        parent_discharge = np.asarray(
            valley_fields.get("discharge_mean_m3s", discharge), dtype=float).ravel()
        sea_floor = float(sea_level) + SHORE_MARGIN_M
        river = rivers.ravel()
        parent_land = land.ravel()
        for cell, points in valley_links.items():
            r, c = divmod(cell, width)
            if not river[cell] or int(crop.rows[r]) * width + int(crop.cols[c]) in covered:
                continue
            if not intersects(points):
                continue
            end = int(valley_receiver.flat[cell])
            to_sea = not bool(parent_land[end])
            end_height = sea_floor if to_sea else max(sea_floor, float(parent_height[end]))
            start_height = max(end_height, float(parent_height[cell]))
            valleys.append((points, cell, end, to_sea))
            valley_floors.append(_parent_course_floor(
                points, start_height, end_height, float(parent_discharge[cell])))
            valley_discharge.append(float(parent_discharge[cell]))

    for k in range(rows_c.size):
        r, c = int(rows_c[k]), int(cols_c[k])
        if not (here_in[k] or there_in[k] or intersects(bent.get(r * width + c))):
            continue
        here = (float(here_y[k]), float(here_x[k]))
        if here_in[k] and outlets is not None and outlets[r, c]:
            release = _release(fields, crop, r, c, float(area_row[r]))
            if release > 0.0:
                y, x = clamp(*here)
                inflow_area[y, x] += release
                inflow_discharge[y, x] += float(discharge[r, c]) * release \
                    / max(float(drainage[r, c]), 1e-9)
        if target[k] < 0:
            if here_in[k]:
                sinks.append(r * crop.shape[1] + c)
            continue
        there = (float(there_y[k]), float(there_x[k]))
        if not (math.isfinite(there[0]) and math.isfinite(there[1])):
            continue
        if rivers[r, c]:
            weight = 0.0 if int(g_rows[k]) * width + int(g_cols[k]) in covered else 1.0
        elif drainage[r, c] >= FLOW_PATH_MIN_CELLS * float(area_row[r]):
            weight = FLOW_PATH_WEIGHT
        else:
            weight = 0.0
        if weight and r * width + c in bent:
            points = bent[r * width + c]
            bent_fixed.extend((p, q, weight) for p, q in zip(points[:-1], points[1:]))
            weight = 0.0
        if weight:
            segments.append((here, there, weight))
        if here_in[k] and not there_in[k]:
            # The world's water leaves the window here.
            y, x = _entry_cell(shape, there, here)
            exits[y, x] = True
        elif there_in[k] and not here_in[k]:
            # Injected at the centre of the world cell it drains into, on its
            # corridor, rather than on the rim (as a child map does).
            y, x = clamp(*there)
            inflow_area[y, x] += float(drainage[r, c])
            inflow_discharge[y, x] += float(discharge[r, c])
    fixed = [(a, b, 1.0) for a, b, _flow, _row, _col in course_segments(window, crop)]
    fixed.extend(bent_fixed)
    return {"segments": segments, "fixed": fixed, "valleys": valleys,
            "valley_floors": valley_floors, "valley_discharge": valley_discharge,
            "exits": exits,
            "sinks": sinks, "inflow_area": inflow_area, "inflow_discharge": inflow_discharge}


def _release(fields, crop: WorldCrop, row: int, col: int, cell_area_km2: float) -> float:
    """``lake_release`` for a crop cell: the lake's catchment let out at an
    outlet. The crop holds every neighbour of a cell inside the window."""
    from .regional_refinement_hydrology import world_neighbours
    receiver = _channel_receivers(fields)
    drainage = fields["drainage_km2"]
    width = crop.width
    index = int(crop.rows[row]) * width + int(crop.cols[col])
    arriving = 0.0
    for r, c in set(world_neighbours(int(crop.rows[row]), int(crop.cols[col]),
                                     crop.height, width)):
        local_r = r - crop.row0
        local_c = (c - crop.col0) % width
        if not (0 <= local_r < crop.shape[0] and 0 <= local_c < crop.shape[1]):
            continue
        if int(receiver[local_r, local_c]) == index:
            arriving += float(drainage[local_r, local_c])
    return max(0.0, float(drainage[row, col]) - arriving - cell_area_km2)


# ---------------------------------------------------------------------------
# Heights near the datum
# ---------------------------------------------------------------------------

def within_room(detail: np.ndarray, smooth: np.ndarray, held: np.ndarray, factor: int,
                coarse_land: np.ndarray, sea_level: float, margin: float) -> np.ndarray:
    """``detail`` that fits between the smooth ground and the coast's bound.

    Interior land must stay ``margin`` above the datum and open sea as far
    below it. Detail larger than the room the smooth ground leaves would be
    clipped there, every clipped cell at the same height: a low plain or a
    shallow sea drawn flat, its edge the step's cell outlines. Here the
    detail is eased into the room instead (``room * tanh(detail / room)``),
    so low ground is gentle and its roughness grows smoothly with its height
    above the shore, or the sea's depth below it. How much each cell is
    eased is read smoothly from the parent cells' share of interior land
    and open sea, so the easing has no block outlines either; the coast's
    own band, where the detail draws the shore, is left as it is."""
    room_land = np.maximum(smooth - (sea_level + margin), ROOM_MIN_M)
    room_sea = np.maximum((sea_level - margin) - smooth, ROOM_MIN_M)
    eased_land = room_land * np.tanh(detail / room_land)
    eased_sea = room_sea * np.tanh(detail / room_sea)
    inland = ds._bilinear(_neighbourhood(coarse_land, np.min).astype(float), factor)
    offshore = ds._bilinear((~_neighbourhood(coarse_land, np.max)).astype(float), factor)
    inland = np.where(held, 0.0, inland)
    return detail + inland * (eased_land - detail) + offshore * (eased_sea - detail)


def phase_heights(coarse_z: np.ndarray, coarse_land: np.ndarray, sea_level: float,
                  margin: float) -> tuple:
    """Each parent cell's land height and sea depth, ``(land, sea)``: its
    own where it is of that kind, else the mean of its neighbours of that
    kind, else the nearest such cell's; land at least ``margin`` above the
    datum and sea as far below it."""
    from .region_steps import nearest_fill
    z = np.asarray(coarse_z, dtype=float)
    land = np.asarray(coarse_land, dtype=bool)
    out = []
    for kind, bound, side in ((land, sea_level + margin, np.maximum),
                              (~land, sea_level - margin, np.minimum)):
        count = _neighbourhood(kind.astype(float), np.sum)
        total = _neighbourhood(np.where(kind, z, 0.0), np.sum)
        value = np.where(kind, z, total / np.maximum(count, 1.0))
        known = kind | (count > 0)
        value = nearest_fill(value, known) if known.any() else np.full(z.shape, bound)
        out.append(side(value, bound))
    return out[0], out[1]


def moved_shore_means(coarse_z: np.ndarray, coarse_land: np.ndarray, shore: np.ndarray,
                      factor: int, sea_level: float, margin: float) -> np.ndarray:
    """How far each parent cell's mean moves with a finer step's own coast
    (regional_coasts.free_shore), parent-shaped: zero where the shore keeps
    the parent's kind on every fine cell.

    A parent cell's mean holds its kind on every fine cell: a land cell's
    height, a sea cell's depth. Where the finer coast takes a land cell's
    fine cell into the sea, that fine cell counts the sea's depth round it
    rather than the land's height (:func:`phase_heights`, read between cell
    centres), and where it brings a sea cell's fine cell ashore, the land's
    height round it. Kept to the parent's own mean, a lone land cell the
    shore draws as a small island had its sea held a metre deep over the
    whole cell and its island raised hundreds of metres; a sea cell the
    shore half fills had its land held at the datum: squares of shallow sea
    and of low land the size of the step above's cells."""
    land_z, sea_z = phase_heights(coarse_z, coarse_land, sea_level, margin)
    shore = np.asarray(shore, dtype=bool)
    above = ds._expand(np.asarray(coarse_land, dtype=bool), factor)
    if np.array_equal(shore, above):
        return np.zeros(np.shape(coarse_z))
    moved = shore != above
    kind = np.where(shore, ds._bilinear(land_z, factor), ds._bilinear(sea_z, factor))
    change = np.where(moved, kind - ds._expand(np.asarray(coarse_z, dtype=float), factor), 0.0)
    return ds._block_mean(change, factor)


def moved_world_means(window: TileWindow, crop: WorldCrop, drawn: np.ndarray,
                      sea_level: float, margin: float) -> np.ndarray:
    """:func:`moved_shore_means` for the world's own cells (a continent, a
    region's first step), crop-shaped, and for their sea only: how far each
    world land cell's mean falls with the sea the tile's coast drew into it
    between the world's cells (:func:`world_coast`). Such a fine cell
    counts the sea's depth round it (:func:`phase_heights` of the world's
    cells, read between their centres) rather than its land's height. Kept
    to the land's own mean, a lone land cell held its sea a metre deep round
    an island hundreds of metres high, and a land cell half taken by the
    sea held that sea at the datum: flat squares of shallow sea. The sea
    is counted no deeper than :data:`COAST_SEA_DEPTH_M`: read between a
    mountain's cell and an ocean kilometres deep, the sea's depth round it
    took the whole mean, and the land with it, down to the shore.

    Land the coast drew into a world sea cell keeps the sea's mean, as
    before: the land round a sea cell is read at its neighbours' mean, far
    above the low fringe the coast draws there, and counting it raised the
    sea cell's own water to the datum.

    Each world cell the tile's own cells reach lies whole inside its
    window (the halo is wider than a world cell), so neighbouring tiles
    work out a shared cell's move from the same coast, but where their
    ground differs."""
    world_z = np.asarray(crop.fields["elevation"], dtype=float)
    world_land = np.asarray(crop.fields["land"], dtype=bool)
    row, col = crop.cell_of(window.lat, window.lon)
    reached = window.reached
    moved = ~np.asarray(drawn, dtype=bool) & world_land[row, col] & reached
    if not moved.any():
        return np.zeros(world_z.shape)
    _land_z, sea_z = phase_heights(world_z, world_land, sea_level, margin)
    fy, fx = crop.local(window.lat, window.lon)
    # The sea within a land cell lies by its coast: no deeper than a
    # coast's water, however deep the world's sea cells round it.
    depth = np.maximum(crop.bilinear(sea_z, fy, fx), sea_level - COAST_SEA_DEPTH_M)
    change = np.where(moved, depth - world_z[row, col], 0.0)
    cell = (row * crop.shape[1] + col)[reached]
    blocks = crop.shape[0] * crop.shape[1]
    count = np.bincount(cell, minlength=blocks)
    total = np.bincount(cell, weights=change[reached], minlength=blocks)
    return (total / np.maximum(count, 1)).reshape(crop.shape)


def guard_by_room(values: np.ndarray, low: np.ndarray, high: np.ndarray) -> np.ndarray:
    """The coast guard without clipping: a cell past its bound is put back
    inside it by ``WRONG_SIDE_SHARE`` of how far out it was, so the cells it
    stops keep their differences."""
    values = np.where(values < low, low + (low - values) * WRONG_SIDE_SHARE, values)
    return np.where(values > high, high - (values - high) * WRONG_SIDE_SHARE, values)


# ---------------------------------------------------------------------------
# The world's cells kept
# ---------------------------------------------------------------------------

def world_coast(window: TileWindow, crop: WorldCrop, land: np.ndarray, z: np.ndarray, *,
                held: np.ndarray, built: np.ndarray, shaped,
                set_down: Optional[np.ndarray] = None,
                links: Optional[tuple] = None,
                shore: Optional[np.ndarray] = None) -> np.ndarray:
    """The fine land with the world's coast kept at the world's own cells.

    The parent blocks' coast guard (its keep-land and keep-sea bands) is
    read on blocks centred between world cells, so it can leave the world's
    band; this puts the world's back:

    * outside the world's coastal band (a world cell and its eight
      neighbours all land, or all sea) the fine cells are what the world's
      are, except the water the coast forms drew inland (fjords, drowned
      valleys, lagoons), what the sea built offshore (barriers, cays) and
      the world's dry hollows;
    * inside it, a world land cell keeps more than half its fine cells
      land, its highest sea cells raised first, and a world sea cell at
      most :data:`regional_deposits.MAX_SEA_BLOCK_LAND` land, its lowest
      land cells sunk first, as the child maps' parent cells are.

    The land a moved island or a raise stroke out at sea set down
    (``set_down``) is kept as what the sea built is. Last, ``links``
    (:func:`world_links`) keep the world's narrow straits sea and its
    narrow land bridges land, so a strait one world cell wide stays open
    and a bridge stays whole. Returns the land the world's means are then
    put back on.

    A finer step passes its own coast (``shore``,
    regional_coasts.free_shore): it stands in for the step above's cells,
    inside the coastal band as well as outside it, with no share of land
    kept per cell; the coast forms, what the sea built and the links are
    kept on it as above.
    """
    from .regional_deposits import MAX_SEA_BLOCK_LAND
    world_land = np.asarray(crop.fields["land"], dtype=bool)
    row, col = crop.cell_of(window.lat, window.lon)
    if shore is None:
        interior = crop.neighbourhood(world_land, np.min)[row, col]
        open_sea = ~crop.neighbourhood(world_land, np.max)[row, col]
    else:
        interior = np.asarray(shore, dtype=bool)
        open_sea = ~interior
    water = np.zeros(land.shape, dtype=bool)
    raised = np.zeros(land.shape, dtype=bool)
    if shaped is not None:
        water = np.asarray(shaped.water, dtype=bool)
        if shaped.raised is not None:
            raised = np.asarray(shaped.raised, dtype=bool)
    if set_down is not None:
        raised = raised | set_down
    reached = window.reached
    land = np.asarray(land, dtype=bool).copy()
    land |= interior & ~water & ~built & reached
    land &= ~(open_sea & ~raised & ~held & ~built & reached)
    if shore is not None:
        return _with_links(land, links, built, held, raised, reached)

    blocks = crop.shape[0] * crop.shape[1]
    block = np.where(reached, row * crop.shape[1] + col, blocks).ravel()
    count = np.bincount(block, minlength=blocks + 1)
    flat_land = land.ravel()
    have = np.bincount(block, weights=flat_land.astype(float), minlength=blocks + 1)
    world = np.r_[world_land.ravel(), False]
    heights = np.asarray(z, dtype=float).ravel()

    def flip(candidates, want, by):
        """The first ``want[block]`` candidates of each block, ordered by ``by``."""
        cells = np.flatnonzero(candidates)
        if not cells.size:
            return cells
        cells = cells[np.lexsort((by[cells], block[cells]))]
        owner = block[cells]
        rank = np.arange(cells.size) - np.searchsorted(owner, owner, side="left")
        return cells[rank < want[owner]]

    short = np.where(world, count // 2 + 1 - have, 0)
    short[blocks] = 0
    candidates = ~flat_land & world[block] & ~water.ravel() & ~built.ravel() & reached.ravel()
    flat_land[flip(candidates & (short[block] > 0), short, -heights)] = True
    have = np.bincount(block, weights=flat_land.astype(float), minlength=blocks + 1)
    over = np.where(~world, have - np.floor(MAX_SEA_BLOCK_LAND * count), 0)
    over[blocks] = 0
    candidates = (flat_land & ~world[block] & ~raised.ravel() & ~held.ravel() & ~built.ravel()
                  & reached.ravel())
    flat_land[flip(candidates & (over[block] > 0), over, heights)] = False
    land = flat_land.reshape(land.shape)
    # Each link only adds its own world cell's kind, so the counts above
    # still hold.
    return _with_links(land, links, built, held, raised, reached)


def _with_links(land, links, built, held, raised, reached):
    """``land`` with the world's narrow straits open and its land bridges
    whole (regional_coasts.narrow_links). What the sea built stands (its
    lagoons keep their own ways out)."""
    if links is None:
        return land
    sea_link, land_link = links
    return (land | (land_link & ~built & reached)) & ~(sea_link & ~built & ~held & ~raised
                                                       & reached)


def world_links(window: TileWindow, crop: WorldCrop):
    """The fine cells keeping the world's (or the step above's) narrow
    straits and land bridges on the tile: ``regional_coasts.narrow_links``
    on its cells, ``(sea, land)`` or ``(None, None)``."""
    row, col = crop.cell_of(window.lat, window.lon)
    fy, fx = crop.local(window.lat, window.lon)
    sea, land = coasts.narrow_links(np.asarray(crop.fields["land"], dtype=bool), row, col,
                                    fy, fx, wrap_width=crop.width if crop.full else None)
    if sea is None:
        return None
    reached = window.reached
    return sea & reached, land & reached



def _ramp_groups(values: np.ndarray, groups: np.ndarray, full: bool) -> np.ndarray:
    """``values``, one per group of a disc's hub (disc_shape.hub_groups)
    held on each of its cells, as ramps between the groups' middles rather
    than steps at their edges: each row averaged along itself over its
    groups' width, wrapping round a whole ring."""
    out = values.copy()
    spans = np.array([np.unique(row, return_counts=True)[1].max() for row in groups])
    for span in np.unique(spans[spans > 1]):
        rows = spans == span
        block = values[rows]
        half = int(span) // 2
        mode = "wrap" if full else "edge"
        padded = np.pad(block, ((0, 0), (half, int(span) - half)), mode=mode)
        total = np.cumsum(np.pad(padded, ((0, 0), (1, 0))), axis=1)
        out[rows] = (total[:, int(span):int(span) + block.shape[1]]
                     - total[:, :block.shape[1]]) / float(span)
    return out


def keep_world_means(z: np.ndarray, window: TileWindow, crop: WorldCrop,
                     target: np.ndarray, low: np.ndarray, high: np.ndarray,
                     fixed: Optional[np.ndarray] = None, iterations: int = 6,
                     floor: Optional[np.ndarray] = None,
                     keep: Optional[np.ndarray] = None) -> np.ndarray:
    """``z`` with every world cell's mean over its fine cells put back to
    ``target`` (crop-shaped), land kept above ``low`` and sea below ``high``:
    ``regional_refinement_geometry.conserve_by_room``, with the world's cells
    for blocks.

    The correction is spread smoothly (read bilinearly between world cell
    centres, so no world cell's outline shows), each cell moved in
    proportion to its room above or below its bound, and the last of it is
    taken out per world cell exactly (``iterations`` smooth passes first:
    :data:`MEAN_PASSES` on a tile). ``fixed`` cells keep their heights
    unless all of their world cell is fixed, or so many that its mean would
    fall on a handful of cells; ``keep`` cells (what the sea built) keep
    theirs then too. No cell is clipped to its bound: a world cell kept at
    its bound would be flat, and every finer step under it flat too. The
    sea is kept above ``floor`` (:func:`tile_floor`), when given.
    """
    row, col = crop.cell_of(window.lat, window.lon)
    blocks = crop.shape[0] * crop.shape[1]
    reached = window.reached.ravel()
    cell = (row * crop.shape[1] + col).ravel()
    target = np.asarray(target, dtype=float).ravel()
    of_block = np.arange(blocks)
    groups = crop.fields.get(HUB_GROUP_FIELD)
    if groups is not None:
        # A disc's hub (disc_shape.hub_groups): its slivers' means are held
        # together, over groups about as wide as they are tall.
        _numbers, of_block = np.unique(np.asarray(groups).ravel(), return_inverse=True)
        cell = of_block[cell]
        sizes = np.bincount(of_block)
        target = np.bincount(of_block, weights=target) / np.maximum(sizes, 1)
        blocks = target.size
    # Cells past the antipode's circle share one block of their own, never kept.
    block = np.where(reached, cell, blocks)
    if fixed is not None:
        # Held cells that would leave a world cell's correction to a
        # handful of cells move too: no lone pit beside a held fjord.
        fixed = release_pinned(z, block, target,
                               low, high, np.asarray(fixed, bool).ravel(),
                               floor=None if floor is None else np.ravel(floor),
                               keep=None if keep is None else np.ravel(keep))
    free = np.ones(z.size, dtype=bool) if fixed is None else ~np.asarray(fixed, bool).ravel()
    free_count = np.bincount(block, weights=free.astype(float), minlength=blocks + 1)
    free = (free | (free_count[block] == 0)) & reached
    fy, fx = crop.local(window.lat, window.lon)

    def spread(values):
        values = np.asarray(values, dtype=float)[of_block].reshape(crop.shape)
        if groups is not None:
            values = _ramp_groups(values, np.asarray(groups), crop.full)
        return crop.bilinear(values, fy, fx)

    out = conserve_by_room(np.asarray(z, dtype=float), block,
                           target, low, high, spread,
                           free=free, iterations=iterations, floor=floor)
    return out.reshape(z.shape)


def ease_open_sea(z: np.ndarray, window: TileWindow, crop: WorldCrop, ease: np.ndarray,
                  high: np.ndarray, fixed: Optional[np.ndarray] = None,
                  floor: Optional[np.ndarray] = None) -> np.ndarray:
    """``z`` (each world cell at its mean) with every open-sea world cell's
    mean moved by ``ease`` (crop-shaped, :func:`sea_floor_ease`), smoothly
    and exactly, as :func:`keep_world_means` puts a mean back. Only the fine
    cells of world cells with an ease move: every other cell, the coasts,
    the shelves and the land, keeps its height to the bit. The sea is kept
    above ``floor``, when given."""
    row, col = crop.cell_of(window.lat, window.lon)
    blocks = crop.shape[0] * crop.shape[1]
    ease = np.asarray(ease, dtype=float)
    flat = (row * crop.shape[1] + col).ravel()
    moved = (ease.ravel()[flat] != 0.0) & window.reached.ravel()
    if fixed is not None:
        moved &= ~np.asarray(fixed, bool).ravel()
    block = np.where(moved, flat, blocks)
    flat_z = np.asarray(z, dtype=float).ravel()
    cells = np.bincount(block, minlength=blocks + 1)[:blocks]
    now = np.bincount(block, weights=flat_z, minlength=blocks + 1)[:blocks] \
        / np.maximum(cells, 1)
    goal = np.where(cells > 0, now + ease.ravel(), now)
    fy, fx = crop.local(window.lat, window.lon)

    def spread(values):
        return crop.bilinear(np.asarray(values, dtype=float).reshape(crop.shape), fy, fx)

    # The change fades to nothing where an eased cell meets one kept
    # exactly: no step along the shelves' edges.
    taper = np.clip(2.0 * spread((ease != 0.0).astype(float)) - 1.0, 0.0, 1.0)
    out = conserve_by_room(flat_z, block, goal, -np.inf, np.ravel(high), spread, free=moved,
                           iterations=EASE_PASSES, taper=taper,
                           floor=None if floor is None else np.ravel(floor))
    return out.reshape(z.shape)


# ---------------------------------------------------------------------------
# One tile
# ---------------------------------------------------------------------------

def survey_power(window: TileWindow, crop: WorldCrop, cfg, *, seed: int,
                 scales: Mapping[str, float], owned: np.ndarray,
                 boundary: Optional[Mapping[str, Any]] = None,
                 edits: Optional[Sequence[Mapping[str, Any]]] = None,
                 subcell_relief: bool = False) -> np.ndarray:
    """The stream power of the tile's stored land cells on the first routing
    of its ground, before any erosion: what the continent's power scale is
    the 99th percentile of (world/continent_generation.py)."""
    return tile_ground(window, crop, cfg, seed=seed, scales=scales, survey=owned,
                       boundary=boundary, edits=edits, subcell_relief=subcell_relief)


def _lay_landforms(z: np.ndarray, window: TileWindow, crop: WorldCrop,
                   landforms: Sequence[Mapping[str, Any]], land: np.ndarray,
                   sea_level: float) -> np.ndarray:
    """The tile's ground with the world's landforms laid on its ``land``
    (world/landform_relief.py), less their mean over each coarser cell
    (world/continent_sculpt.py ``less_cell_means``): the coarser map holds
    each at its own detail."""
    from .continent_sculpt import less_cell_means
    from .landform_relief import relief
    change = relief(landforms, window.lat, window.lon, z, window.cell_km, crop.radius_km,
                    land=land & window.reached)
    if change is None:
        return z
    shaped = z + np.where(land, less_cell_means(change, window, crop), 0.0)
    # The land stays land: the mean taken back never sinks it to the sea.
    return np.where(land, np.maximum(shaped, sea_level + SHORE_MARGIN_M), z)


def tile_ground(window: TileWindow, crop: WorldCrop, cfg, *, seed: int,
                scales: Mapping[str, float],
                timings: Optional[Dict[str, float]] = None,
                survey: Optional[np.ndarray] = None,
                boundary: Optional[Mapping[str, Any]] = None,
                edits: Optional[Sequence[Mapping[str, Any]]] = None,
                fjords_in_band: bool = False,
                drawing: Optional[Mapping[str, Any]] = None,
                held_means: Optional[np.ndarray] = None,
                crisp_edges: Optional[Mapping[str, Any]] = None,
                subcell_relief: bool = False,
                landforms: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """The finished ground of one tile's window: heights, land and the coast
    forms drawn on it. Pure: reads ``crop``, returns arrays.

    With ``survey`` (a mask of cells), only the stream power at those land
    cells on the first routing is returned (:func:`survey_power`).
    ``boundary`` stands in for the world's water on the tile
    (:func:`tile_boundary`): a region's finer steps, refined from the step
    above rather than from the world, pass their own. ``edits`` are the
    strokes painted on the continent that reach the tile
    (world/continent_sculpt.py): their fine shape is laid on the generated
    detail before the rivers and the erosion (after it, on a map coarser
    than the one they were painted on), where they were painted, on ground
    read from a ``crop`` with their mean taken out (``held_means``: what that
    mean was over each of its cells, for a region's finer step; the
    world's cells keep the strokes' own mean over the tile). Finer region
    steps also pass ``fjords_in_band``: their fjords
    reach inland only across the step above's coastal band (its land cells
    with sea beside them). A region built from the author's own map passes
    its ``drawing`` (world/region_drawing.py): last of all, the drawn land
    and sea and the drawn heights are held on the tile, its fine detail
    kept. ``crisp_edges`` are the world's crisp island edges
    (world/crisp_coasts.py task_edges): near them the tile's coast is the
    edge the author drew. ``landforms`` are the world's tepuis, tower
    karst, mesa country, inselbergs and badlands the tile's cells
    resolve (world/landform_relief.py): their shapes are laid on the ground
    after the erosion and the coast forms, before the means are put back."""
    from . import built_islands
    from .allocator import release_freed_blocks
    timings = {} if timings is None else timings
    clock = time.perf_counter()

    def lap(name):
        nonlocal clock
        # What the stage freed is handed back before the next one
        # (world/allocator.py): a tile worker's peak is then its largest
        # stage's, not every stage's leftovers together.
        release_freed_blocks()
        now = time.perf_counter()
        timings[name] = round(timings.get(name, 0.0) + now - clock, 4)
        clock = now

    factor = window.factor
    shape = window.shape
    cell_km = window.cell_km
    sea_level = float(getattr(cfg, "sea_level_m", 0.0))
    parent = parent_fields(window, crop)
    cwindow = _parent_window(window)
    coarse_z = parent["elevation"]
    coarse_land = parent["land"]
    platform = built_islands.saved_platform(parent.get("biome_id"), coarse_land)
    platform_z = coarse_z
    if platform is not None:
        coarse_z = built_islands.ground_without(coarse_z, platform)
        coarse_land = coarse_land & ~platform
    dx_km = np.full(shape[0], cell_km)
    steps = [np.full(shape, math.hypot(dy * cell_km, dx * cell_km))
             for dy, dx in ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))]
    area = np.full(shape, cell_km * cell_km)
    world_km = cell_km * factor

    def noise(salt, octaves, start_km=world_km):
        return coordinate_fbm(seed ^ salt, window.y_km, window.x_km, start_km, octaves, ds.HURST)
    lap("read")

    # -- terrain: generated detail, scaled by the relief already there -----
    relief = ds._bilinear(_neighbourhood(coarse_z, np.max) - _neighbourhood(coarse_z, np.min),
                          factor)
    if subcell_relief and "terrain_slope_m_m" in crop.fields:
        # The bounded elevation stencil can contain just one native sample.
        # Its measured grade supplies the missing relief across one block.
        row, col = crop.cell_of(window.lat, window.lon)
        grade = crop.fields["terrain_slope_m_m"][row, col]
        relief = np.maximum(relief, np.maximum(grade, 0.0) * world_km * 1000.0)
    octaves = max(1, int(round(math.log2(factor))) + 2)
    detail = noise(DETAIL_SALT, octaves) * relief * ds.DETAIL_FRACTION / ds._FBM_RANGE

    keep_land = ds._expand(_neighbourhood(coarse_land, np.min), factor).astype(bool)
    keep_sea = ds._expand(~_neighbourhood(coarse_land, np.max), factor).astype(bool)
    coast = coasts.coarse_fields(parent, cwindow)
    if coast is not None and platform is not None:
        coast = coasts.without_wall(coast, built_islands.wall_zone(platform))
    worn = coasts.worn_detail(coast, coarse_land, keep_land, keep_sea, detail, relief, None,
                              factor, None, pattern=noise(WEAR_SALT, 2))
    if worn is not None:
        detail = worn
    # A hollow below the datum the world holds as land keeps its own depth:
    # the world's own cells, not parent blocks read between them, which dip
    # below the datum beside every coast and would hold dry land there at
    # the sea's depth.
    block_row, block_col = crop.cell_of(window.coarse_lat, window.coarse_lon)
    hollow = (np.asarray(crop.fields["land"], dtype=bool)[block_row, block_col]
              & (np.asarray(crop.fields["elevation"])[block_row, block_col] <= sea_level)
              & coarse_land & window.coarse_reached)
    held = keep_land & ds._expand(_neighbourhood(hollow, np.max), factor).astype(bool)
    hollow_shape = None
    if getattr(crop, "nested", False):
        # A finer step's dry hollow is read between the step above's cells,
        # as its coast is: held whole, the step above's cells under it were
        # squares of land below the sea, and every finer step's after it.
        hollow_shape = (ds._bilinear(hollow.astype(float), factor) >= 0.5) & window.reached
        held = hollow_shape
    smooth_z = ds._bilinear(coarse_z, factor)
    # A finer fjord reaches in across the step above's coastal band only.
    inland = keep_land
    shore = None
    if getattr(crop, "nested", False):
        # A finer step draws its own coast (regional_coasts.free_shore):
        # where its ground stands higher, and its coast's own noise, take
        # the coast across the step above's cells, with the step above's
        # land and islands kept. The guard, the settle and the world's
        # cells then hold this coast rather than the step above's cells.
        scale = relief * ds.DETAIL_FRACTION / ds._FBM_RANGE
        lift = np.where(scale > 0.0, detail / np.maximum(scale, 1e-9), 0.0)
        longer = int(round(math.log2(coasts.SHORE_NOISE_CELLS)))
        own = noise(SHORE_SALT, octaves + longer, world_km * coasts.SHORE_NOISE_CELLS)
        wander = (coasts.SHORE_HEIGHT_WEIGHT * np.clip(lift / ds._FBM_RANGE, -1.0, 1.0)
                  + coasts.SHORE_NOISE_WEIGHT * np.clip(own / ds._FBM_RANGE, -1.0, 1.0))
        shore = coasts.free_shore(coarse_land, factor, wander)
        keep_land = shore
        keep_sea = ~shore
        # Each parent cell's mean moves with the land or sea its own coast
        # took from it (:func:`moved_shore_means`).
        moved = moved_shore_means(coarse_z, coarse_land, shore, factor, sea_level,
                                  SHORE_MARGIN_M)
        if np.any(moved):
            # Read between the moved means, so the sea round a shrunken
            # island deepens toward it smoothly, not into a moat.
            smooth_z = ds._bilinear(coarse_z + moved, factor)
    else:
        moved = np.zeros(np.shape(coarse_z))
    detail = within_room(detail, smooth_z, held, factor, coarse_land, sea_level, SHORE_MARGIN_M)
    z = conserve(smooth_z + detail, coarse_z + moved, factor)
    detail_amplitude = ds._bilinear(ds._block_mean(np.abs(detail), factor), factor)
    shaped = None

    def guard(values):
        low, high = coasts.bounds(keep_land=keep_land, keep_sea=keep_sea, held=held,
                                  sea_level=sea_level, shaped=shaped, margin=SHORE_MARGIN_M)
        return guard_by_room(values, low, high)

    def land_of(values):
        return (values > sea_level) | held

    z = guard(z)
    # The land a moved island set down (world/region_island_moves.py) and a
    # raise stroke painted out at sea stand where the step above is sea: the
    # coast guard holds them as land, and the settle and the world's coast
    # leave them be.
    # A stroke that keeps its footprint (world/continent_sculpt.py
    # held_folds) is laid whole on ground built without it; the coarser
    # cells' means are kept to their own plus its mean over them (``whole``,
    # its change). On a map coarser than the one it was painted on it is
    # laid after the erosion, its mean where it lies (``late``). The survey
    # of the ground's stream power leaves them out: the erosion's yardsticks
    # are the world's, so a stroke on a region of one tile does not wear the
    # rest of it differently.
    # A World map stamp laid at the tile's detail (world_stamps) is left out
    # of the survey too, so the tiles it does not reach keep their bytes.
    from .coast_lasso import is_lasso
    from .continent_sculpt import FOOTPRINT, keeps_footprint, laid_late, lay_on, world_detail
    edits = list(edits or ())
    coast_lassos = edits if all(is_lasso(op) for op in edits) else []
    if coast_lassos:
        edits = []
    late = [op for op in edits if laid_late(op, cell_km)]
    vacated = None
    edits = [op for op in edits if not laid_late(op, cell_km)
             and not (survey is not None and (keeps_footprint(op) or world_detail(op)))]
    set_down = None
    whole = None
    # What the strokes laid on the tile changed: the sea floor's bound
    # follows a trench an author cut.
    stroke_cut = None
    # The cells a moved island was lifted off at its old site.
    lifted = None
    if edits:
        set_down = np.zeros(shape, dtype=bool)
        laid: Dict[str, Any] = {}
        before = z
        z = lay_on(z, window, crop, edits, crop.radius_km, set_down=set_down,
                   sea_level=sea_level, laid=laid, gravity_ms2=cfg.gravity)
        stroke_cut = z - before
        whole = laid.get("change")
        lifted = laid.get("lifted")
        if lifted is not None and set_down.any():
            lifted = lifted & ~set_down
        # The cells the island was lifted off (less any it was set down on
        # again): its old site, which is sea.
        vacated = lifted
        if set_down.any():
            keep_sea = keep_sea & ~set_down
            keep_land = keep_land | set_down
            inland = inland | set_down
        else:
            set_down = None
        if shore is not None:
            # The free shore's land where the step above is sea gives way to
            # a stroke that sinks it: the old site of an island moved away
            # (world/region_island_moves.py) is sea, not held up as shore.
            # The land it set down is not: laid under the sea while its cell
            # takes the mean back, the guard lifts it to the shore.
            # Where the step above is land, the cells the island was
            # lifted off give way too: an islet the finer coast drew apart
            # from the step above's land was held up there at the shore
            # (a flat skin half a metre above the sea), its cell above's
            # mean already lowered by the island's going.
            above_sea = ~ds._expand(coarse_land, factor).astype(bool)
            if lifted is not None:
                above_sea = above_sea | lifted
            sunk = (stroke_cut < 0.0) & (z <= sea_level) & above_sea
            if set_down is not None:
                sunk &= ~set_down
            if sunk.any():
                shore = shore & ~sunk
                keep_land = keep_land & ~sunk
                keep_sea = keep_sea | sunk
                # The means the settle keeps move with the coast as it now
                # is: read off the shore before, the land given way still
                # lifted its cell's mean, and the settle stood its sea back
                # up as land at the shore.
                moved = moved_shore_means(coarse_z, coarse_land, shore, factor, sea_level,
                                          SHORE_MARGIN_M)
        z = guard(z)
    # A stamped crater lake, cenote or maar (or a crater that keeps its lake)
    # keeps its bowl and rim as laid, as the world's rebuild keeps them
    # (world/craters.py ``kept_ground``): the rivers' corridors, the erosion
    # and the coast forms leave them be, so the rain fills the bowl here as
    # it does on the World map.
    bowl = None
    if edits:
        from .craters import kept_on
        bowl = kept_on(edits, window.lat, window.lon, crop.radius_km)
    lap("terrain")

    # -- rivers: the world's courses as corridors, its outlets and inflows --
    if boundary is None:
        boundary = tile_boundary(window, crop)
    burn = corridor_depth(shape, boundary["segments"], factor, detail_amplitude, None,
                          warp_noise=(noise(WARP_ROW_SALT, 3), noise(WARP_COL_SALT, 3)),
                          fixed=boundary.get("fixed", ()))
    if bowl is not None:
        burn = np.where(bowl, 0.0, burn)
    z = np.where(z > sea_level, np.maximum(z - burn, sea_level + SHORE_MARGIN_M), z)
    exits = boundary["exits"].copy()
    if boundary["sinks"]:
        row, col = crop.cell_of(window.lat, window.lon)
        flat = row * crop.shape[1] + col
        for sink in boundary["sinks"]:
            cells = np.flatnonzero(flat.ravel() == sink)
            if cells.size:
                exits.flat[cells[int(np.argmin(z.flat[cells]))]] = True
    coarse_routing = parent.get("hydrology_routing_elevation_m")
    floor = None
    if coarse_routing is not None:
        coarse_lift = np.where(coarse_land, np.maximum(coarse_routing - coarse_z, 0.0), 0.0)
        if coarse_lift.max() > 0.5:
            smooth = ds._bilinear(coarse_z, factor) - burn
            floor = (ds._bilinear(coarse_lift, factor) > 0.5,
                     smooth + ds._bilinear(coarse_lift, factor), smooth)
    lap("boundary")

    # -- erosion at the fine cell size, on the continent's yardsticks -------
    land = land_of(z)
    relief_m = float(scales.get("relief_m") or 0.0)
    peak = float(scales.get("power") or 0.0)
    if survey is not None:
        _filled, receiver, _order, drainage = _route(
            z, land, exits & land, steps, sea_level, area, boundary["inflow_area"], floor)
        power = np.sqrt(np.maximum(drainage, 0.0)) * _slope_to_receiver(z, receiver, cell_km, dx_km)
        return power[land & survey]
    if land.any() and relief_m > 0.0 and peak > 0.0:
        receiver = drainage = None
        for step in range(EROSION_PASSES):
            if step < EROSION_ROUTINGS or receiver is None:
                _filled, receiver, _order, drainage = _route(
                    z, land, exits & land, steps, sea_level, area, boundary["inflow_area"], floor)
            slope = _slope_to_receiver(z, receiver, cell_km, dx_km)
            power = np.sqrt(np.maximum(drainage, 0.0)) * slope
            cut = np.minimum(power / peak, ds.INCISION_CEILING) * relief_m * EROSION_STRENGTH \
                / EROSION_PASSES
            if bowl is not None:
                cut = np.where(bowl, 0.0, cut)
            z = np.where(land & (z > sea_level),
                         np.maximum(z - cut, sea_level + SHORE_MARGIN_M), z)
    lap("erosion")

    # -- coast forms on the eroded ground ------------------------------------
    if coast is not None:
        land = land_of(z)
        _filled, coast_receiver, _order, coast_drainage = _route(
            z, land, exits & land, steps, sea_level, area, boundary["inflow_area"], floor)
        protected = held.copy()
        if bowl is not None:
            protected |= bowl
        if lifted is not None:
            # The sea builds no barrier, cay or lagoon in the step above's
            # cells an island was lifted off: a barrier island moved away
            # stood again at its old site (and at its new one), the coast
            # there being as it was; and a lagoon left there without it,
            # held at its depth, made the sea beside it take its cell's
            # mean and stand above the sea.
            protected |= ds._expand(ds._block_mean(lifted.astype(float), factor) > 0.0,
                                    factor).astype(bool)
        for name, threshold in (("lake", 0.3), ("salt_pan", 0.3)):
            coarse_mask = parent.get(name)
            if coarse_mask is not None and np.any(coarse_mask):
                protected |= ds._bilinear(np.asarray(coarse_mask, dtype=float), factor) > threshold
        rng = np.random.default_rng((int(seed) ^ coasts.DEPOSIT_SEED_SALT) % (2 ** 63))
        # A fjord cut further in than the step above's coastal band runs up
        # a valley the step above holds as land, where its river runs, and
        # takes the river's catchment with it to the frame's edge.
        shaped = coasts.carve(z, land, coast, coarse_z, coarse_land, cwindow, cfg,
                              sea_level=sea_level, receiver=coast_receiver,
                              drainage=coast_drainage, dy_km=cell_km, dx_km=dx_km,
                              keep_sea=keep_sea, protected=protected, rng=rng,
                              fjord_reach=~inland if fjords_in_band else None)
        if shaped is not None:
            z = shaped.elevation
    lap("coast")

    # -- the world's landforms, on the eroded ground ------------------------
    # Laid after the erosion, so the erosion's routing, which reaches across
    # the whole tile, wears the rest of it as before: the ground changes
    # only round each landform.
    if landforms:
        # Inland of the coast, off a dry hollow and a stamped lake's bowl.
        room = keep_land & ~held & (z > sea_level + SHORE_MARGIN_M)
        if bowl is not None:
            room &= ~bowl
        if shaped is not None:
            room &= ~shaped.water
        z = _lay_landforms(z, window, crop, landforms, room, sea_level)
        lap("landforms")

    settle_to = coarse_z + moved
    if whole is not None:
        settle_to = settle_to + ds._block_mean(whole, factor)
    z, settled = coasts.settle(z, settle_to, factor, keep_land=keep_land, keep_sea=keep_sea,
                               held=held, sea_level=sea_level, shaped=shaped,
                               coarse_land=coarse_land, margin=SHORE_MARGIN_M,
                               conserve=conserve_within_room,
                               floor=tile_floor(window, crop, stroke_cut),
                               own_coast=shore is not None)
    # A late stroke that leaves every cell on its side of the sea is laid on
    # the finished ground, after the world's means are put back (``after``):
    # the means are then kept on ground built as it was without it, and the
    # stroke's mean added to them, so the cells away from it are those a
    # build without it gives. Laid before the means, its height moved the
    # room every cell of the world cell takes the correction in by, and the
    # whole of a small region's first step by tens of centimetres.
    late_after = False
    if late:
        late_down = np.zeros(shape, dtype=bool)
        laid = {}
        before = z
        z = lay_on(z, window, crop, late, crop.radius_km, set_down=late_down,
                   sea_level=sea_level, laid=laid, gravity_ms2=cfg.gravity)
        late_after = not late_down.any() and np.array_equal(land_of(z), land_of(before))
        if late_after:
            z = before
        else:
            stroke_cut = z - before if stroke_cut is None else stroke_cut + (z - before)
            if laid.get("change") is not None:
                whole = laid["change"] if whole is None else whole + laid["change"]
            if late_down.any():
                set_down = late_down if set_down is None else set_down | late_down
    fine_built = np.zeros(shape, dtype=bool)
    if platform is not None:
        z, fine_built = built_islands.stand_platform(z, platform_z, platform, factor)
        coasts.clear_wall(shaped, fine_built,
                          ds._expand(built_islands.wall_zone(platform), factor).astype(bool))
    land = land_of(z)
    coasts.settle_seabed(shaped, land)
    lap("settle")

    # -- the world's cells: its coast, then its means put back --------------
    # A world land cell at or below the datum is a dry hollow the world
    # holds as land: its fine cells keep their own depth, as ``held`` do.
    row, col = crop.cell_of(window.lat, window.lon)
    if hollow_shape is None:
        held = held | (np.asarray(crop.fields["land"], dtype=bool)[row, col]
                       & (np.asarray(crop.fields["elevation"])[row, col] <= sea_level)
                       & window.reached)
    links = world_links(window, crop)
    land = world_coast(window, crop, land | held, z, held=held, built=fine_built, shaped=shaped,
                       set_down=set_down, links=links, shore=shore)
    low = np.where(land & ~held, sea_level + SHORE_MARGIN_M, -np.inf)
    high = np.where(land, np.inf, sea_level - SHORE_MARGIN_M)
    fixed = fine_built.copy()
    if shaped is not None and shaped.hold is not None:
        # What the coast forms drowned keeps its floor, as in the settle.
        fixed |= shaped.hold & ~land
    if shaped is not None and links is not None:
        # A fjord or drowned valley across a kept bridge is not drawn there.
        shaped.kind = np.where(links[1] & coasts.drawn_water(shaped.kind),
                               0, shaped.kind).astype(np.int8)
    target = crop.fields["elevation"]
    if held_means is not None:
        target = np.asarray(target, dtype=float) + held_means
    elif whole is not None:
        from .continent_sculpt import crop_means
        target = np.asarray(target, dtype=float) + crop_means(whole, window, crop)
    # Each mean moves with the coast as it now stands: the shore and the
    # links the world's cells kept. What the coast forms drew keeps its
    # cell's mean as before (a fjord's own floor is held).
    drawn = land
    if shaped is not None:
        drawn = drawn | shaped.water
        if shaped.raised is not None:
            drawn = drawn & ~shaped.raised
    # A low plain rises into the higher ground round it and a shoal sinks
    # into the deeper sea, and a world cell's mean moves with the coast the
    # tile drew between the world's cells. A finer step reads its step
    # above's cells, whose plains and shoals already do, and keeps their
    # means but where its own coast moved.
    if not getattr(crop, "nested", False):
        target = (np.asarray(target, dtype=float) + low_plain_lift(crop, sea_level)
                  + shoal_sink(crop, sea_level)
                  + moved_world_means(window, crop, drawn, sea_level, SHORE_MARGIN_M))
    elif shore is not None:
        # On a finer step what the coast forms drew counts as the step
        # above's kind there, its water and what the sea built. Counted as
        # land, a lagoon over the step above's sea raised its cell's mean
        # by the heights of the land round it, and the sea cells left free
        # took it: a barrier island stood hundreds of metres high, and the
        # old site of one moved away rose as land.
        if shaped is not None:
            formed = shaped.water
            if shaped.raised is not None:
                formed = formed | shaped.raised
            drawn = np.where(formed, ds._expand(np.asarray(coarse_land, dtype=bool),
                                                factor).astype(bool), land)
        moved = moved_shore_means(coarse_z, coarse_land, drawn, factor, sea_level,
                                  SHORE_MARGIN_M)
        if np.any(moved):
            # The step above's cells under the window, less the crop's margin.
            target = np.array(target, dtype=float)
            rows, cols = np.shape(moved)
            m = crop.margin
            target[m:m + rows, m:m + cols] += moved
    # No sea floor deeper than the world's deepest cells round it allow.
    floor = tile_floor(window, crop, stroke_cut)
    z = keep_world_means(z, window, crop, target, low, high, fixed=fixed,
                         iterations=MEAN_PASSES, floor=floor,
                         keep=None if shaped is None else shaped.forms)
    if boundary.get("valleys"):
        # A finer step's carried rivers run in valleys falling along their
        # courses, laid on the finished ground, and the means put back once
        # more with the valleys' floors held: laid before, a floor was raised
        # with the rest of a cell whose ridge it crossed, as high as the
        # ridge again.
        gorge = None
        if landforms:
            # A canyon's reach is a gorge (world/landform_relief.py).
            from .landform_relief import canyon_weights
            gorge = canyon_weights(landforms, boundary["valleys"], window, crop.radius_km,
                                   discharge=boundary.get("valley_discharge"))
        valley, floors = course_valleys(z, boundary["valleys"], factor,
                                        sea_level + SHORE_MARGIN_M,
                                        profiles=boundary.get("valley_floors"), gorge=gorge)
        floors &= land & ~held
        if floors.any():
            z = keep_world_means(valley, window, crop, target, low, high,
                                 fixed=fixed | floors, iterations=MEAN_PASSES, floor=floor,
                                 keep=None if shaped is None else shaped.forms)
    ease = crop.fields.get(SEA_FLOOR_EASE_FIELD)
    if ease is not None and np.any(ease):
        # The open sea's means eased between the world's cells, read off the
        # world only (a region's finer step keeps the step above's). The
        # land a moved island or a raise stroke set down out at sea keeps
        # its height: its world cell is open sea, and eased with the rest
        # of the cell the island went back under it.
        if set_down is not None:
            fixed = fixed | set_down
        z = ease_open_sea(z, window, crop, ease, high, fixed=fixed, floor=floor)
    # A disc's small lakes near its hub stand in round bowls, not in the
    # slivers their cells are (disc_shape.round_hub_water).
    z = round_lake_ground(z, window.lat, window.lon, (row, col), crop.fields, crop.radius_km,
                          sea_level)
    if late_after:
        before = z
        z = lay_on(z, window, crop, late, crop.radius_km, sea_level=sea_level,
                   gravity_ms2=cfg.gravity)
        if not np.array_equal(land_of(z), land_of(before)):
            # It reached the other side of the sea on the finished ground:
            # its cells keep their side, at the shore.
            z = np.where(land_of(before), np.maximum(z, sea_level + SHORE_MARGIN_M),
                         np.minimum(z, sea_level - SHORE_MARGIN_M))
    if vacated is not None and vacated.any():
        # An island's old site stays sea. The step above holds the island
        # as its cells' means, and where its old and new sites share a cell
        # (a world cell, or a coarser step's) the means put back the volume
        # the island took away onto the old site: a moved islet left land
        # standing up to 40 m where it had been.
        z = np.where(vacated, np.minimum(z, sea_level - SHORE_MARGIN_M), z)
    land = land_of(z)
    lap("world_means")
    coast_kind = (np.zeros(shape, dtype=np.int8) if shaped is None
                  else shaped.kind.astype(np.int8))
    if crisp_edges:
        # A crisp island's edge is the coast within a cell and a half of it,
        # with no coast form on it (world/crisp_coasts.py).
        from .crisp_coasts import tile_edges
        z, land, crisp_use = tile_edges(z, land, window.lat, window.lon, crisp_edges, cell_km,
                                        sea_level=sea_level)
        if crisp_use is not None:
            held = held & land
            coast_kind = np.where(crisp_use, 0, coast_kind).astype(np.int8)
        lap("crisp_edges")
    if coast_lassos:
        # The local shore was already routed and drawn from its parent.
        # Reshape it here so the fine erosion and mean correction cannot
        # propagate a lasso's changes past its edge.
        before = z
        z = lay_on(z, window, crop, [{**op, "lay": FOOTPRINT} for op in coast_lassos],
                   crop.radius_km, sea_level=sea_level, gravity_ms2=cfg.gravity)
        moved = ((z > sea_level) != (before > sea_level)) & ~held
        land = np.where(moved, z > sea_level, land)
        coast_kind = np.where(moved, 0, coast_kind).astype(np.int8)
    if drawing is not None:
        # The author's map is the region's own: its coast and heights win
        # over the world's cells, and a coast form left inland goes.
        from .region_drawing import hold_tile
        z, land, moved = hold_tile(z, land, window, drawing, sea_level=sea_level,
                                   strokes=stroke_cut)
        held = held & land
        coast_kind = np.where(moved, 0, coast_kind).astype(np.int8)
        lap("drawing")
    return {"elevation": z, "land": land, "held": held,
            "coast_kind": coast_kind,
            "coast_forms": None if shaped is None else shaped.report,
            "coast_settled": settled}
