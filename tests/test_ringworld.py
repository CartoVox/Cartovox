import math
import statistics

import numpy as np
import pytest

from studio_routes.flat_worlds import generate_body, post_flat_world_build
from world import flat_almanac, flat_sun, ringworld
from world.config import PlanetConfig
from world.flat_hydrology import neighbour_table
from world.flat_solve import stencil
from world.planar_grid import PlanarGrid, sheet_of
from world.transport_routing import PlanarRouter


def test_ring_has_one_seam_and_two_distinct_rims():
    grid = PlanarGrid(8, 4, 100.0, edge="ring")
    values = np.arange(32).reshape(4, 8)
    assert grid.roll_x(values, 1)[0, 0] == 7
    assert grid.roll_y(values, 1)[0, 0] == 0
    assert grid.distance_km(-350, 150, 350, -150) == pytest.approx(math.hypot(100, 300))
    assert grid.cell_at(450, 250) == (0, 0)
    neighbours = neighbour_table(grid)[0]
    assert 7 in neighbours and 24 not in neighbours
    assert set(stencil(4, 8, True, False).neighbour[:, 0]) == {1, 7, 8, 32}
    router = PlanarRouter(np.ones((4, 8), dtype=bool), grid)
    assert router.wraps and not router.wrap_rows
    assert sheet_of(grid).km(90, -180, -90, 180) == pytest.approx(400)


def test_light_spin_and_day_length_are_independent():
    cfg = PlanetConfig(**ringworld.settings({"ring_daylight": 0.25, "day_length_hours": 32}))
    grid = PlanarGrid(24, 4, 500, edge="ring")
    spec = ringworld.properties(cfg)
    radius_m = spec["radius_km"] * 1000
    assert (math.tau / (3600 * spec["rotation_hours"])) ** 2 * radius_m == pytest.approx(cfg.gravity)
    assert spec["rotation_hours"] != spec["cycle_hours"]
    light = flat_sun.sunlight(grid, cfg)
    assert not light.swing.any()
    assert light.annual[2, 0] > light.annual[0, 0]
    assert np.all(light.daylight == 0.25)
    setup = dict(grid=grid, cfg=cfg, day_hours=32, model="central")
    assert flat_almanac.sun_day(setup, 0, 0, 0)["daylight_hours"] == 8
    day = flat_almanac.light_at(setup, 0, 16)
    night = flat_almanac.light_at(setup, 0, 0)
    assert day.mean() == pytest.approx(.25)
    assert not np.array_equal(day, night)
    cfg.ring_screens = 3
    cfg.rotation_direction = "retrograde"
    assert ringworld.clock_offset(cfg, .125) == -.375
    shaded = flat_almanac.light_at(setup, 0, 12)
    assert shaded.mean() == pytest.approx(.25)
    assert np.any(shaded != day)
    cfg.ring_daylight = 1
    assert flat_almanac.light_at(setup, 0, 0).all()


def test_create_request_keeps_author_choices_and_rejects_invalid_geometry():
    request = generate_body(dict(kind="ringworld", seed=18, detail="quick", name="Arc",
                                 settings={"generated_lore": "none", "civilisation": "authored",
                                           "realm_source": "authored", "generated_languages": False}))
    assert (request["name"], request["seed"], request["tier"]) == ("Arc", 18, "quick")
    settings = request["overrides"]
    assert settings["flat_edge"] == "ring" and settings["world_shape"] == "flat"
    assert settings["generated_lore"] == "none" and settings["generated_languages"] is False
    for bad in ({"gravity": float("nan")}, {"flat_width_km": 2000, "flat_height_km": 1600},
                {"ring_daylight": 0}, {"ring_screens": 1.5}, {"flat_width_km": True}, {"civilisation": "typo"}):
        assert post_flat_world_build({"kind": "ringworld", "settings": bad}, {}).status == 400
    assert generate_body({"kind": "ringworld"})["name"].startswith("Ringworld ")
    assert "ring_daylight" not in generate_body({})["overrides"]


