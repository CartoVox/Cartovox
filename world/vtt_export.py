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
    "rock", "keep", "barracks", "stable", "kitchen",
})

#: Blocks a body but not a view: the tabletop keeps these separate so a player
#: can see over a fence they cannot walk through.
OBJECT_KINDS = frozenset({"fence", "pen", "woodpile", "cart", "barrels",
                          "crates", "haystack", "stocks", "grindstone"})

#: A door in a wall: a settlement's gates, and the doors placed in a scene.
PORTAL_KINDS = frozenset({"gate", "door"})

#: A scene door's state as Foundry stores it on a door wall: the door type
#: (1 an ordinary door, 2 a secret one) and its state (0 closed, 1 open,
#: 2 locked).
FOUNDRY_DOORS = {"closed": (1, 0), "open": (1, 1), "locked": (1, 2), "secret": (2, 0)}

#: The only thing in the catalogue that is a fire. See the module docstring.
LIGHT_KINDS = frozenset({"forge"})

#: A forge lights its yard, not the town. Metres, converted to squares below.
FORGE_LIGHT_RADIUS_M = 6.0

#: Warm firelight, RGBA hex as the Universal VTT format writes it.
FORGE_LIGHT_COLOR = "ffb06a40"

MAX_FEATURES = 50_000

#: A scene shape at least this tall, in metres, blocks sight: eye height. A
#: lower one (a table, a low wall, a hedge) blocks a body and not a view, so it
#: goes with the tabletop's objects, like a settlement's fences.
EYE_LEVEL_M = 1.5

#: Ground that slows a walker, as Foundry V13's difficult terrain: a Region
#: with the ``modifyMovementCost`` behaviour, costing this many times as
#: much to cross on foot (the D&D convention every system Foundry runs uses).
DIFFICULT_COST = 2

#: The scene textures that are difficult ground (web/scene-textures.js asset ids).
DIFFICULT_TEXTURES = {"scene-texture-water": "water", "scene-texture-deep-water": "water"}

#: The area kinds that are difficult ground, by the fill the Area-is menu
#: gives them (web/render-objects.js AREA_KINDS).
DIFFICULT_FILLS = {"#8cb7c2": "water", "#4f7f95": "water", "#6f5a43": "mud"}

#: An area named for difficult ground, in any of these words, is difficult
#: whatever it is painted with: naming an area "Undergrowth" or "Deep snow"
#: is how an author marks it.
DIFFICULT_WORDS = re.compile(
    r"\b(water|shallows?|ford|pools?|mud|bog|marsh|swamp|mire|rubble|scree|debris|undergrowth|"
    r"brambles?|briars?|thickets?|brush|webs?|snow|ice|difficult)\b", re.I)

#: Stamps that stand for difficult ground under their own footprint.
DIFFICULT_STAMPS = {"rubble": "rubble", "web": "webs", "bush": "undergrowth", "marsh_reeds": "marsh"}

#: Area names that only say what the floor is made of: an area with one of
#: these names is floor, not a named place, and is not exported as a Region.
FLOOR_NAMES = frozenset({
    "freeform polygon", "rectangle", "ellipse", "stone floor", "cobbled ground", "wooden floor",
    "grass", "dirt", "sand", "plain area", "room floor", "solid rock", "cobbles", "flagstones",
    "planks"})

#: Region colours in Foundry's region list: water, other difficult ground, a named area.
REGION_COLOURS = {"water": "#3f7fa8", "difficult": "#a0722d", "named": "#7a6f9b"}

