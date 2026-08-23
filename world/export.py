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
        city_name = named_cities.get(cid, f"City {cid}") if isinstance(named_cities, dict) else f"City {cid}"
        realm_name = named_realms.get(cid, f"Realm {cid}") if isinstance(named_realms, dict) else f"Realm {cid}"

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

    # 3. Roads (settle.roads holds (row, col) numpy arrays, not dicts)
    if settle and hasattr(settle, "roads"):
        for i, road in enumerate(settle.roads, 1):
            pts = np.asarray(road)
            if len(pts) >= 2:
                coords = []
                for (r, col) in pts:
                    coords.append([round(float(grid.lon_deg[min(int(col), grid.w-1)]), 4),
                                   round(float(grid.lat_deg[min(int(r), grid.h-1)]), 4)])
                # True great-circle length along the sampled path, in km.
                rr = np.clip(pts[:, 0], 0, grid.h - 1).astype(int)
                cc = np.clip(pts[:, 1], 0, grid.w - 1).astype(int)
                p = grid.xyz[rr, cc]
                length_km = float(np.arccos(np.clip(
                    np.einsum("ij,ij->i", p[:-1], p[1:]), -1, 1)).sum() * grid.radius_km)
                features.append({
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": coords
                    },
                    "properties": {
                        "id": f"road_{i}",
                        "type": "Imperial Highway",
                        "length_km": round(length_km, 1)
                    }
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


def export_svg(out_dir: str, grid: Grid, land: np.ndarray, hydro: Any,
               civ: Any, fantasy: Any, settle: Any, names: Dict[str, Any],
               width: int = 1920, height: int = 960) -> str:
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
        f'      .land {{ fill: #f3efe6; stroke: #3a2e22; stroke-width: 1.5; }}',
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

    # Build land polygons
    for y in range(0, h, 2):
        row = land[y]
        in_run = False
        start_x = 0
        for x in range(w):
            if row[x] and not in_run:
                in_run = True
                start_x = x
            elif not row[x] and in_run:
                in_run = False
                px0 = start_x * sx
                px1 = x * sx
                py0 = y * sy
                py1 = py0 + sy * 2
                svg.append(f'    <rect x="{px0:.1f}" y="{py0:.1f}" width="{(px1-px0):.1f}" height="{(py1-py0):.1f}" class="land"/>')
        if in_run:
            px0 = start_x * sx
            px1 = w * sx
            py0 = y * sy
            py1 = py0 + sy * 2
            svg.append(f'    <rect x="{px0:.1f}" y="{py0:.1f}" width="{(px1-px0):.1f}" height="{(py1-py0):.1f}" class="land"/>')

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

    # Layer 4: Cities & Capitals
    svg.append('  <!-- Layer 4: Settlements & Capitals -->')
    svg.append('  <g id="layer-settlements">')
    cradles = getattr(civ, "cradles", [])
    named_cities = named.get("cities", {})

    for i, c in enumerate(cradles, 1):
        cid = f"C{i}"
        cx = c["col"] * sx
        cy = c["row"] * sy
        city_name = named_cities.get(cid, f"City {cid}") if isinstance(named_cities, dict) else f"City {cid}"
        svg.append(f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" class="city-dot"/>')
        svg.append(f'    <text x="{cx + 10:.1f}" y="{cy + 4:.1f}" class="city-label">{city_name}</text>')
    svg.append('  </g>')

    # Layer 5: Places of Power
    svg.append('  <!-- Layer 5: Places of Power -->')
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
                         civ: Any, fantasy: Any, settle: Any, names: Dict[str, Any]) -> str:
    """Generate both SVG and GeoJSON and package them into vectors_bundle.zip."""
    svg_path = export_svg(out_dir, grid, land, hydro, civ, fantasy, settle, names)
    geojson_path = export_geojson(out_dir, grid, land, hydro, civ, fantasy, settle, names)

    zip_path = os.path.join(out_dir, "vectors_bundle.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        zipf.write(svg_path, os.path.basename(svg_path))
        zipf.write(geojson_path, os.path.basename(geojson_path))

    return zip_path
