"""Plate motions an author sets: arrows on an imported plate map's regions,
and the editor's Plate motion records (world/plate_motion.py).

The tester asked to "define a direction" on imported tectonics and to change
it in the editor. Either way the motion is an Euler rotation fitted to the
arrow, and the boundary classifier then reads every boundary from the new
relative motion: mountains where plates now converge, rifts where they part.
"""
from dataclasses import replace
import math

import numpy as np
import pytest

from test_plate_map_motions import _guide, _intent
from world import plate_motion as pm
from world.config import CONFIG
from world.sphere import Grid
from world.tectonic_intent import bearing_vector
from world.tectonics import COLLIDE, SUBDUCT, ARC, RIFT, RIDGE, Tectonics

CONVERGENT = (COLLIDE, SUBDUCT, ARC)
DIVERGENT = (RIFT, RIDGE)


def _solve(*, intent=None, motions=None, guide=True, seed=7, width=96, height=48):
    cfg = replace(CONFIG, seed=seed, width=width, height=height)
    grid = Grid(width, height, cfg.radius_km)
    tec = Tectonics(grid, cfg, np.random.default_rng(seed),
                    plate_guide=_guide() if guide else None, plate_motions=motions)
    tec.intent = intent
    tec.run()
    return grid, tec


def _at(tec, plate, position):
    """Bearing and cm/yr a plate's rotation gives the ground at a point."""
    return pm.motion_at(plate.euler, plate.omega, position, tec.grid.radius_km)


def test_speed_in_cm_per_year_is_the_speed_at_the_regions_seed():
    _grid, tec = _solve(intent=_intent({'id': 'plate-map-2', 'lat': 0, 'lon': 0, 'guide_region': 1,
                                        'drift_bearing_deg': 90, 'speed_cm_yr': 5}))
    reading = _at(tec, tec.plates[1], tec.plates[1].seed_xyz)
    assert reading == {"bearing_deg": pytest.approx(90.0, abs=0.2), "speed_cm_yr": pytest.approx(5.0, abs=0.01)}
    assert pm.speed_cm_yr(pm.omega_deg_per_myr(7.5, 6371.0), 6371.0) == pytest.approx(7.5)


def test_arrows_on_a_plate_map_decide_its_boundary_types():
    """The inner plate driven north past an all but still outer one: its
    northern edge closes and its southern edge opens."""
    grid, tec = _solve(intent=_intent(
        {'id': 'plate-map-1', 'lat': 0, 'lon': 0, 'guide_region': 0,
         'drift_bearing_deg': 180, 'speed_cm_yr': 0.5},
        {'id': 'plate-map-2', 'lat': 0, 'lon': 0, 'guide_region': 1,
         'drift_bearing_deg': 0, 'speed_cm_yr': 10}))
    seed_lat = math.degrees(math.asin(tec.plates[1].seed_xyz[2]))
    lat = np.degrees(grid.lat2d)
    inner = tec.plate_id == 1
    boundary = tec.is_boundary & inner
    north = boundary & (lat > seed_lat + 4)
    south = boundary & (lat < seed_lat - 4)
    assert north.sum() > 5 and south.sum() > 5
    assert np.isin(tec.btype[north], CONVERGENT).mean() > 0.8
    assert np.isin(tec.btype[south], DIVERGENT).mean() > 0.8
    # Reversed, the two edges swap.
    grid, flipped = _solve(intent=_intent(
        {'id': 'plate-map-1', 'lat': 0, 'lon': 0, 'guide_region': 0,
         'drift_bearing_deg': 0, 'speed_cm_yr': 0.5},
        {'id': 'plate-map-2', 'lat': 0, 'lon': 0, 'guide_region': 1,
         'drift_bearing_deg': 180, 'speed_cm_yr': 10}))
    assert np.isin(flipped.btype[north], DIVERGENT).mean() > 0.8
    assert np.isin(flipped.btype[south], CONVERGENT).mean() > 0.8
    # The outlines stay as drawn.
    np.testing.assert_array_equal(flipped.plate_id, tec.plate_id)


def test_an_editor_motion_is_fitted_at_the_plates_anchor_and_moves_nothing_else():
    grid, plain = _solve(guide=False, width=120, height=60)
    target = 3
    _grid, turned = _solve(guide=False, width=120, height=60,
                           motions={target: {"bearing_deg": 200.0, "speed_cm_yr": 6.5}})
    index = pm.anchor_index(grid.xyz, grid.cell_area_km2, turned.plate_id == target)
    anchor = grid.xyz.reshape(-1, 3)[index]
    assert turned.plate_id.reshape(-1)[index] == target
    assert _at(turned, turned.plates[target], anchor) == {
        "bearing_deg": pytest.approx(200.0, abs=0.2), "speed_cm_yr": pytest.approx(6.5, abs=0.01)}
    for other in range(len(plain.plates)):
        if other != target:
            np.testing.assert_array_equal(turned.plates[other].euler, plain.plates[other].euler)
            assert turned.plates[other].omega == plain.plates[other].omega
    np.testing.assert_array_equal(turned.plate_id, plain.plate_id)
    assert turned.author_motion_report == {"plates": [
        {"plate": target, "bearing_deg": 200.0, "speed_cm_yr": 6.5}]}
    assert plain.author_motion_report is None


