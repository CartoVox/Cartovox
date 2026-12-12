"""Town plans at their true size, for the World map to draw when zoomed in.

The World map shows a settlement as a marker until the author zooms in far
enough for the town itself to be a few dozen pixels across. From there it
draws the town's generated plan -- streets, blocks, walls and buildings -- at
its real size and place on the ground. Nothing here is simulated: a plan is a
designed town on the saved world's site, and the map says so.

Three kinds of plan exist for a world, and only plans that already exist are
listed as plans; every other settlement is sketched when the map asks.

- The world's own city plans (:mod:`world.city_plans`), drawn for every
  capital and seat when the world was built. Their sheets are pictures, so the
  geometry is worked out again from the same saved site, ground and seed,
  which is how the sheet was drawn (a few tens of milliseconds a town).
- Settlement Studio plans the author made from one of this world's places and
  saved as a scene (:mod:`world.scene_projects` links such a scene to its
  world and place). They are local metres already, centred on the place.
- City documents the author made in the city builder (Delta V15), kept in the
  world at ``cities/<place_id>/`` (:mod:`world.city_document`). The map draws
  these from the document's own tiles (web/city-map-tiles.js), so its index
  row and drawing carry the frame, not the geometry.

Every other settlement -- the towns, villages and seats past the city plans'
two dozen -- is sketched by :func:`town_sketch` once the map zooms in to it:
planned as the city plans are (:func:`world.city_plans.plan_city`), from its
saved site, its ground and the world's seed, at a size its people set, and
never saved. The same world always sketches the same town, so the zoom from
the whole planet runs on to every town's streets. The index lists these
places as ``unplanned`` (the author may still plan them in Settlement Studio
or the city builder) and says how to ask for their sketches (``sketches``).

They all come out in one drawing format: local metres, x east and y south of
the settlement's recorded site, flat coordinate lists rounded to a decimetre.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .manifest import load_manifest, read_json
from .ui_text import Text

DRAWING_FORMAT = "cartovox-town-plan-drawing"
DRAWING_VERSION = 1

#: What the map's honesty line and the drawing say about every plan.
NOTE = ("Generated town plans, not simulated terrain: streets and buildings "
        "are designed on the world's site at their true size.")

# Settlement Studio feature kinds, by what the map draws them as. Anything
# not named (carts, benches, haystacks, single trees) is furniture too small
# to read on a world map and is left out.
SCENE_BUILDINGS = {
    "house": "house", "building": "house", "granary": "house", "windmill": "house",
    "watermill": "house", "shrine": "house", "well": "house",
    "cistern": "house", "fountain": "house",
    "temple": "temple", "citadel": "keep", "tower": "keep", "gate": "keep",
    "keep": "keep", "gatehouse": "keep", "barracks": "house", "stable": "house",
    "kitchen": "house",
}
SCENE_GROUND = {"market": "market", "yard": "open", "meadow": "green",
                "garden": "green", "green": "green", "terrace": "open",
                "dock": "docks"}
SCENE_FIELDS = {"field"}
SCENE_WOODS = {"woodland"}
SCENE_WATER = {"water"}

_SCENE_SUMMARIES: Dict[str, tuple] = {}


def _flat(points: Iterable, transform) -> List[float]:
    """A ring or line as [x0, y0, x1, y1, ...] in metres, to a decimetre."""
    flat: List[float] = []
    for point in points:
        x, y = transform(point)
        flat.extend((round(float(x), 1), round(float(y), 1)))
    return flat


def _extent(groups: Iterable[Iterable[List[float]]]) -> Optional[Dict[str, float]]:
    xs: List[float] = []
    ys: List[float] = []
    for group in groups:
        for flat in group:
            xs.extend(flat[0::2])
            ys.extend(flat[1::2])
    if not xs:
        return None
    left, top = min(xs), min(ys)
    return {"x": left, "y": top, "width": round(max(xs) - left, 1),
            "height": round(max(ys) - top, 1)}


def _drawing(identifier: str, name: str, source: str, anchor: dict,
             layers: Dict[str, Any], **extra: Any) -> dict:
    """The drawing record: layers, what they cover and what the town spans."""
    rings = [layers[key] for key in ("fields", "woods", "water", "outline", "walls")]
    rings.append([row["line"] for row in layers["streets"]])
    # The river runs on past the walls to meet the map's own river line, so
    # the drawing covers it there too.
    rings.append([row["line"] for row in layers["river"]])
    rings.append([row["ring"] for row in layers["ground"]])
    rings.append([row["ring"] for row in layers["buildings"]])
    built = [[row["ring"] for row in layers["buildings"]], layers["walls"], layers["outline"]]
    extent = _extent(rings)
    town = _extent(built) or extent
    if extent is None:
        raise ValueError("This town plan has nothing to draw")
    return {
        "format": DRAWING_FORMAT, "version": DRAWING_VERSION,
        "id": identifier, "name": name, "source": source, "anchor": anchor,
        "units": "metres", "axes": "x east, y south of the anchor",
        "extent": extent,
        # Across the built town, its walls or its buildings: what the map
        # measures against the zoom to decide whether the plan reads.
        "footprint_m": round(max(town["width"], town["height"]), 1),
        "layers": layers, "note": NOTE, **extra,
    }


def _empty_layers() -> Dict[str, Any]:
    return {"fields": [], "woods": [], "water": [], "outline": [], "ground": [],
            "streets": [], "river": [], "buildings": [], "landmarks": [], "walls": [],
            "gates": []}


# ---------------------------------------------------------------------------
# The world's own city plans
# ---------------------------------------------------------------------------

def _city_plan_records(world_dir: str) -> List[dict]:
    from .city_plans import CITY_PLANS_DIR, CITY_PLANS_SCHEMA_VERSION
    saved = read_json(os.path.join(world_dir, CITY_PLANS_DIR, "city_plans.json"), {}) or {}
    return [row for row in saved.get("plans") or []
            if isinstance(row, dict) and row.get("schema_version") == CITY_PLANS_SCHEMA_VERSION
            and row.get("key") and _finite(row.get("lat")) and _finite(row.get("lon"))]


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _inside_ring(line: List[tuple], centre: tuple, radius: float) -> List[tuple]:
    """The run of a line inside a circle, cut exactly where it crosses it.

    The ends land on the circle rather than at the last sample inside it,
    so the plan's river meets the map's own river line at the edge of the
    drawing and not a street short of it."""
    cx, cy = centre

    def inside(point) -> bool:
        return math.hypot(point[0] - cx, point[1] - cy) <= radius

    def crossing(a, b) -> tuple:
        # The root of |a + t (b - a) - c| = radius with t in [0, 1].
        dx, dy = b[0] - a[0], b[1] - a[1]
        fx, fy = a[0] - cx, a[1] - cy
        qa = dx * dx + dy * dy
        qb = 2.0 * (fx * dx + fy * dy)
        qc = fx * fx + fy * fy - radius * radius
        root = math.sqrt(max(0.0, qb * qb - 4.0 * qa * qc))
        for t in ((-qb - root) / (2.0 * qa), (-qb + root) / (2.0 * qa)):
            if 0.0 <= t <= 1.0:
                return (a[0] + dx * t, a[1] + dy * t)
        return b

    marks = [index for index, point in enumerate(line) if inside(point)]
    if not marks:
        return []
    first, last = marks[0], marks[-1]
    kept = list(line[first:last + 1])
    if first > 0:
        kept.insert(0, crossing(line[first], line[first - 1]))
    if last < len(line) - 1:
        kept.append(crossing(line[last], line[last + 1]))
    return kept


def city_plan(world_dir: str, key: str) -> dict:
    """The plan of one capital or seat, worked out as its sheet was drawn."""
    from . import city_plans
    record = next((row for row in _city_plan_records(world_dir) if row["key"] == key), None)
    if record is None:
        raise FileNotFoundError("This world has no city plan for that place")
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    seed = int((load_manifest(world_dir) or {}).get("seed") or config.get("seed") or 0)
    fields = city_plans.saved_city_fields(world_dir, rivers=False)
    lore = summary.get("lore") or {}
    sites = city_plans.city_sites(
        summary.get("names") or {}, list(summary.get("cradles") or []),
        list(summary.get("secondary_centres") or []), list(lore.get("realms") or []),
        fields.get("realm"), towns=summary.get("towns") or [])
    site = next((row for row in sites if row["key"] == key), None)
    if site is None:
        raise FileNotFoundError("The saved world no longer has the site this plan was drawn for")
    # The rivers the map draws about this town, worked out as its tiles
    # work them out, so the plan's river is on the map's line.
    fields["river_reaches"] = city_plans.saved_drawn_rivers(
        world_dir, fields, near=[(site["row"], site["col"])])
    # The same rounding build_city_plans plans from, so the drawing is the
    # sheet's town and not a near neighbour of it.
    from .city_world import settlement_area_targets
    site = city_plans._settled(site)
    target = settlement_area_targets(world_dir).get(site["key"])
    if target:
        site["target_area_km2"] = target
    context = city_plans._settled(city_plans.terrain_context(site, fields))
    plan = city_plans.plan_city(site, context, seed)
    return city_plan_drawing(plan, record)


def city_plan_drawing(plan: dict, record: dict) -> dict:
    """A :func:`world.city_plans.plan_city` plan in local metres.

    The plan is a unit square; the town's centre is the settlement's site,
    and ``radius_km / radius`` kilometres make one unit (the sheet's own
    scale bar is drawn from the same two numbers)."""
    cx, cy = plan["centre"]
    metres = float(plan["radius_km"]) / float(plan["radius"]) * 1000.0

    def at(point) -> tuple:
        return ((point[0] - cx) * metres, (point[1] - cy) * metres)

    radius = float(plan["radius"])
    layers = _empty_layers()
    # The town and not its sheet: the fields, woods and roads the sheet draws
    # around it are a picture's setting, beyond the town, and the World map
    # has its own country, roads and rivers there. The plan's river is kept
    # where it runs through the town, in the gap the streets leave for it,
    # out to a ring just past the walls: from there the map's own river
    # line goes on, on the line the plan's river ends on (city_plans
    # _along_course).
    reach = max(radius * 1.2, 1.1 * max(math.hypot(x - cx, y - cy) for x, y in plan["walls"]))

    layers["outline"].append(_flat(plan["walls"], at))
    for block in plan.get("blocks") or []:
        polygon = block.get("polygon") or []
        if len(polygon) >= 3:
            layers["ground"].append({"ward": block.get("ward") or "", "ring": _flat(polygon, at)})
    for avenue in plan.get("avenues") or []:
        layers["streets"].append({"width_m": round(0.008 * metres, 1), "kind": "avenue",
                                  "line": _flat(avenue, at)})
    if plan.get("river"):
        width = 0.028 if plan.get("role") == "capital" else 0.022
        kept = _inside_ring(plan["river"], (cx, cy), reach)
        if len(kept) >= 2:
            layers["river"].append({"width_m": round(width * metres, 1), "line": _flat(kept, at)})
    for building in plan.get("buildings") or []:
        polygon = building.get("polygon") or []
        if len(polygon) >= 3:
            layers["buildings"].append({"kind": building.get("roof") or "tile",
                                        "storeys": int(building.get("storeys") or 1),
                                        "ring": _flat(polygon, at)})
    layers["landmarks"].append({"kind": "plaza", "x": 0.0, "y": 0.0,
                                "r": round(float(plan["plaza_radius"]) * metres, 1)})
    for mark in plan.get("landmarks") or []:
        if mark["kind"] not in ("keep", "temple"):
            continue
        x = cx + math.cos(mark["angle"]) * mark["distance"]
        y = cy + math.sin(mark["angle"]) * mark["distance"]
        size = radius * (0.14 if mark["kind"] == "keep" else 0.11)
        mx, my = at((x, y))
        layers["landmarks"].append({"kind": mark["kind"], "x": round(mx, 1), "y": round(my, 1),
                                    "r": round(size * metres, 1)})
    if plan.get("walled", True):
        layers["walls"].append(_flat(list(plan["walls"]) + list(plan["walls"][:1]), at))
        for gate in plan.get("gates") or []:
            gx, gy = at(gate)
            layers["gates"].append([round(gx, 1), round(gy, 1)])
    return _drawing(
        str(record["key"]), str(record.get("name") or plan.get("name") or record["key"]),
        "city_plan", {"lat": float(record["lat"]), "lon": float(record["lon"])}, layers,
        wall_width_m=round(0.005 * metres, 1), gate_size_m=round(0.012 * metres, 1),
        sheet=record.get("path"))


# ---------------------------------------------------------------------------
# Settlement Studio plans saved as scenes
# ---------------------------------------------------------------------------

def _scene_source_context(source: dict) -> dict:
    metadata = (source.get("geojson") or {}).get("metadata") or {}
    return (((metadata.get("cartovox_generator") or {}).get("recipe") or {})
            .get("worldContext") or {}).get("source") or {}


def _linked_scene_folders(world_id: str, created_at: Any) -> List[tuple]:
    """(folder, metadata) of every live scene planned from this world's places."""
    from . import scene_projects
    try:
        root = scene_projects.root()
    except (OSError, ValueError):
        return []
    if not root.is_dir():
        return []
    found = []
    for folder in sorted(root.glob("scene_*")):
        try:
            item = scene_projects.metadata(folder)
        except (OSError, ValueError, TypeError):
            continue
        link = item.get("link") or {}
        if (not item.get("settlement_source") or link.get("world_id") != world_id
                or link.get("world_created_at") != created_at):
            continue
        found.append((folder, item))
    return found


