"""Borders and roads on a continent's fine ground (docs/continent-maps.md,
phase C6: the places pass).

Runs once a continent's surface is classified (world/continent_generation.py)
and keeps ``standard/places.npz`` (each fine cell's realm, state and county)
and ``standard/places.json`` (the routes, their river crossings and the
border lines) beside the tiles. The rule is the child maps' own
(world/regional_refinement_places.py): the world decides *what* and *where
to within a cell*, the fine ground decides the exact line.

* **Realm, state and county borders.** A fine cell whose world cell and the
  eight round it hold one realm keeps it, and so does the fine cell nearest
  each world cell's centre. In the band of world cells along a border the
  realms grow from those cores over the fine ground at a cost that is high
  on crests and across rivers (``refine_realms``' terms), so where two fronts
  meet is where the ground divides them; a fine cell takes only a realm its
  world cell or a neighbour holds, so a border moves at most one world cell.
  A realm that gained or lost more than ``AREA_TOLERANCE`` of its ground
  gives back its farthest-grown cells until it is within it. States then
  settle the same way inside their fine realm, and counties inside their
  fine state, so the three nest and share their lines.
* **Roads, railways and sea lanes.** Every world route on the frame is laid
  again between the same two places: a town at its fine site (world/
  continent_places.py), or the point where the world's route leaves the
  frame. A road takes the world's road cost on the fine ground within a
  corridor of the world's line (``refine_roads``), and where it crosses a
  river it fords, bridges or takes a ferry by the river's width as a region
  map's roads do (world/region_peoples.py ``crossing_kind``). A sea lane
  keeps to the fine sea between its harbours. A railway keeps the line its
  author drew: alignment is evidence, as on child maps.

The world is only read; the record is a derived cache, rebuilt the same way
from the same tiles and world files.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

#: Names the rules below; a change lays every continent's borders and roads
#: again on the tiles already built.
PLACES_ALGORITHM = "continent-places-1"
SCHEMA_VERSION = 1
ARCHIVE_NAME = "places.npz"
RECORD_NAME = "places.json"
#: The world's files the borders and routes are read from; a change to any
#: lays them again.
DEPENDENCIES = ("world_summary.json", "world_features.geojson", "transport_source.json",
                "provinces.npz", "divisions.npz", "world_lore.json")
#: The division levels, finest last; each settles inside the one before.
LEVELS = ("realm", "state", "county")
#: A realm's fine land stays within this share of its world cells' land on
#: the frame.
AREA_TOLERANCE = 0.02
#: A border cell is on a crest at this crest strength (as
#: regional_refinement_places.realm_agreement counts it).
CREST_LINE = 0.5
#: A sea lane's cost per km on land near its harbours, against 1 at sea.
SEA_LANE_LAND_COST = 200.0
#: A route's rank on the continent, by the world's road rank, and the rank
#: a region map's crossing rule reads it as (world/region_peoples.py).
CROSSING_RANK = {"trunk": "main_road", "spur": "road", "track": "track"}
#: Border lines are simplified to this many fine cells.
LINE_TOLERANCE_CELLS = 0.35
#: No label (a cell nothing reached), and the world's sea, in the world's
#: division rasters as read here.
NONE = -32768
SEA = -32767

STEPS8 = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))

_LOCK = threading.Lock()
_BUILDING: Dict[tuple, threading.Lock] = {}
_CACHE: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
_KEPT = 4


def archive_path(world_dir: str, number: int) -> str:
    from .continent_generation import LEVEL, continent_dir
    return os.path.join(continent_dir(world_dir, number), LEVEL, ARCHIVE_NAME)


def record_path(world_dir: str, number: int) -> str:
    from .continent_generation import LEVEL, continent_dir
    return os.path.join(continent_dir(world_dir, number), LEVEL, RECORD_NAME)


def places_key(world_dir: str, record: Mapping[str, Any]) -> str:
    """What the borders and routes are laid from: the rules, the world's
    inputs, every tile's ground and water and the world's files they read."""
    from .continent_generation import LEVEL
    from .freshness import file_hash
    tiles = [(t.get("id"), t.get("digest"), t.get("water_digest"))
             for t in ((record.get("levels") or {}).get(LEVEL) or {}).get("tiles") or []]
    files = []
    for name in DEPENDENCIES:
        path = os.path.join(world_dir, name)
        files.append((name, file_hash(path) if os.path.isfile(path) else None))
    text = json.dumps([PLACES_ALGORITHM, (record.get("generation") or {}).get("inputs"),
                       tiles, files], sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def held(world_dir: str, number: int, record: Mapping[str, Any]) -> bool:
    """Whether the record's borders and routes are on disk, laid from what
    the continent and the world hold now."""
    from .continent_generation import file_digest
    places = (record.get("generation") or {}).get("places") or {}
    return (places.get("algorithm") == PLACES_ALGORITHM
            and places.get("key") == places_key(world_dir, record)
            and bool(places.get("digest"))
            and file_digest(archive_path(world_dir, number)) == places["digest"]
            and file_digest(record_path(world_dir, number)) == places.get("record_digest"))


# ---------------------------------------------------------------------------
# Borders
# ---------------------------------------------------------------------------

def _world_cells(frame, grid_shape) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Each fine cell's world row and column, and how far its centre lies
    from its world cell's centre (in world cells, east-west shrunk by the
    latitude)."""
    from .continent_tiles import WorldCrop
    gh, gw = (int(v) for v in grid_shape)
    crop = WorldCrop(gh, gw, 1.0, 0, gh, 0, gw, {})
    lat = np.nan_to_num(np.asarray(frame.lat_deg, dtype=np.float64))
    lon = np.nan_to_num(np.asarray(frame.lon_deg, dtype=np.float64))
    row, col = crop.cell_of(lat, lon)
    fy, fx = crop.local(lat, lon)
    off = np.hypot(fy - row, (np.mod(fx - col + 0.5 * gw, gw) - 0.5 * gw)
                   * np.cos(np.radians(lat)))
    return row.astype(np.int64), col.astype(np.int64), off


