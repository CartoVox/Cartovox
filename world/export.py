"""
Vector SVG & GeoJSON Export Suite for Fantasy Cartography.

Exports scalable vector maps for Adobe Illustrator, Inkscape, Photoshop,
and standard GeoJSON collections for GIS tools (QGIS, MapLibre, Leaflet).
"""

import json
import os
import zipfile
from typing import Dict, Any, List
import numpy as np

from .sphere import Grid


def _reach_geojson_geometry(grid: Grid, points: np.ndarray) -> dict:
    """Convert wrapped cell-space geometry into seam-safe lon/lat lines."""
    points = np.asarray(points, dtype=float)
    segments = [[]]
    previous_x = None
    for x, y in points:
        x = float(x) % grid.w
        if previous_x is not None and abs(x - previous_x) > grid.w / 2.0:
            segments.append([])
        lon = -180.0 + (x / grid.w) * 360.0
        lat = 90.0 - (float(y) / grid.h) * 180.0
        segments[-1].append([round(lon, 6), round(lat, 6)])
        previous_x = x
    segments = [line for line in segments if len(line) >= 2]
    if len(segments) == 1:
        return {"type": "LineString", "coordinates": segments[0]}
    return {"type": "MultiLineString", "coordinates": segments}


def _route_origin(edit_id) -> dict:
    """``{"origin": ...}`` for a road or sea lane a drawing or an imported map
    brought (blank_canvas, geojson, azgaar); empty for the Road tool's own."""
    from world.recipe_roads import origin_of_edit
    origin = origin_of_edit({"id": edit_id})
    return {"origin": origin} if origin else {}


def _route_length_km(grid: Grid, points: np.ndarray) -> float:
    points = np.asarray(points)
    if len(points) < 2:
        return 0.0
    rows = np.clip(points[:, 0], 0, grid.h - 1).astype(int)
    columns = np.mod(points[:, 1], grid.w).astype(int)
    xyz = grid.xyz[rows, columns]
    return float(np.arccos(np.clip(
        np.einsum("ij,ij->i", xyz[:-1], xyz[1:]), -1, 1)).sum()
        * grid.radius_km)


def _uncapitalled_centres(civ: Any) -> List[Dict[str, Any]]:
    """The regional centres of a world with no capital, else nothing.

    Both exports list capitals only. A world whose realms are left to the
    author (feature_edits.apply_realm_source) has none, so its regional
    centres -- the model's own hearths among them -- stand in for them.
    """
    if getattr(civ, "cradles", None):
        return []
    return [row for row in (getattr(civ, "secondary", None) or [])
            if isinstance(row, dict) and "row" in row and "col" in row]


def _centre_name(named_cities: Any, index: int) -> str:
    """A regional centre's map name, keyed ``s<n>`` like the name registry."""
    if isinstance(named_cities, dict) and named_cities.get(f"s{index}"):
        return str(named_cities[f"s{index}"])
    return f"Centre {index}"


