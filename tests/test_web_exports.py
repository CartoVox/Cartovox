"""The web map and the world website as background jobs (world/web_exports.py):
how long they say they take, how far they are, stopping one, and the file."""
from io import BytesIO
import json
from pathlib import Path
import threading
import time
from zipfile import ZipFile

from PIL import Image
import pytest

from studio_routes.web_exports import get_web_export, post_web_export
from studio_routes.world_exports import get_offline_web_map
from world import offline_web_map, web_exports
from world.jobs import JobRegistry, MemoryGate
from world.map_tiles import TILE_SUFFIX

REVISION = "a1b2c3"


@pytest.fixture
def made(tmp_path, monkeypatch):
    """A world whose tiles are one plain picture, and the places asked for."""
    world = tmp_path / "worlds" / "w1"
    (world / ".map-tiles").mkdir(parents=True)
    (world / "world.json").write_text(json.dumps({"id": "w1", "name": "Solaria"}))
    (world / "world_summary.json").write_text(json.dumps({"names": {}}))
    tile = tmp_path / "tile.png"
    Image.new("RGB", (516, 516), (120, 160, 90)).save(tile)
    monkeypatch.setattr(offline_web_map, "LAYERS", {key: offline_web_map.LAYERS[key] for key in ("relief", "biomes")})
    monkeypatch.setattr(offline_web_map, "MAX_LEVEL", 2)
    monkeypatch.setattr(offline_web_map.map_tiles, "capability", lambda *_: {"revision": REVISION})
    monkeypatch.setattr(offline_web_map.map_tiles, "tile_plan", lambda world_dir, view, level, x, y, **_kw:
                        type("Plan", (), {"png_path": Path(f"{REVISION}-{view}-{level}-{x}-{y}-plain{TILE_SUFFIX}")}))
    asked = []

    def place(_world, layers, *at, before=None):
        asked.append((list(layers), at))
        if before is not None:
            before()
        return [tile for _layer in layers]
    monkeypatch.setattr(offline_web_map.map_tiles, "render_place", place)
    return world, asked


def _finish(registry, export_id):
    deadline = time.monotonic() + 30
    while (job := registry.status_snapshot(export_id, "", 0))["status"] in ("running", "queued"):
        assert time.monotonic() < deadline
        time.sleep(.01)
    return job


def test_a_web_map_is_made_in_the_background_and_downloaded(made):
    world, asked = made
    registry = JobRegistry("web-exports", gate=MemoryGate())
    answer = post_web_export("w1", str(world), {"kind": "web-map", "language": "de"}, {"launch": registry.launch})
    export_id = answer.body["export_id"]
    assert answer.status < 300 and web_exports.EXPORT_ID.fullmatch(export_id)
    job = _finish(registry, export_id)
    assert job["status"] == "completed" and job["progress"] == 100, job
    file = job["outputs"]["web_export"]
    assert file["name"] == "solaria_web-map.zip" and file["id"] == export_id
    # Each place once, all its layers together, from the whole world inwards.
    assert len(asked) == 2 + 8 + 32 and all(layers == ["relief", "biomes"] for layers, _at in asked)
    sent = get_web_export("w1", str(world), {"id": [export_id]}, {})
    assert sent.download_name == file["name"] and Path(sent.path).stat().st_size == file["bytes"]
    with ZipFile(sent.path) as archive:
        names = [name for name in archive.namelist() if name.startswith("tiles/")]
        assert len(names) == 84 and names[:3] == ["tiles/relief/0/0/0.jpg", "tiles/biomes/0/0/0.jpg",
                                                  "tiles/relief/0/1/0.jpg"]
        assert Image.open(BytesIO(archive.read(names[-1]))).size == (512, 512)
    # The file is of this world alone, and no id reaches outside the folder.
    for world_id, asked_id in (("w2", export_id), ("w1", "webexport_" + "0" * 32), ("w1", "../worlds/w1")):
        assert get_web_export(world_id, str(world), {"id": [asked_id]}, {}).status == 404
    # Nothing was written in the world, and this machine's pace is kept.
    assert {path.name for path in world.iterdir()} == {".map-tiles", "world.json", "world_summary.json"}
    assert json.loads((world.parent / ".web-exports" / "pace.json").read_text())["seconds_per_tile"] >= 0


