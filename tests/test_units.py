"""Display-unit preference and conversion contract."""

from app_composition_probe import run_app_section
from source_helpers import english_markup


import json
import re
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


def test_display_temperature_symbols_stay_in_the_unit_formatter():
    pattern = re.compile(r"°C|&deg;C|&#0*176;C|\\u00[bB]0C")
    leaks = [
        f"{path.name}:{number}"
        for path in sorted(WEB.glob("*.js")) if path.name != "units.js"
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert not leaks, "Use AtlasUnits for Celsius: " + ", ".join(leaks)


def test_weather_temperature_and_temperature_departure_use_different_conversions():
    result = _run_units("""
        const system = 'imperial';
        process.stdout.write(JSON.stringify([
          units.format('temperature-c', 27.1, {system}),
          units.format('temperature-delta-c', 2, {system, sign: true}),
          units.format('precipitation-mm', 25.4, {system}),
          units.format('distance-km', 16.09344, {system}),
        ]));
    """)
    assert result == ["80.8 °F", "+3.6 °F", "1 in", "10 mi"]


def test_a_dynamic_map_reading_uses_the_same_display_units():
    result = _run_units("""
        const readings = require('./web/map-hover-reading.js');
        globalThis.document = {documentElement: {getAttribute: () => 'imperial'}};
        const data = {layer_reading: {label: 'Temperature', value: 20,
          unit: units.unit('temperature-c', 'metric'), line: 'Metric fallback'}};
        process.stdout.write(JSON.stringify(readings.readingText('layer', data)));
    """)
    assert result == "Temperature: 68 °F"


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


if __name__ == "__main__":
    unittest.main()
