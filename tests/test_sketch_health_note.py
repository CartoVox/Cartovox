"""A Sketch's coarse grid is the tier the author chose, not a health finding."""

import unittest
from dataclasses import replace

import numpy as np

from world.config import CONFIG
from world.health import build_simulation_health, normalize_simulation_health
from world.sphere import Grid


def _report(width, height):
    grid = Grid(width, height, CONFIG.radius_km)
    cfg = replace(CONFIG, width=width, height=height, global_mean_precip_mm=1000.0,
                  target_ice_fraction=-1.0)
    _, xx = np.mgrid[:height, :width]
    land = xx >= width // 5
    elevation = np.where(land, 300.0, -3500.0)
    return build_simulation_health(grid, cfg, elevation=elevation, land=land)


def _resolution(report):
    return next(check for check in report["checks"]
                if check["id"] == "data.production_resolution")


class SketchHealthNoteTests(unittest.TestCase):
    def test_a_sketch_grid_is_a_note_that_costs_nothing(self):
        sketch = _report(360, 180)
        check = _resolution(sketch)
        self.assertEqual(check["status"], "info")
        self.assertEqual(check["score_effect"], 0)
        self.assertEqual(check["title"], "You built a Sketch: coarse by design")
        self.assertIn("360 by 180", check["message"])
        self.assertIn("Rebuild at full simulation resolution", check["suggested_action"])
        self.assertEqual(check["evidence"]["draft_tier"], "sketch")
        self.assertNotIn(check, [row for row in sketch["checks"]
                                 if row["status"] in {"warning", "error"}])
        self.assertIn("i18n", check)

    def test_another_coarse_grid_is_still_a_finding(self):
        coarse = _report(300, 150)
        check = _resolution(coarse)
        self.assertEqual(check["status"], "warning")
        self.assertEqual(check["score_effect"], -5)
        self.assertNotIn("draft_tier", check["evidence"])

    def test_a_saved_sketch_warning_reads_as_the_note_with_its_score_back(self):
        saved = _report(300, 150)
        check = _resolution(saved)
        # A report saved before the note: the Sketch grid counted as a warning.
        check["evidence"].update(width=360, height=180)
        before_warnings = saved["counts"]["warnings"]
        normalized = normalize_simulation_health(saved)
        note = _resolution(normalized)
        self.assertEqual(note["status"], "info")
        self.assertEqual(note["evidence"]["draft_tier"], "sketch")
        self.assertEqual(normalized["score"], min(100, saved["score"] + 5))
        self.assertEqual(normalized["counts"]["warnings"], before_warnings - 1)
        if not normalized["counts"]["warnings"] and not normalized["counts"]["errors"]:
            self.assertEqual(normalized["status"], "healthy")
        # Everything else the report saved is kept as it was.
        others = [row["id"] for row in saved["checks"]]
        self.assertEqual([row["id"] for row in normalized["checks"]], others)

    def test_a_saved_report_of_another_grid_is_left_alone(self):
        saved = _report(300, 150)
        normalized = normalize_simulation_health(saved)
        self.assertEqual(_resolution(normalized)["status"], "warning")
        self.assertEqual(normalized["score"], saved["score"])


    def test_the_note_keeps_an_older_reports_own_schema(self):
        from world.health import draft_tier_as_note

        saved = _report(300, 150)
        _resolution(saved)["evidence"].update(width=360, height=180)
        saved["schema_version"] = 3
        noted = draft_tier_as_note(saved)
        # The overview reads the schema to decide whether to ask for the
        # current checks; the note must not answer that question for it.
        self.assertEqual(noted["schema_version"], 3)
        self.assertEqual(_resolution(noted)["status"], "info")
        # A report with no Sketch warning is handed back as it is.
        empty = {"schema_version": 3, "checks": []}
        self.assertIs(draft_tier_as_note(empty), empty)


if __name__ == "__main__":
    unittest.main()
