"""The app reads the processors and memory it may use, not the whole machine's."""
from unittest import mock

from world import machine


def _group(root, name, limit, used, cache=0):
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "memory.max").write_text(f"{limit}\n")
    (folder / "memory.current").write_text(f"{used}\n")
    (folder / "memory.stat").write_text(f"anon {used - cache}\ninactive_file {cache}\n")
    return folder


def test_affinity_lowers_the_processor_count():
    with mock.patch("os.cpu_count", return_value=24), \
            mock.patch("os.sched_getaffinity", return_value={3, 4, 5, 6}, create=True):
        assert machine.cpu_count() == 4
    with mock.patch("os.cpu_count", return_value=8), \
            mock.patch("os.sched_getaffinity", side_effect=AttributeError, create=True):
        assert machine.cpu_count() == 8


def test_the_tightest_memory_limit_counts_and_file_cache_is_room(tmp_path):
    inner = _group(tmp_path, "scope", 8_000, 5_000, cache=2_000)
    outer = _group(tmp_path, "slice", 20_000, 19_000)
    free = _group(tmp_path, "free", "max", 1)
    assert machine.group_memory((inner,)) == (5_000, 8_000)
    assert machine.group_memory((inner, outer)) == (1_000, 8_000)
    assert machine.group_memory((free, tmp_path / "missing")) is None
