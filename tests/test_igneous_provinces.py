"""Large igneous provinces: the plume head that precedes a hotspot chain.

A hotspot track is the tail of a mantle plume. The head arrives first and far
larger, and leaves flood basalt rather than a volcano — the Deccan and Siberian
Traps. CartoVox modelled the tail and not the head, which meant it had no way to
express the single most narratively loaded geology there is.
"""

import dataclasses
import unittest

import numpy as np

from world.config import CONFIG, LIMITS
from world.sphere import Grid
from world.surface import BEDROCK_INDEX, BEDROCK_NAMES, BEDROCKS
from world.tectonics import Tectonics


def build(seed=60613, **overrides):
    cfg = dataclasses.replace(CONFIG, seed=seed, width=240, height=120,
                              **overrides)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    elevation = tectonics.run()
    return cfg, grid, tectonics, elevation


class PlacementTests(unittest.TestCase):
    def test_provinces_are_generated_and_recorded(self):
        cfg, _grid, tectonics, _elev = build()
        self.assertEqual(len(tectonics.igneous_provinces),
                         cfg.n_igneous_provinces)
        for province in tectonics.igneous_provinces:
            self.assertGreater(province["radius_km"], 0.0)
            self.assertGreater(province["thickness_m"], 0.0)
            self.assertTrue(-90.0 <= province["lat"] <= 90.0)
            self.assertTrue(-180.0 <= province["lon"] <= 180.0)

    def test_a_province_sits_at_the_old_end_of_a_hotspot_track(self):
        # The head arrives where the plate was when the plume struck, which is
        # the far end of the chain the tail has been writing ever since.
        _cfg, _grid, tectonics, _elev = build()
        tails = [np.asarray(hotspot["chain"][-1][0])
                 for hotspot in tectonics.hotspots if hotspot.get("chain")]
        for province in tectonics.igneous_provinces:
            centre = np.asarray(province["xyz"])
            self.assertTrue(
                any(np.allclose(centre, tail) for tail in tails),
                "a province must coincide with a hotspot chain's oldest link")

    def test_two_provinces_do_not_stack_on_the_same_ground(self):
        for seed in (60613, 9001, 4242):
            _cfg, _grid, tectonics, _elev = build(seed=seed)
            points = [np.asarray(p["xyz"]) for p in tectonics.igneous_provinces]
            for index, first in enumerate(points):
                for second in points[index + 1:]:
                    separation = np.rad2deg(np.arccos(
                        np.clip(np.dot(first, second), -1.0, 1.0)))
                    self.assertGreater(separation, 20.0,
                                       f"seed {seed}: provinces overlap")

    def test_they_are_deterministic_for_a_seed(self):
        first = build()[2].igneous_provinces
        again = build()[2].igneous_provinces
        self.assertEqual([row["lat"] for row in first],
                         [row["lat"] for row in again])

    def test_turning_them_off_leaves_no_trace(self):
        _cfg, grid, tectonics, _elev = build(n_igneous_provinces=0)
        self.assertEqual(tectonics.igneous_provinces, [])

    def test_they_cover_a_geologically_plausible_area(self):
        _cfg, grid, tectonics, _elev = build()
        area = grid.cell_area_km2
        covered = tectonics.igneous_province_intensity > 0.35
        share = float(area[covered].sum() / grid.total_area_km2)
        # Earth's preserved traps are a fraction of a percent of the surface;
        # a couple of percent is generous but not absurd for a young world.
        self.assertGreater(share, 0.001)
        self.assertLess(share, 0.06)

    def test_the_count_is_bounded(self):
        self.assertEqual(LIMITS["n_igneous_provinces"], (0, 12))

    def test_a_seam_shift_moves_the_recorded_province_with_its_basalt(self):
        # The world is recentred on a seam after tectonics; the province's
        # published place used to stay behind while its raster moved.
        from world.sphere import recenter_fields
        _cfg, grid, tectonics, _elev = build()
        shift = grid.w // 5
        recenter_fields(tectonics, shift, grid.h, grid.w)
        intensity = tectonics.igneous_province_intensity
        for province in tectonics.igneous_provinces:
            row = int((90.0 - province["lat"]) / 180.0 * grid.h)
            col = int((province["lon"] + 180.0) / 360.0 * grid.w) % grid.w
            self.assertGreater(float(intensity[min(row, grid.h - 1), col]), 0.2)
            lat = np.degrees(np.arcsin(province["xyz"][2]))
            lon = np.degrees(np.arctan2(province["xyz"][1], province["xyz"][0]))
            self.assertAlmostEqual(lat, province["lat"], places=6)
            self.assertAlmostEqual((lon - province["lon"] + 180.0) % 360.0 - 180.0,
                                   0.0, places=6)


