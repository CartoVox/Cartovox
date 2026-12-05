"""Maps of the world's moons and planets (world/body_maps.py)."""
import json
import math
import os

import numpy as np
import pytest

from world import body_maps as bm
from world.orbit import EARTH_RADIUS_KM, LUNAR_MASS_EARTH


def _body(name, radius_km, mass_earth, distance_au, albedo, *, host=None, orbit_km=0.0,
          eccentricity=bm.DAMPED_E, role='planet', locked=False):
    """A body as the catalogue describes it, its tidal heat worked out the
    same way."""
    row = {'id': name, 'name': name, 'role': role, 'radius_km': radius_km, 'mass_earth': mass_earth,
           'albedo': albedo, 'locked': locked}
    if host:
        period = bm._period_days(host['mass_earth'], mass_earth, orbit_km)
        row.update(host=host, orbit_km=orbit_km, period_days=period, eccentricity=eccentricity,
                   tidal_heat_wm2=bm.tidal_heat_wm2(host['mass_earth'], radius_km, orbit_km,
                                                    eccentricity, period))
    return bm._physics(row, insolation=1.0 / distance_au ** 2, distance_au=distance_au)


JUPITER = {'name': 'Jupiter', 'mass_earth': 317.8, 'radius_km': 71492.0}
SATURN = {'name': 'Saturn', 'mass_earth': 95.2, 'radius_km': 58232.0}
NEPTUNE = {'name': 'Neptune', 'mass_earth': 17.1, 'radius_km': 24764.0}
EARTH = {'name': 'Earth', 'mass_earth': 1.0, 'radius_km': 6371.0}


@pytest.mark.parametrize('body, expected', [
    (_body('Moon', 1737.4, 0.0123, 1.0, 0.12, host=EARTH, orbit_km=384400, role='moon'), 'airless'),
    (_body('Mercury', 2439.7, 0.0553, 0.387, 0.09), 'airless'),
    (_body('Mars', 3389.5, 0.107, 1.524, 0.25), 'desert'),
    (_body('Venus', 6051.8, 0.815, 0.723, 0.76), 'cloudy'),
    (_body('Earth', 6371.0, 1.0, 1.0, 0.3), 'temperate'),
    (_body('Io', 1821.6, 0.015, 5.2, 0.63, host=JUPITER, orbit_km=421700, eccentricity=bm.RESONANT_E,
           role='moon'), 'volcanic'),
    (_body('Europa', 1560.8, 0.008, 5.2, 0.67, host=JUPITER, orbit_km=671034, eccentricity=bm.RESONANT_E,
           role='moon'), 'icy'),
    (_body('Callisto', 2410.3, 0.018, 5.2, 0.22, host=JUPITER, orbit_km=1882700, role='moon'), 'icy'),
    (_body('Titan', 2574.7, 0.0225, 9.58, 0.22, host=SATURN, orbit_km=1221870, role='moon'), 'cloudy'),
    (_body('Triton', 1353.4, 0.00359, 30.1, 0.76, host=NEPTUNE, orbit_km=354759, role='moon'), 'icy'),
    (_body('Jupiter', 69911.0, 317.8, 5.2, 0.34), 'giant'),
    (_body('Neptune', 24622.0, 17.1, 30.1, 0.29), 'giant'),
])
def test_the_type_comes_from_the_physics(body, expected):
    assert bm.auto_type(body) == expected


def test_io_is_hot_and_europa_is_only_warm():
    io = _body('Io', 1821.6, 0.015, 5.2, 0.63, host=JUPITER, orbit_km=421700,
               eccentricity=bm.RESONANT_E, role='moon')
    europa = _body('Europa', 1560.8, 0.008, 5.2, 0.67, host=JUPITER, orbit_km=671034,
                   eccentricity=bm.RESONANT_E, role='moon')
    assert io['tidal_heat_wm2'] > bm.VOLCANIC_HEAT
    assert bm.ACTIVE_ICE_HEAT < europa['tidal_heat_wm2'] < bm.VOLCANIC_HEAT


