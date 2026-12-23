"""A disc or a flat sheet place, written in km, comes back as the same place."""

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
SHEET = {"width_km": 6000, "height_km": 3000, "wraps": False}


def _run(body, extra=""):
    source = textwrap.dedent(f"""
        const geometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        const maps = require({json.dumps((WEB / "continent-maps.js").as_posix())});
        globalThis.AtlasMapGeometry = geometry;
        {extra}
        {body}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or result.stdout.strip() or "node failed")
    return json.loads(result.stdout)


def _close(got, expected, tol=1e-6):
    assert abs(got["lat"] - expected["lat"]) < tol, (got, expected)
    lon = ((got["lon"] - expected["lon"] + 180) % 360) - 180
    assert abs(lon) < tol, (got, expected)


def test_a_front_face_place_returns_from_hub_km():
    place = {"lat": 62.5, "lon": 41.0}
    for plane in ("maps.discPlane", "null"):
        got = _run(f"""
            globalThis.AtlasContinentMaps = {{
              instance: {{ disc: () => ({json.dumps(DISC)}) }},
              discPlane: {plane},
            }};
            const at = geometry.discPointKm({json.dumps(place)});
            const back = geometry.discLatLon(at.distance_km, at.bearing_deg);
            process.stdout.write(JSON.stringify({{ at, back }}));
        """)
        assert got["at"]["distance_km"] > 0
        _close(got["back"], place)


def test_a_back_face_place_returns_from_hub_km():
    disc = {**DISC, "face": "back"}
    place = {"lat": -58.0, "lon": -25.0}
    for plane in ("maps.discPlane", "null"):
        got = _run(f"""
            globalThis.AtlasContinentMaps = {{
              instance: {{ disc: () => ({json.dumps(disc)}) }},
              discPlane: {plane},
            }};
            const at = geometry.discPointKm({json.dumps(place)});
            const back = geometry.discLatLon(at.distance_km, at.bearing_deg);
            process.stdout.write(JSON.stringify({{ at, back }}));
        """)
        assert got["at"]["distance_km"] > 0
        _close(got["back"], place)


def test_a_flat_sheet_place_returns_from_middle_km():
    place = {"lat": 30.0, "lon": -45.0}
    got = _run(f"""
        globalThis.AtlasFlatSheet = {json.dumps(SHEET)};
        const at = geometry.sheetPointKm({json.dumps(place)});
        const back = geometry.sheetLatLon(at.x, at.y);
        process.stdout.write(JSON.stringify({{ at, back }}));
    """)
    assert got["at"]["x"] == pytest.approx(-750.0)
    assert got["at"]["y"] == pytest.approx(500.0)
    _close(got["back"], place)
