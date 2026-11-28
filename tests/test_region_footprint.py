"""A first-step tile round a pole is measured only over the world it reads.

A disc's four first-step tiles each crop every column of the polar cap
(continent_tiles.crop_extent), so an edit anywhere on the disc moved what
all four read and all four were built again after every edit, 22-35 s even
for a stroke a fraction of a percent of the land. Each is now measured over
its footprint (region_generation.world_footprint): an edit beyond it keeps
the tile, one inside it builds it again. Built from the same footprint the
tile is the same bytes (docs/scientific-evidence/disc-tile-footprint-2026-11-13).
"""
import numpy as np
import pytest

from tests.test_region_maps import small_levels  # noqa: F401  (a fixture)

from world import region_generation as rg
from world.continent_tiles import TileWindow, world_crop_for
from world.disc_shape import HUB_GROUP_FIELD, hub_groups
from world.frames import LAEAFrame

H, W = 180, 360
# The real disc's first step: a 1,010-cell square frame on the hub, 2 x 2
# tiles of 512 cells, eight fine cells to a world cell.
RADIUS_KM = 1451.0
CELL_KM = 3.166
FACTOR = 8
SIDE = 1010


def test_adjacent_tiles_reuse_parent_fields_until_the_archive_is_replaced(tmp_path):
    from world import region_steps

    path = tmp_path / "ground.npz"
    other = tmp_path / "other.npz"
    field = np.arange(16, dtype=np.int32)
    np.savez(path, height=field)
    np.savez(other, height=-field)
    reader = region_steps.ParentTileReader(max_bytes=field.nbytes)
    first = reader(path, ("height",))
    assert reader(path, ("height",)) is first
    np.testing.assert_array_equal(reader(other, ("height",))["height"], -field)
    assert reader(path, ("height",)) is not first
    other.replace(path)
    np.testing.assert_array_equal(reader(path, ("height",))["height"], -field)
    assert reader.bytes == field.nbytes


def _task(mode="build", tile_id="0-0"):
    frame = LAEAFrame(90.0, 0.0, CELL_KM, SIDE, SIDE, RADIUS_KM)
    row, col = (int(v) for v in tile_id.split("-"))
    r0, c0 = row * 512, col * 512
    tile = {"id": tile_id, "row": row, "col": col,
            "core": [r0, min(r0 + 512, SIDE), c0, min(c0 + 512, SIDE)],
            "halo": [max(r0 - 32, 0), min(r0 + 544, SIDE), max(c0 - 32, 0), min(c0 + 544, SIDE)]}
    window = TileWindow(frame, FACTOR, tile, 1e9)
    rng = np.random.default_rng(7)
    fields = {"elevation": rng.normal(0.0, 800.0, (H, W)).astype(np.float32),
              "land": rng.random((H, W)) > 0.4,
              "drainage_basin_id": rng.integers(0, 50, (H, W)).astype(np.int32),
              HUB_GROUP_FIELD: hub_groups(H, W)}
    crop = world_crop_for(window, H, W, RADIUS_KM, fields)
    task = {"mode": mode, "tile": tile, "factor": FACTOR, "reach_km": 1e9,
            "frame": {"lat0": 90.0, "lon0": 0.0, "cell_km": CELL_KM, "width": SIDE,
                      "height": SIDE, "radius_km": RADIUS_KM, "x_min_km": frame.x_min_km,
                      "y_max_km": frame.y_max_km},
            "crop": {"height": H, "width": W, "radius_km": RADIUS_KM, "row0": crop.row0,
                     "row1": crop.row1, "col0": crop.col0, "ncols": crop.ncols,
                     "fields": crop.fields},
            "config": {}, "seed": 1, "scales": {}, "edits": []}
    return task, window, crop


def _with(task, name, value):
    return {**task, "crop": {**task["crop"], "fields": {**task["crop"]["fields"], name: value}}}


