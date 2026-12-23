"""A seeded year of storms: plausible, reproducible, never a forecast.

What has to hold:

* the same weather seed gives byte-identical events; a different seed does not;
* the weather seed defaults to the world seed and never touches the world;
* cyclones are born over sea, in the storm-prone band, and steered by the
  solved winds plus beta drift, so they move and stay within a day's reach;
* a landfall is recorded exactly where a track crosses from sea to land, with
  that coast's tidal range beside it;
* the frequency dial scales counts, the intensity dial scales peak winds, and
  zero variability means no sea-surface offset and no wander;
* each event knows which scrubber steps it is alive in;
* the day clock inverts the calendar placement of the solver's phases;
* a world without seasonal frames says so.
"""

import json
import os
import tempfile
import unittest

import numpy as np

from world import weather_events as we
from world import weather_year as wy

SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def build_world(directory, height=90, width=180, seasonal=True,
                eccentricity=0.0, periapsis=0.0, warm=True):
    """A warm ocean world with one mid-latitude continent and a tropical isle."""
    elevation = np.full((height, width), -3000.0)
    elevation[18:40, 50:110] = 300.0     # a northern continent, 10N..54N
    elevation[46:52, 120:132] = 150.0    # a tropical island south of the equator
    land = elevation > 0.0
    latitude = np.linspace(90, -90, height, endpoint=False)[:, None] - 1.0
    base = (31.0 if warm else 20.0) - 0.55 * np.abs(latitude) + np.zeros((1, width))
    temperature = base - np.maximum(elevation, 0.0) / 1000.0 * 6.2
    fields = {
        "elevation": elevation,
        "land": land,
        "temp_annual": temperature,
        "precip_annual": np.full((height, width), 900.0),
        "current_u": np.where(land, 0.0, 0.2),
        "current_v": np.zeros((height, width)),
    }
    tide = np.zeros((height, width))
    tide[17, 50:110] = 6.0
    tide[40, 50:110] = 2.0
    fields["coastal_tidal_range_m"] = tide
    half = (height // 2, width // 2)
    if seasonal:
        lat_half = latitude[:half[0] * 2:2]
        for index, name in enumerate(SEASONS):
            swing = [-6.0, 0.0, 6.0, 0.0][index] * np.sign(lat_half + 1e-9)
            small = temperature[:half[0] * 2:2, :half[1] * 2:2] + swing
            fields[f"season_{name}_temperature"] = small.astype(np.float16)
            fields[f"season_{name}_pressure"] = (
                -4.0 * np.cos(np.deg2rad(lat_half)) * np.ones((1, half[1]))
            ).astype(np.float16)
            # Trades blow west inside 30 degrees, westerlies east beyond.
            u = np.where(np.abs(lat_half) < 30.0, -6.0, 9.0) * np.ones((1, half[1]))
            v = np.where(lat_half > 0, -1.5, 1.5) * np.ones((1, half[1]))
            fields[f"season_{name}_wind_u"] = u.astype(np.float16)
            fields[f"season_{name}_wind_v"] = v.astype(np.float16)
            fields[f"season_{name}_precip_raw"] = np.full(half, 2.0, dtype=np.float16)
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"seed": 31337, "radius_km": 6371.0, "axial_tilt_deg": 23.4,
                   "width": width, "height": height,
                   "year_length_days": 365.25, "day_length_hours": 24.0,
                   "moon_orbital_period_days": 27.3,
                   "orbital_eccentricity": eccentricity,
                   "longitude_of_periapsis_deg": (periapsis + 90.0) % 360.0,
                   "ocean_salinity_ppt": 35.0, "seasons": list(SEASONS)},
                  handle)
    with open(os.path.join(directory, "world.json"), "w",
              encoding="utf-8") as handle:
        json.dump({"id": "w1", "name": "Storm Test World"}, handle)
    return directory


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.world = build_world(cls.tmp.name)
        cls.year = we.weather_events(cls.world, seed=11, steps=12)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class Reproducibility(Fixture):
    def test_the_same_seed_is_the_same_year_and_another_seed_is_not(self):
        again = we.weather_events(self.world, seed=11, steps=12)
        self.assertEqual(json.dumps(self.year, sort_keys=True),
                         json.dumps(again, sort_keys=True))
        other = we.weather_events(self.world, seed=12, steps=12)
        self.assertNotEqual([e["genesis"] for e in self.year["events"]],
                            [e["genesis"] for e in other["events"]])

    def test_the_seed_defaults_to_the_world_seed(self):
        default = we.weather_events(self.world, steps=12)
        self.assertEqual(default["seed"], 31337)
        self.assertEqual(default["world_seed"], 31337)
        self.assertEqual(self.year["world_seed"], 31337)
        self.assertEqual(self.year["seed"], 11)

    def test_nothing_is_written_beside_the_world(self):
        before = sorted(os.listdir(self.world))
        we.weather_events(self.world, seed=99, steps=12)
        self.assertEqual(sorted(os.listdir(self.world)), before)

    def test_bad_arguments_are_refused_by_name(self):
        with self.assertRaises(ValueError):
            we.weather_events(self.world, seed="storm")
        with self.assertRaises(ValueError):
            we.weather_events(self.world, seed=-1)
        with self.assertRaises(ValueError):
            we.weather_events(self.world, frequency=9)
        with self.assertRaises(ValueError):
            we.weather_events(self.world, variability="lots")