def _scene_summary(folder: Path) -> Optional[dict]:
    """Where a saved Settlement Studio plan stands and how wide its town is.

    The source can be tens of megabytes, so its summary is kept for as long
    as the file is unchanged."""
    path = folder / "settlement-source.json"
    try:
        stat = path.stat()
    except OSError:
        return None
    key = str(path)
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _SCENE_SUMMARIES.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    from .settlement_source import read
    try:
        source = read(folder)
    except (OSError, ValueError):
        return None
    context = _scene_source_context(source or {})
    metadata = ((source or {}).get("geojson") or {}).get("metadata") or {}
    town = metadata.get("town") or {}
    urban = metadata.get("urban_bounds") or {}
    radius = town.get("built_radius_m")
    if not _finite(radius) and _finite(urban.get("width")):
        radius = float(urban["width"]) / 2.24
    summary = None
    if _finite(context.get("lat")) and _finite(context.get("lon")):
        summary = {"settlement_id": str(context.get("settlement_id") or ""),
                   "name": str(context.get("settlement_name") or ""),
                   "lat": float(context["lat"]), "lon": float(context["lon"]),
                   "radius_m": float(radius) if _finite(radius) else None}
    _SCENE_SUMMARIES[key] = (stamp, summary)
    return summary


def scene_drawing(source: dict, identifier: str, name: str, anchor: dict) -> dict:
    """A Settlement Studio source (local metres, y down) as a drawing."""
    layers = _empty_layers()
    for feature in (source.get("geojson") or {}).get("features") or []:
        geometry = feature.get("geometry") or {}
        properties = feature.get("properties") or {}
        kind = str(properties.get("kind") or "")
        shape = geometry.get("type")
        coordinates = geometry.get("coordinates") or []
        if shape == "Polygon" and coordinates and len(coordinates[0]) >= 3:
            ring = _flat(coordinates[0], lambda p: (float(p[0]), float(p[1])))
            if kind in SCENE_BUILDINGS:
                layers["buildings"].append({"kind": SCENE_BUILDINGS[kind], "storeys": 1, "ring": ring})
            elif kind in SCENE_GROUND:
                layers["ground"].append({"ward": SCENE_GROUND[kind], "ring": ring})
            elif kind in SCENE_FIELDS:
                layers["fields"].append(ring)
            elif kind in SCENE_WOODS:
                layers["woods"].append(ring)
            elif kind in SCENE_WATER:
                layers["water"].append(ring)
        elif shape == "LineString" and len(coordinates) >= 2:
            line = _flat(coordinates, lambda p: (float(p[0]), float(p[1])))
            if kind == "road":
                width = properties.get("width")
                layers["streets"].append({"width_m": float(width) if _finite(width) else 4.0,
                                          "kind": str(properties.get("class") or "road"),
                                          "line": line})
            elif kind == "wall":
                layers["walls"].append(line)
    return _drawing(identifier, name, "settlement_scene", anchor, layers,
                    wall_width_m=2.5, gate_size_m=6.0)


