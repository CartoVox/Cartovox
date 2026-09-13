"""Wild founder crops, and the few places a farming revolution could start.

CartoVox scored settlement suitability from climate, soil, water and resources.
That is a *score*: it says a place would be good to live. It never said why
agriculture began there rather than in the next valley.

This layer is the cause. The properties that make it a cause rather than a
second score, and that these tests hold:

* a cradle needs a **package** — staple, protein, oil and fibre — not one
  good plant;
* it needs a **mosaic**, because a uniform plain grows one grass superbly and
  never starts anything;
* farming spreads only where its own crops grow;
* and it is **off by default**, because letting it decide would relocate the
  hearths of every world already made.
"""

import dataclasses
import unittest

import numpy as np

from world import domestication as dom
from world.config import CONFIG, apply_dict_overrides
from world.sphere import Grid


def uniform_world(height=60, width=120, **overrides):
    """A pleasant, utterly uniform planet: good for crops, bad for cradles."""
    grid = Grid(width, height, 6100.0)
    land = np.zeros((height, width), dtype=bool)
    land[15:45, 10:110] = True
    fields = {
        "temp_annual": np.full((height, width), 15.0),
        "temp_coldest": np.full((height, width), 4.0),
        "precip_mm": np.full((height, width), 600.0),
        "moisture": np.full((height, width), 1.5),
        "elevation": np.where(land, 200.0, -2000.0),
        "biome_id": np.zeros((height, width), dtype=np.int16),
    }
    fields.update(overrides)
    return grid, land, fields


def varied_world(height=60, width=120):
    """The same planet, but with relief and vegetation variety."""
    grid, land, fields = uniform_world(height, width)
    rng = np.random.default_rng(3)
    elevation = np.where(land, 200.0, -2000.0).astype(float)
    elevation[land] += rng.normal(0.0, 500.0, int(land.sum()))
    elevation[20:30, 30:60] += 900.0
    fields["elevation"] = elevation
    biome = np.zeros((height, width), dtype=np.int16)
    biome[land] = rng.integers(0, 6, int(land.sum()))
    fields["biome_id"] = biome
    return grid, land, fields


class CropTests(unittest.TestCase):
    def test_every_crop_declares_a_complete_envelope(self):
        for crop in dom.CROPS:
            for key in ("id", "name", "role", "note", "temp_annual",
                        "temp_coldest", "precip_mm", "moisture",
                        "elevation_m", "wants_dry_summer"):
                self.assertIn(key, crop, crop.get("id"))
            for key in ("temp_annual", "temp_coldest", "precip_mm",
                        "moisture", "elevation_m"):
                low, high = crop[key]
                self.assertLess(low, high, f"{crop['id']}.{key}")

    def test_crop_identifiers_are_unique(self):
        identifiers = [crop["id"] for crop in dom.CROPS]
        self.assertEqual(len(identifiers), len(set(identifiers)))

    def test_the_inventory_covers_every_role_a_package_needs(self):
        roles = {crop["role"] for crop in dom.CROPS}
        self.assertGreaterEqual(len(roles), dom.MIN_ROLES)
        self.assertIn("staple", roles)
        self.assertIn("protein", roles)

    def test_a_band_is_one_inside_and_zero_well_outside(self):
        band = dom._band(np.array([5.0, 50.0, 11.0]), 0.0, 10.0, 2.0)
        self.assertEqual(float(band[0]), 1.0)      # comfortably inside
        self.assertEqual(float(band[1]), 0.0)      # far outside
        self.assertGreater(float(band[2]), 0.0)    # in the soft margin
        self.assertLess(float(band[2]), 1.0)


class EnvelopeTests(unittest.TestCase):
    def test_a_crop_grows_inside_its_range_and_not_outside_it(self):
        crop = dom.CROPS[dom.CROP_INDEX["highland_tuber"]]
        land = np.ones((4, 4), dtype=bool)
        inside = dom.crop_envelope(
            crop, land=land, temp_annual=np.full((4, 4), 8.0),
            elevation=np.full((4, 4), 2500.0))
        outside = dom.crop_envelope(
            crop, land=land, temp_annual=np.full((4, 4), 30.0),
            elevation=np.full((4, 4), 20.0))
        self.assertGreater(float(inside.min()), 0.5)
        self.assertEqual(float(outside.max()), 0.0)

    def test_nothing_grows_in_the_sea(self):
        crop = dom.CROPS[0]
        land = np.zeros((4, 4), dtype=bool)
        envelope = dom.crop_envelope(crop, land=land,
                                     temp_annual=np.full((4, 4), 14.0))
        self.assertEqual(float(envelope.max()), 0.0)

    def test_a_world_missing_a_field_still_gets_an_answer(self):
        # A world older than the soil model should not report a planet with
        # no plants on it.
        crop = dom.CROPS[0]
        land = np.ones((4, 4), dtype=bool)
        envelope = dom.crop_envelope(crop, land=land)
        self.assertTrue(np.all(envelope > 0.0))

    def test_only_a_winter_rain_crop_cares_about_a_dry_summer(self):
        land = np.ones((4, 4), dtype=bool)
        dry = np.ones((4, 4))
        wet = np.zeros((4, 4))
        winter = dom.CROPS[dom.CROP_INDEX["winter_cereal"]]
        summer = dom.CROPS[dom.CROP_INDEX["summer_cereal"]]
        self.assertGreater(
            float(dom.crop_envelope(winter, land=land, summer_dryness=dry).max()),
            float(dom.crop_envelope(winter, land=land, summer_dryness=wet).max()))
        self.assertEqual(
            float(dom.crop_envelope(summer, land=land, summer_dryness=dry).max()),
            float(dom.crop_envelope(summer, land=land, summer_dryness=wet).max()))


