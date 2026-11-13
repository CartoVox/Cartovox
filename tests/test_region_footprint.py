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
    # The world numbering its basins again beyond it, too.
    basins = np.asarray(task["crop"]["fields"]["drainage_basin_id"])
    renumbered = np.where(footprint, basins, basins + 1000).astype(basins.dtype)
    assert rg.reads_hold(reference, rg.task_reads(_with(task, "drainage_basin_id", renumbered)))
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
    # A finer step reads the step above, not the world's crop.
    assert rg.world_footprint({**task, "parent": {}}) is None
