"""Two worlds with biomes of their own, read at the same moment.

The biome table belongs to the world being read (world/custom_biomes.py
BiomeTable, held in a context variable): a request, a job and every pool
worker it hands work to reads its own world's names, colours and stand-ins,
never the world another thread is reading.
"""
from __future__ import annotations

import contextvars
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from world import custom_biomes
from world.biomes import BIOME_COLORS, BIOME_HOSTS, BIOME_INDEX, BIOME_NAMES, BIOMES

ASHWOOD = {"id": "custom_1", "name": "Ashwood", "colour": "#7a4b8c", "symbol": "conifer",
           "kind": "conifer_forest"}
GLASSWOLD = {"id": "custom_1", "name": "Glasswold", "colour": "#20c0b0", "symbol": "dune",
             "kind": "desert"}
SLOT = BIOME_INDEX["custom_1"]


def _world(root, name, biome):
    folder = root / name
    folder.mkdir()
    (folder / "world_config.json").write_text(json.dumps({"custom_biomes": [biome]}), encoding="utf-8")
    return folder


@pytest.fixture
def worlds(tmp_path):
    return {"Ashwood": _world(tmp_path, "ash", ASHWOOD), "Glasswold": _world(tmp_path, "glass", GLASSWOLD)}


@pytest.fixture(autouse=True)
def _quick_switches():
    # Threads hand over every few microseconds, so reads interleave.
    before = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    yield
    sys.setswitchinterval(before)


def _seen():
    """What every kind of reader says of the first slot, in this context."""
    from world import map_illustration
    from world.biome_traits import get_vocabulary
    time.sleep(0)
    seen = {"name": BIOME_NAMES[SLOT], "row": BIOMES[SLOT][1],
            "colour": tuple(int(v) for v in BIOME_COLORS[SLOT])}
    time.sleep(0)
    seen["host"] = custom_biomes.host_key("custom_1")
    seen["hosts"] = int(BIOME_HOSTS[SLOT])
    seen["vocabulary"] = get_vocabulary().labels[SLOT]
    time.sleep(0)
    seen["paint"] = tuple(int(v) for v in map_illustration.PAINT_COLORS[SLOT])
    seen["listed"] = custom_biomes.listed(SLOT)
    seen["reading"] = (custom_biomes.reading(SLOT) or {}).get("name")
    return seen


def _expected(biome):
    host = custom_biomes.KINDS[biome["kind"]][0]
    colour = custom_biomes.rgb(biome["colour"])
    return {"name": biome["name"], "row": biome["name"], "colour": colour, "host": host,
            "hosts": BIOME_INDEX[host], "vocabulary": biome["name"], "paint": colour,
            "listed": True, "reading": biome["name"]}


