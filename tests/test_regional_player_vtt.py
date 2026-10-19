"""Players' copies of saved gridless child references preserve terrain and filter pins."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import types
import zipfile

import pytest

from test_vtt_maps import saved
from world import vtt_maps, foundry_module, regional_projects, regional_refinement
from world.campaign import save_campaigns

FIXTURE = Path(__file__).resolve().parent / 'fixtures/delta-v9/regional-player-vtt'


def seed(root, refined=False):
    summary = json.loads((root / 'world_summary.json').read_text())
    summary['places_of_power'] = [dict(name='Secret ley well', id='old-power', lat=0, lon=-179,
        kind='ley well', theme='ocean', why='OCEAN_SECRET_REASON')]
    summary['names']['waters'] = {'W1': 'Public sea'}
    summary['names']['water_sites'] = [dict(name='Public sea', lat=0, lon=-179, kind='sea', area_km2=1000)]
    (root / 'world_summary.json').write_text(json.dumps(summary))
    (root / 'name_sites.json').write_text(json.dumps({'water_sites': summary['names']['water_sites']}))
    (root / 'world_features.geojson').write_text(json.dumps(dict(type='FeatureCollection', features=[
        dict(type='Feature', geometry=dict(type='Point', coordinates=[-179, 0]),
             properties=dict(id='P1', name='Secret ley well', type='place of power'))])))
    (root / 'world_hotspots.json').write_text(json.dumps(dict(version=1, revision=0, pins=[
        dict(id='hidden-hotspot', label='Private scene', lat=1, lon=-179, target={'kind':'article','title':'Secret scene','path':'codex/secret.md'}, note='Hotspot secret') ])))
    (root / 'overrides.json').write_text(json.dumps(dict(custom_pois=[
        dict(id='story-secret', name='Hidden story marker', lat=2, lon=-179)])))
    data = regional_projects.save_regional_projects(str(root), dict(projects=[dict(id='east', title='Eastern reach',
        view='relief', center={'lat':0, 'lon':179}, radius_km=1200, pins=[
        dict(id='secret', title='Hidden regional pin', summary='Regional secret body', lat=0, lon=179, player_visible=False),
        dict(id='public', title='Public regional pin', summary='Visible note', lat=1, lon=179),
        dict(id='shown', title='Explicit player pin', lat=2, lon=179, player_visible=True)])]))
    if refined:
        data = regional_projects.update_regional_projects(str(root), dict(action='refine', project_id='east', factor=2))
        regional_refinement.refined_sheet(str(root), data['projects'][0], 'relief')
    return data['projects'][0]


def unpack(body, kind):
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        assert z.testzip() is None
        return {name.split('/',1)[-1] if kind == 'foundry' else name:z.read(name) for name in z.namelist()}


def material(files, kind):
    if kind == 'dd2vtt':
        uvtt = json.loads(files['map.dd2vtt'])
        assert base64.b64decode(uvtt['image']) == files['map.png']
        assert not uvtt['line_of_sight'] and not uvtt['lights']
        return files['map.png'], json.loads(files['pins.json'])
    if kind == 'foundry':
        content = json.loads(files['content.json'])
        scene = content['scenes'][0]['document']
        assert scene['grid']['type'] == 0 and scene['grid']['units'] == 'px'
        assert not scene['walls'] and not scene['lights']
        assert scene['ownership'] == {'default':0}
        assert all(j['ownership'] == {'default':0} for j in content['journals'])
        return files['map.png'], content
    manifest = json.loads(files['manifest.json'])
    scene_path = next(f['vaultPath'] for f in manifest['files'] if f['role'] == 'scene-map')
    scene = json.loads(files['files/' + scene_path])['state']
    assert not scene['grid']['enabled'] and not scene['objects']['walls'] and not scene['objects']['lights']
    return files['files/' + scene['background']], files


@pytest.mark.parametrize('refined', [False, True])
@pytest.mark.parametrize('kind', ['dd2vtt', 'foundry', 'atlas'])
def test_reference_players_filter_notes_preserve_exact_terrain_and_gm(saved, kind, refined, monkeypatch):
    project = seed(saved, refined)
    monkeypatch.setattr('world.atlas_vtt.time.time', lambda: 1791955000.0)
    expected = foundry_module.region_image(saved, project)
    before = foundry_module._world_stamp(saved)
    monkeypatch.setattr(regional_refinement, '_run_project', lambda *_a, **_k: pytest.fail('Export reran refinement'))
    # Keep the old reference image as the geography baseline. V11 adds pin
    # policy metadata and optional GM world material, so whole bundles grow.
    baseline = types.ModuleType('world._baseline_vtt_maps'); baseline.__package__ = 'world'
    source = FIXTURE / 'baseline-vtt_maps.py.txt'
    exec(compile(source.read_text(), str(source), 'exec'), baseline.__dict__)
    base, _ = baseline.build(saved, kind, project_id='east', reference=True)
    gm, gm_meta = vtt_maps.build(saved, kind, project_id='east', reference=True)
    explicit, _ = vtt_maps.build(saved, kind, project_id='east', reference=True, options={'players':False})
    assert unpack(gm, kind) == unpack(explicit, kind)
    assert material(unpack(gm,kind),kind)[0] == material(unpack(base,kind),kind)[0]
    broken, _ = baseline.build(saved, kind, project_id='east', reference=True, options={'players':True})
    players, meta = vtt_maps.build(saved, kind, project_id='east', reference=True, options={'players':True})
    files = unpack(players, kind)
    picture, notes = material(files, kind)
    joined = b'\n'.join(files.values())
    assert picture == expected == material(unpack(gm, kind), kind)[0]
    for secret in (b'Hidden regional pin', b'Regional secret body', b'Secret ley well', b'Private scene', b'Hotspot secret', b'Hidden story marker', b'OCEAN_SECRET_REASON'):
        assert secret not in joined
    assert b'Public sea' in joined
    assert b'Public regional pin' in joined and b'Explicit player pin' in joined
    assert b'Hidden regional pin' in b'\n'.join(unpack(broken,kind).values())
    assert meta['players_copy'] and 'players_copy' not in gm_meta
    assert meta['bounds'][3] > 180 and meta['reference_units'] == 'degrees'
    assert meta['scale_note'] == gm_meta['scale_note'] and meta['wall_note'] == gm_meta['wall_note']
    assert foundry_module._world_stamp(saved) == before
    # CAPTURE_REGIONAL_VTT_EVIDENCE names the folder to write the evidence to.
    if os.environ.get('CAPTURE_REGIONAL_VTT_EVIDENCE'):
        evidence = Path(os.environ['CAPTURE_REGIONAL_VTT_EVIDENCE'])
        evidence.mkdir(parents=True, exist_ok=True)
        suffix = f'{kind}-{"refined" if refined else "parent"}'
        (evidence / f'baseline-players-{suffix}.zip').write_bytes(broken)
        (evidence / f'current-players-{suffix}.zip').write_bytes(players)
        (evidence / f'gm-{suffix}.zip').write_bytes(gm)
        (evidence / f'comparison-{suffix}.json').write_text(json.dumps(dict(
            kind=kind, refined=refined, metadata=meta, source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            gm_reference_image_equal=True, image_sha256=hashlib.sha256(picture).hexdigest(),
            fixture_sha256={name:hashlib.sha256((saved / name).read_bytes()).hexdigest() for name in
                ('world.json','world_data.npz','world_summary.json','world_features.geojson','world_hotspots.json','overrides.json','regional_projects.json') if (saved / name).is_file()},
            baseline_hidden_pin_present=True, current_hidden_pin_present=False), indent=2))


@pytest.mark.parametrize('revealed', ['P1', 'old-power', 'power_1', 'geo-secret'])
def test_generated_power_matches_campaign_summary_and_geojson_reveal_ids(saved, revealed):
    project = seed(saved)
    if revealed == 'power_1':
        summary = json.loads((saved / 'world_summary.json').read_text())
        summary['places_of_power'][0].pop('id')
        (saved / 'world_summary.json').write_text(json.dumps(summary))
    if revealed == 'geo-secret':
        features = json.loads((saved / 'world_features.geojson').read_text())
        features['features'][0]['properties']['id'] = revealed
        (saved / 'world_features.geojson').write_text(json.dumps(features))
    save_campaigns(str(saved), dict(active_id='c1', campaigns=[dict(id='c1', name='Table', revealed_feature_ids=[revealed,'hidden-hotspot'])]))
    body, _ = vtt_maps.build(saved, 'dd2vtt', project_id='east', reference=True, options={'players':True})
    files = unpack(body, 'dd2vtt')
    assert b'Secret ley well' in files['pins.json']
    assert b'Private scene' not in files['pins.json'] and b'Hidden regional pin' not in files['pins.json']
    assert b'OCEAN_SECRET_REASON' in files['pins.json']


@pytest.mark.parametrize('kind', ['dd2vtt', 'foundry', 'atlas'])
def test_only_second_power_revealed_keeps_original_identity_and_sea_fact(saved, kind):
    seed(saved)
    summary = json.loads((saved / 'world_summary.json').read_text())
    summary['places_of_power'].append(dict(name='Shown second power', id='second-power',
        lat=0, lon=-178, kind='ley well', theme='ocean', why='SECOND_VISIBLE_REASON'))
    (saved / 'world_summary.json').write_text(json.dumps(summary))
    save_campaigns(str(saved), dict(active_id='c1', campaigns=[dict(id='c1', name='Table',
        revealed_feature_ids=['P2'])]))
    body, _ = vtt_maps.build(saved, kind, project_id='east', reference=True, options={'players': True})
    joined = b'\n'.join(unpack(body, kind).values())
    assert b'Shown second power' in joined and b'SECOND_VISIBLE_REASON' in joined
    assert b'Secret ley well' not in joined and b'OCEAN_SECRET_REASON' not in joined


@pytest.mark.parametrize('kind', ['dd2vtt', 'foundry', 'atlas'])
def test_players_copy_dossiers_do_not_name_unrevealed_powers(saved, kind):
    """A realm lists its places of power, and lore about a place names the
    powers near it; on a players' copy only the revealed ones are named."""
    seed(saved)
    summary = json.loads((saved / 'world_summary.json').read_text())
    summary['places_of_power'].append(dict(name='Shown second power', id='second-power',
        lat=0, lon=-178, kind='ley well', theme='ocean', why='SECOND_VISIBLE_REASON'))
    summary['realm_geography'] = {'C2': {'powers': ['Secret ley well', 'Shown second power']}}
    (saved / 'world_summary.json').write_text(json.dumps(summary))
    lore = json.loads((saved / 'world_lore.json').read_text())
    lore['realms'][1]['provenance']['seat'] = dict(lat=0.5, lon=179)
    lore['story_hooks'] = [dict(title='The terms of Secret ley well', key_location='Eastmark',
                                synopsis='Eastmark guards Secret ley well.')]
    lore['author_questions'].append(dict(id='q_power', realm_name='Eastmark',
        question='What does Eastmark choose with Secret ley well?', why_now='Secret ley well is near.'))
    (saved / 'world_lore.json').write_text(json.dumps(lore))
    save_campaigns(str(saved), dict(active_id='c1', campaigns=[dict(id='c1', name='Table',
        revealed_feature_ids=['P2'])]))
    gm, _ = vtt_maps.build(saved, kind, project_id='east', reference=True)
    players, _ = vtt_maps.build(saved, kind, project_id='east', reference=True, options={'players': True})
    gm_text = b'\n'.join(unpack(gm, kind).values()).decode('utf-8', 'replace')
    text = b'\n'.join(unpack(players, kind).values()).decode('utf-8', 'replace')
    assert 'Secret ley well, Shown second power' in gm_text
    assert 'The terms of Secret ley well' in gm_text and 'What does Eastmark choose' in gm_text
    assert 'Eastmark' in text and 'Shown second power' in text
    assert 'Secret ley well' not in text
