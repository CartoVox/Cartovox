"""Duplicate world and the Archived shelf (world/manager.py).

Duplicate is a full copy under a new name and id: every saved file, the
revision history with a revision of its own on top, and an identity of its
own (born now, its own collection card, not a favourite, not archived). The
Archived shelf hides a world from the Library's main list and keeps every
file where it is; restoring it puts it back.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path

import pytest

from world.config import CONFIG


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    root = tmp_path_factory.mktemp("duplicate")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.manifest import ensure_manifest, record_revision, update_manifest
        from world.paths import worlds_root
        from world.world_collection import ensure

        worlds = Path(worlds_root())
        live = worlds / "world_tollmere"
        build_world(dataclasses.replace(
            CONFIG, seed=11, width=96, height=48, out_dir=str(live),
            moisture_iterations=20, current_iterations=40, erosion_passes=1,
            n_cradles=4, n_secondary=6, n_towns=40), atlas_enabled=False)
        ensure_manifest(str(live), world_id="world_tollmere", seed=11, name="Tollmere",
                        project_status="completed")
        record_revision(str(live), kind="generate", label="Sketch",
                        resolved_config=_read(live / "world_config.json"))
        update_manifest(str(live), {"is_favorite": True})
        ensure(str(live))
        yield worlds, live
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_a_duplicate_is_a_full_copy_with_an_identity_of_its_own(library):
    from world.manager import duplicate_world, list_worlds
    from world.world_collection import MARKER, project_marker
    worlds, live = library
    before = _read(live / "world.json")
    original_files = {path.relative_to(live).as_posix(): _sha(path)
                      for path in live.rglob("*") if path.is_file()}

    entry = duplicate_world("world_tollmere")
    copy = worlds / entry["id"]
    assert entry["id"] != "world_tollmere" and entry["name"] == "Tollmere (copy)"
    assert _sha(copy / "world_data.npz") == _sha(live / "world_data.npz")
    # The original is untouched, file for file.
    assert {path.relative_to(live).as_posix(): _sha(path)
            for path in live.rglob("*") if path.is_file()} == original_files

    manifest = _read(copy / "world.json")
    assert manifest["id"] == entry["id"] and manifest["name"] == "Tollmere (copy)"
    assert manifest["created_at"] >= before["created_at"]
    assert manifest["is_favorite"] is False and "archived_at" not in manifest
    assert manifest["duplicated_from"]["world_id"] == "world_tollmere"
    # The history comes with it, and the copy's own revision is active.
    assert [row["id"] for row in manifest["revisions"][:-1]] == [
        row["id"] for row in before["revisions"]]
    assert manifest["revisions"][-1]["kind"] == "duplicate"
    assert manifest["active_revision"] == manifest["revisions"][-1]["id"]
    # Its own collection card, never the original's edition.
    original_card = project_marker(live)["id"]
    copied_card = (project_marker(copy) or {}).get("id") or manifest.get("collection_card_id")
    assert copied_card and copied_card != original_card
    assert (live / MARKER).is_file()

    listed = {row["id"]: row for row in list_worlds()}
    assert listed[entry["id"]]["ready"] and listed["world_tollmere"]["ready"]

    again = duplicate_world("world_tollmere")
    assert again["name"] == "Tollmere (copy 2)"
    named = duplicate_world("world_tollmere", "Tollmere Variant")
    assert named["name"] == "Tollmere Variant"


def test_a_duplicate_keeps_the_planet_name_in_its_lore(library, tmp_path):
    from world.manager import duplicate_world
    from world.project_name import preserve_manifest_name
    worlds, _live = library
    entry = duplicate_world("world_tollmere")
    assert preserve_manifest_name(str(worlds / entry["id"])) is False


def test_an_unfinished_world_is_not_duplicated(library):
    from world.manager import duplicate_world
    from world.manifest import update_manifest
    _worlds, live = library
    update_manifest(str(live), {"project_status": "editing"})
    try:
        with pytest.raises(ValueError):
            duplicate_world("world_tollmere")
    finally:
        update_manifest(str(live), {"project_status": "completed"})


def test_the_archived_shelf_hides_a_world_and_restores_it(library):
    from world.manager import list_worlds, update_world
    _worlds, live = library
    data = _sha(live / "world_data.npz")
    entry = update_world("world_tollmere", {"archived": True})
    assert entry["archived"] is True
    assert _read(live / "world.json")["archived_at"] > 0
    assert {row["id"]: row for row in list_worlds()}["world_tollmere"]["archived"] is True
    assert _sha(live / "world_data.npz") == data, "archiving moves no file"
    entry = update_world("world_tollmere", {"archived": False})
    assert entry["archived"] is False
    assert _read(live / "world.json")["archived_at"] is None
