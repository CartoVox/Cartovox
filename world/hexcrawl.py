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

A sheet can also be laid as flat-top hexes or as squares (``grid``), and
numbered column then row ("0712") or by column letter ("G12"). The
illustrated hex map and the VTT bundles are laid the same way. A nested
sheet reads every hex again at a finer size and keys each fine hex to the
hex it lies in, so a 24-mile hex opens as its 6-mile hexes.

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
#: Pointy-top hexes in odd rows shifted right (odd-r), flat-top hexes in odd
#: columns shifted down (odd-q), or squares.
GRIDS = ("pointy", "flat", "square")
NUMBERINGS = ("ccrr", "letters")
#: A nested sheet's fine hexes across one hex, and the most parent sheets drawn.
NESTINGS = (0, 3, 4, 6)
MAX_NESTED_SHEETS = 300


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


def east_offset(lon, west, wraps):
    """Frame distance east of a window, joining the two ends only when applicable."""
    offset = lon - west
    return offset % 360 if wraps else offset


def degree_scale(radius_km, middle_latitude, sheet_km=None):
    """Kilometres per northward degree and east/west scale relative to it."""
    if sheet_km is not None:
        north_km = sheet_km[1] / 180
        return north_km, sheet_km[0] / 360 / north_km
    return 2 * math.pi * float(radius_km) / 360, max(math.cos(math.radians(middle_latitude)), .05)