def export_geojson(out_dir: str, grid: Grid, land: np.ndarray, hydro: Any,
                   civ: Any, fantasy: Any, settle: Any, names: Dict[str, Any]) -> str:
    """Generate a standard GeoJSON FeatureCollection."""
    from world.terrain_interchange import land_features
    features = [land_features(land)]
    named = names or {}

    # 1. Hearth Cities & Capitals
    cradles = getattr(civ, "cradles", [])
    named_cities = named.get("cities", {})
    named_realms = named.get("realms", {})

    for i, c in enumerate(cradles, 1):
        cid = f"C{i}"
        r, col = c["row"], c["col"]
        lat = float(grid.lat_deg[r])
        lon = float(grid.lon_deg[col])
        city_name = named_cities.get(cid, f"City {i}") if isinstance(named_cities, dict) else f"City {i}"
        realm_name = named_realms.get(cid, f"Realm {i}") if isinstance(named_realms, dict) else f"Realm {i}"

        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(lon, 4), round(lat, 4)]
            },
            "properties": {
                "id": cid,
                "name": city_name,
                "type": "Capital City",
                "realm": realm_name,
                "character": c.get("kind", "Agrarian Hearth"),
                "elevation_m": round(float(c.get("elev", 100.0)))
            }
        })

    # A world whose realms are left to the author has no capital, but it has
    # towns: its regional centres are then the top of the settlement
    # hierarchy, and without them the export would hold no place at all.
    for i, c in enumerate(_uncapitalled_centres(civ), 1):
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(float(grid.lon_deg[c["col"]]), 4),
                                round(float(grid.lat_deg[c["row"]]), 4)]
            },
            "properties": {
                "id": f"s{i}",
                "name": _centre_name(named_cities, i),
                "type": "Regional Centre",
                "character": c.get("kind", "Agrarian Hearth"),
                "elevation_m": round(float(c.get("elevation_m", c.get("elev", 100.0))))
            }
        })

    # 2. Places of Power
    if fantasy and hasattr(fantasy, "regions"):
        named_powers = named.get("powers", {})
        for i, reg in enumerate(fantasy.regions, 1):
            pid = f"P{i}"
            p_name = named_powers.get(pid, reg.get("name", f"Place of Power {i}")) if isinstance(named_powers, dict) else f"Place of Power {i}"
            lat = float(reg.get("lat", 0.0))
            lon = float(reg.get("lon", 0.0))
            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(lon, 4), round(lat, 4)]
                },
                "properties": {
                    "id": pid,
                    "name": p_name,
                    "type": "Place of Power",
                    "kind": reg.get("kind", "Magical Anomaly"),
                    "area_km2": round(float(reg.get("area_km2", 250000)))
                }
            })

    def route_name(roles, suffix, fallback):
        if len(roles or []) < 2:
            return fallback
        first = named_cities.get(str(roles[0]), str(roles[0]))
        second = named_cities.get(str(roles[1]), str(roles[1]))
        return f"{first}–{second} {suffix}"

    # 3. Roads (settle.roads holds (row, col) numpy arrays, not dicts).
    # Export the same ranks and seam-safe geometry the rendered maps use.
    if settle and hasattr(settle, "roads"):
        from world.feature_routes import drawn_road_name
        from world.route_kinds import ROAD_RANKS, kinds_of
        classes = list(getattr(settle, "road_class", []) or [])
        kinds = kinds_of(classes, getattr(settle, "road_kind", None))
        ends = list(getattr(settle, "road_ends", []) or [])
        drawn = list(getattr(settle, "road_drawn", []) or [])
        given = list(getattr(settle, "road_names", []) or [])
        drawn_number = 0
        for i, road in enumerate(settle.roads, 1):
            pts = np.asarray(road)
            edit_id = drawn[i - 1] if i <= len(drawn) else None
            if edit_id:
                drawn_number += 1
            if len(pts) >= 2:
                route_class = classes[i - 1] if i <= len(classes) else "spur"
                roles = ends[i - 1] if i <= len(ends) else []
                properties = {
                    "id": f"road_{i}",
                    "name": (drawn_road_name(given[i - 1] if i <= len(given) else None,
                                             roles, named_cities, drawn_number)
                             if edit_id else route_name(
                                 roles, "road", f"{route_class.title()} road {i}")),
                    "type": "Road",
                    "route_class": route_class,
                    "endpoints": [role for role in roles if role] if edit_id else list(roles),
                    "length_km": round(_route_length_km(grid, pts), 1),
                }
                kind = kinds[i - 1] if i <= len(kinds) else route_class
                if kind not in ROAD_RANKS:
                    # What the road is on the ground (world/route_kinds.py);
                    # route_class stays its rank.
                    properties["road_kind"] = kind
                if edit_id:
                    # The author's own: drawn with the Sculptor's Road tool or
                    # on the blank canvas, or brought by an imported map
                    # (origin, world/recipe_roads.py).
                    properties.update(source="author", edit_id=str(edit_id),
                                      **_route_origin(edit_id))
                features.append({
                    "type": "Feature",
                    "geometry": _reach_geojson_geometry(
                        grid, np.column_stack((pts[:, 1], pts[:, 0]))),
                    "properties": properties,
                })

    # 4. Sea lanes are authored by exactly the same route solver and belong in
    # vector exports rather than existing only as dotted pixels on two maps.
    if settle and hasattr(settle, "sea_lanes"):
        from world.feature_routes import drawn_road_name
        roles = list(getattr(settle, "sea_lane_roles", []) or [])
        drawn = list(getattr(settle, "sea_lane_drawn", []) or [])
        given = list(getattr(settle, "sea_lane_names", []) or [])
        drawn_number = 0
        for i, lane in enumerate(settle.sea_lanes, 1):
            pts = np.asarray(lane)
            edit_id = drawn[i - 1] if i <= len(drawn) else None
            if edit_id:
                drawn_number += 1
            if len(pts) < 2:
                continue
            endpoints = roles[i - 1] if i <= len(roles) else []
            properties = {
                "id": f"sea_lane_{i}",
                "name": (drawn_road_name(given[i - 1] if i <= len(given) else None,
                                         endpoints, named_cities, drawn_number, "sea_lane")
                         if edit_id else route_name(
                             endpoints, "passage", f"Sea lane {i}")),
                "type": "Sea Lane",
                "route_class": "sea_lane",
                "endpoints": ([role for role in endpoints if role] if edit_id
                              else list(endpoints)),
                "length_km": round(_route_length_km(grid, pts), 1),
            }
            if edit_id:
                # The author's own: drawn with the Road tool, or brought by
                # an imported map (world/recipe_roads.py).
                properties.update(source="author", edit_id=str(edit_id),
                                  **_route_origin(edit_id))
            features.append({
                "type": "Feature",
                "geometry": _reach_geojson_geometry(
                    grid, np.column_stack((pts[:, 1], pts[:, 0]))),
                "properties": properties,
            })

    # 4b. Railways: only the author's own, drawn with the Road tool or on
    # the blank canvas (world/route_kinds.py), laid like a drawn road.
    if settle and getattr(settle, "railways", None):
        from world.feature_routes import drawn_road_name
        lines = list(getattr(settle, "railway_class", []) or [])
        ends = list(getattr(settle, "railway_ends", []) or [])
        drawn = list(getattr(settle, "railway_drawn", []) or [])
        given = list(getattr(settle, "railway_names", []) or [])
        for i, rail in enumerate(settle.railways, 1):
            pts = np.asarray(rail)
            if len(pts) < 2:
                continue
            roles = ends[i - 1] if i <= len(ends) else []
            edit_id = drawn[i - 1] if i <= len(drawn) else None
            properties = {
                "id": f"railway_{i}",
                "name": drawn_road_name(given[i - 1] if i <= len(given) else None,
                                        roles, named_cities, i, "railway"),
                "type": "Railway",
                "route_class": lines[i - 1] if i <= len(lines) else "mainline",
                "endpoints": [role for role in roles if role],
                "length_km": round(_route_length_km(grid, pts), 1),
                "source": "author",
            }
            if edit_id:
                properties.update(edit_id=str(edit_id), **_route_origin(edit_id))
            features.append({
                "type": "Feature",
                "geometry": _reach_geojson_geometry(
                    grid, np.column_stack((pts[:, 1], pts[:, 0]))),
                "properties": properties,
            })

    # 5. Canonical river reaches. These are the same directed graph and
    # sub-cell geometry used by the dashboard and illustrated atlas.
    for reach in getattr(hydro, "river_reaches", []):
        geometry = _reach_geojson_geometry(
            grid, np.asarray(reach.get("geometry_xy", []), dtype=float))
        if not geometry.get("coordinates"):
            continue
        features.append({
            "type": "Feature",
            "geometry": geometry,
            "properties": {
                "id": f"river_reach_{int(reach['id'])}",
                "type": "River Reach",
                "stream_order": int(reach.get("stream_order", 1)),
                "morphology": str(reach.get("morphology", "unknown")),
                "length_km": round(float(reach.get("length_km", 0.0)), 3),
                "mean_discharge_m3s": round(float(
                    reach.get("mean_discharge_m3s", 0.0)), 4),
                "minimum_discharge_m3s": round(float(
                    reach.get("minimum_discharge_m3s", 0.0)), 4),
                "peak_discharge_m3s": round(float(
                    reach.get("peak_discharge_m3s", 0.0)), 4),
                "bankfull_width_m": round(float(
                    reach.get("bankfull_width_m", 0.0)), 3),
                "bankfull_depth_m": round(float(
                    reach.get("bankfull_depth_m", 0.0)), 3),
                "floodplain_width_km": round(float(
                    reach.get("floodplain_width_km", 0.0)), 3),
                "upstream_reaches": [int(value) for value in
                                     reach.get("upstream_reaches", [])],
                "downstream_reach": int(reach.get("downstream_reach", -1)),
            },
        })

    # 6. Lake graph nodes expose regime and solved annual water balance. The
    # raster archive contains the full shoreline and depth fields.
    for lake in getattr(hydro, "lake_nodes", []):
        row, col = divmod(int(lake.pit), grid.w)
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [round(float(grid.lon_deg[col]), 6),
                                round(float(grid.lat_deg[row]), 6)],
            },
            "properties": {
                "id": f"lake_{int(lake.id)}",
                "type": "Lake Node",
                "regime": str(lake.regime),
                "hydrologically_open": bool(lake.hydrologically_open),
                "area_km2": round(float(lake.area_km2), 3),
                "volume_km3": round(float(lake.volume_km3), 4),
                "maximum_depth_m": round(float(lake.maximum_depth_m), 3),
                "outflow_m3yr": round(float(lake.outflow_m3yr), 3),
                "residence_time_years": round(float(
                    lake.residence_time_years), 4),
            },
        })

    geojson = {
        "type": "FeatureCollection",
        "name": named.get("world", "FantasyWorld"),
        "features": features
    }

    out_path = os.path.join(out_dir, "world_features.geojson")
    with open(out_path, "w", encoding="utf-8") as f:
        # Compact: this file is read by machines and ran to twenty megabytes
        # with indentation. The features are unchanged.
        json.dump(geojson, f, separators=(",", ":"))

    return out_path


