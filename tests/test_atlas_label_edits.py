"""The plate's key tells the truth, capitals always appear, and the author's
lettering edits are kept, applied and carried through a rebuild."""

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pytest

from world import atlas, atlas_key, atlas_label_edits as edits
from world import labels as atlas_labels
from world.config import CONFIG
from world.sphere import Grid


# --------------------------------------------------------------------------
# The order names claim room in
# --------------------------------------------------------------------------

def test_default_order_puts_capitals_then_realms_then_regions_then_towns():
    order = edits.pass_order({})
    assert order[:3] == ["capital", "realm", "region"]
    assert order.index("city") < order.index("town") < order.index("river")
    assert order[-1] == "lane"


def test_priority_moves_a_category_past_its_neighbour_but_never_before_capitals():
    lowered = edits.pass_order({"continent": {"priority": "lower"}})
    assert lowered.index("continent") > lowered.index("city")
    raised = edits.pass_order({"region": {"priority": "higher"}})
    assert raised[:3] == ["capital", "region", "realm"]
    assert edits.pass_order({"capital": {"priority": "lower"}})[0] == "capital"


# --------------------------------------------------------------------------
# The key: only what is visibly painted
# --------------------------------------------------------------------------

def test_key_omits_specks_and_places_whose_ground_is_out_of_frame():
    fid = np.zeros((40, 100), dtype=np.int16)
    fid[5:15, 10:30] = 3          # a fungal wood, 200 cells
    fid[30, 80] = 3               # one stray cell of it
    fid[20, 50] = 7               # a speck of glass waste
    regions = [{"fantasy_id": 3, "lat": 0.0, "lon": 0.0, "name": "Fungal forest"},
               {"fantasy_id": 7, "lat": 0.0, "lon": 0.0, "name": "Glass waste"}]
    anchors = {0: (10.0, 20.0), 1: (20.0, 50.0)}
    rows = atlas_key.plate_key(regions, {"P1": "The Gloamwood", "P2": "The Shardfield"}, fid,
                               lambda region: anchors[regions.index(region)],
                               {3: "Fungal forest", 7: "Glass waste"},
                               atlas_key.min_patch_cells(fid.shape[1]))
    assert [(row["label"], row["ref"], row["count"]) for row in rows] == [
        ("The Gloamwood", "powers:P1", 1)]
    patch = rows[0]["patches"][0]
    assert patch["rows"] == (5, 15) and patch["cols"] == (10, 30)


def test_key_counts_patches_and_falls_back_to_the_kind_without_a_place():
    fid = np.zeros((40, 100), dtype=np.int16)
    fid[2:8, 2:8] = 4
    fid[30:36, 60:70] = 4
    rows = atlas_key.plate_key([], {}, fid, lambda region: (0, 0), {4: "Silverwood"}, 4)
    assert rows == [dict(rows[0], label="Silverwood", ref=None, count=2)]
    record = atlas_key.key_record(rows[0], lambda r, c: (c * 2.0, r * 2.0), (1, 2, 3))
    assert record["count"] == 2 and record["colour"] == [1, 2, 3]
    assert record["areas"][0] == [120.0, 60.0, 140.0, 72.0]


def test_key_drops_ground_the_projection_draws_as_a_hairline():
    """Re-audit 2, #14: the Equal Earth world plate keyed a polar place whose
    ground was an 8-pixel sliver along the top of the map, "1 area shown"."""
    fid = np.zeros((40, 100), dtype=np.int16)
    fid[0:4, 20:60] = 9          # near the pole: wide, and squeezed flat as drawn
    fid[20:30, 40:50] = 4        # mid-latitude: drawn as it is
    rows = atlas_key.plate_key([], {}, fid, lambda region: (0, 0),
                               {4: "Silverwood", 9: "Drowned ruins"}, 4)
    assert [row["label"] for row in rows] == ["Silverwood", "Drowned ruins"]

    def squeezed(row, col):
        # 10 px a cell, but the top rows pressed into a few pixels.
        return col * 10.0, (row * 0.5 if row <= 4 else 2.0 + (row - 4) * 10.0)

    kept = atlas_key.drawn_key(rows, squeezed, 1000)
    assert [(row["label"], row["count"]) for row in kept] == [("Silverwood", 1)]
    record = atlas_key.key_record(kept[0], squeezed, (1, 2, 3), "Silverwood")
    assert record["kind"] == "Silverwood"


