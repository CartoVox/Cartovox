"""An author's own biomes and the lines the generated ones are drawn on.

The classifier's boundary lines are Rules of the world (world/config.py
RULE_FIELDS); at their defaults every world keeps the biomes it had, pinned
here by the digest of a synthetic world that crosses eighteen classes, taken
from the classifier before the lines became settings. An author's biome is a
row of the biome table's reserved slots (world/custom_biomes.py), classified
where its climate envelope holds.
"""
from __future__ import annotations

import dataclasses
import hashlib
from types import SimpleNamespace

import numpy as np
import pytest

from world import custom_biomes
from world.biomes import BIOME_COLORS, BIOME_HOSTS, BIOME_INDEX, BIOME_NAMES, BIOMES, classify
from world.config import CONFIG, apply_dict_overrides, load_saved_config
from world.sphere import Grid

#: classify() on `_world` at the default config, before the lines were rules.
#: 9edef350... until frozen ground was judged by the mean of a season and the
#: one before, not the colder (RD53 phase 1b, world/soil_water.quick_share):
#: aridity runs through the soil's water, and only it moved. 273b4e03...
#: until smoothing reached as far east-west as north-south (GR3,
#: Grid.smooth/smooth_km): the canopy's smoothing and the floodplain's reach
#: on this globe's high-latitude rows moved.
EARTH_DIGEST = "17beab4992de20b184e62ee3e18f638f504cfab5bfe94f7838ecb58b9d3c88d5"


def _world(width=96, height=48):
    grid = Grid(width, height, 6371.0)
    shape = (height, width)
    land = np.ones(shape, dtype=bool)
    land[:, :6] = False
    cols = np.linspace(0.0, 1.0, width)[None, :]
    rows = np.linspace(0.0, 1.0, height)[:, None]
    elev = np.where(land, 50.0 + 5200.0 * (np.sin(7.0 * cols + 3.0 * rows) ** 8), -300.0)
    t_ann = np.repeat(np.linspace(-22.0, 28.0, height)[:, None], width, axis=1)
    swing = 4.0 + 20.0 * rows * (1.0 - rows) * 2.0 + 6.0 * cols
    precip = np.repeat(np.linspace(40.0, 3200.0, width)[None, :], height, axis=0) * (0.6 + 0.8 * rows)
    season = 0.15 + 0.8 * ((cols * 3.0 + rows * 2.0) % 1.0)
    climate = SimpleNamespace(
        temp_annual=t_ann, temp_warmest=t_ann + swing, temp_coldest=t_ann - swing,
        precip_annual=precip, precip_driest=precip * (0.5 - 0.45 * season) / 4.0,
        precip_wettest=precip * (0.5 + 0.5 * season) / 4.0,
        precip_warm_season=precip * season, precip_cold_season=precip * (1.0 - season),
        precip_warm_half_share=season)
    slope = 0.0004 + 0.02 * ((cols * 5.0 + rows * 11.0) % 1.0)
    hydro = SimpleNamespace(max_slope=np.broadcast_to(slope, shape).copy(),
                            drainage_km2=np.zeros(shape), lake=np.zeros(shape, dtype=bool),
                            salt_pan=np.zeros(shape, dtype=bool), tides=None)
    return grid, elev, land, climate, hydro


def _classify(**settings):
    grid, elev, land, climate, hydro = _world()
    cfg = apply_dict_overrides(CONFIG, {"desert_min_area_km2": 0.0, **settings})
    return classify(grid, cfg, elev, land, climate, hydro), (elev, land, climate)


@pytest.fixture(autouse=True)
def _empty_slots():
    with custom_biomes.installed((), chosen=False):
        yield


def test_earth_lines_keep_every_biome_byte_for_byte():
    (biome, canopy, aridity), _ = _classify()
    digest = hashlib.sha256()
    # Canopy runs through exp/pow smoothing whose last double-precision
    # bits differ across math libraries and NumPy builds (macOS against
    # Linux: 1,789 cells apart by 5e-16, enough to flip a float32 rounding),
    # so it is pinned to a millionth.
    for array in (biome, np.round(canopy, 6), aridity):
        digest.update(np.ascontiguousarray(array).tobytes())
    assert digest.hexdigest() == EARTH_DIGEST
    assert not np.isin(biome, custom_biomes.slot_ids()).any()


