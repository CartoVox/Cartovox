"""Water on a continent's finer ground (docs/continent-maps.md, phase C4).

The world routed its water on its own cells. A continent map routes it again
on the finished fine ground of each tile, with the world as the boundary, the
way a child map does (world/regional_refinement_hydrology.py):

* **The ground every tile agrees on.** Water is routed once every tile's
  ground is built (world/continent_generation.py). A tile's window reads the
  ground each tile stored, so where two windows overlap they route the same
  heights; the world's own values stand in only where no tile stores a cell.
* **The world at the window's edge.** Water entering the window brings the
  world's catchment and discharge with it, and leaves where the world's
  leaves (``continent_terrain.tile_boundary``, the child maps'
  ``parent_boundary`` at every tile edge). Priority flood and breaching route
  the fine ground; the world's river corridors were cut into it with the
  terrain.
* **Rivers swing.** On even ground a channel leaves its cell on a heading
  turned by the world's own wander fields (world/channel_wander.py), read at
  each fine cell's place on the sphere, so tiles agree and rivers do not run
  ruled along the grid. Those fields bend a river at valley scale, 55 km and
  more, constant across a fine step's few kilometres; there the heading is
  also turned by a grain of the step's own size and scattered cell by cell
  (:func:`even_scatter`), so water on an even slope wanders and its courses
  join as a dendritic network's do, not running straight down the grid to
  the sea side by side.
* **The world's discharge, shared out.** What each world cell adds to its
  river (its discharge less what its upstream cells bring) is spread over
  its fine cells by their own runoff, gains where the runoff falls and losses
  where the water flows. Where the fine water carries a world cell's whole
  catchment, it carries the world's discharge, season by season.
* **Lakes.** The world's lakes keep their level: each fills the fine ground
  below its surface joined to the world's cells it covers. Hollows of the fine
  ground fill, spill and merge by their own water balance: inflow against
  Penman's open-water evaporation (world/lake_forcing.py) less the rain on
  them. A humid hollow that overflows has its sill cut by its outflow
  (world/basin_outlets.py, ``lowering_m``) down to a shallow remnant; a dry
  one stays closed, fresh or saline, and ends its rivers.
* **Channels cut into the ground.** The rivers' channels are cut into the
  stored heights, deeper for more water and running downhill from source to
  mouth, and what is cut is spread over the same world cell's dry ground,
  so its mean is the world's (:func:`carve_channels`). Each world lake
  stands behind a sill at its level, raised where the fine ground at its
  outlet lies lower (:func:`outlet_sills`); its river leaves over the sill.
* **What follows.** Stream order by the world's own law of areas, basins and
  closed basins, river regimes, floodplain width and the ground a flood
  reaches, deltas at the fine mouths, the water that makes wetlands, and the
  water table on fine relief.

A tile is a pure function of the world, the frame, the stored ground and the
tile, so tiles are the same bytes in any order on any number of workers.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .continent_tiles import TileWindow, WorldCrop

SEASONS = ("midwinter", "spring", "midsummer", "autumn")

#: Names the rules a tile's water is routed by; a change to them routes every
#: tile's water again on the ground already built. continent-water-3: water
#: crossing a filled hollow or a flat finds its way down the hollow's own
#: floor (:func:`hollow_courses`), not along the flood's ruled rays.
#: continent-water-4: a flat draining along a shore gathers its water to a
#: few natural outlets on it, not one course for every shore cell.
#: continent-water-5: water on an even slope is turned by a grain of the
#: tile's own size and scattered cell by cell (:func:`even_scatter`), so its
#: courses wander and join rather than run straight down the grid.
#: continent-water-6: a low coast's gentle slopes gather their water to a few
#: mouths (:func:`low_coast`), not one for every shore cell.
#: continent-water-7: parent lake and watershed IDs are native-cell anchors;
#: discard water carrying the former rank IDs once, then retain unchanged
#: distant water across edits without relabelling it.
#: continent-water-8: natural catchments route around saved built ground.
WATER_ALGORITHM = "continent-water-8"

#: The world's fields the water reads, cell by cell.
FIELDS = ("elevation", "land", "sealed_runoff_mask", "is_river", "lake", "lake_outlet", "lake_id", "lake_depth_m",
          "lake_regime_id", "channel_regime_id", "salt_pan", "drainage_km2", "channel_receiver",
          "flow_receiver_a", "flow_receiver_b", "flow_fraction_a", "flow_fraction_b",
          "discharge_mean_m3s", "discharge_peak_m3s", "discharge_min_m3s",
          *(f"discharge_{s}_m3s" for s in SEASONS),
          "runoff_annual_mm", *(f"runoff_{s}_mm" for s in SEASONS),
          "drainage_basin_id", "stream_order", "aquifer_id", "aquifer_thickness_m",
          "depth_to_water_m", "hydrology_routing_elevation_m")

#: The stored ground the water is routed on, read from every tile's archive.
GROUND_FIELDS = ("elevation", "land", "terrain_slope_m_m", "aridity", "temp_annual",
                 "temp_warmest", "precip_annual", "runoff_annual_mm",
                 *(f"runoff_{s}_mm" for s in SEASONS),
                 *(f"season_{s}_temperature" for s in SEASONS),
                 *(f"season_{s}_precip_mm" for s in SEASONS))

#: The water fields a tile keeps, with their archive types (the world
#: archive's where it keeps the same field). Its ``elevation`` is the
#: ground with the rivers' channels cut in (:func:`carve_channels`): every
#: reader takes a tile's height from here, not from its ground archive.
TILE_FIELDS = {
    "elevation": np.float32,
    "flow_direction": np.int8, "drainage_km2": np.float32,
    "discharge_mean_m3s": np.float32,
    **{f"discharge_{s}_m3s": np.float32 for s in SEASONS},
    "discharge_peak_m3s": np.float32, "discharge_min_m3s": np.float32,
    "is_river": np.bool_, "stream_order": np.int8, "channel_regime_id": np.int8,
    "drainage_basin_id": np.int32, "endorheic": np.bool_,
    "lake": np.bool_, "lake_id": np.int32, "lake_depth_m": np.float32,
    "lake_regime_id": np.int8,
    "floodplain_width_km": np.float16, "floodplain_exposure": np.float16,
    "delta": np.bool_, "wetland_water": np.int8,
    "aquifer_id": np.int16, "aquifer_thickness_m": np.float16, "depth_to_water_m": np.float16,
}

#: ``flow_direction`` codes: the move to the receiving cell, as
#: regional_refinement_settings._OFFSETS orders them; -1, none.
OFFSETS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))

#: Ids of what the fine ground makes that the world has not: a hollow's lake
#: and a closed hollow's basin are this plus the frame index of its lowest
#: cell, clear of the world's own ids.
FINE_ID_BASE = 1 << 24

#: A fine hollow holds a lake only over at least this many cells and this
#: depth: smaller standing water is wetland ground, not a lake on the map.
MIN_LAKE_CELLS = 4
MIN_LAKE_DEPTH_M = 1.0
#: Hollows shallower than this are the ground's texture: water crosses them.
HOLLOW_DEPTH_M = 0.5
#: A river's channel is cut no lower than this above the water it runs
#: into or beside (the sea, a lake at its level).
RIVER_FLOOR_M = 0.1
#: The most the ground beside a carved channel may rise to keep its parent
#: cell's mean, m: room only, never reached (a bound keep_means spreads by).
CARVE_RISE_ROOM_M = 10000.0

#: The water table is a subdued copy of the ground (Haitjema and
#: Mitchell-Bruker 2005, *Ground Water* 43: 781-786): it follows this share
#: of the fine relief within a world cell, so a hill's water lies deeper and
#: a valley's nearer the surface.
WATER_TABLE_RELIEF_SHARE = 0.5
#: A flood covers the ground within half the floodplain's width of its river
#: and up to this many bankfull depths above it.
FLOOD_DEPTHS = 2.0

#: Wetland water sources (``wetland_water``): what keeps the ground wet. The
#: kind of wetland (bog, marsh, swamp) is the biomes' to decide.
WETLAND_SOURCES = {"none": 0, "flood": 1, "lakeside": 2, "delta": 3, "rain": 4}


# ---------------------------------------------------------------------------
# Measured once on the world's grid
# ---------------------------------------------------------------------------

def world_aids(world_dir: str, fields: Mapping[str, np.ndarray]) -> Dict[str, Any]:
    """What every tile reads of the world's water beyond its arrays: each
    lake cell's level (``_lake_level_m``), each cell's basin closed or open
    (``_endorheic``), the world's law of stream order by area, its deltas."""
    import os
    from .manifest import read_json
    out: Dict[str, Any] = {}
    land = np.asarray(fields["land"], dtype=bool)
    out["_lake_level_m"] = lake_levels(fields)
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    closed = {int(b["id"]) for b in graph.get("drainage_basins") or []
              if b.get("terminal_kind") not in (None, "ocean")}
    basin = np.asarray(fields.get("drainage_basin_id", np.zeros(land.shape, np.int32)))
    out["_endorheic"] = land & np.isin(basin, sorted(closed)) if closed else \
        np.zeros(land.shape, dtype=bool)
    return out


def lake_levels(fields: Mapping[str, np.ndarray]) -> np.ndarray:
    """Each lake cell's level, m (NaN off the lakes): one per lake, the
    median of its cells' surfaces (its ground and depth), which reads past
    float noise."""
    land = np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields.get("lake", np.zeros(land.shape, bool)), dtype=bool)
    level = np.full(land.shape, np.nan, dtype=np.float32)
    if lake.any() and "lake_id" in fields and "lake_depth_m" in fields:
        ids = np.asarray(fields["lake_id"], dtype=np.int64)
        surface = np.asarray(fields["elevation"], dtype=float) + np.asarray(
            fields["lake_depth_m"], dtype=float)
        cells = lake & (ids >= 0)
        # One level per lake: the world's surface is level; its median reads
        # past float noise.
        order = np.argsort(ids[cells], kind="stable")
        lake_ids = ids[cells][order]
        values = surface[cells][order]
        starts = np.flatnonzero(np.r_[True, lake_ids[1:] != lake_ids[:-1]])
        medians = [float(np.median(chunk)) for chunk in np.split(values, starts[1:])]
        by_id = dict(zip(lake_ids[starts].tolist(), medians))
        level[cells] = np.array([by_id[k] for k in ids[cells].tolist()], dtype=np.float32)
    return level


def order_law(fields: Mapping[str, np.ndarray]) -> Tuple[float, float]:
    """The world's stream order against its catchment, ``a + b ln(km2)``,
    fitted on its river cells (Horton's law of areas: each order's catchment
    is a fixed multiple of the last)."""
    rivers = np.asarray(fields.get("is_river", ()), dtype=bool)
    if not rivers.size or "stream_order" not in fields:
        return 1.0, 0.0
    order = np.asarray(fields["stream_order"], dtype=float)[rivers]
    area = np.asarray(fields["drainage_km2"], dtype=float)[rivers]
    keep = (order >= 1) & (area > 0)
    if keep.sum() < 3 or np.ptp(order[keep]) == 0:
        return float(np.median(order[keep])) if keep.any() else 1.0, 0.0
    b, a = np.polyfit(np.log(area[keep]), order[keep], 1)
    return float(a), float(b)


def world_deltas(summary: Mapping[str, Any]) -> List[Dict[str, float]]:
    """The world's deltas: where each mouth is and how far its plain reaches."""
    out = []
    for delta in summary.get("deltas") or []:
        try:
            out.append({"lat": float(delta["lat"]), "lon": float(delta["lon"]),
                        "reach_km": float(delta.get("reach_km") or 0.0)})
        except (KeyError, TypeError, ValueError):
            continue
    return out


# ---------------------------------------------------------------------------
# The ground every tile stored
# ---------------------------------------------------------------------------

def assemble(window: TileWindow, crop: WorldCrop, archives: Sequence[Tuple[str, str]],
             names: Iterable[str] = GROUND_FIELDS) -> Dict[str, np.ndarray]:
    """The stored ground over ``window``: each tile's stored cells, read from
    its archive (``archives`` are ``(tile id, path)``), and the world's
    nearest value where no tile stores a cell. ``owner`` says which archive
    (by position) stored each cell, -1 none."""
    names = list(names)
    shape = window.shape
    out = {name: np.zeros(shape, dtype=np.float64) for name in names}
    owner = np.full(shape, -1, dtype=np.int32)
    for k, (_tile_id, path) in enumerate(archives):
        with np.load(path, allow_pickle=False) as data:
            r0, r1, c0, c1, _factor = (int(v) for v in data["window"])
            rr0, rr1 = max(r0, window.row0), min(r1, window.row1)
            cc0, cc1 = max(c0, window.col0), min(c1, window.col1)
            if rr0 >= rr1 or cc0 >= cc1:
                continue
            there = (slice(rr0 - r0, rr1 - r0), slice(cc0 - c0, cc1 - c0))
            here = (slice(rr0 - window.row0, rr1 - window.row0),
                    slice(cc0 - window.col0, cc1 - window.col0))
            owned = np.asarray(data["owned"][there], dtype=bool)
            if not owned.any():
                continue
            owner[here][owned] = k
            for name in names:
                if name in data.files:
                    np.copyto(out[name][here], data[name][there], where=owned, casting="unsafe")
    missing = owner < 0
    if missing.any():
        row, col = crop.cell_of(window.lat, window.lon)
        rows, cols = row[missing], col[missing]
        for name in names:
            if name in crop.fields:
                out[name][missing] = crop.fields[name][rows, cols]
        if not window.reached.all():
            out["land"][~window.reached] = 0.0
    out["land"] = out["land"] > 0.5
    out["owner"] = owner
    return out


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def wander_fields(window: TileWindow, radius_km: float, seed: int):
    """The world's two wander fields at the window's fine cells, or None."""
    from .channel_wander import wander_at
    lat = np.deg2rad(window.lat)
    lon = np.deg2rad(window.lon)
    cos = np.cos(lat)
    points = np.stack([cos * np.cos(lon), cos * np.sin(lon), np.sin(lat)], axis=-1) * radius_km
    swing = wander_at(points.reshape(-1, 3), window.cell_km, seed, 0)
    choice = wander_at(points.reshape(-1, 3), window.cell_km, seed, 1)
    if swing is None or choice is None:
        return None
    return swing.reshape(window.shape), choice.reshape(window.shape)


#: How far each cell of an even slope scatters the heading its water leaves
#: on, in eighths of a circle either way, evenly (:func:`even_scatter`): on
#: a slope due south a quarter of the cells drain south-west, half south and
#: a quarter south-east. Water routed so on an even slope gathers into a
#: dendritic network whose basins lengthen as Hack's law has them
#: (Scheidegger 1967, *Bulletin of the International Association of
#: Scientific Hydrology* 12(1), 15-20); steepest descent alone sends every
#: cell's water straight down its own row or diagonal, and a low coast drew
#: a comb of short parallel streams, one to each run of shore cells.
EVEN_SCATTER_SECTORS = 1.0
#: How far a grain of the step's own size (``channel_wander.flat_grain``)
#: turns that heading, in eighths of a circle: the world's wander fields
#: bend rivers at 55 km and more and are the same across a fine step's few
#: kilometres, so without it a stream there wandered only cell by cell.
EVEN_GRAIN_SECTORS = 0.75


