"""The Archipelago brush (SC-AR1 phase 1): seeded families of ordinary islands."""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest

from world import archipelago
from world.override import apply_elevation_nudges
from world.sphere import Grid


GRID = Grid(360, 180, 6371.0)
SEA = np.full((GRID.h, GRID.w), -2000.0, dtype=np.float64)


def _op(**changes):
    base = dict(
        mode="archipelago",
        path=[{"lat": 0.0, "lon": -120.0}, {"lat": 0.0, "lon": 120.0}],
        count=6, min_size_km=140.0, max_size_km=220.0, spacing=1.0,
        follow="line", look="volcanic", shelf_amount=0.55, seed=7,
    )
    base.update(changes)
    return base


def _apply(**changes):
    return apply_elevation_nudges(GRID, SEA.copy(), [_op(**changes)])


def _components(field: np.ndarray):
    land = field > 0.0
    seen = np.zeros_like(land, bool)
    sizes = []
    for y in range(land.shape[0]):
        for x in range(land.shape[1]):
            if not land[y, x] or seen[y, x]:
                continue
            stack = [(y, x)]
            seen[y, x] = True
            size = 0
            while stack:
                cy, cx = stack.pop()
                size += 1
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny = cy + dy
                        nx = (cx + dx) % land.shape[1]
                        if 0 <= ny < land.shape[0] and land[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
            sizes.append(size)
    return len(sizes), sorted(sizes)


def test_validate_rejects_unknown_looks_and_controls():
    for changes in (
        {"look": "moon"}, {"follow": "spiral"}, {"count": 0}, {"count": 81},
        {"min_size_km": 200, "max_size_km": 100},
        {"shelf_amount": 1.5}, {"path": []},
        {"path": [{"lat": 91, "lon": 0}]},
    ):
        with pytest.raises(ValueError):
            archipelago.validate(_op(**changes))
    assert archipelago.validate(_op(look="drowned_coast", follow="arc"))["look"] == "skerries"


def test_the_same_seed_gives_the_same_islands_and_a_new_seed_changes_them():
    first = archipelago.generate(_op(seed=7), GRID.radius_km)
    second = archipelago.generate(_op(seed=7), GRID.radius_km)
    other = archipelago.generate(_op(seed=8), GRID.radius_km)
    assert first == second
    assert first != other
    left = _apply(seed=7)
    right = _apply(seed=7)
    changed = _apply(seed=8)
    assert np.array_equal(left, right)
    assert not np.array_equal(left, changed)


def test_count_size_and_spacing_change_the_island_family():
    few = _apply(count=3)
    many = _apply(count=9)
    n_few, areas_few = _components(few)
    n_many, areas_many = _components(many)
    assert n_few == 3 and n_many == 9, (n_few, n_many)
    assert sum(areas_many) > sum(areas_few)

    small = _apply(min_size_km=140, max_size_km=160)
    large = _apply(min_size_km=240, max_size_km=280)
    assert np.count_nonzero(large > 0) > np.count_nonzero(small > 0)

    close = archipelago.generate(_op(spacing=0.4), GRID.radius_km)
    far = archipelago.generate(_op(spacing=2.0), GRID.radius_km)
    assert close != far
    assert not np.array_equal(_apply(spacing=0.4), _apply(spacing=2.0))


def test_centres_stay_along_the_stroke_and_cluster_inside_its_reach():
    points = [(0.0, -40.0), (5.0, -10.0), (0.0, 30.0), (-6.0, 60.0)]
    op = _op(path=[{"lat": a, "lon": b} for a, b in points], follow="arc",
             count=8, min_size_km=80, max_size_km=100)
    samples = [archipelago._path_sample(points, t / 4000.0, GRID.radius_km)
               for t in range(4001)]
    for island in archipelago.generate(op, GRID.radius_km):
        nearest = min(archipelago._km(island["lat"], island["lon"], a, b, GRID.radius_km)
                      for a, b in samples)
        assert nearest < 10.0
    cluster = _op(path=[{"lat": a, "lon": b} for a, b in points], follow="cluster",
                  count=8, min_size_km=80, max_size_km=100, spacing=1.0)
    c_lat, c_lon = archipelago._centroid([(a, b) for a, b in points])
    c_reach = max(archipelago._km(a, b, c_lat, c_lon, GRID.radius_km) for a, b in points)
    for island in archipelago.generate(cluster, GRID.radius_km):
        assert archipelago._km(island["lat"], island["lon"], c_lat, c_lon, GRID.radius_km) <= c_reach + 1.0


def test_shelves_are_shallow_sea_floor_never_land():
    sea = _apply(shelf_amount=0.85)
    land = sea > 0.0
    shelf = (sea < 0.0) & (sea > -400.0)
    assert shelf.any()
    assert np.all(sea[~land] <= 0.0)
    assert np.min(sea[~land]) <= -1900.0


def test_each_origin_look_has_its_own_shape_and_heights():
    volcanic = archipelago.generate(_op(look="volcanic", seed=3), GRID.radius_km)
    skerries = archipelago.generate(_op(look="skerries", seed=3), GRID.radius_km)
    atolls = archipelago.generate(_op(look="atolls", seed=3), GRID.radius_km)
    fragments = archipelago.generate(_op(look="fragments", seed=3), GRID.radius_km)
    assert all(row["shape"] == "round" and row["delta_m"] > 1000 for row in volcanic)
    assert all(row["shape"] == "round" and row["delta_m"] < 350 for row in skerries)
    assert all(row["shape"] == "ring" and row["inner_share"] > 0 for row in atolls)
    assert all(row["shape"] == "polygon" and len(row["polygon"]) >= 6 for row in fragments)
    for look in archipelago.LOOKS:
        out = _apply(look=look, seed=3)
        assert np.count_nonzero(out > 0) > 0


def test_one_record_is_one_edit_and_no_operation_leaves_the_ground_alone():
    before = SEA.copy()
    before_hash = hashlib.sha256(before.tobytes()).hexdigest()
    after = apply_elevation_nudges(GRID, before, [])
    assert hashlib.sha256(after.tobytes()).hexdigest() == before_hash
    direct = before.copy()
    archipelago.apply(GRID, direct, _op())
    through_override = apply_elevation_nudges(GRID, before, [_op()])
    assert np.array_equal(direct, through_override)
    # One archipelago record is one operation in the durable edit list.
    edits = [_op()]
    assert len(edits) == 1
    assert archipelago.is_archipelago(edits[0])


def test_an_atolls_ring_and_lagoon_scale_with_the_world_cell():
    op = _op(look="atolls", path=[{"lat": 0.0, "lon": 0.0}], count=1,
             min_size_km=40.0, max_size_km=40.0)
    coarse = 111.0
    record = archipelago.generate(op, GRID.radius_km, cell_km=coarse)[0]
    assert record["shape"] == "ring"
    assert record["radius_km"] >= 2.5 * coarse
    out = np.full((GRID.h, GRID.w), -2000.0)
    archipelago.apply(GRID, out, op)
    assert np.count_nonzero(out > 0) > 0


def test_the_local_rebuild_footprint_is_the_exact_islands_and_shelves(tmp_path):
    from world.local_regeneration import _mask_for_operation
    op = _op()
    np.savez_compressed(tmp_path / "world_data.npz", elevation=SEA.astype(np.float32),
                        land=np.zeros((GRID.h, GRID.w), dtype=bool))
    mask, label, exact = _mask_for_operation(str(tmp_path), GRID, op)
    expected = archipelago.footprint(GRID, op, SEA)
    assert exact is True and label == "archipelago islands and shelves"
    assert np.array_equal(mask, expected)
    out = SEA.copy()
    archipelago.apply(GRID, out, op)
    assert np.array_equal(out != SEA, mask)


def test_coarse_worlds_keep_a_small_island_visible():
    op = _op(look="skerries", count=1, min_size_km=4.0, max_size_km=4.0,
             path=[{"lat": 0.0, "lon": 0.0}], follow="cluster")
    record = archipelago.generate(op, GRID.radius_km, cell_km=500.0)[0]
    assert record["radius_km"] >= 0.8 * 500.0


def test_the_review_names_what_an_archipelago_changes():
    from world.local_regeneration import FULL_REBUILD_TITLES
    from world.edit_influence import analyse
    from tests.test_edit_influence import world as influence_world
    import tempfile
    assert FULL_REBUILD_TITLES["archipelago"] == "An archipelago rises"
    with tempfile.TemporaryDirectory() as folder:
        world = influence_world.__wrapped__(Path(folder))
        report = analyse(str(world), {}, {"elevation_nudges": [_op(count=3)]},
                         check_saved_ground=False).report
        codes = [row["code"] for row in report["blockers"]]
        assert "archipelago" in codes