def _centres(world_index: np.ndarray, off: np.ndarray, usable: np.ndarray) -> np.ndarray:
    """The usable fine cell nearest each world cell's centre."""
    flat = np.flatnonzero(usable.ravel())
    out = np.zeros(usable.shape, dtype=bool)
    if not flat.size:
        return out
    keys = world_index.ravel()[flat]
    order = np.lexsort((flat, off.ravel()[flat], keys))
    first = np.ones(order.size, dtype=bool)
    first[1:] = keys[order][1:] != keys[order][:-1]
    out.ravel()[flat[order[first]]] = True
    return out


def _neighbour_label(labels: np.ndarray, row: np.ndarray, col: np.ndarray,
                     dy: int, dx: int) -> np.ndarray:
    gh, gw = labels.shape
    return labels[np.clip(row + dy, 0, gh - 1), np.mod(col + dx, gw)]


def grow(home: np.ndarray, candidates: np.ndarray, band: np.ndarray, cost: np.ndarray,
         cell_km: float) -> Tuple[np.ndarray, np.ndarray]:
    """Labels grown from every cell outside ``band`` over the band cells
    (flat indices) at least cost, 8-connected: each band cell takes the
    label that reaches it cheapest among its ``candidates`` (one row per
    band cell). Returns each band cell's label (``NONE`` if none reached it)
    and cost.

    The cheapest reach is relaxed over the band in whole sweeps, each of the
    eight steps at once, until no cell is reached more cheaply: the fixed
    point a least-cost spread (``refine_realms``) settles on, in a few dozen
    vectorised sweeps rather than one heap step per cell. A cell outside
    the band whose ``home`` is ``NONE`` grows nothing."""
    h, w = home.shape
    flat_cost = np.asarray(cost, dtype=np.float64).ravel()
    passable = np.isfinite(flat_cost)
    owner = np.where(passable, home.ravel(), NONE).astype(np.int32)
    owner[band] = NONE
    dist = np.where(owner != NONE, 0.0, np.inf)
    rows, cols = np.divmod(band, w)
    steps = []
    for dy, dx in STEPS8:
        r, c = rows + dy, cols + dx
        ok = (r >= 0) & (r < h) & (c >= 0) & (c < w)
        at = np.flatnonzero(ok)
        nb = r[at] * w + c[at]
        keep = passable[nb] & passable[band[at]]
        at, nb = at[keep], nb[keep]
        length = cell_km * (math.sqrt(2.0) if dy and dx else 1.0)
        steps.append((at, nb, length * 0.5 * (flat_cost[band[at]] + flat_cost[nb])))
    while True:
        changed = False
        for at, nb, weight in steps:
            reach = dist[nb] + weight
            target = band[at]
            better = reach < dist[target]
            if not better.any():
                continue
            pick = np.flatnonzero(better)
            label = owner[nb[pick]]
            allowed = (candidates[at[pick]] == label[:, None]).any(axis=1)
            pick, label = pick[allowed], label[allowed]
            if not pick.size:
                continue
            dist[target[pick]] = reach[pick]
            owner[target[pick]] = label
            changed = True
        if not changed:
            break
    return owner[band], dist[band]


