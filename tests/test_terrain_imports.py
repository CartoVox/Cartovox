"""Bringing in a world someone else's tool made.

Two formats a tester asked for. GeoJSON coastlines and OBJ/STL meshes were
already read; these are the two that were not, and both were failing in a
way that told the author nothing:

* Azgaar's Fantasy Map Generator writes its whole world to a plain `.json`,
  which went straight to the GeoJSON coastline reader and came back
  "Unsupported GeoJSON geometry";
* a GeoTIFF is a TIFF, so a digital elevation model went down the image path
  and kept only how bright each pixel looked.
"""
from __future__ import annotations

import io
import json
import random

import numpy as np
import pytest
from PIL import Image
from PIL.TiffImagePlugin import ImageFileDirectory_v2

from world.import_workshop import read_source
from world import terrain_interchange as ti


def azgaar_document(cells_x=60, cells_y=36, seed=11, **overrides):
    """The shape FMG's "Save to machine" / "Export to JSON" writes."""
    rng = random.Random(seed)
    document = {
        "info": {"version": "1.99.00",
                 "description": "Azgaar's Fantasy Map Generator output"},
        "settings": {"mapName": "Ardenne", "heightExponent": 2,
                     "distanceUnit": "mi"},
        "mapCoordinates": {"latT": 90, "latN": 45, "latS": -45,
                           "lonT": 180, "lonW": -90, "lonE": 90},
        "grid": {"cellsX": cells_x, "cellsY": cells_y,
                 "heights": [rng.choice([0, 6, 13, 19, 20, 27, 52, 88, 100])
                             for _ in range(cells_x * cells_y)]},
        "pack": {"cells": [], "burgs": [], "states": []},
    }
    document.update(overrides)
    return document


def geotiff(values, pixel=(3.0, 3.0), origin=(-180.0, 90.0), nodata=None,
            mode="F"):
    info = ImageFileDirectory_v2()
    info[ti.GEOTIFF_PIXEL_SCALE] = (pixel[0], pixel[1], 0.0)
    info[ti.GEOTIFF_TIEPOINT] = (0.0, 0.0, 0.0, origin[0], origin[1], 0.0)
    if nodata is not None:
        info[ti.GEOTIFF_NODATA] = str(nodata)
    buffer = io.BytesIO()
    Image.fromarray(values, mode=mode).save(buffer, format="TIFF", tiffinfo=info)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Azgaar's Fantasy Map Generator
# ---------------------------------------------------------------------------

def test_an_azgaar_export_keeps_the_coastline_the_author_drew():
    """FMG stores 0-100 per cell with 20 as the waterline.

    Converting with their own curve and shifting the waterline to 0 m means
    the coastline lands exactly where they drew it, and the importer needs no
    sea-level guess at all -- so the land share the file describes is the
    land share that comes out.
    """
    document = azgaar_document()
    field, meta = ti.azgaar_field(json.dumps(document).encode())
    raw = np.asarray(document["grid"]["heights"], dtype=float)
    assert field.shape == (36, 60)
    assert meta["source"] == "azgaar-fmg"
    assert meta["cells"] == [60, 36]
    expected = float((raw >= ti.AZGAAR_SEA_LEVEL).mean())
    assert float((field >= 0).mean()) == pytest.approx(expected)
    assert meta["land_share"] == pytest.approx(expected)
    # The waterline is the datum, so sea is below it and land above it.
    assert field.min() < 0 < field.max()
    assert meta["extent"]["longitude_span_deg"] == 180


def test_the_height_exponent_comes_from_the_file_not_a_guess():
    """It is a setting in FMG, and it decides how tall the mountains are."""
    steep = ti.azgaar_field(json.dumps(
        azgaar_document(**{"settings": {"heightExponent": 3}}))[:].encode())[0]
    shallow = ti.azgaar_field(json.dumps(
        azgaar_document(**{"settings": {"heightExponent": 1.5}})).encode())[0]
    assert steep.max() > shallow.max()


def test_an_azgaar_json_is_read_as_a_map_not_as_a_coastline():
    source = read_source(json.dumps(azgaar_document()).encode(), "ardenne.json")
    assert source["kind"] == "elevation-metres"
    assert "Azgaar" in source["units"]
    assert source["azgaar"]["map_name"] == "Ardenne"


def test_a_geojson_json_still_reads_as_a_coastline():
    """The other kind of `.json`, which has always worked."""
    document = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {},
        "geometry": {"type": "Polygon", "coordinates": [
            [[-20, -20], [20, -20], [20, 20], [-20, 20], [-20, -20]]]}}]}
    source = read_source(json.dumps(document).encode(), "coast.json")
    assert source["kind"] == "numeric-grid"
    assert source["units"] == "land mask"