def _contour_paths(field: np.ndarray, level: float, sx: float, sy: float,
                   *, min_points: int = 4) -> list[str]:
    """Trace `field` at `level` and return SVG path data, one per closed run.

    Marching squares interpolates *between* cell centres, so the line lands
    where the field genuinely crosses the level rather than on a cell edge.
    Given real elevation and level 0 that is the coastline the simulation
    solved for; given a binary mask and level 0.5 it is the midpoint between
    wet and dry cells, which is the best estimate a mask supports.

    Matplotlib is already a dependency and its contour generator is the same
    marching-squares implementation the relief renderer relies on, so this
    introduces nothing new to install.
    """
    import matplotlib
    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt

    figure = plt.figure()
    try:
        axes = figure.add_subplot()
        contours = axes.contour(np.asarray(field, dtype=float), levels=[level])
        segments = [np.asarray(segment) for segment in contours.allsegs[0]]
    finally:
        plt.close(figure)

    paths = []
    for segment in segments:
        if len(segment) < min_points:
            continue
        # Contour coordinates are (column, row) in cell units.
        points = np.column_stack(
            [segment[:, 0] * sx, segment[:, 1] * sy])
        # A shape smaller than a single output pixel carries no information
        # and costs as many bytes as a continent's worth of coastline. At a
        # 720-wide grid the contour tracer emits thousands of these.
        span = points.max(axis=0) - points.min(axis=0)
        if span[0] < 1.0 and span[1] < 1.0:
            continue
        closed = (abs(points[0][0] - points[-1][0]) < 1e-6
                  and abs(points[0][1] - points[-1][1]) < 1e-6)
        # One decimal place. The sheet is 1920 px wide, so a tenth of a pixel
        # is already past anything a renderer can show, and the second decimal
        # was a fifth of the file.
        body = " ".join(
            f'{"M" if index == 0 else "L"} {x:.1f} {y:.1f}'
            for index, (x, y) in enumerate(points))
        paths.append(body + (" Z" if closed else ""))
    return paths


