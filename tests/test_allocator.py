"""The NumPy buffer cache: optional, bounded, and invisible to array values."""

from __future__ import annotations

import hashlib
import importlib
import os
import sys

import numpy as np
import pytest

from world import allocator


def _extension():
    try:
        return importlib.import_module("atlas_alloc")
    except ImportError:
        return None


EXTENSION = _extension()
needs_extension = pytest.mark.skipif(
    EXTENSION is None, reason="the atlas_alloc extension is not built here")


@pytest.mark.parametrize(("setting", "value"), [
    ("MALLOC_MMAP_THRESHOLD_", "524288"),
    ("GLIBC_TUNABLES", "glibc.malloc.mmap_threshold=524288"),
])
def test_linux_heap_respects_an_explicit_cutoff(monkeypatch, setting, value):
    import ctypes
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv(setting, value)
    monkeypatch.setattr(ctypes, "CDLL", lambda *_: pytest.fail("overrode the configured allocator"))
    allocator._configure_linux_heap.__wrapped__()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="glibc's heap")
def test_a_quick_plane_is_reused_and_handed_back_when_the_job_ends():
    """In a process of its own: the heap's settings hold for its whole life."""
    import subprocess
    code = """
import resource
import numpy as np
from world import allocator
faults = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_minflt
resident = lambda: int(open("/proc/self/statm").read().split()[1]) * resource.getpagesize()
allocator.install()
first, above = np.ones((360, 720)), np.ones((360, 720))
del first
before = faults()
for _ in range(100):
    np.ones((360, 720))
again = faults() - before
start = resident()
planes = [np.ones((360, 720)) for _ in range(200)]
held = resident() - start
del planes
allocator.trim()
print(again, held, resident() - start)
"""
    import ctypes
    if not hasattr(ctypes.CDLL(None), "mallopt"):
        pytest.skip("not glibc")
    environment = {key: value for key, value in os.environ.items()
                   if key not in ("GLIBC_TUNABLES", "MALLOC_MMAP_THRESHOLD_", allocator.ENV)}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env=environment, check=True)
    again, held, left = map(int, done.stdout.split())
    # One plane is 507 pages: a hundred of them used to fault in every one.
    assert again < 5_000
    assert held > 350_000_000 and left < 0.1 * held


def test_the_cache_is_wanted_on_windows_and_switchable_by_environment():
    assert allocator.wanted(platform="win32", env="") is True
    assert allocator.wanted(platform="darwin", env="") is False
    assert allocator.wanted(platform="linux", env="") is False
    assert allocator.wanted(platform="darwin", env="1") is True
    assert allocator.wanted(platform="win32", env="0") is False
    assert allocator.wanted(platform="win32", env="off") is False


def test_cache_limit_is_a_bounded_share_of_the_machine():
    gigabyte = 1024 ** 3
    assert allocator.cache_limit_bytes(0) == 4 * allocator.MIN_CACHE_BYTES
    assert allocator.cache_limit_bytes(8 * gigabyte) == 2 * gigabyte
    assert allocator.cache_limit_bytes(1 * gigabyte) == allocator.MIN_CACHE_BYTES
    assert allocator.cache_limit_bytes(128 * gigabyte) == allocator.MAX_CACHE_BYTES


def test_install_without_the_extension_or_platform_reports_why(monkeypatch):
    monkeypatch.setenv(allocator.ENV, "0")
    allocator.uninstall()
    record = allocator.install()
    assert record == {"active": False, "reason": "not needed on this platform"}
    allocator.trim()  # a no-op when inactive
    assert allocator.status()["active"] is False


@pytest.fixture
def cache(monkeypatch):
    if EXTENSION is None:
        pytest.skip("the atlas_alloc extension is not built here")
    monkeypatch.setenv(allocator.ENV, "1")
    allocator.uninstall()
    record = allocator.install()
    assert record["active"] is True
    assert EXTENSION.active() is True
    yield EXTENSION
    allocator.uninstall()
    assert EXTENSION.active() is False