def test_giant_classes_and_bands():
    jupiter = _body('Jupiter', 69911.0, 317.8, 5.2, 0.34)
    neptune = _body('Neptune', 24622.0, 17.1, 30.1, 0.29)
    assert bm.giant_class(jupiter) == ('gas', 'ammonia')
    assert bm.giant_class(neptune)[0] == 'ice'
    # Jupiter's six jets each side, Neptune's two (Rhines scale).
    assert bm.giant_bands(9.925, 69911.0, 'gas') == 6
    assert bm.giant_bands(16.1, 24622.0, 'ice') == 2


def test_the_moon_is_locked_and_a_far_small_moon_is_not():
    assert bm.lock_time_gyr(1.0, 0.0123, 1737.4, 384400.0) < bm.SYSTEM_AGE_GYR
    assert bm.lock_time_gyr(1.0, 1e-6, 50.0, 5e6) > bm.SYSTEM_AGE_GYR


def test_crater_size_frequency_follows_the_power_law():
    sphere = bm.Sphere(1737.4)
    craters = bm.crater_population(np.random.default_rng(7), sphere, age_gyr=4.4)
    smallest = float(craters['diameter'].min())
    assert len(craters['diameter']) > 1500
    assert abs(bm.measured_slope(craters['diameter'], smallest) - bm.SFD_SLOPE) < 0.12
    # Saturated: as many 20 km craters per area as Head et al. counted on the Moon.
    area = 4 * math.pi * 1737.4 ** 2
    assert bm.crater_density(4.4) * area * 20.0 ** -2 == pytest.approx(5185, rel=0.01)
    # A younger surface has fewer, by Neukum's chronology.
    assert bm.crater_density(3.5) < 0.2 * bm.crater_density(4.4)


def test_crater_morphology_steps_with_gravity():
    moon = bm.transition_km(1.62)
    assert 15.0 < moon < 21.0
    assert bm.transition_km(3.7) < moon / 2
    assert bm.transition_km(1.43, icy=True) < 5.0
    assert [bm.morphology(d, moon) for d in (10, 60, 250, 900)] == [
        'simple', 'central_peak', 'peak_ring', 'multi_ring']
    morph, depth, rim = bm.crater_shape(10.0, moon, 1.62)
    assert morph == 'simple' and depth == pytest.approx(2000.0) and rim < depth


@pytest.fixture
def world(tmp_path):
    from test_weather_year import build_world
    build_world(str(tmp_path))
    setup = {'moons': [{'name': 'Lantern', 'mass_lunar': 1.0, 'radius_km': 1737.0,
                        'distance_km': 380000.0, 'inclination_deg': 5.0, 'node_deg': 0.0,
                        'phase_deg': 0.0, 'albedo': 0.12}],
             'planets': [{'name': 'Ochre', 'radius_earth': 0.53, 'distance_au': 1.52,
                          'phase_deg': 0.0, 'albedo': 0.25}]}
    (tmp_path / 'sky_scenario.json').write_text(json.dumps(setup))
    return str(tmp_path)


def test_the_catalogue_lists_every_body(world):
    listed = bm.body_list(world)['bodies']
    ids = [row['id'] for row in listed]
    assert 'moon-1' in ids and 'planet-1' in ids
    planet = next(row for row in listed if row['id'] == 'planet-1')
    assert planet['auto_type'] == 'desert' and planet['role'] == 'planet'


def test_generation_is_deterministic_and_the_seed_rerolls(world):
    cfg, bodies = bm.catalogue(world)
    body = next(row for row in bodies if row['id'] == 'planet-1')
    first = bm.generate(world, cfg, body, {})
    again = bm.generate(world, cfg, body, {})
    assert np.array_equal(first['colour'], again['colour'])
    assert np.array_equal(first['height'], again['height'])
    assert first['features'] == again['features']
    other = bm.generate(world, cfg, body, {'seed': 5})
    assert not np.array_equal(first['height'], other['height'])
    assert all(row.get('name') for row in first['features'])


