"""UW-1 phase 3: author Underworld edits reach every reader."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_underworld_edits import _box, _saved_world  # noqa: E402
from test_region_maps import small_levels  # noqa: E402,F401

from world import (  # noqa: E402
    continent_gazetteer, continent_places, gazetteer, kml_export, lore_map,
    omni_search, region_gazetteer, region_peoples, search_index, underworld,
    underworld_edits as ue, vector_map,
)


def _edited_world(root: Path) -> Path:
    world = _saved_world(root)
    base, _grids = underworld.world_underworld(str(world))
    c1 = next(row for row in base["caverns"] if row["id"] == "C1")
    c2 = next(row for row in base["caverns"] if row["id"] == "C2")
    ue.write(str(world), {"revision": 0, "edits": [
        {"id": "e_rename", "tier": 1, "kind": "rename", "target_id": "C1",
         "name": "The Author Hall"},
        {"id": "e_erase", "tier": 1, "kind": "erase_cavern",
         "polygon": _box(c2["lat"], c2["lon"], 2, 2)},
        {"id": "e_cave", "tier": 1, "kind": "add_cavern", "cavern_kind": "rift_chasm",
         "name": "The Painted Cave", "polygon": _box(0, 0, 10, 10)},
        {"id": "e_portal", "tier": 1, "kind": "place_portal", "portal_kind": "cenote",
         "name": "The Green Well", "lat": -3.75, "lon": 3.75},
    ]})
    return world


def test_author_names_reach_gazetteer_dossiers_search_lore_map_kml_and_vector(tmp_path):
    world = _edited_world(tmp_path)
    names = ("The Author Hall", "The Painted Cave", "The Green Well")
    gone = "The Eastmere Furnace"
    index = gazetteer.build_gazetteer_index(str(world))
    by_name = {row["name"]: row for row in index["entries"]}
    for name in names:
        assert name in by_name
    assert gone not in by_name
    for gid in ("underworld:e_cave", "underworld:e_portal"):
        dossier = gazetteer.build_gazetteer_entry(str(world), gid)
        assert dossier["name"] in names
    overlay = lore_map.build_lore_overlay(str(world))
    overlay_names = {row["name"] for row in overlay["features"]}
    assert set(names) <= overlay_names and gone not in overlay_names
    portal = next(row for row in overlay["features"]
                  if row.get("gazetteer_id") == "underworld:e_portal")
    assert portal["name"] == "The Green Well" and portal["category"] == "underworld_portals"
    assert any(row.get("gazetteer_id") == "underworld:e_cave" for row in overlay["features"])
    kml = kml_export.places_kml(str(world))["kml"]
    for name in names:
        assert name in kml
    assert gone not in kml
    svg = vector_map.to_svg(vector_map.build_vector_map(str(world)))
    for name in names:
        assert name in svg
    assert gone not in svg
    from studio_routes.world_exports import _features_document
    gis = _features_document(str(world))
    gis_names = {str((row.get("properties") or {}).get("name")) for row in gis["features"]}
    assert set(names) <= gis_names and gone not in gis_names
    world_records = search_index.build_world_records(str(world), world.name)
    record_names = {row["title"] for row in world_records}
    assert set(names) <= record_names and gone not in record_names
    omni_search.forget(str(world))
    for name in names:
        assert any(row["title"] == name for row in omni_search.search(str(world), name)["results"])
    assert not omni_search.search(str(world), gone)["results"]
    from world.place_finder import catalog
    finder_names = {row["name"] for row in catalog(str(world))["entries"]}
    assert set(names) <= finder_names and gone not in finder_names


def test_search_index_invalidates_when_the_underworld_edits_are_saved(tmp_path):
    from studio_routes.world_mutations import dispatch_world_mutation_route
    from world import manager
    world = _saved_world(tmp_path / "worlds")
    root = str(world.parent)
    # A first search index file exists, then the route replaces the edits.
    index = manager.rebuild_search_index(root)
    assert index["world_count"] >= 1
    saved = dispatch_world_mutation_route(
        "PUT", f"/api/worlds/{world.name}/underworld-edits",
        body={"revision": 0, "edits": [{
            "id": "saved_cave", "tier": 1, "kind": "add_cavern",
            "cavern_kind": "mega_cavern", "name": "The Saved Vault",
            "polygon": _box(0, 0, 10, 10)}]}, worlds_root=root)
    assert saved.status == 200
    assert not (Path(root) / "search_index.json").exists()
    manager.rebuild_search_index(root)
    # Search in the rebuilt library finds the author place.
    from world.search_index import search
    from world.manager import read_json
    rebuilt = read_json(str(Path(root) / "search_index.json"), {})
    results = search(rebuilt, "saved vault")
    assert any(row["title"] == "The Saved Vault" for row in results["results"])


def test_underworld_journeys_use_author_portals_and_tunnels_and_survive_cached_context(tmp_path):
    from professionalization_world import build_professionalization_world
    from world.travel import RoutingContext, solve_travel_route
    world = build_professionalization_world(tmp_path)
    def centre(row, col):
        return {"lat": round(90 - (row + 0.5) * 7.5, 4),
                "lon": round(-180 + (col + 0.5) * 7.5, 4)}
    a, b = centre(12, 8), centre(12, 28)
    ue.write(str(world), {"revision": 0, "edits": [
        {"id": "p_west", "tier": 1, "kind": "place_portal", "portal_kind": "cenote",
         "name": "West Well", "lat": a["lat"], "lon": a["lon"]},
        {"id": "p_east", "tier": 1, "kind": "place_portal", "portal_kind": "mine",
         "name": "East Shaft", "lat": b["lat"], "lon": b["lon"]},
        {"id": "t_long", "tier": 1, "kind": "add_tunnel", "name": "The Long Road",
         "points": [a, b]},
    ]})
    context = RoutingContext(str(world))
    route = solve_travel_route(str(world), "C1", "s1", "underworld",
                               alternatives=False, context=context)
    assert [row["name"] for row in route["underworld"]["passes"]] == [
        "West Well", "East Shaft"]
    # Erasing the tunnel closes the route, even on the kept RoutingContext.
    doc = ue.read(str(world))
    doc["edits"].append({"id": "t_gone", "tier": 1, "kind": "erase_tunnel",
                         "points": [a, b]})
    ue.write(str(world), {"revision": doc["revision"], "edits": doc["edits"]})
    with pytest.raises(ValueError, match="No Underworld passage"):
        solve_travel_route(str(world), "C1", "s1", "underworld",
                           alternatives=False, context=context)


def test_region_map_from_the_world_shows_author_underworld_places(tmp_path, small_levels):
    from test_region_peoples import _settled_world
    world, rid = _settled_world(tmp_path)
    region_peoples.build(str(world), rid, "standard")
    before = region_gazetteer.feature_list(str(world), rid, query="painted")
    assert not before["features"]
    ue.write(str(world), {"revision": 0, "edits": [
        {"id": "r_cave", "tier": 1, "kind": "add_cavern", "cavern_kind": "mega_cavern",
         "name": "The Painted Cave", "polygon": _box(2.0, 179.0, 2.0, 2.0)},
        {"id": "r_portal", "tier": 1, "kind": "place_portal", "portal_kind": "cenote",
         "name": "The Green Well", "lat": 2.25, "lon": 179.5},
    ]})
    found = region_gazetteer.feature_list(str(world), rid, query="painted")
    assert any(row["name"] == "The Painted Cave" for row in found["features"])
    portal = region_gazetteer.feature_list(str(world), rid, query="green well")["features"]
    assert any(row["name"] == "The Green Well" for row in portal)
    record = region_peoples.read(str(world), rid, "standard")
    labels = record["labels"]["labels"] + list(record["labels"].get("dropped", ()))
    assert any(label.get("feature", "").startswith("underworld_")
               for label in labels)
    feature = next(row for row in found["features"] if row["name"] == "The Painted Cave")
    card = region_gazetteer.dossier(str(world), rid, feature["id"])
    assert card["name"] == "The Painted Cave"


def test_no_edits_file_leaves_neutral_outputs_byte_identical(tmp_path):
    """A world without an edits file keeps the hash of every phase-2 reader
    output; adding an empty edits file also stays neutral."""
    world = _saved_world(tmp_path / "neutral")
    lore_map.build_lore_overlay(str(world))
    def outputs(path):
        index = gazetteer.build_gazetteer_index(str(path))
        overlay = lore_map.build_lore_overlay(str(path))
        return {
            "gazetteer": hashlib.sha256(json.dumps(index, sort_keys=True).encode()).hexdigest(),
            "lore": hashlib.sha256(json.dumps(overlay, sort_keys=True).encode()).hexdigest(),
            "kml": hashlib.sha256(kml_export.places_kml(str(path))["kml"].encode()).hexdigest(),
            "vector": hashlib.sha256(vector_map.to_svg(vector_map.build_vector_map(str(path))).encode()).hexdigest(),
        }
    first = outputs(world)
    assert not (world / ue.FILE).exists()
    # No edits file was written by any reader and all output hashes stand.
    assert outputs(world) == first
    ue.write(str(world), {"revision": 0, "edits": []})
    assert outputs(world) == first