def even_scatter(window: TileWindow, radius_km: float, seed: int):
    """What turns and scatters the heading of water on an even slope at
    the window's fine cells (:func:`swing_on_plane`): a grain in (-1, 1)
    read off the sphere at the window's cell size, and two even spreads in
    [0, 1) by each cell's row and column on the frame, so neighbouring
    tiles agree."""
    from .channel_wander import cell_dither, flat_grain
    lat = np.deg2rad(window.lat)
    lon = np.deg2rad(window.lon)
    cos = np.cos(lat)
    points = np.stack([cos * np.cos(lon), cos * np.sin(lon), np.sin(lat)], axis=-1) * radius_km
    # Another seed than the grain a filled hollow is crossed by
    # (:func:`hollow_courses`), so the two do not line up.
    grain = flat_grain(points.reshape(-1, 3), window.cell_km, int(seed) + 1).reshape(window.shape)
    rows, cols = np.indices(window.shape)
    rows, cols = rows + window.row0, cols + window.col0
    pick = cell_dither(rows, cols, int(seed) + 1)
    between = cell_dither(rows, cols, int(seed) + 2)
    return grain, pick, between


def swing_on_plane(routing: np.ndarray, receiver: np.ndarray, land: np.ndarray,
                   fixed: np.ndarray, fields, cell_km: float, scatter=None) -> np.ndarray:
    """``receiver`` with channels on even ground swung, as
    ``channel_wander.swing_channels`` swings the world's, on the plane.

    The heading a cell's water leaves on is the routing surface's downslope
    direction turned by up to ``SWING_SECTORS`` eighths of a circle by the
    first field; the second picks between the two neighbours that bracket
    it. A swing is taken only onto a strictly lower neighbour standing no
    more than ``SWING_RISE`` of the cell's own fall above the even slope
    through the cell: in a valley the ground beside the channel stands above
    it, and the river keeps to its floor. Every edge still falls, so no
    cycle forms.

    Given ``scatter`` (:func:`even_scatter`), the heading is also turned by
    up to ``EVEN_GRAIN_SECTORS`` by its grain and scattered by up to
    ``EVEN_SCATTER_SECTORS`` by its first spread, and its second spread
    picks between the two bracketing neighbours in proportion to how near
    the heading lies to each (random eight-direction routing, Fairfield and
    Leymarie 1991): on an even slope the courses follow the slope's own
    heading rather than the nearest grid direction, wander and join.
    """
    from .channel_wander import SWING_RISE, SWING_SECTORS
    if fields is None:
        return receiver
    swing_field, choice_field = fields
    height, width = routing.shape
    # Clockwise from north: N, NE, E, SE, S, SW, W, NW (rows run south).
    sectors = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))
    grad_rows, grad_cols = np.gradient(routing, cell_km)
    dn = -grad_rows
    de = grad_cols
    sector = np.mod(np.arctan2(-de, -dn), 2 * np.pi) / (np.pi / 4)
    heading = sector + SWING_SECTORS * swing_field
    if scatter is not None:
        grain, pick, between = scatter
        heading = (heading + EVEN_GRAIN_SECTORS * grain
                   + EVEN_SCATTER_SECTORS * (2.0 * pick - 1.0))
    base = np.floor(heading).astype(np.int64)
    share = heading - base
    rows, cols = np.indices(routing.shape)
    padded = np.full((height + 2, width + 2), np.inf)
    padded[1:-1, 1:-1] = routing

    def neighbour(k):
        dy = np.array([s[0] for s in sectors])[k % 8]
        dx = np.array([s[1] for s in sectors])[k % 8]
        r = rows + dy
        c = cols + dx
        return r, c, padded[r + 1, c + 1], dy, dx

    r1, c1, h1, dy1, dx1 = neighbour(base)
    r2, c2, h2, dy2, dx2 = neighbour(base + 1)
    if scatter is not None:
        take_second = between < share
    else:
        take_second = (2.0 * share - 1.0) + choice_field > 0.0
    r_t = np.where(take_second, r2, r1)
    c_t = np.where(take_second, c2, c1)
    h_t = np.where(take_second, h2, h1)
    dy_t = np.where(take_second, dy2, dy1)
    dx_t = np.where(take_second, dx2, dx1)
    # The other of the two where the chosen one does not fall.
    other = ~(h_t < routing)
    r_t = np.where(other, np.where(take_second, r1, r2), r_t)
    c_t = np.where(other, np.where(take_second, c1, c2), c_t)
    h_t = np.where(other, np.where(take_second, h1, h2), h_t)
    dy_t = np.where(other, np.where(take_second, dy1, dy2), dy_t)
    dx_t = np.where(other, np.where(take_second, dx1, dx2), dx_t)
    even = routing + (de * dx_t - dn * dy_t) * cell_km
    flat = routing.ravel()
    down = receiver.ravel()
    fall = (flat - flat[np.maximum(down, 0)]).reshape(routing.shape)
    inside = (r_t >= 0) & (r_t < height) & (c_t >= 0) & (c_t < width)
    turned = np.where(inside, r_t * width + c_t, -1)
    swing = (land & (receiver >= 0) & ~fixed & inside & (turned != receiver)
             & (h_t < routing) & (h_t - even <= SWING_RISE * fall))
    return np.where(swing, turned, receiver)


def accumulate_many(weights: Sequence[np.ndarray], receiver: np.ndarray, order: np.ndarray,
                    *, clamp: Sequence[bool]) -> List[np.ndarray]:
    """Pass every cell's water to its receiver, upstream cells first, for
    each of ``weights`` at once. Where ``clamp`` is set, a cell left with
    less than nothing (its losses beyond the water reaching it) passes
    nothing on."""
    from . import tile_kernel
    # The compiled sweeps (world/tile_kernel.py) are the loop below, one
    # weight at a time (each weight's total reads only its own); without
    # the library the loop runs.
    weights, clamp = list(weights), list(clamp)
    if len(weights) == len(clamp):
        swept = [tile_kernel.accumulate(weight, receiver, order, kept=bool(clamped))
                 for weight, clamped in zip(weights, clamp)]
        if all(total is not None for total in swept):
            return [total.reshape(receiver.shape) for total in swept]
    totals = [np.asarray(w, dtype=float).ravel().tolist() for w in weights]
    target = receiver.ravel().tolist()
    plain = [t for t, c in zip(totals, clamp) if not c]
    kept = [t for t, c in zip(totals, clamp) if c]
    for index in order[::-1].tolist():
        down = target[index]
        if down < 0:
            continue
        for total in plain:
            total[down] += total[index]
        for total in kept:
            value = total[index]
            if value > 0.0:
                total[down] += value
    return [np.asarray(t).reshape(receiver.shape) for t in totals]


def _crop_index(crop: WorldCrop, receiver: np.ndarray) -> np.ndarray:
    """World receivers (flat world indices) as crop indices, -1 outside."""
    receiver = np.asarray(receiver, dtype=np.int64)
    row = np.where(receiver >= 0, receiver // crop.width, -1) - crop.row0
    col = np.mod(np.where(receiver >= 0, receiver % crop.width, 0) - crop.col0, crop.width)
    inside = (receiver >= 0) & (row >= 0) & (row < crop.shape[0]) & (col < crop.shape[1])
    return np.where(inside, row * crop.shape[1] + col, -1)


def world_gains(crop: WorldCrop, names: Sequence[str]) -> Dict[str, np.ndarray]:
    """What each world cell adds to its river, by discharge field: its own
    discharge less what its upstream cells bring and what a lake lets out
    there (a lake's cells add nothing; their water leaves at the outlet)."""
    from .regional_refinement_hydrology import _channel_receivers
    from .continent_terrain import _release
    fields = crop.fields
    land = np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields.get("lake", np.zeros(land.shape, bool)), dtype=bool)
    receiver = _crop_index(crop, _channel_receivers(fields)).ravel()
    sending = land.ravel() & (receiver >= 0)
    drainage = np.asarray(fields.get("drainage_km2", np.zeros(land.shape)), dtype=float)
    release = np.zeros(land.shape)
    outlets = fields.get("lake_outlet")
    if outlets is not None:
        area_row = crop.cell_area_km2()
        for r, c in zip(*np.nonzero(np.asarray(outlets, dtype=bool) & land)):
            release[r, c] = _release(fields, crop, int(r), int(c), float(area_row[r])) \
                / max(float(drainage[r, c]), 1e-9)
    out = {}
    for name in names:
        q = np.asarray(fields.get(name, np.zeros(land.shape)), dtype=float)
        upstream = np.bincount(receiver[sending], weights=q.ravel()[sending],
                               minlength=q.size).reshape(q.shape)
        out[name] = np.where(land & ~lake, q * (1.0 - release) - upstream, 0.0)
    return out


# ---------------------------------------------------------------------------
# Lakes
# ---------------------------------------------------------------------------

def world_lakes(window: TileWindow, crop: WorldCrop, z: np.ndarray, land: np.ndarray,
                may: Optional[np.ndarray] = None):
    """The world's lakes on the fine ground, each at its own level.

    A lake keeps the world's level and its area follows the fine ground:
    every fine cell below the level that is joined, through ground below
    the level, to the fine cells under the world's lake is water, so no dry
    shore stands below the water beside it. A hollow below the level that
    is not joined to the lake stays dry ground: a basin of its own, which
    drains elsewhere or holds its own lake by the water's rules
    (:func:`hollow_lakes`). A lake takes no ground below its outlet, the
    world cells whose water joins its outflow (:func:`_lake_basins`): that
    valley falls below its level too, and is its river's, not the lake's.
    A lake reaches no further than its own world cells and the ring of
    world cells round them: the world's lake is those cells, and its shore
    on the fine ground is within a cell of theirs. Unheld, a lake high in
    the mountains flooded a tile's whole lowland below its level wherever
    the fine relief cut its rim lower than the world's ground stood
    (docs/scientific-evidence/disc-worlds-2026-11-05). Where two lakes
    reach the same ground, the higher holds it (one lake, one level).
    ``may`` (None: anywhere) is where a lake may stand: a Real Earth
    region's surveyed lakes (world/earth_region_ground.py).
    Returns the mask, each cell's level and lake id."""
    import cv2
    from .disc_shape import plane_xy, round_bodies, round_share
    fields = crop.fields
    level = np.asarray(fields.get("_lake_level_m"), dtype=float) if "_lake_level_m" in fields \
        else None
    if level is None or not np.isfinite(level).any():
        empty = np.zeros(z.shape, dtype=bool)
        return empty, np.full(z.shape, np.nan), np.full(z.shape, -1, dtype=np.int64)
    wet = np.isfinite(level)
    ids = np.where(wet, np.asarray(fields["lake_id"], dtype=np.int64), -1)
    row, col = crop.cell_of(window.lat, window.lon)
    here_id = ids[row, col]
    here_level = np.where(here_id >= 0, level[row, col], -np.inf)
    basin = _lake_basins(crop, ids)
    basin = None if basin is None else basin[row, col]
    open_ground = land & window.reached
    if may is not None:
        open_ground = open_ground & may
    seeds = open_ground & (here_id >= 0) & (z < here_level)
    # A disc's small lakes near its hub (disc_shape.round_hub_water): each
    # held to the round bowl its ground was given, filling from its middle.
    round_lakes = {}
    for body in round_bodies(fields, "lake"):
        k = body[0]
        if not round_lakes:
            px, py = plane_xy(window.lat, window.lon, crop.radius_km)
        bowl = round_share(px, py, body) <= 1.0
        surface = float(np.nanmax(np.where(ids == k, level, np.nan)))
        round_lakes[k] = (bowl, open_ground & bowl & (z < surface), surface)
    lake = np.zeros(z.shape, dtype=bool)
    lake_level = np.full(z.shape, np.nan)
    lake_id = np.full(z.shape, -1, dtype=np.int64)
    if not seeds.any() and not any(held[1].any() for held in round_lakes.values()):
        return lake, lake_level, lake_id
    found = np.unique(np.r_[here_id[seeds],
                            [k for k, held in round_lakes.items() if held[1].any()]]
                      ).astype(np.int64)
    surfaces = np.array([round_lakes[k][2] if k in round_lakes
                         else float(np.max(here_level[seeds & (here_id == k)])) for k in found])
    # Highest first: a lower lake does not take ground a higher one holds.
    for k in np.argsort(-surfaces, kind="stable").tolist():
        surface = float(surfaces[k])
        below = open_ground & ~lake & (z < surface)
        held = round_lakes.get(int(found[k]))
        if basin is not None and held is None:
            below &= basin != -2 - found[k]
        if held is not None:
            # Its bowl is its own: the world cells below its outlet, slivers
            # crossing it, are not cut out of it.
            below &= held[0]
        else:
            own = (ids == found[k]).astype(np.uint8)
            below &= cv2.dilate(own, np.ones((3, 3), np.uint8)).astype(bool)[row, col]
        count, labels = cv2.connectedComponents(below.astype(np.uint8), connectivity=8)
        touched = np.zeros(count, dtype=bool)
        touched[labels[seeds & (here_id == found[k]) & below]] = True
        if held is not None:
            touched[labels[held[1] & below]] = True
        touched[0] = False
        mine = touched[labels]
        lake |= mine
        lake_level = np.where(mine, surface, lake_level)
        lake_id = np.where(mine, int(found[k]), lake_id)
    return lake, lake_level, lake_id


def _lake_basins(crop: WorldCrop, ids: np.ndarray) -> Optional[np.ndarray]:
    """Where each crop cell's water goes first along the world's channels:
    into lake ``k`` (``k``; ``ids`` is crop-shaped, -1 off the lakes), into
    lake ``k``'s outflow below it (``-2 - k``: the valley its outlet's river
    runs down, and the slopes draining into it), or neither (-1: the sea, a
    sink, another basin, or out of the crop). None where the crop carries
    no channels."""
    channel = crop.fields.get("channel_receiver")
    if channel is None:
        return None
    down = _crop_index(crop, np.asarray(channel, dtype=np.int64)).ravel()
    flat_ids = np.asarray(ids, dtype=np.int64).ravel()
    label = np.where(flat_ids >= 0, flat_ids, -1)
    # Each lake's outflow, cell by cell to the next lake or the end of the
    # channel: from its outlet (``lake_outlet``, beside it) and from any of
    # its cells whose channel leads on.
    starts = [(int(flat_ids[c]), int(down[c]))
              for c in np.flatnonzero((flat_ids >= 0) & (down >= 0)).tolist()]
    outlets = crop.fields.get("lake_outlet")
    if outlets is not None:
        near = crop.neighbourhood(np.asarray(ids, dtype=np.int64), np.max).ravel()
        flat_outlets = np.asarray(outlets, dtype=bool).ravel() & (flat_ids < 0)
        starts += [(int(near[c]), int(c)) for c in np.flatnonzero(flat_outlets & (near >= 0))]
    for k, cell in starts:
        while cell >= 0 and label[cell] == -1:
            label[cell] = -2 - k
            cell = int(down[cell])
    here = np.arange(flat_ids.size)
    # Every other cell takes the label its path meets first (pointer doubling).
    end = np.where(label != -1, here, np.where(down >= 0, down, here))
    for _ in range(int(math.ceil(math.log2(max(end.size, 2)))) + 1):
        end = end[end]
    return label[end].reshape(np.shape(ids))


