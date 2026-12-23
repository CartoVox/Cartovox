"""A disc has a hub; a flat sheet has a middle. Lands centroids say so."""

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

DETAIL = {
    "id": "phys_0001",
    "name": "Northplain",
    "label": "plain",
    "landform": "plain",
    "centroid": {"latitude_deg": 47.891, "longitude_deg": 19.389},
}


def _page(extra=""):
    source = textwrap.dedent(f"""
        const lands = require({json.dumps((WEB / "lands-browser.js").as_posix())});
        const geometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        globalThis.AtlasMapGeometry = geometry;
        {extra}
        function node(tag) {{
          const item = {{
            tag, className: '', textContent: '', children: [], attrs: {{}},
            append(...kids) {{ this.children.push(...kids); }},
            replaceChildren(...kids) {{ this.children = kids; }},
            setAttribute(key, value) {{ this.attrs[key] = String(value); }},
            getAttribute(key) {{ return this.attrs[key]; }},
            querySelector() {{ return null; }},
            querySelectorAll() {{ return []; }},
            classList: {{ add() {{}}, toggle() {{}} }},
          }};
          return item;
        }}
        const host = node('div');
        const document = {{
          createElement: node,
          querySelectorAll() {{ return []; }},
        }};
        const state = {{
          activeWorldId: 'w1',
          activeCodexView: 'lands',
          activeLandRegionId: 'phys_0001',
          landGazetteer: {{ worldId: 'w1', available: true, report: {{ regions: [] }} }},
          landRegionDetails: new Map([['w1:phys_0001', {{ detail: {json.dumps(DETAIL)} }}]]),
          landRegionLoading: new Set(),
          mapCatalog: [],
        }};
        const controller = lands.create({{
          document, state, elements: {{ dossierContent: host }},
          displayUnit: () => '—', displayUnitRange: () => '—',
        }});
        controller.render();
        const texts = [];
        const walk = item => {{
          if (!item) return;
          if (item.textContent) texts.push(item.textContent);
          (item.children || []).forEach(walk);
        }};
        walk(host);
        process.stdout.write(JSON.stringify(texts.join(' | ')));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_globe_lands_centroid_still_names_degrees():
    said = _page()
    assert "47.891° N" in said
    assert "19.389° E" in said


def test_a_disc_lands_centroid_names_the_hub_not_degrees():
    said = _page(f"""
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


def test_a_flat_lands_centroid_names_the_middle_not_degrees():
    said = _page("globalThis.AtlasFlatSheet = { width_km: 6000, height_km: 3000, wraps: false };")
    lowered = said.lower()
    assert "middle" in lowered
    assert "47.891" not in said
    assert "latitude" not in lowered
    assert "longitude" not in lowered
