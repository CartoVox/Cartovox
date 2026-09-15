"""Settlement geometry as a virtual-tabletop map: walls, doors and lights.

CartoVox already knows where every building, wall, tower and gate in a
settlement stands, in metres, as typed polygons. A virtual tabletop wants the
same thing under different names: lines that block sight, doors that open in
them, and lights. Emitting that is a translation, not a new model -- which is
why this module contains a coordinate change and four lookup tables rather
than any geometry of its own.

Two formats, because between them they cover the tabletops people actually use:

* **Universal VTT** (`.dd2vtt`/`.uvtt`), the de-facto interchange. Foundry
  imports it through the Universal Battlemap Importer, Roll20 through the
  community importer script, and Fantasy Grounds and Arkenforge read it
  directly. Coordinates are in grid squares.
* **Foundry scene JSON**, which Foundry reads natively with no module at all.
  Coordinates are in pixels.

What is asserted, and what is not
---------------------------------

Walls come from things that are walls: building footprints, town walls, towers,
rock. Fences and animal pens go in the *objects* list instead, because a waist-
high fence stops a cart and not a line of sight. Doors come from gates.

**Lights are only claimed for forges.** A forge is a fire, and the simulation
says so; nothing else in the catalogue is a light source, and a lantern hung on
every door would be decoration invented by the exporter rather than anything
CartoVox knows. The rest is the referee's to place, and the export says as much
rather than guessing.
"""

from __future__ import annotations

import base64
import math
import re
from typing import Any, Dict, Iterable, List, Sequence, Tuple

#: One tabletop square. Five feet is the D&D convention and the default every
#: importer assumes; metres are offered because the settlement engine measures
#: in them and some tables play that way.
GRID_PRESETS_METRES = {"5ft": 1.524, "10ft": 3.048, "1m": 1.0, "2m": 2.0}

DEFAULT_GRID = "5ft"

#: Pixels a tabletop draws per square. 100 is what the importers expect and
#: what Dungeondraft writes.
DEFAULT_PIXELS_PER_GRID = 100

#: Footprints that stop an arrow and a line of sight.
BLOCKING_KINDS = frozenset({
    "house", "temple", "citadel", "hall", "market", "shanty", "windmill",
    "watermill", "granary", "forge", "chapel", "gatehouse", "tower", "wall",
    "rock",
})

#: Blocks a body but not a view: the tabletop keeps these separate so a player
#: can see over a fence they cannot walk through.
OBJECT_KINDS = frozenset({"fence", "pen", "woodpile", "cart", "barrels",
                          "crates", "haystack", "stocks", "grindstone"})

#: A door in a wall.
PORTAL_KINDS = frozenset({"gate"})

#: The only thing in the catalogue that is a fire. See the module docstring.
LIGHT_KINDS = frozenset({"forge"})

#: A forge lights its yard, not the town. Metres, converted to squares below.
FORGE_LIGHT_RADIUS_M = 6.0

#: Warm firelight, RGBA hex as the Universal VTT format writes it.
FORGE_LIGHT_COLOR = "ffb06a40"

MAX_FEATURES = 50_000


def _rings(geometry: Dict[str, Any]) -> List[List[Sequence[float]]]:
    """Every point run in a feature, whatever shape it was stored as."""
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list):
        return []
    if kind == "Polygon":
        return [ring for ring in coordinates if isinstance(ring, list)]
    if kind == "LineString":
        return [coordinates]
    if kind == "MultiPolygon":
        return [ring for polygon in coordinates
                if isinstance(polygon, list) for ring in polygon
                if isinstance(ring, list)]
    if kind == "MultiLineString":
        return [line for line in coordinates if isinstance(line, list)]
    return []


def _points(ring: Iterable[Sequence[float]]) -> List[Tuple[float, float]]:
    out = []
    for point in ring:
        if (isinstance(point, (list, tuple)) and len(point) >= 2
                and all(isinstance(value, (int, float)) for value in point[:2])
                and math.isfinite(point[0]) and math.isfinite(point[1])):
            out.append((float(point[0]), float(point[1])))
    return out


def _features(geojson: Dict[str, Any]) -> List[Dict[str, Any]]:
    if (not isinstance(geojson, dict)
            or geojson.get("type") != "FeatureCollection"
            or not isinstance(geojson.get("features"), list)):
        raise ValueError("Supply CartoVox settlement geometry as a "
                         "GeoJSON FeatureCollection")
    features = geojson["features"]
    if len(features) > MAX_FEATURES:
        raise ValueError(f"A map supports up to {MAX_FEATURES:,} features")
    return [row for row in features if isinstance(row, dict)]


def _kind(feature: Dict[str, Any]) -> str:
    properties = feature.get("properties")
    if not isinstance(properties, dict):
        return ""
    return str(properties.get("kind") or "")


