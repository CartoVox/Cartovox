"""Coasts the sea builds: barrier islands, lagoons, spits, reefs, cays and atolls.

The waves carry sand along a coast as well as wearing it. Where the drift
they drive slows or converges over a shallow, low-tide shelf that has sand
to spare, it builds barrier islands with lagoons behind them (the Venetian
Lido, the Outer Banks, Lagoa dos Patos) and, where the coast turns away
under it, spits running on past the corner (Spurn Head, the Curonian and
Arabat spits). In warm, clear, shallow water corals and their kin build
reefs instead: fringing the coast, along the edge of a shelf, or on open
banks, with sand cays where the bank is shallowest, and atolls on volcanoes
that sank below the sea while their reef kept growing (Darwin 1842).

This step runs after the sea has drowned its valleys (world/coastal_forms.py,
:func:`world.coastal_forms.form_coast`) and before the final climate, which
then sees the new coast. ``coastal_deposition`` (0-2, 1 by default) scales
the sand the coasts build with and how readily reefs grow; 0 skips the step
entirely and the world is built exactly as before.

* **The drift.** Every sea cell beside the coast (edge to edge) gets the
  waves' alongshore transport by CERC as the deltas measure it
  (:data:`world.delta_building.CERC_K`; Nienhuis et al. 2015), signed along
  the coast, with the coast's land on its left. The waves travel with the
  annual surface wind the climate solved (the idealised wind belts of
  world/coastal_erosion.py where there is none), their height and the tide
  are the deltas' own (:func:`world.delta_building.mouth_forcing`). The
  drift converges where more arrives along the coast than leaves.
* **The sand.** Every river reaching the sea brings the half of its
  Holocene load (BQART, :func:`world.delta_building.river_load`) a delta
  does not keep, of which :data:`SAND_SHARE` is sand (none where the sea
  drowned its valley, which keeps it); the soft coasts the
  waves cut back (``coastal_wear_m``) give :data:`WEAR_HOLOCENE_SHARE` of
  what they lost, half of it sand. The sand spreads along the coast over
  about :data:`DRIFT_KM` (a diffusion on the cells beside it). A gentle
  shelf adds the sand the rising sea swept up off it
  (:data:`SHELF_SAND_SHARE` of a barrier's need): enough for sub-cell
  barriers on a starved coast, never for a built one.
* **Barriers and spits.** A coast's ``barrier_density`` (0-1) is how much
  of a barrier its sand, shallow water (under :data:`SHELF_MAX_DEPTH_M`),
  small tides (under :data:`TIDE_LIMIT_M`, Hayes 1979) and drift allow;
  ``spit_density`` the same at a corner the drift runs off. On grids of
  :data:`CELL_MAX_KM` or finer (Full, 26.6 km) the big systems become cells:
  a barrier on the shallow cell offshore (+1 to +3 m), the coast's own sea
  cell its lagoon (-2 to -5 m), an inlet every :data:`INLET_SPACING_KM`,
  and two-cell spits past the corners. A lagoon is kept only where the sea
  reaches it, through an inlet or the system's open ends, so none is read
  as a lake. Coarser grids (Quick, Sketch) build no cells: the densities
  carry the sub-cell barriers and spits for child maps to draw.
* **Reefs.** Sea whose coldest season stays at :data:`REEF_SST_C` or above,
  away from the plume of a muddy river mouth (:data:`PLUME_KM_PER_ROOT_MT`),
  carries a reef field: ``fringing`` beside any coast the drift does not
  keep supplied with sand (a steep island's narrow reef included, so the
  tropical island arcs are fringed),
  ``barrier`` along a shelf's edge near land, ``bank`` on shallow open
  platforms, up to :data:`REEF_DEPTH_M`. ``cay_density`` marks the banks
  under :data:`CAY_DEPTH_M`, where sand cays stand: sub-cell, for child maps.
* **Atolls.** Each sunken link of a hotspot chain (world/tectonics.py) whose
  summit stands within :data:`ATOLL_DEPTH_M` below the sea in the reef zone
  is an atoll (``reef_kind`` 4); on grids of :data:`CELL_MAX_KM` or finer a
  lone summit cell becomes one low island (+2 m). The ring is a child map's.
* **Held ground.** Kept areas, built ground, the fans, the drowned valleys,
  the polar rows and the sea beside a dry hollow below the datum are never
  built on; an imported or drawn map skips the step entirely.

The ground change is saved per cell as ``coastal_deposit_m`` (metres, exact
in float64: positive where sea became land, the lagoons' change where it
stayed sea), so the drainage repair's record still describes the repair and
a local rebuild keeps the built coast. The kinds and densities are saved
beside it (:data:`FIELDS`).
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

#: Grids this fine or finer build the big systems as cells, km per cell.
CELL_MAX_KM = 30.0
#: A barrier's shore sea cell is no deeper than this, and fully suited at the
#: lesser depth (a shoreface base of about 10 m).
SHELF_MAX_DEPTH_M = 20.0
SHELF_FULL_DEPTH_M = 10.0
#: The cell a barrier stands on, offshore of its lagoon, no deeper than this.
BARRIER_SEAWARD_DEPTH_M = 30.0
#: Microtidal up to the first, none at the second (Hayes 1979: barrier
#: islands are microtidal and low mesotidal; above about 4 m tidal flats).
MICROTIDAL_M = 2.0
TIDE_LIMIT_M = 4.0
#: The share of a river's sediment that is sand, an assumed quarter
#: (bedload and the sand in suspension).
SAND_SHARE = 0.25
#: The Holocene share of what the coastal wear cut back (about 1 km of
#: soft-cliff retreat in 6,000 years at 0.15 m a year, of the order of 100 km
#: a bay the wear cuts retreats over the coast's life), and the sand in it.
WEAR_HOLOCENE_SHARE = 0.01
WEAR_SAND_SHARE = 0.5
#: Sand the rising sea swept up off a gentle shelf as its shore crossed it
#: (Swift 1975), as a share of a barrier's need, where the shore cell is
#: fully shallow: enough for the sub-cell barriers of a starved gentle coast,
#: never for a built one without a river's or a cliff's sand.
SHELF_SAND_SHARE = 0.4
#: How far the drift spreads sand along a coast, km.
DRIFT_KM = 150.0
#: How far along and off the coast a built system reads the ground: a local
#: rebuild whose edit moves ground this close refuses (world/local_rebuild.py).
REACH_KM = 2.0 * DRIFT_KM
#: The sand a barrier takes per km of coast: 2 km wide from a 10 m
#: shoreface base to a 2 m crest, m³.
BARRIER_M3_PER_KM = 2.0e3 * 12.0 * 1.0e3
#: Densities at which a system is built as cells.
BUILD_DENSITY = 0.6
SPIT_BUILD_DENSITY = 0.6
#: A lagoon's depth and a barrier's height, metres.
LAGOON_DEPTH_M = (2.0, 5.0)
BARRIER_HEIGHT_M = (1.0, 3.0)
SPIT_HEIGHT_M = (1.0, 2.0)
#: One tidal inlet per this length of barrier (50-100 km on microtidal coasts).
INLET_SPACING_KM = 75.0
#: The fewest lagoon cells a built system has.
MIN_LAGOON_CELLS = 2
#: Drift weaker than this neither builds a spit nor counts as converging, kg/s.
DRIFT_MIN_KG_S = 10.0
#: A neighbour is along the coast when it lies within ~37° of it.
ALONG_MIN = 0.8
#: Coldest-season sea temperature where reefs begin and are fully at home, °C.
REEF_SST_C = (18.0, 20.0)
#: Reefs grow fully to the first depth and no deeper than the second, m.
REEF_DEPTH_M = (30.0, 50.0)
#: A shelf's edge: a neighbour deeper than this.
SHELF_EDGE_M = 200.0
#: How far from land a reef along a shelf's edge is a barrier reef, cells.
BARRIER_REEF_CELLS = 2
#: Sand cays stand on reefs shallower than this, m.
CAY_DEPTH_M = 10.0
#: A muddy river keeps reefs off within ``PLUME_KM_PER_ROOT_MT * sqrt(load)``
#: km of its mouth (1 Mt a year 40 km, 25 Mt 200 km), at most
#: ``PLUME_MAX_KM``; rivers under ``TURBID_MIN_MT`` are clear enough.
PLUME_KM_PER_ROOT_MT = 40.0
PLUME_MAX_KM = 400.0
TURBID_MIN_MT = 0.5
#: Below this a reef field is not recorded.
REEF_MIN_DENSITY = 0.05
#: A sunken hotspot summit this far below the sea or less is an atoll.
ATOLL_DEPTH_M = 200.0
ATOLL_HEIGHT_M = 2.0
#: Rows at each pole never built on.
POLAR_ROWS = 2

#: ``coastal_deposit_kind``: what a built cell is.
DEPOSIT_KINDS = {0: "none", 1: "barrier", 2: "lagoon", 3: "inlet", 4: "spit", 5: "atoll island"}
#: ``reef_kind``: the reef field a sea cell carries.
REEF_KINDS = {0: "none", 1: "fringing", 2: "barrier", 3: "bank", 4: "atoll"}
#: The fields the step saves, besides the exact ``coastal_deposit_m``.
FIELD_DTYPES = {"coastal_deposit_kind": np.int8, "barrier_density": np.float32,
                "spit_density": np.float32, "reef_kind": np.int8,
                "reef_density": np.float32, "cay_density": np.float32}
FIELDS = tuple(FIELD_DTYPES)

# The eight neighbours of world/surface_topology.neighbours, N, NE, E ... NW:
# columns east and rows south.
_DX = np.array([0, 1, 1, 1, 0, -1, -1, -1])
_DY = np.array([-1, -1, 0, 1, 1, 1, 0, -1])
_EDGES = (0, 2, 4, 6)


def setting(cfg) -> float:
    return float(np.clip(float(getattr(cfg, "coastal_deposition", 1.0) or 0.0), 0.0, 2.0))


def cerc_kg_s(wave_height_m, cos_phi, sin_phi):
    """Alongshore sand transport, kg/s, signed with ``sin_phi`` (CERC as
    Nienhuis et al. 2015 write it, with the deltas' wave period)."""
    from .delta_building import (BED_POROSITY, CERC_K, SAND_DENSITY_KG_M3,
                                 WAVE_PERIOD_S_PER_ROOT_M)
    hs = np.maximum(np.asarray(wave_height_m, dtype=float), 0.0)
    period = WAVE_PERIOD_S_PER_ROOT_M * np.sqrt(hs)
    cos_phi = np.maximum(np.asarray(cos_phi, dtype=float), 0.0)
    return (CERC_K * SAND_DENSITY_KG_M3 * (1.0 - BED_POROSITY) * hs ** 2.4 * period ** 0.2
            * cos_phi ** 1.2 * np.asarray(sin_phi, dtype=float))


def _ramp_down(value, full, none):
    """1 at ``full`` or less, 0 at ``none`` or more, linear between."""
    return np.clip((none - np.asarray(value, dtype=float)) / (none - full), 0.0, 1.0)


def _seaward_normals(grid, land: np.ndarray):
    """Unit vectors (east, north) pointing from land to sea, from the
    gradient of the smoothed land share; zero where there is none."""
    share = land.astype(float)
    padded = np.vstack((share[:1], share, share[-1:]))
    box = sum(np.roll(padded, dx, axis=1) for dx in (-1, 0, 1))
    box = (box[:-2] + box[1:-1] + box[2:]) / 9.0
    dlon = np.asarray(grid.dlon_km, dtype=float)
    east = (np.roll(box, -1, axis=1) - np.roll(box, 1, axis=1)) / (2.0 * dlon)
    north = np.zeros_like(box)
    north[1:-1] = (box[:-2] - box[2:]) / (2.0 * float(grid.dlat_km))
    norm = np.hypot(east, north)
    safe = np.where(norm > 1e-12, norm, 1.0)
    return np.where(norm > 1e-12, -east / safe, 0.0), np.where(norm > 1e-12, -north / safe, 0.0)


def _wave_directions(grid, cfg, climate):
    """Per-cell unit vectors (east, north) the waves travel along."""
    from .coastal_erosion import wave_climate
    shape = (grid.h, grid.w)
    belt_e, belt_n, _energy = wave_climate(grid, cfg)
    east = np.broadcast_to(np.asarray(belt_e, dtype=float)[:, None], shape).copy()
    north = np.broadcast_to(np.asarray(belt_n, dtype=float)[:, None], shape).copy()
    u = getattr(climate, "wind_u_annual", None) if climate is not None else None
    v = getattr(climate, "wind_v_annual", None) if climate is not None else None
    if u is not None and v is not None and np.shape(u) == shape and np.shape(v) == shape:
        u, v = np.asarray(u, dtype=float), np.asarray(v, dtype=float)
        speed = np.hypot(u, v)
        solved = np.isfinite(speed) & (speed > 0.1)
        east = np.where(solved, u / np.where(solved, speed, 1.0), east)
        north = np.where(solved, v / np.where(solved, speed, 1.0), north)
    return east, north


def _hotspot_summits(grid, elev: np.ndarray, hotspots) -> List[Dict[str, Any]]:
    """The sunken links of each hotspot chain: the highest cell beside each."""
    h, w = elev.shape
    out, seen = [], set()
    for plume, hotspot in enumerate(hotspots or ()):
        for index, link in enumerate(hotspot.get("chain") or ()):
            position, age = link[0], float(link[1])
            if index == 0 or age <= 0.0:
                continue
            x, y, z = (float(value) for value in np.asarray(position, dtype=float))
            lat = math.degrees(math.asin(max(-1.0, min(1.0, z))))
            lon = math.degrees(math.atan2(y, x))
            row = int(np.clip((90.0 - lat) / 180.0 * h, 0, h - 1))
            col = int(((lon + 180.0) / 360.0 * w)) % w
            rows = range(max(row - 1, 0), min(row + 2, h))
            best = max(((r, c % w) for r in rows for c in range(col - 1, col + 2)),
                       key=lambda rc: float(elev[rc]))
            if best in seen:
                continue
            seen.add(best)
            out.append({"cell": best[0] * w + best[1], "plume": plume, "link": index,
                        "age_fraction": round(age, 3)})
    return out


def deposit_coast(cfg, grid, hydro, elev: np.ndarray, land: np.ndarray, *,
                  blocked: Optional[np.ndarray] = None,
                  built_deltas: Sequence[Mapping[str, Any]] = (),
                  drowned: Optional[np.ndarray] = None,
                  climate=None, hotspots=None, wear_m: Optional[np.ndarray] = None,
                  sinks: Sequence[int] = (), forcing_at=None,
                  walls: Optional[np.ndarray] = None) -> Optional[Dict[str, Any]]:
    """Build the barriers, lagoons and spits, and lay out the reef fields.

    ``hydro`` is the hydrology routed before the deltas (its ``rivers``,
    ``drainage_basin_id`` and lakes, as :func:`world.delta_building.river_load`
    reads them); ``elev``/``land`` the coast after the drowned valleys.
    ``climate`` gives ``wind_u_annual``/``wind_v_annual`` and ``temp_coldest``;
    ``hotspots`` is ``Tectonics.hotspots``; ``wear_m`` the coastal wear;
    ``sinks`` the mouths whose load stays in the valley the sea drowned.
    ``forcing_at(records)`` returns each shore cell's wave height and tide
    (by default :func:`world.delta_building.mouth_forcing`). ``walls`` are
    the built islands' cells (world/built_islands.py).

    Returns ``None`` when ``coastal_deposition`` is 0, else the elevation and
    land (the same arrays when no cell was built), ``change_m`` (``None``
    when no cell was built), the :data:`FIELDS` and the report.
    """
    strength = setting(cfg)
    if strength <= 0.0:
        return None
    started = time.perf_counter()
    from .analysis import label_components
    from .delta_building import _ring_is_simple, fan_volume_m3, river_load
    from .sea_basins import land_mask, sea_basins
    from .surface_topology import neighbours

    z0 = np.asarray(elev, dtype=np.float64)
    shape = z0.shape
    h, w = shape
    n_cells = h * w
    land = np.asarray(land, dtype=bool)
    land_flat = land.reshape(-1)
    z_flat = z0.reshape(-1)
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float), shape).reshape(-1)
    cell_km = math.pi * float(grid.radius_km) / h
    build_cells = cell_km <= CELL_MAX_KM
    adjacent = neighbours(grid)[:8]
    rows_of = np.repeat(np.arange(h), w)
    dlon_flat = np.asarray(grid.dlon_km, dtype=float).reshape(-1)
    dlat = float(grid.dlat_km)

    # Ground nothing here may build on.
    hold = np.zeros(shape, dtype=bool) if blocked is None else np.asarray(blocked, dtype=bool).copy()
    hold[:POLAR_ROWS] = True
    hold[h - POLAR_ROWS:] = True
    if drowned is not None:
        hold |= np.asarray(drowned, dtype=bool)
    hold_flat = hold.reshape(-1)
    fan = np.zeros(n_cells, dtype=bool)
    for built in built_deltas or ():
        fan[np.asarray([built["apex"], *built["cells"]], dtype=np.int64)] = True
    if fan.any():
        hold_flat |= fan[adjacent].any(axis=0) | fan
    # A built island's sea wall (world/built_islands.py) is no shore: no reef
    # fringes it and no barrier or spit is built against it. Every sea cell
    # touching one was a fringing reef, drawn as a pale rim on the wall.
    if walls is not None:
        wall = np.asarray(walls, dtype=bool).reshape(-1)
        if wall.any():
            hold_flat |= wall[adjacent].any(axis=0) | wall
    hollow = land_flat & (z_flat <= 0.0)
    if hollow.any():
        hold_flat |= hollow[adjacent].any(axis=0) | hollow
    sea = ~land_flat
    depth = np.maximum(-z_flat, 0.0)

    # 1. The coast's own sea cells and which way along it is which.
    band = sea & land_flat[adjacent[list(_EDGES)]].any(axis=0)
    band[:POLAR_ROWS * w] = False
    band[(h - POLAR_ROWS) * w:] = False
    cells = np.flatnonzero(band)
    index = np.full(n_cells, -1, dtype=np.int64)
    index[cells] = np.arange(cells.size)
    normal_e, normal_n = (part.reshape(-1)[cells] for part in _seaward_normals(grid, land))
    tangent_e, tangent_n = -normal_n, normal_e
    near = adjacent[:, cells]
    off_e = _DX[:, None] * dlon_flat[cells][None, :]
    off_n = -_DY[:, None] * dlat
    off_norm = np.hypot(off_e, off_n)
    along = (off_e * tangent_e + off_n * tangent_n) / off_norm
    outward = (off_e * normal_e + off_n * normal_n) / off_norm
    on_band = band[near] & (near != cells[None, :])
    ahead = np.where(on_band & (along > ALONG_MIN), along, -np.inf)
    behind = np.where(on_band & (along < -ALONG_MIN), -along, -np.inf)
    has_next = np.isfinite(ahead.max(axis=0))
    has_prev = np.isfinite(behind.max(axis=0))
    pick = np.arange(cells.size)
    nxt = np.where(has_next, index[near[ahead.argmax(axis=0), pick]], pick)
    prv = np.where(has_prev, index[near[behind.argmax(axis=0), pick]], pick)

    # 2. The waves' drift along it.
    apex = np.full(cells.size, -1, dtype=np.int64)
    for k in _EDGES:
        other = adjacent[k, cells]
        apex = np.where((apex < 0) & land_flat[other], other, apex)
    records = [{"apex": int(a), "row": int(c) // w, "col": int(c) % w}
               for a, c in zip(apex, cells)]
    if forcing_at is None:
        from .delta_building import mouth_forcing

        def forcing_at(rows):
            return mouth_forcing(grid, cfg, z0, land, rows)
    forced = forcing_at(records) if records else []
    wave_m = np.array([float(f["wave_height_m"]) for f in forced], dtype=float)
    tide_m = np.array([float(f["tidal_range_m"]) for f in forced], dtype=float)
    wave_e, wave_n = (part.reshape(-1)[cells] for part in _wave_directions(grid, cfg, climate))
    cos_phi = -(wave_e * normal_e + wave_n * normal_n)
    sin_phi = wave_e * tangent_e + wave_n * tangent_n
    drift = np.where((cos_phi > 0.0) & (np.hypot(normal_e, normal_n) > 0.0),
                     cerc_kg_s(wave_m, cos_phi, sin_phi), 0.0)
    drift = 0.5 * drift + 0.25 * drift[nxt] + 0.25 * drift[prv]
    inflow = np.where(has_prev, drift[prv], drift)
    outflow = np.where(has_next, drift[nxt], drift)
    converging = (inflow - outflow) / (np.abs(inflow) + np.abs(outflow) + DRIFT_MIN_KG_S)
    convergence = np.clip(1.0 + 2.0 * converging, 0.0, 1.0)

    # 3. The sand the rivers and the worn coasts bring, spread along the coast.
    sources = np.zeros(n_cells)
    rivers_counted = 0
    turbid: List[tuple] = []
    routed_land = np.asarray(getattr(hydro, "land", land), dtype=bool).reshape(-1) \
        if hydro is not None else land_flat
    sinks = {int(cell) for cell in sinks}
    for record in (getattr(hydro, "rivers", None) or []) if hydro is not None else []:
        path = np.asarray(record.get("path", ()), dtype=np.int64).reshape(-1)
        if record.get("terminal_kind") != "ocean" or path.size < 2:
            continue
        mouth = int(path[-1])
        if mouth in sinks:
            continue
        last = int(path[-2]) if not routed_land[mouth] else mouth
        load = float(river_load(hydro, record, last)["sediment_mt_yr"])
        if load <= 0.0:
            continue
        rivers_counted += 1
        sources[mouth] += SAND_SHARE * fan_volume_m3(load)
        if load >= TURBID_MIN_MT:
            turbid.append((mouth, min(PLUME_KM_PER_ROOT_MT * math.sqrt(load), PLUME_MAX_KM)))
    wear_m3 = 0.0
    if wear_m is not None and np.shape(wear_m) == shape:
        lost = np.maximum(-np.asarray(wear_m, dtype=float).reshape(-1), 0.0)
        wear = area * 1e6 * lost * WEAR_HOLOCENE_SHARE * WEAR_SAND_SHARE
        wear_m3 = float(wear.sum())
        sources += wear
    # Sand delivered off the coast's own cells (a fan's front, a cut cliff)
    # goes to the nearest of them.
    owner = np.where(band, np.arange(n_cells), -1)
    for _ in range(4):
        missing = owner < 0
        if not missing.any():
            break
        for k in range(8):
            take = missing & (owner < 0) & (owner[adjacent[k]] >= 0)
            owner[take] = owner[adjacent[k]][take]
    placed = owner >= 0
    supply = np.zeros(n_cells)
    np.add.at(supply, owner[placed], sources[placed])
    supply_unplaced = float(sources[~placed].sum())
    sand = supply[cells]
    steps = int(math.ceil(4.5 * (DRIFT_KM / cell_km) ** 2))
    links = [(near[k], on_band[k]) for k in range(8)]
    for _ in range(steps):
        flow = np.zeros_like(sand)
        for other, ok in links:
            flow += np.where(ok, sand[np.maximum(index[other], 0)] - sand, 0.0)
        sand = sand + flow / 9.0
    coast_km = np.sqrt(area[cells])
    shallow = _ramp_down(depth[cells], SHELF_FULL_DEPTH_M, SHELF_MAX_DEPTH_M) * (depth[cells] > 0.0)
    delivered = sand / coast_km / BARRIER_M3_PER_KM
    supplied = np.clip(strength * (delivered + SHELF_SAND_SHARE * shallow), 0.0, 1.0)

    # 4. Where a barrier, or a spit, belongs.
    calm_tide = _ramp_down(tide_m, MICROTIDAL_M, TIDE_LIMIT_M) if cells.size else np.zeros(0)
    allowed = ~hold_flat[cells]
    barrier_c = supplied * shallow * calm_tide * convergence * allowed
    corner = (((drift > DRIFT_MIN_KG_S) & ~has_next) | ((drift < -DRIFT_MIN_KG_S) & ~has_prev))
    spit_c = (supplied * shallow * calm_tide * corner * allowed
              * np.clip(np.abs(drift) / (4.0 * DRIFT_MIN_KG_S), 0.0, 1.0))
    barrier_density = np.zeros(n_cells, dtype=np.float32)
    spit_density = np.zeros(n_cells, dtype=np.float32)
    barrier_density[cells] = barrier_c
    spit_density[cells] = spit_c

    # 5. The big systems, as cells on a fine enough grid.
    z = z_flat.copy()
    kind = np.zeros(n_cells, dtype=np.int8)
    features: List[Dict[str, Any]] = []
    old_land_near = land_flat[adjacent].any(axis=0) | land_flat
    if build_cells and cells.size:
        seaward = near[outward.argmax(axis=0), pick]
        fit = ((barrier_c >= BUILD_DENSITY) & (strength * delivered >= SHELF_SAND_SHARE)
               & sea[seaward] & ~old_land_near[seaward]
               & ~hold_flat[seaward] & (depth[seaward] <= BARRIER_SEAWARD_DEPTH_M)
               & (depth[seaward] > 0.0))
        member = np.zeros(n_cells, dtype=bool)
        member[cells[fit]] = True
        offshore = {int(c): int(s) for c, s in zip(cells[fit], seaward[fit])}
        seen = set()
        for start in cells[fit]:
            start = int(start)
            if start in seen:
                continue
            run, stack = [], [start]
            seen.add(start)
            while stack:
                cell = stack.pop()
                run.append(cell)
                for other in adjacent[:, cell]:
                    other = int(other)
                    if member[other] and other not in seen:
                        seen.add(other)
                        stack.append(other)
            if len(run) < MIN_LAGOON_CELLS:
                continue
            lagoon = sorted(set(run))
            barrier = sorted({offshore[c] for c in lagoon} - set(lagoon))
            if not barrier:
                continue
            # Along the coast, from one end to the other.
            t_e = float(np.mean(tangent_e[index[lagoon]]))
            t_n = float(np.mean(tangent_n[index[lagoon]]))
            origin = barrier[0]

            def position(cell, origin=origin, t_e=t_e, t_n=t_n):
                dx = (cell % w) - (origin % w)
                dx = dx - w if dx > w / 2 else dx + w if dx < -w / 2 else dx
                return dx * dlon_flat[cell] * t_e - (cell // w - origin // w) * dlat * t_n
            barrier.sort(key=position)
            spacing = max(2, int(round(INLET_SPACING_KM / cell_km)))
            inlets = (barrier[spacing // 2::spacing] if len(barrier) > spacing else [])
            mean_density = float(np.mean(barrier_c[index[lagoon]]))
            features.append({
                "kind": "barrier", "lagoon": lagoon,
                "raised": [c for c in barrier if c not in inlets], "inlets": list(inlets),
                "height_m": BARRIER_HEIGHT_M[0] + (BARRIER_HEIGHT_M[1] - BARRIER_HEIGHT_M[0])
                * min(1.0, mean_density)})
        # Spits past the corners the drift runs off.
        direction = np.sign(drift)
        tip = near[np.where(on_band | ~sea[near], -np.inf,
                            direction[None, :] * along).argmax(axis=0), pick]
        taken = set(c for f in features for c in (*f["lagoon"], *f["raised"], *f["inlets"]))
        for j in np.flatnonzero(spit_c >= SPIT_BUILD_DENSITY):
            root, end = int(cells[j]), int(tip[j])
            if (root in taken or end in taken or not sea[end] or hold_flat[end] or band[end]
                    or depth[end] > SHELF_MAX_DEPTH_M or depth[end] <= 0.0):
                continue
            features.append({"kind": "spit", "raised": [root, end], "lagoon": [], "inlets": [],
                             "height_m": SPIT_HEIGHT_M[0] + (SPIT_HEIGHT_M[1] - SPIT_HEIGHT_M[0])
                             * float(spit_c[j])})
            taken.update((root, end))

    # 6. Reefs, cays and atolls.
    temp_coldest = getattr(climate, "temp_coldest", None) if climate is not None else None
    reef_kind = np.zeros(n_cells, dtype=np.int8)
    reef_density = np.zeros(n_cells, dtype=np.float32)
    cay_density = np.zeros(n_cells, dtype=np.float32)
    atolls: List[Dict[str, Any]] = []
    if temp_coldest is not None and np.shape(temp_coldest) == shape:
        warm = np.clip((np.asarray(temp_coldest, dtype=float).reshape(-1) - REEF_SST_C[0])
                       / (REEF_SST_C[1] - REEF_SST_C[0]), 0.0, 1.0) * sea * ~hold_flat
        clear = np.ones(n_cells)
        xyz = np.asarray(grid.xyz, dtype=float).reshape(-1, 3)
        radius = float(grid.radius_km)
        for mouth, plume_km in turbid:
            reach = int(math.ceil(plume_km / dlat)) + 1
            r0 = int(mouth) // w
            span = np.arange(max(r0 - reach, 0) * w, min(r0 + reach + 1, h) * w)
            near_km = np.arccos(np.clip(xyz[span] @ xyz[int(mouth)], -1.0, 1.0)) * radius
            clear[span] = np.minimum(clear[span], np.clip(near_km / plume_km, 0.0, 1.0))
        base = warm * clear
        shore8 = sea & land_flat[adjacent].any(axis=0)
        within = land_flat.copy()
        for _ in range(BARRIER_REEF_CELLS):
            within = within | within[adjacent].any(axis=0)
        edge = (depth[adjacent] > SHELF_EDGE_M).any(axis=0)
        reach_f = _ramp_down(depth, *REEF_DEPTH_M)
        fringing = shore8 & (base > 0.0)
        # Sand smothers coral: a coast its drift keeps supplied is a beach's.
        sandy = np.zeros(n_cells)
        sandy[cells] = supplied
        reef_density_f = np.where(
            fringing, base * np.where(depth <= REEF_DEPTH_M[1], 1.0, 0.5) * (1.0 - sandy),
            base * reach_f)
        reef_density_f = np.clip(strength * reef_density_f, 0.0, 1.0)
        open_reef = ~shore8 & (reef_density_f >= REEF_MIN_DENSITY)
        kinds = np.where(fringing, 1, np.where(open_reef & within & edge, 2,
                                               np.where(open_reef, 3, 0)))
        kinds = np.where(reef_density_f >= REEF_MIN_DENSITY, kinds, 0)
        reef_kind = kinds.astype(np.int8)
        reef_density = np.where(kinds > 0, reef_density_f, 0.0).astype(np.float32)
        cays = (kinds >= 2) & (depth < CAY_DEPTH_M)
        cay_density = np.where(cays, reef_density_f * _ramp_down(depth, 0.0, CAY_DEPTH_M),
                               0.0).astype(np.float32)
        for summit in _hotspot_summits(grid, z0, hotspots):
            cell = summit["cell"]
            if land_flat[cell] or hold_flat[cell] or not -ATOLL_DEPTH_M <= z_flat[cell] <= 0.0:
                continue
            if warm[cell] <= 0.0:
                continue
            reef_kind[cell] = 4
            reef_density[cell] = np.float32(min(1.0, strength * warm[cell]))
            summit["island"] = False
            atolls.append(summit)
            if build_cells and not old_land_near[cell]:
                features.append({"kind": "atoll", "raised": [cell], "lagoon": [], "inlets": [],
                                 "height_m": ATOLL_HEIGHT_M, "summit": summit})

    # 7. Build, and keep only what leaves every sea the sea it was.
    labels_before, _ = sea_basins(grid, sea.reshape(shape))
    ocean_before = labels_before.reshape(-1) == 0
    landmass_label = label_components(grid, land)[0].reshape(-1) if features else None

    def apply(chosen):
        out = z_flat.copy()
        raised = np.zeros(n_cells, dtype=bool)
        for feature in chosen:
            for cell in feature["lagoon"]:
                out[cell] = -float(np.clip(depth[cell], *LAGOON_DEPTH_M))
            for cell in feature["raised"]:
                out[cell] = feature["height_m"]
                raised[cell] = True
        return out, raised

    def sane(chosen):
        """Spits must join one landmass without closing any water off."""
        kept, now = [], land_flat.copy()
        for feature in chosen:
            if feature["kind"] == "spit":
                root, end = feature["raised"]
                masses = {int(landmass_label[n]) for n in adjacent[list(_EDGES), root]
                          if land_flat[n]}
                ring_root = now[adjacent[:, root]]
                if len(masses) != 1 or not _ring_is_simple(ring_root):
                    continue
                now[root] = True
                if not _ring_is_simple(now[adjacent[:, end]]) or any(
                        now[n] and n != root and landmass_label[n] not in masses
                        for n in adjacent[:, end]):
                    now[root] = False
                    continue
                now[end] = True
            kept.append(feature)
        return kept

    features = sane(features) if features else []
    for _attempt in range(4):
        if not features:
            break
        z, raised = apply(features)
        expect = land_flat | raised
        labels_after, _ = sea_basins(grid, ~expect.reshape(shape))
        labels_after = labels_after.reshape(-1)
        bad = (~expect & ((labels_after < 0) | (ocean_before & (labels_after != 0))))
        bad |= land_mask(grid, z.reshape(shape)).reshape(-1) != expect
        if not bad.any():
            break
        around = bad | bad[adjacent].any(axis=0)
        for _ in range(2):
            around = around | around[adjacent].any(axis=0)
        features = [f for f in features
                    if not around[np.asarray([*f["lagoon"], *f["raised"], *f["inlets"]],
                                             dtype=np.int64)].any()]
    else:
        features = []
    if not features:
        z = z_flat.copy()
        raised = np.zeros(n_cells, dtype=bool)
    else:
        z, raised = apply(features)
    for feature in features:
        kind[feature["lagoon"]] = 2
        kind[feature["inlets"]] = 3
        kind[feature["raised"]] = {"barrier": 1, "spit": 4, "atoll": 5}[feature["kind"]]
        if feature["kind"] == "atoll":
            feature["summit"]["island"] = True
    changed = z != z_flat
    z = z.reshape(shape)
    new_land = land | raised.reshape(shape)
    change = None
    if changed.any():
        change = (z.astype(np.float32).astype(np.float64)
                  - z0.astype(np.float32).astype(np.float64))
        change[~changed.reshape(shape)] = 0.0

    # 8. What it came to.
    def km2(mask):
        return round(float(area[mask].sum()), 1)
    barrier_systems = [f for f in features if f["kind"] == "barrier"]
    lagoon_mask = kind == 2
    land_km2 = float(area[land_flat].sum())
    report = {
        "model": ("Alongshore drift by CERC under the solved winds (Nienhuis et al. 2015), "
                  "river sand from BQART and the coasts' wear spread along the coast; "
                  "barriers and lagoons on shallow microtidal shelves where the drift "
                  "converges (Hayes 1979), spits past the corners it runs off; reefs in "
                  "warm, clear, shallow water; atolls on sunken hotspot summits (Darwin 1842)"),
        "setting": strength,
        "builds_cells": bool(build_cells),
        "cell_km": round(cell_km, 1),
        "shore_cells": int(cells.size),
        "rivers_supplying": rivers_counted,
        "river_sand_km3": round(float(sources.sum() - wear_m3) / 1e9, 2),
        "wear_sand_km3": round(wear_m3 / 1e9, 2),
        "sand_left_unplaced_km3": round(supply_unplaced / 1e9, 2),
        "coast_km": round(float(coast_km.sum()), 1),
        "barrier_coast_km": round(float((barrier_c * coast_km).sum()), 1),
        "spit_coast_km": round(float((spit_c * coast_km).sum()), 1),
        "barrier_systems": len(barrier_systems),
        "barrier_cells": int((kind == 1).sum()),
        "lagoon_cells": int(lagoon_mask.sum()),
        "lagoons": len(barrier_systems),
        "lagoon_km2": km2(lagoon_mask),
        "inlets": int((kind == 3).sum()),
        "spits": sum(1 for f in features if f["kind"] == "spit"),
        # A fringing reef is a narrow band along its coast; the others
        # cover a share of the field they stand in.
        "fringing_reef_coast_km": round(float(
            (np.sqrt(area) * reef_density)[reef_kind == 1].sum()), 1),
        "reef_field_km2": {REEF_KINDS[k]: km2(reef_kind == k) for k in (2, 3, 4)},
        "reef_cover_km2": {REEF_KINDS[k]: round(float((area * reef_density)[reef_kind == k].sum()), 1)
                           for k in (2, 3, 4)},
        "reef_cells": int((reef_kind > 0).sum()),
        "cay_cells": int((cay_density > 0).sum()),
        "atolls": len(atolls),
        "atoll_islands": int((kind == 5).sum()),
        "land_share_added": round(float(area[raised].sum()) / max(land_km2, 1e-9), 6),
        "seconds": round(time.perf_counter() - started, 2),
    }
    fields = {
        "coastal_deposit_kind": kind.reshape(shape),
        "barrier_density": barrier_density.reshape(shape),
        "spit_density": spit_density.reshape(shape),
        "reef_kind": reef_kind.reshape(shape),
        "reef_density": reef_density.reshape(shape),
        "cay_density": cay_density.reshape(shape),
    }
    return {"elevation": z, "land": new_land, "change_m": change, "fields": fields,
            "report": report}
