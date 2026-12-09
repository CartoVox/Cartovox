"""A ring's model additions (RD13): the engineered landform, a whole globe
wrapped onto the belt, a globe's sea re-levelled to the land share, the
seam's place along the source and a central lamp moved along the spin axis.
Each must change the ring it is set on and leave every other ring as it was
(the defaults go through the code paths they always did)."""
import math

import numpy as np
import pytest

from world import flat_almanac, flat_sun, ringworld
from world.config import LIMITS, SETTING_CHOICES, PlanetConfig
from world.planar_grid import PlanarGrid

NEW = {"ring_globe_mode": "great_circle", "ring_globe_phase_deg": 0.0, "ring_globe_land_mode": "exact",
       "ring_lamp_offset_deg": 0.0, "ring_lamp_swing_deg": 0.0}


def _ring(**raw):
    return PlanetConfig(**ringworld.settings(raw))


def test_new_settings_default_to_the_old_ring_and_refuse_bad_values():
    out = ringworld.settings({})
    assert {key: out[key] for key in NEW} == NEW
    assert {key: getattr(PlanetConfig(), key) for key in NEW} == NEW
    assert ringworld.LANDFORMS == tuple(key for key, _ in SETTING_CHOICES["ring_landform"])
    assert "engineered" in ringworld.LANDFORMS
    assert LIMITS["ring_lamp_offset_deg"] == (-40.0, 40.0) and LIMITS["ring_lamp_swing_deg"] == (0.0, 40.0)
    good = ringworld.settings({"ring_landform": "engineered", "ring_globe_mode": "full_wrap",
                               "ring_globe_land_mode": "adjusted", "ring_globe_phase_deg": -90,
                               "ring_lamp_offset_deg": 12, "ring_lamp_swing_deg": 23.5})
    assert good["ring_globe_phase_deg"] == -90.0 and isinstance(good["ring_globe_phase_deg"], float)
    for bad in ({"ring_landform": "ecumenopolis"}, {"ring_globe_mode": "great circle"},
                {"ring_globe_land_mode": "fudged"}, {"ring_globe_phase_deg": 181},
                {"ring_globe_phase_deg": True}, {"ring_lamp_offset_deg": -41},
                {"ring_lamp_swing_deg": -1}, {"ring_lamp_swing_deg": float("nan")}):
        with pytest.raises(ValueError):
            ringworld.settings(bad)


def test_engineered_sectors_are_plates_parted_by_straight_lanes():
    from world.flat_tectonics import build
    grid = PlanarGrid(240, 40, 50, edge="ring")
    land = {}
    for form in ("continental", "engineered"):
        cfg = _ring(ring_landform=form, ring_sectors=4)
        cfg.seed = 4242
        land[form] = build(grid, cfg, np.random.default_rng(cfg.seed)).land
    phase = math.tau * ((4242 * 0.618033988749895) % 1)
    angle = math.tau * grid.x_km / grid.width_km
    along = 2 * np.abs(((4 * angle + phase) / math.tau) % 1.0 - 0.5)
    lanes, plates = along > 0.9, along < 0.5
    floor = slice(5, -5)
    engineered = land["engineered"][floor]
    # The lanes are sea right across the belt; the plates hold the land.
    assert engineered[:, lanes].mean() < 0.15 < 0.5 < engineered[:, plates].mean()
    assert engineered[:, lanes].mean() < land["continental"][floor][:, lanes].mean() - 0.15
    # Four lanes, so four plates, the seam included.
    assert ((np.diff(lanes.astype(int)) == 1).sum() + (lanes[0] and not lanes[-1])) == 4


def _globe(tmp_path, monkeypatch):
    from world import paths
    root = tmp_path / "worlds"
    (root / "globe").mkdir(parents=True)
    monkeypatch.setattr(paths, "worlds_root", lambda: root)
    lat = 90 - (np.arange(180) + .5)
    lon = np.arange(360) + .5 - 180
    # Latitude as height (m) plus a ripple that marks longitude.
    elevation = lat[:, None] * 10 + 50 * np.cos(np.radians(lon))[None, :]
    np.savez_compressed(root / "globe" / "world_data.npz", elevation=elevation.astype(np.float32))
    (root / "globe" / "world_config.json").write_text('{"world_shape":"globe"}')


