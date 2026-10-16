"""A quick look at what pending sculpt edits do (tester round 2026-09-23).

"Just anything other than clicking circles and you don't know how it's going
to do things -- even a super quick simulation of what it's going to do would
be better." The quick look solves climate, rivers and biomes coarsely, with
and without the pending edits, and writes nothing.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

from world import quick_look as ql

ROOT = Path(__file__).resolve().parents[1]


def _world(tmp_path):
    height, width = 72, 144
    rows, cols = np.mgrid[0:height, 0:width]
    elevation = np.full((height, width), -3500.0)
    continent = ((rows - 36) / 18.0) ** 2 + ((cols - 72) / 40.0) ** 2 < 1.0
    elevation[continent] = 300.0
    np.savez_compressed(os.path.join(tmp_path, "world_data.npz"),
                        elevation=elevation.astype(np.float32))
    with open(os.path.join(tmp_path, "world_config.json"), "w") as handle:
        json.dump({"radius_km": 6100.0, "width": width, "height": height}, handle)
    return str(tmp_path)


def test_a_quick_look_compares_the_world_with_and_without_the_edits(tmp_path):
    world = _world(tmp_path)
    before_files = sorted(os.listdir(world))
    stroke = {"id": "q1", "mode": "stroke", "tool": "raise",
              "path": [{"lat": -20.0, "lon": -30.0}, {"lat": 20.0, "lon": -30.0}],
              "radius_km": 500.0, "strength": 1.0, "delta_m": 4000.0,
              "enabled": True}
    result = ql.quick_look(world, "w", [stroke], width=72)
    assert result["width"] == 72 and result["height"] == 36
    assert result["before"].startswith("data:image/png;base64,")
    assert result["after"].startswith("data:image/png;base64,")
    assert result["before"] != result["after"]
    changes = result["changes"]
    assert {"land_km2_change", "drier_km2", "wetter_km2", "river_cells",
            "biomes"} <= set(changes)
    assert "Nothing is saved" in result["statement"]
    assert sorted(os.listdir(world)) == before_files, "a look writes nothing"
    # The saved world's own look is solved once per revision.
    again = ql.quick_look(world, "w", [stroke], width=72)
    assert again["before"] == result["before"]


def test_the_sculptor_offers_it_beside_the_live_terrain():
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    editor = (ROOT / "web" / "editor.js").read_text(encoding="utf-8")
    assert 'id="btn-sculpt-quick-look"' in page
    assert "/sculpt-quick-look" in editor
    assert "async runQuickLook()" in editor


def test_a_wide_continents_middle_gets_its_rain_in_the_look(tmp_path, monkeypatch):
    # Counted from step 34 of 70, before recycled moisture had crossed the
    # interior, the look gave this continent's equatorial middle about 330
    # mm, where the settled model gives about 920 (packet
    # docs/scientific-evidence/earth-rain-3-2026-10-16).
    world = _world(tmp_path)
    looks = []
    cascade = ql._cascade

    def keep(*args, **kwargs):
        looks.append(cascade(*args, **kwargs))
        return looks[-1]

    monkeypatch.setattr(ql, "_cascade", keep)
    ql._BEFORE_CACHE.clear()
    ql.quick_look(world, "w", [])
    rain = looks[0]["precip"]
    height, width = rain.shape
    rows, cols = np.mgrid[0:height, 0:width]
    middle = (np.abs(rows - 35.5) < 4) & (np.abs(cols - 72) < 20)  # |lat| < 10°
    assert float(rain[middle].mean()) > 700.0
    # Unmoved ground keeps the saved ground's climate exactly.
    np.testing.assert_array_equal(looks[1]["precip"], rain)