class Cyclones(Fixture):
    def cyclones(self):
        return [e for e in self.year["events"] if e["kind"] == "cyclone"]

    def test_a_warm_ocean_world_gets_a_season_of_cyclones(self):
        cyclones = self.cyclones()
        self.assertGreater(len(cyclones), 10)
        self.assertEqual(self.year["summary"]["cyclones"], len(cyclones))
        self.assertGreater(self.year["character"]["expected_cyclones"], 0)

    def test_cyclones_are_born_over_storm_prone_sea(self):
        year = wy.load_year(self.world)
        for event in self.cyclones():
            row, col = we._cell_of(year, event["genesis"]["lat"], event["genesis"]["lon"])
            self.assertFalse(year.land[row, col], event["id"])
            self.assertGreaterEqual(abs(event["genesis"]["lat"]), we_min_lat())
            self.assertLessEqual(abs(event["genesis"]["lat"]), 40.0)

    def test_tracks_move_every_day_and_drift_poleward(self):
        shifts = []
        for event in self.cyclones():
            track = event["track"]
            for a, b in zip(track, track[1:]):
                self.assertLessEqual(abs(b["lat"] - a["lat"]), we.MAX_DEGREES_PER_DAY + 0.01)
                self.assertEqual(round((b["day"] - a["day"]) % 365.25, 2), 1.0)
            if len(track) >= 4:
                shifts.append(abs(track[-1]["lat"]) - abs(track[0]["lat"]))
        self.assertGreater(np.mean(shifts), 0.0, "beta drift carries storms poleward")

    def test_winds_rise_over_warm_sea_and_die_over_land(self):
        for event in self.cyclones():
            track = event["track"]
            self.assertEqual(track[0]["wind"], we.CYCLONE_BIRTH_WIND)
            self.assertEqual(event["peak_wind"], max(p["wind"] for p in track))
            self.assertEqual(event["category"], we.category_for(event["peak_wind"]))
            for a, b in zip(track, track[1:]):
                if a["land"]:
                    self.assertLess(b["wind"], a["wind"])
            self.assertLessEqual(event["days"], we.CYCLONE_MAX_DAYS)

    def test_a_landfall_is_where_sea_becomes_land_with_that_coasts_tide(self):
        year = wy.load_year(self.world)
        seen = 0
        for event in self.year["events"]:
            track = event["track"]
            crossings = [b for a, b in zip(track, track[1:]) if b["land"] and not a["land"]]
            first_land = [] if not track or not track[0]["land"] else [track[0]]
            expected = len(first_land) + len(crossings)
            recorded = event["landfalls"]
            self.assertLessEqual(len(recorded), expected)
            for landfall in recorded:
                seen += 1
                row, col = we._cell_of(year, landfall["lat"], landfall["lon"])
                self.assertTrue(year.land[row, col])
                self.assertEqual(landfall["tide_range_m"], round(we._tide_near(year, row, col), 1))
                self.assertGreaterEqual(landfall["surge_scale"], 0.0)
        self.assertGreater(seen, 0, "a continent in the trades takes landfalls")
        self.assertEqual(self.year["summary"]["landfalls"], seen)