def test_each_line_moves_its_biomes_the_way_it_says():
    (earth, _canopy, _aridity), _ = _classify()
    (colder, _c, _a), _ = _classify(tundra_line_c=14.0)
    tundra = BIOME_INDEX["tundra"]
    assert (colder == tundra).sum() > (earth == tundra).sum()
    (dry, _c, _a), _ = _classify(desert_line_share=0.8)
    deserts = [BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"], BIOME_INDEX["polar_desert"]]
    assert np.isin(dry, deserts).sum() > np.isin(earth, deserts).sum()
    (wide, _c, _a), _ = _classify(tropical_line_c=12.0)
    tropics = [BIOME_INDEX[key] for key in ("tropical_rain", "monsoon_forest", "savanna", "semi_arid")]
    assert np.isin(wide, tropics).sum() > np.isin(earth, tropics).sum()


ASHWOOD = {"name": "Ashwood", "colour": "#7a4b8c", "symbol": "conifer", "kind": "conifer_forest",
           "priority": 5, "envelope": {"temp_mean_c": {"min": 0.0, "max": 8.0},
                                       "rain_mm": {"min": 900.0}}}


def test_an_authors_biome_takes_the_ground_its_envelope_holds():
    cfg_biomes = custom_biomes.normalise([ASHWOOD])
    (biome, canopy, _aridity), (elev, land, climate) = _classify(custom_biomes=cfg_biomes)
    slot = BIOME_INDEX[cfg_biomes[0]["id"]]
    taken = biome == slot
    assert taken.any()
    inside = (land & (climate.temp_annual >= 0.0) & (climate.temp_annual <= 8.0)
              & (climate.precip_annual >= 900.0))
    assert not (taken & ~inside).any()
    # Its name and colour are the table's now, and it behaves like taiga.
    assert BIOME_NAMES[slot] == "Ashwood" and tuple(BIOME_COLORS[slot]) == (122, 75, 140)
    assert BIOMES[slot][1] == "Ashwood"
    assert BIOME_HOSTS[slot] == BIOME_INDEX["taiga"]
    assert custom_biomes.host_key(cfg_biomes[0]["id"]) == "taiga"
    assert custom_biomes.listed(slot)


def test_priority_and_replaces_decide_overlapping_biomes():
    low = {**ASHWOOD, "name": "Low", "priority": 2, "envelope": {}}
    high = {**ASHWOOD, "name": "High", "priority": 8,
            "envelope": {"temp_mean_c": {"max": 0.0}}, "replaces": ["cold"]}
    rows = custom_biomes.normalise([high, low])
    (biome, _canopy, _aridity), (elev, land, climate) = _classify(custom_biomes=rows)
    high_id, low_id = BIOME_INDEX[rows[0]["id"]], BIOME_INDEX[rows[1]["id"]]
    # An empty envelope takes all land the higher one does not.
    assert np.array_equal(land, (biome == high_id) | (biome == low_id))
    (earth, _c, _a), _ = _classify()
    cold = np.isin(earth, [BIOME_INDEX[key] for key in custom_biomes.FAMILIES["cold"]])
    assert np.array_equal(biome == high_id, cold & (climate.temp_annual <= 0.0) & land)


def test_records_keep_their_slot_and_are_bounded():
    rows = custom_biomes.normalise([
        {"name": "  Glass   steppe ", "colour": "zzz", "kind": "nonsense", "priority": 40,
         "envelope": {"rain_mm": {"min": 500, "max": 100}, "bogus": {"min": 1}}},
        {"id": "custom_3", "name": "Kept"},
        {"id": "custom_3", "name": "Clash"},
        {"name": ""}, "not a record",
    ] + [{"name": f"Extra {n}"} for n in range(20)])
    assert len(rows) == custom_biomes.MAX_CUSTOM_BIOMES
    first = rows[0]
    assert first["name"] == "Glass steppe" and first["colour"] == "#808080"
    assert first["kind"] == custom_biomes.DEFAULT_KIND and first["priority"] == 9
    assert first["envelope"] == {"rain_mm": {"min": 100.0, "max": 500.0}}
    assert rows[1]["id"] == "custom_3" and rows[2]["id"] != "custom_3"
    assert len({row["id"] for row in rows}) == len(rows)


def test_a_saved_config_carries_its_biomes_into_the_table():
    saved = {"custom_biomes": [ASHWOOD]}
    cfg, report = load_saved_config(saved)
    assert not report["rejected"]
    assert cfg.custom_biomes[0]["name"] == "Ashwood"
    assert [row["name"] for row in custom_biomes.active()] == ["Ashwood"]
    # A world without biomes of its own puts every placeholder back.
    load_saved_config({})
    assert BIOME_NAMES[BIOME_INDEX["custom_1"]] == custom_biomes.PLACEHOLDER_NAMES[0]
    assert not custom_biomes.listed(BIOME_INDEX["custom_1"])


@pytest.mark.parametrize("mode,first_cell", [("species", True), ("both", False)])
def test_signature_biomes_require_each_species_on_mutable_ground(mode, first_cell):
    ground = BIOME_INDEX["temperate_grass"]
    base = np.full((2, 3), ground, dtype=np.int16)
    mutable = np.array([[True, True, False], [True, True, True]])
    temperature = np.array([[12.0, 1.0, 1.0], [1.0, 1.0, 1.0]])
    masks = {"custom_1": np.array([[True, False, True], [True, False, False]])}
    rows = custom_biomes.normalise([{
        "name": "Oak glade", "kind": "woodland", "match": mode,
        "signature_species": ["oak", "mason_bee", "oak"],
        "envelope": {"temp_mean_c": {"max": 5}},
    }])
    assert rows[0]["signature_species"] == ["oak", "mason_bee"]
    result, canopy = custom_biomes.assign(base, mutable, rows, {"temp_mean_c": temperature},
                                          signature_masks=masks)
    expected = np.array([[first_cell, False, False], [True, False, False]])
    assert np.array_equal(result == BIOME_INDEX[rows[0]["id"]], expected)
    assert np.array_equal(canopy < 1, expected)
    assert np.all(base == ground)


def test_biome_signatures_cannot_use_missing_or_marine_species():
    rules = custom_biomes.normalise([{
        "name": "Oak glade", "match": "species", "signature_species": ["author_reed", "oak"],
    }])
    authored = [{"id": "author_reed", "domain": "land"}]
    custom_biomes.validate_signature_species(rules, authored)
    with pytest.raises(ValueError, match="Oak glade"):
        custom_biomes.validate_signature_species(rules, [])
    with pytest.raises(ValueError, match="Oak glade"):
        custom_biomes.validate_signature_species(rules, [{"id": "author_reed", "domain": "sea"}])


def test_rules_code_brings_its_signature_species_without_overwriting_a_world_species(tmp_path):
    from world.manifest import atomic_write_json

    reed = {"id": "author_reed", "name": "Glow reed", "kind": "plant", "domain": "land",
            "envelope": {}, "links": [{"relation": "pollinated_by", "target": "author_moth"}]}
    moth = {"id": "author_moth", "name": "Local moth", "kind": "animal", "domain": "land", "envelope": {}}
    atomic_write_json(tmp_path / "world_config.json", {"custom_species": [moth]})
    biomes = [{"name": "Reedlands", "match": "species", "signature_species": [reed["id"]]}]
    plan = custom_biomes.rules_plan(str(tmp_path), {}, biomes,
                                   incoming_species=[reed, {**moth, "name": "Foreign moth"}])
    assert [row["name"] for row in plan["fields"]["custom_species"]] == ["Local moth", "Glow reed"]
    assert plan["fields"]["custom_biomes"][0]["signature_species"] == [reed["id"]]


def test_proxy_biome_keeps_its_pre_author_habitat_in_every_ecosystem_mode():
    from world.species_ranges import Habitat, species

    grid, elev, land, climate, hydro = _world()
    hydro.lake[23, 30] = True
    hydro.salt_pan[23, 31] = True
    hydro.sealed = np.zeros_like(land)
    hydro.sealed[23, 32] = True
    rows = [{"id": "author_reed", "name": "Glow reed", "kind": "plant", "domain": "land",
             "envelope": {"temp_annual": [2, 15], "canopy": [0.25, None]},
             "links": [{"relation": "depends_on", "target": "mangrove"}]}]
    custom = [{"name": "Reed barrens", "kind": "bare_rock", "match": "species",
               "signature_species": ["author_reed"]}]
    outcomes = []
    for mode in ("flexible", "balanced", "realistic"):
        cfg = apply_dict_overrides(CONFIG, {"custom_species": rows, "custom_biomes": custom,
                                            "ecosystem_mode": mode})
        baseline = {}
        biome, canopy, aridity = classify(grid, cfg, elev, land, climate, hydro, signature_ground=baseline)
        outcomes.append((biome, canopy, aridity))
        assigned = biome == BIOME_INDEX["custom_1"]
        assert assigned.any()
        assert not assigned[23, 30:33].any()
        habitat = Habitat({"elevation": elev, "land": land, "biome_id": biome, "canopy": canopy,
                           "temp_annual": climate.temp_annual, "temp_warmest": climate.temp_warmest,
                           "temp_coldest": climate.temp_coldest, "precip_annual": climate.precip_annual,
                           **baseline})
        assert np.all(habitat.suitability(species("author_reed", authored=cfg.custom_species))[assigned] >= 0.15)
        assert np.any(canopy[assigned] < baseline["signature_base_canopy"][assigned])
    for baseline, current in zip(outcomes[0], outcomes[1]):
        assert np.array_equal(baseline, current)
    for baseline, current in zip(outcomes[0], outcomes[2]):
        assert np.array_equal(baseline, current)


def test_only_inputs_used_by_signature_biomes_key_the_climate():
    from world.stage_checkpoint import _climate_config, _terrain_config

    records = [{"id": "author_reed", "name": "Reed", "kind": "plant", "domain": "land",
                "envelope": {"temp_annual": [2, 15], "fertility": 0.4}}]
    proxy = [{"name": "Reedlands", "match": "species", "signature_species": ["author_reed"]}]
    cfg = apply_dict_overrides(CONFIG, {"custom_species": records, "custom_biomes": proxy})
    renamed = [{**records[0], "name": "Golden reed", "envelope": {"temp_annual": [2, 15], "fertility": 0.9}}]
    unchanged = apply_dict_overrides(cfg, {"custom_species": renamed, "ecosystem_mode": "realistic"})
    changed = apply_dict_overrides(cfg, {"custom_species": [{**records[0], "envelope": {"temp_annual": [6, 15]}}]})
    assert _terrain_config(cfg) == _terrain_config(unchanged) == _terrain_config(changed)
    assert _climate_config(cfg) == _climate_config(unchanged) != _climate_config(changed)


def test_the_rules_group_holds_the_lines_at_earths_values():
    from world.biomes import BIOME_LINE_FIELDS
    from world.config import RULE_FIELDS
    for _key, (field, default) in BIOME_LINE_FIELDS.items():
        assert field in RULE_FIELDS
        assert getattr(CONFIG, field) == default
    assert "custom_biomes" not in RULE_FIELDS
    assert dataclasses.replace(CONFIG).custom_biomes == ()


def test_a_saved_world_takes_new_rules_and_biomes_through_one_plan(tmp_path):
    from world.config import write_world_config
    write_world_config(str(tmp_path), CONFIG)
    plan = custom_biomes.rules_plan(str(tmp_path), {"tundra_line_c": 12.0, "wind_strength": 1.0},
                                    [ASHWOOD])
    # Only what changed is written; the biomes are checked whole.
    assert plan["changed"] == ["custom_biomes", "tundra_line_c"]
    assert plan["fields"]["custom_biomes"][0]["name"] == "Ashwood"
    with pytest.raises(ValueError):
        custom_biomes.rules_plan(str(tmp_path), {"radius_km": 3000.0}, None)
    with pytest.raises(ValueError):
        custom_biomes.rules_plan(str(tmp_path), {"tundra_line_c": 10.0}, [])
    reading = custom_biomes.rules_reading(str(tmp_path))
    assert reading["rules"]["tundra_line_c"] == 10.0 and reading["labels"]["tundra_line_c"] == "Tundra line"


def test_an_authors_biome_explains_itself_and_reads_as_its_host():
    rows = custom_biomes.normalise([{**ASHWOOD, "description": "Grey trunks after the fires."}])
    custom_biomes.install(rows)
    slot = BIOME_INDEX[rows[0]["id"]]
    said = custom_biomes.reading(slot)
    assert "Ashwood" in str(said["why"]) and "conifer forest" in str(said["why"])
    assert said["description"] == "Grey trunks after the fires."
    assert custom_biomes.reading(BIOME_INDEX["taiga"]) is None
    ids = np.array([slot, BIOME_INDEX["tundra"]])
    assert custom_biomes.host_ids(ids).tolist() == [BIOME_INDEX["taiga"], BIOME_INDEX["tundra"]]
    from world.biome_traits import get_vocabulary
    assert get_vocabulary().traits[rows[0]["id"]]["forested"] == 1.0
