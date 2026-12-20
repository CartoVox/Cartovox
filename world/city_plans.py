"""
City plans: a drawn plan of every capital and seat, from the ground it sits on.

The atlas shows where a city is; this shows what it is. Each plan is a
parchment sheet of one settlement -- its walls, gates and streets, the
quarters inside them, the fields and roads outside, the water it was built
against -- drawn at its true size, two kilometres to a sheet, so its houses
are the size of houses and the town is the one the World map draws when
zoomed in (world/town_plans.py).

Regional terrain comes from the simulated fields. A shore appears only
within the measured extent of the plan; a river is the one the world's maps
draw, on the line they draw it, where it passes through the town.
Sub-cell placement is schematic, not surveyed geography. The street-level
detail below the cell is procedural and seeded from the world, so the same
world always draws the same city and a re-simulation that keeps the city keeps
its plan.

What a town is made of lives in :mod:`world.city_fabric`: streets first, then
the blocks between them, then lots, then one building per lot. This file
decides the town's *form* -- where it sits on its sheet, how big it is, what
shape its edge takes, whether it has a wall at all, and which of the four
street patterns its ground and its rule imply -- and hands that to the fabric
planner to fill in.

That division is the answer to a tester who could not tell one capital from
another and was right not to. Before it, every sheet was a disc of near enough
the same size at the exact centre of the paper, the street pattern was a label
rather than a layout, and house rectangles were scattered along street curves
with no test against the houses already there: measured over one world's seven
capitals, between 56% and 66% of all built area was drawn on top of another
building.
"""

from __future__ import annotations

import math
import os
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

import numpy as np
from PIL import Image, ImageDraw

from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_bbox as fallback_text_bbox
from .glyph_fallback import text_length as fallback_text_length

from . import city_fabric
from . import city_illustration
from .civilization import settlement_too_cold, settlement_too_dry
from .manifest import atomic_write_json, read_json
from .sheet_files import SHEET_SUFFIX, is_sheet, save_sheet, sheet_name
from .windows_safe import replace_if_changed
from .ui_text import Text

CITY_PLANS_DIR = "city_plans"
# 6: the river divides quarters and hillside streets follow the contours.
CITY_PLANS_SCHEMA_VERSION = 6
DEFAULT_WIDTH_PX = 1400
MAX_PLANS = 24
#: Kilometres on the ground to one unit of a plan's square, so a sheet is
#: two kilometres across. A plan's houses are houses: a capital's 1,200 to
#: 2,400 of them, five to twenty metres long, make a town of about a
#: kilometre, as Settlement Studio's are and as a market town of ten to
#: twenty thousand people was. At 14 km a unit, as the sheets used to be
#: drawn, every house was 50 to 150 m long and a capital was 6 to 9 km
#: across, up to twelve times Paris inside its walls of 1300
#: (docs/scientific-evidence/city-plan-scale-2026-10-24/README.md).
KM_PER_PLAN_UNIT = 2.0
#: A seat's rank against a capital's 1.0, and the people it is planned for
#: (world/settlement_context.py DESIGN_POPULATION's regional centre).
SEAT_RANK = 0.72
SEAT_POPULATION = 3000.0
#: The smaller places the World map sketches when zoomed in to them
#: (world/town_plans.py town_sketch): a rank that grows as the square root of
#: their people from a seat's, so a town's area follows its population,
#: within these bounds. Their blocks and houses keep a seat's size in metres:
#: a village is a few blocks of ordinary houses, not a capital shrunk.
SMALL_ROLE_RANKS = {"town": (0.24, 0.66), "village": (0.2, 0.36)}

PAPER = (233, 221, 192)
PAPER_DARK = (214, 199, 166)
INK = (58, 46, 34)
INK_SOFT = (96, 80, 60)
WATER = (146, 178, 190)
WATER_DEEP = (112, 148, 166)
FIELD = (206, 196, 150)
FIELD_LINE = (176, 160, 112)
FOREST = (118, 142, 92)
STREET = (226, 214, 184)
ROOF = (170, 118, 92)
ROOF_DARK = (132, 88, 66)
WALL = (92, 78, 60)
PLAZA = (222, 208, 172)
KEEP = (118, 104, 86)
TEMPLE = (156, 132, 110)
PAVING = (219, 205, 172)

# A roof by what is under it, and the ground by whose quarter it is. The
# tints are close together on purpose: a quarter should be legible without
# the plan turning into a political map of itself.
ROOF_BY_KIND = {
    "tile": ROOF,
    "slate": (150, 128, 110),
    "thatch": (186, 156, 106),
}
WARD_GROUND = {
    "market": (225, 212, 180),
    "townhouse": (219, 205, 172),
    "craft": (214, 200, 166),
    "docks": (212, 201, 177),
    "temple": (224, 213, 186),
    "gentry": (221, 210, 180),
    "toft": (215, 206, 166),
    "slum": (208, 192, 159),
}

# Street pattern by government: a chartered or administered city was laid
# out; a crown or a march grew around its square.
GRIDDED_GOVERNMENTS = (
    "empire", "provincial administration", "admiralty republic",
    "merchant league", "republic", "league", "administration",
)

# What the cartouche says a town's streets are. This has to name the plan the
# reader is holding: the sheet used to claim "laid out on a grid" over a town
# drawn with the same radial rows of houses as the crown city beside it, which
# is the sort of thing a reader notices once and then stops believing the
# cartouche at all.
STREET_DESCRIPTIONS = {
    "grid": "laid out on a grid, in insulae between straight streets",
    "rings": "grown in rings about the square, cut by radial ways",
    "banks": "two quarters facing each other across the river",
    "terraces": "level streets up the hillside, joined by stepped lanes",
    "strip": "a single street, with the town's plots either side of it",
    "organic": "grown without a plan: lanes that meet where they happened to",
}

DISTRICT_NAMES = {
    "old": "Old Town",
    "market": "Market Quarter",
    "harbour": "The Harbour",
    "temple": "Temple Quarter",
    "keep": "The Citadel",
    "artisan": "Artisans' Ward",
    "garden": "Garden Ward",
    "river": "Riverside",
    "gate": "Gate Ward",
}

#: A town too cold or too dry to raise a crop keeps its herds at its edge:
#: its outer ward is pens and yards rather than gardens, it has no garden
#: quarter, and no fields line its roads.
COLD_OUTER_WARD = "The Yards"


def _too_cold_to_farm(site: dict) -> bool:
    """A cold-margin town, or a harbour, upland or dry plain whose own
    ground is too cold to ripen a crop (civilization.settlement_too_cold):
    the verdict its kind was chosen on and its goods are read by."""
    return settlement_too_cold(site)


def _too_dry_to_farm(site: dict) -> bool:
    """A town whose seasons are too dry for a crop, with no river or lake
    within reach to water its fields (civilization.settlement_too_dry): the
    verdict its kind was chosen on and its goods are read by."""
    return settlement_too_dry(site)


# ---------------------------------------------------------------------------
# Sites: which settlements get a plan, and what the summary knows about them
# ---------------------------------------------------------------------------

def city_sites(names: Dict[str, Any], cradles: List[dict], secondary: List[dict],
               realms: List[dict], realm_grid: Optional[np.ndarray] = None,
               max_plans: int = MAX_PLANS, *, towns=()) -> List[dict]:
    """The settlements worth a plan: every capital first, then the seats."""
    city_names = (names or {}).get("cities") or {}
    realm_names = (names or {}).get("realms") or {}
    culture_names = (names or {}).get("cultures") or {}
    realm_by_index = {}
    for index, realm in enumerate(realms or [], 1):
        realm_by_index[index] = realm if isinstance(realm, dict) else {}
    from .nations import settlement_roles
    roles = settlement_roles(names or {})
    sites: List[dict] = []
    for index, site in enumerate(cradles or [], 1):
        if not isinstance(site, dict):
            continue
        key = f"C{index}"
        realm = realm_by_index.get(index, {})
        sites.append(_site_record(
            key, "seat" if roles.get(key) == "City" else "capital", site,
            name=city_names.get(key) or realm.get("capital") or f"City {index}",
            realm=realm.get("name") or realm_names.get(key),
            government=realm.get("government_type"),
            culture=realm.get("culture_name") or culture_names.get(key)))
    seats = []
    other_sites = [(f"s{index}", site) for index, site in enumerate(secondary or [], 1)]
    other_sites.extend((f"t{index}", site) for index, site in enumerate(towns, 1)
                       if f"t{index}" in roles)
    for key, site in other_sites:
        if not isinstance(site, dict):
            continue
        owner = None
        if realm_grid is not None:
            try:
                owner = int(realm_grid[int(site["row"]), int(site["col"])])
            except (KeyError, TypeError, ValueError, IndexError):
                owner = None
        realm = realm_by_index.get(owner + 1, {}) if owner is not None and owner >= 0 else {}
        realm_key = f"C{owner + 1}" if owner is not None and owner >= 0 else None
        name = city_names.get(key) or f"Seat {key[1:]}"
        # Most realms are seated in a regional centre, not a founding hearth:
        # the one its realm names as capital is planned and titled as one.
        capital = (roles[key] == "Capital" if key in roles else
                   bool(realm.get("capital")) and str(realm.get("capital")) == name)
        seats.append(_site_record(
            key, "capital" if capital else "seat", site,
            name=name,
            realm=realm.get("name") or (realm_names.get(realm_key) if realm_key else None),
            government=realm.get("government_type"),
            culture=realm.get("culture_name") or (culture_names.get(realm_key) if realm_key else None)))
    seats.sort(key=lambda row: (row["role"] != "capital", -float(row.get("suitability") or 0.0), row["key"]))
    sites.extend(seats)
    if roles:
        sites.sort(key=lambda site: site["role"] != "capital")
    return sites[:max(0, int(max_plans))]


def _site_record(key: str, role: str, site: dict, *, name: str, realm: Any,
                 government: Any, culture: Any) -> dict:
    return {
        "key": key,
        "role": role,
        "name": str(name),
        "row": int(site.get("row", 0)),
        "col": int(site.get("col", 0)),
        "lat": float(site.get("lat", 0.0) or 0.0),
        "lon": float(site.get("lon", 0.0) or 0.0),
        "port": bool(site.get("port")),
        "harbour": float(site.get("harbour") or 0.0),
        "kind": str(site.get("kind") or "settlement"),
        "biome": str(site.get("biome") or ""),
        "elevation_m": float(site.get("elevation_m") or 0.0),
        "temp_warmest_c": (float(site["temp_warmest_c"])
                           if site.get("temp_warmest_c") is not None else None),
        "too_cold_to_farm": (bool(site["too_cold_to_farm"])
                             if site.get("too_cold_to_farm") is not None else None),
        "too_dry_to_farm": (bool(site["too_dry_to_farm"])
                            if site.get("too_dry_to_farm") is not None else None),
        "suitability": float(site.get("suitability") or 0.0),
        "coast_distance_km": (float(site["coast_distance_km"])
                              if site.get("coast_distance_km") is not None else None),
        "realm": str(realm) if realm else None,
        "government": str(government) if government else None,
        "culture": str(culture) if culture else None,
    }


