"""Recoverable deletion: retention, restore, reclaim, and the size warning.

Before this, `delete_world` moved a project into `worlds/.trash` and nothing
ever read the folder again — no restore, no expiry, no way to reclaim the
space. 565 MB had accumulated invisibly on the author's own machine.
"""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from world import jobs
from world import paths


class TrashTestCase(unittest.TestCase):
    """Each test gets its own data root so nothing touches a real library.

    Every CartoVox path now resolves through ``world.paths.worlds_root`` on each
    call, so one patch redirects the manager, the trash and the HTTP layer
    together — they used to be three separate module constants that could
    drift apart.
    """

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.worlds = Path(self._temporary.name) / "worlds"
        self.worlds.mkdir(parents=True)
        self._patch = mock.patch("world.paths.worlds_root",
                                 lambda: self.worlds)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._temporary.cleanup()

    def make_world(self, world_id, *, status="completed", name="A World",
                   revision="r0001", payload=200_000):
        folder = self.worlds / world_id
        folder.mkdir()
        (folder / "world.json").write_text(json.dumps({
            "schema_version": 1, "id": world_id, "name": name, "seed": 123,
            "preset": "balanced", "project_status": status,
            "active_revision": revision, "revisions": [],
        }), encoding="utf-8")
        (folder / "payload.bin").write_bytes(b"x" * payload)
        return folder


class RetentionTests(TrashTestCase):
    def test_finished_and_abandoned_projects_get_different_windows(self):
        from world.manager import delete_world
        from world.trash import (COMPLETED_RETENTION_DAYS,
                                 INCOMPLETE_RETENTION_DAYS, trash_state)

        self.make_world("world_done", status="completed", name="Finished")
        self.make_world("world_gone", status="incomplete", name="Abandoned",
                        revision=None)
        self.assertTrue(delete_world("world_done"))
        self.assertTrue(delete_world("world_gone"))

        by_name = {row["name"]: row for row in trash_state()["entries"]}
        self.assertEqual(by_name["Finished"]["retention_days"],
                         COMPLETED_RETENTION_DAYS)
        self.assertEqual(by_name["Abandoned"]["retention_days"],
                         INCOMPLETE_RETENTION_DAYS)

    def test_interrupted_generation_uses_incomplete_retention(self):
        from world.manager import delete_world
        from world.trash import INCOMPLETE_RETENTION_DAYS, trash_state

        self.make_world("world_interrupted", status="interrupted",
                        name="Interrupted", revision=None)
        self.assertTrue(delete_world("world_interrupted"))
        entry = trash_state()["entries"][0]
        self.assertEqual(entry["project_status"], "interrupted")
        self.assertEqual(entry["retention_days"], INCOMPLETE_RETENTION_DAYS)

    def test_pruning_expires_the_abandoned_run_first(self):
        from world.manager import delete_world
        from world.trash import prune_trash, trash_state

        self.make_world("world_done", status="completed", name="Finished")
        self.make_world("world_gone", status="incomplete", name="Abandoned",
                        revision=None)
        delete_world("world_done")
        delete_world("world_gone")

        now = int(time.time())
        self.assertEqual(prune_trash(now), [])
        removed = prune_trash(now + 8 * 86400)
        self.assertEqual([row["name"] for row in removed], ["Abandoned"])
        self.assertEqual([row["name"] for row in trash_state()["entries"]],
                         ["Finished"])
        # And the finished world only goes at thirty days.
        removed = prune_trash(now + 31 * 86400)
        self.assertEqual([row["name"] for row in removed], ["Finished"])

    def test_size_never_expires_an_entry_early(self):
        import world.trash as trash
        from world.manager import delete_world

        self.make_world("world_big", name="Large")
        delete_world("world_big")
        with mock.patch.object(trash, "SOFT_LIMIT_BYTES", 1000):
            state = trash.trash_state()
            self.assertTrue(state["over_soft_limit"])
            self.assertIn("review threshold", state["warning"])
            # The warning is advisory. The project is still there.
            self.assertEqual(len(state["entries"]), 1)
        self.assertEqual(trash.prune_trash(), [])
        self.assertEqual(len(trash.trash_state()["entries"]), 1)