def _svg_escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _reading_direction(points):
    """Points ordered so the text runs left to right."""
    if len(points) >= 2 and points[-1][0] < points[0][0]:
        return list(reversed(points))
    return list(points)


def _extend_ends(points, by):
    """The polyline carried straight on at both ends by `by` pixels."""
    out = list(points)
    (x0, y0), (x1, y1) = out[0], out[1]
    length = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 or 1.0
    out.insert(0, (x0 - (x1 - x0) / length * by, y0 - (y1 - y0) / length * by))
    (xa, ya), (xb, yb) = out[-2], out[-1]
    length = ((xb - xa) ** 2 + (yb - ya) ** 2) ** 0.5 or 1.0
    out.append((xb + (xb - xa) / length * by, yb + (yb - ya) / length * by))
    return out


def _crosses_seam(points, width):
    return any(abs(a[0] - b[0]) > width * 0.5 for a, b in zip(points, points[1:]))


def _path_d(points):
    return " ".join(f'{"M" if k == 0 else "L"} {x:.1f} {y:.1f}'
                    for k, (x, y) in enumerate(points))


def _river_polylines(hydro: Any, sx: float, sy: float, limit: int = 30):
    """The trunk of each major river as a screen polyline, largest first.

    A live simulation carries whole channels; a saved world carries reaches.
    From reaches the trunk is walked upstream from each mouth along the
    predecessor carrying the most water, so the name sits on the main stem.
    """
    rivers = sorted(getattr(hydro, "rivers", []) or [],
                    key=lambda r: -float(r.get("drainage_km2", 0.0)))
    out = []
    if rivers:
        width = None
        for river in rivers[:limit]:
            path = np.asarray(river.get("path", []), dtype=np.int64)
            if len(path) < 3:
                continue
            if width is None:
                width = getattr(hydro, "grid_width", None)
            out.append(river)
        return [("live", river) for river in out]
    reaches = [r for r in getattr(hydro, "river_reaches", []) or []
               if len(r.get("geometry_xy", [])) >= 2]
    if not reaches:
        return []
    by_id = {int(r.get("id", -1)): r for r in reaches}
    if all("upstream_reaches" in r for r in reaches):
        # The saved graph names each reach's upstream reaches; follow the
        # one carrying the most water from every mouth to its source.
        mouths = sorted((r for r in reaches if int(r.get("downstream_reach", -1)) < 0),
                        key=lambda r: -float(r.get("mean_discharge_m3s", 0.0)))
        chains = []
        for mouth in mouths[:limit * 2]:
            chain = [mouth]
            seen = {int(mouth.get("id", -1))}
            current = mouth
            while len(chain) < 600:
                feeders = [by_id[i] for i in current.get("upstream_reaches", [])
                           if i in by_id and i not in seen]
                if not feeders:
                    break
                # The main stem is the highest-order feeder; a lake outflow
                # can carry more water than the trunk and still be a side
                # stream. Among equal orders, the most water, then the one
                # that goes on.
                current = max(feeders, key=lambda r: (
                    int(r.get("stream_order", 1)),
                    float(r.get("mean_discharge_m3s", 0.0)),
                    len(r.get("upstream_reaches", [])),
                    float(r.get("length_km", 0.0))))
                seen.add(int(current.get("id", -1)))
                chain.append(current)
            points = []
            for reach in reversed(chain):
                for x, y in reach["geometry_xy"]:
                    point = (float(x) * sx, float(y) * sy)
                    if not points or points[-1] != point:
                        points.append(point)
            length = sum(float(r.get("length_km", 0.0)) for r in chain)
            chains.append((length, float(mouth.get("mean_discharge_m3s", 0.0)), points))
        chains.sort(key=lambda row: (-row[1], -row[0]))
        return [("saved", points) for _length, _flow, points in chains[:limit]]
    by_end = {}
    starts = set()
    for reach in reaches:
        first = tuple(round(float(v), 2) for v in reach["geometry_xy"][0])
        last = tuple(round(float(v), 2) for v in reach["geometry_xy"][-1])
        reach["_first"], reach["_last"] = first, last
        by_end.setdefault(last, []).append(reach)
        starts.add(first)
    mouths = sorted((r for r in reaches if r["_last"] not in starts),
                    key=lambda r: -float(r.get("mean_discharge_m3s", 0.0)))
    chains = []
    for mouth in mouths[:limit * 2]:
        chain = [mouth]
        seen = {id(mouth)}
        current = mouth
        while len(chain) < 400:
            candidates = [r for r in by_end.get(current["_first"], [])
                          if id(r) not in seen]
            if not candidates:
                break
            current = max(candidates,
                          key=lambda r: float(r.get("mean_discharge_m3s", 0.0)))
            seen.add(id(current))
            chain.append(current)
        points = [chain[-1]["geometry_xy"][0]]
        for reach in reversed(chain):
            points.append(reach["geometry_xy"][-1])
        length = sum(float(r.get("length_km", 0.0)) for r in chain)
        chains.append((length, float(mouth.get("mean_discharge_m3s", 0.0)),
                       [(float(x) * sx, float(y) * sy) for x, y in points]))
    chains.sort(key=lambda row: (-row[1], -row[0]))
    return [("saved", points) for _length, _flow, points in chains[:limit]]


