"""Each world keeps how long its builds took, in its own manifest.

The Library's card and details read the newest; the World tab's build record
lists a short history. A world published before the record began has none.
"""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

import pytest

from world.build_history import WORLD_BUILDS_KEPT, record_world, world_builds
from world.manifest import ensure_manifest, load_manifest

ROOT = Path(__file__).resolve().parents[1]


def test_a_world_keeps_its_newest_builds_newest_first(tmp_path):
    ensure_manifest(str(tmp_path), world_id="probe", seed=3)
    for index in range(WORLD_BUILDS_KEPT + 3):
        assert record_world(str(tmp_path), 10.0 + index, kind="whole_rebuild", tier="quick")
    assert record_world(str(tmp_path), 4.25, kind="local_rebuild", tier="quick")
    rows = world_builds(load_manifest(str(tmp_path)))
    assert len(rows) == WORLD_BUILDS_KEPT
    assert rows[0]["kind"] == "local_rebuild" and rows[0]["seconds"] == 4.2
    assert [row["seconds"] for row in rows[1:3]] == [20.0, 19.0]
    assert all(row["tier"] == "quick" and row["finished_at"] > 0 for row in rows)


def test_nothing_is_invented_for_a_folder_or_a_figure_that_is_not_one(tmp_path):
    # A command-line build has no manifest, and does not gain one.
    assert not record_world(str(tmp_path), 12.0, kind="new", tier="full")
    assert not (tmp_path / "world.json").exists()
    ensure_manifest(str(tmp_path), world_id="probe", seed=3)
    for seconds, kind in ((0.0, "new"), (-1.0, "new"), (float("nan"), "new"), (5.0, "guess")):
        assert not record_world(str(tmp_path), seconds, kind=kind, tier="full")
    assert world_builds(load_manifest(str(tmp_path))) == []


def test_a_malformed_row_is_dropped_and_the_rest_kept():
    manifest = {"builds": [
        {"seconds": 30, "kind": "new", "tier": "full", "finished_at": 100},
        {"seconds": "30", "kind": "new", "finished_at": 100},
        {"seconds": 40, "kind": "update", "finished_at": None},
        "not a row",
        {"seconds": 50.04, "kind": "update", "tier": "full", "finished_at": 200},
    ]}
    assert world_builds(manifest) == [
        {"seconds": 50.0, "kind": "update", "tier": "full", "finished_at": 200},
        {"seconds": 30.0, "kind": "new", "tier": "full", "finished_at": 100}]
    assert world_builds({"builds": "no"}) == world_builds(None) == []


def test_the_library_and_the_build_record_carry_the_builds(tmp_path, monkeypatch):
    from tests.professionalization_world import WORLD_ID, build_professionalization_world
    world = build_professionalization_world(tmp_path)
    monkeypatch.setattr("world.manager.worlds_dir", lambda: str(tmp_path))
    from world.manager import _entry_from_dir
    # A world from before the record: no figure, not a guess from its summary.
    assert _entry_from_dir(WORLD_ID)["builds"] == []
    record_world(str(world), 95.0, kind="new", tier="quick")
    record_world(str(world), 31.0, kind="local_rebuild", tier="quick")
    assert [row["kind"] for row in _entry_from_dir(WORLD_ID)["builds"]] == ["local_rebuild", "new"]
    from studio_routes.library import dispatch_library_route
    response = dispatch_library_route(
        "GET", f"/api/worlds/{WORLD_ID}/build-record", query={},
        worlds_root=str(tmp_path), context={"reconcile": lambda *_args: None})
    assert response.status == 200
    assert [row["seconds"] for row in response.body["builds"]] == [31.0, 95.0]


def test_updates_and_upgrades_name_their_build():
    source = (ROOT / "world" / "world_update_job_runners.py").read_text(encoding="utf-8")
    # The build's provisional pictures (126db7b8a) follow its kind in the call.
    assert 'migrate_legacy_datum=True, build_kind="update",' in source
    assert 'build_kind="resolution_upgrade")' in source


@pytest.fixture(scope="module")
def built_world(tmp_path_factory):
    root = tmp_path_factory.mktemp("world-build-times")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.config import CONFIG
        world = root / "probe"
        ensure_manifest(str(world), world_id="probe", seed=7, project_status="generating")
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=192, height=96, out_dir=str(world), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        yield world
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_new_local_and_whole_rebuilds_are_each_recorded_as_what_they_were(built_world):
    from tests.test_local_rebuild import _ridge_site
    from world.override import resimulate_with_overrides
    from world.generation_quality import tier_for_grid
    rows = world_builds(load_manifest(str(built_world)))
    assert [row["kind"] for row in rows] == ["new"]
    lat, lon = _ridge_site(built_world)
    # 110 km, as in test_local_rebuild (bf594ce5): epoch 83 trimmed this
    # fixture's land, and a 150 km ridge reaches past the 15% local share.
    edits = {"elevation_nudges": [{
        "id": "edit_local_ridge", "lat": lat, "lon": lon, "radius_km": 110.0,
        "mode": "delta", "delta_m": 1200.0, "strength": 1.0, "aspect": 2.0,
        "bearing_deg": 0.0}]}
    seed = int(json.loads((built_world / "world_config.json").read_text())["seed"])
    stats = resimulate_with_overrides("probe", seed, "balanced", edits, output_dir=str(built_world),
                                      register=False, name_continuity=True, local=True)
    assert stats.get("rebuilt") == "local"
    resimulate_with_overrides("probe", seed, "balanced", {}, output_dir=str(built_world),
                              register=False, name_continuity=True)
    rows = world_builds(load_manifest(str(built_world)))
    assert [row["kind"] for row in rows] == ["whole_rebuild", "local_rebuild", "new"]
    assert {row["tier"] for row in rows} == {tier_for_grid(192)}
    assert all(row["seconds"] > 0 for row in rows)