def outlet_sills(window: TileWindow, crop: WorldCrop, z: np.ndarray, land: np.ndarray,
                 lake: np.ndarray, lake_level: np.ndarray, lake_id: np.ndarray) -> np.ndarray:
    """The sill each world lake stands behind, at its level: the dry fine
    cells beside the lake (``world_lakes``' ``lake``, ``lake_level`` and
    ``lake_id``) below its level, on the ground below its outlet
    (:func:`_lake_basins`). The world holds the lake at its level by its
    outlet, but the fine ground there may stand lower. Each cell's lake's
    level, NaN elsewhere (:func:`carve_channels` raises them to it). Dry
    ground below the level across a divide, in another basin, is not a
    sill and is left as it is."""
    out = np.full(z.shape, np.nan)
    fields = crop.fields
    if not lake.any() or "_lake_level_m" not in fields:
        return out
    level = np.asarray(fields["_lake_level_m"], dtype=float)
    ids = np.where(np.isfinite(level), np.asarray(fields["lake_id"], dtype=np.int64), -1)
    basin = _lake_basins(crop, ids)
    if basin is None:
        return out
    row, col = crop.cell_of(window.lat, window.lon)
    below_of = basin[row, col]
    dry = land & window.reached & ~lake
    height, width = z.shape
    padded_id = np.full((height + 2, width + 2), -1, dtype=np.int64)
    padded_id[1:-1, 1:-1] = np.where(lake, lake_id, -1)
    padded_level = np.full((height + 2, width + 2), np.nan)
    padded_level[1:-1, 1:-1] = np.where(lake, lake_level, np.nan)
    for dy, dx in OFFSETS:
        near = (slice(1 + dy, 1 + dy + height), slice(1 + dx, 1 + dx + width))
        k = padded_id[near]
        surface = padded_level[near]
        holds = dry & (k >= 0) & (below_of == -2 - k) & (z < surface)
        out = np.where(holds, np.fmax(out, surface), out)
    return out


def open_water_mm(cfg, window: TileWindow, crop: WorldCrop, ground, cells: np.ndarray,
                  weights: Sequence[float], samples: Mapping[str, Mapping[str, Any]]) -> np.ndarray:
    """Penman's open-water evaporation over the year at ``cells`` (a mask),
    mm: each season's sun, temperature, rain and wind
    (world/lake_forcing.py), weighted by the seasons' lengths."""
    from types import SimpleNamespace
    from .lake_forcing import DEFAULT_WIND_MS, open_water_evaporation
    from .soil_water import season_insolation
    if not cells.any():
        return np.zeros(0)
    seasons = {s: dict(samples.get(s) or {}) for s in SEASONS}
    climate = SimpleNamespace(seasons=seasons, orbital_state=None)
    where = SimpleNamespace(lat2d=np.deg2rad(window.lat), lon2d=np.deg2rad(window.lon))
    declination = [float(seasons[s].get("declination_deg", 0.0)) for s in SEASONS]
    insolation = season_insolation(where, cfg, climate, declination, cells)
    row, col = crop.cell_of(window.lat[cells], window.lon[cells])
    temperature, rain, wind = [], [], []
    for s in SEASONS:
        temperature.append(ground[f"season_{s}_temperature"][cells])
        rain.append(ground[f"season_{s}_precip_mm"][cells])
        u = crop.fields.get(f"_season_{s}_wind_u")
        v = crop.fields.get(f"_season_{s}_wind_v")
        wind.append(np.hypot(np.asarray(u)[row, col], np.asarray(v)[row, col])
                    if u is not None and v is not None
                    else np.full(row.shape, DEFAULT_WIND_MS))
    year = float(cfg.year_length_days) * float(cfg.day_length_hours) * 3600.0
    rates = open_water_evaporation(insolation, np.stack(temperature), np.stack(rain),
                                   np.stack(wind), year,
                                   float(getattr(cfg, "surface_pressure_bar", 1.0)))
    return np.tensordot(np.asarray(weights, dtype=float), rates, axes=1) \
        * float(getattr(cfg, "lake_evaporation_scale", 1.0))


def hollow_lakes(z, land, filled, receiver, discharge, drainage, cfg, window, crop, ground, *,
                 weights, samples, seconds_year, kept=None):
    """Fill-spill-merge lakes in the fine ground's hollows.

    A hollow is ground the priority flood filled: one per spill level, so
    hollows joined below their common sill are one (merged). Each takes the
    water arriving at its outflow; Penman's evaporation less the rain on it,
    and the seepage through its bed, take water from its surface. One that
    overflows has its sill cut by its outflow (``basin_outlets.lowering_m``)
    to no lower than a shallow remnant over its floor; one that cannot
    overflow stands where its losses meet its inflow, a closed lake. Small
    or shallow standing water is left to the wetlands.

    A hollow is a basin only by the world's own conditioning rule
    (:func:`_preserved`), and over the basin's age its rivers bring it
    sediment (BQART, world/delta_building.py, trapped by Brune's curve): a
    hollow its sediment fills is a flat, not a lake, and one it half fills is
    a shallower lake on a sediment floor. The ground keeps its heights (the
    world's means); the lake's depth is read above the sediment.

    A hollow whose floor lies in ``kept`` (a stamped lake's bowl, held as
    laid: world/craters.py ``kept_on``) is a basin however small, as the
    author placed it; its rim is held, so one that overflows stands at its
    sill, and no sediment fills it: the world's lake model keeps such a
    lake so (world/craters.py ``kept_ground``). Its water still follows the
    climate.

    Returns the lake mask, each lake cell's level, lake records and the loss
    each lake takes from the water passing its outflow, m3/s.
    """
    import cv2
    from .basin_outlets import BASIN_AGE_YR, RESIDUAL_DEPTH_M, lowering_m
    from .delta_building import BULK_DENSITY_T_M3, sediment_load_mt_yr, trap_efficiency
    depth = np.where(land, filled - z, 0.0)
    hollow = land & (depth > HOLLOW_DEPTH_M)
    lake = np.zeros(z.shape, dtype=bool)
    level_out = np.full(z.shape, np.nan)
    records: List[Dict[str, Any]] = []
    if not hollow.any():
        return lake, level_out, records
    count, labels = cv2.connectedComponents(hollow.astype(np.uint8), connectivity=8)
    flat = np.flatnonzero(hollow.ravel())
    # One hollow per joined area and spill level.
    spill = np.round(filled.ravel()[flat], 3)
    keys = np.stack([labels.ravel()[flat].astype(np.float64), spill], axis=1)
    _unique, group = np.unique(keys, axis=0, return_inverse=True)
    group = group.ravel()
    sizes = np.bincount(group)
    big = sizes[group] >= MIN_LAKE_CELLS
    flat, group = flat[big], group[big]
    if not flat.size:
        return lake, level_out, records
    order = np.lexsort((z.ravel()[flat], group))
    flat, group = flat[order], group[order]
    starts = np.flatnonzero(np.r_[True, group[1:] != group[:-1]])
    ends = np.r_[starts[1:], flat.size]
    area_km2 = window.cell_km ** 2
    world_km = window.cell_km * window.factor
    candidates = np.zeros(z.size, dtype=bool)
    candidates[flat] = True
    evaporation = np.zeros(z.size)
    evaporation[flat] = open_water_mm(cfg, window, crop, ground, candidates.reshape(z.shape),
                                      weights, samples)
    rain = np.asarray(ground["precip_annual"], dtype=float).ravel()
    seepage_scale = float(getattr(cfg, "lake_seepage_mm_yr", 90.0))
    aridity = np.asarray(ground["aridity"], dtype=float).ravel()
    salinity = float(getattr(cfg, "lake_closed_salinity_aridity", 0.48))
    target = receiver.ravel()
    q = discharge.ravel()
    catchment = drainage.ravel()
    zf = z.ravel()
    temperature = np.asarray(ground["temp_annual"], dtype=float).ravel()
    sediment_scale = float(getattr(cfg, "sediment_supply_scale", 1.0))
    world_top = crop.neighbourhood(np.asarray(crop.fields["elevation"], dtype=float), np.max)
    top_row, top_col = crop.cell_of(window.lat, window.lon)
    relief_top = world_top[top_row, top_col].ravel()
    member = np.full(z.size, -1, dtype=np.int64)
    member[flat] = group
    for start, end in zip(starts.tolist(), ends.tolist()):
        cells = flat[start:end]
        heights = zf[cells]
        sill = float(filled.ravel()[cells[0]])
        floor = float(heights[0])
        placed = kept is not None and bool(kept.flat[cells[0]])
        if not placed and not _preserved(cfg, cells.size * area_km2, sill - floor, world_km):
            continue
        own = member[cells[0]]
        leaving = cells[(target[cells] < 0) | (member[np.maximum(target[cells], 0)] != own)]
        if not leaving.size:
            continue
        outflow_cell = int(leaving[np.argmax(q[leaving])])
        inflow = float(q[outflow_cell]) * seconds_year              # m3 a year
        # Net loss from each square metre of surface, m a year: evaporation
        # and seepage (the world's rule, world/lake_forcing.py) less rain.
        seepage = seepage_scale * (0.55 + 0.9 * np.clip(1.0 - rain[cells] / 850.0, 0.0, 1.0))
        net = (evaporation[cells] + seepage - rain[cells]) / 1000.0
        # Shallowest first: the surface at each cell's height covers the
        # cells below it.
        losing = np.cumsum(net) * area_km2 * 1e6
        full_loss = float(losing[-1])
        covered_count = cells.size
        if full_loss <= inflow:
            outflow = (inflow - full_loss) / seconds_year
            level = sill if placed else max(sill - lowering_m(outflow), floor + RESIDUAL_DEPTH_M)
            level = min(level, sill)
            regime = "open"
        else:
            # The first surface whose losses meet the inflow; rain-fed cells
            # (losses below nothing) cannot make a lower surface balance.
            at = int(np.searchsorted(np.maximum.accumulate(losing), inflow))
            covered_count = at + 1
            level = float(heights[covered_count]) if covered_count < heights.size else sill
            outflow = 0.0
            regime = "closed_saline" if float(np.median(aridity[cells])) < salinity \
                else "closed_fresh"
        covered = cells[heights < level] if regime == "open" else cells[:covered_count]
        if covered.size < MIN_LAKE_CELLS or level - floor < MIN_LAKE_DEPTH_M:
            continue
        # The sediment its rivers bring over the basin's age, from the bottom.
        bed = zf[covered]
        volume = float(np.sum(level - bed)) * area_km2 * 1e6
        load = sediment_load_mt_yr(inflow / 1e9, float(catchment[outflow_cell]),
                                   max(float(relief_top[cells[0]]) - floor, 0.0) / 1000.0,
                                   float(np.mean(temperature[covered])), sediment_scale)
        trapped = trap_efficiency(volume / max(inflow, 1e-9))
        infill = 0.0 if placed else load * 1e6 * BASIN_AGE_YR * trapped / BULK_DENSITY_T_M3
        if infill >= volume:
            continue
        sediment = _fill_level(bed, infill / (area_km2 * 1e6))
        if level - sediment < MIN_LAKE_DEPTH_M:
            continue
        lake.ravel()[covered] = True
        level_out.ravel()[covered] = level
        loss = float(np.cumsum(net)[covered.size - 1]) * area_km2 * 1e6 / seconds_year
        records.append({"cells": covered, "pit": int(cells[0]), "level": level,
                        "sediment_m": sediment, "outflow_cell": outflow_cell, "regime": regime,
                        "loss_m3s": max(0.0, min(loss, inflow / seconds_year)),
                        "inflow_m3s": inflow / seconds_year, "outflow_m3s": outflow})
    return lake, level_out, records


def _fill_level(heights: np.ndarray, volume_m: float) -> float:
    """The level a volume (as metres over one cell) of sediment fills cells
    of these heights (sorted, lowest first) to, from the bottom."""
    if volume_m <= 0.0 or not heights.size:
        return float(heights[0]) if heights.size else 0.0
    # Filling to heights[k] takes sum(heights[k] - heights[:k]).
    counts = np.arange(1, heights.size + 1)
    needed = heights * counts - np.cumsum(heights)
    k = int(np.searchsorted(needed, volume_m, side="right")) - 1
    k = min(max(k, 0), heights.size - 1)
    return float(heights[k] + (volume_m - needed[k]) / counts[k])


def _preserved(cfg, area_km2: float, depth_m: float, world_cell_km: float) -> bool:
    """Whether a fine hollow is a basin, by the world's own conditioning rule
    (world/hydrography.py ``_conditioning_kind``): a small shallow hollow is
    an artefact the world fills, and one shallow enough to cut through over
    a short way is breached; the rest hold water. The way through is at
    least the hollow's own radius, against the world's longest breach in its
    own cells."""
    if (area_km2 <= float(getattr(cfg, "hydro_micro_depression_area_km2", 1800.0))
            and depth_m <= float(getattr(cfg, "hydro_micro_depression_depth_m", 28.0))):
        return False
    radius_km = math.sqrt(area_km2 / math.pi)
    longest_km = float(getattr(cfg, "hydro_breach_max_length_cells", 18)) * world_cell_km
    return not (depth_m <= float(getattr(cfg, "hydro_breach_max_depth_m", 95.0))
                and radius_km <= longest_km)


# ---------------------------------------------------------------------------
# One tile
# ---------------------------------------------------------------------------

def _lake_regime(record: Mapping[str, Any], cfg, area_km2: float, depth_m: float) -> int:
    from .settled_water import REGIME_IDS
    if record["regime"] != "open":
        return int(REGIME_IDS[record["regime"]])
    small = (area_km2 < float(getattr(cfg, "lake_min_area_km2", 6000.0))
             or depth_m < float(getattr(cfg, "lake_min_depth_m", 55.0)))
    return int(REGIME_IDS["small_freshwater_lake"] if small else REGIME_IDS["open"])


#: A low coast: land falling no more than this many metres a kilometre to
#: where its water goes, within :data:`LOW_COAST_REACH_KM` of the sea, whose
#: water runs on over such ground to the sea (:func:`low_coast`).
LOW_COAST_M_PER_KM = 1.5
LOW_COAST_REACH_KM = 100.0


