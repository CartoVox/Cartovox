"""Legacy author names and literal road labels retain verified saved geometry."""
import copy
import json
from types import SimpleNamespace
import numpy as np
import pytest
from world.export import export_geojson
from world.lore_evidence import check_saved_lore
from world.lore_override import apply_lore_overrides, reapply_to_world, save_generated_lore, save_lore_overrides
from world.transport_facts import write_transport_source
from test_transport_facts import example

@pytest.fixture
def geographic_world(tmp_path):
    forge, _ = example()
    forge.settle.realm = np.full((4, 8), -1, np.int16)
    forge.settle.realm[1, 0], forge.settle.realm[1, 7] = (0, 1)
    forge.settle.roads = [np.array([[1, 0], [1, 7]])]
    forge.settle.road_ends = [['C1', 'C2']]
    forge.settle.road_drawn = ['literal-author-road']
    forge.settle.road_names = ['Ash road']
    forge.names['realms'] = {'C1': 'Realm Ash', 'C2': 'Realm Birch'}
    realms = forge._generate_realms([])
    lore = {'geographic_evidence_version': 1, 'world_name': 'Connections', 'realms': realms, 'trade': forge._generate_trade_and_resources(realms)}
    summary = {'names': forge.names, 'lore': lore}
    write_transport_source(tmp_path, forge.settle, forge.settle.g, forge.names)
    export_geojson(str(tmp_path), forge.settle.g, forge.settle.realm >= 0, SimpleNamespace(), forge.civ, None, forge.settle, forge.names)
    for file, value in {'world_lore.json': lore, 'world_summary.json': summary, 'world_config.json': {'radius_km': forge.settle.g.radius_km}}.items():
        (tmp_path / file).write_text(json.dumps(value))
    np.savez(tmp_path / 'world_data.npz', realm=forge.settle.realm)
    assert check_saved_lore(tmp_path).status == 'pass'
    return (tmp_path, forge, lore, summary)

def _publish(root, forge, lore, summary):
    write_transport_source(root, forge.settle, forge.settle.g, summary['names'])
    export_geojson(str(root), forge.settle.g, forge.settle.realm >= 0, SimpleNamespace(), forge.civ, None, forge.settle, summary['names'])
    (root / 'world_lore.json').write_text(json.dumps(lore))
    (root / 'world_summary.json').write_text(json.dumps({**summary, 'lore': lore}))

@pytest.mark.parametrize('key', ['realm_1', 'C1', 'Realm Ash'])
def test_legacy_realm_name_updates_canonical_names_and_measured_neighbours(geographic_world, key):
    root, forge, lore, summary = geographic_world
    original = copy.deepcopy(lore)
    override = {'realms': {key: {'name': 'County of New Crown', 'motto': 'Author canon'}}}
    saved_override = copy.deepcopy(override)
    applied = apply_lore_overrides(lore, override, names=summary['names'])
    assert override == saved_override and lore == original
    assert applied['realms'][0]['name'] == 'County of New Crown'
    assert applied['realms'][1]['neighbours'] == ['County of New Crown']
    assert summary['names']['realms']['C1'] == 'County of New Crown'
    assert applied['realms'][0]['field_status']['name'] == 'author'
    assert applied['realms'][0]['motto'] == 'Author canon'
    for before, after in zip(original['realms'], applied['realms']):
        assert before['id'] == after['id'] and before['provenance'] == after['provenance']
        assert [{k: v for k, v in row.items() if k != 'name'} for row in before['border_evidence']] == [{k: v for k, v in row.items() if k != 'name'} for row in after['border_evidence']]
    _publish(root, forge, applied, summary)
    assert check_saved_lore(root).status == 'pass'

@pytest.mark.parametrize('key', ['realm_1', 'C1', 'Realm Ash'])
def test_explicit_rename_alias_wins_over_legacy_field_name(geographic_world, key):
    _, _, lore, summary = geographic_world
    applied = apply_lore_overrides(lore, {'realms': {'realm_1': {'name': 'Old field name'}}, 'renames': {'realms': {key: 'Explicit canon'}}}, names=summary['names'])
    assert applied['realms'][0]['name'] == 'Explicit canon'
    assert applied['realms'][1]['neighbours'] == ['Explicit canon']
    assert summary['names']['realms']['C1'] == 'Explicit canon'
    assert applied['realms'][0]['field_status']['name'] == 'author'

