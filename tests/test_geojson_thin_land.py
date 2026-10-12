"""A GeoJSON's thin continent survives the import review and the build.

Tester report on Delta V6: "I just exported my map from QGIS in a GeoJSON
format, then opened it in CartoVox. The middle continent is still gone." The
file held three landmasses on a lon/lat world; the middle one is a thin
S-shaped continent a few degrees wide (about -103..-91 lon, -3..33 lat).

The review's default cleanup, "Remove small artifacts" (op ``despeckle``),
also deletes any component a few pixels thick as a scale bar or graticule
line -- right for a picture, wrong for polygons: at the 1024 x 512 a GeoJSON
is read at, that continent is about seven pixels thick and was deleted
whole. The same review called the world-spanning file "a region of a larger
planet" at 68% of the world's width, moving every landmass off its own
coordinates. Both are fixed for vector files (GeoJSON, shapefile); a picture
is cleaned as before.
"""
from __future__ import annotations

import base64
import io
import json
import math

import numpy as np
from PIL import Image

from test_terrain_imports import _polygon_record, shapefile, zipped
from world.import_workshop import VECTOR_OUTLINES_KEPT, inspect, prepare_generation
from world.terrain_interchange import geojson_land

#: The browser's default request (web/import-workshop.js importOperations).
DEFAULT_OPERATIONS = [{"op": "despeckle", "min_cells": 8}]

#: The middle continent, traced off the tester's QGIS screenshot: north tip,
#: down the east coast, back up the west coast.
MIDDLE = [(-100.1, 32.9), (-98.8, 30.4), (-97.0, 28.0), (-95.7, 26.5), (-93.2, 24.2),
          (-91.6, 21.3), (-91.3, 19.0), (-92.8, 16.5), (-96.0, 14.6), (-99.0, 11.7),
          (-100.9, 7.9), (-101.3, 5.0), (-99.9, 2.1), (-97.0, -0.8), (-93.7, -3.1),
          (-95.7, -2.7), (-98.6, -1.2), (-101.8, 3.1), (-103.4, 6.9), (-102.8, 9.8),
          (-100.9, 12.7), (-98.0, 15.6), (-95.7, 18.5), (-95.1, 21.3), (-96.7, 25.2),
          (-98.6, 28.0), (-100.3, 31.9), (-100.1, 32.9)]

#: (west, east, south, north) boxes around each landmass, in degrees.
BOXES = {"west": (-176, -128, -16, 16), "middle": (-106, -86, -6, 36),
         "north_east": (-20, 16, 26, 66)}


def _blob(lon, lat, half_width, half_height, phase, count=120):
    """A rough closed outline, counter-clockwise (RFC 7946 exterior)."""
    ring = []
    for index in range(count):
        angle = 2 * math.pi * index / count
        radius = 1 + 0.12 * math.sin(3 * angle + phase) + 0.06 * math.sin(7 * angle + 2 * phase)
        ring.append((lon + half_width * radius * math.cos(angle),
                     lat + half_height * radius * math.sin(angle)))
    return ring + [ring[0]]


def _counter_clockwise(ring):
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:]))
    return list(ring) if area > 0 else list(reversed(ring))


def _outlines():
    middle = _counter_clockwise(MIDDLE)
    return {"west": _blob(-152.5, 0.0, 19.5, 11.5, 0.4),
            "middle": middle,
            "north_east": _blob(-1.5, 46.5, 13.5, 16.5, 1.9)}


def qgis_geojson(z: bool = False) -> bytes:
    """What QGIS writes: MultiPolygons, a CRS84 ``crs``, long decimals, names."""
    def coords(ring):
        return [[round(x, 15), round(y, 15)] + ([0.0] if z else []) for x, y in ring]
    features = [{"type": "Feature", "properties": {"fid": number, "name": name},
                 "geometry": {"type": "MultiPolygon", "coordinates": [[coords(ring)]]}}
                for number, (name, ring) in enumerate(_outlines().items(), 1)]
    return json.dumps({
        "type": "FeatureCollection", "name": "Alt_Earth",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features}).encode()


def lonlat_shapefile() -> bytes:
    records = [_polygon_record(number, [list(reversed(ring))])  # clockwise outer rings
               for number, ring in enumerate(_outlines().values(), 1)]
    return zipped({"alt_earth/alt_earth.shp": shapefile(records),
                   "alt_earth/alt_earth.shx": b"\x00" * 100})


def _counts(mask):
    height, width = mask.shape
    out = {}
    for name, (west, east, south, north) in BOXES.items():
        x0, x1 = int((west + 180) / 360 * width), int((east + 180) / 360 * width)
        y0, y1 = int((90 - north) / 180 * height), int((90 - south) / 180 * height)
        out[name] = int(mask[y0:y1, x0:x1].sum())
    return out


def _mask_from_png(data_url_or_bytes):
    if isinstance(data_url_or_bytes, str):
        data_url_or_bytes = base64.b64decode(data_url_or_bytes.split(",", 1)[1])
    with Image.open(io.BytesIO(data_url_or_bytes)) as image:
        return np.asarray(image.convert("L")) > 127


def _review(data: bytes, filename: str):
    return inspect(data, filename, DEFAULT_OPERATIONS, intents=["coastline", "elevation"],
                   complete_world=None, coverage_fraction=0.68, ocean_margin=1.0,
                   import_rivers="author")