def low_coast(receiver: np.ndarray, flowing: np.ndarray, routing: np.ndarray,
              exits: np.ndarray, waters: np.ndarray, cell_km: float,
              sea_level: float, held: Optional[np.ndarray] = None) -> np.ndarray:
    """The cells of a low, gently sloping coast whose water :func:`hollow_courses`
    gathers as it gathers a flat's along a shore.

    Down an even slope to the sea steepest descent sends every cell's water
    straight to the shore, and every shore cell is a mouth of its own: on
    continent 3 of Quick seed 7 three in five of the low coast's ways into
    the sea drained their own cell alone, a comb of parallel runs. A low
    coastal plain's water gathers behind its beach ridges, dunes and levees
    into a few streams (relief its cells do not hold) and reaches the sea
    by them. These are the land cells within :data:`LOW_COAST_REACH_KM` of
    the sea falling no more than :data:`LOW_COAST_M_PER_KM` to their
    receiver (a shore cell to ``sea_level``), whose water stays on such
    ground until it enters the sea (``waters`` 0). The ``held`` cells (a
    river the step above or the world holds) keep their course, and water
    reaching one is not gathered."""
    import cv2
    shape = receiver.shape
    flat = routing.ravel()
    target = receiver.ravel()
    sea = np.asarray(waters).ravel() == 0
    if not sea.any():
        return np.zeros(shape, dtype=bool)
    ahead = np.maximum(target, 0)
    rows, cols = np.indices(shape)
    step_km = np.hypot(rows.ravel() - ahead // shape[1], cols.ravel() - ahead % shape[1]) * cell_km
    below = np.where(sea[ahead], float(sea_level), flat[ahead])
    fall = (flat - below) / np.maximum(step_km, 1e-9)
    near = cv2.distanceTransform((~sea.reshape(shape)).astype(np.uint8), cv2.DIST_L2, 5)
    kept = np.asarray(exits, dtype=bool)
    if held is not None:
        kept = kept | np.asarray(held, dtype=bool)
    gentle = (np.asarray(flowing, dtype=bool) & ~kept
              & (target >= 0).reshape(shape) & (fall <= LOW_COAST_M_PER_KM).reshape(shape)
              & (near * cell_km <= LOW_COAST_REACH_KM)).ravel()
    # Only those whose water stays on the low coast until it enters the sea.
    cells = np.arange(target.size)
    jump = np.where(gentle, target, cells)
    for _ in range(64):
        following = jump[jump]
        if np.array_equal(following, jump):
            break
        jump = following
    return (gentle & sea[jump]).reshape(shape)


def hollow_courses(window: TileWindow, radius_km: float, seed: int, receiver: np.ndarray,
                   flowing: np.ndarray, depth: np.ndarray, routing: np.ndarray,
                   exits: np.ndarray, wander, waters: Optional[np.ndarray] = None,
                   sea_level: Optional[float] = None, held: Optional[np.ndarray] = None):
    """``receiver`` with the courses across the hollows the flood filled
    (``depth`` metres above the routing surface) and across level ground
    (a cell whose receiver on ``routing`` is no lower: its flood parent)
    drawn down their own floors, as a sharpened window draws them
    (channel_wander.flat_courses), and the downstream-first order its edges
    then need (None where there is neither).

    The flood takes a filled hollow's cells in the order it reaches them,
    so each cell's flood parent, and the breach cut along those parents,
    runs straight for the outlet: across a lowland a few metres above the
    sea, whose every shallow dip is filled, a tile drew its rivers as long
    parallel diagonals, and a region's finer steps drew them on finer
    ground. Each hollow cell instead drains toward the hollow's deepest
    ground by the least cost of crossing it, its choice among the
    neighbours with less to cross varied by the cell's dither and its
    heading by the wander field, so courses gather and bend as water's do;
    every cell's water still leaves its hollow where it did, or for open
    water (``waters``: the sea 0, each lake its id and one, -1 off them),
    by the flat's natural outlets along that shore. Given ``sea_level``, a
    low coast's gentle slopes (:func:`low_coast`) are crossed the same way:
    their water gathers to a few mouths rather than one for every shore
    cell; the ``held`` cells (the rivers a step holds) keep their course. The grain, the
    dither and the wander are read off the sphere and the frame's own rows
    and columns, so neighbouring tiles agree."""
    from .channel_wander import cell_dither, flat_courses, flat_grain, upstream_first
    depth = np.where(flowing, np.maximum(np.asarray(depth, dtype=float), 0.0), 0.0)
    flat = routing.ravel()
    target = receiver.ravel()
    level = ((target >= 0) & (flat[np.maximum(target, 0)] >= flat)).reshape(receiver.shape)
    hollow = flowing & ~exits & ((depth > 0.0) | level)
    if waters is not None and sea_level is not None:
        hollow |= low_coast(receiver, flowing, routing, exits, waters, window.cell_km,
                            sea_level, held)
    if not hollow.any():
        return receiver, None
    shape = receiver.shape
    height, width = shape
    index = np.arange(height * width, dtype=np.int64).reshape(shape)
    rows, cols = np.indices(shape)
    # Clockwise from north (channel_wander's compass), a cell itself where
    # there is no neighbour.
    compass = ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))
    adjacent = np.empty((8, height * width), dtype=np.int64)
    distance = np.empty((8, height * width))
    for k, (dy, dx) in enumerate(compass):
        r, c = rows + dy, cols + dx
        inside = (r >= 0) & (r < height) & (c >= 0) & (c < width)
        adjacent[k] = np.where(inside, index[np.clip(r, 0, height - 1), np.clip(c, 0, width - 1)],
                               index).ravel()
        distance[k] = math.hypot(dy, dx) * window.cell_km * 1000.0
    lat = np.deg2rad(window.lat)
    lon = np.deg2rad(window.lon)
    cos = np.cos(lat)
    points = np.stack([cos * np.cos(lon), cos * np.sin(lon), np.sin(lat)], axis=-1) * radius_km
    grain = flat_grain(points.reshape(-1, 3), window.cell_km, int(seed))
    dither = cell_dither(rows + window.row0, cols + window.col0, int(seed)).ravel()
    down = flat_courses(receiver.ravel(), hollow.ravel(), depth.ravel(), grain, dither,
                        adjacent, distance, swing=None if wander is None else wander[0].ravel(),
                        waters=None if waters is None else np.asarray(waters).ravel())
    down = np.asarray(down, dtype=np.int64).reshape(shape)
    return down, upstream_first(down)[::-1]


def open_waters(land: np.ndarray, lake_id: np.ndarray) -> np.ndarray:
    """Each cell's body of open water for :func:`hollow_courses`: 0 the
    sea, a lake its id and one, -1 dry land."""
    lake_id = np.asarray(lake_id)
    return np.where(~np.asarray(land, dtype=bool), 0,
                    np.where(lake_id >= 0, lake_id.astype(np.int64) + 1, -1))


def _breach(z: np.ndarray, land: np.ndarray, filled: np.ndarray, parent: np.ndarray,
            seeds: np.ndarray) -> np.ndarray:
    """``regional_refinement_hydrology.breach`` where only ``seeds`` may let
    water off the ground: a cell beside water it may not enter (a lake the
    world routed past) with no lower ground about it is a pit, and is cut
    through along its flood parents like any other."""
    from .regional_refinement_settings import _OFFSETS
    routing = np.where(land, z, filled).astype(float).ravel()
    flat_parent = parent.ravel()
    flat_seed = seeds.ravel()
    height, width = z.shape
    padded = np.full((height + 2, width + 2), np.inf)
    padded[1:-1, 1:-1] = np.where(land, z, np.inf)
    lowest = np.full(z.shape, np.inf)
    for dy, dx in _OFFSETS:
        np.minimum(lowest, padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width], out=lowest)
    pits = np.flatnonzero((land & ~seeds & (lowest >= z)).ravel())
    if not pits.size:
        return routing.reshape(z.shape)
    values = routing.tolist()
    parents = flat_parent.tolist()
    step = 1e-3
    for pit in pits[np.argsort(routing[pits], kind="stable")].tolist():
        level = values[pit]
        cell = parents[pit]
        while cell >= 0:
            level -= step
            if values[cell] <= level:
                break
            values[cell] = level
            if flat_seed[cell]:
                break
            cell = parents[cell]
    return np.asarray(values).reshape(z.shape)


def _lake_entry(crop: WorldCrop, row: np.ndarray, col: np.ndarray) -> np.ndarray:
    """The world lake each fine cell's water may enter: the lake its world
    cell is part of, or the one its world cell drains into; -1 none."""
    fields = crop.fields
    land = np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields.get("lake", np.zeros(land.shape, bool)), dtype=bool)
    ids = np.where(lake, np.asarray(fields.get("lake_id", np.full(land.shape, -1)),
                                    dtype=np.int64), -1)
    channel = fields.get("channel_receiver")
    if channel is None:
        return ids[row, col]
    down = _crop_index(crop, np.asarray(channel, dtype=np.int64))
    down_lake = np.where(down >= 0, ids.ravel()[np.maximum(down, 0)], -1)
    own = ids[row, col]
    return np.where(own >= 0, own, down_lake[row, col])


def _drainable(lake_id: np.ndarray, sea: np.ndarray, may_enter: np.ndarray) -> np.ndarray:
    """For each of the eight moves out of each cell (``OFFSETS``), whether it
    leaves the ground for water the cell may drain into: the sea, or the
    lake ``may_enter`` names."""
    height, width = lake_id.shape
    padded_lake = np.full((height + 2, width + 2), -1, dtype=np.int64)
    padded_lake[1:-1, 1:-1] = lake_id
    padded_sea = np.zeros((height + 2, width + 2), dtype=bool)
    padded_sea[1:-1, 1:-1] = sea
    out = np.zeros((len(OFFSETS), height, width), dtype=bool)
    for k, (dy, dx) in enumerate(OFFSETS):
        window = (slice(1 + dy, 1 + dy + height), slice(1 + dx, 1 + dx + width))
        neighbour = padded_lake[window]
        out[k] = (padded_sea[window] & (neighbour < 0)) | ((neighbour >= 0) & (neighbour == may_enter))
    return out


def _receivers(routing: np.ndarray, land: np.ndarray, parent: np.ndarray, exits: np.ndarray,
               steps: list, surface: np.ndarray, drainable: np.ndarray) -> np.ndarray:
    """Steepest descent on the routing surface, to land or to open water, as
    ``regional_refinement_hydrology.receivers``, with each water cell at its
    own surface: the sea at sea level, a lake at its level. A cell beside a
    lake drains into it only where the lake is its steepest way down, so a
    lake's outflow leaves down its outlet's valley rather than back in.
    ``drainable`` (:func:`_drainable`) says which water each cell may enter."""
    from .regional_refinement_settings import _OFFSETS
    height, width = routing.shape
    padded = np.full((height + 2, width + 2), np.inf)
    padded[1:-1, 1:-1] = routing
    padded_land = np.zeros((height + 2, width + 2), dtype=bool)
    padded_land[1:-1, 1:-1] = land
    padded_surface = np.full((height + 2, width + 2), np.inf)
    padded_surface[1:-1, 1:-1] = surface
    best = np.zeros(routing.shape)
    receiver = np.full(routing.shape, -1, dtype=np.int64)
    rows, cols = np.indices(routing.shape)
    for k, (dy, dx) in enumerate(_OFFSETS):
        window = (slice(1 + dy, 1 + dy + height), slice(1 + dx, 1 + dx + width))
        neighbour = padded[window]
        target_is_land = padded_land[window]
        water = np.isfinite(padded_surface[window]) & ~target_is_land & drainable[k]
        drop = np.where(target_is_land & (neighbour < routing), (routing - neighbour) / steps[k], 0.0)
        drop = np.where(water, np.maximum(routing - padded_surface[window], 1e-6) / steps[k], drop)
        better = drop > best
        best = np.where(better, drop, best)
        receiver = np.where(better, (rows + dy) * width + (cols + dx), receiver)
    flat = routing.ravel()
    fallback = np.where((parent >= 0) & (flat[np.maximum(parent, 0)] <= routing), parent, -1)
    receiver = np.where(best > 0.0, receiver, fallback)
    receiver = np.where(exits, -1, receiver)
    return np.where(land, receiver, -1)


def _move_to_land(values: np.ndarray, land: np.ndarray, reach: int) -> np.ndarray:
    """Water injected on a water cell, moved to the nearest land cell within
    ``reach`` cells (the world's outlet beside a lake whose fine shore moved)."""
    out = values.copy()
    height, width = land.shape
    for r, c in zip(*np.nonzero((values != 0) & ~land)):
        best = None
        for radius in range(1, reach + 1):
            r0, r1 = max(r - radius, 0), min(r + radius + 1, height)
            c0, c1 = max(c - radius, 0), min(c + radius + 1, width)
            rows, cols = np.nonzero(land[r0:r1, c0:c1])
            if rows.size:
                d = (rows + r0 - r) ** 2 + (cols + c0 - c) ** 2
                k = int(np.argmin(d))
                best = (int(rows[k] + r0), int(cols[k] + c0))
                break
        if best is not None:
            out[best] += values[r, c]
            out[r, c] = 0.0
    return out


