"""The piecewise JSON writer writes, byte for byte, what ``json.dump`` wrote."""
import io
import json
import random

import numpy as np
import pytest

from world.manifest import atomic_write_json, dump_json, json_safe, write_json


def _dumped(data, compact):
    buffer = io.StringIO()
    if compact:
        json.dump(json_safe(data), buffer, separators=(",", ":"), ensure_ascii=False,
                  default=str, allow_nan=False)
    else:
        json.dump(json_safe(data), buffer, indent=2, ensure_ascii=False, default=str, allow_nan=False)
    return buffer.getvalue()


def _written(data, compact):
    buffer = io.StringIO()
    write_json(buffer, data, compact=compact)
    return buffer.getvalue()


def _document(rng, depth):
    leaves = (lambda: rng.random(), lambda: rng.randint(-5, 10 ** 6), lambda: "näme\n\"q\"\t",
              lambda: None, lambda: True, lambda: float("nan"), lambda: float("-inf"),
              lambda: np.float64(rng.random()), lambda: np.float32(0.5), lambda: (1, 2), lambda: [],
              lambda: {}, lambda: {1: "a", 2.5: "b", None: "c"}, lambda: np.float64("nan"))
    if depth == 0 or rng.random() < 0.25:
        return rng.choice(leaves)()
    if rng.random() < 0.5:
        return {f"k{i}é": _document(rng, depth - 1) for i in range(rng.randint(0, 5))}
    return rng.choice((list, tuple))(_document(rng, depth - 1) for _ in range(rng.randint(0, 5)))


@pytest.mark.parametrize("compact", [False, True])
def test_written_text_is_what_json_dump_wrote(compact):
    rng = random.Random(7)
    for _ in range(800):
        data = _document(rng, rng.randint(0, 6))
        assert _written(data, compact) == _dumped(data, compact)


def test_a_non_finite_number_is_written_as_null(tmp_path):
    path = tmp_path / "doc.json"
    atomic_write_json(str(path), {"rows": [{"a": float("nan"), "b": [1.5, float("inf")]}]})
    assert json.loads(path.read_text()) == {"rows": [{"a": None, "b": [1.5, None]}]}


@pytest.mark.parametrize("options", [dict(), dict(separators=(",", ":")), dict(indent=4, sort_keys=True),
                                     dict(indent="\t", ensure_ascii=False), dict(indent=2, default=str)])
def test_dump_json_writes_what_json_dump_writes(options):
    rng = random.Random(11)
    for _ in range(300):
        data = json_safe(_document(rng, rng.randint(0, 5)))
        expected, written = io.StringIO(), io.StringIO()
        try:
            json.dump(data, expected, **options)
        except TypeError:
            continue
        dump_json(written, data, **options)
        assert written.getvalue() == expected.getvalue()


@pytest.mark.parametrize("compact", [False, True])
def test_long_lists_of_rows_deep_in_a_document_are_written_alike(compact):
    rows = [{"id": i, "path": [[i, 0.5], [i + 1, 1.5]], "tags": {"a": [1, 2]}} for i in range(40)]
    data = {"lore": {"markets": rows, "realms": [{"towns": rows[:33], "n": 1}]}, "x": [rows]}
    assert _written(data, compact) == _dumped(data, compact)


def _refusing_replace(monkeypatch, refusals):
    from world import manifest

    real, calls, waits = manifest.os.replace, [], []

    def replace(source, target):
        calls.append(target)
        if len(calls) <= refusals:
            raise PermissionError(13, "Access is denied", target, 5)
        real(source, target)

    monkeypatch.setattr(manifest.os, "replace", replace)
    monkeypatch.setattr(manifest.time, "sleep", waits.append)
    return calls, waits


def test_windows_save_waits_out_a_reader_holding_the_file(tmp_path, monkeypatch):
    # Testers' Windows logs: the manifest, the library index and the lore map
    # failed with WinError 5 while a scanner or reader had the file open.
    from world import windows_safe

    monkeypatch.setattr(windows_safe, "WINDOWS", True)
    calls, waits = _refusing_replace(monkeypatch, 3)
    atomic_write_json(str(tmp_path / "world.json"), {"id": "w"})
    assert json.loads((tmp_path / "world.json").read_text()) == {"id": "w"}
    assert len(calls) == 4 and waits == [0.01, 0.02, 0.04]
    assert [p.name for p in tmp_path.iterdir()] == ["world.json"]


def test_a_file_held_for_good_still_fails_after_about_a_second(tmp_path, monkeypatch):
    from world import windows_safe

    monkeypatch.setattr(windows_safe, "WINDOWS", True)
    calls, waits = _refusing_replace(monkeypatch, 99)
    with pytest.raises(PermissionError):
        atomic_write_json(str(tmp_path / "world.json"), {"id": "w"})
    assert len(calls) == len(windows_safe.BACKOFF_SECONDS) + 1
    assert 0.9 < sum(waits) < 1.2
    assert list(tmp_path.iterdir()) == [], "no temporary file is left behind"