def test_near_side_maria_face_the_world(world):
    cfg, bodies = bm.catalogue(world)
    moon = next(row for row in bodies if row['id'] == 'moon-1')
    assert moon['locked'] and bm.auto_type(moon) == 'airless'
    gathered = bm.generate(world, cfg, moon, {})
    assert gathered['centre'] == (0.0, 0.0)
    facts = gathered['facts']
    assert facts['near_side'] and facts['mare_share'] == pytest.approx(bm.MARE_SHARE, abs=0.03)
    assert facts['near_mare_share'] > 2.5 * facts['far_mare_share']
    even = bm.generate(world, cfg, moon, {'near_side': False})['facts']
    assert not even['near_side']
    assert even['near_mare_share'] < 2.0 * max(even['far_mare_share'], 1e-6)


def test_the_route_caches_and_an_edited_moon_draws_again(world):
    from studio_routes.observatory import get_body_map_file, get_body_maps, patch_body_maps
    listed = get_body_maps('w', world, {}, {})
    assert listed.status == 200 and listed.body['bodies']
    first = get_body_maps('w', world, {'body': ['moon-1']}, {})
    assert first.status == 200
    assert first.body['type'] == 'airless' and first.body['why']
    assert 'i18n' in first.body
    meta = os.path.join(world, bm.CACHE_DIR, 'moon-1', 'meta.json')
    stamp = os.stat(meta).st_mtime_ns
    again = get_body_maps('w', world, {'body': ['moon-1']}, {})
    assert again.body['revision'] == first.body['revision'] and os.stat(meta).st_mtime_ns == stamp
    # Editing the moon in the sky setup draws its map again.
    path = os.path.join(world, 'sky_scenario.json')
    setup = json.load(open(path))
    setup['moons'][0]['radius_km'] = 900.0
    with open(path, 'w') as handle:
        json.dump(setup, handle)
    edited = get_body_maps('w', world, {'body': ['moon-1']}, {})
    assert edited.body['revision'] != first.body['revision']
    # The author's choices are kept and draw it again too.
    chosen = patch_body_maps('w', world, {'body': 'moon-1', 'choices': {'type': 'icy', 'seed': 3}}, {})
    assert chosen.status == 200 and chosen.body['type'] == 'icy'
    assert json.load(open(os.path.join(world, bm.FILE)))['bodies']['moon-1'] == {'type': 'icy', 'seed': 3}
    assert patch_body_maps('w', world, {'body': 'moon-1', 'choices': {'type': 'lava'}}, {}).status == 400
    assert patch_body_maps('w', world, {'body': 'moon-9', 'choices': {}}, {}).status == 404
    picture = get_body_map_file('w', world, {'body': ['moon-1'], 'what': ['map']}, {})
    assert picture.body[:8] == b'\x89PNG\r\n\x1a\n'
    shapes = get_body_map_file('w', world, {'body': ['moon-1'], 'what': ['geojson'], 'download': ['1']}, {})
    assert json.loads(shapes.body)['type'] == 'FeatureCollection'
    assert shapes.download_name.endswith('.geojson')
    assert b'<svg' in get_body_map_file('w', world, {'body': ['moon-1'], 'what': ['svg']}, {}).body
    assert get_body_map_file('w', world, {'body': ['moon-1'], 'what': ['radar']}, {}).status == 404


def test_a_moon_world_can_map_its_giant(world):
    from world.exomoon import derived_fields
    path = os.path.join(world, 'world_config.json')
    saved = json.load(open(path))
    saved.update(exomoon_enabled=True, exomoon_distance_km=900000.0, exomoon_eccentricity=0.02)
    saved.update(derived_fields(saved))
    with open(path, 'w') as handle:
        json.dump(saved, handle)
    listed = {row['id']: row for row in bm.body_list(world)['bodies']}
    assert listed['host']['auto_type'] == 'giant' and listed['host']['role'] == 'host'


def test_the_files_are_registered():
    from world.manifest import AUTHORITATIVE_FILES
    from world.precommit_hold import NOT_RESTORED
    from world.storage import AUTHORED_FILES, classify_path
    assert bm.FILE in AUTHORITATIVE_FILES and bm.FILE in NOT_RESTORED and bm.FILE in AUTHORED_FILES
    assert classify_path(f'{bm.CACHE_DIR}/moon/map.png') == 'derived_cache'


