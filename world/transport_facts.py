"""Transport facts shared by generated descriptions and GeoJSON exports.

A solved or drawn line proves a mapped connection, not cargo volume, traffic,
institutional control or hazards. Endpoints must be explicitly recorded; a
nearby capital is never substituted for an unassigned end in open country.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace
import numpy as np

from .feature_routes import ROUTE_LISTS, drawn_road_name
from .freshness import stat_stamp
from .manifest import load_json
from .measurements import route_length_km
from .read_cache import ReadCache

VERSION = 1


class MissingSettlementLabel(ValueError):
    """A recorded endpoint has no entry in the transport name table."""


def read_transport_source(world_dir):
    """Modern recorded paths take precedence over optional illustrated inputs."""
    path = Path(world_dir) / "transport_source.json"
    if not path.exists():
        return None
    return resolve_transport_source(world_dir, load_json(path))


def resolve_transport_source(world_dir, source):
    """Use an independently saved settlement identity to fill a partial label table."""
    try:
        return validate_transport_source(source)
    except MissingSettlementLabel:
        # Some saved label tables are partial. Recover only identities
        # corroborated by both the town's saved grid cell and its saved name.
        from .manifest import read_shared_json
        summary = read_shared_json(str(Path(world_dir) / "world_summary.json"), {}) or {}
        if not isinstance(summary, dict) or not isinstance(summary.get("names"), dict):
            raise
        labels = summary["names"].get("cities") or {}
        cells = source["settlement"].get("route_places") or {}
        if not isinstance(labels, dict) or not isinstance(cells, dict):
            raise
        cities = dict(source["names"]["cities"])
        for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns")):
            for number, row in enumerate(summary.get(key) or [], 1):
                role = f"{prefix}{number}"
                if not isinstance(row, dict) or role in cities or not labels.get(role):
                    continue
                cell = [row.get("row"), row.get("col")]
                if all(type(n) is int for n in cell) and cells.get(role) == cell:
                    cities[role] = labels[role]
        return validate_transport_source({**source, "names": {**source["names"], "cities": cities}})


def validate_transport_source(source):
    """Validate the shared saved-route contract without guessing missing ends.

    Empty/missing endpoint lists are allowed for old records and open drawn
    paths. A supplied identity must actually name one of the saved places.
    """
    if (not isinstance(source, dict) or type(source.get("schema_version")) is not int
            or source["schema_version"] != VERSION):
        raise ValueError("Unsupported saved transport source")
    grid = source.get("grid") or {}
    if not isinstance(grid, dict) or any(type(grid.get(key)) is not int or grid[key] <= 0
                                       for key in ("width", "height")):
        raise ValueError("Saved transport grid dimensions are invalid")
    radius = grid.get("radius_km", 0)
    if type(radius) not in (int, float) or not math.isfinite(radius) or radius <= 0:
        raise ValueError("Saved transport planet radius is invalid")
    if "plane" in grid:
        plane = grid["plane"]
        if (not isinstance(plane, dict) or type(plane.get("cell_km")) not in (int, float)
                or not math.isfinite(plane["cell_km"]) or plane["cell_km"] <= 0
                or type(plane.get("wraps", False)) is not bool
                or type(plane.get("wraps_y", False)) is not bool
                or type(plane.get("adjacency_version", 1)) is not int
                or plane.get("adjacency_version", 1) not in (1, 2)):
            raise ValueError("Saved transport sheet dimensions or edge mode are invalid")
    settlement = source.get("settlement")
    if not isinstance(settlement, dict):
        raise ValueError("Saved transport paths are missing")
    if "sea_network_model" in settlement:
        from .settlement import SEA_NETWORK_MODELS
        model = settlement["sea_network_model"]
        if type(model) is not int or model not in SEA_NETWORK_MODELS:
            raise ValueError("Unsupported sea-lane network model")
    names = source.get("names")
    cities = names.get("cities") if isinstance(names, dict) else None
    if not isinstance(cities, dict) or any(not isinstance(key, str) or not key or
            not isinstance(value, str) or not value.strip() for key, value in cities.items()):
        raise ValueError("Saved transport settlement names are invalid")
    for kind, path_key, role_key, drawn_key, name_key in ROUTE_LISTS:
        for key in (path_key, role_key, drawn_key, name_key):
            if key in settlement and not isinstance(settlement[key], list):
                raise ValueError(f"Saved transport {key} must be a list")
        for pair in settlement.get(role_key, []):
            if pair is None or pair == []:
                continue
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError(f"Saved {kind} endpoints must contain two roles")
            for role in pair:
                if role is not None and role != "" and (not isinstance(role, str) or role not in cities):
                    raise MissingSettlementLabel(f"Saved {kind} endpoint names an unsaved settlement: {role!r}")
    for key in ("road_class", "road_kind", "railway_class",
                "river_service_class", "river_service_reaches", "river_service_direction"):
        if key in settlement and not isinstance(settlement[key], list):
            raise ValueError(f"Saved transport {key} must be a list")
    if "river_services" in settlement:
        from .river_service import RIVER_SERVICE_DIRECTIONS
        r_paths = settlement.get("river_services") or []
        r_ends = settlement.get("river_service_ends") or []
        r_reaches = settlement.get("river_service_reaches") or []
        r_dirs = settlement.get("river_service_direction") or []
        for idx in range(len(r_paths)):
            pair = r_ends[idx] if idx < len(r_ends) else None
            if (not isinstance(pair, list) or len(pair) != 2
                    or not pair[0] or not pair[1] or pair[0] == pair[1]):
                raise ValueError(f"Saved river_service {idx + 1} must record two distinct landings")
            reaches = r_reaches[idx] if idx < len(r_reaches) else None
            if (not isinstance(reaches, list) or not reaches
                    or any(type(item) is not int or item < 0 for item in reaches)):
                raise ValueError(f"Saved river_service {idx + 1} must record ordered navigable reach ids")
            direction = r_dirs[idx] if idx < len(r_dirs) else "both"
            if direction not in RIVER_SERVICE_DIRECTIONS:
                raise ValueError(f"Saved river_service {idx + 1} has invalid direction: {direction!r}")
    from .transport_integrity import native_route_issues
    issues, _counts = native_route_issues(source)
    if issues:
        raise ValueError("; ".join(issues[:10]))
    return source


def write_transport_source(world_dir, settlement, grid, names):
    """Keep the route evidence even when a build omits illustrated atlas data."""
    from pathlib import Path
    from .manifest import atomic_write_json
    payload = {}
    has_river_services = bool(getattr(settlement, "river_services", None))
    for kind, path_key, role_key, drawn_key, name_key in ROUTE_LISTS:
        if kind == "river_service" and not has_river_services:
            continue
        payload[path_key] = [np.asarray(path).tolist() for path in getattr(settlement, path_key, []) or []]
        for key in (role_key, drawn_key, name_key):
            payload[key] = list(getattr(settlement, key, []) or [])
    for key in ("road_class", "road_kind", "railway_class"):
        payload[key] = list(getattr(settlement, key, []) or [])
    if has_river_services:
        payload["river_service_class"] = list(getattr(settlement, "river_service_class", []) or [])
        payload["river_service_reaches"] = [
            [int(r) for r in row] for row in (getattr(settlement, "river_service_reaches", []) or [])
        ]
        payload["river_service_direction"] = [
            str(d or "both") for d in (getattr(settlement, "river_service_direction", []) or [])
        ]
    if getattr(settlement, "routing_model", None) is not None:
        payload["routing_model"] = settlement.routing_model
        if getattr(settlement, "road_network_model", None) is not None:
            payload["road_network_model"] = settlement.road_network_model
        if getattr(settlement, "sea_network_model", None) is not None:
            payload["sea_network_model"] = settlement.sea_network_model
        payload["route_places"] = {
            role: [int(row), int(col)] for role, row, col, _record in settlement._author_road_places()}
        payload["sea_lane_access"] = list(getattr(settlement, "sea_lane_access", []) or [])
    canal = getattr(settlement, "canal_mask", None)
    if canal is not None:
        # The land the author's canals open to ships (world/canals.py): the
        # lanes sail it, so the ground check counts it as sea. Only a world
        # with a canal writes it.
        payload["canal_cells"] = np.argwhere(np.asarray(canal, dtype=bool)).tolist()
    saved_grid = {"width": int(grid.w), "height": int(grid.h), "radius_km": float(grid.radius_km)}
    if getattr(grid, "plane", False):
        # A flat world's sheet: its routes are measured in straight steps.
        saved_grid["plane"] = {"cell_km": float(grid.cell_km), "wraps": bool(grid.wraps), "adjacency_version": 2}
        if grid.wraps and not getattr(grid, "wraps_y", True):
            saved_grid["plane"]["wraps_y"] = False
    source = {
        "schema_version": VERSION, "grid": saved_grid,
        "coordinate_units": "grid row, column", "settlement": payload,
        "names": {"cities": (names or {}).get("cities") or {}}}
    validate_transport_source(source)
    if payload.get("routing_model") is not None:
        from .transport_integrity import native_route_issues
        issues, _counts = native_route_issues(source, settlement.land,
            np.asarray(getattr(settlement.hyd, "lake", np.zeros_like(settlement.land)), dtype=bool))
        if issues:
            raise ValueError("Generated transport cannot be published: " + "; ".join(issues[:10]))
    atomic_write_json(str(Path(world_dir) / "transport_source.json"), source)


_NOUN = {"road": "road", "sea_lane": "passage", "railway": "railway", "river_service": "river service"}
_NAME_KEY = {kind: key for kind, *_, key in ROUTE_LISTS}


def _literal_name(settlement, kind, index):
    given = getattr(settlement, _NAME_KEY[kind], None) or []
    return str(given[index] or "").strip() if index < len(given) else ""


def connection_name(kind, endpoints, cities, *, drawn):
    """The default label for a known pair, including a drawn sea lane."""
    if drawn:
        return drawn_road_name(None, endpoints, cities, 0, kind)
    return f"{cities[endpoints[0]]}–{cities[endpoints[1]]} {_NOUN[kind]}"


def transport_records(settlement, names, *, grid=None) -> list[dict]:
    if settlement is None:
        return []
    cities = (names or {}).get("cities") or {}
    grid = grid if grid is not None else getattr(settlement, "g", None)
    rows = []
    for kind, path_key, role_key, drawn_key, _ in ROUTE_LISTS:
        paths = list(getattr(settlement, path_key, []) or [])
        ends = list(getattr(settlement, role_key, []) or [])
        drawn = list(getattr(settlement, drawn_key, []) or [])
        svc_reaches = list(getattr(settlement, "river_service_reaches", []) or []) if kind == "river_service" else []
        svc_dirs = list(getattr(settlement, "river_service_direction", []) or []) if kind == "river_service" else []
        drawn_number = 0
        for index, path in enumerate(paths):
            edit = drawn[index] if index < len(drawn) else None
            drawn_number += bool(edit)
            points = np.asarray(path)
            if points.size == 0:
                continue
            if points.ndim != 2 or points.shape[1] != 2 or not np.isfinite(points).all():
                raise ValueError(f"Invalid {kind} path {index + 1}")
            if len(points) < 2:
                continue
            if grid is None:
                raise ValueError("Transport measurements require the world's grid")
            if (np.any(points[:, 0] < 0) or np.any(points[:, 0] >= grid.h)
                    or np.any(points[:, 1] < 0) or np.any(points[:, 1] >= grid.w)):
                raise ValueError(f"{kind} path {index + 1} leaves the saved grid")
            pair = list(ends[index]) if index < len(ends) and isinstance(ends[index], (list, tuple)) else []
            pair = [str(value) if value else "" for value in pair]
            known = len(pair) == 2 and all(value in cities for value in pair) and pair[0] != pair[1]
            label = _literal_name(settlement, kind, index) if edit else ""
            if known:
                name = label or connection_name(kind, pair, cities, drawn=bool(edit))
            elif edit:
                name = drawn_road_name(label, pair, cities, drawn_number, kind)
            else:
                name = f"{_NOUN[kind].capitalize()} {index + 1}"
            fp_meta: dict = {"kind": kind, "ends": pair,
                             "radius_km": float(grid.radius_km), "grid": [int(grid.h), int(grid.w)]}
            extra_row: dict = {}
            if kind == "river_service":
                reaches = [int(r) for r in (svc_reaches[index] if index < len(svc_reaches) else [])]
                direction = str(svc_dirs[index] if index < len(svc_dirs) else "both")
                fp_meta["reaches"] = reaches
                fp_meta["direction"] = direction
                extra_row["reaches"] = reaches
                extra_row["direction"] = direction
            fingerprint = hashlib.sha256()
            fingerprint.update(np.asarray(points, dtype="<f8").tobytes())
            fingerprint.update(json.dumps(fp_meta, sort_keys=True).encode())
            rows.append({
                "id": f"{kind}_{index + 1}", "kind": kind, "index": index,
                "name": name, "endpoints": pair, "connection_known": known,
                "origin": cities.get(pair[0]) if len(pair) == 2 else None,
                "destination": cities.get(pair[1]) if len(pair) == 2 else None,
                "length_km": round(route_length_km(grid, points), 1),
                "source": "author" if edit or kind in ("railway", "river_service") else "simulation",
                "edit_id": str(edit) if edit else None,
                "source_fingerprint": fingerprint.hexdigest(),
                **extra_row,
            })
    return rows


def transport_features(settlement, names, *, grid) -> list[dict]:
    """One native-cell alignment and property contract for maps and dated state."""
    from .line_geometry import cell_centres, line_geometry
    from .recipe_roads import origin_of_edit
    from .route_kinds import ROAD_RANKS, kinds_of

    paths = {kind: key for kind, key, *_ in ROUTE_LISTS}
    classes = list(getattr(settlement, "road_class", []) or [])
    kinds = kinds_of(classes, getattr(settlement, "road_kind", None))
    rails = list(getattr(settlement, "railway_class", []) or [])
    out = []
    for row in transport_records(settlement, names, grid=grid):
        kind, index = row["kind"], row["index"]
        properties = {key: row[key] for key in ("id", "name", "length_km", "source_fingerprint")}
        properties["endpoints"] = [role for role in row["endpoints"] if role]
        if kind == "road":
            rank = classes[index] if index < len(classes) else "spur"
            properties.update(type="Road", route_class=rank)
            ground_kind = kinds[index] if index < len(kinds) else rank
            if ground_kind not in ROAD_RANKS:
                properties["road_kind"] = ground_kind
        elif kind == "railway":
            properties.update(type="Railway", route_class=rails[index] if index < len(rails) else "mainline",
                              source="author")
        elif kind == "river_service":
            svc_classes = list(getattr(settlement, "river_service_class", []) or [])
            properties.update(
                type="River Service",
                route_class=svc_classes[index] if index < len(svc_classes) else "river_service",
                direction=row.get("direction") or "both",
                reaches=list(row.get("reaches") or []),
                source="author",
            )
        else:
            properties.update(type="Sea Lane", route_class="sea_lane")
        if row["edit_id"]:
            properties.update(source="author", edit_id=row["edit_id"])
            origin = origin_of_edit({"id": row["edit_id"]})
            if origin:
                properties["origin"] = origin
        points = cell_centres(grid, getattr(settlement, paths[kind])[index])
        if getattr(grid, "plane", False):
            from .line_geometry import split_sheet_line
            lines = split_sheet_line(points, (360., 180.), wrap_rows=getattr(grid, "wraps_y", True)) if grid.wraps else [points.round(6).tolist()]
            geometry = ({"type": "LineString", "coordinates": lines[0]} if len(lines) == 1
                        else {"type": "MultiLineString", "coordinates": lines})
        else:
            geometry = line_geometry(points)
        out.append({"type": "Feature", "properties": properties, "geometry": geometry})
    return out


def transport_kind(row):
    kind = str((row.get("properties") or {}).get("type") or "").lower().replace("_", "").replace(" ", "")
    if kind == "sealane":
        return "sea_lane"
    if kind == "railway":
        return "railway"
    if kind == "riverservice":
        return "river_service"
    if "road" in kind or "highway" in kind:
        return "road"
    return None


def is_transport_feature(row) -> bool:
    return transport_kind(row) is not None and (row.get("geometry") or {}).get("type") in (
        "LineString", "MultiLineString")


#: The saved routes of the last worlds read, by the files they come from: a
#: book's Checks, the Travel tab and the Compendium each ask for them per
#: journey or page, and validating and drawing them is a tenth of a second on
#: a Quick world. Each caller gets its own copy.
_FEATURES = ReadCache(64 * 1024 * 1024, max_entries=4)
FEATURE_INPUTS = ("transport_source.json", "world_config.json", "world_summary.json",
                  "world_features.geojson")


def saved_transport_features(world_dir, *, _shared=False) -> list[dict]:
    """Prefer validated native routes; optional exports are a legacy fallback.

    A present empty source means no routes. A damaged source is an error, never
    permission to revive a different network from an older export.
    """
    key = (os.path.realpath(world_dir),
           tuple(stat_stamp(os.path.join(world_dir, name)) for name in FEATURE_INPUTS))
    # Read-only consumers project small facts without copying entire route geometries.
    kept = _FEATURES.peek(key) if _shared else _FEATURES.get(key)
    if kept is not None:
        return kept
    features = _saved_transport_features(world_dir)
    _FEATURES.put(key, features)
    return features


def _saved_transport_features(world_dir) -> list[dict]:
    root = Path(world_dir)

    def optional(name):
        try:
            value = load_json(root / name)
        except FileNotFoundError:
            return {}
        if not isinstance(value, dict):
            raise ValueError(f"{name} must contain an object")
        return value

    source = read_transport_source(root)
    if source is None:
        return [row for row in optional("world_features.geojson").get("features") or []
                if isinstance(row, dict) and is_transport_feature(row)]
    summary = optional("world_summary.json") if optional("world_config.json").get("save_json", True) else {}
    return transport_features(SimpleNamespace(**source["settlement"]), summary.get("names") or source["names"],
        grid=saved_grid(source))


def saved_grid(source):
    """The grid a saved transport source was laid on, as much of it as the
    route readers measure with: its size and radius, and on a flat world
    its sheet's cells (straight steps, world/measurements.route_length_km)."""
    grid = source["grid"]
    plane = grid.get("plane") if isinstance(grid.get("plane"), dict) else None
    if plane is not None:
        return SimpleNamespace(w=grid["width"], h=grid["height"], radius_km=grid["radius_km"],
                               plane=True, cell_km=float(plane["cell_km"]),
                               wraps=bool(plane.get("wraps")), wraps_y=plane.get("wraps_y", bool(plane.get("wraps"))))
    return SimpleNamespace(w=grid["width"], h=grid["height"], radius_km=grid["radius_km"])


