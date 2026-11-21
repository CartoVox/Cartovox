"""A region island's old site is sea after Move island, on real worlds
(world/region_island_moves.py, world/continent_terrain.py tile_ground).

On a Sketch world's region, the islands only the region holds are each
picked up, set down out at sea and the region rebuilt. Every cell the
island stood on at its old site is sea afterwards. Three things stood
land back up there: an islet the finer coast drew apart from the step
above's land was held at the shore (a flat skin half a metre up); a barrier
island was built again where it had been by the sea, with its lagoon; and
the cells round a lagoon left there took its cell's mean and rose above
the sea. The seeds are ones whose regions held each case.
"""
import dataclasses
import json

import cv2
import numpy as np
import pytest

from world import continent_sculpt as cs
from world import region_generation as rg
from world import region_island_moves as rim
from world import region_maps as rm
from world import region_sculpt as rsc
from world.sphere import Grid

ROOM = {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1024 ** 4,
        "memory_available_bytes": 32 * 1024 ** 3, "cpus": 12}
#: Cells across a region's Standard level: its finest step a quarter of a
#: kilometre on a 160 km region, as a small region world's is.
STANDARD_CELLS = 600
WIDTH_KM = 160.0
#: Islets moved on each region, smallest first.
MOVES = 4


def _coast(world):
    """The world cell most like an archipelago's coast: a third or so of its
    neighbourhood land, and the most small landmasses round it."""
    with np.load(world / "world_data.npz") as data:
        land = np.asarray(data["land"], dtype=bool)
        labels = np.asarray(data["landmass_id"])
    h, w = land.shape
    ids, sizes = np.unique(labels[labels > 0], return_counts=True)
    small = np.isin(labels, ids[sizes <= 4])
    best = None
    for r in range(20, h - 20):
        for c in range(w):
            share = land[r - 1:r + 2, [(c + k) % w for k in (-1, 0, 1)]].mean()
            if 0.2 <= share <= 0.6:
                score = small[r - 2:r + 3, [(c + k) % w for k in range(-2, 3)]].sum() \
                    + 1.0 - abs(share - 0.4)
                if best is None or score > best[0]:
                    best = (score, r, c)
    _score, r, c = best
    return 90.0 - (r + 0.5) * 180.0 / h, -180.0 + (c + 0.5) * 360.0 / w


@pytest.fixture(params=[101, 23])
def region(request, tmp_path, monkeypatch):
    from generate import build_world
    from world.config import CONFIG
    from world.generation_quality import SKETCH_MINIMUMS
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(rm, "DETAIL_LEVELS", {"standard": STANDARD_CELLS,
                                              "high": 2 * STANDARD_CELLS,
                                              "ultra": 4 * STANDARD_CELLS})
    world = tmp_path / "world"
    build_world(dataclasses.replace(CONFIG, seed=request.param, out_dir=str(world),
                                    **SKETCH_MINIMUMS),
                atlas_enabled=False, log_callback=lambda *_: None)
    lat, lon = _coast(world)
    made = rm.create_region(str(world), {"kind": "centre", "lat": lat, "lon": lon,
                                         "width": WIDTH_KM, "height": WIDTH_KM},
                            "Skerries", room=ROOM)
    rg.generate(str(world), made["id"], "standard", workers=1, room=ROOM)
    return world, made["id"]


def _finest(world, rid):
    steps = rm.plan_level(str(world), rm.read_spec(str(world), rid), "standard")["steps"]
    fine = steps[-1]
    z, known = rsc.stored_ground(str(world), rid, "standard", fine,
                                 (0, fine.frame.h, 0, fine.frame.w))
    return fine, z, known


@pytest.mark.merge_on_demand
def test_every_region_islet_moved_out_to_sea_leaves_sea_behind(region):
    world, rid = region
    fine, z, known = _finest(world, rid)
    count, labels = cv2.connectedComponents((known & (z > 0)).astype(np.uint8), connectivity=4)
    sizes = np.bincount(labels.ravel())
    reach = max(8, fine.frame.w // 30)
    open_sea = cv2.erode(((z <= 0) & known).astype(np.uint8),
                         np.ones((2 * (reach // 3) + 1,) * 2, np.uint8)) > 0
    sea_rows, sea_cols = np.nonzero(open_sea)
    with np.load(world / "world_data.npz") as data:
        arrays = {name: np.asarray(data[name]) for name in data.files}
    radius = float(json.loads((world / "world_config.json").read_text())["radius_km"])
    grid = Grid(arrays["elevation"].shape[1], arrays["elevation"].shape[0], radius)
    moved = []
    for k in np.argsort(sizes):
        if len(moved) >= MOVES:
            break
        if k == 0 or not 8 <= sizes[k] <= 20000:
            continue
        island = labels == k
        inside = cv2.distanceTransform(island.astype(np.uint8), cv2.DIST_L2, 3)
        row, col = np.unravel_index(int(np.argmax(inside)), inside.shape)
        try:
            picked = rim.pick(str(world), rid, "standard", float(fine.frame.lat_deg[row, col]),
                              float(fine.frame.lon_deg[row, col]))
        except ValueError:
            continue
        if picked["kind"] != "region":
            continue
        # Open sea clear of the old site.
        far = (sea_rows - row) ** 2 + (sea_cols - col) ** 2
        clear = far >= (reach + 2.5 * np.sqrt(sizes[k])) ** 2
        if not clear.any():
            continue
        best = int(np.argmin(np.where(clear, far, np.inf)))
        target = {"lat": float(fine.frame.lat_deg[sea_rows[best], sea_cols[best]]),
                  "lon": float(fine.frame.lon_deg[sea_rows[best], sea_cols[best]])}
        record = rim.move(str(world), rid, "standard", {"mode": "island_move",
                                                        "pick": picked["pick"],
                                                        "target": target,
                                                        "rotation_deg": 15})["record"]
        # The world's rebuild: its heights take the fold, the list is saved.
        elevation = arrays["elevation"].astype(np.float64)
        cs.apply_fold(grid, elevation, record)
        np.savez_compressed(world / "world_data.npz",
                            **{**arrays, "elevation": elevation.astype(np.float32)})
        (world / "overrides.json").write_text(json.dumps({"elevation_nudges": [record]}))
        rg.generate(str(world), rid, "standard", workers=1, room=ROOM)
        _fine, after, _known = _finest(world, rid)
        left = after[island]
        moved.append((int(sizes[k]), int((left > 0).sum()),
                      sorted(round(float(v), 2) for v in left[left > 0])[:6]))
        # Undo for the next.
        np.savez_compressed(world / "world_data.npz", **arrays)
        (world / "overrides.json").write_text(json.dumps({"elevation_nudges": []}))
        rg.generate(str(world), rid, "standard", workers=1, room=ROOM)
    assert moved, "the region holds no islet of its own to move"
    assert all(land == 0 for _size, land, _heights in moved), moved