def tile_water(window: TileWindow, crop: WorldCrop, ground: Mapping[str, np.ndarray], cfg, *,
               seed: int, corridor_seed: int, order_fit: Sequence[float],
               deltas: Sequence[Mapping[str, float]], weights: Sequence[float],
               samples: Mapping[str, Mapping[str, Any]],
               timings: Optional[Dict[str, float]] = None,
               kept: Optional[np.ndarray] = None,
               earth: Optional[Mapping[str, Any]] = None) -> Dict[str, np.ndarray]:
    """The water of one tile's window on the stored ground (:func:`assemble`).
    Pure: reads ``crop`` and ``ground``, returns arrays. ``kept`` (None, or a
    mask) is the bowls and rims of the stamped lakes laid on the tile
    (world/craters.py ``kept_on``): their lakes are held by
    :func:`hollow_lakes`, and no channel is cut into them. ``earth`` (None
    off Real Earth) holds its lakes to their surveyed shores
    (world/earth_region_ground.py ``lake_ground``)."""
    import time
    from . import downscale as ds
    from .allocator import release_freed_blocks
    from .continent_terrain import parent_fields, tile_boundary
    from .regional_refinement_geometry import _neighbourhood
    from .regional_refinement_hydrology import (
        _downstream_order, priority_flood, prune_stubs)
    from .regional_refinement_settings import FLOOR_TEXTURE, MIN_CHANNEL_CELLS, MIN_HEAD_CELLS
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

    shape = window.shape
    factor = window.factor
    cell_km = window.cell_km
    area_km2 = cell_km * cell_km
    sea_level = float(getattr(cfg, "sea_level_m", 0.0))
    seconds_year = float(cfg.year_length_days) * float(cfg.day_length_hours) * 3600.0
    z = np.asarray(ground["elevation"], dtype=float)
    land = np.asarray(ground["land"], dtype=bool) & window.reached
    fields = crop.fields
    row, col = crop.cell_of(window.lat, window.lon)
    cell = row * crop.shape[1] + col
    world_land = np.asarray(fields["land"], dtype=bool)
    if "_airless" in fields:
        # A ring's strip beyond its field holds no water: its ice never
        # melts in the vacuum, and the air's rivers end at the field as the
        # World map's do (world/flat_climate.py).
        land = land & ~np.asarray(fields["_airless"], dtype=bool)[row, col]

    # -- the world's lakes, held at their level -------------------------------
    footprint = fields.get("sealed_runoff_mask")
    paved = (np.zeros_like(land) if footprint is None else
             np.asarray(footprint, dtype=bool)[row, col] & land)
    may = None
    if earth:
        from .earth_region_ground import lake_ground
        z, may = lake_ground(z, land, window, crop, earth, sea_level)
    lake_w, lake_level, lake_ids = world_lakes(window, crop, z, land & ~paved, may)
    flowing = land & ~lake_w
    lap("world_lakes")

    # -- the world at the window's edge ------------------------------------------
    # The lakes' outflows are let out below their fine shores (further down).
    boundary = tile_boundary(window, _without_outlets(crop))
    exits = boundary["exits"] & flowing
    world_lake = np.asarray(fields.get("lake", np.zeros(world_land.shape, bool)), dtype=bool)
    for sink in boundary["sinks"]:
        r, c = divmod(int(sink), crop.shape[1])
        if world_lake[r, c] and lake_w[cell == sink].any():
            continue          # its water ends in the lake drawn on the fine ground
        cells = np.flatnonzero((cell == sink).ravel() & flowing.ravel())
        if cells.size:
            exits.flat[cells[int(np.argmin(z.flat[cells]))]] = True
    inflow_area = _move_to_land(boundary["inflow_area"], flowing, factor)
    inflow_q = _move_to_land(boundary["inflow_discharge"], flowing, factor)
    # The world's standing water, where its routing surface stands above its
    # ground away from its lakes: the fine routing crosses it as the world's did.
    routing_z = z
    parent = parent_fields(window, crop)
    coarse_routing = parent.get("hydrology_routing_elevation_m")
    if coarse_routing is not None:
        coarse_lift = np.where(parent["land"], np.maximum(coarse_routing - parent["elevation"], 0.0),
                               0.0)
        if parent.get("lake") is not None:
            coarse_lift = np.where(np.asarray(parent["lake"], dtype=bool), 0.0, coarse_lift)
        if coarse_lift.max() > 0.5:
            smooth = ds._bilinear(parent["elevation"], factor)
            lift = ds._bilinear(coarse_lift, factor)
            routing_z = np.where(lift > 0.5, np.maximum(z, smooth + lift + FLOOR_TEXTURE * (z - smooth)),
                                 z)
    # The world's courses hold its rivers: the corridors the terrain cut, on
    # the same bends, deepened on the routing surface by the relief round
    # them, so no fine valley a world cell away takes a world river's water.
    # Only the rivers' own channels are cut into the ground, once they are
    # known (:func:`carve_channels`).
    hold = _course_hold(window, crop, z, corridor_seed)
    routing_z = np.where(flowing, routing_z - hold, routing_z)
    # A region's finer step keeps the step above's divides as well as its
    # courses (:func:`basin_walls`), never across a course; its hollows are
    # still the ground's own.
    natural_z = routing_z
    walls = None
    if getattr(crop, "nested", False):
        # A course crosses no divide of its own, but where a link runs
        # corner to corner the divides of the cells either side meet on it:
        # the deeper half of every course stays open.
        import cv2
        reach = np.ones((2 * window.factor + 1, 2 * window.factor + 1), np.uint8)
        deepest = cv2.dilate(hold.astype(np.float32), reach).astype(float)
        walls = basin_walls(window, crop, flowing) & ~((hold > 0.0) & (hold >= 0.5 * deepest))
    if walls is not None and walls.any():
        span = float(np.ptp(routing_z[flowing])) if flowing.any() else 0.0
        routing_z = np.where(walls, routing_z + DIVIDE_WALL_SPANS * span + DIVIDE_WALL_M,
                             routing_z)
    lap("boundary")

    # -- routing: priority flood, breaching, steepest descent, swing -----------
    steps = [np.full(shape, math.hypot(dy * cell_km, dx * cell_km)) for dy, dx in OFFSETS]
    # Water leaves the ground into the sea, or into the world lake its world
    # cell is part of or drains into; another lake beside it is a wall (the
    # world routed its river past that lake, not into it).
    may_enter = _lake_entry(crop, row, col)
    drainable = _drainable(lake_ids, ~land | ~window.reached, may_enter)
    seeds = (np.any(drainable, axis=0) | exits) & flowing
    filled, flood_parent, flood_order = priority_flood(routing_z, flowing, seeds)
    routing = _breach(routing_z, flowing, filled, flood_parent, seeds)
    surface = np.where(lake_w, lake_level, sea_level)
    receiver = _receivers(routing, flowing, flood_parent, exits, steps, surface, drainable)
    lap("route")
    # Open water stands at its surface for the swing too.
    wander = wander_fields(window, float(crop.radius_km), seed)
    swung = swing_on_plane(np.where(flowing, routing, np.minimum(routing, surface)), receiver,
                           flowing, exits | ~flowing, wander, cell_km,
                           scatter=even_scatter(window, float(crop.radius_km), seed))
    into = lake_ids.ravel()[np.maximum(swung, 0)].reshape(shape)
    receiver = np.where((swung >= 0) & (into >= 0) & (into != may_enter), receiver, swung)
    # Across the hollows the flood filled, down their own floors.
    receiver, order = hollow_courses(window, float(crop.radius_km), seed, receiver, flowing,
                                     filled - routing_z, routing, exits, wander,
                                     waters=open_waters(land, lake_ids), sea_level=sea_level,
                                     held=hold > 0.0)
    if paved.any():
        from .regional_refinement_hydrology import catchments_entering_paving
        affected = catchments_entering_paving(receiver, flowing, paved)
        if affected is not None:
            from .channel_wander import upstream_first
            natural = flowing & ~paved
            open_seeds = seeds & natural
            open_fill, open_parent, _ = priority_flood(routing_z, natural, open_seeds)
            open_surface = _breach(routing_z, natural, open_fill, open_parent, open_seeds)
            diverted = _receivers(open_surface, natural, open_parent, exits, steps, surface, drainable)
            receiver = np.where(affected, diverted, receiver)
            filled = np.where(affected, open_fill, filled)
            order = upstream_first(receiver.ravel())[::-1]
    if order is None:
        order = _downstream_order(routing, flood_order)
    discharge_names = ("discharge_mean_m3s", *(f"discharge_{s}_m3s" for s in SEASONS))
    released = {name: np.zeros(shape) for name in ("area", *discharge_names)}
    for at, values in _lake_releases(window, crop, receiver, flowing, lake_ids, discharge_names):
        for name, value in values.items():
            released[name].flat[at] += value
    inflow_area = inflow_area + released["area"]
    lap("swing")

    # -- drainage and the world's discharge, shared out -------------------------
    runoff_names = ("runoff_annual_mm", *(f"runoff_{s}_mm" for s in SEASONS))
    gains = world_gains(crop, discharge_names)
    world_area = crop.cell_area_km2()[row]
    weights_out = [np.where(flowing, area_km2, 0.0) + inflow_area]
    # Losses go where the water flows: by the drainage a first pass finds.
    (drainage_first,) = accumulate_many(weights_out, receiver, order, clamp=[False])
    blocks = crop.shape[0] * crop.shape[1]
    reach = window.reached.ravel()
    flat_cell = np.where(reach, cell.ravel(), blocks)
    carried = np.bincount(flat_cell, weights=np.where(flowing, drainage_first, 0.0).ravel(),
                          minlength=blocks + 1)
    # The share of each world cell the window holds (all of it but at the
    # window's edge), and its flowing ground.
    held = (np.bincount(flat_cell, weights=np.full(z.size, area_km2), minlength=blocks + 1)
            [flat_cell].reshape(shape) / world_area)
    ground_area = np.bincount(flat_cell, weights=np.where(flowing, area_km2, 0.0).ravel(),
                              minlength=blocks + 1)[flat_cell].reshape(shape)
    for qname, rname in zip(discharge_names, runoff_names):
        gain = np.r_[gains[qname].ravel(), 0.0][flat_cell].reshape(shape)
        # A world cell's gain goes on its fine land by each cell's own runoff
        # that season, the shares adding up to the part of it in the window.
        fine_runoff = np.where(flowing, np.maximum(np.asarray(ground.get(rname, np.zeros(shape)),
                                                              dtype=float), 0.0) * area_km2, 0.0)
        gathered = np.bincount(flat_cell, weights=fine_runoff.ravel(),
                               minlength=blocks + 1)[flat_cell].reshape(shape)
        share = np.where(gathered > 1e-12, fine_runoff / np.maximum(gathered, 1e-12),
                         area_km2 / np.maximum(ground_area, 1e-12)) * np.minimum(held, 1.0)
        by_flow = drainage_first / np.maximum(carried[flat_cell].reshape(shape), 1e-12)
        local = np.where(gain >= 0.0, gain * share, gain * by_flow)
        entering = inflow_q if qname == discharge_names[0] else _move_to_land(
            _season_boundary(crop, window, qname)["inflow_discharge"], flowing, factor)
        weights_out.append(np.where(flowing, local, 0.0) + entering + released[qname])
    totals = accumulate_many(weights_out, receiver, order,
                             clamp=[False] + [True] * len(discharge_names))
    drainage = np.where(flowing, totals[0], 0.0)
    flows = {name: np.where(flowing, np.maximum(t, 0.0), 0.0)
             for name, t in zip(discharge_names, totals[1:])}
    lap("accumulate")

    # -- the fine ground's own lakes: fill, spill, merge ------------------------
    if routing_z is not natural_z:
        # A divide raised for the routing fills no hollow: the hollows are
        # those of the ground with its courses held, as on a continent.
        filled = np.minimum(filled, priority_flood(natural_z, flowing, seeds)[0])
    hollow, hollow_level, records = hollow_lakes(
        z, flowing & ~paved, filled, receiver, flows["discharge_mean_m3s"], drainage, cfg, window, crop,
        ground, weights=weights, samples=samples, seconds_year=seconds_year, kept=kept)
    # What each lake loses leaves the water passing its outflow and every
    # cell below it; the seasons lose in proportion to their flow.
    target = receiver.ravel()
    flat_flows = {name: value.ravel().copy() for name, value in flows.items()}
    for record in records:
        loss = record["loss_m3s"]
        if loss <= 0.0:
            continue
        start = record["outflow_cell"]
        ratio = loss / max(float(flat_flows["discharge_mean_m3s"][start]), 1e-12)
        seasonal = {name: float(flat_flows[name][start]) * ratio for name in flat_flows}
        cursor, guard = start, 0
        while cursor >= 0 and flowing.flat[cursor] and guard < z.size:
            for name, amount in seasonal.items():
                flat_flows[name][cursor] = max(0.0, flat_flows[name][cursor] - amount)
            cursor = int(target[cursor])
            guard += 1
    flows = {name: value.reshape(shape) for name, value in flat_flows.items()}
    world_mean = np.asarray(fields.get("discharge_mean_m3s", np.zeros(world_land.shape)),
                            dtype=float)[row, col]
    mean = flows["discharge_mean_m3s"]
    ratio_of = {}
    for name in ("discharge_peak_m3s", "discharge_min_m3s"):
        world = np.asarray(fields.get(name, world_mean), dtype=float)[row, col]
        ratio_of[name] = np.where(world_mean > 1e-9, world / np.maximum(world_mean, 1e-9),
                                  1.0)
    flows["discharge_peak_m3s"] = mean * np.maximum(ratio_of["discharge_peak_m3s"], 1.0)
    flows["discharge_min_m3s"] = mean * np.clip(ratio_of["discharge_min_m3s"], 0.0, 1.0)
    lap("lakes")

    # -- rivers ------------------------------------------------------------------
    lake = lake_w | hollow
    parent_area = float(getattr(cfg, "river_threshold_km2", 9000.0))
    area_threshold = max(parent_area / factor ** 2, MIN_CHANNEL_CELLS * area_km2)
    mean_minimum = float(getattr(cfg, "river_min_mean_discharge_m3s", 6.0))
    peak_minimum = float(getattr(cfg, "river_min_peak_discharge_m3s", 18.0))
    size = np.clip(drainage / max(parent_area, 1e-6), 0.0, 1.0)
    peak = flows["discharge_peak_m3s"]
    active = (mean >= mean_minimum * size) | (peak >= peak_minimum * size)
    channels = flowing & (drainage >= area_threshold) & active
    world_rivers = np.asarray(fields.get("is_river", np.zeros(world_land.shape, bool)),
                              dtype=bool)
    world_drainage = np.asarray(fields.get("drainage_km2", np.zeros(world_land.shape)),
                                dtype=float)
    need = np.where(world_rivers, 0.5 * world_drainage, np.inf)[row, col]
    channels |= flowing & (drainage >= need) & (drainage >= area_threshold)
    salt = np.asarray(fields.get("salt_pan", np.zeros(world_land.shape, bool)), dtype=bool)
    channels &= ~(salt[row, col] & ~world_rivers[row, col])
    rivers = prune_stubs(channels & ~lake & ~paved, receiver, drainage, MIN_HEAD_CELLS)
    rivers = _continue_downstream(rivers, receiver, flowing & ~lake & ~paved)
    lap("rivers")

    # -- stream order, regimes, floodplains --------------------------------------
    a, b = (float(v) for v in order_fit)
    order_value = np.where(rivers, np.clip(np.round(a + b * np.log(np.maximum(drainage, 1e-9))),
                                           1, 127), 0)
    permanence = flows["discharge_min_m3s"] / np.maximum(mean, 1e-9)
    perennial = ((flows["discharge_min_m3s"] >= float(getattr(cfg,
                  "river_perennial_min_discharge_m3s", 2.0)) * size)
                 & (permanence >= float(getattr(cfg, "river_perennial_min_fraction", 0.12))))
    seasonal = mean >= mean_minimum * size
    regime = np.where(perennial, 1, np.where(seasonal, 2, 3))
    world_regime = np.asarray(fields.get("channel_regime_id", np.zeros(world_land.shape)),
                              dtype=np.int64)[row, col]
    regime = np.where(rivers, np.where(active, regime, np.maximum(world_regime, 1)), 0)
    bankfull = np.maximum(np.maximum(peak, mean), 0.01)
    bank_depth = np.clip(0.42 * bankfull ** 0.30, 0.18, 45.0)
    # The channels are cut into the ground, each world cell's mean kept
    # (the step above's cell's on a region's finer step): the ground every
    # view draws is the ground the water was routed on, and from here on
    # everything reads it.
    water_level = np.where(lake_w, lake_level, np.where(hollow, hollow_level, np.nan))
    water_level = np.where(land, water_level, sea_level)
    sill = outlet_sills(window, crop, z, land, lake_w, lake_level, lake_ids)
    cut, spread = rivers, land & ~lake & ~paved
    if kept is not None:
        # A stamped lake's bowl and rim are held as laid.
        cut, spread = rivers & ~kept, spread & ~kept
    z = carve_channels(z, cut, receiver, np.where(cut, bank_depth, 0.0), water_level,
                       window, crop, spread, sill=sill)
    flat_z = z.ravel()
    down = np.maximum(receiver.ravel(), 0)
    dr, dc = np.divmod(down, shape[1])
    rows_i, cols_i = np.divmod(np.arange(z.size), shape[1])
    step_km = np.hypot((dr - rows_i) * cell_km, (dc - cols_i) * cell_km).reshape(shape)
    channel_slope = np.clip((z - flat_z[down].reshape(shape)) / np.maximum(step_km * 1000.0, 1.0),
                            0.0, None)
    width_m = np.clip(4.8 * bankfull ** 0.5, 1.2, 2600.0)
    confinement = np.clip(0.18 + 18.0 * channel_slope, 0.0, 1.0)
    floodplain = np.where(rivers, np.clip(width_m / 1000.0 * (8.0 + 34.0 * (1.0 - confinement))
                                          * float(getattr(cfg, "floodplain_development", 1.0)),
                                          0.0, 95.0), 0.0)
    exposure = _flood_reach(z, rivers, receiver, order, step_km, floodplain, bank_depth, flowing)
    lap("rivers_detail")

    # -- basins: where each cell's water ends ------------------------------------
    world_basin = np.asarray(fields.get("drainage_basin_id", np.zeros(world_land.shape)),
                             dtype=np.int64)
    basin_near = crop.neighbourhood(world_basin, np.max)
    endorheic_world = np.asarray(fields.get("_endorheic", np.zeros(world_land.shape, bool)),
                                 dtype=bool)
    terminal_basin = np.where(world_basin > 0, world_basin, basin_near)[row, col]
    terminal_closed = endorheic_world[row, col]
    closed_lake = np.zeros(shape, dtype=bool)
    closed_id = np.full(shape, -1, dtype=np.int64)
    frame_w = window.frame.w
    for record in records:
        if record["regime"] != "open":
            pr, pc = divmod(int(record["pit"]), shape[1])
            closed_lake.flat[record["cells"]] = True
            closed_id.flat[record["cells"]] = FINE_ID_BASE + (window.row0 + pr) * frame_w \
                + (window.col0 + pc)
    basin, endorheic = _basins(receiver, order, flowing, terminal_basin, terminal_closed,
                               closed_lake, closed_id)
    basin = np.where(lake_w, np.asarray(world_basin)[row, col], basin)
    endorheic = np.where(lake_w, terminal_closed, endorheic)
    lap("basins")

    # -- lakes' records -----------------------------------------------------------
    lake_id = np.where(lake_w, lake_ids, -1)
    depth = np.where(lake_w, lake_level - z, 0.0)
    world_lake_regime = np.asarray(fields.get("lake_regime_id", np.zeros(world_land.shape)),
                                   dtype=np.int64)
    lake_regime = np.where(lake_w, crop.neighbourhood(world_lake_regime, np.max)[row, col], 0)
    for record in records:
        pr, pc = divmod(int(record["pit"]), shape[1])
        cells = record["cells"]
        lake_id.flat[cells] = FINE_ID_BASE + (window.row0 + pr) * frame_w + (window.col0 + pc)
        depth.flat[cells] = record["level"] - np.maximum(z.flat[cells], record["sediment_m"])
        lake_regime.flat[cells] = _lake_regime(record, cfg, cells.size * area_km2,
                                               float(np.max(depth.flat[cells])))
    lap("lake_records")

    # -- deltas at the fine mouths, wetland water, the water table ---------------
    mouth = rivers & ~flowing.ravel()[np.maximum(receiver, 0)].reshape(shape) & (receiver >= 0) \
        & ~lake.ravel()[np.maximum(receiver, 0)].reshape(shape)
    slope = np.asarray(ground.get("terrain_slope_m_m", np.zeros(shape)), dtype=float)
    delta = _delta_plains(window, mouth, mean, land & ~lake, z, slope, deltas, factor)
    wetland = _wetland_water(window, ground, land & ~lake, lake, rivers, floodplain, delta,
                             slope, weights)
    depth_to_water = _water_table(window, crop, z, land, rivers | lake)
    aquifer_id = np.asarray(fields.get("aquifer_id", np.full(world_land.shape, -1)))[row, col]
    thickness = crop.bilinear(np.asarray(fields.get("aquifer_thickness_m",
                                                    np.zeros(world_land.shape)), dtype=float),
                              *crop.local(window.lat, window.lon))
    lap("surface_water")

    direction = _direction_codes(receiver, shape)
    out = {
        "sealed_runoff_mask": paved,
        "flow_direction": np.where(land, direction, -1),
        "drainage_km2": drainage,
        **flows,
        "is_river": rivers, "stream_order": order_value, "channel_regime_id": regime,
        "drainage_basin_id": np.where(land, basin, 0), "endorheic": land & endorheic,
        "lake": lake, "lake_id": np.where(lake, lake_id, -1),
        "lake_depth_m": np.where(lake, depth, 0.0), "lake_regime_id": np.where(lake, lake_regime, 0),
        "floodplain_width_km": floodplain, "floodplain_exposure": exposure,
        "delta": delta, "wetland_water": wetland,
        "aquifer_id": np.where(land, aquifer_id, -1),
        "aquifer_thickness_m": np.where(land & (aquifer_id >= 0), thickness, 0.0),
        "depth_to_water_m": depth_to_water,
        "elevation": z,
        "lake_records": [{k: v for k, v in r.items() if k != "cells"} for r in records],
    }
    return out


