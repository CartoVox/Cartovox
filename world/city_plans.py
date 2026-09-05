"""
City plans: a drawn plan of every capital and seat, from the ground it sits on.

The atlas shows where a city is; this shows what it is. Each plan is a
parchment sheet of one settlement -- its walls, gates and streets, the
quarters inside them, the fields and roads outside, the water it was built
against -- drawn at a few kilometres across rather than a few thousand.

Regional terrain comes from the simulated fields. A shore appears only
within the measured extent of the plan; rivers require the city's own cell.
Sub-cell placement is schematic, not surveyed geography. The government decides
whether its streets grew as rings around a square or were laid out on a
grid; its size follows its rank and the suitability of its ground. The
street-level detail below the cell is procedural and seeded from the world,
so the same world always draws the same city and a re-simulation that keeps
the city keeps its plan.
"""

from __future__ import annotations

import math
import os
from typing import Any, Callable, Dict, List, Optional

import numpy as np
from PIL import Image, ImageDraw

from .manifest import atomic_write_json, read_json

CITY_PLANS_DIR = "city_plans"
CITY_PLANS_SCHEMA_VERSION = 2
DEFAULT_WIDTH_PX = 1400
MAX_PLANS = 24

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

# Street pattern by government: a chartered or administered city was laid
# out; a crown or a march grew around its square.
GRIDDED_GOVERNMENTS = (
    "empire", "provincial administration", "admiralty republic",
    "merchant league", "republic", "league", "administration",
)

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


# ---------------------------------------------------------------------------
# Sites: which settlements get a plan, and what the summary knows about them
# ---------------------------------------------------------------------------

