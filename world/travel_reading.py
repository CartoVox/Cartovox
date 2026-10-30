"""Story-facing travel geometry, weather, supplies and route journal."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .biomes import BIOME_NAMES
from .route_kinds import ROAD_KIND_PRIORITY
from .sphere import Grid
from .ui_text import Joined, Text, messages
from world.travel_ground import _route_distance, _edge_distances, _cell_distance_weights
from world.travel_settings import LAND_COSTS, MODES, RAIL_WALK, _land


#: How the day's account names a road of a kind that is not a rank.
ROAD_KIND_WORDS = {"royal": "the royal road", "cart": "a cart road", "pass": "the pass road",
                   "causeway": "a causeway", "footpath": "a footpath", "old": "an old road"}


def _road_words(cells, road_code, how: str) -> Text:
    """"on a made road", or the kind the day's road mostly is."""
    kind = None
    if road_code is not None:
        codes = [int(road_code[c]) for c in cells if road_code[c] >= 0]
        if codes:
            kind = ROAD_KIND_PRIORITY[max(set(codes), key=codes.count)]
    words = ROAD_KIND_WORDS.get(kind)
    # One message per road kind, so each language words the road's case.
    if how == "on":
        return Text(f"on {words}") if words else Text("on a made road")
    return Text(f"part of the way on {words}") if words else Text("part of the way by road")


def _display_coordinates(grid: Grid, path: List[Tuple[int, int]],
                         limit: int = 260) -> list[list[float]]:
    # Dropping every Nth cell can cut a bend across a lake or a peninsula.
    # The displayed/exported line retains the exact native path.
    return [[float(grid.lon2d_deg[cell]), float(grid.lat2d_deg[cell])]
            for cell in path]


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


