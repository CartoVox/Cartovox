import math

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
    patterns = []
    for landform in ringworld.LANDFORMS[1:]:
        cfg.ring_landform = landform
        field = ringworld.shape_continents(noise, grid, cfg, noise)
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
    assert np.allclose(flat_sun.sunlight(grid, cfg).annual, 700 * math.cos(math.pi / 4) / math.pi)
    setup = dict(grid=grid, cfg=cfg, day_hours=48, model="orbital")
    assert flat_almanac.sun_day(setup, 0, 0, 0)["daylight_hours"] == 24
    assert flat_almanac.light_at(setup, 0, 24).mean() == .5
    cfg.ring_light_source = "distributed"
    assert np.allclose(flat_sun.sunlight(grid, cfg).annual, 700 * .75)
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
