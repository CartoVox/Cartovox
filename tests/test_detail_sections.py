"""Detail sections: stale after an edit inside them, baked with the refinement solver.

A world with no section never gains detail_sections.json. Baking writes a
cache under .detail-sections and leaves world_data.npz byte for byte.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from studio_routes.world_actions import dispatch_world_action_route
from world import detail_sections
from world.biomes import BIOME_INDEX
from world.manifest import AUTHORITATIVE_FILES
from world.storage import AUTHORED_FILES, CACHE_DIRS

HEIGHT, WIDTH = 24, 48


def _world(tmp_path: Path) -> Path:
    world = tmp_path / "world_detail"
    world.mkdir()
    lat = 90.0 - (np.arange(HEIGHT) + 0.5) * (180.0 / HEIGHT)
    lon = -180.0 + (np.arange(WIDTH) + 0.5) * (360.0 / WIDTH)
    lat2, lon2 = np.meshgrid(lat, lon, indexing="ij")
    land = (np.abs(lat2) < 40.0) & (np.abs(lon2) < 50.0)
    elevation = np.where(land, 400.0 + 20.0 * lat2, -2000.0)
    temperature = 22.0 - 0.4 * np.abs(lat2)
    precip = np.full(elevation.shape, 900.0)
    biome = np.full(elevation.shape, BIOME_INDEX["ocean"], dtype=np.int16)
    biome[land] = BIOME_INDEX["temperate_grass"]
    fields = {
        "elevation": elevation.astype(np.float32),
        "land": land,
        "is_river": np.zeros(land.shape, bool),
        "lake": np.zeros(land.shape, bool),
        "drainage_km2": np.where(land, 500.0, 0.0).astype(np.float32),
        "temp_annual": temperature.astype(np.float32),
        "temp_warmest": (temperature + 6.0).astype(np.float32),
        "temp_coldest": (temperature - 6.0).astype(np.float32),
        "precip_annual": precip.astype(np.float32),
        "runoff_annual_mm": (precip * 0.3).astype(np.float32),
        "wind_u": np.full(land.shape, 4.0, np.float32),
        "wind_v": np.zeros(land.shape, np.float32),
        "biome_id": biome,
        "canopy": np.where(land, 0.3, 0.0).astype(np.float32),
    }
    np.savez_compressed(world / "world_data.npz", **fields)
    (world / "world_config.json").write_text(json.dumps({
        "seed": 7, "width": WIDTH, "height": HEIGHT, "radius_km": 6100.0,
        "sea_level_m": 0.0, "lapse_rate_c_per_km": 6.2,
    }), encoding="utf-8")
    (world / "world_summary.json").write_text(json.dumps({
        "cradles": [{"lat": 0.0, "lon": 0.0, "kind": "river town"}],
        "secondary_centres": [], "towns": [],
        "names": {"cities": {"C1": "Fordham"}},
    }), encoding="utf-8")
    (world / "own_regions.json").write_text(json.dumps({
        "version": 1, "revision": 0, "next": 2, "natural": [],
        "regions": [{
            "id": "own_0001", "name": "Painted heath", "kind": "biome", "biome": "savanna",
            "parts": [{"rings": [[[-4, -4], [4, -4], [4, 4], [-4, 4]]]}],
        }],
    }), encoding="utf-8")
    return world


def _stroke(ident, tool, lat, lon, **extra):
    return {"id": ident, "mode": "stroke", "tool": tool, "enabled": True,
            "radius_km": 800, "delta_m": 400, "strength": 1,
            "path": [{"lat": lat, "lon": lon}], **extra}


def _write_overrides(world: Path, operations) -> None:
    (world / "overrides.json").write_text(json.dumps({
        "elevation_nudges": operations, "feature_removals": [],
    }), encoding="utf-8")


def _bytes(path: Path) -> bytes:
    return path.read_bytes()


def test_the_sidecar_is_authored_and_the_bake_is_a_cache():
    assert detail_sections.FILE in AUTHORED_FILES
    assert detail_sections.CACHE_DIR in CACHE_DIRS
    assert detail_sections.FILE not in AUTHORITATIVE_FILES


def test_a_world_with_no_section_is_not_given_a_file(tmp_path):
    world = _world(tmp_path)
    before = _bytes(world / "world_data.npz")
    listed = detail_sections.handle(str(world), {"action": "list"})
    assert listed["supported"] is True
    assert listed["sections"] == []
    assert not (world / "detail_sections.json").exists()
    assert _bytes(world / "world_data.npz") == before
    detail_sections.handle(str(world), {"action": "note", "edits": [
        _stroke("edit_notedelta1", "raise", 0, 0)]})
    assert not (world / "detail_sections.json").exists()


def test_an_edit_inside_a_section_is_stale_until_the_bake(tmp_path):
    world = _world(tmp_path)
    before = _bytes(world / "world_data.npz")
    added = detail_sections.handle(str(world), {
        "action": "add", "name": "The Reach",
        "south": -20, "north": 20, "west": -20, "east": 20, "factor": 2,
    })
    section_id = added["sections"][0]["id"]
    assert added["sections"][0]["stale"] is False
    _write_overrides(world, [_stroke("edit_outsider01", "raise", 70, 0)])
    clean = detail_sections.handle(str(world), {"action": "list"})
    assert clean["sections"][0]["stale"] is False
    _write_overrides(world, [
        _stroke("edit_outsider01", "raise", 70, 0),
        _stroke("edit_forest0001", "forest", 0, 0),
    ])
    woodland = detail_sections.handle(str(world), {"action": "list"})
    assert woodland["sections"][0]["stale"] is False
    _write_overrides(world, [
        _stroke("edit_raisetest1", "raise", 0, 0),
        _stroke("edit_biometest1", "biome", 1, 1, biome="savanna"),
        _stroke("edit_stamptest1", "stamp", 2, -2, stamp_shape="volcano",
                stamp_blend="add", delta_m=500),
    ])
    (world / "overrides.json").write_text(json.dumps({
        "elevation_nudges": [
            _stroke("edit_raisetest1", "raise", 0, 0),
            _stroke("edit_biometest1", "biome", 1, 1, biome="savanna"),
            _stroke("edit_stamptest1", "stamp", 2, -2, stamp_shape="volcano",
                    stamp_blend="add", delta_m=500),
        ],
        "feature_removals": [
            {"id": "edit_riverdraw1", "domain": "hydrology", "action": "draw",
             "feature_type": "river", "points": [[0, 0], [3, 2]]},
            {"id": "edit_lakefill01", "domain": "hydrology", "action": "fill",
             "feature_type": "lake", "lat": 0, "lon": 1, "level_m": 20},
        ],
    }), encoding="utf-8")
    stale = detail_sections.handle(str(world), {"action": "list"})
    assert stale["sections"][0]["stale"] is True
    assert "sculpt" in stale["sections"][0]["kinds"]
    assert "biome" in stale["sections"][0]["kinds"]
    assert "stamp" in stale["sections"][0]["kinds"]
    assert "river" in stale["sections"][0]["kinds"]
    assert "lake" in stale["sections"][0]["kinds"]
    baked = detail_sections.handle(str(world), {"action": "bake", "id": section_id})
    assert baked["sections"][0]["stale"] is False
    carried = baked["sections"][0]["bake"]["carried"]
    assert carried["names"] >= 1
    assert carried["biomes"] >= 1
    assert carried["regions"] >= 1
    assert carried["stamps"] >= 1
    cache = world / ".detail-sections" / section_id / "refinement.npz"
    assert cache.is_file()
    assert _bytes(world / "world_data.npz") == before
    again = detail_sections.handle(str(world), {"action": "list"})
    assert again["sections"][0]["stale"] is False
    detail_sections.handle(str(world), {"action": "remove", "id": section_id})
    assert not (world / "detail_sections.json").exists()
    assert not cache.exists()


def test_pending_edits_mark_a_section_and_a_note_does_not_create_the_file(tmp_path):
    world = _world(tmp_path)
    detail_sections.handle(str(world), {
        "action": "add", "name": "Pending",
        "south": -10, "north": 10, "west": -10, "east": 10, "factor": 2,
    })
    noted = detail_sections.handle(str(world), {"action": "note", "edits": [
        _stroke("edit_pending001", "raise", 0, 0),
        _stroke("edit_pendingout", "raise", 60, 0),
    ]})
    assert noted["sections"][0]["stale"] is True
    assert noted["sections"][0]["edit_count"] == 1


def test_flat_ring_and_doughnut_worlds_are_refused_without_a_file(tmp_path):
    world = _world(tmp_path)
    notices = {
        ("flat", "sea"): "flat sheet",
        ("flat", "ring"): "ring",
        ("flat", "torus"): "doughnut",
    }
    for shape, edge in notices:
        config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
        config["world_shape"] = shape
        config["flat_edge"] = edge
        (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
        listed = detail_sections.handle(str(world), {"action": "list"})
        assert listed["supported"] is False
        assert notices[(shape, edge)] in listed["notice"]
        with pytest.raises(ValueError, match=notices[(shape, edge)]):
            detail_sections.handle(str(world), {
                "action": "add", "name": "No",
                "south": -5, "north": 5, "west": -5, "east": 5, "factor": 2,
            })
        assert not (world / "detail_sections.json").exists()


def test_a_disc_can_hold_a_section(tmp_path):
    world = _world(tmp_path)
    config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
    config["world_shape"] = "disc"
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    listed = detail_sections.handle(str(world), {"action": "list"})
    assert listed["supported"] is True


def test_a_symlink_sidecar_is_refused(tmp_path):
    world = _world(tmp_path)
    target = tmp_path / "elsewhere.json"
    target.write_text("nope", encoding="utf-8")
    os.symlink(target, world / "detail_sections.json")
    with pytest.raises(ValueError, match="real file"):
        detail_sections.handle(str(world), {
            "action": "add", "name": "Linked",
            "south": -5, "north": 5, "west": -5, "east": 5, "factor": 2,
        })
    assert target.read_text(encoding="utf-8") == "nope"
    assert (world / "detail_sections.json").is_symlink()


def test_estimate_does_not_bake_and_the_route_lists(tmp_path):
    world = _world(tmp_path)
    before = _bytes(world / "world_data.npz")
    added = detail_sections.handle(str(world), {
        "action": "add", "name": "Quoted",
        "south": -12, "north": 12, "west": -12, "east": 12, "factor": 4,
    })
    section_id = added["sections"][0]["id"]
    library = tmp_path / "library"
    library.mkdir()
    os.rename(world, library / "world_actions")
    world = library / "world_actions"
    quoted = dispatch_world_action_route(
        "/api/worlds/world_actions/detail-sections",
        body={"action": "bake", "id": section_id, "estimate_only": True},
        worlds_root=str(library))
    assert quoted.status == 200
    assert quoted.body["cost"]["text"]
    assert not (world / ".detail-sections").exists()
    assert _bytes(world / "world_data.npz") == before
    listed = dispatch_world_action_route(
        "/api/worlds/world_actions/detail-sections",
        body={"action": "list"}, worlds_root=str(library))
    assert listed.status == 200
    assert listed.body["sections"][0]["id"] == section_id
    refused = dispatch_world_action_route(
        "/api/worlds/world_actions/detail-sections",
        body={"action": "bake", "id": "section_missing1"},
        worlds_root=str(library))
    assert refused.status == 400
    assert "No section has that id." in refused.body["error"]


def test_reload_can_list_sections_while_a_writer_holds_the_document_lock(tmp_path, monkeypatch):
    import studio
    from world import document_lock, folder_access

    world = _world(tmp_path)
    monkeypatch.setattr(studio, "worlds_dir", lambda: str(tmp_path))

    def busy(_directory, **_wait):
        raise document_lock.DocumentBusy("project busy")

    # A module first loaded while the stand-in is there would keep it.
    from world import city_document, edit_session, publication_journal  # noqa: F401
    monkeypatch.setattr(document_lock, "document_lock", busy)
    handler = studio.StudioHandler.__new__(studio.StudioHandler)
    handler.command = "POST"
    handler.path = f"/api/worlds/{world.name}/detail-sections"
    handler._authorize_mutation = lambda: True
    handler._content_length = lambda: 2
    replies = []

    def reply(body, status):
        if status == 200:
            assert folder_access._READERS.get(folder_access._key(world)) == 1
            assert body["sections"] == []
        replies.append(status)

    handler._send_json = reply
    for action in ("list", "note", "add", "remove", "bake"):
        handler._read_json_body = lambda _limit: ({"action": action}, True)
        handler.do_POST()
    assert replies == [200, 409, 409, 409, 409]
    assert not folder_access._READERS.get(folder_access._key(world))
    assert not (world / "detail_sections.json").exists()