# ---------------------------------------------------------------------------
# Ground: what the cells around the city say
# ---------------------------------------------------------------------------

def _window(field: np.ndarray, row: int, col: int, reach: int) -> np.ndarray:
    """A (2*reach+1) square around a cell, wrapping in longitude."""
    h, w = field.shape[:2]
    rows = np.clip(np.arange(row - reach, row + reach + 1), 0, h - 1)
    cols = (np.arange(col - reach, col + reach + 1)) % w
    return field[np.ix_(rows, cols)]


def _direction_to(mask: np.ndarray) -> Optional[float]:
    """Bearing (radians, x east, y south) from the window centre to a mask."""
    if mask is None or not mask.any():
        return None
    reach = mask.shape[0] // 2
    ys, xs = np.nonzero(mask)
    dy = ys.astype(float) - reach
    dx = xs.astype(float) - reach
    dist = np.hypot(dx, dy)
    weight = 1.0 / np.maximum(dist, 0.5) ** 2
    vx = float((dx * weight).sum())
    vy = float((dy * weight).sum())
    if abs(vx) < 1e-9 and abs(vy) < 1e-9:
        return None
    return math.atan2(vy, vx)


# ---------------------------------------------------------------------------
# The world's river, where its maps draw it
# ---------------------------------------------------------------------------

#: A town stands on the world's river when the course its maps draw passes
#: this close to the site (km): the walls of the widest town, and a little.
RIVER_TOWN_KM = 0.75
#: How much of that course a plan is given either side of the site (km):
#: past the corners of its sheet, so the river crosses the whole sheet.
RIVER_WINDOW_KM = 4.0
#: The cells about a site within which a saved world's drawn reaches are
#: worked out again for its plan. A course swings no more than about a cell
#: and a half from the cells it was routed through (world/river_course.py
#: RIVER_SWING_CELLS and MEANDER_ROOM_CELLS).
RIVER_SEARCH_CELLS = 2


def _routed(reach: dict) -> bool:
    """Whether a reach has a course to draw: two different end cells, which
    is what world/upsample.py saved_river_reaches keeps of a saved graph."""
    start, end = reach.get("start"), reach.get("end")
    try:
        if isinstance(start, dict) and isinstance(end, dict):
            return ((int(start["column"]), int(start["row"]))
                    != (int(end["column"]), int(end["row"])))
        return int(start) != int(end)
    except (KeyError, TypeError, ValueError):
        return False


def drawn_reach_ids(reaches: List[dict], width: int) -> set:
    """The ids of the reaches a world's maps draw: the stream hierarchy the
    sheets and the World map's tiles apply (world/render.py), over every
    reach with a course, as the tiles hold them."""
    from .render import _visible_river_reaches
    routed = [reach for reach in reaches or [] if _routed(reach)]
    return {int(reach["id"]) for reach in _visible_river_reaches(routed, width)
            if reach.get("id") is not None}


def drawn_river_rows(reaches: List[dict], drawn: set) -> List[dict]:
    """Reaches with their drawn course (``geometry_xy``, sheet cell units),
    as a plan reads them."""
    rows = []
    for reach in reaches or []:
        geometry = reach.get("geometry_xy")
        if reach.get("id") is None or geometry is None or len(geometry) < 2:
            continue
        points = np.asarray(geometry, float)
        rows.append({
            "id": int(reach["id"]), "points": points, "drawn": int(reach["id"]) in drawn,
            "downstream": int(reach.get("downstream_reach", -1)),
            "upstream": [int(value) for value in reach.get("upstream_reaches") or []],
            "discharge": float(reach.get("mean_discharge_m3s") or 0.0),
            "box": (float(points[:, 0].min()), float(points[:, 0].max()),
                    float(points[:, 1].min()), float(points[:, 1].max())),
        })
    return rows


def _nearest_on_line(xy: np.ndarray) -> tuple:
    """(distance, segment) of the point of a polyline nearest the origin."""
    a, b = xy[:-1], xy[1:]
    ab = b - a
    t = np.clip(-(a * ab).sum(axis=1) / np.maximum((ab * ab).sum(axis=1), 1e-12), 0.0, 1.0)
    distance = np.hypot(*(a + ab * t[:, None]).T)
    index = int(np.argmin(distance))
    return float(distance[index]), index


def _drawn_river_near(site: dict, fields: Dict[str, Any], cell_ns_km: float,
                      cell_ew_km: float) -> Optional[dict]:
    """The world's drawn river nearest a site, in (east, south) km about it.

    The reach nearest the site, continued into the reach it flows on into
    and back up its largest feeder where the town stands at a confluence,
    so one river runs through the town rather than half of one; then cut
    to RIVER_WINDOW_KM about the site. None where no drawn river is near.
    """
    rows = fields.get("river_reaches") or []
    height, width = np.shape(fields["land"])[:2]
    # The site where the map has it, in the sheet's cell units (cell i
    # across [i, i + 1)), which is how a drawn course is measured.
    x0 = (float(site.get("lon") or 0.0) + 180.0) / 360.0 * width
    y0 = (90.0 - float(site.get("lat") or 0.0)) / 180.0 * height
    margin_x = RIVER_WINDOW_KM / max(cell_ew_km, 1e-6) + 1.0
    margin_y = RIVER_WINDOW_KM / max(cell_ns_km, 1e-6) + 1.0

    def local(points: np.ndarray) -> np.ndarray:
        dx = (points[:, 0] - x0 + width / 2.0) % width - width / 2.0
        return np.column_stack((dx * cell_ew_km, (points[:, 1] - y0) * cell_ns_km))

    by_id = {row["id"]: row for row in rows}
    best = None
    for row in rows:
        if not row["drawn"]:
            continue
        left, right, top, bottom = row["box"]
        if not top - margin_y <= y0 <= bottom + margin_y:
            continue
        middle, half = (left + right) / 2.0, (right - left) / 2.0
        if abs((x0 - middle + width / 2.0) % width - width / 2.0) > half + margin_x:
            continue
        xy = local(row["points"])
        distance, _segment = _nearest_on_line(xy)
        if best is None or distance < best[0]:
            best = (distance, row, xy)
    if best is None or best[0] > RIVER_WINDOW_KM:
        return None
    _distance, row, line = best
    downstream = by_id.get(row["downstream"])
    if downstream is not None and downstream["drawn"] and math.hypot(*line[-1]) <= RIVER_WINDOW_KM:
        line = np.vstack((line, local(downstream["points"])[1:]))
    feeders = [by_id[value] for value in row["upstream"] if value in by_id and by_id[value]["drawn"]]
    if feeders and math.hypot(*line[0]) <= RIVER_WINDOW_KM:
        main = max(feeders, key=lambda item: item["discharge"])
        line = np.vstack((local(main["points"])[:-1], line))
    # Every leg that comes within the window, and the legs between them.
    a, b = line[:-1], line[1:]
    ab = b - a
    t = np.clip(-(a * ab).sum(axis=1) / np.maximum((ab * ab).sum(axis=1), 1e-12), 0.0, 1.0)
    inside = np.nonzero(np.hypot(*(a + ab * t[:, None]).T) <= RIVER_WINDOW_KM)[0]
    line = line[int(inside[0]):int(inside[-1]) + 2]
    distance, segment = _nearest_on_line(line)
    dx, dy = line[segment + 1] - line[segment]
    return {
        "distance_km": round(distance, 4),
        # To the metre: a rebuild that moves the course by less keeps the plan.
        "course_km": [[round(float(x), 3), round(float(y), 3)] for x, y in line],
        "angle": math.atan2(float(dy), float(dx)),
    }


def terrain_context(site: dict, fields: Dict[str, np.ndarray]) -> dict:
    """Read the ground a city stands on from the saved fields around it."""
    row, col = int(site["row"]), int(site["col"])
    land = np.asarray(fields["land"], bool)
    reach = 2
    win_land = _window(land, row, col, reach)
    sea = ~win_land
    lake = fields.get("lake")
    win_lake = _window(np.asarray(lake, bool), row, col, reach) if lake is not None else np.zeros_like(win_land)
    coast = _direction_to(sea)
    lakeside = _direction_to(win_lake & win_land) if win_lake.any() else None
    # Window cells can be tens or hundreds of kilometres apart. Preserve
    # that scale instead of pulling every neighboring lake into the city.
    radius_km = float(fields.get("radius_km", 6371.0))
    cell_ns_km = math.pi * radius_km / land.shape[0]
    cell_ew_km = 2 * math.pi * radius_km / land.shape[1] * max(
        0.0, math.cos(math.radians(float(site.get("lat") or 0.0))))
    # A site on a refined child map's grid (world/regional_refinement_places.py)
    # is not a whole globe, so it says its own cell size.
    if site.get("cell_ns_km") and site.get("cell_ew_km"):
        cell_ns_km = float(site["cell_ns_km"])
        cell_ew_km = float(site["cell_ew_km"])
    lake_distance = None
    if lakeside is not None:
        ys, xs = np.nonzero(win_lake & win_land)
        distances = np.hypot((ys - reach) * cell_ns_km, (xs - reach) * cell_ew_km)
        nearest = int(np.argmin(distances))
        lake_distance = float(distances[nearest])
        lakeside = math.atan2((ys[nearest] - reach) * cell_ns_km,
                             (xs[nearest] - reach) * cell_ew_km)
    river = fields.get("is_river")
    river_here = False
    river_angle = None
    course = None
    if fields.get("river_reaches") is not None:
        # The river the World map draws, where it draws it: a plan seen over
        # that map at its true size has to carry the same river on the same
        # line, not one of its own beside it (world/town_plans.py).
        drawn = _drawn_river_near(site, fields, cell_ns_km, cell_ew_km)
        if drawn is not None:
            river_here = drawn["distance_km"] <= RIVER_TOWN_KM
            if river_here:
                course = drawn["course_km"]
                river_angle = drawn["angle"]
    elif river is not None:
        river_here = bool(np.asarray(river, bool)[row, col])
        if river_here:
            flow = fields.get("flow_angle")
            if flow is not None:
                angles = np.asarray([flow[row, col]], float)
                if len(angles):
                    # Mean of unit vectors, so 350° and 10° average to north.
                    river_angle = float(math.atan2(
                        float(np.sin(angles).mean()), float(np.cos(angles).mean())))
            if river_angle is None:
                river_angle = 0.0
    elev = np.asarray(fields["elevation"], float)
    win_elev = _window(elev, row, col, 1)
    # Offshore depth does not make a level harbour a hillside town.
    land_heights = np.where(_window(land, row, col, 1), win_elev, win_elev[1, 1])
    gy, gx = np.gradient(land_heights)
    uphill = None
    if abs(gx[1, 1]) + abs(gy[1, 1]) > 1e-6:
        uphill = math.atan2(float(gy[1, 1]), float(gx[1, 1]))
    relief = float(np.ptp(land_heights))
    canopy = fields.get("canopy")
    forest = float(np.clip(_window(np.asarray(canopy, float), row, col, reach).mean(), 0, 1)) \
        if canopy is not None else 0.0
    # An author's own biome is read as the biome it behaves like.
    from .custom_biomes import host_name
    biome = host_name(str(site.get("biome") or "")).lower()
    arid = any(word in biome for word in ("desert", "steppe", "scrub", "savanna", "salt", "short-grass prairie"))
    cold = any(word in biome for word in ("tundra", "ice", "boreal", "polar", "alpine"))
    # Ground with no trees to speak of: the polar classes and the bare
    # country above the tree line.
    treeless = any(word in biome for word in ("tundra", "ice", "polar", "alpine"))
    return {
        "coast": coast,
        "coast_distance_km": site.get("coast_distance_km"),
        "lakeside": lakeside,
        "lake_distance_km": lake_distance,
        "cell_ns_km": cell_ns_km,
        "river": river_here,
        "river_angle": river_angle,
        # (east, south) km about the site; None where the map draws no river
        # through the town, or for ground that has no drawn rivers to read.
        "river_course_km": course,
        "uphill": uphill,
        "relief_m": relief,
        "forest": forest,
        "arid": arid,
        "cold": cold,
        "treeless": treeless,
    }


