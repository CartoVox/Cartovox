"""World-local habitat rules, versioned edits and catalogue neutrality."""

import hashlib

import numpy as np
import pytest

from studio_routes.wildlife import get_wildlife, patch_wildlife
from world import author_species as ecology
from world import species_ranges as ranges
from world.biomes import BIOME_INDEX
from world.config import CONFIG, apply_dict_overrides
from world.manifest import atomic_write_json, load_json, load_manifest
from world.world_recipe import _normalise_overrides

from test_species_ranges import _fields


def record(key, *, kind="plant", domain="land", envelope=None, links=()):
    return {"id": f"author_{key}", "kind": kind, "domain": domain,
            "name": key.title(), "envelope": envelope or {}, "links": list(links)}


def link(relation, key):
    return {"relation": relation, "target": f"author_{key}"}


def test_proposed_world_rules_are_bounded_and_keep_cross_references():
    with pytest.raises(ValueError, match="at most 64"):
        ecology.normalise([record(str(i)) for i in range(65)])
    with pytest.raises(ValueError, match="at most 16"):
        ecology.normalise([record("reed", links=[link("depends_on", "missing")] * 17)])
    with pytest.raises(ValueError, match="missing"):
        ecology.normalise([record("reed", links=[link("pollinated_by", "missing")])])
    with pytest.raises(ValueError, match="minimum"):
        ecology.normalise([record("reed", envelope={"temp_annual": [20, 10]})])
    with pytest.raises(ValueError, match="outside"):
        ecology.normalise([record("reed", envelope={"temp_annual": [None, 10**400]})])
    with pytest.raises(ValueError, match="does not apply"):
        ecology.normalise([record("eel", domain="sea", envelope={"precip": [0, 100]})])
    with pytest.raises(ValueError, match="Very realistic"):
        ecology.mode([1])


def test_range_modes_resolve_cycles_without_erasing_potential_habitat():
    data = _fields()
    habitat = ranges.Habitat(data)
    rows = ecology.normalise([
        record("reed", links=[link("pollinated_by", "moth")]),
        record("moth", kind="animal", envelope={"precip": [1000, None]},
               links=[link("eats", "reed")]),
    ])
    answers = {mode: ecology.Ranges(habitat, rows, mode, ranges.MAP_SPECIES_BY_ID, ranges.LIVES)
               for mode in ecology.MODES}
    wet = habitat.land & (habitat.precip >= 1000)
    dry = habitat.land & ~wet
    assert wet.any() and dry.any()
    for mode in ecology.MODES:
        np.testing.assert_array_equal(answers[mode].field("author_reed")[wet], 1)
    np.testing.assert_array_equal(answers["realistic"].field("author_reed")[dry], 0)
    np.testing.assert_array_equal(answers["balanced"].field("author_reed")[dry], np.float32(ranges.THRIVES))
    np.testing.assert_array_equal(answers["flexible"].field("author_reed")[dry], 1)


def test_inverse_links_and_unavailable_hosts_propagate_in_strict_mode():
    rows = ecology.normalise([
        record("host", kind="animal", links=[link("hosts", "parasite")]),
        record("parasite", kind="parasite", links=[link("depends_on", "spreader")]),
        {**record("spreader"), "spread": "animal"},
    ])
    habitat = ranges.Habitat(_fields())
    strict = ecology.Ranges(habitat, rows, "realistic", ranges.MAP_SPECIES_BY_ID, ranges.LIVES)
    assert strict.field("author_host").any()
    assert not strict.field("author_parasite").any()
    assert not strict.field("author_spreader").any()
    soft = ecology.Ranges(habitat, rows, "balanced", ranges.MAP_SPECIES_BY_ID, ranges.LIVES)
    assert soft.field("author_parasite").any()


