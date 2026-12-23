"""A disc has a hub; a flat sheet has a middle. Go-to coordinates say so."""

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


def _label(extra=""):
    source = textwrap.dedent(f"""
        const geometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        globalThis.AtlasMapGeometry = geometry;
        {extra}
        const command = require({json.dumps((WEB / "atlas-command.js").as_posix())});
        const nodes = {{}};
        const make = () => ({{
          style: {{}}, dataset: {{}}, children: [], classList: {{ add() {{}}, remove() {{}}, toggle() {{}}, contains() {{ return false; }} }},
          setAttribute() {{}}, getAttribute() {{ return null; }}, addEventListener() {{}},
          appendChild(kid) {{ this.children.push(kid); }}, querySelector() {{ return null; }},
          querySelectorAll() {{ return []; }},
        }});
        const doc = {{
          body: make(),
          getElementById: id => nodes[id] || (nodes[id] = make()),
          querySelector: () => null,
          querySelectorAll: () => [],
          createElement: () => make(),
          addEventListener() {{}}, removeEventListener() {{}},
        }};
        const win = {{
          AtlasHelpers: {{ appState: () => ({{ activeWorldId: 'w1' }}) }},
          addEventListener() {{}}, removeEventListener() {{}},
          setTimeout, clearTimeout, setInterval: () => 1, clearInterval() {{}},
          localStorage: {{ getItem() {{ return null; }}, setItem() {{}} }},
        }};
        globalThis.AtlasHelpers = win.AtlasHelpers;
        const api = command.create(doc, win);
        api.find('47.891, 19.389').then(rows => {{
          const row = rows.find(item => item.id === 'goto:coordinates') || rows[0] || {{}};
          process.stdout.write(JSON.stringify(row.label || ''));
        }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_globe_go_to_still_names_degrees():
    label = _label()
    assert "47.89" in label or "47.891" in label
    assert "N" in label
    assert "E" in label


def test_a_disc_go_to_names_the_hub_not_degrees():
    label = _label(f"""
        globalThis.AtlasContinentMaps = {{
          instance: {{ disc: () => ({json.dumps(DISC)}) }},
          discPlane: {{ where: () => '412 km from the hub, bearing 61°' }},
        }};
    """)
    lowered = label.lower()
    assert "hub" in lowered
    assert "47.89" not in label
    assert "latitude" not in lowered


def test_a_flat_go_to_names_the_middle_not_degrees():
    label = _label("globalThis.AtlasFlatSheet = { width_km: 6000, height_km: 3000, wraps: false };")
    lowered = label.lower()
    assert "km" in lowered
    assert "47.89" not in label
    assert "°n" not in lowered.replace(" ", "")
