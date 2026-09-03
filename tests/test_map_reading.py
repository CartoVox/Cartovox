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
