"""A disc has a hub. A range snowline there does not name a latitude."""

from __future__ import annotations

import json

import numpy as np

from world.gazetteer import _World, _range_dossier


def _range_world(directory, *, disc=False):
    height, width = 8, 16
    np.savez_compressed(
        directory / "world_data.npz",
        land=np.ones((height, width), dtype=bool),
        elevation=np.full((height, width), 1200.0),
    )
    (directory / "world_config.json").write_text(json.dumps({
        "radius_km": 871.723 if disc else 6100.0, "width": width, "height": height,
    }), encoding="utf-8")
    (directory / "world_summary.json").write_text(json.dumps({
        "names": {"ranges": {"M1": "The Teeth"}},
        "mountain_ranges": [{
            "centroid": "20.0°N, 10.0°E", "length_km": 400, "max_elev_m": 3200,
            "mean_elev_m": 1800, "origin": "continental collision",
        }],
    }), encoding="utf-8")
    if disc:
        (directory / "world.json").write_text(json.dumps({"id": "w1", "region_world": {
            "region": "disc-home",
            "disc": {"diameter_km": 2000.0, "rim_km": 1000.0, "sun": "rim",
                     "span": "wide", "rim_deg": 70.0, "edge": "falls",
                     "globe_radius_km": 871.723}}}), encoding="utf-8")
        from world import disc_worlds
        disc_worlds._CACHE.clear()
    return _World(str(directory))


def _snowline(world):
    facts = {}
    for section in _range_dossier(world, "M1").get("sections") or []:
        for fact in section.get("facts") or []:
            facts[str(fact.get("label") or "")] = str(fact.get("value") or "")
    return facts.get("Snowline", "")


def test_a_globe_range_snowline_still_names_the_latitude(tmp_path):
    said = _snowline(_range_world(tmp_path)).lower()
    assert "latitude" in said


def test_a_disc_range_snowline_names_the_hub_not_a_latitude(tmp_path):
    said = _snowline(_range_world(tmp_path, disc=True)).lower()
    assert "hub" in said
    assert "latitude" not in said
