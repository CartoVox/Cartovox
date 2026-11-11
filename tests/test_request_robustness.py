"""Regressions for the post-v0.2 robustness pass.

Bad input must produce a clean 4xx with a readable reason. Before this pass
several endpoints raised out of the handler instead, which leaves
BaseHTTPRequestHandler with no status line to send: the client sees a dropped
connection (curl reports HTTP 000) and cannot tell refusal from a crash.
"""

import json
import math
import os
import tempfile
import unittest
from pathlib import Path

import studio
from world.campaign import load_campaigns, save_campaigns
from world.config import CONFIG, apply_dict_overrides, clamp_field
from world.historical_maps import load_historical_map
from world.manifest import atomic_write_json, json_safe, read_json
from world.regional_projects import load_regional_projects


REPO = Path(__file__).resolve().parents[1]


class NonFiniteConfigTests(unittest.TestCase):
    """NaN slipped through every bound, because NaN compares False to all."""

    def test_clamp_rejects_nan_instead_of_returning_it(self):
        with self.assertRaises(ValueError):
            clamp_field("target_land_fraction", float("nan"))

    def test_clamp_still_bounds_ordinary_and_infinite_values(self):
        self.assertEqual(clamp_field("n_cratons", -5), (1, True))
        self.assertEqual(clamp_field("n_cratons", 12), (12, False))
        with self.assertRaises(ValueError):
            clamp_field("axial_tilt_deg", float("inf"))

    def test_overrides_ignore_non_finite_values_and_keep_the_default(self):
        # float() accepts these strings and json.loads accepts the bare
        # NaN / Infinity literals, so this is reachable through the API.
        result = apply_dict_overrides(CONFIG, {
            "target_land_fraction": "nan",
            "axial_tilt_deg": "inf",
            "orbital_eccentricity": float("nan"),
        })
        self.assertEqual(result.target_land_fraction,
                         CONFIG.target_land_fraction)
        self.assertEqual(result.axial_tilt_deg, CONFIG.axial_tilt_deg)
        self.assertEqual(result.orbital_eccentricity,
                         CONFIG.orbital_eccentricity)

    def test_a_valid_override_beside_a_bad_one_still_applies(self):
        result = apply_dict_overrides(
            CONFIG, {"target_land_fraction": "nan", "n_cratons": 9})
        self.assertEqual(result.n_cratons, 9)
        self.assertEqual(result.target_land_fraction,
                         CONFIG.target_land_fraction)

    def test_every_override_path_shares_one_coercion_policy(self):
        # The preview had its own loop with no bounds and no finiteness check,
        # so `target_land_fraction: NaN` produced a preview of an all-land
        # planet while the committed generator would have refused it. The CLI
        # `--set` path had the same hole.
        preview = (REPO / "world" / "preview.py").read_text(encoding="utf-8")
        self.assertIn("apply_dict_overrides(cfg, overrides)", preview)
        self.assertNotIn("hasattr(cfg, k)", preview)

        generator = (REPO / "generate.py").read_text(encoding="utf-8")
        block = generator.split("def apply_overrides")[1].split("\ndef ")[0]
        self.assertIn("clamp_field", block)

    def test_preview_ignores_a_non_finite_override(self):
        from world.preview import generate_preview

        clean = generate_preview(7, width=120, height=60, include_image=False)
        poisoned = generate_preview(
            7, width=120, height=60, include_image=False,
            overrides={"target_land_fraction": float("nan")})
        self.assertEqual(poisoned["stats"]["land_fraction_pct"],
                         clean["stats"]["land_fraction_pct"])
        # The failure mode was a planet with no sea at all.
        self.assertLess(poisoned["stats"]["land_fraction_pct"], 90.0)


class JsonSafetyTests(unittest.TestCase):
    """Python writes NaN and Infinity as bare tokens; JSON.parse rejects them."""

    def test_json_safe_replaces_non_finite_floats_recursively(self):
        cleaned = json_safe({
            "a": float("nan"),
            "b": [float("inf"), 1.5, {"c": float("-inf")}],
            "d": "text",
            "e": 3,
        })
        self.assertIsNone(cleaned["a"])
        self.assertIsNone(cleaned["b"][0])
        self.assertEqual(cleaned["b"][1], 1.5)
        self.assertIsNone(cleaned["b"][2]["c"])
        self.assertEqual(cleaned["d"], "text")
        self.assertEqual(cleaned["e"], 3)
        # Strict encoding is what the browser will actually accept.
        json.dumps(cleaned, allow_nan=False)

    def test_saved_world_files_never_contain_bare_nan(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "world_summary.json")
            atomic_write_json(path, {"tide_hours": float("inf"),
                                     "median_m": 2.5})
            text = Path(path).read_text(encoding="utf-8")
            self.assertNotIn("Infinity", text)
            self.assertNotIn("NaN", text)
            self.assertIsNone(read_json(path)["tide_hours"])

    def test_the_server_encodes_strictly(self):
        source = (REPO / "studio.py").read_text(encoding="utf-8")
        block = source.split("def _send_json")[1].split("def ")[0]
        self.assertIn("json_safe(data)", block)
        self.assertIn("allow_nan=False", block)