#: How high a divide of the step above stands on a region's finer step's
#: routing surface: this many times the window's relief, and metres more.
DIVIDE_WALL_SPANS = 2.0
DIVIDE_WALL_M = 100.0


def basin_walls(window: TileWindow, crop: WorldCrop, flowing: np.ndarray) -> np.ndarray:
    """The step above's divides on a region's finer step: its fine cells on
    the edge between two cells of the step above whose water ends in
    different places (the sea at different mouths, different lakes, a sink,
    or where it leaves the crop).

    The step above's rivers are held as corridors, but its divides are not,
    and the fine relief within its cells can tip a whole side valley's water
    over a divide into the next basin, so the step above's largest rivers
    lost up to half their catchment. Raised on the routing surface (never
    on the ground), the divides keep each basin's water in it. One side of
    each divide is enough: any step across it starts or ends on a wall
    cell. ``crop`` is the step above (``region_steps.LevelCrop``), with its
    ``channel_receiver``."""
    fields = crop.fields
    receiver = np.asarray(fields["channel_receiver"], dtype=np.int64).ravel()
    # Each cell's last cell downstream, by pointer doubling.
    terminal = np.arange(receiver.size)
    after = np.where(receiver >= 0, receiver, terminal)
    for _ in range(int(math.ceil(math.log2(max(receiver.size, 2)))) + 1):
        terminal = after[terminal]
        after = after[after]
    lake = np.asarray(fields.get("lake", np.zeros(crop.shape, bool)), dtype=bool).ravel()
    ids = np.asarray(fields.get("lake_id", np.full(crop.shape, -1)), dtype=np.int64).ravel()
    # Water that ends in a lake ends in the whole lake, not in one of its cells.
    label = np.where(lake[terminal] & (ids[terminal] >= 0), -2 - ids[terminal], terminal)
    row, col = crop.cell_of(window.lat, window.lon)
    fine = label.reshape(crop.shape)[row, col]
    height, width = fine.shape
    padded = np.pad(fine, 1, mode="edge")
    ground = np.pad(flowing, 1)
    walls = np.zeros(fine.shape, dtype=bool)
    for dy, dx in OFFSETS:
        near = (slice(1 + dy, 1 + dy + height), slice(1 + dx, 1 + dx + width))
        walls |= (padded[near] > fine) & ground[near]
    return walls & flowing


def _course_segments(window: TileWindow, crop: WorldCrop) -> List[Tuple[Any, Any, float]]:
    """The world's river links on the window's fine cells, as
    ``continent_terrain.tile_boundary`` places them, and the links already
    gathering ``FLOW_PATH_MIN_CELLS`` of catchment at ``FLOW_PATH_WEIGHT``
    (they keep the world's basins: without them the fine relief can tip a
    whole world valley's water into its neighbour's). Each is weighted by
    how much of the water near it it carries: the square root of its
    catchment over the largest within two world cells. Where two world
    rivers run side by side the larger holds the deeper course, so its water
    does not cross into the smaller's; a river alone holds its own fully."""
    from .regional_refinement_hydrology import _channel_receivers
    from .regional_refinement_settings import FLOW_PATH_MIN_CELLS, FLOW_PATH_WEIGHT
    fields = crop.fields
    land = np.asarray(fields["land"], dtype=bool)
    rivers = np.asarray(fields.get("is_river", np.zeros(crop.shape, bool)), dtype=bool)
    area = np.asarray(fields.get("drainage_km2", np.zeros(crop.shape)), dtype=float)
    paths = land & ~rivers & (area >= FLOW_PATH_MIN_CELLS * crop.cell_area_km2()[:, None])
    if not (rivers | paths).any():
        return []
    receiver = _channel_receivers(fields)
    drainage = np.where(rivers | paths, area, 0.0)
    largest = drainage
    for _ in range(2):
        largest = crop.neighbourhood(largest, np.max)
    weight = np.sqrt(drainage / np.maximum(largest, 1e-9)) * np.where(rivers, 1.0, FLOW_PATH_WEIGHT)
    if getattr(crop, "nested", False):
        # A region's finer step holds the step above's rivers and paths
        # along their bends (:func:`_course_fixed`).
        return []
    courses = getattr(crop, "courses", None)
    if courses:
        # A region's first step holds the World map's drawn courses
        # (``continent_terrain.tile_boundary``), each step weighted by the
        # course's own drainage there; a river link no course draws keeps
        # its segment.
        covered = np.zeros(crop.shape, dtype=bool)
        flat = np.asarray(courses.get("covered") or (), dtype=np.int64)
        r, c = np.divmod(flat, crop.width)
        covered[r - crop.row0, (c - crop.col0) % crop.width] = True
        weight = np.where(rivers & covered, 0.0, weight)
    shape = window.shape

    def place(global_rows, global_cols):
        return crop.place(window, global_rows, global_cols)

    rows_c, cols_c = np.nonzero((rivers | paths) & (receiver >= 0))
    target = receiver[rows_c, cols_c].astype(np.int64)
    here_y, here_x = place(crop.rows[rows_c], crop.cols[cols_c])
    there_y, there_x = place(*np.divmod(target, crop.width))

    def inside(y, x):
        return np.isfinite(y) & np.isfinite(x) & (y >= 0) & (y < shape[0]) & (x >= 0) & (x < shape[1])

    keep = (inside(here_y, here_x) | inside(there_y, there_x)) & np.isfinite(there_y) \
        & np.isfinite(there_x) & (weight[rows_c, cols_c] > 0.0)
    return [((float(here_y[k]), float(here_x[k])), (float(there_y[k]), float(there_x[k])),
             float(weight[rows_c[k], cols_c[k]])) for k in np.flatnonzero(keep)]


def _course_fixed(window: TileWindow, crop: WorldCrop,
                  seed: Optional[int] = None) -> List[Tuple[Any, Any, float]]:
    """The drawn courses a region's first step holds (``crop.courses``), as
    ``_course_segments`` weights the links: the square root of the course's
    drainage over the largest within two world cells. A finer step's
    (``crop.nested``) are the step above's rivers along the bends its ground
    was cut by (``continent_terrain.bent_links``, the step's ``seed``),
    weighted as their links are."""
    from .continent_terrain import bent_links, course_segments
    fields = crop.fields
    rivers = np.asarray(fields.get("is_river", np.zeros(crop.shape, bool)), dtype=bool)
    area = np.asarray(fields.get("drainage_km2", np.zeros(crop.shape)), dtype=float)
    largest = np.where(rivers, area, 0.0)
    for _ in range(2):
        largest = crop.neighbourhood(largest, np.max)
    if getattr(crop, "nested", False) and seed is not None:
        # Weighted as :func:`_course_segments` weights the links.
        from .regional_refinement_hydrology import _channel_receivers
        from .regional_refinement_settings import FLOW_PATH_MIN_CELLS, FLOW_PATH_WEIGHT
        land = np.asarray(fields["land"], dtype=bool)
        paths = land & ~rivers & (area >= FLOW_PATH_MIN_CELLS * crop.cell_area_km2()[:, None])
        drainage = np.where(rivers | paths, area, 0.0)
        largest = drainage
        for _ in range(2):
            largest = crop.neighbourhood(largest, np.max)
        share = (np.sqrt(drainage / np.maximum(largest, 1e-9))
                 * np.where(rivers, 1.0, FLOW_PATH_WEIGHT)).ravel()
        # A course is held no shallower than anywhere above it: a river
        # coming beside a larger one was held less deep there, and the hold
        # standing a step higher than above it is a hollow its water left
        # by a straight breach across the corridor, off its course.
        receiver = np.asarray(_channel_receivers(fields), dtype=np.int64).ravel()
        links = np.flatnonzero((share > 0.0) & (receiver >= 0))
        links = links[share[receiver[links]] > 0.0]
        for _ in range(share.size):
            deeper = share.copy()
            np.maximum.at(deeper, receiver[links], share[links])
            if np.array_equal(deeper, share):
                break
            share = deeper
        out = []
        for cell, points in bent_links(window, crop, seed).items():
            weight = float(share[cell])
            if weight > 0.0:
                out.extend((p, q, weight) for p, q in zip(points[:-1], points[1:]))
        return out
    found = course_segments(window, crop)
    if not found:
        return []
    return [(a, b, float(np.sqrt(min(flow / max(float(largest[row, col]), 1e-9), 1.0))))
            for a, b, flow, row, col in found]


def _course_hold(window: TileWindow, crop: WorldCrop, z: np.ndarray, seed: int,
                 relief: Optional[np.ndarray] = None) -> np.ndarray:
    """How far the routing surface is lowered along the world's rivers, m:
    the terrain's corridors (world/continent_terrain.py, the same noise and
    bends), as deep as the fine relief within a world cell of them (or
    ``relief``, m, where the caller gives it), the deepest for the river
    carrying most of the water near it."""
    import cv2
    from . import downscale as ds
    from .continent_terrain import WARP_COL_SALT, WARP_ROW_SALT
    from .continent_tiles import coordinate_fbm
    from .regional_refinement_hydrology import corridor_depth
    segments = _course_segments(window, crop)
    fixed = _course_fixed(window, crop, seed)
    if not segments and not fixed:
        return np.zeros(z.shape)
    factor = window.factor
    world_km = window.cell_km * factor
    if relief is None:
        kernel = np.ones((2 * factor + 1, 2 * factor + 1), np.uint8)
        ground = z.astype(np.float32)
        relief = (cv2.dilate(ground, kernel) - cv2.erode(ground, kernel)).astype(float)

    def noise(salt):
        return coordinate_fbm(seed ^ salt, window.y_km, window.x_km, world_km, 3, ds.HURST)

    return corridor_depth(z.shape, segments, factor, relief, None,
                          warp_noise=(noise(WARP_ROW_SALT), noise(WARP_COL_SALT)), fixed=fixed)


