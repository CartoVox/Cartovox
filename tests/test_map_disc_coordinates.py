"""A disc has a hub. Map readings there name distance from the hub, not degrees."""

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


def _run(body):
    source = textwrap.dedent(f"""
        const geometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        const maps = require({json.dumps((WEB / "continent-maps.js").as_posix())});
        const hover = require({json.dumps((WEB / "map-hover-reading.js").as_posix())});
        globalThis.AtlasMapGeometry = geometry;
        globalThis.AtlasContinentMaps = {{
          instance: {{ disc: () => ({json.dumps(DISC)}) }},
          discPlane: maps.discPlane,
        }};
        {body}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def test_a_globe_hover_still_names_degrees():
    result = subprocess.run([NODE, "-e", textwrap.dedent(f"""
        const hover = require({json.dumps((WEB / "map-hover-reading.js").as_posix())});
        process.stdout.write(JSON.stringify(hover.formatCoordinate(-12.34, 56.78)));
    """)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == "12.3°S 56.8°E"


def test_a_disc_map_reading_names_the_hub_not_degrees():
    said = _run("""
        const point = { lat: 70, lon: 0 };
        process.stdout.write(JSON.stringify({
          geometry: geometry.discPointText ? geometry.discPointText(point) : null,
          hover: hover.formatCoordinate(70, 0),
        }));
    """)
    for text in said.values():
        assert text, said
        lowered = text.lower()
        assert "hub" in lowered
        assert "°n" not in lowered and "°s" not in lowered
        assert "latitude" not in lowered and "longitude" not in lowered


def test_keyboard_and_pointer_readings_ask_for_the_disc_place():
    for name in ("map-keyboard.js", "map-hover-reading.js", "map-interactions.js"):
        text = (WEB / name).read_text(encoding="utf-8")
        assert "discPointText" in text, name
