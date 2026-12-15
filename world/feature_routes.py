"""Saved route identity, hit-testing, highlighting, and durable edit records."""

from __future__ import annotations

import base64
import io
import os
from typing import Any, Mapping

import numpy as np
from PIL import Image

from .manifest import load_manifest, read_json, read_shared_json
from .read_cache import ReadCache


def _roles(source: Mapping[str, Any]) -> tuple[list[str], list[dict]]:
    civilization = source.get("civilization") or {}
    cradles = list(civilization.get("cradles") or [])
    secondary = list(civilization.get("secondary") or [])
    towns = list(civilization.get("towns") or [])
    return ([f"C{i + 1}" for i in range(len(cradles))]
            + [f"s{i + 1}" for i in range(len(secondary))]
            + [f"t{i + 1}" for i in range(len(towns))],
            cradles + secondary + towns)


def _nearest_role(point: np.ndarray, roles: list[str], places: list[dict],
                  width: int) -> str | None:
    if len(point) < 2:
        return None
    row, col = float(point[0]), float(point[1])
    best = None
    for role, place in zip(roles, places):
        try:
            py, px = float(place["row"]), float(place["col"])
        except (KeyError, TypeError, ValueError):
            continue
        dx = abs(px - col)
        dx = min(dx, width - dx)
        distance = (py - row) ** 2 + dx ** 2
        if best is None or distance < best[0]:
            best = (distance, role)
    # Older pathfinding endpoints can sit a few raster cells from a centre.
    # A far-away capital cannot turn an open end into a recorded connection.
    return best[1] if best and best[0] <= 3 ** 2 else None


def _endpoint_roles(paths, saved_roles, roles, places, width, *, infer=True):
    result = []
    for index, raw_path in enumerate(paths):
        path = np.asarray(raw_path)
        explicit = saved_roles[index] if index < len(saved_roles) else None
        if isinstance(explicit, (list, tuple)) and len(explicit) == 2:
            result.append(tuple(str(item) if item else None for item in explicit))
            continue
        if not infer or path.ndim != 2 or len(path) < 2:
            result.append((None, None))
            continue
        result.append((_nearest_role(path[0], roles, places, width),
                       _nearest_role(path[-1], roles, places, width)))
    return result


#: A road the author drew is known by the edit that drew it, not by its ends:
#: it may end in open country, and two drawn roads may join the same towns.
#: A sea lane the author drew or imported is known the same way.
DRAWN_ROAD_PREFIX = "settlement:road:drawn:"
DRAWN_SEA_LANE_PREFIX = "settlement:sea_lane:drawn:"
DRAWN_RAILWAY_PREFIX = "settlement:railway:drawn:"
DRAWN_RIVER_SERVICE_PREFIX = "settlement:river_service:drawn:"
#: The saved settlement's per-route lists for each kind: paths, ends, the
#: author edit each came from, and the author's names.
ROUTE_LISTS = (("road", "roads", "road_ends", "road_drawn", "road_names"),
               ("sea_lane", "sea_lanes", "sea_lane_roles", "sea_lane_drawn", "sea_lane_names"),
               ("railway", "railways", "railway_ends", "railway_drawn", "railway_names"),
               ("river_service", "river_services", "river_service_ends",
                "river_service_drawn", "river_service_names"))


def route_classes(settlement: Mapping[str, Any], kind: str) -> list:
    """Each saved route's kind on the ground: a road's kind (its rank where
    the world saved no kinds), a railway's line, ``sea_lane`` for a lane,
    or ``river_service`` for a navigable river service."""
    from .route_kinds import kinds_of, rail_kind, river_service_kind
    if kind == "road":
        return kinds_of(list(settlement.get("road_class") or []),
                        settlement.get("road_kind"))
    if kind == "railway":
        return [rail_kind(value) for value in settlement.get("railway_class") or []]
    if kind == "river_service":
        saved = list(settlement.get("river_service_class") or [])
        count = len(settlement.get("river_services") or [])
        return [river_service_kind(saved[i] if i < len(saved) else None) for i in range(count)]
    return ["sea_lane"] * len(settlement.get("sea_lanes") or [])


