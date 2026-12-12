"""Saved military campaign copies retain provenance, privacy and author edits."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from world import campaign, campaign_military
from world.manifest import atomic_write_json, ensure_manifest


@pytest.fixture
def military_world(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    world = tmp_path / 'world_a'
    world.mkdir()
    ensure_manifest(str(world), world_id='world_a', seed=1, project_status='completed')
    atomic_write_json(str(world / 'world_summary.json'), {'cradles': [{'lat': 10, 'lon': 20}]})
    atomic_write_json(str(world / 'world_lore.json'), {
        'realms': [{'id': 'realm_1', 'name': 'The hidden crown'}],
        'regiments': [
            {'id': 'army_1', 'name': 'Secret Red Banner', 'realm_id': 'realm_1', 'kind': 'army',
             'station': 'C1', 'station_name': 'Hidden capital', 'units': {'infantry': 1250, 'archers': 300}, 'notes': 'SECRET personnel orders'},
            {'id': 'fleet_1', 'name': 'Secret Harbour Fleet', 'realm_id': 'realm_1', 'kind': 'fleet',
             'station': 'missing', 'station_name': 'Lost harbour', 'units': {'warships': 3, 'crew': 300, 'marines': 50}},
        ]})
    campaign.update_campaigns(str(world), {'action': 'create', 'name': 'The campaign'})
    return world


def active(world):
    data = campaign.load_campaigns(str(world))
    return next(row for row in data['campaigns'] if row['id'] == data['active_id'])


def placement(world, source_id='army_1', **extra):
    row = next(row for row in campaign.load_campaigns(str(world))['military_sources'] if row['id'] == source_id)
    return {'action': 'place_military_token', 'source_id': row['id'],
            'source_hash': row['source']['source_hash'], 'source_world_id': row['source']['world_id'],
            'source_world_created_at': row['source']['world_created_at'], **extra}


def test_saved_copy_private_edit_move_undo_reload_and_canonical_bytes_unchanged(military_world):
    world = military_world
    canon = {name: (world / name).read_bytes() for name in ('world_lore.json', 'world_summary.json', 'world.json')}
    campaign.update_campaigns(str(world), placement(world))
    token = active(world)['tokens'][0]
    source = copy.deepcopy(token['military_source'])
    assert token['kind'] == 'army' and not token['player_visible']
    assert (token['lat'], token['lon']) == (10, 20)
    assert source['snapshot']['units'] == {'infantry': 1250, 'archers': 300}
    assert token['military_source_status']['state'] == 'current'
    campaign.update_campaigns(str(world), {'action': 'move_token', 'token_id': token['id'], 'lat': 15, 'lon': 25})
    moved = active(world)['tokens'][0]
    with pytest.raises(ValueError, match='immutable'):
        campaign.update_campaigns(str(world), {'action': 'save_token', 'token': {**moved, 'military_source': {**source, 'source_id': 'forged'}}})
    campaign.update_campaigns(str(world), {'action': 'save_token', 'token': {**moved, 'name': 'Public scouts', 'kind': 'unit', 'lat': -10, 'lon': -20}})
    renamed = active(world)['tokens'][0]
    assert renamed['name'] == 'Public scouts' and renamed['kind'] == 'unit'
    assert (renamed['lat'], renamed['lon']) == (15, 25)
    assert renamed['military_source'] == source and len(renamed['trail']) == 2
    campaign.update_campaigns(str(world), {'action': 'undo_token_move', 'token_id': token['id']})
    restored = active(world)['tokens'][0]
    assert (restored['lat'], restored['lon']) == (10, 20)
    assert restored['military_source'] == source and restored['name'] == 'Public scouts'
    assert campaign.load_campaigns(str(world))['campaigns'][0]['tokens'][0] == restored
    assert all((world / name).read_bytes() == value for name, value in canon.items())
    with pytest.raises(ValueError, match='no recorded move'):
        campaign.update_campaigns(str(world), {'action': 'undo_token_move', 'token_id': token['id']})


def test_no_station_manual_placement_stale_missing_or_wrong_world_refused(military_world):
    world = military_world
    old = placement(world)
    wrong = {**old, 'source_world_id': 'different_world'}
    with pytest.raises(ValueError, match='world identity'):
        campaign.update_campaigns(str(world), wrong)
    with pytest.raises(ValueError, match='no coordinates'):
        campaign.update_campaigns(str(world), placement(world, 'fleet_1'))
    campaign.update_campaigns(str(world), placement(world, 'fleet_1', lat=30, lon=-40))
    token = active(world)['tokens'][0]
    assert token['kind'] == 'fleet' and (token['lat'], token['lon']) == (30, -40)
    lore_path = world / 'world_lore.json'
    lore = json.loads(lore_path.read_text())
    lore['regiments'][0]['units']['infantry'] += 1
    atomic_write_json(str(lore_path), lore)
    with pytest.raises(ValueError, match='changed'):
        campaign.update_campaigns(str(world), old)
    lore['regiments'] = []
    atomic_write_json(str(lore_path), lore)
    assert active(world)['tokens'][0]['military_source_status']['state'] == 'missing'
    with pytest.raises(ValueError, match='unavailable'):
        campaign.update_campaigns(str(world), old)
    assert len(active(world)['tokens']) == 1


def test_changed_source_keeps_copy_and_template_carries_other_world_identity(military_world, tmp_path):
    world = military_world
    campaign.update_campaigns(str(world), placement(world))
    copied = active(world)['tokens'][0]['military_source']
    lore_path = world / 'world_lore.json'
    lore = json.loads(lore_path.read_text())
    lore['regiments'][0]['name'] = 'New canon name'
    atomic_write_json(str(lore_path), lore)
    assert active(world)['tokens'][0]['military_source_status']['state'] == 'changed'
    assert active(world)['tokens'][0]['military_source'] == copied
    saved = campaign.update_campaigns(str(world), {'action': 'save_template', 'title': 'Force campaign'})
    second = tmp_path / 'world_b'; second.mkdir()
    ensure_manifest(str(second), world_id='world_b', seed=2)
    atomic_write_json(str(second / 'world_summary.json'), {'cradles': [{'lat': -1, 'lon': -2}]})
    made = campaign.update_campaigns(str(second), {'action': 'create_from_template', 'template_id': saved['template']['id']})
    token = made['campaigns'][0]['tokens'][0]
    assert token['military_source'] == copied and not token['player_visible']
    assert token['military_source_status']['state'] == 'other_world'
    assert (token['lat'], token['lon']) == (-1, -2)


def test_player_handout_overlay_never_contains_gm_reference_or_numbers(military_world):
    from world.player_handout import _overlay
    world = military_world
    campaign.update_campaigns(str(world), placement(world))
    assert 'Secret Red Banner' not in _overlay(active(world), 1000, 500, 6371)
    token = active(world)['tokens'][0]
    campaign.update_campaigns(str(world), {'action': 'save_token', 'token': {**token, 'name': 'Public scouts', 'player_visible': True}})
    public = _overlay(active(world), 1000, 500, 6371)
    assert 'Public scouts' in public
    assert all(key not in public for key in ('Secret Red Banner', '1250', 'SECRET personnel', 'Hidden capital', 'military_source', 'source_hash', 'army_1'))


def test_invalid_saved_reference_keeps_token_and_read_only_catalog_handles_bad_sources(military_world):
    world = military_world
    campaign.update_campaigns(str(world), placement(world))
    path = world / campaign.CAMPAIGN_FILE
    data = json.loads(path.read_text())
    data['campaigns'][0]['tokens'][0]['military_source']['schema_version'] = True
    atomic_write_json(str(path), data)
    token = active(world)['tokens'][0]
    assert token['name'] == 'Secret Red Banner' and token['military_source_error']
    campaign.update_campaigns(str(world), {'action': 'save_token', 'token': {**token, 'name': 'Kept'}})
    assert active(world)['tokens'][0]['military_source_error']
    (world / 'world_lore.json').write_text('{unreadable')
    before = (world / 'world_lore.json').read_bytes()
    result = campaign.load_campaigns(str(world))
    assert not result['military_sources'] and 'unreadable' in result['military_sources_notice']
    assert (world / 'world_lore.json').read_bytes() == before


def test_campaign_write_conflict_reports_409(monkeypatch):
    from studio_routes.world_mutations import patch_campaigns
    from world.document_lock import DocumentBusy
    def blocked(*args):
        raise DocumentBusy('Saved documents busy')
    monkeypatch.setattr(campaign, 'update_campaigns', blocked)
    result = patch_campaigns('world_a', '/unused', {'action': 'create'}, {})
    assert result.status == 409 and 'busy' in result.body['error']


def test_large_valid_generated_counts_are_copied_exactly_not_capped(military_world):
    path = military_world / 'world_lore.json'
    lore = json.loads(path.read_text())
    lore['regiments'][0]['units']['infantry'] = 12_345_678
    atomic_write_json(str(path), lore)
    campaign.update_campaigns(str(military_world), placement(military_world))
    token = active(military_world)['tokens'][0]
    assert token['military_source']['snapshot']['units']['infantry'] == 12_345_678
    assert json.loads(path.read_text()) == lore


def test_generic_edits_cannot_introduce_or_forge_source_metadata(military_world):
    world = military_world
    campaign.update_campaigns(str(world), placement(world))
    copied = active(world)['tokens'][0]
    campaign.update_campaigns(str(world), {'action': 'save_token', 'token': {'id': 'ordinary', 'name': 'Party', 'lat': 1, 'lon': 2}})
    ordinary = active(world)['tokens'][1]
    path = world / campaign.CAMPAIGN_FILE
    before = path.read_bytes()
    for token in (
        {**ordinary, 'military_source': copied['military_source']},
        {**copied, 'military_source': {**copied['military_source'], 'source_id': 'forged'}},
        {**copied, 'military_source': None},
        {**ordinary, 'military_source_error': 'invented legacy provenance'},
        {**ordinary, 'id': 'new', 'military_source': copied['military_source']},
    ):
        for command in ({'action': 'save_token', 'token': token},
                        {'action': 'update', 'updates': {'tokens': [token]}}):
            with pytest.raises(ValueError, match='immutable'):
                campaign.update_campaigns(str(world), command)
            assert path.read_bytes() == before
    # An older editor can omit new metadata without detaching the copied source.
    legacy = {key: value for key, value in copied.items() if not key.startswith('military_source')}
    legacy['name'] = 'Renamed copy'
    campaign.update_campaigns(str(world), {'action': 'update', 'updates': {'tokens': [legacy, ordinary]}})
    assert active(world)['tokens'][0]['military_source'] == copied['military_source']
    assert 'military_source' not in active(world)['tokens'][1]


@pytest.mark.parametrize('bad_id', ['x' * 161, 123, ' army_1 '])
def test_catalog_rejects_identity_aliases_without_truncating_or_writing(military_world, bad_id):
    path = military_world / 'world_lore.json'
    lore = json.loads(path.read_text())
    lore['regiments'][0]['id'] = bad_id
    atomic_write_json(str(path), lore)
    before = path.read_bytes()
    result = campaign_military.catalog(str(military_world))
    assert [row['id'] for row in result['sources']] == ['fleet_1']
    assert 'omitted' in result['notice'] and path.read_bytes() == before
    good = result['sources'][0]['source']
    with pytest.raises(ValueError, match='source identity'):
        campaign_military.clean_source({**good, 'source_id': bad_id})


def test_tabletop_campaign_context_and_actual_player_api_keep_source_private(military_world, tmp_path, monkeypatch):
    from professionalization_world import build_professionalization_world
    from world import scene_projects as scenes, scene_links, tabletop
    from studio_routes.scenes import dispatch_scene_route
    root = tmp_path / 'linked-library'
    monkeypatch.setattr(scenes, 'data_root', lambda: root)
    world = build_professionalization_world(root / 'worlds', 'world_a')
    manifest = json.loads((world / 'world.json').read_text())
    manifest['active_revision'] = 'r0001'
    atomic_write_json(str(world / 'world.json'), manifest)
    lore = json.loads((world / 'world_lore.json').read_text())
    lore['regiments'] = json.loads((military_world / 'world_lore.json').read_text())['regiments']
    atomic_write_json(str(world / 'world_lore.json'), lore)
    campaign.update_campaigns(str(world), {'action': 'create', 'name': 'The table campaign'})
    campaign.update_campaigns(str(world), placement(world))
    token = active(world)['tokens'][0]
    campaign.update_campaigns(str(world), {'action': 'save_token', 'token': {**token, 'name': 'Public scouts', 'player_visible': True}})
    identifier = scenes.create('Table')['id']
    scene_links.save(identifier, {'revision': 0, 'world_id': 'world_a'})
    context = dispatch_scene_route('GET', f'/api/scenes/{identifier}/tabletop/context').body
    selected = next(row for row in context['campaigns'] if row['id'] == active(world)['id'])
    chosen = selected['tokens'][0]
    assert chosen['kind'] == 'army' and chosen['name'] == 'Public scouts'
    assert set(chosen) == {'id', 'name', 'kind', 'color', 'visible'}
    for action in ({'action': 'token', 'token': {'name': chosen['name'], 'label': chosen['name'], 'kind': 'marker', 'visible': True,
                   'source': selected['id'] + ':' + chosen['id'], 'notes': 'GM tabletop secret'}},
                   {'action': 'fog', 'op': 'all'}):
        current = tabletop.read(identifier)
        body = {key: current[key] for key in ('revision', 'document', 'map_revision', 'floor')}
        response = dispatch_scene_route('POST', f'/api/scenes/{identifier}/tabletop', body={**body, **action})
        assert response.status == 200
    public = dispatch_scene_route('GET', f'/api/scenes/{identifier}/tabletop/player')
    assert public.status == 200 and public.body['state']['tokens'][0]['label'] == 'Public scouts'
    encoded = json.dumps(public.body)
    for forbidden in ('Secret Red Banner', '1250', 'SECRET personnel', 'military_source', 'source_hash', 'Hidden capital', 'army_1', 'GM tabletop secret'):
        assert forbidden not in encoded


@pytest.mark.parametrize('kind', [[], {}, None, 'unknown'])
def test_malformed_source_kind_is_omitted_without_breaking_campaign_read(military_world, kind):
    path = military_world / 'world_lore.json'
    lore = json.loads(path.read_text())
    lore['regiments'][0]['kind'] = kind
    atomic_write_json(str(path), lore)
    data = campaign.load_campaigns(str(military_world))
    assert [row['id'] for row in data['military_sources']] == ['fleet_1']
    assert 'omitted' in data['military_sources_notice']


def test_campaign_reads_reuse_the_catalog_until_its_files_change(military_world, monkeypatch):
    """A campaign load or command parses lore and summary only when they
    changed, and placing a force never edits the kept catalog."""
    calls = []
    campaign_military._CATALOGS.clear()
    original = campaign_military._catalog
    monkeypatch.setattr(campaign_military, '_catalog', lambda world: calls.append(world) or original(world))
    first = campaign_military.catalog(str(military_world))
    kept = copy.deepcopy(first)
    campaign.update_campaigns(str(military_world), placement(military_world))
    campaign.load_campaigns(str(military_world))
    assert len(calls) == 1 and first == kept
    lore = json.loads((military_world / 'world_lore.json').read_text())
    lore['regiments'][0]['name'] = 'Renamed Banner'
    atomic_write_json(str(military_world / 'world_lore.json'), lore)
    assert campaign.load_campaigns(str(military_world))['military_sources'][0]['name'] == 'Renamed Banner'
    assert len(calls) == 2


def test_world_map_reads_campaign_tokens_without_deriving_table_forces(military_world, monkeypatch):
    from studio_routes.world_reference_reads import get_campaigns
    from world import campaign_military

    campaign.update_campaigns(str(military_world), placement(military_world))
    full = campaign.load_campaigns(str(military_world))
    monkeypatch.setattr(campaign_military, 'catalog', lambda _: pytest.fail("map opened the force catalogue"))
    profiles = get_campaigns(military_world.name, str(military_world), {'part': ['map']}, {}).body
    assert profiles['map_only']
    assert profiles['active_id'] == full['active_id']
    token = profiles['campaigns'][0]['tokens'][0]
    full_token = full['campaigns'][0]['tokens'][0]
    assert token == {key: value for key, value in full_token.items() if key != 'military_source_status'}