class RequestParsingTests(unittest.TestCase):
    """Malformed requests must be answered, not dropped."""

    def setUp(self):
        self.source = (REPO / "studio.py").read_text(encoding="utf-8")

    def test_every_verb_runs_inside_the_guarded_wrapper(self):
        for verb in ("GET", "POST", "PATCH", "DELETE"):
            self.assertIn(
                f"def do_{verb}(self):\n        return self._guarded(",
                self.source,
                f"do_{verb} must not be able to raise out of the handler",
            )

    def test_patch_reads_a_bounded_and_validated_body(self):
        block = self.source.split("def _dispatch_patch")[1][:900]
        self.assertIn("_read_json_body", block)
        self.assertNotIn("json.loads", block)

    def test_body_reader_caps_size_and_rejects_bad_json(self):
        block = self.source.split("def _read_json_body")[1].split("\n    def ")[0]
        self.assertIn("MAX_JSON_BODY_BYTES", block)
        self.assertIn("413", block)
        self.assertIn("decode_json_object", block)

    def test_content_length_is_parsed_defensively(self):
        block = self.source.split("def _content_length")[1].split("\n    def ")[0]
        self.assertIn("parse_content_length", block)
        policy = (REPO / "studio_routes" / "request.py").read_text(
            encoding="utf-8")
        self.assertIn("except (TypeError, ValueError)", policy)
        self.assertIn("Content-Length must be a number", policy)
        self.assertIn("Request body is not valid JSON", policy)
        self.assertIn("Request body must be a JSON object", policy)

    def test_project_backup_import_uses_the_shared_twenty_gb_limit(self):
        block = self.source.split("def _receive_project_backup")[1].split(
            "\n    def ")[0]
        self.assertIn("content_len > MAX_PROJECT_BACKUP_BYTES", block)
        self.assertIn("Project backup is larger than 20 GB", block)
        policy = (REPO / "studio_routes" / "request.py").read_text(
            encoding="utf-8")
        self.assertIn(
            "MAX_PROJECT_BACKUP_BYTES = 20 * 1024 * 1024 * 1024",
            policy,
        )

    def test_numeric_request_fields_go_through_the_checked_helper(self):
        # /api/generate, /api/preview and /api/variations all called int()
        # or passed a raw string straight into the simulator.
        actions = (REPO / "studio_routes" / "actions.py").read_text(
            encoding="utf-8")
        jobs = (REPO / "studio_routes" / "jobs.py").read_text(encoding="utf-8")
        self.assertIn("def number_field", actions)
        for source, endpoint in ((jobs, "def post_generate("),
                                 (actions, "def post_preview("),
                                 (actions, "def post_variations(")):
            block = source.split(endpoint)[1][:600]
            self.assertIn("number_field", block, endpoint)

    def test_a_variation_size_that_is_not_a_number_is_a_400(self):
        # The progressive path called int() on width and height, and the
        # direct path handed them to the simulator unread.
        from studio_routes.actions import post_variations
        for field in ("width", "height"):
            for progressive in (False, True):
                answer = post_variations({field: "wide", "progressive": progressive}, {}, {})
                self.assertEqual(answer.status, 400, (field, progressive))
                self.assertIn(field, answer.body["error"])


