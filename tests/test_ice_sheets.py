"""Ice sheets stand above the ground they cover (world/ice_sheets.py).

Nye's plastic profile rises from the margin, small bodies of ice stay at the
ground, a range higher than the ice stands through it, and the climate reads
the air at the ice's surface (packet
docs/scientific-evidence/ice-sheet-height-2026-10-16).
"""
import dataclasses
from types import SimpleNamespace

import numpy as np

from world.climate import Climate
from world.config import CONFIG
from world.ice_sheets import (ICE_DENSITY_KG_M3, ICE_MAX_MEASURED_M, ICE_SHEET_MAX_THICKNESS_M,
                              ICE_YIELD_STRESS_PA, bed_depression, ground_under_ice,
                              ice_sheet_thickness, ice_surface, rebound_owed)
from world.sphere import Grid

EARTH = SimpleNamespace(gravity=9.81)


def _polar_cap(grid, rows):
    """Land everywhere; ice over the top ``rows`` rows."""
    land = np.ones((grid.h, grid.w), dtype=bool)
    ice = np.zeros(land.shape)
    ice[:rows] = 1.0
    return land, ice


def test_no_ice_no_height():
    grid = Grid(72, 36, 6371.0)
    land = np.ones((36, 72), dtype=bool)
    assert not ice_sheet_thickness(grid, EARTH, np.zeros(land.shape), np.zeros(land.shape), land).any()


def test_a_wide_sheet_rises_as_nye_from_its_margin():
    grid = Grid(360, 180, 6371.0)
    land, ice = _polar_cap(grid, 8)
    ground = np.full(land.shape, 200.0)
    thickness = ice_sheet_thickness(grid, EARTH, ground, ice, land)
    assert not thickness[8:].any()
    column = thickness[:8, 0]
    # Thicker inward, steepest at the edge.
    assert np.all(np.diff(column[::-1]) >= 0.0)
    assert column[-1] > 0.0 and column[0] > 2.0 * column[-1]
    # Three rows in from the margin: sqrt(2 tau d / rho g), d less half a
    # cell, risen from the margin's ground and standing on the same ground.
    inward_m = (3 - 0.5) * grid.dlat_km * 1000.0
    expected = np.sqrt(2 * ICE_YIELD_STRESS_PA * inward_m / (ICE_DENSITY_KG_M3 * 9.81))
    assert abs(thickness[5, 0] - expected) < 0.01 * expected
    assert thickness.max() <= ICE_SHEET_MAX_THICKNESS_M


def test_lower_gravity_builds_thicker_ice():
    grid = Grid(360, 180, 6371.0)
    land, ice = _polar_cap(grid, 6)
    ground = np.zeros(land.shape)
    earth = ice_sheet_thickness(grid, EARTH, ground, ice, land)
    light = ice_sheet_thickness(grid, SimpleNamespace(gravity=9.81 / 4), ground, ice, land)
    inside = (earth > 0) & (light < ICE_SHEET_MAX_THICKNESS_M)
    assert inside.any()
    assert np.allclose(light[inside], 2.0 * earth[inside], rtol=1e-6)


def test_a_small_body_of_ice_stays_at_the_ground():
    grid = Grid(360, 180, 6371.0)
    land = np.ones((180, 360), dtype=bool)
    ice = np.zeros(land.shape)
    ice[89, 50:52] = 1.0  # two cells on the equator: about 25,000 km2
    assert not ice_sheet_thickness(grid, EARTH, np.full(land.shape, 3000.0), ice, land).any()


def test_a_range_higher_than_the_ice_stands_through_it():
    grid = Grid(360, 180, 6371.0)
    land, ice = _polar_cap(grid, 12)
    ground = np.zeros(land.shape)
    ground[4:8, 30:40] = 6000.0
    thickness = ice_sheet_thickness(grid, EARTH, ground, ice, land)
    assert not thickness[4:8, 30:40].any()
    assert thickness[4:8, 200].min() > 1000.0


def test_the_surface_does_not_step_where_the_nearest_margin_changes():
    # A cap whose edge is sea along half its length and a 2 km rim along the
    # rest. Risen from the nearest margin's ground, the surface stepped by up
    # to the rim's height along the line where the nearest margin changed, a
    # seam drawn across the sheet as dotted lines; the lowest profile is
    # continuous.
    grid = Grid(360, 180, 6371.0)
    land = np.ones((180, 360), dtype=bool)
    ice = np.zeros(land.shape)
    ice[:10] = 1.0
    ground = np.zeros(land.shape)
    ground[10:, :180] = -200.0
    land[10:, :180] = False
    ground[10:, 180:] = 2000.0
    surface = ground + ice_sheet_thickness(grid, EARTH, ground, ice, land)
    assert np.abs(np.diff(surface[:10], axis=1)).max() < 200.0


