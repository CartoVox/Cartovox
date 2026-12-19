"""Continents: which landmass each cell is on, how a continent is framed, and
its record (docs/continent-maps.md, phase C1).

**Labels.** A build saves ``landmass_id`` in ``world_data.npz``: every land
cell carries its landmass's place in the area ranking plus one (0 is sea),
labelled exactly as :func:`world.analysis.label_components` labels the land
(four-connected, wrapping in longitude, not across the pole). The label is a
pure function of the land, so it holds whatever the names do; a continent's
*number* is the name registry's (``L{n}``, kept across rebuilds by
``names["feature_order"]``), and each row of the summary's ``landmasses``
carries the ``label`` its number names. ``world_summary.json`` also keeps
each continent's bounds (``continent_bounds``).

**Frames.** :func:`frame_continent` frames a continent on a Lambert azimuthal
equal-area grid (``frames.LAEAFrame``) centred on the middle of the smallest
cap holding the mainland and nearby islands. The frame keeps their whole
land and a 300 km sea margin, and takes in whole, with the same margin, any
other island its edge would cut (never another continent), at a cell size
set by the detail level, cut into 512-cell tiles with a 32-cell halo. Only
tiles that hold land, or lie within the sea margin of land, are listed:
open sea farther out is read from the world. The extent is the same at
every level, so finer cells nest in coarser ones.

**Membership.** Every landmass inside the frame is part of the continent's
view (owner decision 5). An island beyond it belongs to a continent when that
continent is its nearest and it lies on the continent's crust or plate, or is
held by one of its realms; such islands are listed as island-view candidates.

**Records.** ``continents/<number>/continent.json`` holds what a continent
map is framed from: the world's generation digest and revision, the frame of
every level with its tiles, the algorithm and the status. It is a derived
cache (world/storage.py): written again, byte for byte, when it is missing.
Generating a continent (world/continent_generation.py, phase C2) adds each
tile's digest, the generation's yardsticks and what it took.
"""

from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from .analysis import (CONTINENT_MIN_AREA_KM2, LANDMASS_LIST_MIN_AREA_KM2,
                       cells_by_label, label_components)

#: The saved landmass label raster in world_data.npz.
LANDMASS_FIELD = "landmass_id"
#: The highest label a uint16 raster holds. Every landmass past the 65,534
#: largest (only a noisy import could have so many) shares it.
LABEL_MAX = np.iinfo(np.uint16).max

#: Where continent records are kept in a world folder (a derived cache).
CACHE_DIR = "continents"
RECORD_NAME = "continent.json"
SCHEMA_VERSION = 1
#: Names the framing rules below; a change to them is a new id.
#: continent-frame-2 (29 October 2026): the frame is centred on the middle
#: of the smallest cap of the sphere that holds the land, not on its area
#: centroid, so the farthest land is as near the centre as it can be and a
#: supercontinent's far edge is stretched least (1.58 to 1.46 times on the
#: Pangaea cohort world; docs/scientific-evidence/continent-c2-2026-10-29).
#: continent-frame-3: islands near their nearest continent enlarge the
#: frame and receive the same sea margin as the mainland.
#: continent-frame-4 (7 December 2026): an island the frame's edge would cut,
#: however far out, is taken in whole with its own sea margin and the frame
#: is made again, round after round; neighbouring continents are never taken
#: in. Maps built on an older frame keep drawing it until they are rebuilt
#: (:func:`map_frame`).
#: continent-frame-5 (7 December 2026): an island is cut when its cell
#: edges, not just its cell centres, cross the frame's edge or come within a
#: World cell of it (the browser world's smallest continent drew island 34
#: sliced at its west edge with every centre inside). Each edge then moves,
#: without re-centring, to the nearest place that crosses no island: the
#: island is taken in whole or left out, and the framed land keeps at least
#: half its sea margin. Re-centring round after round ran away across an
#: archipelago (16,000 km frames on world_19121a02486a).
ALGORITHM = "continent-frame-5"

#: Detail levels: (target cell in km, the most times finer than the world's
#: cell it may be). The factor is the power of two nearest the world's cell
#: over the target, so a Full world's Standard is 4x (7 km), a Quick world's
#: 8x and a Sketch world's 8x (14 km, the Standard cap). Fine and Finest
#: are built on demand as nested steps of the level above
#: (world/continent_detail.py), each at most 16x finer than it, so their
#: caps are the steps' and not the child maps' 16x: a Sketch world's Fine
#: is 32x (3.5 km) and its Finest 64x (1.7 km). Each finer level is at
#: least twice as fine as the one above.
LEVELS = {
    "standard": (7.0, 8),
    "fine": (3.5, 32),
    "finest": (1.7, 64),
}
LEVEL_ORDER = ("standard", "fine", "finest")

#: Sea kept round the land, in km of the frame's plane.
SEA_MARGIN_KM = 300.0
#: The two shores' sea margins meet at this distance. The nearest-island
#: reading is between cell centres, so allow one World cell for the shores.
NEARBY_ISLAND_KM = 2 * SEA_MARGIN_KM
TILE_CELLS = 512
HALO_CELLS = 32
#: Rounds of moving the frame's edges off the islands they would cut
#: (:func:`_settle_edges`): the edges meet at the corners, so one edge's move
#: can reach an island on another. An island still cut after the last round
#: is listed in the frame's ``cut_islands``.
WHOLE_ISLAND_ROUNDS = 6
#: The least sea an edge keeps round the framed land when it stops short of
#: an island it cannot take in.
MIN_SEA_MARGIN_KM = 0.5 * SEA_MARGIN_KM

#: A plate is the continent's when at least this share of its land rides on
#: it; the plates under a few coastal cells are its neighbours'.
PLATE_SHARE = 0.05

#: Cost of building a continent's Standard level, measured on the reference
#: Mac (M5 Pro) by phase C2 on the four cohort worlds
#: (docs/scientific-evidence/continent-c2-2026-10-29/README.md): about 25
#: microseconds per solved fine cell for the survey and the build of a tile
#: on one worker (its window: the halo grown to whole parent blocks and two
#: blocks more), 2-7 s to read the world and measure its distances, 13-15
#: bytes per stored cell on disk and about 470 MB at a tile worker's peak.
#: Phase C3's climate on the same tiles takes about a fifth more time,
#: brings the disk to 48 bytes a cell and a worker's peak to about 850 MB
#: (docs/scientific-evidence/continent-c3-2026-10-29/README.md). Phase C4's
#: water, routed on the built tiles, adds about 30% to the time and 25% to
#: the disk at the same peak
#: (docs/scientific-evidence/continent-c4-2026-10-29/README.md).
SECONDS_PER_CELL = 3.9e-5
SECONDS_TO_READ_WORLD = 7.0
DISK_BYTES_PER_CELL = 60.0
PEAK_BYTES_PER_WORKER = 850 * 1024 ** 2
ESTIMATE_BASIS = ("Estimated from the Standard tiles built on four worlds on the reference "
                  "Mac: time per solved cell on one worker, shared over the tile workers "
                  "this machine can run.")


# ---------------------------------------------------------------------------
# Labels and bounds, saved with the world
# ---------------------------------------------------------------------------

def landmass_labels(grid, land) -> np.ndarray:
    """``landmass_id``: each land cell's landmass by area rank, plus one.

    The components are :func:`analysis.label_components`' own, largest
    first, so label ``k`` is the ``k``-th largest landmass and the landmass
    list of the summary (every landmass from 8,000 km²) is labels ``1..n``.
    """
    lab, comps = label_components(grid, np.asarray(land, dtype=bool))
    lut = np.zeros(len(comps) + 1, dtype=np.int64)
    for rank, comp in enumerate(comps):
        lut[comp["id"] + 1] = min(rank + 1, LABEL_MAX)
    return lut[lab + 1].astype(np.uint16)


