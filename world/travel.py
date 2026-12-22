"""Author-facing travel routes over a committed simulated world.

The generator already saves the fields a route planner needs: elevation,
biomes, hydrology, roads, currents, realms, resources and seasonal runoff.
This module turns those archives into a deliberately approximate story tool.
It answers "what would this journey cost and what would shape it?" without
pretending to be turn-by-turn navigation.

Settings, input catalogues, physical route costs and narrative readings have
separate owners; this module coordinates one saved or dated journey.
"""

from __future__ import annotations

import copy
import math
import os
import threading
from collections import OrderedDict
from functools import lru_cache
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping

import numpy as np

from .biomes import BIOME_INDEX, BIOME_NAMES
from .freshness import stat_stamp
from .manifest import read_json
from .resources import RESOURCE_NAMES
from .route_kinds import RAIL_KINDS, RAIL_SPEED_KM_DAY
from .travel_geometry import travel_grid_for, travel_router
from .underworld import PORTAL_REACH_KM
from .ui_text import Joined, Text, messages
from world.travel_ground import (
    SAILING_FACTOR_BOUNDS,
    _astar,
    _physical_edge_costs,
    _cell_distance_weights,
    _edge_distances,
    _edge_factors,
    _path_effective_distance,
    _profile_cost,
    _realm_boundary_mask,
    _road_going,
    _route_distance,
    _route_kinds_along,
    _route_layers,
    _sailing_factor,
)
from world.travel_inputs import _load_json, travel_places
from world.travel_reading import (
    _current_advantage,
    _display_coordinates,
    _elevation_profile,
    _journal,
    _nautical_plan,
    _supply_plan,
    _wind_advantage,
)
from world.travel_settings import (
    APPROACH_WALK,
    LAND_COSTS,
    MODES,
    NAVIGABLE_M,
    PORTAGE_KM_DAY,
    PROFILES,
    RAIL_WALK,
    RIM_WALK,
    RESOURCE_TRADE_GOODS,
    SEASONS,
    _land,
    is_flying,
)

ROUTING_MODEL = 2


def _door_to_door(grid, approaches, ground_router, going, *,
                  profile, names, sea, passage=("sea", "ship"), **layers) -> Dict[str, Any]:
    """A sea journey from town to town: overland to the quay, the water
    passage, and overland from the far quay.

    Sailing time starts and ends where the sea lane does, so a harbour
    approach it leaves out is walked here with the land travel model: the
    same going, roads and objective an overland journey between those cells
    is solved and timed with. Each approach ends with its step from the quay
    onto the water, timed at the quay's own going, so the legs meet the
    passage where it begins and the whole is the sum of its parts.
    """
    speed = float(MODES[APPROACH_WALK]["speed_km_day"])
    selected = _profile_cost(going, profile, mode=APPROACH_WALK, **layers)
    roads = layers["roads"]

    def overland(access, outward):
        cells = access[1]
        if len(cells) < 2:
            # The town stands on the water the lane begins in.
            return None
        town, quay, water = cells[0], cells[-2], cells[-1]
        ends = (town, quay) if outward else (quay, town)
        path, _score = _astar(None, selected, grid, *ends, router=ground_router)
        step_km = _route_distance(grid, [quay, water])
        km = _route_distance(grid, path) + step_km
        days = (float(_physical_edge_costs(grid, path, going).sum())
                + step_km * float(going[quay])) / speed
        full = path + [water] if outward else [water] + path
        weights = _cell_distance_weights(grid, path)
        road = float(np.dot([roads[cell] for cell in path], weights)
                     / (float(weights.sum()) or 1.))
        return {"kind": "land", "mode": APPROACH_WALK,
                "mode_label": MODES[APPROACH_WALK]["label"],
                "from": names[0] if outward else None,
                "to": None if outward else names[1],
                "distance_km": round(km, 1), "travel_days": round(days, 1),
                "road_share": round(road, 3),
                "route": {"type": "LineString",
                          "coordinates": _display_coordinates(grid, full)}}

    legs = [overland(approaches[0], True),
            {"kind": passage[0], "mode": passage[1], "mode_label": MODES[passage[1]]["label"],
             "distance_km": sea[0], "travel_days": sea[1]},
            overland(approaches[1], False)]
    legs = [leg for leg in legs if leg]
    # The whole is the sum of the legs as they are shown.
    return {"distance_km": round(sum(leg["distance_km"] for leg in legs), 1),
            "travel_days": round(sum(leg["travel_days"] for leg in legs), 1),
            "approach_mode": APPROACH_WALK,
            "approach_mode_label": MODES[APPROACH_WALK]["label"],
            "legs": legs}

