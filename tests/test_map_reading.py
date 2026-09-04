"""The map's meaning is read from its colours, and the author can correct it.

A colour import used to keep the coastline alone, so a painted forest was
simulated as whatever the climate model decided. These tests hold the reading
that fixes that: palette clusters get classes with reasons, an author legend
outranks every rule, the overlay and the intent fields follow the classes,
and a file that carries no classes says so instead of inventing them.
"""
from __future__ import annotations

import io
import json

import numpy as np
from PIL import Image, ImageDraw

from world import import_workshop as iw
from world import map_reading as mr


def _png(array) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(array).astype(np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()


def biome_map(height=160, width=320):
    """Sea around a continent painted in the usual natural-map colours."""
    image = Image.new("RGB", (width, height), (52, 104, 176))
    draw = ImageDraw.Draw(image)
    draw.ellipse([30, 20, 290, 140], fill=(150, 186, 88))        # grassland
    draw.rectangle([50, 50, 120, 120], fill=(44, 110, 60))        # forest
    draw.rectangle([190, 60, 270, 120], fill=(224, 190, 112))     # desert
    draw.rectangle([130, 90, 180, 130], fill=(118, 96, 80))       # mountains
    draw.rectangle([110, 32, 210, 44], fill=(238, 244, 250))      # ice cap, on land
    return np.asarray(image)


def test_natural_map_colours_get_the_expected_classes():
    rgb = biome_map().astype(float) / 255.0
    land, _ = iw._colour_map_land(rgb)
    reading = mr.read_classes(rgb, land)
    classes = reading["classes"]
    assert reading["readable"] is True
    for expected in ("forest", "desert", "grassland", "mountains", "ice"):
        assert expected in classes, (expected, classes)
    assert classes["water"] > 0.3
    # Forest is the dark green block, not the sea and not the grassland.
    forest_rows = [row for row in reading["clusters"] if row["class"] == "forest"]
    assert forest_rows and all(row["land_share"] > 0.9 for row in forest_rows)
    assert all(0 < row["confidence"] <= 1 for row in reading["clusters"])
    assert all(row["reason"] for row in reading["clusters"])


def test_the_author_legend_outranks_the_rules():
    rgb = biome_map().astype(float) / 255.0
    land, _ = iw._colour_map_land(rgb)
    first = mr.read_classes(rgb, land)
    desert = next(row for row in first["clusters"] if row["class"] == "desert")
    corrected = mr.read_classes(
        rgb, land, legend=[{"cluster": desert["cluster"], "class": "wetland"}])
    row = next(r for r in corrected["clusters"] if r["cluster"] == desert["cluster"])
    assert row["class"] == "wetland"
    assert row["from_legend"] is True and row["confidence"] == 1.0
    assert "wetland" in corrected["classes"]
    assert corrected["legend"] == [{"cluster": desert["cluster"], "class": "wetland"}]
    # Garbage in the legend is ignored rather than crashing the reading.
    same = mr.read_classes(rgb, land, legend=[{"cluster": "x"}, {"cluster": 3, "class": "lava"}, None])
    assert same["legend"] == []


def test_the_sea_wins_over_a_land_class_painted_in_the_sea():
    rgb = biome_map().astype(float) / 255.0
    land, _ = iw._colour_map_land(rgb)
    reading = mr.read_classes(rgb, land)
    water_index = mr.CLASS_IDS.index("water")
    assert np.all(reading["class_index"][~land] == water_index)


def test_intent_fields_follow_the_classes_and_stay_silent_elsewhere():
    rgb = biome_map().astype(float) / 255.0
    land, _ = iw._colour_map_land(rgb)
    reading = mr.read_classes(rgb, land)
    fields = mr.intent_fields(reading["class_index"], land)
    forest = reading["class_index"] == mr.CLASS_IDS.index("forest")
    desert = reading["class_index"] == mr.CLASS_IDS.index("desert")
    assert np.nanmean(fields["moisture"][forest]) > 0.75
    assert np.nanmean(fields["moisture"][desert]) < 0.2
    assert np.isnan(fields["moisture"][~land]).all()
    assert fields["ridge"][reading["class_index"] == mr.CLASS_IDS.index("mountains")].all()
    assert not fields["ridge"][desert].any()


def test_the_overlay_is_a_png_and_leaves_water_and_plain_land_clear():
    rgb = biome_map().astype(float) / 255.0
    land, _ = iw._colour_map_land(rgb)
    reading = mr.read_classes(rgb, land)
    url = mr.overlay_png_data_url(reading["class_index"])
    assert url.startswith("data:image/png;base64,")
    import base64
    image = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    alpha = np.asarray(image.convert("RGBA"))[..., 3]
    assert alpha[~land].max() == 0
    assert alpha[reading["class_index"] == mr.CLASS_IDS.index("forest")].min() > 0


def test_inspect_reports_the_reading_and_it_serialises():
    result = iw.inspect(_png(biome_map()), "biomes.png", kind="colour-map")
    reading = result["reading"]
    assert reading["readable"] is True
    assert reading["overlay_data_url"].startswith("data:image/png")
    assert "forest" in reading["summary"] or "desert" in reading["summary"]
    json.dumps(iw.json_safe(result))
    corrected = iw.inspect(
        _png(biome_map()), "biomes.png", kind="colour-map",
        legend=[{"cluster": reading["clusters"][0]["cluster"], "class": "tundra"}])
    assert corrected["reading"]["clusters"][0]["from_legend"] is True


def test_a_heightfield_carries_no_classes_and_says_so():
    grey = np.repeat(np.linspace(0, 255, 240)[None, :], 120, axis=0)
    result = iw.inspect(_png(grey), "height.png")
    assert result["reading"]["readable"] is False
    assert result["reading"]["clusters"] == []
    assert "coastline" in result["reading"]["reason"]


def test_prepare_generation_carries_the_reading_and_the_class_raster():
    prepared = iw.prepare_generation(
        _png(biome_map()), "biomes.png", kind="colour-map",
        legend=[])
    reading = prepared["report"]["reading"]
    assert reading["readable"] is True
    assert "overlay_data_url" not in reading
    assert prepared["class_index"] is not None
    assert prepared["class_index"].shape == tuple(prepared["report"]["working_shape"])
    json.dumps(prepared["report"])


def test_describe_names_the_biggest_classes_first():
    text = mr.describe({"classes": {"water": 0.5, "forest": 0.3, "desert": 0.1}})
    assert text.startswith("Read from the colours: forest 30%")
    assert "desert" in text
    assert "coastline" in mr.describe({"classes": {"water": 1.0}})


def test_the_land_gets_the_whole_palette_and_the_sea_is_one_cluster():
    rgb = biome_map().astype(float) / 255.0
    # A textured sea: a dozen shades of blue that used to eat the palette.
    rng = np.random.default_rng(3)
    sea = rgb[..., 2] > rgb[..., 0] + 0.3
    rgb[sea] += rng.normal(0, 0.03, (int(sea.sum()), 3))
    rgb = np.clip(rgb, 0, 1)
    land, _ = iw._colour_map_land(rgb)
    reading = mr.read_classes(rgb, land)
    sea_rows = [row for row in reading["clusters"] if row["land_share"] < 0.4]
    assert len(sea_rows) == 1 and sea_rows[0]["class"] == "water"
    assert sea_rows[0]["reason"] == "lies in the detected sea"
    labels, centres = mr.quantise(rgb, 8, mask=land)
    assert np.all(labels[~land] == -1) and np.all(labels[land] >= 0)
    assert centres.shape[1] == 3 and centres.shape[0] <= 8
    for expected in ("forest", "desert", "grassland", "mountains", "ice"):
        assert expected in reading["classes"], expected


def test_a_flat_map_has_no_texture_so_colour_alone_decides():
    rgb = biome_map().astype(float) / 255.0
    land, _ = iw._colour_map_land(rgb)
    reading = mr.read_classes(rgb, land)
    assert all(row["texture"] == 1.0 for row in reading["clusters"])
    assert mr.guess_class((0.93, 0.95, 0.97), texture=1.0)[0] == "ice"
    assert mr.guess_class((0.93, 0.95, 0.97), texture=3.0)[0] == "mountains"
    assert mr.guess_class((0.85, 0.72, 0.45), texture=1.0)[0] == "desert"
    assert mr.guess_class((0.85, 0.72, 0.45), texture=3.0)[0] == "mountains"


def test_illustrated_conventions_read_canopies_blossom_lakes_and_highland():
    # The stamped-tree olive of an illustrated forest, once "dark brown or grey".
    assert mr.guess_class((105 / 255, 87 / 255, 43 / 255))[0] == "forest"
    assert mr.guess_class((125 / 255, 124 / 255, 91 / 255))[0] == "forest"
    # True pink is blossom; peach is not.
    assert mr.guess_class((0.95, 0.68, 0.76))[0] == "forest"
    assert mr.guess_class((0.90, 0.74, 0.65))[0] != "forest"
    # Blue inside the land is a lake; the sea's own colour inside the land too.
    assert mr.guess_class((0.25, 0.45, 0.75))[0] == "water"
    assert mr.guess_class((0.34, 0.47, 0.50), sea_colour=(0.33, 0.46, 0.49))[0] == "water"
    # Warm brown is highland; tan stays desert; yellow-green with no red is grass.
    assert mr.guess_class((163 / 255, 116 / 255, 71 / 255))[0] == "mountains"
    assert mr.guess_class((222 / 255, 186 / 255, 110 / 255))[0] == "desert"
    assert mr.guess_class((184 / 255, 182 / 255, 119 / 255))[0] == "grassland"
    # Pale cream is parchment, not desert and not ice.
    assert mr.guess_class((0.95, 0.91, 0.80))[0] == "unknown"
    assert mr.guess_class((0.95, 0.91, 0.80), texture=2.0)[0] == "mountains"


def test_stamped_symbols_vote_into_the_region_the_author_painted():
    forest, grass = mr.CLASS_IDS.index("forest"), mr.CLASS_IDS.index("grassland")
    classes = np.full((60, 120), grass, dtype=np.int8)
    land = np.ones(classes.shape, dtype=bool)
    land[:, :5] = False
    rng = np.random.default_rng(1)
    block = classes[10:50, 20:100]
    block[rng.random(block.shape) < 0.7] = forest        # a forest drawn as stamps
    coherent = mr.coherent_classes(classes, land, radius=3)
    assert np.mean(coherent[15:45, 30:90] == forest) > 0.97
    assert np.all(coherent[:8, 10:] == grass)
    assert np.all(coherent[~land] == classes[~land])
    # The reading applies the vote by default and can be asked not to.
    rgb = biome_map().astype(float) / 255.0
    land2, _ = iw._colour_map_land(rgb)
    raw = mr.read_classes(rgb, land2, coherence=False)
    voted = mr.read_classes(rgb, land2)
    assert raw["class_index"].shape == voted["class_index"].shape
