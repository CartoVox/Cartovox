"""A world's name and seed survive the library index.

Both were reproduced live against four worlds in an isolated library.

* **Seed** was never recovered at all: `_entry_from_dir` read the display name
  out of `world_summary.json` but took the seed only from a manifest or from
  the cache, so every world generated from the command line sat in the library
  with `seed: None` and a bare `#` on its card — while `world_config.json` in
  the same folder held the value; the index path simply did not read it.

* **Name** could be poisoned permanently. Indexing a world whose summary is
  not written yet — opening the Library while a build runs is enough — cached
  this module's own `World` placeholder. From then on the cached value
  outranked the real name, and `rebuild_index` could never repair it because
  it feeds itself its previous answer.

The rule these tests hold is the one `list_worlds` already documents:
*manifests/summary outrank stale cache data* — while still preserving a name
the author actually chose.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from world import paths


class LibraryIdentityTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name) / "worlds"
        self.root.mkdir(parents=True)
        self._patch = mock.patch("world.paths.worlds_root", lambda: self.root)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._temporary.cleanup()

    def _world(self, world_id="world_cli", *, seed=424242, name="Ikataone",
               summary=True, config=True):
        """A world as `generate.py` leaves it: no manifest, no revisions."""
        folder = self.root / world_id
        folder.mkdir(parents=True, exist_ok=True)
        if config:
            (folder / "world_config.json").write_text(
                json.dumps({"seed": seed, "width": 720, "height": 360}),
                encoding="utf-8")
        if summary:
            (folder / "world_summary.json").write_text(
                json.dumps({"names": {"world": name},
                            "planet": {"land_area_km2": 1.4e8},
                            "landmasses": []}),
                encoding="utf-8")
        return folder

    # -- seed ------------------------------------------------------------

    def test_the_seed_is_recovered_from_the_world_s_own_config(self):
        from world.manager import _entry_from_dir

        self._world()
        entry = _entry_from_dir("world_cli")
        self.assertEqual(entry["seed"], 424242)
        self.assertEqual(entry["name"], "Ikataone")
        # A folder without a manifest is not a saved world, so it never
        # reads as one that can be opened.
        self.assertEqual(entry["project_status"], "incomplete")
        self.assertFalse(entry["ready"])
        self.assertNotIn("legacy", entry)

    def test_a_saved_seed_of_zero_is_a_seed_and_not_a_missing_value(self):
        from world.manager import _entry_from_dir

        self._world(seed=0)
        self.assertEqual(_entry_from_dir("world_cli")["seed"], 0)

    def test_a_world_with_no_config_at_all_reports_no_seed(self):
        from world.manager import _entry_from_dir

        self._world(config=False)
        self.assertIsNone(_entry_from_dir("world_cli")["seed"])

    def test_an_unreadable_config_does_not_break_the_listing(self):
        from world.manager import _entry_from_dir

        folder = self._world()
        (folder / "world_config.json").write_text("{not json", encoding="utf-8")
        entry = _entry_from_dir("world_cli")
        self.assertIsNone(entry["seed"])
        self.assertEqual(entry["name"], "Ikataone")

    # -- name ------------------------------------------------------------

    def test_a_cached_placeholder_never_outranks_the_real_name(self):
        from world.manager import _entry_from_dir

        self._world()
        for stale in ({"name": "World"},
                      {"name": "World 424242", "seed": 424242},
                      {"name": "World", "seed": None}):
            entry = _entry_from_dir("world_cli", stale)
            self.assertEqual(entry["name"], "Ikataone", stale)

    def test_a_name_the_author_chose_is_still_preserved(self):
        """The reason the cache is consulted at all. Do not regress this."""
        from world.manager import _entry_from_dir

        self._world()
        entry = _entry_from_dir("world_cli", {"name": "My Renamed World"})
        self.assertEqual(entry["name"], "My Renamed World")

    def test_the_placeholder_is_used_when_nothing_can_supply_a_name(self):
        from world.manager import _entry_from_dir

        self._world(summary=False)
        entry = _entry_from_dir("world_cli")
        # Never the string "World None", which is what an f-string produces
        # from a missing seed.
        self.assertEqual(entry["name"], "World 424242")
        self._world("world_bare", summary=False, config=False)
        self.assertEqual(_entry_from_dir("world_bare")["name"], "World")

    # -- the loop that made it permanent ---------------------------------

    def test_a_folder_without_a_manifest_is_not_listed(self):
        """No backward compatibility before 1.0: nothing adopts such a folder.

        Every world this version makes records its manifest before its first
        simulation, so the Library lists exactly the folders that have one.
        """
        from world.manager import list_worlds
        from world.manifest import ensure_manifest

        folder = self._world("world_racing", seed=20260827)
        self.assertEqual(list_worlds(), [])
        ensure_manifest(str(folder), world_id="world_racing", seed=20260827,
                        name="Amunis", project_status="generating")
        (entry,) = list_worlds()
        self.assertEqual((entry["id"], entry["seed"]), ("world_racing", 20260827))


    def test_saving_a_chapter_is_the_world_s_last_save(self):
        from world.manager import list_worlds
        from world.manifest import ensure_manifest, load_manifest
        from world.manuscript import create_book, create_chapter, save_chapter

        for name in ("world_written", "world_plain"):
            folder = self._world(name)
            ensure_manifest(str(folder), world_id=name, seed=7, name=name, project_status="ready")
            record = folder / "world.json"
            saved = json.loads(record.read_text())
            record.write_text(json.dumps({**saved, "updated_at": 1000 if name == "world_written" else 2000}))
        written = str(self.root / "world_written")
        self.assertEqual([row["id"] for row in list_worlds()], ["world_plain", "world_written"])
        create_book(written, "Salt")
        create_chapter(written, "Salt", "One")
        save_chapter(written, "Salt", "One", "She waited by the water.\n")
        first = list_worlds()[0]
        self.assertEqual(first["id"], "world_written")
        self.assertGreater(first["updated_at"], 1_700_000_000)
        self.assertEqual(load_manifest(written)["updated_at"], 1000)

    def test_a_world_whose_file_is_damaged_is_named_not_forgotten(self):
        from world.manager import list_worlds, unreadable_worlds
        from world.manifest import ensure_manifest

        for name in ("world_whole", "world_cut", "world_empty"):
            ensure_manifest(str(self._world(name)), world_id=name, seed=7,
                            name="Amunis", project_status="ready")
        self._world("world_bare")
        cut = self.root / "world_cut" / "world.json"
        cut.write_text(cut.read_text()[:40])
        (self.root / "world_empty" / "world.json").write_text("")
        self.assertEqual([entry["id"] for entry in list_worlds()], ["world_whole"])
        self.assertEqual(unreadable_worlds(), ["world_cut", "world_empty"])


class AtlasSourceTests(LibraryIdentityTests):
    """Whether illustrated plates can be drawn later is on the entry itself."""

    def test_a_world_without_an_atlas_source_says_so_on_its_entry(self):
        from world.manager import _entry_from_dir

        self._world()
        self.assertIs(_entry_from_dir("world_cli")["has_atlas_source"], False)

    def test_a_world_with_an_atlas_source_says_so_too(self):
        from world.manager import _entry_from_dir

        folder = self._world()
        (folder / "atlas_source.json").write_text("{}", encoding="utf-8")
        self.assertIs(_entry_from_dir("world_cli")["has_atlas_source"], True)


class WorldCardTests(unittest.TestCase):
    """The card says what each figure promises.

    Reproduced live: a world showed `REVISION=1  STATUS=r0001`, so the
    figure labelled Status displayed a revision identifier. A world with no
    recoverable seed also rendered a bare `#` with nothing after it.
    """

    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        self.source = (root / "web" / "library.js").read_text(encoding="utf-8")
        self.block = self.source.split("function renderArchiveGrid")[1]
        self.block = self.block.split("\n}\n")[0]

    def test_status_never_reports_a_revision_identifier(self):
        # One status helper serves the cards and Continue; a disc or region
        # map being built now says so in words (abbe22ee3), never an id.
        status = self.block.split("const statusLabel = ")[1].split(";\n")[0]
        self.assertTrue(status.rstrip().endswith(": statusLabelFor(w)"), status)
        self.assertIn("t('Building the disc map')", status)
        self.assertNotIn("revision", status)
        helper = self.source.split("function statusLabelFor")[1].split("\n    }\n")[0]
        self.assertIn(": t('Saved');", helper)
        self.assertNotIn("legacy", helper)
        self.assertNotIn("(w.active_revision || 'Committed')", self.block)

    def test_revision_metadata_is_not_repeated_on_library_cards(self):
        self.assertNotIn("w.active_revision", self.block)
        self.assertNotIn("w.revision_count", self.block)
        self.assertNotIn("context.figure(revisionLabel", self.block)

    def test_a_world_with_no_seed_shows_no_empty_hash(self):
        self.assertIn("w.seed === null || w.seed === undefined ? ''",
                      self.block)


class CommandLineAtlasSourceTests(unittest.TestCase):
    def test_the_flag_exists_and_is_opt_in(self):
        """Studio prepares the source; the CLI asks, because a scratch world
        may only be a sketch and the file is about a quarter of its size."""
        root = Path(__file__).resolve().parents[1]
        source = (root / "generate.py").read_text(encoding="utf-8")
        assert '"--prepare-atlas-source", action="store_true"' in source
        assert "prepare_deferred_atlas=args.prepare_atlas_source" in source
        # The default stays off, so no existing script changes size.
        assert "prepare_deferred_atlas=False" in source

    def test_a_finished_build_records_whether_it_saved_one(self):
        # A new world is built by the rebuild's pipeline (world.override).
        root = Path(__file__).resolve().parents[1]
        source = (root / "world" / "override.py").read_text(encoding="utf-8")
        assert 'atlas_source=os.path.exists(' in source


if __name__ == "__main__":
    unittest.main()
