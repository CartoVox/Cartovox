"""A disc has a hub. Its dashboard does not name polar land or a hemisphere."""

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


def _stats_html(world):
    module = (WEB / "world-dashboard.js").as_posix()
    source = textwrap.dedent(f"""
        const worldDashboard = require({json.dumps(module)});
        const strip = {{ innerHTML: '' }};
        const document = {{
          getElementById: () => null,
          addEventListener() {{}},
          removeEventListener() {{}},
        }};
        const controller = worldDashboard.create({{
          document,
          state: {{ activeWorldId: 'w1', activeWorldData: {json.dumps(world)} }},
          escapeHtml: value => String(value ?? ''),
          elements: {{ worldStatsStrip: strip }},
          value: value => String(value ?? '—'),
        }});
        controller.renderStats({{
          continent_count: 3, largest_continent_mkm2: 1.2, land_fraction_pct: 30,
          usable_land_pct: 20, polar_land_pct: 12, northern_hemisphere_pct: 100,
          highest_peak_m: 2000, deepest_trench_m: -4000,
        }});
        process.stdout.write(JSON.stringify(strip.innerHTML));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout).lower()


def test_a_globe_dashboard_still_names_polar_land_and_north_south():
    said = _stats_html({"name": "Globe"})
    assert "polar land" in said
    assert "north / south" in said


def test_a_disc_dashboard_names_the_hub_not_a_pole_or_hemisphere():
    said = _stats_html({"name": "Disc", "region_world": {"disc": {
        "diameter_km": 2000, "rim_km": 1000, "globe_radius_km": 871.723}}})
    assert "polar" not in said
    assert "hemisphere" not in said
    assert "north / south" not in said
    assert "% n" not in said
    assert "hub" in said
