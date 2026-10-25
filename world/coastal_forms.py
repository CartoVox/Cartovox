"""The sea's last rise: drowned river valleys (rias) and tidal funnels (estuaries, firths).

At the last glacial maximum the sea stood about 120 m lower than it does now
(Earth: ~120-130 m, Lambeck et al. 2014). Rivers ran out across the dry
shelves to that lower shore and cut their valleys down toward it. When the
ice melted the sea rose back over them, and every valley floor it reached
below its present level became an arm of the sea: Chesapeake Bay, the rías of
Galicia, the drowned valleys of Cornwall and Brittany, with the hills between
them left as peninsulas and, where two arms meet behind one, as islands. A
river that carries a heavy load fills its drowned valley again (Dalrymple,
Zaitlin & Boyd 1992); a big tide keeps its mouth open instead and scours it
into a funnel that narrows inland exponentially (Savenije 2005: the Severn,
Thames, Elbe and Gironde), a firth or an estuary.

This module does both, after the deltas have been built and before the final
climate, which then sees the new coast.

* **The lowstand** is the world's own glacial history: ``LOWSTAND_M`` times
  ``glacial_history_strength`` (0 with ``glaciation_enabled`` off), less any
  ``glacial_sea_level_drop_m`` the world is already at (an Ice age planet is
  in its lowstand now and has nothing to drown). There is no setting of its
  own; a world without a glacial history drowns nothing and is built exactly
  as before.
* **The valleys.** Each river that reaches the world ocean, largest first,
  cuts its valley at the present coast to ``incision_m`` below the sea (deeper
  for bigger rivers, never more than the lowstand), and the cut fades inland
  over ``reach_km`` (longer for bigger rivers, bounded by
  ``MAX_REACH_KM``) along every channel of its tree. The valley floor is the
  ground less that cut, so a low coastal plain drowns far inland and a steep
  coast only at its mouth. A channel cell drowns only where its valley is
  half a cell wide or more (``valley_width_km``), so coarse grids drown only
  big rivers' valleys, and the cells beside a valley wider than the cell
  drown at half its depth. The river's Holocene load (BQART, as the deltas
  measure it) then fills the drowned valley back up by its share of the cut;
  a valley it fills is not drowned.
* **The funnels.** A mouth with no delta and a tidal range of at least
  ``ESTUARY_MIN_TIDE_M`` (the tide at the mouth as the deltas read it,
  :func:`world.delta_building.mouth_forcing`) opens a funnel ``W0 e^(-x/Lb)``
  wide up its main channel, ``W0`` set by the tide, ``Lb`` by ``W0``, deepest
  at the mouth by the tide, as long as it stays half a cell wide and no more
  than three convergence lengths.
* **The sea reaches it.** A drowned cell is kept only where it joins the
  world ocean (:mod:`world.sea_basins`): water the sea does not reach would be
  a lake, so it is never made. Cells beside a dry hollow below the datum are
  left alone, so no lake becomes sea.
* **Held ground.** Kept areas, built ground, delta fans and their rivers,
  the polar rows and an imported or drawn map (the caller skips those
  entirely) are never touched. Valleys under the cold phase's ice are fjord
  country (world/glaciation.py), not rias.

The change is saved per cell as ``coastal_form_m`` (metres, negative where
the ground was lowered, exact in float64), so the drainage repair's record
still describes the repair and a local rebuild keeps the formed coast; it
forms again only the valleys and funnels within reach of the ground its edit
moves (``within``, world/local_rebuild.py).
Each drowned valley and funnel in the report keeps its river's main channel
from the mouth upstream (``trunk``, :data:`TRUNK_CELLS` flat cells), so the
landmark can take the name of the river that cut it.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

#: Earth's last glacial lowstand below the present sea, metres.
LOWSTAND_M = 120.0
#: Share of the lowstand a river's valley is cut below the present sea at its
#: mouth: ``INCISION_SHARE[0] + INCISION_SHARE[1] * log10(A / 1,000 km²)``,
#: clipped to ``INCISION_LIMITS``. A 10,000 km² basin cuts ~32 m at Earth's
#: lowstand, the Susquehanna's 71,000 ~44 m (its valley under Chesapeake Bay
#: is ~40-50 m deep), a million km² ~61 m.
INCISION_SHARE = (0.15, 0.12)
INCISION_LIMITS = (0.15, 0.6)
#: How far inland the cut fades by a factor e: ``REACH_KM_PER_ROOT_KM2 * sqrt(A)``
#: within ``REACH_LIMITS_KM``, and never past ``MAX_REACH_KM`` along a channel.
REACH_KM_PER_ROOT_KM2 = 0.3
REACH_LIMITS_KM = (10.0, 120.0)
MAX_REACH_KM = 300.0
#: A drowned valley's width: ``VALLEY_KM_PER_ROOT_KM2 * sqrt(A)`` km (the
#: Thames's 12,900 km² ~9 km, the Tagus's 80,000 ~23, a million km² 80).
VALLEY_KM_PER_ROOT_KM2 = 0.08
#: A cell drowns when its valley or funnel covers at least this share of it.
COVER_SHARE = 0.5
#: Shallower than this after infill, the ground stays land (tidal flat, marsh).
MIN_DEPTH_M = 2.0
#: The least tidal range at the mouth that opens a funnel (macrotidal: Davies
#: 1964 draws the line at 4 m, tide-dominated estuaries begin about 3 m).
ESTUARY_MIN_TIDE_M = 3.0
#: Funnel mouth width per metre of tidal range, and its ceiling, km (the
#: Gironde's ~5 m tide 20 km, about its outer estuary; the Severn's ~12 m
#: 48 km, the Bristol Channel ~40); never more than ``ESTUARY_VALLEY_CAP``
#: times the river's own valley.
ESTUARY_KM_PER_TIDE_M = 4.0
ESTUARY_MAX_WIDTH_KM = 60.0
ESTUARY_VALLEY_CAP = 5.0
#: Convergence length is about the mouth width (Savenije 2005: Severn ~41 km,
#: Thames ~23, Elbe ~42), within these limits; the funnel runs at most
#: ``ESTUARY_LENGTHS`` of them inland.
CONVERGENCE_LIMITS_KM = (15.0, 60.0)
ESTUARY_LENGTHS = 3.0
#: Funnel depth at the mouth: ``2 R + 2`` m within these limits (Thames ~6 m
#: tide, ~14 m; Severn ~12 m tide, ~26 m), halving every two convergence lengths.
ESTUARY_DEPTH_LIMITS_M = (6.0, 40.0)
#: Cold-phase ice at least this strong made the valley a fjord's, not a ria's.
GLACIATED = 0.5
#: Rows at each pole never shaped.
POLAR_ROWS = 2
#: Cells of each river's main channel, from its mouth upstream, the report
#: keeps to say which river a drowned valley or funnel is.
TRUNK_CELLS = 48


def lowstand_m(cfg) -> float:
    """How far below today's sea the world's last glacial lowstand stood, m."""
    if not bool(getattr(cfg, "glaciation_enabled", True)):
        return 0.0
    strength = float(np.clip(float(getattr(cfg, "glacial_history_strength", 1.0)), 0.0, 2.0))
    already = max(0.0, float(getattr(cfg, "glacial_sea_level_drop_m", 0.0) or 0.0))
    return max(0.0, LOWSTAND_M * strength - already)


def incision_m(drainage_km2: float, lowstand: float) -> float:
    """How far below the present sea a river's valley floor was cut at its mouth."""
    share = INCISION_SHARE[0] + INCISION_SHARE[1] * math.log10(max(float(drainage_km2), 1.0) / 1000.0)
    return float(lowstand) * float(np.clip(share, *INCISION_LIMITS))


