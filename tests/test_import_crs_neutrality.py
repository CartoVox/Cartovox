"""Files already in longitude/latitude import exactly as they did before.

Coordinate-system detection (world/crs.py) reprojects a file in Web Mercator
or a UTM zone. It must change nothing for a file that was already in degrees:
a WGS 84 GeoTIFF, a shapefile whose .prj says WGS 84, and RFC 7946 GeoJSON.

The digests below were computed by the code at ad5eed8c, before world/crs.py
existed, from the same bytes these builders make. This module deliberately
imports nothing that commit lacks, so the same builders can be run against
both trees (the evidence script that produced the digests did exactly that).
"""
from __future__ import annotations

import hashlib
import io
import json

import numpy as np
from PIL import Image
from PIL.TiffImagePlugin import ImageFileDirectory_v2

from test_terrain_imports import _polygon_record, _ring, shapefile, zipped
from world import terrain_interchange as ti
from world.geojson_geometry import read as read_geometry
from world.import_workshop import read_source

#: The .prj GDAL writes for EPSG:4326.
WGS84_PRJ = ('GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563,'
             'AUTHORITY["EPSG","7030"]],AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,'
             'AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,AUTHORITY["EPSG",'
             '"9122"]],AXIS["Latitude",NORTH],AXIS["Longitude",EAST],AUTHORITY["EPSG","4326"]]')

#: GTModelType geographic, PixelIsArea, GeographicType EPSG:4326.
WGS84_GEOKEYS = (1, 1, 0, 3, 1024, 0, 1, 2, 1025, 0, 1, 1, 2048, 0, 1, 4326)


def lonlat_geotiff(geokeys=WGS84_GEOKEYS) -> bytes:
    """A whole-globe DEM at 3 degrees a pixel with a no-data corner."""
    rng = np.random.default_rng(20261012)
    values = (rng.random((60, 120)) * 3000.0 - 500.0).astype(np.float32)
    values[:5, :7] = -9999.0
    info = ImageFileDirectory_v2()
    info[ti.GEOTIFF_PIXEL_SCALE] = (3.0, 3.0, 0.0)
    info[ti.GEOTIFF_TIEPOINT] = (0.0, 0.0, 0.0, -180.0, 90.0, 0.0)
    info[ti.GEOTIFF_NODATA] = "-9999"
    if geokeys:
        info.tagtype[34735] = 3
        info[34735] = geokeys
    buffer = io.BytesIO()
    Image.fromarray(values, mode="F").save(buffer, format="TIFF", tiffinfo=info)
    return buffer.getvalue()


def _outlines():
    """An outline with a lake, an island, and an irregular coast."""
    outer = _ring([(-40, -30), (-40, 30), (40, 30), (40, -30)])
    hole = _ring([(-10, -10), (10, -10), (10, 10), (-10, 10)])
    island = _ring([(60, 10), (60, 30), (80, 30), (80, 10)])
    angles = np.linspace(0, 2 * np.pi, 41)[:-1]
    radius = 12 + 5 * np.sin(5 * angles)
    # Clockwise, as a shapefile's outer rings run.
    coast = _ring([(round(-120 + r * np.cos(-a), 6), round(-45 + r * np.sin(-a), 6))
                   for r, a in zip(radius, angles)])
    return [[outer, hole], [island], [coast]]


def lonlat_shapefile(prj: str = WGS84_PRJ) -> bytes:
    shp = shapefile([_polygon_record(number, rings)
                     for number, rings in enumerate(_outlines(), 1)])
    members = {"coast/coast.shp": shp, "coast/coast.shx": b"\x00" * 100}
    if prj:
        members["coast/coast.prj"] = prj
    return zipped(members)


