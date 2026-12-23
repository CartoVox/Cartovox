"""Sea ice past a disc's rim is not counted as ice on the disc."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np

from world import sea_ice_year as si


DISC = {
    "diameter_km": 2000.0, "rim_km": 1000.0, "sun": "rim",
    "span": "wide", "rim_deg": 70.0, "edge": "falls",
    "globe_radius_km": 871.723,
}


def _year(directory):
    height, width = 8, 16
    latitude = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    (directory / "world.json").write_text(json.dumps({"id": "w1", "region_world": {
        "region": "disc-home", "disc": DISC}}), encoding="utf-8")
    (directory / "world_config.json").write_text(json.dumps({
        "radius_km": DISC["globe_radius_km"], "width": width, "height": height,
    }), encoding="utf-8")
    from world import disc_worlds
    disc_worlds._CACHE.clear()
    return SimpleNamespace(
        shape=(height, width),
        latitude_deg=latitude.astype(np.float32),
        radius_km=DISC["globe_radius_km"],
        source_world=str(directory),
        sheet=None,
    )


def test_disc_ice_past_the_rim_is_not_counted_on_the_disc(tmp_path, monkeypatch):
    year = _year(tmp_path)
    mask = np.zeros(year.shape, dtype=bool)
    mask[0, :] = True   # near the hub, on the disc
    mask[-1, :] = True  # near the hidden south pole, past the rim
    monkeypatch.setattr(si, "extent_mask", lambda *_args, **_kwargs: mask)
    extent = si.extent_km2(year, 0.0)
    only_hub = mask.copy()
    only_hub[-1, :] = False
    monkeypatch.setattr(si, "extent_mask", lambda *_args, **_kwargs: only_hub)
    hub_only = si.extent_km2(year, 0.0)
    assert extent["north_km2"] > 0
    assert extent["south_km2"] > 0
    assert extent["north_km2"] == hub_only["north_km2"]
    globe = si.extent_km2(
        SimpleNamespace(shape=year.shape, latitude_deg=year.latitude_deg,
                        radius_km=year.radius_km, source_world=""),
        0.0)
    assert extent["north_km2"] != globe["north_km2"] or extent["south_km2"] != globe["south_km2"]


def test_a_globe_extent_still_splits_north_and_south(monkeypatch):
    height, width = 8, 16
    year = SimpleNamespace(
        shape=(height, width),
        latitude_deg=(90.0 - (np.arange(height) + 0.5) * 180.0 / height).astype(np.float32),
        radius_km=6100.0,
        source_world="",
        sheet=None,
    )
    mask = np.zeros(year.shape, dtype=bool)
    mask[0, :] = True
    mask[-1, :] = True
    monkeypatch.setattr(si, "extent_mask", lambda *_args, **_kwargs: mask)
    extent = si.extent_km2(year, 0.0)
    assert extent["north_km2"] > 0
    assert extent["south_km2"] > 0