def drawn_road_name(name: Any, ends: Any, cities: Any, number: int,
                    kind: str = "road") -> str:
    """What a drawn road or sea lane is called: its own name, else the towns
    it joins."""
    from .route_kinds import route_noun
    text = str(name or "").strip()
    if text:
        return text
    noun = route_noun(kind)
    cities = cities if isinstance(cities, Mapping) else {}
    joined = [str(cities.get(str(role), role)) for role in (ends or []) if role]
    if len(joined) == 2:
        return f"{joined[0]}–{joined[1]} {noun}"
    if len(joined) == 1:
        return f"{noun.capitalize()} from {joined[0]}"
    return f"Drawn {noun} {number}"


def saved_routes(world_dir: str, shape: tuple[int, int] | None = None
                 ) -> list[dict[str, Any]]:
    """Return routes with stable endpoint-pair identities, including old worlds.

    A road the author drew is one route of its own, known by its edit
    (:data:`DRAWN_ROAD_PREFIX`), with ``drawn`` (the edit id), its ``name``
    if the author gave one and the places it ends at as ``roles``.
    """
    from .freshness import stat_stamp
    key = (os.path.realpath(world_dir), None if shape is None else tuple(int(n) for n in shape),
           tuple(stat_stamp(os.path.join(world_dir, name)) for name in ROUTE_INPUTS))
    routes = _ROUTES.get(key)
    if routes is None:
        routes = _transport_routes(world_dir, shape)
        _ROUTES.put(key, routes)
    return routes + saved_wall_routes(world_dir)


#: The saved routes of the last worlds read, by the files they come from: a
#: Compendium page, the cell inspector and the Sculptor ask for them per
#: request, and naming and measuring them is a tenth of a second at Quick.
#: Each caller gets its own copy.
_ROUTES = ReadCache(64 * 1024 * 1024, max_entries=4)
ROUTE_INPUTS = ("transport_source.json", "atlas_source.json", "world_config.json",
                "world_summary.json", "world_data.npz")


