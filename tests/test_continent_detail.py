"""A continent's finer detail, built on demand (docs/continent-maps.md, C8 and
C10): Fine and Finest tiles under a window, their means the level above's,
Standard and the world left byte for byte, the disk budget, the viewer
reading them where they are built, and Free finer detail."""

import hashlib
import io
import os
import shutil
import time

import numpy as np
import pytest
from PIL import Image

from world import continent_detail as cd
from world import continent_generation as gen
from world import continent_tiles as ct
from world import continent_views as cv
from world import continents as cn
from world import region_steps as rs

from test_continent_generation import _saved_world


def _hashes(world):
    """Every file of the world and of its continent's Standard level."""
    out = {}
    for base, _dirs, files in os.walk(world):
        for name in files:
            path = os.path.join(base, name)
            relative = os.path.relpath(path, world)
            parts = relative.split(os.sep)
            if parts[0] == cn.CACHE_DIR and (len(parts) < 3 or parts[2] in cd.FINER
                                              or parts[-1] in ("continent.json", cd.RECORD_NAME)):
                continue
            with open(path, "rb") as handle:
                out[relative] = hashlib.sha256(handle.read()).hexdigest()
    return out


@pytest.fixture(scope="module")
def standard(tmp_path_factory):
    """The test world with its continent's Standard level built once, on
    48-cell tiles (copied for each test)."""
    patch = pytest.MonkeyPatch()
    patch.setattr(cn, "TILE_CELLS", 48)
    patch.setattr(ct, "TILE_CELLS", 48)
    cn._ANALYSES.clear()
    root = tmp_path_factory.mktemp("detail")
    world = _saved_world(root)
    gen.generate(str(world), 1, workers=1)
    yield world
    patch.undo()
    cn._ANALYSES.clear()


@pytest.fixture
def world(standard, tmp_path):
    copy = tmp_path / "world_c2"
    shutil.copytree(standard, copy)
    cn._ANALYSES.clear()
    cv._ARRAYS.clear()
    cv._TILES.clear()
    yield copy
    cv._ARRAYS.clear()
    cv._TILES.clear()


def _window(world, share=0.1):
    frame = cn.frame_continent(str(world), 1).frame
    h, w = frame.h, frame.w
    return [h * (0.5 - share), h * (0.5 + share), w * (0.5 - share), w * (0.5 + share)]


def test_the_finer_levels_nest_in_standard():
    from world.sphere import Grid
    # Sketch, Quick and Full: Fine about 3.5 km and Finest about 1.7 km.
    for height in (180, 360, 720):
        grid = Grid(2 * height, height, 6371.0)
        factors = [cn.level_factor(grid, level) for level in cn.LEVEL_ORDER]
        assert factors[1] >= 2 * factors[0] and factors[2] >= 2 * factors[1]
        cell = cn.world_cell_km(grid)
        assert 2.5 < cell / factors[1] < 5.0 and 1.2 < cell / factors[2] < 2.5


