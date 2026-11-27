"""Unit and route tests for B17: Cataclysm Lab on continent and region maps."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from studio_routes import world_reference_reads
from world import cataclysm


def _make_world(tmp_path: Path) -> Path:
    wdir = tmp_path / "w_cat"
    wdir.mkdir()
    h, w = 60, 120
    lat = np.linspace(88.5, -88.5, h)[:, None]
    lon = np.linspace(-178.5, 178.5, w)[None, :]
    # Simple circular island centred at (0, 0) with radius ~18 deg; deep sea outside.
    dist = np.hypot(lat, lon)
    elev = np.where(dist < 18.0, 450.0 - dist * 20.0, -3200.0)
    land = elev > 0.0
    np.savez(
        wdir / "world_data.npz",
        elevation=elev.astype(np.float32),
        land=land,
        wind_u=np.full((h, w), 12.0, dtype=np.float32),
        wind_v=np.zeros((h, w), dtype=np.float32),
        temp_warmest=np.full((h, w), 22.0, dtype=np.float32),
    )
    (wdir / "world_config.json").write_text(json.dumps({"seed": 7, "radius_km": 6371.0}), encoding="utf-8")
    (wdir / "world.json").write_text(json.dumps({"id": "w_cat", "name": "CatTest", "active_revision": "r1"}), encoding="utf-8")
    (wdir / "world_lore.json").write_text(json.dumps({"cities": [{"id": "c1", "name": "WorldPort", "lat": 2.0, "lon": 14.0}]}), encoding="utf-8")
    return wdir


def test_clean_subject_parses_valid_and_rejects_bad():
    assert cataclysm.clean_subject("") == ""
    assert cataclysm.clean_subject("continent:3") == "continent:3"
    assert cataclysm.clean_subject("region:reg_abc:fine") == "region:reg_abc:fine"
    assert cataclysm.clean_subject("region:reg_abc") == "region:reg_abc:standard"
    assert cataclysm.clean_subject("../etc/passwd") == ""
    assert cataclysm.clean_subject("continent:abc") == ""


def test_closer_map_finer_ground_sea_depths_and_villages(tmp_path, monkeypatch):
    wdir = _make_world(tmp_path)
    # Build a synthetic closer map covering lat [-10, 10], lon [-10, 10] with:
    # - a deep trench (-5000 m) at (0, 0) where the coarse world had land (+450 m)
    # - a local village "Saltbrook" inside the closer map's frame
    fh, fw = 40, 40
    lats = np.linspace(10.0, -10.0, fh)
    lons = np.linspace(-10.0, 10.0, fw)
    lat_grid, lon_grid = np.meshgrid(lats, lons, indexing="ij")
    fine_elev = np.where(np.hypot(lat_grid, lon_grid) < 3.0, -5000.0, 120.0)
    fine_land = fine_elev > 0.0
    frame = SimpleNamespace(lat_deg=lat_grid, lon_deg=lon_grid)
    closer = cataclysm._CloserMap(
        "region:r1:standard",
        frame,
        fine_elev,
        fine_land,
        np.ones((fh, fw), dtype=bool),
        [{"label": "Saltbrook", "lat": 0.0, "lon": 5.0, "kind": "village"}],
    )

    monkeypatch.setattr(cataclysm, "_closer_map_for", lambda _wd, subj: closer if subj == "region:r1:standard" else None)
    cataclysm._world_cached.cache_clear()
    cataclysm._simulate_cached.cache_clear()

    # World map sees land at (0, 0) -> depth 0; closer map sees trench -> depth ~5000 m!
    world_plain = cataclysm.world_for(str(wdir), "")
    world_closer = cataclysm.world_for(str(wdir), "region:r1:standard")
    assert world_plain.depth_at(0.0, 0.0) == 0.0
    assert world_closer.depth_at(0.0, 0.0) > 4000.0

    # Eruption near (0, 0) on closer map uses finer ground and strikes local village Saltbrook.
    read_closer = cataclysm.reading(
        str(wdir),
        {"kind": "eruption", "lat": 0.0, "lon": 1.0, "volume_km3": 1000.0, "season": "midsummer"},
        subject="region:r1:standard",
    )
    assert read_closer["subject"] == "region:r1:standard"
    assert read_closer["finer_ground"] is True
    assert read_closer["finer_cells"] == [fw, fh]
    place_names = [p["name"] for p in read_closer["places"]]
    assert "Saltbrook" in place_names

    # HTTP routes accept subject and render PNG frame cleanly.
    r_json = world_reference_reads.get_cataclysm(
        "w_cat", str(wdir),
        {"kind": ["eruption"], "lat": ["0"], "lon": ["1"], "volume_km3": ["1000"], "subject": ["region:r1:standard"]},
        {},
    )
    assert r_json.status == 200
    assert r_json.body["finer_ground"] is True

    r_frame = world_reference_reads.get_cataclysm_frame(
        "w_cat", str(wdir),
        {"kind": ["eruption"], "lat": ["0"], "lon": ["1"], "volume_km3": ["1000"], "frame": ["6"], "subject": ["region:r1:standard"]},
        {},
    )
    assert r_frame.status == 200
    assert r_frame.content_type == "image/png"
    assert r_frame.body.startswith(b"\x89PNG")


def test_keep_in_chronicle_with_subject(tmp_path):
    wdir = _make_world(tmp_path)
    kept = cataclysm.keep_in_chronicle(
        str(wdir),
        {
            "event": {"kind": "impact", "lat": 0.0, "lon": 0.0, "diameter_m": 1200},
            "subject": "continent:1",
            "title": "The Fall of Ashfall",
            "year": 412,
            "description": "Skyfall over the central continent.",
            "evidence": [{"label": "Crater", "value": "18 km"}],
        },
    )
    assert kept["year"] == 412
    assert kept["era_id"]