def _parents(child: np.ndarray, parent: np.ndarray, land: np.ndarray) -> Dict[int, int]:
    """Each child division's parent: the one most of its world land lies in."""
    mask = land & (child >= 0)
    if not mask.any():
        return {}
    pairs, counts = np.unique(np.stack([child[mask], parent[mask]]), axis=1, return_counts=True)
    out: Dict[int, Tuple[int, int]] = {}
    for (c, p), n in zip(pairs.T.tolist(), counts.tolist()):
        if c not in out or n > out[c][1] or (n == out[c][1] and p < out[c][0]):
            out[c] = (p, n)
    return {c: p for c, (p, _n) in out.items()}


def _give_back(labels: np.ndarray, home: np.ndarray, dist: np.ndarray, band: np.ndarray,
               usable: np.ndarray) -> Dict[str, Any]:
    """A realm that gained or lost more than ``AREA_TOLERANCE`` of its world
    ground gives back its farthest-grown band cells (or takes back its own)
    until it is within it. Every step moves a cell to its world realm, so
    the loop ends at worst at the world's own realms."""
    flat = labels.ravel()
    home_flat = home.ravel()
    on = usable.ravel()[band]
    cells, cost = band[on], dist[on]
    reverted = 0
    for _round in range(16):
        held_now = flat[usable.ravel()]
        values = np.unique(home_flat[usable.ravel()])
        values = values[values >= 0]
        home_count = {int(v): int(np.count_nonzero(home_flat[usable.ravel()] == v)) for v in values}
        now = {int(v): int(np.count_nonzero(held_now == v)) for v in values}
        out = [(abs(now[v] - n) - AREA_TOLERANCE * n, v) for v, n in home_count.items()
               if abs(now[v] - n) > AREA_TOLERANCE * n]
        if not out:
            break
        for _excess, value in sorted(out, reverse=True):
            n = home_count[value]
            surplus = int(np.count_nonzero(flat[usable.ravel()] == value)) - n
            need = abs(surplus) - int(AREA_TOLERANCE * n * 0.5)
            if need <= 0:
                continue
            if surplus > 0:
                moved = (flat[cells] == value) & (home_flat[cells] != value)
            else:
                moved = (home_flat[cells] == value) & (flat[cells] != value)
            pick = np.flatnonzero(moved)
            pick = pick[np.lexsort((cells[pick], -cost[pick]))][:need]
            flat[cells[pick]] = home_flat[cells[pick]]
            reverted += int(pick.size)
    return {"cells_given_back": reverted}


