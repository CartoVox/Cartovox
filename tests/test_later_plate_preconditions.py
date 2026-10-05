"""The later-plate routes refuse before they start, and never guess a seed.

Two findings, reproduced live against four worlds:

* `POST /atlas/render-unlabelled` and `/atlas/render-deferred` answered
  ``200 {"status": "started"}`` for worlds that had no `atlas_source.json`,
  then failed the job on that precondition. The client was told a rebuild had
  begun for something that could never work, and it cost a job slot.

* Both read ``int(manifest.get("seed") or 60613)``. `60613` is `CONFIG.seed`'s
  shipped default, so an unmanifested world was re-derived under the default
  seed while its real one sat in `world_config.json`. It was not reachable in
  a harmful way — the atlas-source check happened to refuse first — but a
  re-derivation path that silently substitutes a different seed is the exact
  "silently change its geography" this project promises not to do. Revision
  restore had the same line, and restoring *does* re-run the whole cascade.
"""

import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import studio
from world.manager import saved_world_seed


def _handler(path: str, body=None):
    payload = json.dumps(body or {}).encode("utf-8")
    instance = studio.StudioHandler.__new__(studio.StudioHandler)
    instance.path = path
    instance.command = "POST"
    instance.rfile = io.BytesIO(payload)
    instance.server = SimpleNamespace(
        server_address=("127.0.0.1", 43126),
        atlas_session_token="test-session-token",
    )
    instance.headers = {"Host": "127.0.0.1:43126",
                        "Content-Length": str(len(payload))}
    instance.json_responses = []
    instance._send_json = lambda body, status=200: (
        instance.json_responses.append((body, status)))
    return instance


class LaterPlatePreconditionTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.world = self.root / "world_test"
        self.world.mkdir()
        (self.world / "world_config.json").write_text(
            json.dumps({"seed": 991}), encoding="utf-8")
        self._patch = patch("world.paths.worlds_root", lambda: self.root)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._temporary.cleanup()

    def _post(self, suffix, body=None):
        handler = _handler(f"/api/worlds/world_test{suffix}", body)
        with patch.object(studio.StudioHandler, "_authorize_mutation",
                          return_value=True):
            studio.StudioHandler._dispatch_post(handler)
        return handler.json_responses[-1]

    # -- the precondition is synchronous ---------------------------------

    def test_a_world_with_no_atlas_source_is_refused_before_a_job_starts(self):
        for route in ("/atlas/render-unlabelled", "/atlas/render-deferred",
                      "/atlas/render-variants"):
            payload, status = self._post(route)
            self.assertEqual(status, 409, route)
            self.assertEqual(payload["reason"], "no_atlas_source", route)
            self.assertIn("re-simulate it once", payload["error"])
            # Nothing was queued for a request that cannot succeed.
            self.assertNotIn("world_test", studio.JOBS)

    # -- the seed is never guessed ---------------------------------------

    def test_the_seed_comes_from_the_world_and_never_from_the_default(self):
        from world.config import CONFIG

        self.assertEqual(saved_world_seed(str(self.world)), 991)
        self.assertNotEqual(saved_world_seed(str(self.world)),
                            CONFIG.seed)

    def test_a_world_that_cannot_state_its_seed_reports_none(self):
        (self.world / "world_config.json").unlink()
        self.assertIsNone(saved_world_seed(str(self.world)))

    def test_an_unreadable_seed_is_unknown_rather_than_the_default(self):
        (self.world / "world_config.json").write_text(
            json.dumps({"seed": "not a number"}), encoding="utf-8")
        self.assertIsNone(saved_world_seed(str(self.world)))

    def test_no_route_still_substitutes_the_shipped_default_seed(self):
        """The pattern is gone from every re-derivation path.

        Comment lines are skipped: the helper that replaced it quotes the old
        expression to explain what it is for.
        """
        source = Path(studio.__file__).read_text(encoding="utf-8")
        offenders = [
            line.strip() for line in source.splitlines()
            if not line.strip().startswith("#")
            and 'seed") or 60613' in line
        ]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
