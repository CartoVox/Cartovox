"""Story-facing travel geometry, weather, supplies and route journal."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .biomes import BIOMES, BIOME_NAMES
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
    for b, km in zip(path[1:], _edge_distances(grid, path)):
        cumulative.append(cumulative[-1] + float(km))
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
    drawn = getattr(path, "bearings", None)
    for index, (a, b) in enumerate(zip(path, path[1:])):
        u, v = float(east[a]), float(north[a])
        if not math.isfinite(u) or not math.isfinite(v):
            raise ValueError("Saved current and wind directions must be finite")
        magnitude = math.hypot(u, v)
        if drawn is not None:
            (dx, dy), weight = drawn[index], float(path.edge_km[index])
        elif grid is not None:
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
    edge_km = _edge_distances(grid, path)
    for km in edge_km:
        cumulative.append(cumulative[-1] + float(km))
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
    path_xyz = grid.xyz[tuple(np.array(path).T)]
    for place in catalog.get("places") or []:
        if place["id"] in endpoint_ids:
            continue
        near_coast = "ship" in place.get("modes", [])
        if not (place.get("port") or near_coast):
            continue
        row = int(np.clip(int(place["row"]) // factor, 0, grid.h - 1))
        col = int(int(place["col"]) // factor) % grid.w
        # Pair by pair the same distance as one call each.
        distances = np.asarray(grid.great_circle_km(grid.xyz[row, col], path_xyz), dtype=float)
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


#: A day's chance in a hundred of an encounter, by the kind of country
#: crossed (world/roll_table_templates.py family): a game master's rule of
#: thumb, not a simulated rate.
ENCOUNTER_BASE = {"water": 10, "open": 15, "dry": 20, "cold": 20, "woodland": 25, "wetland": 25}
#: The country's word on the day's encounter check.
COUNTRY_WORDS = {"water": Text("open water"), "open": Text("open country"), "dry": Text("dry country"),
                 "cold": Text("cold country"), "woodland": Text("woodland"), "wetland": Text("wetland")}
ENCOUNTER_LEAST, ENCOUNTER_MOST = 5, 60


def encounter_chance(country: str, *, road: float = 0.0, rail: float = 0.0,
                     town: bool = False, uncanny: float = 0.0) -> Tuple[int, Joined]:
    """A day's encounter chance in a hundred, and why, in plain words.

    Wild country is likelier than open fields; a made road halves it and a
    town nearby takes off more; uncanny ground adds to it. The result is
    rounded to fives, as a game master would say it."""
    chance = float(ENCOUNTER_BASE.get(country, ENCOUNTER_BASE["open"]))
    why: List[Any] = [COUNTRY_WORDS.get(country, COUNTRY_WORDS["open"])]
    if rail > 0.6:
        chance *= 0.4
        why.append(Text("by rail"))
    elif road > 0.6:
        chance *= 0.5
        why.append(Text("on the road"))
    elif road > 0.25:
        chance *= 0.75
        why.append(Text("partly on the road"))
    elif country != "water":
        why.append(Text("off the road"))
    if town:
        chance *= 0.6
        why.append(Text("near a town"))
    if uncanny > 0.25:
        chance += 10.0
        why.append(Text("uncanny ground"))
    chance = int(round(chance / 5.0) * 5)
    return max(ENCOUNTER_LEAST, min(ENCOUNTER_MOST, chance)), Joined(why, ", ")


def _journal(path: List[Tuple[int, int]], grid: Grid, *, mode: str,
             days: float, biome: np.ndarray, elevation: np.ndarray,
             rivers: np.ndarray, realm: np.ndarray, roads: np.ndarray,
             runoff: np.ndarray, land: np.ndarray, places, factor: int,
             realm_name, vocabulary: str = "terran",
             max_entries: int = 40, road_code: Any = None,
             rail_code: Any = None, edge_days=None, coastal_zone=None,
             fantasy: Any = None, afloat: Any = None, ashore: Any = None) -> List[Dict[str, Any]]:
    """A day-by-day account of the route, written from the cells crossed.

    Each entry is what a traveller would have noticed that day: the ground
    underfoot, a climb or a descent, a river forded, a border crossed, a road
    taken, water running short, a settlement passed. It is derived from the
    same fields the route was solved on, so the log and the cost agree.

    Each entry also carries the day's encounter chance in a hundred and
    why (:func:`encounter_chance`), which "Roll the road" rolls against
    (:func:`roll_road`).

    A drawn line (world/travel_drawn.py) may put to sea or go ashore where
    its mode cannot: ``afloat`` and ``ashore`` are the cells it does so in.

    Its title and sentence are ``Text`` (world/ui_text.py), so the panel
    says them in the reader's language; the English is the saved text.
    """
    from .roll_table_templates import family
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
        place_cells.append((place, (row, col)))
    # Every place against a day's sampled cells at once: the same distance,
    # pair by pair, as one call each made (a journal of forty days over a
    # world's towns was half a million calls).
    place_xyz = (grid.xyz[tuple(np.array([cell for _place, cell in place_cells]).T)][:, None, :]
                 if place_cells else None)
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
        road = rail = 0.0
        scarce = False
        biomes = np.asarray([int(biome[c]) for c in cells])
        counts = np.bincount(biomes, minlength=len(BIOME_NAMES))
        dominant = int(np.argmax(counts))
        ground = BIOME_NAMES[dominant] if 0 <= dominant < len(BIOME_NAMES) else "open country"
        elev = np.asarray([float(elevation[c]) for c in cells])
        climb = float(elev.max() - previous_elev)
        drop = float(previous_elev - elev.min())
        landed = ashore is not None and float(np.mean([ashore[c] for c in cells])) > 0.5
        if mode == "ship" and not landed:
            near_shore = float(np.mean([coastal_zone[c] if coastal_zone is not None else coastal[c] or land[c] for c in cells]))
            # The day's first note opens its sentence, so it is the capitalised message.
            notes.append(Text("Coastal waters") if near_shore > 0.35 else Text("Open water"))
        else:
            # One message per ground ("Through boreal forest"), so each
            # language words its own preposition and case.
            notes.append(Text("Through " + ground.lower()))
            boated = float(np.mean([afloat[c] for c in cells])) if afloat is not None else 0.0
            if landed:
                notes.append(Text("on foot"))
            elif boated > 0.25:
                notes.append(Text("by boat") if boated > 0.6 else Text("part of the way by boat"))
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
                scarce = True
                notes.append(Text("water scarce, carry a reserve"))
            if any(coastal[c] for c in cells) and dominant not in (0, 1):
                notes.append(Text("along the coast"))
        realm_now = [int(realm[c]) for c in cells if realm[c] >= 0]
        if realm_now and realm_now[-1] != previous_realm:
            notes.append(Text("crossed into {realm}", realm=realm_name(realm_now[-1])))
            previous_realm = realm_now[-1]
        passed = []
        if place_cells:
            sampled = grid.xyz[tuple(np.array(cells[::max(1, len(cells) // 12)]).T)][None, :, :]
            nearest = grid.great_circle_km(place_xyz, sampled).min(axis=1)
            for (place, _cell), place_distance in zip(place_cells, nearest):
                if float(place_distance) <= 45.0:
                    passed.append(place.get("name") if "name" in place else Text("a settlement"))
        if passed:
            notes.append(Text("passed {places}", places=Joined(passed[:2], ", ")))
        country = "water" if mode == "ship" and not landed else family(BIOMES[dominant][0] if 0 <= dominant < len(BIOMES) else "")
        uncanny = (float(np.mean([float(fantasy[c]) > 0.28 for c in cells])) if fantasy is not None else 0.0)
        chance, why = encounter_chance(country, road=road, rail=rail, town=bool(passed), uncanny=uncanny)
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
            "encounter_chance": chance, "encounter_why": why,
            # For the party's rations and water: a town passed to restock
            # at, and ground with little water to be found.
            "settlement": bool(passed), "water_scarce": scarce,
        })
    if entries:
        entries[-1]["text"].append(Text("journey's end"))
    for entry in entries:
        # "Through tundra; a river to ford; passed Arn." -- the notes in turn.
        entry["text"] = Joined([Joined(entry["text"], "; "), "."], "")
        entry["i18n"] = messages(entry, ("title", "text", "encounter_why"))
    return entries


# ---------------------------------------------------------------------------
# Rolling the road
# ---------------------------------------------------------------------------

#: Journal entries a rolled road reads at most (an itinerary joins its
#: legs'), and the days they may cover between them.
MAX_ROAD_DAYS = 400
MAX_ROAD_CHECKS = 3000
#: Weather readings a rolled road takes from the client's journey weather.
MAX_ROAD_WEATHER = 400
ROAD_NOTICE = Text("Story suggestions rolled for the table, not simulated events. "
                   "Make an Encounters roll table to roll your own.")


def _road_number(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return min(high, max(low, number)) if math.isfinite(number) else default


def road_seed(world_dir: str, journey: str = "") -> int:
    """The road's seed when none is given: the same for the same world and
    the same journey (its endpoints and how it goes)."""
    import os
    import zlib
    from .manifest import read_json
    world_seed = (read_json(os.path.join(world_dir, "world_config.json"), {}) or {}).get("seed") or 0
    return zlib.crc32(f"{world_seed}:{journey}".encode("utf-8")) & 0x7FFFFFFF


def _road_weather(rows: Any) -> List[Dict[str, Any]]:
    """The journey's weather readings, as the client read them, by travel day."""
    out = []
    for row in (rows if isinstance(rows, list) else [])[:MAX_ROAD_WEATHER]:
        if not isinstance(row, Mapping):
            continue
        out.append({"day": _road_number(row.get("day"), 0, 1e5, 0.0),
                    "date": str(row.get("date") or "")[:80],
                    "temperature_c": round(_road_number(row.get("temperature_c"), -150, 150, 0.0)),
                    "wind_ms": round(_road_number(row.get("wind_ms"), 0, 200, 0.0)),
                    "rain": _road_number(row.get("rain"), 0, 1, 0.0),
                    "storm": bool(row.get("storm")), "ice": bool(row.get("ice"))})
    return sorted(out, key=lambda row: row["day"])