def settle(world: Mapping[str, np.ndarray], frame, fields: Mapping[str, np.ndarray],
           inside: np.ndarray, factor: int) -> Dict[str, Any]:
    """Each fine cell's realm, state and county (``-1``: none) on the frame,
    with what the settling measured. ``world`` holds the world's ``realm``,
    ``state`` and ``county`` rasters (any may be missing) and its ``land``."""
    from .regional_refinement_places import (BORDER_RIDGE_COST, BORDER_RIVER_COST,
                                             crest_strength)
    started = time.perf_counter()
    shape = (frame.h, frame.w)
    land = np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields.get("lake", np.zeros(shape, dtype=bool)), dtype=bool) & land
    river = np.asarray(fields.get("is_river", np.zeros(shape, dtype=bool)), dtype=bool) & land
    drainage = np.asarray(fields.get("drainage_km2", np.zeros(shape)), dtype=np.float64)
    z = np.asarray(fields["elevation"], dtype=np.float64)
    usable = land & ~lake & np.asarray(inside, dtype=bool)
    world_land = np.asarray(world["land"], dtype=bool)
    grid_shape = world_land.shape
    wrow, wcol, off = _world_cells(frame, grid_shape)
    world_index = wrow * grid_shape[1] + wcol
    # Fine land the world calls sea (its finer coast) has no division of
    # its own: the divisions beside it grow over it, and the areas are
    # held on the fine land of the world's own land cells.
    counted = usable & world_land[wrow, wcol]
    centre = _centres(world_index, off, counted)
    crest = crest_strength(z, land, factor)
    size = np.zeros(shape)
    if river.any():
        smallest = max(float(drainage[river].min()), 1e-6)
        size = np.where(river, np.clip(np.log10(np.maximum(drainage, smallest) / smallest)
                                       / 2.0 + 0.5, 0.5, 1.0), 0.0)
    cost = np.where(usable, 1.0 + BORDER_RIDGE_COST * crest + BORDER_RIVER_COST * size, np.inf)
    barrier = (crest >= CREST_LINE) | river
    out: Dict[str, np.ndarray] = {}
    measured: Dict[str, Any] = {}
    areas: Dict[str, Any] = {"realms": [], "largest_change": 0.0}
    parent_name = None
    for level in LEVELS:
        labels_world = world.get(level)
        if labels_world is None or np.shape(labels_world) != grid_shape:
            out[level] = np.full(shape, -1, dtype=np.int16)
            parent_name = None
            continue
        labels_world = np.where(world_land, np.asarray(labels_world, dtype=np.int64), SEA)
        home = labels_world[wrow, wcol]
        uniform = np.ones(shape, dtype=bool)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                uniform &= _neighbour_label(labels_world, wrow, wcol, dy, dx) == home
        parent_of = None
        if parent_name is not None:
            parent_world = np.where(world_land, np.asarray(world[parent_name], dtype=np.int64), SEA)
            parent_of = _parents(labels_world, parent_world, world_land)
            # Where the level above moved, this one settles again.
            uniform &= out[parent_name] == parent_world[wrow, wcol]
        band_mask = usable & ~uniform & ~centre
        band = np.flatnonzero(band_mask.ravel())
        candidates = np.empty((band.size, 9), dtype=np.int32)
        brow, bcol = wrow.ravel()[band], wcol.ravel()[band]
        k = 0
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                candidates[:, k] = _neighbour_label(labels_world, brow, bcol, dy, dx)
                k += 1
        candidates[candidates == SEA] = NONE
        if parent_of is not None and band.size:
            # A cell takes only a division of the realm (or state) it now
            # lies in; undivided ground (-1) lies in any.
            lookup = np.full(int(max(labels_world.max(), 0)) + 2, -2, dtype=np.int64)
            for child, parent in parent_of.items():
                lookup[child] = parent
            fine_parent = out[parent_name].ravel()[band].astype(np.int64)
            fits = (candidates < 0) | (lookup[np.maximum(candidates, 0)] == fine_parent[:, None])
            candidates = np.where(fits, candidates, NONE)
        home = np.where(home == SEA, NONE, home)
        labels = np.where(land, home, -1).astype(np.int64)
        grown, dist = grow(labels, candidates, band, cost, float(frame.cell_km))
        # A band cell no front reached keeps its world division when it
        # still fits, else the first that does.
        fallback = np.where((candidates == home.ravel()[band][:, None]).any(axis=1),
                            home.ravel()[band], NONE)
        first = candidates.max(axis=1, initial=NONE)
        fallback = np.where(fallback == NONE, first, fallback)
        labels.ravel()[band] = np.where(grown == NONE, fallback, grown)
        labels[labels == NONE] = -1
        info: Dict[str, Any] = {"band_cells": int(band.size),
                                "unreached_cells": int(np.count_nonzero(grown == NONE))}
        if level == "realm":
            info.update(_give_back(labels, home, np.where(np.isfinite(dist), dist, 0.0), band,
                                   counted))
            areas = realm_areas(labels, home, counted, float(frame.cell_km))
        info.update(border_shares(np.where(land & (home != NONE), home, -1), labels, barrier,
                                  usable))
        measured[level] = info
        out[level] = labels.astype(np.int16)
        parent_name = level
    measured["areas"] = areas
    measured["seconds"] = round(time.perf_counter() - started, 3)
    return {"labels": out, "measured": measured, "barrier": barrier, "usable": usable}


def _border_cells(owner: np.ndarray, ground: np.ndarray) -> np.ndarray:
    from .regional_refinement_places import _borders
    return _borders(np.where(ground, owner, -1), ground) & ground


def border_shares(before: np.ndarray, after: np.ndarray, barrier: np.ndarray,
                  usable: np.ndarray) -> Dict[str, Any]:
    """The share of border cells on a crest or a river, for the world's
    borders read cell by cell and for the settled ones, and the share of
    all land that is one (what a border drawn anywhere would score)."""
    out: Dict[str, Any] = {"chance_on_crest_or_river": round(float(barrier[usable].mean()), 3)
                           if usable.any() else None}
    for name, owner in (("world", before), ("settled", after)):
        border = _border_cells(owner, usable)
        out[f"{name}_border_cells"] = int(border.sum())
        out[f"{name}_on_crest_or_river"] = (round(float(barrier[border].mean()), 3)
                                            if border.any() else None)
    return out


def realm_areas(settled: np.ndarray, home: np.ndarray, usable: np.ndarray,
                cell_km: float) -> Dict[str, Any]:
    """Each realm's fine land, settled against its world cells' fine land."""
    rows = []
    for value in np.unique(home[usable]).tolist():
        if value < 0:
            continue
        world_km2 = float(np.count_nonzero(home[usable] == value)) * cell_km * cell_km
        settled_km2 = float(np.count_nonzero(settled[usable] == value)) * cell_km * cell_km
        rows.append({"realm": int(value), "world_km2": round(world_km2, 1),
                     "settled_km2": round(settled_km2, 1),
                     "change": round(settled_km2 / world_km2 - 1.0, 4) if world_km2 else None})
    worst = max((abs(r["change"]) for r in rows if r["change"] is not None), default=0.0)
    return {"realms": rows, "largest_change": round(worst, 4)}