def number_labels(landmass_rows: Sequence[Mapping[str, Any]]) -> Dict[int, int]:
    """Landmass number -> label, from the summary's ``landmasses`` rows."""
    out = {}
    for index, row in enumerate(landmass_rows or (), 1):
        if not isinstance(row, Mapping) or row.get("label") is None:
            continue
        out[int(row.get("rank", index))] = int(row["label"])
    return out


def lon_span(occupied: np.ndarray) -> Dict[str, Any]:
    """West and east edges of the columns ``occupied`` (one per column) on
    the shortest arc that holds them all: the arc outside the widest run of
    empty columns, which may cross the date line."""
    w = occupied.size
    step = 360.0 / w
    if occupied.all():
        return {"west": -180.0, "east": 180.0, "lon_span_deg": 360.0,
                "crosses_date_line": False, "encircles": True}
    # The widest empty run, read round the circle from an occupied column.
    start = int(np.flatnonzero(occupied)[0])
    ring = np.roll(occupied, -start)
    best_len, best_at, run_at = 0, 0, None
    for i, value in enumerate(np.r_[ring, True]):
        if not value and run_at is None:
            run_at = i
        elif value and run_at is not None:
            if i - run_at > best_len:
                best_len, best_at = i - run_at, run_at
            run_at = None
    east_col = (best_at - 1 + start) % w
    west_col = (best_at + best_len + start) % w
    columns = w - best_len
    return {"west": round(-180.0 + west_col * step, 6),
            "east": round(-180.0 + (east_col + 1) * step, 6),
            "lon_span_deg": round(columns * step, 6),
            "crosses_date_line": bool(west_col > east_col),
            "encircles": False}


def _centroid(grid, rows, cols):
    weights = grid.cell_area_km2[rows, cols]
    centre = np.average(grid.xyz[rows, cols], axis=0, weights=weights)
    centre /= max(float(np.linalg.norm(centre)), 1e-12)
    return (float(np.rad2deg(np.arcsin(np.clip(centre[2], -1.0, 1.0)))),
            float(np.rad2deg(np.arctan2(centre[1], centre[0]))))


#: Steps of the smallest-cap search (Badoiu and Clarkson's): each moves the
#: centre a shrinking way towards the farthest point, to within a hundredth
#: of the cap's radius.
CAP_STEPS = 4000


def _unit_vectors(lat, lon):
    lat, lon = np.deg2rad(lat), np.deg2rad(lon)
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=-1)


#: Frame centres worked out this session, by the grid and the landmass's
#: cells: tiny, so the idle release (world/read_caches.py) leaves them, and
#: the analysis it lets go is framed again in a third of the time (the cap
#: search was 0.9 s of a Full world's 1.5 s).
_CENTRES: "OrderedDict[tuple, tuple]" = OrderedDict()
_CENTRES_KEPT = 256


def frame_centre(grid, mask) -> tuple:
    if getattr(grid, "plane", False):
        return _frame_centre(grid, mask)
    import hashlib
    mask = np.asarray(mask, dtype=bool)
    key = (type(grid).__name__, int(grid.h), int(grid.w), float(getattr(grid, "radius_km", 0.0)),
           mask.shape, hashlib.blake2b(np.packbits(mask).tobytes(), digest_size=16).hexdigest())
    with _ANALYSES_LOCK:
        held = _CENTRES.get(key)
    if held is not None:
        return held
    centre = _frame_centre(grid, mask)
    with _ANALYSES_LOCK:
        _CENTRES[key] = centre
        while len(_CENTRES) > _CENTRES_KEPT:
            _CENTRES.popitem(last=False)
    return centre


def _frame_centre(grid, mask) -> tuple:
    """The centre of a landmass's frame: the middle of the smallest cap of
    the sphere holding every corner of its boundary cells, found from its
    area centroid. Equal-area cells stretch with the distance from the
    centre (1 / cos of half the angle), so this keeps the most-stretched
    cell as little stretched as one frame allows. On a flat world's sheet
    there is no stretch: the centre is the middle of the land's box
    (world/flat_closer.py)."""
    if getattr(grid, "plane", False):
        from .flat_closer import box_centre
        return box_centre(grid, mask)
    rows, cols = _boundary_cells(grid, mask)
    points = _unit_vectors(*_corners(grid, rows, cols))
    centre = _unit_vectors(*_centroid(grid, *np.nonzero(mask)))
    for step in range(CAP_STEPS):
        farthest = points[int(np.argmin(points @ centre))]
        centre = centre + (farthest - centre) / (step + 2)
        centre /= max(float(np.linalg.norm(centre)), 1e-12)
    return (float(np.rad2deg(np.arcsin(np.clip(centre[2], -1.0, 1.0)))),
            float(np.rad2deg(np.arctan2(centre[1], centre[0]))))


def landmass_bounds(grid, rows, cols) -> Dict[str, Any]:
    """Latitude and longitude bounds (cell edges), area-weighted centroid and
    area of the cells ``rows, cols``."""
    dlat = 180.0 / grid.h
    occupied = np.zeros(grid.w, dtype=bool)
    occupied[cols] = True
    lat, lon = _centroid(grid, rows, cols)
    return {"area_km2": round(float(grid.cell_area_km2[rows, cols].sum()), 1),
            "cells": int(rows.size),
            "centroid_lat": round(lat, 6), "centroid_lon": round(lon, 6),
            "north": round(90.0 - int(rows.min()) * dlat, 6),
            "south": round(90.0 - (int(rows.max()) + 1) * dlat, 6),
            **lon_span(occupied)}