def test_the_fixture_is_the_tester_s_map():
    raw = geojson_land(qgis_geojson())[0] > 0.5
    counts = _counts(raw)
    # Thin: under 1,000 cells over 36 degrees of latitude, so its average
    # thickness is under the eight pixels the stroke cleanup removes.
    assert 500 < counts["middle"] < 1000
    assert counts["west"] > 4000 and counts["north_east"] > 4000


def test_the_review_keeps_a_thin_continent_from_geojson():
    data = qgis_geojson()
    raw = geojson_land(data)[0] > 0.5
    for payload in (data, qgis_geojson(z=True)):
        result = _review(payload, "Alt_Earth.geojson")
        review = _mask_from_png(result["land_mask_data_url"])
        assert review.shape == raw.shape
        # Every polygon is kept, cell for cell: it was 689 -> 0 before.
        assert np.array_equal(review, raw)
        assert _counts(review)["middle"] == _counts(raw)["middle"]
        assert result["after"]["specks_removed"] == 0
        assert [step["op"] for step in result["applied"]] == []
        assert result["rejected"] == [{"op": "despeckle", "reason": VECTOR_OUTLINES_KEPT}]
        assert result["source"]["vector"] == "geojson"
        coastline = next(row for row in result["report"]["preserved"]
                         if row["what"] == "Coastline")
        assert "however thin or small" in coastline["detail"]


def test_a_lonlat_geojson_is_the_whole_planet_by_default():
    """Its coordinates already place every coast: no 68% region."""
    result = _review(qgis_geojson(), "Alt_Earth.geojson")
    assert result["world_extent"]["suggested"] == "planet"
    assert "longitude and latitude" in result["world_extent"]["reason"]
    assert result["placement"]["enabled"] is False
    # The share the review shows is the file's own land on the sphere, not
    # the land squeezed into a region (it read 1.46% before, 3.1% now).
    assert result["placement"]["imported_land_fraction"] > 0.028


def test_generation_receives_the_thin_continent_where_the_file_puts_it():
    data = qgis_geojson()
    raw = geojson_land(data)[0] > 0.5
    review = _review(data, "Alt_Earth.geojson")
    prepared = prepare_generation(
        data, "Alt_Earth.geojson", DEFAULT_OPERATIONS, kind="",
        sea_level=review["sea_level"],
        complete_world=review["world_extent"]["suggested"] == "region",
        coverage_fraction=0.68, import_rivers="author")
    land = _mask_from_png(prepared["data"])
    assert land.shape == raw.shape
    assert np.array_equal(land, raw)
    assert prepared["report"]["specks_removed"] == 0
    assert prepared["report"]["world_completion"]["enabled"] is False
    assert prepared["report"]["import_report"]["preserved"][0]["detail"].endswith(
        "however thin or small.")


def test_a_shapefile_of_the_same_map_keeps_it_too():
    data = lonlat_shapefile()
    result = _review(data, "alt_earth.zip")
    review = _mask_from_png(result["land_mask_data_url"])
    assert _counts(review)["middle"] > 500
    assert result["world_extent"]["suggested"] == "planet"
    assert "shapefile" in result["world_extent"]["reason"]


def test_a_picture_is_still_cleaned_of_its_pen_strokes():
    """Other imports are unchanged: a scale bar on a land/water picture is
    still a pen stroke, and still removed."""
    sheet = np.zeros((256, 512), dtype=np.uint8)
    yy, xx = np.mgrid[:256, :512]
    sheet[((xx - 180) / 70.0) ** 2 + ((yy - 120) / 50.0) ** 2 < 1] = 255
    sheet[220:223, 330:470] = 255  # a scale bar in the sea
    stream = io.BytesIO()
    Image.fromarray(sheet, mode="L").save(stream, format="PNG")
    result = _review(stream.getvalue(), "sheet.png")
    review = _mask_from_png(result["land_mask_data_url"])
    height, width = review.shape
    bar = review[int(215 / 256 * height):int(228 / 256 * height),
                 int(325 / 512 * width):int(475 / 512 * width)]
    assert not bar.any()
    assert result["after"]["specks_removed"] >= 1
    assert [step["op"] for step in result["applied"]] == ["despeckle"]
    assert "vector" not in result["source"]


def test_a_vector_files_narrow_water_is_never_read_as_a_river():
    """The review called narrow water between a GeoJSON's polygons "1 river
    read from your sheet" and filled it back in as land: a drawn fjord or
    strait became a river channel through the author's coastline."""
    from world.import_workshop import read_map_rivers

    land = np.zeros((128, 256), dtype=bool)
    land[20:108, 40:216] = True
    land[63:65, 40:150] = False         # a two-cell inlet from the west coast
    # A picture's narrow blue is a river, filled in as land.
    filled, picture = read_map_rivers({"rgb": None}, land, "author")
    assert picture["count"] == 1 and filled.sum() > land.sum()
    # A vector file's is the author's own water, kept as drawn.
    kept, reading = read_map_rivers({"vector": "geojson", "rgb": None}, land, "author")
    assert reading["count"] == 0 and reading["enabled"] is False
    assert np.array_equal(kept, land)
