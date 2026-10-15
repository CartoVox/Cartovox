"""Shapes laid out around a point keep their outline near the poles.

An interior basin and a shaped Sculptor brush are ellipses with a bearing.
They used to be laid out in longitude differences scaled by the cosine of
latitude, which is right only close to the point and away from the poles:
further out the ellipse bent along its parallel. At 75 degrees a long basin
overlapped barely half of the ellipse it was meant to be and came out about
two-thirds as elongated; one that reached the pole lost the cells beyond it.

Each test builds the same shape at the equator and near a pole and measures
both on the ground -- area, elongation (from the second moments of the
footprint in an azimuthal equidistant frame centred on the shape) and the
bearing of its long axis -- and asks that they match. The measurement is
written here from first principles, not borrowed from the code under test.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from world.override import apply_elevation_nudges
from world.sphere import Grid, Noise3D, ground_offsets_km
from world.tectonics import Tectonics


def _unit(lat, lon):
    return np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                     np.sin(lat)])


def _ground_shape(grid, mask, lat, lon):
    """Area (km2), elongation and long-axis bearing (deg, 0..180) of a mask,
    measured on the ground around (lat, lon) in radians."""
    centre = _unit(lat, lon)
    east_axis = np.array([-np.sin(lon), np.cos(lon), 0.0])
    north_axis = np.cross(centre, east_axis)
    xyz = grid.xyz[mask]
    x, y = xyz @ east_axis, xyz @ north_axis
    angle = np.arccos(np.clip(xyz @ centre, -1.0, 1.0))
    s = np.hypot(x, y)
    k = np.where(s > 0, angle / np.where(s > 0, s, 1.0), 0.0) * grid.radius_km
    east, north = x * k, y * k
    weight = grid.cell_area_km2[mask]
    area = float(weight.sum())
    east = east - (weight * east).sum() / area
    north = north - (weight * north).sum() / area
    cov = np.cov(np.stack([east, north]), aweights=weight, bias=True)
    values, vectors = np.linalg.eigh(cov)
    major = vectors[:, 1]
    bearing = float(np.degrees(np.arctan2(major[0], major[1])) % 180.0)
    return area, float(np.sqrt(values[1] / values[0])), bearing


def _bearing_gap(a, b):
    gap = abs(a - b) % 180.0
    return min(gap, 180.0 - gap)


def _row_at(grid, lat_deg):
    return int(np.argmin(np.abs(grid.lat_deg - lat_deg)))


def test_ground_offsets_are_true_distances_and_directions():
    grid = Grid(360, 180, 6371.0)
    lat, lon = np.radians(77.0), np.radians(-140.0)
    east, north = ground_offsets_km(grid, lat, lon)
    centre = _unit(lat, lon)
    true = np.arccos(np.clip(grid.xyz @ centre, -1.0, 1.0)) * grid.radius_km
    assert np.abs(np.hypot(east, north) - true).max() < 1e-6
    # Due north of a point at 77 degrees is the pole, 13 degrees away.
    pole_row = 0
    pole = (east[pole_row].mean(), north[pole_row].mean())
    assert abs(pole[0]) < 1.0
    assert north[pole_row].min() > 0.0
    # Straight over the pole the far meridian continues northwards (positive
    # north), where longitude differences put it at the far end of the parallel.
    far = int(np.argmin(np.abs(grid.lon_deg - 40.0)))
    row = _row_at(grid, 85.0)
    assert north[row, far] > 1000.0 and abs(east[row, far]) < 60.0


def _basin_footprint(grid, lat_deg, seed=5, aspect=2.6):
    """One interior basin placed at a chosen cell, on its own: no wobble,
    one lobe, no flooding, reach everywhere."""
    row = _row_at(grid, lat_deg)
    column = grid.w // 3
    interior = np.zeros((grid.h, grid.w))
    interior[row, column] = 1.0
    cfg = SimpleNamespace(
        seed=seed, n_interior_basins=1, interior_basin_km=900.0,
        interior_basin_depth_m=800.0, interior_basin_depth_spread=0.0,
        interior_basin_flood_chance=0.0, interior_basin_aspect_min=aspect,
        interior_basin_aspect_max=aspect, interior_basin_lobes=1,
        interior_basin_wobble=0.0)
    host = SimpleNamespace(
        grid=grid, cfg=cfg, noise=Noise3D(seed),
        craton_field=np.full((grid.h, grid.w), 5000.0),
        _basin_rng=lambda: np.random.default_rng(seed * 7919 + 104729),
        _basin_centres=lambda _interior, _count: [
            (float(grid.lat[row]), float(grid.lon[column]))])
    sag = Tectonics._interior_basins(host, interior)
    basin = host.interior_basins[0]
    return (sag > 1e-9, float(grid.lat[row]), float(grid.lon[column]), basin)


@pytest.mark.parametrize("lat_deg", [45.0, 65.0, 75.0, -82.0])
@pytest.mark.parametrize("seed", [5, 11])
def test_an_interior_basin_keeps_its_shape_near_a_pole(lat_deg, seed):
    grid = Grid(720, 360, 6371.0)
    at_equator = _basin_footprint(grid, 0.25, seed=seed)
    near_pole = _basin_footprint(grid, lat_deg, seed=seed)
    area0, elong0, bearing0 = _ground_shape(grid, *at_equator[:3])
    area1, elong1, bearing1 = _ground_shape(grid, *near_pole[:3])
    # The equator footprint is the intended ellipse (no curvature there).
    assert elong0 > 1.4
    assert area1 == pytest.approx(area0, rel=0.04)
    assert elong1 == pytest.approx(elong0, rel=0.04)
    assert _bearing_gap(bearing1, bearing0) < 3.0


@pytest.mark.parametrize("lat_deg", [70.0, -80.0])
def test_a_shaped_brush_keeps_its_shape_near_a_pole(lat_deg):
    grid = Grid(720, 360, 6371.0)
    flat = np.zeros((grid.h, grid.w))
    shapes = []
    for lat in (0.25, lat_deg):
        row = _row_at(grid, lat)
        lon = float(grid.lon_deg[200])
        nudge = {"mode": "delta", "lat": float(grid.lat_deg[row]), "lon": lon,
                 "radius_km": 500.0, "delta_m": 1000.0, "aspect": 3.0,
                 "bearing_deg": 70.0, "strength": 1.0}
        out = apply_elevation_nudges(grid, flat, [nudge])
        mask = out > 1000.0 * np.exp(-0.5 * 2.0 ** 2)
        shapes.append(_ground_shape(grid, mask, float(grid.lat[row]),
                                    np.radians(lon)))
    (area0, elong0, bearing0), (area1, elong1, bearing1) = shapes
    assert elong0 > 2.5
    assert area1 == pytest.approx(area0, rel=0.04)
    assert elong1 == pytest.approx(elong0, rel=0.04)
    assert _bearing_gap(bearing1, bearing0) < 3.0
