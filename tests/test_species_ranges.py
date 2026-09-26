"""Species & varieties: one map per crop, herd animal, wild animal and plant.

Delta V1 tester: "agriculture / livestock maps for say cows, coffee, teas,
other varieties of flora and fauna ... a separate map for each variety -
maybe even have a key toggle to just turn on for the downloaded image"."""
from __future__ import annotations

import io
import os

import numpy as np
import pytest
from PIL import Image

from world import species_ranges as sr
from world.biomes import BIOME_INDEX
from world.dynamic_maps import dynamic_map_spec, render_dynamic_map
from world.map_key import append_key, describe

H, W = 36, 72


def _fields():
    rows, cols = np.indices((H, W))
    lat = 90.0 - (rows + 0.5) * 180.0 / H
    land = (cols >= 8) & (cols < 64)
    # Warm and wet at the equator, cold at the poles; dry in the east.
    temp = 30.0 - np.abs(lat) * 0.55
    precip = np.where(cols > 40, 150.0, 1800.0)
    elevation = np.where(land, 200.0, -2000.0)
    # A high, steep range in the western tropics.
    ridge = land & (cols >= 12) & (cols < 20) & (np.abs(lat) < 25)
    elevation = np.where(ridge, 400.0 + (cols - 12) * 350.0, elevation)
    river = np.zeros((H, W), dtype=bool)
    river[:, 50] = land[:, 50]
    drainage = np.where(river, 200_000.0, 100.0)
    return {
        "elevation": elevation.astype(np.float32), "land": land,
        "temp_annual": np.where(ridge, temp - (elevation - 200) * 0.0065, temp).astype(np.float32),
        "temp_warmest": (temp + 6).astype(np.float32),
        "temp_coldest": (temp - 6).astype(np.float32),
        "precip_annual": precip.astype(np.float32),
        "canopy": np.where(precip > 1000, 0.7, 0.1).astype(np.float32),
        "soil_fertility": np.full((H, W), 0.7, np.float32),
        "soil_drainage": np.full((H, W), 0.6, np.float32),
        "is_river": river, "lake": np.zeros((H, W), bool),
        "drainage_km2": drainage.astype(np.float32),
        "biome_id": np.where(land, BIOME_INDEX["temperate_forest"], BIOME_INDEX["ocean"]).astype(np.int16),
    }


def test_every_species_is_whole_and_grouped():
    assert len(sr.SPECIES) >= 36
    assert {row["group"] for row in sr.SPECIES} == {key for key, _ in sr.GROUPS}
    for wanted in ("coffee", "tea", "cattle", "reindeer", "oak", "crocodile"):
        assert wanted in sr.SPECIES_BY_ID
    for row in sr.SPECIES:
        assert row["note"] and row["name"]
    with pytest.raises(ValueError):
        sr.species("dragon")


def test_envelopes_follow_climate_water_coast_and_ground():
    habitat = sr.Habitat(_fields())
    fit = {key: habitat.suitability(sr.SPECIES_BY_ID[key]) for key in
           ("coffee", "reindeer", "date_palm", "mangrove", "ibex", "cattle")}
    land = habitat.land
    rows = np.indices((H, W))[0]
    lat = 90.0 - (rows + 0.5) * 180.0 / H
    for value in fit.values():
        assert value.min() >= 0 and value.max() <= 1
        assert not value[~land].any(), "nothing lives at sea"
    # Coffee: frost-free tropical highland, not the cold high latitudes.
    assert fit["coffee"][np.abs(lat) > 50].max() == 0
    assert fit["coffee"][(np.abs(lat) < 25)].max() > 0.5
    # Reindeer the other way round.
    assert fit["reindeer"][np.abs(lat) < 30].max() == 0
    assert fit["reindeer"][np.abs(lat) > 60].max() > 0.5
    # The date palm needs its river in the dry east.
    dry = land & (np.indices((H, W))[1] > 40) & (np.abs(lat) < 25)
    beside = dry & (np.abs(np.indices((H, W))[1] - 50) <= 1)
    far = dry & (np.abs(np.indices((H, W))[1] - 50) >= 5)
    assert fit["date_palm"][beside].max() > 0.5 and fit["date_palm"][far].max() == 0
    # Mangroves only on the shore; ibex only on the steep range.
    inland = land & (np.indices((H, W))[1] > 20) & (np.indices((H, W))[1] < 55)
    assert fit["mangrove"][inland].max() == 0
    assert fit["ibex"][land & (np.indices((H, W))[1] > 30)].max() == 0
    assert fit["cattle"].max() > 0.5


