"""A world's name and seed survive the library index.

Both were reproduced live against four worlds in an isolated library.

* **Seed** was never recovered at all: `_entry_from_dir` read the display name
  out of `world_summary.json` but took the seed only from a manifest or from
  the cache, so every world generated from the command line sat in the library
  with `seed: None` and a bare `#` on its card — while `world_config.json` in
  the same folder held the value. `migrate_legacy_world` had always read it
  from there; the index path simply did not.

* **Name** could be poisoned permanently. Indexing a world whose summary is
  not written yet — opening the Library while a build runs is enough — cached
  this module's own `World` placeholder. From then on the cached value
  outranked the real name, and `rebuild_index` could never repair it because
  it feeds itself its previous answer. Only adoption fixed it, because
  `migrate_legacy_world` uses the opposite precedence.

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
        # Still legacy — recovering the seed is not the same as adopting it.
        self.assertEqual(entry["project_status"], "legacy")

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

    def test_indexing_during_a_build_does_not_poison_the_name_forever(self):
        """The exact live reproduction, start to finish."""
        from world.manager import rebuild_index, list_worlds

        # 1. The build has begun: config exists, the summary does not yet.
        folder = self._world("world_racing", seed=20260827, summary=False)
        rebuild_index()
        self.assertEqual(list_worlds()[0]["name"], "World 20260827")

        # 2. The build finishes and writes its summary.
        (folder / "world_summary.json").write_text(
            json.dumps({"names": {"world": "Amunis"},
                        "planet": {}, "landmasses": []}), encoding="utf-8")

        # 3. Rebuilding the library must now repair itself, rather than
        #    feeding itself the placeholder it cached a moment ago.
        rebuild_index()
        entry = list_worlds()[0]
        self.assertEqual(entry["name"], "Amunis")
        self.assertEqual(entry["seed"], 20260827)


class AdoptionLimitsTests(LibraryIdentityTests):
    """What a world cannot do is said when the author asks to adopt it.

    `generate.py` writes to a scratch `out/` directory and never registers a
    world, so a world that reaches the library from outside Studio has no
    `atlas_source.json` and cannot draw illustrated plates without one
    re-simulation. The map catalog already reported that, but not until the
    author had gone looking for a plate and found the entry greyed out.
    """

    def test_a_world_without_an_atlas_source_says_so_on_its_entry(self):
        from world.manager import _entry_from_dir

        self._world()
        self.assertIs(_entry_from_dir("world_cli")["has_atlas_source"], False)

    def test_a_world_with_an_atlas_source_says_so_too(self):
        from world.manager import _entry_from_dir

        folder = self._world()
        (folder / "atlas_source.json").write_text("{}", encoding="utf-8")
        self.assertIs(_entry_from_dir("world_cli")["has_atlas_source"], True)

    def test_adoption_names_the_limit_it_cannot_lift(self):
        from world.manager import adoption_limits

        folder = self._world()
        limits = {row["id"] for row in adoption_limits(str(folder))}
        self.assertIn("no_atlas_source", limits)
        self.assertIn("no_numerical_archive", limits)

        (folder / "atlas_source.json").write_text("{}", encoding="utf-8")
        (folder / "world_data.npz").write_bytes(b"fields")
        self.assertEqual(adoption_limits(str(folder)), [])

    def test_adopting_reports_both_the_backup_and_the_limits(self):
        from world.manager import migrate_legacy_world

        self._world()
        adopted = migrate_legacy_world("world_cli")
        self.assertEqual(adopted["seed"], 424242)
        self.assertEqual(adopted["name"], "Ikataone")
        self.assertIn(".migration-backup", adopted["adoption"]["backup"])
        self.assertIn("no_atlas_source",
                      {row["id"] for row in adopted["adoption"]["limits"]})

    def test_the_client_warns_before_the_author_commits_to_adopting(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "web" / "library.js").read_text(encoding="utf-8")
        block = source.split("async function migrateLegacyWorld")[1]
        block = block.split("\n};")[0]
        self.assertIn("has_atlas_source === false", block)
        self.assertIn("one re-simulation", block)


class WorldCardTests(unittest.TestCase):
    """The card says what each figure promises.

    Reproduced live: an adopted world showed `REVISION=1  STATUS=r0001`, so
    the figure labelled Status displayed a revision identifier, while a legacy
    world in the same slot correctly said "Migration ready". A world with no
    recoverable seed also rendered a bare `#` with nothing after it.
    """

    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        self.source = (root / "web" / "library.js").read_text(encoding="utf-8")
        self.block = self.source.split("function renderArchiveGrid")[1]
        self.block = self.block.split("\n}\n")[0]

    def test_status_never_reports_a_revision_identifier(self):
        # One status helper serves the cards and Continue.
        self.assertIn("const statusLabel = statusLabelFor(w);", self.block)
        helper = self.source.split("function statusLabelFor")[1].split("\n    }\n")[0]
        self.assertIn("w.legacy ? t('Migration ready') : t('Saved')", helper)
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
