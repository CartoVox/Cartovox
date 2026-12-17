"""Drawn-tile caches and the Settings map pace (FK-5).

The pace changes how many cores a build may use and how much of a drawn
tile is kept. It does not change a world. A cached tile is the bytes just
drawn, and a rebuild's new key never reads the previous file.
"""
from __future__ import annotations

import hashlib
import json
import os
import resource
import time
from pathlib import Path

import numpy as np
import pytest

from test_continent_generation import small_tiles  # noqa: F401
from world import performance, region_steps as rs, tile_disk
from world.continent_catalog import Choices


def _percentile(samples, fraction):
    ordered = sorted(samples)
    index = int(round((len(ordered) - 1) * fraction))
    return ordered[index]


def _cache_bytes(folder: Path) -> int:
    total = 0
    for path in folder.iterdir():
        if path.is_file() and path.name != tile_disk.SCHEMA_NAME and ".tmp" not in path.name:
            total += path.stat().st_size
    return total


@pytest.fixture
def machine(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    monkeypatch.delenv(performance.CORES_ENV, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 12)
    performance._CORES_SEEN.update(stamp=None, value=None, pace=None)
    return tmp_path


def test_pace_ceilings_budgets_and_the_untouched_file(machine):
    assert performance.read()["map_pace"] == "adaptive"
    assert performance.usable_cpus() == 12
    assert performance.tile_ram_budget() >= performance.QUIET_TILE_RAM
    assert performance.tile_ram_budget() <= performance.UNLEASHED_TILE_RAM
    performance.save({"map_pace": "quiet"})
    stored = json.loads((machine / performance.FILENAME).read_text())
    assert stored["map_pace"] == "quiet"
    assert stored["build_cores"] is None and stored["build_priority"] == "normal"
    assert performance.usable_cpus() == 1
    assert performance.tile_ram_budget() == 128 * 1024 ** 2
    assert performance.tile_disk_budget() == 192 * 1024 ** 2
    performance.save({"build_cores": 4, "map_pace": "unleashed"})
    assert performance.usable_cpus() == 4
    assert performance.tile_ram_budget() == 5 * 1024 ** 3 // 2
    assert performance.tile_disk_budget() == 3 * 1024 ** 3 // 2
    performance.save({"build_cores": None, "map_pace": "balanced"})
    assert performance.usable_cpus() == 6
    assert performance.tile_ram_budget() == 512 * 1024 ** 2
    assert performance.tile_disk_budget() == 512 * 1024 ** 2
    performance.save({"map_pace": "adaptive"})
    assert "map_pace" not in json.loads((machine / performance.FILENAME).read_text())
    assert performance.usable_cpus() == 12
    for bad in ("turbo", 1, True):
        with pytest.raises(ValueError):
            performance.save({"map_pace": bad})
    with pytest.raises(ValueError):
        performance.save({"threads": 3})


def test_the_environment_replaces_the_pace(machine, monkeypatch):
    performance.save({"map_pace": "quiet"})
    monkeypatch.setenv(performance.CORES_ENV, "4")
    assert performance.usable_cpus() == 4


def test_adaptive_budgets_follow_free_memory(machine, monkeypatch):
    monkeypatch.setattr("world.plate_memory.machine_memory", lambda: (8 * 1024 ** 3, 16 * 1024 ** 3))
    ram = performance.tile_ram_budget()
    assert ram == 1024 ** 3
    span = performance.UNLEASHED_TILE_RAM - performance.QUIET_TILE_RAM
    frac = (ram - performance.QUIET_TILE_RAM) / span
    expect = int(round(performance.QUIET_TILE_DISK + frac * (
        performance.UNLEASHED_TILE_DISK - performance.QUIET_TILE_DISK)))
    assert performance.tile_disk_budget() == expect
    monkeypatch.setattr("world.plate_memory.machine_memory", lambda: (1024, 16 * 1024 ** 3))
    assert performance.tile_ram_budget() == performance.QUIET_TILE_RAM


def test_disk_tiles_match_stay_under_the_cap_and_miss_after_a_new_key(tmp_path, monkeypatch):
    monkeypatch.setattr(performance, "tile_disk_budget", lambda: 64 * 1024 ** 2)
    world = tmp_path / "world"
    neutral = world / "preview.png"
    world.mkdir()
    neutral.write_bytes(b"preview-neutral")
    before = hashlib.sha256(neutral.read_bytes()).hexdigest()
    body = os.urandom(200_000)
    base = ("png", str(world), 1, "rev-a", "relief", None, None, "atlas", "plain", None, 0, 0)
    cold, warm = [], []
    for index in range(21):
        key = base + (index,)
        started = time.perf_counter()
        assert tile_disk.load(key) is None
        tile_disk.store(key, body)
        cold.append(time.perf_counter() - started)
        started = time.perf_counter()
        assert tile_disk.load(key) == body
        warm.append(time.perf_counter() - started)
    region = ("png", str(world), "r0123456789", "standard", "rev-a", "relief", None,
              "atlas", "plain", None, None, None, 0, 0, 0)
    tile_disk.store(region, b"region-tile")
    assert tile_disk.load(region) == b"region-tile"
    assert (world / "regions" / "r0123456789" / ".tile_cache").is_dir()
    choices = Choices(include=("forest",), parameters=(("season", "summer"),),
                      overlays=(("tracks", True),))
    named = ("png", str(world), 1, "rev-a", "biomes", None, None, choices, "stamp", None, 2, 1, 4)
    tile_disk.store(named, b"named")
    assert tile_disk.load(named) == b"named"
    stale = ("png", str(world), 1, "rev-b", "relief", None, None, "atlas", "plain", None, 0, 0, 0)
    assert tile_disk.load(stale) is None
    assert tile_disk.load(base + (0,)) == body
    folder = world / "continents" / "1" / ".tile_cache"
    assert (folder / tile_disk.SCHEMA_NAME).read_text(encoding="utf-8").strip() == tile_disk.SCHEMA
    (folder / tile_disk.SCHEMA_NAME).write_text("other-schema\n", encoding="utf-8")
    (folder / "leftover").write_bytes(b"old-rules")
    assert tile_disk.load(named) is None
    assert not (folder / "leftover").exists()
    monkeypatch.setattr(performance, "tile_disk_budget", lambda: 2500)
    small = b"q" * 1000
    for index in range(6):
        tile_disk.store(("png", str(world), 1, "cap", "relief", None, None, "atlas", "plain",
                         None, 0, 0, index), small)
    assert _cache_bytes(folder) <= 2500
    survivors = [path for path in folder.iterdir()
                 if path.is_file() and path.name != tile_disk.SCHEMA_NAME and ".tmp" not in path.name]
    assert survivors and len(survivors) <= 2
    assert all(path.stat().st_size == 1000 for path in survivors)
    tile_disk.store(base + (0,), b"z" * 3000)
    assert tile_disk.load(base + (0,)) is None
    assert _cache_bytes(folder) <= 2500
    assert hashlib.sha256(neutral.read_bytes()).hexdigest() == before
    cold_p50, cold_p95 = _percentile(cold, 0.50), _percentile(cold, 0.95)
    warm_p50, warm_p95 = _percentile(warm, 0.50), _percentile(warm, 0.95)
    rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(f"FK5 synthetic cold_p50={cold_p50:.6f}s cold_p95={cold_p95:.6f}s "
          f"warm_p50={warm_p50:.6f}s warm_p95={warm_p95:.6f}s rss_kb={rss_kb}")
    assert warm_p50 < cold_p50


def test_shared_finer_arrays_are_reused_and_a_caller_cannot_change_them(tmp_path, monkeypatch):
    monkeypatch.setattr(performance, "tile_ram_budget", lambda: 64)
    rs.clear_field_cache()
    paths = []
    for index in range(3):
        path = tmp_path / f"{index}.npz"
        np.savez(path, elevation=np.full(16, index, dtype=np.float32))
        paths.append(path)
    calls = {"n": 0}
    real = rs.read_tile_fields

    def counting(path, names):
        calls["n"] += 1
        return real(path, names)

    monkeypatch.setattr(rs, "read_tile_fields", counting)
    first = rs.cached_tile_fields(str(paths[0]), ("elevation",))
    again = rs.cached_tile_fields(str(paths[0]), ("elevation",))
    assert calls["n"] == 1
    assert np.array_equal(first["elevation"], np.full(16, 0, dtype=np.float32))
    first["elevation"][0] = 999
    assert rs.cached_tile_fields(str(paths[0]), ("elevation",))["elevation"][0] == 0
    assert again["elevation"][0] == 0
    for path in paths[1:]:
        rs.cached_tile_fields(str(path), ("elevation",))
    calls["n"] = 0
    rs.cached_tile_fields(str(paths[0]), ("elevation",))
    assert calls["n"] == 1
    monkeypatch.setattr(performance, "tile_ram_budget", lambda: 16)
    rs.clear_field_cache()
    calls["n"] = 0
    rs.cached_tile_fields(str(paths[0]), ("elevation",))
    rs.cached_tile_fields(str(paths[0]), ("elevation",))
    assert calls["n"] == 2
    rs.clear_field_cache()


def _source_hashes(world: Path) -> dict:
    out = {}
    root = world / "continents"
    if not root.is_dir():
        return out
    for folder, _dirs, files in os.walk(root):
        if ".tile_cache" in Path(folder).parts:
            continue
        for name in files:
            if not name.endswith((".npz", ".png")):
                continue
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                out[os.path.relpath(path, world)] = hashlib.sha256(handle.read()).hexdigest()
    return out


def test_a_cached_continent_tile_matches_a_fresh_draw_and_a_rebuild_misses(
        tmp_path, small_tiles, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    performance._CORES_SEEN.update(stamp=None, value=None, pace=None)
    from test_continent_generation import _hashes, _saved_world
    from world import continent_generation as gen
    from world import continent_views as cv
    from world import continents as cn
    world = _saved_world(tmp_path, name="fk5")
    gen.generate(str(world), 1, workers=1)
    before = _hashes(world)
    sources = _source_hashes(world)
    cv._TILES.clear()
    started = time.perf_counter()
    fresh = cv.render_tile(str(world), 1, "relief", 0, 0, 0)
    cold = time.perf_counter() - started
    cv._TILES.clear()
    started = time.perf_counter()
    warm = cv.render_tile(str(world), 1, "relief", 0, 0, 0)
    cached = time.perf_counter() - started
    assert warm == fresh
    assert _hashes(world) == before
    assert _source_hashes(world) == sources
    folder = world / "continents" / "1" / ".tile_cache"
    stored = [path for path in folder.iterdir()
              if path.is_file() and path.name != tile_disk.SCHEMA_NAME]
    assert stored
    stored[0].write_bytes(b"STALE")
    record_path = Path(cn.record_path(str(world), 1))
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["world"]["generation_digest"] = "rebuilt-for-the-cache-proof"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    cv._TILES.clear()
    rebuilt = cv.render_tile(str(world), 1, "relief", 0, 0, 0)
    assert rebuilt != b"STALE"
    assert rebuilt == fresh
    assert _hashes(world) == before
    assert _source_hashes(world) == sources
    print(f"FK5 continent cold={cold:.3f}s warm={cached:.3f}s bytes={len(fresh)}")


def test_a_tile_drawn_by_other_code_is_not_served(tmp_path, monkeypatch):
    """The files outlive the process: an update or a retuned look draws under
    a new app revision, and the old file must not answer for it."""
    from world import render_cache
    world = tmp_path / "world"
    (world / "continents" / "1").mkdir(parents=True)
    key = ("png", str(world), 1, "rev", "relief", None, None, "natural", 0, None, 2, 0, 0)
    monkeypatch.setattr(render_cache, "app_revision", lambda: "build-a")
    tile_disk.store(key, b"drawn by a")
    assert tile_disk.load(key) == b"drawn by a"
    monkeypatch.setattr(render_cache, "app_revision", lambda: "build-b")
    assert tile_disk.load(key) is None