def test_legacy_names_swap_simultaneously_and_repeat_without_drift(geographic_world):
    root, forge, lore, summary = geographic_world
    old = [row['name'] for row in lore['realms']]
    override = {'realms': {'realm_1': {'name': old[1]}, 'realm_2': {'name': old[0]}}}
    first = apply_lore_overrides(lore, override, names=summary['names'])
    second = apply_lore_overrides(first, override, names=summary['names'])
    assert first == second
    assert [row['name'] for row in first['realms']] == old[::-1]
    assert first['realms'][0]['neighbours'] == [old[0]]
    _publish(root, forge, first, summary)
    assert check_saved_lore(root).status == 'pass'

def test_literal_drawn_road_label_is_not_renamed_but_endpoint_is(geographic_world):
    root, forge, lore, summary = geographic_world
    evidence = copy.deepcopy(lore['trade']['routes'][0]['evidence'])
    applied = apply_lore_overrides(lore, {'renames': {'cities': {'C1': 'Ash Bay'}}}, names=summary['names'])
    route = applied['trade']['routes'][0]
    assert route['name'] == 'Ash road' and route['origin'] == 'Ash Bay'
    assert route['evidence'] == evidence
    assert route['endpoint_ids'] == ['C1', 'C2']
    _publish(root, forge, applied, summary)
    assert check_saved_lore(root).status == 'pass'

def test_authored_neighbour_ambiguity_remains_checked(geographic_world):
    root, forge, lore, summary = geographic_world
    applied = apply_lore_overrides(lore, {'realms': {'realm_1': {'neighbours': ['Canon friend']}}}, names=summary['names'])
    _publish(root, forge, applied, summary)
    result = check_saved_lore(root)
    assert result.status == 'error'
    assert 'realm_1 neighbours disagree with saved territory' in result.evidence['issues']

def test_fast_reapply_preserves_native_custom_road_and_bundle_through_repeat(geographic_world, monkeypatch):
    root, forge, lore, summary = geographic_world
    _quiet_products(monkeypatch)
    save_generated_lore(str(root), lore)
    save_lore_overrides(str(root), {'realms': {'realm_1': {'name': 'County of New Crown'}}, 'renames': {'cities': {'C1': 'Ash Bay'}}})
    vector = root / 'vectors'
    vector.mkdir()
    (vector / 'world_map.svg').write_text('<svg><text>Ash</text></svg>')
    (root / 'WORLDBOOK.md').write_text('Ash road links Ash with Birch.')
    initial_source = json.loads((root / 'transport_source.json').read_text())
    first = reapply_to_world(str(root))
    assert check_saved_lore(root).status == 'pass', check_saved_lore(root)
    second = reapply_to_world(str(root))
    assert check_saved_lore(root).status == 'pass', check_saved_lore(root)
    assert first == second
    assert (root / 'WORLDBOOK.md').read_text() == 'Ash road links Ash Bay with Birch.'
    source = json.loads((root / 'transport_source.json').read_text())
    assert source['settlement'] == initial_source['settlement']
    assert source['grid'] == initial_source['grid']
    assert source['names']['cities']['C1'] == 'Ash Bay'
    import zipfile
    with zipfile.ZipFile(root / 'vectors_bundle.zip') as archive:
        geo = json.loads(archive.read('world_features.geojson'))
    road = next((row for row in geo['features'] if row['properties'].get('id') == 'road_1'))
    assert road['properties']['name'] == 'Ash road'
    assert second['realms'][1]['neighbours'] == ['County of New Crown']

def _quiet_products(monkeypatch):
    from world import codex, divisions, flags, handbook, heraldry, markets, population, provinces
    monkeypatch.setattr(provinces, 'geometry_for', lambda *a, **k: {'realms': {}, 'provinces': []})
    monkeypatch.setattr(divisions, 'geometry_for', lambda *a, **k: {})
    monkeypatch.setattr(population, 'saved_reference', lambda *a, **k: None)
    monkeypatch.setattr(markets, 'generated', lambda *a, **k: [])
    monkeypatch.setattr(heraldry, 'write', lambda *a, **k: [])
    monkeypatch.setattr(heraldry, 'summary_rows', lambda value: [])
    monkeypatch.setattr(flags, 'write', lambda *a, **k: [])
    monkeypatch.setattr(codex, 'build_codex_vault', lambda *a, **k: None)
    monkeypatch.setattr(handbook, 'build_handbooks', lambda *a, **k: None)

