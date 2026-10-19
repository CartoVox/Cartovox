"""A region of the world as a hexcrawl: a hex grid, one row per hex.

A hexcrawl is played on a sheet of numbered hexes, each with its terrain and
what is in it. This lays pointy-top hexes of a chosen width (flat side to flat
side, the way a "six-mile hex" is measured) over a region of the saved world
and reads each one from the simulation: its commonest biome, how much of it is
land, its height, whether a river or lake is in it, the settlements in it and
the realm most of it belongs to.

The hexes are laid on the map's own sheet, scaled by the cosine of the
region's middle latitude, so they are the stated size along that parallel and
on every north-south line; away from it a hex is a few per cent narrower or
wider on the ground. The export says so. Nothing is simulated or changed.

A child map refined on its own ground (world/regional_refinement.py) is read
from its refinement instead of the world's cells: its biomes, land, heights,
lakes, rivers and realms, and its towns where the refinement put them, as
its illustrated hex map (world/hex_map.py) paints them. Its sheet is read
through that map's reading (``child_sheet``), so a hex has a river exactly
where the picture draws one, and the sheet, the picture and a VTT bundle's
hex notes describe one map.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import zipfile
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

#: Bound table construction independently of picture and consumer limits.
MAX_HEXES = 100_000
SIZE_KM = (1.0, 2000.0)
SQRT3 = math.sqrt(3.0)


def _bounds(bounds: Any) -> Tuple[float, float, float, float]:
    if bounds is None:
        return 90.0, -90.0, -180.0, 180.0
    try:
        north, south, west, east = (float(bounds[key]) for key in ("north", "south", "west", "east"))
    except (KeyError, TypeError, ValueError):
        raise ValueError("A region needs north, south, west and east in degrees") from None
    if not (-90 <= south < north <= 90 and -180 <= west < 180 and west < east <= west + 360):
        raise ValueError("A region runs north above south; longitude starts within -180 to 180 and spans at most 360 degrees")
    return north, south, west, east


def plan(radius_km: float, size_km: float, bounds: Any = None) -> Dict[str, Any]:
    """How many hexes a region makes at a size, before anything is read."""
    if not SIZE_KM[0] <= float(size_km) <= SIZE_KM[1]:
        raise ValueError(f"A hex must be {SIZE_KM[0]:g} to {SIZE_KM[1]:,.0f} km across")
    north, south, west, east = _bounds(bounds)
    km_per_degree = 2 * math.pi * float(radius_km) / 360.0
    middle = math.radians((north + south) / 2.0)
    width_km = (east - west) * km_per_degree * max(math.cos(middle), 0.05)
    height_km = (north - south) * km_per_degree
    columns = int(math.floor(width_km / size_km + 1e-10)) + 1
    rows = int(math.floor(height_km / (size_km * SQRT3 / 2.0) + 1e-10)) + 1
    odd_columns = max(0, int(math.floor(width_km / size_km - .5 + 1e-10)) + 1)
    count = ((rows + 1) // 2) * columns + (rows // 2) * odd_columns
    return {"size_km": float(size_km), "columns": columns, "odd_columns": odd_columns, "rows": rows, "hexes": count,
            "within_limit": count <= MAX_HEXES,
            "region": {"north": north, "south": south, "west": west, "east": east},
            "middle_latitude": math.degrees(middle)}


def _hex_of(x_km, y_km, size_km):
    """Offset (odd-r) column and row of the pointy-top hex holding each point."""
    radius = size_km / SQRT3
    q = (SQRT3 / 3.0 * x_km - y_km / 3.0) / radius
    r = (2.0 / 3.0 * y_km) / radius
    # Cube rounding.
    x, z = q, r
    y = -x - z
    rx, ry, rz = np.round(x), np.round(y), np.round(z)
    dx, dy, dz = np.abs(rx - x), np.abs(ry - y), np.abs(rz - z)
    fix_x = (dx > dy) & (dx > dz)
    fix_y = ~fix_x & (dy > dz)
    rx = np.where(fix_x, -ry - rz, rx)
    ry = np.where(fix_y, -rx - rz, ry)
    rz = np.where(~fix_x & ~fix_y, -rx - ry, rz)
    row = rz.astype(int)
    column = (rx + (row - (row & 1)) // 2).astype(int)
    return column, row


def _centre(column, row, size_km):
    radius = size_km / SQRT3
    x = size_km * (column + 0.5 * (row & 1))
    y = radius * 1.5 * row
    return x, y


#: The saved fields a sheet reads, from the world or from a refinement.
FIELDS = ("elevation", "land", "biome_id", "is_river", "lake", "realm")


def fine_cells(window: Mapping[str, Any], shape: Tuple[int, int], lats, lons) -> Tuple[np.ndarray, np.ndarray]:
    """The refined cell (row, column) holding each point of a refinement's
    window (``regional_refinement._load_arrays``), clipped to the window.

    A window may run across the date line, so a column is counted from the
    window's first one round the whole world.
    """
    factor = int(window["factor"])
    height, width = shape
    lats, lons = np.asarray(lats, dtype=float), np.asarray(lons, dtype=float)
    rows = np.floor(((90.0 - lats) / window["dlat"] - window["row0"]) * factor).astype(int)
    world_columns = int(round(360.0 / window["dlon"]))
    columns = np.floor(((lons + 180.0) / window["dlon"] - window["col0"]) % world_columns * factor).astype(int)
    return np.clip(rows, 0, height - 1), np.clip(columns, 0, width - 1)


def build(world_dir: str, size_km: float, bounds: Any = None, *, refined: Optional[Mapping[str, Any]] = None,
          sites: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Every hex of the region, read from the saved world.

    ``refined`` is a child map's refinement (its arrays, with their window):
    the hexes are read from its fine cells instead of the world's, and a town
    in ``sites`` (the refinement's own ``settlements``) stands at its refined
    site.
    """
    from .biomes import BIOME_NAMES
    from .gazetteer import build_gazetteer_index
    from .manifest import read_json

    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    radius = float(config.get("radius_km") or (summary.get("planet") or {}).get("radius_km") or 6371.0)
    shape = plan(radius, size_km, bounds)
    if not shape["within_limit"]:
        raise ValueError(f"That is {shape['hexes']:,} hexes; choose a larger hex or a smaller region "
                         f"(at most {MAX_HEXES:,}).")
    north, south, west, east = (shape["region"][k] for k in ("north", "south", "west", "east"))
    km_per_degree = 2 * math.pi * radius / 360.0
    squeeze = max(math.cos(math.radians(shape["middle_latitude"])), 0.05)

    if refined is None:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            fields = {key: np.asarray(data[key]) for key in FIELDS if key in data.files}
        height, width = fields["elevation"].shape
        lats = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
        lons = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    else:
        fields = {key: np.asarray(refined[key]) for key in FIELDS if refined.get(key) is not None}
        # The rivers its map draws; ``is_river`` in an archive from before
        # the drawn network was kept.
        if refined.get("river_drawn") is not None:
            fields["is_river"] = np.asarray(refined["river_drawn"])
        window, factor = refined["window"], int(refined["factor"])
        height, width = fields["elevation"].shape
        lats = 90.0 - (window["row0"] + (np.arange(height) + 0.5) / factor) * window["dlat"]
        lons = -180.0 + (window["col0"] + (np.arange(width) + 0.5) / factor) * window["dlon"]
    rows_in = np.nonzero((lats <= north) & (lats >= south))[0]
    offsets = (lons - west) % 360
    cols_in = np.nonzero(offsets <= east - west)[0]
    cols_in = cols_in[np.argsort(offsets[cols_in])]
    grid_r, grid_c = np.meshgrid(rows_in, cols_in, indexing="ij")
    x_km = offsets[grid_c] * km_per_degree * squeeze
    y_km = (north - lats[grid_r]) * km_per_degree
    hex_c, hex_r = _hex_of(x_km, y_km, size_km)

    names = summary.get("names") or {}
    realm_names = names.get("realms") or {}
    places: Dict[Tuple[int, int], List[str]] = {}
    for entry in build_gazetteer_index(world_dir)["entries"]:
        if entry.get("kind") != "cities" or entry.get("lat") is None:
            continue
        lat, lon = refined_site(entry, sites)
        offset = (lon - west) % 360
        if not (south <= lat <= north and offset <= east - west):
            continue
        c, r = _hex_of(np.array(offset * km_per_degree * squeeze), np.array((north - lat) * km_per_degree), size_km)
        places.setdefault((int(c), int(r)), []).append(entry["name"])

    flat_key = hex_r.ravel() * 1_000_000 + hex_c.ravel()
    cells_r, cells_c = grid_r.ravel(), grid_c.ravel()
    order = np.argsort(flat_key, kind="stable")
    keys, starts = np.unique(flat_key[order], return_index=True)
    groups = {int(key): order[start:end] for key, start, end in
              zip(keys, starts, list(starts[1:]) + [len(order)])}

    def sample(rr, cc):
        land = fields["land"][rr, cc].astype(bool) if "land" in fields else fields["elevation"][rr, cc] > 0
        biome = fields["biome_id"][rr, cc].astype(int) if "biome_id" in fields else np.zeros(len(rr), int)
        # A mostly-land hex is named for its commonest land biome, a
        # mostly-water one for its water, so a coast is not called "ocean".
        side = land if land.mean() >= 0.5 else ~land
        pool = biome[side & (biome >= 0)] if (side & (biome >= 0)).any() else biome[biome >= 0]
        common = int(np.bincount(pool).argmax()) if pool.size else -1
        realm_cells = fields["realm"][rr, cc].astype(int)[land] if "realm" in fields else np.array([], int)
        realm_cells = realm_cells[realm_cells >= 0]
        realm = realm_names.get(f"C{int(np.bincount(realm_cells).argmax()) + 1}") if realm_cells.size else None
        elevation = fields["elevation"][rr, cc].astype(float)
        return {
            "terrain": BIOME_NAMES[common] if 0 <= common < len(BIOME_NAMES) else "",
            "land_share": round(float(land.mean()), 2),
            "elevation_m": round(float(elevation.mean())), "highest_m": round(float(elevation.max())),
            "river": bool(fields["is_river"][rr, cc].any()) if "is_river" in fields else False,
            "lake": bool(fields["lake"][rr, cc].any()) if "lake" in fields else False,
            "coast": bool(land.any() and not land.all()),
            "realm": realm or "",
            "realms": [realm_names.get(f'C{value + 1}', f'C{value + 1}')
                       for value in np.unique(realm_cells).tolist()],
        }

    # Column then row, each padded to the same width, so no two hexes can
    # share a number however large the sheet.
    digits = max(2, len(str(max(shape["columns"], shape["rows"]))))
    hexes = []
    for row in range(shape["rows"]):
        for column in range(shape['odd_columns'] if row & 1 else shape['columns']):
            cx, cy = _centre(column, row, size_km)
            lat = north - cy / km_per_degree
            lon = west + cx / (km_per_degree * squeeze)
            # The plan already clips centres. Avoid losing a boundary hex to
            # floating-point roundoff after converting kilometres back to degrees.
            lat = min(north, max(south, lat))
            lon = min(east, max(west, lon))
            members = groups.get(row * 1_000_000 + column)
            if members is None and refined is not None:
                # A hex smaller than a cell reads the cell under its middle.
                rr, cc = fine_cells(refined["window"], (height, width), [lat], [lon])
            elif members is None:
                rr = np.array([min(height - 1, max(0, int((90.0 - lat) / 180.0 * height)))])
                cc = np.array([int((lon + 180.0) % 360 / 360.0 * width) % width])
            else:
                rr, cc = cells_r[members], cells_c[members]
            hexes.append({"hex": f"{column + 1:0{digits}d}{row + 1:0{digits}d}", "column": column + 1, "row": row + 1,
                          "latitude": round(lat, 4), "longitude": round((lon + 180) % 360 - 180, 4),
                          **sample(rr, cc), "settlements": places.get((column, row), [])})
    return {"size_km": float(size_km), "radius_km": radius, "region": shape["region"],
            "middle_latitude": shape["middle_latitude"], "columns": shape["columns"], "rows": shape["rows"],
            "hexes": hexes, "world": str(summary.get("world_name") or names.get("world") or "")}


