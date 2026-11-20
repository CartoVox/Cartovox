"""Regression guard for independent author-only sketch documents."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from studio_routes.map_sketches import get_map_sketches, post_map_sketches
from world import map_sketches
from world.map_documents import DocumentConflict


INK = "#ffe194"


def mark(kind="pen", points=None, **other):
    return {"kind": kind, "color": INK,
            "points": points if points is not None else [[-140, 38], [-136, 40]],
            **other}


def test_layer_save_undo_restore_and_concurrent_writers(tmp_path):
    world = str(tmp_path)
    (tmp_path / "world_data.npz").write_bytes(b"simulation")
    (tmp_path / "manifest.json").write_bytes(b"revision")
    relief, biomes, plate = "map:relief", "map:biomes", "plate:plates/00-world.png"
    assert map_sketches.read(world, relief) == {"revision": 0, "marks": []}
    marks = [mark(), mark("text", [[-140, 38]], text="Camp <West>")]
    assert map_sketches.save(world, relief, 0, marks) == {"revision": 1, "marks": marks}
    map_sketches.save(world, plate, 0, [mark("ellipse", [[0.1, 0.2], [0.2, 0.4]])])
    assert map_sketches.read(world, biomes)["marks"] == []
    with pytest.raises(DocumentConflict):
        map_sketches.save(world, relief, 0, [])
    assert map_sketches.save(world, relief, 1, []) == {"revision": 2, "marks": []}
    assert map_sketches.save(world, relief, 2, marks) == {"revision": 3, "marks": marks}
    assert map_sketches.read(world, plate)["revision"] == 1
    assert (tmp_path / "world_data.npz").read_bytes() == b"simulation"
    assert (tmp_path / "manifest.json").read_bytes() == b"revision"
    assert set(p.name for p in tmp_path.iterdir()) == {
        "manifest.json", "world_data.npz", map_sketches.FILENAME}


@pytest.mark.parametrize("key, sketch", [
    ("plate:00", mark()),
    ("map:frame:regional", mark()),
    ("map:relief", mark(points=[[float("nan"), 35], [2, 3]])),
    ("map:relief", mark(kind="text", points=[[5, 35]], text=" ")),
    ("map:relief", mark(kind="arrow", points=[[5, 35]])),
    ("map:relief", {**mark(), "color": "<img>"}),
])
def test_invalid_marks_never_create_a_file(tmp_path, key, sketch):
    with pytest.raises(ValueError):
        map_sketches.save(str(tmp_path), key, 0, [sketch])
    assert not (tmp_path / map_sketches.FILENAME).exists()


def test_route_wraps_world_scoped_document_and_conflict(tmp_path):
    layer = "map:relief"
    read = get_map_sketches("w", str(tmp_path), {"layer": [layer]}, {})
    assert read.body == {"revision": 0, "marks": []}
    save = post_map_sketches("w", str(tmp_path), {"layer": layer, "revision": 0, "marks": [mark()]}, {})
    assert save.status == 200
    conflict = post_map_sketches("w", str(tmp_path), {"layer": layer, "revision": 0, "marks": []}, {})
    assert conflict.status == 409
    assert conflict.body["i18n"]["error"]["key"].startswith("Sketches changed")



def test_sketch_read_returns_last_complete_revision_during_project_write(tmp_path, monkeypatch):
    world = str(tmp_path)
    layer = "map:relief"
    original = [mark()]
    updated = []
    map_sketches.save(world, layer, 0, original)
    publish = map_sketches.atomic_write_json
    saving, resume = Event(), Event()

    def pause_before_replace(*args, **kwargs):
        saving.set()
        assert resume.wait(3)
        return publish(*args, **kwargs)

    monkeypatch.setattr(map_sketches, "atomic_write_json", pause_before_replace)
    with ThreadPoolExecutor(max_workers=2) as pool:
        writer = pool.submit(map_sketches.save, world, layer, 1, updated)
        try:
            assert saving.wait(2)
            read = pool.submit(get_map_sketches, "w", world, {"layer": [layer]}, {})
            assert read.result(timeout=1).body == {"revision": 1, "marks": original}
        finally:
            resume.set()
        assert writer.result(timeout=2) == {"revision": 2, "marks": updated}
    assert map_sketches.read(world, layer) == {"revision": 2, "marks": updated}
