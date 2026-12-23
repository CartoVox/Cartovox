"""The processes that read beside a local rebuild (world/publication_readers.py)
and the parts of a build they were cut out of."""
import json
import os
import pickle
import threading
import time
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from types import SimpleNamespace

import numpy as np
import pytest

from world import publication_readers as readers_module
from world.publication_readers import Readers, result_or, scope


@pytest.fixture(scope="module")
def readers():
    from world.render_cache import app_revision
    held = Readers(2, app_revision())
    yield held
    held.close()


# ---------------------------------------------------------------------------
# The lanes
# ---------------------------------------------------------------------------

def test_a_reader_answers_as_the_build_would(readers):
    from world import ground_products
    from world.sphere import Grid
    grid = Grid(48, 24, 3000.0)
    rng = np.random.default_rng(4)
    elevation = grid._smooth_cpu(rng.normal(size=(24, 48)), 4) * 4000.0
    land = elevation > 0.0
    temperature = 30.0 - np.abs(grid.lat2d_deg) * 0.6
    args = (land, elevation, dict(aridity=np.full(land.shape, 0.8)),
            dict(temp_annual=temperature, temp_coldest=temperature - 6.0,
                 precip_mm=np.full(land.shape, 700.0), moisture=np.full(land.shape, 0.8)))
    here = ground_products.wild_life(grid, *args)
    there = readers.submit("ground", "ground_products", "wild_life", None,
                           ground_products.packed_grid(grid), *args).result()
    assert pickle.dumps(_plain(here)) == pickle.dumps(_plain(there))


def _plain(value):
    if isinstance(value, np.ndarray):
        return value.dtype.str, value.shape, value.tobytes()
    if isinstance(value, dict):
        return {key: _plain(row) for key, row in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(row) for row in value]
    return value


def test_a_call_takes_its_arguments_as_they_stand(readers):
    """The build goes on writing in the lore it handed over; the executor
    pickles a call later, on a thread of its own."""
    lore = {"realms": [1, 2, 3]}
    busy = readers.submit("goods", "publication_work", "packed_story", None, {}, {})
    job = readers.submit("goods", "publication_work", "packed_story", None, lore, {"seed": 7})
    lore["realms"].append(4)
    busy.result()
    assert pickle.loads(job.result()) == ({"realms": [1, 2, 3]}, {"seed": 7})


def test_a_lost_reader_costs_only_time():
    lost = Future()
    lost.set_exception(BrokenProcessPool("gone"))
    dropped = Future()
    dropped.cancel()
    assert result_or(lost, lambda: "here") == "here"
    assert result_or(dropped, lambda: "here") == "here"
    assert result_or(None, lambda: "here") == "here"


def test_an_error_in_the_work_is_not_worked_again():
    failed = Future()
    failed.set_exception(ValueError("the saved world is wrong"))
    with pytest.raises(ValueError, match="the saved world is wrong"):
        result_or(failed, lambda: pytest.fail("asked again"))


def test_a_stopped_build_stops_waiting():
    class Stopped(Exception):
        pass

    def stop():
        raise Stopped
    with pytest.raises(Stopped):
        result_or(Future(), lambda: None, check=stop)


class _Lanes:
    def __init__(self, count, _revision):
        self.count, self.kept, self.closed = count, False, 0

    def close(self):
        self.closed += 1


@pytest.fixture
def lanes(monkeypatch):
    from world import generation_performance, render_cache
    monkeypatch.setattr(readers_module, "Readers", _Lanes)
    monkeypatch.setattr(render_cache, "app_revision", lambda: "test")
    monkeypatch.setattr(generation_performance, "build_cores", lambda: 8)
    monkeypatch.setattr(generation_performance, "current_limit", lambda: 4)
    monkeypatch.setattr(generation_performance, "artwork_workers", lambda wanted, *_room: wanted)
    return monkeypatch


def test_the_scope_closes_its_readers_however_the_build_ends(lanes):
    with scope():
        done = readers_module.start(1000)
    with pytest.raises(RuntimeError), scope():
        failed = readers_module.start(1000)
        raise RuntimeError
    with scope():
        kept = readers_module.start(1000)
        kept.kept = True
    assert (done.closed, failed.closed, kept.closed) == (1, 1, 0)


