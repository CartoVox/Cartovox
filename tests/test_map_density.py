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


class MapDensityDashboardContractTests(unittest.TestCase):
    def test_quick_world_exposes_an_honest_best_quality_action(self):
        dashboard = WORLD_DASHBOARD[
            WORLD_DASHBOARD.index("function render(world"):
            WORLD_DASHBOARD.index("function prepareGenerationModal")
        ]
        self.assertIn('data-ui-action="use-best-quality-maps"', dashboard)
        self.assertIn("Use best-quality drawings", dashboard)
        self.assertIn("The simulation remains", dashboard)
        self.assertIn("no geography or lore is changed", dashboard)
        self.assertIn("generated and cached when you open them", dashboard)

    def test_best_quality_preference_applies_to_each_eligible_map(self):
        preference = MAP_DETAIL[
            MAP_DETAIL.index("function bestPreferenceKey"):
            MAP_DETAIL.index("function originalScale")
        ]
        self.assertIn("storage?.setItem?.(key, '4')", preference)
        self.assertIn("bestPreferred() ? '4' : 'auto'", preference)
        display = MAP_CATALOG[
            MAP_CATALOG.index("function displayMapView"):
            MAP_CATALOG.index("function refreshActiveDynamicMap")
        ]
        self.assertIn("selectedDetail !== 'original'", display)
        self.assertIn("context.requestMapDetail?.(view)", display)

    def test_dynamic_filters_keep_the_selected_high_density_drawing(self):
        refresh = MAP_CATALOG[
            MAP_CATALOG.index("function refreshActiveDynamicMap"):
            MAP_CATALOG.index("function selectMapView")
        ]
        self.assertIn("const detailTarget = context.mapDetailTarget?.(view)", refresh)
        self.assertIn("if (detailTarget && !detailTarget.original)", refresh)
        self.assertIn("context.requestMapDetail?.(view, { force: true })", refresh)
        self.assertLess(
            refresh.index("context.requestMapDetail?.(view, { force: true })"),
            refresh.index("image.src = activeUrl"),
        )

    def test_world_dashboard_exposes_all_required_choices(self):
        self.assertIn('id="map-detail-select"', INDEX)
        for value, label in (
            ("auto", "Auto"), ("original", "Original"),
            ("2", "2x"), ("3", "3x"), ("4", "4x"),
        ):
            self.assertIn(f'<option value="{value}"', INDEX)
            self.assertIn(f'>{label}</option>', INDEX)

    def test_honesty_badge_is_persistent_on_the_maps_bottom_band(self):
        """It moved out of the Render Studio summary, and why matters.

        The original placement had a stated reason: every floating panel --
        cell inspector, Regional Lens, the labs, the sculpt preview -- docks
        to the map's top edge, and "a claim nobody can move or close is worse
        than useless once something lands on top of it".

        That still holds for the top edge. It no longer decides the question.
        The World workspace now gives the bottom of the map a defined band --
        reading key left, this right -- and every panel the comment warned
        about docks top-right, which was measured rather than assumed. Filing
        a fact about what is already on screen inside a control the author has
        to open was the wrong home for it.
        """
        panel = INDEX[
            INDEX.index('<details class="render-studio"'):
            INDEX.index('id="map-viewport"')
        ]
        # Out of the disclosure...
        summary = panel[panel.index('<summary'):panel.index('</summary>')]
        self.assertNotIn('<span id="map-resolution-badge"', summary)
        # ...and standing on its own, before the map it describes.
        self.assertIn('<span id="map-resolution-badge"', panel)
        self.assertIn('id="map-resolution-summary"', panel)
        self.assertIn('id="map-resolution-explanation"', panel)
        self.assertNotIn('map-resolution-badge hidden', panel)
        # Never inside the viewport, where a docked panel could land on it.
        viewport = INDEX[INDEX.index('id="map-viewport"'):]
        self.assertNotIn('id="map-resolution-badge"', viewport)

    def test_the_measurement_stays_but_its_explanation_collapses(self):
        # The paragraph used to print permanently beside the measurement, so a
        # block of prose sat across the top of every map with no way to put it
        # away. The claim stays; the explanation of the claim folds up.
        panel = INDEX[
            INDEX.index('<details class="render-studio"'):
            INDEX.index('id="map-viewport"')
        ]
        badge = panel[panel.index('id="map-resolution-badge"'):]
        self.assertIn('id="map-resolution-toggle"', badge)
        self.assertIn('aria-controls="map-resolution-explanation"', badge)
        self.assertIn('aria-expanded="false"', badge)
        # The summary carries no hidden attribute; the explanation starts hidden.
        summary = badge[badge.index('id="map-resolution-summary"'):]
        self.assertNotIn("hidden", summary[:summary.index(">")])
        explanation = badge[badge.index('id="map-resolution-explanation"'):]
        self.assertIn("hidden", explanation[:explanation.index(">")])

    def test_the_badge_toggle_is_wired_without_opening_render_studio(self):
        setup = MAP_DETAIL[MAP_DETAIL.index("function setExplanationExpanded"):]
        setup = setup[:setup.index("function detailKey")]
        self.assertIn("aria-expanded", setup)
        self.assertIn("explanation.hidden = !expanded", setup)
        self.assertIn("setExplanationExpanded(false)", MAP_DETAIL)
        calls = run_app_section('startup', """
          let ready;const calls=[];
          document.addEventListener=(event,callback)=>{if(event==='DOMContentLoaded')ready=callback;};
          Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,key)=>(...args)=>calls.push([key,...args])}));
          section.installCreateBoot();ready();return calls;
        """)
        # The run details are set up with Create's sheet (bootCreateSheet).
        self.assertEqual(calls, [[name] for name in ('installCreateChoices', 'setupCapabilityTour', 'loadCreateCatalogue',
                                                  'setupGenerationDock', 'setupMapResolutionBadge')])
        # Reading the badge must not toggle the disclosure underneath its control.
        self.assertIn("mapResolutionBadge?.addEventListener?.", MAP_DETAIL)
        self.assertIn("event.preventDefault()", setup)
        self.assertIn("event.stopPropagation()", setup)

    def test_honesty_badge_returns_to_the_map_only_during_fullscreen(self):
        self.assertIn("function syncResolutionBadgeHome()", SHELL)
        self.assertIn("active?.id === 'map-viewport'", SHELL)
        self.assertIn("surface.appendChild(badge)", SHELL)
        self.assertIn("resolutionBadgeHome.appendChild(badge)", SHELL)
        floating = STYLES[
            STYLES.index(".map-resolution-badge-floating {"):
            STYLES.index(".map-resolution-badge-floating .map-resolution-line")
        ]
        self.assertIn("position: absolute", floating)
        self.assertIn("bottom: 56px", floating)

    def test_density_swap_is_preloaded_and_does_not_call_full_display_path(self):
        request_body = MAP_DETAIL[
            MAP_DETAIL.index("function request("):
            MAP_DETAIL.index("function scheduleAuto")
        ]
        self.assertIn("const preload = new ImageConstructor()", request_body)
        self.assertIn("preload.onload", request_body)
        self.assertNotIn("displayMapView", request_body)
        self.assertNotIn("planetGlobe.updateTexture", request_body)
        self.assertIn("preload.onerror", request_body)
        self.assertIn("fallbackToOriginal", request_body)
        self.assertNotIn("state.mapZoom =", request_body)
        self.assertNotIn("state.mapPan =", request_body)
        self.assertIn("keeping the original map", request_body)

    def test_wheel_requests_are_debounced_and_globe_source_is_fixed_at_1x(self):
        self.assertIn("}, 180);", MAP_DETAIL)
        globe_body = MAP_DETAIL[
            MAP_DETAIL.index("function globeTextureUrl"):
            MAP_DETAIL.index("function downloadName")
        ]
        self.assertIn("workspace?.globeTextureUrl?.", globe_body)
        self.assertIn("capability.view || options.viewId, 1", WORKSPACE)

    def test_original_action_uses_the_durable_catalog_product(self):
        actions_body = MAP_DETAIL[
            MAP_DETAIL.index("function downloadName"):
            MAP_DETAIL.index("const controller")
        ]
        self.assertIn("view.original_url || drawingTarget.url", actions_body)
        self.assertIn("view.original_download_name", actions_body)
        self.assertIn("Original PNG", actions_body)

    def test_high_density_action_downloads_the_displayed_drawing(self):
        actions_body = MAP_DETAIL[
            MAP_DETAIL.index("function downloadName"):
            MAP_DETAIL.index("const controller")
        ]
        self.assertIn(
            "? (view.original_url || drawingTarget.url) : drawingTarget.url",
            actions_body)
        self.assertIn("t('{scale}x drawing', { scale })", actions_body)
        self.assertIn("`${scale}x PNG`", actions_body)
        finish_body = MAP_DETAIL[
            MAP_DETAIL.index("function finishSwap"):
            MAP_DETAIL.index("function swapToPreloadedSource")
        ]
        self.assertIn("updateDrawingActions(view, drawingTarget)", finish_body)

    def test_badge_updates_on_every_image_load_and_density_swap(self):
        self.assertIn(
            "listen(image, 'load', handleResolutionRefresh)",
            MAP_INTERACTIONS,
        )
        self.assertIn("context.updateMapResolutionBadge?.()", MAP_INTERACTIONS)
        finish_body = MAP_DETAIL[
            MAP_DETAIL.index("function finishSwap"):
            MAP_DETAIL.index("function swapToPreloadedSource")
        ]
        self.assertIn("updateResolutionBadge(view)", finish_body)
        badge_body = MAP_DETAIL[
            MAP_DETAIL.index("function updateResolutionBadge"):
            MAP_DETAIL.index("function unavailableCopy")
        ]
        self.assertIn("resolution.honesty?.notice", badge_body)
        self.assertNotIn("Math.PI", badge_body)


if __name__ == "__main__":
    unittest.main()
