"""A renamed sea or lake is renamed everywhere it is listed.

Seas, enclosed waters and lakes are named twice in a saved world: by
feature id (``names.oceans.O2``) and as sites (``names.ocean_sites[1]``) that
the gazetteer, the atlas and the map labels read. A rename reached the first
and not the second, so a renamed gulf kept its old title in its dossier."""
from __future__ import annotations

import copy

from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
from world.lore_override import (reapply_to_world, save_generated_lore,
                                 save_generated_names, save_lore_overrides)
from world.manifest import atomic_write_json, read_json
from world.name_continuity import sync_site_names


def _names():
    return {
        "world": "Test",
        "cities": {"C1": "Copper"},
        "oceans": {"O1": "The Grey Sea", "O2": "Ryushima Gulf"},
        "ocean_sites": [{"row": 1, "col": 1, "name": "The Grey Sea"},
                        {"row": 2, "col": 2, "name": "Ryushima Gulf"}],
        "waters": {"W1": "Kelp Bay"},
        "water_sites": [{"row": 3, "col": 3, "name": "Kelp Bay", "kind": "bay"}],
        "lakes": {"K1": "Longmere"},
        "lake_sites": [{"row": 4, "col": 4, "name": "Longmere", "area_km2": 900.0}],
    }


def _world(tmp_path, monkeypatch):
    raw = _names()
    lore = {"world_name": "Test",
            "story_hooks": [{"title": "Sail", "synopsis": "Sail Ryushima Gulf to Longmere."}]}
    save_generated_names(str(tmp_path), raw)
    save_generated_lore(str(tmp_path), lore, generated_names=raw, names_used=raw)
    atomic_write_json(str(tmp_path / "world_summary.json"), {"names": raw, "lore": lore})
    monkeypatch.setattr("world.codex.build_codex_vault", lambda *args: None)
    monkeypatch.setattr("world.handbook.build_handbooks", lambda *args: None)
    return tmp_path


def test_renamed_seas_waters_and_lakes_rename_their_sites(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch)
    save_lore_overrides(str(world), {"renames": {
        "oceans": {"O2": "Dragonmouth Bay"},
        "waters": {"W1": "Weed Bay"},
        "lakes": {"K1": "Stillwater"},
    }})
    result = reapply_to_world(str(world))
    names = read_json(str(world / "world_summary.json"))["names"]
    assert [site["name"] for site in names["ocean_sites"]] == ["The Grey Sea", "Dragonmouth Bay"]
    assert names["water_sites"][0]["name"] == "Weed Bay"
    assert names["lake_sites"][0] == {"row": 4, "col": 4, "name": "Stillwater", "area_km2": 900.0}
    assert result["story_hooks"][0]["synopsis"] == "Sail Dragonmouth Bay to Stillwater."

    # The gazetteer titles and finds them by their new names.
    assert build_gazetteer_entry(str(world), "oceans:O2")["name"] == "Dragonmouth Bay"
    assert build_gazetteer_entry(str(world), "lakes:K1")["name"] == "Stillwater"
    index = {row["id"]: row["name"] for row in build_gazetteer_index(str(world))["entries"]}
    assert index["oceans:O2"] == "Dragonmouth Bay" and index["lakes:K1"] == "Stillwater"

    # Renaming again follows; applying twice changes nothing.
    save_lore_overrides(str(world), {"renames": {"oceans": {"O2": "The Dragon's Mouth"}}})
    reapply_to_world(str(world))
    once = read_json(str(world / "world_summary.json"))["names"]
    assert once["ocean_sites"][1]["name"] == "The Dragon's Mouth"
    reapply_to_world(str(world))
    assert read_json(str(world / "world_summary.json"))["names"] == once


def test_sites_already_in_step_are_left_exactly_as_they_are():
    names = _names()
    before = copy.deepcopy(names)
    sync_site_names(names)
    assert names == before
    # A site without a matching feature id is left alone too.
    names["lake_sites"].append({"row": 5, "col": 5, "name": "Unlisted"})
    sync_site_names(names)
    assert names["lake_sites"][-1]["name"] == "Unlisted"


def test_renaming_back_or_lifting_the_rename_restores_the_site(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch)
    pristine = read_json(str(world / "world_summary.json"))["names"]
    save_lore_overrides(str(world), {"renames": {"oceans": {"O2": "Dragonmouth Bay"},
                                                 "lakes": {"K1": "Stillwater"}}})
    reapply_to_world(str(world))
    save_lore_overrides(str(world), {"renames": {"oceans": {"O2": "Ryushima Gulf"},
                                                 "lakes": {"K1": "Longmere"}}})
    reapply_to_world(str(world))
    names = read_json(str(world / "world_summary.json"))["names"]
    for listing in ("ocean_sites", "water_sites", "lake_sites"):
        assert names[listing] == pristine[listing]
    assert build_gazetteer_entry(str(world), "oceans:O2")["name"] == "Ryushima Gulf"