def test_readers_start_only_where_they_pay(lanes):
    from world import generation_performance
    assert readers_module.start(1000) is None      # outside a build
    with scope():
        assert readers_module.start(1000).count == 3
        lanes.setattr(generation_performance, "build_cores", lambda: 4)
        assert readers_module.start(1000).count == 1
        lanes.setattr(generation_performance, "build_cores", lambda: 2)
        assert readers_module.start(1000) is None
        lanes.setattr(generation_performance, "build_cores", lambda: 8)
        # Memory for the build and nothing beside it.
        lanes.setattr(generation_performance, "artwork_workers", lambda wanted, *_room: 1)
        assert readers_module.start(1000) is None
        lanes.setattr(generation_performance, "artwork_workers", lambda wanted, *_room: wanted)
        lanes.setattr(generation_performance, "current_limit", lambda: 1)
        assert readers_module.start(1000) is None


@pytest.mark.parametrize("size, free_gib, cores, count", [
    ((1440, 720), 7.0, 4, 0),     # an 8 GB laptop with everything else closed
    ((1440, 720), 11.0, 8, 1),    # 16 GB
    ((1440, 720), 22.0, 8, 3),
    ((720, 360), 4.0, 4, 0),      # 8 GB with a browser and other programs open
    ((720, 360), 6.5, 4, 1),
])
def test_readers_leave_the_build_the_memory_it_still_needs(monkeypatch, size, free_gib, cores, count):
    """They start before the ground is solved: the memory free then is not
    yet the room beside the build."""
    from world import generation_performance, performance, plate_memory, process_memory, render_cache
    from world.generation_preflight import memory_estimate
    need = memory_estimate(SimpleNamespace(width=size[0], height=size[1]), workers=1)["estimate_bytes"]
    monkeypatch.setattr(readers_module, "Readers", _Lanes)
    monkeypatch.setattr(render_cache, "app_revision", lambda: "test")
    monkeypatch.setattr(generation_performance, "build_cores", lambda: cores)
    monkeypatch.setattr(generation_performance, "foreground_cores", lambda: cores)
    monkeypatch.setattr(generation_performance, "current_limit", lambda: 4)
    monkeypatch.setattr(performance, "allowance_bytes", lambda: 0)
    monkeypatch.setattr(process_memory, "current_rss_bytes", lambda: 400 * 1024**2)
    monkeypatch.setattr(plate_memory, "machine_memory", lambda: (int(free_gib * 1024**3), 0))
    with scope():
        started = readers_module.start(size[0] * size[1], need)
    assert (started.count if started else 0) == count


def test_closing_waits_for_the_call_in_hand():
    """A rollback puts the folder back next: nothing may still hold it."""
    from concurrent.futures import ThreadPoolExecutor
    held = Readers.__new__(Readers)
    done = []
    pool = ThreadPoolExecutor(1)
    started = threading.Event()

    def work():
        started.set()
        time.sleep(0.2)
        done.append(True)
    pool.submit(work)
    waiting = pool.submit(done.append, "never")
    held._lanes = [pool]
    started.wait()
    held.close()
    assert done == [True] and waiting.cancelled()
    assert held.submit("goods", "publication_work", "packed_story", None) is None


# ---------------------------------------------------------------------------
# Cores and threads lent to a worker
# ---------------------------------------------------------------------------

def test_a_worker_is_lent_cores_for_one_call():
    from world.generation_performance import build_cores, lent_cores
    before = build_cores()
    with lent_cores(3):
        assert build_cores() == 3
    assert build_cores() == before
    with pytest.raises(RuntimeError), lent_cores(2):
        raise RuntimeError
    assert build_cores() == before


def test_openblas_is_held_and_let_go():
    from world.blas_threads import BlasThreads
    lib = BlasThreads._library()
    if lib is None:
        pytest.skip("numpy is built on another BLAS here")
    before = lib[1]()
    with BlasThreads(1):
        assert lib[1]() == 1
    assert lib[1]() == before