def scene_plan(world_dir: str, scene_id: str) -> dict:
    from . import scene_projects
    from .settlement_source import read
    manifest = load_manifest(world_dir) or {}
    folders = {folder.name: item for folder, item in
               _linked_scene_folders(str(manifest.get("id") or ""), manifest.get("created_at"))}
    if scene_id not in folders:
        raise FileNotFoundError("That Settlement Studio plan is not linked to this world")
    folder = scene_projects.resolve(scene_id)
    summary = _scene_summary(folder)
    source = read(folder)
    if not source or not summary:
        raise FileNotFoundError("That Settlement Studio plan has no saved place on this world")
    link = folders[scene_id].get("link") or {}
    identifier = link.get("feature_id") or summary["settlement_id"] or scene_id
    return scene_drawing(source, identifier, folders[scene_id].get("name") or summary["name"],
                         {"lat": summary["lat"], "lon": summary["lon"]})


# ---------------------------------------------------------------------------
# What the map can draw
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Every other settlement: a sketch worked out on its site when the map asks
# ---------------------------------------------------------------------------

SKETCH_SOURCE = "town_sketch"
#: Bumped when a sketch's planning changes, so the map asks for it again.
SKETCH_VERSION = 1
#: Each settlement tier's kind of place, as world/city_plans.py plans it.
SKETCH_ROLES = {"Capital": "capital", "City": "seat", "Regional centre": "seat", "Town": "town",
                "Village": "village", "Settlement": "town"}