def continent_bounds(grid, labels: np.ndarray,
                     landmass_rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """``continent_bounds`` for world_summary.json: one row per continent, in
    number order, with the label its cells carry in ``landmass_id``."""
    labels = np.asarray(labels)
    out = []
    for number, label in sorted(number_labels(landmass_rows).items()):
        row = landmass_rows[number - 1] if number - 1 < len(landmass_rows) else None
        if not isinstance(row, Mapping) or float(row.get("area_km2") or 0.0) < CONTINENT_MIN_AREA_KM2:
            continue
        rows, cols = np.nonzero(labels == label)
        if rows.size == 0:
            continue
        out.append({"number": number, "id": f"L{number}", "label": label,
                    **landmass_bounds(grid, rows, cols)})
    return out


# ---------------------------------------------------------------------------
# Detail levels and frames
# ---------------------------------------------------------------------------

def world_cell_km(grid) -> float:
    """The world's cell, north to south, in km."""
    return math.pi * float(grid.radius_km) / grid.h


def level_factor(grid, level: str) -> int:
    """How many times finer than the world's cell a level's cells are."""
    if level not in LEVELS:
        raise ValueError(f"unknown detail level {level!r}")
    target, cap = LEVELS[level]
    ratio = world_cell_km(grid) / target
    factor = 2 ** int(round(math.log2(ratio))) if ratio > 1.0 else 1
    factor = int(min(max(factor, 1), cap))
    index = LEVEL_ORDER.index(level)
    if index:
        # A finer level halves the cells of the one above at least.
        factor = max(factor, 2 * level_factor(grid, LEVEL_ORDER[index - 1]))
    return factor


def _boundary_cells(grid, mask):
    """Cells of ``mask`` with a neighbour off it, or on a polar row."""
    inner = mask.copy()
    inner[1:] &= mask[:-1]
    inner[:-1] &= mask[1:]
    inner[0] = False
    inner[-1] = False
    inner &= np.roll(mask, 1, axis=1) & np.roll(mask, -1, axis=1)
    if getattr(grid, "plane", False) and not grid.wraps:
        inner[:, 0] = inner[:, -1] = False
    return np.nonzero(mask & ~inner)


def _corners(grid, rows, cols):
    """Latitude and longitude of the four corners of each cell."""
    dlat, dlon = 180.0 / grid.h, 360.0 / grid.w
    north = 90.0 - rows * dlat
    west = -180.0 + cols * dlon
    lat = np.concatenate([north, north, north - dlat, north - dlat])
    lon = np.concatenate([west, west + dlon, west, west + dlon])
    return lat, lon


class ContinentFrame:
    """A continent's frame at one detail level, and the tiles that cover it.

    ``frame`` is the ``LAEAFrame``; ``tiles`` the 512-cell tiles that hold
    land or the sea margin of land, row by row, each with its core
    ``[row0, row1, col0, col1]`` and its halo (the core and 32 cells round
    it, inside the frame).

    ``reach_km`` is how far from the centre, on the plane, the continent's
    land reaches plus the sea margin. A cell beyond it is open sea farther
    than the margin from any of the continent's land: it is part of no
    build and is read from the world. On a supercontinent the frame's
    corners come near the centre's antipode, which the projection spreads
    into a circle; the reach keeps those cells out (:meth:`inside`).
    """

    def __init__(self, frame, level: str, factor: int, tiles: List[Dict[str, Any]],
                 grid_tiles: tuple, reach_km: float):
        self.frame = frame
        self.level = level
        self.factor = factor
        self.tiles = tiles
        self.grid_tiles = grid_tiles
        self.reach_km = reach_km
        #: Islands the frame still cuts (see :data:`WHOLE_ISLAND_ROUNDS`).
        self.cut_islands: List[int] = []

    def inside(self, rows: slice = slice(None), cols: slice = slice(None)) -> np.ndarray:
        """Which cells of the frame (or of its ``[rows, cols]``) lie within
        the reach."""
        f = self.frame
        x, y = np.meshgrid(f.x_km[cols], f.y_km[rows])
        return np.hypot(x, y) <= self.reach_km

    @property
    def cells(self) -> int:
        """Cells inside the listed tiles' cores: what a build stores."""
        return int(sum((t["core"][1] - t["core"][0]) * (t["core"][3] - t["core"][2])
                       for t in self.tiles))

    @property
    def halo_cells(self) -> int:
        """Cells inside the listed tiles' halos: what a build solves."""
        return int(sum((t["halo"][1] - t["halo"][0]) * (t["halo"][3] - t["halo"][2])
                       for t in self.tiles))

    def describe(self) -> Dict[str, Any]:
        f = self.frame
        return {"level": self.level, "factor": self.factor,
                "cell_km": round(f.cell_km, 6), "width": f.w, "height": f.h,
                "tile_grid": list(self.grid_tiles), "tile_count": len(self.tiles),
                "cells": self.cells}


def _extent(grid, mask, lat0, lon0, std_cell_km):
    """The frame's plane extent round the cells ``mask``, km: the land's
    corners plus the sea margin, snapped outward to whole Standard cells."""
    from .frames import LAEAFrame
    probe = LAEAFrame(lat0, lon0, 1.0, 1, 1, float(grid.radius_km))
    rows, cols = _boundary_cells(grid, mask)
    x, y = probe.forward_km(*_corners(grid, rows, cols))
    keep = np.isfinite(x) & np.isfinite(y)
    if not keep.any():
        raise ValueError("the landmass cannot be framed from its own centre")
    x0 = float(x[keep].min()) - SEA_MARGIN_KM
    x1 = float(x[keep].max()) + SEA_MARGIN_KM
    y0 = float(y[keep].min()) - SEA_MARGIN_KM
    y1 = float(y[keep].max()) + SEA_MARGIN_KM
    i0, i1 = math.floor(x0 / std_cell_km), math.ceil(x1 / std_cell_km)
    j0, j1 = math.floor(y0 / std_cell_km), math.ceil(y1 / std_cell_km)
    # The plane holds the sphere inside two radii of the centre (a flat
    # world's sheet is the plane itself).
    reach = float(np.hypot(x[keep], y[keep]).max()) + SEA_MARGIN_KM
    if not getattr(grid, "plane", False):
        reach = min(reach, 2.0 * float(grid.radius_km))
    return {"x_cells": (i0, i1), "y_cells": (j0, j1), "reach_km": reach,
            "edge_x": x[keep], "edge_y": y[keep], "unreached_corners": int((~keep).sum())}


def _needed_tiles(grid, frame, x, y, nx, ny):
    """Which tiles hold land, or lie within the sea margin of land, given the
    plane km ``x, y`` of every land cell's centre."""
    tile_km = TILE_CELLS * frame.cell_km
    if x.size == 0:
        return set()
    # A world cell's centre stands for the cell: reach half its diagonal more.
    reach = SEA_MARGIN_KM + 0.5 * math.sqrt(2.0) * world_cell_km(grid)
    steps = int(math.ceil(2.0 * reach / tile_km)) + 1
    offsets = np.linspace(-reach, reach, steps)
    found = set()
    for dx in offsets:
        tx = np.floor((x + dx - frame.x_min_km) / tile_km).astype(np.int64)
        for dy in offsets:
            ty = np.floor((frame.y_max_km - (y + dy)) / tile_km).astype(np.int64)
            inside = (tx >= 0) & (tx < nx) & (ty >= 0) & (ty < ny)
            found.update(np.unique(ty[inside] * nx + tx[inside]).tolist())
    return found


def _edge_clearance_km(grid) -> float:
    """Sea kept between the frame's edge and an island it takes in or leaves
    out: one World cell, the width over which a continent's finer coast is
    drawn from the World's (a land cell's coast can reach its own edge, and
    the coast forms move it a little more)."""
    return float(grid.cell_km if getattr(grid, "plane", False) else world_cell_km(grid))


def _hold_to_sheet(grid, extent, lat0, lon0, std_cell) -> None:
    """Hold a flat world's frame inside the sheet's edges that do not wrap:
    a ringworld's two ends, every side of a sheet with a sea or a wall.

    Past such an edge there is no world. A frame point there read the edge
    row back (frames.sheet_degrees), so a continent map reaching past a
    ring's end drew each column's edge cell straight down it: stretched
    streaks of land and sea over the outer few hundred km (tester, a
    field-held ring with no rim sea, 12 Dec 2026). The frame's rows (and
    columns) stop at the edge instead; whole Standard cells, so every level
    keeps sharing the box. A globe and a torus's wrapping axes are left as
    they are."""
    if not getattr(grid, "plane", False):
        return
    (i0, i1), (j0, j1) = extent["x_cells"], extent["y_cells"]
    if not getattr(grid, "wraps_y", getattr(grid, "wraps", False)):
        centre = float(lat0) / 180.0 * float(grid.height_km)
        top = float(grid.height_km) / 2.0 - centre
        bottom = -float(grid.height_km) / 2.0 - centre
        j1 = min(j1, int(math.floor(top / std_cell + 1e-9)))
        j0 = max(j0, int(math.ceil(bottom / std_cell - 1e-9)))
    if not getattr(grid, "wraps", False):
        centre = float(lon0) / 360.0 * float(grid.width_km)
        east = float(grid.width_km) / 2.0 - centre
        west = -float(grid.width_km) / 2.0 - centre
        i1 = min(i1, int(math.floor(east / std_cell + 1e-9)))
        i0 = max(i0, int(math.ceil(west / std_cell - 1e-9)))
    if i1 > i0 and j1 > j0:
        extent["x_cells"], extent["y_cells"] = (int(i0), int(i1)), (int(j0), int(j1))


def _open_sheet_edges(world_dir: str) -> bool:
    """Whether a world's continent frames stop at its sheet's edges
    (:func:`_hold_to_sheet`): every flat sheet, rings included. Past a
    sheet's end there is no ground, and a frame running on read the last
    row again: a field-held ring's ends streaked, and a walled ring's 80 km
    wall was drawn up to 200 km thick. Wrapping axes are not held."""
    from .grid_for import is_flat
    return bool(world_dir) and is_flat(world_dir)


def _plane_box(extent, std_cell):
    (i0, i1), (j0, j1) = extent["x_cells"], extent["y_cells"]
    return i0 * std_cell, i1 * std_cell, j0 * std_cell, j1 * std_cell


def _island_corners(grid, labels, lat0, lon0, skip):
    """Plane km of every other landmass's outer cell corners, from the
    centre: label -> (x, y), non-finite where a corner cannot be projected."""
    from .frames import LAEAFrame
    probe = LAEAFrame(lat0, lon0, 1.0, 1, 1, float(grid.radius_km))
    rows, cols = _boundary_cells(grid, labels > 0)
    lab = labels[rows, cols].astype(np.int64)
    keep = ~np.isin(lab, list(skip))
    rows, cols, lab = rows[keep], cols[keep], lab[keep]
    if lab.size == 0:
        return {}
    x, y = probe.forward_km(*_corners(grid, rows, cols))
    lab4 = np.tile(lab, 4)
    order = np.argsort(lab4, kind="stable")
    found, starts = np.unique(lab4[order], return_index=True)
    ends = np.append(starts[1:], order.size)
    return {int(k): (x[order[a:b]], y[order[a:b]]) for k, a, b in zip(found, starts, ends)}


def _edge_islands(corners, box, reach, clear) -> List[int]:
    """Landmasses the frame's edge (or its reach) runs through: some of
    their cell corners in the frame or within ``clear`` of its edge, and not
    all of them ``clear`` inside it. Counted on cell corners, not centres:
    an island whose centres are all in the frame can still run off it."""
    x0, x1, y0, y1 = box
    out = []
    for k, (x, y) in corners.items():
        ok = np.isfinite(x) & np.isfinite(y)
        r = np.hypot(np.where(ok, x, 0.0), np.where(ok, y, 0.0))
        held = ok & (x >= x0 + clear) & (x <= x1 - clear) & (y >= y0 + clear) \
            & (y <= y1 - clear) & (r <= reach - clear)
        if held.all():
            continue
        near = ok & (x > x0 - clear) & (x < x1 + clear) & (y > y0 - clear) \
            & (y < y1 + clear) & (r < reach + clear)
        if near.any():
            out.append(k)
    return sorted(out)


def _settle_edges(extent, std_cell, corners, clear, rounds, sphere_km):
    """Move each edge of the frame off the islands it would run through.

    An edge goes to the nearest place, outward or inward of where the sea
    margin puts it, that crosses no island and keeps ``clear`` of sea to
    every island: the island is then taken in whole or left out. An edge
    never comes nearer the framed land than :data:`MIN_SEA_MARGIN_KM`, and
    the reach grows over an island it would cut (up to the sphere's
    ``sphere_km``). Edges meet at the corners, so this runs ``rounds``
    times or until nothing moves. Nothing is re-centred, so the frame
    cannot run away across an archipelago."""
    (n_i0, n_i1), (n_j0, n_j1) = extent["x_cells"], extent["y_cells"]
    mx0, mx1 = float(extent["edge_x"].min()), float(extent["edge_x"].max())
    my0, my1 = float(extent["edge_y"].min()), float(extent["edge_y"].max())
    boxes = {}
    for k, (x, y) in corners.items():
        if np.isfinite(x).all() and np.isfinite(y).all():
            boxes[k] = (float(x.min()), float(x.max()), float(y.min()), float(y.max()),
                        float(np.hypot(x, y).min()), float(np.hypot(x, y).max()))

    def place(nominal, lo_limit, hi_limit, spans):
        """The free cell edge nearest ``nominal`` within the limits (cells);
        ``spans`` are the blocked (lo, hi) km intervals."""
        candidates = {nominal}
        for lo, hi in spans:
            candidates.add(math.floor(lo / std_cell))
            candidates.add(math.ceil(hi / std_cell))
        free = [c for c in candidates if lo_limit <= c <= hi_limit
                and not any(lo < c * std_cell < hi for lo, hi in spans)]
        if not free:
            return nominal
        return min(free, key=lambda c: (abs(c - nominal), c))

    reach = extent["reach_km"]
    for _ in range(rounds):
        before = (extent["x_cells"], extent["y_cells"], reach)
        (i0, i1), (j0, j1) = extent["x_cells"], extent["y_cells"]
        x0, x1, y0, y1 = i0 * std_cell, i1 * std_cell, j0 * std_cell, j1 * std_cell
        live = {k: b for k, b in boxes.items() if b[4] < reach + clear}
        across_y = [(b[0] - clear, b[1] + clear) for b in live.values()
                    if b[3] > y0 - clear and b[2] < y1 + clear]
        across_x = [(b[2] - clear, b[3] + clear) for b in live.values()
                    if b[1] > x0 - clear and b[0] < x1 + clear]
        far = sphere_km / std_cell
        i0 = place(n_i0, -far, math.floor((mx0 - MIN_SEA_MARGIN_KM) / std_cell), across_y)
        i1 = place(n_i1, math.ceil((mx1 + MIN_SEA_MARGIN_KM) / std_cell), far, across_y)
        j0 = place(n_j0, -far, math.floor((my0 - MIN_SEA_MARGIN_KM) / std_cell), across_x)
        j1 = place(n_j1, math.ceil((my1 + MIN_SEA_MARGIN_KM) / std_cell), far, across_x)
        extent["x_cells"], extent["y_cells"] = (int(i0), int(i1)), (int(j0), int(j1))
        x0, x1, y0, y1 = i0 * std_cell, i1 * std_cell, j0 * std_cell, j1 * std_cell
        for b in live.values():
            inside = b[1] > x0 - clear and b[0] < x1 + clear and b[3] > y0 - clear \
                and b[2] < y1 + clear
            if inside and b[5] > reach - clear:
                reach = max(reach, min(b[5] + clear, sphere_km))
        if (extent["x_cells"], extent["y_cells"], reach) == before:
            break
    extent["reach_km"] = reach


def frame_landmass_levels(grid, labels, label: int, levels: Sequence[str] = LEVEL_ORDER,
                          land: Optional[np.ndarray] = None, *,
                          islands: Sequence[int] = (),
                          continents: Optional[Sequence[int]] = None,
                          open_edges: bool = False) -> Dict[str, ContinentFrame]:
    """Frame the landmass ``label`` and nearby ``islands`` at each detail level.

    The centre is the middle of the smallest cap holding them
    (:func:`frame_centre`); the extent covers their land
    and :data:`SEA_MARGIN_KM` of sea, snapped to whole Standard cells so
    every level shares it. ``land`` (every landmass, default ``labels > 0``)
    decides which tiles are listed: every landmass in the frame is part of
    the view, however small.

    Given ``continents`` (the labels of every continent), the frame keeps
    islands whole: each edge moves to the nearest place that runs through
    no island, so an island it would cut is taken in whole or left out
    (:func:`_settle_edges`, for up to :data:`WHOLE_ISLAND_ROUNDS` rounds).
    Continents are never taken in: a neighbour may show in part.

    ``open_edges``: the frame stops at the sheet's edges that do not wrap
    (:func:`_hold_to_sheet`).
    """
    from .frames import LAEAFrame
    labels = np.asarray(labels)
    mask = labels == label
    if not mask.any():
        raise ValueError(f"no landmass carries label {label}")
    if islands:
        mask |= np.isin(labels, islands)
    std_factor = level_factor(grid, "standard")
    std_cell = world_cell_km(grid) / std_factor
    lat0, lon0 = frame_centre(grid, mask)
    lat0, lon0 = round(lat0, 6), round(lon0, 6)
    extent = _extent(grid, mask, lat0, lon0, std_cell)
    cut: List[int] = []
    if continents is not None:
        # Never kept whole: the continents, this landmass and its nearby
        # islands (framed above), and the label every landmass past the
        # 65,534 largest shares.
        skip = ({int(label), int(LABEL_MAX)} | {int(k) for k in continents}
                | {int(k) for k in islands})
        clear = _edge_clearance_km(grid)
        corners = _island_corners(grid, labels, lat0, lon0, skip)
        sphere = (float("inf") if getattr(grid, "plane", False)
                  else 2.0 * float(grid.radius_km))
        _settle_edges(extent, std_cell, corners, clear, WHOLE_ISLAND_ROUNDS, sphere)
        if open_edges:
            _hold_to_sheet(grid, extent, lat0, lon0, std_cell)
        cut = _edge_islands(corners, _plane_box(extent, std_cell), extent["reach_km"], clear)
    elif open_edges:
        _hold_to_sheet(grid, extent, lat0, lon0, std_cell)
    (i0, i1), (j0, j1) = extent["x_cells"], extent["y_cells"]
    land = labels > 0 if land is None else np.asarray(land, dtype=bool)
    land_rows, land_cols = np.nonzero(land)
    x = y = None
    out = {}
    for level in levels:
        factor = level_factor(grid, level)
        per_std = factor // std_factor
        width, height = (i1 - i0) * per_std, (j1 - j0) * per_std
        frame = LAEAFrame(lat0, lon0, std_cell / per_std, width, height, float(grid.radius_km),
                          x_min_km=i0 * std_cell, y_max_km=j1 * std_cell)
        if x is None:
            # Every level shares the projection, so the land is projected once.
            x, y = frame.forward_km(grid.lat2d_deg[land_rows, land_cols],
                                    grid.lon2d_deg[land_rows, land_cols])
            # Land beyond the reach is farther than the margin from all of
            # the continent's: not part of its view.
            keep = np.isfinite(x) & np.isfinite(y)
            keep[keep] = np.hypot(x[keep], y[keep]) <= extent["reach_km"]
            # Hold the projected cell edges too, including a narrow tip
            # that crosses from a centre into the next tile.
            x = np.concatenate((x[keep], extent["edge_x"]))
            y = np.concatenate((y[keep], extent["edge_y"]))
        nx = -(-width // TILE_CELLS)
        ny = -(-height // TILE_CELLS)
        tiles = []
        for index in sorted(_needed_tiles(grid, frame, x, y, nx, ny)):
            ty, tx = divmod(index, nx)
            r0, c0 = ty * TILE_CELLS, tx * TILE_CELLS
            r1, c1 = min(r0 + TILE_CELLS, height), min(c0 + TILE_CELLS, width)
            tiles.append({"id": f"{ty}-{tx}", "row": ty, "col": tx,
                          "core": [r0, r1, c0, c1],
                          "halo": [max(r0 - HALO_CELLS, 0), min(r1 + HALO_CELLS, height),
                                   max(c0 - HALO_CELLS, 0), min(c1 + HALO_CELLS, width)]})
        cf = ContinentFrame(frame, level, factor, tiles, (ny, nx), extent["reach_km"])
        cf.unreached_corners = extent["unreached_corners"]
        cf.cut_islands = list(cut)
        out[level] = cf
    return out


def frame_landmass(grid, labels, label: int, level: str = "standard",
                   land: Optional[np.ndarray] = None) -> ContinentFrame:
    """Frame the landmass ``label`` at one detail level
    (:func:`frame_landmass_levels`)."""
    return frame_landmass_levels(grid, labels, label, (level,), land)[level]


def frame_continent(world_dir: str, number: int, level: str = "standard") -> ContinentFrame:
    """A saved world's continent ``number`` framed at a detail level: its
    ``LAEAFrame`` and its tiles, 512-cell cores with 32-cell halos."""
    if level not in LEVELS:
        raise ValueError(f"unknown detail level {level!r}")
    return _find(analyse(world_dir), number)["frames"][level]


def map_frame(world_dir: str, number: int, level: str = "standard",
              record: Optional[Mapping[str, Any]] = None) -> ContinentFrame:
    """The frame a saved map can draw while its new tiles are being prepared.

    An open map keeps a previous frame with that frame's tile coordinates
    until the build publishes the new record. Planning always uses the
    fresh frame from :func:`frame_continent`.
    """
    from .manifest import read_json
    if record is None:
        record = read_json(record_path(world_dir, number), None)
    if (not isinstance(record, Mapping) or record.get("algorithm") == ALGORITHM
            or record.get("status") not in ("generated", "partial", "out_of_date")):
        return frame_continent(world_dir, number, level)
    from .flat_closer import sheet_for
    from .frames import LAEAFrame
    box = record["frame"]
    detail = record["levels"][level]
    frame = LAEAFrame(box["lat0"], box["lon0"], detail["cell_km"], detail["width"],
                      detail["height"], box["radius_km"], x_min_km=box["x_min_km"],
                      y_max_km=box["y_max_km"], sheet=sheet_for(world_dir))
    return ContinentFrame(frame, level, detail["factor"], detail["tiles"],
                          tuple(detail["tile_grid"]), box["reach_km"])


def frame_description(cf: ContinentFrame) -> Dict[str, Any]:
    """The frame's parameters, shared by every level."""
    from .flat_closer import with_sheet
    f = cf.frame
    described = {"projection": "lambert_azimuthal_equal_area",
                 "lat0": f.lat0, "lon0": f.lon0, "radius_km": f.radius_km,
                 "x_min_km": round(f.x_min_km, 6), "y_max_km": round(f.y_max_km, 6),
                 "width_km": round(f.w * f.cell_km, 6), "height_km": round(f.h * f.cell_km, 6),
                 "reach_km": round(cf.reach_km, 6),
                 "sea_margin_km": SEA_MARGIN_KM, "tile_cells": TILE_CELLS,
                 "halo_cells": HALO_CELLS}
    if getattr(f, "sheet", None) is not None:
        # A flat world's sheet is the plane (world/flat_closer.py).
        described["projection"] = "flat_sheet"
    return with_sheet(f, described)


def in_frame(grid, cf: ContinentFrame, labels) -> Dict[int, Dict[str, int]]:
    """Every landmass with a cell centre inside the frame and its reach:
    label -> {"inside": cells inside, "cells": all its cells}."""
    labels = np.asarray(labels)
    frame = cf.frame
    rows, cols = np.nonzero(labels > 0)
    x, y = frame.forward_km(grid.lat2d_deg[rows, cols], grid.lon2d_deg[rows, cols])
    with np.errstate(invalid="ignore"):
        fx = (x - frame.x_min_km) / (frame.w * frame.cell_km)
        fy = (frame.y_max_km - y) / (frame.h * frame.cell_km)
        inside = ((fx >= 0) & (fx < 1) & (fy >= 0) & (fy < 1)
                  & (np.hypot(x, y) <= cf.reach_km))
    lab = labels[rows, cols].astype(np.int64)
    total = np.bincount(lab)
    held = np.bincount(lab[inside], minlength=total.size)
    return {int(k): {"inside": int(held[k]), "cells": int(total[k])}
            for k in np.flatnonzero(held)}


# ---------------------------------------------------------------------------
# Island membership
# ---------------------------------------------------------------------------

def island_membership(grid, labels, continent_labels: Mapping[int, int],
                      crust=None, plate=None, realm=None) -> Dict[int, Dict[str, Any]]:
    """Which continent each island belongs to, if any.

    ``continent_labels`` maps a continent's label to its number. An island
    (any other landmass) belongs to its nearest continent when it lies on
    that continent's continental crust (the same connected piece of crust),
    or mostly on a plate under at least :data:`PLATE_SHARE` of the
    continent, or mostly in a realm that holds land on the continent.
    Returns label -> {"nearest", "distance_km", "member", "reasons"}.
    """
    from .coast_metrics import components
    from .sphere import jump_flood_distance
    labels = np.asarray(labels).astype(np.int64)
    if not continent_labels:
        return {}
    is_continent = np.isin(labels, list(continent_labels))
    distance, nearest = jump_flood_distance(grid, is_continent, labels=labels)
    area = np.asarray(grid.cell_area_km2, dtype=np.float64)
    if area.shape != labels.shape:
        area = np.broadcast_to(area, labels.shape)
    flat_area = area.reshape(-1)
    crust_piece = components(np.asarray(crust, dtype=bool)) if crust is not None else None
    values, cells, starts = cells_by_label(labels)
    own: Dict[int, Dict[str, set]] = {}
    for value, i in zip(values.tolist(), range(len(values))):
        if value not in continent_labels:
            continue
        flat = cells[starts[i]:starts[i + 1]]
        found = {"crust": set(), "plates": set(), "realms": set()}
        if crust_piece is not None:
            piece = crust_piece.reshape(-1)[flat]
            found["crust"] = set(np.unique(piece[piece >= 0]).tolist())
        if plate is not None:
            ids = np.asarray(plate).reshape(-1)[flat].astype(np.int64)
            weights = np.bincount(ids - ids.min(), weights=flat_area[flat])
            share = weights / max(float(weights.sum()), 1e-12)
            found["plates"] = {int(k + ids.min()) for k in np.flatnonzero(share >= PLATE_SHARE)}
        if realm is not None:
            held = np.asarray(realm).reshape(-1)[flat]
            found["realms"] = set(np.unique(held[held >= 0]).tolist())
        own[value] = found

    def majority(field, flat):
        ids = np.asarray(field).reshape(-1)[flat].astype(np.int64)
        ids = ids[ids >= 0]
        if ids.size == 0:
            return None
        found, counts = np.unique(ids, return_counts=True)
        return int(found[np.argmax(counts)])

    out = {}
    flat_distance, flat_nearest = distance.reshape(-1), nearest.reshape(-1)
    for value, i in zip(values.tolist(), range(len(values))):
        if value == 0 or value in continent_labels:
            continue
        flat = cells[starts[i]:starts[i + 1]]
        at = flat[int(np.argmin(flat_distance[flat]))]
        near = int(flat_nearest[at])
        reasons = []
        held = own.get(near, {})
        if crust_piece is not None:
            piece = crust_piece.reshape(-1)[flat]
            if held.get("crust") and set(np.unique(piece[piece >= 0]).tolist()) & held["crust"]:
                reasons.append("crust")
        if plate is not None and majority(plate, flat) in held.get("plates", ()):
            reasons.append("plate")
        if realm is not None:
            whose = majority(realm, flat)
            if whose is not None and whose in held.get("realms", ()):
                reasons.append("realm")
        out[value] = {"nearest": continent_labels[near],
                      "distance_km": round(float(flat_distance[at]), 1),
                      "member": bool(reasons), "reasons": reasons}
    return out


# ---------------------------------------------------------------------------
# A saved world's continents
# ---------------------------------------------------------------------------

class ContinentsUnavailable(Exception):
    """The world has no saved continent labels (made before continent maps)."""


def generation_digest(world_dir: str) -> str:
    """The content digest of the world's saved arrays: a continent map is
    out of date once it changes. Cached by the file's identity."""
    from .freshness import file_hash
    return file_hash(os.path.join(world_dir, "world_data.npz"))


def world_revision(world_dir: str) -> str:
    from .editable_terrain import revision_token
    return revision_token(world_dir)


_ANALYSES: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_ANALYSES_LOCK = threading.Lock()
_ANALYSES_KEPT = 4


def _analyse(world_dir: str, digest: str) -> Dict[str, Any]:
    from .flat_closer import sheet_for
    from .planar_grid import measuring
    # A flat world's continents are framed on its sheet, whoever asks
    # first (world/flat_closer.py).
    with measuring(sheet_for(world_dir)):
        return _analysed(world_dir, digest)


def _analysed(world_dir: str, digest: str) -> Dict[str, Any]:
    from .field_source import WorldFieldSource
    from .manifest import read_shared_json
    source = WorldFieldSource(world_dir)
    wanted = (LANDMASS_FIELD, "land", "continental_crust", "plate_id", "realm")
    fields = source.fields([name for name in wanted if name in source.available()])
    if LANDMASS_FIELD not in fields.files:
        raise ContinentsUnavailable(
            "This world was made before continent maps. Update it to this version first.")
    grid = source.frame.grid
    labels = np.asarray(fields[LANDMASS_FIELD])
    summary = read_shared_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    bounds = [row for row in summary.get("continent_bounds") or [] if isinstance(row, Mapping)]
    if not bounds and getattr(grid, "plane", False):
        # A flat world's summary lists its landmasses its own way.
        from .flat_closer import continent_bounds as sheet_bounds
        bounds = sheet_bounds(grid, labels, summary.get("landmasses") or [])
    continent_labels = {int(row["label"]): int(row["number"]) for row in bounds}
    membership = island_membership(
        grid, labels, continent_labels,
        crust=fields["continental_crust"] if "continental_crust" in fields.files else None,
        plate=fields["plate_id"] if "plate_id" in fields.files else None,
        realm=fields["realm"] if "realm" in fields.files else None)
    rows = summary.get("landmasses") or []
    if getattr(grid, "plane", False):
        from .flat_closer import landmass_rows
        rows = landmass_rows(rows)
    label_numbers = {label: number for number, label in number_labels(rows).items()}
    from .world_labels import current_names
    names = current_names(world_dir, summary).get("continents") or {}
    coast_cell = grid.cell_km if getattr(grid, "plane", False) else world_cell_km(grid)
    nearby: Dict[int, List[int]] = {}
    for island, entry in membership.items():
        if entry["distance_km"] <= NEARBY_ISLAND_KM + coast_cell:
            nearby.setdefault(entry["nearest"], []).append(island)
    open_edges = _open_sheet_edges(world_dir)
    continents = []
    for row in bounds:
        number, label = int(row["number"]), int(row["label"])
        frames = frame_landmass_levels(grid, labels, label, islands=nearby.get(number, ()),
                                       continents=list(continent_labels), open_edges=open_edges)
        seen = in_frame(grid, frames["standard"], labels)
        continents.append({"bounds": dict(row), "number": number, "label": label,
                           "name": names.get(f"L{number}"), "frames": frames,
                           "in_frame": seen})
    return {"grid": grid, "labels": labels, "continents": continents,
            "membership": membership, "label_numbers": label_numbers,
            "landmass_rows": rows, "digest": digest}


def analyse(world_dir: str) -> Dict[str, Any]:
    """Every continent of a saved world framed, with its islands; kept for
    the few worlds read last, keyed by the saved arrays' digest and the
    summary and registry (a rename can change just those files)."""
    from .freshness import input_stamp
    digest = generation_digest(world_dir)
    names_files = ("world_summary.json", "name_registry.json")
    key = (os.path.realpath(world_dir), digest, input_stamp(world_dir, names_files))
    with _ANALYSES_LOCK:
        if key in _ANALYSES:
            _ANALYSES.move_to_end(key)
            return _ANALYSES[key]
    result = _analyse(world_dir, digest)
    with _ANALYSES_LOCK:
        # A renamed or rebuilt world cannot use its previous full-grid analysis.
        for stale in [other for other in _ANALYSES if other[0] == key[0] and other != key]:
            del _ANALYSES[stale]
        _ANALYSES[key] = result
        while len(_ANALYSES) > _ANALYSES_KEPT:
            _ANALYSES.popitem(last=False)
    return result


def continent_at(world_dir: str, lat: float, lon: float, reach_km: float = 0.0
                 ) -> Optional[Dict[str, Any]]:
    """The continent a place lies on, for a map's breadcrumb: the continent
    whose land (or member island) holds most of the world cells within
    ``reach_km`` of it (the nearest cell's when none is land), as
    ``{"number", "name", "status"}``; None on the open sea, off any
    continent, or in a world made before continent maps."""
    try:
        analysis = analyse(world_dir)
    except ContinentsUnavailable:
        return None
    grid, labels = analysis["grid"], np.asarray(analysis["labels"])
    point = _unit_vectors(float(lat), float(lon))
    near = np.asarray(grid.xyz, dtype=float) @ point
    radius = max(float(getattr(grid, "radius_km", 6371.0)), 1.0)
    within = near >= math.cos(min(max(float(reach_km), 0.0) / radius, math.pi))
    if not within.any():
        within = near >= near.max()
    numbers = {int(row["label"]): int(row["number"]) for row in analysis["continents"]}
    for label, entry in analysis["membership"].items():
        if entry["member"]:
            numbers[int(label)] = int(entry["nearest"])
    held = labels[within].astype(np.int64)
    counts: Dict[int, int] = {}
    for value, count in zip(*np.unique(held[held > 0], return_counts=True)):
        number = numbers.get(int(value))
        if number is not None:
            counts[number] = counts.get(number, 0) + int(count)
    if not counts:
        return None
    number = max(counts, key=lambda key: (counts[key], -key))
    continent = _find(analysis, number)
    # Read, not written: a breadcrumb never writes the continent's record
    # (continent_record caches one for a continent not generated yet).
    from .manifest import read_json
    status = status_of(read_json(record_path(world_dir, number), None), analysis)
    return {"number": number, "name": continent["name"], "status": status}


def _landmass_entry(analysis, label: int) -> Dict[str, Any]:
    grid, labels = analysis["grid"], analysis["labels"]
    rows, cols = np.nonzero(labels == label)
    number = analysis["label_numbers"].get(label)
    return {"label": label, "number": number,
            "id": f"L{number}" if number is not None else None,
            **landmass_bounds(grid, rows, cols)}


def _island_views(analysis, continent) -> List[Dict[str, Any]]:
    """The member islands not wholly inside the continent's frame."""
    out = []
    seen = continent["in_frame"]
    for label, entry in sorted(analysis["membership"].items()):
        if not entry["member"] or entry["nearest"] != continent["number"]:
            continue
        held = seen.get(label)
        if held is not None and held["inside"] == held["cells"]:
            continue
        out.append({**_landmass_entry(analysis, label),
                    "in_frame": "partly" if held else "outside",
                    "distance_km": entry["distance_km"], "reasons": entry["reasons"]})
    out.sort(key=lambda row: (-row["area_km2"], row["label"]))
    return out


def _in_frame_rows(analysis, continent) -> List[Dict[str, Any]]:
    numbers = {c["label"]: c["number"] for c in analysis["continents"]}
    rows = []
    for label, held in sorted(continent["in_frame"].items()):
        entry = analysis["membership"].get(label)
        rows.append({"label": label, "number": analysis["label_numbers"].get(label),
                     "continent": numbers.get(label),
                     "whole": held["inside"] == held["cells"],
                     "member": label == continent["label"] or bool(
                         entry and entry["member"] and entry["nearest"] == continent["number"])})
    return rows


def solved_cells(cf: ContinentFrame) -> int:
    """Cells the level's tiles solve: each halo grown to whole parent blocks
    and the tile margin (world/continent_tiles.py)."""
    from .continent_tiles import MARGIN_BLOCKS
    f = max(1, int(cf.factor))
    total = 0
    for tile in cf.tiles:
        r0, r1, c0, c1 = tile["halo"]
        rows = -(-r1 // f) * f - (r0 // f) * f + 2 * MARGIN_BLOCKS * f
        cols = -(-c1 // f) * f - (c0 // f) * f + 2 * MARGIN_BLOCKS * f
        total += rows * cols
    return int(total)


def estimate(cf: ContinentFrame, workers: Optional[int] = None) -> Dict[str, Any]:
    """Size and time of building one level, whole and per tile (an
    estimate: see :data:`ESTIMATE_BASIS`). ``workers`` is how many tiles
    are built at once (default: as many as this machine runs now)."""
    tiles = max(len(cf.tiles), 1)
    if workers is None:
        from .continent_generation import worker_count
        workers = worker_count(len(cf.tiles))
    workers = max(1, int(workers))
    solve = solved_cells(cf) * SECONDS_PER_CELL
    rounds = math.ceil(tiles / workers)
    return {"cells": cf.cells, "tiles": len(cf.tiles), "workers": workers,
            "seconds": round(SECONDS_TO_READ_WORLD + solve / tiles * rounds, 1),
            "seconds_one_worker": round(SECONDS_TO_READ_WORLD + solve, 1),
            "seconds_per_tile": round(solve / tiles, 2),
            "disk_bytes": int(cf.cells * DISK_BYTES_PER_CELL),
            "peak_bytes": int(PEAK_BYTES_PER_WORKER * workers),
            "peak_bytes_per_tile": int(PEAK_BYTES_PER_WORKER),
            "estimated": True}


def record_path(world_dir: str, number: int) -> str:
    return os.path.join(world_dir, CACHE_DIR, str(int(number)), RECORD_NAME)


def build_record(world_dir: str, analysis, continent) -> Dict[str, Any]:
    """The continent's record as this world frames it, before anything is
    generated: a pure function of the saved world, so it is written again
    byte for byte when missing."""
    levels = {}
    for level in LEVEL_ORDER:
        cf = continent["frames"][level]
        levels[level] = {**cf.describe(),
                         "tiles": [{**tile, "digest": None} for tile in cf.tiles]}
    return {
        "schema_version": SCHEMA_VERSION,
        "algorithm": ALGORITHM,
        "world": {"generation_digest": analysis["digest"],
                  "revision": world_revision(world_dir)},
        "continent": {"number": continent["number"], "id": f"L{continent['number']}",
                      "label": continent["label"], "bounds": continent["bounds"]},
        "frame": frame_description(continent["frames"]["standard"]),
        "levels": levels,
        "landmasses_in_frame": _in_frame_rows(analysis, continent),
        "island_views": _island_views(analysis, continent),
        "status": "not_generated",
        "generated_levels": [],
    }


def status_of(stored: Optional[Mapping[str, Any]], analysis) -> str:
    """not_generated, partial (some tiles built, the rest to come: Generate
    carries on), generated or out_of_date, from a stored record."""
    if not isinstance(stored, Mapping) or stored.get("status") not in ("generated", "partial"):
        return "not_generated"
    from .continent_generation import TERRAIN_ALGORITHM
    world = stored.get("world") or {}
    if (world.get("generation_digest") != analysis["digest"]
            or stored.get("algorithm") != ALGORITHM
            or (stored.get("generation") or {}).get("algorithm") != TERRAIN_ALGORITHM):
        return "out_of_date"
    if _reframed(stored, analysis) or _round_strokes(stored, analysis):
        return "out_of_date"
    return str(stored["status"])


def _round_strokes(stored: Mapping[str, Any], analysis) -> bool:
    """Whether a flat world's generated continent laid its closer-map
    strokes on a sphere. Until eca734527 a stroke painted on a flat sheet's
    continent or region map was weighed in a globe's latitude and
    longitude, so a round brush lay as an ellipse; its tiles kept it. Only
    a continent that laid strokes then is marked (a tile's ``edits``); its
    Update lays the same strokes round (continent_sculpt.SHEET_STROKES)."""
    if not getattr(analysis.get("grid"), "plane", False):
        return False
    from .continent_sculpt import sheet_strokes_held
    tiles = [tile for level in (stored.get("levels") or {}).values()
             for tile in (level or {}).get("tiles") or ()]
    return sheet_strokes_held((stored.get("generation") or {}).get("sheet_strokes"), tiles)


#: The frame's place and size: what a continent generated on an older frame
#: no longer matches.
FRAME_GEOMETRY = ("lat0", "lon0", "x_min_km", "y_max_km", "width_km", "height_km")


def _reframed(stored: Mapping[str, Any], analysis) -> bool:
    """Whether a flat world's generated continent was framed differently
    from how the world frames it now. A flat sheet's frames stop at its
    ends since 2026-12-12 (:func:`_hold_to_sheet`); a continent generated
    before ran past them and streaked there. The algorithm's name stayed,
    so a globe's continents (never held) are not marked: only a frame that
    really moved is. Its Update builds it again on the new frame; what the
    author made there (strokes in latitude and longitude, names, places)
    is kept by the world, not the tiles."""
    if not getattr(analysis.get("grid"), "plane", False):
        return False
    number = (stored.get("continent") or {}).get("number")
    try:
        continent = _find(analysis, int(number))
    except (KeyError, TypeError, ValueError):
        return False
    now = frame_description(continent["frames"]["standard"])
    before = stored.get("frame") or {}
    return any(not _close(before.get(key), now.get(key)) for key in FRAME_GEOMETRY)


def _close(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(a)), abs(float(b)))
    return a == b


def missing_files(world_dir: str, number: int, stored: Mapping[str, Any]) -> int:
    """How many of the archives a generated continent's record lists are not
    on disk: its tiles' ground, water and surface, and its reach graph."""
    from .continent_generation import reaches_path, tile_path, water_path
    from .continent_surface import surface_path
    missing = 0
    for level in stored.get("generated_levels") or ():
        for tile in (stored.get("levels") or {}).get(level, {}).get("tiles") or []:
            tile_id = str(tile.get("id"))
            paths = [tile_path(world_dir, number, tile_id, level) if tile.get("digest") else None,
                     water_path(world_dir, number, tile_id, level)
                     if tile.get("water_digest") else None,
                     surface_path(world_dir, number, tile_id, level)
                     if tile.get("surface_digest") else None]
            missing += sum(1 for path in paths if path and not os.path.isfile(path))
        if ((stored.get("generation") or {}).get("reaches") or {}).get("digest") and not os.path.isfile(
                reaches_path(world_dir, number, level)):
            missing += 1
    return missing


def _find(analysis, number: int):
    for continent in analysis["continents"]:
        if continent["number"] == int(number):
            return continent
    raise KeyError(f"This world has no continent {number}")


#: Where a generated continent's status is kept by what decides it, among
#: the world's kept answers (world/kept_answers.py).
STATUS_KEPT = "continent-status.json"
_STATUSES: "OrderedDict[str, str]" = OrderedDict()
_STATUSES_KEPT = 64


def _status_token(world_dir: str, raw: bytes) -> str:
    """What a stored record's status is a function of: its bytes, the
    world's saved arrays and the running code."""
    import hashlib
    from .kept_answers import _code_revision
    digest = hashlib.sha256()
    for part in (_code_revision(), generation_digest(world_dir)):
        digest.update(str(part).encode("utf-8") + b"\0")
    digest.update(raw)
    return digest.hexdigest()


def _status_path(world_dir: str) -> str:
    from .kept_answers import KEPT_DIR
    return os.path.join(world_dir, KEPT_DIR, STATUS_KEPT)


def _kept_status(world_dir: str, token: str) -> Optional[str]:
    import json
    with _ANALYSES_LOCK:
        if token in _STATUSES:
            return _STATUSES[token]
    try:
        with open(_status_path(world_dir), "r", encoding="utf-8") as handle:
            kept = json.load(handle)
    except (OSError, ValueError):
        return None
    status = kept.get(token) if isinstance(kept, dict) else None
    if status not in ("generated", "partial", "out_of_date"):
        return None
    with _ANALYSES_LOCK:
        _STATUSES[token] = status
        while len(_STATUSES) > _STATUSES_KEPT:
            _STATUSES.popitem(last=False)
    return status


def _keep_status(world_dir: str, token: str, status: str) -> None:
    import json
    from .windows_safe import atomic_write_text
    with _ANALYSES_LOCK:
        _STATUSES[token] = status
        while len(_STATUSES) > _STATUSES_KEPT:
            _STATUSES.popitem(last=False)
    path = _status_path(world_dir)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            kept = json.load(handle)
        if not isinstance(kept, dict):
            kept = {}
    except (OSError, ValueError):
        kept = {}
    if kept.get(token) == status:
        return
    kept[token] = status
    # A few continents and their last few records are plenty.
    kept = dict(list(kept.items())[-32:])
    try:
        # Never makedirs: a world moved or put in the Trash meanwhile must
        # not be made again as a folder holding only this.
        try:
            os.mkdir(os.path.dirname(path))
        except FileExistsError:
            pass
        atomic_write_text(path, json.dumps(kept, separators=(",", ":")))
    except OSError:
        pass


def continent_record(world_dir: str, number: int) -> Dict[str, Any]:
    """The continent's record, written to its cache when missing or when the
    world it was framed from has changed and nothing was generated on it.

    A generated continent's status needs the world's whole analysis
    (:func:`analyse`, 1.5 s on a Full world), and every tile, label and
    description of the continent asks for it. The status is kept by what
    decides it (:func:`_status_token`), so a continent read again after the
    server let its analysis go (world/read_caches.py) does not analyse the
    world to say it is still generated."""
    import json
    from .manifest import atomic_write_json, read_json
    path = record_path(world_dir, number)
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
        held = json.loads(raw)
    except (OSError, ValueError):
        raw, held = None, None
    token = None
    if isinstance(held, Mapping) and held.get("status") in ("generated", "partial"):
        try:
            token = _status_token(world_dir, raw)
        except OSError:
            token = None
        status = _kept_status(world_dir, token) if token is not None else None
        if status is not None:
            if status == "generated" and missing_files(world_dir, number, held):
                status = "partial"
            return {**held, "status": status}
    analysis = analyse(world_dir)
    continent = _find(analysis, number)
    stored = read_json(path, None)
    status = status_of(stored, analysis)
    if status != "not_generated":
        if token is not None and stored == held:
            _keep_status(world_dir, token, status)
        # Generated work is never written over here: generation updates it
        # (world/continent_generation.py), and Delete moves it to the Trash.
        if status == "generated" and missing_files(world_dir, number, stored):
            # Some of its tiles were removed (the cache limit, a cleanup):
            # Generate builds those again and keeps the rest.
            status = "partial"
        return {**stored, "status": status}
    record = build_record(world_dir, analysis, continent)
    if stored != record:
        try:
            atomic_write_json(path, record)
        except OSError:
            # A world folder that cannot be written (a kept version on a
            # read-only disk) still answers; the record is derived.
            pass
    return record


def list_continents(world_dir: str) -> Dict[str, Any]:
    """Every continent: number, name, area, bounds, frame size per level
    with its estimate, status and island-view candidates."""
    from .continent_detail import summary as detail_summary
    from .continent_generation import WORKER_BYTES, tile_workers
    from .job_costs import continent_cost, machine_room
    analysis = analyse(world_dir)
    # The machine's spare room is read once for the whole list.
    room = machine_room()
    machine = tile_workers(1 << 20, WORKER_BYTES, *room)
    out = []
    for continent in analysis["continents"]:
        record = continent_record(world_dir, continent["number"])
        generation = record.get("generation") or {}
        levels = {}
        for level in LEVEL_ORDER:
            cf = continent["frames"][level]
            levels[level] = {**cf.describe(),
                             "estimate": estimate(cf, min(machine, max(1, len(cf.tiles))))}
            if level == "standard":
                levels[level]["cost"] = continent_cost(solved_cells(cf), len(cf.tiles), room=room)
            if level in (record.get("generated_levels") or ()) and generation.get("measured"):
                # Built: what it took, in place of the estimate.
                levels[level]["measured"] = {**generation["measured"],
                                             "timings": generation.get("timings")}
        out.append({"number": continent["number"], "id": f"L{continent['number']}",
                    "name": continent["name"],
                    "area_km2": continent["bounds"]["area_km2"],
                    "bounds": continent["bounds"],
                    "frame": record["frame"],
                    "levels": levels,
                    "status": record["status"],
                    # Its Fine and Finest tiles, built where the author
                    # looked (world/continent_detail.py).
                    "detail": detail_summary(world_dir, continent["number"], record),
                    "landmasses_in_frame": len(continent["in_frame"]),
                    "island_views": record["island_views"]})
    return {"schema_version": SCHEMA_VERSION, "algorithm": ALGORITHM,
            "generation_digest": analysis["digest"],
            "estimate_basis": ESTIMATE_BASIS, "continents": out}
