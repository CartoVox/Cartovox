"""Bring your own map: see what CartoVox read before it builds a world on it.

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

from app_composition_probe import run_app_section


import io
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from world import import_workshop as iw
from world.config import CONFIG
from world.sphere import Grid
from world.terrain_import import import_heightfield


REPO = Path(__file__).resolve().parents[1]


def png_bytes(array) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(array).astype(np.uint8)).save(buffer,
                                                             format="PNG")
    return buffer.getvalue()


def npy_bytes(array) -> bytes:
    buffer = io.BytesIO()
    np.save(buffer, np.asarray(array, dtype=float))
    return buffer.getvalue()


def image_bytes(array, format_name) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(array).astype(np.uint8)).save(
        buffer, format=format_name)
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


def political_map(height=240, width=480):
    """Finished-map fixture: shaded sea, coloured realms, ink and rivers."""
    y, x = np.mgrid[0:height, 0:width]
    sea_band = ((x // 32 + y // 24) % 4).astype(np.uint8)
    ocean_colours = np.array([
        (65, 91, 150), (76, 105, 165),
        (88, 119, 180), (96, 128, 188)], dtype=np.uint8)
    rgb = ocean_colours[sea_band]

    mask_image = Image.new("L", (width, height), 0)
    mask_draw = ImageDraw.Draw(mask_image)
    mask_draw.ellipse([42, 42, 215, 190], fill=255)
    mask_draw.polygon([(260, 35), (430, 28), (448, 108), (405, 200),
                       (275, 185), (238, 106)], fill=255)
    mask_draw.ellipse([220, 95, 285, 155], fill=255)
    expected = np.asarray(mask_image) > 0

    palette = np.array([(226, 202, 142), (176, 205, 150),
                        (216, 164, 161), (176, 190, 220)], dtype=np.uint8)
    realm = ((x // 55 + y // 70) % len(palette)).astype(int)
    rgb[expected] = palette[realm[expected]]
    image = Image.fromarray(rgb, mode="RGB")
    draw = ImageDraw.Draw(image)
    draw.ellipse([42, 42, 215, 190], outline=(26, 33, 48), width=3)
    draw.line([(260, 35), (430, 28), (448, 108), (405, 200),
               (275, 185), (238, 106), (260, 35)],
              fill=(26, 33, 48), width=3)
    draw.ellipse([220, 95, 285, 155], outline=(26, 33, 48), width=3)
    # A blue realm is still land because its coast/border isolates it from
    # the edge-connected ocean palette.
    draw.rectangle([110, 80, 170, 145], fill=(165, 187, 220),
                   outline=(30, 35, 48), width=3)
    # Common cartographic overlays that must not become sea tunnels or relief.
    for gx in range(60, width, 80):
        draw.line([(gx, 0), (gx, height)], fill=(126, 155, 201), width=1)
    draw.text((82, 104), "KINGDOM", fill=(28, 35, 52))
    draw.text((310, 92), "EMPIRE", fill=(28, 35, 52))
    draw.line([(360, 55), (350, 90), (370, 130), (355, 176)],
              fill=(52, 126, 194), width=2)
    for mx in range(300, 390, 14):
        draw.polygon([(mx, 76), (mx + 6, 62), (mx + 12, 76)],
                     fill=(218, 222, 220), outline=(70, 92, 120))
    return np.asarray(image), expected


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

    def test_common_bitmap_and_numeric_grid_formats_are_read(self):
        rgb = np.stack([height_map(40, 80)] * 3, -1)
        for extension, format_name in (("bmp", "BMP"), ("gif", "GIF")):
            source = iw.read_source(
                image_bytes(rgb, format_name), f"terrain.{extension}")
            self.assertEqual(source["shape"], [40, 80])

        csv_source = iw.read_source(
            b"-10,-5,1\n-8,2,9\n", "terrain.csv")
        self.assertEqual(csv_source["kind"], "numeric-grid")
        self.assertEqual(csv_source["field"].shape, (2, 3))

        archive = io.BytesIO()
        np.savez_compressed(archive, notes=np.arange(3),
                            elevation=np.arange(24).reshape(4, 6))
        npz_source = iw.read_source(archive.getvalue(), "terrain.npz")
        self.assertEqual(npz_source["array_key"], "elevation")
        self.assertEqual(npz_source["field"].shape, (4, 6))

    def test_esri_ascii_grid_header_and_nodata_are_understood(self):
        source = iw.read_source(b"""ncols 3
