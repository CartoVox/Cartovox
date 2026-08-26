"""Sub-cell shoreline detail on the data maps, and its off switch.

The simulation resolves the shore to about one grid cell. A data map drawn
one pixel per cell therefore has a staircase for a coastline — the shape of
the sampling, not of a coast. Rendering the sheet larger removes the
staircase; a seeded crinkle then puts detail back inside the model's own
tolerance, which is what the atlas has always done.

The rules that matter, and that these tests hold:

* **off by default, and a strict identity when off** — a relief sheet is a
  data product first;
* **declared when on**, so nobody reads a drawn shoreline as a resolved one;
* **deterministic**, so the same world redrawn twice is the same picture;
* **seam-safe**, because a coastline crossing the antimeridian must not
  soften against nothing.
"""

import dataclasses
import unittest

import numpy as np

from world import subcell
from world.config import CONFIG, LIMITS
from world.sphere import Grid


def island_mask(height=60, width=120):
    mask = np.zeros((height, width), dtype=bool)
    mask[20:40, 30:70] = True
    return mask


class DefaultsTests(unittest.TestCase):
    def test_the_feature_is_off_in_a_default_configuration(self):
        self.assertEqual(CONFIG.data_map_detail_scale, 1)
        self.assertEqual(CONFIG.data_map_coast_detail, 0.0)

    def test_both_settings_are_bounded(self):
        self.assertEqual(LIMITS["data_map_detail_scale"], (1, 4))
        self.assertEqual(LIMITS["data_map_coast_detail"], (0.0, 1.0))

    def test_a_mask_is_returned_untouched_when_nothing_is_asked_for(self):
        mask = island_mask()
        result = subcell.crinkled_mask(mask, 1, detail=0.0, seed=7)
        self.assertIs(result.dtype.type, np.bool_)
        self.assertTrue(np.array_equal(result, mask))

    def test_a_sheet_is_returned_untouched_when_nothing_is_asked_for(self):
        grid = Grid(120, 60, 6100.0)
        rgb = np.random.default_rng(3).uniform(0, 255, (60, 120, 3))
        out = subcell.apply_detail(rgb, island_mask(), grid, scale=1,
                                   detail=0.0, seed=7)
        self.assertTrue(np.allclose(out, rgb.astype(np.float32)))


class BlurTests(unittest.TestCase):
    def test_the_blur_wraps_in_longitude(self):
        # PIL treats the map seam as an edge, so a shoreline crossing the
        # antimeridian would soften against nothing and leave a visible join
        # down the middle of the ocean.
        field = np.zeros((10, 20), dtype=np.float32)
        field[5, 0] = 1.0
        blurred = subcell._soft(field, 2.0)
        self.assertGreater(float(blurred[5, -1]), 0.0)

    def test_the_blur_treats_latitude_as_an_edge(self):
        field = np.zeros((10, 20), dtype=np.float32)
        field[0, 10] = 1.0
        blurred = subcell._soft(field, 2.0)
        self.assertEqual(float(blurred[-1, 10]), 0.0)

    def test_a_sub_pixel_radius_is_a_no_op(self):
        field = np.random.default_rng(1).uniform(0, 1, (8, 8)).astype(np.float32)
        self.assertTrue(np.array_equal(subcell._soft(field, 0.4), field))

    def test_the_blur_roughly_conserves_the_mean(self):
        # Only roughly: latitude replicates its edge rows rather than
        # wrapping, which nudges the mean toward whatever is at the poles.
        # That is the intended behaviour, not an error to be tuned away.
        field = np.random.default_rng(2).uniform(0, 1, (20, 40)).astype(np.float32)
        self.assertAlmostEqual(float(subcell._soft(field, 3.0).mean()),
                               float(field.mean()), delta=0.01)

    def test_a_longitude_only_blur_conserves_the_mean_exactly(self):
        row = np.random.default_rng(4).uniform(0, 1, (1, 60)).astype(np.float32)
        self.assertAlmostEqual(float(subcell._soft(row, 3.0).mean()),
                               float(row.mean()), places=5)


