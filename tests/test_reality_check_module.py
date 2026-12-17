"""The reality check's browser half (web/reality-check.js): biases said as
differences from Earth, never grades; a planet unlike Earth says why; the
fold sits in the health report beside Compared with Earth."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    source = (f"const rc=require({json.dumps((WEB / 'reality-check.js').as_posix())});\n" + script)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_biases_are_said_as_differences_from_earth():
    result = _run("""
      const c=rc.change;
      process.stdout.write(JSON.stringify([
        c({variable:'temperature',bias:2.1}), c({variable:'sst',bias:-0.6}),
        c({variable:'precip',bias:-0.4,relative:-0.31}), c({variable:'cloud',bias:12.4}),
        c({variable:'zonal_wind',bias:-1.7}), c({variable:'pressure',bias:3.2})]));
    """)
    assert result == ["2.1 °C warmer than Earth", "0.6 °C colder than Earth",
                      "0.40 mm/day drier than Earth (31%)", "12 points cloudier than Earth",
                      "1.7 m/s more easterly than Earth", "3.2 hPa higher than Earth"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_planet_unlike_earth_says_why_and_shows_no_figures():
    html = _run("""
      process.stdout.write(JSON.stringify(rc.markup({comparable:false, variables:[], reasons:[
        {code:'axial_tilt_deg', world:40, low:18.5, high:28.5}, {code:'shape', world:'disc'}]}, {})));
    """)
    assert "Not comparable with Earth" in html
    assert "Tilt 40°; comparable worlds lie between 18.5° and 28.5°." in html
    assert "Only a globe can be set beside Earth." in html
    assert "reality-table" not in html


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_comparable_world_shows_its_largest_differences_and_a_table():
    data = {
        "comparable": True, "available": ["temperature"], "band_deg": 2.5, "coast_km": 250,
        "credit": "PSL", "bands": [-88.75 + 2.5 * i for i in range(72)],
        "variables": [{"id": "temperature", "units": "°C", "surfaces": ["sea", "coast", "inland"]}],
        "results": {"midsummer": {"temperature": {"inland": [
            {"zone": "north_midlatitudes", "share": 0.02, "matched": 1, "world": 20.1,
             "earth": 18.0, "bias": 2.1}]}}},
        "profiles": {"midsummer": {"temperature": {"inland": {
            "world": [None] * 50 + [20.0] * 10 + [None] * 12,
            "earth": [None] * 50 + [18.0] * 10 + [None] * 12}}}},
        "headlines": {"midsummer": [{"variable": "temperature", "surface": "inland",
                                     "zone": "south_midlatitudes", "local_season": "midwinter",
                                     "bias": -1.6}]},
    }
    html = _run(f"""
      const data={json.dumps(data)};
      process.stdout.write(JSON.stringify(rc.markup(data, rc.defaultView(data))));
    """)
    assert "Largest differences" in html
    assert "Inland · southern mid-latitudes · winter: 1.6 °C colder than Earth" in html
    assert "+2.1 °C" in html and "35–60° N" in html
    assert 'aria-pressed="true">Midsummer' in html
    assert "reality-chart-world" in html


def test_the_fold_sits_in_the_health_report_beside_compared_with_earth():
    dashboard = (WEB / "world-dashboard.js").read_text(encoding="utf-8")
    earth = dashboard.index('data-health-section="earth"')
    fold = dashboard.index("realityCheck()?.fold(openSections.has('reality'))")
    limits = dashboard.index('data-health-section="limits"')
    assert earth < fold < limits
    assert "realityCheck()?.attach(panel" in dashboard
    index = (WEB / "index.html").read_text(encoding="utf-8")
    assert index.index('src="reality-check.js"') < index.index('src="world-dashboard.js"')
