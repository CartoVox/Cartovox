"""Story-facing travel geometry, weather, supplies and route journal."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Tuple

import numpy as np

from .biomes import BIOME_NAMES
from .route_kinds import ROAD_KIND_PRIORITY
from .sphere import Grid
from world.travel_ground import _route_distance
from world.travel_settings import LAND_COSTS, MODES, RAIL_WALK, _land


#: How the day's account names a road of a kind that is not a rank.
ROAD_KIND_WORDS = {"royal": "the royal road", "cart": "a cart road", "pass": "the pass road",
                   "causeway": "a causeway", "footpath": "a footpath", "old": "an old road"}


def _road_words(cells, road_code, how: str) -> str:
    """"on a made road", or the kind the day's road mostly is."""
    kind = None
    if road_code is not None:
        codes = [int(road_code[c]) for c in cells if road_code[c] >= 0]
        if codes:
            kind = ROAD_KIND_PRIORITY[max(set(codes), key=codes.count)]
    words = ROAD_KIND_WORDS.get(kind)
    if how == "on":
        return f"on {words}" if words else "on a made road"
    return f"part of the way on {words}" if words else "part of the way by road"


def _display_coordinates(grid: Grid, path: List[Tuple[int, int]],
                         limit: int = 260) -> list[list[float]]:
    stride = max(1, int(math.ceil(len(path) / float(limit))))
    sampled = path[::stride]
    if sampled[-1] != path[-1]:
        sampled.append(path[-1])
    return [[float(grid.lon2d_deg[cell]), float(grid.lat2d_deg[cell])]
            for cell in sampled]


def _elevation_profile(grid: Grid, path: List[Tuple[int, int]],
                       elevation: np.ndarray) -> Dict[str, Any]:
    cumulative = [0.0]
    values = [float(elevation[path[0]])]
    ascent = 0.0
    descent = 0.0
    for a, b in zip(path, path[1:]):
        cumulative.append(cumulative[-1] + float(
            grid.great_circle_km(grid.xyz[a], grid.xyz[b])))
        value = float(elevation[b])
        delta = value - values[-1]
        ascent += max(0.0, delta)
        descent += max(0.0, -delta)
        values.append(value)
    stride = max(1, int(math.ceil(len(path) / 90.0)))
    indexes = list(range(0, len(path), stride))
    if indexes[-1] != len(path) - 1:
        indexes.append(len(path) - 1)
    return {
        "ascent_m": round(ascent),
        "descent_m": round(descent),
        "highest_m": round(max(values)),
        "lowest_m": round(min(values)),
        "samples": [{"distance_km": round(cumulative[index], 1),
                     "elevation_m": round(values[index])}
                    for index in indexes],
    }


