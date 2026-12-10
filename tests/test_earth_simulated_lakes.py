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
