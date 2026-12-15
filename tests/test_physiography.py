"""The world's natural regions, derived rather than drawn.

CartoVox had realms (travel-cost territories grown from hearths) and regional
lenses (windows an author chose). Neither answers "what are the natural
regions of this world?" — the Broken Coast, the Ash Barrens. A realm is a
polity and moves when the politics move; a natural region is the ground.

The properties that matter, and that these tests hold:

* boundaries follow the simulation, never an invented shape;
* the region count is legible on any planet, because the thresholds come
  from the world's own relief rather than from Earth's;
* an island is a region even though the size rule cannot apply to it;
* a world missing a field it predates still gets regions.
"""

import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import studio
from world import physiography as phys
from world.sphere import Grid
from world.ui_text import Text, error_body


def flat_world(width=360, height=180):
    """A synthetic planet with a plain, a rough range and an island."""
    grid = Grid(width, height, 6100.0)
    rng = np.random.default_rng(19)
    elevation = np.full((height, width), -3000.0)
    # A broad, quiet continent across the middle.
    elevation[50:130, 60:260] = 200.0
    # A genuinely rough range through it. A flat-topped block would be a
    # plateau, which is correct but not what this fixture is testing.
    elevation[70:110, 140:180] = 2600.0 + rng.normal(0.0, 700.0, (40, 40))
    # A genuinely small island, touching nothing. Eight rows by twenty was
    # 794,000 km2 — larger than Turkey, and correctly *not* treated as a
    # minor island.
    elevation[150:153, 300:305] = 150.0
    return grid, elevation, elevation > 0.0


class ReliefTests(unittest.TestCase):
    def test_relief_is_zero_on_perfectly_flat_ground(self):
        grid = Grid(90, 45, 6100.0)
        relief = phys.local_relief(grid, np.full((45, 90), 500.0))
        self.assertTrue(np.allclose(relief, 0.0))

    def test_relief_finds_the_range_within_its_window(self):
        grid, elevation, _land = flat_world()
        relief = phys.local_relief(grid, elevation)
        self.assertGreater(float(relief[90, 160]), 1000.0)
        # Out on the quiet continent, away from the range.
        self.assertLess(float(relief[60, 80]), 100.0)

    def test_bathymetry_does_not_masquerade_as_relief(self):
        # A low island beside a deep seafloor is not a mountain range.
        grid = Grid(180, 90, 6100.0)
        elevation = np.full((90, 180), -3000.0)
        elevation[40:50, 40:60] = 150.0
        relief = phys.local_relief(grid, elevation)
        self.assertLess(float(relief[45, 50]), 200.0)

    def test_the_relief_window_wraps_in_longitude_but_not_latitude(self):
        grid = Grid(90, 45, 6100.0)
        field = np.zeros((45, 90))
        field[22, 0] = 1000.0
        relief = phys.local_relief(grid, field)
        # The seam is not an edge: the last column sees the first column.
        self.assertGreater(float(relief[22, -1]), 0.0)
        # The pole is an edge, so nothing leaks across it.
        polar = np.zeros((45, 90))
        polar[0, 45] = 1000.0
        self.assertEqual(float(phys.local_relief(grid, polar)[-1, 45]), 0.0)

    def test_a_separable_sweep_matches_a_square_window(self):
        # The optimisation has to be an optimisation, not a different answer.
        grid = Grid(60, 30, 6100.0)
        rng = np.random.default_rng(7)
        field = rng.normal(0.0, 500.0, (30, 60))
        field = np.maximum(field, 0.0)
        radius = phys._window_radius(grid)
        padded = np.pad(field, ((radius, radius), (0, 0)), mode="edge")
        padded = np.pad(padded, ((0, 0), (radius, radius)), mode="wrap")
        high = np.full(field.shape, -np.inf)
        low = np.full(field.shape, np.inf)
        for dy in range(2 * radius + 1):
            for dx in range(2 * radius + 1):
                window = padded[dy:dy + 30, dx:dx + 60]
                np.maximum(high, window, out=high)
                np.minimum(low, window, out=low)
        self.assertTrue(np.allclose(phys.local_relief(grid, field), high - low))


