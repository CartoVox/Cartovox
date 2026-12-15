"""The ES-1 geometry cache (world/geometry_cache.py;
docs/design/es1-geometry-reader.md, part 3)."""

import os
import shutil
import threading
import time

import numpy as np
import pytest

import es1_worlds
from world import field_blocks as fb
from world import geometry_cache as gc
from world import trade_geometry as tg


def _key(name="a", **kw):
    values = dict(source_digest="s", frame="f", extent="e", level="l", fields=("land",),
                  edits_digest="x", pins_digest="p", model_version="m")
    values.update(kw)
    return gc.CacheKey(**values)._replace(extent=name)


def test_every_part_of_the_key_counts():
    base = _key()
    for field in gc.CacheKey._fields:
        other = base._replace(**{field: ("other",) if field == "fields" else "other"})
        assert other != base


def test_least_recently_used_values_go_first_past_the_byte_limit():
    cache = gc.GeometryCache(max_bytes=3000)
    for name in "abc":
        cache.get(_key(name), lambda: np.zeros(1000, np.uint8))
    assert len(cache) == 3 and cache.bytes == 3000
    cache.get(_key("a"), lambda: pytest.fail("held"))  # a is now the newest
    cache.get(_key("d"), lambda: np.zeros(1000, np.uint8))
    assert _key("b") not in cache and _key("a") in cache and _key("c") in cache
    assert cache.stats["evicted"] == 1 and cache.stats["hits"] == 1
    big = cache.get(_key("e"), lambda: np.zeros(5000, np.uint8))
    assert big.size == 5000 and _key("e") not in cache and cache.stats["too_big"] == 1
    held = cache.get(_key("a"), lambda: None)
    with pytest.raises(ValueError):
        held[0] = 1


def test_simultaneous_readers_share_one_build_and_its_error():
    cache = gc.GeometryCache()
    builds = []
    gate = threading.Event()

    def build():
        builds.append(1)
        gate.wait(5)
        return {"value": np.arange(4)}

    results = []
    threads = [threading.Thread(target=lambda: results.append(cache.get(_key("s"), build)))
               for _ in range(6)]
    for thread in threads:
        thread.start()
    time.sleep(0.2)
    gate.set()
    for thread in threads:
        thread.join(5)
    assert len(builds) == 1 and len(results) == 6
    assert all(r is results[0] for r in results)
    assert cache.stats["shared"] == 5

    def broken():
        time.sleep(0.2)
        raise RuntimeError("no")

    errors = []

    def ask():
        try:
            cache.get(_key("x"), broken)
        except RuntimeError as error:
            errors.append(error)

    threads = [threading.Thread(target=ask) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert len(errors) == 3 and _key("x") not in cache
    assert cache.get(_key("x"), lambda: 7) == 7


def test_a_source_that_changes_while_it_is_read_publishes_nothing(tmp_path):
    world = es1_worlds.globe(tmp_path / "globe")
    reader = fb.open_world(world)
    cache = gc.GeometryCache()

    def build():
        es1_worlds.write_world(world, {"radius_km": 6371.0},
                               es1_worlds.arrays_for(*es1_worlds.globe_land()))
        return np.zeros(3)

    with pytest.raises(fb.StaleSource):
        cache.get(_key("w"), build, stamp=reader.stamp, check=reader.check)
    assert _key("w") not in cache and cache.stats["stale"] == 1


def test_the_graph_is_cached_under_its_world_and_scope(tmp_path):
    world = es1_worlds.globe(tmp_path / "globe")
    cache = gc.GeometryCache()
    first = tg.build_trade_graph(world, {"block": 8}, cache=cache)
    again = tg.build_trade_graph(world, {"block": 8}, cache=cache)
    assert again is first and cache.stats["hits"] == 1
    other = tg.build_trade_graph(world, {"block": 16}, cache=cache)
    assert other is not first
    key = gc.key_for(world, "g", "e", "l", ["realm", "land"], tg.MODEL_VERSION)
    assert key.fields == ("land", "realm")
    # An author's edit or pin, or a new revision, is a new key.
    with open(os.path.join(world, "overrides.json"), "w") as handle:
        handle.write("{}")
    assert gc.key_for(world, "g", "e", "l", ["land"], "m").edits_digest != key.edits_digest
    with open(os.path.join(world, "history_pins.json"), "w") as handle:
        handle.write("[]")
    assert gc.key_for(world, "g", "e", "l", ["land"], "m").pins_digest != key.pins_digest
    from world.manifest import atomic_write_json
    atomic_write_json(os.path.join(world, "world.json"), {"active_revision": "r9"})
    assert gc.key_for(world, "g", "e", "l", ["land"], "m").source_digest != key.source_digest
    assert tg.build_trade_graph(world, {"block": 8}, cache=cache) is not first
    copy = shutil.copytree(world, tmp_path / "copy")
    assert gc.source_digest(str(copy)) != gc.source_digest(world)
