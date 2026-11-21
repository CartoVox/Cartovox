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
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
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
    low_flow = np.where(river, 400.0, 0.0)  # m3/s in the driest season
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
        "discharge_min_m3s": low_flow.astype(np.float32),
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
    assert len(parameter["options"]) == len(sr.MAP_SPECIES)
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
    assert keyed.width == max(360, plain.width) and keyed.height > plain.height
    # Readable paper may widen a tiny raster; all geographic pixels stay exact.
    assert np.array_equal(np.asarray(keyed.convert("RGB"))[:plain.height, :plain.width],
                          np.asarray(plain.convert("RGB")))
    classes = describe({"mode": "categories", "categories": [
        {"key": "a", "label": "Forest", "color": "#226633"},
        {"key": "b", "label": "Desert", "color": "#ddbb77", "default": False}]}, "Biomes")
    assert classes["swatches"] == [("Forest", "#226633")]


def test_the_route_adds_the_key_only_when_asked(tmp_path):
    from studio_routes.world_map_reads import get_dynamic_map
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
    # Named for the world (world_ids.export_stem): nameless, so its folder.
    assert mercator.download_name == f"{os.path.basename(root)}_species_ranges_tea_mercator.png"
    refused = get_projection("w", root, {"projection": ["robinson"], "source": ["species_ranges"],
                                         "species": ["dragon"]}, {})
    assert refused.status == 400 and "species must be one of" in refused.body["error"]


def test_projected_author_range_export_reads_the_current_ecosystem_mode(tmp_path):
    from pathlib import Path
    from studio_routes.world_exports import get_projection
    from world.manifest import atomic_write_json

    np.savez_compressed(tmp_path / "world_data.npz", **_fields())
    config = tmp_path / "world_config.json"
    rows = [{"id": "author_well_moss", "name": "Well moss", "kind": "parasite", "domain": "land",
             "envelope": {}, "links": [{"relation": "host", "target": "oak"}]}]
    query = {"projection": ["robinson"], "source": ["species_ranges"], "species": ["author_well_moss"]}
    outputs = []
    for mode in ("balanced", "realistic"):
        atomic_write_json(config, {"custom_species": rows, "ecosystem_mode": mode})
        result = get_projection("w", str(tmp_path), query, {})
        assert "author-well-moss" in result.download_name
        outputs.append(Path(result.path).read_bytes())
    assert outputs[0] != outputs[1]


# ---------------------------------------------------------------------------
# Delta V3: spices, fibres, drinks, bees and silkworms, and the sea.
# Testers: "spices like cinnamon, saffron ... cotton, wool, and other traded
# goods like lumber, shells, textiles" and "wines and beers". The goods of a
# world's markets are traced to these ids, so they are pinned here.

NEW_IDS = (
    "barley", "hops", "apple", "rye", "sorghum", "millet", "flax", "hemp",
    "tobacco", "indigo", "saffron", "cinnamon", "black_pepper", "clove",
    "nutmeg", "vanilla", "cardamom", "mulberry", "honeybee", "silkworm",
    "chicken", "duck", "donkey", "alpaca",
    "pearl_oyster", "cod", "whale", "murex", "coral",
)

_LAND_KEYS = {"temp_annual", "temp_warmest", "temp_coldest", "precip", "elevation",
              "canopy", "slope_max", "slope_min", "fertility", "drainage", "water",
              "coast", "requires"}
_SEA_KEYS = {"depth", "sst", "sst_coldest", "productivity", "ice_max"}
_COMMON = {"id", "name", "group", "note", "uses"}
_RANGES = {"temp_annual": (-40, 40), "temp_warmest": (-20, 45), "temp_coldest": (-50, 35),
           "precip": (0, 6000), "elevation": (0, 6000), "canopy": (0, 1),
           "depth": (0, 11000), "sst": (-3, 35), "sst_coldest": (-3, 35),
           "productivity": (0, 1)}


