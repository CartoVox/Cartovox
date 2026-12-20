"""Unit and API tests for B14 Direct vector editing of borders, coasts, rivers, roads and sea lanes."""

from __future__ import annotations

import json
import os
import pytest

from studio_routes.world_mutations import patch_vector_edits
from studio_routes.world_read import get_vector_edits
from world import manifest as world_manifest
from world import vector_edits as ve


def _seed_world(tmp_path) -> str:
    world_dir = str(tmp_path / "vec_world")
    os.makedirs(world_dir, exist_ok=True)
    with open(os.path.join(world_dir, "world_config.json"), "w", encoding="utf-8") as fh:
        json.dump({"name": "Arden", "radius_km": 6371.0}, fh)
    with open(os.path.join(world_dir, "world_lore.json"), "w", encoding="utf-8") as fh:
        json.dump({
            "realms": [
                {
                    "id": "r1",
                    "name": "Duchy of Vale",
                    "population": 100000,
                    "ring": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
                },
            ],
            "settlements": [
                {"id": "s1", "name": "Valehold", "lon": 5.0, "lat": 5.0, "population": 40000},
                {"id": "s2", "name": "Eastgate", "lon": 15.0, "lat": 5.0, "population": 60000},
            ],
            "rivers": [
                {"id": "riv1", "name": "Silverwater", "points": [[12.0, -2.0], [12.0, 12.0]]},
            ],
            "mountain_ranges": [
                {"id": "m1", "name": "Ironspine Crest", "points": [[-2.0, 12.0], [16.0, 12.0]]},
            ],
            "roads": [
                {"id": "rd1", "name": "King's Road", "points": [[5.0, 5.0], [15.0, 5.0]]},
            ],
            "sea_lanes": [
                {"id": "sl1", "name": "Amber Passage", "points": [[-10.0, -5.0], [0.0, -5.0], [10.0, -8.0]]},
            ],
        }, fh)
    with open(os.path.join(world_dir, "provinces.json"), "w", encoding="utf-8") as fh:
        json.dump({
            "provinces": [
                {"id": "p1", "name": "North March", "population": 30000,
                 "ring": [[0.0, 5.0], [10.0, 5.0], [10.0, 10.0], [0.0, 10.0]]},
            ],
        }, fh)
    return world_dir


def test_vector_edits_bezier_snapping_area_pop_undo_and_rebuild_policy(tmp_path):
    world_dir = _seed_world(tmp_path)

    # Initial read has realm border, province border, river, road, sea lane + snap guides.
    read_resp = get_vector_edits("vec_world", world_dir, {}, {})
    assert read_resp.status == 200
    body = read_resp.body
    kinds = {f["kind"] for f in body["features"]}
    assert {"realm_border", "province_border", "river", "road", "sea_lane"}.issubset(kinds)
    assert body["needs_rebuild"] is False
    assert "no world rebuild" in body["rebuild_notice"].lower()

    realm = next(f for f in body["features"] if f["id"] == "realm:r1")
    assert len(realm["handles"]) == 4
    orig_area = realm["area_km2"]
    orig_pop = realm["population"]
    assert orig_area > 0

    # Drag east edge near Silverwater river (lon=12) and north edge near Ironspine Crest (lat=12)
    # with snap=True -> snaps to river & mountain crest AND expands area/population!
    expanded_nodes = [[0.0, 0.0], [11.6, 0.0], [11.7, 11.6], [0.0, 11.7]]
    save_resp = patch_vector_edits("vec_world", world_dir, {
        "action": "save",
        "id": "realm:r1",
        "kind": "realm_border",
        "name": "Duchy of Vale",
        "nodes": expanded_nodes,
        "snap": True,
        "snap_threshold_deg": 1.0,
    }, {})
    assert save_resp.status == 200
    saved = save_resp.body
    # Border edit requires NO rebuild!
    assert saved["needs_rebuild"] is False
    assert saved["can_undo"] is True
    assert any(s["kind"] == "river" for s in saved["snapped"])
    assert any(s["kind"] == "mountain_crest" for s in saved["snapped"])

    realm_after = next(f for f in saved["features"] if f["id"] == "realm:r1")
    # Snapped east node landed directly on lon=12.0 (Silverwater).
    assert realm_after["nodes"][1][0] == pytest.approx(12.0, abs=1e-3)
    assert realm_after["area_km2"] > orig_area
    assert realm_after["population"] > orig_pop

    # Undo rolls back cleanly; Redo restores it.
    undo_resp = patch_vector_edits("vec_world", world_dir, {"action": "undo"}, {})
    assert undo_resp.status == 200
    realm_undone = next(f for f in undo_resp.body["features"] if f["id"] == "realm:r1")
    assert realm_undone["area_km2"] == pytest.approx(orig_area, abs=0.5)
    assert undo_resp.body["can_redo"] is True

    redo_resp = patch_vector_edits("vec_world", world_dir, {"action": "redo"}, {})
    assert redo_resp.status == 200
    realm_redone = next(f for f in redo_resp.body["features"] if f["id"] == "realm:r1")
    assert realm_redone["area_km2"] > orig_area

    # Editing a river explicitly flags rebuild needed and explains why.
    riv_resp = patch_vector_edits("vec_world", world_dir, {
        "action": "save",
        "id": "river:riv1",
        "kind": "river",
        "name": "Silverwater",
        "nodes": [[12.5, -2.0], [13.0, 5.0], [12.5, 12.0]],
    }, {})
    assert riv_resp.status == 200
    assert riv_resp.body["needs_rebuild"] is True
    assert "rebuild" in riv_resp.body["rebuild_notice"].lower()
    assert "river" in riv_resp.body["rebuild_notice"].lower()


