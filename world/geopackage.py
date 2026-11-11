"""The world's mapped features as an OGC GeoPackage.

A GeoPackage is one SQLite file that QGIS, ArcGIS and GDAL open as a set of
layers. It is the GIS format the GeoJSON export cannot be: several layers in
one file, each with its own typed columns, and a coordinate system stated in
the file rather than assumed.

The features are the ones the GeoJSON export carries (the traced coastline,
realms, every city and town, story pins,
capitals, places of power, roads, sea lanes, river reaches and lake nodes),
one layer per kind. Coordinates are this world's own degrees on a sphere of
its own radius, declared as a custom geographic CRS -- the same one the
scientific bundle's rasters use -- so a GIS measures distances on this
planet rather than on Earth.

Written with the standard library's ``sqlite3``: the format is a handful of
required tables and a small geometry header in front of ordinary WKB, and
nothing here needs GDAL. Follows OGC GeoPackage 1.3 (12-128r18).
"""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import struct
import tempfile
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple
from .windows_safe import replace_file

#: 'GPKG' and version 1.3.0, as the spec asks every GeoPackage to declare.
APPLICATION_ID = 0x47504B47
USER_VERSION = 10300

#: This world's CRS. Any integer outside the reserved -1, 0 and EPSG range
#: works; the definition is what tools read.
WORLD_SRS_ID = 990001

WGS84_WKT = (
    'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563,'
    'AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,'
    'AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,'
    'AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4326"]]')

_WKB_CODES = {"Point": 1, "LineString": 2, "Polygon": 3, "MultiPoint": 4,
              "MultiLineString": 5, "MultiPolygon": 6, "GeometryCollection": 7}
_TYPE_NAMES = {"Point": "POINT", "LineString": "LINESTRING", "Polygon": "POLYGON",
               "MultiPoint": "MULTIPOINT", "MultiLineString": "MULTILINESTRING",
               "MultiPolygon": "MULTIPOLYGON", "GeometryCollection": "GEOMETRYCOLLECTION"}


def _point(coords) -> bytes:
    return struct.pack("<dd", float(coords[0]), float(coords[1]))


def _ring(coords) -> bytes:
    return struct.pack("<I", len(coords)) + b"".join(_point(c) for c in coords)


def wkb(geometry: Mapping[str, Any]) -> bytes:
    """Little-endian 2D WKB for one GeoJSON geometry."""
    kind = geometry["type"]
    if kind not in _WKB_CODES:
        raise ValueError(f"Unsupported geometry type {kind!r}")
    head = struct.pack("<BI", 1, _WKB_CODES[kind])
    coords = geometry.get("coordinates")
    if kind == "Point":
        return head + _point(coords)
    if kind == "LineString":
        return head + _ring(coords)
    if kind == "Polygon":
        return head + struct.pack("<I", len(coords)) + b"".join(_ring(r) for r in coords)
    if kind == "GeometryCollection":
        parts = geometry.get("geometries") or []
        return head + struct.pack("<I", len(parts)) + b"".join(wkb(p) for p in parts)
    single = {"MultiPoint": "Point", "MultiLineString": "LineString",
              "MultiPolygon": "Polygon"}[kind]
    return head + struct.pack("<I", len(coords)) + b"".join(
        wkb({"type": single, "coordinates": part}) for part in coords)


def _positions(geometry: Mapping[str, Any]) -> Iterable[Tuple[float, float]]:
    if geometry["type"] == "GeometryCollection":
        for part in geometry.get("geometries") or []:
            yield from _positions(part)
        return

    def walk(value):
        if value and isinstance(value[0], (int, float)):
            yield float(value[0]), float(value[1])
        else:
            for item in value:
                yield from walk(item)

    yield from walk(geometry.get("coordinates") or [])


def envelope(geometry: Mapping[str, Any]) -> Optional[Tuple[float, float, float, float]]:
    """(min x, max x, min y, max y), the order a GeoPackage header uses."""
    points = list(_positions(geometry))
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), max(xs), min(ys), max(ys)


def geometry_blob(geometry: Mapping[str, Any], srs_id: int = WORLD_SRS_ID) -> bytes:
    """The GeoPackage binary: 'GP', version, flags, SRS id, envelope, WKB."""
    box = envelope(geometry)
    # Flags: bit 0 little-endian header; bits 1-3 envelope [minx,maxx,miny,maxy];
    # bit 4 empty geometry.
    flags = 0b1 | ((1 if box else 0) << 1) | ((0 if box else 1) << 4)
    header = b"GP" + bytes([0, flags]) + struct.pack("<i", srs_id)
    if box:
        header += struct.pack("<dddd", *box)
    return header + wkb(geometry)


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")
    return slug or "features"


def _column_type(values: List[Any]) -> str:
    present = [v for v in values if v is not None]
    if present and all(isinstance(v, int) and not isinstance(v, bool) for v in present):
        return "INTEGER"
    if present and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in present):
        return "REAL"
    return "TEXT"


def _cell(value: Any, kind: str) -> Any:
    if value is None:
        return None
    if kind in ("INTEGER", "REAL"):
        return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def layers(document: Mapping[str, Any]) -> Dict[str, List[Mapping[str, Any]]]:
    """The collection's features grouped by kind, each kind one layer."""
    grouped: Dict[str, List[Mapping[str, Any]]] = {}
    for feature in document.get("features") or []:
        geometry = feature.get("geometry")
        if not geometry or geometry.get("type") not in _WKB_CODES:
            continue
        name = _slug((feature.get("properties") or {}).get("type"))
        grouped.setdefault(name, []).append(feature)
    return grouped