def reach_km(drainage_km2):
    """The e-folding distance inland of a valley's cut, km."""
    return np.clip(REACH_KM_PER_ROOT_KM2 * np.sqrt(np.maximum(drainage_km2, 0.0)),
                   *REACH_LIMITS_KM)


def valley_width_km(drainage_km2):
    return VALLEY_KM_PER_ROOT_KM2 * np.sqrt(np.maximum(drainage_km2, 0.0))


def funnel(tidal_range_m: float, drainage_km2: float) -> Dict[str, float]:
    """A tidal funnel's mouth width, convergence length and mouth depth."""
    width = min(ESTUARY_KM_PER_TIDE_M * float(tidal_range_m), ESTUARY_MAX_WIDTH_KM,
                ESTUARY_VALLEY_CAP * float(valley_width_km(drainage_km2)))
    return {"width_km": width,
            "convergence_km": float(np.clip(width, *CONVERGENCE_LIMITS_KM)),
            "depth_m": float(np.clip(2.0 * float(tidal_range_m) + 2.0, *ESTUARY_DEPTH_LIMITS_M))}


def _children(down: np.ndarray, channel: np.ndarray):
    """Upstream channel cells of each channel cell: ``(starts, order)`` over
    the receiver, so cell ``c``'s are ``order[starts[c]:starts[c + 1]]``."""
    cells = np.flatnonzero(channel)
    receiver = down[cells]
    ok = receiver >= 0
    ok[ok] = channel[receiver[ok]]
    cells, receiver = cells[ok], receiver[ok]
    order = cells[np.argsort(receiver, kind="stable")]
    counts = np.bincount(receiver, minlength=down.size)
    starts = np.concatenate(([0], np.cumsum(counts)))
    return starts, order