def test_every_envelope_is_sane():
    ids = [row["id"] for row in sr.SPECIES]
    assert len(ids) == len(set(ids))
    for wanted in NEW_IDS:
        assert wanted in sr.SPECIES_BY_ID, wanted
    assert sr.SCHEMA_VERSION >= 2
    for row in sr.SPECIES:
        sea = sr.is_sea_species(row)
        allowed = _COMMON | (_SEA_KEYS if sea else _LAND_KEYS)
        assert set(row) <= allowed, (row["id"], set(row) - allowed)
        assert row["group"] in sr.GROUP_LABELS
        assert row["name"] and row["note"] and len(row["note"]) <= 140, row["id"]
        assert row["uses"] and all(isinstance(word, str) and word == word.lower()
                                   for word in row["uses"]), row["id"]
        for key, (floor, ceiling) in _RANGES.items():
            if key not in row:
                continue
            low, high = row[key]
            assert low is not None or high is not None, (row["id"], key)
            for bound in (low, high):
                assert bound is None or floor <= bound <= ceiling, (row["id"], key, bound)
            if low is not None and high is not None:
                assert low < high, (row["id"], key)
        if sea:
            assert "depth" in row and "sst" in row, row["id"]
        else:
            assert "temp_annual" in row, row["id"]
            # Warmest month above the coldest wherever both are bounded.
            if "temp_warmest" in row and "temp_coldest" in row:
                assert (row["temp_warmest"][1] or 99) > (row["temp_coldest"][0] or -99)
        for key in ("slope_max", "slope_min"):
            if key in row:
                assert 0 < row[key] < 1
        assert 0 <= row.get("fertility", 0) <= 1
        assert row.get("water") in (None, "needs", "oasis", "likes", "irrigated", "watered")
        if "requires" in row:
            assert row["requires"] in sr.SPECIES_BY_ID
        if "ice_max" in row:
            assert 0 <= row["ice_max"] <= 1
        # Every species can be described in words for the key.
        assert sr.needs(row) and isinstance(sr.habits(row), list)


GH, GW = 90, 180


def _world():
    """A continent from pole to pole across the middle of the map, wet in
    the west and desert in the east, with a 1,000 m plateau, a desert river
    and a shelf sea that deepens away from both coasts."""
    rows, cols = np.indices((GH, GW))
    lat = 90.0 - (rows + 0.5) * 180.0 / GH
    land = (cols >= 20) & (cols < 140)
    plateau = land & (cols >= 60) & (cols < 80)
    elevation = np.where(plateau, 1000.0, 200.0)
    off = np.minimum(np.abs(cols - 19), np.abs(cols - 140))
    elevation = np.where(land, elevation, np.where(off <= 3, -30.0, np.where(off <= 6, -300.0, -4000.0)))
    temp = 28.0 - 0.5 * np.abs(lat) - 0.0065 * np.maximum(elevation - 200.0, 0.0)
    half = 2.0 + 0.25 * np.abs(lat)
    precip = np.select([cols < 60, cols < 80, cols < 100, cols < 120, cols < 140],
                       [2500.0, 450.0, 800.0, 1200.0, 200.0], 1000.0)
    river = land & (cols == 130)
    return {
        "elevation": elevation.astype(np.float32), "land": land,
        "temp_annual": temp.astype(np.float32),
        "temp_warmest": (temp + half).astype(np.float32),
        "temp_coldest": (temp - half).astype(np.float32),
        "precip_annual": precip.astype(np.float32),
        "canopy": np.where(precip > 1100, 0.8, 0.2).astype(np.float32),
        "soil_fertility": np.full((GH, GW), 0.7, np.float32),
        "soil_drainage": np.full((GH, GW), 0.7, np.float32),
        "is_river": river, "lake": np.zeros((GH, GW), bool),
        "discharge_min_m3s": np.where(river, 600.0, 0.0).astype(np.float32),
        "biome_id": np.where(land, BIOME_INDEX["temperate_forest"],
                             BIOME_INDEX["ocean"]).astype(np.int16),
        "ice_fraction": np.where(~land & (np.abs(lat) > 70), 0.9, 0.0).astype(np.float32),
    }


