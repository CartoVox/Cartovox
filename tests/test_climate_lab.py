"""The Climate Lab: inspect the model rather than infer it from nine maps.

CartoVox solves insolation, pressure, winds, currents, moisture transport and
rainfall, then shows the author separate pictures of the output and leaves
them to work out how those pictures relate. People interested in the climate
pipeline asked for the pipeline.

Six surfaces, and what each has to get right:

* profiles put a place among its peers, and measure the lapse rate rather
  than restate the constant;
* the moisture path reports what the air gave up, without inventing a
  quantity by adding millimetres across cells;
* plausibility names coordinates, because a score for a planet is not
  something an author can act on;
* the seasonal scrubber degrades honestly on a world that predates it;
* a comparison holds the terrain fixed, so the only difference is what was
  asked for, and refuses parameters the model does not read;
* the review bundle is written locally and states its own limits.
"""

import json
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from world import climate_lab as lab


def build_world(directory, height=60, width=120, seasonal=True):
    """A small saved world, with or without seasonal frames."""
    elevation = np.full((height, width), -2000.0)
    elevation[20:45, 30:100] = 200.0
    elevation[26:38, 55:80] = 2400.0
    land = elevation > 0.0
    latitude = np.linspace(90, -90, height)[:, None]
    temperature = (26.0 - 0.5 * np.abs(latitude) + np.zeros((1, width))
                   - np.maximum(elevation, 0.0) / 1000.0 * 6.2)
    fields = {
        "elevation": elevation,
        "land": land,
        "temp_annual": temperature,
        "temp_warmest": temperature + 7.0,
        "temp_coldest": temperature - 7.0,
        "precip_annual": np.full((height, width), 700.0),
        "wind_u": np.full((height, width), 8.0),
        "wind_v": np.zeros((height, width)),
        "sst_anomaly": np.zeros((height, width)),
        "ice_fraction": np.zeros((height, width)),
    }
    if seasonal:
        for index, name in enumerate(
                ("midwinter", "spring", "midsummer", "autumn")):
            swing = [-6.0, 0.0, 6.0, 0.0][index]
            half = (height // 2, width // 2)
            fields[f"season_{name}_temperature"] = (
                temperature[:half[0] * 2:2, :half[1] * 2:2] + swing
            ).astype(np.float16)
            fields[f"season_{name}_precip_raw"] = np.full(
                half, 1.0 + 0.1 * index, dtype=np.float16)
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"seed": 4242, "radius_km": 6100.0,
                   "lapse_rate_c_per_km": 6.2, "axial_tilt_deg": 23.4,
                   "width": width, "height": height,
                   "seasons": ["midwinter", "spring", "midsummer", "autumn"]},
                  handle)
    with open(os.path.join(directory, "world.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"id": "w1", "name": "Test World", "preset": "balanced"},
                  handle)
    return directory


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.world = build_world(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class ProfileTests(Fixture):
    def test_a_profile_runs_the_whole_way_round_its_latitude(self):
        out = lab.profiles(self.world, 20.0, 0.0)
        along = out["along_latitude"]
        self.assertGreater(len(along["longitude_deg"]), 20)
        self.assertEqual(len(along["elevation_m"]), len(along["longitude_deg"]))
        self.assertLess(min(along["longitude_deg"]), -150.0)
        self.assertGreater(max(along["longitude_deg"]), 150.0)

    def test_the_lapse_rate_is_measured_not_restated(self):
        # This world is built on 6.2 C per km, so the slope of its own
        # temperature against height should recover roughly that.
        out = lab.profiles(self.world, 20.0, 0.0)
        measured = out["by_elevation"].get("measured_lapse_c_per_km")
        self.assertIsNotNone(measured)
        self.assertAlmostEqual(measured, 6.2, delta=1.5)
        self.assertEqual(out["by_elevation"]["configured_lapse_c_per_km"], 6.2)

    def test_a_band_with_no_land_says_so_rather_than_failing(self):
        out = lab.profiles(self.world, -85.0, 0.0)
        self.assertFalse(out["by_elevation"]["available"])


class MoisturePathTests(Fixture):
    def test_the_path_reads_from_source_to_here(self):
        out = lab.moisture_path(self.world, 20.0, 0.0)
        self.assertTrue(out["available"])
        self.assertGreater(len(out["path"]), 5)
        for point in out["path"]:
            for key in ("latitude_deg", "longitude_deg", "elevation_m",
                        "over_water", "climbing"):
                self.assertIn(key, point)

    def test_rainfall_is_never_summed_across_cells(self):
        # Millimetres per year at a place do not add up across places; the
        # first version reported a shortfall of 15,526 mm by doing exactly
        # that. What is reported is the wettest point on the way.
        out = lab.moisture_path(self.world, 20.0, 0.0)
        wettest = out["wettest_on_path_mm"]
        self.assertIsNotNone(wettest)
        # Every cell in this fixture has the same rainfall, so the wettest
        # point equals it and the shortfall is nil — not a running total.
        self.assertAlmostEqual(wettest, 700.0, delta=1.0)
        self.assertAlmostEqual(out["shortfall_mm"], 0.0, delta=1.0)

    def test_legacy_world_labels_its_fetch_only_accounting(self):
        out = lab.moisture_path(self.world, 20.0, 0.0)
        self.assertEqual(
            out["source_accounting"]["method"], "legacy_ocean_fetch")

    def test_versioned_world_reports_ocean_recycled_and_unresolved_sources(self):
        with tempfile.TemporaryDirectory() as root:
            build_world(root)
            path = os.path.join(root, "world_data.npz")
            with np.load(path) as archive:
                fields = {key: np.asarray(archive[key]) for key in archive.files}
            rain = np.asarray(fields["precip_annual"], dtype=float)
            fields["precip_ocean_source_mm"] = rain * 0.65
            fields["precip_recycled_source_mm"] = rain * 0.30
            fields["precip_unresolved_source_mm"] = rain * 0.05
            fields["moisture_unresolved_fraction"] = np.full(rain.shape, 0.05)
            fields["land_evapotranspiration_mm"] = np.where(fields["land"], 120, 0)
            fields["ocean_evaporation_mm"] = np.where(fields["land"], 0, 470)
            np.savez_compressed(path, **fields)
            out = lab.moisture_path(root, 20.0, 0.0)
            fields["wind_u"] = np.zeros_like(rain)
            fields["wind_v"] = np.zeros_like(rain)
            np.savez_compressed(path, **fields)
            calm = lab.moisture_path(root, 20.0, 0.0)
        self.assertFalse(calm["available"])
        self.assertEqual(calm["source_accounting"], out["source_accounting"])
        self.assertEqual(sum(out["source_accounting"]["source_mm"].values()), 700)
        self.assertTrue(out["upwind_evaporation_sites"])
        for site in out["upwind_evaporation_sites"]:
            self.assertEqual(site["evaporation_mm"], 470 if site["surface"] == "ocean" else 120)
            self.assertTrue(any(point["latitude_deg"] == site["latitude_deg"] and
                                point["longitude_deg"] == site["longitude_deg"] for point in out["path"]))
        accounting = out["source_accounting"]
        self.assertEqual(accounting["method"], "versioned_source_tracers")
        self.assertEqual(set(accounting["source_fraction"]),
                         {"ocean", "recycled", "unresolved"})

    def test_a_calm_or_windless_world_declines_to_guess(self):
        with tempfile.TemporaryDirectory() as bare:
            build_world(bare, seasonal=False)
            with np.load(os.path.join(bare, "world_data.npz")) as data:
                fields = {k: data[k] for k in data.files if "wind" not in k}
            np.savez_compressed(os.path.join(bare, "world_data.npz"), **fields)
            out = lab.moisture_path(bare, 20.0, 0.0)
            self.assertFalse(out["available"])
            self.assertIn("wind", out["note"].lower())


class PlausibilityTests(Fixture):
    def test_every_check_names_places_rather_than_scoring_the_planet(self):
        out = lab.plausibility(self.world)
        self.assertTrue(out["checks"])
        for check in out["checks"]:
            for key in ("id", "title", "status", "summary", "count",
                        "locations", "share_of_land", "category", "severity",
                        "confidence", "score_effect", "affected_count",
                        "affected_share", "units", "evidence", "caveat",
                        "recommended_action", "finding_schema_version"):
                self.assertIn(key, check, check.get("id"))
            for place in check["locations"]:
                self.assertGreaterEqual(place["latitude_deg"], -90.0)
                self.assertLessEqual(place["latitude_deg"], 90.0)

    def test_a_clean_world_passes_the_physical_checks(self):
        out = lab.plausibility(self.world)
        by_id = {check["id"]: check for check in out["checks"]}
        self.assertEqual(by_id["climate.season_ordering"]["status"], "pass")
        self.assertEqual(by_id["climate.warm_ice"]["status"], "pass")

    def test_a_finding_on_a_sliver_of_land_does_not_shout(self):
        # A check whose own note admits the finding can be legitimate should
        # not report a warning over two per cent of the world.
        out = lab.plausibility(self.world)
        for check in out["checks"]:
            if check["status"] == "warning":
                self.assertGreaterEqual(check["share_of_land"], 0.02)

    def test_the_locations_are_capped_and_the_total_is_reported(self):
        out = lab.plausibility(self.world)
        for check in out["checks"]:
            self.assertLessEqual(len(check["locations"]), lab.MAX_LOCATIONS)
            self.assertGreaterEqual(check["count"], len(check["locations"]))

    def test_every_finding_carries_its_words_as_messages(self):
        # The World panel says a finding in the reader's language from the
        # sidecar beside its English; the English fields stay as they were.
        from world.ui_text import english
        out = lab.plausibility(self.world)
        for check in out["checks"]:
            said = check.get("i18n") or {}
            for field in ("title", "summary", "caveat", "recommended_action"):
                self.assertIn(field, said, (check["id"], field))
                self.assertEqual(english(said[field]), check[field])
            json.dumps(check)

    def test_recycled_moisture_is_a_question_not_a_health_failure(self):
        with tempfile.TemporaryDirectory() as root:
            build_world(root)
            path = os.path.join(root, "world_data.npz")
            with np.load(path) as archive:
                fields = {key: np.asarray(archive[key]) for key in archive.files}
            fields["precip_annual"] = np.where(fields["land"], 1800.0, 700.0)
            np.savez_compressed(path, **fields)
            upwind = {"ocean_fetch_share": np.zeros(fields["land"].shape)}
            with patch.object(lab, "cached_model", return_value={"upwind": upwind}), \
                    patch.object(lab, "residual_field",
                                 return_value={"available": False}):
                out = lab.plausibility(root)
        finding = next(check for check in out["checks"]
                       if check["id"] == "climate.rain_without_source")
        self.assertEqual(finding["category"], "question_to_inspect")
        self.assertEqual(finding["severity"], "question")
        self.assertEqual(finding["score_effect"], 0)
        self.assertIn("continental moisture", finding["caveat"])
        self.assertGreater(finding["affected_share"], 0)

    def test_versioned_unresolved_source_drives_the_strong_warning(self):
        with tempfile.TemporaryDirectory() as root:
            build_world(root)
            path = os.path.join(root, "world_data.npz")
            with np.load(path) as archive:
                fields = {key: np.asarray(archive[key]) for key in archive.files}
            rain = np.where(fields["land"], 1800.0, 700.0)
            fields["precip_annual"] = rain
            fields["precip_ocean_source_mm"] = rain * 0.55
            fields["precip_recycled_source_mm"] = rain * 0.20
            fields["precip_unresolved_source_mm"] = rain * 0.25
            fields["moisture_unresolved_fraction"] = np.where(
                fields["land"], 0.25, 0.0)
            np.savez_compressed(path, **fields)
            with patch.object(lab, "residual_field",
                              return_value={"available": False}):
                out = lab.plausibility(root)
        finding = next(check for check in out["checks"]
                       if check["id"] == "climate.rain_without_source")
        self.assertEqual(finding["category"], "plausibility_warning")
        self.assertEqual(finding["confidence"], "high")
        self.assertEqual(finding["evidence"]["method"],
                         "versioned_source_tracers")

    def test_season_ordering_is_an_explicit_scored_health_failure(self):
        with tempfile.TemporaryDirectory() as root:
            build_world(root)
            path = os.path.join(root, "world_data.npz")
            with np.load(path) as archive:
                fields = {key: np.asarray(archive[key]) for key in archive.files}
            fields["temp_warmest"] = fields["temp_annual"] - 1.0
            np.savez_compressed(path, **fields)
            out = lab.plausibility(root)
        finding = next(check for check in out["checks"]
                       if check["id"] == "climate.season_ordering")
        self.assertEqual(finding["category"], "health_failure")
        self.assertEqual(finding["score_effect"], -18)
        self.assertEqual(finding["confidence"], "high")

    def test_a_finding_outlines_its_worst_place_and_says_whose_ground_it_is(self):
        # Warnings as a repair workflow (author-experience audit): the same
        # outlined place the Simulation health findings save, centred on the
        # worst cell; on an imported world a climate finding says it is about
        # what CartoVox simulated; a rain finding offers Explain this cell.
        with tempfile.TemporaryDirectory() as root:
            build_world(root)
            path = os.path.join(root, "world_data.npz")
            with np.load(path) as archive:
                fields = {key: np.asarray(archive[key]) for key in archive.files}
            rain = np.where(fields["land"], 1800.0, 700.0)
            fields["precip_annual"] = rain
            fields["moisture_unresolved_fraction"] = np.where(fields["land"], 0.25, 0.0)
            fields["moisture_unresolved_fraction"][fields["land"].nonzero()[0][0],
                                                   fields["land"].nonzero()[1][0]] = 0.9
            fields["temp_warmest"] = fields["temp_annual"] - 1.0
            np.savez_compressed(path, **fields)
            with patch.object(lab, "residual_field", return_value={"available": False}):
                generated = lab.plausibility(root)
            with open(os.path.join(root, "world_config.json"), "w") as handle:
                json.dump({"terrain_heightmap_path": "relief.png"}, handle)
            with patch.object(lab, "residual_field", return_value={"available": False}):
                imported = lab.plausibility(root)
        rain_check = next(check for check in generated["checks"]
                          if check["id"] == "climate.rain_without_source")
        place = rain_check["place"]
        self.assertEqual(place["kind"], "cells")
        worst = rain_check["locations"][0]
        self.assertAlmostEqual(place["center"]["latitude"], worst["latitude_deg"], places=2)
        self.assertAlmostEqual(place["center"]["longitude"], worst["longitude_deg"], places=2)
        self.assertEqual(rain_check["explain"], {"kind": "climate"})
        seasons = next(check for check in generated["checks"]
                       if check["id"] == "climate.season_ordering")
        self.assertNotIn("explain", seasons)
        self.assertNotIn("ground", seasons)
        # A passing check keeps no place.
        self.assertTrue(all("place" not in check for check in generated["checks"]
                            if check["status"] == "pass"))
        said = next(check for check in imported["checks"]
                    if check["id"] == "climate.season_ordering")["ground"]
        self.assertEqual(said["source"], "simulated")
        self.assertEqual(said["message"], "This is about what CartoVox simulated on your "
                                          "ground, not about the relief you imported.")


class SeasonalTests(Fixture):
    def test_pressure_keeps_signed_hpa_values_and_declares_reader_version(self):
        with tempfile.TemporaryDirectory() as root:
            build_world(root)
            path = os.path.join(root, 'world_data.npz')
            with np.load(path) as archive:
                fields = dict(archive)
            seasons = ('midwinter', 'spring', 'midsummer', 'autumn')
            for index, name in enumerate(seasons):
                fields[f'season_{name}_pressure'] = np.full((30, 60), index - 1.5)
            np.savez_compressed(path, **fields)
            out = lab.seasonal_frames(root, 'pressure', at={'lat': 0., 'lon': 0.})
        self.assertEqual(out['label'], 'Pressure anomaly')
        self.assertEqual(out['unit'], 'hPa')
        self.assertEqual(out['evidence']['version'], 3)
        self.assertEqual([row['value'] for row in out['at_point']], [-1.5, -.5, .5, 1.5])
        self.assertEqual([row['mean'] for row in out['frames']], [-1.5, -.5, .5, 1.5])

    def test_the_year_can_be_scrubbed(self):
        out = lab.seasonal_frames(self.world, "temperature")
        self.assertTrue(out["available"])
        self.assertEqual([frame["season"] for frame in out["frames"]],
                         ["midwinter", "spring", "midsummer", "autumn"])

    def test_a_point_series_follows_the_seasons(self):
        out = lab.seasonal_frames(self.world, "temperature",
                                  at={"lat": 20.0, "lon": 0.0})
        values = [row["value"] for row in out["at_point"]]
        self.assertEqual(len(values), 4)
        # Midsummer is the warmest of the four by construction.
        self.assertEqual(max(values), values[2])

    def test_a_world_predating_seasonal_frames_says_so(self):
        with tempfile.TemporaryDirectory() as bare:
            build_world(bare, seasonal=False)
            out = lab.seasonal_frames(bare, "temperature")
            self.assertFalse(out["available"])
            self.assertIn("Re-simulate", out["note"])

    def test_an_unknown_layer_is_refused(self):
        with self.assertRaises(ValueError):
            lab.seasonal_frames(self.world, "vibes")

    def test_the_stored_resolution_is_declared(self):
        out = lab.seasonal_frames(self.world, "temperature")
        self.assertIn("half", out["resolution_note"])

    def test_rainfall_reads_in_millimetres_against_the_annual_map(self):
        # The saved samples are relative (1.0 to 1.3 here); the scrubber
        # quotes them as yearly rates whose average is the annual rainfall
        # the map and the cell inspector show (700 mm in this fixture).
        out = lab.seasonal_frames(self.world, "precip_raw",
                                  at={"lat": 20.0, "lon": 0.0})
        self.assertEqual(out["unit"], "mm/year")
        values = [row["value"] for row in out["at_point"]]
        self.assertAlmostEqual(sum(values) / 4.0, 700.0, places=1)
        # The seasonal shape survives the rescaling.
        self.assertLess(values[0], values[3])
        self.assertAlmostEqual(values[3] / values[0], 1.3, places=2)
        for frame in out["frames"]:
            self.assertGreater(frame["mean"], 500.0)

    def test_a_point_quotes_its_own_cells_annual_rainfall(self):
        # Frames are a block mean of two-by-two cells; a point is scaled to
        # the full-grid cell, so a wet cell beside a dry one is not halved.
        with tempfile.TemporaryDirectory() as directory:
            world = build_world(directory)
            path = os.path.join(world, "world_data.npz")
            with np.load(path) as data:
                fields = dict(data)
            annual = np.full(fields["precip_annual"].shape, 100.0)
            row, column = lab._grid_position(20.0, 0.0, annual.shape)
            annual[row, column] = 1700.0
            fields["precip_annual"] = annual
            np.savez_compressed(path, **fields)
            out = lab.seasonal_frames(world, "precip_raw",
                                      at={"lat": 20.0, "lon": 0.0})
        values = [row["value"] for row in out["at_point"]]
        self.assertAlmostEqual(sum(values) / 4.0, 1700.0, places=1)


class CompareTests(Fixture):
    def test_only_parameters_the_model_reads_may_be_changed(self):
        out = lab.compare_climate(self.world,
                                  {"axial_tilt_deg": 40.0, "biome_count": 3})
        self.assertIn("axial_tilt_deg", out["changed"])
        self.assertIn("biome_count", out["rejected"])

    def test_changing_nothing_comparable_is_refused(self):
        with self.assertRaises(ValueError):
            lab.compare_climate(self.world, {"biome_count": 3})
        with self.assertRaises(ValueError):
            lab.compare_climate(self.world, {})

    def test_a_comparison_reports_both_sides_and_the_change(self):
        out = lab.compare_climate(self.world, {"axial_tilt_deg": 40.0})
        self.assertTrue(out["comparisons"])
        for row in out["comparisons"]:
            for key in ("before_mean", "after_mean", "mean_change",
                        "largest_changes"):
                self.assertIn(key, row)

    def test_the_working_resolution_is_declared(self):
        out = lab.compare_climate(self.world, {"axial_tilt_deg": 40.0})
        self.assertIn("resolution", out)
        self.assertIn("not a value to quote", out["note"])

    def test_the_notes_are_said_from_catalog_messages(self):
        import csv
        from world.ui_text import keys, sidecars
        root = os.path.join(os.path.dirname(__file__), "..")
        with open(os.path.join(root, "tools", "localisation", "messages.tsv"),
                  encoding="utf-8", newline="") as source:
            catalog = {row[0] for row in csv.reader(source, delimiter="\t")}
        compared = sidecars(lab.compare_climate(self.world, {"axial_tilt_deg": 40.0}))
        seasons = sidecars(lab.seasonal_frames(self.world, "temperature"))
        said = keys(compared["i18n"]) | keys(seasons["i18n"])
        for row in compared["comparisons"]:
            if "i18n" in row.get("maps", {}):
                said |= keys(row["maps"]["i18n"])
        self.assertIn("Terrain is held fixed and taken from this world, so the only "
                      "difference between the two runs is what you changed. Both are "
                      "solved at {width}x{height}, which answers which way and roughly "
                      "how much — not a value to quote.", said)
        self.assertTrue(any(key.startswith("Seasonal frames use") for key in said))
        self.assertEqual(said - catalog, set())

    def test_the_lab_starts_from_the_values_a_comparison_changes_from(self):
        settings = lab.current_settings(self.world)
        out = lab.compare_climate(self.world, {"axial_tilt_deg": 40.0})
        self.assertEqual(settings["axial_tilt_deg"], out["changed"]["axial_tilt_deg"]["from"])
        self.assertEqual(set(settings) - set(lab.COMPARABLE), set())
        self.assertNotIn("global_temperature_change_c", settings)

    def test_an_out_of_range_change_is_clamped_rather_than_run(self):
        out = lab.compare_climate(self.world, {"axial_tilt_deg": 5000.0})
        self.assertLess(out["changed"]["axial_tilt_deg"]["to"], 5000.0)


    def test_global_temperature_is_a_change_on_the_greenhouse_warming(self):
        out = lab.compare_climate(self.world, {"global_temperature_change_c": 5.0})
        changed = out["changed"]["global_temperature_change_c"]
        self.assertEqual(changed["field"], "atmospheric_greenhouse_c")
        self.assertEqual((changed["from"], changed["to"], changed["change"]),
                         (0.0, 5.0, 5.0))
        warmer = next(row for row in out["comparisons"]
                      if row["field"] == "temp_annual")
        self.assertGreater(warmer["mean_change"], 3.0)
        with self.assertRaises(ValueError):
            lab.compare_climate(self.world, {"global_temperature_change_c": "hot"})


class ApplyPlanTests(Fixture):
    def test_the_plan_names_the_change_and_the_fields_it_writes(self):
        plan = lab.apply_plan(self.world, {"global_temperature_change_c": -3})
        self.assertEqual(plan["fields"], {"atmospheric_greenhouse_c": -3.0})
        self.assertEqual(plan["label"], "Climate: global temperature −3 °C")
        plan = lab.apply_plan(self.world, {"axial_tilt_deg": 30})
        self.assertEqual(plan["label"], "Climate: axial tilt 23.4° → 30°")

    def test_nothing_unread_unchanged_or_mixed_is_applied(self):
        for changes in ({}, {"biome_count": 3}, {"axial_tilt_deg": 23.4},
                        {"global_temperature_change_c": 0},
                        {"axial_tilt_deg": "steep"},
                        {"global_temperature_change_c": 2,
                         "atmospheric_greenhouse_c": 4}):
            with self.assertRaises(ValueError, msg=changes):
                lab.apply_plan(self.world, changes)

    def test_planning_never_touches_the_world(self):
        path = os.path.join(self.world, "world_config.json")
        with open(path, "rb") as handle:
            before = handle.read()
        lab.apply_plan(self.world, {"global_temperature_change_c": 5})
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), before)


