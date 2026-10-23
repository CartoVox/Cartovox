"""Groundwater as bodies with geometry, not as a number per cell.

CartoVox already solved `substrate_permeability` and `groundwater_storage_mm`,
both scalars. Neither answers the question an author has: where the water is,
how much of it there is, and whether that city on the dry plain has any
business existing.

The properties that matter, and that these tests hold:

* rock decides — intact shield holds no aquifer, sedimentary basin does;
* the water table outcrops at surface water and lies deep under high ground;
* an aquifer with no modern recharge is fossil, and saying so is the point;
* a world missing a field it predates still gets an answer.
"""

import unittest

import numpy as np

from world import aquifers as aq
from world.sphere import Grid
from world.surface import BEDROCK_INDEX


def basin_world(width=180, height=90):
    """Ocean, a shield upland, a sedimentary basin, and a river through it."""
    grid = Grid(width, height, 6100.0)
    elevation = np.full((height, width), -2000.0)
    elevation[30:60, 40:140] = 300.0
    elevation[30:45, 40:80] = 1400.0          # the upland
    land = elevation > 0.0

    bedrock = np.zeros(elevation.shape, dtype=np.int16)
    bedrock[land] = BEDROCK_INDEX["continental"]
    bedrock[30:45, 40:80] = BEDROCK_INDEX["ancient_shield"]
    bedrock[46:60, 90:140] = BEDROCK_INDEX["sedimentary_basin"]

    permeability = np.where(land, 0.45, 0.0)
    permeability[30:45, 40:80] = 0.08          # shield admits little
    permeability[46:60, 90:140] = 0.70

    storage = np.where(land, 400.0, 0.0)
    river = np.zeros(elevation.shape, dtype=bool)
    river[55, 90:140] = True
    return grid, elevation, land, bedrock, permeability, storage, river


class BedrockTests(unittest.TestCase):
    def test_every_bedrock_class_declares_a_yield(self):
        # A class with no entry silently took the default, which is how a
        # shield could have read as a productive aquifer.
        for name in BEDROCK_INDEX:
            self.assertIn(name, aq.BEDROCK_YIELD, name)

    def test_shield_holds_almost_nothing_and_basin_holds_everything(self):
        self.assertLess(aq.BEDROCK_YIELD["ancient_shield"], 0.15)
        self.assertEqual(aq.BEDROCK_YIELD["sedimentary_basin"], 1.0)
        self.assertGreater(aq.BEDROCK_YIELD["carbonate_platform"], 0.8)

    def test_an_unmapped_bedrock_value_falls_back_rather_than_crashing(self):
        mapped = aq._bedrock_yield_map(np.array([[99, 99]]), BEDROCK_INDEX)
        self.assertTrue(np.all(mapped > 0.0))

    def test_no_bedrock_information_means_no_host_term(self):
        self.assertIsNone(aq._bedrock_yield_map(None, BEDROCK_INDEX))
        self.assertIsNone(aq._bedrock_yield_map(np.zeros((2, 2)), None))


class WaterTableTests(unittest.TestCase):
    def test_the_table_outcrops_at_surface_water(self):
        grid, elevation, land, _b, permeability, _s, river = basin_world()
        table = aq.water_table(grid, elevation, land, permeability, river)
        self.assertAlmostEqual(float(table["depth_to_water_m"][55, 110]),
                               0.0, places=6)

    def test_the_table_lies_deeper_under_high_ground(self):
        grid, elevation, land, _b, permeability, _s, river = basin_world()
        depth = aq.water_table(grid, elevation, land, permeability,
                               river)["depth_to_water_m"]
        self.assertGreater(float(depth[35, 60]), float(depth[50, 110]))

    def test_the_table_never_rises_above_the_ground(self):
        grid, elevation, land, _b, permeability, _s, river = basin_world()
        table = aq.water_table(grid, elevation, land, permeability, river)
        self.assertTrue(np.all(table["depth_to_water_m"] >= -1e-9))
        self.assertTrue(np.all(
            table["water_table_elevation_m"][land] <= elevation[land] + 1e-9))

    def test_permeable_rock_carries_a_flatter_and_therefore_deeper_table(self):
        grid, elevation, land, _b, _p, _s, river = basin_world()
        tight = aq.water_table(grid, elevation, land,
                               np.full(elevation.shape, 0.05), river)
        open_rock = aq.water_table(grid, elevation, land,
                                   np.full(elevation.shape, 0.80), river)
        self.assertGreater(float(tight["depth_to_water_m"][35, 60]),
                           float(open_rock["depth_to_water_m"][35, 60]))

    def test_a_world_with_no_permeability_still_gets_a_table(self):
        grid, elevation, land, _b, _p, _s, _r = basin_world()
        table = aq.water_table(grid, elevation, land)
        self.assertTrue(np.all(np.isfinite(table["depth_to_water_m"])))


