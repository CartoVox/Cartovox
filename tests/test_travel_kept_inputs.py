"""Journeys share the saved ground they read without sharing what they hand out."""
import os

import numpy as np
import pytest

from test_gazetteer import build_world
from world import travel, travel_inputs
from world.manuscript.journeys import RouteReader
from world.transport_facts import saved_transport_features
from world.travel import RoutingContext, load_ground, solve_travel_route
from world.travel_inputs import travel_places


@pytest.fixture
def world(tmp_path):
    return str(build_world(tmp_path))


def test_places_are_read_once_and_every_caller_gets_its_own(world, monkeypatch):
    reads = []
    original = travel_inputs._current_places
    monkeypatch.setattr(travel_inputs, '_current_places',
                        lambda *args: reads.append(args) or original(*args))
    first = travel_places(world)
    first['places'][0]['name'] = 'Changed'
    first['places'][0]['modes'].append('changed')
    second = travel_places(world)
    assert len(reads) == 1
    assert second['places'][0]['name'] != 'Changed' and 'changed' not in second['places'][0]['modes']


def test_a_rewritten_summary_is_read_again(world):
    before = travel_places(world)['places']
    path = os.path.join(world, 'world_summary.json')
    text = open(path, encoding='utf-8').read()
    first = before[0]['name']
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text.replace(f'"{first}"', '"Renamed Town"'))
    assert travel_places(world)['places'][0]['name'] == 'Renamed Town'


def test_saved_routes_are_copies(world):
    features = saved_transport_features(world)
    if features:
        features[0]['properties']['name'] = 'Changed'
    features.append({'stray': True})
    again = saved_transport_features(world)
    assert {'stray': True} not in again
    assert not again or again[0]['properties']['name'] != 'Changed'


def test_ground_is_shared_read_only_and_follows_the_saved_grid(world):
    first, second = load_ground(world), load_ground(world, 'midwinter')
    assert first.elevation is second.elevation and first.season == 'annual'
    with pytest.raises(ValueError):
        first.elevation[0, 0] = 1.0
    path = os.path.join(world, 'world_data.npz')
    with np.load(path) as data:
        arrays = {key: data[key] for key in data.files}
    arrays['elevation'] = arrays['elevation'] + 1.0
    np.savez(path, **arrays)
    assert load_ground(world).elevation[0, 0] == pytest.approx(first.elevation[0, 0] + 1.0)


def test_answers_do_not_reach_back_into_the_kept_places(world):
    answer = solve_travel_route(world, 'C1', 's1', mode='horse')
    answer['start']['name'] = 'Changed'
    answer['end']['modes'].clear()
    places = {row['id']: row for row in travel_places(world)['places']}
    assert places['C1']['name'] != 'Changed' and places['s1']['modes']


def test_a_brief_shared_journey_measures_as_the_full_one(world, monkeypatch):
    full = solve_travel_route(world, 'C1', 's1', mode='horse', season='spring')
    context = RoutingContext(world)
    grounds = []
    original = travel.load_ground
    monkeypatch.setattr(travel, 'load_ground', lambda *args, **kw: grounds.append(args) or original(*args, **kw))
    for _ in range(2):
        brief = solve_travel_route(world, 'C1', 's1', mode='horse', season='spring',
                                   brief=True, context=context)
        back = solve_travel_route(world, 's1', 'C1', mode='horse', season='spring',
                                  brief=True, context=context)
    assert len(grounds) == 1
    for key in ('distance_km', 'travel_days', 'effective_distance_km', 'routing_score',
                'border_crossings', 'route', 'mode_label', 'history'):
        assert brief[key] == full[key]
    assert brief['journal'] == [] and brief['alternatives'] == [] and back['travel_days'] > 0


def test_a_report_measures_its_journeys_on_one_context(world):
    reader = RouteReader(world)
    places = {row['id']: row for row in travel_places(world)['places']}
    a = {'kind': 'cities', 'id': 'cities:C1', 'name': places['C1']['name']}
    b = {'kind': 'cities', 'id': 'cities:s1', 'name': places['s1']['name']}
    measured = reader.read(a, b, 'horse', None)
    assert measured['status'] == 'available'
    assert measured['result']['travel_days'] == solve_travel_route(world, 'C1', 's1', mode='horse')['travel_days']
    assert reader.context.kept