#: A sketch's plan id is this and the settlement's id.
SKETCH_PREFIX = "town:"


def _sketch_population(row: dict) -> float:
    from .settlement_context import DESIGN_POPULATION, DESIGN_POPULATION_DEFAULT
    value = row.get("population")
    if _finite(value) and float(value) > 0:
        return float(value)
    return float(DESIGN_POPULATION.get(str(row.get("tier") or ""), DESIGN_POPULATION_DEFAULT))


def _sketch_radius_m(tier: str) -> float:
    """About how far a sketched place of a tier reaches from its site, before
    its drawing is read: the map fades a plan in by it until then."""
    from . import city_plans
    from .settlement_context import DESIGN_POPULATION, DESIGN_POPULATION_DEFAULT
    site = {"role": SKETCH_ROLES.get(tier, "town"),
            "population": DESIGN_POPULATION.get(tier, DESIGN_POPULATION_DEFAULT)}
    # plan_city's radius at middling ground and a middling draw.
    units = (0.175 + 0.075 * 0.5) * city_plans.plan_rank(site) * 1.05
    return round(units * city_plans.KM_PER_PLAN_UNIT * 1000.0, 1)


def _sketch_site(row: dict, summary: dict, fields: Dict[str, Any]) -> dict:
    """A settlement row as the site record world/city_plans.py plans from."""
    from . import city_plans
    height, width = (int(size) for size in fields["land"].shape[:2])
    lat, lon = float(row["lat"]), float(row["lon"])
    cell_row, cell_col = row.get("row"), row.get("col")
    if not (_finite(cell_row) and _finite(cell_col)):
        # An imported or drawn point keeps only its position.
        cell_row = math.floor((90.0 - lat) / 180.0 * height)
        cell_col = math.floor((lon + 180.0) / 360.0 * width)
    cell_row = min(max(int(cell_row), 0), height - 1)
    cell_col = int(cell_col) % width
    names = summary.get("names") or {}
    realms = list((summary.get("lore") or {}).get("realms") or [])
    realm_grid = fields.get("realm")
    owner = None
    if realm_grid is not None:
        try:
            owner = int(realm_grid[cell_row, cell_col])
        except (TypeError, ValueError, IndexError):
            owner = None
    realm = {}
    realm_key = None
    if owner is not None and 0 <= owner < len(realms) and isinstance(realms[owner], dict):
        realm = realms[owner]
    if owner is not None and owner >= 0:
        realm_key = f"C{owner + 1}"
    realm_names = names.get("realms") or {}
    culture_names = names.get("cultures") or {}
    site = city_plans._site_record(
        str(row["id"]), SKETCH_ROLES.get(str(row.get("tier") or ""), "town"),
        {**row, "row": cell_row, "col": cell_col, "lat": lat, "lon": lon},
        name=str(row.get("name") or row["id"]),
        realm=realm.get("name") or (realm_names.get(realm_key) if realm_key else None),
        government=realm.get("government_type"),
        culture=realm.get("culture_name") or (culture_names.get(realm_key) if realm_key else None))
    site["population"] = _sketch_population(row)
    return site