def plan(radius_km: float, size_km: float, bounds: Any = None, grid: str = "pointy", *,
         sheet_km=None) -> Dict[str, Any]:
    """How many hexes a region makes at a size, before anything is read.

    Pointy-top rows alternate ``columns`` and ``odd_columns`` hexes; flat-top
    columns alternate ``rows`` and ``odd_rows``; squares are a plain grid.
    """
    if not SIZE_KM[0] <= float(size_km) <= SIZE_KM[1]:
        raise ValueError(f"A hex must be {SIZE_KM[0]:g} to {SIZE_KM[1]:,.0f} km across")
    if grid not in GRIDS:
        raise ValueError("Lay the sheet as pointy-top hexes, flat-top hexes or squares")
    north, south, west, east = _bounds(bounds)
    middle = (north + south) / 2.0
    km_per_degree, squeeze = degree_scale(radius_km, middle, sheet_km)
    width_km = (east - west) * km_per_degree * squeeze
    height_km = (north - south) * km_per_degree
    # A flat-top sheet is a pointy-top one with its axes swapped.
    across, down = (height_km, width_km) if grid == "flat" else (width_km, height_km)
    columns = int(math.floor(across / size_km + 1e-10)) + 1
    step = size_km if grid == "square" else size_km * SQRT3 / 2.0
    rows = int(math.floor(down / step + 1e-10)) + 1
    odd_columns = columns if grid == "square" else max(0, int(math.floor(across / size_km - .5 + 1e-10)) + 1)
    count = ((rows + 1) // 2) * columns + (rows // 2) * odd_columns
    if grid == "flat":
        columns, rows = rows, columns
        shape = {"columns": columns, "rows": rows, "odd_rows": odd_columns, "odd_columns": columns}
    else:
        shape = {"columns": columns, "odd_columns": odd_columns, "rows": rows}
    return {"size_km": float(size_km), "grid": grid, **shape, "hexes": count,
            "within_limit": count <= MAX_HEXES,
            "region": {"north": north, "south": south, "west": west, "east": east},
            "middle_latitude": math.degrees(math.radians(middle))}


def _cell_of(x_km, y_km, size_km, grid="pointy"):
    """The column and row of the hex (or square) holding each point."""
    if grid == "square":
        return np.floor(np.asarray(x_km) / size_km + .5).astype(int), np.floor(np.asarray(y_km) / size_km + .5).astype(int)
    if grid == "flat":
        row, column = _hex_of(y_km, x_km, size_km)
        return column, row
    return _hex_of(x_km, y_km, size_km)


def _middle(column, row, size_km, grid="pointy"):
    """The centre of a hex (or square), in km from the sheet's corner."""
    if grid == "square":
        return size_km * column, size_km * row
    if grid == "flat":
        y, x = _centre(row, column, size_km)
        return x, y
    return _centre(column, row, size_km)


def _cells(shape: Mapping[str, Any]):
    """Every (column, row) the plan lays, row by row."""
    for row in range(shape["rows"]):
        if shape["grid"] == "flat":
            for column in range(shape["columns"]):
                if not (column & 1 and row >= shape["odd_rows"]):
                    yield column, row
        else:
            for column in range(shape["odd_columns"] if row & 1 else shape["columns"]):
                yield column, row


def label(column: int, row: int, digits: int, numbering: str = "ccrr") -> str:
    """A hex's number: column then row ("0712"), or column letter and row ("G12")."""
    if numbering == "letters":
        letters, n = "", column + 1
        while n:
            n, rest = divmod(n - 1, 26)
            letters = chr(65 + rest) + letters
        return f"{letters}{row + 1:0{digits}d}"
    return f"{column + 1:0{digits}d}{row + 1:0{digits}d}"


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


def _sheet_cells(lats, lons, shape, wraps, wraps_y=None):
    """Native sheet cell for each frame point, including either side of a seam."""
    h, w = shape
    r = np.floor((90 - np.asarray(lats)) * (h / 180)).astype(int)
    c = np.floor((np.asarray(lons) + 180) * (w / 360)).astype(int)
    if wraps:
        return (r % h if wraps_y is not False else np.clip(r, 0, h - 1)), c % w
    return np.clip(r, 0, h - 1), np.clip(c, 0, w - 1)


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
          sites: Optional[Mapping[str, Any]] = None, grid: str = "pointy",
          numbering: str = "ccrr") -> Dict[str, Any]:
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
    if numbering not in NUMBERINGS:
        raise ValueError("Number hexes column then row, or by column letter and row")
    from .planar_grid import sheet_of
    plane = sheet_of(config)
    sheet_km = [plane.width_km, plane.height_km] if plane else None
    shape = plan(radius, size_km, bounds, grid, sheet_km=sheet_km)
    if plane and not plane.wraps and shape["region"]["east"] > 180:
        raise ValueError("This flat sheet ends at its eastern edge")
    if not shape["within_limit"]:
        raise ValueError(f"That is {shape['hexes']:,} hexes; choose a larger hex or a smaller region "
                         f"(at most {MAX_HEXES:,}).")
    north, south, west, east = (shape["region"][k] for k in ("north", "south", "west", "east"))
    km_per_degree, squeeze = degree_scale(radius, shape["middle_latitude"], sheet_km)

    outline = None
    if plane:
        with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
            if "flat_inside" in data.files:
                outline = data["flat_inside"].astype(bool, copy=False)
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
    wraps = plane is None or plane.wraps
    offsets = east_offset(lons, west, wraps)
    cols_in = np.nonzero((offsets >= 0) & (offsets <= east - west))[0]
    cols_in = cols_in[np.argsort(offsets[cols_in])]
    grid_r, grid_c = np.meshgrid(rows_in, cols_in, indexing="ij")
    if outline is not None:
        outline_rows, outline_cols = _sheet_cells(lats[grid_r], lons[grid_c], outline.shape, plane.wraps, plane.wraps_y)
        keep = outline[outline_rows, outline_cols]
        grid_r, grid_c = grid_r[keep], grid_c[keep]
    x_km = offsets[grid_c] * km_per_degree * squeeze
    y_km = (north - lats[grid_r]) * km_per_degree
    hex_c, hex_r = _cell_of(x_km, y_km, size_km, grid)

    names = summary.get("names") or {}
    realm_names = names.get("realms") or {}
    places: Dict[Tuple[int, int], List[str]] = {}
    for entry in build_gazetteer_index(world_dir, write_cache=False)["entries"]:
        if entry.get("kind") != "cities" or entry.get("lat") is None:
            continue
        lat, lon = refined_site(entry, sites)
        offset = east_offset(lon, west, wraps)
        if not (south <= lat <= north and 0 <= offset <= east - west):
            continue
        c, r = _cell_of(np.array(offset * km_per_degree * squeeze), np.array((north - lat) * km_per_degree), size_km, grid)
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
    for column, row in _cells(shape):
        cx, cy = _middle(column, row, size_km, grid)
        lat = north - cy / km_per_degree
        lon = west + cx / (km_per_degree * squeeze)
        # The plan already clips centres. Avoid losing a boundary hex to
        # floating-point roundoff after converting kilometres back to degrees.
        lat = min(north, max(south, lat))
        lon = min(east, max(west, lon))
        if outline is not None:
            rr, cc = _sheet_cells(lat, lon, outline.shape, plane.wraps, plane.wraps_y)
            if not outline[rr, cc]:
                continue
        members = groups.get(row * 1_000_000 + column)
        if members is None and refined is not None:
            # A hex smaller than a cell reads the cell under its middle.
            rr, cc = fine_cells(refined["window"], (height, width), [lat], [lon])
        elif members is None and plane:
            rr, cc = _sheet_cells(np.array([lat]), np.array([lon]), (height, width), plane.wraps, plane.wraps_y)
        elif members is None:
            rr = np.array([min(height - 1, max(0, int((90.0 - lat) / 180.0 * height)))])
            cc = np.array([int((lon + 180.0) % 360 / 360.0 * width) % width])
        else:
            rr, cc = cells_r[members], cells_c[members]
        frame_lon = lon if plane and not plane.wraps else (lon + 180) % 360 - 180
        hexes.append({"hex": label(column, row, digits, numbering), "column": column + 1, "row": row + 1,
                      "latitude": round(lat, 4), "longitude": round(frame_lon, 4),
                      **sample(rr, cc), "settlements": places.get((column, row), []),
                      "poi": "", "colour": ""})
    return {"size_km": float(size_km), "radius_km": radius, "region": shape["region"], "grid": grid,
            "numbering": numbering,
            **({"sheet_km": sheet_km, "wraps": plane.wraps,
                **({"wraps_y": False} if plane.wraps != plane.wraps_y else {})} if plane else {}),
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


def _outline(column: int, row: int, grid: str, radius: float) -> Tuple[float, float, str]:
    """A drawn cell's middle and its corners, in sheet pixels."""
    width_unit = SQRT3 * radius
    if grid == "square":
        side = width_unit
        cx, cy = side * column + side, side * row + side
        corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        return cx, cy, " ".join(f"{cx + a * side / 2:.1f},{cy + b * side / 2:.1f}" for a, b in corners)
    if grid == "flat":
        cx = radius * 1.5 * column + radius * 1.2
        cy = width_unit * (row + 0.5 * (column & 1)) + width_unit
        angle = 0
    else:
        cx = width_unit * (column + 0.5 * (row & 1)) + width_unit
        cy = radius * 1.5 * row + radius * 1.2
        angle = -30
    return cx, cy, " ".join(f"{cx + radius * math.cos(math.radians(60 * k + angle)):.1f},"
                            f"{cy + radius * math.sin(math.radians(60 * k + angle)):.1f}" for k in range(6))


def _svg_poi(kind: str, cx: float, cy: float) -> str:
    """Crisp SVG symbol for a stamped hex POI."""
    ink = "#2a231b"
    if kind == "ruin":
        return (f'<g data-poi="ruin" stroke="{ink}" stroke-width="1.2" fill="#e8dec6">'
                f'<rect x="{cx - 6:.1f}" y="{cy - 4:.1f}" width="3" height="9"/>'
                f'<rect x="{cx + 3:.1f}" y="{cy - 1:.1f}" width="3" height="6"/>'
                f'<path d="M{cx - 6:.1f},{cy - 4:.1f} L{cx + 2:.1f},{cy - 6:.1f} L{cx + 2:.1f},{cy - 3:.1f} L{cx - 6:.1f},{cy - 1:.1f} Z"/></g>')
    if kind == "tower":
        return (f'<g data-poi="tower" stroke="{ink}" stroke-width="1.2">'
                f'<rect x="{cx - 3.5:.1f}" y="{cy - 4:.1f}" width="7" height="10" fill="#e8dec6"/>'
                f'<polygon points="{cx - 5:.1f},{cy - 4:.1f} {cx:.1f},{cy - 10:.1f} {cx + 5:.1f},{cy - 4:.1f}" fill="#a84836"/></g>')
    if kind == "lair":
        return (f'<g data-poi="lair" stroke="{ink}" stroke-width="1.2">'
                f'<path d="M{cx - 8:.1f},{cy + 5:.1f} Q{cx:.1f},{cy - 9:.1f} {cx + 8:.1f},{cy + 5:.1f} Z" fill="#8d8272"/>'
                f'<path d="M{cx - 4:.1f},{cy + 5:.1f} Q{cx:.1f},{cy - 3:.1f} {cx + 4:.1f},{cy + 5:.1f} Z" fill="#221c16"/></g>')
    if kind == "camp":
        return (f'<g data-poi="camp" stroke="{ink}" stroke-width="1.2">'
                f'<polygon points="{cx - 7:.1f},{cy + 5:.1f} {cx:.1f},{cy - 6:.1f} {cx + 7:.1f},{cy + 5:.1f}" fill="#e6cfa0"/>'
                f'<line x1="{cx:.1f}" y1="{cy - 6:.1f}" x2="{cx:.1f}" y2="{cy + 5:.1f}"/></g>')
    if kind == "shrine":
        return (f'<g data-poi="shrine" stroke="{ink}" stroke-width="1.2">'
                f'<polygon points="{cx - 3:.1f},{cy + 6:.1f} {cx - 2:.1f},{cy - 6:.1f} {cx:.1f},{cy - 9:.1f} {cx + 2:.1f},{cy - 6:.1f} {cx + 3:.1f},{cy + 6:.1f}" fill="#efe6cf"/>'
                f'<circle cx="{cx:.1f}" cy="{cy - 2:.1f}" r="1.8" fill="#d49b38" stroke="none"/></g>')
    if kind == "hazard":
        return (f'<g data-poi="hazard" stroke="{ink}" stroke-width="1.2">'
                f'<polygon points="{cx:.1f},{cy - 8:.1f} {cx + 7.5:.1f},{cy + 5.5:.1f} {cx - 7.5:.1f},{cy + 5.5:.1f}" fill="#d64933"/>'
                f'<line x1="{cx:.1f}" y1="{cy - 3.5:.1f}" x2="{cx:.1f}" y2="{cy + 1.5:.1f}" stroke="#fff" stroke-width="1.6"/>'
                f'<circle cx="{cx:.1f}" cy="{cy + 3.5:.1f}" r="1" fill="#fff" stroke="none"/></g>')
    return ""


def svg(sheet: Dict[str, Any]) -> str:
    """The hex sheet: coloured by terrain (or author override), numbered, with settlements and POIs marked."""
    radius = 30.0
    width_unit = SQRT3 * radius
    grid = sheet.get("grid", "pointy")
    parts = []
    for cell in sheet["hexes"]:
        column, row = cell["column"] - 1, cell["row"] - 1
        cx, cy, points = _outline(column, row, grid, radius)
        fill = cell.get("colour") or _colour(cell["terrain"], cell["land_share"])
        poi = cell.get("poi") or ""
        title_bits = [cell["hex"], cell["terrain"]]
        if poi:
            title_bits.append(poi)
        if cell["settlements"]:
            title_bits.append(", ".join(cell["settlements"]))
        parts.append(f'<polygon points="{points}" fill="{_escape(fill)}" '
                     f'stroke="#3d372c" stroke-width="0.8"><title>{" · ".join(_escape(b) for b in title_bits if b)}</title></polygon>')
        parts.append(f'<text x="{cx:.1f}" y="{cy - radius * 0.55:.1f}" font-size="7" text-anchor="middle" '
                     f'fill="#2a251c">{cell["hex"]}</text>')
        if cell["river"]:
            parts.append(f'<path d="M{cx - 10:.1f},{cy + 8:.1f} q5,-4 10,0 t10,0" stroke="#2f6fa3" '
                         f'stroke-width="1.6" fill="none"/>')
        if cell["settlements"]:
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" fill="#7a2620" stroke="#fff" stroke-width="1"/>')
        if poi:
            parts.append(_svg_poi(poi, cx + (7.0 if cell["settlements"] else 0.0), cy + 2.0))
    if grid == "square":
        total_w, total_h = width_unit * (sheet["columns"] + 1), width_unit * (sheet["rows"] + 1)
    elif grid == "flat":
        total_w, total_h = radius * 1.5 * sheet["columns"] + radius * 2, width_unit * (sheet["rows"] + 1.5)
    else:
        total_w, total_h = width_unit * (sheet["columns"] + 1.5), radius * 1.5 * sheet["rows"] + radius * 2
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w:.0f} {total_h:.0f}" '
            f'width="{total_w:.0f}" height="{total_h:.0f}" font-family="sans-serif">'
            f'<rect width="100%" height="100%" fill="#f4efe3"/>' + "".join(parts) + "</svg>")


