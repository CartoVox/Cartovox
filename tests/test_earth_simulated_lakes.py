"""Real Earth with simulated water drains its basins where real rivers do (RD52)."""
import io
import json

import numpy as np
import pytest

from world import observed_earth as oe
from world.hydrography import priority_flood
from world.real_earth import BUNDLE, _asset
from world.sphere import Grid

SHAPE = (360, 720)


@pytest.fixture(scope="module")
def earth():
    with np.load(io.BytesIO(_asset(BUNDLE)), allow_pickle=False) as data:
        relief = data["elevation"].astype(np.float32)
    ground = relief.reshape(SHAPE[0], 2, SHAPE[1], 2).mean(axis=(1, 3))
    land = ground > 0
    grid = Grid(SHAPE[1], SHAPE[0], 6371.0)
    drained = oe.drain_mapped_rivers(grid, ground, land, 15.0)
    return grid, ground, land, drained


@pytest.fixture(scope="module")
def lakes():
    with oe.open_bundle() as archive:
        return oe._labels(archive["quick_lakes"], SHAPE)


def cell(lat, lon):
    return int((90 - lat) * 2), int((lon + 180) * 2)


@pytest.mark.parametrize("name,lat,lon", [("Congo basin", 0.1, 19.5), ("central Amazon", -2.7, -61.1)])
def test_a_basin_real_rivers_drain_is_no_longer_a_closed_bowl(earth, lakes, name, lat, lon):
    grid, ground, land, drained = earth
    region = np.s_[cell(lat, lon)[0] - 6:cell(lat, lon)[0] + 7, cell(lat, lon)[1] - 6:cell(lat, lon)[1] + 7]
    before, _ = priority_flood(grid, ground.astype(float), land)
    after, _ = priority_flood(grid, drained.astype(float), land)
    # Its surveyed floodplain lakes keep their own small basins.
    dry = (lakes == 0)[region]
    assert (before - ground)[region][dry].max() > 5.0, f"{name} was a closed bowl in the averaged ground"
    assert (after - drained)[region][dry].max() < 1.0, f"{name} still holds standing water"


def test_a_surveyed_lake_keeps_its_basin(earth, lakes):
    grid, _ground, land, drained = earth
    with oe.open_bundle() as archive:
        names = json.loads(str(archive["lake_names"]))
    filled, _ = priority_flood(grid, drained.astype(float), land)
    # Lakes ETOPO reads at their surface; a deep lake's bed below the datum
    # is the import's to keep as land, not this test's.
    for name in ("Victoria", "Chad", "Balkhash", "Winnipeg", "Erie"):
        cells = (lakes == names.index(name)) & land
        assert (filled - drained)[cells].max() > 5.0, f"{name} lost its basin"


def test_only_ground_changes(earth):
    _grid, ground, land, drained = earth
    assert drained.shape == ground.shape and drained.dtype == ground.dtype
    assert np.array_equal(drained[~land], ground[~land])


def test_a_mapped_estuary_reaches_the_sea(earth):
    grid, ground, land, drained = earth
    # The St Lawrence's centreline ends at Quebec, inland of the averaged
    # coast; Ontario must still drain to the sea, not stand behind it.
    before, _ = priority_flood(grid, ground.astype(float), land)
    after, _ = priority_flood(grid, drained.astype(float), land)
    lac_saint_pierre = cell(46.25, -72.75)
    assert before[lac_saint_pierre] - ground[lac_saint_pierre] > 50.0
    assert after[lac_saint_pierre] < 10.0


def test_a_mountain_lake_does_not_dam_its_river(earth, lakes):
    grid, _ground, land, drained = earth
    with oe.open_bundle() as archive:
        names = json.loads(str(archive["lake_names"]))
        levels = json.loads(str(archive["lake_levels"]))
    filled, _ = priority_flood(grid, drained.astype(float), land)
    # Great Slave drains down the Mackenzie at its surveyed level (148 m),
    # not behind a small lake's cell-averaged height on the river.
    index = names.index("Great Slave")
    cells = (lakes == index) & land
    assert np.median(filled[cells]) < float(levels[str(index)]) + 20.0


BOXES = {"interior British Columbia": (49.5, 56.0, -126.0, -116.0),
         "Canadian Shield": (47.0, 55.0, -95.0, -75.0), "Finland": (60.0, 67.0, 22.0, 31.5)}