def _ocean_mouths(grid, hydro, land: np.ndarray, skip: np.ndarray) -> List[Dict[str, Any]]:
    """The rivers that reach the world ocean, largest first, with their last land cell."""
    from .sea_basins import sea_basins
    labels, _ = sea_basins(grid, ~np.asarray(land, dtype=bool))
    ocean = labels.reshape(-1) == 0
    land_flat = np.asarray(land, dtype=bool).reshape(-1)
    out = []
    for record in getattr(hydro, "rivers", None) or []:
        path = np.asarray(record["path"], dtype=np.int64)
        if record.get("terminal_kind") != "ocean" or path.size < 2:
            continue
        mouth = int(path[-1])
        last = int(path[-2]) if not land_flat[mouth] else mouth
        if not ocean[mouth] or not land_flat[last] or skip.reshape(-1)[path].any():
            continue
        out.append({"record": record, "mouth": mouth, "last_land": last,
                    "path": path[:int(np.flatnonzero(path == last)[0]) + 1]})
    out.sort(key=lambda m: -float(m["record"]["drainage_km2"]))
    return out


def shape_coast(cfg, grid, hydro, elev: np.ndarray, land: np.ndarray, *,
                blocked: Optional[np.ndarray] = None,
                built_deltas: Sequence[Mapping[str, Any]] = (),
                glacial_intensity: Optional[np.ndarray] = None,
                tidal_range_at=None, within: Optional[np.ndarray] = None
                ) -> Optional[Dict[str, Any]]:
    """Drown the valleys the lowstand cut and open the tidal funnels.

    ``hydro`` is the hydrology routed on ``elev`` (its ``rivers``,
    ``channel_downstream``, ``channel_step_km``, ``channel_drainage_km2``,
    ``is_river``). Returns ``None`` when nothing changes, else the new
    elevation and land, the per-cell change and the report.
    ``tidal_range_at(records)`` returns each mouth's tidal range; by default
    the deltas' :func:`world.delta_building.mouth_forcing`. With ``within``,
    only the valleys and funnels whose drowned cells meet it are made (a
    local rebuild's edited reach, world/local_rebuild.py); the rest are left
    out of the change and the report.
    """
    lowstand = lowstand_m(cfg)
    if lowstand <= 0.0:
        return None
    started = time.perf_counter()
    from .delta_building import fan_volume_m3, river_load
    from .sea_basins import land_mask, sea_basins
    from .surface_topology import neighbours, step_lengths_m

    z0 = np.asarray(elev, dtype=np.float64)
    shape = z0.shape
    h, w = shape
    land = np.asarray(land, dtype=bool)
    land_flat = land.reshape(-1)
    z_flat = z0.reshape(-1)
    area = np.broadcast_to(np.asarray(grid.cell_area_km2, dtype=float), shape).reshape(-1)
    cell_km = math.pi * float(grid.radius_km) / h

    # Ground nothing here may change.
    hold = np.zeros(shape, dtype=bool) if blocked is None else np.asarray(blocked, dtype=bool).copy()
    hold[:POLAR_ROWS] = True
    hold[h - POLAR_ROWS:] = True
    fan = np.zeros(z_flat.size, dtype=bool)
    for built in built_deltas or ():
        fan[np.asarray([built["apex"], *built["cells"]], dtype=np.int64)] = True
    hold |= fan.reshape(shape)
    water = getattr(hydro, "water", None)
    if water is not None:
        hold |= np.asarray(water, dtype=bool)
    adjacent = neighbours(grid)[:8]
    # A dry hollow below the datum is a lake's ground; sea beside it would
    # reach it and make it sea.
    hollow = land_flat & (z_flat <= 0.0)
    if hollow.any():
        hold |= hollow[adjacent].any(axis=0).reshape(shape) | hollow.reshape(shape)
    hold_flat = hold.reshape(-1)
    ice = (np.zeros(z_flat.size, dtype=bool) if glacial_intensity is None
           else np.asarray(glacial_intensity, dtype=float).reshape(-1) >= GLACIATED)
    taken = None if within is None else np.asarray(within, dtype=bool).reshape(-1)

    down = np.asarray(hydro.channel_downstream, dtype=np.int64).reshape(-1)
    step_km = np.asarray(hydro.channel_step_km, dtype=float).reshape(-1)
    drain = np.asarray(getattr(hydro, "channel_drainage_km2", hydro.drainage_km2),
                       dtype=float).reshape(-1)
    channel = np.asarray(hydro.is_river, dtype=bool).reshape(-1) & land_flat
    starts, upstream = _children(down, channel)
    distance = step_lengths_m(grid, adjacent) / 1000.0

    # The deltas' rivers built their fans in their valleys.
    mouths = _ocean_mouths(grid, hydro, land, fan.reshape(shape))
    target = np.full(z_flat.size, np.inf)
    ria_rows: List[Dict[str, Any]] = []

    def trunk(m):
        # Which river this is: its main channel from the mouth upstream, so
        # whatever names the river after the final water is routed can be
        # found along it (world/geosite_shaped.py).
        return [int(cell) for cell in m["path"][::-1][:TRUNK_CELLS]]

    def lower(cells, heights):
        np.minimum.at(target, cells, heights)

    def flanks(cell: int, half_km: float, depth_m: float, cells: list, heights: list):
        if half_km < cell_km * COVER_SHARE:
            return
        for k in range(8):
            n = int(adjacent[k, cell])
            if n != cell and land_flat[n] and not hold_flat[n] and distance[k, cell] <= half_km:
                cells.append(n)
                heights.append(z_flat[n] - depth_m)

    # 1. Valleys cut toward the lowstand, drowned where their floor is under the sea.
    for m in mouths:
        last = m["last_land"]
        if hold_flat[last] or ice[last]:
            continue
        cut0 = z_flat[last] + incision_m(drain[last], lowstand)
        cells, heights = [], []
        stack = [(last, cut0, 0.0)]
        while stack:
            cell, cut, along = stack.pop()
            if hold_flat[cell] or ice[cell] or along > MAX_REACH_KM:
                continue
            floor = z_flat[cell] - cut
            if floor < -MIN_DEPTH_M and valley_width_km(drain[cell]) >= cell_km * COVER_SHARE:
                cells.append(cell)
                heights.append(floor)
                flanks(cell, 0.5 * float(valley_width_km(drain[cell])), 0.5 * cut, cells, heights)
            for child in upstream[starts[cell]:starts[cell + 1]]:
                child = int(child)
                fade = math.exp(-float(step_km[child]) / float(reach_km(drain[child])))
                if cut * fade > MIN_DEPTH_M:
                    stack.append((child, cut * fade, along + float(step_km[child])))
        if not cells:
            continue
        cells_a = np.asarray(cells, dtype=np.int64)
        floors = np.asarray(heights, dtype=float)
        # The river's Holocene load fills its drowned valley back up.
        load = river_load(hydro, m["record"], last)
        unique, first = np.unique(cells_a, return_index=True)
        cut_m3 = float((area[unique] * 1e6 * np.maximum(-floors[first], 0.0)).sum())
        fill = min(1.0, fan_volume_m3(load["sediment_mt_yr"]) / max(cut_m3, 1.0))
        filled = floors * (1.0 - fill)
        keep = filled < -MIN_DEPTH_M
        if not keep.any() or (taken is not None and not taken[cells_a[keep]].any()):
            continue
        lower(cells_a[keep], filled[keep])
        ria_rows.append({"mouth": int(m["mouth"]), "last_land": int(last),
                         "_cells": np.unique(cells_a[keep]),
                         "trunk": trunk(m),
                         "drainage_km2": round(float(m["record"]["drainage_km2"]), 1),
                         "incision_m": round(cut0 - z_flat[last], 1),
                         "infill_share": round(fill, 3),
                         "cells": 0})

    # 2. Tidal funnels at the mouths no delta fills.
    estuary_rows: List[Dict[str, Any]] = []
    candidates = [m for m in mouths if not hold_flat[m["last_land"]]
                  and funnel(ESTUARY_MAX_WIDTH_KM / ESTUARY_KM_PER_TIDE_M,
                             m["record"]["drainage_km2"])["width_km"] >= cell_km * COVER_SHARE]
    if candidates:
        if tidal_range_at is None:
            from .delta_building import mouth_forcing

            def tidal_range_at(records):
                return [f["tidal_range_m"] for f in mouth_forcing(grid, cfg, z0, land, records)]
        ranges = tidal_range_at([{"apex": m["last_land"], "row": m["mouth"] // w,
                                  "col": m["mouth"] % w} for m in candidates])
        for m, tide in zip(candidates, ranges):
            tide = float(tide)
            if tide < ESTUARY_MIN_TIDE_M:
                continue
            shape_m = funnel(tide, m["record"]["drainage_km2"])
            width0, lb = shape_m["width_km"], shape_m["convergence_km"]
            depth0 = min(shape_m["depth_m"], lowstand)
            cells, heights = [], []
            along = 0.0
            for cell in m["path"][::-1]:
                cell = int(cell)
                width = width0 * math.exp(-along / lb)
                if (hold_flat[cell] or width < cell_km * COVER_SHARE
                        or along > ESTUARY_LENGTHS * lb):
                    break
                depth = depth0 * math.exp(-along / (2.0 * lb))
                cells.append(cell)
                heights.append(-depth)
                flanks(cell, 0.5 * width, 0.5 * depth, cells, heights)
                along += float(step_km[cell])
            if not cells:
                continue
            cells_a = np.asarray(cells, dtype=np.int64)
            if taken is not None and not taken[cells_a].any():
                continue
            lower(cells_a, np.minimum(np.asarray(heights), -MIN_DEPTH_M))
            estuary_rows.append({"mouth": int(m["mouth"]), "last_land": int(m["last_land"]),
                                 "_cells": np.unique(cells_a),
                                 "trunk": trunk(m),
                                 "drainage_km2": round(float(m["record"]["drainage_km2"]), 1),
                                 "tidal_range_m": round(tide, 2),
                                 "mouth_width_km": round(width0, 1),
                                 "convergence_km": round(lb, 1),
                                 "length_km": round(along, 1), "cells": 0})

    lowered = np.isfinite(target) & land_flat & ~hold_flat & (target < -MIN_DEPTH_M)
    if not lowered.any():
        return None
    z = z_flat.copy()
    z[lowered] = target[lowered]
    # Only where the sea reaches: anything else would be a lake.
    labels, _ = sea_basins(grid, (~land_flat | lowered).reshape(shape))
    stranded = lowered & (labels.reshape(-1) < 0)
    z[stranded] = z_flat[stranded]
    lowered &= ~stranded
    if not lowered.any():
        return None
    z = z.reshape(shape)
    new_land = land & ~lowered.reshape(shape)
    if not np.array_equal(land_mask(grid, z), land_mask(grid, z0) & ~lowered.reshape(shape)):
        raise ValueError("Coastal forms changed which water is sea beyond the cells they drowned")

    from .analysis import label_components
    landmasses_before = len(label_components(grid, land)[1])
    landmasses_after = len(label_components(grid, new_land)[1])
    drowned = lowered.reshape(shape)
    # What each mouth kept once the stranded cells went back.
    for rows in (ria_rows, estuary_rows):
        for row in rows:
            row["cells"] = int(lowered[row.pop("_cells")].sum())
    ria_rows = [row for row in ria_rows if row["cells"]]
    estuary_rows = [row for row in estuary_rows if row["cells"]]
    km2 = float(area[lowered].sum())
    land_km2 = float(area[land_flat].sum())
    report = {
        "model": ("Valleys cut toward the last glacial lowstand and drowned by the sea's "
                  "rise where the ocean reaches them, refilled by each river's Holocene "
                  "load (Dalrymple et al. 1992); tidal funnels narrowing exponentially "
                  "inland at macrotidal mouths with no delta (Savenije 2005)"),
        "lowstand_m": round(lowstand, 1),
        "drowned_cells": int(lowered.sum()),
        "drowned_km2": round(km2, 1),
        "land_share_lost": round(km2 / max(land_km2, 1e-9), 6),
        "rias": len(ria_rows),
        "ria_cells": int(sum(row["cells"] for row in ria_rows)),
        "estuaries": len(estuary_rows),
        "estuary_cells": int(sum(row["cells"] for row in estuary_rows)),
        "stranded_cells_left": int(stranded.sum()),
        # Edge to edge, as the deltas count them: drowned valleys that meet
        # behind a hill leave it an island.
        "landmasses_before": landmasses_before,
        "landmasses_after": landmasses_after,
        "deepest_m": round(float(-z.reshape(-1)[lowered].min()), 1),
        "ria_mouths": ria_rows[:24],
        "estuary_mouths": estuary_rows[:24],
        "seconds": round(time.perf_counter() - started, 2),
    }
    change = (z.astype(np.float32).astype(np.float64)
              - z0.astype(np.float32).astype(np.float64))
    change[~drowned] = 0.0
    return {"elevation": z, "land": new_land, "change_m": change, "drowned": drowned,
            "report": report,
            # Whose load stays in the valley it drowned: none reaches the coast.
            "ria_mouths": [int(row["mouth"]) for row in ria_rows]}