# --------------------------------------------------------------------------
# The saved edits
# --------------------------------------------------------------------------

def test_normalise_keeps_only_well_formed_edits():
    doc = edits.normalise({
        "categories": {"continent": {"size": 0.7, "priority": "lower"}, "bogus": {"size": 2},
                       "realm": {"size": 1.0}},
        "plates": {"02-arvan": {"labels": {
            "cities:C3": {"at": [12.5, 190.0], "angle": 15, "size": 9, "always": True},
            "nonsense": {"hidden": True},
            "rivers:R2": {"hidden": True, "always": True},
            "realms:C1": {"size": 1}}}},
    })
    assert doc["categories"] == {"continent": {"size": 0.7, "priority": "lower"}}
    labels = doc["plates"]["02-arvan"]["labels"]
    assert labels["cities:C3"] == {"at": [12.5, -170.0], "angle": 15.0, "size": 3.0, "always": True}
    assert labels["rivers:R2"] == {"hidden": True}
    assert set(labels) == {"cities:C3", "rivers:R2"}


def test_changes_apply_and_reset_per_label_per_plate_and_per_category(tmp_path):
    doc = edits.apply_change({}, {"plate": "03-isle-unlabelled", "ref": "cities:C1", "edit": {"hidden": True}})
    doc = edits.apply_change(doc, {"plate": "03-isle", "ref": "cities:s2", "edit": {"size": 1.5}})
    doc = edits.apply_change(doc, {"category": "continent", "edit": {"size": 0.6}})
    assert set(doc["plates"]["03-isle"]["labels"]) == {"cities:C1", "cities:s2"}
    doc = edits.apply_change(doc, {"plate": "03-isle", "ref": "cities:C1", "edit": {}})
    assert set(doc["plates"]["03-isle"]["labels"]) == {"cities:s2"}
    saved = edits.save(str(tmp_path), doc)
    assert edits.load(str(tmp_path)) == saved
    doc = edits.apply_change(saved, {"plate": "03-isle", "reset": True})
    doc = edits.apply_change(doc, {"reset": "categories"})
    assert edits.is_empty(doc)
    edits.save(str(tmp_path), doc)
    assert not (tmp_path / edits.FILENAME).exists()
    with pytest.raises(ValueError):
        edits.apply_change(doc, {"plate": "03-isle", "ref": "../etc", "edit": {"hidden": True}})
    with pytest.raises(ValueError):
        edits.apply_change(doc, {"category": "mountains", "edit": {}})


def test_edits_follow_their_place_and_are_let_go_with_it():
    doc = {"plates": {"00-world": {"labels": {
        "cities:t4": {"hidden": True}, "cities:C2": {"always": True},
        "rivers:R9": {"angle": 10}, "walls:The Long Wall": {"size": 1.2}}}}}
    fates = {("cities", "t4"): ("move", "t7"), ("cities", "C2"): ("keep", "C2"),
             ("rivers", "R9"): ("release", None)}
    carried, changes = edits.carry(doc, lambda bucket, ident: fates.get((bucket, ident), ("keep", ident)))
    assert set(carried["plates"]["00-world"]["labels"]) == {"cities:t7", "cities:C2", "walls:The Long Wall"}
    assert ("move", "cities:t4", "cities:t7") in changes and ("release", "rivers:R9", None) in changes