def test_choices_are_checked():
    assert bm.clean_choices({'type': 'auto', 'mare_share': '0.2'}) == {'mare_share': 0.2}
    for bad in ({'type': 'lava'}, {'mare_share': 0.9}, {'crater_age_gyr': True}, {'colour': 1},
                {'near_side': 'yes'}):
        with pytest.raises(ValueError):
            bm.clean_choices(bad)
    assert bm.planet_mass_earth(1.0) == pytest.approx(1.0)
    assert bm.planet_mass_earth(15.0) == pytest.approx(317.828)
    assert LUNAR_MASS_EARTH * 1 < bm.planet_mass_earth(0.3) and EARTH_RADIUS_KM


def test_every_word_an_answer_says_is_in_the_catalogue(world):
    """Each type's legend and reasons reach the reader translated, so each
    message must be a catalogue key (an English-only one shows as English)."""
    import re
    from pathlib import Path
    from world.ui_text import Text, filed
    catalogue = {line.split('\t', 1)[0] for line in
                 (Path(__file__).resolve().parents[1] / 'tools/localisation/messages.tsv')
                 .read_text(encoding='utf-8').splitlines()}
    said = set()

    def walk(value):
        if isinstance(value, Text):
            said.add(filed(value.key))
            for inner in value.values.values():
                walk(inner)
        elif isinstance(value, dict):
            for inner in value.values():
                walk(inner)
        elif isinstance(value, (list, tuple)):
            for inner in value:
                walk(inner)

    for kind in bm.GENERATORS:
        bm.save_choices(world, 'moon-1', {'type': kind})
        walk(bm.build(world, 'moon-1'))
    said |= {filed(name) for name in bm.TYPE_NAMES.values()}
    source = Path(bm.__file__).read_text(encoding='utf-8')
    said |= {filed(key) for key in re.findall(r"Text\(\s*'((?:[^'\\]|\\.)*)'", source)}
    assert said and not sorted(said - catalogue)


def test_no_dot_or_name_covers_another():
    # A smaller feature's dot was drawn over a larger neighbour's name.
    names, dots = [], []
    placed = []
    for x, y in ((100.0, 100.0), (112.0, 101.0), (101.0, 116.0), (160.0, 100.0)):
        spot = bm.place_label(x, y, 40.0, 12.0, names, dots)
        placed.append(spot)
        if spot is None:
            continue
        dots.append(spot[0])
        if spot[1] is not None:
            names.append(spot[1])
    # The first keeps its name to the right; the second's dot would sit on
    # it and is left out; the third, just below, keeps a name clear of both.
    assert placed[0][2][0] > 100.0
    assert placed[1] is None
    assert placed[2] is not None and placed[2][1] is not None and placed[2][2][1] > 116.0
    boxes = names + dots
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not bm._overlaps(a, b)


def test_a_name_at_the_pictures_edge_goes_where_it_is_not_cut_off():
    spot = bm.place_label(95.0, 50.0, 40.0, 12.0, [], [], (0.0, 0.0, 100.0, 100.0))
    assert spot[1][2] <= 100.0 and spot[2][0] < 95.0


def test_the_viewer_places_names_by_the_same_rule():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which('node')
    if node is None:
        pytest.skip('node runs the web modules')
    path = (Path(__file__).resolve().parents[1] / 'web' / 'body-maps.js').as_posix()
    script = (f"const m = require({json.dumps(path)}); const names = [], dots = [], out = [];"
              "for (const [x, y] of [[100, 100], [112, 101], [101, 116], [160, 100]]) {"
              " const s = m.placeLabel(x, y, 40, 12, names, dots, [0, 0, 150, 200]); out.push(s);"
              " if (!s) continue; dots.push(s.dot); if (s.box) names.push(s.box); }"
              "process.stdout.write(JSON.stringify(out));")
    found = json.loads(subprocess.run([node, '-e', script], capture_output=True, text=True,
                                      check=True, timeout=60).stdout)
    names, dots = [], []
    for (x, y), spot in zip(((100, 100), (112, 101), (101, 116), (160, 100)), found):
        expected = bm.place_label(float(x), float(y), 40.0, 12.0, names, dots, (0.0, 0.0, 150.0, 200.0))
        assert (spot is None) == (expected is None)
        if expected is None:
            continue
        dots.append(expected[0])
        assert spot['dot'] == pytest.approx(list(expected[0]))
        if expected[1] is not None:
            names.append(expected[1])
            assert spot['box'] == pytest.approx(list(expected[1]))
        else:
            assert spot['box'] is None


