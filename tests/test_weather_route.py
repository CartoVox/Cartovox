"""Weather along a solved journey, by the day it leaves.

What has to hold:

* the route is walked at an even pace, wrapping the seam, and each day is read
  from the solved seasons at the calendar day it falls on;
* a following wind shortens a sailing passage and a headwind lengthens it,
  while a land journey ignores the wind;
* sea ice, rain and storm-prone sea are counted only where the route is;
* a storm of the seeded year that passes within reach is an encounter, and
  the same seed always gives the same encounters;
* the departure sweep covers the year and ranks its kindest departures;
* tides at the ports follow the moon: springs at new and full, neaps at the
  quarters, and neither on a world without a moon;
* bad input is refused by name and a world without seasons says so.
"""

import json
import os
import tempfile
import unittest

import numpy as np

from world import weather_route as wr
from world import weather_year as wy

SEASONS = ("midwinter", "spring", "midsummer", "autumn")


def build_world(directory, height=90, width=180, seasonal=True, wind_east=True):
    """A warm ocean world with one continent, tides on its coasts, and a
    band of westerlies (or easterlies) everywhere so wind tests are exact."""
    elevation = np.full((height, width), -3000.0)
    elevation[18:40, 50:110] = 300.0
    land = elevation > 0.0
    latitude = np.linspace(90, -90, height, endpoint=False)[:, None] - 1.0
    temperature = 31.0 - 0.55 * np.abs(latitude) + np.zeros((1, width))
    temperature = temperature - np.maximum(elevation, 0.0) / 1000.0 * 6.2
    fields = {
        "elevation": elevation, "land": land, "temp_annual": temperature,
        "precip_annual": np.full((height, width), 900.0),
        "current_u": np.where(land, 0.0, 0.2), "current_v": np.zeros((height, width)),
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
            fields[f"season_{name}_pressure"] = np.zeros(half, dtype=np.float16)
            speed = 8.0 if wind_east else -8.0
            fields[f"season_{name}_wind_u"] = np.full(half, speed, dtype=np.float16)
            fields[f"season_{name}_wind_v"] = np.zeros(half, dtype=np.float16)
            rain = np.full(half, 0.5 + 2.0 * (index == 2), dtype=np.float16)
            fields[f"season_{name}_precip_raw"] = rain
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump({"seed": 777, "radius_km": 6371.0, "axial_tilt_deg": 23.4,
                   "width": width, "height": height, "year_length_days": 365.25,
                   "day_length_hours": 24.0, "moon_orbital_period_days": 27.3,
                   "orbital_eccentricity": 0.0, "longitude_of_periapsis_deg": 90.0,
                   "ocean_salinity_ppt": 35.0, "seasons": list(SEASONS)}, handle)
    with open(os.path.join(directory, "world.json"), "w", encoding="utf-8") as handle:
        json.dump({"id": "w1", "name": "Route Test World"}, handle)
    return directory


#: An eastbound sea passage along 20 S, well clear of the continent.
EASTBOUND = [[-60.0, -20.0], [-30.0, -20.0], [0.0, -20.0], [30.0, -20.0]]
WESTBOUND = list(reversed(EASTBOUND))


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.world = build_world(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class Walking(Fixture):
    def test_the_walk_paces_the_route_and_wraps_the_seam(self):
        walk = wr.RouteWalk([(170.0, 0.0), (-170.0, 0.0)], 6371.0)
        self.assertAlmostEqual(walk.total_km, 2 * np.pi * 6371.0 * 20 / 360, places=0)
        lat, lon, east, north = walk.position(0.5)
        self.assertAlmostEqual(lat, 0.0)
        self.assertAlmostEqual(abs(lon), 180.0, places=3)
        self.assertGreater(east, 0.99)
        self.assertAlmostEqual(north, 0.0)

    def test_each_day_is_dated_and_read_where_the_party_is(self):
        result = wr.route_weather(self.world, EASTBOUND, 20, mode="ship",
                                  departure_day=10, seed=1, variability=0)
        timeline = result["chosen"]["timeline"]
        self.assertLess(len(timeline), 21)
        summary = result["chosen"]["summary"]
        self.assertAlmostEqual(timeline[-1]["day"], summary["adjusted_days"], delta=0.051)
        self.assertEqual(timeline[0]["day_of_year"], 10.0)
        self.assertEqual(timeline[-1]["day_of_year"], summary["arrival_day"])
        self.assertEqual(timeline[0]["lon"], -60.0)
        self.assertEqual(timeline[-1]["lon"], 30.0)
        self.assertTrue(all(row["at_sea"] for row in timeline))
        self.assertTrue(all(row["wind_ms"] == 8.0 for row in timeline))
        self.assertTrue(all(row["wind_toward"] == "E" for row in timeline))
        self.assertIn("Day 11", timeline[0]["date"])


class Wind(Fixture):
    def test_a_following_wind_shortens_a_passage_and_a_headwind_lengthens_it(self):
        with_wind = wr.route_weather(self.world, EASTBOUND, 20, mode="ship",
                                     departure_day=0, seed=1, variability=0)
        against = wr.route_weather(self.world, WESTBOUND, 20, mode="ship",
                                   departure_day=0, seed=1, variability=0)
        helped = with_wind["chosen"]["summary"]
        fought = against["chosen"]["summary"]
        self.assertAlmostEqual(helped["mean_alignment"], 1.0, places=2)
        self.assertAlmostEqual(fought["mean_alignment"], -1.0, places=2)
        self.assertLess(helped["adjusted_days"], 20)
        self.assertGreater(fought["adjusted_days"], 20)
        self.assertEqual(fought["headwind_share"], 1.0)
        self.assertEqual(helped["headwind_share"], 0.0)

    def test_a_land_journey_ignores_the_wind(self):
        result = wr.route_weather(self.world, WESTBOUND, 20, mode="foot",
                                  departure_day=0, seed=1, variability=0)
        summary = result["chosen"]["summary"]
        self.assertEqual(summary["wind_effect_pct"], 0.0)
        self.assertEqual(summary["adjusted_days"], 20.0)
        self.assertIsNone(result["tides"])


class Hazards(Fixture):
    def test_rain_ice_and_storm_prone_sea_follow_the_season_and_the_place(self):
        # Midsummer (day ~ 91) is the wet season in this fixture.
        wet = wr.route_weather(self.world, EASTBOUND, 10, mode="ship",
                               departure_day=91, seed=1, variability=0)
        dry = wr.route_weather(self.world, EASTBOUND, 10, mode="ship",
                               departure_day=273, seed=1, variability=0)
        self.assertGreater(wet["chosen"]["summary"]["wet_share"], dry["chosen"]["summary"]["wet_share"])
        # A polar passage sits in ice; a tropical one over storm-prone sea.
        polar = wr.route_weather(self.world, [[-60, -80], [0, -80]], 10, mode="ship",
                                 departure_day=0, seed=1, variability=0)
        self.assertGreater(polar["chosen"]["summary"]["ice_days"], 0)
        self.assertEqual(polar["chosen"]["summary"]["storm_index_mean"], 0.0)
        # Eight degrees south: warm enough to feed a storm, far enough to spin.
        tropical = wr.route_weather(self.world, [[-60, -8], [30, -8]], 10, mode="ship",
                                    departure_day=0, seed=1, variability=0)
        self.assertGreater(tropical["chosen"]["summary"]["storm_index_mean"], 0.0)
        self.assertEqual(tropical["chosen"]["summary"]["ice_days"], 0)
        self.assertIn(tropical["chosen"]["summary"]["verdict"],
                      ("fair", "unsettled", "dangerous"))

    def test_finer_ground_decides_whether_a_day_is_at_sea(self):
        # A region map's coast road over cells the planet calls polar sea:
        # its ground says land, so no day is at sea or in sea ice (a tester's
        # land journey ended "at sea · sea ice" on its last day).
        route = [[-60, -80], [0, -80]]
        planet = wr.route_weather(self.world, route, 10, mode="foot",
                                  departure_day=0, seed=1, variability=0)
        self.assertTrue(any(row["ice"] for row in planet["chosen"]["timeline"]))
        ashore = wr.route_weather(self.world, route, 10, mode="foot", departure_day=0,
                                  seed=1, variability=0, sea_at=lambda lat, lon: False)
        rows = ashore["chosen"]["timeline"]
        self.assertFalse(any(row["at_sea"] or row["ice"] for row in rows))
        self.assertEqual(ashore["chosen"]["summary"]["ice_days"], 0)
        self.assertEqual(ashore["chosen"]["summary"]["sea_days"], 0)
        self.assertTrue(all(row["ice_days"] == 0 for row in ashore["sweep"]))
        # Off the finer ground (None), the planet's cells decide as before.
        outside = wr.route_weather(self.world, route, 10, mode="foot", departure_day=0,
                                   seed=1, variability=0, sea_at=lambda lat, lon: None)
        self.assertEqual(outside["chosen"]["summary"], planet["chosen"]["summary"])


class Storms(Fixture):
    def test_a_storm_within_reach_is_an_encounter_and_the_seed_repeats_it(self):
        field = wr.StormField([{
            "id": "cyclone-1", "name": "Aster", "kind": "cyclone", "category": "category 2",
            "track": [{"day": 5.0, "lat": -20.0, "lon": -30.0, "wind": 40.0},
                      {"day": 6.0, "lat": -18.0, "lon": -32.0, "wind": 45.0}],
        }, {
            "id": "frontal-2", "name": None, "kind": "frontal", "category": "gale",
            "track": [{"day": 5.0, "lat": 50.0, "lon": -30.0, "wind": 25.0}],
        }])
        near = field.near(5.0, -20.0, -29.0, 365.25, 6371.0)
        self.assertEqual([row["id"] for row in near], ["cyclone-1"])
        self.assertLess(near[0]["distance_km"], 120)
        self.assertEqual(field.near(20.0, -20.0, -29.0, 365.25, 6371.0), [])
        self.assertEqual(field.near(5.0, 50.0, -20.0, 365.25, 6371.0), [],
                         "a front 700 km away is out of reach")
        first = wr.route_weather(self.world, EASTBOUND, 30, mode="ship",
                                 departure_day=0, seed=5, frequency=3.0)
        again = wr.route_weather(self.world, EASTBOUND, 30, mode="ship",
                                 departure_day=0, seed=5, frequency=3.0)
        self.assertEqual(json.dumps(first["chosen"], sort_keys=True),
                         json.dumps(again["chosen"], sort_keys=True))
        self.assertEqual(first["seed"], 5)
        any_hits = sum(row["cyclones"] + row["fronts"] for row in first["sweep"])
        self.assertGreater(any_hits, 0, "a busy year crosses a month-long passage somewhere")
        for row in first["chosen"]["encounters"]:
            self.assertLessEqual(row["day"], 30)
            self.assertIn(row["kind"], ("cyclone", "frontal"))

    def test_the_seed_defaults_to_the_world_seed(self):
        result = wr.route_weather(self.world, EASTBOUND, 5, mode="ship")
        self.assertEqual(result["seed"], 777)
        self.assertEqual(result["chosen"]["summary"]["departure_day"], 0.0)


class Sweep(Fixture):
    def test_the_sweep_covers_the_year_and_ranks_its_kindest_departures(self):
        result = wr.route_weather(self.world, EASTBOUND, 20, mode="ship",
                                  departure_day=0, seed=1, sweep=12, variability=0)
        sweep = result["sweep"]
        self.assertEqual(len(sweep), 12)
        self.assertEqual([row["index"] for row in sweep], list(range(12)))
        days = [row["departure_day"] for row in sweep]
        self.assertEqual(days[0], 0.0)
        self.assertTrue(all(b > a for a, b in zip(days, days[1:])))
        best = result["best_departures"]
        self.assertEqual(len(best), 3)
        self.assertTrue(all(a["risk"] <= b["risk"] for a, b in zip(best, best[1:])))
        self.assertGreaterEqual(result["worst_departure"]["risk"], best[-1]["risk"])
        self.assertEqual(result["year_days"], 365.25)


class Tides(Fixture):
    def test_tides_follow_the_moon(self):
        self.assertEqual(wr._moon_state(0.0)[0], "spring tide")
        self.assertEqual(wr._moon_state(0.5)[0], "spring tide")
        self.assertEqual(wr._moon_state(0.25)[0], "neap tide")
        self.assertEqual(wr._moon_state(0.75)[0], "neap tide")
        self.assertEqual(wr._moon_state(0.15)[0], "between springs and neaps")
        self.assertGreater(wr._moon_state(0.0)[1], wr._moon_state(0.25)[1])
        self.assertEqual(wr._moon_state(None), ("no spring or neap tides", 1.0))

    def test_ports_report_their_range_and_the_next_spring_tide(self):
        # Leave from the northern coast of the continent (6 m coast) and
        # arrive on its southern coast (2 m coast).
        route = [[-60.0, 54.0], [-70.0, 40.0], [-70.0, 5.0], [-60.0, 10.0]]
        result = wr.route_weather(self.world, route, 12, mode="ship",
                                  departure_day=0, seed=1, variability=0,
                                  start_name="Northhaven", end_name="Southreach")
        tides = result["tides"]
        self.assertEqual([row["name"] for row in tides], ["Northhaven", "Southreach"])
        self.assertEqual(tides[0]["typical_range_m"], 6.0)
        self.assertEqual(tides[1]["typical_range_m"], 2.0)
        for row in tides:
            self.assertIn(row["state"], ("spring tide", "neap tide",
                                         "between springs and neaps"))
            self.assertLessEqual(row["expected_range_m"], row["typical_range_m"])
            self.assertLessEqual(row["days_to_next_spring_tide"], 27.3 / 2 + 0.1)

    def test_a_moonless_world_has_no_springs_or_neaps(self):
        route = [[-60.0, 54.0], [-70.0, 40.0], [-70.0, 5.0], [-60.0, 10.0]]
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory)
            path = os.path.join(directory, "world_config.json")
            with open(path, encoding="utf-8") as handle:
                config = json.load(handle)
            config["moon_mass_lunar"] = 0.0
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(config, handle)
            result = wr.route_weather(directory, route, 12, mode="ship",
                                      departure_day=0, seed=1, variability=0,
                                      start_name="Northhaven", end_name="Southreach")
        for row in result["tides"]:
            self.assertEqual(row["state"], "no spring or neap tides")
            self.assertIsNone(row["moon_phase"])
            self.assertIsNone(row["days_to_next_spring_tide"])
            self.assertEqual(row["expected_range_m"], row["typical_range_m"])
        self.assertNotIn("month", result["chosen"]["timeline"][0]["date"])


class Refusals(Fixture):
    def test_bad_input_is_refused_by_name(self):
        with self.assertRaises(ValueError):
            wr.route_weather(self.world, [[0, 0]], 5)
        with self.assertRaises(ValueError):
            wr.route_weather(self.world, [[0, 0], [1, 95]], 5)
        with self.assertRaises(ValueError):
            wr.route_weather(self.world, EASTBOUND, "soon")
        with self.assertRaises(ValueError):
            wr.route_weather(self.world, EASTBOUND, 0)
        too_long = wr.route_weather(
            self.world, EASTBOUND, wr.MAX_TRAVEL_DAYS + 1)
        self.assertFalse(too_long["available"])
        self.assertIn("up to 400 days", too_long["note"])
        with self.assertRaises(ValueError):
            wr.route_weather(self.world, EASTBOUND, 5, departure_day="dawn")
        with self.assertRaises(ValueError):
            wr.route_weather(self.world, EASTBOUND, 5, sweep=2)
        with self.assertRaises(ValueError):
            wr.route_weather(self.world, EASTBOUND, 5, frequency=99)

    def test_a_world_without_seasons_says_so_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as directory:
            build_world(directory, seasonal=False)
            before = sorted(os.listdir(directory))
            result = wr.route_weather(directory, EASTBOUND, 5)
            self.assertFalse(result["available"])
            self.assertEqual(sorted(os.listdir(directory)), before)
        before = sorted(os.listdir(self.world))
        wr.route_weather(self.world, EASTBOUND, 5, seed=3)
        self.assertEqual(sorted(os.listdir(self.world)), before)


if __name__ == "__main__":
    unittest.main()


def test_headwind_timeline_reaches_the_actual_arrival_including_extra_days(tmp_path):
    build_world(tmp_path)
    result = wr.route_weather(str(tmp_path), WESTBOUND, 20, mode="ship",
                              departure_day=360, seed=1, frequency=0)
    chosen = result["chosen"]
    timeline = chosen["timeline"]
    assert len(timeline) > 21
    assert timeline[-1]["day"] > 24
    assert timeline[-1]["lon"] == WESTBOUND[-1][0]
    assert timeline[-1]["day_of_year"] == chosen["summary"]["arrival_day"]
    assert timeline[-1]["date"] == chosen["summary"]["arrival_date"]


def test_neap_tides_reach_the_tide_models_share_of_the_spring_range():
    # The saved coastal range is the spring range; a neap reaches 1/ratio.
    import pytest
    from world import weather_route as route
    assert route._moon_state(0.0, 2.7)[1] == pytest.approx(1.0)
    assert route._moon_state(0.25, 2.7)[1] == pytest.approx(1 / 2.7)
    assert route._moon_state(0.0, 2.7)[1] / route._moon_state(0.25, 2.7)[1] == pytest.approx(2.7)


def test_a_passage_into_the_next_year_meets_that_years_storms(tmp_path):
    """Leaving a day before the year's end, a passage spends its days after
    in the next year, whose storms are its own (route_weather seeds them one
    higher, later_years), not the departure year's again."""
    build_world(tmp_path)
    year = wr.load_year(str(tmp_path))
    clock = wr.DayClock(year)
    walk = wr.RouteWalk(wr._clean_route(EASTBOUND), year.radius_km)
    # A storm sitting on the whole route through days 1 to 6 of a year.
    track = [{"day": float(day), "lat": -20.0, "lon": lon, "wind": 40.0}
             for day in range(1, 7) for lon in (-60.0, -40.0, -20.0, 0.0, 20.0)]
    storm = wr.StormField([{"id": "cyclone-1", "name": "Aster", "kind": "cyclone",
                            "category": "category 2", "track": track}])
    quiet = wr.StormField([])
    late = clock.year_days - 1.0

    def encounters(storms, later):
        return wr.walk_departure(year, clock, walk, storms, year.radius_km, "ship", late, 10.0,
                                 detail=True, later=later)["encounters"]

    # The departure year is calm; the next year's storm is met in its days.
    met = encounters(quiet, [(storm, None, None)])
    assert met and all(row["years_after_departure"] == 1 for row in met)
    assert all(row["day"] >= 1.0 - 1e-6 for row in met)
    # Without the next year's own storms the same days are calm, and the
    # departure year's storms are not met again after the turn.
    assert encounters(quiet, []) == []
    assert all(not row.get("years_after_departure") for row in encounters(storm, [(quiet, None, None)]))
