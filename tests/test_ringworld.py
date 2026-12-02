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
    assert generate_body({"detail": "full"})["tier"] == "sketch"