def _flow_reading(path, east, north, width, grid=None):
    """Bearings and distance weights shared by current/wind descriptions."""
    bearing_grid = grid
    if grid is not None and not hasattr(grid, "bearing"):
        from .travel_geometry import TravelGrid
        bearing_grid = TravelGrid(grid.w, grid.h, grid.radius_km)
    alignments, magnitudes, weights = [], [], []
    for a, b in zip(path, path[1:]):
        u, v = float(east[a]), float(north[a])
        if not math.isfinite(u) or not math.isfinite(v):
            raise ValueError("Saved current and wind directions must be finite")
        magnitude = math.hypot(u, v)
        if grid is not None:
            dx, dy = bearing_grid.bearing(a, b)
            weight = float(grid.great_circle_km(grid.xyz[a], grid.xyz[b]))
        else:
            dx = ((b[1] - a[1] + width // 2) % width) - width // 2
            dy = a[0] - b[0]
            norm = math.hypot(dx, dy) or 1.
            dx, dy, weight = dx / norm, dy / norm, 1.
        alignments.append((u * dx + v * dy) / magnitude if magnitude > 1e-9 else 0.)
        magnitudes.append(magnitude)
        weights.append(weight)
    return np.asarray(alignments), np.asarray(magnitudes), np.asarray(weights)


def _exposure_runs(exposed, edge_km, edge_days):
    """Total distance and longest continuous distance/time in a cell condition.

    Each endpoint owns half an edge, matching the route's distance-weighted
    shares. This retains exposure at the first cell and makes reversing a
    still-water/constant-speed journey leave its exposure unchanged.
    """
    total = longest_km = longest_days = current_km = current_days = 0.
    for index, (km, days) in enumerate(zip(edge_km, edge_days)):
        for endpoint in (index, index + 1):
            if exposed[endpoint]:
                total += km / 2
                current_km += km / 2
                current_days += days / 2
                longest_km = max(longest_km, current_km)
                longest_days = max(longest_days, current_days)
            else:
                current_km = current_days = 0.
    return total, longest_km, longest_days


def _current_advantage(path: List[Tuple[int, int]], current_u: np.ndarray,
                       current_v: np.ndarray, mode: str, width: int, *,
                       grid=None, cell_cost=None) -> Dict[str, Any] | None:
    if mode != "ship" or len(path) < 2:
        return None
    alignment, magnitude, weights = _flow_reading(path, current_u, current_v, width, grid)
    total = float(weights.sum()) or 1.
    mean = float(np.dot(alignment, weights) / total)
    time_weights = weights.copy()
    if cell_cost is not None:
        time_weights *= [.5 * (cell_cost[a] + cell_cost[b]) for a, b in zip(path, path[1:])]
    assisted = float(np.dot(time_weights, 1. - .23 * np.clip(alignment, -1., 1.)))
    speed_effect = (float(time_weights.sum()) / assisted - 1.) * 100 if assisted else 0.
    return {
        "mean_alignment": round(mean, 3),
        "estimated_speed_effect_pct": round(speed_effect, 1),
        "applied_to_time": True,
        "helping_share": round(float(weights[alignment > .2].sum()) / total, 3),
        "opposing_share": round(float(weights[alignment < -.2].sum()) / total, 3),
        "mean_current_strength": round(float(np.dot(magnitude, weights) / total), 3),
        "interpretation": ("currents reduce the estimated sailing time" if speed_effect > 1. else
                           "currents increase the estimated sailing time" if speed_effect < -1. else
                           "currents are mixed along this passage"),
    }


def _wind_advantage(path: List[Tuple[int, int]], wind_u: np.ndarray,
                    wind_v: np.ndarray, mode: str, width: int, *, grid=None) -> Dict[str, Any] | None:
    """Wind context is not an elapsed-time effect in this movement model."""
    if mode != "ship" or len(path) < 2:
        return None
    alignment, speeds, weights = _flow_reading(path, wind_u, wind_v, width, grid)
    total = float(weights.sum()) or 1.
    mean = float(np.dot(alignment, weights) / total)
    return {
        "mean_alignment": round(mean, 3), "estimated_speed_effect_pct": None,
        "applied_to_time": False,
        "helping_share": round(float(weights[alignment > .2].sum()) / total, 3),
        "opposing_share": round(float(weights[alignment < -.2].sum()) / total, 3),
        "mean_wind_speed": round(float(np.dot(speeds, weights) / total), 2),
        "interpretation": ("prevailing winds generally assist this passage" if mean > .12 else
                           "prevailing winds generally oppose this passage" if mean < -.12 else
                           "prevailing winds are mixed or mostly cross-route"),
        "note": "Wind direction is context only; it is not included in the sailing-time estimate.",
    }


def _nautical_plan(path: List[Tuple[int, int]], grid: Grid,
                   land_share: np.ndarray, temperature: np.ndarray,
                   fantasy: np.ndarray, wind_u: np.ndarray, wind_v: np.ndarray,
                   catalog: Mapping[str, Any], factor: int, party_size: int,
                   travel_days: float, route_distance_km: float, *, edge_days=None) -> Dict[str, Any]:
    """Produce sea-specific logistics and exposure metrics for story planning."""
    cumulative = [0.0]
    for a, b in zip(path, path[1:]):
        cumulative.append(cumulative[-1] + float(
            grid.great_circle_km(grid.xyz[a], grid.xyz[b])))

    edge_km = _edge_distances(grid, path)
    edge_days = (edge_km / MODES["ship"]["speed_km_day"] if edge_days is None else np.asarray(edge_days))
    cumulative_days = np.concatenate(([0.], np.cumsum(edge_days)))
    weights = _cell_distance_weights(grid, path)
    open_threshold = .02
    open_km, longest_open, longest_open_days = _exposure_runs(
        [land_share[cell] <= open_threshold for cell in path], edge_km, edge_days)
    open_share = open_km / (float(weights.sum()) or 1.)

    # Nearby names are suggestions, not proof of a reachable detour or supplies.
    # Endpoints are always included at embarkation/arrival, not at their nearest
    # point halfway along a looping route.
    port_calls = []
    endpoint_ids = {place["id"] for place in (catalog.get("_start"), catalog.get("_end")) if place}
    for place in catalog.get("places") or []:
        if place["id"] in endpoint_ids:
            continue
        near_coast = "ship" in place.get("modes", [])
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
                "days_along_route": float(cumulative_days[route_index]),
                "distance_from_route_km": round(float(distances[route_index])),
            })
    for endpoint, position in ((catalog.get("_start"), 0.0),
                               (catalog.get("_end"), route_distance_km)):
        if endpoint and not any(row["id"] == endpoint["id"] for row in port_calls):
            port_calls.append({"id": endpoint["id"], "name": endpoint["name"],
                               "distance_along_route_km": round(position),
                               "days_along_route": 0. if position == 0 else float(cumulative_days[-1]),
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
    def share(values):
        return float(np.dot(values, weights) / (float(weights.sum()) or 1.))
    cold_share = share([temperature[cell] < -2.0 for cell in path])
    uncanny_share = share([fantasy[cell] > .28 for cell in path])
    hazards = []
    if cold_share >= .02:
        hazards.append({"label": "sea ice and freezing spray", "share": round(cold_share, 3)})
    if winds.size and share(winds >= 12.) >= .15:
        hazards.append({"label": "strong prevailing-wind exposure",
                        "share": round(share(winds >= 12.0), 3)})
    if uncanny_share >= .02:
        hazards.append({"label": "supernatural waters", "share": round(uncanny_share, 3)})
    if open_share >= .55:
        hazards.append({"label": "long open-ocean exposure", "share": round(open_share, 3)})

    displacement_t = max(35.0, party_size * 3.5)
    cargo_t = displacement_t * .42
    potable_l = max(party_size * 4.0 * 30.0, party_size * 120.0)
    return {
        "open_water_distance_km": round(open_km),
        "open_water_share": round(open_share, 3),
        "longest_open_water_leg_km": round(longest_open),
        "longest_open_water_leg_days": round(longest_open_days, 1),
        "longest_port_interval_km": round(longest_interval),
        "longest_port_interval_days": round(max((b["days_along_route"] - a["days_along_route"] for a, b in zip(deduped, deduped[1:])), default=travel_days), 1),
        "port_calls": deduped[:20],
        "estimated_displacement_tonnes": round(displacement_t),
        "estimated_cargo_capacity_tonnes": round(cargo_t, 1),
        "potable_water_capacity_l": round(potable_l),
        "food_kg": round(travel_days * party_size * .72),
        "daily_water_l": round(party_size * 4.0, 1),
        "hazards": hazards,
        "note": "Capacity assumes a modest sailing vessel and is an authoring estimate; weather, hull, crew and cargo choices remain yours.",
    }


def _dry_runoff_threshold(runoff: np.ndarray, land: Optional[np.ndarray]) -> float:
    """Runoff below which a stretch counts as dry: the 28th percentile of the
    land. Over the whole grid the sea's zero runoff made it 0 mm, so nothing
    was ever dry."""
    runoff = np.asarray(runoff, dtype=float)
    keep = np.isfinite(runoff)
    if land is not None:
        keep &= np.asarray(land, dtype=bool)
    values = runoff[keep]
    return float(np.nanpercentile(values, 28)) if values.size else 0.0


def _supply_plan(path: List[Tuple[int, int]], grid: Grid, mode: str,
                 party_size: int, travel_days: float, biome: np.ndarray,
                 runoff: np.ndarray, vocabulary: str = "terran", *, railways=None, edge_days=None,
                 land=None) -> Dict[str, Any]:
    # "Which biomes are deserts" is a question about the ground, not about
    # this planet's particular vocabulary.
    from .biome_traits import get_vocabulary
    parched = get_vocabulary(vocabulary or "terran").mask(biome, "parched")
    dry_threshold = _dry_runoff_threshold(runoff, land)
    speed = float(MODES[mode]["speed_km_day"])
    def pace(cell):
        return (float(MODES[RAIL_WALK]['speed_km_day'])
                if mode == 'rail' and (railways is None or not railways[cell]) else speed)
    edge_km = _edge_distances(grid, path)
    if edge_days is None:
        edge_days = [km * .5 * (1 / pace(a) + 1 / pace(b))
                     for km, a, b in zip(edge_km, path, path[1:])]
    _, longest_km, dry_days = _exposure_runs(
        [bool(parched[cell]) or float(runoff[cell]) <= dry_threshold for cell in path],
        edge_km, edge_days)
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
             rail_code: Any = None, edge_days=None, coastal_zone=None) -> List[Dict[str, Any]]:
    """A day-by-day account of the route, written from the cells crossed.

    Each entry is what a traveller would have noticed that day: the ground
    underfoot, a climb or a descent, a river forded, a border crossed, a road
    taken, water running short, a settlement passed. It is derived from the
    same fields the route was solved on, so the log and the cost agree.

    Its title and sentence are ``Text`` (world/ui_text.py), so the panel
    says them in the reader's language; the English is the saved text.
    """
    if len(path) < 2 or days <= 0:
        return []
    from .biome_traits import get_vocabulary
    terrain = get_vocabulary(vocabulary or "terran")
    parched = terrain.mask(biome, "parched")
    dry_threshold = _dry_runoff_threshold(runoff, land)
    total_days = max(1, int(math.ceil(days)))
    span = max(1, int(math.ceil(total_days / max_entries)))
    h, w = land.shape
    sea = ~np.asarray(land, bool)
    coastal = np.zeros_like(sea)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nearby = np.roll(sea, (dy, dx), axis=(0, 1))
        if dy > 0: nearby[:dy] = False
        if dy < 0: nearby[dy:] = False
        coastal |= nearby
    coastal &= ~sea
    edge_km = _edge_distances(grid, path)
    if edge_days is None:
        edge_days = edge_km * days / max(float(edge_km.sum()), 1e-12)
    edge_days = np.asarray(edge_days, dtype=float)
    cumulative = np.concatenate(([0.], np.cumsum(edge_days)))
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
        begin, end = min(first_day, days), min(last_day, days)
        first_edge = min(len(path) - 2, max(0, int(np.searchsorted(cumulative, begin, side="right")) - 1))
        last_edge = min(len(path) - 2, max(first_edge, int(np.searchsorted(cumulative, end, side="left")) - 1))
        cells = path[first_edge:last_edge + 2]
        overlap = np.maximum(0., np.minimum(cumulative[1:], end) - np.maximum(cumulative[:-1], begin))
        distance = float(np.dot(edge_km, np.divide(overlap, edge_days, out=np.zeros_like(overlap), where=edge_days > 0)))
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
            near_shore = float(np.mean([coastal_zone[c] if coastal_zone is not None else coastal[c] or land[c] for c in cells]))
            # The day's first note opens its sentence, so it is the capitalised message.
            notes.append(Text("Coastal waters") if near_shore > 0.35 else Text("Open water"))
        else:
            # One message per ground ("Through boreal forest"), so each
            # language words its own preposition and case.
            notes.append(Text("Through " + ground.lower()))
            if climb > 900.0:
                height = int(round(climb / 100.0) * 100)
                notes.append(Text("a hard climb of {height} m over a high pass", height=height)
                             if elev.max() > 2500.0 else Text("a hard climb of {height} m", height=height))
            elif drop > 900.0:
                notes.append(Text("a long descent of {height} m", height=int(round(drop / 100.0) * 100)))
            fords = sum(bool(rivers[b]) and not bool(rivers[a])
                        for a, b in zip(cells, cells[1:]))
            if fords == 1:
                notes.append(Text("a river to ford"))
            elif fords > 1:
                notes.append(Text("{count} rivers to ford", count=fords))
            rail = (float(np.mean([rail_code[c] >= 0 for c in cells]))
                    if rail_code is not None else 0.0)
            road = float(np.mean([roads[c] for c in cells]))
            if rail > 0.6:
                notes.append(Text("by rail"))
            elif rail > 0.25:
                notes.append(Text("part of the way by rail"))
            elif road > 0.6:
                notes.append(_road_words(cells, road_code, "on"))
            elif road > 0.25:
                notes.append(_road_words(cells, road_code, "part"))
            dry = float(np.mean([bool(parched[c]) or float(runoff[c]) <= dry_threshold
                                 for c in cells]))
            if dry > 0.6:
                notes.append(Text("water scarce, carry a reserve"))
            if any(coastal[c] for c in cells) and dominant not in (0, 1):
                notes.append(Text("along the coast"))
        realm_now = [int(realm[c]) for c in cells if realm[c] >= 0]
        if realm_now and realm_now[-1] != previous_realm:
            notes.append(Text("crossed into {realm}", realm=realm_name(realm_now[-1])))
            previous_realm = realm_now[-1]
        passed = []
        for place, xyz in place_cells:
            place_distance = min(float(grid.great_circle_km(xyz, grid.xyz[c]))
                           for c in cells[::max(1, len(cells) // 12)])
            if place_distance <= 45.0:
                passed.append(place.get("name") if "name" in place else Text("a settlement"))
        if passed:
            notes.append(Text("passed {places}", places=Joined(passed[:2], ", ")))
        previous_elev = float(elev[-1])
        mid = cells[len(cells) // 2]
        # Degrees, like every other coordinate CartoVox hands out; this was
        # radians, which nothing read until the journey became a CSV.
        lat = round(float(grid.lat2d_deg[mid]), 4) if hasattr(grid, "lat2d_deg") else None
        lon = round(float(grid.lon2d_deg[mid]), 4) if hasattr(grid, "lon2d_deg") else None
        title = (Text("Day {day}", day=first_day + 1) if last_day - first_day == 1
                 else Text("Days {first}–{last}", first=first_day + 1, last=last_day))
        entries.append({
            "day": first_day + 1, "until": last_day, "title": title, "text": notes,
            "ground": ground, "lat": lat, "lon": lon,
            "distance_km": round(distance, 1),
        })
    if entries:
        entries[-1]["text"].append(Text("journey's end"))
    for entry in entries:
        # "Through tundra; a river to ford; passed Arn." -- the notes in turn.
        entry["text"] = Joined([Joined(entry["text"], "; "), "."], "")
        entry["i18n"] = messages(entry, ("title", "text"))
    return entries
