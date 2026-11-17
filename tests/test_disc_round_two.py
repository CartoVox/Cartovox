"""Disc worlds, round two (docs/design/disc-worlds.md): warm and cold rings
placed where the author puts them, the sun's year read on the disc's own
climate latitudes, and the measuring tools read flat on the disc's own map."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest

from world import disc_shape as ds
from world import disc_worlds as dw
from world.config import CONFIG


def _plane(disc, cell_km=20.0, **fields):
    """A disc's own map as world/disc_worlds.py ``disc_map`` returns it,
    each field made from every cell's plane position."""
    side = int(math.ceil(2 * disc["rim_km"] * dw.FRAME_PAST_RIM / cell_km))
    x = -side * cell_km / 2 + (np.arange(side) + 0.5) * cell_km
    y = side * cell_km / 2 - (np.arange(side) + 0.5) * cell_km
    gx, gy = np.meshgrid(x, y)
    return {"fields": {name: make(gx, gy) for name, make in fields.items()},
            "cell_km": cell_km, "x_km": x, "y_km": y,
            "inside": np.hypot(gx, gy) <= disc["rim_km"],
            "region": "r1", "level": "standard", "disc": disc}


# ---------------------------------------------------------------------------
# Warm and cold rings
# ---------------------------------------------------------------------------

def test_a_cold_ring_is_coldest_on_itself_and_warms_toward_hub_and_rim():
    disc = dataclasses.replace(CONFIG, world_shape="disc", disc_rim_deg=70.0)
    lat = np.linspace(90.0, 20.0, 15)
    # No cold ring: the very array, as every disc was built.
    assert ds.climate_lat_deg(lat, disc) is lat
    assert not ds.rings_moved(disc)
    cold = dataclasses.replace(disc, disc_cold_ring_deg=35.0, disc_climate_scale=90.0 / 35.0)
    assert ds.rings_moved(cold)
    at = ds.climate_lat_deg(np.array([90.0, 72.5, 55.0, 37.5, 20.0]), cold)
    # Tropical at the hub, polar on the ring, tropical again at the rim,
    # and never past the equator's warmth.
    assert np.allclose(at, [0.0, 45.0, 90.0, 45.0, 0.0], atol=0.01)
    wide = dataclasses.replace(cold, disc_climate_scale=1.0)
    assert float(ds.climate_lat_deg(np.array([90.0]), wide)[0]) == pytest.approx(55.0)
    # A globe never reads a cold ring.
    globe = dataclasses.replace(CONFIG, disc_cold_ring_deg=35.0)
    assert ds.climate_lat_deg(lat, globe) is lat


def test_rings_placed_at_a_distance_of_the_author_s_own():
    usual = dw.clean_disc({"size": "3000km"})
    assert "cold" not in usual and "cold_ring_deg" not in usual
    assert "disc_cold_ring_deg" not in dw.host_overrides(usual)
    # A warm ring 500 km out, its climate going to polar cold in 800 km.
    warm = dw.clean_disc({"size": "3000km", "warm": "custom", "warm_km": 500, "band": "custom",
                          "band_km": 800})
    rim_deg = warm["rim_deg"]
    assert warm["warm_ring_deg"] == pytest.approx(500 / 1500 * rim_deg, abs=1e-3)
    assert warm["climate_scale"] == pytest.approx(90 / (800 / 1500 * rim_deg), abs=1e-3)
    assert "500 km" in dw.climate_says(warm)[0] and "800 km" in dw.climate_says(warm)[1]
    # A cold ring halfway out takes the warm ring's place.
    cold = dw.clean_disc({"size": "3000km", "cold": "middle", "warm": "outer"})
    assert cold["warm"] == "rim" and cold["cold_ring_deg"] == pytest.approx(rim_deg / 2)
    assert cold["climate_scale"] == pytest.approx(90 / (rim_deg / 2), abs=1e-3)
    host = dw.host_overrides(cold)
    assert host["disc_cold_ring_deg"] == cold["cold_ring_deg"]
    cfg = dataclasses.replace(CONFIG, **host)
    hub, ring, rim = ds.climate_lat_deg(np.array([90.0, 90.0 - rim_deg / 2, 90.0 - rim_deg]), cfg)
    assert (hub, ring, rim) == pytest.approx((0.0, 90.0, 0.0), abs=0.05)
    # The messages the sheet says them in are translated.
    with open("tools/localisation/messages.tsv", encoding="utf-8") as handle:
        keys = {line.split("\t", 1)[0] for line in handle}
    for disc in (warm, cold):
        assert all(row["key"] in keys for row in dw.climate_words(disc))
    # A sun over the hub warms the hub: no cold ring, no warm ring.
    over = dw.clean_disc({"size": "3000km", "sun": "hub", "cold": "middle"})
    assert "cold" not in over
    with pytest.raises(dw.DiscWorldError):
        dw.clean_disc({"cold": "everywhere"})
    with pytest.raises(dw.DiscWorldError):
        dw.clean_disc({"warm": "custom"})


