"""Nearby lens distances on a disc follow the disc plane, not the hidden globe."""

from __future__ import annotations

import json

import numpy as np

from world.regions import lens_summary
from world.region_worlds import surface_km


DISC = {
    "diameter_km": 2000.0, "rim_km": 1000.0, "sun": "rim",
    "span": "wide", "rim_deg": 70.0, "edge": "falls",
    "globe_radius_km": 871.723,
}


def _world(directory, *, disc=False):
    height, width = 9, 9
    np.savez(directory / "world_data.npz",
             elevation=np.zeros((height, width)), land=np.ones((height, width), dtype=bool))
    (directory / "world_summary.json").write_text(json.dumps({
        "name": "Disc home",
        "names": {"cities": {"C1": "Near", "C2": "Far"}},
        "cradles": [{"lat": 60.0, "lon": 0.0, "name": "Near"},
                    {"lat": 40.0, "lon": 10.0, "name": "Far"}],
        "secondary_centres": [], "towns": [], "passes": [], "places_of_power": [],
    }), encoding="utf-8")
    (directory / "world_config.json").write_text(json.dumps({
        "radius_km": DISC["globe_radius_km"] if disc else 6100.0,
        "width": width, "height": height,
    }), encoding="utf-8")
    (directory / "world_features.geojson").write_text('{"features": []}', encoding="utf-8")
    if disc:
        (directory / "world.json").write_text(json.dumps({"id": "w1", "region_world": {
            "region": "disc-home", "disc": DISC}}), encoding="utf-8")
        from world import disc_worlds
        disc_worlds._CACHE.clear()
    return str(directory)


def _nearby(world, lat=60.0, lon=0.0):
    return {row["name"]: row["distance_km"] for row in
            lens_summary(world, lat, lon, 3500.0)["nearby_features"]}


def test_a_globe_lens_nearby_distance_still_follows_the_great_circle(tmp_path):
    world = _world(tmp_path)
    nearby = _nearby(world)
    expected = round(surface_km(world)(40.0, 10.0, 60.0, 0.0))
    assert nearby["Far"] == expected


def test_a_disc_lens_nearby_distance_follows_the_plane_not_the_hidden_globe(tmp_path):
    world = _world(tmp_path, disc=True)
    nearby = _nearby(world)
    plane = round(surface_km(world)(40.0, 10.0, 60.0, 0.0))
    from world.regions import _distance_km
    globe = round(_distance_km(40.0, 10.0, 60.0, 0.0, DISC["globe_radius_km"]))
    assert plane != globe
    assert nearby["Far"] == plane