def _hammer(work, count=8):
    """``work(index)`` on ``count`` threads started together; their results."""
    start = threading.Barrier(count)
    results = [None] * count
    errors = []

    def run(index):
        try:
            start.wait()
            results[index] = work(index)
        except BaseException as error:  # reported by the test, not lost
            errors.append(error)

    threads = [threading.Thread(target=run, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors
    return results


def test_two_worlds_read_at_once_each_see_their_own_biomes(worlds):
    names = list(worlds)

    def work(index):
        name = names[index % 2]
        wrong = []
        for _ in range(150):
            with custom_biomes.world_biomes(str(worlds[name])):
                seen = _seen()
            if seen != _expected(ASHWOOD if name == "Ashwood" else GLASSWOLD):
                wrong.append(seen)
        return name, wrong

    for name, wrong in _hammer(work):
        assert not wrong, (name, wrong[:2])


def test_requests_on_their_own_contexts_never_share_a_world(worlds, tmp_path):
    """As studio.py serves them: each request in a fresh context, the route
    resolving its world; a request that opens no world reads placeholders."""
    from studio_routes.request import resolve_world_directory
    ids = ["ash", "glass", None]

    def request(world_id):
        if world_id is not None:
            folder, error = resolve_world_directory(str(tmp_path), world_id)
            assert error is None and folder
        return _seen()

    def work(index):
        world_id = ids[index % 3]
        return world_id, [contextvars.copy_context().run(request, world_id) for _ in range(100)]

    placeholder = custom_biomes.PLACEHOLDER_NAMES[0]
    for world_id, readings in _hammer(work, count=9):
        for seen in readings:
            if world_id == "ash":
                assert seen == _expected(ASHWOOD)
            elif world_id == "glass":
                assert seen == _expected(GLASSWOLD)
            else:
                assert seen["name"] == placeholder and not seen["listed"]
                assert seen["reading"] is None


def test_a_build_installing_its_biomes_relabels_no_other_thread(worlds):
    """A build classifies with its config's biomes (install) while another
    world is browsed; the browser keeps reading its own."""
    def work(index):
        if index % 2:
            wrong = 0
            for _ in range(200):
                custom_biomes.install([GLASSWOLD])
                custom_biomes.install([])
                wrong += BIOME_NAMES[SLOT] != custom_biomes.PLACEHOLDER_NAMES[0]
            return wrong
        with custom_biomes.world_biomes(str(worlds["Ashwood"])):
            return sum(BIOME_NAMES[SLOT] != "Ashwood" for _ in range(400))

    assert _hammer(work) == [0] * 8


def test_work_handed_to_a_pool_reads_the_world_it_was_handed_for(worlds):
    with custom_biomes.world_biomes(str(worlds["Glasswold"])):
        with ThreadPoolExecutor(max_workers=4) as pool:
            carried = list(pool.map(custom_biomes.carried(lambda _i: BIOME_NAMES[SLOT]), range(16)))
            # A worker thread starts with a context of its own: uncarried,
            # it reads the generated table, never another world's.
            bare = list(pool.map(lambda _i: BIOME_NAMES[SLOT], range(16)))
    assert carried == ["Glasswold"] * 16
    assert bare == [custom_biomes.PLACEHOLDER_NAMES[0]] * 16


def test_a_job_reads_its_world_whatever_thread_starts_it(worlds):
    """A queued job starts from whichever thread frees the gate: carried
    from the launching request, it reads that world."""
    with custom_biomes.world_biomes(str(worlds["Ashwood"])):
        runner = custom_biomes.carried(lambda: (BIOME_NAMES[SLOT], tuple(int(v) for v in BIOME_COLORS[SLOT])))
    out = []
    with custom_biomes.world_biomes(str(worlds["Glasswold"])):
        thread = threading.Thread(target=lambda: out.append(runner()))
        thread.start()
        thread.join()
        assert BIOME_NAMES[SLOT] == "Glasswold"
    assert out == [("Ashwood", custom_biomes.rgb(ASHWOOD["colour"]))]


def test_reading_another_worlds_settings_keeps_the_world_being_read(worlds):
    from world.config import load_saved_config
    with custom_biomes.world_biomes(str(worlds["Ashwood"])):
        cfg, _report = load_saved_config({"custom_biomes": [GLASSWOLD]})
        assert cfg.custom_biomes[0]["name"] == "Glasswold"
        assert BIOME_NAMES[SLOT] == "Ashwood"
    # Outside any world's work the table is the generated one again.
    assert BIOME_NAMES[SLOT] == custom_biomes.PLACEHOLDER_NAMES[0]


def test_the_tables_refuse_writes_and_read_as_arrays(worlds):
    with custom_biomes.world_biomes(str(worlds["Ashwood"])):
        # One world's table is shared by all its readers: nobody writes it.
        with pytest.raises(TypeError):
            BIOME_COLORS[SLOT] = (0, 0, 0)
        with pytest.raises(ValueError):
            np.asarray(BIOME_COLORS)[SLOT] = (0, 0, 0)
        scaled = BIOME_COLORS / 255.0
        assert isinstance(scaled, np.ndarray) and scaled.shape == (len(BIOMES), 3)
        assert np.asarray(BIOME_COLORS, dtype=np.float32)[SLOT].tolist() == list(custom_biomes.rgb(ASHWOOD["colour"]))
        assert BIOME_NAMES.index("Ashwood") == SLOT and "Ashwood" in BIOME_NAMES