def drowned_rivers(grid, hydro, land: np.ndarray,
                   report: Optional[Mapping[str, Any]]) -> set:
    """The traced rivers (indices into ``hydro.rivers``, routed on the final
    coast) whose valleys the sea's rise drowned, so the world can name each.

    A river the report lists is found along the main channel it keeps
    (``trunk``, from the mouth upstream): the first of its cells, or a cell
    beside one, a traced river runs in, the largest such river first, as
    world/geosite_shaped.py looks for it. The report keeps two dozen mouths
    of each kind; any other river whose mouth opens on drowned water counts
    too.
    """
    rivers = list(getattr(hydro, "rivers", None) or [])
    form = getattr(hydro, "coastal_form_m", None)
    if not rivers or form is None:
        return set()
    from .river_courses import ranked
    h, w = int(grid.h), int(grid.w)
    drowned_sea = ((np.asarray(form) < 0.0) & ~np.asarray(land, dtype=bool)).reshape(-1)
    if not drowned_sea.any():
        return set()
    order = ranked(rivers)
    channel: Dict[int, int] = {}
    ends: Dict[int, int] = {}
    def path_of(record: Mapping[str, Any]) -> np.ndarray:
        path = record.get("path")
        return np.asarray(() if path is None else path, dtype=np.int64).reshape(-1)

    for index in order:
        path = path_of(rivers[index]).tolist()
        if path:
            # A path's last cell is the confluence or mouth it ends at: the
            # river below's, as the saved reach graph files it.
            ends.setdefault(path[-1], index)
            for cell in path[:-1]:
                channel.setdefault(cell, index)
    for cell, index in ends.items():
        channel.setdefault(cell, index)
    place = {index: position for position, index in enumerate(order)}

    def around(cell: int) -> List[int]:
        r, c = divmod(cell, w)
        return [(r + dr) * w + (c + dc) % w for dr in (-1, 0, 1) for dc in (-1, 0, 1)
                if 0 <= r + dr < h]

    found = set()
    for key in ("ria_mouths", "estuary_mouths"):
        for row in (report or {}).get(key) or []:
            for cell in (row.get("trunk") or ()) if isinstance(row, Mapping) else ():
                if not isinstance(cell, int) or not 0 <= cell < h * w:
                    continue
                near = [channel[n] for n in ([cell] if cell in channel else around(cell)) if n in channel]
                if near:
                    found.add(min(near, key=place.__getitem__))
                    break
    for index, record in enumerate(rivers):
        path = path_of(record)
        if record.get("terminal_kind") == "ocean" and path.size \
                and drowned_sea[around(int(path[-1]))].any():
            found.add(index)
    return found


