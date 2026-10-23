"""An imported plate map's regions take the motions the author gives them.

The audit's plate map was accepted as nine regions, and the Tectonic Director
beside it showed no plate at all: the map gave geometry and nothing could give
it motion. Now each region is a Director plate (world/tectonic_guide.py
`world_regions`), and a drift bearing, a speed or a margin given to it reaches
the solver (world/tectonics.py `_guided_motions`). A map given no motion is
built exactly as before.
"""
from dataclasses import replace
import math

import numpy as np
import pytest

from test_tectonic_import_guide import coast, guide_input
from world import import_workshop as iw
from world import tectonic_guide as tg
from world.config import CONFIG
from world.sphere import Grid
from world.tectonic_intent import bearing_vector, guide_compatible, normalise
from world.tectonics import Tectonics


def _guide():
    _, main = coast()
    return iw.prepare_generation(main, 'coast.png', kind='land-water',
                                 guides=guide_input('plate-colors'))['tectonic_guide']


def _solve(intent=None, seed=7):
    cfg = replace(CONFIG, seed=seed, width=96, height=48)
    grid = Grid(96, 48, cfg.radius_km)
    tec = Tectonics(grid, cfg, np.random.default_rng(seed), plate_guide=_guide())
    tec.intent = intent
    tec.run()
    return grid, tec


def _intent(*plates, margins=()):
    return normalise({'plates': list(plates), 'margins': list(margins)})


def test_regions_carry_their_colours_seeds_and_shared_edges():
    _, main = coast()
    seen = iw.inspect(main, 'coast.png', kind='land-water', complete_world=False,
                      guides=guide_input('plate-colors'))
    world = seen['guides']['layers']['tectonic']['world']
    assert [region['id'] for region in world['regions']] == [0, 1]
    assert sorted(map(tuple, (region['colour'] for region in world['regions']))) == [
        (65, 125, 195), (210, 140, 80)]
    assert abs(sum(region['share'] for region in world['regions']) - 1.0) < 1e-3
    inner = next(region for region in world['regions'] if region['colour'] == [210, 140, 80])
    assert abs(inner['lat']) < 10 and abs(inner['lon']) < 30
    (edge,) = world['edges']
    assert edge['between'] == [0, 1] and edge['length_km'] > 1000
    # The bearing across the edge points from region 0 into region 1: from
    # the outer plate in toward the inner one, so north of it points south.
    outer_to_inner = 0 if world['regions'][1] is inner else 1
    for lat, lon, bearing in edge['points']:
        if lat > inner['lat'] + 5 and abs(lon - inner['lon']) < 10:
            towards_south = 90 < bearing < 270
            assert towards_south == (outer_to_inner == 0)
    assert world['picture_data_url'].startswith('data:image/png')


def test_a_plate_map_takes_region_motions_but_no_free_seeds():
    assert guide_compatible(None)
    assert guide_compatible(_intent({'id': 'a', 'lat': 0, 'lon': 0, 'guide_region': 1}))
    assert not guide_compatible(_intent({'id': 'a', 'lat': 0, 'lon': 0}))
    assert not guide_compatible(normalise({'cratons': [{'lat': 0, 'lon': 0}]}))
    with pytest.raises(ValueError, match='draws its own plates'):
        _solve(_intent({'id': 'free', 'lat': 0, 'lon': 0, 'drift_bearing_deg': 90}))


def test_regions_left_to_the_simulation_build_exactly_as_before():
    _, plain = _solve(None)
    # Named, but given no motion: the plan asks nothing of the solver.
    _, named = _solve(_intent({'id': 'plate-map-1', 'name': 'Western', 'lat': 3, 'lon': 4,
                               'guide_region': 0}))
    np.testing.assert_array_equal(named.elevation, plain.elevation)
    np.testing.assert_array_equal(named.btype, plain.btype)
    for before, after in zip(plain.plates, named.plates):
        np.testing.assert_array_equal(before.euler, after.euler)
        assert before.omega == after.omega


