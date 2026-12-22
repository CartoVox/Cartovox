"""Hand-drawn rivers and labels: bounded provenance, honest follow-through."""

import json
import os
import tempfile
import unittest
from pathlib import Path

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
        many = dr.normalise_rivers([{"points": [[0, 0], [1, 1]]}] * (dr.MAX_RIVERS + 20))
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


class TerritoryNormalisationTests(unittest.TestCase):
    def test_realms_need_three_points_a_name_and_a_colour(self):
        realms = dr.normalise_realms([
            {"name": " Vael ", "colour": "#E4B85F",
             "points": [[190, 10], [200, 12], [200, -5], ["x", 1], [190, -5]]},
            {"name": "Vael", "colour": "#000000", "points": [[0, 0], [1, 1], [2, 2]]},
            {"name": "Flat", "points": [[0, 0], [1, 1]]},
            {"name": "", "points": [[0, 0], [1, 1], [2, 2]]},
            "junk",
        ])
        self.assertEqual([realm["name"] for realm in realms], ["Vael"])
        self.assertEqual(realms[0]["colour"], "#e4b85f")
        self.assertEqual(realms[0]["points"],
                         [[-170.0, 10.0], [-160.0, 12.0], [-160.0, -5.0], [-170.0, -5.0]])
        many = dr.normalise_realms([{"name": f"R{i}", "points": [[0, 0], [1, 1], [2, 0]]}
                                    for i in range(60)])
        self.assertEqual(len(many), dr.MAX_REALMS)
        long = dr.normalise_realms([{"name": "Long", "points": [[i / 10, 0] for i in range(900)]}])
        self.assertEqual(len(long[0]["points"]), dr.MAX_REALM_POINTS)

    def test_cities_and_roads_keep_only_what_the_map_needs(self):
        cities = dr.normalise_cities([
            {"name": " Aurum ", "kind": "capital", "realm": " Vael ", "lat": 5.123456, "lon": 370.5},
            {"name": "Brack", "kind": "fortress", "lat": 1, "lon": 1},
            {"name": "", "kind": "town", "lat": 1, "lon": 1},
            {"name": "Nan", "kind": "town", "lat": float("nan"), "lon": 1},
        ])
        self.assertEqual(cities, [
            {"name": "Aurum", "kind": "capital", "realm": "Vael", "lon": 10.5, "lat": 5.1235},
            {"name": "Brack", "kind": "town", "realm": "", "lon": 1.0, "lat": 1.0}])
        roads = dr.normalise_roads([{"points": [[0, 0], [1, 1], [2, 1]]}, {"points": [[0, 0]]}, 3])
        self.assertEqual(roads, [{"points": [[0.0, 0.0], [1.0, 1.0], [2.0, 1.0]]}])