def test_a_tile_on_the_hub_reads_part_of_the_cap_it_crops():
    task, window, crop = _task()
    assert crop.full
    footprint = rg.world_footprint(task)
    assert footprint is not None and footprint.shape == crop.shape
    assert 0.1 < footprint.mean() < 0.7
    # Every cell the tile's fine cells and parent blocks fall in, and the
    # margin round them, is read.
    row, col = crop.cell_of(window.lat, window.lon)
    assert footprint[row, col].all()
    # The hub's groups are read whole: their means are held together.
    groups = np.asarray(task["crop"]["fields"][HUB_GROUP_FIELD])
    touched = np.isin(groups, np.unique(groups[footprint]))
    assert np.array_equal(touched & footprint, touched)


def test_an_edit_beyond_the_footprint_keeps_the_tile_and_one_inside_builds_it(tmp_path):
    task, _window, _crop = _task()
    footprint = rg.world_footprint(task)
    reference = str(tmp_path / "0-0.npz")
    rg.write_reads(reference, rg.task_reads(task))
    elevation = np.asarray(task["crop"]["fields"]["elevation"])
    away = elevation.copy()
    away[~footprint] += 900.0
    assert rg.reads_hold(reference, rg.task_reads(_with(task, "elevation", away)))
    # A watershed outside the read may change its terminal anchor, too.
    basins = np.asarray(task["crop"]["fields"]["drainage_basin_id"])
    renumbered = np.where(footprint, basins, basins + 1000).astype(basins.dtype)
    assert rg.reads_hold(reference, rg.task_reads(_with(task, "drainage_basin_id", renumbered)))
    # Even one different terminal inside the read must invalidate stored
    # identity, however small its share of this large crop.
    changed_anchor = basins.copy()
    changed_anchor[tuple(np.argwhere(footprint)[0])] += 2000
    water_task = {**task, "mode": "water"}
    water_reference = str(tmp_path / "water.npz")
    rg.write_reads(water_reference, rg.task_reads(water_task))
    assert not rg.reads_hold(water_reference, rg.task_reads(
        _with(water_task, "drainage_basin_id", changed_anchor)))
    inside = elevation.copy()
    r, c = np.argwhere(footprint)[len(np.argwhere(footprint)) // 2]
    inside[r, c] += 900.0
    assert not rg.reads_hold(reference, rg.task_reads(_with(task, "elevation", inside)))
    # The tile across the hub reads other cells: the same edit there
    # builds it, not this one.
    other, _w, _c = _task(tile_id="1-1")
    assert not np.array_equal(rg.world_footprint(other), footprint)


def test_only_a_ground_or_survey_pass_round_a_pole_is_cut_to_its_footprint():
    task, _window, _crop = _task()
    assert rg.world_footprint({**task, "mode": "survey"}) is not None
    # The water and the surface read their whole crop, as before.
    assert rg.world_footprint({**task, "mode": "water"}) is None
    assert rg.world_footprint({**task, "mode": "surface"}) is None
    # A crop that does not ring the pole is its footprint already.
    box = {**task, "crop": {**task["crop"], "col0": 10, "ncols": 120}}
    assert rg.world_footprint(box) is None
    # A finer step's tile is measured round its own blocks
    # (test_a_finer_steps_tile_reads_the_world_only_round_its_blocks).
    assert rg.world_footprint({**task, "parent": {}}) is not None


# ---------------------------------------------------------------------------
# A finer step's tile reads the world round its blocks only
# ---------------------------------------------------------------------------

def _region(tmp_path):
    from tests.test_region_maps import EXTENT, _room, _world
    from world import region_maps as rm
    world = _world(tmp_path)
    rid = rm.create_region(str(world), EXTENT, "Kerrow Fells", room=_room())["id"]
    rg.generate(str(world), rid, "standard", workers=1, room=_room())
    return world, rid


def _finer_tasks(world, rid, k, mode):
    from world import region_maps as rm
    from world import region_surface as rsf
    from world.continent_sculpt import fold_records
    plan = rm.plan_level(str(world), rm.read_spec(str(world), rid), "standard")
    steps = plan["steps"]
    inputs = rg._read_world(str(world), plan["grid"], steps[0], fold_records(str(world)), plan["shape"])
    from world.manifest import read_json
    stored = read_json(rg.build_path(str(world), rid, "standard"), None)
    scales = stored["steps"][k]["scales"]
    if mode == "surface":
        return steps, rsf.tasks(str(world), rid, "standard", steps, k, inputs, scales,
                                steps[k].tiles, 1)
    return steps, rg._nested_tasks(str(world), rid, "standard", steps, k, inputs, scales, mode,
                                   steps[k].tiles, 1)


def _scrambled(task, footprint):
    """``task`` with every world value outside ``footprint`` replaced."""
    fields = {}
    for name, value in task["crop"]["fields"].items():
        value = np.asarray(value)
        if value.dtype.kind == "f":
            other = value + 900.0
        elif value.dtype.kind == "b":
            other = ~value
        else:
            other = value + 7
        fields[name] = np.where(footprint, value, other).astype(value.dtype)
    return {**task, "crop": {**task["crop"], "fields": fields}}


def test_a_finer_steps_tile_reads_the_world_only_round_its_blocks(tmp_path, small_levels):
    """A finer step's tile crops the world four cells past its window, but
    reads it only at its blocks and the ring its water reads: a World-map
    edit inside that margin, which leaves the step above as it was, moved
    every finer tile's reads, and a small region was built again whole
    (5.2 s for a cell five away on this test world, 0.6 s now). Built with
    every value outside the footprint changed, the tile is the same bytes."""
    from world import region_steps as rs
    from world import region_surface as rsf
    from world.continent_generation import file_digest
    world, rid = _region(tmp_path)
    for k, mode, runner in ((1, "build", rs.run_nested_tile), (2, "build", rs.run_nested_tile),
                            (1, "water", rs.run_nested_tile), (1, "surface", rsf.runner(1))):
        steps, tasks = _finer_tasks(world, rid, k, mode)
        task = tasks[0]
        footprint = rg.world_footprint(task)
        assert footprint is not None, (k, mode)
        assert footprint.mean() < 0.5, (k, mode)
        digests = []
        for trial in (task, _scrambled(task, footprint)):
            path = str(tmp_path / f"trial-{k}-{mode}-{len(digests)}.npz")
            runner({**trial, "path": path})
            digests.append(file_digest(path))
        assert digests[0] == digests[1], (k, mode)


@pytest.mark.parametrize("cells_west", [0, 1, 2, 3, 5])
def test_a_world_edit_beside_a_small_region_builds_only_what_it_moves(
        tmp_path, small_levels, cells_west):
    """Off-map ground edits keep all three steps. An on-map edit reaches all three."""
    import json
    import shutil
    from tests.test_region_maps import EXTENT, _room
    world, rid = _region(tmp_path / "w")
    with np.load(world / "world_data.npz") as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    h, w = arrays["elevation"].shape
    row = int((90.0 - EXTENT["lat"]) * h / 180.0)
    col = (int((EXTENT["lon"] + 180.0) * w / 360.0) - cells_west) % w
    arrays["elevation"] = arrays["elevation"].copy()
    arrays["elevation"][row, col] += 90.0
    np.savez_compressed(world / "world_data.npz", **arrays)
    (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [
        {"id": "beside", "mode": "delta", "lat": 90.0 - (row + 0.5) * 180.0 / h,
         "lon": -180.0 + (col + 0.5) * 360.0 / w, "radius_km": 100.0, "delta_m": 90.0}]}))
    record = rg.generate(str(world), rid, "standard", workers=1, room=_room())
    by_step = record["measured"]["by_step"]
    built_counts = [step["built"] for step in by_step]
    assert built_counts == ([1, 4, 24] if cells_west == 0 else [0, 0, 0])
    fresh = tmp_path / "fresh"
    shutil.copytree(world, fresh)
    shutil.rmtree(fresh / "regions" / rid / "standard")
    rg.generate(str(fresh), rid, "standard", workers=1, room=_room())
    here = world / "regions" / rid / "standard"
    other = fresh / "regions" / rid / "standard"
    for pattern in ("step-*/*.npz", "step-*/water/*.npz", "step-*/surface/*.npz"):
        files = sorted(path.relative_to(here) for path in here.glob(pattern))
        assert files and files == sorted(path.relative_to(other) for path in other.glob(pattern))
        for path in files:
            assert (here / path).read_bytes() == (other / path).read_bytes(), path
