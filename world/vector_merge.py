"""Several GeoJSON files or shapefiles, made into one import.

A GIS author's world is often a folder of layers -- one GeoJSON per
continent, a shapefile of islands -- rather than one file. Chosen together
they used to go to the picture mosaic (world/import_mosaic.py), which
combines pictures and cannot read a polygon. Here each file is read on its
own terms: its own coordinate system is detected and its positions turned
into WGS 84 longitude and latitude (world/crs.py), exactly as a single-file
import would. The features are then laid side by side in one RFC 7946
FeatureCollection, which the ordinary import reads like any other GeoJSON:
its polygons are unioned into the land, its rivers, roads, towns and borders
take the path a single file's do (world/geojson_geometry.py), and the sheet
is the whole planet, as it is for any vector file.

The combined file says what it was made from in a ``cartovox_merged_from``
member, so the import's review can list every file and what was read from
it. Nothing is kept here.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Mapping, Sequence

#: The files one combined import may hold.
MAX_FILES = 24
VECTOR_EXTENSIONS = (".geojson", ".json", ".shp", ".zip")
MERGED_NAME = "combined-map.geojson"
MERGED_MEMBER = "cartovox_merged_from"


def is_vector_name(filename: str) -> bool:
    return os.path.splitext(str(filename or ""))[1].lower() in VECTOR_EXTENSIONS


def _features(document: Any) -> List[Dict[str, Any]]:
    """Every feature of a GeoJSON document, a bare geometry wrapped as one."""
    if not isinstance(document, Mapping):
        return []
    kind = document.get("type")
    if kind == "FeatureCollection":
        return [dict(item) for item in document.get("features") or [] if isinstance(item, Mapping)]
    if kind == "Feature":
        return [dict(document)]
    if kind in ("Polygon", "MultiPolygon", "LineString", "MultiLineString", "Point",
                "MultiPoint", "GeometryCollection"):
        return [{"type": "Feature", "properties": {}, "geometry": dict(document)}]
    return []


def _bounds(features: Sequence[Mapping[str, Any]]):
    """[west, south, east, north] of every position, or None."""
    lons: List[float] = []
    lats: List[float] = []

    def walk(value):
        if isinstance(value, list) and value and isinstance(value[0], (int, float)) \
                and not isinstance(value[0], bool):
            if len(value) >= 2:
                lons.append(float(value[0]))
                lats.append(float(value[1]))
        elif isinstance(value, list):
            for item in value:
                walk(item)

    def geometry(item):
        if not isinstance(item, Mapping):
            return
        if item.get("type") == "GeometryCollection":
            for child in item.get("geometries") or []:
                geometry(child)
        else:
            walk(item.get("coordinates"))

    for feature in features:
        geometry(feature.get("geometry"))
    if not lons:
        return None
    return [round(min(lons), 6), round(min(lats), 6), round(max(lons), 6), round(max(lats), 6)]


def _read_geojson(data: bytes, name: str):
    from . import crs as crs_module
    from .merak_import import looks_like_merak
    from .terrain_interchange import looks_like_azgaar
    try:
        document = json.loads(data)
    except RecursionError as exc:
        raise ValueError(f"{name} is nested too deeply to read.") from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"{name} is not a GeoJSON file: {exc}") from exc
    if looks_like_azgaar(document) or looks_like_merak(document) or name.lower().endswith(".warmap"):
        raise ValueError(f"{name} is a whole world from another map maker, not a GeoJSON "
                         "layer; import it on its own.")
    if not _features(document):
        raise ValueError(f"{name} holds no GeoJSON features.")
    try:
        found = crs_module.from_geojson(document)
    except crs_module.CRSError as exc:
        raise ValueError(_cannot_join(name, str(exc))) from exc
    if found is not None and found.reprojects:
        document = crs_module.reproject_geojson(document, found)
    return document, found, ""


def _cannot_join(name: str, reason: str) -> str:
    return (f"{name} cannot be placed with the other files: {reason.rstrip('.')}. "
            "The others were not imported either; fix this one or leave it out.")


def merge(files: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """One GeoJSON from several vector files, and what was read from each.

    ``files`` are ``{"data": bytes, "filename": str}``. Every file must be a
    GeoJSON or a shapefile (``.shp`` or a zip of one). A file whose
    coordinate system cannot be turned into longitude and latitude, or whose
    numbers are not degrees and which names no system, refuses the whole
    combination by its name: placing the rest without it would put a
    continent nowhere.
    """
    from . import crs as crs_module
    from .geojson_geometry import carried, read as read_geometry
    from .terrain_interchange import (geojson_land, shapefile_degrees_message,
                                      shapefile_document)
    entries = [entry for entry in files or [] if isinstance(entry, Mapping)]
    if len(entries) < 2:
        raise ValueError("Choose two or more GeoJSON files or shapefiles to combine.")
    if len(entries) > MAX_FILES:
        raise ValueError(f"Combine at most {MAX_FILES} files at once.")
    features: List[Dict[str, Any]] = []
    records: List[Dict[str, Any]] = []
    for entry in entries:
        name = str(entry.get("filename") or "file")[:160]
        data = entry.get("data") or b""
        if not is_vector_name(name):
            raise ValueError(f"{name} is not a GeoJSON file or a shapefile. Combine vector "
                             "files with vector files; pictures go to Combine several files.")
        extension = os.path.splitext(name)[1].lower()
        if extension in (".shp", ".zip"):
            try:
                document, found, projection = shapefile_document(data, name)
            except crs_module.CRSError as exc:
                raise ValueError(_cannot_join(name, str(exc))) from exc
            except ValueError as exc:
                raise ValueError(f"{name}: {exc}") from exc
            source = "shapefile"
        else:
            document, found, projection = _read_geojson(data, name)
            source = "geojson"
        # The same read a single-file import makes, so a file that would be
        # refused alone is refused here, by name.
        try:
            land, _meta = geojson_land(json.dumps(document).encode(), 256, 128)
        except crs_module.CRSError as exc:
            raise ValueError(_cannot_join(name, str(exc))) from exc
        except ValueError as exc:
            message = str(exc)
            if source == "shapefile" and "longitude/latitude" in message:
                message = shapefile_degrees_message(found, projection)
                raise ValueError(_cannot_join(name, message)) from exc
            if "longitude/latitude" in message:
                raise ValueError(_cannot_join(name, message)) from exc
            raise ValueError(f"{name}: {message}") from exc
        own = _features(document)
        geometry = read_geometry({"type": "FeatureCollection", "features": own})
        polygons = sum(1 for feature in own
                       if (feature.get("geometry") or {}).get("type") in ("Polygon", "MultiPolygon"))
        crs = found.summary() if found is not None else None
        records.append({
            "filename": name, "source": source, "bytes": len(data),
            "features": len(own), "land_polygons": polygons,
            "land_share": round(float(land.mean()), 5),
            "carried": carried(geometry), "skipped": geometry["skipped"],
            "crs": (crs or {}).get("label") or "longitude/latitude (WGS 84)",
            "reprojected": bool(found is not None and found.reprojects),
            **({"crs_note": crs["note"]} if crs and crs.get("note") else {}),
            "bounds": _bounds(own),
        })
        features.extend(own)
    bounds = _bounds(features)
    merged = {"type": "FeatureCollection", MERGED_MEMBER: records,
              **({"bbox": bounds} if bounds else {}), "features": features}
    data = json.dumps(merged, separators=(",", ":")).encode()
    return {"data": data, "filename": MERGED_NAME, "files": records, "bounds": bounds,
            "summary": summary(records)}


def summary(records: Sequence[Mapping[str, Any]]) -> str:
    """One sentence on what the combination holds."""
    count = len(records)
    reprojected = sum(1 for record in records if record.get("reprojected"))
    land = sum(int(record.get("land_polygons") or 0) for record in records)
    text = (f"{count} files combined: {land} land outline{'' if land == 1 else 's'}, "
            "unioned into one coastline")
    if reprojected:
        text += (f"; {reprojected} file{' was' if reprojected == 1 else 's were'} "
                 "reprojected to longitude and latitude first")
    return text + "."


def merged_from(data: bytes):
    """The files a combined GeoJSON says it was made from, or None."""
    if b'"' + MERGED_MEMBER.encode() + b'"' not in data[:65536]:
        return None
    try:
        document = json.loads(data)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    records = document.get(MERGED_MEMBER) if isinstance(document, Mapping) else None
    return [dict(record) for record in records if isinstance(record, Mapping)] \
        if isinstance(records, list) else None
