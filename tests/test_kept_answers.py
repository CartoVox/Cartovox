"""Read answers kept on disk by the saved files they are drawn from
(world/kept_answers.py): kept once, built again whenever a file they could
have read moves, and sent as the same bytes."""
import json
import math
import os
import threading
import time

from world import kept_answers
from world.manifest import json_safe


def _world(tmp_path):
    world = tmp_path / "worlds" / "w1"
    world.mkdir(parents=True)
    (world / "world_summary.json").write_text('{"towns": []}')
    (world / "plates").mkdir()
    (world / "plates" / "00-world.webp").write_bytes(b"sheet")
    return world


def _counting(answer):
    calls = []

    def build():
        calls.append(1)
        return answer() if callable(answer) else answer
    return build, calls


def _sent(value):
    return json.dumps(json_safe(value), allow_nan=False)


def test_an_answer_is_built_once_and_read_back_while_the_files_hold(tmp_path):
    world = _world(tmp_path)
    build, calls = _counting({"views": [1, 2, 3]})
    first = kept_answers.kept(str(world), "maps", build, parts="w1")
    second = kept_answers.kept(str(world), "maps", build, parts="w1")
    assert first == second == {"views": [1, 2, 3]}
    assert len(calls) == 1
    assert list((world / kept_answers.KEPT_DIR).iterdir())


def test_a_kept_answer_is_sent_as_the_same_bytes(tmp_path):
    world = _world(tmp_path)
    answer = {"tuple": (1, 2.5, -0.0), "nan": math.nan, 3: "int key", "nested": [{"x": 1e-300}],
              "text": "Æsir — “quoted”"}
    build, calls = _counting(answer)
    built = kept_answers.kept(str(world), "maps", build)
    kept = kept_answers.kept(str(world), "maps", build)
    assert len(calls) == 1
    assert _sent(built) == _sent(kept) == _sent(answer)


def test_any_saved_file_moving_builds_it_again(tmp_path):
    world = _world(tmp_path)
    count = [0]

    def build():
        count[0] += 1
        return {"n": count[0]}

    assert kept_answers.kept(str(world), "maps", build) == {"n": 1}
    (world / "world_summary.json").write_text('{"towns": [1]}')
    assert kept_answers.kept(str(world), "maps", build) == {"n": 2}
    # A new file in a folder, and a file removed.
    (world / "plates" / "10-region.webp").write_bytes(b"plate")
    assert kept_answers.kept(str(world), "maps", build) == {"n": 3}
    (world / "plates" / "00-world.webp").unlink()
    assert kept_answers.kept(str(world), "maps", build) == {"n": 4}
    assert kept_answers.kept(str(world), "maps", build) == {"n": 4}


def test_caches_and_projection_warps_written_by_reads_do_not(tmp_path):
    world = _world(tmp_path)
    build, calls = _counting({"ok": True})
    kept_answers.kept(str(world), "maps", build)
    (world / ".map-tiles").mkdir()
    (world / ".map-tiles" / "tile.png").write_bytes(b"tile")
    (world / ".render-cache").mkdir()
    (world / ".render-cache" / "x.png").write_bytes(b"x")
    (world / "sky_names.json").write_text("{}")
    warps = world / "projections" / "equal-earth" / "presentation-v3"
    warps.mkdir(parents=True)
    (warps / "01_relief.png").write_bytes(b"warp")
    (world / "projection_sources").mkdir()
    for name in ("01_relief@1x.png", "01_relief@2x.png.cache.json", "02_biomes--canopy@2x.png"):
        (world / "projection_sources" / name).write_bytes(b"drawn")
    kept_answers.kept(str(world), "maps", build)
    assert len(calls) == 1
    # A projection sheet an author made is a map of the world, and so is the
    # build's own clean sheet.
    (world / "projections" / "equal-earth" / "world.png").write_bytes(b"sheet")
    kept_answers.kept(str(world), "maps", build)
    assert len(calls) == 2
    (world / "projection_sources" / "01_relief.png").write_bytes(b"sheet")
    kept_answers.kept(str(world), "maps", build)
    assert len(calls) == 3


