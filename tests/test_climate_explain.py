"""Why is the climate here what it is?

CartoVox shows a temperature map, a rainfall map and a wind map and leaves the
author to infer the model connecting them. The commonest question after seeing
it was some form of *why is it like that there*, which a map cannot answer: a
map shows a value and the question is about a cause.

The answer here is a decomposition, and what makes a decomposition
trustworthy rather than a story is testable:

* every attribution plus the residual sums exactly to the departure;
* what the causes fail to explain is reported, not folded into the largest
  term, and a fit worse than useless is allowed to say so;
* where the physics is known — the lapse rate the simulation itself applied —
  it is charged rather than guessed at;
* a term may not be fitted against its own physics: orographic lift that
  reduces rainfall is a mislabel, not a finding.
"""

import math
import unittest

import numpy as np

from world import climate_explain as ce


def synthetic_fields(height=60, width=120):
    """A planet with an ocean, a coastal plain and a range inland."""
    elevation = np.full((height, width), -2000.0)
    elevation[20:45, 30:100] = 150.0
    elevation[25:38, 60:85] = 2600.0
    land = elevation > 0.0
    latitude = np.linspace(90, -90, height)[:, None]
    # Temperature falls with latitude and with height, as the model does.
    temperature = (28.0 - 0.5 * np.abs(latitude) + np.zeros((1, width))
                   - np.maximum(elevation, 0.0) / 1000.0 * 6.2)
    precipitation = np.full((height, width), 800.0)
    precipitation[25:38, 60:85] = 120.0
    return {
        "elevation": elevation,
        "land": land,
        "temp_annual": temperature,
        "temp_warmest": temperature + 8.0,
        "temp_coldest": temperature - 8.0,
        "precip_annual": precipitation,
        "wind_u": np.full((height, width), 9.0),
        "wind_v": np.zeros((height, width)),
        "sst_anomaly": np.zeros((height, width)),
    }


class ZonalMeanTests(unittest.TestCase):
    def test_a_masked_mean_ignores_the_sea(self):
        # Averaging land with sea left every land departure carrying an
        # offset of several degrees that had nothing to do with the place.
        field = np.array([[0.0, 0.0, 10.0, 10.0]])
        mask = np.array([[False, False, True, True]])
        self.assertTrue(np.allclose(ce._zonal_mean(field), 5.0))
        self.assertTrue(np.allclose(ce._zonal_mean(field, mask), 10.0))

    def test_a_row_with_no_land_falls_back_to_its_plain_mean(self):
        field = np.array([[2.0, 4.0]])
        mask = np.array([[False, False]])
        self.assertTrue(np.allclose(ce._zonal_mean(field, mask), 3.0))


class UpwindTests(unittest.TestCase):
    def test_the_trace_follows_the_wind_backwards(self):
        fields = synthetic_fields()
        upwind = ce.upwind_fields(fields, 6100.0)
        self.assertIn("ocean_fetch_share", upwind)
        for key in ("ocean_fetch_share", "net_climb_m", "barrier_above_m"):
            self.assertEqual(upwind[key].shape, fields["elevation"].shape)
        self.assertTrue(np.all(upwind["ocean_fetch_share"] >= 0.0))
        self.assertTrue(np.all(upwind["ocean_fetch_share"] <= 1.0))
        self.assertTrue(np.all(upwind["barrier_above_m"] >= 0.0))

    def test_a_world_with_no_wind_traces_nothing(self):
        fields = synthetic_fields()
        del fields["wind_u"]
        self.assertEqual(ce.upwind_fields(fields, 6100.0), {})

    def test_the_lee_of_a_range_records_the_barrier_it_crossed(self):
        # Wind blows west to east, so cells east of the range are downwind.
        # On this coarse fixture a column is 319 km, so a 900 km reach sees
        # about three cells — the lee has to be sampled next to the range,
        # not far out on the plain.
        fields = synthetic_fields()
        upwind = ce.upwind_fields(fields, 6100.0)
        lee = float(upwind["barrier_above_m"][31, 86])
        open_plain = float(upwind["barrier_above_m"][22, 40])
        self.assertGreater(lee, 2000.0)
        self.assertEqual(open_plain, 0.0)
        # And the air descended to get there, which is what dries a lee.
        self.assertLess(float(upwind["net_climb_m"][31, 86]), -2000.0)