class ProductivityTests(unittest.TestCase):
    def test_one_near_zero_factor_ends_the_matter(self):
        # Averaging the terms let intact shield under heavy rainfall read as
        # a productive aquifer.
        land = np.ones((4, 4), dtype=bool)
        value = aq.productivity(land,
                                permeability=np.full((4, 4), 0.8),
                                host_yield=np.full((4, 4), 0.02),
                                storage_mm=np.full((4, 4), 900.0))
        self.assertLess(float(value.max()), aq.PRODUCTIVITY_FLOOR)

    def test_good_rock_with_water_is_productive(self):
        land = np.ones((4, 4), dtype=bool)
        value = aq.productivity(land,
                                permeability=np.full((4, 4), 0.7),
                                host_yield=np.full((4, 4), 1.0),
                                storage_mm=np.full((4, 4), 900.0))
        self.assertGreater(float(value.min()), aq.PRODUCTIVITY_FLOOR)

    def test_productivity_is_zero_off_land(self):
        land = np.zeros((4, 4), dtype=bool)
        self.assertTrue(np.all(aq.productivity(land) == 0.0))

    def test_missing_inputs_fall_back_instead_of_reporting_no_water(self):
        land = np.ones((4, 4), dtype=bool)
        self.assertTrue(np.all(aq.productivity(land) > 0.0))


class BodyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (cls.grid, cls.elevation, cls.land, bedrock, permeability,
         storage, river) = basin_world()
        cls.result = aq.build_aquifers(
            cls.grid, cls.elevation, cls.land,
            permeability=permeability, storage_mm=storage,
            bedrock_id=bedrock, bedrock_index=BEDROCK_INDEX,
            recharge_mm=np.where(cls.land, 60.0, 0.0),
            moisture=np.where(cls.land, 2.0, 0.0),
            surface_water=river, minimum_km2=1000.0)
        cls.bedrock = bedrock

    def test_the_shield_carries_no_aquifer_and_the_basin_does(self):
        region = self.result["aquifer_map"]
        shield = self.bedrock == BEDROCK_INDEX["ancient_shield"]
        basin = self.bedrock == BEDROCK_INDEX["sedimentary_basin"]
        self.assertEqual(int((region[shield] >= 0).sum()), 0)
        self.assertGreater(float((region[basin] >= 0).mean()), 0.9)

    def test_no_aquifer_is_reported_off_land(self):
        self.assertTrue(np.all(self.result["aquifer_map"][~self.land] == -1))

    def test_every_body_reports_the_facts_a_settlement_question_needs(self):
        self.assertGreater(self.result["aquifer_count"], 0)
        for body in self.result["aquifers"]:
            for key in ("id", "area_km2", "centroid", "depth_to_water_m",
                        "saturated_thickness_m", "stored_water_km3",
                        "estimated_well_yield_m3_day", "renewable",
                        "supports_arid_settlement"):
                self.assertIn(key, body, body.get("id"))
            self.assertGreater(body["area_km2"], 0.0)
            self.assertGreaterEqual(body["stored_water_km3"], 0.0)

    def test_bodies_are_reported_largest_first(self):
        areas = [body["area_km2"] for body in self.result["aquifers"]]
        self.assertEqual(areas, sorted(areas, reverse=True))

    def test_a_centroid_stays_inside_the_worlds_coordinates(self):
        for body in self.result["aquifers"]:
            self.assertGreaterEqual(body["centroid"]["latitude_deg"], -90.0)
            self.assertLessEqual(body["centroid"]["latitude_deg"], 90.0)
            self.assertGreaterEqual(body["centroid"]["longitude_deg"], -180.0)
            self.assertLessEqual(body["centroid"]["longitude_deg"], 180.0)

    def test_bodies_under_the_minimum_are_dropped_from_both_list_and_map(self):
        big = aq.build_aquifers(
            self.grid, self.elevation, self.land,
            bedrock_id=self.bedrock, bedrock_index=BEDROCK_INDEX,
            minimum_km2=1.0e12)
        self.assertEqual(big["aquifer_count"], 0)
        self.assertTrue(np.all(big["aquifer_map"] == -1))


