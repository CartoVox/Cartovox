"""Unit and route tests for B19: Waterworks follow-ups (card, rename, gazetteer, flow chart)."""
from __future__ import annotations

import json
from pathlib import Path

from studio_routes import world_mutations, world_reference_reads
from world import dams, gazetteer, lore_map, omni_search


def _make_world_with_waterworks(tmp_path: Path) -> Path:
    wdir = tmp_path / "w_ww"
    wdir.mkdir()
    (wdir / "world.json").write_text(json.dumps({"id": "w_ww", "name": "CanalWorld", "active_revision": "r1"}), encoding="utf-8")
    (wdir / "world_config.json").write_text(json.dumps({"seed": 5, "width": 60, "height": 30}), encoding="utf-8")
    (wdir / "world_summary.json").write_text(json.dumps({
        "names": {"realms": {"C1": "Valoria"}, "cities": {"C1": "Oakhaven"}},
        "stats": {"planet_radius_km": 6371.0},
    }), encoding="utf-8")
    (wdir / "world_lore.json").write_text(json.dumps({"realms": [{"id": "C1", "name": "Valoria"}]}), encoding="utf-8")
    (wdir / "world_edits.json").write_text(json.dumps({
        "operations": [
            {"id": "ed_canal_1", "domain": "settlement", "action": "draw", "feature_type": "canal",
             "name": "The Isthmus Cut", "points": [[10.0, 10.0], [12.0, 10.0]]},
            {"id": "ed_dam_1", "domain": "settlement", "action": "draw", "feature_type": "dam",
             "name": "Highgate Dam", "points": [[20.0, 15.0], [21.0, 16.0]]},
        ]
    }), encoding="utf-8")
    (wdir / "canals.json").write_text(json.dumps({
        "schema_version": 1,
        "grid": {"width": 60, "height": 30},
        "canals": [{
            "id": "settlement:canal:drawn:ed_canal_1",
            "edit_id": "ed_canal_1",
            "number": 1,
            "name": "The Isthmus Cut",
            "points": [[10.0, 10.0], [12.0, 10.0]],
            "cells": [[10, 31], [10, 32]],
            "cut_km": 85.0,
            "length_km": 110.0,
            "status": "applied",
            "lanes": [{"lane": "sea_lane_1", "ends": ["C1", "C2"], "km": 220.0, "km_without": 870.0}],
            "lanes_new": 1,
            "km_saved_most": 650.0,
            "days_saved_most": 3.8,
        }],
    }), encoding="utf-8")
    (wdir / "dams.json").write_text(json.dumps({
        "schema_version": 1,
        "dams": [{
            "id": "settlement:dam:drawn:ed_dam_1",
            "edit_id": "ed_dam_1",
            "number": 1,
            "name": "Highgate Dam",
            "reservoir_name": "Highgate Reservoir",
            "points": [[20.0, 15.0], [21.0, 16.0]],
            "cells": [[12, 33], [13, 33]],
            "status": "applied",
            "crest_m": 240.0,
            "bed_m": 150.0,
            "area_km2": 1820.5,
            "volume_km3": 64.2,
            "max_depth_m": 90.0,
            "submerged": ["Old Millford"],
            "shore": [[[20.0, 15.0], [21.0, 15.0], [21.0, 16.0], [20.0, 16.0]]],
            "flow": {
                "before_m3s": [40.0, 55.0, 90.0, 180.0, 260.0, 220.0, 140.0, 80.0, 50.0, 35.0, 30.0, 35.0],
                "after_m3s": [85.0, 88.0, 95.0, 110.0, 130.0, 125.0, 110.0, 98.0, 92.0, 88.0, 86.0, 85.0],
                "evaporation_m3s": 4.2,
                "fill_years": 1.6,
                "low_month": 10,
                "high_month": 4,
                "low_change": 1.86,
                "high_change": -0.5,
                "months_from": "midwinter",
            },
        }],
    }), encoding="utf-8")
    return wdir