class ThresholdTests(unittest.TestCase):
    def test_thresholds_come_from_the_worlds_own_relief(self):
        grid, elevation, land = flat_world()
        relief = phys.local_relief(grid, elevation)
        thresholds = phys.landform_thresholds(elevation, land, relief)
        for key in ("hill_relief_m", "mountain_relief_m",
                    "plateau_elevation_m", "basin_elevation_m"):
            self.assertIn(key, thresholds)
        self.assertLess(thresholds["hill_relief_m"],
                        thresholds["mountain_relief_m"])

    def test_a_nearly_flat_world_still_gets_sane_absolute_bounds(self):
        # Percentiles alone would call the highest few per cent of a pancake
        # "mountains" at forty metres of relief.
        grid = Grid(90, 45, 6100.0)
        elevation = np.full((45, 90), -1000.0)
        elevation[20:25, 20:60] = 5.0
        land = elevation > 0.0
        relief = phys.local_relief(grid, elevation)
        thresholds = phys.landform_thresholds(elevation, land, relief)
        self.assertGreaterEqual(thresholds["mountain_relief_m"],
                                phys.RELIEF_MOUNTAIN_BOUNDS[0])
        self.assertLessEqual(thresholds["hill_relief_m"],
                             phys.RELIEF_HILL_BOUNDS[1])

    def test_an_empty_world_does_not_divide_by_its_own_absence(self):
        grid = Grid(60, 30, 6100.0)
        elevation = np.full((30, 60), -2000.0)
        land = elevation > 0.0
        result = phys.build_physiography(grid, elevation, land)
        self.assertEqual(result["region_count"], 0)
        self.assertEqual(result["regions"], [])


class ClassificationTests(unittest.TestCase):
    def test_a_ridge_reads_as_mountains_and_the_flat_ground_does_not(self):
        grid, elevation, land = flat_world()
        landform = phys.classify_landform(grid, elevation, land)
        index = {name: number for number, name in enumerate(phys.LANDFORMS)}
        self.assertEqual(int(landform[90, 160]), index["mountains"])
        self.assertNotEqual(int(landform[60, 80]), index["mountains"])

    def test_landform_is_minus_one_off_land(self):
        grid, elevation, land = flat_world()
        landform = phys.classify_landform(grid, elevation, land)
        self.assertTrue(np.all(landform[~land] == -1))
        self.assertTrue(np.all(landform[land] >= 0))

    def test_moisture_runs_the_opposite_way_from_its_name(self):
        # `aridity` is precipitation over its Koeppen threshold, so higher is
        # wetter. Getting this backwards would label every desert humid.
        land = np.ones((4, 4), dtype=bool)
        dry = phys.classify_character(land, moisture=np.full((4, 4), 0.2))
        wet = phys.classify_character(land, moisture=np.full((4, 4), 8.0))
        index = {name: number for number, name in enumerate(phys.CHARACTERS)}
        self.assertTrue(np.all(dry == index["arid"]))
        self.assertTrue(np.all(wet == index["humid"]))

    def test_cold_overrides_moisture(self):
        land = np.ones((4, 4), dtype=bool)
        character = phys.classify_character(
            land, moisture=np.full((4, 4), 8.0),
            temperature=np.full((4, 4), -20.0))
        index = {name: number for number, name in enumerate(phys.CHARACTERS)}
        self.assertTrue(np.all(character == index["frozen"]))

    def test_a_world_with_no_climate_at_all_is_temperate_not_broken(self):
        land = np.ones((4, 4), dtype=bool)
        character = phys.classify_character(land)
        index = {name: number for number, name in enumerate(phys.CHARACTERS)}
        self.assertTrue(np.all(character == index["temperate"]))


class SegmentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grid, cls.elevation, cls.land = flat_world()
        cls.result = phys.build_physiography(
            cls.grid, cls.elevation, cls.land,
            moisture=np.full(cls.elevation.shape, 2.0),
            temperature=np.full(cls.elevation.shape, 12.0))

    def test_every_land_cell_belongs_to_exactly_one_region(self):
        region_map = self.result["region_map"]
        self.assertTrue(np.all(region_map[~self.land] == -1))
        self.assertTrue(np.all(region_map[self.land] >= 0))

    def test_the_map_and_the_list_agree(self):
        region_map = self.result["region_map"]
        present = set(np.unique(region_map[region_map >= 0]).tolist())
        self.assertEqual(len(present), len(self.result["regions"]))
        self.assertEqual(present, set(range(len(self.result["regions"]))))

    def test_areas_sum_to_the_land_they_cover(self):
        total = sum(row["area_km2"] for row in self.result["regions"])
        land_area = float(self.grid.cell_area_km2[self.land].sum())
        self.assertAlmostEqual(total, land_area, delta=land_area * 0.01)

    def test_a_small_island_is_marked_rather_than_force_merged(self):
        # There is no neighbour to merge a small island into, so the size
        # rule cannot apply to it. The flag has to be a property of the
        # landmass: an island whose rim and interior classify differently is
        # two regions that neighbour *each other*, so "has no neighbour"
        # would miss it entirely.
        isolated = [row for row in self.result["regions"] if row["isolated"]]
        self.assertTrue(isolated, "the small island should be marked")
        for row in isolated:
            self.assertGreaterEqual(row["row_span"][0], 140)
            self.assertLess(row["landmass_km2"],
                            self.result["minimum_region_km2"])

    def test_a_mainland_region_is_not_marked_as_an_island(self):
        mainland = [row for row in self.result["regions"]
                    if row["row_span"][1] < 140]
        self.assertTrue(mainland)
        for row in mainland:
            self.assertFalse(row["isolated"], row["id"])
            self.assertGreaterEqual(row["landmass_km2"], row["area_km2"])

    def test_neighbours_are_symmetric_and_reference_real_regions(self):
        by_id = {row["id"]: row for row in self.result["regions"]}
        for row in self.result["regions"]:
            for other in row["neighbours"]:
                self.assertIn(other, by_id)
                self.assertIn(row["id"], by_id[other]["neighbours"])
                self.assertNotEqual(other, row["id"])

    def test_every_region_carries_the_facts_an_author_would_want(self):
        for row in self.result["regions"]:
            for key in ("id", "label", "landform", "character", "naming_kind",
                        "area_km2", "centroid", "elevation_m", "relief_m",
                        "isolated", "neighbours"):
                self.assertIn(key, row, row.get("id"))
            self.assertIn(row["character"], phys.CHARACTERS)
            self.assertGreater(row["area_km2"], 0.0)

    def test_a_centroid_is_inside_the_worlds_coordinate_range(self):
        for row in self.result["regions"]:
            self.assertGreaterEqual(row["centroid"]["latitude_deg"], -90.0)
            self.assertLessEqual(row["centroid"]["latitude_deg"], 90.0)
            self.assertGreaterEqual(row["centroid"]["longitude_deg"], -180.0)
            self.assertLessEqual(row["centroid"]["longitude_deg"], 180.0)


