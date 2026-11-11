"""A save that changes nothing leaves a file, and its stamp, as they were;
a save that changes it writes exactly what atomic_write_json writes."""
import os

from world.manifest import atomic_write_json, atomic_write_json_if_changed


def test_an_unchanged_document_is_not_written_and_a_changed_one_is_written_the_same_way(tmp_path):
    path = tmp_path / "world_summary.json"
    data = {"names": {"C0": "Ardel", "C1": "Ölmark"}, "n": [1, 2.5, None], "nan": float("nan")}
    atomic_write_json(str(path), data)
    before = os.stat(path)
    assert atomic_write_json_if_changed(str(path), data) is False
    after = os.stat(path)
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)

    data["names"]["C1"] = "Olmark"
    assert atomic_write_json_if_changed(str(path), data) is True
    expected = tmp_path / "expected.json"
    atomic_write_json(str(expected), data)
    assert path.read_bytes() == expected.read_bytes()

    missing = tmp_path / "new" / "lore.json"
    assert atomic_write_json_if_changed(str(missing), {"a": 1}) is True
    assert missing.read_text() == '{\n  "a": 1\n}\n'
