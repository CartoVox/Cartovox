"""When "Explain this cell" has a next step for its rainfall.

The rainfall explanation credits rain only to the sea's supply along the
upwind path, so rain recycled from land, or moisture the solver's tracers
could not follow, stays in its residual. When that residual is large and the
saved source tracers account for it, the inspector says which in plain words
and links the moisture provenance map. These tests hold the thresholds where
world/climate_explain.py says they are and why, and prove the note appears
only when the numbers say something notable.
"""

import json
import math
import unittest

import numpy as np

from world import climate_explain as ce
from tests.test_climate_explain import synthetic_fields


class ThresholdTests(unittest.TestCase):
    """rain_source_note(rain, surplus, recycled, unresolved), all mm/year."""

    def test_the_thresholds_are_the_documented_ones(self):
        self.assertEqual(ce.RAIN_SURPLUS_SHARE, 0.25)
        self.assertEqual(ce.RAIN_SURPLUS_FLOOR_MM, 100.0)
        self.assertEqual(ce.RECYCLED_SHARE_NOTABLE, 0.5)
        # The World health check's own "rain with an unresolved source" bar.
        self.assertEqual(ce.UNRESOLVED_SHARE_NOTABLE, 0.15)

    def test_a_mostly_recycled_surplus_is_explained(self):
        note = ce.rain_source_note(2000.0, 800.0, 1280.0, 0.0)
        self.assertEqual([row["source"] for row in note["reasons"]], ["recycled"])
        self.assertEqual(note["reasons"][0]["share"], 0.64)
        self.assertEqual(note["view"], "moisture_provenance")
        self.assertEqual(note["variant"], "recycled")
        json.dumps(note)

    def test_a_surplus_under_a_quarter_of_the_rain_is_not_notable(self):
        self.assertIsNone(ce.rain_source_note(2000.0, 499.0, 1600.0, 0.0))
        self.assertIsNotNone(ce.rain_source_note(2000.0, 500.0, 1600.0, 0.0))

    def test_a_desert_needs_the_floor_as_well(self):
        # A quarter of 200 mm is 50 mm: not a difference worth a next step.
        self.assertIsNone(ce.rain_source_note(200.0, 99.0, 180.0, 0.0))
        self.assertIsNotNone(ce.rain_source_note(200.0, 100.0, 180.0, 0.0))

    def test_a_drier_than_expected_cell_has_nothing_to_add(self):
        # Recycling explains extra rain, never missing rain.
        self.assertIsNone(ce.rain_source_note(2000.0, -900.0, 1600.0, 600.0))

    def test_recycling_must_be_most_of_the_rain(self):
        self.assertIsNone(ce.rain_source_note(2000.0, 900.0, 998.0, 0.0))
        self.assertIsNotNone(ce.rain_source_note(2000.0, 900.0, 1000.0, 0.0))

    def test_an_unresolved_share_is_said_at_the_health_check_bar(self):
        self.assertIsNone(ce.rain_source_note(2000.0, 900.0, 200.0, 298.0))
        note = ce.rain_source_note(2000.0, 900.0, 200.0, 300.0)
        self.assertEqual([row["source"] for row in note["reasons"]], ["unresolved"])
        self.assertEqual(note["variant"], "unresolved")

    def test_both_reasons_are_said_with_recycling_first(self):
        note = ce.rain_source_note(2000.0, 900.0, 1200.0, 400.0)
        self.assertEqual([row["source"] for row in note["reasons"]],
                         ["recycled", "unresolved"])
        self.assertEqual(note["variant"], "recycled")

    def test_an_ocean_fed_surplus_is_left_to_the_residual(self):
        self.assertIsNone(ce.rain_source_note(2000.0, 900.0, 300.0, 50.0))

    def test_missing_or_broken_numbers_say_nothing(self):
        self.assertIsNone(ce.rain_source_note(2000.0, 900.0, None, 0.0))
        self.assertIsNone(ce.rain_source_note(2000.0, math.nan, 1500.0, 0.0))
        self.assertIsNone(ce.rain_source_note(math.inf, 900.0, 1500.0, 0.0))


class ExplainCellTests(unittest.TestCase):
    """The note rides on explain_cell's rainfall block, from saved tracers."""

    #: A wet inland patch the fetch-and-terrain fit cannot reproduce.
    PATCH = (slice(40, 45), slice(35, 46))

    @staticmethod
    def _cell(row, col, height=60, width=120):
        return (90.0 - (row + 0.5) * 180.0 / height,
                -180.0 + (col + 0.5) * 360.0 / width)

    def _world(self, tmp, with_sources=True):
        fields = synthetic_fields()
        fields["precip_annual"][self.PATCH] = 3000.0
        if with_sources:
            rain = fields["precip_annual"]
            fields["precip_recycled_source_mm"] = np.where(
                fields["land"], 0.7 * rain, 0.0)
            fields["precip_unresolved_source_mm"] = np.zeros_like(rain)
            fields["precip_ocean_source_mm"] = rain - fields["precip_recycled_source_mm"]
        np.savez_compressed(f"{tmp}/world_data.npz", **fields)
        with open(f"{tmp}/world_config.json", "w", encoding="utf-8") as handle:
            json.dump({"radius_km": 6100.0, "lapse_rate_c_per_km": 6.2,
                       "axial_tilt_deg": 23.4}, handle)
        return tmp

    def test_a_wet_recycled_patch_offers_the_trace(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            world = self._world(tmp)
            rain = ce.explain_cell(world, *self._cell(42, 40))["precipitation"]
            self.assertGreaterEqual(rain["unexplained"], 0.25 * rain["value"])
            note = rain["source_note"]
            self.assertEqual(note["reasons"][0]["source"], "recycled")
            self.assertAlmostEqual(note["reasons"][0]["share"], 0.7, places=2)
            # The same tracer share on ordinary ground: nothing notable.
            plain = ce.explain_cell(world, *self._cell(22, 92))["precipitation"]
            self.assertLess(plain["unexplained"], 0.25 * plain["value"])
            self.assertNotIn("source_note", plain)

    def test_a_world_saved_without_tracers_has_no_note(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            world = self._world(tmp, with_sources=False)
            rain = ce.explain_cell(world, *self._cell(42, 40))["precipitation"]
            self.assertNotIn("source_note", rain)


if __name__ == "__main__":
    unittest.main()