def test_a_whole_globe_wraps_pole_to_rim_and_says_how_much_it_stretches(tmp_path, monkeypatch):
    _globe(tmp_path, monkeypatch)
    grid = PlanarGrid(72, 12, 100, edge="ring")
    circle = _ring(ring_globe="globe", ring_rim_height_m=0, ring_rim_sea_percent=0)
    whole = _ring(ring_globe="globe", ring_rim_height_m=0, ring_rim_sea_percent=0, ring_globe_mode="full_wrap")
    lon, lat = ringworld.globe_coordinates(grid, whole)
    assert np.degrees(lat).max() == pytest.approx(90 - 7.5) and np.degrees(lat).min() == pytest.approx(-90 + 7.5)
    assert np.degrees(np.ptp(lon[0])) == pytest.approx(360 - 5)
    belt, wrapped = ringworld.globe_belt(grid, circle), ringworld.globe_belt(grid, whole)
    # A great circle of a 7,200 km belt stays within 30 degrees of the
    # equator; the whole globe reaches toward both poles at the rims.
    assert np.abs(belt).max() < 310 + 50
    assert wrapped[0].mean() > 800 and wrapped[-1].mean() < -800
    assert ringworld.globe_stretch(7200, 1200) == 3.0
    assert ringworld.globe_stretch(12000, 6000) == 1.0


