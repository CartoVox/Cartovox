"""Bring your own map: see what Atlas read before it builds a world on it.

Importing already worked; what it never did was show its working. An author
picked a file and the next thing they saw was a finished planet, so a
coastline read the wrong way round, or label ink taken for mountains, only
surfaced minutes later in the shape of a world they had not drawn.

What these tests defend:

* detection says *why*, and can be overridden, because a silent guess is the
  thing that goes wrong;
* cleanup does what it claims and reports what it did;
* label ink comes out of a coloured map before it becomes terrain;
* the numbers reported can actually discriminate — a percentile threshold
  that always returns three per cent is worse than no number;
* and the workshop says plainly which of the author's intentions an image
  cannot carry, rather than accepting them and inventing its own.
"""

import io
import unittest

import numpy as np
from PIL import Image, ImageDraw

from world import import_workshop as iw


def png_bytes(array) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(array).astype(np.uint8)).save(buffer,
                                                             format="PNG")
    return buffer.getvalue()


def npy_bytes(array) -> bytes:
    buffer = io.BytesIO()
    np.save(buffer, np.asarray(array, dtype=float))
    return buffer.getvalue()


def height_map(height=120, width=240, seed=3):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:height, 0:width]
    blob = np.exp(-(((y - height / 2) / (height / 3.4)) ** 2
                    + ((x - width / 2) / (width / 3.2)) ** 2))
    return np.clip(blob * 255 + rng.normal(0, 10, (height, width)), 0, 255)


def reference_map(height=120, width=240):
    """A drawn map: blue sea, pale land, and black label ink over it."""
    image = Image.new("RGB", (width, height), (60, 110, 190))
    draw = ImageDraw.Draw(image)
    draw.ellipse([60, 25, 180, 95], fill=(238, 236, 228))
    draw.text((95, 55), "MIDLANDS", fill=(15, 15, 18))
    return np.asarray(image)


class ReadTests(unittest.TestCase):
    def test_an_image_reads_as_luminance_with_its_colour_kept(self):
        source = iw.read_source(png_bytes(height_map()), "t.png")
        self.assertEqual(source["kind"], "image")
        self.assertIsNotNone(source["rgb"])
        self.assertEqual(source["field"].shape, (120, 240))

    def test_a_numeric_array_reads_as_metres(self):
        source = iw.read_source(npy_bytes(np.zeros((10, 20))), "t.npy")
        self.assertEqual(source["kind"], "elevation-metres")
        self.assertEqual(source["units"], "metres")

    def test_an_empty_or_oversized_upload_is_refused(self):
        with self.assertRaises(ValueError):
            iw.read_source(b"", "t.png")
        with self.assertRaises(ValueError):
            iw.read_source(b"x" * (iw.MAX_SOURCE_BYTES + 1), "t.png")

    def test_an_unreadable_file_says_so_rather_than_crashing(self):
        with self.assertRaises(ValueError):
            iw.read_source(b"not an image at all", "t.png")
        with self.assertRaises(ValueError):
            iw.read_source(b"not an array", "t.npy")

    def test_a_non_finite_or_wrongly_shaped_array_is_refused(self):
        with self.assertRaises(ValueError):
            iw.read_source(npy_bytes(np.full((4, 4), np.nan)), "t.npy")
        with self.assertRaises(ValueError):
            iw.read_source(npy_bytes(np.zeros((4, 4, 3))), "t.npy")


class DetectionTests(unittest.TestCase):
    def test_a_greyscale_surface_reads_as_a_heightfield(self):
        source = iw.read_source(png_bytes(np.stack([height_map()] * 3, -1)),
                                "t.png")
        detected = iw.detect_kind(source)
        self.assertEqual(detected["kind"], "heightfield")
        self.assertTrue(detected["reason"])

    def test_a_drawn_map_reads_as_land_and_water(self):
        source = iw.read_source(png_bytes(reference_map()), "t.png")
        detected = iw.detect_kind(source)
        self.assertEqual(detected["kind"], "land-water")
        self.assertGreater(detected["confidence"], 0.5)
        self.assertIn("water", detected["reason"])

    def test_numeric_data_is_certain_and_reports_its_range(self):
        source = iw.read_source(npy_bytes(np.linspace(-500, 900, 400).reshape(
            20, 20)), "t.npy")
        detected = iw.detect_kind(source)
        self.assertEqual(detected["confidence"], 1.0)
        self.assertEqual(detected["range"], [-500.0, 900.0])

    def test_the_author_may_override_the_detection(self):
        source = iw.read_source(png_bytes(np.stack([height_map()] * 3, -1)),
                                "t.png")
        result = iw.preview(source, [], kind="land-water")
        self.assertEqual(result["detected"]["kind"], "heightfield")
        self.assertEqual(result["using_kind"], "land-water")


