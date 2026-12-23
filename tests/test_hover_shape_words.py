"""A disc has a hub; a flat sheet has edges. Hover readings say so."""

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.professionalization_world import build_professionalization_world
from world import hover_reading as hr

WORDS = re.compile(r"latitude|equator|hemisphere|longitude|\bpole|polar|poleward", re.I)


def _said(reading):
    wind = reading.get("wind") or {}
    koppen = reading.get("koppen") or {}
    return " ".join(str(part) for part in (
        wind.get("belt"), wind.get("why"), koppen.get("name"), koppen.get("why")) if part)


def test_a_globe_hover_still_names_polar_easterlies(tmp_path):
    world = build_professionalization_world(tmp_path)
    hr._FIELDS.clear()
    said = _said(hr.read_point(str(world), 75.0, 0.0))
    assert "polar easterlies" in said
    assert "pole" in said


def test_a_disc_hover_does_not_name_a_pole_or_latitude(tmp_path):
    world = build_professionalization_world(tmp_path)
    manifest = json.loads((world / "world.json").read_text(encoding="utf-8"))
    manifest["region_world"] = {"shape": "disc", "region": "disc-home",
                                "disc": {"diameter_km": 2000, "rim_km": 1000,
                                         "globe_radius_km": 871.723, "rim_deg": 70}}
    (world / "world.json").write_text(json.dumps(manifest), encoding="utf-8")
    hr._FIELDS.clear()
    near_hub = _said(hr.read_point(str(world), 75.0, 0.0))
    mid = _said(hr.read_point(str(world), 45.0, 0.0))
    high = hr.read_point(str(world), 45.0, 0.0)
    blob = f"{near_hub} {mid} {high.get('koppen', {}).get('why', '')}"
    assert not WORDS.search(blob), blob
    assert "hub" in near_hub.lower()


def test_a_flat_hover_does_not_name_a_pole_or_latitude(tmp_path):
    world = build_professionalization_world(tmp_path)
    config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
    config["world_shape"] = "flat"
    (world / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    hr._FIELDS.clear()
    edge = _said(hr.read_point(str(world), 75.0, 0.0))
    mid = _said(hr.read_point(str(world), 45.0, 0.0))
    blob = f"{edge} {mid}"
    assert not WORDS.search(blob), blob
    assert "edge" in edge.lower() or "sheet" in edge.lower() or "middle" in edge.lower()