class FossilWaterTests(unittest.TestCase):
    """Water without modern recharge is the interesting case."""

    def _build(self, recharge, moisture):
        (grid, elevation, land, bedrock, permeability,
         storage, river) = basin_world()
        return aq.build_aquifers(
            grid, elevation, land, permeability=permeability,
            storage_mm=storage, bedrock_id=bedrock,
            bedrock_index=BEDROCK_INDEX,
            recharge_mm=np.where(land, recharge, 0.0),
            moisture=np.where(land, moisture, 0.0),
            surface_water=river, minimum_km2=1000.0)

    def test_no_recharge_makes_a_body_fossil(self):
        result = self._build(0.0, 0.2)
        self.assertTrue(result["aquifers"])
        for body in result["aquifers"]:
            self.assertFalse(body["renewable"], body["id"])
        self.assertEqual(result["fossil_aquifer_count"],
                         result["aquifer_count"])

    def test_steady_recharge_makes_it_renewable(self):
        result = self._build(400.0, 2.0)
        for body in result["aquifers"]:
            self.assertTrue(body["renewable"], body["id"])
        self.assertEqual(result["fossil_aquifer_count"], 0)

    def test_recharge_is_unknown_rather_than_guessed_when_absent(self):
        (grid, elevation, land, bedrock, permeability,
         storage, river) = basin_world()
        result = aq.build_aquifers(
            grid, elevation, land, permeability=permeability,
            storage_mm=storage, bedrock_id=bedrock,
            bedrock_index=BEDROCK_INDEX, surface_water=river,
            minimum_km2=1000.0)
        for body in result["aquifers"]:
            self.assertIsNone(body["renewable"])
            self.assertIsNone(body["annual_recharge_km3"])


class AridSettlementTests(unittest.TestCase):
    """The verdict the whole layer exists to produce."""

    def _build(self, moisture):
        (grid, elevation, land, bedrock, permeability,
         storage, river) = basin_world()
        return aq.build_aquifers(
            grid, elevation, land, permeability=permeability,
            storage_mm=storage, bedrock_id=bedrock,
            bedrock_index=BEDROCK_INDEX,
            recharge_mm=np.where(land, 60.0, 0.0),
            moisture=np.where(land, moisture, 0.0),
            surface_water=river, minimum_km2=1000.0)

    def test_water_under_desert_is_flagged(self):
        result = self._build(0.2)
        self.assertGreater(result["arid_settlement_aquifer_count"], 0)
        flagged = [b for b in result["aquifers"]
                   if b["supports_arid_settlement"]]
        for body in flagged:
            self.assertGreaterEqual(body["arid_surface_share"],
                                    aq.ARID_SHARE_FOR_VERDICT)
            self.assertGreaterEqual(body["estimated_well_yield_m3_day"],
                                    aq.USEFUL_YIELD_M3_PER_DAY)

    def test_water_under_wet_ground_is_unremarkable(self):
        result = self._build(6.0)
        self.assertEqual(result["arid_settlement_aquifer_count"], 0)

    def test_without_climate_no_verdict_is_asserted(self):
        (grid, elevation, land, bedrock, permeability,
         storage, river) = basin_world()
        result = aq.build_aquifers(
            grid, elevation, land, permeability=permeability,
            storage_mm=storage, bedrock_id=bedrock,
            bedrock_index=BEDROCK_INDEX, surface_water=river,
            minimum_km2=1000.0)
        for body in result["aquifers"]:
            self.assertIsNone(body["arid_surface_share"])
            self.assertFalse(body["supports_arid_settlement"])


