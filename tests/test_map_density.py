"""Dashboard Auto/Original/2x/3x/4x density policy and UI contract."""

from app_composition_probe import run_app_section


import json
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
MAP_DETAIL = (ROOT / "web" / "map-detail.js").read_text(encoding="utf-8")
MAP_CATALOG = (ROOT / "web" / "map-catalog.js").read_text(encoding="utf-8")
MAP_INTERACTIONS = (ROOT / "web" / "map-interactions.js").read_text(
    encoding="utf-8")
WORLD_DASHBOARD = (ROOT / "web" / "world-dashboard.js").read_text(
    encoding="utf-8")
SHELL = (ROOT / "web" / "dashboard-shell.js").read_text(encoding="utf-8")
STYLES = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
WORKSPACE = (ROOT / "web" / "map-workspace.js").read_text(encoding="utf-8")


def _run_density(script):
    module = (ROOT / "web" / "map-density.js").as_posix()
    source = textwrap.dedent(f"""
        const density = require({json.dumps(module)});
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@unittest.skipUnless(NODE, "node is required to exercise the browser module")
class MapDensityPolicyTests(unittest.TestCase):
    def test_auto_uses_viewport_zoom_and_device_pixel_ratio(self):
        result = _run_density("""
            const base = {
              viewportWidth: 900, simulationWidth: 1440,
              supportedScales: [1, 2, 3, 4], currentScale: 1,
            };
            process.stdout.write(JSON.stringify({
              dpr1: density.autoScale({...base, mapZoom: 1, devicePixelRatio: 1}),
              dpr2: density.autoScale({...base, mapZoom: 1, devicePixelRatio: 2}),
              zoom4: density.autoScale({...base, mapZoom: 4, devicePixelRatio: 2}),
            }));
        """)
        self.assertEqual(result, {"dpr1": 1, "dpr2": 2, "zoom4": 4})

    def test_auto_downshift_hysteresis_prevents_threshold_thrashing(self):
        result = _run_density("""
            const base = {
              viewportWidth: 1440, simulationWidth: 1440,
              supportedScales: [1, 2, 3, 4], currentScale: 3,
              devicePixelRatio: 1,
            };
            process.stdout.write(JSON.stringify({
              near: density.autoScale({...base, mapZoom: 1.95}),
              clear: density.autoScale({...base, mapZoom: 1.75}),
              up: density.autoScale({...base, mapZoom: 3.01}),
            }));
        """)
        self.assertEqual(result, {"near": 3, "clear": 2, "up": 4})

    def test_scale_is_capped_by_server_advertisement(self):
        result = _run_density("""
            process.stdout.write(JSON.stringify(density.autoScale({
              viewportWidth: 2000, simulationWidth: 500, mapZoom: 6,
              devicePixelRatio: 2, supportedScales: [1, 2, 3, 4],
              currentScale: 4,
            })));
        """)
        self.assertEqual(result, 4)

    def test_css_zoom_matrix_is_bounded_at_dpr_one_and_two(self):
        result = _run_density("""
            const choices = {};
            for (const dpr of [1, 2]) {
              choices[`dpr${dpr}`] = [1, 2, 4, 6].map(mapZoom =>
                density.autoScale({
                  viewportWidth: 720, simulationWidth: 1440, mapZoom,
                  devicePixelRatio: dpr, supportedScales: [1, 2, 3, 4],
                  currentScale: 1,
                }));
            }
            process.stdout.write(JSON.stringify(choices));
        """)
        self.assertEqual(result["dpr1"], [1, 1, 2, 3])
        self.assertEqual(result["dpr2"], [1, 2, 4, 4])

    def test_scaled_url_preserves_endpoint_query_and_encodes_view(self):
        result = _run_density("""
            process.stdout.write(JSON.stringify(
              density.scaledUrl('/api/worlds/a/scaled-map?cache=1', 'biomes', 3)
            ));
        """)
        self.assertEqual(
            result, "/api/worlds/a/scaled-map?cache=1&view=biomes&scale=3")

    def test_scaled_url_keeps_a_selected_property(self):
        result = _run_density("""
            process.stdout.write(JSON.stringify(
              density.scaledUrl(
                '/api/worlds/a/scaled-map', 'soil_properties', 4, 'depth')
            ));
        """)
        self.assertEqual(
            result,
            "/api/worlds/a/scaled-map?view=soil_properties&scale=4&variant=depth")

    def test_scaled_url_carries_dynamic_classes_and_overlays(self):
        result = _run_density("""
            process.stdout.write(JSON.stringify(density.scaledUrl(
              '/api/worlds/a/scaled-map?cache=1', 'biomes', 4, null,
              '/api/worlds/a/dynamic-map?view=biomes&include=forest%2Cdesert&rivers=0&lakes=1'
            )));
        """)
        self.assertEqual(
            result,
            "/api/worlds/a/scaled-map?cache=1&view=biomes&include=forest%2Cdesert&rivers=0&lakes=1&scale=4",
        )

    def test_honesty_summary_formats_server_values_without_physical_math(self):
        result = _run_density("""
            process.stdout.write(JSON.stringify({
              raster: density.honestySummary({
                drawingWidth: 4320, drawingHeight: 2160,
                simulationWidth: 1440, simulationHeight: 720,
                kmPerCell: 26.62,
              }),
              vector: density.honestySummary({
                vector: true, simulationWidth: 1440,
                simulationHeight: 720, kmPerCell: 26.62,
              }),
            }));
        """)
        self.assertEqual(
            result["raster"],
            "4320 × 2160 drawing · 1440 × 720 simulation · ~26.6 km/cell",
        )
        self.assertEqual(
            result["vector"],
            "Vector drawing · 1440 × 720 simulation · ~26.6 km/cell",
        )


if __name__ == "__main__":
    unittest.main()