class RestoreTests(TrashTestCase):
    def test_a_deleted_world_comes_back_under_its_own_id(self):
        from world.manager import delete_world, list_worlds
        from world.trash import restore_from_trash, trash_state

        self.make_world("world_keep", name="Wanted Back")
        delete_world("world_keep")
        self.assertEqual([w["id"] for w in list_worlds()], [])

        entry = trash_state()["entries"][0]["entry_id"]
        result = restore_from_trash(entry)
        self.assertEqual(result["world_id"], "world_keep")
        self.assertFalse(result["renamed"])
        self.assertEqual([w["id"] for w in list_worlds()], ["world_keep"])
        self.assertEqual(trash_state()["entries"], [])

    def test_restore_never_overwrites_a_live_project(self):
        from world.manager import delete_world
        from world.trash import restore_from_trash

        self.make_world("world_clash", name="Original")
        delete_world("world_clash")
        # A world generated since the deletion has taken the id back.
        self.make_world("world_clash", name="Newer")

        from world.trash import trash_state
        result = restore_from_trash(trash_state()["entries"][0]["entry_id"])
        self.assertTrue(result["renamed"])
        self.assertNotEqual(result["world_id"], "world_clash")

        live = json.loads((self.worlds / "world_clash" / "world.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(live["name"], "Newer")
        restored = json.loads(
            (self.worlds / result["world_id"] / "world.json")
            .read_text(encoding="utf-8"))
        self.assertEqual(restored["name"], "Original")
        # The manifest must agree with the folder it now lives in.
        self.assertEqual(restored["id"], result["world_id"])

    def test_restoring_a_missing_entry_is_a_clear_error(self):
        from world.trash import restore_from_trash

        with self.assertRaises(KeyError):
            restore_from_trash("world_nothing-1700000000")

    def test_restore_does_not_require_a_cache_and_can_rebuild_it(self):
        from world.manager import delete_world
        from world.trash import restore_from_trash, trash_state
        from world.upsample import render_scaled_source

        folder = self.make_world("world_rebuild", name="Cacheless return")
        shape = (40, 80)
        np.savez_compressed(
            folder / "world_data.npz",
            elevation=np.zeros(shape, dtype=np.float32),
            land=np.zeros(shape, dtype=bool),
        )
        (folder / "world_config.json").write_text(json.dumps({
            "width": 80, "height": 40, "radius_km": 6100.0,
        }), encoding="utf-8")
        (folder / "world_summary.json").write_text(
            '{"names": {}}', encoding="utf-8")
        sources = folder / "projection_sources"
        sources.mkdir()
        (sources / "01_relief@2x.png").write_bytes(b"old-cache")
        (sources / "01_relief@2x.png.cache.json").write_text(
            "{}", encoding="utf-8")

        self.assertTrue(delete_world("world_rebuild"))
        entry = trash_state()["entries"][0]["entry_id"]
        restored = restore_from_trash(entry)
        restored_dir = self.worlds / restored["world_id"]
        self.assertFalse(
            (restored_dir / "projection_sources" / "01_relief@2x.png").exists())

        def fake_relief(*args, **_kwargs):
            Image.new("RGB", (160, 80), (20, 40, 60)).save(args[5])

        with mock.patch("world.render.render_relief", side_effect=fake_relief):
            rebuilt = render_scaled_source(str(restored_dir), "relief", 2)
        self.assertTrue(Path(rebuilt).is_file())
        with Image.open(rebuilt) as image:
            self.assertEqual(image.size, (160, 80))


class ReclaimTests(TrashTestCase):
    def test_permanent_delete_and_empty_free_the_space(self):
        from world.manager import delete_world
        from world.trash import (delete_trash_entry, empty_trash, trash_state)

        for index in range(3):
            self.make_world(f"world_{index}", name=f"World {index}")
            delete_world(f"world_{index}")

        state = trash_state()
        self.assertEqual(len(state["entries"]), 3)
        self.assertGreater(state["total_bytes"], 3 * 200_000)

        delete_trash_entry(state["entries"][0]["entry_id"])
        self.assertEqual(len(trash_state()["entries"]), 2)

        result = empty_trash()
        self.assertEqual(result["removed"], 2)
        self.assertGreater(result["freed_bytes"], 0)
        self.assertEqual(trash_state()["entries"], [])

    def test_entry_ids_cannot_escape_the_trash_folder(self):
        from world.trash import _entry_dir

        for bad in ("..", "../..", "a/b", os.path.abspath(os.sep)):
            with self.assertRaises(ValueError, msg=bad):
                _entry_dir(bad)

    def test_a_legacy_entry_without_a_receipt_is_still_listed(self):
        from world.trash import trash_root, trash_state

        # Worlds deleted by the old code have no receipt, only the folder name.
        stamp = int(time.time()) - 3 * 86400
        legacy = Path(trash_root()) / f"world_legacy-{stamp}"
        legacy.mkdir(parents=True)
        (legacy / "payload.bin").write_bytes(b"x" * 5000)

        entries = trash_state()["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["world_id"], "world_legacy")
        self.assertEqual(entries[0]["deleted_at"], stamp)
        self.assertEqual(entries[0]["size_bytes"], 5000)


class LibraryThumbnailTests(unittest.TestCase):
    """A world with no rendered maps must not hammer the local server."""

    def test_the_thumbnail_fallback_cannot_retry_forever(self):
        app = (Path(__file__).resolve().parents[1] / "web" / "library.js").read_text(
            encoding="utf-8")
        # The inline handler reassigned the same failing URL from inside its
        # own error event: measured at ~1,750 requests/second, indefinitely.
        # Comments may name the old pattern; code must not contain it.
        code = [line for line in app.splitlines()
                if not line.lstrip().startswith(("//", "*", "/*"))]
        self.assertEqual(
            [line.strip() for line in code if 'onerror="this.src=' in line], [])
        self.assertIn("data-thumb-fallback", app)
        # The whole handler: the picture's own load handler sits before it.
        block = app.split("img[data-thumb-fallback]")[1].split("\n        });\n")[0]
        self.assertIn("removeAttribute('data-thumb-fallback')", block)
        self.assertIn("img.outerHTML = missingCover()", block)


class LibraryTrashFeedbackTests(unittest.TestCase):
    def test_archive_refresh_finishes_before_restore_feedback_is_published(self):
        app = (Path(__file__).resolve().parents[1] / "web" / "library.js").read_text(
            encoding="utf-8")
        load_archive = app[app.index("async function loadArchive()") :]
        load_archive = load_archive[:load_archive.index(
            "async function trashCommand")]
        self.assertIn("await loadTrash();", load_archive)

        restore = app[app.index("const restore = event.target.closest") :]
        restore = restore[:restore.index("const remove = event.target.closest")]
        self.assertLess(
            restore.index("await loadArchive();"),
            restore.index("Restored to the library."),
        )


class JobRetirementTests(unittest.TestCase):
    """Finished jobs used to keep their whole transcript forever."""

    def test_finished_jobs_are_retired_but_running_ones_are_kept(self):
        import studio

        with studio.JOBS_LOCK:
            studio.JOBS.clear()
            for index in range(40):
                studio.JOBS[f"w{index}"] = {
                    "status": "completed", "started_at": float(index),
                    "logs": ["line"] * 100,
                }
            studio.JOBS["live"] = {
                "status": "running", "started_at": 0.0, "logs": [],
            }
            jobs.REGISTRY.retire_finished(keep=12)
            remaining = dict(studio.JOBS)
            studio.JOBS.clear()

        self.assertIn("live", remaining)
        finished = [k for k in remaining if k != "live"]
        self.assertEqual(len(finished), 12)
        # The most recent ones survive, so a reconnecting client can still
        # read how the last run ended.
        self.assertIn("w39", remaining)
        self.assertNotIn("w0", remaining)


if __name__ == "__main__":
    unittest.main()
