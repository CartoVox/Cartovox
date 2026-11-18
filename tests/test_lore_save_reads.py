"""What a lore save keeps between its writes and its reads, and when each
kept thing is read afresh. Every shortcut answers as the long way would."""

from __future__ import annotations

import copy
import gc
import json
import os

import numpy as np
import pytest

from world import allocator, manifest, obsidian_kit, population
from world.calendar_designer import cultures
from world.codex import _write_lore
from world.lore_override import _apply_renames, _renamable
from world.lore_scope import _FAITH_NAMES, world_faith_names


def _summary():
    return {"names": {"cultures": {"C1": "Aru", "C2": "Belk"}, "languages": {"C1": "norse"},
                      "cities": {"C1": "Highport", "C2": "Eastwatch"}, "realms": {"C1": "Vale"},
                      "world": "Ys"},
            "cradles": [{"lat": 10.5, "lon": 20.0}, {"lat": -3.0, "lon": 4.0}],
            "planet": {"radius_km": 6100.0}, "towns": [{"lat": 1.0, "lon": 2.0}]}


def _write(path, data):
    manifest.atomic_write_json_if_changed(str(path), data)
    obsidian_kit.document_written(str(path), data)


def test_a_written_part_is_what_a_parse_of_the_file_gives_until_the_file_changes(tmp_path):
    path = tmp_path / "world_summary.json"
    summary = _summary()
    _write(path, summary)
    part = obsidian_kit.written_part(str(path))
    assert part == obsidian_kit.summary_part(json.loads(path.read_text()))
    # A copy: the caller may change it.
    part["names"]["cities"]["C1"] = "Elsewhere"
    assert obsidian_kit.written_part(str(path))["names"]["cities"]["C1"] == "Highport"
    # Another writer, who says nothing: the part is not trusted.
    other = _summary()
    other["names"]["cities"]["C1"] = "Lowport"
    path.write_text(json.dumps(other), encoding="utf-8")
    assert obsidian_kit.written_part(str(path)) is None


def test_cultures_read_from_the_written_part_as_from_the_file(tmp_path):
    path = tmp_path / "world_summary.json"
    _write(path, _summary())
    from_part = cultures(str(tmp_path))
    obsidian_kit._WRITTEN.clear()
    assert cultures(str(tmp_path)) == from_part
    assert [row["hearth"] for row in from_part] == ["Highport", "Eastwatch"]
    # A summary rewritten behind the writer's back is read from the file.
    changed = _summary()
    changed["names"]["cities"]["C2"] = "Westwatch"
    _write(path, _summary())
    path.write_text(json.dumps(changed), encoding="utf-8")
    assert [row["hearth"] for row in cultures(str(tmp_path))] == ["Highport", "Westwatch"]


def test_faith_names_read_from_the_written_lore_as_from_the_file(tmp_path):
    path = tmp_path / "world_lore.json"
    lore = {"religions": [{"id": "f1", "name": "The Tide"}, {"id": "f2", "name": "Faith question 3"},
                          "not a row", {"id": "f3", "name": "ash path"}, {"id": "f4"}]}
    _write(path, lore)
    _FAITH_NAMES.clear()
    from_part = world_faith_names(str(tmp_path))
    _FAITH_NAMES.clear()
    obsidian_kit._WRITTEN.clear()
    assert world_faith_names(str(tmp_path)) == from_part == ["ash path", "The Tide"]


def test_text_written_again_is_compared_with_what_was_written_not_read_back(tmp_path, monkeypatch):
    path = tmp_path / "big.json"
    text = "x" * (manifest.LAST_WRITTEN_MIN_CHARS + 10)
    assert manifest.atomic_write_text_if_changed(str(path), text)
    stamp = os.stat(path).st_mtime_ns, os.stat(path).st_ino
    reads = []
    monkeypatch.setattr(manifest, "read_text", lambda p: reads.append(p) or open(p).read())
    # The same text: nothing is written.
    assert not manifest.atomic_write_text_if_changed(str(path), text)
    assert (os.stat(path).st_mtime_ns, os.stat(path).st_ino) == stamp
    # Other text: written without reading the file back.
    assert manifest.atomic_write_text_if_changed(str(path), text + "y")
    assert reads == [] and path.read_text() == text + "y"
    # A file changed by someone else is read before it is compared.
    path.write_text(text, encoding="utf-8")
    assert not manifest.atomic_write_text_if_changed(str(path), text)
    assert reads == [str(path)]


def test_the_vault_lore_is_written_as_json_dump_wrote_it_and_left_when_it_holds_that(tmp_path):
    path = tmp_path / "world_lore.json"
    lore = {"world_name": "Ys — the drowned", "realms": [{"name": "Vale"}]}
    _write_lore(str(path), lore)
    assert path.read_text(encoding="utf-8") == json.dumps(lore, indent=2)
    stamp = os.stat(path).st_ino, os.stat(path).st_mtime_ns
    _write_lore(str(path), copy.deepcopy(lore))
    assert (os.stat(path).st_ino, os.stat(path).st_mtime_ns) == stamp
    lore["realms"][0]["name"] = "Dale"
    _write_lore(str(path), lore)
    assert json.loads(path.read_text(encoding="utf-8")) == lore


