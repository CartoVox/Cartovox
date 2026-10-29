"""Field sources: a saved world's arrays and frame, read through one interface."""

import json
import os
import tempfile
import unittest

import numpy as np

from world.field_source import (
    ContinentFieldSource, FieldSource, Fields, MemoryFieldSource, WorldFieldSource, source_for,
)
from world.frames import GlobalFrame, LAEAFrame, WindowFrame


def _world(folder, *, radius_km=5000.0, provinces=True):
    rng = np.random.default_rng(5)
    arrays = {
        "elevation": rng.normal(size=(6, 12)).astype(np.float32),
        "land": rng.random((6, 12)) > 0.5,
        "temp_annual": rng.normal(size=(6, 12)),
        "season_spring_precip_raw": rng.random((3, 6)),
        "orbital_obliquity_deg": np.array(23.5),
    }
    np.savez_compressed(os.path.join(folder, "world_data.npz"), **arrays)
    with open(os.path.join(folder, "world_config.json"), "w", encoding="utf-8") as handle:
        json.dump({"radius_km": radius_km, "seed": 3}, handle)
    if provinces:
        np.savez_compressed(os.path.join(folder, "provinces.npz"),
                            province=np.arange(72, dtype=np.int16).reshape(6, 12) % 5)
    return arrays


class WorldFieldSourceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = self._tmp.name
        self.arrays = _world(self.folder)

    def tearDown(self):
        self._tmp.cleanup()

    def test_fields_are_the_archives_arrays_on_the_worlds_frame(self):
        source = WorldFieldSource(self.folder)
        fields = source.fields(["elevation", "land", "missing"])
        self.assertIsInstance(fields, Fields)
        with np.load(os.path.join(self.folder, "world_data.npz")) as data:
            for name in data.files:
                self.assertIn(name, fields.files)
                self.assertEqual(fields[name].tobytes(), data[name].tobytes())
                self.assertEqual(fields[name].dtype, data[name].dtype)
        self.assertNotIn("missing", fields.files)
        self.assertNotIn("missing", fields)
        with self.assertRaises(KeyError):
            fields["missing"]
        self.assertIsNone(fields.get("missing"))
        frame = fields.frame
        self.assertIsInstance(frame, GlobalFrame)
        self.assertTrue(frame.same_grid(GlobalFrame(12, 6, 5000.0)))
        self.assertEqual(source.radius_km, 5000.0)

    def test_the_side_rasters_the_views_read(self):
        source = WorldFieldSource(self.folder)
        fields = source.fields(["province"])
        self.assertIn("province", fields.files)
        self.assertEqual(fields["province"].shape, (6, 12))
        self.assertNotIn("county", fields.files)
        bare = tempfile.mkdtemp(dir=self.folder)
        _world(bare, provinces=False)
        self.assertNotIn("province", WorldFieldSource(bare).fields().files)

    def test_a_window_cuts_the_grid_and_leaves_the_rest_whole(self):
        source = WorldFieldSource(self.folder)
        fields = source.fields(["elevation", "season_spring_precip_raw", "orbital_obliquity_deg"],
                               window=(slice(1, 4), slice(10, 12)))
        self.assertEqual(fields["elevation"].tobytes(), self.arrays["elevation"][1:4, 10:12].tobytes())
        self.assertEqual(fields["season_spring_precip_raw"].shape, (3, 6))
        self.assertEqual(float(fields["orbital_obliquity_deg"]), 23.5)
        self.assertEqual(fields["land"].shape, (3, 2))
        self.assertIsInstance(fields.frame, WindowFrame)
        self.assertEqual(fields.frame.shape, (3, 2))

    def test_side_documents(self):
        source = source_for(self.folder)
        self.assertIsInstance(source, WorldFieldSource)
        self.assertIs(source_for(source), source)
        self.assertEqual(source.json("world_config.json")["seed"], 3)
        self.assertEqual(source.json("absent.json", {"x": 1}), {"x": 1})
        self.assertEqual(source.path("world_summary.json"),
                         os.path.join(self.folder, "world_summary.json"))


class MemoryAndContinentSourceTests(unittest.TestCase):
    def test_memory_fields_on_a_continent_frame(self):
        frame = LAEAFrame(70.0, 179.0, 20.0, 8, 6, 6371.0)
        land = np.zeros(frame.shape, bool)
        land[2:4, 3:6] = True
        source = MemoryFieldSource({"land": land, "elevation": np.where(land, 300.0, -2000.0)},
                                   frame, documents={"world_config.json": {"radius_km": 6371.0}})
        fields = source.fields(["land"])
        self.assertIs(fields["land"], land)
        self.assertIs(fields.frame, frame)
        self.assertEqual(source.json("world_config.json"), {"radius_km": 6371.0})
        self.assertIsNone(source.path("world_summary.json"))
        tile = source.fields(window=(slice(0, 3), slice(0, 4)))
        self.assertEqual(tile["elevation"].shape, (3, 4))
        self.assertTrue(tile.frame.same_grid(frame.window(slice(0, 3), slice(0, 4))))

    def test_continent_sources_take_the_worlds_documents(self):
        with tempfile.TemporaryDirectory() as folder:
            _world(folder)
            world = WorldFieldSource(folder)
            continent = ContinentFieldSource(world, 1)
            self.assertIsInstance(continent, FieldSource)
            self.assertEqual(continent.path("world_lore.json"), world.path("world_lore.json"))
            self.assertEqual(continent.json("world_config.json")["radius_km"], 5000.0)
            # A world made before continent maps has no continents to frame.
            from world.continents import ContinentsUnavailable
            with self.assertRaises(ContinentsUnavailable):
                continent.frame


if __name__ == "__main__":
    unittest.main()