def _box(name):
    south, north, west, east = BOXES[name]
    return np.s_[int((90 - north) * 2):int((90 - south) * 2), int((west + 180) * 2):int((east + 180) * 2)]


def test_a_lake_finer_than_the_grid_holds_no_basin(earth, lakes):
    """Valley lakes an eighth of a cell wide filled whole cells: shotgun lakes (LK1)."""
    grid, _ground, land, drained = earth
    filled, _ = priority_flood(grid, drained.astype(float), land)
    hollow = (filled - drained) > 1.0
    # Interior BC's lakes (Okanagan, Shuswap, Quesnel) are all finer than a
    # Quick cell: none of their cells may hold water.
    bc = _box("interior British Columbia")
    assert (lakes[bc] != 0).sum() > 20
    assert hollow[bc].sum() <= 2, "interior British Columbia holds cell-sized lakes"
    # Lake country keeps the lakes that fill its cells.
    assert hollow[_box("Canadian Shield")].sum() >= 5
    assert hollow[_box("Finland")].sum() >= 10


def test_resolved_cells_round_a_lake_to_whole_cells():
    lakes = np.zeros((4, 4), np.int32)
    share = np.zeros((4, 4))
    lakes[1, 1:4] = 1; share[1, 1:4] = (.9, .5, .2)  # 1.6 cells of water
    lakes[2, 0] = 2; share[2, 0] = .3                # a lake finer than the grid
    lakes[3, 0:2] = (3, 4); share[3, 0:2] = (.6, .1)  # mostly water, shared
    out = oe.resolved_lake_cells(lakes, share, np.ones((4, 4), bool))
    assert out[1].tolist() == [False, True, True, False]
    assert not out[2, 0]
    assert out[3, 0] and not out[3, 1]


def test_a_lake_that_fills_its_cells_keeps_its_basin_among_finer_lakes(earth, lakes):
    """Lake country's whole-cell lakes stood dry beside the finer lakes round them (LK2)."""
    grid, _ground, land, drained = earth
    with oe.open_bundle() as archive:
        names = json.loads(str(archive["lake_names"]))
    filled, _ = priority_flood(grid, drained.astype(float), land)
    held = {name: int(((filled - drained) > 1.0)[(lakes == names.index(name)) & land].sum())
            for name in ("Michikamau", "Saimaa", "Winnipegosis")}
    # Before LK2: 1, 2 and 1 cells held water.
    assert held["Michikamau"] >= 3 and held["Saimaa"] >= 4 and held["Winnipegosis"] >= 2, held


def test_a_lake_keeps_its_water_where_its_river_runs_on_into_a_finer_lake(earth, lakes):
    """Bratsk drained into the Ust-Ilim cell at 291 m and Dubawnt into a pond at 188 (F4).

    The ground now holds Bratsk's four hollows; the simulation still fills
    one, its overflow crossing the flat reservoir to Ust-Ilim (see the F4
    note in docs/lake-water-balance-2026-12-10.md)."""
    grid, _ground, land, drained = earth
    with oe.open_bundle() as archive:
        names = json.loads(str(archive["lake_names"]))
    filled, _ = priority_flood(grid, drained.astype(float), land)
    held = {name: int(((filled - drained) > 1.0)[(lakes == names.index(name)) & land].sum())
            for name in ("Bratsk Reservoir", "Dubawnt", "Peipsi", "Mistassini")}
    # Before F4: 1, 1, 0 and 0 cells held water.
    assert (held["Bratsk Reservoir"] >= 4 and held["Dubawnt"] >= 3 and held["Peipsi"] >= 2
            and held["Mistassini"] >= 1), held


def test_only_a_lakes_own_outlet_rises_to_its_level():
    lakes = np.array([[1, 1, 2, 0, 3]])
    holding = lakes == 1
    fine = lakes >= 2
    level = np.array([[50.0, 50.0, 10.0, 0.0, 10.0]])
    ground = np.array([[40.0, 40.0, 10.0, 5.0, 10.0]])
    # Lake 1 runs into lake 2's cell; a river from elsewhere passes through lake 3's.
    flat = np.array([1, 2, 3, -1, 3])
    out = oe._outlet_shore(ground, lakes, holding, fine, level, flat)
    assert out[0, 2] == pytest.approx(49.95)
    assert out[0, 4] == 10.0 and (out[0, :2] == 40.0).all()