# ---------------------------------------------------------------------------
# The archive written beside its place
# ---------------------------------------------------------------------------

def test_a_staged_archive_changes_nothing_until_it_is_published(tmp_path):
    from world.manifest import StagedArchive, atomic_savez_compressed, clear_staged
    path = tmp_path / "world_data.npz"
    np.savez_compressed(path, land=np.zeros(5000))
    saved = path.read_bytes()
    arrays = {"land": np.arange(5000.0)}
    staged = StagedArchive(str(path), arrays, checked=False)
    assert path.read_bytes() == saved and len(list(tmp_path.iterdir())) == 2
    staged.publish()
    assert [entry.name for entry in tmp_path.iterdir()] == ["world_data.npz"]
    direct = tmp_path / "direct.npz"
    atomic_savez_compressed(str(direct), **arrays)
    with np.load(path) as one, np.load(direct) as other:
        assert one["land"].tobytes() == other["land"].tobytes()

    published = path.read_bytes()
    StagedArchive(str(path), {"land": np.ones(5000)}, checked=False).discard()
    assert path.read_bytes() == published
    assert not list(tmp_path.glob(".tmp-*"))
    # A build that was killed never took its own away.
    StagedArchive(str(path), {"land": np.ones(5000)}, checked=False)
    assert list(tmp_path.glob(".tmp-*"))
    clear_staged(str(tmp_path))
    assert path.read_bytes() == published and not list(tmp_path.glob(".tmp-*"))


# ---------------------------------------------------------------------------
# The goods, taken back into the lore
# ---------------------------------------------------------------------------

def test_every_part_of_the_lore_the_goods_change_comes_back(tmp_path, monkeypatch):
    from world import override
    from world.publication_work import packed_story

    def reckon(_root, lore, stats, *_rest):
        lore["markets"] = [{"id": "C1", "sells": ["salt"]}]
        lore["realms"][0]["government"] = "guilds"       # economic_facts.sync
        del lore["draft"]
        assert stats["lore"] is lore
        return True
    monkeypatch.setattr(override, "_reckon_goods", reckon)
    lore = {"realms": [{"id": 1, "government": "crown"}], "draft": 1, "names": {"C1": "Ash"}}
    stats = {"seed": 7, "lore": lore}
    answer = override._goods_beside(str(tmp_path), packed_story(lore, stats), {}, {}, {}, 6100.0, None)
    assert sorted(answer[0]) == ["markets", "realms"] and answer[1] == ["draft"]
    # What the build wrote meanwhile in a part the goods leave alone stands.
    lore["names"]["C1"] = "Ashford"
    override._take_goods(lore, stats, answer)
    assert lore == {"realms": [{"id": 1, "government": "guilds"}], "names": {"C1": "Ashford"},
                    "markets": [{"id": "C1", "sells": ["salt"]}]}
    assert stats["lore"] is lore


# ---------------------------------------------------------------------------
# Another writer's temporaries
# ---------------------------------------------------------------------------

def test_a_file_without_its_name_yet_is_no_change_to_the_ground(tmp_path):
    from world.scientific_validation import _ground_stamps
    (tmp_path / "hydrology_graph.json").write_text("{}")
    before = _ground_stamps(tmp_path)
    assert set(before) == {"hydrology_graph.json"}
    (tmp_path / ".tmp-x1.json").write_text("{")
    (tmp_path / ".tmp-staged-x2.npz").write_bytes(b"")
    (tmp_path / "world_summary.json").write_text("{}")
    assert _ground_stamps(tmp_path) == before
    os.replace(tmp_path / ".tmp-x1.json", tmp_path / "hydrology_graph.json")
    assert _ground_stamps(tmp_path) != before


def test_the_inputs_of_the_checks_ignore_them_too(tmp_path):
    from world.publication_work import _check_inputs
    (tmp_path / "world_summary.json").write_text(json.dumps({"seed": 7}))
    before = _check_inputs(tmp_path)
    (tmp_path / ".tmp-x1.json").write_text("{")
    assert before is not None and _check_inputs(tmp_path) == before