def refined_site(entry: Mapping[str, Any], sites: Optional[Mapping[str, Any]]) -> Tuple[float, float]:
    """A gazetteer town's latitude and longitude, or its refined site.

    A refined child map moves each town to the best ground inside its own
    world cell (its refinement's ``settlements``, keyed by the town's id),
    and its maps draw it there.
    """
    site = (sites or {}).get(str(entry.get("id", "")).split(":", 1)[-1])
    if isinstance(site, Mapping) and site.get("lat") is not None:
        return float(site["lat"]), float(site["lon"])
    return float(entry["lat"]), float(entry["lon"])


def _colour(terrain: str, land_share: float) -> str:
    if land_share < 0.5:
        return "#7fa7c4"
    from .biomes import BIOMES
    for key, name, rgb in BIOMES:
        if name == terrain:
            return "#%02x%02x%02x" % tuple(rgb)
    return "#c9c1a6"


def svg(sheet: Dict[str, Any]) -> str:
    """The hex sheet: coloured by terrain, numbered, with settlements marked."""
    radius = 30.0
    width_unit = SQRT3 * radius
    parts = []
    for cell in sheet["hexes"]:
        column, row = cell["column"] - 1, cell["row"] - 1
        cx = width_unit * (column + 0.5 * (row & 1)) + width_unit
        cy = radius * 1.5 * row + radius * 1.2
        points = " ".join(f"{cx + radius * math.cos(math.radians(60 * k - 30)):.1f},"
                          f"{cy + radius * math.sin(math.radians(60 * k - 30)):.1f}" for k in range(6))
        parts.append(f'<polygon points="{points}" fill="{_colour(cell["terrain"], cell["land_share"])}" '
                     f'stroke="#3d372c" stroke-width="0.8"><title>{_escape(cell["hex"])} · {_escape(cell["terrain"])}'
                     f'{" · " + _escape(", ".join(cell["settlements"])) if cell["settlements"] else ""}</title></polygon>')
        parts.append(f'<text x="{cx:.1f}" y="{cy - radius * 0.55:.1f}" font-size="7" text-anchor="middle" '
                     f'fill="#2a251c">{cell["hex"]}</text>')
        if cell["river"]:
            parts.append(f'<path d="M{cx - 10:.1f},{cy + 8:.1f} q5,-4 10,0 t10,0" stroke="#2f6fa3" '
                         f'stroke-width="1.6" fill="none"/>')
        if cell["settlements"]:
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" fill="#7a2620" stroke="#fff" stroke-width="1"/>')
    total_w = width_unit * (sheet["columns"] + 1.5)
    total_h = radius * 1.5 * sheet["rows"] + radius * 2
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w:.0f} {total_h:.0f}" '
            f'width="{total_w:.0f}" height="{total_h:.0f}" font-family="sans-serif">'
            f'<rect width="100%" height="100%" fill="#f4efe3"/>' + "".join(parts) + "</svg>")