def test_elsewhere_a_refused_replace_is_not_retried(tmp_path, monkeypatch):
    from world import windows_safe

    monkeypatch.setattr(windows_safe, "WINDOWS", False)
    calls, waits = _refusing_replace(monkeypatch, 1)
    with pytest.raises(PermissionError):
        atomic_write_json(str(tmp_path / "world.json"), {"id": "w"})
    assert len(calls) == 1 and waits == []


def test_the_lore_map_text_writer_uses_a_name_of_its_own_and_retries(tmp_path, monkeypatch):
    from world import lore_override, windows_safe

    monkeypatch.setattr(windows_safe, "WINDOWS", True)
    target = tmp_path / "world_map.svg"
    (tmp_path / "world_map.svg.tmp").write_text("another writer's half", encoding="utf-8")
    calls, _waits = _refusing_replace(monkeypatch, 2)
    lore_override._atomic_write_text(str(target), "<svg/>")
    assert target.read_text(encoding="utf-8") == "<svg/>"
    assert len(calls) == 3
    assert (tmp_path / "world_map.svg.tmp").read_text(encoding="utf-8") == "another writer's half"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["world_map.svg", "world_map.svg.tmp"]


def test_a_large_document_saved_unchanged_is_not_read_back(tmp_path, monkeypatch):
    """atomic_write_json_if_changed remembers what it last wrote in a large
    file; a save of the same text is told apart without reading 10 MB back,
    and a file another writer changed since is still compared and written."""
    from world import manifest
    path = tmp_path / "world_summary.json"
    data = {"names": {f"t{i}": "x" * 60 for i in range(20000)}}
    assert manifest.atomic_write_json_if_changed(str(path), data)
    assert len(path.read_text()) >= manifest.LAST_WRITTEN_MIN_CHARS
    reads = []
    real = manifest.read_text
    monkeypatch.setattr(manifest, "read_text", lambda p, *a: reads.append(p) or real(p, *a))
    assert not manifest.atomic_write_json_if_changed(str(path), data)
    assert reads == []
    # Written by another hand since: the file is read and found changed.
    other = {"names": {f"t{i}": "y" * 60 for i in range(20000)}}
    atomic_write_json(str(path), other)
    assert manifest.atomic_write_json_if_changed(str(path), data)
    assert len(reads) == 1 and json.loads(path.read_text()) == data
    # A changed document is written as before.
    assert manifest.atomic_write_json_if_changed(str(path), other)
    assert json.loads(path.read_text()) == other


@pytest.mark.parametrize("compact", [False, True])
def test_publication_keeps_unchanged_json_and_archive_stamps(tmp_path, compact):
    import numpy as np
    from world.manifest import atomic_savez_compressed
    summary, fields = tmp_path / "summary.json", tmp_path / "fields.npz"

    def publish(n):
        atomic_write_json(str(summary), {"résumé": [n, float("nan")]}, compact=compact)
        atomic_savez_compressed(str(fields), land=np.arange(n))
        return [(p.stat().st_mtime_ns, p.stat().st_ino) for p in (summary, fields)]

    before = publish(8)
    assert publish(8) == before
    assert all(a != b for a, b in zip(before, publish(9)))
    assert json.loads(summary.read_text()) == {"résumé": [9, None]}
    with np.load(fields) as saved:
        assert saved["land"].size == 9


def test_market_readers_use_the_pending_summary_without_publishing_or_caching_it(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from world import deposits, goods, manifest

    path = tmp_path / "world_summary.json"
    old = {"names": {"cities": {"C1": "Old"}}}
    new = {"names": {"cities": {"C1": "New"}}}
    atomic_write_json(path, old)
    stamp = path.stat().st_mtime_ns
    previous = deposits._summary_key(tmp_path)
    assert goods._saved_summary_parts(tmp_path)["cities"]["C1"] == "Old"
    with manifest.pending_summary(tmp_path, new):
        assert manifest.load_json(path) == manifest.read_shared_json(path) == new
        assert goods._saved_summary_parts(tmp_path)["cities"]["C1"] == "New"
        updated = deposits._summary_key(tmp_path)
        assert previous != updated
        with ThreadPoolExecutor(1) as pool:
            assert pool.submit(manifest.load_json, path).result() == old
    assert path.stat().st_mtime_ns == stamp
    assert deposits._summary_key(tmp_path) == previous
    assert goods._saved_summary_parts(tmp_path)["cities"]["C1"] == "Old"
    atomic_write_json(path, new)
    assert deposits._summary_key(tmp_path) == updated
