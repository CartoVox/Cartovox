"""A section of the world edited at the working grid, then baked at full detail.

The working resolution is the world's own grid: sculpt strokes, stamps, coast
lassos, painted biomes and river or lake edits already live in
``overrides.json`` and in the browser until a rebuild. A detail section
names a rectangle of that grid. While an edit inside it is newer than the
last bake, the section is stale. Baking re-simulates that rectangle at 2×,
4× or 8× with the same nested solver a child map uses
(``world/regional_refinement_simulation.py``) and keeps the author's names,
painted biomes, own regions and stamps with the place.

The record is ``detail_sections.json`` beside the world. It is written only
when a section exists, and never into ``world_data.npz``. The baked arrays
are a cache under ``.detail-sections``, built again from the saved world
when missing. A world with no sections is untouched.

Flat sheets, rings and doughnut worlds are not baked: their grid is not the
sphere this solver reads. The panel says so.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .sculpt_stroke import STROKE_TOOLS
from .ui_text import Text, sidecars
from .windows_safe import remove_tree

FILE = "detail_sections.json"
CACHE_DIR = ".detail-sections"
SCHEMA = 1
FACTORS = (2, 4, 8)
MAX_SECTIONS = 24
MAX_PENDING = 40
_ID = re.compile(r"section_[a-z0-9]{8}")
_WOODLAND = frozenset({"forest", "clearing"})
_DROP = frozenset({"stamp_image", "footprint", "preview"})
_KM_PER_DEGREE = 111.2


def kind_of(operation: Any) -> Optional[str]:
    """Which author edit this is, or None when it does not stale a section.

    Woodland paint (forest, clearing) does not move the ground a bake
    resimulates, so it does not mark a section stale.
    """
    if not isinstance(operation, Mapping):
        return None
    tool = str(operation.get("tool") or "")
    feature = str(operation.get("feature_type") or "")
    if tool == "stamp":
        return "stamp"
    if tool == "coast_lasso":
        return "coast"
    if tool == "biome":
        return "biome"
    if feature == "river":
        return "river"
    if feature == "lake":
        return "lake"
    if tool in _WOODLAND:
        return None
    if tool in STROKE_TOOLS:
        return "sculpt"
    if ("lat" in operation and "lon" in operation
            and ("delta_m" in operation or "radius_km" in operation)
            and operation.get("domain") in (None, "terrain")):
        return "sculpt"
    return None


def handle(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """List, add, remove, note or bake. Absent file stays absent on a list or a note."""
    action = str((body or {}).get("action") or "list")
    if action not in ("list", "add", "remove", "note", "bake"):
        raise ValueError(Text("Ask to list, add, remove, note or bake a section."))
    supported, notice = _support(world_dir)
    if not supported:
        if action not in ("list", "note"):
            raise ValueError(notice)
        return _public(world_dir, None, supported=False, notice=notice)
    if action == "list":
        return _public(world_dir, _load(world_dir), supported=True, notice=notice)
    if action == "note":
        document = _load(world_dir)
        if document is None:
            return _public(world_dir, None, supported=True, notice=notice)
        _note(document, (body or {}).get("edits"))
        _save(world_dir, document)
        return _public(world_dir, document, supported=True, notice=notice)
    if action == "add":
        document = _load(world_dir) or {"version": SCHEMA, "sections": []}
        _add(document, body or {})
        _save(world_dir, document)
        return _public(world_dir, document, supported=True, notice=notice)
    document = _load(world_dir) or {"version": SCHEMA, "sections": []}
    section = _section(document, (body or {}).get("id"))
    if action == "remove":
        document["sections"] = [row for row in document["sections"] if row["id"] != section["id"]]
        _drop_cache(world_dir, section["id"])
        if document["sections"]:
            _save(world_dir, document)
        else:
            _remove_file(world_dir)
        return _public(world_dir, document if document["sections"] else None,
                       supported=True, notice=notice)
    _bake(world_dir, section)
    _save(world_dir, document)
    return _public(world_dir, document, supported=True, notice=notice)


def forecast(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """The cost of baking one section. Reads the world and writes nothing."""
    supported, notice = _support(world_dir)
    if not supported:
        raise ValueError(notice)
    document = _load(world_dir) or {"version": SCHEMA, "sections": []}
    section = _section(document, (body or {}).get("id"))
    factor = section["factor"]
    if (body or {}).get("factor") is not None:
        factor = _factor(body)
    return _quote(world_dir, section["bounds"], factor)


def _support(world_dir: str) -> Tuple[bool, Text]:
    from .manifest import read_json

    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not isinstance(saved, Mapping):
        saved = {}
    shape = str(saved.get("world_shape") or "globe")
    edge = str(saved.get("flat_edge") or "")
    if shape == "flat" and edge == "ring":
        return False, Text(
            "Detail sections are for globes and discs. A ring is edited on its own sheet; "
            "bake is not available here.")
    if shape == "flat" and edge == "torus":
        return False, Text(
            "Detail sections are for globes and discs. A doughnut world is edited on its own sheet; "
            "bake is not available here.")
    if shape == "flat":
        return False, Text(
            "Detail sections are for globes and discs. A flat sheet is edited on its own grid; "
            "bake is not available here.")
    if shape not in ("globe", "disc"):
        return False, Text(
            "Detail sections are for globes and discs. A flat sheet is edited on its own grid; "
            "bake is not available here.")
    return True, Text(
        "Working resolution is this world's grid. Bake simulates a section at 2×, 4× or 8×.")


def _path(world_dir: str) -> str:
    return os.path.join(world_dir, FILE)


def _refuse_link(path: str) -> None:
    if os.path.islink(path):
        raise ValueError(Text("The detail sections file must be a real file."))


def _load(world_dir: str) -> Optional[Dict[str, Any]]:
    path = _path(world_dir)
    _refuse_link(path)
    if not os.path.isfile(path):
        return None
    from .manifest import read_json

    return _clean(read_json(path, {}) or {})


def _save(world_dir: str, document: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json

    path = _path(world_dir)
    _refuse_link(path)
    atomic_write_json(path, {"version": SCHEMA, "sections": list(document["sections"])},
                      compact=True)


def _remove_file(world_dir: str) -> None:
    path = _path(world_dir)
    _refuse_link(path)
    if os.path.isfile(path):
        os.remove(path)
    root = os.path.join(world_dir, CACHE_DIR)
    if os.path.islink(root):
        return
    if os.path.isdir(root):
        remove_tree(root)


def _clean(value: Any) -> Dict[str, Any]:
    sections: List[Dict[str, Any]] = []
    seen = set()
    rows = value.get("sections") if isinstance(value, Mapping) else None
    for row in rows or []:
        if not isinstance(row, Mapping):
            continue
        ident = row.get("id")
        bounds = row.get("bounds")
        if not isinstance(ident, str) or not _ID.fullmatch(ident) or ident in seen:
            continue
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
            continue
        try:
            south, north, west, east = (float(item) for item in bounds)
        except (TypeError, ValueError):
            continue
        if not (south < north and west < east):
            continue
        factor = row.get("factor")
        if factor not in FACTORS:
            continue
        name = " ".join(str(row.get("name") or "").split())[:80]
        if not name:
            continue
        pending = [item for item in (row.get("pending") or [])
                   if isinstance(item, Mapping)][:MAX_PENDING]
        bake = row.get("bake") if isinstance(row.get("bake"), Mapping) else None
        sections.append({
            "id": ident, "name": name, "bounds": [south, north, west, east],
            "factor": int(factor), "pending": pending, "bake": dict(bake) if bake else None,
        })
        seen.add(ident)
    return {"version": SCHEMA, "sections": sections}


def _bounds(body: Mapping[str, Any]) -> List[float]:
    try:
        south, north, west, east = (float(body[key]) for key in ("south", "north", "west", "east"))
    except (KeyError, TypeError, ValueError):
        raise ValueError(Text("A section's south, north, west and east are degrees.")) from None
    if not all(math.isfinite(value) for value in (south, north, west, east)):
        raise ValueError(Text("A section's south, north, west and east are degrees."))
    if not (-90.0 <= south <= 90.0 and -90.0 <= north <= 90.0
            and -180.0 <= west <= 180.0 and -180.0 <= east <= 180.0):
        raise ValueError(Text("A section's south, north, west and east are degrees."))
    if not (south < north and west < east):
        raise ValueError(Text("South must be less than north, and west less than east."))
    return [south, north, west, east]


def _factor(body: Mapping[str, Any]) -> int:
    try:
        factor = int(body.get("factor"))
    except (TypeError, ValueError):
        factor = 0
    if factor not in FACTORS:
        raise ValueError(Text("Detail must be 2×, 4× or 8×."))
    return factor


def _add(document: Dict[str, Any], body: Mapping[str, Any]) -> None:
    if len(document["sections"]) >= MAX_SECTIONS:
        raise ValueError(Text("A world holds at most 24 detail sections."))
    name = " ".join(str(body.get("name") or "").split())[:80]
    if not name:
        raise ValueError(Text("A section needs a name."))
    import secrets

    document["sections"].append({
        "id": "section_" + secrets.token_hex(4),
        "name": name,
        "bounds": _bounds(body),
        "factor": _factor(body),
        "pending": [],
        "bake": None,
    })


def _section(document: Mapping[str, Any], ident: Any) -> Dict[str, Any]:
    for row in document["sections"]:
        if row["id"] == ident:
            return row
    raise ValueError(Text("No section has that id."))


def _note(document: Dict[str, Any], edits: Any) -> None:
    rows = [item for item in edits if isinstance(item, Mapping)] if isinstance(edits, list) else []
    for section in document["sections"]:
        pending = []
        for operation in rows:
            if len(pending) >= MAX_PENDING:
                break
            if operation.get("enabled", True) is False or not kind_of(operation):
                continue
            if _hits(section["bounds"], operation):
                pending.append(_stored(operation))
        section["pending"] = pending


def _stored(operation: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in operation.items() if key not in _DROP}


def _saved_operations(world_dir: str) -> List[Mapping[str, Any]]:
    from .edit_schema import enabled_operations
    from .override import get_world_overrides

    try:
        data = get_world_overrides(world_dir)
    except OSError:
        return []
    found = []
    for bucket in ("elevation_nudges", "feature_removals"):
        for operation in enabled_operations(data.get(bucket) or []):
            if kind_of(operation):
                found.append(operation)
    return found


def _operations(world_dir: str, section: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    bounds = section["bounds"]
    saved = [operation for operation in _saved_operations(world_dir) if _hits(bounds, operation)]
    seen = {operation.get("id") for operation in saved if operation.get("id")}
    pending = []
    for operation in section.get("pending") or []:
        if not isinstance(operation, Mapping) or not kind_of(operation):
            continue
        if not _hits(bounds, operation):
            continue
        if operation.get("id") and operation.get("id") in seen:
            continue
        pending.append(operation)
    return saved + pending


def _hits(bounds: Sequence[float], operation: Mapping[str, Any]) -> bool:
    if str(operation.get("fill") or "") == "whole":
        return True
    try:
        points = _points(operation)
    except (TypeError, ValueError):
        return False
    if not points:
        return False
    lats = [lat for lat, _lon in points]
    lons = [lon for _lat, lon in points]
    try:
        radius = float(operation.get("radius_km") or 0.0) / _KM_PER_DEGREE
    except (TypeError, ValueError):
        radius = 0.0
    if not math.isfinite(radius) or radius < 0.0:
        radius = 0.0
    south, north, west, east = (float(value) for value in bounds)
    return not (max(lats) + radius < south or min(lats) - radius > north
                or max(lons) + radius < west or min(lons) - radius > east)


def _points(operation: Mapping[str, Any]) -> List[Tuple[float, float]]:
    found: List[Tuple[float, float]] = []
    path = operation.get("path")
    if isinstance(path, list):
        for item in path:
            if isinstance(item, Mapping) and "lat" in item and "lon" in item:
                found.append((float(item["lat"]), float(item["lon"])))
    raw = operation.get("points")
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                found.append((float(item[1]), float(item[0])))
    if "lat" in operation and "lon" in operation:
        found.append((float(operation["lat"]), float(operation["lon"])))
    return found


def _slim(operation: Mapping[str, Any]) -> Dict[str, Any]:
    kept = {}
    for key in ("id", "tool", "mode", "feature_type", "action", "domain", "lat", "lon",
                "radius_km", "delta_m", "level_m", "biome", "strength", "fill",
                "stamp_shape", "stamp_blend"):
        if operation.get(key) is not None:
            kept[key] = operation.get(key)
    path = operation.get("path")
    if isinstance(path, list):
        slim_path = []
        for item in path:
            if isinstance(item, Mapping) and "lat" in item and "lon" in item:
                point = {"lat": item["lat"], "lon": item["lon"]}
                if "p" in item:
                    point["p"] = item["p"]
                slim_path.append(point)
        if slim_path:
            kept["path"] = slim_path
    points = operation.get("points")
    if isinstance(points, list):
        kept["points"] = points
    return kept


def _digest(operations: Sequence[Mapping[str, Any]]) -> str:
    payload = [_slim(operation) for operation in operations]
    payload.sort(key=lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False, default=str))
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _stale(section: Mapping[str, Any], operations: Sequence[Mapping[str, Any]]) -> bool:
    if not operations:
        return False
    bake = section.get("bake") or {}
    return _digest(operations) != bake.get("edit_digest")


def _quote(world_dir: str, bounds: Sequence[float], factor: int) -> Dict[str, Any]:
    from .job_costs import cost, machine_room, refinement_cost
    from .regional_refinement_geometry import _extent

    _height, width, _cfg = _grid(world_dir)
    height = _height
    rows, cols = _extent(bounds, height, width)
    parent = height * width

    def peak_for(detail: int) -> Tuple[int, float]:
        cells = int(math.ceil(rows * cols * detail * detail))
        return refinement_cost(max(1, cells), parent)

    peak, seconds = peak_for(factor)
    smaller = []
    for lower in (8, 4, 2):
        if lower >= factor or lower not in FACTORS:
            continue
        lower_peak, _seconds = peak_for(lower)
        if lower == 2:
            label = Text("2×")
        elif lower == 4:
            label = Text("4×")
        else:
            label = Text("8×")
        smaller.append((label, lower_peak))
    return cost(peak, seconds, room=machine_room(), smaller=smaller,
                fallback=Text("Choose a smaller section or free some memory."))


def _grid(world_dir: str):
    from . import regional_refinement as refinement

    try:
        fields, cfg = refinement._parent_fields(world_dir)
    except FileNotFoundError:
        raise ValueError(Text("This world has no saved cell data")) from None
    except ValueError as exc:
        if exc.args and isinstance(exc.args[0], Text):
            raise
        raise ValueError(Text("This world has no saved cell data")) from None
    elevation = np.asarray(fields["elevation"])
    return int(elevation.shape[0]), int(elevation.shape[1]), (fields, cfg)


def _fit(bounds, factor: int, height: int, width: int) -> int:
    from .regional_refinement_geometry import fit_factor

    try:
        fitted = fit_factor(tuple(bounds), factor, height, width)
    except ValueError as exc:
        text = str(exc)
        if "too small" in text:
            raise ValueError(Text("This section is too small to bake. Make it larger.")) from None
        raise ValueError(Text(
            "This section is too large to bake even at 2×. Make it smaller.")) from None
    if fitted != factor:
        raise ValueError(Text(
            "This section is too large to bake at {factor}×. Make it smaller.", factor=factor))
    return fitted


def _bake(world_dir: str, section: Dict[str, Any]) -> None:
    from . import regional_refinement as refinement
    from .regional_refinement_settings import MARGIN_CELLS
    from . import regional_refinement_simulation as simulation

    height, width, (fields, cfg) = _grid(world_dir)
    bounds = [float(value) for value in section["bounds"]]
    factor = _fit(bounds, int(section["factor"]), height, width)
    operations = _operations(world_dir, section)
    fields = _with_author(world_dir, fields, cfg, operations)
    reach_lat = (MARGIN_CELLS + 1) * 180.0 / height
    reach_lon = (MARGIN_CELLS + 1) * 360.0 / width
    south, north, west, east = bounds
    overlay = _author_overlay(world_dir)
    named = refinement._settlements_in(
        world_dir, bounds, overlay)
    settlements = refinement._settlements_in(
        world_dir, [south - reach_lat, north + reach_lat, west - reach_lon, east + reach_lon],
        overlay)
    roads = refinement.roads_near(overlay, bounds, reach_lat)
    regions = _regions(world_dir, bounds)
    carried = {
        "names": len(named),
        "biomes": sum(1 for operation in operations if kind_of(operation) == "biome")
        + sum(1 for region in regions if region.get("kind") == "biome"),
        "regions": len(regions),
        "stamps": sum(1 for operation in operations if kind_of(operation) == "stamp"),
    }
    try:
        result = simulation.simulate(
            fields, cfg, bounds, factor, int(getattr(cfg, "seed", 0) or 0),
            settlements=settlements, roads=roads, edits=())
    except ValueError as exc:
        _reraise_bake(exc)
        raise
    folder = _cache_dir(world_dir, section["id"])
    os.makedirs(folder, exist_ok=True)
    refinement._save_arrays(folder, result, input_digest=_digest(operations))
    elevation = np.asarray(result["elevation"])
    radius = float(getattr(cfg, "radius_km", 6100.0) or 6100.0)
    section["bake"] = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "edit_digest": _digest(operations),
        "factor": factor,
        "fine_cell_km": round(math.pi * radius / height / factor, 2),
        "shape": [int(elevation.shape[0]), int(elevation.shape[1])],
        "carried": carried,
    }


def _reraise_bake(exc: ValueError) -> None:
    if exc.args and isinstance(exc.args[0], Text):
        raise exc
    text = str(exc)
    if "too small" in text:
        raise ValueError(Text("This section is too small to bake. Make it larger.")) from None
    if "too large" in text or "wider than" in text:
        raise ValueError(Text(
            "This section is too large to bake even at 2×. Make it smaller.")) from None
    raise ValueError(Text("This section could not be baked.")) from None


def _with_author(world_dir: str, fields: Mapping[str, np.ndarray], cfg, operations) -> Dict[str, Any]:
    from .biome_author import apply_author_biomes, author_field
    from .override import apply_elevation_nudges
    from .sphere import Grid

    copied = dict(fields)
    for name in ("elevation", "land", "biome_id", "canopy"):
        if isinstance(copied.get(name), np.ndarray):
            copied[name] = np.array(copied[name], copy=True)
    elevation = np.asarray(copied["elevation"], dtype=float)
    grid = Grid(elevation.shape[1], elevation.shape[0],
                float(getattr(cfg, "radius_km", 6100.0) or 6100.0), drawing=True)
    height_edits = [operation for operation in operations
                    if kind_of(operation) in ("sculpt", "stamp", "coast")]
    if height_edits:
        try:
            elevation = apply_elevation_nudges(grid, elevation, height_edits)
        except ValueError as exc:
            _reraise_bake(exc)
        copied["elevation"] = elevation
        sea = float(getattr(cfg, "sea_level_m", 0.0) or 0.0)
        if "land" in copied:
            copied["land"] = np.asarray(elevation) > sea
    biome_edits = [operation for operation in operations if kind_of(operation) == "biome"]
    if "biome_id" in copied:
        field = author_field(grid, biome_edits, world_dir=world_dir)
        if field is not None:
            land = copied.get("land")
            if land is None:
                land = np.asarray(elevation) > float(getattr(cfg, "sea_level_m", 0.0) or 0.0)
            canopy = copied.get("canopy")
            if canopy is None:
                canopy = np.zeros(np.asarray(copied["biome_id"]).shape, np.float32)
            biome, canopy, _mask = apply_author_biomes(
                copied["biome_id"], canopy, field, land=np.asarray(land),
                lake=copied.get("lake"), salt_pan=copied.get("salt_pan"))
            copied["biome_id"] = biome
            if "canopy" in fields:
                copied["canopy"] = canopy
    return copied


def _author_overlay(world_dir: str) -> Dict[str, Any]:
    """Named places and roads as the refinement reads them, without preparing politics.

    ``regional_refinement._settlements_in`` and ``roads_near`` take a lore
    overlay. Building that overlay prepares political divisions and can write
    them. A bake only needs the places and roads already saved, so this
    overlay is those records in the shape the two readers expect.
    """
    from .manifest import read_json

    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    if not isinstance(summary, Mapping):
        summary = {}
    features = []
    for group, prefix, category in (
            ("cradles", "C", "capitals"),
            ("secondary_centres", "s", "settlements"),
            ("towns", "t", "settlements")):
        for index, row in enumerate(summary.get(group) or [], 1):
            if not isinstance(row, Mapping):
                continue
            try:
                lat, lon = float(row["lat"]), float(row["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            features.append({
                "id": f"{prefix}{index}", "lat": lat, "lon": lon,
                "category": "ports" if row.get("port") else category,
            })
    routes = []
    geojson = read_json(os.path.join(world_dir, "world_features.geojson"), {}) or {}
    for feature in (geojson.get("features") if isinstance(geojson, Mapping) else None) or []:
        if not isinstance(feature, Mapping):
            continue
        props = feature.get("properties") if isinstance(feature.get("properties"), Mapping) else {}
        category = props.get("category")
        if category not in ("roads", "railways"):
            continue
        geometry = feature.get("geometry") if isinstance(feature.get("geometry"), Mapping) else {}
        coordinates = geometry.get("coordinates") if geometry.get("type") == "LineString" else None
        if not isinstance(coordinates, list) or len(coordinates) < 2:
            continue
        routes.append({
            "id": str(props.get("id") or feature.get("id") or "road"),
            "name": str(props.get("name") or ""),
            "kind": "railway" if category == "railways" else "road",
            "category": category,
            "endpoints": [],
            "segments": [coordinates],
        })
    return {"features": features, "routes": routes}


def _regions(world_dir: str, bounds: Sequence[float]) -> List[Mapping[str, Any]]:
    from .own_regions import load

    south, north, west, east = (float(value) for value in bounds)
    found = []
    for region in load(world_dir).get("regions") or []:
        lats: List[float] = []
        lons: List[float] = []
        for part in region.get("parts") or []:
            for ring in part.get("rings") or []:
                for point in ring:
                    if isinstance(point, (list, tuple)) and len(point) >= 2:
                        lons.append(float(point[0]))
                        lats.append(float(point[1]))
        if not lats:
            continue
        if max(lats) < south or min(lats) > north or max(lons) < west or min(lons) > east:
            continue
        found.append(region)
    return found


def _cache_dir(world_dir: str, ident: str) -> str:
    if not _ID.fullmatch(str(ident)):
        raise ValueError(Text("No section has that id."))
    root = os.path.join(world_dir, CACHE_DIR)
    if os.path.islink(root):
        raise ValueError(Text("The detail sections file must be a real file."))
    return os.path.join(root, ident)


def _drop_cache(world_dir: str, ident: str) -> None:
    folder = _cache_dir(world_dir, ident)
    if os.path.isdir(folder) and not os.path.islink(folder):
        remove_tree(folder)


def _status(section: Mapping[str, Any], stale: bool) -> Tuple[Text, Optional[Text]]:
    bake = section.get("bake") or None
    if stale:
        return (Text("{name} is stale", name=section["name"]),
                Text("This section was edited since its last bake."))
    if not bake:
        return Text("This section is baked."), None
    note = Text("Baked at {factor}×", factor=int(bake.get("factor") or section["factor"]))
    carried = bake.get("carried") or {}
    names = int(carried.get("names") or 0)
    biomes = int(carried.get("biomes") or 0)
    regions = int(carried.get("regions") or 0)
    stamps = int(carried.get("stamps") or 0)
    if names or biomes or regions or stamps:
        detail = Text(
            "Bake keeps {names} named places, {biomes} painted biomes, "
            "{regions} own regions and {stamps} stamps with the section.",
            names=names, biomes=biomes, regions=regions, stamps=stamps)
    else:
        detail = Text("This section is baked.")
    return note, detail


def _public(world_dir: str, document: Optional[Mapping[str, Any]], *,
            supported: bool, notice: Text) -> Dict[str, Any]:
    sections = []
    if document:
        for section in document["sections"]:
            operations = _operations(world_dir, section) if supported else []
            stale = _stale(section, operations) if supported else False
            note, detail = _status(section, stale)
            bake = section.get("bake")
            sections.append({
                "id": section["id"],
                "name": section["name"],
                "bounds": list(section["bounds"]),
                "factor": section["factor"],
                "stale": stale,
                "edit_count": len(operations),
                "kinds": sorted({kind_of(operation) for operation in operations} - {None}),
                "note": note,
                "detail": detail,
                "bake": None if not bake else {
                    "at": bake.get("at"),
                    "factor": bake.get("factor"),
                    "fine_cell_km": bake.get("fine_cell_km"),
                    "shape": bake.get("shape"),
                    "carried": bake.get("carried") or {},
                },
            })
    return sidecars({
        "supported": supported,
        "notice": notice,
        "sections": sections,
    })