def _without_outlets(crop: WorldCrop) -> WorldCrop:
    """``crop`` without its lakes' outlets: the boundary then carries only the
    water crossing the window's edge."""
    fields = dict(crop.fields)
    fields.pop("lake_outlet", None)
    return crop.with_fields(fields)


def _lake_releases(window: TileWindow, crop: WorldCrop, receiver: np.ndarray,
                   flowing: np.ndarray, lake_id: np.ndarray, names: Sequence[str]):
    """Where each world lake's outflow is let out on the fine ground, and how
    much: its catchment and each discharge (``lake_release``, the world's
    outflow at its outlet cell).

    The world lets a lake's water out at its outlet cell. On the fine ground
    the lake's shore may reach into that cell, and water let out on the
    shore runs straight back in; so it is let out at the first fine cell
    along the world's outflow (from the outlet's centre towards the cell it
    drains to) whose water does not return to the lake.
    """
    from .continent_terrain import _release
    from .regional_refinement_hydrology import _channel_receivers
    fields = crop.fields
    outlets = fields.get("lake_outlet")
    if outlets is None:
        return []
    land = np.asarray(fields["land"], dtype=bool)
    outlets = np.asarray(outlets, dtype=bool) & land
    if not outlets.any():
        return []
    world_receiver = _channel_receivers(fields)
    drainage = np.asarray(fields["drainage_km2"], dtype=float)
    ids = np.where(np.asarray(fields.get("lake", np.zeros(land.shape, bool)), dtype=bool),
                   np.asarray(fields.get("lake_id", np.full(land.shape, -1)), dtype=np.int64), -1)
    area_row = crop.cell_area_km2()
    shape = window.shape
    target = receiver.ravel()
    flat_lake = lake_id.ravel()
    ground = flowing.ravel()
    walk = 4 * window.factor

    def place(row, col):
        y, x = crop.place(window, row, col)
        return float(y), float(x)

    def inside(y, x):
        return math.isfinite(y) and math.isfinite(x) and 0 <= y < shape[0] and 0 <= x < shape[1]

    def returns(start, own):
        cursor = start
        for _ in range(walk):
            if flat_lake[cursor] in own:
                return True
            if not ground[cursor]:
                return False
            cursor = int(target[cursor])
            if cursor < 0:
                return False
        return False

    beside = crop.neighbourhood(ids, lambda values, axis: values)
    out = []
    for r, c in zip(*np.nonzero(outlets)):
        release = _release(fields, crop, int(r), int(c), float(area_row[r]))
        if release <= 0.0:
            continue
        y0, x0 = place(int(crop.rows[r]), int(crop.cols[c]))
        if not inside(y0, x0):
            continue
        own = set(int(v) for v in beside[:, r, c] if v >= 0)
        down = int(world_receiver[r, c])
        y1, x1 = place(*divmod(down, crop.width)) if down >= 0 else (y0, x0)
        at = None
        for t in np.linspace(0.0, 1.5, 25):
            y, x = y0 + (y1 - y0) * t, x0 + (x1 - x0) * t
            if not inside(y, x):
                break
            k = int(y) * shape[1] + int(x)
            if ground[k] and not returns(k, own):
                at = k
                break
        if at is None:
            k = int(y0) * shape[1] + int(x0)
            moved = _move_to_land(np.where(np.arange(flowing.size) == k, 1.0, 0.0).reshape(shape),
                                  flowing, window.factor)
            hit = np.flatnonzero(moved.ravel())
            if not hit.size:
                continue
            at = int(hit[0])
        share = release / max(float(drainage[r, c]), 1e-9)
        values = {"area": release}
        for name in names:
            values[name] = float(np.asarray(fields.get(name, np.zeros(land.shape)))[r, c]) * share
        out.append((at, values))
    return out


def _season_boundary(crop: WorldCrop, window: TileWindow, name: str):
    """The window's boundary carrying a season's discharge for the mean's."""
    from .continent_terrain import tile_boundary
    fields = dict(crop.fields)
    fields.pop("lake_outlet", None)
    fields["discharge_mean_m3s"] = fields.get(name, fields.get("discharge_mean_m3s"))
    return tile_boundary(window, crop.with_fields(fields))


def _continue_downstream(rivers: np.ndarray, receiver: np.ndarray, flowing: np.ndarray) -> np.ndarray:
    """A river runs on until it reaches the sea, a lake, a sink or the edge:
    every flowing cell below a river cell is river."""
    out = rivers.ravel().copy()
    target = receiver.ravel()
    ground = flowing.ravel()
    for head in np.flatnonzero(out).tolist():
        cursor = int(target[head])
        while cursor >= 0 and ground[cursor] and not out[cursor]:
            out[cursor] = True
            cursor = int(target[cursor])
    return out.reshape(rivers.shape)


def _sources_first(rivers: np.ndarray, receiver: np.ndarray) -> List[int]:
    """The river cells, each after every river cell above it."""
    flat = rivers.ravel()
    target = receiver.ravel()
    cells = np.flatnonzero(flat)
    down = target[cells]
    joins = down[(down >= 0)]
    joins = joins[flat[joins]]
    above = np.bincount(joins, minlength=flat.size).tolist()
    target_list = target.tolist()
    ready = [int(c) for c in cells.tolist() if above[c] == 0]
    out: List[int] = []
    while ready:
        cell = ready.pop()
        out.append(cell)
        nxt = target_list[cell]
        if nxt >= 0 and flat[nxt]:
            above[nxt] -= 1
            if above[nxt] == 0:
                ready.append(nxt)
    return out


def carve_channels(z: np.ndarray, rivers: np.ndarray, receiver: np.ndarray, depth: np.ndarray,
                   water_level: np.ndarray, window: TileWindow, crop: WorldCrop,
                   spread: np.ndarray, sill: Optional[np.ndarray] = None) -> np.ndarray:
    """The ground with its rivers' channels cut in, so every river runs
    downhill on the ground every view draws.

    Each river cell is lowered by its channel's depth (``depth``, m, by its
    discharge), then its bed runs no higher than the bed above it, source
    to mouth: where the water was routed through a sill (a breach, a held
    course) the channel is cut through it at the level of the reach above.
    No bed is cut below the water beside it (``water_level``: the sea's or
    a lake's surface on water cells, NaN on land), nor below the water its
    river runs into further down, so no carved channel stands below a lake
    or the sea. A bed is only ever lowered.

    What is cut is put back on the same parent cell (``crop``'s cell: the
    world's, or the step above's on a region's finer step): a slight rise
    over its ``spread`` cells (its dry ground off the rivers), smooth across
    the parent cells' edges, so each parent cell's mean height is what it
    was. A parent cell with no such ground takes it back on its rivers.

    ``sill`` (NaN off it) is the level of the lake each outlet cell holds in
    (:func:`outlet_sills`): those cells are raised to it first, so the lake
    stands behind a sill at its level, its river leaves over the sill and is
    cut down from there. Where a parent cell raises more than it cuts, its
    dry ground falls to keep its mean, never below the water beside it."""
    shape = z.shape
    flat_z = np.asarray(z, dtype=float).ravel()
    river = rivers.ravel()
    sill_level = (np.full(flat_z.shape, np.nan) if sill is None
                  else np.asarray(sill, dtype=float).ravel())
    raised = np.isfinite(sill_level) & (flat_z < sill_level + RIVER_FLOOR_M)
    if not river.any() and not raised.any():
        return np.asarray(z, dtype=float).copy()
    ground = np.where(raised, sill_level + RIVER_FLOOR_M, flat_z)
    target = receiver.ravel()
    height, width = shape
    level = np.where(np.isfinite(water_level), water_level, -np.inf)
    padded = np.full((height + 2, width + 2), -np.inf)
    padded[1:-1, 1:-1] = level
    beside = np.full(shape, -np.inf)
    for dy, dx in OFFSETS:
        np.maximum(beside, padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width], out=beside)
    floor = np.where(river, beside.ravel() + RIVER_FLOOR_M, -np.inf)
    order = _sources_first(rivers, receiver)
    # The water a river runs into floors it all the way up.
    floor_list = floor.tolist()
    for cell in reversed(order):
        nxt = int(target[cell])
        if nxt >= 0 and river[nxt] and floor_list[nxt] > floor_list[cell]:
            floor_list[cell] = floor_list[nxt]
    floor = np.asarray(floor_list)
    bed = np.where(river, np.minimum(ground, np.maximum(ground - np.asarray(depth, dtype=float)
                                                        .ravel(), floor)), ground)
    bed_list = bed.tolist()
    for cell in order:
        nxt = int(target[cell])
        if nxt >= 0 and river[nxt]:
            cap = max(bed_list[cell], floor_list[nxt])
            if bed_list[nxt] > cap:
                bed_list[nxt] = cap
    bed = np.asarray(bed_list)
    # Each parent cell's mean over the window, put back on its dry ground off
    # the rivers and sills: spread smoothly across the parent cells' edges (a
    # rise stepping at every edge would draw the parent grid in the relief),
    # then exact per parent cell. A parent cell that cut more than it raised
    # never lowers that ground (a shore would fall below the lake beside it);
    # one that raised more lowers it no further than the water beside it.
    from .continent_climate import keep_means
    row, col = crop.cell_of(window.lat, window.lon)
    blocks = crop.shape[0] * crop.shape[1]
    reached = window.reached.ravel()
    block = np.where(reached, (row * crop.shape[1] + col).ravel(), blocks)
    takers = spread.ravel() & ~river & ~raised & reached
    total = np.bincount(block, weights=flat_z, minlength=blocks + 1)
    fixed = np.bincount(block, weights=np.where(takers, 0.0, bed), minlength=blocks + 1)
    count = np.bincount(block, weights=takers.astype(float), minlength=blocks + 1)
    goal = np.where(count > 0, (total - fixed) / np.maximum(count, 1.0), np.nan)[:blocks]
    # What each parent cell cut, less what it raised.
    volume = np.bincount(block, weights=np.where(takers, 0.0, flat_z - bed),
                         minlength=blocks + 1)
    shore = np.where(np.isfinite(beside.ravel()), np.minimum(beside.ravel(), bed), -np.inf)
    low = np.where(volume[block] < 0.0, np.maximum(bed - CARVE_RISE_ROOM_M, shore), bed)
    out = keep_means(bed.reshape(shape), window, crop, goal.reshape(crop.shape),
                     where=takers.reshape(shape), low=low.reshape(shape),
                     high=bed.reshape(shape) + CARVE_RISE_ROOM_M).ravel()
    # A parent cell with no such ground takes back what was cut on its rivers.
    rivers_in = np.bincount(block, weights=(river & reached).astype(float), minlength=blocks + 1)
    bare = (count == 0) & (rivers_in > 0)
    bare[blocks] = False
    back = river & reached & bare[block]
    out = np.where(back, bed + volume[block] / np.maximum(rivers_in[block], 1.0), out)
    return out.reshape(shape)


def _direction_codes(receiver: np.ndarray, shape) -> np.ndarray:
    """Each cell's receiver as a move code into :data:`OFFSETS`, -1 none."""
    rows, cols = np.indices(shape)
    valid = receiver >= 0
    tr, tc = np.divmod(np.where(valid, receiver, 0), shape[1])
    code = np.full(shape, -1, dtype=np.int64)
    for k, (dy, dx) in enumerate(OFFSETS):
        code = np.where(valid & (tr - rows == dy) & (tc - cols == dx), k, code)
    return code


def _basins(receiver, order, flowing, terminal_basin, terminal_closed, closed_lake, closed_id):
    """Each cell's basin and whether it is closed, downstream cells first:
    a cell takes its receiver's, a cell whose water leaves the ground (the
    sea, a lake, an exit) the world's basin there, and a closed lake's cells
    and every cell draining to them a closed basin of their own."""
    basin = terminal_basin.ravel().astype(np.int64).copy()
    closed = terminal_closed.ravel().copy()
    target = receiver.ravel()
    ground = flowing.ravel()
    lake = closed_lake.ravel()
    lake_basin = closed_id.ravel()
    basin_list = basin.tolist()
    closed_list = closed.tolist()
    for index in order.tolist():
        if not ground[index]:
            continue
        if lake[index]:
            basin_list[index] = int(lake_basin[index])
            closed_list[index] = True
            continue
        down = int(target[index])
        if down >= 0 and ground[down]:
            basin_list[index] = basin_list[down]
            closed_list[index] = closed_list[down]
    shape = receiver.shape
    return (np.asarray(basin_list, dtype=np.int64).reshape(shape),
            np.asarray(closed_list, dtype=bool).reshape(shape))


def _flood_reach(z, rivers, receiver, order, step_km, floodplain, bank_depth, flowing):
    """How exposed each cell is to its river's flood, 0 to 1: a cell within
    half its river's floodplain (measured along its flow to the river) and
    no higher above the river than :data:`FLOOD_DEPTHS` bankfull depths is
    exposed, the more the lower it stands."""
    target = receiver.ravel().tolist()
    river = rivers.ravel()
    ground = flowing.ravel()
    steps = step_km.ravel().tolist()
    reached = np.full(z.size, -1, dtype=np.int64)
    reached_list = reached.tolist()
    distance = [0.0] * z.size
    for index in order.tolist():          # downstream cells first
        if not ground[index]:
            continue
        if river[index]:
            reached_list[index] = index
            distance[index] = 0.0
            continue
        down = target[index]
        if down >= 0 and reached_list[down] >= 0:
            reached_list[index] = reached_list[down]
            distance[index] = distance[down] + steps[index]
    reached = np.asarray(reached_list, dtype=np.int64)
    distance = np.asarray(distance)
    has = reached >= 0
    at = np.maximum(reached, 0)
    flat_z = z.ravel()
    height = flat_z - flat_z[at]
    half = floodplain.ravel()[at] / 2.0
    reach_m = FLOOD_DEPTHS * bank_depth.ravel()[at]
    exposure = np.where(has & (distance <= half),
                        np.clip(1.0 - height / np.maximum(reach_m, 1e-6), 0.0, 1.0), 0.0)
    exposure = np.where(river, 1.0, exposure)
    return exposure.reshape(z.shape)