def _extent(features: Sequence[Dict[str, Any]]) -> Tuple[float, float, float, float]:
    xs: List[float] = []
    ys: List[float] = []
    for feature in features:
        for ring in _rings(feature.get("geometry") or {}):
            for x, y in _points(ring):
                xs.append(x)
                ys.append(y)
    if not xs:
        raise ValueError("That settlement has no geometry to export")
    return min(xs), min(ys), max(xs), max(ys)


def _grid_metres(grid: Any) -> float:
    if isinstance(grid, str):
        if grid not in GRID_PRESETS_METRES:
            raise ValueError(
                f"Choose a grid of {', '.join(sorted(GRID_PRESETS_METRES))}")
        return GRID_PRESETS_METRES[grid]
    value = float(grid)
    if not math.isfinite(value) or not 0.1 <= value <= 100.0:
        raise ValueError("A grid square must be between 0.1 and 100 metres")
    return value


def _door_span(ring: Sequence[Tuple[float, float]]
               ) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """The two ends of a door.

    A gate drawn as a line is already its own span. A gate drawn as a footprint
    is spanned across its longest side, which is the opening rather than the
    thickness of the arch.
    """
    if len(ring) == 2:
        return ring[0], ring[1]
    best = (ring[0], ring[1 % len(ring)])
    longest = -1.0
    for start, end in zip(ring, ring[1:]):
        length = math.hypot(end[0] - start[0], end[1] - start[1])
        if length > longest:
            longest, best = length, (start, end)
    return best


def plan(geojson: Dict[str, Any], *, grid: Any = DEFAULT_GRID) -> Dict[str, Any]:
    """What a tabletop would receive, counted before anything is written."""
    features = _features(geojson)
    metres = _grid_metres(grid)
    min_x, min_y, max_x, max_y = _extent(features)
    counts = {"walls": 0, "objects": 0, "doors": 0, "lights": 0}
    for feature in features:
        kind = _kind(feature)
        if kind in BLOCKING_KINDS:
            counts["walls"] += 1
        elif kind in OBJECT_KINDS:
            counts["objects"] += 1
        if kind in PORTAL_KINDS:
            counts["doors"] += 1
        if kind in LIGHT_KINDS:
            counts["lights"] += 1
    squares = [math.ceil((max_x - min_x) / metres),
               math.ceil((max_y - min_y) / metres)]
    notes = []
    # A settlement is as big as it is; a tabletop battlemap usually is not.
    # Saying so beats handing over a map nobody can open and letting them
    # discover it.
    if max(squares) > 200:
        notes.append(
            f"This map is {squares[0]} x {squares[1]} squares, because it "
            "covers the whole settlement and its fields. A ten-foot grid "
            "halves that; most tabletops are happier under 200 squares.")
    return {
        "grid_metres": metres,
        "squares": squares,
        "metres": [round(max_x - min_x, 2), round(max_y - min_y, 2)],
        "counts": counts,
        "notes": notes,
        # Said out loud because the alternative is a referee wondering why a
        # town of two hundred souls came with one light.
        "lighting_note": ("Only forges are exported as lights: they are the "
                          "one thing in a CartoVox settlement that is a fire. "
                          "Everything else is yours to place."),
    }


def _shift(features, metres, min_x, min_y):
    """Translate to a 0,0 origin and scale metres into grid squares."""
    def convert(point):
        return ((point[0] - min_x) / metres, (point[1] - min_y) / metres)
    return convert


def _image_width(image_png: bytes) -> int:
    """The width of a PNG, without decoding the whole thing."""
    from PIL import Image
    import io

    with Image.open(io.BytesIO(image_png)) as handle:
        return int(handle.size[0])