def border_lines(labels: np.ndarray, ground: np.ndarray) -> List[List[List[float]]]:
    """The borders between divisions on land, as lines through fine cell
    centres in (row, column), each traced once (from its lower-numbered
    side) and cut where the land meets the sea."""
    import contourpy
    from .regional_refinement_places import _simplify_line
    labels = np.where(ground, labels, -1)
    out: List[List[List[float]]] = []
    for value in np.unique(labels[ground]).tolist():
        rows, cols = np.nonzero(labels == value)
        r0, r1 = max(int(rows.min()) - 1, 0), min(int(rows.max()) + 2, labels.shape[0])
        c0, c1 = max(int(cols.min()) - 1, 0), min(int(cols.max()) + 2, labels.shape[1])
        part = labels[r0:r1, c0:c1]
        # Only against higher-numbered divisions: each border once.
        mask = ~ground[r0:r1, c0:c1] | (part < value)
        if not (part > value).any():
            continue
        share = np.ma.array((part == value).astype(float), mask=mask)
        for line in contourpy.contour_generator(z=share).lines(0.5):
            if len(line) < 2:
                continue
            points = [(float(y) + r0, float(x) + c0) for x, y in line]
            simple = _simplify_line(points, LINE_TOLERANCE_CELLS)
            if len(simple) >= 2:
                out.append([[round(r, 2), round(c, 2)] for r, c in simple])
    return out


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

#: The world's route categories laid again, and the kind of route each is.
ROUTE_CATEGORIES = {"roads": "road", "railways": "railway", "sea_lanes": "sea_lane",
                    "river_services": "river_service"}


def _fine_point(frame, lat: float, lon: float) -> Tuple[float, float]:
    """A latitude/longitude as continuous fine (row, col); cell k spans [k, k+1)."""
    x, y = frame.forward_km(np.array([float(lat)]), np.array([float(lon)]))
    return (float((frame.y_max_km - y[0]) / frame.cell_km),
            float((x[0] - frame.x_min_km) / frame.cell_km))


def _unwrapped(points: Sequence[Tuple[float, float]], frame) -> List[Tuple[float, float]]:
    """A line's fine points kept continuous on a sheet that wraps (a ring's
    length, a doughnut's both ways). The frame puts every point within half
    a turn of its centre, so two neighbours either side of the turn's far
    point land a whole circumference apart; clipped, that jump was a piece
    from one edge of the frame to the other, a straight line across the sea
    (Hishima's stripes, 2026-12-12). Each point is moved by whole turns to
    the copy nearest the point before it."""
    sheet = getattr(frame, "sheet", None)
    if sheet is None or not points:
        return list(points)
    turns = (float(sheet.height_km) / frame.cell_km if getattr(sheet, "wraps_y", False) else None,
             float(sheet.width_km) / frame.cell_km if getattr(sheet, "wraps", False) else None)
    out = [tuple(points[0])]
    for point in points[1:]:
        moved = list(point)
        for axis, turn in enumerate(turns):
            if turn:
                moved[axis] -= turn * round((moved[axis] - out[-1][axis]) / turn)
        out.append((moved[0], moved[1]))
    return out


def _lonlat(frame, row: float, col: float) -> List[float]:
    x = frame.x_min_km + col * frame.cell_km
    y = frame.y_max_km - row * frame.cell_km
    lat, lon = frame.inverse_km(np.array([x]), np.array([y]))
    return [round(float(lon[0]), 5), round(float(lat[0]), 5)]


def _fraction(frame, row: float, col: float) -> List[float]:
    return [round(col / frame.w, 6), round(row / frame.h, 6)]