def test_a_flat_world_maps_the_moons_and_planets_its_author_added(world):
    path = os.path.join(world, 'world_config.json')
    saved = json.load(open(path))
    saved['world_shape'] = 'flat'
    with open(path, 'w') as handle:
        json.dump(saved, handle)
    ids = [row['id'] for row in bm.body_list(world)['bodies']]
    # No moon of its own (a flat world has no orbit), only the Sky setup's.
    assert ids == ['moon-1', 'planet-1']
    assert bm.build(world, 'moon-1')['type'] == 'airless'


def test_a_two_sided_disc_maps_its_moons(world):
    path = os.path.join(world, 'world_config.json')
    saved = json.load(open(path))
    saved.update(world_shape='disc', disc_faces=2)
    with open(path, 'w') as handle:
        json.dump(saved, handle)
    ids = [row['id'] for row in bm.body_list(world)['bodies']]
    assert 'moon-1' in ids and 'planet-1' in ids
    assert bm.build(world, 'planet-1')['type'] == 'desert'


def test_the_routes_pass_a_flat_world_through_and_say_they_write_a_cache():
    from studio_routes.flat_worlds import PASS_THROUGH
    from world.endpoint_contract import _side_effect
    assert {'body-maps', 'body-maps/file'} <= PASS_THROUGH['world_read']
    assert 'body-maps' in PASS_THROUGH['world_mutations']
    for tail in ('body-maps', 'body-maps/file'):
        assert _side_effect('GET', f'/api/worlds/{{world_id}}/{tail}') == 'local-cache-write'


# ---------------------------------------------------------------------------
# The geology between the features (docs/scientific-evidence/body-maps-2026-12-05)
# ---------------------------------------------------------------------------

MOON = _body('Moon', 1737.4, 0.0123, 1.0, 0.12, host=EARTH, orbit_km=384400, role='moon', locked=True)
MERCURY = _body('Mercury', 2439.7, 0.0553, 0.387, 0.09)
MARS = _body('Mars', 3389.5, 0.107, 1.524, 0.25)
EUROPA = _body('Europa', 1560.8, 0.008, 5.2, 0.67, host=JUPITER, orbit_km=671034,
               eccentricity=bm.RESONANT_E, role='moon', locked=True)
GANYMEDE = _body('Ganymede', 2634.1, 0.025, 5.2, 0.43, host=JUPITER, orbit_km=1070400,
                 eccentricity=bm.RESONANT_E, role='moon', locked=True)
CALLISTO = _body('Callisto', 2410.3, 0.018, 5.2, 0.22, host=JUPITER, orbit_km=1882700, role='moon', locked=True)
TERRA = _body('Earth', 6371.0, 1.0, 1.0, 0.3)


def _surface(body, seed=7, choices=None):
    kind = bm.auto_type(body)
    return bm.GENERATORS[kind](bm.Sphere(body['radius_km']), body, choices or {},
                               np.random.default_rng(seed), seed)


def _kinds(surface):
    return [row['kind'] for row in surface.features]


def test_craters_wear_down_by_diffusion_and_relax_on_warm_ice():
    wear = bm.diffusion_relief(bm.KAPPA_KM2_GYR['airless'])
    # A 20 km crater on 3.9 Gyr highlands keeps half its relief, a 100 km
    # one nearly all of it, a young one more than an old one.
    assert float(wear(20.0, 3.9)) == pytest.approx(0.5, abs=0.02)
    assert float(wear(100.0, 3.9)) > 0.9 and float(wear(20.0, 1.0)) > float(wear(20.0, 3.9))
    # Relaxation is the other way round: the larger the crater the faster
    # it sags, and a once-heated Ganymede more than a cold quiet Callisto.
    ganymede = bm.relaxation_relief(bm.ice_viscosity(GANYMEDE['t_eq_k'], GANYMEDE['tidal_heat_wm2']),
                                    GANYMEDE['gravity_ms2'])
    callisto = bm.relaxation_relief(bm.ice_viscosity(CALLISTO['t_eq_k'], CALLISTO['tidal_heat_wm2']),
                                    CALLISTO['gravity_ms2'])
    assert float(callisto(100.0, 4.0)) > 0.5 > float(ganymede(100.0, 4.0))
    assert float(ganymede(300.0, 4.0)) < bm.PALIMPSEST_RELIEF < float(ganymede(30.0, 4.0))
    triton = bm.ice_viscosity(38.0, 0.0)
    assert float(bm.relaxation_relief(triton, 0.78)(300.0, 4.0)) > 0.9