def lore_routes(settlement, names):
    records = transport_records(settlement, names)
    # Drawing a route owns its geometry. Its label still follows the
    # endpoints unless the author supplied a literal name.
    routes = []
    for row in records:
        if not row["connection_known"]:
            continue
        literal = row["edit_id"] and _literal_name(settlement, row["kind"], row["index"])
        routes.append({
            "id": f"trade_{row['id']}", "name": row["name"], "origin": row["origin"],
            "destination": row["destination"], "endpoint_ids": row["endpoints"],
            "kind": row["kind"], "length_km": row["length_km"],
            "goods_traded": None, "major_hazard": None,
            "evidence": {"version": VERSION, "source": "world_features.geojson",
                         "feature_id": row["id"], "source_fingerprint": row["source_fingerprint"],
                         "origin": row["source"], "edit_id": row["edit_id"],
                         "method": "mapped_path_with_recorded_endpoints",
                         "limits": "A mapped connection; traffic, cargo and hazards are not measured."},
            "field_status": {"name": "author" if literal else "generated", "origin": "measured", "destination": "measured",
                             "length_km": "measured", "goods_traded": "unset", "major_hazard": "unset"},
        })
    coverage = {"mapped_paths": len(records), "named_connections": len(routes),
                "unassigned_endpoints": [row["id"] for row in records if not row["connection_known"]]}
    return routes, coverage