def town_sketch(world_dir: str, place_id: str) -> dict:
    """A settlement without a plan, planned on its saved site as a city plan
    is (world/city_plans.py plan_city) and returned as a drawing; nothing is
    written. The same world and town always give the same sketch."""
    from . import city_plans
    from .settlement_context import settlement_records
    summary, rows = settlement_records(world_dir)
    row = next((item for item in rows if str(item.get("id") or "") == place_id), None)
    if row is None or not (_finite(row.get("lat")) and _finite(row.get("lon"))):
        raise FileNotFoundError("This world has no such settlement")
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    seed = int((load_manifest(world_dir) or {}).get("seed") or config.get("seed") or 0)
    fields = city_plans.saved_city_fields(world_dir, rivers=False)
    site = _sketch_site(row, summary, fields)
    # The river the map draws through the town, as a city plan's.
    fields["river_reaches"] = city_plans.saved_drawn_rivers(
        world_dir, fields, near=[(site["row"], site["col"])])
    from .city_world import settlement_area_targets
    site = city_plans._settled(site)
    target = settlement_area_targets(world_dir).get(site["key"])
    if target:
        site["target_area_km2"] = target
    context = city_plans._settled(city_plans.terrain_context(site, fields))
    plan = city_plans.plan_city(site, context, seed)
    record = {"key": place_id, "name": site["name"], "lat": float(row["lat"]), "lon": float(row["lon"])}
    drawing = city_plan_drawing(plan, record)
    drawing["source"] = SKETCH_SOURCE
    drawing["sketch"] = True
    return drawing