def _escape(text: Any) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


#: Each hex's columns in the table, in order.
COLUMNS = ("hex", "column", "row", "latitude", "longitude", "terrain", "land_share", "elevation_m",
           "highest_m", "river", "lake", "coast", "realm", "settlements", "poi", "colour")


def apply_overrides(world_dir: str, sheet: Dict[str, Any], *, players: bool = False) -> Dict[str, Any]:
    """Overlay saved per-hex POI stamps and terrain/colour overrides onto a sheet."""
    from . import hex_key
    try:
        keys = hex_key.keys_for(world_dir, sheet)
    except (OSError, ValueError):
        keys = {}
    for cell in sheet.get("hexes") or ():
        cell.setdefault("poi", "")
        cell.setdefault("colour", "")
        row = keys.get(cell["hex"])
        if not row or (players and row.get("gm_only")):
            continue
        if row.get("poi"):
            cell["poi"] = row["poi"]
        if row.get("terrain"):
            terrain_key = row["terrain"]
            cell["terrain"] = hex_key.TERRAIN_LABELS.get(terrain_key, terrain_key.capitalize())
            cell["land_share"] = 0.0 if terrain_key in ("sea", "lake") else max(float(cell.get("land_share", 0.0)), 1.0)
        if row.get("colour"):
            cell["colour"] = row["colour"]
    return sheet