class Room(Fixture):
    """A storm is one size on every world, so a year's count follows the
    world's area and its year's length in hours."""

    def _expected(self, **changes):
        import dataclasses
        from unittest import mock
        saved = we.load_year(self.world)
        orbit = {**saved.orbit, **{k: v for k, v in changes.items() if k in saved.orbit}}
        year = dataclasses.replace(saved, orbit=orbit, radius_km=changes.get("radius_km", saved.radius_km))
        with mock.patch.object(we, "load_year", lambda *_args, **_kwargs: year):
            return year, we.weather_events(self.world, seed=11, steps=12, variability=0)

    def test_earth_has_room_for_one_earth(self):
        self.assertAlmostEqual(we.storm_room(we.load_year(self.world)), 1.0, places=2)

    def test_a_small_world_has_fewer_and_a_large_one_more(self):
        whole = self.year["character"]["expected_frontal"]
        _year, small = self._expected(radius_km=6371.0 / 4)
        _year, large = self._expected(radius_km=6371.0 * 1.5)
        self.assertAlmostEqual(small["character"]["expected_frontal"], whole / 16, delta=0.2)
        self.assertAlmostEqual(large["character"]["expected_frontal"], whole * 2.25, delta=1.0)
        self.assertEqual(str(large["note"]), str(self.year["note"]))

    def test_the_largest_world_lists_part_of_its_storms_and_says_so(self):
        _year, giant = self._expected(radius_km=40000.0)
        self.assertAlmostEqual(giant["character"]["expected_frontal"],
                               self.year["character"]["expected_frontal"] * we.STORM_ROOM_MOST, delta=3.0)
        self.assertIn("one in 10 is drawn", str(giant["note"]))
        self.assertIn("join", giant["i18n"]["note"])

    def test_a_short_year_has_a_short_years_storms(self):
        _year, short = self._expected(year_length_days=36.525)
        self.assertAlmostEqual(short["character"]["expected_frontal"],
                               self.year["character"]["expected_frontal"] / 10, delta=2.0)

    def test_an_edged_sheet_is_reached_by_storms_from_beyond_it(self):
        import dataclasses
        from world.planar_grid import Sheet
        year = we.load_year(self.world)
        open_sheet = dataclasses.replace(year, sheet=Sheet(2000.0, 2000.0))
        wrapped = dataclasses.replace(year, sheet=Sheet(2000.0, 2000.0, wraps=True))
        self.assertAlmostEqual(we.storm_room(wrapped), 4e6 / we.EARTH_AREA_KM2, places=4)
        self.assertAlmostEqual(we.storm_room(open_sheet),
                               (4e6 + 8000.0 * 3000.0 / 3.14159265) / we.EARTH_AREA_KM2, places=4)


class Dials(Fixture):
    def test_frequency_scales_the_expected_counts(self):
        quiet = we.weather_events(self.world, seed=11, steps=12, frequency=0.5, variability=0)
        busy = we.weather_events(self.world, seed=11, steps=12, frequency=2.0, variability=0)
        self.assertAlmostEqual(busy["character"]["expected_cyclones"],
                               4 * quiet["character"]["expected_cyclones"], places=0)
        self.assertGreater(busy["summary"]["cyclones"], quiet["summary"]["cyclones"])
        none = we.weather_events(self.world, seed=11, steps=12, frequency=0.0)
        self.assertEqual(none["summary"]["cyclones"] + none["summary"]["frontal"], 0)

    def test_intensity_scales_peak_winds(self):
        mild = we.weather_events(self.world, seed=11, steps=12, intensity=0.5, variability=0)
        wild = we.weather_events(self.world, seed=11, steps=12, intensity=2.0, variability=0)
        mild_peak = max(e["peak_wind"] for e in mild["events"] if e["kind"] == "cyclone")
        wild_peak = max(e["peak_wind"] for e in wild["events"] if e["kind"] == "cyclone")
        self.assertGreater(wild_peak, mild_peak)
        self.assertLessEqual(wild_peak, we.CYCLONE_CAP_WIND * (2.0 ** 0.5) + 1e-6)

    def test_zero_variability_is_the_climatology_itself(self):
        still = we.weather_events(self.world, seed=11, steps=12, variability=0.0)
        self.assertEqual(still["character"]["sea_offset_c"], 0.0)
        self.assertEqual(still["character"]["track_wander_ms"], 0.0)
        lively = we.weather_events(self.world, seed=11, steps=12, variability=1.0)
        self.assertNotEqual(lively["character"]["sea_offset_c"], 0.0)
        self.assertGreater(lively["character"]["track_wander_ms"], 0.0)