def plans_index(world_dir: str) -> dict:
    """Every plan this world has, and every settlement still without one."""
    from .settlement_context import settlement_records
    from .city_world import settlement_area_targets
    targets = settlement_area_targets(world_dir)
    manifest = load_manifest(world_dir) or {}
    plans: Dict[str, dict] = {}
    for record in _city_plan_records(world_dir):
        radius = float(record.get("radius_km") or 0.0) * 1000.0
        target = targets.get(str(record["key"]))
        if target:
            radius = min(20000, max(5, 1000 * math.sqrt(target / math.pi)))
        plans[str(record["key"])] = {
            "id": str(record["key"]), "name": str(record.get("name") or record["key"]),
            "lat": float(record["lat"]), "lon": float(record["lon"]),
            "source": "city_plan", "plan": str(record["key"]),
            "radius_m": round(radius, 1),
            # A plan is redrawn when its sheet is, and the sheet's name and
            # schema say when that was.
            "revision": f"{record.get('file')}:{record.get('schema_version')}:{record.get('buildings')}"
                        + (f":area={target}" if target else ""),
        }
    # An author's own Settlement Studio plan of a place stands in for the
    # world's sheet of it; the newest of several is the one drawn.
    scenes = sorted(_linked_scene_folders(str(manifest.get("id") or ""), manifest.get("created_at")),
                    key=lambda pair: pair[1].get("created_at") or 0)
    for folder, item in scenes:
        summary = _scene_summary(folder)
        if not summary:
            continue
        link = item.get("link") or {}
        identifier = link.get("feature_id") or summary["settlement_id"] or folder.name
        plans[identifier] = {
            "id": identifier, "name": str(item.get("name") or summary["name"] or identifier),
            "lat": summary["lat"], "lon": summary["lon"],
            "source": "settlement_scene", "plan": folder.name,
            "radius_m": round(summary["radius_m"], 1) if summary["radius_m"] else None,
            "revision": item.get("settlement_fingerprint") or folder.name,
        }
    _summary, rows = settlement_records(world_dir)
    # An author's city document of a place stands in for every other plan of
    # it, and is drawn where the place stands now: a rebuild that moved the
    # town moved its city with it (its ground waits for the author).
    from .city_world import cities_index
    standing = {str(row.get("id")): row for row in rows}
    for city in cities_index(world_dir):
        place = standing.get(city["place_id"]) or {}
        lat = place.get("lat") if _finite(place.get("lat")) else (city.get("lonlat") or [None, None])[1]
        lon = place.get("lon") if _finite(place.get("lon")) else (city.get("lonlat") or [None, None])[0]
        if not (_finite(lat) and _finite(lon)):
            continue
        x, y, w, h = city["extent"]
        plans[city["place_id"]] = {
            "id": city["place_id"], "name": city["name"], "lat": float(lat), "lon": float(lon),
            "source": "city_document", "plan": f"city:{city['place_id']}",
            "radius_m": round(max(w, h) / 2, 1),
            "revision": f"{city['revision']}:" + ",".join(f"{d['id']}@{d['revision']}" for d in city["districts"]),
        }
    without = []
    for row in rows:
        identifier = str(row.get("id") or "")
        if identifier in plans or not _finite(row.get("lat")) or not _finite(row.get("lon")):
            continue
        without.append([identifier, str(row.get("name") or identifier),
                        round(float(row["lat"]), 4), round(float(row["lon"]), 4),
                        str(row.get("tier") or "")])
        if identifier in targets:
            without[-1].append(targets[identifier])
    return {
        "format": "cartovox-town-plans", "version": DRAWING_VERSION,
        "plans": sorted(plans.values(), key=lambda row: row["id"]),
        # [id, name, lat, lon, tier, optional target area in km²]: places the author can plan in
        # Settlement Studio, where the map offers to.
        "unplanned": without,
        # Every unplanned place is sketched on its site when the map zooms
        # in to it: its drawing is plan ``town:<id>``, redrawn when the world
        # is rebuilt (its revision), and about ``radius_m`` of its tier wide.
        "sketches": {
            "source": SKETCH_SOURCE, "prefix": SKETCH_PREFIX,
            "revision": f"{SKETCH_VERSION}:{manifest.get('active_revision') or ''}:{manifest.get('seed') or ''}",
            "radius_m": {tier: _sketch_radius_m(tier) for tier in SKETCH_ROLES},
        },
        "note": NOTE,
    }


