"""The shared annotation primitive, and the four systems now built on it.

CartoVox grew four annotation systems that each validated coordinates,
colours and text their own way. B13 was one defect — a single unparsable
record raising out of a list comprehension and discarding every other record
in the file — found and fixed three separate times, in three files, because
there was no shared place to fix it once.

These tests hold that consolidation in place. They check the primitive
itself, then check that each of the four systems still round-trips exactly
what it round-tripped before, and finally that no system has quietly grown a
private copy of a validator again.
"""

import ast
import json
import os
import pathlib
import tempfile
import unittest

from world import annotations as anno
from world.campaign import (load_campaigns, region_shape, save_campaigns,
                            track_shape)
from world.historical_maps import (event_shape, load_historical_map,
                                   save_historical_map)
from world.lore_map import feature_shape
from world.regional_projects import (load_regional_projects, pin_shape,
                                     route_shape, save_regional_projects,
                                     update_regional_projects)

REPO = pathlib.Path(__file__).resolve().parent.parent
ANNOTATION_MODULES = ("campaign.py", "regional_projects.py",
                      "historical_maps.py", "lore_map.py")


class FieldValidatorTests(unittest.TestCase):
    def test_text_trims_and_truncates(self):
        self.assertEqual(anno.text("  keep  ", 40), "keep")
        self.assertEqual(anno.text("x" * 200, 10), "x" * 10)
        self.assertEqual(anno.text(None, 10), "")

    def test_presentation_text_resolves_both_wiki_link_forms(self):
        self.assertEqual(anno.presentation_text("[[Target|Label]]", 80),
                         "Label")
        self.assertEqual(anno.presentation_text("[[Bare]]", 80), "Bare")

    def test_identifiers_are_namespaced_and_unique(self):
        first, second = anno.identifier("pin"), anno.identifier("pin")
        self.assertTrue(first.startswith("pin_"))
        self.assertNotEqual(first, second)

    def test_number_clamps_and_rejects_the_unusable(self):
        self.assertEqual(anno.number(500, 0, 100, "x"), 100)
        for bad in ("north", None, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                anno.number(bad, 0, 100, "x")

    def test_latitude_clamps_to_the_poles_or_to_a_caller_limit(self):
        self.assertEqual(anno.latitude(95), 90.0)
        self.assertEqual(anno.latitude(95, limit=89.5), 89.5)

    def test_longitude_wraps_into_a_half_open_range(self):
        self.assertEqual(anno.longitude(540), -180.0)
        self.assertEqual(anno.longitude(-190), 170.0)
        self.assertEqual(anno.longitude(0), 0.0)

    def test_colour_normalises_case_and_falls_back(self):
        self.assertEqual(anno.colour("#ABCDEF"), "#abcdef")
        self.assertEqual(anno.colour("red"), anno.DEFAULT_COLOUR)
        self.assertEqual(anno.colour(None, "#123456"), "#123456")

    def test_timestamp_replaces_an_unusable_stamp_with_now(self):
        self.assertEqual(anno.timestamp(1700000000), 1700000000)
        for bad in (None, "yesterday", 0, -5):
            self.assertGreater(anno.timestamp(bad), 1600000000)

    def test_unique_strings_preserves_order_and_drops_blanks(self):
        self.assertEqual(anno.unique_strings(["b", "a", "b", "", None]),
                         ["b", "a"])


class GeometryTests(unittest.TestCase):
    def test_a_vertex_is_lon_lat_and_none_when_unusable(self):
        self.assertEqual(anno.vertex([190, 95]), [-170.0, 90.0])
        for bad in (None, [], [1], ["north", 0], [float("inf"), 0]):
            self.assertIsNone(anno.vertex(bad))

    def test_one_bad_vertex_drops_itself_not_the_whole_shape(self):
        # An author who spent a session drawing a route should not lose it
        # to a single malformed pair.
        points = anno.vertices([[0, 0], "junk", [10, 10], [20, 20]])
        self.assertEqual(points, [[0.0, 0.0], [10.0, 10.0], [20.0, 20.0]])

    def test_falling_below_the_minimum_raises(self):
        with self.assertRaises(ValueError):
            anno.vertices([[0, 0]])
        with self.assertRaises(ValueError):
            anno.vertices([[0, 0], [1, 1]], minimum=3)

    def test_vertices_are_capped(self):
        many = [[index % 180, 0] for index in range(anno.MAX_VERTICES + 50)]
        self.assertEqual(len(anno.vertices(many)), anno.MAX_VERTICES)

    def test_every_kind_declares_a_minimum(self):
        self.assertEqual(set(anno.MINIMUM_POINTS), set(anno.KINDS))


class SharedShapeVocabularyTests(unittest.TestCase):
    """All four systems describe geometry in one language.

    This is what the consolidation buys: measuring, grouping, clustering and
    styled regions can be written once against `shape()` rather than four
    times against four private storage layouts.
    """

    def test_each_system_reports_a_shape_with_the_same_keys(self):
        shapes = {
            "campaign track": track_shape(
                {"coordinates": [[0, 0], [10, 10]]}),
            "campaign region": region_shape(
                {"lat": 5, "lon": 6, "radius_km": 900}),
            "regional pin": pin_shape({"lat": 1, "lon": 2}),
            "regional route": route_shape(
                {"coordinates": [[0, 0], [1, 1]]}),
            "chronicle event": event_shape(
                {"geometry": {"type": "area",
                              "coordinates": [[0, 0], [1, 1], [2, 2]]}}),
            "lore feature": feature_shape({"lat": 9, "lon": 8}),
        }
        for name, shape in shapes.items():
            self.assertEqual(set(shape), {"kind", "points", "radius_km"}, name)
            self.assertIn(shape["kind"], anno.KINDS, name)
            self.assertGreaterEqual(len(shape["points"]),
                                    anno.MINIMUM_POINTS[shape["kind"]], name)
            for point in shape["points"]:
                self.assertEqual(len(point), 2, name)

    def test_the_four_geometry_kinds_are_all_represented(self):
        produced = {
            track_shape({"coordinates": [[0, 0], [1, 1]]})["kind"],
            region_shape({"lat": 0, "lon": 0, "radius_km": 900})["kind"],
            pin_shape({"lat": 0, "lon": 0})["kind"],
            event_shape({"geometry": {"type": "area",
                                      "coordinates": [[0, 0], [1, 1],
                                                      [2, 2]]}})["kind"],
        }
        self.assertEqual(produced, set(anno.KINDS))

    def test_only_a_circle_carries_a_radius(self):
        circle = region_shape({"lat": 0, "lon": 0, "radius_km": 1200})
        self.assertEqual(circle["radius_km"], 1200.0)
        self.assertIsNone(pin_shape({"lat": 0, "lon": 0})["radius_km"])


class ResilienceTests(unittest.TestCase):
    """B13, once, for all four systems."""

    def test_one_unparsable_record_never_takes_the_others_with_it(self):
        rows = [{"id": "a"}, {"id": "boom"}, {"id": "b"}, "not a mapping"]

        def normalise(row):
            if row.get("id") == "boom":
                raise ValueError("bad record")
            return dict(row)

        records, skipped = anno.normalise_all(rows, normalise)
        self.assertEqual([row["id"] for row in records], ["a", "b"])
        self.assertEqual(skipped, 2)

    def test_indexed_normalisers_still_receive_their_position(self):
        seen = []

        def normalise(row, index):
            seen.append(index)
            return dict(row)

        anno.normalise_all([{}, {}, {}], normalise, indexed=True)
        self.assertEqual(seen, [0, 1, 2])

    def test_children_are_dropped_individually_and_capped(self):
        def normalise(row):
            if row.get("bad"):
                raise ValueError("no")
            return dict(row)

        rows = [{"n": 1}, {"bad": True}, {"n": 2}, {"n": 3}]
        self.assertEqual(len(anno.normalise_children(rows, normalise, 10)), 3)
        self.assertEqual(len(anno.normalise_children(rows, normalise, 2)), 2)

    def test_resolve_active_falls_back_to_a_record_that_exists(self):
        rows = [{"id": "a"}, {"id": "b"}]
        self.assertEqual(anno.resolve_active(rows, "b"), "b")
        self.assertEqual(anno.resolve_active(rows, "gone"), "a")
        self.assertEqual(anno.resolve_active(rows, None), "a")
        self.assertIsNone(anno.resolve_active([], "a"))


class RoundTripTests(unittest.TestCase):
    """Every system still loads and saves what it always did."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.world = self.tmp.name
        self.addCleanup(self.tmp.cleanup)
        with open(os.path.join(self.world, "world_summary.json"), "w") as f:
            json.dump({"realms": [], "settlements": []}, f)

    def _write(self, name, payload):
        with open(os.path.join(self.world, name), "w") as handle:
            json.dump(payload, handle)

    def test_a_campaign_survives_a_corrupt_sibling_and_a_corrupt_track(self):
        self._write("campaigns.json", {"active_id": "gone", "campaigns": [
            {"id": "c1", "name": "Table", "tracks": [
                {"id": "t1", "title": "Road", "colour": "#ABCDEF",
                 "coordinates": [[190, 95], [-190, -95], [0, 0]]},
                {"id": "t2", "coordinates": [[1, 1]]}],
             "regions": [{"id": "r1", "lat": 95, "lon": 540,
                          "radius_km": 99999},
                         {"id": "r2", "lat": "north", "lon": 0}]},
            {"id": "c2", "name": "Two"}]})
        data = load_campaigns(self.world)
        self.assertEqual(len(data["campaigns"]), 2)
        self.assertEqual(data["active_id"], "c1")
        campaign = data["campaigns"][0]
        self.assertEqual([row["id"] for row in campaign["tracks"]], ["t1"])
        self.assertEqual([row["id"] for row in campaign["regions"]], ["r1"])
        self.assertEqual(campaign["tracks"][0]["coordinates"],
                         [[-170.0, 90.0], [170.0, -90.0], [0.0, 0.0]])
        self.assertEqual(campaign["tracks"][0]["colour"], "#abcdef")
        region = campaign["regions"][0]
        self.assertEqual((region["lat"], region["lon"], region["radius_km"]),
                         (89.5, -180.0, 5000))

    def test_a_regional_project_survives_a_corrupt_pin_and_route(self):
        self._write("regional_projects.json", {"projects": [
            {"id": "p1", "title": "Lens", "center": {"lat": 95, "lon": 540},
             "radius_km": 10, "view": "bogus",
             "inherited_feature_ids": ["f1", "f1", "f2"],
             "pins": [{"id": "pin1", "lat": -95, "lon": 200, "colour": "zzz"},
                      {"id": "pin2", "lat": "south", "lon": 0}],
             "routes": [{"id": "rt1", "coordinates": [[0, 0], [10, 10]]},
                        {"id": "rt2", "coordinates": [[0, 0]]}]}]})
        project = load_regional_projects(self.world,
                                         decorate=False)["projects"][0]
        self.assertEqual([row["id"] for row in project["pins"]], ["pin1"])
        self.assertEqual([row["id"] for row in project["routes"]], ["rt1"])
        self.assertEqual(project["inherited_feature_ids"], ["f1", "f2"])
        self.assertEqual(project["center"], {"lat": 89.5, "lon": -180.0})
        # Clamped to the smallest lens any world can show (world/regions.py).
        self.assertEqual(project["radius_km"], 50)
        self.assertEqual(project["view"], "relief")
        self.assertEqual(project["pins"][0]["lat"], -90.0)
        self.assertEqual(project["pins"][0]["colour"], "#ef886f")

    def test_a_chronicle_event_keeps_its_entry_when_geometry_is_unusable(self):
        # An event with no drawable front is still a real entry in the
        # chronicle; it simply does not appear on the map.
        self._write("historical_map.json", {"eras": [
            {"id": "e1", "title": "[[Era|One]]", "events": [
                {"id": "ev1", "type": "war", "title": "[[A|B]]",
                 "participants": ["p", "p", ""], "colour": "#FFEEDD",
                 "geometry": {"type": "area",
                              "coordinates": [[0, 0], [1, 1], [2, 2]]}},
                {"id": "ev2", "type": "bogus",
                 "geometry": {"type": "line", "coordinates": [[0, 0]]}}]},
            {"id": "e2", "title": "Corrupt", "order": "first"}]})
        data = load_historical_map(self.world)
        self.assertEqual(data["skipped_records"], 1)
        era = data["eras"][0]
        self.assertEqual(era["title"], "One")
        self.assertEqual(len(era["events"]), 2)
        first, second = era["events"]
        self.assertEqual(first["title"], "B")
        self.assertEqual(first["participants"], ["p"])
        self.assertEqual(first["colour"], "#ffeedd")
        self.assertEqual(len(first["geometry"]["coordinates"]), 3)
        # Unknown type falls back to "other", whose geometry is a point.
        self.assertEqual(second["type"], "other")
        self.assertEqual(second["geometry"]["coordinates"], [])

    def test_saving_then_loading_is_stable_for_all_three_files(self):
        self._write("campaigns.json", {"campaigns": [
            {"id": "c1", "name": "One", "tracks": [
                {"id": "t1", "coordinates": [[0, 0], [1, 1]]}]}]})
        self._write("regional_projects.json", {"projects": [
            {"id": "p1", "title": "One", "center": {"lat": 0, "lon": 0}}]})
        self._write("historical_map.json", {"eras": [
            {"id": "e1", "title": "One"}]})
        for load, save, key in (
                (load_campaigns, save_campaigns, "campaigns"),
                (lambda d: load_regional_projects(d, decorate=False),
                 save_regional_projects, "projects"),
                (load_historical_map, save_historical_map, "eras")):
            first = load(self.world)
            save(self.world, first)
            second = load(self.world)
            self.assertEqual(first[key], second[key], key)


class CreateWithoutLocationTests(unittest.TestCase):
    """A missing map location is an author mistake, not a stack trace."""

    def test_creating_a_regional_project_with_no_location_explains_itself(self):
        with tempfile.TemporaryDirectory() as world:
            with self.assertRaises(ValueError) as caught:
                update_regional_projects(world, {"action": "create",
                                                 "title": "Nowhere"})
            self.assertIn("Pick a location", str(caught.exception))

    def test_an_unusable_latitude_is_reported_the_same_way(self):
        with tempfile.TemporaryDirectory() as world:
            for bad in ({"lat": "north", "lon": 0},
                        {"lat": float("nan"), "lon": 0},
                        {"lat": 0}):
                with self.assertRaises(ValueError) as caught:
                    update_regional_projects(
                        world, {"action": "create", "title": "X", **bad})
                self.assertIn("Pick a location", str(caught.exception))


class NoPrivateCopiesTests(unittest.TestCase):
    """Guard against the duplication growing back.

    The point of the primitive is that there is one place to fix a
    validation bug. A private `_text` or `_coordinates` reappearing in one
    of these modules is how the B13 family started.
    """

    NAMES = {"_text", "_coordinates", "_unique_strings", "_normalise_all",
             "_colour", "_longitude", "_latitude", "_timestamp"}

    def test_no_annotation_module_defines_its_own_validator(self):
        for name in ANNOTATION_MODULES:
            tree = ast.parse((REPO / "world" / name).read_text("utf-8"))
            defined = {node.name for node in ast.walk(tree)
                       if isinstance(node, ast.FunctionDef)}
            # _normalise_all survives as a one-line delegation.
            offenders = (defined & self.NAMES) - {"_normalise_all"}
            self.assertFalse(offenders,
                             f"world/{name} re-defines {sorted(offenders)}; "
                             "use world/annotations.py instead")

    def test_no_annotation_module_keeps_its_own_colour_pattern(self):
        for name in ANNOTATION_MODULES:
            source = (REPO / "world" / name).read_text("utf-8")
            self.assertNotIn("[0-9a-fA-F]{6}", source,
                             f"world/{name} still has a private colour regex")

    def test_every_annotation_module_uses_the_shared_one(self):
        for name in ANNOTATION_MODULES:
            source = (REPO / "world" / name).read_text("utf-8")
            self.assertIn("from . import annotations as anno", source, name)


if __name__ == "__main__":
    unittest.main()


def test_the_catalogue_gathers_every_system_in_one_measured_vocabulary(tmp_path):
    from studio_routes.world_read import dispatch_world_read_route
    from tests.professionalization_world import build_professionalization_world
    from world import annotations as anno
    from world.campaign import update_campaigns
    from world.historical_maps import update_historical_map
    from world.regional_projects import update_regional_projects

    world = build_professionalization_world(tmp_path)
    campaigns = update_campaigns(str(world), {"action": "create", "name": "Table"})
    campaign_id = next(row["id"] for row in campaigns["campaigns"] if row["name"] == "Table")
    update_campaigns(str(world), {
        "action": "save_track", "campaign_id": campaign_id,
        "track": {"title": "The Long Road", "coordinates": [[0, 0], [1, 0], [2, 0]],
                  "colour": "#123456"}})
    update_campaigns(str(world), {
        "action": "save_region", "campaign_id": campaign_id,
        "region": {"title": "Known lands", "lat": 5, "lon": 5, "radius_km": 400}})
    history = update_historical_map(str(world), {"action": "add_era", "era": {"title": "War"}})
    era_id = history["active_era_id"]
    update_historical_map(str(world), {
        "action": "save_event", "era_id": era_id,
        "event": {"title": "Siege", "type": "war",
                  "geometry": {"type": "area", "coordinates": [[0, 0], [10, 0], [10, 10]]}}})
    result = anno.catalogue(str(world))
    by_system = result["by_system"]
    # The fixture ships its own chronicle; ours adds to it rather than owning it.
    assert by_system.get("campaign") == 2 and by_system.get("chronicle", 0) >= 1
    assert result["count"] == len(result["annotations"]) >= 3
    track = next(row for row in result["annotations"] if row["title"] == "The Long Road")
    assert track["kind"] == "line" and track["colour"] == "#123456"
    assert abs(track["measure"]["length_km"] - 222.4) < 0.5
    region = next(row for row in result["annotations"] if row["title"] == "Known lands")
    assert region["kind"] == "circle" and region["measure"]["radius_km"] == 400.0
    siege = next(row for row in result["annotations"] if row["title"] == "Siege")
    assert siege["kind"] == "area" and siege["measure"]["area_km2"] > 500_000
    assert siege["event_type"] == "war"
    response = dispatch_world_read_route(
        "/api/worlds/world_professionalization/annotations", query={},
        worlds_root=str(tmp_path))
    assert response.status == 200 and response.body["count"] == result["count"]


def test_measurements_match_the_browser_module():
    from world import annotations as anno

    assert abs(anno.length_km([[0, 0], [1, 0]]) - 111.19) < 0.1
    assert abs(anno.area_km2([[0, 0], [10, 0], [10, 10], [0, 10]]) - 1_230_163) < 2_000
    assert anno.measure({"kind": "circle", "points": [[0, 0]], "radius_km": 10}) == {
        "radius_km": 10.0, "area_km2": 314.2}
    assert anno.measure({"kind": "point", "points": [[0, 0]]}) == {}