def test_reversing_a_plate_turns_the_boundary_it_closes_into_one_that_opens():
    grid, plain = _solve(guide=False, width=120, height=60)
    # A convergent seam the plate's own motion closes: on it the plate moves
    # at least twice as fast as the neighbour it meets.
    speed = np.hypot(plain.vel_e, plain.vel_n)
    seams = []
    for target in range(len(plain.plates)):
        for other in range(len(plain.plates)):
            seam = plain.is_boundary & (plain.plate_id == target) & (plain.other_plate == other)
            closing = seam & np.isin(plain.btype, CONVERGENT)
            if other == target or closing.sum() < 8:
                continue
            across = (plain.plate_id == other) & (plain.other_plate == target)
            ratio = speed[seam].mean() / max(speed[across].mean(), 1e-9)
            seams.append((ratio, target, other, seam))
    ratio, target, other, seam = max(seams, key=lambda row: row[0])
    assert ratio > 2
    index = pm.anchor_index(grid.xyz, grid.cell_area_km2, plain.plate_id == target)
    now = _at(plain, plain.plates[target], grid.xyz.reshape(-1, 3)[index])
    _grid, reversed_ = _solve(guide=False, width=120, height=60, motions={target: {
        "bearing_deg": (now["bearing_deg"] + 180.0) % 360.0, "speed_cm_yr": now["speed_cm_yr"]}})
    assert np.isin(plain.btype[seam], CONVERGENT).mean() > 0.6
    assert np.isin(reversed_.btype[seam], CONVERGENT).mean() < 0.2
    assert np.isin(reversed_.btype[seam], DIVERGENT).mean() > 0.5


def test_records_validate_and_the_last_enabled_one_for_a_plate_wins():
    rows = [
        {"mode": "plate_motion", "plate": 2, "bearing_deg": 370, "speed_cm_yr": 4},
        {"mode": "plate_motion", "plate": 2, "bearing_deg": 90, "speed_cm_yr": 8},
        {"mode": "plate_motion", "plate": 5, "bearing_deg": 0, "speed_cm_yr": 3, "enabled": False},
        {"mode": "delta", "lat": 0, "lon": 0, "delta_m": 100},
    ]
    assert pm.from_edits(rows) == {2: {"bearing_deg": 90.0, "speed_cm_yr": 8.0}}
    assert pm.validate(rows[0])["bearing_deg"] == 10.0
    for bad in ({"plate": 2, "bearing_deg": 0, "speed_cm_yr": 0.1},
                {"plate": 99, "bearing_deg": 0, "speed_cm_yr": 5},
                {"plate": 1, "bearing_deg": "north", "speed_cm_yr": 5}):
        with pytest.raises(ValueError):
            pm.validate({"mode": "plate_motion", **bad})


def test_a_motion_record_moves_no_ground_in_the_sculpt_pass():
    from world.override import apply_elevation_nudges
    grid = Grid(48, 24, 6371.0)
    ground = np.linspace(-3000, 3000, 48 * 24).reshape(24, 48)
    out = apply_elevation_nudges(grid, ground, [
        {"mode": "plate_motion", "plate": 1, "bearing_deg": 45, "speed_cm_yr": 5,
         "lat": 10, "lon": 10}])
    np.testing.assert_array_equal(out, ground)


def test_the_sculpt_preview_accepts_a_motion_and_refuses_a_broken_one():
    from world.sculpt_preview import _validated_operations
    good = {"mode": "plate_motion", "plate": 1, "bearing_deg": 45, "speed_cm_yr": 5}
    assert _validated_operations([good])[0]["plate"] == 1
    with pytest.raises(ValueError, match="speed"):
        _validated_operations([{**good, "speed_cm_yr": 500}])


def test_drawn_mountains_mark_the_edge_points_they_stand_on():
    land = np.zeros((10, 20), dtype=bool)
    land[2:8, 4:16] = True
    index = np.zeros((10, 20), dtype=np.int16)
    index[4:6, 9:11] = 2
    mountains = pm.drawn_mountains(index, ["forest", "grassland", "mountains"], None, land)
    assert mountains.sum() == 4
    relief = np.where(land, np.arange(200).reshape(10, 20), 0.0)
    assert pm.drawn_mountains(None, [], relief, land).sum() >= 7
    edges = [{"points": [[0.0, 0.0, 90.0], [80.0, 170.0, 90.0]]}]
    canvas = np.zeros((10, 20), dtype=bool)
    canvas[4:6, 9:11] = True
    pm.mark_edge_mountains(edges, canvas)
    assert [point[3] for point in edges[0]["points"]] == [1, 0]


def test_saved_world_without_plate_ids_has_an_empty_motion_reading(tmp_path):
    from studio_routes.plate_motion_reads import get_plate_motions

    np.savez(tmp_path / 'world_data.npz', elevation=np.zeros((2, 4)))
    response = get_plate_motions('older-world', str(tmp_path), {}, {})
    assert response.status == 200
    assert response.body['plates'] == []