class SeamTests(unittest.TestCase):
    def test_a_region_crossing_the_seam_is_not_split_in_two(self):
        grid = Grid(180, 90, 6100.0)
        elevation = np.full((90, 180), -2000.0)
        # A narrow band wrapping the whole planet.
        elevation[44:46, :] = 300.0
        land = elevation > 0.0
        result = phys.build_physiography(grid, elevation, land)
        region_map = result["region_map"]
        # Whatever it is classified as, the map seam is not a boundary: the
        # first and last columns belong to the same region.
        for row in (44, 45):
            self.assertEqual(int(region_map[row, 0]),
                             int(region_map[row, -1]))

    def test_a_centroid_does_not_land_on_the_far_side_of_the_planet(self):
        # Averaging longitude arithmetically puts a seam-straddling region at
        # zero degrees, on the opposite face of the world from itself.
        grid = Grid(180, 90, 6100.0)
        elevation = np.full((90, 180), -2000.0)
        elevation[44:46, :12] = 300.0
        elevation[44:46, -12:] = 300.0
        land = elevation > 0.0
        result = phys.build_physiography(grid, elevation, land)
        biggest = max(result["regions"], key=lambda row: row["area_km2"])
        self.assertGreater(abs(biggest["centroid"]["longitude_deg"]), 150.0)


class MergeTests(unittest.TestCase):
    def test_only_changed_heights_extend_the_region_footprint_by_a_relief_window(self):
        grid = Grid(12, 6, 6371.)
        land = np.ones((grid.h, grid.w), dtype=bool)
        saved = np.zeros(land.shape, dtype=np.int32)
        saved[3:, :6] = 1
        saved[3:, 6:] = 2
        footprint = np.zeros_like(land)
        footprint[2, 1:11] = True
        # A changed height in the west and a downstream course in the east.
        # Only the west changes the relief on the far side of the boundary.
        moved = np.zeros_like(land)
        moved[2, 1] = True
        held = {"region_map": saved, "footprint": footprint, "moved": moved}
        _, _, fixed, redraw, _, _ = phys._held_labels(grid, held, land, grid.cell_area_km2, 1)
        self.assertEqual(fixed, {2})
        np.testing.assert_array_equal(redraw, saved != 2)

    def test_a_retreating_spit_does_not_merge_into_a_held_region(self):
        grid = Grid(192, 96, 6371.0)
        saved = np.full((grid.h, grid.w), -1, dtype=np.int32)
        saved[47:50, 75:90] = 0
        saved[48, 90:94] = 1
        elevation = np.where(saved >= 0, 10., -100.)
        before = phys.build_physiography(grid, elevation, saved >= 0)
        # Erode three cells of the spit. Its last cell is below the size
        # floor, but its only neighbour is outside the relief window.
        footprint = np.zeros_like(saved, dtype=bool)
        footprint[48, 91:94] = True
        elevation[footprint] = -100.
        held = {"region_map": saved, "footprint": footprint,
                "thresholds": before["landform_thresholds"]}
        after = phys.build_physiography(grid, elevation, elevation > 0, held=held)
        self.assertEqual(after["local_rebuild"]["regions_kept"], 1)
        np.testing.assert_array_equal(after["region_map"] == 0, saved == 0)
        self.assertEqual(after["regions"][1]["cells"], 1)

    def test_merging_drives_towards_the_requested_count(self):
        # Merging on a size floor alone overshoots: each absorbed sliver
        # grows its host past the floor, which cascades.
        grid = Grid(240, 120, 6100.0)
        rng = np.random.default_rng(11)
        elevation = np.full((120, 240), -2000.0)
        elevation[30:90, 20:220] = rng.normal(600.0, 900.0, (60, 200))
        land = elevation > 0.0
        loose = phys.build_physiography(grid, elevation, land, target_count=12)
        tight = phys.build_physiography(grid, elevation, land, target_count=60)
        mainland = lambda r: sum(1 for row in r["regions"]
                                 if not row["isolated"])
        self.assertLess(mainland(loose), mainland(tight))
        self.assertLessEqual(mainland(loose), 30)

    def test_merging_never_loses_or_duplicates_land(self):
        grid = Grid(180, 90, 6100.0)
        rng = np.random.default_rng(3)
        elevation = np.full((90, 180), -2000.0)
        elevation[20:70, 20:160] = rng.normal(500.0, 800.0, (50, 140))
        land = elevation > 0.0
        result = phys.build_physiography(grid, elevation, land,
                                         target_count=20)
        region_map = result["region_map"]
        self.assertEqual(int((region_map >= 0).sum()), int(land.sum()))