@pytest.mark.parametrize("width", [500, 2000, 6000])
def test_portrait_shows_the_open_centre_even_on_a_wide_belt(width):
    from PIL import Image
    cfg = PlanetConfig(**ringworld.settings({"flat_height_km": width}))
    portrait = np.asarray(ringworld.portrait(Image.new("RGB", (100, 10), "green"), cfg))
    h, w = portrait.shape[:2]
    assert portrait[h // 2, w // 2, 3] == 0
    assert np.any((portrait[..., 1] == 128) & (portrait[..., 3] == 255))


def test_pattern_changes_are_periodic_and_classic_preserves_old_terrain():
    grid = PlanarGrid(72, 12, 50, edge="ring")
    noise = np.zeros((12, 72))
    cfg = PlanetConfig(**ringworld.settings({}))
    assert ringworld.shape_continents(noise, grid, cfg, noise) is noise
    from copy import copy
    from world.ring_landforms import LAYOUTS
    shifted = copy(grid)
    shifted.x_km = grid.x_km + grid.width_km + grid.cell_km
    shifted.x2d_km = grid.x2d_km + grid.width_km + grid.cell_km
    patterns = []
    for landform in ringworld.LANDFORMS[1:]:
        cfg.ring_landform = landform
        field = ringworld.shape_continents(noise, grid, cfg, noise)
        if landform in LAYOUTS:
            assert not np.allclose(field, np.roll(field, 18, axis=1))
            wrapped = ringworld.shape_continents(noise, shifted, cfg, noise)
            assert np.allclose(wrapped, np.roll(field, -1, axis=1))
        else:
            assert np.allclose(field, np.roll(field, 18, axis=1))
        assert all(not np.allclose(field, other) for other in patterns)
        patterns.append(field)
    cfg.ring_pattern_strength = 0
    assert ringworld.shape_continents(noise, grid, cfg, noise) is noise


def test_candidate_validation_and_build_tiers():
    from studio_routes.flat_worlds import post_ringworld_candidate
    for settings in ({"ring_sectors": 2.5}, {"ring_landform": "bad"}, {"ring_pattern_strength": 1.1},
                     {"max_orogeny_m": True}, {"flat_wind_turn_deg": -99}, {"craton_warp": -0.1}):
        assert post_ringworld_candidate({"settings": settings}).status == 400
    assert generate_body({"kind": "ringworld", "detail": "full"})["tier"] == "full"
    assert generate_body({"detail": "full"})["tier"] == "full"


@pytest.mark.parametrize(("field", "bad_value"), [
    ("trench_depth_m", -4199), ("trench_depth_m", True),
    ("river_threshold_km2", 0), ("river_threshold_km2", "9000"),
    ("atmospheric_greenhouse_c", 121), ("atmospheric_greenhouse_c", float("nan")),
    ("fantasy_enabled", "false"), ("global_mean_precip_mm", float("inf")),
])
def test_ring_author_controls_are_validated_for_search_and_build(field, bad_value):
    from studio_routes.flat_worlds import post_ringworld_candidate

    body = {"kind": "ringworld", "settings": {field: bad_value}}
    assert post_ringworld_candidate(body).status == 400
    assert post_flat_world_build(body, {}).status == 400


def test_ring_author_controls_reach_terrain_climate_and_water():
    from dataclasses import replace

    from world.flat_climate import simulate
    from world.flat_hydrology import CHANNEL_MIN_CELLS
    from world.flat_tectonics import build

    grid = PlanarGrid(120, 20, 100, edge="ring")
    cfg = PlanetConfig(seed=761, **ringworld.settings({}))
    trench = PlanetConfig(seed=cfg.seed, **ringworld.settings({"trench_depth_m": -14000}))
    normal = build(grid, cfg, np.random.default_rng(cfg.seed))
    deep = build(grid, trench, np.random.default_rng(cfg.seed))
    assert deep.elevation.min() < normal.elevation.min()
    sun = flat_sun.sunlight(grid, cfg)
    base = simulate(grid, cfg, sun, normal.elevation, normal.land)
    warm = replace(cfg, atmospheric_greenhouse_c=12, river_threshold_km2=1_000_000)
    changed = simulate(grid, warm, sun, normal.elevation, normal.land)
    assert changed.temperature_c.mean() > base.temperature_c.mean()
    assert base.water.measures["river_threshold_km2"] == CHANNEL_MIN_CELLS * grid.cell_km ** 2
    assert changed.water.measures["river_threshold_km2"] == 1_000_000
    assert changed.river.sum() < base.river.sum()


def test_rim_seas_bound_continents_and_leave_the_walls_above_water():
    from world.flat_tectonics import build, edge_distance_km
    grid = PlanarGrid(240, 40, 50, edge='ring')
    cfg = PlanetConfig(seed=1855323404, **ringworld.settings({}))
    terrain = build(grid, cfg, np.random.default_rng(cfg.seed))
    distance = edge_distance_km(grid) - grid.cell_km / 2 - .04 * grid.height_km
    water = (distance >= 0) & (distance <= max(grid.cell_km, .02 * grid.height_km))
    assert water.any() and not terrain.land[water].any()
    assert np.allclose(terrain.elevation[[0, -1]], cfg.ring_rim_height_m)
    assert terrain.land[grid.h // 2].any()
    cfg.ring_rim_sea_percent = 0
    without_seas = build(grid, cfg, np.random.default_rng(cfg.seed))
    assert np.allclose(without_seas.elevation[[0, -1]], cfg.ring_rim_height_m)
    assert PlanetConfig().ring_rim_sea_percent == 0


def test_ring_export_splits_seam_continent_and_preserves_its_area_and_hole():
    from world.flat_library import _polygons, _ring_area
    grid = PlanarGrid(12, 8, 10, edge='ring')
    land = np.zeros((8, 12), dtype=bool)
    land[1:7, :4] = land[1:7, -3:] = True
    land[3:5, 1:3] = False
    parts = _polygons(land, grid)
    assert len(parts) == 2
    assert sorted(len(p) for p in parts) == [1, 2]
    assert sum(abs(_ring_area(p[0])) - sum(abs(_ring_area(h)) for h in p[1:]) for p in parts) == land.sum() * 100
    assert all(-60 <= x <= 60 and -40 <= y <= 40 for p in parts for ring in p for x, y in ring)


def test_authored_spin_and_light_models():
    grid = PlanarGrid(24, 4, 500, edge="ring")
    cfg = PlanetConfig(**ringworld.settings({"ring_light_source": "orbital", "ring_radius_km": 900,
                                            "ring_spin_hours": 48, "ring_physics_note": "Floor generators",
                                            "ring_screens": 9, "ring_daylight": .75}))
    spec = ringworld.properties(cfg)
    assert spec["radius_km"] == 900
    assert spec["rpm"] == pytest.approx(1 / 2880)
    assert spec["cycle_hours"] == 48
    assert spec["spin_gravity_ms2"] < .01 < spec["gravity_ms2"]
    assert spec["physics_note"] == "Floor generators"
    assert spec["daylight_fraction"] == .5 and ringworld.clock_offset(cfg, .25) == .25
    assert np.allclose(flat_sun.sunlight(grid, cfg).annual, ringworld.DEFAULT_ORBIT_WM2 * math.cos(math.pi / 4) / math.pi)
    setup = dict(grid=grid, cfg=cfg, day_hours=48, model="orbital")
    assert flat_almanac.sun_day(setup, 0, 0, 0)["daylight_hours"] == 24
    assert flat_almanac.light_at(setup, 0, 24).mean() == .5
    cfg.ring_light_source = "distributed"
    assert np.allclose(flat_sun.sunlight(grid, cfg).annual, ringworld.DEFAULT_ORBIT_WM2 * .75)
    assert ringworld.properties(cfg)["cycle_hours"] == 24


def test_globe_belt_orientation_and_independent_copy(tmp_path, monkeypatch):
    from world import paths
    from world.flat_tectonics import build
    root = tmp_path / "worlds"
    source = root / "globe"
    source.mkdir(parents=True)
    monkeypatch.setattr(paths, "worlds_root", lambda: root)
    # A latitude ramp has a flat equator and a pronounced polar crest.
    lat = 90 - (np.arange(180) + .5)
    elevation = np.broadcast_to(lat[:, None] * 10, (180, 360))
    longitude_wave = np.cos(np.radians(np.arange(360) + .5 - 180))
    np.savez_compressed(source / "world_data.npz", elevation=elevation + longitude_wave)
    (source / "world_config.json").write_text('{"world_shape":"globe"}')
    cfg = PlanetConfig(**ringworld.settings({"ring_globe": "globe", "ring_rim_height_m": 0,
                                            "ring_rim_sea_percent": 0}))
    grid = PlanarGrid(64, 8, 100, edge="ring")
    direct = ringworld.globe_belt(grid, cfg)
    assert np.ptp(direct, axis=1).max() < 2.1
    cfg.ring_node_deg = 90
    assert np.allclose(ringworld.globe_belt(grid, cfg), np.roll(direct, -grid.w // 4, axis=1))
    cfg.ring_node_deg = 0
    cfg.ring_inclination_deg = 90
    destination = tmp_path / "ring"
    destination.mkdir()
    tilted = ringworld.globe_belt(grid, cfg, destination)
    assert tilted.max() > 850 and tilted.min() < -850
    (source / "world_data.npz").unlink()
    assert np.allclose(build(grid, cfg, np.random.default_rng(12), destination=destination).elevation, tilted)
    with pytest.raises(ValueError):
        ringworld.globe_belt(grid, cfg)
    cfg.ring_globe = "../outside"
    with pytest.raises(ValueError):
        ringworld.globe_belt(grid, cfg, destination)


def test_rim_walls_hold_air_by_the_rotating_barometric_law():
    radius = 12000 / math.tau
    held = ringworld.air_retained(1500, 9.80665, radius, 288.15)
    scale = ringworld.scale_height_km(9.80665, 288.15)
    assert scale == pytest.approx(8.43, abs=0.01)
    # Walls far lower than the radius: the familiar 1 - exp(-h/H).
    assert held == pytest.approx(1 - math.exp(-1.5 / scale), rel=2e-3)
    assert held < 0.2
    assert ringworld.air_retained(ringworld.DEFAULT_RIM_M, 9.80665, radius, 313.15) > ringworld.AIR_HELD_WARNING
    # End walls as tall as the radius close a habitat cylinder.
    assert ringworld.air_retained(4000, 9.80665, 4.0, 288.15) == 1.0
    assert ringworld.air_retained(0, 9.80665, radius, 288.15) == 0.0
    # Warmer air and weaker gravity both stand taller and spill more.
    assert ringworld.air_retained(20000, 9.8, radius, 320) < ringworld.air_retained(20000, 9.8, radius, 260)
    assert ringworld.air_retained(20000, 5, radius, 288) < ringworld.air_retained(20000, 9.8, radius, 288)
    cfg = PlanetConfig(**ringworld.settings({}))
    assert cfg.ring_rim_height_m == ringworld.DEFAULT_RIM_M
    assert cfg.ring_transit_kmh == ringworld.DEFAULT_TRANSIT_KMH and cfg.ring_spill_mountains is False
    for bad in ({"ring_spill_mountains": "yes"}, {"ring_transit_kmh": -1}, {"ring_transit_kmh": True}):
        with pytest.raises(ValueError):
            ringworld.settings(bad)


def test_engineering_readout_materials_stability_and_gravity_with_height():
    cfg = PlanetConfig(**ringworld.settings({}))
    spec = ringworld.properties(cfg)
    out = ringworld.engineering(spec, 1500, 288.15, peak_m=6000, transit_kmh=600)
    assert out["air_warning"] and not out["closed_ends"]
    assert out["hoop_specific_strength_jkg"] == pytest.approx((spec["speed_kms"] * 1000) ** 2)
    assert out["material"] == "nanotubes" and [row["enough"] for row in out["materials"]] == [False] * 3 + [True]
    assert out["encircles_star"] and out["spin_axis_stable"] and not out["author_override"]
    assert out["peak_gravity_ms2"] == pytest.approx(cfg.gravity * (1 - 6 / spec["radius_km"]))
    change = out["transit_weight_change"]
    assert change["spinward"] > 0 > change["antispinward"] and change["spinward"] > -change["antispinward"]
    assert out["transit_hours_round"] == pytest.approx(20)
    small = PlanetConfig(**ringworld.settings({"flat_width_km": 8 * math.pi, "flat_height_km": 12,
                                               "ring_rim_height_m": 4000, "ring_light_source": "distributed"}))
    habitat = ringworld.engineering(ringworld.properties(small), 4000)
    assert habitat["closed_ends"] and habitat["air_retained"] == 1 and habitat["material"] == "steel"
    assert not habitat["encircles_star"] and not habitat["spin_axis_stable"]
    huge = ringworld.properties(PlanetConfig(**ringworld.settings({"flat_width_km": 40000, "flat_height_km": 8000})))
    assert ringworld.engineering(huge, 50000)["material"] == "beyond"
    override = PlanetConfig(**ringworld.settings({"ring_radius_km": 900, "ring_spin_hours": 48,
                                                  "ring_physics_note": "Floor generators"}))
    assert ringworld.engineering(ringworld.properties(override), 50000)["author_override"]
    assert ringworld.gravity_at(1000, 9.8, 1) == 0 and ringworld.gravity_at(0, 9.8, 1) == 9.8


def test_the_keel_is_carried_by_the_floors_hoop_tension():
    """v**2 for a bare floor; a keel adds its share of a 1 km structural floor."""
    speed = 4.37
    bare = (speed * 1000) ** 2
    assert ringworld.FLOOR_STRUCTURE_KM == 1.0
    assert ringworld.hoop_specific_strength(speed) == pytest.approx(bare)
    assert ringworld.hoop_specific_strength(speed, 0) == pytest.approx(bare)
    for keel in (0.5, 1.25, 8.0):
        assert ringworld.hoop_specific_strength(speed, keel) == pytest.approx(bare * (1 + keel))
    # A negative keel cannot add load.
    assert ringworld.hoop_specific_strength(speed, -3) == pytest.approx(bare)
    # The reading follows properties(): sparse without a keel, heavier with one.
    plain = ringworld.properties(PlanetConfig(**ringworld.settings({})))
    assert "keel_thickness_km" not in plain
    assert ringworld.engineering(plain, 1500)["hoop_specific_strength_jkg"] == pytest.approx(
        (plain["speed_kms"] * 1000) ** 2)
    keeled = ringworld.properties(PlanetConfig(**ringworld.settings({"ring_keel_thickness_km": 1.25})))
    out = ringworld.engineering(keeled, 1500)
    assert out["hoop_specific_strength_jkg"] == pytest.approx((keeled["speed_kms"] * 1000) ** 2 * 2.25)
    assert out["material"] == "nanotubes"
    heavier = ringworld.properties(PlanetConfig(**ringworld.settings({"ring_keel_thickness_km": 2.0})))
    assert ringworld.engineering(heavier, 1500)["material"] == "beyond"


def test_spill_mountains_are_optional_periodic_and_leave_default_rims_alone():
    from world.flat_tectonics import build
    grid = PlanarGrid(240, 40, 50, edge="ring")
    cfg = PlanetConfig(seed=1855323404, **ringworld.settings({}))
    plain = build(grid, cfg, np.random.default_rng(cfg.seed)).elevation
    cfg.ring_spill_mountains = True
    spilled = build(grid, cfg, np.random.default_rng(cfg.seed)).elevation
    assert np.array_equal(spilled[[0, -1]], plain[[0, -1]])
    foot = np.abs(np.abs(grid.y2d_km[:, 0]) - (grid.height_km / 2 - .04 * grid.height_km)) < 2 * grid.cell_km
    assert (spilled[foot] - plain[foot]).max() > 1000
    assert np.array_equal(spilled[grid.h // 2], plain[grid.h // 2])
    elevation = np.full((grid.h, grid.w), 100.0)
    noise = np.zeros_like(elevation)
    hills = ringworld.spill_mountains(grid, cfg, noise, elevation)
    assert 0 < hills.max() <= min(cfg.ring_rim_height_m / 3, cfg.max_orogeny_m)
    assert not hills[grid.h // 2].any()
    # The seam is no different from anywhere else.
    step = np.abs(np.diff(hills, axis=1)).max()
    assert np.abs(hills[:, 0] - hills[:, -1]).max() <= step + 1e-9


def test_spill_ranges_vary_and_fan_inland_with_open_sea_gaps():
    grid = PlanarGrid(720, 120, 20, edge="ring")
    cfg = PlanetConfig(seed=761, **ringworld.settings({}))
    land = np.full((grid.h, grid.w), 100.0)
    noise = np.zeros_like(land)
    hills = ringworld.spill_mountains(grid, cfg, noise, land)
    assert np.array_equal(hills, ringworld.spill_mountains(grid, cfg, noise, land))
    crest = hills[0]
    peaks = np.flatnonzero((crest > np.roll(crest, 1)) & (crest > np.roll(crest, -1)))
    gaps = np.diff(np.r_[peaks, peaks[0] + grid.w])
    assert gaps.max() - gaps.min() >= 3 and np.ptp(crest[peaks]) > 1000
    assert not np.array_equal(hills[0], hills[-1])
    inland = hills[round(grid.h * 0.08)]
    assert np.count_nonzero(inland) > np.count_nonzero(crest)
    assert 0 < np.max(inland) < np.max(crest)
    assert np.any((inland > 0) & (crest == 0))

    land[:, :120] = -1000
    land[:, -120:] = -1000
    gap = ringworld.spill_mountains(grid, cfg, noise, land)
    assert not gap[:, :100].any() and not gap[:, -100:].any()
    assert np.array_equal(gap[:, 130:-130], hills[:, 130:-130])


def test_rim_winds_drain_toward_the_middle_only_on_rings():
    from world.flat_climate import KATABATIC_DEPTH_MAX_M, MAX_WIND_MS, rim_wind_speed, rim_winds
    cfg = PlanetConfig(**ringworld.settings({"ring_rim_height_m": 3000}))
    belt = np.full(12, 15.0)
    ring = rim_winds(PlanarGrid(60, 20, 100, edge="ring"), cfg, belt)
    assert ring.shape == (12, 20, 60)
    assert (ring[:, :10] < 0).all() and (ring[:, 10:] > 0).all()
    assert abs(ring[0, 0, 0]) == pytest.approx(rim_wind_speed(3000, cfg.gravity, 15.0))
    assert abs(ring[0, 0, 0]) > abs(ring[0, 6, 0]) > abs(ring[0, 9, 0])
    assert np.allclose(ring, np.roll(ring, 7, axis=2))
    assert not rim_winds(PlanarGrid(60, 20, 100, edge="wrap"), cfg, belt).any()
    cfg.ring_rim_height_m = 0
    assert not rim_winds(PlanarGrid(60, 20, 100, edge="ring"), cfg, belt).any()
    # Taller and colder walls blow harder, up to the wind cap.
    assert rim_wind_speed(1500, 9.8, 15) < rim_wind_speed(15000, 9.8, 15) <= MAX_WIND_MS
    expected = math.sqrt(9.8 * KATABATIC_DEPTH_MAX_M * 6.5 * 11 / 288.15)
    assert rim_wind_speed(50000, 9.8, 15) == pytest.approx(min(expected, MAX_WIND_MS))


def test_rim_transit_runs_along_the_walls_only_on_rings(tmp_path):
    import json
    from world.travel_inputs import _rim_transit
    config = {"world_shape": "flat", "flat_edge": "ring", "flat_height_km": 2000, "ring_rim_sea_percent": 2}
    line, ferry, speed = ringworld.rim_transit_zones(config, (40, 100))
    assert speed == ringworld.DEFAULT_TRANSIT_KMH
    assert line[0].all() and line[-1].all()
    # Spokes cross the belt every 200 km (12,000 km in 100 columns: every second one).
    assert line[20].sum() == 50 and line[:, 0].all() and not line[5:-5, 1].any()
    assert (ferry[:, 1] >= line[:, 1]).all() and ferry[:, 1].sum() > line[:, 1].sum() and not ferry[20].any()
    assert ringworld.rim_transit_zones({**config, "ring_transit_kmh": 0}, (40, 100)) is None
    assert ringworld.rim_transit_zones({**config, "flat_edge": "wrap"}, (40, 100)) is None
    (tmp_path / "world_config.json").write_text(json.dumps(config))
    assert _rim_transit(str(tmp_path)) == ringworld.DEFAULT_TRANSIT_KMH
    (tmp_path / "world_config.json").write_text(json.dumps({**config, "flat_edge": "sea"}))
    assert not _rim_transit(str(tmp_path))


def test_ring_gravity_in_the_cell_reading_and_engineering_on_the_card(tmp_path):
    import json
    from world.cell_inspector import _ring_gravity
    from world.flat_library import _ring_engineering
    settings = ringworld.settings({})
    (tmp_path / "world_config.json").write_text(json.dumps({**settings, "world_shape": "flat"}))
    spec = ringworld.properties(PlanetConfig(**settings))
    assert _ring_gravity(str(tmp_path), 0) == pytest.approx(settings["gravity"], abs=1e-3)
    assert _ring_gravity(str(tmp_path), 9000) < _ring_gravity(str(tmp_path), 100)
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "world_config.json").write_text(json.dumps({"world_shape": "globe"}))
    assert _ring_gravity(str(tmp_path / "other"), 9000) is None
    # A ring whose fields are gone still reads its engineering at 15 °C.
    card = _ring_engineering(str(tmp_path), {**spec, "rim_height_m": 1500}, {})
    assert card["air_warning"] and card["transit_kmh"] == ringworld.DEFAULT_TRANSIT_KMH and "peak_m" not in card


def test_create_panel_physics_matches_the_server(tmp_path):
    import json
    from pathlib import Path
    from tests.node_helpers import run_node
    module = Path(__file__).resolve().parents[1] / "web" / "ringworld-create.js"
    cases = [(1909.86, 9.80665, 1500, 4.37, 0), (1909.86, 9.80665, 50000, 4.37, 1.25),
             (4.0, 9.8, 4000, .2, 0.4), (6366.2, 3.0, 20000, 4.3, 8.0)]
    script = f"""
      global.window = {{}};
      require({json.dumps(str(module))});
      const rows = {json.dumps(cases)}.map(([r, g, h, v, k]) => window.AtlasRingworldCreate.physics(
        {{radius_km: r, gravity: g, rim_m: h, speed_kms: v, keel_km: k}}));
      process.stdout.write(JSON.stringify(rows));
    """
    rows = run_node(script)
    for (radius, gravity, rim, speed, keel), row in zip(cases, rows):
        assert row["air_retained"] == pytest.approx(ringworld.air_retained(rim, gravity, radius, 288.15), rel=1e-9)
        assert row["scale_height_km"] == pytest.approx(ringworld.scale_height_km(gravity, 288.15))
        spec = {"radius_km": radius, "gravity_ms2": gravity, "speed_kms": speed, "width_km": 1,
                "light_source": "central", "spin_gravity_ms2": gravity, "circumference_km": 1,
                **({"keel_thickness_km": keel} if keel else {})}
        expected = ringworld.engineering(spec, rim)
        assert row["material"] == expected["material"]
        assert row["hoop_specific_strength_jkg"] == pytest.approx(expected["hoop_specific_strength_jkg"])


def test_rim_transit_going_is_the_authors_pace_on_the_line_and_a_walk_off_it():
    from types import SimpleNamespace
    from world.travel import mode_surface
    from world.travel_settings import MODES
    shape = (40, 100)
    land = np.zeros(shape, bool)
    land[10:30] = True
    zeros = np.zeros(shape)
    ground = SimpleNamespace(
        land=land, lakes=np.zeros(shape, bool), slope=zeros, rockiness=zeros, biome=np.zeros(shape, int),
        temperature=np.full(shape, 15.0), runoff=zeros, season="annual", road_code=np.full(shape, -1),
        config={"world_shape": "flat", "flat_edge": "ring", "flat_height_km": 2000, "flat_width_km": 12000,
                "ring_rim_sea_percent": 2, "ring_transit_kmh": 1200})
    surface = mode_surface(ground, "rim")
    pace = MODES["rim"]["speed_km_day"]
    # Twice the default's pace on the line, a walker's on land, a boat's on the rim seas.
    assert surface["cost"][0, 3] == pytest.approx(pace / (1200 * 24))
    assert surface["cost"][20, 3] >= pace / MODES["foot"]["speed_km_day"]
    assert surface["cost"][3, 3] == pytest.approx(pace / MODES["ship"]["speed_km_day"])
    assert surface["passable"][:, 0].all() and not surface["passable"][8, 3]
    # A journey may run the line at its own pace, held to the setting's range.
    from world.travel import rim_transit_pace
    assert mode_surface(ground, "rim", rim_kmh=300)["cost"][0, 3] == pytest.approx(pace / (300 * 24))
    assert mode_surface(ground, "rim", rim_kmh=300)["cost"][20, 3] == surface["cost"][20, 3]
    assert rim_transit_pace(1) == 10.0 and rim_transit_pace(1e9) == 20000.0
    with pytest.raises(ValueError):
        rim_transit_pace("fast")
    ground.config["flat_edge"] = "wrap"
    with pytest.raises(ValueError):
        mode_surface(ground, "rim")


def test_habitat_floor_rain_is_not_striped_by_its_tiny_cells():
    """A habitat cylinder's 70 m cells: its hills and sea breezes lift rain
    only over relief the moist air feels, so the floor's rain does not swing
    row by row as the rim wind crosses each bump (world/flat_climate.py
    LIFTING_RELIEF_KM). Sheets of usual size keep their ground as it is."""
    from world.flat_climate import LIFTING_RELIEF_KM, _felt_ground
    rng = np.random.default_rng(3)
    bumps = rng.normal(0, 200, (60, 120))
    fine = PlanarGrid(120, 60, 0.07, edge="ring")
    assert fine.cell_km < LIFTING_RELIEF_KM
    felt = _felt_ground(fine, bumps)
    assert np.abs(np.diff(felt, axis=0)).mean() < 0.2 * np.abs(np.diff(bumps, axis=0)).mean()
    usual = PlanarGrid(120, 60, 20.0, edge="ring")
    assert _felt_ground(usual, bumps) is bumps


def test_ring_almanac_reads_spin_rim_and_light(tmp_path):
    import json
    settings = ringworld.settings({})
    (tmp_path / "world_config.json").write_text(json.dumps({**settings, "world_shape": "flat"}))
    grid = PlanarGrid(120, 20, settings["flat_height_km"] / 20, edge="ring")
    setup = {"cfg": PlanetConfig(**settings), "grid": grid}
    spec = ringworld.properties(PlanetConfig(**settings))
    place = flat_almanac._ring_place(str(tmp_path), setup, 0.0, setup["grid"].height_km / 2 - 50)
    assert place["rim_km"] == pytest.approx(50, abs=0.1)
    assert place["rotation_hours"] == pytest.approx(spec["rotation_hours"], rel=1e-3)
    assert place["speed_kms"] == pytest.approx(spec["speed_kms"], rel=1e-3)
    assert place["daylight_percent"] == pytest.approx(100 * spec["daylight_fraction"], abs=0.5)
    assert flat_almanac._hours(0.5) == "30 min" and flat_almanac._hours(200) == "200 h"


def test_itinerary_legs_ride_the_journeys_own_rim_pace(monkeypatch):
    from world import travel
    seen = []

    def fake(world_dir, a, b, **kw):
        seen.append(kw.get("rim_kmh"))
        return {"journal": [{"day": 1, "until": 1, "text": ""}], "travel_days": 1.0, "distance_km": 10.0,
                "route": {"coordinates": [[0, 0], [1, 1]]}, "mode": kw.get("mode")}
    monkeypatch.setattr(travel, "solve_travel_route", fake)
    monkeypatch.setattr(travel, "departure_day_of_year", lambda *_a: (None, 360))
    try:
        travel.solve_itinerary("w", ["a", "b", "c"], [{"mode": "rim"}, {"mode": "foot"}], rim_kmh=900)
    except Exception:
        pass  # only the legs' requests are read here
    assert seen and seen[0] == 900



def test_a_transparent_field_round_trips_and_matches_zero_rim_terrain(tmp_path):
    from world.config import load_saved_config, write_world_config
    from world.flat_climate import rim_winds
    from world.flat_tectonics import build

    grid = PlanarGrid(120, 20, 100, edge="ring")
    params = {"ring_air_holder": "field", "ring_rim_height_m": 50000, "ring_spill_mountains": True}
    cfg = PlanetConfig(seed=761, **ringworld.settings(params))
    saved = write_world_config(tmp_path, cfg)
    restored, _report = load_saved_config(saved)
    assert restored.ring_air_holder == "field" and not restored.ring_spill_mountains
    plain = PlanetConfig(seed=761, **ringworld.settings({"ring_rim_height_m": 0}))
    a = build(grid, restored, np.random.default_rng(761))
    b = build(grid, plain, np.random.default_rng(761))
    assert np.array_equal(a.elevation, b.elevation)
    assert not rim_winds(grid, restored, np.full(12, 20.0)).any()
    spec = ringworld.properties(restored)
    assert spec["rim_height_m"] == 0
    facts = ringworld.engineering(spec, spec["rim_height_m"])
    assert facts["air_retained"] == 1 and not facts["air_warning"] and not facts["closed_ends"]
    with pytest.raises(ValueError):
        ringworld.settings({"ring_air_holder": "unknown"})


def _ring_land(grid, cfg, seed):
    from world.analysis import label_components
    from world.flat_tectonics import build
    terrain = build(grid, cfg, np.random.default_rng(seed))
    land = terrain.land & grid.inside
    _labels, components = label_components(grid, land, 0.0, describe=False)
    areas = [row["area_km2"] for row in components]
    total = sum(areas) or 1.0
    return land, [area / total for area in areas]


def test_ring_continents_scale_with_belt_length_not_one_blob_per_seed():
    from world.config import PlanetConfig
    from world.planar_grid import PlanarGrid
    cfg = PlanetConfig(seed=11, **ringworld.settings({}))
    short_grid = PlanarGrid(120, 20, 100, edge="ring")
    long_grid = PlanarGrid(300, 20, 100, edge="ring")
    assert ringworld.continent_count(short_grid, cfg) < ringworld.continent_count(long_grid, cfg)
    short = statistics.median(
        sum(share > 0.01 for share in _ring_land(short_grid, cfg, seed)[1])
        for seed in range(1, 6))
    long = statistics.median(
        sum(share > 0.01 for share in _ring_land(long_grid, cfg, seed)[1])
        for seed in range(1, 6))
    assert short < long
    assert long >= 4


@pytest.mark.parametrize("landform", ringworld.LANDFORMS)
def test_every_landform_gives_several_landmasses_and_different_seeds(landform):
    from world.config import PlanetConfig
    from world.planar_grid import PlanarGrid
    grid = PlanarGrid(300, 20, 100, edge="ring")
    counts, shares, masks = [], [], set()
    for seed in range(1, 7):
        cfg = PlanetConfig(seed=seed, **ringworld.settings({"ring_landform": landform}))
        land, share = _ring_land(grid, cfg, seed)
        counts.append(sum(value > 0.01 for value in share))
        shares.append(max(share))
        masks.add(land.tobytes())
    assert statistics.median(counts) >= 4
    assert statistics.median(shares) <= 0.5
    assert len(masks) == 6


def test_ring_landmasses_on_a_fixed_seed_stay_where_they_were():
    """Seed 7 on a 300 x 20 ring (30,000 x 2,000 km): a pinned regression."""
    from world.config import PlanetConfig
    from world.planar_grid import PlanarGrid
    grid = PlanarGrid(300, 20, 100, edge="ring")
    expected = {"continental": 9, "archipelago": 8, "spine": 8, "isles": 9, "belt": 7,
                "strait": 12, "braided": 9, "engineered": 8}
    for landform, count in expected.items():
        cfg = PlanetConfig(seed=7, **ringworld.settings({"ring_landform": landform}))
        _land, share = _ring_land(grid, cfg, 7)
        assert sum(value > 0.01 for value in share) == count, landform
        assert max(share) < 0.5


def test_island_metrics_wrap_the_cut_and_measure_individual_shores():
    from tools.ring_land_variety import coastline_geometry
    from world.analysis import label_components
    grid = PlanarGrid(64, 12, 10., edge="ring")
    floor = np.zeros((12, 64), dtype=bool)
    for x in (0, 12, 32):
        floor[4:8, x:x + 4] = True
    for shift in (0, -2):
        mask = np.roll(floor, shift, axis=1)
        _, pieces = label_components(grid, mask, 0., describe=False)
        result = coastline_geometry(grid, mask, pieces)
        assert result["island_area_ratio"] == 1
        assert result["island_outline_p2_area"] == result["outline_p2_area"] == 16
        nearest = np.array([120., 120., 200.])
        assert result["spacing_variance_km2"] == round(nearest.var(), 2)
        assert result["spacing_cv2"] == round(nearest.var() / nearest.mean() ** 2, 4)


def test_volcanic_island_ages_into_a_low_reef_on_its_submerged_bank():
    from world.ring_landforms import Province, _island
    grid = PlanarGrid(100, 60, 1., edge="ring")
    noise = np.zeros(grid.inside.shape)

    def feature(age, reef=False):
        fields = Province(np.full_like(noise, -3.), noise.copy(), noise.copy(), noise.copy())
        _island(grid, fields, noise, np.random.default_rng(1), (0., 0.), 12., 6., .6, age, reef)
        return fields

    young, old, reef = feature(0.), feature(1.), feature(1., True)
    assert young.uplift.max() > 2 * old.uplift.max() > 10 * reef.uplift.max()
    assert reef.crust[30, 50] < 0 < reef.crust.max()
    assert np.count_nonzero((reef.shelf == 1) & (reef.crust < 0)) > 20


@pytest.mark.parametrize("form", ["archipelago", "isles"])
def test_archipelagos_have_large_islands_among_small_islets(form):
    from tools.ring_land_variety import measure
    ratios = [measure((form, 12000, 2000, seed, 120))["island_area_ratio"]
              for seed in range(1, 7)]
    assert statistics.median(r for r in ratios if r is not None) > 4


@pytest.mark.parametrize("landform", ["continental", "many"])
def test_long_continental_belts_have_several_major_mainlands_clear_of_the_walls(landform):
    from world.analysis import CONTINENT_MIN_AREA_KM2, label_components
    from world.flat_tectonics import build
    # The coplanar preset's primary ring. Do not count the two dry rim walls.
    grid = PlanarGrid(220, 24, 100, edge="ring")
    counts = []
    for seed in range(1, 7):
        cfg = PlanetConfig(seed=seed, **ringworld.settings({"ring_landform": landform}))
        land = build(grid, cfg, np.random.default_rng(seed)).land
        floor = land & (ringworld.wall_profile(grid) == 0)
        _, rows = label_components(grid, floor, CONTINENT_MIN_AREA_KM2, describe=False)
        counts.append(len(rows))
    assert statistics.median(counts) >= 4, counts


def test_varied_candidates_validate_the_brief_and_return_exact_build_settings(monkeypatch):
    from studio_routes.flat_worlds import post_ringworld_candidate
    monkeypatch.setattr(ringworld, "candidate", lambda request: {"built": request["overrides"]})
    settings = {"ring_landform": "inland", "ring_sectors": 23, "ring_pattern_strength": 0.95,
                "target_land_fraction": 0.89, "flat_height_km": 1600}
    choices = []
    for seed in range(6):
        reply = post_ringworld_candidate({"seed": seed, "settings": settings, "vary_land": True})
        assert reply.status == 200
        values = reply.body["land_settings"]
        assert {key: reply.body["built"][key] for key in values} == values
        assert reply.body["built"]["flat_height_km"] == 1600
        built = generate_body({"kind": "ringworld", "settings": values})["overrides"]
        assert {key: built[key] for key in values} == values
        choices.append(values)
    for key in choices[0]:
        assert len({row[key] for row in choices}) > 1
    for brief, vary in ((settings, False), ({**settings, "ring_globe": "source"}, True)):
        reply = post_ringworld_candidate({"settings": brief, "seed": 6, "vary_land": vary})
        assert "land_settings" not in reply.body
        assert reply.body["built"]["ring_landform"] == "inland"
    assert post_ringworld_candidate({"settings": {"ring_sectors": 25}, "vary_land": True}).status == 400


def test_candidate_continent_count_joins_the_seam_and_leaves_out_walls_and_islands():
    from world.flat_world import label_landmasses
    grid = PlanarGrid(220, 20, 100, edge="ring")
    cfg = PlanetConfig(**ringworld.settings({}))
    land = ringworld.wall_profile(grid) > 0
    land[6:12, :20] = True
    land[6:12, -20:] = True
    land[8:10, 100:110] = True
    floor = ringworld.continent_floor(grid, cfg, land)
    _, saved = label_landmasses(grid, floor)
    assert [row["area_km2"] for row in saved] == [2.4e6, 200000]
    assert ringworld.land_summary(grid, land, cfg) == {"label": "Continental belt", "continents": 1}


def test_a_ring_saved_without_its_light_source_still_reads_its_engineering():
    # Rings built before the light source was recorded (a V14 Library card
    # raised KeyError, then the 404 answer failed too).
    spec = ringworld.properties(PlanetConfig(**ringworld.settings({})))
    for key in ("light_source", "spin_gravity_ms2"):
        spec.pop(key)
    out = ringworld.engineering(spec, 1500)
    assert out["encircles_star"] is True
