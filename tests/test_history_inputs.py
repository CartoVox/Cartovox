"""A history cannot be resumed or accepted against different causal inputs."""
import json
import os
from pathlib import Path

import numpy as np
import pytest

from tests import living_history_world as fixture
from world import living_history as lh
from world.history_engine import Stopped
from world.history_ground import (FINGERPRINT_VERSION, HISTORY_FIELDS, build_ground, fingerprint,
                                  read_world, saved_fingerprint)


@pytest.fixture
def world(tmp_path):
    return fixture.build(tmp_path / "world")


@pytest.mark.parametrize("field", HISTORY_FIELDS)
def test_every_ground_input_changes_the_history_identity(world, field):
    state = read_world(str(world))
    baseline = fingerprint(state)
    arrays = state["arrays"]
    if field not in arrays:
        arrays[field] = np.zeros_like(arrays["elevation"])
    else:
        arrays[field] = arrays[field].copy()
    row, col = np.argwhere(arrays["land"])[0]
    arrays[field][row, col] = not arrays[field][row, col] if arrays[field].dtype == bool else arrays[field][row, col] + 1
    assert fingerprint(state) != baseline


def test_changed_rain_really_changes_harvest_risk_and_is_not_declared_fresh(world):
    state = read_world(str(world))
    original = build_ground(state, fixture.SEED)
    state["arrays"]["precip_annual"] *= .2
    dry = build_ground(state, fixture.SEED)
    np.testing.assert_array_equal(dry.labels, original.labels)
    assert np.all(dry.rain_cv > original.rain_cv)
    assert dry.fingerprint != original.fingerprint


@pytest.mark.parametrize("change", ["radius", "port", "location", "score", "culture", "owner", "allies", "rivals", "disputes", "language"])
def test_societal_inputs_participate_in_the_same_proof(world, change):
    state = read_world(str(world))
    baseline = fingerprint(state)
    summary, lore = state["summary"], state["lore"]
    if change == "radius":
        summary["planet"]["radius_km"] = 6100.
    elif change in {"port", "location", "score"}:
        row = summary["cradles"][0]
        key = {"port": "port", "location": "lon", "score": "suitability"}[change]
        row[key] = True if change == "port" else row[key] + .1
    elif change == "language":
        summary["names"]["languages"]["C1"] = "motu"
    elif change == "owner":
        lore["realms"][0]["provenance"] = {"realm_owner_id": 30}
    elif change == "culture":
        lore["realms"][0]["culture_id"] = "another"
    else:
        lore["realms"][0][change] = ["a new relationship"]
    assert fingerprint(state) != baseline


def test_presentation_bookkeeping_does_not_invalidate_history(world):
    before = saved_fingerprint(str(world))
    path = world / "world_summary.json"
    summary = json.loads(path.read_text())
    summary.update(atlas_render={"edition": "new"}, build_timings={"seconds": 999},
                   atlas_plates={"status": "redrawn"})
    path.write_text(json.dumps(summary, indent=4))
    path = world / "world_lore.json"
    lore = json.loads(path.read_text())
    lore["realms"][0]["description"] = "An author's new paragraph."
    path.write_text(json.dumps(lore, indent=4))
    assert saved_fingerprint(str(world)) == before
    assert fingerprint(read_world(str(world), fingerprint_only=True)) == before


def test_cache_detects_replaced_rain_even_with_preserved_mtime(world):
    before = saved_fingerprint(str(world))
    path = world / "world_data.npz"
    stamp = path.stat()
    with np.load(path) as data:
        arrays = dict(data)
    arrays["precip_annual"] *= .5
    np.savez_compressed(path, **arrays)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert saved_fingerprint(str(world)) != before


@pytest.mark.parametrize("file", ["world_config.json", "world.json"])
def test_actual_seed_precedence_is_fingerprinted(world, file):
    before = saved_fingerprint(str(world))
    (world / file).write_text(json.dumps({"seed": 1111}))
    state = read_world(str(world))
    assert state["seed"] == 1111
    assert saved_fingerprint(str(world)) != before


def test_route_edits_change_history_identity_but_point_description_edits_do_not(world):
    path = world / "world_features.geojson"
    road = {"type": "Feature", "properties": {"id": "road_1", "name": "First road", "type": "road"},
            "geometry": {"type": "LineString", "coordinates": [[-100, 10], [-90, 10]]}}
    point = {"type": "Feature", "properties": {"name": "A shrine"},
             "geometry": {"type": "Point", "coordinates": [-50, 15]}}
    path.write_text(json.dumps({"features": [road, point]}))
    before = saved_fingerprint(str(world))
    state = read_world(str(world))
    assert state["routes"][0]["name"] == "First road"
    point["properties"]["description"] = "A newly described shrine."
    path.write_text(json.dumps({"features": [road, point]}, indent=4))
    assert saved_fingerprint(str(world)) == before
    road["geometry"]["coordinates"][-1] = [-80, 10]
    path.write_text(json.dumps({"features": [road, point]}))
    assert saved_fingerprint(str(world)) != before


