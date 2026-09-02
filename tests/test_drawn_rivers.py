"""Hand-drawn rivers and labels: bounded provenance, honest follow-through."""

import json
import os
import tempfile
import unittest

import numpy as np

from world import drawn_rivers as dr
from world.lore_map import build_lore_overlay


class NormalisationTests(unittest.TestCase):
    def test_rivers_are_bounded_finite_and_seam_wrapped(self):
        rivers = dr.normalise_rivers([
            {"points": [[190.0, 10.0], [200.0, 12.0], ["x", 1], [201.5, 13.0]]},
            {"points": [[0, 0]]},
            "not a river",
            {"points": [[float("nan"), 1], [1, 2]]},
        ])
        self.assertEqual(len(rivers), 1)
        self.assertEqual(rivers[0]["points"], [[-170.0, 10.0], [-160.0, 12.0],
                                               [-158.5, 13.0]])
        long = dr.normalise_rivers([{"points": [[i / 10, 0] for i in range(900)]}])
        self.assertEqual(len(long[0]["points"]), dr.MAX_RIVER_POINTS)
        self.assertEqual(long[0]["points"][0], [0.0, 0.0])
        self.assertEqual(long[0]["points"][-1], [89.9, 0.0])
        many = dr.normalise_rivers([{"points": [[0, 0], [1, 1]]}] * 100)
        self.assertEqual(len(many), dr.MAX_RIVERS)

    def test_labels_keep_text_kind_and_position_only(self):
        labels = dr.normalise_labels([
            {"text": "  Ashford  ", "kind": "place", "lat": 12.34567, "lon": -30.2},
            {"text": "Sea of Glass", "kind": "water", "lat": 95, "lon": 540.5},
            {"text": "", "kind": "place", "lat": 0, "lon": 0},
            {"text": "Bogus kind", "kind": "dragon", "lat": 1, "lon": 1},
            {"text": "x" * 200, "kind": "range", "lat": 2, "lon": 2, "extra": True},
        ])
        self.assertEqual(labels[0], {"text": "Ashford", "kind": "place",
                                     "lat": 12.3457, "lon": -30.2})
        self.assertEqual(labels[1]["lat"], 90.0)
        self.assertEqual(labels[1]["lon"], -179.5)
        self.assertEqual(labels[2]["kind"], "place")
        self.assertEqual(len(labels[3]["text"]), dr.MAX_LABEL_CHARS)
        self.assertNotIn("extra", labels[3])
        self.assertEqual(len(labels), 4)


class FollowThroughTests(unittest.TestCase):
    def test_river_cells_walk_every_cell_and_cross_the_seam_the_short_way(self):
        cells = dr.river_cells([[-179.0, 0.0], [179.0, 0.0]], width=36, height=18)
        self.assertEqual(cells[0], (9, 0))
        self.assertEqual(cells[-1], (9, 35))
        self.assertLessEqual(len(cells), 3, "two degrees apart, not 358")
        diagonal = dr.river_cells([[0.0, 0.0], [20.0, -20.0]], width=36, height=18)
        rows = [row for row, _column in diagonal]
        self.assertEqual(rows, sorted(rows))
        for (r0, c0), (r1, c1) in zip(diagonal, diagonal[1:]):
            self.assertLessEqual(max(abs(r1 - r0), abs(c1 - c0)), 1,
                                 "consecutive cells touch")

    def test_evaluate_reports_the_share_of_each_river_the_channels_cover(self):
        channel = np.zeros((18, 36), dtype=bool)
        channel[9, 0:18] = True             # a simulated river along the equator
        channel[3, 5] = True                # and one stray channel cell
        rivers = [
            {"points": [[-180.0, 0.0], [0.0, 0.0]]},      # exactly on it
            {"points": [[-180.0, 10.0], [0.0, 10.0]]},    # one row away: dilated
            {"points": [[100.0, 60.0], [170.0, 60.0]]},   # nowhere near
        ]
        result = dr.evaluate(rivers, channel)
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["rivers"][0]["followed_share"], 1.0)
        self.assertEqual(result["rivers"][1]["followed_share"], 1.0)
        self.assertEqual(result["rivers"][2]["followed_share"], 0.0)
        self.assertEqual(result["followed_count"], 2)
        self.assertTrue(0 < result["followed_share"] < 1)
        self.assertIn("Nothing was forced", result["note"])

    def test_evaluate_from_recipe_reads_the_world_and_tolerates_absence(self):
        class Hydrology:
            is_river = np.zeros((18, 36), dtype=bool)
            lake = np.zeros((18, 36), dtype=bool)
        Hydrology.lake[9, 0:36] = True
        with tempfile.TemporaryDirectory() as world_dir:
            self.assertIsNone(dr.evaluate_from_recipe(world_dir, Hydrology()))
            path = os.path.join(world_dir, "terrain_import_recipe.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"drawn_canvas": {"rivers": []}}, handle)
            self.assertIsNone(dr.evaluate_from_recipe(world_dir, Hydrology()))
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"drawn_canvas": {"rivers": [
                    {"points": [[-90.0, 0.0], [90.0, 0.0]]}]}}, handle)
            result = dr.evaluate_from_recipe(world_dir, Hydrology())
        self.assertEqual(result["followed_count"], 1)
        self.assertEqual(result["rivers"][0]["followed_share"], 1.0)