def city_sites(names: Dict[str, Any], cradles: List[dict], secondary: List[dict],
               realms: List[dict], realm_grid: Optional[np.ndarray] = None,
               max_plans: int = MAX_PLANS) -> List[dict]:
    """The settlements worth a plan: every capital first, then the seats."""
    city_names = (names or {}).get("cities") or {}
    realm_names = (names or {}).get("realms") or {}
    culture_names = (names or {}).get("cultures") or {}
    realm_by_index = {}
    for index, realm in enumerate(realms or [], 1):
        realm_by_index[index] = realm if isinstance(realm, dict) else {}
    sites: List[dict] = []
    for index, site in enumerate(cradles or [], 1):
        if not isinstance(site, dict):
            continue
        key = f"C{index}"
        realm = realm_by_index.get(index, {})
        sites.append(_site_record(
            key, "capital", site,
            name=city_names.get(key) or realm.get("capital") or f"City {index}",
            realm=realm.get("name") or realm_names.get(key),
            government=realm.get("government_type"),
            culture=realm.get("culture_name") or culture_names.get(key)))
    seats = []
    for index, site in enumerate(secondary or [], 1):
        if not isinstance(site, dict):
            continue
        key = f"s{index}"
        owner = None
        if realm_grid is not None:
            try:
                owner = int(realm_grid[int(site["row"]), int(site["col"])])
            except (KeyError, TypeError, ValueError, IndexError):
                owner = None
        realm = realm_by_index.get(owner + 1, {}) if owner is not None and owner >= 0 else {}
        realm_key = f"C{owner + 1}" if owner is not None and owner >= 0 else None
        seats.append(_site_record(
            key, "seat", site,
            name=city_names.get(key) or f"Seat {index}",
            realm=realm.get("name") or (realm_names.get(realm_key) if realm_key else None),
            government=realm.get("government_type"),
            culture=realm.get("culture_name") or (culture_names.get(realm_key) if realm_key else None)))
    seats.sort(key=lambda row: (-float(row.get("suitability") or 0.0), row["key"]))
    sites.extend(seats)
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
    if river is not None:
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
    gy, gx = np.gradient(win_elev)
    uphill = None
    if abs(gx[1, 1]) + abs(gy[1, 1]) > 1e-6:
        uphill = math.atan2(float(gy[1, 1]), float(gx[1, 1]))
    relief = float(win_elev.max() - win_elev.min())
    canopy = fields.get("canopy")
    forest = float(np.clip(_window(np.asarray(canopy, float), row, col, reach).mean(), 0, 1)) \
        if canopy is not None else 0.0
    biome = str(site.get("biome") or "").lower()
    arid = any(word in biome for word in ("desert", "steppe", "scrub", "savanna", "salt"))
    cold = any(word in biome for word in ("tundra", "ice", "boreal", "polar", "alpine"))
    return {
        "coast": coast,
        "coast_distance_km": site.get("coast_distance_km"),
        "lakeside": lakeside,
        "lake_distance_km": lake_distance,
        "cell_ns_km": cell_ns_km,
        "river": river_here,
        "river_angle": river_angle,
        "uphill": uphill,
        "relief_m": relief,
        "forest": forest,
        "arid": arid,
        "cold": cold,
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


def _street_style(site: dict) -> str:
    government = str(site.get("government") or "").lower()
    return "grid" if any(word in government for word in GRIDDED_GOVERNMENTS) else "rings"


def plan_city(site: dict, context: dict, seed: int) -> dict:
    """Lay the city out: walls, gates, streets, quarters, landmarks, water."""
    rng = np.random.default_rng(_seed_for(seed, site["key"]))
    cx, cy = 0.5, 0.5
    rank = 1.0 if site.get("role") == "capital" else 0.72
    radius = (0.24 + 0.06 * float(np.clip(site.get("suitability", 0.5), 0, 1))) * rank
    radius_km = 3.4 * radius / 0.30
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

    walls = _wobble_polygon(rng, cx, cy, radius, n=18, wobble=0.10, limit=shore_limit)

    # River: a band through the city, bridged where the main streets cross.
    river = None
    if context.get("river"):
        angle = float(context.get("river_angle") or 0.0)
        offset = radius * (rng.random() * 0.5 - 0.25)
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

    plaza_r = radius * 0.11
    style = _street_style(site)
    avenues = [_meander(rng, gate, (cx, cy), amplitude=radius * 0.03, steps=12)
               for gate in gate_points]
    roads = []
    for angle, gate in zip(gates, gate_points):
        far = (cx + math.cos(angle) * 0.85, cy + math.sin(angle) * 0.85)
        roads.append(_meander(rng, gate, far, amplitude=0.04, steps=20))
    rings = []
    if style == "rings":
        for factor in (0.42, 0.72):
            rings.append(_wobble_polygon(rng, cx, cy, radius * factor, n=22, wobble=0.05,
                                         limit=lambda a, f=factor: shore_limit(a) * f / 1.0))
    grid_lines = []
    if style == "grid":
        orient = gates[0] if gates else 0.0
        pitch = radius * 0.19
        for direction in (orient, orient + math.pi / 2):
            ux, uy = math.cos(direction), math.sin(direction)
            nx, ny = -uy, ux
            for k in range(-6, 7):
                if k == 0:
                    continue
                offset = k * pitch
                grid_lines.append([(cx + nx * offset - ux * 1.0, cy + ny * offset - uy * 1.0),
                                   (cx + nx * offset + ux * 1.0, cy + ny * offset + uy * 1.0)])
    lanes = []
    lane_count = int(28 * rank) + 8
    for _ in range(lane_count):
        angle = rng.random() * math.tau
        r0 = radius * (0.16 + rng.random() * 0.55)
        length = radius * (0.12 + rng.random() * 0.25)
        turn = angle + (rng.random() - 0.5) * 1.4
        start = (cx + r0 * math.cos(angle), cy + r0 * math.sin(angle))
        end = (start[0] + length * math.cos(turn), start[1] + length * math.sin(turn))
        lanes.append([start, end])

    # Quarters: the keep on the high side, the temple across the square from
    # it, the harbour on the water, artisans by the river or the busiest gate.
    uphill = context.get("uphill")
    keep_angle = uphill if uphill is not None else (gates[0] + math.pi if gates else math.pi * 1.5)
    if shore_angle is not None and math.cos(keep_angle - shore_angle) > 0.5:
        keep_angle = shore_angle + math.pi
    landmarks = [{"kind": "keep", "angle": keep_angle, "distance": radius * 0.58,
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
    if context.get("forest", 0.0) > 0.45 or not context.get("arid"):
        landmarks.append({"kind": "garden", "angle": temple_angle + math.pi * 0.5,
                          "distance": radius * 0.70, "label": DISTRICT_NAMES["garden"]})

    # Outside the walls: fields along the roads, woods where the canopy is.
    fields = []
    for angle, road in zip(gates, roads):
        for k in range(3):
            along = 0.18 + k * 0.16
            side = rng.choice([-1.0, 1.0])
            fx = cx + math.cos(angle) * (radius + along) + math.cos(angle + math.pi / 2) * side * (0.06 + rng.random() * 0.05)
            fy = cy + math.sin(angle) * (radius + along) + math.sin(angle + math.pi / 2) * side * (0.06 + rng.random() * 0.05)
            fields.append({"x": fx, "y": fy, "size": 0.05 + rng.random() * 0.05,
                           "angle": angle + rng.normal(0, 0.25)})
    woods = []
    forest = float(context.get("forest") or 0.0)
    wood_count = int(forest * 34) + (2 if not context.get("arid") else 0)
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
        "centre": (cx, cy),
        "radius": radius,
        "radius_km": radius_km,
        "walls": walls,
        "gates": gate_points,
        "gate_angles": gates,
        "avenues": avenues,
        "roads": roads,
        "rings": rings,
        "grid_lines": grid_lines,
        "lanes": lanes,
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


def render_city_plan(plan: dict, out_path: str, width_px: int = DEFAULT_WIDTH_PX,
                     seed: int = 0) -> Image.Image:
    """Draw one plan to a PNG sheet and return the image."""
    SS = 2
    W = int(width_px)
    H = int(W * 0.78)
    Wp, Hp = W * SS, H * SS
    rng = np.random.default_rng(_seed_for(seed, plan["key"]) + 17)
    sheet = Image.new("RGB", (Wp, Hp), PAPER)
    # The map field is a square at the left; the cartouche column sits at the
    # right. The field is drawn on its own image so nothing outside the
    # plan -- a road running off the edge, a wood beyond the fields -- can
    # spill into the lettering.
    field = int(Hp * 0.94)
    ox, oy = int(Hp * 0.03), int(Hp * 0.03)
    img = Image.new("RGB", (field, field), PAPER)

    def P(point: tuple) -> tuple:
        return (point[0] * field, point[1] * field)

    def unit(value: float) -> float:
        return value * field

    # Paper tooth.
    tooth = rng.normal(0.0, 1.0, (Hp // 8, Wp // 8))
    tooth = np.asarray(Image.fromarray(np.clip(128 + tooth * 6, 0, 255).astype(np.uint8))
                       .resize((Wp, Hp), Image.BILINEAR), dtype=np.float32)
    arr = np.asarray(sheet).astype(np.float32) * (1.0 + (tooth - 128.0) / 900.0)[..., None]
    sheet = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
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
            d.ellipse([x - r, y - r, x + r, y + r], fill=FOREST, outline=(70, 90, 56))

    # ---- roads beyond the gates ---------------------------------------
    for road in plan.get("roads", []):
        d.line([P(p) for p in road], fill=(*INK_SOFT, 200), width=max(2, int(unit(0.006))), joint="curve")

    # ---- the walled town ----------------------------------------------
    walls = plan["walls"]
    d.polygon([P(p) for p in walls], fill=PAPER_DARK)
    # The town foundation must not cover the river through its streets.
    if plan.get("river"):
        river = plan["river"]
        width = unit(0.028 if plan.get("role") == "capital" else 0.022)
        d.line([P(p) for p in river], fill=WATER_DEEP, width=int(width + 3 * SS), joint="curve")
        d.line([P(p) for p in river], fill=WATER, width=int(width), joint="curve")
    street_w = max(2, int(unit(0.010)))
    lane_w = max(1, int(unit(0.006)))
    for ring in plan.get("rings", []):
        d.line([P(p) for p in ring + ring[:1]], fill=STREET, width=street_w, joint="curve")
    for line in plan.get("grid_lines", []):
        clipped = _clip_to_polygon(line, walls)
        if clipped:
            d.line([P(p) for p in clipped], fill=STREET, width=lane_w)
    for lane in plan.get("lanes", []):
        clipped = _clip_to_polygon(lane, walls)
        if clipped:
            d.line([P(p) for p in clipped], fill=STREET, width=lane_w)
    for avenue in plan.get("avenues", []):
        d.line([P(p) for p in avenue], fill=STREET, width=int(street_w * 1.4), joint="curve")

    # Houses line the streets: small roofs set back from every avenue,
    # ring and lane, inside the walls and off the water and the square.
    def houses_along(line: List[tuple], setback: float, density: float, depth: float) -> None:
        for (x0, y0), (x1, y1) in zip(line[:-1], line[1:]):
            seg = math.hypot(x1 - x0, y1 - y0)
            if seg <= 0:
                continue
            ux, uy = (x1 - x0) / seg, (y1 - y0) / seg
            nx, ny = -uy, ux
            count = max(1, int(seg / (depth * 1.25 * density)))
            for k in range(count):
                t = (k + 0.5) / count
                bx, by = x0 + ux * seg * t, y0 + uy * seg * t
                for side in (-1.0, 1.0):
                    if rng.random() < 0.22:
                        continue
                    hx = bx + nx * side * (setback + depth * 0.5)
                    hy = by + ny * side * (setback + depth * 0.5)
                    if not _point_in_polygon(hx, hy, walls) or _side_of_shore(hx, hy, plan):
                        continue
                    if math.hypot(hx - cx, hy - cy) < plan["plaza_radius"] * 1.15:
                        continue
                    if plan.get("river") and _near_line(hx, hy, plan["river"], 0.024):
                        continue
                    w = depth * (0.7 + rng.random() * 0.8)
                    h = depth * (0.6 + rng.random() * 0.5)
                    corners = [(hx + ux * w / 2 + nx * side * h / 2, hy + uy * w / 2 + ny * side * h / 2),
                               (hx - ux * w / 2 + nx * side * h / 2, hy - uy * w / 2 + ny * side * h / 2),
                               (hx - ux * w / 2 - nx * side * h / 2, hy - uy * w / 2 - ny * side * h / 2),
                               (hx + ux * w / 2 - nx * side * h / 2, hy + uy * w / 2 - ny * side * h / 2)]
                    roof = ROOF if rng.random() > 0.3 else ROOF_DARK
                    d.polygon([P(c) for c in corners], fill=roof, outline=INK)

    for avenue in plan.get("avenues", []):
        houses_along(avenue, setback=0.007, density=1.0, depth=0.016)
    for ring in plan.get("rings", []):
        houses_along(ring + ring[:1], setback=0.006, density=1.1, depth=0.014)
    for line in plan.get("grid_lines", []):
        clipped = _clip_to_polygon(line, walls)
        if clipped:
            houses_along(clipped, setback=0.005, density=1.0, depth=0.014)
    for lane in plan.get("lanes", []):
        clipped = _clip_to_polygon(lane, walls)
        if clipped:
            houses_along(clipped, setback=0.004, density=1.3, depth=0.011)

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
            d.rectangle([x - s, y - s * 0.8, x + s, y + s * 0.8], fill=KEEP, outline=INK, width=SS)
            for tx in (x - s, x + s):
                d.rectangle([tx - s * 0.32, y - s * 1.15, tx + s * 0.32, y + s * 0.8],
                            fill=KEEP, outline=INK, width=SS)
        elif mark["kind"] == "temple":
            d.ellipse([x - s, y - s, x + s, y + s], fill=TEMPLE, outline=INK, width=SS)
            d.line([(x, y - s * 1.6), (x, y - s)], fill=INK, width=SS)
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

    # Walls last, so every gate tower sits on top of the streets.
    wall_w = max(3, int(unit(0.011)))
    d.line([P(p) for p in walls + walls[:1]], fill=WALL, width=wall_w, joint="curve")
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
        box = d.textbbox((0, 0), text, font=label_font, stroke_width=2 * SS)
        tw, th = box[2] - box[0], box[3] - box[1]
        # Try below the mark first, then above, then further out, and give
        # up rather than set one name over another.
        for dy in (unit(0.03), -unit(0.03), unit(0.055), -unit(0.055), unit(0.08)):
            candidate = (x - tw / 2, y + dy - th / 2, x + tw / 2, y + dy + th / 2)
            if candidate[0] < 0 or candidate[2] > field or candidate[1] < 0 or candidate[3] > field:
                continue
            if any(_boxes_touch(candidate, other, unit(0.006)) for other in placed):
                continue
            d.text((x, y + dy), text, font=label_font, fill=INK,
                   anchor="mm", stroke_width=2 * SS, stroke_fill=PAPER_DARK)
            placed.append(candidate)
            break
    # North arrow in the field's top-right corner, on a paper roundel.
    n = unit(0.03)
    nx_, ny_ = field - unit(0.06), unit(0.065)
    d.ellipse([nx_ - n * 1.5, ny_ - n * 1.5, nx_ + n * 1.5, ny_ + n * 1.5], fill=(*PAPER, 225), outline=INK, width=SS)
    d.polygon([(nx_, ny_ - n), (nx_ - n * 0.35, ny_ + n * 0.5), (nx_, ny_ + n * 0.2), (nx_ + n * 0.35, ny_ + n * 0.5)],
              fill=INK)
    d.text((nx_, ny_ - n - int(Hp * 0.004)), "N", font=_font(max(11, int(Wp * 0.0135)), "italic"),
           fill=INK, anchor="mb")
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
        d.text((col_x, y), line, font=title_font, fill=INK, anchor="la")
        y += int(title_font.size * 1.15)
    y += int(Wp * 0.012)
    role = "capital of " + plan["realm"] if plan.get("realm") and plan.get("role") == "capital" \
        else ("a seat of " + plan["realm"] if plan.get("realm") else "a city")
    for line in _wrap(role, sub_font, col_w, d):
        d.text((col_x, y), line, font=sub_font, fill=INK_SOFT, anchor="la")
        y += int(Wp * 0.018)
    y += int(Wp * 0.012)
    facts = [f"Streets: {'laid out on a grid' if plan['style'] == 'grid' else 'grown in rings about the square'}"]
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
    if plan.get("arid"):
        facts.append("Dry country: few woods beyond the fields")
    elif plan.get("cold"):
        facts.append("Cold country: the woods press close")
    for fact in facts:
        for line in _wrap(fact, body_font, col_w, d):
            d.text((col_x, y), line, font=body_font, fill=INK, anchor="la")
            y += int(Wp * 0.018)
        y += int(Wp * 0.006)
    # Quarter key.
    y += int(Wp * 0.012)
    d.text((col_x, y), "QUARTERS", font=sub_font, fill=INK_SOFT, anchor="la")
    y += int(Wp * 0.022)
    for mark in plan.get("landmarks", []):
        d.text((col_x, y), "· " + mark["label"], font=body_font, fill=INK, anchor="la")
        y += int(Wp * 0.018)
    # Scale bar: the walled radius is a known number of kilometres.
    px_per_km = field * radius / plan["radius_km"]
    bar_km = 1.0 if plan["radius_km"] < 2.6 else 2.0
    bar_px = px_per_km * bar_km
    bx0 = col_x
    by0 = Hp - int(Hp * 0.07)
    d.rectangle([bx0, by0, bx0 + bar_px, by0 + int(Hp * 0.008)], fill=INK)
    d.rectangle([bx0 + bar_px / 2, by0, bx0 + bar_px, by0 + int(Hp * 0.008)], fill=PAPER, outline=INK, width=SS)
    d.text((bx0, by0 - int(Hp * 0.006)), "0", font=body_font, fill=INK, anchor="lb")
    d.text((bx0 + bar_px, by0 - int(Hp * 0.006)), f"{bar_km:g} km", font=body_font, fill=INK, anchor="rb")
    d.text((col_x, by0 + int(Hp * 0.025)), "Local detail is schematic",
           font=body_font, fill=INK_SOFT, anchor="lt")
    # Frame.
    pad = max(4, int(Wp * 0.008))
    d.rectangle([0, 0, Wp - 1, Hp - 1], outline=(96, 78, 54), width=pad)
    d.rectangle([pad, pad, Wp - pad - 1, Hp - pad - 1], outline=INK, width=max(1, pad // 4))

    out = sheet.resize((W, H), Image.LANCZOS)
    out.save(out_path)
    return out


def _fit_title(text: str, size: int, width: float, d: ImageDraw.ImageDraw):
    """The display face at the largest size that fits the column, in one line
    or two. Shrinks by steps to two thirds of the asked size first; only a
    name that still overflows is wrapped."""
    floor = max(12, int(size * 0.66))
    for candidate in range(int(size), floor - 1, -1):
        font = _font(candidate, "display")
        if d.textlength(text, font=font) <= width:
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
            fits = d.textlength(trial, font=font) <= width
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


def _near_line(x: float, y: float, line: List[tuple], tolerance: float) -> bool:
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
                     stop: Optional[Callable[[], bool]] = None) -> List[dict]:
    """Draw a plan for every capital and seat; return the records saved."""
    out_dir = os.path.join(world_dir, CITY_PLANS_DIR)
    os.makedirs(out_dir, exist_ok=True)
    for stale in os.listdir(out_dir):
        if stale.endswith(".png"):
            os.remove(os.path.join(out_dir, stale))
    sites = city_sites(names, cradles, secondary, realms, fields.get("realm"), max_plans)
    records: List[dict] = []
    for index, site in enumerate(sites):
        if stop is not None and stop():
            break
        if progress is not None:
            progress(index / max(1, len(sites)),
                     f"Drawing city plans — {index + 1} of {len(sites)}, {site['name']}")
        context = terrain_context(site, fields)
        plan = plan_city(site, context, seed)
        filename = f"{site['key']}-{_slug(site['name'], site['key'].lower())}.png"
        path = os.path.join(out_dir, filename)
        render_city_plan(plan, path, width_px=width_px, seed=seed)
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
            "port": bool(plan["port"]),
            "river": bool(plan.get("river")),
            "shore": plan.get("shore_kind"),
            "style": plan["style"],
            "radius_km": round(float(plan["radius_km"]), 2),
            "shore_distance_km": plan.get("shore_distance_km"),
            "world_cell_ns_km": context.get("cell_ns_km"),
            "quarters": [mark["label"] for mark in plan["landmarks"]],
            "why": _why(site, plan),
        })
    atomic_write_json(os.path.join(out_dir, "city_plans.json"), {
        "schema_version": CITY_PLANS_SCHEMA_VERSION, "plans": records})
    return records


def _why(site: dict, plan: dict) -> str:
    parts = [("capital" if site.get("role") == "capital" else "seat")]
    if plan.get("port"):
        parts.append("a harbour on the " + ("sea" if plan.get("shore_kind") == "sea" else "lake"))
    elif plan.get("shore_kind"):
        parts.append("above the shore")
    if plan.get("river"):
        parts.append("on a river")
    parts.append("streets " + ("on a grid" if plan["style"] == "grid" else "in rings"))
    return ", ".join(parts)


def saved_city_fields(world_dir: str) -> Dict[str, np.ndarray]:
    """The few saved fields a plan reads, tolerant of older worlds."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved numerical fields")
    with np.load(path, allow_pickle=False) as saved:
        land = np.asarray(saved["land"], bool)
        zeros = np.zeros(land.shape, dtype=np.float32)

        def take(key: str, dtype, default):
            return np.asarray(saved[key], dtype=dtype) if key in saved.files else default
        config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        return {
            "radius_km": float(config.get("radius_km", 6371.0)),
            "land": land,
            "elevation": take("elevation", float, zeros.astype(float)),
            "is_river": take("is_river", bool, np.zeros(land.shape, bool)),
            "lake": take("lake", bool, np.zeros(land.shape, bool)),
            "flow_angle": take("flow_angle_rad", float, None),
            "canopy": take("canopy", float, zeros),
            "realm": take("realm", np.int32, None),
        }


def fields_from_objects(land, elev, hydro, canopy, settle, *, radius_km: float) -> dict:
    """The same field set, from the live objects a generation holds."""
    flow = getattr(hydro, "flow_angle_rad", None)
    if flow is None and getattr(hydro, "flow_dir", None) is not None:
        flow = np.asarray(hydro.flow_dir, float) * (math.pi / 4.0)
    return {
        "radius_km": float(radius_km),
        "land": np.asarray(land, bool),
        "elevation": np.asarray(elev, float),
        "is_river": np.asarray(getattr(hydro, "is_river", np.zeros(np.shape(land), bool)), bool),
        "lake": np.asarray(getattr(hydro, "lake", np.zeros(np.shape(land), bool)), bool),
        "flow_angle": None if flow is None else np.asarray(flow, float),
        "canopy": np.asarray(canopy, float) if canopy is not None else np.zeros(np.shape(land), np.float32),
        "realm": None if settle is None else np.asarray(getattr(settle, "realm", None)),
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
        secondary=list(summary.get("secondary_centres") or []),
        realms=list(lore.get("realms") or []),
        fields=fields, seed=seed, width_px=width_px,
        progress=progress_callback, stop=stop_callback)
    if log_callback:
        log_callback(f"drew {len(records)} city plan{'s' if len(records) != 1 else ''}")
    summary["city_plans"] = records
    atomic_write_json(summary_path, summary)
    return {"city_plans": records, "count": len(records)}
