"""A local rebuild's edited basins cut out of the world grid (world/local_crop.py)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from world.hydrography import LakeNode
from world.local_crop import EDGE_CELLS, HALO_CELLS, Crop
from world.sphere import Grid, jump_flood_distance
from world.terrain_protection import TerrainProtection


def _grid():
    return Grid(120, 60, 6371.0)


def test_a_crop_holds_the_footprint_and_its_margin():
    grid = _grid()
    mask = np.zeros((60, 120), dtype=bool)
    mask[30:34, 50:56] = True
    crop = Crop.around(grid, mask, halo=4)
    assert (crop.row0, crop.row1) == (26, 38)
    assert crop.cols[0] == 46 and crop.grid.w == 14 and crop.grid.w % 2 == 0
    assert crop.cut(mask).sum() == mask.sum()


def test_a_crop_across_the_seam_wraps():
    grid = _grid()
    mask = np.zeros((60, 120), dtype=bool)
    mask[20:22, :3] = True
    mask[20:22, -2:] = True
    crop = Crop.around(grid, mask, halo=2)
    assert crop.cut(mask).sum() == mask.sum()
    assert crop.grid.w < 120
    assert set(crop.cols.tolist()) >= {118, 119, 0, 1, 2}


def test_a_crop_past_a_quarter_of_the_world_is_not_cut():
    grid = _grid()
    mask = np.zeros((60, 120), dtype=bool)
    mask[5:55, 10:110] = True
    assert Crop.around(grid, mask) is None
    assert Crop.around(grid, np.zeros((60, 120), dtype=bool)) is None


def test_a_wider_crop_reaches_as_far_on_the_ground_east_and_west():
    grid = _grid()
    mask = np.zeros((60, 120), dtype=bool)
    # Rows 52-54 lie at 67-73 S, where a column is a third of a row's width.
    mask[52:55, 50:56] = True
    crop = Crop.around(grid, mask, halo=6)
    wider = crop.wider()
    halo = int((wider.grid.w - 6) / 2)
    assert (wider.row0, wider.row1) == (crop.row0, crop.row1)
    assert halo * np.cos(grid.lat[54]) >= 6 > (halo - 2) * np.cos(grid.lat[54])
    assert set(crop.flat.tolist()) < set(wider.flat.tolist())
    # At low latitudes a column is as wide as a row: the halo is doubled.
    mask = np.zeros((60, 120), dtype=bool)
    mask[30:32, 50:56] = True
    wider = Crop.around(grid, mask, halo=4).wider()
    assert (wider.row0, wider.row1) == (22, 40) and wider.grid.w >= 6 + 16
    # A crop too large to be worth cutting is none.
    mask[20:42, 30:70] = True
    assert Crop.around(grid, mask, halo=4) is not None
    assert Crop.around(grid, mask, halo=4).wider() is None


def test_the_crop_grid_is_the_world_on_those_cells():
    grid = _grid()
    mask = np.zeros((60, 120), dtype=bool)
    mask[40:44, 70:75] = True
    crop = Crop.around(grid, mask, halo=HALO_CELLS)
    for name in ("lat2d", "lon2d", "dlon_km", "cell_area_km2"):
        assert np.array_equal(getattr(crop.grid, name), crop.cut(getattr(grid, name)))
    assert np.array_equal(crop.grid.xyz, crop.cut(grid.xyz))
    assert crop.grid.dlat_km == grid.dlat_km and type(crop.grid) is Grid


def test_the_nearest_sea_on_a_crop_is_as_far_as_on_the_world():
    """The distance used to take a crop's columns for a whole circle."""
    grid = _grid()
    sea = np.zeros((60, 120), dtype=bool)
    sea[[24, 31, 38], [52, 60, 55]] = True
    crop = Crop.around(grid, sea, halo=8)
    whole, _ = jump_flood_distance(grid, sea)
    inside, _ = jump_flood_distance(crop.grid, crop.cut(sea))
    np.testing.assert_allclose(inside, crop.cut(whole), rtol=1e-9)


def test_fields_go_to_the_crop_and_come_back():
    grid = _grid()
    mask = np.zeros((60, 120), dtype=bool)
    mask[10:12, 30:33] = True
    crop = Crop.around(grid, mask, halo=3)
    field = np.arange(60 * 120, dtype=float).reshape(60, 120)
    seasons = np.stack([field, field + 1.0])
    assert np.array_equal(crop.cut(seasons)[1], crop.cut(field) + 1.0)
    assert np.array_equal(crop.cut(field.ravel()), crop.cut(field).ravel())
    back = crop.paste(np.zeros((60, 120)), crop.cut(field))
    assert np.array_equal(back[crop.row0:crop.row1][:, crop.cols], crop.cut(field))
    assert back[0, 0] == 0.0
    view = crop.view(SimpleNamespace(temp=field, seasons={"winter": {"t": field}}, name="x"))
    assert np.array_equal(view.temp, crop.cut(field))
    assert np.array_equal(view.seasons["winter"]["t"], crop.cut(field))
    assert view.name == "x"