class CrinkleTests(unittest.TestCase):
    def test_the_mask_grows_by_exactly_the_requested_scale(self):
        mask = island_mask()
        for scale in (2, 3, 4):
            out = subcell.crinkled_mask(mask, scale, detail=0.2, seed=7)
            self.assertEqual(out.shape,
                             (mask.shape[0] * scale, mask.shape[1] * scale))

    def test_the_same_world_redraws_identically(self):
        mask = island_mask()
        first = subcell.crinkled_mask(mask, 3, detail=0.3, seed=42)
        second = subcell.crinkled_mask(mask, 3, detail=0.3, seed=42)
        self.assertTrue(np.array_equal(first, second))

    def test_a_different_seed_draws_a_different_coast(self):
        mask = island_mask()
        first = subcell.crinkled_mask(mask, 3, detail=0.3, seed=42)
        other = subcell.crinkled_mask(mask, 3, detail=0.3, seed=43)
        self.assertFalse(np.array_equal(first, other))

    def test_separate_streams_do_not_share_a_coastline(self):
        mask = island_mask()
        first = subcell.crinkled_mask(mask, 3, detail=0.3, seed=42, stream=0)
        other = subcell.crinkled_mask(mask, 3, detail=0.3, seed=42, stream=1)
        self.assertFalse(np.array_equal(first, other))

    def test_detail_lands_on_the_shore_and_nowhere_else(self):
        # The interior and the open ocean are not in doubt, and neither
        # should the drawing be.
        mask = island_mask()
        scale = 4
        plain = subcell.crinkled_mask(mask, scale, detail=0.0, seed=7)
        crinkled = subcell.crinkled_mask(mask, scale, detail=0.5, seed=7)
        changed = plain ^ crinkled
        # Deep interior of the island.
        self.assertFalse(changed[25 * scale:35 * scale,
                                 40 * scale:60 * scale].any())
        # Far out to sea.
        self.assertFalse(changed[:10 * scale, :10 * scale].any())
        self.assertTrue(changed.any(), "the crinkle did nothing at all")

    def test_the_island_survives_being_crinkled(self):
        mask = island_mask()
        out = subcell.crinkled_mask(mask, 3, detail=0.45, seed=7)
        # Area is preserved to within the shoreline tolerance, not doubled or
        # dissolved.
        self.assertAlmostEqual(float(out.mean()), float(mask.mean()),
                               delta=0.02)

    def test_a_world_with_no_land_stays_empty(self):
        empty = np.zeros((20, 40), dtype=bool)
        out = subcell.crinkled_mask(empty, 3, detail=0.5, seed=7)
        self.assertFalse(out.any())


class SheetTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid(120, 60, 6100.0)
        self.mask = island_mask()
        # Land green, sea blue: distinguishable after resampling.
        self.rgb = np.where(self.mask[..., None],
                            np.array([120.0, 160.0, 90.0]),
                            np.array([30.0, 60.0, 150.0]))

    def test_the_sheet_grows_by_exactly_the_requested_scale(self):
        out = subcell.apply_detail(self.rgb, self.mask, self.grid, scale=3,
                                   detail=0.2, seed=7)
        self.assertEqual(out.shape, (180, 360, 3))

    def test_land_and_sea_keep_their_own_colours_across_the_new_shore(self):
        # Upsampling a two-colour sheet smears one into the other across the
        # shore, so a crinkle that moved the coast seaward would paint the
        # new land in half-ocean blue.
        out = subcell.apply_detail(self.rgb, self.mask, self.grid, scale=4,
                                   detail=0.4, seed=7)
        blueness = out[..., 2] - out[..., 0]
        # Every pixel is decisively one thing or the other, not a blend.
        ambiguous = np.mean(np.abs(blueness) < 20.0)
        self.assertLess(ambiguous, 0.10)

    def test_the_interior_and_the_open_ocean_keep_their_colours(self):
        out = subcell.apply_detail(self.rgb, self.mask, self.grid, scale=4,
                                   detail=0.4, seed=7)
        self.assertGreater(float(out[120, 200, 1]), float(out[120, 200, 2]))
        self.assertGreater(float(out[20, 20, 2]), float(out[20, 20, 1]))

    def test_the_result_stays_inside_the_colour_range(self):
        out = subcell.apply_detail(self.rgb, self.mask, self.grid, scale=3,
                                   detail=0.5, seed=7)
        self.assertGreaterEqual(float(out.min()), 0.0)
        self.assertLessEqual(float(out.max()), 255.0)


class DeclarationTests(unittest.TestCase):
    def test_a_plain_data_sheet_declares_nothing(self):
        self.assertEqual(subcell.describe(1, 0.0), "")

    def test_a_detailed_sheet_says_what_was_done_and_warns(self):
        note = subcell.describe(4, 0.18)
        self.assertIn("4x grid resolution", note)
        self.assertIn("0.18", note)
        self.assertIn("not resolved coastline", note)

    def test_scale_alone_is_still_declared(self):
        note = subcell.describe(3, 0.0)
        self.assertIn("3x", note)
        self.assertNotIn("sub-cell", note)


class RendererTests(unittest.TestCase):
    """The renderer path, without running a whole simulation."""

    def test_the_hook_is_an_identity_at_default_settings(self):
        from world.render import _detail_sheet
        grid = Grid(120, 60, 6100.0)
        rgb = np.random.default_rng(5).uniform(0, 255, (60, 120, 3))
        out = _detail_sheet(rgb, island_mask(), grid, CONFIG, stream=1)
        self.assertIs(out, rgb)

    def test_the_hook_enlarges_when_asked(self):
        from world.render import _detail_sheet
        grid = Grid(120, 60, 6100.0)
        cfg = dataclasses.replace(CONFIG, data_map_detail_scale=2,
                                  data_map_coast_detail=0.2, seed=11)
        rgb = np.random.default_rng(5).uniform(0, 255, (60, 120, 3))
        out = _detail_sheet(rgb, island_mask(), grid, cfg, stream=1)
        self.assertEqual(out.shape, (120, 240, 3))

    def test_rivers_are_inked_at_the_size_of_the_sheet(self):
        # The overlay used to be built at grid resolution and pasted onto an
        # enlarged sheet, which put every river in the wrong place.
        from pathlib import Path
        source = (Path(__file__).resolve().parent.parent / "world"
                  / "render.py").read_text(encoding="utf-8")
        self.assertIn("target=img.size", source)


if __name__ == "__main__":
    unittest.main()