def _create_core(connection: sqlite3.Connection, radius_km: float, world_name: str) -> None:
    from .scientific_export import _crs_wkt

    connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
    connection.execute(f"PRAGMA user_version = {USER_VERSION}")
    connection.execute(
        "CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER "
        "PRIMARY KEY, organization TEXT NOT NULL, organization_coordsys_id INTEGER "
        "NOT NULL, definition TEXT NOT NULL, description TEXT)")
    connection.executemany(
        "INSERT INTO gpkg_spatial_ref_sys VALUES (?, ?, ?, ?, ?, ?)", [
            ("Undefined cartesian SRS", -1, "NONE", -1, "undefined",
             "undefined cartesian coordinate reference system"),
            ("Undefined geographic SRS", 0, "NONE", 0, "undefined",
             "undefined geographic coordinate reference system"),
            ("WGS 84 geodetic", 4326, "EPSG", 4326, WGS84_WKT,
             "longitude/latitude coordinates in decimal degrees on the WGS 84 spheroid"),
            (f"{world_name} (sphere, radius {radius_km:,.0f} km)", WORLD_SRS_ID,
             "CARTOVOX", 1, _crs_wkt(radius_km),
             f"Longitude and latitude on {world_name}, a sphere of {radius_km:,.0f} km: "
             "this world's own degrees, not Earth's."),
        ])
    connection.execute(
        "CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type "
        "TEXT NOT NULL, identifier TEXT UNIQUE, description TEXT DEFAULT '', "
        "last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), "
        "min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER, "
        "CONSTRAINT fk_gc_r_srs_id FOREIGN KEY (srs_id) REFERENCES "
        "gpkg_spatial_ref_sys(srs_id))")
    connection.execute(
        "CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT "
        "NOT NULL, geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT "
        "NOT NULL, m TINYINT NOT NULL, CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, "
        "column_name), CONSTRAINT uk_gc_table_name UNIQUE (table_name), CONSTRAINT "
        "fk_gc_tn FOREIGN KEY (table_name) REFERENCES gpkg_contents(table_name), "
        "CONSTRAINT fk_gc_srs FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys "
        "(srs_id))")


def write(document: Mapping[str, Any], target: str, *, radius_km: float = 6371.0,
          world_name: str = "World") -> Dict[str, Any]:
    """Write ``document`` (a GeoJSON FeatureCollection) to ``target``."""
    grouped = layers(document)
    if not grouped:
        raise ValueError("This world has no mapped features to export")
    directory = os.path.dirname(target) or "."
    fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    os.close(fd)
    os.unlink(temporary)
    summary: Dict[str, int] = {}
    try:
        connection = sqlite3.connect(temporary)
        try:
            _create_core(connection, float(radius_km), str(world_name))
            for table, features in sorted(grouped.items()):
                kinds = {f["geometry"]["type"] for f in features}
                type_name = _TYPE_NAMES[kinds.pop()] if len(kinds) == 1 else "GEOMETRY"
                keys = sorted({k for f in features for k in (f.get("properties") or {})
                               if k != "type" and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k)
                               and k.lower() not in ("fid", "geom")})
                columns = {k: _column_type([(f.get("properties") or {}).get(k) for f in features])
                           for k in keys}
                definition = ", ".join(f'"{k}" {columns[k]}' for k in keys)
                connection.execute(
                    f'CREATE TABLE "{table}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, '
                    f'geom {type_name}' + (f", {definition}" if definition else "") + ")")
                boxes = []
                rows = []
                for feature in features:
                    geometry = feature["geometry"]
                    box = envelope(geometry)
                    if box:
                        boxes.append(box)
                    props = feature.get("properties") or {}
                    rows.append([geometry_blob(geometry)]
                                + [_cell(props.get(k), columns[k]) for k in keys])
                placeholders = ", ".join("?" for _ in range(len(keys) + 1))
                names = ", ".join(["geom"] + [f'"{k}"' for k in keys])
                connection.executemany(
                    f'INSERT INTO "{table}" ({names}) VALUES ({placeholders})', rows)
                bounds = ((min(b[0] for b in boxes), min(b[2] for b in boxes),
                           max(b[1] for b in boxes), max(b[3] for b in boxes))
                          if boxes else (None, None, None, None))
                label = str((features[0].get("properties") or {}).get("type") or table)
                connection.execute(
                    "INSERT INTO gpkg_contents (table_name, data_type, identifier, "
                    "description, min_x, min_y, max_x, max_y, srs_id) VALUES "
                    "(?, 'features', ?, ?, ?, ?, ?, ?, ?)",
                    (table, label, f"{label} on {world_name}, exported by CartoVox",
                     *bounds, WORLD_SRS_ID))
                connection.execute(
                    "INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, ?, 0, 0)",
                    (table, type_name, WORLD_SRS_ID))
                summary[table] = len(features)
            connection.commit()
        finally:
            connection.close()
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"path": target, "layers": summary, "features": sum(summary.values()),
            "srs_id": WORLD_SRS_ID, "radius_km": float(radius_km)}
