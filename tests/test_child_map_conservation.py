"""The finished child map keeps its promise to the parent
(world/regional_coasts.py ``settle``,
world/regional_refinement_geometry.py ``conserve_within``).

The sub-grid relief is "conditioned on the coarse landscape and
mean-preserving": every parent cell's mean height comes back exactly from
its fine cells in the map as drawn, after the coast forms, the deposits and
the coast guard. Before v11 the guard ran after the means were put back and
moved them by up to 258 m on a Lush Tropical World coast. Pinned here, on
test_regional_coasts.py's dome and test_regional_deposits.py's tropic coast:
the means are exact, the guard holds (interior land is land, open sea is
sea), no sea is cut off from the open sea (the generated coast's closed
pools are lifted to land, the parent's own sea joined again), every parent
sea cell is under half land, and a child map with no coast in it is the
same bytes as before.
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from tests.test_regional_coasts import FJORD_BOUNDS, RIA_BOUNDS, _fields, _world
from tests.test_regional_deposits import _deposit_fields
from world import downscale as ds
from world import regional_coasts
from world import regional_refinement as rr
from world.regional_refinement_geometry import _neighbourhood, conserve, conserve_within
from world.regional_refinement_simulation import keep_runoff

#: The dome's interior, more than a margin from any coast.
INLAND_BOUNDS = (-4.0, 4.0, -8.0, 8.0)


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    root = tmp_path_factory.mktemp("conservation")
    fields = _fields()
    tropic, _lagoon = _deposit_fields()
    plain = {name: value for name, value in fields.items()
             if name not in regional_coasts.COAST_FIELDS}
    return {"coast": (_world(root, "coast", fields), fields),
            "tropic": (_world(root, "tropic", tropic), tropic),
            "plain": (_world(root, "plain", plain), plain)}


def _coarse(result, fields, name, dtype=float):
    window = result["window"]
    return np.asarray(fields[name], dtype=dtype)[np.ix_(window["rows"], window["cols"])]


@pytest.mark.parametrize("world, bounds, factor", [
    ("coast", FJORD_BOUNDS, 8), ("coast", RIA_BOUNDS, 8), ("plain", RIA_BOUNDS, 16),
    ("tropic", (-6.0, 6.0, 22.0, 34.0), 8), ("tropic", (-8.0, 4.0, 24.0, 36.0), 16),
    ("tropic", (-3.0, 3.0, 26.0, 32.0), 16), ("tropic", (14.0, 22.0, -10.0, 4.0), 8)])
def test_the_finished_child_map_keeps_its_parent(worlds, world, bounds, factor):
    # Before v11 these windows' worst parent cells were off by 20-134 m, held
    # 9-21 closed pools and up to one parent sea cell more than half land.
    folder, fields = worlds[world]
    result = rr.run(str(folder), bounds, factor)
    f = result["factor"]
    z, land = result["elevation"], result["land"]
    coarse_z = _coarse(result, fields, "elevation")
    coarse_land = _coarse(result, fields, "land", bool)
    # Every parent cell's mean, the margin's too.
    assert np.abs(ds._block_mean(z, f) - coarse_z).max() < 1e-6
    assert result["measurements"]["conservation"]["elevation_max_error_m"] < 1e-6
    # The guard: interior land stays land, open sea stays sea, but for what
    # the coast forms drowned and the sea built.
    keep_land = ds._expand(_neighbourhood(coarse_land, np.min), f).astype(bool)
    keep_sea = ds._expand(~_neighbourhood(coarse_land, np.max), f).astype(bool)
    kind = result["coast_kind"] if result["coast_kind"] is not None else np.zeros(z.shape, np.int8)
    assert land[keep_land & ~regional_coasts.drawn_water(kind)].all()
    assert not land[keep_sea & ~regional_coasts.drawn_land(kind)].any()
    # No sea cut off from the open sea or the map's edge, side to side; a
    # fjord or drowned valley, and the sea the coast forms hold beside it
    # (within a parent cell), may join it at a corner, as they were drawn.
    wet = ~land
    edge = np.zeros(wet.shape, bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    rows, cols = coarse_land.shape
    formed = np.isin(kind, (1, 2, 3)).reshape(rows, f, cols, f).any(axis=(1, 3))
    beside = ds._expand(_neighbourhood(formed, np.max), f).astype(bool)
    for connectivity in (4, 8):
        _count, labels = cv2.connectedComponents(wet.astype(np.uint8), connectivity=connectivity)
        cut_off = wet & ~np.isin(labels, np.unique(labels[(keep_sea | edge) & wet]))
        if connectivity == 4:
            assert np.isin(labels[cut_off], labels[cut_off & beside]).all()
        else:
            assert not cut_off.any()
    # A parent sea cell is sea at its scale.
    share = land.reshape(coarse_land.shape[0], f, coarse_land.shape[1], f).mean(axis=(1, 3))
    assert (share[~coarse_land] < 0.5).all()
    assert result["measurements"]["coast"]["parent_cells_agreeing_share"] >= 0.97


def test_a_child_map_with_no_coast_is_the_same_bytes(worlds, monkeypatch):
    folder, _fields_ = worlds["coast"]
    settled = rr.run(str(folder), INLAND_BOUNDS, 8)
    assert settled["coast_settled"]["rounds"] == 0

    def before(z, target, factor, *, keep_land, keep_sea, held, sea_level, shaped, coarse_land,
               floor=None, links=None):
        # v10: the means put back, then the guard.
        return regional_coasts.guard(
            conserve(z, target, factor, fixed=None if shaped is None else shaped.hold),
            keep_land=keep_land, keep_sea=keep_sea, held=held, sea_level=sea_level,
            shaped=shaped), {}

    monkeypatch.setattr(regional_coasts, "settle", before)
    old = rr.run(str(folder), INLAND_BOUNDS, 8)
    for name in ("elevation", "land", "is_river", "drainage_km2", "biome_id", "temperature_c"):
        assert np.array_equal(settled[name], old[name]), name


def test_the_guard_is_its_bounds():
    rng = np.random.default_rng(3)
    shape = (16, 16)
    keep_land = np.zeros(shape, bool)
    keep_land[:, :5] = True
    keep_sea = np.zeros(shape, bool)
    keep_sea[:, 11:] = True
    held = np.zeros(shape, bool)
    held[2:4, 1:3] = True
    values = rng.normal(0.0, 30.0, shape)
    low, high = regional_coasts.bounds(keep_land=keep_land, keep_sea=keep_sea, held=held,
                                       sea_level=0.0)
    guarded = regional_coasts.guard(values, keep_land=keep_land, keep_sea=keep_sea, held=held,
                                    sea_level=0.0)
    assert np.array_equal(guarded, np.minimum(np.maximum(values, low), high))
    assert (guarded[keep_land & ~held] >= 1.0).all() and (guarded[keep_sea] <= -1.0).all()


def test_conserve_within_is_exact_inside_its_bounds():
    rng = np.random.default_rng(7)
    factor = 8
    coarse = rng.normal(0.0, 40.0, (6, 7))
    fine = ds._bilinear(coarse, factor) + rng.normal(0.0, 60.0, (48, 56))
    # A sea half (at most a metre under) and a land half (at least one up),
    # each a parent cell whose mean fits them.
    low = np.full(fine.shape, -np.inf)
    high = np.full(fine.shape, np.inf)
    coarse[:, :3] = -np.abs(coarse[:, :3]) - 5.0
    coarse[:, 4:] = np.abs(coarse[:, 4:]) + 5.0
    high[:, :3 * factor] = -1.0
    low[:, 4 * factor:] = 1.0
    fixed = np.zeros(fine.shape, bool)
    fixed[8:16, 24:28] = True
    out = conserve_within(fine, coarse, factor, low, high, fixed=fixed)
    assert np.abs(ds._block_mean(out, factor) - coarse).max() < 1e-9
    assert (out >= low - 1e-9).all() and (out <= high + 1e-9).all()
    assert np.array_equal(out[fixed], fine[fixed])
    # Where no bound binds it is conserve, bit for bit.
    loose = np.full(fine.shape, np.inf)
    assert np.array_equal(conserve_within(fine, coarse, factor, -loose, loose),
                          conserve(fine, coarse, factor))


@pytest.mark.parametrize("bounds", [(6.0, -6.0, 22.0, 34.0), (22.0, 14.0, -10.0, 4.0)])
def test_the_hd_region_settles_its_coast_the_same_way(bounds):
    # Before HD schema 5 these left 16 and 23 closed pools of sea, and 7 and 1
    # coarse sea cells at least half land.
    from tests.test_regional_deposits import _hd
    fields, _lagoon = _deposit_fields()
    result = _hd(fields, bounds, 8)
    factor = result["scale"]
    north, _south, west, _east = bounds
    h, w = np.shape(fields["elevation"])
    row0 = int(np.floor((90.0 - north) / (180.0 / h)))
    col0 = int(np.floor((west + 180.0) / (360.0 / w)))
    land = result["land"]
    rows, cols = (n // factor for n in land.shape)
    coarse_land = np.asarray(fields["land"])[row0:row0 + rows, col0:col0 + cols]
    assert result["conservation"]["max_block_mean_error_m"] < 1e-6
    keep_sea = ds._expand(~_neighbourhood(coarse_land, np.max), factor).astype(bool)
    wet = ~land
    edge = np.zeros(wet.shape, bool)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    _count, labels = cv2.connectedComponents(wet.astype(np.uint8), connectivity=4)
    assert np.isin(labels[wet], np.unique(labels[(keep_sea | edge) & wet])).all()
    share = land.reshape(rows, factor, cols, factor).mean(axis=(1, 3))
    assert (share[~coarse_land] < 0.5).all()


def test_a_child_map_keeps_its_parents_runoff_over_its_land_within_the_rain():
    """A parent cell's runoff is a depth over its land, never more than the
    rain (the region audit's finding 1, as continent tiles keep it)."""
    factor = 4
    coarse = np.array([[500.0, 800.0], [0.0, 300.0]])
    coarse_land = np.array([[True, True], [False, True]])
    rng = np.random.default_rng(3)
    start = rng.uniform(50.0, 400.0, (8, 8))
    rain = np.full((8, 8), 600.0)
    land = np.ones((8, 8), dtype=bool)
    land[:4, :2] = False          # half the first parent cell is fine sea
    land[4:, :4] = False          # the parent sea cell is fine sea...
    land[7, 0] = True             # ...but for one cell of land
    kept = keep_runoff(start, coarse, land, coarse_land, rain, factor)
    assert np.all(kept[land] <= rain[land] + 1e-9) and np.all(kept[land] >= 0.0)
    # The first parent cell's runoff is the mean of its fine land, not of
    # all its cells (its sea would have doubled its land's).
    first = kept[:4, :4][land[:4, :4]]
    assert abs(first.mean() - 500.0) < 1e-6
    # 800 mm cannot fall as runoff from 600 mm of rain: it keeps all it can.
    assert np.allclose(kept[:4, 4:], 600.0)
    assert abs(kept[4:, 4:].mean() - 300.0) < 1e-6
    # Land under a parent sea cell keeps its own share of the rain.
    assert kept[7, 0] == start[7, 0]