def _where(**spec):
    rows, cols = np.indices((GH, GW))
    lat = np.abs(90.0 - (rows + 0.5) * 180.0 / GH)
    fields = _world()
    mask = np.ones((GH, GW), bool)
    if "cols" in spec:
        mask &= (cols >= spec["cols"][0]) & (cols < spec["cols"][1])
    if "lat" in spec:
        mask &= (lat >= spec["lat"][0]) & (lat < spec["lat"][1])
    if "depth" in spec:
        depth = -fields["elevation"]
        mask &= (depth >= spec["depth"][0]) & (depth < spec["depth"][1])
    return mask


WET_WEST, PLATEAU, MILD, TEMPERATE, DESERT = (20, 60), (60, 80), (80, 100), (100, 120), (120, 140)
# Each new species: somewhere it plainly belongs, somewhere it plainly cannot.
PLAUSIBLE = {
    "barley": (dict(cols=MILD, lat=(35, 50)), dict(cols=WET_WEST, lat=(0, 15))),
    "rye": (dict(cols=MILD, lat=(45, 60)), dict(cols=WET_WEST, lat=(0, 15))),
    "hops": (dict(cols=MILD, lat=(38, 46)), dict(cols=DESERT, lat=(0, 30))),
    "apple": (dict(cols=MILD, lat=(38, 50)), dict(cols=WET_WEST, lat=(0, 15))),
    "sorghum": (dict(cols=MILD, lat=(0, 12)), dict(cols=MILD, lat=(45, 90))),
    "millet": (dict(cols=MILD, lat=(0, 15)), dict(cols=WET_WEST, lat=(40, 90))),
    "flax": (dict(cols=MILD, lat=(40, 55)), dict(cols=WET_WEST, lat=(0, 20))),
    "hemp": (dict(cols=MILD, lat=(25, 45)), dict(cols=DESERT, lat=(0, 90))),
    "tobacco": (dict(cols=MILD, lat=(15, 28)), dict(cols=MILD, lat=(50, 90))),
    "indigo": (dict(cols=TEMPERATE, lat=(0, 12)), dict(cols=MILD, lat=(40, 90))),
    "saffron": (dict(cols=PLATEAU, lat=(15, 25)), dict(cols=WET_WEST, lat=(0, 20))),
    "cinnamon": (dict(cols=WET_WEST, lat=(0, 10)), dict(cols=DESERT, lat=(0, 90))),
    "black_pepper": (dict(cols=WET_WEST, lat=(0, 10)), dict(cols=WET_WEST, lat=(35, 90))),
    "clove": (dict(cols=WET_WEST, lat=(0, 8)), dict(cols=MILD, lat=(0, 90))),
    "nutmeg": (dict(cols=WET_WEST, lat=(0, 6)), dict(cols=WET_WEST, lat=(25, 90))),
    "vanilla": (dict(cols=WET_WEST, lat=(0, 10)), dict(cols=DESERT, lat=(0, 90))),
    "mulberry": (dict(cols=TEMPERATE, lat=(20, 38)), dict(cols=WET_WEST, lat=(55, 90))),
    "honeybee": (dict(cols=MILD, lat=(20, 45)), dict(cols=WET_WEST, lat=(60, 90))),
    "silkworm": (dict(cols=TEMPERATE, lat=(20, 30)), dict(cols=DESERT, lat=(0, 90))),
    "chicken": (dict(cols=MILD, lat=(0, 50)), dict(lat=(70, 90))),
    "duck": (dict(cols=WET_WEST, lat=(0, 40)), dict(cols=DESERT, lat=(0, 90))),
    "donkey": (dict(cols=DESERT, lat=(0, 30)), dict(cols=WET_WEST, lat=(0, 40))),
    "pearl_oyster": (dict(depth=(0, 50), lat=(0, 10)), dict(depth=(1000, 9000))),
    "coral": (dict(depth=(0, 50), lat=(0, 10)), dict(depth=(0, 50), lat=(35, 90))),
    "murex": (dict(depth=(0, 50), lat=(20, 34)), dict(depth=(0, 50), lat=(55, 90))),
    "cod": (dict(depth=(0, 50), lat=(50, 64)), dict(depth=(0, 50), lat=(0, 25))),
    "whale": (dict(depth=(200, 400), lat=(50, 68)), dict(depth=(0, 9000), lat=(0, 15))),
}