# ---------------------------------------------------------------------------
# Plan: the city's geometry in a unit square, y down, centre near (0.5, 0.5)
# ---------------------------------------------------------------------------

def _seed_for(seed: int, key: str) -> int:
    return (int(seed) * 7919 + sum((i + 1) * ord(ch) for i, ch in enumerate(key))) % (2 ** 31)


def _wobble_polygon(rng: np.random.Generator, cx: float, cy: float, radius: float,
                    n: int, wobble: float, limit: Optional[Callable[[float], float]] = None) -> List[tuple]:
    """A closed polygon with a lightly irregular radius, optionally clipped."""
    base = rng.random() * math.tau
    noise = rng.normal(0.0, 1.0, n)
    noise = np.convolve(np.concatenate([noise[-2:], noise, noise[:2]]),
                        np.array([0.15, 0.2, 0.3, 0.2, 0.15]), mode="valid")
    points = []
    for index in range(n):
        angle = base + index * math.tau / n
        r = radius * (1.0 + wobble * float(noise[index]))
        if limit is not None:
            r = min(r, limit(angle))
        points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def _meander(rng: np.random.Generator, start: tuple, end: tuple, amplitude: float,
             steps: int = 24) -> List[tuple]:
    x0, y0 = start
    x1, y1 = end
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    phase = rng.random() * math.tau
    points = []
    for index in range(steps + 1):
        t = index / steps
        sway = amplitude * math.sin(phase + t * math.tau * 1.4) * math.sin(t * math.pi)
        points.append((x0 + dx * t + nx * sway, y0 + dy * t + ny * sway))
    return points


def _along_course(rng: np.random.Generator, course: List[tuple], centre: tuple,
                  radius: float, step: float = 0.012) -> Optional[List[tuple]]:
    """A river on a drawn course across the sheet, wandering inside the town.

    The world's course is a few kilometres between samples, so through a
    town it is nearly straight. Inside the walls the river bends about it;
    from the town's edge outward it lies on the course exactly, so where the
    World map's own river line meets the plan the two are one line.
    """
    phase = rng.random() * math.tau
    cx, cy = centre
    dense: List[tuple] = []
    for (x0, y0), (x1, y1) in zip(course, course[1:]):
        count = max(1, int(math.ceil(math.hypot(x1 - x0, y1 - y0) / step)))
        dense.extend((x0 + (x1 - x0) * k / count, y0 + (y1 - y0) * k / count) for k in range(count))
    dense.append(tuple(course[-1]))
    # The sheet, and a little past its edges.
    near = [index for index, (x, y) in enumerate(dense) if math.hypot(x - cx, y - cy) <= 0.95]
    if len(near) < 2:
        return None
    dense = dense[near[0]:near[-1] + 1]
    points = np.asarray(dense, float)
    tangent = np.gradient(points, axis=0)
    tangent /= np.maximum(np.hypot(*tangent.T), 1e-12)[:, None]
    along = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))))
    reach = np.hypot(points[:, 0] - cx, points[:, 1] - cy)
    # Full wander in the middle of the town, none from its walls outward,
    # nor where the course itself ends (a mouth, or a source) in the town.
    ends = np.minimum(along, along[-1] - along)
    taper = np.clip(np.minimum(radius - reach, ends) / (radius * 0.5), 0.0, 1.0)
    taper = taper * taper * (3.0 - 2.0 * taper)
    sway = radius * 0.12 * np.sin(phase + along * math.tau / (radius * 2.5)) * taper
    moved = points + np.column_stack((-tangent[:, 1], tangent[:, 0])) * sway[:, None]
    return [(float(x), float(y)) for x, y in moved]


def _street_style(site: dict) -> str:
    government = str(site.get("government") or "").lower()
    return "grid" if any(word in government for word in GRIDDED_GOVERNMENTS) else "rings"


def _archetype(site: dict, context: dict, style: str,
               rng: np.random.Generator) -> str:
    """How this town is put together, read from the ground it stands on.

    A tester looked at six capitals of one world and could not tell them
    apart, and was right: every plan was a centred disc of the same size with
    the same radial rows of houses in it, and the one city whose cartouche
    said "laid out on a grid" was indistinguishable from the five that said
    "grown in rings about the square". The pattern was drawn as street *lines*
    and then the same rows of houses were hung off the avenues regardless, so
    the label was the only thing that ever changed.

    The evidence to choose a real form was already being measured and thrown
    away. Relief, a river through the cell, the bearing of the water, whether
    the place is a seat or a capital: those are what decide whether a town is
    a grid, a wheel, a street, or something nobody planned.
    """
    relief = float(context.get("relief_m") or 0.0)
    capital = site.get("role") == "capital"
    course = context.get("river_course_km")
    through = not course or _nearest_on_line(np.asarray(course))[0] < 0.15 * plan_rank(site)
    large_crossing = site.get("role") not in SMALL_ROLE_RANKS or (site.get("population") or 0) >= 2500
    if context.get("river") and large_crossing and through and rng.random() < (0.72 if capital else 0.35):
        return "banks"
    if relief > 420 and context.get("uphill") is not None and rng.random() < 0.70:
        return "terraces"
    if style == "grid":
        return "grid"
    # A town on a river or a valley floor with little room to spread grows
    # along its one axis. This is most real small settlements and the old
    # drawer could not make one at all -- everything it made was a disc.
    if not capital and (context.get("river") or relief > 420.0):
        if rng.random() < (0.72 if context.get("river") else 0.55):
            return "strip"
    # A seat of power gathered about its square; the rings are the record of
    # each time the wall was pushed out.
    if capital and rng.random() < 0.62:
        return "rings"
    return "organic"


def _town_outline(archetype: str, rng: np.random.Generator, cx: float, cy: float,
                  radius: float, *, orient: float, stretch: float,
                  limit: Optional[Callable[[float], float]]) -> List[tuple]:
    """The town's edge -- a different silhouette for a different kind of town.

    Every outline used to be an eighteen-sided polygon with a tenth of wobble
    on it, which is a circle. Measured across one world's capitals the radius
    ran from 0.288 to 0.300 of the sheet: seven towns the same size and the
    same shape, which is most of why they read as one town drawn seven times.
    """
    ux, uy = math.cos(orient), math.sin(orient)
    nx, ny = -uy, ux
    if archetype == "grid":
        # A laid-out town is bounded by a surveyed circuit: four long runs
        # with the corners cut, not a hand-drawn ring.
        sides = 12
        points = []
        for index in range(sides):
            angle = index * math.tau / sides + math.tau / (sides * 2)
            dx, dy = math.cos(angle), math.sin(angle)
            # Square the radius profile off, then relax the corners.
            square = 1.0 / max(abs(math.cos(angle)), abs(math.sin(angle)), 1e-6)
            blend = 0.62 + 0.24 * float(rng.random())
            r = radius * (1.0 + blend * (min(square, 1.42) - 1.0))
            r *= 1.0 + 0.035 * float(rng.normal(0, 1))
            wx = dx * r * stretch
            wy = dy * r / stretch
            px = cx + ux * wx + nx * wy
            py = cy + uy * wx + ny * wy
            if limit is not None:
                bearing = math.atan2(py - cy, px - cx)
                cap = limit(bearing)
                reach = math.hypot(px - cx, py - cy)
                if reach > cap:
                    px = cx + (px - cx) * cap / reach
                    py = cy + (py - cy) * cap / reach
            points.append((px, py))
        return points
    sides = {"rings": 17, "strip": 20}.get(archetype, 13)
    wobble = {"rings": 0.055, "strip": 0.07}.get(archetype, 0.16)
    base = _wobble_polygon(rng, 0.0, 0.0, radius, n=sides, wobble=wobble)
    points = []
    for px, py in base:
        wx, wy = px * stretch, py / stretch
        x = cx + ux * wx + nx * wy
        y = cy + uy * wx + ny * wy
        if limit is not None:
            bearing = math.atan2(y - cy, x - cx)
            cap = limit(bearing)
            reach = math.hypot(x - cx, y - cy)
            if reach > cap:
                x = cx + (x - cx) * cap / reach
                y = cy + (y - cy) * cap / reach
        points.append((x, y))
    return points


def plan_rank(site: dict) -> float:
    """How large a place is planned against a capital: 1.0 for a capital,
    :data:`SEAT_RANK` for a seat, and by its people for a town or village."""
    role = site.get("role")
    if role == "capital":
        return 1.0
    bounds = SMALL_ROLE_RANKS.get(role)
    if bounds is None:
        return SEAT_RANK
    try:
        population = float(site.get("population") or SEAT_POPULATION)
    except (TypeError, ValueError):
        population = SEAT_POPULATION
    if not math.isfinite(population):
        population = SEAT_POPULATION
    rank = SEAT_RANK * math.sqrt(max(population, 1.0) / SEAT_POPULATION)
    return float(min(max(rank, bounds[0]), bounds[1]))


