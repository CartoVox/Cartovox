"""A colour the author names Water moves the coastline.

A tester's world map painted its coastal sea dark teal and its open ocean
near black. The coastline reader took the teal for sea and left the black
as land: a continent in the middle of the ocean. Naming the black Water in
"What the colours mean" changed its label and nothing else, because the
legend only reached the class reading, never the land mask. Now the
author's water reaches the coastline in the preview and in the build;
named water the land encloses stays a lake; and the legend follows a
colour, not a cluster number, because the clusters renumber once the
coastline moves.
"""

import io

import cv2
import numpy as np
from PIL import Image

from world import import_workshop as iw
from world import map_reading as mr

WATER = mr.CLASS_IDS.index("water")


def _png(rgb: np.ndarray) -> bytes:
    stream = io.BytesIO()
    Image.fromarray(rgb).save(stream, format="PNG")
    return stream.getvalue()


def _ocean_map(lake: bool = False, dark_forest: bool = False):
    """Four green and tan landmasses in a sea that is teal along the coasts
    and fades to near black in the open ocean, as the tester's map did."""
    height, width = 256, 512
    rng = np.random.default_rng(3)
    yy, xx = np.mgrid[0:height, 0:width]
    land = np.zeros((height, width), dtype=bool)
    for cx, cy, rx, ry in ((90, 80, 60, 40), (400, 90, 80, 50),
                           (120, 190, 70, 35), (390, 200, 60, 30)):
        land |= ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 < 1
    distance = cv2.distanceTransform((~land).astype(np.uint8), cv2.DIST_L2, 5)
    fade = np.clip((distance - 4) / 30.0, 0, 1)[..., None]
    teal = np.array([20, 74, 86]) / 255.0
    black = np.array([4, 7, 12]) / 255.0
    rgb = teal * (1 - fade) + black * fade
    green = np.array([96, 128, 60]) / 255.0
    tan = np.array([170, 140, 80]) / 255.0
    mix = (np.sin(xx / 9.0) + np.cos(yy / 7.0) > 0)[..., None]
    rgb = np.where(land[..., None], np.where(mix, green, tan), rgb)
    lake_mask = None
    if lake:
        # A black lake well inside the largest landmass.
        lake_mask = ((xx - 400) / 22.0) ** 2 + ((yy - 90) / 14.0) ** 2 < 1
        rgb = np.where(lake_mask[..., None], black, rgb)
    if dark_forest:
        # A very dark forest island standing straight in the black ocean.
        island = ((xx - 250) / 26.0) ** 2 + ((yy - 140) / 18.0) ** 2 < 1
        rgb = np.where(island[..., None], np.array([27, 46, 20]) / 255.0, rgb)
        lake_mask = island
    rgb = np.clip(rgb + rng.normal(0, 0.01, rgb.shape), 0, 1)
    return (rgb * 255).astype(np.uint8), land, (distance > 30) & ~land, lake_mask


def _near_black(reading):
    """The reading's near-black land colour the author would click."""
    rows = [row for row in reading["clusters"]
            if row["land_share"] > 0.5 and max(row["colour"]) < 24]
    assert rows, "the near-black ocean should read as land without a legend"
    return max(rows, key=lambda row: row["share"])


def _built_land(data: bytes, legend) -> np.ndarray:
    prepared = iw.prepare_generation(data, "ocean.png", kind="colour-map", legend=legend)
    pixels = np.asarray(Image.open(io.BytesIO(prepared["data"])).convert("RGB"))
    return pixels[..., 0] > 128, prepared


def test_the_near_black_ocean_is_land_until_the_author_names_it_water():
    rgb, truth, open_ocean, _lake = _ocean_map()
    data = _png(rgb)
    first = iw.inspect(data, "ocean.png", kind="colour-map")
    # Today's reading, unchanged: the black ocean is land.
    assert first["_land"][iw._resize(open_ocean.astype(float), *first["_land"].shape[::-1]) >= 0.5].mean() > 0.75
    black = _near_black(first["reading"])
    legend = [{"cluster": black["cluster"], "class": "water", "hex": black["hex"]}]

    named = iw.inspect(data, "ocean.png", kind="colour-map", legend=legend)
    preview_ocean = iw._resize(open_ocean.astype(float), *named["_land"].shape[::-1]) >= 0.5
    assert named["_land"][preview_ocean].mean() < 0.01
    assert named["after"]["landmasses"] == 4
    assert named["interpretation"]["author_water"]["cells"] > 0
    # The build gets the same coastline: no land in the open ocean, and the
    # painted land all kept.
    built, prepared = _built_land(data, legend)
    assert built.shape == truth.shape
    assert built[open_ocean].mean() < 0.01
    assert built[truth].mean() > 0.97
    assert abs(float(built.mean()) - float(truth.mean())) < 0.01
    classes = np.asarray(prepared["class_index"])
    assert (classes[open_ocean] == WATER).all()