class MosaicTests(unittest.TestCase):
    def test_a_uniform_plain_has_no_mosaic(self):
        grid, land, fields = uniform_world()
        mosaic = dom.habitat_mosaic(grid, land, fields["elevation"],
                                    fields["biome_id"])
        self.assertLess(float(mosaic[land].mean()), 0.15)

    def test_varied_ground_does(self):
        grid, land, fields = varied_world()
        mosaic = dom.habitat_mosaic(grid, land, fields["elevation"],
                                    fields["biome_id"])
        self.assertGreater(float(mosaic[land].mean()), 0.3)

    def test_the_mosaic_is_zero_at_sea(self):
        grid, land, fields = varied_world()
        mosaic = dom.habitat_mosaic(grid, land, fields["elevation"],
                                    fields["biome_id"])
        self.assertEqual(float(mosaic[~land].max()), 0.0)


class CradleTests(unittest.TestCase):
    def test_a_perfect_but_uniform_planet_starts_nothing(self):
        # This is the whole point of the mosaic term. The land is ideal for
        # crops everywhere and agriculture still has no reason to begin.
        grid, land, fields = uniform_world()
        result = dom.build_domestication(grid, land, **fields)
        self.assertEqual(result["centre_count"], 0)
        self.assertEqual(result["farmed_land_share"], 0.0)

    def test_varied_ground_produces_a_small_number_of_cradles(self):
        grid, land, fields = varied_world()
        result = dom.build_domestication(grid, land, **fields)
        self.assertGreater(result["centre_count"], 0)
        self.assertLessEqual(result["centre_count"], dom.MAX_CENTRES)

    def test_every_cradle_carries_a_full_package(self):
        grid, land, fields = varied_world()
        result = dom.build_domestication(grid, land, **fields)
        for centre in result["centres"]:
            self.assertGreaterEqual(len(centre["founder_crops"]),
                                    dom.MIN_STANDS)
            self.assertGreaterEqual(len(centre["roles"]), dom.MIN_ROLES)
            self.assertGreaterEqual(centre["habitat_mosaic"], dom.MIN_MOSAIC)

    def test_cradles_are_kept_apart(self):
        grid, land, fields = varied_world()
        result = dom.build_domestication(grid, land, **fields)
        centres = result["centres"]
        for index, first in enumerate(centres):
            for second in centres[index + 1:]:
                separation = dom._great_circle_km(
                    grid, first["row"], first["column"])[
                        second["row"], second["column"]]
                self.assertGreaterEqual(float(separation),
                                        dom.CENTRE_SEPARATION_KM * 0.99)

    def test_farming_never_reaches_where_the_package_cannot_grow(self):
        grid, land, fields = varied_world()
        result = dom.build_domestication(grid, land, **fields)
        self.assertTrue(np.all(result["farming_origin"][~land] == -1))
        self.assertFalse(result["farmed"][~land].any())

    def test_a_world_with_no_land_reports_nothing_rather_than_failing(self):
        grid = Grid(60, 30, 6100.0)
        land = np.zeros((30, 60), dtype=bool)
        result = dom.build_domestication(grid, land)
        self.assertEqual(result["centre_count"], 0)

    def test_the_summary_carries_no_rasters(self):
        grid, land, fields = varied_world()
        summary = dom.summarise(dom.build_domestication(grid, land, **fields))
        for value in summary.values():
            self.assertNotIsInstance(value, np.ndarray)


class DistanceTests(unittest.TestCase):
    def test_the_closed_form_matches_a_flood_fill(self):
        # Distance to a set needs jump flooding; distance to a single point
        # does not, and one flood per cradle cost twelve seconds.
        from world.sphere import jump_flood_distance
        grid = Grid(90, 45, 6100.0)
        seed = np.zeros((45, 90), dtype=bool)
        seed[20, 40] = True
        flooded, _labels = jump_flood_distance(grid, seed)
        closed = dom._great_circle_km(grid, 20, 40)
        # Jump flooding walks the grid, so it slightly overstates a diagonal.
        self.assertLess(float(np.abs(flooded - closed).mean()),
                        grid.radius_km * 0.06)
        self.assertAlmostEqual(float(closed[20, 40]), 0.0, places=6)


class OptInTests(unittest.TestCase):
    """Off by default, because turning it on moves everybody's cities."""

    def test_the_flag_is_off_in_a_default_configuration(self):
        self.assertFalse(CONFIG.use_domestication_hearths)

    def test_the_flag_is_hidden_from_the_studio_sliders(self):
        from world.config import _HIDDEN_IN_STUDIO
        self.assertIn("use_domestication_hearths", _HIDDEN_IN_STUDIO)

    def test_an_explicit_author_override_reaches_the_engine(self):
        cfg = apply_dict_overrides(
            CONFIG, {"use_domestication_hearths": True})
        self.assertTrue(cfg.use_domestication_hearths)

    def test_civilisation_ignores_the_layer_unless_asked(self):
        from world.civilization import Civilization
        import inspect
        source = inspect.getsource(Civilization.score)
        self.assertIn("use_domestication_hearths", source)
        self.assertIn("self.farming is not None", source)

    def test_farming_potential_gates_but_never_forbids(self):
        # Ground with no wild package is much poorer, not impossible: there
        # is more to living somewhere than sowing it.
        grid, land, fields = varied_world()
        result = dom.build_domestication(grid, land, **fields)
        potential = result["farming_potential"]
        self.assertGreaterEqual(float(potential.min()), 0.0)
        self.assertLessEqual(float(potential.max()), 1.0)
        gate = 0.28 + 0.72 * np.clip(potential, 0.0, 1.0)
        self.assertGreater(float(gate.min()), 0.0)


if __name__ == "__main__":
    unittest.main()