def test_a_json_that_is_neither_says_so_and_names_both():
    """It used to answer "Unsupported GeoJSON geometry", which describes a
    file the author did not choose."""
    with pytest.raises(ValueError) as caught:
        read_source(json.dumps({"hello": "world"}).encode(), "nope.json")
    message = str(caught.value)
    assert "GeoJSON" in message and "Azgaar" in message
    assert "Export to JSON" in message


def test_a_broken_azgaar_export_is_refused_by_name():
    for document, expected in (
        (azgaar_document(**{"grid": {"cellsX": 0, "cellsY": 0, "heights": []}}),
         "no grid size"),
        (azgaar_document(**{"grid": {"cellsX": 60, "cellsY": 36,
                                     "heights": [20, 20, 20]}}),
         "incomplete"),
    ):
        with pytest.raises(ValueError) as caught:
            ti.azgaar_field(json.dumps(document).encode())
        assert expected in str(caught.value)


def test_only_a_real_azgaar_export_is_claimed_as_one():
    assert ti.looks_like_azgaar(azgaar_document())
    for other in (None, [], "grid", {"grid": {"heights": "no"}},
                  {"grid": {"heights": [1, 2]}},          # no FMG sections
                  {"type": "FeatureCollection", "features": []}):
        assert not ti.looks_like_azgaar(other)


# ---------------------------------------------------------------------------
# GeoTIFF digital elevation models
# ---------------------------------------------------------------------------

def test_a_geotiff_dem_keeps_its_metres():
    """Read as a picture, a DEM keeps only how bright each pixel looked."""
    values = (np.indices((60, 120))[0] * 25.0 - 500.0).astype(np.float32)
    source = read_source(geotiff(values), "srtm.tif")
    assert source["kind"] == "elevation-metres"
    assert source["field"].min() == pytest.approx(-500.0)
    assert source["field"].max() == pytest.approx(values.max())
    assert "GeoTIFF" in source["units"]
    assert source["geotiff"]["pixel_size"] == [3.0, 3.0]
    assert source["geotiff"]["degrees"] is True


def test_nodata_becomes_sea_rather_than_the_deepest_trench_on_the_planet():
    """A GeoTIFF marks gaps with a sentinel like -9999. Left in place it is
    the lowest ground in the world and drags everything else up with it."""
    values = (np.indices((40, 80))[0] * 20.0).astype(np.float32)
    values[0:4, 0:5] = -9999.0
    source = read_source(geotiff(values, nodata=-9999), "gaps.tif")
    assert source["field"].min() > -9999
    assert source["geotiff"]["nodata_pixels"] == 20
    assert "no-data" in source["units"]


def test_a_tiff_without_the_tags_is_still_a_picture():
    """`.tif` has always been an image format too, and most of them are."""
    buffer = io.BytesIO()
    Image.fromarray((np.indices((40, 60))[0] * 4).astype(np.uint8)).save(
        buffer, format="TIFF")
    source = read_source(buffer.getvalue(), "scan.tif")
    assert source["kind"] == "image"


def test_a_georeferenced_colour_image_is_read_as_the_picture_it_is():
    """Coordinates do not make a painted map into a band of elevations."""
    rgb = (np.random.default_rng(5).random((30, 50, 3)) * 255).astype(np.uint8)
    source = read_source(geotiff(rgb, mode="RGB"), "painted.tif")
    assert source["kind"] == "image"


def test_a_projected_geotiff_is_not_described_in_degrees():
    """Metre-sized pixels are a projected CRS; saying "degrees" would be a
    claim about the file rather than a reading of it."""
    values = (np.indices((50, 50))[0] * 3.0).astype(np.float32)
    source = read_source(geotiff(values, pixel=(30.0, 30.0),
                                 origin=(400000.0, 5000000.0)), "utm.tif")
    assert source["geotiff"]["degrees"] is False
    assert "degrees" not in source["units"]


# ---------------------------------------------------------------------------
# Shapefiles
# ---------------------------------------------------------------------------

def _ring(points):
    closed = list(points)
    if closed[0] != closed[-1]:
        closed.append(closed[0])
    return closed