def crossings(path: Sequence[Tuple[float, float]], river: np.ndarray, water: np.ndarray,
              width_m: np.ndarray, discharge: np.ndarray, rank: str,
              kind: str) -> List[Dict[str, Any]]:
    """Where a laid route crosses a river or open water, sampled every half
    cell along it: a river by its width (a region map's rule), water by
    ferry. A railway bridges every river and a sea lane crosses none."""
    from .region_peoples import crossing_kind
    if kind in ("sea_lane", "river_service") or len(path) < 2:
        return []
    height, width = river.shape
    cells: List[int] = []
    for (ay, ax), (by, bx) in zip(path[:-1], path[1:]):
        steps = max(1, int(math.ceil(2.0 * math.hypot(by - ay, bx - ax))))
        for k in range(steps + 1):
            row = int(min(max(ay + (by - ay) * k / steps, 0), height - 1))
            col = int(min(max(ax + (bx - ax) * k / steps, 0), width - 1))
            cell = row * width + col
            if not cells or cells[-1] != cell:
                cells.append(cell)
    flat_river, flat_water = river.ravel(), water.ravel()
    flat_width = width_m.ravel()
    out = []
    run: List[int] = []
    run_kind = None
    # The route's own ends stand on their towns: water under them is a
    # harbour, not a crossing.
    for index, cell in enumerate(cells + [-1]):
        here = None
        if 0 < index < len(cells) - 1:
            here = "water" if flat_water[cell] else "river" if flat_river[cell] else None
        if here is not None and here == run_kind:
            run.append(cell)
            continue
        if run:
            if run_kind == "water":
                if kind == "road":
                    at = run[len(run) // 2]
                    out.append({"kind": "ferry", "cell": divmod(at, width)})
            else:
                widest = max(run, key=lambda q: (flat_width[q], q))
                w_m = float(flat_width[widest])
                crossing = "bridge" if kind == "railway" else crossing_kind(
                    w_m, CROSSING_RANK.get(rank, "road"))
                out.append({"kind": crossing, "cell": divmod(widest, width),
                            "river_width_m": round(w_m, 1),
                            "discharge_m3s": round(float(discharge.ravel()[widest]), 2)})
        run = [cell] if here is not None else []
        run_kind = here
    return out


def lay_routes(routes: Sequence[Mapping[str, Any]], frame, fields: Mapping[str, np.ndarray],
               sites: Mapping[str, Mapping[str, Any]], factor: int) -> Dict[str, Any]:
    """The world's routes on the frame, laid again on the fine ground between
    the same places. ``sites`` maps a settlement's id to its fine ``cell``
    and the world cell it stands for (``origin``, fine row and column)."""
    from . import regional_refinement_places as rp
    from .route_kinds import ROAD_KIND_RANK
    started = time.perf_counter()
    height, width = frame.h, frame.w
    km = float(frame.cell_km)
    land = np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields.get("lake", np.zeros(land.shape, dtype=bool)), dtype=bool) & land
    river = np.asarray(fields.get("is_river", np.zeros(land.shape, dtype=bool)), dtype=bool) \
        & land & ~lake
    z = np.asarray(fields["elevation"], dtype=np.float64)
    discharge = np.maximum(np.asarray(fields.get("discharge_mean_m3s", np.zeros(land.shape)),
                                      dtype=np.float64), 0.0)
    river_width = np.where(river, np.maximum(4.0 * np.sqrt(discharge), 3.0), 0.0)
    dx_km = np.full(height, km)
    road_cost = rp.road_cost(z, land, lake, river, km, dx_km)
    water = ~land | lake
    sea_cost = np.where(water, 1.0, SEA_LANE_LAND_COST)
    corridor_km = rp.ROAD_CORRIDOR_CELLS * factor * km
    site_cells = {str(key): ((float(site["cell"][0]) + 0.5, float(site["cell"][1]) + 0.5),
                             tuple(site["origin"])) for key, site in sites.items()}
    laid: List[Dict[str, Any]] = []
    marks: List[Dict[str, Any]] = []
    for route in routes:
        kind = ROUTE_CATEGORIES.get(str(route.get("category")))
        if kind is None:
            continue
        endpoints = [str(value) for value in route.get("endpoints") or []]
        lines = rp._joined_at_seam(route.get("segments") or route.get("lines") or [])
        road_kind = str(route.get("kind") or "spur")
        rank = ("railway" if kind == "railway" else "sea_lane" if kind == "sea_lane"
                else "river_service" if kind == "river_service"
                else ROAD_KIND_RANK.get(road_kind, "spur"))
        for line_index, line in enumerate(lines):
            points = _unwrapped([_fine_point(frame, lat, lon) for lon, lat in line], frame)
            for piece, start_rim, end_rim in rp._clip_pieces(points, height, width):
                if kind in ("railway", "river_service"):
                    # Alignment is evidence: the author's line, as drawn.
                    _cost, length = rp._line_cost(road_cost, piece, km, dx_km)
                    path, ends = piece, ("rim" if start_rim else "line",
                                         "rim" if end_rim else "line")
                    measures = {"length_km": round(length, 1), "world_length_km": round(length, 1),
                                "cost_ratio": 1.0, "max_offset_km": 0.0, "world_line_kept": True}
                else:
                    routed = rp._route_piece(
                        piece, start_rim, end_rim, line, endpoints, line_index, len(lines),
                        site_cells, sea_cost if kind == "sea_lane" else road_cost, land,
                        km, dx_km, corridor_km, factor, height, width)
                    if routed is None:
                        continue
                    path, ends, measures = routed
                route_id = str(route.get("id"))
                piece_index = sum(1 for row in laid if row["id"] == route_id)
                for crossing in crossings(path, river, water, river_width, discharge, rank, kind):
                    r, c = crossing.pop("cell")
                    lon, lat = _lonlat(frame, r + 0.5, c + 0.5)
                    marks.append({"id": f"x{len(marks) + 1}", "route": route_id,
                                  "piece": piece_index, **crossing,
                                  "at": _fraction(frame, r + 0.5, c + 0.5), "lat": lat, "lon": lon})
                laid.append({
                    "id": route_id, "piece": piece_index,
                    "name": str(route.get("name") or ""), "category": route.get("category"),
                    "kind": road_kind, "rank": rank, "endpoints": endpoints,
                    "from": ends[0], "to": ends[1],
                    "path": [_fraction(frame, y, x) for y, x in path], **measures,
                })
    return {"routes": laid, "crossings": marks,
            "seconds": round(time.perf_counter() - started, 3)}