def test_kept_ground_is_kept_on_the_crop():
    grid = _grid()
    mask = np.zeros((60, 120), dtype=bool)
    mask[10:12, 30:33] = True
    crop = Crop.around(grid, mask, halo=3)
    kept = np.zeros((60, 120), dtype=bool)
    kept[11, 31] = kept[50, 100] = True
    held = TerrainProtection(kept, np.array([5.0, 9.0]))
    cut = crop.protection(held)
    assert cut.mask.sum() == 1 and cut.values.tolist() == [5.0]


def _lake(crop, cells, pit):
    cells = np.asarray(cells, dtype=np.int64)
    flat = int(pit[0]) * crop.grid.w + int(pit[1])
    return LakeNode(id=flat, basin_id=0, cells=cells, regime="open", hydrologically_open=True,
                    level_m=10.0, area_km2=1.0, volume_km3=0.0, maximum_depth_m=1.0, pit=flat,
                    spill_cell=-1, outlet_cell=-1, inflow_m3yr=0.0, precipitation_m3yr=0.0,
                    evaporation_m3yr=0.0, seepage_m3yr=0.0, outflow_m3yr=1.0,
                    seasonal_outflow_m3yr=(), storage_change_m3yr=0.0, residence_time_years=0.0)


def test_settled_lakes_come_back_on_the_world_cells():
    grid = _grid()
    mask = np.zeros((60, 120), dtype=bool)
    mask[30:34, 50:56] = True
    crop = Crop.around(grid, mask, halo=8)
    inner = _lake(crop, [[10, 10], [10, 11]], (10, 10))
    spill = inner.id + 2
    water = SimpleNamespace(lake_nodes=[inner], lake_routing={"transfers": [
        {"source_lake": inner.id, "receiving_lake": -1, "cells": [inner.id, inner.id + 1, spill],
         "crest_end": 1, "rate_m3yr": 1.0}]})
    settled = crop.settled(water, mask)
    node = settled.lake_nodes[0]
    assert node.cells.tolist() == [[crop.row0 + 10, int(crop.cols[10])],
                                   [crop.row0 + 10, int(crop.cols[11])]]
    assert node.id == node.pit == (crop.row0 + 10) * 120 + int(crop.cols[10])
    transfer = settled.lake_routing["transfers"][0]
    assert transfer["source_lake"] == node.id and transfer["receiving_lake"] == -1
    assert transfer["cells"][-1] == (crop.row0 + 10) * 120 + int(crop.cols[12])


def test_a_lake_the_edit_reaches_at_the_crop_edge_settles_the_world():
    grid = _grid()
    mask = np.zeros((60, 120), dtype=bool)
    mask[30:34, 50:56] = True
    crop = Crop.around(grid, mask, halo=8)
    edge = _lake(crop, [[EDGE_CELLS - 1, 5]], (EDGE_CELLS - 1, 5))
    water = SimpleNamespace(lake_nodes=[edge], lake_routing={"transfers": []})
    # A lake of the margin at the edge is left out ...
    assert crop.settled(water, mask).lake_nodes == []
    # ... one the edit reaches there cannot be read on the crop.
    reached = np.zeros((60, 120), dtype=bool)
    reached[crop.row0 + EDGE_CELLS - 1, int(crop.cols[5])] = True
    assert crop.settled(water, reached) is None


def test_erosion_replays_both_halves_when_the_crop_exposes_an_enclosed_basin(monkeypatch):
    from dataclasses import replace

    import pytest

    from world.config import CONFIG
    from world.local_rebuild import wear
    from world.surface_water_boundary import OceanBoundaryError, surface_heads

    grid = _grid()
    footprint = np.zeros((grid.h, grid.w), dtype=bool)
    footprint[30:34, 50:56] = True
    crop = Crop.around(grid, footprint, halo=4)
    height = np.full(footprint.shape, 50.0)
    land = np.ones_like(footprint)
    row = 31
    west, east = crop.cols[[0, -1]]
    height[row, west] = -200.0
    land[row, west] = False
    height[row, east] = -20.0  # enclosed on the world but exposed across the crop seam
    surface_heads(grid, height, land)
    with pytest.raises(OceanBoundaryError, match="Below-sea coastal land"):
        surface_heads(crop.grid, crop.cut(height), crop.cut(land))

    delta = np.zeros_like(height)
    delta[31, 52] = 30.0
    cfg = replace(CONFIG, erosion_passes=1)
    expected, full_record, _ = wear(grid, cfg, height, delta, height, land, footprint)
    actual, crop_record, _ = wear(grid, cfg, height, delta, height, land, footprint, crop=crop)
    assert np.array_equal(actual, expected)
    assert crop_record == full_record
    assert actual[~footprint].tobytes() == height[~footprint].tobytes()

    # A genuine ocean neighbour on the other side of the crop still
    # violates the same boundary, now on the world's coordinates.
    real_sea = (east + 1) % grid.w
    height[row, real_sea] = -200.0
    land[row, real_sea] = False
    with pytest.raises(OceanBoundaryError, match="Below-sea coastal land") as exposed:
        wear(grid, cfg, height, delta, height, land, footprint, crop=crop)
    assert exposed.value.cells == (row * grid.w + east,)

    from world.generation_performance import worker_limit
    from world.hydrology import Hydrology

    grids = []

    def unrelated_failure(self, **kwargs):
        grids.append(self.g)
        raise RuntimeError("an unrelated erosion failure")

    monkeypatch.setattr(Hydrology, "run", unrelated_failure)
    with worker_limit(1), pytest.raises(RuntimeError, match="unrelated erosion failure"):
        wear(grid, cfg, height, delta, height, land, footprint, crop=crop)
    assert grids == [crop.grid, crop.grid]