class Steps(Fixture):
    def test_every_event_knows_the_steps_it_lives_in(self):
        index = wy.year_index(self.world, steps=12)
        days = [row["day_of_year"] for row in index["dates"]]
        for event in self.year["events"]:
            self.assertTrue(event["steps"], event["id"])
            for step in event["steps"]:
                start = days[step]
                end = days[(step + 1) % 12]
                window = (end - start) % 365.25 or 365.25
                offset = (event["start_day"] - start) % 365.25
                self.assertTrue(offset < window or offset + event["days"] > 365.25,
                                (event["id"], step))

    def test_frontal_storms_live_in_the_westerlies_for_a_few_days(self):
        fronts = [e for e in self.year["events"] if e["kind"] == "frontal"]
        self.assertGreater(len(fronts), 5)
        for event in fronts:
            self.assertGreaterEqual(abs(event["genesis"]["lat"]), we.FRONTAL_MIN_LATITUDE_DEG - 8.0)
            self.assertTrue(we.FRONTAL_DAYS_RANGE[0] <= event["days"] <= we.FRONTAL_DAYS_RANGE[1])
            self.assertEqual(event["category"], "gale")
            self.assertIsNone(event["name"])

    def test_cyclones_carry_names_and_dates(self):
        names = [e["name"] for e in self.year["events"] if e["kind"] == "cyclone"]
        self.assertTrue(all(names))
        self.assertEqual(len(names), len(set(names)), "no two storms share a name")
        first = next(e for e in self.year["events"] if e["kind"] == "cyclone")
        self.assertIn("Day", first["date"])


class Clock(unittest.TestCase):
    def test_the_day_clock_inverts_the_calendar_placement(self):
        for eccentricity, periapsis in ((0.0, 0.0), (0.3, 120.0)):
            with tempfile.TemporaryDirectory() as directory:
                build_world(directory, eccentricity=eccentricity, periapsis=periapsis)
                year = wy.load_year(directory)
                clock = we.DayClock(year)
                for phase in (0.0, 0.1, 0.25, 0.5, 0.77, 0.999):
                    day = clock.day_for_phase(phase)
                    self.assertAlmostEqual(clock.phase_for_day(day), phase, places=3)
                self.assertAlmostEqual(
                    clock.day_for_phase(0.0),
                    wy.step_date(year, 0, 12)["day_of_year"], places=1)


class Degradation(unittest.TestCase):
    def test_a_world_without_seasonal_frames_says_so(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory, seasonal=False)
            result = we.weather_events(directory, seed=1)
        self.assertFalse(result["available"])
        self.assertIn("Re-simulate", result["note"])

    def test_a_cold_world_has_no_cyclones_but_still_has_fronts(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory, warm=False)
            result = we.weather_events(directory, seed=1, variability=0.0)
        self.assertEqual(result["summary"]["cyclones"], 0)
        self.assertIsNone(result["summary"]["strongest"])
        self.assertGreater(result["summary"]["frontal"], 0)


def _forced(directory, **response):
    with open(os.path.join(directory, "orbital_forcing.json"), "w", encoding="utf-8") as handle:
        json.dump({"climate_response": response}, handle)


class RelativeSeaWarmth(unittest.TestCase):
    """A cyclone needs sea warm for its own climate. The same world cooled
    11 °C everywhere by a fainter star breeds the warm world's storms, not
    none; cooled with no forcing behind it (its own geography), it stays
    calm; and Earth's settings, which force nothing, change nothing."""

    def test_a_fainter_stars_world_keeps_its_cyclones(self):
        with tempfile.TemporaryDirectory() as warm_dir, tempfile.TemporaryDirectory() as cold_dir:
            build_world(warm_dir)
            build_world(cold_dir, warm=False)
            _forced(cold_dir, radiative_temperature_offset_c=-6.0,
                    greenhouse_temperature_offset_c=-5.0,
                    pressure_temperature_offset_c=0.0,
                    ice_target_temperature_offset_c=0.0)
            warm = we.weather_events(warm_dir, seed=11, steps=12, variability=0.0)
            cold = we.weather_events(cold_dir, seed=11, steps=12, variability=0.0)
            self.assertEqual(wy.load_year(cold_dir).storm_shift_c, -11.0)
        self.assertGreater(warm["summary"]["cyclones"], 0)
        self.assertAlmostEqual(cold["character"]["cyclone_potential"],
                               warm["character"]["cyclone_potential"], places=2)
        self.assertGreater(cold["summary"]["cyclones"], 0)

    def test_earths_settings_shift_nothing(self):
        with tempfile.TemporaryDirectory() as plain, tempfile.TemporaryDirectory() as earth:
            build_world(plain)
            build_world(earth)
            _forced(earth, radiative_temperature_offset_c=0.0, pressure_temperature_offset_c=0.0,
                    greenhouse_temperature_offset_c=0.0, ice_target_temperature_offset_c=0.0)
            self.assertEqual(wy.storm_warmth_shift_c(earth), 0.0)
            self.assertEqual(json.dumps(we.weather_events(plain, seed=11, steps=12)["events"]),
                             json.dumps(we.weather_events(earth, seed=11, steps=12)["events"]))


def we_min_lat():
    return wy.STORM_MIN_LATITUDE_DEG


if __name__ == "__main__":
    unittest.main()
