"""The history scenario must use the world's recorded network and provenance."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from tests import living_history_world as fixture
from world.history_engine import Engine, RunParams
from world.history_ground import Ground, build_ground, fingerprint, read_world, saved_fingerprint
from world.history_transport import project_routes
from world.transport_facts import write_transport_source


def islands(columns=(70, 100), *, category=None, ends=None):
    shape = (90, 180)
    land = np.zeros(shape, bool)
    owner = np.full(shape, -1, np.int16)
    places = []
    for i, col in enumerate(columns):
        land[42:49, col-2:col+1] = True
        owner[42:49, col-2:col+1] = i
        places.append({'row': 45, 'col': col, 'lat': -1., 'lon': -180+(col+.5)*2,
                       'port': True, 'suitability': .7})
    routes = [] if category is None else [{'id': 'crossing', 'name': 'Recorded crossing',
        'category': category, 'endpoints': ends if ends is not None else ['C1', f'C{len(places)}'],
        'segments': [[[p['lon'], p['lat']] for p in places]]}]
    return {'seed': 60613, 'arrays': {'land': land, 'realm': owner, 'suitability': land*.7},
            'summary': {'planet': {'radius_km': 3200, 'seed': 60613}, 'cradles': places,
                'names': {'cities': {f'C{i+1}': f'Seat {i+1}' for i in range(len(places))}}},
            'lore': {'realms': [{'id': f'realm_{i+1}', 'name': f'Realm {i+1}', 'capital': f'Seat {i+1}',
                'provenance': {'realm_owner_id': i}} for i in range(len(places))]},
            'routes': routes, 'tongue_specs': {}}


def parcel_of(ground):
    return {ground.settlements[i]['id']: p for p, members in enumerate(ground.towns) for i in members}


def test_nearby_ports_do_not_create_a_sea_lane_or_contact():
    world = islands((70, 76))
    ground = build_ground(world, world['seed'])
    engine = Engine(ground, world['seed'], RunParams(), roads=ground.recorded_routes)
    assert ground.port.sum() == 2
    assert not any(ground.sea_links) and engine._contacts() == {}
    assert engine._realm_links(0) == [] and not engine.road_edges


def test_a_distant_recorded_lane_connects_only_its_named_landings_in_every_consumer():
    world = islands((50, 70, 100), category='sea_lanes')
    ground = build_ground(world, world['seed'])
    a, middle, b = [parcel_of(ground)[f'C{i}'] for i in (1, 2, 3)]
    assert ground.sea_links[a] == [b] and ground.sea_links[b] == [a]
    assert not ground.sea_links[middle]
    engine = Engine(ground, world['seed'], RunParams(), roads=ground.recorded_routes)
    assert set(engine._contacts()) == {(0, 2), (2, 0)}
    assert engine._contacts()[(0, 2)]['sea'] == [b]
    assert engine._realm_links(0) == [(2, 'sea')]
    assert set(engine.road_edges) == {tuple(sorted((a, b)))}
    np.testing.assert_allclose(engine.trade_now()[[a, b]], ground.trade[[a, b]] + .3)
    assert engine.trade_now()[middle] == ground.trade[middle]
    assert ground.recorded_routes[0]['line'] == world['routes'][0]['segments'][0]
    # A plague counts the routes reaching a realm, not their parcel steps.
    assert [engine.routes_touching(r) for r in range(3)] == [1, 0, 1]


def test_a_harbour_closes_with_the_last_port_town_in_its_parcel():
    """Audit 3, finding 17: a port parcel kept its harbour, its trade and
    "with a harbour" after every port town in it was abandoned or sacked."""
    from world.history_ground import HARBOUR_TRADE
    world = islands((50, 100))
    ground = build_ground(world, world['seed'])
    engine = Engine(ground, world['seed'], RunParams(), roads=ground.recorded_routes)
    a = parcel_of(ground)['C1']
    assert engine.harbour.tolist() == ground.port.tolist() and engine.harbour[a]
    trade = engine.trade_now()[a]
    assert 'with a harbour' in engine._ground_cause(np.asarray([a]))['value']
    assert engine.harbour_towns(engine.parcels_of(0)) == 1
    town = next(row for row in engine.towns if row['id'] == 'C1')
    engine._end_town(town, 30, 'sacked')
    assert not engine.harbour[a] and engine.harbour_towns(engine.parcels_of(0)) == 0
    assert engine.trade_now()[a] == pytest.approx(trade - HARBOUR_TRADE)
    assert 'with a harbour' not in engine._ground_cause(np.asarray([a]))['value']
    # A town founded there later stands at the parcel's centre, on no known shore.
    engine._found_town(40, a, engine.realms[0])
    engine._set_harbours()
    assert not engine.harbour[a]
    # A checkpoint keeps it closed.
    resumed = Engine(ground, world['seed'], RunParams(), roads=ground.recorded_routes)
    resumed.restore(json.loads(json.dumps(engine.snapshot())))
    assert not resumed.harbour[a] and resumed.harbour.sum() == engine.harbour.sum()


@pytest.mark.parametrize('ends', [[], ['C1', ''], ['C1', 'missing']])
def test_an_open_or_unassigned_sea_lane_does_not_guess_landings(ends):
    world = islands(category='sea_lanes', ends=ends)
    ground = build_ground(world, world['seed'])
    assert not any(ground.sea_links) and not ground.recorded_routes
    assert 'Both named landings' in ground.transport_evidence['routes'][0]['omitted_reason']


def test_disconnected_sea_geometry_does_not_prove_a_crossing():
    world = islands(category='sea_lanes')
    world['routes'][0]['segments'] = [[[-39, -1], [-35, -1]], [[15, -1], [21, -1]]]
    ground = build_ground(world, world['seed'])
    assert not any(ground.sea_links)
    assert 'Disconnected' in ground.transport_evidence['routes'][0]['omitted_reason']


@pytest.mark.parametrize('category, kind', [('roads', 'road'), ('railways', 'railway')])
def test_recorded_bridge_and_rail_crossings_are_contacts_without_a_naval_label(category, kind):
    world = islands(category=category)
    ground = build_ground(world, world['seed'])
    engine = Engine(ground, world['seed'], RunParams(), roads=ground.recorded_routes)
    assert not any(ground.sea_links)
    assert set(engine._contacts()) == {(0, 1), (1, 0)}
    assert engine._contacts()[(0, 1)]['land'] and not engine._contacts()[(0, 1)]['sea']
    assert engine._realm_links(0) == [(1, kind)]


def test_sparse_land_paths_keep_intermediate_parcels_and_do_not_splice_disconnected_segments():
    labels = np.tile(np.arange(8), (4, 1))
    ground = Ground(labels=labels, shape=labels.shape, towns=[], settlements=[])
    route = {'id': 'road', 'category': 'roads', 'segments': [[[-157.5, 22.5], [-22.5, 22.5]]], 'endpoints': []}
    rows, _ = project_routes(ground, [route])
    assert rows[0]['parcels'] == [0, 1, 2, 3]
    route['segments'] = [[[-157.5, 22.5], [-112.5, 22.5]], [[67.5, 22.5], [112.5, 22.5]]]
    rows, _ = project_routes(ground, [route])
    assert [row['parcels'] for row in rows] == [[0, 1], [5, 6]]
    assert [row['line'] for row in rows] == route['segments']


def test_date_line_paths_cross_the_seam_without_circling_the_world():
    labels = np.tile(np.arange(8), (4, 1))
    ground = Ground(labels=labels, shape=labels.shape, towns=[], settlements=[])
    route = {'id': 'rail', 'category': 'railways', 'segments': [[[157.5, 22.5], [180, 22.5]],
                                                               [[-180, 22.5], [-157.5, 22.5]]]}
    rows, _ = project_routes(ground, [route])
    assert len(rows) == 1 and rows[0]['parcels'] == [7, 0]


def modern_world(tmp_path):
    root = fixture.build(tmp_path / 'world')
    world = read_world(str(root))
    summary = world['summary']
    points = [[row['row'], row['col']] for row in summary['cradles'][:2]]
    transport = SimpleNamespace(roads=[], sea_lanes=[points], sea_lane_roles=[['C1', 'C2']],
                                railways=[points], railway_ends=[['C1', 'C2']])
    write_transport_source(root, transport, SimpleNamespace(h=fixture.H, w=fixture.W,
                           radius_km=fixture.RADIUS_KM), summary['names'])
    return root


def test_native_routes_work_without_vector_export_and_empty_source_is_authoritative(tmp_path):
    root = modern_world(tmp_path)
    state = read_world(str(root))
    assert {row['category'] for row in state['routes']} == {'sea_lanes', 'railways'}
    assert all(row['endpoints'] == ['C1', 'C2'] for row in state['routes'])
    before = saved_fingerprint(str(root))
    path = root / 'transport_source.json'
    data = json.loads(path.read_text())
    data['settlement']['sea_lane_roles'] = [['C1', 'C3']]
    path.write_text(json.dumps(data))
    assert saved_fingerprint(str(root)) != before
    (root / 'world_features.geojson').write_text(json.dumps({'features': [{'properties': {'type': 'road'},
        'geometry': {'type': 'LineString', 'coordinates': [[0, 0], [1, 1]]}}]}))
    data['settlement'] = {}
    path.write_text(json.dumps(data))
    assert read_world(str(root))['routes'] == []


@pytest.mark.parametrize('damage', ['shape', 'radius', 'unknown_role', 'path', 'schema'])
def test_damaged_modern_source_cannot_fall_back_to_old_vectors(tmp_path, damage):
    root = modern_world(tmp_path)
    path = root / 'transport_source.json'
    data = json.loads(path.read_text())
    if damage == 'shape': data['grid']['height'] += 1
    if damage == 'radius': data['grid']['radius_km'] *= 2
    if damage == 'unknown_role': data['settlement']['sea_lane_roles'] = [['C1', 'absent']]
    if damage == 'path': data['settlement']['sea_lanes'][0][0] = [-1, 1]
    if damage == 'schema': data['schema_version'] = -1
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        read_world(str(root))


@pytest.mark.parametrize('status, text', [('author', "author's starting rivalry"),
    ('generated_suggestion', 'suggested starting rivalry'), ('legacy', 'unverified saved rivalry')])
def test_political_provenance_is_causal_input_and_survives_explanations(status, text):
    world = islands(category='sea_lanes')
    first = world['lore']['realms'][0]
    first['rivals'] = ['Realm 2']
    before = fingerprint(world)
    first['field_status'] = {'rivals': status}
    if status != 'legacy':
        assert fingerprint(world) != before
    ground = build_ground(world, world['seed'])
    engine = Engine(ground, world['seed'], RunParams(), roads=ground.recorded_routes)
    assert engine.realms[0]['rivals'] == ['realm_2']
    cause = next(row for row in engine._war_causes(0, 1, 2., 1., 0., 0., engine._sums()) if row['label'] == 'Rivalry')
    assert text in cause['value'] and status in cause['source']


def test_model_change_prevents_acceptance_but_preserves_saved_events_and_author_work(tmp_path):
    from world import living_history as lh
    from world.historical_state import capture_run
    root = fixture.build(tmp_path / 'world')
    lh.run_history(str(root), {'span': 100}, write_chronicle=False)
    path = root / lh.RUN_FILE
    run = json.loads(path.read_text())
    assert run['model']['politics'] and run['model']['transport']
    assert run['health']['basis'] == 'scenario_guardrails'
    run['engine_version'] = 1
    path.write_text(json.dumps(run))
    notes = root / 'author-notes.txt'
    notes.write_text('The old history is intentional.')
    before = {p: p.read_bytes() for p in (path, root / lh.ERAS_FILE, notes)}
    assert lh.history_status(str(root))['stale'] == ['model']
    with pytest.raises(ValueError, match='model changed'):
        capture_run(str(root))
    assert all(p.read_bytes() == data for p, data in before.items())


def test_a_native_rail_and_sea_network_runs_and_resumes_deterministically(tmp_path):
    from world import living_history as lh
    from world.history_engine import Stopped
    root = modern_world(tmp_path)
    lh.run_history(str(root), {'span': 100, 'tempo': 'turbulent'}, write_chronicle=False)
    first = json.loads((root / lh.RUN_FILE).read_text())
    calls = []
    with pytest.raises(Stopped):
        lh.run_history(str(root), {'span': 100, 'tempo': 'turbulent'},
            stop=lambda: calls.append(1) or len(calls) > 60, write_chronicle=False)
    lh.run_history(str(root), {'span': 100, 'tempo': 'turbulent'}, write_chronicle=False)
    second = json.loads((root / lh.RUN_FILE).read_text())
    assert first['events'] == second['events'] and first['stats'] == second['stats']
    assert second['resumed_from'] is not None
    assert {row['kind'] for row in second['model']['transport']['routes']} == {'sea_lane', 'railway'}


@pytest.mark.parametrize('changed_file', ['transport_source.json', 'lexicon.json'])
def test_cached_accepted_state_rechecks_every_causal_input(tmp_path, changed_file):
    from world import living_history as lh
    from world.historical_cache import state_at
    from world.historical_state import STATE_DIR
    root = modern_world(tmp_path)
    lh.run_history(str(root), {'span': 100})
    assert state_at(str(root), 10).metadata['status'] == 'known'
    snapshot_bytes = {p: p.read_bytes() for p in (root / STATE_DIR).glob('*.json')}
    assert snapshot_bytes
    if changed_file == 'transport_source.json':
        path = root / changed_file
        data = json.loads(path.read_text())
        data['settlement']['sea_lane_roles'] = [['C1', 'C3']]
        path.write_text(json.dumps(data))
    else:
        (root / changed_file).write_text(json.dumps({'families': {'vahlen': {'roots': {
            'zaru': {'form': 'zaru', 'meaning': 'sun', 'added': True, 'role': 'stem'}}}}}))
    status = state_at(str(root), 10).metadata
    assert status['status'] == 'unavailable' and 'older world data' in status['note']
    assert all(path.read_bytes() == data for path, data in snapshot_bytes.items())