def test_ice_surface_is_the_ground_without_a_sheet():
    elevation = np.arange(6, dtype=np.float32).reshape(2, 3)
    land = np.ones((2, 3), dtype=bool)
    assert ice_surface(elevation, land, None) is elevation
    assert ice_surface(elevation, land, np.zeros((2, 3))) is elevation
    lifted = ice_surface(elevation, land, np.full((2, 3), 10.0))
    assert np.array_equal(lifted, elevation + 10.0)


def _without_inversion_or_sea_air(climate):
    climate._inversion_deficit = lambda temp: 0.0
    climate._sea_air = lambda temp: temp


def test_the_air_over_a_sheet_is_measured_at_its_surface():
    # A planet held to a fifth of its area under ice, all of it on land
    # poleward of 55 degrees.
    cfg = dataclasses.replace(CONFIG, width=180, height=90, seed=7,
                              target_ice_fraction=0.2)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    land = np.abs(grid.lat2d_deg) > 55.0
    elevation = np.where(land, 300.0, -3000.0)
    climate = Climate(grid, cfg, elevation, land)
    climate._precompute_annual()
    # The lapse is what is measured here: the winter inversion's cooling
    # depends on how cold the surface is, and the sea's air follows the
    # land's, so neither is a constant offset; both are held out.
    _without_inversion_or_sea_air(climate)
    thick = climate.ice_thickness_m
    assert thick.max() > 1000.0
    # The ground under the ice stays the ground.
    assert np.array_equal(climate.elev, elevation)
    bare = climate.base_temperature(0.0) + thick / 1000.0 * cfg.lapse_rate_c_per_km
    lift = climate.surface_km - climate.elev_km
    assert np.allclose(lift * 1000.0, thick)
    reference = Climate(grid, cfg, elevation, land)
    reference._precompute_annual()
    _without_inversion_or_sea_air(reference)
    reference.surface_km = reference.elev_km
    assert np.allclose(bare, reference.base_temperature(0.0))


def test_a_sheet_presses_its_bed_down_and_keeps_its_surface():
    """Airy balance: the hollow is rho_ice / rho_mantle of the ice above it,
    so a 2.4 km rise over unloaded ground sinks the bed 0.92 km, and the
    ice surface stays where the profile put it (packet
    docs/scientific-evidence/terrain-limits-2026-11-10)."""
    ground = np.array([[900.0, 300.0]])
    rise = np.array([[2400.0, 0.0]])
    land = np.ones(ground.shape, dtype=bool)
    bed, thickness = ground_under_ice(ground, land, rise)
    sunk = ground[0, 0] - bed[0, 0]
    assert abs(sunk - 0.278 * thickness[0, 0]) < 1.0
    assert abs(sunk - 924.0) < 2.0 and bed[0, 1] == 300.0
    np.testing.assert_allclose(bed + thickness, ice_surface(ground, land, rise))
    # The rise and its hollow together never pass the thickest ice measured.
    assert bed_depression(np.array([4000.0]))[0] == ICE_MAX_MEASURED_M - 4000.0
    # No sheet, no hollow.
    zero = np.zeros(ground.shape)
    assert ground_under_ice(ground, land, zero)[0] is ground


def test_ground_the_ice_age_left_still_owes_part_of_its_hollow():
    """Deep Time's relaxation run from the glacial maximum: a 3 km dome's
    Airy hollow (834 m) closes by exp(-2) over 20,000 years, leaving about
    113 m still to rise, at 11 mm a year, as Hudson Bay rises today. Under a
    sheet that still presses as hard, nothing is owed (packet
    docs/scientific-evidence/glacial-rebound-2026-11-12)."""
    owed = rebound_owed(np.array([3000.0, 3000.0, 1000.0, 0.0]),
                        np.array([0.0, 2400.0, 1500.0, 0.0]))
    assert abs(owed[0] - 112.8) < 0.5
    assert abs(owed[0] / 10_000.0 * 1000.0 - 11.3) < 0.1
    # Today's 2.4 km rise holds a 924 m hollow, more than the maximum's 834.
    assert owed[1] == 0.0 and owed[2] == 0.0 and owed[3] == 0.0
    partial = rebound_owed(np.array([3000.0]), np.array([1000.0]))[0]
    assert 0.0 < partial < owed[0]