def child_sheet(world_dir: str, size_km: float, bounds: Any, project_id: str = "", *,
                grid: str = "pointy", numbering: str = "ccrr") -> Dict[str, Any]:
    """An export sheet, read as its illustrated hex map reads it.

    A refined child map's hexes are its refinement's ground, lakes and town
    sites, and a hex has a river exactly where its hex map draws one; an
    unrefined child map reads the world, as its map does.
    """
    from .hex_map import Reading

    reading = Reading(world_dir, size_km, bounds, project_id=project_id, grid=grid, numbering=numbering)
    sheet = {**reading.sheet, "hexes": [{key: cell.get(key, "") for key in COLUMNS} for cell in reading.sheet["hexes"]]}
    apply_overrides(world_dir, sheet)
    if project_id:
        sheet.update(child_map=str(reading.project.get("title") or ""),
                     read_from="refined child map" if reading.refined is not None else "world")
    return sheet


def _direct_sheet(world_dir: str, size_km: float, bounds: Any, project_id: str, grid: str,
                  numbering: str) -> Dict[str, Any]:
    """A sheet laid straight from the cells (a flat-top or square sheet, a
    fine nested one): a child map's refinement when it has one, else the
    world. Rivers are flagged wherever a river cell lies in a hex."""
    refined = sites = None
    title = None
    if project_id:
        from .hex_map import child_map
        project, _projects, refined = child_map(world_dir, project_id)
        title = str(project.get("title") or "")
        sites = ((project.get("refinement") or {}).get("settlements") or {}) if refined is not None else None
    sheet = build(world_dir, size_km, bounds, refined=refined, sites=sites, grid=grid, numbering=numbering)
    apply_overrides(world_dir, sheet)
    sheet["hexes"] = [{key: cell.get(key, "") for key in COLUMNS} for cell in sheet["hexes"]]
    sheet["rivers_from"] = "cells"
    if project_id:
        sheet.update(child_map=title, read_from="refined child map" if refined is not None else "world")
    return sheet