def _day_weather(weather: List[Dict[str, Any]], middle: float) -> Optional[Dict[str, Any]]:
    if not weather:
        return None
    row = min(weather, key=lambda item: abs(item["day"] - middle))
    sky = (Text("a storm within reach") if row["storm"] else Text("sea ice") if row["ice"]
           else Text("rain") if row["rain"] >= 0.45 else Text("fair"))
    return {"date": row["date"],
            "line": Text("{sky}, {temperature} °C, wind {wind} m/s", sky=sky,
                         temperature=row["temperature_c"], wind=row["wind_ms"])}


class _Suggestions:
    """Encounters for a spot when the world has no table of its own: the
    bestiary's creatures whose range reaches it, then the ground's prompts
    (world/roll_table_templates.py), read once per cell."""

    def __init__(self, world_dir: str):
        self.world_dir = world_dir
        self.cells: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
        self.biome = None
        self.creatures = None

    def rows(self, lat: float, lon: float) -> List[Dict[str, Any]]:
        import os
        from .roll_table_templates import prompts
        if self.biome is None:
            with np.load(os.path.join(self.world_dir, "world_data.npz"), allow_pickle=False) as data:
                self.biome = np.array(data["biome_id"])
        h, w = self.biome.shape
        row = min(h - 1, max(0, int((90 - lat) / 180 * h)))
        col = int((lon + 180) % 360 / 360 * w) % w
        if (row, col) in self.cells:
            return self.cells[(row, col)]
        index = int(self.biome[row, col])
        key, name = (BIOMES[index][0], BIOMES[index][1]) if 0 <= index < len(BIOMES) else ("grassland", "Open country")
        # The last two prompts are a quiet stretch and the author's own
        # complication: not an encounter that was rolled for.
        found = prompts("encounters", {"biomes": [{"id": key, "name": name, "share": 1.0}], "places": []})[:-2]
        if self.creatures is None:
            from .bestiary import read as bestiary
            self.creatures = bool(bestiary(self.world_dir)["creatures"])
        if self.creatures:
            from .bestiary import encounter_rows
            mask = np.zeros((h, w), dtype=bool)
            mask[max(0, row - 2):row + 3, [(col + step) % w for step in range(-2, 3)]] = True
            found = encounter_rows(self.world_dir, mask) + found
        self.cells[(row, col)] = found
        return found


