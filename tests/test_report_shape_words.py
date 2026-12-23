"""A disc has a hub; a flat sheet has a middle. A place report says so."""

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


def _said(extra=""):
    module = (WEB / "tester-reports.js").as_posix()
    geometry = (WEB / "map-geometry.js").as_posix()
    source = textwrap.dedent(f"""
        const testerReports = require({json.dumps(module)});
        globalThis.AtlasMapGeometry = require({json.dumps(geometry)});
        {extra}
        const element = (tag, id='') => ({{tag, id, value:'', textContent:'', innerHTML:'',
          type:'', checked:false, dataset:{{}}, children:[], options:[],
          classList:{{add(){{}}, remove(){{}}, toggle(){{}}}}, setAttribute(){{}},
          addEventListener(){{}}, removeEventListener(){{}},
          append(...nodes){{nodes.forEach(node => this.appendChild(node));}},
          appendChild(node){{this.children.push(node); return node;}},
          querySelectorAll(){{return [];}}}});
        const ids = ['report-shot-canvas','btn-close-report','btn-report-preview',
          'btn-report-write','report-checklist','btn-report-shot-capture',
          'btn-report-shot-clear','btn-report-this-place','btn-report-map',
          'report-modal','report-sections','report-checklist-items',
          'report-privacy','report-checklist-note','report-place'];
        const controls = Object.fromEntries(ids.map(id => [id, element('div', id)]));
        const document = {{getElementById: id => controls[id] || null,
          querySelectorAll(){{return [];}}, createElement: tag => element(tag)}};
        const catalog = {{privacy:'Nothing is sent anywhere.', answers:['pass'],
          sections:[], checklists:[]}};
        const controller = testerReports.create({{document,
          state:{{activeWorldId:'w1', activeLayer:'relief'}},
          fetch: async () => ({{ok:true, async json(){{return catalog;}}}})}});
        controller.init();
        controller.open({{latitude: 47.891, longitude: 19.389, layer: 'relief'}}).then(() => {{
          process.stdout.write(JSON.stringify(controls['report-place'].textContent));
        }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_globe_place_report_still_names_degrees():
    said = _said()
    assert "47.891" in said
    assert "19.389" in said


def test_a_disc_place_report_names_the_hub_not_degrees():
    said = _said(f"""
        globalThis.AtlasContinentMaps = {{
          instance: {{ disc: () => ({json.dumps(DISC)}) }},
          discPlane: {{ where: () => '412 km from the hub, bearing 61°' }},
        }};
    """)
    lowered = said.lower()
    assert "hub" in lowered
    assert "47.891" not in said
    assert "latitude" not in lowered
    assert "longitude" not in lowered


def test_a_flat_place_report_names_the_middle_not_degrees():
    said = _said("globalThis.AtlasFlatSheet = { width_km: 6000, height_km: 3000, wraps: false };")
    lowered = said.lower()
    assert "middle" in lowered or "km" in lowered
    assert "47.891" not in said
    assert "latitude" not in lowered
    assert "longitude" not in lowered
