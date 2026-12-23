"""A disc has a hub and a rim; a flat sheet has a middle. Neither has a latitude."""

from __future__ import annotations

import json

from world import gazetteer


def _world(directory, *, disc=False, flat=False):
    config = {"radius_km": 6100.0, "width": 36, "height": 18, "axial_tilt_deg": 23.4}
    if flat:
        config.update({"world_shape": "flat", "flat_width_km": 6000.0,
                       "flat_height_km": 3000.0, "flat_edge": "sea"})
        (directory / "flat_world.json").write_text(json.dumps({
            "edge": "sea", "sheet_km": [6000.0, 3000.0],
            "grid": {"width": 36, "height": 18}}), encoding="utf-8")
    (directory / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    if disc:
        (directory / "world.json").write_text(json.dumps({"id": "w1", "region_world": {
            "region": "disc-home",
            "disc": {"diameter_km": 2000.0, "rim_km": 1000.0, "sun": "rim",
                     "span": "wide", "rim_deg": 70.0, "edge": "falls",
                     "globe_radius_km": 871.723}}}), encoding="utf-8")
        from world import disc_worlds
        disc_worlds._CACHE.clear()
    return gazetteer._World(str(directory))


def _sst_words(world):
    sections = gazetteer._climate_sections(
        world, {"climate": {"sst_anomaly_c": -1.2}}, 40.0, 0.0)
    said = []
    for section in sections:
        for fact in section.get("facts") or []:
            said.append(str(fact.get("value") or ""))
            said.append(str(fact.get("label") or ""))
    return " ".join(said).lower()


def test_a_globe_sea_anomaly_still_names_the_latitude_norm(tmp_path):
    said = _sst_words(_world(tmp_path))
    assert "latitude" in said


def test_a_disc_sea_anomaly_names_the_hub_not_a_latitude(tmp_path):
    said = _sst_words(_world(tmp_path, disc=True))
    assert "latitude" not in said
    assert "hub" in said


def test_a_flat_sea_anomaly_names_the_sheet_not_a_latitude(tmp_path):
    said = _sst_words(_world(tmp_path, flat=True))
    assert "latitude" not in said
    assert "sheet" in said


def _sky_words(world, monkeypatch):
    monkeypatch.setattr("world.sky_lore.overview",
                        lambda world_dir: {"figures": [], "stars": []})
    dossier = gazetteer._sky_overview_dossier(world)
    return " ".join(str(row) for row in dossier.get("caveats") or []).lower()


def test_a_globe_sky_still_names_the_northern_hemisphere(tmp_path, monkeypatch):
    said = _sky_words(_world(tmp_path), monkeypatch)
    assert "hemisphere" in said


def test_a_disc_sky_does_not_name_a_hemisphere(tmp_path, monkeypatch):
    said = _sky_words(_world(tmp_path, disc=True), monkeypatch)
    assert "hemisphere" not in said
    assert "hub" in said or "rim" in said


def test_a_flat_sky_does_not_name_a_hemisphere(tmp_path, monkeypatch):
    said = _sky_words(_world(tmp_path, flat=True), monkeypatch)
    assert "hemisphere" not in said
    assert "sheet" in said or "middle" in said


def _midnight_words(world):
    section = gazetteer._sky(world, 80.0, None) or {}
    said = []
    for fact in section.get("facts") or []:
        said.append(str(fact.get("value") or ""))
        said.append(str(fact.get("label") or ""))
    return " ".join(said).lower()


def test_a_globe_midnight_sun_still_says_poleward(tmp_path):
    said = _midnight_words(_world(tmp_path))
    assert "poleward" in said


def test_a_disc_midnight_sun_names_the_hub_not_a_pole(tmp_path):
    said = _midnight_words(_world(tmp_path, disc=True))
    assert "pole" not in said
    assert "hub" in said


def test_a_flat_sky_does_not_say_poleward(tmp_path):
    said = _midnight_words(_world(tmp_path, flat=True))
    assert "pole" not in said
    assert "poleward" not in said


def test_a_globe_where_still_names_degrees(tmp_path):
    said = str(_world(tmp_path).where(12.5, -40.0))
    assert "12.5" in said
    assert "40" in said


def test_a_disc_where_names_the_hub_not_degrees(tmp_path):
    said = str(_world(tmp_path, disc=True).where(12.5, -40.0)).lower()
    assert "hub" in said
    assert "latitude" not in said
    assert "longitude" not in said


def test_a_flat_where_names_the_middle_not_degrees(tmp_path):
    said = str(_world(tmp_path, flat=True).where(12.5, -40.0)).lower()
    assert "middle" in said
    assert "latitude" not in said
    assert "longitude" not in said


def test_shared_place_words_name_the_hub_and_the_middle():
    from world.ui_text import disc_hub_text, sheet_middle_text
    assert str(disc_hub_text("120", "45")) == "120 km from the hub, bearing 45°"
    assert "back" in str(disc_hub_text("120", "45", "back"))
    assert str(sheet_middle_text(10, 20, "10", "20")) == "10 km east and 20 km north of the middle"
    assert str(sheet_middle_text(-10, -20, "10", "20")) == "10 km west and 20 km south of the middle"