class ReviewBundleTests(Fixture):
    def test_a_bundle_carries_what_a_reviewer_needs_to_reproduce_it(self):
        bundle = lab.review_bundle(
            self.world, [{"lat": 20.0, "lon": 0.0, "label": "a site"}],
            "something looks wrong here")
        self.assertEqual(bundle["format"], "atlas-climate-review")
        self.assertEqual(bundle["world"]["seed"], 4242)
        self.assertIn("resolved_config", bundle)
        self.assertIn("fitted_response", bundle)
        self.assertEqual(len(bundle["reviewed_locations"]), 1)
        self.assertIn("something looks wrong", bundle["reviewer_note"])

    def test_it_states_its_own_limits_including_that_it_is_local(self):
        bundle = lab.review_bundle(self.world)
        joined = " ".join(bundle["limits"]).lower()
        self.assertIn("not a re-run", joined)
        self.assertIn("nothing here is sent anywhere", joined)

    def test_an_unusable_location_is_skipped_not_fatal(self):
        bundle = lab.review_bundle(
            self.world, [{"lat": "north", "lon": 0.0},
                         {"lat": 20.0, "lon": 0.0}])
        self.assertEqual(len(bundle["reviewed_locations"]), 1)

    def test_the_bundle_is_json_safe(self):
        json.dumps(lab.review_bundle(self.world,
                                     [{"lat": 20.0, "lon": 0.0}]))