def test_fine_detail_is_built_under_a_window_and_leaves_standard_alone(world):
    before = _hashes(world)
    window = _window(world)
    planned = cd.plan(str(world), 1, "fine", window)
    assert planned["new"]["fine"] and not planned["new"]["finest"]
    out = cd.generate(str(world), 1, "fine", window, workers=1)
    assert out["counts"]["fine"]["built"] == len(planned["new"]["fine"])
    summary = out["summary"]
    assert summary["status"] == "current"
    assert summary["levels"]["fine"]["tiles"] == len(planned["new"]["fine"])
    assert summary["disk_bytes"] > 0
    # Standard and the world are as they were, byte for byte.
    assert _hashes(world) == before
    # Each Standard cell's mean is kept on its fine cells.
    steps = cd.steps_of(str(world), 1)
    layout = cd.ContinentLayout(str(world), 1)
    sf = steps[1]
    f = sf.factor
    for tile in layout.step_tiles(sf):
        r0, r1, c0, c1 = tile["core"]
        fine, known = rs.read_window([tile], (r0, r1, c0, c1), ("elevation",))
        coarse, _ = rs.read_window(layout.step_tiles(steps[0]), (r0 // f, r1 // f, c0 // f,
                                                                 c1 // f), ("elevation", "land"))
        h, w = (r1 - r0) // f, (c1 - c0) // f
        blocks = fine["elevation"][:h * f, :w * f].astype(float).reshape(h, f, w, f)
        whole = known[:h * f, :w * f].reshape(h, f, w, f).all(axis=(1, 3))
        land = coarse["land"][:h, :w] & whole
        assert np.abs(blocks.mean(axis=(1, 3)) - coarse["elevation"][:h, :w])[land].max() < 0.05
        # Real detail between them.
        assert np.median(blocks.std(axis=(1, 3))[land]) > 1.0
    # Asked again, every tile is kept.
    again = cd.generate(str(world), 1, "fine", window, workers=1)
    assert again["counts"]["fine"] == {"built": 0, "kept": len(planned["new"]["fine"]),
                                       "watered": 0, "classified": 0}


def test_fine_reads_the_saved_standard_partition_across_the_date_line(world, monkeypatch):
    # The saved continent spans the longitude seam. Its 48-cell tiles,
    # including the clipped last row and column, must still be read together
    # if the worker planning Fine uses a larger tile size.
    directory = str(world)
    window = _window(world)
    parent = cd.steps_of(directory, 1)[0]
    bounds = (0, parent.frame.h, 0, parent.frame.w)

    def ground(step):
        tiles = cd.ContinentLayout(directory, 1).step_tiles(step)
        fields, known = rs.read_window(tiles, bounds, ("elevation",))
        return fields["elevation"], known

    expected, coverage = ground(parent)
    monkeypatch.setattr(cn, "TILE_CELLS", 512)
    monkeypatch.setattr(ct, "TILE_CELLS", 512)
    cn._ANALYSES.clear()
    current = cd.steps_of(directory, 1)[0]
    assert len(current.tiles) < len(parent.tiles)
    actual, known = ground(current)
    np.testing.assert_array_equal(known, coverage)
    np.testing.assert_array_equal(actual, expected)
    result = cd.generate(directory, 1, "fine", window, workers=1)
    assert result["counts"]["fine"]["built"] > 0


def test_finest_builds_the_fine_tiles_it_reads(world):
    window = _window(world, 0.02)
    planned = cd.plan(str(world), 1, "finest", window)
    assert planned["new"]["finest"] and planned["new"]["fine"]
    cd.generate(str(world), 1, "finest", window, workers=1)
    record = cd.read_record(str(world), 1)
    steps = cd.steps_of(str(world), 1)
    for tile_id in planned["new"]["finest"]:
        assert set(cd.parents_needed(steps[2], steps[1], [tile_id])) <= set(
            cd.built_tiles(record, "fine"))
    state = cd.state(str(world), 1)
    assert [row["level"] for row in state["levels"]] == ["fine", "finest"]
    assert cd.extra_levels(state) == round(np.log2(cd.per_standard(steps, "finest")))


def test_the_viewer_draws_the_finer_level_where_it_is_built(world):
    window = _window(world)
    info = cv.describe(str(world), 1)
    assert info["max_level"] == info["standard_max_level"]
    assert info["detail"]["status"] == "none"
    deep = info["max_level"]
    frame = info["frame"]
    scale = info["base_pixels_per_cell"] * 2 ** deep
    x = int((frame["width"] / 2) * scale // cv.TILE_SIZE)
    y = int((frame["height"] / 2) * scale // cv.TILE_SIZE)
    plain = cv.render_tile(str(world), 1, "relief", deep, x, y)
    far = cv.render_tile(str(world), 1, "relief", deep, 0, 0)
    cd.generate(str(world), 1, "fine", window, workers=1)
    info = cv.describe(str(world), 1)
    steps = cd.steps_of(str(world), 1)
    assert info["max_level"] == info["standard_max_level"] + round(
        np.log2(cd.per_standard(steps, "fine")))
    assert info["detail"]["status"] == "current" and info["detail"]["coverage"]["fine"]
    # The same tile, now drawn from the fine ground; one with no fine tile
    # under it is drawn from Standard as before.
    finer = cv.render_tile(str(world), 1, "relief", deep, x, y)
    assert finer != plain
    assert cv.render_tile(str(world), 1, "relief", deep, 0, 0) == far
    image = np.asarray(Image.open(io.BytesIO(finer)).convert("RGB"), dtype=float)
    assert image.std() > 1.0
    for view in ("biomes", "koppen", "natural_colour", "temperature"):
        assert cv.render_tile(str(world), 1, view, deep, x, y)
    coast = cv.render_geography(str(world), 1, deep, x, y)
    assert coast.startswith(b"{")
    # Deeper than Standard's own pyramid, the finer level is drawn.
    assert cv.render_tile(str(world), 1, "relief", info["max_level"], x * 4, y * 4)


def test_readings_exports_plates_and_catalogue_views_read_the_finer_level(world):
    """A clicked cell, a large map, a plate and a catalogue view read the
    finest level built where they look, and Standard elsewhere."""
    from world import continent_atlas as ca
    from world import continent_catalog as cc
    from world import large_maps as lm
    before = cv.read_cell(str(world), 1, 0.5, 0.5)
    assert before["level"] == "standard"
    subject = lm.ContinentSubject(str(world), 1)
    layout = lm.Layout(subject.frame, 4 * max(subject.frame.w, subject.frame.h), 1.0)
    x0, y0 = layout.width // 2 - 64, layout.height // 2 - 64
    plain = lm.raster_block(subject, layout, "relief", None, x0, y0, 128, 128)
    plate = {"id": "p", "window": [0, subject.frame.h, 0, subject.frame.w]}
    key = ca._key(str(world), 1, plate)
    cd.generate(str(world), 1, "fine", _window(world), workers=1)
    cv._TILES.clear()

    # The cell reading is the Fine cell's, from its own archive.
    cell = cv.read_cell(str(world), 1, 0.5, 0.5)
    assert cell["level"] == "fine" and cell["cell_km"] < before["cell_km"]
    row = cd.state(str(world), 1)["levels"][0]
    fields, known = cd.read(row, (cell["row"], cell["row"] + 1, cell["col"], cell["col"] + 1),
                            ("elevation",))
    assert known[0, 0] and cell["elevation_m"] == round(float(fields["elevation"][0, 0]), 1)
    # Far from any Fine tile it is Standard's.
    assert cv.read_cell(str(world), 1, 0.01, 0.01)["level"] == "standard"

    # A large map drawn finer than Standard's cells reads the Fine ground.
    subject = lm.ContinentSubject(str(world), 1)
    finer = lm.raster_block(subject, layout, "relief", None, x0, y0, 128, 128)
    assert finer.shape == plain.shape and not np.array_equal(finer, plain)
    # So does a plate, drawn again once finer detail is built.
    assert ca._key(str(world), 1, plate) != key
    window = ca.ContinentWindow(str(world), 1, [subject.frame.h // 4, subject.frame.h,
                                                subject.frame.w // 4, subject.frame.w])
    assert window._finer(np.array([subject.frame.h / 4]), np.array([subject.frame.w / 4]),
                         4.0) is not None

    # A catalogue view's own fields come from the Fine tile under the pixels.
    target = cc.continent_target(str(world), 1)
    rows = subject.frame.h / 2 + (np.arange(64) + 0.5) / 4.0
    cols = subject.frame.w / 2 + (np.arange(64) + 0.5) / 4.0
    parts = target.finer(rows, cols, 4.0)
    assert parts and parts[0][2].source.frame.cell_km < subject.frame.cell_km
    fine = cc.paint_block(target, "rugosity", rows, cols, 4.0)
    target.finer = None
    assert not np.array_equal(fine, cc.paint_block(target, "rugosity", rows, cols, 4.0))


def test_the_disk_budget_leaves_tiles_out(world):
    window = _window(world)
    planned = cd.plan(str(world), 1, "fine", window, budget_bytes=1)
    assert planned["new"]["fine"] == [] and planned["left_out"] == planned["wanted"] > 0
    cd.set_budget(str(world), 1, 512)
    assert cd.read_record(str(world), 1)["budget_bytes"] == 512 * 1024 ** 2
    # The budget in force before the author chooses is one the panel offers.
    assert cd.DEFAULT_BUDGET_BYTES // 1024 ** 2 in cd.BUDGET_CHOICES_MB
    with pytest.raises(ValueError):
        cd.set_budget(str(world), 1, 7)


def test_free_finer_detail_removes_it_and_nothing_else(world):
    before = _hashes(world)
    cd.generate(str(world), 1, "fine", _window(world), workers=1)
    freed = cd.free(str(world), 1)
    assert freed["freed_bytes"] > 0
    for level in cd.FINER:
        assert not os.path.exists(cd.level_dir(str(world), 1, level))
    assert cd.state(str(world), 1) is None
    assert cd.summary(str(world), 1)["status"] == "none"
    assert _hashes(world) == before


def test_finer_detail_goes_out_of_date_with_standard(world):
    cd.generate(str(world), 1, "fine", _window(world), workers=1)
    assert cd.state(str(world), 1) is not None
    record = cn.continent_record(str(world), 1)
    record["levels"]["standard"]["tiles"][0]["digest"] = "changed"
    from world.manifest import atomic_write_json
    atomic_write_json(cn.record_path(str(world), 1), record)
    assert cd.state(str(world), 1) is None
    assert cd.summary(str(world), 1)["status"] == "out_of_date"


def test_the_routes_build_through_a_job_and_free(world):
    from studio_routes.jobs import dispatch_job_route
    from studio_routes.library import dispatch_library_route
    from world.jobs import JobRegistry, MemoryGate
    root = str(world.parent)
    registry = JobRegistry("continent-detail-test", gate=MemoryGate())
    context = {"launch": registry.launch}

    def post(path, body=None):
        return dispatch_job_route(path, body=body or {}, worlds_root=root, context=context)

    base = "/api/worlds/world_c2/continents"
    assert post(f"{base}/L1/detail").status == 404
    assert post(f"{base}/1/detail", {"level": "standard"}).status == 400
    assert post(f"{base}/1/detail", {"window": [5, 1, 0, 2]}).status == 400
    saved = post(f"{base}/1/detail", {"budget_mb": 1024, "build": False})
    assert saved.status == 200 and saved.body["detail"]["budget_bytes"] == 1024 * 1024 ** 2
    started = post(f"{base}/1/detail", {"level": "fine", "window": _window(world)})
    assert started.status == 200 and started.body["plan"]["new"]["fine"]
    deadline = time.time() + 600
    while registry.jobs["world_c2"]["status"] in ("running", "queued"):
        assert time.time() < deadline
        time.sleep(0.2)
    job = registry.jobs["world_c2"]
    assert job["status"] == "completed", job.get("error")
    assert job["kind"] == "continent_detail"
    # The job must build exactly the window the route priced and queued.
    built = cd.built_tiles(cd.read_record(str(world), 1), "fine")
    assert set(built) == set(started.body["plan"]["new"]["fine"])
    assert post(f"{base}/1/detail", {"level": "fine", "window": _window(world)}).body[
        "status"] == "ready"
    gone = dispatch_library_route("DELETE", f"{base}/1/detail", query={}, worlds_root=root)
    assert gone.status == 200 and gone.body["freed_bytes"] > 0


def test_the_level_a_zoom_reads():
    rows = [{"level": "fine", "per": 2, "cores": [[0, 10, 0, 10]]},
            {"level": "finest", "per": 4, "cores": [[2, 4, 2, 4]]}]
    detail = {"levels": rows, "revision": "r"}
    assert cd.level_for(detail, 1.0) is None
    assert cd.level_for(detail, 1.5)["level"] == "fine"
    assert cd.level_for(detail, 3.0)["level"] == "finest"
    assert cd.level_for(detail, 64.0)["level"] == "finest"
    assert cd.covers(rows[0], 9.5, 12, 9.5, 12) and not cd.covers(rows[1], 5, 6, 5, 6)
    assert cd.extra_levels(detail) == 2 and cd.extra_levels(None) == 0


_BUILD_LEVEL = cd._build_level


def test_the_tile_nearest_the_view_is_shown_first_and_the_world_read_once(world, monkeypatch):
    """The new tile nearest the middle of the view is finished (ground,
    water and life) before the others, a second request takes the world as
    the first read it, and the tiles come out as one pass would build them."""
    window = _window(world, 0.2)
    planned = cd.plan(str(world), 1, "fine", window)
    assert len(planned["new"]["fine"]) > 2
    first = planned["new"]["fine"][0]
    seen = []
    save = cd._save

    def watching(world_dir, number, record):
        done = sorted(cd.built_tiles(record, "fine"))
        if done and not seen:
            seen.append(done)
        save(world_dir, number, record)

    reads = []
    world_inputs = gen.world_inputs

    def counted(*args, **kwargs):
        reads.append(1)
        return world_inputs(*args, **kwargs)

    monkeypatch.setattr(cd, "_save", watching)
    monkeypatch.setattr(gen, "world_inputs", counted)
    cd._forget_inputs()
    cd.generate(str(world), 1, "fine", window, workers=1)
    assert seen == [[first]]
    cd.generate(str(world), 1, "fine", window, workers=1)
    assert len(reads) == 1
    # A world whose files change is read afresh.
    config = world / "world_config.json"
    stamp = config.stat().st_mtime_ns + 10 ** 9
    os.utime(config, ns=(stamp, stamp))
    cd.generate(str(world), 1, "fine", window, workers=1)
    assert len(reads) == 2
    cd._forget_inputs()

    def tiles():
        return {tile_id: (t["digest"], t["water_digest"], t["surface_digest"])
                for tile_id, t in cd.built_tiles(cd.read_record(str(world), 1), "fine").items()}

    shown_first = tiles()
    cd.free(str(world), 1)
    monkeypatch.setattr(cd, "_build_level", lambda *a, first=None, **k: _BUILD_LEVEL(*a, **k))
    cd.generate(str(world), 1, "fine", window, workers=1)
    assert tiles() == shown_first


def test_a_rectangle_of_land_steps_and_a_diagonal_does_not():
    """Axis-aligned edges of a block count as stairs; a one-cell diagonal has no run."""
    block = np.zeros((12, 16), dtype=bool)
    block[2:8, 3:10] = True
    _coast, corners, horizontal, vertical = cd._shore_grid(block)
    assert int(corners.sum()) >= 4
    assert int(horizontal.sum()) + int(vertical.sum()) >= 3
    diagonal = np.zeros((12, 16), dtype=bool)
    for index in range(8):
        diagonal[index + 2, index + 2] = True
    _coast, _corners, horizontal, vertical = cd._shore_grid(diagonal)
    assert int(horizontal.sum()) + int(vertical.sum()) == 0


def test_stair_stepped_shores_are_ranked_and_one_tile_is_rebuilt(world, monkeypatch):
    """A scan ranks uncovered Standard shore, and rebuilding one tile builds only that tile."""
    from studio_routes.jobs import dispatch_job_route
    from studio_routes.world_read import dispatch_world_read_route
    from world.jobs import JobRegistry, MemoryGate
    before = _hashes(world)
    report = cd.blocky_shores(str(world), 1, "fine")
    assert report["count"] >= 1, report
    scores = [row["score"] for row in report["tiles"]]
    assert scores == sorted(scores, reverse=True)
    assert all(0 <= row["fx0"] < row["fx1"] <= 1 and 0 <= row["fy0"] < row["fy1"] <= 1
               for row in report["tiles"])
    assert _hashes(world) == before
    first = report["tiles"][0]["tile_id"]
    planned = cd.plan(str(world), 1, "fine", tile_ids=[first])
    assert planned["wanted"] == 1 and planned["new"]["fine"] == [first]
    with pytest.raises(ValueError, match="not part of this continent"):
        cd.plan(str(world), 1, "fine", tile_ids=["not-a-tile"])
    assert _hashes(world) == before
    root = str(world.parent)
    read = dispatch_world_read_route(
        f"/api/worlds/{world.name}/continent-blocky-shores",
        query={"number": ["1"], "level": ["fine"]}, worlds_root=root)
    assert read.status == 200 and read.body["tiles"][0]["tile_id"] == first
    refused = dispatch_world_read_route(
        f"/api/worlds/{world.name}/continent-blocky-shores",
        query={"number": ["1"], "level": ["standard"]}, worlds_root=root)
    assert refused.status == 400
    seen = {}

    def recorded(handle, *args, tile_ids=None, **kwargs):
        seen["tile_ids"] = list(tile_ids or [])
        handle.complete("The finer detail is ready")

    monkeypatch.setattr(cd, "run_job", recorded)
    registry = JobRegistry("blocky-shores", gate=MemoryGate())
    started = dispatch_job_route(
        f"/api/worlds/{world.name}/continents/1/detail",
        body={"level": "fine", "window": [0, 10, 0, 10], "tile_ids": [first]},
        worlds_root=root, context={"launch": registry.launch})
    assert started.status == 200 and started.body["plan"]["new"]["fine"] == [first]
    deadline = time.time() + 30
    while registry.jobs[world.name]["status"] in ("running", "queued"):
        assert time.time() < deadline
        time.sleep(0.05)
    assert seen["tile_ids"] == [first]
    assert registry.jobs[world.name]["status"] == "completed"
    empty = dispatch_job_route(
        f"/api/worlds/{world.name}/continents/1/detail",
        body={"tile_ids": []}, worlds_root=root, context={"launch": registry.launch})
    assert empty.status == 409 and empty.body["status"] == "nothing_here"
    monkeypatch.undo()
    cd.generate(str(world), 1, "fine", tile_ids=[first], workers=1)
    built = set(cd.built_tiles(cd.read_record(str(world), 1), "fine"))
    assert built == {first}
    again = cd.blocky_shores(str(world), 1, "fine")
    assert first not in {row["tile_id"] for row in again["tiles"]}
    assert _hashes(world) == before