def _encounter(world_dir: str, lat: float, lon: float, rng, suggestions: _Suggestions) -> Dict[str, Any]:
    from .roll_tables import draw, table_at
    table = table_at(world_dir, "encounters", lat, lon) or table_at(world_dir, "travel", lat, lon)
    if table is not None:
        drawn = draw(table, rng.randrange)
        return {"text": drawn["text"], "table": table["title"], "source": "table"}
    rows = suggestions.rows(lat, lon)
    pick = rng.randrange(sum(row["weight"] for row in rows)) + 1
    for row in rows:
        pick -= row["weight"]
        if pick <= 0:
            return {"text": row["text"], "table": "", "source": "suggested"}
    raise AssertionError("Unreachable weighted suggestion")


def roll_road(world_dir: str, journal: Any, *, seed: Any = None, journey: str = "",
              rerolls: Any = None, weather: Any = None) -> Dict[str, Any]:
    """An encounter check on every day of a journey's journal.

    Each day rolls a d100 against the day's encounter chance (the journal's
    ``encounter_chance``). A hit draws from the world's encounters table
    for where the party stands that day (world/roll_tables.py table_at,
    then a travel-events table), so the bestiary's creatures turn up where
    they live; a world with no table gets the ground's suggestions. The
    day's weather is the journey's own reading (``weather``: the Travel
    tab's timeline) nearest the middle of the day.

    Every roll is seeded by the world, the road's ``seed`` and the day, so
    the same journey rolls the same road; ``rerolls`` ({day: count}) rolls
    one day again without moving the others. Nothing is saved.
    """
    import random
    if not isinstance(journal, list) or not journal:
        raise ValueError(Text("Calculate a journey first; its journal is what the road is rolled on."))
    if len(journal) > MAX_ROAD_DAYS:
        raise ValueError(Text("A rolled road reads at most {count} journal days.", count=MAX_ROAD_DAYS))
    if seed in (None, ""):
        seed = road_seed(world_dir, str(journey))
    try:
        seed = int(seed)
    except (TypeError, ValueError):
        raise ValueError(Text("The road seed must be a whole number.")) from None
    if not 0 <= seed <= 0x7FFFFFFF:
        raise ValueError(Text("The road seed must be a whole number."))
    rerolls = rerolls if isinstance(rerolls, Mapping) else {}
    readings = _road_weather(weather)
    world_seed = road_seed(world_dir)
    suggestions = _Suggestions(world_dir)
    rolls = []
    checks = 0
    for entry in journal:
        if not isinstance(entry, Mapping):
            raise ValueError(Text("Calculate a journey first; its journal is what the road is rolled on."))
        day = int(_road_number(entry.get("day"), 1, 1e5, 1))
        until = int(_road_number(entry.get("until"), day, 1e5, day))
        chance = int(_road_number(entry.get("encounter_chance"), 0, 100, ENCOUNTER_BASE["open"]))
        again = int(_road_number(rerolls.get(str(day)), 0, 1e4, 0))
        lat, lon = entry.get("lat"), entry.get("lon")
        checks += until - day + 1
        if checks > MAX_ROAD_CHECKS:
            raise ValueError(Text("A rolled road reads at most {count} journal days.", count=MAX_ROAD_CHECKS))
        # A journal entry may cover several days: each day is checked.
        days = []
        for today in range(day, until + 1):
            rng = random.Random(f"{world_seed}:road:{seed}:{today}:{again}")
            roll = rng.randint(1, 100)
            met = None
            if roll <= chance and lat is not None and lon is not None:
                met = _encounter(world_dir, _road_number(lat, -90, 90, 0.0),
                                 _road_number(lon, -180, 180, 0.0), rng, suggestions)
            days.append({"day": today, "roll": roll, "hit": roll <= chance, "encounter": met})
        met = [row for row in days if row["hit"]]
        if len(days) == 1:
            verdict = (Text("Rolled {roll} against {chance}: an encounter.", roll=days[0]["roll"], chance=chance)
                       if met else Text("Rolled {roll} against {chance}: the road is quiet.",
                                        roll=days[0]["roll"], chance=chance))
        else:
            verdict = (Text("No encounter in {days} days.", days=len(days)) if not met
                       else Text("One encounter in {days} days.", days=len(days)) if len(met) == 1
                       else Text("{count} encounters in {days} days.", count=len(met), days=len(days)))
        # The party's rations and water on these days: a town on the way
        # (or a rest in one) to restock at, else little water to be found.
        if entry.get("rest") or entry.get("settlement"):
            supplies = Text("A town on the way: restock rations and water there.")
        elif entry.get("water_scarce"):
            supplies = Text("Little water to be found: the party drinks from its reserve.")
        else:
            supplies = None
        rolls.append({"day": day, "until": until, "chance": chance, "reroll": again,
                      "supplies": supplies, "restock": bool(entry.get("rest") or entry.get("settlement")),
                      "title": (Text("Day {day}", day=day) if until == day
                                else Text("Days {first}–{last}", first=day, last=until)),
                      "why": str(entry.get("encounter_why") or "")[:200], "verdict": verdict,
                      "checks": days, "weather": _day_weather(readings, (day - 1 + until) / 2.0)})
    return {"schema_version": 1, "seed": seed, "rolls": rolls,
            "encounters": sum(1 for row in rolls for check in row["checks"] if check["encounter"]),
            "notice": ROAD_NOTICE}


