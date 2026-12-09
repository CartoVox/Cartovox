"""Region maps: any extent of a world, framed and refined in nested steps
(docs/region-worlds.md, phase R1).

A region is the continent engine (world/continents.py, continent_tiles.py,
continent_generation.py) given any extent, not only a continent's:

* **Extents.** A latitude/longitude rectangle (which may cross the date line
  or reach a pole), a centre with a width and height in km or miles, a
  polygon drawn on the World map, or a continent of the world (the
  continent's own frame: the continent is one preset of a region).
* **The frame.** A Lambert azimuthal equal-area plane centred on the middle
  of the smallest cap holding the extent (the centre given, for a centre
  and size), cut into 512-cell tiles with a 32-cell halo, exactly as a
  continent's (``frames.LAEAFrame``). Only tiles that touch the extent are
  listed.
* **Detail by target cell size.** Standard, High and Ultra put 2,000, 4,000
  and 16,000 cells across the region's longer side: a 50-mile (80 km)
  region at 40, 20 and 5 m, a 3,000 km continent at 1.5 km, 750 m and
  190 m (the plan's table).
* **Nested steps.** The way down from the world's cell to the target is cut
  into steps of at most 16 times (four halvings), each refined from the step
  above and conserving its every cell's mean. The first step reads the world
  (the continent tiles' own engine). Down to about :data:`PHYSICS_FLOOR_KM`
  a step is *simulated*: its climate is solved on its ground (phase C3) and
  its water routed there (phase C4). Finer steps are *procedural*: relief,
  erosion and coast forms generated from seeds, conserved to the cell
  above, with the step above's rivers and lakes carried down onto them;
  their climate is read on demand from the finest simulated step.
* **Every step's frame nests in the one above.** All steps share the
  plane's lattice (cell edges at whole multiples of the step's cell from the
  centre), and each step's frame reaches past the extent by a ring of cells
  the next step's tiles read, so a finer tile always has the coarser ground
  round it.

**Records.** ``regions/<id>/region.json`` holds the extent the author chose
and its frame; ``regions/<id>/<level>/`` holds what Generate builds
(world/region_generation.py). The id is a digest of the extent, so asking
for the same extent twice finds the same region.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import shutil
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

CACHE_DIR = "regions"
SPEC_NAME = "region.json"
SCHEMA_VERSION = 1
#: Names the framing rules below; a change to them is a new id.
ALGORITHM = "region-frame-1"

#: Cells across the region's longer side at each detail level.
DETAIL_LEVELS = {"standard": 2000, "high": 4000, "ultra": 16000}
LEVEL_ORDER = ("standard", "high", "ultra")

#: Climate and routing are solved down to about this cell size; finer
#: detail is procedural. A step whose cells are within a factor of the
#: square root of two of it is still simulated.
PHYSICS_FLOOR_KM = 1.0
#: A step refines at most this many halvings (16 times), the child maps' cap.
STEP_OCTAVES = 4
#: Cells of the step above each step's frame reaches past the next step's
#: frame: the next step's tiles grow their halos by two whole parent blocks
#: and read one more round them (world/continent_tiles.py MARGIN_BLOCKS).
RING_PARENT_CELLS = 4

KM_PER_MILE = 1.609344
MIN_SIDE_KM = 2.0
MAX_SIDE_KM = 8000.0
#: The extent's farthest point may lie this far from the frame's centre, in
#: degrees of arc: an equal-area cell 75 degrees out is stretched 1.26 times.
MAX_ARC_DEG = 75.0
#: Corners of a polygon an author may draw.
MAX_POINTS = 512
#: Samples along the outline, all edges together, for the frame and tiles.
OUTLINE_SAMPLES = 1024

#: Cost per cell, measured on the reference Mac (M5 Pro, 18 cores) with
#: every tile worker running (docs/scientific-evidence/regions-r1-2026-10-29):
#: seconds per solved cell of a tile, bytes on disk per stored cell and a
#: tile worker's peak memory, for each kind of step. The first step reads
#: the world and costs what a continent's Standard tiles do (terrain,
#: geology and climate; world/continents.py); a finer simulated step
#: inherits its geology and keeps all but its heights in half precision; a
#: procedural step keeps its ground alone, in about two bytes a cell.
#: The water (continent phase C4) adds: to the first step what it adds to a
#: continent (30% to the time, 25% to the disk); to a finer simulated step
#: its routing, about four fifths of its build again, and 14 bytes a cell;
#: to a procedural step the rivers and lakes it carries down, a fifth of the
#: time and a tenth of a byte a cell (an 80 km High region on the test
#: world: 14.2 s and 31.2 MB before, 17.6 s and 32.7 MB with the water).
#: The surface and life (phase R3, world/region_surface.py) add to each
#: simulated step about a third of its ground and water's time and 30 bytes
#: a cell (a 300-mile High region on a Quick world: 1.5 s and 9.2 MB on its
#: 966 m step, against 4.0 s and 16.1 MB; the first step as a continent's,
#: docs/scientific-evidence/regions-r3-2026-10-29). A procedural step's
#: surface is derived when read and adds nothing.
#: Measured again on 2026-11-25 on a 2,000 km disc at High (its first step's
#: 16 tiles on 16 workers, its 527 m procedural step's 60 tiles on 17): the
#: tiles had grown 2.6 times (the first step, with its water and surface)
#: and 6.3 times (a procedural step) dearer than the October figures, so the
#: Ultra disc's 852 procedural tiles were estimated at about a fifth of
#: their time (docs/scientific-evidence/region-estimate-2026-11-25). A finer
#: simulated step was not measured and takes the first step's growth.
SECONDS_PER_CELL = {"first": 1.31e-4, "simulated": 6.3e-5, "procedural": 4.5e-5}
#: After the tiles, the finest step's rivers are joined across its seams,
#: its reach graph is traced and the level is checked, each once over the
#: whole level in the build's own process: seconds per finest cell (1.7,
#: 0.95 and 2.4 s on that disc's 15 million cells).
FINISH_SECONDS_PER_CELL = 3.3e-7
DISK_BYTES_PER_CELL = {"first": 78.0, "simulated": 76.0, "procedural": 2.2}
PEAK_BYTES_PER_WORKER = {"first": 900 * 1024 ** 2, "simulated": 800 * 1024 ** 2}


#: A tile worker's memory is the world it reads, about what a continent's
#: smallest tile worker peaked at (404 MB, docs/scientific-evidence/
#: continent-c2-2026-10-29), and over that its tile's solved cells: a full
#: tile reaches its kind's peak above, a step of a few small tiles (a small
#: region's coarse steps) far less.
WORKER_BASE_BYTES = 400 * 1024 ** 2
#: The base above was measured on a Quick world (720 x 360 cells), and a
#: simulated step's worker holds the world's fields whole
#: (region_generation._read_world: 487 bytes a cell, and about as much again
#: in what it works out from them): a worker on a smaller world holds less,
#: this much less for each cell fewer. A Sketch disc 2,000 km across built
#: its first step's 16 full tiles on 14 workers at 0.65-0.83 GB each, 9.1 GB
#: for the whole build at its busiest, against 13.1 GB estimated before
#: (docs/scientific-evidence/disc-memory-2026-11-12). Larger worlds were not
#: measured and keep the Quick world's base.
QUICK_WORLD_CELLS = 720 * 360
WORLD_BYTES_PER_CELL = 950
#: A simulated step's workers do not all reach their peaks at once: when
#: that disc's build was at its busiest its workers held 84% of their own
#: peaks, and the 1,000 km region's 800 m step on a Quick world 92% (738 MB
#: of 800). A procedural worker's figure is already what it held then.
SIMULATED_TOGETHER_SHARE = 0.85
#: A procedural step's tile worker reads the step above, not the world: it
#: holds about 330 MB on its first tile, and the allocator keeps a little
#: more of each tile after, about 510 MB after sixty. Measured on the whole
#: process tree, every worker running (docs/scientific-evidence/
#: region-memory-2026-10-30).
PROCEDURAL_WORKER_BYTES = 330 * 1024 ** 2
PROCEDURAL_RETAINED_BYTES = 180 * 1024 ** 2
#: The build's own process: the world it read and the plan, and the tiles
#: of a step it builds itself when one worker is all the step needs. Its
#: finest step's reach graph, traced after the tiles, stays below it.
MAIN_BYTES = 800 * 1024 ** 2


def worker_peak(sf) -> int:
    """A tile worker's peak memory on step ``sf``, from its largest tile's
    solved cells (:data:`WORKER_BASE_BYTES`)."""
    from .continent_tiles import MARGIN_BLOCKS
    from .continents import HALO_CELLS, TILE_CELLS
    f = max(1, sf.factor)
    largest = 0
    for tile in sf.tiles:
        r0, r1, c0, c1 = tile["halo"]
        rows = -(-r1 // f) * f - (r0 // f) * f + 2 * MARGIN_BLOCKS * f
        cols = -(-c1 // f) * f - (c0 // f) * f + 2 * MARGIN_BLOCKS * f
        largest = max(largest, rows * cols)
    full = (TILE_CELLS + 2 * HALO_CELLS) ** 2
    top = PEAK_BYTES_PER_WORKER[cost_kind(sf)]
    base = WORKER_BASE_BYTES
    fewer = QUICK_WORLD_CELLS - world_cells(sf)
    return int(base + (top - base) * min(1.0, largest / full)
               - WORLD_BYTES_PER_CELL * max(0, fewer))


def world_cells(sf) -> int:
    """The cells of the world a step's chain starts from, from its cell and
    radius (2 x rows x rows); a Quick world's when unknown."""
    if sf.world_cell_km <= 0.0:
        return QUICK_WORLD_CELLS
    rows = int(round(math.pi * float(sf.frame.radius_km) / sf.world_cell_km))
    return 2 * rows * rows