def test_rebuild_carry_rekeys_the_saved_file(tmp_path):
    from world.name_continuity import carry_author_data
    (tmp_path / edits.FILENAME).write_text(json.dumps({"plates": {"00-world": {"labels": {
        "cities:t4": {"hidden": True}, "cities:t5": {"always": True}}}}}))
    before = {"sites": {"cities": {"t4": [1.0, 2.0], "t5": [3.0, 4.0]}}, "names": {}}
    report = carry_author_data(str(tmp_path), {"cities": {"t9": "t4"}}, before)
    saved = edits.load(str(tmp_path))
    assert saved["plates"]["00-world"]["labels"] == {"cities:t9": {"hidden": True}}
    assert any(row["section"] == "atlas_labels" and row["feature_id"] == "t5"
               for row in report["released_entries"])


def test_edits_change_the_label_fingerprint_only_when_there_are_some(tmp_path):
    from world.atlas_freshness import sources
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {"world": "Ys"}}))
    plain = sources(str(tmp_path))["labels"]
    edits.save(str(tmp_path), {"categories": {"continent": {"size": 0.8}}})
    assert sources(str(tmp_path))["labels"] != plain
    edits.save(str(tmp_path), {})
    assert sources(str(tmp_path))["labels"] == plain


# --------------------------------------------------------------------------
# On a drawn plate
# --------------------------------------------------------------------------

def _plate(tmp_path, *, label_edits=None, capital_limit=None, key_name=None, title="Testland"):
    height, width = 24, 48
    grid = Grid(width, height, 6371.0)
    land = np.zeros((height, width), dtype=bool)
    land[5:19, 8:38] = True
    elevation = np.where(land, 450.0, -2200.0)
    realm = np.full((height, width), -1, dtype=np.int16)
    realm[land] = 0
    hydrology = SimpleNamespace(
        is_river=np.zeros_like(land), drainage_km2=np.zeros_like(elevation),
        lake=np.zeros_like(land), salt_pan=np.zeros_like(land),
        rivers=[], river_reaches=[], deltas=[])
    cradles = [{"row": 10, "col": 18}, {"row": 10, "col": 19}, {"row": 11, "col": 18}]
    civilization = SimpleNamespace(cradles=cradles, secondary=[{"row": 12, "col": 25}], towns=[])
    settlement = SimpleNamespace(realm=realm, roads=[], road_class=[], sea_lanes=[],
                                 sea_lane_ends=[], forts=[])
    names = {"world": "Audit World", "continents": {"L1": "Testland"},
             "realms": {"C1": "The Test Realm"},
             "cities": {"C1": "Anchorhold", "C2": "Bridgewater", "C3": "Crossmere", "s1": "Dunmore"},
             "ocean_sites": [], "water_sites": [], "lake_sites": [],
             "ranges": {}, "rivers": {}, "powers": {}}
    fantasy = None
    if key_name:
        id_map = np.zeros_like(land, dtype=np.int8)
        id_map[9:14, 23:29] = 3
        names["powers"]["P1"] = key_name
        fantasy = SimpleNamespace(id_map=id_map, intensity=(id_map > 0).astype(np.float32), regions=[
            {"fantasy_id": 3, "lat": 5.0, "lon": 10.0},
        ])
    cfg = dataclasses.replace(CONFIG, atlas_supersample=1, atlas_memory_guard=False,
                              atlas_label_profile="balanced", atlas_margin=False)
    contract = atlas_labels.label_budget_contract

    def budget(*args, **kwargs):
        resolved = contract(*args, **kwargs)
        if capital_limit is not None:
            resolved["limits"] = dict(resolved["limits"], capital=capital_limit)
        return resolved

    output = Path(tmp_path) / "03-testland.png"
    with mock.patch.object(atlas_labels, "label_budget_contract", budget):
        atlas.render_atlas(grid, cfg, elevation, land, hydrology, np.zeros_like(realm),
                           np.zeros_like(elevation), str(output), civ=civilization,
                           fantasy=fantasy, settle=settlement, names=names, width_px=800, title=title,
                           mode="continent", seed=7, label_edits=label_edits)
    return atlas.PLATE_AUDITS[str(output)]


