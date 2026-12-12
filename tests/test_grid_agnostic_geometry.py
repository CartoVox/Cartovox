"""The civilisation stages' geometry on any grid (docs/design/flat-worlds.md,
section 10): straight distances and a planar router on a flat world's plane,
and on a globe exactly what it was before."""

import hashlib

import numpy as np
import pytest

from world.civilization import Civilization, shore_distance_km
from world.contact import Landmasses
from world.domestication import _great_circle_km
from world.planar_grid import PlanarGrid
from world.settlement import _arc_km
from world.sphere import Grid, Noise3D, jump_flood_distance
from world.transport_routing import NativeRouter, PlanarRouter, path_km, router_for


def _hash(values):
    values = np.ascontiguousarray(values)
    return hashlib.sha256(str(values.dtype).encode() + values.tobytes()).hexdigest()[:16]


def _metres(values):
    return np.round(np.asarray(values, dtype=float) * 1000.0).astype(np.int64)


#: The globe's readings before the plane branches were added, recorded on
#: 5709d71f3 by the same calls (to the metre, so the platform's last bit of
#: a float cannot move them).
GLOBE_BEFORE = {"seed": "1fe600e1f68e2a51", "dist_m": "3d36914df0992638",
                "shore_m": "3772f9efe10c88e1", "exclude": "d28614d982b5d84d",
                "great_circle_m": "82940be387bf2b2f"}

# The historical float32 dot products and arccos on 5709d71f3 yield these
# two exact gap matrices with the Mac arm64 and Linux x86-64 math libraries.
# The 11 landmass labels match; the largest distance difference is 2.4 m.
# The float32 matmul's last bit follows OpenBLAS's kernel for the CPU: on
# the Linux reference laptop (Core Ultra 9 275HX, Haswell/Zen kernels) 5709d71f3 itself gives
# 774f834b636ea0d1 (Sandybridge/Prescott kernels give a3e37dc2e5887917), the
# same at every thread count and on every commit since, so it is a platform
# reading, not a change (G1b, 12 Dec 2026).
GLOBE_GAPS_BEFORE = {"8a39e6c15502bdcc", "d4fc7b9e4ae49dd5", "774f834b636ea0d1"}


def test_the_globe_reads_exactly_as_it_did():
    grid = Grid(48, 24, 6371.0)
    land = Noise3D(3).fbm(grid.xyz, octaves=4, freq=1.8) > 0.05
    dist, seed = jump_flood_distance(grid, ~land)
    work = np.ones(grid.h * grid.w)
    civ = Civilization.__new__(Civilization)
    civ.g = grid
    civ._exclude(work, 10 * grid.w + 7, 1500.0)
    gaps = np.nan_to_num(Landmasses(grid, land).gap_km, posinf=-1)
    assert _hash(_metres(gaps)) in GLOBE_GAPS_BEFORE
    assert {
        "seed": _hash(seed), "dist_m": _hash(_metres(dist)),
        "shore_m": _hash(_metres(shore_distance_km(grid, land, dist, seed))),
        "exclude": _hash(work.astype(bool)),
        "great_circle_m": _hash(_metres(_great_circle_km(grid, 5, 11))),
    } == GLOBE_BEFORE


def test_a_globe_router_is_the_router_it_always_was():
    grid = Grid(36, 18, 6371.0)
    mask = Noise3D(5).fbm(grid.xyz, octaves=3, freq=1.5) > -0.2
    made = router_for(grid, mask)
    plain = NativeRouter(mask, grid.radius_km)
    assert type(made) is NativeRouter
    for name in ("labels", "lat", "cos_lat", "sin_lon", "horizontal", "diagonal"):
        assert np.array_equal(getattr(made, name), getattr(plain, name))
    assert made.vertical == plain.vertical and made.radius == plain.radius
    a = grid.xyz[3, 4]
    b = grid.xyz[12, 30]
    assert _arc_km(grid, a, b) == float(np.arccos(np.clip(np.dot(a, b), -1, 1)) * grid.radius_km)


def test_the_plane_measures_straight_distances():
    grid = PlanarGrid(30, 20, 50.0)
    mask = np.zeros((20, 30), dtype=bool)
    mask[10, 5] = True
    dist, seed = jump_flood_distance(grid, mask)
    assert np.array_equal(dist, grid.distance_to(mask)[0])
    assert dist[10, 25] == pytest.approx(20 * 50.0)
    assert dist[13, 9] == pytest.approx(50.0 * np.hypot(3, 4))
    # The far edge is not near: the sheet does not wrap.
    assert dist[10, 29] == pytest.approx(24 * 50.0)
    torus = PlanarGrid(30, 20, 50.0, edge="wrap")
    assert jump_flood_distance(torus, mask)[0][10, 29] == pytest.approx(6 * 50.0)
    assert _great_circle_km(grid, 10, 5)[13, 9] == pytest.approx(250.0)


