"""The Climate panel of a region world speaks of its region, not of the
planet it lies on (world/home_climate.py)."""
import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_dynamic_maps import _saved_world
from tests.test_seasonal_reader_guards import rewrite
from world import climate_lab as lab
from world import home_climate
from world import region_generation as rg
from world import region_maps as rm
from world.decision_maps import SEASONS
from world.frames import LAEAFrame


def _region_world(root, monkeypatch, lat=40.0, lon=20.0, radius_km=6371.0, disc=None):
    """The small saved planet with a 400 km region at ``lat``, ``lon``."""
    _saved_world(str(root))
    for season in SEASONS:
        rows = np.linspace(-40.0, 30.0, 6)[:, None]
        rewrite(root, f"season_{season}_temperature", np.broadcast_to(rows, (6, 12)))
        rewrite(root, f"season_{season}_precip_raw", np.ones((6, 12)))
    record = {"region": "r0123456789", "level": "standard"}
    if disc:
        record["disc"] = disc
    (root / "world.json").write_text(json.dumps({"id": "w", "region_world": record}))
    first = SimpleNamespace(frame=LAEAFrame(lat, lon, 20.0, 22, 22, radius_km), kind="simulated")
    last = SimpleNamespace(frame=LAEAFrame(lat, lon, 2.0, 200, 200, radius_km), kind="procedural")
    monkeypatch.setattr(rm, "read_spec", lambda _dir, rid: {"id": rid})
    monkeypatch.setattr(rm, "plan_level", lambda _dir, _spec, _level: {"steps": [first, last]})
    home_climate._MAPS.clear()
    return first.frame


def _build(root, monkeypatch, fields):
    path = rg.build_path(str(root), "r0123456789", "standard")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("{}")
    monkeypatch.setattr(rg, "level_status", lambda *_a, **_k: {"status": "generated"})
    monkeypatch.setattr(rg, "level_fields", lambda _dir, _rid, _level, names, **_k: {n: fields[n] for n in names})


def test_a_region_worlds_seasons_are_read_over_its_region(tmp_path, monkeypatch):
    _region_world(tmp_path, monkeypatch)
    out = lab.seasonal_frames(str(tmp_path))
    # The region lies in the 30-60 degrees north row of the planet's frames.
    assert out["region"] and {(f["min"], f["max"], f["mean"]) for f in out["frames"]} == {(-26.0, -26.0, -26.0)}
    assert out["evidence"]["mean_scope"] == "the region" and "planet's coarser map" in out["resolution_note"]
    assert "global" not in out["resolution_note"]
    # With no region the same planet keeps its whole-globe reading.
    (tmp_path / "world.json").write_text(json.dumps({"id": "w"}))
    planet = lab.seasonal_frames(str(tmp_path))
    assert not planet["region"] and planet["frames"][0]["min"] == -40.0 and planet["frames"][0]["max"] == 30.0


def test_a_built_region_reads_its_own_map_and_leaves_out_what_lies_past_its_edge(tmp_path, monkeypatch):
    frame = _region_world(tmp_path, monkeypatch)
    temperature = np.full(frame.shape, 8.0)
    temperature[5, 5] = -12.0
    temperature[0, 0] = 999.0  # past the region: the first step is a cell wider
    fields = {f"season_{s}_temperature": temperature for s in SEASONS}
    fields.update({f"season_{s}_precip_mm": np.full(frame.shape, 640.0) for s in SEASONS})
    _build(tmp_path, monkeypatch, fields)
    out = lab.seasonal_frames(str(tmp_path))
    assert (out["frames"][0]["min"], out["frames"][0]["max"]) == (-12.0, 8.0)
    assert out["frames"][0]["mean"] == pytest.approx(8.0 - 20.0 / 400, abs=.001)
    assert "region's own map" in out["resolution_note"]
    assert lab.seasonal_frames(str(tmp_path), "precip_raw")["frames"][0]["mean"] == 640.0
    # Built again, it is read again.
    path = rg.build_path(str(tmp_path), "r0123456789", "standard")
    temperature[5, 5] = 8.0
    os.utime(path, (1, 1))
    assert lab.seasonal_frames(str(tmp_path))["frames"][0]["min"] == 8.0


def test_a_layer_of_the_land_is_not_read_in_a_region_of_open_sea(tmp_path, monkeypatch):
    _region_world(tmp_path, monkeypatch, lon=-170.0)
    for season in SEASONS:
        rewrite(tmp_path, f"soil_water_{season}_storage", np.zeros((12, 24), dtype=np.uint8))
    out = lab.seasonal_frames(str(tmp_path), "soil_water")
    assert not out["available"] and "no land in this region" in out["note"] and out["layers"]


def test_what_changed_speaks_of_the_region(tmp_path, monkeypatch):
    _region_world(tmp_path, monkeypatch)
    rain = np.full((12, 24), 100.0)
    rain[3] = 700.0  # 30-45 degrees north
    rain[2] = 700.0
    rewrite(tmp_path, "precip_annual", rain)
    before = lab.climate_measures(str(tmp_path))
    assert before["planet_rain_mm"] == before["land_rain_mm"] == 700.0 and "on_map" not in before
    review = lab.climate_review(before, before)
    assert review["rows"][0]["label"] == "Mean rainfall over the region" and review["terrain_kept"]
    # Every cell of a fine planet is counted, and each only once.
    covered = home_climate.window(str(tmp_path)).covers((3600, 7200))
    cell = (np.pi * 6371.0 / 3600) ** 2 * np.cos(np.radians(40.0))
    assert covered.sum() * cell == pytest.approx(400.0 ** 2, rel=.02)
    assert home_climate.window(str(tmp_path)).covers((12, 24)).sum() >= 1

    shape = (22, 22)
    fields = {"land": np.ones(shape, bool), "lake": np.zeros(shape, bool), "is_river": np.eye(22, dtype=bool),
              "precip_annual": np.full(shape, 820.0), "temp_annual": np.full(shape, 9.0),
              "biome_id": np.zeros(shape, np.int16)}
    _build(tmp_path, monkeypatch, fields)
    after = lab.climate_measures(str(tmp_path))
    assert after["planet_rain_mm"] == 820.0 and after["river_cells"] == 20
    assert lab.climate_review(after, after)["rows"][0]["before"] == 820.0
    # A side whose map was not built is compared on the planet's cells, both.
    row = lab.climate_review(before, after)["rows"][0]
    assert (row["before"], row["after"]) == (700.0, 700.0)


def test_a_disc_is_reviewed_inside_its_rim_and_a_two_sided_one_whole(tmp_path, monkeypatch):
    disc = {"rim_km": 2000.0, "rim_deg": 40.0, "globe_radius_km": 6371.0, "faces": "one"}
    _region_world(tmp_path, monkeypatch, lat=90.0, lon=0.0, disc=disc)
    shown = home_climate.window(str(tmp_path))
    assert shown.scope == "disc" and shown.lat.min() > 70
    review = lab.climate_review(*[lab.climate_measures(str(tmp_path))] * 2)
    assert review["rows"][0]["label"] == "Mean rainfall over the disc"
    monkeypatch.setattr("world.disc_worlds.two_sided", lambda _disc: True)
    assert home_climate.window(str(tmp_path)) is None