def road_markdown(rolled: Mapping[str, Any], start: str = "", end: str = "") -> str:
    """A rolled road as Markdown for the game master's notes."""
    title = f"The road from {start} to {end}" if start and end else "The rolled road"
    lines = [f"# {title}", "",
             f"*Rolled with road seed {rolled['seed']}. Each day an encounter comes on a d100 at or "
             "under the day's chance.*", ""]
    for row in rolled["rolls"]:
        why = f" ({row['why']})" if row.get("why") else ""
        lines += [f"## {row['title']}: chance {row['chance']} in 100{why}", ""]
        if row.get("weather"):
            when = f"{row['weather']['date']}: " if row["weather"]["date"] else ""
            lines.append(f"- Weather: {when}{row['weather']['line']}")
        lines.append(f"- {row['verdict']}")
        if row.get("supplies"):
            lines.append(f"- Supplies: {row['supplies']}")
        several = len(row["checks"]) > 1
        for check in row["checks"]:
            if not check["encounter"]:
                continue
            source = (f" *(from {check['encounter']['table']})*" if check["encounter"]["table"]
                      else " *(a suggestion for this ground)*")
            when = f"Day {check['day']}, rolled {check['roll']}: " if several else ""
            lines.append(f"- **Encounter:** {when}{check['encounter']['text']}{source}")
        lines.append("")
    lines += [f"_{rolled['notice']}_", ""]
    return "\n".join(lines)