def _mark_disc(directory):
    with open(os.path.join(directory, "world.json"), "w", encoding="utf-8") as handle:
        json.dump({"id": "w1", "region_world": {
            "region": "disc-home",
            "disc": {"diameter_km": 2000.0, "rim_km": 1000.0, "sun": "rim",
                     "span": "wide", "rim_deg": 70.0, "edge": "falls",
                     "globe_radius_km": 871.723}}}, handle)
    from world import disc_worlds
    disc_worlds._CACHE.clear()


def _mark_flat(directory):
    path = os.path.join(directory, "world_config.json")
    with open(path, encoding="utf-8") as handle:
        config = json.load(handle)
    config.update({"world_shape": "flat", "flat_width_km": 6000.0,
                   "flat_height_km": 3000.0, "flat_edge": "sea"})
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(config, handle)


def _lab_words(directory):
    profile = lab.profiles(directory, 20.0, 0.0)
    checks = lab.plausibility(directory)
    said = [str(profile.get("note") or ""),
            str((profile.get("by_elevation") or {}).get("lapse_method") or "")]
    for check in checks.get("checks") or []:
        said.append(str(check.get("summary") or ""))
    return " ".join(said).lower()


class ShapeWordTests(unittest.TestCase):
    def test_a_globe_profile_and_check_still_speak_of_latitude(self):
        with tempfile.TemporaryDirectory() as directory:
            said = _lab_words(build_world(directory))
        self.assertIn("latitude", said)

    def test_a_disc_profile_and_check_speak_of_the_hub(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory)
            _mark_disc(directory)
            said = _lab_words(directory)
        self.assertNotIn("latitude", said)
        self.assertIn("hub", said)

    def test_a_flat_profile_and_check_speak_of_the_sheet(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory)
            _mark_flat(directory)
            said = _lab_words(directory)
        self.assertNotIn("latitude", said)
        self.assertIn("sheet", said)


if __name__ == "__main__":
    unittest.main()