def _delta_plains(window: TileWindow, mouth, mean, ground, z, slope, deltas, factor):
    """The world's deltas on the fine ground: low, flat land within the
    delta's reach of its fine mouth (the mouth carrying the most water near
    the world's), as world/biomes.py reads them."""
    from .biomes import DELTA_PLAIN_MAX_ELEVATION_M, DELTA_PLAIN_MAX_SLOPE
    out = np.zeros(z.shape, dtype=bool)
    if not deltas or not mouth.any():
        return out
    frame = window.frame
    mouth_rows, mouth_cols = np.nonzero(mouth)
    mouth_x = window.x_km[mouth_cols]
    mouth_y = window.y_km[mouth_rows]
    low = ground & (z < DELTA_PLAIN_MAX_ELEVATION_M) & (slope < DELTA_PLAIN_MAX_SLOPE)
    xx, yy = np.meshgrid(window.x_km, window.y_km)
    near_km = 1.5 * factor * window.cell_km
    for delta in deltas:
        x, y = frame.forward_km(np.array(delta["lat"]), np.array(delta["lon"]))
        x, y = float(x), float(y)
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        if not (window.x_km[0] - near_km <= x <= window.x_km[-1] + near_km
                and window.y_km[-1] - near_km <= y <= window.y_km[0] + near_km):
            continue
        close = np.hypot(mouth_x - x, mouth_y - y) <= near_km
        if not close.any():
            continue
        k = np.flatnonzero(close)[int(np.argmax(mean[mouth_rows[close], mouth_cols[close]]))]
        reach = max(float(delta["reach_km"]), window.cell_km)
        out |= low & (np.hypot(xx - mouth_x[k], yy - mouth_y[k]) <= reach)
    return out


def _wetland_water(window: TileWindow, ground, open_ground, lake, rivers, floodplain, delta,
                   slope, weights):
    """What keeps fine ground wet (:data:`WETLAND_SOURCES`), by the biomes'
    own rules (world/biomes.py ``wetland_classes``) on the fine slopes: a
    wide floodplain on almost no gradient, a lake's flat shore, a delta's
    plain, a rain surplus on ground too flat to shed it."""
    from .biomes import (BOG_MAX_SLOPE, BOG_MOISTURE_INDEX, DESERT_FLOODPLAIN_SLOPE,
                         FLOODPLAIN_REACH_KM, FLOODPLAIN_WETLAND_SHARE, FLOODPLAIN_WETLAND_SLOPE,
                         HOLDRIDGE_PET_MM_PER_C, LAKE_FRINGE_MAX_SLOPE)
    from .continent_climate import _box_mean
    from .regional_refinement_geometry import _neighbourhood
    aridity = np.asarray(ground["aridity"], dtype=float)
    radius = max(1, int(round(FLOODPLAIN_REACH_KM / window.cell_km)))
    share = np.where(rivers, floodplain / window.cell_km, 0.0)
    land = open_ground.astype(float)
    around = _box_mean(share * land, radius) / np.maximum(_box_mean(land, radius), 1e-6)
    grade = np.where(aridity < 0.5, DESERT_FLOODPLAIN_SLOPE, FLOODPLAIN_WETLAND_SLOPE)
    flood = open_ground & (around >= FLOODPLAIN_WETLAND_SHARE) & (slope < grade)
    lakeside = open_ground & _neighbourhood(lake, np.max) & (slope < LAKE_FRINGE_MAX_SLOPE) \
        & (aridity >= 0.5)
    temps = np.stack([np.asarray(ground[f"season_{s}_temperature"], dtype=float) for s in SEASONS])
    bio = np.tensordot(np.asarray(weights, dtype=float), np.clip(temps, 0.0, 30.0), axes=1)
    moisture = np.asarray(ground["precip_annual"], dtype=float) \
        / np.maximum(HOLDRIDGE_PET_MM_PER_C * bio, 30.0)
    rain = open_ground & (moisture >= BOG_MOISTURE_INDEX) & (slope < BOG_MAX_SLOPE)
    code = WETLAND_SOURCES
    out = np.where(rain, code["rain"], code["none"])
    out = np.where(lakeside, code["lakeside"], out)
    out = np.where(flood, code["flood"], out)
    out = np.where(delta & open_ground, code["delta"], out)
    return out.astype(np.int8)


def _water_table(window: TileWindow, crop: WorldCrop, z, land, surface_water):
    """Depth to the water table on the fine ground, m: the world's water
    table, smooth between its cells, raised and lowered with
    :data:`WATER_TABLE_RELIEF_SHARE` of the fine relief; at the surface
    under rivers and lakes."""
    fields = crop.fields
    if "depth_to_water_m" not in fields:
        return np.zeros(z.shape)
    world_z = np.asarray(fields["elevation"], dtype=float)
    table = world_z - np.asarray(fields["depth_to_water_m"], dtype=float)
    fy, fx = crop.local(window.lat, window.lon)
    smooth_table = crop.bilinear(table, fy, fx)
    smooth_ground = crop.bilinear(world_z, fy, fx)
    depth = (smooth_ground - smooth_table) + (1.0 - WATER_TABLE_RELIEF_SHARE) * (z - smooth_ground)
    return np.where(land & ~surface_water, np.maximum(depth, 0.0), 0.0)


# ---------------------------------------------------------------------------
# The continent's reach graph
# ---------------------------------------------------------------------------

#: How a reach ends (``reach_end``).
REACH_ENDS = {"junction": 0, "sea": 1, "lake": 2, "land": 3, "edge": 4, "sink": 5}


def _frame_receivers(code: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Each frame cell's receiver (flat frame index, -1 none) from its
    ``flow_direction``, and whether its water leaves the frame."""
    height, width = code.shape
    code = np.asarray(code, dtype=np.int64)
    rows, cols = np.indices(code.shape)
    dy = np.array([o[0] for o in OFFSETS] + [0])[code]
    dx = np.array([o[1] for o in OFFSETS] + [0])[code]
    tr, tc = rows + dy, cols + dx
    on_frame = (tr >= 0) & (tr < height) & (tc >= 0) & (tc < width)
    receiver = np.where((code >= 0) & on_frame, tr * width + tc, -1).ravel()
    return receiver, ((code >= 0) & ~on_frame).ravel()


def carry_across_tiles(fields: Mapping[str, np.ndarray], owner: np.ndarray) -> np.ndarray:
    """Cells to make river so no river ends at a tile's edge.

    Each tile routes the ground every tile stored, so two tiles route a cell
    alike almost everywhere; across a wide flat, where the way water crosses
    it depends on how far the flat reaches, they can differ, and a river one
    tile stores can run into a cell of the next that tile did not make a
    river. The river is carried on there along that tile's own flow, to the
    sea, a lake, a sink or the next river. Returns the mask of such cells."""
    river = np.asarray(fields["is_river"], dtype=bool).ravel()
    land = np.asarray(fields["land"], dtype=bool).ravel()
    lake = np.asarray(fields["lake"], dtype=bool).ravel()
    flat_owner = np.asarray(owner).ravel()
    receiver, _off = _frame_receivers(fields["flow_direction"])
    out = np.zeros(river.size, dtype=bool)
    cells = np.flatnonzero(river)
    down = receiver[cells]
    ends = cells[(down >= 0) & ~river[np.maximum(down, 0)] & land[np.maximum(down, 0)]
                 & ~lake[np.maximum(down, 0)]]
    for cell in ends.tolist():
        cursor = int(receiver[cell])
        guard = 0
        while (cursor >= 0 and land[cursor] and not lake[cursor] and not river[cursor]
               and not out[cursor] and flat_owner[cursor] >= 0 and guard < river.size):
            out[cursor] = True
            cursor = int(receiver[cursor])
            guard += 1
    return out.reshape(np.shape(fields["is_river"]))


def lake_sources(receiver: np.ndarray, lake: np.ndarray, river: np.ndarray,
                 width: int) -> Dict[int, int]:
    """``{river cell: lake cell}`` for every river cell a lake's water runs
    straight into (its receiver), the lake cell across an edge before one
    across a corner: a river leaving a lake begins on the lake, as one
    entering it ends on it, not on the dry cell beside it."""
    wet = np.flatnonzero(lake & (receiver >= 0))
    onto = receiver[wet]
    keep = river[onto] & ~lake[onto]
    out: Dict[int, int] = {}
    for cell, target in sorted(zip(wet[keep].tolist(), onto[keep].tolist()),
                               key=lambda pair: (int(pair[0] // width != pair[1] // width
                                                     and pair[0] % width != pair[1] % width),
                                                 pair[0])):
        out.setdefault(int(target), int(cell))
    return out


def reach_graph(frame, fields: Mapping[str, np.ndarray],
                owner: Optional[np.ndarray] = None) -> Tuple[Dict[str, np.ndarray], Dict[str, Any]]:
    """The continent's rivers as reaches on its frame, for the river painter
    and vector rivers at deep zoom.

    A reach runs from a head or a junction down its cells to the next
    junction, or to where its water leaves the rivers: the sea, a lake, a
    closed basin's sink or the frame's edge. Each reach is a polyline of its
    cells' centres in the frame's plane (km), ending on the water it meets;
    a river leaving a lake begins on it (``lake_sources``), and a lake
    draining straight into a junction, or into a river part-way along a
    reach, drains by a short reach to it.
    ``owner`` (which tile stores each cell) lets the summary say whether a
    river that ends on dry land ends at a tile's edge.

    Returns the arrays (``points_km`` (n, 2), ``reach_start`` and
    ``reach_count`` into it, ``reach_downstream``, ``reach_order``,
    ``reach_discharge_m3s``, ``reach_drainage_km2``, ``reach_end``) and a
    summary of counts.
    """
    height, width = frame.shape
    river = np.asarray(fields["is_river"], dtype=bool)
    lake = np.asarray(fields["lake"], dtype=bool)
    land = np.asarray(fields["land"], dtype=bool)
    receiver, off_frame = _frame_receivers(fields["flow_direction"])
    flat_river = river.ravel()
    flat_lake = lake.ravel()
    flat_land = land.ravel()
    cells = np.flatnonzero(flat_river)
    targets = receiver[cells]
    feeding = cells[(targets >= 0) & flat_river[np.maximum(targets, 0)]]
    upstream = np.bincount(receiver[feeding], minlength=river.size)
    starts = cells[upstream[cells] != 1]
    sources = lake_sources(receiver, flat_lake, flat_river, width)
    x_km = frame.x_min_km + (np.arange(width) + 0.5) * frame.cell_km
    y_km = frame.y_max_km - (np.arange(height) + 0.5) * frame.cell_km
    order = np.asarray(fields.get("stream_order", np.zeros(river.shape)), dtype=np.int64).ravel()
    discharge = np.asarray(fields.get("discharge_mean_m3s", np.zeros(river.shape)),
                           dtype=float).ravel()
    drainage = np.asarray(fields.get("drainage_km2", np.zeros(river.shape)), dtype=float).ravel()
    flat_owner = None if owner is None else np.asarray(owner).ravel()
    points: List[Tuple[float, float]] = []
    reach_start, reach_count, reach_end, reach_order = [], [], [], []
    reach_q, reach_a, first_cells, last_cells = [], [], [], []
    ends = {name: 0 for name in REACH_ENDS}
    at_seam = 0
    cycles = 0
    visited = np.zeros(river.size, dtype=bool)
    # The reach each cell below a reach's first lies on.
    along: Dict[int, int] = {}
    for start in starts.tolist():
        path = [start]
        cursor = start
        end = "junction"
        while True:
            visited[cursor] = True
            nxt = int(receiver[cursor])
            if nxt < 0:
                end = "edge" if off_frame[cursor] else "sink"
                break
            if flat_lake[nxt]:
                end = "lake"
                break
            if not flat_land[nxt]:
                end = "sea"
                break
            if not flat_river[nxt]:
                end = "land"
                if flat_owner is not None and flat_owner[nxt] != flat_owner[cursor]:
                    at_seam += 1
                break
            if upstream[nxt] != 1:
                path.append(nxt)             # the junction closes this reach
                break
            if visited[nxt]:
                cycles += 1
                break
            path.append(nxt)
            cursor = nxt
        ends[end] += 1
        reach_start.append(len(points))
        if not upstream[start] and start in sources:
            r, k = divmod(sources[start], width)
            points.append((float(x_km[k]), float(y_km[r])))
        for c in path:
            r, k = divmod(c, width)
            points.append((float(x_km[k]), float(y_km[r])))
        if end in ("sea", "lake"):
            r, k = divmod(int(receiver[path[-1]]), width)
            points.append((float(x_km[k]), float(y_km[r])))
        # A reach closed by a junction is measured on its own last cell.
        own = path[:-1] if end == "junction" and len(path) > 1 else path
        reach_count.append(len(points) - reach_start[-1])
        reach_end.append(REACH_ENDS[end])
        reach_order.append(int(order[own].max()))
        reach_q.append(float(discharge[own[-1]]))
        reach_a.append(float(drainage[own[-1]]))
        first_cells.append(path[0])
        last_cells.append(path[-1])
        for c in path[1:]:
            along.setdefault(c, len(first_cells) - 1)
    # A reach ending at a junction flows on in the reach starting there.
    by_first = {cell: k for k, cell in enumerate(first_cells)}
    downstream = [by_first.get(last, -1) if end == REACH_ENDS["junction"] else -1
                  for last, end in zip(last_cells, reach_end)]
    # A lake whose water runs straight into a junction other rivers feed
    # drains by a reach of its own from the lake to the junction, after the
    # rest so none of them changes: the reach leaving the junction keeps
    # the junction as its first point, where every feeder ends.
    for start in starts.tolist():
        if not upstream[start] or start not in sources:
            continue
        lake_cell = sources[start]
        reach_start.append(len(points))
        for c in (lake_cell, start):
            r, k = divmod(c, width)
            points.append((float(x_km[k]), float(y_km[r])))
        reach_count.append(2)
        reach_end.append(REACH_ENDS["junction"])
        reach_order.append(max(1, int(order[lake_cell])))
        reach_q.append(float(discharge[lake_cell]))
        reach_a.append(float(drainage[lake_cell]))
        downstream.append(by_first[start])
        ends["junction"] += 1
    # A lake whose water runs into a river part-way along a reach drains by
    # a reach of its own on to that river's cell, after the rest again; it
    # flows on in the reach it meets, which keeps its points.
    for cell, lake_cell in sorted(sources.items()):
        if upstream[cell] != 1 or cell not in along:
            continue
        reach_start.append(len(points))
        for c in (lake_cell, cell):
            r, k = divmod(c, width)
            points.append((float(x_km[k]), float(y_km[r])))
        reach_count.append(2)
        reach_end.append(REACH_ENDS["junction"])
        reach_order.append(max(1, int(order[lake_cell])))
        reach_q.append(float(discharge[lake_cell]))
        reach_a.append(float(drainage[lake_cell]))
        downstream.append(along[cell])
        ends["junction"] += 1
    arrays = {
        "points_km": np.asarray(points, dtype=np.float32).reshape(-1, 2),
        "reach_start": np.asarray(reach_start, dtype=np.int64),
        "reach_count": np.asarray(reach_count, dtype=np.int32),
        "reach_downstream": np.asarray(downstream, dtype=np.int32),
        "reach_order": np.asarray(reach_order, dtype=np.int8),
        "reach_discharge_m3s": np.asarray(reach_q, dtype=np.float32),
        "reach_drainage_km2": np.asarray(reach_a, dtype=np.float32),
        "reach_end": np.asarray(reach_end, dtype=np.int8),
    }
    summary = {"reaches": len(reach_start), "river_cells": int(cells.size),
               "ends": ends, "ends_on_land_at_tile_edge": int(at_seam),
               "river_cells_off_the_graph": int((flat_river & ~visited).sum()),
               "cycles": int(cycles)}
    return arrays, summary