class OverlayTests(unittest.TestCase):
    def test_labels_and_drawn_rivers_join_the_lore_overlay_as_author_canon(self):
        with tempfile.TemporaryDirectory() as world_dir:
            with open(os.path.join(world_dir, "world_summary.json"), "w",
                      encoding="utf-8") as handle:
                json.dump({"cradles": []}, handle)
            with open(os.path.join(world_dir, "terrain_import_recipe.json"), "w",
                      encoding="utf-8") as handle:
                json.dump({"drawn_canvas": {
                    "labels": [{"text": "Ashford", "kind": "place", "lat": 10, "lon": 20},
                               {"text": "Sea of Glass", "kind": "water", "lat": -5, "lon": 30},
                               {"text": "", "kind": "place", "lat": 0, "lon": 0}],
                    "rivers": [{"points": [[20.0, 12.0], [21.0, 10.5], [22.0, 9.0]]},
                               {"points": [[1.0, 1.0]]}],
                }}, handle)
            with open(os.path.join(world_dir, "terrain_import.json"), "w",
                      encoding="utf-8") as handle:
                json.dump({"drawn_rivers": {"rivers": [
                    {"index": 1, "followed_share": 0.8125, "followed": True}]}}, handle)
            overlay = build_lore_overlay(world_dir)
        labels = [row for row in overlay["features"] if row["category"] == "author_labels"]
        self.assertEqual([row["name"] for row in labels], ["Ashford", "Sea of Glass"])
        self.assertEqual(labels[0]["icon"], "label")
        self.assertEqual(labels[0]["label_kind"], "place")
        self.assertEqual(labels[1]["label_kind"], "water")
        self.assertEqual(labels[1]["kind"], "Sea or lake label")
        self.assertEqual(labels[0]["canon_status"], "author_canon")
        self.assertIn("did not read it", labels[0]["summary"])
        rivers = [row for row in overlay["routes"] if row["category"] == "drawn_rivers"]
        self.assertEqual(len(rivers), 1)
        self.assertEqual(rivers[0]["segments"], [[[20.0, 12.0], [21.0, 10.5], [22.0, 9.0]]])
        self.assertEqual(rivers[0]["followed_share"], 0.8125)
        self.assertTrue(rivers[0]["followed"])
        counts = {row["id"]: row["count"] for row in overlay["categories"]}
        self.assertEqual(counts["author_labels"], 2)
        self.assertEqual(counts["drawn_rivers"], 1)


if __name__ == "__main__":
    unittest.main()
