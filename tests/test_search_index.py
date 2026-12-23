"""Search across the library, not just the world that happens to be open.

Search was per-world, per-codex-section, and done in the browser by matching
markdown snippets. That works for one world and stops working around the
tenth — which is exactly when an author starts asking the questions search is
for: which world had the salt road, have I used this name before.

The properties that matter, and that these tests hold:

* every named thing in a world becomes one record, deduplicated, because the
  same place is described by more than one saved document;
* a world missing a document contributes what it has rather than nothing;
* matching is whole-word or prefix, never fuzzy — a search that guesses is
  worse than one that admits it found nothing, and the response says so.
"""

import json
import os
import tempfile
import unittest
from unittest import mock

from world import search_index as si
from world import manager


def write_world(root, world_id, *, name="Test World", realms=(),
                settlements=(), hooks=(), summary_extra=None):
    world_dir = os.path.join(root, world_id)
    os.makedirs(world_dir, exist_ok=True)

    def dump(filename, payload):
        with open(os.path.join(world_dir, filename), "w",
                  encoding="utf-8") as handle:
            json.dump(payload, handle)

    dump("world.json", {"id": world_id, "name": name,
                        "notes": "a note about salt", "tags": ["arid"]})
    dump("world_lore.json", {
        "world_name": name,
        "realms": [{"name": realm, "summary": f"The realm of {realm}."}
                   for realm in realms],
        "story_hooks": [{"title": title, "synopsis": "Something happens."}
                        for title in hooks],
    })
    summary = {"name": name,
               "towns": [{"name": place, "lat": 1.0, "lon": 2.0}
                         for place in settlements]}
    summary.update(summary_extra or {})
    dump("world_summary.json", summary)
    return world_dir