def _transport_routes(world_dir: str, shape: tuple[int, int] | None) -> list[dict[str, Any]]:
    from .transport_facts import read_transport_source, transport_records
    from types import SimpleNamespace
    compact = read_transport_source(world_dir)
    source = compact if compact is not None else read_json(os.path.join(world_dir, "atlas_source.json"), {}) or {}
    fact_names = {}
    if compact is not None:
        grid = compact["grid"]
        recorded_shape = (grid["height"], grid["width"])
        if shape is not None and tuple(shape) != recorded_shape:
            raise ValueError("Saved transport grid differs from the selected map")
        shape = recorded_shape
        config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
        summary = (read_shared_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
                   if config.get("save_json", True) else {})
        names = summary.get("names") or compact.get("names") or {}
        facts = transport_records(SimpleNamespace(**compact["settlement"]), names,
                                  grid=SimpleNamespace(h=shape[0], w=shape[1], radius_km=grid["radius_km"]))
        fact_names = {(row["kind"], row["index"]): row["name"] for row in facts}
    settlement = source.get("settlement") or {}
    if shape is None:
        with np.load(os.path.join(world_dir, "world_data.npz"),
                     allow_pickle=False) as saved:
            shape = tuple(saved["elevation"].shape)
    roles, places = _roles(source)
    result = []
    for kind, path_key, role_key, drawn_key, name_key in ROUTE_LISTS:
        paths = list(settlement.get(path_key) or [])
        saved_roles = list(settlement.get(role_key) or [])
        drawn = list(settlement.get(drawn_key) or [])
        given = list(settlement.get(name_key) or [])
        classes = route_classes(settlement, kind)
        svc_reaches = list(settlement.get("river_service_reaches") or []) if kind == "river_service" else []
        svc_dirs = list(settlement.get("river_service_direction") or []) if kind == "river_service" else []
        for index, path in enumerate(paths):
            if compact is not None and (kind, index) not in fact_names:
                continue  # Empty/one-point records do not establish a line.
            edit_id = drawn[index] if index < len(drawn) else None
            if not edit_id:
                continue
            ends = saved_roles[index] if index < len(saved_roles) else []
            extra = {}
            if kind == "river_service":
                extra["reaches"] = [int(r) for r in (svc_reaches[index] if index < len(svc_reaches) else [])]
                extra["direction"] = str(svc_dirs[index] if index < len(svc_dirs) else "both")
            result.append({
                "id": f"settlement:{kind}:drawn:{edit_id}",
                "kind": kind,
                "class": classes[index] if index < len(classes) else None,
                "roles": [str(role) for role in ends or [] if role],
                "path": np.asarray(path, dtype=int),
                "drawn": str(edit_id),
                "name": (given[index] if index < len(given) else None) or None,
                "number": sum(1 for key in drawn[:index + 1] if key),
                "endpoint_basis": "recorded",
                "source_name": fact_names.get((kind, index)),
                **extra,
            })
        keep = [index for index in range(len(paths))
                if not (index < len(drawn) and drawn[index])
                and (compact is None or (kind, index) in fact_names)]
        kept_classes = [classes[index] if index < len(classes) else None for index in keep]
        paths = [paths[index] for index in keep]
        saved_roles = [saved_roles[index] if index < len(saved_roles) else None for index in keep]
        endpoints = _endpoint_roles(
            paths, saved_roles, roles, places,
            shape[1], infer=compact is None)
        for index, path, pair, cls, explicit in zip(keep, paths, endpoints, kept_classes, saved_roles):
            if not pair[0] or not pair[1] or pair[0] == pair[1]:
                continue
            canonical = tuple(sorted(pair))
            extra = {}
            if kind == "river_service":
                extra["reaches"] = [int(r) for r in (svc_reaches[index] if index < len(svc_reaches) else [])]
                extra["direction"] = str(svc_dirs[index] if index < len(svc_dirs) else "both")
            result.append({
                "id": f"settlement:{kind}:{canonical[0]}~{canonical[1]}",
                "kind": kind,
                "class": cls,
                "roles": list(canonical),
                "path": np.asarray(path, dtype=int),
                "endpoint_basis": "recorded" if isinstance(explicit, (list, tuple)) and len(explicit) == 2 else "legacy_inferred",
                "source_name": fact_names.get((kind, index)),
                **extra,
            })
    return result


def saved_wall_routes(world_dir: str) -> list[dict[str, Any]]:
    """The author's walls (world/walls.py), selected, inspected and withdrawn
    as a drawn road is. A wall is not a route: nothing travels it and it
    joins no town, so it is never part of the transport record."""
    from .walls import saved_walls
    return [{
        "id": row["id"], "kind": "wall", "class": row.get("kind"), "roles": [],
        "path": np.asarray(row.get("cells") or [], dtype=int).reshape(-1, 2),
        "drawn": str(row.get("edit_id") or ""), "name": row.get("name") or None,
        "number": int(row.get("number") or 1), "endpoint_basis": "recorded",
        "source_name": row.get("name") or None,
    } for row in saved_walls(world_dir) if row.get("edit_id")]


def route_ends(route: Mapping[str, Any], shape: tuple[int, int]) -> list[list[float]]:
    """Longitude and latitude of a route's two ends.

    Saved with every route edit: a rebuild can renumber the places a route's
    roles name, and the ends say which places the author meant.
    """
    height, width = shape
    cells = np.asarray(route["path"], dtype=int).reshape(-1, 2)
    if len(cells) < 2:
        return []
    return [[round(-180.0 + (int(col) + 0.5) * 360.0 / width, 4),
             round(90.0 - (int(row) + 0.5) * 180.0 / height, 4)]
            for row, col in (cells[0], cells[-1])]