#: How many cells of a region map's frame one read of its ground may span;
#: a wider spread of fine hexes is read in bands.
MAX_FINER_WINDOW = 2_000_000


def _finer_ground(world_dir: str, fine: Dict[str, Any]) -> List[str]:
    """Read the fine hexes over a region map built in the world from that
    map's own cells (world/region_views.py), the finest map first, as a
    battle map from a place does (world/battle_ground.py ``_finer``).

    A fine hex is far smaller than a world cell, so straight from the
    world's cells a whole hex of them read alike. Each is read at its middle
    and six points half-way to its corners: its terrain, land share, heights
    and coast. Its river and lake are the region map's own, from every cell
    of the box inside its edges, so a narrow river crossing it is found.
    Its realm and settlements stay the sheet's. Answers the regions read.
    """
    from .battle_ground import _built_regions
    from .biomes import BIOME_NAMES
    from .region_generation import level_fields
    from .region_maps import RegionError
    from .region_views import _plan

    hexes = fine["hexes"]
    if not hexes:
        return []
    km_per_degree, squeeze = degree_scale(fine["radius_km"], fine["middle_latitude"], fine.get("sheet_km"))
    reach = float(fine["size_km"]) / 4
    offsets = [(0.0, 0.0)] + [(reach * math.cos(k * math.pi / 3), reach * math.sin(k * math.pi / 3)) for k in range(6)]
    # Six more points just inside its edges bound the cells its water is read from.
    edge = float(fine["size_km"]) * 0.45
    offsets += [(edge * math.cos(k * math.pi / 3), edge * math.sin(k * math.pi / 3)) for k in range(6)]
    ground = slice(0, 7)
    lats = np.array([[cell["latitude"] - dy / km_per_degree for dx, dy in offsets] for cell in hexes])
    lons = np.array([[cell["longitude"] + dx / (km_per_degree * squeeze) for dx, dy in offsets] for cell in hexes])
    maps = []
    for rid, level in _built_regions(world_dir):
        try:
            plan, _record = _plan(world_dir, rid, level)
        except (OSError, ValueError, KeyError, RegionError):
            continue
        maps.append((float(plan["steps"][-1].frame.cell_km), rid, level, plan))
    left = np.ones(len(hexes), dtype=bool)
    read = []
    for _cell_km, rid, level, plan in sorted(maps, key=lambda row: row[0]):
        frame = plan["steps"][-1].frame
        fx, fy = (np.asarray(value, dtype=float) for value in frame.fractions(lats, lons))
        inside = left & np.all(np.isfinite(fx) & np.isfinite(fy) & (fx >= 0) & (fx < 1) & (fy >= 0) & (fy < 1), axis=1)
        if not inside.any():
            continue
        rows = np.clip((fy * frame.h).astype(int), 0, frame.h - 1)
        cols = np.clip((fx * frame.w).astype(int), 0, frame.w - 1)
        chosen = np.nonzero(inside)[0]
        chosen = chosen[np.argsort(rows[chosen, 0], kind="stable")]
        # Bands of hexes, north to south, whose cells fit one bounded read.
        bands, band, box = [], [], None
        for index in chosen:
            low_r, high_r = int(rows[index].min()), int(rows[index].max())
            low_c, high_c = int(cols[index].min()), int(cols[index].max())
            grown = (low_r, high_r, low_c, high_c) if box is None else (
                min(box[0], low_r), max(box[1], high_r), min(box[2], low_c), max(box[3], high_c))
            if band and (grown[1] - grown[0] + 1) * (grown[3] - grown[2] + 1) > MAX_FINER_WINDOW:
                bands.append(band)
                band, grown = [], (low_r, high_r, low_c, high_c)
            band.append(index)
            box = grown
        bands.append(band)
        for band in bands:
            r0, r1 = int(rows[band].min()), int(rows[band].max()) + 1
            c0, c1 = int(cols[band].min()), int(cols[band].max()) + 1
            try:
                fields = level_fields(world_dir, rid, level, ["land", "elevation", "biome_id", "is_river", "lake"],
                                      window=(r0, r1, c0, c1), plan=plan)
            except (OSError, ValueError, KeyError, IndexError, RegionError):
                continue
            for index in band:
                rr, cc = rows[index, ground] - r0, cols[index, ground] - c0
                land = np.asarray(fields["land"][rr, cc]).astype(bool)
                biome = np.asarray(fields["biome_id"][rr, cc]).astype(int) if "biome_id" in fields \
                    else np.full(len(rr), -1)
                elevation = np.asarray(fields["elevation"][rr, cc], dtype=float)
                side = land if land.mean() >= 0.5 else ~land
                pool = biome[side & (biome >= 0)]
                if not pool.size:
                    pool = biome[biome >= 0]
                common = int(np.bincount(pool).argmax()) if pool.size else -1
                cell = hexes[index]
                if 0 <= common < len(BIOME_NAMES):
                    cell["terrain"] = BIOME_NAMES[common]
                cell.update(land_share=round(float(land.mean()), 2), elevation_m=round(float(elevation.mean())),
                            highest_m=round(float(elevation.max())), coast=bool(land.any() and not land.all()))
                box = (slice(int(rows[index].min()) - r0, int(rows[index].max()) - r0 + 1),
                       slice(int(cols[index].min()) - c0, int(cols[index].max()) - c0 + 1))
                for name in ("is_river", "lake"):
                    if name in fields:
                        cell["river" if name == "is_river" else name] = bool(np.asarray(fields[name][box]).any())
                left[index] = False
        read.append(rid)
    return read


