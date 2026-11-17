"""Water identities survive unrelated edits without consulting saved history."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from world.config import CONFIG
from world.hydrology import Hydrology
from world.hydrology_export import build_hydrology_graph
from world.sphere import Grid


def _hollows(extra=False):
    cfg = replace(CONFIG, width=24, height=12, radius_km=40., erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0.)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    row, col = np.indices((grid.h, grid.w))
    height = 200. + 40. * col + 2. * row
    height[:, 0] = -10.
    height[8, 17] -= 150.
    if extra:
        height[2:5, 5:9] -= 260.
    return Hydrology(grid, cfg, height, height > 0, np.full(height.shape, 1000.),
                     np.full(height.shape, 20.)).run()


def test_a_distant_larger_lower_hollow_cannot_renumber_an_existing_lake():
    before, added, fresh = _hollows(), _hollows(True), _hollows(True)
    anchor = 8 * 24 + 17
    assert len(added.lake_nodes) > len(before.lake_nodes)
    assert len(added.depression_basins) > len(before.depression_basins)
    for model in (before, added, fresh):
        assert model.lake_id[8, 17] == anchor
        assert model.depression_id[8, 17] == anchor
        node = next(node for node in model.lake_nodes if node.id == anchor)
        assert node.pit == anchor
        assert model.depression_id.ravel()[node.pit] == node.basin_id
    # Actual footprints and budgets of the untouched lake still agree.
    np.testing.assert_array_equal(before.lake_id == anchor, added.lake_id == anchor)
    # No saved-ID allocation table: the same new terrain produces the same
    # arrays and graph from an independent fresh solve.
    for name, values in added.export_fields().items():
        np.testing.assert_array_equal(values, fresh.export_fields()[name], err_msg=name)
    assert build_hydrology_graph(added) == build_hydrology_graph(fresh)
    # Removing the new hollow returns the survivor's original identity too.
    removed = _hollows()
    np.testing.assert_array_equal(before.lake_id, removed.lake_id)
    np.testing.assert_array_equal(before.depression_id, removed.depression_id)


def test_watershed_identity_does_not_follow_its_area_rank():
    grid = Grid(8, 4, 40.)
    rows, cols = np.indices((4, 8))
    land = rows > 0

    def label(split):
        model = SimpleNamespace(g=grid, land=land, drainage_km2=np.ones(land.shape),
                                channel_downstream=np.where(cols < split, 2, 6))
        Hydrology._label_drainage_basins(model)
        return model

    before, after = label(5), label(2)
    assert before.drainage_basins[0]["id"] == 3
    assert after.drainage_basins[0]["id"] == 7
    assert before.drainage_basin_id[3, 0] == after.drainage_basin_id[3, 0] == 3
    assert before.drainage_basin_id[3, 7] == after.drainage_basin_id[3, 7] == 7
    for record in after.drainage_basins:
        assert record["id"] == record["terminal_cell"] + 1
    assert not after.drainage_basin_id[~land].any()


def test_cell_zero_is_a_valid_lake_and_closed_watershed_anchor():
    cfg = replace(CONFIG, width=12, height=6, radius_km=20., erosion_passes=0,
                  lake_evaporation_scale=0., lake_seepage_mm_yr=0.)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    height = np.full((6, 12), 1000.)
    height[-1] = -10.
    height[0, 0] = 100.
    model = Hydrology(grid, cfg, height, height > 0,
                      np.full(height.shape, 1000.), np.full(height.shape, 20.)).run()
    assert model.lake_nodes[0].id == 0
    assert (model.lake_id[model.water] == 0).all()
    # Closing this lake must retain zero as a real lake identity and use
    # one for its watershed (zero is reserved for unassigned/sea there).
    model.lake_nodes = [replace(model.lake_nodes[0], hydrologically_open=False,
                                outlet_cell=-1)]
    model.channel_downstream = np.zeros(height.shape, dtype=np.int32)
    model._label_drainage_basins()
    assert model.drainage_basins[0]["id"] == 1
    assert model.drainage_basins[0]["lake_id"] == 0


def test_sparse_watershed_reduction_never_allocates_by_largest_id(monkeypatch):
    from world import river_display
    ids = np.array([[0, 2_000_000_000, 7], [-1, 7, 2_000_000_000]], dtype=np.int64)
    area = np.array([[99., 4., 3.], [88., 8., 6.]])
    zeros = np.zeros

    def bounded_zeros(shape, *args, **kwargs):
        assert np.prod(shape) <= ids.size
        return zeros(shape, *args, **kwargs)

    monkeypatch.setattr(river_display.np, "zeros", bounded_zeros)
    result = river_display.basin_field(ids, area)
    np.testing.assert_array_equal(result, [[np.nan, 6., 8.], [np.nan, 8., 6.]])


def test_lake_name_pairing_uses_anchors_before_crossed_centres():
    from world.name_continuity import keep_features
    grid = Grid(360, 180, CONFIG.radius_km)
    before = {"grid_rows": 180,
              "names": {"lake_id_scheme": "native-cell-anchors-1",
                        "lake_sites": [{"lake_id": 800}, {"lake_id": 900}]},
              "sites": {"lakes": {"K1": [0., 0.], "K2": [0., 1.]}}}
    stats = {"lakes": [{"lake_id": 900, "centroid_lat": 0., "centroid_lon": 0., "area_km2": 20.},
                       {"lake_id": 800, "centroid_lat": 0., "centroid_lon": 1., "area_km2": 10.}]}
    report = keep_features(before, stats, grid)
    assert [row["lake_id"] for row in stats["lakes"]] == [800, 900]
    assert report["pairs"]["lakes"] == {"K1": "K1", "K2": "K2"}


def test_native_cell_ids_from_another_resolution_do_not_match_names():
    from world.name_continuity import keep_features
    before = {"grid_rows": 90,
              "names": {"lake_id_scheme": "native-cell-anchors-1", "lake_sites": [{"lake_id": 800}]},
              "sites": {"lakes": {"K1": [0., 0.]}}}
    stats = {"lakes": [{"lake_id": 800, "centroid_lat": 40., "centroid_lon": 90.}]}
    report = keep_features(before, stats, Grid(360, 180, CONFIG.radius_km))
    assert report["pairs"]["lakes"] == {}


def test_generated_lake_names_follow_anchors_when_area_order_changes():
    from world.names import NameForge
    grid = Grid(48, 24, 6100.)
    civ = SimpleNamespace(cradles=[{"row": 8, "col": 6}], secondary=[], towns=[])
    survivor = {"lake_id": 0, "row": 8, "col": 8, "area_km2": 20.}
    newcomer = {"lake_id": 900, "row": 14, "col": 30, "area_km2": 40.}
    def names(lakes):
        return NameForge(grid, CONFIG, civ, 4040).name_world(
            {"lakes": lakes}, SimpleNamespace(rivers=[]))
    before, after = names([survivor]), names([newcomer, survivor])
    assert before["lakes"]["K1"] == after["lakes"]["K2"]
    assert after == names([newcomer, survivor])


def test_delta_measures_use_compact_groups_for_sparse_watersheds():
    from world.delta_building import basin_measures
    model = SimpleNamespace(
        drainage_basin_id=np.array([[0, 2_000_000_000, 7, 7]]),
        elev=np.array([[-20., 400., 80., 120.]]),
        temp=np.array([[5., 15., 10., 20.]]), land=np.array([[False, True, True, True]]),
        g=SimpleNamespace(cell_area_km2=np.ones((1, 4))))
    result = basin_measures(model)
    np.testing.assert_array_equal(result["ids"], [0, 7, 2_000_000_000])
    np.testing.assert_array_equal(result["relief_m"], [0., 120., 400.])
    np.testing.assert_array_equal(result["temperature_c"], [5., 15., 15.])