def _to_grid(plane: np.ndarray, shape) -> Any:
    """A saved plane on the terrain grid: as it is, repeated up from a grid
    that divides it, or None."""
    if plane.shape == tuple(shape):
        return plane
    if plane.ndim != 2 or shape[0] % plane.shape[0] or shape[1] % plane.shape[1]:
        return None
    return np.repeat(np.repeat(plane, shape[0] // plane.shape[0], axis=0),
                     shape[1] // plane.shape[1], axis=1)


#: The season-free saved ground of the last worlds a journey was costed on,
#: by the files it is read from: a book's Checks solve a journey per claim,
#: and each read the grid, the saved routes and the slopes afresh (a sixth of
#: a second on a Quick world). Its arrays are read-only and shared.
_GROUND: "OrderedDict[tuple, SimpleNamespace]" = OrderedDict()
_GROUND_KEEP = 1
_GROUND_LOCK = threading.Lock()
GROUND_INPUTS = ("world_data.npz", "world_config.json", "transport_source.json",
                 "world_summary.json", "world_features.geojson", "underworld_edits.json")


def _saved_ground(world_dir: str, data_path: str) -> SimpleNamespace:
    """The saved fields every season and year of a journey shares, with the
    current world's roads and railways on its cells."""
    key = (os.path.realpath(world_dir),
           tuple(stat_stamp(os.path.join(world_dir, name)) for name in GROUND_INPUTS))
    with _GROUND_LOCK:
        kept = _GROUND.get(key)
        if kept is not None:
            _GROUND.move_to_end(key)
            return kept
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius = float(config.get("radius_km") or 6371.0)
    with np.load(data_path, allow_pickle=False) as data:
        land = np.asarray(data["land"], dtype=bool)
        def field(key, default=0, dtype=None):
            return np.asarray(data[key], dtype=dtype) if key in data else np.full(land.shape, default, dtype=dtype)
        ground = SimpleNamespace(
            config=config, radius=radius, land=land,
            lakes=np.asarray(data["lake"], dtype=bool) if "lake" in data else np.zeros_like(land),
            elevation=np.asarray(data["elevation"], dtype=float),
            biome=np.asarray(data["biome_id"]),
            realm=field("realm", -1, np.int16),
            rivers=field("is_river", False, bool),
            resources=field("resource_primary_id", 0, np.int16),
            fantasy=field("fantasy_intensity", 0., np.float32),
            suitability=field("suitability", 0., np.float32),
            rockiness=field("soil_rockiness", 0., np.float32),
            current_u=field("current_u", 0., np.float32), current_v=field("current_v", 0., np.float32),
            wind_u=field("wind_u", 0., np.float32), wind_v=field("wind_v", 0., np.float32),
            channel_width=field("channel_width_m", 0., np.float32),
            channel_receiver=field("channel_receiver", -1, np.int64),
        )
    h, w = land.shape
    # A flat world's journeys are costed on its sheet (travel_geometry.py).
    grid = ground.grid = travel_grid_for(config, w, h, radius)
    ground.road_code, ground.rail_code = _route_layers(world_dir, h, w)
    ground.river_services = _saved_river_services(world_dir)
    # The Underworld's passages are read from the world when a journey
    # goes through them (mode_surface).
    ground.world_dir = world_dir
    elevation = ground.elevation
    gy = np.gradient(elevation, axis=0)
    gx = (np.roll(elevation, -1, axis=1) - np.roll(elevation, 1, axis=1)) / 2
    dy_m = max(np.pi * radius / h * 1000.0, 1.0)
    dx_m = np.maximum(2.0 * np.pi * radius * np.cos(grid.lat2d) / w * 1000.0, 1.0)
    if getattr(grid, "plane", False):
        dy_m = dx_m = grid.cell_km * 1000.0
        if not grid.wraps:
            gx = np.gradient(elevation, axis=1)
    ground.slope = np.hypot(gy / dy_m, gx / dx_m)
    for value in vars(ground).values():
        if isinstance(value, np.ndarray):
            value.flags.writeable = False
    with _GROUND_LOCK:
        _GROUND[key] = ground
        while len(_GROUND) > _GROUND_KEEP:
            _GROUND.popitem(last=False)
    return ground


def load_ground(world_dir: str, season: str = "annual", *, temporal=None) -> SimpleNamespace:
    """The saved fields every journey on the planet is costed on, for one
    season: shared by a single journey and the reach map
    (world/travel_reach.py), so both time the same ground alike.

    The arrays are read-only: they are shared by every journey on the
    world until its files change."""
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved simulation grid")
    ground = SimpleNamespace(**vars(_saved_ground(world_dir, data_path)))
    ground.season = season
    land = ground.land
    with np.load(data_path, allow_pickle=False) as data:
        # A flyer meets the chosen season's winds where they are saved
        # (on the climate's own coarser grid, so spread to the cells).
        ground.season_wind_u, ground.season_wind_v = ground.wind_u, ground.wind_v
        if f"season_{season}_wind_u" in data and f"season_{season}_wind_v" in data:
            winds = [_to_grid(np.asarray(data[f"season_{season}_wind_{axis}"], dtype=np.float32), land.shape)
                     for axis in "uv"]
            if all(plane is not None for plane in winds):
                ground.season_wind_u, ground.season_wind_v = winds
        # The chosen season is a date on the calendar, as its runoff and mud
        # are: north and south of the equator get that date's temperature,
        # the seasons' one shared reading (world/seasonal_temperature.py).
        from .seasonal_temperature import season_temperature_grid
        temperature = season_temperature_grid(data, season)
        if temperature is None:
            temp_key = ("temp_coldest" if season == "midwinter" else
                        "temp_warmest" if season == "midsummer" else "temp_annual")
            temperature = np.asarray(data[temp_key])
        ground.temperature = temperature
        runoff_key = f"runoff_{season}_mm"
        ground.runoff = np.asarray(data[runoff_key] if runoff_key in data else
            data["runoff_annual_mm"] if "runoff_annual_mm" in data else data["precip_annual"])

    if temporal:
        h, w = land.shape
        ground.realm, _known_realms = temporal.realm_grid(h, w)
        ground.road_code, ground.rail_code = _route_layers(world_dir, h, w, features=temporal.routes)
        ground.river_services = _temporal_river_services(temporal.routes, ground.grid, h, w)
    ground.roads, ground.rails = ground.road_code >= 0, ground.rail_code >= 0
    # The author's canals are sea to a ship, and the reservoirs behind the
    # author's dams are lakes to everyone else (world/canals.py, world/dams.py).
    from .canals import saved_canal_mask
    from .dams import saved_reservoir_mask
    ground.canals = saved_canal_mask(world_dir, land.shape)
    flooded = saved_reservoir_mask(world_dir, land.shape)
    if flooded is not None:
        ground.lakes = ground.lakes | (flooded & land)
    return ground


def _overland_cost(ground: SimpleNamespace, gait: str) -> np.ndarray:
    """The going for one overland mode: the land travel model."""
    costs = _land(gait)
    climb = costs["slope"] * np.clip(ground.slope, 0.0, 0.25)
    going = 1.0 + climb
    going += costs["rock"] * ground.rockiness
    # Soft waterlogged ground and impassable cold, by trait rather than
    # by name: a caravan is slowed by the going, not by the label.
    from .biome_traits import get_vocabulary
    terrain = get_vocabulary(ground.config.get("biome_vocabulary") or "terran")
    biome, temperature, runoff, land = ground.biome, ground.temperature, ground.runoff, ground.land
    wet = terrain.weight(biome, "waterlogged") * costs["waterlogged"]
    going += wet
    going += terrain.weight(biome, "impassable_cold") * costs["cold"]
    going += np.clip((temperature - 34.0) / 12.0, 0.0, 1.0) * 0.45
    going += np.clip((-temperature - 12.0) / 22.0, 0.0, 1.0) * 0.7
    wet_scale = np.clip(runoff / max(float(np.nanpercentile(runoff[land], 90))
                                     if land.any() else 1.0, 1.0), 0.0, 2.0)
    if ground.season in {"spring", "autumn"}:
        going += wet_scale * costs["mud"]
    return _road_going(going, ground.road_code, gait, climb=climb, wet=wet)


def _saved_river_services(world_dir: str) -> tuple:
    """Recorded navigable river services from transport_source.json, or () when absent."""
    from .transport_facts import read_transport_source
    source = read_transport_source(world_dir)
    if not isinstance(source, Mapping):
        return ()
    settlement = source.get("settlement") or {}
    paths = settlement.get("river_services") or ()
    if not paths:
        return ()
    ends_list = settlement.get("river_service_ends") or ()
    names_list = settlement.get("river_service_names") or ()
    reaches_list = settlement.get("river_service_reaches") or ()
    dirs_list = settlement.get("river_service_direction") or ()
    records = []
    for index, raw_path in enumerate(paths):
        cells = tuple((int(cell[0]), int(cell[1])) for cell in (raw_path or ())
                      if isinstance(cell, (list, tuple)) and len(cell) >= 2)
        ends = ends_list[index] if index < len(ends_list) else ()
        if len(cells) < 2 or not isinstance(ends, (list, tuple)) or len(ends) < 2:
            continue
        direction = str(dirs_list[index] if index < len(dirs_list) else "both").strip().lower()
        if direction not in ("both", "downstream", "upstream"):
            direction = "both"
        reaches = tuple(int(r) for r in (reaches_list[index] if index < len(reaches_list) else ())
                        if isinstance(r, (int, float)) and not isinstance(r, bool))
        name = names_list[index] if index < len(names_list) else None
        records.append({
            "index": index,
            "name": str(name).strip() if name else None,
            "ends": (str(ends[0]), str(ends[1])),
            "direction": direction,
            "reaches": reaches,
            "cells": cells,
        })
    return tuple(records)


def _temporal_river_services(routes, grid, h: int, w: int) -> tuple:
    """Recorded river services standing in a historical year, or ()."""
    records = []
    for index, feature in enumerate(routes or ()):
        props = feature.get("properties") or {}
        if str(props.get("type") or "").casefold() != "river service":
            continue
        ends = props.get("endpoints") or ()
        coords = (feature.get("geometry") or {}).get("coordinates") or ()
        if len(ends) < 2 or len(coords) < 2:
            continue
        cells = []
        for pt in coords:
            if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                continue
            lon, lat = float(pt[0]), float(pt[1])
            row = int(min(max((90.0 - lat) / 180.0 * h, 0), h - 1))
            col = int(((lon + 180.0) / 360.0 * w) % w)
            cell = (row, col)
            if not cells or cells[-1] != cell:
                cells.append(cell)
        if len(cells) < 2:
            continue
        direction = str(props.get("direction") or "both").strip().lower()
        if direction not in ("both", "downstream", "upstream"):
            direction = "both"
        reaches = tuple(int(r) for r in (props.get("reaches") or ())
                        if isinstance(r, (int, float)) and not isinstance(r, bool))
        records.append({
            "index": index,
            "name": str(props.get("name") or "").strip() or None,
            "ends": (str(ends[0]), str(ends[1])),
            "direction": direction,
            "reaches": reaches,
            "cells": tuple(cells),
        })
    return tuple(records)


def _river_service_segment_edges(grid, cells, reaches, network, ground) -> np.ndarray:
    """Per-edge travel days along a recorded river service's cell sequence.

    Uses each reach's Manning downstream/upstream speed from world.river_service,
    falling back to channel_receiver flow direction and RIVER_SERVICE_SPEED_KM_DAY
    when a reach is absent from the saved graph, plus the seasonal cold-water
    ice factor below -2 C.
    """
    from .river_service import RIVER_SERVICE_SPEED_KM_DAY
    edge_km = _edge_distances(grid, cells)
    if len(edge_km) == 0:
        return np.zeros(0, dtype=np.float64)
    # Build lookup of directed reach edges -> speed_km_day from the network.
    edge_speed: Dict[tuple, float] = {}
    if network is not None:
        for rid in reaches:
            info = network.reaches.get(int(rid))
            if info is None:
                continue
            rcells = info.cells
            for a, b in zip(rcells, rcells[1:]):
                edge_speed[(a, b)] = float(info.downstream_km_day)
                edge_speed[(b, a)] = float(info.upstream_km_day)
    h, w = ground.land.shape
    receiver = ground.channel_receiver
    lakes = ground.lakes
    temp = ground.temperature
    down_default = float(RIVER_SERVICE_SPEED_KM_DAY["downstream"])
    up_default = float(RIVER_SERVICE_SPEED_KM_DAY["upstream"])
    still_default = float(RIVER_SERVICE_SPEED_KM_DAY["still"])
    days = np.empty(len(edge_km), dtype=np.float64)
    for i, ((a, b), km) in enumerate(zip(zip(cells, cells[1:]), edge_km)):
        spd = edge_speed.get((a, b))
        if spd is None:
            if lakes[a] and lakes[b]:
                spd = still_default
            else:
                rec_a = int(receiver[a])
                rec_b = int(receiver[b])
                target_a = divmod(rec_a, w) if rec_a >= 0 else None
                target_b = divmod(rec_b, w) if rec_b >= 0 else None
                if target_a == b:
                    spd = down_default
                elif target_b == a:
                    spd = up_default
                else:
                    spd = still_default
        t_mid = 0.5 * (float(temp[a]) + float(temp[b]))
        ice = 1.0 + float(np.clip((-t_mid - 2.0) / 25.0, 0.0, 1.5))
        days[i] = (float(km) / max(spd, 1.0)) * ice
    return days


def _solve_river_service_chain(world_dir: str, ground: SimpleNamespace,
                               start_id: str, end_id: str,
                               start_cell: tuple, end_cell: tuple):
    """Find the fastest chain of recorded river services from start_id to end_id.

    Respects one-way direction ('downstream'/'upstream' run ends[0] -> ends[1]
    only; 'both' runs either way). Returns None if no service chain connects them.
    """
    services = getattr(ground, "river_services", ()) or ()
    if not services:
        return None
    import heapq
    from .river_service import load_river_network
    try:
        network = load_river_network(world_dir)
    except Exception:
        network = None
    adj: Dict[str, list] = {}
    for svc in services:
        a, b = svc["ends"]
        direction = svc["direction"]
        # Forward traversal (ends[0] -> ends[1]) is permitted for all directions.
        fwd_cells = list(svc["cells"])
        fwd_edges = _river_service_segment_edges(ground.grid, fwd_cells, svc["reaches"], network, ground)
        fwd_days = float(fwd_edges.sum())
        fwd_km = _route_distance(ground.grid, fwd_cells)
        adj.setdefault(a, []).append((b, svc, False, fwd_cells, fwd_edges, fwd_days, fwd_km))
        # Reverse traversal (ends[1] -> ends[0]) is permitted only for "both".
        if direction == "both":
            rev_cells = list(reversed(svc["cells"]))
            rev_edges = _river_service_segment_edges(ground.grid, rev_cells, svc["reaches"], network, ground)
            rev_days = float(rev_edges.sum())
            rev_km = _route_distance(ground.grid, rev_cells)
            adj.setdefault(b, []).append((a, svc, True, rev_cells, rev_edges, rev_days, rev_km))
    if start_id not in adj:
        return None
    pq = [(0.0, start_id, [])]
    best = {start_id: 0.0}
    chosen = None
    while pq:
        cost, node, chain = heapq.heappop(pq)
        if cost > best.get(node, float("inf")) + 1e-9:
            continue
        if node == end_id:
            chosen = chain
            break
        for nxt, svc, rev, cells, edges, days, km in adj.get(node, ()):
            nc = cost + days
            if nc + 1e-9 < best.get(nxt, float("inf")):
                best[nxt] = nc
                heapq.heappush(pq, (nc, nxt, chain + [(svc, rev, cells, edges, days, km)]))
    if not chosen:
        return None
    full_path: List[tuple] = []
    edge_parts: List[np.ndarray] = []
    used: List[Dict[str, Any]] = []
    for svc, rev, cells, edges, seg_days, seg_km in chosen:
        if not full_path:
            full_path.extend(cells)
            edge_parts.append(edges)
        elif full_path[-1] == cells[0]:
            full_path.extend(cells[1:])
            edge_parts.append(edges)
        else:
            # Join adjacent landings cleanly across the landing cell.
            bridge_km = _route_distance(ground.grid, [full_path[-1], cells[0]])
            bridge_day = np.array([bridge_km / float(MODES["riverboat"]["speed_km_day"])], dtype=np.float64)
            full_path.extend(cells)
            edge_parts.append(bridge_day)
            edge_parts.append(edges)
        used.append({
            "name": svc["name"] or f"{svc['ends'][0]} – {svc['ends'][1]}",
            "ends": list(svc["ends"]),
            "direction": svc["direction"],
            "reaches": list(svc["reaches"]),
            "travel_direction": "reverse" if rev else "forward",
            "distance_km": round(float(seg_km), 1),
            "travel_days": round(float(seg_days), 1),
        })
    all_edges = np.concatenate(edge_parts) if edge_parts else np.zeros(0, dtype=np.float64)
    total_km = _route_distance(ground.grid, full_path)
    total_days = float(all_edges.sum())
    return full_path, all_edges, total_km, total_days, used


def navigable_water(ground: SimpleNamespace) -> np.ndarray:
    """Where a river boat floats: a channel wide enough, or a lake."""
    return (ground.land & (ground.channel_width >= NAVIGABLE_M)) | ground.lakes


def _river_flow(ground: SimpleNamespace, navigable: np.ndarray):
    """Unit vectors (east, north) from each navigable cell to the cell its
    river runs on to; zero on lakes and still water."""
    h, w = navigable.shape
    flow_u = np.zeros(navigable.shape, dtype=np.float64)
    flow_v = np.zeros(navigable.shape, dtype=np.float64)
    receiver = ground.channel_receiver
    for row, col in zip(*np.nonzero(navigable & (receiver >= 0) & ~ground.lakes)):
        target = divmod(int(receiver[row, col]), w)
        if target == (row, col) or not 0 <= target[0] < h:
            continue
        flow_u[row, col], flow_v[row, col] = ground.grid.bearing((int(row), int(col)), target)
    return flow_u, flow_v


def rim_transit_pace(value) -> float:
    """A journey's own rim-transit pace, km/h, held to the world setting's
    range (world/config.py ``ring_transit_kmh``) and above a walk."""
    from .config import LIMITS
    low, high = LIMITS["ring_transit_kmh"]
    try:
        kmh = float(value)
    except (TypeError, ValueError):
        raise ValueError("The rim transit's speed must be a number of km/h") from None
    if not math.isfinite(kmh):
        raise ValueError("The rim transit's speed must be a number of km/h")
    return float(min(max(kmh, max(low, 10.0)), high))


def mode_surface(ground: SimpleNamespace, mode: str, rim_kmh=None) -> Dict[str, Any]:
    """Where a mode can go and its going: ``passable`` and ``cost`` (the
    multiple of the mode's own pace each cell's ground asks), and for
    flyers and boats the directional planes of the sailing search with the
    step multiplier the planner applies (``edge_factor``). ``rim_kmh``
    runs a ring's rim transit at that pace for this journey instead of the
    world's own (``ring_transit_kmh``)."""
    land, lakes = ground.land, ground.lakes
    result = {"edge_factor": None, "min_factor": 1., "planes": None, "scale": None}
    if mode == "ship":
        passable = ~land & ~lakes
        if getattr(ground, "canals", None) is not None:
            passable = passable | ground.canals
        cell_cost = np.ones_like(ground.elevation, dtype=float)
        # Sea ice and violent magical waters are navigable but costly.
        cell_cost += np.clip((-ground.temperature - 2.0) / 25.0, 0.0, 1.5)
        cell_cost += 0.55 * np.clip(ground.fantasy, 0.0, 1.0)
    elif is_flying(mode):
        # Over land and sea alike, round the peaks above the ceiling; the
        # season's winds along each step speed or slow the flight.
        passable = ground.elevation < float(MODES[mode]["ceiling_m"])
        cell_cost = np.ones_like(ground.elevation, dtype=float)
        zeros = np.zeros_like(cell_cost)
        result["planes"] = (np.asarray(ground.season_wind_u, dtype=np.float64),
                            np.asarray(ground.season_wind_v, dtype=np.float64), zeros, zeros)
    elif mode == "underworld":
        # Only the tunnels, halls, seas and rivers under the world; the walk
        # to and from the portals is the journey's (solve_travel_route).
        from .underworld import travel_surface
        below = travel_surface(ground.world_dir, land.shape)
        passable, cell_cost = below["passable"], below["cost"]
        result["portal"] = below["portal"]
    elif mode == "riverboat":
        # On navigable water at the boat's pace, the current with it or
        # against it; anywhere else on land the boat is carried.
        navigable = navigable_water(ground)
        passable = land | lakes
        cell_cost = np.where(navigable, 1.0, MODES[mode]["speed_km_day"] / PORTAGE_KM_DAY)
        flow_u, flow_v = _river_flow(ground, navigable)
        # The current is read against the full flow, and the wind plane
        # carries the same flow at the 12 m/s the search reads a wind
        # against: downstream about 1.8 times the still-water pace,
        # upstream two-thirds of it.
        result["planes"] = (flow_u * 12., flow_v * 12., flow_u, flow_v)
        result["navigable"] = navigable
    elif mode == "rim":
        # On the line at the author's pace, in this mode's terms; off it the
        # walk's pace and, across the rim seas, a boat's.
        from .ringworld import rim_transit_zones
        zones = rim_transit_zones(ground.config, land.shape)
        if zones is None:
            raise ValueError("This world has no rim transit")
        line, ferry, kmh = zones
        if rim_kmh is not None:
            kmh = rim_transit_pace(rim_kmh)
        pace = MODES["rim"]["speed_km_day"]
        walk = _overland_cost(ground, RIM_WALK) * (pace / MODES[RIM_WALK]["speed_km_day"])
        sea = ferry & ~land
        cell_cost = np.where(line, pace / (kmh * 24.0),
                             np.where(sea, pace / MODES["ship"]["speed_km_day"], walk))
        passable = (land & ~lakes) | line | sea
    else:
        passable = land & ~lakes
        # A rail journey walks to and from the line.
        gait = RAIL_WALK if mode == "rail" else mode
        cell_cost = _overland_cost(ground, gait)
        if mode == "rail":
            # On the line a train runs at its own pace: a main line's is the
            # mode's speed, a branch line's slower; off it, the walk's pace
            # in the train's terms.
            walk = cell_cost * (MODES["rail"]["speed_km_day"]
                                / MODES[RAIL_WALK]["speed_km_day"])
            on_line = np.ones_like(walk)
            for index, kind in enumerate(RAIL_KINDS):
                on_line[ground.rail_code == index] = (MODES["rail"]["speed_km_day"]
                                                      / RAIL_SPEED_KM_DAY[kind])
            cell_cost = np.where(ground.rails, on_line, walk)
            passable = passable | ground.rails
    if result["planes"] is not None:
        wind_u, wind_v, flow_u, flow_v = result["planes"]
        speeds = np.hypot(flow_u[passable], flow_v[passable])
        scale = max(float(np.percentile(speeds, 90.)) if speeds.size else 0., .05)
        result["scale"] = scale
        result["edge_factor"] = _sailing_factor(ground.grid, wind_u, wind_v, flow_u, flow_v, scale)
        result["min_factor"] = SAILING_FACTOR_BOUNDS[0]
    result["passable"], result["cost"] = passable, cell_cost
    return result


def _river_boat_reading(grid, path, edge_days, navigable, planes) -> Dict[str, Any]:
    """How a river-boat journey went: down and up the current, across
    still water, and how far the boat was carried."""
    _wind_u, _wind_v, flow_u, flow_v = planes
    edge_km = _edge_distances(grid, path)
    totals = {"downstream": 0., "upstream": 0., "still": 0., "portage": 0.}
    days = {key: 0. for key in totals}
    portages, carrying = 0, False
    drawn = getattr(path, "bearings", None)
    for index, ((a, b), km, day) in enumerate(zip(zip(path, path[1:]), edge_km, edge_days)):
        if not (navigable[a] and navigable[b]):
            kind = "portage"
            portages += 0 if carrying else 1
            carrying = True
        else:
            carrying = False
            east, north = grid.bearing(a, b) if drawn is None else drawn[index]
            along = .5 * ((flow_u[a] + flow_u[b]) * east + (flow_v[a] + flow_v[b]) * north)
            kind = "downstream" if along > .25 else "upstream" if along < -.25 else "still"
        totals[kind] += float(km)
        days[kind] += float(day)
    total = sum(totals.values()) or 1.
    return {
        **{f"{key}_km": round(value, 1) for key, value in totals.items()},
        **{f"{key}_days": round(value, 1) for key, value in days.items()},
        "portages": int(portages),
        "portage_share": round(totals["portage"] / total, 3),
        "navigable_width_m": NAVIGABLE_M,
        "portage_km_day": PORTAGE_KM_DAY,
    }


def _flight_hazards(grid, path, elevation, temperature, fantasy, mode):
    """What a flight meets aloft: high passes near the ceiling, bitter
    cold, long stretches over open water and wild magic."""
    cells = np.asarray(path, dtype=int)
    if len(cells) < 2:
        return []
    rows, cols = cells[:, 0], cells[:, 1]
    weights = _cell_distance_weights(grid, path)
    total = float(weights.sum()) or 1.
    ceiling = float(MODES[mode]["ceiling_m"])
    readings = (
        ("thin air near the ceiling", elevation[rows, cols] > ceiling * .7),
        ("bitter cold aloft", temperature[rows, cols] < -15.),
        ("long flights over open water", elevation[rows, cols] < 0.),
        ("wild magic in the air", fantasy[rows, cols] > .28),
    )
    hazards = []
    for label, mask in readings:
        share = float(np.dot(mask.astype(float), weights) / total)
        if share >= .025:
            hazards.append({"label": label, "share": round(share, 3)})
    return hazards


def _flight_wind(path, edge_days, edge_factor, wind_u, wind_v, width, grid):
    """The season's winds along a flight, and the time they made or cost."""
    if len(path) < 2:
        return None
    from world.travel_reading import _flow_reading
    alignment, speeds, weights = _flow_reading(path, wind_u, wind_v, width, grid)
    total = float(weights.sum()) or 1.
    mean = float(np.dot(alignment, weights) / total)
    still = float(np.sum([day / max(step, 1e-9)
                          for step, day in zip(_edge_factors(edge_factor, path), edge_days)]))
    flown = float(np.sum(edge_days))
    return {
        "mean_alignment": round(mean, 3),
        "estimated_speed_effect_pct": round((still / flown - 1.) * 100.) if flown > 0 else 0,
        "applied_to_time": True,
        "helping_share": round(float(weights[alignment > .2].sum()) / total, 3),
        "opposing_share": round(float(weights[alignment < -.2].sum()) / total, 3),
        "mean_wind_speed": round(float(np.dot(speeds, weights) / total), 2),
        "interpretation": ("the season's winds carry this flight" if mean > .12 else
                           "the season's winds are against this flight" if mean < -.12 else
                           "the season's winds are mixed or mostly across this flight"),
        "note": "The season's winds are part of the flying time.",
    }


def departure_day_of_year(world_dir: str, departure_day: Any):
    """A journey's departure day of the world's year (1 is its first day)
    and the year's length in days, or (None, None) when no day is set."""
    if departure_day in (None, ""):
        return None, None
    try:
        day = float(departure_day)
    except (TypeError, ValueError):
        raise ValueError("The departure day must be a number") from None
    from .gazetteer import _World, _num
    year_days = _num((_World(world_dir).calendar.get("year") or {}).get("days")) or 365.0
    if not np.isfinite(day) or day < 1 or day >= year_days + 1:
        raise ValueError(f"Choose a departure day from 1 to {int(year_days)}")
    return (int(day) if day.is_integer() else day), float(year_days)


class RoutingContext:
    """The ground a run of journeys over one world shares: each season's
    fields, each mode's going and router, each objective's costs, for the
    current world and for each year of its history a journey is read in.
    It holds them for as long as it is kept (a book's Checks keep one for
    the report), so the world's seasons are not all held between runs.

    ``when`` is None for the current world, or a dated journey's (year,
    branch): one dated state is read for the run, and its ground, going,
    routers and costs are made once from it, where each dated journey used
    to read its state and its ground again."""

    def __init__(self, world_dir: str):
        self.world_dir = world_dir
        self.kept: Dict[tuple, Any] = {}

    def _keep(self, key, make):
        if key not in self.kept:
            self.kept[key] = make()
        return self.kept[key]

    def state(self, year, branch):
        """The world as it stood in ``year`` on ``branch``, read once for
        the run. Journeys only read it."""
        from .historical_cache import state_at
        return self._keep(("state", year, branch), lambda: state_at(self.world_dir, year, branch))

    def ground(self, season: str, when=None) -> SimpleNamespace:
        return self._keep(("ground", season, when), lambda: load_ground(
            self.world_dir, season, temporal=self.state(*when) if when else None))

    def _underworld_stamp(self, mode: str):
        # A journey through the Underworld re-reads its passages and portals
        # when the author's edits change, even on a kept RoutingContext.
        if mode != "underworld":
            return ()
        return stat_stamp(os.path.join(self.world_dir, "underworld_edits.json"))

    def surface(self, season: str, mode: str, when=None) -> Dict[str, Any]:
        edits = self._underworld_stamp(mode)
        return self._keep(("surface", season, mode, when, edits),
                          lambda: mode_surface(self.ground(season, when), mode))

    def router(self, season: str, mode: str, when=None):
        ground = self.ground(season, when)
        edits = self._underworld_stamp(mode)
        return self._keep(("router", season, mode, when, edits), lambda: travel_router(
            ground.grid, self.surface(season, mode, when)["passable"], ground.radius,
            diagonal_links=ground.rails if mode == "rail" else None))

    def boundary(self, season: str, when=None) -> np.ndarray:
        # Realms and land are the same in every season.
        ground = self.ground(season, when)
        return self._keep(("boundary", when), lambda: _realm_boundary_mask(ground.realm, ground.land))

    def cost(self, season: str, mode: str, profile: str, when=None) -> np.ndarray:
        ground = self.ground(season, when)
        edits = self._underworld_stamp(mode)
        return self._keep(("cost", season, mode, profile, when, edits), lambda: _profile_cost(
            self.surface(season, mode, when)["cost"], profile, mode=mode,
            roads=ground.roads if mode != "underworld" else np.zeros_like(ground.roads),
            fantasy=ground.fantasy, temperature=ground.temperature, boundary=self.boundary(season, when),
            suitability=ground.suitability, resources=ground.resources, slope=ground.slope))


@lru_cache(maxsize=4)
def _summary_realm_names(path: str, stamp: tuple) -> Dict[str, str]:
    summary = _load_json(path, {})
    return dict((summary.get("names") or {}).get("realms") or {})


def _realm_names(world_dir: str) -> Dict[str, str]:
    """The current world's realm names by realm key, read once while the
    summary stays as it is (it is the largest file a journey reads)."""
    path = os.path.join(world_dir, "world_summary.json")
    return dict(_summary_realm_names(os.path.realpath(path), stat_stamp(path)))


def solve_travel_route(world_dir: str, start_id: str, end_id: str,
                       mode: str = "foot", season: str = "annual",
                       profile: str = "balanced",
                       party_size: int = 4, *, year=None, history_branch="canon",
                       year_turns=None, departure_day=None, alternatives: bool = True,
                       brief: bool = False, context: "RoutingContext | None" = None,
                       rim_kmh=None, drawn=None) -> Dict[str, Any]:
    """Solve and explain a route between two named saved-world settlements.

    ``drawn`` ([longitude, latitude] points) is a way the author drew in
    place of one to find: nothing is searched, the line is followed exactly
    and read as a found route is, and the two ids are not used
    (world/travel_drawn.py). What it crosses that the party cannot is in
    the result's ``drawn``, with what was assumed there.

    ``alternatives`` False leaves out the other objectives' routes (an
    itinerary's legs, :func:`solve_itinerary`, need only their own).
    ``brief`` keeps the journey's measure (its distance, days, years and
    history) and leaves out the reading of it: the journal, the profile,
    supplies, stops, the sea plan, the walk to the quays and the
    alternatives, empty or None. A book's Checks measure a journey per
    claim and read nothing else. ``context`` (:class:`RoutingContext`)
    shares the current world's ground between a run of journeys; a dated
    journey reads its own year's.

    ``year`` reads the roads, borders and towns of that year of the world's
    history. ``year_turns`` (pairs of travel days from departure and the
    year that begins then) carries a journey on into later years: from
    where the party stands when each year turns, the rest of the way is
    travelled on that year's roads and borders, and the result's
    ``year_legs`` says what each year's leg was. A dated journey given its
    ``departure_day`` (1 is the year's first day) and no turns counts them
    from that day, as a scene's journey does (world/manuscript/journeys.py),
    for as many years as a journey is read across."""
    if mode not in MODES:
        raise ValueError("Unknown travel mode")
    if season not in SEASONS:
        raise ValueError("Unknown travel season")
    if profile not in PROFILES:
        raise ValueError("Unknown travel objective")
    party_size = max(1, min(50, int(party_size)))
    if drawn is not None:
        from . import travel_drawn
        drawn = travel_drawn.drawn_points(drawn)
        start_id = end_id = ""
        alternatives, context = False, None
    from .historical_cache import state_at as HistoricalState
    from .historical_state import scene_year, branch_id
    year, history_branch = scene_year(year), branch_id(history_branch)
    departure_day, year_days = departure_day_of_year(world_dir, departure_day)
    if departure_day is not None and year is not None and not year_turns:
        from .manuscript.journeys import MAX_YEAR_LEGS, year_turns as turns_from
        year_turns = turns_from(departure_day, year, year + MAX_YEAR_LEGS - 1, year_days)
    # A run of journeys (a book's Checks) reads each year's state once.
    when = (year, history_branch) if year is not None else None
    temporal = ((context.state(*when) if context is not None else HistoricalState(world_dir, *when))
                if when else None)
    if temporal and temporal.metadata["status"] == "unavailable":
        raise ValueError(temporal.metadata["note"])
    # The kept places themselves: only read here, and the two ends are
    # copied before they are handed on.
    catalog = travel_places(world_dir, include=(start_id, end_id), _shared=True,
                            **({"year": year, "history_branch": history_branch, "_history": temporal}
                               if year is not None else {}))
    by_id = {row["id"]: row for row in catalog["places"]}
    line = None
    if drawn:
        ground = load_ground(world_dir, season, temporal=temporal)
        line = travel_drawn.draw_line(ground.grid, drawn)
        for which, point in (("start", drawn[0]), ("end", drawn[-1])):
            end = travel_drawn.line_end(
                which, *point, catalog["places"],
                lambda rows, at=line.chart.of(*point): line.chart.km(*at, *line.chart.of(
                    [row["lon"] for row in rows], [row["lat"] for row in rows])),
                at_km=min(60.0, max(travel_drawn.AT_PLACE_KM, 1.5 * ground.grid.dlat_km)))
            end["row"], end["col"] = line.path[0 if which == "start" else -1]
            end["modes"] = [mode]
            by_id[which] = end
        start_id, end_id = "start", "end"
    if start_id == end_id:
        raise ValueError("Choose two different places")
    if start_id not in by_id or end_id not in by_id:
        if temporal and any((temporal.place(pid) or {}).get("presence") == "absent" for pid in (start_id, end_id)):
            raise ValueError("A route endpoint did not stand in the selected historical year")
        raise ValueError("Unknown route endpoint")
    start_place, end_place = by_id[start_id], by_id[end_id]
    if mode == "ship" and (mode not in start_place["modes"]
                           or mode not in end_place["modes"]):
        raise ValueError("Sailing routes require two ports or near-coastal settlements")
    if mode == "riverboat" and (mode not in start_place["modes"]
                                or mode not in end_place["modes"]):
        raise ValueError("A river boat needs a navigable river or a lake beside both places")

    # A run of journeys (a book's Checks) shares one context's ground,
    # going, routers and costs, the current world's and each year's.
    # A journey's own rim pace has its own going, so it reads no shared run.
    rim_kmh = rim_kmh if mode == "rim" and rim_kmh not in (None, "") else None
    run = context if rim_kmh is None else None
    if line is None:
        ground = run.ground(season, when) if run else load_ground(world_dir, season, temporal=temporal)
    config, radius, grid = ground.config, ground.radius, ground.grid
    land, lakes, elevation, biome = ground.land, ground.lakes, ground.elevation, ground.biome
    realm, rivers, resources, fantasy = ground.realm, ground.rivers, ground.resources, ground.fantasy
    suitability, temperature, runoff = ground.suitability, ground.temperature, ground.runoff
    current_u, current_v, wind_u, wind_v = ground.current_u, ground.current_v, ground.wind_u, ground.wind_v
    road_code, rail_code, roads, rails, slope = (ground.road_code, ground.rail_code, ground.roads,
                                                 ground.rails, ground.slope)
    h0, w0 = land.shape
    h, w = land.shape
    factor = 1
    land_share = land
    if temporal:
        # Historical-only towns use the saved grid's geometry too.
        # (Clipped in Python: numpy's clip on one number was most of the
        # time a run of dated journeys spent here.)
        for place in catalog["places"]:
            place["row"] = int(min(max((90 - place["lat"]) / 180 * h0, 0), h0 - 1))
            place["col"] = int(((place["lon"] + 180) / 360 * w0) % w0)
    # The ends are handed back in the answer; the places are kept.
    start_place, end_place = copy.deepcopy(start_place), copy.deepcopy(end_place)
    if mode == "rail" and not rails.any():
        raise ValueError("No railway is established in this historical year" if temporal else
                         "This world has no railway; draw one with the Road tool")
    start_id, end_id = start_place["id"], end_place["id"]
    if mode == "rim" and "rim" not in start_place["modes"]:
        raise ValueError("This world has no rim transit")

    def overland_cost(gait):
        return _overland_cost(ground, gait)

    surface = run.surface(season, mode, when) if run else mode_surface(ground, mode, rim_kmh)
    crossed = None
    if line is not None:
        surface, crossed = travel_drawn.crossing_surface(ground, surface, mode)
    passable, cell_cost = surface["passable"], surface["cost"]
    edge_factor, min_factor = surface["edge_factor"], surface["min_factor"]

    def endpoint(place):
        row = int(np.clip(int(place["row"]) // factor, 0, h - 1))
        col = int(int(place["col"]) // factor) % w
        if mode not in ("ship", "underworld") and not passable[row, col]:
            raise ValueError("The selected settlement endpoint has no passable ground in this travel mode")
        return row, col

    start, goal = endpoint(start_place), endpoint(end_place)
    router = None if line is not None else (
        run.router(season, mode, when) if run else
        travel_router(grid, passable, radius, diagonal_links=rails if mode == "rail" else None))
    endpoint_access = []
    approaches = None
    if mode == "ship" and line is None:
        ground_router = travel_router(grid, land & ~lakes, radius)
        reach = max(float(config.get("port_max_coast_km", 160.)), grid.dlat_km)
        def quays(cell):
            if passable[cell]:
                return {int(router.labels[cell]): (0., [cell])}
            return ground_router.shore_access(cell, router.labels, reach)
        first, last = quays(start), quays(goal)
        shared = first.keys() & last.keys()
        if not shared:
            raise ValueError("No route connects these ports through reachable marine shore access")
        basin = min(shared, key=lambda key: (first[key][0] + last[key][0], key))
        for place, access in ((start_place, first[basin]), (end_place, last[basin])):
            # Overland from the town's cell to where the lane begins, between
            # cell centres; beside it, the coast the town is said to have.
            endpoint_access.append({"id": place["id"], "name": place["name"],
                "distance_km": round(access[0], 1), "included_in_travel_days": False,
                "coast": place.get("coast"),
                "route": {"type": "LineString", "coordinates": _display_coordinates(grid, access[1])}})
        approaches = first[basin], last[basin]
        start, goal = first[basin][1][-1], last[basin][1][-1]
    if mode == "ship" and not (brief and line is not None):
        from .measurements import nearest_mask_distance_km
        coastal_reach = max(50., grid.dlat_km)
        if getattr(grid, "plane", False):
            from .planar_grid import PlanarGrid, TorusGrid
            # A ring wraps round its length only; its rims are walls. A
            # doughnut wraps both ways and measures with its own metric.
            edge = ("wrap" if grid.wraps_y else "ring") if grid.wraps else "sea"
            sheet = (TorusGrid(w, h, *grid.torus, tube=grid.tube) if getattr(grid, "torus", None) is not None
                     else PlanarGrid(w, h, grid.cell_km, edge=edge))
            coast_distance = sheet.distance_to(land)[0]
            coast_distance = np.where(coast_distance <= coastal_reach, coast_distance, np.inf)
        else:
            coast_distance = nearest_mask_distance_km(land, radius, max_distance_km=coastal_reach)
        # This is a geographic coastal zone, not a visibility/shelter claim.
        land_share = np.isfinite(coast_distance)
    if mode == "underworld" and line is None:
        # Overland to a portal, down through the passages, up another portal
        # and overland again: the portals of one connected underworld.
        ground_router = travel_router(grid, land & ~lakes, radius)
        portal_labels = np.where(surface["portal"], router.labels, 0)

        def portals(cell):
            if surface["portal"][cell]:
                return {int(router.labels[cell]): (0., [cell])}
            if not ground_router.mask[cell]:
                return {}
            return ground_router.shore_access(cell, portal_labels, PORTAL_REACH_KM)
        first, last = portals(start), portals(goal)
        shared = first.keys() & last.keys()
        if not shared:
            raise ValueError("No Underworld passage joins portals within reach of both places")
        network = min(shared, key=lambda key: (first[key][0] + last[key][0], key))
        for place, access in ((start_place, first[network]), (end_place, last[network])):
            endpoint_access.append({"id": place["id"], "name": place["name"],
                "distance_km": round(access[0], 1), "included_in_travel_days": False,
                "route": {"type": "LineString", "coordinates": _display_coordinates(grid, access[1])}})
        approaches = first[network], last[network]
        start, goal = first[network][1][-1], last[network][1][-1]
        if start == goal:
            raise ValueError("Both places reach the Underworld by the same portal; walk instead")
    boundary = run.boundary(season, when) if run else _realm_boundary_mask(realm, land)
    selected_cost = (run.cost(season, mode, profile, when) if run else _profile_cost(
        cell_cost, profile, mode=mode, roads=roads if mode != "underworld" else np.zeros_like(roads),
        fantasy=fantasy,
        temperature=temperature, boundary=boundary,
        suitability=suitability, resources=resources, slope=slope))
    speed = float(MODES[mode]["speed_km_day"])
    river_services_used = None
    service_chain = (_solve_river_service_chain(world_dir, ground, start_id, end_id, start, goal)
                     if mode == "riverboat" and line is None and getattr(ground, "river_services", ()) else None)
    if line is not None:
        def drawn_halves(on_path, on_surface, kinds):
            return [half / speed for half in travel_drawn.half_costs(
                grid, on_path, on_surface["cost"], kinds, edge_factor=on_surface["edge_factor"],
                current_u=current_u if mode == "ship" else None,
                current_v=current_v if mode == "ship" else None)]
        path = line.path
        halves = drawn_halves(path, surface, crossed)
        edge_days = halves[0] + halves[1]
        distance_km, days = line.km, float(edge_days.sum())
        effective_distance_km = routing_score = days * speed
    elif service_chain is not None:
        path, edge_days, distance_km, days, river_services_used = service_chain
        effective_distance_km = days * speed
        routing_score = effective_distance_km
    else:
        path, routing_score = _astar(
            passable, selected_cost, grid, start, goal,
            current_u=current_u if mode == "ship" else None,
            current_v=current_v if mode == "ship" else None, router=router,
            edge_factor=edge_factor, min_factor=min_factor)
        distance_km = _route_distance(grid, path)
        effective_distance_km = _path_effective_distance(
            grid, path, cell_cost,
            current_u=current_u if mode == "ship" else None,
            current_v=current_v if mode == "ship" else None, edge_factor=edge_factor)
        edge_days = _physical_edge_costs(grid, path, cell_cost,
            current_u if mode == "ship" else None, current_v if mode == "ship" else None,
            edge_factor=edge_factor) / speed
        days = float(edge_days.sum())
    year_names = None
    # A journey that runs on into later years (``year_turns``) travels
    # each year's leg on that year's roads and borders: where the party
    # stands when a year turns, the rest of the way is chosen again on the
    # new year's (world/historical_state.py), as a traveller would. The
    # ground, the rivers and the weather's seasons are the planet's, and
    # the same every year; the sea has no roads or borders, so a sailing
    # stays on its departure year's.
    year_legs = None
    if temporal is not None and year_turns and mode != "ship":
        legs = [{"year": year, "history": temporal.metadata, "from_day": 0.0, "path": path,
                 "edges": edge_days, "cost": cell_cost, "score": routing_score,
                 "edge_factor": edge_factor, "realm": realm, "names": temporal.realm_names,
                 "roads": roads, "road_code": road_code, "rail_code": rail_code, "rails": rails}]
        for turn_day, turn_year in sorted((float(day), scene_year(value)) for day, value in year_turns):
            if turn_year is None or turn_year == legs[-1]["year"]:
                continue
            leg = legs[-1]
            elapsed = leg["from_day"] + np.concatenate([[0.0], np.cumsum(leg["edges"])])
            at = int(np.searchsorted(elapsed, turn_day, side="left"))
            if at >= len(leg["path"]) - 1:
                break               # arrived before the year turned
            when_k = (turn_year, history_branch)
            later = run.state(*when_k) if run else HistoricalState(world_dir, *when_k)
            if later.metadata["status"] == "unavailable":
                raise ValueError(later.metadata["note"])
            # A run keeps each later year's ground, going, costs and router
            # as it keeps the departure year's.
            ground_k = run.ground(season, when_k) if run else load_ground(world_dir, season, temporal=later)
            if mode == "rail" and not ground_k.rails.any():
                raise ValueError(f"No railway is established in year {turn_year}, when this journey is still under way")
            surface_k = run.surface(season, mode, when_k) if run else mode_surface(ground_k, mode, rim_kmh)
            cell = leg["path"][at]
            if line is not None:
                # The line is the author's: the rest of it is followed as it
                # was drawn, at the new year's going.
                surface_k, crossed_k = travel_drawn.crossing_surface(ground_k, surface_k, mode)
                rest = leg["path"].part(at)
                halves_k = drawn_halves(rest, surface_k, crossed_k)
                for half, later_half in zip(halves, halves_k):
                    half[len(half) - len(later_half):] = later_half
                edges_k = halves_k[0] + halves_k[1]
                leg.update(path=leg["path"].part(0, at + 1), edges=leg["edges"][:at])
                leg["score"] = float(np.sum(leg["edges"])) * speed
                legs.append({"year": turn_year, "history": later.metadata, "from_day": float(elapsed[at]),
                             "path": rest, "score": float(edges_k.sum()) * speed, "cost": surface_k["cost"],
                             "edge_factor": surface_k["edge_factor"], "edges": edges_k,
                             "realm": ground_k.realm, "names": later.realm_names, "roads": ground_k.roads,
                             "road_code": ground_k.road_code, "rail_code": ground_k.rail_code,
                             "rails": ground_k.rails})
                continue
            if not surface_k["passable"][cell]:
                break
            cost_k = (run.cost(season, mode, profile, when_k) if run else _profile_cost(
                surface_k["cost"], profile, mode=mode, roads=ground_k.roads, fantasy=fantasy,
                temperature=temperature, boundary=_realm_boundary_mask(ground_k.realm, land),
                suitability=suitability, resources=resources, slope=slope))
            router_k = (run.router(season, mode, when_k) if run else
                        travel_router(grid, surface_k["passable"], radius,
                                      diagonal_links=ground_k.rails if mode == "rail" else None))
            rest, score_k = _astar(surface_k["passable"], cost_k, grid, cell, goal, router=router_k,
                                   edge_factor=surface_k["edge_factor"],
                                   min_factor=surface_k["min_factor"])
            leg.update(path=leg["path"][:at + 1], edges=leg["edges"][:at],
                       score=leg["score"] * (at / max(1, len(leg["path"]) - 1)))
            legs.append({"year": turn_year, "history": later.metadata, "from_day": float(elapsed[at]),
                         "path": rest, "score": score_k, "cost": surface_k["cost"],
                         "edge_factor": surface_k["edge_factor"],
                         "edges": _physical_edge_costs(grid, rest, surface_k["cost"],
                                                       edge_factor=surface_k["edge_factor"]) / speed,
                         "realm": ground_k.realm, "names": later.realm_names, "roads": ground_k.roads,
                         "road_code": ground_k.road_code, "rail_code": ground_k.rail_code,
                         "rails": ground_k.rails})
        if len(legs) > 1:
            # One path, each cell read in the year it is walked: its realm
            # by name (a year numbers its realms its own way), its roads.
            names: list = []
            lookup: Dict[str, int] = {}

            def named(leg):
                ids = np.unique(leg["realm"])
                table = np.full(int(max(ids.max(), 0)) + 2, -1, dtype=np.int64)
                for value in ids[ids >= 0]:
                    name = str(leg["names"].get(int(value), "Unknown realm"))
                    table[int(value)] = lookup.setdefault(name, len(names))
                    if lookup[name] == len(names):
                        names.append(name)
                return np.where(leg["realm"] >= 0, table[np.maximum(leg["realm"], 0)], -1)

            realm = named(legs[0])
            roads, road_code, rail_code, rails = (np.array(legs[0][key]) for key in
                                                  ("roads", "road_code", "rail_code", "rails"))
            for leg in legs[1:]:
                cells = tuple(np.array(leg["path"]).T)
                realm[cells] = named(leg)[cells]
                for array, key in ((roads, "roads"), (road_code, "road_code"),
                                   (rail_code, "rail_code"), (rails, "rails")):
                    array[cells] = leg[key][cells]
            path = line.path if line is not None else [
                cell for index, leg in enumerate(legs)
                for cell in (leg["path"] if index == 0 else leg["path"][1:])]
            edge_days = np.concatenate([leg["edges"] for leg in legs])
            days = float(edge_days.sum())
            routing_score = float(sum(leg["score"] for leg in legs))
            distance_km = _route_distance(grid, path)
            effective_distance_km = days * speed if line is not None else float(sum(
                _path_effective_distance(grid, leg["path"], leg["cost"], edge_factor=leg["edge_factor"])
                for leg in legs))
            year_names = names
            year_legs = []
            year_sequences = []
            for leg in legs:
                owners = named(leg)
                crossed = [int(owners[cell]) for cell in leg["path"] if int(owners[cell]) >= 0]
                year_sequences.append(crossed)
                year_legs.append({
                    "year": leg["year"], "from_day": round(leg["from_day"], 1),
                    "travel_days": round(float(np.sum(leg["edges"])), 1),
                    "distance_km": round(_route_distance(grid, leg["path"]), 1),
                    "border_crossings": int(sum(a != b for a, b in zip(crossed, crossed[1:]))),
                    "history": leg["history"]})
    flying = is_flying(mode)
    below = mode == "underworld"
    # Roads, fords and the ground underfoot are a walker's and a rider's;
    # a flyer passes over them, a boat keeps to the water and a party in
    # the Underworld walks under them.
    grounded = mode not in {"ship", "riverboat", "underworld"} and not flying
    door_to_door = None
    if approaches and not brief:
        door_to_door = _door_to_door(
            grid, approaches, ground_router, overland_cost(APPROACH_WALK),
            profile=profile, roads=roads, fantasy=fantasy,
            temperature=temperature, boundary=boundary, suitability=suitability,
            resources=resources, slope=slope,
            names=(start_place["name"], end_place["name"]),
            sea=(round(distance_km, 1), round(days, 1)),
            passage=("underworld", "underworld") if below else ("sea", "ship"))
    weights = _cell_distance_weights(grid, path)
    total_weight = float(weights.sum()) or 1.
    def weighted_share(values, cell_weights=weights):
        return float(np.dot(np.asarray(values, dtype=float), cell_weights) / (float(cell_weights.sum()) or 1.))

    path_realms = [int(realm[cell]) for cell in path if int(realm[cell]) >= 0]
    realm_sequence = []
    for realm_id in path_realms:
        if not realm_sequence or realm_sequence[-1] != realm_id:
            realm_sequence.append(realm_id)
    if year_names is not None:
        # Read leg by leg: ground that changes hands under the party as a
        # year turns is a new owner where it stands, not a border crossed.
        realm_sequence = []
        for sequence in year_sequences:
            for index, realm_id in enumerate(sequence):
                if realm_sequence and index == 0:
                    realm_sequence[-1] = realm_id
                elif not realm_sequence or realm_sequence[-1] != realm_id:
                    realm_sequence.append(realm_id)
        realm_sequence = [value for index, value in enumerate(realm_sequence)
                          if not index or realm_sequence[index - 1] != value]
    border_crossings = max(0, len(realm_sequence) - 1)
    drawn_way = None
    if line is not None:
        cell_days = np.zeros(len(path))
        cell_days[:-1] += halves[0]
        cell_days[1:] += halves[1]
        drawn_way = {"points": [list(point) for point in drawn],
                     "crossings": travel_drawn.crossings(line, crossed, cell_days, mode)}
        afloat = (crossed == travel_drawn.SEA) | (crossed == travel_drawn.LAKE)
    realm_names = {} if temporal else _realm_names(world_dir)
    realm_name = lambda value: str(temporal.realm_names.get(int(value), "Unknown realm") if temporal else
                                  realm_names.get(f"C{int(value) + 1}") or f"Realm {int(value) + 1}")
    if year_names is not None:
        # Each cell's realm was read in the year it is walked, by name.
        realm_name = lambda value: (year_names[int(value)] if 0 <= int(value) < len(year_names)
                                    else "Unknown realm")
    border_legs = [
        {"from": realm_name(a), "to": realm_name(b)}
        for a, b in zip(realm_sequence, realm_sequence[1:])
    ]
    path_biomes = np.asarray([int(biome[cell]) for cell in path], dtype=int)
    path_resources = sorted({int(resources[cell]) for cell in path
                             if 0 < int(resources[cell]) < len(RESOURCE_NAMES)})
    hazards = []
    water_way = (_river_boat_reading(grid, path, edge_days, surface["navigable"] if line is None else
                                     surface["navigable"] | afloat, surface["planes"])
                 if mode == "riverboat" else None)
    if water_way and river_services_used:
        water_way["river_services_used"] = river_services_used
    if water_way and water_way["portage_km"] > 0:
        hazards.append({"label": "portages, the boat carried", "share": water_way["portage_share"]})
    if flying:
        hazards.extend(_flight_hazards(grid, path, elevation, temperature, fantasy, mode))
    underworld_way = None
    if below:
        from .underworld import journey_reading
        underworld_way = journey_reading(world_dir, path, land.shape, weights)
        hazards.extend(underworld_way["hazards"])
    # Named hazards are prose, so they stay keyed by name — but a vocabulary
    # without mangroves simply has no mangrove hazard rather than a KeyError.
    for key, label in () if not grounded else (("alpine", "high mountain ground"),
                       ("ice_cap", "permanent ice"),
                       ("marsh", "marsh crossings"),
                       ("swamp", "flooded swamp forest"),
                       ("bog", "bog and fen underfoot"),
                       ("salt_marsh", "tidal salt-marsh creeks"),
                       ("mangrove", "tidal mangrove")):
        if key not in BIOME_INDEX:
            continue
        share = weighted_share(path_biomes == BIOME_INDEX[key]) if len(path) else 0.0
        if share >= 0.025:
            hazards.append({"label": label, "share": round(share, 3)})
    fantasy_share = weighted_share([fantasy[cell] > 0.28 for cell in path])
    if fantasy_share >= 0.02 and not flying:
        hazards.append({"label": "supernatural exposure", "share": round(fantasy_share, 3)})
    river_crossings = sum(bool(rivers[b]) and not bool(rivers[a])
                          for a, b in zip(path, path[1:])) if grounded else 0

    # A flyer reads the ground beneath as the sea's face over water.
    beneath = np.maximum(elevation, 0.) if flying else elevation
    if line is not None and not flying:
        # Nor does a party that takes to the sea walk along its floor.
        beneath = np.where(land, elevation, np.maximum(elevation, 0.))
    elevation_profile = (_elevation_profile(grid, path, beneath)
                         if mode not in ("ship", "underworld") and not brief else None)
    current_effect = (None if brief else
                      _current_advantage(path, current_u, current_v, mode, w, grid=grid, cell_cost=cell_cost))
    wind_effect = (None if brief else
                   _flight_wind(path, edge_days, edge_factor, ground.season_wind_u,
                                ground.season_wind_v, w, grid)
                   if flying else _wind_advantage(path, wind_u, wind_v, mode, w, grid=grid))
    supplies = (_supply_plan(path, grid, mode, party_size, days, biome, runoff,
                             config.get("biome_vocabulary") or "terran",
                             railways=rails if mode == 'rail' else None, edge_days=edge_days,
                             land=land)
                if mode != "ship" and not brief else None)
    nautical_catalog = {**catalog, "_start": start_place, "_end": end_place}
    nautical = (_nautical_plan(
        path, grid, land_share, temperature, fantasy, wind_u, wind_v,
        nautical_catalog, factor, party_size, days, distance_km, edge_days=edge_days)
        if mode == "ship" and not brief else None)
    if nautical:
        nautical["coastal_buffer_km"] = round(coastal_reach, 1)
        hazards = nautical["hazards"]

    resource_counts: Dict[int, float] = {}
    for cell, weight in zip(path, weights):
        resource_id = int(resources[cell])
        if 0 < resource_id < len(RESOURCE_NAMES):
            resource_counts[resource_id] = resource_counts.get(resource_id, 0) + float(weight)
    market_opportunities = []
    for resource_id, count in sorted(resource_counts.items(),
                                     key=lambda item: item[1], reverse=True):
        resource_name = RESOURCE_NAMES[resource_id]
        market_opportunities.append({
            "source": resource_name,
            "goods": RESOURCE_TRADE_GOODS.get(resource_name, resource_name.lower()),
            "route_share": round(count / total_weight, 3),
        })
    if not market_opportunities:
        path_biome_counts = np.bincount(path_biomes, weights=weights, minlength=len(BIOME_NAMES))
        dominant = int(np.argmax(path_biome_counts)) if path_biome_counts.size else 0
        from .biome_traits import get_vocabulary
        _goods = get_vocabulary(config.get("biome_vocabulary") or "terran")
        biome_goods = {index: _goods.goods_for(index)
                       for index in range(len(BIOME_NAMES))
                       if _goods.goods_for(index)}
        if dominant in biome_goods:
            market_opportunities.append({
                "source": BIOME_NAMES[dominant], "goods": biome_goods[dominant],
                "route_share": round(float(path_biome_counts[dominant] / total_weight), 3),
            })

    route_sample = path[::max(1, len(path) // 120)]
    market_stops = []
    others = [] if brief else [place for place in catalog["places"] if place["id"] not in {start_id, end_id}]
    if others:
        # Every town against the sampled route at once, pair by pair the
        # same distance as one call each.
        rows = np.clip(np.array([int(place["row"]) for place in others]) // factor, 0, h - 1)
        cols = (np.array([int(place["col"]) for place in others]) // factor) % w
        sampled = grid.xyz[tuple(np.array(route_sample).T)][None, :, :]
        nearest = grid.great_circle_km(grid.xyz[rows, cols][:, None, :], sampled).min(axis=1)
        for place, distance in zip(others, nearest):
            distance = float(distance)
            if distance <= 180.0:
                market_stops.append({
                    "id": place["id"], "name": place["name"],
                    "realm": place.get("realm"), "distance_from_route_km": round(distance),
                    "port": bool(place.get("port")),
                })
    market_stops.sort(key=lambda row: (row["distance_from_route_km"], row["name"]))

    toll_factor = _land(mode)["toll"] if mode in LAND_COSTS else 5.0
    toll_units = border_crossings * toll_factor * max(1, party_size)
    tolls = {
        "border_crossings": int(border_crossings),
        "border_legs": border_legs,
        "estimated_delay_days": round(border_crossings * (
            _land(mode)["delay"] if mode in LAND_COSTS else .28), 1),
        "suggested_trade_units": round(toll_units),
        "pressure": ("none" if border_crossings == 0 else "light" if border_crossings <= 2
                     else "material" if border_crossings <= 5 else "heavy"),
        "note": "Trade units are an abstract authoring budget, not a generated currency or guaranteed tariff.",
    }

    coordinates = _display_coordinates(grid, path) if line is None else line.coordinates()
    journal = [] if brief or below else _journal(
        path, grid, mode=mode, days=days, biome=biome, elevation=beneath,
        rivers=rivers if grounded else np.zeros_like(rivers),
        realm=realm, roads=roads if grounded else np.zeros_like(roads), runoff=runoff, land=land,
        places=[p for p in catalog["places"] if p["id"] not in {start_id, end_id}],
        factor=factor, realm_name=realm_name,
        vocabulary=config.get("biome_vocabulary") or "terran",
        road_code=road_code if grounded else np.full_like(road_code, -1),
        rail_code=rail_code if grounded else np.full_like(rail_code, -1),
        edge_days=edge_days,
        coastal_zone=land_share if mode == "ship" else None, fantasy=fantasy,
        **({"afloat": afloat if grounded else None, "ashore": crossed == travel_drawn.SHORE}
           if line is not None else {}))
    primary_cells = set(path)
    # Under the world the objectives differ only by its roads and borders,
    # which are the surface's: one route.
    other_profiles = PROFILES if alternatives and not brief and not below else ()
    alternatives = []
    for alternate_profile in other_profiles:
        if alternate_profile == profile:
            continue
        alternate_cost = _profile_cost(
            cell_cost, alternate_profile, mode=mode, roads=roads,
            fantasy=fantasy, temperature=temperature, boundary=boundary,
            suitability=suitability, resources=resources, slope=slope)
        alternate_path, alternate_routing_score = _astar(
            passable, alternate_cost, grid, start, goal,
            current_u=current_u if mode == "ship" else None,
            current_v=current_v if mode == "ship" else None, router=router,
            edge_factor=edge_factor, min_factor=min_factor)
        alternate_effective_distance_km = _path_effective_distance(
            grid, alternate_path, cell_cost,
            current_u=current_u if mode == "ship" else None,
            current_v=current_v if mode == "ship" else None, edge_factor=edge_factor)
        alternate_realms = [int(realm[cell]) for cell in alternate_path
                            if int(realm[cell]) >= 0]
        compressed = []
        for realm_id in alternate_realms:
            if not compressed or compressed[-1] != realm_id:
                compressed.append(realm_id)
        alternative_cells = set(alternate_path)
        shared = len(primary_cells & alternative_cells) / max(1, len(primary_cells | alternative_cells))
        alternate_profile_elevation = (_elevation_profile(grid, alternate_path, elevation)
                                       if mode != "ship" else None)
        alternatives.append({
            "profile": alternate_profile,
            "profile_label": PROFILES[alternate_profile]["label"],
            "description": PROFILES[alternate_profile]["description"],
            "distance_km": round(_route_distance(grid, alternate_path), 1),
            "effective_distance_km": round(alternate_effective_distance_km, 1),
            "routing_score": round(alternate_routing_score, 1),
            "travel_days": round(alternate_effective_distance_km / speed, 1),
            "border_crossings": max(0, len(compressed) - 1),
            "road_share": (round(weighted_share([roads[cell] for cell in alternate_path], _cell_distance_weights(grid, alternate_path)), 3)
                           if grounded else None),
            "ascent_m": (alternate_profile_elevation["ascent_m"]
                         if alternate_profile_elevation else None),
            "route_difference_pct": round((1.0 - shared) * 100),
            "route": {"type": "LineString",
                      "coordinates": _display_coordinates(grid, alternate_path)},
        })
    grid_note = Text("Your line, followed exactly as you drew it, over the saved {width}×{height} terrain cells. "
                     "Journey times remain estimates based on the selected travel assumptions.",
                     width=w, height=h) if line is not None else Text("Solved on the saved {width}×{height} terrain cells, preserving narrow land and water passages. "
                     "Journey times remain estimates based on the selected travel assumptions.", width=w, height=h)
    result = {
        "start": start_place,
        "end": end_place,
        "mode": mode,
        "mode_label": MODES[mode]["label"],
        "season": season,
        "season_label": SEASONS[season],
        "profile": profile,
        "profile_label": PROFILES[profile]["label"],
        "profile_description": PROFILES[profile]["description"],
        "party_size": party_size,
        "year": year,
        "departure_day": departure_day,
        # Each year's leg of a journey that ran on into later years.
        "year_legs": year_legs,
        "arrival_year": year_legs[-1]["year"] if year_legs else year,
        "history_branch": history_branch,
        "history": temporal.metadata if temporal else {"status": "current", "basis": "current_world", "year": None,
                    "branch_id": history_branch, "note": "No year selected; using the current saved world."},
        "distance_km": round(distance_km, 1),
        "effective_distance_km": round(effective_distance_km, 1),
        "routing_score": round(routing_score, 1),
        "travel_days": round(days, 1),
        "border_crossings": int(border_crossings),
        "river_crossings": int(river_crossings),
        "road_share": (round(weighted_share([roads[cell] for cell in path]), 3)
                       if grounded else None),
        # Which roads and railways the route runs on, by share of its length.
        "route_kinds": (_route_kinds_along(path, road_code, rail_code, weights=weights)
                        if grounded else []),
        "flight": ({"ceiling_m": MODES[mode]["ceiling_m"], "hours_aloft": MODES[mode]["hours_aloft"]}
                   if flying else None),
        "water_way": water_way,
        # The caverns, seas and portals an Underworld journey passes, and
        # its biomes by share (world/underworld.py).
        "underworld": underworld_way,
        "rail_share": (round(weighted_share([rails[cell] for cell in path]), 3)
                       if mode == "rail" else None),
        "hazards": hazards,
        "resources_encountered": [RESOURCE_NAMES[index] for index in path_resources],
        "elevation_profile": elevation_profile,
        "current_advantage": current_effect,
        "wind_advantage": wind_effect,
        "nautical": nautical,
        "supplies": supplies,
        "border_legs": border_legs if mode not in ("ship", "underworld") else [],
        "tolls": tolls if mode not in ("ship", "underworld") and not flying and not temporal else None,
        "market_opportunities": market_opportunities[:6] if not temporal else [],
        "market_stops": market_stops[:10] if not temporal else [],
        "journal": journal,
        "alternatives": alternatives,
        "route": {"type": "LineString", "coordinates": coordinates},
        "routing_model": ROUTING_MODEL,
        "endpoint_access": endpoint_access,
        "door_to_door": door_to_door,
        "grid_note": grid_note,
        "i18n": {"grid_note": grid_note.message()},
    }
    if river_services_used:
        result["river_services_used"] = river_services_used
    if drawn_way:
        result["drawn"] = drawn_way
    return result


#: Stops an itinerary takes at most, its start and end among them, and the
#: days a party may rest at a stop.
MAX_STOPS = 8
MAX_REST_DAYS = 60
#: Each leg's colour on the map, in turn.
LEG_COLOURS = ("#71bfd0", "#db8a73", "#a7c86f", "#c49be0", "#e0c36a", "#7fa6cf", "#d77a8c")


def _rest_days(value: Any) -> int:
    try:
        days = float(value or 0)
    except (TypeError, ValueError):
        raise ValueError(Text("Rest days must be a whole number from 0 to {count}.", count=MAX_REST_DAYS)) from None
    if not np.isfinite(days) or not 0 <= days <= MAX_REST_DAYS:
        raise ValueError(Text("Rest days must be a whole number from 0 to {count}.", count=MAX_REST_DAYS))
    return int(days)


def solve_itinerary(world_dir: str, stops: Any, legs: Any, *, season: str = "annual",
                    profile: str = "balanced", party_size: int = 4, year=None,
                    history_branch: str = "canon", departure_day=None,
                    rim_kmh=None) -> Dict[str, Any]:
    """A journey of several legs in order, each with its own way of travel
    and the days rested where it ends: "ride to Kelmar, ship to Saltmere,
    walk the pass". ``rim_kmh`` is the journey's own rim-transit pace for
    every leg that rides it.

    Each leg is solved as a journey of its own (:func:`solve_travel_route`),
    setting out the day the last leg's rest ended, so a dated itinerary's
    legs run on their real dates, into the next year when the year turns.
    The answer reads as one journey: its days and distance summed, its route
    the legs' in turn with a colour each, and one journal across the legs
    with the rest days in it."""
    if not isinstance(stops, list) or not 2 <= len(stops) <= MAX_STOPS:
        raise ValueError(Text("An itinerary needs from 2 to {count} stops.", count=MAX_STOPS))
    stops = [str(stop or "") for stop in stops]
    if not isinstance(legs, list) or len(legs) != len(stops) - 1:
        raise ValueError(Text("Each leg between two stops needs its way of travel."))
    if any(a == b for a, b in zip(stops, stops[1:])):
        raise ValueError(Text("Two stops in a row are the same place; choose another."))
    from .travel_reading import ENCOUNTER_LEAST
    day0, year_days = departure_day_of_year(world_dir, departure_day)
    elapsed = 0.0
    solved: List[Dict[str, Any]] = []
    journal: List[Dict[str, Any]] = []
    coordinates: List[Any] = []
    for index, (a, b, leg) in enumerate(zip(stops, stops[1:], legs)):
        leg = leg if isinstance(leg, Mapping) else {}
        mode = str(leg.get("mode") or "foot")
        # The party rests where a leg ends; at the journey's end it has arrived.
        rest = 0 if index == len(legs) - 1 else _rest_days(leg.get("rest_days"))
        dated: Dict[str, Any] = {}
        if day0 is not None:
            absolute = day0 - 1 + elapsed
            dated["departure_day"] = int(absolute % year_days) + 1
            if year not in (None, ""):
                dated.update(year=int(year) + int(absolute // year_days), history_branch=history_branch)
        elif year not in (None, ""):
            dated.update(year=year, history_branch=history_branch)
        try:
            result = solve_travel_route(world_dir, a, b, mode=mode, season=season, profile=profile,
                                        party_size=party_size, alternatives=False,
                                        rim_kmh=rim_kmh, **dated)
        except ValueError as exc:
            reason = exc.args[0] if exc.args else str(exc)
            raise ValueError(Text("Leg {leg}: {why}", leg=index + 1, why=reason)) from None
        offset = journal[-1]["until"] if journal else 0
        for row in result["journal"]:
            first, last = row["day"] + offset, row["until"] + offset
            entry = {**row, "day": first, "until": last, "leg": index,
                     "title": (Text("Day {day}", day=first) if first == last
                               else Text("Days {first}–{last}", first=first, last=last))}
            entry["i18n"] = messages(entry, ("title", "text", "encounter_why"))
            journal.append(entry)
        arrives = elapsed + float(result["travel_days"])
        if rest:
            first = (journal[-1]["until"] if journal else 0) + 1
            last = first + rest - 1
            end = result["end"]
            entry = {"day": first, "until": last, "leg": index, "rest": True, "ground": "",
                     "title": (Text("Day {day}", day=first) if first == last
                               else Text("Days {first}–{last}", first=first, last=last)),
                     "text": Text("Resting at {place}.", place=end["name"]),
                     "lat": end.get("lat"), "lon": end.get("lon"), "distance_km": 0.0,
                     "encounter_chance": ENCOUNTER_LEAST, "encounter_why": Joined([Text("near a town")], ", "),
                     "settlement": True}
            entry["i18n"] = messages(entry, ("title", "text", "encounter_why"))
            journal.append(entry)
        route = result["route"]["coordinates"]
        coordinates += route[1:] if coordinates and route and coordinates[-1] == route[0] else route
        solved.append({
            "index": index, "start": {"id": result["start"]["id"], "name": result["start"]["name"]},
            "end": {"id": result["end"]["id"], "name": result["end"]["name"]},
            "mode": result["mode"], "mode_label": result["mode_label"],
            "distance_km": result["distance_km"], "travel_days": result["travel_days"],
            "rest_days": rest, "sets_out_after_days": round(elapsed, 1), "arrives_after_days": round(arrives, 1),
            "departure_day": result.get("departure_day"), "year": result.get("year"),
            "border_crossings": result["border_crossings"], "river_crossings": result["river_crossings"],
            "colour": LEG_COLOURS[index % len(LEG_COLOURS)], "route": result["route"],
            "start_place": result["start"], "end_place": result["end"]})
        elapsed = arrives + rest
    modes = {row["mode"] for row in solved}
    first, last = solved[0], solved[-1]
    moving = round(sum(row["travel_days"] for row in solved), 1)
    resting = sum(row["rest_days"] for row in solved)
    out = {
        "itinerary": True, "start": first["start_place"], "end": last["end_place"],
        "stops": [first["start"]] + [row["end"] for row in solved],
        # One way of travel for the weather: a sailing itinerary sails;
        # any other reads the weather as a land journey.
        "mode": modes.pop() if len(modes) == 1 else "foot",
        "mode_label": " · ".join(dict.fromkeys(row["mode_label"] for row in solved)),
        "season": season, "season_label": SEASONS.get(season, season), "profile": profile,
        "profile_label": PROFILES.get(profile, {}).get("label", profile), "party_size": max(1, min(50, int(party_size))),
        "year": None if year in (None, "") else int(year), "history_branch": history_branch,
        "departure_day": day0, "distance_km": round(sum(row["distance_km"] for row in solved), 1),
        "moving_days": moving, "rest_days": resting, "travel_days": round(moving + resting, 1),
        "border_crossings": sum(row["border_crossings"] for row in solved),
        "river_crossings": sum(row["river_crossings"] for row in solved),
        "legs": [{key: value for key, value in row.items() if key not in ("start_place", "end_place")}
                 for row in solved],
        "journal": journal, "route": {"type": "LineString", "coordinates": coordinates},
        "routing_model": ROUTING_MODEL,
    }
    return out


def itinerary_markdown(result: Mapping[str, Any]) -> str:
    """An itinerary as Markdown: its legs, then its journal day by day."""
    names = " → ".join(stop["name"] for stop in result["stops"])
    lines = [f"# {names}", "",
             f"*{result['distance_km']:,.0f} km in about {result['travel_days']:g} days: "
             f"{result['moving_days']:g} on the move and {result['rest_days']} resting. "
             f"{result['season_label']}, party of {result['party_size']}.*", "",
             "## Legs", "", "| Leg | From | To | Travel | Distance | Days | Rest |", "|---|---|---|---|---|---|---|"]
    for row in result["legs"]:
        lines.append(f"| {row['index'] + 1} | {row['start']['name']} | {row['end']['name']} | {row['mode_label']} "
                     f"| {row['distance_km']:,.0f} km | {row['travel_days']:g} | {row['rest_days']} |")
    lines += ["", "## Journal", ""]
    lines += [f"- **{row['title']}**: {row['text']}" for row in result["journal"]]
    lines.append("")
    return "\n".join(lines)
