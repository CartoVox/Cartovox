"""A river is held the same whichever way it was brought: drawn on the
canvas, in a GeoJSON, Azgaar or Merak file, or read off a picture. One limit
(world/drawn_rivers.MAX_RIVERS), one count on the review, one river line in
the world's edits each."""

from __future__ import annotations

import base64
import json

import numpy as np
import pytest

from studio_routes.jobs import _terrain_upload
from world import author_drainage, map_rivers, recipe_rivers, river_guide
from world import drawn_rivers as dr
from world import import_workshop as iw
from world.terrain_import import METRES_KIND

from test_azgaar_geometry import fmg_document
from test_merak_import import map_bytes

MANY = 700


def _lines(count: int, west=-60.0, east=60.0, south=-30.0, north=30.0):
    """Short rivers on a lattice, none on another."""
    across = int(np.ceil(np.sqrt(count * 2)))
    for index in range(count):
        row, column = divmod(index, across)
        lon = west + (column + .2) * (east - west) / across
        lat = south + (row + .3) * (north - south) / (count // across + 1)
        yield [[round(lon, 4), round(lat, 4)], [round(lon + .9, 4), round(lat + .7, 4)]]


def geojson() -> bytes:
    land = {"type": "Feature", "properties": {"kind": "land"}, "geometry": {
        "type": "Polygon", "coordinates": [[[-70, -40], [70, -40], [70, 40], [-70, 40], [-70, -40]]]}}
    rivers = [{"type": "Feature", "properties": {"waterway": "river"},
               "geometry": {"type": "LineString", "coordinates": line}} for line in _lines(MANY)]
    return json.dumps({"type": "FeatureCollection", "features": [land] + rivers}).encode()


def azgaar() -> bytes:
    document = fmg_document()
    document["pack"]["rivers"] = [
        {"i": index, "name": f"Reach {index}", "length": 40,
         "points": [[60 + 280 * (lon + 60) / 120, 40 + 160 * (lat + 30) / 60] for lon, lat in line]}
        for index, line in enumerate(_lines(MANY), 1)]
    return json.dumps(document).encode()


def merak() -> bytes:
    value = json.loads(map_bytes())
    value["doc"]["riverPaths"] = [{"branches": [{"pts": line} for line in _lines(MANY)]}]
    value["doc"].pop("waterways", None)
    return json.dumps(value).encode()


FILES = {"geojson": ("many.geojson", geojson), "azgaar": ("many.json", azgaar),
         "merak": ("many.warmap", merak)}


def test_there_is_one_limit():
    assert map_rivers.MAX_RIVERS == river_guide.MAX_RIVERS == dr.MAX_RIVERS >= 5000


@pytest.mark.parametrize("source", sorted(FILES))
def test_a_map_file_brings_every_river_and_the_review_counts_them(source, tmp_path):
    name, make = FILES[source]
    data = make()
    review = iw.inspect(data, name)
    assert review["geojson_geometry"]["carried"]["rivers"] == MANY
    assert not review["geojson_geometry"]["skipped"].get("rivers")
    fit = review["river_fit"]
    assert [row["detail"] for row in fit] == ["sketch", "quick", "full"]
    assert all(row["rivers"] == MANY for row in fit)
    assert 0 < fit[0]["rivers_apart"] <= fit[1]["rivers_apart"] <= fit[2]["rivers_apart"] <= MANY
    prepared = _terrain_upload({
        "name": name, "data_url": "data:application/json;base64," + base64.b64encode(data).decode(),
        "interpretation": {"confirmed": True}}, str(tmp_path))
    report = prepared["preparation"]["report"]
    assert report["drawn_canvas"]["river_count"] == MANY
    edits = recipe_rivers.river_operations(report)
    assert len(edits) == MANY and {row["origin"] for row in edits} == {source}
    assert len(river_guide.author_lines(edits)) == MANY


def _mask() -> bytes:
    import io
    from PIL import Image
    land = np.zeros((256, 512, 3), np.uint8)
    land[60:200, 120:400] = 255
    stream = io.BytesIO()
    Image.fromarray(land).save(stream, "PNG")
    return stream.getvalue()


def test_a_canvas_drawing_keeps_every_river_and_counts_them(tmp_path):
    rivers = [{"points": line} for line in _lines(MANY)]
    review = iw.inspect(_mask(), "drawn-world.png", drawn=True, drawn_rivers=rivers, complete_world=False)
    assert [row["rivers"] for row in review["river_fit"]] == [MANY] * 3
    assert iw.inspect(_mask(), "drawn-world.png", drawn=True, complete_world=False)["river_fit"] is None
    prepared = _terrain_upload({
        "name": "drawn-world.png", "data_url": "data:image/png;base64," + base64.b64encode(_mask()).decode(),
        "interpretation": {"confirmed": True, "kind": "land-water"},
        "drawn": {"width": 512, "height": 256, "rivers": rivers, "rivers_mode": "author"}}, str(tmp_path))
    assert len(recipe_rivers.river_operations(prepared["preparation"]["report"])) == MANY


def test_the_counts_are_the_river_guides_own():
    rivers = [{"points": line} for line in _lines(40)]
    assert iw._river_fit([], rivers, None, {}) == author_drainage.grid_fit({"rivers": rivers})


def test_heights_in_metres_win_over_a_drawn_river():
    """An Azgaar, Merak, DEM or number-grid import holds the author's heights
    as a heightmap picture does: nothing beside a river is carved."""
    assert river_guide.author_heights({"mapping": {"kind": METRES_KIND}})
    assert river_guide.author_heights({"mapping": {"applied_image_mode": "heightfield"}})
    assert not river_guide.author_heights({"mapping": {"applied_image_mode": "land-water"}})
    assert not river_guide.author_heights(None)


def test_a_region_leaves_rivers_the_author_left_to_cartovox(tmp_path):
    from world import region_drawing
    upload = {"name": "drawn-world.png",
              "data_url": "data:image/png;base64," + base64.b64encode(_mask()).decode(),
              "interpretation": {"confirmed": True, "kind": "land-water"},
              "drawn": {"width": 512, "height": 256, "rivers": [{"points": line} for line in _lines(12)]}}
    for mode, held in (("author", 12), ("generated", 0)):
        upload["drawn"]["rivers_mode"] = mode
        sheet = region_drawing.from_terrain(_terrain_upload(upload, str(tmp_path)))
        assert len(sheet["rivers"]) == held