def test_a_built_disc_takes_a_cold_ring_and_gives_it_back():
    from world.climate_lab import change_label
    disc = dw.clean_disc({"size": "3000km"})
    fields, changed, after = dw.ring_changes(disc, {"disc_cold": "custom", "disc_cold_km": 600})
    assert fields["disc_cold_ring_deg"] == pytest.approx(600 / 1500 * disc["rim_deg"], abs=1e-3)
    assert changed["disc_cold"]["to"] == {"km": 600.0}
    assert str(change_label(changed)) == "Climate: the cold ring none → 600 km from the hub"
    fields, changed, back = dw.ring_changes(after, {"disc_cold": "none"})
    assert fields == {"disc_climate_scale": 1.0, "disc_cold_ring_deg": 0.0}
    assert "cold" not in back and "cold_ring_deg" not in back
    with pytest.raises(dw.DiscWorldError):
        dw.ring_changes(dw.clean_disc({"size": "3000km", "sun": "hub"}), {"disc_cold": "middle"})


def test_a_cold_ring_is_keyed_with_the_climate_and_no_saved_world_s_terrain_key_moves(tmp_path):
    from types import SimpleNamespace
    from world import stage_checkpoint as checkpoint
    from world.creation_names import recipe_key

    def inputs(cfg):
        return checkpoint.terrain_inputs(SimpleNamespace(
            cfg=cfg, seed=7, out_dir=str(tmp_path), overrides_data={}, terrain_protection=None,
            previous_summary={}, names_before=None, name_continuity=False, story_seed=7))

    disc = dataclasses.replace(CONFIG, world_shape="disc", disc_rim_deg=70.0)
    cold = dataclasses.replace(disc, disc_cold_ring_deg=35.0, disc_climate_scale=2.5714)
    assert "disc_cold_ring_deg" not in checkpoint._terrain_config(CONFIG)
    assert inputs(cold)["config"] == inputs(disc)["config"]
    assert inputs(cold)["climate"] != inputs(disc)["climate"]
    assert set(checkpoint._climate_config(disc)) == checkpoint.CLIMATE_ONWARD_FIELDS
    # Names stay put unless a ring is placed.
    assert recipe_key(disc) == recipe_key(dataclasses.replace(disc, disc_cold_ring_deg=0.0))
    assert recipe_key(disc) != recipe_key(cold)


# ---------------------------------------------------------------------------
# The sun's year on the disc
# ---------------------------------------------------------------------------

def test_the_almanac_reads_the_disc_s_own_sun(tmp_path):
    import json
    from test_weather_year import build_world
    from world import place_almanac as pa
    build_world(str(tmp_path))
    config = json.loads((tmp_path / "world_config.json").read_text())
    config.update(world_shape="disc", disc_rim_deg=70.0, disc_cold_ring_deg=35.0,
                  disc_climate_scale=90.0 / 35.0)
    (tmp_path / "world_config.json").write_text(json.dumps(config))
    disc = dw.clean_disc({"size": "2000km", "cold": "middle"})
    (tmp_path / "world.json").write_text(json.dumps(
        {"id": "w1", "name": "Disc", "region_world": {"disc": disc, "region": "r1"}}))
    dw._CACHE.clear()
    # On the cold ring, polar; at the hub, the equator's year.
    on_ring = pa.almanac(str(tmp_path), 55.0, 0.0)
    at_hub = pa.almanac(str(tmp_path), 89.5, 0.0)
    assert on_ring["daylight"]["longest_hours"] - on_ring["daylight"]["shortest_hours"] > \
        at_hub["daylight"]["longest_hours"] - at_hub["daylight"]["shortest_hours"] + 4.0
    assert on_ring["place"]["disc"]["distance_km"] == pytest.approx(
        dw.hub_of(disc, 55.0, 0.0)["distance_km"])
    assert "km from the hub" in on_ring["place"]["name"]


# ---------------------------------------------------------------------------
# Measuring on the disc's own map
# ---------------------------------------------------------------------------

def _measured_disc(monkeypatch, **fields):
    disc = dw.clean_disc({"size": "2000km"})
    plane = _plane(disc, cell_km=10.0, **fields)
    monkeypatch.setattr(dw, "disc_of", lambda world_dir: disc)
    monkeypatch.setattr(dw, "disc_map", lambda world_dir, names: plane)
    return disc


