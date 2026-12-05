"""Water the sea does not reach is a lake: no ocean tide, land for the lake model.

Tester report (Delta V9): a pond a few cells across, inland, was read as
ocean and given metres of tide, while a larger lake beside it had none.
"""

import unittest
from dataclasses import replace

import numpy as np

from world.config import CONFIG
from world.sea_basins import (INLAND_SEA_MIN_AREA_KM2, SIGN_MARGIN_M,
                              enclosed_water, lakes_are_land, land_mask,
                              land_signed_elevation, sea_basins,
                              water_components)
from world.sphere import Grid
from world.tides import CLOSED_BASIN_SHARE, Tides

#: Fine enough that a few cells are a pond (about 2,800 km² a cell at the
#: equator), not an inland sea.
W, H = 720, 360
#: The equator, and a column well inside the continent.
ROW, COL = 180, 360


def _continent(grid):
    """One big continent with an ocean around it, west coast near column 157."""
    return grid.xyz[..., 0] > -0.2


def _ocean_and_land():
    """Plain land with the world ocean in a band of columns."""
    land = np.ones((H, W), dtype=bool)
    land[:, 500:680] = False
    return land


class SeaBasinTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid(W, H, CONFIG.radius_km)

    def test_an_enclosed_pond_is_land_and_a_bay_stays_sea(self):
        land = _continent(self.grid)
        pond = np.zeros_like(land)
        pond[ROW - 1:ROW + 2, COL - 1:COL + 2] = True
        coast = int(np.flatnonzero(land[ROW])[0])
        self.assertFalse(land[ROW, coast - 1])
        bay = np.zeros_like(land)
        bay[ROW - 1:ROW + 2, coast:coast + 5] = True
        both = land & ~pond & ~bay
        self.assertTrue(np.array_equal(enclosed_water(self.grid, ~both), pond))
        healed = lakes_are_land(self.grid, both)
        self.assertTrue(healed[pond].all())
        self.assertFalse(healed[bay].any())
        self.assertTrue(np.array_equal(healed, land & ~bay))

    def test_a_diagonal_touch_is_a_strait(self):
        # Water flows between corner neighbours (world/surface_topology.py),
        # so a pocket touching the ocean only across a corner is the sea's.
        land = _ocean_and_land()
        land[ROW + 1, 499] = False               # the ocean's corner
        land[ROW, 498] = False                   # the pocket beside it
        self.assertTrue(land[ROW, 499] and land[ROW + 1, 498])
        self.assertFalse(enclosed_water(self.grid, ~land).any())
        land[ROW + 1, 499] = True                # close the corner
        self.assertTrue(enclosed_water(self.grid, ~land)[ROW, 498])

    def test_connection_wraps_across_the_seam(self):
        land = _ocean_and_land()
        land[ROW:ROW + 2, :2] = False
        land[ROW:ROW + 2, -2:] = False
        labels, areas = water_components(self.grid, ~land)
        self.assertEqual(labels[ROW, 0], labels[ROW, W - 1])
        self.assertEqual(int(labels.max()) + 1, 2)
        self.assertGreater(areas[0], areas[1])
        # One small water body across the seam, enclosed: a lake.
        self.assertTrue(lakes_are_land(self.grid, land)[ROW:ROW + 2, :2].all())
        self.assertTrue(lakes_are_land(self.grid, land)[ROW:ROW + 2, -2:].all())
        # Open to the ocean through the seam, the same water is sea.
        land[ROW:ROW + 2, 680:] = False
        self.assertFalse(enclosed_water(self.grid, ~land).any())

    def test_an_inland_sea_stays_sea(self):
        land = _ocean_and_land()
        land[ROW - 10:ROW + 10, 100:140] = False
        basins, areas = sea_basins(self.grid, ~land)
        self.assertGreaterEqual(areas[1], INLAND_SEA_MIN_AREA_KM2)
        self.assertEqual(basins[ROW, 120], 1)
        self.assertFalse(enclosed_water(self.grid, ~land).any())
        self.assertTrue(np.array_equal(lakes_are_land(self.grid, land), land))

    def test_the_largest_water_is_the_ocean_whatever_its_size(self):
        land = np.ones((H, W), dtype=bool)
        land[ROW, COL] = False
        basins, _ = sea_basins(self.grid, ~land)
        self.assertEqual(basins[ROW, COL], 0)
        self.assertFalse(lakes_are_land(self.grid, land).all())

    def test_land_mask_reads_hollows_below_the_datum_as_land(self):
        elevation = np.where(_continent(self.grid), 200.0, -3000.0)
        elevation[ROW - 1:ROW + 2, COL - 1:COL + 2] = -150.0
        land = land_mask(self.grid, elevation)
        self.assertTrue(land[ROW, COL])
        self.assertTrue(np.array_equal(land, _continent(self.grid)))

    def test_no_enclosed_water_changes_nothing(self):
        land = _continent(self.grid)
        self.assertTrue(np.array_equal(lakes_are_land(self.grid, land), land))
        everything = np.ones_like(land)
        self.assertTrue(np.array_equal(lakes_are_land(self.grid, everything), everything))


