"""UW-1 phase 2 support: places read, volatile cache and drawn author shapes."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_underworld_edits import _box, _saved_world  # noqa: E402

from studio_routes.world_read import dispatch_world_read_route  # noqa: E402
from world import render_cache, underworld_edits as ue  # noqa: E402
from world.dynamic_maps import render_dynamic_map  # noqa: E402


def test_places_read_adds_tiers_places_and_unplaced_without_changing_base(tmp_path):
    world = _saved_world(tmp_path / "places")
    root = str(world.parent)
    base = dispatch_world_read_route(f"/api/worlds/{world.name}/underworld-edits",
                                     query={}, worlds_root=root)
    assert base.status == 200 and base.body == {
        "schema_version": 1, "revision": 0, "edits": []}
    ue.write(str(world), {"revision": 0, "edits": [
        {"id": "ui_cavern", "tier": 2, "kind": "add_cavern", "cavern_kind": "magma_hall",
         "name": "Editor Hall", "polygon": _box(0, 0, 10, 10)},
        {"id": "ui_sea_portal", "tier": 1, "kind": "place_portal", "portal_kind": "cenote",
         "lat": 78.75, "lon": -168.75},
    ]})
    read = dispatch_world_read_route(f"/api/worlds/{world.name}/underworld-edits",
                                     query={"places": ["1"]}, worlds_root=root)
    assert read.status == 200
    assert read.body["revision"] == 1 and len(read.body["edits"]) == 2
    assert [row["tier"] for row in read.body["tiers"]] == [1, 2, 3]
    assert [row["label"] for row in read.body["tiers"]] == [
        "Upper realm", "Middle realm", "Deep realm"]
    added = next(row for row in read.body["places"] if row["id"] == "ui_cavern")
    assert added["name"] == "Editor Hall" and added["group"] == "caverns"
    assert added["polygon"] and added["source"] == "author"
    assert any(row["id"] == "ui_sea_portal" for row in read.body["unplaced"])


def test_underworld_revision_and_drawing_are_volatile_after_an_edit(tmp_path):
    world = _saved_world(tmp_path / "volatile")
    assert render_cache.is_volatile("underworld") is True
    before_revision = render_cache.view_revision(str(world), "underworld")
    before_map = render_dynamic_map(str(world), "underworld", scale=1)
    ue.write(str(world), {"revision": 0, "edits": [
        {"id": "ui_shape", "tier": 1, "kind": "add_cavern", "cavern_kind": "mega_cavern",
         "name": "Painted Hall", "polygon": _box(0, 0, 15, 15)},
        {"id": "ui_sea", "tier": 2, "kind": "add_sea", "name": "Painted Sea",
         "polygon": _box(-20, 30, 12, 18)},
    ]})
    assert render_cache.view_revision(str(world), "underworld") != before_revision
    after_map = render_dynamic_map(str(world), "underworld", scale=1)
    assert hashlib.sha256(after_map).digest() != hashlib.sha256(before_map).digest()