@needs_extension
def test_large_buffers_are_reused_and_zeroed_on_request(cache):
    cache.trim()
    before = cache.stats()
    first = np.ones(3_000_000)          # 24 MB: above min_block
    address = first.__array_interface__["data"][0]
    del first
    again = np.zeros(3_000_000)
    assert again.__array_interface__["data"][0] == address
    assert not again.any()
    after = cache.stats()
    assert after["hits"] == before["hits"] + 1
    assert after["reused_bytes"] >= before["reused_bytes"] + 24_000_000
    del again
    cache.trim()
    assert cache.stats()["cached_blocks"] == 0


@needs_extension
def test_small_buffers_bypass_the_cache(cache):
    cache.trim()
    before = cache.stats()
    for _ in range(50):
        np.ones(1000)
    after = cache.stats()
    assert after["hits"] == before["hits"]
    assert after["cached_blocks"] == 0


@needs_extension
def test_resize_keeps_data_and_grows_in_place_or_moves(cache):
    array = np.arange(2_000_000, dtype=np.float64)
    array.resize(2_500_000, refcheck=False)
    assert array[1_999_999] == 1_999_999
    assert array[2_000_000:].sum() == 0
    array.resize(1_000, refcheck=False)
    assert array[999] == 999


@needs_extension
def test_the_cache_respects_its_byte_and_block_limits(cache):
    cache.configure(max_bytes=50_000_000, max_blocks=3, min_block=1 << 20)
    kept = [np.ones(2_000_000) for _ in range(6)]   # 16 MB each
    del kept
    stats = cache.stats()
    assert stats["cached_blocks"] <= 3
    assert stats["cached_bytes"] <= 50_000_000
    assert stats["frees_released"] >= 3
    cache.configure(max_bytes=1 << 30, max_blocks=48, min_block=1 << 20)


@needs_extension
def test_values_are_untouched_under_churn(cache):
    """Random sizes, freed and reallocated in every order, with checksums."""
    rng = np.random.default_rng(5)
    live = {}
    for step in range(400):
        if live and (rng.random() < 0.45 or len(live) > 12):
            key = rng.choice(list(live))
            array, digest = live.pop(key)
            assert hashlib.sha256(array.tobytes()).hexdigest() == digest
            del array
            continue
        size = int(rng.integers(200_000, 4_000_000))
        array = rng.integers(0, 1 << 30, size=size, dtype=np.int64)
        if rng.random() < 0.3:
            array = np.zeros(size)
            assert not array.any()
        live[step] = (array, hashlib.sha256(array.tobytes()).hexdigest())
    for array, digest in live.values():
        assert hashlib.sha256(array.tobytes()).hexdigest() == digest
    assert cache.stats()["hits"] > 0


@needs_extension
def test_an_ordinary_expression_chain_hits_the_cache(cache):
    cache.trim()
    a = np.ones((720, 1440))
    b = np.ones((720, 1440)) * 2
    before = cache.stats()["hits"]
    for _ in range(20):
        c = a * b + a
        c = c * 0.5 - b
    assert cache.stats()["hits"] > before + 20
    assert c[0, 0] == 0.5 * 3 - 2


@needs_extension
def test_each_worker_installs_its_own_numpy_handler_and_restores_it(cache):
    from concurrent.futures import ThreadPoolExecutor
    def run():
        assert not allocator.status()["active"]
        with allocator.allocation_scope() as record:
            assert record["active"] and EXTENSION.active()
            for _ in range(3):
                array = np.ones(2_000_000)
                assert array.sum() == 2_000_000
                del array
            with allocator.allocation_scope():
                assert EXTENSION.active()
            assert EXTENSION.active()
        return allocator.status()["active"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: run(), range(4))) == [False] * 4
    assert EXTENSION.active(), "a worker must not uninstall its caller's handler"