nrows 2
xllcorner 0
yllcorner 0
cellsize 1
NODATA_value -9999
-9999 1 2
3 4 5
""", "terrain.asc")
        self.assertEqual(source["shape"], [2, 3])
        self.assertTrue(np.isfinite(source["field"]).all())
        self.assertEqual(float(source["field"].min()), 1.0)

    def test_sixteen_bit_heightmaps_keep_high_precision_before_normalising(self):
        values = np.linspace(0, 65535, 800, dtype=np.uint16).reshape(20, 40)
        buffer = io.BytesIO()
        Image.fromarray(values).save(buffer, format="PNG")
        source = iw.read_source(buffer.getvalue(), "terrain.png")

        self.assertEqual(source["source_precision"], "high-bit-depth grayscale")
        self.assertGreater(np.unique(source["field"]).size, 256)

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

    def test_a_finished_political_map_gets_its_own_interpretation(self):
        rgb, _expected = political_map()
        detected = iw.detect_kind(iw.read_source(png_bytes(rgb), "atlas.png"))
        self.assertEqual(detected["kind"], "colour-map")
        self.assertGreater(detected["significant_colours"], 6)

    def test_numeric_data_is_certain_and_reports_its_range(self):
        source = iw.read_source(npy_bytes(np.linspace(-500, 900, 400).reshape(
            20, 20)), "t.npy")
        detected = iw.detect_kind(source)
        self.assertEqual(detected["confidence"], 1.0)
        self.assertEqual(detected["range"], [-500.0, 900.0])

    def test_transparency_is_identified_as_a_land_silhouette(self):
        rgba = np.zeros((60, 120, 4), dtype=np.uint8)
        rgba[12:48, 30:90] = (220, 210, 170, 255)
        detected = iw.detect_kind(iw.read_source(png_bytes(rgba), "island.png"))
        self.assertEqual(detected["kind"], "transparent-mask")
        self.assertGreater(detected["confidence"], 0.9)

    def test_physical_relief_palette_is_identified_as_hypsometric(self):
        rgb = np.zeros((100, 200, 3), dtype=np.uint8)
        rgb[:] = (45, 95, 175)
        for column in range(45, 155):
            ratio = (column - 45) / 109
            if ratio < 0.45:
                colour = (70 + int(90 * ratio), 150, 70)
            else:
                colour = (150 + int(80 * ratio), 115, 55)
            rgb[20:80, column] = colour
        rgb[40:60, 92:108] = (240, 238, 225)
        detected = iw.detect_kind(iw.read_source(png_bytes(rgb), "relief.png"))
        self.assertEqual(detected["kind"], "hypsometric-map")

    def test_the_author_may_override_the_detection(self):
        source = iw.read_source(png_bytes(np.stack([height_map()] * 3, -1)),
                                "t.png")
        result = iw.preview(source, [], kind="land-water")
        self.assertEqual(result["detected"]["kind"], "heightfield")
        self.assertEqual(result["using_kind"], "land-water")


class HypsometricRampTests(unittest.TestCase):
    def test_the_ramp_is_smooth_over_the_land_and_keeps_most_land_low(self):
        rgb = np.zeros((120, 200, 3), dtype=float)
        rgb[:] = (0.18, 0.37, 0.69)                       # sea
        land = np.zeros((120, 200), dtype=bool)
        land[20:100, 30:170] = True
        rgb[land] = (0.55, 0.72, 0.35)                    # green lowland
        rgb[40:80, 90:130] = (0.62, 0.42, 0.22)           # a brown highland
        # Stamped symbols: dark dots all over the lowland, as a drawn forest.
        rng = np.random.default_rng(2)
        dots = land & (rng.random(land.shape) < 0.2)
        rgb[dots] = (0.24, 0.20, 0.10)
        field = iw._hypsometric_field(rgb, land)
        self.assertGreaterEqual(float(field[land].min()), iw.HYPSOMETRIC_SHORE - 1e-6)
        self.assertLessEqual(float(field[land].max()), iw.HYPSOMETRIC_FOOTHILLS + 1e-6)
        self.assertLess(float(field[~land].max()), 0.5)
        # Neighbouring lowland cells differ by a hair, not by a stamped dot.
        lowland = field[25:35, 40:80]
        self.assertLess(float(np.abs(np.diff(lowland, axis=1)).max()), 0.004)
        # The brown highland still reads higher than the green around it.
        self.assertGreater(float(field[60, 110]), float(field[30, 50]) + 0.02)
        # Most land is low: the median sits in the bottom third of the band.
        band = iw.HYPSOMETRIC_FOOTHILLS - iw.HYPSOMETRIC_SHORE
        self.assertLess(float(np.median(field[land])), iw.HYPSOMETRIC_SHORE + band / 3)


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
    def test_colour_map_recovers_coast_without_labels_or_rivers(self):
        rgb, expected = political_map()
        source = iw.read_source(png_bytes(rgb), "atlas.png")
        result = iw.preview(
            source, [{"op": "despeckle", "min_cells": 8}],
            width=expected.shape[1], height=expected.shape[0])
        actual = result["land_mask"]
        intersection = int((actual & expected).sum())
        union = int((actual | expected).sum())
        self.assertGreater(intersection / union, 0.86)
        self.assertEqual(result["using_kind"], "colour-map")
        self.assertEqual(result["interpretation"]["method"],
                         "shared coastline reader")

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
        # CartoVox cannot tell an inverted heightfield from a correct one; both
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
        self.assertTrue(safe["preview_data_url"].startswith(
            "data:image/png;base64,"))
        json.dumps(safe)

    def test_the_land_mask_travels_as_an_exact_one_bit_png(self):
        import base64
        import io
        result = iw.inspect(png_bytes(reference_map()), "t.png")
        url = result["land_mask_data_url"]
        self.assertTrue(url.startswith("data:image/png;base64,"))
        with Image.open(io.BytesIO(base64.b64decode(url.partition(",")[2]))) as image:
            decoded = np.asarray(image.convert("L")) >= 128
        source = iw.read_source(png_bytes(reference_map()), "t.png")
        land = iw.preview(source, width=source["field"].shape[1],
                          height=source["field"].shape[0])["land_mask"]
        self.assertEqual(decoded.shape, land.shape)
        self.assertTrue(np.array_equal(decoded, land))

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

    def test_confirmed_colour_map_prepares_a_binary_generation_mask(self):
        rgb, _expected = political_map()
        prepared = iw.prepare_generation(
            png_bytes(rgb), "atlas.png",
            [{"op": "despeckle", "min_cells": 8}], kind="colour-map")
        self.assertEqual(prepared["terrain_image_mode"], "land-water")
        self.assertEqual(prepared["terrain_sea_level_fraction"], 0.5)
        with Image.open(io.BytesIO(prepared["data"])) as image:
            colours = image.convert("RGB").getcolors(maxcolors=8)
        self.assertEqual(len(colours), 2)
        self.assertGreater(
            prepared["report"]["realized_land_fraction"], 0.10)
        self.assertIn("exact mask", prepared["report"]["note"])

    def test_a_hand_traced_mask_keeps_its_provenance_through_the_upload(self):
        import base64
        from studio_routes.jobs import _terrain_upload

        mask = np.zeros((64, 128), dtype=np.uint8)
        mask[10:50, 20:90] = 255
        mask[25:35, 40:60] = 0
        buffer = io.BytesIO()
        Image.fromarray(mask).save(buffer, "PNG")
        data_url = "data:image/png;base64," + base64.b64encode(
            buffer.getvalue()).decode("ascii")
        upload = {
            "name": "coast-traced.png", "data_url": data_url,
            "traced": {"source": "coast.jpg", "land_outlines": 1,
                       "water_outlines": 1, "width": 128, "height": 64},
            "interpretation": {"confirmed": True, "kind": "land-water",
                               "operations": [], "sea_level": 0.5},
        }
        with tempfile.TemporaryDirectory() as root:
            prepared = _terrain_upload(upload, root)
        report = prepared["preparation"]["report"]
        self.assertEqual(report["traced_outline"], {
            "source": "coast.jpg", "land_outlines": 1, "water_outlines": 1,
            "mask_width": 128, "mask_height": 64})
        self.assertEqual(prepared["preparation"]["terrain_image_mode"],
                         "land-water")
        self.assertAlmostEqual(report["realized_land_fraction"], 0.317, places=2)
        # The upload without a trace carries no such claim.
        del upload["traced"]
        with tempfile.TemporaryDirectory() as root:
            plain = _terrain_upload(upload, root)
        self.assertNotIn("traced_outline", plain["preparation"]["report"])

    def test_a_blank_canvas_drawing_keeps_its_provenance_through_the_upload(self):
        import base64
        from studio_routes.jobs import _terrain_upload

        # What the canvas exports: a grayscale heightfield with the ocean at
        # 0.30, lowland at 0.58, and a raised range, sea level at 0.5.
        grey = np.full((64, 128), 77, dtype=np.uint8)
        grey[12:52, 20:100] = 148
        grey[28:36, 40:80] = 230
        buffer = io.BytesIO()
        Image.fromarray(grey, mode="L").save(buffer, "PNG")
        data_url = "data:image/png;base64," + base64.b64encode(
            buffer.getvalue()).decode("ascii")
        upload = {
            "name": "drawn-world.png", "data_url": data_url,
            "drawn": {"width": 128, "height": 64, "strokes": 9,
                      "tools": ["land", "raise", "water"], "starter_seed": 4471,
                      "land_share": 0.39,
                      "rivers": [{"points": [[-20.0, 30.0], [-10.0, 25.5], [0.0, 20.0]]},
                                 {"points": [[5, 5]]}],
                      "labels": [{"text": "Ashford", "kind": "place",
                                  "lat": 12.5, "lon": -30.25},
                                 {"text": "", "kind": "place", "lat": 0, "lon": 0}]},
            "interpretation": {"confirmed": True, "kind": "heightfield",
                               "operations": [], "sea_level": 0.5},
        }
        with tempfile.TemporaryDirectory() as root:
            prepared = _terrain_upload(upload, root)
        report = prepared["preparation"]["report"]
        self.assertEqual(report["drawn_canvas"], {
            "canvas_width": 128, "canvas_height": 64, "strokes": 9,
            "tools_used": ["land", "raise", "water"], "starter_seed": 4471,
            "land_share": 0.39,
            "rivers": [{"points": [[-20.0, 30.0], [-10.0, 25.5], [0.0, 20.0]]}],
            # A drawing that did not say otherwise keeps its own rivers: the
            # canvas already carved their valleys into the surface it sent.
            "rivers_mode": "author",
            "labels": [{"text": "Ashford", "kind": "place",
                        "lon": -30.25, "lat": 12.5}],
            "realms": [], "cities": [], "roads": [], "sea_lanes": [], "cover": None,
            "river_count": 1, "label_count": 1,
            "realm_count": 0, "city_count": 0, "road_count": 0, "sea_lane_count": 0})
        self.assertEqual(report["using_kind"], "heightfield")
        self.assertEqual(prepared["preparation"]["terrain_image_mode"],
                         "heightfield")
        self.assertEqual(
            prepared["preparation"]["terrain_sea_level_fraction"], 0.5)
        self.assertAlmostEqual(report["realized_land_fraction"], 0.39, places=2)
        # The relief survives: the exported PNG is the surface itself, not a
        # two-colour mask.
        with Image.open(io.BytesIO(prepared["preparation"]["data"])) as image:
            levels = sorted(v for _, v in image.convert("L").getcolors())
        self.assertEqual(levels, [77, 148, 230])
        # A starter seed that is not an integer is not invented.
        upload["drawn"]["starter_seed"] = None
        with tempfile.TemporaryDirectory() as root:
            plain = _terrain_upload(upload, root)
        self.assertIsNone(
            plain["preparation"]["report"]["drawn_canvas"]["starter_seed"])
        del upload["drawn"]
        with tempfile.TemporaryDirectory() as root:
            plain = _terrain_upload(upload, root)
        self.assertNotIn("drawn_canvas", plain["preparation"]["report"])

    def test_borders_cities_roads_and_painted_cover_travel_with_the_drawing(self):
        import base64
        from studio_routes.jobs import _terrain_upload
        from world.map_reading import CLASS_IDS

        grey = np.full((64, 128), 77, dtype=np.uint8)
        grey[12:52, 20:100] = 148
        buffer = io.BytesIO()
        Image.fromarray(grey, mode="L").save(buffer, "PNG")
        data_url = "data:image/png;base64," + base64.b64encode(
            buffer.getvalue()).decode("ascii")
        # The cover raster the canvas paints beside its heightfield: forest
        # (index 0) over the west of the land, desert (2) over the east, and
        # 255 wherever nothing was painted.
        cover = np.full((64, 128), 255, dtype=np.uint8)
        cover[16:48, 24:60] = 0
        cover[16:48, 60:96] = 2
        cover_buffer = io.BytesIO()
        Image.fromarray(cover, mode="L").save(cover_buffer, "PNG")
        cover_url = "data:image/png;base64," + base64.b64encode(
            cover_buffer.getvalue()).decode("ascii")
        upload = {
            "name": "drawn-world.png", "data_url": data_url,
            "drawn": {"width": 128, "height": 64, "strokes": 3, "tools": ["land"],
                      "starter_seed": None, "land_share": 0.39,
                      "realms": [{"name": " Vael ", "colour": "#e4b85f",
                                  "points": [[-40, 30], [20, 30], [20, -20], [-40, -20]]},
                                 {"name": "Flat", "colour": "red", "points": [[0, 0], [1, 1]]}],
                      "cities": [{"name": "Aurum", "kind": "capital", "realm": "Vael",
                                  "lat": 5.5, "lon": -10.25},
                                 {"name": "Nowhere", "kind": "capital", "lat": "x", "lon": 0}],
                      "roads": [{"points": [[-10, 5], [0, 6], [10, 7]]}, {"points": [[1, 1]]}],
                      "cover": {"data_url": cover_url,
                                "classes": ["forest", "grassland", "desert", "wetland",
                                            "tundra", "ice"]}},
            "interpretation": {"confirmed": True, "kind": "heightfield",
                               "operations": [], "sea_level": 0.5},
        }
        with tempfile.TemporaryDirectory() as root:
            prepared = _terrain_upload(upload, root)
        report = prepared["preparation"]["report"]["drawn_canvas"]
        self.assertEqual(report["realms"], [{"name": "Vael", "colour": "#e4b85f",
                                             "points": [[-40.0, 30.0], [20.0, 30.0],
                                                        [20.0, -20.0], [-40.0, -20.0]]}])
        self.assertEqual(report["cities"], [{"name": "Aurum", "kind": "capital",
                                             "realm": "Vael", "lon": -10.25, "lat": 5.5}])
        self.assertEqual(report["roads"], [{"points": [[-10.0, 5.0], [0.0, 6.0], [10.0, 7.0]]}])
        self.assertEqual((report["realm_count"], report["city_count"], report["road_count"]),
                         (1, 1, 1))
        self.assertAlmostEqual(report["cover"]["painted_share"],
                               (32 * 72) / (64 * 128), places=3)
        self.assertEqual(set(report["cover"]["classes"]), {"forest", "desert"})
        # The painted cover became the class raster the climate reads, in
        # the shared class ids, with unpainted ground left to the reading.
        classes = prepared["preparation"]["class_index"]
        ids = list(CLASS_IDS)
        self.assertEqual(classes.shape, (64, 128))
        self.assertEqual(int(classes[32, 40]), ids.index("forest"))
        self.assertEqual(int(classes[32, 80]), ids.index("desert"))
        self.assertEqual(int(classes[2, 2]), 255)

    def test_world_completion_places_the_import_on_a_global_coverage_mask(self):
        rgb = np.zeros((60, 80, 3), dtype=np.uint8)
        rgb[:] = (24, 72, 156)
        rgb[10:50, 15:65] = 255
        prepared = iw.prepare_generation(
            png_bytes(rgb), "region.png", kind="land-water",
            complete_world=True, coverage_fraction=0.48)

        completion = prepared["report"]["world_completion"]
        self.assertTrue(completion["enabled"])
        self.assertLess(completion["imported_canvas_share"], 0.5)
        with Image.open(io.BytesIO(prepared["data"])) as image:
            self.assertEqual(image.mode, "RGBA")
            alpha = np.asarray(image)[..., 3]
        self.assertTrue((alpha == 0).any())
        self.assertTrue((alpha == 255).any())

    def test_completed_numeric_import_uses_a_portable_npz_foundation(self):
        prepared = iw.prepare_generation(
            npy_bytes(np.linspace(-500, 1500, 800).reshape(20, 40)),
            "region.npy", complete_world=True, coverage_fraction=0.4)
        self.assertEqual(prepared["extension"], ".npz")
        with np.load(io.BytesIO(prepared["data"])) as archive:
            self.assertEqual(set(archive.files), {"elevation", "coverage", "authored_land"})

    def test_large_source_is_bounded_before_float_expansion(self):
        large = Image.new("RGB", (2600, 1300), (50, 90, 160))
        buffer = io.BytesIO()
        large.save(buffer, format="PNG")
        source = iw.read_source(buffer.getvalue(), "large.png")
        self.assertEqual(source["shape"], [1300, 2600])
        self.assertLessEqual(source["field"].shape[1], iw.MAX_WORKING_WIDTH)
        self.assertLessEqual(source["field"].shape[0], iw.MAX_WORKING_HEIGHT)


class GenerationIntegrationTests(unittest.TestCase):
    def test_core_importer_auto_detects_a_finished_colour_map(self):
        rgb, expected = political_map()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "political.png")
            Image.fromarray(rgb).save(path)
            cfg = replace(
                CONFIG, width=480, height=240, out_dir=folder,
                terrain_heightmap_path=path, terrain_image_mode="auto")
            reference = np.linspace(-4000.0, 5000.0, 480)[None, :]
            reference = np.repeat(reference, 240, axis=0)
            imported = import_heightfield(
                cfg, Grid(480, 240, cfg.radius_km),
                reference_elevation=reference)
            self.assertEqual(
                imported.report["mapping"]["applied_image_mode"],
                "colour-map")
            overlap = (imported.land & expected).sum() / (
                imported.land | expected).sum()
            self.assertGreater(overlap, 0.80)

    def test_completion_keeps_imported_cells_and_generated_continents_outside(self):
        rgb = np.zeros((60, 80, 3), dtype=np.uint8)
        rgb[:] = (24, 72, 156)
        rgb[10:50, 15:65] = 255
        prepared = iw.prepare_generation(
            png_bytes(rgb), "region.png", kind="land-water",
            complete_world=True, coverage_fraction=0.45)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "prepared.png")
            Path(path).write_bytes(prepared["data"])
            cfg = replace(
                CONFIG, width=128, height=64, out_dir=folder,
                terrain_heightmap_path=path,
                terrain_image_mode="land-water",
                terrain_complete_world=True)
            reference = np.full((64, 128), -1200.0, dtype=float)
            reference[12:52, :18] = 850.0
            imported = import_heightfield(
                cfg, Grid(128, 64, cfg.radius_km),
                reference_elevation=reference)

            self.assertTrue(imported.land[30, 5])
            self.assertEqual(imported.elevation[30, 5], 850.0)
            self.assertTrue(imported.report["mapping"]["world_completion"])

    def test_ui_confirms_the_preview_and_generation_uses_its_recipe(self):
        workshop = (REPO / 'web' / 'import-workshop.js').read_text(encoding='utf-8')
        server = (REPO / 'studio_routes' / 'jobs.py').read_text(encoding='utf-8')
        server += (REPO / 'world' / 'job_runners.py').read_text(encoding='utf-8')
        self.assertIn('data-confirm-import', workshop)
        self.assertIn('interpretation.confirmed = true', workshop)
        self.assertIn('terrainImportUpload?.interpretation?.confirmed', workshop)
        result = run_app_section('create-drawing', """
          let config;const calls=[];
          window.AtlasImportWorkshop={create:options=>{config=options;return {};}};
          actions.requestConfirmation=options=>{calls.push(options);return false;};
          section.composeImportWorkshopDomain();
          return {confirmed:await config.requestConfirmation({title:'Use this interpretation?'}),calls,state:config.state===state};
        """)
        self.assertEqual(result, {'confirmed': False, 'calls': [{'title': 'Use this interpretation?'}], 'state': True})
        for contract in ('prepare_generation(', 'terrain_import_recipe.json', 'source_map_original'):
            self.assertIn(contract, server)


if __name__ == "__main__":
    unittest.main()


class LabelMarkTests(unittest.TestCase):
    """Map lettering read as land is removed; islets are not."""

    def _mask(self):
        mask = np.zeros((120, 240), dtype=bool)
        # A row of five glyph-sized marks on one baseline: a name in open water.
        for i in range(5):
            mask[40:44, 20 + i * 7: 20 + i * 7 + 4] = True
        mask[40, 21] = mask[43, 22] = False   # letters are not solid blocks
        # A word whose letters merged into one short wide block.
        mask[90:94, 150:163] = True
        # Islets: one round, and a cluster at different heights.
        mask[60:66, 100:106] = True
        mask[60, 100] = mask[60, 105] = mask[65, 100] = mask[65, 105] = False
        mask[10:15, 200:205] = True
        mask[18:22, 209:213] = True
        mask[26:29, 217:220] = True
        # A real island.
        mask[70:110, 30:80] = True
        return mask

    def test_a_row_of_glyphs_and_a_merged_word_go_and_islets_stay(self):
        from world.import_workshop import _remove_label_marks
        mask = self._mask()
        out, removed = _remove_label_marks(mask)
        self.assertEqual(removed, 6)
        self.assertFalse(out[40:44, 20:55].any(), "the lettering row is gone")
        self.assertFalse(out[90:94, 150:163].any(), "the merged word is gone")
        self.assertTrue(out[60:66, 100:106].any(), "a round islet stays")
        self.assertTrue(out[10:15, 200:205].all() and out[26:29, 217:220].all(),
                        "islets at different heights are not a baseline")
        self.assertTrue(out[70:110, 30:80].all(), "an island is untouched")

    def test_despeckling_a_preview_counts_the_lettering_it_removed(self):
        from world.import_workshop import preview, read_source
        mask = self._mask()
        rgb = np.where(mask[..., None], np.array([153, 179, 102]), np.array([51, 89, 153])).astype(np.uint8)
        buffer = io.BytesIO()
        Image.fromarray(rgb, mode="RGB").save(buffer, "PNG")
        source = read_source(buffer.getvalue(), "labels.png")
        cleaned = preview(source, [{"op": "despeckle", "min_cells": 4}], kind="colour-map",
                          width=240, height=120)
        self.assertGreaterEqual(cleaned["after"]["specks_removed"], 6)
        self.assertLessEqual(cleaned["after"]["landmasses"], 5)


# ---------------------------------------------------------------------------
# The review panel's own surface
# ---------------------------------------------------------------------------

def test_both_previews_open_the_inspector():
    """The pair styles both images `cursor: zoom-in`.

    Only the uploaded map carried the handle that goes with it, so the
    interpreted coastline beside it offered a zoom it could not do -- the
    worst kind of dead control, because the cursor promised it. The
    inspector shows the source with the interpretation over it, which is
    what either image is a thumbnail of.
    """
    source = (REPO / "web" / "import-workshop.js").read_text(encoding="utf-8")
    pair = source[source.index('<div class="import-preview-pair">'):]
    pair = pair[:pair.index("</div>")]
    assert pair.count("data-import-zoom") == 2, (
        "both previews open the inspector, or neither should look like it does")
    assert "data-import-original" in pair and "data-world-placement" in pair
    styles = (REPO / "web" / "styles.css").read_text(encoding="utf-8")
    assert ".import-preview-pair img { cursor: zoom-in; }" in styles


def test_each_preview_opens_the_inspector_on_its_own_layer():
    """Two thumbnails showing different things, and one window.

    Making both open it was only half the job: the window composites the
    upload at full opacity with the coastline faint over it, so pressing the
    interpreted coastline showed the upload -- the same map either press,
    and not the one in the box that was pressed.

    The window now opens on the layer that was pressed, and the opacity
    slider still blends between them, which is what the window is for.
    """
    source = (REPO / "web" / "import-workshop.js").read_text(encoding="utf-8")
    handler = source[source.index("const zoom = target.closest?.('[data-import-zoom]')"):]
    handler = handler[:handler.index("return;") + len("return;")]
    assert "data-world-placement" in handler, (
        "the press has to know which of the two thumbnails it was")
    assert "'preview'" in handler and "'source'" in handler

    viewer = (REPO / "web" / "import-viewer.js").read_text(encoding="utf-8")
    assert "options.emphasis === 'preview'" in viewer
    # The overlay's alpha was a constant, so the interpretation could never
    # be the subject however the window was opened.
    assert "state.previewAlpha" in viewer
    assert "state.mode === 'trace' ? 0.35 : 0.6;" not in viewer
    # Tracing keeps its own balance: there the upload is what is traced over.
    assert "state.mode === 'trace' ? 0.55 :" in viewer


def test_the_review_head_is_one_band_not_three():
    """Title, file and the two things you can do to that file.

    They were three stacked rows saying nearly the same thing, costing ~90px
    above the previews on every screen before any of the work began.
    """
    source = (REPO / "web" / "import-workshop.js").read_text(encoding="utf-8")
    head = source[source.index('<div class="import-workshop-head">'):]
    head = head[:head.index("import-review-layout")]
    assert "importSourceControls()" in head, "the file row lives in the head"
    # Where the coastline stands is said in the step's action bar, beside
    # the confirmation it is about.
    bar = source[source.index('<div class="import-generation-actions"'):]
    bar = bar[:bar.index("data-confirm-import")]
    assert "import-uncommitted" in bar
    # And not also as a band of its own beneath it. The loading and reading
    # states emit the row on its own, which is right: there is no head to
    # sit in yet, only a spinner.
    review = source[source.index('<div class="import-workshop-head">'):]
    review = review[:review.index("import-review-layout")]
    assert review.count("importSourceControls()") == 1


def test_the_options_column_grows_with_the_window():
    """"How should CartoVox read it?" is what the panel exists to collect.

    Capped at 380px while the previews took `1fr`, a 2,000px window gave two
    map thumbnails 1,500px and left the decisions in a laptop's worth of
    space. Measured after: 380px at 1440 (unchanged, so no narrow screen
    regressed) and 554px at 2000.
    """
    styles = (REPO / "web" / "styles.css").read_text(encoding="utf-8")
    block = styles[styles.index(".import-review-layout {"):]
    block = block[:block.index("}")]
    assert "clamp(" in block, "a fixed cap is what left it at 380px"
    assert "minmax(280px, 380px)" not in block
    # A floor that does not regress the width it had, and a ceiling so a
    # column of selects does not run to half a metre.
    assert "clamp(380px, 40%, 620px)" in block


def test_review_map_lands_on_the_act_that_clears_the_block():
    """From the Create sheet the review is already on screen.

    "Review map" switched to the bench and scrolled the panel into view.
    Both are already true there -- the panel sits a few hundred pixels under
    the button -- so the press did nothing at all, which is what an author
    reports as a dead button.

    The card says "not confirmed", so the thing it is asking for is the
    coastline confirmation. That is where the press lands now, and the panel
    flashes on arrival so the click always says something happened.
    """
    source = (REPO / "web" / "import-workshop.js").read_text(encoding="utf-8")
    body = source[source.index("function reviewMap()"):]
    body = body[:body.index("function clearTerrainImport")]
    # Still opens the bench for the cases where it is not on screen.
    assert "context.openAdvanced?.()" in body
    assert "context.showMapReview?.()" in body
    # And now lands on the confirmation rather than the panel's middle.
    assert "[data-confirm-import]:not([disabled])" in body
    assert "focus?.({ preventScroll: true })" in body
    assert "route-highlight" in body, "the press needs to be visible"
    styles = (REPO / "web" / "styles.css").read_text(encoding="utf-8")
    assert ".route-highlight {" in styles
