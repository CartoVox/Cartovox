"""A studio rectangle on a flat sheet is as wide as its whole longitude span."""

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

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise the sculpt editor")

SHEET = {"width_km": 6000, "height_km": 3000, "wraps": False}


def _run(body):
    source = textwrap.dedent(f"""
        const fs = require('fs'), vm = require('vm');
        const document = new EventTarget();
        const window = new EventTarget();
        document.getElementById = () => null;
        document.querySelectorAll = () => [];
        document.querySelector = () => null;
        globalThis.AtlasFlatSheet = {json.dumps(SHEET)};
        window.AtlasSculptPreview = {{ toolProfile: () => ({{ name: 'Describe' }}) }};
        window.AtlasMapGeometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        const sandbox = {{
          window, document, console, AbortController, DOMException, structuredClone,
          AtlasFlatSheet: {json.dumps(SHEET)},
          AtlasMapGeometry: window.AtlasMapGeometry,
        }};
        sandbox.globalThis = sandbox;
        vm.createContext(sandbox);
        const Editor = vm.runInContext(
          fs.readFileSync({json.dumps((WEB / "editor.js").as_posix())}, 'utf8') + ';MapEditor',
          sandbox);
        const editor = new Editor();
        {body}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_studio_rectangle_span_is_corner_to_corner():
    region = _run("""
        editor.gesture = {
          phase: 'region', shape: 'rect', dragged: true,
          anchor: { lat: -15, lon: -30 }, current: { lat: 15, lon: 30 },
        };
        process.stdout.write(JSON.stringify(editor.regionFromGesture()));
    """)
    assert region["lat_span_deg"] == 30
    assert region["lon_span_deg"] == 60
    # 180° of latitude is the sheet height; 360° of longitude is its width.
    assert region["lat_span_deg"] / 180 * SHEET["height_km"] == 500
    assert region["lon_span_deg"] / 360 * SHEET["width_km"] == 1000


def test_a_sheet_rectangle_readout_names_the_whole_span_in_km():
    said = _run("""
        editor.gesture = {
          phase: 'region', shape: 'rect', dragged: true,
          anchor: { lat: -15, lon: -30 }, current: { lat: 15, lon: 30 },
        };
        process.stdout.write(JSON.stringify(editor.gestureNarration()));
    """)
    assert "500 km by 1000 km" in said
    assert "1000 km by 2000 km" not in said
