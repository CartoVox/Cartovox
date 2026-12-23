"""The regional lens names a globe's great circle; a disc is not a globe."""

from __future__ import annotations

import json

import numpy as np

from world.regions import lens_summary


def _world(directory, *, disc=False, flat=False):
    np.savez(directory / "world_data.npz",
             elevation=np.zeros((9, 9)), land=np.zeros((9, 9), dtype=bool))
    (directory / "world_summary.json").write_text('{"name": "Open water"}', encoding="utf-8")
    config = {"radius_km": 6100.0, "width": 9, "height": 9}
    if flat:
        config.update({"world_shape": "flat", "flat_width_km": 6000.0,
                       "flat_height_km": 3000.0, "flat_edge": "sea"})
    (directory / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    if disc:
        (directory / "world.json").write_text(json.dumps({"id": "w1", "region_world": {
            "region": "disc-home",
            "disc": {"diameter_km": 2000.0, "rim_km": 1000.0, "sun": "rim",
                     "span": "wide", "rim_deg": 70.0, "edge": "falls",
                     "globe_radius_km": 871.723}}}), encoding="utf-8")
        from world import disc_worlds
        disc_worlds._CACHE.clear()
    return str(directory)


def test_a_globe_lens_still_names_the_great_circle(tmp_path):
    said = str(lens_summary(_world(tmp_path), 0.0, 0.0, 400.0)["model_note"]).lower()
    assert "great-circle" in said


def test_a_disc_lens_does_not_name_a_great_circle(tmp_path):
    said = str(lens_summary(_world(tmp_path, disc=True), 0.0, 0.0, 400.0)["model_note"]).lower()
    assert "great-circle" not in said
    assert "disc" in said or "hub" in said


def test_a_flat_lens_still_names_the_sheet(tmp_path):
    said = str(lens_summary(_world(tmp_path, flat=True), 0.0, 0.0, 400.0)["model_note"]).lower()
    assert "great-circle" not in said
    assert "sheet" in said