def test_catalogue_lexicon_matters_even_without_custom_tongues(world):
    before = saved_fingerprint(str(world))
    (world / "lexicon.json").write_text(json.dumps({"families": {
        "vahlen": {"roots": {"zaru": {"form": "zaru", "meaning": "sun", "added": True, "role": "stem"}}}}}))
    state = read_world(str(world))
    assert not state["tongue_specs"] and state["tongue_specs"].lexicon
    assert saved_fingerprint(str(world)) != before


def test_history_records_habitat_for_explicit_authored_staples(world):
    from world.deposit_edits import change, read
    from world.history_wild import measure
    from world.species_ranges import REQUIRED_FIELDS

    config = world / "world_config.json"
    settings = json.loads(config.read_text()) if config.exists() else {}
    archive = world / "world_data.npz"
    with np.load(archive) as saved:
        arrays = dict(saved)
    for key in REQUIRED_FIELDS:
        arrays.setdefault(key, np.zeros_like(arrays["elevation"]))
    np.savez_compressed(archive, **arrays)
    plain = read_world(str(world))
    ground = build_ground(plain, fixture.SEED)
    measure(plain, ground)

    key = "author_moon_rye"
    settings["custom_species"] = [{"id": key, "name": "Moon rye", "kind": "plant", "domain": "land"}]
    config.write_text(json.dumps(settings))
    assert saved_fingerprint(str(world)) == ground.fingerprint
    change(str(world), {"revision": read(str(world))["revision"], "action": "good",
                        "good": {"name": "Blue rye flour", "group": "staples", "species": [key]}})
    authored = read_world(str(world))
    with_staples = build_ground(authored, fixture.SEED)
    measure(authored, with_staples)
    assert saved_fingerprint(str(world)) == with_staples.fingerprint != ground.fingerprint
    assert with_staples.evidence["authored_staples"] == [
        {"id": key, "name": "Moon rye", "goods": ["Blue rye flour"], "parcels": with_staples.count},
    ]
    for field in ("food_capacity", "fish", "herds", "forage"):
        np.testing.assert_array_equal(getattr(ground, field), getattr(with_staples, field))
    settings["ecosystem_mode"] = "realistic"
    config.write_text(json.dumps(settings))
    assert saved_fingerprint(str(world)) == with_staples.fingerprint
    settings["custom_species"][0]["envelope"] = {"temp_annual": [145, None]}
    config.write_text(json.dumps(settings))
    impossible = read_world(str(world))
    unavailable = build_ground(impossible, fixture.SEED)
    measure(impossible, unavailable)
    assert saved_fingerprint(str(world)) == unavailable.fingerprint != with_staples.fingerprint
    assert unavailable.evidence["authored_staples"][0]["parcels"] == 0


def test_a_rain_change_cannot_resume_an_old_checkpoint_or_accept_its_run(world):
    world = str(world)
    lh.run_history(world, {"span": 100}, write_chronicle=False)
    assert lh.history_status(world)["stale"] == []
    calls = []
    with pytest.raises(Stopped):
        lh.run_history(world, {"span": 100}, stop=lambda: calls.append(1) or len(calls) > 60,
                       write_chronicle=False)
    assert Path(world, lh.CHECKPOINT_FILE).is_file()
    path = Path(world, "world_data.npz")
    with np.load(path) as data:
        arrays = dict(data)
    arrays["precip_annual"] *= .2
    np.savez_compressed(path, **arrays)
    assert lh.history_status(world)["stale"] == ["world"]
    from world.historical_state import capture_run
    with pytest.raises(ValueError, match="older world data"):
        capture_run(world)
    lh.run_history(world, {"span": 100}, write_chronicle=False)
    run = json.loads(Path(world, lh.RUN_FILE).read_text())
    assert run["resumed_from"] is None and run["fingerprint_version"] == FINGERPRINT_VERSION
    assert lh.history_status(world)["stale"] == []


def test_the_archive_fields_are_read_once_while_unchanged_and_handed_out_as_copies(world, monkeypatch):
    """A lore save reads the history fields of an archive it does not change:
    they are kept by its file stamp, each reader given arrays of its own."""
    import world.history_ground as ground
    ground._FIELDS.clear()
    opened = []
    real = np.load
    import sys

    def load(*args, **kwargs):
        if sys._getframe(1).f_code.co_name == "_saved_fields":
            opened.append(args[0])
        return real(*args, **kwargs)
    monkeypatch.setattr(ground.np, "load", load)
    first = read_world(str(world))["arrays"]
    first["land"][...] = False
    again = read_world(str(world))["arrays"]
    assert len(opened) == 1 and again["land"].any()
    archive = Path(world) / "world_data.npz"
    stamp = os.stat(archive).st_mtime_ns
    os.utime(archive, ns=(stamp + 10_000_000, stamp + 10_000_000))
    read_world(str(world))
    assert len(opened) == 2