@pytest.mark.parametrize('swap', [False, True])
def test_fast_reapply_explicit_old_name_alias_and_legacy_swap_do_not_rotate_exports(geographic_world, monkeypatch, swap):
    root, forge, lore, summary = geographic_world
    _quiet_products(monkeypatch)
    old = [row['name'] for row in lore['realms']]
    if swap:
        overrides = {'realms': {'realm_1': {'name': old[1]}, 'realm_2': {'name': old[0]}}}
        expected = old[::-1]
    else:
        overrides = {'realms': {'realm_1': {'name': 'Old field name'}}, 'renames': {'realms': {old[0]: 'Explicit canon'}}}
        expected = ['Explicit canon', old[1]]
    save_generated_lore(str(root), lore)
    save_lore_overrides(str(root), overrides)
    (root / 'WORLDBOOK.md').write_text(f'{old[0]} faces {old[1]}.')
    geo = json.loads((root / 'world_features.geojson').read_text())
    geo['features'].append({'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [0, 0]}, 'properties': {'id': 'realm-label', 'name': old[0], 'type': 'Realm'}})
    (root / 'world_features.geojson').write_text(json.dumps(geo))
    first = reapply_to_world(str(root))
    first_book = (root / 'WORLDBOOK.md').read_text()
    first_geo = (root / 'world_features.geojson').read_bytes()
    second = reapply_to_world(str(root))
    assert [row['name'] for row in first['realms']] == expected
    assert first == second
    assert (root / 'WORLDBOOK.md').read_text() == first_book == f'{expected[0]} faces {expected[1]}.'
    assert (root / 'world_features.geojson').read_bytes() == first_geo
    assert check_saved_lore(root).status == 'pass'

def test_legacy_author_nontransport_labels_still_follow_rename(tmp_path):
    from world.lore_override import _rewrite_derived_exports
    features = [{'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': [[0, 0], [1, 1]]}, 'properties': {'id': 'river_1', 'type': 'River', 'name': 'Ash', 'source': 'author', 'edit_id': 'river-edit'}}, {'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': [[0, 0], [1, 1]]}, 'properties': {'id': 'road_1', 'type': 'Road', 'name': 'Ash road', 'source': 'author', 'edit_id': 'road-edit'}}]
    file = tmp_path / 'world_features.geojson'
    file.write_text(json.dumps({'type': 'FeatureCollection', 'features': features}))
    _rewrite_derived_exports(str(tmp_path), {'Ash': 'Ash Bay'})
    result = json.loads(file.read_text())['features']
    assert result[0]['properties']['name'] == 'Ash Bay'
    assert result[1]['properties'] == features[1]['properties']
    assert result[1]['geometry'] == features[1]['geometry']

def test_corrupt_native_transport_refuses_before_book_or_export_changes(geographic_world):
    from world.lore_override import _rewrite_derived_exports
    root, _, _, _ = geographic_world
    (root / 'transport_source.json').write_text('[1]')
    book = root / 'WORLDBOOK.md'
    book.write_text('Ash road links Ash with Birch.')
    before = {name: (root / name).read_bytes() for name in ('WORLDBOOK.md', 'world_features.geojson', 'transport_source.json')}
    with pytest.raises(ValueError, match='transport source'):
        _rewrite_derived_exports(str(root), {'Ash': 'Ash Bay'})
    assert all(((root / name).read_bytes() == value for name, value in before.items()))

