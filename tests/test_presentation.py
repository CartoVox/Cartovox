"""A world's presentation: the projection its sheets are shown in.

The simulation stays equirectangular. The presentation is a lens: sheets are
warped on the way out, the viewer projects its overlays the same way, and the
two halves are held to one another here.
"""
from __future__ import annotations

import io
import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest

import numpy as np
from PIL import Image, PngImagePlugin

from world import presentation as pr
from world.projection import SHEET_MERCATOR_MAX_LAT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")


def test_caption_uses_a_full_size_bundled_face_without_the_system_font(monkeypatch):
    from PIL import ImageFont

    load = ImageFont.truetype

    def without_system_font(path, *args, **kwargs):
        if str(path).startswith("/System/Library/Fonts/"):
            raise OSError("unavailable")
        return load(path, *args, **kwargs)

    monkeypatch.setattr(ImageFont, "truetype", without_system_font)
    font = pr.sheet_caption_font()
    assert font.size == 26
    assert "Newsreader" in font.getname()[0]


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
        self.assertEqual(pr.normalise_projection("mercator"), "mercator",
                         "Mercator is offered as a view, not only as an export")
        self.assertEqual([row["id"] for row in pr.projection_options()],
                         list(pr.PROJECTION_IDS))

    def test_the_presentation_is_saved_beside_the_world_and_read_back(self):
        with tempfile.TemporaryDirectory() as world:
            self.assertEqual(pr.load_presentation(world), {"projection": "equal-earth", "map_style": "natural",
                                                           "shallows": "glow", "rivers": True})
            saved = pr.save_presentation(world, {"projection": "robinson"})
            self.assertEqual(saved["projection"], "robinson")
            with open(os.path.join(world, pr.PRESENTATION_FILE), encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["projection"], "robinson")
            self.assertEqual(pr.load_presentation(world)["projection"], "robinson")
            self.assertEqual(pr.save_presentation(world, {"projection": "nonsense"})["projection"],
                             "equal-earth")
            self.assertEqual(pr.save_presentation(world, {"shallows": "flat"})["shallows"], "flat")
            self.assertEqual(pr.load_presentation(world)["shallows"], "flat")
            self.assertEqual(pr.load_presentation(world)["projection"], "equal-earth")
            self.assertEqual(pr.save_presentation(world, {"shallows": "nonsense"})["shallows"], "glow")

    def test_the_rivers_are_drawn_until_the_author_hides_them(self):
        """A tester: "Can we get a button to toggle rivers on and off please?"
        The choice is the world's, beside its shallows, and a world saved
        before it existed draws its rivers as it always did."""
        with tempfile.TemporaryDirectory() as world:
            self.assertIs(pr.load_presentation(world)["rivers"], True)
            self.assertEqual(pr.look(world), ("natural", "glow", True))
            self.assertIs(pr.save_presentation(world, {"rivers": False})["rivers"], False)
            with open(os.path.join(world, pr.PRESENTATION_FILE), encoding="utf-8") as handle:
                self.assertIs(json.load(handle)["rivers"], False)
            self.assertEqual(pr.look(world), ("natural", "glow", False))
            # Another choice leaves the rivers as they were.
            self.assertIs(pr.save_presentation(world, {"projection": "robinson"})["rivers"], False)
            self.assertIs(pr.save_presentation(world, {"rivers": True})["rivers"], True)
        for value, shown in ((None, True), (True, True), (False, False), ("off", False),
                             ("hidden", False), ("on", True), (0, False), (1, True)):
            self.assertIs(pr.normalise_rivers(value), shown, value)

    def test_the_look_token_says_when_the_rivers_are_hidden(self):
        """Rivers shown keep the address a look always had, so every picture
        already kept under it is still found; hidden adds one word."""
        self.assertEqual(pr.look_token("natural", "glow"), "3-natural-glow")
        self.assertEqual(pr.look_token("natural", "glow", True), "3-natural-glow")
        self.assertEqual(pr.look_token("natural", "glow", False), "3-natural-glow-norivers")
        self.assertEqual(pr.parse_look_token("3-natural-glow"), ("natural", "glow", True))
        self.assertEqual(pr.parse_look_token("3-natural-glow-norivers"), ("natural", "glow", False))
        for stale in ("3-natural-glow-rivers", "3-natural-glow-norivers-x", "2-natural-glow-norivers"):
            self.assertIsNone(pr.parse_look_token(stale), stale)


