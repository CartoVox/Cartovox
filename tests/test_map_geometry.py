"""T1 — lore markers, cell coordinates and sculpt strokes share one rectangle.

The dashboard used to answer "where is the world on screen" in three different
places and three different ways. On a bare 2:1 plate they happened to agree; on
an analytical sheet, where the world is drawn into an axes box inset in a page
carrying a title, tick labels and a colour bar, none of them did — markers were
placed on the title band and a click reported a longitude tens of degrees from
the one under the cursor.

Three layers are covered here:

* ``world.map_frame`` measures the axes box out of a saved raster.
* ``world.map_catalog`` reports it per view, and never for a bare plate or a
  dynamically painted one.
* ``web/map-geometry.js`` turns it into a rectangle, run under ``node`` at both
  a wide and a compact window shape.
"""

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from world.map_catalog import build_map_catalog
from world.map_frame import CACHE_FILE, measure_plate_frame, plate_frame


REPO = Path(__file__).resolve().parents[1]

# The real geometry of a CartoVox analytical sheet, read off the tick marks
# matplotlib drew in `06_temperature_annual.png`: a 1760x946 page whose plate
# runs from x 53 to x 1622 and y 47 to y 906, with a colour bar to its right.
SHEET_SIZE = (1760, 946)
SHEET_BOX = (53, 47, 1622, 906)