def test_the_map_has_a_grouped_species_picker_and_draws_each(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    np.savez_compressed(world / "world_data.npz", **_fields())
    spec = dynamic_map_spec(str(world), "species_ranges")
    parameter = spec["parameters"][0]
    assert spec["mode"] == "variants" and parameter["key"] == "species"
    assert len(parameter["options"]) == len(sr.SPECIES)
    coffee = next(row for row in parameter["options"] if row["key"] == "coffee")
    assert coffee["group"] == "Crops" and coffee["note"]
    assert [metric["label"] for metric in coffee["metrics"]] == ["Thrives on", "Can live on"]
    pictures = {key: render_dynamic_map(str(world), "species_ranges", species=key)
                for key in ("coffee", "reindeer")}
    assert pictures["coffee"] != pictures["reindeer"]
    with pytest.raises(ValueError):
        render_dynamic_map(str(world), "species_ranges", species="dragon")


def test_a_downloaded_map_can_carry_its_key(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    np.savez_compressed(world / "world_data.npz", **_fields())
    spec = dynamic_map_spec(str(world), "species_ranges")
    body = render_dynamic_map(str(world), "species_ranges", species="tea")
    key = describe(spec, "Species & varieties", parameters={"species": "tea"})
    assert key["choices"] == ["Species: Tea"] and "rain" in key["note"]
    assert key["scale"]["gradient"]
    plain = Image.open(io.BytesIO(body))
    keyed = Image.open(io.BytesIO(append_key(body, key)))
    assert keyed.width == plain.width and keyed.height > plain.height
    # The map itself is untouched above the band.
    assert np.array_equal(np.asarray(keyed.convert("RGB"))[:plain.height],
                          np.asarray(plain.convert("RGB")))
    classes = describe({"mode": "categories", "categories": [
        {"key": "a", "label": "Forest", "color": "#226633"},
        {"key": "b", "label": "Desert", "color": "#ddbb77", "default": False}]}, "Biomes")
    assert classes["swatches"] == [("Forest", "#226633")]


def test_the_route_adds_the_key_only_when_asked(tmp_path):
    from studio_routes.world_read import get_dynamic_map
    world = tmp_path / "world"
    world.mkdir()
    np.savez_compressed(world / "world_data.npz", **_fields())
    query = {"view": ["species_ranges"], "species": ["coffee"]}
    plain = get_dynamic_map("w", str(world), query, {})
    keyed = get_dynamic_map("w", str(world), {**query, "key": ["1"]}, {})
    assert Image.open(io.BytesIO(keyed.body)).height > Image.open(io.BytesIO(plain.body)).height


def test_projected_exports_draw_the_chosen_species(tmp_path):
    """The Export menu's Mercator, Equal Earth, Mollweide, Robinson and
    two-hemisphere PNGs draw a species map with the species chosen."""
    import hashlib
    from studio_routes.world_exports import get_projection
    world = tmp_path / "world"
    world.mkdir()
    np.savez_compressed(world / "world_data.npz", **_fields())
    root = os.path.realpath(world)
    made = {}
    for key in ("coffee", "reindeer"):
        response = get_projection("w", root, {"projection": ["robinson"], "source": ["species_ranges"],
                                              "species": [key], "variant": ["suitability"]}, {})
        assert key in response.download_name and response.download_name.endswith("_robinson.png")
        made[key] = hashlib.sha1(open(response.path, "rb").read()).hexdigest()
    assert made["coffee"] != made["reindeer"]
    mercator = get_projection("w", root, {"source": ["species_ranges"], "species": ["tea"]},
                              {"kind": "mercator"})
    assert mercator.download_name == "w_species_ranges_tea_mercator.png"
    refused = get_projection("w", root, {"projection": ["robinson"], "source": ["species_ranges"],
                                         "species": ["dragon"]}, {})
    assert refused.status == 400 and "species must be one of" in refused.body["error"]