class MathsTests(unittest.TestCase):
    POINTS = ([-180, -90, 0, 45, 179.9, 0, 0, 120], [0, 30, 0, -60, 10, 89.9, -89.9, -45])
    #: Mercator has no room for the polar caps, so its round trip is checked
    #: on the latitudes it can actually draw. The clamp is its own contract.
    MERCATOR_POINTS = ([-180, -90, 0, 45, 179.9, 0, 0, 120], [0, 30, 0, -60, 10, 75, -75, -45])

    def _points(self, projection):
        return self.MERCATOR_POINTS if projection == "mercator" else self.POINTS

    def _visible(self, projection, lon):
        # The orthographic disc is the hemisphere around the prime meridian.
        return np.abs(lon) <= 90 if projection == "orthographic" else np.ones(lon.shape, dtype=bool)

    def test_forward_and_inverse_are_one_another_in_every_projection(self):
        for projection in pr.PROJECTION_IDS:
            lon, lat = (np.asarray(v, dtype=float) for v in self._points(projection))
            visible = self._visible(projection, lon)
            fx, fy = pr.forward_fraction(projection, lon, lat)
            for axis in (fx, fy):
                self.assertTrue(np.all((axis[visible] >= 0) & (axis[visible] <= 1)), projection)
                self.assertTrue(np.isnan(axis[~visible]).all(), projection)
            back_lon, back_lat, valid = pr.inverse_fraction(projection, fx, fy)
            np.testing.assert_array_equal(valid, visible, err_msg=projection)
            self.assertTrue(np.isfinite([back_lon, back_lat]).all(), projection)
            wrapped = ((back_lon[visible] - lon[visible] + 180.0) % 360.0) - 180.0
            self.assertLess(float(np.abs(wrapped).max()), 1e-6, projection)
            self.assertLess(float(np.abs(back_lat[visible] - lat[visible]).max()), 1e-6, projection)
            if projection in pr.POLYHEDRAL_IDS:
                continue  # unfolded faces, not centred on (0, 0)
            centre = pr.forward_fraction(projection, 0.0, 0.0)
            self.assertAlmostEqual(float(centre[0]), 0.5)
            self.assertAlmostEqual(float(centre[1]), 0.5)

    def test_mercator_is_a_landscape_sheet_and_stops_at_its_cap_rather_than_the_pole(self):
        """What a Mercator view can and cannot say, held where it is used.

        The sheet is 3:2 landscape (the user: Web Mercator's square "made
        the poles too large and unnatural"), every point of it is world --
        there is no sky around a Mercator sheet, only the caps it never
        drew -- and latitude past the limit is clamped to the sheet's edge
        instead of vanishing.
        """
        self.assertAlmostEqual(pr.sheet_aspect("mercator"), 1.5, places=6)
        cap = float(SHEET_MERCATOR_MAX_LAT)
        self.assertAlmostEqual(cap, 75.96, places=2)
        _fx, fy_cap = pr.forward_fraction("mercator", 0.0, cap)
        _fx, fy_pole = pr.forward_fraction("mercator", 0.0, 90.0)
        self.assertAlmostEqual(float(fy_cap), 0.0, places=9)
        self.assertAlmostEqual(float(fy_pole), 0.0, places=9)
        _lon, lat_back, valid = pr.inverse_fraction("mercator", 0.5, 0.0)
        self.assertTrue(bool(valid))
        self.assertAlmostEqual(float(lat_back), cap, places=6)
        # Both corners are world, unlike every framed projection beside it.
        _lon, _lat, corners = pr.inverse_fraction("mercator", [0.0, 1.0], [0.0, 1.0])
        self.assertTrue(corners.all())

    def test_the_sky_outside_the_world_is_known(self):
        for projection in ("equal-earth", "robinson", "mollweide", "gott", "orthographic"):
            _lon, _lat, valid = pr.inverse_fraction(projection, [0.0, 0.5], [0.0, 0.5])
            self.assertFalse(valid[0], projection)
            self.assertTrue(valid[1], projection)

    def test_the_double_disk_is_laid_out_as_two_touching_hemispheres(self):
        # Poles at the disk centres, the northern disk on the left.
        fx, fy = pr.forward_fraction("gott", 0.0, 90.0)
        self.assertAlmostEqual(float(fx), 0.25)
        self.assertAlmostEqual(float(fy), 0.5)
        fx, fy = pr.forward_fraction("gott", 0.0, -90.0)
        self.assertAlmostEqual(float(fx), 0.75)
        self.assertAlmostEqual(float(fy), 0.5)
        # The equator is the rim, and the southern face is mirrored so every
        # equatorial point sits at the same rim position on both disks when
        # the sheet is folded along the line where they touch.
        for lon in (-150.0, -45.0, 30.0, 90.0, 170.0):
            nx, ny = pr.forward_fraction("gott", lon, 0.0)
            sx, sy = pr.forward_fraction("gott", lon, -1e-9)
            self.assertAlmostEqual(float(nx) + float(sx), 1.0, places=9)
            self.assertAlmostEqual(float(ny), float(sy), places=9)
            self.assertAlmostEqual(math.hypot(float(nx) * 2.0 - 0.5, float(ny) - 0.5) * 2.0, 1.0, places=9)
        # The sky in the pinch above the touching point and in the corners.
        _lon, _lat, valid = pr.inverse_fraction("gott", [0.5, 0.0, 0.25, 0.75], [0.1, 0.0, 0.5, 0.5])
        self.assertEqual(valid.tolist(), [False, False, True, True])

    @unittest.skipUnless(NODE, "node is required to exercise the browser module")
    def test_the_browser_carries_the_same_formulas(self):
        points = {projection: list(zip(*self._points(projection)))
                  for projection in pr.PROJECTION_IDS}
        script = (
            "const p=require(%s); const pts=%s; const out={};"
            "for (const id of p.IDS) out[id]=pts[id].map(([lon,lat])=>{const f=p.toFraction(id,lon,lat);"
            "const b=p.fromFraction(id,f.x,f.y); return [f.x,f.y,b?b.lon:null,b?b.lat:null];});"
            "process.stdout.write(JSON.stringify(out));"
        ) % (json.dumps(os.path.join(ROOT, "web", "map-projection.js")), json.dumps(points))
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        browser = json.loads(result.stdout)
        self.assertEqual(sorted(browser), sorted(pr.PROJECTION_IDS),
                         "the browser offers exactly the studio's projections")
        for projection in pr.PROJECTION_IDS:
            lon, lat = (np.asarray(v, dtype=float) for v in self._points(projection))
            visible = self._visible(projection, lon)
            fx, fy = pr.forward_fraction(projection, lon, lat)
            for row, on_sheet in zip(browser[projection], visible, strict=True):
                if not on_sheet:
                    self.assertEqual(row, [None, None, None, None], projection)
            rows = np.asarray(browser[projection], dtype=float)[visible]
            self.assertLess(float(np.abs(rows[:, 0] - fx[visible]).max()), 1e-9, projection)
            self.assertLess(float(np.abs(rows[:, 1] - fy[visible]).max()), 1e-9, projection)
            wrapped = ((rows[:, 2] - lon[visible] + 180.0) % 360.0) - 180.0
            self.assertLess(float(np.abs(wrapped).max()), 1e-6, projection)
            self.assertLess(float(np.abs(rows[:, 3] - lat[visible]).max()), 1e-6, projection)