class TerritoryFollowThroughTests(unittest.TestCase):
    def test_a_polygon_mask_fills_its_interior_and_wraps_the_seam(self):
        box = dr.polygon_mask([[-20, 10], [20, 10], [20, -10], [-20, -10]], 72, 36)
        self.assertEqual(int(box.sum()), 8 * 4)
        self.assertTrue(box[16, 34] and not box[16, 2] and not box[2, 36])
        seam = dr.polygon_mask([[170, 10], [-170, 10], [-170, -10], [170, -10]], 72, 36)
        self.assertEqual(int(seam.sum()), 4 * 4)
        self.assertTrue(seam[16, 0] and seam[16, 71] and not seam[16, 36])
        self.assertEqual(int(dr.polygon_mask([[0, 0], [1, 1]], 72, 36).sum()), 0)

    def test_evaluate_realms_reports_who_holds_the_drawn_ground(self):
        realm_grid = np.full((36, 72), -1, dtype=np.int32)
        realm_grid[10:26, 20:40] = 0       # C1 holds the west of the box
        realm_grid[10:26, 40:60] = 1       # C2 the east
        realms = [{"name": "Vael", "colour": "#e4b85f",
                   "points": [[-80, 40], [20, 40], [20, -40], [-80, -40]]},
                  {"name": "Lost", "colour": "#000000",
                   "points": [[100, 40], [140, 40], [140, 20], [100, 20]]}]
        report = dr.evaluate_realms(realms, realm_grid, {"C1": "Vael", "C2": "Skell"})
        self.assertEqual(report["count"], 2)
        vael, lost = report["realms"]
        self.assertTrue(vael["placed"])
        self.assertEqual(vael["dominant"], "Vael")
        self.assertGreater(vael["coverage_share"], 0.99)
        self.assertTrue(vael["honoured"])
        self.assertFalse(lost["placed"])
        self.assertEqual(lost["held_cells"], 0)
        self.assertFalse(lost["honoured"])
        self.assertEqual(report["honoured_count"], 1)

    def test_a_drawing_becomes_nation_brief_rows(self):
        realms = [{"name": "Vael", "colour": "#e4b85f",
                   "points": [[-20, 20], [20, 20], [20, -20], [-20, -20]]}]
        cities = [{"name": "Aurum", "kind": "capital", "realm": "", "lon": 1.0, "lat": 2.0},
                  {"name": "Brack", "kind": "town", "realm": "Vael", "lon": 5.0, "lat": 5.0},
                  {"name": "Far", "kind": "capital", "realm": "", "lon": 150.0, "lat": 0.0},
                  {"name": "Elsewhere", "kind": "town", "realm": "Nobody", "lon": 5.0, "lat": 5.0}]
        rows = dr.roster_from_drawing(realms, cities)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["name"], "Vael")
        self.assertEqual(row["capital"], "Aurum", "the capital inside the border seats the realm")
        self.assertEqual(row["cities"], ["Brack"])
        self.assertEqual((row["homeland"]["lat"], row["homeland"]["lon"]), (2.0, 1.0))
        self.assertGreater(row["homeland"]["radius_km"], 0)
        self.assertTrue(row["drawn"])
        # Without a capital the homeland sits at the centroid.
        centred = dr.roster_from_drawing(realms, [])[0]
        self.assertAlmostEqual(centred["homeland"]["lat"], 0.0, places=3)
        self.assertAlmostEqual(centred["homeland"]["lon"], 0.0, places=3)
        self.assertFalse(centred["capital"])

    def test_evaluate_realms_splits_the_ground_it_did_not_hold(self):
        # Held, wilderness and rival must add up to the drawn ground, or an
        # author with a low share cannot tell which remedy they need.
        realm_grid = np.full((36, 72), -1, dtype=np.int32)
        land = np.zeros((36, 72), dtype=bool)
        land[10:26, 20:44] = True
        realm_grid[10:26, 20:32] = 0        # Vael holds the west half
        realm_grid[10:26, 32:38] = 1        # a neighbour the next quarter
        # 38:44 stays land nobody rules.
        realms = [{"name": "Vael", "colour": "#e4b85f",
                   "points": [[-80, 40], [40, 40], [40, -40], [-80, -40]]}]
        report = dr.evaluate_realms(realms, realm_grid,
                                    {"C1": "Vael", "C2": "Skell"}, land=land)
        row = report["realms"][0]
        self.assertEqual(row["land_cells"], int(land.sum()))
        self.assertEqual(row["held_cells"] + row["wilderness_cells"]
                         + row["rival_cells"], row["land_cells"])
        self.assertAlmostEqual(
            row["coverage_share"] + row["wilderness_share"] + row["rival_share"],
            1.0, places=3)
        self.assertAlmostEqual(row["coverage_share"], 0.5, places=3)
        self.assertAlmostEqual(row["rival_share"], 0.25, places=3)
        self.assertAlmostEqual(row["wilderness_share"], 0.25, places=3)
        # Held against the neighbour two to one, so the border is honoured
        # even though a quarter of it is ruled by nobody: the wilderness
        # setting is not the author's failure to answer for.
        self.assertAlmostEqual(row["ruled_share"], 2 / 3, places=3)
        self.assertTrue(row["honoured"])

    def test_evaluate_realms_reports_border_with_only_wilderness(self):
        realm_grid = np.full((36, 72), -1, dtype=np.int32)
        land = np.zeros((36, 72), dtype=bool)
        land[10:26, 20:44] = True
        realms = [{"name": "Vael", "colour": "#e4b85f",
                   "points": [[-80, 40], [40, 40], [40, -40], [-80, -40]]}]

        report = dr.evaluate_realms(realms, realm_grid, {"C1": "Vael"}, land=land)
        row = report["realms"][0]
        self.assertEqual(row["land_cells"], int(land.sum()))
        self.assertEqual(row["wilderness_cells"], row["land_cells"])
        self.assertEqual(row["rival_cells"], 0)
        self.assertEqual(row["held_cells"], 0)
        self.assertEqual(row["wilderness_share"], 1.0)
        self.assertEqual(row["ruled_share"], 0.0)
        self.assertIsNone(row["dominant"])
        self.assertFalse(row["honoured"])

    def test_realm_claims_follow_the_seat_that_carries_the_name(self):
        realms = [{"name": "Vael", "colour": "#e4b85f",
                   "points": [[-20, 10], [20, 10], [20, -10], [-20, -10]]},
                  {"name": "Nobody", "colour": "#000000",
                   "points": [[100, 10], [140, 10], [140, -10], [100, -10]]}]
        seats = [{"nation_realm_name": "Skell"}, {"nation_realm_name": "Vael"}]
        claims = dr.realm_claims(realms, seats, (36, 72))
        self.assertIsNotNone(claims)
        self.assertEqual(int(claims[16, 34]), 1, "Vael's border claims for seat 1")
        self.assertEqual(int(claims[16, 2]), -1, "outside any border is unclaimed")
        self.assertEqual(int(claims[16, 64]), -1,
                         "a border whose realm was never founded claims nothing")
        # No seat carries any drawn name: the flood runs exactly as before.
        self.assertIsNone(dr.realm_claims(realms, [{"nation_realm_name": "Other"}],
                                          (36, 72)))
        self.assertIsNone(dr.realm_claims(realms, [], (36, 72)))

    def test_a_drawn_capital_pins_its_homeland_and_a_described_one_does_not(self):
        # The whole difference between the two: a brief describes a region to
        # found somewhere in, a canvas dot is the site itself.
        realms = [{"name": "Vael", "colour": "#e4b85f",
                   "points": [[-20, 20], [20, 20], [20, -20], [-20, -20]]}]
        cities = [{"name": "Aurum", "kind": "capital", "realm": "Vael",
                   "lon": 1.0, "lat": 2.0}]
        pinned = dr.roster_from_drawing(realms, cities)[0]
        self.assertTrue(pinned["homeland"]["pinned"])
        # The radius still describes the realm, because reconciliation reads
        # the ground across it; only the founding site stops being a search.
        self.assertGreater(pinned["homeland"]["radius_km"], 100.0)
        described = dr.roster_from_drawing(realms, [])[0]
        self.assertFalse(described["homeland"]["pinned"])

    def test_an_additional_drawn_capital_is_kept_as_a_pinned_centre(self):
        from world.nation_brief import Ground
        from world.sphere import Grid

        grid = Grid(72, 36, 6371.0)
        land = np.zeros((36, 72), dtype=bool)
        land[12:24, 24:48] = True
        ground = Ground(grid, land)
        cities = [
            {"name": "Aurum", "kind": "capital", "realm": "Vael",
             "lon": -10.0, "lat": 5.0},
            {"name": "Silver Seat", "kind": "capital", "realm": "Vael",
             "lon": 20.0, "lat": -5.0},
        ]

        anchors = dr.town_anchors(
            cities, ground, primary_capitals=["Aurum"])

        self.assertEqual([row["name"] for row in anchors], ["Silver Seat"])
        self.assertEqual(anchors[0]["tier"], "secondary")
        self.assertEqual(anchors[0]["realm"], "Vael")
        self.assertTrue(anchors[0]["pinned"])

    def test_a_drawn_town_anchors_the_cell_it_was_drawn_on(self):
        from world.nation_brief import Ground
        from world.sphere import Grid

        grid = Grid(72, 36, 6371.0)
        land = np.zeros((36, 72), dtype=bool)
        land[14:22, 30:42] = True          # a block of land around 0N, 0E
        # Suitability peaks a long way from the drawn dot: a pin must not be
        # tempted by it, which is what separates this from `best_site`.
        suitability = np.zeros((36, 72))
        suitability[15, 40] = 1.0
        ground = Ground(grid, land, suitability=suitability)

        cities = [{"name": "Brack", "kind": "town", "realm": "Vael",
                   "lon": -20.0, "lat": 10.0},
                  {"name": "Aurum", "kind": "capital", "realm": "Vael",
                   "lon": 0.0, "lat": 0.0}]
        anchors = dr.town_anchors(cities, ground)
        self.assertEqual([row["name"] for row in anchors], ["Brack"],
                         "a capital travels as its realm's homeland, not twice")
        row = anchors[0]
        self.assertEqual(row["tier"], "secondary")
        self.assertTrue(row["pinned"])
        self.assertLess(abs(float(grid.lat2d_deg[row["row"], row["column"]]) - 10.0), 6.0)
        self.assertLess(abs(float(grid.lon2d_deg[row["row"], row["column"]]) + 20.0), 6.0)
        self.assertLess(row["moved_km"], 400.0)

    def test_two_towns_on_one_cell_are_both_founded(self):
        """A dense map puts two towns in one cell of a coarse grid; the second
        stands on the nearest free land instead of being lost."""
        from world.nation_brief import Ground
        from world.sphere import Grid

        grid = Grid(72, 36, 6371.0)
        land = np.zeros((36, 72), dtype=bool)
        land[14:22, 30:42] = True
        ground = Ground(grid, land)
        cities = [{"name": name, "kind": "town", "realm": "", "lon": lon, "lat": 10.0}
                  for name, lon in (("Brack", -20.0), ("Brine", -20.4), ("Brume", -19.8))]
        seat = dr.town_anchors(cities[:1], ground)[0]["index"]
        anchors = dr.town_anchors(cities, ground, taken=[seat])
        cells = [row["index"] for row in anchors]
        self.assertEqual([row["name"] for row in anchors], ["Brack", "Brine", "Brume"])
        self.assertEqual(len({seat, *cells}), 4)
        self.assertLess(max(row["moved_km"] for row in anchors), 900.0)

    def test_a_town_drawn_in_open_water_is_dropped_rather_than_relocated(self):
        from world.nation_brief import Ground
        from world.sphere import Grid

        grid = Grid(72, 36, 6371.0)
        land = np.zeros((36, 72), dtype=bool)
        land[2, 2] = True                   # one cell, on the far side
        ground = Ground(grid, land)
        anchors = dr.town_anchors(
            [{"name": "Adrift", "kind": "town", "realm": "", "lon": 0.0, "lat": 0.0}],
            ground)
        self.assertEqual(anchors, [])

    def test_city_sites_are_read_back_from_the_recipe(self):
        with tempfile.TemporaryDirectory() as world_dir:
            self.assertEqual(dr.city_sites_from_recipe(world_dir), {})
            with open(os.path.join(world_dir, "terrain_import_recipe.json"), "w",
                      encoding="utf-8") as handle:
                json.dump({"drawn_canvas": {"cities": [
                    {"name": "Aurum", "kind": "capital", "lat": 2.0, "lon": 1.0}]}}, handle)
            self.assertEqual(dr.city_sites_from_recipe(world_dir), {"aurum": (2.0, 1.0)})