def _escape(text: Any) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


#: Each hex's columns in the table, in order.
COLUMNS = ("hex", "column", "row", "latitude", "longitude", "terrain", "land_share", "elevation_m",
           "highest_m", "river", "lake", "coast", "realm", "settlements")


def child_sheet(world_dir: str, size_km: float, bounds: Any, project_id: str = "") -> Dict[str, Any]:
    """An export sheet, read as its illustrated hex map reads it.

    A refined child map's hexes are its refinement's ground, lakes and town
    sites, and a hex has a river exactly where its hex map draws one; an
    unrefined child map reads the world, as its map does.
    """
    from .hex_map import Reading

    reading = Reading(world_dir, size_km, bounds, project_id=project_id)
    sheet = {**reading.sheet, "hexes": [{key: cell[key] for key in COLUMNS} for cell in reading.sheet["hexes"]]}
    if project_id:
        sheet.update(child_map=str(reading.project.get("title") or ""),
                     read_from="refined child map" if reading.refined is not None else "world")
    return sheet


def archive(world_dir: str, size_km: float, bounds: Any = None,
            project_id: str = "") -> Tuple[bytes, Dict[str, Any]]:
    """A zip of hexes.csv, hexes.json, hexmap.svg and a note on how it was read.

    With ``project_id`` the region is read as that child map
    (``child_sheet``), so the sheet agrees with its illustrated hex map.
    """
    sheet = child_sheet(world_dir, size_km, bounds, project_id)
    table = io.StringIO()
    writer = csv.writer(table, lineterminator="\r\n")
    header = list(COLUMNS)
    writer.writerow(header)
    for cell in sheet["hexes"]:
        writer.writerow([cell[key] if key != "settlements" else "; ".join(cell[key]) for key in header])
    region = sheet["region"]
    note = (f"Hexcrawl of {sheet['world'] or 'this world'}: {len(sheet['hexes']):,} hexes, {sheet['size_km']:g} km "
            f"across (flat side to flat side), pointy-top, numbered column then row from the north-west.\n"
            f"Region: {region['north']:.2f}° to {region['south']:.2f}° latitude, {region['west']:.2f}° to "
            f"{region['east']:.2f}° longitude.\n"
            f"Hexes are laid on the map's sheet at {sheet['middle_latitude']:.1f}° latitude, where they are the stated "
            "size; north and south of it they are slightly wider or narrower on the ground.\n")
    if sheet.get("read_from") == "refined child map":
        note += (f"Child map: {sheet['child_map'] or 'untitled'}. Terrain is each hex's commonest biome in the "
                 "child map's refinement; land share, heights, lakes, coast, realm and settlements are read from "
                 "its refined cells, and a hex has a river where its illustrated hex map draws one (the "
                 "refinement's largest channels: a brook that starts and ends inside one hex is left out). "
                 "Nothing was simulated.\n")
    else:
        if "child_map" in sheet:
            note += (f"Child map: {sheet['child_map'] or 'untitled'}. It is not refined, so its hexes are read "
                     "from the world's cells, as its map draws them.\n")
        note += ("Terrain is each hex's commonest biome; land share, heights, lakes, coast, realm and "
                 "settlements are read from the saved world. River flags mark the selected world river graph "
                 "paths drawn by the illustrated hex map, rather than every raw river cell. Without usable "
                 "graph paths, no rivers are drawn or flagged. Nothing was simulated.\n")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("hexes.csv", table.getvalue())
        bundle.writestr("hexes.json", json.dumps(sheet, ensure_ascii=False, indent=1))
        bundle.writestr("hexmap.svg", svg(sheet))
        bundle.writestr("README.txt", note)
    return stream.getvalue(), sheet
