"""Display-unit preference and conversion contract."""

from app_composition_probe import run_app_section
from source_helpers import english_markup


import json
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run_units(script):
    module = (WEB / "units.js").as_posix()
    source = textwrap.dedent(f"""
        const units = require({json.dumps(module)});
        {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@unittest.skipUnless(NODE, "node is required to exercise the browser module")
class UnitConversionTests(unittest.TestCase):
    def test_metric_is_the_safe_default(self):
        result = _run_units("""
            process.stdout.write(JSON.stringify({
              missing: units.normalizeSystem(),
              unknown: units.normalizeSystem('nautical'),
              currentWithoutDocument: units.current(),
              metricDistance: units.format('distance-km', 12.5, {digits: 1}),
            }));
        """)
        self.assertEqual(result, {
            "missing": "metric",
            "unknown": "metric",
            "currentWithoutDocument": "metric",
            "metricDistance": "12.5 km",
        })

    def test_a_value_that_rounds_to_zero_has_no_minus_sign(self):
        result = _run_units("""
            process.stdout.write(JSON.stringify({
              whole: units.format('temperature-c', -0.3, {digits: 0}),
              tenth: units.format('temperature-c', -0.04, {digits: 1}),
              range: units.range('temperature-c', [-0.4, 10], {digits: 0, separator: ' / '}),
              kept: units.format('temperature-c', -0.6, {digits: 0}),
              half: units.format('temperature-c', -0.5, {digits: 0}),
            }));
        """)
        self.assertEqual(result, {"whole": "0 °C", "tenth": "0 °C",
                                  "range": "0 / 10 °C", "kept": "-1 °C",
                                  "half": "-1 °C"})

    def test_core_imperial_conversions_are_numerically_correct(self):
        result = _run_units("""
            const imperial = 'imperial';
            process.stdout.write(JSON.stringify({
              kilometre: units.convert('distance-km', 1, imperial),
              squareKilometre: units.convert('area-km2', 1, imperial),
              metre: units.convert('length-m', 1, imperial),
              freezing: units.convert('temperature-c', 0, imperial),
              tenDegreeChange: units.convert('temperature-delta-c', 10, imperial),
              inch: units.convert('precipitation-mm', 25.4, imperial),
              cubicMetreSecond: units.convert('flow-m3s', 1, imperial),
              kilogram: units.convert('mass-kg', 1, imperial),
              litre: units.convert('volume-l', 1, imperial),
            }));
        """)
        self.assertAlmostEqual(result["kilometre"], 0.6213711922)
        self.assertAlmostEqual(result["squareKilometre"], 0.3861021585)
        self.assertAlmostEqual(result["metre"], 3.280839895)
        self.assertEqual(result["freezing"], 32)
        self.assertEqual(result["tenDegreeChange"], 18)
        self.assertAlmostEqual(result["inch"], 1)
        self.assertAlmostEqual(result["cubicMetreSecond"], 35.3146667215)
        self.assertAlmostEqual(result["kilogram"], 2.2046226218)
        self.assertAlmostEqual(result["litre"], 0.2641720524)

    def test_formatting_names_the_selected_unit_once(self):
        result = _run_units("""
            process.stdout.write(JSON.stringify({
              distance: units.format('distance-km', 100, {
                system: 'imperial', digits: 1, fixed: true }),
              temperature: units.format('temperature-c', 20, {
                system: 'imperial', digits: 0 }),
              range: units.range('length-m', [10, 20], {
                system: 'imperial', digits: 0, separator: ' / ' }),
              missing: units.format('length-m', null, {system: 'imperial'}),
            }));
        """)
        self.assertEqual(result["distance"], "62.1 mi")
        self.assertEqual(result["temperature"], "68 °F")
        self.assertEqual(result["range"], "33 / 66 ft")
        self.assertEqual(result["missing"], "—")

    def test_dynamic_metric_units_map_to_conversion_kinds(self):
        result = _run_units("""
            process.stdout.write(JSON.stringify({
              temperature: units.kindForMetricUnit('C'),
              rain: units.kindForMetricUnit('mm'),
              rainRate: units.format(units.kindForMetricUnit('mm/year'), 254, {system: 'imperial', digits: 0}),
              wind: units.kindForMetricUnit('m/s'),
              relative: units.kindForMetricUnit('rel'),
            }));
        """)
        self.assertEqual(result, {
            "temperature": "temperature-c",
            "rain": "precipitation-mm",
            "rainRate": "10 in/year",
            "wind": "wind-ms",
            "relative": None,
        })


class UnitIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.index = english_markup((WEB / "index.html").read_text(encoding="utf-8"))
        # App settings mounts its markup on first open (49e3d7bc).
        self.settings_markup = english_markup(
            (WEB / "app-settings.html").read_text(encoding="utf-8"))
        self.app = (WEB / "app.js").read_text(encoding="utf-8")
        self.world_dashboard = (
            WEB / "world-dashboard.js").read_text(encoding="utf-8")
        self.cell_inspector = (
            WEB / "cell-inspector.js").read_text(encoding="utf-8")
        self.geologic = (
            WEB / "geologic-history.js").read_text(encoding="utf-8")
        self.editor = (WEB / "editor.js").read_text(encoding="utf-8")
        self.travel = (WEB / "travel.js").read_text(encoding="utf-8")

    def test_units_load_before_every_display_controller(self):
        self.assertLess(self.index.index('src="units.js"'),
                        self.index.index('src="map-density.js"'))
        self.assertLess(self.index.index('src="units.js"'),
                        self.index.index('src="editor.js"'))
        self.assertLess(self.index.index('src="units.js"'),
                        self.index.index('src="app.js"'))

    def test_setting_is_explicitly_display_only(self):
        panel = self.settings_markup[
            self.settings_markup.index("<legend>Display units</legend>"):]
        panel = panel[:panel.index("</fieldset>")]
        # One line now (explanations cut, 2026-10-02); the promise is the same.
        self.assertIn("Exports, map artwork and saved data stay metric", panel)

    def test_high_value_surfaces_use_the_shared_formatter(self):
        for owner, helper, kind in (
                (self.world_dashboard, "displayUnit", "million-area-km2"),
                (self.geologic, "displayUnit", "temperature-c"),
                (self.cell_inspector, "cellMeasurement", "precipitation-mm"),
                (self.cell_inspector, "cellMeasurementRange", "flow-m3s"),
                (self.travel, "displayUnit", "distance-km"),
                (self.travel, "displayUnit", "mass-kg"),
                (self.travel, "displayUnit", "volume-l")):
            self.assertIn(f"{helper}('{kind}'", owner)
        for kind in ("distance-km", "length-m", "area-km2"):
            self.assertIn(f"editorDisplayUnit('{kind}'", self.editor)

    def test_open_measurement_surfaces_refresh_when_units_change(self):
        result = run_app_section('formatting', """
          const calls=[];Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(...args)=>calls.push([name,...args])}));
          state.candidateWorlds=[{seed:1}];state.savedWorlds=[{id:'saved'}];
          state.activeWorldData={stats:{land:3}};state.reportPlace={latitude:12,longitude:179};
          elements.cellInspector={classList:{contains:()=>false}};
          state.activeRegion={id:'region'};state.activeCodexView='lands';
          state.activeGeologicHistory={};state.activeGeologicSnapshot={id:'past'};
          state.travelResult={id:'trip'};state.campaignData={id:'campaign'};
          actions.currentMapView=()=>({id:'relief'});actions.activeCampaign=()=>({id:'campaign'});
          services.climateLabDomain={hasFrames:()=>true};services.erosionLabDomain={hasPreview:()=>true};
          section.refreshDisplayUnits();const populated=[...calls];calls.length=0;
          services.climateLabDomain.hasFrames=()=>false;services.erosionLabDomain.hasPreview=()=>false;
          section.refreshDisplayUnits();return {populated,emptyLabs:calls.map(call=>call[0])};
        """)
        self.assertEqual(result['populated'], [
            ['renderSeedGrid', [{'seed': 1}]], ['renderCompareGrid'], ['renderArchiveGrid', [{'id': 'saved'}]],
            ['renderStatsStrip', {'land': 3}], ['updateMapMeasurementUI'], ['syncMapMeasurementOverlay'],
            ['updateMapResolutionBadge'], ['renderMapLayerLegend', {'id': 'relief'}], ['inspectMapCell', 12, 179],
            ['renderRegionCatalog'], ['renderLensSummary', {'id': 'region'}], ['renderLandsView'],
            ['renderGeologicSnapshot', {'id': 'past'}], ['renderTravelRoute', {'id': 'trip'}],
            ['renderCampaignLinks', {'id': 'campaign'}], ['renderClimateLabSeason'], ['renderErosionPreview']])
        self.assertNotIn('renderClimateLabSeason', result['emptyLabs'])
        self.assertNotIn('renderErosionPreview', result['emptyLabs'])
        self.assertIn('atlas:preferences-changed', self.editor)


if __name__ == "__main__":
    unittest.main()