def _line_cells(path: np.ndarray, shape: tuple[int, int]
                ) -> tuple[np.ndarray, np.ndarray]:
    """Rows and columns of the cells a saved route's line is drawn through.

    Each segment steps cell by cell along its longer axis, rounding half to
    even, the short way round the date line; cells off the top or bottom of
    the grid are left out. Cells may repeat where segments meet.
    """
    height, width = shape
    path = np.asarray(path)
    if path.ndim != 2 or path.shape[1] < 2 or len(path) < 2:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    cells = path[:, :2].astype(np.int64)
    y0, x0 = cells[:-1, 0], cells[:-1, 1]
    y1, x1 = cells[1:, 0], cells[1:, 1]
    dx = x1 - x0
    x1 = np.where(dx > width // 2, x1 - width, np.where(dx < -width // 2, x1 + width, x1))
    steps = np.maximum(np.maximum(np.abs(y1 - y0), np.abs(x1 - x0)), 1)
    counts = steps + 1
    segment = np.repeat(np.arange(len(steps)), counts)
    step = np.arange(int(counts.sum())) - np.repeat(np.cumsum(counts) - counts, counts)
    # The same arithmetic, in the same order, as one segment at a time:
    # y0 + (y1 - y0) * step / steps, rounded half to even.
    rows = np.rint(y0[segment] + (y1 - y0)[segment] * step / steps[segment]).astype(np.int64)
    cols = np.rint(x0[segment] + (x1 - x0)[segment] * step / steps[segment]).astype(np.int64) % width
    inside = (rows >= 0) & (rows < height)
    return rows[inside], cols[inside]


def _line_mask(path: np.ndarray, shape: tuple[int, int], radius: int = 0
               ) -> np.ndarray:
    mask = np.zeros(shape, dtype=bool)
    rows, cols = _line_cells(path, shape)
    mask[rows, cols] = True
    for _ in range(max(0, int(radius))):
        grown = mask | np.roll(mask, 1, axis=1) | np.roll(mask, -1, axis=1)
        grown[1:] |= mask[:-1]
        grown[:-1] |= mask[1:]
        mask = grown
    return mask


def _line_reaches(path: np.ndarray, shape: tuple[int, int], row: int, col: int,
                  radius: int = 0) -> bool:
    """``_line_mask(path, shape, radius)[row, col]`` without drawing the grid.

    Growing the mask ``radius`` times by its four neighbours (round the date
    line, not over the poles) reaches every cell within ``radius`` steps, so
    a cell is in it when a line cell lies that many rows plus columns away.
    """
    rows, cols = _line_cells(path, shape)
    if not rows.size:
        return False
    across = np.abs(cols - int(col))
    across = np.minimum(across, shape[1] - across)
    return bool(np.any(np.abs(rows - int(row)) + across <= max(0, int(radius))))


def route_reference(world_dir: str, feature_id: str,
                    shape: tuple[int, int] | None = None) -> dict[str, Any]:
    for route in saved_routes(world_dir, shape):
        if route["id"] == feature_id:
            return route
    raise ValueError("The selected route is no longer present")


def route_name(world_dir: str, route: Mapping[str, Any], *,
               summary: Mapping[str, Any] | None = None) -> str:
    if route.get("source_name"):
        return str(route["source_name"])
    if summary is None:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = (summary.get("names") or {}).get("cities") or {}
    if route.get("drawn"):
        return drawn_road_name(route.get("name"), route.get("roles"), names,
                               int(route.get("number") or 1), str(route.get("kind") or "road"))
    first, second = route["roles"]
    joined = f"{names.get(first, first)}–{names.get(second, second)}"
    noun = {"road": "road", "sea_lane": "passage", "railway": "railway"}[route["kind"]]
    return f"{joined} {noun}"


def routes_at_cell(world_dir: str, row: int, col: int,
                   shape: tuple[int, int]) -> list[dict[str, Any]]:
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius = max(2, int(config.get("road_coarsen", 4)) // 2 + 1)
    matches = []
    for route in saved_routes(world_dir, shape):
        if _line_reaches(route["path"], shape, row, col, radius):
            matches.append(route)
    return matches


def route_selection_mask(world_dir: str, feature_id: str,
                         shape: tuple[int, int]) -> np.ndarray:
    route = route_reference(world_dir, feature_id, shape)
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    return _line_mask(route["path"], shape,
                      max(1, int(config.get("road_coarsen", 4)) // 3))


def _preview(selected: np.ndarray, avoid: np.ndarray) -> str:
    pixels = np.zeros((*selected.shape, 4), dtype=np.uint8)
    pixels[selected] = (232, 188, 92, 210)
    pixels[avoid] = (242, 132, 105, 145)
    pixels[selected & avoid] = (255, 222, 130, 240)
    stream = io.BytesIO()
    Image.fromarray(pixels, mode="RGBA").save(
        stream, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(
        stream.getvalue()).decode("ascii")


def build_route_feature_operation(
        world_dir: str, feature_id: str, action: str, *,
        latitude: float, longitude: float,
        expected_revision: str | None = None) -> dict[str, Any]:
    manifest = load_manifest(world_dir) or {}
    revision = str(manifest.get("active_revision") or "legacy")
    if expected_revision and str(expected_revision) != revision:
        raise RuntimeError(
            f"The active revision changed from {expected_revision} to {revision}")
    if str(action or "").lower() != "reroute":
        raise ValueError("Route action must be reroute")
    with np.load(os.path.join(world_dir, "world_data.npz"),
                 allow_pickle=False) as saved:
        shape = tuple(saved["elevation"].shape)
    route = route_reference(world_dir, feature_id, shape)
    if route.get("drawn"):
        from .route_kinds import route_noun
        noun = route_noun(route.get("kind"))
        tool = "Wall" if route.get("kind") == "wall" else "Road"
        raise ValueError(f"A {noun} you drew runs where you drew it: redraw it with "
                         f"the {tool} tool rather than rerouting it")
    latitude, longitude = float(latitude), float(longitude)
    if not np.isfinite(latitude) or not -90 <= latitude <= 90:
        raise ValueError("Route anchor latitude is invalid")
    if not np.isfinite(longitude):
        raise ValueError("Route anchor longitude is invalid")
    height, width = shape
    row = min(height - 1, max(0, int((90 - latitude) / 180 * height)))
    wrapped = (longitude + 180) % 360
    col = min(width - 1, max(0, int(wrapped / 360 * width)))
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    radius_km = 180.0
    planet_radius = float(config.get("radius_km", 6371.0))
    cells = max(2, int(round(radius_km / (np.pi * planet_radius / height))))
    yy = np.arange(height)[:, None]
    xx = np.arange(width)[None, :]
    dx = np.minimum(np.abs(xx - col), width - np.abs(xx - col))
    cos_lat = max(0.15, np.cos(np.deg2rad(latitude)))
    from .planar_grid import sheet_of
    sheet = sheet_of(config)
    if sheet is not None:
        # A flat world's sheet: square cells, its edges joined only on a torus.
        cells = max(2, int(round(radius_km / sheet.dy_km(height))))
        cos_lat = 1.0
        if not sheet.wraps:
            dx = np.abs(xx - col)
    avoid = (yy - row) ** 2 + (dx * cos_lat) ** 2 <= cells ** 2
    selected = route_selection_mask(world_dir, feature_id, shape)
    name = route_name(world_dir, route)
    operation = {
        "domain": "settlement",
        "action": "reroute",
        "feature_type": route["kind"],
        "feature_id": feature_id,
        "feature_name": name,
        "feature_action_label": f"Reroute {name}",
        "feature_roles": route["roles"],
        "feature_ends": route_ends(route, shape),
        "lat": round(latitude, 6),
        "lon": round(longitude, 6),
        "avoid_radius_km": radius_km,
    }
    return {
        "schema_version": 1,
        "active_revision": revision,
        "operation": operation,
        "preview_overlay": _preview(selected, avoid),
        "summary": {
            "feature_id": feature_id,
            "feature_name": name,
            "avoid_radius_km": radius_km,
            "statement": (
                "The coral area becomes expensive for this route only. Apply "
                "re-solves the same endpoint pair by least travel cost; it does "
                "not draw an arbitrary replacement line."
                + (" Endpoints are inferred from this older map; rebuild to record them explicitly."
                   if route.get("endpoint_basis") == "legacy_inferred" else "")),
            "endpoint_basis": route.get("endpoint_basis"),
        },
    }