class WarpTests(unittest.TestCase):
    def test_a_sheet_takes_the_projections_shape_and_its_caption_is_redrawn_not_warped(self):
        data = _png_bytes(caption="Biomes and vegetation")
        for projection in ("equal-earth", "robinson", "mollweide", "gott"):
            warped = pr.project_image(Image.new("RGB", (360, 180), (10, 20, 200)), projection,
                                      caption="Biomes and vegetation")
            self.assertEqual(warped.mode, "RGBA")
            self.assertAlmostEqual(warped.width / warped.height, pr.sheet_aspect(projection), delta=0.02)
            # The sky beyond the world's rim is transparent; the caption sits over it.
            self.assertGreaterEqual(warped.getpixel((0, warped.height // 2))[3], 245)
            self.assertEqual(warped.getpixel((1, warped.height // 2))[3], 255)
            self.assertEqual(warped.getpixel((0, warped.height - 1))[3], 0)
            self.assertEqual(warped.getpixel((5, 5))[3], 110)
        self.assertEqual(pr.project_png_bytes(data, "equirectangular"), data)

    def test_a_mercator_sheet_is_full_with_no_sky_around_it(self):
        """Mercator fills its frame: the world is cropped, not framed.

        Every other presentation leaves transparent sky beyond the world's
        rim. Mercator's rim is the sheet's own edge, so the corners are map.
        The sheet is still handed on as RGBA like the rest of them.
        """
        warped = pr.project_image(Image.new("RGB", (360, 180), (10, 20, 200)), "mercator",
                                  caption="Biomes and vegetation")
        self.assertEqual(warped.mode, "RGBA")
        self.assertAlmostEqual(warped.width / warped.height, 1.5, delta=0.02)
        # Below the caption band every edge and corner is map, where the
        # framed projections would have transparent sky.
        for spot in ((0, warped.height - 1), (warped.width - 1, warped.height - 1),
                     (0, warped.height // 2), (warped.width - 1, warped.height // 2)):
            self.assertEqual(warped.getpixel(spot)[3], 255, spot)
        # The caption band is still drawn over the sheet, not warped into it.
        self.assertEqual(warped.getpixel((5, 5))[3], 110)
        # A sheet wanted on an opaque background must not fail for want of
        # an alpha channel to paste through.
        opaque = pr.project_image(Image.new("RGB", (360, 180), (10, 20, 200)), "mercator",
                                  background=(238, 228, 202))
        self.assertEqual(opaque.mode, "RGB")

    def test_a_latitude_band_keeps_its_own_size(self):
        band = Image.new("RGB", (400, 120), (30, 120, 40))
        for projection in ("equal-earth", "robinson"):
            out = pr.project_band(band, projection, -40.0, 50.0, background=(238, 228, 202))
            self.assertEqual(out.size, band.size)
            self.assertEqual(out.mode, "RGB")
            # The paper shows at the corners where the band curves away.
            self.assertEqual(out.getpixel((0, 0)), (238, 228, 202))
            self.assertEqual(out.getpixel((200, 60)), (30, 120, 40))
        # In Mercator a latitude band is still a run of rows across the whole
        # sheet, so the plate holds map edge to edge rather than paper.
        out = pr.project_band(band, "mercator", -40.0, 50.0, background=(238, 228, 202))
        self.assertEqual(out.size, band.size)
        self.assertEqual(out.mode, "RGB")
        self.assertEqual(out.getpixel((200, 60)), (30, 120, 40))
        self.assertNotEqual(out.getpixel((0, 60)), (238, 228, 202))
        # On the double disk a latitude band is a ring on each face, so the
        # plate shows both disks whole, fitted to its own size: the poles at
        # the centres are paper because the band never reached them, the
        # ring around each is the band, and the corners are paper.
        out = pr.project_band(band, "gott", -40.0, 50.0, background=(238, 228, 202))
        self.assertEqual(out.size, band.size)
        self.assertEqual(out.getpixel((0, 0)), (238, 228, 202))
        self.assertEqual(out.getpixel((140, 60)), (238, 228, 202))
        self.assertEqual(out.getpixel((260, 60)), (238, 228, 202))
        self.assertEqual(out.getpixel((140 + 45, 60)), (30, 120, 40))
        self.assertEqual(out.getpixel((260 - 45, 60)), (30, 120, 40))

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
    def test_scaled_dynamic_route_keeps_the_requested_projection(self):
        from unittest.mock import patch
        from studio_routes.parsers import BinaryResponse
        from studio_routes.world_map_reads import get_scaled_map
        with tempfile.TemporaryDirectory() as world:
            self._world(world)
            with patch('world.dynamic_maps.render_dynamic_map', return_value=_png_bytes(720, 360)):
                shown = get_scaled_map('w', world, {
                    'view': ['precipitation'], 'scale': ['2'],
                    'projection': ['robinson'],
                }, {})
            self.assertIsInstance(shown, BinaryResponse)
            with Image.open(io.BytesIO(shown.body)) as image:
                self.assertAlmostEqual(image.width / image.height,
                                       pr.sheet_aspect('robinson'), delta=0.01)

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
            self.assertIn("projection=equirectangular", views["relief"]["url"])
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
        from studio_routes.world_map_reads import _projected, get_presentation, get_world_file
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
            shown_in_mercator = patch_presentation("w", world, {"projection": "mercator"}, {})
            self.assertEqual(shown_in_mercator.body["projection"], "mercator")
            self.assertEqual(get_presentation("w", world, {}, {}).body["projection"], "mercator")
            saved = patch_presentation("w", world, {"projection": "orthographic"}, {})
            self.assertEqual(saved.status, 200)
            self.assertEqual(get_presentation("w", world, {}, {}).body["projection"], "orthographic")
            refused = patch_presentation("w", world, {"projection": "invented-projection"}, {})
            self.assertEqual(refused.status, 400)

    def test_the_creation_option_reaches_the_world_and_the_recipe(self):
        from studio_routes.jobs import _atlas_options
        from world.world_recipe import _normalise_atlas_options
        options, error = _atlas_options({"atlas_options": {"projection": "robinson"}})
        self.assertIsNone(error)
        self.assertEqual(options["projection"], "robinson")
        default, _error = _atlas_options({"atlas_options": {}})
        self.assertEqual(default["projection"], "equal-earth")
        mercator, error = _atlas_options({"atlas_options": {"projection": "mercator"}})
        self.assertIsNone(error)
        self.assertEqual(mercator["projection"], "mercator")
        options, error = _atlas_options({"atlas_options": {"projection": "orthographic"}})
        self.assertIsNone(error)
        self.assertEqual(options["projection"], "orthographic")
        self.assertEqual(_normalise_atlas_options(options)["projection"], "orthographic")
        _options, error = _atlas_options({"atlas_options": {"projection": "invented-projection"}})
        self.assertEqual(error.status, 400)
        self.assertEqual(_normalise_atlas_options({"projection": "equal-earth"})["projection"], "equal-earth")
        self.assertEqual(_normalise_atlas_options({})["projection"], "equal-earth")
        runner = open(os.path.join(ROOT, "world", "job_runners.py"), encoding="utf-8").read()
        self.assertIn("presentation = {\"projection\": atlas_options.get(\"projection\")}", runner)
        self.assertIn("save_presentation(out_dir, presentation)", runner)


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
        from studio_routes.world_map_reads import _projected
        with tempfile.TemporaryDirectory() as root:
            world = os.path.realpath(root)
            source = os.path.join(world, "01_relief.png")
            with open(source, "wb") as handle:
                handle.write(_png_bytes(caption="Physical relief"))
            os.makedirs(os.path.join(world, "projection_sources"))
            with open(os.path.join(world, "projection_sources", "01_relief.png"), "wb") as handle:
                handle.write(_png_bytes())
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
        # Travel reads the sheet itself while shown (08c4dacaf), not via <img src>.
        self.assertIn("requestSheet(`/api/worlds/${world}/file/${travelMapFile}.png${query}`)", travel)
        self.assertIn("&caption=0", travel)
        self.assertIn("projection=${encodeURIComponent(travelProjection)}", travel)
        self.assertIn("lens.toFraction(travelProjection, lon, lat)", travel)
        # Chronicle builds the sheet URL inside presentedSheet (85f4d555f), so its
        # click targets and the sheet share one projector.
        for name, call in (("campaign.js", "presentedSheet(mapViewUrl(view), view)"),
                           ("chronicle.js", "presentedSheet(view)")):
            source = open(os.path.join(ROOT, "web", name), encoding="utf-8").read()
            self.assertIn(call, source, name)
            self.assertIn("view?.projection?.id", source, name)
        self.assertIn("const url = view ? mapViewUrl(view) : '';",
                      open(os.path.join(ROOT, "web", "chronicle.js"), encoding="utf-8").read())


class WorldsOwnProjectionTests(unittest.TestCase):
    def test_a_thumbnail_can_ask_for_the_worlds_own_presentation(self):
        from studio_routes.parsers import FileResponse
        from studio_routes.world_map_reads import _projected, _requested_projection
        with tempfile.TemporaryDirectory() as root:
            world = os.path.realpath(root)
            source = os.path.join(world, "01_relief.png")
            with open(source, "wb") as handle:
                handle.write(_png_bytes(caption="Physical relief"))
            os.makedirs(os.path.join(world, "projection_sources"))
            with open(os.path.join(world, "projection_sources", "01_relief.png"), "wb") as handle:
                handle.write(_png_bytes())
            self.assertEqual(_requested_projection({"projection": ["world"]}, world), "equal-earth")
            pr.save_presentation(world, {"projection": "robinson"})
            self.assertEqual(_requested_projection({"projection": ["world"]}, world), "robinson")
            self.assertEqual(_requested_projection({"projection": ["world"]}), "equirectangular",
                             "without a world there is no presentation to read")
            shown = _projected(FileResponse(source), world, {"projection": ["world"], "caption": ["0"]})
            with Image.open(shown.path) as image:
                self.assertAlmostEqual(image.width / image.height, pr.sheet_aspect("robinson"), delta=0.05)
                self.assertEqual(image.getpixel((5, 5))[3], 0)
        # The Library card is the one picture that must not follow the lens:
        # it shows the stretched biomes sheet whatever the world's projection.
        for name in ("library.js", "atlas-command.js"):
            source = open(os.path.join(ROOT, "web", name), encoding="utf-8").read()
            self.assertNotIn("01_relief.png?projection=world", source, name)
            self.assertIn("/file/02_biomes.png?caption=0", source, name)


class PixelRegistrationTests(unittest.TestCase):
    def test_orthographic_file_and_in_memory_routes_draw_only_the_visible_disc(self):
        from studio_routes.parsers import BinaryResponse, FileResponse
        from studio_routes.world_map_reads import _projected, get_world_file

        # Turn across the date line. A wide band safely on the far side
        # would reach the middle of the disc if back longitudes were folded
        # onto the front. Leave room on either side of the actual limb for
        # the bilinear sampling footprint.
        centre, width = 150, 240
        lon = (np.arange(width) + 0.5) * 360 / width - 180
        source = np.empty((width // 2, width, 3), dtype=np.uint8)
        near_colour, far_colour = (20, 50, 100), (240, 0, 220)
        source[:] = near_colour
        source[:, np.abs(pr.wrap_longitude(lon - centre)) > 100] = far_colour
        png = io.BytesIO()
        Image.fromarray(source).save(png, format="PNG")
        data = png.getvalue()

        with tempfile.TemporaryDirectory() as world:
            world = os.path.realpath(world)
            with open(os.path.join(world, "02_biomes.png"), "wb") as handle:
                handle.write(data)
            pr.save_presentation(world, {"projection": "orthographic", "central_meridian": centre})
            query = {"projection": ["world"], "caption": ["0"]}
            file_response = get_world_file("fixture", world, query, {"path": "02_biomes.png"})
            self.assertIsInstance(file_response, FileResponse)
            memory_response = _projected(BinaryResponse(data, "image/png"), world, query)
            self.assertIsInstance(memory_response, BinaryResponse)
            with Image.open(file_response.path) as image:
                self.assertEqual(image.mode, "RGBA")
                self.assertEqual(image.size, (width, width))
                pixels = np.asarray(image)
            with Image.open(io.BytesIO(memory_response.body)) as image:
                np.testing.assert_array_equal(np.asarray(image), pixels)

        axis = (np.arange(width) + 0.5) * 2 / width - 1
        disc = (axis[:, None] ** 2 + axis ** 2) <= 1
        np.testing.assert_array_equal(pixels[..., 3], np.where(disc, 255, 0))
        self.assertTrue(np.all(pixels[disc, :3] == near_colour))
        self.assertTrue(np.all(pixels[~disc] == 0))

    def test_a_polar_colour_edge_is_geography_and_is_never_trimmed(self):
        from PIL import ImageDraw
        sheet = Image.new("RGB", (720, 360), (90, 140, 200))
        ImageDraw.Draw(sheet).rectangle([0, 0, 719, 40], fill=(38, 60, 86))
        ImageDraw.Draw(sheet).line([(0, 180), (719, 180)], fill=(255, 0, 0), width=3)
        warped = np.asarray(pr.project_image(sheet, "equal-earth"))
        red_rows = np.flatnonzero((warped[:, 360, 0] > 200) & (warped[:, 360, 1] < 60))
        self.assertAlmostEqual(float(red_rows.mean()), warped.shape[0] / 2, delta=2)

    def test_captioned_png_without_clean_pixels_is_rejected_instead_of_guessed(self):
        with self.assertRaisesRegex(ValueError, "clean projection source"):
            pr.project_png_bytes(_png_bytes(caption="Polar title"), "equal-earth")

    def test_real_file_route_keeps_fiducials_and_invalidates_when_clean_pixels_change(self):
        from PIL import ImageDraw
        from world.render import _caption, _save_captioned
        from studio_routes.world_map_reads import get_world_file
        from studio_routes.parsers import FileResponse
        with tempfile.TemporaryDirectory() as world:
            world = os.path.realpath(world)
            clean = Image.new("RGB", (720, 360), (20, 50, 100))
            draw = ImageDraw.Draw(clean)
            for lat in (-60, 0, 60):
                y = int((90 - lat) * 2)
                draw.line([(0, y), (719, y)], fill=(255, 0, 0), width=3)
            # At 90° the orthographic meridian is the limb, where a thin
            # line can be smaller than a pixel. Use a visible interior
            # meridian to test spatial registration in every projection.
            draw.line([(480, 0), (480, 359)], fill=(0, 255, 0), width=3)
            captioned = clean.copy()
            _caption(captioned, "Northern pixels still exist")
            source = os.path.join(world, "01_relief.png")
            _save_captioned(captioned, source, "Northern pixels still exist", clean=clean)
            for projection in pr.PROJECTION_IDS:
                for caption in ("0", "1"):
                    response = get_world_file("fixture", world,
                        {"projection": [projection], "caption": [caption]}, {"path": "01_relief.png"})
                    self.assertIsInstance(response, FileResponse)
                    pixels = np.asarray(Image.open(response.path))
                    h, w = pixels.shape[:2]
                    for lat in (-60, 0, 60):
                        fx, fy = pr.forward_fraction(projection, 0, lat)
                        y, x = round(float(fy) * h), round(float(fx) * w)
                        patch = pixels[max(0,y-2):y+3, x-2:x+3]
                        self.assertTrue(((patch[...,0] > 200) & (patch[...,1] < 60)).any(), (projection,lat))
                    fx, fy = pr.forward_fraction(projection, 60, -30)
                    y, x = round(float(fy) * h), round(float(fx) * w)
                    patch = pixels[y-2:y+3, x-2:x+3]
                    self.assertTrue(((patch[...,1] > 200) & (patch[...,0] < 60)).any(), projection)
            target = pr.project_png_file(world, source, "equal-earth", keep_caption=False)
            old = Image.open(target).getpixel((360, 100))
            clean_path = os.path.join(world, "projection_sources", "01_relief.png")
            Image.new("RGB", (720,360), (150,10,30)).save(clean_path)
            target = pr.project_png_file(world, source, "equal-earth", keep_caption=False)
            self.assertNotEqual(Image.open(target).getpixel((360,100)), old)
