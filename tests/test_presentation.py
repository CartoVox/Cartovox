"""A world's presentation: the projection its sheets are shown in.

The simulation stays equirectangular. The presentation is a lens: sheets are
warped on the way out, the viewer projects its overlays the same way, and the
two halves are held to one another here.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import numpy as np
from PIL import Image, PngImagePlugin

from world import presentation as pr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")


def _png_bytes(width=360, height=180, colour=(10, 20, 200), caption=None):
    image = Image.new("RGB", (width, height), colour)
    info = PngImagePlugin.PngInfo()
    if caption:
        info.add_text("atlas_caption", caption)
        info.add_text("atlas_caption_height", "40")
    out = io.BytesIO()
    image.save(out, format="PNG", pnginfo=info)
    return out.getvalue()


class ChoiceTests(unittest.TestCase):
    def test_the_choice_is_bounded_and_aliases_are_understood(self):
        self.assertEqual(pr.normalise_projection(None), "equal-earth")
        self.assertEqual(pr.normalise_projection("Equal_Earth"), "equal-earth")
        self.assertEqual(pr.normalise_projection("stretched"), "equirectangular")
        self.assertEqual(pr.normalise_projection("mercator"), "equal-earth",
                         "Mercator is an export, not a way to show a world")
        self.assertEqual([row["id"] for row in pr.projection_options()],
                         list(pr.PROJECTION_IDS))

    def test_the_presentation_is_saved_beside_the_world_and_read_back(self):
        with tempfile.TemporaryDirectory() as world:
            self.assertEqual(pr.load_presentation(world), {"projection": "equal-earth"})
            saved = pr.save_presentation(world, {"projection": "robinson"})
            self.assertEqual(saved["projection"], "robinson")
            with open(os.path.join(world, pr.PRESENTATION_FILE), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["projection"], "robinson")
            self.assertEqual(pr.load_presentation(world)["projection"], "robinson")
            self.assertEqual(pr.save_presentation(world, {"projection": "nonsense"})["projection"],
                             "equal-earth")


class MathsTests(unittest.TestCase):
    POINTS = ([-180, -90, 0, 45, 179.9, 0, 0, 120], [0, 30, 0, -60, 10, 89.9, -89.9, -45])

    def test_forward_and_inverse_are_one_another_in_every_projection(self):
        lon, lat = (np.asarray(v, dtype=float) for v in self.POINTS)
        for projection in pr.PROJECTION_IDS:
            fx, fy = pr.forward_fraction(projection, lon, lat)
            self.assertTrue(np.all((fx >= 0) & (fx <= 1) & (fy >= 0) & (fy <= 1)), projection)
            back_lon, back_lat, valid = pr.inverse_fraction(projection, fx, fy)
            self.assertTrue(valid.all(), projection)
            wrapped = ((back_lon - lon + 180.0) % 360.0) - 180.0
            self.assertLess(float(np.abs(wrapped).max()), 1e-6, projection)
            self.assertLess(float(np.abs(back_lat - lat).max()), 1e-6, projection)
            centre = pr.forward_fraction(projection, 0.0, 0.0)
            self.assertAlmostEqual(float(centre[0]), 0.5)
            self.assertAlmostEqual(float(centre[1]), 0.5)

    def test_the_sky_outside_the_world_is_known(self):
        for projection in ("equal-earth", "robinson", "mollweide"):
            _lon, _lat, valid = pr.inverse_fraction(projection, [0.0, 0.5], [0.0, 0.5])
            self.assertFalse(valid[0], projection)
            self.assertTrue(valid[1], projection)

    @unittest.skipUnless(NODE, "node is required to exercise the browser module")
    def test_the_browser_carries_the_same_formulas(self):
        points = list(zip(*self.POINTS))
        script = (
            "const p=require(%s); const pts=%s; const out={};"
            "for (const id of p.IDS) out[id]=pts.map(([lon,lat])=>{const f=p.toFraction(id,lon,lat);"
            "const b=p.fromFraction(id,f.x,f.y); return [f.x,f.y,b?b.lon:null,b?b.lat:null];});"
            "process.stdout.write(JSON.stringify(out));"
        ) % (json.dumps(os.path.join(ROOT, "web", "map-projection.js")), json.dumps(points))
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        browser = json.loads(result.stdout)
        lon, lat = (np.asarray(v, dtype=float) for v in self.POINTS)
        for projection in pr.PROJECTION_IDS:
            fx, fy = pr.forward_fraction(projection, lon, lat)
            rows = np.asarray(browser[projection], dtype=float)
            self.assertLess(float(np.abs(rows[:, 0] - fx).max()), 1e-9, projection)
            self.assertLess(float(np.abs(rows[:, 1] - fy).max()), 1e-9, projection)
            wrapped = ((rows[:, 2] - lon + 180.0) % 360.0) - 180.0
            self.assertLess(float(np.abs(wrapped).max()), 1e-6, projection)
            self.assertLess(float(np.abs(rows[:, 3] - lat).max()), 1e-6, projection)


class WarpTests(unittest.TestCase):
    def test_a_sheet_takes_the_projections_shape_and_its_caption_is_redrawn_not_warped(self):
        data = _png_bytes(caption="Biomes and vegetation")
        for projection in ("equal-earth", "robinson", "mollweide"):
            warped = Image.open(io.BytesIO(pr.project_png_bytes(data, projection)))
            self.assertEqual(warped.mode, "RGBA")
            self.assertAlmostEqual(warped.width / warped.height, pr.sheet_aspect(projection), delta=0.02)
            # The sky beyond the world's rim is transparent; the caption sits over it.
            self.assertEqual(warped.getpixel((0, warped.height // 2))[3], 255)
            self.assertEqual(warped.getpixel((0, warped.height - 1))[3], 0)
            self.assertEqual(warped.getpixel((5, 5))[3], 110)
        self.assertEqual(pr.project_png_bytes(data, "equirectangular"), data)

    def test_a_latitude_band_keeps_its_own_size(self):
        band = Image.new("RGB", (400, 120), (30, 120, 40))
        for projection in ("equal-earth", "robinson"):
            out = pr.project_band(band, projection, -40.0, 50.0, background=(238, 228, 202))
            self.assertEqual(out.size, band.size)
            self.assertEqual(out.mode, "RGB")
            # The paper shows at the corners where the band curves away.
            self.assertEqual(out.getpixel((0, 0)), (238, 228, 202))
            self.assertEqual(out.getpixel((200, 60)), (30, 120, 40))

    def test_a_served_file_is_warped_once_per_revision_into_cache(self):
        with tempfile.TemporaryDirectory() as world:
            source = os.path.join(world, "02_biomes.png")
            with open(source, "wb") as handle:
                handle.write(_png_bytes())
            first = pr.project_png_file(world, source, "equal-earth")
            self.assertTrue(first.startswith(os.path.join(world, "projections", "equal-earth", "presentation-v")))
            stamp = os.stat(first).st_mtime_ns
            again = pr.project_png_file(world, source, "equal-earth")
            self.assertEqual(again, first)
            self.assertEqual(os.stat(again).st_mtime_ns, stamp)
            self.assertEqual(pr.project_png_file(world, source, "equirectangular"), source)


class CatalogueAndRouteTests(unittest.TestCase):
    def _world(self, root):
        np.savez_compressed(os.path.join(root, "world_data.npz"),
                            elevation=np.zeros((4, 8), dtype=np.float32),
                            land=np.ones((4, 8), dtype=bool),
                            precip_annual=np.full((4, 8), 725.0, dtype=np.float32))
        for name in ("01_relief.png", "02_biomes.png", "04_tectonics.png"):
            with open(os.path.join(root, name), "wb") as handle:
                handle.write(_png_bytes(64, 32))
        os.makedirs(os.path.join(root, "styles"), exist_ok=True)
        with open(os.path.join(root, "styles", "style_modern.png"), "wb") as handle:
            handle.write(_png_bytes(64, 32))

    def test_the_catalogue_serves_plain_plates_in_the_presentation_and_says_so(self):
        from world.map_catalog import build_map_catalog
        with tempfile.TemporaryDirectory() as world:
            self._world(world)
            # A world with no saved choice is shown in Equal Earth from the start.
            fresh = build_map_catalog("world_p", world)
            self.assertEqual(fresh["presentation"]["projection"], "equal-earth")
            pr.save_presentation(world, {"projection": "equirectangular"})
            plain = build_map_catalog("world_p", world)
            self.assertEqual(plain["presentation"]["projection"], "equirectangular")
            views = {view["id"]: view for view in plain["views"]}
            self.assertNotIn("projection=", views["relief"]["url"])
            pr.save_presentation(world, {"projection": "equal-earth"})
            shown = build_map_catalog("world_p", world)
            self.assertEqual(shown["presentation"]["projection"], "equal-earth")
            self.assertEqual(shown["presentation"]["projection_detail"]["short"], "Equal Earth")
            views = {view["id"]: view for view in shown["views"]}
            self.assertIn("projection=equal-earth", views["relief"]["url"])
            self.assertIn("projection=equal-earth", views["relief"]["original_url"])
            self.assertEqual(views["relief"]["projection"]["id"], "equal-earth")
            self.assertIn("projection=equal-earth", views["style_modern"]["url"])
            self.assertIn("projection=equal-earth", views["precipitation"]["url"])
            # A framed analytical figure and the globes keep their own geometry.
            self.assertNotIn("projection=", views["tectonics"]["url"] or "")
            self.assertEqual(views["tectonics"]["projection"]["id"], "equirectangular")
            self.assertEqual(views["globes"]["projection"]["id"], "orthographic")
            self.assertNotIn("_framed", views["relief"])

    def test_the_file_route_warps_on_request_and_the_presentation_routes_round_trip(self):
        from studio_routes.parsers import BinaryResponse, FileResponse
        from studio_routes.world_mutations import patch_presentation
        from studio_routes.world_read import (_projected, get_presentation,
                                              get_world_file)
        with tempfile.TemporaryDirectory() as root:
            world = os.path.realpath(root)
            self._world(world)
            plain = get_world_file("w", world, {}, {"path": "02_biomes.png"})
            self.assertIsInstance(plain, FileResponse)
            self.assertEqual(plain.path, os.path.join(world, "02_biomes.png"))
            shown = get_world_file("w", world, {"projection": ["robinson"]}, {"path": "02_biomes.png"})
            with Image.open(shown.path) as image:
                self.assertAlmostEqual(image.width / image.height, pr.sheet_aspect("robinson"), delta=0.05)
            # An in-memory render is warped on the way out; other content passes.
            warped = _projected(BinaryResponse(_png_bytes(), "image/png"), world, {"projection": ["equal-earth"]})
            self.assertIsInstance(warped, BinaryResponse)
            with Image.open(io.BytesIO(warped.body)) as image:
                self.assertEqual(image.mode, "RGBA")
            same = _projected(BinaryResponse(b"{}", "application/json"), world, {"projection": ["equal-earth"]})
            self.assertEqual(same.body, b"{}")
            self.assertEqual(get_presentation("w", world, {}, {}).body["projection"], "equal-earth")
            changed = patch_presentation("w", world, {"projection": "mollweide"}, {})
            self.assertEqual(changed.body["projection"], "mollweide")
            self.assertEqual(get_presentation("w", world, {}, {}).body["projection"], "mollweide")
            refused = patch_presentation("w", world, {"projection": "mercator"}, {})
            self.assertEqual(refused.status, 400)

    def test_the_creation_option_reaches_the_world_and_the_recipe(self):
        from studio_routes.jobs import _atlas_options
        from world.world_recipe import _normalise_atlas_options
        options, error = _atlas_options({"atlas_options": {"projection": "robinson"}})
        self.assertIsNone(error)
        self.assertEqual(options["projection"], "robinson")
        default, _error = _atlas_options({"atlas_options": {}})
        self.assertEqual(default["projection"], "equal-earth")
        _options, error = _atlas_options({"atlas_options": {"projection": "mercator"}})
        self.assertEqual(error.status, 400)
        self.assertEqual(_normalise_atlas_options({"projection": "equal-earth"})["projection"], "equal-earth")
        self.assertEqual(_normalise_atlas_options({})["projection"], "equal-earth")
        runner = open(os.path.join(ROOT, "world", "job_runners.py"), encoding="utf-8").read()
        self.assertIn("save_presentation(out_dir, {\"projection\": atlas_options.get(\"projection\")})", runner)


class ImportExtentTests(unittest.TestCase):
    def test_a_region_is_placed_at_the_latitude_the_author_chose(self):
        from world.import_workshop import _place_on_world_canvas
        land = np.zeros((60, 120), dtype=bool)
        land[10:50, 20:100] = True
        placed, coverage, report = _place_on_world_canvas(land, 0.3, categorical=True)
        self.assertEqual(report["centre_latitude"], 0.0)
        rows = np.nonzero(coverage.any(axis=1))[0]
        self.assertAlmostEqual((rows[0] + rows[-1]) / 2.0, placed.shape[0] / 2.0, delta=1.5)
        north, coverage_n, report_n = _place_on_world_canvas(land, 0.3, categorical=True, centre_latitude=45.0)
        self.assertEqual(report_n["centre_latitude"], 45.0)
        rows_n = np.nonzero(coverage_n.any(axis=1))[0]
        self.assertLess(rows_n[-1], rows[-1])
        self.assertGreaterEqual(rows_n[0], 0, "a northern placement never crosses the pole")
        self.assertGreater(report_n["placed_latitudes"][0], 0.0)
        self.assertEqual(int(north.sum()), int(placed.sum()))

    def test_a_continent_alone_in_the_sea_reads_as_a_region_and_edge_land_as_a_planet(self):
        from world.import_workshop import suggest_world_extent
        island = np.zeros((100, 200), dtype=bool)
        island[20:80, 40:160] = True
        region = suggest_world_extent(island)
        self.assertEqual(region["suggested"], "region")
        self.assertIn("water all round it", region["reason"])
        planet = np.zeros((100, 200), dtype=bool)
        planet[:, :90] = True
        planet[60:, :] = True
        self.assertEqual(suggest_world_extent(planet)["suggested"], "planet")
        self.assertEqual(suggest_world_extent(np.zeros((10, 20), dtype=bool))["suggested"], "planet")

    def test_the_workshop_and_the_upload_carry_the_latitude(self):
        from world.import_workshop import inspect, prepare_generation
        image = Image.new("RGB", (200, 100), (52, 104, 176))
        from PIL import ImageDraw
        ImageDraw.Draw(image).ellipse([50, 25, 150, 75], fill=(150, 186, 88))
        out = io.BytesIO()
        image.save(out, format="PNG")
        data = out.getvalue()
        seen = inspect(data, "isle.png", kind="colour-map")
        self.assertEqual(seen["world_extent"]["suggested"], "region")
        prepared = prepare_generation(data, "isle.png", kind="colour-map",
                                      complete_world=True, coverage_fraction=0.5,
                                      centre_latitude=-30.0)
        completion = prepared["report"]["world_completion"]
        self.assertTrue(completion["enabled"])
        self.assertEqual(completion["centre_latitude"], -30.0)
        self.assertLess(completion["placed_latitudes"][1], 20.0)
        jobs = open(os.path.join(ROOT, "studio_routes", "jobs.py"), encoding="utf-8").read()
        self.assertIn('centre_latitude=float(interpretation.get("centre_latitude", 0.0) or 0.0)', jobs)


if __name__ == "__main__":
    unittest.main()


class CaptionStripTests(unittest.TestCase):
    def test_a_surface_can_ask_for_the_sheet_without_its_title_band(self):
        from studio_routes.parsers import FileResponse
        from studio_routes.world_read import _projected
        with tempfile.TemporaryDirectory() as root:
            world = os.path.realpath(root)
            source = os.path.join(world, "01_relief.png")
            with open(source, "wb") as handle:
                handle.write(_png_bytes(caption="Physical relief"))
            kept = _projected(FileResponse(source), world, {})
            self.assertEqual(kept.path, source)
            bare = _projected(FileResponse(source), world, {"caption": ["0"]})
            self.assertNotEqual(bare.path, source)
            with Image.open(bare.path) as image:
                self.assertEqual(image.size, (360, 180))
                self.assertEqual(image.getpixel((5, 5))[:3], (10, 20, 200), "no caption band")
            projected = _projected(FileResponse(source), world, {"projection": ["equal-earth"], "caption": ["0"]})
            with Image.open(projected.path) as image:
                self.assertEqual(image.getpixel((5, 5))[3], 0, "sky, not a redrawn caption")
        self.assertEqual(pr.project_png_bytes(_png_bytes(), "equirectangular", keep_caption=False) != b"", True)

    def test_the_journey_campaign_and_chronicle_sheets_follow_the_projection(self):
        travel = open(os.path.join(ROOT, "web", "travel.js"), encoding="utf-8").read()
        self.assertIn("el.image.src = `/api/worlds/${world}/file/${chosen}.png${query}`", travel)
        self.assertIn("&caption=0", travel)
        self.assertIn("AtlasMapProjection?.setActive?.(projection)", travel)
        for name in ("campaign.js", "chronicle.js"):
            source = open(os.path.join(ROOT, "web", name), encoding="utf-8").read()
            self.assertIn("presentedSheet(mapViewUrl(view), view)", source, name)
            self.assertIn("view?.projection?.id", source, name)


class WorldsOwnProjectionTests(unittest.TestCase):
    def test_a_thumbnail_can_ask_for_the_worlds_own_presentation(self):
        from studio_routes.parsers import FileResponse
        from studio_routes.world_read import _projected, _requested_projection
        with tempfile.TemporaryDirectory() as root:
            world = os.path.realpath(root)
            source = os.path.join(world, "01_relief.png")
            with open(source, "wb") as handle:
                handle.write(_png_bytes(caption="Physical relief"))
            self.assertEqual(_requested_projection({"projection": ["world"]}, world), "equal-earth")
            pr.save_presentation(world, {"projection": "robinson"})
            self.assertEqual(_requested_projection({"projection": ["world"]}, world), "robinson")
            self.assertEqual(_requested_projection({"projection": ["world"]}), "equirectangular",
                             "without a world there is no presentation to read")
            shown = _projected(FileResponse(source), world, {"projection": ["world"], "caption": ["0"]})
            with Image.open(shown.path) as image:
                self.assertAlmostEqual(image.width / image.height, pr.sheet_aspect("robinson"), delta=0.05)
                self.assertEqual(image.getpixel((5, 5))[3], 0)
        library = open(os.path.join(ROOT, "web", "library.js"), encoding="utf-8").read()
        self.assertEqual(library.count("?projection=world&caption=0"), 2)


class BandDetectionTests(unittest.TestCase):
    def test_a_band_is_found_on_a_sheet_that_carries_no_record_of_it(self):
        from PIL import ImageDraw
        sheet = Image.new("RGB", (400, 200), (90, 140, 200))
        ImageDraw.Draw(sheet).rectangle([0, 0, 400, 40], fill=(38, 60, 86))   # the bar over the map
        plain = Image.new("RGB", (400, 200), (90, 140, 200))
        self.assertEqual(pr._caption_band_height(sheet), 41, "the bar covers rows 0..40 inclusive")
        self.assertEqual(pr._caption_band_height(plain), 0)
        stripped = pr.strip_caption(sheet)
        self.assertEqual(stripped.getpixel((5, 5)), (90, 140, 200))
        self.assertEqual(pr.strip_caption(plain).getpixel((5, 5)), (90, 140, 200))