def connections(laid: Sequence[Mapping[str, Any]], routes: Sequence[Mapping[str, Any]],
                sites: Mapping[str, Any]) -> Dict[str, Any]:
    """Every world route's ends that lie on the frame, and whether the laid
    route reaches each: an end at a town on the frame must be laid to it."""
    wanted = 0
    joined = 0
    open_ends: List[str] = []
    reached: Dict[str, set] = {}
    for row in laid:
        reached.setdefault(row["id"], set()).update({row["from"], row["to"]})
    for route in routes:
        if route.get("category") not in ROUTE_CATEGORIES or route.get("category") in ("railways", "river_services"):
            continue
        route_id = str(route.get("id"))
        for end in route.get("endpoints") or []:
            if str(end) not in sites:
                continue
            wanted += 1
            if str(end) in reached.get(route_id, set()):
                joined += 1
            else:
                open_ends.append(f"{route_id}:{end}")
    return {"ends_on_frame": wanted, "ends_joined": joined, "open_ends": open_ends[:20]}


# ---------------------------------------------------------------------------
# Building and reading
# ---------------------------------------------------------------------------

def _world_divisions(world_dir: str) -> Dict[str, Optional[np.ndarray]]:
    from .divisions import read_rasters
    from .provinces import read_raster
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        out = {"land": np.asarray(data["land"], dtype=bool),
               "realm": np.asarray(data["realm"]) if "realm" in data.files else None}
    out["state"] = read_raster(world_dir)
    out["county"] = read_rasters(world_dir).get("level2")
    return out


def build(world_dir: str, number: int, record: Optional[Mapping[str, Any]] = None
          ) -> Dict[str, Any]:
    """Lay continent ``number``'s borders and routes on its fine ground and
    keep them; returns what the continent's record keeps of them."""
    from .continent_features import load_sheet
    from .continent_generation import write_archive
    from .continent_places import places as world_places
    from .continents import continent_record
    from .lore_map import build_lore_overlay
    from .manifest import atomic_write_json
    started = time.perf_counter()
    world_dir = os.path.realpath(world_dir)
    record = record if record is not None else continent_record(world_dir, number)
    key = places_key(world_dir, record)
    sheet = load_sheet(world_dir, number, settled=False)
    frame, fields, cf = sheet["frame"], sheet["fields"], sheet["cf"]
    factor = int(cf.factor)
    world = _world_divisions(world_dir)
    inside = np.asarray(sheet["inside"], dtype=bool)
    from .config import load_saved_config
    from .manifest import read_json
    from .ringworld import saved_airless
    space = saved_airless(world_dir, load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}) or {})[0])
    if space is not None:
        # A ring's strip beyond its field, read cell by world cell as its
        # climate is (world/continent_climate.py): no realm rules it.
        wrow, wcol, _off = _world_cells(frame, space.shape)
        inside = inside & ~space[wrow, wcol]
    divisions = settle(world, frame, fields, inside, factor)
    try:
        overlay = build_lore_overlay(world_dir, prepare=False)
    except (FileNotFoundError, OSError, ValueError):
        overlay = {"features": [], "routes": []}
    sheet["fields"] = {**fields, "realm": divisions["labels"]["realm"]}
    placed = world_places(world_dir, sheet, overlay=overlay)
    grid = sheet["analysis"]["grid"]
    sites = {}
    for place in placed:
        if "world_cell" not in place:
            continue
        wr, wc = place["world_cell"]
        lat = 90.0 - (wr + 0.5) * 180.0 / grid.h
        lon = -180.0 + (wc + 0.5) * 360.0 / grid.w
        sites[place["id"]] = {"cell": place["cell"], "origin": _fine_point(frame, lat, lon)}
    routes = [route for route in overlay.get("routes") or []
              if route.get("category") in ROUTE_CATEGORIES]
    laid = lay_routes(routes, frame, fields, sites, factor)
    ground = np.asarray(fields["land"], dtype=bool) & ~np.asarray(fields["lake"], dtype=bool)
    lines_started = time.perf_counter()
    borders = {}
    for level in LEVELS:
        lines = border_lines(divisions["labels"][level], ground)
        borders[level] = [[[round(c / frame.w, 6), round(r / frame.h, 6)] for r, c in line]
                          for line in lines]
    lines_seconds = round(time.perf_counter() - lines_started, 3)
    proof = {"divisions": divisions["measured"],
             "routes": {"laid": len(laid["routes"]),
                        "by_category": {c: sum(1 for r in laid["routes"] if r["category"] == c)
                                        for c in ROUTE_CATEGORIES},
                        "world_line_kept": sum(1 for r in laid["routes"] if r["world_line_kept"]),
                        "crossings": {k: sum(1 for x in laid["crossings"] if x["kind"] == k)
                                      for k in ("ford", "bridge", "ferry")},
                        **connections(laid["routes"], routes, sites)}}
    body = {"schema": SCHEMA_VERSION, "algorithm": PLACES_ALGORITHM, "number": int(number),
            "key": key, "routes": laid["routes"], "crossings": laid["crossings"],
            "borders": borders, "proof": proof}
    digest = write_archive(archive_path(world_dir, number), divisions["labels"])
    atomic_write_json(record_path(world_dir, number), body, compact=True)
    from .continent_generation import file_digest
    seconds = {"divisions": divisions["measured"]["seconds"], "routes": laid["seconds"],
               "lines": lines_seconds, "total": round(time.perf_counter() - started, 3)}
    return {"algorithm": PLACES_ALGORITHM, "key": key, "digest": digest,
            "record_digest": file_digest(record_path(world_dir, number)),
            "bytes": int(os.path.getsize(archive_path(world_dir, number))
                         + os.path.getsize(record_path(world_dir, number))),
            "seconds": seconds, "proof": _brief(proof)}