def plan_city(site: dict, context: dict, seed: int) -> dict:
    """Lay the city out: walls, gates, streets, quarters, landmarks, water."""
    rng = np.random.default_rng(_seed_for(seed, site["key"]))
    style = _street_style(site)
    archetype = _archetype(site, context, style, rng)
    rank = plan_rank(site)
    small = site.get("role") in SMALL_ROLE_RANKS
    suitability = float(np.clip(site.get("suitability", 0.5), 0, 1))
    # Size spreads properly now. Rank and ground still set the scale, but a
    # town is also just bigger or smaller than its neighbour, and without that
    # draw every capital in a world came out within four per cent of the same
    # radius -- which a reader sees as the same town.
    radius = ((0.175 + 0.075 * suitability) * rank
              * (0.82 + 0.46 * float(rng.random())))
    # A street town is long and narrow; a laid-out one is squarer than a
    # grown one. The stretch is applied along the town's own axis.
    # A street town has to be visibly longer than it is wide, or its outline
    # comes out a disc with two rows of houses down the middle of it and the
    # cartouche claims a street the plan does not show.
    stretch = {"strip": 1.42 + 0.55 * float(rng.random()),
               "organic": 1.0 + 0.24 * float(rng.random())}.get(archetype, 1.0)
    if archetype == "terraces":
        stretch = 1.4
    radius_km = KM_PER_PLAN_UNIT * radius
    km_per_unit = KM_PER_PLAN_UNIT
    target_area = site.get("target_area_km2")
    if target_area:
        # Set the ground scale before tracing shores, streets and lots. A very
        # small or sprawling town still fits its printed sheet, with the river
        # and coast at their measured distances in the new frame.
        radius_km = min(20.0, max(0.005, math.sqrt(target_area / math.pi)))
        radius = min(0.28, max(0.10, radius_km / KM_PER_PLAN_UNIT))
        km_per_unit = radius_km / radius
    coast = context.get("coast")
    lakeside = context.get("lakeside")
    coast_distance = context.get("coast_distance_km")
    lake_distance = context.get("lake_distance_km")
    # The square plan extends half a unit from its centre. Unknown or
    # off-sheet water remains regional context, even for a regional port.
    if (coast_distance is None or not math.isfinite(coast_distance)
            or not 0 < coast_distance <= km_per_unit * 0.5):
        coast = None
    if (lake_distance is None or not math.isfinite(lake_distance)
            or not 0 < lake_distance <= km_per_unit * 0.5):
        lakeside = None
    shore_angle = coast if coast is not None else lakeside
    shore_kind = "sea" if coast is not None else ("lake" if lakeside is not None else None)
    port = bool(site.get("port")) and shore_angle is not None
    shore_distance = coast_distance if coast is not None else lake_distance

    # Where the town sits on its sheet.
    #
    # It used to sit at exactly (0.5, 0.5) on every plan ever drawn, so a
    # reader flipping through a realm's cities saw the same disc in the same
    # place twenty times over. A town is not the centre of its own map: it is
    # pushed back from its water, it hangs below the high ground it shelters
    # under, and the ground it was founded on leans one way. The offset is
    # bounded so the whole plan, fields included, stays on the sheet.
    drift_x = drift_y = 0.0
    if shore_angle is not None:
        # Back from the water, so the sheet shows the harbour and the sea it
        # opens onto rather than cropping one of them.
        drift_x -= math.cos(shore_angle) * 0.085
        drift_y -= math.sin(shore_angle) * 0.085
    uphill_angle = context.get("uphill")
    if uphill_angle is not None and float(context.get("relief_m") or 0.0) > 160.0:
        # A town under a ridge sits downhill of it.
        drift_x -= math.cos(uphill_angle) * 0.05
        drift_y -= math.sin(uphill_angle) * 0.05
    wander = float(rng.random()) * math.tau
    reach = 0.045 * float(rng.random())
    drift_x += math.cos(wander) * reach
    drift_y += math.sin(wander) * reach
    room = max(0.0, 0.44 - radius * max(stretch, 1.0 / stretch))
    span = math.hypot(drift_x, drift_y)
    if span > room and span > 1e-9:
        drift_x *= room / span
        drift_y *= room / span
    cx, cy = 0.5 + drift_x, 0.5 + drift_y

    # Place the schematic shore at the measured distance; the town and its
    # quays adapt to the water instead of moving it toward the settlement.
    shore = None
    if shore_angle is not None:
        distance = shore_distance / km_per_unit
        sx, sy = cx + distance * math.cos(shore_angle), cy + distance * math.sin(shore_angle)
        tx, ty = -math.sin(shore_angle), math.cos(shore_angle)
        shore = _meander(rng, (sx - tx * 1.2, sy - ty * 1.2), (sx + tx * 1.2, sy + ty * 1.2),
                         amplitude=0.035, steps=40)

    def shore_limit(angle: float) -> float:
        if shore_angle is None:
            return 10.0
        # The wall may not cross the shore; on the water side it stops short
        # of it, and away from the water it is unconstrained.
        delta = math.cos(angle - shore_angle)
        if delta <= 0.05:
            return 10.0
        distance = shore_distance / km_per_unit
        return max(0.002, distance / delta - 0.04)

    # The town's own axis: along the water, along the river, or along the
    # ridge -- whichever the ground offers. A street town needs one, and a
    # grid needs a direction to be laid out on.
    if archetype == "terraces":
        orient = uphill_angle + math.pi / 2
    elif context.get("river"):
        orient = float(context.get("river_angle") or 0.0)
    elif shore_angle is not None:
        orient = shore_angle + math.pi / 2
    elif uphill_angle is not None:
        orient = uphill_angle + math.pi / 2
    else:
        orient = float(rng.random()) * math.tau
    if archetype != "terraces":
        orient += float(rng.normal(0.0, 0.18))

    walls = _town_outline(archetype, rng, cx, cy, radius, orient=orient,
                          stretch=stretch, limit=None if target_area else shore_limit)
    if target_area:
        # Survey the chosen outline to the target, then stop it at the real
        # shore. The fabric planner subdivides this ground into blocks below.
        factor = radius * math.sqrt(math.pi / city_fabric.polygon_area(walls))
        outline = []
        for x, y in walls:
            dx, dy = x - cx, y - cy
            reach = math.hypot(dx, dy)
            scale = min(factor, shore_limit(math.atan2(dy, dx)) / reach)
            outline.append((cx + dx * scale, cy + dy * scale))
        walls = outline
    # A capital keeps a circuit. A seat has one only where there is something
    # to defend or the money to pay for it -- a harbour, a height, or a lord
    # who chose to. The rest are open towns, and an open town on the sheet
    # beside a walled one is half of what stops a realm's plans reading alike.
    # A village is open ground round its green: no circuit to defend.
    walled = bool(site.get("role") != "village"
                  and (site.get("role") == "capital" or port or rng.random() < 0.45))

    # River: a band through the city, bridged where the main streets cross.
    river = None
    if context.get("river"):
        angle = float(context.get("river_angle") or 0.0)
        offset = radius * (rng.random() * 0.5 - 0.25)
        course = context.get("river_course_km")
        if course:
            # The world's own river, on the line its maps draw it: zoomed in
            # on the World map, the plan's river is that river (the same
            # random draws as the schematic one, so the rest of the plan is
            # the plan it would be).
            river = _along_course(
                rng, [(cx + east / km_per_unit, cy + south / km_per_unit) for east, south in course],
                (cx, cy), radius)
        else:
            ox, oy = -math.sin(angle) * offset, math.cos(angle) * offset
            river = _meander(rng, (cx + ox - math.cos(angle) * 0.9, cy + oy - math.sin(angle) * 0.9),
                             (cx + ox + math.cos(angle) * 0.9, cy + oy + math.sin(angle) * 0.9),
                             amplitude=0.05, steps=48)

    # Gates face the land. Three for a seat, four or five for a capital.
    gate_count = 4 + (1 if rank >= 1.0 and rng.random() > 0.4 else 0) - (1 if rank < 1.0 else 0)
    gates = []
    tries = 0
    while len(gates) < gate_count and tries < 60:
        tries += 1
        angle = rng.random() * math.tau
        if shore_angle is not None and math.cos(angle - shore_angle) > 0.35:
            continue
        if any(abs(math.remainder(angle - g, math.tau)) < math.tau / (gate_count + 1.5) for g in gates):
            continue
        gates.append(angle)
    gates.sort()
    gate_points = [(_point_on_polygon(walls, cx, cy, g)) for g in gates]

    plaza_r = radius * (0.10 if archetype != "strip" else 0.07)
    avenues = [_meander(rng, gate, (cx, cy), amplitude=radius * 0.03, steps=12)
               for gate in gate_points]
    roads = []
    for angle, gate in zip(gates, gate_points):
        far = (cx + math.cos(angle) * 0.85, cy + math.sin(angle) * 0.85)
        roads.append(_meander(rng, gate, far, amplitude=0.04, steps=20))

    # Quarters: the keep on the high side, the temple across the square from
    # it, the harbour on the water, artisans by the river or the busiest gate.
    uphill = context.get("uphill")
    keep_angle = uphill if uphill is not None else (gates[0] + math.pi if gates else math.pi * 1.5)
    if shore_angle is not None and math.cos(keep_angle - shore_angle) > 0.5:
        keep_angle = shore_angle + math.pi
    # A village has a church and its green, and no keep.
    landmarks = [] if site.get("role") == "village" else [
        {"kind": "keep", "angle": keep_angle, "distance": radius * 0.58,
         "label": DISTRICT_NAMES["keep"]}]
    temple_angle = keep_angle + math.pi * (0.55 + rng.random() * 0.3)
    landmarks.append({"kind": "temple", "angle": temple_angle, "distance": radius * 0.40,
                      "label": DISTRICT_NAMES["temple"]})
    landmarks.append({"kind": "market", "angle": 0.0, "distance": 0.0,
                      "label": DISTRICT_NAMES["market"]})
    if port:
        quay = min(shore, key=lambda point: (point[0] - cx) ** 2 + (point[1] - cy) ** 2)
        quay_angle = math.atan2(quay[1] - cy, quay[0] - cx)
        quay_distance = max(0.0, math.hypot(quay[0] - cx, quay[1] - cy) - 0.025)
        landmarks.append({"kind": "docks", "angle": quay_angle, "distance": quay_distance,
                          "label": DISTRICT_NAMES["harbour"]})
    if river is not None:
        landmarks.append({"kind": "riverside", "angle": float(context.get("river_angle") or 0.0) + math.pi / 2,
                          "distance": radius * 0.62, "label": DISTRICT_NAMES["river"]})
    artisan_angle = (gates[-1] if gates else keep_angle + math.pi) + 0.35
    landmarks.append({"kind": "artisans", "angle": artisan_angle, "distance": radius * 0.66,
                      "label": DISTRICT_NAMES["artisan"]})
    too_cold = _too_cold_to_farm(site)
    too_dry = _too_dry_to_farm(site)
    no_crop = too_cold or too_dry
    if not no_crop and (context.get("forest", 0.0) > 0.45 or not context.get("arid")):
        landmarks.append({"kind": "garden", "angle": temple_angle + math.pi * 0.5,
                          "distance": radius * 0.70, "label": DISTRICT_NAMES["garden"]})

    # ---- the fabric: streets, blocks, lots, buildings -------------------
    #
    # Everything above decides the town's form; this fills it in. Buildings
    # come back as data rather than as ink, so the plan can be measured --
    # which is how the overlap that started this was found in the first place.
    landmark_yards = [
        (cx + math.cos(mark["angle"]) * mark["distance"],
         cy + math.sin(mark["angle"]) * mark["distance"],
         radius * (0.16 if mark["kind"] == "keep" else 0.11))
        for mark in landmarks if mark["kind"] in ("keep", "temple")]

    def keep_out(x: float, y: float) -> bool:
        if math.hypot(x - cx, y - cy) < plaza_r * 1.25:
            return True
        if shore_angle is not None and _side_of_shore(x, y, {
                "shore": shore, "shore_angle": shore_angle,
                "centre": (cx, cy)}):
            return True
        if river is not None and _near_line(x, y, river, radius * 0.085):
            return True
        for yx, yy, yr in landmark_yards:
            if math.hypot(x - yx, y - yy) < yr:
                return True
        return False

    fabric = city_fabric.build_fabric(
        outline=walls, centre=(cx, cy), radius=radius, archetype=archetype,
        rng=rng,
        block_scale=(0.85 + 0.5 * float(rng.random())) * ((SEAT_RANK / rank) ** 2 if small else 1.0),
        lot_scale=(0.75 if site.get("role") == "capital" else 1.15),
        irregularity={"grid": 0.22, "rings": 0.45,
                      "strip": 0.5}.get(archetype, 0.85),
        slum_share=(0.18 if site.get("role") == "capital" else 0.10),
        orient=orient, axis=orient, stretch=stretch, keep_out=keep_out,
        water=river if archetype == "banks" or shore_angle is None else shore,
        has_docks=port, has_temple=True, districts=site.get("role") == "capital")
    # Outside the walls: fields along the roads (none where it is too cold
    # or too dry to farm), woods where the canopy is.
    fields = []
    for angle, road in (() if no_crop else zip(gates, roads)):
        for k in range(3):
            along = 0.18 + k * 0.16
            side = rng.choice([-1.0, 1.0])
            fx = cx + math.cos(angle) * (radius + along) + math.cos(angle + math.pi / 2) * side * (0.06 + rng.random() * 0.05)
            fy = cy + math.sin(angle) * (radius + along) + math.sin(angle + math.pi / 2) * side * (0.06 + rng.random() * 0.05)
            fields.append({"x": fx, "y": fy, "size": 0.05 + rng.random() * 0.05,
                           "angle": angle + rng.normal(0, 0.25)})
    woods = []
    forest = float(context.get("forest") or 0.0)
    # A few copses on any ground that grows trees; none on treeless ground.
    wood_count = int(forest * 34) + (2 if not context.get("arid") and not context.get("treeless") else 0)
    for _ in range(wood_count):
        angle = rng.random() * math.tau
        if shore_angle is not None and math.cos(angle - shore_angle) > 0.2:
            continue
        distance = radius * 1.25 + rng.random() * 0.34
        woods.append({"x": cx + math.cos(angle) * distance, "y": cy + math.sin(angle) * distance,
                      "size": 0.025 + rng.random() * 0.04})

    return {
        "schema_version": CITY_PLANS_SCHEMA_VERSION,
        "key": site["key"],
        "name": site["name"],
        "role": site.get("role"),
        "realm": site.get("realm"),
        "government": site.get("government"),
        "culture": site.get("culture"),
        "style": style,
        "archetype": archetype,
        "walled": walled,
        "orient": orient,
        "centre": (cx, cy),
        "radius": radius,
        "radius_km": radius_km,
        "walls": walls,
        "gates": gate_points,
        "gate_angles": gates,
        "avenues": avenues,
        "roads": roads,
        "streets": [[tuple(p) for p in line] for line in fabric.streets],
        "blocks": [{"polygon": [tuple(p) for p in block.polygon],
                    "ward": block.ward} for block in fabric.blocks],
        "buildings": [{"polygon": [tuple(p) for p in b.polygon],
                       "ward": b.ward, "roof": b.roof, "storeys": b.storeys}
                      for b in fabric.buildings],
        "districts": fabric.districts,
        # Named in the order a reader meets them, from the square outward.
        "wards": [(COLD_OUTER_WARD if no_crop and key == "toft"
                   else city_fabric.WARDS[key].label)
                  for key in ("market", "townhouse", "craft", "docks",
                              "gentry", "slum", "toft")
                  if key in fabric.ward_centres],
        "plaza_radius": plaza_r,
        "shore": shore,
        "shore_angle": shore_angle,
        "shore_kind": shore_kind,
        "shore_distance_km": shore_distance if shore_angle is not None else None,
        "cell_ns_km": context.get("cell_ns_km"),
        "port": port,
        "regional_port": bool(site.get("port")),
        "river": river,
        "landmarks": landmarks,
        "fields": fields,
        "woods": woods,
        "arid": bool(context.get("arid")),
        "cold": bool(context.get("cold")),
        "treeless": bool(context.get("treeless")),
        "too_cold_to_farm": too_cold,
        "too_dry_to_farm": too_dry,
        "relief_m": float(context.get("relief_m") or 0.0),
    }


