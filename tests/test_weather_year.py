"""The weather year: a radar loop read from the saved climate, not solved anew.

What has to hold:

* a step lands on the calendar day its solar longitude implies, so the four
  solved seasons sit on the solstices and equinoxes of the world's own year;
* a step exactly on a solved season is that season's frame, and a step
  between two seasons is a blend of those two and nothing else;
* storm-prone sea needs warm water and latitude, and never paints land;
* the ice edge is the sea colder than its own freezing point;
* frames are half-resolution PNGs and vectors are thinned, rounded fields;
* a world without seasonal frames says so instead of inventing a year.
"""

import io
import json
import os
import tempfile
import unittest

import numpy as np

from world import weather_year as wy
from world.calendar import day_for_solar_longitude, season_boundaries

SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def build_world(directory, height=60, width=120, seasonal=True,
                currents=True, tides=True, year_days=402.0,
                eccentricity=0.0, periapsis=0.0):
    elevation = np.full((height, width), -2000.0)
    elevation[20:45, 30:100] = 200.0
    elevation[26:38, 55:80] = 2400.0
    land = elevation > 0.0
    latitude = np.linspace(90, -90, height)[:, None]
    temperature = (28.0 - 0.6 * np.abs(latitude) + np.zeros((1, width))
                   - np.maximum(elevation, 0.0) / 1000.0 * 6.2)
    fields = {
        "elevation": elevation,
        "land": land,
        "temp_annual": temperature,
        "precip_annual": np.full((height, width), 700.0),
    }
    half = (height // 2, width // 2)
    if currents:
        fields["current_u"] = np.where(land, 0.0, 0.3)
        fields["current_v"] = np.where(land, 0.0, -0.1)
    if tides:
        tide = np.zeros((height, width))
        tide[19, 30:100] = 3.0
        tide[45, 30:100] = 9.0
        fields["coastal_tidal_range_m"] = tide
    if seasonal:
        for index, name in enumerate(SEASONS):
            swing = [-8.0, 0.0, 8.0, 0.0][index]
            small = temperature[:half[0] * 2:2, :half[1] * 2:2] + swing
            fields[f"season_{name}_temperature"] = small.astype(np.float16)
            fields[f"season_{name}_pressure"] = np.full(
                half, float(index) - 1.5, dtype=np.float16)
            fields[f"season_{name}_wind_u"] = np.full(
                half, 4.0 + 2.0 * index, dtype=np.float16)
            fields[f"season_{name}_wind_v"] = np.full(
                half, -1.0, dtype=np.float16)
            fields[f"season_{name}_precip_raw"] = np.full(
                half, 1.0 + index, dtype=np.float16)
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"seed": 4242, "radius_km": 6100.0,
                   "axial_tilt_deg": 23.4, "width": width, "height": height,
                   "year_length_days": year_days, "day_length_hours": 24.0,
                   "moon_orbital_period_days": 27.0,
                   "orbital_eccentricity": eccentricity,
                   "longitude_of_periapsis_deg": (periapsis + 90.0) % 360.0,
                   "ocean_salinity_ppt": 35.0, "tides_enabled": tides,
                   "seasons": list(SEASONS)}, handle)
    with open(os.path.join(directory, "world.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"id": "w1", "name": "Test World"}, handle)
    return directory


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.world = build_world(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class CalendarPlacement(Fixture):
    def test_solved_seasons_fall_on_the_solstices_and_equinoxes(self):
        index = wy.year_index(self.world, steps=12)
        marks = {row["id"]: row["day_of_year"]
                 for row in season_boundaries(402.0)}
        by_step = {row["index"]: row for row in index["dates"]}
        self.assertEqual(by_step[0]["day_of_year"], marks["winter_solstice"])
        self.assertEqual(by_step[3]["day_of_year"], marks["spring_equinox"])
        self.assertEqual(by_step[6]["day_of_year"], marks["summer_solstice"])
        self.assertEqual(by_step[9]["day_of_year"], marks["autumn_equinox"])
        self.assertEqual(by_step[0]["northern_season"], "winter")
        self.assertEqual(by_step[6]["northern_season"], "summer")
        self.assertEqual(by_step[6]["southern_season"], "winter")
        self.assertTrue(by_step[6]["solved"])
        self.assertEqual(by_step[6]["solved_seasons"][0], "midsummer")

    def test_the_year_carries_the_sky_scenarios_auroral_oval(self):
        # The default scenario: the magnetic pole at 80 N, activity 2.
        oval = wy.year_index(self.world, steps=12)["aurora"]
        self.assertEqual((oval["magnetic_lat"], oval["magnetic_lon"]), (80.0, -72.0))
        self.assertAlmostEqual(oval["magnetic_latitude_deg"], 64.8)
        self.assertAlmostEqual(oval["half_width_deg"], 3.6)

    def test_a_step_between_seasons_names_both_and_its_blend(self):
        index = wy.year_index(self.world, steps=12)
        step = index["dates"][4]
        self.assertFalse(step["solved"])
        self.assertEqual(step["solved_seasons"], ["spring", "midsummer"])
        self.assertAlmostEqual(step["blend"], 1.0 / 3.0, places=3)
        self.assertIn("month", step["label"])

    def test_a_moonless_year_is_dated_without_months_or_phases(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory)
            path = os.path.join(directory, "world_config.json")
            with open(path, encoding="utf-8") as handle:
                config = json.load(handle)
            config["moon_mass_lunar"] = 0.0
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(config, handle)
            index = wy.year_index(directory, steps=12)
        self.assertIsNone(index["calendar"]["month_days"])
        for step in index["dates"]:
            self.assertNotIn("month", step["label"])
            self.assertIsNone(step["moon_phase"])
            self.assertIsNone(step["month_index"])
            self.assertIsNone(step["month_length_days"])
            self.assertIsNotNone(step["northern_season"])

    def test_solar_longitude_helper_agrees_with_the_season_marks(self):
        for eccentricity, periapsis in ((0.0, 0.0), (0.25, 80.0)):
            marks = season_boundaries(365.25, eccentricity, periapsis)
            for mark in marks:
                self.assertAlmostEqual(
                    day_for_solar_longitude(
                        mark["solar_longitude_deg"], 365.25,
                        eccentricity, periapsis),
                    mark["day_of_year"], delta=1e-3)

    def test_an_eccentric_orbit_spaces_the_steps_unevenly_in_days(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory, eccentricity=0.3, periapsis=120.0)
            index = wy.year_index(directory, steps=12)
        days = [row["day_of_year"] for row in index["dates"]]
        gaps = {round((days[(i + 1) % 12] - days[i]) % 402.0, 1)
                for i in range(12)}
        self.assertGreater(len(gaps), 1, "Kepler spacing should differ")


class Blending(Fixture):
    def test_a_step_on_a_solved_season_is_that_frame(self):
        year = wy.load_year(self.world)
        for index, name in enumerate(SEASONS):
            field = wy.blended_field(year, "precip_raw", index / 4.0)
            self.assertTrue(np.allclose(field, 1.0 + index))

    def test_a_step_between_seasons_blends_only_its_two_neighbours(self):
        year = wy.load_year(self.world)
        field = wy.blended_field(year, "precip_raw", 0.75 + 0.125)
        # Half way from autumn (4.0) round to midwinter (1.0).
        self.assertTrue(np.allclose(field, 2.5))
        low, high, weight = wy.season_blend(4, 0.875)
        self.assertEqual((low, high), (3, 0))
        self.assertAlmostEqual(weight, 0.5)

    def test_wind_speed_layer_is_the_magnitude_of_the_blend(self):
        year = wy.load_year(self.world)
        speed = wy.scalar_field(year, "wind", 0, 12)
        self.assertTrue(np.allclose(speed, np.hypot(4.0, -1.0), atol=0.05))


class DerivedFields(Fixture):
    def test_pressure_is_a_signed_hpa_anomaly_and_refreshes_old_reader_epochs(self):
        from world.freshness import digest
        index = wy.year_index(self.world)
        spec = next(row for row in index['layers'] if row['id'] == 'pressure')
        self.assertEqual(spec['label'], 'Pressure anomaly')
        self.assertEqual(spec['unit'], 'hPa')
        self.assertIn('not absolute', spec['note'])
        year = wy.load_year(self.world)
        np.testing.assert_array_equal(wy.scalar_field(year, 'pressure', 0, 12), -1.5)
        old_revision = digest({'weather_reading': 2, 'inputs': wy._source_stamp(self.world)})
        self.assertNotEqual(old_revision, year.source_revision)
        with self.assertRaisesRegex(ValueError, 'reopen Weather Year'):
            wy.load_year(self.world, revision=old_revision)

    def test_storm_prone_sea_needs_warmth_and_latitude_and_never_land(self):
        year = wy.load_year(self.world)
        storm = wy.scalar_field(year, "storm", 6, 12)
        self.assertEqual(storm.shape, year.shape)
        self.assertTrue(np.all(storm[year.land] == 0.0))
        equator = np.argmin(np.abs(year.latitude_deg))
        self.assertEqual(float(storm[equator].max()), 0.0,
                         "no spin on the equator")
        warm_band = (np.abs(year.latitude_deg) > 12) & (np.abs(year.latitude_deg) < 20)
        self.assertGreater(float(storm[warm_band].max()), 0.5)
        polar = np.abs(year.latitude_deg) > 60
        self.assertEqual(float(storm[polar].max()), 0.0)

    def test_ice_edge_is_sea_below_its_freezing_point(self):
        year = wy.load_year(self.world)
        temperature = wy.blended_field(year, "temperature", 0.0)
        frozen = wy.ice_mask(year, temperature)
        self.assertTrue(np.any(frozen))
        self.assertFalse(np.any(frozen & year.land))
        self.assertTrue(np.all(temperature[frozen] < year.freezing_onset_c))

    def test_ice_front_wraps_longitude_but_not_latitude_or_land(self):
        from dataclasses import replace
        year = wy.load_year(self.world)
        land = np.zeros((4, 6), dtype=bool)
        small = replace(year, land=land)
        temperature = np.full(land.shape, -20.0)
        temperature[-1, 0] = 10.0
        edge = wy.ice_edge_mask(small, temperature)
        self.assertTrue(edge[-1, -1], "the front crosses the longitude seam")
        self.assertFalse(edge[0].any(), "the two poles are not adjacent")
        land[-1, 0] = True
        self.assertFalse(wy.ice_edge_mask(small, temperature).any(),
                         "a shoreline or fully frozen ocean is not an ice front")
        land[-1, 0] = False
        temperature[-1, 0] = np.nan
        self.assertFalse(wy.ice_edge_mask(small, temperature).any(),
                         "missing temperature is not open sea")

    def test_bounds_are_stable_across_the_year(self):
        index = wy.year_index(self.world)
        layers = {row["id"]: row for row in index["layers"]}
        self.assertEqual(layers["rain"]["min"], 0.0)
        # The raw scale; the index reads it in millimetres a day.
        self.assertGreaterEqual(wy.load_year(self.world).bounds["rain"][1], 3.9)
        self.assertEqual(layers["pressure"]["min"], -layers["pressure"]["max"])
        self.assertEqual(layers["temperature"]["min"],
                         -layers["temperature"]["max"])
        self.assertEqual(layers["storm"]["max"], 1.0)
        self.assertTrue(layers["tide"]["available"])
        self.assertFalse(layers["tide"]["moves"])


class Frames(Fixture):
    def test_a_frame_is_drawn_up_to_the_radar_from_the_half_resolution_grid(self):
        from PIL import Image
        png = wy.frame_png(self.world, "rain", 3, 12)
        image = Image.open(io.BytesIO(png))
        # The 60 x 30 frame grid, four times larger: the radar's 240 x 120
        # is the most a frame cell is blown up (MAX_DISPLAY_FACTOR).
        self.assertEqual(wy.display_factor((30, 60)), 4)
        self.assertEqual(image.size, (240, 120))
        self.assertEqual(image.mode, "RGB")

    def test_pressure_draws_isobars_and_names_spaced_highs_and_lows(self):
        import dataclasses
        year = wy.load_year(self.world)
        # A copy with weather in it: a high and a low on a gentle slope.
        rows, cols = year.shape
        yy, xx = np.mgrid[:rows, :cols]
        field = (np.linspace(-6, 6, rows)[:, None]
                 + 14 * np.exp(-((yy - rows * 0.3) ** 2 + (xx - cols * 0.3) ** 2) / 20.0)
                 - 14 * np.exp(-((yy - rows * 0.7) ** 2 + (xx - cols * 0.7) ** 2) / 20.0))
        frames = {name: {**fields, "pressure": field.astype(np.float32)}
                  for name, fields in year.frames.items()}
        year = dataclasses.replace(year, frames=frames,
                                   bounds={**year.bounds, "pressure": (-20.0, 20.0)})
        lines = wy.isobar_mask(year, 3, 12, (year.shape[0] * 2, year.shape[1] * 2))
        self.assertTrue(lines.any() and not lines.all())
        centres = wy.pressure_centres(year, 3, 12)
        self.assertLessEqual(len(centres), wy.MAX_CENTRES)
        floor = wy.CENTRE_MIN_INTERVALS * wy.isobar_interval(year)
        self.assertEqual(sorted(c["kind"] for c in centres)[:2], ["H", "L"])
        for centre in centres:
            self.assertEqual(centre["kind"], "H" if centre["hpa"] > 0 else "L")
            self.assertGreaterEqual(abs(centre["hpa"]), floor - 1e-6)
        # The frame the radar shows differs from the bare blend by the lines.
        plain = wy.paint_frame(year, "pressure", 3, 12, factor=2)
        self.assertEqual(plain.shape[:2], lines.shape)

    def test_a_layers_numbers_read_in_the_keys_unit_where_it_is_painted(self):
        year = wy.load_year(self.world)
        rain = wy.layer_values(self.world, "rain", 3, 12)
        self.assertEqual(rain["unit"], "mm/d")
        self.assertEqual(len(rain["values"]), rain["rows"] * rain["cols"])
        self.assertLessEqual(rain["cols"], wy.VALUE_COLUMNS)
        raw = wy.scalar_field(year, "rain", 3, 12)
        self.assertAlmostEqual(rain["values"][0], round(float(raw[0, 0]) * year.rain_mm_day, 2), places=2)
        # A sea-only layer reads nothing over land.
        storm = wy.layer_values(self.world, "storm", 3, 12)
        land = year.land.ravel()
        self.assertTrue(all(value is None for value, dry in zip(storm["values"], land) if dry))

    def test_the_rain_scale_reads_in_millimetres_a_day(self):
        year = wy.load_year(self.world)
        rain = next(row for row in wy.year_index(self.world)["layers"] if row["id"] == "rain")
        self.assertEqual(rain["unit"], "mm/d")
        self.assertAlmostEqual(rain["max"], round(year.bounds["rain"][1] * year.rain_mm_day, 2), places=2)
        # The colours and every reading of the raw field stay as they were.
        self.assertEqual(year.bounds["rain"][0], 0.0)

    def test_an_overlay_is_the_colours_alone_in_the_maps_lens(self):
        from PIL import Image
        year = wy.load_year(self.world)
        rgba = wy.paint_overlay(year, "storm", 3, 12)
        # A sea-only layer leaves the land clear for the map under it.
        self.assertTrue((rgba[year.land, 3] == 0).all())
        self.assertTrue((rgba[~year.land, 3] > 0).any())
        flat = Image.open(io.BytesIO(wy.overlay_webp(self.world, "rain", 3, 12)))
        self.assertEqual(flat.mode, "RGBA")
        self.assertEqual(flat.size, (240, 120))
        # Projected, the corners outside the world are sky.
        round_ = Image.open(io.BytesIO(wy.overlay_webp(
            self.world, "rain", 3, 12, projection="mollweide")))
        self.assertEqual(round_.getpixel((0, 0))[3], 0)

    def test_a_display_frame_blends_cells_and_keeps_the_readings(self):
        year = wy.load_year(self.world)
        coarse = wy.paint_frame(year, "temperature", 2, 12)
        fine = wy.paint_frame(year, "temperature", 2, 12, factor=2)
        self.assertEqual(fine.shape[:2], (coarse.shape[0] * 2, coarse.shape[1] * 2))
        # Blended, not repeated: a 2 x 2 block is not one colour everywhere.
        blocks = fine.reshape(coarse.shape[0], 2, coarse.shape[1], 2, 3)
        self.assertGreater(float(np.ptp(blocks, axis=(1, 3)).mean()), 0.0)
        # The coast is inked at the finer grid, in the coast's colour.
        self.assertTrue((fine == np.array(wy.COAST_RGB, dtype=np.uint8)).all(axis=2).any())

    def test_ice_can_be_left_off_a_frame(self):
        with_ice = wy.frame_png(self.world, "temperature", 0, 12, ice=True)
        without = wy.frame_png(self.world, "temperature", 0, 12, ice=False)
        self.assertNotEqual(with_ice, without)

    def test_ice_edge_preserves_weather_colours_inside_both_polar_caps(self):
        year = wy.load_year(self.world)
        temperature = wy.blended_field(year, "temperature", 0.0)
        # The frames draw the edge of the grown ice (world/sea_ice_year.py),
        # which the open sea's mixed layer keeps inside the freezing air.
        from world.sea_ice_year import extent_mask
        frozen = extent_mask(year, 0.0)
        edge = wy.ice_edge_mask(year, temperature, frozen)
        self.assertTrue(edge.any())
        interior = frozen & ~edge
        self.assertTrue(interior[0].any())
        self.assertTrue(interior[-1].any())
        # The original climate layers retain their precise edge-only overlay.
        # New derived guides/waterway sheets have separate rendering contracts.
        for layer in ('rain','temperature','pressure','wind','storm','tide','itcz'):
            with self.subTest(layer=layer):
                plain = wy.paint_frame(year, layer, 0, 48, ice=False)
                shown = wy.paint_frame(year, layer, 0, 48, ice=True)
                changed = np.any(plain != shown, axis=-1)
                np.testing.assert_array_equal(shown[interior], plain[interior])
                if layer == "tide":
                    self.assertFalse(changed.any())
                else:
                    self.assertTrue(changed.any())
                    self.assertFalse((changed & ~edge).any())

    def test_tide_paints_the_solved_spring_range_over_the_whole_sea(self):
        year = wy.load_year(self.world)
        values = wy.scalar_field(year, "tide", 0, 12)
        self.assertTrue(np.all(values[year.land] == 0))
        self.assertTrue(np.all(values[~year.land] > 0))
        rgb = wy.paint_frame(year, "tide", 0, 12, ice=False)
        base = wy._base_image(year)
        inked = np.all(rgb == np.array(wy.COAST_RGB, dtype=np.uint8), axis=-1)
        painted = np.any(np.abs(rgb.astype(float) - base) > 2, axis=-1) & ~inked
        self.assertFalse(np.any(painted & year.land))

    def test_hourly_sea_level_rises_and_falls_with_the_hour(self):
        index = wy.year_index(self.world, steps=12)
        layer = next(row for row in index["layers"] if row["id"] == "sea_level")
        self.assertTrue(layer["hourly"] and layer["available"])
        year = wy.load_year(self.world)
        early = wy.scalar_field(year, "sea_level", 0, 12, 0.0)
        later = wy.scalar_field(year, "sea_level", 0, 12, 6.0)
        self.assertTrue(np.all(np.isnan(early[year.land])))
        self.assertGreater(float(np.nanmax(np.abs(later - early))), 0.01)
        self.assertNotEqual(wy.frame_png(self.world, "sea_level", 0, 12, hour=0),
                            wy.frame_png(self.world, "sea_level", 0, 12, hour=6))
        # A layer that does not change by the hour ignores it.
        self.assertEqual(wy.frame_png(self.world, "rain", 0, 12, hour=0),
                         wy.frame_png(self.world, "rain", 0, 12, hour=6))
        with self.assertRaises(ValueError):
            wy.frame_png(self.world, "sea_level", 0, 12, hour="noon")

    def test_tide_paints_the_saved_range_over_sea_only_without_a_solved_tide(self):
        year = wy.load_year(self.world)
        held = year.tides
        year.tides = {}
        self.addCleanup(setattr, year, "tides", held)
        rgb = wy.paint_frame(year, "tide", 0, 12, ice=False)
        base = wy._base_image(year)
        inked = np.all(rgb == np.array(wy.COAST_RGB, dtype=np.uint8), axis=-1)
        painted = np.any(np.abs(rgb.astype(float) - base) > 2, axis=-1) & ~inked
        # Nothing on land is painted, and nothing where no range was saved.
        self.assertFalse(np.any(painted & year.land))
        self.assertTrue(np.all(year.coastal_tide_m[painted] > 0))
        # And the coasts with a tide carry the ramp, not the coastline ink.
        ink = np.array(wy.COAST_RGB)
        tidal = year.coast & (year.coastal_tide_m > 0)
        self.assertTrue(np.any(tidal))
        self.assertTrue(np.all(np.any(rgb[tidal] != ink, axis=-1)))

    def test_bad_arguments_are_refused_by_name(self):
        with self.assertRaises(ValueError):
            wy.frame_png(self.world, "not-a-layer", 0, 12)
        with self.assertRaises(ValueError):
            wy.frame_png(self.world, "rain", 12, 12)
        with self.assertRaises(ValueError):
            wy.frame_png(self.world, "rain", 0, 3)
        with self.assertRaises(ValueError):
            wy.frame_png(self.world, "rain", "three", 12)


class Vectors(Fixture):
    def test_wind_vectors_are_thinned_and_rounded(self):
        data = wy.vectors(self.world, "wind", 0, 12, columns=36)
        self.assertLessEqual(data["cols"], 36)
        self.assertLessEqual(data["rows"], 18)
        self.assertGreater(data["cols"], data["rows"])
        self.assertEqual(len(data["u"]), data["rows"])
        self.assertEqual(len(data["u"][0]), data["cols"])
        self.assertAlmostEqual(data["u"][0][0], 4.0, places=1)
        self.assertNotIn("sea", data)
        self.assertEqual(data["units"], "m/s")

    def test_current_vectors_carry_a_sea_mask(self):
        data = wy.vectors(self.world, "current", 0, 12, columns=60)
        self.assertIn("sea", data)
        self.assertEqual(data["units"], "relative vector")
        self.assertIn("not calibrated", data["basis"])
        self.assertEqual(len(data["sea"]), data["rows"])
        self.assertGreater(data["speed_reference"], 0.0)
        flat = [cell for row in data["sea"] for cell in row]
        self.assertIn(0, flat)
        self.assertIn(1, flat)

    def test_unknown_kinds_and_sizes_are_refused(self):
        with self.assertRaises(ValueError):
            wy.vectors(self.world, "tide", 0, 12)
        with self.assertRaises(ValueError):
            wy.vectors(self.world, "wind", 0, 12, columns=10)


class Degradation(unittest.TestCase):
    def test_a_world_without_seasonal_frames_says_so(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory, seasonal=False)
            index = wy.year_index(directory)
            self.assertFalse(index["available"])
            self.assertIn("Re-simulate", index["note"])
            with self.assertRaises(LookupError):
                wy.frame_png(directory, "rain", 0, 12)

    def test_a_world_without_currents_or_tides_marks_them_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory, currents=False, tides=False)
            index = wy.year_index(directory)
            overlays = {row["id"]: row for row in index["overlays"]}
            layers = {row["id"]: row for row in index["layers"]}
            self.assertFalse(overlays["current"]["available"])
            self.assertFalse(layers["tide"]["available"])
            with self.assertRaises(LookupError):
                wy.vectors(directory, "current", 0, 12)

    def test_a_missing_world_is_a_file_error(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                wy.year_index(directory)


if __name__ == "__main__":
    unittest.main()


def test_wind_map_reads_saved_belts_reversals_pressure_and_convergence(tmp_path):
    from dataclasses import replace
    from world.wind_map import reading, symbols

    world = build_world(tmp_path, 120, 240)
    year = wy.load_year(world)
    _, width = year.shape
    latitude = year.latitude_deg[:, None]
    longitude = np.linspace(-180, 180, width, endpoint=False)[None, :]
    tropical = np.exp(-(latitude / 9.) ** 2)
    pressure = (14 * np.exp(-((latitude - 28) ** 2 + (longitude + 48) ** 2) / 200)
                - 15 * np.exp(-((latitude + 28) ** 2 + (longitude - 48) ** 2) / 200))
    wind = np.broadcast_to(np.where((np.abs(latitude) > 31) & (np.abs(latitude) < 63), 7., -7.), year.shape)
    frames = {name: {**saved, 'pressure': pressure, 'wind_u': wind * (-1 if index == 2 else 1),
                     'wind_v': np.broadcast_to(-latitude * tropical * .7, year.shape),
                     'precip_raw': np.broadcast_to(tropical + .08, year.shape) * (0.05 if index == 2 else 1)}
              for index, (name, saved) in enumerate(year.frames.items())}
    land = (np.abs(latitude) < 15) & (np.abs(longitude) < 60)
    year = replace(year, frames=frames, land=land)
    frame = reading(year, 0, 12)
    assert {'trade', 'mid', 'polar', 'monsoon'} <= set(np.unique(frame['family']))
    assert {'H', 'L'} == {centre['kind'] for centre in frame['centres']}
    assert np.max(np.abs(frame['itcz'][np.isfinite(frame['itcz'])])) < 7
    assert not np.any(reading(year, 6, 12)['family'] == 'monsoon')
    fixed = replace(year, orbit={**year.orbit, 'illumination_mode': 'fixed'})
    assert set(symbols(fixed)) == {'wind', 'pressure'}
    assert np.all(reading(fixed, 0, 12)['family'] == 'wind')


def test_wind_map_exports_the_same_season_as_a_png_and_as_vector(tmp_path):
    from PIL import Image
    from studio_routes.world_climate_reads import get_weather_year_frame

    world = build_world(tmp_path)
    saved = (tmp_path / 'world_data.npz').read_bytes()
    index = wy.year_index(world)
    layer = next(row for row in index['layers'] if row['id'] == 'wind_map')
    assert {'trade', 'monsoon', 'pressure', 'itcz'} <= {row['id'] for row in layer['key']}
    assert wy.frame_png(world, 'wind_map', 0, 12) != wy.frame_png(world, 'wind_map', 6, 12)
    assert wy.paint_overlay(wy.load_year(world), 'wind_map', 0, 12).shape == (30, 60, 4)
    for fmt in ('svg', 'png'):
        response = get_weather_year_frame('w', world, {
            'layer': ['wind_map'], 'format': [fmt], 'step': ['6'],
            'revision': [index['source_revision']],
        }, {})
        assert response.status == 200
        assert response.download_name == f'wind-map.{fmt}'
        if fmt == 'svg':
            assert b'<image' not in response.body
            assert b'Trade winds' in response.body and b'northern summer' in response.body
            (tmp_path / 'wind-map.svg').write_bytes(response.body)
        else:
            assert Image.open(io.BytesIO(response.body)).size == (1800, 1162)
    assert (tmp_path / 'world_data.npz').read_bytes() == saved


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
    with open(os.path.join(directory, "flat_world.json"), "w", encoding="utf-8") as handle:
        json.dump({"edge": "sea", "grid": {"width": 120, "height": 60}}, handle)


def _year_words(directory):
    index = wy.year_index(directory)
    said = []
    for layer in index.get("layers") or []:
        said.append(str(layer.get("note") or ""))
        said.append(str(layer.get("label") or ""))
        for row in layer.get("key") or []:
            said.append(str(row.get("label") or ""))
    for overlay in index.get("overlays") or []:
        said.append(str(overlay.get("note") or ""))
    said.append(str(index.get("note") or ""))
    return " ".join(said).lower()


class ShapeWordTests(unittest.TestCase):
    """A disc has a hub and a rim; a flat sheet has a middle. Neither has a latitude."""

    def test_a_globe_year_still_speaks_of_the_equator_and_latitude(self):
        with tempfile.TemporaryDirectory() as directory:
            said = _year_words(build_world(directory))
        self.assertIn("equator", said)
        self.assertIn("latitude", said)

    def test_a_disc_year_speaks_of_the_hub_and_the_rim(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory)
            _mark_disc(directory)
            said = _year_words(directory)
        for word in ("latitude", "equator", "longitude", "hemisphere", "great-circle"):
            self.assertNotIn(word, said)
        self.assertNotIn("polar", said)
        self.assertTrue("hub" in said or "rim" in said)

    def test_a_flat_year_speaks_of_the_sheet(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory)
            _mark_flat(directory)
            said = _year_words(directory)
        for word in ("latitude", "equator", "longitude", "hemisphere", "great-circle"):
            self.assertNotIn(word, said)
        self.assertNotIn("polar", said)
        self.assertIn("sheet", said)