class TokenTests(unittest.TestCase):
    def test_tokens_lowercase_and_split_on_punctuation(self):
        self.assertEqual(si.tokens("The Salt-Road, at last!"),
                         ["the", "salt", "road", "at", "last"])

    def test_empty_input_yields_no_tokens(self):
        for value in (None, "", "   ", "!!!"):
            self.assertEqual(si.tokens(value), [])


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_a_world_contributes_records_for_its_named_things(self):
        world_dir = write_world(self.tmp.name, "w1", name="Aurun",
                                realms=("The Gundi",), hooks=("The heir",))
        records = si.build_world_records(world_dir, "w1")
        titles = {row["title"] for row in records}
        self.assertIn("Aurun", titles)
        self.assertIn("The Gundi", titles)
        self.assertIn("The heir", titles)
        for row in records:
            self.assertEqual(row["world_id"], "w1")
            self.assertEqual(row["world_name"], "Aurun")
            self.assertIn("_tokens", row)

    def test_agricultural_cradles_are_searchable_with_founder_crops(self):
        world_dir = write_world(self.tmp.name, "w1", name="Aurun")
        with open(os.path.join(world_dir, "domestication.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({
                "crops": [{
                    "id": "winter_cereal", "name": "Winter cereal",
                }],
                "centres": [{
                    "id": "cradle_00", "latitude_deg": 12.5,
                    "longitude_deg": -33.0,
                    "founder_crops": ["winter_cereal"],
                }],
            }, handle)
        records = si.build_world_records(world_dir, "w1")
        cradle = next(
            row for row in records if row["title"] == "Agricultural cradle 1")
        self.assertEqual(cradle["reference"], "domestication")
        self.assertIn("winter", cradle["_tokens"])
        self.assertEqual(cradle["latitude_deg"], 12.5)

    def test_the_display_name_comes_from_the_manifest(self):
        # An author who renamed a world means the new name, not the
        # generated one still sitting in the summary.
        world_dir = write_world(self.tmp.name, "w1", name="Renamed")
        records = si.build_world_records(world_dir, "w1")
        self.assertTrue(all(row["world_name"] == "Renamed"
                            for row in records))

    def test_the_same_place_is_not_recorded_twice(self):
        # A place of power is described by both the lore overlay and the
        # summary, and a search for it should return it once.
        world_dir = write_world(
            self.tmp.name, "w1",
            summary_extra={"places_of_power": [
                {"name": "Firelands", "lat": 5.0, "lon": 6.0,
                 "why": "open lava"},
                {"name": "Firelands", "lat": 5.0, "lon": 6.0,
                 "why": "listed again"}]})
        records = si.build_world_records(world_dir, "w1")
        firelands = [row for row in records if row["title"] == "Firelands"]
        self.assertEqual(len(firelands), 1)

    def test_a_world_missing_every_optional_document_still_indexes(self):
        world_dir = os.path.join(self.tmp.name, "bare")
        os.makedirs(world_dir)
        records = si.build_world_records(world_dir, "bare")
        self.assertEqual([row["title"] for row in records], ["bare"])

    def test_a_record_with_no_title_is_dropped(self):
        self.assertIsNone(si._record("w", "W", "realm", "   "))

    def test_coordinates_survive_when_present_and_are_absent_otherwise(self):
        with_place = si._record("w", "W", "place", "X", lat=1.5, lon=2.5)
        without = si._record("w", "W", "realm", "Y")
        self.assertEqual(with_place["latitude_deg"], 1.5)
        self.assertNotIn("latitude_deg", without)
        self.assertNotIn("latitude_deg",
                         si._record("w", "W", "place", "Z", lat="north",
                                    lon=0))


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        write_world(self.tmp.name, "w1", name="Aurun",
                    realms=("The Gundi",), settlements=("Eoforheimr",))
        write_world(self.tmp.name, "w2", name="Serrai",
                    realms=("The Eofish",), settlements=("Saltmarch",))
        self.index = si.build_index(self.tmp.name)

    def test_the_index_covers_every_world(self):
        self.assertEqual(self.index["world_count"], 2)
        self.assertGreater(self.index["record_count"], 4)

    def test_one_damaged_world_does_not_stop_the_others_being_searched(self):
        import zipfile
        from unittest import mock

        from world import search_index

        def cut_short(world_dir, *_args):
            if world_dir.endswith(bad):
                raise zipfile.BadZipFile("File is not a zip file")
            return whole(world_dir, *_args)

        whole = search_index.build_world_records
        ids = sorted(self.index["worlds"])
        bad = ids[0]
        with mock.patch.object(search_index, "build_world_records", cut_short):
            index = search_index.build_index(self.tmp.name)
        self.assertEqual(index["worlds"][bad], [])
        self.assertEqual({key: index["worlds"][key] for key in ids[1:]},
                         {key: self.index["worlds"][key] for key in ids[1:]})

    def test_a_whole_word_match_outranks_a_prefix(self):
        whole = si.search(self.index, "Aurun")
        self.assertGreater(whole["total"], 0)
        self.assertEqual(whole["results"][0]["title"], "Aurun")

    def test_a_prefix_finds_the_name_it_starts(self):
        self.assertGreater(si.search(self.index, "Eofor")["total"], 0)
        self.assertGreater(si.search(self.index, "Salt")["total"], 0)

    def test_a_misremembered_name_is_not_guessed_at(self):
        # No edit distance: "Auburn" must not find "Aurun".
        self.assertEqual(si.search(self.index, "Auburn")["total"], 0)
        self.assertIn("misremembered", si.search(self.index, "x")["note"])

    def test_matching_every_term_beats_matching_one(self):
        both = si.search(self.index, "the gundi")
        self.assertGreater(both["total"], 0)
        self.assertEqual(both["results"][0]["title"], "The Gundi")

    def test_results_can_be_confined_to_one_world(self):
        out = si.search(self.index, "the", world_id="w2")
        self.assertGreater(out["total"], 0)
        for row in out["results"]:
            self.assertEqual(row["world_id"], "w2")

    def test_results_can_be_confined_to_a_kind(self):
        out = si.search(self.index, "the", kinds=["realm"])
        for row in out["results"]:
            self.assertEqual(row["kind"], "realm")

    def test_an_empty_query_asks_rather_than_returning_the_library(self):
        out = si.search(self.index, "   ")
        self.assertEqual(out["results"], [])
        self.assertEqual(out["total"], 0)
        self.assertIn("Type something", out["note"])

    def test_the_limit_is_honoured_and_bounded(self):
        out = si.search(self.index, "the", limit=1)
        self.assertLessEqual(len(out["results"]), 1)
        self.assertLessEqual(len(si.search(self.index, "the",
                                           limit=10_000)["results"]),
                             si.MAX_RESULTS)

    def test_internal_token_lists_do_not_leak_into_results(self):
        for row in si.search(self.index, "the")["results"]:
            self.assertNotIn("_tokens", row)
            self.assertIn("snippet", row)
            self.assertIn("score", row)

    def test_the_index_round_trips_through_disk(self):
        si.write_index(self.tmp.name)
        loaded = si.load_index(self.tmp.name)
        self.assertEqual(loaded["record_count"], self.index["record_count"])
        self.assertGreater(si.search(loaded, "Aurun")["total"], 0)

    def test_a_missing_index_file_reads_as_empty_rather_than_raising(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(si.load_index(empty), {})
            self.assertEqual(si.search({}, "anything")["total"], 0)


class SnippetTests(unittest.TestCase):
    def test_a_snippet_shows_the_matching_part(self):
        body = "x" * 400 + " saltroad " + "y" * 400
        snippet = si._snippet(body, ["saltroad"])
        self.assertIn("saltroad", snippet)
        self.assertLessEqual(len(snippet), si.SNIPPET_CHARS + 3)

    def test_a_body_with_no_match_still_returns_its_opening(self):
        self.assertTrue(si._snippet("some prose here", ["absent"]))
        self.assertEqual(si._snippet("", ["absent"]), "")


class SearchCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(
            os.environ, {"CARTOVOX_DATA_DIR": self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_world_metadata_update_invalidates_existing_search_cache(self):
        root = manager.worlds_dir()
        write_world(root, "w1", name="Before")
        manager.rebuild_index()
        manager.rebuild_search_index()
        self.assertTrue(os.path.isfile(os.path.join(root, si.INDEX_FILENAME)))

        updated = manager.update_world("w1", {"name": "After"})

        self.assertEqual(updated["name"], "After")
        self.assertFalse(os.path.exists(os.path.join(root, si.INDEX_FILENAME)))

    def test_the_library_and_search_read_the_brief_from_its_one_file(self):
        from world.manifest import load_manifest, save_world_brief
        root = manager.worlds_dir()
        world_dir = write_world(root, "w1")
        save_world_brief(world_dir, {"thesis": "Glass dunes ring a salt sea."})
        manager.rebuild_index()
        entry = next(row for row in manager.list_worlds() if row["id"] == "w1")
        self.assertEqual(entry["brief"]["thesis"], "Glass dunes ring a salt sea.")
        records = si.build_world_records(world_dir, "w1")
        self.assertTrue(any("salt sea" in row.get("body", "") for row in records),
                        [row.get("body") for row in records])
        # A brief sent with a metadata update is not a second copy to keep.
        manager.update_world("w1", {"brief": {"thesis": "stray"}, "notes": "kept"})
        self.assertNotIn("brief", load_manifest(world_dir))
        self.assertEqual(manager.get_world("w1")["brief"]["thesis"],
                         "Glass dunes ring a salt sea.")

    def test_deleting_world_invalidates_existing_search_cache(self):
        root = manager.worlds_dir()
        write_world(root, "w1")
        manager.rebuild_index()
        manager.rebuild_search_index()

        self.assertTrue(manager.delete_world("w1"))
        self.assertFalse(os.path.exists(os.path.join(root, si.INDEX_FILENAME)))


if __name__ == "__main__":
    unittest.main()