def nested(world_dir: str, sheet: Mapping[str, Any], across: int, bounds: Any = None,
           project_id: str = "") -> Dict[str, Any]:
    """Every hex of the sheet read again at ``1/across`` of its size, each
    fine hex keyed to the hex its middle lies in (``parent``).

    A world sheet's fine hexes over a region map built in the world read
    their ground from that map's own cells (``_finer_ground``); a refined
    child map's are read from its refinement already."""
    if across not in NESTINGS or not across:
        raise ValueError("Nest 3, 4 or 6 fine hexes across each hex")
    grid, size = sheet.get("grid", "pointy"), float(sheet["size_km"])
    fine = _direct_sheet(world_dir, size / across, bounds, project_id, grid, sheet.get("numbering", "ccrr"))
    if fine.get("read_from") != "refined child map":
        fine["finer_from"] = _finer_ground(world_dir, fine)
    km_per_degree, squeeze = degree_scale(sheet["radius_km"], sheet["middle_latitude"], sheet.get("sheet_km"))
    region = sheet["region"]
    parents = {(cell["column"] - 1, cell["row"] - 1): cell["hex"] for cell in sheet["hexes"]}
    for cell in fine["hexes"]:
        x = east_offset(cell["longitude"], region["west"], sheet.get("wraps", True)) * km_per_degree * squeeze
        y = (region["north"] - cell["latitude"]) * km_per_degree
        column, row = _cell_of(np.array(x), np.array(y), size, grid)
        cell["parent"] = parents.get((int(column), int(row)), "")
    return fine