def _point_on_polygon(polygon: List[tuple], cx: float, cy: float, angle: float) -> tuple:
    """Where a ray from the centre at ``angle`` meets the polygon edge."""
    n = len(polygon)
    best = None
    dx, dy = math.cos(angle), math.sin(angle)
    for index in range(n):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % n]
        ex, ey = x2 - x1, y2 - y1
        denom = dx * ey - dy * ex
        if abs(denom) < 1e-12:
            continue
        t = ((x1 - cx) * ey - (y1 - cy) * ex) / denom
        u = ((x1 - cx) * dy - (y1 - cy) * dx) / denom
        if t > 0 and 0 <= u <= 1 and (best is None or t < best):
            best = t
    if best is None:
        best = 0.25
    return (cx + dx * best, cy + dy * best)


# ---------------------------------------------------------------------------
# Render: parchment, ink and a little colour
# ---------------------------------------------------------------------------

def _font(size: int, style: str = "body"):
    try:
        from .atlas import _font as atlas_font
        return atlas_font(int(size), style)
    except Exception:  # pragma: no cover - fonts are host-dependent
        from PIL import ImageFont
        return ImageFont.load_default()


def _point_in_polygon(x: float, y: float, polygon: List[tuple]) -> bool:
    inside = False
    n = len(polygon)
    for index in range(n):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % n]
        if (y1 > y) != (y2 > y):
            cross = x1 + (y - y1) * (x2 - x1) / ((y2 - y1) or 1e-12)
            if x < cross:
                inside = not inside
    return inside


def _side_of_shore(x: float, y: float, plan: dict) -> bool:
    """True when a point lies on the water side of the shore line."""
    angle = plan.get("shore_angle")
    if angle is None or not plan.get("shore"):
        return False
    cx, cy = plan["centre"]
    # Compare projection along the shore normal against the nearest shore point.
    nearest = min(plan["shore"], key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)
    proj_point = (x - cx) * math.cos(angle) + (y - cy) * math.sin(angle)
    proj_shore = (nearest[0] - cx) * math.cos(angle) + (nearest[1] - cy) * math.sin(angle)
    return proj_point > proj_shore


def sheet_facts(plan: dict) -> List[str]:
    """The lines the sheet's cartouche prints under the town's name."""
    facts = [f"Streets: {STREET_DESCRIPTIONS.get(plan.get('archetype'), STREET_DESCRIPTIONS['organic'])}"]
    if plan.get("districts"):
        facts[0] += "; neighbouring quarters have their own street patterns"
    facts.append("Walled circuit with gates" if plan.get("walled", True)
                 else "An open town: no wall, and it spreads along its roads")
    if plan.get("government"):
        facts.append(f"Rule: {plan['government']}")
    if plan.get("culture"):
        facts.append(f"People: {plan['culture']}")
    if plan.get("port"):
        facts.append("A harbour town: quays on the " + ("sea" if plan.get("shore_kind") == "sea" else "lake"))
    elif plan.get("shore_kind"):
        facts.append("Built above the " + ("sea" if plan.get("shore_kind") == "sea" else "lake") + " shore")
    elif plan.get("regional_port"):
        facts.append("Regional port; shoreline lies beyond this plan")
    if plan.get("river"):
        facts.append("A river runs through it, bridged at the avenues")
    if plan.get("relief_m", 0) > 400:
        facts.append("The citadel keeps the high ground")
    # The cold line follows the ground: tundra, ice and polar desert have no
    # woods to press close, and neither has the bare country above the tree
    # line; only the boreal forest does.
    if plan.get("too_cold_to_farm"):
        facts.append("Too cold to farm: " + ("the sea, the herds and the hunt feed it"
                                             if plan.get("regional_port") else "herds and the hunt feed it"))
    elif plan.get("too_dry_to_farm"):
        facts.append("Too dry to farm, with no river, lake, oasis or spring near enough to water fields: "
                     + ("the sea and the herds feed it" if plan.get("regional_port")
                        else "its herds feed it"))
    elif plan.get("arid"):
        facts.append("Dry country: few woods beyond the fields")
    elif plan.get("treeless"):
        facts.append("Cold country above the tree line: turf, stone and open pasture")
    elif plan.get("cold"):
        facts.append("Cold country: the woods press close")
    return facts


def _paper_texture(tooth: np.ndarray) -> Image.Image:
    """The identical paper pixels, without full-size floating RGB copies.

    ``tooth`` is the resized 8-bit tooth image, so it holds 256 values at
    most: each one's pixel is worked out once, by the float32 arithmetic the
    sheet always used, and the sheet is a lookup of that table.
    """
    levels = np.arange(256, dtype=np.float32)
    paper = np.array(PAPER, dtype=np.float32)
    factor = 1.0 + (levels - 128.0) / 900.0
    band = paper * factor[..., None]
    table = np.clip(band, 0, 255, out=band).astype(np.uint8)
    # Each channel looked up by Pillow's own table pass, a third of the time
    # of an indexed copy; the pixels are the same bytes.
    tooth = Image.fromarray(np.ascontiguousarray(tooth, dtype=np.uint8), "L")
    return Image.merge("RGB", [tooth.point(table[:, channel].tolist()) for channel in range(3)])


def render_city_plan(plan: dict, out_path: str, width_px: int = DEFAULT_WIDTH_PX,
                     seed: int = 0) -> Image.Image:
    """Draw one plan to a PNG sheet and return the image."""
    return finish_city_plan(*draw_city_plan(plan, width_px=width_px, seed=seed), out_path)


def finish_city_plan(sheet: Image.Image, size: tuple, out_path: str) -> Image.Image:
    """The drawn sheet brought down to ``size`` and saved to ``out_path``.

    Kept apart from the drawing: the resampling and the encoder let go of
    the interpreter, so ``build_city_plans`` finishes one sheet while it
    draws the next."""
    out = sheet.resize(size, Image.LANCZOS)
    save_sheet(out, out_path)
    return out