@pytest.mark.parametrize('display_name', ['C1', 'road', 'author'])
def test_city_display_equal_role_keeps_route_identity_and_evidence(geographic_world, display_name):
    from world.lore_override import _rewrite_derived_exports
    root, forge, lore, summary = geographic_world
    forge.names['cities']['C1'] = display_name
    forge.settle.road_drawn = [display_name]
    forge.settle.road_names = [f'{display_name} road']
    lore['trade'] = forge._generate_trade_and_resources(lore['realms'])
    _publish(root, forge, lore, summary)
    route = copy.deepcopy(lore['trade']['routes'][0])
    source = json.loads((root / 'transport_source.json').read_text())
    geo = json.loads((root / 'world_features.geojson').read_text())
    applied = apply_lore_overrides(lore, {'renames': {'cities': {'C1': 'New Harbour'}}}, names=summary['names'])
    _rewrite_derived_exports(str(root), {display_name: 'New Harbour'}, names=summary['names'])
    assert applied['trade']['routes'][0]['endpoint_ids'] == route['endpoint_ids']
    assert applied['trade']['routes'][0]['evidence'] == route['evidence']
    assert applied['trade']['routes'][0]['id'] == route['id']
    assert applied['trade']['routes'][0]['name'] == f'{display_name} road'
    assert applied['trade']['routes'][0]['kind'] == 'road'
    assert applied['trade']['routes'][0]['origin'] == 'New Harbour'
    after = json.loads((root / 'world_features.geojson').read_text())
    before_road = next((row for row in geo['features'] if row['properties'].get('id') == 'road_1'))
    after_road = next((row for row in after['features'] if row['properties'].get('id') == 'road_1'))
    assert before_road == after_road
    assert json.loads((root / 'transport_source.json').read_text())['settlement'] == source['settlement']
    (root / 'world_lore.json').write_text(json.dumps(applied))
    (root / 'world_summary.json').write_text(json.dumps(summary))
    assert check_saved_lore(root).status == 'pass'

def test_generated_transport_without_native_source_still_follows_canonical_names(tmp_path):
    from world.lore_override import _rewrite_derived_exports
    original = {'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': [[0, 0], [1, 1]]}, 'properties': {'id': 'road_1', 'type': 'Road', 'name': 'Ash–Birch road', 'endpoints': ['C1', 'C2'], 'source_fingerprint': 'unchanged'}}
    path = tmp_path / 'world_features.geojson'
    path.write_text(json.dumps({'type': 'FeatureCollection', 'features': [original]}))
    _rewrite_derived_exports(str(tmp_path), {'Ash': 'Ash Bay'})
    result = json.loads(path.read_text())['features'][0]
    assert result['properties']['name'] == 'Ash Bay–Birch road'
    assert result['properties']['id'] == original['properties']['id']
    assert result['properties']['endpoints'] == original['properties']['endpoints']
    assert result['properties']['source_fingerprint'] == original['properties']['source_fingerprint']
    assert result['geometry'] == original['geometry']

def test_actual_small_resimulation_publishes_legacy_realm_field_name(tmp_path, monkeypatch):
    """Real solver, lore merge, exports and final publication; no mocked phases."""
    import dataclasses
    from generate import build_world
    from world.config import CONFIG
    from world.override import resimulate_with_overrides
    from world.publication import verify
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    root = tmp_path / 'data' / 'worlds' / 'world_legacy_name'
    cfg = dataclasses.replace(CONFIG, seed=7, width=96, height=48, out_dir=str(root), moisture_iterations=20, current_iterations=40, erosion_passes=1, n_cradles=3, n_secondary=4, n_towns=16, generate_city_maps=False)
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    initial = json.loads((root / 'world_lore.json').read_text())
    realm = next((row for row in initial['realms'] if row.get('neighbours')))
    save_lore_overrides(str(root), {'realms': {realm['id']: {'name': 'County of Tester', 'motto': 'Kept author canon'}}})
    log = []
    resimulate_with_overrides(root.name, 7, 'balanced', {}, output_dir=str(root), register=False, reuse_checkpoint=False, name_continuity=True, log_callback=log.append)
    final = json.loads((root / 'world_lore.json').read_text())
    kept = next((row for row in final['realms'] if row['id'] == realm['id']))
    assert kept['name'] == 'County of Tester' and kept['motto'] == 'Kept author canon'
    assert check_saved_lore(root).status == 'pass', check_saved_lore(root)
    assert verify(root)['verified']
    assert any(('verifying the saved world' in row for row in log))
