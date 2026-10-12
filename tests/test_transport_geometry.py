"""Native routes, vector maps, Travel and accepted history must agree spatially."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world.export import export_geojson, _reach_geojson_geometry
from world.historical_state import HistoricalState, STATE_DIR, map_targets, freeze_routes
from world.line_geometry import split_longitude
from world.transport_facts import transport_features, saved_transport_features, write_transport_source
from world.travel_ground import _route_layers
from world.travel_inputs import _has_railways
from test_history_transport import modern_world
from test_transport_facts import example


@pytest.mark.parametrize('kind,paths,roles', [
    ('road', 'roads', 'road_ends'), ('sea_lane', 'sea_lanes', 'sea_lane_roles'),
    ('railway', 'railways', 'railway_ends')])
@pytest.mark.parametrize('cells,expected', [
    ([[1, 3], [1, 4]], [[[-22.5, 22.5], [22.5, 22.5]]]),
    ([[1, 7], [1, 0]], [[[157.5, 22.5], [180., 22.5]], [[-180., 22.5], [-157.5, 22.5]]]),
    ([[1, 0], [1, 7]], [[[-157.5, 22.5], [-180., 22.5]], [[180., 22.5], [157.5, 22.5]]]),
])
def test_exports_use_cell_centres_and_keep_both_sides_of_a_two_vertex_seam(tmp_path, kind, paths, roles, cells, expected):
    forge, _ = example()
    setattr(forge.settle, paths, [cells])
    setattr(forge.settle, roles, [['C1', 'C2']])
    export_geojson(str(tmp_path), forge.settle.g, np.zeros((4, 8), bool),
                   SimpleNamespace(), forge.civ, None, forge.settle, forge.names)
    exported = json.loads((tmp_path / 'world_features.geojson').read_text())['features']
    feature = next(row for row in exported if row['properties'].get('id') == f'{kind}_1')
    geometry = feature['geometry']
    assert (geometry['coordinates'] if geometry['type'] == 'MultiLineString' else [geometry['coordinates']]) == expected
    write_transport_source(tmp_path, forge.settle, forge.settle.g, forge.names)
    assert saved_transport_features(tmp_path) == [feature]


def test_river_subcell_coordinates_are_not_shifted_again_and_keep_seam_halves():
    grid = SimpleNamespace(w=180, h=90)
    assert _reach_geojson_geometry(grid, [[70.5, 45.5], [71.25, 46.25]]) == {
        'type': 'LineString', 'coordinates': [[-39., -1.], [-37.5, -2.5]]}
    assert _reach_geojson_geometry(grid, [[179.5, 45.5], [.5, 46.5]]) == {
        'type': 'MultiLineString', 'coordinates': [[[179., -1.], [180., -2.]], [[-180., -2.], [-179., -3.]]]}


@pytest.mark.parametrize('points', [
    [[179, 10], [-179, 20]], [[-179, 10], [179, 20]],
    [[179, 10], [180, 15], [-179, 20]], [[-179, 10], [-180, 15], [179, 20]],
    [[180, 15], [-179, 20]], [[-180, 15], [179, 20]],
    [[180, 15], [-180, 20]], [[179, 10], [-179, 20], [179, 25], [-179, 30]],
])
def test_seam_interpolation_preserves_wrapped_planar_length_and_direction(points):
    lines = split_longitude(points)
    assert lines and all(len(line) >= 2 for line in lines)
    actual = sum(np.linalg.norm(np.diff(line, axis=0), axis=1).sum() for line in lines)
    delta = np.diff(points, axis=0).astype(float)
    delta[:, 0] = (delta[:, 0] + 180) % 360 - 180
    assert actual == pytest.approx(np.linalg.norm(delta, axis=1).sum(), abs=2e-6)
    for line in lines:
        assert np.abs(np.diff(line, axis=0)[:, 0]).max() <= 180
    assert lines[0][0][1] == points[0][1] and lines[-1][-1][1] == points[-1][1]


def test_native_only_routes_are_available_to_map_overlay_targets_and_travel(tmp_path):
    from world.lore_map import build_lore_overlay
    from world.history_ground import read_world
    from world.gazetteer import _World
    root = modern_world(tmp_path)
    assert not (root / 'world_features.geojson').exists()
    features = saved_transport_features(root)
    assert {row['properties']['type'] for row in features} == {'Sea Lane', 'Railway'}
    assert {row['id'] for row in map_targets(str(root))['routes']} == {'sea_lane_1', 'railway_1'}
    assert _has_railways(str(root))
    world = read_world(str(root))
    road, rail = _route_layers(str(root), *world['arrays']['land'].shape)
    assert not (road >= 0).any()  # A sea lane does not become a land road.
    assert (rail >= 0).any()
    overlay = build_lore_overlay(str(root))
    # Since 9c133580 opening a world without saved divisions fills in its
    # states and counties, so their borders join the realm borders among the
    # overlay's lines. Political borders are not routes; leave all three out.
    routes = [row for row in overlay['routes']
              if row['source'] not in ('realms', 'provinces', 'divisions')]
    assert {row['category'] for row in routes} == {'sea_lanes', 'railways'}
    assert {tuple(row['endpoints']) for row in routes} == {('C1', 'C2')}
    assert {row['kind'] for row in _World(str(root)).routes_by_endpoint['C1']} == {'sea lane', 'railway'}


@pytest.mark.parametrize('damage', ['empty', 'json', 'path', 'grid'])
def test_modern_empty_or_invalid_source_never_revives_vector_routes(tmp_path, damage):
    root = modern_world(tmp_path)
    (root / 'world_features.geojson').write_text(json.dumps({'features': saved_transport_features(root)}))
    path = root / 'transport_source.json'
    source = json.loads(path.read_text())
    if damage == 'empty': source['settlement'] = {}
    if damage == 'path': source['settlement']['railways'][0][0] = [-1, 1]
    if damage == 'grid': source['grid']['width'] = 0
    path.write_text('{broken' if damage == 'json' else json.dumps(source))
    if damage == 'empty':
        assert saved_transport_features(root) == [] and not _has_railways(str(root))
        assert not (_route_layers(str(root), 10, 20)[1] >= 0).any()
    else:
        for read in (saved_transport_features, _has_railways):
            with pytest.raises(ValueError): read(root)


def test_legacy_sea_lanes_and_disconnected_geometry_remain_readable(tmp_path):
    geometry = {'type': 'MultiLineString', 'coordinates': [[[1, 2], [3, 4]], [[10, 20], [30, 40]]]}
    features = [{'properties': {'id': f'lane-{i}', 'type': label}, 'geometry': geometry}
                for i, label in enumerate(('Sea Lane', 'SeaLane', 'sea_lane'))]
    (tmp_path / 'world_features.geojson').write_text(json.dumps({'features': features}))
    assert saved_transport_features(tmp_path) == features
    from world.historical_state import _saved_route
    assert _saved_route(features[0])['geometry'] == geometry
    from world.lore_map import build_lore_overlay
    (tmp_path / 'world_summary.json').write_text(json.dumps({'names': {'world': 'Legacy geometry'}}))
    assert [row['category'] for row in build_lore_overlay(str(tmp_path))['routes']] == ['sea_lanes'] * 3


def test_accepted_native_transport_is_kept_with_its_endpoint_evidence(tmp_path):
    from world.living_history import run_history
    root = modern_world(tmp_path)
    expected = saved_transport_features(root)
    run_history(str(root), {'span': 100})
    state = HistoricalState(str(root), 10)
    assert state.metadata['status'] == 'known'
    assert state.snapshot['routes'] == expected
    assert all(row['properties']['endpoints'] == ['C1', 'C2'] for row in state.snapshot['routes'])
    before = {p: p.read_bytes() for p in (root / STATE_DIR).glob('*.json')}
    run_history(str(root), {'span': 100, 'tempo': 'turbulent'}, write_chronicle=False)
    assert HistoricalState(str(root), 10).snapshot['routes'] == expected
    assert all(p.read_bytes() == content for p, content in before.items())


def test_an_authored_native_lane_keeps_its_geometry_and_proof_after_current_map_edits(tmp_path):
    from world.historical_maps import update_historical_map
    root = modern_world(tmp_path)
    event = {'id': 'opening', 'title': 'The first passage', 'type': 'route', 'year': 10,
             'geometry': {'type': 'point', 'coordinates': [0, 0]},
             'state_changes': [{'action': 'open', 'target_id': 'sea_lane_1'}]}
    frozen = freeze_routes(str(root), event)['state_changes'][0]['route']
    properties = next(r['properties'] for r in saved_transport_features(root) if r['properties']['type'] == 'Sea Lane')
    assert frozen['properties']['endpoints'] == properties['endpoints']
    assert frozen['properties']['source_fingerprint'] == properties['source_fingerprint']
    assert frozen['properties']['length_km'] == properties['length_km']
    update_historical_map(str(root), {'action': 'add_era', 'era': {'id': 'routes', 'title': 'Routes', 'start_year': 0, 'end_year': 99}})
    update_historical_map(str(root), {'action': 'save_event', 'era_id': 'routes', 'event': event})
    source = json.loads((root / 'transport_source.json').read_text())
    source['settlement'] = {}
    (root / 'transport_source.json').write_text(json.dumps(source))
    assert HistoricalState(str(root), 9).routes == []
    assert HistoricalState(str(root), 10).routes == [frozen]
    update_historical_map(str(root), {'action': 'save_event', 'era_id': 'routes', 'event': {
        'id': 'closure', 'title': 'Passage closed', 'type': 'route', 'year': 20, 'end_year': 30,
        'state_changes': [{'action': 'close', 'target_id': 'sea_lane_1'}]}})
    assert HistoricalState(str(root), 20).routes == []
    assert HistoricalState(str(root), 30).routes == [frozen]


@pytest.mark.parametrize('kind,expected', [('sea_lane', 'Sea Lane'), ('railway', 'railway'),
                                         ('branch', 'railway'), ('steam', 'railway'), ('track', 'road')])
def test_dated_created_routes_keep_their_travel_mode_and_seam_geometry(kind, expected):
    from world.historical_state import _dated_route
    route = _dated_route('dated', 'Opening', kind, [[179, 1], [-179, -1]])
    assert route['properties']['type'] == expected
    assert route['geometry']['coordinates'] == [[[179., 1.], [180., 0.]], [[-180., 0.], [-179., -1.]]]


def test_current_renames_are_used_and_disabled_summary_is_not_read(tmp_path):
    root = modern_world(tmp_path)
    path = root / 'world_summary.json'
    summary = json.loads(path.read_text())
    summary['names']['cities']['C1'] = 'New Seat'
    path.write_text(json.dumps(summary))
    assert all('New Seat' in row['properties']['name'] for row in saved_transport_features(root))
    (root / 'world_config.json').write_text(json.dumps({'save_json': False}))
    path.write_text('{stale broken optional summary')
    assert all('New Seat' not in row['properties']['name'] for row in saved_transport_features(root))
