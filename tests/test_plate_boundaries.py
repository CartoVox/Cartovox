"""Plate sutures wander; they are not ruled across the sphere.

A tester on a deep-time world: "the island chains on the plate boundaries seem
quite 'out there' ... I think you can attribute it to the straightness of the
boundaries though". They were right about the cause. A nearest-seed test on a
sphere draws great-circle arcs — every suture a straight line, every triple
junction a sharp corner — and the finished-world tectonics has always warped
its query point to avoid exactly that, while the deep-time model did not.

Promotion made it worse: a history grid a fifth of the finished world's width
was magnified by nearest neighbour, so each straight boundary also arrived as a
staircase five or six cells to a step, and an island arc built along one came
out as a row of evenly spaced dots.
"""
from __future__ import annotations

import dataclasses

import numpy as np

from world.geologic_history import (
    CycleConfig, GeologicCycle, plate_domain, warp_field)
from world.sphere import Grid, Noise3D


def _boundary_cells(plate_id):
    neighbours = [np.roll(plate_id, shift, axis) for shift in (1, -1)
                  for axis in (0, 1)]
    return sum(plate_id != other for other in neighbours) > 0


def _config(**overrides):
    return dataclasses.replace(
        CycleConfig(), seed=4242, width=192, height=96, duration_myr=10.0,
        step_myr=5.0, snapshot_interval_myr=10.0, n_plates=9, n_terranes=6,
        **overrides)


def _wander_km(plate_id, seeds, grid):
    """How far each suture strays from the great circle it would otherwise be.

    Two seeds are separated by the plane of points equidistant from both, and
    a plain nearest-seed test puts their whole boundary on it. So the distance
    from that plane, in kilometres, is exactly the quantity a reader sees as
    straightness. Reported per pair of plates and taken as the median, because
    a pair whose seeds sit nearly antipodal has a meaningless plane and the
    same meaningless number either way.
    """
    out = []
    for first in range(len(seeds)):
        for second in range(first + 1, len(seeds)):
            touching = (plate_id == first) & np.logical_or.reduce([
                np.roll(plate_id, shift, axis) == second
                for shift in (1, -1) for axis in (0, 1)])
            if int(touching.sum()) < 12:
                continue
            normal = seeds[first] - seeds[second]
            normal = normal / np.linalg.norm(normal)
            offset = np.abs(np.einsum("ijk,k->ij", grid.xyz, normal))[touching]
            out.append(float(np.percentile(
                np.arcsin(np.clip(offset, 0.0, 1.0)) * grid.radius_km, 90)))
    return float(np.median(out)) if out else 0.0


def test_a_suture_wanders_off_the_great_circle_it_would_otherwise_be():
    grid = Grid(192, 96, 6100.0)
    noise = Noise3D(4242 + 7001)
    seeds = np.array([[1.0, 0.1, 0.0], [-0.2, 1.0, 0.3], [0.1, -0.4, 1.0],
                      [-1.0, -0.3, 0.2], [0.4, 0.2, -1.0]])
    seeds /= np.linalg.norm(seeds, axis=1, keepdims=True)

    straight = np.argmax(
        np.einsum("ijk,pk->ijp", grid.xyz, seeds), axis=-1).astype(np.int16)
    wandering = plate_domain(noise, grid.xyz, seeds)

    cell_km = np.pi * grid.radius_km / grid.h
    ruled = _wander_km(straight, seeds, grid)
    ragged = _wander_km(wandering, seeds, grid)
    assert ruled < cell_km, ruled
    assert ragged > 2.5 * ruled, (ruled, ragged)
    assert _boundary_cells(wandering).sum() > _boundary_cells(straight).sum()
    # Same planet, not a different one: the plates are where they were, and
    # every cell still belongs to exactly one of them.
    assert float(np.mean(straight == wandering)) > 0.75
    assert set(np.unique(wandering)) <= set(range(len(seeds)))


def test_the_warp_keeps_every_point_on_the_sphere_and_is_reproducible():
    grid = Grid(96, 48, 6100.0)
    query = warp_field(Noise3D(11), grid.xyz)
    assert np.allclose(np.linalg.norm(query, axis=-1), 1.0)
    again = warp_field(Noise3D(11), grid.xyz)
    assert np.array_equal(query, again)
    # Strength zero is the plain nearest-seed test, so the warp can be turned
    # off without a second code path.
    assert np.allclose(warp_field(Noise3D(11), grid.xyz, 0.0), grid.xyz)


def test_a_deep_time_history_carries_the_wander_into_its_plates():
    history = GeologicCycle(_config()).run()
    plate_id = history.snapshots[-1].state.plate_id
    seeds = history.snapshots[-1].plate_seed_xyz
    grid = Grid(plate_id.shape[1], plate_id.shape[0], 6100.0)
    straight = np.argmax(
        np.einsum("ijk,pk->ijp", grid.xyz, seeds), axis=-1).astype(np.int16)
    assert int(_boundary_cells(plate_id).sum()) > int(
        _boundary_cells(straight).sum())


def test_promotion_redraws_the_history_grid_instead_of_magnifying_it():
    """A boundary promoted six times over must not arrive in six-cell steps."""
    from world.tectonics import FOUNDATION_GRAIN_CELLS, Tectonics

    history = GeologicCycle(_config()).run()
    from world.geologic_history import GeologicFoundation
    snapshot = history.snapshots[-1]
    foundation = GeologicFoundation(
        manifest={"selected_age_myr": snapshot.age_myr, "seed": 4242},
        plate_id=snapshot.state.plate_id,
        crust_kind=snapshot.state.crust_kind,
        terrane_id=snapshot.state.terrane_id,
        crust_age_myr=snapshot.state.crust_age_myr,
        crust_thickness_km=snapshot.state.crust_thickness_km,
        rift_progress=snapshot.state.rift_progress,
        elevation_m=snapshot.state.elevation_m,
        temperature_c=snapshot.state.temperature_c,
        precipitation_mm=snapshot.state.precipitation_mm,
        plate_seed_xyz=snapshot.plate_seed_xyz,
        plate_euler_xyz=snapshot.plate_euler_xyz,
        plate_speed_deg_myr=snapshot.plate_speed_deg_myr,
        plate_group_id=snapshot.plate_group_id)

    from dataclasses import replace as replace_config
    from world.config import CONFIG
    scale = 6
    grid = Grid(foundation.shape[1] * scale, foundation.shape[0] * scale, 6100.0)
    cfg = replace_config(CONFIG, width=grid.w, height=grid.h)
    model = Tectonics(grid, cfg, np.random.default_rng(3))
    model.foundation = foundation
    plain = foundation.resample(grid.h, grid.w)
    grained = model._foundation_grain(foundation, dict(plain))

    # A magnified boundary runs in straight rows `scale` cells long; a redrawn
    # one turns inside them. Counting boundary cells is the same measurement
    # as above, at the resolution the staircase lives at.
    assert int(_boundary_cells(grained["plate_id"]).sum()) > int(
        _boundary_cells(plain["plate_id"]).sum())
    # Nothing moved at the scale the history actually resolved: the lookup
    # wanders under one history cell, so the mosaic is the same mosaic.
    assert float(np.mean(grained["plate_id"] == plain["plate_id"])) > 0.85
    assert FOUNDATION_GRAIN_CELLS < 1.0
    # Crust and plates are read through one displacement, so a continent
    # cannot end up straddling the boundary it was promoted across.
    assert grained["crust_kind"].shape == grained["plate_id"].shape
    assert float(np.mean(grained["crust_kind"] == plain["crust_kind"])) > 0.85