class OperationTests(unittest.TestCase):
    def setUp(self):
        self.source = iw.read_source(
            png_bytes(np.stack([height_map()] * 3, -1)), "t.png")

    def test_invert_turns_the_surface_over(self):
        before = self.source["field"]
        after = iw.apply_operations(self.source, [{"op": "invert"}])["field"]
        self.assertAlmostEqual(float(before.max() + before.min()),
                               float(after.max() + after.min()), places=5)
        self.assertLess(float(np.corrcoef(before.ravel(),
                                          after.ravel())[0, 1]), -0.9)

    def test_crop_rotate_and_flip_change_the_shape_or_the_order(self):
        cropped = iw.apply_operations(
            self.source, [{"op": "crop", "top": 10, "left": 20,
                           "bottom": 90, "right": 200}])["field"]
        self.assertEqual(cropped.shape, (80, 180))
        rotated = iw.apply_operations(
            self.source, [{"op": "rotate", "quarter_turns": 1}])["field"]
        self.assertEqual(rotated.shape, (240, 120))
        flipped = iw.apply_operations(
            self.source, [{"op": "flip", "axis": "vertical"}])["field"]
        self.assertTrue(np.allclose(flipped, np.flip(self.source["field"], 0)))

    def test_roll_moves_the_seam_without_losing_anything(self):
        rolled = iw.apply_operations(
            self.source, [{"op": "roll", "columns": 60}])["field"]
        self.assertAlmostEqual(float(rolled.sum()),
                               float(self.source["field"].sum()), places=3)

    def test_threshold_leaves_only_two_values(self):
        out = iw.apply_operations(self.source,
                                  [{"op": "threshold", "at": 0.5}])["field"]
        self.assertEqual(set(np.unique(out).tolist()), {0.0, 1.0})

    def test_smoothing_reduces_variation_and_wraps_the_seam(self):
        out = iw.apply_operations(self.source,
                                  [{"op": "smooth", "radius": 3}])["field"]
        self.assertLess(float(out.std()), float(self.source["field"].std()))
        spike = np.zeros((10, 20))
        spike[5, 0] = 1.0
        self.assertGreater(float(iw._blur(spike, 2)[5, -1]), 0.0)

    def test_an_unknown_or_impossible_operation_is_reported_not_applied(self):
        outcome = iw.apply_operations(self.source, [
            {"op": "teleport"},
            {"op": "crop", "top": 0, "bottom": 1, "left": 0, "right": 1}])
        self.assertEqual(len(outcome["rejected"]), 2)
        self.assertEqual(outcome["applied"], [])

    def test_operations_apply_in_the_order_given(self):
        outcome = iw.apply_operations(self.source, [
            {"op": "invert"}, {"op": "threshold", "at": 0.5}])
        self.assertEqual([step["op"] for step in outcome["applied"]],
                         ["invert", "threshold"])


class InkTests(unittest.TestCase):
    def test_label_ink_is_lifted_out_of_a_drawn_map(self):
        # Left in place, a caption becomes a mountain range.
        source = iw.read_source(png_bytes(reference_map()), "t.png")
        before = source["field"]
        outcome = iw.remove_ink(source["rgb"], before)
        self.assertGreater(outcome["removed_share"], 0.0)
        ink = outcome["mask"]
        self.assertGreater(float(outcome["field"][ink].mean()),
                           float(before[ink].mean()))

    def test_removing_ink_leaves_the_rest_of_the_map_alone(self):
        source = iw.read_source(png_bytes(reference_map()), "t.png")
        outcome = iw.remove_ink(source["rgb"], source["field"])
        untouched = ~outcome["mask"]
        self.assertTrue(np.allclose(outcome["field"][untouched],
                                    source["field"][untouched]))

    def test_a_map_with_no_ink_is_returned_unchanged(self):
        plain = np.stack([np.full((40, 60), 200.0)] * 3, -1)
        source = iw.read_source(png_bytes(plain), "t.png")
        outcome = iw.remove_ink(source["rgb"], source["field"])
        self.assertEqual(outcome["removed_share"], 0.0)

    def test_ink_removal_needs_colour_and_says_so(self):
        source = iw.read_source(npy_bytes(np.zeros((20, 30))), "t.npy")
        outcome = iw.apply_operations(source, [{"op": "remove_ink"}])
        self.assertEqual(outcome["applied"], [])
        self.assertIn("colour", outcome["rejected"][0]["reason"])


