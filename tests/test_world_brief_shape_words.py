"""A disc has a hub; a flat sheet has a middle. A brief area says so."""

from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

DISC = {"diameter_km": 2000, "rim_km": 1000, "globe_radius_km": 871.723, "rim_deg": 70}
SHEET = {"width_km": 4000, "height_km": 2000, "wraps": False}


def _markup(extra=""):
    source = textwrap.dedent(f"""
        const geometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        globalThis.AtlasMapGeometry = geometry;
        {extra}
        const worldBrief = require({json.dumps((WEB / "world-brief.js").as_posix())});
        function node(id, value = '') {{
          return {{id, value, checked:false, disabled:false, hidden:false, dataset:{{}},
            options:[], innerHTML:'', textContent:'',
            addEventListener() {{}}, removeEventListener() {{}},
            querySelector:() => null, querySelectorAll:() => []}};
        }}
        const controls = {{}};
        const document = {{
          getElementById(id) {{ return controls[id] || (controls[id] = node(id)); }},
          querySelectorAll() {{ return []; }},
        }};
        const brief = {{region_briefs:[{{
          id:'edit_author_mountains', shape:'rect', name:'Mountains', text:'mountains',
          lat:45, lon:0, lat_span_deg:10, lon_span_deg:20, enabled:true,
        }}]}};
        const state = {{activeBrief: brief, briefStarters:[]}};
        const controller = worldBrief.create({{document, state}});
        controller.init();
        controller.fill(brief);
        process.stdout.write(JSON.stringify(controls['brief-placed-features'].innerHTML));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def _location(markup):
    start = markup.index('class="thesis-place-locate"')
    end = markup.index('class="brief-field"', start) if 'class="brief-field"' in markup[start:] else markup.index('data-place-field="text"', start)
    return markup[start:end]


def test_a_globe_brief_area_still_names_latitude():
    markup = _markup()
    location = _location(markup)
    assert "Latitude (°)" in location
    assert "Longitude (°)" in location
    assert "90°N" in markup
    assert "45° latitude" in location


def test_a_disc_brief_area_names_the_hub_not_latitude():
    markup = _markup(f"""
        globalThis.AtlasContinentMaps = {{
          instance: {{ disc: () => ({json.dumps(DISC)}) }},
          discPlane: {{ where: () => '412 km from the hub, bearing 61°' }},
        }};
    """)
    location = _location(markup)
    lowered = location.lower()
    assert "hub" in lowered
    assert "latitude" not in lowered
    assert "longitude" not in lowered
    assert "Distance from the hub in km" in location
    assert "Bearing (0–359°)" in location
    assert "90°N" not in markup
    assert ">Hub<" in markup or ">Hub</text>" in markup


def test_a_flat_brief_area_names_the_middle_not_latitude():
    markup = _markup(f"""
        globalThis.AtlasFlatSheet = {json.dumps(SHEET)};
    """)
    location = _location(markup)
    lowered = location.lower()
    assert "middle" in lowered
    assert "latitude" not in lowered
    assert "longitude" not in lowered
    assert "East (km)" in location
    assert "North (km)" in location
    assert "Area height (km)" in location
    assert "Width (km)" in location
    assert "km by" in location
    assert "90°N" not in markup
    # 10 of the sheet's 180 degrees of latitude, 20 of its 360 of longitude.
    height, width = round(10 / 180 * SHEET["height_km"]), round(20 / 360 * SHEET["width_km"])
    assert f"{height} km by {width} km" in location
    assert f'data-place-field="lat_span_deg" value="{height}"' in location
    assert f'data-place-field="lon_span_deg" value="{width}"' in location
