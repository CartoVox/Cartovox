"""Banded iron and reef-derived limestone: two deposits made causal.

Iron prospectivity folded banded iron formations into a generic ancient-shield
term, which loses what makes them different — they are a chemical marine
sediment recording the interval when a world's ocean first carried free oxygen,
not weathered rock. Carbonate platforms were derived from a warm-coast rule
gated on a noise field, while the reef layer that actually builds limestone was
already computed one step earlier and ignored.
"""

import dataclasses
import re
import unittest
from pathlib import Path

import numpy as np

from world.biomes import BIOME_INDEX, classify
from world.climate import Climate
from world.config import CONFIG, LIMITS
from world.glaciation import Glaciation
from world.hydrology import Hydrology
from world.resources import (GeologicalResources, RESOURCE_INDEX,
                             RESOURCE_KEYS, RESOURCES)
from world.sphere import Grid
from world.surface import BEDROCK_INDEX, SurfaceGeology
from world.tectonics import Tectonics
from world.tides import Tides


REPO = Path(__file__).resolve().parents[1]


def build_world(**overrides):
    cfg = dataclasses.replace(
        CONFIG, seed=60613, width=180, height=90,
        moisture_iterations=25, current_iterations=60, **overrides)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    tectonics = Tectonics(grid, cfg, np.random.default_rng(cfg.seed))
    elevation = tectonics.run()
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
    surface = SurfaceGeology(grid, cfg, hydrology.elev, land, tectonics,
                             climate, hydrology, biome_id, aridity,
                             glaciation=glacial).run()
    resources = GeologicalResources(grid, cfg, hydrology.elev, land, tectonics,
                                    climate, hydrology, surface,
                                    glaciation=glacial).run()
    return cfg, grid, land, biome_id, surface, resources


class BandedIronTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (cls.cfg, cls.grid, cls.land, cls.biome_id,
         cls.surface, cls.resources) = build_world()

    def test_it_is_its_own_family_not_folded_into_iron(self):
        self.assertIn("banded_iron", RESOURCE_KEYS)
        self.assertIn("iron", RESOURCE_KEYS)
        self.assertNotEqual(RESOURCE_INDEX["banded_iron"],
                            RESOURCE_INDEX["iron"])

    def test_it_selects_for_crust_from_the_oxygenation_window(self):
        # This is the whole claim: the deposit is dated, not merely old.
        potential = self.resources.banded_iron_potential
        age = self.surface.crust_age_myr
        strong = self.land & (potential > 0.35)
        self.assertTrue(strong.any(), "no banded iron formed at all")
        self.assertGreater(float(age[strong].mean()),
                           float(age[self.land].mean()))
        self.assertAlmostEqual(
            float(age[strong].mean()), self.cfg.banded_iron_peak_age_myr,
            delta=self.cfg.banded_iron_window_myr * 1.6)

    def test_a_world_whose_crust_never_met_the_window_has_none(self):
        # The honest answer for a young planet is zero, not a sprinkling.
        for peak, window in ((4400.0, 200.0), (50.0, 60.0)):
            cfg, _grid, land, _b, _s, resources = build_world(
                banded_iron_peak_age_myr=peak, banded_iron_window_myr=window)
            # A Gaussian never reaches exactly zero, so the meaningful bar is
            # the threshold at which a province is mapped at all.
            self.assertLess(
                float(resources.banded_iron_potential[land].max()),
                cfg.resource_min_prospectivity,
                f"peak {peak} should place the window outside this crust")
            self.assertFalse(
                (resources.primary_id[land]
                 == RESOURCE_INDEX["banded_iron"]).any(),
                "no banded iron province should be mapped")

    def test_it_prefers_low_cratonic_ground_over_uplifted_core(self):
        potential = self.resources.banded_iron_potential
        strong = self.land & (potential > 0.35)
        self.assertLess(float(self.surface.elevation[strong].mean()),
                        float(self.surface.elevation[self.land].mean()))

    def test_ordinary_iron_survives_alongside_it(self):
        # Splitting the family must not empty the one it came from.
        self.assertGreater(float(self.resources.iron_potential[self.land].max()),
                           0.3)

    def test_the_window_is_configurable_and_bounded(self):
        self.assertEqual(CONFIG.banded_iron_peak_age_myr, 2500.0)
        self.assertIn("banded_iron_peak_age_myr", LIMITS)
        self.assertIn("banded_iron_window_myr", LIMITS)

    def test_it_is_persisted_and_inspectable(self):
        for path, needle in (
            ("world/override.py", "resource_banded_iron="),
            ("world/cell_inspector.py", '"resource_banded_iron"'),
        ):
            text = (REPO / path).read_text(encoding="utf-8")
            self.assertIn(needle, text, f"{path} does not carry banded iron")
        from world.scientific_export import build_data_dictionary
        exported = build_data_dictionary(
            {"resource_banded_iron": np.ones((2, 4), dtype=np.float32)}, radius_km=6371)
        self.assertIn("resource_banded_iron", exported["fields"])


class ReefLimestoneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (cls.cfg, cls.grid, cls.land, cls.biome_id,
         cls.surface, cls.resources) = build_world()

    def test_carbonate_platforms_sit_within_reach_of_reef_water(self):
        platform = self.surface.bedrock_id == BEDROCK_INDEX["carbonate_platform"]
        self.assertTrue(platform.any(), "no carbonate platform formed")
        reach = self.surface.reef_distance_km[platform]
        self.assertTrue(np.all(np.isfinite(reach)))
        self.assertLess(float(reach.max()), 300.0)

    def test_the_platform_is_derived_from_the_reef_layer_not_a_noise_gate(self):
        source = (REPO / "world" / "surface.py").read_text(encoding="utf-8")
        # The rule is shared with the continent tiles (warm_coast_ground), and
        # the planet's surface pass hands it the reef layer's reach.
        rule = source.split("def warm_coast_ground(")[1].split("\ndef ")[0]
        call = source.split("warm_coast = warm_coast_ground(")[1].split("bedrock[warm_coast]")[0]
        for block in (rule, call):
            self.assertIn("reef_reach", block)
            self.assertNotIn("age_noise", block)

    def test_reef_water_exists_to_derive_it_from(self):
        self.assertIn(BIOME_INDEX["reef"], set(np.unique(self.biome_id)))

    def test_a_world_with_no_reefs_still_classifies_without_error(self):
        # reef_min_temp_c above any sea temperature leaves the layer empty.
        _cfg, _grid, land, _b, surface, _r = build_world(reef_min_temp_c=90.0)
        platform = surface.bedrock_id == BEDROCK_INDEX["carbonate_platform"]
        self.assertFalse(platform.any(),
                         "no reefs must mean no reef-built limestone")


class LegendDriftTests(unittest.TestCase):
    """The browser legend is a hand-written copy of the Python palette."""

    def test_the_resource_legend_matches_the_simulation(self):
        legend = (REPO / "web" / "map-legend.js").read_text(encoding="utf-8")
        block = legend.split("resources: Object.freeze([")[1].split(
            "\n      ]),")[0]
        listed = re.findall(r"'(#[0-9a-fA-F]{6})'", block)
        expected = [f"#{r:02x}{g:02x}{b:02x}" for _k, _n, (r, g, b), _d
                    in RESOURCES[1:]]
        self.assertEqual([value.lower() for value in listed], expected,
                         "web/map-legend.js resource legend has drifted from "
                         "world/resources.py")


if __name__ == "__main__":
    unittest.main()