def _polygon_record(number, rings):
    import struct

    parts, points = [], []
    for ring in rings:
        parts.append(len(points))
        points.extend(ring)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    body = struct.pack("<i", 5)
    body += struct.pack("<4d", min(xs), min(ys), max(xs), max(ys))
    body += struct.pack("<ii", len(parts), len(points))
    body += b"".join(struct.pack("<i", part) for part in parts)
    body += b"".join(struct.pack("<2d", x, y) for x, y in points)
    return struct.pack(">ii", number, len(body) // 2) + body


def shapefile(records, shape_type=5, bbox=(-180, -90, 180, 90)):
    """A spec-correct `.shp`, so the reader is tested against the format and
    not against a second copy of itself."""
    import struct

    body = b"".join(records)
    header = struct.pack(">i", 9994) + b"\x00" * 20
    header += struct.pack(">i", (100 + len(body)) // 2)
    header += struct.pack("<ii", 1000, shape_type)
    header += struct.pack("<4d", *bbox) + struct.pack("<4d", 0, 0, 0, 0)
    assert len(header) == 100
    return header + body


def coastline_shp():
    """An outer ring clockwise with a hole inside it, and a second island.

    80 x 60 degrees of land, less a 20 x 20 hole, plus a 20 x 20 island:
    4,800 square degrees of a 64,800 square degree globe.
    """
    outer = _ring([(-40, -30), (-40, 30), (40, 30), (40, -30)])
    hole = _ring([(-10, -10), (10, -10), (10, 10), (-10, 10)])
    island = _ring([(60, 10), (60, 30), (80, 30), (80, 10)])
    return shapefile([_polygon_record(1, [outer, hole]),
                      _polygon_record(2, [island])])


def zipped(members):
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


def test_a_shapefile_becomes_the_coastline_it_draws():
    """Winding is the only thing in the format that says outer from hole."""
    field, meta = ti.shapefile_field(coastline_shp(), "coast.shp")
    assert meta["outlines"] == 2
    # 4,800 of 64,800 square degrees.
    assert float(field.mean()) == pytest.approx(4800 / 64800, abs=0.002)
    height, width = field.shape
    assert field[height // 2, width // 2] == 0, "the hole has to be a hole"
    assert field[height // 2, int(width * 0.40)] == 1
    assert field[10, 10] == 0


def test_a_shapefile_arrives_in_the_zip_it_was_shared_in():
    """A shapefile is a set of files, and that is how it travels."""
    payload = zipped({"coast/coast.shp": coastline_shp(),
                      "coast/coast.shx": b"\x00" * 100,
                      "coast/coast.dbf": b"\x00" * 32,
                      "coast/coast.prj": 'GEOGCS["WGS 84",DATUM["WGS_1984"]]'})
    source = read_source(payload, "coast.zip")
    assert source["kind"] == "numeric-grid"
    assert source["shapefile"]["projection"] == "WGS 84"
    assert "2 outlines" in source["units"] and "WGS 84" in source["units"]


def test_a_projected_shapefile_names_its_projection_instead_of_its_numbers():
    """Metres are not longitude, and "closed longitude/latitude rings in
    degrees" describes the format rather than the file in front of them.

    A UTM or Web Mercator shapefile is turned back into degrees now
    (tests/test_import_crs.py); the refusal is left for a projection CartoVox
    cannot undo, and for a projected file with no .prj to say what it is."""
    lambert = shapefile([_polygon_record(1, [_ring([
        (600000, 6600000), (600000, 6700000),
        (700000, 6700000), (700000, 6600000)])])],
        bbox=(600000, 6600000, 700000, 6700000))
    payload = zipped({"france.shp": lambert,
                      "france.prj": 'PROJCS["RGF93_Lambert_93",GEOGCS["GCS_RGF_1993",'
                                    'DATUM["D_RGF_1993",SPHEROID["GRS_1980",6378137.0,'
                                    '298.257222101]],PRIMEM["Greenwich",0.0],'
                                    'UNIT["Degree",0.0174532925199433]],'
                                    'PROJECTION["Lambert_Conformal_Conic"],'
                                    'PARAMETER["Central_Meridian",3.0],UNIT["Meter",1.0]]'})
    with pytest.raises(ValueError) as caught:
        ti.shapefile_field(payload, "france.zip")
    message = str(caught.value)
    assert "RGF93 Lambert 93" in message and "both standard parallels and its origin" in message
    assert "EPSG:4326" in message
    with pytest.raises(ValueError) as caught:
        ti.shapefile_field(lambert, "france.shp")
    assert "no .prj" in str(caught.value)
    assert "EPSG:4326" in str(caught.value)


def test_a_line_shapefile_is_refused_because_it_cannot_say_which_side_is_sea():
    import struct

    content = struct.pack("<i", 3) + struct.pack("<4d", -10, -10, 10, 10)
    content += struct.pack("<ii", 1, 2) + struct.pack("<i", 0)
    content += struct.pack("<4d", -10, -10, 10, 10)
    lines = shapefile([struct.pack(">ii", 1, len(content) // 2) + content],
                      shape_type=3)
    with pytest.raises(ValueError) as caught:
        ti.shapefile_field(lines, "coast.shp")
    assert "lines" in str(caught.value)
    assert "which side is sea" in str(caught.value)


def test_a_zip_without_a_shapefile_says_what_was_missing():
    with pytest.raises(ValueError) as caught:
        ti.shapefile_field(zipped({"readme.txt": "nothing here"}), "bundle.zip")
    assert ".shp" in str(caught.value)
    with pytest.raises(ValueError) as caught:
        ti.shapefile_field(zipped({"a.shp": coastline_shp(),
                                   "b.shp": coastline_shp()}), "two.zip")
    assert "2 shapefiles" in str(caught.value)


def test_rubbish_named_shp_is_refused_rather_than_parsed():
    for payload, expected in ((b"", "too short"),
                              (b"not a shapefile at all" + b"\x00" * 200,
                               "does not start like a shapefile")):
        with pytest.raises(ValueError) as caught:
            ti.shapefile_field(payload, "junk.shp")
        assert expected in str(caught.value)


def test_packed_features_override_coarse_lake_and_keep_nested_islands():
    document = azgaar_document(cells_x=20, cells_y=10)
    document['info'].update(width=200, height=100)
    # The early grid has no lake; the final map does, with a tiny island.
    document['grid']['heights'] = [50] * 200
    rings = [[(20, 10), (180, 10), (180, 90), (20, 90)],
             [(40, 30), (60, 30), (60, 50), (40, 50)],
             [(47, 37), (53, 37), (53, 43), (47, 43)]]
    vertices, features = [], []
    for i, (kind, points) in enumerate(zip(['island', 'lake', 'island'], rings)):
        ids = list(range(len(vertices), len(vertices) + len(points)))
        vertices.extend({'i': j, 'p': point} for j, point in zip(ids, points))
        features.append({'i': i + 1, 'type': kind, 'vertices': ids})
    document['pack'].update(vertices=vertices, features=features)
    field, meta = ti.azgaar_field(json.dumps(document).encode())
    assert field.shape == (100, 200)
    assert meta['water_boundaries'] == {'method': 'packed feature polygons', 'lakes': 1}
    assert field[32, 42] < 0  # the supplied lake, absent from the early grid
    assert field[40, 50] > 0  # island inside the lake
    assert field[40, 80] > 0  # land beside the lake
    assert field[0, 0] < 0


@pytest.mark.parametrize('complete_world', [False, True])
def test_azgaar_water_mask_survives_preparation_resize_and_archive(tmp_path, complete_world):
    from dataclasses import replace
    from world.config import CONFIG
    from world.import_workshop import prepare_generation
    from world.terrain_import import import_heightfield
    from world.sphere import Grid
    raw = np.full((20, 40), 20)  # low land next to deep water would be lost to interpolation
    raw[:3] = raw[-3:] = 0
    raw[:, :3] = raw[:, -3:] = 0
    raw[10, 15] = 10  # tiny supplied lake
    document = azgaar_document(cells_x=40, cells_y=20)
    document['grid']['heights'] = raw.reshape(-1).tolist()
    prepared = prepare_generation(json.dumps(document).encode(), 'tiny-lake.json',
                                  complete_world=complete_world, completion_fill='ocean',
                                  outcome='as_supplied')
    assert prepared['extension'] == '.npz'
    source = tmp_path / 'foundation.npz'
    source.write_bytes(prepared['data'])
    with np.load(source) as saved:
        expected = np.asarray(Image.fromarray(saved['authored_land']).resize(
            (160, 80), Image.Resampling.NEAREST), dtype=bool)
    cfg = replace(CONFIG, width=160, height=80, terrain_heightmap_path=str(source),
                  out_dir=str(tmp_path / 'world'))
    imported = import_heightfield(cfg, Grid(160, 80, cfg.radius_km))
    np.testing.assert_array_equal(imported.land, expected)
    np.testing.assert_array_equal(imported.authored_land, expected)
    assert np.all(imported.elevation[expected] > cfg.sea_level_m)
    assert np.all(imported.elevation[~expected] < cfg.sea_level_m)
    # The archived foundation carries the protection into subsequent rebuilds.
    with np.load(tmp_path / 'world' / imported.local_source) as archived:
        assert 'authored_land' in archived.files


def test_regional_azgaar_sheet_explains_missing_globe_surroundings():
    from world.import_workshop import prepare_generation
    document = azgaar_document()
    data = json.dumps(document).encode()
    whole = prepare_generation(data, 'regional.json')['report']['import_report']
    assert any(row['what'] == 'Regional map on a globe' for row in whole['uncertain'])
    placed = prepare_generation(data, 'regional.json', complete_world=True)['report']['import_report']
    assert not any(row['what'] == 'Regional map on a globe' for row in placed['uncertain'])