def test_waterworks_gazetteer_index_dossiers_and_omni_search(tmp_path):
    wdir = _make_world_with_waterworks(tmp_path)
    idx = gazetteer.build_gazetteer_index(str(wdir))
    ww = [row for row in idx["entries"] if row["kind"] == "waterworks"]
    ids = {row["id"] for row in ww}
    assert ids == {
        "waterworks:canal:ed_canal_1",
        "waterworks:dam:ed_dam_1",
        "waterworks:reservoir:ed_dam_1",
    }

    # Canal dossier
    c_dos = gazetteer.build_gazetteer_entry(str(wdir), "waterworks:canal:ed_canal_1")
    assert c_dos["name"] == "The Isthmus Cut"
    assert c_dos["kind"] == "waterworks"

    # Dam dossier carries monthly flow chart data and links to its reservoir
    d_dos = gazetteer.build_gazetteer_entry(str(wdir), "waterworks:dam:ed_dam_1")
    assert d_dos["name"] == "Highgate Dam"
    assert d_dos["waterworks_flow"]["before_m3s"][4] == 260.0
    assert d_dos["waterworks_flow"]["after_m3s"][4] == 130.0
    assert any(rel["id"] == "waterworks:reservoir:ed_dam_1" for rel in d_dos["related"])

    # Reservoir dossier links back to dam and includes flow
    r_dos = gazetteer.build_gazetteer_entry(str(wdir), "waterworks:reservoir:ed_dam_1")
    assert r_dos["name"] == "Highgate Reservoir"
    assert r_dos["waterworks_flow"]

    # ⌘K server search (omni_search) finds canal, dam, and reservoir automatically
    hit_canal = omni_search.search(str(wdir), "Isthmus Cut")
    assert any(row["id"] == "waterworks:canal:ed_canal_1" for row in hit_canal["results"])
    hit_res = omni_search.search(str(wdir), "Highgate Reservoir")
    assert any(row["id"] == "waterworks:reservoir:ed_dam_1" for row in hit_res["results"])


def test_rename_waterwork_updates_saved_files_edits_and_routes(tmp_path):
    wdir = _make_world_with_waterworks(tmp_path)
    resp = world_mutations.patch_waterworks(
        "w_ww", str(wdir),
        {"action": "rename", "id": "ed_dam_1", "name": "Ironwall Dam"},
        {},
    )
    assert resp.status == 200
    assert resp.body["renamed"] == {"id": "ed_dam_1", "name": "Ironwall Dam"}

    # dams.json updated dam name + reservoir name
    saved = dams.saved_dams(str(wdir))[0]
    assert saved["name"] == "Ironwall Dam"
    assert saved["reservoir_name"] == "Ironwall Reservoir"

    # world_edits.json mirrored the name so rebuilds keep it
    edits = json.loads((wdir / "world_edits.json").read_text(encoding="utf-8"))
    dam_op = next(op for op in edits["operations"] if op["id"] == "ed_dam_1")
    assert dam_op["name"] == "Ironwall Dam"

    # Gazetteer index immediately reflects the renamed dam & reservoir
    idx = gazetteer.build_gazetteer_index(str(wdir))
    names = {row["id"]: row["name"] for row in idx["entries"] if row["kind"] == "waterworks"}
    assert names["waterworks:dam:ed_dam_1"] == "Ironwall Dam"
    assert names["waterworks:reservoir:ed_dam_1"] == "Ironwall Reservoir"

    # GET /waterworks and lore_map include full metadata + flow
    ww_resp = world_reference_reads.get_waterworks("w_ww", str(wdir), {}, {})
    assert ww_resp.status == 200
    assert ww_resp.body["dams"][0]["name"] == "Ironwall Dam"
    assert ww_resp.body["canals"][0]["length_km"] == 110.0

    overlay = lore_map.build_lore_overlay(str(wdir))
    dam_route = next(r for r in overlay["routes"] if r["category"] == "dams")
    assert dam_route["edit_id"] == "ed_dam_1"
    assert dam_route["gazetteer_id"] == "waterworks:dam:ed_dam_1"
    assert dam_route["flow"]["before_m3s"][0] == 40.0