def draw_city_plan(plan: dict, width_px: int = DEFAULT_WIDTH_PX, seed: int = 0):
    """One plan drawn at twice its size, and the size it is saved at."""
    SS = 2
    W = int(width_px)
    H = int(W * 0.78)
    Wp, Hp = W * SS, H * SS
    rng = np.random.default_rng(_seed_for(seed, plan["key"]) + 17)
    # The map field is a square at the left; the cartouche column sits at the
    # right. The field is drawn on its own image so nothing outside the
    # plan -- a road running off the edge, a wood beyond the fields -- can
    # spill into the lettering.
    field = int(Hp * 0.94)
    ox, oy = int(Hp * 0.03), int(Hp * 0.03)
    img = Image.new("RGB", (field, field), (193, 207, 159) if not plan.get("arid") and not plan.get("cold") else PAPER)

    def P(point: tuple) -> tuple:
        return (point[0] * field, point[1] * field)

    def unit(value: float) -> float:
        return value * field

    # Paper tooth.
    tooth = rng.normal(0.0, 1.0, (Hp // 8, Wp // 8))
    tooth = np.asarray(Image.fromarray(np.clip(128 + tooth * 6, 0, 255).astype(np.uint8))
                       .resize((Wp, Hp), Image.BILINEAR))
    sheet = _paper_texture(tooth)
    d = ImageDraw.Draw(img, "RGBA")

    cx, cy = plan["centre"]
    radius = plan["radius"]

    # ---- water --------------------------------------------------------
    if plan.get("shore"):
        angle = plan["shore_angle"]
        shore = plan["shore"]
        far = [(p[0] + math.cos(angle) * 1.5, p[1] + math.sin(angle) * 1.5) for p in reversed(shore)]
        d.polygon([P(p) for p in shore + far], fill=WATER)
        # Engraver's hachures along the shore.
        for k in range(1, 7):
            offset = k * 0.012
            line = [(p[0] + math.cos(angle) * offset, p[1] + math.sin(angle) * offset) for p in shore]
            alpha = int(120 - k * 16)
            d.line([P(p) for p in line], fill=(*WATER_DEEP, alpha), width=max(1, SS))
        d.line([P(p) for p in shore], fill=INK, width=max(2, 2 * SS))


    # ---- fields and woods outside the walls ---------------------------
    for patch in plan.get("fields", []):
        px, py, size, angle = patch["x"], patch["y"], patch["size"], patch["angle"]
        ux, uy = math.cos(angle), math.sin(angle)
        nx, ny = -uy, ux
        corners = [(px + ux * size + nx * size * 0.7, py + uy * size + ny * size * 0.7),
                   (px - ux * size + nx * size * 0.7, py - uy * size + ny * size * 0.7),
                   (px - ux * size - nx * size * 0.7, py - uy * size - ny * size * 0.7),
                   (px + ux * size - nx * size * 0.7, py + uy * size - ny * size * 0.7)]
        if any(_side_of_shore(x, y, plan) or _point_in_polygon(x, y, plan["walls"]) for x, y in corners):
            continue
        if plan.get("river") and any(_near_line(x, y, plan["river"], 0.03) for x, y in corners):
            continue
        d.polygon([P(c) for c in corners], fill=FIELD, outline=FIELD_LINE)
        strips = 5
        for k in range(1, strips):
            t = k / strips
            a = (corners[0][0] * (1 - t) + corners[1][0] * t, corners[0][1] * (1 - t) + corners[1][1] * t)
            b = (corners[3][0] * (1 - t) + corners[2][0] * t, corners[3][1] * (1 - t) + corners[2][1] * t)
            d.line([P(a), P(b)], fill=(*FIELD_LINE, 150), width=SS)
    for wood in plan.get("woods", []):
        wx, wy, size = wood["x"], wood["y"], wood["size"]
        if _side_of_shore(wx, wy, plan) or _point_in_polygon(wx, wy, plan["walls"]):
            continue
        for _ in range(int(size * 260)):
            tx = wx + rng.normal(0, size * 0.55)
            ty = wy + rng.normal(0, size * 0.55)
            if _side_of_shore(tx, ty, plan) or _point_in_polygon(tx, ty, plan["walls"]):
                continue
            if plan.get("river") and _near_line(tx, ty, plan["river"], 0.022):
                continue
            r = unit(0.006 + rng.random() * 0.004)
            x, y = P((tx, ty))
            city_illustration.tree(d,x,y,r,INK)

    # ---- roads beyond the gates ---------------------------------------
    for road in plan.get("roads", []):
        d.line([P(p) for p in road], fill=(*INK_SOFT, 200), width=max(2, int(unit(0.006))), joint="curve")

    # ---- the walled town ----------------------------------------------
    walls = plan["walls"]
    d.polygon([P(p) for p in walls], fill=PAPER_DARK)
    street_w = max(2, int(unit(0.010)))

    # The blocks are the ground between the streets, so drawing them is what
    # draws the streets: the paper shows through in the gaps. Each ward is
    # tinted, which is what makes a quarter read as a quarter without a line
    # around it and without a label on every one.
    for block in plan.get("blocks", []):
        polygon = block.get("polygon") or []
        if len(polygon) < 3:
            continue
        tint = WARD_GROUND.get(block.get("ward"), PAVING)
        d.polygon([P(p) for p in polygon], fill=tint)
    for avenue in plan.get("avenues", []):
        d.line([P(p) for p in avenue], fill=STREET, width=int(street_w * 1.4), joint="curve")

    # The river goes on after the ground and the streets, never under them. A
    # block whose middle is clear of the water can still reach across it, and
    # a town foundation painted over its own river is the one thing a reader
    # is guaranteed to notice.
    if plan.get("river"):
        river = plan["river"]
        width = unit(0.028 if plan.get("role") == "capital" else 0.022)
        d.line([P(p) for p in river], fill=WATER_DEEP, width=int(width + 3 * SS), joint="curve")
        d.line([P(p) for p in river], fill=WATER, width=int(width), joint="curve")

    # Buildings are placed, not scattered. Each one sits inside its own lot,
    # so nothing here can overlap anything else here -- which is the whole
    # reason the plan carries them as geometry instead of drawing them the
    # moment it thinks of them.
    #
    # A house at this scale is a few pixels across, so an ink outline on every
    # one is most of its area and a dense quarter reads as a black smear. The
    # outline is drawn only where there is a roof big enough to carry it.
    for building in sorted(plan.get("buildings", []), key=lambda b:max(p[1] for p in b["polygon"])):
        polygon = building.get("polygon") or []
        if len(polygon) < 3:
            continue
        roof = ROOF_BY_KIND.get(building.get("roof"), ROOF)
        if building.get("storeys", 1) > 1:
            roof = tuple(max(0, channel - 22) for channel in roof)
        # No two roofs on a street are the same colour, and a quarter drawn
        # in one flat tone reads as a hatched area rather than as houses.
        shade = int(rng.normal(0.0, 11.0))
        roof = tuple(int(min(255, max(0, channel + shade))) for channel in roof)
        pixels = [P(p) for p in polygon]
        xs = [p[0] for p in pixels]
        ys = [p[1] for p in pixels]
        span = min(max(xs) - min(xs), max(ys) - min(ys))
        city_illustration.house(d,pixels,roof,INK_SOFT,
            storeys=building.get("storeys",1),scale=SS,chimney=shade%4==0)

    # The square, and the landmarks in their quarters.
    pr = unit(plan["plaza_radius"])
    px, py = P((cx, cy))
    d.ellipse([px - pr, py - pr, px + pr, py + pr], fill=PLAZA, outline=INK, width=SS)
    for mark in plan.get("landmarks", []):
        mx = cx + math.cos(mark["angle"]) * mark["distance"]
        my = cy + math.sin(mark["angle"]) * mark["distance"]
        x, y = P((mx, my))
        s = unit(0.026 if mark["kind"] == "keep" else 0.02)
        if mark["kind"] == "keep":
            city_illustration.compound(d,x,y,unit(radius*.14),"keep",INK,SS,garden=not (plan.get("too_cold_to_farm") or plan.get("too_dry_to_farm")))
        elif mark["kind"] == "temple":
            city_illustration.compound(d,x,y,unit(radius*.11),"temple",INK,SS,garden=not (plan.get("too_cold_to_farm") or plan.get("too_dry_to_farm")))
        elif mark["kind"] == "docks":
            angle = plan["shore_angle"]
            tx_, ty_ = -math.sin(angle), math.cos(angle)
            for k in range(-2, 3):
                bx = mx + tx_ * k * 0.045
                by = my + ty_ * k * 0.045
                d.line([P((bx, by)), P((bx + math.cos(angle) * 0.07, by + math.sin(angle) * 0.07))],
                       fill=INK, width=max(2, 2 * SS))
        elif mark["kind"] == "market":
            continue
        elif mark["kind"] in ("artisans", "garden", "riverside"):
            colour = (150, 168, 112) if mark["kind"] == "garden" else (176, 150, 120)
            d.ellipse([x - s * 0.9, y - s * 0.9, x + s * 0.9, y + s * 0.9], fill=(*colour, 110))

    # Walls last, so every gate tower sits on top of the streets. An open
    # town has none: the built edge is its edge, and a sheet of open towns
    # beside walled ones is half of what stops a realm's plans reading alike.
    if plan.get("walled", True):
        wall_w = max(3, int(unit(0.011)))
        city_illustration.city_wall(d,[P(p) for p in walls + walls[:1]],INK,SS,wall_w)
        for gate in plan.get("gates", []):
            x, y = P(gate)
            g = unit(0.012)
            d.rectangle([x - g, y - g, x + g, y + g], fill=WALL, outline=INK, width=SS)
    if plan.get("river"):
        for way in [*plan.get("avenues", []), *plan.get("roads", [])]:
            crossing = _crossing(way, plan["river"])
            if crossing:
                bx, by = P(crossing)
                b = unit(0.018)
                d.rectangle([bx - b, by - b * 0.45, bx + b, by + b * 0.45], fill=PAPER_DARK, outline=INK, width=SS)

    # ---- lettering: quarters, the name, the apparatus -----------------
    label_font = _font(max(10, int(Wp * 0.011)), "italic")
    placed: List[tuple] = []
    for mark in plan.get("landmarks", []):
        mx = cx + math.cos(mark["angle"]) * mark["distance"]
        my = cy + math.sin(mark["angle"]) * mark["distance"]
        x, y = P((mx, my))
        text = mark["label"].upper()
        box = fallback_text_bbox(d, (0, 0), text, label_font, stroke_width=2 * SS)
        tw, th = box[2] - box[0], box[3] - box[1]
        # Try below the mark first, then above, then further out, and give
        # up rather than set one name over another.
        for dy in (unit(0.03), -unit(0.03), unit(0.055), -unit(0.055), unit(0.08)):
            candidate = (x - tw / 2, y + dy - th / 2, x + tw / 2, y + dy + th / 2)
            if candidate[0] < 0 or candidate[2] > field or candidate[1] < 0 or candidate[3] > field:
                continue
            if any(_boxes_touch(candidate, other, unit(0.006)) for other in placed):
                continue
            draw_fallback_text(d, (x, y + dy), text, label_font, INK,
                               anchor="mm", stroke_width=2 * SS, stroke_fill=PAPER_DARK)
            placed.append(candidate)
            break
    # North arrow in the field's top-right corner, on a paper roundel.
    n = unit(0.03)
    nx_, ny_ = field - unit(0.06), unit(0.065)
    d.ellipse([nx_ - n * 1.5, ny_ - n * 1.5, nx_ + n * 1.5, ny_ + n * 1.5], fill=(*PAPER, 225), outline=INK, width=SS)
    d.polygon([(nx_, ny_ - n), (nx_ - n * 0.35, ny_ + n * 0.5), (nx_, ny_ + n * 0.2), (nx_ + n * 0.35, ny_ + n * 0.5)],
              fill=INK)
    draw_fallback_text(d, (nx_, ny_ - n - int(Hp * 0.004)), "N",
                       _font(max(11, int(Wp * 0.0135)), "italic"), INK, anchor="mb")
    d.rectangle([0, 0, field - 1, field - 1], outline=INK, width=SS)
    sheet.paste(img, (ox, oy))
    d = ImageDraw.Draw(sheet, "RGBA")
    col_x = ox + field + int(Hp * 0.04)
    col_w = Wp - col_x - int(Hp * 0.03)
    sub_font = _font(max(11, int(Wp * 0.0135)), "italic")
    body_font = _font(max(10, int(Wp * 0.0125)), "body")
    y = oy + int(Hp * 0.02)
    # A long name is fitted, not cut: the title shrinks to its column and,
    # past that, wraps onto a second line.
    title_font, title_lines = _fit_title(plan["name"].upper(), max(18, int(Wp * 0.03)), col_w, d)
    for line in title_lines:
        draw_fallback_text(d, (col_x, y), line, title_font, INK, anchor="la")
        y += int(title_font.size * 1.15)
    y += int(Wp * 0.012)
    role = "capital of " + plan["realm"] if plan.get("realm") and plan.get("role") == "capital" \
        else ("a seat of " + plan["realm"] if plan.get("realm") else "a city")
    for line in _wrap(role, sub_font, col_w, d):
        draw_fallback_text(d, (col_x, y), line, sub_font, INK_SOFT, anchor="la")
        y += int(Wp * 0.018)
    y += int(Wp * 0.012)
    for fact in sheet_facts(plan):
        for line in _wrap(fact, body_font, col_w, d):
            draw_fallback_text(d, (col_x, y), line, body_font, INK, anchor="la")
            y += int(Wp * 0.018)
        y += int(Wp * 0.006)
    # Quarter key.
    y += int(Wp * 0.012)
    draw_fallback_text(d, (col_x, y), "QUARTERS", sub_font, INK_SOFT, anchor="la")
    y += int(Wp * 0.022)
    # The landmarks, then the wards the fabric actually laid out. The key used
    # to list the same five names on every sheet in a realm, because it only
    # ever read the landmarks -- which are the same five. A town that grew a
    # warren or a row of gentry houses says so.
    quarters = [mark["label"] for mark in plan.get("landmarks", [])]
    for label in plan.get("wards", []):
        if label not in quarters:
            quarters.append(label)
    for label in quarters:
        draw_fallback_text(d, (col_x, y), "· " + label, body_font, INK, anchor="la")
        y += int(Wp * 0.018)
    # Scale bar: the walled radius is a known number of kilometres.
    px_per_km = field * radius / plan["radius_km"]
    # A round length about a seventh of the sheet, in the units a reader
    # would pace it in.
    km_per_unit = plan["radius_km"] / radius
    bar_km = max([step for step in (0.1, 0.2, 0.25, 0.5, 1.0, 2.0) if step <= km_per_unit / 7.0] or [0.1])
    bar_label = f"{bar_km:g} km" if bar_km >= 1.0 else f"{round(bar_km * 1000):d} m"
    bar_px = px_per_km * bar_km
    bx0 = col_x
    by0 = Hp - int(Hp * 0.07)
    d.rectangle([bx0, by0, bx0 + bar_px, by0 + int(Hp * 0.008)], fill=INK)
    d.rectangle([bx0 + bar_px / 2, by0, bx0 + bar_px, by0 + int(Hp * 0.008)], fill=PAPER, outline=INK, width=SS)
    draw_fallback_text(d, (bx0, by0 - int(Hp * 0.006)), "0", body_font, INK, anchor="lb")
    draw_fallback_text(d, (bx0 + bar_px, by0 - int(Hp * 0.006)), bar_label, body_font, INK, anchor="rb")
    draw_fallback_text(d, (col_x, by0 + int(Hp * 0.025)), "Local detail is schematic",
                       body_font, INK_SOFT, anchor="lt")
    # Frame.
    pad = max(4, int(Wp * 0.008))
    d.rectangle([0, 0, Wp - 1, Hp - 1], outline=(96, 78, 54), width=pad)
    d.rectangle([pad, pad, Wp - pad - 1, Hp - pad - 1], outline=INK, width=max(1, pad // 4))
    return sheet, (W, H)


def _fit_title(text: str, size: int, width: float, d: ImageDraw.ImageDraw):
    """The display face at the largest size that fits the column, in one line
    or two. Shrinks by steps to two thirds of the asked size first; only a
    name that still overflows is wrapped."""
    floor = max(12, int(size * 0.66))
    for candidate in range(int(size), floor - 1, -1):
        font = _font(candidate, "display")
        if fallback_text_length(d, text, font) <= width:
            return font, [text]
    font = _font(floor, "display")
    lines = _wrap(text, font, width, d)
    return font, lines[:2] if len(lines) > 2 else lines


def _wrap(text: str, font, width: float, d: ImageDraw.ImageDraw) -> List[str]:
    words = text.split()
    lines: List[str] = []
    current = ""
    for word in words:
        trial = (current + " " + word).strip()
        try:
            fits = fallback_text_length(d, trial, font) <= width
        except Exception:  # pragma: no cover
            fits = len(trial) * 7 <= width
        if fits or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _boxes_touch(a: tuple, b: tuple, gap: float = 0.0) -> bool:
    return not (a[2] + gap < b[0] or b[2] + gap < a[0] or a[3] + gap < b[1] or b[3] + gap < a[1])


#: Each river line's bounds (``_near_line``), by the line's identity; the
#: line is held with them so its identity is not reused.
_LINE_BOUNDS: Dict[int, tuple] = {}


def _line_bounds(line: List[tuple]) -> tuple:
    held = _LINE_BOUNDS.get(id(line))
    if held is None or held[0] is not line or held[1] != len(line):
        xs = [float(point[0]) for point in line]
        ys = [float(point[1]) for point in line]
        held = (line, len(line), min(xs), max(xs), min(ys), max(ys))
        if len(_LINE_BOUNDS) > 64:
            _LINE_BOUNDS.clear()
        _LINE_BOUNDS[id(line)] = held
    return held[2:]


def _near_line(x: float, y: float, line: List[tuple], tolerance: float) -> bool:
    # A tree or a field corner well clear of the river's bounds is clear of
    # every segment: the nearest point of a segment lies within them, and
    # the margin far exceeds the rounding of the distance below.
    if len(line) >= 2:
        low_x, high_x, low_y, high_y = _line_bounds(line)
        margin = tolerance + 1e-9 * (1.0 + abs(x) + abs(y))
        if x < low_x - margin or x > high_x + margin or y < low_y - margin or y > high_y + margin:
            return False
    for (x0, y0), (x1, y1) in zip(line[:-1], line[1:]):
        dx, dy = x1 - x0, y1 - y0
        length2 = dx * dx + dy * dy or 1e-12
        t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / length2))
        if math.hypot(x - (x0 + dx * t), y - (y0 + dy * t)) < tolerance:
            return True
    return False


def _crossing(a: List[tuple], b: List[tuple]) -> Optional[tuple]:
    """The first intersection of two polylines, if any."""
    for (ax0, ay0), (ax1, ay1) in zip(a[:-1], a[1:]):
        for (bx0, by0), (bx1, by1) in zip(b[:-1], b[1:]):
            denom = (ax1 - ax0) * (by1 - by0) - (ay1 - ay0) * (bx1 - bx0)
            if abs(denom) < 1e-12:
                continue
            t = ((bx0 - ax0) * (by1 - by0) - (by0 - ay0) * (bx1 - bx0)) / denom
            u = ((bx0 - ax0) * (ay1 - ay0) - (by0 - ay0) * (ax1 - ax0)) / denom
            if 0 <= t <= 1 and 0 <= u <= 1:
                return (ax0 + (ax1 - ax0) * t, ay0 + (ay1 - ay0) * t)
    return None


def _clip_to_polygon(line: List[tuple], polygon: List[tuple]) -> List[tuple]:
    """The sampled part of a segment that lies inside a polygon."""
    (x0, y0), (x1, y1) = line[0], line[-1]
    samples = 40
    inside = [(x0 + (x1 - x0) * k / samples, y0 + (y1 - y0) * k / samples) for k in range(samples + 1)]
    kept = [p for p in inside if _point_in_polygon(p[0], p[1], polygon)]
    return kept if len(kept) >= 2 else []


# ---------------------------------------------------------------------------
# Building the set
# ---------------------------------------------------------------------------

def _slug(text: str, fallback: str) -> str:
    out = "".join(ch.lower() if ch.isalnum() else "-" for ch in str(text or ""))
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-") or fallback


def build_city_plans(world_dir: str, *, names: Dict[str, Any], cradles: List[dict],
                     secondary: List[dict], realms: List[dict], fields: Dict[str, np.ndarray],
                     seed: int, width_px: int = DEFAULT_WIDTH_PX, max_plans: int = MAX_PLANS,
                     progress: Optional[Callable[[float, str], None]] = None,
                     stop: Optional[Callable[[], bool]] = None,
                     log: Optional[Callable[[str], None]] = None,
                     sites: Optional[List[dict]] = None, towns=()) -> List[dict]:
    """Draw a plan for every capital and seat; return the records saved.

    ``sites`` are :func:`city_sites` read already, by a caller that draws
    the plans on a worker while it changes the records they are read from."""
    out_dir = os.path.join(world_dir, CITY_PLANS_DIR)
    os.makedirs(out_dir, exist_ok=True)
    from .publication_reuse import PublicationReuse
    reuse = PublicationReuse(world_dir, name='city-products', log=log)
    from .city_world import settlement_area_targets
    area_targets = settlement_area_targets(world_dir)
    wanted_files = set()
    stopped = False
    if sites is None:
        sites = city_sites(names, cradles, secondary, realms, fields.get("realm"), max_plans, towns=towns)
    records: List[dict] = []
    # A kept sheet keeps the record it was drawn with, so its plan is not
    # worked out again either.
    previous = {row.get("key"): row for row in (read_json(
        os.path.join(out_dir, "city_plans.json"), {}) or {}).get("plans") or []
        if isinstance(row, dict) and row.get("schema_version") == CITY_PLANS_SCHEMA_VERSION}
    # Each sheet is finished (resampled and encoded) on a writer while the
    # next is drawn: both let go of the interpreter. The sheets are put in
    # place, and recorded, in the order they were drawn.
    import tempfile
    from concurrent.futures import wait
    from .generation_performance import SidePool
    writers = SidePool(max_workers=SHEET_WRITERS, thread_name_prefix="city-plan")
    pending: List[tuple] = []

    def put_in_place(job):
        finished, temporary, path, product, key, relative = job
        try:
            finished.result()
            replace_if_changed(temporary, path)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)
        reuse.record(product, key, [relative])

    try:
        for index, site in enumerate(sites):
            if stop is not None and stop():
                stopped = True
                break
            if progress is not None:
                progress(index / max(1, len(sites)),
                         Text("Drawing city plans — {number} of {total}, {name}", number=index + 1,
                              total=len(sites), name=site['name']))
            # Planned from its figures as a reader would quote them, so a rebuild
            # that moves a town's rain or rivers in the last digits keeps its plan.
            site = _settled(site)
            if site["key"] in area_targets:
                site["target_area_km2"] = area_targets[site["key"]]
            context = _settled(terrain_context(site, fields))
            filename = sheet_name(f"{site['key']}-{_slug(site['name'], site['key'].lower())}")
            path = os.path.join(out_dir, filename)
            relative = f"{CITY_PLANS_DIR}/{filename}"
            wanted_files.add(filename)
            key = reuse.key({'site':site, 'context':context, 'seed':int(seed),
                             'width':int(width_px), 'schema':CITY_PLANS_SCHEMA_VERSION})
            keep = reuse.can_keep(site['key'], key, [relative])
            kept = previous.get(site["key"]) if keep else None
            if kept is not None and kept.get("file") == filename:
                records.append(kept)
                continue
            plan = plan_city(site, context, seed)
            if not keep:
                descriptor, temporary = tempfile.mkstemp(prefix='.plan-', suffix=SHEET_SUFFIX, dir=out_dir)
                os.close(descriptor)
                try:
                    sheet, size = draw_city_plan(plan, width_px=width_px, seed=seed)
                    finished = writers.submit(finish_city_plan, sheet, size, temporary)
                except BaseException:
                    os.unlink(temporary)
                    raise
                sheet = None
                pending.append((finished, temporary, path, site['key'], key, relative))
                while len(pending) > SHEET_WRITERS:
                    put_in_place(pending.pop(0))
            records.append({
                "schema_version": CITY_PLANS_SCHEMA_VERSION,
                "key": site["key"],
                "name": site["name"],
                "role": site["role"],
                "realm": site.get("realm"),
                "government": site.get("government"),
                "file": filename,
                "path": f"{CITY_PLANS_DIR}/{filename}",
                "lat": site["lat"],
                "lon": site["lon"],
                # The town's own port status, as every other output gives it;
                # whether the harbour falls on this sheet is a separate fact.
                "port": bool(plan.get("regional_port", plan["port"])),
                "harbour_on_sheet": bool(plan["port"]),
                "river": bool(plan.get("river")),
                "shore": plan.get("shore_kind"),
                "style": plan["style"],
                "archetype": plan["archetype"],
                "walled": bool(plan.get("walled", True)),
                "buildings": len(plan.get("buildings") or []),
                "radius_km": round(float(plan["radius_km"]), 2),
                "shore_distance_km": plan.get("shore_distance_km"),
                "world_cell_ns_km": context.get("cell_ns_km"),
                "quarters": ([mark["label"] for mark in plan["landmarks"]]
                             + [label for label in plan.get("wards", [])
                                if label not in {mark["label"]
                                                 for mark in plan["landmarks"]}]),
                "why": _why(site, plan),
            })
        while pending:
            put_in_place(pending.pop(0))
    finally:
        # Only after a failure: let the writers finish, then clear up.
        wait([job[0] for job in pending])
        for job in pending:
            if os.path.exists(job[1]): os.unlink(job[1])
        writers.shutdown(wait=True)
    if not stopped:
        for stale in os.listdir(out_dir):
            if is_sheet(stale) and stale not in wanted_files:
                os.remove(os.path.join(out_dir, stale))
        reuse.save()
    atomic_write_json(os.path.join(out_dir, "city_plans.json"), {
        "schema_version": CITY_PLANS_SCHEMA_VERSION, "plans": records})
    return records


#: Sheets finished at once beside the drawing (``build_city_plans``).
SHEET_WRITERS = 3


#: Significant figures a plan reads each measured figure of its site to.
PLAN_FIGURES = 4


def _settled(record: dict) -> dict:
    """``record`` with every measured figure but its position to :data:`PLAN_FIGURES`."""
    return {key: (float(f"{value:.{PLAN_FIGURES}g}")
                  if isinstance(value, float) and key not in ("lat", "lon") else value)
            for key, value in record.items()}


def _why(site: dict, plan: dict) -> str:
    parts = [("capital" if site.get("role") == "capital" else "seat")]
    if plan.get("port"):
        parts.append("a harbour on the " + ("sea" if plan.get("shore_kind") == "sea" else "lake"))
    elif plan.get("shore_kind"):
        parts.append("above the shore")
    if plan.get("river"):
        parts.append("on a river")
    parts.append({
        "grid": "streets on a grid", "rings": "streets in rings",
        "strip": "strung along one street",
    }.get(plan.get("archetype"), "streets grown without a plan"))
    if not plan.get("walled", True):
        parts.append("open, unwalled")
    return ", ".join(parts)


def saved_city_fields(world_dir: str, *, rivers: bool = True) -> Dict[str, np.ndarray]:
    """The few saved fields a plan reads, tolerant of older worlds.

    ``rivers`` adds every drawn river (:func:`saved_drawn_rivers`); a caller
    planning one town adds only the reaches near it instead."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved numerical fields")
    with np.load(path, allow_pickle=False) as saved:
        land = np.asarray(saved["land"], bool)
        zeros = np.zeros(land.shape, dtype=np.float32)

        def take(key: str, dtype, default):
            return np.asarray(saved[key], dtype=dtype) if key in saved.files else default
        config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        fields = {
            "radius_km": float(config.get("radius_km", 6371.0)),
            "land": land,
            "elevation": take("elevation", float, zeros.astype(float)),
            "is_river": take("is_river", bool, np.zeros(land.shape, bool)),
            "lake": take("lake", bool, np.zeros(land.shape, bool)),
            "flow_angle": take("flow_angle_rad", float, None),
            "canopy": take("canopy", float, zeros),
            "realm": take("realm", np.int32, None),
        }
    if rivers:
        fields["river_reaches"] = saved_drawn_rivers(world_dir, fields)
    return fields


def saved_drawn_rivers(world_dir: str, fields: Dict[str, Any],
                       near: Optional[List[tuple]] = None) -> Optional[List[dict]]:
    """A saved world's rivers as the World map's tiles draw them, or None.

    The tiles rebuild every reach's course from the saved graph
    (world/map_tiles.py, world/upsample.py saved_river_reaches); this does
    the same, for the reaches within RIVER_SEARCH_CELLS of the ``near``
    (row, col) cells only when it is given, with the reaches about them
    whose legs set their courses' tangents. None for a world whose graph
    keeps no reaches, which the plans read the river cells of instead.
    """
    from .upsample import saved_river_reaches
    graph = read_json(os.path.join(world_dir, "hydrology_graph.json"), {}) or {}
    raw = [reach for reach in graph.get("river_reaches") or [] if isinstance(reach, dict)]
    if not raw:
        return None
    height, width = np.shape(fields["land"])[:2]
    drawn = drawn_reach_ids(raw, width)
    select = None
    if near is not None:
        wanted = set()
        for reach in raw:
            if reach.get("id") is None or int(reach["id"]) not in drawn:
                continue
            cells = np.asarray(reach.get("cells") or [], dtype=np.int64)
            if not cells.size:
                continue
            rows, cols = np.divmod(cells, width)
            for row, col in near:
                if np.any((np.abs(rows - int(row)) <= RIVER_SEARCH_CELLS)
                          & (np.abs((cols - int(col) + width // 2) % width - width // 2)
                             <= RIVER_SEARCH_CELLS)):
                    wanted.add(int(reach["id"]))
                    break
        by_id = {int(reach["id"]): reach for reach in raw if reach.get("id") is not None}
        # Two reaches out: the ones a near reach continues into, and theirs,
        # whose first and last legs bend the near reach's ends.
        for _ring in range(2):
            for key in list(wanted):
                reach = by_id.get(key) or {}
                wanted.add(int(reach.get("downstream_reach", -1)))
                wanted.update(int(value) for value in reach.get("upstream_reaches") or [])
        wanted.discard(-1)

        def select(reaches):
            return [reach for reach in reaches
                    if reach.get("id") is not None and int(reach["id"]) in wanted]
    radius_km = float(fields.get("radius_km", 6371.0))
    latitude = np.radians(90.0 - (np.arange(height) + 0.5) * (180.0 / height))
    # The grid saved_river_reaches works on, without the sphere a full
    # world.sphere.Grid would build for it.
    grid = SimpleNamespace(
        w=width, h=height, dlat_km=math.pi * radius_km / height,
        dlon_km=np.broadcast_to(np.maximum(2.0 * math.pi * radius_km / width * np.cos(latitude),
                                           1e-6)[:, None], (height, width)))
    return drawn_river_rows(saved_river_reaches(world_dir, grid, select=select), drawn)


def fields_from_objects(land, elev, hydro, canopy, settle, *, radius_km: float) -> dict:
    """The same field set, from the live objects a generation holds."""
    flow = getattr(hydro, "flow_angle_rad", None)
    if flow is None and getattr(hydro, "flow_dir", None) is not None:
        flow = np.asarray(hydro.flow_dir, float) * (math.pi / 4.0)
    reaches = list(getattr(hydro, "river_reaches", None) or [])
    return {
        "radius_km": float(radius_km),
        "land": np.asarray(land, bool),
        "elevation": np.asarray(elev, float),
        "is_river": np.asarray(getattr(hydro, "is_river", np.zeros(np.shape(land), bool)), bool),
        "lake": np.asarray(getattr(hydro, "lake", np.zeros(np.shape(land), bool)), bool),
        "flow_angle": None if flow is None else np.asarray(flow, float),
        "canopy": np.asarray(canopy, float) if canopy is not None else np.zeros(np.shape(land), np.float32),
        "realm": None if settle is None else np.asarray(getattr(settle, "realm", None)),
        # The rivers the maps draw, from the routed reaches and their courses.
        "river_reaches": drawn_river_rows(reaches, drawn_reach_ids(reaches, np.shape(land)[1])),
    }


def render_saved_city_plans(world_dir: str, *,
                            progress_callback: Optional[Callable[[float, str], None]] = None,
                            stop_callback: Optional[Callable[[], bool]] = None,
                            log_callback: Optional[Callable[[str], None]] = None,
                            width_px: int = DEFAULT_WIDTH_PX) -> dict:
    """Draw the plans for a saved world and record them in its summary."""
    summary_path = os.path.join(world_dir, "world_summary.json")
    summary = read_json(summary_path, {}) or {}
    if not summary:
        raise FileNotFoundError("This world has no saved summary")
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    from .manifest import load_manifest
    manifest = load_manifest(world_dir) or {}
    seed = int(manifest.get("seed") or config.get("seed") or 0)
    fields = saved_city_fields(world_dir)
    lore = summary.get("lore") or {}
    records = build_city_plans(
        world_dir, names=summary.get("names") or {},
        cradles=list(summary.get("cradles") or []),
        secondary=list(summary.get("secondary_centres") or []), towns=summary.get("towns") or [],
        realms=list(lore.get("realms") or []),
        fields=fields, seed=seed, width_px=width_px,
        progress=progress_callback, stop=stop_callback)
    if log_callback:
        log_callback(f"drew {len(records)} city plan{'s' if len(records) != 1 else ''}")
    summary["city_plans"] = records
    atomic_write_json(summary_path, summary)
    return {"city_plans": records, "count": len(records)}