def _feature_name_paths(grid: Grid, land: np.ndarray, elevation, hydro: Any,
                        named: Dict[str, Any], sx: float, sy: float,
                        width: int):
    lines = []
    from .analysis import numbered
    # Which measured rank each feature number names (world/analysis.numbered).
    order = named.get("feature_order") if isinstance(named.get("feature_order"), dict) else {}
    range_names = named.get("ranges") if isinstance(named.get("ranges"), dict) else {}
    if range_names and elevation is not None:
        from .analysis import label_components
        from .labels import spine
        high = np.asarray(land, bool) & (np.asarray(elevation, float) > 1800.0)
        try:
            _lab, comps = label_components(grid, high, min_area_km2=25000.0)
        except Exception:
            comps = []
        for i, comp in numbered(comps, order.get("ranges"), 40):
            name = range_names.get(f"M{i}")
            if not name:
                continue
            cells = comp["cells"]
            if len(cells) < 6:
                continue
            points = [((c + 0.5) * sx, (r + 0.5) * sy) for r, c in spine(cells)]
            if len(points) < 3 or _crosses_seam(points, width):
                continue
            points = _reading_direction(points)
            ident = f"name-range-{i}"
            lines.append(f'    <path id="{ident}" class="name-path" d="{_path_d(points)}"/>')
            lines.append(f'    <text class="range-label"><textPath xlink:href="#{ident}" href="#{ident}" '
                         f'startOffset="50%" text-anchor="middle">{_svg_escape(name)}</textPath></text>')
    river_names = named.get("rivers") if isinstance(named.get("rivers"), dict) else {}
    if river_names:
        for i, (kind, river) in numbered(list(_river_polylines(hydro, sx, sy)), order.get("rivers")):
            name = river_names.get(f"R{i}")
            if not name:
                continue
            if kind == "live":
                path = np.asarray(river.get("path", []), dtype=np.int64)
                points = [((int(idx) % grid.w + 0.5) * sx, (int(idx) // grid.w + 0.5) * sy)
                          for idx in path]
            else:
                points = river
            if len(points) < 3 or _crosses_seam(points, width):
                continue
            # A name needs a channel at least as long as itself. A river a
            # little short of that has its name path carried straight on
            # past source and mouth, as an atlas lets a name overhang a
            # short river; one much shorter keeps its name for the
            # gazetteer rather than a clipped fragment on the sheet.
            # Letters should not wobble on a D8 channel: the name follows
            # the river's course, not every cell of it.
            from .labels import _smooth_polyline
            points = _reading_direction(_smooth_polyline(points, window=7))
            run = sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
                      for a, b in zip(points, points[1:]))
            need = len(name) * 5.3 + 8.0
            if run < need * 0.45:
                continue
            if run < need:
                points = _extend_ends(points, (need - run) / 2.0 + 4.0)
            ident = f"name-river-{i}"
            lines.append(f'    <path id="{ident}" class="name-path" d="{_path_d(points)}"/>')
            lines.append(f'    <text class="river-label" dy="-3"><textPath xlink:href="#{ident}" href="#{ident}" '
                         f'startOffset="50%" text-anchor="middle">{_svg_escape(name)}</textPath></text>')
    return lines


def export_svg(out_dir: str, grid: Grid, land: np.ndarray, hydro: Any,
               civ: Any, fantasy: Any, settle: Any, names: Dict[str, Any],
               width: int = 1920, height: int = 960,
               elevation: np.ndarray | None = None) -> str:
    """Generate a layered SVG map with clean grouped vectors."""
    vectors_dir = os.path.join(out_dir, "vectors")
    os.makedirs(vectors_dir, exist_ok=True)

    named = names or {}
    world_name = named.get("world", "THE REALM")

    # SVG Header
    svg = [
        # xlink is declared because the name paths carry xlink:href beside
        # href: SVG 2's bare href is not read by older Illustrator and
        # Affinity, which then set every range and river name in a heap.
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'version="1.1" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        f'  <defs>',
        f'    <style>',
        f'      .ocean {{ fill: #d8e5e8; }}',
        f'      .land {{ fill: #f3efe6; stroke: #3a2e22; stroke-width: 1.5; stroke-linejoin: round; fill-rule: evenodd; }}',
        f'      .lake {{ fill: #cfe0ea; stroke: #547e98; stroke-width: 1; }}',
        f'      .river {{ fill: none; stroke: #547e98; stroke-width: 1.5; stroke-linecap: round; }}',
        f'      .road {{ fill: none; stroke: #995533; stroke-width: 1.2; stroke-dasharray: 4,3; }}',
        f'      .city-dot {{ fill: #c9a658; stroke: #2b1f14; stroke-width: 2; }}',
        f'      .city-label {{ font-family: Georgia, serif; font-size: 14px; fill: #2b1f14; font-weight: bold; }}',
        f'      .power-star {{ fill: #8b5cf6; stroke: #3b0764; stroke-width: 1.5; }}',
        f'      .title-text {{ font-family: Cinzel, Georgia, serif; font-size: 28px; fill: #3a2e22; font-weight: bold; letter-spacing: 2px; }}',
        f'      .name-path {{ fill: none; stroke: none; }}',
        f'      .range-label {{ font-family: Cinzel, Georgia, serif; font-size: 13px; letter-spacing: 3px; fill: #5a4632; text-transform: uppercase; }}',
        f'      .river-label {{ font-family: Georgia, serif; font-style: italic; font-size: 8.5px; fill: #3f6a86; }}',
        f'    </style>',
        f'  </defs>',
        f'  <!-- Layer 1: Ocean Background -->',
        f'  <g id="layer-ocean">',
        f'    <rect width="{width}" height="{height}" class="ocean"/>',
        f'  </g>',
        f'  <!-- Layer 2: Landmasses -->',
        f'  <g id="layer-landmasses">'
    ]

    # Convert landmask to pixel paths (simple contour scanlines)
    h, w = land.shape
    sx = width / w
    sy = height / h

    # Build land polygons.
    #
    # This used to emit one <rect> per run of land cells, sampling every other
    # row — 4,146 rectangles for a 1440x720 world. That is the raster restated
    # in SVG, not a vector map: zooming in gave crisp *squares* and a stroke
    # drawn around every one of them, which is worse than the smooth raster it
    # was meant to improve on. A file whose entire purpose is to stay sharp at
    # any magnification has to carry the actual coastline.
    for path_data in _contour_paths(
            elevation if elevation is not None else land.astype(float),
            0.0 if elevation is not None else 0.5, sx, sy):
        svg.append(f'    <path d="{path_data}" class="land"/>')

    svg.append('  </g>')

    svg.append('  <!-- Layer 2b: Inland water -->')
    svg.append('  <g id="layer-lakes">')
    lake = np.asarray(getattr(hydro, "lake", np.zeros(land.shape)), dtype=float)
    if lake.any():
        for path_data in _contour_paths(lake, 0.5, sx, sy):
            svg.append(f'    <path d="{path_data}" class="lake"/>')
    svg.append('  </g>')

    # Layer 3: Roads
    svg.append('  <!-- Layer 3: Roads & Trade Routes -->')
    svg.append('  <g id="layer-roads">')
    if settle and hasattr(settle, "roads"):
        for road in settle.roads:
            pts = np.asarray(road)
            if len(pts) >= 2:
                d_str = " ".join([f'{"M" if k==0 else "L"} {pt[1]*sx:.1f} {pt[0]*sy:.1f}' for k, pt in enumerate(pts)])
                svg.append(f'    <path d="{d_str}" class="road"/>')
    svg.append('  </g>')
    if settle and getattr(settle, "railways", None):
        # The author's railways: a line with ties across it.
        svg.append('  <g id="layer-railways">')
        for rail in settle.railways:
            pts = np.asarray(rail)
            if len(pts) >= 2:
                d_str = " ".join([f'{"M" if k==0 else "L"} {pt[1]*sx:.1f} {pt[0]*sy:.1f}' for k, pt in enumerate(pts)])
                svg.append(f'    <path d="{d_str}" fill="none" stroke="#24201c" stroke-width="0.9"/>')
                svg.append(f'    <path d="{d_str}" fill="none" stroke="#24201c" stroke-width="3.4" '
                           f'stroke-dasharray="0.7,4.2"/>')
        svg.append('  </g>')

    # Layer 4: Hydrology V2 canonical river geometry
    svg.append('  <!-- Layer 4: Directed river reaches -->')
    svg.append('  <g id="layer-rivers">')
    for reach in getattr(hydro, "river_reaches", []):
        points = np.asarray(reach.get("geometry_xy", []), dtype=float)
        if len(points) < 2:
            continue
        segments = [[]]
        previous_x = None
        for x, y in points:
            x = float(x) % grid.w
            if previous_x is not None and abs(x - previous_x) > grid.w / 2.0:
                segments.append([])
            segments[-1].append((x * sx, float(y) * sy))
            previous_x = x
        width_value = np.clip(
            0.65 + 0.20 * int(reach.get("stream_order", 1)), 0.75, 3.2)
        for segment in segments:
            if len(segment) < 2:
                continue
            path_data = " ".join(
                f'{"M" if index == 0 else "L"} {x:.2f} {y:.2f}'
                for index, (x, y) in enumerate(segment))
            svg.append(
                f'    <path d="{path_data}" class="river" '
                f'style="stroke-width:{float(width_value):.2f}"/>')
    svg.append('  </g>')

    # Layer 4b: names set along the features they name. A range reads
    # along its crest and a river along its channel, as on a printed atlas;
    # <textPath> keeps that true at every zoom.
    svg.append('  <!-- Layer 4b: Range and river names along their paths -->')
    svg.append('  <g id="layer-feature-names">')
    for line in _feature_name_paths(grid, land, elevation, hydro, named, sx, sy,
                                    width):
        svg.append(line)
    svg.append('  </g>')

    # Layer 5: Cities & Capitals
    svg.append('  <!-- Layer 5: Settlements & Capitals -->')
    svg.append('  <g id="layer-settlements">')
    cradles = getattr(civ, "cradles", [])
    named_cities = named.get("cities", {})

    for i, c in enumerate(cradles, 1):
        cid = f"C{i}"
        cx = c["col"] * sx
        cy = c["row"] * sy
        city_name = named_cities.get(cid, f"City {i}") if isinstance(named_cities, dict) else f"City {i}"
        svg.append(f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" class="city-dot"/>')
        svg.append(f'    <text x="{cx + 10:.1f}" y="{cy + 4:.1f}" class="city-label">{_svg_escape(city_name)}</text>')
    # No capitals (realms left to the author): draw the regional centres, as
    # the GeoJSON lists them, so the sheet is not a map without a town.
    for i, c in enumerate(_uncapitalled_centres(civ), 1):
        cx = c["col"] * sx
        cy = c["row"] * sy
        city_name = _centre_name(named_cities, i)
        svg.append(f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" class="city-dot"/>')
        svg.append(f'    <text x="{cx + 8:.1f}" y="{cy + 4:.1f}" class="city-label">{_svg_escape(city_name)}</text>')
    svg.append('  </g>')

    # Layer 6: Places of Power
    svg.append('  <!-- Layer 6: Places of Power -->')
    svg.append('  <g id="layer-places-of-power">')
    if fantasy and hasattr(fantasy, "regions"):
        named_powers = named.get("powers", {})
        for i, reg in enumerate(fantasy.regions, 1):
            pid = f"P{i}"
            px = ((reg.get("lon", 0.0) + 180.0) / 360.0) * width
            py = ((90.0 - reg.get("lat", 0.0)) / 180.0) * height
            p_name = named_powers.get(pid, reg.get("name", f"Site {i}")) if isinstance(named_powers, dict) else f"Site {i}"
            svg.append(f'    <polygon points="{px:.1f},{py-7:.1f} {px+7:.1f},{py+7:.1f} {px-7:.1f},{py+7:.1f}" class="power-star"/>')
            svg.append(f'    <text x="{px + 10:.1f}" y="{py + 4:.1f}" class="city-label" fill="#6d28d9">{_svg_escape(p_name)}</text>')
    svg.append('  </g>')

    # Header Title Banner
    svg.append(f'  <text x="{width // 2}" y="45" text-anchor="middle" class="title-text">— {_svg_escape(str(world_name).upper())} —</text>')
    svg.append('</svg>')

    out_path = os.path.join(vectors_dir, "world_map.svg")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(svg))

    return out_path


def export_vector_bundle(out_dir: str, grid: Grid, land: np.ndarray, hydro: Any,
                         civ: Any, fantasy: Any, settle: Any, names: Dict[str, Any],
                         elevation: np.ndarray | None = None) -> str:
    """Generate both SVG and GeoJSON and package them into vectors_bundle.zip."""
    svg_path = export_svg(out_dir, grid, land, hydro, civ, fantasy, settle, names,
                          elevation=elevation)
    geojson_path = export_geojson(out_dir, grid, land, hydro, civ, fantasy, settle, names)

    zip_path = os.path.join(out_dir, "vectors_bundle.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        zipf.write(svg_path, os.path.basename(svg_path))
        zipf.write(geojson_path, os.path.basename(geojson_path))

    return zip_path