class HollowTests(unittest.TestCase):
    """A lake's hollow below the datum stays a hollow and is drawn as land."""

    def setUp(self):
        self.grid = Grid(W, H, CONFIG.radius_km)

    def test_renderers_draw_a_hollow_as_land_and_nothing_else_moves(self):
        elevation = np.where(_continent(self.grid), 200.0, -3000.0).astype(np.float32)
        land = elevation > 0.0
        self.assertIs(land_signed_elevation(elevation, land), elevation)
        self.assertIs(land_signed_elevation(elevation, None), elevation)
        elevation[ROW, COL] = -150.0
        land = land_mask(self.grid, elevation)
        signed = land_signed_elevation(elevation, land)
        self.assertEqual(float(signed[ROW, COL]), SIGN_MARGIN_M)
        self.assertEqual(signed.dtype, elevation.dtype)
        moved = signed != elevation
        self.assertEqual(int(moved.sum()), 1)

    def test_erosion_keeps_a_hollow_below_the_datum(self):
        from world.hydrology import erosion_increment
        elevation = np.where(_continent(self.grid), 200.0, -3000.0)
        elevation[ROW - 1:ROW + 2, COL - 1:COL + 2] = -150.0
        elevation[ROW + 10, COL] = 0.4          # ordinary low land
        land = land_mask(self.grid, elevation)
        cfg = replace(CONFIG, width=W, height=H)
        out = erosion_increment(self.grid, elevation, land,
                                np.ones(land.shape), np.zeros(land.shape),
                                cfg)["elevation"]
        self.assertLess(float(out[ROW, COL]), 0.0)
        # Land above the datum keeps the old floor.
        self.assertGreaterEqual(float(out[ROW + 10, COL]), 1.0)


class TideReachTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid(W, H, CONFIG.radius_km)
        self.cfg = replace(CONFIG, width=W, height=H, max_tidal_range_m=18.0)

    def _tides(self, land):
        elevation = np.where(land, 50.0, -120.0)
        return Tides(self.grid, self.cfg, elevation, land).run()

    def test_an_enclosed_pond_gets_no_ocean_tide(self):
        land = _continent(self.grid)
        land[ROW - 1:ROW + 2, COL - 1:COL + 2] = False
        tides = self._tides(land)
        pond = (slice(ROW - 1, ROW + 2), slice(COL - 1, COL + 2))
        self.assertEqual(float(tides.tidal_range_m[pond].max()), 0.0)
        self.assertEqual(float(tides.coastal_range_m[pond].max()), 0.0)
        self.assertFalse(tides.macrotidal[pond].any())
        self.assertFalse(tides.intertidal[pond].any())
        # Before, the land around it made it a funnel: the largest tides.
        self.assertEqual(tides.stats["inland_seas"], [])

    def test_a_pond_on_the_land_mask_gets_no_ocean_tide(self):
        # On a built world the pond is land holding a lake (land_mask), and
        # land takes the nearest water's tide: the pond six cells in from
        # the coast read 3.3 m, more than the open coast's 1.4 m, because
        # the funnel term grows with the land around it.
        elevation = np.where(_continent(self.grid), 50.0, -120.0)
        coast = int(np.flatnonzero(elevation[ROW] > 0)[0])
        pond = (slice(ROW - 1, ROW + 2), slice(coast + 5, coast + 8))
        elevation[pond] = -20.0
        land = land_mask(self.grid, elevation)
        self.assertTrue(land[pond].all())
        lake = np.zeros_like(land)
        lake[pond] = True
        plain = Tides(self.grid, self.cfg, elevation, land).run()
        tides = Tides(self.grid, self.cfg, elevation, land, lake=lake).run()
        self.assertGreater(float(plain.coastal_range_m[pond].max()), 1.0)
        self.assertEqual(float(tides.tidal_range_m[pond].max()), 0.0)
        self.assertEqual(float(tides.coastal_range_m[pond].max()), 0.0)
        self.assertFalse(tides.macrotidal[pond].any())
        # The sea and its shore keep their tide.
        sea = ~land
        np.testing.assert_array_equal(tides.tidal_range_m[sea], plain.tidal_range_m[sea])
        self.assertEqual(float(tides.coastal_range_m[ROW, coast]),
                         float(plain.coastal_range_m[ROW, coast]))

    def test_no_lakes_tide_exactly_as_without_the_lake_mask(self):
        land = _continent(self.grid)
        elevation = np.where(land, 50.0, -120.0)
        plain = Tides(self.grid, self.cfg, elevation, land).run()
        empty = Tides(self.grid, self.cfg, elevation, land, lake=np.zeros_like(land)).run()
        np.testing.assert_array_equal(plain.tidal_range_m, empty.tidal_range_m)
        np.testing.assert_array_equal(plain.intertidal_fraction, empty.intertidal_fraction)

    def test_an_ocean_bay_keeps_its_tide(self):
        land = _continent(self.grid)
        coast = int(np.flatnonzero(land[ROW])[0])
        land[ROW - 1:ROW + 2, coast:coast + 5] = False
        tides = self._tides(land)
        bay = tides.coastal_range_m[ROW - 1:ROW + 2, coast:coast + 5]
        self.assertGreater(float(bay.min()), 0.0)
        self.assertEqual(tides.stats["inland_seas"], [])

    def test_an_inland_sea_has_a_small_tide_of_its_own(self):
        land = _ocean_and_land()
        land[ROW - 10:ROW + 10, 100:140] = False
        tides = self._tides(land)
        equilibrium = tides.stats["equilibrium_range_m"]
        inland = tides.tidal_range_m[ROW - 10:ROW + 10, 100:140]
        self.assertGreater(float(inland.min()), 0.0)
        self.assertLess(float(inland.max()), 0.2 * equilibrium)
        self.assertGreater(float(tides.tidal_range_m[:, 500:680].max()),
                           float(inland.max()))
        self.assertEqual(len(tides.stats["inland_seas"]), 1)
        record = tides.stats["inland_seas"][0]
        self.assertAlmostEqual(
            record["range_m"],
            equilibrium * CLOSED_BASIN_SHARE * record["span_km"] / CONFIG.radius_km,
            places=6)

    def test_the_ocean_tide_is_unchanged_where_nothing_is_enclosed(self):
        # A world whose only water is the ocean tides exactly as the model
        # always did: the ocean mask is the whole of the water.
        land = _continent(self.grid)
        tides = self._tides(land)
        self.assertEqual(tides.stats["inland_seas"], [])
        self.assertTrue(np.isfinite(tides.tidal_range_m).all())
        self.assertGreater(float(tides.coastal_range_m.max()), 0.0)


if __name__ == "__main__":
    unittest.main()