def test_only_a_big_or_iron_rich_airless_rock_has_shrunk():
    assert bm.contraction(MOON) == 0.0
    assert bm.contraction(MERCURY) == pytest.approx(1.0)
    # A Sky setup Mercury has the rocky law's mass, but its size alone says it.
    sky_mercury = dict(MERCURY, mass_earth=bm.planet_mass_earth(2439.7 / EARTH_RADIUS_KM))
    assert bm.contraction(sky_mercury) == pytest.approx(1.0)


def test_the_moon_is_saturated_with_worn_craters_ridged_maria_and_secondary_chains():
    surface = _surface(MOON)
    facts, kinds = surface.facts, _kinds(surface)
    assert facts['saturated'] and facts['small_craters'] > 5000
    assert facts['wrinkle_ridges'] and 'dorsum' in kinds
    assert facts['catenae'] > 0 and 'catena' in kinds
    assert facts['scarps'] == 0 and 'rupes' not in kinds


def test_mercury_has_lobate_scarps():
    surface = _surface(MERCURY)
    scarps = [row for row in surface.features if row['kind'] == 'rupes']
    assert surface.facts['scarps'] >= 20 and len(scarps) >= 3
    # Relief about 0.35% of length (Watters et al. 2000), so 0.5-3.5 km.
    assert all(500 < row['height_m'] < 4000 for row in scarps)


def test_mars_has_its_dichotomy_rise_canyon_channels_and_polar_layers():
    surface = _surface(MARS)
    facts, kinds = surface.facts, _kinds(surface)
    # MOLA: the northern lowlands lie some 3-6 km below the southern highlands.
    assert facts['highland_mean_m'] - facts['lowland_mean_m'] > 2500
    assert facts['south_mean_m'] - facts['north_mean_m'] > 1000
    assert 0.2 < facts['lowland_share'] < 0.5
    assert kinds.count('mons') >= 5 and float(surface.height.max()) > 15000
    for kind in ('planitia', 'valles', 'labyrinthus', 'vallis', 'chaos', 'fossae', 'undae'):
        assert kind in kinds, kind
    assert facts['channels'] >= 1 and facts['dune_share'] > 0
    poles = [row for row in surface.features if row['kind'] == 'planum' and abs(row['lat']) > 80]
    assert len(poles) == 2


def test_europa_has_ridged_plains_and_chaos():
    surface = _surface(EUROPA)
    assert surface.facts['ridged_plains']
    assert 0.08 < surface.facts['chaos_share'] < 0.4 and 'chaos' in _kinds(surface)


def test_ganymede_is_bright_and_dark_and_callisto_only_dark():
    ganymede = _surface(GANYMEDE)
    kinds = _kinds(ganymede)
    assert ganymede.facts['grooved'] and {'sulcus', 'regio', 'fossae'} <= set(kinds)
    assert ganymede.facts['palimpsests'] > 0 and 'facula' in kinds
    callisto = _surface(CALLISTO)
    assert not callisto.facts['grooved'] and 'sulcus' not in _kinds(callisto)


def test_the_sea_floor_deepens_with_age():
    # GDH1: 2.6 km at a ridge, ~4.2 km at 20 Myr, ~5.4 km at 80 Myr.
    depths = bm.ocean_depth_m([0.0, 19.99, 20.0, 80.0, 400.0])
    assert depths[0] == pytest.approx(2600.0) and depths[1] == pytest.approx(depths[2], abs=50.0)
    assert depths[3] == pytest.approx(5390.0, abs=20.0) and depths[4] < bm.ABYSS_M


