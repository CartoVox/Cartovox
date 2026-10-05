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

import math
import os
from typing import Any, Dict

import numpy as np

from .biomes import BIOME_INDEX, BIOME_NAMES
from .manifest import read_json
from .resources import RESOURCE_NAMES
from .route_kinds import RAIL_KINDS, RAIL_SPEED_KM_DAY
from .sphere import Grid
from world.travel_ground import (
    _astar,
    _block_mean,
    _block_mode,
    _nearest,
    _path_effective_distance,
    _profile_cost,
    _realm_boundary_mask,
    _road_going,
    _route_distance,
    _route_kinds_along,
    _route_layers,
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
    LAND_COSTS,
    MODES,
    PROFILES,
    RAIL_WALK,
    RESOURCE_TRADE_GOODS,
    SEASONS,
    _land,
)


def solve_travel_route(world_dir: str, start_id: str, end_id: str,
                       mode: str = "foot", season: str = "annual",
                       profile: str = "balanced",
                       party_size: int = 4, *, year=None, history_branch="canon") -> Dict[str, Any]:
    """Solve and explain a route between two named saved-world settlements."""
    if mode not in MODES:
        raise ValueError("Unknown travel mode")
    if season not in SEASONS:
        raise ValueError("Unknown travel season")
    if profile not in PROFILES:
        raise ValueError("Unknown travel objective")
    party_size = max(1, min(50, int(party_size)))
    from .historical_cache import state_at as HistoricalState
    from .historical_state import scene_year, branch_id
    year, history_branch = scene_year(year), branch_id(history_branch)
    temporal = HistoricalState(world_dir, year, history_branch) if year is not None else None
    if temporal and temporal.metadata["status"] == "unavailable":
        raise ValueError(temporal.metadata["note"])
    catalog = travel_places(world_dir, include=(start_id, end_id),
                            **({"year": year, "history_branch": history_branch, "_history": temporal}
                               if year is not None else {}))
    by_id = {row["id"]: row for row in catalog["places"]}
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

    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved simulation grid")
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius = float(config.get("radius_km") or 6371.0)
    with np.load(data_path, allow_pickle=False) as data:
        land_full = np.asarray(data["land"], dtype=bool)
        elevation_full = np.asarray(data["elevation"], dtype=float)
        h0, w0 = land_full.shape
        factor = max(1, int(math.ceil(max(h0 / 240.0, w0 / 480.0))))
        land_share = _block_mean(land_full, factor)
        land = land_share >= 0.28
        lakes = (_block_mean(np.asarray(data["lake"], dtype=bool), factor) >= 0.24
                 if "lake" in data else np.zeros(land.shape, dtype=bool))
        elevation = _block_mean(elevation_full, factor)
        biome = _block_mode(np.asarray(data["biome_id"]), factor)
        realm = _block_mode(np.asarray(data["realm"]), factor) \
            if "realm" in data else np.full(land.shape, -1, dtype=np.int16)
        rivers = _block_mean(np.asarray(data["is_river"], dtype=bool), factor) > 0.08 \
            if "is_river" in data else np.zeros(land.shape, dtype=bool)
        resources = _block_mode(np.asarray(data["resource_primary_id"]), factor) \
            if "resource_primary_id" in data else np.zeros(land.shape, dtype=np.int16)
        fantasy = _block_mean(np.asarray(data["fantasy_intensity"]), factor) \
            if "fantasy_intensity" in data else np.zeros(land.shape, dtype=float)
        suitability = _block_mean(np.asarray(data["suitability"]), factor) \
            if "suitability" in data else np.zeros(land.shape, dtype=float)
        rockiness = _block_mean(np.asarray(data["soil_rockiness"]), factor) \
            if "soil_rockiness" in data else np.zeros(land.shape, dtype=float)
        current_u = _block_mean(np.asarray(data["current_u"]), factor) \
            if "current_u" in data else np.zeros(land.shape, dtype=float)
        current_v = _block_mean(np.asarray(data["current_v"]), factor) \
            if "current_v" in data else np.zeros(land.shape, dtype=float)
        wind_u = _block_mean(np.asarray(data["wind_u"]), factor) \
            if "wind_u" in data else np.zeros(land.shape, dtype=float)
        wind_v = _block_mean(np.asarray(data["wind_v"]), factor) \
            if "wind_v" in data else np.zeros(land.shape, dtype=float)
        temp_key = ("temp_coldest" if season == "midwinter" else
                    "temp_warmest" if season == "midsummer" else "temp_annual")
        temperature = _block_mean(np.asarray(data[temp_key]), factor)
        runoff_key = f"runoff_{season}_mm"
        runoff = (_block_mean(np.asarray(data[runoff_key]), factor)
                  if runoff_key in data else
                  _block_mean(np.asarray(data.get("runoff_annual_mm",
                                                   data["precip_annual"])), factor))

    h, w = land.shape
    grid = Grid(w, h, radius)
    if temporal:
        realm, _known_realms = temporal.realm_grid(h, w)
        # Historical-only towns use the saved grid's geometry too.
        for place in catalog["places"]:
            place["row"] = int(np.clip((90 - place["lat"]) / 180 * h0, 0, h0 - 1))
            place["col"] = int(((place["lon"] + 180) / 360 * w0) % w0)
    road_code, rail_code = _route_layers(world_dir, h, w, **({"features": temporal.routes} if temporal else {}))
    roads = road_code >= 0
    rails = rail_code >= 0
    if mode == "rail" and not rails.any():
        raise ValueError("No railway is established in this historical year" if temporal else
                         "This world has no railway; draw one with the Road tool")
    gy, gx = np.gradient(elevation)
    dy_m = max(np.pi * radius / h * 1000.0, 1.0)
    dx_m = np.maximum(2.0 * np.pi * radius * np.cos(grid.lat2d) / w * 1000.0, 1.0)
    slope = np.hypot(gy / dy_m, gx / dx_m)

    if mode == "ship":
        passable = ~land
        cell_cost = np.ones_like(elevation, dtype=float)
        # Sea ice and violent magical waters are navigable but costly.
        cell_cost += np.clip((-temperature - 2.0) / 25.0, 0.0, 1.5)
        cell_cost += 0.55 * np.clip(fantasy, 0.0, 1.0)
    else:
        passable = land & ~lakes
        # A rail journey walks to and from the line.
        gait = RAIL_WALK if mode == "rail" else mode
        costs = _land(gait)
        climb = costs["slope"] * np.clip(slope, 0.0, 0.25)
        cell_cost = 1.0 + climb
        cell_cost += costs["rock"] * rockiness
        # Soft waterlogged ground and impassable cold, by trait rather than
        # by name: a caravan is slowed by the going, not by the label.
        from .biome_traits import get_vocabulary
        terrain = get_vocabulary(config.get("biome_vocabulary") or "terran")
        wet = terrain.weight(biome, "waterlogged") * costs["waterlogged"]
        cell_cost += wet
        cell_cost += terrain.weight(biome, "impassable_cold") * costs["cold"]
        cell_cost += np.clip((temperature - 34.0) / 12.0, 0.0, 1.0) * 0.45
        cell_cost += np.clip((-temperature - 12.0) / 22.0, 0.0, 1.0) * 0.7
        wet_scale = np.clip(runoff / max(float(np.nanpercentile(runoff[land], 90))
                                         if land.any() else 1.0, 1.0), 0.0, 2.0)
        if season in {"spring", "autumn"}:
            cell_cost += wet_scale * costs["mud"]
        cell_cost = _road_going(cell_cost, road_code, gait, climb=climb, wet=wet)
        if mode == "rail":
            # On the line a train runs at its own pace: a main line's is the
            # mode's speed, a branch line's slower; off it, the walk's pace
            # in the train's terms.
            walk = cell_cost * (MODES["rail"]["speed_km_day"]
                                / MODES[RAIL_WALK]["speed_km_day"])
            on_line = np.ones_like(walk)
            for index, kind in enumerate(RAIL_KINDS):
                on_line[rail_code == index] = (MODES["rail"]["speed_km_day"]
                                               / RAIL_SPEED_KM_DAY[kind])
            cell_cost = np.where(rails, on_line, walk)
            passable = passable | rails

    def endpoint(place):
        row = int(np.clip(int(place["row"]) // factor, 0, h - 1))
        col = int(int(place["col"]) // factor) % w
        return _nearest(passable, row, col, radius=14 if mode == "ship" else 5)

    start, goal = endpoint(start_place), endpoint(end_place)
    boundary = _realm_boundary_mask(realm, land)
    selected_cost = _profile_cost(
        cell_cost, profile, mode=mode, roads=roads, fantasy=fantasy,
        temperature=temperature, boundary=boundary,
        suitability=suitability, resources=resources, slope=slope)
    path, routing_score = _astar(
        passable, selected_cost, grid, start, goal,
        current_u=current_u if mode == "ship" else None,
        current_v=current_v if mode == "ship" else None)
    distance_km = _route_distance(grid, path)
    effective_distance_km = _path_effective_distance(
        grid, path, cell_cost,
        current_u=current_u if mode == "ship" else None,
        current_v=current_v if mode == "ship" else None)
    speed = float(MODES[mode]["speed_km_day"])
    days = effective_distance_km / speed

    path_realms = [int(realm[cell]) for cell in path if int(realm[cell]) >= 0]
    realm_sequence = []
    for realm_id in path_realms:
        if not realm_sequence or realm_sequence[-1] != realm_id:
            realm_sequence.append(realm_id)
    border_crossings = max(0, len(realm_sequence) - 1)
    summary = _load_json(os.path.join(world_dir, "world_summary.json"), {})
    realm_names = (summary.get("names") or {}).get("realms") or {}
    realm_name = lambda value: str(temporal.realm_names.get(int(value), "Unknown realm") if temporal else
                                  realm_names.get(f"C{int(value) + 1}") or f"Realm {int(value) + 1}")
    border_legs = [
        {"from": realm_name(a), "to": realm_name(b)}
        for a, b in zip(realm_sequence, realm_sequence[1:])
    ]
    path_biomes = np.asarray([int(biome[cell]) for cell in path], dtype=int)
    path_resources = sorted({int(resources[cell]) for cell in path
                             if 0 < int(resources[cell]) < len(RESOURCE_NAMES)})
    hazards = []
    # Named hazards are prose, so they stay keyed by name — but a vocabulary
    # without mangroves simply has no mangrove hazard rather than a KeyError.
    for key, label in (("alpine", "high mountain ground"),
                       ("ice_cap", "permanent ice"),
                       ("marsh", "marsh crossings"),
                       ("swamp", "flooded swamp forest"),
                       ("bog", "bog and fen underfoot"),
                       ("salt_marsh", "tidal salt-marsh creeks"),
                       ("mangrove", "tidal mangrove")):
        if key not in BIOME_INDEX:
            continue
        share = float(np.mean(path_biomes == BIOME_INDEX[key])) if len(path) else 0.0
        if share >= 0.025:
            hazards.append({"label": label, "share": round(share, 3)})
    fantasy_share = float(np.mean([fantasy[cell] > 0.28 for cell in path]))
    if fantasy_share >= 0.02:
        hazards.append({"label": "supernatural exposure", "share": round(fantasy_share, 3)})
    river_crossings = sum(bool(rivers[b]) and not bool(rivers[a])
                          for a, b in zip(path, path[1:])) if mode != "ship" else 0

    elevation_profile = (_elevation_profile(grid, path, elevation)
                         if mode != "ship" else None)
    current_effect = _current_advantage(path, current_u, current_v, mode, w)
    wind_effect = _wind_advantage(path, wind_u, wind_v, mode, w)
    supplies = (_supply_plan(path, grid, mode, party_size, days, biome, runoff,
                             config.get("biome_vocabulary") or "terran",
                             railways=rails if mode == 'rail' else None)
                if mode != "ship" else None)
    nautical_catalog = {**catalog, "_start": start_place, "_end": end_place}
    nautical = (_nautical_plan(
        path, grid, land_share, temperature, fantasy, wind_u, wind_v,
        nautical_catalog, factor, party_size, days, distance_km)
        if mode == "ship" else None)
    if nautical:
        hazards = nautical["hazards"]

    resource_counts: Dict[int, int] = {}
    for cell in path:
        resource_id = int(resources[cell])
        if 0 < resource_id < len(RESOURCE_NAMES):
            resource_counts[resource_id] = resource_counts.get(resource_id, 0) + 1
    market_opportunities = []
    for resource_id, count in sorted(resource_counts.items(),
                                     key=lambda item: item[1], reverse=True):
        resource_name = RESOURCE_NAMES[resource_id]
        market_opportunities.append({
            "source": resource_name,
            "goods": RESOURCE_TRADE_GOODS.get(resource_name, resource_name.lower()),
            "route_share": round(count / max(1, len(path)), 3),
        })
    if not market_opportunities:
        path_biome_counts = np.bincount(path_biomes, minlength=len(BIOME_NAMES))
        dominant = int(np.argmax(path_biome_counts)) if path_biome_counts.size else 0
        from .biome_traits import get_vocabulary
        _goods = get_vocabulary(config.get("biome_vocabulary") or "terran")
        biome_goods = {index: _goods.goods_for(index)
                       for index in range(len(BIOME_NAMES))
                       if _goods.goods_for(index)}
        if dominant in biome_goods:
            market_opportunities.append({
                "source": BIOME_NAMES[dominant], "goods": biome_goods[dominant],
                "route_share": round(float(path_biome_counts[dominant] / max(1, len(path))), 3),
            })

    route_sample = path[::max(1, len(path) // 120)]
    market_stops = []
    for place in catalog["places"]:
        if place["id"] in {start_id, end_id}:
            continue
        row = int(np.clip(int(place["row"]) // factor, 0, h - 1))
        col = int(int(place["col"]) // factor) % w
        distance = min(float(grid.great_circle_km(grid.xyz[row, col], grid.xyz[cell]))
                       for cell in route_sample)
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

    coordinates = _display_coordinates(grid, path)
    journal = _journal(
        path, grid, mode=mode, days=days, biome=biome, elevation=elevation,
        rivers=rivers, realm=realm, roads=roads, runoff=runoff, land=land,
        places=[p for p in catalog["places"] if p["id"] not in {start_id, end_id}],
        factor=factor, realm_name=realm_name,
        vocabulary=config.get("biome_vocabulary") or "terran",
        road_code=road_code, rail_code=rail_code)
    primary_cells = set(path)
    alternatives = []
    for alternate_profile in PROFILES:
        if alternate_profile == profile:
            continue
        alternate_cost = _profile_cost(
            cell_cost, alternate_profile, mode=mode, roads=roads,
            fantasy=fantasy, temperature=temperature, boundary=boundary,
            suitability=suitability, resources=resources, slope=slope)
        alternate_path, alternate_routing_score = _astar(
            passable, alternate_cost, grid, start, goal,
            current_u=current_u if mode == "ship" else None,
            current_v=current_v if mode == "ship" else None)
        alternate_effective_distance_km = _path_effective_distance(
            grid, alternate_path, cell_cost,
            current_u=current_u if mode == "ship" else None,
            current_v=current_v if mode == "ship" else None)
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
            "road_share": (round(float(np.mean([roads[cell] for cell in alternate_path])), 3)
                           if mode != "ship" else None),
            "ascent_m": (alternate_profile_elevation["ascent_m"]
                         if alternate_profile_elevation else None),
            "route_difference_pct": round((1.0 - shared) * 100),
            "route": {"type": "LineString",
                      "coordinates": _display_coordinates(grid, alternate_path)},
        })
    return {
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
        "history_branch": history_branch,
        "history": temporal.metadata if temporal else {"status": "current", "basis": "current_world", "year": None,
                    "branch_id": history_branch, "note": "No year selected; using the current saved world."},
        "distance_km": round(distance_km, 1),
        "effective_distance_km": round(effective_distance_km, 1),
        "routing_score": round(routing_score, 1),
        "travel_days": round(days, 1),
        "border_crossings": int(border_crossings),
        "river_crossings": int(river_crossings),
        "road_share": (round(float(np.mean([roads[cell] for cell in path])), 3)
                       if mode != "ship" else None),
        # Which roads and railways the route runs on, by share of its length.
        "route_kinds": (_route_kinds_along(path, road_code, rail_code)
                        if mode != "ship" else []),
        "rail_share": (round(float(np.mean([rails[cell] for cell in path])), 3)
                       if mode == "rail" else None),
        "hazards": hazards,
        "resources_encountered": [RESOURCE_NAMES[index] for index in path_resources],
        "elevation_profile": elevation_profile,
        "current_advantage": current_effect,
        "wind_advantage": wind_effect,
        "nautical": nautical,
        "supplies": supplies,
        "border_legs": border_legs if mode != "ship" else [],
        "tolls": tolls if mode != "ship" and not temporal else None,
        "market_opportunities": market_opportunities[:6] if not temporal else [],
        "market_stops": market_stops[:10] if not temporal else [],
        "journal": journal,
        "alternatives": alternatives,
        "route": {"type": "LineString", "coordinates": coordinates},
        "grid_note": (
            f"Solved on a {w}×{h} story-scale routing grid derived from the "
            f"saved {w0}×{h0} simulation; estimates preserve major terrain, "
            "water, roads, seasons, realms and currents."),
    }