def universal_vtt(geojson: Dict[str, Any], *, grid: Any = DEFAULT_GRID,
                  pixels_per_grid: int = DEFAULT_PIXELS_PER_GRID,
                  image_png: bytes | None = None) -> Dict[str, Any]:
    """A Universal VTT (`.dd2vtt`) document, coordinates in grid squares."""
    features = _features(geojson)
    metres = _grid_metres(grid)
    if not 20 <= int(pixels_per_grid) <= 512:
        raise ValueError("Pixels per grid square must be between 20 and 512")
    min_x, min_y, max_x, max_y = _extent(features)
    convert = _shift(features, metres, min_x, min_y)

    walls: List[List[Dict[str, float]]] = []
    objects: List[List[Dict[str, float]]] = []
    portals: List[Dict[str, Any]] = []
    lights: List[Dict[str, Any]] = []

    for feature in features:
        kind = _kind(feature)
        geometry = feature.get("geometry") or {}
        for ring in _rings(geometry):
            points = _points(ring)
            if len(points) < 2:
                continue
            if kind in PORTAL_KINDS:
                start, end = (convert(p) for p in _door_span(points))
                portals.append({
                    "position": {"x": (start[0] + end[0]) / 2,
                                 "y": (start[1] + end[1]) / 2},
                    "bounds": [{"x": start[0], "y": start[1]},
                               {"x": end[0], "y": end[1]}],
                    "rotation": math.atan2(end[1] - start[1],
                                           end[0] - start[0]),
                    "closed": True,
                    "freestanding": False,
                })
                continue
            line = [{"x": x, "y": y} for x, y in (convert(p) for p in points)]
            if kind in BLOCKING_KINDS:
                walls.append(line)
            elif kind in OBJECT_KINDS:
                objects.append(line)
        if kind in LIGHT_KINDS:
            centre = _centroid(geometry)
            if centre is not None:
                x, y = convert(centre)
                lights.append({
                    "position": {"x": x, "y": y},
                    "range": FORGE_LIGHT_RADIUS_M / metres,
                    "intensity": 1.0,
                    "color": FORGE_LIGHT_COLOR,
                    "shadows": True,
                })

    squares_x = math.ceil((max_x - min_x) / metres)
    squares_y = math.ceil((max_y - min_y) / metres)

    # When an image comes with the map, its own width decides the density.
    # Declaring 100 pixels a square over a 2,048-pixel render of a 436-square
    # village would not misplace a single wall -- both are in grid units -- but
    # it would describe a sharpness the file does not contain, and every
    # importer would upscale to match the claim.
    density = int(pixels_per_grid)
    if image_png:
        density = max(1, round(_image_width(image_png) / max(squares_x, 1)))

    document: Dict[str, Any] = {
        "format": 0.3,
        "resolution": {
            "map_origin": {"x": 0, "y": 0},
            "map_size": {"x": squares_x, "y": squares_y},
            "pixels_per_grid": density,
        },
        "line_of_sight": walls,
        "objects_line_of_sight": objects,
        "portals": portals,
        "environment": {"baked_lighting": True, "ambient_light": "ffffffff"},
        "lights": lights,
    }
    if image_png:
        document["image"] = base64.b64encode(image_png).decode("ascii")
    return document


def _centroid(geometry: Dict[str, Any]) -> Tuple[float, float] | None:
    points = [point for ring in _rings(geometry) for point in _points(ring)]
    if not points:
        return None
    return (sum(p[0] for p in points) / len(points),
            sum(p[1] for p in points) / len(points))


def foundry_scene(geojson: Dict[str, Any], *, name: str = "",
                  grid: Any = DEFAULT_GRID,
                  pixels_per_grid: int = DEFAULT_PIXELS_PER_GRID,
                  background: str = "") -> Dict[str, Any]:
    """A Foundry VTT scene, coordinates in pixels, readable with no module."""
    document = universal_vtt(geojson, grid=grid,
                             pixels_per_grid=pixels_per_grid)
    scale = int(pixels_per_grid)
    squares = document["resolution"]["map_size"]
    metres = _grid_metres(grid)
    # Foundry states grid distance in the table's own units; a metric grid is
    # declared in metres rather than silently converted to feet.
    feet = metres / 0.3048
    metric = abs(metres - round(metres)) < 1e-6 and metres in (1.0, 2.0)

    walls = []
    for line, door in ((document["line_of_sight"], 0),
                       (document["objects_line_of_sight"], 0)):
        for ring in line:
            for start, end in zip(ring, ring[1:]):
                walls.append({
                    "c": [round(start["x"] * scale, 2), round(start["y"] * scale, 2),
                          round(end["x"] * scale, 2), round(end["y"] * scale, 2)],
                    "move": 20, "sense": 20, "sound": 20, "light": 20,
                    "door": door, "ds": 0,
                })
    for portal in document["portals"]:
        first, second = portal["bounds"]
        walls.append({
            "c": [round(first["x"] * scale, 2), round(first["y"] * scale, 2),
                  round(second["x"] * scale, 2), round(second["y"] * scale, 2)],
            "move": 20, "sense": 20, "sound": 20, "light": 20,
            # 1 is an ordinary door; 0 on its state is "closed".
            "door": 1, "ds": 0,
        })

    lights = []
    for light in document["lights"]:
        lights.append({
            "x": round(light["position"]["x"] * scale, 2),
            "y": round(light["position"]["y"] * scale, 2),
            "config": {
                "dim": round(light["range"] * (metres if metric else feet), 2),
                "bright": round(
                    light["range"] * (metres if metric else feet) / 2, 2),
                "color": "#" + FORGE_LIGHT_COLOR[:6],
                "alpha": 0.4,
            },
        })

    return {
        "name": (name or "CartoVox settlement")[:120],
        "width": squares["x"] * scale,
        "height": squares["y"] * scale,
        "padding": 0.0,
        "grid": {"type": 1, "size": scale,
                 "distance": round(metres if metric else feet, 3),
                 "units": "m" if metric else "ft"},
        "background": {"src": background} if background else {},
        "walls": walls,
        "lights": lights,
        "tokenVision": True,
        "globalLight": False,
        "flags": {"cartovox": {"generator": "cartovox-vtt", "version": 1}},
    }


def filename(name: str, kind: str) -> str:
    """A download name a file system and a tabletop will both accept."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "settlement").lower()).strip("-")
    slug = slug[:60] or "settlement"
    return f"{slug}.{'dd2vtt' if kind == 'dd2vtt' else 'json'}"
