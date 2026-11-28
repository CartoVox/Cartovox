"""Canals and dams the author builds (world/canals.py, world/dams.py): the
pieces that decide what a canal opens to ships and what a dam floods."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from world import canals, dams


def _lonlat(shape, row, col):
    h, w = shape
    return [round(-180.0 + (col + 0.5) * 360.0 / w, 4), round(90.0 - (row + 0.5) * 180.0 / h, 4)]


# ---------------------------------------------------------------------------
# Canals
# ---------------------------------------------------------------------------

def test_a_canal_line_is_joined_edge_to_edge():
    cells = canals.edge_joined([(0, 0), (1, 1), (2, 2), (2, 3)], 10)
    for (r0, c0), (r1, c1) in zip(cells, cells[1:]):
        assert abs(r1 - r0) + abs(c1 - c0) == 1
    # Across the date line the step is one column, not the whole width.
    wrapped = canals.edge_joined([(5, 9), (6, 0)], 10)
    assert wrapped == [(5, 9), (5, 0), (6, 0)]


def _isthmus():
    """Two seas parted by a neck of land three cells wide at columns 9-11."""
    land = np.zeros((20, 21), dtype=bool)
    land[:, 9:12] = True
    return land


def _settlement(land, operations):
    settle = SimpleNamespace(land=land, hyd=SimpleNamespace(lake=np.zeros_like(land)))
    canals.configure_author_canals(settle, operations)
    canals.lay_canals(settle)
    return settle


def test_a_canal_from_sea_to_sea_opens_the_land_it_crosses():
    land = _isthmus()
    op = {"id": "edit_canal_unit01", "domain": "settlement", "action": "draw", "feature_type": "canal",
          "points": [_lonlat(land.shape, 10, 7), _lonlat(land.shape, 10, 13)]}
    settle = _settlement(land, [op])
    assert settle.author_canal_results["edit_canal_unit01"]["status"] == "applied"
    assert settle.canal_mask is not None
    assert settle.canal_mask[10, 9:12].all() and not settle.canal_mask[~land].any()
    report = canals.report_author_canals(settle, [op])
    assert report[0]["status"] == "applied" and report[0]["feature_type"] == "canal"


def test_a_canal_that_stops_inland_is_reported_dry():
    land = _isthmus()
    op = {"id": "edit_canal_unit02", "domain": "settlement", "action": "draw", "feature_type": "canal",
          "points": [_lonlat(land.shape, 10, 7), _lonlat(land.shape, 10, 10)]}
    settle = _settlement(land, [op])
    assert settle.author_canal_results["edit_canal_unit02"]["status"] == "dry"


def test_a_world_without_canals_lays_nothing():
    settle = _settlement(_isthmus(), [{"id": "edit_road_unit01", "domain": "settlement",
                                       "action": "draw", "feature_type": "road",
                                       "points": [[0, 0], [10, 0]]}])
    assert settle.canals == [] and settle.canal_mask is None


def test_the_ground_check_counts_canal_cells_as_sea():
    from world.transport_integrity import native_route_issues
    from world.transport_routing import MODEL_VERSION
    land = _isthmus()
    lane = [[10, c] for c in range(5, 16)]
    source = {"grid": {"height": 20, "width": 21}, "settlement": {
        "routing_model": MODEL_VERSION, "route_places": {"t1": [10, 5], "t2": [10, 15]},
        "sea_lanes": [lane], "sea_lane_roles": [["t1", "t2"]], "sea_lane_drawn": [None],
        "sea_lane_access": [[1, 1]]}}
    land_ports = land.copy()
    land_ports[10, 5] = land_ports[10, 15] = True
    blocked, _ = native_route_issues(source, land_ports)
    assert any("forbidden" in issue for issue in blocked)
    source["settlement"]["canal_cells"] = [[10, 9], [10, 10], [10, 11]]
    issues, _ = native_route_issues(source, land_ports)
    assert not any("forbidden" in issue for issue in issues)


# ---------------------------------------------------------------------------
# Dams
# ---------------------------------------------------------------------------

def _valley():
    """A valley running south down column 10, its floor falling 20 m a row,
    its sides rising 100 m a column away from the river."""
    rows, cols = np.mgrid[0:30, 0:21]
    elevation = 1000.0 - 20.0 * rows + 100.0 * np.abs(cols - 10)
    land = np.ones((30, 21), dtype=bool)
    land[29, :] = False
    drainage = np.where(cols == 10, 100.0 + 50.0 * rows, 1.0)
    return elevation, land, drainage


def test_a_dam_floods_the_valley_above_it_below_its_crest():
    elevation, land, drainage = _valley()
    line = [(15, c) for c in range(8, 13)]
    found = dams.flood(elevation, land, drainage, line, max_cells=500)
    assert found["status"] == "applied" and found["river"] == [15, 10]
    # The crest is the lower abutment: 700 + 200 = 900 m over a 700 m bed.
    assert found["crest_m"] == 900.0 and found["bed_m"] == 700.0
    mask = found["mask"]
    assert mask.any() and not mask[15:, :].any()
    assert (elevation[mask] < 900.0).all()
    assert mask[14, 10] and not mask[5, 10]


def test_a_valley_open_to_the_sea_above_the_dam_does_not_fill():
    elevation, land, drainage = _valley()
    land[5, 10] = False
    found = dams.flood(elevation, land, drainage, [(15, c) for c in range(8, 13)], max_cells=500)
    assert found["status"] == "leaks" and found["at"] == [5, 10]


def test_a_dam_on_flat_ground_or_off_the_river_holds_nothing():
    elevation, land, drainage = _valley()
    assert dams.flood(np.full_like(elevation, 100.0), land, drainage,
                      [(15, c) for c in range(8, 13)], max_cells=500)["status"] == "low"
    sea = np.zeros_like(land)
    assert dams.flood(elevation, sea, drainage, [(15, 8), (15, 9)], max_cells=500)["status"] == "no_river"


def test_a_huge_reservoir_is_refused():
    elevation, land, drainage = _valley()
    found = dams.flood(elevation, land, drainage, [(15, c) for c in range(8, 13)], max_cells=3)
    assert found["status"] == "too_large"


def test_the_reservoir_evens_out_the_river_below_it():
    grid = SimpleNamespace(w=4, h=4)
    seasonal = np.zeros((4, 16))
    year_s = 365.25 * 86400.0
    # 10, 40, 100 and 30 m³/s through the four seasons at the dam's cell.
    for index, flow in enumerate((10.0, 40.0, 100.0, 30.0)):
        seasonal[index, 5] = flow * year_s * 0.25
    hyd = SimpleNamespace(discharge_seasonal_m3yr=seasonal, discharge_season_weights=np.full(4, 0.25),
                          cfg=SimpleNamespace(year_length_days=365.25, day_length_hours=24.0))
    clim = SimpleNamespace(temp_annual=np.full((4, 4), -30.0), temp_warmest=np.full((4, 4), -25.0),
                           temp_coldest=np.full((4, 4), -35.0), precip_annual=np.full((4, 4), 500.0))
    mask = np.zeros((4, 4), dtype=bool)
    mask[1, 1] = True
    flow = dams.monthly_flow(grid, hyd, clim, (1, 1), mask, 50.0, np.ones((4, 4)))
    before, after = np.array(flow["before_m3s"]), np.array(flow["after_m3s"])
    assert before[0] == pytest.approx(10.0) and before[6] == pytest.approx(100.0)
    # A frozen reservoir loses nothing to the air; a large one releases the
    # year's mean all year: the dry season rises, the flood falls.
    assert flow["evaporation_m3s"] == 0.0
    assert after.mean() == pytest.approx(before.mean(), rel=1e-3)
    assert after.max() - after.min() < 1e-6
    assert flow["low_change"] > 0 > flow["high_change"]


def test_a_small_reservoir_spills_its_flood():
    grid = SimpleNamespace(w=1, h=1)
    year_s = 365.25 * 86400.0
    seasonal = np.array([[f * year_s * 0.25] for f in (10.0, 40.0, 100.0, 30.0)])
    hyd = SimpleNamespace(discharge_seasonal_m3yr=seasonal, discharge_season_weights=np.full(4, 0.25), cfg=None)
    flow = dams.monthly_flow(grid, hyd, None, (0, 0), np.ones((1, 1), bool), 0.001, np.ones((1, 1)))
    # Barely any storage: the river below runs almost as it did.
    assert np.allclose(flow["after_m3s"], flow["before_m3s"], rtol=0.2)


def test_saved_dams_feed_the_waterworks_reading_and_the_features(tmp_path, monkeypatch):
    # The test valley is most of its little world.
    monkeypatch.setattr(dams, "MAX_LAND_SHARE", 0.5)
    elevation, land, drainage = _valley()
    grid = SimpleNamespace(w=21, h=30, cell_area_km2=np.full((30, 21), 100.0))
    op = {"id": "edit_dam_unit01", "domain": "settlement", "action": "draw", "feature_type": "dam",
          "points": [_lonlat(land.shape, 15, 8), _lonlat(land.shape, 15, 12)]}
    hyd = SimpleNamespace(drainage_km2=drainage)
    works = dams.lay_dams(grid, elevation, land, hyd, [op])
    assert works.mask is not None and works.results["edit_dam_unit01"]["status"] == "applied"
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "towns": [{"row": 14, "col": 10}, {"row": 2, "col": 2}],
        "names": {"cities": {"t1": "Sunkenford", "t2": "Highmoor"}}}))
    dams.submerged(works, str(tmp_path))
    dams.name_dams(works, {}, {})
    dams.write_saved_dams(str(tmp_path), works)
    reading = dams.waterworks(str(tmp_path))
    assert reading["dams"][0]["submerged"] == ["Sunkenford"]
    assert reading["dams"][0]["reservoir"] == "Dam 1 Reservoir"
    kinds = sorted(row["properties"]["type"] for row in dams.dam_features(str(tmp_path)))
    assert kinds == ["Dam", "Reservoir"]
    assert dams.saved_reservoir_mask(str(tmp_path), land.shape).sum() == works.mask.sum()
    report = dams.report_author_dams(works, [op])
    assert report[0]["submerged"] == 1
    # Withdrawn, the file goes.
    dams.write_saved_dams(str(tmp_path), dams.DamWorks())
    assert not (tmp_path / dams.SAVED_FILE).exists()



def test_flat_lines_and_coast_contacts_follow_the_sheet_edges():
    from world.planar_grid import PlanarGrid
    for edge, expected in (("walled", 8), ("sea", 8), ("wrap", 4)):
        grid = PlanarGrid(10, 10, 2.0, edge=edge)
        points = [_lonlat((10, 10), row, 3) for row in (1, 8)]
        cells = canals.waterwork_cells(points, (10, 10), grid)
        assert len(cells) == expected
        sea = np.zeros((10, 10), dtype=bool)
        sea[0, 3] = True
        assert canals._touches(sea, [9, 3], grid) == (edge == "wrap")
        assert ((0, 3) in set(canals.waterwork_neighbours(9, 3, sea.shape, grid))) == grid.wraps


def test_flat_dam_uses_its_measured_months_and_square_cell_areas():
    from world.planar_grid import PlanarGrid
    elevation, land, drainage = _valley()
    grid = PlanarGrid(land.shape[1], land.shape[0], 2.0, edge="walled")
    months = np.broadcast_to(np.arange(1, 13)[:, None, None], (12, *land.shape))
    hyd = SimpleNamespace(drainage_km2=drainage, discharge_monthly_m3s=months)
    dam = {"id": "ed_flat_dam", "domain": "settlement", "action": "draw", "feature_type": "dam",
           "points": [_lonlat(land.shape, 15, col) for col in (9, 11)]}
    works = dams.lay_dams(grid, elevation, land, hyd, [dam])
    row = works.dams[0]
    assert row["status"] == "applied"
    assert row["flow"]["before_m3s"] == list(range(1, 13))
    assert row["area_km2"] == row["reservoir_cells"] * 4