def test_a_stopped_export_leaves_nothing_behind(made, monkeypatch):
    world, asked = made
    drawing, go = threading.Event(), threading.Event()
    plain = offline_web_map.map_tiles.render_place

    def slow(*args, **kwargs):
        drawing.set()
        assert go.wait(20)
        return plain(*args, **kwargs)
    monkeypatch.setattr(offline_web_map.map_tiles, "render_place", slow)
    registry = JobRegistry("web-exports", gate=MemoryGate())
    export_id = post_web_export("w1", str(world), {"kind": "web-map"}, {"launch": registry.launch}).body["export_id"]
    assert drawing.wait(20)
    registry.request_cancel(export_id)
    go.set()
    assert _finish(registry, export_id)["status"] == "cancelled"
    assert len(asked) < 42
    assert not [path for path in (world.parent / ".web-exports").iterdir() if path.is_dir()]
    assert get_web_export("w1", str(world), {"id": [export_id]}, {}).status == 404


def test_only_the_newest_exports_are_kept(made):
    world, _asked = made
    registry = JobRegistry("web-exports", gate=MemoryGate())
    ids = []
    for _turn in range(web_exports.KEEP + 1):
        ids.append(post_web_export("w1", str(world), {"kind": "web-map"}, {"launch": registry.launch})
                   .body["export_id"])
        assert _finish(registry, ids[-1])["status"] == "completed"
        time.sleep(.02)
    assert [get_web_export("w1", str(world), {"id": [one]}, {}).status == 404 for one in ids[:1]] == [True]
    assert all(get_web_export("w1", str(world), {"id": [one]}, {}).download_name for one in ids[1:])


def test_what_cannot_be_exported_is_refused_before_a_job(made, monkeypatch):
    world, _asked = made

    def launch(_spec):
        raise AssertionError("no job")
    assert post_web_export("w1", str(world), {"kind": "atlas"}, {"launch": launch}).status == 400
    assert post_web_export("w1", str(world), {"kind": "web-map", "players": True}, {"launch": launch}).status == 404
    monkeypatch.setattr(offline_web_map, "_campaign", lambda *_a: {"id": "c", "visible_map_views": []})
    refused = post_web_export("w1", str(world), {"kind": "website", "players": True}, {"launch": launch})
    assert refused.status == 400 and "map layer" in refused.body["error"]


def test_the_estimate_counts_the_tiles_already_drawn_and_this_machines_pace(made, monkeypatch):
    world, _asked = made
    monkeypatch.setattr(offline_web_map, "_workers", lambda _world: 2)
    ask = lambda: get_offline_web_map("w1", str(world), {"estimate": ["1"]}, {}).body  # noqa: E731
    first = ask()
    assert first["undrawn_tiles"] == first["tiles"] == 84
    assert first["seconds"][0] < first["seconds"][1] and str(first["time"]).startswith("About ")
    # Tiles of other levels, views and versions of the world are not counted.
    for name in ("a1b2c3-relief-0-0-0-plain", "a1b2c3-relief-2-7-3-plain", "a1b2c3-relief-5-0-0-plain",
                 "a1b2c3-relief-0-1-0-lakes", "ffffff-relief-0-1-0-plain", "a1b2c3-koppen-0-1-0-plain"):
        (world / ".map-tiles" / f"{name}{TILE_SUFFIX}").write_bytes(b"")
    assert ask()["undrawn_tiles"] == 82
    root = world.parent / ".web-exports"
    root.mkdir()
    (root / "pace.json").write_text(json.dumps({"seconds_per_tile": 3.0}))
    slower = ask()["seconds"]
    assert slower[0] > first["seconds"][1] and slower[1] == pytest.approx(82 * 3 * 1.5 / 2, rel=.1)