class CorruptAuthorDataTests(unittest.TestCase):
    """One unreadable record must not destroy the whole file."""

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.world = self._temporary.name

    def tearDown(self):
        self._temporary.cleanup()

    def _write(self, name, payload):
        with open(os.path.join(self.world, name), "w", encoding="utf-8") as f:
            json.dump(payload, f)

    def test_a_corrupt_campaign_does_not_hide_the_good_ones(self):
        self._write("campaigns.json", {"campaigns": [
            {"id": "c1", "name": "Good"},
            {"id": "c2", "name": "Corrupt", "created_at": "yesterday"},
            {"id": "c3", "name": "Also good"},
        ]})
        data = load_campaigns(self.world)
        self.assertEqual([row["id"] for row in data["campaigns"]], ["c1", "c3"])
        self.assertEqual(data["skipped_records"], 1)
        self.assertEqual(data["active_id"], "c1")

    def test_a_corrupt_regional_project_does_not_hide_the_good_ones(self):
        self._write("regional_projects.json", {"projects": [
            {"id": "a", "title": "Good", "center": {"lat": 10, "lon": 20}},
            {"id": "b", "title": "Corrupt", "center": {"lat": "north", "lon": 20}},
        ]})
        data = load_regional_projects(self.world, decorate=False)
        self.assertEqual([row["id"] for row in data["projects"]], ["a"])
        self.assertEqual(data["skipped_records"], 1)

    def test_a_corrupt_era_does_not_hide_the_rest_of_the_chronicle(self):
        self._write("historical_map.json", {"eras": [
            {"id": "e1", "title": "Good"},
            {"id": "e2", "title": "Corrupt", "order": "first"},
            {"id": "e3", "title": "Also good"},
        ]})
        data = load_historical_map(self.world)
        self.assertEqual([row["id"] for row in data["eras"]], ["e1", "e3"])
        self.assertEqual(data["skipped_records"], 1)

    def test_saving_reports_what_it_could_not_keep(self):
        result = save_campaigns(self.world, {"campaigns": [
            {"id": "c1", "name": "Good"},
            {"id": "c2", "name": "Corrupt", "updated_at": "never"},
        ]})
        self.assertEqual(len(result["campaigns"]), 1)
        self.assertEqual(result["skipped_records"], 1)

    def test_the_studio_tells_the_author_records_were_skipped(self):
        app = (REPO / "web" / "app.js").read_text(encoding="utf-8")
        campaign = (REPO / "web" / "campaign.js").read_text(encoding="utf-8")
        chronicle = (REPO / "web" / "chronicle.js").read_text(encoding="utf-8")
        regional = (REPO / "web" / "regional-projects.js").read_text(
            encoding="utf-8")
        self.assertIn("function skippedRecordNote", campaign)
        self.assertIn("${skippedRecordNote(state.campaignData)}", campaign)
        # The regional status line is a translated sentence now; the note is
        # appended to it rather than interpolated into one template.
        self.assertIn("+ skippedRecordNote(state.regionalProjectData)",
                      regional)
        self.assertIn("${skippedRecordNote(data)}", chronicle)


if __name__ == "__main__":
    unittest.main()


class ErrorMessageTests(unittest.TestCase):
    """A "not found" answer should read as prose, not as a Python repr."""

    def test_a_key_error_loses_pythons_punctuation(self):
        handler = studio.StudioHandler
        self.assertEqual(
            handler._error_text(KeyError("Campaign not found")),
            "Campaign not found")

    def test_other_exceptions_are_reported_unchanged(self):
        handler = studio.StudioHandler
        self.assertEqual(handler._error_text(ValueError("Pick a location")),
                         "Pick a location")
        self.assertEqual(handler._error_text(KeyError()), "")

    def test_every_key_error_handler_uses_it(self):
        source = Path(studio.__file__).read_text(encoding="utf-8")
        lines = source.splitlines()
        for index, line in enumerate(lines):
            if "except KeyError as exc" in line:
                following = "\n".join(lines[index + 1:index + 3])
                self.assertIn("_error_text(exc)", following,
                              f"studio.py:{index + 1} still reprs its message")


def test_an_unexpected_failure_answers_500_with_its_reason(monkeypatch):
    # A Delta V9 tester's restore, rebuild and render all answered "could not
    # complete that request" and nothing else; the screenshot could not say
    # that an OSError from a Windows-only call was behind all three.
    import http.client
    import threading

    def broken(_handler):
        raise OSError(22, "The handle is invalid", None, 6)

    monkeypatch.setattr(studio.StudioHandler, "_dispatch_post", broken)
    monkeypatch.setattr(studio.traceback, "print_exc", lambda: None)
    instance, port = studio.create_server(0, "127.0.0.1")
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        connection.request("POST", "/api/worlds/w/revisions/r0001/restore", body=b"{}",
                           headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        body = json.loads(response.read())
        connection.close()
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=5)
    assert response.status == 500
    assert body["reason"] == "server_error"
    assert body["error"].startswith(
        "The local CartoVox server could not complete that request (")
    assert "OSError" in body["error"] and "The handle is invalid" in body["error"]