def test_a_profile_runs_straight_across_the_disc_s_own_map(monkeypatch):
    from world import terrain_profile as tp
    from world.region_worlds import inverse_laea
    disc = _measured_disc(
        monkeypatch, elevation=lambda x, y: (1000.0 + x).astype(np.float32),
        land=lambda x, y: np.ones(x.shape, bool), lake=lambda x, y: np.zeros(x.shape, bool))
    radius = disc["globe_radius_km"]
    a = inverse_laea(90.0, 0.0, -400.0, 100.0, radius)
    b = inverse_laea(90.0, 0.0, 400.0, 100.0, radius)
    reading = tp.profile("unused", [(float(a[0]), float(a[1])), (float(b[0]), float(b[1]))])
    assert reading["plane"] and reading["cell_km"] == 10.0
    # Straight on the plane: 800 km, the ground climbing a metre a km.
    assert reading["length_km"] == pytest.approx(800.0, abs=0.5)
    first, last = reading["samples"][0], reading["samples"][-1]
    assert first["ground_m"] == pytest.approx(600.0, abs=6.0)
    assert last["ground_m"] == pytest.approx(1400.0, abs=6.0)
    assert reading["summary"]["ascent_m"] == pytest.approx(800.0, abs=12.0)


def test_a_tower_on_a_flat_disc_sees_to_its_reach_until_a_wall_hides_the_rest(monkeypatch):
    from world import viewshed as vs
    disc = _measured_disc(
        monkeypatch,
        # A wall 2 km high running north to south 200 km east of the hub.
        elevation=lambda x, y: np.where(np.abs(x - 200.0) < 10.0, 2000.0, 10.0).astype(np.float32),
        land=lambda x, y: np.ones(x.shape, bool), lake=lambda x, y: np.zeros(x.shape, bool))
    seen = vs.viewshed("unused", 90.0, 0.0, height_m=30.0, reach_km=600.0)
    assert seen["flat"] and seen["sea_horizon_km"] is None
    assert seen["hub"]["distance_km"] == pytest.approx(0.0, abs=0.1)
    # Nothing falls away on a flat disc: all of the circle is seen but the
    # ground behind the wall, a sliver of it, to the east.
    whole = math.pi * 600.0 ** 2
    assert 0.6 * whole < seen["area_km2"] < 0.95 * whole
    assert seen["farthest_seen_km"] == pytest.approx(600.0, abs=5.0)
    def reach(bearing):
        far = [dw.hub_of(disc, *w[1]) for w in seen["wedges"]]
        return max(at["distance_km"] for at in far if abs(at["bearing_deg"] - bearing) < 2.0)

    # West sees to the reach; east, the wall's face and no further.
    assert reach(270.0) == pytest.approx(600.0, abs=6.0)
    assert reach(90.0) < 215.0


def test_a_disc_s_seasons_are_read_on_its_own_map(monkeypatch):
    from world import climate_lab as lab
    disc = _measured_disc(
        monkeypatch,
        temp_annual=lambda x, y: 20.0 - np.hypot(x, y) / 100.0,
        precip_annual=lambda x, y: np.full(x.shape, 900.0),
        **{f"season_{s}_temperature": (lambda k: (lambda x, y: 20.0 + k - np.hypot(x, y) / 100.0))(k)
           for k, s in enumerate(("midwinter", "spring", "midsummer", "autumn"))})
    frames = [{"season": s, "min": -50.0, "max": 50.0, "mean": 0.0}
              for s in ("midwinter", "spring", "midsummer", "autumn")]
    points = [{"season": s, "value": 99.0} for s in ("midwinter", "spring", "midsummer", "autumn")]
    from world.region_worlds import inverse_laea
    lat, lon = inverse_laea(90.0, 0.0, 300.0, 400.0, disc["globe_radius_km"])
    out = lab._disc_seasons("unused", "temperature", ["midwinter", "spring", "midsummer", "autumn"],
                            frames, points, {"lat": float(lat), "lon": float(lon)})
    assert out["distance_km"] == pytest.approx(500.0, abs=1.0)
    # The point's own cell of the map, 500 km out: 15 °C in midwinter.
    assert points[0]["value"] == pytest.approx(15.0, abs=0.2)
    assert points[2]["value"] == pytest.approx(17.0, abs=0.2)
    # The range over the disc inside the rim, not the hidden globe's.
    assert frames[0]["max"] == pytest.approx(20.0, abs=0.2)
    assert frames[0]["min"] == pytest.approx(10.0, abs=0.3)