def test_an_export_beside_a_world_build_says_what_holds_it_up(made, monkeypatch, tmp_path):
    """Asked for while a world was being built it stood at "Map tiles: 0 of
    4092" with no reason: the build has the memory the map's workers take."""
    from world import jobs
    world, _asked = made
    other = tmp_path / "worlds" / "w2"
    other.mkdir()
    (other / "world.json").write_text(json.dumps({"id": "w2", "name": "Varda"}))
    gate = MemoryGate()
    monkeypatch.setattr(jobs, "MEMORY_GATE", gate)
    registry = JobRegistry("web-exports", gate=gate)
    built, drawn = threading.Event(), threading.Event()
    launch = lambda job: registry.launch(job)  # noqa: E731
    launch(jobs.JobLaunch(world_id="w2", seed=1, preset="balanced", first_line="", first_step="", world_dir=str(other),
                          kind="generation", runner=lambda handle: (built.wait(30), handle.complete("done"))))
    place = offline_web_map.map_tiles.render_place
    monkeypatch.setattr(offline_web_map.map_tiles, "render_place",
                        lambda *args, **kwargs: (drawn.wait(30), place(*args, **kwargs))[1])

    def step(text, export_id):
        deadline = time.monotonic() + 20
        while True:
            job = registry.status_snapshot(export_id, "", 0)
            if job["current_step"] == text:
                return job
            assert time.monotonic() < deadline, job["current_step"]
            time.sleep(.02)
    try:
        answer = post_web_export("w1", str(world), {"kind": "web-map"}, {"launch": launch})
        export_id = answer.body["export_id"]
        job = step("Map tiles: 0 of 84 · Varda is being built: map tiles are drawn slowly until it is done", export_id)
        assert job["i18n"]["current_step"]["join"][1]["values"] == {"world": "Varda"}
        # The build ends before the first tile is drawn: no longer said.
        built.set()
        step("Map tiles: 0 of 84", export_id)
    finally:
        built.set()
        drawn.set()
    assert _finish(registry, export_id)["status"] == "completed"
    # A pace read beside a build is not this machine's pace.
    assert not (world.parent / ".web-exports" / "pace.json").exists()


def test_other_work_and_plates_hold_an_export_up_without_a_world_s_name(monkeypatch):
    from world import jobs
    gate = MemoryGate()
    monkeypatch.setattr(jobs, "MEMORY_GATE", gate)
    assert web_exports.held_up() is None
    gate.acquire("jobs", "x", "render_studio")
    assert web_exports.held_up() == "Other work is running: map tiles are drawn slowly until it is done"


def test_the_time_left_waits_for_a_pace_and_counts_what_is_left_to_draw(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(web_exports.time, "monotonic", lambda: clock[0])
    said = []
    watch = web_exports.Watch(lambda fraction, text, left: said.append((fraction, str(text), left())))
    watch.begin(100, 6, 60)
    assert said == [(0.03, "Map tiles: 0 of 600", web_exports.NO_PACE)]
    for _place in range(40):  # already drawn: they go by at once
        clock[0] += .1
        watch.place(None, 4)
    assert watch.left() is None  # nothing drawn yet, so nothing is promised
    for _place in range(20):
        clock[0] += 2
        watch.place(8.0, 4)
    left = watch.left()
    # A drawn place every 2 s, 40 more to draw.
    assert left["eta"] == 80 and left["confidence"] == "medium"
    assert watch.pace() == pytest.approx(8 / 6)
    fractions = [row[0] for row in said]
    assert fractions == sorted(fractions) and said[-1][1] == "Map tiles: 360 of 600"