class FitTests(unittest.TestCase):
    def _predictors(self, count=400, seed=1):
        rng = np.random.default_rng(seed)
        a = rng.normal(0.0, 1.0, (1, count))
        b = rng.normal(0.0, 1.0, (1, count))
        return a, b

    def test_a_perfect_relationship_is_recovered(self):
        a, b = self._predictors()
        target = 3.0 * a - 2.0 * b
        mask = np.ones(a.shape, dtype=bool)
        fit = ce.fit_response(target, {"a": a, "b": b}, mask)
        self.assertAlmostEqual(fit["coefficients"]["a"], 3.0, places=6)
        self.assertAlmostEqual(fit["coefficients"]["b"], -2.0, places=6)
        self.assertAlmostEqual(fit["r_squared"], 1.0, places=6)

    def test_an_intercept_absorbs_a_systematic_offset(self):
        # Without one, the offset was forced onto whichever predictor
        # correlated with it least badly — a 0.2-wide term took a coefficient
        # of 21.8 and the r-squared came out at minus three.
        a, b = self._predictors()
        target = 3.0 * a + 40.0
        mask = np.ones(a.shape, dtype=bool)
        fit = ce.fit_response(target, {"a": a, "b": b}, mask)
        self.assertAlmostEqual(fit["coefficients"]["a"], 3.0, places=6)
        self.assertAlmostEqual(fit["offset"], 40.0, places=6)
        self.assertGreater(fit["r_squared"], 0.99)

    def test_a_useless_fit_is_allowed_to_report_itself(self):
        rng = np.random.default_rng(5)
        target = rng.normal(0.0, 1.0, (1, 300))
        junk = rng.normal(0.0, 1.0, (1, 300))
        mask = np.ones(target.shape, dtype=bool)
        fit = ce.fit_response(target, {"junk": junk}, mask)
        self.assertLess(fit["r_squared"], 0.2)

    def test_a_predictor_fitted_against_its_own_physics_is_dropped(self):
        # Orographic lift that reduces rainfall is a mislabel, not a finding.
        a, _b = self._predictors()
        target = -5.0 * a
        mask = np.ones(a.shape, dtype=bool)
        fit = ce.fit_response(target, {"orographic lift": a}, mask,
                              signs={"orographic lift": +1})
        self.assertIn("orographic lift", fit["dropped"])
        self.assertNotIn("orographic lift", fit["coefficients"])

    def test_a_correctly_signed_predictor_survives(self):
        a, _b = self._predictors()
        mask = np.ones(a.shape, dtype=bool)
        fit = ce.fit_response(5.0 * a, {"orographic lift": a}, mask,
                              signs={"orographic lift": +1})
        self.assertEqual(fit["dropped"], [])
        self.assertAlmostEqual(fit["coefficients"]["orographic lift"], 5.0,
                               places=6)

    def test_too_few_samples_declines_rather_than_inventing_a_model(self):
        a = np.zeros((1, 10))
        fit = ce.fit_response(a, {"a": a}, np.ones(a.shape, dtype=bool))
        self.assertFalse(fit["available"])

    def test_known_physics_counts_toward_the_total_but_is_not_fitted(self):
        a, _b = self._predictors()
        known = 2.0 * a
        fit = ce.fit_response(np.zeros(a.shape), {"a": a * 0.0}, a * 0 + 1 > 0,
                              known=known)
        # Everything is explained by the known part alone.
        self.assertGreater(fit["r_squared"], 0.99)


class DecompositionTests(unittest.TestCase):
    """The property that makes it a decomposition rather than a story."""

    def test_every_attribution_plus_the_residual_equals_the_departure(self):
        block = ce._departure_block(
            10.0, 4.0, [ce._term("a", 3.0, "C", ""),
                        ce._term("b", -1.0, "C", "")], "C", "x")
        self.assertEqual(block["departure"], 6.0)
        self.assertEqual(block["unexplained"], 4.0)
        self.assertTrue(block["closes"])

    def test_a_block_with_no_attribution_puts_everything_in_the_residual(self):
        block = ce._departure_block(10.0, 4.0, [], "C", "x")
        self.assertEqual(block["unexplained"], 6.0)
        self.assertTrue(block["closes"])


