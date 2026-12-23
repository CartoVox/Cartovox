"""A disc has a hub; a flat sheet has a middle. Saved Euler poles say so."""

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


def _html(extra=""):
    source = textwrap.dedent(f"""
        const geometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        globalThis.AtlasMapGeometry = geometry;
        {extra}
        const tectonicDirector = require({json.dumps((WEB / "tectonic-director.js").as_posix())});
        function node(id = '') {{
          return {{id, value:'', open:false, disabled:false, innerHTML:'',
            textContent:'', dataset:{{}}, children:[], attributes:{{}},
            classList:{{add(){{}},remove(){{}},toggle(){{}}}},
            addEventListener() {{}}, removeEventListener() {{}},
            setAttribute(key, value) {{this.attributes[key] = String(value);}},
            appendChild(child) {{this.children.push(child); return child;}},
            append(...children) {{this.children.push(...children);}},
            closest() {{return null;}},
            querySelector() {{return null;}},
          }};
        }}
        const ids = ['director-panel','director-stages','director-problems',
          'director-note','director-count','director-map-status',
          'director-apply-state','btn-director-check','btn-director-undo',
          'btn-director-reset','btn-director-clear','btn-director-apply',
          'director-map-margin-kind','btn-director-audit',
          'btn-close-director-audit','director-audit-panel',
          'director-audit-summary','director-audit-findings',
          'director-world-tectonics','cfg-n_plates','cfg-n_cratons',
          'cfg-n_hotspots','director-guide'];
        const controls = Object.fromEntries(ids.map(id => [id, node(id)]));
        const document = {{
          getElementById:id => controls[id] || null,
          querySelectorAll:() => [],
          createElement:tag => node(tag),
        }};
        async function fetch(url) {{
          if (url === '/api/tectonic-director') return {{ok:true,
            async json(){{return {{stages:[],margin_kinds:[],note:''}};}}}};
          return {{ok:true, async json(){{return {{
            summary:'Audit ready', findings:[], directed:false,
            tectonics:{{available:true, source:'provenance', plates:[{{
              id:0, area_mkm2:1.2, euler_pole:{{latitude_deg:22, longitude_deg:-35}}
            }}], boundaries:[]}}
          }};}}}};
        }}
        const controller = tectonicDirector.create({{
          document, state:{{activeWorldId:'world one'}}, fetch,
        }});
        controller.init();
        controller.audit().then(() => {{
          process.stdout.write(JSON.stringify(controls['director-world-tectonics'].innerHTML));
        }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_globe_saved_euler_pole_still_names_latitude():
    html = _html()
    assert "latitude" in html.lower()
    assert "22" in html


def test_a_disc_saved_euler_pole_names_the_hub_not_latitude():
    html = _html(f"""
        globalThis.AtlasContinentMaps = {{
          instance: {{ disc: () => ({json.dumps(DISC)}) }},
          discPlane: {{ where: () => '412 km from the hub, bearing 61°' }},
        }};
    """)
    lowered = html.lower()
    assert "hub" in lowered
    assert "latitude" not in lowered
    assert "longitude" not in lowered


def test_a_flat_saved_euler_pole_names_the_middle_not_latitude():
    html = _html("globalThis.AtlasFlatSheet = { width_km: 6000, height_km: 3000, wraps: false };")
    lowered = html.lower()
    assert "middle" in lowered
    assert "latitude" not in lowered
    assert "longitude" not in lowered
