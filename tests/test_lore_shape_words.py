"""A disc has a hub; a flat sheet has a middle. A note location says so."""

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
    source = textwrap.dedent(f"""
        const geometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        globalThis.AtlasMapGeometry = geometry;
        {extra}
        const lore = require({json.dumps((WEB / "lore-location.js").as_posix())});
        function node(tag) {{
          const item = {{
            tag, textContent: '', children: [], attrs: {{}}, style: {{}},
            append(...kids) {{ this.children.push(...kids); }},
            setAttribute(key, value) {{ this.attrs[key] = String(value); }},
            getAttribute(key) {{ return this.attrs[key]; }},
            addEventListener() {{}},
          }};
          return item;
        }}
        const host = node('div');
        const document = {{
          createElement: node,
          createElementNS: (_ns, tag) => node(tag),
        }};
        const api = lore.create({{ document, state: {{ activeWorldId: 'w1' }}, fetch: async () => ({{}}) }});
        api.mount(host, {{
          page: {{ id: '1' }},
          record: {{ locations: {{ points: {{ '1': {{ lat: 47.891, lon: 19.389 }} }} }} }},
          save() {{}}, showMap() {{}},
        }});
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


def test_a_globe_note_location_still_names_latitude():
    said = _said()
    assert "latitude" in said.lower()
    assert "47.891" in said or "47.8910" in said


def test_a_disc_note_location_names_the_hub_not_latitude():
    said = _said(f"""
        globalThis.AtlasContinentMaps = {{
          instance: {{ disc: () => ({json.dumps(DISC)}) }},
          discPlane: {{ where: () => '412 km from the hub, bearing 61°' }},
        }};
    """)
    lowered = said.lower()
    assert "hub" in lowered
    assert "latitude" not in lowered
    assert "longitude" not in lowered


def test_a_flat_note_location_names_the_middle_not_latitude():
    said = _said("globalThis.AtlasFlatSheet = { width_km: 6000, height_km: 3000, wraps: false };")
    lowered = said.lower()
    assert "middle" in lowered or "km" in lowered
    assert "latitude" not in lowered
    assert "longitude" not in lowered
