"""A place stands on its river's bank or its shore inside its cell (world/settlement_site.py)."""
import math

import numpy as np

from world.settlement_site import MAX_OFFSET_CELLS, SHORE_SETBACK_CELLS, Sites, site_cell, site_lonlat

W, H = 40, 20


def _sites(**kwargs):
    land = kwargs.pop("land", np.ones((H, W), dtype=bool))
    return Sites(W, H, 20.0, land=land, **kwargs)


def test_a_river_town_stands_on_its_bank_inside_its_cell():
    is_river = np.zeros((H, W), dtype=bool)
    is_river[10, 10] = True
    # A drawn course crossing the cell 0.3 of a cell east of its centre, north to south.
    course = [[10.8, 8.0 + k / 6] for k in range(25)]
    sites = _sites(reaches=[{"geometry_xy": course, "mean_discharge_m3s": 100.0}], is_river=is_river)
    row, col, on = sites.site(10, 10)
    assert on == "river" and row == 10.0
    east_km = 20.0 * math.cos(math.radians(90 - 10.5 * 180 / H))
    # Half a 40 m channel short of the line.
    assert math.isclose((col - 10) * east_km, 0.3 * east_km - 0.02, abs_tol=1e-3)


def test_a_course_outside_the_cell_or_off_a_river_cell_leaves_the_centre():
    is_river = np.zeros((H, W), dtype=bool)
    course = [[10.8, 8.0 + k / 6] for k in range(25)]
    sites = _sites(reaches=[{"geometry_xy": course}], is_river=is_river)
    assert sites.site(10, 10) == (10.0, 10.0, None)
    is_river[10, 12] = True
    assert sites.site(10, 12) == (10.0, 12.0, None)


def test_a_coast_town_stands_just_inland_of_its_shore():
    land = np.ones((H, W), dtype=bool)
    land[:, 11:] = False
    elevation = np.where(land, 100.0, -300.0)
    sites = _sites(land=land, elevation=elevation)
    row, col, on = sites.site(10, 10)
    # Sea level is crossed a quarter of the way to the sea cell.
    assert on == "coast" and row == 10.0
    assert math.isclose(col - 10, 0.25 - SHORE_SETBACK_CELLS, abs_tol=1e-4)


def test_a_lake_town_stands_inside_the_lake_outline_and_never_leaves_its_cell():
    lake = np.zeros((H, W), dtype=bool)
    lake[9, 10] = True
    sites = _sites(lake=lake)
    row, col, on = sites.site(10, 10)
    assert on == "lake" and col == 10.0
    assert -MAX_OFFSET_CELLS <= row - 10 < 0


def test_site_cell_and_lonlat_follow_the_grid_convention():
    assert site_cell({"row": 3, "col": 4}) == (3.0, 4.0)
    assert site_cell({"row": 3, "col": 4, "site_row": 3.2, "site_col": 3.7}) == (3.2, 3.7)
    lon, lat = site_lonlat(0.0, 0.0, W, H)
    assert math.isclose(lat, 90 - 0.5 * 180 / H) and math.isclose(lon, -180 + 0.5 * 360 / W)