def test_a_temperate_world_has_plates_shelves_ridges_and_a_climate():
    surface = _surface(TERRA)
    facts, height = surface.facts, surface.height
    assert 9 <= facts['plates'] <= 14 and facts['mountain_share'] > 0
    assert float(height.max()) > 3000 and 'montes' in _kinds(surface)
    sea = height[height < 0]
    # Shelves and slopes near the coasts, ridges and abyssal floors beyond.
    assert ((sea > -200) & (sea < -100)).mean() > 0.01
    assert float(np.percentile(sea, 2)) < -5000 and float(np.percentile(sea, 50)) > -5500
    assert float(np.percentile(sea[sea < -bm.SHELF_M - 1], 98)) > -3500
    # Deserts sit near 30 degrees, under the sinking air at the tropics' edge.
    assert 15.0 < facts['desert_lat_deg'] < 40.0


@pytest.mark.parametrize('body', [MOON, EUROPA, GANYMEDE, TERRA], ids=lambda row: row['name'])
def test_the_geology_is_the_same_from_the_same_seed(body):
    first, again, other = _surface(body, 11), _surface(body, 11), _surface(body, 12)
    assert np.array_equal(first.height, again.height) and np.array_equal(first.colour, again.colour)
    assert first.features == again.features
    assert not np.array_equal(first.height, other.height)


def test_each_map_draws_within_its_budget(world):
    """Each body drew in 0.5-1.1 s and cached 0.48-1.09 MB before the
    geology; the budget is about 1.5 times that, with room for a busy machine."""
    import time
    for kind in ('airless', 'desert', 'icy', 'temperate'):
        bm.save_choices(world, 'planet-1', {'type': kind})
        started = time.perf_counter()
        answer = bm.build(world, 'planet-1')
        took = time.perf_counter() - started
        folder = os.path.join(world, bm.CACHE_DIR, 'planet-1')
        size = sum(os.path.getsize(os.path.join(folder, f'{name}.png')) for name in answer['images'])
        assert answer['type'] == kind and took < 4.0, (kind, took)
        assert size < 1.7e6, (kind, size)


def test_a_new_drawing_draws_every_cached_map_again(world, monkeypatch):
    cfg, body, choices = bm._lookup(world, 'moon-1')
    before = bm._key(cfg, body, choices, 'names')
    monkeypatch.setattr(bm, 'DRAWING', bm.DRAWING + 1)
    assert bm._key(cfg, body, choices, 'names') != before


def test_authored_appearance_changes_the_map_disc_and_exports_without_changing_relief(world):
    from studio_routes.observatory import patch_body_maps

    baseline = {what: bm.body_file(world, 'moon-1', what)[0]
                for what in ('map', 'disc', 'height')}
    response = patch_body_maps('w', world, {'body': 'moon-1', 'choices': {'surface': {
        'description': 'Luminous white marble with veins of iron',
    }}}, {})
    assert response.status == 200
    appearance = response.body['body']['appearance']
    assert appearance == {'material': 'marble', 'base_colour': '#f0ede8',
                          'vein_colour': '#656c73', 'unread': ['luminous']}
    assert all(bm.body_file(world, 'moon-1', what)[0] != baseline[what] for what in ('map', 'disc'))
    assert bm.body_file(world, 'moon-1', 'height')[0] == baseline['height']
    choices = bm.load_choices(world)['moon-1']
    assert choices['surface']['description'].startswith('Luminous')
    svg = bm.body_file(world, 'moon-1', 'svg')[0]
    import base64
    assert base64.b64encode(bm.body_file(world, 'moon-1', 'map')[0]) in svg
    geojson = json.loads(bm.body_file(world, 'moon-1', 'geojson')[0])
    assert geojson['body']['appearance']['vein_colour'] == '#656c73'

    bm.save_choices(world, 'moon-1', {'surface': {'material': 'basalt', 'base_colour': '#112233'}})
    assert bm.build(world, 'moon-1')['body']['appearance']['base_colour'] == '#112233'
    with pytest.raises(ValueError, match='hex'):
        bm.clean_choices({'surface': {'base_colour': 'blue'}})


def test_the_testers_own_words_read_whole():
    from world.body_surface import describe
    read = describe({'description': 'they basically look like white marble with veins of iron'})
    assert (read['material'], read['base_colour'], read['vein_colour'], read['unread']) == \
        ('marble', '#f0ede8', '#656c73', [])