def test_a_name_printed_only_in_the_key_counts_as_drawn(tmp_path):
    audit = _plate(tmp_path, key_name="Gloamwood", title=None,
                   label_edits={"plates": {"03-testland": {"labels": {"powers:P1": {"hidden": True}}}}})
    assert "powers:P1" not in {row["ref"] for row in audit["labels"]}
    assert {row["ref"] for row in audit["key"]} == {"powers:P1"}
    assert "powers:P1" in audit["name_refs"]
    assert audit["title_ref"] == "world"


def test_capitals_are_set_even_with_no_share_of_the_sheet_and_crowded_together(tmp_path):
    audit = _plate(tmp_path, capital_limit=0)
    capitals = {row["ref"] for row in audit["labels"] if row["category"] == "capital"}
    assert capitals == {"cities:C1", "cities:C2", "cities:C3"}
    assert not any(key.startswith("capital ") for key, _why in audit["dropped"])
    assert audit["by_class"]["capital"]["placed"] == 3
    json.dumps(audit)


def test_hidden_moved_and_always_shown_names_on_a_plate(tmp_path):
    doc = {"plates": {"03-testland": {"labels": {
        "cities:C2": {"hidden": True},
        "cities:s1": {"at": [0.0, 0.0], "angle": 20},
    }}}}
    audit = _plate(tmp_path, label_edits=doc)
    placed = {row["ref"]: row for row in audit["labels"]}
    assert "cities:C2" not in placed
    assert [row["ref"] for row in audit["hidden_labels"]] == ["cities:C2"]
    moved = placed["cities:s1"]
    assert moved["placed_by"] == "author"
    frame = audit["frame"]
    centre_x = (moved["box"][0] + moved["box"][2]) / 2
    centre_y = (moved["box"][1] + moved["box"][3]) / 2
    # Latitude 0, longitude 0 is the middle of this whole-world grid.
    assert abs(centre_x - frame["width"] / 2) < 2 and abs(centre_y - frame["height"] / 2) < 2


def test_a_hidden_category_keeps_a_name_marked_always(tmp_path):
    doc = {"categories": {"capital": {"hidden": True}},
           "plates": {"03-testland": {"labels": {"cities:C3": {"always": True}}}}}
    audit = _plate(tmp_path, label_edits=doc)
    capitals = [row["ref"] for row in audit["labels"] if row["category"] == "capital"]
    assert capitals == ["cities:C3"]
    # A hidden category is shown again by its own switch, not listed name by name.
    assert audit["hidden_labels"] == []


def test_routes_read_and_write_the_edits(tmp_path):
    from studio_routes.world_map_reads import get_atlas_labels
    from studio_routes.world_mutations import patch_atlas_labels
    (tmp_path / "world_summary.json").write_text(json.dumps({"atlas_plates": [
        {"file": "03-testland", "label_audit": {"labels": [{"ref": "cities:C1"}], "frame": {"width": 9}}}]}))
    answer = patch_atlas_labels("w", str(tmp_path), {"plate": "03-testland", "ref": "cities:C1",
                                                    "edit": {"always": True}}, {})
    assert answer.status == 200
    read = get_atlas_labels("w", str(tmp_path), {"plate": ["03-testland-unlabelled"]}, {})
    body = read.body
    assert body["edits"]["plates"]["03-testland"]["labels"]["cities:C1"] == {"always": True}
    assert body["labels"] == [{"ref": "cities:C1"}] and body["frame"] == {"width": 9}
    refused = patch_atlas_labels("w", str(tmp_path), {"category": "nowhere"}, {})
    assert refused.status == 400