def test_ecosystem_modes_never_expand_a_wetland_species_past_its_envelope():
    data = _fields()
    data["biome_id"][12:18, 28:36] = BIOME_INDEX["marsh"]
    data["biome_id"][12:18, 44:51] = BIOME_INDEX["swamp"]
    habitat = ranges.Habitat(data)
    wetland = np.isin(data["biome_id"], [BIOME_INDEX["marsh"], BIOME_INDEX["swamp"]])
    rows = ecology.normalise([
        record("reed", envelope={"precip": [1100, None]}),
        record("marshwing", kind="animal", envelope={"water": "wetland"},
               links=[link("eats", "reed")]),
    ])
    realistic, balanced, flexible = [
        ecology.Ranges(habitat, rows, mode, ranges.MAP_SPECIES_BY_ID, ranges.LIVES).field("author_marshwing")
        for mode in ecology.MODES
    ]
    assert np.all(realistic <= balanced) and np.all(balanced <= flexible)
    assert np.array_equal(flexible >= ranges.LIVES, wetland)
    assert np.array_equal(balanced >= ranges.LIVES, wetland)
    assert np.array_equal(balanced >= ranges.THRIVES, wetland)
    assert 0 < np.count_nonzero(realistic) < np.count_nonzero(wetland)


def test_saved_edit_is_versioned_and_only_changes_ecology_and_history(tmp_path):
    path = tmp_path / "world_config.json"
    initial = {"seed": 14, "radius_km": 6100, "custom_biomes": [{"name": "Moss steppe"}]}
    atomic_write_json(path, initial)
    numeric = tmp_path / "world_data.npz"
    np.savez_compressed(numeric, **_fields())
    before = hashlib.sha256(numeric.read_bytes()).hexdigest()
    start = get_wildlife("map", str(tmp_path), {}, {}).body
    assert start["species"] == []
    assert start["ecosystem_mode"] == "balanced"
    changed = patch_wildlife("map", str(tmp_path), {
        "species": [record("reed")], "ecosystem_mode": "realistic", "revision": start["revision"],
    }, {})
    assert changed.status == 200
    assert start["revision"] != changed.body["revision"]
    assert patch_wildlife("map", str(tmp_path), {
        "ecosystem_mode": "flexible", "revision": start["revision"],
    }, {}).status == 409
    safe = load_json(path)
    assert {key: safe[key] for key in initial} == initial
    assert hashlib.sha256(numeric.read_bytes()).hexdigest() == before
    assert load_manifest(tmp_path)["revisions"][-1]["kind"] == "wildlife"
    round_trip = _normalise_overrides({key: safe[key] for key in ("custom_species", "ecosystem_mode")}, [])
    config = apply_dict_overrides(CONFIG, round_trip)
    assert config.custom_species[0]["id"] == "author_reed"
    assert config.ecosystem_mode == "realistic"


def test_signature_habitat_edit_plans_a_rebuild_and_never_saves_half_the_change(tmp_path):
    from world.custom_biomes import rules_plan, world_biomes

    path = tmp_path / "world_config.json"
    reed = record("reed", envelope={"temp_annual": [2, 15]})
    initial = {"seed": 14, "custom_species": [reed], "custom_biomes": [
        {"name": "Reedlands", "match": "species", "signature_species": [reed["id"]]},
    ]}
    atomic_write_json(path, initial)
    revision = get_wildlife("map", str(tmp_path), {}, {}).body["revision"]
    edited = {**reed, "envelope": {"temp_annual": [4, 16]}}
    request = {"species": [edited], "ecosystem_mode": "balanced", "revision": revision}
    response = patch_wildlife("map", str(tmp_path), request, {})
    assert response.status == 409
    assert response.body["reason"] == "signature_rebuild"
    assert load_json(path) == initial
    with world_biomes(str(tmp_path)):
        plan = rules_plan(str(tmp_path), None, None, wildlife=request)
    assert plan["fields"]["custom_species"][0]["envelope"] == edited["envelope"]
    assert load_json(path) == initial
    recipe = _normalise_overrides({"custom_biomes": initial["custom_biomes"], **plan["fields"]}, [])
    restored = apply_dict_overrides(CONFIG, recipe)
    assert restored.custom_biomes[0]["signature_species"] == [restored.custom_species[0]["id"]]
    assert patch_wildlife("map", str(tmp_path), {"species": [], "revision": revision}, {}).status == 400
    toggled = patch_wildlife("map", str(tmp_path), {"ecosystem_mode": "realistic", "revision": revision}, {})
    assert toggled.status == 200