def _part(fine: Mapping[str, Any], parent: str) -> Dict[str, Any]:
    """One parent hex's fine hexes as a sheet of their own, keeping each
    row's and column's parity so the offset rows still fit together."""
    cells = [cell for cell in fine["hexes"] if cell.get("parent") == parent]
    column0 = min(cell["column"] - 1 for cell in cells)
    row0 = min(cell["row"] - 1 for cell in cells)
    column0, row0 = column0 - column0 % 2, row0 - row0 % 2
    moved = [{**cell, "column": cell["column"] - column0, "row": cell["row"] - row0} for cell in cells]
    return {**fine, "hexes": moved, "columns": max(cell["column"] for cell in moved),
            "rows": max(cell["row"] for cell in moved)}


def archive(world_dir: str, size_km: float, bounds: Any = None,
            project_id: str = "", *, grid: str = "pointy", numbering: str = "ccrr",
            nest: int = 0) -> Tuple[bytes, Dict[str, Any]]:
    """A zip of hexes.csv, hexes.json, hexmap.svg and a note on how it was read.

    The sheet is read as its illustrated hex map reads it (``child_sheet``),
    in the same grid, so the two agree; with ``project_id`` the region is
    read as that child map. ``nest`` adds nested.csv and a sheet per hex of
    its fine hexes (``nested``).
    """
    if grid not in GRIDS or numbering not in NUMBERINGS or nest not in NESTINGS:
        raise ValueError("Choose a grid, a numbering and a nesting the sheet offers")
    sheet = child_sheet(world_dir, size_km, bounds, project_id, grid=grid, numbering=numbering)
    fine = nested(world_dir, sheet, nest, bounds, project_id) if nest else None
    table = io.StringIO()
    writer = csv.writer(table, lineterminator="\r\n")
    header = list(COLUMNS)
    writer.writerow(header)
    for cell in sheet["hexes"]:
        writer.writerow([cell[key] if key != "settlements" else "; ".join(cell[key]) for key in header])
    region = sheet["region"]
    shape = {"pointy": "pointy-top hexes", "flat": "flat-top hexes", "square": "squares"}[grid]
    across = "across (side to side)" if grid == "square" else "across (flat side to flat side)"
    numbered = ("numbered by column letter and row" if numbering == "letters"
                else "numbered column then row")
    note = (f"Hexcrawl of {sheet['world'] or 'this world'}: {len(sheet['hexes']):,} {shape}, {sheet['size_km']:g} km "
            f"{across}, {numbered} from the north-west.\n"
            f"Region: {region['north']:z.2f}° to {region['south']:z.2f}° latitude, {region['west']:z.2f}° to "
            f"{region['east']:z.2f}° longitude.\n")
    if sheet.get("sheet_km"):
        note += "Positions are frame degrees. Each grid space has the stated size everywhere on the flat sheet.\n"
    else:
        note += (f"Hexes are laid on the map's sheet at {sheet['middle_latitude']:z.1f}° latitude, where they are the stated "
                 "size; north and south of it they are slightly wider or narrower on the ground.\n")
    if sheet.get("read_from") == "refined child map":
        note += (f"Working map: {sheet['child_map'] or 'untitled'}. Terrain is each hex's commonest biome in the "
                 "working map's refinement; land share, heights, lakes, coast, realm and settlements are read from "
                 "its refined cells, and a hex has a river where its illustrated hex map draws one (the "
                 "refinement's largest channels: a brook that starts and ends inside one hex is left out). "
                 "Nothing was simulated.\n")
    else:
        if "child_map" in sheet:
            note += (f"Working map: {sheet['child_map'] or 'untitled'}. It is not refined, so its hexes are read "
                     "from the world's cells, as its map draws them.\n")
        note += ("Terrain is each hex's commonest biome; land share, heights, lakes, coast, realm and "
                 "settlements are read from the saved world. River flags mark the selected world river graph "
                 "paths drawn by the illustrated hex map, rather than every raw river cell. Without usable "
                 "graph paths, no rivers are drawn or flagged. Nothing was simulated.\n")
    # The keyed booklet: the author's notes on each hex and what the world
    # puts there (world/hex_key.py), and a copy safe to hand to players.
    from .hex_key import booklet, booklet_pdf, whats_here
    from .print_text import MAX_PAGES as MAX_PRINTED_PAGES
    here = whats_here(world_dir, sheet)
    note += ("key.md is the keyed booklet: each hex's notes and what the world puts in it; key-players.md "
             "leaves out the keys marked GM only and keeps towns, ground and crossing times. key.pdf and "
             "key-players.pdf are the same booklets printed on A4 pages.\n")
    # A whole world at the default hex size keys thousands of hexes: past
    # the printer's page cap a booklet stays Markdown only, rather than the
    # whole sheet being refused for its printed copy.
    printed, too_long = [], []
    for name, players in (("key.pdf", False), ("key-players.pdf", True)):
        try:
            printed.append((name, booklet_pdf(world_dir, sheet, players=players, here=here)))
        except ValueError as error:
            if "pages" not in str(error):
                raise
            too_long.append(name)
    if too_long:
        note += (f"{' and '.join(too_long)} {'is' if len(too_long) == 1 else 'are'} left out: printed, "
                 f"{'it' if len(too_long) == 1 else 'they'} would run past {MAX_PRINTED_PAGES} pages. "
                 "The Markdown booklets hold every hex in full; export a smaller region or larger hexes "
                 "to print them.\n")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("hexes.csv", table.getvalue())
        bundle.writestr("hexes.json", json.dumps(sheet, ensure_ascii=False, indent=1))
        bundle.writestr("hexmap.svg", svg(sheet))
        bundle.writestr("key.md", booklet(world_dir, sheet, here=here))
        bundle.writestr("key-players.md", booklet(world_dir, sheet, players=True, here=here))
        for name, body in printed:
            bundle.writestr(name, body)
        if fine is not None:
            rows = io.StringIO()
            writer = csv.writer(rows, lineterminator="\r\n")
            writer.writerow(["parent", *header])
            for cell in fine["hexes"]:
                writer.writerow([cell["parent"], *[cell[key] if key != "settlements" else "; ".join(cell[key])
                                                   for key in header]])
            bundle.writestr("nested.csv", rows.getvalue())
            # Land hexes first, then the rest, up to the cap.
            order = sorted(sheet["hexes"], key=lambda cell: cell["land_share"] < 0.05)
            held = {row["parent"] for row in fine["hexes"]}
            drawn = 0
            for cell in order:
                if drawn >= MAX_NESTED_SHEETS:
                    break
                if cell["hex"] in held:
                    bundle.writestr(f"nested/{cell['hex']}.svg", svg(_part(fine, cell["hex"])))
                    drawn += 1
            note += (f"Nested: each hex is read again as {nest} hexes across ({fine['size_km']:g} km), "
                     f"{len(fine['hexes']):,} in all. nested.csv lists every one with the hex it lies in (parent); "
                     f"nested/<hex>.svg draws {drawn:,} of the hexes' fine sheets, land first.\n")
            if fine.get("finer_from"):
                note += ("Fine hexes over a region map built in this world read their terrain, land share, heights "
                         "and coast from that map's own finer cells (" + ", ".join(fine["finer_from"]) + "), the "
                         "finest first, and their rivers and lakes from that map's own water; their realms and "
                         "settlements are the world's.\n")
    sheet["nested"] = len(fine["hexes"]) if fine is not None else 0
    with zipfile.ZipFile(stream, "a", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("README.txt", note)
    return stream.getvalue(), sheet
