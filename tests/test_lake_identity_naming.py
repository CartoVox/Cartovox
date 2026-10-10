"""A settled lake is measured and named as the one lake the hydrology solved."""
import numpy as np

from world.analysis import label_by_id, label_components
from world.sphere import Grid


def test_a_lake_whose_cells_touch_diagonally_is_one_feature_not_two():
    grid = Grid(36, 18, 6371.0)
    ids = np.full((18, 36), -1)
    ids[8, 10] = ids[9, 11] = ids[10, 12] = 4        # one lake, diagonal steps
    ids[3:5, 20:23] = 7                              # another, larger lake
    lake = ids >= 0
    _, pieces = label_components(grid, lake)
    assert len(pieces) == 4                          # three diagonal pieces + one
    lakes = label_by_id(grid, ids)
    assert [row["id"] for row in lakes] == [7, 4]    # largest first
    assert lakes[1]["n_cells"] == 3
    assert lakes[1]["area_km2"] == float(grid.cell_area_km2[ids == 4].sum())
    assert {"centroid_lat", "centroid_lon", "extent_km", "lat_min", "lat_max"} <= set(lakes[0])
    assert [row["id"] for row in label_by_id(grid, ids, min_area_km2=lakes[0]["area_km2"])] == [7]