def test_square_frame_species_maps_and_comparison_follow_revised_world_settings(tmp_path):
    from world import continent_catalog as cc
    from world.field_source import MemoryFieldSource, WorldFieldSource
    from world.frames import LAEAFrame

    fields = _fields()
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    height, width = fields["land"].shape
    frame = LAEAFrame(20, 0, 14, width, height, 6371)
    source = MemoryFieldSource(fields, frame, world_dir=str(tmp_path))
    source.world = WorldFieldSource(str(tmp_path))
    target = cc.Target(world_dir=str(tmp_path), key=("region", str(tmp_path)), rev="same-ground",
                       source=source, display=frame, ground=None, on_compute=None, style="natural")
    rows = [record("reed", links=[link("pollinated_by", "moth")]),
            record("moth", kind="animal", envelope={"precip": [1000, None]})]
    config = tmp_path / "world_config.json"
    atomic_write_json(config, {"custom_species": rows, "ecosystem_mode": "balanced"})
    options = (("species", "author_reed"), ("compare_species", "author_moth"))
    selected = cc.bundle(target, "species_ranges", variant="suitability", parameters=options)
    read = selected["fields"]["species_suitability"]
    assert selected["detail"] == cc.FINE and np.any(read == 0.5)
    compared = cc.bundle(target, "species_ranges", variant="difference", parameters=options)
    assert compared["detail"] == cc.FINE and np.nanmax(compared["fields"]["species_difference"]) > 0
    atomic_write_json(config, {"custom_species": rows, "ecosystem_mode": "realistic"})
    revised = cc.bundle(target, "species_ranges", variant="suitability", parameters=options)
    assert not revised["fields"]["species_suitability"][read == 0.5].any()


def test_map_catalogue_expands_without_feeding_other_simulation_readers():
    extra = set(ranges.MAP_SPECIES_BY_ID) - set(ranges.SPECIES_BY_ID)
    assert len(extra) == 32
    assert len(ranges.MAP_SPECIES) == len(ranges.MAP_SPECIES_BY_ID)
    for key in ("muskox", "cave_cricket", "giant_isopod", "mason_bee", "dodder"):
        assert key in extra and ranges.species(key)["name"]
    assert len(ranges.SPECIES) == len(ranges.SPECIES_BY_ID)


def test_picker_comparison_and_hover_use_the_saved_world_mode(tmp_path):
    fields = _fields()
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    config = tmp_path / "world_config.json"
    rows = [record("reed", links=[link("pollinated_by", "moth")]),
            record("moth", kind="animal", envelope={"precip": [1000, None]})]
    atomic_write_json(config, {"custom_species": rows, "ecosystem_mode": "balanced"})
    directory = str(tmp_path)
    parameters = ranges.species_parameter(directory)
    options = {row["key"]: row for row in parameters["options"]}
    assert options["author_reed"]["author"] and options["author_reed"]["broad_range"]
    assert "broad_range" not in options["author_moth"]
    assert "0.50" in ranges.envelope_reading(directory, 0, 90, "author_reed")["species"]["line"]
    difference = ranges.comparison_fields(fields, "author_reed", "author_moth",
                                          world_dir=directory)["species_difference"]
    assert np.nanmax(difference) > 0
    atomic_write_json(config, {"custom_species": rows, "ecosystem_mode": "realistic"})
    assert ranges.species_parameter(directory)["ecosystem_mode"] == "realistic"
    assert "0.00" in ranges.envelope_reading(directory, 0, 90, "author_reed")["species"]["line"]