def test_renames_on_a_renamable_copy_leave_the_registry_as_it_was():
    lore = {"realms": [{"id": "realm_1", "name": "Vale", "capital": "Highport"}],
            "cultures": [], "places_of_power": [], "religions": [], "world_name": "Ys"}
    names = {"world": "Ys", "cities": {"C1": "Highport"}, "realms": {"C1": "Vale"},
             "rivers": {"r1": "Long Water"}, "etymology": {"cities": {"C1": {"stem": "High"}}}}
    renames = {"world": "Yr", "cities": {"C1": "Saltmere"}, "realms": {"realm_1": "Dale"},
               "rivers": {"r1": "Short Water"}}
    held = copy.deepcopy(names)
    assert _apply_renames(lore, _renamable(names), renames) == _apply_renames(
        lore, copy.deepcopy(names), renames)
    assert names == held
    assert _renamable(None) is None


def test_the_collector_pause_nests_and_restores_what_it_found():
    assert gc.isenabled()
    with allocator.collection_paused():
        assert not gc.isenabled()
        with allocator.collection_paused():
            assert not gc.isenabled()
        assert not gc.isenabled()
    assert gc.isenabled()
    gc.disable()
    try:
        with allocator.collection_paused():
            pass
        assert not gc.isenabled()
    finally:
        gc.enable()
    with pytest.raises(RuntimeError):
        with allocator.collection_paused():
            raise RuntimeError("a failed save")
    assert gc.isenabled()


@pytest.fixture()
def ground_world(tmp_path, monkeypatch):
    """A world whose ground the population reference is read from, with the
    ground reading and the residents counted rather than grown."""
    np.savez(tmp_path / "world_data.npz", land=np.ones((2, 4), bool), realm=np.zeros((2, 4), np.int32))
    (tmp_path / "transport_source.json").write_text("{}", encoding="utf-8")
    (tmp_path / "world_config.json").write_text(json.dumps({"seed": 7}), encoding="utf-8")
    reads = []

    def read_world(world_dir, *, summary=None, lore=None, **_):
        reads.append(world_dir)
        return {"arrays": {}, "summary": summary, "lore": lore, "seed": 7, "routes": [],
                "growing_season_weights": None}

    monkeypatch.setattr("world.history_ground.read_world", read_world)
    monkeypatch.setattr(population, "world_reference",
                        lambda state, provinces=None: {"towns": len(state["summary"]["towns"]),
                                                       "realms": [r["name"] for r in state["lore"]["realms"]]})
    monkeypatch.setattr("world.decision_maps.season_weights_for", lambda world_dir: None)
    population._REFERENCES.clear()
    population._QUICK.clear()
    summary = {"towns": [{"row": 0, "col": 0, "lat": 45.0, "lon": -90.0, "suitability": 1.0}],
               "planet": {"radius_km": 6100.0}}
    lore = {"realms": [{"id": "realm_1", "name": "Vale", "provenance": {"realm_owner_id": 0}}]}
    yield tmp_path, summary, lore, reads
    population._REFERENCES.clear()
    population._QUICK.clear()


def test_a_kept_reference_is_handed_back_without_reading_the_ground(ground_world):
    root, summary, lore, reads = ground_world
    first = population.saved_reference(str(root), summary, lore)
    again = population.saved_reference(str(root), copy.deepcopy(summary), copy.deepcopy(lore))
    assert again == first and len(reads) == 1
    # Each caller has its own copy.
    again["towns"] = 99
    assert population.saved_reference(str(root), summary, lore) == first


@pytest.mark.parametrize("change", ["towns", "owners", "planet", "archive", "seed"])
def test_a_reference_is_read_again_when_what_it_is_made_from_changes(ground_world, change):
    root, summary, lore, reads = ground_world
    population.saved_reference(str(root), summary, lore)
    summary, lore = copy.deepcopy(summary), copy.deepcopy(lore)
    if change == "towns":
        summary["towns"].append({"row": 1, "col": 2, "lat": -45.0, "lon": 0.0, "suitability": 0.5})
    elif change == "owners":
        lore["realms"][0]["id"] = "realm_9"
    elif change == "planet":
        summary["planet"]["radius_km"] = 3000.0
    elif change == "archive":
        np.savez(root / "world_data.npz", land=np.ones((2, 4), bool), realm=np.ones((2, 4), np.int32))
    else:
        (root / "world_config.json").write_text(json.dumps({"seed": 8}), encoding="utf-8")
    population.saved_reference(str(root), summary, lore)
    assert len(reads) == 2