def _current_advantage(path: List[Tuple[int, int]], current_u: np.ndarray,
                       current_v: np.ndarray, mode: str,
                       width: int) -> Dict[str, Any] | None:
    if mode != "ship" or len(path) < 2:
        return None
    alignments = []
    magnitudes = []
    for (row, col), (next_row, next_col) in zip(path, path[1:]):
        dx = ((next_col - col + width // 2) % width) - width // 2
        dy = next_row - row
        travel_norm = math.hypot(dx, dy) or 1.0
        u, v = float(current_u[row, col]), float(current_v[row, col])
        magnitude = math.hypot(u, v)
        if magnitude <= 1.0e-9:
            continue
        alignments.append((u * dx + v * (-dy)) / (magnitude * travel_norm))
        magnitudes.append(magnitude)
    mean = float(np.mean(alignments)) if alignments else 0.0
    help_share = float(np.mean(np.asarray(alignments) > .2)) if alignments else 0.0
    hinder_share = float(np.mean(np.asarray(alignments) < -.2)) if alignments else 0.0
    return {
        "mean_alignment": round(mean, 3),
        "estimated_speed_effect_pct": round(mean * 23.0, 1),
        "helping_share": round(help_share, 3),
        "opposing_share": round(hinder_share, 3),
        "mean_current_strength": round(float(np.mean(magnitudes)), 3) if magnitudes else 0.0,
        "interpretation": ("currents generally assist this passage" if mean > .12 else
                           "currents generally oppose this passage" if mean < -.12 else
                           "currents are mixed along this passage"),
    }


def _wind_advantage(path: List[Tuple[int, int]], wind_u: np.ndarray,
                    wind_v: np.ndarray, mode: str,
                    width: int) -> Dict[str, Any] | None:
    """Summarise route-relative prevailing wind without claiming a sail plan."""
    if mode != "ship" or len(path) < 2:
        return None
    alignments = []
    speeds = []
    for (row, col), (next_row, next_col) in zip(path, path[1:]):
        dx = ((next_col - col + width // 2) % width) - width // 2
        dy = next_row - row
        travel_norm = math.hypot(dx, dy) or 1.0
        u, v = float(wind_u[row, col]), float(wind_v[row, col])
        speed = math.hypot(u, v)
        if speed <= 1.0e-9:
            continue
        alignments.append((u * dx + v * (-dy)) / (speed * travel_norm))
        speeds.append(speed)
    mean = float(np.mean(alignments)) if alignments else 0.0
    return {
        "mean_alignment": round(mean, 3),
        "estimated_speed_effect_pct": round(mean * 18.0, 1),
        "helping_share": round(float(np.mean(np.asarray(alignments) > .2)), 3)
        if alignments else 0.0,
        "opposing_share": round(float(np.mean(np.asarray(alignments) < -.2)), 3)
        if alignments else 0.0,
        "mean_wind_speed": round(float(np.mean(speeds)), 2) if speeds else 0.0,
        "interpretation": ("prevailing winds generally assist this passage" if mean > .12 else
                           "prevailing winds generally oppose this passage" if mean < -.12 else
                           "prevailing winds are mixed or mostly cross-route"),
    }


def _nautical_plan(path: List[Tuple[int, int]], grid: Grid,
                   land_share: np.ndarray, temperature: np.ndarray,
                   fantasy: np.ndarray, wind_u: np.ndarray, wind_v: np.ndarray,
                   catalog: Mapping[str, Any], factor: int, party_size: int,
                   travel_days: float, route_distance_km: float) -> Dict[str, Any]:
    """Produce sea-specific logistics and exposure metrics for story planning."""
    cumulative = [0.0]
    for a, b in zip(path, path[1:]):
        cumulative.append(cumulative[-1] + float(
            grid.great_circle_km(grid.xyz[a], grid.xyz[b])))

    open_threshold = .02
    longest_open = current_open = 0.0
    for index, (a, b) in enumerate(zip(path, path[1:])):
        segment = cumulative[index + 1] - cumulative[index]
        if float(land_share[b]) <= open_threshold:
            current_open += segment
            longest_open = max(longest_open, current_open)
        else:
            current_open = 0.0
    open_share = float(np.mean([land_share[cell] <= open_threshold for cell in path]))

    # Named ports within one coarse routing cell or roughly 180 km become
    # plausible calls. Endpoints are always included as embarkation/arrival.
    port_calls = []
    for place in catalog.get("places") or []:
        coast_distance = place.get("coast_distance_km")
        near_coast = (coast_distance is not None
                      and float(coast_distance) <= 80.0)
        if not (place.get("port") or near_coast):
            continue
        row = int(np.clip(int(place["row"]) // factor, 0, grid.h - 1))
        col = int(int(place["col"]) // factor) % grid.w
        distances = np.asarray([
            float(grid.great_circle_km(grid.xyz[row, col], grid.xyz[cell]))
            for cell in path
        ])
        route_index = int(np.argmin(distances))
        if float(distances[route_index]) <= 180.0:
            port_calls.append({
                "id": place["id"], "name": place["name"],
                "distance_along_route_km": round(cumulative[route_index]),
                "distance_from_route_km": round(float(distances[route_index])),
            })
    for endpoint, position in ((catalog.get("_start"), 0.0),
                               (catalog.get("_end"), route_distance_km)):
        if endpoint and not any(row["id"] == endpoint["id"] for row in port_calls):
            port_calls.append({"id": endpoint["id"], "name": endpoint["name"],
                               "distance_along_route_km": round(position),
                               "distance_from_route_km": 0})
    port_calls.sort(key=lambda row: (row["distance_along_route_km"], row["name"]))
    deduped = []
    for row in port_calls:
        if not deduped or row["id"] != deduped[-1]["id"]:
            deduped.append(row)
    intervals = [b["distance_along_route_km"] - a["distance_along_route_km"]
                 for a, b in zip(deduped, deduped[1:])]
    longest_interval = max(intervals, default=route_distance_km)

    winds = np.asarray([math.hypot(float(wind_u[cell]), float(wind_v[cell]))
                        for cell in path])
    cold_share = float(np.mean([temperature[cell] < -2.0 for cell in path]))
    uncanny_share = float(np.mean([fantasy[cell] > .28 for cell in path]))
    hazards = []
    if cold_share >= .02:
        hazards.append({"label": "sea ice and freezing spray", "share": round(cold_share, 3)})
    if winds.size and float(np.percentile(winds, 85)) >= 12.0:
        hazards.append({"label": "strong prevailing-wind exposure",
                        "share": round(float(np.mean(winds >= 12.0)), 3)})
    if uncanny_share >= .02:
        hazards.append({"label": "supernatural waters", "share": round(uncanny_share, 3)})
    if open_share >= .55:
        hazards.append({"label": "long open-ocean exposure", "share": round(open_share, 3)})

    displacement_t = max(35.0, party_size * 3.5)
    cargo_t = displacement_t * .42
    potable_l = max(party_size * 4.0 * 30.0, party_size * 120.0)
    return {
        "open_water_distance_km": round(route_distance_km * open_share),
        "open_water_share": round(open_share, 3),
        "longest_open_water_leg_km": round(longest_open),
        "longest_open_water_leg_days": round(longest_open / MODES["ship"]["speed_km_day"], 1),
        "longest_port_interval_km": round(longest_interval),
        "longest_port_interval_days": round(longest_interval / MODES["ship"]["speed_km_day"], 1),
        "port_calls": deduped[:20],
        "estimated_displacement_tonnes": round(displacement_t),
        "estimated_cargo_capacity_tonnes": round(cargo_t, 1),
        "potable_water_capacity_l": round(potable_l),
        "food_kg": round(travel_days * party_size * .72),
        "daily_water_l": round(party_size * 4.0, 1),
        "hazards": hazards,
        "note": "Capacity assumes a modest sailing vessel and is an authoring estimate; weather, hull, crew and cargo choices remain yours.",
    }


def _supply_plan(path: List[Tuple[int, int]], grid: Grid, mode: str,
                 party_size: int, travel_days: float, biome: np.ndarray,
                 runoff: np.ndarray, vocabulary: str = "terran", *, railways=None
                 ) -> Dict[str, Any]:
    # "Which biomes are deserts" is a question about the ground, not about
    # this planet's particular vocabulary.
    from .biome_traits import get_vocabulary
    parched = get_vocabulary(vocabulary or "terran").mask(biome, "parched")
    land_runoff = runoff[np.isfinite(runoff)]
    dry_threshold = float(np.nanpercentile(land_runoff, 28)) if land_runoff.size else 0.0
    longest_km = current_km = longest_days = current_days = 0.0
    speed = float(MODES[mode]["speed_km_day"])
    def pace(cell):
        return (float(MODES[RAIL_WALK]['speed_km_day'])
                if mode == 'rail' and (railways is None or not railways[cell]) else speed)
    for a, b in zip(path, path[1:]):
        segment = float(grid.great_circle_km(grid.xyz[a], grid.xyz[b]))
        dry = bool(parched[b]) or float(runoff[b]) <= dry_threshold
        current_km = current_km + segment if dry else 0.0
        segment_days = segment * .5 * (1 / pace(a) + 1 / pace(b))
        current_days = current_days + segment_days if dry else 0.0
        longest_km = max(longest_km, current_km)
        longest_days = max(longest_days, current_days)
    dry_days = longest_days
    water_l_day = 4.5 if mode != "ship" else 3.5
    reserve_days = min(7.0, max(2.0, dry_days * 1.2))
    food_kg_day = _land(mode)["food"] if mode in LAND_COSTS else .72
    per_person = _land(mode)["animals"] if mode in LAND_COSTS else 0.0
    animals = math.ceil(party_size * per_person) if per_person else 0
    return {
        "party_size": party_size,
        "food_kg": round(travel_days * party_size * food_kg_day),
        "water_l_per_day": round(party_size * water_l_day, 1),
        "recommended_water_reserve_l": round(party_size * water_l_day * reserve_days),
        "water_required_for_dry_stretch_l": round(party_size * water_l_day * dry_days),
        "longest_dry_stretch_km": round(longest_km),
        "longest_dry_stretch_days": round(dry_days, 1),
        "pack_animals": int(animals),
        "fodder_kg_per_day": round(animals * 5.5, 1),
        "resupply_warning": (
            "This dry leg exceeds a practical seven-day reserve; plan caches, wells, guides or a different route."
            if dry_days > 7.0 else None),
        "note": "Food is a whole-route planning estimate; water is a reserve between likely resupply, not cargo for every day.",
    }


def _journal(path: List[Tuple[int, int]], grid: Grid, *, mode: str,
             days: float, biome: np.ndarray, elevation: np.ndarray,
             rivers: np.ndarray, realm: np.ndarray, roads: np.ndarray,
             runoff: np.ndarray, land: np.ndarray, places, factor: int,
             realm_name, vocabulary: str = "terran",
             max_entries: int = 40, road_code: Any = None,
             rail_code: Any = None) -> List[Dict[str, Any]]:
    """A day-by-day account of the route, written from the cells crossed.

    Each entry is what a traveller would have noticed that day: the ground
    underfoot, a climb or a descent, a river forded, a border crossed, a road
    taken, water running short, a settlement passed. It is derived from the
    same fields the route was solved on, so the log and the cost agree.
    """
    if len(path) < 2 or days <= 0:
        return []
    from .biome_traits import get_vocabulary
    terrain = get_vocabulary(vocabulary or "terran")
    parched = terrain.mask(biome, "parched")
    land_runoff = runoff[np.isfinite(runoff)]
    dry_threshold = float(np.nanpercentile(land_runoff, 28)) if land_runoff.size else 0.0
    total_days = max(1, int(math.ceil(days)))
    span = max(1, int(math.ceil(total_days / max_entries)))
    h, w = land.shape
    sea = ~np.asarray(land, bool)
    coastal = np.zeros_like(sea)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        coastal |= np.roll(np.roll(sea, dy, 0), dx, 1)
    coastal &= ~sea
    # Cells each day covers, by share of the path: the route is solved at a
    # uniform pace in effective distance, so equal slices are a fair proxy.
    cut = np.linspace(0, len(path) - 1, total_days + 1).round().astype(int)
    place_cells = []
    for place in places or []:
        row = int(np.clip(int(place.get("row", 0)) // factor, 0, h - 1))
        col = int(int(place.get("col", 0)) // factor) % w
        place_cells.append((place, grid.xyz[row, col]))
    entries = []
    previous_realm = int(realm[path[0]]) if realm[path[0]] >= 0 else None
    previous_elev = float(elevation[path[0]])
    for first_day in range(0, total_days, span):
        last_day = min(total_days, first_day + span)
        cells = path[cut[first_day]:cut[last_day] + 1]
        if not cells:
            continue
        notes = []
        biomes = np.asarray([int(biome[c]) for c in cells])
        counts = np.bincount(biomes, minlength=len(BIOME_NAMES))
        dominant = int(np.argmax(counts))
        ground = BIOME_NAMES[dominant] if 0 <= dominant < len(BIOME_NAMES) else "open country"
        elev = np.asarray([float(elevation[c]) for c in cells])
        climb = float(elev.max() - previous_elev)
        drop = float(previous_elev - elev.min())
        if mode == "ship":
            near_shore = float(np.mean([coastal[c] or land[c] for c in cells]))
            notes.append("coasting within sight of land" if near_shore > 0.35
                         else "open water, no land in sight")
        else:
            notes.append(f"through {ground.lower()}")
            if climb > 900.0:
                notes.append(f"a hard climb of {int(round(climb / 100.0) * 100)} m"
                             + (" over a high pass" if elev.max() > 2500.0 else ""))
            elif drop > 900.0:
                notes.append(f"a long descent of {int(round(drop / 100.0) * 100)} m")
            fords = sum(bool(rivers[b]) and not bool(rivers[a])
                        for a, b in zip(cells, cells[1:]))
            if fords == 1:
                notes.append("a river to ford")
            elif fords > 1:
                notes.append(f"{fords} rivers to ford")
            rail = (float(np.mean([rail_code[c] >= 0 for c in cells]))
                    if rail_code is not None else 0.0)
            road = float(np.mean([roads[c] for c in cells]))
            if rail > 0.6:
                notes.append("by rail")
            elif rail > 0.25:
                notes.append("part of the way by rail")
            elif road > 0.6:
                notes.append(_road_words(cells, road_code, "on"))
            elif road > 0.25:
                notes.append(_road_words(cells, road_code, "part"))
            dry = float(np.mean([bool(parched[c]) or float(runoff[c]) <= dry_threshold
                                 for c in cells]))
            if dry > 0.6:
                notes.append("water scarce, carry a reserve")
            if any(coastal[c] for c in cells) and dominant not in (0, 1):
                notes.append("along the coast")
        realm_now = [int(realm[c]) for c in cells if realm[c] >= 0]
        if realm_now and realm_now[-1] != previous_realm:
            notes.append(f"crossed into {realm_name(realm_now[-1])}")
            previous_realm = realm_now[-1]
        passed = []
        for place, xyz in place_cells:
            distance = min(float(grid.great_circle_km(xyz, grid.xyz[c]))
                           for c in cells[::max(1, len(cells) // 12)])
            if distance <= 45.0:
                passed.append(place.get("name", "a settlement"))
        if passed:
            notes.append("passed " + ", ".join(passed[:2]))
        previous_elev = float(elev[-1])
        mid = cells[len(cells) // 2]
        # Degrees, like every other coordinate CartoVox hands out; this was
        # radians, which nothing read until the journey became a CSV.
        lat = round(float(grid.lat2d_deg[mid]), 4) if hasattr(grid, "lat2d_deg") else None
        lon = round(float(grid.lon2d_deg[mid]), 4) if hasattr(grid, "lon2d_deg") else None
        title = (f"Day {first_day + 1}" if last_day - first_day == 1
                 else f"Days {first_day + 1}–{last_day}")
        entries.append({
            "day": first_day + 1, "until": last_day, "title": title,
            "text": "; ".join(notes[:1]).capitalize()
                    + ("; " + "; ".join(notes[1:]) if len(notes) > 1 else "") + ".",
            "ground": ground, "lat": lat, "lon": lon,
            "distance_km": round(_route_distance(grid, cells), 1) if len(cells) > 1 else 0.0,
        })
    if entries:
        entries[-1]["text"] = entries[-1]["text"].rstrip(".") + "; journey's end."
    return entries