def test_new_code_and_another_request_are_other_answers(tmp_path, monkeypatch):
    world = _world(tmp_path)
    build, calls = _counting({"ok": True})
    kept_answers.kept(str(world), "gazetteer-entry", build, parts=["w1", "realms:C1"])
    kept_answers.kept(str(world), "gazetteer-entry", build, parts=["w1", "realms:C2"])
    assert len(calls) == 2
    kept_answers.kept(str(world), "gazetteer-entry", build, parts=["w1", "realms:C1"])
    assert len(calls) == 2
    monkeypatch.setattr(kept_answers, "_code_revision", lambda: "a later build")
    kept_answers.kept(str(world), "gazetteer-entry", build, parts=["w1", "realms:C1"])
    assert len(calls) == 3


def test_a_folder_outside_the_world_it_reads_is_part_of_the_key(tmp_path):
    world = _world(tmp_path)
    scenes = tmp_path / "scenes"
    scenes.mkdir()
    build, calls = _counting({"ok": True})
    kept_answers.kept(str(world), "lore-map", build, roots=(str(scenes),))
    kept_answers.kept(str(world), "lore-map", build, roots=(str(scenes),))
    assert len(calls) == 1
    (scenes / "scene_1").mkdir()
    (scenes / "scene_1" / "scene.json").write_text("{}")
    kept_answers.kept(str(world), "lore-map", build, roots=(str(scenes),))
    assert len(calls) == 2


def test_an_answer_the_files_moved_under_is_handed_out_but_not_kept(tmp_path):
    world = _world(tmp_path)
    count = [0]

    def build():
        count[0] += 1
        if count[0] == 1:
            (world / "world_summary.json").write_text('{"towns": [2]}')
        return {"n": count[0]}

    assert kept_answers.kept(str(world), "maps", build) == {"n": 1}
    assert kept_answers.kept(str(world), "maps", build) == {"n": 2}
    assert kept_answers.kept(str(world), "maps", build) == {"n": 2}


