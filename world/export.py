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


def export_geojson(out_dir: str, grid: Grid, land: np.ndarray, hydro: Any,
                   civ: Any, fantasy: Any, settle: Any, names: Dict[str, Any]) -> str:
    """Generate a standard GeoJSON FeatureCollection."""
    features = []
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
        classes = list(getattr(settle, "road_class", []) or [])
        ends = list(getattr(settle, "road_ends", []) or [])
        for i, road in enumerate(settle.roads, 1):
            pts = np.asarray(road)
            if len(pts) >= 2:
                route_class = classes[i - 1] if i <= len(classes) else "spur"
                roles = ends[i - 1] if i <= len(ends) else []
                features.append({
                    "type": "Feature",
                    "geometry": _reach_geojson_geometry(
                        grid, np.column_stack((pts[:, 1], pts[:, 0]))),
                    "properties": {
                        "id": f"road_{i}",
                        "name": route_name(
                            roles, "road", f"{route_class.title()} road {i}"),
                        "type": "Road",
                        "route_class": route_class,
                        "endpoints": list(roles),
                        "length_km": round(_route_length_km(grid, pts), 1),
                    }
                })

    # 4. Sea lanes are authored by exactly the same route solver and belong in
    # vector exports rather than existing only as dotted pixels on two maps.
    if settle and hasattr(settle, "sea_lanes"):
        roles = list(getattr(settle, "sea_lane_roles", []) or [])
        for i, lane in enumerate(settle.sea_lanes, 1):
            pts = np.asarray(lane)
            if len(pts) < 2:
                continue
            endpoints = roles[i - 1] if i <= len(roles) else []
            features.append({
                "type": "Feature",
                "geometry": _reach_geojson_geometry(
                    grid, np.column_stack((pts[:, 1], pts[:, 0]))),
                "properties": {
                    "id": f"sea_lane_{i}",
                    "name": route_name(
                        endpoints, "passage", f"Sea lane {i}"),
                    "type": "Sea Lane",
                    "route_class": "sea_lane",
                    "endpoints": list(endpoints),
                    "length_km": round(_route_length_km(grid, pts), 1),
                },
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
        json.dump(geojson, f, indent=2)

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
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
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
        svg.append(f'    <text x="{cx + 10:.1f}" y="{cy + 4:.1f}" class="city-label">{city_name}</text>')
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
            svg.append(f'    <text x="{px + 10:.1f}" y="{py + 4:.1f}" class="city-label" fill="#6d28d9">{p_name}</text>')
    svg.append('  </g>')

    # Header Title Banner
    svg.append(f'  <text x="{width // 2}" y="45" text-anchor="middle" class="title-text">— {world_name.upper()} —</text>')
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