def test_final_outlet_trial_keeps_whole_distributaries_across_the_date_line():
    grid = _grid()
    crop = Crop(grid, 15, 45, np.r_[100:120, 0:20])
    apex = 30 * grid.w + 119
    mouth = 30 * grid.w
    fan = dict(apex=apex, mouth=mouth, cells=[mouth, mouth + 1],
               approach=[apex - 2, apex - 1], form="river")
    assert crop.deltas([dict(apex=10, mouth=11, cells=[11]), fan]) == [
        dict(apex=619, mouth=620, cells=[620, 621], approach=[617, 618], form="river")]
    assert crop.deltas([dict(fan, approach=[apex - 19])]) is None
    assert crop.deltas([dict(fan, cells=[mouth, mouth + 20])]) is None


def _island_rivers(grid, crop=None):
    """The rivers of an island and of a far coast, on the world or a crop."""
    from dataclasses import replace

    from world.config import CONFIG
    from world.hydrology import Hydrology

    yy, xx = np.mgrid[:60, :120]
    z = 1500.0 - 130.0 * np.hypot(yy - 30.3, xx - 50.4) + 40.0 * np.sin(xx * 1.7) * np.cos(yy * 1.3)
    z = np.where((xx > 90) & (yy > 8) & (yy < 52), 200.0 + 30.0 * (xx - 90), z)
    z = np.where(z > 0, z, -500.0)
    # A hollow on the island's flank, for a lake on a river's way.
    z[32, 52:54] = 900.0
    rain = np.full(z.shape, 1800.0)
    warm = np.broadcast_to(20.0 - 0.1 * yy, z.shape).copy()
    cut = (lambda values: values) if crop is None else crop.cut
    water = Hydrology(grid if crop is None else crop.grid, replace(CONFIG, width=120, height=60),
                      cut(z), cut(z > 0), cut(rain), cut(warm))
    water.draw_courses = False
    return water.settle_water(), z > 0


def test_rivers_routed_on_the_crop_carry_what_the_world_s_carry():
    from world.delta_building import river_load

    grid = _grid()
    island = np.zeros((60, 120), dtype=bool)
    island[17:45, 37:65] = True
    crop = Crop.around(grid, island, halo=5)
    world, land = _island_rivers(grid)
    region = island & land
    routed = crop.routed(_island_rivers(grid, crop)[0], region)

    def loads(water):
        found = {}
        for river in water.rivers:
            if region.reshape(-1)[river["path"][0]]:
                last = int(river["path"][-2])
                found[last] = (river["path"].tolist(), river["drainage_km2"],
                               river_load(water, river, last))
        return found

    expected = loads(world)
    assert len(expected) >= 3
    assert any(row[2]["lake_trapped_share"] > 0 for row in expected.values())
    actual = loads(routed)
    assert actual.keys() == expected.keys()
    for last, (path, drainage, load) in expected.items():
        assert actual[last][0] == path
        assert np.isclose(actual[last][1], drainage)
        assert all(np.isclose(actual[last][2][key], load[key]) for key in load)
    for name in ("is_river", "channel_downstream", "water"):
        assert np.array_equal(np.asarray(getattr(routed, name)).reshape(60, 120)[region],
                              np.asarray(getattr(world, name)).reshape(60, 120)[region]), name


def test_water_from_over_the_crop_edge_routes_the_world():
    grid = _grid()
    # The crop cuts the island: its rivers run on past the crop's edge, and
    # water of the part left out runs in over it.
    part = np.zeros((60, 120), dtype=bool)
    part[26:35, 57:61] = True
    crop = Crop.around(grid, part, halo=4)
    water, land = _island_rivers(grid, crop)
    fed = np.zeros(60 * 120, dtype=bool)
    fed[crop.flat] = crop._from_the_edge(water)
    inner = fed & ~crop.edge
    assert inner.any()
    assert crop.routed(water, inner.reshape(60, 120)) is None
    assert crop.routed(water, land) is None