def form_coast(cfg, grid, hydro, elev: np.ndarray, land: np.ndarray, *,
               blocked: Optional[np.ndarray] = None,
               built_deltas: Sequence[Mapping[str, Any]] = (),
               glacial_intensity: Optional[np.ndarray] = None,
               climate=None, hotspots=None,
               wear_m: Optional[np.ndarray] = None,
               walls: Optional[np.ndarray] = None) -> Optional[Dict[str, Any]]:
    """The coast the sea leaves: the valleys its rise drowned
    (:func:`shape_coast`), then the barriers, lagoons, spits, reefs and atolls
    it builds on that coast (world/coastal_deposits.py). ``walls`` are the
    built islands' cells, whose sea walls nothing is built against.

    Returns ``None`` when neither step ran, else the final elevation and
    land with each step's own result (``forms``, ``deposits``; either may be
    ``None``).
    """
    from .coastal_deposits import deposit_coast
    formed = shape_coast(cfg, grid, hydro, elev, land, blocked=blocked,
                         built_deltas=built_deltas, glacial_intensity=glacial_intensity)
    if formed is not None:
        elev, land = formed["elevation"], formed["land"]
    deposits = deposit_coast(
        cfg, grid, hydro, elev, land, blocked=blocked, built_deltas=built_deltas,
        drowned=None if formed is None else formed["drowned"], climate=climate,
        hotspots=hotspots, wear_m=wear_m, walls=walls,
        sinks=() if formed is None else formed["ria_mouths"])
    if formed is None and deposits is None:
        return None
    if deposits is not None:
        elev, land = deposits["elevation"], deposits["land"]
    return {"elevation": elev, "land": land, "forms": formed, "deposits": deposits}