def test_each_new_species_lives_where_it_belongs_and_not_where_it_cannot():
    habitat = sr.Habitat(_world())
    for key, (good, bad) in PLAUSIBLE.items():
        fit = habitat.suitability(sr.SPECIES_BY_ID[key])
        assert fit[_where(**good)].max() > 0.5, (key, "plausible", float(fit[_where(**good)].max()))
        assert fit[_where(**bad)].max() == 0, (key, "implausible", float(fit[_where(**bad)].max()))
        if sr.is_sea_species(sr.SPECIES_BY_ID[key]):
            assert not fit[habitat.land].any(), key
        else:
            assert not fit[~habitat.land].any(), key


def test_alpaca_is_the_high_wet_puna_and_the_silkworm_stays_with_its_mulberry():
    fields = _world()
    rows, cols = np.indices((GH, GW))
    lat = np.abs(90.0 - (rows + 0.5) * 180.0 / GH)
    puna = (cols >= 100) & (cols < 110) & (lat < 20)
    fields["elevation"] = np.where(puna, 4000.0, fields["elevation"]).astype(np.float32)
    temp = 28.0 - 0.5 * lat - 0.0065 * np.maximum(fields["elevation"] - 200.0, 0.0)
    for key, shift in (("temp_annual", 0.0), ("temp_warmest", 3.0), ("temp_coldest", -3.0)):
        fields[key] = np.where(puna, temp + shift, fields[key]).astype(np.float32)
    fields["canopy"] = np.where(puna, 0.1, fields["canopy"]).astype(np.float32)
    habitat = sr.Habitat(fields)
    alpaca = habitat.suitability(sr.SPECIES_BY_ID["alpaca"])
    assert alpaca[puna].max() > 0.5 and alpaca[~puna].max() == 0
    silk = habitat.suitability(sr.SPECIES_BY_ID["silkworm"])
    mulberry = habitat.suitability(sr.SPECIES_BY_ID["mulberry"])
    assert np.all(silk <= mulberry + 1e-6) and silk.max() > 0.5


def test_sea_species_have_no_range_without_saved_sea_ice():
    fields = _world()
    del fields["ice_fraction"]
    habitat = sr.Habitat(fields)
    assert not habitat.suitability(sr.SPECIES_BY_ID["coral"]).any()
    assert habitat.suitability(sr.SPECIES_BY_ID["cinnamon"]).any()


