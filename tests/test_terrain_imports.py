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