def test_vector_edits_follow_the_place_across_rebuilds(tmp_path):
    world_dir = _seed_world(tmp_path)
    assert ve.EDITS_FILE in world_manifest.AUTHORITATIVE_FILES

    # Save an edit for Duchy of Vale under id realm:r1.
    ve.update_vectors(world_dir, {
        "action": "save",
        "id": "realm:r1",
        "kind": "realm_border",
        "name": "Duchy of Vale",
        "nodes": [[0.0, 0.0], [18.0, 0.0], [18.0, 10.0], [0.0, 10.0]],
    })

    # Simulate a world rebuild that re-numbered realm r1 -> r99 while keeping the place name.
    lore_path = os.path.join(world_dir, "world_lore.json")
    with open(lore_path, "r", encoding="utf-8") as fh:
        lore = json.load(fh)
    lore["realms"][0]["id"] = "r99"
    with open(lore_path, "w", encoding="utf-8") as fh:
        json.dump(lore, fh)

    after = ve.read_vectors(world_dir)
    realm = next(f for f in after["features"] if f["id"] == "realm:r99")
    assert realm["edited"] is True
    assert realm["nodes"][1][0] == pytest.approx(18.0, abs=1e-3)


def test_mountain_crest_guides_follow_the_ridge_skeleton(tmp_path):
    """Crest guides are the solved ridge centerlines, not one zigzag joining
    the first and last high cell of every row across the whole map."""
    world_dir = _seed_world(tmp_path)
    with open(os.path.join(world_dir, "ridge_skeleton.json"), "w", encoding="utf-8") as fh:
        json.dump({"systems": [
            {"id": 2, "length_km": 300.0, "centerlines": [[[40.0, 10.0], [41.0, 11.0]]]},
            {"id": 1, "length_km": 900.0, "centerlines": [[[20.0, 5.0], [21.0, 6.0], [22.0, 6.5]], [[9.0, 9.0]]]},
        ]}, fh)
    guides = ve._ridge_crest_guides(world_dir)
    assert [g["id"] for g in guides] == ["crest:ridge-1-1", "crest:ridge-2-1"]
    assert guides[0]["points"] == [[20.0, 5.0], [21.0, 6.0], [22.0, 6.5]]
    assert {g["name"] for g in guides} == {"Mountain crest"}
    assert ve._ridge_crest_guides(world_dir, max_points=4) == guides[:1]
    body = get_vector_edits("vec_world", world_dir, {}, {}).body
    ids = {g["id"] for g in body["snap_guides"]}
    assert {"crest:ridge-1-1", "crest:m1"} <= ids and "crest:highlands" not in ids


def test_made_up_names_arrive_as_messages_and_say_themselves_in_german(tmp_path):
    """The editor's own names ("River 2") and layer labels ("[realm border]")
    stayed English in German (20 Dec). A made-up name arrives as its message;
    an author's name arrives without one; the option reads in German."""
    from tests.node_helpers import WEB, run_commonjs

    world_dir = _seed_world(tmp_path)
    lore_path = os.path.join(world_dir, "world_lore.json")
    with open(lore_path, encoding="utf-8") as fh:
        lore = json.load(fh)
    lore["rivers"].append({"id": "riv2", "points": [[1.0, 1.0], [2.0, 2.0]]})
    with open(lore_path, "w", encoding="utf-8") as fh:
        json.dump(lore, fh)
    features = get_vector_edits("vec_world", world_dir, {}, {}).body["features"]
    unnamed = next(f for f in features if f["id"] == "river:riv2")
    assert unnamed["name"] == "River 2"
    assert unnamed["name_i18n"] == {"key": "River {number}", "values": {"number": 2}}
    assert all("name_i18n" not in f for f in features if f["id"] in ("river:riv1", "realm:r1"))

    with open(WEB / "locales" / "de.json", encoding="utf-8") as fh:
        catalog = json.load(fh)
    messages = catalog.get("messages", catalog)
    keys = ("Realm border", "Province border", "Coast", "River", "Road", "Sea lane",
            "River {number}", "Coastline {number}", "Province {number}", "Road {number}",
            "Sea lane {number}", "Realm {number}", "Mountain crest {number}", "{kind} · {name}")
    for key in keys:
        assert key in messages, key
    messages = {key: messages[key] for key in keys}
    labels = run_commonjs(WEB / "vector-editor.js", f"""
      const messages = {json.dumps(messages)};
      globalThis.AtlasInterfaceLanguage = {{ t: (key, values = {{}}) =>
        (messages[key] ?? key).replace(/\\{{(\\w+)\\}}/g, (m, n) => (n in values ? String(values[n]) : m)) }};
      return [api.featureOptionLabel({json.dumps(unnamed)}),
              api.featureOptionLabel({{ kind: 'realm_border', name: 'Duchy of Vale', edited: true }})];
    """)
    assert labels == ["Fluss · Fluss 2", "Reichsgrenze · Duchy of Vale *"]
