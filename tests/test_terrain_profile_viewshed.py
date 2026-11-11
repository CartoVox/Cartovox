"""The Measure instruments: the profile along a line, a tower's viewshed and
a beacon chain, read from a small made-up world."""

import json

import numpy as np
import pytest

from world import terrain_profile, viewshed


def _world(tmp_path, *, ridge_m=3000.0):
    height, width = 360, 720         # half-degree cells, about 56 km on a 6371 km world
    lat = 90.0 - (np.arange(height) + 0.5) * 0.5
    lon = -180.0 + (np.arange(width) + 0.5) * 0.5
    elevation = np.full((height, width), -3000.0, np.float32)
    land = np.zeros((height, width), bool)
    # A continent from 20 W to 40 E, between 30 S and 30 N, with a ridge
    # one cell wide along 10.75 E and a river along 20.25 E.
    inside = (np.abs(lat)[:, None] < 30.0) & (lon[None, :] > -20.0) & (lon[None, :] < 40.0)
    land[inside] = True
    elevation[inside] = 200.0
    ridge = inside & (np.abs(lon[None, :] - 10.75) < 0.3)
    elevation[ridge] = ridge_m
    river = inside & (np.abs(lon[None, :] - 20.25) < 0.3)
    channel = np.where(river, 120.0, 0.0).astype(np.float32)
    np.savez(tmp_path / "world_data.npz", elevation=elevation, land=land,
             is_river=river, channel_width_m=channel,
             lake=np.zeros_like(land), lake_depth_m=np.zeros_like(elevation),
             biome_id=np.where(land, 8, 0).astype(np.int16),
             bedrock_id=np.where(land, 3, 0).astype(np.int16),
             soil_depth_m=np.where(land, 1.0, 0.0).astype(np.float32))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    return str(tmp_path)


def test_profile_climbs_the_ridge_and_crosses_the_river(tmp_path):
    world = _world(tmp_path)
    reading = terrain_profile.profile(world, "0,-30;0,35")
    summary = reading["summary"]
    assert reading["length_km"] == pytest.approx(65 * 111.19, rel=0.01)
    assert summary["highest"]["m"] == pytest.approx(3000.0, abs=1.0)
    assert 9.0 < summary["highest"]["lon"] < 13.0
    # Up from the sea to the plain and the ridge, down again: about 3 km each way.
    assert summary["ascent_m"] == pytest.approx(3000.0, abs=50.0)
    assert summary["descent_m"] == pytest.approx(2800.0, abs=50.0)
    assert summary["rivers_crossed"] == 1
    assert reading["rivers"][0]["width_m"] == 120.0
    assert summary["water_km"] > 0 and summary["land_km"] > 0
    assert reading["bedrock"][0]["bedrock"] == "continental"
    kinds = {row["kind"] for row in reading["samples"]}
    assert kinds == {"sea", "land"}
    # The sea is crossed at its surface, the sea floor still read.
    sea = [row for row in reading["samples"] if row["kind"] == "sea"]
    assert all(row["surface_m"] == 0.0 and row["ground_m"] < -1000 for row in sea)


def test_profile_charts_in_every_format(tmp_path):
    reading = terrain_profile.profile(_world(tmp_path), [{"lat": 0, "lon": -10}, {"lat": 0, "lon": 30}])
    svg = terrain_profile.chart(reading, fmt="svg", exaggeration=50, title="Over the ridge")
    assert svg.lstrip().startswith(b"<?xml") and b"Over the ridge" in svg
    assert terrain_profile.chart(reading, fmt="png").startswith(b"\x89PNG")
    assert terrain_profile.chart(reading, fmt="pdf").startswith(b"%PDF")
    with pytest.raises(ValueError):
        terrain_profile.chart(reading, exaggeration=7)


def test_profile_refuses_bad_routes(tmp_path):
    world = _world(tmp_path)
    for bad in ("", "0,0", "0,0;95,0", "a,b;0,0"):
        with pytest.raises(ValueError):
            terrain_profile.profile(world, bad)


def test_a_taller_tower_sees_further(tmp_path):
    world = _world(tmp_path, ridge_m=200.0)
    low = viewshed.viewshed(world, 0, 0, height_m=10)
    high = viewshed.viewshed(world, 0, 0, height_m=1500)
    assert high["area_km2"] > low["area_km2"] > 0
    assert high["sea_horizon_km"] > low["sea_horizon_km"]
    assert high["farthest_seen_km"] >= low["farthest_seen_km"]
    with pytest.raises(ValueError):
        viewshed.viewshed(world, 0, 0, height_m=-5)


def test_a_ridge_blocks_a_beacon_and_a_relay_is_offered(tmp_path):
    world = _world(tmp_path)
    # Two 50 m towers on a plain see each other 33 km apart, under their
    # 50 km horizon; 222 km apart the curve hides them.
    assert viewshed.beacon_chain(world, "0,0;0,0.3", height_m=50)["links"][0]["seen"] is True
    assert viewshed.beacon_chain(world, "0,0;0,2", height_m=50)["links"][0]["seen"] is False
    # 167 km apart across the ridge: the ground and the curve both hide them,
    # and the ridge top sees each from 83 km.
    chain = viewshed.beacon_chain(world, "0,9.25;0,12.25", height_m=50)
    link = chain["links"][0]
    assert link["seen"] is False and chain["blocked"] == 1
    assert 9.0 < link["blocked_at"]["lon"] < 13.0
    relay = link["relay"]
    assert relay is not None and relay["ground_m"] > 2000.0