def desert_world(moisture=0.2):
    """A desert plateau of sedimentary rock with one depression in it, on a
    111 km grid, and no present recharge or storage."""
    grid = Grid(360, 180, 6371.0)
    rows, cols = np.indices((180, 360))
    elevation = np.full((180, 360), -3000.0)
    plateau = (rows >= 70) & (rows < 110) & (cols >= 100) & (cols < 200)
    # Rising gently away from the depression, so no stretch of it is flat.
    distance = np.hypot(rows - 89, cols - 151)
    elevation[plateau] = 400.0 + 15.0 * distance[plateau]
    elevation[88:91, 150:153] = 20.0             # the depression
    land = elevation > -1000.0
    bedrock = np.where(land, BEDROCK_INDEX["sedimentary_basin"], 0).astype(np.int16)
    permeability = np.where(land, 0.27, 0.0)
    storage = np.zeros(land.shape)
    moisture = np.where(land, moisture, 0.0)
    return grid, elevation, land, bedrock, permeability, storage, moisture


def survey(world, **extra):
    grid, elevation, land, bedrock, permeability, storage, moisture = world
    return aq.build_aquifers(
        grid, elevation, land, permeability=permeability, storage_mm=storage,
        bedrock_id=bedrock, bedrock_index=BEDROCK_INDEX,
        recharge_mm=np.zeros(land.shape), moisture=moisture,
        minimum_km2=1000.0, **extra)


def oases(world, result):
    from world.decision_maps import groundwater_sources
    _g, _e, land, _b, _p, _s, moisture = world
    return groundwater_sources({
        "land": land, "aridity": moisture.astype(np.float32),
        "depth_to_water_m": result["depth_to_water_m"].astype(np.float32),
        "aquifer_thickness_m": result["saturated_thickness_m"].astype(np.float32),
        "salt_pan": np.zeros(land.shape, bool), "is_river": np.zeros(land.shape, bool),
        "lake": np.zeros(land.shape, bool)})


class PluvialStrengthTests(unittest.TestCase):
    def test_the_worlds_ice_age_history_sets_the_wetter_past(self):
        from types import SimpleNamespace as NS
        self.assertEqual(aq.pluvial_strength(NS(glacial_history_strength=1.0,
                                                glacial_max_cooling_c=7.0)), 1.0)
        self.assertEqual(aq.pluvial_strength(NS(glacial_history_strength=0.0,
                                                glacial_max_cooling_c=7.0)), 0.0)
        self.assertEqual(aq.pluvial_strength(NS(glaciation_enabled=False)), 0.0)
        self.assertEqual(aq.pluvial_strength(NS(glacial_history_strength=2.0,
                                                glacial_max_cooling_c=14.0)), 2.0)
        self.assertAlmostEqual(aq.pluvial_strength(NS(glacial_history_strength=1.0,
                                                      glacial_max_cooling_c=3.5)), 0.5)