class PreviewTests(unittest.TestCase):
    def test_despeckling_removes_specks_without_moving_the_coast(self):
        rng = np.random.default_rng(5)
        mask = np.zeros((120, 240))
        mask[30:90, 60:180] = 1.0
        mask[rng.random((120, 240)) < 0.006] = 1.0
        source = iw.read_source(png_bytes(np.stack([mask * 255] * 3, -1)),
                                "t.png")
        raw = iw.preview(source, [], kind="land-water")
        clean = iw.preview(source, [{"op": "despeckle", "min_cells": 8}],
                           kind="land-water")
        self.assertLess(clean["after"]["landmasses"],
                        raw["after"]["landmasses"])
        self.assertGreater(clean["after"]["specks_removed"], 0)
        self.assertAlmostEqual(clean["after"]["land_share"],
                               raw["after"]["land_share"], delta=0.02)

    def test_the_reported_channel_share_can_actually_vary(self):
        # A ninety-seventh-percentile threshold made this three per cent of
        # land whatever the terrain, which is a number that cannot inform.
        source = iw.read_source(png_bytes(np.stack([height_map()] * 3, -1)),
                                "t.png")
        shares = {iw.preview(source, [], sea_level=level)
                  ["drainage"]["channel_share_of_land"]
                  for level in (0.25, 0.45, 0.65)}
        self.assertGreater(len(shares), 1)

    def test_the_drainage_note_does_not_claim_to_detect_inversion(self):
        # Atlas cannot tell an inverted heightfield from a correct one; both
        # drain perfectly well. Saying otherwise would be a false promise.
        source = iw.read_source(png_bytes(np.stack([height_map()] * 3, -1)),
                                "t.png")
        note = iw.preview(source, [])["drainage"]["note"]
        self.assertIn("cannot tell", note)

    def test_a_world_with_no_land_reports_no_drainage_rather_than_failing(self):
        source = iw.read_source(png_bytes(np.zeros((60, 120, 3))), "t.png")
        result = iw.preview(source, [], sea_level=0.5)
        self.assertEqual(result["after"]["land_share"], 0.0)
        self.assertFalse(result["drainage"]["available"])

    def test_before_and_after_are_both_reported(self):
        source = iw.read_source(png_bytes(np.stack([height_map()] * 3, -1)),
                                "t.png")
        result = iw.preview(source, [{"op": "invert"}], sea_level=0.5)
        self.assertIn("land_share", result["before"])
        self.assertIn("land_share", result["after"])
        self.assertNotEqual(result["before"]["land_share"],
                            result["after"]["land_share"])


class IntentTests(unittest.TestCase):
    def test_an_image_cannot_carry_names_borders_or_routes(self):
        report = iw.intent_report(
            ["coastline", "elevation", "names", "borders", "routes"], "image")
        honoured = {row["intent"] for row in report["honoured"]}
        unavailable = {row["intent"] for row in report["unavailable"]}
        self.assertEqual(honoured, {"coastline", "elevation"})
        self.assertEqual(unavailable, {"names", "borders", "routes"})
        for row in report["unavailable"]:
            self.assertTrue(row["note"])

    def test_an_unknown_intent_is_reported_not_silently_dropped(self):
        report = iw.intent_report(["coastline", "vibes"], "image")
        self.assertEqual(report["unknown"], ["vibes"])

    def test_every_intent_declares_whether_an_image_can_carry_it(self):
        for key, spec in iw.INTENTS.items():
            self.assertIn("from_image", spec, key)
            self.assertTrue(spec["label"], key)
            self.assertTrue(spec["note"], key)


class PlanTests(unittest.TestCase):
    def test_the_plan_names_every_stage_that_is_rebuilt(self):
        plan = iw.rebuild_plan("heightfield")
        stages = {row["stage"] for row in plan["rebuilt"]}
        for expected in ("climate", "hydrology", "biomes", "civilisation"):
            self.assertIn(expected, stages)
        for row in plan["rebuilt"]:
            self.assertTrue(row["detail"])

    def test_a_flat_mask_is_told_it_has_no_surface_to_keep(self):
        plan = iw.rebuild_plan("land-water")
        self.assertTrue(any("no surface" in line for line in plan["kept"]))

    def test_numeric_metres_keep_their_own_elevations(self):
        plan = iw.rebuild_plan("elevation-metres")
        self.assertTrue(any("metres" in line for line in plan["kept"]))


class InspectTests(unittest.TestCase):
    def test_the_reportable_result_carries_no_rasters(self):
        import json
        result = iw.inspect(png_bytes(reference_map()), "t.png",
                            [{"op": "remove_ink"}],
                            intents=["coastline", "names"])
        safe = iw.json_safe(result)
        self.assertNotIn("_land", safe)
        self.assertNotIn("_elevation", safe)
        json.dumps(safe)

    def test_a_preview_plate_can_be_rendered(self):
        import os
        import tempfile
        result = iw.inspect(png_bytes(reference_map()), "t.png")
        with tempfile.TemporaryDirectory() as folder:
            path = iw.render_preview(result, os.path.join(folder, "p.png"))
            self.assertTrue(os.path.getsize(path) > 0)
            with Image.open(path) as image:
                self.assertEqual(image.size,
                                 (iw.PREVIEW_WIDTH, iw.PREVIEW_HEIGHT))


if __name__ == "__main__":
    unittest.main()