def lonlat_geojson(crs=None) -> bytes:
    """Land outlines, a river and a town, in RFC 7946 longitude/latitude."""
    (outer, hole), (island,), (coast,) = _outlines()
    document = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {},
         "geometry": {"type": "Polygon", "coordinates": [outer[::-1], hole[::-1]]}},
        {"type": "Feature", "properties": {},
         "geometry": {"type": "MultiPolygon", "coordinates": [[island[::-1]], [coast[::-1]]]}},
        {"type": "Feature", "properties": {"waterway": "river", "name": "Ash"},
         "geometry": {"type": "LineString",
                      "coordinates": [[-30, -20], [-20, -15], [-12, -12.5]]}},
        {"type": "Feature", "properties": {"place": "town", "name": "Halt"},
         "geometry": {"type": "Point", "coordinates": [25.5, 12.25]}},
    ]}
    if crs is not None:
        document["crs"] = crs
    return json.dumps(document).encode()


def digest(array) -> str:
    array = np.ascontiguousarray(array)
    head = f"{array.dtype.str}{array.shape}".encode()
    return hashlib.sha256(head + array.tobytes()).hexdigest()


def fields():
    """Each lon/lat source's field, read the way the importer reads it."""
    with Image.open(io.BytesIO(lonlat_geotiff())) as image:
        geotiff, _meta = ti.geotiff_field(image)
    return {"geotiff": geotiff,
            "shapefile": ti.shapefile_field(lonlat_shapefile(), "coast.zip")[0],
            "geojson": ti.geojson_field(lonlat_geojson())}


#: Produced by the code at ad5eed8c (before world/crs.py) from these bytes.
BEFORE = {
    "geotiff": "4722da85c72a81d5b652848f35ed15195f22303ebceb56fea343fb31bb073505",
    # The shapefile and the GeoJSON draw the same outlines, so the same mask.
    "shapefile": "4a13702da9ee85a1b456f066d88de94e3470a9297ac517e5b24e499810a16a6b",
    "geojson": "4a13702da9ee85a1b456f066d88de94e3470a9297ac517e5b24e499810a16a6b",
}
BEFORE_UNITS = {
    "geotiff": ("metres, from a georeferenced GeoTIFF spanning 360 by 180 degrees; "
                "35 no-data pixels read as sea"),
    "shapefile": "land mask, from a shapefile of 3 outlines in WGS 84",
    "geojson": "land mask",
}


def test_lonlat_fields_are_byte_identical_to_before_crs_detection():
    assert {name: digest(field) for name, field in fields().items()} == BEFORE


def test_lonlat_units_text_is_unchanged():
    units = {"geotiff": read_source(lonlat_geotiff(), "dem.tif")["units"],
             "shapefile": read_source(lonlat_shapefile(), "coast.zip")["units"],
             "geojson": read_source(lonlat_geojson(), "coast.geojson")["units"]}
    assert units == BEFORE_UNITS


def test_naming_longitude_latitude_changes_nothing():
    """Saying "WGS 84" out loud -- GeoKeys, a .prj, a crs member -- is the
    same file as saying nothing."""
    with Image.open(io.BytesIO(lonlat_geotiff(geokeys=None))) as image:
        bare, bare_meta = ti.geotiff_field(image)
    with Image.open(io.BytesIO(lonlat_geotiff())) as image:
        named, named_meta = ti.geotiff_field(image)
    assert digest(bare) == digest(named)
    named_meta.pop("crs", None)
    assert named_meta == bare_meta

    assert digest(ti.shapefile_field(lonlat_shapefile(prj=""), "coast.zip")[0]) \
        == digest(ti.shapefile_field(lonlat_shapefile(), "coast.zip")[0])

    plain = lonlat_geojson()
    for crs in ({"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
                {"type": "name", "properties": {"name": "EPSG:4326"}},
                {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}}):
        named = lonlat_geojson(crs)
        assert digest(ti.geojson_field(named)) == digest(ti.geojson_field(plain))
        assert read_geometry(json.loads(named)) == read_geometry(json.loads(plain))