class GracefulDegradationTests(unittest.TestCase):
    """A world older than a field still gets regions."""

    def test_regions_build_from_elevation_and_land_alone(self):
        grid, elevation, land = flat_world()
        result = phys.build_physiography(grid, elevation, land)
        self.assertGreater(result["region_count"], 0)
        self.assertEqual(result["inputs_used"], [])
        for row in result["regions"]:
            self.assertNotIn("dominant_biome_id", row)
            self.assertEqual(row["character"], "temperate")

    def test_each_optional_input_is_reported_when_supplied(self):
        grid, elevation, land = flat_world()
        result = phys.build_physiography(
            grid, elevation, land,
            moisture=np.full(elevation.shape, 2.0),
            biome_id=np.zeros(elevation.shape, dtype=int))
        self.assertEqual(result["inputs_used"], ["biome_id", "moisture"])
        self.assertIn("dominant_biome_id", result["regions"][0])


class RegionDetailTests(unittest.TestCase):
    def setUp(self):
        self.report = {
            "schema_version": 1,
            "regions": [
                {
                    "id": "phys_0000",
                    "name": "The Broken Coast",
                    "label": "storm coast",
                    "dominant_biome_id": 12,
                    "dominant_bedrock_id": 2,
                    "neighbours": ["phys_0001"],
                },
                {
                    "id": "phys_0001",
                    "name": "The High March",
                    "label": "temperate hills",
                    "neighbours": ["phys_0000"],
                },
            ],
        }

    def test_detail_resolves_display_names_and_linkable_neighbours(self):
        detail = phys.region_detail(self.report, "phys_0000")

        self.assertEqual(detail["dominant_biome"], {
            "id": 12, "name": "Temperate broadleaf forest"})
        self.assertEqual(detail["dominant_bedrock"], {
            "id": 2,
            "key": "sedimentary_basin",
            "name": "Sedimentary basin",
        })
        self.assertEqual(detail["neighbours"], [{
            "id": "phys_0001",
            "name": "The High March",
            "label": "temperate hills",
        }])
        # The collection payload remains the saved sidecar shape.
        self.assertEqual(self.report["regions"][0]["neighbours"],
                         ["phys_0001"])

    def test_absent_optional_measurements_stay_honestly_absent(self):
        detail = phys.region_detail(self.report, "phys_0001")
        self.assertNotIn("dominant_biome", detail)
        self.assertNotIn("dominant_bedrock", detail)

    def test_unknown_category_ids_are_preserved_but_not_given_a_false_name(self):
        self.report["regions"][0]["dominant_biome_id"] = 999
        self.report["regions"][0]["dominant_bedrock_id"] = -4
        detail = phys.region_detail(self.report, "phys_0000")
        self.assertEqual(detail["dominant_biome"], {"id": 999, "name": None})
        self.assertEqual(detail["dominant_bedrock"], {
            "id": -4, "key": None, "name": None})

    def test_a_missing_region_returns_none(self):
        self.assertIsNone(phys.region_detail(self.report, "phys_9999"))


class RegionDetailEndpointTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.world = self.root / "world_test"
        self.world.mkdir()
        self.report = {
            "schema_version": 1,
            "regions": [
                {
                    "id": "phys_0000",
                    "name": "The Broken Coast",
                    "label": "storm coast",
                    "dominant_biome_id": 12,
                    "dominant_bedrock_id": 2,
                    "neighbours": ["phys_0001"],
                },
                {
                    "id": "phys_0001",
                    "name": "The High March",
                    "label": "temperate hills",
                    "neighbours": ["phys_0000"],
                },
            ],
        }
        (self.world / "physiography.json").write_text(
            json.dumps(self.report), encoding="utf-8")
        self._root_patch = patch(
            "world.paths.worlds_root", lambda: self.root)
        self._root_patch.start()

    def tearDown(self):
        self._root_patch.stop()
        self._temporary.cleanup()

    def _get(self, suffix, if_none_match=""):
        handler = studio.StudioHandler.__new__(studio.StudioHandler)
        handler.path = f"/api/worlds/world_test/physiography{suffix}"
        handler.server = SimpleNamespace(
            server_address=("127.0.0.1", 43125),
            atlas_session_token="test-session-token",
        )
        handler.headers = {"Host": "127.0.0.1:43125"}
        if if_none_match:
            handler.headers["If-None-Match"] = if_none_match
        handler.wfile = io.BytesIO()
        handler.statuses = []
        handler.response_headers = []
        handler.send_response = handler.statuses.append
        handler.send_header = lambda key, value: (
            handler.response_headers.append((key, value)))
        handler.end_headers = lambda: None
        with patch.object(
                studio.StudioHandler, "_trusted_host", return_value=True):
            handler.do_GET()
        return handler

    @staticmethod
    def _headers(handler):
        return dict(handler.response_headers)

    def test_detail_route_returns_resolved_data_with_a_body_etag(self):
        handler = self._get("/phys_0000")

        self.assertEqual(handler.statuses, [200])
        body = handler.wfile.getvalue()
        payload = json.loads(body)
        self.assertEqual(payload["dominant_biome"]["name"],
                         "Temperate broadleaf forest")
        self.assertEqual(payload["neighbours"][0]["id"], "phys_0001")
        expected = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
        self.assertEqual(self._headers(handler)["ETag"], expected)
        self.assertIn("must-revalidate",
                      self._headers(handler)["Cache-Control"])

        repeat = self._get("/phys_0000", expected)
        self.assertEqual(repeat.statuses, [304])
        self.assertEqual(repeat.wfile.getvalue(), b"")

    def test_unknown_region_is_a_404(self):
        handler = self._get("/phys_9999")
        self.assertEqual(handler.statuses, [404])
        self.assertEqual(json.loads(handler.wfile.getvalue()),
                         error_body(Text("Physiographic region not found")))

    def test_a_legacy_world_reuses_the_collection_routes_honest_404(self):
        (self.world / "physiography.json").unlink()
        handler = self._get("/phys_0000")
        self.assertEqual(handler.statuses, [404])
        self.assertEqual(json.loads(handler.wfile.getvalue()), {
            "error": "This world has no physiographic regions; "
                     "re-simulate it to derive them"})

    def test_detail_route_uses_the_world_containment_guard(self):
        handler = studio.StudioHandler.__new__(studio.StudioHandler)
        handler.path = "/api/worlds/../physiography/phys_0000"
        handler.server = SimpleNamespace(
            server_address=("127.0.0.1", 43125),
            atlas_session_token="test-session-token",
        )
        handler.headers = {"Host": "127.0.0.1:43125"}
        handler.sent = []
        handler._send_json = lambda body, status=200: (
            handler.sent.append((body, status)))
        with patch.object(
                studio.StudioHandler, "_trusted_host", return_value=True):
            handler.do_GET()
        self.assertEqual(handler.sent[-1], ({"error": "Invalid world"}, 400))