def test_named_water_the_land_encloses_stays_a_lake():
    rgb, truth, open_ocean, lake = _ocean_map(lake=True)
    data = _png(rgb)
    black = _near_black(iw.inspect(data, "lake.png", kind="colour-map")["reading"])
    legend = [{"cluster": black["cluster"], "class": "water", "hex": black["hex"]}]
    before, _ = _built_land(data, [])
    built, prepared = _built_land(data, legend)
    inner = cv2.erode(lake.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    # The lake's coastline is the reader's, as it was before the author
    # named its colour (mostly land, with the specks the reader took for
    # water); it is water in the class raster, which the build lays as a
    # lake. The open ocean in the same colour is sea.
    assert np.array_equal(built[lake], before[lake]) and before[inner].mean() > 0.5
    assert built[open_ocean].mean() < 0.01
    classes = np.asarray(prepared["class_index"])
    assert (classes[inner] == WATER).mean() > 0.9


def test_dark_land_in_the_named_ocean_stays_land():
    rgb, _truth, open_ocean, island = _ocean_map(dark_forest=True)
    data = _png(rgb)
    black = _near_black(iw.inspect(data, "dark.png", kind="colour-map")["reading"])
    built, _ = _built_land(data, [{"cluster": black["cluster"], "class": "water",
                                   "hex": black["hex"]}])
    inner = cv2.erode(island.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    assert built[inner].all()
    assert built[open_ocean & ~cv2.dilate(island.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)].mean() < 0.01


def test_the_legend_follows_the_colour_when_the_clusters_renumber():
    rgb, _truth, _ocean, _lake = _ocean_map()
    data = _png(rgb)
    first = iw.inspect(data, "ocean.png", kind="colour-map")
    black = _near_black(first["reading"])
    legend = [{"cluster": black["cluster"], "class": "water", "hex": black["hex"]}]
    named = iw.inspect(data, "ocean.png", kind="colour-map", legend=legend)
    # The land was clustered again: the number now belongs to another
    # colour, and that colour is not called water.
    again = {row["cluster"]: row for row in named["reading"]["clusters"]}
    moved = again.get(black["cluster"])
    assert moved is not None and moved["hex"] != black["hex"]
    assert moved["class"] != "water" and not moved["from_legend"]
    assert not any(row["from_legend"] for row in named["reading"]["clusters"]
                   if row["class"] != "water")


def test_rows_match_by_colour_and_old_rows_by_number():
    centres = np.array([[0.1, 0.4, 0.2], [0.8, 0.7, 0.4], [0.02, 0.03, 0.05], [0.2, 0.3, 0.6]])
    # The colour wins over a stale number; a near colour still matches.
    assert mr.match_legend([{"cluster": 0, "class": "water", "hex": "#05080d"}], centres, 3) \
        == {2: "water"}
    assert mr.match_legend([{"cluster": 1, "class": "forest", "hex": "#cbb266"}], centres, 3) \
        == {1: "forest"}
    # Nothing near enough: the row names nothing on this palette.
    assert mr.match_legend([{"cluster": 1, "class": "forest", "hex": "#ff00ff"}], centres, 3) == {}
    # A recipe saved with numbers only means what it meant.
    assert mr.match_legend([{"cluster": 1, "class": "forest"}], centres, 3) == {1: "forest"}
    # The sea's row names the sea, whatever its colour has become.
    assert mr.match_legend([{"cluster": 9, "class": "water", "hex": "#123456", "sea": True}],
                           centres, 3) == {3: "water"}


def test_an_old_number_only_legend_moves_the_coastline_as_the_colour_does():
    rgb, _truth, open_ocean, _lake = _ocean_map()
    data = _png(rgb)
    black = _near_black(iw.inspect(data, "ocean.png", kind="colour-map")["reading"])
    by_colour, _ = _built_land(data, [{"cluster": black["cluster"], "class": "water",
                                       "hex": black["hex"]}])
    by_number, prepared = _built_land(data, [{"cluster": black["cluster"], "class": "water"}])
    assert np.array_equal(by_colour, by_number)
    assert by_number[open_ocean].mean() < 0.01
    # And the number became the colour it named, for the reading that follows.
    rows = prepared["report"]["reading"]["clusters"]
    assert not any(row["from_legend"] and row["class"] == "water" and row["land_share"] > 0.5
                   and max(row["colour"]) > 60 for row in rows)


def test_naming_the_sea_a_land_class_leaves_the_coastline_alone():
    rgb, _truth, _ocean, _lake = _ocean_map()
    data = _png(rgb)
    first = iw.inspect(data, "ocean.png", kind="colour-map")
    sea = next(row for row in first["reading"]["clusters"] if row.get("sea"))
    named = iw.inspect(data, "ocean.png", kind="colour-map", legend=[
        {"cluster": sea["cluster"], "class": "forest", "hex": sea["hex"], "sea": True}])
    assert np.array_equal(first["_land"], named["_land"])


def test_without_a_legend_the_coastline_is_the_reader_s():
    rgb, _truth, _ocean, _lake = _ocean_map()
    cleaned = {"rgb": rgb.astype(float) / 255.0}
    land = np.zeros(rgb.shape[:2], dtype=bool)
    land[40:200, 60:300] = True
    for legend in (None, []):
        out, rows, report = iw.author_coastline(cleaned, land, "colour-map", legend)
        assert out is land or np.array_equal(out, land)
        assert report is None and rows == []