class FossilWaterTests(unittest.TestCase):
    """Oases from water a wetter past left under the desert."""

    def test_without_a_wetter_past_the_desert_has_no_well(self):
        world = desert_world()
        result = survey(world, pluvial=0.0)
        self.assertFalse(oases(world, result).any())

    def test_a_wetter_past_brings_an_oasis_up_in_the_depression(self):
        world = desert_world()
        result = survey(world, pluvial=1.0)
        found = oases(world, result)
        self.assertTrue(found[88:91, 150:153].any())
        # Sparse: the depression, not the plateau around it.
        self.assertLessEqual(int(found.sum()), 12)
        self.assertGreater(float(result["depth_to_water_m"][89, 190]), 12.0)
        body = result["aquifers"][0]
        self.assertGreater(body["fossil_water_share"], 0.9)
        self.assertIs(body["renewable"], False)
        self.assertEqual(result["past_climate"]["pluvial_strength"], 1.0)

    def test_shield_holds_no_fossil_water(self):
        world = list(desert_world())
        world[3] = np.where(world[2], BEDROCK_INDEX["ancient_shield"], 0).astype(np.int16)
        result = survey(tuple(world), pluvial=1.0)
        self.assertFalse(oases(tuple(world), result).any())

    def test_a_fault_raises_the_head_where_it_cuts_the_aquifer(self):
        world = desert_world()
        fault = np.zeros(world[2].shape)
        fault[70:110, 175] = 1.0
        plain = survey(world, pluvial=1.0)
        faulted = survey(world, pluvial=1.0, fault_intensity=fault)
        self.assertGreater(float(plain["depth_to_water_m"][89, 175]), 12.0)
        self.assertLess(float(faulted["depth_to_water_m"][89, 175]),
                        float(plain["depth_to_water_m"][89, 175]))
        self.assertTrue(oases(world, faulted)[70:110, 174:177].any())
        self.assertFalse(oases(world, plain)[70:110, 174:177].any())
        # The fault lifts the head where it runs, not across the plateau.
        self.assertEqual(float(faulted["depth_to_water_m"][89, 120]),
                         float(plain["depth_to_water_m"][89, 120]))

    def test_wet_ground_keeps_its_table_and_storage_to_the_bit(self):
        grid, elevation, land, bedrock, permeability, storage, river = basin_world()
        kwargs = dict(permeability=permeability, storage_mm=storage, bedrock_id=bedrock,
                      bedrock_index=BEDROCK_INDEX, recharge_mm=np.where(land, 60.0, 0.0),
                      moisture=np.where(land, 1.0, 0.0), surface_water=river,
                      minimum_km2=1000.0)
        before = aq.build_aquifers(grid, elevation, land, **kwargs)
        after = aq.build_aquifers(grid, elevation, land, pluvial=2.0,
                                  fault_intensity=np.ones(land.shape), **kwargs)
        for name in ("depth_to_water_m", "saturated_thickness_m", "aquifer_map"):
            self.assertTrue(np.array_equal(before[name], after[name]), name)
        self.assertFalse(after["past_climate"]["desert_table"])


class GracefulDegradationTests(unittest.TestCase):
    def test_elevation_and_land_alone_still_produce_a_survey(self):
        grid, elevation, land, *_rest = basin_world()
        result = aq.build_aquifers(grid, elevation, land, minimum_km2=1000.0)
        self.assertEqual(result["inputs_used"], [])
        self.assertTrue(np.all(np.isfinite(result["depth_to_water_m"])))

    def test_supplied_inputs_are_named_in_the_report(self):
        (grid, elevation, land, bedrock, permeability,
         storage, _river) = basin_world()
        result = aq.build_aquifers(
            grid, elevation, land, permeability=permeability,
            bedrock_id=bedrock, bedrock_index=BEDROCK_INDEX,
            minimum_km2=1000.0)
        self.assertEqual(result["inputs_used"], ["bedrock", "permeability"])

    def test_a_world_with_no_land_reports_nothing_rather_than_failing(self):
        grid = Grid(60, 30, 6100.0)
        elevation = np.full((30, 60), -1000.0)
        result = aq.build_aquifers(grid, elevation, elevation > 0.0)
        self.assertEqual(result["aquifer_count"], 0)
        self.assertEqual(result["aquifers"], [])


if __name__ == "__main__":
    unittest.main()