def test_shore_distance_on_the_plane_is_to_the_sea_cells_edge():
    grid = PlanarGrid(12, 5, 10.0)
    land = np.zeros((5, 12), dtype=bool)
    land[:, 3:] = True
    dist, seed = jump_flood_distance(grid, ~land)
    shore = shore_distance_km(grid, land, dist, seed)
    assert shore[2, 3] == 0.0                       # touching the sea
    assert shore[2, 6] == pytest.approx(35.0)       # four cells to the sea's centre, less half a cell
    # The east edge is land: a sheet that does not wrap has no sea past it.
    assert shore[2, 11] == pytest.approx(85.0)


def test_exclusion_on_the_plane_is_a_disc():
    grid = PlanarGrid(40, 40, 25.0)
    work = np.ones(40 * 40)
    civ = Civilization.__new__(Civilization)
    civ.g = grid
    civ._exclude(work, 20 * 40 + 20, 260.0)
    zeroed = (work == 0.0).reshape(40, 40)
    assert zeroed[20, 30] and not zeroed[20, 31]    # 250 km in, 275 km out
    assert zeroed[27, 27] and not zeroed[28, 28]    # 247 km in, 283 km out


def test_the_planar_router_takes_straight_steps_and_never_the_seam():
    grid = PlanarGrid(20, 8, 10.0)
    mask = np.ones((8, 20), dtype=bool)
    router = router_for(grid, mask)
    assert isinstance(router, PlanarRouter)
    cost = np.ones((8, 20))
    path = router.solve(cost, (4, 0), (4, 19))
    assert len(path) == 20 and path_km(path, router) == pytest.approx(190.0)
    assert all(abs(b[1] - a[1]) <= 1 for a, b in zip(path, path[1:]))
    diagonal = router.solve(cost, (0, 0), (7, 7))
    assert path_km(diagonal, router) == pytest.approx(7 * 10.0 * np.sqrt(2.0))
    # A torus joins the edges: one step across.
    torus = router_for(PlanarGrid(20, 8, 10.0, edge="wrap"), mask)
    assert torus.solve(cost, (4, 0), (4, 19)) == [(4, 0), (4, 19)]


def test_the_planar_router_keeps_the_edges_apart_for_components_and_quays():
    grid = PlanarGrid(10, 4, 10.0)
    mask = np.zeros((4, 10), dtype=bool)
    mask[:, 0] = True
    mask[:, 9] = True
    router = router_for(grid, mask)
    assert router.labels[0, 0] != router.labels[0, 9]
    assert router.solve(np.ones((4, 10)), (1, 0), (1, 9)) is None
    water = np.zeros((4, 10), dtype=np.int32)
    water[:, 8] = 2
    quays = router.shore_access((1, 0), water, 1000.0)
    assert quays == {}                              # the sea at column 8 is not reached over the seam
    assert set(router.shore_access((1, 9), water, 20.0)) == {2}


def test_the_compiled_and_python_planar_searches_agree():
    from world import route_kernel
    grid = PlanarGrid(40, 30, 12.0)
    rng = np.random.default_rng(4)
    mask = rng.random((30, 40)) > 0.25
    mask[5, 3] = mask[25, 36] = True
    cost = 1.0 + rng.random((30, 40)) * 3.0
    router = router_for(grid, mask)
    compiled = router.solve(cost, (5, 3), (25, 36))
    with route_kernel.python_only():
        python = router_for(grid, mask).solve(cost, (5, 3), (25, 36))
    assert compiled == python


def test_landmass_gaps_on_the_plane():
    grid = PlanarGrid(30, 10, 20.0)
    land = np.zeros((10, 30), dtype=bool)
    land[4:6, 0:3] = True
    land[4:6, 27:30] = True
    masses = Landmasses(grid, land)
    assert masses.count == 2                        # the edges do not join on a sheet
    assert masses.gap_km[0, 1] == pytest.approx(25 * 20.0)
    torus = Landmasses(PlanarGrid(30, 10, 20.0, edge="wrap"), land)
    assert torus.count == 1
