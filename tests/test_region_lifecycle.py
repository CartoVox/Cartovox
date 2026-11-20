"""A region world through every whole-world operation (Delta V13): a
project backup and its import as a copy, the display-cache limit, Update to
this version, a rename, the Trash, and a change of the world under its
region and continent maps. Each must leave a world that opens on its region,
or says plainly that its region is built again as it opens."""

from __future__ import annotations

import json
import os
import zipfile

import numpy as np
import pytest

from world import continent_generation as cg
from world import continents as cn
from world import region_generation as rg
from world import region_maps as rm
from world import region_peoples as rp
from world import region_worlds as rw
from world.manifest import load_manifest, read_json, update_manifest

WORLD_ID = "world_rl"
LAT, LON = 5.0, -160.0
SIZE = {"width": 140, "height": 120, "unit": "km"}


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A small saved world in a Library of its own, made a region world: a
    140 x 120 km region on its continent, built and settled."""
    from tests.test_continent_generation import _saved_world
    from world import continent_tiles as ct
    monkeypatch.setattr(rm, "DETAIL_LEVELS", {"standard": 200, "high": 400, "ultra": 800})
    monkeypatch.setattr(cn, "TILE_CELLS", 48)
    monkeypatch.setattr(ct, "TILE_CELLS", 48)
    monkeypatch.setattr(rm, "PHYSICS_FLOOR_KM", 3.0)
    room = {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1000 * 1024 ** 3,
            "memory_available_bytes": 32 * 1024 ** 3, "cpus": 4}
    monkeypatch.setattr(rm, "machine_room", lambda _world_dir=None: room)
    data = tmp_path / "data"
    worlds = data / "worlds"
    worlds.mkdir(parents=True)
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(data))
    cn._ANALYSES.clear()
    world = _saved_world(worlds, WORLD_ID)
    size = rw.clean_size(SIZE)
    update_manifest(str(world), {"name": "Kerrow", rw.MANIFEST_KEY: rw.host_record(
        size, "standard", "a hilly coast", "auto")})
    made = rm.create_region(str(world), {"kind": "centre", "lat": LAT, "lon": LON, **SIZE},
                            "Kerrow")
    rw.record_choice(str(world), made["id"], LAT, LON, size, "standard")
    assert rw.rebuild_home(str(world))["status"] == "generated"
    yield {"data": data, "worlds": worlds, "world": world, "region": made["id"]}
    cn._ANALYSES.clear()


def _state(world) -> str:
    world = str(world)
    return rw.library_summary(os.path.basename(world), world, load_manifest(world))["status"]


def _tiles(world, rid):
    built = read_json(rg.build_path(str(world), rid, "standard"), {})
    return [[t.get("digest"), t.get("water_digest"), t.get("surface_digest")]
            for s in built["steps"] for t in s["tiles"]]


def _level(world, rid) -> str:
    return rg.level_status(str(world), rm.read_spec(str(world), rid), "standard")["status"]


def _change_the_world(world) -> None:
    """The world's arrays rebuilt differently (an update's new generator, a
    restored revision): its land a little higher."""
    path = os.path.join(str(world), "world_data.npz")
    with np.load(path) as saved:
        arrays = {name: saved[name] for name in saved.files}
    arrays["elevation"] = np.where(arrays["land"], arrays["elevation"] + 40.0,
                                   arrays["elevation"]).astype(np.float32)
    np.savez_compressed(path, **arrays)


def test_a_built_region_world_reads_ready(library):
    world, rid = library["world"], library["region"]
    summary = rw.library_summary(WORLD_ID, str(world), load_manifest(str(world)))
    assert summary["status"] == "ready" and summary["built"]
    assert summary["picture"].endswith("/region-world/picture")
    assert rp.status(str(world), rid, "standard") == "fresh"


def test_a_backup_carries_the_region_record_and_its_import_builds_the_same_tiles(library):
    from world.project_backup import export_project_backup, import_project_backup
    world, rid, worlds = library["world"], library["region"], library["worlds"]
    archive = export_project_backup(str(world), output_path=str(library["data"] / "b.cartovox"))
    with zipfile.ZipFile(archive) as packed:
        regions = [name for name in packed.namelist() if name.startswith("project/regions/")]
    # The author's extent travels, and the region's card; the tiles are
    # rebuilt from the extent.
    assert sorted(regions) == [f"project/regions/{rid}/{name}"
                               for name in ("card.json", "card.png", "region.json")]
    copy = worlds / import_project_backup(archive, str(worlds))["world_id"]
    manifest = load_manifest(str(copy))
    assert manifest[rw.MANIFEST_KEY]["region"] == rid
    summary = rw.library_summary(copy.name, str(copy), manifest)
    assert summary["status"] == "rebuild_needed" and not summary["built"]
    # Its card is the region's, not the planet's, before it is built again.
    assert summary["picture"] == f"/api/worlds/{copy.name}/region-world/picture"
    original = rw.library_summary(WORLD_ID, str(world), load_manifest(str(world)))
    assert summary["facts"] == original["facts"]
    from studio_routes.region_world_reads import get_region_world_picture
    shown = get_region_world_picture(copy.name, str(copy), {}, {})
    with open(rw.card_paths(str(world), rid)[0], "rb") as handle:
        assert shown.status == 200 and shown.body == handle.read()
    assert rw.rebuild_home(str(copy))["status"] == "generated"
    assert _state(copy) == "ready"
    # Built again to the same bytes as the original's.
    assert _tiles(copy, rid) == _tiles(world, rid)


def test_a_large_export_says_when_it_enlarges_the_regions_detail(library):
    """16K of a Standard region is its 2K map enlarged: the export's plan
    says how much detail it is drawn from and which level would fill it."""
    from world import large_maps as lm
    world, rid = str(library["world"]), library["region"]
    subject = lm.RegionSubject(world, rid, "standard")
    native = max(subject.frame.w, subject.frame.h)
    assert lm.detail(world, subject, native)["enlarged"] is False
    asked = lm.detail(world, subject, native + 1)
    assert asked["enlarged"] and asked["native_px"] == native
    assert asked["cell_km"] == pytest.approx(subject.frame.cell_km, rel=1e-6)
    assert asked["fills"]["level"] == "high" and asked["fills"]["native_px"] > native
    beyond = lm.detail(world, subject, 16384)
    assert beyond["enlarged"] and beyond["fills"] is None


def test_a_backup_with_the_display_cache_opens_ready(library):
    from world.project_backup import export_project_backup, import_project_backup
    world, worlds = library["world"], library["worlds"]
    archive = export_project_backup(str(world), include_cache=True,
                                    output_path=str(library["data"] / "b.cartovox"))
    copy = worlds / import_project_backup(archive, str(worlds))["world_id"]
    assert _state(copy) == "ready"


def test_evicted_tiles_read_rebuild_needed_and_only_they_are_built_again(library):
    world, rid = library["world"], library["region"]
    before = _tiles(world, rid)
    built = read_json(rg.build_path(str(world), rid, "standard"))
    last = built["steps"][-1]
    os.unlink(rg.tile_path(str(world), rid, "standard", last["step"], last["tiles"][0]["id"]))
    assert _level(world, rid) == "partial"
    assert _state(world) == "rebuild_needed"
    again = rg.generate(str(world), rid, "standard")
    assert again["measured"]["tiles_built"] == 1
    assert _level(world, rid) == "generated" and _state(world) == "ready"
    assert _tiles(world, rid) == before


def test_two_library_opens_under_cache_pressure_keep_built_region_and_continent(library, monkeypatch):
    from studio_routes.jobs import post_region_generate
    from world import storage
    world, rid, data = library["world"], library["region"], library["data"]
    continent = cg.generate(str(world), 1, workers=1)
    assert continent["status"] == "generated"
    before = _tiles(world, rid)
    monkeypatch.setattr(storage, "MIN_CACHE_MAX_BYTES", 1)
    storage.write_policy({"cache_max_bytes": 1}, str(data))
    for _ in range(2):
        display = world / ".render-cache" / "display.png"
        display.parent.mkdir(exist_ok=True)
        display.write_bytes(b"display picture")
        # The Library enforces retention once per process on listing.
        monkeypatch.setattr(storage, "_LAST_RETENTION_RUN", 0)
        storage.maybe_enforce_retention(str(library["worlds"]), str(data))
        assert not display.exists()
        assert _state(world) == "ready"
        assert _tiles(world, rid) == before
        assert cn.continent_record(str(world), 1)["status"] == "generated"
        # No job launcher is supplied: even an explicit Generate request
        # must reuse this level and return immediately.
        reply = post_region_generate(WORLD_ID, str(world), {"level": "standard"},
                                     {"_path": lambda: rid})
        assert reply.body["status"] == "ready"


def test_a_changed_world_marks_its_region_and_continent_maps_out_of_date(library):
    world, rid = library["world"], library["region"]
    assert cg.generate(str(world), 1, workers=1)["status"] == "generated"
    assert cn.continent_record(str(world), 1)["status"] == "generated"
    _change_the_world(world)
    assert _level(world, rid) == "out_of_date"
    assert _state(world) == "rebuild_needed"
    assert cn.continent_record(str(world), 1)["status"] == "out_of_date"


def test_a_continent_missing_tiles_reads_partly_generated(library):
    world = library["world"]
    record = cg.generate(str(world), 1, workers=1)
    tile = record["levels"]["standard"]["tiles"][0]["id"]
    os.unlink(cg.tile_path(str(world), 1, tile))
    assert cn.continent_record(str(world), 1)["status"] == "partial"


def test_rename_trash_and_restore_keep_the_region(library):
    from world import manager, trash
    world = library["world"]
    manager.update_world(WORLD_ID, {"name": "Kerrow Vale"})
    assert _state(world) == "ready"
    assert manager.delete_world(WORLD_ID)
    entry = next(row for row in trash.list_trash() if row["world_id"] == WORLD_ID)
    back = trash.restore_from_trash(entry["entry_id"])["world_id"]
    assert back == WORLD_ID and _state(library["worlds"] / back) == "ready"


def test_a_moved_folder_keeps_the_peoples_fresh(library):
    """A kept previous version or a moved world has its config's paths
    rewritten to its own folder; its peoples were not built from them."""
    world, rid = library["world"], library["region"]
    path = os.path.join(str(world), "world_config.json")
    config = read_json(path)
    config["out_dir"] = "/somewhere/else/" + WORLD_ID
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    assert rp.status(str(world), rid, "standard") == "fresh"
    config["seed"] = 4
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    assert rp.status(str(world), rid, "standard") == "stale"


def test_update_to_this_version_keeps_a_region_world_one(library, monkeypatch):
    from tests.test_version_update import _Handle
    from world import override, version_update
    from world.world_update_job_runners import VersionUpdateSpec, run_version_update
    world, rid, worlds = library["world"], library["region"], library["worlds"]
    assert cg.generate(str(world), 1, workers=1)["status"] == "generated"
    before = _tiles(world, rid)

    def rebuilt(*_args, commit_callback, **_kwargs):
        # A newer generator: the world's ground comes out different.
        commit_callback()
        _change_the_world(world)
        return {}

    monkeypatch.setattr(override, "resimulate_with_overrides", rebuilt)
    planned = version_update.plan(str(world), str(worlds))
    assert planned and planned["available"], planned
    spec = VersionUpdateSpec(WORLD_ID, str(world), 3, "balanced", "world_rl_kept",
                             str(worlds / "world_rl_kept"), planned["keep"]["name"])
    handle = _Handle()
    run_version_update(handle, spec)
    assert handle.result[0] == "completed", handle.result
    # Still a region world, its region built on the updated world.
    assert load_manifest(str(world))[rw.MANIFEST_KEY]["region"] == rid
    assert _state(world) == "ready" and _tiles(world, rid) != before
    record = read_json(os.path.join(str(world), version_update.RECORD_NAME))
    assert record["region"]["region"] == rid and record["region"]["status"] == "generated"
    # Its continent map waits to be built again.
    assert cn.continent_record(str(world), 1)["status"] == "out_of_date"
    # The previous version still opens on its own region, as it was.
    kept = worlds / "world_rl_kept"
    assert load_manifest(str(kept))[rw.MANIFEST_KEY]["region"] == rid
    assert _state(kept) == "ready" and _tiles(kept, rid) == before


def test_the_library_card_counts_region_and_continent_maps(library):
    from world import manager
    from world.storage import map_disk_use
    world = library["world"]
    cg.generate(str(world), 1, workers=1)
    disk = map_disk_use(str(world))
    total = sum(os.path.getsize(os.path.join(base, name))
                for base, _dirs, files in os.walk(world) for name in files)
    assert disk["regions"] > 0 and disk["continents"] > 0
    assert disk["world"] == total and disk["world"] > disk["regions"] + disk["continents"]
    assert manager._entry_from_dir(WORLD_ID)["map_disk"] == disk


def test_a_world_without_maps_is_not_walked(tmp_path):
    from world.storage import map_disk_use
    (tmp_path / "w").mkdir()
    assert map_disk_use(str(tmp_path / "w")) is None

