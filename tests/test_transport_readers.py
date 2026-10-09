"""Route tools, prose and diagnostics read the same recorded paths."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world.feature_routes import route_name, saved_routes
from world.market_transport import saved_records
from world.sphere import Grid
from world.transport_facts import read_transport_source, transport_records, write_transport_source
from world.scientific_validation import recorded_settlement_reachability, _json_check


@pytest.fixture
def source(tmp_path):
    grid = Grid(12, 6, 3200.)
    names = {"cities": {"C1": "Ash", "s1": "Birch", "t1": "Cedar"}}
    paths = SimpleNamespace(
        roads=[[[2, 1], [2, 4]], [[2, 4], [2, 7]]], road_ends=[["s1", "C1"], ["s1", "t1"]],
        road_class=["trunk", "track"], road_kind=["royal", "footpath"],
        sea_lanes=[[[2, 1], [2, 7]]], sea_lane_roles=[["C1", "t1"]],
        railways=[[[2, 1], [2, 7]]], railway_ends=[["C1", "t1"]], railway_class=["branch"],
    )
    write_transport_source(tmp_path, paths, grid, names)
    return tmp_path, grid, paths, names


def test_compact_source_works_without_atlas_or_npz_and_preserves_classes_and_names(source):
    root, grid, paths, names = source
    expected = transport_records(paths, names, grid=grid)
    actual = saved_routes(str(root))
    assert {route_name(str(root), row) for row in actual} == {row["name"] for row in expected}
    assert {row["id"] for row in actual} == {
        "settlement:road:C1~s1", "settlement:road:s1~t1",
        "settlement:sea_lane:C1~t1", "settlement:railway:C1~t1"}
    assert next(row for row in actual if row['kind'] == 'railway')['class'] == 'branch'
    assert next(row for row in actual if row['id'] == 'settlement:road:C1~s1')['class'] == 'royal'
    assert all(row['endpoint_basis'] == 'recorded' for row in actual)
    assert saved_records(root, names) == expected


def test_compact_source_is_authoritative_even_when_empty(source):
    root, grid, _paths, names = source
    (root / 'atlas_source.json').write_text(json.dumps({'settlement': {
        'roads': [[[1, 1], [1, 3]]], 'road_ends': [['C1', 's1']]}}))
    write_transport_source(root, SimpleNamespace(), grid, names)
    assert saved_routes(str(root)) == []


def test_partial_or_missing_modern_endpoints_are_not_guessed(source):
    root, grid, paths, names = source
    paths.road_ends = [["C1", None]]
    paths.sea_lanes = paths.railways = []
    write_transport_source(root, paths, grid, names)
    (root / 'atlas_source.json').write_text(json.dumps({'civilization': {
        'cradles': [{'row': 2, 'col': 1}], 'secondary': [{'row': 2, 'col': 4}]}}))
    assert saved_routes(str(root)) == []
    assert all(not row['connection_known'] for row in saved_records(root, names))


def test_drawn_open_end_keeps_its_identity_and_name(source):
    root, grid, paths, names = source
    paths.road_ends = [["C1", None]]
    paths.road_drawn = ['open-route']
    paths.road_names = ['The Wandering Road']
    paths.roads = paths.roads[:1]
    write_transport_source(root, paths, grid, names)
    row = next(row for row in saved_routes(str(root)) if row['kind'] == 'road')
    assert row['id'] == 'settlement:road:drawn:open-route'
    assert row['roles'] == ['C1']
    assert route_name(str(root), row) == 'The Wandering Road'


def test_explicit_legacy_open_end_is_not_replaced_with_a_nearby_capital(tmp_path):
    np.savez(tmp_path/'world_data.npz', elevation=np.zeros((6, 12)))
    (tmp_path/'atlas_source.json').write_text(json.dumps({'civilization': {
        'cradles': [{'row': 2, 'col': 1}, {'row': 2, 'col': 4}]},
        'settlement': {'roads': [[[2, 1], [2, 4]]], 'road_ends': [['C1', None]]}}))
    assert saved_routes(str(tmp_path)) == []


def test_legacy_inference_does_not_join_a_faraway_town(tmp_path):
    np.savez(tmp_path/'world_data.npz', elevation=np.zeros((12, 24)))
    (tmp_path/'atlas_source.json').write_text(json.dumps({'civilization': {
        'cradles': [{'row': 2, 'col': 1}, {'row': 10, 'col': 20}]},
        'settlement': {'roads': [[[2, 1], [2, 6]]]}}))
    assert saved_routes(str(tmp_path)) == []


def test_current_names_take_precedence_except_when_summary_is_disabled(source):
    root, _grid, _paths, _names = source
    (root/'world_summary.json').write_text(json.dumps({'names': {'cities': {
        'C1': 'New Ash', 's1': 'Birch', 't1': 'Cedar'}}}))
    assert 'Birch–New Ash road' in [route_name(str(root), row) for row in saved_routes(str(root))]
    (root/'world_config.json').write_text(json.dumps({'save_json': False}))
    assert 'Birch–Ash road' in [route_name(str(root), row) for row in saved_routes(str(root))]


def test_modern_corruption_cannot_fall_back_to_stale_atlas_data(source):
    root, _grid, _paths, _names = source
    (root/'transport_source.json').write_text('{broken')
    with pytest.raises(ValueError):
        saved_routes(str(root))


def test_modern_grid_must_match_selected_map_and_contain_paths(source):
    root, grid, paths, names = source
    with pytest.raises(ValueError, match='differs'):
        saved_routes(str(root), (12, 24))
    paths.roads[0][0][0] = -1
    write_transport_source(root, paths, grid, names)
    with pytest.raises(ValueError, match='leaves'):
        saved_routes(str(root))


def test_connectivity_includes_towns_and_railways_without_an_optional_atlas(source):
    root, grid, paths, names = source
    paths.roads = paths.road_ends = paths.sea_lanes = paths.sea_lane_roles = []
    paths.railways = [[[2, 1], [2, 4]], [[2, 4], [2, 7]]]
    paths.railway_ends = [['C1', 's1'], ['s1', 't1']]
    write_transport_source(root, paths, grid, names)
    result = recorded_settlement_reachability(read_transport_source(root))
    assert result.status == 'pass'
    assert result.evidence['node_count'] == 3
    assert result.evidence['edge_count'] == 2
    assert result.evidence['towns_off_network'] == 0
    assert result.evidence['component_count'] == 1
    assert result.evidence['source'] == 'transport_source.json'
    assert result.evidence['endpoint_basis'] == 'recorded'


def test_open_ends_do_not_certify_connections_and_disconnected_towns_are_not_errors(source):
    root, grid, paths, names = source
    paths.roads = paths.roads[:1]
    paths.road_ends = [['C1', '']]
    paths.sea_lanes = paths.railways = []
    write_transport_source(root, paths, grid, names)
    result = recorded_settlement_reachability(read_transport_source(root))
    assert result.status == 'warning'
    assert result.evidence['component_count'] == result.evidence['isolated_count'] == 3
    assert result.evidence['edge_count'] == 0
    assert result.evidence['unassigned_paths'] == 1
    assert result.evidence['towns_off_network'] == 1


@pytest.mark.parametrize('pair', [['missing', ''], ['C1', 'missing'], [17, 'C1']])
@pytest.mark.parametrize('empty_names', [False, True])
def test_unsaved_endpoints_are_invalid_even_on_open_paths_or_without_any_places(source, pair, empty_names):
    root, grid, paths, names = source
    paths.road_ends = [pair]
    if empty_names:
        names = {'cities': {}}
    # New publication rejects it too. Inject a damaged on-disk record to
    # retain the independent reader/diagnostic check for older saved files.
    with pytest.raises(ValueError, match='unsaved settlement'):
        write_transport_source(root, paths, grid, names)
    payload = json.loads((root / 'transport_source.json').read_text())
    payload['settlement']['road_ends'] = [pair]
    payload['names'] = names
    (root / 'transport_source.json').write_text(json.dumps(payload))
    with pytest.raises(ValueError, match='unsaved settlement'):
        saved_routes(str(root))
    result = _json_check(root / 'transport_source.json', recorded_settlement_reachability)
    assert result.status == 'error'
    assert 'unsaved settlement' in result.evidence['reason']


@pytest.mark.parametrize('field,value', [
    ('width', True), ('height', 0), ('radius_km', '3200'), ('radius_km', float('nan'))])
def test_all_modern_readers_reject_an_invalid_planet_grid(source, field, value):
    root, _grid, _paths, _names = source
    payload = json.loads((root / 'transport_source.json').read_text())
    payload['grid'][field] = value
    (root / 'transport_source.json').write_text(json.dumps(payload))
    with pytest.raises(ValueError):
        saved_routes(str(root))
    assert _json_check(root / 'transport_source.json', recorded_settlement_reachability).status == 'error'


def test_empty_world_and_single_settlement_do_not_claim_a_mapped_link(source):
    root, grid, _paths, _names = source
    for cities, status in [({}, 'warning'), ({'t1': 'Alone'}, 'pass')]:
        write_transport_source(root, SimpleNamespace(), grid, {'cities': cities})
        result = recorded_settlement_reachability(read_transport_source(root))
        assert result.status == status
        assert result.evidence['node_count'] == len(cities)
        assert result.evidence['towns_off_network'] == len(cities)
        assert result.evidence['edge_count'] == 0
        assert 'linked' not in result.message


def test_one_point_does_not_become_an_editable_or_connected_route(source):
    root, grid, _paths, names = source
    write_transport_source(root, SimpleNamespace(roads=[[[2, 1]]], road_ends=[['C1', 't1']],
                                                road_drawn=['one-point']), grid, names)
    assert saved_routes(str(root)) == []
    result = recorded_settlement_reachability(read_transport_source(root))
    assert result.evidence['edge_count'] == 0


def test_deposit_access_uses_whole_native_road_segments_even_without_named_ends(source):
    from world.deposits import _road_mask
    root, grid, _paths, names = source
    paths = SimpleNamespace(roads=[[[2, 1], [2, 7]], [[4, 11], [4, 1]]],
                            road_ends=[['C1', ''], ['', '']])
    write_transport_source(root, paths, grid, names)
    mask = _road_mask(str(root), (6, 12))
    assert np.all(mask[2, 1:8])
    assert np.flatnonzero(mask[4]).tolist() == [0, 1, 11]
    assert not mask[3].any()
    # A removed modern road cannot reappear from an obsolete vector export.
    (root / 'world_features.geojson').write_text(json.dumps({'features': [{
        'properties': {'type': 'Road'},
        'geometry': {'type': 'LineString', 'coordinates': [[-140, 15], [140, 15]]}}]}))
    write_transport_source(root, SimpleNamespace(), grid, names)
    assert not _road_mask(str(root), (6, 12)).any()


def test_deposit_cache_notices_a_changed_compact_road_source(source):
    from world.deposits import fingerprint
    from world.goods import _deposit_key
    root, grid, paths, names = source
    before = fingerprint(str(root)), _deposit_key(str(root))
    paths.roads[0][1][0] = 3
    write_transport_source(root, paths, grid, names)
    assert before[0] != fingerprint(str(root))
    assert before[1] != _deposit_key(str(root))
