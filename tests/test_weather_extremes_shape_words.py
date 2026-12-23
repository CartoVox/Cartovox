"""A disc has a hub; a flat sheet has a middle. Neither has a winter pole."""

from __future__ import annotations

import json
import os

from test_weather_events import build_world
from world.weather_events import weather_events


def _mark_disc(directory):
    with open(os.path.join(directory, "world.json"), "w", encoding="utf-8") as handle:
        json.dump({"id": "w1", "region_world": {
            "region": "disc-home",
            "disc": {"diameter_km": 2000.0, "rim_km": 1000.0, "sun": "rim",
                     "span": "wide", "rim_deg": 70.0, "edge": "falls",
                     "globe_radius_km": 871.723}}}, handle)
    from world import disc_worlds
    disc_worlds._CACHE.clear()


def _mark_flat(directory):
    path = os.path.join(directory, "world_config.json")
    with open(path, encoding="utf-8") as handle:
        config = json.load(handle)
    config.update({"world_shape": "flat", "flat_width_km": 6000.0,
                   "flat_height_km": 3000.0, "flat_edge": "sea"})
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    with open(os.path.join(directory, "flat_world.json"), "w", encoding="utf-8") as handle:
        json.dump({"edge": "sea", "grid": {"width": 180, "height": 90}}, handle)


def _note(directory):
    events = weather_events(directory, seed=11, steps=12)
    return str((events.get("extremes") or {}).get("note") or "").lower()


def test_a_globe_extremes_note_still_names_the_winter_pole(tmp_path):
    said = _note(build_world(str(tmp_path)))
    assert "pole" in said


def test_a_disc_extremes_note_names_the_hub_not_a_pole(tmp_path):
    build_world(str(tmp_path))
    _mark_disc(str(tmp_path))
    said = _note(str(tmp_path))
    assert "pole" not in said
    assert "hub" in said


def test_a_flat_extremes_note_does_not_name_a_pole(tmp_path):
    build_world(str(tmp_path))
    _mark_flat(str(tmp_path))
    said = _note(str(tmp_path))
    assert "pole" not in said
    assert "sheet" in said or "middle" in said