class BedrockTests(unittest.TestCase):
    """A trap buries what it lands on, and weathers to unusual ground."""

    @classmethod
    def setUpClass(cls):
        from world.biomes import classify
        from world.climate import Climate
        from world.glaciation import Glaciation
        from world.hydrology import Hydrology
        from world.surface import SurfaceGeology
        from world.tides import Tides

        cfg, grid, tectonics, elevation = build(
            moisture_iterations=30, current_iterations=80)
        land = tectonics.land
        climate = Climate(grid, cfg, elevation, land).run()
        glacial = Glaciation(grid, cfg, elevation, land, climate,
                             tectonics=tectonics).run()
        # The troughs the outlet glaciers cut below the sea are sea, as
        # world/override.py hands them to the hydrology.
        land = land & ~glacial.fjord_sea
        hydrology = Hydrology(grid, cfg, glacial.elevation, land,
                              climate.precip_annual, climate.temp_annual,
                              climate=climate, glaciation=glacial,
                              tectonics=tectonics)
        hydrology.land = land
        hydrology.run()
        hydrology.tides = Tides(grid, cfg, hydrology.elev, land,
                                orbital_state=climate.orbital_state).run()
        biome_id, _canopy, aridity = classify(
            grid, cfg, hydrology.elev, land, climate, hydrology)
        cls.surface = SurfaceGeology(
            grid, cfg, hydrology.elev, land, tectonics, climate, hydrology,
            biome_id, aridity, glaciation=glacial).run()
        cls.grid, cls.land = grid, land

    def test_flood_basalt_is_a_bedrock_class(self):
        self.assertIn("flood_basalt", BEDROCK_INDEX)
        self.assertEqual(len(BEDROCK_NAMES), len(BEDROCKS))

    def test_a_province_appears_on_the_bedrock_map(self):
        area = self.grid.cell_area_km2
        trap = self.surface.bedrock_id == BEDROCK_INDEX["flood_basalt"]
        share = float(area[self.land & trap].sum() / area[self.land].sum())
        self.assertGreater(share, 0.002)
        self.assertLess(share, 0.20)

    def test_basalt_weathers_to_unusually_fertile_ground(self):
        # The Deccan's black cotton soil is the reference: a trap should be
        # richer than the land average, not merely different.
        trap = self.surface.bedrock_id == BEDROCK_INDEX["flood_basalt"]
        self.assertTrue(trap.any())
        self.assertGreater(float(self.surface.fertility[trap].mean()),
                           float(self.surface.fertility[self.land].mean()))

    def test_every_bedrock_class_has_a_parent_richness(self):
        # The old positional literal had exactly as many entries as classes,
        # so adding one turned a lookup into a crash.
        source = (__import__("pathlib").Path(__file__).resolve().parents[1]
                  / "world" / "surface.py").read_text(encoding="utf-8")
        block = source.split("parent_richness = ")[1].split("parent =")[0]
        for key, *_rest in BEDROCKS:
            self.assertIn(f'"{key}"', block, f"{key} has no parent richness")


if __name__ == "__main__":
    unittest.main()