class FollowThroughTests(unittest.TestCase):
    def test_generation_and_resimulation_both_restore_drawn_political_inputs(self):
        # One pipeline builds and rebuilds a world (world.override).
        root = Path(__file__).resolve().parents[1]
        rebuilt = (root / "world" / "override.py").read_text(encoding="utf-8")

        self.assertIn("drawn_realms=drawn_realms", rebuilt)
        self.assertIn("primary_capitals=primary_capitals", rebuilt)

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
        # The note says what the world now does: the author's line is held
        # as a river line, and this measurement is the check on that.
        self.assertIn("held as a river line", result["note"])
        self.assertIn("The solver was not overruled", result["note"])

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

    def test_borders_and_cities_return_as_overlays_and_roads_are_the_worlds(self):
        with tempfile.TemporaryDirectory() as world_dir:
            with open(os.path.join(world_dir, "world_summary.json"), "w",
                      encoding="utf-8") as handle:
                json.dump({"cradles": []}, handle)
            with open(os.path.join(world_dir, "terrain_import_recipe.json"), "w",
                      encoding="utf-8") as handle:
                json.dump({"drawn_canvas": {
                    "realms": [{"name": "Vael", "colour": "#e4b85f",
                                "points": [[-20, 20], [20, 20], [20, -20], [-20, -20]]}],
                    "cities": [{"name": "Aurum", "kind": "capital", "realm": "Vael",
                                "lat": 2, "lon": 1},
                               {"name": "Brack", "kind": "town", "realm": "Vael",
                                "lat": 5, "lon": 5}],
                    "roads": [{"points": [[1, 2], [3, 3], [5, 5]]}],
                }}, handle)
            with open(os.path.join(world_dir, "terrain_import.json"), "w",
                      encoding="utf-8") as handle:
                json.dump({"drawn_realms": {"realms": [
                    {"index": 1, "name": "Vael", "coverage_share": 0.8, "honoured": True,
                     "placed": True, "dominant": "Vael"}]}}, handle)
            overlay = build_lore_overlay(world_dir)
        borders = [row for row in overlay["routes"] if row["category"] == "drawn_realms"]
        self.assertEqual(len(borders), 1)
        self.assertEqual(borders[0]["name"], "Vael")
        self.assertEqual(borders[0]["colour"], "#e4b85f")
        self.assertEqual(borders[0]["coverage_share"], 0.8)
        self.assertTrue(borders[0]["honoured"])
        ring = borders[0]["segments"][0]
        self.assertEqual(ring[0], ring[-1], "a border is a closed ring")
        cities = [row for row in overlay["features"] if row["category"] == "drawn_cities"]
        self.assertEqual([row["name"] for row in cities], ["Aurum", "Brack"])
        self.assertEqual(cities[0]["canon_status"], "author_canon")
        self.assertIn("capital of Vael", cities[0]["summary"])
        # A drawn road is not a picture laid over the map any more: the build
        # made it one of the world's roads (world/recipe_roads.py), and it
        # comes with them, from world_features.geojson.
        self.assertEqual([row["category"] for row in overlay["routes"]], ["drawn_realms"])
        counts = {row["id"]: row["count"] for row in overlay["categories"]}
        self.assertNotIn("drawn_roads", counts)
        self.assertEqual((counts["drawn_realms"], counts["drawn_cities"]), (1, 2))


if __name__ == "__main__":
    unittest.main()
