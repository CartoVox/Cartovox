"""Catchment divides read off the saved basin field (world/catchments.py)."""
from io import BytesIO
import tempfile

import numpy as np
from PIL import Image

from test_dynamic_maps import _saved_world  # shared small saved-world fixture
from world.catchments import divide_cells, path_basins
from world.dynamic_maps import render_dynamic_map


def _basins():
    basin = np.zeros((6, 10), dtype=np.int32)
    basin[:, 1:5] = 1
    basin[:, 5:9] = 2
    basin[4:, 5:9] = 3
    return basin, basin > 0


def test_a_divide_is_both_sides_of_every_edge_between_two_basins():
    basin, land = _basins()
    divide = divide_cells(basin, land)
    assert divide[:, 4].all() and divide[:, 5].all()
    assert divide[3, 5:9].all() and divide[4, 5:9].all()
    # The sea is not a basin, and ground inside one basin is not a divide.
    assert not divide[:, 0].any() and not divide[:, 9].any()
    assert not divide[:2, 6:8].any() and not divide[:, 1:4].any()


def test_divides_can_be_limited_to_the_basins_shown():
    basin, land = _basins()
    divide = divide_cells(basin, land, basins=[1, 2])
    assert divide[:4, 4].all() and divide[:4, 5].all()
    assert not divide[4:, 4].any() and not divide[3:5, 6:8].any()


def test_divides_wrap_across_the_date_line():
    basin = np.ones((3, 6), dtype=np.int32)
    basin[:, 0] = 2
    divide = divide_cells(basin, basin > 0)
    assert divide[:, 0].all() and divide[:, 1].all() and divide[:, 5].all()
    assert not divide[:, 2:5].any()


def test_a_line_reports_the_basins_it_passes_and_where_it_crosses():
    basin, _ = _basins()
    width = basin.shape[1]
    cells = [2 * width + column for column in range(0, 9)] + [3 * width + 8, 4 * width + 8]
    found = path_basins(basin, cells)
    assert found["basins"] == [1, 2, 3]
    assert found["crossings"] == [{"index": 5, "from": 1, "to": 2},
                                  {"index": 10, "from": 2, "to": 3}]


def test_the_watersheds_map_draws_the_divides_between_the_basins_shown():
    with tempfile.TemporaryDirectory() as world_dir:
        _saved_world(world_dir)

        def draw(keys):
            body = render_dynamic_map(world_dir, "drainage_basins", keys,
                                      rivers=False, lakes=False)
            return np.asarray(Image.open(BytesIO(body)).convert("RGB"), dtype=float)

        both = draw(["basin_1", "basin_2"])
        alone = draw(["basin_1"])
    # The fixture's basins meet between columns 11 and 12 of its land.
    assert both[3:9, 11].sum() < alone[3:9, 11].sum()
    assert both[3:9, 10].sum() == alone[3:9, 10].sum()