@needs_extension
def test_scope_restores_after_cancellation_and_arrays_outlive_the_handler(monkeypatch):
    monkeypatch.setenv(allocator.ENV, "1")
    allocator.uninstall()
    with pytest.raises(RuntimeError):
        with allocator.allocation_scope():
            array = np.arange(2_000_000)
            raise RuntimeError("cancelled")
    assert not EXTENSION.active()
    assert array[-1] == 1_999_999
    del array
    allocator.trim()
    assert EXTENSION.stats()["cached_bytes"] == 0


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS keeps freed large blocks")
def test_freed_large_blocks_are_handed_back_to_macos():
    """macOS keeps a freed block over 2 MiB resident until newer frees push it
    out of a ring of recent ones; a plate of sizes the next one cannot reuse
    held gigabytes of them. Released, the memory leaves the process."""
    from world.process_memory import current_rss_bytes

    allocator.release_freed_blocks()
    before = current_rss_bytes()
    # Six touched blocks of distinct sizes, 384 MiB in all, none reusable by
    # the next: what a plate's planes look like to the allocator.
    for mib in (24, 40, 56, 72, 88, 104):
        block = np.ones(mib << 18, np.float32)
        del block
    allocator.release_freed_blocks()
    assert current_rss_bytes() - before < 96 << 20


def test_releasing_freed_blocks_is_a_no_op_off_macos(monkeypatch):
    monkeypatch.setattr(allocator.sys, "platform", "linux")
    monkeypatch.setattr(allocator, "_darwin_libc", lambda: pytest.fail("not on Linux"))
    allocator.release_freed_blocks()
    allocator.trim()


def test_every_plate_stage_ends_by_releasing_what_it_freed(monkeypatch):
    from world import atlas_stages
    calls = []
    monkeypatch.setattr(atlas_stages, "release_freed_blocks", lambda: calls.append(1))
    timer = atlas_stages.StageTimer()
    with timer.stage("fields"):
        pass
    with pytest.raises(RuntimeError):
        with timer.stage("base_paint"):
            raise RuntimeError("cancelled")
    assert len(calls) == 2


def test_every_world_map_read_ends_by_releasing_what_it_freed(monkeypatch, tmp_path):
    """Opening a map is a burst of reads that each decode files and paint
    planes of their own sizes; each hands back what it freed, failed or not."""
    from studio_routes import world_read
    calls = []
    monkeypatch.setattr(world_read, "release_freed_blocks", lambda: calls.append(1))
    (tmp_path / "w").mkdir()

    def unreadable(*_args):
        raise ValueError("unreadable")

    monkeypatch.setattr(world_read, "WORLD_READ_ROUTES", (
        world_read._world_route("/api/worlds/{world_id}/ok", "ok", lambda *_args: "read"),
        world_read._world_route("/api/worlds/{world_id}/bad", "bad", unreadable)))
    read = world_read.dispatch_world_read_route
    assert read("/api/worlds/w/ok", query={}, worlds_root=str(tmp_path)) == "read"
    with pytest.raises(ValueError):
        read("/api/worlds/w/bad", query={}, worlds_root=str(tmp_path))
    assert read("/api/worlds/w/elsewhere", query={}, worlds_root=str(tmp_path)) is None
    assert len(calls) == 2


def test_the_map_catalogue_releases_after_every_view(monkeypatch, tmp_path):
    from world import map_catalog
    calls = []
    monkeypatch.setattr(map_catalog, "release_freed_blocks", lambda: calls.append(1))
    map_catalog.build_map_catalog("w", str(tmp_path))
    assert len(calls) == len(map_catalog.STATIC_MAP_VIEWS)


def test_the_compendium_and_the_handbooks_each_release_when_written(monkeypatch, tmp_path):
    from tests.test_continuity_log import _lore, _stats
    from world import codex, handbook
    calls = []
    monkeypatch.setattr(codex, "release_freed_blocks", lambda: calls.append("codex"))
    monkeypatch.setattr(handbook, "release_freed_blocks", lambda: calls.append("handbooks"))
    codex.build_codex_vault(str(tmp_path), _lore(), _stats())
    handbook.build_handbooks(str(tmp_path), _lore(), _stats())
    assert calls == ["codex", "handbooks"]