def test_river_reach_is_measured_in_kilometres_not_cells():
    """On a Sketch grid a cell is over 100 km wide; counting reach in cells
    painted a lattice of paddy and date palm over half the land."""
    def reach(width):
        height = width // 2
        river = np.zeros((height, width), bool)
        river[:, width // 2] = True
        fields = {"elevation": np.full((height, width), 100.0, np.float32),
                  "land": np.ones((height, width), bool),
                  "temp_annual": np.full((height, width), 25.0, np.float32),
                  "temp_warmest": np.full((height, width), 30.0, np.float32),
                  "temp_coldest": np.full((height, width), 20.0, np.float32),
                  "precip_annual": np.full((height, width), 100.0, np.float32),
                  "is_river": river, "discharge_min_m3s": np.where(river, 1e4, 0.0)}
        habitat = sr.Habitat(fields)
        row = habitat.water[height // 2]
        cell_km = 40_030.0 / width
        wet = np.nonzero(row > 0)[0]
        return (wet.max() - wet.min()) * cell_km / 2.0
    for width in (360, 720, 1440, 2880):
        assert reach(width) <= sr.WATER_REACH_KM[1] + 1, width


def test_the_native_line_keeps_its_english_and_sends_its_message(monkeypatch):
    # The realms' names are the world's own; the sentence round them is a
    # message the client says in the reader's language.
    monkeypatch.setattr(sr, "world_summary", lambda _directory: {
        "saffron": {"thrives": 0.1, "lives": 0.2, "native_realms": ("Ash", "Brine", "Cinder", "Dusk")},
        "cattle": {"thrives": 0.1, "lives": 0.2, "native_realms": ("Ash",)}})
    options = {row["key"]: row for row in sr.species_parameter("unused")["options"]}
    saffron, cattle = options["saffron"], options["cattle"]
    assert saffron["habits"][-1] == "Native here to the Ash, Brine, Cinder and 1 more"
    assert saffron["i18n"]["habits"][-1] == {"key": "Native here to the {realms} and {count} more",
                                             "values": {"realms": "Ash, Brine, Cinder", "count": 1}}
    assert all(message is None for message in saffron["i18n"]["habits"][:-1])
    assert cattle["habits"][-1] == "Native here to the Ash"
    assert "i18n" not in options["wheat"], "a species without native realms sends no sidecar"


def test_the_picker_carries_groups_uses_needs_and_a_key_for_both_domains(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    np.savez_compressed(world / "world_data.npz", **_world())
    parameter = sr.species_parameter(str(world))
    assert parameter["browse"] is True
    assert [row["key"] for row in parameter["groups"]] == [key for key, _ in sr.MAP_GROUPS if key != "author_species"]
    assert sum(row["count"] for row in parameter["groups"]) == len(sr.MAP_SPECIES)
    options = {row["key"]: row for row in parameter["options"]}
    saffron, coral = options["saffron"], options["coral"]
    assert saffron["group_key"] == "crops" and saffron["domain"] == "land"
    assert "spice" in saffron["uses"]
    assert {row["label"] for row in saffron["needs"]} >= {"Yearly mean", "Rain a year", "Altitude"}
    assert coral["domain"] == "sea" and coral["group"] == "Sea and shore"
    assert coral["metrics"][0]["unit"] == "% of sea" and coral["metrics"][0]["value"] > 0
    assert any(row["label"] == "Water depth" for row in coral["needs"])
    for domain in ("land", "sea"):
        key = parameter["legend"][domain]
        assert [stop["value"] for stop in key["stops"]] == [0.0, sr.LIVES, sr.THRIVES, 1.0]
        assert len(key["gradient"]) == 5 and len(key["context"]) == 2
    # The land ramp is the map's own: the painter's variant gradient.
    from world.upsample import SCALED_VIEW_REGISTRY
    variant = SCALED_VIEW_REGISTRY["species_ranges"]["variants"][0]
    assert list(variant["gradient"]) == parameter["legend"]["land"]["gradient"]


def test_a_sea_species_is_drawn_at_sea_and_a_land_one_on_land(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    fields = _world()
    np.savez_compressed(world / "world_data.npz", **fields)
    land = fields["land"]
    plain = {}
    for key in ("coral", "cinnamon", "cod"):
        plain[key] = np.asarray(Image.open(io.BytesIO(
            render_dynamic_map(str(world), "species_ranges", species=key))).convert("RGB"), dtype=int)
    # Coral and cod differ only at sea; cinnamon and cod differ on both.
    assert not np.any(plain["coral"][land] != plain["cod"][land])
    assert np.any(plain["coral"][~land] != plain["cod"][~land])
    assert np.any(plain["cinnamon"][land] != plain["cod"][land])
