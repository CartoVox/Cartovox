"""The weather sheet a world keeps.

What has to hold:

* with no sheet the world plays its own seed and the normal dials, and says so;
* saving validates by name, writes one file beside the world and nothing else,
  and reads back exactly what was saved;
* the storm year and the route weather take blanks from the sheet and let
  explicit values win;
* forgetting the sheet returns the world to its defaults;
* a sheet that no longer parses is ignored, not fatal.
"""

import json
import os
import tempfile
import unittest

from world import weather_events as we
from world import weather_route as wr
from world import weather_sheet as ws
from tests.test_weather_route import EASTBOUND, build_world


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.world = build_world(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class Defaults(Fixture):
    def test_no_sheet_means_the_world_seed_and_normal_dials(self):
        sheet = ws.load_weather_sheet(self.world)
        self.assertFalse(sheet["saved"])
        self.assertEqual(sheet["seed"], 777)
        self.assertEqual(sheet["world_seed"], 777)
        self.assertEqual((sheet["frequency"], sheet["intensity"], sheet["variability"]),
                         (1.0, 1.0, 0.5))
        self.assertEqual(sheet["steps"], 12)
        self.assertIn("No weather sheet", sheet["note"])
        self.assertFalse(os.path.exists(ws.sheet_path(self.world)))


class Saving(Fixture):
    def test_saving_writes_one_file_and_reads_back_what_was_saved(self):
        before = sorted(os.listdir(self.world))
        sheet = ws.save_weather_sheet(self.world, {
            "seed": "4242", "frequency": "1.5", "intensity": 0.5,
            "variability": "1", "steps": "24", "label": "  The year of the great gale  "})
        after = sorted(os.listdir(self.world))
        self.assertEqual(set(after) - set(before), {"weather_sheet.json"})
        self.assertTrue(sheet["saved"])
        self.assertEqual(sheet["seed"], 4242)
        self.assertEqual((sheet["frequency"], sheet["intensity"], sheet["variability"]),
                         (1.5, 0.5, 1.0))
        self.assertEqual(sheet["steps"], 24)
        self.assertEqual(sheet["label"], "The year of the great gale")
        self.assertIn("seed 4242", sheet["note"])
        with open(ws.sheet_path(self.world), encoding="utf-8") as handle:
            raw = json.load(handle)
        self.assertEqual(raw["schema_version"], ws.WEATHER_SHEET_SCHEMA_VERSION)
        self.assertNotIn("saved", raw)
        self.assertEqual(ws.load_weather_sheet(self.world), sheet)

    def test_blanks_keep_the_defaults_and_bad_values_are_refused_by_name(self):
        sheet = ws.save_weather_sheet(self.world, {"seed": "", "frequency": ""})
        self.assertEqual(sheet["seed"], 777)
        self.assertEqual(sheet["frequency"], 1.0)
        for body in ({"seed": "storm"}, {"seed": -1}, {"frequency": 9},
                     {"variability": "wild"}, {"steps": 2}, {"label": 5}):
            with self.assertRaises(ValueError, msg=str(body)):
                ws.save_weather_sheet(self.world, body)
        with self.assertRaises(FileNotFoundError):
            ws.save_weather_sheet(os.path.join(self.world, "missing"), {"seed": 1})

    def test_forgetting_returns_to_the_defaults(self):
        ws.save_weather_sheet(self.world, {"seed": 99})
        sheet = ws.update_weather_sheet(self.world, {"clear": True})
        self.assertFalse(sheet["saved"])
        self.assertEqual(sheet["seed"], 777)
        self.assertFalse(os.path.exists(ws.sheet_path(self.world)))
        self.assertFalse(ws.clear_weather_sheet(self.world)["saved"], "clearing twice is fine")

    def test_a_broken_sheet_is_ignored_not_fatal(self):
        with open(ws.sheet_path(self.world), "w", encoding="utf-8") as handle:
            handle.write('{"seed": "not a seed"}')
        self.assertFalse(ws.load_weather_sheet(self.world)["saved"])
        with open(ws.sheet_path(self.world), "w", encoding="utf-8") as handle:
            handle.write("[]")
        self.assertFalse(ws.load_weather_sheet(self.world)["saved"])


class Consumers(Fixture):
    def test_the_storm_year_and_the_route_weather_play_by_the_sheet(self):
        plain = we.weather_events(self.world, steps=12)
        self.assertEqual(plain["seed"], 777)
        self.assertFalse(plain["sheet_saved"])
        ws.save_weather_sheet(self.world, {"seed": 4242, "frequency": 2.0, "variability": 0.0})
        from_sheet = we.weather_events(self.world, steps=12)
        self.assertEqual(from_sheet["seed"], 4242)
        self.assertTrue(from_sheet["sheet_saved"])
        self.assertEqual(from_sheet["options"]["frequency"], 2.0)
        self.assertEqual(from_sheet["character"]["sea_offset_c"], 0.0)
        explicit = we.weather_events(self.world, seed=5, frequency=0.5, steps=12)
        self.assertEqual(explicit["seed"], 5)
        self.assertEqual(explicit["options"]["frequency"], 0.5)
        self.assertEqual(explicit["options"]["variability"], 0.0,
                         "a dial left blank still comes from the sheet")
        route = wr.route_weather(self.world, EASTBOUND, 10, mode="ship")
        self.assertEqual(route["seed"], 4242)
        self.assertTrue(route["sheet_saved"])
        self.assertIn("saved weather sheet", route["note"])
        same_year = we.weather_events(self.world, seed=4242, frequency=2.0,
                                      variability=0.0, steps=12)
        self.assertEqual(json.dumps(same_year["events"]), json.dumps(from_sheet["events"]))
        with self.assertRaises(ValueError):
            we.weather_events(self.world, seed="bad", steps=12)


if __name__ == "__main__":
    unittest.main()