def _brief(proof: Mapping[str, Any]) -> Dict[str, Any]:
    """What the continent's record keeps of the proof."""
    divisions = proof["divisions"]
    routes = proof["routes"]
    return {"realm_area_largest_change": divisions["areas"]["largest_change"],
            **{f"{level}_on_crest_or_river": [divisions[level].get("world_on_crest_or_river"),
                                               divisions[level].get("settled_on_crest_or_river")]
               for level in LEVELS if level in divisions},
            "routes": routes["laid"], "ends_on_frame": routes["ends_on_frame"],
            "ends_joined": routes["ends_joined"]}


def ensure(world_dir: str, number: int) -> Dict[str, Any]:
    """Continent ``number``'s record with its borders and routes laid: laid
    now when a continent was generated before them, or from other tiles or
    world files."""
    from .continent_generation import _save
    from .continents import continent_record
    world_dir = os.path.realpath(world_dir)
    record = continent_record(world_dir, number)
    if record.get("status") != "generated" or held(world_dir, number, record):
        return record
    with _LOCK:
        lock = _BUILDING.setdefault((world_dir, int(number)), threading.Lock())
    with lock:
        record = continent_record(world_dir, number)
        if record.get("status") == "generated" and not held(world_dir, number, record):
            record = dict(record)
            record["generation"] = {**(record.get("generation") or {}),
                                    "places": build(world_dir, number, record)}
            _save(world_dir, number, record)
    return record


def read(world_dir: str, number: int, *, build_missing: bool = True) -> Optional[Dict[str, Any]]:
    """The laid borders and routes (``places.json``), laid first when they
    are missing or out of date and ``build_missing``; None when the
    continent is not generated."""
    from .continents import continent_record
    from .manifest import read_json
    world_dir = os.path.realpath(world_dir)
    record = ensure(world_dir, number) if build_missing else continent_record(world_dir, number)
    places = (record.get("generation") or {}).get("places") or {}
    if not places.get("record_digest"):
        return None
    from .trade_regions import continent_routes
    cache_key = (world_dir, int(number), places["record_digest"])
    with _LOCK:
        if cache_key in _CACHE:
            _CACHE.move_to_end(cache_key)
            return continent_routes(world_dir, number, _CACHE[cache_key])
    body = read_json(record_path(world_dir, number), None)
    if not isinstance(body, Mapping) or body.get("algorithm") != PLACES_ALGORITHM:
        return None
    with _LOCK:
        _CACHE[cache_key] = dict(body)
        while len(_CACHE) > _KEPT:
            _CACHE.popitem(last=False)
    return continent_routes(world_dir, number, dict(body))


def labels(world_dir: str, number: int, record: Mapping[str, Any]) -> Optional[Dict[str, np.ndarray]]:
    """Each fine cell's settled realm, state and county, when they are laid
    from what the continent holds now; None otherwise."""
    if not held(world_dir, number, record):
        return None
    with np.load(archive_path(world_dir, number), allow_pickle=False) as data:
        return {name: np.asarray(data[name]) for name in data.files}
