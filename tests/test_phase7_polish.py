"""Three smaller findings from exercising Phase 6 and 7.

* `/sculpt-preview` read the pending edits from `elevation_nudges` and ignored
  every other key, so a body that named them anything else previewed nothing
  and answered 200. A mistyped field looked exactly like a world the brushes
  had not touched — the same shape as the `?quick=1` flag bug, and it cost a
  diagnostic cycle for the same reason.

* The Original/4x comparison in the README differs in two ways, not one: the
  graticule is drawn only at 1x, deliberately, because a grid ruled at 1x line
  weight reads as hairline noise on a sheet four times larger. As evidence for
  "does 4x reduce blur" that is a confounded pair, and the caption did not say
  so.

* The capability tour took about two-fifths of a 375 x 812 viewport on first
  load, over the content it describes.
"""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import studio
from world.manifest import update_manifest

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
SHELL_CSS = (ROOT / "web" / "dashboard-shell.css").read_text(encoding="utf-8")


def _handler(path: str, body):
    payload = json.dumps(body).encode("utf-8")
    instance = studio.StudioHandler.__new__(studio.StudioHandler)
    instance.path = path
    instance.command = "POST"
    instance.rfile = __import__("io").BytesIO(payload)
    instance.server = SimpleNamespace(
        server_address=("127.0.0.1", 43127),
        atlas_session_token="test-session-token")
    instance.headers = {"Host": "127.0.0.1:43127",
                        "Content-Length": str(len(payload))}
    instance.json_responses = []
    instance._send_json = lambda body_, status=200: (
        instance.json_responses.append((body_, status)))
    return instance


class SculptPreviewBodyTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        (self.root / "world_test").mkdir()
        self._patch = patch("world.paths.worlds_root", lambda: self.root)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._temporary.cleanup()

    def _post(self, body):
        handler = _handler("/api/worlds/world_test/sculpt-preview", body)
        with patch.object(studio.StudioHandler, "_authorize_mutation",
                          return_value=True):
            studio.StudioHandler._dispatch_post(handler)
        return handler.json_responses[-1]

    def test_edits_under_another_name_are_rejected_rather_than_ignored(self):
        payload, status = self._post({"operations": [{"lat": 1, "lon": 2}]})
        self.assertEqual(status, 400)
        self.assertIn("elevation_nudges", payload["error"])
        # Say what arrived, so the caller can see their own typo.
        self.assertEqual(payload["received"], ["operations"])

    def test_an_empty_body_still_means_no_pending_edits(self):
        """This is how the editor clears the overlay. It must not 400."""
        _payload, status = self._post({})
        self.assertNotEqual(status, 400)

    def test_a_revision_check_without_edits_is_still_allowed(self):
        _payload, status = self._post({"active_revision": "r0001"})
        self.assertNotEqual(status, 400)


class AppliedEditReplacementSafetyTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        world = self.root / "world_test"
        world.mkdir()
        update_manifest(str(world), {"active_revision": "r0002"})
        self._patch = patch("world.paths.worlds_root", lambda: self.root)
        self._patch.start()
        # Any edit request to a finished world may issue its collection card
        # (studio.py _with_project_edit), which lives under the data root.
        self._data = patch.dict("os.environ", {"CARTOVOX_DATA_DIR": str(self.root.resolve() / "data")})
        self._data.start()

    def tearDown(self):
        self._data.stop()
        self._patch.stop()
        self._temporary.cleanup()

    def _post(self, body):
        handler = _handler("/api/worlds/world_test/resimulate", body)
        with patch.object(studio.StudioHandler, "_authorize_mutation",
                          return_value=True):
            studio.StudioHandler._dispatch_post(handler)
        return handler.json_responses[-1]

    def test_replace_requires_the_loaded_revision(self):
        payload, status = self._post({
            "override_strategy": "replace", "overrides": {}})
        self.assertEqual(status, 400)
        self.assertEqual(payload["active_revision"], "r0002")

    def test_stale_replacement_is_refused_before_a_job_starts(self):
        payload, status = self._post({
            "override_strategy": "replace", "active_revision": "r0001",
            "overrides": {}})
        self.assertEqual(status, 409)
        self.assertEqual(payload["active_revision"], "r0002")
        self.assertIn("Reload", payload["error"])

    def test_unknown_strategy_is_rejected(self):
        payload, status = self._post({
            "override_strategy": "overwrite", "overrides": {}})
        self.assertEqual(status, 400)
        self.assertIn("append or replace", payload["error"])


class ProductEvidenceTests(unittest.TestCase):
    def test_the_zoom_comparison_declares_its_other_difference(self):
        section = README.split("### Same simulated cells, sharper drawing")[1]
        section = section.split("\n## ")[0]
        self.assertIn("graticule", section)
        # The point of saying it: 4x did not remove the grid as a feature.
        self.assertIn("not something 4× removed for you", section)
        # And since Delta V9 no drawing rules the grid in: the Grid over the
        # map is the only one, in the map and in its exports.
        self.assertIn("no density draws it any more", section)
        self.assertIn("turn on the Grid over the map", section)

    def test_the_resolution_honesty_claim_is_still_there(self):
        section = README.split("### Same simulated cells, sharper drawing")[1]
        section = section.split("\n## ")[0]
        self.assertIn("does not add simulation", section)
        self.assertIn("1440 × 720 simulation", section)


class MobileTourTests(unittest.TestCase):
    def test_the_tour_is_bounded_on_a_phone(self):
        mobile = SHELL_CSS.split(".capability-tour {\n    right: 8px;")[1]
        mobile = mobile.split("}")[0]
        self.assertIn("max-height", mobile)
        # Bounded but not truncated: every step keeps all of its words.
        self.assertIn("overflow-y: auto", mobile)

    def test_the_desktop_tour_is_unchanged(self):
        desktop = SHELL_CSS.split(".capability-tour {")[1].split("}")[0]
        self.assertIn("width: min(360px", desktop)
        self.assertNotIn("max-height", desktop)


if __name__ == "__main__":
    unittest.main()