def worker_bytes(sf, tiles_each: int = 1) -> int:
    """A tile worker's memory on step ``sf`` once it has built
    ``tiles_each`` of its tiles (a worker builds one tile after another)."""
    if sf.kind == "procedural" and sf.step > 0:
        return int(PROCEDURAL_WORKER_BYTES
                   + PROCEDURAL_RETAINED_BYTES * (1.0 - 1.0 / max(1, int(tiles_each))))
    return worker_peak(sf)


def step_workers(sf, tiles: int, room: Mapping[str, int]) -> tuple:
    """How many workers build ``tiles`` of step ``sf`` on this machine
    (``room``, :func:`machine_room`), and each one's memory: as many as
    the cores and the memory allow (continent_generation.tile_workers).
    Fewer workers each build more tiles and hold a little more, so the
    count is taken again until it holds."""
    from .continent_generation import tile_workers
    tiles = max(1, int(tiles))
    available = int(room.get("memory_available_bytes") or 0)
    total = int(room.get("memory_total_bytes") or 0)
    cpus = int(room.get("cpus") or 2)
    workers = tile_workers(tiles, worker_bytes(sf, 1), available, total, cpus)
    while True:
        each = worker_bytes(sf, -(-tiles // workers))
        fewer = tile_workers(tiles, each, available, total, cpus)
        if fewer >= workers:
            return workers, each
        workers = fewer


def cost_kind(sf) -> str:
    """Which cost a step's tiles have: ``first`` (from the world), or its kind."""
    return "first" if sf.step == 0 else sf.kind


#: Seconds to read the world and measure what the first step needs of it.
SECONDS_TO_READ_WORLD = 7.0
#: A step's erosion is scaled by a survey of at most this many tiles.
SURVEY_TILES = 8
#: What the survey costs per solved cell, against a build.
SURVEY_SHARE = 0.35
#: Leave 2 GiB free, or 5% of the estimated output for very large builds.
DISK_RESERVE_BYTES = 2 * 1024 ** 3
DISK_RESERVE_SHARE = 0.05
ESTIMATE_BASIS = ("Estimated from region tiles built on the reference Mac: time per solved "
                  "cell on one worker for each kind of step, shared over the tile workers "
                  "this machine's cores and memory let it run; disk per stored cell; memory for "
                  "the whole build at its busiest step: its own process and that step's tile "
                  "workers, each by its tile's cells and how many tiles it builds.")


class RegionError(ValueError):
    """An extent or a request this app cannot make a region of."""


# ---------------------------------------------------------------------------
# Extents
# ---------------------------------------------------------------------------

def _number(value, what: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise RegionError(f"The region's {what} must be a number") from None
    if not math.isfinite(number):
        raise RegionError(f"The region's {what} must be a number")
    return number


def _lon(value: float) -> float:
    return round((float(value) + 180.0) % 360.0 - 180.0, 6)


def clean_extent(extent: Any) -> Dict[str, Any]:
    """An author's extent, checked and written the one way it is kept.

    * ``{"kind": "rectangle", "west", "east", "south", "north"}`` in
      degrees; east may be less than west (the rectangle crosses the date
      line), and a rectangle all the way round must reach a pole;
    * ``{"kind": "centre", "lat", "lon", "width", "height", "unit"}``,
      width and height in ``km`` or ``mi``;
    * ``{"kind": "polygon", "points": [[lat, lon], ...]}``, as drawn on the
      World map (its edges straight in latitude and longitude);
    * ``{"kind": "continent", "number": n}``, a continent of the world.
    """
    if not isinstance(extent, Mapping):
        raise RegionError("Give the region's extent")
    kind = str(extent.get("kind") or "")
    if kind == "rectangle":
        south = _number(extent.get("south"), "south edge")
        north = _number(extent.get("north"), "north edge")
        if not -90.0 <= south < north <= 90.0:
            raise RegionError("The north edge must lie north of the south edge, within 90 degrees")
        west = _lon(_number(extent.get("west"), "west edge"))
        east = _lon(_number(extent.get("east"), "east edge"))
        if west == east and north < 90.0 and south > -90.0:
            raise RegionError("A region all the way round the world must reach a pole")
        out = {"kind": kind, "west": west, "east": east,
               "south": round(south, 6), "north": round(north, 6)}
        if extent.get("face") == "back" and west == east and south <= -90.0:
            # A two-sided disc's back (world/disc_faces.py): the cap round
            # the south pole, framed turned half round to line up with the
            # front through the disc.
            out["face"] = "back"
        return out
    if kind in ("centre", "center"):
        lat = _number(extent.get("lat"), "latitude")
        if not -90.0 <= lat <= 90.0:
            raise RegionError("The region's latitude must lie within 90 degrees")
        unit = str(extent.get("unit") or "km")
        if unit not in ("km", "mi"):
            raise RegionError("Give the region's size in km or mi")
        width = _number(extent.get("width"), "width")
        height = _number(extent.get("height", width), "height")
        if width <= 0 or height <= 0:
            raise RegionError("The region's width and height must be more than nothing")
        return {"kind": "centre", "lat": round(lat, 6), "lon": _lon(_number(extent.get("lon"),
                                                                          "longitude")),
                "width": round(width, 6), "height": round(height, 6), "unit": unit}
    if kind == "polygon":
        points = extent.get("points")
        if not isinstance(points, Sequence) or not 3 <= len(points) <= MAX_POINTS:
            raise RegionError(f"Draw the region with 3 to {MAX_POINTS} corners")
        out = []
        for point in points:
            if not isinstance(point, Sequence) or len(point) != 2:
                raise RegionError("Each corner of the region is a latitude and a longitude")
            lat = _number(point[0], "corner latitude")
            if not -90.0 <= lat <= 90.0:
                raise RegionError("Every corner must lie within 90 degrees of latitude")
            out.append([round(lat, 6), _lon(_number(point[1], "corner longitude"))])
        return {"kind": kind, "points": out}
    if kind == "continent":
        number = extent.get("number")
        if isinstance(number, bool) or not isinstance(number, (int, str)) \
                or not str(number).isdigit() or int(number) < 1:
            raise RegionError("A continent is named by its number")
        return {"kind": kind, "number": int(number)}
    raise RegionError("A region is a rectangle, a centre and size, a drawn shape or a continent")


def region_id(extent: Mapping[str, Any]) -> str:
    """The id of a region: a digest of its cleaned extent."""
    text = json.dumps(dict(extent), sort_keys=True, separators=(",", ":"))
    return "r" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def _unit_vectors(lat, lon):
    lat, lon = np.deg2rad(lat), np.deg2rad(lon)
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=-1)


def _lat_lon(vector) -> tuple:
    vector = vector / max(float(np.linalg.norm(vector)), 1e-12)
    return (float(np.rad2deg(np.arcsin(np.clip(vector[2], -1.0, 1.0)))),
            float(np.rad2deg(np.arctan2(vector[1], vector[0]))))


def _outline(extent: Mapping[str, Any]):
    """Latitude and longitude along the extent's outline (closed, not
    repeated), :data:`OUTLINE_SAMPLES` points in all."""
    kind = extent["kind"]
    if kind == "rectangle":
        west, east = extent["west"], extent["east"]
        south, north = extent["south"], extent["north"]
        span = (east - west) % 360.0 or 360.0
        if span >= 360.0:
            # A cap round a pole: the outline is its other edge.
            edge = south if north >= 90.0 else north
            lon = -180.0 + np.arange(OUTLINE_SAMPLES) * 360.0 / OUTLINE_SAMPLES
            return np.full(lon.shape, edge), lon
        n = OUTLINE_SAMPLES // 4
        t = np.arange(n) / n
        lat = np.concatenate([np.full(n, north), north + (south - north) * t,
                              np.full(n, south), south + (north - south) * t])
        lon = np.concatenate([west + span * t, np.full(n, west + span),
                              west + span * (1.0 - t), np.full(n, west)])
        return lat, (lon + 180.0) % 360.0 - 180.0
    points = np.asarray(extent["points"], dtype=float)
    count = len(points)
    per = max(2, OUTLINE_SAMPLES // count)
    t = np.arange(per) / per
    lats, lons = [], []
    for k in range(count):
        a, b = points[k], points[(k + 1) % count]
        # Each edge is straight on the World map, the shorter way round.
        dlon = (b[1] - a[1] + 180.0) % 360.0 - 180.0
        lats.append(a[0] + (b[0] - a[0]) * t)
        lons.append(a[1] + dlon * t)
    lon = np.concatenate(lons)
    return np.concatenate(lats), (lon + 180.0) % 360.0 - 180.0


def _point_in_polygon(x: np.ndarray, y: np.ndarray, polygon: np.ndarray) -> np.ndarray:
    """Even-odd test of points against a closed polygon (plane km)."""
    inside = np.zeros(np.shape(x), dtype=bool)
    px, py = polygon[:, 0], polygon[:, 1]
    qx, qy = np.roll(px, -1), np.roll(py, -1)
    for k in range(len(px)):
        if py[k] == qy[k]:
            continue
        crosses = (py[k] > y) != (qy[k] > y)
        at = px[k] + (y - py[k]) * (qx[k] - px[k]) / (qy[k] - py[k])
        inside ^= crosses & (x < at)
    return inside


class RegionShape:
    """An extent on its frame's plane: the centre, the outline in km and a
    test of which plane points lie inside it.

    ``boxes`` (a continent preset) are plane rectangles ``[x0, x1, y0, y1]``
    whose union is the region, within ``reach_km`` of the centre.
    """

    def __init__(self, lat0: float, lon0: float, radius_km: float, outline_km: np.ndarray,
                 outline_latlon: Optional[np.ndarray] = None,
                 boxes: Optional[Sequence[Sequence[float]]] = None,
                 reach_km: Optional[float] = None):
        self.lat0 = round(float(lat0), 6)
        self.lon0 = round(float(lon0), 6)
        self.radius_km = float(radius_km)
        self.outline_km = np.asarray(outline_km, dtype=float)
        self.outline_latlon = outline_latlon
        self.boxes = None if boxes is None else np.asarray(boxes, dtype=float)
        self.reach_km = reach_km

    @property
    def bounds_km(self) -> tuple:
        x, y = self.outline_km[:, 0], self.outline_km[:, 1]
        return float(x.min()), float(x.max()), float(y.min()), float(y.max())

    @property
    def side_km(self) -> float:
        x0, x1, y0, y1 = self.bounds_km
        return max(x1 - x0, y1 - y0)

    def contains(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        if self.boxes is not None:
            inside = np.zeros(np.broadcast(x, y).shape, dtype=bool)
            for x0, x1, y0, y1 in self.boxes:
                inside |= (x >= x0) & (x < x1) & (y > y0) & (y <= y1)
            if self.reach_km is not None:
                inside &= np.hypot(x, y) <= self.reach_km
            return inside
        return _point_in_polygon(x, y, self.outline_km)


def _probe(lat0, lon0, radius_km):
    from .frames import LAEAFrame
    return LAEAFrame(lat0, lon0, 1.0, 1, 1, float(radius_km))


def region_shape(extent: Mapping[str, Any], radius_km: float,
                 continent: Optional[Callable[[int], Any]] = None) -> RegionShape:
    """The extent on its frame's plane. ``continent(number)`` gives a
    continent's Standard frame (world/continents.py) for a continent preset."""
    radius_km = float(radius_km)
    kind = extent["kind"]
    from .planar_grid import current_sheet
    if current_sheet() is not None and kind != "continent":
        # A flat world's sheet is the plane (world/flat_closer.py).
        from .flat_closer import sheet_shape
        shape = sheet_shape(extent, current_sheet(), radius_km)
        _check_size(shape)
        return shape
    if kind == "continent":
        if continent is None:
            raise RegionError("Continents are read from a saved world")
        cf = continent(int(extent["number"]))
        f = cf.frame
        x0, y1 = f.x_min_km, f.y_max_km
        x1, y0 = x0 + f.w * f.cell_km, y1 - f.h * f.cell_km
        outline = np.array([[x0, y1], [x1, y1], [x1, y0], [x0, y0]])
        boxes = []
        for tile in cf.tiles:
            r0, r1, c0, c1 = tile["core"]
            boxes.append([x0 + c0 * f.cell_km, x0 + c1 * f.cell_km,
                          y1 - r1 * f.cell_km, y1 - r0 * f.cell_km])
        return RegionShape(f.lat0, f.lon0, radius_km, outline, boxes=boxes,
                           reach_km=float(cf.reach_km))
    if kind == "centre":
        scale = KM_PER_MILE if extent["unit"] == "mi" else 1.0
        half_w = extent["width"] * scale / 2.0
        half_h = extent["height"] * scale / 2.0
        outline = np.array([[-half_w, half_h], [half_w, half_h], [half_w, -half_h],
                            [-half_w, -half_h]])
        shape = RegionShape(extent["lat"], extent["lon"], radius_km, outline)
    else:
        lat, lon = _outline(extent)
        points = _unit_vectors(lat, lon)
        if kind == "rectangle" and ((extent["east"] - extent["west"]) % 360.0 or 360.0) >= 360.0:
            # A cap round a pole is centred on the pole; a disc's back turned
            # half round (world/disc_faces.py).
            lat0, lon0 = (90.0 if extent["north"] >= 90.0 else -90.0), 0.0
            if extent.get("face") == "back":
                lon0 = 180.0
        else:
            if kind == "rectangle":
                span = (extent["east"] - extent["west"]) % 360.0
                start = _unit_vectors(np.array((extent["south"] + extent["north"]) / 2.0),
                                      np.array(extent["west"] + span / 2.0))
            else:
                start = _unit_vectors(*np.asarray(extent["points"], dtype=float).T).sum(axis=0)
            lat0, lon0 = _lat_lon(_smallest_cap(points, start))
        x, y = _probe(lat0, lon0, radius_km).forward_km(lat, lon)
        if not (np.isfinite(x).all() and np.isfinite(y).all()):
            raise RegionError("The region reaches too far round the world to be framed")
        shape = RegionShape(lat0, lon0, radius_km, np.stack([x, y], axis=1),
                            outline_latlon=np.stack([lat, lon], axis=1))
    _check_size(shape)
    return shape


def _smallest_cap(points: np.ndarray, start: np.ndarray) -> np.ndarray:
    """The middle of the smallest cap of the sphere holding ``points``, by
    Badoiu and Clarkson's steps from ``start`` (as continents.frame_centre)."""
    from .continents import CAP_STEPS
    centre = np.asarray(start, dtype=float)
    centre = centre / max(float(np.linalg.norm(centre)), 1e-12)
    for step in range(CAP_STEPS):
        farthest = points[int(np.argmin(points @ centre))]
        centre = centre + (farthest - centre) / (step + 2)
        centre /= max(float(np.linalg.norm(centre)), 1e-12)
    return centre


def _check_size(shape: RegionShape) -> None:
    side = shape.side_km
    if side < MIN_SIDE_KM:
        raise RegionError(f"A region must be at least {MIN_SIDE_KM:g} km across")
    if side > MAX_SIDE_KM:
        raise RegionError(f"A region may be at most {MAX_SIDE_KM:,.0f} km across; "
                          "a larger one is a whole-world map")
    if getattr(shape, "sheet", None) is not None:
        # A flat world's map reaches no farther than its sheet.
        return
    # The plane distance of a point at MAX_ARC_DEG from the centre.
    reach = 2.0 * shape.radius_km * math.sin(math.radians(MAX_ARC_DEG) / 2.0)
    if float(np.hypot(shape.outline_km[:, 0], shape.outline_km[:, 1]).max()) > reach:
        raise RegionError("The region reaches too far round the world for one equal-area map")


# ---------------------------------------------------------------------------
# Detail levels and nested steps
# ---------------------------------------------------------------------------

def _split(octaves: int) -> List[int]:
    """``octaves`` halvings cut into as few steps of at most
    :data:`STEP_OCTAVES` as will do, the larger first."""
    if octaves <= 0:
        return []
    count = -(-octaves // STEP_OCTAVES)
    base, extra = divmod(octaves, count)
    return [base + 1 if k < extra else base for k in range(count)]


def level_chain(world_cell_km: float, side_km: float, level: str) -> List[Dict[str, Any]]:
    """The steps from the world's cell to a detail level's target cell.

    The target is the region's longer side over the level's cells across.
    The halvings from the world's cell to it (the power of two nearest their
    ratio) are cut into simulated steps, down to about
    :data:`PHYSICS_FLOOR_KM`, then procedural ones, each at most
    :data:`STEP_OCTAVES` halvings. Each step gives its cell, how many times
    finer than the step above it is (``factor``; the first step's is against
    the world's cell, as a continent's), and its kind.
    """
    if level not in DETAIL_LEVELS:
        raise RegionError(f"Unknown detail level {level!r}: choose standard, high or ultra")
    target = float(side_km) / DETAIL_LEVELS[level]
    ratio = float(world_cell_km) / target
    octaves = max(0, int(round(math.log2(ratio)))) if ratio > 1.0 else 0
    cells = [target * 2.0 ** (octaves - j) for j in range(octaves + 1)]
    simulated = sum(1 for j in range(1, octaves + 1)
                    if cells[j] >= PHYSICS_FLOOR_KM / math.sqrt(2.0) - 1e-9)
    # The first step reads the world and always runs the physics.
    simulated = max(simulated, min(octaves, 1))
    plan = [("simulated", o) for o in _split(simulated)]
    plan += [("procedural", o) for o in _split(octaves - simulated)]
    if not plan:
        plan = [("simulated", 0)]
    steps = []
    done = 0
    for index, (kind, step_octaves) in enumerate(plan):
        done += step_octaves
        steps.append({"step": index, "kind": kind, "factor": 2 ** step_octaves,
                      "cell_km": cells[done] if octaves else target,
                      "world_cell_km": float(world_cell_km),
                      # Each cell, in the level's finest cells.
                      "units": 2 ** (octaves - done)})
    return steps


class StepFrame:
    """One nested step of a region at a detail level: its ``LAEAFrame``, the
    tiles that touch the region, and how it nests (``factor`` cells in each
    cell of the step above; for the first step, against the world's cell).

    ``x_units``/``y_units`` are the frame's west and north edges and
    ``units`` its cell, all in the level's finest cells, so every offset
    between steps is a whole number.
    """

    def __init__(self, step: Mapping[str, Any], frame, tiles: List[Dict[str, Any]],
                 grid_tiles: tuple, reach_km: float, x_units: int, y_units: int,
                 tile_cells: tuple = ()):
        self.step = int(step["step"])
        self.kind = str(step["kind"])
        self.factor = int(step["factor"])
        self.units = int(step["units"])
        self.frame = frame
        #: The tiles a build takes: every tile listed, or under a window
        #: only those it needs (:func:`under_window`).
        self.tiles = tiles
        #: Every tile that touches the region: what the step is framed by.
        self.listed = tiles
        self.grid_tiles = grid_tiles
        self.reach_km = float(reach_km)
        self.x_units = int(x_units)
        self.y_units = int(y_units)
        self.level = f"step-{self.step}"
        #: A tile's rows and columns (:func:`tile_sides`).
        self.tile_cells = tuple(int(v) for v in tile_cells)
        #: The world's cell this level's chain starts from (0 when unknown):
        #: a simulated step's tile workers each hold the world's fields.
        self.world_cell_km = float(step.get("world_cell_km") or 0.0)

    @property
    def cells(self) -> int:
        return _core_cells(self.tiles)

    def describe(self) -> Dict[str, Any]:
        """The step as framed: the same whichever of its tiles a build
        takes, so a build under a window keeps what the others built."""
        f = self.frame
        return {"step": self.step, "kind": self.kind, "factor": self.factor,
                "cell_km": round(f.cell_km, 9), "width": f.w, "height": f.h,
                "x_min_km": round(f.x_min_km, 6), "y_max_km": round(f.y_max_km, 6),
                "x_units": self.x_units, "y_units": self.y_units, "units": self.units,
                "tile_grid": list(self.grid_tiles), "tile_cells": list(self.tile_cells),
                "tile_count": len(self.listed),
                "cells": _core_cells(self.listed)}


def _core_cells(tiles: Sequence[Mapping[str, Any]]) -> int:
    return int(sum((t["core"][1] - t["core"][0]) * (t["core"][3] - t["core"][2])
                   for t in tiles))


def tile_sides(frame, tile_cells: int, factor: int) -> tuple:
    """A step's tiles' rows and columns: as few tiles a side as hold
    ``tile_cells`` each, near-equal, each a whole number of the step above's
    cells (``factor``) where that fits. A frame a little over one tile wide
    was one full tile and a sliver beside it, and an edit near its corner
    built most of the step again."""
    def side(cells):
        count = -(-int(cells) // int(tile_cells))
        size = -(-int(cells) // count)
        whole = -(-size // int(factor)) * int(factor)
        return whole if whole <= tile_cells else size
    return side(frame.h), side(frame.w)


def _listed_tiles(shape: RegionShape, frame, ring_km: float, sides: tuple) -> tuple:
    """The tiles of ``frame`` within ``ring_km`` of the region, read on a
    lattice over the frame (eight samples a tile side, or sixteen across the
    region if that is finer, never finer than a cell), and every tile the
    region's outline passes through; ``sides``, a tile's rows and columns
    (:func:`tile_sides`)."""
    import cv2
    rows_a_tile, cols_a_tile = sides
    nx = -(-frame.w // cols_a_tile)
    ny = -(-frame.h // rows_a_tile)
    tile_x_km = cols_a_tile * frame.cell_km
    tile_y_km = rows_a_tile * frame.cell_km
    spacing = max(frame.cell_km, min(min(tile_x_km, tile_y_km) / 8.0, shape.side_km / 16.0))
    width_km, height_km = frame.w * frame.cell_km, frame.h * frame.cell_km
    xs = frame.x_min_km + (np.arange(math.ceil(width_km / spacing)) + 0.5) * spacing
    ys = frame.y_max_km - (np.arange(math.ceil(height_km / spacing)) + 0.5) * spacing
    xs = np.minimum(xs, frame.x_min_km + width_km - 1e-9)
    ys = np.maximum(ys, frame.y_max_km - height_km + 1e-9)
    x, y = np.meshgrid(xs, ys)
    inside = shape.contains(x, y)
    if inside.all() or not inside.any():
        near = inside
    else:
        distance = cv2.distanceTransform((~inside).astype(np.uint8), cv2.DIST_L2,
                                         cv2.DIST_MASK_PRECISE) * spacing
        near = inside | (distance <= ring_km + spacing)
    wanted = np.zeros((ny, nx), dtype=bool)
    px = np.r_[x[near], shape.outline_km[:, 0]]
    py = np.r_[y[near], shape.outline_km[:, 1]]
    tx = np.floor((px - frame.x_min_km) / tile_x_km).astype(np.int64)
    ty = np.floor((frame.y_max_km - py) / tile_y_km).astype(np.int64)
    keep = (tx >= 0) & (tx < nx) & (ty >= 0) & (ty < ny)
    wanted[ty[keep], tx[keep]] = True
    from .continents import HALO_CELLS
    tiles = []
    for ty, tx in zip(*np.nonzero(wanted)):
        r0, c0 = int(ty) * rows_a_tile, int(tx) * cols_a_tile
        r1, c1 = min(r0 + rows_a_tile, frame.h), min(c0 + cols_a_tile, frame.w)
        tiles.append({"id": f"{int(ty)}-{int(tx)}", "row": int(ty), "col": int(tx),
                      "core": [r0, r1, c0, c1],
                      "halo": [max(r0 - HALO_CELLS, 0), min(r1 + HALO_CELLS, frame.h),
                               max(c0 - HALO_CELLS, 0), min(c1 + HALO_CELLS, frame.w)]})
    return tiles, (ny, nx)


def frame_steps(shape: RegionShape, chain: Sequence[Mapping[str, Any]]) -> List[StepFrame]:
    """Every step of a level framed: the extent snapped outward to whole
    cells of the first step, and each step's ring past it (see the module's
    docstring), on the shared plane."""
    from .continents import TILE_CELLS
    from .frames import LAEAFrame
    unit_km = chain[-1]["cell_km"] / chain[-1]["units"]
    top = int(chain[0]["units"])
    x0, x1, y0, y1 = shape.bounds_km
    # The extent in finest cells, on the first step's lattice.
    ex0 = math.floor(x0 / unit_km / top - 1e-9) * top
    ex1 = math.ceil(x1 / unit_km / top + 1e-9) * top
    ey0 = math.floor(y0 / unit_km / top - 1e-9) * top
    ey1 = math.ceil(y1 / unit_km / top + 1e-9) * top
    rings = [0] * len(chain)
    for k in range(len(chain) - 2, -1, -1):
        need = rings[k + 1] + RING_PARENT_CELLS * int(chain[k]["units"])
        lattice = int(chain[k - 1]["units"]) if k else int(chain[k]["units"])
        rings[k] = -(-need // lattice) * lattice
    out = []
    for k, step in enumerate(chain):
        units = int(step["units"])
        xu, yu = ex0 - rings[k], ey1 + rings[k]
        width = (ex1 - ex0 + 2 * rings[k]) // units
        height = (ey1 - ey0 + 2 * rings[k]) // units
        frame = LAEAFrame(shape.lat0, shape.lon0, units * unit_km, width, height,
                          shape.radius_km, x_min_km=xu * unit_km, y_max_km=yu * unit_km)
        corners = np.array([[frame.x_min_km, frame.y_max_km],
                            [frame.x_min_km + width * frame.cell_km, frame.y_max_km],
                            [frame.x_min_km, frame.y_max_km - height * frame.cell_km],
                            [frame.x_min_km + width * frame.cell_km,
                             frame.y_max_km - height * frame.cell_km]])
        reach = float(np.hypot(corners[:, 0], corners[:, 1]).max()) + 2.0 * frame.cell_km
        if shape.reach_km is not None:
            reach = min(reach, float(shape.reach_km) + rings[k] * unit_km)
        reach = min(reach, 2.0 * shape.radius_km * 0.999)
        sides = tile_sides(frame, TILE_CELLS, int(step["factor"]))
        tiles, grid_tiles = _listed_tiles(shape, frame, rings[k] * unit_km, sides)
        out.append(StepFrame(step, frame, tiles, grid_tiles, reach, xu, yu, sides))
    return out


# ---------------------------------------------------------------------------
# The estimate and the refusal
# ---------------------------------------------------------------------------

def solved_cells(sf: StepFrame) -> int:
    """Cells a step's tiles solve: each halo grown to whole parent blocks
    and the tile margin (world/continent_tiles.py)."""
    from .continent_tiles import MARGIN_BLOCKS
    f = max(1, sf.factor)
    total = 0
    for tile in sf.tiles:
        r0, r1, c0, c1 = tile["halo"]
        rows = -(-r1 // f) * f - (r0 // f) * f + 2 * MARGIN_BLOCKS * f
        cols = -(-c1 // f) * f - (c0 // f) * f + 2 * MARGIN_BLOCKS * f
        total += rows * cols
    return int(total)


def machine_room(world_dir: Optional[str] = None) -> Dict[str, int]:
    """What this machine has to spare: free disk under the world, memory
    available now (with what the app's read caches hold, which the build
    clears before it starts: world/read_caches.py), cores."""
    from .read_caches import room_for_work
    try:
        usage = shutil.disk_usage(world_dir or os.getcwd())
        free, total = int(usage.free), int(usage.total)
    except OSError:
        # Unknown: nothing is refused for disk.
        free = total = 0
    from .performance import usable_cpus
    available, memory = room_for_work()
    return {"disk_free_bytes": free, "disk_total_bytes": total,
            "memory_available_bytes": int(available), "memory_total_bytes": int(memory),
            "cpus": int(usable_cpus())}


def estimate(steps: Sequence[StepFrame], room: Mapping[str, int]) -> Dict[str, Any]:
    """Time, disk and memory of building a level's steps on this machine
    (``room``), and whether it fits (``fits``, else ``refusal``). The
    memory is the whole build at its busiest step: its own process and
    the tile workers that step runs (:func:`step_workers`). When memory,
    not the cores, sets how many workers run, ``memory_limited`` says so,
    ``limited_workers`` is the fewest a step so held back runs and
    ``seconds_unlimited`` is the time with a worker on every core."""
    from .generation_performance import RESERVE_BYTES
    rows = []
    seconds = SECONDS_TO_READ_WORLD
    unlimited = SECONDS_TO_READ_WORLD
    one_worker = SECONDS_TO_READ_WORLD
    disk = 0
    peak = 0
    busiest = MAIN_BYTES
    workers_used = 1
    limited = None
    cores = max(1, int(room.get("cpus") or 2) - 1)

    def took(tiles, workers, survey, work, surveyed):
        return math.ceil(surveyed / workers) * survey / max(surveyed, 1) \
            + math.ceil(tiles / workers) * work / tiles

    for sf in steps:
        solved = solved_cells(sf)
        tiles = max(1, len(sf.tiles))
        per_cell = SECONDS_PER_CELL[cost_kind(sf)]
        surveyed = min(tiles, SURVEY_TILES)
        survey = solved / tiles * surveyed * per_cell * SURVEY_SHARE
        work = solved * per_cell
        workers, each = step_workers(sf, tiles, room)
        wanted = min(tiles, cores)
        if workers < wanted:
            limited = workers if limited is None else min(limited, workers)
        workers_used = max(workers_used, workers)
        # One worker is the build's own process: the step's tiles are built
        # in it, one after another.
        together = each if sf.kind == "procedural" and sf.step > 0 \
            else int(each * SIMULATED_TOGETHER_SHARE)
        busiest = max(busiest, max(MAIN_BYTES, each) if workers <= 1
                      else MAIN_BYTES + workers * together)
        step_seconds = took(tiles, workers, survey, work, surveyed)
        seconds += step_seconds
        unlimited += took(tiles, wanted, survey, work, surveyed)
        one_worker += work + survey
        stored = int(sf.cells * DISK_BYTES_PER_CELL[cost_kind(sf)])
        disk += stored
        peak = max(peak, worker_bytes(sf, 1))
        rows.append({"step": sf.step, "kind": sf.kind, "cell_km": round(sf.frame.cell_km, 6),
                     "tiles": len(sf.tiles), "cells": sf.cells, "solved_cells": solved,
                     "workers": workers, "seconds": round(step_seconds, 1), "disk_bytes": stored,
                     "peak_bytes_per_worker": each})
    free = int(room.get("disk_free_bytes") or 0)
    reserve = max(DISK_RESERVE_BYTES, int(DISK_RESERVE_SHARE * disk))
    disk_measured = free > 0 or int(room.get("disk_total_bytes") or 0) > 0
    available = int(room.get("memory_available_bytes") or 0)
    refusal = None
    if disk_measured and disk + reserve > free:
        refusal = {"reason": "disk", "needed_bytes": int(disk + reserve), "free_bytes": free,
                   "message": (f"This level needs about {_gb(disk)} on disk, and "
                               f"{_gb(free)} is free with {_gb(reserve)} to keep spare. "
                               "Choose a lower level or a smaller region, or free some space.")}
    elif available and peak + RESERVE_BYTES > available:
        refusal = {"reason": "memory", "needed_bytes": int(peak + RESERVE_BYTES),
                   "free_bytes": available,
                   "message": (f"One tile worker needs about {_gb(peak)} of memory and "
                               f"{_gb(available)} is free now. Close other apps and try again.")}
    finest = steps[-1]
    finish = finest.cells * FINISH_SECONDS_PER_CELL
    seconds += finish
    unlimited += finish
    one_worker += finish
    from .job_costs import cost
    from .ui_text import Text

    forecast = cost(busiest, seconds,
                    room=(available, int(room.get("memory_total_bytes") or 0)),
                    reserve=max(0, peak + RESERVE_BYTES - busiest),
                    fallback=Text("Choose a lower detail level or a smaller region, or free some memory."))
    if refusal is None and forecast["fits"] is False:
        refusal = {"reason": "memory", "needed_bytes": max(busiest, peak + RESERVE_BYTES),
                   "free_bytes": available, "message": forecast["error"]}
    return {"cells": finest.cells, "width": finest.frame.w, "height": finest.frame.h,
            "cell_km": round(finest.frame.cell_km, 6), "steps": rows,
            "workers": workers_used, "seconds": round(seconds, 1),
            "finish_seconds": round(finish, 1),
            "seconds_unlimited": round(unlimited, 1), "memory_limited": limited is not None,
            "limited_workers": limited,
            "seconds_one_worker": round(one_worker, 1), "disk_bytes": int(disk),
            "peak_bytes_per_worker": int(peak), "peak_bytes": int(busiest),
            "fits": refusal is None and forecast["fits"] is not False,
            "refusal": refusal, "estimated": True, "cost": forecast}


#: The build's memory, measured again on 2026-11-25 against these figures:
#: a 2,000 km disc at Standard on its Sketch globe, 16 tile workers on the
#: reference Mac, held 9.85 GB as the whole process tree at its busiest
#: (8.7 GB as the build window said it; its tiles' workers 0.47-0.79 GB
#: each) against 11.2 GB (10.4 GiB) estimated, 13% over. The app's own
#: process alone held 1.26 GB once the workers had gone, which is the
#: figure a system monitor shows for it and not the build's.
#: A finer level is never said to need less memory than a coarser one of the
#: same extent: its busiest step is a different tiling (a 3,000 km disc's
#: High has four first-step tiles where its Standard has sixteen, then
#: sixty finer ones), and the gap the figures showed (9.6 against 10.4 GB)
#: is inside the model's error, not a saving to plan for.


def level_estimates(steps_by_level: Mapping[str, Sequence[StepFrame]],
                    room: Mapping[str, int]) -> Dict[str, Dict[str, Any]]:
    """:func:`estimate` for each level in :data:`LEVEL_ORDER`, its memory at
    least the coarser levels' (``peak_bytes``)."""
    out: Dict[str, Dict[str, Any]] = {}
    floor = 0
    for level in LEVEL_ORDER:
        if level not in steps_by_level:
            continue
        found = estimate(steps_by_level[level], room)
        floor = max(floor, int(found["peak_bytes"]))
        found["peak_bytes"] = floor
        out[level] = found
    return out


def _gb(value: float) -> str:
    gb = float(value) / 1024 ** 3
    return f"{gb:.1f} GB" if gb >= 0.95 else f"{float(value) / 1024 ** 2:.0f} MB"


# ---------------------------------------------------------------------------
# A saved world's regions
# ---------------------------------------------------------------------------

def regions_dir(world_dir: str) -> str:
    return os.path.join(world_dir, CACHE_DIR)


def region_dir(world_dir: str, rid: str) -> str:
    return os.path.join(world_dir, CACHE_DIR, _valid_id(rid))


def spec_path(world_dir: str, rid: str) -> str:
    return os.path.join(region_dir(world_dir, rid), SPEC_NAME)


def _valid_id(rid: str) -> str:
    rid = str(rid or "")
    if not (len(rid) == 11 and rid[0] == "r" and all(c in "0123456789abcdef" for c in rid[1:])):
        raise KeyError(f"This world has no region {rid!r}")
    return rid


def world_grid(world_dir: str):
    from .field_source import WorldFieldSource
    return WorldFieldSource(world_dir).frame.grid


def _continent_frame(world_dir: str):
    def read(number: int):
        from .continents import _find, analyse
        return _find(analyse(world_dir), number)["frames"]["standard"]
    return read


def shape_of(world_dir: str, extent: Mapping[str, Any], grid=None) -> RegionShape:
    grid = world_grid(world_dir) if grid is None else grid
    return region_shape(extent, float(grid.radius_km), _continent_frame(world_dir))


def world_cell_km(grid) -> float:
    return math.pi * float(grid.radius_km) / grid.h


def plan_level(world_dir: str, spec: Mapping[str, Any], level: str, grid=None,
               window: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """A level of a region framed: its chain of steps and their frames.
    Under ``window`` (``[x0, x1, y0, y1]`` km on the region's plane) each
    step takes only the tiles the finest step's tiles there need
    (:func:`under_window`)."""
    grid = world_grid(world_dir) if grid is None else grid
    shape = shape_of(world_dir, spec["extent"], grid)
    chain = level_chain(world_cell_km(grid), shape.side_km, level)
    steps = frame_steps(shape, chain)
    if window is not None:
        steps = under_window(steps, tiles_under(steps[-1], window))
    return {"level": level, "shape": shape, "chain": chain, "steps": steps, "grid": grid}


# ---------------------------------------------------------------------------
# A level built only where the author looks
# ---------------------------------------------------------------------------

def cells_to_km(sf: StepFrame, window: Sequence[float]) -> tuple:
    """Rows and columns ``[r0, r1, c0, c1]`` of a step's frame as
    ``(x0, x1, y0, y1)`` km on the plane."""
    f = sf.frame
    r0, r1, c0, c1 = (float(v) for v in window)
    return (f.x_min_km + c0 * f.cell_km, f.x_min_km + c1 * f.cell_km,
            f.y_max_km - r1 * f.cell_km, f.y_max_km - r0 * f.cell_km)


def tiles_under(sf: StepFrame, window_km: Sequence[float]) -> List[str]:
    """The listed tiles of ``sf`` whose cores meet ``window_km``
    (``[x0, x1, y0, y1]`` on the plane), nearest its middle first."""
    f = sf.frame
    x0, x1, y0, y1 = (float(v) for v in window_km)
    c0, c1 = (x0 - f.x_min_km) / f.cell_km, (x1 - f.x_min_km) / f.cell_km
    r0, r1 = (f.y_max_km - y1) / f.cell_km, (f.y_max_km - y0) / f.cell_km
    middle = (0.5 * (r0 + r1), 0.5 * (c0 + c1))
    found = []
    for tile in sf.listed:
        t0, t1, s0, s1 = tile["core"]
        if t0 < r1 and t1 > r0 and s0 < c1 and s1 > c0:
            distance = math.hypot(0.5 * (t0 + t1) - middle[0], 0.5 * (s0 + s1) - middle[1])
            found.append((distance, tile["id"]))
    return [tile_id for _distance, tile_id in sorted(found)]


def parents_needed(sf: StepFrame, above: StepFrame, tile_ids: Iterable[str]) -> List[str]:
    """The tiles of the step above that the tiles ``tile_ids`` of ``sf``
    read, as their tasks find them (region_generation._nested_tasks): those
    whose windows meet their windows' parent blocks and the ring of the
    step above's water round them."""
    from .region_steps import WATER_MARGIN_BLOCKS, window_bounds
    by_id = {tile["id"]: tile for tile in sf.listed}
    f = sf.factor
    ring = WATER_MARGIN_BLOCKS
    off_r = (above.y_units - sf.y_units) // above.units
    off_c = (sf.x_units - above.x_units) // above.units
    need = set()
    for tile_id in tile_ids:
        b = window_bounds(by_id[tile_id], f)
        box = (off_r + b[0] // f - ring, off_r + b[1] // f + ring,
               off_c + b[2] // f - ring, off_c + b[3] // f + ring)
        for parent in above.listed:
            p = window_bounds(parent, above.factor)
            if p[0] < box[1] and p[1] > box[0] and p[2] < box[3] and p[3] > box[2]:
                need.add(parent["id"])
    return [tile["id"] for tile in above.listed if tile["id"] in need]


def under_window(steps: Sequence[StepFrame], finest_ids: Iterable[str]) -> List[StepFrame]:
    """The steps with only the tiles a build of the finest step's tiles
    ``finest_ids`` needs: those, and step by step up the tiles each reads.
    Every step keeps its whole listing (``listed``)."""
    out = [copy.copy(sf) for sf in steps]
    ids = set(finest_ids)
    for k in range(len(out) - 1, -1, -1):
        sf = out[k]
        sf.tiles = [tile for tile in sf.listed if tile["id"] in ids]
        if k:
            ids = set(parents_needed(sf, out[k - 1], ids))
    return out


def build_spec(world_dir: str, extent: Any, name: Optional[str] = None,
               drawing: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """A region's record as the author's extent frames it. A region built
    from the author's own map (world/region_drawing.py) names its drawing:
    the same extent with another drawing is another region."""
    from .continents import generation_digest
    extent = clean_extent(extent)
    grid = world_grid(world_dir)
    shape = shape_of(world_dir, extent, grid)
    rid = region_id(extent if drawing is None else {**extent, "drawing": drawing["digest"]})
    x0, x1, y0, y1 = shape.bounds_km
    step = max(1, len(shape.outline_km) // 256)
    frame = {"projection": "lambert_azimuthal_equal_area", "lat0": shape.lat0,
             "lon0": shape.lon0, "radius_km": shape.radius_km,
             "bounds_km": [round(v, 6) for v in (x0, x1, y0, y1)],
             "side_km": round(shape.side_km, 6),
             "outline_km": [[round(float(x), 3), round(float(y), 3)]
                            for x, y in shape.outline_km[::step]]}
    if getattr(shape, "sheet", None) is not None:
        # A flat world's sheet is the plane: no projection (world/flat_closer.py).
        from .flat_closer import sheet_record
        frame["projection"] = "flat_sheet"
        frame["sheet"] = sheet_record(shape.sheet)
    if shape.outline_latlon is not None:
        frame["outline_latlon"] = [[round(float(a), 5), round(float(b), 5)]
                                   for a, b in shape.outline_latlon[::step]]
    clean_name = str(name or "").strip()[:120] or None
    spec = {"schema_version": SCHEMA_VERSION, "algorithm": ALGORITHM, "id": rid,
            "name": clean_name, "extent": extent, "frame": frame,
            "world": {"generation_digest": generation_digest(world_dir),
                      "cell_km": round(world_cell_km(grid), 6)}}
    if drawing is not None:
        if extent["kind"] != "centre":
            raise RegionError("A drawn region is placed by its centre and size")
        from .region_drawing import META
        spec["drawing"] = {k: drawing[k] for k in META
                           if k in drawing and k not in ("rivers", "cities")}
        spec["drawing"]["towns"] = len(drawing.get("cities") or [])
        spec["drawing"]["rivers"] = len(drawing.get("rivers") or [])
    return spec


def read_spec(world_dir: str, rid: str) -> Dict[str, Any]:
    from .manifest import read_json
    spec = read_json(spec_path(world_dir, rid), None)
    if not isinstance(spec, Mapping):
        raise KeyError(f"This world has no region {rid!r}")
    return dict(spec)


def _finer_detail(world_dir: str, spec: Mapping[str, Any]) -> Dict[str, Any]:
    """What the region's High and Ultra built where the author looked take,
    and the disk budget they may use (world/region_generation.py)."""
    from .continent_detail import BUDGET_CHOICES_MB
    from .region_generation import budget_bytes, finer_disk_bytes
    return {"disk_bytes": finer_disk_bytes(world_dir, spec["id"]),
            "budget_bytes": budget_bytes(world_dir, spec["id"]),
            "budget_choices_mb": list(BUDGET_CHOICES_MB)}


def _levels(world_dir: str, spec: Mapping[str, Any], room) -> Dict[str, Any]:
    from .region_generation import level_status
    grid = world_grid(world_dir)
    plans = {level: plan_level(world_dir, spec, level, grid) for level in LEVEL_ORDER}
    estimates = level_estimates({level: plan["steps"] for level, plan in plans.items()}, room)
    out = {}
    for level, plan in plans.items():
        status = level_status(world_dir, spec, level, plan)
        out[level] = {"steps": [sf.describe() for sf in plan["steps"]],
                      "estimate": estimates[level], **status}
    return out


def create_region(world_dir: str, extent: Any, name: Optional[str] = None, *,
                  dry_run: bool = False, room: Optional[Mapping[str, int]] = None,
                  drawing: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Frame an extent as a region and keep it (unless ``dry_run``): its
    record with every level's steps and estimate. ``created`` says whether
    it is new. ``drawing`` is the author's own map of it, kept beside it."""
    from .manifest import atomic_write_json, read_json
    spec = build_spec(world_dir, extent, name, drawing)
    path = spec_path(world_dir, spec["id"])
    stored = read_json(path, None)
    created = not isinstance(stored, Mapping)
    if isinstance(stored, Mapping):
        # The same extent again: a new name is kept, the rest is the same.
        spec = {**spec, "name": spec["name"] or stored.get("name")}
    if not dry_run and drawing is not None:
        from .region_drawing import region_path, save
        save(region_path(world_dir, spec["id"]), drawing)
    if not dry_run and stored != spec:
        atomic_write_json(path, spec)
    room = machine_room(world_dir) if room is None else room
    return {**spec, "created": created and not dry_run, "saved": not dry_run,
            "estimate_basis": ESTIMATE_BASIS, "levels": _levels(world_dir, spec, room),
            "finer_detail": _finer_detail(world_dir, spec)}


def _earth_offer(world_dir: str, spec: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The finer Earth data offer, for a Real Earth world's region."""
    from .manifest import read_json
    raw = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not str(raw.get("real_earth") or ""):
        return None
    try:
        from . import earth_tiles
        return earth_tiles.status(earth_tiles.bounds_for_spec(spec))
    except (OSError, ValueError, TypeError):
        return None


def region_record(world_dir: str, rid: str, room: Optional[Mapping[str, int]] = None
                  ) -> Dict[str, Any]:
    """A region's record, every level's steps, estimate and status."""
    spec = read_spec(world_dir, rid)
    room = machine_room(world_dir) if room is None else room
    offer = _earth_offer(world_dir, spec)
    return {**spec, "estimate_basis": ESTIMATE_BASIS, "levels": _levels(world_dir, spec, room),
            "finer_detail": _finer_detail(world_dir, spec),
            **({"earth_tiles": offer} if offer else {})}


def region_number(world_dir: str, rid: str) -> Optional[int]:
    """The region's place in :func:`list_regions` (from 1), the number an
    unnamed region goes by ("Region 2"), or None if it is not there."""
    root = regions_dir(world_dir)
    number = 0
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        try:
            read_spec(world_dir, name)
        except (KeyError, RegionError):
            continue
        number += 1
        if name == rid:
            return number
    return None


def list_regions(world_dir: str) -> Dict[str, Any]:
    """Every region of the world, with each level's status and estimate."""
    root = regions_dir(world_dir)
    room = machine_room(world_dir)
    out = []
    names = sorted(os.listdir(root)) if os.path.isdir(root) else []
    for name in names:
        try:
            out.append(region_record(world_dir, name, room))
        except (KeyError, RegionError):
            continue
    from .manifest import read_json
    raw = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return {"schema_version": SCHEMA_VERSION, "algorithm": ALGORITHM,
            "detail_levels": {level: {"cells_across": DETAIL_LEVELS[level]}
                              for level in LEVEL_ORDER},
            "physics_floor_km": PHYSICS_FLOOR_KM,
            "estimate_basis": ESTIMATE_BASIS,
            "real_earth": str(raw.get("real_earth") or ""), "regions": out}