MAX_REGIONS = 200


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
                  image_png: bytes | None = None, extent=None,
                  lights_m: Sequence[Dict[str, Any]] = ()) -> Dict[str, Any]:
    """A Universal VTT (`.dd2vtt`) document, coordinates in grid squares.

    ``extent`` fixes the map to a sheet rather than to the geometry's own
    bounds (a scene is its whole canvas, walls or not); ``lights_m`` are lights
    the caller knows, in metres, beside the forges a settlement carries.
    """
    features = _features(geojson)
    metres = _grid_metres(grid)
    if not 20 <= int(pixels_per_grid) <= 512:
        raise ValueError("Pixels per grid square must be between 20 and 512")
    min_x, min_y, max_x, max_y = extent if extent is not None else _extent(features)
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
                state = str((feature.get("properties") or {}).get("door_state") or "closed")
                portals.append({
                    "position": {"x": (start[0] + end[0]) / 2,
                                 "y": (start[1] + end[1]) / 2},
                    "bounds": [{"x": start[0], "y": start[1]},
                               {"x": end[0], "y": end[1]}],
                    "rotation": math.atan2(end[1] - start[1],
                                           end[0] - start[0]),
                    "closed": state != "open",
                    "freestanding": False,
                    # Not a Universal VTT field; the Foundry scene below reads
                    # it, and importers ignore keys they do not know.
                    "state": state if state in FOUNDRY_DOORS else "closed",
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
    for light in lights_m:
        x, y = convert((light["x"], light["y"]))
        lights.append({
            "position": {"x": x, "y": y},
            "range": float(light["radius_m"]) / metres,
            "intensity": float(light.get("intensity", 1.0)),
            # Universal VTT writes colours alpha first.
            "color": "ff" + str(light["color"]).lstrip("#").lower(),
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
                  background: str = "", extent=None,
                  lights_m: Sequence[Dict[str, Any]] = (), table=None,
                  pins: Sequence[Dict[str, Any]] = (),
                  regions_m: Sequence[Dict[str, Any]] = ()) -> Dict[str, Any]:
    """A Foundry VTT scene, coordinates in pixels, readable with no module.

    ``table`` is a callable given the scene's width, height, square size in
    pixels and the units one square stands for, answering the tabletop's
    tokens, measured templates, drawings, pinned notes and the Regions of
    its marked areas (world/tabletop.py foundry_pieces).
    ``pins`` are the scene's hotspots (``label``, ``x`` and ``y`` in percent
    of the sheet, ``text``): each becomes a map note under its label. A scene
    file carries no journal of its own, so what the hotspot leads to is kept
    in the note's flags for the game master to link to a journal in Foundry.
    ``regions_m`` are the scene's areas in metres (``scene_regions``); they
    become Regions, difficult ground with its movement cost.
    """
    document = universal_vtt(geojson, grid=grid,
                             pixels_per_grid=pixels_per_grid, extent=extent,
                             lights_m=lights_m)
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
        door, state = FOUNDRY_DOORS[portal.get("state", "closed")]
        walls.append({
            "c": [round(first["x"] * scale, 2), round(first["y"] * scale, 2),
                  round(second["x"] * scale, 2), round(second["y"] * scale, 2)],
            "move": 20, "sense": 20, "sound": 20, "light": 20,
            "door": door, "ds": state,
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
                # The Universal VTT colour is alpha first; Foundry wants RGB.
                "color": "#" + light["color"][2:8],
                "alpha": 0.4,
            },
        })

    pieces = table(squares["x"] * scale, squares["y"] * scale, scale,
                   round(metres if metric else feet, 3)) if table else {}
    width, height = squares["x"] * scale, squares["y"] * scale
    notes = [{
        "x": round(min(width - 1, pin["x"] / 100 * width), 2),
        "y": round(min(height - 1, pin["y"] / 100 * height), 2),
        "text": str(pin["label"])[:80], "entryId": None,
        "texture": {"src": "icons/svg/book.svg"}, "iconSize": 32, "fontSize": 24,
        "flags": {"cartovox": {"hotspot": pin.get("id", ""), "leads_to": str(pin.get("text") or ""),
                               **({"body": str(pin["body"])} if pin.get("body") else {}),
                               **({"shown": True} if pin.get("shown") else {})}},
    } for pin in [*pins, *pieces.get("notes", [])]]
    origin = extent if extent is not None else _extent(_features(geojson))
    regions = foundry_regions(regions_m, _shift(None, metres, origin[0], origin[1]), scale, width, height)
    regions += pieces.get("regions", [])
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
        "tokens": pieces.get("tokens", []),
        "templates": pieces.get("templates", []),
        "drawings": pieces.get("drawings", []),
        "notes": notes,
        "regions": regions,
        "tokenVision": True,
        "globalLight": False,
        "flags": {"cartovox": {"generator": "cartovox-vtt", "version": 1}},
    }


def scene_features(appearance: Dict[str, Any]):
    """A scene's walls, low obstacles and lights, in metres from its top left.

    A scene says nothing about walls, but it does say how tall its shapes are
    (the heights its sun casts shadows from). A shape at least eye height
    blocks sight; a lower one blocks movement only; a flat one is floor and is
    not exported. Paths are walls along their line, polygons along their
    outline, and anything else along its footprint. Lights are the scene's own
    lamps, when its lighting is on. Returns the features, the sheet's extent,
    one grid square in metres, and the lights.
    """
    from .map_objects import effective, geometry, transform_points
    from .map_scene import ratio
    from .scene_height import metres_per_unit

    scene = appearance["scene"]
    across, down = ratio(scene["canvas"])
    unit_m = metres_per_unit(scene)
    square_m = float(scene["cell_size"]) * unit_m
    width_m = float(scene["columns"]) * square_m
    height_m = width_m * down / across
    width, height = 1000.0, 1000.0 * down / across

    def metres(points):
        return [[float(px) / width * width_m, float(py) / height * height_m] for px, py in points]

    from .map_objects import DOOR_SPAN
    features: List[Dict[str, Any]] = []
    for raw in appearance.get("objects") or []:
        # A tabletop map is one floor, the one the scene shows: an object on
        # another floor is not visible here (map_objects.effective).
        item = effective(raw, appearance)
        if item["visible"] and item["kind"] == "door":
            # A door is exported however tall it is drawn: it is the opening
            # in a wall, along its leaf, in the state the author set.
            features.append({"type": "Feature",
                             "geometry": {"type": "LineString", "coordinates": metres(
                                 transform_points(item, DOOR_SPAN, width, height))},
                             "properties": {"kind": "door", "name": item.get("name", ""),
                                            "door_state": item.get("door_state", "closed")}})
            continue
        tall_m = float(item.get("height") or 0.0) * unit_m
        if not item["visible"] or tall_m <= 0:
            continue
        kind = "wall" if tall_m >= EYE_LEVEL_M else "fence"
        if item["kind"] == "art":
            # Artwork has no outline of its own; its footprint stands for it.
            corners = metres(transform_points(item, [[-1, -1], [1, -1], [1, 1], [-1, 1]], width, height))
            runs = [corners + [corners[0]]]
        else:
            # Every drawn line of the shape, a symbol's included: a straight
            # line stands along itself, not as the square it would fill.
            runs = []
            for points, spec in geometry(item, width, height):
                ring = metres(points)
                if spec.get("closed") and ring:
                    ring.append(ring[0])
                runs.append(ring)
        for ring in runs:
            if len(ring) >= 2:
                features.append({"type": "Feature",
                                 "geometry": {"type": "LineString", "coordinates": ring},
                                 "properties": {"kind": kind, "name": item.get("name", ""),
                                                "height_m": round(tall_m, 2)}})
    lights = []
    lighting = appearance.get("lighting") or {}
    if lighting.get("enabled"):
        for light in lighting.get("lights") or []:
            lights.append({"x": float(light["x"]) / 100 * width_m, "y": float(light["y"]) / 100 * height_m,
                           "radius_m": float(light["radius"]) / 100 * width_m,
                           "color": light["color"], "intensity": float(light.get("intensity", 1.0))})
    return ({"type": "FeatureCollection", "features": features},
            (0.0, 0.0, width_m, height_m), square_m, lights)


def _sheet(appearance: Dict[str, Any]):
    """A scene's sheet: its editor units across and down, and its metres."""
    from .map_scene import ratio
    from .scene_height import metres_per_unit

    scene = appearance["scene"]
    across, down = ratio(scene["canvas"])
    square_m = float(scene["cell_size"]) * metres_per_unit(scene)
    width_m = float(scene["columns"]) * square_m
    return 1000.0, 1000.0 * down / across, width_m, width_m * down / across


def scene_regions(appearance: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A scene's difficult ground and named areas, in metres from its top left.

    Each is ``{"name", "terrain", "cost", "points"}``: ``cost`` is
    ``DIFFICULT_COST`` for ground that slows a walker (water, mud, rubble,
    undergrowth, snow, by texture, area kind, stamp or name) and 1 for an area
    the author named that is none of those. Floors (an area called only what
    it is made of) and the room tool's floors are left out; the room key
    (world/room_key.py) names rooms itself. Only the floor the scene shows is
    read, as ``scene_features``.
    """
    from .map_objects import SYMBOLS, effective, geometry, transform_points

    labels = {str(row["label"]).lower() for row in SYMBOLS.values()}
    width, height, width_m, height_m = _sheet(appearance)

    def metres(points):
        return [[float(px) / width * width_m, float(py) / height * height_m] for px, py in points]

    regions: List[Dict[str, Any]] = []
    for raw in appearance.get("objects") or []:
        if len(regions) >= MAX_REGIONS:
            break
        item = effective(raw, appearance)
        if not item["visible"] or str(item.get("id", "")).startswith("roomfloor-"):
            continue
        name = str(item.get("name") or "").strip()
        if item["kind"] in DIFFICULT_STAMPS:
            ring = metres(transform_points(item, [[-1, -1], [1, -1], [1, 1], [-1, 1]], width, height))
            regions.append({"name": name or DIFFICULT_STAMPS[item["kind"]].capitalize(),
                            "terrain": DIFFICULT_STAMPS[item["kind"]], "cost": DIFFICULT_COST, "points": ring})
            continue
        if item["kind"] not in ("polygon", "rectangle", "ellipse"):
            continue
        terrain = (DIFFICULT_TEXTURES.get(item.get("texture") or "")
                   or DIFFICULT_FILLS.get(str(item.get("fill") or "").lower()))
        if not terrain:
            found = DIFFICULT_WORDS.search(name)
            terrain = found.group(1).lower() if found else ""
        # A named area is flat ground the author named: a tall shape is a
        # wall or a table, and a shape still called what it was drawn as
        # (a symbol's own label) was never named.
        if not terrain and (not name or name.lower() in FLOOR_NAMES or float(item.get("height") or 0) > 0
                            or name.lower() in labels):
            continue
        for points, _spec in geometry(item, width, height):
            ring = metres(points)
            if len(ring) >= 3:
                regions.append({"name": name or terrain.capitalize(), "terrain": terrain,
                                "cost": DIFFICULT_COST if terrain else 1, "points": ring})
    return regions[:MAX_REGIONS]


def foundry_regions(regions_m: Sequence[Dict[str, Any]], convert, scale: float,
                    width: float, height: float) -> List[Dict[str, Any]]:
    """Scene areas as Foundry Region documents, in the scene's pixels.

    Difficult ground carries Foundry V13's ``modifyMovementCost`` behaviour;
    the CartoVox importer leaves a behaviour out on a Foundry that does not
    know it (assets/foundry/importer.js), so the areas still arrive as
    Regions there. ``convert`` takes metres to grid squares, as in
    ``universal_vtt``.
    """
    out = []
    for region in regions_m:
        flat: List[float] = []
        for point in region["points"]:
            x, y = convert(point)
            flat += [round(min(width, max(0.0, x * scale)), 2), round(min(height, max(0.0, y * scale)), 2)]
        if len(flat) < 6:
            continue
        difficult = region["cost"] > 1
        colour = REGION_COLOURS["water" if region["terrain"] == "water" else "difficult" if difficult else "named"]
        behaviours = [{
            "name": "Difficult terrain", "type": "modifyMovementCost", "disabled": False,
            "system": {"difficulties": {"walk": region["cost"], "crawl": region["cost"]}},
        }] if difficult else []
        out.append({
            "name": str(region["name"])[:80], "color": colour,
            "shapes": [{"type": "polygon", "points": flat, "hole": False}],
            "elevation": {"bottom": None, "top": None},
            "behaviors": behaviours, "visibility": 0, "locked": False,
            "flags": {"cartovox": {"terrain": region["terrain"], "movement_cost": region["cost"]}},
        })
    return out


def for_foundry_v12(document: Dict[str, Any]) -> Dict[str, Any]:
    """The same Foundry scene, readable by Foundry V12 as well.

    V12 has Regions but not the movement-cost behaviour V13 added, and
    refuses a scene naming a behaviour it does not know. The Regions keep
    their shapes and names; the cost stays in each Region's flags.
    """
    regions = [{**region, "behaviors": [row for row in region.get("behaviors") or []
                                        if row.get("type") != "modifyMovementCost"]}
               for region in document.get("regions") or []]
    return {**document, "regions": regions}


#: Stamps that are a fire, and flicker in an animated battle map.
FLAME_STAMPS = {"brazier": "#ffb060", "campfire": "#ff9a40", "fireplace": "#ffa850"}


def scene_motion(appearance: Dict[str, Any], regions=None) -> Dict[str, Any]:
    """What moves in an animated battle map (web/scene-animate.js), in
    percent of the sheet: each lamp of the scene's lighting when it is on and
    each fire stamp (``flames``, with a radius in percent of the width), and
    the outline of each water area (``water``)."""
    from .map_objects import effective

    _width, _height, width_m, height_m = _sheet(appearance)
    flames = []
    lighting = appearance.get("lighting") or {}
    if lighting.get("enabled"):
        for light in lighting.get("lights") or []:
            flames.append({"x": round(float(light["x"]), 3), "y": round(float(light["y"]), 3),
                           "radius": round(float(light["radius"]), 3), "color": light["color"],
                           "intensity": float(light.get("intensity", 1.0))})
    cell = 100.0 / float(appearance["scene"]["columns"])
    for raw in appearance.get("objects") or []:
        item = effective(raw, appearance)
        if item["visible"] and item["kind"] in FLAME_STAMPS:
            flames.append({"x": round(float(item["x"]), 3), "y": round(float(item["y"]), 3),
                           "radius": round(cell * 2.5, 3), "color": FLAME_STAMPS[item["kind"]], "intensity": 0.8})
    water = [[[round(x / width_m * 100, 3), round(y / height_m * 100, 3)] for x, y in row["points"]]
             for row in (scene_regions(appearance) if regions is None else regions) if row["terrain"] == "water"]
    return {"flames": flames[:200], "water": water[:200]}


def scene_plan(appearance: Dict[str, Any]) -> Dict[str, Any]:
    """What a tabletop would receive from a scene, counted before it is written."""
    geojson, extent, square_m, lights = scene_features(appearance)
    kinds = [feature["properties"]["kind"] for feature in geojson["features"]]
    regions = scene_regions(appearance)
    return {
        "grid_metres": round(square_m, 4),
        # A square grid's columns × rows name a tabletop picture
        # (scene-studio.js); a hex or gridless scene's squares only count.
        "grid": appearance["scene"].get("grid", "square"),
        "squares": [math.ceil(round(extent[2] / square_m, 6)), math.ceil(round(extent[3] / square_m, 6))],
        "counts": {"walls": kinds.count("wall"), "objects": kinds.count("fence"),
                   "doors": kinds.count("door"), "lights": len(lights),
                   "difficult": sum(row["cost"] > 1 for row in regions),
                   "areas": sum(row["cost"] == 1 for row in regions)},
        "animate": scene_motion(appearance, regions),
        "note": ("Shapes with a height of at least 1.5 m block sight; lower ones block movement "
                 "only; flat shapes are floor. Give a shape a height in the scene editor to make "
                 "it a wall. Place a Door across each opening you leave in a wall; it is "
                 "exported closed, open, locked or secret, as you set it. In Foundry, water, mud, "
                 "rubble, webs, bushes and areas named for undergrowth, snow or the like are difficult "
                 "terrain, and other named areas are plain Regions."),
    }


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "settlement").lower()).strip("-")
    return slug[:60] or "settlement"


def filename(name: str, kind: str) -> str:
    """A download name a file system and a tabletop will both accept."""
    ending = {"atlas": "atlas-collection.zip", "dd2vtt": "dd2vtt", "foundry_zip": "foundry.zip",
              "floors_zip": "floors.zip", "fgu": "fgu.mod", "owlbear": "owlbear.zip",
              "roll20": "roll20.zip"}.get(kind, "json")
    return f"{_slug(name)}.{ending}"


def floors(appearance: Dict[str, Any]) -> List[int]:
    """The floors a scene has: every drawing layer's, and the one it shows."""
    levels = {int(layer.get("level", 0)) for layer in appearance.get("object_layers") or []}
    return sorted(levels | {int(appearance["scene"].get("level", 0))})


def every_floor(appearance: Dict[str, Any], picture, name: str = "",
                pixels_per_grid: int = DEFAULT_PIXELS_PER_GRID, doors=None, notes=None) -> bytes:
    """One Universal VTT map per floor of a scene, in one ZIP.

    A tabletop map is one floor (``scene_features`` reads the floor the scene
    shows), so each floor is read with the scene showing it, and drawn by
    ``picture(level)``, which answers that floor's PNG. Files are named for
    the floor: ``-cellar-1``, ``-ground``, ``-floor-1`` and so on.
    ``doors(level, appearance)``, when given, answers that floor's
    appearance with its doors as the table left them. ``notes(level,
    map_size)``, when given, answers that floor's table notes (or None),
    kept as a ``.notes.json`` beside the floor's map.
    """
    import io
    import json
    import zipfile

    slug = _slug(name)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for level in floors(appearance):
            shown = {**appearance, "scene": {**appearance["scene"], "level": level}}
            if doors is not None:
                shown = doors(level, shown)
            geojson, extent, grid, lights = scene_features(shown)
            document = universal_vtt(geojson, grid=grid, pixels_per_grid=pixels_per_grid,
                                     image_png=picture(level), extent=extent, lights_m=lights)
            label = "ground" if level == 0 else f"floor-{level}" if level > 0 else f"cellar-{-level}"
            archive.writestr(f"{slug}-{label}.dd2vtt", json.dumps(document, ensure_ascii=False, allow_nan=False))
            pinned = notes(level, document["resolution"]["map_size"]) if notes is not None else None
            if pinned:
                archive.writestr(f"{slug}-{label}.notes.json", json.dumps(pinned, ensure_ascii=False, indent=1))
    return buffer.getvalue()


def foundry_bundle(document: Dict[str, Any], image_png: bytes, name: str = "",
                   identity: str = "", video: bytes | None = None) -> bytes:
    """A Foundry module holding one scene and its picture, in one ZIP.

    The ZIP's one folder is the module: unzipped into Foundry's
    ``Data/modules``, it appears in the world's module list, and once it is
    enabled the game master imports the scene from Module Settings, with its
    background, walls, doors, lights, tokens, areas, Regions and map notes in place and
    nothing to place by hand. The importer is the world module's
    (``assets/foundry/importer.js``, world/foundry_module.py), so a scene
    imports the way a world's maps do: GM only, and a retry keeps Foundry
    edits. Each hotspot's note opens a journal saying where it leads.
    ``identity`` (the scene's library id) keeps the module's id stable across
    exports of one scene, so a re-export updates the same module folder.
    ``video`` is an animated battle map (WebM, web/scene-animate.js): it
    becomes the scene's background, and the picture stays as its thumbnail.
    """
    import hashlib
    import io
    import json
    import zipfile

    from .foundry_module import _journal, _text

    slug = _slug(name or document.get("name") or "")
    title = str(document.get("name") or "CartoVox scene")
    module_id = "cartovox-scene-" + hashlib.sha256((identity or slug).encode()).hexdigest()[:16]
    picture = f"maps/{slug}-{hashlib.sha256(image_png).hexdigest()[:8]}.png"
    movie = f"maps/{slug}-{hashlib.sha256(video).hexdigest()[:8]}.webm" if video else ""
    scene = {key: value for key, value in document.items() if key != "notes"}
    scene.update(_id=hashlib.sha256((module_id + ":scene").encode()).hexdigest()[:16],
                 background={"src": f"modules/{module_id}/{movie or picture}"},
                 active=False, navigation=False, ownership={"default": 0})
    if movie:
        scene["thumb"] = f"modules/{module_id}/{picture}"
    journals = [_journal("scene", title, "<p>Encounter map from CartoVox.</p>")]
    notes = []
    for index, note in enumerate(document.get("notes") or []):
        flags = (note.get("flags") or {}).get("cartovox") or {}
        key = "hotspot:" + str(flags.get("hotspot") or index)
        if any(row["key"] == key for row in journals):
            key += f"-{index}"
        leads = flags.get("leads_to") or ""
        if str(flags.get("hotspot") or "").startswith("table-note-"):
            # A note pinned on the tabletop: what it says, open to the
            # players once the game master has shown it to them.
            page = "".join("<p>" + _text(part) + "</p>" for part in str(flags.get("body") or "").split("\n\n")
                           if part.strip()) or "<p></p>"
        elif flags.get("body"):
            # A room of the room key: its entry, a paragraph at a time.
            page = "".join("<p>" + _text(part) + "</p>" for part in str(flags["body"]).split("\n\n"))
        else:
            page = "<p>" + _text(f"Leads to {leads} in CartoVox." if leads else "A hotspot on this map.") + "</p>"
        journals.append(_journal(key, note["text"] or "Hotspot", page))
        if flags.get("shown"):
            journals[-1]["ownership"] = {"default": 2}
        notes.append({"key": key, "journal": key, "x": note["x"], "y": note["y"], "text": note["text"],
                      "texture": note["texture"], "iconSize": note["iconSize"], "fontSize": note["fontSize"]})
    scene["notes"] = notes
    for journal in journals:
        journal["sceneLinks"] = ["scene"]
    content = dict(schema=1, module=module_id, name=title, journals=journals,
                   scenes=[dict(key="scene", document=scene, journal="scene")], rollTables=[], warnings=[])
    from .foundry_module import importer_script
    importer = importer_script(module_id, f"1 scene, {len(journals)} journals and {len(notes)} map notes",
                               subject="scene")
    manifest = dict(id=module_id, title="CartoVox scene: " + title,
                    description="One encounter map with its walls, doors, lights, tokens and notes. "
                                "Import from Module Settings as GM.",
                    version="1.0.0", compatibility={"minimum": "13", "maximum": "14"},
                    authors=[{"name": "CartoVox"}], esmodules=["importer.js"])
    # The scene on its own too, for a table that would rather use Import
    # Data: its background already names the picture inside this module.
    standalone = {**document, "background": scene["background"]}
    # Foundry V12 reads Regions but not V13's movement cost; its own copy
    # keeps the areas and leaves the cost in their flags.
    older = for_foundry_v12(standalone)
    readme = (
        f"{title} for Foundry VTT\n\n"
        f"1. Unzip this file into your Foundry user data's Data/modules folder, so that the folder "
        f"{module_id} sits beside your other modules. (Foundry's own module installer needs a web "
        "address; this file is installed by unzipping it.)\n"
        f"2. Start your world, open Manage Modules and enable \"CartoVox scene: {title}\".\n"
        "3. As the game master, open Configure Settings > Module Settings > Import CartoVox scene and "
        "press Import.\n\n"
        "The scene arrives in the Scenes directory with its picture as its background, and its walls, "
        "doors, lights, tokens, areas, drawings and map notes in place. Keep the module enabled: it holds the "
        "picture. Importing again adds only what is missing and keeps your edits in Foundry.\n\n"
        "Or, without importing: create a scene, right-click it, choose Import Data and pick "
        f"{module_id}/scene.json (the module must still be installed for its picture). On Foundry V12 "
        "pick scene-v12.json instead: its areas arrive as Regions without the difficult-terrain cost, "
        "which Foundry V12 does not have.\n\n"
        "Water, mud, rubble and areas named for undergrowth, snow and the like are Regions with "
        "Foundry V13's difficult terrain (twice the movement on foot); other named areas are plain "
        "Regions. Areas you marked on the tabletop (difficult terrain, deep water, ice, webs) arrive as "
        "Regions too, under their mark. Notes you pinned on the tabletop open their own journals; the "
        "ones you showed the players are open to them, the rest stay yours. Pen drawings and pinned "
        "notes from the tabletop come only when their Include table boxes were ticked. A token's aura "
        "arrives as a faint ring in the aura's colour out to its radius, drawn by this module while it "
        "is enabled; it is not a light, so it lights nothing in a dark scene.\n")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        files = {
            "module.json": json.dumps(manifest, ensure_ascii=False).encode(),
            "content.json": json.dumps(content, ensure_ascii=False, allow_nan=False).encode(),
            "importer.js": importer,
            picture: image_png,
            **({movie: video} if movie else {}),
            "scene.json": json.dumps(standalone, ensure_ascii=False, allow_nan=False, indent=1).encode(),
            "scene-v12.json": json.dumps(older, ensure_ascii=False, allow_nan=False, indent=1).encode(),
            "README.txt": readme.encode(),
        }
        for relative, data in files.items():
            archive.writestr(f"{module_id}/{relative}", data)
    return buffer.getvalue()