def _analytical_sheet(path, size=SHEET_SIZE, box=SHEET_BOX, colour_bar=True):
    """A white page with a titled, spined, colour-barred plate on it."""
    width, height = size
    x0, y0, x1, y1 = box
    page = np.full((height, width), 255, np.uint8)
    # Mid-grey data fill inside the plate, then black spines on its boundary.
    page[y0:y1 + 1, x0:x1 + 1] = 170
    page[y0, x0:x1 + 1] = 0
    page[y1, x0:x1 + 1] = 0
    page[y0:y1 + 1, x0] = 0
    page[y0:y1 + 1, x1] = 0
    # A title above and tick labels below, neither of them plate-wide.
    page[18:32, width // 2 - 120:width // 2 + 120] = 40
    page[y1 + 8:y1 + 20, x0:x0 + 60] = 40
    if colour_bar:
        # Shares the plate's vertical extent, which is why the measurement
        # cannot simply take the widest dark span on the top spine row.
        bar0, bar1 = x1 + 40, x1 + 78
        page[y0:y1 + 1, bar0:bar1] = 120
        page[y0, bar0:bar1] = 0
        page[y1, bar0:bar1] = 0
        page[y0:y1 + 1, bar0] = 0
        page[y0:y1 + 1, bar1] = 0
    Image.fromarray(page, mode="L").convert("RGB").save(path)


def _bare_plate(path, size=(1440, 720)):
    """An edge-to-edge equirectangular plate, with dark ground in it."""
    width, height = size
    rng = np.random.default_rng(4)
    pixels = rng.integers(0, 90, size=(height, width, 3), dtype=np.uint8)
    Image.fromarray(pixels, mode="RGB").save(path)


class PlateFrameMeasurementTests(unittest.TestCase):
    def test_measures_the_axes_box_of_an_analytical_sheet(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sheet.png")
            _analytical_sheet(path)
            frame = measure_plate_frame(path)
            self.assertIsNotNone(frame)
            width, height = SHEET_SIZE
            x0, y0, x1, y1 = SHEET_BOX
            self.assertAlmostEqual(frame["x0"] * width, x0, delta=1)
            self.assertAlmostEqual(frame["y0"] * height, y0, delta=1)
            self.assertAlmostEqual(frame["x1"] * width, x1, delta=1)
            self.assertAlmostEqual(frame["y1"] * height, y1, delta=1)

    def test_a_haloed_label_on_the_bottom_spine_does_not_hide_the_plate(self):
        # A landmark drawn at the south pole wears a white halo that cuts the
        # bottom spine for a couple of dozen pixels; `20_landmarks_routes.png`
        # of a real world measured as "no frame" because of one.
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sheet.png")
            _analytical_sheet(path)
            page = np.asarray(Image.open(path).convert("L")).copy()
            x0, y0, x1, y1 = SHEET_BOX
            cut = (x0 + x1) // 2
            page[y1 - 3:y1 + 4, cut:cut + 24] = 255
            Image.fromarray(page, mode="L").save(path)
            frame = measure_plate_frame(path)
            self.assertIsNotNone(frame)
            width, height = SHEET_SIZE
            self.assertAlmostEqual(frame["y1"] * height, y1, delta=1)
            self.assertAlmostEqual(frame["x1"] * width, x1, delta=1)

    def test_dark_data_against_the_top_spine_is_not_the_bottom_spine(self):
        # A deep-ocean band right under the top spine is a plate-wide dark
        # row of its own; the bottom of the box is the spine that agrees
        # with the top one, not the second dark row from the top.
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sheet.png")
            _analytical_sheet(path)
            page = np.asarray(Image.open(path).convert("L")).copy()
            x0, y0, x1, y1 = SHEET_BOX
            page[y0 + 1:y0 + 40, x0 + 4:x0 + 1100] = 20
            Image.fromarray(page, mode="L").save(path)
            frame = measure_plate_frame(path)
            self.assertIsNotNone(frame)
            width, height = SHEET_SIZE
            self.assertAlmostEqual(frame["y0"] * height, y0, delta=1)
            self.assertAlmostEqual(frame["y1"] * height, y1, delta=1)

    def test_longitude_reads_the_same_as_the_rendered_tick_marks(self):
        """The whole point: degrees have to land where matplotlib put them."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sheet.png")
            _analytical_sheet(path)
            frame = measure_plate_frame(path)
            width, height = SHEET_SIZE
            x0, y0, x1, y1 = SHEET_BOX
            span_x = frame["x1"] * width - frame["x0"] * width
            span_y = frame["y1"] * height - frame["y0"] * height
            for degrees in range(-180, 181, 30):
                measured = frame["x0"] * width + (degrees + 180) / 360 * span_x
                expected = x0 + (degrees + 180) / 360 * (x1 - x0)
                self.assertAlmostEqual(measured, expected, delta=1.0)
            for degrees in range(-90, 91, 30):
                measured = frame["y0"] * height + (90 - degrees) / 180 * span_y
                expected = y0 + (90 - degrees) / 180 * (y1 - y0)
                self.assertAlmostEqual(measured, expected, delta=1.0)

    def test_a_bare_plate_reports_no_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "plate.png")
            _bare_plate(path)
            self.assertIsNone(measure_plate_frame(path))

    def test_an_unreadable_or_tiny_file_reports_no_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            broken = os.path.join(folder, "broken.png")
            Path(broken).write_bytes(b"not a png")
            self.assertIsNone(measure_plate_frame(broken))
            self.assertIsNone(measure_plate_frame(
                os.path.join(folder, "absent.png")))
            tiny = os.path.join(folder, "tiny.png")
            Image.new("RGB", (8, 4), (0, 0, 0)).save(tiny)
            self.assertIsNone(measure_plate_frame(tiny))


class PlateFrameCacheTests(unittest.TestCase):
    def test_the_measurement_is_cached_beside_the_maps(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _analytical_sheet(os.path.join(world_dir, "sheet.png"))
            first = plate_frame(world_dir, "sheet.png")
            self.assertIsNotNone(first)
            cache = json.loads(
                Path(world_dir, CACHE_FILE).read_text(encoding="utf-8"))
            self.assertEqual(cache["frames"]["sheet.png"]["frame"], first)

    def test_a_re_rendered_map_is_measured_again(self):
        with tempfile.TemporaryDirectory() as world_dir:
            path = os.path.join(world_dir, "sheet.png")
            _analytical_sheet(path)
            first = plate_frame(world_dir, "sheet.png")
            # Same name, different plate, and a different size and timestamp.
            _analytical_sheet(path, box=(90, 60, 1600, 880))
            os.utime(path, (0, 0))
            second = plate_frame(world_dir, "sheet.png")
            self.assertNotEqual(first, second)
            self.assertAlmostEqual(second["x0"] * SHEET_SIZE[0], 90, delta=1)

    def test_an_older_no_frame_answer_is_measured_again(self):
        # Delta V1 and V2 installers measured charts under matplotlib 3.11.1
        # and cached "no frame" for every one of them.
        from world.map_frame import CACHE_SCHEMA_VERSION, _memory_cache
        with tempfile.TemporaryDirectory() as world_dir:
            path = os.path.join(world_dir, "sheet.png")
            _analytical_sheet(path)
            info = os.stat(path)
            Path(world_dir, CACHE_FILE).write_text(json.dumps({
                "schema_version": CACHE_SCHEMA_VERSION - 1,
                "frames": {"sheet.png": {"mtime_ns": int(info.st_mtime_ns),
                                         "size": int(info.st_size),
                                         "frame": None}}}), encoding="utf-8")
            _memory_cache.clear()
            self.assertIsNotNone(plate_frame(world_dir, "sheet.png"))

    def test_a_read_only_library_still_measures(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _analytical_sheet(os.path.join(world_dir, "sheet.png"))
            cache_path = Path(world_dir, CACHE_FILE)
            # A directory where the cache file belongs makes every write fail.
            cache_path.mkdir()
            self.assertIsNotNone(plate_frame(world_dir, "sheet.png"))


class CatalogFrameTests(unittest.TestCase):
    def test_only_framed_sheets_carry_a_geographic_frame(self):
        with tempfile.TemporaryDirectory() as world_dir:
            _analytical_sheet(os.path.join(world_dir, "04_tectonics.png"))
            _analytical_sheet(os.path.join(world_dir, "06_temperature_annual.png"))
            _bare_plate(os.path.join(world_dir, "01_relief.png"))
            _bare_plate(os.path.join(world_dir, "02_biomes.png"))

            views = {view["id"]: view
                     for view in build_map_catalog("world_test", world_dir)["views"]}
            self.assertIn("geo_frame", views["tectonics"])
            self.assertIn("geo_frame", views["temperature"])
            self.assertNotIn("geo_frame", views["relief"])
            self.assertNotIn("geo_frame", views["biomes"])
            self.assertNotIn("framed", views["tectonics"])

    def test_a_dynamically_painted_view_never_carries_a_frame(self):
        """The filtered image is painted from saved fields, so it is a plate."""
        with tempfile.TemporaryDirectory() as world_dir:
            _analytical_sheet(os.path.join(world_dir, "10_drainage.png"))
            np.savez_compressed(
                os.path.join(world_dir, "world_data.npz"),
                elevation=np.zeros((4, 8), dtype=np.float32),
                land=np.ones((4, 8), dtype=bool),
                precip_annual=np.full((4, 8), 725.0, dtype=np.float32),
            )
            views = {view["id"]: view
                     for view in build_map_catalog("world_test", world_dir)["views"]}
            drainage = views["drainage"]
            if drainage.get("dynamic"):
                self.assertNotIn("geo_frame", drainage)
            else:
                self.assertIn("geo_frame", drainage)


NODE = shutil.which("node")

# Window shapes the tester's screenshot and its opposite: a wide desktop stage
# that letterboxes the raster top and bottom, and a compact one that
# letterboxes it left and right.
WIDE_STAGE = {"left": 0.0, "top": 0.0, "width": 1051.2, "height": 553.4}
COMPACT_STAGE = {"left": 0.0, "top": 0.0, "width": 700.0, "height": 900.0}


def _run_geometry(script):
    module = (REPO / "web" / "map-geometry.js").as_posix()
    source = textwrap.dedent(f"""
        const geometry = require({json.dumps(module)});
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@unittest.skipUnless(NODE, "node is required to exercise the browser module")
class BrowserMapGeometryTests(unittest.TestCase):
    """web/map-geometry.js, at a wide and a compact window shape."""

    def test_overlay_batch_shares_one_read_but_the_next_dock_sees_its_new_size(self):
        result = _run_geometry("""
            let reads = 0, width = 800;
            const image = {id: 'active-map-img', offsetParent: {},
                offsetTop: 0, offsetLeft: 0, offsetHeight: 400,
                get offsetWidth() { ++reads; return width; },
                naturalWidth: 800, naturalHeight: 400};
            const read = () => geometry.geoRectInLayout(image, null).width;
            const overlays = geometry.withLayoutBatch(() => [read(), read(), read()]);
            width = 600;
            const docked = read();
            console.log(JSON.stringify({reads, overlays, docked}));
        """)
        self.assertEqual(result, {"reads": 2, "overlays": [800] * 3, "docked": 600})

    def _probe(self, stage, natural, frame, coordinates):
        return _run_geometry(f"""
            const rect = geometry.geoRect(
                {json.dumps(stage)}, {natural[0]}, {natural[1]},
                {json.dumps(frame)});
            const points = {json.dumps(coordinates)}.map(([lat, lon]) => {{
                const point = geometry.latLonToPoint(rect, lat, lon);
                const back = geometry.pointToLatLon(rect, point.x, point.y,
                                                    {{clamp: true}});
                return {{point, back}};
            }});
            process.stdout.write(JSON.stringify({{rect, points}}));
        """)

    def test_a_globe_wraps_only_the_plate_of_an_analytical_sheet(self):
        # The sheet is a page; its frame is the axes box. A bare plate, a
        # missing frame, and a full-page frame all mean "wrap it whole".
        width, height = SHEET_SIZE
        frame = {"x0": 53 / width, "y0": 47 / height,
                 "x1": 1622 / width, "y1": 906 / height}
        result = _run_geometry(f"""
            const frame = {json.dumps(frame)};
            console.log(JSON.stringify({{
              sheet: geometry.frameCropRect(frame, {width}, {height}),
              plate: geometry.frameCropRect(null, 1440, 720),
              full: geometry.frameCropRect({{x0: 0, y0: 0, x1: 1, y1: 1}}, 1440, 720),
              broken: geometry.frameCropRect({{x0: 0.9, y0: 0, x1: 0.1, y1: 1}}, 1440, 720),
              noImage: geometry.frameCropRect(frame, 0, 0),
            }}));
        """)
        self.assertEqual(result["sheet"],
                         {"x": 53, "y": 47, "width": 1569, "height": 859})
        self.assertIsNone(result["plate"])
        self.assertIsNone(result["full"])
        self.assertIsNone(result["broken"])
        self.assertIsNone(result["noImage"])

    def test_a_bare_plate_fills_its_letterboxed_pixels(self):
        for name, stage in (("wide", WIDE_STAGE), ("compact", COMPACT_STAGE)):
            with self.subTest(shape=name):
                out = self._probe(stage, (1440, 720), None, [[0, 0]])
                rect = out["rect"]
                # object-fit: contain, and nothing taken off any edge.
                scale = min(stage["width"] / 1440, stage["height"] / 720)
                self.assertAlmostEqual(rect["width"], 1440 * scale, places=6)
                self.assertAlmostEqual(rect["height"], 720 * scale, places=6)
                self.assertAlmostEqual(
                    rect["left"], (stage["width"] - rect["width"]) / 2, places=6)
                self.assertAlmostEqual(
                    rect["top"], (stage["height"] - rect["height"]) / 2, places=6)

    def test_density_source_swap_preserves_the_same_cell_under_the_pointer(self):
        result = _run_geometry(f"""
            const stage = {json.dumps(WIDE_STAGE)};
            const pointer = {{x: 638.5, y: 347.25}};
            const scales = [1, 2, 4].map(scale => {{
              const rect = geometry.geoRect(
                stage, 1440 * scale, 720 * scale, null);
              return geometry.pointToLatLon(
                rect, pointer.x, pointer.y, {{clamp: true}});
            }});
            process.stdout.write(JSON.stringify(scales));
        """)
        for point in result[1:]:
            self.assertAlmostEqual(point["lat"], result[0]["lat"], places=9)
            self.assertAlmostEqual(point["lon"], result[0]["lon"], places=9)

    def test_authored_coordinates_resolve_to_wrapped_saved_grid_cells(self):
        result = _run_geometry("""
            const points = [
              [90, -180], [89.9, -179.9], [0, 0], [-90, 180], [0, 540],
            ].map(([lat, lon]) => geometry.latLonToGridCell(
              lat, lon, 12, 6));
            process.stdout.write(JSON.stringify(points));
        """)
        self.assertEqual(result, [
            {"row": 0, "column": 0},
            {"row": 0, "column": 0},
            {"row": 3, "column": 6},
            {"row": 5, "column": 0},
            {"row": 3, "column": 0},
        ])

    def test_great_circle_distance_uses_the_supplied_planet_radius(self):
        result = _run_geometry("""
            const from = {lat: 0, lon: 0};
            const to = {lat: 0, lon: 90};
            process.stdout.write(JSON.stringify({
                small: geometry.greatCircleDistanceKm(from, to, 4200),
                large: geometry.greatCircleDistanceKm(from, to, 6100),
                path: geometry.pathDistanceKm(
                    [from, to, {lat: 0, lon: 180}], 6100),
            }));
        """)
        self.assertAlmostEqual(result["small"], 4200 * np.pi / 2, places=8)
        self.assertAlmostEqual(result["large"], 6100 * np.pi / 2, places=8)
        self.assertAlmostEqual(result["path"], 6100 * np.pi, places=8)

    def test_high_latitude_measurement_takes_the_short_seam_crossing(self):
        result = _run_geometry("""
            const points = [{lat: 80, lon: 170}, {lat: 80, lon: -170}];
            process.stdout.write(JSON.stringify({
                distance: geometry.greatCircleDistanceKm(points[0], points[1], 6100),
                segments: geometry.greatCircleSegments(points),
            }));
        """)
        # Twenty degrees of longitude near the pole is a short arc, not a
        # 340-degree trip or an equatorial approximation.
        self.assertGreater(result["distance"], 300)
        self.assertLess(result["distance"], 400)
        self.assertEqual(len(result["segments"]), 2)
        self.assertEqual(result["segments"][0][-1]["lon"], 180)
        self.assertEqual(result["segments"][1][0]["lon"], -180)
        # A great circle bows poleward between equal-latitude endpoints.
        seam_latitude = result["segments"][0][-1]["lat"]
        self.assertGreater(seam_latitude, 80)

    def test_an_exact_antipodal_measurement_stays_finite(self):
        result = _run_geometry("""
            const points = [{lat: 0, lon: 0}, {lat: 0, lon: 180}];
            const sampled = geometry.sampleGreatCircle(points[0], points[1]);
            process.stdout.write(JSON.stringify({
                distance: geometry.greatCircleDistanceKm(points[0], points[1], 6100),
                finite: sampled.every(point => Number.isFinite(point.lat)
                    && Number.isFinite(point.lon)),
                count: sampled.length,
            }));
        """)
        self.assertAlmostEqual(result["distance"], 6100 * np.pi, places=8)
        self.assertTrue(result["finite"])
        self.assertGreater(result["count"], 2)

    def test_bearing_handle_geometry_round_trips_across_the_seam(self):
        result = _run_geometry("""
            const start = {lat: 72, lon: 176};
            const destination = geometry.destinationPoint(start, 65, 18);
            process.stdout.write(JSON.stringify({
                destination,
                bearing: geometry.initialBearingDegrees(start, destination),
                angle: geometry.centralAngleRadians(start, destination)
                    * 180 / Math.PI,
            }));
        """)
        self.assertGreaterEqual(result["destination"]["lon"], -180)
        self.assertLessEqual(result["destination"]["lon"], 180)
        self.assertAlmostEqual(result["bearing"], 65, places=8)
        self.assertAlmostEqual(result["angle"], 18, places=8)

    def test_an_analytical_sheet_places_the_world_inside_its_axes_box(self):
        width, height = SHEET_SIZE
        x0, y0, x1, y1 = SHEET_BOX
        frame = {"x0": x0 / width, "y0": y0 / height,
                 "x1": x1 / width, "y1": y1 / height}
        corners = [[90, -180], [-90, 180], [0, 0]]
        for name, stage in (("wide", WIDE_STAGE), ("compact", COMPACT_STAGE)):
            with self.subTest(shape=name):
                out = self._probe(stage, SHEET_SIZE, frame, corners)
                rect = out["rect"]
                scale = min(stage["width"] / width, stage["height"] / height)
                content_left = stage["left"] + (stage["width"] - width * scale) / 2
                content_top = stage["top"] + (stage["height"] - height * scale) / 2

                # The north-west corner of the world is the corner of the axes
                # box, not the corner of the page. This is the defect: it used
                # to be the top left of the whole element.
                north_west = out["points"][0]["point"]
                self.assertAlmostEqual(north_west["x"],
                                       content_left + x0 * scale, places=4)
                self.assertAlmostEqual(north_west["y"],
                                       content_top + y0 * scale, places=4)
                self.assertGreater(north_west["x"], stage["left"] + 1.0)
                self.assertGreater(north_west["y"], content_top + 1.0)

                south_east = out["points"][1]["point"]
                self.assertAlmostEqual(south_east["x"],
                                       content_left + x1 * scale, places=4)
                self.assertAlmostEqual(south_east["y"],
                                       content_top + y1 * scale, places=4)

                origin = out["points"][2]["point"]
                self.assertAlmostEqual(
                    origin["x"], content_left + (x0 + x1) / 2 * scale, places=4)
                self.assertAlmostEqual(
                    origin["y"], content_top + (y0 + y1) / 2 * scale, places=4)

                for (lat, lon), probe in zip(corners, out["points"]):
                    self.assertAlmostEqual(probe["back"]["lat"], lat, places=9)
                    self.assertAlmostEqual(probe["back"]["lon"], lon, places=9)

    def test_a_point_outside_the_plate_is_not_a_coordinate(self):
        width, height = SHEET_SIZE
        x0, y0, x1, y1 = SHEET_BOX
        frame = {"x0": x0 / width, "y0": y0 / height,
                 "x1": x1 / width, "y1": y1 / height}
        out = _run_geometry(f"""
            const rect = geometry.geoRect(
                {json.dumps(WIDE_STAGE)}, {width}, {height}, {json.dumps(frame)});
            process.stdout.write(JSON.stringify({{
                title: geometry.pointToLatLon(rect, rect.left + 10, rect.top - 12),
                margin: geometry.pointToLatLon(rect, rect.left - 12, rect.top + 10),
                edge: geometry.pointToLatLon(rect, rect.left - 0.4, rect.top + 10,
                                             {{slack: 1}}),
            }}));
        """)
        self.assertIsNone(out["title"])
        self.assertIsNone(out["margin"])
        # Half a pixel outside a measured sub-pixel boundary is still the map.
        self.assertIsNotNone(out["edge"])
        self.assertAlmostEqual(out["edge"]["lon"], -180.0, places=6)

    def test_a_missing_or_broken_frame_falls_back_to_the_whole_raster(self):
        out = _run_geometry(f"""
            const stage = {json.dumps(WIDE_STAGE)};
            const full = geometry.geoRect(stage, 1440, 720, null);
            const broken = [
                {{x0: 0.9, y0: 0, x1: 0.1, y1: 1}},
                {{x0: 'north', y0: 0, x1: 1, y1: 1}},
                {{}},
            ].map(frame => geometry.geoRect(stage, 1440, 720, frame));
            process.stdout.write(JSON.stringify({{full, broken}}));
        """)
        for rect in out["broken"]:
            self.assertEqual(rect, out["full"])


if __name__ == "__main__":
    unittest.main()