class WorldTests(unittest.TestCase):
    """Against a synthetic world whose physics is known by construction."""

    @classmethod
    def setUpClass(cls):
        import json
        import tempfile
        cls.tmp = tempfile.TemporaryDirectory()
        cls.world = cls.tmp.name
        fields = synthetic_fields()
        np.savez_compressed(f"{cls.world}/world_data.npz", **fields)
        with open(f"{cls.world}/world_config.json", "w", encoding="utf-8") as f:
            json.dump({"radius_km": 6100.0, "lapse_rate_c_per_km": 6.2,
                       "axial_tilt_deg": 23.4}, f)
        cls.model = ce.build_model(cls.world)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_lapse_rate_is_charged_not_guessed(self):
        fixed = self.model["models"]["temperature"]["fixed"]
        self.assertAlmostEqual(fixed["elevation"], -0.0062, places=6)

    def test_a_world_built_on_a_lapse_rate_is_explained_by_it(self):
        # This synthetic world's temperature *is* latitude plus lapse, so the
        # decomposition should account for nearly all of it.
        self.assertGreater(
            self.model["models"]["temperature"]["r_squared"], 0.95)

    def test_every_block_closes_on_a_real_cell(self):
        result = ce.explain_cell(self.world, 20.0, 0.0, model=self.model)
        blocks = [result[key] for key in
                  ("temperature", "precipitation", "seasonality")
                  if key in result]
        self.assertTrue(blocks)
        for block in blocks:
            self.assertTrue(block["closes"], block["label"])
            total = sum(term["effect"] for term in block["attribution"])
            self.assertAlmostEqual(total + block["unexplained"],
                                   block["departure"], places=2)

    def test_the_high_range_is_charged_for_its_altitude(self):
        result = ce.explain_cell(self.world, 90 - (31 + 0.5) * 3.0,
                                 -180 + (70 + 0.5) * 3.0, model=self.model)
        elevation_terms = [term for term in result["temperature"]["attribution"]
                           if term["cause"] == "elevation"]
        self.assertTrue(elevation_terms)
        self.assertLess(elevation_terms[0]["effect"], 0.0)

    def test_a_land_cell_says_what_would_make_it_wetter_drier_warmer_or_colder(self):
        result = ce.explain_cell(self.world, 90 - (31 + 0.5) * 3.0,
                                 -180 + (70 + 0.5) * 3.0, model=self.model)
        levers = result["levers"]
        self.assertEqual(set(levers), {"wetter", "drier", "warmer", "colder"})
        for kind, rows in levers.items():
            self.assertTrue(rows, kind)
            self.assertTrue(all(row["tool"] in ("sculpt", "climate") for row in rows))
        # Raising the ground is charged at the world's own lapse rate.
        colder = [str(row["text"]) for row in levers["colder"] if row["tool"] == "sculpt"]
        self.assertIn("about 3.1 C colder", colder[0])
        # A high cell can be warmed by lowering it.
        self.assertTrue(any(row["tool"] == "sculpt" for row in levers["warmer"]))

    def test_a_result_is_json_safe_and_says_how_it_was_made(self):
        import json
        result = ce.explain_cell(self.world, 20.0, 0.0, model=self.model)
        json.dumps(result)
        self.assertIn("diagnostics", result["method"])
        self.assertIn("unexplained", result["method"])
        self.assertTrue(result["summary"])

    def test_an_out_of_range_latitude_is_refused(self):
        for bad in (-91.0, 91.0):
            with self.assertRaises(ValueError):
                ce.explain_cell(self.world, bad, 0.0, model=self.model)

    def test_longitude_wraps_rather_than_failing(self):
        first = ce.explain_cell(self.world, 20.0, 190.0, model=self.model)
        second = ce.explain_cell(self.world, 20.0, -170.0, model=self.model)
        self.assertEqual(first["longitude_deg"], second["longitude_deg"])

    def test_a_world_with_no_data_grid_says_so(self):
        import tempfile
        with tempfile.TemporaryDirectory() as bare:
            with self.assertRaises(FileNotFoundError):
                ce.explain_cell(bare, 0.0, 0.0)

    def test_the_model_is_cached_per_world_and_data_file(self):
        first = ce.cached_model(self.world)
        self.assertIs(ce.cached_model(self.world), first)


def _shape_words(result):
    said = [str(result.get("method") or "")]
    said.extend(str(line) for line in result.get("summary") or [])
    for key in ("temperature", "precipitation", "seasonality"):
        for term in (result.get(key) or {}).get("attribution") or []:
            said.append(str(term.get("note") or ""))
    return " ".join(said).lower()


class WorldShapeWordsTests(unittest.TestCase):
    """A disc has a hub and a rim; a flat sheet has a middle. Neither has a latitude."""

    def _world(self, directory, *, disc=False, flat=False):
        import json
        import os
        fields = synthetic_fields()
        np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
        config = {"radius_km": 6100.0, "lapse_rate_c_per_km": 6.2,
                  "axial_tilt_deg": 23.4, "width": 120, "height": 60}
        if flat:
            config.update({"world_shape": "flat", "flat_width_km": 6000.0,
                           "flat_height_km": 3000.0, "flat_edge": "sea"})
        with open(os.path.join(directory, "world_config.json"), "w", encoding="utf-8") as handle:
            json.dump(config, handle)
        if disc:
            with open(os.path.join(directory, "world.json"), "w", encoding="utf-8") as handle:
                json.dump({"id": "w1", "region_world": {
                    "region": "disc-home",
                    "disc": {"diameter_km": 2000.0, "rim_km": 1000.0, "sun": "rim",
                             "span": "wide", "rim_deg": 70.0, "edge": "falls",
                             "globe_radius_km": 871.723}}}, handle)
        return directory

    def test_a_globe_still_compares_a_cell_with_its_latitude(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            said = _shape_words(ce.explain(self._world(directory), 20.0, 0.0))
        self.assertIn("latitude", said)

    def test_a_disc_compares_a_cell_with_its_distance_from_the_hub(self):
        import tempfile
        from world import disc_worlds
        with tempfile.TemporaryDirectory() as directory:
            disc_worlds._CACHE.clear()
            result = ce.explain(self._world(directory, disc=True), 40.0, 0.0)
            said = _shape_words(result)
        self.assertTrue(result.get("disc"))
        self.assertNotIn("latitude", said)
        self.assertIn("hub", said)

    def test_a_flat_sheet_does_not_compare_a_cell_with_a_latitude(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            said = _shape_words(ce.explain(self._world(directory, flat=True), 20.0, 0.0))
        self.assertNotIn("latitude", said)
        self.assertTrue("middle" in said or "sheet" in said or "edge" in said)


if __name__ == "__main__":
    unittest.main()