def test_the_seam_slides_along_the_source_in_both_placements(tmp_path, monkeypatch):
    _globe(tmp_path, monkeypatch)
    grid = PlanarGrid(64, 8, 100, edge="ring")
    for mode in ("great_circle", "full_wrap"):
        base = _ring(ring_globe="globe", ring_rim_height_m=0, ring_rim_sea_percent=0,
                     ring_globe_mode=mode, ring_inclination_deg=40)
        turned = _ring(ring_globe="globe", ring_rim_height_m=0, ring_rim_sea_percent=0,
                       ring_globe_mode=mode, ring_inclination_deg=40, ring_globe_phase_deg=90)
        assert np.allclose(ringworld.globe_belt(grid, turned),
                           np.roll(ringworld.globe_belt(grid, base), -grid.w // 4, axis=1), atol=1e-3)


def test_an_adjusted_sea_gives_the_floor_its_land_share(tmp_path, monkeypatch):
    _globe(tmp_path, monkeypatch)
    grid = PlanarGrid(72, 24, 100, edge="ring")
    exact = _ring(ring_globe="globe", ring_globe_mode="full_wrap")
    floor = grid.inside & (ringworld.wall_profile(grid) == 0)
    own = (ringworld.globe_belt(grid, exact)[floor] > 0).mean()
    for share in (0.2, 0.8):
        cfg = _ring(ring_globe="globe", ring_globe_mode="full_wrap", ring_globe_land_mode="adjusted",
                    target_land_fraction=share)
        assert (ringworld.globe_belt(grid, cfg)[floor] > 0).mean() == pytest.approx(share, abs=0.02)
        assert abs(own - share) > 0.1


def test_a_lamp_moved_along_the_axis_moves_the_bright_strip_and_swings_it_yearly():
    grid = PlanarGrid(60, 20, 100, edge="ring")  # 6,000 km round, 2,000 km wide
    sheet = dict(flat_width_km=6000, flat_height_km=2000)
    north, south = 1, grid.h - 2
    assert grid.y_km[north] > 0 > grid.y_km[south]
    still = flat_sun.sunlight(grid, _ring(**sheet))
    assert not still.swing.any()
    offset = flat_sun.sunlight(grid, _ring(**sheet, ring_lamp_offset_deg=15))
    assert not offset.swing.any()
    assert offset.annual[north, 0] > still.annual[north, 0] and offset.annual[south, 0] < still.annual[south, 0]
    # The floor straight beneath the lamp is lit at normal incidence.
    radius = 6000 / math.tau
    beneath = radius * math.tan(math.radians(15))
    row = int(np.argmin(np.abs(grid.y_km - beneath)))
    assert offset.annual[:, 0].argmax() == row
    swing = flat_sun.sunlight(grid, _ring(**sheet, ring_lamp_swing_deg=20))
    assert swing.swing[north, 0] > 50 and swing.swing[south, 0] > 50
    # The bob is symmetric: the year's light is the same at both rims, and
    # the north is brightest when the south is darkest.
    assert swing.annual[north, 0] == pytest.approx(swing.annual[south, 0])
    assert swing.monthly[:, north, 0].argmax() == swing.monthly[:, south, 0].argmin()
    # A distant sun or lamps along the floor have no place on the axis.
    for source in ("orbital", "distributed"):
        moved = _ring(ring_light_source=source, ring_lamp_offset_deg=15, ring_lamp_swing_deg=20)
        plain = _ring(ring_light_source=source)
        assert np.array_equal(flat_sun.sunlight(grid, moved).monthly, flat_sun.sunlight(grid, plain).monthly)


def test_the_almanac_follows_the_lamp():
    grid = PlanarGrid(24, 4, 500, edge="ring")
    cfg = _ring(ring_lamp_offset_deg=10, ring_lamp_swing_deg=5)
    setup = dict(grid=grid, cfg=cfg, day_hours=24, model="central")
    radius = 12000 / math.tau
    spring = flat_almanac.sun_day(setup, 0, 0, 0.0)
    summer = flat_almanac.sun_day(setup, 0, 0, math.pi / 2)
    assert spring["declination_deg"] == 10 and summer["declination_deg"] == 15
    assert summer["noon_altitude_deg"] == pytest.approx(75, abs=0.05)
    overhead = flat_almanac.sun_day(setup, 0, radius * math.tan(math.radians(15)), math.pi / 2)
    assert overhead["noon_altitude_deg"] == 90
    plain = dict(setup, cfg=_ring())
    assert flat_almanac.sun_day(plain, 0, 0, 1.0)["declination_deg"] is None


@pytest.fixture(scope="module")
def belt():
    """A small default ring's ground, built once: its climate is then run
    under each lamp (world/flat_climate.py RING_ALBEDO_PASSES)."""
    from world.flat_tectonics import build
    from world.planar_grid import planar_grid_for
    cfg = _ring()
    cfg.width, cfg.height, cfg.seed = 128, 64, 7
    grid = planar_grid_for(cfg)
    tec = build(grid, cfg, np.random.default_rng(cfg.seed))
    floor = grid.inside & (ringworld.wall_profile(grid) == 0)

    def climate(**raw):
        from world import flat_climate
        lit = _ring(**raw)
        lit.width, lit.height, lit.seed = cfg.width, cfg.height, cfg.seed
        clim = flat_climate.simulate(grid, lit, flat_sun.sunlight(grid, lit), tec.elevation, tec.land)
        t = clim.temperature_c
        rows = np.array([t[r][floor[r]].mean() for r in range(grid.h) if floor[r].any()])
        return float(t[floor].mean()), float((t[floor] < 0).mean()), rows
    return climate


def test_a_default_ring_stays_habitable_when_its_lamp_is_dimmed_or_moved(belt):
    """The belt is nearly one temperature rim to rim, so it froze all at once:
    4 % less light took a 700 W/m2 ring from +4 °C to -34 °C. The default
    lamp now keeps the belt temperate across +-10 % and with the lamp moved
    20 degrees off the plane or swinging 20 degrees a year."""
    lamp = ringworld.DEFAULT_LAMP_WM2
    plain, plain_ice, plain_rows = belt()
    assert 15 < plain < 30 and plain_ice < 0.01 and np.ptp(plain_rows) < 5
    for scale in (0.9, 1.1):
        mean, ice, _rows = belt(stellar_irradiance_wm2=lamp * scale)
        assert 5 < mean < 40 and ice < 0.05
    # Dimming is gradual: about 1.5 °C per 10 W/m2, no step.
    means = [belt(stellar_irradiance_wm2=lamp * s)[0] for s in (0.9, 0.95, 1.0)]
    assert 0 < means[1] - means[0] < 12 and 0 < means[2] - means[1] < 12
    offset, offset_ice, rows = belt(ring_lamp_offset_deg=20)
    assert 0 < offset < plain and offset_ice < 0.4
    # The lit rim stays warm and the far one cools: a contrast, not a freeze.
    assert rows[0] > rows[-1] + 8 and rows[0] > 5
    swing, swing_ice, _rows = belt(ring_lamp_swing_deg=20)
    assert 5 < swing < plain and swing_ice < 0.05


def test_a_much_dimmer_lamp_still_freezes_the_belt(belt):
    """A snowball is still the belt's fate under a weak lamp; the warm state
    is found whenever there is one, not given everywhere."""
    mean, ice, rows = belt(stellar_irradiance_wm2=ringworld.DEFAULT_LAMP_WM2 * 0.7)
    assert mean < -20 and ice == 1 and rows.max() < -15


def test_a_belt_with_a_warm_state_is_found_in_it(belt):
    """At 685 W/m2 the belt has a stable state a little above freezing. The
    albedo passes used to start from each cell's own equilibrium, which ices
    the dim rims, and three passes walked the belt most of the way to a
    snowball (-11 °C); starting ice-free with the heat carried, and passing
    until the ice settles, finds the warm state."""
    mean, ice, _rows = belt(stellar_irradiance_wm2=685)
    assert mean > 0 and ice < 0.3


def test_a_ring_round_its_star_sits_well_above_its_snowball(belt):
    """A ring lit by its star got Earth's 1361 W/m2, but its floor catches
    cos(45°) / pi of the starlight (a globe a quarter): 306 W/m2, 5 % above
    the belt's snowball near 290, so a few per cent less light froze it. A
    new orbital ring sits where its floor gets Earth's 340 W/m2, and keeps a
    warm belt with 10 % less light."""
    cfg = _ring(ring_light_source="orbital")
    assert cfg.stellar_irradiance_wm2 == ringworld.DEFAULT_ORBIT_WM2 == 1512
    assert ringworld.floor_sunlight_wm2(cfg) == pytest.approx(ringworld.EARTH_WM2 / 4, abs=0.5)
    line = ringworld.snowball_floor_wm2(cfg)
    assert ringworld.floor_sunlight_wm2(cfg) >= 1.10 * line
    earth = _ring(ring_light_source="orbital", stellar_irradiance_wm2=ringworld.EARTH_WM2)
    assert ringworld.floor_sunlight_wm2(earth) < 1.06 * line
    mean, ice, _rows = belt(ring_light_source="orbital")
    assert 10 < mean < 25 and ice < 0.05
    # The cliff is more than 10 % below the default: still warm at 1/1.1 of
    # its light, a snowball at 0.8 of it.
    mean, ice, _rows = belt(ring_light_source="orbital", stellar_irradiance_wm2=ringworld.DEFAULT_ORBIT_WM2 / 1.10)
    assert mean > 0 and ice < 0.5
    mean, ice, _rows = belt(ring_light_source="orbital", stellar_irradiance_wm2=ringworld.DEFAULT_ORBIT_WM2 * 0.8)
    assert mean < -20 and ice == 1


def test_the_snowball_line_is_where_the_belt_freezes(belt):
    """Each light's belt freezes within a few per cent above the line the
    Create page warns by: the cliff is the line, not a lamp's quirk."""
    line = ringworld.snowball_floor_wm2(_ring())
    for source, raw in (("central", {}), ("orbital", {}), ("distributed", {})):
        cfg = _ring(ring_light_source=source, **raw)
        above = cfg.stellar_irradiance_wm2 * line * 1.04 / ringworld.floor_sunlight_wm2(cfg)
        below = cfg.stellar_irradiance_wm2 * line * 0.99 / ringworld.floor_sunlight_wm2(cfg)
        assert belt(ring_light_source=source, stellar_irradiance_wm2=above)[0] > -5, source
        assert belt(ring_light_source=source, stellar_irradiance_wm2=below)[0] < -20, source


def test_create_presets_and_its_orbit_match_the_model():
    """The Create page reckons the floor's light and the snowball line as
    world/ringworld.py does, and none of its belt presets is near the line."""
    import re
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "web" / "ringworld-create.js").read_text(encoding="utf-8")
    assert f"const DEFAULT_ORBIT_WM2 = {ringworld.DEFAULT_ORBIT_WM2};" in source
    assert f"const NEAR_SNOWBALL_SHARE = {ringworld.NEAR_SNOWBALL_SHARE:g};" in source
    from world.flat_climate import ALBEDO, OLR_A, OLR_B
    assert f"const snowballFloor = greenhouse => ({OLR_A:g} - {OLR_B:g} * greenhouse) / (1 - {ALBEDO:g});" in source
    assert ringworld.snowball_floor_wm2(_ring()) == pytest.approx(OLR_A / (1 - ALBEDO))
    block = source[source.index("const recipes = {"):source.index("};", source.index("const recipes = {"))]
    presets = re.findall(r"(\w+): \{[^}]*ring_daylight: '([\d.]+)',\s*ring_screens: \d+, stellar_irradiance_wm2: (\d+)\}", block)
    assert len(presets) == 5
    line = ringworld.snowball_floor_wm2(_ring())
    for name, daylight, flux in presets:
        cfg = _ring(ring_daylight=float(daylight), stellar_irradiance_wm2=float(flux))
        assert ringworld.floor_sunlight_wm2(cfg) >= (1 + ringworld.NEAR_SNOWBALL_SHARE) * line, name


@pytest.mark.parametrize('edge', ['shelves', 'spillways'])
def test_rim_shores_shape_and_drain_into_open_water(edge):
    from world.flat_hydrology import flood

    grid = PlanarGrid(400, 100, 20, edge='ring')
    ground = np.full((grid.h, grid.w), 1000.0)
    cfg = _ring(ring_edge_treatment=edge, ring_rim_sea_percent=0)
    z = ringworld.finish_rims(grid, cfg, ground, np.zeros_like(ground))
    land = z > 0
    assert np.all(z[[0, -1]] == cfg.ring_rim_height_m)
    assert np.array_equal(z[12:-12], ground[12:-12])
    if edge == 'shelves':
        assert np.all(z[4] == -60) and np.all(np.diff(z[4:13], axis=0) > 0)
        assert np.array_equal(z, z[::-1])
    else:
        assert np.sum(land[4] != np.roll(land[4], 1)) == 2 * cfg.ring_sectors
        assert np.allclose(z, np.roll(z, grid.w // cfg.ring_sectors, axis=1), rtol=0, atol=1e-9)
        assert not np.array_equal(land[4], land[-5])

    # Follow an inland cell down the centre of a chute (or down the shelf).
    # Its outlet touches rim water without crossing or cutting the wall.
    col = z[4].argmin()
    down, _filled = flood(grid, z, land)
    cell = 11 * grid.w + col
    while down.flat[cell] >= 0:
        other = down.flat[cell]
        assert z.flat[other] < z.flat[cell]
        cell = other
    row, col = divmod(cell, grid.w)
    assert 4 < row <= 11 and not land[row - 1, col]

    cfg.ring_rim_sea_percent = 3
    water = ringworld.finish_rims(grid, cfg, ground, np.zeros_like(ground))
    assert np.all(water[4:8] < 0)
    cfg.ring_spill_mountains = True
    fans = ringworld.finish_rims(grid, cfg, ground, np.zeros_like(ground))
    assert np.any(fans[4:8] > 0) and np.any(fans[4:8] < 0)


@pytest.mark.parametrize(('age', 'factor'), [('none', 1), ('weathered', .9), ('ancient', .7)])
def test_terraces_transit_drainage_winds_and_air_use_the_built_wall(age, factor):
    from world.flat_climate import rim_winds, rim_wind_speed

    grid = PlanarGrid(400, 100, 20, edge='ring')
    params = dict(ring_air_holder='terraces', ring_rim_height_m=8000, ring_wall_wear=age,
                  flat_height_km=grid.height_km, flat_width_km=grid.width_km)
    cfg = _ring(**params)
    base = np.full((grid.h, grid.w), -200.0)
    z = ringworld.finish_rims(grid, cfg, base, np.zeros_like(base))
    crest = 8000 * factor
    assert z[:8, 0].tolist() == [crest * step / 4 for step in (4, 4, 3, 3, 2, 2, 1, 1)]
    assert np.array_equal(z, z[::-1])
    line, ferry, _pace = ringworld.rim_transit_zones(ringworld.settings(params), base.shape)
    assert np.array_equal(line[:, 1], z[:, 1] > 0)
    assert ferry[8, 1] and not line[8, 1]
    winds = rim_winds(grid, cfg, np.full(12, 15.))
    assert np.allclose(winds[0, :8], -rim_wind_speed(crest, cfg.gravity, 15.))
    assert np.allclose(winds[:, :8], -winds[:, -8:])
    spec = ringworld.properties(cfg)
    assert spec['rim_height_m'] == crest
    assert ringworld.engineering(spec, crest)['air_retained'] == pytest.approx(
        ringworld.air_retained(crest, cfg.gravity, spec['radius_km'], ringworld.NOMINAL_SURFACE_K))


def test_roof_seals_low_walls_and_optional_choices_stay_sparse(tmp_path):
    from world.config import write_world_config, load_saved_config

    plain = write_world_config(tmp_path, _ring())
    assert 'ring_wall_wear' not in plain and 'ring_edge_treatment' not in plain
    cfg, report = load_saved_config(plain)
    assert report['is_current'] and cfg.ring_wall_wear == 'none'
    params = dict(ring_air_holder='dome', ring_rim_height_m=800,
                  ring_edge_treatment='spillways', ring_wall_wear='ancient', ring_spill_mountains=True)
    restored, report = load_saved_config(write_world_config(tmp_path, _ring(**params)))
    assert report['is_current'] and all(getattr(restored, k) == v for k, v in params.items())
    spec = ringworld.properties(restored)
    facts = ringworld.engineering(spec, spec['rim_height_m'])
    assert spec['rim_height_m'] == 560
    assert facts['closed_ends'] and facts['air_retained'] == 1 and not facts['air_warning']
    for key in ('ring_air_holder', 'ring_edge_treatment', 'ring_wall_wear'):
        with pytest.raises(ValueError):
            ringworld.settings({key: 'unrecognised'})


def test_keel_is_a_sparse_section_dimension_carried_in_the_hoop_reading(tmp_path):
    from studio_routes.flat_worlds import generate_body
    from world.config import LIMITS, load_saved_config, write_world_config

    key = 'ring_keel_thickness_km'
    for value in (None, True, '1', -1, float('nan'), float('inf'), LIMITS[key][1] + 1):
        with pytest.raises(ValueError):
            generate_body(dict(kind='ringworld', settings={key: value}))
    assert key not in generate_body(dict(kind='ringworld', settings={key: 0}))['overrides']
    request = generate_body(dict(kind='ringworld', settings={key: 1.25}))
    assert request['overrides'][key] == 1.25
    plain = write_world_config(tmp_path, _ring())
    assert key not in plain
    cfg, report = load_saved_config(plain)
    assert report['is_current'] and cfg.ring_keel_thickness_km == 0
    bare_spec = ringworld.properties(cfg)
    assert 'keel_thickness_km' not in bare_spec
    with_keel = write_world_config(tmp_path, _ring(**{key: request['overrides'][key]}))
    restored, report = load_saved_config(with_keel)
    assert report['is_current'] and restored.ring_keel_thickness_km == 1.25
    keel_spec = ringworld.properties(restored)
    assert keel_spec == dict(bare_spec, keel_thickness_km=1.25)
    bare = ringworld.engineering(bare_spec, bare_spec['rim_height_m'])
    keeled = ringworld.engineering(keel_spec, keel_spec['rim_height_m'])
    assert keeled['hoop_specific_strength_jkg'] == pytest.approx(bare['hoop_specific_strength_jkg'] * 2.25)
    assert keeled['air_retained'] == bare['air_retained']
