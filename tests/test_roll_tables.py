"""Saved terrain context, author edits, weighted draws and native RollTables."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

import numpy as np
import pytest

from professionalization_world import build_professionalization_world
from world import roll_tables as tables


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    root = build_professionalization_world(tmp_path / 'worlds')
    from world.manifest import record_revision
    record_revision(str(root), kind='generate', label='Roll table fixture', resolved_config={})
    return root


def generate(root, scope='realm:0', kind='encounters', revision=0):
    return tables.update(root, dict(action='generate', revision=revision, scope=scope, kind=kind))


def test_context_uses_only_saved_biomes_and_named_realms_and_places(saved):
    before = (saved / 'world_data.npz').read_bytes()
    scopes = {row['id']: row for row in tables.catalog(saved)}
    assert set(scopes) == {'biome:ocean', 'biome:temperate_grass', 'realm:0', 'realm:1'}
    assert scopes['realm:0']['name'] == 'Westreach'
    assert scopes['realm:0']['biomes'][0]['name'] == 'Temperate grassland'
    assert 'Westhaven' in scopes['realm:0']['places']
    assert 'Eastmere' not in scopes['realm:0']['places']
    assert scopes['biome:ocean']['biomes'][0]['share'] == 1
    assert (saved / 'world_data.npz').read_bytes() == before


def test_child_scope_wraps_date_line_and_weights_by_saved_cell_area(saved, monkeypatch):
    from world import regional_projects
    monkeypatch.setattr(regional_projects, 'load_regional_projects', lambda *_args, **_kwargs: {
        'projects':[dict(id='date-line', title='Date line', bounds=[-90, 90, 170, 190])]})
    scope = next(row for row in tables.catalog(saved) if row['id'] == 'region:date-line')
    with np.load(saved / 'world_data.npz') as data:
        h, w = data['biome_id'].shape
        lat = 90 - (np.arange(h) + .5) * 180 / h
        lon = -180 + (np.arange(w) + .5) * 360 / w
        mask = ((lon - 170) % 360 <= 20)
        assert scope['cells'] == h * mask.sum()
        grid = data['biome_id'][:, mask]
        weights = np.broadcast_to(np.cos(np.radians(lat))[:, None], grid.shape)
        expected = weights[grid == 0].sum() / weights.sum()
    ocean = next(row for row in scope['biomes'] if row['id'] == 'ocean')
    assert ocean['share'] == pytest.approx(expected, abs=.0001)


@pytest.mark.parametrize('kind', ['encounters', 'foraging', 'hazards'])
def test_each_kind_generates_editable_story_prompts_without_simulation(saved, monkeypatch, kind):
    monkeypatch.setattr('generate.build_world', lambda *_args, **_kwargs: pytest.fail('No generation'))
    before = (saved / 'world_data.npz').read_bytes()
    value = generate(saved, kind=kind)
    table = value['tables'][0]
    assert len(table['entries']) >= 6 and table['kind'] == kind
    assert table['scope']['id'] == 'realm:0' and not table['stale']
    assert 'Story suggestions' in value['notice']
    assert table['total'] == sum(row['weight'] for row in table['entries'])
    assert (saved / 'world_data.npz').read_bytes() == before


def test_save_preserves_original_context_and_conflict_retains_author_edition(saved):
    value = generate(saved)
    table = value['tables'][0]
    saved_value = tables.update(saved, dict(action='save', revision=1, id=table['id'],
        title='My hooks', notes='Secret campaign notes', entries=[dict(text='A meeting', weight=3)],
        scope={'id':'forged', 'name':'Forged'}, source_revision='forged'))
    assert saved_value['tables'][0]['scope'] == table['scope']
    assert saved_value['tables'][0]['source_revision'] == table['source_revision']
    assert saved_value['tables'][0]['title'] == 'My hooks'
    before = (saved / tables.FILE).read_bytes()
    with pytest.raises(tables.Conflict):
        tables.update(saved, dict(action='delete', revision=1, id=table['id']))
    assert (saved / tables.FILE).read_bytes() == before


def test_rebuild_marks_context_old_without_replacing_edits(saved):
    value = generate(saved)
    before = (saved / tables.FILE).read_bytes()
    manifest = json.loads((saved / 'world.json').read_text())
    manifest['active_revision'] = 'a-new-revision'
    (saved / 'world.json').write_text(json.dumps(manifest))
    result = tables.describe(saved, include_scopes=False)
    assert result['tables'][0]['stale']
    assert result['tables'][0]['entries'] == value['tables'][0]['entries']
    assert (saved / tables.FILE).read_bytes() == before


@pytest.mark.parametrize('weight', [0, -1, 101, True, 1.5, '2', float('nan')])
def test_invalid_weights_cannot_replace_table(saved, weight):
    value = generate(saved)
    before = (saved / tables.FILE).read_bytes()
    with pytest.raises(ValueError):
        tables.update(saved, dict(action='save', revision=1, id=value['tables'][0]['id'], title='Hooks',
                                 entries=[dict(text='One', weight=weight)]))
    assert (saved / tables.FILE).read_bytes() == before


def test_unsafe_storage_and_missing_scopes_are_rejected(saved, tmp_path):
    with pytest.raises(ValueError, match='no saved grid cells'):
        generate(saved, scope='realm:1234')
    path = saved / tables.FILE
    path.write_text('{damaged')
    with pytest.raises(ValueError):
        tables.read(saved)
    path.unlink(); external = tmp_path / 'external.json'; external.write_text('{}'); path.symlink_to(external)
    with pytest.raises(ValueError, match='symbolic link'):
        tables.read(saved)


def test_context_changed_during_capture_is_not_published(saved, monkeypatch):
    from world import regional_projects
    original = regional_projects.load_regional_projects
    def changing(*args, **kwargs):
        (saved / 'world_summary.json').write_text('{}')
        return original(*args, **kwargs)
    monkeypatch.setattr(regional_projects, 'load_regional_projects', changing)
    with pytest.raises(tables.Conflict):
        generate(saved)
    assert not (saved / tables.FILE).exists()


def test_native_ranges_and_draw_edges_match_author_weights_and_escape_html():
    table = dict(title='Hooks', notes='<script>private</script>', scope={'name':'Westreach'},
                 entries=[dict(text='<img onerror="evil">', weight=3), dict(text='Second', weight=1), dict(text='Last', weight=2)])
    doc = tables.foundry(table)
    assert doc['formula'] == '1d6'
    assert [row['range'] for row in doc['results']] == [[1, 3], [4, 4], [5, 6]]
    assert doc['ownership'] == {'default':0} and doc['displayRoll'] is False
    assert '&lt;img' in doc['results'][0]['text'] and '<script>' not in doc['description']
    for sample, index in [(0,0), (2,0), (3,1), (4,2), (5,2)]:
        assert tables.draw(table, lambda total: sample)['index'] == index


def test_world_module_carries_native_tables_and_user_files_are_protected(saved):
    from world import foundry_module, storage, precommit_hold, manifest
    value = generate(saved)
    (saved / 'projection_sources').mkdir()
    shutil.copyfile(saved / '01_relief.png', saved / 'projection_sources/01_relief.png')
    result = foundry_module.build(saved)
    with zipfile.ZipFile(io.BytesIO(result['zip'])) as archive:
        content = json.loads(archive.read(result['module'] + '/content.json'))
    assert content['rollTables'][0]['key'] == 'roll-table:' + value['tables'][0]['id']
    assert content['rollTables'][0]['document'] == tables.foundry(value['tables'][0])
    assert tables.FILE in storage.AUTHORED_FILES
    assert tables.FILE in precommit_hold.NOT_RESTORED and tables.FILE in manifest.AUTHORITATIVE_FILES


def test_weighted_browser_module_edges_and_validation():
    node = shutil.which('node')
    if not node:
        pytest.skip('node is required')
    path = Path(__file__).resolve().parents[1] / 'web/roll-tables.js'
    script = '''const assert = require('node:assert/strict');
      const {weighted} = require(process.argv[1]);
      const rows = [{text:'First',weight:3},{text:'Last',weight:1}];
      assert.equal(weighted(rows,()=>0).text,'First');
      assert.equal(weighted(rows,()=>.749).text,'First');
      assert.equal(weighted(rows,()=>.75).text,'Last');
      assert.equal(weighted(rows,()=>.999).roll,4);
      assert.throws(()=>weighted(rows,()=>1));
      assert.throws(()=>weighted([{text:'bad',weight:1.5}]));
      assert.throws(()=>weighted([]));'''
    result = subprocess.run([node, '-e', script, str(path)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_same_terrain_families_add_their_area_before_assigning_weights():
    from world.roll_table_templates import prompts
    scope = {'biomes':[dict(id='temperate_forest', name='Forest', share=.4),
                       dict(id='tropical_rain', name='Rainforest', share=.4),
                       dict(id='savanna', name='Savanna', share=.2)]}
    rows = prompts('encounters', scope)
    assert [row['weight'] for row in rows[:8]] == [8] * 4 + [2] * 4


def test_project_backup_preserves_tables_while_player_outputs_exclude_gm_text(saved):
    from world.project_backup import export_project_backup
    from world import campaign, player_handout, player_vault
    value = generate(saved)
    table = value['tables'][0]
    tables.update(saved, dict(action='save', revision=1, id=table['id'], title='Hidden hooks',
                             notes='UNIQUE GM SECRET', entries=[dict(text='UNIQUE GM SECRET', weight=1)]))
    output = export_project_backup(str(saved))
    with zipfile.ZipFile(output) as archive:
        assert json.loads(archive.read('project/roll_tables.json'))['tables'][0]['notes'] == 'UNIQUE GM SECRET'
    campaign.update_campaigns(str(saved), {'action':'create', 'name':'Test campaign'})
    (saved / 'projection_sources').mkdir()
    shutil.copyfile(saved / '01_relief.png', saved / 'projection_sources/01_relief.png')
    assert 'UNIQUE GM SECRET' not in player_handout.build(str(saved))['html']
    with zipfile.ZipFile(io.BytesIO(player_vault.build(str(saved))['zip'])) as archive:
        assert all(b'UNIQUE GM SECRET' not in archive.read(name) for name in archive.namelist())


def test_route_adapters_keep_conflicts_and_missing_exports_explicit(saved):
    from studio_routes.world_mutations import patch_roll_tables
    from studio_routes.world_reference_reads import get_roll_tables
    from studio_routes.world_exports import get_roll_table
    result = patch_roll_tables(saved.name, str(saved), dict(action='generate', revision=0,
        scope='realm:0', kind='encounters'), {})
    assert result.status == 200
    identifier = result.body['tables'][0]['id']
    assert get_roll_tables(saved.name, str(saved), {}, {}).body['scopes']
    native = get_roll_table(saved.name, str(saved), {'id':[identifier]}, {})
    assert native.status == 200 and native.body['results']
    assert get_roll_table(saved.name, str(saved), {'id':['missing']}, {}).status == 404
    assert patch_roll_tables(saved.name, str(saved), dict(action='delete', revision=0, id=identifier), {}).status == 409
    assert patch_roll_tables(saved.name, str(saved), dict(action='delete', revision=1, id='missing'), {}).status == 404
    assert patch_roll_tables(saved.name, str(saved), dict(action='save', revision=1, id=identifier,
        title='Invalid', entries=[]), {}).status == 400


def test_corrupt_saved_context_is_reported_before_replacing_author_data(saved):
    generate(saved)
    path = saved / tables.FILE
    value = json.loads(path.read_text())
    value['tables'][0]['scope']['biomes'] = None
    path.write_text(json.dumps(value))
    before = path.read_bytes()
    with pytest.raises(ValueError, match='biome shares'):
        tables.update(saved, dict(action='generate', revision=1, scope='realm:0', kind='hazards'))
    assert path.read_bytes() == before


def test_a_realm_holding_every_biome_class_saves_and_reads_back(saved):
    """The cap follows the biome classes: 27 rejected worlds with grassland
    classes after saving their table, and every later read failed."""
    from world.biomes import BIOMES
    assert len(BIOMES) > 27
    path = saved / 'world_data.npz'
    with np.load(path) as data:
        arrays = {key: data[key] for key in data.files}
    shape = arrays['biome_id'].shape
    arrays['biome_id'] = (np.arange(np.prod(shape)) % len(BIOMES)).reshape(shape).astype(arrays['biome_id'].dtype)
    arrays['realm'] = np.zeros(shape, dtype=arrays['realm'].dtype)
    np.savez_compressed(path, **arrays)
    scope = next(row for row in tables.catalog(saved) if row['id'] == 'realm:0')
    assert len(scope['biomes']) == len(BIOMES)
    generate(saved)
    (table,) = tables.read(saved)['tables']
    assert len(table['scope']['biomes']) == len(BIOMES)


def test_the_first_forage_makes_the_suggested_table_for_the_ground_underfoot(saved):
    first = tables.forage(saved, 0, 0)
    (table,) = tables.read(saved)['tables']
    assert first['made'] and first['table_id'] == table['id']
    assert table['kind'] == 'foraging' and table['scope']['id'].startswith('biome:')
    again = tables.forage(saved, 0, 0)
    assert not again['made'] and again['table_id'] == table['id']
    assert len(tables.read(saved)['tables']) == 1


def test_foraging_restocks_a_campaign_tokens_supplies_from_the_ground_it_stands_on(saved):
    from world import campaign as campaigns
    table = generate(saved, kind='foraging')['tables'][0]
    assert all(type(row.get('days')) is int for row in table['entries'])
    assert table['entries'][-1]['days'] == 0  # "replace this suggestion" restocks nothing
    rich = max(range(len(table['entries'])), key=lambda i: table['entries'][i]['days'])
    start = sum(row['weight'] for row in table['entries'][:rich])
    drawn = tables.forage(saved, 0, 0, randbelow=lambda total: start)
    assert drawn['index'] == rich and drawn['days'] == table['entries'][rich]['days'] > 0
    campaigns.update_campaigns(str(saved), {'action': 'create', 'name': 'Road'})
    data = campaigns.update_campaigns(str(saved), {'action': 'save_token', 'token': {'name': 'Party', 'lat': 0, 'lon': 0}})
    active = lambda data: next(row for row in data['campaigns'] if row['id'] == data['active_id'])
    token = active(data)['tokens'][-1]
    data = campaigns.update_campaigns(str(saved), {'action': 'forage', 'token_id': token['id']})
    assert data['forage']['supplies_days'] == data['forage']['days'] == active(data)['tokens'][-1]['supplies_days']
    with pytest.raises(ValueError, match='Days of supplies'):
        tables.update(saved, dict(action='save', revision=1, id=table['id'], title='T',
                                  entries=[dict(text='Too much', weight=1, days=31)]))


@pytest.mark.parametrize('kind', ['rumours', 'loot', 'travel'])
def test_world_read_kinds_make_editable_tables_from_the_saved_world(saved, kind):
    table = generate(saved, kind=kind)['tables'][0]
    assert table['kind'] == kind and table['title'].endswith(tables.KINDS[kind])
    assert 2 <= len(table['entries']) <= tables.MAX_ROWS
    assert all(1 <= row['weight'] <= 100 and row['text'] for row in table['entries'])
    assert '[[' not in ' '.join(row['text'] for row in table['entries'])
    assert tables.foundry(table)['results']  # exportable as every table is


def test_a_weather_table_tallies_the_seasons_days_where_the_scope_lies(saved, monkeypatch):
    from world.manuscript import scene_context
    seen = []

    def weather(world_dir, lat, lon, day, *args, **kwargs):
        seen.append(day)
        wet = len(seen) % 4 == 0
        return {'sky': 'overcast' if wet else 'clear', 'water': 'rain' if wet else 'dry', 'wind': 'a light breeze',
                'wind_from': 'W', 'temperature_c': 10.0 + len(seen) % 3, 'storms': []}
    monkeypatch.setattr(scene_context, '_weather', weather)
    table = generate(saved, kind='weather')['tables'][0]
    clear, wet = table['entries']
    assert clear['text'].startswith('Clear, no rain') and clear['weight'] == 3 * wet['weight']
    whole_year = max(seen) - min(seen)
    with pytest.raises(ValueError, match='season'):
        tables.update(saved, dict(action='generate', revision=1, scope='realm:0', kind='loot', season='winter'))
    seen.clear()
    tables.update(saved, dict(action='generate', revision=1, scope='realm:0', kind='weather', season='summer'))
    # A season reads its own quarter of the year.
    assert len(seen) == 40 and max(seen) - min(seen) < whole_year / 3


def test_the_table_for_where_a_party_stands_is_its_realms_then_its_grounds(saved):
    import numpy as np
    from world.biomes import BIOMES
    with np.load(saved / 'world_data.npz') as data:
        realm, biome = data['realm'], data['biome_id']
        h, w = realm.shape
        rows, cols = np.nonzero((realm >= 0) & (biome >= 0))
        row, col = int(rows[0]), int(cols[0])
        lat, lon = 90 - (row + .5) * 180 / h, -180 + (col + .5) * 360 / w
        here_realm, here_biome = int(realm[row, col]), BIOMES[int(biome[row, col])][0]
    assert tables.table_at(saved, 'rumours', lat, lon) is None
    revision = generate(saved, scope=f'biome:{here_biome}', kind='rumours')['revision']
    assert tables.table_at(saved, 'rumours', lat, lon)['scope']['id'] == f'biome:{here_biome}'
    generate(saved, scope=f'realm:{here_realm}', kind='rumours', revision=revision)
    assert tables.table_at(saved, 'rumours', lat, lon)['scope']['id'] == f'realm:{here_realm}'
    assert tables.table_at(saved, 'rumours', lat, lon, ground_first=True)['scope']['id'] == f'biome:{here_biome}'