class NamingTests(unittest.TestCase):
    def test_landform_and_character_choose_a_naming_vocabulary(self):
        self.assertEqual(phys.NAMING_KINDS[("mountains", "frozen")], "range")
        self.assertEqual(phys.NAMING_KINDS[("plain", "arid")], "desert")
        self.assertEqual(phys.NAMING_KINDS[("plain", "humid")], "forest")

    def test_every_declared_naming_kind_is_one_the_forge_knows(self):
        from world.names import KIND_NOUNS
        kinds = set(phys.NAMING_KINDS.values())
        kinds.add(phys.DEFAULT_NAMING_KIND)
        kinds.add(phys.RIVER_NAMING_KIND)
        for kind in kinds:
            self.assertIn(kind, KIND_NOUNS, kind)

    def test_a_forge_that_refuses_a_region_leaves_it_described_not_lost(self):
        class Refusing:
            def name(self, *args, **kwargs):
                raise ValueError("no vocabulary")

        grid, elevation, land = flat_world()
        result = phys.build_physiography(grid, elevation, land)
        named = phys.name_regions(Refusing(), result["regions"],
                                  phys.region_anchors(result["regions"], result["region_map"]))
        self.assertEqual(named, 0)
        for row in result["regions"]:
            self.assertIsNone(row["name"])
            self.assertTrue(row["label"])


class RegionAnchorTests(unittest.TestCase):
    """A region's name is drawn from its own ground, not from its number."""

    def test_the_anchor_is_the_cell_deepest_inside_the_region(self):
        raster = np.full((9, 12), -1, dtype=np.int32)
        raster[1:8, 1:8] = 0      # a 7 x 7 block: its centre survives longest
        raster[2:4, 9:11] = 1     # a 2 x 2 block: first in raster order
        anchors = phys.region_anchors([{"id": "phys_0000"}, {"id": "phys_0001"}], raster)
        self.assertEqual(anchors, {"phys_0000": (4, 4), "phys_0001": (2, 9)})

    def test_the_anchor_follows_the_regions_own_cells_only(self):
        raster = np.full((10, 16), -1, dtype=np.int32)
        raster[1:9, 1:7] = 0
        raster[1:9, 7:12] = 1
        raster[2:5, 13:15] = 2
        regions = [{"id": f"phys_{i:04d}"} for i in range(3)]
        anchors = phys.region_anchors(regions, raster)
        # The island joins the neighbour's region, or every number moves:
        # the region whose cells stayed keeps its anchor.
        merged = np.where(raster == 2, 1, raster)
        renumbered = np.where(raster == 0, 1, np.where(raster >= 1, 0, -1))
        again = phys.region_anchors([{"id": "phys_0000"}, {"id": "phys_0001"}], renumbered)
        self.assertEqual(again["phys_0001"], anchors["phys_0000"])
        self.assertEqual(phys.region_anchors(regions[:2], merged)["phys_0000"], anchors["phys_0000"])

    def test_a_region_with_no_edge_still_has_an_anchor(self):
        anchors = phys.region_anchors([{"id": "phys_0000"}], np.zeros((4, 8), dtype=np.int32))
        self.assertEqual(anchors, {"phys_0000": (0, 0)})

    def test_the_same_ground_under_another_number_draws_the_same_name(self):
        from world.config import CONFIG
        from world.names import NameForge
        grid = Grid(48, 24, 6100.0)
        civ = SimpleNamespace(cradles=[{"row": 8, "col": 4}, {"row": 12, "col": 20}],
                              secondary=[], towns=[])
        raster = np.full((24, 48), -1, dtype=np.int32)
        raster[4:12, 2:14] = 0
        raster[14:20, 20:30] = 1
        raster[4:10, 30:40] = 2

        def named(region_map, count):
            regions = [{"id": f"phys_{i:04d}", "naming_kind": "range"} for i in range(count)]
            phys.name_regions(NameForge(grid, CONFIG, civ, 4040), regions,
                              phys.region_anchors(regions, region_map))
            return [region["name"] for region in regions]

        first = named(raster, 3)
        # Region 1 is gone, so the last region is phys_0001 now: same name.
        without = named(np.where(raster == 1, -1, np.where(raster == 2, 1, raster)), 2)
        self.assertEqual(without, [first[0], first[2]])


if __name__ == "__main__":
    unittest.main()