def plan_drawing(world_dir: str, plan: str, *, era: Optional[str] = None) -> dict:
    """One plan's drawing, by the ``plan`` its index row names."""
    if plan.startswith("scene_"):
        return scene_plan(world_dir, plan)
    if plan.startswith("city:"):
        return city_document_plan(world_dir, plan[len("city:"):], era=era)
    if plan.startswith(SKETCH_PREFIX):
        return town_sketch(world_dir, plan[len(SKETCH_PREFIX):])
    return city_plan(world_dir, plan)


def city_document_plan(world_dir: str, place_id: str, *, era: Optional[str] = None) -> dict:
    """An author's city: its frame, for the map to draw it from the document's tiles."""
    from . import city_document
    from .city_world import city_folder
    folder = city_folder(world_dir, place_id)
    if folder is None:
        raise FileNotFoundError("This place has no city document")
    header = city_document.read_header(folder)
    x, y, w, h = header["frame"]["extent"]
    # How wide the built town is, which the map fades the plan in by: its
    # footprint's box, or the sheet when it has none.
    points = [p for ring in header["plan"].get("footprint") or [] for p in ring]
    built = (max(max(p[0] for p in points) - min(p[0] for p in points),
                 max(p[1] for p in points) - min(p[1] for p in points)) if points else max(w, h))
    drawing = {
        "format": DRAWING_FORMAT, "version": DRAWING_VERSION, "source": "city_document",
        "id": place_id, "city_id": header["id"], "name": header["name"], "revision": header["revision"],
        "extent": {"x": x, "y": y, "width": w, "height": h}, "footprint_m": round(float(built), 1),
        "population": header["population"]["placed"], "note": NOTE, "layers": {},
    }
    if era is not None:
        # The map paints the saved districts in its city worker. Pass the stage
        # index into that same growth grid, dated by the Cities lane's entries.
        from .city_world import growth_lore
        growth = header["plan"].get("growth") or {}
        steps = growth.get("stages") if isinstance(growth, dict) else None
        if isinstance(steps, list) and len(steps) > 1 and growth.get("cells") and growth.get("grid"):
            years = {row["stage"]: row["year"] for row in growth_lore(header, {})
                     if row["kind"] in ("began", "stage")}
            stages = [{"id": st["id"], "name": st["name"], "era": st.get("era"),
                       "year": years.get(i)} for i, st in enumerate(steps)]
            # An era includes all of its substages. A stage id picks one exactly.
            indices = {st["era"]: i for i, st in enumerate(stages)}
            indices.update({st["id"]: i for i, st in enumerate(stages)})
            indices["present"] = len(stages) - 1
            if era not in indices:
                raise ValueError(Text("Choose a town plan"))
            drawing["growth"] = {"stage": indices[era], "stages": stages}
            if indices[era] < len(stages) - 1:
                del drawing["population"]  # Only the worker has the per-building counts.
        elif era != "present":
            raise ValueError(Text("Choose a town plan"))
    return drawing