def test_a_drift_given_to_a_region_moves_it_that_way_at_its_seed():
    _, plain = _solve(None)
    grid, tec = _solve(_intent({'id': 'plate-map-2', 'lat': 0, 'lon': 0, 'guide_region': 1,
                                'drift_bearing_deg': 90, 'speed_scale': 2}))
    plate = tec.plates[1]
    seed = plate.seed_xyz
    lat = math.degrees(math.asin(seed[2]))
    lon = math.degrees(math.atan2(seed[1], seed[0]))
    velocity = plate.velocity(seed[None, :])[0]
    east = bearing_vector(lat, lon, 90)
    assert np.dot(velocity, east) / np.linalg.norm(velocity) > 0.999
    assert plate.omega == pytest.approx(plain.plates[1].omega * 2)
    # Region 0 kept its simulated motion.
    np.testing.assert_array_equal(tec.plates[0].euler, plain.plates[0].euler)
    assert tec.tectonic_guide_report['motion_source'].startswith('author motions for 1 of 2')
    assert tec.intent_report['plates_pinned'] == 1
    # The map's geometry is untouched by the motion.
    np.testing.assert_array_equal(tec.plate_id, plain.plate_id)


def test_a_saved_world_names_its_plates_as_the_author_named_the_regions(tmp_path):
    """The audit's finished plate layer said Plate 1-9 for regions the
    author had names for; the names given in the Director are kept."""
    import json
    from world.layer_reading import plate_reading
    from world.tectonic_intent import region_names
    (tmp_path / 'tectonic_intent.json').write_text(json.dumps({'plates': [
        {'id': 'plate-map-8', 'name': 'Western', 'lat': 9, 'lon': -138, 'guide_region': 7},
        {'id': 'free', 'name': 'Free seed', 'lat': 0, 'lon': 0}]}))
    assert region_names(str(tmp_path)) == {7: 'Western'}
    ids = np.full((4, 8), 7, np.int16)
    ids[:, 4:] = 2
    reading = plate_reading(str(tmp_path), {'plate_id': ids}, 1, 1, ids.shape)
    assert reading['line'].startswith('Western (plate 8)')
    assert plate_reading(str(tmp_path), {'plate_id': ids}, 1, 6, ids.shape)['line'].startswith('Plate 3')
    assert region_names(str(tmp_path / 'missing')) == {}


def three_sectors():
    """Three plates side by side, a third of the way round each."""
    from test_tectonic_import_guide import png
    picture = np.zeros((48, 96, 3), np.uint8)
    for index, colour in enumerate(((200, 60, 60), (60, 160, 90), (70, 90, 200))):
        picture[:, index * 32:(index + 1) * 32] = colour
    return {'tectonic': {'data': png(picture), 'filename': 'sectors.png', 'format': 'plate-colors'}}


@pytest.mark.parametrize('kind,boundaries', [('converge', ('collide', 'subduct', 'arc')),
                                             ('diverge', ('rift', 'ridge'))])
def test_a_margin_between_two_regions_is_what_their_edge_becomes(tmp_path, kind, boundaries):
    """Measured as the Director's own audit measures it, on the cells where
    the two regions meet; the third region keeps a simulated motion."""
    from world.tectonic_director import BOUNDARY_NAMES, _contact
    _, main = coast()
    seen = iw.inspect(main, 'coast.png', kind='land-water', complete_world=False, guides=three_sectors())
    regions = seen['guides']['layers']['tectonic']['world']['regions']
    first, second = (next(r for r in regions if abs(r['lon'] - lon) < 20) for lon in (-120, 0))
    plates = [{'id': f'plate-map-{r["id"] + 1}', 'lat': r['lat'], 'lon': r['lon'],
               'guide_region': r['id']} for r in (first, second)]
    intent = _intent(*plates, margins=[{'id': 'm', 'kind': kind,
                                        'between': [plates[0]['id'], plates[1]['id']]}])
    guide = iw.prepare_generation(main, 'coast.png', kind='land-water',
                                  guides=three_sectors())['tectonic_guide']
    cfg = replace(CONFIG, seed=7, width=96, height=48)
    tec = Tectonics(Grid(96, 48, cfg.radius_km), cfg, np.random.default_rng(7), plate_guide=guide)
    tec.intent = intent
    tec.run()
    contact = _contact(tec.plate_id, first['id'], second['id'])
    codes = tec.btype[contact]
    wanted = np.isin(codes, [BOUNDARY_NAMES.index(name) for name in boundaries])
    assert contact.sum() >= 20 and wanted.mean() > 0.8, (kind, np.bincount(codes))