def test_two_requests_at_once_build_it_once(tmp_path):
    world = _world(tmp_path)
    started = threading.Event()
    calls = []

    def build():
        calls.append(1)
        started.set()
        time.sleep(0.2)
        return {"ok": True}

    answers = []
    threads = [threading.Thread(target=lambda: answers.append(
        kept_answers.kept(str(world), "maps", build))) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert answers == [{"ok": True}] * 3
    assert len(calls) == 1


def test_a_world_moved_while_its_answer_was_built_is_not_made_again(tmp_path):
    world = _world(tmp_path)
    moved = tmp_path / "worlds" / "w1-renamed"

    def build():
        os.rename(world, moved)
        return {"ok": True}

    assert kept_answers.kept(str(world), "maps", build) == {"ok": True}
    assert not world.exists()
    assert not (moved / kept_answers.KEPT_DIR).exists()


def test_an_unreadable_kept_file_is_built_again(tmp_path):
    world = _world(tmp_path)
    build, calls = _counting({"ok": True})
    kept_answers.kept(str(world), "maps", build)
    for path in (world / kept_answers.KEPT_DIR).iterdir():
        key = path.read_text().split("\n", 1)[0]
        path.write_text(key + "\n{broken")
    assert kept_answers.kept(str(world), "maps", build) == {"ok": True}
    assert len(calls) == 2


def test_the_warm_up_skips_a_folder_with_no_saved_world(tmp_path, monkeypatch):
    world = _world(tmp_path)
    monkeypatch.setattr(kept_answers, "map_catalog", lambda *_args: (_ for _ in ()).throw(AssertionError))
    kept_answers.warm("w1", str(world))
    assert not (world / kept_answers.KEPT_DIR).exists()


def test_kept_answers_are_a_cache_of_the_world():
    from world.storage import classify_path
    assert classify_path(f"{kept_answers.KEPT_DIR}/maps-0123.json") == "derived_cache"


def test_a_file_outside_the_world_can_be_part_of_the_key(tmp_path):
    world = _world(tmp_path)
    settings = tmp_path / "performance.json"
    build, calls = _counting({"ok": True})
    kept_answers.kept(str(world), "map-names", build, roots=(settings,))
    settings.write_text('{"kernels": "compiled"}')
    kept_answers.kept(str(world), "map-names", build, roots=(settings,))
    kept_answers.kept(str(world), "map-names", build, roots=(settings,))
    assert len(calls) == 2


def test_the_warm_up_tries_again_when_the_jobs_last_writes_land(tmp_path, monkeypatch):
    world = _world(tmp_path)
    (world / "world_data.npz").write_bytes(b"fields")
    monkeypatch.setattr(kept_answers, "WARM_SETTLE_SECONDS", 0.0)
    calls = []

    def catalog(world_id, world_dir):
        calls.append(1)

        def build():
            if len(calls) == 1:
                (world / "manifest.json").write_text('{"project_status": "completed"}')
            return {"views": []}
        return kept_answers.kept(world_dir, "maps", build, parts=world_id)

    monkeypatch.setattr(kept_answers, "map_catalog", catalog)
    kept_answers.warm("w1", str(world))
    assert len(calls) == 2
    assert kept_answers.held(str(world), "maps", parts="w1")


def test_post_build_warm_keeps_the_geography_needed_by_the_first_gazetteer(tmp_path, monkeypatch):
    from test_geosites import _world as make_geology
    from world import geosites, map_tile_pool, map_tiles, underworld

    root = make_geology(tmp_path)
    monkeypatch.setattr(kept_answers, "map_catalog", lambda *_: {})
    monkeypatch.setattr(kept_answers, "held", lambda *_, **__: True)
    monkeypatch.setattr(map_tiles, "keep_source", lambda _: True)
    monkeypatch.setattr(map_tile_pool, "target", lambda _: None)
    kept_answers.warm(root.name, str(root))

    cache = root / geosites.CACHE_DIR
    assert (cache / geosites.CACHE_FILE).is_file()
    assert (cache / underworld.CACHE_FILE).is_file()


def test_kept_arrays_come_back_with_their_dtypes_and_values(tmp_path):
    import numpy as np
    world = _world(tmp_path)
    arrays = {"mask": np.array([[True, False]]), "slope": np.array([0.1, -2.5], dtype=np.float32),
              "points": np.arange(6, dtype=np.float64).reshape(3, 2), "text": np.asarray('{"a": 1}'),
              "empty": np.zeros((0, 2))}
    build, calls = _counting(arrays)
    kept_answers.kept_arrays(str(world), "tile-source", build, parts=1)
    again = kept_answers.kept_arrays(str(world), "tile-source", build, parts=1)
    assert len(calls) == 1
    assert kept_answers.arrays_held(str(world), "tile-source", parts=1)
    assert set(again) == set(arrays)
    for name, value in arrays.items():
        assert again[name].dtype == value.dtype and again[name].shape == value.shape
        assert again[name].tobytes() == value.tobytes()
    (world / "world_summary.json").write_text('{"towns": [1]}')
    assert not kept_answers.arrays_held(str(world), "tile-source", parts=1)
    kept_answers.kept_arrays(str(world), "tile-source", build, parts=1)
    assert len(calls) == 2
    # One bundle a request, written over when its files move.
    assert len([p for p in (world / kept_answers.KEPT_DIR).iterdir() if p.suffix == ".npz"]) == 1


def test_library_warm_only_builds_a_missing_catalogue_on_an_idle_machine(tmp_path, monkeypatch):
    from studio_routes.world_reference_reads import get_maps
    from world.jobs import MEMORY_GATE, REGISTRY
    folder = str(_world(tmp_path))
    occupied = []
    builds = []
    monkeypatch.setattr(MEMORY_GATE, "occupant", lambda: None)
    monkeypatch.setattr(REGISTRY, "active_snapshot", lambda: occupied)
    monkeypatch.setattr(kept_answers, "held", lambda *args, **kwargs: bool(builds))
    monkeypatch.setattr(kept_answers, "map_catalog", lambda wid, path: builds.append((wid, path)))
    occupied.append("building")
    assert get_maps("w1", folder, {"part": ["warm"]}, {}).body == {} and not builds
    occupied.clear()
    from pathlib import Path
    legacy = Path(folder) / "world_data.npz"
    legacy.touch()
    assert get_maps("w1", folder, {"part": ["warm"]}, {}).body == {} and not builds
    legacy.unlink()
    for _ in range(2):
        assert get_maps("w1", folder, {"part": ["warm"]}, {}).body == {}
    assert builds == [("w1", folder)]


def _fresh_process(monkeypatch):
    """Forget the digests this process has read, as a new session would."""
    monkeypatch.setattr(kept_answers, "_DIGESTS", {})
    monkeypatch.setattr(kept_answers, "_KEPT_DIGESTS", {})


def _tile_parts(world, build):
    from world.map_tiles import SOURCE_PARTS, _parts_inputs
    return kept_answers.kept_arrays(str(world), SOURCE_PARTS, build, **_parts_inputs(str(world)))


def test_a_copied_or_touched_world_keeps_its_tile_parts(tmp_path, monkeypatch):
    """YT14: the map tiles' river courses were made again for a copied world
    (new inodes and change times) or a touched file; the key is the bytes."""
    import shutil
    import numpy as np
    from world.map_tiles import source_parts_held
    world = _world(tmp_path)
    (world / "world_data.npz").write_bytes(b"fields" * 1000)
    build, calls = _counting({"courses": np.arange(4)})
    _tile_parts(world, build)
    # Touched: new modification and change times, the same bytes.
    later = time.time() + 60
    for path in (world / "world_data.npz", world / "world_summary.json"):
        os.utime(path, (later, later))
    _fresh_process(monkeypatch)
    _tile_parts(world, build)
    # Copied without its times (cp -R): every stamp is new.
    copy = tmp_path / "worlds" / "w1-copy"
    shutil.copytree(world, copy, copy_function=shutil.copy)
    _fresh_process(monkeypatch)
    _tile_parts(copy, build)
    assert len(calls) == 1
    # The map catalogue of the copy's first open reads its files once and
    # keeps their digests; a new session reads none of them.
    kept_answers.files_stamp(str(copy))
    read = []
    real = kept_answers._content_digest
    monkeypatch.setattr(kept_answers, "_content_digest",
                        lambda path, stamp: read.append(path) or real(path, stamp))
    _fresh_process(monkeypatch)
    assert source_parts_held(str(copy))
    assert read == []


def test_an_edit_to_the_saved_fields_still_makes_the_tile_parts_again(tmp_path, monkeypatch):
    import numpy as np
    world = _world(tmp_path)
    data = world / "world_data.npz"
    data.write_bytes(b"fields" * 1000)
    build, calls = _counting({"courses": np.arange(4)})
    _tile_parts(world, build)
    # The same size, and its modification time put back: only the bytes moved.
    stat = data.stat()
    data.write_bytes(b"FIELDS" * 1000)
    os.utime(data, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    _tile_parts(world, build)
    assert len(calls) == 2
    # And in a new session, with the digests kept on disk.
    _fresh_process(monkeypatch)
    _tile_parts(world, build)
    assert len(calls) == 2
    data.write_bytes(b"fields" * 999 + b"edited")
    _fresh_process(monkeypatch)
    _tile_parts(world, build)
    assert len(calls) == 3
    # A sheet is not what tiles are drawn from; a new river graph is.
    (world / "plates" / "00-world.webp").unlink()
    _tile_parts(world, build)
    assert len(calls) == 3
    (world / "hydrology_graph.json").write_text("{}")
    _tile_parts(world, build)
    assert len(calls) == 4


def test_quiet_open_primes_shared_dossier_readings_without_building_pages(tmp_path, monkeypatch):
    import numpy as np
    from world import food_web, gazetteer, hazard_maps, server_activity

    np.savez(tmp_path / "world_data.npz", land=np.ones((4, 8), dtype=bool))
    calls = []
    waits = []

    def quiet(seconds, limit):
        waits.append(limit)
        return len(waits) > 1 or limit > 30

    monkeypatch.setattr(server_activity, "wait_for_quiet", quiet)
    monkeypatch.setattr(food_web, "presence", lambda *_, **kw: calls.append("food"))
    monkeypatch.setattr(hazard_maps, "available", lambda fields, view: view == "storm_climate")
    monkeypatch.setattr(hazard_maps, "storms", lambda *_: calls.append("storms"))
    monkeypatch.setattr(gazetteer, "build_gazetteer_entry", lambda *_: calls.append("page"))
    kept_answers.warm_dossiers_when_quiet(str(tmp_path))
    assert "storms" in calls and "food" in calls and "page" not in calls
    calls.clear()
    monkeypatch.setattr("world.low_memory.saved_profile", lambda _: "low_memory")
    kept_answers.warm_dossiers_when_quiet(str(tmp_path))
    assert not calls


def test_an_installed_builds_update_keeps_the_answers_that_name_their_version(tmp_path, monkeypatch):
    from world import build_stamp
    world = _world(tmp_path)
    build, calls = _counting({"maps": []})
    monkeypatch.setattr(kept_answers.sys, "frozen", True, raising=False)
    monkeypatch.setattr(build_stamp, "release_line", lambda version=None: "1.3")
    monkeypatch.setattr(kept_answers, "_code_revision", lambda: "1.3")
    kept_answers.kept(str(world), "maps", build, parts="w1")
    kept_answers.kept(str(world), "gazetteer-entry", build, parts="w1")
    assert len(calls) == 2
    # A patch: a new code revision, the same release line and versions.
    monkeypatch.setattr(kept_answers, "_code_revision", lambda: "1.3.1")
    kept_answers.kept(str(world), "maps", build, parts="w1")
    assert len(calls) == 2
    # An answer that names no version follows the code revision.
    kept_answers.kept(str(world), "gazetteer-entry", build, parts="w1")
    assert len(calls) == 3
    # A bumped product version, or a new release line, makes it again.
    monkeypatch.setitem(kept_answers.PRODUCT_VERSIONS, "maps", (42, 2, 99))
    kept_answers.kept(str(world), "maps", build, parts="w1")
    assert len(calls) == 4
    monkeypatch.setattr(build_stamp, "release_line", lambda version=None: "1.4")
    kept_answers.kept(str(world), "maps", build, parts="w1")
    assert len(calls) == 5
    # A source checkout keeps the code revision for every answer.
    monkeypatch.setattr(kept_answers.sys, "frozen", False)
    kept_answers.kept(str(world), "maps", build, parts="w1")
    assert len(calls) == 6


def test_the_kept_catalogue_version_follows_the_catalogue_schema():
    from world.map_catalog import MAP_CATALOG_SCHEMA_VERSION, MAP_CONTRACT_SCHEMA_VERSION
    assert kept_answers.PRODUCT_VERSIONS["maps"][:2] == (MAP_CATALOG_SCHEMA_VERSION,
                                                         MAP_CONTRACT_SCHEMA_VERSION)


def test_a_continents_drawn_tiles_do_not_move_the_worlds_answers(tmp_path):
    world = _world(tmp_path)
    (world / "continents" / "2").mkdir(parents=True)
    (world / "continents" / "2" / "continent.json").write_text("{}")
    build, calls = _counting({"maps": []})
    kept_answers.kept(str(world), "maps", build, parts="w1")
    cache = world / "continents" / "2" / ".tile_cache"
    cache.mkdir()
    (cache / "tile").write_bytes(b"png")
    kept_answers.kept(str(world), "maps", build, parts="w1")
    assert len(calls) == 1
    (world / "continents" / "2" / "continent.json").write_text('{"status": "generated"}')
    kept_answers.kept(str(world), "maps", build, parts="w1")
    assert len(calls) == 2


def test_a_library_written_after_the_map_keeps_the_tile_parts(tmp_path, monkeypatch):
    """A new world's lore, arms, flags and city plans land in its summary, and
    its library beside it, minutes after its map is ready: the tile source its
    build kept stays good, and a changed name or terrain edit still moves it."""
    import json
    import numpy as np
    from world.map_tiles import source_parts_held
    world = _world(tmp_path)
    (world / "world_data.npz").write_bytes(b"fields" * 1000)
    summary = world / "world_summary.json"
    summary.write_text(json.dumps({"names": {"world": "A"}}))
    build, calls = _counting({"courses": np.arange(4)})
    _tile_parts(world, build)
    summary.write_text(json.dumps({"names": {"world": "A"}, "lore": {"x": 1}, "arms": [1],
                                   "lore_presentation": {}, "flags": {}, "city_plans": [2]}))
    (world / "atlas.pdf").write_bytes(b"library")
    _fresh_process(monkeypatch)
    assert source_parts_held(str(world))
    _tile_parts(world, build)
    assert len(calls) == 1
    summary.write_text(json.dumps({"names": {"world": "B"}}))
    assert not source_parts_held(str(world))


def test_the_catalogue_waits_for_the_library(tmp_path, monkeypatch):
    """A catalogue made while the library is written is stale when it is done."""
    from world import map_tile_pool, map_tiles, publication_work
    world = _world(tmp_path)
    (world / "world_data.npz").write_bytes(b"fields")
    made = []
    monkeypatch.setattr(kept_answers, "map_catalog", lambda *a, **k: made.append("maps"))
    monkeypatch.setattr(kept_answers, "held", lambda *a, **k: True)
    monkeypatch.setattr(map_tiles, "keep_source", lambda *a: made.append("source") or True)
    monkeypatch.setattr(map_tile_pool, "target", lambda *a: False)
    monkeypatch.setattr(publication_work, "writing", lambda *a: True)
    kept_answers.warm("w1", str(world))
    assert made == ["source"]
    monkeypatch.setattr(publication_work, "writing", lambda *a: False)
    kept_answers.warm("w1", str(world))
    assert made == ["source", "maps", "source"]

    # The server makes it once, when it is quiet; not for one that is busy.
    made.clear()
    monkeypatch.setattr(kept_answers, "WARM_SETTLE_SECONDS", 0)
    quiet = iter([False, True])
    monkeypatch.setattr(kept_answers, "_idle_open", lambda *a, **k: next(quiet))
    kept_answers.keep_catalogue_when_quiet(str(world)).join(10)
    assert made == ["maps"]
    monkeypatch.setattr(kept_answers, "_idle_open", lambda *a, **k: False)
    kept_answers.keep_catalogue_when_quiet(str(world)).join(10)
    assert made == ["maps"]


def test_a_note_placed_on_the_map_is_a_change(tmp_path):
    """An imported note's pins are saved in its batch's hidden ``.import``
    folder. Hidden folders were taken for caches, so the map kept its answer
    from before the pin and "Show note on world map" had nothing to open."""
    world = _world(tmp_path)
    batch = world / "codex" / "Imported lore" / "lore-1" / ".import"
    batch.mkdir(parents=True)
    build, calls = _counting({"features": []})
    kept_answers.kept(str(world), "lore-map", build)
    (batch / "locations.json").write_text('{"points": {"a": {"lat": 1, "lon": 2}}}')
    kept_answers.kept(str(world), "lore-map", build)
    assert len(calls) == 2
    # A cache beside it is still no change.
    (batch.parent / ".tile_cache").mkdir()
    (batch.parent / ".tile_cache" / "x.png").write_bytes(b"tile")
    kept_answers.kept(str(world), "lore-map", build)
    assert len(calls) == 2
